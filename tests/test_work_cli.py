"""`jobos server work` (`jobos.server.work_cli`): what it prints of a day for a person, in each
state in which a day can be, and that `--json` prints the day for a program."""

import contextlib
import io
import json
import unittest
from datetime import timedelta
from unittest import mock

from jobos import cli, files, paths, ring
from jobos.client import leave_out
from jobos.client.recorder import gnome_extension
from jobos.server import present, text_engines, text_search, work_cli
from tests import documents, work_case
from tests.text_search_case import ENGINE, SIZE, line
from tests.work_case import DESK, MEETING, NOW, at

CLOCK = "Times are acme's clock, Region/City."

TUESDAY = """\
Tuesday 2026-03-10, acme: 6 h 19 min without a name.

  09:02 to 10:09 (59 min)  booking-rules.md - Editor
  10:09 to 10:25           Pull request 118: Exception for damaged goods - Browser
  10:25 to 11:00           a meeting: Weekly planning
  11:00 to 11:40           booking-rules.md - Editor
  12:25 to 13:20           north-shelves.csv - Table
  13:20 to 13:45           Photographs of the shelves - Files
  13:45 to 13:54           Mail - user@example.com
  14:10 to 15:05           booking-rules.md - Editor
  15:05 to 15:48           user@testserver: ~ - Terminal
  15:48 to 16:12           nightly-import.log - Terminal
  16:12 to 16:30           Re: Delivery note of Tuesday - Mail

Nobody has named this day yet.
Not counted: 13:54 to 14:10, nothing changed on the screen
Not recorded: 09:48 to 09:56, 11:40 to 12:25
Times are acme's clock, Region/City.
"""

BY_THE_WINDOWS = """\
  09:02 to 10:09 (59 min)  booking-rules.md, Editor, 29 min
  10:09 to 10:25           Pull request 118: Exception for damaged goods, Browser, 8 min
  10:25 to 11:00           a meeting: Weekly planning
  11:00 to 11:40           booking-rules.md, Editor, 20 min
  12:25 to 13:20           north-shelves.csv, Table, 37 min
  13:20 to 13:45           Photographs of the shelves, Files, 13 min
  13:45 to 13:54           Mail - user@example.com, Mail, 9 min
  14:10 to 15:05           booking-rules.md, Editor, 20 min
  15:05 to 15:48           user@testserver: ~, Terminal, 22 min
  15:48 to 16:12           nightly-import.log, Terminal, 12 min
  16:12 to 16:30           Re: Delivery note of Tuesday, Mail, 6 min
""".splitlines()
"""The stretches of the Tuesday where the log of the windows was kept."""


class CommandCase(work_case.Case):
    """The command beside a server that has the records open."""

    def command(self, *words) -> tuple[int, str, str]:
        """Run a command of `jobos server` at the moment `now`: its status, what it printed, and
        what it printed as an error."""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(work_cli.time, "time", lambda: self.now), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                status = cli.main(["server", *words])
            except SystemExit as error:
                status = error.code
        return status, out.getvalue(), err.getvalue()

    def printed(self, *words) -> str:
        status, out, err = self.command("work", "acme", *words)
        self.assertEqual((status, err), (0, ""))
        return out

    def rows(self, *words) -> list[str]:
        return self.printed(*words).splitlines()

    def in_the_guide(self, *words) -> None:
        """An example of the guide is what the command prints now, to the letter."""
        self.assertIn(f"```\n{self.printed(*words)}```\n", documents.read("docs/work.md"))

    def refused(self, *words) -> str:
        """What a refusal prints: one line."""
        status, out, err = self.command("work", *words)
        self.assertEqual((status, out), (1, ""))
        self.assertTrue(err.startswith("jobos: ") and err.count("\n") == 1, err)
        return err.removeprefix("jobos: ").strip()

    def forget(self, track: str, first: str, last: str) -> None:
        """Have the server never have read these recordings of a screen, or heard those of the
        sound."""
        table = "screen_text" if track == "v" else "heard"
        with self.store.transaction() as db:
            db.execute(f"DELETE FROM {table} WHERE (client, name) IN (SELECT client, name FROM "
                       "segments WHERE track = ? AND start >= ? AND start < ?)",
                       (track, at(first), at(last)))


class ADay(CommandCase):
    def test_the_invented_tuesday(self):
        self.assertEqual(self.printed("--day", "2026-03-10"), TUESDAY)

    def test_without_a_day_it_is_today(self):
        self.assertEqual(self.printed(), TUESDAY)
        self.now = at("24:00") + 3600.0
        self.assertEqual(self.rows()[0], "Nothing was recorded on Wednesday 2026-03-11 so far.")

    def test_a_day_of_which_nothing_was_recorded(self):
        self.now += 7 * 86400
        self.assertEqual(self.printed("--day", "2026-03-14"),
                         f"Nothing was recorded on Saturday 2026-03-14.\n{CLOCK}\n")

    def test_a_day_that_was_deleted(self):
        self.delete(at("08:00"), at("18:00"))
        self.assertEqual(self.printed(), "Nothing is left of Tuesday 2026-03-10: what was recorded "
                                         f"was deleted.\n{CLOCK}\n")

    def test_a_part_that_was_deleted(self):
        self.delete(at("12:40"), at("13:05"))
        rows = self.rows()
        self.assertIn("Deleted: 12:40 to 13:05", rows)
        self.assertIn("  12:25 to 12:40           north-shelves.csv - Table", rows)
        self.assertEqual(rows[0], "Tuesday 2026-03-10, acme: 5 h 54 min without a name.")

    def test_time_that_is_not_read_yet_stands_by_itself_and_counts_whole(self):
        self.forget("v", "15:50", "16:30")
        rows = self.rows()
        self.assertIn("  15:50 to 16:30           recorded, not read yet", rows)
        self.assertIn("Counts whole, because not all of its words are read: 15:50 to 16:30", rows)
        self.assertFalse([row for row in rows if row.startswith("The words on the screen")],
                         "the server reads them, and nothing is to be done")
        self.now += text_search.back_days({}) * 86400
        self.assertIn("  15:50 to 16:30           recorded, not read",
                      self.rows("--day", "2026-03-10"), "nobody will read it any more")

    def test_a_computer_that_the_settings_leave_out_is_not_read_later_either(self):
        self.forget("v", "15:50", "16:30")
        dirs = paths.prepare(paths.dirs())
        files.write_json(dirs.config / "server.json", {"screen_text": {"skip_computers": ["desk"]}})
        self.assertIn("  15:50 to 16:30           recorded, not read", self.rows())

    def test_time_that_could_not_be_read(self):
        self.forget("v", "15:50", "16:30")
        for begun in self.store.segments("acme", at("15:50"), at("16:30"), track="v"):
            for _ in range(2):
                self.store.screen_text.write(begun, ENGINE, failure="It cannot be opened.")
        self.assertIn("  15:50 to 16:30           could not be read", self.rows())

    def test_a_short_time_that_is_not_read_needs_no_word_about_standing_still(self):
        self.forget("v", "16:25", "16:30")
        rows = self.rows()
        self.assertFalse([row for row in rows if row.startswith("Counts whole")], rows)

    def test_where_other_windows_came_it_is_known_that_somebody_was_there(self):
        """Another window comes every other minute, but for the break from 13:54 to 14:10."""
        self.log_windows()
        self.forget("v", "09:00", "11:40")
        rows = self.rows()
        self.assertFalse([row for row in rows if row.startswith("Counts whole")], rows)
        self.forget("v", "13:20", "15:05")
        [row] = [row for row in self.rows() if row.startswith("Counts whole")]
        self.assertNotIn("09:02", row)

    def test_nothing_reads_the_words(self):
        """There are the recordings and the meeting to go by."""
        self.forget("v", "09:00", "16:30")
        self.there = False
        self.assertEqual(self.rows(), [
            "Tuesday 2026-03-10, acme: 6 h 35 min without a name.", "",
            "  09:02 to 10:25 (1 h 15 min)  recorded, not read",
            "  10:25 to 11:00               a meeting: Weekly planning",
            "  11:00 to 11:40               recorded, not read",
            "  12:25 to 16:30               recorded, not read", "",
            "Nobody has named this day yet.",
            "Counts whole, because not all of its words are read: 09:02 to 10:25, 11:00 to 11:40, "
            "12:25 to 16:30",
            "Not recorded: 09:48 to 09:56, 11:40 to 12:25",
            *text_engines.standing({}, None, self.by).splitlines(), CLOCK])

    def test_with_the_log_of_the_windows_each_says_what_was_in_front(self):
        self.log_windows()
        self.assertEqual(self.rows()[2:13], BY_THE_WINDOWS)
        self.in_the_guide()

    def test_time_in_which_nobody_touched_the_computer_has_a_reason_of_its_own(self):
        """The words on the screen changed all the time from 15:05 to 16:12."""
        self.log_windows(untouched="13:50-13:58 15:05-15:40")
        rows = self.rows()
        self.assertEqual([row for row in rows if row.startswith("Not ")], [
            "Not counted: 15:05 to 15:40, nobody touched the computer",
            "Not counted: 13:54 to 14:10, nothing changed on the screen",
            "Not recorded: 09:48 to 09:56, 11:40 to 12:25"])
        self.assertEqual(rows[0], "Tuesday 2026-03-10, acme: 5 h 44 min without a name.")

    def test_where_nothing_reads_the_words_the_windows_make_the_day(self):
        """It has the same parts as with every word, but for the break after the mail: nobody can
        say whether somebody sat before that window until 14:10."""
        self.forget("v", "09:00", "16:30")
        self.there = False
        self.log_windows()
        mail = "Mail - user@example.com, Mail, 25 min"
        self.assertEqual(self.rows(), [
            "Tuesday 2026-03-10, acme: 6 h 35 min without a name.", "",
            *BY_THE_WINDOWS[:6], f"  13:45 to 14:10           {mail}", *BY_THE_WINDOWS[7:], "",
            "Nobody has named this day yet.",
            "Counts whole, because not all of its words are read: 13:45 to 14:10",
            "Not recorded: 09:48 to 09:56, 11:40 to 12:25",
            *text_engines.standing({}, None, self.by).splitlines(), CLOCK])
        self.log_windows(left_out=("order",))
        [row] = [row for row in self.rows() if row.startswith("  13:45")]
        self.assertEqual(row, "  13:45 to 14:10           something that is not recorded could be "
                              "seen")
        self.assertFalse([row for row in self.rows() if "example.com" in row])

    def test_that_nothing_reads_is_said_where_something_is_not_read(self):
        """The recognizer can be gone since the words of this day were read. A meeting that waits
        for its transcript is nothing that a screen shows."""
        self.there = False
        self.assertEqual(self.printed(), TUESDAY)
        self.forget("a", "10:00", "11:30")
        with self.store.transaction() as db:
            db.execute("UPDATE meetings SET state = 'waiting'")
        self.assertFalse([row for row in self.rows() if "text recognition" in row])
        self.forget("v", "16:25", "16:30")
        self.assertTrue([row for row in self.rows() if "text recognition" in row])

    def test_what_is_too_short_is_counted_in_one_line(self):
        """Seven minutes in three places, each of them alone."""
        self.only_until("11:40", ("12:25", "12:28"), ("13:00", "13:01"), ("14:00", "14:03"))
        rows = self.rows()
        self.assertIn("  7 min in 3 places of less than 5 minutes", rows)
        self.assertEqual(rows[0], "Tuesday 2026-03-10, acme: 2 h 37 min without a name.")

    def test_one_place_is_one(self):
        self.only_until("11:40", ("12:00", "12:02"))
        self.assertIn("  2 min in 1 place of less than 5 minutes", self.rows())

    def only_until(self, end: str, *times: tuple[str, str]) -> None:
        """Have the screen recorded until a time of the day and then for these times alone."""
        with self.store.transaction() as db:
            db.execute("DELETE FROM segments WHERE start >= ?", (at(end),))
        for first, last in times:
            self.store.record_segment(DESK, "acme", ring.segment_name("v", at(first)), "v",
                                      at(first), 10, f"{at(first):064x}", at(last) - 1)


class AMeeting(CommandCase):
    def test_without_words_its_length_is_about_so_long(self):
        self.forget("a", "10:00", "11:30")
        self.store.notes.remove("acme", self.store.notes.listed("acme")[0][0]["id"])
        with self.store.transaction() as db:
            db.execute("UPDATE meetings SET state = 'waiting'")
        rows = self.rows()
        self.assertIn(f"  10:25 to 11:00 (about 35 min)  a meeting, {MEETING}", rows)
        self.assertFalse([row for row in rows if row.startswith("Counts whole")],
                         "it counts because of what was heard")

    def test_one_without_a_record_has_its_identifier(self):
        self.store.notes.remove("acme", self.store.notes.listed("acme")[0][0]["id"])
        self.assertIn(f"  10:25 to 11:00           a meeting, {MEETING}", self.rows())


class Printed(CommandCase):
    def test_nothing_in_the_title_of_a_window_drives_the_terminal(self):
        self.forget("v", "16:10", "16:30")
        for number, begun in enumerate(self.store.segments("acme", at("16:10"), at("16:30"),
                                                           track="v")):
            shown = [line("Orders\x1b[2J of today", top=20), line(f"{'abcd'[number]} row " * 5)]
            self.store.screen_text.write(begun, ENGINE, size=SIZE, chosen=[[0, 0, 300000, 1]],
                                         read=[[0, shown]])
        self.assertTrue(any(row.endswith("  Orders\\x1b[2J of today") for row in self.rows()))

    def test_nothing_in_the_title_of_a_meeting_does(self):
        [row] = self.store._connection.execute(
            "SELECT id FROM notes WHERE meeting = ?", (MEETING,)).fetchall()
        with self.store.transaction() as db:
            db.execute("UPDATE notes SET title = ? WHERE id = ?",
                       ("Weekly\x1b[2J\nplanning", row["id"]))
        self.assertIn("  10:25 to 11:00           a meeting: Weekly\\x1b[2J planning", self.rows())

    def test_a_job_without_a_time_zone_says_no_clock(self):
        with self.store.transaction() as db:
            db.execute("DELETE FROM job_settings")
        self.assertNotIn("Times are", self.printed("--day", "2026-03-10"))

    def test_it_changes_nothing(self):
        before = (self.data / "server.db").read_bytes()
        self.printed()
        self.printed("--json")
        self.assertEqual((self.data / "server.db").read_bytes(), before)


class TwoComputers(CommandCase):
    SECOND = True

    def test_each_stretch_has_the_names_of_those_that_speak_for_it(self):
        rows = self.rows()
        self.assertEqual(rows[0], "Tuesday 2026-03-10, acme: 6 h 19 min without a name.",
                         "a minute that both recorded counts once")
        self.assertIn("  15:05 to 15:48           desk, rack  testserver - Console", rows)
        self.assertIn("  15:48 to 16:12           desk        nightly-import.log - Terminal", rows)


class BeforeTheWindowsAreTold(CommandCase):
    """This computer is `desk`, on a GNOME that runs JobOS's extension from the next login on."""

    SAYS = ("GNOME tells JobOS which window is in front from your next login on. Until then a time "
            "without a name has a line of its screen here.")

    def setUp(self):
        super().setUp()
        self.here, self.state = DESK, mock.Mock(return_value="waits")
        for holder, name, put in ((present, "own", lambda *_: self.here),
                                  (leave_out, "SYSTEM", "linux"),
                                  (gnome_extension, "state", self.state)):
            self.enterContext(mock.patch.object(holder, name, put))

    def test_a_day_says_once_when_the_names_of_the_windows_come(self):
        self.assertEqual(self.rows().count(self.SAYS), 1)
        self.assertEqual(json.loads(self.printed("--json"))["windows"], self.SAYS)

    def test_nothing_is_said_where_they_do_not_come_by_that(self):
        for state in ("runs", "missing", "off", "all off", "fails", "", OSError("no settings")):
            with self.subTest(state):
                self.state.side_effect = [state]
                self.assertNotIn(self.SAYS, self.printed())
        self.state.side_effect = None
        with mock.patch.object(leave_out, "SYSTEM", "mac"):
            self.assertNotIn("windows", json.loads(self.printed("--json")))

    def test_gnome_is_asked_about_a_time_of_this_computer_without_its_windows_alone(self):
        self.state.reset_mock()
        for here in (None, "c_000000000000"):
            with self.subTest(here):
                self.here = here
                self.assertNotIn(self.SAYS, self.printed())
        self.here = DESK
        self.log_windows()
        self.assertNotIn(self.SAYS, self.printed())
        self.assertEqual(self.state.call_count, 0)

    def test_it_takes_a_time_that_has_a_line_of_its_screen(self):
        """A meeting has the title of its record, and what was not read has no line."""
        one = {"head": "Mail", "meeting": None, "clients": [DESK], "from": at("09:00"),
               "to": at("09:30")}
        for change, said in (({}, self.SAYS), ({"head": None}, None), ({"meeting": MEETING}, None),
                             ({"clients": ["c_000000000000"]}, None)):
            with self.subTest(change):
                self.assertEqual(present.windows_later(self.store, paths.dirs(), "acme",
                                                       [{**one, **change}]), said)


class ForAProgram(CommandCase):
    def test_the_day_as_the_request_answers_it(self):
        answer = json.loads(self.printed("--json"))
        first, last = self.by.day(work_case.DAY)
        self.assertEqual({key: answer[key] for key in answer if key != "unnamed"}, {
            "day": "2026-03-10", "from": first, "to": last, "until": NOW,
            "sums": {"work": 0, "no_work": 0, "unnamed": 379, "out": 0},
            "pieces": [], "out": [], "small": [],
            "aside": [[at("11:40"), at("12:25"), "not_recorded", DESK],
                      [at("13:54"), at("14:10"), "still", DESK]],
            "known": [], "open": [], "naming": False,
            "reading": json.loads(json.dumps(
                text_search.reading(self.store, "acme", {}, first, last)))})
        self.assertEqual(answer["unnamed"], [
            {**stretch, "left": False, "head": head or "Weekly planning", "rows": []}
            for stretch, head in zip(work_case.cut()["stretches"], work_case.heads())])

    def test_a_day_that_is_over_is_known_to_its_end(self):
        self.now += 7 * 86400
        answer = json.loads(self.printed("--day", "2026-03-10", "--json"))
        self.assertEqual((answer["until"], answer["to"]), (at("24:00"), at("24:00")))


class Refused(CommandCase):
    def test_what_is_no_day(self):
        self.assertEqual(self.refused("acme", "--day", "tomorrow"),
                         "not a day: tomorrow (try 2026-03-09)")
        self.assertEqual(self.refused("acme", "--day", "2026-03-11"), "2026-03-11 is still to come")

    def test_a_job_that_is_not_there(self):
        self.assertIn("globex", self.refused("globex"))

    def test_day_after_day_it_is_asked_for_by_the_clock_of_the_job(self):
        """It is Wednesday there already, while it is Tuesday in UTC."""
        self.now = float(at("24:00") + 60)
        self.assertEqual(self.refused("acme", "--day", str(work_case.DAY + timedelta(days=2))),
                         "2026-03-12 is still to come")
        self.assertEqual(self.rows()[0], "Nothing was recorded on Wednesday 2026-03-11 so far.")


if __name__ == "__main__":
    unittest.main()
