import json
import sqlite3
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

import core
from sync import delta


class HistorySegments(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.enterContext(patch.object(core, "HOME", root))
        self.folder = root / "sessions/2026/12/17"
        self.folder.mkdir(parents=True)
        self.thread, self.parent, self.live = [str(uuid.uuid4()) for _ in range(3)]
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE thread_turns(thread_id,turn_id,status,started_at,completed_at,final_agent_item_id,rollout_ordinal);
            CREATE TABLE thread_items(thread_id,turn_id,item_id,item_type,created_at_ms,item_json,rollout_ordinal);
        """)

    def header(self, segment, parent=None, cutoff=None, owner=None):
        path = self.folder / f"rollout-2026-12-17T11-10-00-{self.thread}_{segment}.jsonl"
        meta = {"id": owner or self.thread, "session_id": self.thread}
        if parent:
            meta["history_base"] = {"thread_id": parent, "end_ordinal_exclusive": cutoff}
        path.write_text(json.dumps({"type": "session_meta", "payload": meta}) + "\n", encoding="utf8")
        return str(path)

    def add(self, segment, ordinal, status="completed"):
        self.db.execute("INSERT INTO thread_turns VALUES(?,?,?,100,110,NULL,?)",
                        (segment, ordinal, status, ordinal))
        self.db.execute("INSERT INTO thread_items VALUES(?,?,?,'userMessage',100000,?,?)",
                        (segment, ordinal, str(ordinal), json.dumps({"text": str(ordinal)}), ordinal))

    def test_current_branch_skips_superseded_root_and_parent_tail(self):
        self.add(self.thread, 1, "interrupted")
        self.header(self.parent)
        for n in range(2, 26):
            self.add(self.parent, n)
        path = self.header(self.live, self.parent, 23)
        self.add(self.live, 30, "inProgress")
        page = core.recent_history(self.db, self.thread, path)
        self.assertEqual([r["id"] for r in page], [*range(2, 23), 30])
        self.assertEqual(core.latest_status(self.db, self.thread, path, 101), "running")
        result = delta(self.thread, page, "")
        self.assertEqual(result["threadId"], self.thread)
        self.assertEqual([r["id"] for r in result["turns"]], [*range(4, 23), 30])
        known = ".".join(mark for _, mark in result["manifest"])
        self.assertFalse(delta(self.thread, page, known)["turns"])

    def test_empty_active_segment_inherits_only_valid_parent(self):
        self.header(self.parent)
        self.add(self.parent, 4)
        self.add(self.parent, 7, "interrupted")
        path = self.header(self.live, self.parent, 7)
        self.assertEqual(core.latest_status(self.db, self.thread, path, 101), "completed")
        self.assertEqual([r["id"] for r in core.recent_history(self.db, self.thread, path)], [4])

    def test_no_read_across_conversations(self):
        path = self.header(self.live, owner=str(uuid.uuid4()))
        self.add(self.live, 1)
        with self.assertRaises(OSError):
            core.recent_history(self.db, self.thread, path)

    def test_normal_chat_still_reports_genuine_interrupt(self):
        self.add(self.thread, 1, "interrupted")
        path = f"rollout-2026-12-17T11-10-00-{self.thread}.jsonl"
        self.assertEqual(core.latest_status(self.db, self.thread, path, 101), "interrupted")
        self.assertEqual(core.recent_history(self.db, self.thread, path)[0]["status"], "interrupted")

    def test_side_chat_only_inherits_visible_parent_before_fork(self):
        self.header(self.parent)
        self.add(self.parent, 1)
        self.add(self.parent, 2, "inProgress")
        child = str(uuid.uuid4())
        path = self.folder / f"rollout-2026-12-17T11-20-00-{child}.jsonl"
        meta = dict(id=child, session_id=child, forked_from_id=self.thread,
                    history_base=dict(thread_id=self.parent, end_ordinal_exclusive=2))
        path.write_text(json.dumps(dict(type="session_meta", payload=meta)) + "\n")
        with patch.object(core, "_visible_parent", return_value=True) as allowed:
            page = core.recent_history(self.db, child, str(path))
            self.assertEqual([r['id'] for r in page], [1])
            allowed.assert_called_once_with(self.thread)
            self.assertEqual(core.latest_status(self.db, child, str(path), 101), 'unknown')
            self.add(child, 4)
            page = core.recent_history(self.db, child, str(path))
            self.assertEqual([r['id'] for r in page], [1, 4])
        with patch.object(core, "_visible_parent", return_value=False):
            page = core.recent_history(self.db, child, str(path))
            self.assertEqual([r['id'] for r in page], [4])
