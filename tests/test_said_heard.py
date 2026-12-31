"""The search in what was said (`jobos.server.said_search`) where the records keep the words of each
sound file (`jobos.server.hearing`). It reads them there, whatever the transcript's own file has."""

import unittest
from unittest import mock

from jobos import files
from jobos.server import said_search, transcribe
from tests.care_records_case import P
from tests.said_case import SaidCase
from tests.said_case import turn as said_turn
from tests.test_fast_words_transcript import BEGAN, OfAMeeting, turn
from tests.text_search_case import T0

DAY = 24 * 3600


class WordsInTheRecords(OfAMeeting):
    """A meeting of six files. In the second one something is said, and nothing in the others."""

    def setUp(self):
        super().setUp()
        self.speak("The budget is done.")
        self.path = transcribe.kept(self.data, "acme", self.meeting()["id"])[0]

    def speak(self, text):
        self.quiet(0, 2, 3, 4, 5)
        self.say(1, turn(10, 14, text))

    def anew(self):
        """Have the meeting heard again. A file that was given out before is not taken any more."""
        self.store.heard.anew("acme", self.meeting()["id"])
        self.files = [{**file, "anew_at": self.meeting()["anew_at"]} for file in self.files]

    def search(self, question):
        """What was said at each place, and how many meetings there are and lack a transcript."""
        answer = said_search.search(self.store, self.data, "acme", {}, question)
        return ([[one["text"] for one in place["turns"]] for place in answer["places"]],
                (answer["missing"]["meetings"], answer["missing"]["without"]))

    def test_they_are_found_while_the_transcript_has_no_file(self):
        """The server writes it some seconds later, and not at all where its disk is full."""
        self.assertFalse(self.path.exists())
        self.assertEqual(self.search("budget"), ([["The budget is done."]], (1, 0)))
        [place] = said_search.search(self.store, self.data, "acme", {}, "budget")["places"]
        self.assertEqual((place["from"], place["to"]), (BEGAN + P + 10, BEGAN + P + 14))
        for word in ("zebra", "\u0437\u0435\u0431\u0440\u0430"):
            with self.subTest(word=ascii(word)):
                self.assertEqual(self.search(word), ([], (1, 0)))

    def test_newer_words_are_found_beside_a_file_from_before(self):
        """Somebody had the meeting heard again, and the file is not written anew yet."""
        self.maker.tend()
        self.anew()
        self.speak("The project is done.")
        self.assertIn(b"budget", files.patiently(self.path.read_bytes))
        self.assertEqual(self.search("project"), ([["The project is done."]], (1, 0)))
        self.assertEqual(self.search("budget"), ([], (1, 0)))

    def test_only_a_transcript_that_can_have_the_word_is_put_together(self):
        with mock.patch.object(transcribe, "published", wraps=transcribe.published) as published:
            for word, read in (("zebra", 0), ("budgets", 0), ("budget", 1)):
                published.reset_mock()
                self.search(word)
                self.assertEqual((word, published.call_count), (word, read))

    def test_words_on_the_two_sides_of_a_border_are_found_together_and_make_no_new_word(self):
        """One sentence goes on from file to file, and the transcript gives it as one turn."""
        self.say(2, turn(290, 299.5, "And then we sent the pay"))
        self.say(3, turn(0, 3, "ment home."))
        whole = [["And then we sent the pay ment home."]]
        self.assertEqual(self.search("sent home")[0], whole)
        for look in (True, False):
            with self.subTest(look=look), (
                    mock.patch.object(said_search, "_lacks", return_value=False) if not look
                    else mock.patch.object(self, "maxDiff", None)):
                self.assertEqual(self.search("payment")[0], [])

    def test_a_file_that_could_not_be_heard_costs_the_words_of_the_others_nothing(self):
        """The meeting has a transcript, which says which stretch has no words. The search does not
        say it. Where no file could be heard, the meeting has none."""
        self.anew()
        for number in (0, 2, 3, 4, 5):
            self.fails(number, "It could not be read.", "It could not be read.")
        self.say(1, turn(10, 14, "The budget is done."))
        self.assertEqual(self.search("budget"), ([["The budget is done."]], (1, 0)))
        self.assertEqual(self.search("zebra"), ([], (1, 0)))
        self.anew()
        for number in range(6):
            self.fails(number, "It could not be read.", "It could not be read.")
        self.assertEqual(self.stands()[0], "failed")
        self.assertEqual(self.search("budget"), ([], (1, 1)))

    def test_a_deletion_of_one_recording_while_the_words_so_far_are_searched(self):
        """The meeting stays, with the recordings that are left. Of the one that went nothing is
        given, although its words were read by then."""
        self.anew()
        self.say(3, turn(10, 14, "The budget is done."))
        self.assertEqual(self.search("budget"), ([["The budget is done."]], (1, 1)))
        identifier, published, left = self.meeting()["id"], transcribe.published, iter([3])

        def reading(*asked):
            document = published(*asked)
            for number in left:
                self.delete(BEGAN + number * P, BEGAN + number * P + 60)
            return document

        with mock.patch.object(transcribe, "published", reading):
            self.assertEqual(self.search("budget"), ([], (1, 1)))
        self.assertEqual((self.meeting()["id"], self.stands()[0]), (identifier, "waiting"))


class WordsSoFar(SaidCase):
    """A meeting that is over, of which some recordings are heard and others wait. On a slow
    computer that lasts for hours after a call."""

    def told(self, question):
        """What was said at each place, and of how many meetings there are how many have no whole
        transcript, and how many of these have words so far."""
        answer = self.search(question)
        return ([[one["text"] for one in place["turns"]] for place in answer["places"]],
                [answer["missing"][key] for key in ("meetings", "without", "in_part")])

    def stands(self, meeting):
        return self.store.meeting("acme", meeting)["state"]

    def test_they_are_found_while_the_last_recording_waits_and_stay_the_same(self):
        meeting, files = self.heard(T0, [(221, "them", "The telescope is on the roof.")], None)
        self.assertEqual(self.stands(meeting), "waiting")
        [place] = self.places("telescope")
        self.assertEqual(place, {
            "client": self.studio.id, "meeting": meeting, "from": T0 + 221, "to": T0 + 225,
            "at": T0 + 221, "more_turns": 0,
            "turns": [said_turn(T0 + 221, "them", "The telescope is on the roof.")]})
        self.assertEqual(self.told("telescope")[1], [1, 1, 1])
        self.assertEqual(self.told("zebra"), ([], [1, 1, 1]))
        self.hear(files[1], (3, "me", "And the zebra."))
        self.assertEqual(self.stands(meeting), "ready")
        self.assertEqual(self.places("telescope"), [place])
        self.assertEqual(self.told("zebra"), ([["And the zebra."]], [1, 0, 0]))

    def test_they_are_found_while_the_next_recording_is_being_heard(self):
        meeting, _ = self.heard(T0, [(1, "me", "One.")], None)
        self.store.heard.begin(self.store.heard.due())
        self.assertEqual(self.stands(meeting), "running")
        self.assertEqual(self.told("one"), ([["One."]], [1, 1, 1]))

    def test_a_recording_that_waits_between_two_others_takes_nothing_from_them(self):
        """It came late, or it could not be heard and is tried once more."""
        _, files = self.heard(T0, [(1, "me", "One a.")], None, [(1, "me", "One c.")])
        for tried in (False, True):
            with self.subTest(tried=tried):
                self.assertEqual(self.told("one"), ([["One c."], ["One a."]], [1, 1, 1]))
            self.store.heard.failed(files[1], "It was cut off.")

    def test_a_meeting_of_which_nothing_was_heard_has_none(self):
        """Nor has one of which nothing could be heard, or whose state only a later JobOS knows. The
        list of the meetings says of each that it has no transcript."""
        meeting, files = self.heard(T0, None, None)
        self.assertEqual(self.told("one"), ([], [1, 1, 0]))
        self.store.heard.failed(files[0], "It was cut off.")
        self.assertEqual(self.told("one"), ([], [1, 1, 0]))
        for number in (0, 1, 1):
            self.store.heard.failed(files[number], "It was cut off.")
        self.assertEqual(self.stands(meeting), "failed")
        self.assertEqual(self.told("one"), ([], [1, 1, 0]))
        later, _ = self.heard(T0 + DAY, [(1, "me", "One.")], None)
        self.store.mark_meeting("acme", later, "put_aside")
        self.assertEqual(self.told("one"), ([], [2, 2, 0]))

    def test_a_call_that_may_still_be_going_on_is_not_searched_whatever_is_there_of_it(self):
        self.heard(T0, [(1, "me", "One.")], None)
        self.store.set_meetings("acme", self.studio.id, 0, [
            {**self.began[self.studio.id][0], "open": True}])
        self.assertEqual(self.told("one"), ([], [0, 0, 0]))
        self.assertEqual(self.search("one")["missing"]["open"], 1)

    def test_words_that_arrive_between_two_answers_move_no_place_that_was_given(self):
        """A sentence that goes on in the recording that arrives becomes one turn. It begins when
        it began, so its place keeps its own in the order."""
        self.meeting(T0 - DAY, (0, "me", "One c."))
        _, files = self.heard(T0, [(1, "me", "One b."), (290, "them", "One of them sent the pay",
                                                         9.5)], None)
        newest, *older = self.places("one")
        first = self.search("one", limit=1)
        self.assertEqual((first["places"], len(older)), ([newest], 2))
        self.hear(files[1], (0, "them", "ment home.", 3), (200, "me", "One more."))
        self.assertEqual(self.places("one", after=first["next"]), older)
        added, joined, *rest = self.places("one")
        self.assertEqual((added["turns"][0]["text"], rest), ("One more.", older))
        self.assertEqual(joined, {**newest, "to": T0 + 303, "turns": [
            said_turn(T0 + 290, "them", "One of them sent the pay ment home.", 13)]})


if __name__ == "__main__":
    unittest.main()
