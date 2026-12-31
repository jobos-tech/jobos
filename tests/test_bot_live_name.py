"""That somebody said the person's name in a call: what counts as the name, what the message has,
what follows into it, and "Not meant"."""

import errno
import logging
import threading
import time
import unittest
from unittest import mock

from jobos.server.bot import live as live_bot
from jobos.server.bot import telegram
from tests.bot_case import ADMIN, KEEPER, NOW, OWNER, READER
from tests.live_case import Case


class Said(Case):
    def setUp(self):
        super().setUp()
        self.named(person="Maria Santos", others=["Mia"])
        self.begins(int(NOW))
        for who in (OWNER, ADMIN, READER):
            self.forget(who)

    def named(self, **names):
        self.store.job_settings.change(self.job, names, "command")

    def forget(self, who):
        """The person deletes the chat. What comes after this is all that `texts` has."""
        for number in [shown.number for shown in self.chat(who)]:
            del self.there.shown[number]


class WithoutAName(Case):
    """Neither the person's name nor another one is set, and the switch is on, as on the first
    day."""

    SAYS = ("JobOS does not know your name yet, so nobody can be told that it was said. Set it "
            "under Settings of the job.")

    def settings(self):
        self.write(ADMIN, "/settings")
        return self.last(ADMIN).text

    def test_settings_say_so_until_one_is_set(self):
        self.assertTrue(self.settings().endswith(f"\n\n{self.SAYS}"), self.settings())
        for names, says in (({"person": "Maria"}, False), ({"person": None}, True),
                            ({"others": ["Mia"]}, False), ({"others": None}, True)):
            with self.subTest(names=names):
                self.store.job_settings.change(self.job, names, "command")
                self.assertIs(self.SAYS in self.settings(), says)

    def test_nobody_is_told_so_who_does_not_want_that_message(self):
        self.settings()
        self.press(ADMIN, "Somebody said your name: on")
        self.assertNotIn("your name yet", self.last(ADMIN).text)
        self.press(ADMIN, "Somebody said your name: off")
        self.assertIn(self.SAYS, self.last(ADMIN).text)


class TheMessage(Said):
    def test_everybody_who_sees_the_record_gets_the_sentence(self):
        self.says("What do you think, Maria?", 30)
        for who in (OWNER, ADMIN, READER):
            self.assertEqual(self.texts(who), ["Somebody said Maria: What do you think, Maria?"])
        self.assertEqual(self.texts(KEEPER), [])
        shown = self.last(OWNER)
        self.assertEqual(shown.marks, [("bold", "Somebody said Maria:")])
        self.assertEqual(shown.rows, [["Not meant"]])
        self.assertFalse(shown.quiet)

    def test_the_two_before_it_are_with_it(self):
        self.says("The first point is done.", 10)
        self.says("The last one is the budget.", 20)
        self.says("I would wait.", 24, side="me")
        self.says("What do you think, Maria?", 30)
        self.assertEqual(self.texts(READER), [
            "Somebody said Maria: What do you think, Maria?\n\n"
            "Before it\nThem: The last one is the budget.\nYou: I would wait."])

    def test_not_what_was_said_minutes_ago(self):
        self.says("Good morning.", 10)
        self.says("What do you think, Maria?", 15 + live_bot.BEFORE)
        self.assertNotIn("Good morning", self.last(OWNER).text)

    def test_what_follows_goes_into_the_same_message_without_a_sound(self):
        self.says("What do you think, Maria?", 30)
        number = self.last(OWNER).number
        self.says("About the budget.", 34)
        self.says("Hm.", 40, side="me")
        self.says("Maria is on mute.", 51)
        self.assertEqual(self.texts(OWNER), [
            "Somebody said Maria: What do you think, Maria?\n\n"
            "After it\nThem: About the budget.\nYou: Hm.\nThem: Maria is on mute."])
        self.assertEqual(self.last(OWNER).number, number)
        self.assertEqual(len(self.sounds(OWNER)), 1)

    def test_a_later_one_is_a_message_of_its_own(self):
        self.says("What do you think, Maria?", 30)
        self.says("Let us go on.", 32 + live_bot.AFTER)
        self.assertEqual(len(self.texts(OWNER)), 1)
        self.assertNotIn("go on", self.last(OWNER).text)
        self.says("Maria, are you there?", 60)
        self.assertEqual(self.texts(OWNER)[1:], [
            "Somebody said Maria: Maria, are you there?\n\n"
            "Before it\nThem: What do you think, Maria?\nThem: Let us go on."])

    def test_a_sentence_from_before_that_is_heard_later_finds_its_place(self):
        """The two sides are heard one after the other."""
        self.says("What do you think, Maria?", 30)
        self.says("I would wait.", 27, side="me")
        self.assertEqual(self.texts(OWNER), [
            "Somebody said Maria: What do you think, Maria?\n\nBefore it\nYou: I would wait."])

    def test_each_that_waits_shows_what_is_known_then(self):
        """Telegram can be slow, and the words go on."""
        self.held = True
        self.says("What do you think, Maria?", 30)
        self.says("About the budget.", 34)
        self.work()
        self.assertEqual(self.texts(OWNER), [
            "Somebody said Maria: What do you think, Maria?\n\nAfter it\nThem: About the budget."])
        self.assertEqual(len(self.there.of("editMessageText")), 0)

    def test_what_was_deleted_meanwhile_is_not_shown(self):
        self.held = True
        self.says("What do you think, Maria?", 30)
        self.listener.said.clear()
        self.work()
        self.assertEqual(self.texts(OWNER), [])

    def test_nor_what_is_deleted_while_the_message_waits_for_the_network(self):
        tries, reached = [], telegram.Telegram._taken

        def away(bot, *how):
            tries.append(how)
            if len(tries) == 1:
                self.listener.said.clear()
                raise ConnectionRefusedError(errno.ECONNREFUSED, "Connection refused")
            return reached(bot, *how)

        with mock.patch.object(telegram.Telegram, "_taken", away):
            self.says("What do you think, Maria?", 30)
        self.assertEqual((len(tries), self.texts(OWNER), self.texts(READER)), (1, [], []))

    def test_who_was_taken_out_gets_nothing_more(self):
        self.says("What do you think, Maria?", 30)
        self.store.people.give(self.job, "owner", READER, None)
        self.says("About the budget.", 34)
        self.assertIn("About the budget.", self.last(ADMIN).text)
        self.assertNotIn("About the budget.", self.last(READER).text)

    def sounds(self, who):
        return [one for one in self.there.of("sendMessage")
                if one["chat_id"] == who and "Somebody said" in one["text"]]


class TheName(Said):
    def is_told(self, text, side="them"):
        """Whether a sentence brings a message, each in a call of its own."""
        self.begins(self.listener.call.since + 1)
        self.listener.said.clear()
        self.forget(OWNER)
        self.says(text, 30, side)
        return any("Somebody said" in one for one in self.texts(OWNER))

    def test_what_the_person_says_is_no_call_for_them(self):
        self.assertFalse(self.is_told("This is Maria speaking.", side="me"))
        self.assertTrue(self.is_told("This is Maria speaking."))

    def test_whoever_calls_right_after_that_is_heard(self):
        """What the person says of themselves is no message into which the call could go."""
        self.says("This is Maria speaking.", 30, side="me")
        self.says("Maria, can you hear us?", 34)
        self.assertEqual(self.last(OWNER).text, "Somebody said Maria: Maria, can you hear us?\n\n"
                                                "Before it\nYou: This is Maria speaking.")

    def test_whole_words_without_regard_to_case_and_accents(self):
        for text in ("maria?", "MARIA!", "That is Maria's.", "Ask Mar\u00eda.", "Mia, please."):
            self.assertTrue(self.is_told(text), text)
        for text in ("Marianne will do it.", "Anna-Mariah", "The miami office."):
            self.assertFalse(self.is_told(text), text)

    def test_the_first_word_of_a_whole_name_counts_and_the_others_do_not(self):
        self.assertTrue(self.is_told("Maria Santos has the numbers."))
        self.assertFalse(self.is_told("The flight goes to Santos."))

    def test_a_title_is_no_name(self):
        self.named(person="Dr. Maria Santos")
        self.assertTrue(self.is_told("Maria?"))
        self.assertFalse(self.is_told("The dr said so."))

    def test_a_script_without_spaces(self):
        self.named(person="\u7530\u4e2d \u592a\u90ce", others=[])
        self.assertTrue(self.is_told("\u7530\u4e2d\u3055\u3093\u306f\u3069\u3046\u601d\u3044"
                                     "\u307e\u3059\u304b"))

    def test_without_a_name_nobody_is_called(self):
        self.named(person="", others=[])
        self.assertFalse(self.is_told("Maria?"))

    def test_the_name_that_was_said_is_the_one_in_the_message(self):
        self.says("Mia, please.", 30)
        self.assertEqual(self.last(OWNER).text, "Somebody said Mia: Mia, please.")


class NotMeant(Said):
    def test_the_same_name_is_quiet_for_ten_minutes_and_for_that_person(self):
        self.says("Maria is a nice name.", 30)
        self.assertEqual(self.press(READER, "Not meant"),
                         "Maria is quiet for ten minutes of this call.")
        self.says("It is.", 34)
        self.assertNotIn("It is.", self.last(READER).text, "the message stays as it is")
        self.now += 60
        self.says("Maria again.", 90)
        self.assertEqual((len(self.texts(READER)), len(self.texts(OWNER))), (1, 2))
        self.says("Mia, please.", 130)
        self.assertEqual(len(self.texts(READER)), 2, "it is another name")
        self.now += live_bot.QUIET
        self.says("Maria?", 800)
        self.assertEqual(len(self.texts(READER)), 3)

    def test_the_next_call_is_another_matter(self):
        self.says("Maria is a nice name.", 30)
        self.press(OWNER, "Not meant")
        self.begins(self.listener.call.since + 60)
        self.says("Maria?", 200)
        self.assertIn("Somebody said Maria: Maria?", self.texts(OWNER))

    def test_a_press_after_the_call_does_nothing(self):
        self.says("Maria is a nice name.", 30)
        self.ends()
        self.assertEqual(self.press(OWNER, "Not meant"), "This call is over.")
        self.begins(self.listener.call.since + 700)
        self.assertEqual(self.press(OWNER, "Not meant"), "This call is over.")
        self.says("Maria?", 730)
        self.assertIn("Somebody said Maria: Maria?", self.texts(OWNER))

    def test_data_that_nobody_knows_does_nothing(self):
        for data in ("live:", "live:not", "live:not:x:y", f"live:not:{self.listener.call.since}"):
            self.assertIn(self.press_data(OWNER, data), ("This call is over.", ""), data)


class WhenItIsWanted(Said):
    def test_the_switch(self):
        self.assertEqual(self.calls.wants(self.job), ["Maria Santos", "Mia"])
        self.store.outbox.turn(self.job, "name", False)
        self.assertIsNone(self.calls.wants(self.job))
        self.says("What do you think, Maria?", 30)
        self.assertEqual(self.texts(OWNER), [])

    def test_it_stands_in_settings(self):
        self.write(OWNER, "/settings")
        self.assertIn(["Somebody said your name: on"], self.last(OWNER).rows)

    def test_the_page_is_told_of_the_speech_model_where_somebody_wants_names(self):
        self.listener.fetches = "The server fetches it."
        self.assertEqual(self.calls.model(self.job), "The server fetches it.")
        self.store.outbox.turn(self.job, "name", False)
        self.assertEqual(self.calls.model(self.job), "")

    def test_a_job_without_a_bot_wants_nothing(self):
        self.store.people.disconnect(self.job)
        self.assertIsNone(self.calls.wants(self.job))
        self.says("What do you think, Maria?", 30)


class TooSlow(Said):
    """A computer that does not keep up with the call."""

    def names(self):
        return [text for text in self.texts(OWNER) if text.startswith("Somebody said")]

    def warned(self):
        self.deliver()
        return [text for text in self.texts(OWNER) if text.startswith(live_bot.TOO_SLOW)]

    def test_a_name_is_told_up_to_a_minute_after_it_was_said(self):
        self.says("What do you think, Maria?", 30, late=59)
        self.assertEqual((len(self.names()), self.warned()), (1, []))
        self.assertEqual(self.calls.late(self.listener.call), 0)

    def test_a_later_one_is_counted_and_the_person_is_told_once_what_it_means(self):
        for at in (30, 60, 90):
            self.says("What do you think, Maria?", at, late=60)
        self.assertEqual(self.names(), [])
        self.assertEqual(self.warned(), [f"{live_bot.TOO_SLOW}\nSo you may not be told when "
                                         "somebody says your name."])
        self.assertEqual(self.last(OWNER).rows, [["Transcript"], ["Menu"]])
        self.assertEqual(self.calls.late(self.listener.call), 3)

    def test_it_counts_from_the_name_and_not_from_the_end_of_a_long_piece(self):
        text = "Maria, are you there? " + "We go on with the next point. " * 9
        self.says(text, 30, seconds=28, late=33)
        self.assertEqual((self.names(), self.calls.late(self.listener.call)), ([], 1))
        self.says("We go on with the next point. " * 9 + "Right, Maria?", 130, seconds=28, late=33)
        self.assertEqual((len(self.names()), self.calls.late(self.listener.call)), (1, 1))

    def test_one_from_before_the_name_that_was_told_is_counted(self):
        """The newest is heard first there."""
        self.says("What do you think, Maria?", 60)
        self.says("Maria, can you hear us?", 20)
        self.assertEqual((len(self.names()), self.calls.late(self.listener.call)), (1, 1))
        self.assertEqual(len(self.warned()), 1)

    def test_any_sentence_of_the_others_that_comes_so_late_is_a_sign_of_it(self):
        self.says("I say something.", 20, side="me", late=60)
        self.says("Shall we start?", 40, late=59)
        self.assertEqual(self.warned(), [])
        self.says("Shall we start?", 80, late=60)
        self.assertEqual((len(self.warned()), self.calls.late(self.listener.call)), (1, 0))

    def test_so_is_talk_that_nobody_hears(self):
        self.calls.passed(self.listener.call)
        self.calls.passed(self.listener.call)
        self.deliver()
        self.assertEqual(len(self.warned()), 1)

    def test_whoever_wants_no_names_hears_nothing_of_it(self):
        self.store.outbox.turn(self.job, "name", False)
        self.calls.passed(self.listener.call)
        self.says("What do you think, Maria?", 30, late=60)
        self.deliver()
        self.assertEqual(self.texts(OWNER), [])

    def test_the_next_call_is_another_matter(self):
        self.says("What do you think, Maria?", 30, late=60)
        self.begins(self.listener.call.since + 300)
        self.assertEqual(self.calls.late(self.listener.call), 0)
        self.calls.passed(self.listener.call)
        self.deliver()
        self.assertEqual(len(self.warned()), 2)


class NothingStaysAndNothingComesLate(Said):
    def test_a_name_that_nobody_can_be_told_is_forgotten(self):
        """The network is away for longer than anybody wants to know of it, and comes back before
        the bot has given up. It is played here: Windows tries for two seconds to reach a port at
        which nobody listens, and gets there when somebody does again."""
        self.patched(live_bot, "NAME_LASTS", 5.05)      # and it is heard after five
        self.patched(live_bot.desk, "PATIENCE", 5.0)
        tries, reached = [], telegram.Telegram._taken

        def away(bot, *how):
            tries.append(time.monotonic())
            if tries[-1] < tries[0] + 0.3:
                raise ConnectionRefusedError(errno.ECONNREFUSED, "Connection refused")
            return reached(bot, *how)

        with mock.patch.object(telegram.Telegram, "_taken", away), \
                self.assertLogs("jobos", logging.DEBUG) as logged:
            logging.getLogger("jobos").debug("the test")
            self.says("What do you think, Quokka Maria?", 30)
        self.assertTrue(tries)
        self.deliver()
        self.assertEqual(self.texts(OWNER), [])
        self.assertNotIn("Quokka", "".join(logged.output))
        self.assertNotIn("Quokka", "\n".join(self.store._connection.iterdump()))

    def test_one_that_was_shown_is_in_no_record_either(self):
        self.says("What do you think, Quokka Maria?", 30)
        self.assertIn("Quokka", self.last(OWNER).text)
        self.assertNotIn("Quokka", "\n".join(self.store._connection.iterdump()))

    def test_nor_does_the_bot_keep_a_word_of_it(self):
        """The words are the listener's alone, and go with what the person deletes, some hours
        after the call or with the next one."""
        self.says("The last point is the numbat.", 26)
        self.says("What do you think, Quokka Maria?", 30)
        self.says("About the echidna.", 34)
        for word in ("numbat", "Quokka", "echidna"):
            self.assertIn(word, self.last(OWNER).text)
            self.assertNotIn(word, repr([vars(one) for one in self.calls._mentions.values()]))
        self.says("I am back.", 38 + live_bot.AFTER, side="me")
        self.calls._show(self.line, self.calls._mentions[self.job])
        self.assertEqual(len(self.there.of("editMessageText")), 3, "nothing has changed since")

    def test_show_gives_up_at_its_moment(self):
        desk = self.bots.desk(self.job, "live")
        screen = live_bot.Screen(("late",))
        self.assertIsNone(desk.show(OWNER, screen, until=time.monotonic() - 1))
        self.assertEqual(self.texts(OWNER), [])
        self.assertIsNotNone(desk.show(OWNER, screen, until=time.monotonic() + 60))

    def test_also_where_it_waited_for_its_turn(self):
        """Something else was being shown to that person for as long."""
        has, over = threading.Event(), threading.Event()

        def shows():
            with self.line._turn(OWNER):
                has.set()
                over.wait(20)

        thread = threading.Thread(target=shows)
        thread.start()
        self.addCleanup(thread.join)
        has.wait(20)
        until = time.monotonic() + 0.05
        threading.Timer(0.2, over.set).start()
        self.assertIsNone(self.bots.desk(self.job, "live").show(
            OWNER, live_bot.Screen(("late",)), until=until))
        self.assertEqual(self.texts(OWNER), [])


if __name__ == "__main__":
    unittest.main()
