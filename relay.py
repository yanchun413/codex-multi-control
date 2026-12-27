"""有界反向长轮询中继。不会主动重发已交给设备的任务。"""
import hashlib
import json
import re
import secrets
import threading
import time
from collections import deque
from pathlib import Path


class Offline(Exception):
    pass


class Conflict(ValueError):
    pass


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')
    # Windows 杀毒/索引服务可能短暂持有目标文件，允许有界重试原子替换。
    for attempt in range(6):
        try:
            tmp.replace(path)
            break
        except PermissionError:
            if attempt == 5:
                raise
            time.sleep(.05 * (attempt + 1))


class Relay:
    def __init__(self, path, online_seconds=45, max_jobs=256, max_body_bytes=16 * 1024 * 1024,
                 max_result_bytes=16 * 1024 * 1024, receipt_seconds=600):
        self.path = Path(path)
        self.cv = threading.Condition()
        self.online_seconds = online_seconds
        self.max_jobs = max_jobs
        self.max_body_bytes = max_body_bytes
        self.max_result_bytes = max_result_bytes
        self.receipt_seconds = receipt_seconds
        self.devices = json.loads(self.path.read_text('utf-8')) if self.path.exists() else {}
        self.seen = {}
        self.jobs = {}
        self.pending = {}
        self.dedup = {}

    def register(self, device_id, name, token):
        if not isinstance(device_id, str) or not re.fullmatch('[a-zA-Z0-9_-]{3,80}', device_id):
            raise ValueError('设备 ID 无效')
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 60:
            raise ValueError('设备名称为 1 至 60 字')
        with self.cv:
            if device_id in self.devices:
                self.authenticate(device_id, token)
            elif len(self.devices) >= 20:
                raise ValueError('最多接入 20 台电脑')
            token = token or secrets.token_urlsafe(40)
            updated = {**self.devices, device_id: {'id': device_id, 'name': name.strip(),
                                       'tokenHash': hashlib.sha256(token.encode()).hexdigest()}}
            atomic_json(self.path, updated)
            self.devices = updated
            self.seen[device_id] = {'time': time.time(), 'info': {}}
            return {'id': device_id, 'token': token}

    def manage(self, device_id, name=None, enabled=None):
        with self.cv:
            if device_id not in self.devices:
                raise LookupError('电脑不存在')
            item = dict(self.devices[device_id])
            if name is not None:
                if not isinstance(name,str) or not 1 <= len(name.strip()) <= 40:
                    raise ValueError('请输入 1 至 40 字的名称')
                item['name'] = name.strip()
            if enabled is not None:
                if not isinstance(enabled,bool):
                    raise ValueError('开关无效')
                item['disabled'] = not enabled
            updated = {**self.devices, device_id:item}
            atomic_json(self.path,updated)
            self.devices = updated
            if item.get('disabled'):
                self.seen.pop(device_id,None)
                self.cv.notify_all()

    def authenticate(self, device_id, token):
        if self.devices.get(device_id,{}).get('disabled'):
            raise PermissionError('设备已停用')
        expected = self.devices.get(device_id, {}).get('tokenHash', '')
        if not expected or not isinstance(token, str) or not secrets.compare_digest(
                expected, hashlib.sha256(token.encode()).hexdigest()):
            raise PermissionError('设备认证失败，请重新连接')

    def listing(self):
        with self.cv:
            now = time.time()
            return [{'id': d['id'], 'name': d['name'],
                     'online': now - self.seen.get(d['id'], {}).get('time', 0) < self.online_seconds,
                     'lastSeen': self.seen.get(d['id'], {}).get('time'),
                     **self.seen.get(d['id'], {}).get('info', {})} for d in self.devices.values()]

    def request(self, device_id, method, path, body, timeout=65):
        with self.cv:
            self.cleanup()
            if self.devices.get(device_id,{}).get('disabled') or device_id not in self.devices or time.time() - self.seen.get(device_id, {}).get('time', 0) >= self.online_seconds:
                raise Offline('目标电脑离线，请确认接入程序正在运行、电脑未休眠')
            request_id = body.get('requestId') if method == 'POST' and isinstance(body, dict) else None
            if method == 'POST' and (not isinstance(request_id, str) or not 1 <= len(request_id) <= 100):
                raise ValueError('写入操作需要 1 至 100 字符的请求 ID')
            signature = hashlib.sha256(json.dumps([method, path, body], sort_keys=True, ensure_ascii=False).encode()).hexdigest()
            key = (device_id, request_id) if request_id else None
            if key and key in self.dedup:
                job_id, previous = self.dedup[key]
                if previous != signature:
                    raise Conflict('同一请求 ID 不能用于不同操作')
                job = self.jobs[job_id]
            else:
                active = [j for j in self.jobs.values() if not j['done']]
                size = len(json.dumps(body, ensure_ascii=False).encode('utf-8')) if body is not None else 0
                if (len(self.jobs) >= self.max_jobs or len(active) >= 32
                        or sum(j['device'] == device_id for j in active) >= 8
                        or sum(j['size'] for j in active) + size > self.max_body_bytes):
                    raise Offline('目标电脑请求较多，请稍后再试')
                job_id = secrets.token_hex(16)
                job = {'id': job_id, 'device': device_id, 'method': method, 'path': path, 'body': body,
                       'expires': time.time() + min(timeout, 65), 'done': False, 'result': None,
                       'dispatched': False, 'size': size, 'resultSize': 0}
                self.jobs[job_id] = job
                self.pending.setdefault(device_id, deque()).append(job_id)
                if key:
                    self.dedup[key] = (job_id, signature)
                self.cv.notify_all()
            while not job['done']:
                remaining = job['expires'] - time.time()
                if remaining <= 0:
                    self.expire(job)
                    break
                self.cv.wait(remaining)
            result = job['result']
            if not key:
                self.jobs.pop(job['id'], None)
            return result

    def expire(self, job):
        job['done'] = True
        job['result'] = {'status': 504, 'data': {'error':
            '云端等待超时，执行结果未知。请先查看聊天，避免重复提交。' if job['dispatched'] else
            '目标电脑未领取请求，本次未执行，请检查连接。'}}
        job['body'] = None
        job['size'] = 0
        job['finishedAt'] = time.time()
        self.cv.notify_all()

    def cleanup(self):
        with self.cv:
            now = time.time()
            for job in self.jobs.values():
                if not job['done'] and job['expires'] <= now:
                    self.expire(job)
            cutoff = now - self.receipt_seconds
            expired = {i for i, j in self.jobs.items() if j['done'] and j.get('finishedAt', j['expires']) < cutoff}
            for job_id in expired:
                del self.jobs[job_id]
            self.dedup = {k: v for k, v in self.dedup.items() if v[0] not in expired}
            self.pending = {device: deque(i for i in ids if i in self.jobs and not self.jobs[i]['done'])
                            for device, ids in self.pending.items()}
            self.pending = {device: ids for device, ids in self.pending.items() if ids}
            self.seen = {device: seen for device, seen in self.seen.items() if now - seen['time'] < 86400}

    def poll(self, device_id, token, info, wait=20, capacity=4):
        with self.cv:
            self.authenticate(device_id, token)
            self.cleanup()
            # 链接只允许私网 HTTP 地址；浏览器仍需主动选择直连。
            urls = info.get('localUrls', []) if isinstance(info, dict) else []
            from urllib.parse import urlparse
            import ipaddress
            safe_urls = []
            for url in urls[:8] if isinstance(urls, list) else []:
                try:
                    if not isinstance(url, str) or len(url) > 512:
                        continue
                    parsed = urlparse(url)
                    ip = ipaddress.ip_address(parsed.hostname)
                    if (parsed.scheme == 'http' and ip.is_private and not ip.is_loopback and not parsed.username
                            and parsed.path in ('', '/') and not parsed.query and not parsed.fragment):
                        safe_urls.append(url)
                except (ValueError, TypeError):
                    pass
            self.seen[device_id] = {'time': time.time(), 'info': {'localUrls': safe_urls}}
            end = time.monotonic() + wait
            while not self.pending.get(device_id) and time.monotonic() < end:
                self.cv.wait(end - time.monotonic())
                self.authenticate(device_id,token)
            result = []
            pending = self.pending.setdefault(device_id, deque())
            while pending and len(result) < max(0, min(4, capacity)):
                job = self.jobs.get(pending.popleft())
                if not job or job['done'] or job['expires'] <= time.time():
                    continue
                job['dispatched'] = True
                result.append({k: job[k] for k in ('id', 'method', 'path', 'body', 'expires')})
            return result

    def complete(self, device_id, token, job_id, result):
        with self.cv:
            self.authenticate(device_id, token)
            job = self.jobs.get(job_id)
            if not job or job['device'] != device_id:
                raise LookupError('请求不存在')
            if not job['done']:
                size = len(json.dumps(result, ensure_ascii=False).encode('utf-8'))
                if size + sum(j['resultSize'] for j in self.jobs.values()) > self.max_result_bytes:
                    result = {'status': 503, 'data': {'error': '回传数据达到内存限额，请稍后刷新；写入结果请先查看聊天，勿重复提交。'}}
                    size = 0
                job['result'] = result
                job['resultSize'] = size
                job['body'] = None
                job['size'] = 0
                job['done'] = True
                job['finishedAt'] = time.time()
                self.cv.notify_all()
