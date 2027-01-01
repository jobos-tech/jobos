"""`jobos mcp JOB` for an agent of the revision 2026-07-28 of the Model Context Protocol, which
opens nothing: each request names its revision in its `_meta` and is answered by itself. What
is held here is in the text that modelcontextprotocol.io had on 26 December 2026, and so are
the examples. The program is the real one, started with pipes."""

import json
import unittest

from jobos import about, hermes, hermes_plugin, mcp, paths
from tests import test_hermes_plugin as plugin
from tests.test_mcp_frame import Case, opening
from tests.test_mcp_told import UNANSWERED
from tests.test_mcp_tools import Served

REVISION = "io.modelcontextprotocol/protocolVersion"
CLIENT = "io.modelcontextprotocol/clientInfo"
CAPABILITIES = "io.modelcontextprotocol/clientCapabilities"

OFFERED = [(mcp.TOLD_OTHERWISE.get(schema["name"], schema), handler)
           for schema, handler in hermes_plugin.TOOLS if schema["name"] not in hermes_plugin.ALONE]
"""The tools that an agent other than Hermes is offered."""

META = {REVISION: "2026-07-28", CLIENT: {"name": "ExampleClient", "version": "1.0.0"},
        CAPABILITIES: {}}
"""The `_meta` of a request in the text's examples."""

KNOWN = ["2026-07-28", "2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"]
"""The revisions that the program names to an agent, the newest first."""

ITSELF = {"io.modelcontextprotocol/serverInfo": {"name": "jobos", "version": about.version()}}
"""The `_meta` of a result."""

UPGRADED = '''
import itertools, sys
from jobos import about, cli
versions = itertools.count(1)
about.version = lambda: f"0.0.{next(versions)}"
sys.exit(cli.main())
'''
"""The program, with another version of JobOS installed each time that it looks."""


def request(identifier, method, **params):
    """A request of 2026-07-28."""
    return {"jsonrpc": "2.0", "id": identifier, "method": method,
            "params": {"_meta": META, **params}}


def ask(program, method, **params):
    """What the program answers to a request of 2026-07-28: `result` or `error`."""
    return program.ask(method, {"_meta": META, **params})


class Examples(Case):
    """The examples of the text, sent as they stand there. No JobOS server runs."""

    def answer(self, message):
        program = self.program()
        program.say(message)
        return program.answer()

    def test_the_revisions_and_what_is_offered(self):
        self.assertEqual(self.answer(request("discover-1", "server/discover")), {
            "jsonrpc": "2.0", "id": "discover-1", "result": {
                "resultType": "complete", "supportedVersions": KNOWN,
                "capabilities": {"tools": {}, "prompts": {}}, "_meta": ITSELF,
                "instructions": UNANSWERED,
                "ttlMs": 300000, "cacheScope": "private"}})

    def test_the_list_of_tools(self):
        answer = self.answer(request("list-tools-example", "tools/list"))
        self.assertEqual([tool["name"] for tool in answer["result"].pop("tools")],
                         [schema["name"] for schema, _ in OFFERED])
        self.assertEqual(answer, {"jsonrpc": "2.0", "id": "list-tools-example", "result": {
            "resultType": "complete", "ttlMs": 3600000, "cacheScope": "public",
            "_meta": ITSELF}})

    def test_a_tool_that_there_is_not(self):
        answer = self.answer(request(2, "tools/call", name="build_simulation",
                                     arguments={"city": "Micropolis"},
                                     _meta=META | {"progressToken": "oivaizmir"}))
        self.assertEqual(answer, {"jsonrpc": "2.0", "id": 2, "error": {
            "code": -32602, "message": "This program has no tool 'build_simulation'."}})

    def test_a_revision_that_is_not_supported(self):
        asked = request(1, "tools/list", _meta=META | {REVISION: "1900-01-01"})
        answer = self.answer(asked)
        self.assertRegex(answer["error"].pop("message"), r"\AUnsupported protocol version: .*\.\Z")
        self.assertEqual(answer, {"jsonrpc": "2.0", "id": 1, "error": {
            "code": -32022, "data": {"supported": KNOWN, "requested": "1900-01-01"}}})

    def test_what_else_the_metadata_can_hold_is_passed_over(self):
        trace = "00-0af7651916cd43dd8448eb211c80319c-00f067aa0ba902b7-01"
        for more in ({"traceparent": trace}, {"io.modelcontextprotocol/logLevel": "debug"},
                     {CLIENT: None}):
            with self.subTest(more=more):
                answer = self.answer(request(2, "tools/list", _meta=META | more))
                self.assertEqual(answer["result"]["resultType"], "complete")


class WithoutAnOpening(Served):
    def test_a_whole_exchange(self):
        """Each answer is what an agent of an older revision gets, with what this one asks of
        every result."""
        self.index(self.laptop, "v", self.t0, ended=self.t0 + 170)
        program = self.program()
        tools = ask(program, "tools/list")["result"]["tools"]
        self.assertEqual(tools, program.ask("tools/list")["result"]["tools"])
        fact = {"kind": "fact", "title": "A fact", "text": "It holds."}
        written = ask(program, "tools/call", name="jobos_remember", arguments=fact)["result"]
        self.assertEqual((written["resultType"], written["isError"]), ("complete", False))
        # A moment without a recording. For one with a recording the server needs ffmpeg.
        unrecorded = {"at": plugin.local(self.t0 - 86400)}
        for name, args, failed in (("jobos_computers", {}, False),
                                   ("jobos_timeline", {"days": 2}, False),
                                   ("jobos_recall", {"words": "holds"}, False),
                                   ("jobos_timeline", {"day": "tuesday"}, False),
                                   ("jobos_screen", unrecorded, False),
                                   ("jobos_meetings", {}, True)):
            with self.subTest(tool=name, args=args):
                if failed:      # the JobOS server has ended by then
                    self.stop.set()
                    self.thread.join(10)
                called = {"name": name, "arguments": args}
                older = program.ask("tools/call", called)["result"]
                self.assertEqual(ask(program, "tools/call", **called)["result"],
                                 {"resultType": "complete", **older, "_meta": ITSELF})
                self.assertIs(older["isError"], failed)
        self.assertEqual(program.end(), (0, b"", ""))

    @unittest.skipUnless(plugin.FFMPEG, "needs ffmpeg")
    def test_the_picture_is_in_the_result(self):
        self.video(self.laptop, self.t0)
        result = ask(self.program(), "tools/call", name="jobos_screen", arguments={
            "at": plugin.local(self.t0 + 2), "computer": "laptop", "width": 160})["result"]
        self.assertEqual([part["type"] for part in result["content"]], ["text", "image"])
        self.assertEqual((result["resultType"], result["isError"], result["_meta"]),
                         ("complete", False, ITSELF))

    def test_what_the_person_wrote_about_the_job_is_told_as_in_an_opening(self):
        self.store.notes.write("acme", {"kind": "brief", "title": "Acme",
                                        "text": "Acme Ltd sells anvils."})
        program = self.program()
        told = ask(program, "server/discover")["result"]["instructions"]
        self.assertTrue(told.endswith("\n\nAcme Ltd sells anvils."), told)
        self.assertEqual(told, program.ask("initialize", opening("2025-11-25"))[
            "result"]["instructions"])


class OfBothKinds(Case):
    """An agent that knows this revision and older ones asks `server/discover` first. It stays
    with this one where the answer is a result or an error of this one, and opens the exchange
    where it is anything else."""

    def test_the_probe_is_answered_and_the_agent_goes_on(self):
        program = self.program()
        found = ask(program, "server/discover")["result"]
        self.assertIn(META[REVISION], found["supportedVersions"])
        self.assertEqual(ask(program, "tools/list")["result"]["resultType"], "complete")
        self.assertEqual(program.end(), (0, b"", ""))

    def test_a_probe_in_a_revision_that_is_still_to_come_names_those_there_are(self):
        program = self.program()
        error = program.ask("server/discover", {"_meta": {REVISION: "2027-07-28"}})["error"]
        self.assertEqual(error["code"], -32022, "before what else that revision asks for")
        newest, *older = error["data"]["supported"]
        found = program.ask("server/discover", {"_meta": META | {REVISION: newest}})["result"]
        self.assertEqual(found["supportedVersions"], [newest, *older])
        for revision in older:      # for an agent that shares none but one of these
            opened = program.ask("initialize", opening(revision))["result"]
            self.assertEqual(opened["protocolVersion"], revision)

    def test_a_request_is_answered_by_itself_whatever_came_before_it(self):
        listed = {}
        for first in ("initialize", "server/discover"):
            with self.subTest(first=first):
                program = self.program()
                if first == "initialize":
                    program.ask(first, opening("2025-06-18"))
                    program.say({"jsonrpc": "2.0", "method": "notifications/initialized"})
                else:
                    ask(program, first)
                for _ in range(2):
                    modern = ask(program, "tools/list")["result"]
                    older = program.ask("tools/list")["result"]
                    self.assertEqual(sorted(older), ["tools"])
                    self.assertEqual(modern, {"resultType": "complete", **older, "ttlMs": 3600000,
                                              "cacheScope": "public", "_meta": ITSELF})
                    self.assertEqual(ask(program, "ping")["error"]["code"], -32601)
                    self.assertEqual(program.ask("ping"), {"result": {}})
                listed[first] = modern
                opened = program.ask("initialize", opening("2025-03-26"))["result"]
                self.assertEqual(opened["protocolVersion"], "2025-03-26")
                self.assertNotIn("resultType", opened)
        self.assertEqual(*listed.values())

    def test_an_opening_that_names_this_revision_gets_the_newest_that_has_one(self):
        opened = self.program().ask("initialize", opening("2026-07-28"))["result"]
        self.assertEqual(opened["protocolVersion"], "2025-11-25")


class Refusals(Case):
    def refused(self, answer, code):
        """Hold an answer to be an error with this code and a sentence, and with nothing of
        what a result has."""
        self.assertEqual(sorted(answer), ["error"])
        self.assertEqual(answer["error"]["code"], code)
        self.assertRegex(answer["error"]["message"], r"\A[A-Z`].*\.\Z")
        return answer["error"]

    def test_a_revision_that_is_not_served_in_this_way(self):
        """Also one that is served after an opening, and whatever the method is: what the
        methods of another revision are is not known here."""
        program = self.program()
        for revision in ("2025-11-25", "2024-11-05", "2027-01-01", "2026-07-28 ", "draft", ""):
            for method in ("server/discover", "tools/list", "tools/call", "initialize", "a/new"):
                with self.subTest(revision=revision, method=method):
                    error = self.refused(program.ask(
                        method, {"_meta": META | {REVISION: revision}}), -32022)
                    self.assertEqual(error["data"], {"supported": KNOWN, "requested": revision})

    def test_metadata_without_what_the_text_requires(self):
        program = self.program()
        without = {key: value for key, value in META.items() if key != CAPABILITIES}
        for meta in (without, *(META | {CAPABILITIES: wrong} for wrong in (None, [], "all", True)),
                     *(META | {REVISION: wrong} for wrong in (None, 7, ["2026-07-28"], {}))):
            for method in ("server/discover", "tools/list", "ping"):
                with self.subTest(meta=meta, method=method):
                    error = self.refused(program.ask(method, {"_meta": meta}), -32602)
                    self.assertIn("`io.modelcontextprotocol/", error["message"])

    def test_what_this_revision_does_not_have(self):
        """`ping` and the opening were taken out. The rest is offered by no capability."""
        program = self.program()
        for method in ("ping", "initialize", "logging/setLevel", "subscriptions/listen",
                       "resources/list", "completion/complete", "tools", ""):
            with self.subTest(method=method):
                error = self.refused(ask(program, method), -32601)
                self.assertIn(f"{method!r} in the revision 2026-07-28.", error["message"])

    def test_a_cursor_that_was_not_given_out(self):
        program = self.program()
        for cursor in ("optional-cursor-value", "", 0, False):
            with self.subTest(cursor=cursor):
                self.refused(ask(program, "tools/list", cursor=cursor), -32602)
        self.assertIn("result", ask(program, "tools/list", cursor=None))

    def test_a_malformed_call(self):
        program = self.program()
        for params in ({}, {"name": None}, {"name": "jobos_nothing"},
                       {"name": "jobos_computers", "arguments": []}):
            with self.subTest(params=params):
                self.refused(ask(program, "tools/call", **params), -32602)

    def test_a_notification_gets_no_answer(self):
        program = self.program()
        for method in ("notifications/initialized", "tools/list", "server/discover"):
            for revision in ("2026-07-28", "1900-01-01"):
                program.say({"jsonrpc": "2.0", "method": method,
                             "params": {"_meta": META | {REVISION: revision}}})
        self.assertEqual(program.ask("ping"), {"result": {}})


class AsBefore(Case):
    """An agent of an older revision is answered to the byte as by the program that knew these
    alone."""

    def test_every_kind_of_answer(self):
        tools = json.dumps([{
            "name": schema["name"], "description": schema["description"],
            "inputSchema": schema["parameters"],
            "annotations": {"readOnlyHint": schema["name"] not in (
                "jobos_remember", "jobos_add_statements", "jobos_name_work", "jobos_settle",
                "jobos_keep_week")}}
            for schema, _ in OFFERED])
        version, told = json.dumps(about.version()), json.dumps(UNANSWERED)
        [recall] = [handler for schema, handler in hermes_plugin.TOOLS
                    if schema["name"] == "jobos_recall"]
        failed = json.dumps(recall(hermes.settings(
            paths.prepare(paths.dirs({"JOBOS_HOME": str(self.home)})), "acme"), {}))
        nothing = "This program offers tools, prompts and nothing else, and has no method"
        program = self.program()
        for said, heard in (
            ('{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": '
             '"2025-11-25", "capabilities": {"roots": {"listChanged": true}, "sampling": {}}, '
             '"clientInfo": {"name": "ExampleClient", "version": "1.0.0"}}}',
             '{"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": "2025-11-25", '
             '"capabilities": {"tools": {}, "prompts": {}}, "serverInfo": {"name": "jobos", '
             f'"version": {version}}}, "instructions": {told}}}}}'),
            ('{"jsonrpc": "2.0", "method": "notifications/initialized"}', None),
            ('{"jsonrpc": "2.0", "id": 2, "method": "ping"}',
             '{"jsonrpc": "2.0", "id": 2, "result": {}}'),
            ('{"jsonrpc": "2.0", "id": 3, "method": "tools/list"}',
             f'{{"jsonrpc": "2.0", "id": 3, "result": {{"tools": {tools}}}}}'),
            ('{"jsonrpc": "2.0", "id": 4, "method": "tools/list", "params": {"cursor": "a", '
             '"_meta": {"progressToken": 4}}}',
             f'{{"jsonrpc": "2.0", "id": 4, "result": {{"tools": {tools}}}}}'),
            ('{"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": '
             '{"name": "build_simulation", "arguments": {"city": "Micropolis"}}}',
             '{"jsonrpc": "2.0", "id": 5, "error": {"code": -32602, "message": '
             '"This program has no tool \'build_simulation\'."}}'),
            ('{"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": '
             '"jobos_recall", "arguments": {}, "_meta": null}}',
             '{"jsonrpc": "2.0", "id": 6, "result": {"content": [{"type": "text", "text": '
             f'{failed}}}], "isError": true}}}}'),
            ('{"jsonrpc": "2.0", "id": 7, "method": "server/discover"}',
             '{"jsonrpc": "2.0", "id": 7, "error": {"code": -32601, "message": '
             f'"{nothing} \'server/discover\'."}}}}'),
            ('[{"jsonrpc": "2.0", "id": 8, "method": "ping", "params": {"_meta": {}}}, '
             '{"jsonrpc": "2.0", "method": "notifications/initialized"}, '
             '{"jsonrpc": "2.0", "id": 9, "method": "none", "params": {"_meta": '
             '["io.modelcontextprotocol/protocolVersion"]}}]',
             '[{"jsonrpc": "2.0", "id": 8, "result": {}}, {"jsonrpc": "2.0", "id": 9, "error": '
             f'{{"code": -32601, "message": "{nothing} \'none\'."}}}}]'),
            ('hello', '{"jsonrpc": "2.0", "id": null, "error": {"code": -32700, "message": '
                      '"This line is not JSON in UTF-8."}}'),
            ('{}', '{"jsonrpc": "2.0", "id": null, "error": {"code": -32600, "message": '
                   '"This message is not a request of JSON-RPC 2.0."}}')):
            with self.subTest(said=said):
                program.say(said.encode("ascii") + b"\n")
                if heard is not None:
                    self.assertEqual(program.heard(), heard.encode("ascii") + b"\n")
        self.assertEqual(program.end(), (0, b"", ""))


class Version(Case):
    def test_it_is_that_of_the_program_that_runs(self):
        """An agent can keep the program running while another JobOS is installed."""
        program = self.program(start=("-c", UPGRADED))
        named = [ask(program, "tools/list")["result"]["_meta"] for _ in range(2)]
        named.append({"io.modelcontextprotocol/serverInfo":
                      program.ask("initialize", opening("2025-11-25"))["result"]["serverInfo"]})
        self.assertEqual(named, [{"io.modelcontextprotocol/serverInfo": {
            "name": "jobos", "version": "0.0.1"}}] * 3)


if __name__ == "__main__":
    unittest.main()
