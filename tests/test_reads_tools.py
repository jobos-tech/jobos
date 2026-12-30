"""The name under which an agent's tools ask the server, and what the server then tells the person
that this agent has read. The tools are those of the plugin as Hermes calls them, and those of the
program `jobos mcp JOB`, beside the real server."""

import functools
import http.client
import json
import time
import unittest
from unittest import mock

from jobos import files, hermes
from jobos.hermes_plugin import tools
from jobos.server import app, clock, reads, run
from tests import text_search_case
from tests.care_records_case import P
from tests.said_case import Meetings
from tests.test_fast_words_transcript import BEGAN
from tests.test_hermes_plugin import EVERY_TOOL, Wire, Wired, local
from tests.test_mcp_frame import opening
from tests.test_mcp_modern import META
from tests.test_mcp_tools import Served, registered
from tests.test_so_far_agent import SoFar

CLIENT = "io.modelcontextprotocol/clientInfo"
MONDAY = (5, "me", "We start on Monday.")


class Case(Meetings, Served):
    """The server with the job `acme`, which was recorded in the last hours."""

    recorded, shown = text_search_case.Case.recorded, text_search_case.Case.shown

    def setUp(self):
        self.answered, handle = [], app.Handler._handle

        def handles(request, method):
            self.answered.append(request)
            try:
                handle(request, method)
            finally:
                self.answered.remove(request)

        for patch in (
                # The server writes its lines at once, and not within a second.
                mock.patch.object(reads, "start", functools.partial(reads.start, soon=0.01)),
                mock.patch.object(app.Handler, "_handle", handles)):
            patch.start()
            self.addCleanup(patch.stop)
        super().setUp()
        self.studio, self.texts = self.laptop, self.store.screen_text

    @property
    def data(self):
        return self.dirs.data

    def by_hermes(self, name, **args):
        """What a tool answers that Hermes calls."""
        return json.loads(registered(hermes.settings(self.dirs, "acme"))[name][2](args))

    def lines(self):
        """The agent and the word of each line that the server wrote since this was last asked. A
        search that is asked for here is written after them all, and is not among them. The server
        notes what it gave once its answer has gone, so nothing is asked for before it is at no
        request any more."""
        until = time.monotonic() + 30
        while self.answered and time.monotonic() < until:
            time.sleep(0.001)
        running = files.read_json(self.dirs.state / "server.json")
        connection = http.client.HTTPConnection(running["host"], running["port"], timeout=30)
        self.addCleanup(connection.close)
        connection.request("GET", "/v1/owner/jobs/acme/search?words=yard", headers={
            "Authorization": f"Bearer {run.owner_token(self.dirs)}", "X-JobOS-Agent": "last"})
        self.assertEqual(connection.getresponse().status, 200)
        last, until = ("last", "search"), time.monotonic() + 30
        while time.monotonic() < until:
            found = [tuple(row) for row in self.store._all(
                "SELECT agent, what FROM reads ORDER BY number", ())]
            if found[-1:] == [last]:
                self.store.reads.clear("acme", "command")
                return found[:-1]
            time.sleep(0.01)
        self.fail("the server wrote nothing down")


class ByHermes(Case):
    def test_each_look_is_told_to_the_person(self):
        self.shown(self.t0, (0, "Intake ledger"), ended=self.t0 + 600)
        meeting = self.meeting(self.t0, MONDAY, lasts=600)
        note = self.store.notes.write("acme", {"kind": "fact", "title": "Yards",
                                               "text": "Two of them."})[0]["id"]
        # The last hours can be those of yesterday.
        for name, args in (("jobos_timeline", {"days": 2}),
                           ("jobos_activity", {"from": local(self.t0)}),
                           ("jobos_search", {"words": "ledger"}), ("jobos_meetings", {"days": 2}),
                           ("jobos_transcript", {"meeting": meeting}),
                           ("jobos_said", {"words": "Monday"}), ("jobos_recall", {"id": note})):
            with self.subTest(tool=name):
                self.assertNotIn("error", self.by_hermes(name, **args))
        self.assertEqual(self.lines(), [("Hermes", what) for what in (
            "recorded", "words", "search", "meetings", "said", "search_said", "notes")])

    def test_what_a_tool_looks_up_for_itself_is_no_reading(self):
        meeting = self.meeting(self.t0, MONDAY, lasts=600)
        self.by_hermes("jobos_transcript", meeting=meeting)
        self.assertEqual(self.lines(), [("Hermes", "said")])
        self.assertIn("changed", self.by_hermes("jobos_remember", kind="meeting", meeting=meeting,
                                                title="The start", text="It is on Monday."))
        self.assertEqual(self.lines(), [])

    def test_a_search_in_the_meetings_is_one(self):
        """The tool looks for words by themselves as well, within the days of the question."""
        self.meeting(self.t0, MONDAY, (200, "them", "Monday it is."), lasts=600)
        for question, more in (("start Monday", {"start": 0, "Monday": 1}),
                               ("start Tuesday", {"start": 1, "Tuesday": 0})):
            with self.subTest(question=question):
                alone = self.by_hermes("jobos_said", words=question)["alone"]
                self.assertEqual({word: len(alone.get(word, ())) for word in more}, more)
                self.assertEqual(self.lines(), [("Hermes", "search_said")])

    def test_a_look_into_the_memory_is_one(self):
        """The tool asks twice: for the statements that were accepted, and for the unread ones."""
        def stated(text):
            [answer] = self.store.statements.write("acme", {
                "writer": "chat", "day": "2026-03-13", "statements": [
                    {"kind": "decision", "text": text}]}, self.data,
                clock.of(self.store, "acme"))["answers"]
            return answer["written"]["id"]

        first = stated("The yard opens at six.")
        for standing, change in (
                ("unread", lambda: None),
                ("accepted", lambda: self.store.statements.accept("acme", [first], "command")),
                ("of both", lambda: stated("The yard closes at ten."))):
            with self.subTest(statements=standing):
                change()
                self.by_hermes("jobos_recall", kind="decision")
                self.assertEqual(self.lines(), [("Hermes", "statements")])


class WhileAMeetingGoesOn(SoFar):
    def lines(self, number):
        """The lines that the server has, once there are this many. Each comes behind its answer."""
        until = time.monotonic() + 30
        while True:
            self.store.reads.write()
            found = [tuple(row) for row in self.store._all(
                "SELECT agent, what, first, last FROM reads ORDER BY number", ())]
            if len(found) >= number or time.monotonic() > until:
                return found
            time.sleep(0.01)

    def test_an_agent_that_is_given_its_words_so_far_has_read_them(self):
        """Up to the end of the sound that is there. In the records the meeting ends later."""
        self.heard_up_to(4)
        self.assertIs(self.call()["so_far"], True)
        said = ("Hermes", "said", BEGAN, BEGAN + 6 * P)
        self.assertEqual(self.lines(1), [said])
        self.assertIs(self.listed()["so_far"], True)
        [first, (*listed, _, _)] = self.lines(2)
        self.assertEqual((first, listed), (said, ["Hermes", "meetings"]))


class ByMcp(Case):
    def opened(self, client):
        """The program, once an agent opened the exchange with this `clientInfo`."""
        said = {key: value for key, value in opening("2025-11-25").items() if key != "clientInfo"}
        program = self.program()
        program.ask("initialize", said if client is None else said | {"clientInfo": client})
        return program

    def told(self, program, **more):
        """The lines of a search that an agent has the program do, with `more` in the request."""
        result = program.ask("tools/call", {"name": "jobos_search", "arguments": {
            "words": "yard"}, **more})["result"]
        self.assertFalse(result["isError"], result)
        return self.lines()

    def test_an_agent_has_the_title_and_else_the_name_of_its_opening(self):
        for client, name in (({"name": "claude-code", "title": "Claude Code"}, "Claude Code"),
                             ({"name": "codex-cli", "title": " "}, "codex-cli"),
                             ({"name": "codex-cli", "title": 7}, "codex-cli"),
                             ({"name": 7}, "an agent over MCP"), (7, "an agent over MCP"),
                             (None, "an agent over MCP")):
            with self.subTest(client=client):
                self.assertEqual(self.told(self.opened(client)), [(name, "search")])

    def test_an_agent_that_opens_the_exchange_again_has_the_name_of_the_last_opening(self):
        program = self.opened({"name": "first", "title": "The First"})
        program.ask("initialize", opening("2025-11-25") | {"clientInfo": {"name": "second"}})
        self.assertEqual(self.told(program), [("second", "search")])

    def test_a_request_of_2026_07_28_says_it_by_itself(self):
        program = self.opened({"name": "first"})
        meta = {key: value for key, value in META.items() if key != CLIENT}
        for more, name in (({"_meta": meta | {CLIENT: {"name": "second"}}}, "second"),
                           ({"_meta": meta | {CLIENT: "second"}}, "first"),
                           ({"_meta": meta}, "first"), ({"_meta": ["second"]}, "first"),
                           ({}, "first")):
            with self.subTest(more=more):
                self.assertEqual(self.told(program, **more), [(name, "search")])

    def test_a_long_name_and_half_a_character_keep_no_tool_from_its_answer(self):
        for name, kept in (("x" * 100_000, "x" * 60), ("a\ud800b", "a\ufffd\ufffd\ufffdb")):
            with self.subTest(kept=kept):
                self.assertEqual(self.told(self.opened({"name": name})), [(kept, "search")])


class Requests(Wired):
    """What the plugin sends, to a stand-in for the server."""

    class Heard(Wire):
        def __init__(self, answers):
            super().__init__(answers)
            self.named = []         # of every request with the token: the method, the path, the
                                    # agent, and whether the answer is handed on

        def request(self, method, target, body=None, headers=None):
            super().request(method, target, body, headers)
            if "Authorization" in (headers or {}):
                self.named.append((method, self.path, headers.get("X-JobOS-Agent"),
                                   headers.get("X-JobOS-Handed-On")))

    def setUp(self):
        super().setUp()
        self.wire = self.Heard(self.wire.answers)
        patch = mock.patch.object(tools.http.client, "HTTPConnection", self.wire)
        patch.start()
        self.addCleanup(patch.stop)

    def test_every_request_of_every_tool_names_the_agent(self):
        for name, args in EVERY_TOOL:
            with self.subTest(tool=name):
                before = len(self.wire.named)
                self.call(name, {}, **args)
                self.assertEqual({said for *_, said, _ in self.wire.named[before:]}, {"Hermes"})

    def test_a_look_that_is_not_handed_on_says_so(self):
        self.wire.answers |= {
            "/v1/owner/jobs/acme/meetings/m": (200, {"turns": [], "meeting": {
                "id": "m", "transcript": "ready", "input": "a" * 64}}),
            ("POST", "/v1/owner/jobs/acme/notes"): (201, {"replaced": False, "note": {
                "id": "n", "kind": "meeting", "title": "t", "changed": 5.0, "characters": 1,
                "meeting": "m"}})}
        args = {"kind": "meeting", "meeting": "m", "title": "t", "text": "x"}
        self.assertIn("was not read in this chat", self.call("jobos_remember", {}, **args)["error"])
        self.enterContext(mock.patch.dict(tools.READ))
        tools.now_read({}, "acme", "meeting", "m", tools.Reading(None, "a" * 64))
        self.assertNotIn("error", self.call("jobos_remember", {}, **args))
        self.assertEqual([said for said in self.wire.named if said[1].endswith(("/m", "/notes"))],
                         [("GET", "/v1/owner/jobs/acme/meetings/m", "Hermes", "no"),
                          ("POST", "/v1/owner/jobs/acme/notes", "Hermes", None)])


if __name__ == "__main__":
    unittest.main()
