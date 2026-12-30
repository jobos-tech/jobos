"""Requests to Telegram for the bot of a job.

Telegram is asked for everything: also a message that somebody writes to the bot is fetched, with a
request that Telegram answers when there is one (`Telegram.updates`). So no port is opened for it
and the server needs no address.

The token of the bot is a part of each address. Whoever has it can read the bot and write as the
bot, so it stands in no error of this module, whatever failed: neither in its words nor in an error
that is attached to it (`TelegramError`).

A request that got no answer may have done its work all the same. A caller that must not do it twice
asks for `TelegramError.maybe`.
"""

from __future__ import annotations

import base64
import contextlib
import http.client
import json
import re
import selectors
import socket
import ssl
import sys
import threading
import time
from typing import Any
from urllib import parse, request

ADDRESS = "https://api.telegram.org"

WAIT = 50
"""For how many seconds Telegram holds a request for messages while there are none."""

SECONDS = 20.0
"""How long Telegram is waited for at each step of a request."""

FRESH = 10.0
"""For how many seconds after its last answer a connection is used again. Of an older one Telegram
or a router on the way may have dropped its end, and a request that fails on it may have arrived."""

MOST_BYTES = 5_000_000
"""How long an answer may be. A hundred long messages are about a tenth of it."""

PICTURE_BYTES = 20_000_000
"""How large a file is that Telegram gives a bot at the most."""

KINDS = ("message", "callback_query", "my_chat_member")
"""What Telegram is asked to tell: what is written to the bot, what is pressed, and who blocks the
bot or puts it into a group."""

_TOKEN = re.compile(r"[0-9]{5,20}:[A-Za-z0-9_-]{20,120}")


class TelegramError(Exception):
    """A request that did not do what it was for, in a sentence without the token."""

    def __init__(self, status: int, said: str, retry_after: float = 0.0, maybe: bool = False):
        super().__init__(said)
        self.status = status
        """Telegram's number for its refusal, such as 403 where the person has blocked the bot. 0
        where no answer of Telegram came."""

        self.said = said
        self.retry_after = retry_after
        """After how many seconds Telegram takes the request, where it said so (429)."""

        self.maybe = maybe
        """Whether the request may have done its work all the same."""


def context() -> ssl.SSLContext:
    """What the certificate of Telegram is checked with: Python's default, without the flag that
    refuses the authorities of many companies since Python 3.13 (`ssl.VERIFY_X509_STRICT`)."""
    made = ssl.create_default_context()
    made.verify_flags &= ~ssl.VERIFY_X509_STRICT
    made.set_alpn_protocols(["http/1.1"])
    return made


def _is_over(connection: socket.socket) -> bool:
    """Whether the other end has closed a connection that nobody uses. There is something to read
    then: its end. A request on such a one would fail as if it had been sent."""
    with selectors.DefaultSelector() as look:
        look.register(connection, selectors.EVENT_READ)
        return bool(look.select(0))


def checked(token: str) -> str:
    """`token` without the spaces around it, where it has the form of a bot's token. Raises
    `ValueError` with a sentence that does not repeat it."""
    token = token.strip()
    if not _TOKEN.fullmatch(token):
        raise ValueError("that is not the token of a bot, which is a number, a colon and about 35 "
                         "letters and digits in one word, as @BotFather shows it")
    return token


class Telegram:
    """One bot at Telegram, for several threads at once."""

    def __init__(self, token: str, address: str | None = None):
        self._token = checked(token)
        self._address = parse.urlsplit(address or ADDRESS)
        self._lock = threading.Lock()
        self._idle: list[tuple[float, http.client.HTTPConnection]] = []
        self._waiting: set[http.client.HTTPConnection] = set()      # for messages
        self._closed = False

    def call(self, method: str, seconds: float = SECONDS, **fields: Any) -> Any:
        """Ask Telegram for one of its methods and return the result. Raises `TelegramError`."""
        status, said = self._exchange(
            "POST", f"/bot{self._token}/{method}", json.dumps(fields).encode(), seconds,
            MOST_BYTES, waits=method == "getUpdates")
        refused = None
        with contextlib.suppress(ValueError, KeyError, TypeError, AttributeError):
            answer = json.loads(said)
            if answer["ok"] is True:
                return answer["result"]
            refused = (int(answer["error_code"]), self._masked(str(answer["description"])),
                       float((answer.get("parameters") or {}).get("retry_after", 0)))
        # Raised here and not where the answer could not be read: an error of `json` has the text.
        if refused is None:
            raise TelegramError(0, "what answered in the place of Telegram is not Telegram (status "
                                   f"{status}): see whether this network lets it through",
                                maybe=True)
        raise TelegramError(*refused, maybe=refused[0] >= 500)

    def updates(self, first: int, wait: int = WAIT) -> list[dict]:
        """What came for the bot from the number `first` on, as soon as there is something, and
        nothing after `wait` seconds. Telegram forgets with it whatever came before `first`."""
        return self.call("getUpdates", seconds=wait + SECONDS, offset=first, timeout=wait,
                         allowed_updates=list(KINDS))

    def file(self, identifier: str) -> bytes:
        """A file that somebody sent to the bot. Raises `TelegramError`."""
        path = str(self.call("getFile", file_id=identifier).get("file_path") or "")
        status, said = self._exchange(
            "GET", f"/file/bot{self._token}/{parse.quote(path)}", None, SECONDS, PICTURE_BYTES)
        if not path or status != 200 or len(said) > PICTURE_BYTES:
            raise TelegramError(0, "Telegram did not give the file")
        return said

    def close(self) -> None:
        """Take no more requests, and end the one that waits for messages. Any other that is on its
        way is left to its end: of a message that is cut off nobody could say whether it arrived."""
        with self._lock:
            self._closed = True
            waiting, idle = list(self._waiting), self._idle
            self._idle = []
        for _, connection in idle:
            connection.close()
        for connection in waiting:
            # The thread that waits on it closes it. Closing it here would leave that one waiting.
            if connection.sock is not None:
                with contextlib.suppress(OSError):
                    connection.sock.shutdown(socket.SHUT_RDWR)
                if sys.platform == "win32":
                    # Windows ends a wait for a socket only with the socket itself.
                    with contextlib.suppress(OSError):
                        socket.close(connection.sock.detach())

    def _exchange(self, verb: str, path: str, body: bytes | None, seconds: float, most: int,
                  waits: bool = False) -> tuple[int, bytes]:
        """Send one request, and return the status of its answer and up to one byte more than
        `most` of it. One that `waits` is ended by `close`."""
        asked, failed, connection = False, "", None
        try:
            connection = self._taken(seconds, waits)
            asked = True
            connection.request(verb, path, body, {"Content-Type": "application/json"}
                               if body is not None else {})
            answer = connection.getresponse()
            status, said = answer.status, answer.read(most + 1)
            whole = answer.isclosed() and not answer.will_close
        except Exception as error:
            # No network, no answer in time, a certificate that the system does not know, or what
            # else came. The words are taken here and the error is left behind, because it can
            # hold the address of the request, and the token is in that.
            failed = self._words(error, seconds)
        if failed:
            self._give_back(connection, False)
            raise TelegramError(0, failed, maybe=asked)
        self._give_back(connection, whole)
        return status, said

    def _taken(self, seconds: float, waits: bool) -> http.client.HTTPConnection:
        """A connection for one request: one that was used a moment ago, or a new one."""
        stale = []
        with self._lock:
            if self._closed:
                raise ConnectionAbortedError(None, "the bot was ended")
            while self._idle:
                used, connection = self._idle.pop()
                if time.monotonic() - used < FRESH and not _is_over(connection.sock):
                    break
                stale.append(connection)
            else:
                connection = self._connection()
            if waits:
                self._waiting.add(connection)
        for old in stale:
            old.close()
        try:
            connection.timeout = seconds
            if connection.sock is None:
                connection.connect()
            connection.sock.settimeout(seconds)
        except BaseException:
            self._give_back(connection, False)
            raise
        return connection

    def _give_back(self, connection: http.client.HTTPConnection | None, whole: bool) -> None:
        """A connection is not at work any more. One whose answer was read to its end is kept for
        the next request."""
        if connection is None:
            return
        with self._lock:
            self._waiting.discard(connection)
            if whole and not self._closed:
                self._idle.append((time.monotonic(), connection))
                return
        connection.close()

    def _connection(self) -> http.client.HTTPConnection:
        """The way to Telegram, not yet connected: through the proxy that is named for such an
        address by the variables or in the system's settings, and straight where there is none."""
        host, port = self._address.hostname or "", self._address.port
        if self._address.scheme != "https":
            return http.client.HTTPConnection(host, port)
        named = request.getproxies()
        address = named.get("https") or named.get("all") or (named.get("socks") and "socks://")
        if not address or request.proxy_bypass(host):
            return http.client.HTTPSConnection(host, port, context=context())
        proxy = parse.urlsplit(address if "://" in address else f"http://{address}")
        if proxy.scheme != "http" or not proxy.hostname:
            # Whoever set it can want that nobody outside learns the address of this network. So
            # there is no way around it.
            raise OSError(None, "Python cannot speak to the proxy that is set here")
        connection = http.client.HTTPSConnection(proxy.hostname, proxy.port or 80,
                                                 context=context())
        word = ":".join(parse.unquote(part or "") for part in (proxy.username, proxy.password))
        connection.set_tunnel(host, port, headers={} if word == ":" else {
            "Proxy-Authorization": f"Basic {base64.b64encode(word.encode()).decode()}"})
        return connection

    def _words(self, error: Exception, seconds: float) -> str:
        """Why there is no answer, for a person."""
        if isinstance(error, TimeoutError):
            why = f"no answer in {seconds:.0f} seconds"
        elif isinstance(error, ssl.SSLCertVerificationError):
            why = f"its certificate was refused: {error.verify_message}"
        elif isinstance(error, http.client.HTTPException | ValueError):
            why = "the connection was cut"
        else:
            why = getattr(error, "strerror", None) or "the connection was cut"
        return self._masked(f"Telegram cannot be reached: {why}")

    def _masked(self, text: str) -> str:
        """A text without the token. What stands behind its colon is what nobody may know, and that
        is taken out also where the colon is written in another way."""
        for secret in (self._token, self._token.partition(":")[2]):
            text = text.replace(secret, "(token)")
        return text
