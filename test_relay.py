import tempfile
import threading
import unittest
from pathlib import Path

from relay import Relay, Offline, Conflict


class RelayTest(unittest.TestCase):
    def test_routes_only_to_selected_device(self):
        with tempfile.TemporaryDirectory() as folder:
            relay = Relay(Path(folder) / 'devices.json')
            a = relay.register('office', '公司电脑', None)
            b = relay.register('home', '家里电脑', None)
            result = []
            worker = threading.Thread(target=lambda: result.append(
                relay.request('home', 'GET', '/api/threads', None, timeout=2)))
            worker.start()
            jobs = relay.poll('home', b['token'], {}, wait=0.1)
            self.assertEqual(relay.poll('office', a['token'], {}, wait=0), [])
            self.assertEqual(jobs[0]['path'], '/api/threads')
            relay.complete('home', b['token'], jobs[0]['id'], {'status': 200, 'data': {'threads': ['home-chat']}})
            worker.join()
            self.assertEqual(result[0]['data']['threads'], ['home-chat'])

    def test_offline_rejects_before_dispatch_and_identity_survives_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'devices.json'
            relay = Relay(path)
            identity = relay.register('office', '公司电脑', None)
            restarted = Relay(path)
            self.assertFalse(restarted.listing()[0]['online'])
            with self.assertRaises(Offline):
                restarted.request('office', 'POST', '/api/messages', {'requestId': 'r1'})
            with self.assertRaises(PermissionError):
                restarted.register('office', '假冒设备', 'wrong')
            restarted.register('office', '公司电脑', identity['token'])

    def test_timed_out_unclaimed_write_is_never_delivered(self):
        with tempfile.TemporaryDirectory() as folder:
            relay = Relay(Path(folder) / 'devices.json')
            device = relay.register('office', '公司电脑', None)
            body = {'requestId': 'same', 'text': 'hello'}
            result = relay.request('office', 'POST', '/api/messages', body, timeout=.01)
            self.assertEqual(result['status'], 504)
            self.assertEqual(relay.poll('office', device['token'], {}, wait=0), [])
            self.assertEqual(relay.request('office', 'POST', '/api/messages', body), result)
            with self.assertRaises(Conflict):
                relay.request('office', 'POST', '/api/messages', {'requestId': 'same', 'text': 'changed'})

    def test_other_device_cannot_acknowledge_or_read_a_job(self):
        with tempfile.TemporaryDirectory() as folder:
            relay = Relay(Path(folder) / 'devices.json')
            office = relay.register('office', '公司电脑', None)
            home = relay.register('home', '家里电脑', None)
            results = []
            worker = threading.Thread(target=lambda: results.append(relay.request('office', 'GET', '/api/detail?id=1', None, timeout=2)))
            worker.start()
            jobs = relay.poll('office', office['token'], {}, wait=.1)
            with self.assertRaises(LookupError):
                relay.complete('home', home['token'], jobs[0]['id'], {'status': 200})
            with self.assertRaises(PermissionError):
                relay.poll('office', home['token'], {}, wait=0)
            relay.complete('office', office['token'], jobs[0]['id'], {'status': 200, 'data': {}})
            worker.join()


if __name__ == '__main__':
    unittest.main()
