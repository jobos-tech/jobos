"""What `jobos mcp JOB` tells an agent beside the tools: which job it works for, when it opens
the exchange, and of each tool whether it only reads."""

import json
import os
import threading
import unittest
from unittest import mock

from jobos import hermes, paths
from jobos.hermes_plugin import section
from jobos.server import run, running
from tests.proof_stand_in import StandIn
from tests.test_mcp_frame import Case, opening
from tests.test_mcp_tools import FURTHER, Served

UNANSWERED = ("This agent works for the job `acme`, whose JobOS server did not answer when this "
              f"chat began. {section.INFORMATION} {section.CLOCK} {section.NOW} {section.OPENS}")


def instructions(program):
    """What the program tells an agent that opens the exchange with it."""
    return program.ask("initialize", opening("2025-11-25"))["result"]["instructions"]


class Instructions(Served):
    """They are what the plugin puts into the system prompt of a Hermes agent for the job, but for
    the sentence about the plugin's skill."""

    def test_the_job_and_what_the_person_wrote_about_it(self):
        self.store.notes.write("acme", {"kind": "brief", "title": "Acme",
                                        "text": "Acme Ltd sells anvils.\nCaf\u00e9s buy them."})
        told = instructions(self.program())
        self.assertEqual(told, section.text(hermes.settings(self.dirs, "acme") | {"mcp": True}))
        self.assertNotIn("jobos:evening", told)
        self.assertTrue(told.startswith("This agent works for the job Acme Ltd, whose short name "
                                        "on the JobOS server is `acme`. "), told)
        self.assertIn(section.INFORMATION, told)
        self.assertTrue(told.endswith("\n\nAcme Ltd sells anvils.\nCaf\u00e9s buy them."), told)

    def test_who_the_person_is(self):
        self.store.job_settings.change("acme", {"person": "Sam Example"}, "command")
        told = instructions(self.program())
        self.assertEqual(told, section.text(hermes.settings(self.dirs, "acme") | {"mcp": True}))
        self.assertIn(f"{section.OPENS}\n\nThe person is Sam Example. Another name in a meeting "
                      "or a chat is another person.\n\n", told)

    def test_a_job_that_has_no_brief(self):
        told = instructions(self.program(job="globex"))
        self.assertEqual(told, section.text(hermes.settings(self.dirs, "globex") | {"mcp": True}))
        self.assertTrue(told.startswith("This agent works for the job Globex, "), told)
        self.assertTrue(told.endswith("`jobos server brief globex FILE`."), told)


class WithoutAnAnswer(Case):
    def setUp(self):
        super().setUp()
        with mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.home)}):
            self.dirs = paths.prepare(paths.dirs())

    def test_no_server_runs(self):
        program = self.program()
        self.assertEqual(instructions(program), UNANSWERED)
        self.assertEqual(program.end(), (0, b"", ""))

    def test_a_server_that_does_not_answer_holds_up_neither_the_opening_nor_the_end(self):
        release = threading.Event()
        silent = StandIn(self, lambda *asked: release.wait(60) and None)
        self.addCleanup(release.set)
        running.state_file(self.dirs).write_text(json.dumps(
            {"pid": os.getpid(), "host": "127.0.0.1", "port": silent.port}), encoding="utf-8")
        program = self.program()
        self.assertEqual(instructions(program), UNANSWERED)
        self.assertEqual(program.end(), (0, b"", ""))
        self.assertEqual(len(silent.nonces), 1, "the server was not asked")

    def test_settings_that_cannot_be_made_do_not_keep_the_program_from_starting(self):
        (self.dirs.config / "server.json").write_text('{"listen": "nowhere"}', encoding="utf-8")
        with self.assertRaises(ValueError):
            run.parse_listen("nowhere")
        program = self.program()
        self.assertEqual(instructions(program), "")
        self.assertEqual(program.ask("ping"), {"result": {}})


class Hints(Case):
    def hints(self, **how):
        return {tool["name"]: tool["annotations"]
                for tool in self.program(**how).ask("tools/list")["result"]["tools"]}

    def test_two_tools_write_and_the_others_only_read(self):
        self.assertEqual(self.hints(), {
            "jobos_computers": {"readOnlyHint": True}, "jobos_timeline": {"readOnlyHint": True},
            "jobos_activity": {"readOnlyHint": True}, "jobos_search": {"readOnlyHint": True},
            "jobos_screen": {"readOnlyHint": True}, "jobos_meetings": {"readOnlyHint": True},
            "jobos_said": {"readOnlyHint": True}, "jobos_transcript": {"readOnlyHint": True},
            "jobos_recall": {"readOnlyHint": True}, "jobos_remember": {"readOnlyHint": False},
            "jobos_add_statements": {"readOnlyHint": False}, "jobos_work": {"readOnlyHint": True},
            "jobos_name_work": {"readOnlyHint": False}, "jobos_tasks": {"readOnlyHint": True},
            "jobos_settle": {"readOnlyHint": False}, "jobos_calendar": {"readOnlyHint": True},
            "jobos_keep_week": {"readOnlyHint": False}})

    def test_a_tool_that_the_plugin_gets_is_not_said_to_only_read(self):
        """Whether it does is not known here, and an agent can run a tool that only reads
        without asking the person."""
        self.assertEqual(self.hints(start=("-c", FURTHER))["jobos_shown"], {"readOnlyHint": False})


if __name__ == "__main__":
    unittest.main()
