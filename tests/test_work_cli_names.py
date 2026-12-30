"""`jobos server work` where the time of a job has names (`jobos.server.work_cli`): what it prints
of a day, of several days and of one piece of work, and what it gives a spreadsheet. The names are
written into the records as they stand there. Who may give one is not asked here."""

import csv
import io
import json
import unittest
from datetime import date, timedelta
from unittest import mock

from jobos import ring
from jobos.server import work
from jobos.server.front import Stretch
from tests import work_case, work_records_case
from tests.test_work_cli import CLOCK, CommandCase
from tests.text_search_case import ENGINE, SIZE, line
from tests.work_case import DAY, DESK, at

TUESDAY = """\
Tuesday 2026-03-10, acme: 6 h 10 min of work in 5 pieces.

  14  Booking rules for returns         2 h 50 min   goes on from Monday 2026-03-09
      09:02 to 10:25 (1 h 15 min), 11:00 to 11:40, 14:10 to 15:05
      Wrote the exception for damaged goods into the rules and sent it to be reviewed.
  16  Count of the north shelves        1 h 20 min   new
      12:25 to 13:45
      Entered the count into the ledger and sorted the photographs; two shelves are still open.
  19  Update of the test server         1 h 07 min   new
      15:05 to 16:12
      Moved the test server to the new release; the nightly import still fails on one table.
  11  Weekly planning                       35 min   goes on from Tuesday 2026-03-03
      10:25 to 11:00
      Agreed on who counts which shelves this week.
   9  Mail and small requests               18 min   goes on from Monday 2026-03-09
      16:12 to 16:30
      Answered three requests about delivery notes.

Without a name: 9 min
      13:45 to 13:54  Mail - user@example.com
Not counted: 13:54 to 14:10, nothing changed on the screen
Not recorded: 09:48 to 09:56, 11:40 to 12:25
Times are acme's clock, Region/City.
"""

WEEK = """\
                                     Mon 9  Tue 10  Wed 11  Thu 12  Fri 13    Sum
  14  Booking rules for returns       1:40    2:50    0:35       -    2:05   7:10
  16  Count of the north shelves         -    1:20    2:25    1:00       -   4:45
  12  Stock report for February       3:05       -    1:05       -       -   4:10
  19  Update of the test server          -    1:07    0:48       -    1:30   3:25
  21  Training for the new handsets      -       -       -    2:35       -   2:35
   9  Mail and small requests         0:42    0:18    0:31    0:26    0:22   2:19
  22  Delivery notes, no number          -       -       -    1:35       -   1:35
  11  Weekly planning                    -    0:35       -       -       -   0:35
      Work                            5:27    6:10    5:24    5:36    3:57  26:34
      No work                         0:12       -    0:15       -       -   0:27
      Without a name                  0:14    0:09    0:22       -    0:06   0:51
Times are acme's clock, Region/City.
"""

BOOKING = """\
14  Booking rules for returns: 7 h 10 min on 4 days.

You stopped on Friday 2026-03-13 at 16:48, after 1 h 05 min:
      Took in the two remarks of the review; the paragraph on partial returns is still open.
      On the screen then: booking-rules.md - Editor
      The picture of that moment: jobos server frame acme --at 2026-03-13T16:47

  Friday 2026-03-13      2 h 05 min   09:10 to 10:10, 15:43 to 16:48
      Took in the two remarks of the review; the paragraph on partial returns is still open.
  Wednesday 2026-03-11       35 min   16:20 to 16:55
      Answered the questions of the review.
  Tuesday 2026-03-10     2 h 50 min   09:02 to 10:25 (1 h 15 min), 11:00 to 11:40, 14:10 to 15:05
      Wrote the exception for damaged goods into the rules and sent it to be reviewed.
  Monday 2026-03-09      1 h 40 min   13:20 to 15:00
      Collected how returns are booked today and where the rules are silent.
Times are acme's clock, Region/City.
"""

PIECES = {
    14: ("Booking rules for returns", ("09:02 09:48", "09:56 10:25", "11:00 11:40", "14:10 15:05"),
         "Wrote the exception for damaged goods into the rules and sent it to be reviewed."),
    16: ("Count of the north shelves", ("12:25 13:45",),
         "Entered the count into the ledger and sorted the photographs; two shelves are still "
         "open."),
    19: ("Update of the test server", ("15:05 16:12",),
         "Moved the test server to the new release; the nightly import still fails on one table."),
    11: ("Weekly planning", ("10:25 11:00",), "Agreed on who counts which shelves this week."),
    9: ("Mail and small requests", ("16:12 16:30",),
        "Answered three requests about delivery notes."),
}
"""The pieces of work of the Tuesday by their numbers: the title, the times and the sentence."""


ROWS = ("Seven pallets in the yard", "Ask the driver for his note", "The invoice came twice",
        "Move the cartons upstairs", "No label on the third one", "Quota for the next quarter",
        "Who has the key of gate four", "Print a list of suppliers")
"""What stands on a screen one after the other."""

STAYS = "Everything about the warehouse that has to be known by whoever works there on a weekend"
"""What stands below it all the time, so that the words of the screen stay much the same."""


class Named(CommandCase, work_records_case.Tuesday):
    """The Tuesday with its names."""

    def setUp(self):
        super().setUp()
        for number, (title, spans, sentence) in PIECES.items():
            self.piece(title, *spans, id=number)
            self.sentence(number, sentence, *spans)

    def on_the_screen(self, day: int, first: str, last: str, title: str | None,
                      *same: str) -> None:
        """Have `desk` record a time so many days after the Tuesday, with a title on the screen all
        the time or with none, where nobody has read it. Below it another row stands in each
        recording, but in those that begin at the times `same` the row of the one before."""
        apart, row = 86400 * day, ""
        for start in range(at(first), at(last), ring.PERIOD):
            ends = min(start + ring.PERIOD, at(last))
            begun = {"client": DESK, "name": ring.segment_name("v", start + apart),
                     "start": start + apart, "sha256": f"{start + apart:064x}"}
            self.store.record_segment(DESK, "acme", begun["name"], "v", begun["start"], 10,
                                      begun["sha256"], ends + apart - 1)
            if work_case.shown(start) not in same:
                row = ROWS[start // ring.PERIOD % len(ROWS)]
            if title is not None:
                lines = [line(title, top=20), line(row), line(STAYS, top=400)]
                self.store.screen_text.write(begun, ENGINE, size=SIZE, read=[[0, lines]],
                                             chosen=[[0, 0, 1000 * (ends - start), 1]])


class ADay(Named):
    def earlier(self) -> None:
        self.timed(14, "-1 13:20 15:00")
        self.timed(9, "-1 15:00 15:42")
        self.timed(11, "-7 10:25 11:00")

    def test_the_print_is_that_of_the_design(self):
        self.earlier()
        self.assertEqual(self.printed("--day", "2026-03-10"), TUESDAY)
        self.log_windows()
        self.in_the_guide("--day", "2026-03-10")

    def test_it_is_what_a_program_is_given_too(self):
        self.assertEqual(json.loads(self.printed("--json")), json.loads(json.dumps(self.day())))

    def test_no_work_stands_by_itself_and_in_no_sum_of_work(self):
        self.piece("News and private mail", "13:45 13:54", id=7, counts=0)
        rows = self.rows()
        self.assertEqual(rows[0], "Tuesday 2026-03-10, acme: 6 h 10 min of work in 5 pieces.")
        place = rows.index("No work: 9 min")
        self.assertEqual(rows[place - 1:place + 4], [
            "", "No work: 9 min",
            "   7  News and private mail                  9 min   new", "      13:45 to 13:54",
            "Not counted: 13:54 to 14:10, nothing changed on the screen"])

    def test_a_day_of_no_work_alone(self):
        with self.store.transaction() as db:
            db.execute("UPDATE work SET counts = 0")
        self.timed(16, "13:45 13:54")
        rows = self.rows()
        self.assertEqual(rows[:3], ["Tuesday 2026-03-10, acme: 0 min of work.", "",
                                    "No work: 6 h 19 min"])

    def test_what_was_taken_out_is_in_no_piece(self):
        self.timed(None, "13:45 13:54", writer="person", was=9)
        rows = self.rows()
        place = rows.index("In no piece: 9 min")
        self.assertEqual(rows[place + 1], "      13:45 to 13:54  Mail - user@example.com")
        self.assertFalse([row for row in rows if row.startswith("Without a name")])

    def test_what_is_too_short_for_a_stretch_is_told_with_what_has_no_name(self):
        self.timed(9, "13:45 13:50")
        self.timed(None, "13:50 13:51", writer="person")
        rows = self.rows()
        place = rows.index("Without a name: 3 min")
        self.assertEqual(rows[place + 1:place + 4], [
            "      3 min in 1 place of less than 5 minutes", "In no piece: 1 min",
            "      13:50 to 13:51  Mail - user@example.com"])

    def test_what_the_daily_pass_left_out_says_so(self):
        self.timed(None, "13:45 13:54")
        self.assertIn("      13:45 to 13:54  Mail - user@example.com (the daily pass did not say "
                      "what this was)", self.rows())

    def test_a_day_of_which_all_was_left_out_was_seen_by_somebody(self):
        with self.store.transaction() as db:
            db.execute("DELETE FROM work_times")
        self.timed(None, *(f"{first} {last}" for first, last in
                           (row.split()[:2] for row in work_case.CUT.splitlines())))
        rows = self.rows()
        self.assertEqual(rows[0], "Tuesday 2026-03-10, acme: 6 h 19 min without a name.")
        self.assertNotIn("Nobody has named this day yet.", rows)

    def test_the_sentences_of_two_joined_pieces_stand_both(self):
        with self.store.transaction() as db:
            db.execute("UPDATE work_times SET until = ? WHERE work = 16", (at("13:20"),))
        self.piece("Photographs of the shelves", "13:20 13:45", id=17)
        self.sentence(17, "Sorted the photographs by aisle.", "13:20 13:45")
        self.join(17, 16)
        rows = self.rows()
        place = rows.index("  16  Count of the north shelves        1 h 20 min   new")
        self.assertEqual(rows[place + 1:place + 4], [
            "      12:25 to 13:45", f"      {PIECES[16][2]}",
            "      Sorted the photographs by aisle."])

    def test_what_an_agent_wrote_does_not_drive_the_terminal(self):
        with self.store.transaction() as db:
            db.execute("UPDATE work SET title = ? WHERE id = 19", ("Update\x1b[2J of it",))
            db.execute("UPDATE work_sentences SET text = ? WHERE work = 19", ("Done.\x07",))
        out = self.printed()
        self.assertIn("  19  Update\\x1b[2J of it ", out)
        self.assertIn("      Done.\\x07\n", out)

    def test_a_title_as_long_as_there_can_be(self):
        with self.store.transaction() as db:
            db.execute("UPDATE work SET title = ? WHERE id = 9", ("x" * 60,))
        rows = [row for row in self.rows() if row[2:4].strip().isdigit()]
        self.assertEqual(len({row.index(" min ") for row in rows}), 1, rows)


class TheWeek(Named):
    """The records of a week, made of the table that is printed of it."""

    def setUp(self):
        super().setUp()
        free: dict[int, int] = {}       # until when each day has names already
        for row in WEEK.splitlines()[1:-1]:
            number, title, *times = row[:4].strip(), row[6:35].strip(), *row[35:].split()
            for day, time in enumerate(times[:-1], -1):
                minutes = 0 if time == "-" else 60 * int(time[:-3]) + int(time[-2:])
                if not day or not minutes or title in ("Work",):
                    continue        # the Tuesday is there
                if title == "Without a name":
                    self.on_the_screen(day, "19:00", work_case.shown(at("19:00") + 60 * minutes),
                                       None)
                    continue
                number = number or "7"
                if int(number) not in self.titles():
                    self.store._connection.execute(
                        "INSERT INTO work (id, job, title, writer, rests, counts, made, changed) "
                        "VALUES (?, 'acme', ?, 'pass', '[]', ?, 0, 0)",
                        (int(number), title if row[:4].strip() else "News and private mail",
                         number != "7"))
                begins = free.get(day, at("08:00"))
                free[day] = begins + 60 * minutes
                self.timed(int(number), f"{day} {work_case.shown(begins)} "
                                        f"{work_case.shown(free[day])}")
        self.now += 3 * 86400


class SeveralDays(TheWeek):
    def test_the_print_is_that_of_the_design(self):
        self.assertEqual(self.printed("--week", "2026-03-13"), WEEK)
        self.assertEqual(self.printed("--week", "2026-03-09"), WEEK)
        self.assertEqual(self.printed("--week"), WEEK, "without a day it is that of today")
        self.assertEqual(self.printed("--from", "2026-03-09", "--to", "2026-03-13"), WEEK)
        self.assertEqual(self.printed("--from", "2026-03-09"), WEEK, "until today")
        self.in_the_guide("--week")

    def test_a_week_goes_to_today(self):
        self.now -= 2 * 86400
        self.assertEqual(self.rows("--week")[0].split(),
                         "Mon 9 Tue 10 Wed 11 Sum".split())

    def test_a_saturday_is_there_where_it_has_time(self):
        self.now += 2 * 86400
        self.assertEqual(self.printed("--week"), WEEK)
        self.timed(14, "4 10:00 10:30")
        self.assertEqual(self.rows("--week")[0].split(),
                         "Mon 9 Tue 10 Wed 11 Thu 12 Fri 13 Sat 14 Sum".split())
        self.assertIn("  14  Booking rules for returns       1:40    2:50    0:35       -    2:05  "
                      "  0:30   7:40", self.rows("--week"))

    def test_what_is_in_no_piece_has_its_row(self):
        self.timed(None, "2 20:00 20:08", writer="person")
        self.assertIn("      In no piece                        -       -       -    0:08       -  "
                      " 0:08", self.rows("--week"))

    def test_more_days_than_a_week_has_are_shown_by_weeks(self):
        self.timed(14, "-7 10:00 11:00", "-3 10:00 10:30")
        rows = self.rows("--from", "2026-03-03")
        self.assertEqual(rows[:3], [
            "By weeks from Monday on, each under its first day. `--csv` has the single days.",
            "                                     3 Mar  9 Mar    Sum",
            "  14  Booking rules for returns       1:30   7:10   8:40"])
        self.assertIn("      Work                            1:30  26:34  28:04", rows)

    def test_days_without_recorded_time(self):
        self.assertEqual(self.printed("--from", "2026-02-02", "--to", "2026-02-06"),
                         "No recorded time from Monday 2026-02-02 to Friday 2026-02-06.\n"
                         f"{CLOCK}\n")

    def test_what_a_program_is_given(self):
        given = json.loads(self.printed("--week", "--json"))
        self.assertEqual(given, json.loads(json.dumps(self.store.work.hours(
            "acme", date(2026, 3, 9), date(2026, 3, 13), self.by, {}, self.now))))
        self.assertEqual(given["work"], [327, 370, 324, 336, 237])

    def test_what_is_refused(self):
        self.assertEqual(self.refused("acme", "--from", "2026-03-10", "--to", "2026-03-09"),
                         "the last day is before the first")
        self.assertEqual(self.refused("acme", "--from", "2026-02-01"),
                         "the hours of 31 days at the most are given at once")
        self.assertEqual(self.refused("acme", "--week", "2026-03-14"), "2026-03-14 is still to "
                                                                      "come")

    def test_what_does_not_go_together(self):
        for words in (["--to", "2026-03-13"], ["--csv", "--piece", "14"], ["--csv", "--json"],
                      ["--week", "--day", "2026-03-10"], ["--piece", "14", "--week"]):
            with self.subTest(words):
                self.assertEqual(self.command("work", "acme", *words)[0], 2)


class ForASpreadsheet(TheWeek):
    def table(self, *words) -> tuple[list[dict], str]:
        status, out, err = self.command("work", "acme", "--csv", *words)
        self.assertEqual(status, 0)
        self.assertNotIn("Times are", out)
        return list(csv.DictReader(io.StringIO(out))), err

    def test_a_line_for_each_piece_and_day(self):
        status, out, _ = self.command("work", "acme", "--csv", "--day", "2026-03-10")
        self.assertEqual((status, out), (0, """\
day,piece,title,minutes,hours
2026-03-10,14,Booking rules for returns,170,2.83
2026-03-10,16,Count of the north shelves,80,1.33
2026-03-10,19,Update of the test server,67,1.12
2026-03-10,11,Weekly planning,35,0.58
2026-03-10,9,Mail and small requests,18,0.30
"""))

    def test_the_minutes_are_those_of_the_day(self):
        rows, _ = self.table("--week")
        for number in range(-1, 4):
            day = DAY + timedelta(days=number)
            with self.subTest(day=day):
                its = [row for row in rows if row["day"] == str(day)]
                answer = self.day(day)
                self.assertEqual({int(row["piece"]): int(row["minutes"]) for row in its},
                                 {one["id"]: one["minutes"] for one in answer["pieces"]
                                  if one["counts"]})
                self.assertEqual(sum(int(row["minutes"]) for row in its), answer["sums"]["work"])
        self.assertEqual([row["day"] for row in rows], sorted(row["day"] for row in rows))

    def test_what_is_not_in_it_is_said_beside_it(self):
        self.assertEqual(self.table("--week")[1],
                         "Not in this table: 27 min of no work, 51 min without a name.\n")
        self.assertEqual(self.table("--day", "2026-03-12")[1], "")
        self.timed(None, "2 20:00 20:08", writer="person")
        self.assertEqual(self.table("--day", "2026-03-12")[1],
                         "Not in this table: 8 min in no piece.\n")

    def test_a_title_that_begins_like_a_formula_is_quoted(self):
        for title, cell in (("=1+1", "'=1+1"), ("+49 the number", "'+49 the number"),
                            ("-5 degrees", "'-5 degrees"), ("@home", "'@home"),
                            ('Said "yes", twice', 'Said "yes", twice'),
                            ("a\x1b[2Jb", "a\\x1b[2Jb"), ("A = b", "A = b")):
            with self.subTest(title), self.store.transaction() as db:
                db.execute("UPDATE work SET title = ? WHERE id = 14", (title,))
            with self.subTest(title):
                self.assertEqual(self.table("--day", "2026-03-10")[0][0]["title"], cell)


class APiece(Named):
    def setUp(self):
        super().setUp()
        for spans, text in (
                (["3 09:10 10:10", "3 15:43 16:48"], "Took in the two remarks of the review; the "
                 "paragraph on partial returns is still open."),
                (["1 16:20 16:55"], "Answered the questions of the review."),
                (["-1 13:20 15:00"], "Collected how returns are booked today and where the rules "
                                     "are silent.")):
            self.timed(14, *spans)
            self.sentence(14, text, *spans)
        self.on_the_screen(3, "15:40", "16:50", "booking-rules.md - Editor")
        self.now += 6 * 86400

    def test_the_print_is_that_of_the_design(self):
        self.assertEqual(self.printed("--piece", "booking rules"), BOOKING)
        self.assertEqual(self.printed("--piece", "14"), BOOKING)

    def test_with_the_log_of_the_windows_it_names_the_window(self):
        """The rules were in front until 16:31 on that Friday, and then their review."""
        friday = 3 * 86400
        self.store.front.take(DESK, [
            Stretch(begins, begins + 60, [(begins, name.lower(), name, f"{title} - {name}")])
            for first, last, title, name in (("15:40", "16:31", "booking-rules.md", "Editor"),
                                             ("16:31", "16:50", "Pull request 118", "Browser"))
            for begins in range(friday + at(first), friday + at(last), 60)])
        self.assertIn("      On the screen then: booking-rules.md, Editor, 48 min",
                      self.rows("--piece", "14"))
        self.in_the_guide("--piece", "14")

    def test_the_picture_is_there_with_the_command_that_is_printed(self):
        [row] = [row for row in self.rows("--piece", "14") if "jobos server frame" in row]
        words = row.partition("jobos server ")[2].split()
        with mock.patch("jobos.server.timeline.frame", side_effect=ValueError("reached")) as frame:
            self.assertEqual(self.command(*words)[0], 1)
        self.assertEqual(frame.call_args.args[2:4], ("acme", at("16:47") + 3 * 86400))

    def test_one_that_was_joined_is_named_with_its_number(self):
        self.piece("Rules, second part", "4 10:00 10:20", id=23)
        self.join(23, 14)
        rows = self.rows("--piece", "23")
        self.assertEqual(rows[:2], ["14  Booking rules for returns: 7 h 30 min on 5 days.",
                                    "Joined to it: 23 Rules, second part"])

    def test_one_that_is_no_work(self):
        with self.store.transaction() as db:
            db.execute("UPDATE work SET counts = 0 WHERE id = 14")
        self.assertEqual(self.rows("--piece", "14")[0],
                         "14  Booking rules for returns: 7 h 10 min on 4 days, no work.")

    def test_without_a_sentence_and_without_words(self):
        self.forget("v", "00:00", "24:00")
        with self.store.transaction() as db:
            db.execute("DELETE FROM work_sentences")
            db.execute("DELETE FROM screen_text")
        self.assertEqual(self.rows("--piece", "14")[2:6], [
            "You stopped on Friday 2026-03-13 at 16:48, after 1 h 05 min:",
            "      The picture of that moment: jobos server frame acme --at 2026-03-13T16:47", "",
            "  Friday 2026-03-13      2 h 05 min   09:10 to 10:10, 15:43 to 16:48"])

    def test_a_picture_that_is_no_longer_kept(self):
        with self.store.transaction() as db:
            db.execute("UPDATE segments SET pruned_at = 1")
        self.assertIn("      The picture of that moment is no longer kept.",
                      self.rows("--piece", "14"))

    def test_more_days_than_are_given_are_not_counted_as_all(self):
        self.now += 60 * 86400
        self.timed(14, *(f"{day} 10:00 10:01" for day in range(4, 31)))
        self.assertTrue(self.rows("--piece", "14")[0].endswith(" on 31 days or more."))
        self.assertEqual(work.MOST_DAYS, 31)

    def test_words_that_several_have(self):
        self.timed(16, "2 10:00 11:00")
        self.assertEqual(self.rows("--piece", "of the"), [
            "Several pieces of work fit. Ask for one by its number:",
            "  16  Count of the north shelves  last on Thursday 2026-03-12",
            "  19  Update of the test server   last on Tuesday 2026-03-10", CLOCK])

    def test_words_that_none_has(self):
        self.assertEqual(self.rows("--piece", "forklift"), [
            "No piece of work has these words in its title or in a sentence.", CLOCK])

    def test_a_number_that_none_has(self):
        self.assertEqual(self.refused("acme", "--piece", "41"),
                         "This job has no piece of work 41. Its pieces are listed with: "
                         "jobos server work acme --from DAY --to DAY")

    def test_what_a_program_is_given(self):
        self.assertEqual(json.loads(self.printed("--piece", "14", "--json")),
                         json.loads(json.dumps(self.one(14))))


class TwoComputers(Named):
    SECOND = True

    def test_the_picture_is_that_of_the_computer_that_spoke_for_the_last_minute(self):
        self.assertIn("      The picture of that moment: jobos server frame acme --client desk "
                      "--at 2026-03-10T16:11", self.rows("--piece", "19"))

    def test_a_name_that_a_shell_would_take_apart_is_not_used(self):
        with self.store.transaction() as db:
            db.execute("UPDATE clients SET name = 'the desk' WHERE id = ?", (DESK,))
        self.assertIn(f"      The picture of that moment: jobos server frame acme --client {DESK} "
                      "--at 2026-03-10T16:11", self.rows("--piece", "19"))


if __name__ == "__main__":
    unittest.main()
