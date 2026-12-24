"""Finds AI models already on this computer and lets NOCA use them.

Works with Ollama, LM Studio, llama.cpp and anything else that offers the usual
/v1/chat/completions address on this computer. Nothing is downloaded, and only
addresses on this computer are accepted, so requests cannot leave it.
"""
import http.server
import json
import os
import re
import shutil
import subprocess
import threading
import urllib.error
import urllib.request
from pathlib import Path

PLACES = (("Ollama", "http://127.0.0.1:11434"), ("LM Studio", "http://127.0.0.1:1234"),
          ("llama.cpp", "http://127.0.0.1:8080"))
LOCAL = re.compile(r"http://(localhost|127\.0\.0\.1|\[::1\])(:\d{1,5})?")
CURL = "/mnt/c/Windows/System32/curl.exe"  # from WSL, Windows programs on 127.0.0.1 are only reachable this way
WINDOW = 12288
HIDDEN = "[A screenshot was here. This model cannot see pictures. Use text, the browser's content command or the terminal.]"


class LocalError(Exception):
    pass


def clean_address(text):
    address = text.strip().rstrip("/").removesuffix("/v1")
    if not LOCAL.fullmatch(address):
        raise LocalError("Use an address on this computer, such as http://localhost:1234.")
    return address


def direct(url, body, timeout):
    request = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=timeout) as answer:
            return answer.status, answer.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


def through_windows(url, body, timeout):
    command = [CURL, "-s", "--noproxy", "*", "-m", str(int(timeout)), "-w", "\n%{http_code}", "-H", "Content-Type: application/json"]
    if body is not None:
        command += ["--data-binary", "@-"]
    done = subprocess.run([*command, url], input=body or b"", capture_output=True, timeout=timeout + 10, cwd="/mnt/c")
    text, _, code = done.stdout.rpartition(b"\n")
    if done.returncode or not code.strip().isdigit() or code.strip() == b"000":
        raise OSError("no answer")
    return int(code), text


def call(address, path, body=None, timeout=4):
    """Returns (status, bytes). Tries this system first, then Windows when running under WSL."""
    raw = None if body is None else json.dumps(body).encode()
    ways = [direct] + ([through_windows] if os.path.exists(CURL) else [])
    for way in ways:
        try:
            return way(address + path, raw, timeout)
        except (OSError, subprocess.TimeoutExpired):
            continue
    raise LocalError("That program did not answer. Check that it is running.")


def read(address, path, body=None, timeout=4):
    status, raw = call(address, path, body, timeout)
    if status != 200:
        raise LocalError(f"That program answered with error {status}.")
    try:
        return json.loads(raw)
    except ValueError:
        raise LocalError("That address did not answer like an AI model program.") from None


def describe(address, ollama=False):
    """The models one program offers. tools and vision are True, False or None (not known)."""
    try:
        tags = read(address, "/api/tags", timeout=10 if ollama else 4).get("models")
    except (LocalError, AttributeError):
        if ollama:  # still starting; a half answer would offer models that cannot work
            raise LocalError("Ollama is still starting.") from None
        tags = None
    if isinstance(tags, list):
        found = []
        for item in tags:
            name = item.get("name", "")
            if name.startswith("noca-"):  # our own copies with a larger memory
                continue
            can = read(address, "/api/show", {"model": name}).get("capabilities") or []
            if "completion" in can:
                found.append({"id": name, "size": item.get("size"), "tools": "tools" in can, "vision": "vision" in can})
        return found
    try:
        rich = read(address, "/api/v0/models").get("data")  # LM Studio says more here
    except (LocalError, AttributeError):
        rich = None
    listed = rich if isinstance(rich, list) else read(address, "/v1/models").get("data")
    if not isinstance(listed, list):
        raise LocalError("That address did not answer like an AI model program.")
    return [{"id": m["id"], "size": None,
             "tools": "tool_use" in m["capabilities"] if isinstance(m.get("capabilities"), list) else None,
             "vision": m["type"] == "vlm" if m.get("type") else None}
            for m in listed if isinstance(m.get("id"), str) and not m["id"].startswith("noca-") and m.get("type") not in ("embeddings", "embedding")]


def find(extra=""):
    """Every usable model on this computer, asking all the usual places at the same time."""
    places = [("Your address", extra)] if extra else []
    places += [p for p in PLACES if p[1] != extra]
    results = [None] * len(places)

    def look(i, name, address):
        try:
            results[i] = [{**m, "from": name, "address": address} for m in describe(address, name == "Ollama")]
        except (LocalError, KeyError, TypeError, AttributeError):
            results[i] = []
    threads = [threading.Thread(target=look, args=(i, *p)) for i, p in enumerate(places)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return [m for some in results for m in some or []]


def ollama_program():
    here = shutil.which("ollama")
    if here:
        return here
    users = Path("/mnt/c/Users")
    try:
        return str(next(users.glob("*/AppData/Local/Programs/Ollama/ollama.exe")))
    except (StopIteration, OSError):
        return None


class Ollama:
    """Starts Ollama when it is installed but not running, and stops only what it started."""

    def __init__(self):
        self.process = None

    def start(self):
        program = ollama_program()
        if not program or self.process and self.process.poll() is None:
            return
        try:
            self.process = subprocess.Popen([program, "serve"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                            stderr=subprocess.DEVNULL, cwd="/mnt/c" if program.startswith("/mnt/") else None)
        except OSError:
            self.process = None

    def stop(self):
        process, self.process = self.process, None
        if process and process.poll() is None:
            process.terminate()
            try:
                process.wait(5)
            except subprocess.TimeoutExpired:
                process.kill()


def prepare(model):
    """Ollama gives models a small memory by default. Make a copy with more; it shares the same files on disk."""
    if model["from"] != "Ollama" and not is_ollama(model["address"]):
        return model["id"]
    name = "noca-" + re.sub(r"[^A-Za-z0-9._:-]+", "-", model["id"])
    read(model["address"], "/api/create", {"model": name, "from": model["id"], "parameters": {"num_ctx": WINDOW},
                                           "stream": False}, timeout=30)
    return name


def is_ollama(address):
    try:
        return "models" in read(address, "/api/tags")
    except LocalError:
        return False


def unload(address, name):
    try:
        read(address, "/api/generate", {"model": name, "keep_alive": 0}, timeout=10)
    except LocalError:
        pass


def without_pictures(body):
    for message in body.get("messages") or []:
        parts = message.get("content")
        if isinstance(parts, list):
            message["content"] = [{"type": "text", "text": HIDDEN} if p.get("type") == "image_url" else p for p in parts]
    return body


class Bridge:
    """A small address for NOCA's router that passes requests to the chosen model and nowhere else."""

    def __init__(self, port):
        self.port, self.server, self.target = port, None, None

    def start(self, address, name, vision):
        self.target = (address, name, vision)
        if self.server:
            return
        bridge = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def send(self, code, data):
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self):
                if self.path != "/v1/chat/completions" or self.headers.get("Origin"):
                    return self.send(404, b"{}")
                address, name, vision = bridge.target
                try:
                    body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                    body.update(model=name, stream=False)
                    code, data = call(address, "/v1/chat/completions",
                                      body if vision else without_pictures(body), timeout=570)
                except (LocalError, ValueError, AttributeError, TypeError):
                    code, data = 502, b'{"error":{"message":"the local model did not answer"}}'
                try:
                    self.send(code, data)
                except OSError:
                    pass

        class Server(http.server.ThreadingHTTPServer):
            daemon_threads = True
        try:
            self.server = Server(("127.0.0.1", self.port), Handler)
        except OSError:
            raise LocalError(f"Port {self.port} is in use. Set another local_port in config.json.") from None
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self):
        server, self.server, self.target = self.server, None, None
        if server:
            server.shutdown()
            server.server_close()
