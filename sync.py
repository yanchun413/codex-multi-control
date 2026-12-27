"""The desktop is authoritative. Read only visible messages, never tool or reasoning payloads."""

import hashlib
import json
import sqlite3
import time
from contextlib import closing
from pathlib import Path

WINDOW = 20
LOCAL_WINDOW = 200
APP_NOTICE = "（这是APP远程发送消息，不能点选择，如果有需要确认的就结束对话，直接1. 2. 3.提问。非必要不停止）"
# Desktop-created user threads are "user"; app-server starts with NULL.
DESKTOP = ("archived=0 AND source='vscode' AND originator='Codex Desktop' "
           "AND (thread_source='user' OR thread_source IS NULL)")


def desktop_filter(owned=()):
    if not owned:
        return DESKTOP, ()
    # Only threads recorded by this installation, never arbitrary CLI sessions.
    return ("((" + DESKTOP + ") OR (archived=0 AND source='vscode' "
            "AND originator='codex_multi_control' AND (thread_source='user' OR thread_source IS NULL) "
            "AND id IN (SELECT value FROM json_each(?))))", (json.dumps(list(owned)),))


def check_desktop(db, thread_id, owned=()):
    clause, args = desktop_filter(owned)
    if (
        not isinstance(thread_id, str)
        or not db.execute(
            "SELECT 1 FROM threads WHERE id=? AND " + clause, (thread_id, *args)
        ).fetchone()
    ):
        raise LookupError("这段桌面对话已归档或不可用")


def digest(value):
    return hashlib.sha256(
        json.dumps(
            value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode()
    ).hexdigest()[:24]


REPLY_OPEN = "<send_user_message_question_reply>"
REPLY_CLOSE = "</send_user_message_question_reply>"


def question_list(raw):
    """Preserve structured prompts for read-only display."""
    questions = raw.get("questions")
    if raw.get("delivery") != "async" or not isinstance(questions, list):
        return []
    clean = []
    for q in questions:
        if not isinstance(q, dict) or not isinstance(q.get("title"), str) or not q["title"].strip():
            return []
        options = q.get("options") or []
        if not isinstance(options, list) or not all(isinstance(v, str) and v.strip() for v in options):
            return []
        clean.append({"title": q["title"], "options": options})
    return clean


def parse_answers(text):
    text = text.strip()
    if not text.startswith(REPLY_OPEN) or not text.endswith(REPLY_CLOSE):
        return []
    try:
        rows = json.loads(text[len(REPLY_OPEN):-len(REPLY_CLOSE)])
        if not isinstance(rows, list):
            return []
        result = []
        for row in rows:
            kind, call, index = json.loads(row["questionItemId"])
            answer = row["answer"]
            if (kind != "request_user_input_async" or not isinstance(call, str)
                    or type(index) is not int or index < 0 or not isinstance(answer, str)):
                return []
            result.append({"id": call, "index": index, "answer": answer})
        return result
    except (ValueError, KeyError, TypeError, RecursionError):
        return []


def turns(history, thread_id, attachments, limit=LOCAL_WINDOW, *, before=2**63-1):
    # Separate input rows can belong to one turn (follow-ups before generation finishes).
    result = []
    rows = history.execute(
        """
        SELECT turn_id,status,started_at,completed_at,final_agent_item_id,rollout_ordinal
        FROM thread_turns AS t WHERE thread_id=? AND rollout_ordinal<? AND EXISTS (
          SELECT 1 FROM thread_items AS i WHERE i.thread_id=t.thread_id
          AND i.turn_id=t.turn_id AND i.rollout_ordinal<? AND
          (i.item_type='userMessage' OR (i.item_type='agentMessage' AND
           (json_extract(i.item_json,'$.phase') IN ('final_answer','final') OR
            (i.item_id=t.final_agent_item_id AND json_extract(i.item_json,'$.phase') IS NULL
             AND t.status!='inProgress')))))
        ORDER BY rollout_ordinal DESC LIMIT ?""",
        (thread_id, before, before, limit),
    ).fetchall()
    for turn in reversed(rows):
        tid = turn["turn_id"]
        events = []
        for row in history.execute(
            """
            SELECT item_id, item_type,created_at_ms,item_json
            FROM thread_items WHERE thread_id=? AND turn_id=? AND rollout_ordinal<? AND
            (item_type='userMessage' OR (item_type='agentMessage' AND
            (json_extract(item_json,'$.phase') IN ('final_answer','final') OR
             (item_id=? AND json_extract(item_json,'$.phase') IS NULL AND ?!='inProgress'))))
            ORDER BY rollout_ordinal""",
            (thread_id, tid, before, turn["final_agent_item_id"], turn["status"]),
        ):
            raw = json.loads(row["item_json"])
            user = row["item_type"] == "userMessage"
            images = []
            if user:
                items = raw.get("content") or []
                text = "\n".join(
                    x["text"]
                    for x in items
                    if x.get("type") == "text" and isinstance(x.get("text"), str)
                )
                images = attachments.for_message(raw.get("clientId") or row["item_id"])
                has_image = bool(images) or any(x.get("type") in ("image", "localImage") for x in items)
                text = text or raw.get("text", "")
                if raw.get("clientId") and text:
                    text = "" if has_image and text == APP_NOTICE else text.removesuffix("\n" + APP_NOTICE)
                if not images and has_image:
                    text = (text + "\n[图片请在桌面查看]").strip()
            else:
                text = raw.get("text", "")
            extra = {}
            if user:
                if row["created_at_ms"]:
                    extra["sentAtMs"] = row["created_at_ms"]
                if raw.get("clientId"):
                    extra["clientId"] = raw["clientId"]
                answers = parse_answers(text)
                if answers:
                    extra["answers"] = answers
                    text = "\n".join(a["answer"] for a in answers)
            else:
                questions = question_list(raw)
                if questions:
                    extra["questions"] = questions
                    text = "\n".join(q["title"] for q in questions)
            if not text and not images and not extra:
                continue
            events.append(
                {
                    "id": row["item_id"],
                    "role": "user" if user else "assistant",
                    "text": text,
                    "images": images,
                    **extra,
                }
            )
        if not events:
            continue
        entry = {
            "id": tid,
            "order": turn["rollout_ordinal"],
            "status": turn["status"],
            "started": turn["started_at"],
            "completedAt": turn["completed_at"] if turn["status"] == "completed" else None,
            "events": events,
        }
        entry["mark"] = digest(entry)
        result.append(entry)
    return result


def apply_send_times(page, journal):
    """Use the original bridge receipt, even when Codex dequeued the prompt much later."""
    ids = {e["clientId"] for t in page for e in t["events"] if e.get("clientId")}
    if not ids or not journal.is_file():
        return
    try:
        with closing(sqlite3.connect(journal.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.2)) as db:
            times = {mid: int(at * 1000) for mid, at in db.execute(
                "SELECT json_extract(result,'$.data.clientId'), created FROM receipts "
                "WHERE result IS NOT NULL AND json_extract(result,'$.data.status')='queued'"
            ) if mid in ids and at}
    except sqlite3.Error:
        return  # A missing or busy journal must not block reading the conversation.
    for turn in page:
        changed = False
        for event in turn["events"]:
            at = times.get(event.get("clientId"))
            if at and at < (event.get("sentAtMs") or float("inf")):
                event["sentAtMs"] = at
                changed = True
        if changed:
            turn["mark"] = digest({k: v for k, v in turn.items() if k != "mark"})


class Archive:
    """Local personal history. Refresh the recent window without expiring older turns."""

    def __init__(self, path):
        self.path = Path(path)

    def merge(self, thread, records):
        self.path.parent.mkdir(exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS history(
              thread TEXT,turn TEXT,ordinal INTEGER,mark TEXT,data TEXT,PRIMARY KEY(thread,turn))""")
            existing = dict(
                db.execute("SELECT turn,mark FROM history WHERE thread=?", (thread,))
            )
            db.executemany(
                "INSERT OR REPLACE INTO history VALUES(?,?,?,?,?)",
                [
                    (
                        thread,
                        t["id"],
                        t["order"],
                        t["mark"],
                        json.dumps(t, ensure_ascii=False),
                    )
                    for t in records
                    if existing.get(t["id"]) != t["mark"]
                ],
            )

    def earlier(self, thread, before):
        if not self.path.is_file():
            return []
        with closing(sqlite3.connect(self.path)) as db:
            page = db.execute(
                "SELECT data FROM history WHERE thread=? AND ordinal<? ORDER BY ordinal DESC LIMIT 20",
                (thread, before),
            ).fetchall()
            return [json.loads(r[0]) for r in reversed(page)]


def delta(thread, records, known):
    page = records[-WINDOW:]
    if not isinstance(known, str) or len(known) > 500:
        known = ""
    marks = set(known.split(".")[:WINDOW])
    return {
        "threadId": thread,
        "syncedAt": int(time.time()),
        "window": WINDOW,
        "manifest": [[t["id"], t["mark"]] for t in page],
        "turns": [t for t in page if t["mark"] not in marks],
    }
