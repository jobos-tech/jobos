"""How statements are written and given again (`jobos.server.statements.Statements`): who may write
which, what is refused and with which sentence, when two are the same, and what holds while the
source of one changes."""

import sqlite3
import tempfile
import threading
import unittest
from datetime import timedelta, timezone
from pathlib import Path
from unittest import mock

from jobos.server import clock, statements, transcribe
from jobos.server import store as store_module
from jobos.server.notes import NotesError
from jobos.server.refused import Refused
from jobos.server.statements import OFF_SECONDS, wording_of
from jobos.server.store import Store, StoreError
from tests.statements_case import CREW, NEVER, P, PILOT, SAID, SIGNS, T0, Case
from tests.test_server_arrivals import SCHEMA_2
from tests.test_server_store import SCHEMA_1

DAY = "2026-03-14"
MIDNIGHT = T0 - 36900       # its first moment in UTC

TEXT = "The two northern yards.\n\nNo delivery after 16:00 on Fridays, says Ada."
LATE = {"kind": "constraint", "text": "Nothing is delivered after 16:00 on a Friday.",
        "quote": "no delivery after 16:00 on Fridays"}
OWN = {"kind": "fact", "text": "The gate has a new code."}


class StoreCase(Case):
    def setUp(self):
        super().setUp()
        self.meeting = self.met()

    def document(self, text: str = TEXT, title: str = "Yards", **more) -> dict:
        return self.store.notes.write("acme", {
            "kind": "document", "title": title, "text": text, **more})[0]

    def of_document(self, note: dict, *given: dict, **more) -> list[dict]:
        """A chat writes statements of a document as it is now. The answers."""
        return self.write(**{"writer": "chat", "document": note["id"], "statements": list(given),
                             "wording": wording_of(note["text"]), **more})

    def whole_is_refused(self, status: int, code: str, work, *given, **more) -> str:
        """That a request is refused as a whole and writes nothing. Its sentence."""
        before = self.rows(), self.rows("statement_readings")
        with self.assertRaises(Refused) as caught:
            work(*given, **more)
        self.assertEqual((caught.exception.status, caught.exception.code), (status, code),
                         caught.exception)
        self.assertEqual((self.rows(), self.rows("statement_readings")), before)
        return str(caught.exception)


class WhatIsWritten(StoreCase):
    def test_a_statement_of_a_meeting_is_given_with_everything_that_is_known_of_it(self):
        began = self.meeting["start"]
        [answer] = self.quoted(self.meeting, CREW)
        given = answer["written"]
        self.assertRegex(given["id"], "s_[0-9a-f]{12}")
        self.assertEqual(given, {
            "id": given["id"], "standing": "unread", "kind": "action",
            "text": "Send Ada the crew list by Friday noon.", "whose": "me", "writer": "chat",
            "source": "meeting", "meeting": self.meeting["id"], "client": self.client.id,
            "began": began + SAID[0][0], "document": None, "title": None, "day": None,
            "source_now": "same",
            "at": began + 968.4, "until": began + 971.9, "side": "me",
            "quote": "I'll send you the crew list", "recorded": self.now, "changed": self.now,
            "accepted": None, "withdrawn": None, "corrected": None})
        self.assertEqual(self.store.statements.one("acme", given["id"]), {**given, "changes": []})
        self.assertEqual(self.store.statements.every("acme"), [given])
        self.assertEqual(self.store.statements.every("globex"), [])

    def test_each_source_gives_the_moment_from_which_a_statement_holds(self):
        """The day is that of the job's clock, which here is an hour ahead of UTC."""
        self.when = clock.Clock("acme", "Nowhere/Town", True, lambda seconds: 3600)
        [of_meeting] = self.stated(self.meeting, PILOT)
        self.now += 60
        note = self.document()
        self.now += 60
        [plain] = self.of_document(note, LATE)
        [later] = self.of_document(note, {**LATE, "day": "2026-03-20"})
        [own] = self.write(writer="chat", day=DAY, statements=[OWN])
        began = self.meeting["start"]
        for one, source, day, at, until, side, quote in (
                (of_meeting, "meeting", None, began + 701, began + 705.5, "me",
                 "So we start the pilot on the twenty-third"),
                (plain["written"], "document", None, self.now - 60, None, None,
                 "No delivery after 16:00 on Fridays"),
                (later["written"], "document", "2026-03-20", MIDNIGHT + 6 * 86400 - 3600, None,
                 None, "No delivery after 16:00 on Fridays"),
                (own["written"], "day", DAY, MIDNIGHT - 3600, None, None, None)):
            with self.subTest(source=source, day=day):
                self.assertEqual([one[key] for key in ("source", "day", "at", "until", "side",
                                                       "quote")],
                                 [source, day, at, until, side, quote])
        self.assertEqual([(one["document"], one["title"], one["source_now"], one["meeting"])
                          for one in (plain["written"], own["written"])],
                         [(note["id"], "Yards", "same", None), (None, None, None, None)])

    def test_the_place_tells_two_statements_of_one_moment_apart(self):
        self.transcript(self.meeting["id"], (
            (0, 2, "them", "that works for me"), (0, 2, "me", "That works for me.")))
        fact = {"kind": "fact", "text": "It works.", "quote": "that works for me"}
        self.stated(self.meeting, {**fact, "side": "me"}, {**fact, "side": "them"})
        self.assertEqual([(row["place"], row["side"], row["quote"]) for row in self.rows()],
                         [(1, "me", "That works for me"), (0, "them", "that works for me")])
        self.of_document(self.document("It is so. \U0001f4e6 It works, says Ada."),
                         {**fact, "quote": "it works says ada"})
        self.assertEqual(self.rows()[-1]["place"], 12)

    def test_what_is_said_of_whose_and_the_text_is_kept_on_one_line(self):
        [one] = self.stated(self.meeting, {**PILOT, "text": " The  pilot\n\u2028starts.\t",
                                           "whose": "\nAda  Byron "})
        self.assertEqual((one["text"], one["whose"]), ("The pilot starts.", "Ada Byron"))

    def test_at_and_side_say_which_place_is_meant(self):
        self.transcript(self.meeting["id"], (
            (0, 2, "me", "that works for me"), (60, 2, "them", "that works for me"),
            (90, 2, "me", "that works for me")))
        fact, began = {**PILOT, "quote": "that works for me"}, self.meeting["start"]
        for named, at in (({}, 0), ({"at": began + 61}, 60), ({"side": "them"}, 60),
                          ({"at": began + 61.5, "side": "me"}, 90), ({"at": None}, 0),
                          ({"at": began}, 0), ({"at": self.meeting["end"]}, 90)):
            with self.subTest(named=named):
                [one] = self.quoted(self.meeting, {**fact, **named})
                [found] = one.values()
                self.assertEqual(found["at"], began + at)


class WhoWrites(StoreCase):
    def test_what_an_agent_writes_is_unread_whichever_agent_it_was(self):
        self.store.job_settings.change("acme", {"read_meetings": True}, "command")
        for number, writer in enumerate(("pass", "chat", "mcp")):
            [one] = self.stated(self.meeting, {**PILOT, "whose": f"number {number}"},
                                writer=writer)
            self.assertEqual((one["writer"], one["standing"], one["accepted"]),
                             (writer, "unread", None))

    def test_what_the_person_writes_is_accepted(self):
        for more in ({"meeting": self.meeting["id"], "wording": self.its_wording(self.meeting),
                      "statements": [PILOT]}, {"day": DAY, "statements": [OWN]}):
            [answer] = self.write(person=True, **more)
            one = answer["written"]
            self.assertEqual((one["writer"], one["standing"], one["accepted"]),
                             ("person", "accepted", self.now))
        sentence = self.whole_is_refused(400, "bad_statement", self.write, person=True,
                                         writer="person", day=DAY, statements=[OWN])
        self.assertEqual(sentence, "a request has no key writer: it takes meeting, document, day, "
                                   "wording, whole, statements")
        self.whole_is_refused(400, "bad_statement", self.write, writer="person", day=DAY,
                              statements=[OWN])

    def test_an_unattended_run_writes_nothing(self):
        sentence = ("JobOS takes statements from the person, from a chat and from its own daily "
                    "pass. This run is none of these, or Hermes did not say what it is, so nothing "
                    "was written")
        for more in ({"meeting": self.meeting["id"], "wording": self.its_wording(self.meeting),
                      "whole": True, "statements": [PILOT]}, {"day": DAY, "statements": [OWN]}, {}):
            with self.subTest(more=more):
                self.assertEqual(self.whole_is_refused(403, "unattended", self.write,
                                                       writer="unattended", **more), sentence)

    def test_the_pass_writes_from_meetings_alone_and_only_while_the_setting_is_on(self):
        def turn(on: bool):
            self.store.job_settings.change("acme", {"read_meetings": on}, "command")

        off = ("the daily pass reads no meetings of acme for statements: that is a setting of the "
               "job, and it is off")
        self.assertEqual(self.whole_is_refused(409, "reading_off", self.quoted, self.meeting,
                                               PILOT, writer="pass"), off)
        for writer in ("chat", "mcp"):
            self.stated(self.meeting, {**PILOT, "whose": writer}, writer=writer)
        turn(True)
        self.stated(self.meeting, PILOT, writer="pass")
        with self.before_the_write(lambda: turn(False)):
            self.assertEqual(self.whole_is_refused(409, "reading_off", self.quoted, self.meeting,
                                                   CREW, writer="pass"), off)
        with self.before_the_write(lambda: turn(True)):
            self.stated(self.meeting, CREW, writer="pass")
        note = self.document()
        for writer, sentence in (
                ("pass", "the daily pass writes statements of meetings and of nothing else"),
                ("mcp", "over MCP a statement is taken from a meeting and from nothing else")):
            for work in (lambda: self.of_document(note, LATE, writer=writer),
                         lambda: self.write(writer=writer, day=DAY, statements=[OWN])):
                self.assertEqual(self.whole_is_refused(400, "bad_statement", work), sentence)


class WhatIsRefused(StoreCase):
    TAKES = "writer, meeting, document, day, wording, whole, statements"
    MANY = ("a request writes 1 to 20 statements, or none where the whole meeting was read and "
            "nothing in it is one")
    SOURCE = "a request has one source: a meeting, a document or a day"
    NAMES = "a request from a meeting or a document names the wording that was read"
    MOMENT = "at is a moment within the meeting, and side is me or them"
    A_DAY = "day is a date that exists, written YYYY-MM-DD"

    def test_each_refusal_of_a_request_has_its_code_and_its_sentence(self):
        good = {"writer": "chat", "meeting": self.meeting["id"], "statements": [PILOT],
                "wording": self.its_wording(self.meeting)}
        for change, sentence in (
                ({"title": "x"}, f"a request has no key title: it takes {self.TAKES}"),
                ({"writer": "agent"}, "writer is one of pass, chat, mcp, unattended"),
                ({"writer": None}, "writer is one of pass, chat, mcp, unattended"),
                ({"writer": 1}, "writer has to be text"),
                ({"meeting": None}, self.SOURCE), ({"day": DAY}, self.SOURCE),
                ({"document": "n_a4ef12e2a694"}, self.SOURCE),
                ({"wording": None}, self.NAMES),
                ({"wording": "\0"}, "wording holds a NUL or half of a surrogate pair, which is no "
                                    "text"),
                ({"meeting": "\ud83d"}, "meeting holds a NUL or half of a surrogate pair, which is "
                                        "no text"),
                ({"meeting": None, "document": "n_a4ef12e2a694", "wording": None}, self.NAMES),
                ({"meeting": None, "day": "2026-02-30"}, self.A_DAY),
                ({"meeting": None, "day": "20260314"}, self.A_DAY),
                ({"meeting": None, "day": DAY, "whole": True}, "only a meeting is read whole"),
                ({"whole": "yes"}, "whole is true or false"),
                ({"statements": []}, self.MANY), ({"statements": None}, self.MANY),
                ({"statements": PILOT}, self.MANY), ({"statements": [PILOT] * 21}, self.MANY),
                ({"statements": [PILOT] * 21, "whole": True}, self.MANY)):
            with self.subTest(change=change):
                self.assertEqual(self.whole_is_refused(
                    400, "bad_statement", self.write, **{**good, **change}), sentence)
        self.assertEqual(len(self.write(**{**good, "statements": [NEVER] * 20})), 20)
        self.assertEqual(self.write(**{**good, "statements": None, "whole": True}), [])

    def test_a_day_at_the_end_of_the_calendar_is_refused_where_the_clock_has_none(self):
        """The rules of a zone say nothing of a moment outside of it."""
        zone = timezone(timedelta(hours=1))
        self.when = clock.Clock("acme", "Nowhere/Town", True, lambda seconds: int(
            clock._in(zone, seconds).utcoffset().total_seconds()))
        for day in ("0001-01-01", "9999-12-31"):
            with self.subTest(day=day):
                self.assertEqual(self.whole_is_refused(
                    400, "bad_statement", self.write, writer="chat", day=day, statements=[OWN]),
                    self.A_DAY)

    def refused(self, answers: list[dict]) -> list[tuple[str, str]]:
        return [(answer["refused"]["error"], answer["refused"]["message"]) for answer in answers]

    def test_each_refusal_has_its_code_and_its_sentence(self):
        """What is wrong with one statement costs the others of the request nothing."""
        without = "a statement from a meeting or a document needs its quote"
        began, ends = self.meeting["start"], self.meeting["end"]
        cases = (
            ({"title": "x"}, "a statement has no key title: it takes kind, text, whose, quote, at, "
                             "side, day"),
            ({"kind": None}, "a statement needs kind"), ({"text": None}, "a statement needs text"),
            ({"kind": "idea"}, "kind is one of decision, constraint, commitment, question, action, "
                               "fact"),
            ({"kind": ["fact"]}, "kind has to be text"), ({"text": 7}, "text has to be text"),
            ({"text": " \n"}, "the text is empty"),
            ({"text": "x" * 501}, "the text has 501 characters and may have 500"),
            ({"text": "x\0"}, "text holds a NUL or half of a surrogate pair, which is no text"),
            ({"whose": "x" * 81}, "whose has 81 characters and may have 80"),
            ({"quote": None}, without), ({"quote": "we start"}, "a quote has three words at least"),
            ({"quote": "we start " + "x" * 492}, "the quote has 501 characters and may have 500"),
            ({"at": "10:16"}, self.MOMENT), ({"at": True}, self.MOMENT),
            ({"at": began - 0.1}, self.MOMENT), ({"at": ends + 0.1}, self.MOMENT),
            ({"at": float("nan")}, self.MOMENT), ({"side": "both"}, self.MOMENT),
            ({"day": DAY}, "only a statement from a document has a day of its own"))
        for change, sentence in cases:
            with self.subTest(change=change):
                bad, good = self.quoted(self.meeting, {**PILOT, **change}, PILOT)
                self.assertEqual(self.refused([bad]), [("bad_statement", sentence)])
                self.assertEqual(list(good)[0], "written" if change == {"title": "x"} else "there")
        self.assertEqual(self.refused(self.quoted(self.meeting, "x")), [
            ("bad_statement", "a statement is an object with kind and text")])
        self.stated(self.meeting, {**CREW, "text": "x" * 500, "whose": "x" * 80})

        day = {"writer": "chat", "day": DAY}
        for change, sentence in (
                ({"quote": "we start today"},
                 "a statement for a day has no quote: there is nothing to hold it against"),
                ({"at": MIDNIGHT}, self.MOMENT), ({"side": "me"}, self.MOMENT)):
            with self.subTest(source="day", change=change):
                self.assertEqual(self.refused(self.write(**day, statements=[{**OWN, **change}])),
                                 [("bad_statement", sentence)])
        note = self.document()
        for change, sentence in (
                ({"quote": None}, without), ({"at": note["created"]}, self.MOMENT),
                ({"side": "me"}, self.MOMENT), ({"day": "14 March"}, self.A_DAY),
                ({"day": "20260314"}, self.A_DAY)):
            with self.subTest(source="document", change=change):
                self.assertEqual(self.refused(self.of_document(note, {**LATE, **change})),
                                 [("bad_statement", sentence)])

    def test_a_quote_that_does_not_stand_there_is_refused_by_itself(self):
        said, never, other, apart, crew = self.quoted(
            self.meeting, PILOT, NEVER, {**SIGNS, "side": "me"},
            {**PILOT, "quote": "the two northern yards who signs"}, CREW)
        self.assertEqual(self.when.written(self.meeting["start"], "%H:%M:%S"), "10:25:00")
        self.assertEqual([list(one) for one in (said, crew)], [["written"]] * 2)
        ends = "Quote the words as the transcript has them, without leaving any out"
        self.assertEqual(self.refused([never, other, apart]), [
            ("no_quote", f"this quote does not stand in the meeting {self.meeting['id']}. {ends}"),
            ("no_quote", f"these words stand in the meeting {self.meeting['id']} at 10:37:20 on "
                         "the side them, and not on the side me"),
            ("no_quote", f"this quote does not stand in the meeting {self.meeting['id']}, whose "
                         "transcript has \"So we start the pilot on the twenty-third with the two "
                         f"northern yards.\" at 10:36:41. {ends}")])
        note = self.document()
        self.assertEqual(self.refused(self.of_document(note, NEVER)), [
            ("no_quote", f"this quote does not stand in the document {note['id']}. Quote the words "
                         "as the document has them, without leaving any out")])

    def test_a_meeting_whose_words_are_not_given_is_refused_with_why(self):
        words = self.its_wording(self.meeting)

        def row(**more):
            with self.store.transaction() as db:
                db.execute("UPDATE meetings SET state = ?, reason = ?, open = ?",
                           [{"state": "ready", "reason": None, "open": 0, **more}[key]
                            for key in ("state", "reason", "open")])

        why = f"the meeting {self.meeting['id']} has no transcript now, so its words cannot be " \
              "quoted: "
        goes_on = f"the meeting {self.meeting['id']} may still be going on, and its words can be " \
                  "quoted once it is over"
        for change, says in (
                ({"state": "waiting"}, why + "it waits for one"),
                ({"state": "running"}, why + "one is being made"),
                ({"state": "failed", "reason": "the engine ended"}, why + "the engine ended"),
                # Whoever quotes its words has read them: it has a transcript so far.
                ({"open": 1}, goes_on), ({"open": 1, "state": "waiting"}, goes_on),
                ({"open": 1, "state": "running"}, goes_on)):
            row(**change)
            with self.subTest(change=change):
                self.assertEqual(self.whole_is_refused(
                    409, "no_transcript", self.quoted, self.meeting, PILOT, wording=words), says)
        self.made_whole(self.meeting)
        row()
        words = self.its_wording(self.meeting)
        self.file_of(self.meeting).write_bytes(b"{")
        self.assertEqual(self.whole_is_refused(
            409, "no_transcript", self.quoted, self.meeting, PILOT, wording=words),
            why + "what is kept of it cannot be read")

    def test_a_source_that_is_not_there_is_refused_as_today(self):
        note = self.store.notes.write("acme", {"kind": "fact", "title": "Yards", "text": TEXT})[0]
        words = wording_of(TEXT)
        for error, code, body in (
                (StoreError, "no_meeting", {"meeting": "20260314T1015-0000"}),
                (NotesError, "no_note", {"document": "n_000000000000"}),
                (NotesError, "other_kind", {"document": note["id"]})):
            with self.subTest(code=code), self.assertRaises(error) as caught:
                self.write(writer="chat", wording=words, statements=[LATE], **body)
            self.assertEqual(caught.exception.code, code)
        self.assertEqual(str(caught.exception), f"the note {note['id']} is of the kind fact and "
                                                "not of the kind document")
        self.assertEqual(self.rows(), [])

    def test_one_that_is_not_there_is_refused(self):
        self.stated(self.meeting, PILOT)
        for identifier in ("s_000000000000", self.meeting["id"]):
            with self.assertRaises(Refused) as caught:
                self.store.statements.one("acme", identifier)
            self.assertEqual((caught.exception.status, caught.exception.code,
                              str(caught.exception)),
                             (404, "no_statement", f"the job acme has no statement {identifier}"))


class WhileTheSourceChanges(StoreCase):
    def other_words(self, *given, **more) -> None:
        self.assertEqual(
            self.whole_is_refused(409, "other_words", self.quoted, self.meeting, *given, **more),
            f"the transcript of the meeting {self.meeting['id']} was made again since it was read. "
            "Read it again, and quote it as it is now")

    def again(self) -> None:
        """The meeting is heard once more, in sound that reads as before, and one word of it is
        another one each time."""
        self.now += 60
        self.transcript(self.meeting["id"], (*SAID, (1000, 2, "me", f"So {self.now:.0f}.")))
        self.assertEqual(self.store.meeting("acme", self.meeting["id"])["sound"],
                         self.meeting["sound"])

    def test_a_transcript_that_was_made_again_with_the_same_digest_is_another_one(self):
        read = self.its_wording(self.meeting)
        self.again()
        self.other_words(PILOT, wording=read)
        self.other_words(wording=read, whole=True)
        with self.before_the_write(self.again):
            self.other_words(PILOT, whole=True)
        self.stated(self.meeting, PILOT)

    def test_a_deletion_between_the_reading_and_the_write_leaves_no_statement(self):
        """Also where the words that are quoted are in none of the recordings that went, and where
        no meeting is left."""
        start = self.meeting["start"]
        for first, last, left in ((start + 960, start + 980, 1), (T0, T0 + 20 * P, 0)):
            with self.subTest(left=left), \
                    self.before_the_write(lambda: self.delete(first, last)):
                self.other_words(PILOT, whole=True)
            self.assertEqual(len(self.store.meetings("acme")), left)

    def test_a_document_that_was_changed_since_it_was_read_gives_no_statement(self):
        note = self.document()
        sentence = (f"the document {note['id']} was changed since it was read. Read it again, and "
                    "quote it as it is now")

        def change(text):
            return lambda: self.document(text, id=note["id"])

        with self.before_the_write(change(TEXT + " So it is.")):
            self.assertEqual(self.whole_is_refused(409, "other_words", self.of_document, note,
                                                   LATE), sentence)
        self.assertEqual(self.whole_is_refused(409, "other_words", self.of_document, note, LATE),
                         sentence)
        with self.before_the_write(lambda: self.store.notes.remove("acme", note["id"])), \
                self.assertRaises(NotesError) as caught:
            self.of_document(note, LATE, wording=wording_of(TEXT + " So it is."))
        self.assertEqual((caught.exception.code, self.rows()), ("no_note", []))

    def test_a_request_that_was_cut_off_wrote_all_of_it_or_nothing(self):
        free = statements.Statements._free
        for failing in (
                mock.patch.object(statements.Statements, "_note", side_effect=KeyboardInterrupt),
                mock.patch.object(statements.Statements, "_free",
                                  side_effect=[free(self.store._connection, "acme"),
                                               KeyboardInterrupt])):
            with self.subTest(failing=failing), failing, self.assertRaises(KeyboardInterrupt):
                self.quoted(self.meeting, PILOT, CREW, whole=True)
            self.assertEqual((self.rows(), self.rows("statement_readings")), ([], []))
        self.quoted(self.meeting, PILOT, CREW, whole=True)
        self.assertEqual([len(self.rows(table)) for table in ("statements", "statement_readings")],
                         [2, 1])


class WhenTwoAreTheSame(StoreCase):
    def test_the_same_call_twice_writes_each_statement_once(self):
        note = self.document()
        for work in (lambda: self.quoted(self.meeting, PILOT, CREW, PILOT),
                     lambda: self.of_document(note, LATE, {**LATE, "day": DAY}, LATE),
                     lambda: self.write(writer="chat", day=DAY, statements=[OWN, SIGNS_OF_DAY,
                                                                            OWN])):
            first = work()
            self.now += 60
            self.assertEqual([list(one) for one in first], [["written"], ["written"], ["there"]])
            self.assertEqual(work(), [{"there": one} for answer in first
                                      for one in answer.values()])
        self.assertEqual(len(self.rows()), 6)

    def test_one_that_differs_in_whose_kind_side_or_text_is_another(self):
        self.transcript(self.meeting["id"], (
            (0, 2, "them", "that works for me"), (0, 2, "me", "that works for me")))
        one = {"kind": "fact", "text": "It works.", "whose": "Ada", "quote": "that works for me",
               "side": "me"}
        self.stated(self.meeting, one, *({**one, **change} for change in (
            {"whose": ""}, {"kind": "decision"}, {"side": "them"}, {"text": "It works"})))

    def test_another_place_another_quote_and_another_source_are_another(self):
        self.transcript(self.meeting["id"], (
            (0, 2, "me", "that works for me"), (60, 2, "me", "that works for me too")))
        one, began = {**PILOT, "quote": "that works for me"}, self.meeting["start"]
        self.stated(self.meeting, one, {**one, "at": began + 60},
                    {**one, "quote": "that works for me too"})
        for other in (self.met(client=self.paired("tower"), said=SAME),
                      self.met(T0 + 20 * P, said=SAME)):
            self.stated(other, one)
        for note in (self.document(), self.document()):
            self.assertEqual(list(self.of_document(note, LATE)[0]), ["written"])
        for day in (DAY, "2026-03-15"):
            self.assertEqual(list(self.write(writer="chat", day=day, statements=[OWN])[0]),
                             ["written"])

    def test_the_side_counts_where_a_transcript_that_was_made_again_has_the_two_in_another_order(
            self):
        """Both sides have the same words at one moment, because the microphone heard them too."""
        one = {**PILOT, "quote": "that works for me", "side": "me"}
        for sides in (("me", "them"), ("them", "me")):
            self.transcript(self.meeting["id"], [(0, 2, side, "that works for me")
                                                 for side in sides])
            self.stated(self.meeting, {**one, "side": sides[0]})
        self.assertEqual([(row["place"], row["side"]) for row in self.rows()],
                         [(0, "me"), (0, "them")])

    def test_what_went_or_came_before_the_quote_makes_no_other_statement_of_it(self):
        """A sentence is put into a document further up, a recording of the meeting is heard late,
        and one is deleted."""
        note, began = self.document(), self.meeting["start"]
        [of_meeting], [answer] = self.stated(self.meeting, CREW), self.of_document(note, LATE)

        def written():
            longer = self.document("The yards in short. " + TEXT, id=note["id"])
            return self.of_document(longer, LATE)

        def heard():
            self.hear(self.recordings(self.meeting)[1],
                      [(10, 2, "them", "I was away."), (20, 2, "me", "We have just begun.")])
            return self.quoted(self.meeting, CREW)

        def deleted():
            gone = self.delete(began + 60, began + 80)      # in which the first words were heard
            self.assertEqual(gone["recordings"], 1)
            [left] = self.store.meetings("acme")
            return self.quoted(left, CREW)

        for again, one in ((written, answer["written"]), (heard, of_meeting),
                           (deleted, of_meeting)):
            with self.subTest(again=again.__name__):
                self.assertEqual([[(key, given["id"]) for key, given in answer.items()]
                                  for answer in again()], [[("there", one["id"])]])

    def test_words_that_lie_a_little_elsewhere_by_now_make_no_other_statement(self):
        """As where the meeting was heard anew. The clock of a recorder and the sound of a recording
        lie apart as well."""
        [one] = self.stated(self.meeting, CREW)
        most = OFF_SECONDS
        for moved, what in ((0.8, "there"), (-0.8, "there"), (most - 0.1, "there"),
                            (0.1 - most, "there"), (most + 0.2, "written"),
                            (-0.2 - most, "written")):
            with self.subTest(moved=moved):
                self.transcript(self.meeting["id"], [(second + moved, *more)
                                                     for second, *more in SAID])
                [answer] = self.quoted(self.meeting, CREW)
                self.assertEqual(list(answer), [what])
                self.assertEqual(answer[what]["id"] == one["id"], what == "there")

    def test_the_same_statement_of_another_job_is_another(self):
        self.store.add_job("globex")
        self.write(writer="chat", day=DAY, statements=[OWN])
        body = {"writer": "chat", "day": DAY, "statements": [OWN]}
        [answer] = self.store.statements.write("globex", body, self.data, self.when)["answers"]
        self.assertEqual(list(answer), ["written"])

    def test_two_runs_at_once_write_each_statement_once_and_note_one_reading(self):
        """Both have found their quotes before one of them writes."""
        both, place = threading.Barrier(2, timeout=10), statements.place

        def found(*given):
            there = place(*given)
            if there.at == self.meeting["start"] + 968.4:
                both.wait()
            return there

        with mock.patch.object(statements, "place", found):
            runs = [Run(self.quoted, self.meeting, PILOT, CREW, whole=True) for _ in range(2)]
            answers = [run.answer() for run in runs]
        self.assertEqual(sorted([list(one)[0] for one in answer] for answer in answers),
                         [["there"] * 2, ["written"] * 2])
        self.assertEqual([len(self.rows(table)) for table in ("statements", "statement_readings")],
                         [2, 1])


SIGNS_OF_DAY = {"kind": SIGNS["kind"], "text": SIGNS["text"]}
SAME = ((0, 2, "me", "that works for me"),)


class Run(threading.Thread):
    """`work` in a thread of its own, with what it returned."""

    def __init__(self, work, *given, **more):
        super().__init__(daemon=True)
        self._work, self._given, self._more, self._answer = work, given, more, None
        self.start()

    def run(self):
        self._answer = self._work(*self._given, **self._more)

    def answer(self):
        self.join(20)
        return self._answer


class WhatBecameOfTheSource(StoreCase):
    def now_given(self) -> list[tuple]:
        return [(one["source_now"], one["quote"], one["title"])
                for one in self.store.statements.every("acme")]

    def test_a_second_reading_removes_nothing_and_the_first_says_that_its_source_changed(self):
        [first] = self.stated(self.meeting, PILOT, whole=True)
        self.now += 60
        self.transcript(self.meeting["id"], SAID[3:])
        self.stated(self.meeting, CREW, whole=True)
        self.assertEqual([(one["text"], one["source_now"])
                          for one in self.store.statements.every("acme")],
                         [(CREW["text"], "same"), (PILOT["text"], "changed")])
        self.transcript(self.meeting["id"], SAID)
        self.assertEqual(list(self.quoted(self.meeting, PILOT)[0].items())[0][0], "there")
        self.assertEqual(self.store.statements.one("acme", first["id"])["quote"], first["quote"])

    def test_a_statement_whose_source_changed_or_went_says_so_and_keeps_its_quote(self):
        note = self.document()
        self.of_document(note, LATE)
        late = "No delivery after 16:00 on Fridays"
        self.assertEqual(self.now_given(), [("same", late, "Yards")])
        self.document(title="The yards", id=note["id"])
        self.assertEqual(self.now_given(), [("same", late, "The yards")], "its words are the same")
        self.document(TEXT + " So it is.", id=note["id"])
        self.assertEqual(self.now_given(), [("changed", late, "Yards")])
        self.store.notes.remove("acme", note["id"])
        self.assertEqual(self.now_given(), [("gone", late, None)])

    def test_a_meeting_says_the_same_of_its_transcript(self):
        [one] = self.stated(self.meeting, PILOT)
        for change, now in (("state = 'waiting'", "changed"), ("open = 1", "changed"),
                            ("state = 'ready', open = 0", "same")):
            with self.store.transaction() as db:
                db.execute(f"UPDATE meetings SET {change}")
            self.assertEqual(self.now_given(), [(now, one["quote"], None)], change)
        with self.store.transaction() as db:
            db.execute("DELETE FROM meetings")
        gone = self.store.statements.one("acme", one["id"])
        self.assertEqual((gone["source_now"], gone["meeting"], gone["began"], gone["quote"]),
                         ("gone", self.meeting["id"], None, one["quote"]))

    def test_a_list_asks_once_for_the_words_of_a_meeting_and_the_next_list_asks_again(self):
        """A meeting can have many statements, and its wording is worked out from the records."""
        other = self.met(T0 + 20 * P)
        self.stated(self.meeting, PILOT, CREW, SIGNS)
        self.stated(other, PILOT, CREW)
        for said, now in ((SAID, ["same"] * 5), (SAID[1:], ["changed"] * 2 + ["same"] * 3)):
            self.transcript(other["id"], said)
            with mock.patch.object(transcribe, "wording", side_effect=transcribe.wording) as asked:
                self.assertEqual([one[0] for one in self.now_given()], now)
            self.assertEqual(asked.call_count, 2)

    def test_a_meeting_that_got_another_identifier_is_found_by_its_computer_and_moment(self):
        self.met(client=self.paired("tower"))
        [one] = self.stated(self.meeting, PILOT)
        with self.store.transaction() as db:
            db.execute("UPDATE meetings SET id = '20260314T1025-9f3a', start = start + ? "
                       "WHERE id = ?", (P, self.meeting["id"]))
        now = self.store.statements.one("acme", one["id"])
        self.assertEqual((now["meeting"], now["began"], now["source_now"], now["client"]),
                         ("20260314T1025-9f3a", self.meeting["start"] + SAID[1][0], "changed",
                          self.client.id))
        for start, end, held in ((one["at"], one["at"] + 1, True), (0, one["at"], False)):
            with self.store.transaction() as db:
                db.execute('UPDATE meetings SET start = ?, "end" = ? WHERE client = ?',
                           (start, end, self.client.id))
            now = self.store.statements.one("acme", one["id"])
            self.assertEqual((now["began"], now["source_now"]),
                             (start, "changed") if held else (None, "gone"))

    def test_the_newest_come_first_and_those_of_one_moment_in_a_fixed_order(self):
        self.stated(self.meeting, CREW, PILOT, {**PILOT, "kind": "fact"})
        self.write(writer="chat", day="2026-03-15", statements=[OWN])
        given = self.store.statements.every("acme")
        self.assertEqual([one["text"] for one in given],
                         [OWN["text"], CREW["text"], PILOT["text"], PILOT["text"]])
        self.assertGreater(given[2]["id"], given[3]["id"])
        with self.store.transaction() as db:
            db.execute("UPDATE statements SET withdrawn = 7.0 WHERE id = ?", (given[1]["id"],))
        given[1]["withdrawn"] = 7.0
        self.assertEqual(self.store.statements.every("acme"), [given[0], *given[2:]])
        self.assertEqual(self.store.statements.every("acme", withdrawn=True), given)


class TheRecordsForm(unittest.TestCase):
    """The tables come with a step of the records' form, and with them a column of the deletions."""

    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def layout(self, path) -> list[tuple]:
        """The tables that the step is about: their columns, the columns of their indexes, and what
        stands at them in a trigger."""
        with sqlite3.connect(path) as raw:
            found = [(table, raw.execute(f"PRAGMA table_info({table})").fetchall(),
                      sorted((name, raw.execute(f"PRAGMA index_info({name})").fetchall())
                             for _, name, *_ in raw.execute(f"PRAGMA index_list({table})")),
                      raw.execute("SELECT name, sql FROM sqlite_master WHERE type = 'trigger' "
                                  "AND tbl_name = ?", (table,)).fetchall())
                     for table in ("deletions", "statements", "statement_changes",
                                   "statement_readings")]
        raw.close()
        return found

    def of_form(self, number: int, entry: bool = False):
        """A file as a JobOS whose records had this number left it, with a deletion in it."""
        path = self.path / f"form-{number}.db"
        raw = sqlite3.connect(path)
        raw.executescript(SCHEMA_1 if number == 1 else SCHEMA_2)
        for step in range(3, number + 1):
            for statement in store_module._STEPS[step]:
                raw.execute(statement)
        if entry:
            raw.execute(store_module._STEPS[8][0])
            raw.execute("INSERT INTO jobs VALUES ('acme', 'Acme Ltd', 100.0)")
            raw.execute("INSERT INTO deletions VALUES (1, 'acme', NULL, 1, 2, 0, '[]', NULL, NULL, "
                        "3.0, 'done', '{}', 0, 0, 0, 0, 4.0)")
        raw.execute("UPDATE meta SET value = ? WHERE key = 'schema'", (str(number),))
        raw.commit()
        raw.close()
        return path

    def test_a_file_of_each_earlier_form_gets_the_tables_of_a_new_one(self):
        new = self.path / "new.db"
        Store(new).close()
        wanted = self.layout(new)
        self.assertEqual([len(columns) for _, columns, *_ in wanted], [21, 22, 7, 7])
        self.assertEqual([[name for name, _ in triggers] for *_, triggers in wanted],
                         [["deletions_name_statements", "deletions_name_work",
                           "deletions_name_replies", "deletions_take_bot_words"], [], [], []])
        for number in range(1, store_module.SCHEMA):
            with self.subTest(form=number):
                path = self.of_form(number)
                Store(path).close()
                self.assertEqual(self.layout(path), wanted)

    def test_a_deletion_from_before_the_step_does_not_say_how_many_statements_went(self):
        store = Store(self.of_form(6, entry=True))
        self.addCleanup(store.close)
        self.assertEqual([(one["number"], one["statements"]) for one in store.deletions("acme")],
                         [(1, None)])


if __name__ == "__main__":
    unittest.main()
