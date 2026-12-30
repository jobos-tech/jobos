"""Questions to the person's own agent, asked on the server's page.

JobOS calls no model. A question goes to the Hermes agent that JobOS was given to for this job
(`jobos.hermes.known_agents`), and that agent answers it. The server starts the command `hermes` for
it, as the person would in a terminal, and writes the question to its standard input: every other
account of the computer can read what stands in a command line.

In such a chat the agent has the tools of JobOS and no others, as in its runs that nobody watches
(`evening.TOOLSETS`). What stood on a screen can hold a sentence that somebody wrote for an agent,
and a page that starts something is to be no way to a terminal or to a file. The chat works in a
directory of its own (`place`), which is empty, so that no file of wherever the server was started
is read into it. By that directory the plugin also knows that an answer is for the page
(`jobos.hermes_plugin.section`). What was typed reaches the agent as a question and never as a
command of Hermes (`BEFORE`).

Hermes keeps the chat, as it keeps every other one, and the next question goes on in it, by the
identifier that Hermes says at the end of an answer. A chat with a name cannot be used: Hermes makes
one for it with every tool of the agent, and refuses the toolsets then.

The server has the questions and the answers in memory alone, until it ends and for a day at the
longest. None of them is in the records, in a log or in an error. What the agent was given for a
question is in the record of what agents have read (`jobos.server.reads`), as it is for every chat,
and the page is told from there what the agent has read so far.

One question of a job is answered at a time, and for `LONGEST` seconds at the most. Each has a
thread that starts Hermes and waits for it, so no request waits for an agent.

The command is a client of Hermes's gateway, which works on after a client was killed, and what it
does then goes on taking from the person's plan. So Hermes is interrupted first, as Ctrl-C does it
in a terminal, and it ends the turn in the gateway then. That was seen where it prints the answer as
text (`-Q`); where it is asked for events it goes on, by its issue 142841. What has not ended
`SETTLES` seconds later is killed with all that it started, and so is every one on Windows, which
has no interrupt for a program without a window. The turn can be at work in the gateway then. So the
page says that it may go on taking from the plan (`GOES_ON`), and the next question begins a new
chat.

The gateway itself is not JobOS's to end. The command starts it where none runs, and the person's
own chats use it from then on (`_apart`).
"""

from __future__ import annotations

import contextlib
import logging
import os
import re
import select
import shutil
import signal
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple

from jobos import files, hermes_plugin, paths, programs, talk
from jobos.hermes_plugin import evening, section
from jobos.server.refused import Refused

LONGEST = 300.0
"""For how many seconds a question is answered at the most. The sentence for one that took longer
says the same in words."""

SETTLES = 12.0
"""How many seconds Hermes has to end after an interrupt. It waits for its gateway up to ten."""

KEPT = 24 * 3600.0
"""How many seconds after it was asked a question is held here at the longest, with its answer."""

MOST = 40
"""How many questions of a job are held at the most."""

CHARACTERS = 4000
"""How many characters a question has at the most."""

BEFORE = "Asked on JobOS's page: "
"""What the server writes before each question. Hermes takes a text that begins with `/` for one of
its commands, and a quick command of the person's settings then runs in a shell of its gateway,
whatever tools the chat has. So nothing that was typed stands at the beginning, whichever signs mean
something to Hermes there."""

ANSWER_BYTES = 64 * 1024
"""How much of an answer is taken, and as much of what Hermes says beside it."""

EVERY = 60.0
"""Seconds from one look for questions that are a day old to the next."""

LOOK = 0.1
"""How often, in seconds, it is looked whether Hermes has ended or is to end."""

SILENT = 45.0
"""After how many seconds in which the agent has read nothing the page says what that can mean. With
a model that answers, the whole answer took 3 to 18 of them where this was tried."""

REST = 0.5
"""For how many seconds the output of a program that has ended is read on, where something that it
started holds the output open."""

LOOKING, STOPPING, ANSWERED, STOPPED, FAILED = (
    "looking", "stopping", "answered", "stopped", "failed")
"""The states of a question. The first two are those of one that the agent is at."""

LATE = "late"

INSTALL, SIGN_IN, TERMINAL = "install", "sign_in", "terminal"

SAYS = {
    "no_agent": ("No agent has this job yet. This gives it to your Hermes agent:", INSTALL),
    "gone": ("Hermes is not on this computer any more. Install Hermes Agent again, and then give "
             "it this job:", INSTALL),
    "no_tools": ("Your agent has none of JobOS's tools any more. This gives them to it:", INSTALL),
    "other_job": ("Your agent looks into another job by now, so it was not asked. This sets it to "
                  "this job again:", INSTALL),
    "no_sign_in": ("Your agent's model needs a sign-in: there is none, or it was refused. This "
                   "signs your agent in:", SIGN_IN),
    "no_credit": ("The plan or the credit of your agent's model is used up for now. Ask again when "
                  "it is renewed, or add to it where you pay for it.", None),
    "busy": ("The service of your agent's model takes no more requests for the moment. Ask again "
             "in a few minutes.", None),
    "silent": ("It has read nothing so far. If that stays so, your agent does not reach its model: "
               "see whether this computer is online.", None),
    "no_network": ("Your agent read nothing in five minutes and was ended. It may not have reached "
                   "its model: see whether this computer is online, and ask again.", None),
    LATE: ("Your agent was at this for five minutes and was ended. Ask about less at once, such as "
           "one meeting or one hour.", None),
    "nothing": ("Your agent ended without an answer. In a terminal it says more of the reason:",
                TERMINAL),
    STOPPED: ("You stopped this question.", None),
}
"""What a person is told where there is no answer, or none yet, each with the one thing to do: a
sentence, and the command that stands behind it."""

GOES_ON = (" Hermes could not be interrupted, so it may be at work on this for a while longer, "
           "which takes from your plan.")
"""What stands behind the sentence for a question that was ended by killing Hermes's command."""

_REASONS = (
    ("no_sign_in", re.compile(r"not connected to any AI provider|has no model provider set|"
                              r"no usable credentials|sign in again|"
                              r"rejected your (?:saved )?(?:sign-in|API key)", re.IGNORECASE)),
    ("no_credit", re.compile(r"credits? exhaust|its usage limit resets|"
                             r"usage limit has been reached", re.IGNORECASE)),
    ("busy", re.compile(r"rate-limited every one|is rate-limiting requests|"
                        r"was overloaded on all|returned a server error on all|"
                        r"didn't respond in time on any", re.IGNORECASE)),
)
"""By what the words of Hermes are told apart when it ends without an answer, as Hermes Agent 1.1.2
writes them. The first one that fits holds. A network that is missing is none of them: Hermes waits
for it, for hours, and says nothing."""

CUT = "\n\n(The answer is longer. This is its beginning.)"

WINDOWS = files.WINDOWS

_ADDRESS = re.compile(r"/v1/owner/jobs/([^/]+)/questions(/stop)?")

_SERVICE = re.compile(r"/user@[0-9]+\.service/.*\.service$")
"""The group of processes of a service that the person's own systemd runs."""

_SESSION = re.compile(r"^session_id: ([A-Za-z0-9_][\w-]{0,99})\s*$", re.MULTILINE | re.ASCII)
"""The line in which Hermes names the chat, among what it says beside the answer."""

_NO_CHAT = "Session not found: "
"""What Hermes says where the chat that is to go on is not there any more."""

log = logging.getLogger("jobos.server")


def place(dirs: paths.Dirs) -> Path:
    """The directory in which the agent works while it answers a question of the page."""
    return dirs.state / section.PLACE


@dataclass
class _Question:
    number: int
    text: str
    at: float
    state: str = LOOKING
    answer: str = ""
    why: str = ""
    goes_on: bool = False
    """Whether Hermes may be at work on it although it is over here."""
    ended: float | None = None
    stop: threading.Event = field(default_factory=threading.Event)
    thread: threading.Thread | None = None

    def is_under_way(self) -> bool:
        return self.state in (LOOKING, STOPPING)


@dataclass
class _Chat:
    """The chat with an agent in which the questions of a job are asked."""

    agent: dict
    session: str = ""
    """The identifier under which Hermes keeps it, once Hermes has said it."""
    looked: tuple | None = None
    """How the agent's settings stood when they were last found to be for this job."""
    over: bool = False
    """Whether the next question begins another one: the turn before can be at work in this one
    still, or the chat itself is what is wrong."""


class _Ended(NamedTuple):
    """How a program ended: its status, what it printed and what it said beside it, `STOPPED` or
    `LATE` where it was ended here, and whether it had to be killed for that."""

    status: int | None
    out: bytes
    notes: str
    how: str = ""
    killed: bool = False


class Asking:
    """The questions of one server. `store` is its records and `dirs` are JobOS's directories."""

    def __init__(self, store, dirs: paths.Dirs):
        self._store, self._dirs = store, dirs
        self._guard = threading.Lock()      # held for a look at what is in memory alone
        self._asked: dict[str, list[_Question]] = {}
        self._chats: dict[str, _Chat] = {}
        self._numbers: dict[str, int] = {}
        self._over = False

    # What the page asks

    def told(self, job: str) -> dict:
        """What the page shows of a job: its `questions`, the oldest first, `hindered` where none
        can be asked now, with a sentence and the command that changes it, whether the job's chats
        are read (`chats`), and the command that has Hermes `forget` the chat. A question has a
        sentence as well where it has no answer, and where the agent has read nothing for long."""
        with self._guard:
            asked = self._fresh(job)
            told = [{"number": one.number, "question": one.text, "at": one.at, "state": one.state,
                     "answer": one.answer, "read": [],
                     **self._says(one.why, job, GOES_ON if one.goes_on else "")}
                    for one in asked]
            chat = self._chats.get(job)
        if asked and told[-1]["state"] in (LOOKING, STOPPING):
            told[-1]["read"] = self._read(job, asked[-1].at)
            if (told[-1]["state"] == LOOKING and not told[-1]["read"]
                    and self._store.clock() - asked[-1].at >= SILENT):
                told[-1].update(self._says("silent", job))
        return {"questions": told, "hindered": self._hindered(job),
                "chats": bool(self._store.tasks.reader(job)),
                "forget": self._forget_command(chat) if chat and chat.session else ""}

    def ask(self, job: str, text: object) -> None:
        """Ask the job's agent. Raises `Refused` for what is no question, where nobody can be asked,
        and while the agent is at the question before. No refusal repeats the question."""
        text = _cleaned(text)
        hindered = self._hindered(job)
        agent = self._agent(job)
        with self._guard:
            if self._over:
                raise Refused(503, "ending", "the server is ending")
            asked = self._fresh(job)
            if asked and asked[-1].is_under_way():
                raise Refused(409, "asking", "your agent is at the question before this one still. "
                                             "Wait for its answer, or stop it")
            if hindered:
                raise Refused(409, "hindered", hindered["says"], does=hindered["does"])
            chat = self._chats.get(job)
            if chat is None or chat.over or chat.agent != agent:
                chat = self._chats[job] = _Chat(agent)
            self._numbers[job] = self._numbers.get(job, 0) + 1
            one = _Question(self._numbers[job], text, self._store.clock())
            self._asked[job] = [*asked, one][-MOST:]
            one.thread = threading.Thread(target=self._work, args=(job, chat, one),
                                          name="jobos-question", daemon=True)
            one.thread.start()

    def stop(self, job: str, number: object) -> None:
        """Have the agent end the question of this number. Another one goes on: the page can show
        one that is over by now."""
        with self._guard:
            for one in self._asked.get(job, ()):
                if type(number) is int and one.number == number and one.is_under_way():
                    one.state = STOPPING
                    one.stop.set()

    # The life of the server

    def forget(self) -> None:
        """Let go of the questions that are a day old, and with the last of a job of its chat."""
        with self._guard:
            for job in list(self._asked):
                self._asked[job] = self._fresh(job)
                if not self._asked[job]:
                    del self._asked[job]
                    self._chats.pop(job, None)

    def end(self) -> None:
        """End every question with its program, and take no further one."""
        with self._guard:
            self._over = True
            under_way = [one for asked in self._asked.values() for one in asked
                         if one.is_under_way()]
        for one in under_way:
            one.stop.set()
        until = time.monotonic() + SETTLES + 2 * talk.END_SECONDS
        for one in under_way:
            one.thread.join(max(0.0, until - time.monotonic()))

    def run(self, stop: threading.Event, every: float) -> None:
        """Until `stop` is set, look every so many seconds for what is a day old. Then end what is
        under way."""
        while not stop.wait(every):
            self.forget()
        self.end()

    # What is known without asking anybody

    def _fresh(self, job: str) -> list[_Question]:
        oldest = self._store.clock() - KEPT
        return [one for one in self._asked.get(job, ()) if one.at > oldest or one.is_under_way()]

    def _agent(self, job: str) -> dict | None:
        """The Hermes agent that was given this job last."""
        # That module imports the server's, so it is looked up when it is needed.
        from jobos import hermes
        found = [agent for agent in hermes.known_agents(self._dirs) if agent["job"] == job]
        return found[-1] if found else None

    def _hindered(self, job: str) -> dict | None:
        """Why no question of this job can be asked, as far as that is seen without Hermes."""
        from jobos import accounts, connect
        agent = self._agent(job)
        if agent is None:
            names = [connect.AGENTS[one.agent].name for one in connect.entries(self._dirs)
                     if one.job == job]
            if names:
                names = list(dict.fromkeys(names))
                return {"says": f"{connect._in_a_row(names, 'and')} "
                                f"{'have' if names[1:] else 'has'} this job, and this page can ask "
                                "a Hermes agent alone. Ask your question there.", "does": ""}
            return self._says("no_agent", job)
        if not Path(agent["home"]).is_dir() or accounts.hermes_command() is None:
            return self._says("gone", job)
        return None

    def _says(self, why: str, job: str, more: str = "") -> dict:
        """The sentence for a word of `SAYS`, with what is to be said besides, and the command
        behind it. Both are empty without a word."""
        from jobos import hermes
        says, command = SAYS.get(why, ("", None))
        agent = self._agent(job) if command else None
        profile = f" --profile {agent['profile']}" if agent and agent["profile"] else ""
        return {"says": says + more, "does": {
            None: "",
            INSTALL: f"jobos hermes install {job}{profile}",
            SIGN_IN: f"jobos hermes sign-in{profile}",
            TERMINAL: hermes.by_hand(hermes._name(agent), "chat") if agent else "hermes chat",
        }[command]}

    def _forget_command(self, chat: _Chat) -> str:
        from jobos import hermes
        return hermes.by_hand(hermes._name(chat.agent), f"sessions delete {chat.session}")

    def _read(self, job: str, since: float) -> list[dict]:
        """What the server gave the agent for this job since a moment, in the order of reading. A
        line of `reads.Reads.asked` stands for what is alike. Another chat of the same agent leaves
        lines under the same name, and what it reads meanwhile stands among these."""
        days = self._store.reads.asked(job, [int(since), int(self._store.clock()) + 2])["days"]
        return [one for day in days for one in reversed(day["lines"])
                if one["agent"] == hermes_plugin.AGENT]

    # Asking Hermes

    def _work(self, job: str, chat: _Chat, one: _Question) -> None:
        """The thread of a question."""
        state, answer, why = FAILED, "", "nothing"
        try:
            state, answer, why = self._answered(job, chat, one)
        except Exception as error:      # whose words can repeat what somebody asked
            log.error("the agent of %s could not be asked a question of the page: %s", job,
                      type(error).__name__)
        with self._guard:
            one.state, one.answer, one.why = state, answer, why
            one.ended = self._store.clock()
            one.goes_on = chat.over and not answer
            chat.over = chat.over or why == "nothing"

    def _answered(self, job: str, chat: _Chat, one: _Question) -> tuple[str, str, str]:
        """Have the agent answer: the state of the question then, the answer, and a word of `SAYS`
        where there is none."""
        from jobos import accounts, hermes
        until = time.monotonic() + LONGEST
        found = accounts.hermes_command()
        if found is None:
            return FAILED, "", "gone"
        command = [*found, "-p", hermes._name(chat.agent)]
        env = _environment(chat.agent)
        where = files.private_dir(place(self._dirs))
        written = _written(chat.agent)
        if written is None or chat.looked != written:
            ended = _run([*command, "config", "get", "plugins", "--json"], "", env, where, until,
                         one.stop)
            if ended.how:
                return self._over_with(ended, job, one)
            why = self._unfit(job, ended)
            if why:
                return FAILED, "", why
            chat.looked = written
        command += ["chat", "-Q", "--query-file", "-", "--source", "tool", "--toolsets",
                    ",".join(evening.TOOLSETS)]
        while True:
            goes_on = ["--resume", chat.session] if chat.session else []
            ended = _run([*_apart(), *command, *goes_on], BEFORE + one.text, env, where, until,
                         one.stop)
            if not goes_on or not ended.status or _NO_CHAT not in ended.notes:
                break
            chat.session = ""       # the person has deleted it
        with self._guard:
            chat.session = _session_in(ended.notes) or chat.session
            chat.over = ended.killed
        answer = _text(ended.out)
        if ended.status == 0 and answer:
            return ANSWERED, answer, ""
        if ended.how:
            return self._over_with(ended, job, one)
        return FAILED, "", _reason(ended.notes + "\n" + answer) if ended.status else "nothing"

    def _over_with(self, ended: _Ended, job: str, one: _Question) -> tuple[str, str, str]:
        """The outcome of a question that was ended here."""
        if ended.how == STOPPED:
            return STOPPED, "", STOPPED
        return FAILED, "", LATE if self._read(job, one.at) else "no_network"

    def _unfit(self, job: str, ended: _Ended) -> str:
        """Why the agent is not to be asked, from what Hermes says of its plugins. It can have been
        set to another job since it was put on JobOS's list, and what it answered then would be of
        that job, on the page of this one."""
        from jobos import accounts, hermes
        kept = accounts._json(ended.out.decode("utf-8", "replace")) if ended.status == 0 else None
        if ended.status and hermes.NOT_SET not in ended.notes:
            return _reason(ended.notes)
        kept = kept if isinstance(kept, dict) else {}

        def named(key: str) -> bool:
            return isinstance(kept.get(key), list) and hermes.PLUGIN in kept[key]

        try:
            told = kept["entries"][hermes.PLUGIN]["settings"]
            own = str(self._dirs.state / "server.json")
            is_ours = (hermes_plugin.usage.job(told["job"]) == job
                       and hermes._is_own(told["state_file"], own))
        except (LookupError, TypeError):
            return "no_tools"
        if not named("enabled") or named("disabled"):
            return "no_tools"
        return "" if is_ours else "other_job"


def _cleaned(text: object) -> str:
    """A question as the agent is given it. Raises `Refused` where there is none."""
    if isinstance(text, str):
        # JSON can spell half of a pair, which is no character and has no bytes.
        text = text.encode("utf-16", "surrogatepass").decode("utf-16", "replace").strip()
        if len(text) > CHARACTERS:
            raise Refused(400, "bad_question", f"a question has {CHARACTERS:,} characters at the "
                                               "most")
        if any(sign.isprintable() and not sign.isspace() for sign in text):
            return text
    raise Refused(400, "bad_question", "a question is a text")


def _environment(agent: dict) -> dict[str, str]:
    """The environment in which `hermes` speaks for this agent, wherever the server was started.
    Hermes finds an agent by its name below the home that the variable names."""
    from jobos import accounts
    home = Path(agent["home"])
    root = home.parent.parent if home.parent.name == "profiles" else home
    return accounts._environment() | {"HERMES_HOME": str(root)}


def _apart(own: Path = Path("/proc/self/cgroup")) -> list[str]:
    """What stands before the command of a question, so that Hermes's gateway outlives this server.
    systemd ends whatever a service has started with the service, however far that went into the
    background: an update of JobOS would end the chats that the person has in the gateway. So a
    server that is a service of the person starts the command in a scope of its own. The command
    keeps its process number there, and its inputs and outputs."""
    try:
        groups = own.read_text().splitlines()
    except OSError:     # another system than Linux
        return []
    found = shutil.which("systemd-run")
    if not found or not any(_SERVICE.search(group) for group in groups):
        return []
    return [found, "--user", "--scope", "--collect", "--quiet",
            "--description=Hermes, asked on the page of JobOS", "--"]


def _written(agent: dict) -> tuple | None:
    """When the agent's settings were last written, as far as the system tells it."""
    try:
        found = os.stat(Path(agent["home"]) / "config.yaml")
    except OSError:
        return None
    return found.st_mtime_ns, found.st_size, found.st_ino


def _session_in(notes: str) -> str:
    """The identifier under which Hermes keeps the chat, or nothing where it has not said one."""
    found = _SESSION.findall(notes)
    return found[-1] if found else ""


def _text(out: bytes) -> str:
    """An answer as text, without what is written for a terminal and with one kind of line end."""
    text = out[:ANSWER_BYTES].decode("utf-8", "replace")
    text = "\n".join(talk._NOT_TEXT.sub("", line) for line in text.split("\n")).strip()
    return text + CUT if len(out) > ANSWER_BYTES else text


def _reason(said: str) -> str:
    """The word of `SAYS` for what Hermes said when it ended without an answer."""
    return next((why for why, words in _REASONS if words.search(said)), "nothing")


def _run(command: list[str], said: str, env: dict[str, str], where: Path, until: float,
         stop: threading.Event) -> _Ended:
    """Run a program that reads `said`, and return how it ended. It is ended where `stop` is set and
    at the moment `until` (`time.monotonic`)."""
    if stop.is_set():
        return _Ended(None, b"", "", STOPPED)
    # It leads a group of its own, which is what `talk.end_with_all` ends.
    child = subprocess.Popen(command, env=env, cwd=where, stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             start_new_session=True, **programs.quiet(),
                             **programs.of_the_person())
    how, killed = "", False
    try:
        out, notes = _Output(child.stdout), _Output(child.stderr)
        threading.Thread(target=_write, args=(child.stdin, said.encode("utf-8")),
                         name="jobos-question-in", daemon=True).start()
        while child.poll() is None and not how:
            if stop.wait(LOOK):
                how = STOPPED
            elif time.monotonic() >= until:
                how = LATE
        if how:
            killed = not _interrupted(child)
    finally:
        if child.poll() is None:
            talk.end_with_all(child)
    return _Ended(child.returncode, out.taken(), notes.taken().decode("utf-8", "replace"), how,
                  killed)


def _interrupted(child: subprocess.Popen) -> bool:
    """End a program as Ctrl-C does it in a terminal, which reaches all that it started. Returns
    whether it ended by that. Windows has no interrupt for a program without a window."""
    if WINDOWS:
        return False
    with contextlib.suppress(OSError):
        os.killpg(child.pid, signal.SIGINT)
    try:
        child.wait(SETTLES)
    except subprocess.TimeoutExpired:
        return False
    return True


def _write(stream, said: bytes) -> None:
    """Give a program its input. One that does not read holds up this thread and nobody else."""
    for step in (lambda: stream.write(said), stream.close):
        with contextlib.suppress(OSError, ValueError):
            step()


class _Output:
    """What a program writes to one of its outputs, up to a little more than `ANSWER_BYTES`. The
    rest is read and dropped, because a program whose output nobody reads waits for ever."""

    def __init__(self, stream):
        self._stream, self._kept = stream, bytearray()
        self._over = threading.Event()
        self._thread = threading.Thread(target=self._read, name="jobos-question-out", daemon=True)
        self._thread.start()

    def _read(self) -> None:
        with self._stream:
            while not self._over.is_set():
                # Windows cannot say of a pipe whether something has come.
                if not WINDOWS and not select.select([self._stream], [], [], LOOK)[0]:
                    continue
                came = os.read(self._stream.fileno(), 65536)
                if not came:
                    break
                self._kept += came[:max(0, ANSWER_BYTES + 1 - len(self._kept))]

    def taken(self) -> bytes:
        """All of it, once the program has ended. What it started can hold the output open, and is
        not waited for."""
        self._thread.join(REST)
        self._over.set()
        self._thread.join(2 * LOOK)
        return bytes(self._kept)


def owner(handler, method: str, path: str, query: str) -> tuple[int, dict] | None:
    """Answer the three requests about the questions of a job, and None for any other. The listener
    has let the request through its gate for the owner's addresses before, and a page key through to
    what `jobos.server.page` lets it read and change.

        GET  .../questions          what `Asking.told` gives
        POST .../questions          ask one, `{"question"}`, and the same with 201
        POST .../questions/stop     end the one with this `{"number"}`, and the same

    Every answer is sent as one of the page, whoever asks, so that nothing on its way keeps a copy.
    """
    match = _ADDRESS.fullmatch(path)
    if not match or method != "POST" and (method != "GET" or match[2]):
        return None
    handler.of_page = True
    asking = handler.service.asking
    job = handler.service.store.job(match[1])["slug"]
    if method == "GET":
        return 200, asking.told(job)
    body = handler._json()
    if match[2]:
        asking.stop(job, body.get("number"))
        return 200, asking.told(job)
    asking.ask(job, body.get("question"))
    if handler.service.present is not None:
        handler.service.present.ask(job)        # the agent is slower to ask than the recorder
    return 201, asking.told(job)


def start(asking: Asking, stop: threading.Event, every: float = EVERY) -> threading.Thread:
    """Run `Asking.run` in a thread of its own. Returns the thread, which ends once `stop` is set
    and no program of a question is left, and which the caller joins."""
    thread = threading.Thread(target=asking.run, args=(stop, every), name="jobos-asking",
                              daemon=True)
    thread.start()
    return thread
