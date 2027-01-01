"""`jobos_add_statements`: an agent writes down what was decided, promised and left open. The tool
is called the way Hermes calls it, beside the server itself."""

import calendar
import json
import unittest
from unittest import mock

from jobos.hermes_plugin import schemas, statements, tools
from jobos.server import statements as kept
from tests.statements_case import CREW, NEVER, P, PILOT, SIGNS
from tests.statements_plugin_case import UTC, Case
from tests.test_hermes_plugin_evening_screens import Execution
from tests.test_hermes_plugin_memory import Memory
from tests.test_statements_plugin import OLDER

UNREAD = "What was added is unread until the person accepts it."
AGAIN = "Give a refused one again with the words as they stand there, or leave it out."
OTHERS = "The others are written, and need no second look."


class Adding(Case):
    def setUp(self):
        super().setUp()
        self.meeting = self.met()

    def read(self, chat="s1"):
        text = self.call("jobos_transcript", chat, meeting=self.meeting["id"])["text"]
        self.asked()
        return text

    def add(self, *given, chat="s1", **args):
        """What the tool answers that is given these statements of the meeting."""
        return self.call("jobos_add_statements", chat, **{
            "meeting": self.meeting["id"], "statements": list(given)} | args)

    def one(self, identifier):
        return self.store.statements.one("acme", identifier)


class FromAMeeting(Adding):
    def test_what_was_read_is_written_and_the_answer_is_short(self):
        self.read()
        answer = self.add(PILOT, SIGNS, CREW)
        self.assertEqual(answer, {"job": "acme", "added": 3, "answers": mock.ANY, "note": UNREAD})
        self.assertEqual(
            [[self.one(each)[key] for key in ("kind", "text", "standing", "writer", "side")]
             for each in answer["answers"]],
            [[given["kind"], given["text"], "unread", "chat", side]
             for given, side in ((PILOT, "me"), (SIGNS, "them"), (CREW, "me"))])
        self.assertEqual(self.asked(), [("POST", "statements", {
            "writer": "chat", "meeting": self.meeting["id"], "statements": [PILOT, SIGNS, CREW],
            "wording": self.its_wording(self.meeting)})])
        # Another chat finds them, under the sentence that nobody has checked them.
        found = self.call("jobos_recall", "s2", words="pilot")["unread"]["statements"]
        self.assertEqual([each["id"] for each in found], answer["answers"][:1])

    def test_a_refused_one_costs_the_others_nothing(self):
        self.read()
        answer = self.add(PILOT, NEVER, CREW)
        first, refused, third = answer["answers"]
        self.assertEqual([self.one(each)["text"] for each in (first, third)],
                         [PILOT["text"], CREW["text"]])
        self.assertEqual((refused["number"], answer["added"]), (2, 2))
        self.assertIn(f"this quote does not stand in the meeting {self.meeting['id']}",
                      refused["refused"])
        self.assertEqual(answer["note"], f"{UNREAD} {AGAIN} {OTHERS}")
        # Where every one is refused, none is said to be written.
        answer = self.add(NEVER)
        self.assertEqual((answer["added"], answer["note"]), (0, AGAIN))

    def test_one_that_is_there_already_is_named_and_not_counted(self):
        self.read()
        [first] = self.add(PILOT)["answers"]
        self.assertEqual(self.add(PILOT), {"job": "acme", "added": 0, "answers": [first],
                                           "note": "1 was there already."})
        answer = self.add(PILOT, SIGNS, NEVER)
        self.assertEqual((answer["answers"][0], answer["added"], answer["note"]),
                         (first, 1, f"{UNREAD} 1 was there already. {AGAIN} {OTHERS}"))
        self.assertEqual(self.add(PILOT, SIGNS)["note"], "2 were there already.")
        self.assertEqual(self.add(PILOT, NEVER)["note"], f"1 was there already. {AGAIN} {OTHERS}")

    def test_a_meeting_that_this_chat_did_not_read_asks_the_server_nothing(self):
        self.read("s2")
        with mock.patch.object(statements, "server_of", side_effect=AssertionError("asked")):
            self.assertEqual(self.add(PILOT), {
                "error": "Read the meeting first with jobos_transcript: a quote is held against "
                         "what was read in this chat."})
        self.assertEqual(self.add(PILOT, chat="s2")["added"], 1)

    def test_words_that_are_others_since_have_to_be_read_again(self):
        self.read()
        self.transcript(self.meeting["id"], [(701, 4, "me", "The pilot is off.")])
        answer = self.add(PILOT)
        self.assertEqual((answer["code"], "failed" in answer), ("other_words", False))
        self.assertIn("was made again since it was read. Read it again", answer["error"])
        self.read()
        self.assertEqual(self.add(PILOT | {"quote": "the pilot is off"})["added"], 1)

    def test_a_meeting_that_was_read_whole_counts_as_read_also_with_nothing_in_it(self):
        self.read()
        self.assertEqual(self.add(whole=True), {
            "job": "acme", "added": 0, "answers": [],
            "note": "The meeting counts as read, and nothing was written."})
        self.assertEqual(len(self.rows("statement_readings")), 1)
        # Without the word for it an empty list is refused, in the words of the server.
        refused = self.add()
        self.assertEqual((refused["code"], "failed" in refused), ("bad_statement", False))
        self.assertIn("a request writes 1 to 20 statements", refused["error"])

    def test_who_writes_is_told_to_the_server_which_takes_nothing_of_an_unwatched_run(self):
        self.read()
        self.context.run = Execution("jobos-evening")
        refused = self.add(PILOT)
        self.assertEqual((refused["code"], "failed" in refused), ("reading_off", False))
        self.store.job_settings.change("acme", {"read_meetings": True}, "command")
        [identifier] = self.add(PILOT)["answers"]
        self.assertEqual(self.one(identifier)["writer"], "pass")
        # Such a no is no failure, which an agent counts against all of the tools together.
        for run in (Execution("another job"), RuntimeError("a fault")):
            with self.subTest(run=run):
                self.context.run = run
                refused = self.add(SIGNS)
                self.assertEqual((refused["code"], "failed" in refused), ("unattended", False))
                self.assertIn("so nothing was written", refused["error"])
        self.assertEqual(len(self.rows()), 1)
        with mock.patch.object(tools.Server, "to_job",
                               side_effect=tools.Failed("it failed", code="server")):
            self.assertIs(self.add(SIGNS)["failed"], True)


class Times(Adding):
    """`at` says which place is meant, as a line of the transcript begins."""

    TWICE = [(701, 4, "me", "We start on Monday morning."), (760, 4, "them", "Do we?"),
             (820, 4, "me", "We start on Monday morning."),
             (880, 4, "them", "We start on Monday morning.")]
    MONDAY = {"kind": "decision", "text": "Work starts on Monday.",
              "quote": "we start on Monday morning"}

    def said_at(self, answer):
        """How many seconds after its beginning each of the written statements was said."""
        return [round(self.one(each)["at"] - self.meeting["start"]) for each in answer["answers"]]

    def test_the_time_and_the_side_of_a_line_say_which_place_is_meant(self):
        self.transcript(self.meeting["id"], self.TWICE)
        text = self.read()
        for at, second in (("10:36:41", 701), ("10:36:41 me", 701), (" 10:38:40  me: ", 820),
                           ("10:39:40 them", 880), ("10:36:41 them", 880)):
            with self.subTest(at=at):
                self.assertEqual(self.said_at(self.add(self.MONDAY | {"at": at})), [second])
        self.assertIn("10:38:40 me: We start on Monday morning.", text)

    def test_a_time_is_read_by_the_clock_by_which_the_transcript_was_given(self):
        self.transcript(self.meeting["id"], self.TWICE)
        self.store.job_settings.change("acme", {"zone": "Asia/Tokyo"}, "command")
        self.assertIn("19:38:40 me: ", self.read())
        self.store.job_settings.change("acme", {"zone": "UTC"}, "command")
        self.assertEqual(self.said_at(self.add(self.MONDAY | {"at": "19:38:40 me"})), [820])
        self.assertEqual([path for _, path, _ in self.asked()], ["statements"])

    def test_a_time_that_comes_twice_is_taken_as_the_transcript_writes_it(self):
        """With its offset behind it, in a meeting that goes on while the clock is put back."""
        night = calendar.timegm((2026, 10, 24, 22, 30, 0))
        self.now, words = night + 12 * 3600, "We start on Monday morning."
        self.meeting = self.met(night, "q" * 20 + "L" * 16 + "q" * 20, said=[
            (600, 4, "me", words), (4200, 4, "me", words)])
        self.store.job_settings.change("acme", {"zone": "Europe/Lisbon"}, "command")
        begins = [line.partition(": ")[0] for line in self.read().splitlines()]
        self.assertEqual(begins, ["01:15:00 +01:00 me", "01:15:00 +00:00 me"])
        answer = self.add(*(self.MONDAY | {"at": at} for at in (*begins, "01:15:00 me")))
        self.assertIn("01:15:00 comes twice on 2026-10-25 by acme's clock: write ",
                      answer["answers"].pop()["refused"])
        self.assertEqual(self.said_at(answer), [600, 4200])
        # And it is told in the same way, the newest first.
        self.assertEqual([(one["from"], one["source"].partition(" at ")[2]) for one in
                          self.call("jobos_recall")["unread"]["statements"]],
                         [(f"2026-10-25 01:15 {offset}", f"01:15:00 {offset}, from the microphone")
                          for offset in ("+00:00", "+01:00")])

    def test_a_line_behind_the_end_of_the_meeting_can_be_named(self):
        self.hear(self.recordings(self.meeting)[-1],
                  [(P + 1, 1, "me", "We start on Monday morning.")], P + 3)
        line = self.read().splitlines()[-1]
        self.assertEqual(self.add(self.MONDAY | {"at": line.partition(": ")[0]})["added"], 1)

    def test_a_time_that_is_none_within_the_meeting_refuses_that_one_alone(self):
        self.read()
        answer = self.add(PILOT | {"at": "12:00:00 me"}, SIGNS, CREW | {"at": "me"})
        first, written, third = answer["answers"]
        self.assertEqual((first["number"], third["number"], answer["added"]), (1, 3, 1))
        self.assertRegex(first["refused"], r"^12:00:00 is not between 2026-03-14T10:25:00 and "
                                           r"2026-03-14T1\d:\d\d:\d\d by acme's clock$")
        self.assertIn("is not a time like 10:26:41", third["refused"])
        self.assertEqual(self.one(written)["text"], SIGNS["text"])
        [(_, _, body)] = self.asked()
        self.assertEqual(body["statements"], [SIGNS])

    def test_where_every_time_is_wrong_nothing_is_sent_and_the_meeting_is_not_read(self):
        self.read()
        answer = self.add(PILOT | {"at": "12:00:00"}, whole=True)
        self.assertEqual((answer["added"], len(answer["answers"]), answer["note"]), (0, 1, AGAIN))
        self.assertEqual((self.asked(), self.rows("statement_readings")), ([], []))


class FromElsewhere(Adding):
    TEXT = "No delivery is taken after four on Fridays."
    LATE = {"kind": "constraint", "text": "Nothing is taken after 16:00 on Fridays.",
            "quote": "no delivery is taken after four"}

    def elsewhere(self, *given, chat="s1", **source):
        return self.call("jobos_add_statements", chat, statements=list(given), **source)

    def test_a_document_that_this_chat_read_can_be_quoted(self):
        document = self.document(self.TEXT)
        self.call("jobos_recall", "s2", id=document)
        self.assertEqual(self.elsewhere(self.LATE, document=document), {
            "error": "Read the document first with jobos_recall: a quote is held against what was "
                     "read in this chat."})
        self.asked()
        [identifier] = self.elsewhere(self.LATE, chat="s2", document=f" {document} ")["answers"]
        self.assertEqual((self.one(identifier)["document"], self.one(identifier)["standing"]),
                         (document, "unread"))
        [(_, _, body)] = self.asked()
        self.assertEqual((body["document"], body["wording"]),
                         (document, kept.wording_of(self.TEXT)))
        # A time means nothing there, and the server says so of that one alone.
        [refused] = self.elsewhere(self.LATE | {"at": "10:26:41"}, chat="s2",
                                   document=document)["answers"]
        self.assertIn("at is a moment within the meeting", refused["refused"])

    def test_what_the_person_says_holds_from_the_day_that_is_named(self):
        said = {"kind": "fact", "text": "The yard is closed in May."}
        for day, holds in (("today", "2026-03-14"), (" Today", "2026-03-14"),
                           ("2026-02-01", "2026-02-01")):
            with self.subTest(day=day):
                answer = self.elsewhere(said, day=day)
                [identifier] = answer["answers"]
                self.assertEqual((answer["day"], answer["clock"], self.one(identifier)["day"]),
                                 (holds, UTC, holds))
        self.assertEqual(self.asked()[0], ("POST", "statements", {
            "writer": "chat", "day": "2026-03-14", "statements": [said]}))
        self.assertEqual(self.elsewhere(said, day="soon"), {
            "error": "`day` is 'soon', which is not a day like 2026-03-14."})
        [refused] = self.elsewhere(said | {"quote": "closed in May it is"}, day="today")["answers"]
        self.assertIn("a statement for a day has no quote", refused["refused"])

    def test_today_is_the_day_of_the_jobs_clock(self):
        self.store.job_settings.change("acme", {"zone": "Asia/Tokyo"}, "command")
        self.assertEqual(self.elsewhere({"kind": "fact", "text": "It rains."}, day="today")["day"],
                         "2026-03-15")

    def test_a_call_has_one_source(self):
        said = {"kind": "fact", "text": "It rains."}
        for source in ({}, {"meeting": "", "day": None}, {"meeting": "m", "day": "today"},
                       {"meeting": "m", "document": "n"}):
            with self.subTest(source=source):
                self.assertEqual(self.elsewhere(said, **source), {
                    "error": "One call has one source: give `meeting`, `document` or `day`, and "
                             "one of them alone."})
        self.assertEqual(self.asked(), [])

    def test_what_a_model_leaves_empty_is_left_out(self):
        self.assertEqual(self.elsewhere(
            {"kind": "fact", "text": "It rains.", "whose": "", "quote": "", "at": None},
            meeting="", document="", day="today", whole=False)["added"], 1)
        self.assertEqual(self.asked()[0][2]["statements"], [{"kind": "fact", "text": "It rains."}])

    def test_a_list_of_statements_is_needed(self):
        for given in (None, "a text", {"kind": "fact", "text": "It rains."}):
            with self.subTest(given=given):
                self.assertEqual(self.call("jobos_add_statements", day="today", statements=given), {
                    "error": "`statements` is a list of 0 to 20 objects, each with `kind` and "
                             "`text`."})
        # One of the list that is no object is refused by the server, and the others are not.
        answer = self.elsewhere("a text", {"kind": "fact", "text": "It rains."}, day="today")
        self.assertEqual((answer["added"], answer["answers"][0]), (1, {
            "number": 1, "refused": "a statement is an object with kind and text"}))


class OlderServer(Memory):
    """A server from before there were statements."""

    def test_the_tool_says_what_the_person_does(self):
        meeting = self.kept.meeting()
        self.call("jobos_transcript", meeting=meeting)
        for source in ({"meeting": meeting}, {"day": "today"}):
            with self.subTest(source=source):
                self.assertEqual(self.call("jobos_add_statements", statements=[PILOT], **source),
                                 {"error": OLDER})


class WhatAModelReads(unittest.TestCase):
    TOLD = schemas.ADD_STATEMENTS["parameters"]

    def test_the_description_is_whole(self):
        said = schemas.ADD_STATEMENTS["description"]
        for sentence in (
                "Each is one sentence that can be read by itself. One call has one source.",
                "The server looks the quote up, and refuses a statement whose quote is not there.",
                "For what the person tells you in this chat give `day` and no quote, and only when "
                "they ask you to keep it. What you write is `unread` until the person accepts it.",
                "This tool only adds: the person accepts, corrects and withdraws statements on the "
                "JobOS page or with `jobos server statement`."):
            self.assertIn(sentence, said)

    def test_the_arguments_are_those_that_the_server_takes(self):
        self.assertEqual(list(self.TOLD["properties"]),
                         ["meeting", "document", "day", "whole", "statements"])
        self.assertEqual(self.TOLD["required"], ["statements"])
        each = self.TOLD["properties"]["statements"]["items"]
        self.assertEqual(list(each["properties"]), ["kind", "text", "whose", "quote", "at"])
        self.assertEqual(each["required"], ["kind", "text"])
        self.assertEqual(each["properties"]["kind"]["enum"], list(kept.KINDS))
        self.assertIn(f"at most {kept.TEXT_LIMIT} characters",
                      each["properties"]["text"]["description"])
        self.assertIn(f"0 to {kept.AT_ONCE} ", self.TOLD["properties"]["statements"]["description"])


class WhatAModelReadsOverMCP(unittest.TestCase):
    """The server takes statements of a meeting from there, and of nothing else
    (`tests/test_statements_store.py`)."""

    [TOOL] = schemas.OVER_MCP

    def test_it_is_asked_for_a_meeting_alone(self):
        told, whole = self.TOOL["parameters"], schemas.ADD_STATEMENTS["parameters"]
        self.assertEqual(self.TOOL["name"], schemas.ADD_STATEMENTS["name"])
        self.assertEqual(list(told["properties"]), ["meeting", "whole", "statements"])
        self.assertEqual(told["required"], ["meeting", "statements"])
        for name in ("meeting", "whole"):
            self.assertEqual(told["properties"][name], whole["properties"][name])
        each, of_any = (one["properties"]["statements"]["items"] for one in (told, whole))
        self.assertEqual(list(each["properties"]), list(of_any["properties"]))
        self.assertEqual([name for name, what in each["properties"].items()
                          if what != of_any["properties"][name]], ["quote"])
        self.assertEqual(each["required"], of_any["required"])

    def test_nothing_in_it_speaks_of_another_source(self):
        said = json.dumps(self.TOOL)
        for other in ("document", "`day`", "jobos_recall"):
            self.assertNotIn(other, said)

    def test_it_says_where_the_rest_goes(self):
        said = self.TOOL["description"]
        for sentence in (
                "Each is one sentence that can be read by itself. One call is for one meeting.",
                "Give each statement a `quote`: an unbroken passage of the meeting, word for word "
                "as jobos_transcript gave it in this chat.",
                "What the person tells you in this chat and asks you to keep is a note of the kind "
                "`fact`, and jobos_remember writes it. What you write is `unread` until the person "
                "accepts it."):
            self.assertIn(sentence, said)
        self.assertTrue(said.endswith(schemas.ADD_STATEMENTS["description"][-160:]))


if __name__ == "__main__":
    unittest.main()
