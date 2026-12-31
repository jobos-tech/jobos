"""What is secret in a chat goes to no agent: `rests.holds_a_secret`, `rests.secrets`, and the words
of a chat as `rests.given` and `rests.look_up` give them."""

import json
import random
import unittest

from jobos.server import rests
from tests import rests_case, secret_examples, test_rests_given
from tests.rests_case import OTHER_CHAT, message, own
from tests.test_rests_given import EIGHT

PASSWORD = secret_examples.run(random.Random(2), 12)
"""One that a program made: the rule finds it behind its name, also in the next line."""

KEY = secret_examples.keys(random.Random(1))["ghp_"]
CARD = secret_examples.grouped(secret_examples.card(random.Random(3), "4", 16))
VALUE = "north-shelves-7"
"""The value of a variable, which looks like nothing that is secret."""


def everything(given: dict) -> str:
    return json.dumps(given, ensure_ascii=False)


class WhetherATextHasOne(unittest.TestCase):
    def test_what_the_words_of_a_screen_are_kept_without(self):
        for text in (f"It is password: {PASSWORD}", f"Password = {PASSWORD}\nBest, User",
                     f"The password:\n{PASSWORD}", KEY, f"see {KEY}, please", f"pay with {CARD}"):
            with self.subTest(text=text[:14]):
                self.assertIs(rests.holds_a_secret(text), True)

    def test_what_a_reply_can_have(self):
        for text in ("", "\n", "It moves to Thursday at 14:30, by OPS-311, for 1,204 boxes.",
                     "I changed it in 4f0c2a9be1d7 and in count_2026.xlsx.\n\nThanks",
                     "I send you the password by phone.", "password: [password left out]"):
            with self.subTest(text=text):
                self.assertIs(rests.holds_a_secret(text), False)

    def test_the_blanks_and_the_line_ends_of_a_page_hide_none(self):
        for between in (" ", "", "  ", "\u00a0", " \u00a0", "\t", "\n", "\r\n", " \r\n", "\u2028"):
            with self.subTest(between=between):
                self.assertIs(rests.holds_a_secret(f"The password:{between}{PASSWORD}"), True)

    def test_a_value_that_is_known_wherever_it_stands(self):
        text = f"It is {VALUE}, I think."
        self.assertIs(rests.holds_a_secret(text), False)
        self.assertIs(rests.holds_a_secret(text, [VALUE]), True)
        self.assertIs(rests.holds_a_secret(text, ["other-value"]), False)


class Case(test_rests_given.Case):
    def keep(self, value: str = VALUE, environment: str = "default", job: str = "acme") -> None:
        """Have the person keep a secret variable for the job."""
        self.store.variables.set(job, environment, "SHOP_PASSWORD", "page", 0, value)


class TheValuesOfAJob(Case):
    def test_those_of_every_environment_and_of_no_other_job(self):
        self.assertEqual(rests.secrets(self.store, "acme"), [])
        self.globex()
        for environment, job in (("default", "acme"), ("dev", "acme"), ("default", "globex")):
            self.keep(f"{environment}-of-{job}", environment, job)
        self.assertEqual(sorted(rests.secrets(self.store, "acme")),
                         ["default-of-acme", "dev-of-acme"])
        self.assertEqual(rests.secrets(self.store, "globex"), ["default-of-globex"])

    def test_one_with_two_blanks_is_found_as_well(self):
        self.keep("north  shelves")
        self.assertTrue(rests.holds_a_secret("It is north  shelves.",
                                             rests.secrets(self.store, "acme")))

    def test_also_when_its_only_computer_was_removed(self):
        self.keep()
        self.store.revoke(self.client.id)
        self.assertEqual(rests.secrets(self.store, "acme"), [VALUE])


class WhatAnAgentIsGiven(Case):
    def test_none_of_it_wherever_it_stands_in_a_chat(self):
        self.keep()
        said = f"password: {PASSWORD} or {VALUE}"
        self.drafted(10, f"{EIGHT}: {said}", f"{EIGHT}, it is {said}")
        self.wrote(message(50, f"Here: {said}"), chat=OTHER_CHAT)
        self.wrote(message(52, "Here it is."), chat=OTHER_CHAT)
        self.say(self.task_of(52, OTHER_CHAT), what=f"whether {said} works")
        self.wrote(message(60, f"Try {said}", quote=f"Ada Example\nMine is {said}",
                           files=[f"one {VALUE}.txt", "two.txt"]),
                   own(70, f"Not {said}"), title=f"About {VALUE}")
        given = self.given(self.task_of(60))
        left = "password: [password left out] or [variable left out]"
        self.assertNotIn(PASSWORD, everything(given))
        self.assertNotIn(VALUE, everything(given))
        [task] = given["tasks"]
        self.assertEqual((task["text"], task["quote"], task["files"]),
                         (f"Try {left}", f"Ada Example\nMine is {left}",
                          ["one [variable left out].txt", "two.txt"]))
        self.assertEqual(given["said"][-1]["text"], f"Not {left}")
        self.assertEqual(given["chat"]["title"], "About [variable left out]")
        self.assertEqual({one["what"] for one in given["open"]},
                         {f"Here: {left}", f"whether {left} works"})
        self.assertEqual(given["changed"],
                         [{"reply": f"{EIGHT}: {left}", "sent": f"{EIGHT}, it is {left}"}])
        with self.store.transaction() as db:
            db.execute("UPDATE drafts SET back = ?, back_at = ?",
                       (f"Not {said}", self.store.clock()))
        [back, _] = self.given(self.task_of(60))["changed"]
        self.assertEqual((back["reply"], back["word"]), (f"{EIGHT}: {left}", f"Not {left}"))

    def test_the_records_have_it_as_it_was_read(self):
        task = self.wrote(message(60, f"Try password: {PASSWORD}"))
        self.given(task)
        self.assertEqual(self.store.tasks.task("acme", task["id"])["asked"]["text"],
                         f"Try password: {PASSWORD}")

    def test_a_password_alone_in_the_message_behind_the_one_that_names_it(self):
        self.wrote(message(50, "Can you test it? The password:"), message(55, PASSWORD),
                   message(60, "And did the count include the returns?"))
        for second in (50, 55, 60):
            self.say(self.task_of(second))
        for second in (50, 55, 60):
            with self.subTest(second=second):
                given = self.given(self.task_of(second))
                self.assertNotIn(PASSWORD, everything(given))
                self.assertIn("[password left out]", everything(given))
                self.assertEqual(len(given["open"]), 2)

    def test_a_password_stays_out_where_the_message_that_names_it_was_deleted(self):
        """Its author took back one of the two, and what the other one says is a password still.
        It is given nowhere: neither as what is asked, nor in the talk, nor among what is open."""
        self.wrote(message(50, "The password:"),
                   message(55, f"{PASSWORD}\nCan you test it with that today?"),
                   message(60, "And did the count include the returns?"))
        self.wrote({**message(50, "", author=""), "gone": True})
        for second in (55, 60):
            with self.subTest(second=second):
                given = self.given(self.task_of(second))
                self.assertNotIn(PASSWORD, everything(given))
                self.assertNotIn("The password:", everything(given))
                self.assertIn("[password left out]", everything(given["tasks" if second == 55
                                                                       else "open"]))
                self.assertEqual([one["id"] for one in given["said"]],
                                 [message(115 - second, "")["id"]])

    def test_another_message_can_stand_between_the_two(self):
        self.wrote(message(50, "Here it is. The password:"), message(55, "Do not send it on."),
                   message(60, PASSWORD), message(65, "Does it work for you?"))
        self.assertEqual([one["text"] for one in self.given(self.task_of(65))["said"]],
                         ["Here it is. The password:", "Do not send it on.",
                          "[password left out]"])

    def test_it_is_left_out_before_a_text_is_cut(self):
        """A half of a key is no key by the rule, and would be given."""
        self.wrote(message(50, f"Take this for the shop, {'w' * 76} {KEY}"), chat=OTHER_CHAT)
        self.drafted(10, *(f"{EIGHT} {letter * 240} {KEY}" for letter in "wv"))
        self.wrote(message(60, "w" * 5700, quote=f"{'q' * 270} {KEY}"),
                   own(70, f"{'w' * 580} {KEY}"))
        given = everything(self.given(self.task_of(60)))
        self.assertNotIn(KEY[:8], given)
        self.assertEqual(given.count(" [key left out]"), 6)

    def test_neither_it_nor_its_mark_is_a_word_by_which_something_is_known(self):
        self.note(f"Nothing.\nThe {PASSWORD} is old.")
        self.note("Nothing.\nThe password was changed.")
        self.assertEqual(self.given(self.wrote(message(60, f"password: {PASSWORD}?")))["known"][0]
                         ["quote"], "The password was changed.")
        self.assertEqual(self.given(self.wrote(message(70, f"pwd: {PASSWORD}?")))["known"], [])


class WhatAReplyRestsOn(Case):
    def test_a_quote_with_the_mark_is_found_as_the_agent_was_given_it(self):
        self.keep()
        self.wrote(message(60, f"Hi.\nThe password: {PASSWORD} is for the test server"),
                   message(70, f"Use {VALUE} for the shop"))
        task = self.task_of(60)
        for quote, second in (("password: [password left out] is for the test", 60),
                              ("use [variable left out] for the shop", 70)):
            self.assertIn(quote, everything(self.given(task)).replace("Use", "use"))
            row = self.row({"from": "chat", "quote": quote}, task=task)
            with self.subTest(quote=quote):
                self.assertEqual((row["message"], row["quote"].casefold()),
                                 (message(second, "")["id"], quote))
        for quote in ("password: [password left out] is for the shop",
                      "password: [key left out] is for the test"):
            with self.subTest(quote=quote):
                self.refused({"from": "chat", "quote": quote}, task=task)

    def test_a_quote_as_it_was_written_is_found_and_kept_without_what_is_secret(self):
        task = self.wrote(message(60, f"Hi Ada.\nThe password: {PASSWORD} is new.\nThe shop's:\n"
                                      f"password:\n{PASSWORD}\nis for the shop.\nBye."))
        for quote, kept in (
                (f"password: {PASSWORD} is new", "The password: [password left out] is new."),
                (f"password: {PASSWORD} is for the shop",
                 "password:\n[password left out]\nis for the shop."),
                ("is for the shop", "is for the shop")):
            with self.subTest(kept=kept):
                self.assertEqual(self.row({"from": "chat", "quote": quote}, task=task)["quote"],
                                 kept)

    def test_a_password_is_kept_nowhere_where_the_message_that_names_it_was_deleted(self):
        task = self.wrote(message(50, "Here it is. The password:"),
                          message(60, f"{PASSWORD}\nCan you test it?"))
        self.wrote({**message(50, "", author=""), "gone": True})
        self.assertEqual(self.row({"from": "chat", "quote": f"{PASSWORD} Can you test it"},
                                  task=task)["quote"], "[password left out]\nCan you test it?")
        self.refused({"from": "chat", "quote": "here it is the password"}, task=task)

    def test_what_is_kept_of_a_long_line_has_no_more_than_any_passage(self):
        task = self.wrote(message(60, f"password: {PASSWORD} is new, {'and more ' * 300}"))
        kept = self.row({"from": "chat", "quote": f"password: {PASSWORD} is new"}, task=task)
        self.assertEqual((len(kept["quote"]), kept["quote"][:29]),
                         (1000, "password: [password left out]"))

    def test_a_refusal_has_the_mark_too(self):
        self.keep()
        task = self.wrote(message(60, f"Use the shop's password: {PASSWORD} or {VALUE} today."))
        said = self.refused({"from": "chat", "quote": "use the shop's password on Monday"},
                            task=task)
        self.assertIn("The chat has: \"Use the shop's password: [password left out] or [variable "
                      "left out] today.\"", said)


class TheRoom(Case):
    def test_an_answer_keeps_to_the_room_that_it_is_given(self):
        meeting = self.held()
        for number in range(8):
            self.statement(meeting, f"OPS-1, {number}: {'s' * 400}")
        self.drafted(10, *(f"{EIGHT} {letter * 240}" for letter in "rs"))
        self.wrote(message(100, "OPS-1? " + "w" * 900),
                   *(message(110 + number, f"{number:02} {'a' * 480}") for number in range(20)))
        task, before = self.task_of(100), None
        for room in (20000, 12000, 8000, 5000, 3000):
            given = rests.given(self.store, self.data, "acme", [task["id"]], self.by, room)
            size = test_rests_given.characters(given)
            with self.subTest(room=room):
                self.assertLessEqual(size, room)
                self.assertGreater(size, room - 1500 if room < 12000 else 11000)
                self.assertEqual(given["tasks"][0]["text"], "OPS-1? " + "w" * 900)
                self.assertTrue(given["said"], "somebody can have answered already")
                self.assertEqual(given["said"][-1]["text"][:2], "19")
                self.assertTrue(before is None or len(given["said"]) <= len(before["said"]))
            before = given
        self.assertEqual(self.given(task), rests.given(self.store, self.data, "acme", [task["id"]],
                                                       self.by, 20000))

    def test_without_any_room_the_tasks_are_there_with_their_numbers(self):
        self.wrote(message(60, "One?"), message(70, "Two?"), own(80, "Later."))
        tasks = [self.task_of(second)["id"] for second in (60, 70)]
        for room in (300, 0, -30000):
            with self.subTest(room=room):
                given = rests.given(self.store, self.data, "acme", tasks, self.by, room)
                self.assertEqual([one["number"] for one in given["tasks"]], tasks)
                self.assertEqual((given["said"], given["seen"]), ([], message(80, "")["id"]))


if __name__ == "__main__":
    unittest.main()
