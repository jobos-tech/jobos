"""A stretch that is to be left out: what was recorded in it is deleted, for the owner and the
admins of a bot.

It is the deletion of `jobos server delete`, by the same call (`Deletions.by_owner`) and in the same
words. The person sees what goes and what stays, says that it is to be deleted, and is asked once
more. Only the second yes deletes. More than they were shown never goes: where something was
delivered meanwhile, nothing is deleted and they are shown anew.

The buttons have the seconds in their data, and nothing is kept here. "The last 15 minutes" are
those before the press that asked for them, however late the person says yes, and the button of an
old message can delete no other stretch than the one that stands above it.

What the lines name was written by an agent or said in a meeting, so a password is left out of them
as out of everything else that goes through Telegram.
"""

from __future__ import annotations

import re
import threading
from datetime import timedelta
from types import SimpleNamespace
from typing import Callable

from jobos.client import deletions as of_the_ring
from jobos.server import clock, rests, scrub
from jobos.server.bot.desk import attempted
from jobos.server.bot.feature import MENU, Bold, Button, Exact, Feature, Press, Screen, in_rows
from jobos.server.deletion import DeletionError, Deletions

MINUTES = (5, 15, 60)

WAITS = 900.0
"""For how many seconds what the person writes next is the stretch."""

LOOKS, DELETES = "JobOS looks up what goes.", "It is being deleted."

WHEN = ("Write from when to when, such as 14:05 to 14:20 or 14:05 to now. For another day: "
        "yesterday 14:05 to 14:20, or 2026-03-13 14:05 to 14:20.")

NOT_READ = "That is no stretch."

COMES = "That is still to come. Write the day too, where it was another one."

BACKWARD = "The end has to be later than the beginning. Over midnight, write both days."

NOTHING = "Nothing was deleted."

MORE = "By now more would go than you were shown, so nothing was deleted. This is what goes now:"

FAILED = ("Something went wrong. jobos server deletions {job} says whether it has deleted "
          "something, and the server's log says more.")

STAYS = "What this bot has sent stays in the chats."

BACK = (Button("Leave out a stretch"), MENU)

_NUMBERS = re.compile(r"(sure|yes):(\d{1,12}):(\d{1,12}):(\d{1,12}):(\d{1,12})", re.ASCII)
_BETWEEN = re.compile(r"\s+(?:to|until|till|-|\u2013)\s+", re.IGNORECASE)
_CLOSE = re.compile(r"(?<=\d)[-\u2013](?=\d{1,2}:\d\d)")
_MOMENT = re.compile(r"(?:(\d{4}-\d\d-\d\d|today|yesterday)\s+)?"
                     r"((?:[01]?\d|2[0-3]):[0-5]\d(?::[0-5]\d)?)", re.ASCII | re.IGNORECASE)


class Stretch(Feature):
    name = "cut"
    label = "Leave out a stretch"
    least = "admin"

    def __init__(self, deletions: Deletions):
        self._deletions = deletions
        self._guard = threading.Lock()
        self._at_work: set[tuple[str, str]] = set()     # each job with what is deleted of it now

    def pressed(self, press: Press) -> Screen | str | None:
        what, _, given = press.data.partition(":")
        if what == "last" and given in map(str, MINUTES):
            now = int(self.bots.store.clock())
            self._look(press, now - 60 * int(given), now)
            return None
        if what == "when":
            press.desk.ask(press.who, "when", WHEN, seconds=WAITS, on=press.on, least=self.least)
            return None
        if what == "no":
            return Screen((NOTHING,), (BACK,))
        if found := _NUMBERS.fullmatch(press.data):
            numbers = tuple(map(int, found.groups()[1:]))
            return self._sure(press.job, numbers) if what == "sure" else self._yes(press, numbers)
        return Screen((Bold(self.label), "\nWhat was recorded in it is deleted. You see first what "
                       "goes and what stays, and nothing brings it back."),
                      (*in_rows((*(Button(f"The last {minutes} minutes", f"last:{minutes}")
                                   for minutes in MINUTES),
                                 Button("From when to when", "when"))), (MENU,)))

    def said(self, press: Press, text: str, picture: bytes | None) -> None:
        store = self.bots.store
        try:
            first, last = typed(text or "", clock.of(store, press.job), int(store.clock()))
        except ValueError as error:
            press.desk.ask(press.who, "when", f"{_sentence(str(error))}\n\n{WHEN}", seconds=WAITS,
                           least=self.least)
            return
        self._look(press, first, last)

    # What goes, and the two questions

    def _look(self, press: Press, first: int, last: int) -> None:
        """Show what a deletion of this stretch would take."""
        def looked() -> Screen:
            return self._goes(press.job, self._deletions.by_owner(
                press.job, {"from": first, "to": last, "dry": True}), first, last)
        press.desk.later(lambda: self._worked(press, LOOKS, looked), press.who)

    def _goes(self, job: str, answer: dict, first: int, last: int, why: str = "") -> Screen:
        """The plan of a deletion in the words of the command, and the first question."""
        # The commands import the server's start, which imports the parts of the bot.
        from jobos.server import cli

        store = self.bots.store
        lines = cli._planned(answer, SimpleNamespace(job=job, client=None, keep_notes=False,
                                                     day_notes=False),
                             clock.of(store, job), first, last)
        text = "\n".join(scrub.cleaned(lines, rests.secrets(store, job)))
        reach = answer["removed"] or {"from": first, "to": last}
        return Screen((*((f"{why}\n\n",) if why else ()), *_with_commands(text)), ((
            Button("Delete it", f"sure:{first}:{last}:{reach['from']}:{reach['to']}"),
            Button("No", "no")),))

    def _sure(self, job: str, numbers: tuple[int, ...]) -> Screen:
        """The second question."""
        by = clock.of(self.bots.store, job)
        return Screen((f"Delete what was recorded for {job} from "
                       f"{by.span(*numbers[:2], sure=True)}?\n\nNothing brings it back.",),
                      ((Button("Yes, delete it", "yes:" + ":".join(map(str, numbers))),
                        Button("No", "no")),))

    def _yes(self, press: Press, numbers: tuple[int, ...]) -> str | None:
        """Delete what the person has confirmed twice. A second tap on the button is no other
        yes."""
        this = press.job, press.data
        with self._guard:
            if this in self._at_work:
                return DELETES
            self._at_work.add(this)

        def work() -> None:
            try:
                self._worked(press, DELETES, lambda: self._deleted(press.job, *numbers))
            finally:
                with self._guard:
                    self._at_work.discard(this)
        press.desk.later(work, press.who)
        return None

    def _deleted(self, job: str, first: int, last: int, begins: int, ends: int) -> Screen:
        from jobos.server import cli

        store = self.bots.store
        try:
            answer = self._deletions.by_owner(job, {
                "from": first, "to": last, "within": {"from": begins, "to": ends}})
        except DeletionError as error:
            if error.code != "changed":
                raise
            return self._goes(job, error.more, first, last, MORE)
        said = [cli._deleted(answer, clock.of(store, job))]
        here = attempted(lambda: of_the_ring.remove_deleted_there(
            self.bots.dirs, [client.id for client in store.clients() if client.job == job],
            first, last), f"the part {self.name} of the bot of {job}") or ()
        try:
            cli._refuse_unfinished(answer["unfinished"], job, len(here))
        except ValueError as left:
            said.append(_sentence(str(left)))
        return Screen(tuple(_with_commands("\n\n".join([*said, STAYS]))), (BACK,))

    def _worked(self, press: Press, says: str, work: Callable[[], Screen]) -> None:
        """Show that JobOS is at something, and in its place what came of it. What the person has
        confirmed is done also where neither can be shown now."""
        on = press.desk.show(press.who, Screen((says,)), on=press.on, least=self.least)
        screen = Screen((FAILED.format(job=press.job),), (BACK,))
        try:
            screen = work()
        except DeletionError as error:
            screen = Screen((_sentence(str(error)),), (BACK,))
        finally:
            press.desk.show(press.who, screen, on=press.on if on is None else on,
                            least=self.least)


def typed(text: str, by: clock.Clock, now: int) -> tuple[int, int]:
    """The stretch that a person wrote, in seconds since 1970, by the clock of the job: two times of
    today, or with a day before one or both, and `now` for the end. The second has the day of the
    first where it has none. A date with a time as `Clock.moment` names it is taken too. Raises
    `ValueError` with a sentence for everything else, and for a stretch that is not over."""
    ends = _BETWEEN.split(text.strip(), maxsplit=1)
    if len(ends) == 1 and "T" not in text:
        ends = _CLOSE.split(text.strip(), maxsplit=1)
    if len(ends) != 2:
        raise ValueError(NOT_READ)
    today = by.date(now)
    days, moments = {"today": today, "yesterday": today - timedelta(days=1)}, []
    day = str(today)
    for end in (one.strip() for one in ends):
        if moments and end.lower() == "now":
            moments.append(now)
        elif "T" in end:
            moments.append(int(by.moment(end, sure=True)))
            day = str(by.date(moments[-1]))
        elif found := _MOMENT.fullmatch(end):
            day = str(days.get((found[1] or day).lower(), found[1] or day))
            hour, _, rest = found[2].partition(":")
            moments.append(int(by.moment(f"{day}T{hour:0>2}:{rest}", sure=True)))
        else:
            raise ValueError(NOT_READ)
    first, last = moments
    if max(first, last) > now or first == now:
        raise ValueError(COMES)
    if last <= first:
        raise ValueError(BACKWARD)
    return first, last


def _with_commands(text: str) -> list[str]:
    """The text as parts of a screen, in which a tap copies each command."""
    return [Exact(part) if at % 2 else part for at, part in enumerate(text.split("`")) if part] \
        if text.count("`") % 2 == 0 else [text]


def _sentence(words: str) -> str:
    """The words of a refusal as a sentence. A command prints them behind its name."""
    return words[:1].upper() + words[1:] + ("" if words.endswith((".", "?")) else ".")
