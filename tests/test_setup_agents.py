"""The agents of this computer in `jobos setup`: which are offered the recordings, and what becomes
of the answer.

The computer is the one of `tests/test_setup.py`, with a home of its own for the settings of the
agents. The agents are those of `tests/connect_support.py`: settings as their programs write them,
and one stand-in for their commands.
"""

import contextlib
import io
import os
import sys
import unittest
from unittest import mock

from jobos import cli, connect, setup
from tests import connect_support, test_setup

SHOWN = "The first recording is shown here."
PROVIDER = "What it reads goes to its provider."


class Case(test_setup.Computer):
    """This computer, on which no agent is there yet."""

    def setUp(self):
        super().setUp()
        self.account = self.tmp / "account"
        self.fake = self.tmp / "agents" / "fake.py"
        for directory in (self.account, self.fake.parent):
            directory.mkdir()
        self.fake.write_text(connect_support.FAKE, encoding="utf-8")
        self.of, self.commands = "linux", set()     # the system as `jobos connect` sees it
        for patch in (
                mock.patch.dict(os.environ, {
                    "HOME": str(self.account), "USERPROFILE": str(self.account),
                    "APPDATA": str(self.account / "Roaming"),
                    "LOCALAPPDATA": str(self.account / "Local")}),
                mock.patch.object(connect, "able", ABLE),
                mock.patch.object(connect, "program", self.program),
                mock.patch.object(connect, "_system", lambda: self.of),
                mock.patch.object(setup.Setup, "first_recording", lambda flow: print(SHOWN))):
            patch.start()
            self.addCleanup(patch.stop)
        for name in ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "GEMINI_CLI_HOME", "COPILOT_HOME",
                     "XDG_CONFIG_HOME", "FAKE_AGENT"):
            os.environ.pop(name, None)

    def program(self, name):
        return [sys.executable, str(self.fake), name] if name in self.commands else None

    def file(self, agent):
        return self.account / connect_support.FILES[agent]

    def has(self, *agents):
        """These agents are on the computer, with settings from before JobOS."""
        for agent in agents:
            self.file(agent).parent.mkdir(parents=True, exist_ok=True)
            self.file(agent).write_bytes(connect_support.SETTINGS[agent].encode("utf-8"))
            self.commands.add({**connect_support.COMMANDS, "vscode": "code"}.get(agent))

    def setup(self, *answers, **options):
        """A first run for the job Acme Ltd whose two roles are started, with these answers to the
        questions behind that. It has to go through to its last lines."""
        code, out, err = self.first_run([None, None, *answers], job="Acme Ltd", **options)
        self.assertEqual(code, 0)
        self.assertIn("\nThis computer records for Acme Ltd, ", out)
        self.assertInOrder(out, [SHOWN, "\nWhat you may need afterward:\n"])
        self.asked = self.person.questions[2:]
        return out, err

    def at_the_step(self, *answers, **options):
        """What the step alone prints on a computer that was paired for the job."""
        self.person = test_setup.Person(answers)
        flow = setup.Setup(self.person, self.starts, **options)
        flow.dirs, flow.slug = self.dirs, "acme-ltd"
        flow.known = mock.Mock(job={"slug": "acme-ltd", "name": "Acme Ltd"})
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            flow.agent(True)
        self.assertEqual(self.person.answers, [])
        return out.getvalue()

    def have_it(self):
        """The agents whose settings have the entry for the job."""
        return [agent for agent in connect_support.FILES
                if self.file(agent).exists() and "jobos-acme-ltd" in self.file(agent).read_text(
                    encoding="utf-8")]


ABLE = connect.able     # which agents JobOS can serve, unreplaced


class TheAgentsThatAreHere(Case):
    def test_one_is_offered_the_recordings_after_the_first_one_and_gets_them_on_a_yes(self):
        self.has("cursor")
        out, err = self.setup("Yes.")
        self.assertEqual(err, "")
        self.assertEqual(self.asked, [
            "Cursor (Grok Build) is on this computer. Let it look into the recordings of Acme "
            f"Ltd? {PROVIDER}"])
        self.assertEqual(self.have_it(), ["cursor"])
        self.assertIn('"files"', self.file("cursor").read_text(encoding="utf-8"))
        self.assertInOrder(out, [
            SHOWN, self.asked[0],
            f"The job acme-ltd is entered in Cursor (Grok Build), as `jobos-acme-ltd` in "
            f"{self.file('cursor')}.\nRestart Cursor (Grok Build).\n`jobos disconnect acme-ltd "
            "cursor` takes it out again.\n", "This computer records for Acme Ltd"])
        self.assertNotIn("recordings later", out)
        self.assertNotIn("goes to its AI provider", out, "the question has said that")

    def test_several_stand_in_one_question_and_all_of_them_get_them_on_one_answer(self):
        self.has("claude-code", "cursor", "vscode")
        root = self.hermes_is_installed()
        out, err = self.setup("All of them.")
        self.assertEqual(err, "")
        self.assertEqual(self.asked, [
            "Hermes Agent, Claude Code, Cursor (Grok Build) and VS Code are on this computer. Let "
            "them look into the recordings of Acme Ltd? What they read goes to their providers."])
        self.assertEqual(self.have_it(), ["claude-code", "cursor", "vscode"])
        self.assertTrue((root / "plugins" / "jobos" / "plugin.yaml").is_file())
        self.assertNotIn("recordings later", out)

    def test_whoever_chooses_is_asked_for_each(self):
        self.has("claude-code", "cursor", "vscode")
        out, _ = self.setup("Choose.", None, "Yes.", "No.")
        self.assertEqual(self.asked[1:], [
            f"Let {name} look into the recordings?" for name in (
                "Claude Code", "Cursor (Grok Build)", "VS Code")])
        self.assertEqual(self.have_it(), ["cursor"], "Enter is a no")
        self.assertIn("\nTo let Claude Code or VS Code look into the recordings later: jobos "
                      "connect acme-ltd\n", out)

    def test_enter_gives_them_to_none_and_the_commands_for_later_are_named(self):
        for here, command in ((["cursor"], "Cursor (Grok Build) look into the recordings later: "
                                           "jobos connect acme-ltd cursor"),
                              (["cursor", "vscode"], "Cursor (Grok Build) or VS Code look into the "
                                                     "recordings later: jobos connect acme-ltd")):
            with self.subTest(here=here):
                self.has(*here)
                flow = self.at_the_step(None)
                self.assertEqual(self.have_it(), [])
                self.assertIn(f"\nTo let {command}\n", flow)

    def test_an_agent_that_cannot_be_served_here_is_not_named(self):
        """The settings of Codex without its command, and the Claude application on Windows."""
        self.has("codex")
        self.commands.clear()
        self.of = "win32"
        (self.account / "Roaming" / "Claude").mkdir(parents=True)
        self.assertTrue(all(connect.AGENTS[word].is_here() for word in ("codex", "claude-app")))
        self.has("cursor")
        out, _ = self.setup(None)
        self.assertTrue(self.asked[0].startswith("Cursor (Grok Build) is on this computer. "))
        self.assertNotRegex(out, "Codex|Claude")

    def test_with_yes_or_without_a_terminal_none_is_given_anything(self):
        self.has("cursor")
        root = self.hermes_is_installed()
        for options in ({"yes": True}, {"terminal": False}):
            with self.subTest(**options):
                _, out, _ = self.first_run(job="Acme Ltd", **options)
                self.assertEqual(self.person.questions, [])
                self.assertIn("\nTo give a Hermes agent the recordings later: jobos hermes install "
                              "acme-ltd\nTo let Cursor (Grok Build) look into the recordings later: "
                              "jobos connect acme-ltd cursor\n", out)
                # The next setup is a first one again.
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(cli.main(["client", "leave"]), 0)
        self.assertEqual(self.have_it(), [])
        self.assertFalse((root / "calls.txt").exists())


class WhatGoesWrong(Case):
    """The computer records by then, and the setup goes on to its last lines."""

    def test_one_that_fails_keeps_the_next_from_nothing(self):
        self.has("cursor", "vscode")
        self.file("cursor").write_text("// mine\n{}", encoding="utf-8")
        out, err = self.setup("All of them.")
        self.assertEqual(self.have_it(), ["vscode"])
        self.assertRegex(err, r"\Ajobos: \S+mcp\.json is not as Cursor \(Grok Build\) keeps its "
                              r"settings: .* The job acme-ltd was not entered\. To enter it "
                              r"yourself, add this to \S+mcp\.json:\n\Z")
        self.assertIn("\nTo let Cursor (Grok Build) look into the recordings later: jobos connect "
                      "acme-ltd cursor\n", out)

    def test_a_ctrl_c_at_the_question_is_a_no(self):
        self.has("cursor", "vscode")
        for answers in ([KeyboardInterrupt], ["Choose.", "Yes.", EOFError]):
            with self.subTest(answers=answers):
                def leaves(kind=answers[-1]):
                    raise kind

                out = self.at_the_step(*answers[:-1], leaves)
                self.assertEqual(self.have_it(), [])
                self.assertIn("\n\nTo let Cursor (Grok Build) or VS Code look into the recordings "
                              "later: jobos connect acme-ltd\n", out)

    def test_a_ctrl_c_while_they_get_them_ends_the_step_and_not_the_setup(self):
        self.has("claude-code", "cursor", "vscode")
        give, given = connect.give, []

        def once(terminal, job, agent):
            given.append(agent.word)
            if len(given) > 1:
                raise KeyboardInterrupt
            return give(terminal, job, agent)

        with mock.patch.object(connect, "give", once):
            out, _ = self.setup("All of them.")
        self.assertEqual((given, self.have_it()), (["claude-code", "cursor"], ["claude-code"]))
        self.assertIn("\nTo let Cursor (Grok Build) or VS Code look into the recordings later: jobos "
                      "connect acme-ltd\n", out)


if __name__ == "__main__":
    unittest.main()
