"""Preparing a meeting in the bot.

The person takes a meeting of the calendar or writes the title of another one, says what it is about
or skips that, and takes how much is prepared (`preparing.SIZES`). The size that fits the time which
is left is marked, and nothing keeps them from another one. The agent writes it meanwhile, and it
comes as a message of its own. "Join now" asks no agent: it shows the newest records that fit the
title.

Half an hour before a meeting for which nothing is prepared the bot offers to do it, once.

What is wrong in a preparation the owner and the admins can correct. That stands under it, and the
agent is told it when it prepares the meeting again.

What somebody has chosen up to the size is in memory alone. After the server was started anew they
choose the meeting again.
"""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass

from jobos.server import calendar_weeks, clock, preparing
from jobos.server.bot import times
from jobos.server.bot.desk import Desk
from jobos.server.bot.feature import MENU, Bold, Button, Feature, Press, Screen
from jobos.server.bot.records import marked
from jobos.server.preparing import SIZES
from jobos.server.refused import Refused

OFFER = "prepare"
"""The kind of the message that offers to prepare a meeting."""

BEFORE, WINDOW = 1800, 300
"""How many seconds before a meeting that is offered, and for how many from then on."""

LISTED = 8
"""How many meetings to come have a button, and how many that are prepared and in no calendar."""

WAITS = 600.0
"""For how many seconds the bot waits for a title, for what a meeting is about and for a
correction."""

ABOUT = 500
"""How many characters are taken of what somebody says a meeting is about, and of a title."""

ON_A_BUTTON = 40
"""How many characters of a title stand on a button."""

HELD = 200
"""How many choices are held in memory."""

SOON = 600
"""How many seconds before it begins a meeting is the one that somebody joins now."""

NONE = ("JobOS knows of no meeting to come. It has them from your calendar, once your agent has "
        "read a week of it: that is under Calendar.")

WHAT = "What is it about? Write it here, or skip it."

HOW_MUCH = "How much? Your agent looks longer for more."

WRITES = ("Your agent prepares \"{title}\". That takes up to {minutes} minutes, and what it wrote "
          "comes as a new message.")

DONE = "Your agent is done with \"{title}\"."

HALTED = "Stopped: \"{title}\"."
"""What stands there once somebody has stopped it. The message below says the rest."""

UNCHECKED = ("Your agent wrote this at {}. The quotes stand in the record, and what it made of "
             "them nobody has checked.")

GONE = "That was before the server was started anew. Choose the meeting again."

NOT_THERE = "That meeting is not in the calendar any more, as it was read last. Choose again."

NO_WORDS = "A picture is no answer to that. Write it in words."

FIX = "What is right? It stands under this from then on, also when it is made again."

OTHER, NOW = "other", "now"


@dataclass
class _Wanted:
    """A meeting that somebody wants to have prepared."""

    job: str
    title: str
    start: float | None
    about: str = ""


class Preparation(Feature):
    name = "prep"
    label = "Prepare a meeting"
    tells = (OFFER,)

    def __init__(self, prepares: preparing.Preparing):
        self._preparing = prepares
        self._wanted: dict[str, _Wanted] = {}       # by a name that no other choice has

    def needs(self, data: str) -> str:
        return "admin" if data.partition(":")[0] == "fix" else self.least

    def pressed(self, press: Press) -> Screen | str | None:
        what, _, rest = press.data.partition(":")
        name, _, more = rest.partition(":")
        if what == "meeting":
            return self._meeting(press, name)
        if what == OTHER:
            nobody = self._nobody(press.job)
            if nobody is None:
                press.desk.ask(press.who, OTHER, "What is the title of the meeting?", WAITS,
                               press.on)
            return nobody
        if what == "again":
            return self._again(press, name)
        if what in (NOW, "skip", "size"):
            press.desk.canceled(press.who)      # nobody waits any more for what it is about
        if what == NOW:
            return self._newest(press.job, self._chosen(press, name))
        if what == "skip":
            return self._sizes(press, name)
        if what == "size" and more in SIZES:
            return self._begin(press, name, more)
        if what == "held" and (held := self._note(press.job, name)):
            return self._shown(press.job, held)
        if what == "fix":
            press.desk.ask(press.who, f"fix:{name}", FIX, WAITS, least="admin")
            return None
        if what == "stop":
            return "Your agent is told to stop." if self._preparing.stop(press.job) else \
                "That is over."
        return self._list(press.job)

    # Which meeting

    def _list(self, job: str) -> Screen:
        store = self.bots.store
        by, now = clock.of(store, job), store.clock()
        coming = store.calendar.coming(job, now)[:LISTED]
        parts = [Bold(self.label), "\nYour agent looks into the record and writes what you can "
                                   "say, what you may be asked, and what is open."]
        if not coming:
            parts.append(f"\n\n{NONE}")
        hindered = self._preparing.hindered(job)
        if hindered:
            parts.append(f"\n\n{hindered}")
        rows = [(Button(f"{_when(by, one['start'], now)} {_short(one['title'])}"
                        f"{', prepared' if self._held(job, one) else ''}",
                        f"meeting:{_key(one)}"),) for one in coming]
        # Those of which nobody has said when they begin are in no calendar.
        rows += [(Button(f"{_short(one['title'])}, prepared", f"held:{one['note']}"),)
                 for one in store.preparations.every(job) if one["start"] is None][:LISTED]
        return Screen(tuple(parts), (*rows, (Button("Another meeting", OTHER),
                                             Button("Join now", NOW)), (MENU,)))

    def _held(self, job: str, one: dict) -> dict | None:
        return self.bots.store.preparations.of(job, one["title"], one["start"])

    def _meeting(self, press: Press, key: str) -> Screen | None:
        """What is prepared for a meeting of the calendar, and else the question what it is
        about."""
        store = self.bots.store
        one = next((one for one in store.calendar.coming(press.job, store.clock())
                    if _key(one) == key), None)
        if one is None:
            return self._list(press.job)._replace(parts=(NOT_THERE,))
        held = self._held(press.job, one)
        if held:
            return self._shown(press.job, held)
        return self._asks(press, self._want(press.job, one["title"], one["start"]))

    def _again(self, press: Press, note: str) -> Screen | None:
        held = self._note(press.job, note)
        if held is None:
            return self._list(press.job)
        return self._asks(press, self._want(press.job, held["title"], held["start"]))

    def _note(self, job: str, note: str) -> dict | None:
        return next((one for one in self.bots.store.preparations.every(job)
                     if one["note"] == note), None)

    def _want(self, job: str, title: str, start: float | None) -> str:
        name = secrets.token_hex(4)
        self._wanted[name] = _Wanted(job, title, start)
        for old in list(self._wanted)[:-HELD]:
            self._wanted.pop(old, None)
        return name

    def _chosen(self, press: Press, name: str) -> _Wanted | None:
        """The meeting of this job that somebody has chosen under this name."""
        wanted = self._wanted.get(name)
        return wanted if wanted and wanted.job == press.job else None

    def _nobody(self, job: str) -> Screen | None:
        """Why nothing can be prepared now, for whoever would else write something for nothing."""
        hindered = self._preparing.hindered(job)
        return Screen((hindered,), ((MENU,),)) if hindered else None

    def _asks(self, press: Press, name: str) -> Screen | None:
        """Ask what a meeting is about, unless nobody can prepare it."""
        nobody = self._nobody(press.job)
        if nobody:
            return nobody
        title = self._wanted[name].title
        press.desk.ask(press.who, f"about:{name}", Screen(
            (Bold(_short(title)), f"\n{WHAT}"), ((Button("Skip", f"skip:{name}"),),)), WAITS,
            press.on)
        return None

    # What somebody writes

    def said(self, press: Press, text: str, picture: bytes | None) -> Screen | None:
        what, _, name = press.what.partition(":")
        text = " ".join(text.split())[:ABOUT]
        if not text:
            press.desk.ask(press.who, press.what, NO_WORDS, WAITS)
            return None
        if what == OTHER:
            return self._asks(press, self._want(press.job, text, None))
        if what == "about":
            if wanted := self._chosen(press, name):
                wanted.about = text
            return self._sizes(press, name)
        try:
            return self._shown(press.job, self.bots.store.preparations.correct(press.job, name,
                                                                               text))
        except Refused as refused:
            return Screen((str(refused),), ((MENU,),))

    # How much, and the work

    def _sizes(self, press: Press, name: str) -> Screen:
        wanted = self._chosen(press, name)
        if wanted is None:
            return self._list(press.job)._replace(parts=(GONE,))
        fit = None if wanted.start is None else preparing.fits(
            wanted.start - self.bots.store.clock())
        rows = [(Button(f"{size.label}: up to {size.points} points, {size.seconds // 60} minutes"
                        f"{' (fits)' if key == fit else ''}", f"size:{name}:{key}"),)
                for key, size in SIZES.items()]
        late = wanted.start is not None and fit is None
        return Screen((Bold(_short(wanted.title)), f"\n{HOW_MUCH}"),
                      ((Button(f"Join now{' (fits)' if late else ''}", f"{NOW}:{name}"),),
                       *rows, (MENU,)))

    def _begin(self, press: Press, name: str, size: str) -> Screen | None:
        wanted = self._chosen(press, name)
        if wanted is None:
            return self._list(press.job)._replace(parts=(GONE,))
        press.desk.later(lambda: self._prepare(press, wanted, size), press.who)
        return None

    def _prepare(self, press: Press, wanted: _Wanted, size: str) -> None:
        """Have the agent prepare it, and send what came of it. That is a new message, because one
        that is changed makes no sound, and others can have come in the minutes meanwhile."""
        title = _short(wanted.title)
        on = press.desk.show(press.who, Screen((WRITES.format(
            title=title, minutes=SIZES[size].seconds // 60),), ((Button("Stop", "stop"),),)),
            on=press.on)
        if on is None:
            return
        came = self._preparing.prepare(press.job, wanted.title, wanted.start, wanted.about, size)
        ended = HALTED if came.sentence.startswith(preparing.STOPPED) else DONE
        press.desk.show(press.who, Screen((ended.format(title=title),)), on=on)
        press.desk.show(press.who, self._shown(press.job, came.kept) if came.kept else Screen(
            (came.sentence,), ((Button(self.label), MENU),)))

    def _shown(self, job: str, held: dict) -> Screen:
        """What is prepared for a meeting."""
        return Screen((Bold(held["name"]), f"\n{self._from(job, held)}\n\n", *marked(held["text"])),
                      ((Button("Make it again", f"again:{held['note']}"),
                        Button("Correct it", f"fix:{held['note']}")), (MENU,)))

    def _from(self, job: str, held: dict) -> str:
        """Who wrote it and when, and that nobody has checked it."""
        store = self.bots.store
        return UNCHECKED.format(times.written(clock.of(store, job), held["made"], store.clock()))

    def brief(self, job: str, moment: float) -> str | None:
        """What is prepared for the meeting that goes on in a call which began at this moment, for
        the chat of that call (`bot.meeting`), which shows it and gives it to the agent."""
        held = self.bots.store.preparations.at(job, moment)
        return held and f"# {held['name']}\n{self._from(job, held)}\n\n{held['text']}"

    # Without an agent

    def _newest(self, job: str, wanted: _Wanted | None) -> Screen:
        """The newest records that fit a meeting: the one that was chosen, and else of those that go
        on or begin within ten minutes by the calendar the one whose begin is the nearest."""
        store = self.bots.store
        by, now = clock.of(store, job), store.clock()
        nearest = min((one for one in store.calendar.coming(job, now, days=1)
                       if one["start"] <= now + SOON),
                      key=lambda one: abs(one["start"] - now), default={"title": "", "start": None})
        title, start = (wanted.title, wanted.start) if wanted else \
            (nearest["title"], nearest["start"])
        held = store.preparations.of(job, title, start)
        records, does_fit = preparing.fitting(store, job, title, by)
        parts = [Bold(_short(title) if title else "Join now")]
        if title and not does_fit and records:
            parts.append("\nNo record has a word of this title. These are the newest.")
        elif not records:
            parts.append("\nNothing is written down for this job yet.")
        for one in records:
            parts += [f"\n\n{one.text}\n", f"({one.where})"]
        prepared = ((Button("What was prepared", f"held:{held['note']}"),),) if held else ()
        return Screen(tuple(parts), (*prepared, (MENU,)))

    # Half an hour before

    def look(self, desk: Desk) -> None:
        store = desk.store
        now, by = store.clock(), clock.of(store, desk.job)
        starts: dict[float, list[dict]] = {}
        for one in store.calendar.coming(desk.job, now, days=1, sure=True):
            if one["start"] - BEFORE <= now and one["start"] != self._preparing.at(desk.job) \
                    and not self._held(desk.job, one):
                starts.setdefault(one["start"], []).append(one)
        if starts and self._preparing.hindered(desk.job):
            return
        for start, those in starts.items():
            begins = by.written(start, "%H:%M")
            lines = [f"\n{begins}  {_short(one['title'])}" for one in those]
            desk.tell(OFFER, str(start), Screen(
                (Bold("Shall your agent prepare you for this?"), *lines),
                (*((Button("Prepare" if len(those) == 1 else f"Prepare {_short(one['title'])}",
                           f"meeting:{_key(one)}"),) for one in those), (MENU,))),
                until=start - BEFORE + WINDOW)


def _key(one: dict) -> str:
    """A name for a meeting of the calendar that fits into a button and is the same tomorrow."""
    return hashlib.sha256(f"{one['start']}\n{one['title']}".encode()).hexdigest()[:12]


def _short(title: str) -> str:
    return title if len(title) <= ON_A_BUTTON else title[:ON_A_BUTTON].rstrip() + " ..."


def _when(by: clock.Clock, start: float, now: float) -> str:
    """When a meeting begins, on its button: "14:00" today and "Thu 14:00" else."""
    on = by.date(start)
    day = "" if on == by.date(now) else f"{calendar_weeks.weekday(str(on))[:3]} "
    return f"{day}{by.written(start, '%H:%M')}"
