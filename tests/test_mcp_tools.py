"""The tools that `jobos mcp JOB` offers are those of the Hermes plugin, for the same job and
with the same answers. The program is the real one, started with pipes, beside a JobOS server
that runs here."""

import json
import os
import re
import tempfile
import unittest
from unittest import mock

from jobos import files, hermes, hermes_plugin, paths, ring
from jobos.hermes_plugin import schemas
from jobos.server import run, transcribe
from jobos.server.store import Store
from tests import test_hermes_plugin as plugin
from tests.test_hermes_plugin_evening import load
from tests.test_mcp_frame import Case

FURTHER = '''
import json, sys
from jobos import cli, hermes_plugin

def shown(settings, args):
    return json.dumps({"settings": settings, "args": args})

def broken(settings, args):
    raise RuntimeError("a fault \\u00e9")

hermes_plugin.TOOLS += tuple(
    ({"name": name, "description": "A tool that is still to come.",
      "parameters": {"type": "object", "properties": {}, "required": []}}, handler)
    for name, handler in (("jobos_shown", shown), ("jobos_broken", broken)))
sys.exit(cli.main())
'''
"""The program, with two more tools in the plugin."""


def registered(settings):
    """What the plugin registers with a Hermes that gives it these settings, by the names of
    the tools: the toolset, the schema and the handler of each."""
    context = plugin.Context(settings)
    load(context)
    return context.tools


def offered():
    """Those that `jobos mcp` offers to an agent, by their names: all but what is of use in Hermes
    alone."""
    return {name: tool for name, tool in registered({}).items()
            if name not in hermes_plugin.ALONE}


class Served(Case):
    """A JobOS server in a home of the test's own, with the job `acme` and a computer that is
    recorded for it."""

    serve, index, video = (plugin.Tools.serve, plugin.Tools.index, plugin.Tools.video)

    def setUp(self):
        super().setUp()
        patch = mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.home)})
        patch.start()
        self.addCleanup(patch.stop)
        self.dirs = paths.prepare(paths.dirs())
        self.settings_file = self.dirs.config / "server.json"
        # No recognizer, whatever this computer has: the transcripts and the words that stood on
        # the screens are the test's.
        self.settings_file.write_text(json.dumps(
            {key: {"engine": "off"} for key in ("transcribe", "screen_text")}), encoding="utf-8")
        self.serve()
        self.store = Store(run.store_path(self.dirs))
        self.addCleanup(self.store.close)
        self.store.add_job("acme", "Acme Ltd")
        self.store.add_job("globex", "Globex")
        self.laptop, _ = self.store.pair(self.store.invite("acme"), "laptop", "linux")
        # Two whole periods ago, so that no recording of a test is still to come.
        now = int(plugin.time.time())
        self.t0 = now // ring.PERIOD * ring.PERIOD - 2 * ring.PERIOD

    def call(self, program, name, args=None):
        """What the program answers to a call of a tool: the text of the result, and
        whether the result is marked as an error."""
        params = {"name": name} if args is None else {"name": name, "arguments": args}
        result = program.ask("tools/call", params)["result"]
        self.assertEqual(sorted(result), ["content", "isError"])
        self.assertEqual({"type": "text", "text": mock.ANY}, result["content"][0])
        return result["content"][0]["text"], result["isError"]

    def by_the_plugin(self, program, name, args, job="acme"):
        """What the plugin's own handler answers, with its pictures where the program has
        its own."""
        handler = registered(hermes.settings(self.dirs, job))[name][2]
        with mock.patch.object(tempfile, "tempdir", str(program.where)):
            return handler(args, task_id="t1", session_id="s1")


class TheList(Case):
    def test_it_offers_what_the_plugin_registers(self):
        found = self.program().ask("tools/list")["result"]["tools"]
        [of_a_meeting] = schemas.OVER_MCP
        told = [of_a_meeting if name == of_a_meeting["name"] else schema
                for name, (_, schema, _) in offered().items()]
        self.assertEqual(
            [(tool["name"], tool["description"], tool["inputSchema"]) for tool in found],
            [(schema["name"], schema["description"], schema["parameters"]) for schema in told])
        self.assertIn("jobos_screen", [tool["name"] for tool in found])

    def test_a_tool_that_the_plugin_gets_is_offered_and_registered(self):
        program = self.program(start=("-c", FURTHER))
        found = [tool["name"] for tool in program.ask("tools/list")["result"]["tools"]]
        self.assertEqual(found, [*offered(), "jobos_shown", "jobos_broken"])
        further = {"name": "jobos_further"}, lambda settings, args: "{}"
        with mock.patch.object(hermes_plugin, "TOOLS", (*hermes_plugin.TOOLS, further)):
            self.assertIn("jobos_further", registered({}))


class Calls(Served):
    def met(self, text):
        """A meeting in whose transcript somebody says this. Its identifier."""
        [meeting] = self.store.set_meetings("acme", self.laptop.id, self.t0, [
            {"start": self.t0, "end": self.t0 + ring.PERIOD, "sound": "0" * 64}])["added"]
        files.write_json(transcribe.kept(self.dirs.data, "acme", meeting)[0], {
            "engine": "command", "model": None, "language": None, "made_at": self.t0,
            "input": "0" * 64, "turns": [{"start": self.t0 + 5, "end": self.t0 + 7,
                                          "side": "them", "text": text}]})
        self.store.mark_meeting("acme", meeting, "ready")
        return meeting

    def test_statements_are_taken_from_a_meeting_that_the_agent_read_and_from_nothing_else(self):
        """The server is told that an agent over MCP writes. So this tool does not answer what the
        plugin answers in Hermes."""
        meeting, program = self.met("So we start the pilot on Monday."), self.program()

        def add(**args):
            text, failed = self.call(program, "jobos_add_statements", args)
            self.assertIs(failed, False, text)
            return json.loads(text)

        given = {"meeting": meeting, "statements": [{
            "kind": "decision", "text": "The pilot starts on Monday.",
            "quote": "we start the pilot on Monday"}]}
        self.assertIn("Read the meeting first with jobos_transcript", add(**given)["error"])
        self.call(program, "jobos_transcript", {"meeting": meeting})
        [identifier] = add(**given)["answers"]
        self.assertEqual(self.store.statements.one("acme", identifier)["writer"], "mcp")
        self.assertIn("over MCP a statement is taken from a meeting and from nothing else", add(
            day="today", statements=[{"kind": "fact", "text": "It rains."}])["error"])
        self.assertEqual(program.end(), (0, b"", ""))

    def test_each_tool_answers_what_the_plugin_answers(self):
        self.index(self.laptop, "v", self.t0, ended=self.t0 + 170)
        meeting = self.met("Caf\u00e9 \U0001f600.")
        self.assertTrue(self.store.screen_text.write(
            {"client": self.laptop.id, "name": ring.segment_name("v", self.t0), "sha256": "0" * 64},
            "example 1.0", size=[320, 240], chosen=[[0, 0, 170_000, 1]],
            read=[[0, [{"text": "Aisle 14 is done.", "left": 5, "top": 5, "width": 90,
                        "height": 18}]]]))
        record = {"kind": "day", "day": "2026-03-14", "title": "A day", "text": "It was recorded."}
        # Each with the key of its answer that says that something was found or done.
        asked = {"jobos_computers": ({}, "computers"), "jobos_timeline": ({"days": 2}, "stretches"),
                 "jobos_activity": ({"from": plugin.local(self.t0),
                                     "to": plugin.local(self.t0 + 170)}, "text"),
                 "jobos_search": ({"words": "aisle"}, "places"),
                 "jobos_meetings": ({"days": 2}, "meetings"),
                 "jobos_said": ({"words": "caf\u00e9"}, "places"),
                 "jobos_transcript": ({"meeting": meeting}, "text"),
                 "jobos_recall": ({"words": "recorded"}, "notes"),
                 "jobos_remember": (record, "replaced"),
                 "jobos_tasks": ({"list": "answered"}, "note"),
                 "jobos_keep_week": ({"moment": plugin.local(self.t0 + 60),
                                      "unreadable": "It shows a month."}, "week"),
                 "jobos_calendar": ({}, "week")}
        # An agent over MCP can name the time of a day, and a tool of Hermes that does not say who
        # calls it cannot. So these two differ, as `tests/test_work_plugin.py` and
        # `tests/test_work_plugin_names.py` have it. The same is so of a reply, which
        # `tests/test_replies_plugin_settle.py` has.
        self.assertEqual({*asked, "jobos_screen", "jobos_add_statements", "jobos_work",
                          "jobos_name_work", "jobos_settle"}, {*offered()},
                         "a tool is not asked")
        program = self.program()
        # The first record of a day is a new note, and each one after it replaces that.
        self.by_the_plugin(program, "jobos_remember", record)
        for name, (args, found) in asked.items():
            with self.subTest(tool=name):
                text, failed = self.call(program, name, args)
                # Between the two calls the clock goes on, which `jobos_activity` tells with `now`.
                # Each call of `jobos_remember` writes the note anew and tells the second of that
                # write with `changed`.
                moves = "now|changed" if name == "jobos_remember" else "now"
                self.assertEqual(*(re.sub(rf'"({moves})": "[^"]+"', "", one) for one in (
                    text, self.by_the_plugin(program, name, args))))
                self.assertTrue(json.loads(text).get(found), text)
                self.assertIs(failed, False)
        self.assertEqual(program.end(), (0, b"", ""))

    @unittest.skipUnless(plugin.FFMPEG, "needs ffmpeg")
    def test_the_screen_is_what_the_plugin_answers_too(self):
        """All of it but the note, which speaks of the picture in this program's own result and is
        held by `test_mcp_picture`."""
        self.video(self.laptop, self.t0)
        program = self.program()
        args = {"at": plugin.local(self.t0 + 2), "computer": "laptop", "width": 160}
        text, failed = self.call(program, "jobos_screen", args)
        own = json.loads(self.by_the_plugin(program, "jobos_screen", args))
        self.assertEqual(json.loads(text) | {"note": own["note"]}, own)
        self.assertIs(failed, False)
        self.assertTrue(json.loads(text)["path"].startswith(str(program.where)), text)

    def test_an_answer_that_says_no_is_the_tools_sentence_and_not_marked_as_an_error(self):
        program = self.program()
        for name, args, key, said in (
                ("jobos_timeline", {"day": "tuesday"}, "error", "2026-03-14"),
                ("jobos_screen", {}, "note", "Nothing was recorded"),
                ("jobos_transcript", {"meeting": "none"}, "error", "no meeting 'none'"),
                ("jobos_remember", {"kind": "brief"}, "error", "writes no brief")):
            with self.subTest(tool=name):
                text, failed = self.call(program, name, args)
                self.assertEqual(text, self.by_the_plugin(program, name, args))
                self.assertIn(said, json.loads(text)[key])
                self.assertIs(failed, False)

    def test_an_answer_that_speaks_of_a_failure_is_none(self):
        """The mark is by the key `failed` of the answer, and not by a word in it."""
        program = self.program()
        self.assertIs(self.call(program, "jobos_remember", {
            "kind": "fact", "title": "failed", "text": '"failed": true, every time'})[1], False)
        text, failed = self.call(program, "jobos_recall", {"words": "failed"})
        self.assertIn("every time", text)
        self.assertIs(failed, False)

    def test_half_of_a_surrogate_pair_is_found_nowhere(self):
        """JSON can spell one, as in an emoji that was cut in two, so an agent can send it."""
        program = self.program()
        fact = {"kind": "fact", "title": "A fact", "text": "It holds."}
        for name, args, said in (
                ("jobos_recall", {"words": "\ud83d"}, "no notes that match"),
                ("jobos_recall", {"id": "\ud83d"}, "This job has no note"),
                ("jobos_transcript", {"meeting": "\ud83d"}, "This job has no meeting"),
                ("jobos_remember", fact | {"text": "It holds \ud83d"}, "half of a surrogate pair")):
            with self.subTest(tool=name, args=args):
                text, failed = self.call(program, name, args)
                self.assertIn(said, text)
                self.assertIs(failed, False)

    def test_a_tool_that_there_is_not(self):
        program = self.program()
        for name in ("jobos_nothing", "JOBOS_SCREEN", "", None, 7, ["jobos_screen"]):
            with self.subTest(name=name):
                error = program.ask("tools/call", {"name": name, "arguments": {}})["error"]
                self.assertEqual(error["code"], -32602)
                self.assertIn(repr(name), error["message"])
        self.assertEqual(program.ask("tools/call")["error"]["code"], -32602)

    def test_arguments_that_are_no_object(self):
        program = self.program()
        for args in ([], [1], "days", 7, 0, False):
            with self.subTest(args=args):
                error = program.ask("tools/call", {"name": "jobos_computers",
                                                   "arguments": args})["error"]
                self.assertEqual(error, {"code": -32602,
                                         "message": "`arguments` is not an object."})
        for args in ({}, None):         # `null` is how some programs write that there are none
            answer = program.ask("tools/call", {"name": "jobos_computers", "arguments": args})
            self.assertIs(answer["result"]["isError"], False)

    def test_the_server_ends_and_comes_back_between_two_calls(self):
        program = self.program()
        text, failed = self.call(program, "jobos_computers")
        self.assertEqual((json.loads(text)["job"], failed), ("acme", False))
        self.stop.set()
        self.thread.join(10)
        for name, args in plugin.BY_MCP:
            with self.subTest(tool=name):
                text, failed = self.call(program, name, args)
                self.assertEqual(json.loads(text)["error"], (
                    "The JobOS server on this computer does not run, and `jobos server autostart "
                    "on` starts it: tell the person both. `jobos server run` starts it for as long "
                    "as that terminal is open. This is according to "
                    f"{self.dirs.state / 'server.json'}."))
                self.assertIs(failed, True)
        self.serve()        # on another port
        text, failed = self.call(program, "jobos_computers")
        self.assertEqual((json.loads(text)["job"], failed), ("acme", False))
        self.assertEqual(program.end(), (0, b"", ""))

    def test_a_job_that_the_server_does_not_have(self):
        """Each tool says so, and where the agent's job is set in the way in which it has the
        tools."""
        program = self.program(job="nowhere")
        said = "The JobOS server has no job 'nowhere'. Set this agent's job "
        for name, args in (*plugin.BY_MCP, ("jobos_screen", {"at": "2026-03-14T10:17:30"}),
                           ("jobos_recall", {"id": "n"})):
            with self.subTest(tool=name, args=args):
                text, failed = self.call(program, name, args)
                self.assertEqual((json.loads(text)["error"], failed), (
                    said + "in its entry for the MCP server, which `jobos mcp JOB` prints in a "
                           "terminal.", True))
                own = json.loads(self.by_the_plugin(program, name, args, job="nowhere"))
                self.assertEqual((own["error"], own["failed"]),
                                 (said + "with: hermes plugins config jobos", True))

    def test_what_is_only_told_and_not_asked_is_not_done(self):
        program = self.program()
        program.say({"jsonrpc": "2.0", "method": "tools/call", "params": {
            "name": "jobos_remember",
            "arguments": {"kind": "fact", "title": "A fact", "text": "It holds."}}})
        text, _ = self.call(program, "jobos_recall", {"kind": "fact"})
        self.assertEqual(json.loads(text)["notes"], [])


class Settings(Case):
    """What a tool is told: what `jobos hermes install` writes for an agent of the job."""

    def setUp(self):
        super().setUp()
        with mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.home)}):
            self.dirs = paths.dirs()

    def result(self, program, name, args):
        [content] = program.ask("tools/call", {"name": name, "arguments": args})[
            "result"]["content"]
        return json.loads(content["text"])

    def test_they_are_those_of_the_plugin_and_no_scheduled_run(self):
        program = self.program(start=("-c", FURTHER), job="globex")
        self.assertEqual(self.result(program, "jobos_shown", {"any": 1}), {
            "settings": hermes.settings(self.dirs, "globex") | {
                "scheduled": False, "writer": "mcp", "mcp": True, "agent": ""},
            "args": {"any": 1}})
        if os.name == "posix":
            self.assertEqual([where.stat().st_mode & 0o777 for where in (
                self.dirs.config, self.dirs.config / "owner-token")], [0o700, 0o600])

    def test_what_keeps_them_from_being_made_is_said_by_the_tool(self):
        """And the program goes on: once that is corrected, the next call has them."""
        program = self.program(start=("-c", FURTHER))
        self.dirs.config.mkdir(parents=True)
        wrong = self.dirs.config / "server.json"
        wrong.write_text('{"listen": "nowhere"}', encoding="utf-8")
        self.assertIn("tools", program.ask("initialize")["result"]["capabilities"])
        self.assertEqual(self.result(program, "jobos_shown", {}), {
            "error": "ValueError: an address to listen on is HOST:PORT, not 'nowhere'",
            "failed": True})
        wrong.unlink()
        self.assertIn("settings", self.result(program, "jobos_shown", {}))

    def test_a_tool_that_raises_does_not_end_the_program(self):
        program = self.program(start=("-c", FURTHER))
        answer = program.ask("tools/call", {"name": "jobos_broken"})
        self.assertEqual(answer, {"result": {"isError": True, "content": [
            {"type": "text",
             "text": '{"error": "RuntimeError: a fault \u00e9", "failed": true}'}]}})
        self.assertEqual(program.ask("ping"), {"result": {}})


if __name__ == "__main__":
    unittest.main()
