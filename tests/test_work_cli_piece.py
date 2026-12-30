"""`jobos server piece` (`jobos.server.work_cli`): what the person says of his work, and what the
command answers. Which change is allowed, and what one does to the records, is tested where it is
made (`tests.test_work_names`)."""

import re
import shlex
import unittest
from datetime import date
from unittest import mock

from jobos.server import cli, clock, work_names
from tests.test_work_cli_names import Named
from tests.work_case import at


class ChangeCase(Named):
    """The Tuesday with its names, before the photographs were joined to the count, and with a piece
    of Monday that is private."""

    def setUp(self):
        super().setUp()
        with self.store.transaction() as db:
            db.execute("UPDATE work_times SET until = ? WHERE work = 16", (at("13:20"),))
        self.piece("Photographs of the shelves", "13:20 13:45", id=17)
        self.piece("News and private mail", "-1 12:00 13:02", id=7)

    def changed(self, *words) -> str:
        """What a change prints."""
        status, out, err = self.command("piece", *words)
        self.assertEqual((status, err), (0, ""))
        return out

    def refused(self, *words) -> str:
        status, out, err = self.command("piece", *words)
        self.assertEqual((status, out), (1, ""))
        self.assertTrue(err.startswith("jobos: ") and err.count("\n") == 1, err)
        return err.removeprefix("jobos: ").strip()

    def minutes(self, piece: int) -> int:
        return {one["id"]: one["minutes"] for one in self.day()["pieces"]}.get(piece, 0)

    def noted(self) -> list[tuple]:
        """The lines of the record of changes, the oldest first."""
        return [tuple(row) for row in self.store._all(
            "SELECT way, what, name FROM changes WHERE what LIKE 'work_%' ORDER BY rowid")]


class Set(ChangeCase):
    def test_a_title(self):
        self.assertEqual(
            self.changed("set", "acme", "14", "--title", "Rules for returns"),
            'Piece 14 is called "Rules for returns" now. It was "Booking rules for returns".\n')
        self.assertEqual(self.titles()[14], "Rules for returns")
        self.assertEqual(self.noted(), [("command", "work_renamed", "14")])

    def test_a_title_that_it_has_becomes_his_own(self):
        self.assertEqual(self.changed("set", "acme", "14", "--title", "Booking rules for returns"),
                         'Piece 14 is called "Booking rules for returns" now.\n')
        self.assertEqual(self.one(14)["piece"]["writer"], "person")

    def test_the_title_is_printed_as_it_was_kept(self):
        self.assertEqual(self.changed("set", "acme", "14", "--title", "  Rules   for returns "),
                         'Piece 14 is called "Rules for returns" now. It was "Booking rules for '
                         'returns".\n')

    def test_no_work_and_work(self):
        self.assertEqual(self.changed("set", "acme", "7", "--no-work"),
                         '"News and private mail" is no work: its 1 h 02 min are in no sum of '
                         'work.\n')
        self.assertFalse(self.one(7)["piece"]["counts"])
        self.assertEqual(self.changed("set", "acme", "7", "--work"),
                         '"News and private mail" is work: its 1 h 02 min are in the sums of '
                         'work.\n')
        self.assertTrue(self.one(7)["piece"]["counts"])
        self.assertEqual(self.noted(), [("command", "work_uncounted", "7"),
                                        ("command", "work_counted", "7")])

    def test_whether_a_joined_piece_is_work_is_said_of_the_other(self):
        self.join(17, 16)
        self.assertEqual(self.refused("set", "acme", "17", "--no-work"),
                         '17 "Photographs of the shelves" counts to 16, so say it of that one')

    def test_a_sentence(self):
        self.assertEqual(
            self.changed("set", "acme", "14", "--day", "2026-03-10", "--sentence",
                         "Wrote the exception for damaged goods."),
            'Changed the sentence of 14 "Booking rules for returns" for Tuesday 2026-03-10.\n')
        self.assertIn("Wrote the exception for damaged goods.", self.said())
        self.assertEqual(self.noted(), [("command", "work_told", "14")])

    def test_a_sentence_without_a_day_is_that_of_today(self):
        self.changed("set", "acme", "14", "--sentence", "Done.")
        self.assertEqual(self.day()["pieces"][0]["sentences"][0]["text"], "Done.")

    def test_an_empty_sentence_takes_the_one_away_that_is_there(self):
        self.assertEqual(
            self.changed("set", "acme", "14", "--sentence", ""),
            'Took away the sentence of 14 "Booking rules for returns" for Tuesday 2026-03-10.\n')
        self.assertEqual(self.day()["pieces"][0]["sentences"], [])

    def test_a_title_of_another_piece_is_refused_with_the_way_to_make_them_one(self):
        said = self.refused("set", "acme", "17", "--title", "Count of the north shelves")
        self.assertTrue(said.endswith(": jobos server piece join acme 17 16"), said)
        self.assertEqual(self.titles()[17], "Photographs of the shelves")

    def test_what_does_not_go_together(self):
        for words in ([], ["--day", "2026-03-10"], ["--title", "One", "--no-work"],
                      ["--title", "One", "--day", "2026-03-10"], ["--work", "--no-work"]):
            with self.subTest(words):
                self.assertEqual(self.command("piece", "set", "acme", "14", *words)[0], 2)


class Join(ChangeCase):
    def test_join_and_part(self):
        self.assertEqual(self.changed("join", "acme", "17", "16"), (
            '17 "Photographs of the shelves" counts to 16 "Count of the north shelves" now, on '
            'every day: 1 h 20 min on 2026-03-10.\n'
            "`jobos server piece part acme 17` takes it apart again.\n"))
        self.assertEqual((self.minutes(16), self.minutes(17)), (80, 0))
        self.assertEqual(self.changed("part", "acme", "17"),
                         '17 "Photographs of the shelves" counts by itself again: 25 min on '
                         '2026-03-10.\n')
        self.assertEqual((self.minutes(16), self.minutes(17)), (55, 25))
        self.assertEqual(self.noted(), [("command", "work_joined", "17"),
                                        ("command", "work_parted", "17")])

    def test_the_day_is_the_last_one_of_what_was_joined(self):
        self.timed(17, "-1 14:00 14:30")
        self.timed(16, "-1 14:30 14:40", "1 10:00 11:00")
        self.now += 86400
        self.assertIn(": 1 h 20 min on 2026-03-10.", self.changed("join", "acme", "17", "16"))

    def test_it_counts_to_the_last_one_of_a_row(self):
        self.join(16, 14)
        self.assertIn('counts to 14 "Booking rules for returns" now, on every day: 4 h 10 min on '
                      "2026-03-10.", self.changed("join", "acme", "17", "16"))

    def test_one_that_is_joined_to_none_is_left_as_it_is(self):
        self.assertEqual(self.changed("part", "acme", "17"),
                         '17 "Photographs of the shelves" is joined to no other one.\n')
        self.assertEqual(self.noted(), [])

    def test_a_circle_is_refused(self):
        self.join(17, 16)
        self.assertEqual(self.refused("join", "acme", "16", "17"),
                         "Piece 17 is joined to 16 already, so 16 cannot be joined to it.")


class Put(ChangeCase):
    def test_into_a_piece(self):
        self.assertEqual(
            self.changed("put", "acme", "13:45", "13:54", "--day", "2026-03-10", "--piece", "9"),
            'Put 9 min of Tuesday 2026-03-10 into 9 "Mail and small requests", which has 27 min '
            "there now.\n")
        self.assertEqual(self.noted(), [("command", "work_put", "9")])

    def test_what_a_piece_has_there_is_the_time_of_that_day(self):
        """A row can go over midnight where the job got another time zone since."""
        self.timed(9, "-1 23:30 24:30")
        self.assertIn("which has 57 min there now.",
                      self.changed("put", "acme", "13:45", "13:54", "--piece", "9"))

    def test_into_one_that_is_joined_to_another(self):
        self.join(17, 16)
        self.assertIn('into 17 "Photographs of the shelves", which has 34 min there now.',
                      self.changed("put", "acme", "13:45", "13:54", "--piece", "17"))

    def test_a_line_of_the_list_is_taken_as_it_is_typed(self):
        """What does not count within it stays out, and nothing counts that he has not said."""
        self.assertIn("      09:02 to 10:25 (1 h 15 min), 11:00 to 11:40, 14:10 to 15:05",
                      self.rows())
        self.assertEqual(self.changed("put", "acme", "09:02", "10:25", "--piece", "16"),
                         'Put 1 h 15 min of Tuesday 2026-03-10 into 16 "Count of the north '
                         'shelves", which has 2 h 10 min there now.\n')
        self.changed("put", "acme", "09:02", "10:25", "--out")
        self.assertIn("      09:02 to 10:25 (1 h 15 min)  booking-rules.md - Editor", self.rows())
        self.assertEqual(self.changed("put", "acme", "09:02", "10:25", "--again"),
                         "1 h 15 min of Tuesday 2026-03-10 have no name again.\n")
        self.assertIn("      09:02 to 10:09 (59 min)  booking-rules.md - Editor", self.rows())
        self.assertIn("Put 59 min of ",
                      self.changed("put", "acme", "09:02", "10:09", "--piece", "14"))

    def test_so_is_one_in_which_nothing_changed_for_a_while(self):
        """Nothing changes for ten minutes, and nothing is recorded for the next two."""
        self.on_the_screen(-1, "14:00", "14:16", "Notes - Editor", "14:10", "14:15")
        self.on_the_screen(-1, "14:18", "15:00", "Notes - Editor")
        monday = ["--day", "2026-03-09"]
        self.assertIn("      14:00 to 15:00 (48 min)  Notes - Editor", self.rows(*monday))
        self.assertEqual(self.changed("put", "acme", "14:00", "15:00", *monday, "--piece", "9"),
                         'Put 48 min of Monday 2026-03-09 into 9 "Mail and small requests", which '
                         "has 48 min there now.\n")
        self.assertIn("      14:00 to 15:00 (48 min)", self.rows(*monday))

    def test_two_other_times_mean_all_that_lies_between_them(self):
        self.assertEqual(self.changed("put", "acme", "11:05", "11:20", "--piece", "16"),
                         'Put 15 min of Tuesday 2026-03-10 into 16 "Count of the north shelves", '
                         'which has 1 h 10 min there now. It took 15 min out of "Booking rules for '
                         'returns".\n')
        self.assertIn("Nothing is recorded from 09:48 to 09:56,",
                      self.refused("put", "acme", "09:02", "10:24", "--piece", "16"))
        self.assertIn("Nothing is recorded from 09:48 to 09:56,",
                      self.refused("put", "acme", "09:03", "10:25", "--piece", "16"))
        self.on_the_screen(-1, "14:00", "15:00", "Notes - Editor", "14:10", "14:15")
        self.assertEqual(
            self.changed("put", "acme", "14:00", "14:59", "--day", "2026-03-09", "--piece", "9"),
            'Put 59 min of Monday 2026-03-09 into 9 "Mail and small requests", which has 59 min '
            "there now.\n"
            "Nothing had changed on the screen from 14:06 to 14:20; it counts because you say "
            "so.\n")

    def test_time_in_which_nothing_changed_counts_because_he_says_so(self):
        self.assertEqual(
            self.changed("put", "acme", "13:54", "14:10", "--piece", "14"),
            'Put 16 min of Tuesday 2026-03-10 into 14 "Booking rules for returns", which has '
            "3 h 06 min there now.\n"
            "Nothing had changed on the screen from 13:54 to 14:10; it counts because you say "
            "so.\n")
        self.assertNotIn("Nothing had changed",
                         self.changed("put", "acme", "13:54", "14:10", "--piece", "9"),
                         "it counts already")

    def test_time_in_which_he_touched_nothing_counts_because_he_says_so(self):
        """He listened to a talk beside his mail, and then read something that stood still."""
        self.log_windows(untouched="13:44-13:56")
        said = self.changed("put", "acme", "13:45", "14:10", "--piece", "9").splitlines()
        self.assertEqual(said[1:], [
            "Nobody had touched the computer from 13:45 to 13:56; it counts because you say so.",
            "Nothing had changed on the screen from 13:56 to 14:10; it counts because you say so."])
        self.assertEqual({why for _, _, why, _ in self.day()["aside"]}, {"not_recorded"})
        self.assertNotIn("untouched", self.day(), "it counts now")

    def test_of_the_time_in_which_nothing_changed_the_part_that_he_put(self):
        for first, last, said in (("13:50", "14:00", "13:54 to 14:00"),
                                  ("14:05", "14:20", "14:05 to 14:10"),
                                  ("14:08", "14:09", "14:08 to 14:09")):
            with self.subTest(first=first):
                self.assertIn(f"Nothing had changed on the screen from {said}; it counts",
                              self.changed("put", "acme", first, last, "--piece", "9"))
                self.changed("put", "acme", first, last, "--again")

    def test_into_a_new_one(self):
        said = self.changed("put", "acme", "13:45", "13:54", "--title", "Mail to a friend")
        [number] = [number for number, title in self.titles().items()
                    if title == "Mail to a friend"]
        self.assertEqual(said, "Put 9 min of Tuesday 2026-03-10 into a new piece of work, "
                               f'{number} "Mail to a friend".\n')
        self.assertEqual(self.minutes(number), 9)

    def test_out_of_every_piece_and_back(self):
        self.assertEqual(self.changed("put", "acme", "10:25", "11:00", "--out"),
                         "Took 35 min of Tuesday 2026-03-10 out of every piece of work. It took "
                         '35 min out of "Weekly planning", of which nothing is left.\n')
        self.assertEqual(self.day()["sums"]["out"], 35)
        self.assertEqual(self.changed("put", "acme", "10:25", "11:00", "--again"),
                         "35 min of Tuesday 2026-03-10 have no name again.\n")
        self.assertEqual(self.day()["sums"]["unnamed"], 44)

    def test_the_times_can_be_moments(self):
        self.now += 3 * 86400
        self.assertIn("Put 9 min of Tuesday 2026-03-10 into 9 ", self.changed(
            "put", "acme", "2026-03-10T13:45", "2026-03-10T12:54+00:00", "--piece", "9"))
        self.assertIn("Put 1 min of Tuesday 2026-03-10 into 9 ", self.changed(
            "put", "acme", str(at("13:45")), str(at("13:46")), "--piece", "9"))

    def test_a_day_begins_and_ends_at_midnight(self):
        self.on_the_screen(-1, "00:00", "00:10", "Early - Editor")
        self.on_the_screen(-1, "23:30", "24:00", "Late - Editor")
        for first, last in (("00:00", "00:10"), ("23:50", "00:00"), ("23:50", "24:00")):
            with self.subTest(first=first, last=last):
                self.assertIn("Put 10 min of Monday 2026-03-09 into 9 ", self.changed(
                    "put", "acme", first, last, "--day", "2026-03-09", "--piece", "9"))

    def test_an_hour_can_have_one_digit(self):
        self.assertIn("Put 5 min of ", self.changed("put", "acme", "9:05", "9:10", "--piece", "9"))

    def test_what_was_not_recorded_is_refused(self):
        self.assertEqual(self.refused("put", "acme", "11:30", "12:30", "--piece", "14"),
                         "Nothing is recorded from 11:40 to 12:25, or it was deleted since. JobOS "
                         "counts only what was recorded.")
        self.assertEqual(self.minutes(14), 170)

    def test_a_title_that_is_there_is_refused_with_the_way_to_put_the_time_into_it(self):
        for more in ([], ["--day", "2026-03-10"]):
            with self.subTest(more):
                said = self.refused("put", "acme", "13:45", "13:54", *more, "--title",
                                    "Count of the north shelves")
                self.assertTrue(said.endswith(": " + " ".join(
                    ["jobos server piece put acme 13:45 13:54", *more, "--piece 16"])), said)

    def test_what_is_no_time(self):
        for first, last in (("13:45", "13:45"), ("13:54", "13:45"), ("13:45:30", "13:46"),
                            ("2026-03-09T23:00", "13:45"), ("noon", "13:00"), ("25:00", "26:00")):
            with self.subTest(first=first, last=last):
                self.refused("put", "acme", first, last, "--piece", "9")

    def test_what_does_not_go_together(self):
        for words in ([], ["--out", "--again"], ["--piece", "9", "--title", "One"]):
            with self.subTest(words):
                self.assertEqual(self.command("piece", "put", "acme", "13:45", "13:54", *words)[0],
                                 2)


class WhatOthersLose(ChangeCase):
    """A person can type two times from a list that is older than what the page has named since."""

    CALL = "Call with the doctor"

    def called(self, first: str, last: str, title: str = CALL) -> None:
        """Somebody names a time on the page."""
        work_names.put(self.store, "acme", "person", [(at(first), at(last))],
                       clock.of(self.store, "acme"), {}, self.now, "page", title=title,
                       sentence="Agreed on the date.")

    WAYS = ((["--title", "Lunch"], 'into a new piece of work, [0-9]+ "Lunch"[.]'),
            (["--piece", "9"], "which has 27 min there now[.]"),
            (["--out"], "Took 9 min of .* out of every piece of work[.]"),
            (["--again"], "9 min of .* have no name again[.]"))

    def test_a_piece_that_goes_by_it_is_named(self):
        """Also where it was given the very stretch that the person types: his list can be from
        before that, and the stretch had no name in it."""
        for first, last, minutes in (("13:47", "13:52", 5), ("13:45", "13:54", 9)):
            for where, says in self.WAYS:
                with self.subTest(first=first, where=where):
                    self.called(first, last)
                    self.assertRegex(
                        self.changed("put", "acme", "13:45", "13:54", *where),
                        f'{says} It took {minutes} min out of "Call with the doctor", of which '
                        "nothing is left[.]\n$")
                    self.assertNotIn(self.CALL, self.titles().values())
                    self.changed("put", "acme", "13:45", "13:54", "--again")

    def test_it_stands_in_front_of_what_counts_because_he_says_so(self):
        self.called("13:50", "14:00")
        self.assertEqual(
            self.changed("put", "acme", "13:50", "14:10", "--piece", "9"),
            'Put 20 min of Tuesday 2026-03-10 into 9 "Mail and small requests", which has 38 min '
            'there now. It took 10 min out of "Call with the doctor", of which nothing is left.\n'
            "Nothing had changed on the screen from 14:00 to 14:10; it counts because you say "
            "so.\n")

    def test_the_piece_whose_stretch_he_types_is_the_one_that_he_means(self):
        """So nothing is said of it while it has other time. The stretch can be in part that of a
        piece which was joined to it."""
        with self.store.transaction() as db:
            db.execute("UPDATE work_times SET until = ? WHERE work = 19", (at("16:00"),))
        self.timed(16, "16:00 16:06")
        self.timed(17, "16:06 16:12")
        self.join(17, 16)
        for first, last, where in (("12:25", "13:45", ["--title", "Lunch"]),
                                   ("11:00", "11:40", ["--piece", "9"]),
                                   ("09:02", "10:25", ["--out"])):
            with self.subTest(first=first, where=where):
                self.assertNotIn("It took", self.changed("put", "acme", first, last, *where))

    def test_a_part_of_a_stretch_does_not_mean_its_piece(self):
        """He can have typed it from a list in which that time was in none."""
        for first, last, minutes in (("11:00", "11:20", 20), ("11:25", "11:40", 15)):
            with self.subTest(first=first):
                self.assertIn(f'It took {minutes} min out of "Booking rules for returns".\n',
                              self.changed("put", "acme", first, last, "--piece", "9"))

    def test_three_are_named_and_the_others_are_counted(self):
        """The one that lost the most comes first."""
        self.changed("put", "acme", "09:02", "09:30", "--again")
        said = ('It took 9 min out of "Call number 3", of which nothing is left. '
                'It took 7 min out of "Call number 2", of which nothing is left. '
                'It took 3 min out of "Call number 1", of which nothing is left')
        times = (("09:02", "09:05"), ("09:05", "09:12"), ("09:12", "09:21"), ("09:21", "09:23"),
                 ("09:23", "09:24"))
        for many, ends in ((3, "."), (4, ", and 1 more piece lost time."),
                           (5, ", and 2 more pieces lost time.")):
            with self.subTest(many=many):
                for number, (first, last) in enumerate(times[:many], 1):
                    self.called(first, last, f"Call number {number}")
                self.assertIn(f" {said}{ends}\n", self.changed(
                    "put", "acme", "09:02", "09:30", "--title", "Lunch"))
                self.changed("put", "acme", "09:02", "09:30", "--again")


class APieceThatIsNotThere(ChangeCase):
    def test_each_command_says_where_the_pieces_are_listed(self):
        for words in (["set", "acme", "41", "--no-work"], ["join", "acme", "41", "16"],
                      ["join", "acme", "16", "41"], ["part", "acme", "41"],
                      ["put", "acme", "13:45", "13:54", "--piece", "41"]):
            with self.subTest(words):
                self.assertEqual(self.refused(*words), "This job has no piece of work 41. Its "
                                 "pieces are listed with: jobos server work acme --from DAY --to "
                                 "DAY")
        self.assertEqual(self.noted(), [])

    def test_a_job_that_is_not_there(self):
        self.assertIn("globex", self.refused("part", "globex", "14"))


class ADeletion(ChangeCase):
    def test_the_commands_that_its_plan_names_are_there(self):
        """The person is told how to print the hours that go, and how to change a title that was
        given for them."""
        self.on_the_screen(-1, "12:00", "13:00", "News - Browser")
        for first, printed in ((at("12:30"), {"2026-03-10"}),
                               (at("12:30") - 86400, {"2026-03-09", "2026-03-10"})):
            with self.subTest(printed):
                plan = self.deletions().by_owner(
                    "acme", {"from": first, "to": at("13:00"), "dry": True})["plan"]
                named = re.findall(r"`jobos server ([^`]+)`",
                                   " ".join(cli._of_the_work(plan["work"], "acme")))
                self.assertEqual(sorted(command.split()[0] for command in named),
                                 ["piece", "work"])
                for command in named:
                    words = ["16" if word == "NUMBER" else word.replace("...", f"Rule {first}s")
                             for word in shlex.split(command)]
                    status, out, _ = self.command(*words)
                    self.assertEqual(status, 0, command)
                    if words[0] == "work":
                        self.assertEqual({row.split(",")[0] for row in out.splitlines()[1:]},
                                         printed)


class Printed(ChangeCase):
    def test_what_an_agent_wrote_does_not_drive_the_terminal(self):
        with self.store.transaction() as db:
            db.execute("UPDATE work SET title = 'a' || char(27) || '[2Jb'")
        for words in (["set", "acme", "14", "--sentence", "Done."], ["join", "acme", "17", "16"],
                      ["part", "acme", "17"], ["part", "acme", "17"],
                      ["set", "acme", "7", "--no-work"], ["set", "acme", "14", "--title", "New"],
                      ["put", "acme", "13:45", "13:54", "--piece", "9"],
                      ["put", "acme", "10:30", "10:40", "--again"]):
            with self.subTest(words):
                out = self.changed(*words)
                self.assertNotIn("\x1b", out)
                self.assertIn('"a\\x1b[2Jb"', out)

    def test_the_person_is_the_writer_of_everything(self):
        with mock.patch.multiple(work_names, set_piece=mock.DEFAULT, join=mock.DEFAULT,
                                 put=mock.Mock(return_value=(None, []))) as asked:
            self.changed("set", "acme", "14", "--no-work")
            self.changed("join", "acme", "17", "16")
            self.changed("put", "acme", "13:45", "13:54", "--out")
            for function in (*asked.values(), work_names.put):
                self.assertEqual(function.call_args.args[1:3], ("acme", "person"))


class WhereTheClockChanges(ChangeCase):
    """The hour from two to three comes twice that night."""

    def test_a_time_that_comes_twice_is_refused_with_both(self):
        by = clock.Clock("acme", "Region/City", True, lambda moment: 7200 if moment < at("02:00")
                         else 3600)
        with mock.patch.object(clock, "of", return_value=by):
            day = by.date(at("02:00"))
            self.assertEqual(day, date(2026, 3, 10))
            said = self.refused("put", "acme", "02:30", "03:30", "--piece", "9")
            self.assertIn("comes twice on 2026-03-10", said)

    def test_it_is_taken_with_its_offset_as_the_list_prints_it(self):
        by = clock.Clock("acme", "Region/City", True, lambda moment: 7200 if moment < at("02:00")
                         else 3600)
        with mock.patch.object(clock, "of", return_value=by):
            self.on_the_screen(0, "01:30", "02:30", "Night - Editor")
            line = "      02:30 +02:00 to 02:30 +01:00  Night - Editor"
            self.assertIn(line, self.rows())
            for first, last in (("02:30 +02:00", "02:30 +01:00"), ("02:30+02:00", "2:30+01:00")):
                with self.subTest(first=first):
                    self.assertIn("Put 1 h of Tuesday 2026-03-10 into 9 ", self.changed(
                        "put", "acme", first, last, "--piece", "9"))


if __name__ == "__main__":
    unittest.main()
