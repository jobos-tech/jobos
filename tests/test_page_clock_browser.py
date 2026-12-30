"""The page's clock (`clock.js`) in a headless Chrome: how it reckons with a clock that is put
forward or back, and how it goes by the time zone of a job.

The clocks are the made-up ones of `clock_changes.json` (`tests/clock_case.py`), whose numbers hold
for everything that reckons with the clock of a job. The page's functions take a clock as a function
from a moment to the offset, and the steps make one of the numbers of each case. No browser has such
a clock among its time zones. So where a test is about what the page reads from the browser or
writes with it, the steps change what the browser shows of the one zone that a test may name
(`MADE_UP`).

A text with an offset is built from the numbers of the file, and a time in the reader's language by
the browser. How the clock goes where no job was chosen is in `tests/test_page_views_browser.py`,
whose way of driving the page this module uses.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import json
import re
import unittest

from jobos.hermes_plugin import clock as plugin_clock
from jobos.hermes_plugin import tools
from tests.clock_case import CASES, FILE, NOBODYS_ZONE, signed
from tests.test_page2_bars import DAY
from tests.test_page_browser import chrome
from tests.test_page_views_browser import Viewed

HOUR = 3600
AT = DAY + 10 * HOUR + 15 * 60 + 30     # 2026-03-14 10:15:30 UTC

# By how many seconds the clock of that one zone is behind UTC, as its name says in hours.
BEHIND = int(NOBODYS_ZONE.rpartition("+")[2]) * HOUR

CASE = {case.name: case for case in CASES}
BACK = CASE["back at 3:00"]
FORWARD = CASE["forward from 23:30 to 0:30"]

OVER = CASE["back from 0:01 to 23:01"]


MADE_UP = """
    /* The clock that the browser shows for the one zone, as a function from a moment to its
       offset. While it is null the browser shows the zone's own. */
    let made = null;
    (function () {
      const formats = Intl.DateTimeFormat.prototype;
      const format = Object.getOwnPropertyDescriptor(formats, "format").get;
      const parts = formats.formatToParts;
      /* The moment that the zone's own clock shows as the made-up one shows `moment`. */
      function instead(by, moment) {
        return made && by.resolvedOptions().timeZone === /*ZONE*/
          ? moment + (made(moment / 1000) + /*BEHIND*/) * 1000 : moment;
      }
      Object.defineProperty(formats, "format", { get: function () {
        const by = this;
        const write = format.call(by);
        return function (moment) { return write(instead(by, moment)); };
      } });
      formats.formatToParts = function (moment) {
        return parts.call(this, instead(this, moment));
      };
      const range = formats.formatRangeToParts;
      formats.formatRangeToParts = function (from, to) {
        return range.call(this, instead(this, from), instead(this, to));
      };
    }());
"""
"""Lines for the steps of a test: a stand-in for what the browser shows of `NOBODYS_ZONE`, for
which `/*ZONE*/` stands in them, as `/*BEHIND*/` does for `BEHIND`."""


def shown(case, moment, form="%H:%M:%S"):
    """What the clock of a case shows at a moment, without its offset."""
    return case.written(moment, f"{form} ").split()[0]


class Clocked(Viewed):
    """A page whose steps have `clock.js` as `clock` and the cases of the file as `CASES`."""

    BEGIN = """
    const clock = await import("/page/clock.js");
    const CASES = /*CASES*/;
    /* What the browser writes for each hour of a day. */
    seen.labels = Array.from({ length: 24 }, function (_, number) {
      return new Intl.DateTimeFormat(undefined,
        { hour: "numeric", timeZone: "UTC", hourCycle: "h23" }).format(number * 3600000);
    });
    /* The clock of a case, as the page's functions take one. */
    function by(one) {
      return function (moment) {
        return one.change === null || moment < one.change ? one.before : one.after;
      };
    }
    /* What the page reckons of a case, with the clock that it is given or with its own. */
    function reckoned(one, offset) {
      return {
        day: [clock.startOf(one.day, offset), clock.startOf(clock.moved(one.day, 1), offset)],
        dates: [one.begins - 1, one.begins, one.ends - 0.25, one.ends].map(function (moment) {
          return clock.dayOf(moment, offset);
        }),
        hours: clock.hours(one.day, offset),
        shown: one.hours.map(function (hour) { return clock.wall(hour[0], offset); }),
        typed: one.typed.map(function (typed) {
          const parts = typed.time.split("T");
          return { moments: clock.moments(Date.parse(typed.time + "Z") / 1000, offset),
                   read: clock.read(parts[0], parts[1], offset) };
        }),
        turns: [[one.begins, one.ends], [one.begins - 400 * 86400, one.ends + 400 * 86400]].map(
          function (stretch) { return clock.turns(stretch[0], stretch[1], offset); })
      };
    }
    """

    @classmethod
    def steps(cls):
        cases = json.loads(FILE.read_text(encoding="utf-8"))["cases"]
        steps = cls.BEGIN + cls.STEPS
        for name, value in {"CASES": cases, **cls.given()}.items():
            steps = steps.replace(f"/*{name}*/", json.dumps(value))
        return steps

    @classmethod
    def given(cls):
        """What else the steps are given, by the name that stands for it in them."""
        return {}

    def hour(self, case, start, number, twice):
        """An hour as the page gives it: its number and what the reader's language writes for it,
        both with the offset behind them where the hour comes twice."""
        behind = f" {signed(case.offset(start))}" if twice else ""
        return {"start": start, "name": f"{number}{behind}",
                "label": self.seen["labels"][number] + behind}

    def reckoned(self, case):
        """What the function of that name in the steps has to find for a case."""
        changes = [case.change] if case.change is not None else []
        return {
            "day": [case.begins, case.ends],
            "dates": [shown(case, moment, "%Y-%m-%d") for moment in (
                case.begins - 1, case.begins, case.ends - 0.25, case.ends)],
            "hours": [self.hour(case, one.start, one.hour, one.twice) for one in case.hours],
            "shown": [shown(case, one.start) for one in case.hours],
            # Of a time that comes twice the page gives both moments, and whoever typed it chooses.
            "typed": [{"moments": list(one.moments), "read": list(one.moments) or [one.read]}
                      for one in case.typed],
            # A change with which the day begins is none within it.
            "turns": [[one for one in changes if one != case.begins], changes]}


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Reckoned(Clocked):
    """What the page reckons with the made-up clocks."""

    STEPS = """
    seen.cases = CASES.map(function (one) { return reckoned(one, by(one)); });
    seen.stretches = /*STRETCHES*/.map(function (one) {
      return clock.marks(one.first, one.last, by(one));
    });
    seen.over = ["2026-11-07", "2026-11-08"].map(function (day) {
      return clock.hours(day, by(/*OVER*/));
    });
    seen.lately = CASES.map(function (one, number) {
      return /*LATELY*/[number].map(function (moment) {
        return clock.lastHours(moment, by(one));
      });
    });
    seen.missing = /*MISSING*/.map(function (typed) {
      const offset = by(CASES.filter(function (one) { return one.name === typed[0]; })[0]);
      return clock.read(typed[1], typed[2], offset).map(function (moment) {
        return [moment, clock.dayOf(moment, offset), clock.wall(moment, offset)];
      });
    });
    function read(text) {
      return clock.read("2026-03-14", text, by(CASES[0]));
    }
    seen.read = ["00:00", "10:15", "10:15:30", "23:59:59"].map(read);
    seen.unread = ["", null, "24:00", "10:60", "10:15:60", "9:15", "1015", "10:15:30.5", " 10:15",
      "10:15 ", "noon"].map(read).concat([clock.read("2026-02-30", "10:15", by(CASES[0]))]);
    """

    # Stretches around a change of a clock. Each begins and ends so many hours after the change. Of
    # each of its hours stand there when it begins, counted in the same way, what the clock shows
    # then, and whether it shows that hour before the change and after it.
    STRETCHES = (
        ("over the change", BACK, -1.5, 1.5,
         [(-1.5, 1, False), (-1, 2, True), (0, 2, True), (1, 3, False)]),
        ("from the change on", BACK, 0, 2, [(0, 2, True), (1, 3, False)]),
        ("up to the change", BACK, -1, 0, [(-1, 2, True)]),
        ("with the same hours of the day before", BACK, -26, 2,
         [*((begins, (begins + 27) % 24, False) for begins in range(-26, -1)),
          (-1, 2, True), (0, 2, True), (1, 3, False)]),
        ("over a change within an hour", FORWARD, -1.5, 1.5,
         [(-1.5, 22, False), (-0.5, 23, False), (0, 0, False), (0.5, 1, False)]),
        ("over midnight and the change, as the last hours can be", BACK, -5, 8,
         [(-5, 22, False), (-4, 23, False), (-3, 0, False), (-2, 1, False), (-1, 2, True),
          (0, 2, True), *((begins, begins + 2, False) for begins in range(1, 8))]))

    # Times that a day has not, and what the clock shows at the moment as which each is read.
    MISSING = (
        ("forward at 2:00", "2026-03-29", "02:30", ["2026-03-29", "03:30:00"]),
        ("forward at midnight", "2026-04-24", "00:00", ["2026-04-24", "01:00:00"]),
        ("forward from 23:30 to 0:30", "2026-05-08", "23:45", ["2026-05-09", "00:45:00"]),
        ("forward by half an hour at 2:00", "2026-10-04", "02:10:05", ["2026-10-04", "02:40:05"]))

    @staticmethod
    def around(case):
        """Moments before and after the change of a case, or in its first hour where it has none."""
        change = case.begins if case.change is None else case.change
        return [change + away for away in (-2 * HOUR - 1, -HOUR, -HOUR + 0.25, -HOUR // 2, -1,
                                           -0.5, 0, 1, HOUR - 1, HOUR, 2 * HOUR + 0.5)]

    @classmethod
    def given(cls):
        def numbers(case, **more):
            return {"before": case.before, "change": case.change, "after": case.after, **more}
        return {"OVER": numbers(OVER), "MISSING": [one[:3] for one in cls.MISSING],
                "LATELY": [cls.around(case) for case in CASES],
                "STRETCHES": [numbers(case, first=case.change + first * HOUR,
                                      last=case.change + last * HOUR)
                              for _, case, first, last, _ in cls.STRETCHES]}

    def test_the_clock_gives_the_numbers_of_the_made_up_changes(self):
        """When a day begins and ends, its hours with what stands under a bar for each and which of
        them come twice, the moments of a time that a person types, and the moment at which the
        offset changes."""
        self.assertEqual(len(set(self.seen["labels"])), 24)
        for case, seen in zip(CASES, self.seen["cases"], strict=True):
            with self.subTest(case=case.name):
                self.assertEqual(seen, self.reckoned(case))

    def test_an_hour_that_comes_twice_says_so_also_where_a_stretch_has_only_one_of_the_two(self):
        """One that a stretch has on two days does not come twice. An hour begins with a change of
        the clock too, whatever the clock shows then."""
        for one, seen in zip(self.STRETCHES, self.seen["stretches"], strict=True):
            name, case, _, _, hours = one
            with self.subTest(stretch=name):
                self.assertEqual(seen, [
                    self.hour(case, case.change + begins * HOUR, number, twice)
                    for begins, number, twice in hours])

    def test_a_clock_that_is_put_back_over_midnight_shows_an_hour_of_each_day_twice(self):
        """The new day has begun by then and does not end again, so it has the last hour of the day
        before once more. Its own last hour comes once."""
        old, new = self.seen["over"]
        self.assertEqual(old, [
            self.hour(OVER, OVER.begins + (number - 24) * HOUR, number, number == 23)
            for number in range(24)])
        self.assertEqual(new, [self.hour(OVER, one.start, one.hour, one.twice)
                               for one in OVER.hours])

    def test_the_last_hours_end_with_the_hour_that_runs_and_hold_the_twelve_before(self):
        """An hour ends where the clock shows the next full one, or is changed before that. Each
        second is looked at here."""
        for case, seen in zip(CASES, self.seen["lately"], strict=True):
            for now, found in zip(self.around(case), seen, strict=True):
                with self.subTest(case=case.name, now=now):
                    end = next(at for at in range(int(now) + 1, int(now) + HOUR + 1)
                               if (at + case.offset(at)) % HOUR == 0
                               or case.offset(at) != case.offset(at - 1))
                    self.assertEqual(found, {"start": end - 13 * HOUR, "end": end})
                    self.assertLessEqual(found["start"], now - 12 * HOUR)

    def test_a_time_that_the_day_has_not_is_read_by_the_offset_before_and_shown_as_another(self):
        for (name, day, text, became), seen in zip(self.MISSING, self.seen["missing"], strict=True):
            with self.subTest(case=name):
                [[moment, *shows]] = seen
                self.assertEqual(shows, became)
                self.assertGreaterEqual(moment, CASE[name].change)

    def test_a_typed_time_has_minutes_or_seconds_and_nothing_else_is_read(self):
        self.assertEqual(self.seen["read"], [[DAY], [AT - 30], [AT], [DAY + 86399]])
        self.assertEqual(self.seen["unread"], [[]] * 12)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Written(Clocked):
    """What the page reads from the browser and writes with it, where the browser shows the
    made-up clocks."""

    STEPS = MADE_UP + """
    const FORMS = {
      time: { hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" },
      minute: { hour: "2-digit", minute: "2-digit", hourCycle: "h23" },
      when: { dateStyle: "medium", timeStyle: "short", hourCycle: "h23" }
    };
    const alone = {};
    Object.keys(FORMS).forEach(function (name) {
      alone[name] = new Intl.DateTimeFormat(undefined,
        Object.assign({ timeZone: "UTC" }, FORMS[name])).format;
    });
    clock.chosen({ slug: "acme", name: "Acme Ltd", zone: /*ZONE*/ });
    seen.cases = CASES.map(function (one) {
      made = by(one);
      return reckoned(one);
    });
    const words = {
      longDay: { weekday: "long", year: "numeric", month: "long", day: "numeric" },
      shortDay: { weekday: "short", month: "short", day: "numeric" }
    };
    seen.days = CASES.map(function (one) {
      made = by(one);
      return Object.keys(words).map(function (name) {
        return [clock[name](one.day),
                new Intl.DateTimeFormat(undefined, Object.assign({ timeZone: "UTC" }, words[name]))
                  .format(Date.parse(one.day))];
      });
    });
    seen.around = /*AROUND*/.map(function (moments, number) {
      made = by(CASES[number]);
      return moments.map(function (moment) {
        const found = { offset: clock.offset(moment) };
        Object.keys(FORMS).forEach(function (name) {
          found[name] = [alone[name]((moment + made(moment)) * 1000), clock[name](moment)];
        });
        found.exact = clock.exact(moment);
        found.timed = clock.timed(moment);
        return found;
      });
    });
    /* What lasts for no minute, for a part of an hour, for some hours and for days. */
    const whole = new Intl.DateTimeFormat(undefined, Object.assign({ timeZone: "UTC" },
      FORMS.when));
    seen.lasted = /*AROUND*/.map(function (moments, number) {
      made = by(CASES[number]);
      return moments.map(function (moment) {
        return [0, 1200, 20000, 200000].map(function (seconds) {
          const ends = [moment, moment + seconds];
          const reads = ends.map(function (end) { return (end + made(end)) * 1000; });
          return [clock.fromTo(ends[0], ends[1]), ends.map(function (end) {
            return clock.when(end);
          }), reads.map(alone.when), whole.formatRange(reads[0], reads[1])];
        });
      });
    });
    """

    @staticmethod
    def again(case):
        """How many seconds the clock of a case shows a second time after its change."""
        return max(0, case.before - case.after) if case.change is not None else 0

    @classmethod
    def around(cls, case):
        """Moments at both ends of what the clock shows twice, and beside them and within a
        second. Where it shows nothing twice, they are around the change, or around the day."""
        change = case.begins if case.change is None else case.change
        again = cls.again(case)
        return [0, *(change + away for away in (
            -again - 1, -again, -again + 0.25, -1, -0.25, 0, again - 1, again - 0.25, again))]

    @classmethod
    def given(cls):
        return {"AROUND": [cls.around(case) for case in CASES], "ZONE": NOBODYS_ZONE,
                "BEHIND": BEHIND}

    def test_the_clock_reckons_with_what_the_browser_shows(self):
        """The same numbers follow where no function is given to reckon with."""
        for case, seen in zip(CASES, self.seen["cases"], strict=True):
            with self.subTest(case=case.name):
                self.assertEqual(seen, self.reckoned(case))
        for case, seen in zip(CASES, self.seen["around"], strict=True):
            with self.subTest(case=case.name):
                self.assertEqual([one["offset"] for one in seen],
                                 [case.offset(moment) for moment in self.around(case)])

    def test_a_day_in_words_is_that_of_its_date(self):
        """Whole, and short as under the bars. Also where the clock passes over the day, so that it
        has no moment."""
        for name, days in zip(CASE, self.seen["days"], strict=True):
            for written, alone in days:
                with self.subTest(case=name, day=alone):
                    self.assertEqual(written, alone)

    def test_a_time_that_comes_twice_is_written_with_its_offset_and_no_other_one_is(self):
        """A time, one without seconds, and one with its day in the reader's language."""
        for case, seen in zip(CASES, self.seen["around"], strict=True):
            again = self.again(case)
            for moment, found in zip(self.around(case), seen, strict=True):
                twice = again and case.change - again <= moment < case.change + again
                for name in ("time", "minute", "when"):
                    alone, written = found[name]
                    with self.subTest(case=case.name, moment=moment, form=name):
                        self.assertEqual(written, f"{alone} {signed(case.offset(moment))}"
                                         if twice else alone)

    def test_a_time_that_always_has_its_offset_has_it_once(self):
        for case, seen in zip(CASES, self.seen["around"], strict=True):
            for moment, found in zip(self.around(case), seen, strict=True):
                with self.subTest(case=case.name, moment=moment):
                    self.assertEqual(found["timed"],
                                     f"{found['time'][0]} {signed(case.offset(moment))}")

    def test_a_moment_with_its_offset_is_written_as_the_servers_commands_write_it(self):
        for case, seen in zip(CASES, self.seen["around"], strict=True):
            for moment, found in zip(self.around(case), seen, strict=True):
                with self.subTest(case=case.name, moment=moment):
                    self.assertEqual(found["exact"], f"{shown(case, moment, '%Y-%m-%d')} "
                                     f"{shown(case, moment)} {signed(case.offset(moment))}")

    def test_what_lasted_is_written_as_the_readers_language_writes_a_stretch_of_time(self):
        """With the page's word between its ends. The language has no place there for an offset,
        so both ends are whole where one of them comes twice."""
        kinds = set()
        for case, seen in zip(CASES, self.seen["lasted"], strict=True):
            for written, ends, alone, stretch in (one for lasted in seen for one in lasted):
                with self.subTest(case=case.name, ends=ends):
                    if ends[0] == ends[1]:
                        kinds.add("one time")
                        self.assertEqual(written, ends[0])
                    elif ends == alone:
                        kinds.add("the language's")
                        self.assertEqual(written, re.sub(r"\s*\u2013\s*", " to ", stretch))
                    else:
                        kinds.add("an offset")
                        self.assertEqual(written, " to ".join(ends))
        self.assertEqual(len(kinds), 3)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class TwentyFourHours(Clocked):
    """The page writes a time by the clock of 24 hours, whatever the reader's language does, because
    the agent's tools do and its answer stands beside the page's own times."""

    LANGUAGES = {"en-US": 12, "en-AU": 12, "hi-IN": 12, "ko-KR": 12, "es-CO": 12, "en-GB": 24,
                 "de-DE": 24, "es-ES": 24, "fr-FR": 24, "ja-JP": 24}
    """By how many hours the clock of the language goes where nobody asks for one."""

    TIMES = ("00:00:00", "00:05:07", "01:00:00", "09:20:30", "11:59:59", "12:00:00", "12:05:07",
             "13:00:00", "21:20:30", "23:59:59")

    STEPS = """
    const browser = Intl.DateTimeFormat;
    seen.languages = {};
    /*LANGUAGES*/.forEach(function (language) {
      /* The page names no language, so it gets the one of the browser. */
      Intl.DateTimeFormat = function (named, form) { return new browser(named || language, form); };
      clock.chosen({ slug: "acme", name: "Acme Ltd", zone: /*ZONE*/ });
      seen.languages[language] = {
        hours: new browser(language, { hour: "numeric" }).resolvedOptions().hour12 ? 12 : 24,
        times: /*MOMENTS*/.map(function (moment) {
          return {
            time: clock.time(moment), minute: clock.minute(moment), hour: clock.hour(moment),
            timed: clock.timed(moment), when: clock.when(moment),
            lasted: clock.fromTo(moment, moment + 1200), field: clock.wall(moment)
          };
        })
      };
    });
    Intl.DateTimeFormat = browser;
    """

    @classmethod
    def moments(cls):
        return [DAY + BEHIND + sum(int(part) * unit for part, unit in
                                   zip(time.split(":"), (HOUR, 60, 1))) for time in cls.TIMES]

    @classmethod
    def given(cls):
        return {"LANGUAGES": list(cls.LANGUAGES), "MOMENTS": cls.moments(), "ZONE": NOBODYS_ZONE}

    def every(self):
        """What the page writes of each moment in each language, behind the language, the time and
        the moment."""
        return [(language, *one) for language, seen in self.seen["languages"].items()
                for one in zip(self.TIMES, self.moments(), seen["times"], strict=True)]

    def test_it_is_the_same_in_a_language_of_twelve_hours_and_in_one_of_24(self):
        self.assertEqual({name: seen["hours"] for name, seen in self.seen["languages"].items()},
                         self.LANGUAGES)
        for language, time, _, found in self.every():
            with self.subTest(language=language, time=time):
                self.assertEqual((found["time"], found["minute"], found["field"]),
                                 (time, time[:5], time))
                self.assertEqual(found["timed"], f"{time} -{BEHIND // HOUR}:00")
                self.assertEqual([int(one) for one in re.findall(r"\d+", found["hour"])],
                                 [int(time[:2])])

    def test_a_day_with_its_time_and_what_lasted_have_it_too(self):
        """How many digits the hour has there is the language's, and so is what parts it from the
        minutes."""
        def ends(text):
            return [int(one) for one in re.findall(r"\d+", text)[-2:]]
        for language, time, moment, found in self.every():
            with self.subTest(language=language, time=time):
                self.assertEqual(ends(found["when"]), ends(time[:5]))
                self.assertEqual([ends(one) for one in found["lasted"].split(" to ")],
                                 [ends(time[:5]), ends(self.written(moment + 1200))])

    def test_the_agents_tools_write_a_moment_in_the_same_way(self):
        for language, time, moment, found in self.every():
            with self.subTest(language=language, time=time):
                self.assertEqual(found["minute"], self.written(moment))

    @staticmethod
    def written(moment):
        """The hours and minutes of a moment as a tool of the agent has them in its answer."""
        by = plugin_clock.Clock("acme", True, "", moment, lambda seconds: -BEHIND)
        return tools._local(moment, by)[11:16]


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Chosen(Clocked):
    """The clock of the job that is chosen, in a browser on another one."""

    ZONES = {"behind": NOBODYS_ZONE, "none": None, "unknown": "Nowhere/Town", "utc": "UTC"}
    NAMES = {"UTC": True, NOBODYS_ZONE: True, NOBODYS_ZONE.lower(): True, "Nowhere/Town": False}

    STEPS = """
    const at = /*AT*/;
    const zones = /*ZONES*/;
    function says(at) {
      return {
        whose: clock.whose(), offset: clock.offset(at), dayOf: clock.dayOf(at),
        wall: clock.wall(at), startOf: clock.startOf("2026-03-14"),
        read: clock.read("2026-03-14", "10:15:30"), time: clock.time(at), minute: clock.minute(at),
        when: clock.when(at), hour: clock.hour(at), longDay: clock.longDay("2026-03-14")
      };
    }
    /* What a format of the browser itself writes, by a zone or by the browser's own clock. */
    function writes(form, moment, zone) {
      return new Intl.DateTimeFormat(undefined,
        Object.assign({ timeZone: zone, hourCycle: "h23" }, form)).format(moment * 1000);
    }
    function written(moment, zone) {
      return {
        time: writes({ hour: "2-digit", minute: "2-digit", second: "2-digit" }, moment, zone),
        minute: writes({ hour: "2-digit", minute: "2-digit" }, moment, zone),
        when: writes({ dateStyle: "medium", timeStyle: "short" }, moment, zone),
        hour: writes({ hour: "numeric" }, moment, zone),
        longDay: writes({ weekday: "long", year: "numeric", month: "long", day: "numeric" },
          /*DAY*/, "UTC")
      };
    }
    /* What the clock of the browser itself says, by its own calendar. */
    function own() {
      const date = new Date(at * 1000);
      return Object.assign(written(at, undefined), {
        offset: 0 - 60 * date.getTimezoneOffset(),
        dayOf: [date.getFullYear(), date.getMonth() + 1, date.getDate()].map(function (part) {
          return String(part).padStart(2, "0");
        }).join("-"),
        startOf: new Date(2026, 2, 14).getTime() / 1000
      });
    }
    seen.own = own();
    seen.behind = written(at - /*BEHIND*/, "UTC");
    seen.utc = written(at, "UTC");
    /* Each is chosen after the job whose zone is known, of which nothing may stay. */
    seen.chosen = {};
    Object.keys(zones).forEach(function (name) {
      clock.chosen({ slug: "globex", name: "globex", zone: zones.behind });
      clock.chosen({ slug: "acme", name: "Acme Ltd", zone: zones[name] });
      seen.chosen[name] = says(at);
    });
    seen.text = [String(at), at + ".250"].map(says);
    seen.knows = Object.fromEntries(/*NAMES*/.map(function (name) {
      return [name, clock.knows(name)];
    }));
    clock.chosen({ slug: "globex", name: "globex", zone: zones.behind });
    seen.browsers = [clock.ownZone(), clock.zones().length > 300];
    Intl.supportedValuesOf = undefined;
    seen.none = clock.zones();
    """

    @classmethod
    def given(cls):
        return {"AT": AT, "ZONES": cls.ZONES, "BEHIND": BEHIND, "NAMES": list(cls.NAMES)}

    def says(self, name, **wanted):
        seen = self.seen["chosen"][name]
        self.assertEqual({one: seen[one] for one in wanted}, wanted)

    def test_every_time_is_the_jobs_where_it_has_a_zone(self):
        """The time of a moment and its day, the first second of a day, and a time that is typed,
        while the browser goes by another clock."""
        self.says("behind", offset=-BEHIND, dayOf="2026-03-13", wall="22:15:30",
                  startOf=DAY + BEHIND, read=[AT + BEHIND], **self.seen["behind"])
        self.says("utc", offset=0, dayOf="2026-03-14", wall="10:15:30", startOf=DAY, read=[AT],
                  **self.seen["utc"])
        self.assertNotEqual(self.seen["behind"]["time"], self.seen["utc"]["time"])

    def test_a_moment_can_be_the_text_that_an_address_has(self):
        self.assertEqual(self.seen["text"], [self.seen["chosen"]["utc"]] * 2)

    def test_without_a_zone_that_the_browser_knows_the_times_are_the_browsers(self):
        for name in ("none", "unknown"):
            with self.subTest(zone=name):
                self.says(name, **self.seen["own"])

    def test_it_says_which_zones_the_browser_knows_and_which_is_its_own(self):
        """Whichever job was chosen. An older browser lists no names."""
        self.assertEqual(self.seen["knows"], self.NAMES)
        self.assertEqual((self.seen["browsers"], self.seen["none"]), (["UTC", True], []))

    def test_it_says_whose_clock_it_is(self):
        self.assertEqual({name: seen["whose"] for name, seen in self.seen["chosen"].items()}, {
            "behind": f"Times are acme's clock ({NOBODYS_ZONE}).",
            "none": "Times are this browser's clock: acme has no time zone yet.",
            "unknown": "Times are this browser's clock, because it does not know the time zone "
                       "Nowhere/Town.",
            "utc": "Times are acme's clock (UTC)."})


if __name__ == "__main__":
    unittest.main()
