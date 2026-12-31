"""`jobos server delete` and `deletions` by the clock of the job. A deletion cannot be taken back,
so the times that a person confirms have their offsets, and a time that can mean another moment
than the one that was meant deletes nothing."""

import dataclasses
import unittest

from tests.clock_case import CASES, NOBODYS_ZONE
from tests.job_times_case import (BACK, CASE, CHANGED, FORWARD, HOUR, OWN, SAID, START, UNKNOWN,
                                  TimesCase, confirmed, session, shown, span, this_computer, told)
from tests.test_care_records_commands import Keyboard
from tests.test_clock import own_clock

MINUTE = "%Y-%m-%dT%H:%M"


class TheStretchOfADeletion(TimesCase):
    def deleted(self, *words) -> tuple[int, int]:
        """The stretch that a command had deleted."""
        status, _, err = self.deletes(*words, "--yes")
        self.assertEqual((status, err), (0, ""))
        made = self.store.deletions("acme")[0]
        return made["first"], made["last"]

    def refused(self, sentence: str, *words) -> None:
        """That a command deletes nothing and says why, also one that asks nobody."""
        before = self.store.deletions("acme"), self.names(self.client)
        for more in ((), ("--yes",)):
            keyboard = Keyboard("y")
            self.assertEqual(self.deletes(*words, *more, keyboard=keyboard),
                             (1, "", f"jobos: {sentence}\n"))
            self.assertEqual(keyboard.asked, 0)
        self.assertEqual((self.store.deletions("acme"), self.names(self.client)), before)

    def test_delete_reads_from_and_to_by_the_jobs_clock_and_asks_with_both_offsets(self):
        self.goes_by_the_clock_of_the_job("delete", says=confirmed)

    def test_a_day_is_one_of_the_jobs_calendar(self):
        for case in CASES:
            if case.begins == case.ends:
                continue        # the clock passes over it: the test below
            self.doCleanups()
            self.setUp()
            self.at(case.ends + HOUR)
            first, last = case.begins // 300 * 300, case.ends // 300 * 300
            for start in (first - 300, first + 300, last - 300, last + 300):
                self.deliver(self.client, start, start + 299)
            with self.subTest(case=case.name), self.zone(case), this_computer():
                _, out, _ = self.deletes("--day", case.day, keyboard=Keyboard("n"))
                self.assertIn("This deletes what was recorded for acme from "
                              f"{span(case, case.begins, case.ends, sure=True)}: 2 recordings", out)
                self.assertEqual(self.deleted("--day", case.day), (case.begins, case.ends))
        self.assertEqual(len(self.names(self.client)), 2)

    def test_a_day_that_the_clock_passes_over_deletes_nothing(self):
        # At the end of the 13th by this clock the 15th begins.
        change = START // (24 * HOUR) * 24 * HOUR + 10 * HOUR
        clock = dataclasses.replace(CASE["none"], before=-10 * HOUR, change=change, after=14 * HOUR)
        self.recorded(change - HOUR, change + HOUR)
        there = self.names(self.client)
        with self.zone(clock), this_computer():
            self.assertEqual(self.deleted("--from", "2026-07-13T23:55", "--to", "2026-07-15T00:05"),
                             (change - 300, change + 300))
            for more in ((), ("--yes",)):
                status, out, _ = self.deletes("--day", "2026-07-14", *more, keyboard=Keyboard("y"))
                self.assertEqual((status, out), (1, ""))
        self.assertEqual(len(there) - len(self.names(self.client)), 2)

    def test_a_stretch_of_which_nothing_was_recorded_is_asked_about_with_its_offsets(self):
        self.at(BACK.change + 9 * HOUR)
        words = [BACK.written(at, MINUTE) for at in (BACK.change - 60, BACK.change + 60)]
        with self.zone(BACK), this_computer():
            _, out, _ = self.deletes("--from", words[0], "--to", words[1], keyboard=Keyboard("n"))
        self.assertTrue(out.startswith(
            "The server has no recording for acme from "
            f"{shown(BACK, BACK.change - 60, sure=True)} to "
            f"{shown(BACK, BACK.change + 60, '%H:%M:%S', sure=True)}.\n"), out)

    def test_a_time_that_comes_twice_typed_without_its_offset_deletes_nothing(self):
        first, second = BACK.change - 1800, BACK.change + 1800
        self.recorded(first - HOUR, second + HOUR)
        there = [BACK.written(at, MINUTE) for at in (first, second)]
        typed, before = there[0][:16], len(self.names(self.client))
        for with_the_clock, whose in ((self.zone(BACK), "acme's"),
                                      (own_clock(BACK), "this computer's")):
            sentence = (f"{typed[11:]} comes twice on {typed[:10]} by {whose} clock: write "
                        f"{there[0]} for the first or {there[1]} for the second")
            with self.subTest(whose=whose), with_the_clock:
                self.refused(sentence, "--from", typed)
                self.refused(sentence, "--from", str(first - 60), "--to", typed)
                with self.store.transaction() as db:
                    db.execute("DELETE FROM job_settings")
        with self.zone(BACK), this_computer():
            # The hour between the two is the one that is shown a second time.
            self.assertEqual(self.deleted("--from", there[0], "--to", there[1]), (first, second))
        self.assertEqual(before - len(self.names(self.client)), 13)

    def test_a_time_that_the_day_has_not_is_read_by_the_offset_before_and_shown_as_what_it_became(
            self):
        for case in CHANGED:
            for one in case.typed:
                if one.moments:
                    continue
                self.at(one.read + HOUR)
                with self.subTest(case=case.name), self.zone(case), this_computer():
                    _, out, _ = self.deletes("--from", one.time, keyboard=Keyboard("n"))
                    self.assertIn(f"for acme from {shown(case, one.read, sure=True)} to ", out)
                    self.assertNotIn(one.time.replace("T", " "), out)
                    self.assertEqual(self.deleted("--from", one.time)[0], one.read)

    def test_where_the_zone_is_not_known_delete_takes_a_time_with_an_offset_alone_and_says_why(
            self):
        self.lay()
        lacks = (f"this computer does not know the rules of {NOBODYS_ZONE}, so a time needs its "
                 "offset here, as in 2026-03-14T10:15+00:00")
        with self.zone_that_is_not_known(), this_computer():
            for words in (("--day", "2026-07-14"), ("--day", "20260714"),
                          ("--from", "2026-07-14T11:32"),
                          ("--from", str(START), "--to", "2026-07-14T11:41")):
                with self.subTest(words=words):
                    self.refused(lacks, *words)
            for line, printed in session("delete"):
                if "--day " not in line:
                    # Each time has the offset of this computer's clock then, by which it is shown.
                    line = told(line, OWN, sure=True)
                    with self.subTest(line=line):
                        self.assertEqual(self.run_line(line), confirmed(printed, OWN, said=UNKNOWN))

    def test_seconds_since_1970_need_no_clock(self):
        self.recorded(START, START + HOUR)
        with self.zone_that_is_not_known(), this_computer():
            self.assertEqual(self.deleted("--from", str(START), "--to", str(START + 600)),
                             (START, START + 600))

    def test_a_job_that_is_not_there_is_refused_before_what_is_wrong_with_the_stretch(self):
        """The clock by which the stretch is read is that of the job."""
        for words in (("--day", "someday"), ("--from", "2026-07-14T11:32"), ("--last", "1h")):
            with self.subTest(words=words):
                self.assertEqual(self.command("delete", "globex", *words),
                                 (1, "", 'jobos: there is no job called globex. Your job is acme '
                                         '("Acme Ltd").\n'))

    def test_the_question_that_is_asked_again_says_whose_clock_it_is_as_well(self):
        def later():
            """While the person reads, a recording arrives that ends after what is shown."""
            self.deliver(self.client, START + 100, START + 299)
            return "y"

        self.at(START + HOUR)
        self.deliver(self.client, START, START + 60)
        with self.zone(FORWARD), this_computer():
            _, out, _ = self.deletes("--from", str(START), keyboard=Keyboard(later, "n"))
        self.assertIn("This is what goes now:\n", out)
        self.assertEqual(out.count(f"\n{SAID}\nIt cannot be undone. Go on? [y/N]"), 2, out)

    def test_the_help_says_whose_time_it_takes(self):
        said = " ".join(self.command("delete", "--help")[1].split())
        self.assertEqual(said.count("in the job's time, or with an offset as in "
                                    "2026-03-14T10:17+00:00"), 2)


class TheListOfDeletions(TimesCase):
    def test_it_has_the_times_of_the_job_and_says_so_last(self):
        self.goes_by_the_clock_of_the_job("deletions")

    def test_where_the_zone_is_not_known_it_goes_on_by_this_computers_clock_and_says_so(self):
        self.goes_on_by_this_computers_clock("deletions")

    def test_what_is_printed_for_a_program_stays_seconds_since_1970(self):
        self.prints_the_same_for_a_program("deletions acme")

    def test_where_nothing_was_deleted_nothing_is_said_of_a_clock(self):
        with self.zone(FORWARD):
            self.assertEqual(self.run_line("deletions acme"), "Nothing was deleted of acme.\n")


class APictureThatWasDeleted(TimesCase):
    """The sentence that says when what was asked for was deleted (`timeline.absent`)."""

    AT = START + 3500 - 2 * HOUR
    """A moment that was deleted, and when it was."""

    def said(self, when: str) -> str:
        return f"what was recorded at that time was deleted at a person's word on {when}"

    def asked_for(self, at: int) -> str:
        """What the command and the owner's request say of the picture of a moment."""
        printed = self.run_line(f"frame acme --at {at}")
        status, answer = self.ask("GET", f"/v1/owner/jobs/acme/frame?at={at}",
                                  self.service.owner_token)
        self.assertEqual((status, answer["error"]), (410, "not_kept"))
        self.assertEqual(printed, f"jobos: {answer['message']}\n")
        return answer["message"]

    def test_it_says_when_by_the_clock_of_the_job(self):
        for case in (CASE["none"], FORWARD, BACK):
            when = case.change or START
            self.doCleanups()
            self.setUp()
            self.recorded(when - 3 * HOUR, when - 2 * HOUR)
            self.at(when)
            self.delete(when - 3 * HOUR, when - 2 * HOUR)
            with self.subTest(case=case.name), self.zone(case), this_computer():
                self.assertEqual(self.asked_for(when - 9000), self.said(
                    f"{shown(case, when, '%Y-%m-%d at %H:%M')} (acme's clock, {NOBODYS_ZONE})"))

    def test_without_a_zone_whose_rules_are_known_it_says_so_in_utc_with_that_word(self):
        self.recorded(START, START + HOUR)
        self.delete(START, START + HOUR)
        with this_computer():
            for with_the_clock in (self.zone_that_is_not_known(), own_clock(FORWARD)):
                with with_the_clock:
                    self.assertEqual(self.asked_for(START + 60),
                                     self.said("2026-07-14 at 12:15 UTC"))
                with self.store.transaction() as db:
                    db.execute("DELETE FROM job_settings")


if __name__ == "__main__":
    unittest.main()
