import json
import sqlite3
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import core
from agent import Operations
from sync import APP_NOTICE, turns


class QuestionTests(unittest.TestCase):
    def setUp(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.row_factory = sqlite3.Row
        db.executescript("""
            CREATE TABLE thread_turns(thread_id,turn_id,status,started_at,completed_at,final_agent_item_id,rollout_ordinal);
            CREATE TABLE thread_items(thread_id,turn_id,item_id,item_type,created_at_ms,item_json,rollout_ordinal);
            INSERT INTO thread_turns VALUES('thread',1,'inProgress',0,NULL,NULL,1);
        """)
        self.db = db
        self.item(1, "userMessage", {"text": "添加标签"})
        self.item(2, "agentMessage", {"phase": "final_answer", "delivery": "async",
                  "text": "位置？\n- 底部\n- 标题", "questions": [
                      {"title": "位置？", "options": ["底部", "标题"]}, {"title": "补充？"}]})
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.core = SimpleNamespace(sender=Mock(), observer=Mock(), names=Mock())
        self.core.observer.detail.side_effect = lambda thread: {"turns": self.read(thread)}
        self.core.sender.send.return_value = {"status": "queued"}
        self.ops = Operations(folder.name, self.core)
        self.request = {"threadId": "thread", "requestId": "phone1",
                        "questionReply": {"id": "call_2", "answers": ["底部", "只显示一次"]}}

    def item(self, n, kind, obj):
        self.db.execute("INSERT INTO thread_items VALUES('thread',1,?,?,0,?,?)",
                        ("call_" + str(n), kind, json.dumps(obj), n))

    def read(self, thread="thread"):
        return turns(self.db, thread, Mock(for_message=lambda _: []))

    def post(self, **kw):
        return self.ops.execute("POST", "/api/messages", {**self.request, **kw})

    def test_old_mobile_answer_never_enters_queue(self):
        self.assertEqual(self.read()[0]["events"][-1]["questions"][0]["title"], "位置？")
        for body in [self.request, dict(self.request, requestId="phone2"),
                     dict(self.request, questionReply=None),
                     dict(requestId="phone3",threadId="thread",text="<send_user_message_question_reply>")]:
            response = self.ops.execute("POST", "/api/messages",body)
            self.assertEqual(response["status"], 400)
            self.assertIn("电脑端",response["data"]["error"])
        self.core.sender.send.assert_not_called()

    @patch("core.MessageSender.validate_thread")
    @patch("core.AppServer")
    def test_app_notice_in_queue_only(self, server, validate):
        store = Mock()
        store.resolve.side_effect = lambda *_: [{"type": "localImage", "path": "photo.jpg"}]
        self.core.sender = core.MessageSender()
        self.core.image_sender = core.ImageMessageSender(store)
        self.core.names.auto_name.return_value = None
        rpc = server.return_value.__enter__.return_value
        for i, (text, images, app) in enumerate([
            ("第一行\n第二行", [], True), ("请看图", ["img"], True), ("", ["img"], True),
            ("网页", [], False), ("字" * 8000, [], True),
        ], 3):
            body = dict(threadId="thread", requestId=str(i), text=text, imageIds=images, remoteApp=app)
            result = self.ops.execute("POST", "/api/messages", body)
            self.assertEqual(result["status"], 202)
            self.assertEqual(self.ops.execute("POST", "/api/messages", body), result)
            self.assertEqual(rpc.call.call_count, i-2)
            self.core.names.auto_name.assert_called_with("thread", text)
            payload = rpc.call.call_args.args[1]
            items = payload["input"]
            self.assertEqual(items[0]["text"], "\n".join(filter(None, [text, APP_NOTICE])) if app else text)
            if images:
                self.assertEqual(items[1]["type"], "localImage")
            self.item(i, "userMessage", dict(content=items, clientId=payload["clientUserMessageId"]))
            event = turns(self.db, "thread", Mock(for_message=lambda _: images))[0]["events"][-1]
            self.assertEqual(event["text"], text)
            self.assertEqual(event["images"], images)
        self.assertEqual(core.message_text("好\n"+APP_NOTICE, True), "好\n"+APP_NOTICE)
        self.assertEqual(core.message_text("好\n", True), "好\n"+APP_NOTICE)

    def test_history_remains_readable(self):
        original = self.read()[0]
        payload = [{"questionItemId": json.dumps(["request_user_input_async","call_2",0]), "answer":"底部"}]
        self.item(3,"userMessage",{"text":"<send_user_message_question_reply>"+json.dumps(payload)+"</send_user_message_question_reply>"})
        updated = self.read()[0]
        self.assertNotEqual(original["mark"],updated["mark"])
        self.assertEqual(updated["events"][-1]["text"], "底部")
