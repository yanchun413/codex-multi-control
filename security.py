import base64
import hashlib
import json
import os
import secrets
import tempfile
import threading
import time
from collections import defaultdict, deque
from http.cookies import SimpleCookie

SESSION_SECONDS = 7 * 24 * 60 * 60


def session_key(token):
    return hashlib.sha256(token.encode()).hexdigest()


def password_record(username, password):
    if not isinstance(username, str) or not username or ':' in username or len(password) < 8:
        raise ValueError('账号无效，密码至少 8 位')
    salt = secrets.token_hex(24)
    return {'username': username, 'salt': salt, 'hash': hashlib.pbkdf2_hmac(
        'sha256', password.encode(), salt.encode(), 260000).hex()}


class Auth:
    def __init__(self, record, max_clients=1000, session_file=None):
        self.record = record
        self.lock = threading.Lock()
        self.sessions = {}
        self.attempts = defaultdict(deque)
        self.max_clients = max_clients
        self.session_file = session_file
        self.account_id = session_key(json.dumps(record, sort_keys=True))
        if session_file and session_file.is_file():
            try:
                saved = json.loads(session_file.read_text('utf8'))
                if saved['account'] == self.account_id:
                    now = time.time()
                    self.sessions = {k: v for k, v in saved['sessions'].items()
                                     if now < v['expires'] <= now + SESSION_SECONDS and isinstance(v['token'], str)}
            except (KeyError, TypeError, ValueError, AttributeError):
                self.sessions = {}

    def save_sessions(self, sessions):
        # Store only a digest of each login cookie. Commit revocations before acknowledging logout.
        if self.session_file:
            folder = self.session_file.parent
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=folder, delete=False, mode='w', encoding='utf8') as f:
                try:
                    json.dump({'account': self.account_id, 'sessions': sessions}, f)
                    f.close()
                    os.replace(f.name, self.session_file)
                finally:
                    f.close()
                    if os.path.exists(f.name):
                        os.unlink(f.name)
        self.sessions = sessions

    def cleanup(self):
        with self.lock:
            now, monotonic = time.time(), time.monotonic()
            live = {k: v for k, v in self.sessions.items() if v['expires'] > now}
            if len(live) != len(self.sessions):
                self.save_sessions(live)
            self.attempts = defaultdict(deque, {
                k: deque(t for t in history if monotonic - t <= 60)
                for k, history in self.attempts.items() if history and monotonic - history[-1] <= 60})

    def verify(self, username, password, client):
        if not isinstance(username, str) or not isinstance(password, str) or len(password) > 200:
            return False
        with self.lock:
            now = time.monotonic()
            if len(self.attempts) >= self.max_clients:
                self.attempts = defaultdict(deque, {k: v for k, v in self.attempts.items() if v and now - v[-1] < 60})
                if client not in self.attempts and len(self.attempts) >= self.max_clients:
                    return False
            history = self.attempts[client]
            while history and now - history[0] > 60:
                history.popleft()
            if len(history) >= 10:
                return False
            history.append(now)
        digest = hashlib.pbkdf2_hmac('sha256', password.encode(), self.record['salt'].encode(), 260000).hex()
        return secrets.compare_digest(username.encode(), self.record['username'].encode()) and secrets.compare_digest(digest, self.record['hash'])

    def basic(self, header, client):
        try:
            username, password = base64.b64decode(header.removeprefix('Basic '), validate=True).decode().split(':', 1)
            return self.verify(username, password, client)
        except (ValueError, UnicodeError):
            return False

    def login(self):
        with self.lock:
            now = time.time()
            live = {k: v for k, v in self.sessions.items() if v['expires'] > now}
            if len(live) >= 200:
                live.pop(next(iter(live)))
            token = secrets.token_urlsafe(40)
            session = {'token': secrets.token_urlsafe(32), 'expires': now + SESSION_SECONDS}
            live[session_key(token)] = session
            self.save_sessions(live)
            return token, session

    def session(self, cookie):
        try:
            jar = SimpleCookie()
            jar.load(cookie or '')
            token = jar['codex_control'].value
        except (KeyError, ValueError):
            return None
        with self.lock:
            session = self.sessions.get(session_key(token))
            return session if session and session['expires'] > time.time() else None

    def logout(self, cookie):
        jar = SimpleCookie()
        jar.load(cookie or '')
        if 'codex_control' in jar:
            with self.lock:
                key = session_key(jar['codex_control'].value)
                if key in self.sessions:
                    self.save_sessions({k: v for k, v in self.sessions.items() if k != key})
