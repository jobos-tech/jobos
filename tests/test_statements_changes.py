"""What the person does with a statement (`jobos.server.statements.Statements`): accepting,
correcting, withdrawing, bringing back and removing it, the line that each leaves in the record of
changes, and what a later reading makes of it."""

import unittest
from unittest import mock

from jobos.server import changes, statements
from jobos.server.refused import Refused
from tests.statements_case import CREW, PILOT, SAID, SIGNS, Case


class ChangesCase(Case):
    def setUp(self):
        super().setUp()
        self.meeting = self.met()
        self.statements = self.store.statements

    def one(self, identifier: str) -> dict:
        """A statement as it is given in a list, a minute after the last thing that was done."""
        given = self.statements.one("acme", identifier)
        del given["changes"]
        self.now += 60
        return given

    def before(self, identifier: str) -> list[tuple]:
        """What a statement was before each change, the oldest first."""
        return [tuple(one.values()) for one in self.statements.one("acme", identifier)["changes"]]

    def lines(self) -> list[tuple[str, str, str]]:
        """The record of changes, the oldest line first: by which way, what, and of which name."""
        return [(line["way"], line["what"], line["name"])
                for line in reversed(self.store.changes.listed("acme"))]

    def everything(self) -> list:
        """What the records hold of the statements and of what was changed."""
        return [self.rows(table) for table in ("statements", "statement_changes",
                                               "statement_readings", "changes")]


class Accepting(ChangesCase):
    def test_what_the_person_writes_accepts_or_corrects_is_accepted(self):
        accepted, corrected, other = self.stated(self.meeting, PILOT, CREW, SIGNS)
        [answer] = self.write(person=True, day="2026-03-14",
                              statements=[{"kind": "fact", "text": "The gate has a new code."}])
        written = self.now
        self.now += 60
        self.assertEqual(self.statements.accept("acme", [accepted["id"]], "page"),
                         [accepted["id"]])
        self.now += 60
        self.statements.correct("acme", corrected["id"], {"whose": "Ada"}, "page")
        self.assertEqual({one["id"]: (one["standing"], one["accepted"])
                          for one in self.statements.every("acme")}, {
            answer["written"]["id"]: ("accepted", written),
            accepted["id"]: ("accepted", written + 60),
            corrected["id"]: ("accepted", written + 120), other["id"]: ("unread", None)})

    def by_the_person(self, *given: dict) -> list[dict]:
        """The person writes statements of the meeting with their command. The answers."""
        return self.write(person=True, meeting=self.meeting["id"], statements=list(given),
                          wording=self.its_wording(self.meeting))

    def test_the_person_accepts_what_an_agent_has_written_by_writing_the_same(self):
        """It stays the one that the agent wrote, and leaves the line of an accepting."""
        [day] = self.write(writer="chat", day="2026-03-14", statements=[{**SIGNS, "quote": None}])
        one, other = self.stated(self.meeting, PILOT, CREW)
        self.now += 60
        self.assertEqual((self.quoted(self.meeting, PILOT), self.lines()), ([{"there": one}], []),
                         "an agent accepts nothing by writing it twice")
        new = {**PILOT, "text": "The pilot has two yards."}
        answers = self.by_the_person(PILOT, new)
        now = {**one, "standing": "accepted", "accepted": self.now, "changed": self.now}
        self.assertEqual((answers[0], list(answers[1])), ({"there": now}, ["written"]))
        self.assertEqual(self.one(other["id"])["standing"], "unread")
        self.assertEqual(self.lines(), [("command", "statement_accepted", one["id"])])
        [answer] = self.write(person=True, day="2026-03-14",
                              statements=[{**SIGNS, "quote": None}])
        self.assertEqual((answer["there"]["id"], answer["there"]["standing"]),
                         (day["written"]["id"], "accepted"))
        lines, self.now = self.lines(), self.now + 60
        self.assertEqual(self.by_the_person(PILOT), [{"there": now}], "it was accepted before")
        self.assertEqual(self.lines(), lines)

    def test_what_the_person_withdrew_stays_withdrawn_when_they_write_it_again(self):
        """The answer says so, whether it was unread or accepted before."""
        unread, accepted = self.stated(self.meeting, PILOT, CREW)
        self.statements.accept("acme", [accepted["id"]], "command")
        for one, given in ((unread, PILOT), (accepted, CREW)):
            with self.subTest(text=given["text"]):
                gone = self.statements.withdraw("acme", one["id"], "command")
                lines, self.now = self.lines(), self.now + 60
                self.assertEqual(self.by_the_person(given), [{"there": gone}])
                self.assertIsNotNone(gone["withdrawn"])
                self.assertEqual(self.lines(), lines)

    def test_accepting_changes_nothing_but_the_standing(self):
        [one] = self.stated(self.meeting, PILOT)
        self.now += 60
        self.statements.accept("acme", [one["id"]], "command")
        self.assertEqual(self.statements.one("acme", one["id"]), {
            **one, "standing": "accepted", "accepted": self.now, "changed": self.now,
            "changes": []})

    def test_only_those_that_are_named_and_unread_are_accepted(self):
        """What came meanwhile stays unread, and a request that names one that is not there does the
        rest."""
        self.store.add_job("globex")
        first, second, late = self.stated(self.meeting, PILOT, CREW, SIGNS)
        self.statements.withdraw("acme", second["id"], "command")
        for identifiers, accepted in (
                ([], []), ([second["id"], "s_000000000000", self.meeting["id"]], []),
                ([first["id"], second["id"], first["id"]], [first["id"]]), ([first["id"]], [])):
            with self.subTest(identifiers=identifiers):
                self.assertEqual(self.statements.accept("acme", identifiers, "page"), accepted)
        self.assertEqual(self.statements.accept("globex", [late["id"]], "page"), [])
        self.assertEqual([self.one(which["id"])["standing"] for which in (first, second, late)],
                         ["accepted", "unread", "unread"])


class Correcting(ChangesCase):
    def test_a_correction_keeps_the_quote_the_source_and_the_times(self):
        [one] = self.stated(self.meeting, PILOT)
        written, was = self.now, ("decision", "", PILOT["text"])
        self.now += 60
        now = self.statements.correct("acme", one["id"], {
            "text": " The pilot starts\non 24 March. ", "whose": "Ada  Byron"}, "command")
        self.assertEqual(now, {
            **one, "text": "The pilot starts on 24 March.", "whose": "Ada Byron",
            "standing": "accepted", "accepted": self.now, "changed": self.now,
            "corrected": self.now})
        self.assertEqual(self.before(one["id"]), [(self.now, "corrected", *was)])
        self.now += 60
        again = self.statements.correct("acme", one["id"], {
            "kind": "fact", "whose": "", "text": "The pilot starts on 24 March."}, "command")
        self.assertEqual(again, {**now, "kind": "fact", "whose": "", "changed": self.now,
                                 "corrected": self.now},
                         "it was accepted before, and has this text already")
        self.assertEqual(self.before(one["id"]), [
            (written + 60, "corrected", *was),
            (written + 120, "corrected", "decision", "Ada Byron", "The pilot starts on 24 March.")])
        self.assertEqual(self.statements.every("acme"), [again])

    def test_one_that_changes_nothing_accepts_the_statement_and_writes_no_change(self):
        [one] = self.stated(self.meeting, CREW)
        self.now += 60
        same = {"text": CREW["text"] + " ", "whose": "me", "kind": None}
        now = self.statements.correct("acme", one["id"], same, "command")
        self.assertEqual(now, {**one, "standing": "accepted", "accepted": self.now,
                               "changed": self.now})
        self.assertEqual((self.before(one["id"]), self.lines()),
                         ([], [("command", "statement_accepted", one["id"])]))
        self.now += 60
        before = self.everything()
        self.assertEqual(self.statements.correct("acme", one["id"], same, "command"), now)
        self.assertEqual(self.everything(), before)

    def test_each_refusal_of_a_correction_has_its_sentence_and_changes_nothing(self):
        [one] = self.stated(self.meeting, PILOT)
        before = self.everything()
        nothing = "there is nothing to correct: give a text, a kind or whose it is"
        for body, sentence in (
                ({}, nothing), ({"text": None}, nothing), ({"text": " "}, "the text is empty"),
                ({"text": "x" * 501}, "the text has 501 characters and may have 500"),
                ({"whose": "x" * 81}, "whose has 81 characters and may have 80"),
                ({"text": 7}, "text has to be text"),
                ({"kind": "idea"}, "kind is one of decision, constraint, commitment, question, "
                                   "action, fact"),
                ({"text": "It is so.", "quote": "so we start"},
                 "a correction has no key quote: it takes kind, text, whose")):
            with self.subTest(body=body), self.assertRaises(Refused) as caught:
                self.statements.correct("acme", one["id"], body, "page")
            self.assertEqual((caught.exception.status, caught.exception.code,
                              str(caught.exception)), (400, "bad_statement", sentence))
        self.assertEqual(self.everything(), before)


class Withdrawing(ChangesCase):
    def test_a_withdrawn_one_is_in_no_list_and_comes_back_with_the_standing_that_it_had(self):
        unread, accepted = self.stated(self.meeting, PILOT, CREW)
        self.statements.accept("acme", [accepted["id"]], "command")
        for one in (self.one(unread["id"]), self.one(accepted["id"])):
            with self.subTest(standing=one["standing"]):
                gone = self.statements.withdraw("acme", one["id"], "command")
                self.assertEqual(gone, {**one, "withdrawn": self.now, "changed": self.now})
                self.assertNotIn(one["id"], [held["id"] for held in self.statements.every("acme")])
                self.assertIn(gone, self.statements.every("acme", withdrawn=True))
                self.now += 60
                self.assertEqual(self.statements.withdraw("acme", one["id"], "command"), gone)
                back = self.statements.restore("acme", one["id"], "command")
                self.assertEqual(back, {**one, "changed": self.now})
                self.assertIn(back, self.statements.every("acme"))
                self.now += 60
                self.assertEqual(self.statements.restore("acme", one["id"], "command"), back)
                was = one["kind"], one["whose"], one["text"]
                self.assertEqual(self.before(one["id"]), [(self.now - 120, "withdrawn", *was),
                                                          (self.now - 60, "restored", *was)])

    def test_one_that_is_corrected_while_it_is_withdrawn_stays_so(self):
        [one] = self.stated(self.meeting, PILOT)
        self.statements.withdraw("acme", one["id"], "command")
        now = self.statements.correct("acme", one["id"], {"text": "It starts."}, "command")
        self.assertEqual((now["withdrawn"], now["standing"], self.statements.every("acme")),
                         (self.now, "accepted", []))
        back = self.statements.restore("acme", one["id"], "command")
        self.assertEqual((back["text"], back["standing"], back["withdrawn"]),
                         ("It starts.", "accepted", None))


class WhatALaterReadingFinds(ChangesCase):
    def test_a_withdrawn_statement_stays_withdrawn_and_another_text_is_unread_beside_it(self):
        """Also where the meeting has other words elsewhere since."""
        [one] = self.stated(self.meeting, PILOT)
        gone = self.statements.withdraw("acme", one["id"], "command")
        for source_now in ("same", "changed"):
            self.now += 60
            self.assertEqual(self.quoted(self.meeting, PILOT),
                             [{"there": {**gone, "source_now": source_now}}])
            self.assertEqual(self.statements.every("acme"), [])
            self.transcript(self.meeting["id"], (*SAID, (1000, 2, "me", "Until Monday then.")))
        [other] = self.stated(self.meeting, {**PILOT, "text": "The pilot has two yards."})
        self.assertEqual((other["standing"], self.statements.every("acme")), ("unread", [other]))

    def test_a_text_that_the_person_corrected_does_not_come_back(self):
        """Neither the first one nor one between the first and the last, and the last is there. In
        another place of the meeting the first one is new."""
        one, _ = self.stated(self.meeting, PILOT, CREW)
        for change in ({"text": "It starts on 24 March."}, {"kind": "fact"}, {"whose": "Ada"}):
            now = self.statements.correct("acme", one["id"], change, "command")
        self.now += 60
        for more in ({}, {"text": "It starts on 24 March."},
                     {"text": "It starts on 24 March.", "kind": "fact"},
                     {"text": "It starts on 24 March.", "kind": "fact", "whose": "Ada"}):
            with self.subTest(more=more):
                self.assertEqual(self.quoted(self.meeting, {**PILOT, **more}), [{"there": now}])
        self.stated(self.meeting, {**PILOT, "whose": "Ada"}, {**PILOT, "quote": CREW["quote"]})

    def test_one_that_was_removed_can_be_written_again(self):
        """Nothing is left that could say that it was there."""
        [one] = self.stated(self.meeting, PILOT)
        self.statements.remove("acme", one["id"])
        [again] = self.stated(self.meeting, PILOT)
        self.assertNotEqual(again["id"], one["id"])


class Removing(ChangesCase):
    def test_a_removal_leaves_nothing_of_a_statement_and_gives_it_as_it_was(self):
        """Neither in the tables nor in the files of the records, and no line of it. The transcript
        is one that was made as a whole. The words of others stand in the records themselves."""
        self.made_whole(self.meeting)
        first = {**PILOT, "text": "The first wording, by mistake."}
        gone, kept = self.stated(self.meeting, first, {**CREW, "text": "Send it."}, whole=True)
        self.statements.correct("acme", kept["id"], {"text": CREW["text"]}, "command")
        self.statements.correct("acme", gone["id"], {"text": "The second wording."}, "command")
        self.statements.withdraw("acme", gone["id"], "command")
        was, lines = self.one(gone["id"]), self.lines()
        self.assertEqual(self.statements.remove("acme", gone["id"]), was)
        self.assertEqual([one["id"] for one in self.statements.every("acme", withdrawn=True)],
                         [kept["id"]])
        self.assertEqual([row["text"] for row in self.rows("statement_changes")], ["Send it."])
        self.assertEqual((len(self.rows("statement_readings")), self.lines()), (1, lines))
        held = b"".join(path.read_bytes() for path in self.data.glob("server.db*"))
        for words, there in ((first["text"], False), (was["text"], False), (was["quote"], False),
                             ("Send it.", True), (CREW["text"], True), (kept["quote"], True)):
            self.assertIs(words.encode() in held, there, words)
        with self.assertRaises(Refused):
            self.statements.remove("acme", gone["id"])

    def test_it_waits_two_seconds_at_most_for_another_program_that_reads_the_records(self):
        [one] = self.stated(self.meeting, PILOT)
        with mock.patch.object(self.store, "settle") as settle:
            self.statements.remove("acme", one["id"])
        settle.assert_called_once_with(2)
        self.assertEqual(statements.SETTLE_SECONDS, 2)


class TheRecordOfChanges(ChangesCase):
    def test_a_change_of_the_person_leaves_one_line_without_a_text(self):
        """Sent a second time it changes nothing, and leaves no second line."""
        [one] = self.stated(self.meeting, PILOT)
        name, given = one["id"], {"text": "It starts on 24 March.", "whose": "Ada"}
        for work, way, what in (
                (lambda way: self.statements.accept("acme", [name], way), "page",
                 "accepted the statement"),
                (lambda way: self.statements.correct("acme", name, given, way), "command",
                 "corrected the statement"),
                (lambda way: self.statements.withdraw("acme", name, way), "program",
                 "withdrew the statement"),
                (lambda way: self.statements.restore("acme", name, way), "page",
                 "brought back the statement")):
            with self.subTest(what=what):
                before = len(self.lines())
                for _ in range(2):
                    work(way)
                    self.now += 60
                [line] = self.lines()[before:]
                self.assertEqual((line[0], changes.WHAT[line[1]].format(line[2])),
                                 (way, f"{what} {name}"))
                self.assertEqual(self.store.changes.listed("acme")[0]["at"], self.now - 120)

    def test_seven_that_are_accepted_at_once_are_one_line_with_their_number(self):
        given = [{**PILOT, "whose": f"number {number}"} for number in range(7)]
        written = [one["id"] for one in self.stated(self.meeting, *given)]
        self.assertEqual(self.statements.accept("acme", written, "page"), written)
        [(way, what, name)] = self.lines()
        self.assertEqual((way, changes.WHAT[what].format(name)), ("page", "accepted 7 statements"))

    def test_what_is_written_and_what_is_removed_leave_no_line(self):
        """The page can do neither."""
        written = self.stated(self.meeting, PILOT, CREW, whole=True)
        self.write(person=True, day="2026-03-14", statements=[{"kind": "fact", "text": "So."}])
        self.statements.remove("acme", written[0]["id"])
        self.assertEqual(self.lines(), [])

    def test_there_is_no_change_without_its_line(self):
        one, other = self.stated(self.meeting, PILOT, CREW)
        self.statements.withdraw("acme", other["id"], "command")
        before = self.everything()
        for work in (lambda: self.statements.accept("acme", [one["id"]], "page"),
                     lambda: self.statements.correct("acme", one["id"], {"text": "So."}, "page"),
                     lambda: self.statements.withdraw("acme", one["id"], "page"),
                     lambda: self.statements.restore("acme", other["id"], "page")):
            with mock.patch.object(changes, "made", side_effect=KeyboardInterrupt), \
                    self.assertRaises(KeyboardInterrupt):
                work()
            self.assertEqual(self.everything(), before)

    def test_one_that_is_not_there_is_refused_and_leaves_nothing(self):
        self.store.add_job("globex")
        [one] = self.stated(self.meeting, PILOT)
        before = self.everything()
        for work in (lambda *of: self.statements.correct(*of, {"text": "So."}, "page"),
                     lambda *of: self.statements.withdraw(*of, "page"),
                     lambda *of: self.statements.restore(*of, "page"), self.statements.remove):
            for job, identifier in (("acme", "s_000000000000"), ("globex", one["id"])):
                with self.assertRaises(Refused) as caught:
                    work(job, identifier)
                self.assertEqual((caught.exception.status, caught.exception.code,
                                  str(caught.exception)),
                                 (404, "no_statement",
                                  f"the job {job} has no statement {identifier}"))
        self.assertEqual(self.everything(), before)


if __name__ == "__main__":
    unittest.main()
