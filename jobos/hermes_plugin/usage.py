"""What the job's agent asks of a model, counted: one line for each request.

JobOS calls no model, so it has no request of its own to count. It counts each request that the
job's agent makes to a model in Hermes: those of the chats, of the helpers that a chat sends off,
of scheduled runs, and the side requests that Hermes makes beside them, such as looking at a
picture. Hermes calls a hook of a plugin when such a request was answered or has failed, and
tells it the provider, the model and the numbers of tokens.

A line holds numbers and names: the job, the time, what the request was for, the name that
Hermes gives a side request, the chat, the provider and the model, how the request ended, and
four numbers of tokens. No word of a request, of an answer or of an error is in it. Every text
is held to a form here, and a text of another form is written as the empty text. Of an error
only its status and the name of its class are read, and neither is written.

Each line is a file of its own in the directory `usage` beside the JobOS server's state file,
and the server takes the lines in from there. Nothing else passes between the two, so a chat
goes on while the server is stopped, and neither waits for the other. One thread does the work
on the disk. The caller waits for it for a fifth of a second at most: on a disk in order the
file is there by then, so a process that ends after its last request loses nothing, and on a
disk that hangs the chat goes on. The file is not forced onto the disk, so the last lines can
be missing after a power cut.

What is not written is counted, in two files of the same directory whose size is a number: a
line that the thread could not take, that came beyond the bound or that the disk refused, and
a request whose job cannot be told.

Not counted: a request that is broken off before its answer is whole, for which Hermes calls
none of the hooks that this module registers; what an agent asks before the plugin is loaded;
what it asks while the plugin's settings cannot be read, which name the server's state file; and
what an agent asks that runs under another account than the server, which cannot write beside that
file.

The names and types of what a hook is given are those of Hermes Agent 1.1.2.
"""

from __future__ import annotations

import json
import logging
import os
import queue
import re
import sys
import threading
import time
from collections.abc import Mapping

from . import evening, following, tasks

log = logging.getLogger(__name__)

WAIT = 0.2
"""The seconds for which a caller waits until the thread has written its line."""

WAITING = 100
"""How many lines can wait for the thread. One more is not written, and is counted."""

BOUND = 5000
"""The number of lines in the directory from which on no further one is written, until the
server has taken some in. They are 10 MB at most, since a line has `LONGEST` bytes at most."""

LONGEST = 2048
"""The bytes that a line has at most. The server sets a longer file aside. The forms below bound
every text of a line and `MOST` every number, so that no line comes near it."""

MOST = 10 ** 12
"""The largest number of tokens that a line gives for one count, which is the largest that the
server takes in. A larger one is left out, as a count that is missing."""

NAMES = {"new": ("input_tokens",),
         "cached": ("cache_read_tokens", "cache_read_input_tokens", "cached_tokens"),
         "written": ("cache_write_tokens", "cache_creation_input_tokens"),
         "output": ("output_tokens", "completion_tokens")}
"""The four counts of a line, each with the names under which a hook's `usage` can hold it. `new`
is the input that the provider did not have in its cache, `cached` what it read from there,
`written` what it put there for later, and `output` what the model wrote.

Hermes gives the first name of each row, and its `input_tokens` is the input without what was
read from the cache and without what was written there. The further names are what providers
call the same count. Hermes's `prompt_tokens` is not among the names of `new`: it is the whole
input, with the cached and the written part."""

CHATS, PASS, REPLIES, SCHEDULED = "chats", "daily_pass", "replies", "scheduled"
MEETINGS, SORTING = "meetings", "sorting"
"""What a request was for: a chat of the person, with the helpers that it sends off; the daily
pass; a look at what a colleague asked, for a reply; another scheduled run; the record of a meeting
soon after its end; the question to which workstream a task belongs."""

NOTED = 100
"""How many chats are kept in mind at the most that were begun for a purpose of their own
(`asked_for`). Such a chat makes its requests within minutes."""

ANSWERED, FAILED, LATE = "answered", "error", "time"
STATUS = {401: "sign_in", 403: "sign_in", 402: "limit", 429: "limit", 404: "model",
          408: LATE, 504: LATE, 400: "rejected", 413: "rejected", 422: "rejected"}
"""How a request ended that got no answer, by the status with which the provider refused it: the
provider refused the sign-in, its limit was reached, it does not have the model, it did not answer
in time, or it refused the request. A failure with another status or with none is `FAILED`,
unless the name of the error's class has `Timeout` in it, which is `LATE` as well."""

DIRECTORY, WAITS, DROPPED, UNATTRIBUTED = "usage", "waiting", "dropped", "unattributed"
"""The directory of the lines beside the server's state file, and three files in it whose size
in bytes is a number: the lines that lie there, the lines that were not written, and the
requests whose job could not be told. The server sets the size of the first after each look, and
reads the two others, whose numbers are of all jobs together."""

REQUESTS = ("post_api_request", "api_request_error", "post_auxiliary_call")
HOOKS = ("subagent_start", "subagent_stop", *REQUESTS)
"""The hooks of Hermes that count. Three are called for a request: when it was answered, when it
failed, and for each attempt of a side request, which Hermes makes beside a chat and for which it
calls neither of the other two. Two are called for a helper: when it is sent off, and when it has
ended."""

THREAD = "jobos-usage"
KEPT = "_jobos_usage_1"
"""The name of the thread, and the name under which `sys` holds what a process keeps of the
counting (`Kept`). A version of this module that keeps something else there, or hands the
thread something else, takes another name."""

_BYTES = getattr(os, "O_BINARY", 0)
_NO_LINK = getattr(os, "O_NOFOLLOW", 0)
"""How a file of the directory is opened: so that a byte is written as one byte, where Windows
would otherwise write a line end as two, and without following a link, where the system can
refuse one."""

JOB = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")
CHAT = re.compile(r"[A-Za-z0-9_.:-]{0,100}")
TASK = re.compile(r"[A-Za-z0-9_.:-]{0,60}")
NAMED = re.compile(r"[ -~]{0,100}")
"""The forms of the texts of a line: a job's short name as the server takes one, the identifier
of a chat, the name of a side request, and the name of a provider or of a model, which is of
printable characters of ASCII."""


def text(value, form: re.Pattern) -> str:
    """`value` where it is a text of the form `form`, and the empty text for everything else:
    nothing that a hook is given reaches a line in a form of its own."""
    return value if type(value) is str and form.fullmatch(value) else ""


def job(setting) -> str:
    """The job's short name from what the setting `job` holds, and the empty text where that
    names no job.

    One pair of double quotes around the name is taken off, as the tools take it off: `jobos
    hermes install` writes a name that Hermes would keep as a number or as a switch in quotes,
    and Hermes keeps that text with them.
    """
    if type(setting) is not str:
        return ""
    name = setting.strip()
    if name[:1] == '"' == name[-1:]:
        name = name[1:-1]
    return text(name, JOB)


def what(ctx) -> str:
    """What a request is for that is made where this is called. Hermes says which run of a cron
    job executes there: none is a chat, the runs of the plugin's own jobs for the daily pass, for
    the record of a meeting and for a look are known by their names, and every other run is a
    scheduled one. So is a run that Hermes cannot be asked for, or whose name it does not give:
    nobody watches such a request either."""
    try:
        run = ctx.current_cron_execution()
        if run is None:
            return CHATS
        if run.job_name == evening.NAME:
            return PASS
        if following.NAME_FORM.fullmatch(run.job_name):
            return MEETINGS
        return REPLIES if tasks.LOOK.fullmatch(run.job_name) else SCHEDULED
    except Exception:
        return SCHEDULED


def ended(status, kind) -> str:
    """How a request ended that failed with the status `status` and an error whose class is
    called `kind`. Either can be missing, or be something else than a number and a text."""
    word = STATUS.get(status) if type(status) is int else None
    if word is not None:
        return word
    return LATE if type(kind) is str and "Timeout" in kind else FAILED


def counts(usage) -> dict:
    """The four counts from what a hook is given as `usage`, a mapping or an object.

    Each count is taken from the first of its names that is there with a whole number from 0
    to `MOST`. A count without such a number is `None`, each of the four by itself: one that is
    missing is not 0, and the others are kept.
    """
    def number(name: str):
        try:
            value = usage[name] if isinstance(usage, Mapping) else getattr(usage, name)
        except Exception:
            return None
        return value if type(value) is int and 0 <= value <= MOST else None

    return {count: next((value for value in map(number, names) if value is not None), None)
            for count, names in NAMES.items()}


def how(hook: str, given: dict) -> str:
    """How the request ended for which Hermes called the hook `hook` with the keywords `given`.

    `post_api_request` is called for an answer, and `api_request_error` for a failure, with its
    status and with the error's class under `type` in `error`. `post_auxiliary_call` is called
    for each attempt of a side request, with a text in `error` and the class's name in
    `error_type` where the attempt failed.
    """
    error = given.get("error")
    kind = error.get("type") if type(error) is dict else given.get("error_type")
    if hook == "post_api_request" or (hook == "post_auxiliary_call" and error is None
                                      and kind is None):
        return ANSWERED
    return ended(given.get("status_code"), kind)


def line(hook: str, given: dict, name: str, word: str, chat: str) -> dict | None:
    """The line of one request: of the job `name`, made for `word` in the chat `chat`, for which
    Hermes called the hook `hook` with the keywords `given`. `None` where `name` is empty: a
    request whose job cannot be told has no line.

    The time is this computer's at the call, which Hermes makes when the answer or the failure
    has come. A request that failed has no counts, whatever the hook is given.
    """
    if not name:
        return None
    result = how(hook, given)
    return {"id": os.urandom(16).hex(), "job": name, "at": round(time.time(), 2), "what": word,
            "task": text(given.get("aux_task"), TASK) if hook == "post_auxiliary_call" else "",
            "chat": chat, "provider": text(given.get("provider"), NAMED),
            "model": text(given.get("model"), NAMED), "ended": result,
            **counts(given.get("usage") if result == ANSWERED else None)}


def place(state_file) -> str:
    """The directory of the lines: `usage` beside the file that the setting `state_file` names,
    which is the server's state file. The empty text where the setting names no file by its
    whole path: there is then nowhere to count."""
    if type(state_file) is not str or not os.path.isabs(state_file):
        return ""
    return os.path.join(os.path.dirname(state_file), DIRECTORY)


class Kept:
    """What one process keeps of the counting, for every load of this module.

    Hermes loads a plugin again in a process that runs on, and the module is then a new one
    whose own names are empty. The thread, the lines that wait for it, the helpers that are at
    work and the numbers that could not be written have to outlast that. So they are kept in
    one object, which every load finds under `KEPT` in `sys`. A later load can be of another
    copy of this module: it reads and writes these fields and calls nothing of this class.

    `helpers` has, for the session of each helper that is at work, the chat and the purpose
    that its requests count to, and the same for a chat of `asked_for`. `owed` has the bytes
    that still belong to a file of a directory, by the two of them.
    """

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.lines: queue.Queue = queue.Queue(WAITING)
        self.thread: threading.Thread | None = None
        self.helpers: dict = {}
        self.owed: dict = {}
        self.warned = False


def kept() -> Kept:
    """What this process keeps of the counting: made at the first call, and the same object at
    every later one, from every load of the module."""
    found = getattr(sys, KEPT, None)
    return found if found is not None else vars(sys).setdefault(KEPT, Kept())


def asked_for(chat: object, word: str) -> None:
    """Count the requests of a chat under this word. Hermes tells a hook nothing by which such a
    chat is known, so whoever knows it says so when it begins. The last `NOTED` chats of a word are
    kept in mind, beside the helpers."""
    held, chat = kept(), text(chat, CHAT)
    if chat:
        with held.lock:
            held.helpers[chat] = (chat, word)
            for old in [one for one, (_, its) in held.helpers.items() if its == word][:-NOTED]:
                del held.helpers[old]


def hand(directory: str, made: dict | None) -> None:
    """Have the line `made` written into `directory` and wait for that for `WAIT` seconds at
    most. Where `made` is `None`, the request has no line because its job cannot be told, and is
    counted there as such.

    This raises nothing. What the thread cannot take, because `WAITING` lines wait for it
    already or because it cannot be started, is counted as not written.
    """
    held, done = kept(), threading.Event()
    try:
        data = None if made is None else json.dumps(
            made, separators=(",", ":"), allow_nan=False).encode("ascii")
        _running(held)
        held.lines.put_nowait((directory, made and made["id"], data, done))
    except Exception:
        _owe(held, directory, UNATTRIBUTED if made is None else DROPPED, 1)
        return
    done.wait(WAIT)


def _running(held: Kept) -> None:
    """Start the thread, unless it runs."""
    with held.lock:
        if held.thread is None or not held.thread.is_alive():
            held.thread = threading.Thread(target=_work, args=(held,), name=THREAD, daemon=True)
            held.thread.start()


def _work(held: Kept) -> None:
    """The thread: settle one request after the other, and tell each caller when its own is
    settled. Nothing that goes wrong with one ends it. It ends where it is handed `None`."""
    while True:
        item = held.lines.get()
        if item is None:
            return
        directory, stem, data, done = item
        try:
            _settle(held, directory, stem, data)
        except Exception as error:
            _warn(held, f"its thread failed ({type(error).__name__})")
        finally:
            done.set()


def _settle(held: Kept, directory: str, stem: str | None, data: bytes | None) -> None:
    """Write the line of one request, or count the request: as one of no job where it has no
    line, and as not written where the line is too long, where `BOUND` lines lie there already,
    or where the disk refuses. What earlier requests could not count is counted with it."""
    case = UNATTRIBUTED if data is None else DROPPED
    try:
        _there(directory)
        if (data is not None and len(data) <= LONGEST
                and _size(os.path.join(directory, WAITS)) < BOUND):
            _line(directory, stem, data)
            case = WAITS
    except OSError as error:
        _warn(held, f"it cannot write into the directory `{DIRECTORY}` beside the server's "
                    f"state file ({type(error).__name__})")
    with held.lock:
        due = {name: held.owed.pop((directory, name), 0) for name in (DROPPED, UNATTRIBUTED)}
    due[case] = due.get(case, 0) + 1
    for name, number in due.items():
        try:
            number -= _add(directory, name, number) if number else 0
        except OSError:
            pass
        if number and name != WAITS:
            # The server sets the size of `waiting` itself, so only the two others are owed.
            _owe(held, directory, name, number)


def _owe(held: Kept, directory: str, name: str, number: int) -> None:
    """Keep in mind that `number` bytes more belong to the file `name` in `directory`. They are
    written with the next line, so that the file says at least how many cases there were."""
    with held.lock:
        held.owed[directory, name] = held.owed.get((directory, name), 0) + number


def _warn(held: Kept, why: str) -> None:
    """Say in the log that nothing is counted, and why: once for each process, whatever comes
    after. `why` names a setting or the class of an error, and never an error's own words."""
    with held.lock:
        if held.warned:
            return
        held.warned = True
    log.warning(f"JobOS cannot count the requests of this agent: {why}.")


def _there(directory: str) -> None:
    """Make the directory where it is missing and the one above it is there. The one above is
    the server's state directory and is never made here: a gateway that runs on after `jobos
    uninstall` still has this module, and would otherwise make that directory anew."""
    try:
        os.mkdir(directory, 0o700)
    except FileExistsError:
        pass


def _size(path: str) -> int:
    """The size of the file, and 0 where there is none. A link is not followed."""
    try:
        return os.lstat(path).st_size
    except FileNotFoundError:
        return 0


def _line(directory: str, stem: str, data: bytes) -> None:
    """Write a line as `stem.tmp` and move it to `stem.json`, so that a file of that name is
    always whole. The first name is made anew or not at all, which follows no link."""
    tmp = os.path.join(directory, stem + ".tmp")
    try:
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _BYTES, 0o600),
                  "wb") as out:
            out.write(data)
        os.replace(tmp, os.path.join(directory, stem + ".json"))
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _add(directory: str, name: str, number: int) -> int:
    """Add `number` bytes to the end of the file `name` there, which is made where it is missing,
    and return how many were added. Each addition goes to the end as it is then, so that two
    processes that add at once both count. Windows can lose one of two such additions, and the
    file then gives a number that is too small."""
    opened = os.open(os.path.join(directory, name),
                     os.O_WRONLY | os.O_APPEND | os.O_CREAT | _BYTES | _NO_LINK, 0o600)
    try:
        return os.write(opened, b"." * number)
    finally:
        os.close(opened)


def register(ctx, settings) -> None:
    """Have Hermes call this module for every request that the agent makes to a model.

    `settings` gives the plugin's settings as a mapping, read anew at each call. A hook reads
    them in its own call, while Hermes has the agent of the request at hand, and the thread is
    handed plain values. The job is the setting `job`: Hermes calls for a request the hooks of
    that agent's copy of the plugin alone, also where one gateway serves several agents.

    A helper asks in a session of its own, and Hermes tells it of no run. So when a helper is
    sent off, its session is noted with the chat and the purpose of whoever sent it, which for
    the helper of a helper is what was noted for the first one. The entry goes when the helper
    has ended, and none goes before that, however many there are.

    A hook returns `None` and raises nothing, whatever it is given. This function raises what
    Hermes raises where it refuses a hook. No hook counts before Hermes has taken them all: a
    count of some of the requests would be read as the count of all.
    """
    held, taken = kept(), []

    def hook(body):
        def called(**given) -> None:
            if not taken:
                return
            try:
                body(given)
            except Exception as error:
                _warn(held, f"a hook failed ({type(error).__name__})")
        return called

    def request(name: str):
        def body(given: dict) -> None:
            read = settings()
            directory = place(read.get("state_file"))
            if not directory:
                _warn(held, "its setting `state_file` names no file")
                return
            whose = job(read.get("job"))
            if not whose:
                _warn(held, "its setting `job` names no job")
            chat = text(given.get("session_id"), CHAT)
            with held.lock:
                noted = held.helpers.get(chat)
            chat, word = noted if noted is not None else (chat, what(ctx))
            hand(directory, line(name, given, whose, word, chat))
        return body

    def sent(given: dict) -> None:
        child = text(given.get("child_session_id"), CHAT)
        if child:
            parent, word = text(given.get("parent_session_id"), CHAT), what(ctx)
            with held.lock:
                held.helpers[child] = held.helpers.get(parent, (parent, word))

    def back(given: dict) -> None:
        with held.lock:
            held.helpers.pop(text(given.get("child_session_id"), CHAT), None)

    bodies = {"subagent_start": sent, "subagent_stop": back,
              **{name: request(name) for name in REQUESTS}}
    for name in HOOKS:
        ctx.register_hook(name, hook(bodies[name]))
    taken.append(True)
