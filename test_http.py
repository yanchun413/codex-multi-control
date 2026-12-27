import base64
import http.cookiejar
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

from server import make_server
from security import password_record, Auth, SESSION_SECONDS


class LoginLifetime(unittest.TestCase):
    def test_fixed_seven_days_across_restart_and_logout(self):
        account = password_record("tester", "testing-only")
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / ".private" / "sessions.json"
            def reload_auth():
                return Auth(account, session_file=file)
            with patch("security.time.time", return_value=100):
                auth = reload_auth()
                token, session = auth.login()
                other, _ = auth.login()
                self.assertEqual(session["expires"], 100 + 604800)
                self.assertNotIn(token, file.read_text())
                cookie = "codex_control=" + token
                auth.logout("codex_control=" + other)
            with patch("security.time.time", return_value=100 + 604799):
                auth = reload_auth()
                self.assertEqual(auth.session(cookie), session)
                self.assertIsNone(auth.session("codex_control=" + other))
                self.assertIsNone(Auth({**account, "salt": "changed"}, session_file=file).session(cookie))
            with patch("security.time.time", return_value=100 + SESSION_SECONDS):
                self.assertIsNone(auth.session(cookie))
                self.assertIsNone(reload_auth().session(cookie))


class FakeOperations:
    def __init__(self, name):
        self.name = name
        self.calls = []

    def execute(self, method, path, body):
        self.calls.append((method, path, body))
        if path.startswith('/api/uploads') and method == 'GET':
            return {'status': 200, 'binary': base64.b64encode(b'image-body').decode(), 'mime': 'image/png'}
        return {'status': 200, 'data': {'device': self.name, 'path': path, 'body': body,
            'images': [{'url': '/api/uploads?id=abc', 'name': 'test.png'}]}}


class HTTPTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.servers = []
        self.account = password_record('tester', 'test-password-123')
        self.hub = self.boot({'mode': 'hub', 'port': 0, 'account': self.account}, 'hub')
        self.hub_url = f'http://127.0.0.1:{self.hub.server_port}'
        self.ops = {}
        for name in ('office', 'home'):
            auth = 'Basic ' + base64.b64encode(b'tester:test-password-123').decode()
            _, registered = self.request('/bridge/register', {'deviceId': name, 'name': name}, auth=auth)
            config = {'mode': 'agent', 'port': 0, 'account': self.account, 'deviceId': name,
                'deviceName': name, 'deviceToken': registered['token'], 'hubUrl': self.hub_url, 'testAllowHttp': True}
            self.ops[name] = FakeOperations(name)
            self.boot(config, name, self.ops[name])
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        status, _ = self.request('/api/login', {'username': 'tester', 'password': 'test-password-123'}, opener=self.opener)
        self.assertEqual(status, 200)
        _, session = self.request('/api/session', opener=self.opener)
        self.token = session['token']

    def boot(self, config, name, operations=None):
        folder = Path(self.temp.name) / name
        folder.mkdir()
        server = make_server(config, folder, operations)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.servers.append(server)
        return server

    def tearDown(self):
        for server in reversed(self.servers):
            if server.runtime.connector:
                server.runtime.connector.stop.set()
            server.shutdown()
            server.server_close()
        self.temp.cleanup()

    def request(self, path, body=None, auth=None, opener=None, csrf=None, origin=None, base=None):
        base = base or self.hub_url
        headers = {'Content-Type': 'application/json', 'Origin': origin or base}
        if auth:
            headers['Authorization'] = auth
        if csrf:
            headers['X-Observer-Token'] = csrf
        req = urllib.request.Request(base + path, json.dumps(body).encode() if body is not None else None, headers)
        try:
            with (opener or urllib.request).open(req, timeout=8) if opener else urllib.request.urlopen(req, timeout=8) as response:
                raw = response.read()
                return response.status, json.loads(raw) if response.headers.get_content_type() == 'application/json' else raw
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read())

    def test_login_required_and_csrf_protects_writes(self):
        self.assertEqual(self.request('/api/devices')[0], 401)
        self.assertEqual(self.request('/api/threads?device=office', {'requestId': 'r1'}, opener=self.opener)[0], 403)
        self.assertEqual(self.request('/api/threads?device=office', {'requestId': 'r1'}, opener=self.opener,
                                      csrf=self.token, origin='http://evil.invalid')[0], 403)

    def test_management_route(self):
        for path in ("/admin","/admin/","/admin/index.html"):
            self.assertEqual(self.request(path)[0],404)
        for path in ("/manage","/manage/"):
            self.assertIn(b'/admin.js',self.request(path)[1])
            self.assertNotIn(b'/app.js',self.request(path)[1])
        for path in ('/index.html','/app.js','/style.css','/replies.js'):
            self.assertEqual(self.request(path)[0],404)
        manifest = Path(__file__).parent / 'windows' / 'package.json'
        version = json.loads(manifest.read_text(encoding='utf8'))['version']
        self.assertIn(f'CodexSuiXing-{version}.exe'.encode(), self.request('/')[1])
        for path,tag in (("/", "2.1.1"), ("/admin/","2.1.0"),("/admin/","2.0")):
            def get(p):
                return urllib.request.Request(self.hub_url+p,headers={"User-Agent":"CodexDeskAndroid/"+tag})
            with urllib.request.urlopen(get(path)) as response:
                self.assertIn(b'/download/check',response.read())
            with self.assertRaises(urllib.error.HTTPError) as raised:
                urllib.request.urlopen(get('/api/threads'))
            self.assertEqual(raised.exception.code,401)

    def test_pair_enable_stop(self):
        self.hub.runtime.company = 'office'
        def write(url, body):
            return self.request(url,body,opener=self.opener,csrf=self.token,origin=self.hub_url)
        self.assertEqual(self.request('/api/manage/devices')[0],401)
        self.assertEqual(self.request('/api/manage/pair',{},opener=self.opener)[0],403)
        code=write('/api/manage/pair',{})[1]['code']
        body={'name':'new','code':code}
        result=self.request('/bridge/pair',body)[1]
        self.assertEqual(self.request('/bridge/pair',body)[0],401)
        key=result['id']
        self.assertEqual({d['id'] for d in self.request('/api/devices',opener=self.opener)[1]['devices']},{'office',key})
        self.assertEqual(write('/api/manage/device',{'device':key,'name':'change','enabled':False})[0],200)
        self.assertEqual(self.request('/api/threads?device='+key,opener=self.opener)[0],404)
        self.assertEqual(write('/api/manage/device',{'device':key,'enabled':True})[0],200)
        self.assertTrue(any(d['name']=='change' for d in self.request('/api/devices',opener=self.opener)[1]['devices']))
    def test_production_only_company(self):
        self.hub.runtime.company='office'
        self.assertEqual([d['id'] for d in self.request('/api/devices',opener=self.opener)[1]['devices']],['office'])
        self.assertEqual(self.request('/api/threads',opener=self.opener)[1]['device'],'office')
        self.assertEqual(self.request('/api/threads?device=home',opener=self.opener)[0],404)
        for path in ['register','route','poll','result','devices']:
            self.assertEqual(self.request('/bridge/'+path,{'deviceId':'home'})[0],403)
        self.assertEqual(self.request('/bridge/register',{'deviceId':'office'})[0],403)
        self.assertEqual(self.request('/api/client-package',opener=self.opener)[0],404)

    def test_two_devices_text_image_and_cross_computer_route(self):
        _, listing = self.request('/api/devices', opener=self.opener)
        self.assertEqual({d['id'] for d in listing['devices']}, {'office', 'home'})
        _, detail = self.request('/api/detail?id=chat&device=home', opener=self.opener)
        self.assertEqual(detail['device'], 'home')
        self.assertIn('device=home', detail['images'][0]['url'])
        self.assertEqual(self.request('/api/uploads?id=abc&device=home', opener=self.opener)[1], b'image-body')
        payload = {'requestId': 'write-1', 'threadId': 'chat', 'text': 'hello', 'imageIds': ['abc']}
        _, result = self.request('/api/messages?device=office', payload, opener=self.opener, csrf=self.token)
        self.assertEqual(result['device'], 'office')
        self.assertEqual(result['body']['imageIds'], ['abc'])
        office = self.servers[1]
        office_url = f'http://127.0.0.1:{office.server_port}'
        browser = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.request('/api/login', {'username': 'tester', 'password': 'test-password-123'}, opener=browser, base=office_url)
        self.assertEqual(self.request('/api/detail?id=chat&device=home', opener=browser, base=office_url)[1]['device'], 'home')

    def test_rename_reaches_selected_computer_through_cloud(self):
        payload = {'requestId': 'rename-http-1', 'threadId': 'chat', 'title': '新的名称'}
        status, result = self.request('/api/threads/rename?device=home', payload,
                                      opener=self.opener, csrf=self.token)
        self.assertEqual(status, 200)
        self.assertEqual(result['device'], 'home')
        self.assertEqual(result['body'], payload)
        self.assertEqual(self.ops['home'].calls[-1], ('POST', '/api/threads/rename', payload))

    def test_panel_pin_reaches_selected_computer_through_cloud(self):
        payload = {'requestId': 'pin-http-1', 'threadId': 'chat', 'pinned': True}
        self.assertEqual(self.request('/api/threads/pin?device=home', payload, opener=self.opener)[0], 403)
        status, result = self.request('/api/threads/pin?device=home', payload,
                                     opener=self.opener, csrf=self.token)
        self.assertEqual(status, 200)
        self.assertEqual(result['device'], 'home')
        self.assertEqual(self.ops['home'].calls[-1], ('POST', '/api/threads/pin', payload))
        self.assertFalse(any(path == '/api/threads/pin' for _, path, _ in self.ops['office'].calls))

    def test_authenticated_package_download_preserves_bytes(self):
        root = Path(self.temp.name) / 'package-test'
        (root / 'delivery').mkdir(parents=True)
        payload = b'zip-payload\x00' * 12000
        (root / 'delivery' / 'Codex-Multi-Control-Windows-x64.zip').write_bytes(payload)
        with patch('server.ROOT', root):
            status, data = self.request('/api/client-package', opener=self.opener)
        self.assertEqual(status, 200)
        self.assertEqual(data, payload)
