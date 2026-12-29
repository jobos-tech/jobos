"""What `jobos.server.text_search.asked` has for the cut of a day beside what the text of a stretch
is made of: from when to when somebody spoke in a meeting, when its sound was recorded, what is read
in part, and which pairing of a computer recorded its screen when."""

import unittest

from jobos import files
from jobos.server import text_search
from tests import statements_case, text_search_case, work_case
from tests.statements_case import P, T0
from tests.text_search_case import T0 as T
from tests.text_search_case import WAITS
from tests.work_case import DESK, RACK, at


class Sound(statements_case.Case):
    """A meeting in the middle of three quarters of an hour of sound."""

    def its(self, meeting: dict) -> dict:
        """The one meeting of the day, as the cut is given it."""
        asked = text_search.asked(self.store, "acme", {}, T0 - 3600, T0 + 6 * 3600, self.now)
        [found] = [one for computer in asked["computers"] for one in computer["meetings"]]
        self.assertEqual(found["id"], meeting["id"])
        return found

    def test_it_says_when_the_first_word_was_said_and_the_last(self):
        meeting = self.met(said=((700, 4, "them", "Shall we begin?"),
                                 (1100, 60, "me", "This takes a minute to tell."),
                                 (1130, 2, "them", "Yes.")))
        self.assertEqual(self.its(meeting)["said"],
                         [meeting["start"] + 700, meeting["start"] + 1160],
                         "the turn that begins last is not the one that ends last")

    def test_a_meeting_in_which_nobody_said_a_word_has_none(self):
        self.assertIsNone(self.its(self.met(said=()))["said"])

    def test_one_of_which_a_recording_waits_to_be_heard_has_none_yet(self):
        """What is there by then can end long before the meeting did."""
        self.day(self.client, T0, "qqqLLLqqq")
        [identifier] = self.watch.once()["added"]
        meeting = self.store.meeting("acme", identifier)
        self.assertIsNone(self.its(meeting)["said"])
        *heard, last = self.recordings(meeting)
        for file in heard:
            self.hear(file, [(10, 5, "me", "A sentence of this recording.")])
        self.assertIsNone(self.its(meeting)["said"])
        self.hear(last, [])
        self.assertEqual(self.its(meeting)["said"],
                         [heard[0]["start"] + 10, heard[-1]["start"] + 15])

    def test_one_that_could_not_be_heard_has_none(self):
        self.day(self.client, T0, "qqqLLLqqq")
        [identifier] = self.watch.once()["added"]
        meeting = self.store.meeting("acme", identifier)
        for file in self.recordings(meeting):
            for _ in range(2):
                self.store.heard.failed(file, "The recognizer ended.")
        found = self.its(meeting)
        self.assertEqual((found["transcript"], found["said"]), ("failed", None))

    def test_a_transcript_that_was_made_as_a_whole_says_it_too(self):
        meeting = self.met()
        said = self.made_whole(meeting, ((800, 4, "me", "We begin."), (900, 5, "them", "Good.")))
        self.assertIsNone(self.store.heard.transcript(meeting))
        self.assertEqual(self.its(meeting)["said"], [said[0]["start"], said[1]["end"]])

    def test_one_that_was_made_of_other_sound_says_nothing(self):
        meeting = self.met()
        self.made_whole(meeting)
        document = files.read_json(self.file_of(meeting))
        files.write_json(self.file_of(meeting), {**document, "input": "0" * 64})
        self.assertIsNone(self.its(meeting)["said"])

    def test_no_word_of_the_meeting_is_in_the_answer(self):
        self.met()
        asked = text_search.asked(self.store, "acme", {}, T0, T0 + 3600, self.now)
        for word in ("pilot", "crew", "Friday"):
            self.assertNotIn(word, repr(asked))

    def test_its_sound_is_what_was_recorded_of_it(self):
        meeting = self.met(periods="qqqL.Lqqq")
        first = meeting["start"]
        self.assertEqual(self.its(meeting)["sound"],
                         [[first, first + 2 * P - 1], [first + 3 * P, first + 5 * P - 1]])

    def test_the_sound_of_another_computer_is_none_of_it(self):
        other = self.paired("hall")
        meeting = self.met(periods="qqqL.Lqqq")
        self.day(other, T0, "qqqqqqqqq")
        self.assertEqual(len(self.its(meeting)["sound"]), 2)

    def test_sound_of_which_nobody_said_when_it_ended_goes_to_the_end_of_its_period(self):
        meeting = self.met()
        with self.store.transaction() as db:
            db.execute("UPDATE segments SET ended = NULL")
        self.assertEqual(self.its(meeting)["sound"], [[meeting["start"], meeting["end"]]])


class Tuesday(work_case.Case):
    def test_the_meeting_of_the_invented_tuesday(self):
        [computer] = self.asked()["computers"]
        [meeting] = computer["meetings"]
        self.assertEqual(meeting["said"], [at("10:25:07"), at("10:59:54")])
        self.assertEqual(meeting["sound"], [[at("10:20"), at("11:05") - 1]])
        self.assertEqual((meeting["start"], meeting["end"]), (at("10:20"), at("11:05")),
                         "the records list more than was said")


class TwoComputers(work_case.Case):
    SECOND = True

    def test_each_has_its_own_pairing(self):
        for computer in self.asked()["computers"]:
            self.assertIn(computer["client"], (DESK, RACK))
            self.assertEqual(computer["pairings"],
                             [[computer["client"], *span] for span in computer["recorded"]])


class Read(text_search_case.Case):
    def asked(self, **more) -> dict:
        [computer] = text_search.asked(self.store, "acme", {}, T, T + 7200, self.now,
                                       **more)["computers"]
        return computer

    def test_what_is_read_in_part_stands_by_itself(self):
        self.shown(T, (0, "one"), ended=T + 300)
        self.shown(T + 300, (0, "one"), (60, WAITS), ended=T + 600)
        self.recorded(T + 600, T + 900)
        computer = self.asked()
        self.assertEqual((computer["in_part"], computer["unread"]),
                         ([[T + 300, T + 600]], [[T + 600, T + 900]]))

    def test_a_computer_that_was_paired_anew_says_which_pairing_recorded_when(self):
        self.shown(T, (0, "one"), ended=T + 300)
        self.recorded(T + 300, T + 600)
        self.store.leave(self.studio.id)
        self.now += 1
        anew = self.paired("studio")
        self.shown(T + 1200, (0, "two"), ended=T + 1500, client=anew)
        computer = self.asked()
        self.assertEqual(computer["recorded"], [[T, T + 600], [T + 1200, T + 1500]])
        self.assertEqual(computer["pairings"], [[self.studio.id, T, T + 600],
                                                [anew.id, T + 1200, T + 1500]])
        self.assertEqual(self.asked(clients=[anew.id])["pairings"],
                         [[anew.id, T + 1200, T + 1500]])

    def test_the_two_pairings_stand_in_the_order_of_time(self):
        """A pairing also delivers what the one before it had left on the computer."""
        self.store.leave(self.studio.id)
        self.now += 1
        anew = self.paired("studio")
        for start, client in ((T, anew), (T + 1200, self.studio), (T + 2400, anew)):
            self.recorded(start, start + 300, client=client)
        self.assertEqual([begins - T for _, begins, _ in self.asked()["pairings"]],
                         [0, 1200, 2400])


if __name__ == "__main__":
    unittest.main()
