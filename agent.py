"""电脑端：复用稳定 Codex 接口，主动领取云端任务。"""
import base64
import concurrent.futures
from contextlib import closing
import hashlib
import json
import sqlite3
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from relay import atomic_json
from sync import REPLY_OPEN


class PanelPins:
    """网页独立置顶；不读取或写入 Codex 原生置顶。"""
    MAX_PINS = 200

    def __init__(self, path):
        self.path = Path(path)
        self.lock = threading.Lock()
        saved = json.loads(self.path.read_text('utf-8')) if self.path.exists() else {}
        self.ids = saved.get('ids', [])
        self.revision = saved.get('revision', 0)
        if (not isinstance(self.ids, list) or len(self.ids) > self.MAX_PINS
                or any(not isinstance(i, str) or not 1 <= len(i) <= 100 or '\0' in i for i in self.ids)
                or len(set(self.ids)) != len(self.ids) or type(self.revision) is not int or self.revision < 0):
            raise ValueError('网页置顶数据无效，请检查 .panel-pins.json')

    def snapshot(self):
        with self.lock:
            return {'panelPins': list(self.ids), 'panelPinsRevision': self.revision}

    def set(self, thread_id, pinned):
        if not isinstance(thread_id, str) or not 1 <= len(thread_id) <= 100 or '\0' in thread_id or type(pinned) is not bool:
            raise ValueError('聊天 ID 或置顶状态无效')
        with self.lock:
            ids = [i for i in self.ids if i != thread_id]
            if pinned:
                if thread_id in self.ids:
                    ids = list(self.ids)
                else:
                    if len(ids) >= self.MAX_PINS:
                        raise ValueError('网页置顶最多 200 个，请先取消部分置顶')
                    ids.insert(0, thread_id)
            if ids != self.ids:
                revision = self.revision + 1
                atomic_json(self.path, {'ids': ids, 'revision': revision})
                self.ids, self.revision = ids, revision
            return {'status': 'pinned' if pinned else 'unpinned', 'threadId': thread_id,
                    'pinned': pinned, 'panelPins': list(self.ids), 'panelPinsRevision': self.revision}


def cloud_call(config, path, body, timeout=35):
    url = config['hubUrl'].rstrip('/') + '/' + path.lstrip('/')
    if urlparse(url).scheme != 'https' and not config.get('testAllowHttp'):
        raise ValueError('云连接必须使用 HTTPS')
    request = urllib.request.Request(url, json.dumps(body,ensure_ascii=False).encode(),
        {'Content-Type': 'application/json', 'Authorization': 'Bearer ' + config['deviceToken']})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read(32 * 1024 * 1024))
    except urllib.error.HTTPError as error:
        raise RuntimeError('云端请求被拒绝（HTTP %d）' % error.code) from None


class Operations:
    def __init__(self, directory, core_module=None):
        if core_module is None:
            import core as core_module
        self.core = core_module
        self.default_cwd = r'C:\Users\Public'
        self.wake = threading.Event()
        self.progress = {}
        self.retry_at = {}
        self.confirmed = set()
        self.journal = Path(directory) / '.requests.sqlite'
        self.pins = PanelPins(Path(directory) / '.panel-pins.json')
        self.lock = threading.Lock()
        with closing(sqlite3.connect(self.journal)) as db:
            db.execute('CREATE TABLE IF NOT EXISTS receipts (id TEXT PRIMARY KEY, signature TEXT, result TEXT, created REAL)')
            db.execute('CREATE TABLE IF NOT EXISTS queue_watch(thread TEXT,mid TEXT PRIMARY KEY)')
            db.commit()

    def start_queue(self, stop):
        def run():
            while not stop.is_set():
                try:
                    self.pump()
                except Exception as error:
                    # Keep the only watcher alive. No message is submitted again.
                    if hasattr(self.core, 'queue_log'):
                        self.core.queue_log('pump-error', '-', error=type(error).__name__)
                self.wake.wait(2)
                self.wake.clear()
        threading.Thread(target=run, name='codex-queue-watch', daemon=True).start()

    def pump(self):
        # Snapshot only committed requests. Never block new sends on a resume RPC.
        with self.lock, closing(sqlite3.connect(self.journal)) as db:
            jobs = {}
            confirmed = self.confirmed.copy()
            for thread, mid in db.execute('SELECT thread,mid FROM queue_watch ORDER BY rowid'):
                jobs.setdefault(thread, set()).add(mid)
        for thread, tracked in jobs.items():
            if time.monotonic() < self.retry_at.get(thread, 0):
                continue
            try:
                self.core.sender.validate_thread(thread)
                state = self.core.runner.step(thread, tracked, confirmed=tracked & confirmed)
            except BlockingIOError:
                state = '桌面端占用中，释放后自动继续'
                self.retry_at[thread] = time.monotonic() + 5
            except Exception as error:
                # Only an explicit missing conversation ends a watch. KeyError
                # and IndexError are LookupError subclasses too, e.g. a bad RPC.
                if type(error) is LookupError:
                    state = None
                else:
                    if hasattr(self.core, 'queue_log'):
                        self.core.queue_log('retry', thread, error=type(error).__name__)
                    state = '等待 Codex 恢复，自动重试中'
                    self.retry_at[thread] = time.monotonic() + 5
            if state != self.progress.get(thread) and hasattr(self.core, 'queue_log'):
                self.core.queue_log('watch', thread, state=state, count=len(tracked))
            if state is not None:
                self.progress[thread] = state
                continue
            self.progress.pop(thread, None)
            self.retry_at.pop(thread, None)
            with self.lock, closing(sqlite3.connect(self.journal)) as db:
                self.confirmed.difference_update(tracked)
                db.executemany('DELETE FROM queue_watch WHERE thread=? AND mid=?',
                               [(thread, mid) for mid in tracked])
                db.commit()

    def execute(self, method, path, body):
        parsed = urlparse(path)
        allowed = {'GET': ('/api/threads', '/api/detail', '/api/uploads'),
                   'POST': ('/api/threads', '/api/threads/rename', '/api/threads/pin', '/api/messages', '/api/uploads')}
        if parsed.scheme or parsed.netloc or parsed.path not in allowed.get(method, ()):
            return {'status': 400, 'data': {'error': '不支持的设备操作'}}
        try:
            if method == 'GET':
                return self.dispatch(method, parsed, body)
            if not isinstance(body, dict) or not isinstance(body.get('requestId'), str) or not 1 <= len(body['requestId']) <= 100:
                raise ValueError('写入操作需要有效请求 ID')
            message = parsed.path == '/api/messages'
            if message and ('questionReply' in body or str(body.get('text','')).lstrip().startswith(REPLY_OPEN)):
                raise ValueError('请在电脑端 Codex 回答此问题，手机不会代发排队消息。')
            signature = hashlib.sha256(json.dumps([path, body], sort_keys=True).encode()).hexdigest()
            # 单个电脑的写操作串行；请求先落盘，崩溃后返回未知，绝不盲目重执行。
            with self.lock, closing(sqlite3.connect(self.journal)) as db:
                previous = db.execute('SELECT signature,result FROM receipts WHERE id=?', (body['requestId'],)).fetchone()
                if previous:
                    if previous[0] != signature:
                        raise ValueError('同一请求 ID 不能发送不同内容')
                    return json.loads(previous[1]) if previous[1] else {'status': 409, 'data': {
                        'error': '此前操作执行结果未知，请查看聊天，避免重复提交。'}}
                if message and hasattr(self.core, 'message_id'):
                    thread = body.get('threadId')
                    if not isinstance(thread, str) or not 1 <= len(thread) <= 100:
                        raise ValueError('聊天 ID 无效')
                    db.execute('INSERT INTO queue_watch VALUES(?,?)',
                               (thread, self.core.message_id(thread, body['requestId'])))
                db.execute('INSERT INTO receipts VALUES (?,?,NULL,?)', (body['requestId'], signature, time.time()))
                db.commit()
                try:
                    result = self.dispatch(method, parsed, body)
                except Exception:
                    # 未知错误保留 started 记录，不自动重试写操作。
                    raise
                db.execute('UPDATE receipts SET result=? WHERE id=?', (json.dumps(result), body['requestId']))
                db.commit()
                if message:
                    data = result.get('data', {})
                    if data.get('status') == 'queued' and data.get('clientId'):
                        self.confirmed.add(data['clientId'])
                    self.wake.set()
                return result
        except (ValueError, TypeError, KeyError) as error:
            return {'status': 400, 'data': {'error': str(error)}}
        except LookupError as error:
            return {'status': 404, 'data': {'error': str(error)}}
        except (OSError, sqlite3.Error, RuntimeError):
            return {'status': 503, 'data': {'error': '无法访问这台电脑的 Codex，请确认已安装、登录并有聊天数据。写入结果请查看聊天确认。'}}

    def dispatch(self, method, parsed, body):
        c = self.core
        query = parse_qs(parsed.query)
        if method == 'GET':
            if parsed.path == '/api/threads':
                snapshot=c.observer.snapshot()
                pins=self.pins.snapshot()
                visible={t['id'] for t in snapshot['threads']}
                pins['panelPins']=[t for t in pins['panelPins'] if t in visible]
                return {'status': 200, 'data': {**snapshot, **pins}}
            if parsed.path == '/api/detail':
                thread = query.get('id', [''])[0]
                data = c.observer.detail(thread, query.get('known',[''])[0])
                return {'status': 200, 'data': {**data, 'queueState': self.progress.get(thread)}}
            meta=c.attachments.metadata(query.get('id',[''])[0])
            c.sender.validate_thread(meta['threadId'])
            raw, mime = c.attachments.read(query.get('id', [''])[0])
            return {'status': 200, 'binary': base64.b64encode(raw).decode(), 'mime': mime}
        if parsed.path == '/api/threads':
            result = c.creator.create('新对话', self.default_cwd, body.get('requestId'))
            return {'status': 201 if result['status'] == 'created' else 200, 'data': result}
        if parsed.path == '/api/threads/rename':
            return {'status': 200, 'data': c.names.rename(body.get('threadId'), body.get('title'))}
        if parsed.path == '/api/threads/pin':
            thread_id, pinned = body.get('threadId'), body.get('pinned')
            if not isinstance(thread_id, str) or not 1 <= len(thread_id) <= 100 or '\0' in thread_id or type(pinned) is not bool:
                raise ValueError('聊天 ID 或置顶状态无效')
            if pinned:
                c.sender.validate_thread(thread_id)
            return {'status': 200, 'data': self.pins.set(thread_id, pinned)}
        if parsed.path == '/api/uploads':
            c.sender.validate_thread(body.get('threadId'))
            result = c.attachments.save(body.get('threadId'), body.get('name'), body.get('mime'), body.get('data'))
            return {'status': 201, 'data': result}
        images = body.get('imageIds', [])
        if not isinstance(images, list):
            raise ValueError('图片列表无效')
        remote_app = body.get('remoteApp') is True
        thread, text, request = body.get('threadId'), body.get('text', ''), body.get('requestId')
        result = dict(c.image_sender.send(thread, text, images, request, remote_app=remote_app)
                      if images else c.sender.send(thread, text, request, remote_app=remote_app))
        if result['status'] == 'queued':
            try:
                title = c.names.auto_name(thread, text)
                if title:
                    result['title'] = title
            except (OSError, RuntimeError):
                result['note'] += ' 自动命名未完成，可稍后重命名；消息已入队，请勿重复发送。'
        return {'status': 202 if result['status'] == 'queued' else 200, 'data': result}


class Connector:
    def __init__(self, config, operations, local_urls):
        self.config, self.operations, self.local_urls = config, operations, local_urls
        self.status = '尚未连接'
        self.stop = threading.Event()
        self.executor = concurrent.futures.ThreadPoolExecutor(max_workers=4)
        self.futures = set()

    def start(self):
        threading.Thread(target=self.run, daemon=True).start()

    def process(self, job):
        if job['expires'] <= time.time():
            result = {'status': 504, 'data': {'error': '请求已经过期，本次未执行'}}
        else:
            result = self.operations.execute(job['method'], job['path'], job.get('body'))
        # 仅重试回执，不重试执行。
        for attempt in range(3):
            try:
                cloud_call(self.config, 'bridge/result', {'deviceId': self.config['deviceId'],
                    'jobId': job['id'], 'result': result}, timeout=25)
                break
            except (OSError, RuntimeError, ValueError):
                self.stop.wait(1 + attempt)

    def run(self):
        delay = 1
        while not self.stop.is_set():
            try:
                self.futures = {f for f in self.futures if not f.done()}
                capacity = 4 - len(self.futures)
                if not capacity:
                    self.stop.wait(.2)
                    continue
                jobs = cloud_call(self.config, 'bridge/poll', {'deviceId': self.config['deviceId'],
                    'info': {'localUrls': self.local_urls}, 'capacity': capacity})['jobs']
                self.status, delay = '云端已连接', 1
                for job in jobs:
                    self.futures.add(self.executor.submit(self.process, job))
            except (OSError, RuntimeError, ValueError):
                self.status = '云端暂不可达，正在重连；本机仍可使用'
                self.stop.wait(delay)
                delay = min(delay * 2, 20)
