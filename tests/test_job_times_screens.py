"""`jobos server search`, `activity` and `text` by the clock of the job. The text of a stretch has
one offset from UTC for all of its times, so where the clock changes within the stretch there are
two texts, each under a line that says by which offset it goes."""

import json
import unittest
from datetime import datetime, timedelta

from tests.care_records_case import P
from tests.clock_case import CASES
from tests.job_times_case import (BACK, CASE, CHANGED, FORWARD, HOUR, SAID, START, UNKNOWN,
                                  TimesCase, session, span, this_computer, told)
from tests.test_clock import own_clock

NOTHING = "(no recording of the screen)"
GUIDE = ["A guide - Browser", "What was found"]

PUT_BACK = [case for case in CHANGED if case.after < case.before]


def above(case, first: int, last: int) -> str:
    """The line above a text that goes from one second to another."""
    return f"{span(case, first, last, sure=True)}:"


def rows(offset: int, *entries: tuple) -> list[str]:
    """The text of a stretch by an offset. Each entry has its two ends, what is said behind them,
    and the lines under it. In a text that goes over midnight the date stands above the first of
    each day."""
    def by_the_clock(moment: int) -> datetime:
        return datetime(1970, 1, 1) + timedelta(seconds=moment + offset)

    several = by_the_clock(entries[0][0]).date() != by_the_clock(entries[-1][1] - 1).date()
    found, dated = [], None
    for first, last, said, *under in entries:
        begins, ends = by_the_clock(first), by_the_clock(last)
        if several and begins.date() != dated:
            dated = begins.date()
            found.append(f"{dated}")
        found += [f"{begins:%H:%M:%S} to {ends:%H:%M:%S}  {said}", *under]
    return found


class WhenWordsStoodThere(TimesCase):
    def test_search_takes_and_prints_every_time_by_the_clock_of_the_job(self):
        self.goes_by_the_clock_of_the_job("search")

    def test_text_says_since_when_nothing_is_read_by_the_clock_of_the_job(self):
        self.goes_by_the_clock_of_the_job("text")

    def test_where_the_zone_is_not_known_they_go_on_by_this_computers_clock_and_say_so(self):
        self.goes_on_by_this_computers_clock("search", "activity", "text")

    def test_what_is_printed_for_a_program_stays_seconds_since_1970(self):
        self.prints_the_same_for_a_program("search acme found", "search acme found --last 13h",
                                           "text acme")

    def test_the_command_for_a_picture_asks_for_it_also_where_its_time_comes_twice(self):
        for at in (BACK.change - 1800, BACK.change + 1800):
            self.doCleanups()
            self.setUp()
            start = at // P * P
            self.at(start + HOUR)
            self.words(start, [(0.204, GUIDE)])
            with self.subTest(at=at - BACK.change), self.zone(BACK), this_computer():
                *_, command, said = self.run_line("search acme found --screens").splitlines()
                self.assertEqual(f"{said}\n", SAID)
                self.run_line(command.removeprefix("jobos server "))
                self.assertEqual(self.asked, [start + 0.204])

    def test_a_day_is_one_of_the_jobs_calendar(self):
        for case in CASES:
            self.at(case.ends + HOUR)
            with self.subTest(case=case.name), self.zone(case), this_computer():
                self.assertEqual(
                    self.run_line(f"search acme found --day {case.day}").splitlines()[0],
                    "No screen of acme showed \"found\" from "
                    f"{span(case, case.begins, case.ends)}.")

    def test_a_time_that_comes_twice_is_refused_without_its_offset(self):
        self.at(BACK.change + 9 * HOUR)
        minute = "%Y-%m-%dT%H:%M"
        first, second = (BACK.written(BACK.change + away, minute) for away in (-1800, 1800))
        typed = first[:16]
        with self.zone(BACK), this_computer():
            for command in ("search acme found", "activity acme"):
                for words in (f"--from {typed}", f"--from {BACK.change - HOUR} --to {typed}"):
                    with self.subTest(command=command, words=words):
                        self.assertEqual(
                            self.run_line(f"{command} {words}"),
                            f"jobos: {typed[11:]} comes twice on {typed[:10]} by acme's clock: "
                            f"write {first} for the first or {second} for the second\n")

    def test_a_time_that_the_day_has_not_is_read_by_the_offset_before_and_shown_as_what_it_became(
            self):
        [typed] = FORWARD.typed
        last = typed.read + 1200
        self.at(last)
        with self.zone(FORWARD), this_computer():
            self.assertIn(f"from {span(FORWARD, typed.read, last)}.\n",
                          self.run_line(f"search acme found --from {typed.time}"))
            self.assertEqual(self.run_line(f"activity acme --from {typed.time}").splitlines(),
                             [*rows(FORWARD.after, (typed.read, last, NOTHING)), SAID.rstrip()])

    def test_text_says_nothing_of_a_clock_where_it_prints_no_time(self):
        self.recorded(START, START + 60)
        alone = self.run_line("text")
        with self.zone(FORWARD):
            printed = self.run_line("text acme")
            self.assertTrue(printed.startswith(alone), printed)
            self.assertNotIn("clock", printed)
            self.assertEqual(self.run_line("text"), alone)

    def test_the_help_says_whose_time_they_take(self):
        for command in ("search", "activity"):
            with self.subTest(command=command):
                said = " ".join(self.command(command, "--help")[1].split())
                self.assertEqual(said.count("in the job's time, or with an offset as in "
                                            "2026-03-14T10:17+00:00"), 2)


class TheTextOfAStretch(TimesCase):
    def text(self, first: int, last: int) -> list[str]:
        """The lines that `activity` prints of a stretch, which is over."""
        self.at(max(self.now, last + HOUR))
        return self.run_line(f"activity acme --from {first} --to {last}").splitlines()

    def clocks(self, case):
        """The clock of a case as that of the job's zone, and as this computer's where the job has
        none: each with what the last line then says."""
        yield self.zone(case), [SAID.rstrip()]
        with self.store.transaction() as db:
            db.execute("DELETE FROM job_settings")
        yield own_clock(case), []

    def test_a_stretch_in_which_no_time_comes_twice_has_the_text_alone(self):
        self.lay()
        [(line, printed), *_] = session("activity")
        for case in (CASE["none"], FORWARD, BACK):
            with self.subTest(case=case.name), self.zone(case), this_computer():
                self.assertEqual(self.run_line(told(line, case)), told(printed, case) + SAID)

    def test_the_text_of_a_stretch_in_which_the_clocks_change_has_each_line_by_its_own_offset(self):
        for case in CHANGED:
            self.doCleanups()
            self.setUp()
            # The second window stands there while the clock changes, in the later recording.
            change = case.change
            later = change // P * P
            start, end = later - P, later + P
            self.at(end)
            self.words(start, [(0, ["north.md - Notes", "Booked as stock."]), (120, GUIDE)])
            self.words(later, [(0, GUIDE)])
            first, last = start - 600, end + 600
            for with_the_clock, said in self.clocks(case):
                with self.subTest(case=case.name, said=said), with_the_clock:
                    self.assertEqual(self.text(first, last), [
                        above(case, first, change - 1),
                        *rows(case.before,
                              (first, start, NOTHING),
                              (start, start + 120, "north.md - Notes", "  = Booked as stock."),
                              (start + 120, change, GUIDE[0], f"  = {GUIDE[1]}")),
                        above(case, change, last - 1),
                        *rows(case.after,
                              (change, end, GUIDE[0], f"  = {GUIDE[1]}"),
                              (end, last, NOTHING)),
                        *said])

    def test_a_change_at_an_end_of_the_stretch_cuts_nothing(self):
        for case in CHANGED:
            for offset, first, last in ((case.before, case.change - 600, case.change),
                                        (case.after, case.change, case.change + 600)):
                line = [above(case, first, last - 1)] if case in PUT_BACK else []
                for with_the_clock, said in self.clocks(case):
                    with self.subTest(case=case.name, offset=offset, said=said), with_the_clock:
                        self.assertEqual(self.text(first, last),
                                         [*line, *rows(offset, (first, last, NOTHING)), *said])

    def test_a_line_above_the_text_has_the_offset_where_a_time_in_it_comes_twice(self):
        for case in PUT_BACK:
            again = case.before - case.after
            begins, ends = case.change - again, case.change + again
            for offset, first, last, twice in (
                    (case.before, begins - 600, begins, False),
                    (case.before, begins - 600, begins + 1, True),
                    (case.before, begins + 60, begins + 660, True),
                    (case.after, ends - 660, ends - 60, True),
                    (case.after, ends - 1, ends + 600, True),
                    (case.after, ends, ends + 600, False)):
                with self.subTest(case=case.name, first=first - case.change), self.zone(case):
                    self.assertEqual(self.text(first, last), [
                        *([above(case, first, last - 1)] if twice else []),
                        *rows(offset, (first, last, NOTHING)), SAID.rstrip()])

    def test_a_part_of_which_there_is_nothing_to_tell_is_left_out(self):
        change = BACK.change
        with self.zone(BACK):
            self.assertEqual(self.text(change - 5, change + 600), [
                above(BACK, change, change + 599),
                *rows(BACK.after, (change, change + 600, NOTHING)), SAID.rstrip()])
            self.assertEqual(self.text(change - 5, change + 5),
                             ["Nothing was recorded in that time.", SAID.rstrip()])

    def test_a_text_covers_25_hours_at_the_most_also_in_two_parts(self):
        change = BACK.change
        with self.zone(BACK):
            self.assertEqual(self.text(change - 20 * HOUR, change + 5 * HOUR + 1),
                             ["jobos: one text covers 25 hours at the most"])
            self.assertEqual(len(self.text(change - 20 * HOUR, change + 5 * HOUR)), 6)

    def test_with_json_the_rest_of_the_answer_is_that_about_the_whole_stretch(self):
        start = (BACK.change - 1500) // P * P
        self.lay(start)
        last = start + 13 * HOUR
        with self.zone(BACK):
            line = f"activity acme --from {start} --to {last}"
            printed = self.run_line(line)
            answer = json.loads(self.run_line(f"{line} --json"))
            status, whole = self.ask("GET", "/v1/owner/jobs/acme/activity"
                                            f"?start={start}&end={last}", self.service.owner_token)
        self.assertEqual(status, 200)
        text = answer.pop("text")
        self.assertTrue(printed.startswith(f"{text}\n"))
        self.assertEqual(text.count(above(BACK, BACK.change, last - 1)), 1)
        self.assertEqual(answer, {key: whole[key] for key in answer})
        self.assertEqual([meeting["id"] for meeting in answer["meetings"]], [self.meeting["id"]])
        self.assertEqual({*whole} - {*answer}, {"text"})


if __name__ == "__main__":
    unittest.main()
