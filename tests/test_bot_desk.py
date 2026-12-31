"""What the bot gives a part: messages to everybody of a role, to one person, and questions."""

import threading
import time
import unittest
from unittest import mock

from jobos.server.bot import desk
from jobos.server.bot.feature import MENU, Bold, Button, Exact, Feature, Screen
from tests.bot_case import ADMIN, KEEPER, NOW, OWNER, READER, STRANGER, BotCase
from tests.telegram_stand_in import BLOCKED, SAME, SILENT, fault, refusal, slow_down


class Part(Feature):
    """A part of the bot that these tests made up."""

    name, label, tells = "part", "Part", ("meetings", "replies", "day", "recording")

    def __init__(self):
        self.got = []
        self.gives = None
        self.why = ""
        self.takes_all = False

    def needs(self, data):
        return "admin" if data.startswith("done") else self.least

    def there(self, job):
        return self.why

    def pressed(self, press):
        self.got.append(press)
        return self.gives(press) if callable(self.gives) else self.gives

    def said(self, press, text, picture):
        self.got.append((press, text, picture))
        return self.gives(press) if callable(self.gives) else self.gives

    def holds(self, press):
        return self.takes_all


class Case(BotCase):
    def features(self):
        self.part = Part()
        return (self.part,)

    @property
    def desk(self):
        return self.part.desk("acme")

    def got(self):
        """Who has which messages."""
        return {who: self.texts(who) for who in (OWNER, ADMIN, READER, KEEPER, STRANGER)
                if self.texts(who)}

    def rows(self, table):
        return self.store._one(f"SELECT COUNT(*) FROM {table}")[0]


class Tell(Case):
    def test_everybody_of_the_role_gets_it_once(self):
        self.assertTrue(self.desk.tell("meetings", "began:1", Screen(("It has begun.",))))
        self.assertFalse(self.desk.tell("meetings", "began:1", Screen(("It has begun again.",))))
        for _ in range(3):
            self.assertTrue(self.deliver())
        self.assertEqual(self.got(), {who: ["It has begun."] for who in (OWNER, ADMIN, READER)})
        self.assertFalse(self.desk.tell("meetings", "began:1", Screen(("And again.",))))
        self.deliver()
        self.assertEqual(len(self.there.of("sendMessage")), 3)

    def test_the_least_role_says_to_whom(self):
        for least, to in (("admin", {OWNER, ADMIN}),
                          ("maintenance", {OWNER, ADMIN, READER, KEEPER})):
            self.there.shown.clear()
            self.desk.tell("recording", least, Screen((least,)), least=least)
            self.deliver()
            self.assertEqual(set(self.got()), to)

    def test_who_gets_it_is_asked_when_it_goes_out(self):
        self.desk.tell("meetings", "1", Screen(("one",)))
        self.store.people.give("acme", "owner", READER, "maintenance")
        self.store.people.give("acme", "owner", KEEPER, "subscriber")
        self.store.people.give("acme", "owner", ADMIN, None)
        self.deliver()
        self.assertEqual(self.got(), {OWNER: ["one"], KEEPER: ["one"]})

    def test_nobody_gets_what_was_told_before_they_came(self):
        self.desk.tell("meetings", "1", Screen(("one",)))
        self.now += 1
        self.store.people.wrote("acme", STRANGER, "Eve", "eve")
        self.store.people.give("acme", "owner", STRANGER, "subscriber")
        self.deliver()
        self.assertNotIn(STRANGER, self.got())

    def test_it_is_dropped_when_it_is_late(self):
        self.desk.tell("meetings", "1", Screen(("one",)), until=NOW + 60)
        self.desk.tell("meetings", "2", Screen(("two",)))
        self.now += 60
        self.deliver()
        self.assertEqual(self.got()[OWNER], ["two"])
        self.desk.tell("meetings", "3", Screen(("three",)))
        self.now += desk.LASTS
        self.deliver()
        self.assertEqual(self.got()[OWNER], ["two"])
        self.assertEqual((self.rows("bot_words"), self.rows("bot_sent")), (0, 0))

    def test_its_words_go_when_everybody_has_it(self):
        self.desk.tell("meetings", "1", Screen(("one",)))
        self.assertEqual(self.rows("bot_words"), 1)
        self.deliver()
        self.assertEqual((self.rows("bot_words"), self.rows("bot_sent"),
                          self.rows("bot_messages")), (0, 0, 1))

    def test_a_kind_that_is_off_is_not_told_and_does_not_come_later(self):
        outbox = self.store.outbox
        self.desk.tell("day", "off at first", Screen(("a day",)))
        self.desk.tell("meetings", "waits", Screen(("one",)))
        outbox.turn("acme", "meetings", False)
        self.desk.tell("meetings", "off", Screen(("two",)))
        self.assertEqual(self.rows("bot_words"), 0)
        outbox.turn("acme", "meetings", True)
        outbox.turn("acme", "day", True)
        self.deliver()
        self.assertEqual(self.got(), {})
        self.desk.tell("day", "on", Screen(("another day",)))
        self.deliver()
        self.assertEqual(self.got()[OWNER], ["another day"])

    def test_a_quiet_one_makes_no_sound(self):
        self.desk.tell("meetings", "1", Screen(("one",)), quiet=True)
        self.desk.tell("meetings", "2", Screen(("two",)))
        self.deliver()
        self.assertEqual([shown.quiet for shown in self.chat(OWNER)], [True, False])

    def test_each_person_sees_the_buttons_that_they_may_press(self):
        self.desk.tell("meetings", "1", Screen(
            (Bold("It has begun."), "\n", Exact("a *b*")),
            ((Button("Done", "done:1"), Button("More", "more")), (Button("Copy", copy="x"),),
             (Button("Another part", of="live"), MENU))))
        self.deliver()
        self.assertEqual(self.last(ADMIN).rows, [["Done", "More"], ["Copy"], ["Menu"]])
        self.assertEqual(self.last(READER).rows, [["More"], ["Copy"], ["Menu"]])
        self.assertEqual(self.last(READER).marks, [("bold", "It has begun."), ("code", "a *b*")])

    def test_what_no_message_can_be_is_refused_when_it_is_told(self):
        with self.assertRaises(ValueError):
            self.desk.tell("meetings", "1", Screen(("one",), ((Button("x", "y" * 60),),)))
        with self.assertRaisesRegex(ValueError, "does not name 'soon' in its `tells`"):
            self.desk.tell("soon", "1", Screen(("one",)))
        with self.assertRaises(ValueError):
            self.desk.tell("meetings", "1", Screen(("one",)), least="everybody")
        self.assertEqual(self.rows("bot_messages"), 0)

    def test_a_link_shows_no_preview(self):
        """Telegram would fetch the address for it."""
        self.desk.tell("meetings", "1", Screen(("https://acme.example/secret",)))
        self.deliver()
        self.desk.show(OWNER, Screen(("https://acme.example/secret",)), on=self.last(OWNER).number)
        for fields in self.there.of("sendMessage", "editMessageText"):
            self.assertEqual(fields["link_preview_options"], {"is_disabled": True})

    def test_a_deletion_takes_what_waits_but_for_whether_it_records(self):
        self.desk.tell("meetings", "1", Screen(("one",)))
        self.desk.tell("recording", "1", Screen(("Nothing is recorded.",)))
        self.deleted()
        self.deliver()
        self.assertEqual(self.got()[OWNER], ["Nothing is recorded."])

    def test_and_what_was_read_already_while_another_was_on_its_way(self):
        """What waits for somebody is read at once, and each message takes its time."""
        self.desk.tell("meetings", "1", Screen(("one",)))
        self.desk.tell("meetings", "2", Screen(("two",)))
        sends = self.line._send

        def deletes(*given):
            sent = sends(*given)
            self.deleted()
            return sent
        with mock.patch.object(self.line, "_send", deletes):
            self.assertTrue(self.deliver())
        self.assertEqual(self.got()[OWNER], ["one"])
        self.assertEqual(self.store._all("SELECT * FROM bot_words"), [])

    def deleted(self):
        """The owner deletes what was recorded in some stretch."""
        with self.store.transaction() as db:
            db.execute("INSERT INTO deletions (job, first, last, keep_notes, day_notes, asked_at, "
                       "state, removed, recordings, bytes, meetings, notes, statements, work, "
                       "replies) VALUES ('acme', 0, 1, 0, '[]', 0, 'done', '{}', 0, 0, 0, 0, 0, 0, "
                       "0)")


class Failing(Case):
    """What becomes of a message where Telegram does not take it."""

    def told(self, *answers):
        for who in (ADMIN, READER, KEEPER):
            self.store.people.give("acme", "owner", who, None)
        self.there.answers["sendMessage"] = list(answers)
        self.desk.tell("meetings", "1", Screen(("one",)))
        self.desk.tell("meetings", "2", Screen(("two",)))
        return self.deliver()

    def sent(self):
        return [fields["text"] for fields in self.there.of("sendMessage")]

    def test_one_that_may_have_arrived_is_not_sent_again(self):
        for answer in (SILENT, refusal(502, "Bad Gateway"), b"<html>"):
            with self.subTest(answer), self.assertLogs("jobos.server.bot", "WARNING") as logged:
                self.assertTrue(self.told(answer))
                self.assertTrue(self.deliver())
                self.assertEqual(self.sent(), ["one", "two"])
                self.assertNotIn("one", logged.output[0])
            self.doCleanups()
            self.setUp()

    def test_one_that_telegram_did_not_take_goes_out_later_and_the_next_one_after_it(self):
        self.assertFalse(self.told(slow_down(0)))
        self.assertEqual(self.sent(), ["one"])
        self.line._rest = 0
        self.assertTrue(self.deliver())
        self.assertEqual(self.texts(OWNER), ["one", "two"])

    def test_nothing_is_sent_while_telegram_wants_a_rest(self):
        self.assertFalse(self.told(slow_down(30)))
        self.assertGreater(self.line._rest, time.monotonic() + 25)
        self.assertFalse(self.deliver())
        self.assertEqual(self.sent(), ["one"])

    def test_the_rest_of_a_long_one_waits_and_is_not_lost(self):
        for who in (ADMIN, READER, KEEPER):
            self.store.people.give("acme", "owner", who, None)
        text = "\n".join(f"line {number}" for number in range(1200))
        for send in (lambda: self.desk.show(OWNER, Screen((text,), ((MENU,),))),
                     lambda: self.desk.tell("meetings", "1", Screen((text,), ((MENU,),)))
                     and self.deliver()):
            self.there.shown.clear()
            self.there.answers["sendMessage"] = [
                {"ok": True, "result": {"message_id": 5}}, slow_down(1), slow_down(1)]
            self.assertTrue(send())
            pieces = [fields["text"] for fields in self.there.of("sendMessage")[-5:]]
            self.assertEqual(pieces[1], pieces[2])
            self.assertEqual("\n".join([pieces[0], *pieces[3:]]), text)
            self.assertEqual(self.last(OWNER).rows, [["Menu"]])

    def test_and_ends_where_nobody_can_say_what_arrived(self):
        self.there.answers["sendMessage"] = [{"ok": True, "result": {"message_id": 5}}, SILENT]
        with self.assertLogs("jobos.server.bot", "WARNING"):
            self.assertIsNone(self.desk.show(OWNER, Screen(("line\n" * 2500,))))
        self.assertEqual(len(self.there.of("sendMessage")), 2)

    def test_what_is_told_without_a_network_goes_out_when_it_is_there_again(self):
        self.there.stop()
        self.assertFalse(self.told())
        self.there.start()
        self.assertTrue(self.deliver())
        self.assertEqual(self.texts(OWNER), ["one", "two"])

    def test_nothing_is_sent_twice_by_a_server_that_was_ended_in_the_middle(self):
        with mock.patch.object(desk.Line, "_send", side_effect=SystemExit):
            with self.assertRaises(SystemExit):
                self.told()
        self.bots.end()                 # and a new server begins with the same records
        self.assertTrue(self.deliver())
        self.assertEqual(self.sent(), ["two"])

    def test_who_has_blocked_the_bot_gets_no_further_tries(self):
        self.assertTrue(self.told(BLOCKED))
        self.assertEqual(self.sent(), ["one"])
        self.assertTrue(self.store.people.person("acme", OWNER).blocked)
        self.desk.tell("meetings", "3", Screen(("three",)))
        self.assertIsNone(self.desk.show(OWNER, Screen(("four",))))
        self.deliver()
        self.assertEqual(self.sent(), ["one"])
        self.store.people.seen("acme", OWNER, "Maria", "maria")
        self.desk.tell("meetings", "4", Screen(("five",)))
        self.deliver()
        self.assertEqual(self.sent(), ["one", "five"])


class Show(Case):
    def test_a_message_and_the_change_of_it(self):
        number = self.desk.show(READER, Screen(("one",), ((Button("Done", "done"), MENU),)))
        self.assertEqual((self.last(READER).number, self.last(READER).rows), (number, [["Menu"]]))
        self.assertEqual(self.desk.show(READER, Screen(("two",)), on=number), number)
        self.assertEqual([(shown.number, shown.text, shown.rows) for shown in self.chat(READER)],
                         [(number, "two", [])])

    def test_one_that_has_these_words_already_is_well(self):
        self.there.answers["editMessageText"] = [SAME]
        self.assertEqual(self.desk.show(READER, Screen(("one",)), on=5), 5)
        self.assertEqual(self.there.of("sendMessage"), [])

    def test_one_that_is_not_there_any_more_is_sent_anew(self):
        self.there.answers["editMessageText"] = [refusal(400, "Bad Request: message to edit not "
                                                              "found")]
        number = self.desk.show(READER, Screen(("one",)), on=5)
        self.assertEqual((self.last(READER).number, self.last(READER).text), (number, "one"))
        self.assertNotEqual(number, 5)

    def test_a_long_one_takes_several_and_the_last_has_the_buttons(self):
        number = self.desk.show(READER, Screen(("line\n" * 1500,), ((MENU,),)), on=5)
        first, second = self.chat(READER)
        self.assertEqual((first.number, first.rows, second.number, second.rows),
                         (5, [], number, [["Menu"]]))

    def test_keys_come_with_a_message_of_their_own(self):
        number = self.desk.show(READER, Screen(("Open",), keys=(("End",),)), on=5)
        self.assertNotEqual(number, 5)
        self.assertEqual((self.there.of("editMessageText"), self.last(READER).keys),
                         ([], [["End"]]))

    def test_who_has_not_the_role_any_more_gets_nothing(self):
        self.assertIsNone(self.desk.show(KEEPER, Screen(("one",))))
        self.assertIsNone(self.desk.show(READER, Screen(("one",)), least="admin"))
        self.assertIsNone(self.desk.show(STRANGER, Screen(("one",)), least="maintenance"))
        self.assertIsNotNone(self.desk.show(KEEPER, Screen(("two",)), least="maintenance"))
        self.assertEqual(self.got(), {KEEPER: ["two"]})

    def test_nor_who_lost_it_while_the_screen_waited(self):
        waits = self.line._wait

        def loses(*given):
            self.store.people.give("acme", "owner", ADMIN, "subscriber")
            return waits(*given)
        with mock.patch.object(self.line, "_wait", loses):
            self.assertIsNone(self.desk.show(ADMIN, Screen(("Task 7",)), least="admin"))
            self.store.people.give("acme", "owner", ADMIN, "admin")
            self.assertIsNone(self.desk.show(ADMIN, Screen(("Task 7",)), on=5, least="admin"))
        self.assertEqual(self.chat(ADMIN), [])

    def test_what_was_told_before_it_comes_before_it(self):
        self.desk.tell("meetings", "1", Screen(("It has begun.",)))
        self.desk.show(READER, Screen(("Suggest a reply?",)))
        self.deliver()
        self.assertEqual(self.texts(READER), ["It has begun.", "Suggest a reply?"])
        self.assertEqual(self.texts(OWNER), ["It has begun."])

    def test_it_waits_for_a_network_that_is_away_and_keeps_the_order(self):
        self.there.stop()
        self.desk.tell("meetings", "1", Screen(("one",)))
        shown = threading.Thread(target=self.desk.show, args=(READER, Screen(("two",))))
        shown.start()
        time.sleep(0.1)
        self.there.start()
        shown.join(20)
        self.assertEqual(self.texts(READER), ["one", "two"])

    def test_it_waits_while_telegram_wants_a_rest(self):
        self.there.answers["sendMessage"] = [slow_down(1)]
        began = time.monotonic()
        self.assertIsNotNone(self.desk.show(READER, Screen(("one",))))
        self.assertGreaterEqual(time.monotonic() - began, 1.0)

    def test_words_that_can_go_meanwhile_are_asked_for_after_the_wait(self):
        words = [Screen(("one",)), None, Screen(("two",)), Screen(("three",))]
        self.there.answers["sendMessage"] = [slow_down(1), slow_down(1)]
        self.assertIsNone(self.desk.show(READER, lambda: words.pop(0)))
        number = self.desk.show(READER, lambda: words.pop(0))
        self.assertEqual((words, self.texts(READER)), ([], ["three"]))
        self.assertEqual(self.desk.show(READER, lambda: Screen(("four",)), on=number), number)
        self.assertEqual(self.texts(READER), ["four"])

    def test_it_gives_up_when_nobody_waits_for_it_any_more(self):
        self.there.stop()
        got = []
        with mock.patch.object(desk, "PATIENCE", 0.05):
            shown = threading.Thread(target=lambda: got.append(
                self.desk.show(READER, Screen(("one",)))))
            shown.start()
            shown.join(10)
        self.bots.end()
        self.assertEqual(got, [None])

    def test_that_something_never_came_is_told_for_a_day(self):
        """An answer that waited in vain is kept by nobody."""
        for later, told in ((86399, ["Ask again."]), (86401, [])):
            with self.subTest(later=later):
                self.there.shown.clear()
                self.there.stop()
                with mock.patch.object(desk, "PATIENCE", 0.05):
                    self.assertIsNone(self.desk.show(READER, Screen(("one",))))
                    self.assertIsNone(self.desk.show(READER, Screen(("two",)), on=5,
                                                     lost=Screen(("Ask again.",))))
                self.now += later
                self.there.start()
                self.deliver()
                self.deliver()
                self.assertEqual(self.got(), {READER: told} if told else {})
                self.assertEqual(self.rows("bot_words"), 0)

    def test_the_end_of_the_bot_ends_the_wait(self):
        self.there.stop()
        shown = threading.Thread(target=self.desk.show, args=(READER, Screen(("one",))))
        with mock.patch.object(desk, "PAUSES", (60.0, 60.0)):
            shown.start()
            time.sleep(0.1)
            self.bots.end()
            shown.join(20)
        self.assertFalse(shown.is_alive())

    def test_a_change_that_may_have_arrived_is_made_once_more(self):
        """Nobody can say it of one on a connection that was open when the network went. The same
        words twice do no harm, and an answer of the agent is as a rule such a change."""
        number = self.desk.show(READER, Screen(("one",)))
        for again in (SAME, None):
            self.there.answers["editMessageText"] = [SILENT, SILENT, *([again] if again else [])]
            before = len(self.there.of("editMessageText"))
            self.assertEqual(self.desk.show(READER, Screen(("two",)), on=number), number)
            self.assertEqual(len(self.there.of("editMessageText")) - before, 3)
        self.assertEqual(self.texts(READER), ["two"])
        self.there.answers["editMessageText"] = [SILENT] * 99
        with mock.patch.object(desk, "PATIENCE", 0.05):
            self.assertIsNone(self.desk.show(READER, Screen(("three",)), on=number,
                                             lost=Screen(("Ask again.",))))
        self.deliver()
        self.assertEqual(self.texts(READER), ["two", "Ask again."])

    def test_what_may_have_arrived_is_not_shown_again(self):
        self.there.answers["sendMessage"] = [SILENT]
        with self.assertLogs("jobos.server.bot", "WARNING") as logged:
            self.assertIsNone(self.desk.show(READER, Screen(("a secret",))))
        self.assertEqual(len(self.there.of("sendMessage")), 1)
        self.assertNotIn("secret", logged.output[0])


    def test_what_telegram_does_not_take_is_said(self):
        self.there.answers["sendMessage"] = [refusal(400, "Bad Request: BUTTON_URL_INVALID")]
        with self.assertLogs("jobos.server.bot", "WARNING") as logged:
            self.assertIsNone(self.desk.show(READER, Screen(("a secret",))))
        self.assertEqual((self.last(READER).text, self.last(READER).rows),
                         (desk.NOT_TAKEN.parts[0], [["Menu"]]))
        self.assertIn("BUTTON_URL_INVALID", logged.output[0])
        self.assertNotIn("secret", logged.output[0])

    def test_and_not_to_a_chat_that_telegram_does_not_know(self):
        self.there.answers["sendMessage"] = [refusal(400, "Bad Request: chat not found")] * 2
        with self.assertLogs("jobos.server.bot", "WARNING") as logged:
            self.assertIsNone(self.desk.show(READER, Screen(("one",))))
        self.assertEqual((len(logged.output), len(self.there.of("sendMessage"))), (1, 2))


class TheStandIn(unittest.TestCase):
    def test_it_refuses_what_the_real_one_refuses(self):
        def key(**button):
            return {"text": "x", "reply_markup": {"inline_keyboard": [[{"text": "x", **button}]]}}

        for fields, said in (
                ({"text": " \n"}, "text must be non-empty"),
                ({"text": "a" * 4097}, "MESSAGE_TOO_LONG"),
                ({"text": "\U0001f600", "entities": [{"type": "bold", "offset": 1, "length": 2}]},
                 "entity beginning at UTF-16 offset 1 ends after the end of the text at UTF-16 "
                 "offset 2"),
                (key(url="https://a.example/<b>"), "BUTTON_URL_INVALID"),
                (key(url="http://localhost/"), "BUTTON_URL_INVALID"),
                (key(callback_data="\u00e9" * 33), "BUTTON_DATA_INVALID"),
                (key(copy_text={"text": "a" * 257}), "BUTTON_COPY_TEXT_INVALID")):
            with self.subTest(said):
                self.assertEqual(fault(fields), refusal(400, f"Bad Request: {said}"))
        for fields in ({"text": "\U0001f600" * 4096}, key(url="https://a.example:1/b?c=d"),
                       key(callback_data="a" * 64), key(copy_text={"text": "\U0001f600" * 256}),
                       {"text": "\U0001f600", "entities": [
                           {"type": "bold", "offset": 0, "length": 2}]}):
            self.assertIsNone(fault(fields))


class Pace(Case):
    def test_a_second_lies_between_two_messages_to_one_person(self):
        with mock.patch.object(desk, "APART", 0.25):
            began = time.monotonic()
            for text in ("one", "two", "three"):
                self.desk.show(READER, Screen((text,)))
            between = time.monotonic() - began
            self.desk.show(OWNER, Screen(("one",)))
            other = time.monotonic() - began - between
        self.assertGreaterEqual(between, 0.5)
        self.assertLess(other, 0.25)

    def test_a_change_of_a_message_waits_for_nothing(self):
        number = self.desk.show(READER, Screen(("one",)))
        self.line._next[READER] = time.monotonic() + 15
        began = time.monotonic()
        self.assertEqual(self.desk.show(READER, Screen(("two",)), on=number), number)
        self.assertLess(time.monotonic() - began, 10)


class Ask(Case):
    def test_the_next_message_is_the_answer(self):
        self.part.gives = Screen(("Thank you.",))
        number = self.desk.ask(READER, "subject:12", "What is it about?")
        self.assertEqual((self.last(READER).text, self.last(READER).rows),
                         ("What is it about?", [["Cancel"]]))
        self.write(OWNER, "something else")
        self.write(READER, "The *plan*")
        [(press, text, picture)] = self.part.got
        self.assertEqual((press.what, press.who.number, press.on, text, picture),
                         ("subject:12", READER, number, "The *plan*", None))
        self.assertEqual(self.last(READER).text, "Thank you.")
        self.write(READER, "And more")
        self.assertEqual(len(self.part.got), 1)

    def test_a_picture_is_an_answer_too(self):
        self.desk.ask(READER, "1", "Which one?")
        self.write(READER, "this one", picture=b"\xff\xd8")
        self.assertEqual(self.part.got[0][1:], ("this one", b"\xff\xd8"))

    def test_cancel_and_the_menu_end_it(self):
        for end in (lambda: self.press(READER, "Cancel"), lambda: self.write(READER, "/menu"),
                    lambda: self.press_data(READER, "home:")):
            self.desk.ask(READER, "1", "What is it about?")
            end()
            self.write(READER, "The plan")
            self.assertEqual(self.part.got, [])

    def test_one_that_comes_too_late_is_told_so(self):
        self.desk.ask(READER, "1", "What is it about?", seconds=60)
        self.now += 61
        self.write(READER, "The plan")
        self.assertIn("came too late", self.last(READER).text)
        self.desk.ask(READER, "1", "What is it about?", seconds=60)
        self.now += 60 + desk.LASTS
        self.write(READER, "Hello")
        self.assertIn("JobOS, Acme Ltd", self.last(READER).text)
        self.assertEqual(self.part.got, [])

    def test_who_lost_the_role_meanwhile_answers_nothing(self):
        self.desk.ask(ADMIN, "1", "What shall it say?", least="admin")
        self.store.people.give("acme", "owner", ADMIN, "subscriber")
        self.write(ADMIN, "Nothing")
        self.assertEqual(self.part.got, [])
        self.assertIsNone(self.desk.ask(READER, "1", "What shall it say?", least="admin"))
        self.assertEqual(self.rows("bot_asked"), 0)

    def test_one_that_need_not_be_answered_leaves_the_next_message_to_another(self):
        """An answer of the agent arrives while somebody types the words of a reply."""
        def yielding():
            return self.desk.ask(READER, "go on", Screen(("An answer.",), ((MENU,),)), yields=True)

        def asking():
            return self.desk.ask(READER, "reply:1", "What shall it say?", seconds=60)
        for first, second in ((yielding, asking), (asking, yielding)):
            for later in (0, 61, 60 + desk.LASTS - 1):
                with self.subTest(first=first.__name__, later=later):
                    self.part.got.clear()
                    first()
                    self.now += later if first is asking else 0
                    second()
                    self.write(READER, "The words of the reply")
                    late = later > 0 and first is asking
                    self.assertEqual([press.what for press, _, _ in self.part.got],
                                     [] if late else ["reply:1"])
                    self.assertEqual("came too late" in self.last(READER).text, late)

    def test_one_that_need_not_be_answered_is_when_nothing_else_waits(self):
        self.desk.ask(READER, "reply:1", "What shall it say?", seconds=60)
        self.now += 60 + desk.LASTS
        self.desk.ask(READER, "go on", Screen(("An answer.",), ((MENU,),)), yields=True)
        self.assertEqual(self.last(READER).rows, [["Menu"]])
        self.write(READER, "And then?")
        self.assertEqual([press.what for press, _, _ in self.part.got], ["go on"])

    def test_it_waits_across_a_restart(self):
        self.desk.ask(READER, "1", "What is it about?")
        self.bots.end()
        self.write(READER, "The plan")
        self.assertEqual(self.part.got[0][1], "The plan")


class Rest(Case):
    def test_the_desk_knows_its_job_and_its_people(self):
        self.assertEqual((self.desk.job, self.desk.since), ("acme", NOW))
        self.assertEqual([person.number for person in self.desk.people()],
                         [OWNER, ADMIN, READER])
        self.assertIsNone(self.part.desk("globex"))

    def test_the_error_of_a_part_has_no_words_in_the_log(self):
        seen = " ".join(["what", "stood", "there"])

        def fails():
            raise ValueError(seen)

        self.desk.later(fails)
        with self.assertLogs("jobos.server.bot", "ERROR") as logged:
            self.line._worked(self._work.pop())
        self.assertIn("work of the bot of acme failed with ValueError, raised at:",
                      logged.output[0])
        self.assertNotIn(seen, logged.output[0])

    def test_no_work_begins_once_the_bot_is_ended(self):
        began = []
        line = self.line
        self.bots.end()
        line._worked(lambda: began.append(1))
        self.assertEqual(began, [])


if __name__ == "__main__":
    unittest.main()
