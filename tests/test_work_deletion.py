"""What a deletion of a stretch does with the names of the work (`jobos.server.work.gone_with` and
`take_out`, and `jobos.server.deletion`)."""

import json
import sqlite3
import time
import unittest
from unittest import mock

from jobos import ring
from jobos.server import deletion, work, work_cut, work_names
from tests.care_records_case import P, T0
from tests.clock_case import NOBODYS_ZONE
from tests.test_care_client_command import Deletes
from tests.test_care_records_commands import CommandCase
from tests.work_records_case import Case, at

RULES, COUNT, PHOTOGRAPHS = ("Booking rules for returns", "Count of the north shelves",
                             "Photographs of the shelves")
DAY = 24 * 60
"""The minutes of a day."""


class DeletionCase(Case):
    def gone(self, first: float, last: float, **more) -> dict:
        """The owner has a stretch deleted that lies between these minutes after `T0`."""
        return self.delete(at(first), at(last), **more)

    def told(self, first: float, last: float, **more) -> dict:
        """What the plan for such a deletion says of the work."""
        return self.plan(at(first), at(last), **more)["plan"]["work"]


class WhichGo(DeletionCase):
    def test_the_minutes_of_a_removed_recording_go_and_a_row_becomes_two(self):
        self.recorded("0 60")
        rules = self.piece(RULES, "0 40", "45 60")
        self.gone(12, 13)
        self.assertEqual(self.kept(), [(0, 10, rules), (15, 40, rules), (45, 60, rules)])
        self.gone(0, 1)
        self.gone(35, 50)
        self.assertEqual(self.kept(), [(5, 10, rules), (15, 35, rules), (50, 60, rules)])

    def test_the_time_between_two_recordings_that_go_stays(self):
        self.recorded("0 5", "20 25")
        rules = self.piece(RULES, "0 30")
        self.gone(0, 30)
        self.assertEqual(self.kept(), [(5, 20, rules), (25, 30, rules)])

    def test_a_shorter_recording_of_the_same_time_takes_nothing_back(self):
        """The sound goes on when the picture has ended."""
        self.deliver(self.client, T0, T0 + P - 1, ring.AUDIO)
        self.deliver(self.client, T0, T0 + 59)
        rules = self.piece(RULES, "0 20")
        self.gone(0, 1)
        self.assertEqual(self.kept(), [(5, 20, rules)])

    def test_what_is_left_of_a_row_is_what_it_was(self):
        self.recorded("0 20")
        rules = self.piece(RULES, "30 40")
        self.timed(rules, "0 20", writer="chat", was=rules + 5)
        [row] = [one for one in self.held("work_times") if one["start"] == at(0)]
        self.now += 60
        self.gone(5, 10)
        self.assertEqual([one for one in self.held("work_times") if one["start"] < at(30)],
                         [{**row, "until": at(5)}, {**row, "start": at(10)}])

    def test_a_minute_that_was_deleted_in_part_goes_whole(self):
        """A recording begins some seconds after its period and ends as late, or nobody knows when
        it ended. The ones beside it hold the rest of these minutes."""
        for ended, left in ((T0 + 2 * P + 1, 11), (T0 + 2 * P - 1, 10), (None, 11)):
            with self.subTest(ended=ended and ended - T0):
                self.deliver(self.client, T0 + P + 3, ended)
                rules = self.piece(RULES, "0 20")
                self.gone(7, 8)
                self.assertEqual(self.kept(), [(0, 5, rules), (left, 20, rules)])
                with self.store.transaction() as db:
                    for table in ("work", "work_times", "deleted", "deletions"):
                        db.execute(f"DELETE FROM {table}")

    def test_the_sound_takes_its_minutes_as_the_picture_does(self):
        """Also those behind the end of a recording whose computer's clock was set back while it was
        made: its words are dated by the sound."""
        name = self.deliver(self.client, T0, T0 + 59, ring.AUDIO)
        self.store.heard.write(self.store.segment(self.client.id, name), {
            "turns": [], "seconds": 200.0, "engine": "command", "model": None, "language": "en"})
        rules = self.piece(RULES, "0 20")
        self.gone(0, 0.5)
        self.assertEqual(self.kept(), [(4, 20, rules)])

    def test_a_piece_goes_with_its_last_minute(self):
        self.recorded("0 10", "20 30")
        rules = self.piece(RULES, "0 10", "20 30", writer="person", was="Rules")
        self.sentence(rules, "Wrote the exception.", "0 10", "20 30")
        count = self.piece(COUNT, "40 50")
        self.sentence(count, "Counted the first aisle.", "40 50")
        self.gone(0, 10)
        self.assertEqual(self.titles(), {rules: RULES, count: COUNT})
        self.gone(20, 30)
        self.assertEqual((self.titles(), self.said()),
                         ({count: COUNT}, ["Counted the first aisle."]))

    def test_every_sentence_goes_with_its_piece(self):
        """Also one for a day on which the piece has no time any more."""
        self.recorded("0 10")
        self.sentence(self.piece(RULES, "0 10"), "Answered the questions.", f"{DAY} {DAY + 30}")
        plan = self.gone(0, 10)["plan"]["work"]
        self.assertEqual((len(plan["sentences"]), self.titles(), self.said()), (1, {}, []))

    def test_a_sentence_goes_when_a_minute_goes_on_which_it_rests(self):
        """Its other stretch stays, and so do the title and the sentences of other days."""
        self.recorded("0 30")
        rules = self.piece(RULES, "0 10", "20 30", f"{DAY} {DAY + 30}")
        self.sentence(rules, "Wrote the exception and had it reviewed.", "0 10", "20 30")
        self.sentence(rules, "Answered the questions.", f"{DAY} {DAY + 30}")
        self.gone(29, 30)
        self.assertEqual(self.said(), ["Answered the questions."])
        self.assertEqual(self.titles(), {rules: RULES})

    def test_a_sentence_goes_with_a_stretch_that_was_put_elsewhere_since(self):
        self.recorded("0 60")
        rules = self.piece(RULES, "0 10", rests=["0 10", "20 30"])
        self.sentence(rules, "Wrote the exception and had it reviewed.", "0 10", "20 30")
        count = self.piece(COUNT, "20 30", "40 50", rests=["40 50"])
        self.sentence(count, "Counted the first aisle.", "40 50")
        self.gone(20, 25)
        self.assertEqual(self.said(), ["Counted the first aisle."])
        self.assertEqual(self.kept(), [(0, 10, rules), (25, 30, count), (40, 50, count)])

    def test_a_sentence_that_rests_on_other_time_stays(self):
        """Its piece loses time on that day which came to it later."""
        self.recorded("20 30")
        rules = self.piece(RULES, "0 10", "20 30")
        self.sentence(rules, "Wrote the exception.", "0 10")
        self.assertEqual(self.gone(20, 30)["plan"]["work"]["sentences"], [])
        self.assertEqual(self.said(), ["Wrote the exception."])

    def test_a_sentence_goes_with_the_last_minute_of_its_day(self):
        """It rests on time that is in another piece by now and is not deleted."""
        self.recorded("20 30")
        rules = self.piece(RULES, "20 30", f"{DAY} {DAY + 30}", f"-{DAY} -{DAY - 30}")
        self.sentence(rules, "Wrote the exception.", "0 10")
        self.sentence(rules, "Answered the questions.", f"{DAY} {DAY + 30}")
        self.piece(COUNT, "0 10")
        self.gone(20, 30)
        self.assertEqual(self.said(), ["Answered the questions."])

    def test_a_sentence_of_a_day_without_time_stays_where_the_piece_loses_none_there(self):
        self.recorded("20 30")
        rules = self.piece(RULES, "20 40")
        self.sentence(rules, "Answered the questions.", f"{DAY} {DAY + 30}")
        self.gone(20, 30)
        self.assertEqual(self.said(), ["Answered the questions."])

    def test_a_joined_piece_is_free_when_the_other_goes(self):
        self.recorded("0 10")
        count, photographs = self.piece(COUNT, "0 10"), self.piece(PHOTOGRAPHS, "10 20")
        labels = self.piece("Labels of the shelves", "20 30")
        self.join(labels, photographs)
        self.join(photographs, count)
        self.gone(0, 10)
        self.assertEqual([(row["id"], row["part_of"], row["joined"])
                          for row in self.held("work")],
                         [(photographs, None, None), (labels, photographs, "person")])
        with self.store.transaction() as db:
            self.assertEqual([row["counts_to"] for row in
                              self.store.work.rows(db, "acme", at(0), at(60))],
                             [photographs, photographs])

    def test_a_joined_piece_goes_without_the_other(self):
        self.recorded("0 10")
        count, photographs = self.piece(COUNT, "10 20"), self.piece(PHOTOGRAPHS, "0 10")
        self.join(photographs, count)
        self.gone(0, 10)
        self.assertEqual(self.titles(), {count: COUNT})

    def test_a_deletion_for_one_computer_leaves_the_time_of_another(self):
        """Both recorded all of it, and each minute has the one that spoke for it."""
        tower = self.computer("tower")
        self.recorded("0 30", "0 30 tower")
        rules = self.piece(RULES, "0 10", "10 20 tower", "20 30")
        self.sentence(rules, "Wrote the exception.", "10 20 tower")
        self.gone(0, 30, clients=[self.client.id])
        self.assertEqual((self.kept(), self.said()), ([(10, 20, rules)], ["Wrote the exception."]))
        self.asks(tower, T0, at(15))
        self.assertEqual((self.kept(), self.said()), ([(15, 20, rules)], []))

    def test_the_earlier_title_goes_and_the_title_stays(self):
        """An agent gave it, and nobody knows for which time: a piece that loses time loses it, and
        so does one whose title was given for time that is in another piece by now."""
        self.recorded("0 30")
        rules = self.piece(RULES, "0 60", rests=["30 40"], was="Rules")
        count = self.piece(COUNT, "60 70", rests=["20 25"], was="Shelves")
        photographs = self.piece(PHOTOGRAPHS, "70 80", was="Pictures")
        self.gone(20, 25)
        self.assertEqual([(row["id"], row["title"], row["was"]) for row in self.held("work")],
                         [(rules, RULES, None), (count, COUNT, None),
                          (photographs, PHOTOGRAPHS, "Pictures")])

    def test_time_in_no_piece_goes_as_well(self):
        self.recorded("0 30")
        self.timed(None, "0 10")
        self.timed(None, "10 30", writer="person")
        self.gone(5, 15)
        self.assertEqual(self.kept(), [(0, 5, None), (15, 30, None)])
        self.assertEqual(self.store.deletions("acme")[0]["work"], 0)

    def test_nothing_is_kept_with_keep_notes(self):
        self.recorded("0 10")
        self.sentence(self.piece(RULES, "0 10"), "Wrote the exception.", "0 10")
        self.gone(0, 10, keep_notes=True)
        self.assertEqual((self.kept(), self.titles(), self.said()), ([], {}, []))

    def test_another_job_keeps_its_names(self):
        self.store.add_job("globex")
        self.recorded("0 10")
        ours, theirs = self.piece(COUNT, "0 20"), self.piece(RULES, "0 20", job="globex")
        self.sentence(theirs, "Wrote the exception.", "0 10")
        self.gone(0, 10)
        self.assertEqual((self.kept(), self.kept("globex")),
                         ([(10, 20, ours)], [(0, 20, theirs)]))
        self.assertEqual(self.said(), ["Wrote the exception."])

    def test_looking_at_the_plan_takes_nothing(self):
        self.recorded("0 10")
        self.sentence(self.piece(RULES, "0 10"), "Wrote the exception.", "0 10")
        before = [self.held(table) for table in ("work", "work_times", "work_sentences")]
        self.told(0, 10)
        self.assertEqual([self.held(table) for table in ("work", "work_times", "work_sentences")],
                         before)


class WhatIsTold(DeletionCase):
    def test_the_plan_has_the_pieces_with_what_they_lose(self):
        self.recorded("0 60", f"{DAY} {DAY + 60}")
        self.now += 2 * 86400
        rules = self.piece(RULES, "0 30", f"{DAY} {DAY + 45}", f"-{DAY} -{DAY - 40}",
                           rests=["0 30"])
        count = self.piece(COUNT, "30 40")
        photographs = self.piece(PHOTOGRAPHS, "200 230", rests=["45 50"])
        self.piece("Weekly planning", "230 240")
        for piece, span in ((rules, "0 30"), (rules, f"{DAY} {DAY + 45}"), (count, "30 40"),
                            (photographs, "50 55")):
            self.sentence(piece, "Done.", span)
        self.assertEqual(self.told(10, DAY + 20), {
            "pieces": [
                {"id": rules, "title": RULES, "goes": False, "rested": True, "left": 75,
                 "days": [["2026-03-14", 20], ["2026-03-15", 20]]},
                {"id": count, "title": COUNT, "goes": True, "rested": True, "left": 0,
                 "days": [["2026-03-14", 10]]},
                {"id": photographs, "title": PHOTOGRAPHS, "goes": False, "rested": True,
                 "left": 30, "days": []}],
            "minutes": 50, "sentences": [[rules, at(0)], [count, at(30)], [photographs, at(50)],
                                         [rules, at(DAY)]]})

    def test_the_days_are_those_of_the_clock_of_the_job(self):
        """It is twelve hours behind UTC here, and no computer's clock is. Of a row that goes over
        midnight each day loses its own minutes, and no more than the row had."""
        self.store.job_settings.change("acme", {"zone": NOBODYS_ZONE}, "command")
        self.recorded("100 130")
        self.piece(RULES, "102 130")
        self.assertEqual(self.told(100, 114)["pieces"][0]["days"],
                         [["2026-03-13", 3], ["2026-03-14", 10]])

    def test_the_answer_counts_the_pieces_that_lose_time(self):
        """A recorded computer is given the number and no title."""
        self.recorded("0 60")
        self.piece(RULES, "0 30")
        self.piece(COUNT, "30 40", "50 60")
        self.piece(PHOTOGRAPHS, "200 230", rests=["0 10"])
        self.assertEqual(self.plan(at(0), at(35))["work"], 2)
        gone = self.gone(0, 35)
        self.assertEqual((gone["work"], len(gone["plan"]["work"]["pieces"])), (2, 3))
        self.now += 60
        answer = self.asks(self.client, at(50), at(60))
        self.assertEqual((sorted(answer), answer["work"]),
                         (sorted(("number", "removed", "recordings", "bytes", "meetings", "notes",
                                  "statements", "downloads", "work", "replies", "titles_left",
                                  "unfinished")), 1))
        self.assertEqual([one["work"] for one in deletion.listed(self.store, "acme")], [1, 2])

    def test_the_log_of_the_server_counts_them_and_has_no_title(self):
        self.recorded("0 10")
        self.sentence(self.piece(RULES, "0 10", was="Rules"), "Wrote the exception.", "0 10")
        with self.assertLogs("jobos.server", "INFO") as logged:
            self.gone(0, 10)
        self.assertIn("0 statements, 0 downloads, 1 pieces of work", logged.output[0])
        for word in (RULES, "Rules", "exception"):
            self.assertNotIn(word, "".join(logged.output))


class WhatIsLeftInTheFiles(DeletionCase):
    LENGTHS = (226, 244, 225, 93, 170, 191, 149, 272, 195, 113, 168, 106, 178, 145, 232, 67, 278,
               103, 179, 150, 200, 273, 100, 284, 237, 112, 191, 94, 197, 130, 180, 62, 143, 222,
               146)
    """The lengths of the sentences of so many pieces of work."""

    ORDER = (5, 4, 7, 33, 29, 18, 15)
    """In which order pieces go, so that SQLite moves rows from page to page."""

    def holding(self, *marks: str) -> list[str]:
        """Which of these texts can be read in the files of the records, whoever opens them."""
        held = b"".join(path.read_bytes() for path in self.data.glob("server.db*"))
        return [mark for mark in marks if mark.encode() in held]

    def test_no_word_of_a_deleted_stretch_is_in_the_file(self):
        """No title, no earlier one and no sentence, in the records and in the log that SQLite
        keeps beside them."""
        self.recorded("0 60")
        rules = self.piece(RULES, "0 10", was="The earlier title")
        self.sentence(rules, "Wrote the exception for damaged goods.", "0 10")
        count = self.piece(COUNT, "10 20", "70 80", was="Shelves of the north")
        self.sentence(count, "Entered the count into the ledger.", "10 20", "70 80")
        self.join(self.piece(PHOTOGRAPHS, "80 90"), count)
        goes = (RULES, "The earlier title", "Wrote the exception", "Shelves of the north",
                "Entered the count")
        stays = (COUNT, PHOTOGRAPHS)
        self.assertEqual(self.holding(*goes, *stays), [*goes, *stays])
        self.gone(0, 15)
        self.assertEqual(self.holding(*goes, *stays), list(stays))

    def test_no_copy_stays_that_sqlite_left_in_the_unused_part_of_a_page(self):
        """As `test_statements_deletion` has it of the statements. The first six removals have
        SQLite move rows from page to page, and what it leaves of the seventh sentence there is
        overwritten by nothing. The time has a fraction, as a clock gives it."""
        self.now += 0.123
        for which, length in enumerate(self.LENGTHS):
            span = f"{10 * which} {10 * which + 5}"
            piece = self.piece(f"Title {which:02}", span)
            self.sentence(piece, f"<{which:02}>".ljust(length, "x"), span)
        for number, which in enumerate(self.ORDER, 1):
            recording = {"client": self.client.id, "name": "v-0.mkv", "start": at(10 * which),
                         "ended": at(10 * which + 5) - 1}
            with self.store.transaction() as db:
                work.take_out(db, "acme", work.gone_with(db, "acme", [recording], self.by))
            self.store.settle()
            self.assertEqual(self.holding(f"<{which:02}>", f"Title {which:02}"), [])
            self.assertEqual(len(self.said()), len(self.LENGTHS) - number)

    def test_no_copy_stays_of_a_name_that_was_taken_back_before(self):
        """No row leads to it any more when the stretch is deleted, and SQLite moved rows here too.
        The recordings are those of a day on which one computer spoke for all of the time."""
        self.now += 0.123
        for which, length in enumerate(self.LENGTHS):
            span = f"{10 * which} {10 * which + 5}"
            piece = self.piece(f"Title {which:02}", span)
            self.sentence(piece, f"<{which:02}>".ljust(length, "x"), span)
        spoken = [[self.client.id, at(0), at(400)]]
        with mock.patch.object(work_cut, "spoken", return_value=spoken):
            for which in self.ORDER:
                work_names.put(self.store, "acme", "person",
                               [(at(10 * which), at(10 * which + 5))], self.by, {}, self.now,
                               "command", again=True)
                self.store.settle()
        self.now += 86400
        self.recorded("390 395")
        self.gone(390, 395)
        self.assertEqual(self.holding(*(mark for which in self.ORDER
                                        for mark in (f"<{which:02}>", f"Title {which:02}"))), [])
        self.assertEqual(len(self.said()), len(self.LENGTHS) - len(self.ORDER))


class TheCommands(CommandCase, DeletionCase):
    def said(self, first: float, last: float) -> list[str]:
        """What `jobos server delete` prints of a stretch, line by line."""
        status, out, err = self.deletes(*self.stretch(at(first), at(last)), "--yes")
        self.assertEqual((status, err), (0, ""))
        return out.splitlines()

    LISTED = "These pieces of work lose time or what was said of it:"

    def stretch(self, first: int, last: int) -> list[str]:
        """By the clock of the job, which is UTC."""
        return ["--from", self.by.written(first, "%Y-%m-%dT%H:%M:%S+00:00"),
                "--to", self.by.written(last, "%Y-%m-%dT%H:%M:%S+00:00")]

    def test_the_plan_says_what_each_piece_loses_and_how_the_hours_are_kept(self):
        self.recorded("0 60")
        rules = self.piece(RULES, "0 45", f"-{DAY} -{DAY - 385}")
        self.sentence(rules, "Wrote the exception.", "0 45")
        lines = self.said(0, 45)
        where = lines.index(self.LISTED)
        self.assertEqual(lines[where + 1:where + 4], [
            f"  {rules}  {RULES}  45 min of Saturday 2026-03-14 and 1 sentence; it keeps its title "
            "and 6 h 25 min",
            f"The title of {rules} was given for time that goes. `jobos server piece set acme "
            f"{rules} --title \"...\"` changes it.",
            "These hours cannot be had back. `jobos server work acme --day 2026-03-14 --csv` "
            "prints them."])
        self.assertTrue(lines[-1].endswith("; 1 piece of work loses 45 min and 1 sentence."),
                        lines[-1])

    def test_several_days_a_piece_that_goes_and_a_sentence_alone(self):
        self.recorded("0 60", f"{DAY} {DAY + 60}")
        self.now += 2 * 86400
        rules = self.piece(RULES, "0 30", f"{DAY} {DAY + 45}", "200 260", rests=["200 210"])
        count = self.piece(COUNT, "30 60")
        photographs = self.piece(PHOTOGRAPHS, "260 270", rests=["55 60"])
        self.sentence(photographs, "Sorted the pictures.", "50 55")
        lines = self.said(0, DAY + 60)
        where = lines.index(self.LISTED)
        self.assertEqual([line.split("  ")[-1].strip() for line in lines[where + 1:where + 4]], [
            "1 h 15 min on 2 days; it keeps its title and 1 h",
            "30 min of Saturday 2026-03-14; nothing is left of it, and its title goes",
            "1 sentence; it keeps its title and 10 min"])
        self.assertEqual(lines[where + 4:where + 6], [
            f"The title of {photographs} was given for time that goes. `jobos server piece set "
            f"acme {photographs} --title \"...\"` changes it.",
            "These hours cannot be had back. `jobos server work acme --from 2026-03-14 --to "
            "2026-03-15 --csv` prints them."])
        self.assertTrue(lines[-1].endswith(
            "; 2 pieces of work lose 1 h 45 min and 1 sentence, and 1 of them is deleted."),
            lines[-1])
        self.assertEqual(self.titles(), {rules: RULES, photographs: PHOTOGRAPHS})
        self.assertNotIn(count, self.titles())

    def test_the_other_forms_of_what_is_printed_afterward(self):
        self.recorded("0 60")
        self.piece(RULES, "0 10")
        self.piece(COUNT, "10 15")
        self.piece(PHOTOGRAPHS, "15 20")
        for piece, span in ((self.piece("Weekly planning", "100 110"), "20 25"),
                            (self.piece("Mail and small requests", "110 120"), "20 25")):
            self.sentence(piece, "Done.", span)
        for first, last, said in ((0, 10, "; 1 piece of work is deleted."),
                                  (10, 20, "; 2 pieces of work are deleted."),
                                  (20, 25, "; 2 sentences about the work are deleted."),
                                  (25, 30, " UTC.")):
            with self.subTest(first=first):
                lines = self.said(first, last)
                self.assertTrue(lines[-1].endswith(said) or said == " UTC.", lines[-1])
                self.assertEqual(sum("1 sentence; it keeps its title and 10 min" in line
                                     for line in lines), 2 if first == 20 else 0)
        self.assertNotIn("work", self.said(30, 35)[-1])

    def test_nothing_is_said_where_no_name_goes(self):
        self.recorded("0 10")
        self.piece(RULES, "20 30")
        self.assertNotIn(self.LISTED, self.said(0, 10))

    def test_titles_that_were_given_for_time_that_goes(self):
        self.recorded("0 10")
        numbers = [self.piece(title, f"{20 + number} {21 + number}", rests=["0 5"])
                   for number, title in enumerate((RULES, COUNT))]
        lines = self.said(0, 10)
        self.assertNotIn(self.LISTED, lines)
        self.assertIn(f"The titles of {numbers[0]}, {numbers[1]} were given for time that goes. "
                      "`jobos server piece set acme NUMBER --title \"...\"` changes one.", lines)

    def test_nothing_in_a_title_drives_the_terminal(self):
        """An agent wrote it."""
        self.recorded("0 10")
        self.piece("It \x1b[31mstarts\x07", "0 10")
        lines = self.said(0, 10)
        self.assertIn("It \\x1b[31mstarts\\x07", lines[lines.index(self.LISTED) + 1])

    def test_the_list_of_the_deletions_counts_them_where_there_were_some(self):
        self.recorded("0 60")
        self.piece(RULES, "0 10")
        self.piece(COUNT, "10 20")
        for first, last in ((0, 20), (20, 25)):
            self.said(first, last)
        self.piece(PHOTOGRAPHS, "30 40")
        self.said(30, 35)
        with self.store.transaction() as db:        # as one from before there were names has it
            db.execute("UPDATE deletions SET work = NULL WHERE number = 2")
        status, out, _ = self.command("deletions", "acme")
        self.assertEqual((status, [line.split(", ", 1)[1:] for line in out.splitlines()[1::2]]),
                         (0, [["1 piece of work"], [], ["2 pieces of work"]]))


class WhatAComputerIsAnswered(DeletionCase):
    """A recorded computer that has some of its own time deleted is told in a number how many titles
    stay that were given for it, and never one of them."""

    def answer(self, first: float, last: float, request: str = "0" * 32) -> dict:
        return self.asks(self.client, at(first), at(last), request)

    def test_it_counts_the_titles_that_stay_and_were_given_for_time_that_goes(self):
        self.recorded("0 60")
        for title, spans, rests in ((RULES, ("0 5", "30 40"), None),
                                    (COUNT, ("5 10",), None),                   # goes whole
                                    (PHOTOGRAPHS, ("10 15", "40 50"), ["40 50"]),
                                    ("Letter to a supplier", ("50 60",), ["15 20", "50 60"])):
            self.piece(title, *spans, rests=rests)
        answer = self.answer(0, 20)
        self.assertEqual((answer["work"], answer["titles_left"]), (3, 2))
        self.assertEqual({type(value) for key, value in answer.items() if key != "removed"}, {int})
        self.assertEqual(sorted(self.titles().values()),
                         [RULES, "Letter to a supplier", PHOTOGRAPHS])

    def test_where_none_stays_nothing_is_said_of_them(self):
        self.recorded("0 20")
        self.piece(COUNT, "0 5")
        self.piece(RULES, "5 15", rests=["10 15"])
        self.assertNotIn("titles_left", self.answer(0, 5))

    def test_a_request_that_is_made_again_is_not_told_it(self):
        """What went shows which titles they were, and that is gone by then."""
        self.recorded("0 20")
        self.piece(RULES, "0 15")
        first, again = (self.answer(0, 5) for _ in range(2))
        self.assertEqual(first, {**again, "titles_left": 1})


class AtARecordedComputer(Deletes):
    def test_it_says_how_many_titles_stay_and_where_they_are_listed(self):
        _, start = ring.parse_name(self.within[0])
        day = time.strftime("%Y-%m-%d", time.localtime(start))
        lists = (f"on the server's computer `jobos server work acme --week {day}` lists the pieces "
                 "of that week.")
        for count, said in (
                (2, f" 2 titles of pieces of work were given for that time and stay: {lists}"),
                (1, f" 1 title of a piece of work was given for that time and stays: {lists}"),
                (0, ""), (None, "")):
            self.server.counts.update(notes=0, titles_left=count)
            self.server.kept[self.within[0]] = start, start + 299
            with self.subTest(count=count):
                status, out, _err = self.delete("--last", "10m")
                self.assertEqual(status, 0)
                self.assertIn(f"; 1 meeting loses the words of that time.{said}\n", out)
        del self.server.counts["titles_left"]                       # as an older server answers
        self.server.kept[self.within[0]] = start, start + 299
        self.assertIn("; 1 meeting loses the words of that time.\n",
                      self.delete("--last", "10m")[1])

    def test_it_says_how_many_pieces_of_work_lost_time(self):
        _, start = ring.parse_name(self.within[0])
        for count, said in ((3, "; 3 pieces of work lose the time of these recordings"),
                            (1, "; 1 piece of work loses the time of these recordings"),
                            (0, ""), (None, "")):
            self.server.counts.update(notes=0, work=count)
            self.server.kept[self.within[0]] = start, start + 299
            with self.subTest(count=count):
                status, out, _err = self.delete("--last", "10m")
                self.assertEqual(status, 0)
                self.assertIn(f"; 1 meeting loses the words of that time{said}.\n", out)


class Older(deletion.Deletions):
    """What deletes in a server from before the work had names: an answer of it says nothing of
    them. Of what it writes down, this has the first statement as it was then, word for word."""

    def by_owner(self, job, body):
        answer = super().by_owner(job, body)
        del answer["work"], answer["plan"]["work"]
        return answer

    def _write_down(self, db, plan, job, first, last, clients, keep_notes, asked_by, request):
        now, counted = self.clock(), plan.counted()
        days = [note["id"] for note in plan.day_notes if note["goes"]]
        db.execute(
            "INSERT INTO deletions (job, clients, first, last, keep_notes, day_notes, asked_by, "
            "request, asked_at, state, removed, recordings, bytes, meetings, notes, statements) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'started', ?, ?, ?, ?, ?, ?)",
            (job, json.dumps(clients) if clients is not None else None, first, last, keep_notes,
             json.dumps(days), asked_by.id if asked_by else None, request, now,
             json.dumps(plan.removed), counted["recordings"], counted["bytes"],
             counted["meetings"], counted["notes"], counted["statements"]))
        raise AssertionError("the entry was taken, and the rest would follow")


class ByAnOlderServer(CommandCase, DeletionCase):
    """A server runs that was started before the work had names, with the code that it loaded, and a
    newer JobOS has brought the records to their new form since."""

    def setUp(self):
        super().setUp()
        self.service.deletions = Older(self.store, self.archive, self.watch, self.state,
                                       clock=self.clock)

    def test_an_older_server_cannot_delete_without_the_names(self):
        self.recorded("0 10")
        self.sentence(self.piece(RULES, "0 10"), "Wrote the exception.", "0 10")
        # It says nothing of the replies either, and that alone would end the deletion.
        with self.store.transaction() as db:
            db.execute("DROP TRIGGER deletions_name_replies")
        before = list(self.store._connection.iterdump())
        for ask in (lambda: self.service.deletions.by_client(self.client, {
                        "id": "0" * 32, "from": at(0), "to": at(10)}),
                    lambda: self.service.deletions.by_owner("acme", {
                        "from": at(0), "to": at(10), "within": {"from": 0, "to": at(60)}})):
            with self.assertRaises(sqlite3.IntegrityError) as refused:
                ask()
            self.assertIn("this deletion does not say what it did with the names of the work",
                          str(refused.exception))
        self.assertEqual(list(self.store._connection.iterdump()), before)
        self.assertEqual(self.file(self.client, self.names(self.client)[0]).stat().st_size, 100)

    def test_the_command_says_that_the_server_is_an_older_one(self):
        self.recorded("0 10")
        status, out, err = self.deletes("--from", "2026-03-14T10:15:00+00:00", "--yes")
        self.assertEqual((status, out), (1, ""))
        self.assertIn("the server that runs was started from an older JobOS", err)


if __name__ == "__main__":
    unittest.main()
