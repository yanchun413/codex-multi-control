import unittest
from unittest.mock import patch
import core as server


class CreationTests(unittest.TestCase):
    @patch('core.AppServer')
    def test_create_persists_name_and_deduplicates_without_starting_model(self, app):
        rpc = app.return_value.__enter__.return_value
        rpc.call.side_effect = [{'thread': {'id': 'new-thread'}}, {}]
        creator = server.ThreadCreator()
        first = creator.create('手机新聊天', str(server.ROOT), 'create-1')
        second = creator.create('手机新聊天', str(server.ROOT), 'create-1')
        self.assertEqual(first, second)
        self.assertEqual(first['status'], 'created')
        self.assertEqual(first['threadId'], 'new-thread')
        self.assertEqual(rpc.call.call_args_list[0].args,
                         ('thread/start', {'cwd': str(server.ROOT)}))
        self.assertEqual(rpc.call.call_args_list[1].args,
                         ('thread/name/set', {'threadId': 'new-thread', 'name': '手机新聊天'}))
        self.assertEqual(rpc.call.call_count, 2)

    @patch('core.AppServer')
    def test_reject_missing_directory_before_starting_codex(self, app):
        with self.assertRaises(ValueError):
            server.ThreadCreator().create('新对话', str(server.ROOT / 'missing-test-folder'), 'create-2')
        app.assert_not_called()

    @patch('core.AppServer')
    def test_timeout_is_unknown_and_same_request_is_not_recreated(self, app):
        rpc = app.return_value.__enter__.return_value
        rpc.call.side_effect = TimeoutError()
        creator = server.ThreadCreator()
        first = creator.create('新对话', str(server.ROOT), 'create-3')
        second = creator.create('新对话', str(server.ROOT), 'create-3')
        self.assertEqual(first['status'], 'unknown')
        self.assertEqual(first, second)
        self.assertEqual(rpc.call.call_count, 1)
        with self.assertRaises(ValueError):
            creator.create('另一个对话', str(server.ROOT), 'create-3')

    @patch('core.AppServer')
    def test_name_failure_retains_known_thread_id_and_does_not_claim_success(self, app):
        rpc = app.return_value.__enter__.return_value
        rpc.call.side_effect = [{'thread': {'id': 'partial-thread'}}, OSError()]
        receipt = server.ThreadCreator().create('新对话', str(server.ROOT), 'create-4')
        self.assertEqual(receipt['status'], 'unknown')
        self.assertEqual(receipt['threadId'], 'partial-thread')
