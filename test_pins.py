import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from agent import Operations, PanelPins


class PinTests(unittest.TestCase):
    def test_panel_pins_persist_without_changing_native_codex(self):
        with tempfile.TemporaryDirectory() as folder:
            snapshot = {'threads': [{'id': 'chat', 'pinned': False}, {'id': 'native', 'pinned': True}]}
            core = SimpleNamespace(observer=Mock(), sender=Mock())
            core.observer.snapshot.return_value = snapshot
            ops = Operations(folder, core)
            self.assertEqual(ops.execute('GET', '/api/threads', None)['data'].get('panelPins'), [])
            body = {'requestId': 'pin-one', 'threadId': 'chat', 'pinned': True}
            result = ops.execute('POST', '/api/threads/pin', body)
            self.assertEqual(result['status'], 200)
            self.assertEqual(result['data']['panelPins'], ['chat'])
            restarted = Operations(folder, core)
            self.assertEqual(restarted.execute('GET', '/api/threads', None)['data']['panelPins'], ['chat'])
            self.assertEqual(restarted.execute('POST', '/api/threads/pin', body), result)
            self.assertEqual(snapshot, {'threads': [{'id': 'chat', 'pinned': False}, {'id': 'native', 'pinned': True}]})
            core.sender.validate_thread.assert_called_once_with('chat')
            self.assertTrue((Path(folder) / '.panel-pins.json').exists())

    def test_unpin_is_explicit_and_old_replay_cannot_toggle_it_back(self):
        with tempfile.TemporaryDirectory() as folder:
            core = SimpleNamespace(sender=Mock(), observer=Mock())
            core.observer.snapshot.return_value = {'threads': [{'id':'a'}, {'id':'b'}]}
            ops = Operations(folder, core)
            first = {'requestId': 'first', 'threadId': 'a', 'pinned': True}
            ops.execute('POST', '/api/threads/pin', first)
            ops.execute('POST', '/api/threads/pin', {'requestId': 'second', 'threadId': 'b', 'pinned': True})
            self.assertEqual(ops.execute('GET', '/api/threads', None)['data']['panelPins'], ['b', 'a'])
            ops.execute('POST', '/api/threads/pin', {'requestId': 'unpin', 'threadId': 'a', 'pinned': False})
            ops.execute('POST', '/api/threads/pin', first)
            state = Operations(folder, core).execute('GET', '/api/threads', None)['data']
            self.assertEqual(state['panelPins'], ['b'])
            self.assertEqual(state['panelPinsRevision'], 3)

    def test_invalid_inputs_do_not_create_pins_or_call_codex(self):
        with tempfile.TemporaryDirectory() as folder:
            core = SimpleNamespace(sender=Mock())
            ops = Operations(folder, core)
            for i, (thread_id, value) in enumerate([('', True), ('a', 1), ('a', 'true'), (None, True), ('a\0', False)]):
                result = ops.execute('POST', '/api/threads/pin', {'requestId': str(i), 'threadId': thread_id, 'pinned': value})
                self.assertEqual(result['status'], 400)
            core.sender.validate_thread.assert_not_called()
            self.assertFalse((Path(folder) / '.panel-pins.json').exists())

    def test_device_isolation_capacity_and_failed_save(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            office, home = PanelPins(path / 'office.json'), PanelPins(path / 'home.json')
            with patch.object(PanelPins, 'MAX_PINS', 2):
                office.set('a', True)
                office.set('b', True)
                with self.assertRaises(ValueError):
                    office.set('c', True)
            with patch('agent.atomic_json', side_effect=OSError('disk full')):
                with self.assertRaises(OSError):
                    office.set('a', False)
            self.assertEqual(office.snapshot()['panelPins'], ['b', 'a'])
            self.assertEqual(PanelPins(path / 'office.json').snapshot()['panelPins'], ['b', 'a'])
            self.assertEqual(home.snapshot()['panelPins'], [])


if __name__ == '__main__':
    unittest.main()
