"""A stand-in for Hermes's gateway, for the tests of what asks it itself (`jobos.server.gateway`).

It listens as that of Hermes Agent 1.1.2 does: at a socket in the agent's home, where it says where
it serves an agent and gives tickets, and at a WebSocket, where it makes chats and answers. What it
does with a question is said by the first word that was typed, as with the stand-in for the command
(`tests.asking_case`). It keeps the chats, and `asked` has every request in its order.

Windows has no such socket in Python. What is asked there reaches the stand-in without one
(`Gateway.control`), and the pipe has tests of its own.
"""

import base64
import contextlib
import hashlib
import json
import queue
import socket
import threading
import time
from pathlib import Path
from unittest import mock

from jobos import files
from jobos.server import gateway

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


class Gateway:
    """Runs from `start` to `end`. What a test changes here before it asks is what it is about."""

    def __init__(self, home: Path, serves=None):
        self.home = home
        self.serves = serves or [home]      # the homes of the agents that it answers for
        self.verdict, self.endpoint = {}, {}        # what it says otherwise than usual
        self.refuses = {}       # a method, and the error with which it answers
        self.silent = set()     # the methods that get no answer, `GET` and the words of the control
        self.slow = {}          # a method, and how many seconds its answer takes
        self.full = set()       # the methods after whose answer it reads nothing more
        self.gives_tickets = True
        self.breaks = set()     # the methods at which the connection ends
        self.images = home / "cache" / "images"     # where it puts a picture that it is given
        self.staged = None      # the path that it names for a picture, where that is another
        self.head = {}          # what stands otherwise in the answer that opens the WebSocket
        self.pieces = 0         # into how many bytes the answers are cut on their way
        self.controls, self.asked, self.heads = [], [], []
        self.chats = {}
        self.tickets, self.pongs = set(), queue.Queue()
        self.go, self.waits, self.interrupted = (threading.Event() for _ in range(3))
        self._open, self._threads, self._over = [], [], threading.Event()

    # Its life

    def start(self):
        self.door = socket.create_server(("127.0.0.1", 0))
        self._serve(self.door, self._web)
        if not files.WINDOWS:
            self.home.chmod(0o700)
            self.control_door = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self.control_door.bind(str(self.home / "gateway.sock"))
            (self.home / "gateway.sock").chmod(0o600)
            self.control_door.listen()
            self._serve(self.control_door, self._control)
        return self

    def end(self):
        """End as one that was killed: its connections break, and its socket stays behind."""
        self._over.set()
        self.go.set()
        self.interrupted.set()
        for one in [self.door, *([] if files.WINDOWS else [self.control_door]), *self._open]:
            with contextlib.suppress(OSError):
                one.shutdown(socket.SHUT_RDWR)
            one.close()
        for thread in self._threads:
            thread.join(10)

    def patched(self):
        """For Windows: what would go through the pipe of a home comes here."""
        def pipe(room, said, left):
            if room != self.home.resolve():
                raise FileNotFoundError("no such pipe")
            while (answer := self.control(said)) is None and left() > 0:
                time.sleep(0.05)
            if answer is None:
                raise TimeoutError("it does not answer")
            return answer
        return mock.patch.object(gateway, "_at_the_pipe", pipe)

    def _serve(self, door, answers):
        door.settimeout(0.2)        # not every system wakes one that waits for a closed socket

        def run():
            while not self._over.is_set():
                try:
                    line, _ = door.accept()
                except TimeoutError:
                    continue
                except OSError:
                    return
                self._open.append(line)
                thread = threading.Thread(target=self._guarded, args=(answers, line), daemon=True)
                self._threads.append(thread)
                thread.start()
        thread = threading.Thread(target=run, daemon=True)
        self._threads.append(thread)
        thread.start()

    @staticmethod
    def _guarded(answers, line):
        with line, contextlib.suppress(OSError):
            answers(line)

    # The way in

    def _control(self, line):
        said = b""
        while not said.endswith(b"\n"):
            said += line.recv(65536)
        if (answer := self.control(said)) is None:
            self.go.wait(30)
        else:
            line.sendall(answer)

    def control(self, said):
        asked = json.loads(said)
        self.controls.append(asked)
        verb, params = asked["verb"], asked["params"]
        if verb in self.silent:
            return None
        if verb == "resolve-profile":
            serves = Path(params["home"]) in [home.resolve() for home in self.serves]
            result = {"resolve_protocol": 1, "state": "ready" if serves else "inaccessible",
                      "attachable": serves, "reason_code": None if serves else "profile_mismatch",
                      "install_code_sha": "c0de", "endpoint": {
                          "profile_id": params["home"], "instance_id": "i-1", "code_sha": "c0de",
                          "ws_url": f"ws://127.0.0.1:{self.door.getsockname()[1]}/api/ws",
                          "ws_protocol": "hermes-gateway-v1",
                          "ticket_protocol_prefix": "hermes-gateway-ticket.", **self.endpoint}
                      if serves else None, **self.verdict}
        elif verb == "session-ticket" and params["purpose"] == "interactive" and self.gives_tickets:
            ticket = f"t{len(self.controls)}"
            self.tickets.add(ticket)
            result = {"ticket": ticket, "expires_in_seconds": 30}
        else:
            return json.dumps({"ok": False, "id": asked["id"], "error": "refused"}).encode() + b"\n"
        return json.dumps({"ok": True, "protocol": 1, "id": asked["id"], "result": result}) \
            .encode() + b"\n"

    # The WebSocket

    def _web(self, line):
        said = b""
        while b"\r\n\r\n" not in said:
            came = line.recv(65536)
            if not came:
                return
            said += came
        rows = said.decode("ascii").split("\r\n")
        heads = {name.lower(): value.strip() for name, _, value in
                 (row.partition(":") for row in rows[1:]) if name}
        self.heads.append((rows[0], heads))
        if "GET" in self.silent:
            self.go.wait(30)
            return
        chosen, _, ticket = heads["sec-websocket-protocol"].partition(", hermes-gateway-ticket.")
        proof = base64.b64encode(hashlib.sha1(
            (heads["sec-websocket-key"] + GUID).encode()).digest()).decode()
        is_good = ticket in self.tickets
        self.tickets.discard(ticket)
        told = {"status": "101 Switching Protocols" if is_good else "403 Forbidden",
                "Sec-WebSocket-Accept": proof, "Sec-WebSocket-Protocol": chosen, **self.head}
        status = told.pop("status")
        line.sendall((f"HTTP/1.1 {status}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                      + "".join(f"{name}: {value}\r\n" for name, value in told.items())
                      + "\r\n").encode())
        if is_good:     # whatever `head` says, so that a client that looks away is answered
            Talk(self, line).run()


class Talk:
    """One connection of a client."""

    def __init__(self, its: Gateway, line):
        self.its, self.line, self.guard = its, line, threading.Lock()

    def run(self):
        self.event(None, "gateway.ready", {"skin": {}})
        while (asked := self.read()) is not None:
            self.its.asked.append((asked["method"], asked["params"]))
            if asked["method"] in self.its.silent:
                continue
            if asked["method"] in self.its.breaks:
                return
            if refusal := self.its.refuses.get(asked["method"]):
                self.send({"jsonrpc": "2.0", "id": asked["id"],
                           "error": {"code": 4001, "message": refusal}})
                continue
            self.its.go.wait(self.its.slow.get(asked["method"], 0))
            answer = getattr(self, asked["method"].replace(".", "_"))(asked["params"])
            self.send({"jsonrpc": "2.0", "id": asked["id"], **(
                {"error": {"code": 4001, "message": "not_found"}} if answer is None else
                {"result": answer})})
            if asked["method"] in self.its.full:
                self.its.go.wait(30)

    # What it is asked

    def ping(self, params):
        return {"pong": True}

    def session_create(self, params):
        name = "local-" + hashlib.sha256(params["request_id"].encode()).hexdigest()
        self.its.chats[name] = {"made": params, "turns": 0, "texts": []}
        return self.snapshot(name)

    def session_resume(self, params):
        name = params["session_id"]
        return self.snapshot(name) if name in self.its.chats else None

    def snapshot(self, name):
        return {"session_id": name, "stored_session_id": name, "subscription_id": "s-1",
                "execution_generation": self.its.chats[name]["turns"]}

    def session_detach(self, params):
        return {"detached": True}

    def session_interrupt(self, params):
        self.its.interrupted.set()
        return {"execution_state": "running"}

    def image_attach_bytes(self, params):
        head, _, body = params["content_base64"].partition(",")
        mime = head[5:].split(";")[0]
        path = self.its.images / f"upload_{len(self.its.asked)}.{mime.split('/')[1]}"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(base64.b64decode(body))
        return {"path": str(self.its.staged or path), "mime": mime, "name": path.name}

    def prompt_submit(self, params):
        chat = self.its.chats[params["session_id"]]
        chat["turns"] += 1
        chat["texts"].append(params["text"].partition(": ")[2])
        # It takes a copy of each picture, and does not look at the file again.
        chat["pictures"] = [Path(one["path"]).read_bytes() for one in params.get("attachments", ())]
        number = f"a-{len(self.its.asked)}"

        def turn():
            with contextlib.suppress(OSError):      # whoever asked has gone
                self.turn(params["session_id"], number, chat)
        thread = threading.Thread(target=turn, daemon=True)
        self.its._threads.append(thread)
        thread.start()
        return {"admission_id": number, "status": "queued", "execution_generation": None}

    def turn(self, name, number, chat):
        does, _, rest = chat["texts"][-1].partition(" ")
        about = {"admission_id": number, "execution_generation": chat["turns"]}

        def over(text, status="complete", **more):
            self.event(name, "message.complete", {"text": text, "status": status, **more}, about)

        if does == "late":      # its turn begins after a while
            self.its.waits.set()
            self.its.go.wait(30)
        self.event(name, "message.start", {"user_text": "..."}, about)
        if does == "tell":
            self.event(name, "message.delta", {"text": rest}, about)
            over(rest)
        elif does == "recall":
            over(" | ".join(chat["texts"]))
        elif does == "much":
            over("much " * int(rest))
        elif does == "empty":
            over("")
        elif does == "fails":
            over(rest, "error", failure_reason="auth")
        elif does in ("wait", "late", "last"):
            self.its.waits.set()
            self.its.interrupted.wait(30)
            if does == "last":      # the answer was there before the gateway could end it
                over(rest)
            else:
                over("Operation interrupted: waiting for model response (1.0s elapsed).",
                     "interrupted")
        elif does == "hold":
            self.its.waits.set()
            self.its.go.wait(30)
            over(rest)
        elif does == "deaf":        # it ends for nobody, and for the test some time later
            self.its.waits.set()
            self.its.go.wait(20)
            over("too late")
        elif does == "breaks":      # the connection does, when the turn is to end
            self.its.waits.set()
            self.its.interrupted.wait(30)
            self.line.shutdown(socket.SHUT_RDWR)
        elif does == "dies":
            self.its.waits.set()
            self.line.shutdown(socket.SHUT_RDWR)
        elif does == "others":      # what is told of other chats and of an earlier question
            self.event("local-other", "message.complete", {"text": "no", "status": "complete"},
                       {"admission_id": number})
            self.event(name, "message.complete", {"text": "no", "status": "complete"},
                       {**about, "admission_id": "a-0"})
            self.event(None, "sessions.changed", {})
            over(rest)
        elif does == "unnumbered":
            del about["admission_id"]
            over(rest)
        elif does == "pieces":      # in three frames, with a question whether the other is there
            whole = self.packed(name, "message.complete", {"text": rest, "status": "complete"},
                                about)
            self.frame(1, whole[:7], last=False)
            self.frame(0, whole[7:20], last=False)
            self.frame(9, b"there?")
            self.frame(0, whole[20:])
        elif does == "says":        # something else than the protocol has
            self.frame(1, rest.encode())
        elif does == "closes":
            self.frame(8, (1001).to_bytes(2, "big"))

    # Its frames

    @staticmethod
    def packed(name, kind, payload, about=None):
        return json.dumps({"jsonrpc": "2.0", "method": "event", "params": {
            "type": kind, "session_id": name or "", "payload": payload, **(about or {})}}).encode()

    def event(self, name, kind, payload, about=None):
        self.frame(1, self.packed(name, kind, payload, about))

    def send(self, answer):
        self.frame(1, json.dumps(answer).encode())

    def frame(self, kind, data, last=True):
        size = len(data)
        head = bytes([(0x80 if last else 0) | kind]) + (
            bytes([size]) if size < 126 else b"\x7e" + size.to_bytes(2, "big")
            if size < 65536 else b"\x7f" + size.to_bytes(8, "big"))
        whole = head + data
        with self.guard:
            step = self.its.pieces or len(whole)
            for at in range(0, len(whole), step):
                self.line.sendall(whole[at:at + step])
                if self.its.pieces:
                    time.sleep(0.001)

    def read(self):
        """The next request, or None at the end. Whoever asks hides what it sends."""
        while True:
            head = self.exactly(2)
            if head is None:
                return None
            size = head[1] & 127
            if size > 125:
                size = int.from_bytes(self.exactly(2 if size == 126 else 8), "big")
            if not head[1] & 0x80:
                raise AssertionError("a client hides what it sends")
            mask = self.exactly(4)
            data = self.exactly(size) if size else b""
            data = bytes(sign ^ mask[at % 4] for at, sign in enumerate(data)) if size < 1 << 16 \
                else _shown(data, mask)
            if head[0] & 15 == 10:
                self.its.pongs.put(data)
            elif head[0] & 15 == 8:
                return None
            else:
                return json.loads(data)

    def exactly(self, size):
        said = b""
        while len(said) < size:
            came = self.line.recv(size - len(said))
            if not came:
                return None
            said += came
        return said


def _shown(data, mask):
    size = len(data)
    return (int.from_bytes(data, "big")
            ^ int.from_bytes((mask * (size // 4 + 1))[:size], "big")).to_bytes(size, "big")


def begin(case, home, **more):
    """Start one for a test, and end it after that."""
    home.mkdir(parents=True, exist_ok=True)
    its = Gateway(home, **more).start()
    case.addCleanup(its.end)
    if files.WINDOWS:
        patch = its.patched()
        patch.start()
        case.addCleanup(patch.stop)
    return its
