"""The programs by which the person's own agent works the tasks that were handed to it.

`jobos.server.autopilot` has the records of that and its rules. Here the server starts Hermes for
each turn that may begin, gives it the text, waits for its end and reports it. Nothing here decides
what an agent may do, and no word of a turn is in a log.

A chat is an ordinary one of the person's agent, with every tool that the agent has, in the folder
that the person named. It is asked as a question of the page is (`jobos.server.asking`, whose steps
are used here), but without toolsets, and it stands among the person's own chats (`SOURCE`), under
the name that the records have for it.

The command is a client of Hermes's gateway, where the agent is at work, and only an interrupt ends
a turn. The end of the command does not, nor that of this server. So a server that ends leaves its
turns alone, and the next one finds their rows (`Autopilot.restart`). Tried with Hermes Agent 1.1.2:
the command was killed in the middle of a turn, and the agent took its next steps all the same. On
Windows, which has no interrupt for a program without a window, a turn that is stopped can go on for
that reason. The plugin refuses it every tool then (`hermes_plugin.outward`), and its chat gets no
other turn.

One thread looks at the records every `EVERY` seconds, and at once after `wake`. A command in a
terminal hands over, answers and stops by writing there. A look interrupts the turns that were
stopped, and begins the ones that may begin. Each turn has a thread that waits for its program.
"""

from __future__ import annotations

import logging
import re
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple

from jobos import hermes_plugin, paths, programs, talk
from jobos.server import asking, autopilot

EVERY = 2.0
"""Seconds from one look at the records to the next."""

AFTER = 120.0
"""For how many seconds an agent may go on once it has stored what came of its turn. It has its last
words to say then. The person is told that the turn is over, and can stop it no more."""

SETTINGS = 60.0
"""How many seconds Hermes has to say what the agent's settings are."""

SOURCE = "cli"
"""The source under which Hermes keeps such a chat, which is that of a chat in a terminal. Without
one it takes `oneshot` for a command that ends with its answer, and leaves the chat out of the list
of the person's chats, as it does with `tool`."""

APART = "--description=Hermes, at a task that JobOS gave it"
"""What systemd calls the scope of such a program."""

OPEN = {
    "SESSION_NOT_OWNED": "its chat is open in another window of Hermes",
    "MAX_CONCURRENT_SESSIONS": "Hermes has as many chats open as its settings allow",
    "SESSION_COORDINATION_UNAVAILABLE": "Hermes cannot tell whether its chat is open elsewhere",
}
"""By which words Hermes refuses a chat before the agent begins, each with the reason for the
person. A chat that they have open in a terminal is theirs alone, by the first of these."""

ELSE = "Hermes does not go on in its chat for now"
"""The reason for a word that is not among them."""

_REFUSED = re.compile(r"^hermes-refusal-reason: (\w+)\s*$", re.MULTILINE | re.ASCII)
"""The line that has such a word, which Hermes writes for programs to read."""

_GOES_ON = re.compile(r"turn outcome is unknown|accepted work continues")
"""What Hermes says where its command ends and the agent can be at work still: it lost the gateway,
or was interrupted before the gateway took that."""

_CHAT = re.compile(r"^\W*(?:Session:?|Resumed session) (?=\S*[0-9])([A-Za-z0-9_][\w-]{0,99})\b",
                   re.MULTILINE | re.ASCII)
"""Where Hermes names a chat before the agent begins. It does so for one that it finds by its
name."""

log = logging.getLogger("jobos.server")


REFUSED = "refused"


class _Came(NamedTuple):
    """How the program of a turn ended, as `Autopilot.ended` takes it, or `REFUSED` with the reason
    as its `fault`, where the agent did not begin."""

    how: str
    said: str = ""
    session: str = ""
    fault: str = ""
    goes_on: bool = False
    resets: float | None = None


@dataclass
class _Run:
    """A turn for whose program this server waits."""

    job: str
    begun: autopilot.Begun
    stop: threading.Event = field(default_factory=threading.Event)
    child: subprocess.Popen | None = None


class Waking:
    """The turns of one server. `store` is its records, `asked` the questions of its page, by which
    the agent of a job is known, and `dirs` are JobOS's directories."""

    def __init__(self, store, asked: asking.Asking, dirs: paths.Dirs):
        self._store, self._asked, self._dirs = store, asked, dirs
        self._pilot = store.autopilot
        self._guard = threading.Lock()      # held while a turn begins, and while its end is written
        self._runs: dict[int, _Run] = {}
        self._fit: dict[str, tuple] = {}
        self._over = False
        self._woken = threading.Event()

    # The life of the server

    def begin(self) -> None:
        """What is done before the server answers anybody: nobody waits any more for the programs of
        the server before it."""
        self._pilot.restart()

    def wake(self) -> None:
        """Have the next look come at once."""
        self._woken.set()

    def run(self, stop: threading.Event, every: float) -> None:
        """Look every so many seconds until `stop` is set, and at once after `wake`."""
        failed = ""
        while not stop.is_set():
            self._woken.clear()
            try:
                self.look()
                failed = ""
            except Exception as error:      # whose words can repeat what somebody wrote
                if failed != type(error).__name__:
                    failed = type(error).__name__
                    log.error("the autopilot could not look at what is to be done: %s", failed)
            self._woken.wait(every)

    def end(self) -> None:
        """Begin nothing more and write nothing more. The turns that run go on without this
        server."""
        with self._guard:
            self._over = True
        self.wake()

    def look(self) -> None:
        """Interrupt what was stopped, give up what nobody has known for too long, remove what is
        too old in the log, take what is due by itself, and begin what may begin."""
        with self._guard:
            runs = dict(self._runs)
        for turn, (how, at) in self._pilot.over(list(runs)).items():
            if how == "stopped" or self._store.clock() - at >= AFTER:
                runs[turn].stop.set()
        self._pilot.give_up()
        self._pilot.forget_log()
        taking = self._store.taking
        for job in filter(self._pilot.is_on, dict.fromkeys([*self._pilot.jobs(), *taking.jobs()])):
            fault, rests = self._missing(job), self._pilot.rests(job)
            if (fault or rests and rests["until"] is None) \
                    and fault != (rests or {}).get("why", ""):
                self._pilot.rest(job, fault or None)
        taking.take()
        while any(map(self._start, taking.order())):
            pass        # one after the other, whatever job it is of

    # A turn

    def _missing(self, job: str) -> str:
        """The word of `asking.SAYS` for why nobody can be asked for this job, as far as that is
        seen without Hermes."""
        from jobos import accounts      # which imports the server's modules, as `hermes` does
        agent = self._asked._agent(job)
        if agent is None:
            return "no_agent"
        if not Path(agent["home"]).is_dir() or not accounts.hermes_command():
            return "gone"
        # The turn is worked in the gateway, and the plugin of one that began before an update lets
        # everything through. Where none runs, Hermes starts one, with the plugin as it is now.
        return "old_gateway" if self._asked._marked(agent) is False else ""

    def _start(self, job: str) -> bool:
        """Begin the next turn of a job, if one may begin."""
        with self._guard:
            begun = None if self._over else self._pilot.begin(job)
            if begun is None:
                return False
            run = self._runs[begun.turn] = _Run(job, begun)
            threading.Thread(target=self._work, args=(run,), name="jobos-turn", daemon=True).start()
        return True

    def _work(self, run: _Run) -> None:
        """The thread of a turn: its program, and a second one where the first stored nothing."""
        until, first = time.monotonic() + autopilot.LONGEST, None
        while True:
            try:
                came = self._worked(run, first is not None, until)
            except Exception as error:      # whose words can repeat what somebody wrote
                came = _Came("failed", fault="nothing")
                if not self._over:
                    log.error("a turn of the autopilot of %s could not be worked: %s", run.job,
                              type(error).__name__)
            with self._guard:
                if self._over or came is None:
                    return
                if came.how == REFUSED and first is None:
                    self._pilot.refused(run.job, run.begun.turn, came.fault)
                    over = True
                else:       # a chat that is refused by now has said all that it says
                    came = first if came.how == REFUSED else came
                    over = self._pilot.ended(run.job, run.begun.turn, *came) == "over"
                if over:
                    del self._runs[run.begun.turn]
                    break
                first = came
        self.wake()

    def _worked(self, run: _Run, again: bool, until: float) -> _Came | None:
        """Have the agent work a turn, or say once more what is to be stored of it. None where the
        server ends meanwhile."""
        from jobos import accounts, hermes
        job, turn = run.job, run.begun.turn
        fault = self._missing(job)
        if fault:
            return _Came("failed", fault=fault)
        agent = self._asked._agent(job)
        command = [*accounts.hermes_command(), "-p", hermes._name(agent)]
        env = _environment(agent)
        unfit = self._unfit(run, agent, command, env, until)
        if unfit:
            return unfit
        text = self._pilot.again(turn) if again else self._text(job, turn)
        while True:
            session = self._pilot.session(job, turn)
            chat = ["--resume", session] if session else \
                ["-c", run.begun.title, "--create-if-missing"]
            if run.stop.is_set():       # while its text was written
                return _Came("stopped")
            ended = self._run(run, [*_apart(), *command, "chat", "-Q", "--query-file", "-",
                                    "--source", SOURCE, *chat], text, env, until)
            if ended is None:
                return None
            if not session or not ended.status or asking._NO_CHAT not in ended.notes:
                break
            self._pilot.chat_is(job, turn, "")      # the person has deleted it
            text = self._text(job, turn)
        said, session = asking._text(ended.out), asking._session_in(ended.notes)
        # A command that was killed names its chat at the beginning alone.
        goes_on = ended.status != 0 and bool(hermes._gateways(agent)) and bool(
            ended.killed or _GOES_ON.search(ended.notes)
            or not session and _CHAT.search(ended.notes))
        if ended.how:
            return _Came("late" if ended.how == asking.LATE else "stopped", said, session,
                         goes_on=goes_on)
        if ended.status == 0:
            return _Came("answered", said, session)
        refused = _REFUSED.search(ended.notes)
        if refused:
            return _Came(REFUSED, fault=OPEN.get(refused[1], ELSE))
        if goes_on:
            return _Came("lost", said, session)
        why = f"{ended.notes}\n{said}"
        return _Came("failed", said, session, asking._reason(why), resets=asking._resets(why))

    def _text(self, job: str, turn: int) -> str:
        """The text of a turn. It has what was written in a chat, so the person finds it among what
        their agents have read, as if the agent had asked for the task."""
        text = self._pilot.text(job, turn, self._dirs.data)
        self._store.reads.leave(job, hermes_plugin.AGENT, "tasks", None, None, None)
        return text

    def _unfit(self, run: _Run, agent: dict, command: list[str], env: dict[str, str],
               until: float) -> _Came | None:
        """How a turn ends whose agent has not JobOS's tools for this job. Hermes is asked for the
        agent's settings, and again once their file was written anew."""
        written = asking._written(agent)
        if written is not None and self._fit.get(run.job) == (agent["home"], written):
            return None
        ended = asking._run([*command, "config", "get", "plugins", "--json"], "", env,
                            run.begun.folder, min(until, time.monotonic() + SETTINGS), run.stop)
        if ended.how == asking.STOPPED:
            return _Came("stopped")
        why = "nothing" if ended.how else self._asked._unfit(run.job, ended)
        if why:
            return _Came("failed", fault=why)
        self._fit[run.job] = (agent["home"], written)
        return None

    def _run(self, run: _Run, command: list[str], text: str, env: dict[str, str],
             until: float) -> asking._Ended | None:
        """Run Hermes for a turn, and return how it ended. It is ended where the turn is stopped and
        at the moment `until`. None where this server ends: Hermes goes on then."""
        child = run.child = subprocess.Popen(
            command, env=env, cwd=run.begun.folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, start_new_session=True, **programs.quiet(),
            **programs.of_the_person())
        out, notes = asking._Output(child.stdout), asking._Output(child.stderr)
        threading.Thread(target=asking._write, args=(child.stdin, text.encode("utf-8")),
                         name="jobos-turn-in", daemon=True).start()
        how, killed, named = "", False, False
        while child.poll() is None and not how:
            if run.stop.wait(asking.LOOK):
                how = asking.STOPPED
            elif self._over:
                return None
            elif time.monotonic() >= until:
                how = asking.LATE
            elif not named and (found := _CHAT.search(notes._kept.decode("utf-8", "replace"))):
                # An outcome is held against it, and a server that comes after this one goes on in
                # it.
                self._pilot.chat_is(run.job, run.begun.turn, found[1])
                named = True
        if how:
            killed = not asking._interrupted(child)
            if child.poll() is None:
                talk.end_with_all(child)
        return asking._Ended(child.returncode, out.taken(),
                             notes.taken().decode("utf-8", "replace"), how, killed)


def _environment(agent: dict) -> dict[str, str]:
    """The environment in which `hermes` speaks for this agent. Hermes takes some of its settings
    from variables, and among them one that has it ask nobody before a dangerous command. A server
    that was started in a shell of an agent has them from there, and nobody set them for this
    chat."""
    return {name: value for name, value in asking._environment(agent).items()
            if name == "HERMES_HOME" or not name.startswith("HERMES_")}


def _apart() -> list[str]:
    """What stands before the command, so that systemd does not end it with this server."""
    return [APART if word.startswith("--description=") else word for word in asking._apart()]


def start(waking: Waking, stop: threading.Event, every: float = EVERY) -> threading.Thread:
    """Run `Waking.run` in a thread of its own, which ends once `stop` is set and `Waking.end` was
    called."""
    thread = threading.Thread(target=waking.run, args=(stop, every), name="jobos-autopilot",
                              daemon=True)
    thread.start()
    return thread
