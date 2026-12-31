"""The client's side of the server's HTTP interface."""

from __future__ import annotations

import http.client
import json
import socket
import sys
from typing import Any, Callable
from urllib.parse import quote, urlsplit

import jobos
from jobos import network, paths, proof
from jobos.client import pairing


class Unreachable(Exception):
    """The server did not answer. Nothing is wrong with the request; it can be tried again."""


class Elsewhere(Unreachable):
    """Something answered that is no JobOS server, such as a proxy that stands in front of one and
    does not pass this request on."""


class Stranger(Unreachable):
    """What listens at the address of this computer's own server has not shown that it is that
    server. It was sent nothing."""


class Refused(Exception):
    """The server answered that it will not do this. `error` is its stable word for why."""

    def __init__(self, status: int, body: dict):
        super().__init__(body.get("message") or f"the server answered {status}")
        self.status = status
        self.error = str(body.get("error", ""))
        self.received = body.get("received")


LEAVE_SECONDS = 5.0
"""How long a computer that ends its pairing waits for its server to take note. It leaves
whatever the answer, so it does not wait long for one."""

PASS_BYTES = 4 * 1024 ** 2
"""The most bytes that the server takes as the delivery of one pass of a reader, counted as
`encoded` writes it."""

FRONT_STRETCHES, FRONT_BYTES = 200, 256 * 1024
"""The most stretches of the log of the windows that the server takes in one request, and the most
bytes that such a request has, counted as `encoded` writes it."""

TOLD, NOT_TOLD, NOT_KNOWN = "told", "not told", "not known"
"""What became of telling a server that a pairing has ended, as `Api.leave` answers it."""


def system_name(platform: str | None = None) -> str:
    platform = sys.platform if platform is None else platform
    return {"win32": "windows", "darwin": "macos"}.get(platform, "linux")


def encoded(body: dict) -> bytes:
    """The body of a request as it is sent."""
    return json.dumps(body).encode("utf-8")


class Api:
    """One server, reached over one connection that is opened when needed and reused.

    Where that is the server of this home, `own` says its owner token (`proof.Own`). What listens at
    an address of this computer then has to show that it holds the token, once over each connection
    and before anything else goes there. While the server does not run, any account of the computer
    can listen in its place, and would be given the token of the pairing and every recording. So
    whoever sends the token of a pairing makes one of these with `of`.
    """

    def __init__(self, server: str, token: str | None = None, timeout: float = 30.0, *,
                 own: proof.Own | None = None):
        url = urlsplit(server)
        if url.scheme not in ("http", "https") or not url.hostname:
            raise ValueError(f"a server's address is http://HOST:PORT or https://HOST, "
                             f"not {server!r}")
        self.server = server.rstrip("/")
        self.token = token
        self.own = own
        self.timeout = timeout
        self._secure = url.scheme == "https"
        self._address = url.netloc.rpartition("@")[2]
        self._host = url.hostname
        self._port = url.port
        self._prefix = url.path.rstrip("/")
        self._connection: http.client.HTTPConnection | None = None
        self.last_call: Callable[[], dict | None] = lambda: None
        """Says what this computer knows of its last call (`run.last_call`). Every request of a
        delivery takes that along, so that the server knows of the end of a call with its last
        words and not only with the next report."""

    @classmethod
    def of(cls, dirs: paths.Dirs, known: pairing.Pairing, timeout: float = 30.0) -> Api:
        """The server of the pairing `known`."""
        return cls(known.server, known.token, timeout, own=proof.of_pairing(dirs, known.client))

    def close(self) -> None:
        if self._connection is not None:
            self._connection.close()
            self._connection = None

    @classmethod
    def leave(cls, server: str, token: str, timeout: float | None = None, *,
              own: proof.Own | None = None) -> str:
        """Tell `server` that the computer with `token` ends its pairing. Returns what became
        of that:

        `TOLD`       the server took note, or it answers that the pairing has ended already
        `NOT_KNOWN`  the server answers that it does not know the token, so it holds no
                     pairing that this would end and lists no computer for it
        `NOT_TOLD`   the server could not be told: it did not answer within `timeout`
                     (default `LEAVE_SECONDS`), it refused for another reason, as a server
                     does that is too old to know the request, or `server` is no address

        Nothing is raised: a computer leaves whether or not its server can be told.
        """
        try:
            api = cls(server, token, LEAVE_SECONDS if timeout is None else timeout, own=own)
        except ValueError:
            return NOT_TOLD
        try:
            api._ask("POST", "/v1/leave", {})
        except Refused as refused:
            if refused.status == 410:
                return TOLD
            return NOT_KNOWN if refused.status == 401 else NOT_TOLD
        except Exception:
            # A server that is away, and whatever else goes wrong on the way to it: a name
            # that cannot be looked up fails before any connection is tried.
            return NOT_TOLD
        finally:
            api.close()
        return TOLD

    # Requests

    def health(self) -> dict:
        return self._ask("GET", "/v1/health")

    def pair(self, code: str, name: str) -> dict:
        return self._ask("POST", "/v1/pair", {"code": code, "name": name,
                                              "system": system_name(),
                                              "version": jobos.__version__})

    def status(self, report: dict) -> dict:
        return self._ask("POST", "/v1/status", report)

    def upload_stands(self, name: str, sha256: str, total: int,
                      ended: int | None = None) -> dict:
        """Where the upload of this segment stands: `{"complete": ..., "received": ...}`.

        `ended`, here and with a piece, is when the recording in the file ended, in whole
        seconds since 1970. The server keeps it as the end of the recording. It goes with every
        request, because any of them may be the one that completes the segment.
        """
        return self._ask("PUT", f"/v1/segments/{name}", b"", _delivery(
            f"bytes */{total}", sha256, ended, self.last_call()))

    def upload_piece(self, name: str, sha256: str, total: int, first: int, data: bytes,
                     ended: int | None = None) -> dict:
        return self._ask("PUT", f"/v1/segments/{name}", data, _delivery(
            f"bytes {first}-{first + len(data) - 1}/{total}", sha256, ended, self.last_call()))

    def delete(self, identifier: str, first: int, last: int) -> dict:
        """Have the server delete what this computer delivered from the second `first` up to and
        not including `last`, in seconds since 1970. The answer counts what was removed.

        `identifier`, 32 hexadecimal digits, is the request's own. A request that is made again
        under it gets the first one's answer and deletes nothing more.
        """
        return self._ask("POST", "/v1/delete", {"id": identifier, "from": first, "to": last})

    def would_delete(self, first: int, last: int) -> dict:
        """What `delete` would remove of that stretch, and what the server would keep of it. Nothing
        is deleted. The server of an older JobOS does not know `dry` and refuses it as a
        `bad_request`. The request has no identifier, without which no server deletes."""
        return self._ask("POST", "/v1/delete", {"from": first, "to": last, "dry": True})

    def front(self, stretches: list[dict]) -> list[int]:
        """Deliver stretches of the log of the windows (`jobos.client.front_log.entry`). Returns the
        places, counted from 0, of those that the server cannot read. It has taken all others."""
        answer = self._ask("POST", "/v1/front", {"stretches": stretches})
        damaged = answer.get("damaged", [])
        if type(answer.get("taken")) is not int or not isinstance(damaged, list):
            raise Elsewhere(f"{self.server} did not answer as a server that has taken the log of "
                            "the windows")
        return damaged

    def reader_plan(self, source: str) -> dict:
        """What the server knows of the person's chats in the application `source`, for the
        pass of a reader that is about to read them."""
        return self._ask("GET", f"/v1/reader/plan?source={quote(source, safe='')}")

    def reader_pass(self, delivery: dict) -> dict:
        """Deliver what one pass of a reader read. The answer says how many tasks that filed
        and how many it closed: `{"ok": True, "filed": ..., "closed": ...}`. A delivery of
        more than `PASS_BYTES` is refused."""
        return self._ask("POST", "/v1/reader/pass", delivery)

    # Transport

    def _ask(self, method: str, path: str, body: Any = None,
             headers: dict[str, str] | None = None) -> dict:
        headers = dict(headers or {})
        if isinstance(body, dict):
            body = encoded(body)
            headers["Content-Type"] = "application/json"
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        # A connection the server closed while it was idle fails on its next use. One more try
        # on a new connection tells that apart from a server that is not there. Sending a piece
        # twice is harmless: the server refuses the second and says where the upload stands.
        # So is the delivery of a reader's pass: the second files nothing. And a deletion that
        # is asked for twice is known by its identifier.
        for attempt in (1, 2):
            reused = self._connection is not None
            try:
                status, data = self._send(method, self._prefix + path, body, headers)
                break
            except (OSError, http.client.HTTPException) as error:
                self.close()
                if not reused or attempt == 2:
                    raise Unreachable(f"{self.server} did not answer: {error}") from error
        try:
            answer = json.loads(data)
        except ValueError:
            answer = None
        if not isinstance(answer, dict):
            raise Elsewhere(f"{self.server} did not answer as a JobOS server (HTTP {status})")
        if status >= 400:
            raise Refused(status, answer)
        return answer

    def _send(self, method: str, path: str, body: bytes | None,
              headers: dict[str, str]) -> tuple[int, bytes]:
        if self._connection is None and self._secure:
            # A certificate shows whose server it is.
            self._connection = network.standing(
                lambda: http.client.HTTPSConnection(self._host, self._port, timeout=self.timeout,
                                                    context=network.context()),
                self._address, self.timeout, straight=True)
        elif self._connection is None:
            connection = http.client.HTTPConnection(self._host, self._port, timeout=self.timeout)
            token = None if self.own is None else self.own()
            if token is not None:
                self._shows_itself(connection, token)
            self._connection = connection
        connection = self._connection
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        data = response.read()
        if response.will_close:
            self.close()
        return response.status, data

    def _shows_itself(self, connection: http.client.HTTPConnection, token: str) -> None:
        """Open a connection and have the listener show that it is the server of this home, which
        holds the owner token `token`. Raises `Stranger` where it answers and does not. A listener
        on another computer is not asked.

        The connection is not opened anew by itself after that, because somebody else could have
        the address by then."""
        try:
            connection.connect()
            connection.auto_open = 0
            if proof.is_here(connection) and not self._is_shown(connection, token):
                raise Stranger(f"what answers at {self.server} did not show that it is the JobOS "
                               "server of this computer, so nothing was sent to it")
        except BaseException:
            connection.close()
            raise

    @staticmethod
    def _is_shown(connection: http.client.HTTPConnection, token: str) -> bool:
        try:
            return proof.shown(connection, token)
        except ConnectionError:
            raise       # it closed the connection without a word, as a server does that ends
        except http.client.HTTPException:
            return False


def _delivery(content_range: str, sha256: str, ended: int | None,
              call: dict | None) -> dict[str, str]:
    """The headers of one request of a segment's delivery."""
    headers = {"Content-Range": content_range, "X-JobOS-SHA256": sha256}
    if ended is not None:
        headers["X-JobOS-Ended"] = str(int(ended))
    if call is not None:
        headers["X-JobOS-Call"] = json.dumps(call)
    return headers


def computer_name() -> str:
    """The name this computer is shown under on the server, unless the person gives another."""
    return socket.gethostname().split(".")[0] or "computer"
