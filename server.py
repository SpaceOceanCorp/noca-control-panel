#!/usr/bin/env python3
"""Space Ocean Control Panel for NOCA: a local web page that runs NVIDIA NOCA for you.

Runs on Linux, macOS or WSL with only the Python standard library. It listens
on 127.0.0.1 only. API keys are passed to NOCA's router and are never written
to disk or logged by this app.
"""
import base64
import http.server
import json
import os
import queue as queues
import re
import secrets
import select
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

import local_models
from key_store import KeyStore, KeyStoreError

HERE = Path(__file__).resolve().parent
TASK_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
SHOT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,200}\.png")
MAX_BODY = 64 * 1024
VM_PORTS = (8000, 8001, 8002)
MULTIPASS = ("multipass", "/mnt/c/Program Files/Multipass/bin/multipass.exe")
EDGE = "/mnt/c/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"
PAGE = (HERE / "index.html").read_text(encoding="utf-8")  # read once, so an update never mixes old and new
FINISHED = ("completed", "failed", "stopped")
# US dollars per million tokens (input, output). List prices, December 2026.
PRICES_DATE = "December 2026"
PRICES = {
    "claude-fable-5-2": (8, 40), "claude-opus-5-6": (4, 20), "claude-opus-5-5": (4, 20),
    "claude-opus-5": (5, 25), "claude-sonnet-5-6": (2, 10), "claude-sonnet-5-5": (2, 10),
    "claude-sonnet-5": (2, 10), "claude-sonnet-4-6": (3, 15), "claude-haiku-4-5": (1, 5),
    "claude-haiku-5-5": (0.5, 2.5),  # its price for long prompts; short ones cost less, so this never guesses low
}
DEFAULT_MODEL = "claude-opus-5-5"  # used when nobody has chosen one, and the only one tested with NOCA
CHOICES = [("claude-opus-5-5", "Claude Opus 5.5"), ("claude-opus-5-6", "Claude Opus 5.6"),
           ("claude-sonnet-5-6", "Claude Sonnet 5.6"), ("claude-haiku-5-5", "Claude Haiku 5.5"),
           ("claude-fable-5-2", "Claude Fable 5.2")]


class AppError(Exception):
    """A problem that is safe and useful to show to the user."""


def load_config(path=HERE / "config.json"):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        data = {}
    except ValueError:
        sys.exit("config.json is not valid JSON.")
    if not isinstance(data, dict):
        sys.exit("config.json must hold one JSON object.")
    return data


CONFIG = load_config()
PORT = int(os.environ.get("NOCA_APP_PORT") or CONFIG.get("port", 8791))
ROUTER_PORT = int(CONFIG.get("router_port", 8090))
REPLY_LIMIT = int(CONFIG.get("reply_limit", 16000))
TOKEN = secrets.token_urlsafe(32)
HOSTS = {f"localhost:{PORT}", f"127.0.0.1:{PORT}"}
ORIGINS = {f"http://{h}" for h in HOSTS}
STATE = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") \
    / "noca-control-panel"
DELETED_FILE, OFFLINE_FILE = STATE / "deleted.json", STATE / "offline.json"
key_store = KeyStore(STATE / "key.json")
LOCAL_PORT = int(CONFIG.get("local_port", 8792))


# ---------------------------------------------------------------- NOCA itself

def noca_path():
    chosen = os.environ.get("NOCA_BIN") or CONFIG.get("noca")
    if chosen:
        return str(Path(chosen).expanduser())
    return shutil.which("noca") or str(Path.home() / ".local" / "bin" / "noca")


def noca(*args, timeout=45, env=None):
    try:
        done = subprocess.run([noca_path(), *args], capture_output=True, text=True, timeout=timeout,
                              stdin=subprocess.DEVNULL, env=env)
    except (FileNotFoundError, PermissionError):
        raise AppError("The NOCA program was not found. Install NOCA, or set its path in config.json.") from None
    except subprocess.TimeoutExpired:
        raise AppError("NOCA took too long to answer. Try again in a moment.") from None
    if done.returncode:
        text = (done.stderr or done.stdout).strip().splitlines()
        raise AppError(text[-1][:400] if text else "NOCA reported a problem with no details.")
    return done.stdout


def noca_json(*args, timeout=45):
    try:
        return json.loads(noca(*args, "-o", "json", timeout=timeout))
    except json.JSONDecodeError:
        raise AppError("NOCA sent back something this app could not read.") from None


def port_open(host, port, timeout=1.0):
    try:
        with socket.create_connection((host, port), timeout):
            return True
    except (OSError, OverflowError):
        return False


class Cached:
    """Remember a slow answer for a while. Errors are not remembered."""

    def __init__(self, work, seconds):
        self.work, self.seconds = work, seconds
        self.lock, self.at, self.value = threading.Lock(), None, None

    def get(self, fresh=False):
        with self.lock:
            if fresh or self.at is None or time.monotonic() - self.at > self.seconds:
                self.value = self.work()
                self.at = time.monotonic()
            return self.value


def pick_sandbox(boxes):
    wanted = CONFIG.get("sandbox")
    if wanted:
        return next((b for b in boxes if wanted in (b.get("id"), b.get("name"))), None)
    linked = [b for b in boxes if b.get("linked_vm")] or boxes
    return next((b for b in linked if b.get("state") == "ready"), linked[0] if linked else None)


def wsl_host():
    """The Windows side of a WSL network, or None when this is not WSL."""
    try:
        if "microsoft" not in Path("/proc/version").read_text().lower():
            return None
        for line in Path("/proc/net/route").read_text().splitlines()[1:]:
            parts = line.split()
            if parts[1] == "00000000":
                return socket.inet_ntoa(bytes.fromhex(parts[2])[::-1])
    except (OSError, ValueError, IndexError):
        pass
    return None


def read_setup():
    box = pick_sandbox(noca_json("sandbox", "list").get("sandboxes") or []) or {}
    vms = noca_json("vm", "list").get("vms") or []
    vm = next((v for v in vms if v.get("id") == box.get("linked_vm")), {})
    providers = {p.get("name"): p for p in noca_json("router", "provider", "list").get("providers") or []}
    models, keys = {}, {}
    for route in noca_json("router", "route", "list").get("routes") or []:
        provider = providers.get(route.get("provider")) or {}
        if route.get("alias") in ("noca/planning", "noca/general"):
            models[route["alias"]] = route.get("model")
            if provider.get("key_label"):
                keys[provider["key_label"]] = provider
    return {
        "sandbox": box.get("id"), "sandbox_ready": box.get("state") == "ready" and bool(box.get("linked_vm")),
        "vm": vm.get("id"), "host": vm.get("address"), "models": models, "keys": keys,
        "relay": bool(vm.get("address")) and vm.get("address") == wsl_host(),
    }


setup = Cached(read_setup, 30)
gateway = Cached(lambda: noca_json("gateway", "status").get("status") == "connected", 20)


def sandbox():
    name = setup.get()["sandbox"]
    if not name:
        raise AppError("NOCA has no sandbox yet. Follow NVIDIA's quickstart to create one and link it to a desktop.")
    return name


def service_open(host, port, timeout=3.0):
    """Like port_open, but a Windows port forward with nothing behind it does not count."""
    context = ssl.create_default_context()
    context.check_hostname, context.verify_mode = False, ssl.CERT_NONE  # only asks "is anyone there?"
    try:
        with socket.create_connection((host, port), timeout) as plain, context.wrap_socket(plain):
            return True
    except ssl.SSLEOFError:
        return False
    except ssl.SSLError:
        return True  # something answered, but without TLS
    except (OSError, OverflowError):
        return False


def desktop_open(info):
    return bool(info["host"]) and all(service_open(info["host"], p) for p in VM_PORTS)


def health(fresh=False):
    value = {"gateway": False, "sandbox": False, "desktop": False, "relay": False,
             "models": [], "keys": [], "vm": None, "online": None}
    try:
        value["gateway"] = gateway.get(fresh)
        info = setup.get(fresh)
        value.update(sandbox=info["sandbox_ready"], desktop=desktop_open(info),
                     relay=info["relay"] and wake_failed.is_set(),
                     vm=info["vm"], keys=sorted(info["keys"]),
                     models=sorted({m for m in info["models"].values() if m}), online=online.view(info))
        if not info["sandbox"]:
            value["problem"] = "NOCA has no sandbox yet. Follow NVIDIA's quickstart to create one."
        elif len(info["models"]) < 2:
            value["problem"] = "NOCA needs a model for both noca/planning and noca/general."
    except AppError as error:
        value["problem"] = str(error)
    value["router"] = port_open("127.0.0.1", ROUTER_PORT)
    value["offline"] = offline.view()
    value["key"] = {"saved": key_store.saved, "encrypted": key_store.encrypted, "held": bool(key_store.current)}
    value["starting"] = start_lock.locked()
    value["ready"] = all(value[k] for k in ("gateway", "sandbox", "desktop", "router")) and \
        (not offline.on or value["offline"]["running"])
    return value


# ------------------------------------------------------------- Starting it up

start_lock = threading.Lock()
wake_failed = threading.Event()  # Start could not wake the desktop, so the connection to it may be broken


def check_key(provider, key):
    """Ask Anthropic for its model list. This costs nothing and proves the key works."""
    if provider.get("type") != "anthropic" or provider.get("endpoint") != "https://api.anthropic.com":
        return
    request = urllib.request.Request("https://api.anthropic.com/v1/models?limit=1",
                                     headers={"x-api-key": key, "anthropic-version": "2023-06-01"})
    try:
        with urllib.request.urlopen(request, timeout=20):
            return
    except urllib.error.HTTPError as error:
        if error.code in (401, 403):
            raise AppError("Anthropic did not accept that API key. Check it and paste it again.") from None
        raise AppError(f"Anthropic answered with error {error.code}. Try again in a moment.") from None
    except OSError:
        raise AppError("Could not reach Anthropic. Check your internet connection.") from None


def wake_desktop(info):
    wake_failed.clear()
    name = CONFIG.get("multipass_vm")
    program = next((p for p in map(shutil.which, MULTIPASS) if p), None)
    if name and program:
        progress.say("Checking its virtual machine")
        try:
            subprocess.run([program, "start", name], capture_output=True, timeout=150, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired):
            pass
    if info["vm"]:
        progress.say("Starting its screen, browser and terminal")
        try:
            noca("vm", "services", "start", info["vm"], timeout=120)
        except AppError:
            pass  # the wait below decides whether the desktop is there
    if not (name and program or info["vm"]):
        return
    for _ in range(20):
        up = [label for label, port in zip(("screen", "browser", "terminal"), VM_PORTS) if service_open(info["host"], port)]
        if len(up) == len(VM_PORTS):
            return
        progress.say("Answering so far: " + (", ".join(up) or "nothing yet"))
        time.sleep(2)
    wake_failed.set()


class Progress:
    """What starting up is doing, step by step, for the page to show."""

    def __init__(self):
        self.lock, self.steps, self.began, self.ended = threading.Lock(), [], 0.0, 0.0

    def begin(self, names):
        with self.lock:
            self.began, self.ended = time.monotonic(), 0.0
            self.steps = [{"text": n, "state": "waiting", "note": "", "from": 0.0, "to": 0.0} for n in names]

    def next(self, note=""):
        """Finish the current step and move on to the one after it."""
        with self.lock:
            now = time.monotonic()
            for step in self.steps:
                if step["state"] == "working":
                    step.update(state="done", to=now, note=note)
                elif step["state"] == "waiting":
                    step.update({"state": "working", "from": now})
                    return

    def say(self, note):
        with self.lock:
            for step in self.steps:
                if step["state"] == "working":
                    step["note"] = note

    def end(self, error=""):
        with self.lock:
            self.ended = time.monotonic()
            for step in self.steps:
                if step["state"] == "working":
                    step.update(state="failed" if error else "done", to=self.ended, note=error)

    def view(self):
        with self.lock:
            now = self.ended or time.monotonic()
            return {"running": start_lock.locked() and bool(self.steps), "seconds": round(now - self.began) if self.steps else 0,
                    "steps": [{"text": s["text"], "state": s["state"], "note": s["note"],
                               "seconds": round((s["to"] or now) - s["from"]) if s["from"] else None} for s in self.steps]}


progress = Progress()


def start_all(keys, save=False):
    if not start_lock.acquire(blocking=False):
        raise AppError("NOCA is already starting.")
    try:
        progress.begin([])
        running = port_open("127.0.0.1", ROUTER_PORT)
        info = setup.get(fresh=True)
        if len(info["models"]) < len(ALIASES):
            online.fill_in()
            info = setup.get(fresh=True)
        needed = info["keys"]
        keys = {label: keys[label] for label in needed if keys.get(label)}
        stored = bool(needed) and key_store.saved and len(keys) < len(needed) and (bool(keys) or not running)
        if (keys or not running) and len(keys) < len(needed) and not stored:
            missing = ", ".join(sorted(set(needed) - set(keys)))
            raise AppError(f"Paste your API key first ({missing}).")
        connect = bool(keys) or not running
        progress.begin([*(["Opening your saved key"] if stored else []), *(["Checking your key"] if needed and connect else []),
                        *(["Finding your model on this computer"] if offline.on else []), "Starting the gateway",
                        "Waking NOCA's desktop", "Connecting the model", "Testing the connection"])
        progress.next()
        if stored:
            keys = {**{k: v for k, v in key_store.load().items() if k in needed}, **keys}
            if len(keys) < len(needed):
                raise AppError("Your saved key is not for this model. Paste your API key.")
            progress.next()
        for label, key in keys.items():
            if not re.fullmatch(r"[\x21-\x7e]{8,400}", key):
                raise AppError("That does not look like an API key.")
            check_key(needed[label], key)
        if keys:
            key_store.current = keys
            if save:
                progress.say("Saving your key")
                key_store.save(keys)
        if needed and connect:
            progress.next()
        if offline.on:
            with offline.lock:
                offline.connect()
            progress.next()
        if not gateway.get(fresh=True):
            noca("gateway", "start", timeout=150)
            progress.next()
        else:
            progress.next("Already on")
        if not desktop_open(info):
            wake_desktop(info)
            progress.next("It did not answer" if wake_failed.is_set() else "")
        else:
            progress.next("Already on")
        if connect:
            if running:
                noca("router", "stop")
            unused = offline.missing_keys() if offline.on else {}
            noca("router", "start", env={**os.environ, **unused, **keys})
            if offline.on:
                offline.save(keyless=bool(unused))
        for _ in range(20):
            if port_open("127.0.0.1", ROUTER_PORT):
                break
            time.sleep(0.5)
        progress.next("" if connect else "Already on")
        state = health(fresh=True)
        if state["sandbox"] and state["router"]:
            noca("router", "probe", sandbox())
            set_reply_limit()
        if state["ready"]:
            fill_desktop()
        progress.end("" if state["ready"] else "NOCA is not ready yet. Check what is off under Settings.")
        return state
    except (AppError, local_models.LocalError, KeyStoreError) as error:
        progress.end(str(error))
        raise
    except Exception:
        progress.end("Something went wrong.")
        raise
    finally:
        start_lock.release()


def container():
    try:
        done = subprocess.run(["docker", "ps", "--filter", f"name=--{sandbox()}-", "--format", "{{.Names}}"],
                              capture_output=True, text=True, timeout=15, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return None
    names = [n for n in done.stdout.split() if not n.endswith("-supervisor")]
    return names[0] if len(names) == 1 else None


def in_container(*args, stdin=None, root=False):
    name = container()
    if not name:
        raise AppError("The NOCA sandbox is not running. Check that Docker is open.")
    try:
        return subprocess.run(["docker", "exec", *(["-i"] if stdin else []), *(["-u", "0"] if root else []), name, *args],
                              capture_output=True, timeout=25, input=stdin or b"")
    except (OSError, subprocess.TimeoutExpired):
        raise AppError("The NOCA sandbox did not answer. Try again in a moment.") from None


def set_reply_limit():
    """Claude needs a reply limit that NOCA 0.0.2 leaves out; see reply_limit.py."""
    if not any(p.get("type") == "anthropic" for p in setup.get()["keys"].values()):
        return
    done = in_container("python3", "-", str(REPLY_LIMIT), stdin=(HERE / "reply_limit.py").read_bytes())
    if done.returncode:
        raise AppError("Could not prepare NOCA's settings for Claude.")


def quick_approve(task_id, on):
    """Let auto-approved clicks run at once. Returns False when only the slower way works; see quick_approve.py."""
    try:
        done = in_container("python3", "-", "on" if on else "off", task_id, root=True,
                            stdin=(HERE / "quick_approve.py").read_bytes())
    except AppError:
        return False
    return done.returncode == 0 and done.stdout.strip() == (b"on" if on else b"off")


# --------------------------------------------------------------- Offline mode

ALIASES = ("noca/planning", "noca/general")
LOCAL_PROVIDER = "panel-local"


class Offline:
    """Points NOCA at a model on this computer, and back at the model it used before."""

    def __init__(self, path=OFFLINE_FILE):
        self.path, self.lock = path, threading.RLock()
        self.bridge, self.ollama = local_models.Bridge(LOCAL_PORT), local_models.Ollama()
        try:
            self.saved = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.saved = {}

    def save(self, **change):
        self.saved.update(change)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.saved), encoding="utf-8")

    @property
    def on(self):
        return self.saved.get("on") is True

    def view(self):
        model = self.saved.get("model") or {}
        return {"on": self.on, "model": model.get("id"), "sees": model.get("vision"),
                "address": self.saved.get("address", ""), "running": self.bridge.server is not None}

    def find(self, address=None):
        if address is not None:
            self.save(address=local_models.clean_address(address) if address.strip() else "")
        found = local_models.find(self.saved.get("address", ""))
        if not any(m["from"] == "Ollama" for m in found) and local_models.ollama_program():
            self.ollama.start()
            for _ in range(10):
                time.sleep(1)
                more = [m for m in local_models.find() if m["from"] == "Ollama"]
                if more:
                    return found + more
        return found

    def connect(self):
        """Make the saved model answer. Used when switching and again each time the app opens."""
        model = self.saved["model"]
        if not any(m["id"] == model["id"] and m["address"] == model["address"] for m in self.find()):
            raise AppError(f"{model['id']} was not found. Open the program that runs it, then press Start.")
        name = local_models.prepare(model)
        self.bridge.start(model["address"], name, model["vision"] is not False)
        return name

    def tune(self, mode):
        code = (HERE / "reply_limit.py").read_text(encoding="utf-8").split("\nif __name__")[0]
        code += "\n" + (HERE / "local_settings.py").read_text(encoding="utf-8")
        done = in_container("python3", "-", mode, str(local_models.WINDOW), "2000", stdin=code.encode())
        if done.returncode:
            raise AppError("Could not change NOCA's model settings.")

    def switch_on(self, model_id, address):
        with self.lock:
            model = next((m for m in self.find() if m["id"] == model_id and m["address"] == address), None)
            if not model:
                raise AppError("That model is no longer available. Press Find my models again.")
            if model["tools"] is False:
                raise AppError("That model can't use tools, so NOCA can't work with it.")
            routes = {r["alias"]: r for r in noca_json("router", "route", "list").get("routes") or []}
            before = {a: {"provider": routes[a]["provider"], "model": routes[a]["model"]}
                      for a in ALIASES if a in routes and routes[a]["provider"] != LOCAL_PROVIDER}
            self.save(model=model, **({"before": before} if before else {}))
            name = self.connect()
            known = {p.get("name") for p in noca_json("router", "provider", "list").get("providers") or []}
            if LOCAL_PROVIDER not in known:
                noca("router", "provider", "create", "--name", LOCAL_PROVIDER, "--type", "local",
                     "--base-url", f"http://127.0.0.1:{LOCAL_PORT}")
            for alias in ALIASES:
                if alias in routes:
                    noca("router", "route", "update", alias, "--provider", LOCAL_PROVIDER, "--model", name,
                         "--timeout", "600")
                else:
                    noca("router", "route", "add", "--alias", alias, "--provider", LOCAL_PROVIDER, "--model", name,
                         "--timeout", "600")
            self.save(on=True)
            self.tune("local")

    def switch_off(self):
        with self.lock:
            before = self.saved.get("before") or {}
            if len(before) < len(ALIASES):
                raise AppError("NOCA had no online model before. Set one up with NOCA's router commands first.")
            for alias, old in before.items():
                noca("router", "route", "update", alias, "--provider", old["provider"], "--model", old["model"])
            self.tune("cloud")
            self.save(on=False)
            self.stop()
            if self.saved.get("keyless"):  # the router was started without the online key
                if port_open("127.0.0.1", ROUTER_PORT):
                    noca("router", "stop")
                self.save(keyless=False)

    def stop(self):
        if self.bridge.target and self.saved.get("model"):
            local_models.unload(self.bridge.target[0], self.bridge.target[1])
        self.bridge.stop()
        self.ollama.stop()

    def missing_keys(self):
        """The router wants every provider's key to be set, even one that offline mode never uses."""
        names = [p.get("key_label") for p in noca_json("router", "provider", "list").get("providers") or []]
        return {name: "not-used-offline" for name in names if name and not os.environ.get(name)}


offline = Offline()


class Online:
    """Which model NOCA uses online. If nobody chose one, that is DEFAULT_MODEL."""

    @staticmethod
    def is_anthropic(provider):
        return (provider or {}).get("type") == "anthropic"

    def routes(self):
        """The online routes, also while offline mode is standing in for them."""
        listed = noca_json("router", "route", "list").get("routes") or []
        now = {r["alias"]: {"provider": r.get("provider"), "model": r.get("model")} for r in listed
               if r.get("alias") in ALIASES and r.get("provider") != LOCAL_PROVIDER}
        return {**(offline.saved.get("before") or {}), **now} if offline.on else now

    def providers(self):
        return {p.get("name"): p for p in noca_json("router", "provider", "list").get("providers") or []}

    def fill_in(self):
        """Give NOCA the default model where it has none, if Anthropic is set up."""
        if offline.on:
            return
        routes = self.routes()
        missing = [a for a in ALIASES if a not in routes]
        name = next((n for n, p in self.providers().items() if self.is_anthropic(p)), None) if missing else None
        for alias in missing if name else []:
            noca("router", "route", "add", "--alias", alias, "--provider", name, "--model", DEFAULT_MODEL, "--timeout", "600")

    def choose(self, model):
        with offline.lock:
            self.fill_in()
            routes, providers = self.routes(), self.providers()
            if len(routes) < len(ALIASES):
                raise AppError("NOCA has no online model set up yet. Follow NVIDIA's quickstart first.")
            used = {r["provider"] for r in routes.values()}
            claude = all(self.is_anthropic(providers.get(n)) for n in used)
            if not model:
                if not claude:
                    raise AppError("Type the name of a model from your provider.")
                model = DEFAULT_MODEL
            if not re.fullmatch(r"[A-Za-z0-9][\w./:@-]{0,119}", model):
                raise AppError("That does not look like a model name.")
            if claude:
                self.check(providers[next(iter(used))], model)
            new = {alias: {"provider": r["provider"], "model": model} for alias, r in routes.items()}
            if offline.on:
                offline.save(before=new)
                return
            try:
                for alias in ALIASES:
                    noca("router", "route", "update", alias, "--provider", new[alias]["provider"], "--model", model)
            except AppError:
                for alias in ALIASES:  # never leave the two halves on different models
                    quiet(noca, "router", "route", "update", alias, "--provider", routes[alias]["provider"],
                          "--model", routes[alias]["model"])
                raise

    @staticmethod
    def check(provider, model):
        """Ask Anthropic whether this key can use the model. It is free, and skipped when no key is held."""
        key = key_store.current.get(provider.get("key_label"))
        if not key or provider.get("endpoint") != "https://api.anthropic.com":
            return
        request = urllib.request.Request("https://api.anthropic.com/v1/models/" + urllib.parse.quote(model, safe=""),
                                         headers={"x-api-key": key, "anthropic-version": "2023-06-01"})
        try:
            with urllib.request.urlopen(request, timeout=20):
                return
        except urllib.error.HTTPError as error:
            if error.code == 404:
                raise AppError(f"Your key can't use {model}, or that name is wrong.") from None
        except OSError:
            pass  # not being able to ask is no reason to refuse

    def view(self, info):
        if offline.on:
            before = offline.saved.get("before") or {}
            models, claude = [r["model"] for r in before.values()], any("claude" in r["model"] for r in before.values())
        else:
            models = [m for m in info["models"].values() if m]
            claude = not info["keys"] or all(self.is_anthropic(p) for p in info["keys"].values())
        return {"model": models[0] if len(set(models)) == 1 else None, "default": DEFAULT_MODEL if claude else None,
                "choices": [{"id": i, "name": n, "in": PRICES[i][0], "out": PRICES[i][1], "tested": i == DEFAULT_MODEL}
                            for i, n in CHOICES] if claude else []}


online = Online()


def reconnect():
    """After the app is reopened, make the chosen model on this computer answer again."""
    try:
        with offline.lock:
            offline.connect()
    except (AppError, local_models.LocalError) as error:
        print(f"Offline mode: {error}", flush=True)


def post_models(body):
    address = body.get("address")
    if address is not None and (not isinstance(address, str) or len(address) > 200):
        raise AppError("That address is not valid.")
    return {"models": offline.find(address)}


def post_offline(body):
    if busy_job():
        raise AppError("Stop or finish the current job before you change models.")
    if body.get("on") is True:
        last = offline.saved.get("model") or {}
        model, address = body.get("model", last.get("id")), body.get("address", last.get("address"))
        if not isinstance(model, str) or not isinstance(address, str):
            raise AppError("Choose a model first.")
        offline.switch_on(model, address)
        if not port_open("127.0.0.1", ROUTER_PORT):
            return start_all({})
        noca("router", "probe", sandbox())
    else:
        offline.switch_off()
        if port_open("127.0.0.1", ROUTER_PORT):
            noca("router", "probe", sandbox())
            setup.get(fresh=True)
            set_reply_limit()
        elif key_store.saved:
            return start_all({})
    return health(fresh=True)


def post_model(body):
    if busy_job():
        raise AppError("Stop or finish the current job before you change models.")
    model = body.get("model", "")
    if not isinstance(model, str):
        raise AppError("Choose a model first.")
    if not start_lock.acquire(blocking=False):
        raise AppError("Wait until NOCA has started, then change the model.")
    try:
        online.choose(model.strip())
    finally:
        start_lock.release()
    return health(fresh=True)


# ----------------------------------------------------------- The live desktop

class Hands:
    """Keeps one helper running in the sandbox that shows the desktop and passes on clicks; see hands.py."""

    IDLE = 90

    def __init__(self):
        self.lock, self.process, self.lines, self.timer = threading.RLock(), None, None, None

    def command(self):
        gate = noca_json("gateway", "status")
        name, server = gate.get("gateway"), gate.get("server")
        found = sorted((Path.home() / ".noca" / "openshell").glob(f"v{gate.get('version')}/*/openshell"))
        if not (name and server and found):
            raise AppError("The live screen needs NOCA's gateway. Press Start under Settings.")
        code = base64.b64encode((HERE / "hands.py").read_bytes()).decode()
        return [str(found[0]), "--gateway", name, "--gateway-endpoint", server, "--workspace", "default",
                "sandbox", "exec", "-n", sandbox(), "--no-tty", "--", "python3", "-c",
                f"import base64;exec(base64.b64decode('{code}').decode())"]

    def start(self):
        lines = queues.Queue()
        try:
            process = subprocess.Popen(self.command(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                       stderr=subprocess.DEVNULL, text=True)
        except OSError:
            raise AppError("The live screen could not start.") from None

        def read():
            for line in process.stdout:
                lines.put(line)
            lines.put(None)
        threading.Thread(target=read, daemon=True).start()
        self.process, self.lines = process, lines
        if self.read(40).get("ready") is not True:
            self.close()
            raise AppError("The live screen could not start.")

    def read(self, timeout):
        try:
            line = self.lines.get(timeout=timeout)
            return json.loads(line) if line else {}
        except (queues.Empty, ValueError):
            return {}

    def ask(self, request):
        with self.lock:
            if self.process is None or self.process.poll() is not None:
                self.start()
            try:
                self.process.stdin.write(json.dumps(request) + "\n")
                self.process.stdin.flush()
            except OSError:
                self.close()
                raise AppError("The live screen was interrupted. Try again.") from None
            reply = self.read(40)
            if not reply:  # never pair a late answer with the next question
                self.close()
                raise AppError("NOCA's desktop did not answer. Try again.")
            if self.timer:
                self.timer.cancel()
            self.timer = threading.Timer(self.IDLE, self.close)
            self.timer.daemon = True
            self.timer.start()
        if "error" in reply:
            raise AppError(str(reply["error"])[:300])
        return reply

    def close(self):
        with self.lock:
            process, self.process = self.process, None
            if process:
                try:
                    process.stdin.close()
                    process.wait(3)
                except (OSError, subprocess.TimeoutExpired):
                    process.kill()


hands = Hands()


def fill_desktop():
    """Make NOCA's browser fill its desktop, in the background, because nothing has to wait for it."""
    def work():
        try:
            hands.ask({"do": "fill"})
        except AppError:
            pass  # only the window's size; the job works either way
    threading.Thread(target=work, daemon=True).start()


# ----------------------------------------------------------------------- Jobs

REASONS = {
    "model_http_401": "The model provider did not accept the API key. Enter it again under Settings.",
    "model_http_403": "The model provider refused the request for this API key.",
    "model_http_400": "The model provider refused the request (error 400). Check that your API credit has not "
                      "run out, then try again.",
    "model_http_429": "The provider's rate limit was reached. Wait a minute and try again.",
    "model_timeout": "The model took too long to answer. Try again.",
    "model_request_budget_exhausted": "The job used up its allowed number of model requests.",
}
PROFILES = {"computer_use": "Desktop", "browser_use": "Browser", "terminal_use": "Terminal"}


def readable(reason):
    return REASONS.get(reason, reason)


def blank_view(job):
    watched = watch.get(job["id"])
    return {"id": job["id"], "query": job["query"], "state": job["state"], "calls": 0, "steps": [],
            "questions": [], "answer": job.get("error", ""), "checks": [], "limit": watched["limit"],
            "note": watched["note"], "auto": "all" if job["unattended"] else "some" if watched["auto"] else "off", "reset": False}


class Watch:
    """Approves browser and desktop actions when asked to, and pauses jobs that reach a cost limit."""

    def __init__(self):
        self.lock, self.wake, self.jobs = threading.RLock(), threading.Event(), {}
        self.moving = threading.RLock()  # one answer or message at a time, so a job is never started twice

    def get(self, task_id):
        with self.lock:
            return dict(self.jobs.get(task_id) or {"auto": False, "limit": None, "note": "", "asks": False, "say": [], "quick": 0})

    def set(self, task_id, **changes):
        with self.lock:
            self.jobs[task_id] = {**self.get(task_id), **changes}
        self.wake.set()

    def set_asks(self, task_id, asks):
        """Remember whether the job has a question only the person can answer."""
        with self.lock:
            if task_id in self.jobs:
                self.jobs[task_id]["asks"] = asks

    def shown_state(self, task_id, state):
        """A job that is only waiting for auto-approve is still working, as far as the person is concerned."""
        job = self.get(task_id)
        return "running" if state == "awaiting_feedback" and job["auto"] and not job["asks"] else state

    def step(self):
        """Look after each watched job once. Returns False when there is nothing to watch."""
        with self.lock:
            watched = [i for i, j in self.jobs.items() if j["auto"] or j["limit"] or j["say"]]
        if not watched:
            return False
        waiting = {j["id"] for j in queue.all() if j["state"] not in FINISHED}  # read before NOCA's own list
        states = {t.get("task_id"): t.get("state") for t in raw_tasks()}
        for task_id in watched:
            if task_id in waiting:
                continue
            if states.get(task_id) in (None, *FINISHED):
                with self.lock:
                    if self.jobs.pop(task_id, {}).get("say"):
                        self.set(task_id, note="The job ended before NOCA could read your last message.")
                continue
            if self.get(task_id)["say"]:
                try:
                    self.deliver(task_id)
                except AppError as error:
                    self.set(task_id, say=[], note=f"Your message was not sent: {error}")
                continue
            try:
                self.look_after(task_id, states[task_id])
            except AppError as error:
                self.set(task_id, auto=False, note=f"Auto-approve was turned off: {error}")
        return True

    def deliver(self, task_id):
        """Pass on the person's messages. They stay here while NOCA is planning, when it takes none."""
        with self.moving:
            say, now = self.get(task_id)["say"], task_view(task_id)
            if not say or now["state"] == "starting" or any(q["recovery"] for q in now["questions"]):
                return
            try:
                noca("task", "inject", sandbox(), f"--task-id={task_id}", "--message=" + "\n\n".join(say))
            except AppError as error:
                if any(code in str(error) for code in ("invalid_control_state", "control_pending")):
                    return
                raise
            with self.lock:
                self.set(task_id, say=self.get(task_id)["say"][len(say):], asks=False)
            if now["questions"]:  # the message replaces the open question, so NOCA can go on
                noca("task", "start", sandbox(), f"--task-id={task_id}", timeout=120)

    def quicken(self, task_id):
        """Turn instant approval on, off, or renew it before it lapses."""
        job, now = self.get(task_id), time.monotonic()
        if job["auto"] and (not job["quick"] or now - job["quick"] > 60):
            quick_approve(task_id, True)
            self.set(task_id, quick=now)
        elif not job["auto"] and job["quick"]:
            quick_approve(task_id, False)
            self.set(task_id, quick=0)

    def look_after(self, task_id, state):
        job = self.get(task_id)
        if job["limit"] and state in ("running", "awaiting_feedback"):
            if (activity.get(task_id)["cost"] or 0) >= job["limit"]:
                self.set(task_id, auto=False, limit=None, note=f"This job reached your ${job['limit']:.2f} limit.")
                self.quicken(task_id)
                if state == "running":
                    noca("task", "pause", sandbox(), f"--task-id={task_id}", timeout=120)
                return
        now = task_view(task_id) if state == "awaiting_feedback" and job["auto"] else None
        if now and now["reset"]:
            self.set(task_id, auto=False)
        self.quicken(task_id)
        if state != "awaiting_feedback":
            self.set_asks(task_id, False)
        elif now and not now["reset"]:
            questions = now["questions"]
            self.set_asks(task_id, any(not q["auto"] for q in questions))
            for question in questions:
                if question["auto"] and self.get(task_id)["auto"]:
                    post_answer({"id": task_id, "request": question["id"], "decision": "approve"})

    def run(self):
        while True:
            try:
                active = self.step()
            except Exception as error:  # keep watching; the next pass tries again
                print("watch:", type(error).__name__, flush=True)
                active = True
            self.wake.wait(2 if active else 60)
            self.wake.clear()


watch = Watch()


class Queue:
    """Runs jobs one after another, because they all share one desktop."""

    def __init__(self):
        self.lock, self.wake, self.jobs = threading.RLock(), threading.Event(), []

    def add(self, query, unattended):
        job = {"id": time.strftime("job-%Y%m%d-%H%M%S-") + secrets.token_hex(2), "query": query,
               "unattended": unattended, "state": "queued"}
        with self.lock:
            if sum(j["state"] == "queued" for j in self.jobs) >= 50:
                raise AppError("There are already 50 jobs waiting.")
            self.jobs.append(job)
        self.wake.set()
        return job["id"]

    def extend(self, task_id, text):
        """Add to a job that has not started yet."""
        with self.lock:
            job = next((j for j in self.jobs if j["id"] == task_id and j["state"] == "queued"), None)
            if job:
                if len(job["query"]) + len(text) > 20000:
                    raise AppError("That would make the request too long.")
                job["query"] += "\n\n" + text
            return bool(job)

    def find(self, task_id):
        with self.lock:
            return next((dict(j) for j in self.jobs if j["id"] == task_id), None)

    def all(self):
        with self.lock:
            return [dict(j) for j in self.jobs]

    def cancel(self, task_id):
        with self.lock:
            for job in self.jobs:
                if job["id"] == task_id and job["state"] == "queued":
                    job.update(state="stopped", error="Removed from the queue before it started.")
                    return True
        return False

    def drop(self):
        for job in self.all():
            self.cancel(job["id"])

    def forget(self, ids):
        with self.lock:
            before = len(self.jobs)
            self.jobs = [j for j in self.jobs if j["id"] not in ids or j["state"] not in FINISHED]
            return before - len(self.jobs)

    def step(self):
        """Start the next job if the desktop is free. Returns False when nothing is waiting."""
        if not any(j["state"] == "queued" for j in self.all()):
            return False
        if not session.clean:
            return True
        if busy_job():
            return True
        with self.lock:
            job = next((j for j in self.jobs if j["state"] == "queued"), None)
            if not job:
                return False
            job["state"] = "starting"
        try:
            set_reply_limit()
            watch.quicken(job["id"])
            fill_desktop()
            args = ["task", "start", sandbox(), f"--task-id={job['id']}", f"--query={job['query']}"]
            if job["unattended"]:
                args.append("--approve-tools")
            noca(*args, timeout=120)
        except AppError as error:
            with self.lock:
                job.update(state="failed", error=str(error))
        else:
            with self.lock:
                self.jobs.remove(job)
        return True

    def run(self):
        while True:
            try:
                waiting = self.step()
            except Exception as error:  # keep the queue alive; the next pass tries again
                print("queue:", type(error).__name__, flush=True)
                waiting = True
            self.wake.wait(3 if waiting else 60)
            self.wake.clear()


queue = Queue()


def raw_tasks():
    return noca_json("task", "list", sandbox()).get("tasks") or []


def busy_job(ignore=None):
    return next((t.get("task_id") for t in raw_tasks() if t.get("task_id") != ignore
                 and t.get("state") in ("starting", "running", "awaiting_feedback")), None)


class Deleted:
    """Remembers which jobs were deleted, because NOCA 0.0.2 cannot delete its own record of a job."""

    def __init__(self, path=DELETED_FILE):
        self.path, self.lock = path, threading.Lock()

    def ids(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return set()
        return {i for i in data if isinstance(i, str)} if isinstance(data, list) else set()

    def add(self, ids):
        with self.lock:
            everything = sorted(self.ids() | set(ids))
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                temporary = self.path.with_suffix(".tmp")
                temporary.write_text(json.dumps(everything), encoding="utf-8")
                temporary.replace(self.path)
            except OSError:
                raise AppError("Could not save the change to your job list.") from None


deleted = Deleted()


def delete_jobs(ids):
    """Delete finished jobs' screenshots for good and drop the jobs from the list."""
    past = {t.get("task_id") for t in raw_tasks() if t.get("state") in FINISHED} & set(ids)
    if past:
        done = in_container("sh", "-c", 'for id; do rm -f -- "/app/.noca_runs/workspace/$id/artifacts/"*.png '
                            '|| exit 1; done', "sh", *sorted(past))
        if done.returncode:
            raise AppError("Could not delete the screenshots, so nothing was removed from the list.")
        deleted.add(past)
    return len(past) + queue.forget(ids)


def task_list():
    gone = deleted.ids()
    known = [{"id": t.get("task_id"), "state": watch.shown_state(t.get("task_id"), t.get("state")), "query": t.get("original_query") or ""}
             for t in (raw_tasks() if session.clean else []) if t.get("task_id") not in gone or t.get("state") not in FINISHED]
    ids = {t["id"] for t in known}
    return known + [{"id": j["id"], "state": j["state"], "query": j["query"]}
                    for j in queue.all() if j["id"] not in ids]


def task_view(task_id):
    local = queue.find(task_id)
    if local and local["state"] in ("queued", "stopped"):
        return blank_view(local)
    try:
        raw = noca_json("task", "status", sandbox(), "--task-id", task_id)
    except AppError:
        if local:
            return blank_view(local)
        raise
    return shape_task(task_id, raw)


def shape_task(task_id, raw):
    final = raw.get("final") or {}
    results = {}
    for item in raw.get("steps") or []:
        output = item.get("output") or {}
        results[item.get("step_id")] = {"status": item.get("status"),
                                        "note": output.get("conclusion") or item.get("error") or ""}
    plan = raw.get("plan") or []
    if isinstance(plan, dict):
        plan = plan.get("steps") or []
    definitions = (raw.get("checkpoint") or {}).get("step_definitions") or {}
    steps = []
    for item in plan:
        known, done = definitions.get(item.get("id")) or {}, results.get(item.get("id"), {})
        steps.append({
            "text": item.get("description") or known.get("description") or item.get("id"),
            "where": PROFILES.get(item.get("profile") or known.get("profile"), ""),
            "status": done.get("status") or "waiting", "note": done.get("note", ""),
        })
    questions, watched = [], watch.get(task_id)
    everything = (raw.get("checkpoint") or {}).get("approve_tools") is True
    # NOCA could not tell what an action did, so it cancelled every approval given in advance for this job.
    reset = (raw.get("checkpoint") or {}).get("require_reapproval") is True
    auto = watched["auto"] and not reset
    for item in raw.get("requests") or []:
        if item.get("kind") != "input" or item.get("status") != "pending":
            continue
        payload = item.get("payload") or {}
        approvals = payload.get("approvals") or []
        questions.append({
            "id": item.get("id"), "question": payload.get("question") or "NOCA needs your input.",
            "recovery": str(item.get("id")).startswith("recovery-"),
            "auto": auto and bool(approvals) and all(can_auto_approve(a) for a in approvals),
            "approvals": [{"tool": a.get("tool"), "where": PROFILES.get(a.get("profile"), ""),
                           "args": a.get("args"), "plain": plain_action(a)} for a in approvals],
        })
    return {
        "id": task_id, "query": raw.get("original_query") or "", "state": raw.get("state"),
        "calls": raw.get("used_requests") or 0, "steps": steps, "questions": questions,
        "auto": "all" if everything else "some" if auto else "off", "reset": reset,
        "limit": watched["limit"], "note": watched["note"], "unsent": len(watched["say"]),
        "answer": readable(final.get("conclusion") or ""),
        "checks": [{"text": r.get("requirement"), "status": r.get("status"),
                    "reason": readable(r.get("reason") or "")} for r in final.get("requirements") or []],
    }


# Every browser and desktop tool NOCA has. File transfers and the terminal are left out on purpose.
AUTO_TOOLS = {("browser", "browser_use"), ("computer", "computer_use"), ("computer_action", "computer_use"),
              ("accessibility", "computer_use")}


def can_auto_approve(approval):
    """Only the browser and desktop. Terminal commands and any other tool still need a person."""
    return (approval.get("tool"), approval.get("profile")) in AUTO_TOOLS


PLAIN = {
    "init": "Open the browser", "state": "Look at the page that is open", "content": "Read the text on this page",
    "screenshot": "Take a screenshot", "scroll": "Scroll the page", "click": "Click something on the page",
    "back": "Go back one page", "type": "Type text", "input": "Type text into a box", "close": "Close the browser",
}


def plain_desktop(actions):
    said = []
    for one in actions if isinstance(actions, list) else []:
        one = one if isinstance(one, dict) else {}
        what = str(one.get("action") or "act").replace("_", " ")
        said.append(f'type "{str(one["text"]).strip()}"' if one.get("text") else what)
    return ("On the desktop: " + ", then ".join(said))[:300] if said else "Use the desktop"


def plain_action(approval):
    """A short plain description. The page always shows the exact action below it."""
    args = approval.get("args") if isinstance(approval.get("args"), dict) else {}
    if approval.get("tool") == "terminal":
        return "Run a command in the terminal" if args.get("shell_command") else "Use the terminal"
    if approval.get("tool") == "computer_action":
        return plain_desktop(args.get("actions"))
    if approval.get("tool") != "browser":
        return ""
    if args.get("command") == "navigate":
        return f"Open {args.get('url')}"[:300]
    return PLAIN.get(args.get("command"), "") if isinstance(args.get("command"), str) else ""


# ------------------------------------------------------------ Activity and cost

def describe_tool(tool, args):
    args = {k: v for k, v in (args or {}).items() if v not in (None, "", [], {})}
    name = {"computer": "Desktop", "computer_action": "Desktop", "accessibility": "Desktop", "browser": "Browser", "terminal": "Terminal"}.get(tool, tool or "Tool")
    if args.get("shell_command"):
        return f"{name}: {args['shell_command']}"[:400]
    action = args.pop("action", None) or args.pop("command", None) or ""
    if not isinstance(action, str):
        action = json.dumps(action)
    detail = ", ".join(f"{k} {v if isinstance(v, (str, int, float)) else json.dumps(v)}" for k, v in args.items())
    return (f"{name}: {action.replace('_', ' ')}" + (f" ({detail})" if detail else ""))[:400]


def describe_event(event):
    """Turn one NOCA event into a plain line, or None when it is only bookkeeping."""
    data, kind = event.get("data") or {}, event.get("kind")
    if kind == "audit":
        name = data.get("event")
        if name == "tool_started":
            return describe_tool(data.get("tool"), data.get("arguments"))
        if name == "tool_finished":
            result = data.get("result")
            problem = result.get("error") if isinstance(result, dict) else None
            return f"That did not work: {problem}"[:400] if problem else None
        if name == "model_error":
            return "The model request failed"
        if name == "model_response" and data.get("phase") == "assessment":
            return "Checked the result against your request"
        return None
    if kind == "progress" and data.get("plan"):
        count = len((data["plan"] or {}).get("steps") or [])
        return f"Made a plan with {count} step{'' if count == 1 else 's'}"
    if kind == "request_queued":
        return {"input": "Asked for approval or an answer", "pause": "Pause requested"}.get(data.get("kind"), "Received your message")
    return "Got the answer" if kind == "response_recorded" else None


def cost_of(model, tokens_in, tokens_out):
    price = PRICES.get(model)
    if not price:
        return None
    return (tokens_in * price[0] + tokens_out * price[1]) / 1_000_000


class Activity:
    """Reads only new events each time, because long jobs write a lot of them."""

    def __init__(self):
        self.lock, self.jobs = threading.Lock(), {}

    def get(self, task_id):
        with self.lock:
            job = self.jobs.setdefault(task_id, {"after": 0, "lines": [], "in": 0, "out": 0,
                                                 "cost": 0.0, "priced": True})
            if queue.find(task_id):
                return self.view(job)
            events = noca_json("task", "events", sandbox(), "--task-id", task_id,
                               "--after", str(job["after"])).get("events") or []
            for event in events:
                self.add(job, event)
            job["lines"] = job["lines"][-400:]
            return self.view(job)

    @staticmethod
    def add(job, event):
        job["after"] = max(job["after"], int(event.get("seq") or 0))
        data = event.get("data") or {}
        if event.get("kind") == "audit" and data.get("event") == "model_response":
            usage = data.get("usage") or {}
            tokens_in, tokens_out = int(usage.get("input_tokens") or 0), int(usage.get("output_tokens") or 0)
            cost = cost_of((data.get("response") or {}).get("model_name"), tokens_in, tokens_out)
            job["in"] += tokens_in
            job["out"] += tokens_out
            if cost is None:
                job["priced"] = False
            else:
                job["cost"] += cost
        line = describe_event(event)
        if line:
            job["lines"].append({"at": data.get("timestamp"), "text": line})

    @staticmethod
    def view(job):
        return {"lines": job["lines"], "tokens_in": job["in"], "tokens_out": job["out"],
                "cost": round(job["cost"], 4) if job["priced"] and job["in"] else None,
                "prices": PRICES_DATE}


activity = Activity()


def screenshots(task_id):
    done = in_container("sh", "-c", 'cd "/app/.noca_runs/workspace/$1/artifacts" 2>/dev/null && ls -tr -- *.png',
                        "sh", task_id)
    return [n for n in done.stdout.decode("utf-8", "replace").split("\n") if SHOT.fullmatch(n)]


def screenshot(task_id, name):
    done = in_container("cat", f"/app/.noca_runs/workspace/{task_id}/artifacts/{name}")
    return done.stdout if done.returncode == 0 and done.stdout.startswith(b"\x89PNG") else None


# ------------------------------------------------------------ Requests from the page

def need_task(body):
    task_id = body.get("id")
    if not isinstance(task_id, str) or not TASK_ID.fullmatch(task_id):
        raise AppError("That job name is not valid.")
    return task_id


def need_text(body, name, limit, what):
    text = body.get(name)
    if not isinstance(text, str) or not text.strip():
        raise AppError(f"Type {what} first.")
    if len(text) > limit:
        raise AppError(f"That is too long. Keep it under {limit:,} characters.")
    return text.strip()


def post_start(body):
    keys = body.get("keys") or {}
    if not isinstance(keys, dict) or not all(isinstance(v, str) for v in keys.values()):
        raise AppError("That does not look like an API key.")
    return start_all({k: v.strip() for k, v in keys.items()}, save=body.get("save") is True)


def post_key(body):
    """Turn saving the key on or off. Turning it off deletes the saved key at once."""
    if body.get("save") is not True:
        key_store.forget()
    elif key_store.current:
        key_store.save(key_store.current)
    else:
        raise AppError("Paste your key in the box, then press Start or Replace key. It will be saved then.")
    return health()


def post_stop_router(_body):
    key_store.current = {}
    noca("router", "stop")
    return health()


def post_run(body):
    query = need_text(body, "query", 20000, "what you want NOCA to do")
    if not health()["ready"]:
        raise AppError("NOCA is not ready yet. Press Start first.")
    auto, limit = body.get("auto", "off"), body.get("limit")
    if auto not in ("off", "some", "all"):
        raise AppError("Choose how to handle approvals.")
    if limit is not None and (type(limit) not in (int, float) or not 0.05 <= limit <= 1000):
        raise AppError("The cost limit must be between $0.05 and $1,000, or empty.")
    with watch.lock:  # the watcher must not see the job before its settings are in place
        task_id = queue.add(query, auto == "all")
        watch.set(task_id, auto=auto == "some", limit=limit)
    return {"id": task_id}


def post_answer(body):
    with watch.moving:
        return send_answer(body)


def send_answer(body):
    task_id = need_task(body)
    request_id = body.get("request")
    if not isinstance(request_id, str) or not TASK_ID.fullmatch(request_id):
        raise AppError("That request is not valid.")
    args = ["task", "respond", sandbox(), f"--task-id={task_id}", f"--request-id={request_id}"]
    if body.get("decision") in ("approve", "deny"):
        args.append(f"--decision={body['decision']}")
    else:
        args.append("--message=" + need_text(body, "message", 10000, "your answer"))
    noca(*args)
    if not task_view(task_id)["questions"]:
        noca("task", "start", sandbox(), f"--task-id={task_id}", timeout=120)
    return task_view(task_id)


def post_control(body):
    task_id = need_task(body)
    action = body.get("action")
    name = f"--task-id={task_id}"
    if action == "stop":
        if not queue.cancel(task_id):
            noca("task", "stop", sandbox(), name, timeout=120)
    elif action == "pause":
        noca("task", "pause", sandbox(), name, timeout=120)
    elif action == "resume":
        if busy_job(ignore=task_id):
            raise AppError("Another job is using the desktop. Wait for it to finish, or stop it first.")
        noca("task", "start", sandbox(), name, timeout=120)
        watch.set(task_id, note="")
    elif action == "auto":
        if body.get("on") is True and task_view(task_id)["reset"]:
            raise AppError("NOCA could not tell if an action worked, so it asks about every action for the rest of this job.")
        watch.set(task_id, auto=body.get("on") is True, note="")
        watch.quicken(task_id)
    elif action == "correct":
        text = need_text(body, "message", 10000, "what you want to tell NOCA")
        if not queue.extend(task_id, text):
            now = task_view(task_id)
            if now["state"] in FINISHED:
                raise AppError("This job has ended. Send a follow-up instead.")
            if any(q["recovery"] for q in now["questions"]):
                raise AppError("Answer the question in the orange box first.")
            with watch.lock:
                watch.set(task_id, say=watch.get(task_id)["say"] + [text])
            try:
                watch.deliver(task_id)
            except AppError:
                watch.set(task_id, say=[])
                raise
    else:
        raise AppError("Unknown action.")
    return task_view(task_id)


KEY = re.compile(r"[a-z0-9]{1,12}|[-=\[\];',./\\`]")


def post_desk(body):
    """The live screen: look at it, or use the mouse and keyboard on it."""
    kind = body.get("do")

    def number(name, low, high):
        value = body.get(name)
        if type(value) is not int or not low <= value <= high:
            raise AppError("That is not a place on the screen.")
        return value
    ask = {"do": kind}
    if kind in ("click", "scroll"):
        ask.update(x=number("x", 0, 20000), y=number("y", 0, 20000))
    if kind == "click":
        ask.update(button="right" if body.get("button") == "right" else "left", count=number("count", 1, 3))
    elif kind == "scroll":
        if body.get("direction") not in ("up", "down"):
            raise AppError("That is not a direction.")
        ask.update(direction=body["direction"], amount=number("amount", 1, 30))
    elif kind == "type":
        text = body.get("text")
        if not isinstance(text, str) or not 0 < len(text) <= 4000:
            raise AppError("Type or paste up to 4,000 characters at a time.")
        ask["text"] = text
    elif kind == "keys":
        keys = body.get("keys")
        if not isinstance(keys, list) or not 0 < len(keys) <= 4 or \
                not all(isinstance(k, str) and KEY.fullmatch(k) for k in keys):
            raise AppError("That key is not supported here.")
        ask["keys"] = keys
    elif kind != "look":
        raise AppError("Unknown action.")
    return hands.ask(ask)


def quiet(work, *args, **more):
    try:
        work(*args, **more)
        return True
    except AppError:
        return False


def shut_down():
    """Stop the job, close NOCA's browser properly and forget the key. Returns what could not be stopped."""
    left = []
    for job in queue.all():
        queue.cancel(job["id"])
    hands.close()
    try:
        info = setup.get(fresh=True)
        busy = [t["task_id"] for t in noca_json("task", "list", sandbox()).get("tasks") or []
                if t["state"] not in FINISHED]
    except AppError:
        info, busy = {"vm": None}, []
    for task_id in busy:
        watch.set(task_id, auto=False)
        if not quiet(noca, "task", "stop", sandbox(), f"--task-id={task_id}", timeout=60):
            left.append("a job")
        quick_approve(task_id, False)
    works = []

    def end(name, *args):
        if not quiet(noca, *args, timeout=100):
            left.append(name)
    if info["vm"]:  # stopping the services closes the browser, so it does not complain next time
        works.append(threading.Thread(target=end, args=("the desktop", "vm", "services", "stop", info["vm"])))
    if port_open("127.0.0.1", ROUTER_PORT):
        works.append(threading.Thread(target=end, args=("the model connection", "router", "stop")))
    for work in works:
        work.start()
    for work in works:
        work.join()
    offline.stop()
    return left


class Session:
    """One opening of the page. Jobs belong to it: when it ends they are stopped and leave the list."""

    GRACE = 30  # seconds, long enough to reload the page

    def __init__(self):
        self.lock, self.known, self.open = threading.RLock(), set(), 0
        self.clean, self.closing, self.timer = True, False, None

    def begin(self):
        """Clear what an earlier session left behind, trying again until NOCA answers."""
        self.clean = False
        queue.drop()

        def work():
            while not self.closing:
                try:
                    self.clear()
                    self.clean = True
                    queue.wake.set()
                    return
                except AppError:
                    time.sleep(5)
        threading.Thread(target=work, daemon=True).start()

    def clear(self):
        for _ in range(120):  # a job that is just being handed to NOCA can only be stopped after that
            if not any(j["state"] == "starting" for j in queue.all()):
                break
            time.sleep(0.5)
        gone = deleted.ids()
        for task in raw_tasks():  # jobs started outside this app are left running
            if task["state"] not in FINISHED and task["task_id"].startswith("job-") and task["task_id"] not in gone:
                watch.set(task["task_id"], auto=False)
                noca("task", "stop", sandbox(), f"--task-id={task['task_id']}", timeout=60)
                quick_approve(task["task_id"], False)
        old = [t["task_id"] for t in raw_tasks() if t["state"] in FINISHED and t["task_id"] not in gone]
        old += [j["id"] for j in queue.all()]
        if old:
            delete_jobs(old)

    def join(self, name):
        with self.lock:
            if self.closing:
                return False
            if self.timer:
                self.timer.cancel()
                self.timer = None
            if name not in self.known:
                if self.known and not self.open:
                    self.known.clear()
                    self.begin()
                self.known.add(name)
            self.open += 1
            return True

    def leave(self):
        with self.lock:
            self.open -= 1
            if not self.open and not self.closing:
                self.timer = threading.Timer(self.GRACE, self.end)
                self.timer.daemon = True
                self.timer.start()

    def end(self):
        with self.lock:
            if self.open or self.closing:
                return
            self.closing = True
        queue.drop()
        try:
            self.clear()
        except AppError:
            pass  # the next start clears again
        quit_app()


session = Session()


def quit_app(wait=0.0):
    threading.Timer(wait, lambda: os.kill(os.getpid(), signal.SIGINT)).start()


def post_leave(_body):
    """A second start of the app asks this one to make room, unless a page is open."""
    with session.lock:
        if session.open:
            return {"open": True}
        already, session.closing = session.closing, True
    if not already:  # otherwise it is stopping jobs and quits when that is done
        quit_app(0.5)
    return {"open": False}


def post_shutdown(_body):
    session.closing = True
    left = shut_down()
    quit_app(1.0)
    return {"left": left}


def post_delete(body):
    ids = body.get("ids")
    if not isinstance(ids, list) or not 0 < len(ids) <= 500:
        raise AppError("Choose a job to delete first.")
    count = delete_jobs([need_task({"id": i}) for i in ids])
    if not count:
        raise AppError("Only finished, failed or stopped jobs can be deleted.")
    return {"deleted": count}


POSTS = {"/api/model": post_model, "/api/key": post_key, "/api/leave": post_leave, "/api/delete": post_delete, "/api/start": post_start, "/api/stop-router": post_stop_router, "/api/run": post_run,
         "/api/answer": post_answer, "/api/control": post_control,
         "/api/desk": post_desk, "/api/models": post_models, "/api/offline": post_offline, "/api/shutdown": post_shutdown}
GETS = {"/api/health": health, "/api/progress": progress.view, "/api/tasks": task_list}
JOB_GETS = {"task": task_view, "activity": activity.get, "shots": screenshots}


class Handler(http.server.BaseHTTPRequestHandler):
    server_version = "NOCAControlPanel"
    sys_version = ""

    def log_message(self, *_args):
        pass

    def reply(self, code, data, kind="application/json", extra=None):
        if not isinstance(data, bytes):
            data = json.dumps(data).encode()
        self.send_response(code)
        for name, value in {"Content-Type": kind, "Content-Length": str(len(data)),
                            "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                            "Referrer-Policy": "no-referrer", **(extra or {})}.items():
            self.send_header(name, value)
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def allowed(self, api):
        if self.headers.get("Host") not in HOSTS:
            return False
        if not api:
            return True
        origin = self.headers.get("Origin")
        if origin is not None and origin not in ORIGINS:
            return False
        if self.command == "POST" and origin is None:
            return False
        return secrets.compare_digest(self.headers.get("X-App-Token", "").encode(), TOKEN.encode())

    def guarded(self, work):
        try:
            self.reply(200, work())
        except (AppError, local_models.LocalError, KeyStoreError) as error:
            self.reply(400, {"error": str(error)})
        except Exception as error:  # keep the page alive and avoid leaking details
            print("error:", type(error).__name__, flush=True)
            self.reply(500, {"error": "Something went wrong in the app. Try again."})

    def page(self):
        nonce = secrets.token_urlsafe(16)
        page = PAGE.replace("__TOKEN__", TOKEN).replace("__NONCE__", nonce)
        policy = (f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; "
                  "img-src 'self' blob: data:; connect-src 'self'; base-uri 'none'; form-action 'none'; "
                  "frame-ancestors 'none'")
        self.reply(200, page.encode(), "text/html; charset=utf-8", {"Content-Security-Policy": policy})

    def stay(self, name):
        """Stays connected while the page is open, so the app knows at once when it closes."""
        if not session.join(name):
            return self.reply(503, {"error": "The app is closing. Open it again in a moment."})
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            while not session.closing:
                self.wfile.write(b".")
                self.wfile.flush()
                if select.select([self.connection], [], [], 5)[0]:
                    break
        except OSError:
            pass
        finally:
            session.leave()

    def do_GET(self):
        path = self.path.partition("?")[0]
        if not self.allowed(api=path != "/"):
            return self.reply(403, {"error": "Not allowed."})
        if path == "/":
            return self.page()
        if path.startswith("/api/alive/") and TASK_ID.fullmatch(path[11:]):
            return self.stay(path[11:])
        if path in GETS:
            return self.guarded(GETS[path])
        parts = path.split("/")[2:]
        if len(parts) == 2 and parts[0] in JOB_GETS and TASK_ID.fullmatch(parts[1]):
            return self.guarded(lambda: JOB_GETS[parts[0]](parts[1]))
        if len(parts) == 3 and parts[0] == "shot" and TASK_ID.fullmatch(parts[1]) and SHOT.fullmatch(parts[2]):
            try:
                image = screenshot(parts[1], parts[2])
            except AppError:
                image = None
            return self.reply(200, image, "image/png") if image else self.reply(404, {"error": "Not found."})
        return self.reply(404, {"error": "Not found."})

    def do_POST(self):
        if not self.allowed(api=True):
            return self.reply(403, {"error": "Not allowed."})
        work = POSTS.get(self.path)
        try:
            size = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            size = -1
        if not work or not 0 <= size <= MAX_BODY:
            return self.reply(404 if not work else 413, {"error": "Not accepted."})
        try:
            body = json.loads(self.rfile.read(size) or b"{}")
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            return self.reply(400, {"error": "The page sent something unreadable."})
        return self.guarded(lambda: work(body))


def open_page():
    url = f"http://localhost:{PORT}/"
    if not wsl_host():
        if not webbrowser.open(url):
            print(f"Open {url} in your browser.", flush=True)
        return
    command = [EDGE, f"--app={url}", "--window-size=1240,940"] if os.path.exists(EDGE) \
        else ["/mnt/c/Windows/explorer.exe", url]
    try:
        subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, cwd="/mnt/c", start_new_session=True)
    except OSError:
        print(f"Open {url} in your browser.", flush=True)


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True


def make_room():
    """If the app is already running without a page, close it and take over. True when the port is free."""
    base = f"http://localhost:{PORT}"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        page = opener.open(base + "/", timeout=5).read().decode()
        token = re.search(r'name="?app-token"? content="([\w-]+)"', page)[1]
        ask = urllib.request.Request(base + "/api/leave", b"{}", {"X-App-Token": token, "Origin": base})
        if json.loads(opener.open(ask, timeout=5).read()).get("open") is not False:
            return False
    except (OSError, ValueError, TypeError):
        return False
    for _ in range(280):
        if not port_open("127.0.0.1", PORT):
            return True
        time.sleep(0.25)
    return False


def main():
    show = "--no-window" not in sys.argv
    try:
        server = Server(("127.0.0.1", PORT), Handler)
    except OSError:
        server = Server(("127.0.0.1", PORT), Handler) if make_room() else None
    if not server:
        print(f"Port {PORT} is in use, so the app is probably already open.", flush=True)
        if show:
            open_page()
        return
    session.begin()
    threading.Thread(target=queue.run, daemon=True).start()
    threading.Thread(target=watch.run, daemon=True).start()
    if offline.on:
        threading.Thread(target=reconnect, daemon=True).start()
    print(f"Space Ocean Control Panel for NOCA is running at http://localhost:{PORT}/\n"
          "This window closes by itself after you close the page. To stop NOCA as well, press Shut down on the page.", flush=True)
    if show:
        threading.Timer(0.5, open_page).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        hands.close()
        offline.stop()


if __name__ == "__main__":
    main()
