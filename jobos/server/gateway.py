"""A question to Hermes's gateway itself, without a program of Hermes in between.

The command `hermes chat` is a client of Hermes's gateway. It loads a large part of Hermes, hands
the question over and prints what comes back. The loading takes two seconds on Debian and 10 to 20
on Windows 11, and the person waits for it at every question. The gateway takes other clients too,
and Hermes's documents for developers say how: "Local control socket (public client contract)" how
a client finds the gateway of an agent and is let in, and "Programmatic Integration" what it can
ask there. This module is such a client, with Python's own library alone. Every Hermes since 1.0.0
has both.

**The way in.** The gateway listens at a socket in the agent's home, and on Windows at a pipe that
has its name from that home. Only programs of the same account get to it, and the gateway looks once
more who asks. One gateway can serve several agents, so where the agent has none of its own, the one
of the home above it is asked. There it says where it serves this agent, and gives a ticket that is
good for one connection and for half a minute. With the ticket this module opens a WebSocket at an
address of this computer. The ticket is written nowhere.

**What is asked.** A chat is made with what JobOS gives the command (`--source`, `--toolsets`, and
the directory in which it works), so the model is sent the same words and the same tools. In two
things it is not as with the command:

- The chat has a title from its beginning. Hermes asks the model for one otherwise, which is a
  second request for each new chat, and nobody reads the title.
- A question can be ended on every system. The gateway ends the turn itself when it is asked to
  (`session.interrupt`), where the command has to be interrupted, which Windows cannot do.

**Where there is no such way,** `ask` returns None: no gateway runs, or one that an older Hermes
left behind, or one that is about to be started anew, or it refuses something. Nothing has been
handed over then, and the caller takes the command. Once a question was handed over, `ask` never
returns None, whatever goes wrong, because the gateway can be at work on it, and no question is to
be asked twice.
"""

from __future__ import annotations

import base64
import collections
import contextlib
import hashlib
import ipaddress
import json
import os
import secrets
import socket
import time
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any, NamedTuple
from urllib.parse import urlsplit

from jobos import files

WINDOWS = files.WINDOWS

PATIENCE = 60.0
"""The longest time, in seconds, until the gateway has let this client in and has the chat ready. It
loads much of itself for the first client after its start, for which 15 seconds were seen on a
Windows 11 with two processors. The command would wait for that as well, after its own start."""

TAKES = 30.0
"""The longest time, in seconds, in which the gateway says that it has a question. Hermes's own
clients wait as long."""

NEAR = 5.0
"""The longest time, in seconds, until the gateway's port on this computer takes a connection."""

LOOK = 0.1
"""How often, in seconds, is looked whether the question is to end. Every wait for the gateway looks
so often, because one that hangs is to hold up no stop."""

IMAGES = "cache/images", "image_cache"
"""The folders of an agent's home of which Hermes puts what it is sent into one. It takes the second
where an older Hermes has left pictures in it."""

MOST = 16 * 1024 * 1024
"""The largest message that is read, in bytes."""

PROTOCOL = "hermes-gateway-v1"

GONE = "not_found"
"""What the gateway answers where it has no such chat."""

NOT_TAKEN = frozenset({"invalid_params", "runtime_draining", "runtime_retired"})
"""The errors with which the gateway says that it has not taken a question. After any other one it
can be at work on it, because it can also fail once it has the question."""

KINDS = {".jpg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}
"""What a picture is called there, by the ending of its file."""

_BUSY = 231
"""ERROR_PIPE_BUSY: every end of the pipe is taken for a moment."""


class Told(NamedTuple):
    """What came of a question."""

    answered: bool

    text: str
    """The answer, or else what Hermes says of why there is none."""

    chat: str
    """The identifier under which Hermes keeps the chat."""

    how: str = ""
    """The word of `over` with which the question was ended here."""

    at_work: bool = False
    """Whether the gateway may be at work on it still, because it did not end in time."""


class Refused(Exception):
    """The gateway has answered with an error, and its text is the reason."""


_FAILS = (OSError, ValueError, LookupError, TypeError, AttributeError, Refused)
"""What can go wrong on the way: the connection, an answer of another form, and a refusal."""


def ask(home: Path, said: str, chat: str, begins: Callable[[Line], dict],
        picture: tuple[str, bytes] | None, over: Callable[[], str], settles: float) -> Told | None:
    """Ask the agent with this home what stands in `said`, and wait for what comes of it. None where
    the gateway cannot be asked this way, and then it has been handed nothing.

    The question goes on in the chat with the identifier `chat`. Where that is empty, or the person
    has deleted that chat, `begins` makes one (`begin`). `picture` is the ending of a picture's file
    and the picture. `over` gives an empty text for as long as the question may go on, and then the
    word with which it is to end. The gateway has `settles` seconds for that."""
    handed = False
    try:
        with contextlib.closing(Line(home, over, settles)) as line:
            its = _resumed(line, chat) or begins(line)
            chat = its["stored_session_id"]
            asked = {"session_id": chat, "text": said, "finite": True,
                     "input_id": secrets.token_hex(16)}
            if picture is not None:
                asked["attachments"] = [_staged(line, chat, *picture)]
            try:
                if not over():
                    handed = True
                    number = line.call("prompt.submit", TAKES, **asked)["admission_id"]
            except Refused as refused:
                handed = str(refused) not in NOT_TAKEN
                raise
            finally:
                _removed(home, asked)
            if handed:
                told = _followed(line, chat, number, over, settles)
                _left(line, its)
                return told
    except _FAILS:
        pass
    # Of one that was handed over and is to end, nobody knows then whether it did.
    how = over()
    return Told(False, "", chat, how, handed and bool(how)) if handed or how else None


def warm(home: Path, over: Callable[[], object]) -> None:
    """Have the gateway of the agent with this home load what it needs for a client, because
    somebody may ask soon. It does so at a client's first call, and the first question after each
    start of the computer would wait for that. A `ping` makes no chat and asks no model. Nothing is
    done where the gateway cannot be asked, and `over` ends it."""
    with contextlib.suppress(*_FAILS), contextlib.closing(Line(home, over, 0)) as line:
        line.call("ping")


def begin(line: Line, where: Path, source: str, toolsets: Iterable[str], title: str = "") -> dict:
    """Make a chat that works in the directory `where`, and ask nothing in it: what the gateway says
    of it, with its identifier as `stored_session_id`. Another chat with the same title would be
    taken in its place, so one without a title has a name that no other has."""
    return line.call("session.create", request_id=secrets.token_hex(16), source=source,
                     cwd=str(where), row_cwd="", toolsets=list(toolsets),
                     title=title or f"JobOS {secrets.token_hex(8)}")


def _resumed(line: Line, chat: str) -> dict | None:
    """What the gateway says of a chat in which a question goes on. None where there is none."""
    if not chat:
        return None
    try:
        return line.call("session.resume", session_id=chat, omit_messages=True)
    except Refused as refused:
        if str(refused) != GONE:
            raise
        return None


def _staged(line: Line, chat: str, ending: str, picture: bytes) -> dict:
    """Give the gateway a picture for the next question of a chat."""
    its = line.call("image.attach_bytes", session_id=chat, content_base64=(
        f"data:{KINDS[ending]};base64,{base64.b64encode(picture).decode('ascii')}"))
    return {"path": its["path"], "mime": its["mime"]}


def _removed(home: Path, asked: dict) -> None:
    """Remove the file that the gateway has made of a picture. The chat has a copy, which goes with
    the chat. This one would stay for a day, and it can show the person's screen. Nothing else is
    touched: what the gateway names has to lie in a folder that Hermes has for it."""
    for one in asked.get("attachments", ()):
        path = Path(one["path"])
        if path.parent.resolve() in [(home / folder).resolve() for folder in IMAGES]:
            with contextlib.suppress(OSError):
                files.remove(path)


def _followed(line: Line, chat: str, number: str, over: Callable[[], str],
              settles: float) -> Told:
    """Wait for the end of the turn of the question with this number, and have it end earlier where
    `over` says so."""
    turn, how, ends, asked = None, "", 0.0, False
    while True:
        if not how and (how := over()):
            ends = time.monotonic() + settles
        if how and not asked and turn is not None:
            line.send("session.interrupt", _for(settles), session_id=chat,
                      execution_generation=turn)
            asked = True
        if how and time.monotonic() >= ends:
            return Told(False, "", chat, how, True)
        event = line.event(LOOK)
        if event is None or event.get("session_id") != chat \
                or event.get("admission_id", number) != number:
            continue
        if turn is None and isinstance(event.get("execution_generation"), int):
            turn = event["execution_generation"]
        if event.get("type") == "message.complete":
            said = event["payload"]
            text = said["text"] if isinstance(said.get("text"), str) else ""
            if said.get("status") == "complete" and text:
                return Told(True, text, chat)
            return Told(False, "" if how else text, chat, how)


def _left(line: Line, its: dict) -> None:
    """Leave a chat as the command does when it ends. The answer is there already, so nothing is
    waited for, and where this fails the gateway closes the chat by itself."""
    with contextlib.suppress(*_FAILS):
        line.send("session.detach", _for(NEAR), session_id=its["stored_session_id"],
                  subscription_id=its["subscription_id"], end_reason="cli_close")


class Line:
    """One connection to the gateway that serves the agent with this home. Raises one of `_FAILS`
    where there is no gateway, where no chat is ready after `PATIENCE`, and once `over` gives
    something. What the gateway is at then has `settles` seconds to its end, because by its answer
    alone is known what it has made."""

    def __init__(self, home: Path, over: Callable[[], object], settles: float):
        self._over, self._settles, self._patience = over, settles, _for(PATIENCE)
        self._held, self._parts = bytearray(), bytearray()
        self._events: collections.deque[dict] = collections.deque()
        self._number = 0
        at, ticket = _let_in(home, self._left)
        address = urlsplit(at["ws_url"])
        host = address.hostname or ""
        if address.scheme != "ws" or at["ws_protocol"] != PROTOCOL \
                or not (host == "localhost" or ipaddress.ip_address(host).is_loopback):
            raise ValueError("the gateway serves at an address of another kind")
        self._socket = socket.create_connection((host, address.port), NEAR)
        try:
            self._socket.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            self._upgrade(address.netloc, address.path, at["ticket_protocol_prefix"] + ticket)
        except BaseException:
            self.close()
            raise

    def _left(self) -> float:
        """The seconds that are left until a chat has to be ready. None are once it is over."""
        return 0.0 if self._over() else self._patience()

    def _upgrade(self, host: str, path: str, ticket: str) -> None:
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        self._socket.sendall(
            (f"GET {path} HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
             f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n"
             f"Sec-WebSocket-Protocol: {PROTOCOL}, {ticket}\r\n\r\n").encode("ascii"))
        first, *rows = self._wait(self._head, self._left).split("\r\n")
        told = {name.strip().lower(): value.strip()
                for name, _, value in (row.partition(":") for row in rows)}
        # RFC 6455, 1.3: the answer to the key, by which the other side shows that it is no other
        # kind of server.
        proof = base64.b64encode(hashlib.sha1(
            f"{key}258EAFA5-E914-47DA-95CA-C5AB0DC85B11".encode("ascii")).digest()).decode("ascii")
        if first.split(" ")[1:2] != ["101"] or told.get("sec-websocket-accept") != proof \
                or told.get("sec-websocket-protocol") != PROTOCOL:
            raise ValueError("the gateway does not open a WebSocket")

    def send(self, method: str, left: Callable[[], float], /, **params: object) -> int:
        """Ask for something, and return the number under which the answer comes."""
        self._number += 1
        self._frame(1, json.dumps({"jsonrpc": "2.0", "id": self._number, "method": method,
                                   "params": params}).encode("utf-8"), left)
        return self._number

    def call(self, method: str, seconds: float | None = None, /, **params: object) -> dict:
        """Ask for something and wait for the answer, for `seconds`, or until the chat has to be
        ready. Raises `Refused` where that is an error."""
        if seconds is None and self._left() <= 0:
            raise TimeoutError("there is no time for the gateway")
        left = _settling(self._patience if seconds is None else _for(seconds),
                         self._over, self._settles)
        number = self.send(method, left, **params)
        while True:
            came = self._wait(self._taken, left)
            if came.get("method") == "event":
                self._events.append(came["params"])
            elif came.get("id") == number and "method" not in came:
                if "error" in came:
                    raise Refused(str(came["error"].get("message")))
                return came["result"]

    def event(self, seconds: float) -> dict | None:
        """The next thing that the gateway tells by itself. None where none comes in this time."""
        if self._events:
            return self._events.popleft()
        try:
            came = self._wait(self._taken, _for(seconds))
        except TimeoutError:
            return None
        return came["params"] if came.get("method") == "event" else None

    def close(self) -> None:
        with contextlib.suppress(OSError):
            self._frame(8, (1000).to_bytes(2, "big"), _for(LOOK))
        self._socket.close()

    # The frames of a WebSocket (RFC 6455, 5)

    def _frame(self, kind: int, data: bytes, left: Callable[[], float]) -> None:
        size = len(data)
        head = bytes([0x80 | kind]) + (
            bytes([0x80 | size]) if size < 126 else
            bytes([0x80 | 126]) + size.to_bytes(2, "big") if size < 1 << 16 else
            bytes([0x80 | 127]) + size.to_bytes(8, "big"))
        # A client hides what it sends under four signs, over and over. As one number that is fast
        # enough for a picture.
        mask = os.urandom(4)
        over = (mask * (size // 4 + 1))[:size]
        hidden = int.from_bytes(data, "big") ^ int.from_bytes(over, "big")
        rest = memoryview(head + mask + hidden.to_bytes(size, "big"))
        self._socket.settimeout(LOOK)
        while rest:
            if left() <= 0:
                raise TimeoutError("the gateway takes nothing more")
            with contextlib.suppress(TimeoutError):
                rest = rest[self._socket.send(rest):]

    def _wait(self, found: Callable[[], Any], left: Callable[[], float]) -> Any:
        """Read on until `found` has something in what the gateway has sent, for as long as `left`
        gives seconds. Raises `TimeoutError` where that comes to nothing."""
        while (it := found()) is None:
            self._held += _received(self._socket, left)
            if len(self._held) + len(self._parts) > MOST:
                raise ValueError("the gateway sends too much")
        return it

    def _head(self) -> str | None:
        """What stands before the first frame, where all of it is here."""
        if b"\r\n\r\n" not in self._held:
            return None
        head, _, self._held = self._held.partition(b"\r\n\r\n")
        return head.decode("latin-1")

    def _taken(self) -> dict | None:
        """A whole message of those bytes that are here, or None."""
        while len(self._held) >= 2:
            size, begins = self._held[1] & 127, 2
            if size > 125:
                begins = 4 if size == 126 else 10
                size = int.from_bytes(self._held[2:begins], "big") if len(self._held) >= begins \
                    else MOST
            if len(self._held) < begins + size:
                return None
            last, kind = self._held[0] & 0x80, self._held[0] & 15
            data = bytes(self._held[begins:begins + size])
            del self._held[:begins + size]
            if kind == 8:
                raise ConnectionError("the gateway has closed the connection")
            if kind == 9:
                self._frame(10, data, _for(NEAR))
            elif kind < 3:
                self._parts += data
                if last:
                    whole, self._parts = json.loads(self._parts), bytearray()
                    return whole
        return None


# The way in

def _for(seconds: float) -> Callable[[], float]:
    """What gives the seconds that are left of so many from now on."""
    ends = time.monotonic() + seconds
    return lambda: ends - time.monotonic()


def _settling(left: Callable[[], float], over: Callable[[], object],
              settles: float) -> Callable[[], float]:
    """What gives the seconds of `left`, and from when `over` gives something those of `settles` in
    their place."""
    more = None

    def its() -> float:
        nonlocal more
        if more is None and over():
            more = _for(settles)
        return (more or left)()
    return its


def _received(line: socket.socket, left: Callable[[], float]) -> bytes:
    """What comes next over a connection, for as long as `left` gives seconds."""
    line.settimeout(LOOK)
    while left() > 0:
        with contextlib.suppress(TimeoutError):
            if came := line.recv(1 << 16):
                return came
            raise ConnectionError("the gateway has closed the connection")
    raise TimeoutError("the gateway does not answer")


def _let_in(home: Path, left: Callable[[], float]) -> tuple[dict, str]:
    """Where the gateway serves the agent with this home, and a ticket for one connection."""
    home = home.resolve()
    above = [home.parent.parent] if home.parent.name == "profiles" else []
    for room in (home, *above):
        try:
            told = _control(room, "resolve-profile", {"home": str(home)}, left)
        except (FileNotFoundError, ConnectionRefusedError):     # none listens, or one that crashed
            continue
        if told.get("reason_code") != "profile_mismatch":
            break
    else:
        raise FileNotFoundError("no gateway runs")
    at, installed = told["endpoint"], told.get("install_code_sha")
    # One that waits for its restart still takes a question, but leaves it to the gateway after it.
    # One that is of before an update has to be started anew first.
    if told["state"] != "ready" or installed and installed != at["code_sha"]:
        raise ValueError("the gateway answers nothing now")
    return at, _control(room, "session-ticket", {
        "profile_id": at["profile_id"], "instance_id": at["instance_id"],
        "purpose": "interactive"}, left)["ticket"]


def _control(room: Path, verb: str, params: dict, left: Callable[[], float]) -> dict:
    """Ask the gateway of a home something at its control socket, and return its answer."""
    if left() <= 0:
        raise TimeoutError("there is no time for the gateway")
    said = json.dumps({"protocol": 1, "id": 1, "verb": verb, "params": params}).encode("utf-8")
    came = (_at_the_pipe if WINDOWS else _at_the_socket)(room, said + b"\n", left)
    return json.loads(came)["result"]       # a refusal has none


def _at_the_socket(room: Path, said: bytes, left: Callable[[], float]) -> bytes:
    there, its = os.lstat(room), os.lstat(room / "gateway.sock")
    own = os.getuid()
    if (there.st_uid, its.st_uid) != (own, own) or there.st_mode & 0o022 or its.st_mode & 0o077:
        raise PermissionError("another account can have put this socket there")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as line:
        line.settimeout(LOOK)
        line.connect(str(room / "gateway.sock"))
        line.sendall(said)
        return _one_line(lambda: _received(line, left))


def _at_the_pipe(room: Path, said: bytes, left: Callable[[], float]) -> bytes:
    import _winapi

    from jobos import windows_rights
    name = hashlib.sha256(os.path.normcase(str(room)).encode("utf-8")).hexdigest()[:16]
    name = rf"\\.\pipe\hermes-gateway-{name}"

    moment = int(1000 * LOOK)

    def done(begun) -> object:
        """Wait for a step that the system does on the side, and call it off once no time is
        left."""
        step, _ = begun
        while _winapi.WaitForSingleObject(step.event, moment) != _winapi.WAIT_OBJECT_0:
            if left() <= 0:
                step.cancel()
                step.GetOverlappedResult(True)
                raise TimeoutError("the gateway does not answer")
        step.GetOverlappedResult(True)
        return step

    while True:
        try:
            # To read and to write; a file that is there; SECURITY_SQOS_PRESENT with
            # SECURITY_IDENTIFICATION, so that whoever listens there sees who asks and cannot act
            # as them.
            held = _winapi.CreateFile(name, 0xC0000000, 0, 0, _winapi.OPEN_EXISTING,
                                      _winapi.FILE_FLAG_OVERLAPPED | 0x00110000, 0)
            break
        except OSError as error:
            if error.winerror != _BUSY or left() <= 0:
                raise
            with contextlib.suppress(OSError):      # the next try tells whether it is taken still
                _winapi.WaitNamedPipe(name, moment)
    try:
        if not windows_rights.is_ours(windows_rights.listens(held)):
            raise PermissionError("another account listens at this pipe")
        done(_winapi.WriteFile(held, said, overlapped=True))
        return _one_line(lambda: done(
            _winapi.ReadFile(held, 1 << 16, overlapped=True)).getbuffer())
    finally:
        _winapi.CloseHandle(held)


def _one_line(read: Callable[[], bytes]) -> bytes:
    said = bytearray()
    while b"\n" not in said:
        came = read()
        if not came:
            raise ConnectionError("the gateway has said nothing")
        said += came
        if len(said) > MOST:
            raise ValueError("the gateway sends too much")
    return bytes(said)
