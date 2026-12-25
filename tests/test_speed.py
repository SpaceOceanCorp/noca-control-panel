"""Tests for the parts that make jobs cheaper and quicker. Claude and NOCA are stand-ins, so this costs nothing."""
import copy
import http.client
import http.server
import json
import os
import socket
import sqlite3
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]
import peek  # noqa: E402
import quick_start  # noqa: E402
import reader  # noqa: E402
import saver  # noqa: E402
import server  # noqa: E402
from test_app import SETUP, Base  # noqa: E402

BROWSER = [{"name": "browser", "input_schema": {}}, {"name": "terminate", "input_schema": {}}]
PLANNER = [{"name": "propose_plan", "input_schema": {}}, {"name": "clarify", "input_schema": {}}]


def talk(turns, tools=BROWSER):
    """What NOCA sends after a number of steps."""
    messages = [{"role": "user", "content": "Do the job"}]
    for n in range(turns):
        messages += [{"role": "assistant", "content": [{"type": "tool_use", "id": f"t{n}", "name": "browser", "input": {"n": n}}]},
                     {"role": "user", "content": [{"type": "tool_result", "tool_use_id": f"t{n}", "content": f"page {n}"}]}]
    return {"model": "claude-opus-5-5", "max_tokens": 99, "system": "Rules", "tools": tools, "messages": messages}


def marks(body):
    return json.dumps(body).count('"cache_control"')


def without_marks(body):
    if isinstance(body, dict):
        return {k: without_marks(v) for k, v in body.items() if k != "cache_control"}
    return [without_marks(v) for v in body] if isinstance(body, list) else body


class FakeClaude(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_args):
        pass

    def do_POST(self):
        raw = self.rfile.read(int(self.headers["Content-Length"]))
        self.server.seen.append((dict(self.headers), json.loads(raw)))
        code, extra, answer = self.server.answers.pop(0)
        data = json.dumps(answer).encode()
        self.send_response(code)
        for name, value in {"Content-Type": "application/json", "Content-Length": str(len(data)), **extra}.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)


def answer(number=1, **usage):
    return 200, {}, {"id": f"msg_{number}", "type": "message", "model": "claude-opus-5-5", "content": [{"type": "text", "text": "ok"}],
                     "usage": {"input_tokens": 5, "output_tokens": 7, **usage}}


class MarkTests(unittest.TestCase):
    def test_nothing_but_marks_is_added(self):
        for turns in (0, 1, 4):
            before, sent = talk(turns), without_marks(saver.prepared(talk(turns)))
            self.assertEqual(sent.pop("system"), [{"type": "text", "text": before.pop("system")}])
            self.assertEqual(sent["messages"].pop(0)["content"], [{"type": "text", "text": before["messages"].pop(0)["content"]}])
            self.assertEqual(sent, before)

    def test_the_hint_is_only_added_when_asked_for(self):
        for turns in (0, 1, 4):
            body = talk(turns)
            before = copy.deepcopy(body)
            sent = saver.prepared(body, True)
            self.assertEqual(body, before)
            self.assertLessEqual(marks(sent), 4)  # more than four are refused
            plain = without_marks(sent)
            self.assertEqual(plain["system"].pop(), {"type": "text", "text": saver.HINT})
            self.assertEqual(plain["messages"][1:], before["messages"][1:])
            self.assertEqual({k: v for k, v in plain.items() if k not in ("system", "messages")},
                             {k: v for k, v in before.items() if k not in ("system", "messages")})

    def test_each_request_starts_like_the_one_before(self):
        for turns in range(5):
            now, later = saver.prepared(talk(turns)), saver.prepared(talk(turns + 1))
            self.assertEqual(without_marks(now)["system"], without_marks(later)["system"])
            self.assertEqual(without_marks(now)["messages"], without_marks(later)["messages"][:len(now["messages"])])
            # the place where the last request ended is marked again, so it is found
            self.assertIn("cache_control", now["messages"][-1]["content"][-1])
            self.assertIn("cache_control", later["messages"][-3]["content"][-1])

    def test_planning_is_sent_as_it_is(self):
        self.assertEqual(marks(saver.prepared(talk(0, PLANNER))), 0)
        self.assertGreater(marks(saver.prepared(talk(1, PLANNER))), 0)

    def test_empty_text_and_missing_system(self):
        body = {"messages": [{"role": "user", "content": [{"type": "text", "text": "a"}, {"type": "text", "text": ""}]}], "tools": [{"name": "terminal"}]}
        sent = saver.prepared(body)
        self.assertIn("cache_control", sent["messages"][0]["content"][0])
        self.assertNotIn("cache_control", sent["messages"][0]["content"][1])
        self.assertNotIn("system", sent)


class SaverTests(unittest.TestCase):
    def setUp(self):
        self.claude = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeClaude)
        self.claude.seen, self.claude.answers = [], []
        threading.Thread(target=self.claude.serve_forever, daemon=True).start()
        port = self.claude.server_address[1]
        self.opened = []
        self.saver = saver.Saver(0, saver.Lines(lambda: self.opened.append(1) or http.client.HTTPConnection("127.0.0.1", port, timeout=5)))
        self.saver.start()
        self.addCleanup(self.claude.server_close)
        self.addCleanup(self.claude.shutdown)
        self.addCleanup(self.saver.stop)

    def post(self, body, path="/v1/messages", **headers):
        line = http.client.HTTPConnection("127.0.0.1", self.saver.port, timeout=5)
        line.request("POST", path, body if isinstance(body, bytes) else json.dumps(body),
                     {"x-api-key": "made-up-key", "anthropic-version": "2023-06-01", **headers})
        back = line.getresponse()
        data = json.loads(back.read())
        line.close()
        return back.status, dict(back.headers), data

    def test_noca_sees_the_full_count_and_the_panel_sees_the_split(self):
        self.claude.answers = [answer(1, cache_creation_input_tokens=300), answer(2, cache_read_input_tokens=300, cache_creation_input_tokens=40)]
        _, _, first = self.post(talk(0))
        _, _, second = self.post(talk(1))
        self.assertEqual((first["usage"], second["usage"]), ({"input_tokens": 305, "output_tokens": 7}, {"input_tokens": 345, "output_tokens": 7}))
        self.assertEqual(self.saver.tokens("msg_2"), {"fresh": 5, "read": 300, "write": 40, "out": 7})
        self.assertIsNone(self.saver.tokens("msg_9"))
        self.assertEqual(second["content"], [{"type": "text", "text": "ok"}])

    def test_the_key_goes_through_and_one_connection_is_reused(self):
        self.claude.answers = [answer(n) for n in range(3)]
        for _ in range(3):
            self.assertEqual(self.post(talk(1), Cookie="no")[0], 200)
        headers = {k.lower(): v for k, v in self.claude.seen[0][0].items()}
        self.assertEqual((headers["x-api-key"], headers["anthropic-version"]), ("made-up-key", "2023-06-01"))
        self.assertNotIn("cookie", headers)
        self.assertEqual(len(self.opened), 1)

    def test_errors_from_claude_are_passed_on(self):
        self.claude.answers = [(429, {"retry-after": "7"}, {"type": "error", "error": {"type": "rate_limit_error", "message": "slow down"}})]
        status, headers, data = self.post(talk(1))
        self.assertEqual((status, headers["retry-after"], data["error"]["message"]), (429, "7", "slow down"))

    def test_no_connection_is_explained(self):
        self.saver.lines = saver.Lines(lambda: http.client.HTTPConnection("127.0.0.1", 1, timeout=1))
        self.assertEqual(self.post(talk(1))[0], 502)

    def test_a_dropped_connection_is_opened_again(self):
        class Dropped:
            sock = property(lambda self: self.ends[0])

            def __init__(self):
                self.ends = socket.socketpair()

            def request(self, *_args):
                raise ConnectionResetError

            def close(self):
                for end in self.ends:
                    end.close()
        self.claude.answers = [answer(1)]
        self.saver.lines.give_back(Dropped())
        self.assertEqual(self.post(talk(1))[0], 200)
        self.assertEqual((len(self.claude.seen), len(self.opened)), (1, 1))

    def test_a_new_connection_that_fails_is_not_tried_twice(self):
        tries = []

        def refuse():
            tries.append(1)
            raise ConnectionRefusedError
        self.saver.lines = saver.Lines(refuse)
        self.assertEqual(self.post(talk(1))[0], 502)
        self.assertEqual(len(tries), 1)

    def test_web_pages_and_other_addresses_are_refused(self):
        self.assertEqual(self.post(talk(1), Origin="https://example.com")[0], 404)
        self.assertEqual(self.post(talk(1), path="/v1/files")[0], 404)
        self.assertEqual(self.post(b"not json")[0], 400)
        self.assertEqual(self.claude.seen, [])

    def test_requests_that_already_have_marks_are_left_alone(self):
        body = talk(1)
        body["system"] = [{"type": "text", "text": "Rules", "cache_control": {"type": "ephemeral"}}]
        self.claude.answers = [answer(1, cache_read_input_tokens=9)]
        _, _, data = self.post(body)
        self.assertEqual(self.claude.seen[0][1], body)
        self.assertEqual(data["usage"]["cache_read_input_tokens"], 9)

    def test_busy_port(self):
        with self.assertRaisesRegex(saver.SaverError, "saver_port"):
            saver.Saver(self.saver.port).start()


class SavingTests(Base):
    def setUp(self):
        super().setUp()
        self.routes = {a: {"alias": a, "provider": "anthropic", "model": "claude-opus-5-5"} for a in server.ALIASES}
        self.providers = {"anthropic": {"name": "anthropic", "type": "anthropic", "endpoint": server.ANTHROPIC, "key_label": "ANTHROPIC_API_KEY"}}

        def ask(*args, timeout=45):
            return {"routes": [dict(r) for r in self.routes.values()]} if args[1] == "route" else {"providers": [dict(p) for p in self.providers.values()]}

        def noca(*args, timeout=45, env=None):
            self.noca.calls.append(args)
            more = dict(zip(args[3 if args[2] == "create" else 4::2], args[4 if args[2] == "create" else 5::2]))
            if args[1:3] == ("route", "update"):
                self.routes[args[3]].update({k: more["--" + k] for k in ("provider", "model") if "--" + k in more})
            elif args[1:3] == ("provider", "create"):
                self.providers[more["--name"]] = {"name": more["--name"], "type": more["--type"], "endpoint": more["--base-url"],
                                                  "key_label": more.get("--api-key-env") or more.get("--api-key-ref")}
            elif args[1:3] == ("provider", "delete"):
                del self.providers[args[3]]
        self.saving = server.Saving(Path(self.folder.name) / "saver.json", 1)
        self.saving.saver = saver.Saver(0, saver.Lines(lambda: (_ for _ in ()).throw(OSError())))
        self.addCleanup(self.saving.stop)
        for name, value in {"noca": noca, "noca_json": ask, "saving": self.saving, "health": lambda fresh=False: {},
                            "check_key": lambda *a: None}.items():
            patch = mock.patch.object(server, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def used(self):
        return {r["provider"] for r in self.routes.values()}

    def test_there_and_back(self):
        self.assertTrue(self.saving.attach())
        self.assertEqual(self.used(), {server.SAVER_PROVIDER})
        made = self.providers[server.SAVER_PROVIDER]
        self.assertEqual((made["endpoint"], made["key_label"]), (f"http://127.0.0.1:{self.saving.saver.port}", "ANTHROPIC_API_KEY"))
        self.assertEqual({r["model"] for r in self.routes.values()}, {"claude-opus-5-5"})
        self.saving.close()
        self.assertEqual(self.used(), {"anthropic"})
        self.assertFalse(self.saving.on)

    def test_savings_are_expected_until_they_turn_out_not_to_work(self):
        during = []
        with mock.patch.object(self.saving, "lead_there", lambda: during.append(self.saving.expected) or False):
            self.assertTrue(self.saving.expected)
            self.assertFalse(self.saving.attach())
        self.assertEqual((during, self.saving.expected), ([True], False))

    def test_after_a_crash_the_real_provider_is_still_known(self):
        self.saving.attach()
        again = server.Saving(self.saving.path, 1)
        self.assertEqual(again.real(server.SAVER_PROVIDER), "anthropic")

    def test_other_providers_are_not_touched(self):
        for change in ({"endpoint": "https://gateway.example.com"}, {"type": "openai"}, {"key_label": None}):
            with self.subTest(change), mock.patch.dict(self.providers["anthropic"], change):
                self.assertFalse(self.saving.attach())
                self.assertEqual(self.used(), {"anthropic"})
        self.assertNotIn(server.SAVER_PROVIDER, self.providers)

    def test_a_problem_leaves_the_normal_connection(self):
        real, count = server.noca, []

        def breaks(*args, **more):
            count.append(args)
            if args[1:3] == ("route", "update") and "--provider" in args and args[-1] == server.SAVER_PROVIDER and len(count) == 3:
                raise server.AppError("no")
            return real(*args, **more)
        with mock.patch.object(server, "noca", breaks), mock.patch("builtins.print"):
            self.assertFalse(self.saving.attach())
        self.assertEqual(self.used(), {"anthropic"})

    def test_choosing_a_model_keeps_the_savings(self):
        self.saving.attach()
        with mock.patch.object(server, "busy_job", lambda *a: None):
            server.online.choose("claude-sonnet-5-6")
        self.assertEqual((self.used(), {r["model"] for r in self.routes.values()}), ({server.SAVER_PROVIDER}, {"claude-sonnet-5-6"}))
        self.assertEqual({r["provider"] for r in server.online.routes().values()}, {"anthropic"})


class PeekTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = folder.name
        self.db = sqlite3.connect(os.path.join(self.root, "tasks.sqlite3"), isolation_level=None, check_same_thread=False)
        self.addCleanup(self.db.close)
        self.db.executescript("""PRAGMA journal_mode=WAL; PRAGMA user_version=1;
            CREATE TABLE tasks (id TEXT PRIMARY KEY, query TEXT, mode TEXT, status TEXT, plan TEXT DEFAULT '[]', used_requests INTEGER DEFAULT 0, revision INTEGER DEFAULT 0, final TEXT, owner TEXT);
            CREATE TABLE steps (task_id TEXT, id TEXT, revision INTEGER, result TEXT);
            CREATE TABLE requests (task_id TEXT, id TEXT, kind TEXT, payload TEXT, status TEXT DEFAULT 'pending', response TEXT);
            CREATE TABLE events (seq INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT, kind TEXT, payload TEXT);
            INSERT INTO tasks (id, query, mode, status) VALUES ('job-1', 'one', 'sequential', 'awaiting_input');
            INSERT INTO steps VALUES ('job-1', 's', 0, '{"status":"failed"}'), ('job-1', 's', 1, '{"status":"completed"}');
            INSERT INTO requests VALUES ('job-1', 'r', 'input', '{"question":"why"}', 'pending', NULL);""")
        self.event("progress", {"checkpoint": {"a": 1}})
        self.event("audit", {"event": "model_response", "phase": "executor", "usage": {"input_tokens": 3}, "timestamp": "t",
                             "response": {"model_name": "m", "provider_response_id": "msg_1", "parts": ["long" * 999]}})
        self.records = peek.Records(self.root)

    def event(self, kind, data):
        self.db.execute("INSERT INTO events (task_id, kind, payload) VALUES ('job-1', ?, ?)", (kind, json.dumps(data)))

    def test_reads_a_job(self):
        self.assertEqual(self.records.answer({"do": "list"})["tasks"], [{"task_id": "job-1", "original_query": "one", "state": "awaiting_feedback"}])
        job = self.records.answer({"do": "status", "id": "job-1"})
        self.assertEqual((job["steps"], job["checkpoint"]), ([{"step_id": "s", "status": "completed"}], {"a": 1}))
        self.assertEqual(job["requests"], [{"id": "r", "kind": "input", "payload": {"question": "why"}, "status": "pending"}])
        events = self.records.answer({"do": "events", "id": "job-1", "after": 1})["events"]
        self.assertEqual(events[0]["data"]["response"], {"model_name": "m", "provider_response_id": "msg_1"})
        self.assertLess(len(json.dumps(events)), 400)

    def test_never_writes_and_never_leaves_its_folder(self):
        with self.assertRaises(sqlite3.OperationalError):
            self.records.open().execute("DELETE FROM tasks")
        for name in ("../x", "/etc/passwd", ".hidden"):
            with self.assertRaises(LookupError):
                self.records.answer({"do": "picture", "id": "job-1", "name": name})

    def test_an_unknown_version_is_refused(self):
        self.db.execute("PRAGMA user_version=2")
        with self.assertRaises(SystemExit):
            self.records.open()

    def reader(self, changed=lambda: None):
        code = f"import sys; sys.dont_write_bytecode=True; sys.path.insert(0, {str(Path(peek.__file__).parent)!r}); import peek; " \
               f"peek.Records.__init__.__defaults__ = ({self.root!r},); peek.main()"
        made = reader.Reader(lambda: [sys.executable, "-c", code], changed)
        self.addCleanup(made.stop)
        return made

    def test_the_reader_answers_and_reports_changes(self):
        news = threading.Event()
        quick = self.reader(news.set)
        self.assertEqual(len(quick.ask("list")["tasks"]), 1)
        time.sleep(0.3)
        news.clear()
        self.event("progress", {})
        self.assertTrue(news.wait(3))
        with self.assertRaisesRegex(LookupError, "task_not_found"):
            quick.ask("status", id="job-2")
        self.assertEqual(len(quick.ask("list")["tasks"]), 1)

    def test_many_at_once(self):
        quick, got = self.reader(), []
        work = [threading.Thread(target=lambda: got.append(quick.ask("status", id="job-1")["task_id"])) for _ in range(20)]
        for one in work:
            one.start()
        for one in work:
            one.join()
        self.assertEqual(got, ["job-1"] * 20)

    def test_a_reader_that_cannot_start_rests(self):
        tries = []
        broken = reader.Reader(lambda: tries.append(1) or [sys.executable, "-c", "pass"])
        for _ in range(3):
            with self.assertRaises(reader.NoReader):
                broken.ask("list")
        self.assertEqual(len(tries), 1)


class QuickStartTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.start = "# NVIDIA\n\n" + quick_start.CALL + "\nraise SystemExit(main())\n"
        for name, text in {"__main__.py": self.start, "cli.py": "a", "store.py": "b"}.items():
            (self.folder / name).write_text(text)
        known = {n: quick_start.hashlib.sha256((self.folder / n).read_bytes()).hexdigest() for n in ("cli.py", "store.py")}
        patch = mock.patch.dict(quick_start.KNOWN, known)
        patch.start()
        self.addCleanup(patch.stop)

    def now(self):
        return (self.folder / "__main__.py").read_text()

    def test_on_and_off_again(self):
        for _ in range(2):
            self.assertEqual(quick_start.main("on", str(self.folder)), "on")
        self.assertEqual(self.now().count("_panel_quick.prepare()"), 1)
        self.assertEqual(quick_start.main("off", str(self.folder)), "off")
        self.assertEqual(self.now(), self.start)
        self.assertFalse((self.folder / "_panel_quick.py").exists())

    def test_another_version_of_noca_is_left_alone(self):
        quick_start.main("on", str(self.folder))
        (self.folder / "store.py").write_text("changed by an update")
        self.assertEqual(quick_start.main("on", str(self.folder)), "unsupported")
        self.assertEqual(self.now(), self.start)

    def test_only_small_questions_skip_the_libraries(self):
        helper = types.ModuleType("helper")
        exec(quick_start.HELPER, helper.__dict__)
        line = ["--config", "x", "--state-dir=run"]
        self.assertEqual(helper.command([*line, "list"]), "list")
        for word in ("run", "resume", "secure-launch", "stop", "pause", "config"):
            self.assertNotIn(helper.command([*line, word, "--query", "list"]), helper.QUESTIONS)


class QuickReadTests(Base):
    def use(self, answers):
        patch = mock.patch.object(server, "reader", mock.Mock(ask=lambda what, **more: answers[what]))
        patch.start()
        self.addCleanup(patch.stop)

    def test_calls_to_other_tool_servers_are_shown_as_noca_checked_them(self):
        def job(tool):
            return {"task_id": "j", "state": "awaiting_feedback", "requests": [
                {"id": "r", "kind": "input", "status": "pending", "payload": {"approvals": [{"tool": tool, "args": {}}]}}]}
        self.noca.tasks["j"] = {"task_id": "j", "from": "noca"}
        self.use({"status": job("browser")})
        self.assertNotIn("from", server.raw_status("j"))
        self.use({"status": job("mcp_mail_send")})
        self.assertEqual(server.raw_status("j")["from"], "noca")

    def test_cost_uses_what_claude_really_charged(self):
        event = {"seq": 1, "kind": "audit", "data": {"event": "model_response", "response": {"model_name": "claude-opus-5-5", "provider_response_id": "msg_1"},
                                                     "usage": {"input_tokens": 1_000_000, "output_tokens": 100_000}}}
        self.use({"events": {"events": [event]}})
        self.assertEqual(server.Activity().get("j")["cost"], 6.0)
        server.saving.saver.note("msg_1", {"fresh": 0, "read": 900_000, "write": 100_000, "out": 100_000})
        view = server.Activity().get("j")
        self.assertAlmostEqual(view["cost"], 0.18 + 0.5 + 2)
        self.assertAlmostEqual(view["cost"] + view["saved"], 6.0)

    def test_the_price_of_a_typical_job(self):
        self.assertAlmostEqual(server.typical_cost("claude-opus-5-5"), 1.2634, 3)  # no savings: port 0 turns them off
        with mock.patch.object(server.saving, "wanted", True):
            self.assertAlmostEqual(server.typical_cost("claude-opus-5-5"), 0.5692, 3)  # what Claude really charged
            server.saving.tried = True
            self.assertAlmostEqual(server.typical_cost("claude-opus-5-5"), 1.2634, 3)

    def test_long_requests_to_haiku_cost_more(self):
        self.assertAlmostEqual(server.cost_of("claude-haiku-5-5", 100_000, 1000), 0.0105)
        self.assertAlmostEqual(server.cost_of("claude-haiku-5-5", 200_000, 1000), 0.1025)

    def test_a_replaced_sandbox_is_found_again(self):
        names, asked = iter(["old", "new"]), []

        def run(line, **_more):
            asked.append(line[2])
            gone = line[2] == "old"
            return mock.Mock(returncode=int(gone), stderr=b"Error response from daemon: No such container: old" if gone else b"", stdout=b"")
        with mock.patch.object(server, "container", server.Cached(lambda: next(names), 300)), mock.patch.object(server.subprocess, "run", run):
            self.assertEqual(server.in_container("true").returncode, 0)
        self.assertEqual(asked, ["old", "new"])


class OpeningTests(Base):
    def setUp(self):
        super().setUp()
        self.did = []
        for owner, name, value in ((server, "start_all", lambda keys: self.did.append("start")), (server, "wake_desktop", lambda info: self.did.append("wake")),
                                   (server, "gateway_on", lambda fresh=False: True), (server, "port_open", lambda *a: False),
                                   (server.setup, "get", lambda *a, **k: SETUP),
                                   (server, "auto_start", server.AutoStart(Path(self.folder.name) / "auto-start-off"))):
            patch = mock.patch.object(owner, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_without_a_key_only_the_desktop_starts(self):
        server.get_ready()
        self.assertEqual(self.did, ["wake"])

    def test_with_a_saved_key_everything_starts(self):
        server.key_store.path.write_text("{}")
        server.get_ready()
        self.assertEqual(self.did, ["start"])

    def test_it_can_be_turned_off(self):
        server.auto_start.set(False)
        server.get_ready()
        self.assertEqual((self.did, server.auto_start.on), ([], False))
        server.auto_start.set(True)
        self.assertTrue(server.auto_start.on)

    def test_two_wake_ups_become_one(self):
        up, work = threading.Event(), []

        def wake_up(_info):
            work.append(1)
            time.sleep(0.1)
            up.set()
        real = types.FunctionType(self.real_wake.__code__, {**vars(server), "desktop_open": lambda i: up.is_set(), "wake_up": wake_up})
        both = [threading.Thread(target=real, args=(SETUP,)) for _ in range(2)]
        for one in both:
            one.start()
        for one in both:
            one.join()
        self.assertEqual(work, [1])

    real_wake = staticmethod(server.wake_desktop)


class ChangesTests(unittest.TestCase):
    def test_news_arrives_at_once(self):
        changes = server.Changes()
        seen = changes.wait(0)["n"]
        threading.Timer(0.1, changes.bump).start()
        began = time.monotonic()
        self.assertEqual(changes.wait(seen, 5)["n"], seen + 1)
        self.assertLess(time.monotonic() - began, 1)
        self.assertEqual(changes.wait(seen + 1, 0.05)["n"], seen + 1)


if __name__ == "__main__":
    unittest.main()
