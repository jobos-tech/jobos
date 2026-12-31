"""The time of a call in the messages of the bot: the one that the list of meetings has. Its end is
told by the nearest minute, and so is how long it was."""

import unittest

from jobos import ring
from jobos.server import clock, meetings
from tests.bot_case import OWNER
from tests.live_case import SINCE
from tests.test_bot_live_words import Shown

STARTED = SINCE - SINCE % 300
"""A period of the recordings begins then: at 14:40. `SINCE` is 14:43:20."""


class ACall(Shown):
    def ends_after(self, seconds, days):
        """A call that began at 14:43:20 is over after so many seconds. Each has a day for itself.
        Its last message, and what the bot shows of it."""
        since = SINCE + 86400 * (days + 1)
        self.now = since + 5
        self.begins(since)
        self.now = since + seconds + 5
        self.ends(since + seconds)
        return self.last(OWNER).text, self.shown().splitlines()[0]

    def test_its_end_and_its_length_are_those_of_the_list(self):
        for days, (seconds, minute, length) in enumerate((
                (91, "14:45", "2 minutes"), (69, "14:44", "1 minute"), (370, "14:50", "6 minutes"),
                (389, "14:50", "6 minutes"), (390, "14:50", "7 minutes"))):
            with self.subTest(seconds=seconds):
                message, head = self.ends_after(seconds, days)
                self.assertEqual(message, "The meeting is over.\n"
                                          f"It began at 14:43 and took {length}.")
                self.assertEqual(head, f"The call from 14:43 to {minute}")
                self.assertEqual(clock.of(self.store, self.job).written(
                    meetings.until(SINCE, SINCE + seconds), "%H:%M"), minute)

    def test_one_of_some_seconds_is_less_than_a_minute_long(self):
        for days, seconds in enumerate((20, 40, 59)):
            self.assertIn("took less than a minute.", self.ends_after(seconds, days)[0])
        self.assertIn("took 1 minute.", self.ends_after(60, 3)[0])


class AMeeting(Shown):
    """The bot has it from the records, where no call goes on."""

    def meeting(self, going=False):
        """A meeting of the second of three recordings, which begin at 14:15, with words in it from
        14:22:05 on."""
        begins = STARTED - 1500
        for number in range(3):
            start = begins + 300 * number
            self.recorded(self.studio, start,
                          *([(125, "them", "Shall we start?")] if number == 1 else []))
            self.store.note_sound(self.studio.id, self.job, ring.segment_name("a", start), start,
                                  f"{start:064x}", {"far": 0, "near": 0, "seconds": 300.0})
        self.meets(self.studio, (begins, begins + 900, going))
        return begins + 300

    def test_it_was_when_its_call_was(self):
        period = self.meeting()
        self.store.calls.note(self.studio.id, {"since": period + 93, "ended": period + 184 + 30})
        self.assertEqual(self.shown(), "The meeting from 14:21 to 14:24\nThem: Shall we start?")

    def test_and_without_one_when_its_words_were(self):
        self.meeting()
        self.assertEqual(self.shown(), "The meeting from 14:22 to 14:23\nThem: Shall we start?")

    def test_one_that_may_go_on_has_its_beginning(self):
        period = self.meeting(going=True)
        self.store.calls.note(self.studio.id, {"since": period + 93, "ended": None})
        self.assertTrue(self.shown().startswith("The meeting since 14:21\n"), self.last(OWNER).text)

    def test_up_to_when_its_words_are_there_ends_with_the_nearest_minute_too(self):
        begins = STARTED - 1500
        self.recorded(self.studio, begins, (5, "them", "Shall we start?"), seconds=299.0)
        self.recorded(self.studio, begins + 300, heard=False)
        self.meets(self.studio, (begins, begins + 600, False))
        self.assertIn("Up to 14:20. The rest of its sound", self.shown())


if __name__ == "__main__":
    unittest.main()
