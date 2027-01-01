"""What is told of the time that a computer records now. Its file is closed and sent every five
minutes, so the server has nothing of that time yet. The commands and the agent's tools say that it
comes, and do not say that nothing was recorded."""

import json
import unittest

from jobos.hermes_plugin.words import SAID_ELSEWHERE
from jobos.server import text_search, timeline
from tests.test_hermes_plugin_words import BesideTheServer
from tests.test_hermes_plugin_words_note import ASK, LAST
from tests.test_picture_to_come import report
from tests.test_server_timeline import TimelineCase
from tests.test_text_cli import CommandCase
from tests.test_text_cli import at as moment
from tests.test_work_plugin import Case as WorkCase
from tests.text_search_case import T0
from tests.work_case import at

ROW = "(being recorded now: it shows here within about ten minutes)"
NONE = "(no recording of the screen)"
SOON = "What is recorded now shows here within about ten minutes."
WEDNESDAY = "Nothing was recorded on Wednesday 2026-03-11 so far."
STOPPED = {"recorder": {track: {"state": "stopped"} for track in ("video", "audio")}}


class FromWhenOn(TimelineCase):
    """`timeline.recorded_since`."""

    def setUp(self):
        super().setUp()
        self.store.clock = lambda: self.now
        self.now = T0 + 100.0
        self.paired(T0 - 3600)

    def paired(self, moment):
        with self.store.transaction() as db:
            db.execute("UPDATE clients SET created_at = ?", (float(moment),))

    def reports(self, *said, open_=T0, **more):
        self.store.report(self.one.id, said[0] if said else report(open_=open_, **more))

    def since(self, after=0.0):
        """From when on it is, `after` so many seconds, counted from `T0`."""
        found = timeline.recorded_since(self.store, self.store.client(self.one.id),
                                        self.now + after)
        return None if found is None else found - T0

    def test_a_computer_that_records_does_it_since_its_open_file_began(self):
        self.assertIsNone(self.since(), "it has never reported")
        self.reports()
        self.assertEqual(self.since(), 0)

    def test_it_goes_on_where_the_newest_recording_ends(self):
        self.index(self.one, "v", T0 - 300, ended=T0 - timeline.LATE_SECONDS)
        self.reports()
        self.assertEqual(self.since(), -timeline.LATE_SECONDS)
        # The file that the last report names as open has arrived since then.
        self.now = T0 + 290.0
        self.reports()
        self.index(self.one, "v", T0, ended=T0 + 300)
        self.now = T0 + 310.0
        self.assertEqual(self.since(), 300)

    def test_a_break_before_the_open_file_is_none_of_it(self):
        """As where the computer was off at noon, and nothing waits to be sent."""
        self.index(self.one, "v", T0 - 300, ended=T0 - timeline.LATE_SECONDS - 1)
        self.reports()
        self.assertEqual(self.since(), 0)

    def test_what_waits_to_be_sent_was_recorded_before_the_open_file(self):
        """Every five minutes a file is closed and on its way for some seconds. Each that waits
        has a period at the most, so a longer time without a recording stays one."""
        self.index(self.one, "v", T0 - 900, ended=T0 - 600)
        for waiting, since in ((0, 0), (1, -300), (2, -600), (48, -600), (None, 0), ("2", 0)):
            with self.subTest(waiting=waiting):
                self.reports(waiting=waiting)
                self.assertEqual(self.since(), since)

    def test_nothing_is_from_before_the_pairing(self):
        self.paired(T0 - 20)
        self.reports(waiting=2)
        self.assertEqual(self.since(), -20)

    def test_a_recorder_that_has_no_file_open_yet_records_since_it_said_so(self):
        for said in (report(open_=None), {"recorder": {"capture": {"gate": "recording"}}}):
            self.reports(said)
            self.assertEqual(self.since(after=30), 100)

    def test_a_computer_that_does_not_record_now_has_nothing_of_it(self):
        for said in (report(gate="paused"), report(gate="locked"), report(gate="consent_needed"),
                     STOPPED, {}, None, "recording"):
            with self.subTest(said=said):
                self.reports(said)
                self.assertIsNone(self.since())

    def test_one_that_is_silent_is_off_as_far_as_anybody_knows(self):
        self.reports()
        self.assertEqual(self.since(after=timeline.SILENT_SECONDS), 0)
        self.assertIsNone(self.since(after=timeline.SILENT_SECONDS + 1))

    def test_a_pairing_that_has_ended_records_nothing_for_the_job(self):
        self.reports()
        self.store.revoke(self.one.id)
        self.assertIsNone(self.since())


class TheText(CommandCase):
    """`jobos server activity`, `search` and `text`. The computer is `studio`."""

    def setUp(self):
        super().setUp()
        self.shown(T0, (0, "one"), ended=T0 + 300)
        self.now = T0 + 465.0

    def reports(self, *said, client=None, **more):
        self.store.report((client or self.studio).id, said[0] if said else report(**more))

    def rows(self, *words) -> list[str]:
        """The rows of the text that stand beside the words: from when to when, and what is said."""
        return [row for row in self.printed("activity", "acme", *words) if row.endswith(")")]

    def row(self, begins: int, ends: int, said: str) -> str:
        first, last = (moment(T0 + after, "%H:%M:%S") for after in (begins, ends))
        return f"{first} to {last}  {said}"

    def test_the_last_minutes_of_a_computer_that_records(self):
        self.reports(open_=T0 + 300)
        self.assertEqual(self.rows("--last", "465s"), [self.row(300, 465, ROW)])

    def test_a_break_before_them_is_told_as_before(self):
        self.reports(open_=T0 + 400)
        self.assertEqual(self.rows("--last", "465s"),
                         [self.row(300, 400, NONE), self.row(400, 465, ROW)])

    def test_one_that_is_paused_locked_or_off_is_told_as_before(self):
        for said in (report(open_=None, gate="paused"), report(open_=None, gate="locked"),
                     STOPPED):
            with self.subTest(said=said):
                self.reports(said)
                self.assertEqual(self.rows("--last", "465s"), [self.row(300, 465, NONE)])
        self.reports(open_=T0 + 300)
        self.now += timeline.SILENT_SECONDS + 1
        self.assertEqual(self.rows("--last", "646s"), [self.row(300, 646, NONE)])

    def test_a_stretch_that_ended_before_them_has_nothing_of_them(self):
        self.reports(open_=T0 + 300)
        self.assertEqual(self.rows("--from", moment(T0), "--to", moment(T0 + 300)), [])
        self.assertEqual(self.rows("--from", moment(T0), "--to", moment(T0 + 360)),
                         [self.row(300, 360, ROW)])

    def test_ten_seconds_of_them_have_no_row(self):
        """As right after an agent has asked for the last minutes, which closes the file."""
        self.reports(open_=T0 + 300)
        for self.now, rows in ((T0 + 310.0, []), (T0 + 311.0, [self.row(300, 311, ROW)])):
            self.assertEqual(self.rows("--last", f"{int(self.now) - T0}s"), rows)

    def test_a_question_about_some_seconds_of_them_alone(self):
        self.reports(open_=T0 + 300)
        self.assertEqual(self.printed("activity", "acme", "--last", "5s"), [SOON])
        self.reports(open_=None, gate="paused")
        self.assertEqual(self.printed("activity", "acme", "--last", "5s"),
                         ["Nothing was recorded in that time."])

    def test_a_computer_whose_first_recording_goes_on(self):
        """As in the first five minutes of the first day."""
        self.now = T0 + 400.0
        van = self.paired("van")
        self.now = T0 + 465.0
        self.assertIn("Nothing is recorded of van yet.", self.printed("search", "acme", "zebra"))
        self.assertIn("van     no recording in the last 7 days", self.printed("text", "acme"))
        self.reports(open_=T0 + 430, client=van)
        for words in ((), ("--last", "1h")):
            self.assertIn("What van records now shows here within about ten minutes.",
                          self.printed("search", "acme", "zebra", *words))
        self.assertIn("van     what it records now shows here within about ten minutes",
                      self.printed("text", "acme"))

    def test_an_earlier_pairing_of_the_computer_has_nothing_of_it(self):
        self.store.revoke(self.studio.id)
        again = self.paired("studio")
        self.now += 60
        self.reports(open_=T0 + 470, client=again)
        for asked, coming in (([self.studio.id], None), ([again.id], [[T0 + 470, T0 + 525]]),
                              (None, [[T0 + 470, T0 + 525]])):
            with self.subTest(asked=asked):
                [found] = text_search.reading(self.store, "acme", {}, clients=asked,
                                              now=self.now)["computers"]
                self.assertEqual(found.get("coming"), coming)

    def test_what_has_arrived_is_counted_as_before(self):
        self.recorded(T0 + 300, T0 + 420)
        self.reports(open_=T0 + 420)
        self.assertIn("studio  2 recordings in the last 7 days: 1 read, 1 waiting",
                      self.printed("text", "acme"))
        self.assertNotIn("records now", "".join(self.printed("search", "acme", "zebra")))


class ADay(WorkCase):
    """`jobos server work` and `jobos_work`, a few minutes after midnight and at any other time."""

    def reports(self, moment: str, opened: str, **more):
        """Have the computer report at this moment that its file of `opened` is open."""
        now, self.now = self.now, float(at(moment))
        self.store.report(self.desk.id, report(open_=at(opened), **more))
        self.now = now

    def begun(self, **more) -> tuple[str, str]:
        """What the command and the tool say at 00:02:47 of the next day."""
        self.now = at("24:00") + 167.0
        self.reports("24:02", "24:00:02", **more)
        return self.rows()[0], self.work()["note"]

    def test_a_day_that_has_just_begun(self):
        self.assertEqual(self.begun(), (f"Nothing of Wednesday 2026-03-11 is here yet. {SOON}",
                                        f"Nothing of 2026-03-11 is here yet. {SOON}"))

    def test_the_computer_is_paused_or_locked(self):
        for gate in ("paused", "locked"):
            self.assertEqual(self.begun(gate=gate),
                             (WEDNESDAY, "Nothing was recorded on 2026-03-11 so far."))

    def test_the_computer_has_been_off_since_the_evening(self):
        self.reports("18:29", "18:25")
        self.now = at("24:00") + 167.0
        self.assertEqual(self.rows()[0], WEDNESDAY)
        self.assertEqual(self.work()["note"], "Nothing was recorded on 2026-03-11 so far.")

    def test_a_day_whose_recordings_were_deleted(self):
        self.reports("18:29", "18:25")
        self.delete(at("08:00"), at("18:00"))
        gone = ": what was recorded was deleted."
        self.assertEqual(self.rows()[0], f"Nothing is left of Tuesday 2026-03-10{gone} {SOON}")
        self.assertEqual(self.work()["note"], f"Nothing is left of 2026-03-10{gone} {SOON}")

    def test_a_week_that_has_just_begun(self):
        self.now = at("24:00") + 5 * 86400 + 167.0
        week = "from Monday 2026-03-16 to Monday 2026-03-16"
        self.assertEqual(self.rows("--week")[0], f"No recorded time {week}.")
        self.assertEqual(self.work(days=2)["note"],
                         "Nothing was recorded from 2026-03-15 to 2026-03-16.")
        self.store.report(self.desk.id, report(open_=int(self.now) - 160))
        self.assertEqual(self.rows("--week")[0], f"Nothing {week} is here yet. {SOON}")
        self.assertEqual(self.work(days=2)["note"],
                         f"Nothing from 2026-03-15 to 2026-03-16 is here yet. {SOON}")
        self.assertEqual(self.rows("--from", "2026-03-14", "--to", "2026-03-15")[0],
                         "No recorded time from Saturday 2026-03-14 to Sunday 2026-03-15.")

    def test_an_earlier_day_has_nothing_of_it(self):
        self.now += 7 * 86400
        self.store.report(self.desk.id, report(open_=int(self.now) - 60))
        self.assertEqual(self.rows("--day", "2026-03-14")[0],
                         "Nothing was recorded on Saturday 2026-03-14.")
        self.assertEqual(self.work(day="2026-03-14")["note"], "Nothing was recorded on 2026-03-14.")

    def test_the_answer_for_a_program_has_the_time_from_which_on_it_is(self):
        self.begun()
        [computer] = json.loads(self.printed("--json"))["reading"]["computers"]
        self.assertEqual(computer["coming"], [[at("24:00:02"), at("24:00") + 167]])
        self.now += 86400
        [computer] = json.loads(self.printed("--json"))["reading"]["computers"]
        self.assertNotIn("coming", computer)


class TheAgent(BesideTheServer):
    """`jobos_activity`, `jobos_search` and `jobos_screen` in the first minutes of a computer."""

    def test_no_picture_is_there_yet(self):
        other = self.paired("van")
        for gate, note in (("locked", "Nothing was recorded in the last 2 days. Give `at` for an "
                                      "older moment; jobos_timeline says when there are "
                                      "recordings."),
                           ("recording", f"No picture is here yet. {SOON}")):
            self.store.report(self.studio.id, report(open_=T0 + 7000, gate=gate))
            for named in ({}, {"computer": "studio"}):
                with self.subTest(gate=gate, named=named):
                    self.assertEqual(self.tool("jobos_screen", **named),
                                     {"recorded": False, "note": note})
        note = self.tool("jobos_screen", computer=other.name)["note"]
        self.assertIn("Nothing was recorded", note, "the other one records, and this one does not")

    def test_no_note_says_that_nothing_is_recorded(self):
        for gate, first, row in (("locked", "No screen is recorded in what was asked for.\n", NONE),
                                 ("recording", "", ROW)):
            self.store.report(self.studio.id, report(open_=T0 + 7000, gate=gate))
            with self.subTest(gate=gate):
                answer = self.tool("jobos_activity", **{"from": moment(T0 + 7000)})
                self.assertEqual(answer["note"], first + LAST)
                self.assertTrue(answer["text"].endswith(row), answer["text"])
                found = self.tool("jobos_search", words="zebra", **{"from": moment(T0 + 7000)})
                self.assertEqual(found["note"], f"{SAID_ELSEWHERE}\n{first}{LAST} {ASK}")


if __name__ == "__main__":
    unittest.main()
