"""Questions to the person's own agent, asked on the server's page and in the bot in Telegram.

JobOS calls no model. A question goes to the Hermes agent that JobOS was given to for this job
(`jobos.hermes.known_agents`), and that agent answers it. The server asks Hermes's gateway itself
for that (`jobos.server.gateway`). Where it cannot, because none runs for example, it starts the
command `hermes`, as the person would in a terminal, which takes some seconds to load. That one is
given the question at its standard input: every other account of the computer can read what stands
in a command line.

The page asks with `Asking.begin` and looks each second how its questions stand (`Asking.told`).
Every other part of the server asks with `Asking.ask`, which waits for the answer.

In such a chat the agent has the tools of JobOS and no others, as in its runs that nobody watches
(`evening.TOOLSETS`). What stood on a screen can hold a sentence that somebody wrote for an agent,
and a page that starts something is to be no way to a terminal or to a file. The chat works in a
directory of its own kind (`place`), which is empty, so that no file of wherever the server was
started is read into it. By that directory the plugin also knows where an answer is shown
(`jobos.hermes_plugin.section`), and which tools refuse in a chat whose answers somebody reads who
may not see the tasks of the job (`jobos.hermes_plugin.readers`). Where the gateway that runs may
not refuse them, such a question is not asked (`Asking._withholds`).

What was typed reaches the agent as a question and never as a command of Hermes (`BEFORE`). Nor does
Hermes put a file or a page into it that its words name (`marks.inert`), whoever asks and wherever:
what the owner asks about can be a message that somebody else wrote and that they paste or forward.

A picture that comes with a question is a file of the server's for as long as Hermes is asked, in a
directory apart from those of the chats, which stay empty.

Hermes keeps the chat, as it keeps every other one, and the next question goes on in it, by the
identifier that Hermes says with an answer. Each of the two ways goes on in the chats of the other.
The command can use no chat with a name: Hermes makes one for it with every tool of the agent, and
refuses the toolsets then.

The server has the questions and the answers in memory alone. Those of the page are there until it
ends and for a day at the longest, and every other one until who asked it has the answer. None of
them is in the records, in a log or in an error. What the agent was given for a question is in the
record of what agents have read (`jobos.server.reads`), as it is for every chat, and the page is
told from there what the agent has read so far.

One question of a chat is answered at a time, and `AT_ONCE` of a job. The others wait for their
turn, and one that a meeting waits for goes before them. A question of the page has a thread that
asks Hermes and waits for it, so no request waits for an agent.

A question that is stopped is ended in the gateway, because what that does goes on taking from the
person's plan. The gateway does it when it is asked to. The command is a client of the gateway,
which works on after a client was killed. So it is interrupted first, as Ctrl-C does it in a
terminal, and it ends the turn in the gateway then. That was seen where it prints the answer as text
(`-Q`); where it is asked for events it goes on, by its issue 142841. What has not ended `SETTLES`
seconds later is killed, and so is every command on Windows, which has no interrupt for a program
without a window. The turn can be at work in the gateway then. So the page says that it may go on
taking from the plan (`GOES_ON`), and the next question begins a new chat.

The gateway itself is not JobOS's to end. The command starts it where none runs, and the person's
own chats use it from then on (`_apart`, `talk.end_command`).
"""

from __future__ import annotations

import contextlib
import functools
import logging
import math
import os
import re
import secrets
import select
import shutil
import signal
import subprocess
import threading
import time
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple

from jobos import files, hermes_plugin, paths, programs, talk
from jobos.hermes_plugin import evening, marks, readers, section
from jobos.server import gateway
from jobos.server.refused import Refused

PAGE = "page"
"""The key of the chat in which the questions of the page are asked."""

LONGEST = 300.0
"""For how many seconds a question of the page is answered at the most. The sentence for one that
took longer says the same in words."""

SECONDS = LONGEST
"""The same for a question of another part that names no time of its own."""

AT_ONCE = 2
"""How many questions of a job are answered at the same time at the most, each in another chat."""

SETTLES = 12.0
"""How many seconds Hermes has to end after an interrupt. It waits for its gateway up to ten."""

KEPT = 24 * 3600.0
"""How many seconds after it was asked a question is held here at the longest, with its answer."""

MOST = 40
"""How many questions of a job are held at the most."""

CHARACTERS = 4000
"""How many characters a question of the page has at the most."""

WRITTEN = 100_000
"""How many a question of another part has, which can put the transcript of a meeting beside it."""

BEFORE = "Asked on JobOS's page: "
IN_BOT = "Asked in JobOS's bot: "
"""What the server writes before each question. Hermes takes a text that begins with `/` for one of
its commands, and a quick command of the person's settings then runs in a shell of its gateway,
whatever tools the chat has. So nothing that was typed stands at the beginning, whichever signs mean
something to Hermes there. It takes a path at the beginning for a file to be attached, too."""

SOURCE = "tool"
"""The source under which Hermes keeps a chat. By it Hermes leaves the chat out of the person's own
lists, and out of what the command goes on in when it is called with `-c`."""

PICTURES = "asked"
"""The name of the directory in the state directory in which a picture lies while Hermes is
asked."""

FORMS = ((rb"\xff\xd8\xff", ".jpg"), (rb"\x89PNG\r\n\x1a\n", ".png"), (rb"RIFF.{4}WEBP", ".webp"))
"""By what a picture is known, and the ending by which Hermes knows it."""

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
"""The states of a question. The first two are those of one that is not over."""

HINDERED, BUSY = "hindered", "busy"
"""The states that `Asking.ask` has besides the last three of these, both for a question that the
agent was not asked: nobody can be asked, or it is no question, and the chat is at another one."""

LATE = "late"

INSTALL, SIGN_IN, TERMINAL, RESTART, MODEL = "install", "sign_in", "terminal", "restart", "model"

WINDOWS = files.WINDOWS


def _no_gateway(windows: bool) -> str:
    """The sentence for `no_gateway`. Where no service is installed, the `restart` of Hermes Agent
    1.1.2 runs the gateway in the terminal in which it stands, and on Windows apart from it."""
    ends = "" if windows else ", otherwise it ends with its window"
    return ("Hermes's gateway does not run, or was started before your agent got JobOS's present "
            "tools. People can read along here who may not see the tasks of this job, and only a "
            "gateway with these tools keeps them back. With hermes -p default gateway install it "
            f"starts by itself{ends}. On the computer with the server:")


SAYS = {
    "no_agent": ("No agent has this job yet. This gives it to your Hermes agent:", INSTALL),
    "second_job": ("No agent has this job yet, and your Hermes agent works for another one. With "
                    "hermes profile create JOB you make one for this job, and this gives it the "
                    "job:", INSTALL),
    "gone": ("Hermes is not on this computer any more. Install Hermes Agent again, and then give "
             "it this job:", INSTALL),
    "no_tools": ("Your agent has none of JobOS's tools any more. This gives them to it:", INSTALL),
    "other_job": ("Your agent looks into another job by now, so it was not asked. This sets it to "
                  "this job again:", INSTALL),
    "no_sign_in": ("Your agent's model needs a sign-in: there is none, or it was refused. This "
                   "signs your agent in:", SIGN_IN),
    "no_key": ("Your agent's model needs a key or a sign-in at its provider: there is none, or it "
               "was refused. This asks you for a new one:", MODEL),
    "no_model": ("Your agent's model is not available from its provider. This chooses another one:",
                 MODEL),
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
    "ended": ("The JobOS server was ended while your agent was at this. Ask again once it runs.",
              None),
    "waits": ("Your agent is at other questions of this job. This one comes when one of them is "
              "over.", None),
    "open": ("This was not asked. The owner and the admins of this bot alone may see the tasks and "
             "the replies of this job, and JobOS cannot tell that the agent which runs now would "
             "keep them back. The owner starts Hermes's gateway anew for that, and updates Hermes "
             "first where it was done before:", RESTART),
    "no_gateway": (_no_gateway(WINDOWS), RESTART),
    "old_gateway": ("Hermes's gateway has not loaded JobOS's present tools. This starts it anew:",
                    RESTART),
}
"""What a person is told where there is no answer, or none yet, each with the one thing to do: a
sentence, in which `JOB` stands for the short name of the job, and the command behind it."""

GOES_ON = (" Hermes could not be interrupted, so it may be at work on this for a while longer, "
           "which takes from your plan.")
"""What stands behind the sentence for a question that had to be ended without the gateway."""

_REASONS = (
    ("no_sign_in", re.compile(r"not connected to any AI provider|has no model provider set|"
                              r"no API keys or providers found|no usable credentials|sign in again|"
                              r"no (?:[a-z ]{1,40} )?credentials (?:stored|found|available)|"
                              r"rejected your (?:saved )?(?:sign-in|API key)", re.IGNORECASE)),
    ("no_credit", re.compile(r"credits? exhaust|its usage limit resets|"
                             r"usage limit has been reached", re.IGNORECASE)),
    ("busy", re.compile(r"rate-limited every one|is rate-limiting requests|"
                        r"was overloaded on all|returned a server error on all|"
                        r"didn't respond in time on any", re.IGNORECASE)),
    ("no_model", re.compile(r"'[^'\n]+' isn't available on |Unknown provider '")),
)
"""By what the words of Hermes are told apart when it ends without an answer, as Hermes Agent 1.1.2
writes them. The first one that fits holds. A network that is missing is none of them: Hermes waits
for it, for hours, and says nothing."""

_MODEL = re.compile(r"'([\w.:/@+-]{1,120})' isn't available on ", re.ASCII)
"""How Hermes names the model that its provider does not have. It has the words `the current model`
where it knows no name."""

_STATUS = re.compile(r"(?:^|: )HTTP (\d{3}): ", re.MULTILINE)
"""How Hermes names the status with which a provider refused a request, before the words of the
provider. Of a run that it began by itself it keeps these alone, and has no words of its own."""

LIMITS = ("no_credit", "busy")
"""The words of `SAYS` for a limit of the model's service, of which Hermes can say when it ends."""

_RESETS = re.compile(r"Limit resets at \d{1,2}:\d\d \(in (?:(\d{1,3})h )?(\d{1,2})m\)")
"""How Hermes Agent 1.1.2 says when a limit ends: by the clock of this computer, and in how long."""

CUT = "\n\n(The answer is longer. This is its beginning.)"

_ADDRESS = re.compile(r"/v1/owner/jobs/([^/]+)/questions(/stop)?")

_SERVICE = re.compile(r"/user@[0-9]+\.service/.*\.service$")
"""The group of processes of a service that the person's own systemd runs."""

_SESSION = re.compile(r"^session_id: ([A-Za-z0-9_][\w-]{0,99})\s*$", re.MULTILINE | re.ASCII)
"""The line in which Hermes names the chat, among what it says beside the answer."""

_NO_CHAT = "Session not found: "
"""What Hermes says where the chat that is to go on is not there any more."""

log = logging.getLogger("jobos.server")


def place(dirs: paths.Dirs, kind: str = section.PLACE) -> Path:
    """The directory in which the agent works while it answers a question of the page, or one of
    another kind of chat (`section.PLACES`)."""
    return dirs.state / kind


class Answer(NamedTuple):
    """What came of a question that somebody waited for."""

    state: str
    """`ANSWERED`, `STOPPED`, `FAILED`, `HINDERED` or `BUSY`."""

    answer: str
    """The words of the agent, empty where there are none."""

    sentence: str
    """What a person reads where there is no answer: why, and what they can do."""


@dataclass
class _Question:
    number: int
    text: str
    at: float
    chat: str = PAGE
    first: bool = False
    """Whether it goes before the others that wait."""
    seconds: float | None = None
    """Its own longest time, None for `LONGEST`."""
    picture: bytes | None = None
    began: float | None = None
    """When it was its turn."""
    state: str = LOOKING
    answer: str = ""
    why: str = ""
    model: str = ""
    """The model that is not available, where Hermes has named it."""
    goes_on: bool = False
    """Whether Hermes may be at work on it although it is over here."""
    ended: float | None = None
    turn: threading.Event = field(default_factory=threading.Event)
    stop: threading.Event = field(default_factory=threading.Event)
    over: threading.Event = field(default_factory=threading.Event)
    thread: threading.Thread | None = None

    def is_under_way(self) -> bool:
        return self.state in (LOOKING, STOPPING)


@dataclass
class _Chat:
    """A chat with an agent in which questions of a job are asked."""

    agent: dict
    place: str = section.PLACE
    """The directory of `section.PLACES` in which it works."""
    session: str = ""
    """The identifier under which Hermes keeps it, once Hermes has said it."""
    over: bool = False
    """Whether the next question begins another one: the turn before can be at work in this one
    still, or the chat itself is what is wrong."""
    written: tuple | None = None
    """When the agent's settings were last written as it began (`_written`). Hermes keeps the model
    of a chat, and the person can have chosen another one since."""
    refused: bool = False
    """Whether the last question met a sign-in that is refused or a credit that is used up. The next
    one begins another chat then, where the settings were written since this one began."""


class _Ended(NamedTuple):
    """How a program ended: its status, what it printed and what it said beside it, `STOPPED` or
    `LATE` where it was ended here, and whether it had to be killed for that. An answer of the
    gateway itself is told in the same words (`_at_the_gateway`)."""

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
        self._asked: dict[str, list[_Question]] = {}        # those of the page, by their job
        self._under_way: dict[str, list[_Question]] = {}    # those of every chat that are not over
        self._chats: dict[tuple[str, str], _Chat] = {}      # by the job and the key of the chat
        self._numbers: dict[str, int] = {}
        self._fit: dict[str, tuple] = {}
        """How the settings of a job's agent stood when they were last found to be for this job."""
        self._pictures: set[str] = set()    # the files that Hermes is given just now
        self._looking = threading.Lock()    # held while Hermes says what an agent is set to
        self._ahead: threading.Thread | None = None     # which has it say that before a question
        self._ending = threading.Event()
        self._over = False
        self._sweep()

    # What the page asks

    def told(self, job: str) -> dict:
        """What the page shows of a job: its `questions`, the oldest first, `hindered` where none
        can be asked now, with a sentence and the command that changes it, whether the job's chats
        are read (`chats`), and the command that has Hermes `forget` the chat. A question has a
        sentence as well where it has no answer, where it waits for its turn, and where the agent
        has read nothing for long."""
        with self._guard:
            asked = self._fresh(job)
            told = [{"number": one.number, "question": one.text, "at": one.at, "state": one.state,
                     "answer": one.answer, "read": [], **self._outcome(job, one)}
                    for one in asked]
            chat = self._chats.get((job, PAGE))
            began = asked[-1].began if asked else None
        if asked and told[-1]["state"] in (LOOKING, STOPPING) and began is not None:
            told[-1]["read"] = self._read(job, began)
            if (told[-1]["state"] == LOOKING and not told[-1]["read"]
                    and self._store.clock() - began >= SILENT):
                told[-1].update(self._says("silent", job))
        return {"questions": told, "hindered": self.hindered(job),
                "chats": bool(self._store.tasks.reader(job)),
                "forget": self._forget_command(chat) if chat and chat.session else ""}

    def begin(self, job: str, text: object) -> None:
        """Ask the job's agent a question of the page. Raises `Refused` for what is no question,
        where nobody can be asked, and while the agent is at the question before. No refusal repeats
        the question."""
        text = _cleaned(text, CHARACTERS)
        with self._put(job, _Question(0, text, 0.0)) as (one, chat):
            self._asked[job] = [*self._fresh(job), one][-MOST:]
            one.thread = threading.Thread(target=self._work, args=(job, chat, one),
                                          name="jobos-question", daemon=True)
            one.thread.start()

    def stop(self, job: str, number: object) -> None:
        """Have the agent end the question of the page with this number. Another one goes on: the
        page can show one that is over by now."""
        with self._guard:
            for one in self._asked.get(job, ()):
                if type(number) is int and one.number == number:
                    self._stop(one)

    # What the other parts ask

    def ask(self, job: str, chat: str, text: str, picture: bytes | None = None,
            seconds: float = SECONDS, reads: bool = False, first: bool = False) -> Answer:
        """Ask the job's agent and wait for what comes of it, in a thread that has the time.

        `chat` is a key, such as "bot:7" or "meeting:12". Each key has a chat with the agent of its
        own for as long as the server runs, and its questions follow on each other. `picture` is a
        JPEG, a PNG or a WebP that the agent looks at, and `seconds` is the longest time, which
        counts from the turn of the question on. `reads` is for whoever may not see the tasks and
        the replies of the job, and so for each chat that such a one reads too: the tools for these
        refuse in it. `first` has the question go before the others of the job that wait, as one
        whose answer is of no use in a minute.

        Never raises for what a person can do something about: the sentence of the answer says it.
        """
        try:
            text = _cleaned(text, WRITTEN)
            if picture is not None:
                _ending(picture)
            with self._put(job, _Question(0, text, 0.0, chat, first, seconds, picture),
                           section.FOR_READERS if reads else section.IN_BOT) as (one, its):
                pass
        except Refused as refused:
            return Answer(BUSY if refused.code == "asking" else HINDERED, "",
                          sentence(str(refused), refused.more.get("does", "")))
        self._work(job, its, one)
        return Answer(one.state, one.answer, sentence(**self._outcome(job, one)))

    def leave(self, job: str, chat: str) -> None:
        """Let go of a chat that is over: the next question under its key begins another one."""
        with self._guard:
            self._chats.pop((job, chat), None)

    def interrupt(self, job: str, chat: str) -> bool:
        """Have the agent end the question that this chat is at. False where it is at none."""
        with self._guard:
            found = [one for one in self._under_way.get(job, ()) if one.chat == chat]
            for one in found:
                self._stop(one)
        return bool(found)

    @staticmethod
    def _stop(one: _Question) -> None:
        if one.is_under_way():
            one.state = STOPPING
            one.stop.set()

    @contextlib.contextmanager
    def _put(self, job: str, one: _Question,
             kind: str = section.PLACE) -> Iterator[tuple[_Question, _Chat]]:
        """Take a question, with the chat for it, which works in the directory `kind`. What is done
        with it inside is done before anybody else can look. Raises `Refused`."""
        hindered, agent = self.hindered(job), self._agent(job)
        with self._guard:
            if self._over:
                raise Refused(503, "ending", "the server is ending")
            waiting = self._under_way.setdefault(job, [])
            if any(other.chat == one.chat for other in waiting):
                raise Refused(409, "asking", "your agent is at the question before this one still. "
                                             "Wait for its answer, or stop it")
            if hindered:
                raise Refused(409, "hindered", hindered["says"], does=hindered["does"])
            chat = self._chats.get((job, one.chat))
            if chat is None or chat.over or (chat.agent, chat.place) != (agent, kind) \
                    or chat.refused and chat.written != _written(agent):
                chat = self._chats[job, one.chat] = _Chat(agent, kind)
            one.number = self._numbers[job] = self._numbers.get(job, 0) + 1
            one.at = self._store.clock()
            waiting.append(one)
            self._give_places(job)
            yield one, chat

    def _give_places(self, job: str) -> None:
        """Have those that wait begin, in their order, as long as there are places. The caller holds
        the guard."""
        waiting = [one for one in self._under_way[job] if one.began is None]
        free = AT_ONCE - (len(self._under_way[job]) - len(waiting))
        for one in sorted(waiting, key=lambda one: (not one.first, one.number))[:free]:
            one.began = self._store.clock()
            one.turn.set()

    # The life of the server

    def forget(self) -> None:
        """Let go of the questions of the page that are a day old, and with the last of a job of
        their chat. What nobody uses any more of the files beside them goes too."""
        with self._guard:
            for job in list(self._asked):
                self._asked[job] = self._fresh(job)
                if not self._asked[job]:
                    del self._asked[job]
                    self._chats.pop((job, PAGE), None)
        self._sweep()

    def end(self) -> None:
        """End every question with its program, and take no further one."""
        with self._guard:
            self._over = True
            under_way = [one for waiting in self._under_way.values() for one in waiting]
        self._ending.set()
        for one in under_way:
            one.stop.set()
        until = time.monotonic() + SETTLES + 2 * talk.END_SECONDS
        for one in under_way:
            one.over.wait(max(0.0, until - time.monotonic()))
        if self._ahead is not None:
            self._ahead.join(max(0.0, until - time.monotonic()))

    def run(self, stop: threading.Event, every: float) -> None:
        """Until `stop` is set, look every so many seconds for what is a day old. Then end what is
        under way."""
        while not stop.wait(every):
            self.forget()
        self.end()

    def _sweep(self) -> None:
        """Delete the pictures that belong to no question, as a server leaves one that is ended in
        the middle, and the marks of processes that are gone (`readers`)."""
        # That module imports the listener, and that one imports this one.
        from jobos.server import running

        def is_of_nobody(path: Path) -> bool:
            if path.parent.name == PICTURES:
                return str(path) not in self._pictures
            process = path.name.rpartition("-")[2]
            return process.isdecimal() and not running.alive(int(process))

        for name in (PICTURES, readers.PLACE):
            for path in (self._dirs.state / name).glob("*"):
                with contextlib.suppress(OSError):
                    if is_of_nobody(path):
                        files.remove(path)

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

    def _marked(self, agent: dict) -> bool | None:
        """Whether the plugin of the gateway that answers for this agent has left its mark, so that
        it refuses what the present one does (`readers`). None where no gateway runs. The gateway of
        the agent itself answers, and where none runs, the one that Hermes runs for all agents."""
        from jobos import hermes
        name, gateways = hermes._name(agent), hermes._gateways(agent)
        process = gateways.get(name) or gateways.get("default")
        return (self._dirs.state / readers.PLACE / readers.mark(name, process)).is_file() \
            if process else None

    def _withholds(self, agent: dict) -> bool:
        """Whether a gateway is known to refuse the tasks of the job in a chat for `reads`."""
        return bool(self._marked(agent))

    def hindered(self, job: str, reads: bool = False) -> dict | None:
        """Why no question of this job can be asked, as far as that is seen without Hermes: a
        sentence (`says`) and the command that changes it (`does`). None where one can. `reads` is
        for a part whose questions are asked with it (`ask`), which a gateway has to run for."""
        from jobos import accounts, connect, hermes
        agent = self._agent(job)
        if agent is None:
            names = [connect.AGENTS[one.agent].name for one in connect.entries(self._dirs)
                     if one.job == job]
            if names:
                names = list(dict.fromkeys(names))
                return {"says": f"{connect._in_a_row(names, 'and')} "
                                f"{'have' if names[1:] else 'has'} this job, and from here JobOS "
                                "can ask a Hermes agent alone. Ask your question there.",
                        "does": ""}
            # Two commands give the job an agent of its own, and leave the other one where it is.
            two = len(hermes.gives(self._dirs, job)) > 1
            return self._says("second_job" if two else "no_agent", job)
        if not Path(agent["home"]).is_dir() or accounts.hermes_command() is None:
            return self._says("gone", job)
        return self._says("no_gateway", job) if reads and not self._withholds(agent) else None

    def _says(self, why: str, job: str, more: str = "") -> dict:
        """The sentence for a word of `SAYS`, with what is to be said besides, and the command
        behind it. Both are empty without a word. Where the agent's settings name a provider that is
        none of a plan, `no_sign_in` is said as `no_key`: the sign-in of JobOS leads to a plan."""
        from jobos import accounts, hermes
        from jobos.server import agent_state

        says, command = SAYS.get(why, ("", None))
        agent = self._agent(job) if command else None
        if why == "no_sign_in" and agent and not accounts.is_of_a_plan(
                agent_state._under(Path(agent["home"]), "model").get("provider")):
            says, command = SAYS["no_key"]
        if why == "old_gateway":
            says = says.replace("anew:", f"anew{hermes.in_its_terminal()}:")
        return {"says": says.replace("JOB", job) + more, "does": {
            None: "",
            INSTALL: self.install(job) if command else "",
            SIGN_IN: f"jobos hermes sign-in{_profile(agent)}",
            TERMINAL: hermes.by_hand(hermes._name(agent), "chat") if agent else "hermes chat",
            MODEL: hermes.by_hand(hermes._name(agent), "model") if agent else "hermes model",
            RESTART: hermes.by_hand("default", "gateway restart"),
        }[command]}

    def install(self, job: str) -> str:
        """The command that gives the job to the agent that has it, or to one that has no other
        (`jobos.hermes.gives`)."""
        from jobos import hermes
        return hermes.gives(self._dirs, job)[-1]

    def _outcome(self, job: str, one: _Question) -> dict:
        """What `_says` gives for a question as it stands."""
        waits = one.state == LOOKING and one.began is None
        told = self._says("waits" if waits else one.why, job, GOES_ON if one.goes_on else "")
        if one.seconds is not None:
            told["says"] = told["says"].replace(_in_minutes(SECONDS), _in_minutes(one.seconds))
        if one.why == "no_model" and one.model:
            told["says"] = told["says"].replace("agent's model", f"agent's model {one.model}")
        return told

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
        """What is done for a question, from its wait for its turn to its end."""
        state, answer, why = FAILED, "", "nothing"
        try:
            state, answer, why = (self._answered(job, chat, one) if _comes(one) else
                                  (STOPPED, "", STOPPED))
        except Exception as error:      # whose words can repeat what somebody asked
            log.error("the agent of %s could not be asked a question of the %s: %s", job,
                      "page" if one.chat == PAGE else "bot", type(error).__name__)
        # The gateway can have ended by now, and what it was at with it.
        goes_on = chat.over and not answer and self._has_a_gateway(chat.agent)
        with self._guard:
            is_theirs = one.state == STOPPING or not self._over
            one.state, one.answer = state, answer
            one.why = why if why != STOPPED or is_theirs else "ended"
            one.ended = self._store.clock()
            one.goes_on = goes_on
            chat.over = chat.over or why in ("nothing", "no_model")     # Hermes keeps its model
            chat.refused = why in ("no_sign_in", "no_credit")
            self._under_way[job].remove(one)
            self._give_places(job)
        one.over.set()

    @staticmethod
    def _has_a_gateway(agent: dict) -> bool:
        from jobos import hermes
        return bool(hermes._gateways(agent))

    def _answered(self, job: str, chat: _Chat, one: _Question) -> tuple[str, str, str]:
        """Have the agent answer: the state of the question then, the answer, and a word of `SAYS`
        where there is none."""
        from jobos import accounts, hermes
        until = time.monotonic() + (LONGEST if one.seconds is None else one.seconds)
        found = accounts.hermes_command()
        if found is None:
            return FAILED, "", "gone"
        if why := self._looked_up(job, chat.agent, until, one.stop):
            return FAILED, "", why
        if chat.place == section.FOR_READERS and not self._withholds(chat.agent):
            return FAILED, "", "open"
        where = files.private_dir(place(self._dirs, chat.place))
        said = marks.inert((BEFORE if one.chat == PAGE else IN_BOT) + one.text)
        written = _written(chat.agent)
        chat.written = chat.written if chat.session else written
        ended = _at_the_gateway(chat.agent, where, said, chat.session, evening.TOOLSETS, until,
                                one.stop, one.picture)
        if ended is None:
            command = [*found, "-p", hermes._name(chat.agent), "chat", "-Q", "--query-file", "-",
                       "--source", SOURCE, "--toolsets", ",".join(evening.TOOLSETS)]
            env = _environment(chat.agent)
            with self._as_a_file(one.picture) as attached:
                while True:
                    goes_on = ["--resume", chat.session] if chat.session else []
                    chat.written = chat.written if goes_on else written
                    ended = _run([*_apart(), *command, *attached, *goes_on], said, env, where,
                                 until, one.stop)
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
        if not ended.status:
            return FAILED, "", "nothing"
        said = f"{ended.notes}\n{answer}"
        named = _MODEL.search(said)
        one.model = named[1] if named else ""
        return FAILED, "", _reason(said)

    def _looked_up(self, job: str, agent: dict, until: float, stop: threading.Event) -> str:
        """Have Hermes say what the settings of an agent hold of the plugins, where they were
        written anew since it said so last. Returns a word of `SAYS` where the agent is not to be
        asked about this job. Where that was not found out in time it returns nothing, because the
        question is over then as well."""
        while not self._is_fit(job, agent) and not stop.is_set() and time.monotonic() < until:
            # One at a time: whoever comes second takes what the first has found.
            if self._looking.acquire(timeout=LOOK):
                try:
                    if not self._is_fit(job, agent):
                        return self._looks(job, agent, until, stop)
                finally:
                    self._looking.release()
        return ""

    def _is_fit(self, job: str, agent: dict) -> bool:
        written = _written(agent)
        return written is not None and self._fit.get(job) == (agent, written)

    def _looks(self, job: str, agent: dict, until: float, stop: threading.Event) -> str:
        from jobos import accounts, hermes
        written = _written(agent)
        ended = _run([*(accounts.hermes_command() or ()), "-p", hermes._name(agent), "config",
                      "get", "plugins", "--json"], "", _environment(agent),
                     files.private_dir(place(self._dirs)), until, stop)
        if ended.how:
            return ""
        why = self._unfit(job, ended)
        if not why:
            self._fit[job] = agent, written
        return why

    def look_up(self, job: str) -> None:
        """Have the settings of the job's agent looked up now, and its gateway load what a question
        needs, because somebody may ask soon. The first question waits for a program of Hermes
        otherwise after a change of the settings, and for the gateway after its start. Returns at
        once."""
        from jobos import accounts
        agent = self._agent(job)
        with self._guard:
            if agent is None or self._over or accounts.hermes_command() is None \
                    or self._ahead is not None and self._ahead.is_alive():
                return
            self._ahead = threading.Thread(target=self._looks_ahead, args=(job, agent),
                                           name="jobos-question-settings", daemon=True)
            self._ahead.start()

    def _looks_ahead(self, job: str, agent: dict) -> None:
        with contextlib.suppress(OSError):      # a question meets the same, and says so
            if not self._looked_up(job, agent, time.monotonic() + LONGEST, self._ending):
                # On its own, because one that hangs is to hold up no look for the next call.
                threading.Thread(target=gateway.warm,
                                 args=(Path(agent["home"]), self._ending.is_set),
                                 name="jobos-question-gateway", daemon=True).start()

    @contextlib.contextmanager
    def _as_a_file(self, picture: bytes | None) -> Iterator[list[str]]:
        """The options that give Hermes a picture, which is a file for as long as they are used.
        `hermes` reads it itself and hands it to its gateway. One that cannot be deleted just then
        goes with a later look (`_sweep`)."""
        if picture is None:
            yield []
            return
        path = str(files.private_dir(self._dirs.state / PICTURES)
                   / f"{secrets.token_hex(4)}{_ending(picture)}")
        self._pictures.add(path)        # before it is there, or a look could take it away
        try:
            with open(path, "xb", opener=lambda name, flags: os.open(name, flags, 0o600)) as file:
                file.write(picture)
            yield ["--image", path]
        finally:
            self._pictures.discard(path)
            with contextlib.suppress(OSError):
                files.remove(path)

    def _over_with(self, ended: _Ended, job: str, one: _Question) -> tuple[str, str, str]:
        """The outcome of a question that was ended here."""
        if ended.how == STOPPED:
            return STOPPED, "", STOPPED
        return FAILED, "", LATE if self._read(job, one.began) else "no_network"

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


def _profile(agent: dict | None) -> str:
    """The option by which a command of JobOS knows an agent, with a space in front."""
    return f" --profile {agent['profile']}" if agent and agent["profile"] else ""


def _comes(one: _Question) -> bool:
    """Wait until it is the turn of a question. False where it was stopped before that."""
    while not one.turn.wait(LOOK):
        if one.stop.is_set():
            return False
    return True


def _cleaned(text: object, most: int) -> str:
    """A question as the agent is given it. Raises `Refused` where there is none, or one of more
    than `most` characters."""
    if isinstance(text, str):
        # JSON can spell half of a pair, which is no character and has no bytes.
        text = text.encode("utf-16", "surrogatepass").decode("utf-16", "replace").strip()
        if len(text) > most:
            raise Refused(400, "bad_question", f"a question has {most:,} characters at the most")
        if any(sign.isprintable() and not sign.isspace() for sign in text):
            return text
    raise Refused(400, "bad_question", "a question is a text")


def _ending(picture: bytes) -> str:
    """The ending of a file with this picture. Raises `Refused` for what is none that every model
    takes."""
    found = next((ending for form, ending in FORMS
                  if isinstance(picture, bytes) and re.match(form, picture, re.DOTALL)), None)
    if found is None:
        raise Refused(400, "bad_picture", "a picture is a JPEG, a PNG or a WebP")
    return found


def _in_minutes(seconds: float) -> str:
    """A time as the sentences of `SAYS` have it."""
    minutes = max(1, math.ceil(seconds / 60))
    words = ("a minute", "two minutes", "three minutes", "four minutes", "five minutes",
             "six minutes", "seven minutes", "eight minutes", "nine minutes", "ten minutes")
    return words[minutes - 1] if minutes <= len(words) else f"{minutes} minutes"


def sentence(says: str, does: str = "") -> str:
    """What a person reads: a sentence of `SAYS`, as `Asking.hindered` has it too, or the words of a
    refusal, which have neither a capital nor a period, with the command behind it."""
    says = says[:1].upper() + says[1:]
    return f"{says} {does}" if does else says + "." * says[-1:].isalnum()


def _at_the_gateway(agent: dict, where: Path, said: str, session: str, toolsets: Iterable[str],
                    until: float, stop: threading.Event,
                    picture: bytes | None = None) -> _Ended | None:
    """Have the gateway of an agent answer a text in the chat `session`, or in a new one that works
    in the directory `where`, as Hermes's command would be had to do it. None where it cannot be
    asked so, and then it knows nothing of the text."""
    told = gateway.ask(
        Path(agent["home"]), said, session,
        functools.partial(gateway.begin, where=where, source=SOURCE, toolsets=toolsets),
        None if picture is None else (_ending(picture), picture),
        lambda: STOPPED if stop.is_set() else LATE if time.monotonic() >= until else "", SETTLES)
    if told is None:
        return None
    return _Ended(0 if told.answered else None if told.how else 1,
                  told.text.encode("utf-8", "replace"), f"session_id: {told.chat}", told.how,
                  told.at_work)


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
    """The word of `SAYS` for what Hermes said when it ended without an answer, by its own words. A
    model that is not there is known by the status as well."""
    return next((why for why, words in _REASONS if words.search(said)),
                "no_model" if _refused(said) == "model" else "nothing")


def _refused(said: str) -> str:
    """How the request ended of which Hermes says this, by the status in it, as the plugin counts it
    (`hermes_plugin.usage.STATUS`)."""
    status = _STATUS.search(said)
    return hermes_plugin.usage.ended(int(status[1]) if status else None, None)


def ended(said: str) -> str:
    """The same for all that Hermes says of it: the word of `usage.ENDED` for a run that failed."""
    return "model" if _reason(said) == "no_model" else _refused(said)


def _resets(said: str) -> float | None:
    """In how many seconds the limit ends that Hermes has met, by what it said when it ended without
    an answer, or None where it names no time."""
    found = _RESETS.search(said) if _reason(said) in LIMITS else None
    return (int(found[1] or 0) * 60 + int(found[2])) * 60.0 if found else None


def _run(command: list[str], said: str, env: dict[str, str], where: Path, until: float,
         stop: threading.Event) -> _Ended:
    """Run a program that reads `said`, and return how it ended. It is ended where `stop` is set and
    at the moment `until` (`time.monotonic`)."""
    if stop.is_set():
        return _Ended(None, b"", "", STOPPED)
    # It leads a group of its own, which is what `talk.end_command` ends.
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
            talk.end_command(child)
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
    asking.begin(job, body.get("question"))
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
