"""本机 Codex 观察台；Python 标准库，所有 Codex 数据库均以只读方式打开。"""
from sync import apply_send_times, APP_NOTICE, LOCAL_WINDOW, desktop_filter, Archive, check_desktop, turns, delta
from functools import lru_cache
import atexit
from contextlib import closing
import logging
from logging.handlers import RotatingFileHandler
import base64
import binascii
import hashlib
import ipaddress
import json
import os
import queue
import re
import sqlite3
import secrets
import subprocess
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(os.environ.get('CODEX_BRIDGE_DATA',Path(__file__).resolve().parent))
HOME = Path(os.environ.get('CODEX_HOME', Path.home() / '.codex'))
LABELS = {'running': '执行中', 'quiet': '执行记录待确认', 'completed': '已结束',
          'interrupted': '已中断', 'failed': '执行失败', 'unknown': '暂无轮次'}


def connect(name):
    db = sqlite3.connect((HOME / name).as_uri() + '?mode=ro', uri=True, timeout=1)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA query_only=ON')
    return db


def normalize_turn(turn, last_event, now):
    if not turn:
        return 'unknown'
    raw = turn['status']
    if raw == 'inProgress':
        # 中断/退出未必写回数据库，长时间没有事件不得算作确定运行。
        return 'running' if now - max(last_event or 0, turn['started_at'] or 0) < 300 else 'quiet'
    return raw if raw in ('completed', 'failed', 'interrupted') else 'unknown'


ITEM_FIELDS = """item_id, item_type, created_at_ms,
    json_extract(item_json,'$.clientId') AS client_id,
    substr(json_extract(item_json,'$.text'),1,5000) AS text,
    substr(json_extract(item_json,'$.content[0].text'),1,1800) AS user_text,
    json_extract(item_json,'$.phase') AS phase,
    json_extract(item_json,'$.tool') AS tool,
    json_extract(item_json,'$.status') AS status,
    substr(json_extract(item_json,'$.arguments.title'),1,300) AS tool_title,
    substr(json_extract(item_json,'$.command'),1,300) AS command"""


def item_view(row):
    r = dict(row)
    kind = r['item_type']
    text = r.get('text') or r.get('user_text')
    if kind == 'agentMessage':
        label = '最终回复' if r.get('phase') == 'final' else '进展'
    elif kind == 'userMessage':
        label = '你的消息'
    else:
        label = '工具'
        text = r.get('tool_title') or r.get('tool') or ('终端命令' if kind == 'commandExecution' else '文件变更' if kind == 'fileChange' else kind)
    images = attachments.for_message(r.get('client_id') or r['item_id']) if kind == 'userMessage' else []
    # 仅展示由本面板上传的图片，不读取聊天中任意本机路径。
    return {'id': r['item_id'], 'type': kind, 'label': label,
            'text': text or ('' if images else kind), 'images': images,
            'timestamp': (r['created_at_ms'] or 0) / 1000,
            'status': r.get('status')}


class AttachmentStore:
    MAX_BYTES = 8 * 1024 * 1024
    MAX_COUNT = 4
    EXTENSIONS = {'image/png': '.png', 'image/jpeg': '.jpg', 'image/webp': '.webp'}

    def __init__(self, directory):
        self.directory = Path(directory)

    def metadata(self, image_id):
        if not isinstance(image_id, str) or not re.fullmatch('[a-f0-9]{32}', image_id):
            raise ValueError('图片 ID 无效')
        try:
            return json.loads((self.directory / (image_id + '.json')).read_text('utf-8'))
        except FileNotFoundError:
            raise LookupError('图片已不存在，请重新选择') from None

    def save(self, thread_id, name, mime, encoded):
        if not isinstance(name, str) or not isinstance(encoded, str):
            raise ValueError('图片格式无效')
        if mime not in ('image/png', 'image/jpeg', 'image/webp'):
            raise ValueError('支持 JPG、PNG、WebP 图片，请转换格式后再上传')
        if len(encoded) > (self.MAX_BYTES + 2) // 3 * 4:
            raise ValueError('每张图片最多 8 MB')
        try:
            raw = base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError):
            raise ValueError('图片编码无效') from None
        if not raw or len(raw) > self.MAX_BYTES:
            raise ValueError('图片不能为空，每张最多 8 MB')
        actual = ('image/png' if raw.startswith(b'\x89PNG\r\n\x1a\n') else
                  'image/jpeg' if raw.startswith(b'\xff\xd8\xff') else
                  'image/webp' if raw[:4] == b'RIFF' and raw[8:12] == b'WEBP' else None)
        if actual != mime:
            raise ValueError('文件内容不是声明的图片格式')
        image_id = secrets.token_hex(16)
        name = name.replace('\\', '/').split('/')[-1][:120] or '图片'
        metadata = {'id': image_id, 'name': name, 'mime': mime, 'threadId': thread_id,
                    'url': '/api/uploads?id=' + image_id, 'size': len(raw)}
        self.directory.mkdir(parents=True, exist_ok=True)
        (self.directory / (image_id + self.EXTENSIONS[mime])).write_bytes(raw)
        (self.directory / (image_id + '.json')).write_text(json.dumps(metadata, ensure_ascii=False), encoding='utf-8')
        return {key: metadata[key] for key in ('id', 'name', 'url', 'size')}

    def read(self, image_id):
        metadata = self.metadata(image_id)
        return (self.directory / (image_id + self.EXTENSIONS[metadata['mime']])).read_bytes(), metadata['mime']

    def resolve(self, thread_id, image_ids):
        if (not isinstance(image_ids, list) or not 1 <= len(image_ids) <= self.MAX_COUNT
                or not all(isinstance(v, str) for v in image_ids) or len(set(image_ids)) != len(image_ids)):
            raise ValueError('每条消息请选择 1 至 4 张不同的图片')
        result = []
        for image_id in image_ids:
            metadata = self.metadata(image_id)
            if metadata['threadId'] != thread_id:
                raise ValueError('图片属于另一个聊天，请在当前聊天重新选择')
            path = self.directory / (image_id + self.EXTENSIONS[metadata['mime']])
            if not path.is_file():
                raise LookupError('图片已不存在，请重新选择')
            result.append({'type': 'localImage', 'path': str(path.resolve())})
        return result

    def record(self, message_id, image_ids):
        directory = self.directory / 'messages'
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / (hashlib.sha256(message_id.encode()).hexdigest() + '.json')
        path.write_text(json.dumps(image_ids), encoding='utf-8')

    def for_message(self, message_id):
        path = self.directory / 'messages' / (hashlib.sha256(message_id.encode()).hexdigest() + '.json')
        try:
            image_ids = json.loads(path.read_text('utf-8'))
            return [{'name': self.metadata(i)['name'], 'url': '/api/uploads?id=' + i} for i in image_ids]
        except (OSError, ValueError, LookupError):
            return []


attachments = AttachmentStore(ROOT / '.uploads')


@lru_cache(maxsize=256)
def _segment_header(path, thread_id):
    # Only the immutable session header is needed, never scan the transcript.
    with path.open('rb') as stream:
        row = json.loads(stream.readline(1024 * 1024))
    meta = row['payload']
    if (row.get('type') != 'session_meta' or meta.get('id') != thread_id
            or meta.get('session_id', thread_id) != thread_id):
        raise OSError('对话分段与当前会话不匹配')
    return meta.get('history_base'), meta.get('forked_from_id')


@lru_cache(maxsize=256)
def _parent_path(root, thread_id, segment):
    suffix = thread_id if segment == thread_id else f'{thread_id}_{segment}'
    matches = list(root.glob(f'*/*/*/rollout-*-{suffix}.jsonl'))
    if len(matches) != 1:
        raise FileNotFoundError('未找到唯一的历史分段')
    return matches[0]


def _visible_parent(owner):
    # A fork can inherit only from a conversation available to this installation.
    with closing(connect('state_5.sqlite')) as state:
        try:
            check_desktop(state, owner, creator.registered())
        except LookupError:
            return False
    return True


def history_segments(thread_id, rollout_path, *, inherit=False):
    """Newest first. A paginated chat keeps its public ID across history branches."""
    before = 2**63-1
    path = Path((rollout_path or '').removeprefix('\\\\?\\'))
    prefix = '-' + thread_id + '_'
    root = (HOME / 'sessions').resolve()
    if prefix in path.stem:
        segment = path.stem.rsplit(prefix, 1)[1]
    else:
        # An ordinary filename can also describe a side conversation.
        if (not inherit or not path.stem.endswith('-' + thread_id)
                or not path.resolve().is_relative_to(root) or not path.is_file()):
            yield thread_id, before
            return
        segment = thread_id
    seen = set()
    while segment not in seen:
        if str(uuid.UUID(segment)) != segment or not path.resolve().is_relative_to(root):
            raise OSError('无效的对话分段')
        seen.add(segment)
        base, fork = _segment_header(path, thread_id)
        yield segment, before
        if not base:
            return
        segment = base.get('thread_id')
        end = base.get('end_ordinal_exclusive')
        if (not isinstance(end, int) or end <= 0 or not isinstance(segment, str)
                or str(uuid.UUID(segment)) != segment):
            return
        before = min(before, end)
        try:
            path = _parent_path(root, thread_id, segment)
        except FileNotFoundError:
            if (not inherit or not isinstance(fork, str) or fork == thread_id
                    or str(uuid.UUID(fork)) != fork or not _visible_parent(fork)):
                return
            try:
                path = _parent_path(root, fork, segment)
            except FileNotFoundError:
                return
            thread_id = fork


def latest_status(history, thread_id, rollout_path, now):
    for segment, before in history_segments(thread_id, rollout_path):
        row = history.execute('''SELECT turn_id,status,started_at FROM thread_turns
            WHERE thread_id=? AND rollout_ordinal<? ORDER BY rollout_ordinal DESC LIMIT 1''',
            (segment, before)).fetchone()
        if not row:
            continue
        last_event = 0
        if row['status'] == 'inProgress':
            event = history.execute('''SELECT created_at_ms FROM thread_items
                WHERE thread_id=? AND rollout_ordinal<? ORDER BY rollout_ordinal DESC LIMIT 1''',
                (segment, before)).fetchone()
            last_event = (event[0] or 0)/1000 if event else 0
        return normalize_turn(row, last_event, now)
    return 'unknown'


def recent_history(history, thread_id, rollout_path):
    page = []
    for segment, before in history_segments(thread_id, rollout_path, inherit=True):
        page = turns(history, segment, attachments, LOCAL_WINDOW-len(page), before=before) + page
        if len(page) >= LOCAL_WINDOW:
            break
    return page


class Observer:
    def __init__(self):
        self.lock = threading.Lock()
        self.cache = None
        self.cached_at = 0

    def snapshot(self):
        registered = creator.registered()
        with self.lock:
            if self.cache and time.monotonic() - self.cached_at < 2:
                return self.cache
            now = time.time()
            state, history = connect('state_5.sqlite'), connect('thread_history_1.sqlite')
            try:
                clause, args = desktop_filter(registered)
                rows = state.execute("SELECT id,rollout_path,substr(coalesce(nullif(name,''),title),1,100) title,updated_at FROM threads WHERE "+clause+" ORDER BY updated_at DESC",args).fetchall()
                threads = []
                for row in rows:
                    t = dict(row)
                    try:
                        status = latest_status(history, t['id'], t['rollout_path'], now)
                    except (OSError, LookupError, ValueError, TypeError):
                        status = 'unknown'
                    threads.append(dict(id=t['id'],title=t['title'] or '新对话',
                                        status=status,updated=t['updated_at']))
                result={'threads':threads,'updatedAt':int(now)}
                self.cache, self.cached_at = result, time.monotonic()
                return result
            finally:
                state.close()
                history.close()

    def detail(self, thread_id, known=''):
        state=connect("state_5.sqlite")
        try:
            check_desktop(state,thread_id,creator.registered())
            rollout = state.execute('SELECT rollout_path FROM threads WHERE id=?', (thread_id,)).fetchone()[0]
        finally:
            state.close()
        history=connect("thread_history_1.sqlite")
        try:
            history.execute("BEGIN")
            page=recent_history(history,thread_id,rollout)
        finally:
            history.close()
        apply_send_times(page, ROOT / '.requests.sqlite')
        archive.merge(thread_id,page)
        return delta(thread_id,page,known)

archive=Archive(ROOT/'.private'/'desktop.sqlite')
observer = Observer()


def codex_executable():
    base = Path(os.environ.get('LOCALAPPDATA', Path.home() / 'AppData/Local')) / 'OpenAI/Codex/bin'
    candidates = list(base.glob('*/codex.exe'))
    if not candidates:
        raise OSError('没有找到本机 Codex 程序')
    return str(max(candidates, key=lambda p: p.stat().st_mtime))


class AppServer:
    """短连接创建空聊天；只关闭本连接启动的进程，不触碰桌面 daemon。"""
    def __enter__(self):
        self.responses = queue.Queue()
        self.sequence = 0
        self.process = subprocess.Popen(
            [codex_executable(), 'app-server', '--listen', 'stdio://'],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding='utf-8', errors='replace',
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        def read():
            try:
                for line in self.process.stdout:
                    try:
                        message = json.loads(line)
                        if 'id' in message and ('result' in message or 'error' in message):
                            self.responses.put(message)
                    except ValueError:
                        continue
            finally:
                self.responses.put(None)
                # A descendant can inherit the pipe after the server exits. Only
                # the reader may close it, so the queue never waits on its lock.
                self.process.stdout.close()
        self.reader = threading.Thread(target=read, daemon=True)
        self.reader.start()
        try:
            self.call('initialize', {'clientInfo': {'name': 'codex_multi_control', 'version': '0.1.0'},
                                     'capabilities': {'experimentalApi': True}})
            self.write({'method': 'initialized'})
            return self
        except Exception:
            self.__exit__(None, None, None)
            raise

    def write(self, message):
        self.process.stdin.write(json.dumps(message, ensure_ascii=False) + '\n')
        self.process.stdin.flush()

    def call(self, method, params):
        self.sequence += 1
        request_id = self.sequence
        self.write({'id': request_id, 'method': method, 'params': params})
        deadline = time.monotonic() + 20
        while True:
            try:
                response = self.responses.get(timeout=max(.001, deadline - time.monotonic()))
            except queue.Empty:
                raise TimeoutError('Codex 接口超时') from None
            if response is None:
                raise OSError('Codex 接口已断开')
            if response.get('id') == request_id:
                if 'error' in response:
                    if 'already has an active writer' in str(response['error']):
                        raise BlockingIOError('桌面端正在占用此对话')
                    raise RuntimeError('Codex 操作未完成，请检查本机 Codex。')
                return response['result']
            if time.monotonic() >= deadline:
                raise TimeoutError('Codex 接口超时')

    def __exit__(self, *_):
        try:
            self.process.stdin.close()
        except OSError:
            pass
        try:
            self.process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        self.reader.join(timeout=.15)
        if self.reader.is_alive():
            queue_log("reader-draining", "-", pid=self.process.pid)


class ThreadNames:
    """持久记录首条文字命名与用户命名，名称通过 Codex 接口同步。"""
    def __init__(self, path):
        self.path = Path(path)
        self.lock = threading.Lock()
        self.entries = json.loads(self.path.read_text('utf-8')) if self.path.exists() else {}

    def save(self):
        temporary = self.path.with_suffix('.tmp')
        temporary.write_text(json.dumps(self.entries, ensure_ascii=False), encoding='utf-8')
        temporary.replace(self.path)

    def pending(self, thread_id):
        with self.lock:
            if thread_id not in self.entries:
                self.entries[thread_id] = {'source': 'pending'}
                self.save()

    def auto_name(self, thread_id, text):
        with self.lock:
            entry = self.entries.get(thread_id, {})
            if entry.get('source') not in ('pending', 'auto_pending') or not text.strip():
                return None
            title = entry.get('title') or ' '.join(text.split())[:15]
            # 接口超时时保留首条消息候选，后续消息不能替换它。
            self.entries[thread_id] = {'source': 'auto_pending', 'title': title}
            self.save()
            with AppServer() as rpc:
                rpc.call('thread/name/set', {'threadId': thread_id, 'name': title})
            self.entries[thread_id] = {'source': 'auto', 'title': title}
            self.save()
            with observer.lock:
                observer.cached_at = 0
            return title

    def rename(self, thread_id, title):
        if not isinstance(title, str) or not title.strip() or len(title.strip()) > 100 or '\0' in title:
            raise ValueError('名称不能为空，最多 100 字')
        if not isinstance(thread_id, str) or not 1 <= len(thread_id) <= 100:
            raise ValueError('聊天 ID 无效')
        title = title.strip()
        MessageSender().validate_thread(thread_id)
        with self.lock:
            # 先记录用户意图，即使接口结果未知，也不允许自动命名覆盖。
            self.entries[thread_id] = {'source': 'manual_pending', 'title': title}
            self.save()
            try:
                with AppServer() as rpc:
                    rpc.call('thread/name/set', {'threadId': thread_id, 'name': title})
            except (OSError, RuntimeError):
                return {'status': 'unknown', 'threadId': thread_id, 'title': title,
                        'note': '重命名结果未确认，请刷新查看；聊天内容和消息队列不受影响。'}
            self.entries[thread_id] = {'source': 'manual', 'title': title}
            self.save()
            with observer.lock:
                observer.cached_at = 0
            return {'status': 'renamed', 'threadId': thread_id, 'title': title, 'note': '名称已更新。'}


class ThreadCreator:
    def __init__(self, registry_path=None, names_store=None):
        self.lock = threading.Lock()
        self.receipts = {}
        self.registry_path = registry_path
        self.names_store = names_store
        self.thread_ids = set(json.loads(registry_path.read_text('utf-8'))) if registry_path and registry_path.exists() else set()

    def registered(self):
        with self.lock:
            return tuple(self.thread_ids)

    def owns(self, thread_id):
        with self.lock:
            return thread_id in self.thread_ids

    def create(self, title, cwd, request_id):
        if not all(isinstance(v, str) for v in (title, cwd, request_id)):
            raise ValueError('名称、工作目录与请求 ID 必须是文本')
        title, cwd = title.strip(), cwd.strip()
        if not title or len(title) > 100 or '\0' in title:
            raise ValueError('对话名称不能为空，最多 100 字')
        if not request_id or len(request_id) > 100:
            raise ValueError('请求 ID 无效')
        if not cwd or '\0' in cwd or not Path(cwd).is_absolute() or not Path(cwd).is_dir():
            raise ValueError('工作目录必须是这台电脑上已存在的绝对目录')
        cwd = str(Path(cwd).resolve())
        signature = (title, cwd)
        with self.lock:
            if request_id in self.receipts:
                previous_signature, receipt = self.receipts[request_id]
                if previous_signature != signature:
                    raise ValueError('同一个请求 ID 不能用于不同的新对话')
                return receipt
            thread_id = None
            attempted = False
            try:
                with AppServer() as rpc:
                    attempted = True
                    thread_id = rpc.call('thread/start', {'cwd': cwd})['thread']['id']
                    # 空聊天需设置名称才会立即持久化；不启动模型轮次。
                    rpc.call('thread/name/set', {'threadId': thread_id, 'name': title})
                self.thread_ids.add(thread_id)
                if self.registry_path:
                    temporary = self.registry_path.with_suffix('.tmp')
                    temporary.write_text(json.dumps(sorted(self.thread_ids)), encoding='utf-8')
                    temporary.replace(self.registry_path)
                if self.names_store:
                    self.names_store.pending(thread_id)
                receipt = {'status': 'created', 'threadId': thread_id, 'title': title, 'cwd': cwd,
                           'note': '对话已创建，可以发送第一条消息。'}
                with observer.lock:
                    observer.cached_at = 0
            except (OSError, RuntimeError) as error:
                if not attempted:
                    raise OSError('无法启动 Codex 创建接口') from error
                receipt = {'status': 'unknown', 'threadId': thread_id,
                           'note': '创建结果未确认，请先刷新聊天列表检查，避免重复创建。'}
            if len(self.receipts) >= 500:
                self.receipts.pop(next(iter(self.receipts)))
            self.receipts[request_id] = (signature, receipt)
            return receipt


def message_id(thread_id, request_id):
    return str(uuid.UUID(bytes=hashlib.sha256((thread_id + ':' + request_id).encode()).digest()[:16]))


def queue_log(event, thread, **fields):
    # Only lifecycle metadata. Never log message bodies, RPC payloads or credentials.
    logger = logging.getLogger("suixing.queue")
    if not logger.handlers:
        try:
            handler = RotatingFileHandler(Path(os.environ.get("CODEX_BRIDGE_LOGS",ROOT)) / ".queue.log", maxBytes=2000000,
                                          backupCount=2, encoding="utf-8", delay=True)
            handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
            logger.addHandler(handler)
            logger.setLevel(logging.INFO)
            logger.propagate = False
        except OSError:
            return
    logger.info("%s %s %s", event, thread, json.dumps(fields, ensure_ascii=False))


def delivery_states(thread_id, tracked):
    """Read actual turn outcomes, including the live branch of a segmented chat."""
    with closing(connect("state_5.sqlite")) as state:
        row = state.execute("SELECT rollout_path FROM threads WHERE id=?", (thread_id,)).fetchone()
    if not row:
        raise LookupError("对话不可用")
    found = {}
    with closing(connect("thread_history_1.sqlite")) as db:
        for segment, before in history_segments(thread_id, row[0]):
            for mid, status in db.execute("""
                SELECT json_extract(i.item_json,'$.clientId'), t.status
                FROM thread_items i JOIN thread_turns t
                ON t.thread_id=i.thread_id AND t.turn_id=i.turn_id
                WHERE i.thread_id=? AND i.item_type='userMessage' AND i.rollout_ordinal<?
                ORDER BY i.rollout_ordinal DESC""", (segment, before)):
                if mid in tracked:
                    found.setdefault(mid, status)
                    if len(found) == len(tracked):
                        return found
    return found


class ThreadRunner:
    """One worker owns this connection. Only wake submissions made by this panel."""
    def __init__(self):
        self.rpc = None
        self.loaded = set()
        self.expected = {}
        self.waiting = set()
        self.finished = {}
        self.login_stamp = None

    @staticmethod
    def _login_stamp():
        # Only observe file metadata. Codex itself owns all credentials.
        try:
            stat = (HOME / 'auth.json').stat()
        except FileNotFoundError:
            return None
        return stat.st_ino, stat.st_mtime_ns, stat.st_size

    def close(self):
        if self.rpc is not None:
            self.rpc.__exit__(None, None, None)
            self.rpc = None
        self.loaded.clear()
        self.expected.clear()
        self.waiting.clear()
        self.finished.clear()

    def settling(self, thread_id, queued):
        expected = self.expected.get(thread_id, set())
        consumed = expected - queued
        if not consumed:
            return False
        states = delivery_states(thread_id, consumed)
        for mid in consumed:
            status = states.get(mid)
            if status in ("completed", "failed", "interrupted"):
                queue_log("terminal", thread_id, mid=mid, status=status)
                self.finished.setdefault(thread_id, set()).add(mid)
                expected.discard(mid)
                self.waiting.discard(mid)
            elif mid not in self.waiting:
                self.waiting.add(mid)
                queue_log("await-turn", thread_id, mid=mid, status=status)
        return bool(expected - queued)

    def step(self, thread_id, tracked, *, confirmed=None):
        if thread_id in self.loaded:
            # A follow-up can be auto-consumed between consecutive polls.
            sent = tracked if confirmed is None else confirmed
            self.expected.setdefault(thread_id, set()).update(sent - self.finished.get(thread_id, set()))
        stamp = self._login_stamp()
        if self.rpc is None or self.rpc.process.poll() is not None:
            self.close()
        elif self.login_stamp != stamp:
            # Never interrupt another conversation when switching accounts.
            for loaded_id in self.loaded:
                status = self.rpc.call('thread/read', {'threadId': loaded_id})['thread']['status']
                if status['type'] == 'active':
                    return '执行中' if loaded_id == thread_id else '等待当前任务结束后刷新登录'
                if self.expected.get(loaded_id):
                    rows = self.rpc.call('thread/queue/list', {'threadId': loaded_id})['data']
                    if self.settling(loaded_id, {row['clientUserMessageId'] for row in rows}):
                        return '等待当前任务结束后刷新登录'
            self.close()
        if self.rpc is None:
            self.rpc = AppServer().__enter__()
            self.login_stamp = stamp
        params = {'threadId': thread_id}
        if thread_id in self.loaded:
            status = self.rpc.call('thread/read', params)['thread']['status']
            if status['type'] == 'active':
                return '执行中'
            if status['type'] == 'notLoaded':
                self.loaded.discard(thread_id)
        queue = self.rpc.call('thread/queue/list', params)['data']
        queued = {row['clientUserMessageId'] for row in queue}
        # Resume can dequeue a message before thread/read reports active. In that
        # interval unsubscribe (or closing the shared server) aborts the new turn.
        if self.settling(thread_id, queued):
            return '等待 Codex 确认执行状态'
        if not queue:
            self.expected.pop(thread_id, None)
            self.finished.pop(thread_id, None)
            if thread_id in self.loaded:
                self.rpc.call('thread/unsubscribe', params)
                self.loaded.discard(thread_id)
            if not self.loaded:
                self.close()
            return None
        head = queue[0]
        if head['clientUserMessageId'] not in tracked:
            # Do not resume a thread with an unrelated submission at the head.
            return '等待前面的消息'
        if thread_is_running(thread_id):
            return '等待当前任务结束'
        self.expected.setdefault(thread_id, set()).update(queued & tracked)
        if thread_id not in self.loaded:
            queue_log("resume", thread_id, mid=head['clientUserMessageId'])
            status = self.rpc.call('thread/resume', {**params, 'excludeTurns': True})['thread']['status']
            self.loaded.add(thread_id)
            if status['type'] != 'idle':
                return '执行中'
            # Resume can itself start the queued turn. Recheck on the next tick.
            return '正在启动'
        queue_log("start", thread_id, mid=head['clientUserMessageId'])
        self.rpc.call('thread/queue/start', {**params, 'queuedSubmissionId': head['id']})
        return '执行中'


def message_text(text, remote_app):
    # Keep the hint out of user input validation, titles and request deduplication.
    if not remote_app or text == APP_NOTICE or text.endswith('\n' + APP_NOTICE):
        return text
    return text.rstrip('\r\n') + '\n' + APP_NOTICE if text.strip() else APP_NOTICE


def submit(thread_id, request_id, inputs):
    mid = message_id(thread_id, request_id)
    attempted = False
    try:
        with AppServer() as rpc:
            attempted = True
            rpc.call('thread/queue/add', {'threadId': thread_id, 'clientUserMessageId': mid, 'input': inputs})
        status, note = 'queued', '已排队，等待 Codex 执行'
    except (OSError, RuntimeError):
        if not attempted:
            raise OSError('无法启动 Codex 投递接口') from None
        status, note = 'unknown', '投递结果未确认，请同步查看，避免重复发送。'
    queue_log("submit", thread_id, mid=mid, status=status)
    return {'status': status, 'threadId': thread_id, 'requestId': request_id,
            'clientId': mid, 'note': note, 'warning': status != 'queued', 'submittedAt': time.time()}


class MessageSender:
    def __init__(self):
        self.lock = threading.Lock()
        self.receipts = {}

    def validate_thread(self, thread_id):
        db = connect('state_5.sqlite')
        try:
            check_desktop(db,thread_id,creator.registered())
        finally:
            db.close()

    def send(self, thread_id, text, request_id, *, remote_app=False):
        if not all(isinstance(v, str) for v in (thread_id, text, request_id)):
            raise ValueError('聊天、消息与请求 ID 必须是文本')
        if not text.strip() or len(text) > 8000 or '\0' in text:
            raise ValueError('消息不能为空，最多 8000 字，不能含空字符')
        if not thread_id or len(thread_id) > 100 or not request_id or len(request_id) > 100:
            raise ValueError('聊天或请求 ID 无效')
        key = (thread_id, request_id)
        with self.lock:
            if key in self.receipts:
                return self.receipts[key]
            self.validate_thread(thread_id)
            receipt = submit(thread_id, request_id, [
                {'type': 'text', 'text': message_text(text, remote_app), 'text_elements': []}])
            if len(self.receipts) >= 500:
                self.receipts.pop(next(iter(self.receipts)))
            self.receipts[key] = receipt
            return receipt


def thread_is_running(thread_id):
    state = connect('state_5.sqlite')
    try:
        row = state.execute('SELECT rollout_path FROM threads WHERE id=?', (thread_id,)).fetchone()
        if not row:
            raise LookupError('对话不可用')
    finally:
        state.close()
    history = connect('thread_history_1.sqlite')
    try:
        return latest_status(history, thread_id, row[0], time.time()) == 'running'
    finally:
        history.close()


class ImageMessageSender:
    def __init__(self, store):
        self.store = store
        self.lock = threading.Lock()
        self.receipts = {}

    def send(self, thread_id, text, image_ids, request_id, *, remote_app=False):
        if not all(isinstance(v, str) for v in (thread_id, text, request_id)):
            raise ValueError('聊天、消息与请求 ID 必须是文本')
        if not thread_id or len(thread_id) > 100 or not request_id or len(request_id) > 100:
            raise ValueError('聊天或请求 ID 无效')
        if len(text) > 8000 or '\0' in text:
            raise ValueError('消息最多 8000 字，不能含空字符')
        inputs = self.store.resolve(thread_id, image_ids)
        if remote_app or text.strip():
            inputs.insert(0, {'type': 'text', 'text': message_text(text, remote_app), 'text_elements': []})
        signature = (text, tuple(image_ids))
        key = (thread_id, request_id)
        with self.lock:
            if key in self.receipts:
                previous, receipt = self.receipts[key]
                if previous != signature:
                    raise ValueError('相同请求 ID 不能发送不同的图片消息')
                return receipt
            MessageSender().validate_thread(thread_id)
            self.store.record(message_id(thread_id, request_id), image_ids)
            receipt = submit(thread_id, request_id, inputs)
            if len(self.receipts) >= 500:
                self.receipts.pop(next(iter(self.receipts)))
            self.receipts[key] = (signature, receipt)
            return receipt


sender = MessageSender()
image_sender = ImageMessageSender(attachments)
names = ThreadNames(ROOT / '.thread-names.json')
creator = ThreadCreator(ROOT / '.panel-threads.json', names)
runner = ThreadRunner()
atexit.register(runner.close)
