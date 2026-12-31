"""What the tests of the calendar share (`jobos.server.calendar_weeks`): a job with a computer, and
the week over the turn of a year as an agent says it from a picture of the screen."""

import contextlib
import copy
import re
from datetime import date, datetime, timedelta

from jobos.server.refused import Refused
from tests import care_records_case

MONDAY = date(2026, 12, 28)
DAYS = [str(MONDAY + timedelta(days=number)) for number in range(7)]

STAND_UP = {"title": "Stand-up", "day": "2026-12-28", "begin": "09:00", "end": "09:15"}
COUNT = {"title": "Stock count, north", "day": "2026-12-29", "begin": "10:30", "end": "12:00"}
REVIEW = {"title": "Review of the count", "day": "2026-12-30", "begin": "14:00"}
PARTY = {"title": "New Year at the lake", "day": "2026-12-31", "begin": "19:00", "end": "01:30",
         "end_day": "2027-01-01"}
CLOSED = {"title": "Office closed", "day": "2027-01-01", "all_day": True}
BLURRED = {"what": "a block whose title is too small to read", "day": "2027-01-02"}

LINES = [{"hour": "07:00", "y": 100.0}, {"hour": "20:00", "y": 880.0}]
COLUMNS = [{"day": DAYS[0], "x": 60.0}, {"day": DAYS[-1], "x": 840.0}]
"""Where two hours and two days of the grid lie on every picture here: a minute takes one of a
thousand, and a day 130."""


def placed(meeting: dict) -> dict:
    """A meeting with the place of its block on such a picture, where it has none and begins at a
    time."""
    begin = re.fullmatch("([0-9]+):([0-9]+)", str(meeting.get("begin")))
    if begin is None:
        return meeting
    with contextlib.suppress(TypeError, ValueError):        # a day that is none has no column
        days = (date.fromisoformat(meeting["day"]) - MONDAY).days
        meeting = {"left": 60.0 + 130 * days, **meeting}
    return {"top": 100.0 + int(begin[1]) * 60 + int(begin[2]) - 7 * 60, **meeting}


WEEK = {"days": DAYS, "from": "07:00", "to": "20:00", "lines": LINES, "columns": COLUMNS,
        "meetings": [*map(placed, (STAND_UP, COUNT, REVIEW, PARTY, CLOSED))], "left_out": [BLURRED]}
"""A picture of a whole week, with a meeting of every kind: one with an end, one without, one over
midnight and one for a whole day."""


def at(text: str) -> int:
    """The moment of a date and time by UTC."""
    return int(datetime.fromisoformat(f"{text}+00:00").timestamp())


def said(*meetings: dict, **more) -> dict:
    """What an agent says of a picture that shows these meetings, by default in the days and the
    hours of `WEEK`."""
    return copy.deepcopy({**WEEK, "meetings": [placed(one) if isinstance(one, dict) else one
                                               for one in meetings], "left_out": [], **more})


def shifted(week: dict, days: int) -> dict:
    """The same week so many days later."""
    def later(day: str) -> str:
        return str(date.fromisoformat(day) + timedelta(days=days))

    def moved(one: dict | str) -> dict | str:
        return one if isinstance(one, str) else {
            key: later(value) if key in ("day", "end_day") else value for key, value in one.items()}

    return {**week, "days": [later(day) for day in week["days"]],
            **{key: [moved(one) for one in week[key]]
               for key in ("columns", "meetings", "left_out") if key in week}}


class Case(care_records_case.Case):
    """The job `acme`, whose clock is UTC, on the Monday of `WEEK` at noon."""

    def setUp(self):
        super().setUp()
        self.store._connection.execute("PRAGMA synchronous = OFF")
        self.now = at("2026-12-28T12:00")
        # A case of the commands has paired one already.
        self.client = getattr(self, "client", None) or self.paired()
        self.store.job_settings.change("acme", {"zone": "UTC"}, "command")
        self.calendar = self.store.calendar

    def keeps(self, given: dict = WEEK, picture: float | None = None, client=None) -> dict:
        """An agent says what a picture shows, by default one that was taken a minute ago."""
        return self.calendar.keep("acme", (client or self.client).id,
                                  self.now - 60 if picture is None else picture, given)

    def refused(self, sentence: str, given: dict, **more) -> Refused:
        with self.assertRaises(Refused) as caught:
            self.keeps(given, **more)
        self.assertIn(sentence, str(caught.exception))
        return caught.exception

    def week(self, day: date | str = MONDAY) -> dict:
        return self.calendar.week("acme", date.fromisoformat(str(day)))

    def titles(self, day: date | str = MONDAY) -> dict[str, list[str]]:
        """What stands on each day of a week that has something, by its title."""
        return {one["day"]: [entry["title"] for entry in (*one["all_day"], *one["meetings"])]
                for one in self.week(day)["days"] if one["all_day"] or one["meetings"]}
