"""An agent asks by application: `application` of `jobos_activity` and `jobos_search`, what the two
say of a time without a log of the windows, and an answer of a server that knows no applications.
What the model reads of a time that was left out stands in the descriptions of the tools."""

import json
import unittest

from jobos.hermes_plugin import schemas, words
from tests.front_case import MAIL, OUT, SHEET, Log
from tests.test_hermes_plugin import local
from tests.test_hermes_plugin_answers import CLIENTS, LAPTOP, TOWER, BothWays
from tests.test_hermes_plugin_words import (BesideTheServer, Noting, T, clock_on_utc,
                                            needs_a_clock_of_its_own)
from tests.test_hermes_plugin_words_activity import ACTIVITY, told
from tests.test_hermes_plugin_words_note import HOUR, computer
from tests.test_hermes_plugin_words_search import SEARCH, found, place
from tests.text_search_case import P, T0

OLDER = ("This JobOS server is older than the plugin and cannot tell applications apart. Without "
         "`application` it answers for all of them.")
TOOLS = (("jobos_activity", "activity", {}), ("jobos_search", "search", {"words": "qf"}))


class Narrowed(Noting, BothWays):
    """Beside a stand-in for the server that has the computers `laptop` and `tower`."""

    def setUp(self):
        super().setUp()
        self.now = T + 24 * HOUR
        self.answers |= {CLIENTS: (200, {"clients": [LAPTOP, TOWER]}), ACTIVITY: told(),
                         SEARCH: found(place())}

    def answering(self, *computers, application="calc"):
        """Have the server answer as one that knows applications."""
        for path, answer in ((ACTIVITY, told(computers=computers or (computer(),))),
                             (SEARCH, found(place(), computers=computers or (computer(),)))):
            self.answers[path] = 200, answer[1] | {"application": application}

    def test_the_server_is_asked_for_the_part_of_a_name(self):
        self.answering()
        for tool, what, args in TOOLS:
            for application, asked in (("calc", ["calc"]), (" Libre Office ", ["Libre Office"]),
                                       (["Libre", "Office"], ["Libre Office"]),
                                       (7, ["7"]), ("", None), (" ", None), (None, None)):
                with self.subTest(tool=tool, application=application):
                    del self.queries[:]
                    self.by_the_plugin(tool, args | {"application": application})
                    [query] = self.asked(what)
                    self.assertEqual(query.get("app"), asked)

    def test_the_answer_says_what_it_is_narrowed_to(self):
        without = [self.by_the_plugin(tool, args) for tool, _, args in TOOLS]
        self.answering()
        for (tool, _, args), before in zip(TOOLS, without):
            with self.subTest(tool=tool):
                self.assertNotIn("application", before)
                by_the_plugin, by_mcp, marked = self.ask(tool, args | {"application": "calc"})
                self.assertEqual(by_the_plugin, before | {"application": "calc"})
                self.assertEqual((by_mcp, marked), (by_the_plugin, False))

    def test_the_tool_does_not_pass_off_an_answer_of_an_older_server_as_narrowed(self):
        """It is not a failure either: the same question without the application has an answer."""
        for tool, _, args in TOOLS:
            with self.subTest(tool=tool):
                answers = self.ask(tool, args | {"application": "calc"})
                self.assertEqual(answers, ({"error": OLDER}, {"error": OLDER}, False))
                self.assertNotIn("error", self.by_the_plugin(tool, args))

    def test_the_note_says_of_which_times_no_window_is_noted(self):
        self.answering(computer(unnoted=[]), computer("c_2", unnoted=[[T0, T0 + 600]]))
        for tool, _, args in TOOLS:
            with self.subTest(tool=tool):
                said = self.by_the_plugin(tool, args | {"application": "calc"})["note"]
                self.assertEqual(said.split("\n")[0],
                                 "Nothing is noted of the windows of 'tower' for these times, so "
                                 "nothing of them is in this answer: "
                                 f"{local(T0)} to {local(T0 + 600)}.")
                self.assertNotIn("'laptop'", said)

    def test_a_stretch_in_which_the_clock_was_changed_has_the_times_of_all_its_parts(self):
        parts = [{"engine": None, "sentence": None, "computers": [computer(unnoted=unnoted)]}
                 for unnoted in ([[T0, T0 + 600]], [[T0 + 600, T0 + 900], [T0 + 1800, T0 + 1900]])]
        [one] = words._in_one(parts)["computers"]
        self.assertEqual(one["unnoted"], [[T0, T0 + 900], [T0 + 1800, T0 + 1900]])
        self.assertNotIn("unnoted", words._in_one([
            {**part, "computers": [computer()]} for part in parts])["computers"][0])


@needs_a_clock_of_its_own
class BesideTheRecords(Log, BesideTheServer):
    """The two tools beside the real server: what was done in the spreadsheet."""

    began = T0

    def setUp(self):
        super().setUp()
        self.client, self.now = self.studio, T0 + HOUR
        self.shown(T0, (0, ["Suppliers", "North 214"]), (60, []),
                   (81, ["Inbox", "North 214 again"]), ended=T0 + P)

    def test_what_was_done_in_the_spreadsheet_is_one_question(self):
        self.noted((0, SHEET), (60, OUT), (81, MAIL), end=P)
        with clock_on_utc():
            answer = self.tool("jobos_activity", application="calc")
            places = self.tool("jobos_search", words="north", application="calc")["places"]
            everywhere = self.tool("jobos_search", words="north")["places"]
        self.assertEqual((answer["application"], answer["text"].split("\n")), ("calc", [
            "In front: LibreOffice Calc 1 min, left out 21 s",
            "14:00:00 to 14:01:00  LibreOffice Calc: north-shelves-count.ods", "  = Suppliers",
            "  = North 214", "14:01:00 to 14:01:21  (left out)",
            "14:05:00 to 15:00:00  (no recording of the screen)"]))
        self.assertEqual([one["from"] for one in places], ["2026-03-14T14:00:00"])
        self.assertEqual([one["title"] for one in everywhere], [
            "Mail: Inbox - user@example.com", "LibreOffice Calc: north-shelves-count.ods"])

    def test_no_answer_tells_the_model_what_to_do_with_a_time_that_was_left_out(self):
        """What a tool gives is no instruction to a model, and one that is told to take it so does
        not follow a request in an answer. That request stands in the description."""
        self.noted((0, SHEET), (60, OUT), (81, MAIL), end=P)
        for args in ({}, {"application": "calc"}):
            answer = json.dumps(self.tool("jobos_activity", **args))
            self.assertIn("(left out)", answer)
            self.assertNotIn("guess", answer)
        self.shown(T0 + P, (0, ["KeePassXC | Notes", "A line of the notes"]), ended=T0 + 2 * P)
        self.noted((P, OUT), end=2 * P)
        answer = self.tool("jobos_search", words="line")
        self.assertEqual([one["title"] for one in answer["places"]], ["(left out)"])
        self.assertNotIn("guess", json.dumps(answer))

    def test_without_a_log_the_note_says_that_no_window_is_noted(self):
        for tool, args in (("jobos_activity", {}), ("jobos_search", {"words": "north"})):
            answer = self.tool(tool, application="calc", **args)
            self.assertIn("Nothing is noted of the windows for these times, so nothing of them is "
                          f"in this answer: {local(T0)} to {local(T0 + P)}.", answer["note"])
            self.assertNotIn("windows", self.tool(tool, **args)["note"])


class WhatTheModelReads(unittest.TestCase):
    def test_it_is_told_not_to_guess_what_was_left_out(self):
        self.assertIn("Times marked `left out` are ones in which the person had something open "
                      "that JobOS does not record. Do not guess what it was.",
                      schemas.ACTIVITY["description"])
        self.assertIn("a `title` is that of the window in front, behind the name of its "
                      "application, and `(left out)` where the person had something open that "
                      "JobOS does not record. Do not guess what it was.",
                      schemas.SEARCH["description"])

    def test_both_tools_say_the_same_of_an_application(self):
        said = [schema["parameters"]["properties"]["application"]
                for schema in (schemas.ACTIVITY, schemas.SEARCH)]
        self.assertEqual(said[0], said[1])
        self.assertIn("Only the times at which this application was in front, by a part of its "
                      "name", said[0]["description"])

    def test_it_is_told_where_a_name_stands_that_it_can_give(self):
        self.assertIn("the text begins with the applications that were in front and for how long",
                      schemas.ACTIVITY["description"])


if __name__ == "__main__":
    unittest.main()
