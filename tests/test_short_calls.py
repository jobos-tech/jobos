"""A call in which the others said little is a meeting as well. A computer tells its server when
there was a call. The server keeps those times (`jobos.server.calls`) and judges the sound of a call
by the seconds in which the others were heard (`jobos.server.meetings`)."""

import hashlib
import io
import json
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path

from jobos import ring
from jobos.server import meetings, store
from tests.care_records_case import P, T0, Case, content

SILENCE = 45_000
"""What the far side of a silent period holds."""

TOOLS = shutil.which("ffmpeg") and shutil.which("ffprobe")


class CallCase(Case):
    """A computer that has recorded two silent hours from `T0` on, unless a test says otherwise."""

    def setUp(self):
        super().setUp()
        self.client = self.paired()

    def says(self, *call, client=None, **more):
        """The computer reports, with what it knows of its last call: `(since, ended)`, both counted
        from `T0`, and None for the end of one that goes on."""
        said = [None if at is None else T0 + at for at in call]
        report = {"call": dict(zip(("since", "ended"), said))} if call else {}
        self.service.status(client or self.client, {**report, **more})

    def hears(self, period, loud=0, far=None, client=None, begins=0, ends=P):
        """The sound of a period, or of the part of it from `begins` up to `ends`, in whose far side
        so many seconds were loud. It holds less than sound without a call has to, unless `far` says
        how much."""
        client, start = client or self.client, T0 + period * P + begins
        name = self.deliver(client, start, T0 + period * P + ends - 1, ring.AUDIO)
        lasts = float(ends - begins)
        self.store.note_sound(
            client.id, client.job, name, start, self.store.segment(client.id, name)["sha256"],
            {"far": far or SILENCE * lasts / P + 5_000 * (loud or 0), "near": SILENCE,
             "seconds": lasts, "loud": loud})

    def heard(self, loud, periods=24):
        """These periods with their loud seconds and silence in the others. What is found then."""
        for period in range(periods):
            self.hears(period, loud.get(period, 0))
        return self.found()

    def found(self):
        self.watch.once()
        return [(first, last) for first, last, _ in self.meetings()]

    def kept(self, client=None):
        """The calls of a computer that the records have, counted from `T0`."""
        return [(since - T0, until - T0)
                for since, until in self.store.calls.of((client or self.client).id, 0)]


class ACallIsAMeeting(CallCase):
    def test_one_in_which_the_others_said_little(self):
        """Three calls as they were recorded: of three and a half minutes, of less than two and of
        a little more. Each had seven to nine sentences of the others."""
        had = {3: (16, 156_850), 4: (21, 191_531), 10: (29, 257_600),
               16: (14, 156_901), 17: (13, 105_535)}
        for period in range(24):
            self.hears(period, *had.get(period, ()))
        self.says(4 * P - 23, 4 * P + 187)
        self.says(10 * P + 37, 10 * P + 140)
        self.says(16 * P + 191, 17 * P + 20)
        self.assertEqual(self.found(), [(2, 6), (9, 12), (15, 19)])

    def test_ten_seconds_of_the_others_are_enough_in_a_call_of_a_minute(self):
        self.says(4 * P + 20, 4 * P + 80)
        self.says(8 * P + 20, 8 * P + 80)
        self.says(12 * P + 20, 12 * P + 79)
        self.assertEqual(self.heard({4: 10, 8: 9, 12: 40}), [(3, 6)])

    def test_one_that_lies_across_the_end_of_a_period_counts_as_a_whole(self):
        self.says(5 * P - 60, 5 * P + 60)
        self.assertEqual(self.heard({4: 5, 5: 5}), [(3, 7)])

    def test_the_files_of_a_period_count_together(self):
        """The recorder closes one early when the others are silent and when the call is over."""
        self.says(4 * P + 20, 4 * P + 230)
        self.hears(4, 5, ends=100)
        self.hears(4, 5, begins=100, ends=200)
        self.hears(4, 0, begins=200)
        self.assertEqual(self.found(), [(3, 6)])

    def test_what_is_said_now_and_then_in_a_long_one_does_not_add_up(self):
        self.says(4 * P, 18 * P)
        self.assertEqual(self.heard({4: 9, 6: 9, 8: 9, 9: 0, 10: 9, 13: 4, 14: 4, 15: 4}), [])

    def test_the_sound_of_another_time_is_none_of_the_call(self):
        self.says(4 * P, 5 * P)
        self.assertEqual(self.heard({3: 40, 4: 6, 5: 40}), [])

    def test_a_ring_that_nobody_answers_and_a_chime_make_none(self):
        for period in range(24):
            self.hears(period, *{4: (27, 217_711), 12: (7, 81_832)}.get(period, ()))
        self.says(4 * P + 20, 4 * P + 50)
        self.says(12 * P, 13 * P)
        self.assertEqual(self.found(), [])

    def test_a_microphone_that_is_held_all_day_makes_none_of_the_whole_day(self):
        self.says(0, 96 * P)
        chimes = dict.fromkeys(range(0, 96, 2), 4)
        self.assertEqual(self.heard({**chimes, 40: 60, 41: 60}, 96), [(39, 44)])

    def test_the_page_shows_its_sound_as_talk(self):
        self.says(4 * P + 20, 4 * P + 230)
        self.heard({4: 14}, 7)
        [spans] = meetings.heard(self.store, "acme", T0, T0 + 7 * P).values()
        self.assertEqual([word for *_, word in spans], ["quiet", "speech", "quiet"])


class AQuietTimeInACall(CallCase):
    def test_a_quarter_of_an_hour_does_not_end_the_meeting(self):
        self.says(3 * P, 10 * P)
        self.assertEqual(self.heard({4: 30, 8: 30}), [(3, 10)])

    def test_a_longer_one_does(self):
        self.says(3 * P, 10 * P)
        self.assertEqual(self.heard({4: 30, 9: 30}), [(3, 6), (8, 11)])

    def test_nor_do_two_calls_become_one_meeting(self):
        self.says(3 * P, 8 * P)
        self.says(8 * P, 10 * P)
        self.assertEqual(self.heard({4: 30, 8: 30}), [(3, 6), (7, 10)])

    def test_the_meeting_stays_open_through_it_while_the_call_goes_on(self):
        for period, loud in enumerate((0, 30, 0, 0, 0, 0)):
            self.now = T0 + (period + 1) * P + 5
            self.hears(period, loud)
            self.says(P, None)
            self.watch.once()
            now_open = [bool(one["open"]) for one in self.store.meetings("acme", open=True)]
            self.assertEqual(now_open, [] if period < 1 else [period < 5], f"period {period}")

    def test_it_is_over_two_quiet_periods_later_where_the_call_has_ended(self):
        for period, loud in enumerate((0, 30, 0, 0)):
            self.now = T0 + (period + 1) * P + 5
            self.hears(period, loud)
            self.says(P, 2 * P - 40)
            self.watch.once()
        self.assertEqual(self.found(), [(0, 3)])
        self.assertFalse(self.store.meetings("acme")[0]["open"])


class WithoutAWordOfACall(CallCase):
    def test_the_bytes_decide_where_a_computer_tells_of_none(self):
        """As with a recorder of an older version."""
        self.says(recorder={"version": "0.1"})
        for period in range(12):
            self.hears(period, *{2: (40,), 6: (60, 7 * SILENCE), 10: (40,)}.get(period, ()))
        self.assertEqual(self.found(), [(5, 8)])

    def test_and_for_a_recording_that_was_measured_before_such_seconds_were_counted(self):
        self.says(0, 24 * P)
        self.hears(4, None, far=5 * SILENCE)
        self.hears(12, None, far=7 * SILENCE)
        self.assertEqual(self.found(), [(11, 14)])


class WhatIsKept(CallCase):
    def test_one_that_goes_on_is_known_up_to_the_last_word_of_it(self):
        self.now = T0 + 100
        self.says(10, None)
        self.assertEqual(self.kept(), [(10, 100)])
        self.now = T0 + 160
        self.says(10, None)
        self.assertEqual(self.kept(), [(10, 160)])
        self.says(10, 150)
        self.assertEqual(self.kept(), [(10, 150)])

    def test_one_that_is_told_of_again_with_another_end_is_the_same(self):
        self.now = T0 + 500
        for ended in (100, None, 200, 200, 10):
            self.says(10, ended)
        self.assertEqual(self.kept(), [], "it ended as it began")
        self.says(10, 300)
        self.says(400, 460)
        self.says()
        self.assertEqual(self.kept(), [(10, 300), (400, 460)])

    def test_the_request_that_brings_a_recording_tells_of_it_too(self):
        name, data = ring.segment_name("a", T0), content("a")
        self.service.upload(
            self.client, name, f"bytes 0-{len(data) - 1}/{len(data)}",
            hashlib.sha256(data).hexdigest(), len(data), io.BytesIO(data), None,
            json.dumps({"since": T0 + 10, "ended": T0 + 90}))
        self.assertEqual(self.kept(), [(10, 90)])

    def test_nothing_is_kept_of_one_whose_end_lies_before_its_beginning(self):
        """The clock of the computer was set back while the call went on."""
        self.now = T0 + 100
        self.says(3700, None)
        self.says(3700, 160)
        self.assertEqual(self.kept(), [])

    def test_a_clock_that_was_set_back_takes_nothing_from_the_calls_before(self):
        self.says(3600, 3900)
        self.says(300, 3700)
        self.assertEqual(self.kept(), [(300, 3700), (3600, 3900)])

    def test_each_pairing_has_its_own(self):
        """A computer that was paired anew while a call went on: the calls of the one pairing say
        nothing of the recordings of the other."""
        again = self.paired()
        self.says(4 * P, 5 * P)
        self.hears(4, 5)
        self.hears(4, 40, client=again)
        self.assertEqual((self.kept(), self.kept(again)), ([(4 * P, 5 * P)], []))
        self.assertEqual(self.found(), [])
        self.says(4 * P, 5 * P, client=again)
        self.hears(5, client=again)
        self.assertEqual(self.found(), [(3, 6)])


class ADeletion(CallCase):
    def test_takes_the_calls_of_its_time_and_of_the_recordings_that_go_with_it(self):
        self.heard({}, 12)
        self.says(P, 2 * P)
        self.says(3 * P, 9 * P)
        self.delete(T0 + 5 * P + 60, T0 + 5 * P + 120)
        self.assertEqual(self.kept(), [(P, 2 * P), (3 * P, 5 * P), (6 * P, 9 * P)])

    def test_the_next_report_brings_nothing_of_it_back(self):
        self.heard({}, 12)
        self.says(3 * P, None)
        self.delete(T0 + 5 * P + 60, T0 + 5 * P + 120)
        self.says(3 * P, 9 * P)
        self.assertEqual(self.kept(), [(3 * P, 5 * P), (6 * P, 9 * P)])

    def test_that_a_computer_asks_for_itself_takes_them_as_well(self):
        self.says(3 * P, None)
        self.asks(self.client, T0 + 4 * P, T0 + 5 * P)
        self.says(3 * P, 9 * P)
        self.assertEqual(self.kept(), [(3 * P, 4 * P), (5 * P, 9 * P)])

    def test_of_one_computer_leaves_those_of_another(self):
        other = self.paired("desk")
        for client in (self.client, other):
            self.says(P, 2 * P, client=client)
        self.delete(T0, T0 + 3 * P, clients=[self.client.id])
        self.assertEqual((self.kept(), self.kept(other)), ([], [(P, 2 * P)]))

    def test_of_all_that_a_job_has_takes_those_of_a_pairing_that_has_ended(self):
        self.says(P, 2 * P)
        self.store.revoke(self.client.id)
        self.delete(T0, T0 + 24 * P)
        self.assertEqual(self.kept(), [])

    def test_leaves_the_meeting_of_what_is_left_of_the_call(self):
        self.says(3 * P, 9 * P)
        self.assertEqual(self.heard({4: 20, 7: 20}, 12), [(3, 9)])
        plan = self.plan(T0 + 5 * P + 60, T0 + 6 * P + 120)
        self.assertEqual([one["becomes"] for one in plan["plan"]["meetings"]], ["changed"])
        self.delete(T0 + 5 * P + 60, T0 + 6 * P + 120)
        self.assertEqual(self.found(), [(3, 6), (6, 9)])

    def test_says_beforehand_that_a_meeting_goes_with_all_but_the_beginning_of_its_call(self):
        self.says(5 * P - 40, 6 * P)
        self.assertEqual(self.heard({4: 12, 5: 20}, 12), [(3, 7)])
        plan = self.plan(T0 + 5 * P + 60, T0 + 5 * P + 120)
        self.assertEqual([one["becomes"] for one in plan["plan"]["meetings"]], ["removed"])
        self.delete(T0 + 5 * P + 60, T0 + 5 * P + 120)
        self.assertEqual(self.found(), [])


class Upgraded(unittest.TestCase):
    def test_records_from_before_get_the_table_and_the_column(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "server.db")
            store.Store(path).close()
            raw = sqlite3.connect(path)
            raw.execute("DROP TABLE calls")
            raw.execute("ALTER TABLE sound DROP COLUMN loud")
            raw.execute("INSERT INTO jobs (slug, name, created_at) VALUES ('acme', 'Acme', 1)")
            raw.execute("INSERT INTO clients (id, name, system, job, token_hash, created_at) "
                        "VALUES ('c_1', 'laptop', 'linux', 'acme', 'x', 1)")
            raw.execute("INSERT INTO sound (client, name, job, start, sha256, far, near, seconds, "
                        "taken, measured_at) VALUES ('c_1', 'a', 'acme', 5, 'y', 6, 7, 8, 1, 9)")
            raw.execute("UPDATE meta SET value = '22' WHERE key = 'schema'")
            raw.commit()
            raw.close()
            records = store.Store(path)
            self.addCleanup(records.close)
            self.assertEqual(records.sound("c_1", 0), [
                {"name": "a", "start": 5, "sha256": "y", "far": 6, "near": 7, "seconds": 8,
                 "loud": None, "measured_at": 9}])
            records.calls.note("c_1", {"since": 5, "ended": 90})
            self.assertEqual(records.calls.of("c_1", 0), [(5, 90)])
            records.close()


@unittest.skipUnless(TOOLS, "needs ffmpeg and ffprobe")
class TheSecondsThatAreCounted(unittest.TestCase):
    def test_those_in_which_the_far_side_had_sound(self):
        """The silence after a sound costs an encoder as much as talk does, and is none of them. Nor
        is what the person says."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "a.mkv")
            tone = "aevalsrc='if(between(t,{},{}),0.3*sin(2*PI*(400+90*sin(9*t))*t),0)':s=48000"
            subprocess.run(
                ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", tone.format(5, 9),
                 "-f", "lavfi", "-i", tone.format(0, 40), "-t", "40", "-map", "0:a", "-map", "1:a",
                 "-c:a", "libopus", "-b:a", "40k", "-application", "audio", "-ac", "1",
                 "-metadata:s:a:0", "title=far", "-metadata:s:a:1", "title=near", str(path)],
                check=True, capture_output=True)
            measured = meetings.measure(path)
        self.assertIn(measured["loud"], (4, 5, 6))
        self.assertGreater(measured["far"], 60_000)


if __name__ == "__main__":
    unittest.main()
