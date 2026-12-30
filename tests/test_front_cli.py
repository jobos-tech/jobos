"""`jobos server front` (`jobos.server.front_cli`): what it prints for a person, that `--json`
prints what the owner's request answers, and by whose clock its times are."""

import json
import unittest
from urllib.parse import urlencode

from jobos.server import front
from tests.care_records_case import P, T0
from tests.clock_case import CASES
from tests.front_case import MAIL, NOTES, OUT, SHEET, Log
from tests.job_times_case import BACK, CASE, SAID, UNKNOWN, TimesCase, shown, this_computer

HOUR = 3600
DAY = 24 * HOUR
HINT = "`--app NAME` lists the windows of one application."
SAID = SAID.rstrip()


class Command(Log, TimesCase):
    """The job `acme` with the computer `laptop`. The clock of the job shows 10:15 on 2026-03-14 at
    `T0`, and the commands are run a day later."""

    def setUp(self):
        super().setUp()
        self.at(T0 + DAY)
        self.enterContext(self.zone(CASE["none"]))

    def printed(self, *words) -> list[str]:
        """The lines that the command prints, which has to succeed."""
        status, out, err = self.command("front", "acme", *words)
        self.assertEqual((status, err), (0, ""), out)
        return out.splitlines()

    def refused(self, *words, job: str = "acme") -> str:
        """The one line with which the command refuses."""
        status, out, err = self.command("front", job, *words)
        self.assertEqual((status, out, err.count("\n")), (1, "", 1), err)
        self.assertTrue(err.startswith("jobos: "), err)
        return err.removeprefix("jobos: ").strip()


class Applications(Command):
    """Without `--app`."""

    def test_it_says_for_how_long_each_application_was_in_front_and_how_often(self):
        """It came there once for as long as its windows follow each other, whatever their
        titles and however many files of the log they are in."""
        reply = ("mail", "Mail", "A reply - user@example.com")
        self.noted((0, SHEET), (1800, MAIL), (2400, reply), (2700, SHEET), (6000, OUT),
                   (6030, NOTES), end=6050)
        self.assertEqual(self.printed("--day", "2026-03-14"), [
            "laptop, 2026-03-14:",
            "  LibreOffice Calc  1 h 25 min  in front 2 times",
            "  Mail                  15 min  once",
            "  Text Editor             20 s  once",
            "  left out                30 s  once",
            HINT, SAID])

    def test_what_was_left_out_stands_last_however_long_it_was(self):
        self.noted((0, OUT), (1200, SHEET), end=1260)
        self.assertEqual(self.printed("--day", "2026-03-14")[1:3], [
            "  LibreOffice Calc   1 min  in front once",
            "  left out          20 min  once"])

    def test_without_a_stretch_it_is_about_today(self):
        """A day that is not over is named by its two ends."""
        self.at(T0 + 8 * HOUR)
        self.noted((-14 * HOUR, MAIL), end=-14 * HOUR + 600)       # the evening before
        self.noted((0, SHEET), end=600)
        self.assertEqual(self.printed(), ["laptop, 2026-03-14 00:00:00 to 18:15:00:",
                                          "  LibreOffice Calc  10 min  in front once", HINT, SAID])

    def test_the_stretch_is_named_as_for_the_other_commands(self):
        self.at(T0 + 8 * HOUR)
        self.noted((0, SHEET), end=600)
        for words, head, long in (
                (["--from", "2026-03-14T10:16", "--to", "2026-03-14T10:19"],
                 "2026-03-14 10:16:00 to 10:19:00", "3 min"),
                (["--from", str(T0 + 540)], "2026-03-14 10:24:00 to 18:15:00", "1 min"),
                (["--last", "9h"], "2026-03-14 09:15:00 to 18:15:00", "10 min"),
                (["--last", "24h"], "2026-03-13 18:15:00 to 2026-03-14 18:15:00", "10 min")):
            with self.subTest(words=words):
                self.assertEqual(self.printed(*words)[:2], [
                    f"laptop, {head}:", f"  LibreOffice Calc  {long}  in front once"])

    def test_each_computer_stands_by_itself_and_one_without_a_log_says_so(self):
        """A computer that was paired anew is one, and its windows of both pairings count."""
        self.noted((0, SHEET), end=600)
        self.store.leave(self.client.id)
        self.now += 1
        self.noted((900, SHEET), end=1200, client=self.paired())
        self.noted((0, MAIL), end=300, client=self.paired("desk"))
        self.paired("tablet")
        desk = ["desk, 2026-03-14:", "  Mail  5 min  in front once"]
        self.assertEqual(self.printed("--day", "2026-03-14"), [
            *desk, "",
            "laptop, 2026-03-14:", "  LibreOffice Calc  15 min  in front 2 times", "",
            "tablet, 2026-03-14: nothing is noted of its windows.", HINT, SAID])
        self.assertEqual(self.printed("--day", "2026-03-14", "--client", "desk"),
                         [*desk, HINT, SAID])

    def test_where_there_is_nothing_it_does_not_speak_of_a_list(self):
        self.assertEqual(self.printed("--day", "2026-03-14"),
                         ["laptop, 2026-03-14: nothing is noted of its windows.", SAID])
        self.store.add_job("globex", "Globex")
        status, out, _ = self.command("front", "globex")
        self.assertEqual((status, out), (0, "No computer is paired for globex yet. Make a pairing "
                                            "code with: jobos server invite globex\n"))

    def test_it_says_of_which_recorded_times_nothing_is_noted(self):
        """The list has ten minutes of an hour. A time that was not recorded lacks no log."""
        for number in range(12):
            self.deliver(self.client, T0 + number * P, T0 + (number + 1) * P - 1)
        self.noted((0, SHEET), end=600)
        self.assertEqual(self.printed("--day", "2026-03-14"), [
            "laptop, 2026-03-14:", "  LibreOffice Calc  10 min  in front once",
            "Nothing is noted of the windows of laptop from 2026-03-14 10:25:00 to 11:14:59.",
            HINT, SAID])
        self.noted((900, SHEET), end=3600)
        self.assertEqual(self.printed("--day", "2026-03-14")[2],
                         "Nothing is noted of the windows of laptop from 2026-03-14 10:25:00 to "
                         "10:30:00.")
        self.noted((600, SHEET), end=900)
        self.assertEqual(self.printed("--day", "2026-03-14")[2:], [HINT, SAID])

    def test_how_long_something_was_in_front(self):
        for seconds, said in ((0.2, "1 s"), (1, "1 s"), (59.4, "59 s"), (59.6, "1 min"),
                              (89, "1 min"), (90, "2 min"), (3569, "59 min"), (3570, "1 h 0 min"),
                              (9660, "2 h 41 min"), (90000, "25 h 0 min")):
            with self.subTest(seconds=seconds):
                self.assertEqual(front.duration(seconds), said)


class Windows(Command):
    """With `--app`."""

    def test_it_lists_the_windows_of_the_application(self):
        titles = ("calc", "LibreOffice Calc", "south.ods")
        self.noted((0, SHEET), (1800, MAIL), (2700, titles), (6000, SHEET), end=6050)
        self.assertEqual(self.printed("--day", "2026-03-14", "--app", "CALC"), [
            "laptop, LibreOffice Calc, 2026-03-14:",
            "  10:15:00 to 10:45:00  north-shelves-count.ods",
            "  11:00:00 to 11:55:00  south.ods",
            "  11:55:00 to 11:55:50  north-shelves-count.ods", SAID])

    def test_each_application_of_each_computer_stands_by_itself(self):
        self.noted((0, SHEET), (60, MAIL), (120, NOTES), end=180)
        self.noted((0, MAIL), end=60, client=self.paired("desk"))
        self.assertEqual(self.printed("--day", "2026-03-14", "--app", "i"), [
            "desk, Mail, 2026-03-14:", "  10:15:00 to 10:16:00  Inbox - user@example.com", "",
            "laptop, LibreOffice Calc, 2026-03-14:",
            "  10:15:00 to 10:16:00  north-shelves-count.ods", "",
            "laptop, Mail, 2026-03-14:",
            "  10:16:00 to 10:17:00  Inbox - user@example.com", "",
            "laptop, Text Editor, 2026-03-14:",
            "  10:17:00 to 10:18:00  found stock.txt", SAID])

    def test_a_time_has_its_day_where_the_stretch_has_more_than_one(self):
        midnight = 13 * HOUR + 2700
        self.noted((midnight - 600, SHEET), end=midnight + 60)
        for words, line in (
                (["--day", "2026-03-14"], "23:50:00 to 00:00:00"),
                (["--day", "2026-03-15"], "00:00:00 to 00:01:00"),
                (["--last", "24h"], "2026-03-14 23:50:00 to 2026-03-15 00:01:00")):
            with self.subTest(words=words):
                self.assertEqual(self.printed(*words, "--app", "calc")[1],
                                 f"  {line}  north-shelves-count.ods")

    def test_a_window_without_a_title_has_its_time_alone(self):
        """The computer keeps none, or the window has none."""
        self.noted((0, ("calc", "Calc", None)), (60, ("calc", "Calc", "")), end=120)
        self.assertEqual(self.printed("--day", "2026-03-14", "--app", "calc")[1:3],
                         ["  10:15:00 to 10:16:00", "  10:16:00 to 10:17:00"])

    def test_where_no_application_has_that_name_it_says_so(self):
        """And where nothing is noted of a computer it does not say that none had."""
        self.noted((0, SHEET), (60, OUT), end=120)
        self.paired("tablet")
        self.assertEqual(self.printed("--day", "2026-03-14", "--app", "left"), [
            "laptop, 2026-03-14: no application with \"left\" in its name was in front.", "",
            "tablet, 2026-03-14: nothing is noted of its windows.", SAID])


    def test_where_the_log_has_not_all_of_the_time_it_does_not_say_that_none_was(self):
        """Fifty minutes of the hour were recorded and are not noted."""
        for number in range(12):
            self.deliver(self.client, T0 + number * P, T0 + (number + 1) * P)
        self.noted((0, SHEET), end=600)
        self.assertEqual(self.printed("--day", "2026-03-14", "--app", "signal"), [
            "laptop, 2026-03-14: no application with \"signal\" in its name was in front, as far "
            "as that is noted.",
            "Nothing is noted of the windows of laptop from 2026-03-14 10:25:00 to 11:15:00, so "
            "`--app` finds nothing there.", SAID])
        self.assertEqual(self.printed("--day", "2026-03-14", "--app", "calc")[1:], [
            "  10:15:00 to 10:25:00  north-shelves-count.ods",
            "Nothing is noted of the windows of laptop from 2026-03-14 10:25:00 to 11:15:00, so "
            "`--app` finds nothing there.", SAID])

    def test_a_time_without_a_log_can_be_short(self):
        self.deliver(self.client, T0, T0 + P)
        self.noted((0, SHEET), end=100)
        self.assertEqual(self.printed("--from", str(T0 + 95), "--to", str(T0 + 104), "--app",
                                      "signal"), [
            "laptop, 2026-03-14 10:16:35 to 10:16:44: no application with \"signal\" in its name "
            "was in front, as far as that is noted.",
            "Nothing is noted of the windows of laptop from 2026-03-14 10:16:40 to 10:16:44, so "
            "`--app` finds nothing there.", SAID])
        self.assertEqual(self.printed("--from", str(T0 + 100), "--to", str(T0 + 104), "--app",
                                      "signal"), [
            "laptop, 2026-03-14 10:16:40 to 10:16:44: nothing is noted of its windows.", SAID])


class ForAProgram(Command):
    def test_json_prints_what_the_request_answers(self):
        other = self.paired("desk")
        self.noted((0, SHEET), (600, MAIL), (900, OUT), end=1200)
        self.noted((0, MAIL), end=300, client=other)
        for words, query, count in (([], {}, 4), (["--app", "mail"], {"app": "mail"}, 2),
                                    (["--client", "desk"], {"client": other.id}, 1),
                                    (["--client", "desk", "--app", "calc"],
                                     {"client": other.id, "app": "calc"}, 0)):
            with self.subTest(words=words):
                asked = urlencode({"start": T0 + 30, "end": T0 + 1100, **query})
                status, answer = self.ask("GET", f"/v1/owner/jobs/acme/front?{asked}",
                                          self.service.owner_token)
                self.assertEqual((status, len(answer["windows"])), (200, count))
                self.assertEqual(json.loads("\n".join(self.printed(
                    "--from", str(T0 + 30), "--to", str(T0 + 1100), *words, "--json"))), answer)

    def test_it_works_without_a_server(self):
        self.noted((0, SHEET), end=600)
        beside = self.printed("--day", "2026-03-14")
        self.store.close()
        self.assertEqual(self.printed("--day", "2026-03-14"), beside)


class TheClock(Command):
    def test_a_day_is_one_of_the_jobs_calendar(self):
        for case in CASES:
            if case.begins == case.ends:        # its clock passes over the day
                continue
            with self.subTest(case=case.name), self.zone(case), this_computer():
                self.at(case.ends + HOUR)
                for edge, window in ((case.begins, SHEET), (case.ends, MAIL)):
                    self.noted((edge - T0 - 120, window), end=edge - T0 + 180)
                self.assertEqual(self.printed("--day", case.day), [
                    f"laptop, {case.day}:", "  LibreOffice Calc  3 min  in front once",
                    "  Mail              2 min  once", HINT, SAID])

    def test_today_is_the_day_of_the_jobs_clock(self):
        with self.zone(BACK), this_computer():
            self.at(BACK.begins + 600)
            self.noted((BACK.begins - T0 - 120, SHEET), end=BACK.begins - T0 + 180)
            self.assertEqual(self.printed()[:2], [
                f"laptop, {BACK.day} 00:00:00 to 00:10:00:",
                "  LibreOffice Calc  3 min  in front once"])

    def test_a_time_that_comes_twice_has_its_offset(self):
        with self.zone(BACK), this_computer():
            self.at(BACK.change + 9 * HOUR)
            first, last = BACK.change - 60, BACK.change + 60
            self.noted((first - T0, SHEET), end=last - T0)
            self.assertEqual(self.printed("--day", BACK.day, "--app", "calc")[1],
                             f"  {shown(BACK, first, '%H:%M:%S')} to "
                             f"{shown(BACK, last, '%H:%M:%S')}  north-shelves-count.ods")
        self.assertEqual(shown(BACK, first, "%H:%M:%S")[9], "+")

    def test_where_the_zone_is_not_known_it_goes_by_this_computers_clock_and_says_so(self):
        self.at(T0 + 8 * HOUR)
        self.noted((0, SHEET), end=600)
        with self.zone_that_is_not_known(), this_computer():
            self.assertEqual(self.printed("--last", "9h", "--app", "calc"), [
                "laptop, LibreOffice Calc, 2026-03-14 09:15:00 to 18:15:00:",
                "  10:15:00 to 10:25:00  north-shelves-count.ods", UNKNOWN.rstrip()])


class Safely(Command):
    def test_nothing_in_a_name_or_a_title_drives_the_terminal(self):
        self.noted((0, ("x", "Cal\x1b[2Jc", "a\x1b]0;b\x07 title\nof two  lines\u0085")), end=60)
        name, title = "Cal\\x1b[2Jc", "a\\x1b]0;b\\x07 title of two lines"
        self.assertEqual(self.printed("--day", "2026-03-14")[1], f"  {name}  1 min  in front once")
        self.assertEqual(self.printed("--day", "2026-03-14", "--app", "cal")[:2], [
            f"laptop, {name}, 2026-03-14:", f"  10:15:00 to 10:16:00  {title}"])

    def test_an_application_without_a_name_is_said_to_have_none(self):
        self.noted((0, ("", "", "")), end=60)
        self.assertEqual(self.printed("--day", "2026-03-14")[1],
                         "  not named  1 min  in front once")

    def test_what_cannot_be_answered_is_told_in_one_line(self):
        for words, said in ((["--client", "desk"], "no computer of this job is named desk"),
                            (["--last", "3d"], "not a duration: 3d"),
                            (["--day", "2026-03-16"], "2026-03-16 is still to come"),
                            (["--from", "2026-01-01"], "one answer covers 31 days at the most"),
                            (["--app", " "], "an application is asked for by a part of its name")):
            for more in ([], ["--json"]):
                with self.subTest(words=words, more=more):
                    self.assertTrue(self.refused(*words, *more).startswith(said))
        self.assertIn("nowhere", self.refused(job="nowhere"))
        for words in (["--to", str(T0)], ["--last", "5m", "--day", "2026-03-14"]):
            status, out, err = self.command("front", "acme", *words)
            self.assertEqual((status, out), (2, ""))
            self.assertIn("usage: jobos server front", err)


if __name__ == "__main__":
    unittest.main()
