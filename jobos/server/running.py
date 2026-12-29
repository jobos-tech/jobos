"""The server that runs on this computer: whether there is one, and how it is asked to end.

A running server says so in `<state>/server.json`: its process, the address it listens on and
when it started. It removes the file when it ends. A server that was killed leaves the file
behind, so the file alone names no server: the process in it must exist, and the address must
answer as a JobOS server does.

`jobos server stop` asks the server over the owner's interface, `POST /v1/owner/stop`, and
then waits for the file to go. A request and not a signal, because Windows has no signal that
one program can send another, and the command is to work the same on every system. The request
carries the owner token of this installation, so a second copy of JobOS on the account, which
has a token of its own, is not ended by it.

The owner token opens every job's recordings, so it is sent only to a listener that has shown
that it holds the token itself (`holds_token`). A program of another account cannot read the
token file, but it can listen where a server that was killed did, and answer as a JobOS server
does when it is asked whether it runs. Whatever of this package sends the owner token asks
here first: `stop`, `jobos server page` and `jobos setup`.
"""

from __future__ import annotations

import argparse
import hmac
import http.client
import json
import os
import secrets
import sys
import time
from pathlib import Path

from jobos import files, paths
from jobos.server import run

STOP_SECONDS = 15
"""How long `jobos server stop` waits for the server to end after it has asked."""

ANSWER_SECONDS = 3.0
"""How long the server has for an answer on this computer before it counts as not running."""


class Refused(Exception):
    """The server was not asked to end, because what answers at its address did not show
    that it holds the owner token, or it answered that it will not end. The text says which,
    in a sentence for the person."""


def add_parser(actions: argparse._SubParsersAction) -> None:
    """Register `jobos server stop` among the server's actions."""
    stop_it = actions.add_parser("stop", help="end the server that runs on this computer")
    stop_it.set_defaults(run=_stop)


def _stop(args: argparse.Namespace) -> int:
    try:
        ended = stop(paths.dirs())
    except Refused as refused:
        print(f"jobos: {refused}", file=sys.stderr)
        return 1
    if ended is None:
        print("No server runs on this computer.")
        return 0
    if not ended:
        print(f"jobos: the server did not end within {STOP_SECONDS} seconds", file=sys.stderr)
        return 1
    print("The server has ended.")
    return 0


def state_file(dirs: paths.Dirs) -> Path:
    return dirs.state / "server.json"


def runs(dirs: paths.Dirs) -> bool | None:
    """Whether the server of this installation runs, for whoever may not take from under it what
    it uses. None where that cannot be told: its file cannot be read, or the process in it is there
    and nothing answers at the address in time as a JobOS server does. That can be a server that has
    no time to answer, and it can be another program, which has the number of one that was killed.
    """
    if find(dirs) is not None:
        return True
    try:
        found = files.read_json(state_file(dirs))
    except OSError:
        return None
    if found is None and not os.path.lexists(state_file(dirs)):
        return False
    pid = found.get("pid") if isinstance(found, dict) else None
    return None if not isinstance(pid, int) or alive(pid) else False


def find(dirs: paths.Dirs) -> dict | None:
    """What the running server of this installation wrote about itself; None when none runs, and
    when one runs that does not answer in `ANSWER_SECONDS` (`runs`)."""
    try:
        found = files.read_json(state_file(dirs))
    except (OSError, ValueError):
        return None
    if not isinstance(found, dict):
        return None
    pid, port = found.get("pid"), found.get("port")
    if not isinstance(pid, int) or not isinstance(port, int) or not alive(pid):
        return None
    connection = http.client.HTTPConnection(reach(found.get("host")), port,
                                            timeout=ANSWER_SECONDS)
    try:
        connection.request("GET", "/v1/health")
        response = connection.getresponse()
        answer = json.loads(response.read())
    except (OSError, http.client.HTTPException, ValueError):
        return None
    finally:
        connection.close()
    healthy = response.status == 200 and isinstance(answer, dict) and answer.get("ok") is True
    return found if healthy else None


def stop(dirs: paths.Dirs) -> bool | None:
    """Ask the running server to end and wait for it, `STOP_SECONDS` at most.

    None when no server runs, True once its state file is gone, False when it is still there
    after the wait. Raises `Refused` when what answers at the server's address does not show
    that it holds the owner token, which is then not sent, and when the server answers that
    it will not end.
    """
    found = find(dirs)
    if found is None:
        return None
    host, token = reach(found.get("host")), run.owner_token(dirs)
    if not holds_token(host, found["port"], token):
        raise Refused(no_proof(host, found["port"]))
    connection = http.client.HTTPConnection(host, found["port"], timeout=ANSWER_SECONDS)
    try:
        connection.request("POST", "/v1/owner/stop",
                           headers={"Authorization": f"Bearer {token}"})
        response = connection.getresponse()
        answer = response.read()
    except (OSError, http.client.HTTPException):
        # The answer and the end race each other, and a server that ended first has done what
        # was asked. Whether it has is read from its file below, as in every other case.
        response = None
    finally:
        connection.close()
    if response is not None and response.status != 200:
        try:
            said = json.loads(answer).get("message")
        except (ValueError, AttributeError):
            said = None
        raise Refused(f"the server at {host}:{found['port']} does not end on this request: "
                      f"{said or f'it answered {response.status}'}")
    deadline = time.monotonic() + STOP_SECONDS
    while state_file(dirs).exists() and time.monotonic() < deadline:
        time.sleep(0.1)
    return not state_file(dirs).exists()


def holds_token(host: str, port: int, token: str) -> bool:
    """Whether what listens at `host` and `port` has shown that it holds `token`, the owner
    token of this installation.

    It is asked `GET /v1/owner/proof` with a nonce that is made here, and has
    `ANSWER_SECONDS` to answer with the HMAC-SHA256, under the token, of the nonce and of
    the address and the port of its end of the connection, as `Service.proof` in
    `jobos.server.app` makes it. No answer, an answer that is no proof and a wrong proof are
    all a no. The question carries no token.

    Address and port are read from the connection once it is made, and are not `host` and
    `port` as they were given: each side signs what it sees of the one connection. A program
    that listens at another address of this computer and passes the question on to the
    server hands back a proof that names the address the server was reached at, which is
    not the one that was reached from here.

    A yes says that the listener holds the token, and so that sending it the token tells it
    nothing new. It does not say that the listener is the server: a program of the owner's
    own account can read the token file, and needs no pretending.
    """
    nonce = secrets.token_hex(16)
    connection = http.client.HTTPConnection(host, port, timeout=ANSWER_SECONDS)
    try:
        connection.connect()
        # The listener's end of this connection, as this end sees it. The server's socket is
        # an IPv4 one, so the server names its end as a dotted address: over a connection of
        # IPv6, where the end reads otherwise, no answer of the server's is the proof. That
        # is intended.
        end = connection.sock.getpeername()[:2]
        connection.request("GET", f"/v1/owner/proof?nonce={nonce}")
        response = connection.getresponse()
        answer = json.loads(response.read())
    except (OSError, http.client.HTTPException, ValueError):
        return False
    finally:
        connection.close()
    given = answer.get("proof") if isinstance(answer, dict) else None
    if response.status != 200 or not isinstance(given, str):
        return False
    expected = hmac.new(token.encode("utf-8"),
                        f"jobos proof\n{nonce}\n{end[0]}\n{end[1]}".encode("utf-8"),
                        "sha256").hexdigest()
    # Bytes, because the comparison takes no text beyond ASCII, and the answer is anybody's.
    return hmac.compare_digest(given.encode("utf-8", "replace"), expected.encode("utf-8"))


def no_proof(host: str, port: int, system: str | None = None) -> str:
    """What a command says when what answers at `host` and `port` did not show that it holds
    the owner token: what was found, that nothing was sent, and what the person does.
    `system` names the system as `sys.platform` does.

    A server that was started before it could answer the question cannot be asked to end,
    since asking takes the token. One that runs in a terminal ends with Ctrl-C there. One
    that starts at login is stopped by `jobos server autostart off` where the system's own
    tool stops what the entry started. On Windows that command asks the server to end as
    `jobos server stop` does, so there such a server ends when the person logs out.
    """
    system = sys.platform if system is None else system
    at_login = ("by logging out and in again" if system == "win32"
                else "with `jobos server autostart off` and `jobos server autostart on`")
    return (f"what answers at {host}:{port} did not show that it holds this installation's "
            "owner token, so nothing was sent to it. Another program may be using the port. "
            "Or it is a JobOS server that was started before JobOS was upgraded or before "
            "the token file was replaced: `jobos server stop` cannot end such a server, "
            "because that takes the token. End it with Ctrl-C in the terminal it runs in and "
            "start it again with `jobos server run`, or, if it starts at login, "
            f"{at_login}.")


def reach(host: object) -> str:
    """The address at which a program on this computer reaches a listener bound to `host`.

    A listener on every address has no address of its own. Loopback is the one to take: the
    owner's interface is served there and nowhere else.
    """
    if host == "::":
        return "::1"
    return str(host) if host and host != "0.0.0.0" else "127.0.0.1"


def alive(pid: int) -> bool:
    """Whether a process with this number exists."""
    if sys.platform == "win32":
        # Not `os.kill`: Windows has no signal that only asks, and ends the process instead.
        from ctypes import byref, c_int, c_uint32, c_void_p

        from jobos.client.recorder.windows import function, last_error

        # 0x1000 is PROCESS_QUERY_LIMITED_INFORMATION.
        process = function("kernel32", "OpenProcess", c_void_p, c_uint32, c_int, c_uint32)(
            0x1000, 0, pid)
        if not process:
            return last_error() == 5        # ERROR_ACCESS_DENIED: it is another account's
        try:
            code = c_uint32()
            asked = function("kernel32", "GetExitCodeProcess", c_int, c_void_p, c_void_p)(
                process, byref(code))
            # A process that has ended keeps its number for as long as a handle to it is open.
            return bool(asked) and code.value == 259        # STILL_ACTIVE
        finally:
            function("kernel32", "CloseHandle", c_int, c_void_p)(process)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True         # it exists, and belongs to another account
    return True
