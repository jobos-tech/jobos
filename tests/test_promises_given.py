"""What is said of a promise among the tasks (`jobos.server.promises`): on the list, with its
statement, and to an agent, which is given its words like those of a message."""

import json
import unittest

from jobos.server import rests, tasks
from tests import test_rests_secrets
from tests.promises_case import ASKED, CREW, OTHER_CHAT, Case
from tests.test_rests_secrets import PASSWORD, VALUE

class OnTheList(Case):
    def test_it_says_where_it_was_promised_and_whether_the_person_has_seen_it(self):
        number, at = self.promise(), self.noted["at"]
        told = {"statement": self.noted["id"], "standing": "unread", "writer": "chat",
                "source": "meeting", "at": at, "client": self.client.id, "side": "me",
                "began": self.meeting["start"], "title": None, "day": None}
        [line] = self.tasks.tasks("acme")
        self.assertEqual(line["promised"], told)
        self.assertEqual(self.tasks.task("acme", number)["promised"],
                         {**told, "text": CREW["text"], "quote": "I'll send you the crew list"})
        self.statements.accept("acme", [self.noted["id"]], "page")
        self.assertEqual(self.tasks.tasks("acme")[0]["promised"], {**told, "standing": "accepted"})
        self.delete(self.meeting["start"], self.meeting["end"], keep_notes=True)
        self.assertIsNone(self.tasks.tasks("acme")[0]["promised"]["began"])

    def test_one_from_a_document_has_its_title(self):
        note = self.note("I'll send Ada the crew list.", "Call with Ada", "document")
        promised = self.tasks.task("acme", self.of_document(note))["promised"]
        self.assertEqual((promised["source"], promised["title"], promised["began"]),
                         ("document", "Call with Ada", None))

    def test_the_line_of_a_message_says_what_was_promised_with_it(self):
        """It is that of the first one, where there are two."""
        asked, number = self.asks(), self.promise()
        self.assertNotIn("promised", self.tasks.tasks("acme", "new")[0])
        [answer] = self.write(person=True, day="2026-03-20", statements=[
            {"kind": "action", "whose": "me", "text": "Send Ada the names."}])
        day = self.line_of(answer["written"]["id"])["id"]
        self.joined(asked, day)
        [line] = self.of_message()
        self.assertEqual((line["id"], line["promised"]["statement"], line["promised"]["day"],
                          line["text"]), (asked, answer["written"]["id"], "2026-03-20", ASKED))
        self.joined(asked, number)
        [line] = self.of_message()
        self.assertEqual(line["promised"]["statement"], self.noted["id"])
        self.assertEqual(self.tasks.task("acme", asked)["promised"]["text"], CREW["text"])
        self.assertEqual([(part["id"], part["promised"]["text"]) for part in
                          self.tasks.task("acme", asked)["parts"]],
                         [(number, CREW["text"]), (day, "Send Ada the names.")])

    def of_message(self) -> list[dict]:
        return [task for task in self.tasks.tasks("acme", "open") if task["source"] == "teams"]

    def test_without_a_promise_nothing_is_said_of_one(self):
        """The list is what it is without this part."""
        self.asks()
        [line] = self.tasks.tasks("acme")
        whole = self.tasks.task("acme", line["id"])
        self.assertEqual(("promised" in line, "promised" in whole), (False, False))


class ToAnAgent(Case):
    def test_an_agent_in_a_chat_is_given_the_words_and_what_was_said(self):
        self.asks()
        number = self.promise()
        given = self.given(number)
        self.assertEqual(given["tasks"], [{
            "number": number, "id": self.noted["id"], "author": "",
            "at": self.by.written(self.noted["at"], rests._TIME), "text": CREW["text"],
            "quote": "I'll send you the crew list"}])
        self.assertEqual((given["said"], given["seen"], given["drafts"], given["word"]),
                         ([], None, [], None))
        self.assertEqual({key: given["stands"][key] for key in ("state", "who", "to_do")},
                         {"state": "yours", "who": "you", "to_do": ""})
        self.assertEqual([one["id"] for one in given["known"]], [self.noted["id"]])

    def test_of_one_whose_statement_is_gone_there_are_no_words(self):
        number = self.promise()
        self.statements.remove("acme", self.noted["id"])
        given = self.given(number)
        self.assertEqual([(one["number"], one["text"]) for one in given["tasks"]], [(number, "")])
        self.assertEqual(given["stands"]["why"], "no_promise")

    def test_that_of_a_message_is_given_with_the_message(self):
        asked, number = self.asks(), self.promise()
        self.joined(asked, number)
        self.assertEqual([one["number"] for one in self.given(number)["tasks"]], [asked])

    def test_the_list_has_the_words_and_what_others_are_asked_beside_it(self):
        self.promise()
        self.asks(chat=OTHER_CHAT)
        listed = rests.listed(self.store, "acme", self.tasks.tasks("acme"), tasks.PREVIEW)
        self.assertEqual({one["text"] for one in listed}, {CREW["text"], ASKED})

    def test_one_that_waits_for_whoever_asks_is_given_in_its_words(self):
        """What else is open with these people."""
        asked, number = self.asks(), self.promise()
        self.settles(number, outcome="waiting", waits_for="Ada Example")
        [one] = [one for one in self.given(asked)["open"] if one["number"] == number]
        self.assertEqual(one["what"], CREW["text"])


class WhatIsSecret(test_rests_secrets.Case, Case):
    def test_it_is_left_out_of_the_words_of_a_promise_and_of_the_title(self):
        self.keep()
        said = f"Send Ada the password: {PASSWORD} or {VALUE}"
        note = self.note("I'll send Ada the crew list.", f"password: {PASSWORD}", "document")
        number = self.of_document(note, text=said)
        listed = rests.listed(self.store, "acme", self.tasks.tasks("acme"), tasks.PREVIEW)
        for given in (listed, Case.given(self, number)["tasks"]):
            self.assertIn("Send Ada the password: [password left out]", json.dumps(given))
            self.assertNotIn(PASSWORD, json.dumps(given))
            self.assertNotIn(VALUE, json.dumps(given))
        self.assertEqual(listed[0]["promised"]["title"], "password: [password left out]")


if __name__ == "__main__":
    unittest.main()
