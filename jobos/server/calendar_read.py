"""Has the job's agent read the week of the calendar off a picture of the screen.

JobOS opens no calendar and calls no model. It picks a picture on which a calendar stands and gives
it to the agent of the job with a question that is always the same (`jobos.server.asking`). The
agent says with the tool `jobos_keep_week` what the picture shows, and
`jobos.server.calendar_weeks` has the rules by which that is taken.

**Which picture.** The log of the windows says when a calendar was in front, by the title of its
window (`is_calendar`), and to ask it costs nothing. The newest such time of today gives the
picture, close to its end, where the person had found the week that they wanted to see. A film and a
file of the log reach the records when their five minutes are over. Of the server's own computer
both are read where they are still being written, so a calendar that is in front now is read as it
stands there now.

Where the log knows of no calendar today, the newest picture of the server's own computer is read.
Some desktops have no such log, and a calendar can have a title that nobody thought of here. The
agent says then whether there is one.

**The moment names the picture.** The agent hands it back with what it has read. A picture of this
moment can be of a film that the records do not have yet, so a request about it is held against the
question that was asked (`Reader.meant`), and only then against the recordings. A model can copy a
moment wrongly, so one close to that of the picture is taken for it.

**By itself** a week is read where the person has switched that on for the job. Each picture takes a
little of the plan that they pay for, so there are two a day at the most (`Reader.look`).

A picture is read once and thrown away. Neither it nor what the agent writes beside its tool is
kept or logged. That the agent was given it stands in the list of what agents have read
(`jobos.server.reads`), because it goes to the provider of the agent's model.
"""

from __future__ import annotations

import contextlib
import logging
import math
import re
import threading
import time
from dataclasses import dataclass
from typing import NamedTuple

from jobos import paths, ring
from jobos.client import front_log, leave_out
from jobos.hermes_plugin import AGENT
from jobos.server import asking, calendar_weeks, clock, front_api, live, timeline

CHAT = "calendar"
"""The key of the chat with the agent. Each picture begins another one."""

BACK = (2, 4, 8, 13)
"""How many seconds before the end of the time in which a calendar was in front the picture is of,
one try after the other. The last seconds of a film that is being recorded are still on their way
into the file."""

TRIES = 5
"""Of how many such times a picture is looked for. Their video can be deleted."""

ON_ITS_WAY, AGAIN = 20.0, 2.0
"""For how many seconds after such a time a picture of this computer can still be on its way to the
disk, and after how many it is looked for again. On X11 ffmpeg writes a film in pieces, and the
newest picture there is ten to sixteen seconds old."""

A_DAY = 2
"""How many pictures of a day the agent of a job reads by itself at the most."""

STOOD = 10.0
"""For how many seconds a calendar was in front of which it does. Somebody who only passes through
it has not yet found the week that they look for."""

APART = 1800.0
"""How many seconds lie between the picture that was read last, also at somebody's word, and the
next one that is read by itself."""

NEAR = 60
"""How many seconds a moment that the agent hands back lies at the most from that of the picture
that it is asked about, to be taken for it."""

EVERY = 300.0
"""Seconds from one look for such a picture to the next. A film and a file of the log are as long
as this."""

SHOWN = 300
"""How many characters of the agent's own words a person is told where it kept no week."""

WORDS = ("calendar", "calendário", "calendario", "calendrier", "agenda", "kalender", "kalendarz",
         "kalendář", "kalendár", "kalendar", "koledar", "kalenteri", "naptár", "takvim",
         "календарь", "календар", "ημερολόγιο", "カレンダー", "予定表", "캘린더", "일정", "日历",
         "日曆", "行事曆")
"""What a calendar is called in the languages in which these programs are used most."""

OWN = ("org.gnome.calendar", "gnome-calendar", "com.apple.ical")
"""What the systems call the calendars that they bring."""

_ANY = "|".join(WORDS)

_TITLE = re.compile(rf"(?:\([0-9]+\) )?(?:{_ANY})\b.*\b(?:outlook|microsoft teams|thunderbird)\b")
"""The title of a window in which the calendar of Outlook, Teams or Thunderbird is open. It begins
with that word, with the number of what is new before it or without. A mail about a calendar has
the word at another place."""

_GOOGLE = re.compile(rf"\bgoogle (?:{_ANY})\b|\b(?:{_ANY}) (?:de |di )?google\b")
"""The same of Google's. The name of its browser is no such title: a dash stands before it."""

QUESTION = (
    "The picture is one of the person's screen, taken on {day} at {time} by the job's clock. Read "
    "the week of the calendar that stands on it, and keep it with the tool jobos_keep_week as the "
    "description of that tool says. Its `moment` is {moment}. Where the picture shows no week of a "
    "calendar, call the tool with `moment` and `unreadable`. Ask the person nothing, and use no "
    "other tool of JobOS. Once the tool has answered without an error and its week is what the "
    "picture shows, do not call it again, and end with the word done.")

NO_PICTURES = ("Your agent gets no pictures of the screen, by the settings of this job, so it "
               "cannot read a calendar.")

AT_ONE = "Your agent is at a picture of the calendar already."

NOT_HERE = ("No calendar was in front of the recorded computer today, as far as its recordings "
            "have arrived. Leave the week in front there for some seconds, and try it again in "
            "ten minutes.")

NOT_KEPT = "Your agent has looked at the picture and kept no week. It says: {says}"

NO_WEEK = "The picture of {time} gave no week: {why}"

TOO_LONG = "Your agent was at this picture for five minutes and was ended."


log = logging.getLogger("jobos.server")


class Picture(NamedTuple):
    """A picture of the screen of a pairing, at a whole second."""

    client: str
    at: int
    jpeg: bytes


class Read(NamedTuple):
    """What came of a picture: the week as it is kept (`Weeks.week`), or None and a sentence for
    the person that says why there is none."""

    week: dict | None
    sentence: str = ""


@dataclass
class _Asked:
    """A picture at which the agent is."""

    client: str
    at: int
    week: dict | None = None
    """What the records had once the agent had said what it shows, the last time that it did."""


def is_calendar(window: dict) -> bool:
    """Whether a calendar was in front, by a window of the log: one of the system's own, or that of
    Outlook, Teams, Google or Thunderbird."""
    app, name, title = ((window[key] or "").casefold() for key in ("app", "name", "title"))
    return (app in OWN or name in WORDS or bool(_TITLE.match(title))
            or bool(_GOOGLE.search(title)))


class Reader:
    """The readings of one server. `service` is its `jobos.server.app.Service`, `calls` its
    `jobos.server.live.Listener`, which knows the server's own computer, and `dirs` are JobOS's
    directories."""

    def __init__(self, service, calls: live.Listener, dirs: paths.Dirs):
        self._service, self._store = service, service.store
        self._calls, self._dirs = calls, dirs
        self._guard = threading.Lock()
        self._asked: dict[str, _Asked] = {}     # by the job, one at a time

    def hindered(self, job: str) -> str:
        """Why no picture can be read for this job, in a sentence for the person. Empty where one
        can, as far as that is known without asking the agent."""
        hindered = self._service.asking.hindered(job)
        if hindered:
            return asking.sentence(**hindered)
        return "" if self._store.job_settings.all(job)["agent_pictures"] else NO_PICTURES

    def capture(self, job: str) -> Read:
        """Have the week read that stands on the screen, or that stood there last today. It takes
        as long as the agent does, and never raises for what a person can do something about."""
        hindered = self.hindered(job)
        if hindered:
            return Read(None, hindered)
        by = clock.of(self._store, job)
        picture = self._newest(job, by.day(by.date(self._store.clock()))[0], waits=True)
        if picture is None:
            own = self._calls.own(job)
            if own is None:
                return Read(None, NOT_HERE)
            try:
                look = live.look(self._service, self._calls, job)
            except live.NoLook as no:
                return Read(None, str(no))
            picture = Picture(own, int(look.at), look.jpeg)
        return self.read(job, picture)

    def read(self, job: str, picture: Picture) -> Read:
        """Have the agent read a picture, and wait for it."""
        asked = _Asked(picture.client, picture.at)
        with self._guard:
            if self._asked.setdefault(job, asked) is not asked:
                return Read(None, AT_ONE)
        by = clock.of(self._store, job)
        time, day = by.written(picture.at, "%H:%M"), str(by.date(picture.at))
        # As the tools write a moment: one that comes twice has its offset right behind it.
        moment = by.written(picture.at, "%Y-%m-%dT%H:%M:%S").replace(" ", "")
        self._store.reads.leave(job, AGENT, "picture", picture.at, picture.at, picture.client)
        try:
            self._service.asking.leave(job, CHAT)
            came = self._service.asking.ask(job, CHAT, QUESTION.format(
                day=f"{calendar_weeks.weekday(day)}, {day},", time=time, moment=moment),
                picture.jpeg)
        finally:
            with self._guard:
                del self._asked[job]
        if asked.week is None:
            if came.answer:
                return Read(None, NOT_KEPT.format(says=_short(came.answer)))
            return Read(None, came.sentence.replace(asking.SAYS[asking.LATE][0], TOO_LONG))
        failed = asked.week["failed"]
        if failed and failed["picture"] == picture.at:
            return Read(None, NO_WEEK.format(time=time, why=failed["reason"]))
        return Read(asked.week)

    # By itself

    def look(self, job: str) -> Read | None:
        """Have the week read by itself, where the person has switched that on (`job_settings`) and
        a calendar was in front for `STOOD` seconds, `APART` seconds after the last picture at the
        least. None where nothing is to be read, and where today's `A_DAY` were."""
        weeks = self._store.calendar
        if not self._store.job_settings.all(job)["read_calendar"] or self.hindered(job):
            return None
        by = clock.of(self._store, job)
        today = by.date(self._store.clock())
        if weeks.read_by_itself(job, str(today)) >= A_DAY:
            return None
        picture = self._newest(
            job, max(by.day(today)[0], weeks.last_picture(job) + APART), STOOD)
        if picture is None:
            return None
        # It counts before the agent is asked, so a server that is ended meanwhile, and one whose
        # agent says nothing, does not ask again and again.
        weeks.reads_by_itself(job, str(today), picture.at)
        return self.read(job, picture)

    def run(self, stop: threading.Event, every: float = EVERY) -> None:
        """Until `stop` is set, look every so many seconds at every job. What is wrong with one
        holds up no other, and stands in the log once until a look at it went well again."""
        failing = set()
        while not stop.wait(every):
            for job in [one["slug"] for one in self._store.jobs()]:
                if stop.is_set():
                    return
                try:
                    self.look(job)
                    failing.discard(job)
                except Exception as error:
                    if job not in failing:
                        log.warning("the calendar of %s could not be read by itself: %s", job,
                                    error)
                    failing.add(job)

    # What the request of the tool asks (`jobos.server.calendar_api`)

    def meant(self, job: str, moment: float) -> tuple[str, float] | None:
        """The pairing and the moment of the picture that the agent is asked about just now, where
        it says something of this moment. None where it is asked about none, or about another
        one."""
        with self._guard:
            asked = self._asked.get(job)
            return (asked.client, asked.at) if asked and abs(asked.at - moment) <= NEAR else None

    def took(self, job: str, moment: float, week: dict) -> None:
        """What an agent has said of the picture of this moment was taken, and this is the week as
        it is kept since."""
        with self._guard:
            asked = self._asked.get(job)
            if asked and asked.at == moment:
                asked.week = week

    # Which picture

    def _newest(self, job: str, since: float, stood: float = 0.0,
                waits: bool = False) -> Picture | None:
        """The newest picture on which a calendar was in front since this moment, for so many
        seconds at the least. With `waits` one of this computer that is still on its way to the disk
        is waited for: an older one is not of the week that the person has in front now."""
        shown = [one for one in self._windows(job, since)
                 if one["until"] - one["start"] >= stood and is_calendar(one)]
        for one in sorted(shown, key=lambda one: one["until"], reverse=True)[:TRIES]:
            left = one["until"] + ON_ITS_WAY - self._store.clock() \
                if waits and one["client"] == self._calls.own(job) else 0.0
            # Counted, because a clock that is put back would hold it up.
            for again in range(1 + max(0, math.ceil(left / AGAIN))):
                if again:
                    time.sleep(AGAIN)
                for at in dict.fromkeys(
                        max(math.ceil(one["start"]), math.floor(one["until"] - back))
                        for back in BACK):
                    jpeg = self._cut(job, one["client"], at)
                    if jpeg:
                        return Picture(one["client"], at, jpeg)
        return None

    def _windows(self, job: str, since: float) -> list[dict]:
        """The windows that were in front since this moment, as the records have them, and those of
        this computer that its recorder has written into its own files since."""
        now, own = self._store.clock(), self._calls.own(job)
        windows = front_api.found(self._store, job, since, now)["windows"]
        if own is None:
            return windows
        with contextlib.suppress(OSError):
            for file in front_log.written(leave_out.kept_in(self._dirs) / "front"):
                with contextlib.suppress(OSError, ValueError):      # one that goes meanwhile
                    said = front_log.entry(file)
                    ends = [*(row[0] for row in said["rows"][1:]), said["to"]]
                    windows += [
                        {"client": own, "start": max(at, since), "until": min(until, now),
                         "app": app, "name": name, "title": title}
                        for (at, app, name, title), until in zip(said["rows"], ends)
                        if max(at, since) < min(until, now)]
        return windows

    def _cut(self, job: str, client: str, at: int) -> bytes:
        """The screen of a pairing at a second, as a JPEG, and nothing where there is no picture.
        Of this computer it can be in a film that is still where the recorder writes."""
        if client == self._calls.own(job):
            where = self._calls.ring()
            films = [one for one in ring.list_segments(where)
                     if one.track == ring.VIDEO and one.start <= at]
            with contextlib.suppress(timeline.TimelineError):
                jpeg = films and timeline.cut_frame(where / films[-1].name, at - films[-1].start,
                                                    None, self._service.ffmpeg)
                if jpeg:
                    return jpeg
        with contextlib.suppress(timeline.TimelineError):
            return timeline.frame(self._store, self._service.archive, job, at, [client], None,
                                  self._service.ffmpeg)
        return b""


def start(reader: Reader, stop: threading.Event) -> threading.Thread:
    """Run `Reader.run` in a thread of its own. Returns it, which ends once `stop` is set and the
    questions of the server are over, and which the caller joins before it closes the records."""
    thread = threading.Thread(target=reader.run, args=(stop,), name="jobos-calendar", daemon=True)
    thread.start()
    return thread


def _short(text: str) -> str:
    """The beginning of what the agent wrote, on one line."""
    line = " ".join(text.split())
    return line if len(line) <= SHOWN else line[:SHOWN].rstrip() + " ..."
