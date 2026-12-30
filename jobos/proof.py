"""Whether what listens at an address of this computer is the JobOS server of this home.

The server listens at a port that any account of the computer can take while it does not run. So
before something secret goes there, the listener has to show that it holds the owner token, which
no other account can read. It is asked `GET /v1/owner/proof` with a nonce, and `Service.proof` in
`jobos.server.app` says what the right answer is.

The commands of the server ask it before they send the owner token (`jobos.server.running`). The
recorder's side asks it before it sends the token of its pairing or a recording
(`jobos.client.api`), with the owner token that `of_pairing` finds. That finds one only where the
pairing is with the server of this home. A server on another computer cannot be asked in this way:
nobody here holds its owner token.
"""

from __future__ import annotations

import contextlib
import errno
import hmac
import http.client
import ipaddress
import json
import os
import secrets
import sqlite3
from typing import Callable

from jobos import paths

ANSWER_BYTES = 65536
"""How much of an answer is read. The right one has fewer than a hundred bytes, and the listener can
be anybody."""

Own = Callable[[], str | None]
"""Says the owner token with which a server has to show itself, None where it is not the server of
this home. It is asked anew for every connection: the token file can be replaced, and the server
started again, while the recorder runs."""


def shown(connection: http.client.HTTPConnection, token: str) -> bool:
    """Whether what listens at the other end of the open `connection` shows that it holds the owner
    token `token`. The question carries no token, and an answer that is no proof is a no. Raises
    what the connection raises where there is no answer.

    The proof is the HMAC-SHA256, under the token, of a nonce that is made here and of the address
    and the port of the listener's end of this connection, as it is seen from here. Each side signs
    what it sees of the one connection. So a program that listens at another address of this
    computer and passes the question on to the server hands back a proof that names the address at
    which the server was reached, which is not the one that was reached from here. The server's
    socket is an IPv4 one, and over IPv6 no answer of it is the proof. That is intended.

    A yes says that the listener holds the token. A program of the owner's own account can read the
    token file, and needs no pretending."""
    nonce = secrets.token_hex(16)
    address, port = connection.sock.getpeername()[:2]
    connection.request("GET", f"/v1/owner/proof?nonce={nonce}")
    response = connection.getresponse()
    try:
        answer = json.loads(response.read(ANSWER_BYTES))
    except (ValueError, RecursionError):
        return False
    given = answer.get("proof") if isinstance(answer, dict) else None
    if response.status != 200 or not isinstance(given, str):
        return False
    expected = hmac.new(token.encode("utf-8"),
                        f"jobos proof\n{nonce}\n{address}\n{port}".encode("utf-8"),
                        "sha256").hexdigest()
    # Bytes, because the comparison takes no text beyond ASCII, and the answer is anybody's.
    return hmac.compare_digest(given.encode("utf-8", "replace"), expected.encode("utf-8"))


def is_here(connection: http.client.HTTPConnection) -> bool:
    """Whether the listener at the other end of the open `connection` is on this computer: at a
    loopback address, or at an address that this end of the connection has as well."""
    there, here = connection.sock.getpeername()[0], connection.sock.getsockname()[0]
    # An address of IPv6 can have the name of its interface behind it.
    return there == here or ipaddress.ip_address(there.partition("%")[0]).is_loopback


def of_pairing(dirs: paths.Dirs, client: str) -> Own:
    """For the server of the pairing `client`.

    The records of this home say whether it is the server of this home. The token file alone does
    not: whoever has tried a server on this computer still has one, also when recordings go through
    a tunnel to a server on another computer by now."""
    return lambda: _asked(dirs, "SELECT 1 FROM clients WHERE id = ?", client)


def of_code(dirs: paths.Dirs, code: str) -> Own:
    """For the server that has made the pairing code `code`, for a computer that is not paired
    yet."""
    from jobos.server.store import digest, normal_code      # the recorder has no use for them

    return lambda: _asked(dirs, "SELECT 1 FROM pairings WHERE code_hash = ?",
                          digest(normal_code(code)))


def _asked(dirs: paths.Dirs, question: str, value: str) -> str | None:
    """The owner token of this home where its records answer the question with a row, and also where
    they are there and cannot be asked: then nothing goes to a listener that does not show itself.
    None where there are no records or no such row.

    Raises an `OSError` where the token cannot be read. That is so as well where there is none: its
    server makes one when it starts, and until then nobody can show that it is that server."""
    records = dirs.data / "server.db"
    try:
        os.lstat(records)       # SQLite would make the file
    except FileNotFoundError:
        return None
    with contextlib.suppress(sqlite3.Error), contextlib.closing(sqlite3.connect(records)) as db:
        if not db.execute(question, (value,)).fetchone():
            return None
    path = dirs.config / "owner-token"
    if not (token := path.read_text(encoding="utf-8").strip()):
        raise FileNotFoundError(errno.ENOENT, "it holds no token", str(path))
    return token
