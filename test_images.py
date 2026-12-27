import base64
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import core as server

# A valid 1x1 PNG; image bytes are distinct from any filename supplied by clients.
PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jBz0AAAAASUVORK5CYII=')


class ImageTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.store = server.AttachmentStore(Path(self.directory.name))

    def upload(self):
        return self.store.save('thread-1', '../../picture.png', 'image/png', base64.b64encode(PNG).decode())

    def test_upload_can_be_read_only_by_generated_id_and_bound_to_chat(self):
        item = self.upload()
        data, mime = self.store.read(item['id'])
        self.assertEqual(data, PNG)
        self.assertEqual(mime, 'image/png')
        self.assertEqual(self.store.resolve('thread-1', [item['id']])[0]['type'], 'localImage')
        with self.assertRaises(ValueError):
            self.store.resolve('different-thread', [item['id']])
        with self.assertRaises(ValueError):
            self.store.read('../server.py')

    @patch('core.runner')
    @patch('core.AppServer')
    @patch('core.MessageSender.validate_thread')
    def test_image_only_message_uses_native_image_queue_and_deduplicates(self, validate, app, runner):
        item = self.upload()
        sender = server.ImageMessageSender(self.store)
        with patch('core.thread_is_running', return_value=False):
            first = sender.send('thread-1', '', [item['id']], 'request-1')
            second = sender.send('thread-1', '', [item['id']], 'request-1')
        self.assertEqual(first['status'], 'queued')
        self.assertEqual(first, second)
        rpc = app.return_value.__enter__.return_value
        self.assertEqual(rpc.call.call_count, 1)
        method, params = rpc.call.call_args.args
        self.assertEqual(method, 'thread/queue/add')
        self.assertEqual(params['input'][0]['type'], 'localImage')
        self.assertEqual(Path(params['input'][0]['path']).read_bytes(), PNG)
        self.assertEqual(len(self.store.for_message(params['clientUserMessageId'])), 1)
        runner.start.assert_not_called()
        self.assertEqual(first['clientId'], params['clientUserMessageId'])

    @patch('core.runner')
    @patch('core.AppServer')
    @patch('core.MessageSender.validate_thread')
    def test_running_chat_image_only_queues_without_starting_another_turn(self, validate, app, runner):
        item = self.upload()
        sender = server.ImageMessageSender(self.store)
        with patch('core.thread_is_running', return_value=True):
            receipt = sender.send('thread-1', '等当前任务完成后看图', [item['id']], 'request-running')
        self.assertEqual(receipt['status'], 'queued')
        rpc = app.return_value.__enter__.return_value
        self.assertEqual([call.args[0] for call in rpc.call.call_args_list], ['thread/queue/add'])
        runner.start.assert_not_called()

    def test_reject_mismatched_content_too_large_and_too_many_images(self):
        encoded = base64.b64encode(PNG).decode()
        with self.assertRaises(ValueError):
            self.store.save('thread-1', 'x.jpg', 'image/jpeg', encoded)
        with self.assertRaises(ValueError):
            self.store.save('thread-1', 'x.svg', 'image/svg+xml', encoded)
        with self.assertRaises(ValueError):
            self.store.save('thread-1', 'x.png', 'image/png', '%%%')
        with patch.object(self.store, 'MAX_BYTES', 10):
            with self.assertRaises(ValueError):
                self.upload()
        item = self.upload()
        with self.assertRaises(ValueError):
            self.store.resolve('thread-1', [item['id']] * 5)

    @patch('core.AppServer')
    @patch('core.MessageSender.validate_thread')
    def test_timeout_keeps_unknown_and_does_not_queue_again(self, validate, app):
        rpc = app.return_value.__enter__.return_value
        rpc.call.side_effect = TimeoutError()
        sender = server.ImageMessageSender(self.store)
        image_ids = [self.upload()['id']]
        first = sender.send('thread-1', '看这张图', image_ids, 'request-timeout')
        second = sender.send('thread-1', '看这张图', image_ids, 'request-timeout')
        self.assertEqual(first['status'], 'unknown')
        self.assertEqual(first, second)
        self.assertEqual(rpc.call.call_count, 1)
        with self.assertRaises(ValueError):
            sender.send('thread-1', '不同内容', image_ids, 'request-timeout')

    def test_history_uses_client_message_id_to_show_sent_image(self):
        item = self.upload()
        self.store.record('client-message-1', [item['id']])
        row = {'item_id': 'codex-generated-id', 'client_id': 'client-message-1',
               'item_type': 'userMessage', 'created_at_ms': 1000, 'user_text': '看看图片'}
        with patch('core.attachments', self.store):
            event = server.item_view(row)
        self.assertEqual(event['images'][0]['url'], item['url'])


if __name__ == '__main__':
    unittest.main()


