"""The agents of this computer in `jobos setup`: which are offered the recordings, what becomes of
the answer, what is offered where there is none, and what the person can ask at the end.

The computer is the one of `tests/test_setup.py`, with a home of its own for the settings of the
agents. The agents are those of `tests/connect_support.py`: settings as their programs write them,
and one stand-in for their commands. Nothing is installed and nobody is signed in: what the setup
would run for that in the person's terminal is noted, or fails the test where none of it may run.
"""

import contextlib
import io
import os
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from jobos import app_control, cli, connect, files, hermes, hermes_records, setup, talk, words
from jobos.client.recorder import macos_build, needs
from jobos.server import run
from jobos.server.store import Store
from tests import connect_support, test_setup
from tests.test_hermes_install import as_on

ABLE = connect.able     # which agents JobOS can serve, unreplaced
INSTALLS = setup.Setup.hermes_installed     # how one is offered where there is none, unreplaced
WAITS = setup.Setup.first_recording         # and the wait for the first recording
SHOWN = "The first recording is shown here."
PROVIDER = "What it reads goes to its provider."
RECORDS_LATER = ("To have a Hermes agent also write the record of each meeting and of each day: "
                 "jobos hermes install acme-ltd --records on --evening 18:30\n")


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
        self.shown = None       # when the first recording began, where a picture of it was shown

        def first_recording(flow):
            print(SHOWN)
            flow.shown = self.shown and (self.shown, None)      # its end is not known

        for patch in (
                mock.patch.dict(os.environ, {
                    "HOME": str(self.account), "USERPROFILE": str(self.account),
                    "APPDATA": str(self.account / "Roaming"),
                    "LOCALAPPDATA": str(self.account / "Local")}),
                mock.patch.object(connect, "able", ABLE),
                mock.patch.object(setup.Setup, "hermes_installed", INSTALLS),
                mock.patch.object(connect, "program", self.program),
                mock.patch.object(connect, "_system", lambda: self.of),
                # A fault in the setup must not have a test install a real Hermes.
                mock.patch.object(hermes, "in_terminal", side_effect=AssertionError),
                mock.patch.object(setup.Setup, "first_recording", first_recording)):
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
                self.assertNotIn("sign-in", flow, "nobody knows of its account here")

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
                self.assertIn(
                    "\nTo give a Hermes agent the recordings later: jobos hermes install acme-ltd\n"
                    "To let Cursor (Grok Build) look into the recordings later: jobos connect "
                    "acme-ltd cursor\n", out)
                # The next setup is a first one again.
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(cli.main(["client", "leave"]), 0)
        self.assertEqual(self.have_it(), [])
        self.assertFalse((root / "calls.txt").exists())


class WithHermes(Case):
    """Hermes is on this computer, and what gives it a job asks the person at the keyboard too."""

    def setUp(self):
        super().setUp()
        self.root = self.hermes_is_installed()
        for patch in (mock.patch.object(hermes_records, "somebody_there", lambda: self.person),
                      as_on("linux")):
            patch.start()
            self.addCleanup(patch.stop)


class ASecondJob(WithHermes):
    """Hermes works for the job Globex already, and an agent works for one job."""

    GIVES = ("`hermes profile create acme-ltd`, and then `jobos hermes install acme-ltd --profile "
             "acme-ltd`")

    def setUp(self):
        super().setUp()
        self.add_jobs(("globex", "Globex"))
        files.write_json(hermes.agents_file(self.dirs),
                         [{"home": str(self.root), "profile": None, "job": "globex"}])

    def works_for(self):
        return [agent["job"] for agent in hermes.known_agents(self.dirs)]

    def test_after_a_no_every_line_names_an_agent_of_its_own_for_the_new_job(self):
        out, err = self.setup("Yes.", None)
        self.assertEqual((err, self.works_for()), ("", ["globex"]))
        self.assertEqual([question.splitlines()[-1] for question in self.asked], [
            "Hermes Agent is on this computer. Let it look into the recordings of Acme Ltd? "
            f"{PROVIDER}", "Shall this agent change to Acme Ltd?"])
        self.assertInOrder(out, [
            "\nNothing was changed. This gives Acme Ltd an agent of its own:\n",
            f"\nTo give a Hermes agent the recordings later: {self.GIVES}\n",
            "To have a Hermes agent also write the record of each meeting and of each day: jobos "
            "hermes install acme-ltd --profile acme-ltd --records on --evening 18:30\n",
            "\nThis computer records for Acme Ltd, "])
        self.assertNotRegex(out, "hermes install acme-ltd(?! --profile)")
        self.assertNotIn("you can ask", out, "no agent has the recordings")

    def test_after_a_yes_the_agent_has_the_new_job_alone(self):
        out, err = self.setup("Yes.", "Yes.", None)
        self.assertEqual((err, self.works_for()), ("", ["acme-ltd"]))
        self.assertEqual(self.asked[2].splitlines()[-1], "Shall it write them?")
        self.assertIn("you can ask", out)
        self.assertNotIn("profile create", out[out.index("Shall it write them?"):])


class TheRecords(WithHermes):
    """Whether Hermes writes the records by itself, which the command asks that gives it the job."""

    LATER = f"\n{RECORDS_LATER}"

    def gives_it_the_job(self, *answers):
        """The step of a computer whose server has the job, with a yes for Hermes first."""
        store = Store(run.store_path(self.dirs))
        store.add_job("acme-ltd", "Acme Ltd")
        store.close()
        return self.at_the_step("Yes.", *answers)

    def written(self):
        """What Hermes was told to keep of the records."""
        calls = (self.root / "calls.txt").read_text(encoding="utf-8").splitlines()
        return [call.split(".settings.")[1] for call in calls
                if re.search(r"^config set .*\.(records|evening|deliver) ", call)]

    def test_the_question_comes_right_behind_the_yes_that_gives_it_the_recordings(self):
        with mock.patch.object(hermes, "in_terminal", lambda command: subprocess.call(command)):
            out = self.gives_it_the_job("Yes.")
        self.assertEqual([question.splitlines()[-1] for question in self.person.questions],
                         [f"Hermes Agent is on this computer. Let it look into the recordings of "
                          f"Acme Ltd? {PROVIDER}", "Shall it write them?"])
        self.assertEqual(self.written(), ["evening 18:30", "deliver local", "records on"])
        self.assertInOrder(out, ["Shall it write them?", "This agent writes the record of each "
                                                         "meeting a few minutes after its end, "])
        self.assertIn("\nHermes runs in the background now, and starts by itself after each "
                      "login.\n", out)
        self.assertNotIn(self.LATER, out)

    def test_a_hermes_that_does_not_start_in_the_background_does_not_end_the_setup(self):
        with mock.patch.object(hermes, "in_terminal", lambda command: 1):
            out = self.gives_it_the_job("Yes.")
        self.assertEqual(self.written(), ["evening 18:30", "deliver local", "records on"])
        self.assertIn("\nHermes does not run in the background: its command did not end well, ",
                      out)

    def test_enter_takes_the_no(self):
        out = self.gives_it_the_job(None)
        self.assertEqual(self.written(), ["records off"])
        self.assertIn("\nThis changes it: jobos hermes install acme-ltd --records on --evening "
                      "18:30\n", out)

    def test_where_hermes_does_not_get_the_job_nothing_is_asked_and_the_command_is_named(self):
        self.has("cursor")
        for answers in (("None.",), ("Choose.", None, "Yes.")):
            with self.subTest(answers=answers):
                self.assertTrue(self.at_the_step(*answers).endswith(self.LATER))
                self.assertFalse((self.root / "calls.txt").exists(), "Hermes was asked")
        for options in ({"yes": True}, {"terminal": False}):
            with self.subTest(**options):
                _, out, _ = self.first_run(job="Acme Ltd", **options)
                self.assertEqual(self.person.questions, [])
                self.assertIn(self.LATER, out)
                self.assertFalse((self.root / "calls.txt").exists(), "Hermes was asked")
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(cli.main(["client", "leave"]), 0)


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
        self.assertIn("\nTo let Cursor (Grok Build) or VS Code look into the recordings later: "
                      "jobos connect acme-ltd\n", out)



LINE = "curl -fsSL https://hermesagent.com/install.sh | bash -s -- --non-interactive"
IN_POWERSHELL = ("& ([scriptblock]::Create((irm https://hermesagent.com/install.ps1))) "
                 "-NonInteractive")
SIGNED = ("Add-AppxPackage -AppInstallerFile https://hermes-assets.nousresearch.com/releases/"
          "win32/stable/stable.appinstaller")
PAGE = "https://hermes-agent.nousresearch.com/docs/getting-started/installation"
INSTALL, SIGN_IN = "Install Hermes Agent now (3.5 GB)?", (
    "Hermes Agent is installed. Sign it in to your ChatGPT, Claude or Grok plan now? A key of a "
    "provider is set up with `hermes model` instead.")
GO_ON = "git is installed now, go on."
NEEDS_GIT = "Hermes's installer needs git, which is missing here."
NEEDS_BOTH = ("Hermes's installer needs git and curl, which are missing here. Install them now "
              "with `{}sudo apt install git curl`? It asks for your password.")
LETS_LOOK = ("Hermes Agent is on this computer. Let it look into the recordings of Acme Ltd? "
             f"{PROVIDER}")
WAYS = (f"Once Hermes Agent is installed on this computer ({PAGE}), this gives its agent the "
        "recordings of the job: jobos hermes install acme-ltd\n"
        "This does it for Claude Code, the Claude application, Codex, Cursor (Grok Build), VS Code "
        f"or Gemini CLI: jobos connect acme-ltd\n{RECORDS_LATER}")
SIGN_IN_LATER = "\nTo sign it in to your plan later: jobos hermes sign-in\n"
NONE_YET = "No AI agent looks into the recordings of Acme Ltd yet.\n"
GIVE_LATER = ("\nTo give a Hermes agent the recordings later: jobos hermes install acme-ltd\n"
              + RECORDS_LATER)


class WhereThereIsNone(Case):
    """What is run in the terminal is noted in `self.ran` and ends with one status of `self.ends`
    after the other. The first brings Hermes where `self.brings` says so."""

    def setUp(self):
        super().setUp()
        self.root, self.room = self.tmp / "hermes", 90_000
        program = self.tmp / "stand_in_hermes.py"
        program.write_text(test_setup.HERMES, encoding="utf-8")
        for patch in (mock.patch.dict(os.environ, {"STAND_IN_HERMES": str(self.root)}),
                      mock.patch.object(hermes, "program", lambda: [
                          sys.executable, str(program)] if self.is_there else None),
                      mock.patch.object(words, "_free", lambda place: self.room),
                      mock.patch.object(hermes, "lacking", self.looks),
                      mock.patch.object(needs, "_planned", lambda names: True),
                      mock.patch.object(hermes, "in_terminal", self.runs)):
            patch.start()
            self.addCleanup(patch.stop)
        self.fresh(0, 0)

    def fresh(self, *ends, brings=True):
        """There is no Hermes yet."""
        shutil.rmtree(self.root, ignore_errors=True)
        self.root.mkdir()
        self.is_there, self.brings, self.ran, self.ends = False, brings, [], list(ends)
        self.lacks = []         # what the installer needs and does not find, look by look

    def looks(self, system):
        return self.lacks.pop(0) if self.lacks else []

    def runs(self, command):
        self.ran.append(command)
        self.is_there = self.is_there or self.brings and command[0] != "sh"     # which is apt's
        return self.ends.pop(0)

    def has_the_job(self):
        return (self.root / "plugins" / "jobos" / "plugin.yaml").is_file()

    def test_three_answers_install_hermes_sign_it_in_and_give_it_the_recordings(self):
        out, err = self.setup("Yes.", "Yes.", "Yes.")
        self.assertEqual(err, "")
        self.assertEqual(self.asked, [INSTALL, SIGN_IN, LETS_LOOK])
        install, sign_in = self.ran
        self.assertEqual(install, ["bash", "-c", LINE])
        self.assertEqual((sign_in[0], sign_in[-2:]), (sys.executable, ["hermes", "sign-in"]))
        self.assertEqual(sign_in[1:-2], ["-P", "-m", "jobos", "--home", str(self.home)])
        self.assertTrue(self.has_the_job())
        self.assertInOrder(out, [
            SHOWN, "JobOS answers questions through an AI agent, and it found none on this "
            "computer. Hermes Agent is one that is free and open source; it takes a ChatGPT, "
            "Claude or Grok plan, or a key of a provider.\n"
            f"After a yes JobOS runs this line of Hermes's makers for you ({PAGE}). It takes from "
            f"three minutes to half an hour, and about 3.5 GB of the disk:\n\n    {LINE}\n",
            INSTALL, SIGN_IN, LETS_LOOK, "The Hermes agent at "])
        self.assertNotIn("recordings later", out)
        self.assertNotIn(SIGN_IN_LATER, out)

    def test_enter_installs_nothing_and_the_two_ways_are_named(self):
        out, err = self.setup(None)
        self.assertEqual((self.ran, self.asked, err), ([], [INSTALL], ""))
        self.assertInOrder(out, [INSTALL, f"\n{WAYS}"])

    def test_with_yes_or_without_a_terminal_nothing_is_installed(self):
        for options in ({"yes": True}, {"terminal": False}):
            with self.subTest(**options):
                _, out, _ = self.first_run(job="Acme Ltd", **options)
                self.assertEqual((self.ran, self.person.questions), ([], []))
                self.assertIn(f"\n{WAYS}", out)
                self.assertNotIn(LINE, out)
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(cli.main(["client", "leave"]), 0)

    def test_enter_installs_what_the_installer_needs_before_hermes_is_offered(self):
        """In this terminal, as for what the recorder needs."""
        self.lacks, self.ends = [["git", "curl"], []], [0, 0]
        with self.apt("/usr/bin/apt"):
            out, err = self.setup(None, "Yes.", None, None)
        self.assertEqual(err, "")
        self.assertEqual(self.asked[:3], [NEEDS_BOTH.format(""), INSTALL, SIGN_IN])
        self.assertEqual(self.ran, [["sh", "-c", "sudo apt install git curl"],
                                    ["bash", "-c", LINE]])
        self.assertInOrder(out, [
            NEEDS_BOTH.format(""), "\n  1  Yes.\n  2  git and curl are installed now, go on.\n"
            "  3  Not now.\n", f"    {LINE}\n", INSTALL])
        self.assertNotIn("did not end well", out)

    def test_a_line_that_did_not_bring_it_is_offered_once_more_and_enter_goes_on(self):
        self.lacks, self.ends = [["git", "curl"]] * 2, [100]
        with self.apt("/usr/bin/apt"):
            out = self.at_the_step("Yes.", None, system="linux")
        self.assertEqual(self.ran, [["sh", "-c", "sudo apt install git curl"]])
        self.assertInOrder(out, [
            NEEDS_BOTH.format(""),
            "\nThe line did not end well, and what it said last stands above.\n",
            NEEDS_BOTH.format("sudo apt update; ")])
        self.assertTrue(out.endswith(f"  3  Not now.\n{WAYS}"), out)

    def test_it_is_looked_for_again_after_each_answer_that_it_is_there(self):
        for has, asks in (("/usr/bin/apt", NEEDS_BOTH.format("")), (None, (
                "Hermes's installer needs git and curl, which are missing here."))):
            with self.subTest(has=has), self.apt(has):
                self.fresh(0)
                self.lacks = [["git", "curl"], ["git", "curl"], []]
                there = "git and curl are installed now, go on."
                self.at_the_step(there, there, "Yes.", None, None, system="linux")
                self.assertEqual(self.person.questions[:3], [asks, asks, INSTALL])
                self.assertEqual(self.ran, [["bash", "-c", LINE]])

    def apt(self, has=None):
        """A Linux with `apt` at the place that it `has`, or without it."""
        which = shutil.which
        return mock.patch.object(shutil, "which", lambda name, *more, **named: (
            has if name == "apt" else which(name, *more, **named)))

    def test_whoever_installs_nothing_for_it_goes_on_as_after_a_no(self):
        def leaves():
            raise KeyboardInterrupt

        for answer in ("Not now.", None, leaves):
            with self.subTest(answer=answer), self.apt():
                self.lacks = [["git"]]
                out = self.at_the_step(answer, system="linux")
                self.assertEqual((self.ran, self.person.questions), ([], [NEEDS_GIT]))
                self.assertTrue(out.endswith(f"\n{WAYS}"), out)

    def test_on_a_mac_the_person_installs_it_with_a_line_to_copy(self):
        self.lacks = [["git"]]
        out = self.at_the_step(None, system="darwin")
        self.assertEqual((self.ran, self.person.questions), ([], [
            f"{NEEDS_GIT} This line installs it. Copy it into another terminal:\n\n"
            "    xcode-select --install\n\nApple's dialog for that may open behind this window."]))
        self.assertIn(f"\n  1  {GO_ON}\n  2  Not now.\n", out)
        self.assertNotIn("| bash", out, "a line that fails here, for a person to copy")

    def test_it_is_not_offered_where_the_recordings_would_lack_the_room(self):
        """A computer whose disk is full after that records no longer."""
        self.room = 8499
        out = self.at_the_step()
        self.assertEqual(out, (
            "JobOS answers questions through an AI agent, and it found none on this computer. "
            "There is too little room to install Hermes Agent here: it takes about 3.5 GB, 8.5 GB "
            f"are free on the disk of {self.account}, and 5.0 GB are to stay free for the "
            f"recordings.\n{WAYS}"))
        for self.room in (8500, None):
            with self.subTest(room=self.room):
                self.at_the_step(None)
                self.assertEqual(self.person.questions, [INSTALL])

    def test_a_yes_to_one_step_is_none_to_the_next(self):
        out, _ = self.setup("Yes.", None, None)
        self.assertEqual((len(self.ran), self.has_the_job()), (1, False))
        self.assertIn(SIGN_IN_LATER.rstrip("\n") + GIVE_LATER, out)

    def test_whoever_signs_in_nowhere_can_give_it_the_recordings_all_the_same(self):
        """The command that gives them says how it is signed in, where it has no account."""
        self.add_jobs(("acme-ltd", "Acme Ltd"))
        for answer, ends in ((None, [0]), ("Yes.", [0, 130])):
            with self.subTest(answer=answer):
                self.fresh(*ends)
                out = self.at_the_step("Yes.", answer, "Yes.")
                self.assertTrue(self.has_the_job())
                self.assertEqual(out.count("jobos hermes sign-in"), 1, out)

    def test_a_sign_in_that_fails_is_named_for_later(self):
        self.fresh(0, 1)
        out, _ = self.setup("Yes.", "Yes.", "No.")
        self.assertEqual(len(self.ran), 2)
        self.assertIn(SIGN_IN_LATER.rstrip("\n") + GIVE_LATER, out)

    def test_an_install_that_fails_leaves_the_setup_whole(self):
        """The shell ends well where `curl` alone has failed, and a command that is there after an
        error may be half of one."""
        for status, brings in ((1, False), (0, False), (1, True)):
            with self.subTest(status=status, brings=brings):
                self.fresh(status, brings=brings)
                out = self.at_the_step("Yes.")
                self.assertEqual((len(self.ran), self.person.questions), (1, [INSTALL]))
                self.assertInOrder(out, [
                    INSTALL, "\nHermes Agent is not installed: its installer did not end well, and "
                    f"what it said last stands above.\n{WAYS}"])

    def test_a_ctrl_c_names_what_is_left(self):
        def leaves():
            raise KeyboardInterrupt

        for answers, named in (([], f"\n\n{WAYS}"),
                               (["Yes."], "\n" + SIGN_IN_LATER + GIVE_LATER[1:]),
                               (["Yes.", "Yes."], "\n" + GIVE_LATER)):
            with self.subTest(answers=answers):
                self.fresh(0, 0)
                out = self.at_the_step(*answers, leaves)
                self.assertTrue(out.endswith(named), out)

    def test_a_setup_that_is_run_again_makes_the_offer_again(self):
        """Whoever answered "not now" on the first day comes back to the setup for it."""
        self.setup(None)
        _, out, _ = self.first_run([None])
        self.assertEqual((self.ran, self.person.questions), ([], [INSTALL]))
        self.assertInOrder(out, [NONE_YET, "it found none on this computer", INSTALL, f"\n{WAYS}"])
        code, out, err = self.first_run(["Yes.", "Yes.", "Yes."])
        self.assertEqual((code, err, self.person.questions), (0, "", [INSTALL, SIGN_IN, LETS_LOOK]))
        self.assertEqual(self.ran[0], ["bash", "-c", LINE])
        self.assertTrue(self.has_the_job())
        self.assertInOrder(out, [NONE_YET, INSTALL, SIGN_IN, LETS_LOOK, "The Hermes agent at ",
                                 "`jobos client status` says what the recorder is doing."])
        self.assertNotIn("recordings later", out)
        self.assertNotIn(WAYS, out)

    def test_it_is_offered_again_too_where_the_recorder_had_to_be_started_first(self):
        self.setup(None)
        self.recorder(state="stopped")
        code, out, _ = self.first_run([None, None])
        self.assertEqual((code, self.person.questions[1:]), (0, [INSTALL]))
        self.assertInOrder(out, ["The recorder is recording", NONE_YET, INSTALL, f"\n{WAYS}"])

    def test_nothing_is_offered_again_where_nobody_can_answer_or_another_job_is_wanted(self):
        """Whoever names another job wants to leave the one that Hermes would get."""
        self.setup(None)
        for options in ({"yes": True}, {"terminal": False}, {"job": "Globex"}):
            with self.subTest(**options):
                code, out, _ = self.first_run(**options)
                self.assertEqual((code, self.ran, self.person.questions), (0, [], []))
                # An agent of the job that they leave is to write nothing more either.
                ways = WAYS.removesuffix(RECORDS_LATER) if "job" in options else WAYS
                self.assertIn(f"\n{NONE_YET}{ways}", out)
                self.assertEqual(RECORDS_LATER in out, "job" not in options)
                self.assertNotIn(LINE, out)

    def on_windows(self, state, *answers):
        """The step on a Windows whose Smart App Control is in this state."""
        self.of = "win32"
        with mock.patch.object(hermes.programs, "find", lambda name: f"/found/{name}"), \
                mock.patch.object(app_control, "state", lambda: state):
            return self.at_the_step(*answers, system="win32")

    def test_on_windows_powershell_runs_its_line_and_the_claude_application_is_not_named(self):
        for state in (0, app_control.EVALUATION):
            with self.subTest(state=state):
                self.fresh(1)
                out = self.on_windows(state, "Yes.")
                self.assertEqual(self.person.questions, [INSTALL])
                self.assertEqual(
                    self.ran, [["/found/powershell", "-NoProfile", "-Command", IN_POWERSHELL]])
                self.assertIn(f"\n    {IN_POWERSHELL}\n", out)
                self.assertNotIn("Smart App Control", out)
                self.assertIn("\nThis does it for Claude Code, Codex, Cursor (Grok Build), VS Code "
                              "or Gemini CLI: jobos connect acme-ltd\n", out)

    def test_where_windows_refuses_the_python_of_that_line_the_signed_application_is_offered(self):
        asks = "Install Hermes Agent now (4.6 GB)?"
        self.fresh(0)
        out = self.on_windows(app_control.ON, "Yes.", None, None)
        self.assertEqual(self.ran, [["/found/powershell", "-NoProfile", "-Command", SIGNED]])
        self.assertEqual(self.person.questions, [asks, SIGN_IN, LETS_LOOK])
        self.assertInOrder(out, [
            "or a key of a provider. Smart App Control is on here, and with it Windows refuses the "
            "Python that Hermes's installer brings. The application of the same makers is signed, "
            f"and runs.\nAfter a yes JobOS installs it for you with this line ({PAGE}), which "
            "fetches 1.8 GB. It takes from three minutes to half an hour, and about 4.6 GB of the "
            f"disk:\n\n    {SIGNED}\n", asks])
        self.assertNotIn(IN_POWERSHELL, out)

    def test_the_application_needs_more_room(self):
        self.room = 9599
        out = self.on_windows(app_control.ON)
        self.assertIn("There is too little room to install Hermes Agent here: it takes about 4.6 "
                      "GB, 9.6 GB are free", out)
        self.room = 9600
        self.on_windows(app_control.ON, None)
        self.assertEqual(self.person.questions, ["Install Hermes Agent now (4.6 GB)?"])


class WhatToAsk(WhereThereIsNone):
    """The last lines, where an agent has the recordings by then."""

    HOUR, CALL = "  What did I do in the last hour?\n", "  What was said in my last call?\n"

    def screen(self, at):
        return f"  What stood on my screen at {at}?\n"

    def test_three_questions_are_the_last_lines_where_one_of_them_can_answer(self):
        self.has("cursor", "vscode")
        self.shown = test_setup.NOW + 3
        out, _ = self.setup("All of them.")
        at = test_setup.clock_time(test_setup.T0 + 120, "%H:%M")
        self.assertTrue(out.endswith(
            "\n\nNow you can ask in a new chat of Cursor (Grok Build) or VS Code, for example:\n"
            f"{self.HOUR}{self.CALL}{self.screen(at)}"), out)

    def test_nothing_is_asked_of_an_agent_that_has_none(self):
        self.has("cursor")
        self.shown = test_setup.NOW
        out, _ = self.setup(None)
        self.assertNotIn("you can ask", out)
        self.assertNotIn(self.HOUR, out)

    def test_before_a_recording_is_there_the_lines_say_so_and_name_no_time(self):
        self.is_there = True
        out, _ = self.setup("Yes.")
        self.assertTrue(out.endswith(
            "\n\nOnce a recording has arrived, you can ask on JobOS's page, in its view Ask "
            "(`jobos server page --open`), or in a new chat of Hermes Agent (`hermes` in a new "
            f"terminal), for example:\n{self.HOUR}{self.CALL}"), out)

    def test_the_page_is_named_for_hermes_alone_because_it_asks_no_other_agent(self):
        flow = setup.Setup(test_setup.Person([]), self.starts)
        for readers, page in ((["cursor", "hermes"], True), (["cursor", "vscode"], False)):
            flow.readers = readers
            with self.subTest(readers=readers):
                self.assertEqual("its view Ask" in flow.where_to_ask(), page)
                self.assertIn("a new chat of Cursor (Grok Build) or ", flow.where_to_ask())

    def test_a_hermes_that_is_not_signed_in_answers_once_it_is(self):
        self.shown = test_setup.NOW
        out, _ = self.setup("Yes.", "No.", "Yes.")
        self.assertIn("\n\nOnce Hermes Agent is signed in (`jobos hermes sign-in`), you can ask on "
                      "JobOS's page, in its view Ask (`jobos server page --open`), or in a new "
                      "chat of Hermes Agent (`hermes` in a new terminal), for example:\n", out)
        flow = setup.Setup(self.person, self.starts)
        flow.readers, flow.signed_in = ["hermes"], False
        with contextlib.redirect_stdout(io.StringIO()) as out:
            flow.what_to_ask()
        self.assertTrue(out.getvalue().startswith(
            "\nOnce a recording has arrived and Hermes Agent is signed in (`jobos hermes "
            "sign-in`), you can ask on JobOS's page, "), out.getvalue())

    def test_they_come_behind_the_last_question_and_before_the_words(self):
        """On Windows the words go on in a window that waits for the end of the setup."""
        self.has("cursor")
        with mock.patch.object(setup.Setup, "look_for_newer", lambda flow: print("A question.")), \
                mock.patch.object(setup.Setup, "finish_words", lambda flow: print("The words.")):
            out, _ = self.setup("Yes.")
        self.assertInOrder(out, ["jobos server page", "\nA question.\n", self.HOUR])
        self.assertTrue(out.endswith(f"{self.CALL}The words.\n"), out)

    deliver = test_setup.OnOneComputer.deliver

    @unittest.skipUnless(test_setup.FFMPEG, "needs ffmpeg")
    def test_the_time_is_one_that_the_first_recording_has(self):
        self.has("cursor")
        self.clock.after(200, lambda: self.deliver(test_setup.NOW + 3))
        with mock.patch.object(setup.Setup, "first_recording", WAITS):
            code, out, _ = self.first_run([None, None, "Yes."], job="Acme Ltd")
        self.assertEqual(code, 0)
        self.assertInOrder(out, ["This is your screen as it was recorded at ", "Now you can ask", (
            self.screen(test_setup.clock_time(test_setup.T0 + 120, "%H:%M")))])

    def test_it_is_a_whole_minute_or_else_the_second_at_which_it_began(self):
        t0, ends = test_setup.T0, test_setup.T0 + setup.ring.PERIOD
        for start, at, form in ((t0, t0, "%H:%M"), (t0 + 1, t0 + 60, "%H:%M"),
                                (ends - 60, ends - 60, "%H:%M"), (ends - 59, ends - 59, "%H:%M:%S"),
                                (ends - 1, ends - 1, "%H:%M:%S")):
            with self.subTest(start=start - t0):
                self.assertEqual(setup._recorded_time(start), test_setup.clock_time(at, form))


for _name in dir(WhereThereIsNone):     # which are run in their own class
    if _name.startswith("test_"):
        setattr(WhatToAsk, _name, None)


class WhatTheInstallerNeeds(unittest.TestCase):
    def lacks(self, system, tools=AssertionError, **found):
        """What is missing where `found` has the programs. `tools` is whether Apple's command line
        tools are there, for which nobody asks where it is an error."""
        said = {"side_effect": tools} if tools is AssertionError else {"return_value": tools}
        with mock.patch.object(shutil, "which", found.get), \
                mock.patch.object(macos_build, "_has_tools", **said):
            return hermes.lacking(system)

    def test_git_and_curl_are_looked_for_by_name(self):
        both = {"git": "/usr/bin/git", "curl": "/usr/bin/curl"}
        self.assertEqual(self.lacks("linux", **both), [])
        self.assertEqual(self.lacks("linux", curl="/usr/bin/curl"), ["git"])
        self.assertEqual(self.lacks("linux", git="/usr/bin/git"), ["curl"])
        self.assertEqual(self.lacks("linux"), ["git", "curl"])

    def test_on_windows_the_installer_brings_its_own(self):
        self.assertEqual(self.lacks("win32"), [])

    def test_the_git_of_a_mac_is_one_only_with_apples_tools(self):
        """Without them it opens a window of Apple's. The installer has Homebrew install one."""
        mac = {"git": "/usr/bin/git", "curl": "/usr/bin/curl"}
        self.assertEqual(self.lacks("darwin", tools=True, **mac), [])
        self.assertEqual(self.lacks("darwin", tools=False, **mac), ["git"])
        self.assertEqual(self.lacks("darwin", brew="/opt/homebrew/bin/brew", **mac), [])
        self.assertEqual(self.lacks("darwin", **{**mac, "git": "/opt/homebrew/bin/git"}), [])


class InTheTerminal(unittest.TestCase):
    """What the setup runs for the person has the terminal to itself."""

    def test_the_status_is_that_of_the_program_and_its_output_goes_past_jobos(self):
        code = ("from jobos import hermes; import sys; print(hermes.in_terminal("
                "[sys.executable, '-c', 'print(5); raise SystemExit(7)']))")
        done = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True,
                              cwd=Path(__file__).resolve().parents[1])
        self.assertEqual((done.stdout.split(), done.stderr), (["5", "7"], ""))

    def test_a_ctrl_c_is_the_programs_and_a_second_one_ends_it(self):
        """It has the first from the terminal itself, and can have something to take back. No wait
        is without an end: Windows would let nobody hear a Ctrl-C until the program is over."""
        class Child:
            returncode, waits = None, ()

            def poll(self):
                return self.returncode

            def wait(self, seconds):
                happens, *self.waits = self.waits
                if happens is None:
                    raise subprocess.TimeoutExpired("a", seconds)
                if happens is KeyboardInterrupt:
                    raise happens
                self.returncode = happens

        def end(child):
            child.returncode = -15

        for waits, status, ended in (([None, KeyboardInterrupt, None, 130], 130, 0),
                                     ([KeyboardInterrupt, None, KeyboardInterrupt], -15, 1)):
            with self.subTest(waits=waits):
                child = Child()
                child.waits = waits
                with mock.patch.object(subprocess, "Popen", return_value=child) as started, \
                        mock.patch.object(talk, "end_gently", side_effect=end) as ending:
                    self.assertEqual(hermes.in_terminal(["a", "b"]), status)
                started.assert_called_once_with(["a", "b"])
                self.assertEqual((child.waits, ending.call_count), ([], ended))

    def test_a_program_that_cannot_be_started_is_one_that_did_not_end_well(self):
        """The program is named, also where the system does not name it, as on Windows."""
        unnamed = FileNotFoundError(2, "The system cannot find the file specified")
        for start in (subprocess.Popen, mock.Mock(side_effect=unnamed)):
            err = io.StringIO()
            with self.subTest(start=start), mock.patch.object(subprocess, "Popen", start), \
                    contextlib.redirect_stderr(err):
                self.assertNotEqual(
                    hermes.in_terminal([str(Path(__file__).parent / "not there")]), 0)
            self.assertRegex(err.getvalue(), r"\Ajobos: .*not there.*\n\Z")


if __name__ == "__main__":
    unittest.main()
