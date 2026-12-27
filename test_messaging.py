import tempfile
import threading
import unittest
from unittest.mock import MagicMock, Mock, patch
from types import SimpleNamespace
import core
from agent import Operations


class WorkerShutdownTests(unittest.TestCase):
    def test_exit_returns_before_descendant_releases_output(self):
        release, closed = threading.Event(), threading.Event()

        class Output:
            def __iter__(self):
                yield '{"id":1,"result":{}}'
                release.wait(5)

            def close(self):
                release.wait(5)
                closed.set()

        proc = MagicMock(stdout=Output(), pid=123)
        done = threading.Event()
        def worker():
            with core.AppServer():
                pass
            done.set()

        with patch("core.codex_executable", return_value="mock"), patch("core.subprocess.Popen",return_value=proc):
            thread = threading.Thread(target=worker,daemon=True)
            thread.start()
            try:
                self.assertTrue(done.wait(2), "queue watcher stuck closing busy stdout")
            finally:
                release.set()
                thread.join(2)
            self.assertTrue(closed.wait(1))


class MessagingTests(unittest.TestCase):
    def setUp(self):
        self.rpc = MagicMock()
        self.rpc.process.poll.return_value = None
        server = patch("core.AppServer").start()
        server.return_value.__enter__.return_value = self.rpc
        self.running = patch("core.thread_is_running", return_value=False).start()
        self.delivered = patch("core.delivery_states", create=True, return_value={}).start()
        self.addCleanup(patch.stopall)
        self.sender = core.MessageSender()
        self.sender.validate_thread = Mock()
        self.runner = core.ThreadRunner()
        self.id = core.message_id("desk","send")
        self.delivered.return_value = {self.id: "completed"}
        self.queue = {"data":[{"id":"q1","clientUserMessageId":self.id}]}
        self.idle = {"thread":{"status":{"type":"idle"}}}

    def step(self):
        return self.runner.step("desk",{self.id})

    def test_queue_text_once_with_stable_id(self):
        text = '你好 " & $(无命令)\n第二行'
        r = self.sender.send("desk",text,"send")
        self.assertEqual(r,self.sender.send("desk",text,"send"))
        self.assertEqual(r["clientId"],self.id)
        self.rpc.call.assert_called_once_with("thread/queue/add",
            dict(threadId="desk",clientUserMessageId=self.id,
                 input=[dict(type="text",text=text,text_elements=[])]))

    def test_timeout_is_not_a_second_send(self):
        self.rpc.call.side_effect=TimeoutError()
        self.assertEqual(self.sender.send("desk","hello","send")["status"],"unknown")
        self.sender.send("desk","hello","send")
        self.assertEqual(self.rpc.call.call_count,1)

    def test_empty_invalid(self):
        with self.assertRaises(ValueError):
            self.sender.send("desk","  ","send")
        self.rpc.call.assert_not_called()

    def test_busy_then_idle_then_consumed_on_resume(self):
        self.rpc.call.side_effect=[self.queue,self.queue,self.idle,self.idle,{"data":[]},{}]
        self.running.return_value=True
        self.step()
        self.assertEqual(self.rpc.call.call_count,1)
        self.running.return_value=False
        self.step()
        self.assertIsNone(self.step())
        self.assertEqual([c.args[0] for c in self.rpc.call.call_args_list],
            ["thread/queue/list","thread/queue/list","thread/resume","thread/read",
             "thread/queue/list","thread/unsubscribe"])

    def test_idle_after_dequeue_is_not_completion(self):
        self.rpc.call.side_effect=[self.queue,self.idle]+[self.idle,{"data":[]}]*3+[{}]
        self.step()
        for states in ({}, {self.id:"inProgress"}):
            self.delivered.return_value=states
            self.assertIsNotNone(self.step())
            self.rpc.__exit__.assert_not_called()
            self.assertNotIn("thread/unsubscribe",[c.args[0] for c in self.rpc.call.call_args_list])
        self.delivered.return_value={self.id:"interrupted"}
        self.assertIsNone(self.step())
        self.rpc.__exit__.assert_called_once()
        self.assertNotIn("thread/queue/add",[c.args[0] for c in self.rpc.call.call_args_list])

    def test_start_only_the_same_queued_item(self):
        self.rpc.call.side_effect=[self.queue,self.idle,self.idle,self.queue,{}]
        self.step()
        self.step()
        self.rpc.call.assert_called_with("thread/queue/start",{"threadId":"desk","queuedSubmissionId":"q1"})

    def test_newly_consumed_followup_protects_loaded_thread(self):
        self.rpc.call.side_effect=[self.queue,self.idle,self.idle,{"data":[]},{}]
        self.step()
        self.assertIsNotNone(self.runner.step("desk",{self.id,"second"}))
        self.rpc.__exit__.assert_not_called()

    def test_finished_batch_releases_cached_login(self):
        self.rpc.call.side_effect=[self.queue,self.idle,self.idle,{"data":[]},{}]
        self.step()
        self.assertIsNone(self.step())
        self.assertIsNone(self.runner.rpc)
        self.rpc.__exit__.assert_called_once()

    def test_login_change_waits_for_active_work_before_resuming_queue(self):
        active={"thread":{"status":{"type":"active"}}}
        with tempfile.TemporaryDirectory() as folder, patch.object(core,"HOME",core.Path(folder)):
            auth=core.HOME/"auth.json"
            auth.write_text("first")
            self.rpc.call.side_effect=[self.queue,self.idle,active,self.idle,self.queue,self.queue,self.idle]
            self.step()
            auth.write_text("changed")
            with patch("core.AppServer") as factory:
                factory.return_value.__enter__.return_value=self.rpc
                self.assertIsNotNone(self.step())
                factory.assert_not_called()
                self.assertEqual(self.step(),"正在启动")
                factory.assert_called_once()
            self.assertNotIn("thread/queue/start",[c.args[0] for c in self.rpc.call.call_args_list])

    def test_unrelated_head_never_started(self):
        self.rpc.call.return_value={"data":[{"id":"q0","clientUserMessageId":"external"}]}
        self.step()
        self.assertEqual(self.rpc.call.call_count,1)

    def test_malformed_queue_response_does_not_remove_watch(self):
        c=SimpleNamespace(sender=self.sender,runner=self.runner,message_id=core.message_id,names=Mock())
        c.names.auto_name.return_value=None
        with tempfile.TemporaryDirectory() as folder:
            ops=Operations(folder,c)
            ops.execute("POST","/api/messages",dict(threadId="desk",requestId="send",text="test"))
            self.rpc.call.side_effect=[{},self.queue,self.idle]
            ops.pump()
            ops.retry_at.clear()
            ops.pump()
            self.assertIn("desk",self.runner.loaded)
            self.assertEqual(sum(c.args[0]=="thread/queue/add" for c in self.rpc.call.call_args_list),1)

    def test_restart_waits_for_writer_and_does_not_resend(self):
        c=SimpleNamespace(sender=self.sender,runner=self.runner,message_id=core.message_id,names=Mock())
        c.names.auto_name.return_value=None
        with tempfile.TemporaryDirectory() as folder:
            ops=Operations(folder,c)
            body=dict(threadId="desk",requestId="send",text="测试")
            self.assertEqual(ops.execute("POST","/api/messages",body)["status"],202)
            ops=Operations(folder,c)
            self.rpc.call.side_effect=[self.queue,BlockingIOError(),self.queue,self.idle,self.idle,{"data":[]},{}]
            ops.pump()
            self.assertIn("占用",ops.progress["desk"])
            ops.retry_at.clear()
            ops.pump()
            ops.pump()
            ops.pump()
            self.assertEqual(ops.progress,{})
            self.assertEqual(ops.execute("POST","/api/messages",body)["status"],202)
            self.assertEqual(sum(c.args[0]=="thread/queue/add" for c in self.rpc.call.call_args_list),1)
