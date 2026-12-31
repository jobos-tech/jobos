"""The end of a call, from the report of the computer to what the run of a record is told: the rule
of the server, its answer, and the job that the plugin has Hermes make of it."""

import itertools
import types
import unittest
from datetime import datetime

from jobos.hermes_plugin import following
from jobos.server import meetings, records
from tests import test_fast_records_call as calls
from tests import test_fast_told_beside as beside
from tests.care_records_case import P
from tests.test_fast_records_call import END, T0, TO_THE_END, call
from tests.test_fast_records_due import TALK, TEN, file, message, said
from tests.test_fast_words_transcript import BEGAN, turn

SO_FAR = following.GOES_ON
WHOLE = following.WHOLE


def at(seconds):
    return datetime.fromtimestamp(seconds).strftime("%H:%M")


def until(seconds):
    """The minute by which an end is told."""
    return at(meetings.nearest(seconds))


class FromTheComputerToTheRun(beside.Beside):
    """The mark of the meeting says that it may still be going on, as it does for ten minutes and
    more after its last word."""

    reports = calls.TheServer.reports

    def setUp(self):
        super().setUp()
        self.goes_on()

    def asked(self, first, last, *said):
        """That the thread has one more job made for the words between these moments, whose run is
        told this of the meeting and writes the record. The name of the job."""
        name, times = self.told(), f"{at(first)} to {until(last)}"
        self.assertIsNotNone(name, "nothing is due")
        self.assertEqual(name.removesuffix(", so far"), f"Meeting of {times}")
        prompt = self.made()[-1]["prompt"]
        words = f"{times}, as the skill above says. {' '.join([*said, 'If no skill'])}"
        self.assertIn(words, prompt)
        self.assertEqual(self.rows("how")[-1], ("written",))
        return name

    def test_a_call_that_was_hung_up_is_told_as_a_meeting_that_is_over(self):
        self.say(5, turn(1, 299, "So we go on."))
        self.reports(call=call(BEGAN, None))
        self.assertIsNone(self.told(), "the call goes on")
        self.reports(call=call(BEGAN, BEGAN + 6 * P - 1))
        self.assertTrue(self.store.meetings("acme", open=True)[0]["open"])
        name = self.asked(BEGAN + 10, BEGAN + 5 * P + 299)
        self.assertFalse(name.endswith(", so far"))
        self.assertIsNone(self.told())
        self.assertEqual(self.rows("how"), [("written",)])

    def test_a_meeting_that_silence_ends_may_still_be_going_on(self):
        """The computer says nothing of a call, so five minutes without a word decide."""
        name = self.asked(BEGAN + 10, BEGAN + P + 100, SO_FAR)
        self.assertTrue(name.endswith(", so far"))

    def test_one_whose_mark_is_gone_is_over_without_a_word_of_the_computer(self):
        self.goes_on(open=0)
        self.assertFalse(self.asked(BEGAN + 10, BEGAN + P + 100).endswith(", so far"))

    def found(self, periods):
        """The server finds the meeting in so many of the recordings, and one more belongs to it."""
        with self.store.transaction() as db:
            db.execute('UPDATE meetings SET "end" = ?', (BEGAN + (periods + 1) * P,))

    def test_a_call_that_is_hung_up_and_called_again_has_a_message_for_each_end(self):
        """The second is about all of it, and says up to when the first went."""
        first = BEGAN + P + 100
        self.found(2)
        self.reports(call=call(BEGAN, first + 5))
        self.assertFalse(self.asked(BEGAN + 10, first).endswith(", so far"))
        self.reports(call=call(BEGAN + 2 * P, None))
        self.say(3, said(100), turn(60, 70, TEN, "me"))
        self.found(4)
        self.assertIsNone(self.told(), "the second call goes on")
        self.reports(call=call(BEGAN + 2 * P, BEGAN + 3 * P + 80))
        name = self.asked(BEGAN + 10, BEGAN + 3 * P + 70, WHOLE,
                          f"An earlier record of it went up to {until(first)}.")
        self.assertFalse(name.endswith(", so far"))
        self.assertIsNone(self.told())
        self.assertEqual((self.rows("how"), len(self.store.notes.listed("acme")[0])),
                         ([("written",)] * 2, 1))


class TheAnswer(calls.TheServer):
    def test_it_says_whether_the_end_of_a_call_made_the_record_due(self):
        self.reports(call=call(BEGAN, self.SOUND_ENDS - 1))
        answer = self.next()
        self.assertIs(answer["call_ended"], True)
        self.assertIs(answer["meeting"]["so_far"], True, "which goes by the mark alone")

    def test_a_meeting_that_is_over_by_its_mark_was_ended_by_no_call(self):
        self.goes_on(open=0)
        self.assertIs(self.next()["call_ended"], False)

    def test_nor_was_one_in_whose_call_the_person_said_nothing(self):
        """What the person says behind the end makes it due, once the mark is gone."""
        self.reports(call=call(BEGAN - 9 * P, BEGAN + 5))
        self.assertIsNone(self.given())
        self.goes_on(open=0)
        self.assertIs(self.next()["call_ended"], False)


class TheRule(unittest.TestCase):
    def test_the_end_of_a_call_is_what_made_it_due(self):
        told = [message(T0 + P + 299)]
        for why, wanted, files, before, given in (
                ("it ended with the last word", True, TO_THE_END, [], call()),
                ("with the last second of the sound", True, TO_THE_END, [], call(ended=T0 + 3 * P)),
                ("the sound does not go so far", False, TO_THE_END, [],
                 call(ended=T0 + 3 * P + 1)),
                ("it goes on", False, TO_THE_END, [], call(ended=None)),
                ("the computer says nothing", False, TO_THE_END, [], None),
                ("the person had said nothing by then", False, TO_THE_END, [], call(ended=T0 + 1)),
                ("much was said since the last message", True, [*TALK, file(2, said(100))], told,
                 call()),
                ("a word too little", False, [*TALK, file(2, said(99))], told, call())):
            with self.subTest(why):
                self.assertIs(records.ended(files, before, given) is not None, wanted)

    def test_a_record_that_the_end_of_a_call_makes_due_is_due(self):
        """Whatever the mark says, and however many messages there were."""
        found = 0
        for words, before, ended, open in itertools.product(
                (0, 99, 100), range(4), (T0 + 1, END, T0 + 3 * P, T0 + 3 * P + 1, None),
                (True, False)):
            files = [*TALK, file(2, said(words))]
            told = [message(T0 + P + 200 + 10 * number) for number in range(before)]
            if records.ended(files, told, call(ended=ended)):
                found += 1
                self.assertTrue(records.due(files, open, False, told, T0 + 3 * P + 60,
                                            call(ended=ended)), (words, before, ended, open))
        self.assertGreater(found, 10)


for _name in dir(beside.Beside):
    if _name.startswith("test_"):
        setattr(FromTheComputerToTheRun, _name, None)
for _name in dir(calls.TheServer):
    if _name.startswith("test_"):
        setattr(TheAnswer, _name, None)


class AnOlderServer(unittest.TestCase):
    def test_a_server_that_does_not_say_so_leaves_the_mark_to_decide(self):
        meeting = {"id": "20260314T1030-ab12", "first": BEGAN, "last": BEGAN + P, "so_far": True}
        clock = types.SimpleNamespace(written=lambda seconds, form: at(seconds))
        for more, so_far in (({}, True), ({"call_ended": False}, True),
                             ({"call_ended": True}, False)):
            with self.subTest(more):
                name, prompt = following.words_for(
                    {"meeting": meeting, "again": None, "last_try": False, **more}, clock)
                self.assertEqual((name.endswith(", so far"), SO_FAR in prompt), (so_far, so_far))


if __name__ == "__main__":
    unittest.main()
