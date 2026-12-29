"""The search in what was said (`jobos.server.said_search`) where the records keep the words of each
sound file (`jobos.server.hearing`). It reads them there, whatever the transcript's own file has."""

import unittest
from unittest import mock

from jobos import files
from jobos.server import said_search, transcribe
from tests.care_records_case import P
from tests.test_fast_words_transcript import BEGAN, OfAMeeting, turn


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


if __name__ == "__main__":
    unittest.main()
