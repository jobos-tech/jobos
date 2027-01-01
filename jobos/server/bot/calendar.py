"""The calendar in the bot: what stands in it today and in a week, having it read off the screen,
and that a meeting is about to begin.

Everything here is what an agent once read off a picture (`jobos.server.calendar_weeks`), and the
calendar can have been changed since. So each screen says from when its picture is and which hours
of a day stood on it. A week that nobody read, one that could not be read and one with nothing in it
have a sentence each.

A meeting is told ten minutes and one minute before it begins and when it does, each once. What
begins at the same moment is one message. Each of the three has a short time in which it can be
told (`STAGES`), and none comes later: not after the server was away, and not after the network was.
JobOS reminds of nothing that stands in a picture older than a week, and of no entry for a whole day
(`Weeks.coming`).
"""

from __future__ import annotations

from datetime import date, timedelta

from jobos.server import calendar_weeks, clock
from jobos.server.bot import times
from jobos.server.bot.desk import Desk
from jobos.server.bot.feature import MENU, Bold, Button, Feature, Press, Screen

SOON = "soon"
"""The kind of the messages that a meeting is about to begin."""

STAGES = ((600, 60, "In ten minutes"), (60, 30, "In one minute"), (0, 60, "Now"))
"""When a meeting is told: how many seconds before it begins, for how many seconds from then on, and
in which words. The parts of the bot look every `bots.LOOKS` seconds, which is less than each."""

TITLE = 120
"""How many characters of a title are shown."""

READS = "Your agent looks at the picture. That takes about half a minute."

HOW = ("Open your calendar as a week on the recorded computer, with the hours that you work, and "
       "press Capture.")

NOT_READ = f"Nobody has read this week off the screen yet. {HOW}"

NOT_SHOWN = "This day was not on the picture."

BY_ITSELF = ("Your agent can also read it by itself, twice a day at the most, when your calendar "
             "was on the screen. That takes a little of its model.")

IS_ON = "Your calendar is read by itself from now on."

NOT_SURE = ("The time zone of the job was changed since this was read, so JobOS reminds you of "
            "none of it. Have it read again.")

OLD = "That is more than a week ago, so JobOS reminds you of none of it."

TODAY, WEEK, CAPTURE = (Button("Today", "today"), Button("Week", "week"),
                        Button("Capture the week on screen", "read"))


class Calendar(Feature):
    name = "cal"
    label = "Calendar"
    tells = (SOON,)

    def __init__(self, reader):
        """`reader` is the server's `jobos.server.calendar_read.Reader`."""
        self._reader = reader

    def needs(self, data: str) -> str:
        return "admin" if data.partition(":")[0] == "itself" else self.least

    def pressed(self, press: Press) -> Screen | str | None:
        what, _, day = press.data.partition(":")
        if what == "week":
            return self._week(press.job, _monday(day) or self._current(press.job))
        if what == "read":
            return self._capture(press)
        if what == "itself":
            self.bots.store.job_settings.change(press.job, {"read_calendar": True}, "bot")
            return IS_ON
        return self._today(press.job)

    def _current(self, job: str) -> date:
        return self.bots.store.calendar.current(job, self.bots.store.clock())

    # What was read

    def _today(self, job: str) -> Screen:
        store = self.bots.store
        by, now = clock.of(store, job), store.clock()
        today = by.date(now)
        week = store.calendar.week(job, today)
        day = week["days"][today.weekday()]
        parts = [Bold(f"Today, {calendar_weeks.weekday(day['day'])}, {times.day(today, today)}")]
        if day["picture"] is not None:
            parts += [*_entries(day, by, now), _seen(day, by, now), *_doubts(week, day, by, now)]
        elif week["picture"] is not None:
            parts.append(f"\n{NOT_SHOWN}")
        else:
            parts.append(_lacks(week, by, now))
        return Screen(tuple(parts), ((WEEK,), (CAPTURE,), (MENU,)))

    def _week(self, job: str, first: date, more: str = "", rows: tuple = ()) -> Screen:
        """The week that begins with this Monday. `more` stands at its end, and `rows` are further
        buttons."""
        store = self.bots.store
        by, now = clock.of(store, job), store.clock()
        week, today = store.calendar.week(job, first), by.date(now)
        shown = [day for day in week["days"] if day["picture"] is not None]
        parts = [Bold(f"The week from {times.day(first, today)}")]
        for day in week["days"] if week["picture"] is not None else shown:
            parts += ["\n\n", Bold(_named(day, today))]
            parts += _entries(day, by, now) if day in shown else [f"\n{NOT_SHOWN}"]
        parts += [f"\n\nLeft out: {what}" for what in week["left_out"]]
        if week["picture"] is None:
            parts.append(_lacks(week, by, now))
        # A Sunday can be of another picture than the rest, where weeks begin with it.
        pictures = sorted({day["picture"] for day in shown}, reverse=True)
        for picture in pictures:
            those = [day for day in shown if day["picture"] == picture]
            between = " to " if len(those) > 2 else " and "
            parts.append(_seen(those[-1], by, now, "" if len(those) == 7 else between.join(
                dict.fromkeys((_named(those[0]), _named(those[-1]))))))
        if shown:
            parts += _doubts(week, max(shown, key=lambda day: day["picture"]), by, now)
        if more:
            parts.append(f"\n\n{more}")
        before, after = (Button(words, f"week:{first + timedelta(days=days)}")
                         for words, days in (("The week before", -7), ("The week after", 7)))
        return Screen(tuple(parts), ((before, after), *rows, (TODAY,), (CAPTURE,), (MENU,)))

    # Having it read

    def _capture(self, press: Press) -> Screen | None:
        hindered = self._reader.hindered(press.job)
        if hindered:
            return Screen((hindered,), ((TODAY, MENU),))
        press.desk.later(lambda: self._read(press), press.who)
        return None

    def _read(self, press: Press) -> None:
        """Have the agent read the week, and show it in the place of the message that says so."""
        job, store = press.job, self.bots.store
        on = press.desk.show(press.who, Screen((READS,), ((MENU,),)), on=press.on)
        if on is None:
            return
        offers = (press.who.may(self.needs("itself")) and not store.calendar.was_read(job)
                  and not store.job_settings.all(job)["read_calendar"])
        came = self._reader.capture(job)
        if came.week is None:
            shown = Screen((came.sentence,), ((CAPTURE,), (TODAY, MENU)))
        else:
            shown = self._week(job, date.fromisoformat(came.week["week"]), *(
                (BY_ITSELF, ((Button("Read it by itself", "itself"),),)) if offers else ()))
        press.desk.show(press.who, shown, on=on)

    # That it is about to begin

    def look(self, desk: Desk) -> None:
        store = desk.store
        by, now = clock.of(store, desk.job), store.clock()
        starts: dict[float, list[dict]] = {}
        for one in store.calendar.coming(desk.job, now, days=1, sure=True):
            starts.setdefault(one["start"], []).append(one)
        for start, those in starts.items():
            for before, lasts, words in STAGES:
                if start - before <= now < start - before + lasts:
                    desk.tell(SOON, f"{start}:{before}", Screen(
                        (Bold(f"{words}:"), *(f"\n{_line(one, by)}" for one in those)),
                        ((TODAY, MENU),)), until=start - before + lasts)


def _monday(text: str) -> date | None:
    """The first day of the week in which a day lies, None for a text that is none."""
    try:
        return calendar_weeks.monday(date.fromisoformat(text))
    except (OverflowError, ValueError):
        return None


def _named(day: dict, today: date | None = None) -> str:
    """A day of a week, as "Mon 28", and today with a word for it."""
    on = date.fromisoformat(day["day"])
    return f"{calendar_weeks.weekday(day['day'])[:3]} {on.day}{', today' if on == today else ''}"


def _lacks(week: dict, by: clock.Clock, now: float) -> str:
    """Why nothing is known of a week, and what the person can do."""
    failed = week["failed"]
    if failed is None:
        return f"\n\n{NOT_READ}"
    return (f"\n\nIt could not be read from the picture of "
            f"{times.written(by, failed['picture'], now)}: {failed['reason']}\n\n{HOW}")


def _seen(day: dict, by: clock.Clock, now: float, which: str = "") -> str:
    """From when the picture of a day is and which hours of it stood there. `which` names the days
    where a week is of several pictures."""
    begins, ends = by.day(date.fromisoformat(day["day"]))
    said = [f"{which + ': as' if which else 'As'} it stood on the screen at "
            f"{times.written(by, day['picture'], now)}."]
    if day["seen"] != [[begins, ends]]:
        hours = " and ".join(f"{by.written(first, '%H:%M')} to "
                             f"{'24:00' if last == ends else by.written(last, '%H:%M')}"
                             for first, last in day["seen"])
        said.append(f"It showed {hours}. What stands at another hour is not known.")
    return "\n\n" + "\n".join(said)


def _doubts(week: dict, day: dict, by: clock.Clock, now: float) -> list[str]:
    """What else has to be said of what was read, `day` being the one with the latest picture."""
    failed, said = week["failed"], []
    if failed and failed["picture"] > day["picture"]:
        said.append(f"The picture of {times.written(by, failed['picture'], now)} could not be "
                    f"read: {failed['reason']}")
    if week["moved"]:
        said.append(NOT_SURE)
    elif day["picture"] < now - calendar_weeks.SURE_SECONDS:
        said.append(OLD)
    return [f"\n{one}" for one in said]


def _entries(day: dict, by: clock.Clock, now: float) -> list[str]:
    """The lines about what stands on a day. The meeting that goes on or comes next today is
    bold."""
    parts = [f"\nThe whole day: {_short(one['title'])}" for one in day["all_day"]]
    is_today = str(by.date(now)) == day["day"]
    nearest = next((one for one in day["meetings"]
                    if now < (one["end"] or one["start"] + calendar_weeks.OPEN_SECONDS)), None)
    for one in day["meetings"]:
        line = _line(one, by)
        parts += ["\n", Bold(line) if is_today and one is nearest else line]
    parts += [f"\nLeft out: {what}" for what in day["left_out"]]
    return parts or ["\nNothing."]


def _line(meeting: dict, by: clock.Clock) -> str:
    """A meeting with its times: "09:00 to 09:15  Stand-up"."""
    start, end = meeting["start"], meeting["end"]
    until = ""
    if end is not None:
        midnight = by.day(by.date(start))[1]
        until = (" to 24:00" if end == midnight else
                 f" to {by.written(end, '%H:%M')}{' the day after' if end > midnight else ''}")
    return f"{by.written(start, '%H:%M')}{until}  {_short(meeting['title'])}"


def _short(title: str) -> str:
    return title if len(title) <= TITLE else title[:TITLE].rstrip() + " ..."
