"""The owner's requests that write a statement or change one (`jobos.server.statements_api`), asked
of a real listener. An answer can be lost and its request sent again, so each is sent twice here."""

import json
import re
import unittest
from unittest import mock

from jobos.server import page, passes
from tests import test_statements_requests
from tests.statements_case import CREW, NEVER, PILOT, SIGNS
from tests.test_statements_requests import FRIDAYS, JOB, OWNER, RULES, STATEMENTS

TOLD = {"kind": "fact", "text": "The gate is green."}
ZONE = "Etc/GMT+12"
"""A zone in which nobody lives. Its clock is twelve hours behind UTC."""


class Asked(test_statements_requests.Asked):
    def post(self, path: str = "", body=None, status: int = 200) -> dict:
        """The answer to a request, which has to have this status."""
        given, answer = self.ask("POST", STATEMENTS + path, OWNER, {} if body is None else body)
        self.assertEqual(given, status, answer)
        return answer

    def lines(self) -> list[tuple[str, str, str]]:
        """The record of changes, the oldest line first: by which way, what, and of which name."""
        return [(line["way"], line["what"], line["name"])
                for line in reversed(self.store.changes.listed("acme"))]

    def everything(self) -> list:
        """What the records hold of the statements and of what was changed."""
        return [self.rows(table) for table in ("statements", "statement_changes",
                                               "statement_readings", "changes")]


class Writing(Asked):
    def test_each_statement_of_a_request_is_answered_in_its_order(self):
        meeting = self.met()
        [crew] = self.stated(meeting, CREW)
        self.now += 60
        body = {"writer": "chat", "meeting": meeting["id"], "wording": self.its_wording(meeting),
                "whole": True, "statements": [PILOT, NEVER, CREW, {"kind": "note"}, SIGNS]}
        answers = self.post("", body)["answers"]
        self.assertEqual([list(answer) for answer in answers],
                         [["written"], ["refused"], ["there"], ["refused"], ["written"]])
        pilot, never, there, note, signs = (one for answer in answers for one in answer.values())
        self.assertEqual(there, crew)
        for one, given in ((pilot, PILOT), (signs, SIGNS)):
            self.assertEqual(self.get(f"/{one['id']}")["statement"], {**one, "changes": []})
            self.assertEqual((one["kind"], one["text"], one["standing"], one["recorded"]),
                             (given["kind"], given["text"], "unread", self.now))
        self.assertEqual(never, {"error": "no_quote", "message":
                                 f"this quote does not stand in the meeting {meeting['id']}. Quote "
                                 "the words as the transcript has them, without leaving any out"})
        self.assertEqual(note, {"error": "bad_statement", "message": "a statement needs text"})
        [listed] = self.get(address=f"{JOB}/meetings")["meetings"]
        self.assertEqual(listed["statements"], "read")

        held = self.everything()
        self.assertEqual(self.post("", body), {"answers": [
            {"there": pilot}, answers[1], {"there": crew}, answers[3], {"there": signs}]})
        self.assertEqual(self.everything(), held)
        self.assertEqual(self.lines(), [], "what an agent adds leaves no line")

    def test_an_empty_reading_is_an_answer_without_statements(self):
        meeting = self.met()
        for _ in range(2):
            self.assertEqual(self.post("", {
                "writer": "chat", "meeting": meeting["id"], "whole": True, "statements": [],
                "wording": self.its_wording(meeting)}), {"answers": []})
        self.assertEqual(len(self.rows("statement_readings")), 1)

    def test_a_transcript_that_an_earlier_jobos_made_as_a_whole_is_quoted_from_its_file(self):
        """The records have no word of such a meeting. So the list of the meetings, the request and
        the answer all need the file."""
        self.made_whole(self.met())
        [meeting] = self.get(address=f"{JOB}/meetings")["meetings"]
        [answer] = self.post("", {
            "writer": "chat", "meeting": meeting["id"], "wording": meeting["wording"],
            "statements": [PILOT]})["answers"]
        self.assertEqual((answer["written"]["meeting"], answer["written"]["source_now"]),
                         (meeting["id"], "same"))

    def test_a_document_is_quoted_by_the_wording_that_it_was_given_with(self):
        note = self.written("document", "Rules of the yard", text=RULES)
        given = self.get(f"/{note['id']}", f"{JOB}/notes")["note"]
        body = {"writer": "chat", "document": note["id"], "wording": given["wording"],
                "statements": [FRIDAYS]}
        [answer] = self.post("", body)["answers"]
        self.assertEqual((answer["written"]["document"], answer["written"]["source_now"]),
                         (note["id"], "same"))
        self.now += 60
        self.store.notes.write("acme", {"kind": "document", "id": note["id"], "title": "Rules",
                                        "text": RULES + " And more."})
        said = self.refused((409, "other_words"), STATEMENTS, "POST", body)
        self.assertEqual(said, f"the document {note['id']} was changed since it was read. Read it "
                               "again, and quote it as it is now")

    def test_a_day_and_a_time_are_those_of_the_job(self):
        self.store.job_settings.change("acme", {"zone": ZONE}, "command")
        meeting = self.met()
        [answer] = self.post("", {"writer": "chat", "day": "2026-03-12",
                                  "statements": [TOLD]})["answers"]
        self.assertEqual(answer["written"]["at"], 1773273600 + 12 * 3600)
        [answer] = self.post("", {
            "writer": "chat", "meeting": meeting["id"], "wording": self.its_wording(meeting),
            "statements": [{**PILOT, "quote": "we start the pilot on the twenty fourth"}]})[
            "answers"]
        self.assertIn(f'northern yards." at {self.shown(meeting["start"] + 701)}. Quote',
                      answer["refused"]["message"])

    def shown(self, moment: float) -> str:
        """A moment as a clock twelve hours behind UTC shows it."""
        second = (int(moment) - 12 * 3600) % 86400
        return f"{second // 3600:02}:{second // 60 % 60:02}:{second % 60:02}"

    def test_a_request_is_refused_as_a_whole_with_its_word_and_its_sentence(self):
        meeting, fact = self.met(), self.written("fact", "Gates")
        day = {"writer": "chat", "day": "2026-03-12", "statements": [TOLD]}
        spoken = {"writer": "pass", "meeting": meeting["id"], "statements": [PILOT],
                  "wording": self.its_wording(meeting)}
        paper = {"writer": "chat", "wording": "0" * 64, "statements": [FRIDAYS]}
        for body, expected, sentence in (
                ({**day, "writer": "person"}, (400, "bad_statement"),
                 "writer is one of pass, chat, mcp, unattended"),
                ({**day, "writer": "unattended"}, (403, "unattended"), "JobOS takes statements"),
                ({**day, "days": 7}, (400, "bad_statement"), "a request has no key days"),
                ({}, (400, "bad_statement"), "writer is one of"),
                (spoken, (409, "reading_off"), "the daily pass reads no meetings of acme"),
                ({**spoken, "wording": "0" * 64}, (409, "other_words"), "the transcript of the"),
                ({**spoken, "meeting": "20260101T0000-none"}, (404, "no_meeting"),
                 "the job acme has no meeting 20260101T0000-none"),
                ({**paper, "document": "n_000000000000"}, (404, "no_note"),
                 "the job acme has no note n_000000000000"),
                ({**paper, "document": fact["id"]}, (409, "other_kind"),
                 f"the note {fact['id']} is of the kind fact")):
            with self.subTest(expected=expected, sentence=sentence):
                said = self.refused(expected, STATEMENTS, "POST", body)
                self.assertEqual(said[:len(sentence)], sentence)
        for body in (b"not JSON", b"[1]"):
            self.refused((400, "bad_json"), STATEMENTS, "POST", body)
        self.store.mark_meeting("acme", meeting["id"], "failed", "the recognizer ended")
        self.assertIn("cannot be quoted: the recognizer ended",
                      self.refused((409, "no_transcript"), STATEMENTS, "POST", spoken))
        self.assertEqual(self.rows(), [])

    def test_a_request_has_384_kib_at_the_most_which_twenty_of_the_longest_do_not_reach(self):
        """Also where the program that sends it writes each sign as an escape."""
        long = {"kind": "constraint", "text": "\U0001f511" * 500, "whose": "\U0001f511" * 80}
        body = json.dumps({"writer": "chat", "day": "2026-03-12", "statements": [
            {**long, "text": f"{number:02}" + long["text"][2:]} for number in range(20)]})
        self.assertGreater(len(body), 100 * 1024)
        body = body.encode() + b" " * (384 * 1024 - len(body))
        self.assertEqual([list(one) for one in self.post("", body)["answers"]], [["written"]] * 20)
        self.assertEqual(self.refused((413, "too_large"), STATEMENTS, "POST", body + b" "),
                         "this request is at most 384 KiB")
        self.assertEqual(self.refused((413, "too_large"), f"{STATEMENTS}/accept", "POST", body),
                         "this request is at most 64 KiB")


class Accepting(Asked):
    def test_those_that_are_named_and_unread_are_accepted_and_the_answer_names_them(self):
        """In their order. One that is accepted already, withdrawn or not there is passed over, and
        so is what cannot be an identifier."""
        self.store.add_job("globex")
        [answer] = self.store.statements.write(
            "globex", {"writer": "chat", "day": "2026-03-12", "statements": [TOLD]}, self.data,
            self.when)["answers"]
        pilot, signs, crew = (one["id"] for one in self.stated(self.met(), PILOT, SIGNS, CREW))
        gone = self.told("The gate is blue.", person=False)["id"]
        self.store.statements.withdraw("acme", gone, "page")
        mine = self.told("The gate is green.")["id"]
        self.now += 60
        body = {"ids": [signs, mine, gone, answer["written"]["id"], "s_000000000000", "accept", "",
                        "\ud800", "s_\0", pilot, signs]}
        self.assertEqual(self.post("/accept", body), {"accepted": [signs, pilot]})
        self.assertEqual({one["id"]: one["standing"] for one in self.get()["statements"]},
                         {pilot: "accepted", signs: "accepted", crew: "unread", mine: "accepted"})
        line = ("program", "statements_accepted", "2")
        self.assertEqual(self.lines()[1:], [line])
        held = self.everything()
        self.assertEqual(self.post("/accept", body), {"accepted": []})
        self.assertEqual(self.everything(), held)
        self.assertEqual(self.store.statements.one("globex", answer["written"]["id"])["standing"],
                         "unread")
        self.assertEqual(self.post("/accept", {"ids": [crew]}), {"accepted": [crew]})
        self.assertEqual(self.lines()[1:], [line, ("program", "statement_accepted", crew)])

    def test_it_takes_one_to_five_hundred_identifiers_and_nothing_else(self):
        there = "s_0123456789ab"
        for body in ({}, {"ids": []}, {"ids": None}, {"ids": there}, {"ids": {there: 1}},
                     {"ids": [there, 1]}, {"ids": [[there]]}, {"ids": [there] * 501},
                     {"ids": [there], "all": True}, {"id": [there]}):
            with self.subTest(body=str(body)[:40]):
                self.assertEqual(
                    self.refused((400, "bad_statement"), f"{STATEMENTS}/accept", "POST", body),
                    "statements are accepted with `ids`, a list of 1 to 500 of their identifiers, "
                    "and nothing else")
        self.assertEqual(self.post("/accept", {"ids": [there] * 500}), {"accepted": []})


class OneAfterAnother(Asked):
    def setUp(self):
        super().setUp()
        [self.crew] = self.stated(self.met(), CREW)
        self.path = f"/{self.crew['id']}"
        self.now += 60

    def twice(self, what: str, body: dict | None = None) -> dict:
        """The statement that a request answers with, which is as it is in the list. The second time
        nothing is changed."""
        answer = self.post(f"{self.path}/{what}", body)
        self.assertEqual(set(answer), {"statement"})
        [listed] = self.get(withdrawn=1)["statements"]
        self.assertEqual(answer["statement"], listed)
        held = self.everything()
        self.now += 60
        self.assertEqual(self.post(f"{self.path}/{what}", body), answer)
        self.assertEqual(self.everything(), held)
        self.now += 60
        return answer["statement"]

    def test_each_change_answers_with_the_statement_as_it_is_now(self):
        first = self.now
        one = self.twice("correct", {"text": "Send Ada the list.", "whose": "Bryn"})
        self.assertEqual(one, {**self.crew, "text": "Send Ada the list.", "whose": "Bryn",
                               "standing": "accepted", "accepted": first, "changed": first,
                               "corrected": first})
        gone = self.twice("withdraw")
        self.assertEqual(gone, {**one, "withdrawn": first + 120, "changed": first + 120})
        self.assertEqual(self.get()["statements"], [])
        back = self.twice("restore")
        self.assertEqual(back, {**one, "changed": first + 240})
        self.assertEqual([one["what"] for one in self.get(self.path)["statement"]["changes"]],
                         ["corrected", "withdrawn", "restored"])
        self.assertEqual(self.lines(), [("program", f"statement_{what}", self.crew["id"])
                                        for what in ("corrected", "withdrawn", "restored")])

    def test_a_removal_answers_with_the_statement_as_it_was_and_leaves_nothing(self):
        self.post(f"{self.path}/correct", {"kind": "commitment"})
        was = self.get(self.path)["statement"]
        del was["changes"]
        self.assertEqual(self.post(f"{self.path}/remove"), {"removed": was})
        self.assertEqual(self.everything()[:3], [[], [], []])
        said = self.refused((404, "no_statement"), f"{STATEMENTS}{self.path}/remove", "POST", {})
        self.assertEqual(said, f"the job acme has no statement {self.crew['id']}")
        self.assertEqual(self.lines(), [("program", "statement_corrected", self.crew["id"])],
                         "only a command and a program can remove one, which leaves no line")

    def test_one_of_a_kind_that_a_later_jobos_wrote_is_changed_as_every_other(self):
        """It keeps its kind until it is given another one."""
        with self.store.transaction() as db:
            db.execute("UPDATE statements SET kind = 'risk'")
        identifier = self.crew["id"]
        self.assertEqual(self.post("/accept", {"ids": [identifier]}), {"accepted": [identifier]})
        for what, body, kind in (("correct", {"text": "Send it."}, "risk"),
                                 ("withdraw", {}, "risk"), ("restore", {}, "risk"),
                                 ("correct", {"kind": "fact"}, "fact")):
            with self.subTest(what=what, body=body):
                answer = self.post(f"{self.path}/{what}", body)
                self.assertEqual(answer["statement"]["kind"], kind)
        self.assertEqual([one["kind"] for one in self.get(self.path)["statement"]["changes"]],
                         ["risk"] * 4)
        with self.store.transaction() as db:
            db.execute("UPDATE statements SET kind = 'risk'")
        self.assertEqual(self.post(f"{self.path}/remove")["removed"]["kind"], "risk")

    def test_a_correction_of_nothing_and_one_of_the_quote_are_refused(self):
        for body, sentence in (
                ({}, "there is nothing to correct: give a text, a kind or whose it is"),
                ({"quote": "I'll send you"}, "a correction has no key quote: it takes kind, text, "
                                             "whose"),
                ({"text": " "}, "the text is empty"), ({"text": 7}, "text has to be text"),
                ({"kind": "note"}, "kind is one of decision, constraint, commitment, question, "
                                   "action, fact")):
            with self.subTest(body=body):
                said = self.refused((400, "bad_statement"), f"{STATEMENTS}{self.path}/correct",
                                    "POST", body)
                self.assertEqual(said, sentence)
        self.assertEqual(self.get(self.path)["statement"], {**self.crew, "changes": []})

    def test_one_that_the_job_does_not_have_and_a_job_that_is_not_there_are_said(self):
        self.store.add_job("globex")
        for what, body in (("correct", {"text": "Mine."}), ("withdraw", {}), ("restore", {}),
                           ("remove", {})):
            for job, expected, sentence in (
                    ("globex", (404, "no_statement"),
                     f"the job globex has no statement {self.crew['id']}"),
                    ("nowhere", (404, "no_job"), "there is no job called nowhere")):
                with self.subTest(what=what, job=job):
                    said = self.refused(
                        expected, f"/v1/owner/jobs/{job}/statements{self.path}/{what}", "POST",
                        body)
                    self.assertEqual(said, sentence)
        for path, body in (("", {"writer": "chat", "day": "2026-03-12", "statements": [TOLD]}),
                           ("/accept", {"ids": [self.crew["id"]]})):
            self.refused((404, "no_job"), f"/v1/owner/jobs/nowhere/statements{path}", "POST", body)
        self.assertEqual(self.get(self.path)["statement"], {**self.crew, "changes": []})


class WhoAsks(Asked):
    def test_a_change_says_whether_the_page_or_a_program_made_it(self):
        """What a key of the page may send is held in `page.CHANGES`, and the body that was held
        against it is the one that counts."""
        address = r"/v1/owner/jobs/[^/]+/statements/"
        entries = (page.Change(re.compile(address + "accept"), ("ids",)),
                   page.Change(re.compile(address + "[^/]+/correct"), ("text", "whose", "kind")),
                   page.Change(re.compile(address + "[^/]+/(withdraw|restore)"), (), {}))
        key = self.service.page.exchange(self.service.page.ticket())
        origin = {"Origin": f"http://127.0.0.1:{self.port}"}
        one = self.told("The gate is green.", person=False)["id"]
        with mock.patch.object(page, "CHANGES", entries):
            for path, body in (("accept", {"ids": [one]}), (f"{one}/correct", {"whose": "Ada"}),
                               (f"{one}/withdraw", {}), (f"{one}/restore", {})):
                status, answer = self.ask("POST", f"{STATEMENTS}/{path}", key, body, origin)
                self.assertEqual(status, 200, answer)
            self.refused((403, "page_reads"), f"{STATEMENTS}/{one}/remove", "POST", {}, key,
                         headers=origin)
        self.assertEqual(self.lines(), [("page", f"statement_{what}", one) for what in (
            "accepted", "corrected", "withdrawn", "restored")])

    def test_nobody_but_the_owner_on_this_computer_may_change_anything(self):
        one = self.told("The gate is green.", person=False)["id"]
        held = self.everything()
        for path, body in (("", {"writer": "chat", "day": "2026-03-12", "statements": [TOLD]}),
                           ("/accept", {"ids": [one]}), (f"/{one}/correct", {"text": "Mine."}),
                           (f"/{one}/withdraw", {}), (f"/{one}/restore", {}),
                           (f"/{one}/remove", {})):
            for token in (None, "wrong", self.tokens["laptop"]):
                self.refused((401, "unauthorized"), STATEMENTS + path, "POST", body, token)
            self.refused((403, "owner_is_local"), STATEMENTS + path, "POST", body,
                         headers={"X-Forwarded-For": "192.0.2.7"})
        self.assertEqual(self.everything(), held)

    def test_a_package_writes_reads_and_changes_a_fact_as_its_document_says(self):
        """`docs/passes.md` tells the author of a package to put a result into a note, by the
        requests of the owner. A fact is a note as before, and none of the statements."""
        context = passes.Context("counter", {}, self.store, self.archive, "ffmpeg",
                                 f"http://127.0.0.1:{self.port}", OWNER)
        notes = f"{JOB}/notes"
        fact = {"kind": "fact", "title": "Hours in March", "text": "212 hours were recorded."}
        status, answer = context.request("POST", notes, fact)
        self.assertEqual((status, answer["replaced"]), (201, False))
        note = answer["note"]
        self.assertEqual({key: note[key] for key in fact}, fact)
        self.assertEqual(context.request("GET", f"{notes}/{note['id']}"), (200, {"note": note}))
        status, answer = context.request("POST", notes, {**fact, "id": note["id"],
                                                         "text": "214 hours were recorded."})
        self.assertEqual((status, answer["replaced"], answer["note"]["id"],
                          answer["note"]["text"]),
                         (200, True, note["id"], "214 hours were recorded."))
        status, answer = context.request("GET", f"{STATEMENTS}?facts=1&words=hours")
        self.assertEqual((status, answer["statements"], [one["id"] for one in answer["facts"]]),
                         (200, [], [note["id"]]))
        status, answer = context.request("GET", "/v1/owner/jobs/nowhere/notes")
        self.assertEqual((status, set(answer)), (404, {"error", "message"}))


if __name__ == "__main__":
    unittest.main()
