"""Run with: python3 -m unittest discover tests

NOCA itself is replaced by a stand-in, so nothing here costs money.
"""
import http.client
import asyncio
import json
import os
import sys
import tempfile
import threading
import time
import tomllib
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import hands  # noqa: E402
import key_store  # noqa: E402
import local_models  # noqa: E402
import local_settings  # noqa: E402
import quick_approve  # noqa: E402
import reply_limit  # noqa: E402
import reader  # noqa: E402
import server  # noqa: E402

SETUP = {"sandbox": "box", "sandbox_ready": True, "vm": "desk", "host": "127.0.0.1", "relay": False,
         "models": {"noca/planning": "claude-opus-5-5", "noca/general": "claude-opus-5-5"},
         "keys": {"ANTHROPIC_API_KEY": {"type": "anthropic", "endpoint": "https://api.anthropic.com"}}}


class FakeNoca:
    def __init__(self):
        self.calls, self.tasks, self.events, self.fail_start = [], {}, [], False

    def run(self, *args, timeout=45, env=None):
        self.calls.append(args)
        if args[:2] == ("task", "start"):
            if self.fail_start:
                raise server.AppError("start failed")
            task = next(a for a in args if a.startswith("--task-id="))[10:]
            query = next((a[8:] for a in args if a.startswith("--query=")), "")
            self.tasks[task] = {"task_id": task, "state": "running", "original_query": query}
        return ""

    def json(self, *args, timeout=45):
        if args[:2] == ("task", "list"):
            return {"tasks": list(self.tasks.values())}
        if args[:2] == ("task", "status"):
            if args[-1] not in self.tasks:
                raise server.AppError("not found")
            return self.tasks[args[-1]]
        if args[:2] == ("task", "events"):
            after = int(args[-1])
            self.calls.append(args)
            return {"events": [e for e in self.events if e["seq"] > after]}
        raise AssertionError(args)


class NoQuickWay:
    """Makes the panel ask NOCA itself, which the stand-in above answers."""

    def ask(self, *_args, **_more):
        raise reader.NoReader

    def stop(self):
        pass


class Base(unittest.TestCase):
    def setUp(self):
        self.noca, self.marks, self.filled = FakeNoca(), [], []
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        for name, value in {"noca": self.noca.run, "noca_json": self.noca.json, "sandbox": lambda: "box",
                            "set_reply_limit": lambda: None, "queue": server.Queue(), "watch": server.Watch(),
                            "activity": server.Activity(), "quick_approve": self.quick,
                            "fill_desktop": lambda: self.filled.append(1),
                            "key_store": key_store.KeyStore(Path(self.folder.name) / "key.json"), "progress": server.Progress(),
                            "session": server.Session(), "deleted": server.Deleted(Path(self.folder.name) / "deleted.json"),
                            "offline": server.Offline(Path(self.folder.name) / "offline.json"), "reader": NoQuickWay(),
                            "saving": server.Saving(Path(self.folder.name) / "saver.json", 0), "quick_checks": lambda: None}.items():
            patch = mock.patch.object(server, name, value)
            patch.start()
            self.addCleanup(patch.stop)


    def quick(self, task_id, on):
        self.marks.append((task_id, on))
        return True


class QueueTests(Base):
    def test_jobs_run_one_at_a_time_in_order(self):
        first, second = server.queue.add("one", False), server.queue.add("two", True)
        self.assertTrue(server.queue.step())
        self.assertEqual(list(self.noca.tasks), [first])
        self.assertTrue(server.queue.step())
        self.assertEqual(list(self.noca.tasks), [first])
        self.assertEqual([t["state"] for t in server.task_list()], ["running", "queued"])
        self.noca.tasks[first]["state"] = "completed"
        server.queue.step()
        self.assertEqual(list(self.noca.tasks), [first, second])
        self.assertFalse(server.queue.step())

    def test_job_waiting_for_the_user_holds_the_queue(self):
        self.noca.tasks["x"] = {"task_id": "x", "state": "awaiting_feedback"}
        server.queue.add("one", False)
        server.queue.step()
        self.assertEqual(list(self.noca.tasks), ["x"])

    def test_approval_is_skipped_only_when_asked(self):
        server.queue.add("careful", False)
        server.queue.step()
        self.assertNotIn("--approve-tools", self.noca.calls[-1])
        self.noca.tasks.clear()
        server.queue.add("trusted", True)
        server.queue.step()
        self.assertIn("--approve-tools", self.noca.calls[-1])

    def test_cancel_before_start(self):
        job = server.queue.add("one", False)
        view = server.post_control({"id": job, "action": "stop"})
        self.assertEqual(view["state"], "stopped")
        self.assertFalse(server.queue.step())
        self.assertEqual(self.noca.calls, [])

    def test_failed_start_is_reported_and_queue_continues(self):
        self.noca.fail_start = True
        job = server.queue.add("one", False)
        server.queue.step()
        self.assertEqual((server.task_view(job)["state"], server.task_view(job)["answer"]), ("failed", "start failed"))
        self.noca.fail_start = False
        server.queue.add("two", False)
        server.queue.step()
        self.assertEqual(len(self.noca.tasks), 1)

    def test_resume_refused_while_another_job_runs(self):
        self.noca.tasks = {"a": {"task_id": "a", "state": "paused"}, "b": {"task_id": "b", "state": "running"}}
        with self.assertRaises(server.AppError):
            server.post_control({"id": "a", "action": "resume"})

    def test_text_cannot_become_an_option(self):
        server.queue.add("--approve-tools", False)
        server.queue.step()
        self.assertIn("--query=--approve-tools", self.noca.calls[-1])
        self.assertNotIn("--approve-tools", self.noca.calls[-1])


class WatchTests(Base):
    def ask(self, tool="browser", profile="browser_use", request="request-1", kind=True, **args):
        approvals = [{"tool": tool, "profile": profile, "args": args}] if kind else []
        self.noca.tasks["a"] = {"task_id": "a", "state": "awaiting_feedback", "requests": [
            {"id": request, "kind": "input", "status": "pending", "payload": {"approvals": approvals}}]}

    def approvals(self):
        return [c for c in self.noca.calls if c[:2] == ("task", "respond")]

    def spend(self, dollars):
        self.noca.events = [{"seq": 1, "kind": "audit", "data": {"event": "model_response",
                             "response": {"model_name": "claude-opus-5-5"},
                             "usage": {"input_tokens": int(dollars * 250_000), "output_tokens": 0}}}]

    def test_browser_and_desktop_are_approved_when_switched_on(self):
        for tool, profile in (("browser", "browser_use"), ("computer", "computer_use"),
                              ("computer_action", "computer_use"), ("accessibility", "computer_use")):
            self.noca.calls.clear()
            self.ask(tool, profile, command="state")
            server.watch.set("a", auto=False)
            server.watch.step()
            self.assertEqual(self.approvals(), [])
            server.post_control({"id": "a", "action": "auto", "on": True})
            server.watch.step()
            self.assertIn("--decision=approve", self.approvals()[0])

    def test_everything_else_still_asks(self):
        server.watch.set("a", auto=True)
        for tool, profile in (("terminal", "terminal_use"), ("terminal", "browser_use"), ("mcp", "browser_use"),
                              ("browser", "terminal_use"), ("transfer_artifact", "computer_use"),
                              ("computer_action", "terminal_use"), (None, None)):
            self.ask(tool, profile, shell_command="ls")
            server.watch.step()
        self.ask(kind=False)
        server.watch.step()
        self.assertEqual(self.approvals(), [])

    def test_desktop_actions_are_described(self):
        # Copied from a real NOCA request.
        said = server.plain_action({"tool": "computer_action", "profile": "computer_use", "args": {"actions": [
            {"action": "click", "target": {"point": {"space": "capture_px", "x": 918, "y": 133}}},
            {"action": "type_text", "target": {"focused": True}, "text": "x.com\n"}]}})
        self.assertEqual(said, 'On the desktop: click, then type "x.com"')
        for odd in (None, "x", [None], [{"action": 3}]):
            self.assertTrue(server.plain_action({"tool": "computer_action", "args": {"actions": odd}}))

    def test_a_mixed_request_still_asks(self):
        self.ask(command="state")
        self.noca.tasks["a"]["requests"][0]["payload"]["approvals"].append(
            {"tool": "terminal", "profile": "terminal_use", "args": {"shell_command": "rm x"}})
        server.watch.set("a", auto=True)
        server.watch.step()
        self.assertEqual(self.approvals(), [])

    def test_only_the_chosen_job_is_approved(self):
        self.ask(command="state")
        server.watch.set("b", auto=True)
        server.watch.step()
        self.assertEqual(self.approvals(), [])

    def test_limit_pauses_a_running_job_once(self):
        self.noca.tasks["a"] = {"task_id": "a", "state": "running"}
        server.watch.set("a", limit=1.0)
        self.spend(0.5)
        server.watch.step()
        self.assertNotIn("pause", [c[1] for c in self.noca.calls])
        server.activity.jobs.clear()
        self.spend(1.2)
        server.watch.step()
        server.watch.step()
        self.assertEqual([c[1] for c in self.noca.calls].count("pause"), 1)
        self.assertIn("$1.00", server.task_view("a")["note"])

    def test_limit_comes_before_auto_approve(self):
        self.ask(command="state")
        self.spend(2)
        server.watch.set("a", auto=True, limit=1.0)
        server.watch.step()
        server.watch.step()
        self.assertEqual(self.approvals(), [])

    def test_list_says_waiting_only_when_the_person_is_needed(self):
        shown = lambda: next(t["state"] for t in server.task_list() if t["id"] == "a")
        self.ask(command="state")
        self.assertEqual(shown(), "awaiting_feedback")
        server.watch.set("a", auto=True)
        self.assertEqual(shown(), "running")
        self.ask("terminal", "terminal_use", shell_command="ls")
        server.watch.step()
        self.assertEqual(shown(), "awaiting_feedback")
        self.noca.tasks["a"]["state"] = "running"
        server.watch.step()
        self.ask(command="state")
        self.assertEqual(shown(), "running")

    def test_failure_turns_auto_approve_off(self):
        self.ask(command="state")
        server.watch.set("a", auto=True)
        with mock.patch.object(server, "post_answer", side_effect=server.AppError("no")):
            server.watch.step()
        self.assertEqual(server.task_view("a")["auto"], "off")

    def test_queued_job_keeps_its_settings_until_it_starts(self):
        with mock.patch.object(server, "health", lambda: {"ready": True}):
            job = server.post_run({"query": "x", "auto": "some", "limit": 2})["id"]
            for bad in ({"auto": "yes"}, {"limit": True}, {"limit": 0}, {"limit": "2"}, {"limit": float("nan")}):
                with self.assertRaises(server.AppError):
                    server.post_run({"query": "x", **bad})
        server.watch.step()
        self.assertEqual((server.task_view(job)["auto"], server.task_view(job)["limit"]), ("some", 2))
        server.queue.step()
        self.assertNotIn("--approve-tools", self.noca.calls[-1])
        self.assertTrue(server.watch.get(job)["auto"])
        self.noca.tasks[job]["state"] = "completed"
        server.watch.step()
        self.assertFalse(server.watch.step())


class MessageTests(Base):
    def job(self, state, *requests):
        self.noca.tasks["a"] = {"task_id": "a", "state": state, "requests": list(requests)}

    def tell(self, text="look at About"):
        return server.post_control({"id": "a", "action": "correct", "message": text})

    def sent(self):
        return [c[1] for c in self.noca.calls if c[0] == "task" and c[1] in ("inject", "start")]

    def test_working_or_paused_job_gets_the_message_without_a_restart(self):
        for state in ("running", "paused"):
            self.noca.calls.clear()
            self.job(state)
            self.assertEqual(self.tell()["unsent"], 0)
            self.assertEqual(self.sent(), ["inject"])

    def test_message_replaces_an_open_question(self):
        self.job("awaiting_feedback", {"id": "r1", "kind": "input", "status": "pending", "payload": {"question": "?"}})
        self.tell()
        self.assertEqual(self.sent(), ["inject", "start"])

    def test_no_second_start_when_the_question_was_just_answered(self):
        self.job("awaiting_feedback", {"id": "r1", "kind": "input", "status": "answered", "payload": {}})
        self.tell()
        self.assertEqual(self.sent(), ["inject"])

    def test_message_waits_while_noca_is_planning(self):
        self.job("starting")
        self.tell("one")
        self.assertEqual(self.tell("two")["unsent"], 2)
        self.assertEqual(self.sent(), [])
        self.noca.tasks["a"]["state"] = "running"
        server.watch.step()
        server.watch.step()
        self.assertEqual(self.sent(), ["inject"])
        self.assertIn("--message=one\n\ntwo", self.noca.calls[-1])

    def test_message_is_kept_when_noca_is_not_ready_for_it(self):
        self.job("running")
        real = server.noca
        def refuse(*args, **more):
            if args[1] == "inject":
                raise server.AppError("Error: invalid_control_state")
            return real(*args, **more)
        with mock.patch.object(server, "noca", refuse):
            self.assertEqual(self.tell()["unsent"], 1)
        server.watch.step()
        self.assertEqual((self.sent(), server.task_view("a")["unsent"]), (["inject"], 0))

    def test_recovery_question_and_ended_job_refuse_messages(self):
        self.job("awaiting_feedback", {"id": "recovery-1", "kind": "input", "status": "pending", "payload": {}})
        with self.assertRaises(server.AppError):
            self.tell()
        self.job("completed")
        with self.assertRaises(server.AppError):
            self.tell()
        self.assertEqual(self.sent(), [])

    def test_job_that_ends_first_says_so(self):
        self.job("starting")
        self.tell()
        self.job("completed")
        server.watch.step()
        self.assertIn("before NOCA could read", server.task_view("a")["note"])
        self.assertFalse(server.watch.step())

    def test_queued_job_is_extended(self):
        job = server.queue.add("check the site", False)
        view = server.post_control({"id": job, "action": "correct", "message": "and the blog"})
        self.assertEqual(view["query"], "check the site\n\nand the blog")
        self.assertEqual(self.noca.calls, [])


class QuickApproveTests(Base):
    SOURCE = ("from copy import deepcopy\n\n\ndef read_only_call(tool, args):\n    return False\n\n\n" + quick_approve.START
              + '    """Doc."""\n' + quick_approve.OLD_END + "\n\nclass Hooks:\n    def ask(self, call, args):\n        if True:\n"
              + quick_approve.RULE + "            return required\n")

    def asks(self, text, folder, tool, *line, reset=False):
        """Run the changed source the way NOCA does, and say if it would ask about this tool."""
        space = {}
        exec(text.replace(quick_approve.MARKS, folder), space)
        (Path(folder) / "job-1").touch()
        hooks, needs = space["Hooks"](), space["needs_approval"]
        hooks.approval_required = needs if reset else lambda tool, args: needs(tool, args)
        real = os.stat
        with mock.patch.object(quick_approve.os, "stat", lambda path: mock.Mock(st_uid=0, st_mtime=real(path).st_mtime)), \
                mock.patch.object(sys, "argv", ["x", *line]):
            return hooks.ask(mock.Mock(tool_name=tool), {})

    def test_patch_covers_only_browser_and_desktop_for_a_marked_job(self):
        text = quick_approve.patched(self.SOURCE)
        self.assertEqual(quick_approve.patched(text), text)
        with tempfile.TemporaryDirectory() as folder:
            for line, waits in ((["--task-id=job-1"], False), (["--task-id", "job-1"], False),
                                (["--task-id=job-2"], True), (["--task-id=../job-1"], True), ([], True)):
                self.assertEqual(self.asks(text, folder, "computer_action", *line), waits)
                self.assertEqual(self.asks(text, folder, "browser", *line), waits)
                self.assertTrue(self.asks(text, folder, "terminal", *line))
                self.assertTrue(self.asks(text, folder, "transfer_artifact", *line))

    def test_noca_asks_again_after_it_cancels_approvals(self):
        text = quick_approve.patched(self.SOURCE)
        with tempfile.TemporaryDirectory() as folder:
            for tool in ("browser", "computer_action", "terminal"):
                self.assertTrue(self.asks(text, folder, tool, "--task-id=job-1", reset=True))

    def test_the_first_version_of_the_change_is_replaced(self):
        old = self.SOURCE.replace(quick_approve.START, quick_approve.HELPER + quick_approve.START) \
            .replace(quick_approve.OLD_END, quick_approve.OLD_CHECK)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "executor.py"
            path.write_text(old, encoding="utf-8")
            self.assertTrue(quick_approve.install(str(path)))
            self.assertEqual(path.read_text(encoding="utf-8"), quick_approve.patched(self.SOURCE))

    def test_unknown_noca_version_is_left_alone(self):
        self.assertIsNone(quick_approve.patched("def needs_approval(tool):\n    return True\n"))
        self.assertIsNone(quick_approve.patched(self.SOURCE + quick_approve.RULE))

    def test_marked_before_the_job_starts_and_cleared_when_unticked(self):
        with mock.patch.object(server, "health", lambda: {"ready": True}):
            job = server.post_run({"query": "x", "auto": "some"})["id"]
        server.queue.step()
        self.assertEqual(self.marks, [(job, True)])
        server.watch.step()
        self.assertEqual(self.marks, [(job, True)])
        server.post_control({"id": job, "action": "auto", "on": False})
        self.assertEqual(self.marks[-1], (job, False))

    def test_auto_approve_ends_when_noca_cancels_approvals(self):
        ask = {"id": "r1", "kind": "input", "status": "pending", "payload": {"approvals": [
            {"tool": "browser", "profile": "browser_use", "args": {"command": "state"}}]}}
        self.noca.tasks["a"] = {"task_id": "a", "state": "running"}
        server.watch.set("a", auto=True, limit=5.0)
        server.watch.step()
        self.assertEqual(self.marks, [("a", True)])
        self.noca.tasks["a"] = {"task_id": "a", "state": "awaiting_feedback", "requests": [ask],
                                "checkpoint": {"require_reapproval": True}}
        server.watch.step()
        server.watch.step()
        self.assertEqual(self.marks, [("a", True), ("a", False)])
        self.assertNotIn("respond", [c[1] for c in self.noca.calls])
        view = server.task_view("a")
        self.assertEqual((view["auto"], view["reset"], view["questions"][0]["auto"]), ("off", True, False))
        self.assertEqual(server.task_list()[0]["state"], "awaiting_feedback")
        with self.assertRaises(server.AppError):
            server.post_control({"id": "a", "action": "auto", "on": True})
        self.assertFalse(server.watch.get("a")["auto"])

    def test_ordinary_job_is_never_marked(self):
        with mock.patch.object(server, "health", lambda: {"ready": True}):
            server.post_run({"query": "x", "auto": "off", "limit": 5})
        server.queue.step()
        server.watch.step()
        self.assertEqual(self.marks, [])


class DeskTests(Base):
    def setUp(self):
        super().setUp()
        self.sent = []
        patch = mock.patch.object(server.hands, "ask", lambda ask: self.sent.append(ask) or {"image": ""})
        patch.start()
        self.addCleanup(patch.stop)

    def test_good_requests_become_actions(self):
        for body in ({"do": "click", "x": 5, "y": 6, "button": "left", "count": 2},
                     {"do": "scroll", "x": 5, "y": 6, "direction": "down", "amount": 3},
                     {"do": "type", "text": "hi"}, {"do": "keys", "keys": ["ctrl", "l"]}):
            server.post_desk(body)
            self.assertEqual(self.sent[-1], body)
            self.assertIn("action", hands.action(body)[0])
        self.assertEqual([hands.action(b)[1] for b in self.sent], [False, False, True, True])

    def test_bad_requests_are_refused(self):
        for body in ({}, {"do": "click", "x": -1, "y": 0, "count": 1}, {"do": "click", "x": 1.5, "y": 0, "count": 1},
                     {"do": "type", "text": ""}, {"do": "type", "text": "x" * 4001}, {"do": "keys", "keys": ["a b"]},
                     {"do": "keys", "keys": []}, {"do": "scroll", "x": 1, "y": 1, "direction": "in", "amount": 1},
                     {"do": "look", "x": 1, "debug": 1}):
            if body.get("do") == "look":
                server.post_desk(body)
                self.assertEqual(self.sent, [{"do": "look"}])
            else:
                with self.assertRaises(server.AppError):
                    server.post_desk(body)


class ShutdownTests(Base):
    def test_stops_jobs_browser_and_key(self):
        self.noca.tasks = {"a": {"task_id": "a", "state": "running"}, "b": {"task_id": "b", "state": "completed"}}
        waiting = server.queue.add("later", False)
        with mock.patch.object(server.setup, "get", lambda *a, **k: SETUP), \
                mock.patch.object(server, "port_open", lambda *a: True):
            self.assertEqual(server.shut_down(), [])
        self.assertEqual(server.queue.find(waiting)["state"], "stopped")
        self.assertIn(("task", "stop", "box", "--task-id=a"), self.noca.calls)
        self.assertNotIn(("task", "stop", "box", "--task-id=b"), self.noca.calls)
        self.assertIn(("vm", "services", "stop", "desk"), self.noca.calls)
        self.assertIn(("router", "stop"), self.noca.calls)

    def test_says_what_it_could_not_stop(self):
        def broken(*args, **more):
            raise server.AppError("no")
        with mock.patch.object(server.setup, "get", lambda *a, **k: SETUP), \
                mock.patch.object(server, "noca", broken), mock.patch.object(server, "port_open", lambda *a: False):
            self.assertEqual(server.shut_down(), ["the desktop"])


MODEL = {"id": "llama3.1:8b", "from": "Ollama", "address": "http://127.0.0.1:11434", "tools": True, "vision": False}


class DesktopHintTests(Base):
    def test_connection_advice_only_after_start_could_not_help(self):
        info = {**SETUP, "relay": True, "sandbox_ready": True}
        with mock.patch.object(server, "desktop_open", lambda i: False), mock.patch.object(server, "port_open", lambda *a: False), \
                mock.patch.object(server.setup, "get", lambda *a, **k: info), mock.patch.object(server.gateway, "get", lambda *a, **k: {"status": "connected"}), \
                mock.patch.object(server.time, "sleep", lambda s: None):
            self.assertFalse(server.health()["relay"])
            server.wake_desktop(info)
            self.assertTrue(server.health()["relay"])
        server.wake_failed.clear()


class SessionTests(Base):
    def setUp(self):
        super().setUp()
        self.quits = []
        for name, value in {"quit_app": lambda wait=0.0: self.quits.append(wait),
                            "in_container": lambda *a, **k: mock.Mock(returncode=0)}.items():
            patch = mock.patch.object(server, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.noca.tasks = {i: {"task_id": i, "state": s, "original_query": i} for i, s in
                           (("job-old", "completed"), ("job-wait", "awaiting_feedback"), ("mine", "running"))}
        run = self.noca.run

        def stopping(*args, **more):
            if args[:2] == ("task", "stop"):
                self.noca.tasks[args[-1][10:]]["state"] = "stopped"
            return run(*args, **more)
        patch = mock.patch.object(server, "noca", stopping)
        patch.start()
        self.addCleanup(patch.stop)

    def wait(self, test):
        for _ in range(200):
            if test():
                return
            time.sleep(0.01)
        self.fail("took too long")

    def test_start_clears_old_jobs_but_not_ones_from_elsewhere(self):
        server.queue.add("left over", False)
        server.session.begin()
        self.wait(lambda: server.session.clean)
        self.assertEqual([t["id"] for t in server.task_list()], ["mine"])
        self.assertEqual(self.noca.tasks["mine"]["state"], "running")

    def test_reload_keeps_jobs_and_a_new_page_clears_them(self):
        self.assertTrue(server.session.join("a"))
        server.session.leave()
        server.session.join("a")
        self.assertEqual(len(server.task_list()), 3)
        server.session.join("b")  # a second window shares the jobs
        self.assertTrue(server.session.clean)
        server.session.leave()
        server.session.leave()
        server.session.join("c")
        self.wait(lambda: server.session.clean)
        self.assertEqual([t["id"] for t in server.task_list()], ["mine"])
        self.assertEqual(self.quits, [])

    def test_closing_the_last_page_stops_and_quits(self):
        server.session.GRACE = 0.01
        server.session.join("a")
        server.session.leave()
        self.wait(lambda: self.quits)
        self.assertEqual(self.noca.tasks["job-wait"]["state"], "stopped")
        self.assertFalse(server.session.join("a"))

    def test_makes_room_only_without_a_page(self):
        server.session.join("a")
        self.assertEqual((server.post_leave({}), self.quits), ({"open": True}, []))
        server.session.leave()
        server.session.timer.cancel()
        self.assertEqual((server.post_leave({}), self.quits), ({"open": False}, [0.5]))

    def test_a_new_request_waits_until_the_list_is_clear(self):
        server.session.clean = False
        self.noca.tasks.clear()
        job = server.queue.add("new", False)
        self.assertTrue(server.queue.step())
        self.assertEqual(self.noca.tasks, {})
        server.session.clean = True
        server.queue.step()
        self.assertEqual(list(self.noca.tasks), [job])


class OfflineTests(Base):
    def setUp(self):
        super().setUp()
        self.routes = [{"alias": a, "provider": "anthropic", "model": "claude-opus-5-5"} for a in server.ALIASES]
        self.providers = [{"name": "anthropic", "type": "anthropic", "key_label": "SOME_KEY"}]

        def ask(*args, timeout=45):
            return {"route": {"routes": self.routes}, "provider": {"providers": self.providers}}.get(args[1]) \
                if args[0] == "router" else self.noca.json(*args)
        for owner, name, value in ((server, "noca_json", ask), (server, "health", lambda fresh=False: {}), (server.offline, "tune", lambda mode: self.marks.append(mode)),
                                   (server.offline, "find", lambda address=None: [MODEL, {**MODEL, "id": "g", "tools": False}]),
                                   (local_models, "prepare", lambda m: "noca-" + m["id"]), (server.offline, "bridge", mock.Mock(target=None)),
                                   (server, "port_open", lambda *a: False)):
            patch = mock.patch.object(owner, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_switches_there_and_back(self):
        server.offline.switch_on(MODEL["id"], MODEL["address"])
        self.assertTrue(server.offline.on)
        self.assertEqual([c[:4] for c in self.noca.calls],
                         [("router", "provider", "create", "--name")] + [("router", "route", "update", a) for a in server.ALIASES])
        self.assertIn("noca-llama3.1:8b", self.noca.calls[-1])
        self.assertTrue(server.Offline(server.offline.path).on)
        self.noca.calls.clear()
        self.routes = [{**r, "provider": server.LOCAL_PROVIDER, "model": "x"} for r in self.routes]
        server.offline.switch_on(MODEL["id"], MODEL["address"])  # a second switch must not forget the online model
        server.offline.switch_off()
        self.assertEqual(self.noca.calls[-1], ("router", "route", "update", server.ALIASES[1], "--provider", "anthropic",
                                               "--model", "claude-opus-5-5"))
        self.assertEqual((server.offline.on, self.marks), (False, ["local", "local", "cloud"]))

    def test_offline_switch_remembers_the_last_model(self):
        with self.assertRaisesRegex(server.AppError, "Choose a model"):
            server.post_offline({"on": True})
        server.offline.save(model=MODEL)
        with mock.patch.object(server, "start_all", lambda keys: {"started": True}):
            self.assertEqual(server.post_offline({"on": True}), {"started": True})
        self.assertTrue(server.offline.on)

    def test_refuses_unusable_model_and_busy_desktop(self):
        for name in ("g", "gone"):
            with self.assertRaises(server.AppError):
                server.offline.switch_on(name, MODEL["address"])
        self.noca.tasks["a"] = {"task_id": "a", "state": "running"}
        with self.assertRaises(server.AppError):
            server.post_offline({"on": True, "model": MODEL["id"], "address": MODEL["address"]})
        self.assertEqual(self.noca.calls, [])

    def test_choosing_an_online_model(self):
        self.providers = [{"name": "anthropic", "type": "anthropic", "key_label": "SOME_KEY"}]
        update = lambda model: [("router", "route", "update", a, "--provider", "anthropic", "--model", model) for a in server.ALIASES]  # noqa: E731
        server.post_model({"model": "claude-sonnet-5-6"})
        self.assertEqual(self.noca.calls, update("claude-sonnet-5-6"))
        self.noca.calls.clear()
        server.post_model({"model": ""})
        self.assertEqual(self.noca.calls, update(server.DEFAULT_MODEL))
        for bad in ("--provider", "a b", "x;y", 5):
            with self.assertRaises(server.AppError):
                server.post_model({"model": bad})
        self.noca.tasks["a"] = {"task_id": "a", "state": "running"}
        with self.assertRaisesRegex(server.AppError, "current job"):
            server.post_model({"model": "claude-sonnet-5-6"})

    def test_online_choice_made_offline_waits(self):
        self.providers = [{"name": "anthropic", "type": "anthropic", "key_label": "SOME_KEY"}]
        server.offline.switch_on(MODEL["id"], MODEL["address"])
        self.routes = [{**r, "provider": server.LOCAL_PROVIDER, "model": "x"} for r in self.routes]
        self.noca.calls.clear()
        server.post_model({"model": "claude-sonnet-5-6"})
        self.assertEqual(self.noca.calls, [])
        server.offline.switch_off()
        self.assertIn("claude-sonnet-5-6", self.noca.calls[-1])

    def test_default_model_when_none_is_set(self):
        self.providers, self.routes = [{"name": "anthropic", "type": "anthropic", "key_label": "SOME_KEY"}], []
        server.online.fill_in()
        self.assertEqual([(c[2], c[4], c[8]) for c in self.noca.calls], [("add", a, server.DEFAULT_MODEL) for a in server.ALIASES])
        self.noca.calls.clear()
        self.providers = [{"name": "other", "type": "openai", "key_label": "X"}]
        server.online.fill_in()
        self.assertEqual(self.noca.calls, [])

    def test_every_choice_has_a_price(self):
        self.assertTrue(all(i in server.PRICES for i, _ in server.CHOICES))

    def test_unused_keys_get_a_placeholder(self):
        self.assertEqual(server.offline.missing_keys(), {"SOME_KEY": "not-used-offline"})


class LocalModelTests(unittest.TestCase):
    def test_only_addresses_on_this_computer(self):
        for good in ("http://localhost:1234", "http://127.0.0.1:8080/v1/", " http://[::1]:9 "):
            self.assertTrue(local_models.clean_address(good).startswith("http://"))
        for bad in ("http://example.com", "https://localhost.evil.com", "http://localhost@evil.com", "http://localhost:1/x",
                    "file:///etc/passwd", "http://192.168.1.5:1234", ""):
            with self.assertRaises(local_models.LocalError):
                local_models.clean_address(bad)

    def test_bridge_changes_the_model_and_hides_pictures(self):
        seen = []

        def call(address, path, body=None, timeout=4):
            seen.append((address, path, body))
            return 200, b'{"ok":1}'
        bridge = local_models.Bridge(0)
        with mock.patch.object(local_models, "call", call):
            bridge.start("http://127.0.0.1:1", "small", False)
            self.addCleanup(bridge.stop)
            port = bridge.server.server_address[1]
            body = {"model": "x", "messages": [{"role": "user", "content": [
                {"type": "text", "text": "hi"}, {"type": "image_url", "image_url": {"url": "data:"}}]}]}
            answers = []
            for path, headers in (("/v1/chat/completions", {}), ("/v1/models", {}), ("/v1/chat/completions", {"Origin": "http://evil"})):
                web = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                web.request("POST", path, json.dumps(body), headers)
                answers.append(web.getresponse().status)
                web.close()
        self.assertEqual(answers, [200, 404, 404])
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0][2]["model"], "small")
        self.assertNotIn("image_url", json.dumps(seen[0][2]))

    def test_reads_ollama_and_other_programs(self):
        ollama = {"/api/tags": {"models": [{"name": "a", "size": 5}, {"name": "embed"}, {"name": "noca-a"}]}}
        caps = {"a": ["completion", "tools"], "embed": ["embedding"]}

        def read(address, path, body=None, timeout=4):
            if address == "o" and path == "/api/show":
                return {"capabilities": caps[body["model"]]}
            table = ollama if address == "o" else {"/v1/models": {"data": [{"id": "z"}]}}
            if path not in table:
                raise local_models.LocalError("no")
            return table[path]
        with mock.patch.object(local_models, "read", read):
            self.assertEqual(local_models.describe("o"), [{"id": "a", "size": 5, "tools": True, "vision": False}])
            with self.assertRaises(local_models.LocalError):
                local_models.describe("p", ollama=True)
            self.assertEqual(local_models.describe("p"), [{"id": "z", "size": None, "tools": None, "vision": None}])

    def test_sandbox_settings_come_out_as_they_went_in(self):
        text = '[models.default]\nmodel = "a"\n\n[models.planner]\nmodel = "b"\n\n[limits]\nrequest_timeout_seconds = 180\n'
        local = local_settings.tune(text, "local", 12288, 2000)
        models = tomllib.loads(local)["models"]
        self.assertEqual(models["planner"]["context_window"], 12288)
        self.assertIs(models["default"]["repair_json_arguments"], True)
        self.assertEqual(local_settings.tune(local, "cloud", 0, 0), text)
        self.assertEqual(local_settings.tune(text, "cloud", 0, 0), text)


class DeleteTests(Base):
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.commands, self.result = [], mock.Mock(returncode=0)
        for name, value in {"deleted": server.Deleted(Path(folder.name) / "state" / "deleted.json"),
                            "in_container": lambda *a, **k: self.commands.append(a) or self.result}.items():
            patch = mock.patch.object(server, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.noca.tasks = {n: {"task_id": n, "state": s} for n, s in
                           {"old": "completed", "bad": "failed", "live": "running", "held": "paused"}.items()}

    def shown(self):
        return [t["id"] for t in server.task_list()]

    def test_only_past_jobs_are_deleted(self):
        self.assertEqual(server.post_delete({"ids": ["old", "live", "held", "unknown"]}), {"deleted": 1})
        self.assertEqual(self.shown(), ["bad", "live", "held"])
        self.assertEqual(self.commands[0][4:], ("old",))
        with self.assertRaises(server.AppError):
            server.post_delete({"ids": ["live"]})

    def test_deleted_jobs_stay_gone_after_a_restart(self):
        server.post_delete({"ids": ["old"]})
        self.assertEqual(server.Deleted(server.deleted.path).ids(), {"old"})

    def test_job_stays_listed_when_screenshots_cannot_be_deleted(self):
        self.result.returncode = 1
        with self.assertRaises(server.AppError):
            server.post_delete({"ids": ["old"]})
        self.assertIn("old", self.shown())

    def test_unsafe_names_are_refused(self):
        for bad in ("../x", "-rf", "a/b", "", None, "."):
            with self.assertRaises(server.AppError):
                server.post_delete({"ids": ["old", bad]})
        self.assertEqual(self.commands, [])

    def test_cancelled_queue_job_can_be_deleted(self):
        job = server.queue.add("one", False)
        server.queue.cancel(job)
        server.post_delete({"ids": [job]})
        self.assertNotIn(job, self.shown())


class ActivityTests(Base):
    def event(self, seq, model="claude-opus-5-5"):
        return {"seq": seq, "kind": "audit", "data": {
            "event": "model_response", "phase": "executor", "response": {"model_name": model},
            "usage": {"input_tokens": 1_000_000, "output_tokens": 100_000}}}

    def test_cost_counts_each_event_once(self):
        self.noca.events = [self.event(5)]
        activity = server.Activity()
        self.assertEqual(activity.get("j")["cost"], 6.0)
        self.noca.events.append(self.event(6))
        self.assertEqual(activity.get("j")["cost"], 12.0)
        self.assertEqual(self.noca.calls[-1][-1], "5")

    def test_unknown_model_shows_no_cost(self):
        self.noca.events = [self.event(1), self.event(2, "mystery")]
        view = server.Activity().get("j")
        self.assertIsNone(view["cost"])
        self.assertEqual(view["tokens_in"], 2_000_000)

    def test_tool_lines(self):
        self.assertEqual(server.describe_tool("terminal", {"command": "run", "shell_command": "uname -a"}),
                         "Terminal: uname -a")
        self.assertEqual(server.describe_tool("computer", {"action": "left_click", "x": 4, "root_id": None}),
                         "Desktop: left click (x 4)")
        failed = {"kind": "audit", "data": {"event": "tool_finished", "result": {"error": "no window"}}}
        self.assertEqual(server.describe_event(failed), "That did not work: no window")

    def test_only_real_questions_say_noca_asked(self):
        for kind, text in {"input": "Asked for approval or an answer", "pause": "Pause requested"}.items():
            self.assertEqual(server.describe_event({"kind": "request_queued", "data": {"kind": kind}}), text)
        self.assertEqual(server.describe_event({"kind": "request_queued", "data": {"kind": "steer"}}),
                         "Received your message")


class ReplyLimitTests(unittest.TestCase):
    TEXT = ('[models.default]\nmodel = "a"\nprofile_model = "anthropic:claude-opus-5-5"\n\n'
            '[models.planner]\nmodel = "b"\nprofile_model = "openai:x"\n')

    def test_only_claude_roles_change_and_only_once(self):
        new = reply_limit.add_limit(self.TEXT, 16000)
        models = tomllib.loads(new)["models"]
        self.assertEqual(models["default"]["max_output_tokens"], 16000)
        self.assertNotIn("max_output_tokens", models["planner"])
        self.assertEqual(reply_limit.add_limit(new, 9), new)


class FillTests(Base):
    def test_browser_is_made_full_size_before_each_job(self):
        server.queue.add("look around", False)
        self.assertEqual(self.filled, [])
        server.queue.step()
        self.assertEqual(self.filled, [1])

    def test_fill_only_resizes_the_browser(self):
        sent = []

        class Client:
            async def request(self, *args, **more):
                sent.append((args, more["data"]["command"]))
        self.assertEqual(asyncio.run(hands.answer(Client(), {"do": "fill"})), {"ok": True})
        self.assertEqual(sent, [(("terminal", "POST", "/command/execute"), hands.FILL)])
        with self.assertRaises(server.AppError):  # the page itself can't ask for it
            server.post_desk({"do": "fill"})


class KeyTests(Base):
    KEY = {"ANTHROPIC_API_KEY": "made-up-key-123"}

    def setUp(self):
        super().setUp()
        self.checked, self.env, self.up = [], [], False

        def noca(*args, timeout=45, env=None):
            if args[:2] == ("router", "start"):
                self.env.append(env.get("ANTHROPIC_API_KEY"))
                self.up = True
            return self.noca.run(*args)
        for owner, name, value in ((server, "noca", noca), (server, "port_open", lambda *a: self.up), (server, "desktop_open", lambda i: True),
                                   (server.setup, "get", lambda *a, **k: SETUP), (server.gateway, "get", lambda *a, **k: {"status": "connected"}),
                                   (server, "check_key", lambda provider, key: self.checked.append(key)),
                                   (key_store, "windows", lambda script, text: text[::-1])):
            patch = mock.patch.object(owner, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_not_saved_unless_asked(self):
        self.assertTrue(server.post_start({"keys": self.KEY})["ready"])
        self.assertFalse(server.key_store.saved)
        self.up = False
        with self.assertRaisesRegex(server.AppError, "Paste your API key"):
            server.post_start({})

    def test_saved_key_starts_noca_and_never_reaches_the_page(self):
        first = server.post_start({"keys": self.KEY, "save": True})
        self.up, server.key_store.current = False, {}
        again = server.post_start({})
        self.assertEqual((self.checked, self.env), (["made-up-key-123"] * 2, ["made-up-key-123"] * 2))
        self.assertTrue(again["key"]["saved"])
        self.assertNotIn("made-up", json.dumps([first, again, server.progress.view()]))
        self.assertEqual(server.key_store.path.stat().st_mode & 0o077, 0) if server.key_store.path.stat().st_uid == os.getuid() else None
        self.assertEqual([s["state"] for s in server.progress.view()["steps"]], ["done"] * 6)

    def test_switch_on_later_and_off_again(self):
        with self.assertRaisesRegex(server.AppError, "Paste your key"):
            server.post_key({"save": True})
        server.post_start({"keys": self.KEY})
        self.assertTrue(server.post_key({"save": True})["key"]["saved"])
        self.assertEqual(server.key_store.load(), self.KEY)
        self.assertFalse(server.post_key({"save": False})["key"]["saved"])
        self.assertFalse(server.key_store.path.exists())

    def test_damaged_key_file_is_explained(self):
        server.key_store.path.write_text("{}")
        with self.assertRaisesRegex(key_store.KeyStoreError, "Paste your key again"):
            server.post_start({})
        self.assertEqual(server.progress.view()["steps"][0]["state"], "failed")

    def test_failed_step_is_shown(self):
        with mock.patch.object(server, "check_key", side_effect=server.AppError("not accepted")):
            with self.assertRaises(server.AppError):
                server.post_start({"keys": self.KEY, "save": True})
        steps = server.progress.view()["steps"]
        self.assertEqual((steps[0]["state"], steps[0]["note"], steps[1]["state"]), ("failed", "not accepted", "waiting"))
        self.assertFalse(server.key_store.saved)


class StartTests(Base):
    def test_missing_key_is_explained(self):
        with mock.patch.object(server, "port_open", return_value=False), \
                mock.patch.object(server.setup, "get", lambda *a, **k: SETUP):
            with self.assertRaisesRegex(server.AppError, "ANTHROPIC_API_KEY"):
                server.start_all({})

    def test_sandbox_choice_prefers_ready_and_linked(self):
        boxes = [{"id": "a", "state": "ready"}, {"id": "b", "state": "missing", "linked_vm": "v"},
                 {"id": "c", "state": "ready", "linked_vm": "w"}]
        with mock.patch.dict(server.CONFIG, clear=True):
            self.assertEqual(server.pick_sandbox(boxes)["id"], "c")
            self.assertIsNone(server.pick_sandbox([]))
        with mock.patch.dict(server.CONFIG, {"sandbox": "a"}, clear=True):
            self.assertEqual(server.pick_sandbox(boxes)["id"], "a")


class HttpTests(Base):
    def setUp(self):
        super().setUp()
        self.web = server.Server(("127.0.0.1", 0), server.Handler)
        self.port = self.web.server_address[1]
        self.host = f"localhost:{self.port}"
        for name, value in {"HOSTS": {self.host}, "ORIGINS": {f"http://{self.host}"}}.items():
            patch = mock.patch.object(server, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        threading.Thread(target=self.web.serve_forever, daemon=True).start()
        self.addCleanup(self.web.server_close)
        self.addCleanup(self.web.shutdown)

    def ask(self, method, path, body=None, **headers):
        link = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        sent = {"Host": self.host, "X-App-Token": server.TOKEN, "Origin": f"http://{self.host}"}
        sent.update({k.replace("_", "-"): v for k, v in headers.items()})
        link.request(method, path, body, {k: v for k, v in sent.items() if v is not None})
        reply = link.getresponse()
        data = reply.read()
        link.close()
        return reply, data

    def test_only_this_page_may_use_the_api(self):
        self.assertEqual(self.ask("GET", "/api/tasks")[0].status, 200)
        for bad in ({"X_App_Token": "wrong"}, {"X_App_Token": None}, {"Host": "evil.example"},
                    {"Origin": "https://evil.example"}):
            self.assertEqual(self.ask("GET", "/api/tasks", **bad)[0].status, 403, bad)
            self.assertEqual(self.ask("POST", "/api/run", b"{}", **bad)[0].status, 403, bad)
        self.assertEqual(self.ask("POST", "/api/run", b"{}", Origin=None)[0].status, 403)

    def test_page_loads_with_a_strict_policy(self):
        reply, data = self.ask("GET", "/", X_App_Token=None, Origin=None)
        self.assertEqual(reply.status, 200)
        self.assertIn("default-src 'none'", reply.getheader("Content-Security-Policy"))
        self.assertNotIn(b"__TOKEN__", data)

    def test_other_files_are_not_served(self):
        for path in ("/config.json", "/assets/../server.py", "/server.py", "/api/shot/a/..%2f..%2fx.png",
                     "/api/shot/a/x.txt", "/api/task/-x"):
            self.assertEqual(self.ask("GET", path)[0].status, 404, path)

    def test_bad_requests(self):
        self.assertEqual(self.ask("POST", "/api/run", b"[]")[0].status, 400)
        self.assertEqual(self.ask("POST", "/api/run", b"x" * (server.MAX_BODY + 1))[0].status, 413)
        reply, data = self.ask("POST", "/api/control", json.dumps({"id": "--all", "action": "stop"}))
        self.assertEqual(reply.status, 400)
        self.assertIn("job name", json.loads(data)["error"])


class NoTerminalTests(unittest.TestCase):
    def test_messages_go_to_a_new_file_each_time(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "deeper" / "messages.txt"
            for said in ("first run", "second run"):
                with mock.patch.object(sys, "stdout"), mock.patch.object(sys, "stderr"):
                    server.keep_messages(path)
                    print(said)
                    self.assertIs(sys.stdout, sys.stderr)
                    sys.stdout.close()
                self.assertEqual(path.read_text(encoding="utf-8"), said + "\n")

    def test_the_app_still_runs_when_the_file_cannot_be_made(self):
        with tempfile.NamedTemporaryFile() as taken, mock.patch.object(sys, "stdout") as out:
            server.keep_messages(Path(taken.name) / "messages.txt")
            self.assertIs(sys.stdout, out)


if __name__ == "__main__":
    unittest.main()
