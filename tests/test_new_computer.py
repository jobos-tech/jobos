"""What is found in the sound of a computer that has recorded no silence yet.

The server knows sound by the size of the side that a computer plays, held against what silence
holds, and it takes that from the computer's own recordings. On the first day, and after some weeks
without a recording, these can be a call alone. Here the numbers are those that a recorder on
Debian 13 left: `SILENT` in five minutes in which nothing was played, `CALL` in five minutes of
people's voices.
"""

import random
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos.server import meetings
from tests.test_server_meetings import T0, P, PassCase, heard, row, sound_file

SILENT = (45_050, 45_096, 45_102, 45_111, 45_176)
CALL = (1_152_681, 1_184_763)
CHIME = 145_118
"""Five minutes of silence with a chime of 0.3 seconds in them."""

APPLAUSE = 131_743
"""What a sound of four seconds left above silence. Most of that is the silence after it, on which
the encoder goes on spending until the recorder takes a new one. Of some fifty chimes and other
short sounds of a desktop none left more."""

COSTLY = (630_042, 630_168)
"""From what to what silence takes after a sound, where a recorder keeps its encoder."""


def weighed(rows):
    """What silence holds where the sizes alone say it: the mean of the commonest ones, the smaller
    of two that are equally common, and 0 without a whole file."""
    sizes = [one["far"] * P / one["seconds"] for one in rows
             if one["far"] is not None and one["seconds"] and one["seconds"] >= 0.9 * P]
    buckets = {}
    for size in sizes:
        if size >= 5000:
            buckets.setdefault(size // 5000, []).append(size)
    if not buckets:
        return 0
    commonest = min(buckets, key=lambda bucket: (-len(buckets[bucket]), bucket))
    return sum(buckets[commonest]) / len(buckets[commonest])


class WhatSilenceHolds(unittest.TestCase):
    def test_without_a_whole_file_it_is_what_opus_spends_on_silence(self):
        """Three bytes for each of the fifty packets of a second."""
        self.assertEqual(meetings.SILENCE, 3 * 50 * P)
        short = row(0, far=400_000, seconds=100.0)
        unknown = row(1, far=None, near=None, seconds=None)
        for rows in ([], [short], [unknown], [short, unknown], [row(2, far=0)]):
            with self.subTest(files=len(rows)):
                self.assertEqual(meetings.floor(rows), meetings.SILENCE)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "needs ffmpeg")
    def test_the_encoder_of_this_computer_spends_that_on_silence(self):
        with tempfile.TemporaryDirectory() as home:
            path = Path(home, "a.mkv")
            sound_file(path, far=False, near=True)
            measured = meetings.measure(path)
        self.assertAlmostEqual(measured["far"] * P / measured["seconds"] / meetings.SILENCE, 1,
                               delta=0.02)

    def test_the_size_of_a_call_is_not_taken_for_that_of_silence(self):
        alike = [row(n, far=CALL[0] + n) for n in range(30)]
        for files in (1, 2, meetings.COMMON - 1):
            with self.subTest(files=files):
                self.assertEqual(meetings.floor(alike[:files]), meetings.SILENCE)

    def test_a_size_that_two_hours_of_files_have_is_silence_whatever_it_takes(self):
        self.assertEqual(meetings.COMMON * P, 2 * 3600)
        alike = [row(n, far=COSTLY[n % 2]) for n in range(meetings.COMMON)]
        self.assertEqual(meetings.floor(alike), sum(COSTLY) / 2)

    def test_one_silent_file_says_it_as_before(self):
        """Up to twice what Opus spends on silence, a size is taken for that of silence."""
        for far, held in ((SILENT[0], SILENT[0]), (2 * meetings.SILENCE, 2 * meetings.SILENCE),
                          (2 * meetings.SILENCE + 1, meetings.SILENCE)):
            with self.subTest(far=far):
                rows = [row(0, far=CALL[0]), row(1, far=CALL[1]), row(2, far=far)]
                self.assertEqual(meetings.floor(rows), held)

    def test_two_files_of_a_call_that_are_alike_do_not_outweigh_a_silent_one(self):
        rows = [row(0, far=CALL[0]), row(1, far=CALL[0] + 100), row(2, far=SILENT[0])]
        self.assertEqual(weighed(rows), CALL[0] + 50)
        self.assertEqual(meetings.floor(rows), meetings.SILENCE)
        self.assertEqual(heard(rows), [0, 1])


class AFileThatIsShorterThanItsPeriod(unittest.TestCase):
    """The first one after a start and the last one before a stop are held against what silence of
    their own length takes, and not of five minutes. One of less than three minutes is held against
    three. While more of the period is awaited nobody knows its length, and it is a whole one."""

    HELD = 6 * meetings.SILENCE
    END = T0 + P

    def sounds(self, seconds, far, late=0, now=END + meetings.DELIVERY):
        return bool(meetings.sounding([row(0, far=far, seconds=seconds, late=late)], now))

    @staticmethod
    def holds(seconds, talk=0, more=0):
        """What the far side holds of a file with so many seconds of a call, else silence, and
        `more` bytes for another sound."""
        return round(CALL[0] * talk / P + SILENT[0] * (seconds - talk) / P) + more

    def test_a_chime_is_no_sound_of_a_period_however_little_of_it_was_recorded(self):
        """Nor is another short sound. A period of which 108 seconds were recorded, because the
        person had paused the recorder, listed a meeting for one."""
        for seconds in (30.0, 60.0, 108.0, 146.128, 160.0, 179.0, 181.0, 240.0, 300.0):
            for more in (CHIME - SILENT[0], APPLAUSE):
                with self.subTest(seconds=seconds, more=more):
                    self.assertFalse(self.sounds(seconds, self.holds(seconds, more=more)))

    def test_a_call_that_begins_or_ends_in_a_short_file_is_sound(self):
        """Also where forty-five seconds of it are all that was recorded."""
        for seconds in (45.0, 60.0, 108.0, 146.128, 160.0):
            for late in (0, P - seconds):
                with self.subTest(seconds=seconds, late=late):
                    self.assertTrue(self.sounds(seconds, self.holds(seconds, 45), int(late)))

    def test_the_first_and_the_last_file_are_held_against_their_own_seconds(self):
        for seconds in (30.0, 100.0, 146.128, 180.0, 212.5, 280.0):
            held = self.HELD * max(180.0, seconds) / P
            for late in (0, P - seconds):
                with self.subTest(seconds=seconds, late=late):
                    self.assertEqual([self.sounds(seconds, far, int(late))
                                      for far in (held - 1, held + 1)], [False, True])

    def test_a_file_that_was_closed_early_is_held_against_the_whole_period_until_that_is_over(self):
        for far, now, sound in ((170_000, self.END + 119, False), (170_000, self.END + 120, True),
                                (self.HELD, self.END - 190, False),
                                (self.HELD + 1, self.END - 190, True)):
            with self.subTest(far=far, now=now - self.END):
                self.assertEqual(self.sounds(100.0, far, now=now), sound)


class AWeek(unittest.TestCase):
    """For a computer that has been recording for days nothing is judged in another way."""

    @staticmethod
    def week(silence):
        """The measurements of five working days of eight hours: calls of half an hour to an hour
        and a half, a video now and then, chimes, files that were cut short, and one in fifty that
        could not be measured. `silence` gives what a silent file holds."""
        dice, rows = random.Random(20260314), []
        for day in range(5):
            begins, loud = day * 24 * 12, set()
            for _call in range(3):
                first = dice.randrange(96)
                loud.update(range(first, first + dice.randrange(6, 19)))
            loud.add(dice.randrange(96))
            for number in range(96):
                far = dice.randrange(400_000, 1_400_000) if number in loud else silence(dice)
                if number not in loud and dice.random() < 0.1:
                    far += CHIME - SILENT[0]
                seconds = dice.choice((300.0, 300.0, 300.079, 299.9, 296.4))
                if dice.random() < 0.05:
                    far, seconds = far // 3, seconds / 3
                rows.append(row(begins + number, far=far, seconds=seconds))
                if dice.random() < 0.02:
                    rows[-1].update(far=None, near=None, seconds=None)
        return rows

    def test_each_kind_of_silence_is_weighed_as_before_and_the_same_meetings_are_found(self):
        for name, silence in (
                ("digital", lambda dice: dice.choice(SILENT)),
                ("after a sound", lambda dice: dice.randint(*COSTLY)),
                ("a noise without an end", lambda dice: dice.randint(231_000, 233_000))):
            rows = self.week(silence)
            for now in (T0 + 4 * 86400 + 40 * P + 20, T0 + 6 * 86400):
                with self.subTest(silence=name, now=now - T0):
                    known = [one for one in rows if one["start"] < now]
                    level, found = meetings.floor(known), meetings.found(known, now)
                    self.assertEqual(level, weighed(known))
                    with mock.patch.object(meetings, "floor", weighed):
                        self.assertEqual(meetings.found(known, now), found)
                    self.assertEqual(name == "after a sound", not found[0], "as it was")


class TheFirstDay(PassCase):
    """The pass, on a computer whose first recordings a test names."""

    def files(self, *far, first=0):
        for number, size in enumerate(far, first):
            self.segment(self.one, number, far=size)
        self.now = T0 + (first + len(far)) * P + 5
        return self.watch.once()

    def words(self):
        return [word for _from, _to, word in meetings.heard(
            self.store, "acme", T0, int(self.now))[self.one.id]]

    def test_a_call_is_listed_with_its_first_recording_and_stays_the_same_meeting(self):
        self.files(CALL[0])
        (meeting,) = self.store.meetings("acme", open=True)
        self.assertEqual((meeting["start"], meeting["open"]), (T0 - P, True))
        self.assertEqual(self.words(), ["speech"])
        for number, far in enumerate((CALL[1], CALL[0], SILENT[0], SILENT[1]), 1):
            self.files(far, first=number)
            with self.subTest(files=number + 1):
                (now,) = self.store.meetings("acme", open=True)
                self.assertEqual((now["id"], now["start"], now["open"]),
                                 (meeting["id"], T0 - P, number < 4))
        self.assertEqual(self.words(), ["speech", "quiet"])

    def test_silence_a_chime_and_a_login_in_the_middle_of_a_period_list_nothing(self):
        self.segment(self.one, 0, far=7_500, seconds=50.0, late=250)
        self.files(SILENT[4], CHIME, SILENT[0], first=1)
        self.assertEqual(self.store.meetings("acme", open=True), [])
        self.assertEqual(self.words(), ["quiet"])

    def test_a_chime_in_each_of_two_periods_that_were_mostly_paused_lists_nothing(self):
        """The recorder was paused but for the end of the one and the beginning of the other."""
        chime = CHIME - SILENT[0]
        for number, seconds, late in ((0, 108.0, 192), (1, 160.0, 0)):
            self.segment(self.one, number, late=late, seconds=seconds,
                         far=round(SILENT[0] * seconds / P) + chime)
        for self.now in (T0 + P + 165, T0 + 2 * P + 5, T0 + 2 * P + 120, T0 + 9 * P):
            self.watch.once()
            with self.subTest(now=self.now - T0):
                self.assertEqual(self.store.meetings("acme", open=True), [])
        self.assertEqual(self.words(), ["quiet"])

    def test_a_video_or_music_counts_as_it_does_on_every_other_day(self):
        music = [900_000 + 11_000 * number for number in range(18)]
        self.files(*music)
        (meeting,) = self.store.meetings("acme", open=True)
        self.assertEqual((meeting["start"], meeting["open"]), (T0 - P, True))
        silence = [row(-300 + number) for number in range(12)]
        with_it = meetings.found([*silence, *self.store.sound(self.one.id, 0)], self.now)[0]
        self.assertEqual([(one["start"], one["end"]) for one in with_it],
                         [(meeting["start"], meeting["end"])])

    def test_a_call_after_weeks_without_a_recording_is_listed_too(self):
        self.files(*SILENT)
        week = meetings.WINDOW // P
        self.files(CALL[0], first=3 * week)
        (meeting,) = self.store.meetings("acme", open=True)
        self.assertEqual(meeting["start"], T0 + (3 * week - 1) * P)


if __name__ == "__main__":
    unittest.main()
