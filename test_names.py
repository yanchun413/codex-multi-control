import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import core


class NameTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / 'names.json'

    @patch('core.AppServer')
    def test_first_message_titles_once_and_survives_restart(self, app):
        names = core.ThreadNames(self.path)
        names.pending('new-thread')
        title = names.auto_name('new-thread', '一二三四五六七八九十甲乙丙丁戊己庚辛')
        self.assertEqual(title, '一二三四五六七八九十甲乙丙丁戊')
        restarted = core.ThreadNames(self.path)
        self.assertIsNone(restarted.auto_name('new-thread', '后续内容不改变标题'))
        rpc = app.return_value.__enter__.return_value
        self.assertEqual(rpc.call.call_args.args, ('thread/name/set', {
            'threadId': 'new-thread', 'name': '一二三四五六七八九十甲乙丙丁戊'}))
        self.assertEqual(rpc.call.call_count, 1)

    @patch('core.MessageSender.validate_thread')
    @patch('core.AppServer')
    def test_manual_rename_is_persistent_and_never_overwritten_by_auto_title(self, app, validate):
        names = core.ThreadNames(self.path)
        names.pending('new-thread')
        result = names.rename('new-thread', '  我的名字  ')
        self.assertEqual(result['status'], 'renamed')
        self.assertEqual(result['title'], '我的名字')
        self.assertIsNone(core.ThreadNames(self.path).auto_name('new-thread', '这条文字不覆盖手动名字'))
        self.assertEqual(app.return_value.__enter__.return_value.call.call_count, 1)

    @patch('core.MessageSender.validate_thread')
    @patch('core.AppServer')
    def test_failed_manual_rename_keeps_user_intent_without_claiming_success(self, app, validate):
        app.return_value.__enter__.return_value.call.side_effect = TimeoutError()
        names = core.ThreadNames(self.path)
        names.pending('new-thread')
        result = names.rename('new-thread', '用户指定')
        self.assertEqual(result['status'], 'unknown')
        self.assertIsNone(core.ThreadNames(self.path).auto_name('new-thread', '不能覆盖用户指定的名字'))

    @patch('core.AppServer')
    def test_auto_failure_retries_original_candidate_not_second_message(self, app):
        names = core.ThreadNames(self.path)
        names.pending('new-thread')
        app.return_value.__enter__.return_value.call.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            names.auto_name('new-thread', '第一条文字')
        app.return_value.__enter__.return_value.call.side_effect = None
        self.assertEqual(core.ThreadNames(self.path).auto_name('new-thread', '第二条文字'), '第一条文字')

    @patch('core.AppServer')
    def test_unrelated_chat_and_image_only_message_are_not_renamed(self, app):
        names = core.ThreadNames(self.path)
        names.pending('new-thread')
        self.assertIsNone(names.auto_name('old-thread', '历史聊天不能自动改名'))
        self.assertIsNone(names.auto_name('new-thread', '  '))
        app.assert_not_called()


if __name__ == '__main__':
    unittest.main()
