"""The client's side of the server's HTTP interface."""

from __future__ import annotations

import http.client
import json
import socket
import sys
from typing import Any
from urllib.parse import urlsplit

import jobos


class Unreachable(Exception):
    """The server did not answer. Nothing is wrong with the request; it can be tried again."""


class Refused(Exception):
    """The server answered that it will not do this. `error` is its stable word for why."""

    def __init__(self, status: int, body: dict):
        super().__init__(body.get("message") or f"the server answered {status}")
        self.status = status
        self.error = str(body.get("error", ""))
        self.received = body.get("received")


def system_name(platform: str | None = None) -> str:
    platform = sys.platform if platform is None else platform
    return {"win32": "windows", "darwin": "macos"}.get(platform, "linux")


class Api:
    """One server, reached over one connection that is opened when needed and reused."""

    def __init__(self, server: str, token: str | None = None, timeout: float = 30.0):
        url = urlsplit(server)
        if url.scheme not in ("http", "https") or not url.hostname:
            raise ValueError(f"a server's address is http://HOST:PORT or https://HOST, "
                             f"not {server!r}")
        self.server = server.rstrip("/")
        self.token = token
        self.timeout = timeout
        self._secure = url.scheme == "https"
        self._host = url.hostname
        self._port = url.port
        self._prefix = url.path.rstrip("/")
        self._connection: http.client.HTTPConnection | None = None

    def close(self) -> None:
        if self._connection is not None:
            self._connection.close()
            self._connection = None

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

        `ended`, here and with a piece, is when the file was last written, in whole seconds
        since 1970. The server keeps it as the end of the recording. It goes with every
        request, because any of them may be the one that completes the segment.
        """
        return self._ask("PUT", f"/v1/segments/{name}", b"", _delivery(
            f"bytes */{total}", sha256, ended))

    def upload_piece(self, name: str, sha256: str, total: int, first: int, data: bytes,
                     ended: int | None = None) -> dict:
        return self._ask("PUT", f"/v1/segments/{name}", data, _delivery(
            f"bytes {first}-{first + len(data) - 1}/{total}", sha256, ended))

    # Transport

    def _ask(self, method: str, path: str, body: Any = None,
             headers: dict[str, str] | None = None) -> dict:
        headers = dict(headers or {})
        if isinstance(body, dict):
            body = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        # A connection the server closed while it was idle fails on its next use. One more try
        # on a new connection tells that apart from a server that is not there. Sending a piece
        # twice is harmless: the server refuses the second and says where the upload stands.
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
            raise Unreachable(f"{self.server} did not answer as a JobOS server (HTTP {status})")
        if status >= 400:
            raise Refused(status, answer)
        return answer

    def _send(self, method: str, path: str, body: bytes | None,
              headers: dict[str, str]) -> tuple[int, bytes]:
        if self._connection is None:
            kind = http.client.HTTPSConnection if self._secure else http.client.HTTPConnection
            self._connection = kind(self._host, self._port, timeout=self.timeout)
        connection = self._connection
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        data = response.read()
        if response.will_close:
            self.close()
        return response.status, data


def _delivery(content_range: str, sha256: str, ended: int | None) -> dict[str, str]:
    """The headers of one request of a segment's delivery."""
    headers = {"Content-Range": content_range, "X-JobOS-SHA256": sha256}
    if ended is not None:
        headers["X-JobOS-Ended"] = str(int(ended))
    return headers


def computer_name() -> str:
    """The name this computer is shown under on the server, unless the person gives another."""
    return socket.gethostname().split(".")[0] or "computer"
