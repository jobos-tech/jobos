"""The list of tasks as an agent is given it: `rests.listed`, and the request with `as=chat`."""

import json
import unittest
from unittest import mock

from jobos.server import rests, tasks
from tests import test_rests_secrets
from tests.rests_case import OTHER_CHAT, message, own
from tests.test_rests_secrets import KEY, PASSWORD, VALUE

OWNER = "the owner's token"
LIST = "/v1/owner/jobs/acme/tasks"
SECRET = f"password: {PASSWORD} or {VALUE}"
LEFT = "password: [password left out] or [variable left out]"


class Case(test_rests_secrets.Case):
    def raw(self, state: str | None = None, job: str = "acme") -> list[dict]:
        """The list as the page and the commands have it."""
        return self.store.tasks.tasks(job, state)

    def listed(self, state: str | None = None, job: str = "acme") -> list[dict]:
        return rests.listed(self.store, job, self.raw(state, job), tasks.PREVIEW)

    def assertNone(self, given, *secrets: str) -> None:
        for secret in secrets or (PASSWORD, VALUE):
            self.assertNotIn(secret, json.dumps(given))


class WhatIsLeftOut(Case):
    def test_what_is_secret_in_a_message_and_nothing_else_of_a_task(self):
        self.keep()
        self.wrote(message(60, f"Try {SECRET}"))
        self.wrote(message(50, "Did the count include the returns?"), chat=OTHER_CHAT)
        [secret, plain] = sorted(self.raw(), key=lambda task: "count" in task["text"])
        self.assertEqual(sorted(self.listed(), key=lambda task: task["id"]), sorted(
            [{**secret, "text": f"Try {LEFT}"}, plain], key=lambda task: task["id"]))

    def test_a_password_alone_in_the_message_behind_the_one_that_names_it(self):
        self.wrote(message(50, "Can you test it? The password:"), message(55, PASSWORD))
        self.assertEqual([task["text"] for task in self.listed()],
                         ["[password left out]", "Can you test it? The password:"])

    def test_a_password_stays_out_where_the_message_that_names_it_was_deleted(self):
        """It is a password still, as in what is given of one task. So is what the person wrote."""
        self.wrote(message(50, "The password:"),
                   message(55, f"{PASSWORD}\nCan you test it with that today?"))
        self.wrote({**message(50, "", author=""), "gone": True})
        [task] = self.listed("open")
        self.assertEqual(task["text"], "[password left out]\nCan you test it with that today?")
        self.wrote(message(60, "And the other one? Its password:"), own(65, PASSWORD))
        self.wrote({**message(60, "", author=""), "gone": True})
        [task] = self.listed("answered")
        self.assertEqual(task["own"]["text"], "[password left out]")
        self.assertNone(task)

    def test_what_the_person_wrote_and_deleted_is_given_no_more(self):
        task = self.wrote(message(50, "Is it done?"), own(55, "One moment."))
        with self.store.transaction() as db:
            self.store.tasks.put(db, task["id"], "closed", 1.0)
        self.assertEqual(self.listed("closed")[0]["own"]["text"], "One moment.")
        self.wrote({**own(55, ""), "author": "", "gone": True})
        [task] = self.listed("closed")
        self.assertEqual((task["why"], task["text"], task["own"]["text"]),
                         ("own_words", "Is it done?", ""))

    def test_no_more_is_read_than_the_message_and_those_before_it(self):
        """There can be thousands behind it. With a long talk the list took seconds."""
        self.wrote(*(message(number, f"The hall {number}.") for number in range(1, 81)))
        for number in (40, 80):
            self.wrote(message(number, "Is it done?"), own(200 + number, "Not yet."),
                       chat=f"19:{number}@thread.v2")
        read = []

        def clean(messages, known, clean=rests._clean):
            read.append([one["id"] for one in messages])
            return clean(messages, known)

        with mock.patch.object(rests, "_clean", side_effect=clean), \
                mock.patch.object(self.store.tasks, "task", side_effect=AssertionError):
            given = self.listed()
        self.assertEqual(len(given), 82)
        self.assertEqual(max(map(len, read)), 1 + rests.BEFORE)
        self.assertEqual(len(read), 84, "once for each task, and once for what the person wrote")

    def test_it_is_left_out_before_the_words_are_cut(self):
        """A half of a key is no key by the rule, and would be given."""
        self.wrote(message(60, f"{'w' * 185} {KEY}"))
        self.assertIn(KEY[:10], self.raw()[0]["text"])
        [task] = self.listed()
        self.assertNone(task, KEY[:10])
        self.assertTrue(task["text"].startswith("w" * 185 + " ["), task["text"])

    def test_a_message_has_as_many_characters_as_the_list_gives_and_says_that_it_was_cut(self):
        for many, text in ((200, "w" * 200), (201, "w" * 197 + "...")):
            with self.subTest(many=many):
                self.wrote(message(many, "w" * many), chat=OTHER_CHAT)
                self.assertEqual(self.listed()[0]["text"], text)

    def test_what_the_person_wrote_after_a_message(self):
        """With what the message before it says of it, and cut like the message."""
        self.wrote(message(50, "I need it again. The password:"), own(55, "One moment."),
                   own(60, PASSWORD + " and so on" * 30))
        [task] = self.raw("answered")
        self.assertEqual((task["why"], task["own"]["text"]), ("own_words", "One moment."))
        self.assertEqual(self.listed("answered"), [task])
        self.wrote(message(70, "And the other? Its password:"),
                   own(75, PASSWORD + " and so on" * 30))
        [task, _] = self.listed("answered")
        self.assertNone(task)
        self.assertEqual((task["own"]["sent"], len(task["own"]["text"])),
                         (int(message(75, "")["id"]), 200))
        self.assertTrue(task["own"]["text"].startswith("[password left out] and so on"))

    def test_the_title_of_a_chat_and_a_name(self):
        """Nothing holds a colleague back from calling a chat or themselves so. A reader delivers
        both in any length, and an agent is given the beginning, as `given` has it."""
        self.keep()
        self.wrote(message(60, "Is it done?", author=f"Ben {VALUE} {'n' * 90}"),
                   title=f"About {SECRET} {'t' * 90}")
        [task] = self.listed()
        self.assertNone(task)
        self.assertEqual((task["author"][:27], task["title"][:41], len(task["author"]),
                          len(task["title"])),
                         ("Ben [variable left out] nnn", f"About {LEFT}"[:41], 80, 80))

    def test_what_was_said_of_a_task(self):
        self.keep()
        self.say(self.wrote(message(60, "Is it done?")), what=f"whether {SECRET} works",
                 missing=f"which of {SECRET}", to_do=f"change {SECRET}", whom=f"Ada {VALUE}")
        [task] = self.listed()
        self.assertEqual([task[key] for key in ("what", "missing", "to_do", "whom")],
                         [f"whether {LEFT} works", f"which of {LEFT}", f"change {LEFT}",
                          "Ada [variable left out]"])
        self.store.tasks.draft("acme", task["id"], f"It is {SECRET}.")
        [task] = self.listed()
        self.assertEqual(task["draft"], f"It is {LEFT}.")
        self.store.tasks.close("acme", task["id"], "done", f"It was {SECRET}.")
        [task] = self.listed("closed")
        self.assertEqual(task["note"], f"It was {LEFT}.")

    def test_no_text_of_the_list_is_forgotten(self):
        """Each text of a task is one that is cleaned, or one that no person writes."""
        self.wrote(message(60, "Is it done?"), own(61, "Not yet."))
        [task] = self.raw("answered")
        texts = {key for key, value in task.items() if isinstance(value, str)} | {"draft"}
        self.assertEqual(texts - {"text", *rests.SAID_OF_IT},
                         {"state", "why", "who", "source", "conversation", "message", "kind",
                          "link"})

    def test_the_words_are_those_of_the_version_that_the_task_is_of(self):
        self.say(self.wrote(message(60, f"Try password: {PASSWORD} today")))
        self.wrote(message(60, "Never mind.", edited=True))
        self.assertEqual([task["text"] for task in self.listed()], [
            task["text"].replace(PASSWORD, "[password left out]") for task in self.raw()])
        self.assertEqual(sorted(task["text"] for task in self.listed()),
                         ["Never mind.", "Try password: [password left out] today"])

    def test_the_variables_are_those_of_the_job(self):
        client = self.globex()
        self.keep(job="globex")
        self.wrote(message(60, f"Is it {VALUE}?"))
        self.wrote(message(60, f"Is it {VALUE}?"), job="globex", client=client)
        self.assertEqual([task["text"] for task in self.listed()], [f"Is it {VALUE}?"])
        self.assertEqual([task["text"] for task in self.listed(job="globex")],
                         ["Is it [variable left out]?"])


class TheRequest(Case):
    def setUp(self):
        super().setUp()
        self.listening()
        self.keep()
        self.wrote(message(50, f"Is it {SECRET}?"), own(55, f"No, {SECRET}"))
        self.wrote(message(60, f"Try {SECRET}"), chat=OTHER_CHAT)

    def standing(self, listed):
        """These tasks as an answer has them: with how things stand with a look at each."""
        stands = self.store.looks.standings("acme", self.store.clock())
        return [{**task, "standing": stands.get(task["id"])} for task in listed]

    def test_an_agent_is_given_the_list_without_what_is_secret(self):
        for state in ("", "open", "answered", "aside"):
            with self.subTest(state=state):
                asked = f"&state={state}" if state else ""
                status, given = self.ask("GET", f"{LIST}?as=chat{asked}", OWNER)
                self.assertEqual(status, 200)
                self.assertNone(given)
                self.assertEqual(given["tasks"], self.standing(self.listed(state or None)))
                self.assertTrue(given["tasks"])
                _, whole = self.ask("GET", f"{LIST}?{asked}", OWNER)
                # An older server passes over the word, and an agent has to see that.
                self.assertEqual({**given, "tasks": whole["tasks"]}, {**whole, "as": "chat"})
                self.assertEqual(set(whole),
                                 {"tasks", "aside", "looks", "not_sent", "told", "last",
                                  "read_meetings", "zone"})

    def test_the_page_and_the_commands_have_it_as_it_was_read(self):
        for query in ("", "?state=open"):
            status, given = self.ask("GET", LIST + query, OWNER)
            self.assertEqual((status, given["tasks"]),
                             (200, self.standing(self.raw(query[7:] or None))))
            self.assertIn(PASSWORD, json.dumps(given))

    def test_it_is_given_in_one_other_way_and_no_third(self):
        for how in ("", "text", "CHAT"):
            with self.subTest(how=how):
                status, given = self.ask("GET", f"{LIST}?as={how}", OWNER)
                self.assertEqual((status, given["error"], given["message"]),
                                 (400, "bad_request", "as must be chat, or be left out"))
        status, given = self.ask("GET", "/v1/owner/jobs/nowhere/tasks?as=text", OWNER)
        self.assertEqual((status, given["error"]), (404, "no_job"))


if __name__ == "__main__":
    unittest.main()
