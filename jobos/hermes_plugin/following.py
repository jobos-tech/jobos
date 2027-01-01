"""The record of a meeting that comes by itself, minutes after its end: a thread that asks the JobOS
server for the meeting whose record is due, and has Hermes run one job for it at once.

When a record is due, how often a person is told of a meeting and who is at work on one is the
server's to say (`jobos/server/records.py`). Nothing of that rule is here. The server gives a
meeting to one asker alone, and the job lands in the one list of the agent, so it does not matter
which process of Hermes asks, nor how many do. A run of the job reads the words and writes the
record as the skill `jobos:meeting` says, and its answer is the message for the person.

The person has to have said two things. The setting `records` holds a value that means on, and every
other value means off (`is_on`). And `deliver` names the place for the message (`place`). Nothing is
asked and nothing is made without both.

Hermes loads the plugin in processes that run no scheduled job as well: a chat, `hermes serve`, and
the gateway that a single question starts for itself. What such a process calls itself does not tell
it from one that does. A meeting that is handed out where nobody runs its job counts as tried, and
after its last try as told. So the thread asks only while Hermes's own sign is fresh that a
scheduler looks at the jobs of this agent (`has_scheduler`).

`register` waits for nothing (see `evening`), so the thread is all that it starts, and the thread
makes every call about jobs. It reads the settings before each question. So the records can be
turned on and off without a restart.

The replies to colleagues come by a thread of the same kind, with a class of its own in the place of
`Looks` (`replies`).
"""

from __future__ import annotations

import contextlib
import contextvars
import json
import logging
import re
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from . import evening, tools

log = logging.getLogger(__name__)

NAME = "jobos-following"
"""The name of the thread."""

SKILL = "meeting"
"""The skill's name as the plugin registers it. Hermes puts the plugin's name before it."""

SKILLS = ("jobos:meeting",)
"""The skills of a job. A run gets their whole text at the top of its prompt."""

HOME = Path(__file__).parents[2]
"""The home of the agent. `jobos hermes install` puts this directory there as `plugins/jobos`, and
Hermes loads the plugin of each agent from the agent's own home, as a module of its own."""

ROLES = ("gateway", "serve")
"""What a process of Hermes calls itself that can run scheduled jobs."""

FIRST_SECONDS = 20
"""How long after the load the thread asks for the first time. Where the gateway starts as a
service, Hermes loads its plugins before it can say that the process is the gateway, and holds a
lock meanwhile that every call about jobs takes."""

EVERY_SECONDS = 20
"""How long it waits between two questions."""

AGAIN_SECONDS = 15 * 60
"""How long it waits after a job that Hermes did not make. The server gives a meeting that was given
back to the next who asks, which can be another process of Hermes."""

OLDER_SECONDS = 3600
"""How long it waits where the server is from before this question. Somebody has to update it."""

HELD_SECONDS = 3600
"""How long no meeting is asked for after a run that Hermes did not begin (`not_begun`). The next
one would not begin either until the person has done something. Where the agent's settings or
accounts were changed since (`changed`), it is `AGAIN_SECONDS`."""

BLOCKED = "blocked_config"
"""What Hermes notes as the outcome of a run that it did not begin, because something is missing
that the run needs. It asks no model then."""

NO_ACCOUNT = "provider credential missing"
"""What stands in the error of such a run where no account is signed in for the agent."""

OVER = ("completed", "error")
"""What Hermes notes as the state of a job that does not run again."""

KEPT = 5
"""How many of its finished jobs of a kind the plugin leaves in the list of the person's jobs.
Hermes keeps one for seven days, and there can be twenty in a day. What their runs answered goes
with them, which Hermes would keep for good."""

FRESH_SECONDS = 200
"""How old the sign of a scheduler can be. Hermes writes it once a minute, and `hermes cron status`
takes one of this age for a scheduler that runs."""

NAMED, SO_FAR = "Meeting of {first} to {last}", ", so far"
"""The name of a job, and what follows it while the meeting may still be going on."""

_TIME = r"\d\d:\d\d(?: [+-]\d\d:\d\d(?::\d\d)?)?"
"""A time in such a name. One that comes twice has its offset behind it."""

NAME_FORM = re.compile(f"{NAMED.format(first=_TIME, last=_TIME)}(?:{SO_FAR})?")
"""The form of these names, by which a run of such a job is known (`usage.what`)."""

ASKED = "Write the record of the meeting {id}, {first} to {last}, as the skill above says."
GOES_ON = "It may still be going on."
WHOLE = "This is the whole meeting."
EARLIER = "An earlier record of it went up to {again}."
NO_SKILL = ("If no skill stands above these words, the JobOS plugin was not loaded for this run: "
            "write no record, invent nothing, and answer ")
NO_TOOL = "If a JobOS tool fails, so that no record can be written, answer "
ANOTHER_TRY = (f"{NO_SKILL}[SILENT] alone. {NO_TOOL}[SILENT] alone as well: another run gets the "
               "meeting then.")
LAST_TRY = (f"{NO_SKILL}with this sentence alone: JobOS wrote no record of the meeting of "
            "{first} to {last}, because its plugin was not loaded in Hermes. "
            f"{NO_TOOL}with the same sentence, and with what the tool said as the reason.")
"""What a run is asked. It names the meeting and nothing that was said in it, and leaves every step
to the skill.

Hermes runs a job as well where it does not find the skill, because the plugin was switched off or
given up since, and sends the answer to the person as the record of the meeting. The server hands
the meeting out again, so such a run says nothing, and neither does one whose tools fail. After the
last try nobody is asked for this message any more. The run of that one says in a sentence what the
person did not get."""


def is_on(setting: object) -> bool:
    """Whether a value of the setting `records` turns the records on. These two do: the text `on`,
    and the true value, which the command that writes a setting makes of it. That command makes a
    value that is no text of `off` and `no` too, and a number of `1`, which Python takes to be equal
    to the true value."""
    return setting is True or setting == "on"


def place(setting: object) -> str:
    """Where Hermes sends a record, as a value of the setting `deliver` names it, and the empty text
    where it names no place. `origin` names none: a job of a plugin was made in no chat, and for
    such a one Hermes takes the first home channel that it finds, in an order of its own."""
    if not isinstance(setting, str):
        return ""
    names = [name.strip().lower() for name in setting.split(",")]
    return "" if "origin" in names else setting.strip()


def has_scheduler(home: Path) -> bool:
    """Whether a scheduler of Hermes looks at the jobs of the agent with this home. Each time that
    one does, about once a minute, Hermes writes the time into `cron/ticker_heartbeat` there. A file
    that is missing or does not tell counts as none.

    The file stays young for some minutes after the end of the gateway that wrote it. Hermes can have
    started another one by then, for a single question, which looks at no job. Nobody would run what
    that one takes, and the words with which it was started tell it."""
    if "--sessions-only" in sys.argv:
        return False
    try:
        beat = float((home / "cron" / "ticker_heartbeat").read_text(encoding="utf-8").split()[0])
    except (OSError, ValueError, IndexError):
        return False
    # In both directions, for a clock that was set back since.
    return abs(time.time() - beat) <= FRESH_SECONDS


def jobs(home: Path) -> list[dict]:
    """The scheduled jobs of the agent with this home, as Hermes keeps them in its file, also those
    that are over. None where that file does not say."""
    try:
        found = json.loads((home / "cron" / "jobs.json").read_text(encoding="utf-8-sig"))["jobs"]
        return [job for job in found if isinstance(job, dict)]
    except (OSError, LookupError, TypeError, ValueError):
        return []


def made(home: Path, skills: tuple[str, ...] = SKILLS) -> list[dict]:
    """Those of them that this plugin made with these skills, by default for the record of a
    meeting."""
    return [job for job in jobs(home)
            if job.get("owner_plugin") == "jobos" and job.get("skills") == list(skills)]


def finished(home: Path, skills: tuple[str, ...] = SKILLS) -> list[dict]:
    """Those of them that are over, the oldest first. One that the person has paused is not over,
    and neither is one that a run has claimed."""
    over = [job for job in made(home, skills)
            if job.get("id") and job.get("state") in OVER and not is_at_work(job)]
    return sorted(over, key=lambda job: str(job.get("created_at")))


def is_at_work(job: dict) -> bool:
    """Whether a run is at work on a job that runs once. Hermes's file tells it by its claims, which
    go with the end of the run, and by the count of the runs that began. Where it does not say, one
    can be."""
    if job.get("run_claim") or job.get("fire_claim"):
        return True
    counted = job.get("repeat")
    return not (job.get("state") in OVER or job.get("last_run_at")
                or isinstance(counted, dict) and counted.get("completed") == 0)


def waiting(home: Path, skills: tuple[str, ...] = SKILLS) -> list[str]:
    """The identifiers of the jobs that this plugin made with these skills, by default for the
    record of a meeting, and that have not begun, in the agent with this home.

    Hermes ends the run of a job that is removed, and gives a plugin the same answer about a job in
    work as about one that waits. The file in which it keeps the jobs tells them apart: a run that
    begins claims its job there and is counted. A job of which that file does not say all of this is
    not named, and stays."""
    try:
        return [job["id"] for job in made(home, skills)
                if job.get("state") == "scheduled" and job["repeat"]["completed"] == 0
                and not is_at_work(job)]
    except (LookupError, TypeError):
        return []


def meeting_of(run: object, home: Path) -> str:
    """The meeting whose record a run of a cron job is to write, where this plugin made the job for
    that, and the empty text for every other run. `run` is what Hermes tells of the run in which it
    calls a tool. The job is found by its identifier, since a person can give another one its name,
    and the meeting is the one that the prompt names."""
    return _named_in(next((job for job in made(home)
                           if job.get("id") == getattr(run, "job_id", "")), {}))


def _named_in(job: dict) -> str:
    """The meeting that the prompt of a job names, and the empty text where it names none."""
    asked = re.match(re.escape(ASKED).replace(r"\{id\}", r"(\S+)").partition(r"\{first\}")[0],
                     str(job.get("prompt")))
    return asked[1] if asked else ""


def not_begun(found: list[dict]) -> dict:
    """The one of these jobs that has run last, where Hermes did not begin that run, and an empty
    one where it did."""
    last = _last(found)
    return last if last.get("last_status") == BLOCKED else {}


def _last(found: list[dict]) -> dict:
    """The one of these jobs that has run last, and an empty one where none has."""
    return max((job for job in found if job.get("last_run_at")),
               key=lambda job: str(job["last_run_at"]), default={})


def has_account(home: Path) -> bool | None:
    """Whether the agent with this home has an account for what Hermes runs by itself, by how the
    last run of a job of JobOS's ended. None where that does not tell it: where none has run yet,
    where something else was missing, and where the settings or the accounts were changed since.
    Hermes is not asked."""
    last = _last([job for job in jobs(home)
                  if job.get("owner_plugin") == "jobos" or job.get("name") == evening.NAME])
    if not last or changed(home, last):
        return None
    if last.get("last_status") != BLOCKED:
        return True
    return False if NO_ACCOUNT in str(last.get("last_error")) else None


def ran_at(job: dict) -> float:
    """When a job has run last, as seconds since 1970, and 0 where Hermes's file does not say."""
    try:
        return datetime.fromisoformat(job["last_run_at"]).timestamp()
    except (LookupError, TypeError, ValueError):
        return 0.0


def changed(home: Path, job: dict) -> bool:
    """Whether the settings or the accounts of the agent with this home were written after the last
    run of a job, so that its outcome does not tell how the next one ends. An agent with a name can
    have its account from the one without."""
    homes = [home, *([home.parent.parent] if home.parent.name == "profiles" else [])]
    for file in (at / name for at in homes for name in ("config.yaml", ".env", "auth.json")):
        with contextlib.suppress(OSError):
            if file.stat().st_mtime > ran_at(job):
                return True
    return False


def words_for(answer: dict, clock) -> tuple[str, str]:
    """The name of the job for a meeting that was handed out, and what its run is asked. Hermes puts
    the name above the message, and names a run that failed by it, so it has the times of the
    meeting and not what it was about. They are those of the list of meetings, and end with the last
    of the words that the run has where more can come. An older server knows these words alone."""
    meeting, again = answer["meeting"], answer["again"]
    # The mark by which a meeting is so far stays for ten minutes and more after its last word. The
    # end of a call is known within seconds.
    so_far = meeting["so_far"] and not answer.get("call_ended")
    ends = meeting["last"] if so_far else meeting.get("until", meeting["last"])
    first, last = (clock.written(moment, "%H:%M")
                   for moment in (meeting.get("began", meeting["first"]), tools.minute(ends)))
    said = [ASKED.format(id=meeting["id"], first=first, last=last)]
    if so_far:
        said.append(GOES_ON)
    elif again is not None:
        said.append(WHOLE)
    if again is not None:
        said.append(EARLIER.format(again=clock.written(tools.minute(again), "%H:%M")))
    said.append(LAST_TRY.format(first=first, last=last) if answer.get("last_try") else ANOTHER_TRY)
    return NAMED.format(first=first, last=last) + (SO_FAR if so_far else ""), " ".join(said)


def _failed(do: str, error: Exception) -> str:
    """The warning in which everything ends that fails here."""
    return (f"The JobOS plugin could not {do} ({type(error).__name__}: {error}). Its tools work "
            "all the same.")


def arrange(ctx, settings: Callable[[], dict], kind: type[Looks] | None = None) -> None:
    """Register the skill, and start the thread, which ends when Hermes unloads the plugin. This is
    what `register` does for the records of meetings, and with another `kind` than `Looks` for what
    that one asks for. It waits for nothing and never raises. `settings` gives the plugin's settings
    as they are at that moment.

    Without the skill there is no thread, because a job would run a prompt that points at nothing.
    The thread runs in a copy of the context that `register` is called in, because Hermes keeps
    there which agent's home it works for."""
    kind = kind or Looks
    try:
        if kind.SKILL:
            ctx.register_skill(kind.SKILL,
                               Path(__file__).parent / "skills" / kind.SKILL / "SKILL.md")
    except Exception as error:
        log.warning("%s", _failed(f"register the skill jobos:{kind.SKILL}", error))
        return
    ended = threading.Event()
    try:
        ctx.on_unload(ended.set)
        threading.Thread(target=contextvars.copy_context().run,
                         args=(follow, ctx, settings, ended, kind), name=kind.THREAD,
                         daemon=True).start()
    except Exception as error:
        log.warning("%s", _failed(f"start the thread that asks for {kind.DUE}", error))


def follow(ctx, settings: Callable[[], dict], ended: threading.Event,
           kind: type[Looks] | None = None) -> None:
    """The work of the thread, until `ended` is set. It ends by itself in a process of Hermes that
    runs no scheduled job. Never raises."""
    if ended.wait(FIRST_SECONDS):
        return
    kind = kind or Looks
    try:
        # Asked here and not in `register`, where the gateway can still pass for a chat.
        if ctx.process_role() not in ROLES:
            return
        looks = kind(ctx, settings)
    except Exception as error:
        log.warning("%s", _failed(f"ask for {kind.DUE}", error))
        return
    while not ended.wait(looks.once()):
        pass


class Looks:
    """The looks of one thread, one after the other."""

    THREAD, SKILL, SKILLS = NAME, SKILL, SKILLS
    """The name of the thread, the skill that is registered with it, if any, and those of a job."""

    DUE = "the meetings whose record is due"
    """What the thread asks for, as a warning says it."""

    def __init__(self, ctx, settings: Callable[[], dict]):
        self.cron, self.settings = ctx.cron, settings
        self.is_clear = False       # whether no job waits any more since the records are off
        self.given_back = None      # the last job whose meeting was given back unbegun
        self.warned: set[str] = set()       # the warnings that are not given again

    def once(self) -> float:
        """Ask for the meeting whose record is due, and have Hermes make a job for it, where the
        person wants records and somebody runs the job. Gives the seconds until the next look, and
        never raises."""
        doing = "read its settings for the records of meetings"
        try:
            read = self.settings()
            to, wanted = place(read["deliver"]), is_on(read["records"])
            if not (wanted and to):
                if wanted:
                    self._warn("The setting `records` of the JobOS plugin is on and `deliver` "
                               "names no place, so no record of a meeting is written by itself. "
                               "Name one with: jobos hermes install JOB --deliver TARGET")
                doing = "remove the jobs for the records of meetings that have not begun"
                self._clear()
                return EVERY_SECONDS
            self.is_clear = False
            if not has_scheduler(HOME):
                return EVERY_SECONDS
            doing = f"ask for {self.DUE}"
            server = tools.Server(read)
            if self._held(server):
                return EVERY_SECONDS
            answer = json.loads(server.to_job("records/next", {}))
            meeting = answer["meeting"]
            self.warned.clear()
            if meeting is None:
                return EVERY_SECONDS
            if not self._made(server, answer, to):
                return AGAIN_SECONDS
            doing = "remove its finished jobs for the records of meetings"
            self._tidy()
            return EVERY_SECONDS
        except Exception as error:
            return self._after(doing, error)

    def _after(self, doing: str, error: Exception) -> float:
        """The seconds until the next look after one that failed, with a warning where the person
        can do something about it."""
        if isinstance(error, tools.Failed):
            if error.more.get("code") == "not_found":
                return OLDER_SECONDS
            # A server that does not run is asked again, and that is nothing to say in a log.
            if str(error).startswith(tools.STOPPED):
                return EVERY_SECONDS
        self._warn(_failed(doing, error))
        return EVERY_SECONDS

    def _held(self, server: tools.Server) -> bool:
        """Whether no meeting is asked for now, because Hermes did not begin the last run. That run
        was no try, so its meeting is given back, once. Hermes's own file says when it was, so the
        time goes on where Hermes is started anew, and for each of its processes. A job that waits
        or is at work can still begin."""
        found = made(HOME, self.SKILLS)
        job = not_begun(found)
        if not job or not all(one.get("last_run_at") for one in found):
            return False
        if self.given_back != job.get("id"):
            if meeting := _named_in(job):
                server.to_job("records/next", {"not_made": meeting})
            self.given_back = job.get("id")
        wait = AGAIN_SECONDS if changed(HOME, job) else HELD_SECONDS
        return abs(time.time() - ran_at(job)) < wait

    def _made(self, server: tools.Server, answer: dict, to: str) -> bool:
        """Have Hermes make the job for a meeting that was handed out. Where it is not made, the
        meeting is given back, which counts as no try."""
        try:
            self._create(*words_for(answer, tools.clock_of(server)), to)
            return True
        except Exception as error:
            log.warning("%s", _failed("make the job for the record of a meeting", error))
            with contextlib.suppress(tools.Failed):     # the try then ends by its time
                server.to_job("records/next", {"not_made": answer["meeting"]["id"]})
            return False

    def _create(self, name: str, prompt: str, to: str) -> None:
        """Have Hermes make a job that runs once and at once, with the skill and with no tools but
        the plugin's."""
        # By a `RuntimeError` Hermes says that it has saved the job all the same.
        with contextlib.suppress(RuntimeError):
            self.cron.create(datetime.now(timezone.utc).astimezone().isoformat("T", "seconds"),
                             prompt, name=name, deliver=to, skills=self.SKILLS,
                             enabled_toolsets=evening.TOOLSETS)

    def _clear(self) -> None:
        """Remove the jobs that have not begun, once after they were turned off. A run in work ends
        as it would."""
        if not self.is_clear:
            for job in waiting(HOME, self.SKILLS):
                with contextlib.suppress(LookupError):      # it began, or somebody has removed it
                    self.cron.remove(job)
            self.is_clear = True

    def _tidy(self) -> None:
        """Remove its own finished jobs but for the newest."""
        for job in finished(HOME, self.SKILLS)[:-KEPT]:
            self._remove(job)

    def _remove(self, job: dict) -> None:
        """Remove a job, with what Hermes has saved of the answers of its runs."""
        with contextlib.suppress(LookupError):      # somebody has removed it meanwhile
            self.cron.remove(job["id"])

    def _warn(self, text: str) -> None:
        """A warning in Hermes's log. It is not repeated at every look, but only after a question
        has been answered in between."""
        if text not in self.warned:
            log.warning("%s", text)
        self.warned.add(text)
