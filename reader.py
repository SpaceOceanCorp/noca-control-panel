"""Keeps one small program (peek.py) running in the sandbox, so reading a job takes milliseconds instead of seconds."""
import json
import subprocess
import threading
import time


class NoReader(Exception):
    """The quick way is not available right now. Ask NOCA itself instead."""


class Reader:
    REST = 10  # seconds to leave it alone after it failed

    def __init__(self, command, changed=lambda: None):
        self.command, self.changed = command, changed
        self.lock, self.process, self.failed = threading.RLock(), None, 0.0
        self.turn, self.answers, self.number = threading.Condition(), {}, 0

    def alive(self):
        return self.process is not None and self.process.poll() is None

    def start(self):
        with self.lock:
            if self.alive():
                return self.process
            if self.failed and time.monotonic() - self.failed < self.REST:
                raise NoReader("resting")
            ready = threading.Event()
            try:
                process = subprocess.Popen(self.command(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                           stderr=subprocess.DEVNULL)
            except OSError:
                process = None
            if process:
                threading.Thread(target=self.listen, args=(process, ready), daemon=True).start()
                ready.wait(10)
            if not process or process.poll() is not None or not ready.is_set():
                self.failed = time.monotonic()
                if process:
                    process.kill()
                raise NoReader("did not start")
            self.process, self.failed = process, 0.0
            return process

    def listen(self, process, ready):
        for line in process.stdout:
            try:
                said = json.loads(line)
            except ValueError:
                break
            if said.get("ready"):
                ready.set()
            if "n" in said:
                with self.turn:
                    if said["n"] in self.answers:
                        self.answers[said["n"]] = said
                        self.turn.notify_all()
            else:
                self.changed()
        process.kill()
        process.wait()
        ready.set()
        with self.turn:
            self.turn.notify_all()

    def ask(self, what, wait=10, **more):
        process = self.start()
        with self.turn:
            self.number += 1
            number = self.number
            self.answers[number] = None
        try:
            with self.lock:
                process.stdin.write(json.dumps({"n": number, "do": what, **more}).encode() + b"\n")
                process.stdin.flush()
            with self.turn:
                self.turn.wait_for(lambda: self.answers[number] or process.poll() is not None, wait)
                said = self.answers[number]
        except OSError:
            said = None
        finally:
            with self.turn:
                self.answers.pop(number, None)
        if not said:
            self.stop()
            raise NoReader("did not answer")
        if "error" in said:
            raise LookupError(said["error"])
        return said["ok"]

    def stop(self):
        with self.lock:
            process, self.process = self.process, None
        if process and process.poll() is None:
            try:
                process.stdin.close()
                process.wait(2)
            except (OSError, subprocess.TimeoutExpired):
                process.kill()
