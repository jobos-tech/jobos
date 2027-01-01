"""What runs when the model calls a tool.

A handler takes the plugin's settings and the tool's arguments and returns JSON text. It never
raises: where it does not give what was asked for, it says why in an `error` the agent can pass
on, with what to do about it where that is known. `failed` stands beside the `error` where
JobOS could not do its work, and not where the answer is no (`Failed` and `No`).

Times in arguments and answers are written as `2026-03-14T10:17:30`, by the clock that each answer
with a time names in `clock`: that of the job, where a person has set its time zone, and this
computer's own otherwise (`clock_of`). A time that comes twice, because the clock was put back, has
its offset from UTC behind it. The exact moment of a picture has its thousandths behind the second,
`2026-03-14T10:17:30.204`.
"""

from __future__ import annotations

import contextlib
import hmac
import http.client
import ipaddress
import json
import os
import re
import secrets
import stat
import tempfile
import threading
import time
from datetime import date, timedelta
from pathlib import Path
from typing import NamedTuple
from urllib.parse import quote, urlencode, urlsplit

from .clock import Clock, Twice, given

TIMEOUT = 45
"""Seconds to wait for the server. Cutting a picture out of a recording can take half a
minute on a slow disk."""

NEWEST_DAYS = 2
"""How far back the newest recording is looked for when no moment is given."""

KEEP_SECONDS = 24 * 3600
"""How long a picture stays in the directory for pictures before a later call removes it."""

ASK_AGAIN_SECONDS = 60
"""For how long the server is not asked again what was deleted of a job."""

PERIOD, LATE_SECONDS = 300, 10
"""A recording ends with its period, at a multiple of `PERIOD` seconds since 1970, or up to
`LATE_SECONDS` later, once that of the next period has begun. Both numbers are those of
`jobos.ring`, which this directory cannot import where Hermes has it."""

LATELY = 15 * 60
"""How many seconds back a question is one about the last minutes. What was recorded then can be on
its way still: a recording ends with its period, is then sent, and is read when its turn comes."""

WAIT = 30
"""For how many seconds the server may wait until what was recorded up to now is there. It waits no
longer, whatever it is asked (`jobos.server.present`)."""

FOR_A_PICTURE, FOR_THE_WORDS = "picture", "words"
"""What it is to wait for."""

OPENS = "page_opens"
"""The server's word for it that a sign-in of its page can stand on the screen. Until the browser
has used that, for two minutes at the most, it gives nothing of the screen as it is now."""

BEFORE_THE_END = (2, 10)
"""How many seconds before the end of the newest recording its last picture is looked for. A
recorder writes a picture each second at the least, and its file is closed some time after the last
one."""

OF_NOW = 10
"""How many seconds the end of the newest recording may lie back for its last picture to be shown
without a word about that. A question within a minute of another has the recording of that one."""

SILENT_SECONDS = 180
"""A paired computer reports once a minute. What one said longer ago than this is no longer
known to be so: it is off, asleep or offline, or JobOS does not run there."""


class Failed(Exception):
    """JobOS could not do its work: no server is found or it does not answer, it refuses the
    token or fails itself, or a setting is missing or cannot be used. The text is for the
    person; `more` adds fields.

    An agent can count a failure against all of these tools together, and use none of them
    for a while after a few in a row. So whatever is not a failure is raised as a `No`.
    """

    def __init__(self, message: str, **more):
        super().__init__(message)
        self.more = more


class Away(Failed):
    """No server answers. It can be there again in a moment: an update starts it anew."""


class No(Failed):
    """JobOS did its work and the answer is no: what was asked for is not there, or an
    argument cannot be read. Another question can have another answer at once."""


def as_text(answer: dict) -> str:
    """An answer as the agent reads it, in JSON whose letters stand as they are. Written in ASCII,
    each letter of another script takes six characters, and the words of a screen that has them
    would fill six times the room. Half of a surrogate pair is no character, and what the agent
    sends on could not hold it: it becomes a question mark."""
    return json.dumps(answer, ensure_ascii=False).encode("utf-8", "replace").decode("utf-8")


def answering(handler):
    """A handler that returns JSON text whatever happens in `handler`."""

    def handle(settings: dict, args: dict) -> str:
        try:
            return as_text(handler(settings, args))
        except No as no:
            return as_text({"error": str(no), **no.more})
        except Failed as failed:
            return as_text({"error": str(failed), **failed.more, "failed": True})
        except Exception as error:      # a tool must not raise into the agent
            return as_text({"error": f"{type(error).__name__}: {error}", "failed": True})

    return handle


def dated(handler):
    """A handler whose every answer says which day it is, in `today`, and by whose clock. `handler`
    is given the server and that clock, by which a `day` that is left out is the same day.

    A model knows the date on which its conversation began, and a conversation can be older than
    the day.
    """

    def handle(settings: dict, args: dict) -> dict:
        server = server_of(settings)
        clock = clock_of(server)
        said = {"today": clock.today().isoformat(), "clock": clock.said}
        try:
            return said | handler(server, clock, args)
        except No as no:
            no.more |= said
            raise

    return handle


STOPPED = ("The JobOS server on this computer does not run, and `jobos server autostart on` starts "
           "it: tell the person both. `jobos server run` starts it for as long as that terminal is "
           "open.")
"""What a tool says where no server runs. What the person needs comes first, and the agent is
asked to pass it on: from a sentence that ended with the commands a model told the person that the
server does not run, and neither command. The first command is right as well where the server has
started at login so far. The other one would start it in a terminal there, and it would end with
that."""


def _job_set(mcp: bool) -> str:
    """Where the person sets an agent's job, as the end of a sentence that asks them to. Where
    `jobos mcp` serves the tools the agent has no settings of the plugin, and Hermes's command
    for those would change nothing."""
    return ("in its entry for the MCP server, which `jobos mcp JOB` prints in a terminal." if mcp
            else "with: hermes plugins config jobos")


def _rest_set(mcp: bool) -> str:
    """Where another setting than the job is from, as a sentence about it."""
    return ("`jobos mcp JOB` takes it from the JobOS that this agent's entry for the MCP server "
            "names." if mcp else "`jobos hermes install` sets it.")


class Server:
    """The JobOS server on this computer, asked as the owner, for one job.

    The owner token lets its holder ask the server for anything, and the settings are text
    that can be wrong, out of date or changed. So the token goes to a loopback address only,
    and only over a connection on which the listener has shown that it holds the token itself
    (`_connected`). Another program may listen by now where the server did, and one of another
    account, which cannot read the token file, would otherwise be sent the token. Where nothing
    answers at the address, that is told before the token is so much as read.

    What is not shown is that the listener is the server. A program of the owner's own
    account can read the token file as this does, and needs no pretending.
    """

    ANSWER_SECONDS = 3
    """How long a listener has to show that it holds the token, and the server to say what was
    deleted. A server on this computer answers both at once."""

    def __init__(self, settings: dict):
        self.job = self._job(settings)
        self.mcp = bool(settings.get("mcp"))
        self.daily = settings.get("writer") == "pass"       # whether the daily pass is asking
        self.agent = str(settings.get("agent") or "")[:NAME_CHARACTERS]
        state_file = str(settings.get("state_file") or "").strip()
        if state_file:
            # A running server says where it listens in this file, which it writes when it
            # starts and removes when it ends. The setting `server` holds what the server's
            # settings named when the agent was set up, and is not read.
            absent = Away(f"{STOPPED} This is according to {state_file}.")
            found = self._written(state_file)
            if found is None:
                raise absent
            self.host, self.port = found
            if self.host in ("", "0.0.0.0", "::"):
                self.host = "127.0.0.1"     # a listener on every address has none of its own
            elif not self._loopback(self.host):
                raise Failed(f"According to {state_file} the JobOS server listens on "
                             f"{self.host}, which is not a loopback address, so the JobOS "
                             "tools sent nothing: they ask the server on this computer only. "
                             "A server that listens on 127.0.0.1 or on 0.0.0.0 can be asked; "
                             "its setting is `listen`.")
            host = f"[{self.host}]" if ":" in self.host else self.host
            self.address = f"http://{host}:{self.port}"
        else:
            # An agent that was set up before there was a `state_file`.
            self.address = str(settings.get("server") or "").strip().rstrip("/")
            url = urlsplit(self.address)
            try:
                self.host, self.port = url.hostname, url.port or 80
            except ValueError:      # a port that is no number
                self.host = None
            if url.scheme != "http" or not self.host:
                raise Failed(f"The setting `server` is {self.address!r}, which is not an "
                             "address like http://127.0.0.1:8760.")
            if not self._loopback(self.host):
                raise Failed(f"The setting `server` is {self.address!r}, whose host is not a "
                             "loopback address. The JobOS tools ask the server on this "
                             "computer only, at an address like http://127.0.0.1:8760, and "
                             f"sent nothing. {_rest_set(self.mcp)}")
        if self.host == "localhost":
            # What the name stands for is the system's to say, and the server listens on
            # IPv4. `self.address` keeps the name, for the sentences that show it.
            self.host = "127.0.0.1"
        self.token_file = str(settings.get("token_file") or "").strip()
        try:
            self._connected().close()       # so every tool says first where there is no server
        except OSError as error:
            if state_file:
                raise absent from None
            raise Away(f"{STOPPED} Nothing answers at {self.address} ({error}).") from None

    @staticmethod
    def _job(settings: dict) -> str:
        """The job's short name, from what the setting `job` holds.

        Hermes stores a value that reads as a number or a switch as one, so `jobos hermes
        install` writes a short name such as `007` or `off` in double quotes, and Hermes
        keeps that text with its quotes. One pair of double quotes around the name is
        therefore taken off. A setting that holds a number or a switch was stored that way
        after all, and which name it was cannot be told from it: it is refused, with the
        command that writes the name so that it stays text.
        """
        written, mcp = settings.get("job"), bool(settings.get("mcp"))
        if written is None:
            written = ""
        if not isinstance(written, str):
            raise Failed("The setting `job` is not text" + (
                f". Set this agent's job {_job_set(mcp)}" if mcp else
                ": Hermes kept the job's short name as a number or as a switch. `jobos hermes "
                "install JOB` writes the name so that it stays text."))
        job = written.strip()
        if len(job) >= 2 and job[0] == job[-1] == '"':
            job = job[1:-1]
        if not job:
            raise Failed(f"This agent has no job set. Set one {_job_set(mcp)}")
        return job

    @staticmethod
    def _held(token_file: str, mcp: bool) -> str:
        """The owner token that the file `token_file` holds.

        The server makes its token with `secrets.token_urlsafe` and writes it as the one
        line of its file. So one line of 20 to 200 letters, digits, hyphens and underscores
        is taken for a token, without the white space around it, and nothing else is. The
        setting can name any file. What another file holds is sent to nobody as a token,
        and the sentence about it quotes none of it: what a tool answers goes to the model
        and to whoever reads on.
        """
        try:
            held = Path(token_file).expanduser().read_bytes().strip()
        except OSError as error:
            raise Failed(f"The owner token cannot be read from {token_file}: {error}") from None
        if not re.fullmatch(rb"[A-Za-z0-9_-]{20,200}", held):
            raise Failed(f"The file {token_file} does not hold an owner token. The setting "
                         "`token_file` names the file that holds the owner token of the "
                         f"JobOS server on this computer, and {_rest_set(mcp)}")
        return held.decode("ascii")

    @staticmethod
    def _loopback(host: str) -> bool:
        """Whether `host` names this computer and no other: the name `localhost`, `::1`, or
        an address in 127.0.0.0/8. Another way of writing one of these is not taken. What
        `localhost` stands for is the system's to say, so the name is never looked up: the
        connection for it is made to 127.0.0.1."""
        if host == "localhost":
            return True
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            return False
        return (address == ipaddress.ip_address("::1")
                or address in ipaddress.ip_network("127.0.0.0/8"))

    @staticmethod
    def _written(state_file: str) -> tuple[str, int] | None:
        """The host and the port a running server wrote into its state file. None when the
        file is not there or is not what a server writes, or when the process it names does
        not exist: a server that was killed leaves its file behind."""
        try:
            found = json.loads(Path(state_file).expanduser().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(found, dict):
            return None
        pid, port, host = found.get("pid"), found.get("port"), found.get("host")
        if host is None:
            host = ""
        # `type`, because JSON's `true` is a whole number to `isinstance`.
        if (type(pid) is not int or pid <= 0 or type(port) is not int
                or not 0 < port < 65536 or not isinstance(host, str)):
            return None
        return (host, port) if Server._exists(pid) else None

    @staticmethod
    def _exists(pid: int) -> bool:
        """Whether a process with this number exists. One of which the system does not say counts
        as existing, and the listener's own answer has to tell. A chat that begins waits for that
        on Windows, which tries a port where nothing listens for two seconds."""
        if os.name == "nt":
            return Server._exists_on_windows(pid)
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except OSError:
            return True         # it exists, and belongs to another account
        return True

    @staticmethod
    def _exists_on_windows(pid: int) -> bool:
        """`_exists` for Windows, where `os.kill` would end the process instead of asking."""
        import ctypes
        from ctypes import byref, c_int, c_uint32, c_void_p

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = c_void_p
        kernel.OpenProcess.argtypes = c_uint32, c_int, c_uint32
        kernel.GetExitCodeProcess.argtypes = c_void_p, c_void_p
        kernel.CloseHandle.argtypes = (c_void_p,)
        process = kernel.OpenProcess(0x1000, False, pid)        # PROCESS_QUERY_LIMITED_INFORMATION
        if not process:
            return ctypes.get_last_error() != 87        # ERROR_INVALID_PARAMETER: there is none
        try:
            status = c_uint32()
            # One that has ended keeps its number for as long as somebody holds it open.
            # 259 is STILL_ACTIVE.
            return not kernel.GetExitCodeProcess(process, byref(status)) or status.value == 259
        finally:
            kernel.CloseHandle(process)

    def _connected(self) -> http.client.HTTPConnection:
        """An open connection to the listener at the address, over which it has shown that it holds
        the token of the token file. Raises `OSError` where nothing answers, and `Failed` where
        what answers has not shown it or there is no token.

        Each connection is asked anew: the server can have ended since the last one, and another
        program can have its port. So this one is not opened anew by itself either. Where the
        listener has closed it, a request raises `http.client.NotConnected`.
        """
        nonce = secrets.token_hex(16)
        connection = http.client.HTTPConnection(self.host, self.port,
                                                timeout=self.ANSWER_SECONDS)
        try:
            connection.connect()
            connection.auto_open = 0
            shown, end = self._shown(connection, nonce)
            if not self.token_file:
                raise Failed(f"The setting `token_file` is empty. {_rest_set(self.mcp)}")
            self.token = self._held(self.token_file, self.mcp)
            # What a holder of the token answers for this nonce over this connection: `end` is
            # the address and the port of the listener's end of it.
            expected = hmac.new(self.token.encode("utf-8"),
                                f"jobos proof\n{nonce}\n{end[0]}\n{end[1]}".encode("utf-8"),
                                "sha256").hexdigest()
            # Bytes, because the comparison takes no text beyond ASCII, and the answer is
            # anybody's.
            if shown is None or not hmac.compare_digest(shown.encode("utf-8", "replace"),
                                                        expected.encode("utf-8")):
                raise Failed(self._unshown(self.address, self.token_file, os.name == "nt"))
        except BaseException:
            connection.close()
            raise
        return connection

    @staticmethod
    def _shown(connection: http.client.HTTPConnection,
               nonce: str) -> tuple[str | None, tuple[str, int]]:
        """What the listener at the other end of the open `connection` gives as its proof that
        it holds the owner token, and the address and the port of that end. It is asked `GET
        /v1/owner/proof` with `nonce`, without the token, and the token is sent only after
        this. The proof is None when it answers anything but one. Raises `OSError` where
        nothing answers.

        The proof is the HMAC-SHA256, with the owner token as its key, of the nonce and of
        that address and port, and `_connected` holds it against the token of the token file.
        The two are read from the connection once it is made, and are not the host and the
        port of the settings: each side signs what it sees of the one connection. A program
        that listens at another address of this computer and passes the question on to the
        server hands back a proof that names the address the server was reached at, which
        is not the one that was reached from here.

        A right proof says that the listener holds the token, so that sending it the token
        tells it nothing new. It does not say that the listener is the server the token
        belongs to: a program of the owner's own account can read the token file, answers
        as the server would, and needs no pretending.
        """
        # The listener's end of this connection, as this end sees it. The server's socket is an
        # IPv4 one, so the server names its end as a dotted address: over a connection of IPv6,
        # where the end reads otherwise, no answer of the server's is the proof. That is intended.
        end = connection.sock.getpeername()[:2]
        try:
            connection.request("GET", f"/v1/owner/proof?nonce={nonce}")
            response = connection.getresponse()
            answer = json.loads(response.read())
        except OSError:
            raise       # nothing answered, also where the connection was closed on the question
        except (http.client.HTTPException, ValueError):
            return None, end        # it answered, and not as a JobOS server does
        given = answer.get("proof") if isinstance(answer, dict) else None
        return (given if response.status == 200 and isinstance(given, str) else None), end

    @staticmethod
    def _unshown(address: str, token_file: str, windows: bool) -> str:
        """What a tool says when what answers at `address` did not show that it holds the
        token in `token_file`. A model reads it and passes it on, so it says whole what was
        found, that nothing was sent, and what the person does.

        A server that was started before it could answer the question cannot be asked to
        end, since asking takes the token. One that starts at login is stopped by `jobos
        server autostart off` where the system's own tool stops what the entry started. On
        Windows, which `windows` says, that command asks the server as `jobos server stop`
        does, so there such a server ends when the person logs out.
        """
        at_login = ("by logging out and in again" if windows
                    else "with `jobos server autostart off` and `jobos server autostart on`")
        return (f"What answers at {address} did not show that it holds the owner token in "
                f"{token_file}, so the JobOS tools sent it nothing. Another program may be "
                "using the server's port. Or it is a JobOS server that was started before "
                "JobOS was upgraded or before that file was replaced, which `jobos server "
                "stop` cannot end: the person ends it with Ctrl-C in the terminal it runs in "
                "and starts it again with `jobos server run`, or, if it starts at login, "
                f"{at_login}.")

    def get(self, path: str, seconds: float = TIMEOUT, handed_on: bool = True, **query) -> bytes:
        """The body of a successful answer, for which the server has so many `seconds`. `path` is
        below the job's own address. Where the agent is given nothing of the answer, or was given
        some of it before, it is not `handed_on`, and the person is told of no reading."""
        given = {key: value for key, value in query.items() if value is not None}
        asked = urlencode(given, doseq=True, errors=HALVES)
        return self._ask("GET", path + ("?" + asked if given else ""), seconds=seconds,
                         handed_on=handed_on)

    def post(self, path: str, said: dict, seconds: float = TIMEOUT) -> bytes:
        """The body of the server's answer to `said`, which is sent as JSON. A server
        answers 201 for what it made and 200 for what it changed."""
        return self._ask("POST", path, json.dumps(said).encode("utf-8"), seconds=seconds)

    def _ask(self, method: str, target: str, body: bytes | None = None,
             seconds: float = TIMEOUT, handed_on: bool = True) -> bytes:
        """One request with the owner token, and the body of its answer. Reading and
        writing go through here, so both go over a connection on which the listener has shown
        that it holds the token, and over no other. A request names the agent, and the
        server keeps a line for the person of what it gave (`jobos.server.reads`)."""
        headers = {"X-JobOS-Agent": quote(self.agent, safe="", errors=HALVES)}
        if not handed_on:
            headers["X-JobOS-Handed-On"] = "no"
        if body is not None:
            headers["Content-Type"] = "application/json"
        try:
            with contextlib.closing(self._connected()) as connection:
                headers["Authorization"] = f"Bearer {self.token}"       # the one that was shown
                if connection.sock is not None:
                    connection.sock.settimeout(seconds)
                connection.request(method, target, body=body, headers=headers)
                response = connection.getresponse()
                answer = response.read()
        except (OSError, http.client.NotConnected) as error:
            raise Away(f"The JobOS server does not answer at {self.address} "
                       f"({str(error) or 'it has ended'}). Start it with `jobos server run` or, "
                       "where it starts at login, with `jobos server autostart on`.") from None
        if response.status in (200, 201):
            self.left_out = response.getheader("X-JobOS-Left-Out") == "1"
            return answer
        try:
            said = json.loads(answer)
        except ValueError:
            said = {}
        if not isinstance(said, dict):
            said = {}
        code = str(said.get("error") or response.status)
        if code == "no_job":
            raise self._no_job(code=code)
        # The server failed, or it refuses the token. Whatever else it says is its answer to the
        # question.
        failed = response.status >= 500 or response.status in (401, 403)
        raise (Failed if failed else No)(
            str(said.get("message") or f"the JobOS server answered {response.status}"),
            code=code, **{key: said[key] for key in BESIDE if key in said})

    def about_job(self, what: str, seconds: float = TIMEOUT, handed_on: bool = True,
                  **query) -> bytes:
        return self.get(f"/v1/owner/jobs/{quote(self.job, safe='')}/{what}", seconds, handed_on,
                        **query)

    def to_job(self, what: str, said: dict, seconds: float = TIMEOUT) -> bytes:
        return self.post(f"/v1/owner/jobs/{quote(self.job, safe='')}/{what}", said, seconds)

    def _no_job(self, **more) -> Failed:
        """What every tool says of a job the server does not have, with where the person sets
        it. The server's own words for it name no place.

        It names none of the jobs the server does have. An agent is set to one job so that it
        has no way to another, and what a tool says reaches the agent and whoever reads its
        answer."""
        return Failed(f"The JobOS server has no job {self.job!r}. Set this agent's job "
                      f"{_job_set(self.mcp)}", **more)

    def check_job(self) -> None:
        """Refuse a job the server does not have. The list of computers is asked of the server
        as a whole, so a mistyped job would otherwise read as a job without computers."""
        known = [job.get("slug") for job in json.loads(self.get("/v1/owner/jobs"))["jobs"]]
        if self.job not in known:
            raise self._no_job()

    def clients(self, ended: bool = False) -> list[dict]:
        """The computers paired for this job whose pairing is in force. With `ended`, also
        those whose pairing was ended, by the owner or by the computer itself: what they
        recorded is still the job's."""
        found = json.loads(self.get("/v1/owner/clients"))["clients"]
        return [client for client in found
                if client.get("job") == self.job and (ended or not _ended(client))]


def job_of(settings: dict) -> str:
    """The short name of the job that an agent with these settings works for, as `Server`
    takes it: without the quotes in which the setting keeps a name that Hermes would not
    store as text. Raises `Failed` where no job is set and where the setting is no text.

    For what speaks of the job without a `Server`: the section of the system prompt, which
    holds the server's answer against this name, and a sentence that names a command to
    the person.
    """
    return Server._job(settings)


def server_of(settings: dict) -> Server:
    """The server, for a tool that begins its work. By then the pictures are gone that the agent
    looked at and that a person had deleted since (`_drop_deleted`)."""
    server = Server(settings)
    _drop_deleted(server)
    return server


def clock_of(server: Server) -> Clock:
    """The clock of the agent's job, by which a tool reads and writes every time of one call. Each
    call asks for it anew: a person can change the job's time zone while a chat goes on. Its `now`
    is the server's, and so is the day that a tool calls today."""
    try:
        answer = json.loads(server.about_job("clock"))
    except No as no:
        if no.more.get("code") != "not_found":
            raise
        answer = None       # a server from before a job had a clock
    return given(server.job, answer)


def _ended(client: dict) -> bool:
    """Whether the pairing of this client has ended."""
    return bool(client.get("revoked_at") or client.get("left_at"))


def _local(seconds: float, clock: Clock, fraction: str = "") -> str:
    """A moment by the clock, in the form in which the tools take one: with `fraction` behind its
    second, and with its offset behind that where the time comes twice."""
    return clock.written(seconds, f"%Y-%m-%dT%H:%M:%S{fraction}").replace(" ", "")


def _exactly(moment: str, clock: Clock) -> str:
    """The time by the clock of a moment that is written as the server writes one, in seconds since
    1970.

    The thousandths of a picture's moment, as in `1773500295.204`, stand behind the second as they
    are. `jobos_screen` takes such a text as `at`, and `_moment` and `_in_seconds` make the
    server's own text of it again, so it leads to that very picture."""
    seconds, point, thousandths = moment.partition(".")
    return _local(int(seconds), clock, point + thousandths)


BESIDE = ("clients", "coming", "tasks", "said", "seen")
"""What a refusal of the server can have for a tool beside its sentence: the computers that a name
stands for, whether the picture that is not there is on its way, and a conversation as it is now
(`tasks.settle`)."""

NAME_CHARACTERS = 200
"""How many characters of an agent's name the server is sent. It keeps fewer, and refuses a request
whose header is very long, for which a tool would answer nothing."""

HALVES = "surrogatepass"
"""How an argument is written into an address, whatever it holds. JSON can spell half of a
surrogate pair, which is no character, and the server finds nothing that has one."""

UNREADABLE = (TypeError, ValueError, OverflowError)
"""What Python raises for an argument with which nothing can be reckoned: one that is no number
or no date, an infinite number, and a day at either end of the calendar."""


def _number(value: object) -> int:
    """The whole number an argument gives, and 0, which no argument takes, where it gives none."""
    try:
        return int(value)
    except UNREADABLE:
        return 0


def passed_over(args: dict) -> int:
    """How many of a list the argument `skip` passes over. The note of an answer says with which
    number its list goes on."""
    skip = args.get("skip") or 0
    passed = _number(skip)
    if passed < 0 or not passed and skip not in (0, "0"):
        raise No(f"`skip` is {skip!r}, and is how many of the list to pass over, such as 38.")
    return passed


def _text(args: dict, name: str) -> str:
    """What the argument `name` gives a search to look for, and nothing where it gives nothing.

    A model gives a list of words now and then where a text is asked for, and means these words. The
    list's own text, with its brackets and quotes, stands nowhere: an answer about that reads as if
    nobody had ever said them."""
    given = args.get(name)
    words = given if isinstance(given, list) else [given]
    if not all(word is None or isinstance(word, (str, int, float)) for word in words):
        raise No(f"`{name}` is {given!r}, and has to be a text or a list of words.")
    return " ".join(filter(None, (str(word).strip() for word in words if word is not None)))


def looked_for(args: dict) -> str:
    """What a search is to look for, which is its argument `words`. Claude's models call it `query`
    where they have not read what the tool takes."""
    return _text(args, "words") or _text(args, "query")


def _moment(text: str, name: str, clock: Clock) -> float:
    """Seconds since 1970 for the date and time in the argument `name`, by the clock or with an
    offset of its own. One that comes twice is refused without its offset.

    An `int` is a second and a `float` an exact moment (`Clock.moment`), and `_in_seconds` tells the
    server which of the two is meant."""
    try:
        return clock.moment(text.strip())
    except Twice as twice:
        raise No(f"`{name}` is {text!r}, and {twice}.", clock=clock.said) from None
    except UNREADABLE:
        raise No(f"`{name}` is {text!r}, which is not a moment like 2026-03-14T10:17:30.") from None


def _in_seconds(at: float) -> str:
    """A moment that `_moment` read, as the server is asked with it: a second as a whole number, and
    an exact moment with exactly three decimals. For a second the server gives the first picture
    from its beginning on, and for an exact moment the picture that was read for its words then."""
    return str(at) if isinstance(at, int) else f"{at:.3f}"


def _dict(value: object) -> dict:
    """`value` if it is a mapping, else an empty one. A report is what a computer sent."""
    return value if isinstance(value, dict) else {}


def state(status: object, age: float | None) -> str | None:
    """What is known of a computer from its last report, `age` seconds old, as one word: for a
    server that does not say it by itself (`computers`).

    `stopped`: its recorder said that it stopped, which stays true however old the report
    gets. `silent`: it has not reported for longer than `SILENT_SECONDS` and did not say that
    it stopped. `paused`, `recording`, or the reason the recorder gives for recording nothing.
    None for a computer that never reported or runs no recorder.
    """
    status = _dict(status)
    recorder = _dict(status.get("recorder"))
    if all(_dict(recorder.get(track)).get("state") == "stopped" for track in ("video", "audio")):
        return "stopped"
    if age is None:
        return None
    if age > SILENT_SECONDS:
        return "silent"
    if status.get("paused"):
        return "paused"
    gate = _dict(recorder.get("capture")).get("gate")
    return gate if isinstance(gate, str) else None


LOCKED_AND_NOT_ALLOWED = (
    "macOS does not let JobOS record the screen either, so unlocking it is not enough: after that, "
    "somebody at the Mac has to answer macOS's questions. Where none is on the screen, the command "
    "`jobos client allow` there has macOS ask.")
"""What the list says as well of a Mac that is locked while macOS does not let its recorder see the
screen. The questions stand behind the lock, and its state alone has an agent wait for the lock."""


@answering
def computers(settings: dict, args: dict) -> dict:
    server = server_of(settings)
    server.check_job()
    clients = sorted(server.clients(), key=lambda found: str(found.get("name")))
    if not clients:
        return {"job": server.job, "computers": []}
    clock = clock_of(server)        # after the reports, none of which is of a time to come then
    listed = []
    for client in clients:
        seen = client.get("seen_at")
        listed.append({
            "name": client.get("name"),
            "id": client.get("id"),
            "system": client.get("system"),
            "last_report": _local(seen, clock) if seen else None,
            "seconds_since_report": int(clock.now - seen) if seen else None,
            # The server's word is taken as it is, also where that is null.
            "state": (client["state"] if "state" in client
                      else state(client.get("status"), clock.now - seen if seen else None)),
            "waiting_to_be_sent": _dict(client.get("status")).get("waiting"),
        })
        capture = _dict(_dict(_dict(client.get("status")).get("recorder")).get("capture"))
        if (listed[-1]["state"], client.get("system"), capture.get("consent")) == (
                "locked", "macos", "needed"):
            listed[-1]["note"] = LOCKED_AND_NOT_ALLOWED
    return {"job": server.job, "clock": clock.said, "computers": listed}


@answering
@dated
def timeline(server: Server, clock: Clock, args: dict) -> dict:
    first, last, start, end = _days(args, clock)
    # A stretch is named after its computer, also when the pairing it was recorded under
    # has ended since.
    names = {client.get("id"): client.get("name") for client in server.clients(ended=True)}
    found = json.loads(server.about_job("timeline", start=start, end=end))["stretches"]
    stretches = [{
        "computer": names.get(stretch["client"], stretch["client"]),
        "from": _local(stretch["start"], clock),
        "to": _local(min(stretch["end"], clock.now), clock),
        "minutes": round((min(stretch["end"], clock.now) - stretch["start"]) / 60),
    } for stretch in found]
    return {"job": server.job, "from_day": first.isoformat(), "to_day": last.isoformat(),
            "stretches": stretches}


NO_PICTURES = ("The person gives agents no pictures of the screens of this job, and can change "
               "that in the job's settings. The words that stood on the screens are to be had: "
               "jobos_activity reads them, and jobos_search looks for some of them.")
"""What the tool says while the person has switched pictures off."""


@answering
def screen(settings: dict, args: dict) -> dict:
    server = server_of(settings)
    clock = clock_of(server)
    pairings = _client(server, args.get("computer"))
    chosen = [found["id"] for found in pairings] if pairings else None
    width = args.get("width")
    if width is not None:
        try:
            width = int(width)
        except UNREADABLE:
            raise No("`width` is a whole number of pixels.") from None
    at = _moment(str(args["at"]), "at", clock) if args.get("at") else None
    said = {}
    if at is None or _is_to_come(server, at, clock, chosen):
        try:
            said = up_to_now(server, FOR_A_PICTURE, chosen)
        except No:
            if at is None:
                raise
            # One from before the sign-in is given, and for a later one `frame` is refused as well.
    called = _called(server) if any(one["why"] for one in said.get("computers", ())) else {}
    remarks = behind(said, FOR_A_PICTURE, called, clock, at)
    # Of these it is not known yet whether the moment was recorded.
    open_ = [one for one in said.get("computers", ()) if one["why"] in (None, "late", "elsewhere")
             and not _reaches(one, said["now"], at)]
    missing = {"missing": "\n".join(remarks)} if remarks else {}
    name, moments = pairings[0]["name"] if pairings else None, [at]
    if at is None:
        films = _films(server, int(clock.now) - NEWEST_DAYS * 24 * 3600, chosen)
        if not films and is_on_its_way(said):
            return {"clock": clock.said, **missing}
        if not films and any(one.get("state") == "recording"
                             for one in pairings or server.clients()):
            # As in the first five minutes of another computer, which sends its first file then.
            return {"recorded": False, "note": (
                "No picture is here yet. What is recorded now shows here within about ten "
                "minutes."), **missing}
        if not films:
            return {"recorded": False, "note": (
                f"Nothing was recorded in the last {NEWEST_DAYS} days. Give `at` for an older "
                "moment; jobos_timeline says when there are recordings."), **missing}
        newest = max(films, key=lambda film: film.get("ended") or film["start"])
        began, ended = newest["start"], newest.get("ended") or newest["start"]
        moments = list(dict.fromkeys(
            [*(max(began, ended - back) for back in BEFORE_THE_END), began]))
        if chosen is not None:
            # Of a computer's pairings, the one with the newest recording is meant, whatever
            # another of them recorded around the same time.
            chosen = [newest["client"]]
        elif called:
            name = called.get(newest["client"])     # the others may have sent less
    for at in moments:
        # By the clock that the answer names, whatever offset the argument was written with.
        told = {"at": _exactly(_in_seconds(at), clock), "clock": clock.said}
        try:
            picture = server.about_job("frame", at=_in_seconds(at), width=width, client=chosen)
            left_out = {"left_out": True} if server.left_out else {}
            break
        except No as no:
            if no.more.get("code") == "several_clients":
                raise _several(server, no.more.get("clients", [])) from None
            if no.more.get("code") == "no_picture":
                if at != moments[-1]:
                    continue
                coming = no.more.get("coming", False)
                if missing and open_ and not coming:
                    return {**told, **missing}
                # Without an `error`: an agent that looks for a moment asks for several.
                return {"recorded": coming, **told, "note": str(no), **missing}
            if no.more.get("code") == "not_kept":
                # The sentence names the clock of a time in it by itself: `clock` is that of `at`.
                no.more |= told
            if no.more.get("code") == "pictures_off":
                raise No(NO_PICTURES, **no.more) from None
            raise
    # The file is named after the pairing that was asked for. Where a name stands for
    # several pairings and the server took the one that recorded, it is the newest of them.
    path = _keep(picture, server.job, at, chosen[-1] if chosen else None, server.mcp)
    answer = {"path": str(path), **told, **left_out,
              "note": "A JPEG file. Look at it with your image tool.", **missing}
    if name is not None:
        answer["computer"] = name
    return answer


def up_to_now(server: Server, what: str, clients: list[str] | None,
              since: float | None = None, wait: float = WAIT) -> dict:
    """Have what was recorded up to this moment sent to the server, and with `FOR_THE_WORDS` read as
    well, and wait until it is there, for `wait` seconds at the most. `since` is the moment from
    which on the words are asked for: those of an earlier recording are not waited for. A server
    that does not know it waits for the last 15 minutes. Returns what the server says of each of
    these pairings, of all of the job where none is given: up to when it is there, and why no more
    is (`behind`).

    It is empty where the server is one from before, which does not know the address, and where it
    fails. The question itself comes after this, and has the words for whatever is wrong. Only what
    the server says of a sign-in on the screen (`OPENS`) is raised: it has waited for that, and the
    question itself would have it wait once more."""
    asked = {"wait": wait, "for": what, "clients": clients}
    if since is not None:
        asked["from"] = since
    try:
        return json.loads(server.to_job("now", asked))
    except Failed as failed:
        if failed.more.get("code") == OPENS:
            raise
        return {}


def is_on_its_way(said: dict) -> bool:
    """Whether something that was recorded has not arrived yet or is not read, by what `up_to_now`
    gave. That nothing was recorded is not known then."""
    return any(one["why"] == "late" for one in said.get("computers", ()))


def _reaches(one: dict, now: int, at: float | None) -> bool:
    """Whether what has arrived of a computer goes as far as the picture that is asked for: to the
    moment `at`, and where none is given to one of the last `OF_NOW` seconds. A question within a
    minute of another has the recording of that one, and the recorder goes on."""
    up_to = one["up_to"]
    return one["why"] is None and up_to is not None and (
        up_to >= now - OF_NOW if at is None else up_to > at)


def behind(said: dict, what: str, called: dict[str, str], clock: Clock,
           at: float | None = None) -> list[str]:
    """Up to when the pictures or the words of each computer are there and why no more is, by what
    `up_to_now` gave: a remark for each computer of which there is something to say. `called` has
    what each is called, and is empty where the job has one. `at` is the moment of the picture that
    was asked for, None for the newest one. Where the words go further than the moment up to which
    nothing is missing, the remark says how far, and between which moments something is missing.

    A remark names the time of day and does not say `now`. An agent takes what it was told into its
    next question, and that comes at another moment."""
    remarks, now = [], said.get("now", 0)
    ends = _local((int(now) // PERIOD + 1) * PERIOD, clock)
    for one in said.get("computers", ()):
        up_to, why, gap, coming = one["up_to"], one["why"], "", "What was recorded after that"
        if one.get("in_part_to") is not None:       # A server from before does not say it.
            missing = "before that" if up_to is None else f"between {_local(up_to, clock)} and then"
            gap, coming = f", but some pictures {missing} are not read yet", "What is missing"
            up_to = one["in_part_to"]
        # Where the server reads no words, every answer about them says why. Of another computer
        # that has sent nothing in the last minutes nobody knows whether it records.
        if (why == "unread" or what == FOR_A_PICTURE and _reaches(one, now, at)
                or why == "elsewhere" and (up_to is None or now - up_to > LATELY)):
            continue
        # A computer gives itself its name, so the name is told in quotes and on one line.
        of = f" of {called[one['client']]!r}" if one["client"] in called else ""
        there = "" if up_to is None else f" up to {_local(up_to, clock)}{gap}"
        if what == FOR_THE_WORDS:
            remark = f"The screen{of} is read{there}." if there else f"No word{of} is read yet."
        else:
            remark = f"There are pictures{of}{there}." if there else f"No picture{of} is there yet."
        remarks.append(remark + " " + {
            None: "What came after that is not in this answer.",
            "late": f"{coming} is on its way, and is there soon after {ends} if not before.",
            "elsewhere": "That computer sends what it records every five minutes, the next time "
                         f"at about {ends}, if it records then."}.get(
            why, f"Nothing is recorded there at the moment: its state is `{why}`."))
    return remarks


def _called(server: Server) -> dict[str, str]:
    """What each computer of a job that has several is called in a remark."""
    from . import words     # which imports this module

    known = server.clients(ended=True)
    return words._called(server, known) if words._several(known) else {}


def _films(server: Server, since: int, clients: list[str] | None) -> list[dict]:
    """The recordings of the screen that began at `since` or later, of these pairings or of all."""
    found = json.loads(server.about_job("segments", track="v", start=since))["segments"]
    return [film for film in found if clients is None or film["client"] in clients]


def _is_to_come(server: Server, at: float, clock: Clock, clients: list[str] | None) -> bool:
    """Whether the picture of this moment can be on its way: the moment is one of the last minutes
    and has passed, and no recording that has arrived goes on until then."""
    return 0 <= clock.now - at <= LATELY and all(
        (film.get("ended") or film["start"] + PERIOD) <= at
        for film in _films(server, int(at) - PERIOD - LATE_SECONDS, clients))


def _client(server: Server, named, known: list[dict] | None = None) -> list[dict] | None:
    """The pairings of the computer the argument names. None for no argument.

    An identifier stands for its one pairing. A name stands for the computer across its
    pairings: the one in force and those that ended, of which a computer leaves one behind
    each time it is paired anew. Two pairings in force under one name are two computers
    that share it, and only an identifier says which of them is meant.

    `known` are the pairings of the job, also those that ended, for a caller that has them
    already. The server is asked for them otherwise.
    """
    if named is None or not str(named).strip():
        return None
    named = str(named).strip()
    known = server.clients(ended=True) if known is None else known
    found = ([client for client in known if client.get("id") == named]
             or [client for client in known if client.get("name") == named])
    if not found:
        raise No(f"No computer named {named!r} is recorded for {server.job}.",
                 computers=sorted({str(client.get("name")) for client in known}))
    if sum(not _ended(client) for client in found) > 1:
        raise No(f"More than one computer is named {named!r}. Give its identifier instead.",
                 computers=[client.get("id") for client in found])
    return found


def _several(server: Server, identifiers: list) -> No:
    """What to answer when the pairings `identifiers` all recorded around the moment."""
    names = {found.get("id"): found.get("name") for found in server.clients(ended=True)}
    shown = [names.get(one, one) for one in identifiers]
    if len(set(shown)) == len(shown):
        return No("More than one computer was recorded at that moment. Name one in "
                  "`computer`.", computers=shown)
    return No("More than one pairing was recorded at that moment, and their names do not "
              "tell them apart. Give the identifier of one in `computer`.",
              computers=list(identifiers))


def pictures_dir() -> Path:
    """Where pictures are written for the agent to look at, those of each job in a directory
    of its own: a directory of this account alone in the temporary directory."""
    return Path(tempfile.gettempdir()) / "jobos-screens"


SHORT_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")
"""What the server takes for the short name of a job."""

PICTURE = re.compile(r"[A-Za-z0-9_-]+-([0-9]+)\.jpg")
"""The name that `_keep` gives a picture, with the moment that was asked for."""


def _own(where: Path) -> bool:
    """Whether a directory is this account's. Other accounts can write to the temporary directory
    too, and one of them can have made a directory or a link of this name first. Windows gives
    each account a temporary directory of its own. Raises `OSError` where nothing is there."""
    found = os.lstat(where)
    return os.name != "posix" or (stat.S_ISDIR(found.st_mode) and found.st_uid == os.getuid())


def _keep(picture: bytes, job: str, at: float, client: str | None, mcp: bool = False) -> Path:
    """Write a picture where the agent's image tool can read it, and drop the old ones.

    The file is `<job>/<client>-<at>.jpg` under `pictures_dir()`: the job's short name, the
    identifier of the pairing, or `screen` where the server chose the computer, and the
    moment in whole seconds since 1970. An agent that lists the pictures of its job therefore
    sees no other job's, and no two computers write the same file. Two pictures of one second
    of a computer do: the later one takes the place of the other. The job and the
    identifier become part of the path as they are. One that is not safe there is refused
    and not rewritten: rewriting is what makes two names one. `mcp` says that `jobos mcp`
    serves the tools, for the sentence that refuses a job.
    """
    # An identifier is `c_` and hexadecimal digits when the server makes it; any letters, digits,
    # `-` and `_` are safe in a name.
    if not SHORT_NAME.fullmatch(job):
        raise Failed(f"The setting `job` is {job!r}, which is not the short name of a job "
                     "(lower-case letters, digits and hyphens), so no picture is written "
                     f"under it. Set this agent's job {_job_set(mcp)}")
    if client is not None and not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", client):
        raise Failed(f"The server names a computer {client!r}, which is not an identifier "
                     "that a file can be named after, so no picture is written.")
    limit = time.time() - KEEP_SECONDS
    for where in (pictures_dir(), pictures_dir() / job):
        where.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not _own(where):     # whoever made it would be handed the job's screens
            raise Failed(f"{where} is not a directory of this account, so no picture is "
                         "written there. Remove it, or have its owner remove it.")
        if os.name == "posix":
            os.chmod(where, 0o700)
        # Old pictures go from the job's directory, and from the one above it, where a
        # plugin of an earlier version wrote the pictures of every job.
        for old in where.glob("*.jpg"):
            try:
                if old.stat().st_mtime < limit:
                    old.unlink()
            except OSError:
                pass
    path = where / f"{client or 'screen'}-{int(at)}.jpg"
    # Two calls can write one picture at once, also in two threads of one process.
    temporary = path.with_suffix(f".{os.getpid()}-{threading.get_ident()}.tmp")
    temporary.write_bytes(picture)
    os.replace(temporary, path)
    return path


ASKED: dict[Path, float] = {}
"""When this process last asked what was deleted of a job, by the directory of the job's pictures.
The clock is `time.monotonic`."""

ASKING = threading.Lock()
"""Held while a call sees whether it is the one that asks. Calls can run beside each other."""

SETTLED: dict[Path, dict[tuple, int]] = {}
"""How often this process has applied each deletion since it was done, by the directory of the job's
pictures and by the deletion's number and the moment at which it was asked for. The number alone is
not enough: a server whose records are an older copy of themselves gives it a second time."""


def _drop_deleted(server: Server) -> None:
    """Remove the pictures of the job that may show what a person had deleted.

    The server does so itself at the deletion (`_looked_at` in `jobos.server.deletion`), where it
    has the account and the temporary directory of the agent. Hermes gives its tools a temporary
    directory of their own. Which pictures go is the rule of that function: those of the moments
    from `LATE_SECONDS` before the first recording that was removed to the end of the last,
    whatever computer they are named after, and what a write that was cut off left. The seconds
    before count because a moment at which nothing was being recorded has the picture of the
    recording that follows. A picture too many costs the agent one more request.

    A deletion counts from the moment it was asked for, whatever its state: the stretch is to go.
    It is settled once this process has applied it twice since it was done. A picture that is cut
    after that cannot show what was removed, and would otherwise go again each time the agent asks
    for a moment of the stretch. Once is not enough, because a call that asked for its picture
    before the deletion was done can write it after the first time. It gives up after `TIMEOUT`,
    and so before the second. A time that left something behind does not count.

    The server is asked only where there is a picture, and once in `ASK_AGAIN_SECONDS` at most. It
    has `Server.ANSWER_SECONDS` for its answer, since a tool waits for it. Where it does not say
    what was deleted nothing goes, and the tool does its work all the same.
    """
    there, where = _pictures(server.job), pictures_dir() / server.job
    if not there or not _turn(where):
        return
    settled, stretches = SETTLED.setdefault(where, {}), {}
    try:
        for one in json.loads(server.about_job(
                "deletions", seconds=Server.ANSWER_SECONDS))["deletions"]:
            gone, which = one["removed"], (one.get("number"), one.get("asked_at"))
            if gone is None or settled.get(which, 0) >= 2:
                continue
            # In the list a recording whose end is not known ends with its period, although it may
            # have gone on for `LATE_SECONDS`, and the list does not say which ones these are. So a
            # stretch that ended within the first of those seconds is taken to the last of them.
            stretches[which] = (gone["from"] - LATE_SECONDS,
                                max(gone["to"], gone["to"] // PERIOD * PERIOD + LATE_SECONDS),
                                one.get("state") == "done")
    except Exception:       # no answer, or one that is not what a server gives
        return
    left = False
    for path, at in there.items():
        if not any(at is None or first <= at <= last for first, last, _ in stretches.values()):
            continue
        try:
            if at is None and time.time() - path.stat().st_mtime <= ASK_AGAIN_SECONDS:
                left = True     # another call may be writing it
            else:
                path.unlink()
        except FileNotFoundError:
            pass                # another call was first
        except OSError:
            left = True         # a program has it open: the next time
    if not left:
        for which, (_, _, done) in stretches.items():
            if done:
                settled[which] = settled.get(which, 0) + 1


def _pictures(job: str) -> dict[Path, int | None]:
    """The pictures of a job that are there, each with the moment that was asked for, and with
    None what a write that was cut off left. There are none in a directory that is not this
    account's, and none for a text that is no job's short name: it could lead to any place."""
    if not SHORT_NAME.fullmatch(job):
        return {}
    where = pictures_dir() / job
    try:
        if not _own(where.parent) or not _own(where):
            return {}
    except OSError:
        return {}
    there = {}
    for path in where.glob("*"):
        named = PICTURE.fullmatch(path.name)
        if named or path.suffix == ".tmp":
            there[path] = int(named[1]) if named else None
    return there


def _turn(where: Path) -> bool:
    """Whether the call that asks this is to ask the server what was deleted of the job whose
    pictures are in `where`. From then on the server counts as asked."""
    with ASKING:
        before, now = ASKED.get(where), time.monotonic()
        if before is not None and now - before < ASK_AGAIN_SECONDS:
            return False
        ASKED[where] = now
        return True


# Meetings and their transcripts

PART_CHARACTERS = 12_000
"""How much of a transcript one answer holds. A long meeting is given in parts, so that one
answer does not fill what the agent can keep in view."""

MOST_READ = 500
"""How many transcripts and documents the plugin remembers to have given out."""


class Reading(NamedTuple):
    """What is kept of a transcript or a document that a chat was given."""

    wording: str | None             # stands for its words; None where the server does not say it
    input: str | None = None        # of a transcript: the digest of the sound it was made from
    first: float = 0                # and between which moments its lines begin
    last: float = 0
    clock: Clock | None = None      # by which their times were written
    so_far: bool = False            # more words of it were to come


READ: dict[tuple[str, str, str, str], Reading] = {}
"""What was given out, the newest last: by the chat, the job, `meeting` or `document`, and the
identifier. The record of a meeting names the sound of the transcript that was read, and a
statement the words that its quote was taken from. Both can be others by the time that they are
written. They are kept here, so that the model does not have to carry a digest from the one tool to
the other. A gateway has several chats at once, and what one of them read another did not."""

READING = threading.Lock()
"""Held while an entry of `READ` is made. Calls can run beside each other."""


def now_read(settings: dict, job: str, source: str, identifier: str, reading: Reading) -> None:
    """Keep that the chat of this call was given a transcript or a document."""
    key = (settings.get("chat", ""), job, source, identifier)
    with READING:
        READ.pop(key, None)
        READ[key] = reading
        while len(READ) > MOST_READ:
            del READ[next(iter(READ))]


def was_read(settings: dict, job: str, source: str, identifier: str) -> Reading | None:
    """What the chat of this call was given last of a meeting or a document. None for nothing, and
    for what is older than the newest `MOST_READ`."""
    return READ.get((settings.get("chat", ""), job, source, identifier))


BEING_MADE = "being made into words"
"""The server's reason for a stretch that has no words yet and will have some."""


def _days(args: dict, clock: Clock) -> tuple[date, date, int, int]:
    """The days the arguments `day` and `days` ask for: the first and the last, and the
    moments at which the first begins and the last ends. A `day` that is left out is today."""
    count = _number(args.get("days") or 1)
    if not 1 <= count <= 31:
        raise No("`days` is a whole number from 1 to 31.")
    try:
        last = date.fromisoformat(str(args["day"]).strip()) if args.get("day") else clock.today()
        first = last - timedelta(days=count - 1)
        if first == date.min or last == date.max:
            # By a clock away from UTC a part of it can lie outside of every calendar.
            raise ValueError
    except UNREADABLE:
        raise No(f"`day` is {args.get('day')!r}, which is not a day like 2026-03-14.") from None
    return first, last, clock.day(first)[0], clock.day(last)[1]


def minute(moment: float) -> int:
    """The nearest minute, by which every end is told, as the server and its page do it
    (`jobos.server.meetings.nearest`). A recording can end with the last second of its period."""
    return int(moment + 30) // 60 * 60


def lasted(meeting: dict) -> tuple[float, float, int]:
    """When a meeting began, the minute by which its end is told, and for how many minutes it went
    on. The server says all three, so that an agent tells the person what the list of meetings has.
    An older server knows the time of its recordings alone."""
    began, until = meeting.get("began", meeting["start"]), meeting.get("until", meeting["end"])
    return began, until, meeting.get("minutes", round((until - began) / 60))


def _from(began: float, clock: Clock) -> str:
    """The minute in which a meeting or a call began, as every list of them and the bot tell it. An
    agent that is given the seconds writes the next minute into a record."""
    return _local(began - began % 60, clock)


def _so_far(meeting: dict, clock: Clock) -> dict:
    """What is told of a meeting of which more words can come: `so_far`, with the end of what is
    there of it, where it may still be going on, and up to when its words can be read. Nothing of
    any other, and of none that an older server gives."""
    told: dict = {}
    if meeting.get("so_far"):
        told |= {"to": _local(minute(lasted(meeting)[1]), clock), "so_far": True}
    stands, until = meeting["transcript"], meeting.get("said_until")
    if until is not None and stands != "failed" and (told or stands != "ready"):
        told["words_until"] = _local(minute(until), clock)
    return told


def _meeting(meeting: dict, names: dict, clock: Clock) -> dict:
    """A meeting as the agent is told of it."""
    began, until, minutes = lasted(meeting)
    told = {"id": meeting["id"],
            "computer": names.get(meeting["client"], meeting["client"]),
            "from": _from(began, clock), "to": _local(until, clock), "minutes": minutes,
            "transcript": meeting["transcript"], **_so_far(meeting, clock)}
    if meeting.get("reason"):
        told["reason"] = meeting["reason"]
    if meeting.get("long"):
        told["note"] = "Longer than 90 minutes: it may be more than one meeting."
    if "record" in meeting:
        # A server that keeps notes says whether the meeting has a record among them. What
        # it calls `note` is told as `record_id`: `note` is the sentence above.
        told["record"] = meeting["record"]
        if meeting.get("note"):
            told["record_id"] = meeting["note"]
        # For the record of the day, which would say for good that the call may still be going on.
        if meeting.get("call_ended") and meeting["record"] == "current":
            told["call_ended"] = True
    if "to_read" in meeting:
        # And one that keeps statements, whether it was read for them and the daily pass is to.
        told |= {"statements": meeting["statements"], "to_read": meeting["to_read"]}
    return told


@answering
@dated
def meetings(server: Server, clock: Clock, args: dict) -> dict:
    first, last, start, end = _days(args, clock)
    names = {client.get("id"): client.get("name") for client in server.clients()}
    found = json.loads(server.about_job("meetings", start=start, end=end, open=1))
    # Whether the daily pass reads meetings for statements, which an older server does not say, and
    # for the pass alone whether it then says of a promise if an agent could do it.
    reading = {"reading": found["reading"]} if "reading" in found else {}
    if server.daily and found.get("rates") is True:
        reading["rates"] = True
    # The server finds a meeting by the start of its recordings as well, and that can lie on the day
    # before the one on which the meeting began. Of two days asked for one by one, one has it.
    listed = [_meeting(meeting, names, clock) for meeting in found["meetings"]
              if lasted(meeting)[0] < end]
    return {"job": server.job, "from_day": first.isoformat(), "to_day": last.isoformat(),
            **reading, "meetings": listed}


def parts(lines: list[str], limit: int) -> list[list[str]]:
    """Lines put into parts of at most `limit` characters each, in order and none of them
    cut. A line that is longer than the limit is a part by itself."""
    found: list[list[str]] = [[]]
    held = 0
    for line in lines:
        if found[-1] and held + len(line) + 1 > limit:
            found.append([])
            held = 0
        found[-1].append(line)
        held += len(line) + 1
    return found


def _line(turn: dict, clock: Clock) -> str:
    """A turn of a transcript as the agent reads it: when it began, who spoke, and the words."""
    return f"{clock.written(turn['start'], '%H:%M:%S')} {turn['side']}: {turn['text']}"


def named_meeting(args: dict) -> str:
    """The identifier of the meeting that the argument `meeting` names."""
    identifier = str(args.get("meeting") or "").strip()
    if not identifier:
        raise No("`meeting` is the identifier of a meeting, as jobos_meetings lists it.")
    return identifier


MADE_AGAIN = ("The transcript of this meeting was made again while it was read, because more of "
              "the meeting's sound arrived. Read it again from part 1.")
"""What is said to one who asks for a later part of words that are others by now."""


def transcribed(server: Server, identifier: str, so_far: bool = False,
                wording: str | None = None, handed_on: bool = True) -> dict:
    """What the server has of a meeting whose transcript is ready: the meeting and the
    turns of its transcript. A meeting the job does not have and one whose transcript is
    not ready are told in a `No`, the second with where its transcript stands. So is one that may
    still be going on, whose transcript the server says to be waiting. With `so_far` the asker knows
    that more words can come, and is given those that are there, or with a `wording` those that it
    stands for, whatever was said since. A tool that gives the agent nothing of it says that it is
    not `handed_on`."""
    try:
        found = json.loads(server.about_job(
            "meetings/" + quote(identifier, safe="", errors=HALVES), handed_on=handed_on,
            open=1 if so_far else None, wording=wording))
    except No as no:
        if no.more.get("code") == "no_meeting":
            raise No(f"This job has no meeting {identifier!r}. jobos_meetings lists the "
                     "meetings and their identifiers.") from None
        if no.more.get("code") == "other_words":
            raise No(MADE_AGAIN) from None
        raise
    meeting = found["meeting"]
    stands, reason = meeting["transcript"], meeting.get("reason")
    if stands != "failed" and meeting.get("said_until") is not None:
        return found        # `said_until` comes to an asker with `so_far` alone
    if stands != "ready":
        raise No({
            "waiting": f"The transcript of this meeting is not made yet. {reason}" if reason else
                       "The transcript of this meeting is not made yet. The JobOS server "
                       "makes it; ask again in a few minutes.",
            "running": "The transcript of this meeting is being made. Ask again in a few "
                       "minutes.",
            "failed": f"The transcript of this meeting could not be made: {reason} The "
                      "person can have it made again with: jobos server transcribe "
                      f"{server.job} {meeting['id']}",
        }.get(stands, f"This meeting has no transcript: {reason}"), transcript=stands)
    return found


def _between(start: int, end: int, clock: Clock) -> str:
    """A stretch by its two minutes. A recording's end is told by its last second, so the end is
    given to the nearest minute."""
    return f"{clock.written(start, '%H:%M')} to {clock.written(minute(end), '%H:%M')}"


def _lines(turns: list[dict], missing: list[dict], clock: Clock) -> list[str]:
    """A transcript in lines: one for each turn, and one in its place for each stretch without
    words, as `jobos server transcript` prints it."""
    said = [(turn["start"], 1, _line(turn, clock)) for turn in turns]
    for hole in missing:
        # The error of a package can have several lines.
        reason = " ".join(filter(None, map(str.strip, hole["reason"].splitlines())))
        why = "is " if reason == BEING_MADE else "could not be made into words: "
        said.append((hole["start"], 0, f"{_between(hole['start'], hole['end'], clock)}: this "
                                       f"stretch {why}{reason}"))
    return [line for *_, line in sorted(said, key=lambda one: one[:2])]


def without_words(missing: list[dict], clock: Clock) -> str:
    """What the note of an answer says of the stretches that could not be made into words: how many
    minutes they are, which, and that what is written of the meeting has to say so. Those that
    follow each other are told as one."""
    spans: list[list[int]] = []
    for hole in missing:
        if spans and hole["start"] - spans[-1][1] < 60:
            spans[-1][1] = hole["end"]
        else:
            spans.append([hole["start"], hole["end"]])
    minutes = max(1, round(sum(end - start for start, end in spans) / 60))
    *others, last = (_between(start, end, clock) for start, end in spans)
    when = f"{', '.join(others)} and {last}" if others else last
    return (f"{minutes} minute{'' if minutes == 1 else 's'} of this meeting could not be made into "
            f"words, {when}. Say so in what you write of it.")


def _is_told_whole(meeting: dict, missing: list[dict]) -> bool:
    """Whether the computer of a meeting that may still be going on has told that its last call
    ended, and all of that call was listened to."""
    ended = meeting.get("hung_up")
    return ended is not None and meeting["said_until"] >= ended and not any(
        hole["waits"] and hole["start"] < ended for hole in missing)


def _until(meeting: dict, missing: list[dict], has_words: bool, clock: Clock) -> str:
    """The sentence of the commands and of the page on a meeting of which more words can come.
    Whether it still goes on nobody knows. Only where its computer has told that the last call of it
    ended (`hung_up`), the agent is told that: it would write into a record that the call goes on.
    `missing` has the stretches without words, and `has_words` is whether there is one at all."""
    upto = clock.written(minute(meeting["said_until"]), "%H:%M")
    words, sound, later = f"These are its words up to {upto}", "its sound", ""
    if not has_words:
        words, sound = f"Its sound was listened to up to {upto}", "it"
        later = ", and later words come some minutes after they were said"
    waits = f"{words}, and more of {sound} waits to be made into words."
    if not meeting.get("so_far"):
        return waits
    ended = meeting.get("hung_up")
    if ended is None:
        return f"This meeting may still be going on. {words}{later}."
    told = f"The last call of this meeting ended at {clock.written(minute(ended), '%H:%M')}"
    return ((f"{told}, and no more words of it are to come." if _is_told_whole(meeting, missing)
             else f"{told}. {waits}")
            + " If another call follows soon, it becomes a part of this meeting.")


def _calls(meeting: dict) -> list[tuple[int, int]]:
    """When each call of a meeting began and the minute by which its end is told, where the server
    tells of several, and an empty list for any other. One that began behind the words that are
    there is left out: nothing can be written of it yet."""
    up_to = meeting.get("said_until")
    calls = [(call["began"], call["until"]) for call in meeting.get("calls") or ()
             if up_to is None or call["began"] < up_to]
    return calls if len(calls) > 1 else []


def _same_words(read: Reading, meeting: dict) -> bool:
    """Whether a meeting still has the words that were read. A server from before it said the
    `wording` is taken by the sound, which more than the words changes."""
    if read.wording and meeting.get("wording"):
        return read.wording == meeting["wording"]
    return read.input == meeting["input"]


@answering
def transcript(settings: dict, args: dict) -> dict:
    server = server_of(settings)
    identifier = named_meeting(args)
    part = _number(args.get("part") or 1)
    if part < 1:
        raise No("`part` is a whole number, 1 or more.")
    read = was_read(settings, server.job, "meeting", identifier)
    # A run that writes the record of this meeting reads the words of its first part to their end,
    # and no others: the record is one of these words.
    same = read.wording if part > 1 and read and settings.get("follows") == identifier else None
    found = transcribed(server, identifier, so_far=True, wording=same)
    meeting = found["meeting"]
    # Words that come while a meeting goes on stand behind those that were read, or in a stretch
    # that was given as one without words. A reading of what there was so far goes on with them.
    if part > 1 and read is not None and not read.so_far and not _same_words(read, meeting):
        # The parts before this one were given from another transcript. A reading begins
        # with part 1, which is given whatever was read before. What is held stays the
        # sound that was given out: nothing of the new transcript has been, so a later part
        # is refused again, and a record that is written before the reading begins anew
        # names the sound that was read.
        raise No(MADE_AGAIN)
    names = {client.get("id"): client.get("name") for client in server.clients()}
    clock = clock_of(server)
    missing = found.get("missing") or []        # which an older server does not tell
    cut = parts(_lines(found["turns"], missing, clock), PART_CHARACTERS)
    if part > len(cut):
        raise No(f"This transcript has {len(cut)} part{'' if len(cut) == 1 else 's'}; "
                 f"`part` is a number from 1 to {len(cut)}.", parts=len(cut))
    so_far = _so_far(meeting, clock)
    began, until, _ = lasted(meeting)
    # What was read is all of its recordings. A turn can begin some seconds behind the end of these,
    # and its line is given as well.
    last = max([meeting["end"], *(turn["start"] for turn in found["turns"])])
    now_read(settings, server.job, "meeting", meeting["id"],
             Reading(meeting.get("wording"), meeting["input"], meeting["start"], last, clock,
                     bool(so_far) and not _is_told_whole(meeting, missing)))
    note = (f"Part {part} of {len(cut)}. `me` is the person at the recorded computer, `them` "
            "the others in the meeting.")
    if part < len(cut):
        note += f" Ask for part {part + 1} for what follows."
    calls = _calls(meeting) if found["turns"] else []
    if not found["turns"]:
        note = "Nothing was said in this meeting that the recognizer made out."
    # All of it in the note of every part, because a run can begin with a later one.
    if calls:
        *others, last_one = (_between(*call, clock) for call in calls)
        note = (f"This meeting was {len(calls)} calls, {', '.join(others)} and {last_one}. Its "
                f"record has a part for each of them. {note}")
    if so_far:
        told = _until(meeting, missing, bool(found["turns"]), clock)
        if found["turns"] or _is_told_whole(meeting, missing):
            note = f"{told} {note}"
        else:       # somebody can have talked since the first minute
            note = f"No words of this meeting are there yet. {told}"
    lost = [hole for hole in missing if hole["reason"] != BEING_MADE]
    if lost:
        note += " " + without_words(lost, clock)
    return {"meeting": meeting["id"],
            "computer": names.get(meeting["client"], meeting["client"]), "clock": clock.said,
            "from": _from(began, clock), "to": _local(until, clock), **so_far,
            **({"calls": [{"from": _from(first, clock), "to": _local(after, clock)}
                          for first, after in calls]} if calls else {}),
            "part": part, "parts": len(cut), "text": "\n".join(cut[part - 1]), "note": note}
