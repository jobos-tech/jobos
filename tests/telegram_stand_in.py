"""A small server in the place of Telegram, for the tests of the bot.

It is no second Telegram. It keeps what it was asked and gives the answers that a test wrote down
for it. Without one, all is well: a message gets the next number, and every other request `true`.
Only a message that the real one does not take is refused here too, with the same words (`fault`).

What somebody writes or presses is put in by `writes`, `presses` and `joins`, and goes to whoever
asks for the updates. As with Telegram, an update is given again until a later one is asked for.
"""

import contextlib
import json
import re
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKEN = "1234567890:" + "AAstandin_for-the-tests" * 2
"""The token of the bot in the tests. It is nobody's."""

NAME = "acme_example_bot"

SILENT = object()
"""An answer that never comes: the connection is cut once the request has arrived."""


def refusal(status: int, said: str, **parameters) -> dict:
    """An answer with which Telegram refuses a request, as `answers` takes it."""
    return {"ok": False, "error_code": status, "description": said,
            **({"parameters": parameters} if parameters else {})}


BLOCKED = refusal(403, "Forbidden: bot was blocked by the user")
SAME = refusal(400, "Bad Request: message is not modified: specified new message content and reply "
                    "markup are exactly the same as a current content and reply markup of the "
                    "message")
READ_BY_ANOTHER = refusal(409, "Conflict: terminated by other getUpdates request; make sure that "
                               "only one bot instance is running")


def fault(fields: dict) -> dict | None:
    """What Telegram says to a message that it does not take. Each was seen in a trial with the real
    one, which also leaves out without a word what is beyond the hundredth mark or button."""
    text = fields.get("text", "")
    units = len(text.encode("utf-16-le")) // 2
    buttons = [button for row in (fields.get("reply_markup") or {}).get("inline_keyboard", ())
               for button in row]
    if not text.strip():
        return refusal(400, "Bad Request: text must be non-empty")
    if len(text) > 4096:
        return refusal(400, "Bad Request: MESSAGE_TOO_LONG")
    for mark in fields.get("entities", ()):
        if mark["offset"] + mark["length"] > units:
            return refusal(400, f"Bad Request: entity beginning at UTF-16 offset {mark['offset']} "
                                f"ends after the end of the text at UTF-16 offset {units}")
    for button in buttons:
        if "url" in button and not re.fullmatch(r"https?://[^/@:]+\.[^/@:]+(:\d+)?(/[^<>\"]*)?",
                                                button["url"]):
            return refusal(400, "Bad Request: BUTTON_URL_INVALID")
        if len(button.get("callback_data", "").encode()) > 64:
            return refusal(400, "Bad Request: BUTTON_DATA_INVALID")
        if len(button.get("copy_text", {}).get("text", "")) > 256:
            return refusal(400, "Bad Request: BUTTON_COPY_TEXT_INVALID")
    return None


def slow_down(seconds: int) -> dict:
    return refusal(429, f"Too Many Requests: retry after {seconds}", retry_after=seconds)


class StandIn:
    """The server, from `start` to `stop`. `address` is what a `Telegram` gets for its own."""

    def __init__(self):
        self.asked: list[tuple[str, dict]] = []     # each request but those for updates
        self.answers: dict[str, list] = {}          # what a method answers next, in order
        self.shown: dict[int, dict] = {}            # each message as it was last sent or changed
        self.files: dict[str, bytes] = {}           # by the path that `getFile` gives
        self.given: list[int] = []                  # `offset` of each request for updates
        self.tokens: set[str] = set()               # what came in the place of the token
        self._updates: list[dict] = []
        self._number = 0                            # of the last update
        self._message = 100                         # of the last message
        self._changed = threading.Condition()
        self._server = None
        self._open: set[socket.socket] = set()
        self._busy = 0                              # requests that are not answered yet
        self._port = 0
        self._ended = False

    @property
    def address(self) -> str:
        return f"http://127.0.0.1:{self._port}"

    def start(self) -> "StandIn":
        """Answer from now on. After `stop` it is at the same address again."""
        self._ended = False
        handler = type("Handler", (_Handler,), {"stand_in": self})
        self._server = ThreadingHTTPServer(("127.0.0.1", self._port), handler)
        self._server.daemon_threads = True
        self._port = self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever, args=(0.02,))
        self._thread.start()
        return self

    def stop(self) -> None:
        """Be gone, as when the network is away: a connection to the address is refused. What was
        asked before that is answered first."""
        if self._server is None:
            return
        with self._changed:
            self._ended = True
            self._changed.notify_all()
            self._changed.wait_for(lambda: not self._busy, 5)
            left = list(self._open)
        self._server.shutdown()
        self._thread.join()
        for connection in left:
            with contextlib.suppress(OSError):
                connection.shutdown(socket.SHUT_RDWR)
        self._server.server_close()
        self._server = None

    # What people do

    def writes(self, person: int, text: str | None, name: str = "Maria", at: str = "maria",
               chat: dict | None = None, **more) -> int:
        """Somebody writes to the bot. Returns the number of the update."""
        self._message += 1
        said = {} if text is None else {"text": text}
        return self._put({"message": {
            "message_id": self._message, "date": int(time.time()), "from": _who(person, name, at),
            "chat": chat or {"id": person, "type": "private", "first_name": name}, **said, **more}})

    def presses(self, person: int, data: str, on: int = 1, name: str = "Maria", at: str = "maria",
                chat: dict | None = None) -> int:
        """Somebody presses a button under the message `on`."""
        return self._put({"callback_query": {
            "id": f"press-{self._number + 1}", "from": _who(person, name, at), "data": data,
            "chat_instance": "1", "message": {
                "message_id": on, "date": int(time.time()), "text": "...",
                "chat": chat or {"id": person, "type": "private", "first_name": name}}}})

    def joins(self, person: int, status: str, chat: dict | None = None, name: str = "Maria",
              at: str = "maria") -> int:
        """Somebody blocks the bot (`kicked`), presses Start again (`member`), or puts it into the
        group `chat`."""
        return self._put({"my_chat_member": {
            "chat": chat or {"id": person, "type": "private", "first_name": name},
            "from": _who(person, name, at), "date": int(time.time()),
            "old_chat_member": {"status": "left"}, "new_chat_member": {"status": status}}})

    def _put(self, what: dict) -> int:
        with self._changed:
            self._number += 1
            self._updates.append({"update_id": self._number, **what})
            self._changed.notify_all()
            return self._number

    # What it was asked

    def of(self, *methods: str) -> list[dict]:
        """What came with each request for one of these methods, the oldest first."""
        with self._changed:
            return [fields for method, fields in self.asked if method in methods]

    def waits_for(self, count: int, *methods: str, seconds: float = 20.0) -> list[dict]:
        """The same, once there are `count` of them."""
        until = time.monotonic() + seconds
        with self._changed:
            while True:
                found = [fields for method, fields in self.asked if method in methods]
                left = until - time.monotonic()
                if len(found) >= count or left <= 0:
                    return found
                self._changed.wait(left)

    def _answer(self, token: str, method: str, fields: dict) -> object:
        with self._changed:
            self.tokens.add(token)
            waiting = self.answers.get(method)
            if method == "getUpdates":
                self.given.append(fields.get("offset", 0))
                if not waiting:
                    return self._newer(fields.get("offset", 0), fields.get("timeout", 0))
            else:
                self.asked.append((method, fields))
                self._changed.notify_all()
            if waiting:
                return waiting.pop(0)
            if method in ("sendMessage", "editMessageText") and fault(fields):
                return fault(fields)
            if method == "getMe":
                return _well({"id": int(token.partition(":")[0]), "is_bot": True,
                              "first_name": "Acme", "username": NAME})
            if method == "getWebhookInfo":
                return _well({"url": "", "pending_update_count": 0})
            if method == "getFile":
                return _well({"file_id": fields["file_id"], "file_path": fields["file_id"]})
            if method == "sendMessage":
                self._message += 1
                self.shown[self._message] = fields
                return _well({"message_id": self._message, "date": int(time.time()),
                              "chat": {"id": fields.get("chat_id"), "type": "private"},
                              "text": fields.get("text", "")})
            if method == "editMessageText":
                self.shown[fields["message_id"]] = fields
            return _well(True)

    def _newer(self, first: int, wait: float) -> dict:
        """The updates from `first` on. The ones before it are forgotten."""
        self._updates = [update for update in self._updates if update["update_id"] >= first]
        until = time.monotonic() + wait
        while not self._updates and not self._ended and until > time.monotonic():
            self._changed.wait(until - time.monotonic())
        return _well(self._updates[:100])


def _who(person: int, name: str, at: str) -> dict:
    return {"id": person, "is_bot": False, "first_name": name, **({"username": at} if at else {})}


def _well(result: object) -> dict:
    return {"ok": True, "result": result}


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    stand_in: StandIn

    def setup(self) -> None:
        super().setup()
        with self.stand_in._changed:
            self.stand_in._open.add(self.connection)

    def finish(self) -> None:
        with self.stand_in._changed:
            self.stand_in._open.discard(self.connection)
        with contextlib.suppress(OSError):
            super().finish()

    def do_POST(self) -> None:
        with self.stand_in._changed:
            self.stand_in._busy += 1
        try:
            self._answer()
        finally:
            with self.stand_in._changed:
                self.stand_in._busy -= 1
                self.stand_in._changed.notify_all()

    def _answer(self) -> None:
        said = self.rfile.read(int(self.headers["Content-Length"]))
        _, bot, method = self.path.split("/")
        answer = self.stand_in._answer(bot.removeprefix("bot"), method, json.loads(said))
        if answer is SILENT:
            self.close_connection = True
        elif isinstance(answer, bytes):
            self._send(200, answer)
        else:
            self._send(200 if answer["ok"] else answer["error_code"], json.dumps(answer).encode())

    def do_GET(self) -> None:
        found = self.stand_in.files.get(self.path.split("/", 3)[-1])
        self._send(200 if found is not None else 404, found or b"{}")

    def _send(self, status: int, said: bytes) -> None:
        with contextlib.suppress(OSError):
            self.send_response(status)
            self.send_header("Content-Length", str(len(said)))
            self.end_headers()
            self.wfile.write(said)

    def handle(self) -> None:
        with contextlib.suppress(OSError):
            super().handle()

    def log_message(self, *_) -> None:
        pass
