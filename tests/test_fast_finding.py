"""A meeting is looked for while it goes on: when a period of a computer is over and whether it has
sound before and after that, when a run of such periods is over, and what the records hold of one
that may still be going on.

The clock stands where a test sets it, and the measurements are made up. A silent period holds
`QUIET` bytes on the side that a computer plays, so a whole one has sound above `ASKED`. What was
there before for periods that are long over is held by `tests/test_server_meetings.py`.
"""

import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos import ring
from jobos.server import meetings, transcribe
from jobos.server import store as store_module
from jobos.server.store import Store
from tests import care_records_case
from tests.documents import flat
from tests.test_server_arrivals import SCHEMA_2
from tests.test_server_meetings import LOUD, QUIET, T0, P, PassCase, quiet_hours, row
from tests.test_server_store import SCHEMA_1

ASKED = 270_000
"""Six times the 45,000 bytes of a silent period: a whole period that holds more has sound."""

TALK = 120_000
"""What forty seconds of talk leave in a file of a hundred seconds: more than six times what silence
of that length holds, and less than a whole period is asked for."""


def files(period, *given):
    """The measurements of the sound files of a period. Each is given as the second of the period at
    which it begins, its length and the bytes of its far side: None for a file that could not be
    measured, whose length is not known then either."""
    return [row(period, far=far, near=None if far is None else QUIET, late=begins,
                seconds=None if far is None else seconds) for begins, seconds, far in given]


class OnePeriod(unittest.TestCase):
    """Whether a period has sound, by its files and by the moment at which that is asked."""

    PERIOD = 8
    END = T0 + 9 * P

    def sounds(self, *given, at=0):
        """Whether the period has sound `at` seconds after its end, with these files of it. The
        forty minutes before it were silent."""
        rows = quiet_hours(periods=self.PERIOD) + files(self.PERIOD, *given)
        found = meetings.sounding(rows, self.END + at)
        self.assertIn(found, ([], [T0 // P + self.PERIOD]))
        return bool(found)

    def test_the_two_bounds_of_a_period_that_is_over(self):
        self.assertEqual((ring.LATE_SECONDS, meetings.DELIVERY), (10, 120))

    def test_a_short_file_with_talk_does_not_list_a_meeting_that_the_rest_of_its_period_takes_back(
            self):
        talk, rest = (0, 100.0, TALK), (100, 200.0, 30_000)
        self.assertGreater(TALK, ASKED * 100 / 300, "above what is asked of its own length")
        self.assertFalse(self.sounds(talk, at=-190))
        self.assertFalse(self.sounds(talk, rest, at=5))

    def test_twenty_seconds_of_silence_do_not_take_the_sound_from_a_period_that_had_it(self):
        """Files that follow each other overlap, so the lengths of a period's files can come to
        more than its five minutes."""
        first, silence = (0, 285.0, ASKED + 1), (285, 20.0, 3_000)
        self.assertTrue(self.sounds(first, at=-10))
        self.assertTrue(self.sounds(first, silence, at=8))
        self.assertLess(ASKED + 1 + 3_000, ASKED * 305 / 300, "too few for 305 seconds")

    def test_the_file_that_closes_a_run_is_judged_as_the_whole_period_that_it_is(self):
        """It reaches the end of its period to within ten seconds, so nothing more of the period is
        awaited, and its own length says what silence would have held."""
        self.assertTrue(self.sounds((0, 295.0, 268_000), at=2))
        self.assertTrue(self.sounds((0, 295.0, 265_501), at=2))
        self.assertFalse(self.sounds((0, 295.0, 265_500), at=2))

    def test_the_sound_of_a_period_reaches_its_end_to_within_ten_seconds_and_no_less(self):
        """From the second in the name of its file on. What the file holds would be enough for a
        period that is over, and is too little for one that goes on."""
        for begins, seconds, over in ((0, 290.0, True), (0, 289.9, False), (7, 283.0, True),
                                      (7, 282.9, False), (200, 90.0, True), (200, 89.9, False)):
            with self.subTest(begins=begins, seconds=seconds):
                holds = round(ASKED * seconds / 300) + 100
                self.assertEqual(self.sounds((begins, seconds, holds), at=5), over)

    def test_a_period_is_over_two_minutes_after_its_end_whatever_arrived_of_it(self):
        for at, over in ((-200, False), (0, False), (119.9, False), (120, True), (9999, True)):
            with self.subTest(at=at):
                self.assertEqual(self.sounds((0, 100.0, TALK), at=at), over)

    def test_the_sound_of_a_period_reaches_as_far_as_the_furthest_of_its_files(self):
        """A second file lies within the first, as where a recorder was started beside one."""
        self.assertTrue(self.sounds((0, 295.0, 262_000), (100, 1.0, 6_000), at=2))

    def test_a_file_that_cannot_be_measured_leaves_its_period_to_the_clock(self):
        """The file after the talk brings the period to its end, but nobody can say how far."""
        talk, damaged = (0, 100.0, TALK), (100, 200.0, None)
        for at, sound in ((5, False), (119, False), (120, True)):
            with self.subTest(at=at):
                self.assertEqual(self.sounds(talk, damaged, at=at), sound)
        self.assertTrue(self.sounds((0, 100.0, None), (100, 195.0, 180_000), at=5),
                        "the file that was measured reaches the end")

    def test_without_a_floor_a_period_that_goes_on_has_no_sound_either(self):
        for at in (-10, 500):
            self.assertEqual(meetings.sounding(files(8, (0, 200.0, LOUD)), self.END + at), [])


class WhatIsHeldBack(unittest.TestCase):
    """From where on the measurements do not count as taken into account."""

    def hold(self, now, *given):
        return meetings.found(quiet_hours(periods=8) + list(given), T0 + now)[1]

    def test_the_first_period_that_is_not_over_is_judged_again(self):
        short, unknown, whole = (files(8, given) for given in (
            (30, 100.0, TALK), (30, 100.0, None), (0, 296.0, QUIET)))
        later = files(9, (0, 40.0, 5_000))
        for given, now, hold in ((short, 9 * P + 119, 8 * P), (unknown, 9 * P + 119, 8 * P),
                                 (unknown, 9 * P + 120, None), (whole, 9 * P - 3, None),
                                 (whole + later, 9 * P + 60, 9 * P),
                                 (short + later, 9 * P + 60, 8 * P),
                                 (whole + later, 10 * P + 120, None)):
            with self.subTest(now=now, files=len(given)):
                self.assertEqual(self.hold(now, *given), hold if hold is None else T0 + hold)


class WhatThePageIsTold(PassCase):
    def test_a_file_has_the_word_that_the_pass_has_for_its_period_at_that_moment(self):
        self.hours(self.one, periods=8)
        self.segment(self.one, 8, far=TALK, seconds=100.0)
        for after, word, sound in ((-150, "quiet", []), (119, "quiet", []),
                                   (120, "speech", [T0 // P + 8])):
            with self.subTest(after=after):
                self.now = T0 + 9 * P + after
                self.watch.once()
                spans = meetings.heard(self.store, "acme", T0, T0 + 9 * P)[self.one.id]
                self.assertEqual(spans[-1][2], word)
                self.assertEqual(meetings.sounding(self.store.sound(self.one.id, 0), self.now),
                                 sound)


class Going(PassCase):
    """A computer that was silent for forty minutes. Its files arrive as a test has them, and the
    pass looks at the moment that the test says."""

    def setUp(self):
        super().setUp()
        self.hours(self.one, periods=8)
        self.at(8, 13)

    def at(self, period, seconds=0):
        """One look of the pass, so many seconds after the start of a period. What it did."""
        self.now = T0 + period * P + seconds
        return self.watch.once()

    def every(self):
        """The meetings of the job as the records hold them, those that may still be going on among
        them."""
        return self.store.meetings("acme", open=True)

    def stands(self):
        """Each of them in periods from T0: its start, its end and whether it may be going on."""
        return [((one["start"] - T0) // P, (one["end"] - T0) // P, bool(one["open"]))
                for one in self.every()]


class TheMark(Going):
    """A meeting stands in the records from its first period on, marked as open until the two
    periods after its last one with sound are over."""

    def test_a_run_is_listed_with_its_first_period_and_marked_as_open(self):
        self.segment(self.one, 8, far=LOUD)
        done = self.at(9, 13)
        [meeting] = self.every()
        self.assertEqual(self.stands(), [(7, 10, True)])
        self.assertEqual((meeting["state"], meeting["over_at"]), ("waiting", None))
        self.assertEqual(done, {"measured": 1, "added": [meeting["id"]], "changed": [],
                                "removed": []})

    def test_a_run_is_listed_within_its_first_period_where_a_file_was_closed_early(self):
        self.segment(self.one, 8, far=ASKED + 1, seconds=120.0)
        self.at(8, 130)
        self.assertEqual(self.stands(), [(7, 10, True)])

    def test_talk_that_the_rest_of_its_period_takes_back_is_at_no_moment_a_meeting(self):
        self.segment(self.one, 8, far=TALK, seconds=100.0)
        done = [self.at(8, seconds) for seconds in (105, 165, 225, 285)]
        self.segment(self.one, 8, far=30_000, seconds=200.0, late=100)
        done += [self.at(9, seconds) for seconds in (13, 119, 120, 180)]
        self.assertEqual([one["added"] + one["removed"] for one in done], [[]] * 8)
        self.assertEqual(self.every(), [])

    def test_the_short_last_file_of_a_stopped_recorder_is_judged_for_good_by_the_clock(self):
        """Nothing arrives after it, so only the rounds of the pass can come back to it."""
        self.segment(self.one, 8, far=TALK, seconds=100.0)
        self.at(8, 113)
        self.at(9, 119)
        self.assertEqual(self.every(), [])
        self.assertEqual(self.at(9, 120)["measured"], 0)
        self.assertEqual(self.stands(), [(7, 10, True)])
        self.at(11, 119)
        self.assertEqual(self.stands(), [(7, 10, True)])
        self.at(11, 120)
        self.assertEqual(self.stands(), [(7, 10, False)])
        self.assertEqual(self.store.sound_clients(), [], "and nothing is left to look at again")

    def test_the_mark_stays_until_both_periods_after_the_last_sound_are_over(self):
        self.segment(self.one, 8, far=LOUD)
        self.at(9, 13)
        self.segment(self.one, 9)
        self.at(10, 13)
        self.assertEqual(self.stands(), [(7, 10, True)], "one of the two is over")
        self.segment(self.one, 10, far=15_000, seconds=100.0)
        self.at(10, 113)
        self.assertEqual(self.stands(), [(7, 10, True)], "of the second a part is there")
        self.segment(self.one, 10, far=30_000, seconds=200.0, late=100)
        self.at(11, 13)
        self.assertEqual(self.stands(), [(7, 10, False)])
        self.assertEqual(self.every()[0]["over_at"], T0 + 11 * P + 13)
        self.segment(self.one, 11)
        self.at(12, 13)
        self.assertEqual(self.every()[0]["over_at"], T0 + 11 * P + 13, "a later look moves nothing")

    def test_the_first_of_the_two_periods_can_be_the_one_that_is_awaited(self):
        """Its file is late, and that of the second is there."""
        self.segment(self.one, 8, far=LOUD)
        self.at(9, 13)
        self.segment(self.one, 10)
        self.now = T0 + 10 * P + 60
        self.assertEqual(meetings.found(self.rows_of(8, 10), self.now)[0][0]["open"], True)
        self.assertEqual(meetings.found(self.rows_of(8, 9, 10), self.now)[0][0]["open"], False)

    @staticmethod
    def rows_of(loud, *quiet):
        """The silent forty minutes, a period with sound and some that are quiet."""
        return quiet_hours(periods=8) + [row(loud, far=LOUD)] + [row(one) for one in quiet]

    def test_the_mark_goes_by_the_clock_where_no_more_sound_arrives(self):
        """Twelve minutes after the last period with sound: the two periods, and two minutes in
        which their files could have come."""
        self.segment(self.one, 8, far=LOUD)
        ended = T0 + 9 * P
        self.at(9, 13)
        for after, going in ((600, True), (719, True), (720, False)):
            with self.subTest(after=after):
                self.now = ended + after
                self.watch.once()
                self.assertEqual(self.stands(), [(7, 10, going)])
        self.assertEqual(self.every()[0]["over_at"], ended + 720)

    def test_sound_in_the_second_quiet_period_extends_the_meeting_under_its_identifier(self):
        """Its file is there some seconds after the period, and the pass looks once a minute: also
        in between, when ten minutes have passed since the last sound that is known."""
        self.segment(self.one, 8, far=LOUD)
        [added] = self.at(9, 13)["added"]
        self.segment(self.one, 9)
        gone = [self.at(10, seconds)["removed"] for seconds in range(13, 300, 60)]
        gone.append(self.at(11, 1)["removed"])
        self.assertEqual(self.stands(), [(7, 10, True)])
        self.segment(self.one, 10, far=LOUD)
        done = self.at(11, 13)
        self.assertEqual((done["added"], done["changed"], done["removed"]), ([], [added], []))
        self.assertEqual([(one["id"], bool(one["open"])) for one in self.every()], [(added, True)])
        self.assertEqual(self.stands(), [(7, 12, True)])
        self.assertEqual(gone, [[]] * len(gone), "it was withdrawn at no moment")

    def test_a_meeting_that_is_found_when_it_is_over_never_had_the_mark(self):
        self.segment(self.one, 8, far=LOUD)
        for period in (20, 21):
            self.at(period)
            self.assertEqual([(one["open"], one["over_at"]) for one in self.every()], [(0, None)])
            self.segment(self.one, period)


class WhatTheMarkLeavesAlone(Going):
    """A change of the mark changes nothing else of a meeting."""

    KEPT = ("id", "start", "end", "sound", "state", "reason", "changed_at")

    def setUp(self):
        super().setUp()
        self.segment(self.one, 8, far=LOUD)
        self.segment(self.one, 9)
        self.maker = self.watch.maker = mock.Mock()
        [self.meeting] = self.at(10, 13)["added"]

    def test_a_mark_that_goes_leaves_the_transcript_as_it_is(self):
        """And one that comes back, as where the recording that had closed the run is delivered
        again and is shorter."""
        for state, reason in (("ready", None), ("failed", "It failed."), ("running", None)):
            with self.subTest(state=state):
                self.store.mark_meeting("acme", self.meeting, state, reason)
                before = {key: self.every()[0][key] for key in self.KEPT}
                closing = self.segment(self.one, 10, sha="1" * 64)
                gone = self.at(11, 13)
                self.assertEqual(self.stands(), [(7, 10, False)])
                self.assertEqual(self.every()[0]["over_at"], T0 + 11 * P + 13)
                self.assertEqual({key: self.every()[0][key] for key in self.KEPT}, before)
                self.assertEqual(self.segment(self.one, 10, seconds=60.0, sha="2" * 64), closing)
                back = self.at(11, 30)
                self.assertEqual(self.stands(), [(7, 10, True)])
                self.assertIsNone(self.every()[0]["over_at"])
                self.assertEqual({key: self.every()[0][key] for key in self.KEPT}, before)
                for done in (gone, back):
                    self.assertEqual((done["added"], done["changed"], done["removed"]),
                                     ([], [], []))
        self.maker.forget.assert_not_called()

    def test_sound_that_differs_sends_an_open_meeting_back_as_any_other(self):
        self.store.mark_meeting("acme", self.meeting, "ready")
        self.segment(self.one, 9, sha="3" * 64)
        self.assertEqual(self.at(10, 60)["changed"], [self.meeting])
        [now] = self.every()
        self.assertEqual((now["state"], now["changed_at"], now["open"]),
                         ("waiting", T0 + 10 * P + 60, 1))
        self.maker.forget.assert_called_once_with("acme", self.meeting)

    def test_a_meeting_that_grows_and_ends_at_once_gets_both(self):
        """The server was away while the rest of it was recorded."""
        for period in (10, 11, 12):
            self.segment(self.one, period, far=LOUD if period == 10 else QUIET)
        self.assertEqual(self.at(13, 13)["changed"], [self.meeting])
        self.assertEqual(self.stands(), [(7, 12, False)])
        self.assertEqual(self.every()[0]["over_at"], T0 + 13 * P + 13)


class WhatIsLookedAtAgain(Going):
    """What cannot be judged for good yet is judged again in every round of the pass, also where
    nothing arrives."""

    def test_the_first_open_run_or_the_first_period_that_goes_on_whichever_is_earlier(self):
        quiet = quiet_hours(periods=8)
        for given, now, hold in (
                # The run is over at period 8, and what follows it is awaited.
                ([row(8, far=LOUD)], 9 * P + 13, 7 * P),
                ([row(8, far=LOUD), row(9), row(10)], 11 * P + 13, None),
                # A run that is over, a later one that is not, and a short file after that.
                ([row(3, far=LOUD), row(9, far=LOUD), *files(10, (0, 60.0, 9_000))],
                 10 * P + 70, 8 * P),
                # A short file before a run, of a period that is not over: the clock of the
                # computer is ahead.
                (files(5, (0, 60.0, 9_000)) + [row(9, far=LOUD), row(10), row(11)],
                 6 * P + 70, 5 * P)):
            rows = sorted([one for one in quiet if one["start"] not in
                           [other["start"] for other in given]] + given,
                          key=lambda one: one["start"])
            with self.subTest(now=now):
                self.assertEqual(meetings.found(rows, T0 + now)[1],
                                 hold if hold is None else T0 + hold)

    def test_two_runs_can_be_open_at_once(self):
        """Nothing came of the two periods between them, and the clock has not passed the second
        by two minutes."""
        rows = quiet_hours(periods=8) + [row(8, far=LOUD), row(11, far=LOUD, seconds=200.0)]
        for now, going in ((11 * P + 119, [True, True]), (11 * P + 120, [False, True])):
            found, hold = meetings.found(rows, T0 + now)
            self.assertEqual([one["open"] for one in found], going)
            self.assertEqual(hold, T0 + (7 if going[0] else 10) * P)

    def test_a_run_that_opens_anew_is_looked_at_again_although_all_of_it_was_taken(self):
        """The silence of three days ago arrives late and holds less than that of today. Held
        against it, the quiet period that had closed the run has sound."""
        self.segment(self.one, 8, far=LOUD)
        self.segment(self.one, 9)
        self.segment(self.one, 10, far=200_000)
        self.at(11, 13)
        self.assertEqual((self.stands(), self.store.sound_clients()), ([(7, 10, False)], []))
        for period in range(20):
            self.segment(self.one, period - 3 * 288, far=30_000)
        self.at(11, 73)
        self.assertEqual(self.stands(), [(7, 12, True)])
        self.assertEqual(self.at(13, 120)["measured"], 0)
        self.assertEqual(self.stands(), [(7, 12, False)])


class OneGoesOn(care_records_case.Case):
    """The records and the service of a server, and a job in which one meeting goes on: the others
    talk since ten minutes ago, after forty minutes of silence."""

    def setUp(self):
        super().setUp()
        self.client = self.paired()
        self.day(self.client, T0, "qqqqqqqqLL")
        self.now = T0 + 10 * P + 13
        self.watch.once()
        [self.meeting] = self.store.meetings("acme", open=True)
        self.assertEqual(self.stands(), [(7, 11, "waiting", True)])

    def stands(self):
        """Every meeting that the records hold: its start and its end in periods from T0, where its
        transcript stands and whether it may be going on."""
        return [((one["start"] - T0) // P, (one["end"] - T0) // P, one["state"],
                 bool(one["open"])) for one in self.store.meetings("acme", open=True)]

    def ends(self):
        """The meeting is over: no sound arrives any more, and the clock says so."""
        self.now = T0 + 12 * P + 120
        self.watch.once()
        self.assertFalse(self.store.meeting("acme", self.meeting["id"])["open"])


class WhoSeesEveryOne(OneGoesOn):
    """What works on the records themselves sees a meeting that may still be going on. Nobody else
    is given one."""

    def test_who_does_not_say_that_it_knows_of_open_meetings_is_given_none(self):
        self.assertEqual(self.store.meetings("acme"), [])
        self.assertEqual(self.store.meetings("acme", T0, T0 + 12 * P), [])
        self.ends()
        self.assertEqual([one["id"] for one in self.store.meetings("acme")], [self.meeting["id"]])

    def test_the_maker_takes_a_meeting_only_when_its_mark_has_gone(self):
        self.assertIsNone(self.store.due_meeting())
        self.ends()
        self.assertEqual(self.store.due_meeting()["id"], self.meeting["id"])

    def test_an_older_meeting_is_made_while_a_later_one_goes_on(self):
        self.day(self.client, T0 - 20 * P, "qqqqLLqqqq")
        self.watch.once()
        self.assertEqual(self.store.due_meeting()["start"], T0 - 17 * P)

    def test_the_maker_goes_on_with_a_meeting_whose_mark_comes_back(self):
        self.ends()
        self.maker.meeting = self.store.due_meeting()
        self.store.mark_meeting("acme", self.meeting["id"], "running")
        self.maker.child = mock.Mock(**{"poll.return_value": None})
        self.maker.started = transcribe.time.monotonic()
        with self.store.transaction() as db:
            db.execute("UPDATE meetings SET open = 1, over_at = NULL")
        with mock.patch.object(self.maker, "_stop") as stopped:
            self.assertFalse(self.maker._look_after(), "the child is left to its work")
        stopped.assert_not_called()
        self.maker.child = self.maker.meeting = None

    def test_the_sweep_leaves_the_transcript_of_an_open_meeting(self):
        """Its mark went and has come back since."""
        papers = self.transcribed(self.meeting)
        self.maker.sweep()
        self.assertTrue(all(path.exists() for path in papers))
        gone = transcribe.kept(self.data, "acme", "20260314T0900-abcd")[0]
        gone.write_text("{}", encoding="utf-8")
        self.maker.sweep()
        self.assertFalse(gone.exists())
        self.assertTrue(all(path.exists() for path in papers))

    def test_a_deletion_judges_an_open_meeting_again_as_any_other(self):
        """Its transcript, from a time at which it was over, goes with the recording."""
        papers = self.transcribed(self.meeting)
        self.delete(T0 + 9 * P, T0 + 9 * P + 10)
        self.assertEqual(self.stands(), [(7, 10, "waiting", True)])
        self.assertFalse(any(path.exists() for path in papers))
        self.delete(T0 + 8 * P, T0 + 8 * P + 10)
        self.assertEqual(self.stands(), [])

    def test_a_deletion_tells_the_owner_of_the_meetings_that_are_over(self):
        """The one before it is named, and the open one is as unknown to the asker as in the list
        of meetings."""
        self.day(self.client, T0 - 20 * P, "qqqqLLqqqq")
        self.watch.once()
        [over] = self.store.meetings("acme")
        first, last = T0 - 16 * P, T0 + 9 * P + 10
        plan = self.plan(first, last)["plan"]
        self.assertEqual([(one["id"], one["becomes"]) for one in plan["meetings"]],
                         [(over["id"], "removed")])
        self.assertEqual(self.delete(first, last)["meetings"], 1)
        self.assertEqual(self.stands(), [])

    def test_a_deletion_that_opens_a_run_anew_has_the_clock_close_it(self):
        """The recordings that go had closed the run, and every measurement had been taken into
        account by then. The recorder was stopped, so nothing else arrives."""
        self.day(self.client, T0 + 10 * P, "qq")
        self.now = T0 + 12 * P + 13
        self.watch.once()
        self.assertEqual((self.stands(), self.store.sound_clients()),
                         ([(7, 11, "waiting", False)], []))
        self.delete(T0 + 10 * P + 10, T0 + 11 * P + 60)
        self.assertEqual(self.stands(), [(7, 11, "waiting", True)])
        self.now = T0 + 12 * P + 119
        self.watch.once()
        self.assertEqual(self.stands(), [(7, 11, "waiting", True)])
        self.now += 1
        self.watch.once()
        self.assertEqual(self.stands(), [(7, 11, "waiting", False)])

    def test_a_recording_that_comes_again_has_the_transcript_of_an_open_meeting_made_again(self):
        """Every byte had arrived with a request that was cut off (`Store.record_segment`)."""
        self.store.mark_meeting("acme", self.meeting["id"], "ready")
        [last] = [one for one in self.store.segments("acme") if one["start"] == T0 + 9 * P]
        self.store.record_segment(self.client.id, "acme", last["name"], "a", last["start"], 100,
                                  last["sha256"], resumed=True)
        self.assertEqual(self.stands(), [(7, 11, "waiting", True)])


class TheRecordsForm(unittest.TestCase):
    """The two columns come with a step of the records' form."""

    ROW = ("acme", "20260314T1030-abcd", "c_abcd00000000", T0, T0 + 3 * P, "0" * 64, "ready",
           None, 1000.0)
    OLD_WRITE = ('INSERT INTO meetings (job, id, client, start, "end", sound, state, reason, '
                 "changed_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)")
    """How a JobOS from before the step writes a meeting."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def raw(self, path):
        raw = sqlite3.connect(path, isolation_level=None)
        self.addCleanup(raw.close)
        return raw

    def of_form(self, number):
        """A file as a JobOS whose records had this number left it. The one of number 1 is from
        before there were meetings."""
        path = self.tmp / f"form-{number}.db"
        raw = self.raw(path)
        raw.executescript(SCHEMA_1 if number == 1 else SCHEMA_2)
        for step in range(3, number + 1):
            for statement in store_module._STEPS[step]:
                raw.execute(statement)
        raw.execute("UPDATE meta SET value = ? WHERE key = 'schema'", (str(number),))
        return path

    def before(self):
        """A file from before the step with a meeting in it."""
        path = self.of_form(5)
        raw = self.raw(path)
        raw.execute("INSERT INTO jobs VALUES ('acme', 'Acme Ltd', 100.0)")
        raw.execute("INSERT INTO clients (id, name, system, job, token_hash, created_at) "
                    "VALUES (?, 'laptop', 'linux', 'acme', 'x', 100.0)", (self.ROW[2],))
        raw.execute(self.OLD_WRITE, self.ROW)
        return path

    def layout(self, path):
        """The table of meetings in a file: its columns in their order, each with its type and its
        default, what they refer to, and its indexes with the columns of each."""
        raw = self.raw(path)
        indexes = raw.execute("PRAGMA index_list(meetings)").fetchall()
        return (raw.execute("PRAGMA table_info(meetings)").fetchall(),
                raw.execute("PRAGMA foreign_key_list(meetings)").fetchall(),
                sorted((name, unique, raw.execute(f"PRAGMA index_info({name})").fetchall())
                       for _, name, unique, *_ in indexes))

    def test_a_file_of_each_earlier_form_gets_the_table_of_a_new_one(self):
        new, had = self.tmp / "new.db", []
        Store(new).close()
        columns, _, indexes = wanted = self.layout(new)
        self.assertEqual([column[1:5] for column in columns[-3:]],
                         [("open", "INTEGER", 1, "0"), ("over_at", "REAL", 0, None),
                          ("anew_at", "REAL", 0, None)])
        self.assertIn("meetings_by_client_start", [name for name, *_ in indexes])
        for number in range(1, store_module.SCHEMA):
            with self.subTest(form=number):
                path = self.of_form(number)
                had.append(bool(self.layout(path)[0]))
                Store(path).close()
                self.assertEqual(self.layout(path), wanted)
        self.assertEqual((had[0], set(had[1:])), (False, {True}), "the first had no such table")

    def test_a_meeting_from_before_the_step_is_not_open(self):
        path = self.before()
        store = Store(path)
        self.addCleanup(store.close)
        [meeting] = store.meetings("acme")
        self.assertEqual(tuple(meeting.values()), (*self.ROW, 0, None, None))
        self.assertEqual(list(meeting)[-3:], ["open", "over_at", "anew_at"])
        self.assertGreaterEqual(int(self.raw(path).execute(
            "SELECT value FROM meta WHERE key = 'schema'").fetchone()[0]), 6)

    def test_what_a_server_of_an_older_jobos_still_writes_is_not_open(self):
        """It goes on with the code that it loaded when a newer JobOS is installed and a command of
        that one brings the file to the step."""
        path = self.before()
        server = self.raw(path)
        server.execute("SELECT * FROM meetings").fetchall()
        store = Store(path)
        self.addCleanup(store.close)
        server.execute(self.OLD_WRITE, ("acme", "20260314T1130-abcd", *self.ROW[2:]))
        self.assertEqual([one["open"] for one in store.meetings("acme")], [0, 0])


class WhatTheDocumentsSay(unittest.TestCase):
    def test_the_times_of_the_rule_are_those_of_the_code(self):
        guide, architecture, protocol = (
            flat(document)
            for document in ("docs/meetings.md", "ARCHITECTURE.md", "docs/protocol.md"))
        late, clock = ring.LATE_SECONDS, meetings.DELIVERY
        self.assertIn(f"reaches the period's end to within {late} seconds, or once {clock} seconds "
                      "have passed since that end", protocol)
        self.assertIn(f"once its sound reaches its end to within {late} seconds, and otherwise "
                      f"{clock} seconds after its end by the server's clock", architecture)
        self.assertIn(f"{P} seconds at the most; {P} seconds for as long as it is not over",
                      architecture)
        silence = (meetings.GAP_PERIODS + 1) * P
        self.assertEqual((silence, silence + clock), (10 * 60, 12 * 60))
        self.assertIn("some ten minutes after that one ended, or some twelve where the computer "
                      "has delivered nothing more", guide)


if __name__ == "__main__":
    unittest.main()
