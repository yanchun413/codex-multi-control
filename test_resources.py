import tempfile
import threading
import socket
import time
import urllib.request
import urllib.error
import unittest
from pathlib import Path
from unittest.mock import patch

from relay import Relay, Offline
from security import Auth
from server import ByteBudget, make_server


class ResourceTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / 'devices.json'

    def test_expired_unclaimed_requests_leave_no_pending_queue(self):
        relay = Relay(self.path)
        relay.register('office', 'office', None)
        relay.request('office', 'POST', '/api/messages', {'requestId': 'one'}, timeout=.001)
        relay.cleanup()
        self.assertEqual(sum(len(queue) for queue in relay.pending.values()), 0)

    def test_dedup_keys_and_device_metadata_cannot_retain_large_strings(self):
        relay = Relay(self.path)
        device = relay.register('office', 'office', None)
        with self.assertRaises(ValueError):
            relay.request('office', 'POST', '/api/messages', {'requestId': 'x' * 101}, timeout=.001)
        relay.poll('office', device['token'], {'localUrls': ['http://127.0.0.1/?' + 'x' * 2048]}, wait=0)
        self.assertEqual(relay.listing()[0]['localUrls'], [])
        self.assertEqual(relay.jobs, {})

    def test_receipt_limit_rejects_new_work_without_forgetting_existing_request(self):
        relay = Relay(self.path, max_jobs=2)
        relay.register('office', 'office', None)
        first = relay.request('office', 'POST', '/api/messages', {'requestId': 'one'}, timeout=.001)
        relay.request('office', 'POST', '/api/messages', {'requestId': 'two'}, timeout=.001)
        with self.assertRaises(Offline):
            relay.request('office', 'POST', '/api/messages', {'requestId': 'three'}, timeout=.001)
        self.assertEqual(relay.request('office', 'POST', '/api/messages', {'requestId': 'one'}), first)
        self.assertEqual(len(relay.jobs), 2)
        with patch('relay.time.time', return_value=10**12):
            relay.cleanup()
        self.assertEqual(relay.jobs, {})
        self.assertEqual(relay.dedup, {})

    def test_large_reply_is_rejected_and_body_memory_released(self):
        relay = Relay(self.path, max_result_bytes=1024)
        device = relay.register('office', 'office', None)
        results = []
        worker = threading.Thread(target=lambda: results.append(relay.request(
            'office', 'GET', '/api/detail?id=one', None, timeout=2)))
        worker.start()
        job = relay.poll('office', device['token'], {}, wait=.1)[0]
        relay.complete('office', device['token'], job['id'], {'status': 200, 'data': {'text': 'x' * 2048}})
        worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertEqual(results[0]['status'], 503)
        self.assertEqual(relay.jobs, {})

    def test_body_budget_rejects_until_previous_request_releases_bytes(self):
        budget = ByteBudget(12)
        self.assertTrue(budget.acquire(8))
        self.assertFalse(budget.acquire(5))
        budget.release(8)
        self.assertTrue(budget.acquire(12))
        self.assertFalse(budget.acquire(1))
        budget.release(12)

    def test_auth_expiration_and_client_record_count_are_bounded(self):
        auth = Auth({'username': 'u', 'salt': 's', 'hash': 'unused'}, max_clients=2)
        with patch('security.hashlib.pbkdf2_hmac') as digest:
            digest.return_value.hex.return_value = 'unused'
            self.assertTrue(auth.verify('u', 'password', 'one'))
            self.assertTrue(auth.verify('u', 'password', 'two'))
            self.assertFalse(auth.verify('u', 'password', 'three'))
        token, _ = auth.login()
        with patch('security.time.time', return_value=10**12), patch('security.time.monotonic', return_value=10**12):
            auth.cleanup()
        self.assertIsNone(auth.session('codex_control=' + token))
        self.assertEqual(auth.attempts, {})

    def test_idle_server_scheduler_expires_sessions_without_new_requests(self):
        config = {'mode': 'hub', 'port': 0, 'account': {}, 'cleanupSeconds': .01}
        server = make_server(config, Path(self.folder.name))
        self.addCleanup(server.server_close)
        server.runtime.auth.sessions['old'] = {'expires': 0}
        deadline = time.monotonic() + 1
        while server.runtime.auth.sessions and time.monotonic() < deadline:
            time.sleep(.01)
        self.assertEqual(server.runtime.auth.sessions, {})

    def test_http_body_limit_rejects_before_reading_and_health_still_works(self):
        config = {'mode': 'hub', 'port': 0, 'account': {}, 'httpBodyBudget': 16}
        server = make_server(config, Path(self.folder.name))
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        base = 'http://127.0.0.1:%d' % server.server_port
        try:
            with self.assertRaises(urllib.error.HTTPError) as failure:
                urllib.request.urlopen(urllib.request.Request(base + '/api/login', b'x' * 17), timeout=2)
            self.assertEqual(failure.exception.code, 503)
            self.assertEqual(server.body_budget.used, 0)
            with urllib.request.urlopen(base + '/api/health', timeout=2) as response:
                self.assertEqual(response.status, 200)
        finally:
            server.shutdown()
            server.server_close()
            worker.join(2)

    def test_http_worker_cap_rejects_and_recovers_after_connection_closes(self):
        config = {'mode': 'hub', 'port': 0, 'account': {}, 'httpMaxWorkers': 1}
        server = make_server(config, Path(self.folder.name))
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        first = socket.create_connection(server.server_address, timeout=2)
        try:
            first.sendall(b'G')
            deadline = time.monotonic() + 1
            while server.slots._value != 0 and time.monotonic() < deadline:
                time.sleep(.005)
            second = socket.create_connection(server.server_address, timeout=2)
            with second:
                second.sendall(b'GET /api/health HTTP/1.0\r\n\r\n')
                self.assertIn(b'503', second.recv(1024))
            first.close()
            deadline = time.monotonic() + 1
            while server.slots._value != 1 and time.monotonic() < deadline:
                time.sleep(.005)
            with urllib.request.urlopen('http://127.0.0.1:%d/api/health' % server.server_port, timeout=2) as response:
                self.assertEqual(response.status, 200)
        finally:
            first.close()
            server.shutdown()
            server.server_close()
            worker.join(2)


if __name__ == '__main__':
    unittest.main()
