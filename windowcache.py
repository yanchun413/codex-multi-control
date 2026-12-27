"""Bounded, volatile relay cache. Always fetch the current manifest from the office."""

import json
import re
from threading import Lock
from time import monotonic
from urllib.parse import parse_qs, urlencode, urlparse


class WindowCache:
    def __init__(self, hours=6, budget=8 * 1024**2):
        self.ttl = min(max(float(hours), 0), 6) * 3600
        self.budget = budget
        self.rows = {}
        self.lock = Lock()

    def cleanup(self):
        with self.lock:
            now = monotonic()
            for key in list(self.rows):
                if self.rows[key][0] <= now:
                    del self.rows[key]

    def fetch(self, path, request):
        query = parse_qs(urlparse(path).query)
        thread = query.get("id", [""])[0]
        known = {
            m
            for m in query.get("known", [""])[0].split(".")[:20]
            if re.fullmatch("[a-f0-9]{24}", m)
        }
        self.cleanup()
        with self.lock:
            expires, _, snapshot = self.rows.get(thread, (0, 0, {}))
        hints = list(known) + [m for m in snapshot if m not in known]
        result = request(
            "/api/detail?" + urlencode({"id": thread, "known": ".".join(hints[:20])})
        )
        if result["status"] != 200:
            return result
        data = result["data"]
        if data["threadId"] != thread or len(data["manifest"]) > 20:
            raise RuntimeError("Unexpected sync window")
        rows = {**snapshot, **{x["mark"]: x for x in data["turns"]}}
        page = {
            m: rows[m]
            for tid, m in data["manifest"]
            if m in rows and rows[m]["id"] == tid
        }
        outgoing = [page[m] for _, m in data["manifest"] if m not in known]
        size = len(json.dumps(page, ensure_ascii=False).encode())
        if not expires:
            expires = monotonic() + self.ttl
        with self.lock:
            self.rows.pop(thread, None)
            if size <= self.budget and page and expires > monotonic():
                self.rows[thread] = (expires, size, page)
                while sum(r[1] for r in self.rows.values()) > self.budget:
                    del self.rows[next(iter(self.rows))]
        return {**result, "data": {**data, "turns": outgoing}}
