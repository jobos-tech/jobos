"""What is said of a promise among the tasks (`jobos.server.promises`): on the list, with its
statement, and to an agent, which is given its words like those of a message."""

import json
import unittest

from jobos.server import drafts, rests, tasks
from jobos.server.refused import Refused
from tests import test_rests_secrets
from tests.promises_case import ASKED, CREW, OTHER_CHAT, SAID, Case
from tests.test_rests_secrets import PASSWORD, VALUE


class OnTheList(Case):
    def test_it_says_where_it_was_promised_and_whether_the_person_has_seen_it(self):
        number, at = self.promise(), self.noted["at"]
        told = {"statement": self.noted["id"], "standing": "unread", "writer": "chat",
                "source": "meeting", "at": at, "client": self.client.id, "side": "me",
                "began": self.meeting["start"] + SAID[0][0], "title": None, "day": None}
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
            "number": number, "id": self.noted["id"],
            "promised": "meeting of Saturday 2026-03-14 10:26, not checked by the person",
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
        [one] = self.given(asked)["open"]
        self.assertEqual((one["number"], one["what"]), (number, CREW["text"]))


class WhatElseIsOpen(Case):
    """An agent that looks at a message can say that it is what the person promised."""

    def test_the_promises_stand_among_what_is_open_and_an_agent_can_name_one(self):
        """Behind what is open with the same people, and in their own words."""
        self.looked_for()
        number = self.promise()
        self.settles(number, to_do="Mail the roster.", by="2026-03-20")
        first = self.asks(self.now - 1773483300 - 60, "Which day is the count?", chat=OTHER_CHAT)
        self.tasks.mine("acme", first)
        asked = self.asks(self.now - 1773483300)
        self.now += 120
        look = self.looks()
        given = drafts.for_look(self.store, self.data, "acme", look, self.by)
        self.assertEqual(given["open"], [
            {"number": first, "by": None, "what": "Which day is the count?"},
            {"number": number, "by": "2026-03-20", "what": CREW["text"],
             "promised": "meeting of Saturday 2026-03-14 10:26, not checked by the person"}])
        self.settles(asked, writer="look", look=look, same_as=number, to_do="Send it.")
        self.assertEqual(self.of(number, "part_of"), {"part_of": asked})

    def test_a_look_can_name_the_one_that_belongs_to_its_own_message_already(self):
        """The person has said so before the agent does."""
        self.looked_for()
        number, asked = self.promise(), self.asks(self.now - 1773483300)
        self.tasks.same("acme", asked, number)
        self.now += 120
        look = self.looks()
        drafts.for_look(self.store, self.data, "acme", look, self.by)
        self.settles(asked, writer="look", look=look, same_as=number, to_do="Send it.")
        self.assertEqual((self.of(number, "part_of"), self.of(asked, "to_do")),
                         ({"part_of": asked}, {"to_do": "Send it."}))

    def test_a_look_names_no_promise_that_is_not_open_there(self):
        """One that belongs to what somebody else asked goes with that, and one that is done is on
        no list."""
        self.looked_for()
        theirs = self.asks(self.now - 1773483300 - 60, chat=OTHER_CHAT, author="Dora Example")
        self.tasks.mine("acme", theirs)
        number, done = self.promise(), self.promise({**CREW, "text": "Send Ada the names."})
        self.tasks.same("acme", theirs, number)
        self.tasks.close("acme", done, "done")
        asked = self.asks(self.now - 1773483300)
        self.now += 120
        look = self.looks()
        self.assertEqual(drafts.for_look(self.store, self.data, "acme", look, self.by)["open"], [])
        for other in (number, done):
            with self.subTest(other=other):
                with self.assertRaises(Refused) as caught:
                    self.settles(asked, writer="look", look=look, same_as=other, to_do="Send it.")
                self.assertEqual((caught.exception.code, self.of(number, "part_of")),
                                 ("not_yours", {"part_of": theirs}))

    def test_nor_one_that_goes_with_another_message_whoever_the_person_waits_for_there(self):
        """The promise waits with the message, for somebody who asks something in this look."""
        self.looked_for()
        theirs = self.asks(self.now - 1773483300 - 60, chat=OTHER_CHAT, author="Dora Example")
        number = self.promise()
        self.tasks.same("acme", theirs, number)
        drafts.wait(self.store, "acme", theirs, "Ada Example", self.now, "page")
        self.assertEqual(self.of(number, "whom"), {"whom": "Ada Example"})
        asked = self.asks(self.now - 1773483300)
        self.now += 120
        look = self.looks()
        drafts.for_look(self.store, self.data, "acme", look, self.by)
        with self.assertRaises(Refused) as caught:
            self.settles(asked, writer="look", look=look, same_as=number, to_do="Send it.")
        self.assertEqual((caught.exception.code, self.of(number, "part_of")),
                         ("not_yours", {"part_of": theirs}))

    def test_one_that_waits_for_whoever_asks_is_there_beside_ten_messages(self):
        number = self.promise()
        self.settles(number, outcome="waiting", waits_for="Ada Example")
        others = [self.asks(60 + place, f"Is it list {place}?", chat=f"19:{place}@thread.v2")
                  for place in range(10)]
        self.assertEqual([one["number"] for one in self.given(self.asks(300))["open"]],
                         [*others[::-1], number])

    def test_each_kind_has_ten_at_the_most_the_newest_first(self):
        numbers = [self.promise({**CREW, "text": f"Send Ada list {number}."})
                   for number in range(12)]
        others = [self.asks(60 + number, f"Is it list {number}?", chat=f"19:{number}@thread.v2")
                  for number in range(12)]
        self.assertEqual([one["number"] for one in self.given(self.asks(300))["open"]],
                         [*others[:1:-1], *numbers[:1:-1]])

    def test_it_says_where_each_was_made_and_leaves_out_what_the_person_has_checked(self):
        asked, number = self.asks(), self.promise()
        self.statements.accept("acme", [self.noted["id"]], "page")
        self.write(person=True, day="2026-03-20", statements=[
            {"kind": "action", "whose": "me", "text": "Send Ada the names."}])
        self.assertEqual([one["promised"] for one in self.given(asked)["open"]],
                         ["noted for 2026-03-20", "meeting of Saturday 2026-03-14 10:26"])
        self.assertEqual([one["number"] for one in self.given(asked)["open"]][1:], [number])

    def test_one_that_is_part_of_the_message_is_known_whatever_its_words_are(self):
        """The person has said that it is the same thing. It is not open beside it."""
        asked = self.asks(text="Did it go out yet?")
        number = self.promise()
        self.assertEqual(self.given(asked)["known"], [])
        self.tasks.same("acme", number, asked)
        given = self.given(asked)
        self.assertEqual((given["open"], given["known"]), ([], [{
            "from": "statement", "id": self.noted["id"], "text": CREW["text"],
            "quote": "I'll send you the crew list", "at": "Saturday 2026-03-14 10:41"}]))

    def test_what_is_known_by_its_words_as_well_stands_there_once(self):
        asked, number = self.asks(text="Is the crew list for Friday there?"), self.promise()
        for _ in ("by its words", "by the task it belongs to as well"):
            self.assertEqual([one["id"] for one in self.given(asked)["known"]], [self.noted["id"]])
            self.tasks.same("acme", number, asked)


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
        self.assertEqual((listed[0]["promised"]["title"], listed[0]["promised"]["where"]), (
            "password: [password left out]",
            "document password: [password left out]"))


if __name__ == "__main__":
    unittest.main()
