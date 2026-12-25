"""Runs inside the NOCA sandbox: reads NOCA's job records and says when they change.

NOCA's own commands load all of its AI libraries each time, which takes seconds.
This reads the same small database directly, and only ever reads it. It takes
one JSON request per line and answers with one JSON line each. Between requests
it looks ten times a second for changes, so the page never has to guess.
"""
import base64
import json
import os
import re
import select
import sqlite3
import sys

ROOT = "/app/.noca_runs"
STATES = {"planning": "starting", "pausing": "running", "awaiting_input": "awaiting_feedback", "succeeded": "completed"}
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,200}")


class Records:
    def __init__(self, root=ROOT):
        self.root, self.db, self.seen = root, None, None

    def open(self):
        path = os.path.join(self.root, "tasks.sqlite3")
        if self.db is None and os.path.isfile(path):
            db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=2, isolation_level=None)
            db.row_factory = sqlite3.Row
            if db.execute("PRAGMA user_version").fetchone()[0] != 1:
                raise SystemExit("a version of NOCA this does not know")
            self.db = db
        return self.db

    def changed(self):
        """True when NOCA has written something since the last time this was asked."""
        db = self.open()
        now = db.execute("PRAGMA data_version").fetchone()[0] if db else None
        before, self.seen = self.seen, now
        return now != before

    def one(self, task_id):
        db = self.open()
        row = db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone() if db else None
        if row is None:
            raise LookupError("task_not_found")
        return db, row

    def list(self, _ask):
        db = self.open()
        rows = db.execute("SELECT id, query, status FROM tasks ORDER BY rowid DESC") if db else []
        return {"tasks": [{"task_id": r["id"], "original_query": r["query"], "state": STATES.get(r["status"], r["status"])} for r in rows]}

    def status(self, ask):
        db, row = self.one(ask["id"])
        db.execute("BEGIN")  # one moment in time for everything below
        try:
            db, row = self.one(ask["id"])
            point = db.execute(
                "SELECT json_extract(payload,'$.checkpoint') FROM events WHERE task_id=? AND kind='progress' "
                "AND json_type(payload,'$.checkpoint')='object' ORDER BY seq DESC LIMIT 1", (row["id"],)).fetchone()
            steps = db.execute(
                "SELECT s.id, json_extract(s.result,'$.status') AS status FROM steps s WHERE s.task_id=? AND s.revision="
                "(SELECT MAX(p.revision) FROM steps p WHERE p.task_id=s.task_id AND p.id=s.id) ORDER BY s.id", (row["id"],)).fetchall()
            asked = db.execute("SELECT * FROM requests WHERE task_id=? ORDER BY rowid", (row["id"],)).fetchall()
        finally:
            db.execute("COMMIT")
        return {
            "task_id": row["id"], "original_query": row["query"], "state": STATES.get(row["status"], row["status"]),
            "used_requests": row["used_requests"], "plan": json.loads(row["plan"]),
            "final": json.loads(row["final"]) if row["final"] else None,
            "checkpoint": json.loads(point[0]) if point else None,
            "steps": [{"step_id": s["id"], "status": s["status"]} for s in steps],
            "requests": [{"id": r["id"], "kind": r["kind"], "payload": json.loads(r["payload"]), "status": r["status"]} for r in asked],
        }

    def events(self, ask):
        db, row = self.one(ask["id"])
        rows = db.execute("SELECT * FROM events WHERE task_id=? AND seq>? ORDER BY seq", (row["id"], int(ask["after"])))
        return {"events": [{"seq": r["seq"], "kind": r["kind"], "data": self.short(json.loads(r["payload"]))} for r in rows]}

    @staticmethod
    def short(data):
        """Leave out what the page never shows: whole requests, answers and page texts."""
        name = data.get("event")
        if name == "model_request":
            return {"event": name, "timestamp": data.get("timestamp")}
        if name == "model_response":
            answer = data.get("response") or {}
            return {"event": name, "timestamp": data.get("timestamp"), "phase": data.get("phase"), "usage": data.get("usage"),
                    "response": {k: answer.get(k) for k in ("model_name", "provider_response_id")}}
        if name == "tool_finished":
            result = data.get("result")
            problem = result.get("error") if isinstance(result, dict) else None
            return {"event": name, "timestamp": data.get("timestamp"), "tool": data.get("tool"), "result": {"error": problem}}
        return {k: v for k, v in data.items() if k != "checkpoint"}

    def pictures(self, ask):
        folder = os.path.join(self.root, "workspace", ask["id"], "artifacts")
        try:
            found = [(e.stat().st_mtime, e.name) for e in os.scandir(folder) if e.name.endswith(".png") and e.is_file()]
        except OSError:
            found = []
        return {"names": [name for _, name in sorted(found)]}

    def picture(self, ask):
        with open(os.path.join(self.root, "workspace", ask["id"], "artifacts", ask["name"]), "rb") as handle:
            return {"image": base64.b64encode(handle.read()).decode()}

    def answer(self, ask):
        for name in ("id", "name"):
            if name in ask and not NAME.fullmatch(ask[name]):
                raise LookupError("bad name")
        return {"list": self.list, "status": self.status, "events": self.events,
                "pictures": self.pictures, "picture": self.picture}[ask["do"]](ask)


def main():
    records, waiting = Records(), b""

    def say(value):
        sys.stdout.write(json.dumps(value) + "\n")
        sys.stdout.flush()
    records.changed()
    say({"ready": True})
    while True:
        if select.select([0], [], [], 0.1)[0]:
            got = os.read(0, 65536)
            if not got:
                return  # the panel has closed
            *lines, waiting = (waiting + got).split(b"\n")
            for line in lines:
                ask = json.loads(line)
                try:
                    say({"n": ask["n"], "ok": records.answer(ask)})
                except (LookupError, OSError, ValueError, sqlite3.Error) as error:
                    say({"n": ask["n"], "error": str(error)[:200] or type(error).__name__})
        try:
            if records.changed():
                say({"changed": True})
        except sqlite3.Error:
            pass  # busy for a moment; the next look tells


if __name__ == "__main__":
    main()
