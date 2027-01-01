"""What was recorded for a job, for whoever asks in the bot: two reports, the record of the last day
(`Digest`), and questions to the job's agent (`Ask`).

JobOS makes no answer of its own. The record of a day is a note that the agent wrote
(`jobos.server.notes`), and is shown as it stands there. Everything else goes to the agent with
`jobos.server.asking.Asking.ask`, which waits for the answer in a thread of the bot. Whoever may not
see the tasks of the job asks in a chat in which the agent is refused these
(`jobos.hermes_plugin.readers`).

Each person has a chat with the agent of their own, so nobody goes on from what somebody else asked.
It begins with the button Ask and goes on with whatever its person writes, until they open the menu:
an answer is shown as a question of the bot that may be answered and need not be (`Desk.ask`).

A report (`jobos.server.bot.reports`) takes a minute and some of the person's plan, so the agent
writes one for a job at a time. Whoever asks for the same one meanwhile gets it too. One that was
asked for by an admin goes to nobody else, because it can name a task.
"""

from __future__ import annotations

import re
import secrets
import threading
from dataclasses import dataclass, field
from datetime import date

from jobos.server import asking, clock, telling
from jobos.server.bot import computers, reports, times
from jobos.server.bot.feature import MENU, Bold, Button, Feature, Person, Press, Screen, in_rows

WAITS = 600.0
"""For how many seconds the bot waits for a question after the button Ask was pressed. What somebody
writes later is not taken for one."""

GOES_ON = 86400.0
"""For how many seconds after an answer the next message goes on from it."""

ASK = ("What do you want to know about what was recorded? Write it here, with a picture if one "
       "belongs to it.\n\nWhat you write after the answer goes on from there, until you open the "
       "menu.")

AT_WORK = "The agent looks into the record. That takes about half a minute as a rule."

WRITES = "The agent writes {}. That takes about a minute as a rule."

REPORTS = "report"
"""The key of the chat with the agent in which the reports of a job are written."""

REPORT_SECONDS = 600.0
"""For how long the agent is at a report at the most. One of a Monday is about three days."""

STILL = "The agent is at your last question still. Wait for its answer, or stop it."

NO_WORDS = ("A picture alone is no question. Send it again, and write under it what you want to "
            "know.")

BACK = (Button("Memory"), MENU)

WRITE_AGAIN = "The agent is done with your last question by now. Write this again if it is one too."

NO_REPORT = Screen(("That did not work. Ask for the report again.",), (BACK,))

_HEADING = re.compile(r" {0,3}#{1,6} +(.+?)(?: +#+)? *")
_BOLD = re.compile(r"(?<![\w*])\*\*(?=\S)([^*]+)(?<=\S)\*\*(?![\w*])")


@dataclass
class _Report:
    """A report that the agent writes now."""

    what: str
    """`reports.PAST` or `reports.NEXT`."""
    at: float
    """When it was asked for."""
    who: int
    """Who asked for it first. They can stop it."""
    least: str
    """The least role that may see it."""
    name: str = field(default_factory=lambda: secrets.token_hex(4))
    readers: set[int] = field(default_factory=set)
    """Everybody who asked for it."""
    over: threading.Event = field(default_factory=threading.Event)
    came: Screen = NO_REPORT


class Memory(Feature):
    """The buttons under Memory."""

    name = "mem"
    label = "Memory"

    def __init__(self, asks: asking.Asking, present):
        """`present` is the server's `jobos.server.present.Present`, which has the last minutes
        sent before the agent looks for them."""
        self._asking, self._present = asks, present
        self._guard = threading.Lock()
        self._asked: dict[tuple[str, int], str] = {}
        """The question that the agent is at for somebody, by the job and the person: a name that no
        other question has, also after the server was started anew."""
        self._reports: dict[str, _Report] = {}      # the one of each job that is written now

    def pressed(self, press: Press) -> Screen | str | None:
        what, _, rest = press.data.partition(":")
        if what in reports.LABELS:
            return self._report(press, what)
        if what == "digest":
            return self._digest(press.job)
        if what == "ask":
            return self._ask(press)
        if what == "stop":
            return self._stop(press, rest)
        return Screen((Bold("Memory"), "\nWhat was recorded for this job, and what its agent "
                                       "finds there."),
                      (*in_rows((*(Button(label, name) for name, label in reports.LABELS.items()),
                                 Button("Digest", "digest"), Button("Ask", "ask"))), (MENU,)))

    # The reports

    def _report(self, press: Press, what: str) -> Screen | str | None:
        """Have the agent write a report, or have somebody wait for the one that it writes."""
        hindered = self._asking.hindered(press.job, reads=not press.who.may("admin"))
        if hindered:
            return Screen((asking.sentence(**hindered),), (BACK,))
        who, there = press.who, _Report(what, self.bots.store.clock(), press.who.number,
                                        "admin" if press.who.may("admin") else "subscriber")
        with self._guard:
            first = self._reports.setdefault(press.job, there)
            if first.what != what or not who.may(first.least) or who.number in first.readers:
                return _instead(first, what, who)
            first.readers.add(who.number)
        press.desk.later(lambda: self._write(press, there) if first is there else
                         self._wait_for(press, first), who)
        return None

    def _write(self, press: Press, report: _Report) -> None:
        """Have the agent write a report, and show it in the place of the message that says so."""
        store, job = self.bots.store, press.job
        by, label, on = clock.of(store, job), reports.LABELS[report.what], None
        lost = _lost(f"{label}. Ask for it again.")
        try:
            on = press.desk.show(press.who, Screen((WRITES.format(label),),
                                                   ((_stopping(report.name),),)),
                                 on=press.on, least=report.least, lost=lost)
            if on is None:
                return
            self._present.ask(job)
            self._asking.leave(job, REPORTS)
            asked = reports.asks(report.what, by, report.at, store.calendar.was_read(job))
            unread = reports.unread(store, job, by, store.clock())
            came = self._asking.ask(job, REPORTS, asked, seconds=REPORT_SECONDS,
                                    reads=report.least == "subscriber")
            lacks = reports.lacks(store, job, by, unread, store.clock())
            when = reports.of_when(report.what, by, report.at)
            report.came = Screen(
                (Bold(label), f"\n{when} {reports.UNCHECKED}\n\n",
                 *marked(came.answer, reports.HEADS[report.what]),
                 *([f"\n\n{lacks}"] if lacks else [])) if came.answer else
                (came.sentence.replace(asking.SAYS[asking.STOPPED][0], f"{label} was stopped."),),
                (BACK,))
        finally:
            with self._guard:
                del self._reports[job]
            report.over.set()
        press.desk.show(press.who, report.came, on=on, least=report.least, lost=lost)

    @staticmethod
    def _wait_for(press: Press, report: _Report) -> None:
        """Show somebody the report that another one had asked for."""
        label = reports.LABELS[report.what]
        lost = _lost(f"{label}. Ask for it again.")
        on = press.desk.show(press.who, Screen((WRITES.format(label),), ((MENU,),)), on=press.on,
                             least=report.least, lost=lost)
        report.over.wait()
        if on is not None:
            press.desk.show(press.who, report.came, on=on, least=report.least, lost=lost)

    # The record of the last day

    def _digest(self, job: str) -> Screen:
        """The newest record of a day. Where today has none yet, it says when that comes."""
        store = self.bots.store
        by, now, note = clock.of(store, job), store.clock(), store.notes.last_day(job)
        today, says = by.date(now), []
        if note:
            says.append(f"The record of {times.day(date.fromisoformat(note['day']), today)}, "
                        f"written at {times.written(by, note['changed'], now)}.")
        if note is None or note["day"] < today.isoformat():
            says += ["Today's is not written yet." if note else "No day has a record yet.",
                     self._comes(job, by, now)]
        title = (Bold(note["title"]), "\n") if note else ()
        text = ("\n\n", *marked(note["text"])) if note else ()
        return Screen((*title, " ".join(says), *text), (BACK,))

    def _comes(self, job: str, by: clock.Clock, now: float) -> str:
        """When the agent writes the record of today, or what has it write one."""
        said = computers.daily_pass(self.bots.dirs, job, by, now)
        if said and said != computers.NO_PASS:
            return said
        hindered = self._asking.hindered(job)
        if hindered:
            return asking.sentence(**hindered)
        return (f"{computers.NO_PASS} On the computer with the server, "
                f"{self._asking.install(job)} --evening 18:30 has it write one each day.")

    # Questions

    def _ask(self, press: Press) -> Screen | None:
        with self._guard:
            question = self._asked.get((press.job, press.who.number))
        if question:
            return _still(question)
        hindered = self._asking.hindered(press.job, reads=not press.who.may("admin"))
        if hindered:
            return Screen((asking.sentence(**hindered),), (BACK,))
        self._asking.leave(press.job, _chat(press.who))
        press.desk.ask(press.who, "ask", ASK, seconds=WAITS, on=press.on)
        return None

    def holds(self, press: Press) -> bool:
        """While the agent is at a question of theirs, so that what they write meanwhile does not
        open the menu."""
        with self._guard:
            return (press.job, press.who.number) in self._asked

    def said(self, press: Press, text: str, picture: bytes | None) -> Screen | None:
        whose, question = (press.job, press.who.number), secrets.token_hex(4)
        with self._guard:
            there = self._asked.get(whose)
            if there is None and text and press.what:
                self._asked[whose] = question
        if there:
            return _still(there)
        if not press.what:
            return Screen((WRITE_AGAIN,), (BACK,))
        if not text:
            press.desk.ask(press.who, "ask", NO_WORDS, seconds=WAITS)
            return None
        self._present.ask(press.job)
        press.desk.later(lambda: self._answer(press, question, text, picture), press.who)
        return None

    def _answer(self, press: Press, question: str, text: str, picture: bytes | None) -> None:
        """Have the agent answer, and show what it says in the place of the message that it is at
        it. Who gets the answer is looked up again then: one for an admin can name a task."""
        desk, who, reads = press.desk, press.who, not press.who.may("admin")
        least = "subscriber" if reads else "admin"
        lost = _lost(f"the answer to {telling._quoted(text, telling.FIRST)}. Ask it again.")
        try:
            on = desk.show(who, Screen((AT_WORK,), ((_stopping(question),),)), least=least,
                           lost=lost)
            if on is None:
                return
            came = self._asking.ask(press.job, _chat(who), text, picture, reads=reads)
            desk.ask(who, "ask", Screen(marked(came.answer) or (came.sentence,), ((MENU,),)),
                     seconds=GOES_ON, on=on, least=least, yields=True, lost=lost)
        finally:
            with self._guard:
                del self._asked[press.job, who.number]

    def _stop(self, press: Press, name: str) -> str:
        """Have the agent end the question or the report of this name. The button of an older one
        ends no other."""
        who, chat = press.who.number, ""
        with self._guard:
            report = self._reports.get(press.job)
            if self._asked.get((press.job, who)) == name:
                chat = _chat(press.who)
            elif report and (report.name, report.who) == (name, who):
                chat = REPORTS
        if chat and self._asking.interrupt(press.job, chat):
            return "The agent is told to stop."
        return "That is over."


def _chat(who: Person) -> str:
    """The key of somebody's chat with the agent (`Asking.ask`)."""
    return f"bot:{who.number}"


def _stopping(question: str) -> Button:
    return Button("Stop", f"stop:{question}")


def _lost(what: str) -> Screen:
    """What somebody gets in the place of an answer for which there was no network."""
    return Screen(("Telegram could not be reached for a quarter of an hour, so you did not get "
                   f"{what}",), (BACK,))


def _still(question: str) -> Screen:
    return Screen((STILL,), ((_stopping(question), MENU),))


def _instead(report: _Report, what: str, who: Person) -> str:
    """What somebody is told who asks for a report and does not get the one that is written."""
    label = reports.LABELS[report.what]
    if not who.may(report.least):
        return "The agent writes a report for the owner or an admin now. Ask for yours in a minute."
    if report.what != what:
        return f"The agent writes {label} now. Ask for {reports.LABELS[what]} once that is there."
    return f"The agent writes {label} already. It comes in this chat."


def marked(text: str, heads: tuple[str, ...] = ()) -> tuple[str, ...]:
    """A text of the agent as the parts of a screen: its headings and its bold words are bold there,
    and so is a line with nothing but one of `heads`. Every other sign stays what it is, as in the
    lines of a program. A record was not written for the bot, and a model does not always write what
    it was asked for."""
    parts, is_code = [], False
    for line in text.split("\n") if text else ():
        is_code ^= line.lstrip().startswith("```")
        heading = _HEADING.fullmatch(f"# {line}" if line.strip(" :*") in heads else line)
        pieces = [line] if is_code else ["", heading[1].replace("**", ""), ""] if heading \
            else _BOLD.split(line)
        parts += [*(Bold(piece) if at % 2 else piece for at, piece in enumerate(pieces)), "\n"]
    return tuple(part for part in parts[:-1] if part)
