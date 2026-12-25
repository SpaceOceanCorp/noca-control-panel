"""Makes jobs much cheaper: asks Claude to remember what it has already read.

At every step NOCA sends the whole job so far again. Claude can keep that part
ready and charge about a twentieth of its price for it (prompt caching), but
only when it is asked to, and NOCA 0.0.2 never asks. While the panel is open,
NOCA's router sends its requests here. They get that one mark and go straight on
to Anthropic. Nothing else about them changes.

Requests go to api.anthropic.com and nowhere else. Your key passes through in
memory. No key, request or answer is written down, only how many tokens each
answer used.
"""
import collections
import http.client
import http.server
import json
import select
import socket
import ssl
import threading
import time

HOST = "api.anthropic.com"
PASSED_ON = ("x-api-key", "anthropic-version", "anthropic-beta")
HOLDS_A_MARK = ("text", "tool_use", "tool_result", "image", "document")
# Off, because it has not been measured yet. Two calls in one answer cost one request instead of two.
HINT = ("When you already know the next calls and none of them depends on seeing an earlier result first, make them "
        "together in one turn. For example, call the browser's navigate and then its content or state command in the "
        "same turn, instead of using a separate turn to read the page.")


class SaverError(Exception):
    pass


def blocks(content):
    return [{"type": "text", "text": content}] if isinstance(content, str) else content


def marked(parts):
    """The same parts, with the "remember up to here" mark on the last one that can hold it."""
    parts = list(parts) if isinstance(parts, list) else parts
    for at in range(len(parts) - 1, -1, -1) if isinstance(parts, list) else ():
        part = parts[at]
        if isinstance(part, dict) and part.get("type") in HOLDS_A_MARK and (part["type"] != "text" or part.get("text")):
            parts[at] = {**part, "cache_control": {"type": "ephemeral"}}
            break
    return parts


ASKED_ONCE = {"propose_plan", "assess", "clarify"}  # NOCA's planning and its final check


def goes_on(body):
    """Whether another request will build on this one. Planning and checking are asked once, so remembering
    those would only add to the price."""
    tools = {t.get("name") for t in body.get("tools") or []}
    return bool(tools - ASKED_ONCE) or len(body.get("messages") or []) > 1


def prepared(body, hint=False):
    """The same request with the marks added."""
    if not goes_on(body):
        return body
    messages = [{**m, "content": blocks(m.get("content"))} for m in body["messages"]]
    system = blocks(body.get("system") or [])
    if hint and any(t.get("name") == "browser" for t in body.get("tools") or []):
        system = [*system, {"type": "text", "text": HINT}]
    system = marked(system)
    asked = [m for m in messages if m.get("role") == "user"]
    for message in asked[-2:]:  # where the last request ended, and where this one ends
        message["content"] = marked(message["content"])
    return {**body, "messages": messages, **({"system": system} if system else {})}


def split(usage):
    """Tokens at the full price, remembered ones, newly remembered ones, and the answer's."""
    def count(name):
        value = usage.get(name)
        return value if type(value) is int and value > 0 else 0
    return {"fresh": count("input_tokens"), "read": count("cache_read_input_tokens"),
            "write": count("cache_creation_input_tokens"), "out": count("output_tokens")}


def whole(answer):
    """NOCA only looks at input_tokens, and uses it to decide when a job has become too long. Give it the full count."""
    used = split(answer["usage"])
    kept = {k: v for k, v in answer["usage"].items() if not k.startswith("cache_")}
    return {**answer, "usage": {**kept, "input_tokens": used["fresh"] + used["read"] + used["write"]}}, used


class Lines:
    """Keeps connections to Claude open between steps, so each step skips the greeting."""

    IDLE = 60

    def __init__(self, connect=None):
        self.lock, self.idle = threading.Lock(), []
        self.connect = connect or (lambda: http.client.HTTPSConnection(HOST, timeout=590, context=ssl.create_default_context()))

    def take(self, new=False):
        """An open connection, and whether it was used before."""
        while True:
            with self.lock:
                line, since = self.idle.pop() if self.idle and not new else (None, 0)
            if line is None:
                line = self.connect()
                line.connect()
                line.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                return line, False
            if time.monotonic() - since < self.IDLE and not select.select([line.sock], [], [], 0)[0]:
                return line, True
            line.close()  # too old, or the other side has hung up

    def give_back(self, line):
        with self.lock:
            self.idle.append((line, time.monotonic()))

    def warm(self):
        """Open one connection ahead of time."""
        try:
            self.give_back(self.take()[0])
        except OSError:
            pass

    def close(self):
        with self.lock:
            idle, self.idle = self.idle, []
        for line, _ in idle:
            line.close()


class Saver:
    """The address NOCA's router talks to while the panel is open."""

    KEEP = 5000  # answers to remember the token counts of

    def __init__(self, port, lines=None):
        self.port, self.server, self.hint = port, None, False
        self.lines = lines or Lines()
        self.lock, self.used = threading.Lock(), collections.OrderedDict()

    def tokens(self, message_id):
        """How the tokens of one answer were charged, or None when it did not pass through here."""
        with self.lock:
            return self.used.get(message_id)

    def note(self, message_id, used):
        with self.lock:
            self.used[message_id] = used
            while len(self.used) > self.KEEP:
                self.used.popitem(last=False)

    @staticmethod
    def send(line, data, headers):
        try:
            line.request("POST", "/v1/messages", data, headers)
            answer = line.getresponse()
            return answer, answer.read()
        except BaseException:
            line.close()
            raise

    def forward(self, body, headers):
        """Send one request on. Returns (status, kind, extra headers, bytes)."""
        data = json.dumps(body, separators=(",", ":"), ensure_ascii=False).encode()
        headers = {**headers, "Content-Type": "application/json", "Accept-Encoding": "identity"}
        line, used = self.lines.take()
        began = time.monotonic()
        try:
            answer, raw = self.send(line, data, headers)
        except (ConnectionError, http.client.RemoteDisconnected):
            # The other side hung up a waiting connection just as this request came. It was not read, so ask again.
            if not used or time.monotonic() - began > 2:
                raise
            line, _ = self.lines.take(new=True)
            answer, raw = self.send(line, data, headers)
        if answer.will_close:
            line.close()
        else:
            self.lines.give_back(line)
        extra = {n: answer.headers[n] for n in ("retry-after", "request-id") if answer.headers.get(n)}
        return answer.status, answer.headers.get("Content-Type", "application/json"), extra, raw

    def handle(self, raw, headers):
        body = json.loads(raw)
        if not isinstance(body, dict):
            raise ValueError
        # NOCA 0.0.2 never streams and never sets marks. If a newer one does, leave its requests as they are.
        plain = body.get("stream") is True or b'"cache_control"' in raw
        code, kind, extra, data = self.forward(body if plain else prepared(body, self.hint), headers)
        if code == 200 and not plain:
            answer = json.loads(data)
            if isinstance(answer.get("usage"), dict):
                answer, used = whole(answer)
                if isinstance(answer.get("id"), str):
                    self.note(answer["id"], used)
                data = json.dumps(answer).encode()
        return code, kind, extra, data

    def start(self):
        if self.server:
            return
        saver = self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            disable_nagle_algorithm = True
            timeout = 600

            def log_message(self, *_args):
                pass

            def send(self, code, data, kind="application/json", extra=None):
                self.send_response(code)
                for name, value in {"Content-Type": kind, "Content-Length": str(len(data)), **(extra or {})}.items():
                    self.send_header(name, value)
                self._headers_buffer.extend((b"\r\n", data))  # one piece, so nothing waits for the other side
                self.flush_headers()

            def trouble(self, code, text):
                self.close_connection = True
                self.send(code, json.dumps({"type": "error", "error": {"type": "api_error", "message": text}}).encode())

            def do_POST(self):
                size = self.headers.get("Content-Length", "")
                if self.path != "/v1/messages" or self.headers.get("Origin") or not size.isdigit():
                    return self.trouble(404, "not found")
                raw = self.rfile.read(int(size))
                try:
                    answer = saver.handle(raw, {n: self.headers[n] for n in PASSED_ON if self.headers.get(n)})
                except (OSError, http.client.HTTPException):
                    return self.trouble(502, "Could not reach Anthropic.")
                except (ValueError, TypeError, AttributeError, KeyError):
                    return self.trouble(400, "The request could not be read.")
                try:
                    self.send(answer[0], answer[3], answer[1], answer[2])
                except OSError:
                    self.close_connection = True

        class Server(http.server.ThreadingHTTPServer):
            daemon_threads = True
        try:
            self.server = Server(("127.0.0.1", self.port), Handler)
        except OSError:
            raise SaverError(f"Port {self.port} is in use. Set another saver_port in config.json.") from None
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self):
        server, self.server = self.server, None
        if server:
            server.shutdown()
            server.server_close()
        self.lines.close()
