import sqlite3
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlparse
from sync import apply_send_times, check_desktop, delta, turns
from pathlib import Path
from tempfile import TemporaryDirectory
from windowcache import WindowCache


class SyncTests(unittest.TestCase):
    def test_desktop_only(self):
        with sqlite3.connect(":memory:") as db:
            db.execute("create table threads(id,source,archived,originator,thread_source)")
            db.executemany(
                "insert into threads values(?,?,?,'Codex Desktop','user')",
                [
                    ("ok", "vscode", 0),
                    ("old", "vscode", 1),
                    ("cli", "exec", 0),
                    ("sub", "subagent", 0),
                ],
            )
            db.execute("insert into threads values('auto','vscode',0,'Codex Desktop','agent_created_thread')")
            db.execute("insert into threads values('new','vscode',0,'Codex Desktop',NULL)")
            db.execute("insert into threads values('mobile','vscode',0,'codex_multi_control',NULL)")
            check_desktop(db, "mobile", ["mobile"])
            with self.assertRaises(LookupError):
                check_desktop(db, "mobile")
            check_desktop(db, "new")
            check_desktop(db, "ok")
            for name in ["old", "cli", "sub", "unknown", "auto"]:
                with self.assertRaises(LookupError):
                    check_desktop(db, name)
        db.close()

    def test_followup_final_visible_without_repeating_user_message(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.row_factory = sqlite3.Row
        db.executescript("""
          CREATE TABLE thread_turns(thread_id,turn_id,status,started_at,completed_at,final_agent_item_id,rollout_ordinal);
          CREATE TABLE thread_items(thread_id,turn_id,item_id,item_type,created_at_ms,item_json,rollout_ordinal);
          INSERT INTO thread_turns VALUES ('t','one','interrupted',1,2,NULL,1),
            ('t','two','completed',3,4,'a',3), ('t','three','completed',5,6,NULL,6);
          INSERT INTO thread_items VALUES ('t','one','u','userMessage',1,'{"text":"hello"}',2),
            ('t','two','a','agentMessage',4,'{"phase":"final_answer","text":"done"}',4),
            ('t','three','h','agentMessage',5,'{"phase":"commentary","text":"hidden"}',7);
        """)
        result = turns(db, "t", Mock(for_message=lambda _: []))
        self.assertEqual([e["text"] for t in result for e in t["events"]], ["hello","done"])
        self.assertEqual([t["status"] for t in result], ["interrupted","completed"])
        self.assertEqual([t["id"] for t in turns(db, "t", Mock(for_message=lambda _: []), before=4)], ["one"])

    def test_queue_and_completion_timestamps(self):
        with sqlite3.connect(":memory:") as db:
            db.row_factory = sqlite3.Row
            db.executescript("""
              CREATE TABLE thread_turns(thread_id,turn_id,status,started_at,completed_at,final_agent_item_id,rollout_ordinal);
              CREATE TABLE thread_items(thread_id,turn_id,item_id,item_type,created_at_ms,item_json,rollout_ordinal);
              INSERT INTO thread_turns VALUES ('t','one','inProgress',500,NULL,'a',1);
              INSERT INTO thread_items VALUES ('t','one','u','userMessage',500000,'{"text":"one","clientId":"c"}',2),
                ('t','one','v','userMessage',520000,'{"text":"two"}',3),
                ('t','one','a','agentMessage',540000,'{"phase":"final_answer","text":"done"}',4);
            """)
            partial = turns(db, "t", Mock(for_message=lambda _: []))
            self.assertIsNone(partial[0]["completedAt"])
            db.execute("UPDATE thread_turns SET status='completed',completed_at=546")
            page = turns(db, "t", Mock(for_message=lambda _: []))
            self.assertEqual(page[0]["completedAt"], 546)
            self.assertNotEqual(page[0]["mark"], partial[0]["mark"])
        db.close()
        with TemporaryDirectory() as folder:
            journal = Path(folder) / "test.sqlite"
            with sqlite3.connect(journal) as log:
                log.executescript("""
                  CREATE TABLE receipts(result,created);
                  INSERT INTO receipts VALUES ('{"data":{"clientId":"c","status":"queued"}}',412);
                """)
            log.close()
            old = page[0]["mark"]
            apply_send_times(page, journal)
            self.assertEqual([e["sentAtMs"] for e in page[0]["events"][:2]], [412000,520000])
            self.assertNotEqual(page[0]["mark"],old)
            self.assertEqual(delta("t",page,page[0]["mark"])["turns"],[])

    def test_visible_turns(self):
        with sqlite3.connect(":memory:") as db:
            db.row_factory = sqlite3.Row
            db.execute(
                "create table thread_turns(thread_id,turn_id,status,started_at,completed_at,final_agent_item_id,rollout_ordinal)"
            )
            db.execute(
                "create table thread_items(thread_id,turn_id,item_id,item_type,created_at_ms,item_json,rollout_ordinal)"
            )
            for i in range(23):
                db.execute(
                    "insert into thread_turns values('test',?,'completed',0,1,'a',?)",
                    (i, i),
                )
                db.executemany(
                    "insert into thread_items values('test',?,?,?,0,?,?)",
                    [
                        (
                            i,
                            "u",
                            "userMessage",
                            '{"content":[{"type":"text","text":"hello"}]}',
                            1,
                        ),
                        (
                            i,
                            "w",
                            "agentMessage",
                            '{"phase":"commentary","text":"work"}',
                            2,
                        ),
                        (i, "t", "commandExecution", '{"text":"cmd"}', 3),
                        (
                            i,
                            "a",
                            "agentMessage",
                            '{"text":"done","phase":"final_answer"}',
                            4,
                        ),
                    ],
                )
            batch = turns(db, "test", Mock(for_message=lambda _: []))
        db.close()
        self.assertEqual(len(batch), 23)
        self.assertEqual([e["text"] for e in batch[0]["events"]], ["hello", "done"])
        data = delta("test", batch, "")
        self.assertEqual([t["id"] for t in data["turns"]], list(range(3, 23)))
        known = ".".join(m for _, m in data["manifest"])
        self.assertEqual(delta("test", batch, known)["turns"], [])
        batch[-1]["mark"] = "a" * 24
        self.assertEqual(len(delta("test", batch, known)["turns"]), 1)

    @patch("windowcache.monotonic")
    def test_relay_window(self, clock):
        clock.return_value = 1
        cache = WindowCache(6)
        rows = [{"id": i, "mark": f"{i:024x}"} for i in range(45)]
        counts = []

        def office(path):
            result = delta(
                "t", rows, parse_qs(urlparse(path).query).get("known", [""])[0]
            )
            counts.append(len(result["turns"]))
            return {"status": 200, "data": result}

        path = "/api/detail?id=t"
        data = cache.fetch(path, office)["data"]
        self.assertEqual(len(data["turns"]), 20)
        self.assertEqual(cache.fetch(path, office)["data"]["turns"], data["turns"])
        known = ".".join(m for _, m in data["manifest"])
        self.assertFalse(cache.fetch(path + "&known=" + known, office)["data"]["turns"])
        rows.append({"id": 45, "mark": "c" * 24})
        self.assertEqual(
            len(cache.fetch(path + "&known=" + known, office)["data"]["turns"]), 1
        )
        self.assertEqual(len(cache.rows["t"][2]), 20)
        self.assertEqual(counts, [20, 0, 0, 1])
        clock.return_value += 21600
        cache.cleanup()
        self.assertFalse(cache.rows)
