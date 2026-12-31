"""What comes for a bot from Telegram: who is answered, by which part, and what a restart leaves."""

import threading
import time
import unittest
from unittest import mock

from jobos import files
from jobos.server import run
from jobos.server.bot import bots, desk, people, telegram
from jobos.server.bot.bots import Bots, Reception
from jobos.server.bot.feature import MENU, ROLES, Button, Feature, Person, Screen
from tests.bot_case import ADMIN, KEEPER, NAMES, NOW, OWNER, READER, STRANGER, BotCase
from tests.telegram_stand_in import READ_BY_ANOTHER, TOKEN, refusal, slow_down
from tests.test_bot_desk import Case, Part

LATER = desk.Line.later

GROUP = {"id": -100200, "type": "supergroup", "title": "Everybody"}


class Presses(Case):
    def test_a_screen_takes_the_place_of_the_message(self):
        self.part.gives = Screen(("The part.",), ((Button("More", "more:1"), MENU),))
        self.write(OWNER, "/menu")
        menu = self.last(OWNER)
        self.assertEqual(self.press(OWNER, "Part"), "")
        self.assertEqual([(shown.number, shown.text) for shown in self.chat(OWNER)],
                         [(menu.number, "The part.")])
        self.press(OWNER, "More")
        self.assertEqual([(press.data, press.on, press.who.number, press.job)
                          for press in self.part.got],
                         [("", menu.number, OWNER, "acme"), ("more:1", menu.number, OWNER, "acme")])

    def test_a_text_is_a_short_notice_and_nothing_leaves_all_as_it_is(self):
        for gives, notice in (("It is over.", "It is over."), (None, ""),
                              ("x" * 201, "x" * 199 + "…")):
            self.part.gives = gives
            self.assertEqual(self.press_data(OWNER, "part:x"), notice)
        self.assertEqual(self.there.of("sendMessage", "editMessageText"), [])

    def test_the_press_is_answered_before_anything_is_shown(self):
        self.part.gives = Screen(("The part.",))
        self.press_data(OWNER, "part:x")
        self.assertEqual([method for method, _ in self.there.asked],
                         ["answerCallbackQuery", "editMessageText"])

    def test_one_that_takes_long_is_answered_at_once(self):
        go_on, answered = threading.Event(), []

        def slow(press):
            go_on.wait(20)
            return "Done after all."

        self.part.gives = slow
        with mock.patch.object(bots, "QUICK", 0.05):
            answered.append(self.press_data(OWNER, "part:x"))
        self.assertEqual((answered, self.texts(OWNER)), ([""], []))
        go_on.set()
        self.assertEqual([fields["text"] for fields in self.there.waits_for(1, "sendMessage")],
                         ["Done after all."])
        self.assertEqual(len(self.there.of("answerCallbackQuery")), 1)

    def test_what_a_part_leaves_for_later_comes_after_the_answer(self):
        def works(press):
            press.desk.later(lambda: press.desk.show(press.who, Screen(("Found.",)), on=press.on))
            return "Looking..."

        self.part.gives = works
        self.assertEqual(self.press_data(OWNER, "part:x", 5), "Looking...")
        self.assertEqual([(shown.number, shown.text) for shown in self.chat(OWNER)],
                         [(5, "Found.")])

    def test_the_role_is_read_at_each_press(self):
        self.part.gives = "Done."
        said = {}
        for who in (OWNER, ADMIN, READER, KEEPER, STRANGER):
            said[who] = [self.press_data(who, "part:done:7"), self.press_data(who, "part:more")]
        no = bots.NOT_YOURS
        self.assertEqual(said, {OWNER: ["Done.", "Done."], ADMIN: ["Done.", "Done."],
                                READER: [no, "Done."], KEEPER: [no, no], STRANGER: [no, no]})
        self.assertEqual(len(self.part.got), 5)

    def test_a_button_on_an_old_message_goes_by_the_role_of_today(self):
        self.desk.show(ADMIN, Screen(("Finished?",), ((Button("Done", "done:7"),),)))
        self.part.gives = "Done."
        self.assertEqual(self.press(ADMIN, "Done"), "Done.")
        self.store.people.give("acme", "owner", ADMIN, "subscriber")
        self.assertEqual(self.press(ADMIN, "Done"), bots.NOT_YOURS)
        self.store.people.give("acme", "owner", ADMIN, None)
        self.assertEqual(self.press(ADMIN, "Done"), bots.NOT_YOURS)
        self.assertEqual(len(self.part.got), 1)

    def test_what_took_an_admin_goes_to_nobody_who_is_none_any_more(self):
        """The answer can have a task and its reply, and the work for it can take a while."""
        def demoted(press):
            self.store.people.give("acme", "owner", ADMIN, "subscriber")
            return Screen(("Task 7: they want the list.",))

        self.part.gives = demoted
        self.assertEqual(self.press_data(ADMIN, "part:done:7", 5), "")
        self.assertEqual(self.chat(ADMIN), [])
        self.store.people.give("acme", "owner", ADMIN, "admin")
        self.press_data(ADMIN, "part:more", 5)      # which a subscriber may press as well
        self.assertEqual(self.texts(ADMIN), ["Task 7: they want the list."])

    def test_nor_what_comes_of_words_that_an_admin_wrote(self):
        self.part.gives = lambda press: self.store.people.give(
            "acme", "owner", ADMIN, "subscriber") and Screen(("Task 7: noted.",))
        self.desk.ask(ADMIN, "7", "What is it about?", least="admin")
        self.write(ADMIN, "The list")
        self.assertEqual(self.texts(ADMIN), ["What is it about?"])

    def test_a_message_from_before_the_bot_was_connected_anew_does_nothing(self):
        """The task of that number can be one of another job by now."""
        def card():
            self.desk.show(OWNER, Screen(("Task 7",), ((Button("Done", "done:7"),),)))
            return self.last(OWNER).number
        self.part.gives, old = "Done.", card()
        self.store.people.disconnect("acme")
        self.bots.end()
        self.store.people.connect("acme", 1234567890, "acme_example_bot",
                                  Person(OWNER, "Maria", "owner", "maria"), message=old + 1)
        self.assertEqual(self.press(OWNER, "Done", old), "")
        self.assertEqual(self.part.got, [])
        self.assertEqual((self.last(OWNER).text, self.last(OWNER).rows),
                         (bots.EARLIER.parts[0], [["Menu"]]))
        self.assertGreater(card(), old + 1)
        self.assertEqual(self.press(OWNER, "Done"), "Done.")

    def test_one_of_a_part_that_is_not_there(self):
        self.assertEqual(self.press_data(OWNER, "gone:1"), bots.ANOTHER)
        self.assertEqual(self.press_data(OWNER, ""), bots.ANOTHER)

    def test_a_part_that_cannot_be_used_says_why(self):
        self.part.why = "Your agent has not this job yet: jobos hermes install acme"
        self.assertEqual(self.press_data(OWNER, "part:"), "")
        self.assertEqual((self.last(OWNER).text, self.last(OWNER).rows),
                         (self.part.why, [["Menu"]]))
        self.assertEqual(self.part.got, [])

    def test_a_part_that_fails_is_said_and_its_words_stay_out_of_the_log(self):
        seen = " ".join(["what", "stood", "there"])

        def fails(press):
            raise ValueError(seen)

        self.part.gives = fails
        with self.assertLogs("jobos.server.bot", "ERROR") as logged:
            self.assertEqual(self.press_data(OWNER, "part:x"), bots.FAILED)
        self.assertNotIn(seen, "".join(logged.output))
        self.part.gives = "Well."
        self.assertEqual(self.press_data(OWNER, "part:x"), "Well.")


class Messages(Case):
    def test_what_answers_nothing_opens_the_menu(self):
        for text in ("Hello", "/menu", "/start", "/menu@acme_example_bot", "/what is this", "/"):
            self.write(OWNER, text)
            self.assertEqual((self.last(OWNER).text, self.last(OWNER).marks),
                             ("JobOS, Acme Ltd", [("bold", "JobOS, Acme Ltd")]), text)
        self.assertIn("Part", self.last(OWNER).buttons)
        self.assertLessEqual({len(row) for row in self.last(OWNER).rows}, {1, 2})
        self.write(KEEPER, "Hello")
        self.assertNotIn("Part", self.last(KEEPER).buttons)

    def test_a_part_that_holds_gets_every_message_but_the_commands(self):
        self.part.takes_all, self.part.gives = True, Screen(("Noted.",))
        self.write(READER, "one")
        self.write(READER, "two", picture=b"picture")
        self.assertEqual([(press.what, press.data, text, picture)
                          for press, text, picture in self.part.got],
                         [("", "", "one", None), ("", "", "two", b"picture")])
        self.assertEqual(self.texts(READER), ["Noted.", "Noted."])
        self.write(READER, "/menu")
        self.write(KEEPER, "one")
        self.assertEqual(len(self.part.got), 2)
        self.assertIn("JobOS", self.last(KEEPER).text)

    def test_what_it_cannot_take_is_said(self):
        self.part.takes_all = True
        self.write(READER, None, voice={"file_id": "x", "duration": 3})
        self.assertIn("words and pictures", self.last(READER).text)
        self.write(READER, "", document={"file_id": "x", "mime_type": "application/zip"})
        self.assertIn("words and pictures", self.last(READER).text)
        self.assertEqual(self.part.got, [])

    def test_nor_are_the_words_under_it_taken_for_all_of_it(self):
        """They are about the file, and what comes of them would be about something else."""
        self.part.takes_all = True
        for kind, more in (("document", {"mime_type": "text/plain"}), ("document", {}),
                           ("audio", {"mime_type": "audio/ogg"}), ("voice", {}),
                           ("video", {"mime_type": "video/mp4"}), ("animation", {})):
            with self.subTest(kind=kind, **more):
                self.desk.ask(READER, "1", "What is it about?")
                self.write(READER, None, caption="What is in this file?",
                           **{kind: {"file_id": "x", **more}})
                self.assertEqual(self.last(READER).text, bots.NO_WORDS.parts[0])
        self.assertEqual(self.part.got, [])

    def test_a_picture_that_is_sent_as_a_file_is_one(self):
        self.part.takes_all = True
        self.there.files["page.png"] = b"png"
        self.write(READER, None, document={"file_id": "page.png", "mime_type": "image/png"})
        self.assertEqual(self.part.got[0][1:], ("", b"png"))

    def test_a_question_goes_before_a_part_that_holds(self):
        self.part.takes_all = True
        self.desk.ask(READER, "1", "What is it about?")
        self.write(READER, "The plan")
        self.write(READER, "More")
        self.assertEqual([press.what for press, *_ in self.part.got], ["1", ""])

    def test_what_comes_too_late_for_a_question_is_for_no_part_that_holds(self):
        """That part can be the chat of a meeting, and others get answers from the same one."""
        self.part.takes_all = True
        self.desk.ask(ADMIN, "1", "What shall it say?", seconds=60, least="admin")
        self.now += 61
        self.write(ADMIN, "Tell nobody yet")
        self.assertEqual((self.part.got, self.last(ADMIN).text), ([], bots.TOO_LATE.parts[0]))
        self.write(ADMIN, "What was said?")
        self.assertEqual([text for _, text, _ in self.part.got], ["What was said?"])

    def test_nor_what_somebody_writes_who_may_not_answer_it_any_more(self):
        self.part.takes_all = True
        self.desk.ask(ADMIN, "1", "What shall it say?", least="admin")
        self.store.people.give("acme", "owner", ADMIN, "subscriber")
        self.write(ADMIN, "Tell nobody yet")
        self.assertEqual((self.part.got, self.last(ADMIN).text), ([], bots.TOO_LATE.parts[0]))

    def test_but_a_key_of_that_part_is_for_it(self):
        self.part.takes_all, self.part.is_key = True, lambda text: text == "End"
        for later in (0, 61):
            self.desk.ask(ADMIN, "1", "What shall it say?", seconds=60)
            self.now += later
            self.write(ADMIN, "End")
        self.assertEqual([(press.what, text) for press, text, _ in self.part.got],
                         [("", "End"), ("", "End")])


class Menu(BotCase):
    def test_who_am_i(self):
        for who, role in ((OWNER, "Owner"), (ADMIN, "Admin"), (READER, "Subscriber"),
                          (KEEPER, "Maintenance only")):
            self.write(who, "/menu")
            self.press(who, "Who am I")
            name, at = NAMES[who]
            at = f" (@{at})" if at else ""
            self.assertTrue(self.last(who).text.startswith(
                f"You are {name}{at}, and your role is {role}.\n\nYou "), self.last(who).text)
            self.press(who, "Menu")
            self.assertIn("Who am I", self.last(who).buttons)
            self.assertEqual(len(self.chat(who)), 1)

    def test_every_role_has_two_buttons_in_a_row(self):
        for who in (OWNER, ADMIN, READER, KEEPER):
            self.write(who, "/menu")
            *rows, last = self.last(who).rows
            self.assertEqual(({len(row) for row in rows}, len(last) <= 2), ({2}, True))

    def test_help_says_what_telegram_can_read(self):
        self.write(READER, "/help")
        self.assertIn("Telegram can read it", self.last(READER).text)
        self.write(READER, "/whoami")
        self.assertIn("Subscriber", self.last(READER).text)

    def test_every_role_is_told_what_it_may(self):
        from jobos.server.bot import menu
        self.assertEqual(set(menu.MAY), set(ROLES))


class Nobody(Case):
    def test_a_stranger_gets_no_answer(self):
        self.part.takes_all = True
        for text in ("Hello", "/start", "/menu"):
            self.write(STRANGER, text)
        self.write(STRANGER, None, picture=b"x")
        self.assertEqual(self.there.asked, [])
        self.assertEqual([one.name for one in self.store.people.strangers("acme")], ["Eve"])

    def test_a_group_gets_none_either_and_is_left(self):
        for who in (OWNER, STRANGER):
            self.there.writes(who, "/menu", *NAMES[who], chat=GROUP)
            self.there.presses(who, "part:x", 1, *NAMES[who], chat=GROUP)
            self.there.joins(who, "member", GROUP)
            self.there.joins(who, "left", GROUP)
        self.once()
        self.assertEqual(self.there.asked, [("leaveChat", {"chat_id": -100200})] * 6)
        self.assertEqual((self.part.got, self.store.people.strangers("acme")), ([], []))

    def test_who_blocks_the_bot_and_starts_it_again(self):
        self.there.joins(READER, "kicked", None, *NAMES[READER])
        self.once()
        self.assertTrue(self.store.people.person("acme", READER).blocked)
        self.there.joins(READER, "member", None, "Ada B", "ada")
        self.once()
        self.assertEqual(self.store.people.person("acme", READER),
                         Person(READER, "Ada B", "subscriber", "ada"))
        self.assertEqual(self.there.asked, [])


class Restart(Case):
    def test_what_came_while_the_server_was_away_is_done(self):
        self.part.gives = "Done."
        self.there.presses(OWNER, "part:x", 1, *NAMES[OWNER])
        self.bots.end()
        self.once()
        self.assertEqual(len(self.part.got), 1)

    def test_nothing_is_done_twice(self):
        self.part.gives = "Done."
        self.press_data(OWNER, "part:x")
        self.bots.end()
        self.once()
        self.assertEqual((len(self.part.got), self.there.given[-1]), (1, 2))

    def test_what_the_server_was_at_when_it_ended_is_told_and_not_done_again(self):
        self.part.gives = mock.Mock(side_effect=SystemExit)
        self.there.presses(OWNER, "part:x", 1, *NAMES[OWNER])
        self.there.writes(STRANGER, "Hello", *NAMES[STRANGER])
        with mock.patch.object(Reception, "_do", side_effect=SystemExit):
            with self.assertRaises(SystemExit):
                self.once()
        self.bots.end()
        self.once()
        self.assertEqual(self.part.got, [])
        self.assertIn("started anew", self.last(OWNER).text)
        self.assertEqual(len(self.there.of("sendMessage")), 1)
        self.once()
        self.assertEqual(len(self.there.of("sendMessage")), 1)

    def test_one_during_which_the_server_ended_is_told_too(self):
        self.part.gives = lambda press: self.line.stop.set()
        self.press_data(READER, "part:x")
        self.bots.end()
        self.once()
        self.assertEqual((len(self.part.got), self.texts(READER)), (1, [bots.CUT_OFF.parts[0]]))

    def test_who_waits_for_several_things_is_told_once(self):
        outbox = self.store.outbox
        for who in (READER, OWNER, READER):
            outbox.at_work("acme", who)
        for _ in range(2):
            outbox.cut_off("acme", bots.CUT_OFF)
            self.deliver()
        self.assertEqual(self.got(), {who: [bots.CUT_OFF.parts[0]] for who in (OWNER, READER)})

    def test_an_update_that_nobody_can_read_does_not_come_for_ever(self):
        self.there._put({"message": {"nothing": "of a message"}})
        with self.assertLogs("jobos.server.bot", "ERROR"):
            self.write(OWNER, "/menu")
        self.assertIn("JobOS", self.last(OWNER).text)


class Parts(unittest.TestCase):
    def test_only_a_part_that_can_be_one_is_taken_in(self):
        class One(Feature):
            name = "one"

        there = Bots(None, None)
        there.add(One())
        with self.assertRaisesRegex(ValueError, "two parts"):
            there.add(One())
        for name, value in (("name", "A"), ("least", "guest"), ("tells", ("news",))):
            part = type("Two", (Feature,), {"name": "two", name: value})()
            with self.assertRaises(ValueError):
                there.add(part)
        self.assertEqual((list(there.features)[-1], "two" in there.features), ("one", False))


class Served(Case):
    """The bots with their threads, as a server has them."""

    def setUp(self):
        super().setUp()
        self.patched(desk.Line, "later", LATER)
        self.patched(bots, "IDLE", 0.05)
        self.stop = threading.Event()

    def serve(self):
        self.serving = threading.Thread(target=self.bots.run, args=(self.stop, 0.02))
        self.serving.start()
        self.addCleanup(self.serving.join, 20)
        self.addCleanup(self.stop.set)

    def until(self, true):
        until = time.monotonic() + 20
        while not true() and time.monotonic() < until:
            time.sleep(0.01)
        self.assertTrue(true())

    def threads(self):
        return [thread.name for thread in threading.enumerate()
                if thread.name.startswith("jobos-bot-")]

    def test_a_press_is_done_and_what_is_told_goes_out(self):
        self.part.gives = lambda press: press.desk.later(
            lambda: press.desk.show(press.who, Screen(("Found.",))))
        self.serve()
        self.there.presses(READER, "part:x", 1, *NAMES[READER])
        self.there.waits_for(1, "sendMessage")
        self.desk.tell("meetings", "1", Screen(("It has begun.",)))
        self.there.waits_for(4, "sendMessage")
        self.assertEqual(self.got(), {OWNER: ["It has begun."], ADMIN: ["It has begun."],
                                      READER: ["Found.", "It has begun."]})
        self.stop.set()
        self.serving.join(20)
        self.until(lambda: not self.threads())

    def waited(self):
        """For whom the records say that the bot is at something."""
        return [who for who, in self.store._all("SELECT person FROM bot_work ORDER BY number")]

    def test_who_waits_for_what_the_end_of_the_server_cut_off_is_told(self):
        for left_for_later in (False, True):
            with self.subTest(left_for_later=left_for_later):
                go_on, done = threading.Event(), []

                def slow():
                    go_on.wait(20)
                    done.append(True)
                    return "Done after all."

                self.addCleanup(go_on.set)
                self.part.gives = (lambda press: press.desk.later(slow, press.who)) \
                    if left_for_later else lambda press: slow()
                self.there.shown.clear()
                first = self.store.people.first("acme")
                with mock.patch.object(bots, "QUICK", 0.01), \
                        mock.patch.object(bots, "ENDING", 0.05):
                    self.stop.clear()
                    self.serve()
                    self.there.presses(READER, "part:x", 1, *NAMES[READER])
                    self.until(lambda: self.waited() and
                               self.store.people.first("acme") > first)
                    self.stop.set()
                    self.serving.join(20)
                go_on.set()
                self.until(lambda: done and not self.threads())
                self.assertEqual(({*self.waited()}, self.texts(READER)), ({READER}, []))
                self.stop.clear()
                self.serve()
                self.until(lambda: self.chat(READER))
                self.stop.set()
                self.serving.join(20)
                self.assertEqual((self.waited(), self.got()),
                                 ([], {READER: [bots.CUT_OFF.parts[0]]}))

    def test_nobody_waits_for_what_is_done(self):
        seen, go_on = [], threading.Event()

        def slow():
            go_on.wait(20)
            seen.append(self.waited())

        self.desk.later(slow)
        self.assertEqual(self.waited(), [])
        self.desk.later(slow, READER)
        self.desk.later(slow, self.store.people.person("acme", OWNER))
        self.assertEqual(self.waited(), [READER, OWNER])
        go_on.set()
        self.until(lambda: len(seen) == 3 and not self.waited())
        ended = self.line.begin(lambda: None, "work")
        ended.join(20)
        self.line.waits(READER, ended)
        self.assertEqual(self.waited(), [])

    def test_each_part_looks_by_itself_now_and_then(self):
        class Fails(Feature):
            name = "fails"

            def look(self, desk):
                raise OSError("no disk")

        looks = []
        self.bots.features = {"fails": Fails(), **self.bots.features}
        self.part.look = lambda desk: looks.append(desk.job)
        self.store.add_job("globex", "Globex")
        with self.assertLogs("jobos.server.bot", "ERROR") as logged:
            self.serve()
            self.until(lambda: looks)
            time.sleep(0.2)
            self.assertEqual(looks, ["acme"])
            self.assertEqual(len(logged.output), 1)
            with mock.patch.object(bots, "LOOKS", 0.05):
                self.until(lambda: len(looks) > 2)

    def test_a_message_that_gets_through_has_its_buttons_answered_at_once(self):
        self.patched(bots, "PAUSES", (60.0, 60.0))
        self.part.gives = "Done."
        self.there.stop()
        with self.assertLogs("jobos.server.bot", "WARNING"):
            self.serve()
            self.until(lambda: self.store.people.bot("acme").failed_at)
        self.there.start()
        self.there.presses(READER, "part:x", 1, *NAMES[READER])
        self.desk.tell("meetings", "1", Screen(("It has begun.",)))
        self.assertEqual(len(self.there.waits_for(1, "answerCallbackQuery")), 1)
        self.assertIsNone(self.store.people.bot("acme").failed_at)

    def test_the_end_does_not_wait_for_a_network_that_is_away(self):
        self.patched(bots, "PAUSES", (60.0, 60.0))
        self.there.stop()
        with self.assertLogs("jobos.server.bot", "WARNING"):
            self.serve()
            self.until(lambda: self.store.people.bot("acme").failed_at)
        self.stop.set()
        self.serving.join(20)
        self.assertEqual(self.threads(), [])

    def test_the_end_does_not_wait_while_telegram_wants_a_rest(self):
        """Also where the thread that waits has its turn only once everything is told to end."""
        self.patched(bots, "PAUSES", (60.0, 60.0))
        self.there.answers["getUpdates"] = [slow_down(60)]
        waits = self.line.stop.wait

        def late(seconds=None):
            ended = waits(seconds)
            time.sleep(0.2 if ended else 0)
            return ended

        with mock.patch.object(self.line.stop, "wait", late), \
                self.assertLogs("jobos.server.bot", "WARNING"):
            self.serve()
            self.until(lambda: self.store.people.bot("acme").failed_at)
            self.stop.set()
            self.serving.join(20)
        self.assertEqual(self.threads(), [])

    def test_telegram_is_asked_no_sooner_than_it_wants(self):
        self.patched(bots, "PAUSES", (0.01, 0.01))
        self.there.answers["getUpdates"] = [slow_down(1)]
        began = time.monotonic()
        with self.assertLogs("jobos.server.bot", "WARNING"):
            self.serve()
            self.until(lambda: len(self.there.given) > 1)
        self.assertGreaterEqual(time.monotonic() - began, 1.0)

    def test_the_end_waits_for_a_part_that_is_at_work(self):
        began, ended = threading.Event(), []

        def works():
            began.set()
            time.sleep(0.2)
            ended.append(self.store.people.bot("acme").name)

        self.desk.later(works)
        self.assertTrue(began.wait(20))
        self.bots.end()
        self.assertEqual(ended, ["acme_example_bot"])

    def test_a_bot_that_is_disconnected_is_served_no_more_and_a_new_one_is(self):
        self.serve()
        self.until(lambda: self.there.given)
        self.store.people.disconnect("acme")
        self.until(lambda: not self.threads())
        self.assertIsNone(self.part.desk("acme"))
        self.connect("acme")
        self.there.writes(OWNER, "/menu", *NAMES[OWNER])
        self.assertEqual(len(self.there.waits_for(1, "sendMessage")), 1)

    def test_one_that_was_connected_anew_is_another_one(self):
        """Also where nobody looked in between."""
        before = self.line
        self.store.people.disconnect("acme")
        self.now += 1
        self.connect("acme")
        self.assertIsNot(self.line, before)
        self.assertEqual((before.stop.is_set(), self.line.stop.is_set()), (True, False))

    def test_a_bot_without_its_token_is_none(self):
        files.remove(people.token_file(self.dirs, "acme"))
        self.assertIsNone(self.part.desk("acme"))
        self.bots.look()
        self.assertEqual(self.threads(), [])

    def test_a_network_that_is_away_is_said_once_and_so_is_its_return(self):
        self.there.stop()
        with self.assertLogs("jobos.server.bot", "INFO") as logged:
            with mock.patch.object(bots, "PAUSES", (0.01, 0.01)):
                self.serve()
                self.until(lambda: self.store.people.bot("acme").failed_at)
                time.sleep(0.3)
                self.there.start()
                self.until(lambda: self.store.people.bot("acme").well_at)
        self.assertEqual([record.levelname for record in logged.records
                          if "messages of" not in record.message], ["WARNING", "INFO"])
        self.assertIn("Telegram cannot be reached", logged.output[0])

    def test_another_reader_and_a_token_that_is_not_known_are_said_as_what_they_are(self):
        for answer, words in ((READ_BY_ANOTHER, "another program reads the messages"),
                              (refusal(401, "Unauthorized"), "does not know its token"),
                              (refusal(404, "Not Found"), "does not know its token")):
            reception = Reception(self.line)
            self.there.answers["getUpdates"] = [answer]
            with self.assertLogs("jobos.server.bot", "WARNING") as logged:
                with self.assertRaises(bots.TelegramError) as caught:
                    reception.once(0)
                reception.failed(caught.exception)
            self.assertIn(words, logged.output[0])
            self.assertIn(words, self.store.people.bot("acme").failure)
            self.assertNotIn(TOKEN, logged.output[0])
            reception.once(0)
            self.assertEqual(self.store.people.bot("acme").failure, "")

    def test_that_telegram_answers_is_written_down_once_a_minute(self):
        reception = Reception(self.line)
        with mock.patch.object(self.store.people, "well") as well:
            for _ in range(3):
                reception.once(0)
            self.assertEqual(well.call_count, 1)
            reception._told -= 61
            reception.once(0)
            self.assertEqual(well.call_count, 2)


class AServer(BotCase):
    def test_it_serves_the_bots_and_ends_with_them(self):
        files.write_json(self.dirs.config / "server.json",
                         {"listen": "127.0.0.1:0", "min_free_gb": 0})
        stop, ready = threading.Event(), threading.Event()
        with mock.patch.object(telegram, "ADDRESS", self.there.address):
            server = threading.Thread(target=run.serve, args=(self.dirs, None, stop, ready))
            server.start()
            self.addCleanup(server.join, 60)
            self.addCleanup(stop.set)
            self.assertTrue(ready.wait(60))
            self.there.writes(OWNER, "/menu", *NAMES[OWNER])
            self.assertEqual(len(self.there.waits_for(1, "sendMessage")), 1)
            began = time.monotonic()
            stop.set()
            server.join(60)
        self.assertFalse(server.is_alive())
        self.assertLess(time.monotonic() - began, 20)
        self.assertEqual([thread.name for thread in threading.enumerate()
                          if thread.name.startswith("jobos-bot")], [])


if __name__ == "__main__":
    unittest.main()
