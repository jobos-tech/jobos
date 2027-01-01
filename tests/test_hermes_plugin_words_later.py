"""What `jobos_said` tells of a word that was said again after the newest place that has them all,
and of which words it tells where a question has many. A later meeting can have changed what an
older one said, and it need not say every word of the question. The tool is asked beside the real
listener with meetings that a test chose, and beside a stand-in for the server where the test is
about what the server is asked."""

import unittest
from unittest import mock

from jobos.hermes_plugin import schemas, words
from jobos.server import engines
from tests.said_case import HOUR, Meetings
from tests.test_hermes_plugin import local
from tests.test_hermes_plugin_words import BesideTheServer, T
from tests.test_hermes_plugin_words_said import MEETING, SAID, Asked, answered, talk
from tests.text_search_case import T0

DAY = 24 * HOUR

CHANGED = {
    "upright cost": (
        ((68, "me", "What does a new upright cost?"),
         (73, "them", "Two hundred and ninety euros each, and they come in week three.")),
        ((5, "them", "It is about the uprights again."),
         (14, "them", "An upright is three hundred and ten euros, and they come in week four.")),
        {"upright": ["them: It is about the uprights again.",
                     "them: An upright is three hundred and ten euros, and they come in week "
                     "four."]}),
    "fire drill new sirens": (
        ((20, "them", "When is the fire drill with the new sirens?"),
         (27, "me", "The fire drill with the new sirens is on the twelfth of January.")),
        ((10, "them", "The fire brigade has no time that week."),
         (18, "me", "Then we hold the drill on the nineteenth of January, the hour stays.")),
        {"fire": ["them: The fire brigade has no time that week.",
                  "me: Then we hold the drill on the nineteenth of January, the hour stays."],
         "drill": ["me: Then we hold the drill on the nineteenth of January, the hour stays."]}),
    "pilot handheld scanners": (
        ((120, "them", "When do we start the pilot with the handheld scanners?"),
         (127, "me", "We start the pilot on the eleventh of January in hall two.")),
        ((10, "them", "The scanners come a week later than planned."),
         (18, "me", "Then we move the start of the pilot to the eighteenth of January.")),
        {"pilot": ["me: Then we move the start of the pilot to the eighteenth of January."],
         "scanners": ["them: The scanners come a week later than planned.",
                      "me: Then we move the start of the pilot to the eighteenth of January."]})}
"""For a question what an older meeting said about it, what a newer one did, and what is told of the
newer one, by the word, with what came next."""


class AtTheServer(Meetings, BesideTheServer):
    def setUp(self):
        super().setUp()
        patch = mock.patch.object(engines, "choose", return_value=(object(), None))
        patch.start()
        self.addCleanup(patch.stop)

    def said(self, question, **more):
        """The answer to a question, with the turns of `alone` without their times."""
        told = self.tool("jobos_said", words=question, **more)
        return told, {word: [[turn.partition(" ")[2] for turn in place["turns"]]
                             for place in places] for word, places in told.get("alone", {}).items()}


class WhatIsTold(AtTheServer):
    def test_a_newer_meeting_that_says_one_word_of_the_question_is_told_beside_the_older_one(self):
        for number, (question, (older, newer, expected)) in enumerate(CHANGED.items()):
            with self.subTest(question=question):
                first = self.meeting(T0 + number * DAY, *older)
                later = self.meeting(T0 + number * DAY + 2 * HOUR, *newer)
                told, alone = self.said(question)
                self.assertEqual([place["meeting"] for place in told["places"]], [first])
                self.assertEqual(alone, {word: [turns] for word, turns in expected.items()})
                self.assertEqual({(place["meeting"], place["computer"])
                                  for places in told["alone"].values() for place in places},
                                 {(later, "studio")})

    def test_what_was_said_before_the_newest_place_or_in_it_is_not_told(self):
        self.meeting(T0, (0, "me", "The pilot is in January."), (300, "me", "The pilot."))
        self.assertEqual(self.said("pilot january")[1], {"pilot": [["me: The pilot."]]})
        self.meeting(T0 + DAY, (0, "me", "The pilot."), (300, "me", "The pilot is in January."),
                     (330, "them", "The pilot, good."))
        told, _ = self.said("pilot january")
        self.assertEqual(len(told["places"]), 2)
        self.assertNotIn("alone", told)

    def test_the_newest_two_places_of_a_word_are_told(self):
        self.meeting(T0, (0, "me", "The pilot is in January."))
        for day in range(1, 4):
            self.meeting(T0 + day * DAY, (0, "me", f"The pilot, {day}."))
        self.assertEqual(self.said("pilot january")[1],
                         {"pilot": [["me: The pilot, 3."], ["me: The pilot, 2."]]})

    def test_a_word_that_is_said_all_the_time_pushes_no_other_one_out(self):
        """Of more words than are told those are left out that were said the most often."""
        self.meeting(T0, (0, "me", "What does a new upright cost there now?"))
        for day in range(1, 9):
            self.meeting(T0 + day * DAY, (0, "me", "What is new there now?"),
                         (100, "me", "A new day, and what now?"))
        self.meeting(T0 + 2 * DAY + 2 * HOUR, (0, "them", "It would cost more."))
        self.meeting(T0 + 3 * DAY + 2 * HOUR, (0, "them", "An upright is three hundred euros."))
        for question in ("what new there now upright cost", "upright cost now there new what"):
            with self.subTest(question=question):
                told, alone = self.said(question)
                self.assertEqual(len(told["places"]), 1)
                self.assertEqual(len(alone), words.ALONE)
                self.assertEqual(alone["upright"], [["them: An upright is three hundred euros."]])
                self.assertEqual(alone["cost"], [["them: It would cost more."]])
                self.assertIn("there", alone, "said eight times, and the others sixteen")
                self.assertEqual([*alone], [word for word in question.split() if word in alone])

    def test_the_same_meeting_on_another_computer_is_not_a_later_one(self):
        """Both computers of the person can be in it, and the words of one end a moment later."""
        said = "The pilot is in January."
        self.meeting(T0, (10, "them", said, 6))
        self.meeting(T0, (10.5, "them", said, 4), client=self.paired("laptop"))
        told, _ = self.said("pilot january")
        self.assertEqual([place["computer"] for place in told["places"]], ["laptop", "studio"])
        self.assertNotIn("alone", told)

    def test_only_what_was_asked_for_is_told(self):
        """The stretch of the question holds here as well, and so does its computer."""
        laptop = self.paired("laptop")
        self.meeting(T0, (0, "me", "The pilot is in January."), client=laptop)
        self.meeting(T0 + DAY, (0, "me", "The pilot, on Sunday."), client=laptop)
        self.meeting(T0 + 2 * DAY, (0, "me", "The pilot, on Monday."))
        for more, there in (({}, ["Monday", "Sunday"]), ({"computer": "laptop"}, ["Sunday"]),
                            ({"to": local(T0 + DAY + HOUR)}, ["Sunday"]),
                            ({"to": local(T0 + HOUR)}, [])):
            with self.subTest(more=more):
                alone = self.said("pilot january", **more)[1]
                self.assertEqual(alone, {"pilot": [[f"me: The pilot, on {day}."] for day in there]}
                                 if there else {})


WHOLE = {
    "What does a new upright cost and when does it come": (
        "And when does a new one come, and what is it?",
        "What does a new upright cost?", "An upright is three hundred and ten euros now.",
        {"upright": ["them: An upright is three hundred and ten euros now.",
                     "me: What does a new upright cost?"],
         "cost": ["me: What does a new upright cost?"]}),
    "Was kostet eine neue St\u00fctze und wann kommt sie": (
        "Und wann kommt eine neue, und was macht sie?",
        "Was kostet eine neue St\u00fctze?",
        "Die St\u00fctzen sind jetzt bei dreihundertzehn Euro.",
        {"kostet": ["me: Was kostet eine neue St\u00fctze?"],
         "St\u00fctze": ["them: Die St\u00fctzen sind jetzt bei dreihundertzehn Euro.",
                          "me: Was kostet eine neue St\u00fctze?"]})}
"""For a question as a person types it what is said in every meeting, what an older meeting said
about the matter, what a newer one did, and what is told of the words of the matter."""


class AWholeQuestion(AtTheServer):
    """No place has all of its words, and most of them are said all the time."""

    def test_the_words_that_were_said_the_least_often_are_told(self):
        for number, (question, (always, older, newer, expected)) in enumerate(WHOLE.items()):
            with self.subTest(question=question):
                start = T0 + 10 * number * DAY
                self.meeting(start, (0, "me", older))
                self.meeting(start + DAY, (0, "them", newer))
                self.meeting(start + 2 * DAY, *((100 * turn, "me", always) for turn in range(25)))
                told, alone = self.said(question, **{"from": local(start)})
                self.assertEqual((told["places"], len(alone)), ([], words.ALONE))
                self.assertEqual({word: [turn for [turn] in alone[word]] for word in expected},
                                 expected)
                self.assertEqual([*alone], [word for word in dict.fromkeys(question.split())
                                            if word in alone], "in the order of the question")

    def test_a_word_that_is_nowhere_takes_the_place_of_no_other(self):
        """That it is nowhere is told all the same: it can have been misheard."""
        self.meeting(T0, (0, "me", "The pilot."), (100, "me", "The scanners."),
                     (200, "me", "In hall two."), (300, "me", "In January."))
        question = "handheld rollout kickoff date pilot scanners hall january"
        told, alone = self.said(question)
        self.assertEqual(told["places"], [])
        self.assertEqual({word: len(places) for word, places in alone.items()},
                         {word: int(word in ("pilot", "scanners", "hall", "january"))
                          for word in question.split()})


class WhatTheServerIsAsked(Asked):
    """The place of the stand-in goes from `T + 0.2` to `T + 57.9`, whatever it is asked for."""

    ENDED = f"{T + 57}.900"

    def later(self, question, **more):
        """What the server was asked behind the question itself, and the answer."""
        before = len(self.asked("said"))
        told = self.search(words=question, **more)
        return self.asked("said")[before + 1:], told

    def test_each_word_is_looked_for_after_the_end_of_the_newest_place(self):
        asked, told = self.later("budget friday budget", computer="laptop",
                                 **{"from": local(T - DAY), "to": local(T + DAY)})
        self.assertEqual(asked, [{"words": [word], "start": [self.ENDED], "end": [str(T + DAY)],
                                  "client": ["c_1"]} for word in ("budget", "friday")])
        self.assertEqual({word: [place["meeting"] for place in places]
                          for word, places in told["alone"].items()},
                         {"budget": [MEETING], "friday": [MEETING]})

    def test_without_an_end_there_is_none(self):
        self.assertEqual(self.later("budget friday")[0], [
            {"words": [word], "start": [self.ENDED]} for word in ("budget", "friday")])

    def test_nothing_is_looked_for_where_nothing_can_be_told(self):
        """A single word has every place of its own in the answer already. An answer with older
        places comes after one that said what was later. And what was asked for can end before the
        newest place does: a turn of it began before that and went on."""
        for question, more in (("budget", {}), ("budget budget", {}),
                               ("budget friday", {"next": f"{T}000:c_1:{MEETING}"}),
                               ("budget friday", {"to": local(T + 30)}),
                               ("budget friday", {"to": local(T + 57) + ".900"})):
            with self.subTest(question=question, more=more):
                asked, told = self.later(question, **more)
                self.assertEqual(asked, [])
                self.assertEqual(len(told["places"]), 1)
                self.assertNotIn("alone", told)
        self.assertEqual(len(self.later("budget friday", to=local(T + 57) + ".901")[0]), 2)

    def test_the_words_that_are_looked_for_are_bounded(self):
        """A question can have hundreds, and each costs the server a search."""
        question = [f"w{number}" for number in range(50)]
        for places, told in (((talk(),), question[:words.ALONE]), ((), question[:words.LOOKED])):
            with self.subTest(places=len(places)):
                self.answers[SAID] = answered(*places)
                asked, answer = self.later(" ".join(question))
                self.assertEqual([one["words"] for one in asked],
                                 [[word] for word in question[:words.LOOKED]])
                self.assertEqual([*answer["alone"]], told,
                                 "of words that were said as often the first of the question")


class WhatTheModelReads(unittest.TestCase):
    def test_it_is_told_that_what_was_said_last_can_change_what_was_said_before(self):
        self.assertIn("Where a word was said again after the newest place that has them all, "
                      "`alone` has the newest two places of that word since then. Read both before "
                      "you answer: `places` has what you asked for, and what was said last can "
                      "have changed it.", schemas.SAID["description"])


if __name__ == "__main__":
    unittest.main()
