"""Codex 多端控制：同一入口程序支持云中继和 Windows 本地节点。仅标准库。"""
import argparse
import base64
import ipaddress
import json
import os
import secrets
import shutil
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

from relay import Relay, Offline, atomic_json
from security import Auth, SESSION_SECONDS
from windowcache import WindowCache
from sharedqueue import Handoff

STATIC = {'/': ('home.html','text/html'), '/manage': ('admin.html','text/html'),
          '/manage/': ('admin.html','text/html'), '/admin.js':('admin.js','text/javascript'),
          '/admin.css':('admin.css','text/css'), '/home.css':('home.css','text/css'),
          '/home.js':('home.js','text/javascript'), '/mark.svg':('mark.svg','image/svg+xml'),
          '/qr.svg':('qr.svg','image/svg+xml')}

ROOT = Path(__file__).resolve().parent
MAX_BODY = 12 * 1024 * 1024


class Busy(Exception):
    pass


class ByteBudget:
    def __init__(self, limit):
        self.limit, self.used = limit, 0
        self.lock = threading.Lock()

    def acquire(self, size):
        with self.lock:
            if self.used + size > self.limit:
                return False
            self.used += size
            return True

    def release(self, size):
        with self.lock:
            self.used -= size


def local_addresses():
    addresses = {'127.0.0.1'}
    primary = None
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(('8.8.8.8', 80))
            primary = probe.getsockname()[0]
    except OSError:
        pass
    for result in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
        ip = result[4][0]
        if ipaddress.ip_address(ip).is_private and not ip.startswith('169.254.'):
            addresses.add(ip)
    return sorted(addresses, key=lambda ip: (ip != primary, ip))


class Runtime:
    def __init__(self, config, directory=ROOT, operations=None):
        self.config = config
        self.company = config.get('companyDevice')
        self.directory = Path(directory)
        self.mode = config['mode']
        self.auth = Auth(config['account'], session_file=self.directory / '.private' / 'sessions.json')
        self.prefix = config.get('publicPrefix', '/')
        self.origin = config.get('publicOrigin')
        self.addresses = config.get('localAddresses') or local_addresses()
        self.urls = [f'http://{ip}:{config["port"]}' for ip in self.addresses if ip != '127.0.0.1'] if self.mode == 'agent' else []
        self.connector = None
        self.remote_devices = []
        self.maintenance_stop = threading.Event()
        if self.mode == 'hub':
            self.window = WindowCache(config.get("syncTtlHours",6))
            self.relay = Relay(self.directory / '.devices.json')
            self.handoff = Handoff(self.directory / ".private" / "handoff.json", ttl=config.get("syncTtlHours", 6)*3600)
            self.codes = {}
            self.windows = {self.company:self.window}
            self.allowed = self.directory / '.paired.json'
            self.paired = set(json.loads(self.allowed.read_text('utf8'))) if self.allowed.exists() else set()
            if self.company:
                self.paired.add(self.company)
        else:
            from agent import Operations, Connector
            self.operations = operations or Operations(self.directory)
            if config.get('hubUrl') and config.get('deviceToken'):
                self.connector = Connector(config, self.operations, self.urls)

    def maintain(self):
        self.auth.cleanup()
        if self.mode == 'hub':
            self.relay.cleanup()
            self.handoff.cleanup()
            with self.relay.cv:
                caches=list(self.windows.values())
            for cache in caches: cache.cleanup()

    def start_maintenance(self):
        def run():
            while not self.maintenance_stop.wait(self.config.get('cleanupSeconds', 30)):
                self.maintain()
        self.maintenance_thread = threading.Thread(target=run, name='resource-cleanup', daemon=True)
        self.maintenance_thread.start()

    def manager(self, path, body):
        with self.relay.cv:
            if path == '/api/manage/pair':
                code = secrets.token_hex(8)
                self.codes = {code:time.monotonic()+600}
                return {'code':code}
            if path == '/api/manage/device':
                key = body.get('device')
                if key not in self.paired:
                    raise LookupError('未配对')
                self.relay.manage(key,body.get('name'),body.get('enabled'))
                self.windows.pop(key,None)
                return self.devices(True)
            raise LookupError('接口不存在')

    def pair(self, body):
        with self.relay.cv:
            code = str(body.get('code','')).strip()
            if self.codes.pop(code,0) <= time.monotonic():
                raise PermissionError('配对码无效或已过期')
            device = 'pc-'+secrets.token_hex(10)
            result = self.relay.register(device,body.get('name'),None)
            self.relay.seen.pop(device,None)
            paired = self.paired | {device}
            atomic_json(self.allowed,sorted(paired))
            self.paired = paired
            return result

    def devices(self, admin=False):
        if self.mode == 'hub':
            with self.relay.cv:
                listing=[]
                for d in self.relay.listing():
                    key = d['id']
                    if self.company and key != self.company and key not in self.paired: continue
                    enabled = not self.relay.devices[key].get('disabled')
                    if not enabled and not admin: continue
                    listing.append(dict(id=key,name=d['name'],online=enabled and d['online'],
                                        enabled=enabled,lastSeen=d['lastSeen']))
                return {'devices':listing,'default':self.company,'localId':None,'cloudStatus':'云中继服务运行中'}
        local = {'id': self.config['deviceId'], 'name': self.config['deviceName'], 'online': True,
                 'local': True, 'localUrls': self.urls, 'lastSeen': time.time()}
        result = []
        if self.connector:
            try:
                from agent import cloud_call
                result = cloud_call(self.config, 'bridge/devices', {'deviceId': self.config['deviceId']}, timeout=5)['devices']
                self.remote_devices = result
            except (OSError, RuntimeError, ValueError):
                result = [{**d, 'online': False} for d in self.remote_devices]
        return {'devices': [local] + [d for d in result if d['id'] != local['id']], 'localId': local['id'],
                'cloudStatus': self.connector.status if self.connector else '本地模式，尚未接入云端', 'hubUrl': self.config.get('hubUrl')}

    def route(self, device_id, method, path, body):
        if self.mode == 'hub':
            if self.company:
                if (device_id!=self.company and device_id not in self.paired) or self.relay.devices.get(device_id,{}).get('disabled'):
                    raise LookupError('电脑未配对或已停用')
                if method == 'GET' and urlparse(path).path == '/api/detail':
                    with self.relay.cv:
                        if device_id not in self.windows:
                            self.windows[device_id] = WindowCache(self.config.get('syncTtlHours',6))
                        cache = self.windows[device_id]
                    return cache.fetch(path, lambda p:self.relay.request(device_id, method, p, None))
            return self.relay.request(device_id, method, path, body)
        if device_id == self.config['deviceId']:
            return self.operations.execute(method, path, body)
        if not self.connector:
            raise Offline('尚未连接云端，无法控制其他电脑')
        from agent import cloud_call
        return cloud_call(self.config, 'bridge/route', {'deviceId': self.config['deviceId'],
            'target': device_id, 'method': method, 'path': path, 'body': body}, timeout=75)


def valid_operation(method, path):
    parsed = urlparse(path)
    return (len(path) < 1000 and not parsed.netloc and not parsed.scheme and parsed.path in
            {'GET': ('/api/threads', '/api/detail', '/api/uploads'),
             'POST': ('/api/threads', '/api/threads/rename', '/api/threads/pin', '/api/messages', '/api/uploads')}.get(method, ()))


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def setup(self):
        super().setup()
        self.connection.settimeout(15)

    @property
    def app(self):
        return self.server.runtime

    def log_message(self, *_):
        pass

    def origin_ok(self):
        expected = self.app.origin or ('http://' + self.headers.get('Host', ''))
        return self.headers.get('Origin') == expected

    def host_ok(self):
        host = self.headers.get('Host', '')
        if self.app.origin:
            return host == urlparse(self.app.origin).netloc
        allowed = [f'{ip}:{self.app.config["port"]}' for ip in self.app.addresses]
        allowed.append('localhost:' + str(self.app.config['port']))
        return host in allowed

    def respond(self, data, status=200, mime='application/json; charset=utf-8', cookie=None, download=None):
        if not isinstance(data, bytes):
            data = json.dumps(data, ensure_ascii=False).encode('utf-8')
        self.response_headers(len(data), status, mime, cookie, download)
        self.wfile.write(data)

    def response_headers(self, size, status, mime, cookie=None, download=None):
        self.send_response(status)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(size))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Vary','User-Agent')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; base-uri 'self'; frame-ancestors 'none'; form-action 'self'")
        if cookie:
            self.send_header('Set-Cookie', cookie)
        if download:
            self.send_header('Content-Disposition', 'attachment; filename="' + download + '"')
        self.end_headers()

    def download_package(self, package):
        with package.open('rb') as stream:
            self.response_headers(os.fstat(stream.fileno()).st_size, 200, 'application/vnd.android.package-archive' if package.suffix=='.apk' else 'application/zip', download=package.name)
            shutil.copyfileobj(stream, self.wfile, 64 * 1024)

    def read_body(self):
        size = int(self.headers.get('Content-Length', '0'))
        if not 0 < size <= MAX_BODY or self.headers.get('Transfer-Encoding'):
            self.close_connection = True
            raise ValueError('请求大小无效（最大 12 MB）')
        if not self.server.body_budget.acquire(size):
            self.close_connection = True
            raise Busy('服务器正在传输较大数据，请稍后重试')
        self.body_reservation = size
        body = json.loads(self.rfile.read(size))
        if not isinstance(body, dict):
            raise ValueError('请求格式无效')
        return body

    def do_GET(self):
        self.handle_request('GET')

    def do_POST(self):
        self.handle_request('POST')

    def handle_request(self, method):
        self.connection.settimeout(85)
        self.body_reservation = 0
        try:
            if not self.host_ok():
                return self.respond({'error': '访问地址不受信任'}, 403)
            parsed = urlparse(self.path)
            path = parsed.path
            if method == 'GET' and path == '/api/health':
                return self.respond({'app': 'codex-multi-control', 'version':'3.0.8', 'mode': self.app.mode})
            static = STATIC
            if method == 'GET' and path in ('/', '/admin/', '/manage/') and 'CodexDeskAndroid/' in self.headers.get('User-Agent',''):
                return self.respond((ROOT/'web'/'upgrade.html').read_bytes(),mime='text/html; charset=utf-8')
            if path == '/admin' or path.startswith('/admin/') or path in ('/index.html','/style.css','/app.js','/replies.js','/markdown-it.min.js'):
                return self.respond({'error':'接口不存在'},404)
            if method == 'GET' and path == '/CodexDesk.apk':
                package=ROOT/'delivery'/'CodexDesk.apk'
                if not package.is_file():
                    raise LookupError('安装包暂不可用')
                return self.download_package(package)
            if method == 'GET' and path in static:
                name, mime = static[path]
                raw = (ROOT / 'web' / name).read_bytes()
                if name == 'index.html':
                    raw = raw.replace(b'<head>', ('<head><base href="' + self.app.prefix + '">').encode())
                return self.respond(raw, mime=mime + '; charset=utf-8')
            body = self.read_body() if method == 'POST' else None
            if method == 'POST' and path.startswith('/bridge/'):
                return self.bridge(path, body)
            if method == 'POST' and not self.origin_ok():
                return self.respond({'error': '来源校验失败，请使用面板地址重新打开'}, 403)
            if method == 'POST' and path == '/api/login':
                if not self.app.auth.verify(body.get('username'), body.get('password'), self.client_address[0]):
                    return self.respond({'error': '账号或密码错误，频繁尝试请稍后再试'}, 401)
                token, session = self.app.auth.login()
                cookie = f'codex_control={token}; Path={self.app.prefix}; HttpOnly; SameSite=Strict; Max-Age={SESSION_SECONDS}'
                if self.app.origin and self.app.origin.startswith('https:'):
                    cookie += '; Secure'
                return self.respond({'ok': True}, cookie=cookie)
            session = self.app.auth.session(self.headers.get('Cookie'))
            if not session:
                return self.respond({'error': '请先登录'}, 401)
            if method == 'POST' and not secrets.compare_digest(self.headers.get('X-Observer-Token', ''), session['token']):
                return self.respond({'error': '登录校验失败，请刷新页面'}, 403)
            if method == 'POST' and path == '/api/logout':
                self.app.auth.logout(self.headers.get('Cookie'))
                return self.respond({'ok': True}, cookie=f'codex_control=; Path={self.app.prefix}; Max-Age=0; HttpOnly; SameSite=Strict')
            if method == 'GET' and path == '/api/session':
                return self.respond({'token': session['token'], 'username': self.app.config['account']['username'],
                    'mode': self.app.mode})
            if self.app.mode=='hub' and path.startswith('/api/manage/'):
                if method=='GET' and path=='/api/manage/devices':
                    return self.respond(self.app.devices(True))
                if method=='POST':
                    return self.respond(self.app.manager(path,body))
                raise LookupError('接口不存在')
            if method == 'GET' and path == '/api/devices':
                return self.respond(self.app.devices())
            if not self.app.company and method == 'GET' and path == '/api/client-package':
                package = ROOT / 'delivery' / 'Codex-Multi-Control-Windows-x64.zip'
                if not package.is_file():
                    return self.respond({'error': '接入包尚未准备好'}, 404)
                return self.download_package(package)
            query = parse_qs(parsed.query)
            device_id = query.pop('device', [self.app.company or self.app.config.get('deviceId', '')])[0]
            if self.app.mode == 'hub' and self.app.company and method == 'POST' and path == '/api/handoff':
                if device_id not in self.app.paired or self.app.relay.devices.get(device_id,{}).get('disabled'):
                    raise LookupError('电脑未配对或已停用')
                return self.respond(self.app.handoff.poll(device_id, session['token'], body.get('revision')))
            clean_path = path + ('?' + urlencode(query, doseq=True) if query else '')
            if not valid_operation(method, clean_path):
                return self.respond({'error': '接口不存在'}, 404)
            if method == 'POST' and (not isinstance(body.get('requestId'), str) or not 1 <= len(body['requestId']) <= 100):
                raise ValueError('写入操作需要请求 ID')
            hub = self.app.mode == 'hub' and self.app.company
            if hub and method == 'POST' and path == '/api/messages':
                if device_id not in self.app.paired or self.app.relay.devices.get(device_id,{}).get('disabled'):
                    raise LookupError('电脑未配对或已停用')
                result = self.app.handoff.handoff(device_id, session['token'], body,
                    lambda: self.app.route(device_id, method, clean_path, body))
            else:
                result = self.app.route(device_id, method, clean_path, body)
            if hub and method == 'GET' and path == '/api/detail' and result.get('status') == 200:
                self.app.handoff.reconcile(device_id, result.get('data', {}).get('turns', []))
            if 'binary' in result:
                return self.respond(base64.b64decode(result['binary']), result['status'], result['mime'])
            data = result.get('data', {})
            # 附件 URL 固定在原设备，避免切换目标后访问错电脑。
            def rewrite(value):
                if isinstance(value, dict):
                    return {k: ('api/uploads?' + urlparse(v).query + '&device=' + device_id
                                if k == 'url' and isinstance(v, str) and v.startswith('/api/uploads?') else rewrite(v))
                            for k, v in value.items()}
                if isinstance(value, list):
                    return [rewrite(v) for v in value]
                return value
            return self.respond(rewrite(data), result['status'])
        except PermissionError as error:
            self.respond({'error': str(error)}, 401)
        except LookupError as error:
            self.respond({'error': str(error)}, 404)
        except (ValueError, TypeError, KeyError) as error:
            self.respond({'error': str(error)}, 400)
        except Offline as error:
            self.respond({'error': str(error)}, 503)
        except Busy as error:
            self.respond({'error': str(error)}, 503)
        except (OSError, RuntimeError):
            self.respond({'error': '连接暂时不可用，请稍后刷新。写入结果请先查看聊天确认。'}, 502)
        finally:
            if self.body_reservation:
                self.server.body_budget.release(self.body_reservation)

    def bridge(self, path, body):
        if self.app.mode != 'hub':
            return self.respond({'error': '接口不存在'}, 404)
        if path == '/bridge/pair':
            return self.respond(self.app.pair(body))
        if self.app.company and ((body.get('deviceId')!=self.app.company and body.get('deviceId') not in self.app.paired) or path not in ('/bridge/poll','/bridge/result')):
            return self.respond({'error':'未授权的设备或操作'},403)
        if path == '/bridge/register':
            if not self.app.auth.basic(self.headers.get('Authorization', ''), self.client_address[0]):
                raise PermissionError('账号或密码错误')
            return self.respond(self.app.relay.register(body.get('deviceId'), body.get('name'), body.get('token')))
        header = self.headers.get('Authorization', '')
        if not header.startswith('Bearer '):
            raise PermissionError('缺少设备身份')
        device_id, token = body.get('deviceId'), header[7:]
        self.app.relay.authenticate(device_id, token)
        if path == '/bridge/poll':
            capacity = body.get('capacity', 4)
            if not isinstance(capacity, int) or not 1 <= capacity <= 4:
                raise ValueError('领取数量无效')
            return self.respond({'jobs': self.app.relay.poll(device_id, token, body.get('info', {}), capacity=capacity)})
        if path == '/bridge/result':
            result = body.get('result')
            if not isinstance(result, dict) or not isinstance(result.get('status'), int) or not 200 <= result['status'] <= 599:
                raise ValueError('回执格式无效')
            self.app.relay.complete(device_id, token, body.get('jobId'), result)
            return self.respond({'ok': True})
        if path == '/bridge/devices':
            return self.respond({'devices': self.app.relay.listing()})
        if path == '/bridge/route':
            if not valid_operation(body.get('method'), body.get('path', '')):
                raise ValueError('不支持的设备操作')
            return self.respond(self.app.relay.request(body.get('target'), body['method'], body['path'], body.get('body')))
        return self.respond({'error': '接口不存在'}, 404)


class HTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 64

    def configure_limits(self, config):
        self.slots = threading.BoundedSemaphore(config.get('httpMaxWorkers', 48))
        self.body_budget = ByteBudget(config.get('httpBodyBudget', 16 * 1024 * 1024))

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            try:
                request.settimeout(0.1)
                # Drain the start of the rejected request to avoid a Windows TCP reset.
                try:
                    request.recv(4096)
                except TimeoutError:
                    pass
                message = json.dumps({'error': '服务器繁忙，请稍后重试'}, ensure_ascii=False).encode('utf-8')
                request.sendall(('HTTP/1.1 503 Service Unavailable\r\nContent-Type: application/json; charset=utf-8\r\n'
                                 'Content-Length: %d\r\nConnection: close\r\nRetry-After: 2\r\n\r\n' % len(message)).encode() + message)
            except OSError:
                pass
            finally:
                self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()

    def server_close(self):
        if hasattr(self, 'runtime'):
            self.runtime.maintenance_stop.set()
            if hasattr(self.runtime, 'maintenance_thread'):
                self.runtime.maintenance_thread.join(timeout=2)
        super().server_close()

    def handle_error(self, request, client_address):
        if isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            return
        super().handle_error(request, client_address)


def make_server(config, directory=ROOT, operations=None):
    server = HTTPServer((config.get('bind', '127.0.0.1'), config['port']), Handler)
    server.configure_limits(config)
    config['port'] = server.server_port
    server.runtime = Runtime(config, directory, operations)
    if server.runtime.connector:
        server.runtime.connector.start()
    server.runtime.start_maintenance()
    return server


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', default=str(ROOT / '.config.json'))
    args = parser.parse_args()
    config = json.loads(Path(args.config).read_text('utf-8-sig'))
    if config['mode']!='hub' or not config.get('companyDevice'):
        raise RuntimeError('云端需要指定公司设备，本机请启动 desktop.py')
    server = make_server(config, config.get('dataDir', ROOT))
    print(f'Codex Multi Control [{config["mode"]}] port={config["port"]}', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if server.runtime.connector:
            server.runtime.connector.stop.set()
        server.server_close()


if __name__ == '__main__':
    main()
