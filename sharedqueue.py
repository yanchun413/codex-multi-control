"""Brief, device-scoped handoff from the signed-in clients to the bridge."""
import hashlib
import json
import secrets
import threading
import time
import uuid
from relay import atomic_json


class Handoff:
    def __init__(self, path, lease=9, ttl=21600):
        self.path, self.lease, self.ttl = path, lease, ttl
        self.cv = threading.Condition()
        self.peers = {}
        self.rows = json.loads(path.read_text("utf8")) if path.exists() else []
        # A restart is not evidence that dispatch failed. Never resubmit here.
        for row in self.rows:
            if row["phase"] == "sync":
                row["phase"] = "unknown"
        self.revision = {}
        self.locks = [threading.Lock() for _ in range(64)]

    def _snapshot(self, device):
        return self.revision.setdefault(device, secrets.token_hex(12))

    def _save(self, device):
        atomic_json(self.path, self.rows)
        self.revision[device] = secrets.token_hex(12)
        self.cv.notify_all()

    def cleanup(self):
        with self.cv:
            now = time.monotonic()
            self.peers = {k:v for k,v in self.peers.items() if v[0] > now}
            cutoff = time.time() - self.ttl
            changed = {r["device"] for r in self.rows if r["at"] < cutoff}
            if changed:
                self.rows = [r for r in self.rows if r["at"] >= cutoff]
                for device in changed:
                    self._save(device)

    def poll(self, device, peer, revision, wait=5):
        with self.cv:
            key = (device, peer)
            latest = self._snapshot(device)
            if revision == latest:
                self.peers[key] = (time.monotonic() + self.lease,
                                   {r["clientId"] for r in self.rows if r["device"] == device})
                self.cv.notify_all()
                self.cv.wait_for(lambda: self._snapshot(device) != revision, timeout=wait)
            else:
                self.peers.setdefault(key, (time.monotonic() + self.lease, set()))
            latest = self._snapshot(device)
            if revision == latest:
                return {"revision":latest}
            return {"revision":latest, "rows":[dict(r) for r in self.rows if r["device"] == device]}

    def handoff(self, device, peer, body, dispatch):
        thread, rid = body.get("threadId"), body["requestId"]
        text, images = body.get("text", ""), body.get("imageIds", [])
        if not isinstance(thread, str) or not thread or len(thread)>150 or not isinstance(text,str) or len(text)>120000:
            raise ValueError("对话或消息格式无效")
        if not isinstance(images,list) or len(images)>100 or not all(isinstance(i,str) and len(i)<128 for i in images):
            raise ValueError("图片列表无效")
        mid = str(uuid.UUID(bytes=hashlib.sha256((thread + ":" + rid).encode()).digest()[:16]))
        with self.locks[hash((device, thread)) % len(self.locks)]:
            with self.cv:
                row = next((r for r in self.rows if r["device"] == device and r["clientId"] == mid), None)
                if row and (row["text"] != text or row["imageIds"] != images):
                    raise ValueError("请勿更改已提交请求的内容")
                if not row:
                    if len(self.rows) >= 512:
                        raise RuntimeError("消息同步队列已满")
                    row = dict(device=device, threadId=thread, text=text, imageIds=images,
                               at=time.time(), phase="sync", clientId=mid, requestId=rid)
                    self.rows.append(row)
                    try:
                        self._save(device)
                    except Exception:
                        self.rows.remove(row)
                        raise
                # Only clients present when this send started participate.
                waiting = {key for key in self.peers if key[0] == device and key[1] != peer}
                while waiting:
                    now = time.monotonic()
                    waiting = {k for k in waiting if k in self.peers and self.peers[k][0] > now
                               and mid not in self.peers[k][1]}
                    if waiting:
                        self.cv.wait(max(0, min(self.peers[k][0] for k in waiting) - now))
            result = None
            try:
                result = dispatch()
                return result
            finally:
                with self.cv:
                    if row in self.rows:
                        status = (result or {}).get("data", {}).get("status")
                        if status == "queued":
                            row["phase"] = "queued"
                        elif status == "unknown" or (result and result["status"] >= 500):
                            row["phase"] = "unknown"
                        else:
                            self.rows.remove(row)
                        self._save(device)

    def reconcile(self, device, turns):
        ids = {event.get("clientId") for turn in turns for event in turn.get("events", [])
               if event.get("role") == "user"}
        if not ids:
            return
        with self.cv:
            keep = [r for r in self.rows if r["device"] != device or r["clientId"] not in ids]
            if len(keep) != len(self.rows):
                self.rows = keep
                self._save(device)
