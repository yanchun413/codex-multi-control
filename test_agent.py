import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from agent import Operations


class AgentTests(unittest.TestCase):
    def test_queued_message_gets_auto_title_without_resending(self):
        sender = Mock()
        sender.send.return_value = {'status': 'queued', 'note': '已入队'}
        names = Mock()
        names.auto_name.return_value = '第一条消息'
        core = SimpleNamespace(sender=sender, names=names)
        with tempfile.TemporaryDirectory() as folder:
            ops = Operations(folder, core)
            body = {'requestId': 'send-1', 'threadId': 'chat', 'text': '第一条消息'}
            result = ops.execute('POST', '/api/messages', body)
            self.assertEqual(result['data']['title'], '第一条消息')
            self.assertEqual(ops.execute('POST', '/api/messages', body), result)
        self.assertEqual(sender.send.call_count, 1)

    def test_auto_name_failure_does_not_change_queued_message_to_failed(self):
        sender = Mock()
        sender.send.return_value = {'status': 'queued', 'note': '已入队'}
        names = Mock()
        names.auto_name.side_effect = TimeoutError()
        with tempfile.TemporaryDirectory() as folder:
            ops = Operations(folder, SimpleNamespace(sender=sender, names=names))
            result = ops.execute('POST', '/api/messages', {
                'requestId': 'send-1', 'threadId': 'chat', 'text': 'hello'})
        self.assertEqual(result['status'], 202)
        self.assertEqual(result['data']['status'], 'queued')
        self.assertIn('自动命名', result['data']['note'])
        self.assertEqual(sender.send.call_count, 1)

    def test_rename_route_persists_receipt_and_does_not_send_messages(self):
        names = Mock()
        names.rename.return_value = {'status': 'renamed', 'title': '改名'}
        with tempfile.TemporaryDirectory() as folder:
            body = {'requestId': 'rename-1', 'threadId': 'chat', 'title': '改名'}
            core = SimpleNamespace(names=names)
            result = Operations(folder, core).execute('POST', '/api/threads/rename', body)
            self.assertEqual(result['status'], 200)
            self.assertEqual(Operations(folder, core).execute('POST', '/api/threads/rename', body), result)
        names.rename.assert_called_once_with('chat', '改名')

    def test_new_chat_uses_fixed_directory_without_user_fields(self):
        calls = []
        def create(*args):
            calls.append(args)
            return {'status': 'created', 'threadId': 'new-thread'}
        core = SimpleNamespace(creator=SimpleNamespace(create=create))
        with tempfile.TemporaryDirectory() as folder:
            result = Operations(folder, core).execute('POST', '/api/threads', {'requestId': 'one-click'})
        self.assertEqual(result['status'], 201)
        self.assertEqual(calls, [('新对话', r'C:\Users\Public', 'one-click')])

    def test_write_receipt_survives_process_restart_without_reexecuting(self):
        calls = []
        def create(*args):
            calls.append(args)
            return {'status': 'created', 'threadId': 'new-thread'}
        core = SimpleNamespace(creator=SimpleNamespace(create=create))
        with tempfile.TemporaryDirectory() as folder:
            body = {'requestId': 'stable-id', 'title': '新聊天', 'cwd': 'D:/work'}
            first = Operations(folder, core).execute('POST', '/api/threads', body)
            restarted = Operations(folder, core)
            self.assertEqual(restarted.execute('POST', '/api/threads', body), first)
            self.assertEqual(len(calls), 1)
            self.assertEqual(restarted.execute('POST', '/api/threads', {**body, 'title': 'changed'})['status'], 400)

    def test_crashed_write_is_unknown_and_not_reexecuted(self):
        calls = []
        def crash(*args):
            calls.append(1)
            raise OSError('lost connection after submit')
        core = SimpleNamespace(creator=SimpleNamespace(create=crash))
        with tempfile.TemporaryDirectory() as folder:
            body = {'requestId': 'stable-id', 'title': '新聊天', 'cwd': 'D:/work'}
            self.assertEqual(Operations(folder, core).execute('POST', '/api/threads', body)['status'], 503)
            self.assertEqual(Operations(folder, core).execute('POST', '/api/threads', body)['status'], 409)
            self.assertEqual(len(calls), 1)

    def test_reject_arbitrary_paths_before_accessing_codex(self):
        with tempfile.TemporaryDirectory() as folder:
            operations = Operations(folder, SimpleNamespace())
            for path in ('http://localhost/api/threads', '/api/execute', '/../../secret', '//evil/api/threads'):
                self.assertEqual(operations.execute('GET', path, None)['status'], 400)
