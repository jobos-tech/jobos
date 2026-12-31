"""The button Transcript: the words of the call that goes on, of the last call, and of the last
meeting in the records."""

import unittest

from jobos.server.bot import live as live_bot
from jobos.server.bot.feature import MOST
from tests.bot_case import KEEPER, NOW, OWNER, READER
from tests.live_case import SINCE, Case


class Shown(Case):
    def shown(self, who=OWNER):
        self.write(who, "/menu")
        self.press(who, "Transcript")
        return self.last(who).text


class InACall(Shown):
    def setUp(self):
        super().setUp()
        self.begins()

    def say(self, *said):
        self.listener.said += [
            {"start": SINCE + at, "end": SINCE + at + 2.0, "side": side, "text": text}
            for at, side, text in said]

    def test_it_has_what_was_said_and_up_to_when_it_goes(self):
        self.say((10, "them", "Shall we start?"), (14, "me", "Yes."))
        self.listener.heard_to = SINCE + 581.0
        self.assertEqual(self.shown(READER), "The call since 14:43\nThem: Shall we start?\n"
                                             "You: Yes.\n\nUp to 14:53:01.")
        shown = self.last(READER)
        self.assertEqual(shown.marks, [("bold", "The call since 14:43")])
        self.assertEqual(shown.rows, [["Look again", "Menu"]])

    def test_look_again_changes_the_message(self):
        self.say((10, "them", "Shall we start?"))
        self.shown()
        number = self.last(OWNER).number
        self.say((20, "them", "Good."))
        self.press(OWNER, "Look again")
        self.assertIn("Them: Shall we start?\nThem: Good.", self.last(OWNER).text)
        self.assertEqual(self.last(OWNER).number, number)

    def test_the_newest_sixty_lines_are_shown(self):
        self.say(*((at, "them", f"This is number {at}.") for at in range(100)))
        lines = self.shown().splitlines()
        self.assertEqual((len(lines), lines[1], lines[60]),
                         (61, "Them: This is number 40.", "Them: This is number 99."))

    def test_and_no_more_than_one_message_holds(self):
        self.say(*((at, "them", f"{at} " + "\U0001f600 word " * 40) for at in range(60)))
        before = len(self.chat(OWNER))
        text = self.shown()
        self.assertEqual(len(self.chat(OWNER)), before + 1)
        self.assertIn("Them: 59 ", text)
        self.assertLess(len(text.encode("utf-16-le")) // 2, MOST)

    def test_what_the_records_have_by_now_stands_before_it(self):
        """The live words of a recording go when it was made into words itself."""
        self.recorded(self.studio, SINCE - 100, (30, "them", "This was before the call."),
                      (110, "them", "Shall we start?"), (114, "me", "Yes."))
        self.meets(self.studio, (SINCE - 100, SINCE + 500, True))
        self.say((400, "them", "And now the budget."))
        self.assertEqual(self.shown().splitlines()[1:4],
                         ["Them: Shall we start?", "You: Yes.", "Them: And now the budget."])

    def test_why_there_are_no_words(self):
        self.assertIn("Nobody has said anything yet.", self.shown())
        self.listener.sentence = "The recognizer is being loaded."
        self.assertEqual(self.shown(), "The call since 14:43\n\nThe recognizer is being loaded.")
        self.store.outbox.turn(self.job, "name", False)
        self.assertEqual(self.shown(), f"The call since 14:43\n\n{live_bot.NOT_WANTED}")

    def test_that_the_computer_is_too_slow(self):
        self.say((10, "them", "Shall we start?"))
        self.assertNotIn("too slow", self.shown())
        self.store.job_settings.change(self.job, {"person": "Maria"}, "command")
        self.listener.not_heard = 12.5
        self.assertTrue(self.shown().endswith(
            f"\n\n{live_bot.TOO_SLOW} It passed over less than a minute of talk. The recordings of "
            "it are heard whole later."), self.shown())
        for at in (20, 30):
            self.says("What do you think, Maria?", at, late=61)
        self.listener.not_heard = 125.0
        self.assertIn("It passed over 2 minutes of talk and heard your name 2 times too late to "
                      "tell you.", self.shown())

    def test_that_nothing_is_heard_yet_on_a_slow_computer_is_no_silence(self):
        self.listener.is_slow = True
        self.assertTrue(self.shown().endswith(
            f"\n\n{live_bot.TOO_SLOW} The recordings of it are heard whole later."), self.shown())
        self.assertNotIn("Nobody has said", self.shown())
        self.listener.is_slow = False
        self.assertTrue(self.shown().endswith("\n\nNobody has said anything yet."), self.shown())

    def test_a_name_that_came_too_late_is_known_after_the_call_too(self):
        self.store.job_settings.change(self.job, {"person": "Maria"}, "command")
        self.says("What do you think, Maria?", 20, late=61)
        self.ends()
        self.assertTrue(self.shown().endswith(
            "\n\nThe server's computer was too slow for it, and heard your name once too late to "
            "tell you."), self.shown())
        self.begins(SINCE + 700)
        self.assertNotIn("too", self.shown(), "the next call is another matter")

    def test_the_computer_is_named_where_there_are_several(self):
        self.pairs("laptop")
        self.assertIn("The call since 14:43 on studio\n", self.shown())

    def test_after_the_call_its_words_are_still_there(self):
        self.say((10, "them", "Shall we start?"))
        self.ends()
        self.assertEqual(self.shown(),
                         "The call from 14:43 to 14:53\nThem: Shall we start?")
        self.listener.said.clear()
        self.assertEqual(self.shown(), "The call from 14:43 to 14:53\n\nNo words were heard in it.")

    def test_a_later_meeting_takes_its_place(self):
        self.say((10, "them", "Shall we start?"))
        self.ends()
        laptop = self.pairs("laptop")
        start = int(NOW) + 700
        self.recorded(laptop, start, (5, "them", "Another one."))
        self.meets(laptop, (start, start + 300, False))
        self.now += 1200
        self.assertEqual(self.shown(), "The meeting from 15:05 to 15:10 on laptop\n"
                                       "Them: Another one.")
        self.begins(start - 60)
        self.assertIn("The call since 15:04 on studio", self.shown(),
                      "a call that goes on is shown before any meeting")

    def test_who_looks_after_the_computer_does_not_see_it(self):
        self.write(KEEPER, "/menu")
        self.assertNotIn("Transcript", sum(self.last(KEEPER).rows, []))
        self.say((10, "them", "Shall we start?"))
        before = self.texts(KEEPER)
        self.press_data(KEEPER, "words:")
        self.assertEqual([text for text in self.texts(KEEPER) if "Shall" in text], [])
        self.assertEqual(len(self.texts(KEEPER)), len(before))

    def test_the_messages_about_a_meeting_lead_to_it(self):
        self.assertEqual(self.last(OWNER).rows, [["Transcript"], ["Menu"]])
        self.ends()
        self.assertEqual(self.last(OWNER).rows, [["Transcript"], ["Menu"]])
        self.press(OWNER, "Transcript")
        self.assertIn("The call from 14:43 to 14:53", self.last(OWNER).text)


class WithoutACall(Shown):
    def test_the_last_meeting(self):
        early, late = int(NOW) - 7200, int(NOW) - 3600
        self.recorded(self.studio, early, (5, "them", "The first one."))
        self.recorded(self.studio, late, (5, "them", "Shall we start?"), (9, "me", "Yes."))
        self.meets(self.studio, (early, early + 300, False), (late, late + 300, False))
        self.assertEqual(self.shown(), "The meeting from 13:53 to 13:58\n"
                                       "Them: Shall we start?\nYou: Yes.")
        self.now += 86400
        self.assertIn("The meeting from 13:53 to 13:58 yesterday\n", self.shown())

    def test_as_far_as_its_words_are_there(self):
        start = int(NOW) - 900
        self.recorded(self.studio, start, (5, "them", "Shall we start?"))
        self.recorded(self.studio, start + 300, heard=False)
        self.meets(self.studio, (start, start + 600, False))
        self.assertEqual(self.shown(), "The meeting from 14:38 to 14:48\nThem: Shall we start?\n\n"
                                       "Up to 14:43. The rest of its sound waits to be made into "
                                       "words.")

    def test_why_it_has_none(self):
        start = int(NOW) - 900
        self.recorded(self.studio, start, heard=False)
        self.meets(self.studio, (start, start + 300, False))
        self.assertEqual(self.shown(), "The meeting from 14:38 to 14:43\n\n"
                                       "It waits to be made into words.")
        meeting = self.store.meetings(self.job)[0]["id"]
        self.store.mark_meeting(self.job, meeting, "failed", "The model could not be loaded.")
        self.assertIn("The model could not be loaded.", self.shown())

    def test_there_is_none(self):
        self.assertEqual(self.shown(),
                         "Transcript\n\nNo meeting was recorded in the last 30 days.")
        self.assertEqual(self.last(OWNER).marks, [("bold", "Transcript")])

    def test_a_meeting_of_another_job_is_none_of_this_one(self):
        self.store.add_job("globex", "Globex")
        other = self.pairs("phone", "globex")
        self.recorded(other, SINCE, (5, "them", "Shall we start?"))
        self.meets(other, (SINCE, SINCE + 300, False))
        self.assertIn("No meeting was recorded", self.shown())

    def test_a_call_at_another_computer_comes_with_its_recordings(self):
        laptop = self.pairs("laptop")
        self.recorded(laptop, SINCE, (5, "them", "Shall we start?"))
        self.meets(laptop, (SINCE, SINCE + 600, True))
        self.store.report(laptop.id, {"call": {"since": SINCE, "ended": None}})
        self.assertEqual(self.shown(), "The meeting since 14:43 on laptop\nThem: Shall we start?"
                                       f"\n\nUp to 14:48.\n\n{live_bot.ELSEWHERE}")
        self.store.report(laptop.id, {"call": {"since": SINCE, "ended": SINCE + 500}})
        self.assertNotIn(live_bot.ELSEWHERE, self.shown())

    def test_the_first_words_of_a_call_at_another_computer_are_still_to_come(self):
        laptop = self.pairs("laptop")
        self.recorded(laptop, SINCE, heard=False)
        self.meets(laptop, (SINCE, SINCE + 600, True))
        self.assertEqual(self.shown(), "The meeting since 14:43 on laptop\n\n"
                                       "It waits to be made into words.")


if __name__ == "__main__":
    unittest.main()
