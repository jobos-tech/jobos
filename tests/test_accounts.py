"""`jobos hermes sign-in` and `sign-out`, with stand-ins for Hermes and for Claude's program."""

import contextlib
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos import accounts, files
from tests import forked
from tests.fake_accounts import CHATGPT, CLAUDE, CLAUDE_PAGE, DEVICE, GROK
from tests.test_accounts_look import SIGNED_IN, WHO, Case
from tests.test_talk import WAIT, alive

ROOT = Path(__file__).resolve().parent.parent
COMMAND = ("import subprocess, sys; from tests import forked; "
           "subprocess.Popen = forked.popen('fake_accounts.py'); "
           "from jobos import accounts, cli; {}; sys.exit(cli.main(sys.argv[1:]))")
ON_A_TERMINAL = unittest.skipIf(
    files.WINDOWS, "JobOS reads these sign-ins at a pseudo-terminal: Python has none on Windows")

OPENS = {
    "chatgpt": "Open https://auth.openai.com/codex/device and enter the code ABCD-12345 there.",
    "grok": ("Open https://accounts.x.ai/oauth2/device?user_code=ABCD-1234 and enter the code "
             "ABCD-1234 there.")}
SHOW = ("Show the person the next lines at once, and leave this command running. It ends by "
        "itself, after twenty minutes at the latest.")
QUESTION = "The agent is asked one short question now, which uses a little of the plan."
NO_PLAN = ("is set to none of the three plans. A sign-in to one of them can be there all the same. "
           "To end it, name the plan: chatgpt, claude or grok. For ChatGPT:\n"
           "jobos hermes sign-out chatgpt")


class Quick(Case):
    """The computer of the other tests, whose stand-ins start at once."""

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(subprocess, "Popen", forked.popen("fake_accounts.py")))


class Signing(Quick):
    def setUp(self):
        super().setUp()
        self.left = []
        self.addCleanup(self.end_what_was_left)

    def end_what_was_left(self):
        for pid in self.left + [pid for pair in self.all_started() for pid in pair]:
            if alive(pid):
                try:
                    os.kill(pid, signal.SIGTERM)
                except OSError:
                    # One that the program has just ended can go between the look and the signal.
                    if alive(pid):
                        raise

    def command(self, *words, first="pass", **more):
        """Start `jobos hermes ...` as a program of its own, which runs the statement `first`
        before. It finds the stand-ins on its `PATH`."""
        self.world.install("hermes")
        started = subprocess.Popen(
            [sys.executable, "-c", COMMAND.format(first), "hermes", *words], cwd=self.tmp,
            env={**os.environ, "PYTHONPATH": str(ROOT), "TMPDIR": str(self.tmp / "tmp")},
            **{"stdin": subprocess.DEVNULL, "stdout": subprocess.PIPE, "stderr": subprocess.PIPE,
               "encoding": "utf-8", **more})
        self.left.append(started.pid)

        def end():
            if started.poll() is None:
                started.kill()
            started.communicate()
        self.addCleanup(end)
        return started

    def line_of(self, started, begins):
        """The next line of a command that begins so."""
        for line in started.stdout:
            if line.startswith(begins):
                return line.rstrip("\n")
        self.fail(f"no line began with {begins!r}: {started.stderr.read()}")

    def is_waiting(self, begins):
        """Whether the program that waits now, or waited last, was called with these words."""
        try:
            return json.loads((self.tmp / "waits.json").read_text()).startswith(begins)
        except (FileNotFoundError, PermissionError):
            return False

    def waits(self, begins):
        """Wait until the program waits that was called with these words."""
        until = time.monotonic() + WAIT
        while not self.is_waiting(begins):
            self.assertLess(time.monotonic(), until, f"`{begins}` does not wait")
            time.sleep(0.02)

    def is_gone(self, *pids):
        until = time.monotonic() + WAIT
        while any(alive(pid) for pid in pids):
            self.assertLess(time.monotonic(), until, f"of {pids} one still runs")
            time.sleep(0.02)

    def programs(self):
        """The numbers of all the programs that were called."""
        return [int(path.stem.partition("-")[2]) for path in (self.tmp / "calls").glob("*.json")]

    def all_started(self):
        """Of each program that has started another one, its number and that of the other."""
        return [json.loads(files.patiently(path.read_text))
                for path in sorted((self.tmp / "started").glob("*.json"))]

    def started(self):
        """The numbers of the program that waited last and of the one that it started."""
        return self.all_started()[-1]

    def changes(self, agent="default"):
        """The calls that changed the settings of an agent, in their order."""
        begins = f"-p {agent} config "
        return [call.removeprefix(begins) for call in self.world.calls()
                if call.startswith((f"{begins}set ", f"{begins}unset "))]

    def trials(self):
        """What followed the question in each question to the agent, but for the file."""
        return [re.sub(r"--usage-file \S+ ?", "", call.partition(" -z ")[2]).strip()
                for call in self.world.calls() if " -z " in call]

    ASKED = "Answer with the word ready. -t todo"


class Questions(Signing):
    """What a program is asked that says something and ends."""

    def test_a_program_that_does_not_answer_is_ended_with_all_it_started(self):
        """`hermes` can be a small program that starts the real one, as on Windows."""
        self.world.set(settings={"model.provider": CHATGPT, "model.default": "a-model"})
        self.world.play(starts=True, hangs=["auth status"])
        with mock.patch.object(accounts, "ASK_SECONDS", 5):
            self.assertIn("could not be asked: it did not answer within 5 seconds.",
                          self.jobos("account")[1])
        self.is_gone(*self.started())

    def test_an_npm_that_names_no_whole_path_is_not_heeded(self):
        self.world.install("npm")
        elsewhere = self.tmp / "elsewhere"
        self.world.install("claude", elsewhere if files.WINDOWS else elsewhere / "bin")
        self.world.play(npm=str(elsewhere))
        self.assertIsNotNone(accounts._claude_of_npm())
        with contextlib.chdir(elsewhere):
            for said in ("", "."):
                with self.subTest(said=said):
                    self.world.play(npm=said)
                    self.assertIsNone(accounts._claude_of_npm())

    def test_which_inputs_can_still_bring_something(self):
        """The input of a command is an open file, and nobody tells whether a code will come."""
        file = self.tmp / "a file"
        file.write_text("a-code")
        with open(os.devnull, "rb") as nothing, open(file, "rb") as something:
            self.assertTrue(accounts._brings_nothing(nothing.fileno()))
            self.assertFalse(accounts._brings_nothing(something.fileno()))
        ours, its = os.pipe()
        self.assertFalse(accounts._brings_nothing(ours), "an open pipe that is empty")
        os.write(its, b"a-code")
        os.close(its)
        self.assertFalse(accounts._brings_nothing(ours), "what was written before the end")
        os.read(ours, 100)
        self.assertTrue(accounts._brings_nothing(ours), "a closed pipe that is empty")
        os.close(ours)
        self.assertTrue(accounts._brings_nothing(ours), "no open file at all")

    @unittest.skipIf(files.WINDOWS, "there no program is given a socket or a pseudo-terminal")
    def test_a_socket_and_a_terminal_can_bring_something_until_they_are_closed(self):
        """Some programs that run others give them a socket for a pipe."""
        ours, its = socket.socketpair()
        with ours, its:
            self.assertFalse(accounts._brings_nothing(ours.fileno()))
            its.close()
            self.assertTrue(accounts._brings_nothing(ours.fileno()))
        import pty
        for end in (ends := pty.openpty()):
            self.addCleanup(os.close, end)
        self.assertFalse(accounts._brings_nothing(ends[1]))


@ON_A_TERMINAL
class SignIn(Signing):
    """A sign-in without a terminal, as an AI agent or any program runs it."""

    def setUp(self):
        super().setUp()
        self.world.approve()

    def ends(self, *words, status=1):
        """Run a sign-in that is to end so, and return what stands on its standard error."""
        code, out, err = self.jobos("sign-in", *words)
        self.assertEqual(code, status, out + err)
        self.assertTrue(err.startswith("jobos: "), err)
        return err.removeprefix("jobos: ").rstrip("\n")

    def signs_in(self, *words):
        """Run a sign-in that succeeds, and return the lines of what it said."""
        code, out, err = self.jobos("sign-in", *words)
        self.assertEqual((code, err), (0, ""), out)
        return out.splitlines()

    def test_what_is_said_from_the_beginning_to_the_end(self):
        self.assertEqual(self.signs_in("chatgpt"), [
            f"Signing the Hermes agent at {self.home} in to ChatGPT. You approve this on OpenAI's "
            "own page. JobOS sees no password and keeps no sign-in.",
            SHOW,
            OPENS["chatgpt"],
            "",
            "Waiting for sign-in... (press Ctrl+C to cancel)",
            'Added openai-codex OAuth credential #1: "openai-codex-oauth-1"',
            f"Signed in to ChatGPT, on the plan Plus. {QUESTION}",
            f"The Hermes agent at {self.home} answers on your ChatGPT plan now, with the model "
            "gpt-6-sol. `hermes model` chooses another one. `jobos hermes account` says at any "
            "time what the agent runs on, and `jobos hermes sign-out` signs it out."])

    def test_what_is_said_of_grok(self):
        self.assertEqual(self.signs_in("grok"), [
            f"Signing the Hermes agent at {self.home} in to Grok. You approve this on xAI's own "
            "page. JobOS sees no password and keeps no sign-in.",
            SHOW,
            OPENS["grok"],
            "Waiting for approval (polling every 5s)...",
            'Added xai-oauth OAuth credential #1: "xai-oauth-oauth-1"',
            f"Signed in to Grok. xAI does not tell Hermes which plan this is. {QUESTION}",
            f"The Hermes agent at {self.home} answers on your Grok plan now, with the model "
            "grok-4.6. `hermes model` chooses another one. `jobos hermes account` says at any "
            "time what the agent runs on, and `jobos hermes sign-out` signs it out."])

    def test_a_plan_whose_word_nobody_knows_is_named_by_it_in_quotes(self):
        self.world.play(plan="edu_plus")
        self.assertEqual(self.signs_in("chatgpt")[-2], (
            f'Signed in to ChatGPT, on the plan "edu plus". {QUESTION}'))

    def test_the_code_is_passed_on_while_hermes_still_waits(self):
        (self.tmp / "go").unlink()
        started = self.command("sign-in", "chatgpt")
        self.assertEqual(self.line_of(started, "Open "), OPENS["chatgpt"])
        self.waits("auth add openai-codex")
        self.assertIsNone(started.poll())
        self.world.approve()
        self.assertIn("answers on your ChatGPT plan now", self.line_of(started, "The Hermes"))
        self.assertEqual(started.wait(WAIT), 0)

    def test_each_plan_is_signed_in_by_its_own_command_and_no_other(self):
        for word, provider in (("chatgpt", CHATGPT), ("grok", GROK)):
            self.signs_in(word, "--yes")
            self.assertIn(f"-p default auth add {provider}", self.world.calls())
        calls = " ".join(self.world.calls())
        self.assertNotIn("setup-token", calls)
        self.assertNotIn(" anthropic", calls)
        self.assertEqual(self.world.calls("claude"), [])

    def test_lines_that_are_not_understood_are_passed_on_as_they_came(self):
        """A new wording of Hermes costs the one sentence that JobOS makes of it."""
        lines = ["Please visit https://auth.openai.com/other", "  and type ABCD-12345 there."]
        self.world.play(shows="\n".join(lines))
        said = self.signs_in("chatgpt")
        self.assertEqual(said[2:4], lines)
        self.assertFalse([line for line in said if line.startswith("Open ")])

    def test_lines_that_are_not_understood_are_passed_on_while_hermes_waits(self):
        (self.tmp / "go").unlink()
        self.world.play(shows="Please visit https://auth.openai.com/other")
        started = self.command("sign-in", "chatgpt")
        self.assertEqual(self.line_of(started, "Please"),
                         "Please visit https://auth.openai.com/other")
        self.assertIsNone(started.poll())
        self.world.approve()
        self.assertEqual(started.wait(WAIT), 0)

    def test_an_address_on_another_host_is_not_shown_as_the_place_to_sign_in(self):
        for address in ("https://openai.com.example.com/device", "http://auth.openai.com/device",
                        "https://auth.openai.com@example.com/device",
                        "https://notopenai.com/device"):
            with self.subTest(address=address):
                self.world.play(shows=DEVICE[CHATGPT].replace(
                    "https://auth.openai.com/codex/device", address))
                self.assertFalse([line for line in self.signs_in("chatgpt")
                                  if line.startswith("Open ")])
                self.world.set(settings={"model.provider": "auto"}, logins={CHATGPT: []})

    # Which provider answers, and with which model

    def test_an_agent_without_a_provider_is_set_to_the_plan_before_the_question(self):
        """Hermes answers no question for an agent that has no provider."""
        self.signs_in("chatgpt")
        self.assertEqual(self.changes(), ["set model.provider openai-codex",
                                          "set model.default gpt-6-sol"])
        self.assertEqual(self.trials(), [self.ASKED])

    def test_the_model_that_answered_is_set_so_that_a_scheduled_job_has_one(self):
        self.world.play(trial={"model": "gpt-another"})
        self.assertIn("with the model gpt-another.", self.signs_in("chatgpt")[-1])
        self.assertEqual(self.world.settings()["model.default"], "gpt-another")

    def test_a_model_that_a_person_chose_for_this_plan_stays(self):
        self.world.set(settings={"model.provider": CHATGPT, "model.default": "gpt-chosen"})
        self.assertIn("with the model gpt-chosen.", self.signs_in("chatgpt")[-1])
        self.assertEqual((self.changes(), self.trials()), ([], [self.ASKED]))

    def test_a_plan_that_was_set_under_another_name_brings_no_question(self):
        """It stays as it was typed. For another plan it is asked about, by its own name."""
        self.world.set(settings={"model.provider": "codex", "model.default": "gpt-chosen"})
        self.assertIn("with the model gpt-chosen.", self.signs_in("chatgpt")[-1])
        self.assertEqual((self.changes(), self.trials()), ([], [self.ASKED]))
        self.assertEqual(self.ends("grok"), (
            "The agent is set to the provider openai-codex now. --yes has it answer on your Grok "
            "plan in its place."))

    def test_a_missing_model_is_all_that_is_written_where_the_plan_was_set(self):
        self.world.set(settings={"model.provider": GROK})
        self.signs_in("grok")
        self.assertEqual(self.changes(), ["set model.default grok-4.6"])

    def test_a_model_that_was_chosen_for_another_road_is_replaced(self):
        self.world.set(settings={"model.provider": "auto", "model.default": "of-another"})
        self.signs_in("chatgpt")
        self.assertEqual(self.trials(), [f"{self.ASKED} -m gpt-6-sol"])
        self.assertEqual(self.world.settings()["model.default"], "gpt-6-sol")

    def test_no_setting_is_written_before_the_agent_has_answered_on_the_plan(self):
        """Naming another provider drops the address of the one before it, for good."""
        before = {"model.provider": "custom", "model.default": "local",
                  "model.base_url": "https://example.com/v1"}
        self.world.set(settings=before)
        self.world.play(trial={"status": 2, "completed": False, "says": "Error: no answer"})
        self.assertIn("The agent is left as it was.", self.ends("chatgpt", "--yes"))
        self.assertEqual((self.changes(), self.world.settings()), ([], before))
        self.world.play(trial={})
        self.signs_in("chatgpt", "--yes")
        self.assertEqual(self.trials()[-1], f"{self.ASKED} --provider openai-codex -m gpt-6-sol")
        self.assertEqual(self.changes(), ["set model.default gpt-6-sol",
                                          "set model.provider openai-codex"])
        calls = self.world.calls()
        self.assertLess(max(calls.index(call) for call in calls if " -z " in call),
                        calls.index("-p default config set model.default gpt-6-sol"))

    def test_what_was_written_is_taken_back_where_the_trial_fails(self):
        self.world.play(trial={"status": 2, "completed": False, "says": "Error: no answer"})
        for before in ({}, {"model.provider": "auto", "model.default": "one"}):
            with self.subTest(before=before):
                self.world.set(settings=before)
                self.assertIn("The agent is left as it was.", self.ends("chatgpt"))
                self.assertEqual(self.world.settings(), before)
                self.assertIn("set model.provider openai-codex", self.changes())
        # An empty setting says no more than none, and it is not written anew.
        self.world.set(settings={"model.provider": ""})
        self.ends("chatgpt")
        self.assertNotIn("model.provider", self.world.settings())

    def test_a_setting_that_cannot_be_taken_back_is_named(self):
        self.world.play(trial={"status": 2, "completed": False, "says": "Error: no answer"},
                        fails={"config unset": "Error: the disk is full"})
        said = self.ends("chatgpt")
        self.assertNotIn("left as it was", said)
        self.assertIn("The agent's setting `model.provider` could not be taken back: Error: the "
                      "disk is full.", said)

    def test_what_was_written_is_taken_back_where_the_model_cannot_be_written(self):
        self.world.play(fails={"config set model.default": "Error: the disk is full"})
        self.assertIn("Error: the disk is full", self.ends("chatgpt"))
        self.assertEqual(self.world.settings(), {})

    def test_the_question_leaves_no_file(self):
        self.signs_in("chatgpt")
        self.assertEqual(list((self.tmp / "tmp").iterdir()), [])

    # What was there before

    def test_another_account_is_not_signed_in_where_one_holds(self):
        self.world.set(logins=SIGNED_IN)
        said = self.signs_in("chatgpt")
        self.assertEqual(said[1], f"Hermes is signed in to ChatGPT already. {QUESTION}")
        self.assertEqual(len(said), 3)
        self.assertFalse([call for call in self.world.calls() if "auth add" in call])
        self.assertEqual(self.world.settings()["model.provider"], CHATGPT)

    def test_a_named_agent_is_signed_in_through_the_default_one(self):
        """There is one sign-in for all agents, and each of them finds it. Hermes warns that OpenAI
        ends the older of two of one account."""
        self.world.agent("second")
        said = self.signs_in("chatgpt", "--profile", "second")
        home = self.world.agent("second")
        self.assertEqual(said[0], (
            f"Signing the Hermes agent at {home} in to ChatGPT. The sign-in is kept with the "
            "default agent, where all agents of this computer find it. You approve this on "
            "OpenAI's own page. JobOS sees no password and keeps no sign-in."))
        self.assertEqual(said[-1], (
            f"The Hermes agent at {home} answers on your ChatGPT plan now, with the model "
            "gpt-6-sol. `hermes -p second model` chooses another one. `jobos hermes account "
            "--profile second` says at any time what the agent runs on, and `jobos hermes "
            "sign-out --profile second` signs it out."))
        self.assertIn("-p default auth add openai-codex", self.world.calls())
        self.assertEqual((self.world.settings(), self.world.settings("second")), (
            {}, {"model.provider": CHATGPT, "model.default": "gpt-6-sol"}))

    def test_an_old_sign_in_of_a_named_agent_that_goes_before_the_new_one_is_named(self):
        """Hermes asks for the default agent's sign-in only where an agent has none at all."""
        old = {CHATGPT: [{"who": WHO, "ended": "The grant was revoked. Run `hermes auth`."}]}
        self.world.set("second", logins=old)
        self.assertEqual(self.ends("chatgpt", "--profile", "second"), (
            "You are signed in to ChatGPT with the default agent, but this agent has an older "
            "sign-in of its own, which goes before it: The grant was revoked. The agent is left "
            "as it was. To take the older one out: jobos hermes sign-out chatgpt --profile "
            "second, and then jobos hermes sign-in chatgpt --profile second"))
        self.assertEqual((self.world.settings("second"), self.trials()), ({}, []))

    def test_a_provider_that_steps_in_is_named_by_account_and_at_the_end_of_a_sign_in(self):
        self.world.set(settings={"fallback_providers": [{"provider": "openrouter"}]})
        steps_in = ("Where the plan does not answer, Hermes goes on with openrouter, which is set "
                    "for that. It can be charged by use.")
        self.assertTrue(self.signs_in("chatgpt")[-1].endswith(f"signs it out. {steps_in}"))
        self.assertIn(steps_in, self.jobos("account")[1])

    # Every other ending

    def test_nothing_is_asked_without_a_terminal(self):
        with mock.patch("builtins.input", side_effect=AssertionError("a question was asked")):
            self.assertEqual(self.ends(status=2), (
                "Name the plan: jobos hermes sign-in chatgpt, claude or grok."))
            self.world.set(settings={"model.provider": "openrouter"})
            self.assertEqual(self.ends("chatgpt"), (
                "The agent is set to the provider openrouter now. --yes has it answer on your "
                "ChatGPT plan in its place."))
            self.assertEqual(self.changes(), [])
            self.assertFalse([call for call in self.world.calls() if "auth" in call])
            self.signs_in("chatgpt", "--yes")
        self.assertEqual(self.world.settings()["model.provider"], CHATGPT)

    def test_an_answer_of_another_provider_is_no_success(self):
        self.world.play(trial={"provider": "openrouter", "model": "one"})
        self.assertEqual(self.ends("grok"), (
            "You are signed in to Grok, but the provider openrouter answered in its place. The "
            "agent is left as it was."))
        self.assertEqual(self.world.settings(), {})

    def test_a_question_that_gets_no_answer(self):
        self.world.play(trial={"status": 2, "completed": False, "says": "Error: no answer"})
        said = ("You are signed in to ChatGPT, but the agent got no answer on it: Error: no "
                "answer. The agent is left as it was.")
        self.assertEqual(self.ends("chatgpt"), said)
        # The second time the sign-in was there already, and it can be the reason.
        self.assertEqual(self.ends("chatgpt"), (
            f"{said} This sign-in was there before. To make a new one: jobos hermes sign-out "
            "chatgpt, and then jobos hermes sign-in chatgpt"))
        for trial in ({"status": 0, "completed": False}, {"status": 1, "completed": True}):
            self.world.play(trial={"says": "Error: no answer", **trial})
            self.assertIn("got no answer on it: Error: no answer.", self.ends("chatgpt"))

    def test_why_there_is_no_answer_is_what_hermes_wrote_of_it(self):
        """What Hermes prints then ends with a line that gives no reason."""
        self.world.play(trial={
            "status": 2, "completed": False, "failure": "HTTP 401: Incorrect API key provided.",
            "says": "ChatGPT rejected your sign-in, so the model can't be reached.\n\nProvider "
                    "said: HTTP 401: Incorrect API key provided.\n\nYour request was not "
                    "processed. Send it again if you still want me to carry it out."})
        self.assertEqual(self.ends("chatgpt"), (
            "You are signed in to ChatGPT, but the agent got no answer on it: HTTP 401: Incorrect "
            "API key provided. The agent is left as it was."))

    def test_a_sign_in_that_got_no_answer_can_be_ended(self):
        """The settings went back, so they name no plan, and the account is signed in all the
        same."""
        self.world.play(trial={"status": 2, "completed": False, "says": "Error: HTTP 403"})
        self.assertIn("You are signed in to Grok, but the agent got no answer", self.ends("grok"))
        status, out, err = self.jobos("sign-out")
        self.assertEqual((status, err), (0, ""))
        self.assertTrue(out.endswith(f"{NO_PLAN}\n"), out)
        self.assertIn("is signed out of Grok and has no account set now.",
                      out := self.jobos("sign-out", "grok")[1])
        self.assertIn("To sign it in again: ", out)
        self.assertIn("To sign it in: ", self.jobos("sign-out", "grok")[1])

    def test_an_answer_of_which_hermes_does_not_say_who_gave_it_is_no_success(self):
        for trial in ({"model": None}, {"provider": None}, {"completed": None}):
            with self.subTest(trial=trial):
                self.world.play(trial=trial)
                self.assertIn("got no answer on it: Hermes did not say who answered. The agent is "
                              "left as it was.", self.ends("chatgpt"))
                self.assertEqual(self.world.settings(), {})

    def test_a_program_that_cannot_be_started_is_said_as_a_sentence(self):
        with mock.patch.object(accounts.talk, "Program", side_effect=FileNotFoundError(
                2, "No such file or directory", "/opt/hermes")):
            self.assertEqual(self.ends("chatgpt"), (
                "/opt/hermes cannot be used: No such file or directory. Nothing was changed."))

    def test_a_grok_plan_that_xai_refuses_is_told_what_does_work(self):
        said = ("xAI refuses some plans here although the sign-in works. An API key of xAI does "
                "work. It is charged by use, and `hermes model` sets it up.")
        self.world.play(trial={"status": 2, "completed": False, "says": "Error: HTTP 403"})
        self.assertEqual(self.ends("grok"), (
            "You are signed in to Grok, but the agent got no answer on it: Error: HTTP 403. The "
            f"agent is left as it was. {said}"))
        self.assertNotIn("xAI", self.ends("chatgpt"))
        self.world.play(trial={"status": 2, "completed": False, "says": "Send it again.",
                               "failure": "HTTP 403: Your plan has no access."})
        self.assertTrue(self.ends("grok").endswith(said))
        self.world.play(trial={"status": 2, "completed": False, "says": "Error: no answer"})
        self.assertNotIn("xAI", self.ends("grok"))

    def test_an_agent_that_got_no_answer_is_not_said_to_answer(self):
        """The plan was set before, so the settings name it still. `account` has asked for them and
        for the sign-in, and says no more than that."""
        self.world.set(settings={"model.provider": GROK, "model.default": "grok-4.6"},
                       logins={GROK: [{"who": WHO}]})
        self.world.play(trial={"status": 2, "completed": False, "says": "Error: HTTP 403"})
        self.assertIn("the agent got no answer on it: Error: HTTP 403.", self.ends("grok"))
        said = self.jobos("account")[1]
        self.assertIn("is set to your Grok plan, with the model grok-4.6, and is signed in", said)
        self.assertNotIn("answers", said)

    def test_a_sign_in_that_is_refused_says_why_and_how_to_start_anew(self):
        self.world.approve("refused")
        self.assertEqual(self.ends("chatgpt", "--yes"), (
            "The sign-in did not work: Login failed: The sign-in was refused on the provider's "
            "page. Nothing was changed. To start anew: jobos hermes sign-in chatgpt --yes"))
        self.assertEqual((self.world.settings(), self.trials()), ({}, []))

    def test_a_program_that_ends_well_without_a_sign_in_is_no_success(self):
        self.world.play(says={"auth add": "All is well."})
        self.assertEqual(self.ends("chatgpt"), (
            "The sign-in did not work: No credentials stored. Nothing was changed. To start anew: "
            "jobos hermes sign-in chatgpt"))

    def test_a_program_that_never_answers_is_ended_with_all_it_started(self):
        (self.tmp / "go").unlink()
        self.world.play(starts=True)
        with mock.patch.object(accounts, "SIGN_IN_SECONDS", 2):
            self.assertEqual(self.ends("chatgpt"), (
                "The sign-in was not approved in time and has ended. Nothing was changed. To "
                "start anew: jobos hermes sign-in chatgpt"))
        self.is_gone(*self.started())

    def test_a_question_that_is_never_answered_is_ended_with_all_it_started(self):
        self.world.play(starts=True, hangs=["-z"])
        with mock.patch.object(accounts, "TRIAL_SECONDS", 2):
            self.assertIn("got no answer on it: it did not answer within 2 seconds. The agent is "
                          "left as it was.", self.ends("chatgpt"))
        self.is_gone(*self.started())
        self.assertEqual(self.world.settings(), {})

    def test_an_api_key_that_is_stored_for_the_plan_is_not_taken_for_it(self):
        """The key would go before the sign-in, and the agent would be charged by use."""
        self.world.set("second", logins={CHATGPT: [{"who": "a-key", "kind": "api_key"}]})
        self.assertEqual(self.ends("chatgpt", "--profile", "second"), (
            "An API key is stored for ChatGPT, which is charged by use and not on a plan. Nothing "
            "was changed. To take the key out: hermes -p second auth remove openai-codex 1"))
        self.assertFalse([call for call in self.world.calls() if "auth add" in call])

    def test_ctrl_c_ends_the_program_and_leaves_the_agent_as_it_was(self):
        self.world.play(starts=True)
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            with self.subTest(signal=number):
                (self.tmp / "go").unlink(missing_ok=True)
                (self.tmp / "waits.json").unlink(missing_ok=True)
                started = self.command("sign-in", "chatgpt")
                self.waits("auth add")
                programs = self.started()
                started.send_signal(number)
                out, err = started.communicate(timeout=WAIT)
                self.assertEqual((started.returncode, err), (
                    130, "jobos: The sign-in was canceled. Nothing was changed.\n"), out)
                self.is_gone(*programs)
        self.assertEqual(self.world.settings(), {})

    def test_ctrl_c_during_the_question_says_that_the_sign_in_stays(self):
        self.world.play(starts=True, hangs=["-z"])
        for said in ("You are signed in to ChatGPT, and the question to the agent was canceled. "
                     "The agent is left as it was.",
                     "The sign-in was canceled. Nothing was changed."):     # it was there before
            (self.tmp / "waits.json").unlink(missing_ok=True)
            started = self.command("sign-in", "chatgpt")
            self.waits("-z ")
            self.assertEqual(self.world.settings(), {"model.provider": CHATGPT})
            started.send_signal(signal.SIGINT)
            out, err = started.communicate(timeout=WAIT)
            self.assertEqual((started.returncode, err), (130, f"jobos: {said}\n"), out)
            self.is_gone(*self.started())
            self.assertEqual(self.world.settings(), {})

    def test_ctrl_c_is_heard_while_hermes_answers_the_first_questions(self):
        """They are asked side by side, and Hermes has minutes for each of them."""
        self.world.play(hangs=["config get"])
        started = self.command("sign-in", "chatgpt")
        self.waits("config get")
        self.left += self.programs()
        started.send_signal(signal.SIGINT)
        out, err = started.communicate(timeout=WAIT)
        self.assertEqual((started.returncode, err), (
            130, "jobos: The sign-in was canceled. Nothing was changed.\n"), out)
        self.is_gone(*self.programs())

    def test_ctrl_c_right_after_the_sign_in_says_that_it_stays(self):
        """Hermes has not been asked yet who is signed in now."""
        self.world.approve()
        holds, first = accounts._SignIn._holds, [True]

        def asks(one):
            if first:
                first.pop()
                return holds(one)
            raise KeyboardInterrupt

        with mock.patch.object(accounts._SignIn, "_holds", asks):
            self.assertEqual(self.ends("chatgpt", status=130), (
                "You are signed in to ChatGPT, and the question to the agent was canceled. The "
                "agent is left as it was."))

    def test_ctrl_c_while_a_setting_is_taken_back_does_not_leave_it(self):
        """The sign-in has failed already, and it still says why."""
        self.world.approve()
        ask = accounts._Hermes.ask
        for plays, says in (
                ({"trial": {"status": 2, "says": "Error: no answer"}},
                 "Error: no answer. The agent is left as it was."),
                ({"trial": {}, "fails": {"config set model.default": "the file is locked"}},
                 "the file is locked. Nothing was changed.")):
            with self.subTest(says=says):
                ctrl_c = [KeyboardInterrupt]

                def asks(one, *words):
                    if ctrl_c and words[:2] == ("config", "unset"):
                        raise ctrl_c.pop()
                    return ask(one, *words)

                self.world.play(**plays)
                with mock.patch.object(accounts._Hermes, "ask", asks):
                    said = self.ends("chatgpt")
                self.assertEqual((self.world.settings(), ctrl_c), ({}, []), said)
                self.assertIn(says, said)

    def test_ctrl_c_that_the_program_takes_for_itself_cancels_the_sign_in(self):
        """A program can read the keys itself, and then nobody tells JobOS of a Ctrl-C."""
        self.world.approve("canceled")
        self.assertEqual(self.ends("chatgpt", status=130),
                         "The sign-in was canceled. Nothing was changed.")

    def test_a_command_that_is_to_outlive_its_terminal_does(self):
        """`nohup` has it heed no end of the terminal, and the sign-in goes on."""
        (self.tmp / "go").unlink()
        started = self.command("sign-in", "chatgpt", preexec_fn=lambda: signal.signal(
            signal.SIGHUP, signal.SIG_IGN))
        self.line_of(started, "Open ")
        started.send_signal(signal.SIGHUP)
        self.world.approve()
        self.assertIn("answers on your ChatGPT plan now", self.line_of(started, "The Hermes"))

    def test_a_secret_in_a_programs_output_is_in_no_message(self):
        token = "sk-" + "made-up-" * 6
        for play in ({"shows": f"a line with {token}\n{DEVICE[CHATGPT]}"},
                     {"fails": {"auth add": f"refused {token}"}},
                     {"trial": {"status": 2, "says": f"refused {token}"}},
                     {"fails": {"config get model.provider": f"refused {token}"}}):
            with self.subTest(play=play):
                self.world.set(logins={CHATGPT: []})
                self.world.play(**{"shows": "", "fails": {}, "trial": {}, **play})
                _, out, err = self.jobos("sign-in", "chatgpt")
                self.assertNotIn("made-up", out + err)
                self.assertIn("...", out + err)

    def test_every_ending_has_its_status(self):
        for status, play, words in (
                (2, {}, ()),
                (1, {"fails": {"config path": "Error: broken"}}, ("chatgpt",)),
                (1, {"fails": {"config get": "Error: broken"}}, ("chatgpt",)),
                (1, {"fails": {"auth status": "Error: broken"}}, ("chatgpt",)),
                (1, {"fails": {"auth add": "Error: broken"}}, ("chatgpt",)),
                (1, {"trial": {"status": 2}}, ("chatgpt",)),
                (0, {}, ("chatgpt",)), (0, {}, ("chatgpt",)), (2, {}, ("another",))):
            with self.subTest(play=play, words=words):
                self.world.play(**{"fails": {}, "trial": {}, **play})
                self.assertEqual(self.jobos("sign-in", *words)[0], status)
        with mock.patch.object(accounts, "hermes_command", return_value=None):
            status, _, err = self.jobos("sign-in", "chatgpt")
        self.assertEqual((status, err), (1, (
            "jobos: the `hermes` command was not found. Install Hermes Agent first "
            "(https://github.com/NousResearch/hermes-agent), then run this again.\n")))


class Claude(Signing):
    """The sign-in to Claude, which needs a plugin of Hermes's and Claude's own program. It works
    through pipes, on every system."""

    INSTALL = "plugins install claude-subscription-directsdk"
    LIMIT = ("When the plan's limit is reached, the agent stops until it resets and does not go on "
             "at the price of extra usage. To let it go on and pay, set `extra_usage` to `allow` "
             f"here:\n  hermes plugins config {CLAUDE}")
    EXTRA = f"plugins.entries.{CLAUDE}.settings.extra_usage"
    ADDED = ("The agent's settings are as they were. The plugin stays installed. While it is "
             "there, Hermes's provider anthropic does not use the sign-in of Claude's program. To "
             f"take it out: `hermes plugins remove {CLAUDE}`.")

    def setUp(self):
        super().setUp()
        self.world.install("claude")

    def ends(self, *words, status=1):
        code, out, err = self.jobos("sign-in", "claude", *words)
        self.assertEqual(code, status, out + err)
        return err.removeprefix("jobos: ").rstrip("\n")

    def is_ready(self, **auth):
        """The plugin is there and somebody is signed in, as after an earlier sign-in."""
        self.world.set(plugins={CLAUDE: "enabled"})
        self.world.claude(**auth)

    def installs(self):
        return [call for call in self.world.calls() if "plugins install" in call]

    def is_in_no_file(self, words):
        """Hold that no file of JobOS or of the agent has these words."""
        for path in [path for top in ("jobos", "tmp", "hermes")
                     for path in (self.tmp / top).rglob("*") if path.is_file()]:
            self.assertNotIn(words.encode(), path.read_bytes(), path)

    def test_what_is_said_from_the_beginning_to_the_end(self):
        self.world.approve()
        status, out, err = self.jobos("sign-in", "claude", "--yes")
        self.assertEqual((status, err), (0, ""))
        self.assertEqual(out, (
            f"Signing the Hermes agent at {self.home} in to Claude. You approve this on Claude's "
            "own page, and Claude's own program does the sign-in. JobOS sees no password and keeps "
            "no sign-in.\n"
            f"The plugin is installed in the agent at {self.home}.\n"
            f"{SHOW}\n"
            f"Open {CLAUDE_PAGE} and sign in there. If Claude then shows a code, type it into this "
            "command as one line.\n"
            "Paste code here if prompted > \n"
            "Login successful.\n"
            f"Signed in to Claude as {WHO}, on the plan Ultra. {self.LIMIT}\n"
            f"{QUESTION}\n"
            f"The Hermes agent at {self.home} answers on your Claude plan now, with the model "
            "sonnet. `hermes model` chooses another one. `jobos hermes account` says at any time "
            "what the agent runs on, and `jobos hermes sign-out` signs it out.\n"))
        self.assertEqual(self.changes(), [
            f"set {self.EXTRA} stop", f"set model.provider {CLAUDE}", "set model.default sonnet"])
        self.assertEqual(self.trials(), [f"{self.ASKED} -m sonnet"])

    def test_claude_is_signed_in_by_its_own_program_and_no_other(self):
        self.world.approve()
        self.assertEqual(self.jobos("sign-in", "claude", "--yes")[0], 0)
        self.assertEqual(self.world.calls("claude").count("auth login --claudeai"), 1)
        self.assertEqual(set(self.world.calls("claude")),
                         {"auth login --claudeai", "auth status"})
        calls = " ".join(self.world.calls())
        for wrong in ("setup-token", " anthropic", "auth add", "--force"):
            self.assertNotIn(wrong, calls)

    def test_a_code_that_is_typed_reaches_claude_and_no_output_or_file_of_jobos(self):
        started = self.command("sign-in", "claude", "--yes", stdin=subprocess.PIPE)
        self.assertEqual(self.line_of(started, "Open "), (
            f"Open {CLAUDE_PAGE} and sign in there. If Claude then shows a code, type it into this "
            "command as one line."))
        out, err = started.communicate("a-code#of-the-page\n", timeout=WAIT)
        self.assertEqual((started.returncode, err), (0, ""), out)
        self.assertIn(f"Signed in to Claude as {WHO}, on the plan Ultra.", out)
        self.assertNotIn("of-the-page", out)
        self.is_in_no_file("of-the-page")

    def test_whose_account_it_is_is_said_at_the_command_and_kept_in_no_file(self):
        self.world.approve()
        for words in (("sign-in", "claude", "--yes"), ("account",)):
            status, out, err = self.jobos(*words)
            self.assertEqual((status, err), (0, ""), out)
            self.assertIn(f"igned in {'to Claude ' if len(words) > 1 else ''}as {WHO}", out)
        self.is_in_no_file(WHO)

    def test_a_code_that_claude_refuses_ends_it_with_claudes_own_words(self):
        started = self.command("sign-in", "claude", "--yes", stdin=subprocess.PIPE)
        self.line_of(started, "Open ")
        _, err = started.communicate("another\n", timeout=WAIT)
        self.assertEqual((started.returncode, err), (1, (
            "jobos: The sign-in did not work: Login failed: The code another wasn't accepted. "
            f"{self.ADDED} To start anew: jobos hermes sign-in claude --yes\n")))
        self.assertEqual(self.world.settings(), {})

    def test_an_input_that_brings_nothing_does_not_end_the_sign_in_to_claude(self):
        """Where the browser is on the same computer, the sign-in ends without a code."""
        closed, its = os.pipe()
        os.close(its)
        self.addCleanup(os.close, closed)
        for name, stdin in (("nothing", subprocess.DEVNULL), ("a closed pipe", closed)):
            with self.subTest(input=name):
                self.world.claude(loggedIn=False)
                (self.tmp / "go").unlink(missing_ok=True)
                started = self.command("sign-in", "claude", "--yes", stdin=stdin)
                self.line_of(started, "Open ")
                time.sleep(0.5)         # at the end of its input the program ends at once
                self.assertIsNone(started.poll(), "the end of the input ended the sign-in")
                self.world.approve()
                out, err = started.communicate(timeout=WAIT)
                self.assertEqual((started.returncode, err), (0, ""), out)

    def test_where_claudes_program_is_signed_in_already_nobody_is_asked(self):
        self.is_ready()
        status, out, _ = self.jobos("sign-in", "claude")
        self.assertEqual(status, 0)
        self.assertIn(f"\nClaude's program on this computer is signed in already, as {WHO}. "
                      f"{self.LIMIT}\n{QUESTION}\n", out)
        self.assertEqual((set(self.world.calls("claude")), self.installs()),
                         ({"auth status"}, []))

    # Claude's program

    def test_a_claude_that_is_charged_by_use_is_refused_before_anything_is_installed(self):
        for auth, kind, where in (
                ({"authMethod": "api_key"}, "an API key", False),
                ({"authMethod": "api_key_helper"}, "a program that hands out API keys", True),
                ({"apiProvider": "bedrock"}, "another company's cloud", True)):
            with self.subTest(kind=kind):
                self.world.claude(**auth)
                first = (" This is set in Claude's settings or in the environment, and has to be "
                         "taken out there first.") if where else ""
                self.assertEqual(self.ends("--yes"), (
                    f"Claude's program on this computer is signed in with {kind}, which is charged "
                    f"by use and not on a plan.{first} Nothing was changed. To sign it in with "
                    "your plan in its place: claude auth login --claudeai"))
        self.assertEqual((self.installs(), self.changes()), ([], []))
        self.assertNotIn("auth login --claudeai", self.world.calls("claude"))

    def test_a_kind_that_hermes_alone_sees_is_refused_too(self):
        """What is set for the agent alone does not show in Claude's program as JobOS asks it."""
        self.is_ready()
        for words, kind in (("an Anthropic API key", "an API key"),
                            ("an API key helper", "a program that hands out API keys"),
                            ("the bedrock backend", "another company's cloud")):
            with self.subTest(words=words):
                self.world.play(says={"auth status": (
                    f"{CLAUDE}: Claude Code would sign in with {words}, which bills API usage "
                    "instead of your Claude subscription. Run `claude auth login`.")})
                self.assertIn(f"is signed in with {kind}, which is charged by use", self.ends())
        self.assertEqual((self.changes(), self.trials()), ([], []))

    def test_without_claudes_program_the_line_is_named_that_installs_it(self):
        self.world.install("claude").unlink()
        install = ("irm https://claude.ai/install.ps1 | iex" if files.WINDOWS
                   else "curl -fsSL https://claude.ai/install.sh | bash")
        shell = " in PowerShell" if files.WINDOWS else ""
        self.assertEqual(self.ends("--yes"), (
            "Signing in to Claude needs Claude's own program, and Hermes finds none on this "
            f"computer. Its makers install it{shell} with\n  {install}\nThen run this again: jobos "
            "hermes sign-in claude --yes"))
        self.assertEqual(self.installs(), [])

    def test_a_claude_that_only_npm_knows_is_named_and_not_used(self):
        """Hermes would not find it at the next question."""
        self.world.install("claude").unlink()
        self.world.install("npm")
        prefix = self.tmp / "npm"
        path = self.world.install("claude", prefix if files.WINDOWS else prefix / "bin")
        at = shutil.which("claude", path=path.parent)       # with the ending as Windows writes it
        self.world.play(npm=str(prefix))
        self.assertTrue(self.ends("--yes").startswith(
            f"Claude's program is at {at}, where npm put it. Hermes does not look there, so the "
            "agent would not find it. This installs it where Hermes looks"))
        self.assertEqual((self.world.calls("claude"), self.installs()), ([], []))
        self.world.play(npm=str(self.tmp / "empty"))
        self.assertTrue(self.ends().startswith("Signing in to Claude needs Claude's own program"))

    # The plugin

    def test_the_plugin_is_installed_only_after_a_yes(self):
        self.world.approve()
        without = ("Without the plugin Hermes has no road on which a Claude plan pays. Nothing was "
                   "changed.")
        self.assertEqual(self.ends(), f"{without} --yes installs it without a question.")
        with self.assertRaises(accounts.Stopped) as stopped:
            accounts.sign_in(accounts.Agent(None, self.home, "acme"), "claude",
                             Listens(plugin=False), lambda: False)
        self.assertEqual((stopped.exception.word, stopped.exception.text),
                         ("no_plugin", without))
        self.assertEqual((self.installs(), self.changes()), ([], []))
        self.assertEqual(self.jobos("sign-in", "claude", "--yes")[0], 0)
        self.assertEqual(self.installs(), [f"-p default {self.INSTALL}"])

    def test_a_finding_of_the_scan_is_not_forced(self):
        self.world.play(fails={"plugins install": "Blocked: the scan found something"})
        self.assertEqual(self.ends("--yes"), (
            "Hermes did not install the plugin: Blocked: the scan found something. To see all it "
            f"says, and to answer what it asks: hermes {self.INSTALL}"))
        self.assertEqual(self.installs(), [f"-p default {self.INSTALL}"])

    def test_an_installation_that_brings_no_plugin_is_none(self):
        self.world.play(says={"plugins install": "All is well."})
        self.assertIn("Hermes did not install the plugin: All is well. To see", self.ends("--yes"))

    def test_an_installation_that_fails_half_way_is_none(self):
        """The files of the plugin can be there although Hermes did not finish."""
        self.world.play(fails={"plugins install": "Error: the settings are locked"})
        plugin = accounts._SignIn._plugin
        with mock.patch.object(accounts._SignIn, "_plugin", autospec=True, side_effect=lambda one: (
                "enabled" if self.installs() else plugin(one))):
            self.assertIn("Hermes did not install the plugin: Error: the settings are locked. To "
                          "see", self.ends("--yes"))

    def test_ctrl_c_during_the_installation_says_whether_the_plugin_is_there(self):
        """Hermes can have put it in its place a moment before."""
        watched, plugin = accounts._SignIn._watched, accounts._SignIn._plugin
        failed = accounts.HermesFailed(("plugins", "list"), "Error: the list is locked")
        for name, installs, lists, stays in (
                ("before", False, None, "Nothing was changed."), ("after", True, None, self.ADDED),
                ("not told", False, ["", failed], self.ADDED),
                ("not waited for", False, ["", KeyboardInterrupt], self.ADDED)):
            def ends(one, *words):
                if installs:
                    watched(one, *words)
                raise KeyboardInterrupt

            with self.subTest(name), \
                    mock.patch.object(accounts._SignIn, "_watched", ends), \
                    mock.patch.object(accounts._SignIn, "_plugin", autospec=True,
                                      side_effect=lists or plugin):
                self.assertEqual(self.ends("--yes", status=130),
                                 f"The sign-in was canceled. {stays}")

    def test_an_installation_that_never_ends_is_ended_with_all_it_started(self):
        self.world.play(hangs=["plugins install"], starts=True)
        with mock.patch.object(accounts, "INSTALL_SECONDS", 4):
            self.assertIn("did not install the plugin: it did not end within 4 seconds. To see",
                          self.ends("--yes"))
        self.is_gone(*self.started())

    def test_a_plugin_that_a_person_switched_off_stays_off(self):
        self.world.set(plugins={CLAUDE: "disabled"})
        self.assertEqual(self.ends("--yes"), (
            "The plugin for Claude is switched off in this agent. This switches it on: hermes "
            f"plugins enable {CLAUDE}"))

    def test_the_plugin_and_the_settings_are_those_of_the_agent_that_signs_in(self):
        self.world.approve()
        home = self.world.agent("second")
        status, out, _ = self.jobos("sign-in", "claude", "--yes", "--profile", "second")
        self.assertEqual(status, 0)
        self.assertNotIn("default agent", out)
        self.assertIn(f"The plugin is installed in the agent at {home}.", out)
        self.assertIn(f"\n  hermes -p second plugins config {CLAUDE}\n", out)
        self.assertEqual(self.installs(), [f"-p second {self.INSTALL}"])
        self.assertEqual((self.world.settings(), self.world.settings("second")), ({}, {
            self.EXTRA: "stop", "model.provider": CLAUDE, "model.default": "sonnet"}))

    # Past the limit

    def test_extra_usage_is_stopped_only_where_nobody_has_set_it(self):
        self.is_ready()
        does = {"allow": "goes on at the price of extra usage",
                "notify": "goes on at the price of extra usage",
                "ask": "asks before it goes on at the price of extra usage"}
        for value, what in does.items():
            with self.subTest(value=value):
                self.world.set(settings={self.EXTRA: value})
                _, out, _ = self.jobos("sign-in", "claude")
                self.assertIn(f"When the plan's limit is reached, the agent {what}, because "
                              f"`extra_usage` is set to `{value}`. To have it stop there, set it "
                              f"to `stop` here:\n  hermes plugins config {CLAUDE}\n", out)
                self.assertEqual(self.world.settings()[self.EXTRA], value)
        self.world.set(settings={self.EXTRA: "stop"})
        self.assertIn(self.LIMIT, self.jobos("sign-in", "claude")[1])

    # The question and the endings

    def test_a_model_that_was_chosen_for_claude_stays_and_a_missing_one_is_set(self):
        self.is_ready()
        self.world.set(settings={"model.provider": CLAUDE, self.EXTRA: "stop"})
        self.assertEqual(self.jobos("sign-in", "claude")[0], 0)
        self.assertEqual(self.changes(), ["set model.default sonnet"])
        self.world.set(settings={"model.default": "opus"})
        self.assertIn("with the model opus.", self.jobos("sign-in", "claude")[1])
        self.assertEqual(self.trials(), [f"{self.ASKED} -m sonnet", self.ASKED])

    def test_a_failure_after_the_installation_says_what_stays(self):
        self.world.approve()
        self.world.play(trial={"status": 2, "says": "Error: draws from your extra usage"})
        said = ("You are signed in to Claude, but the agent got no answer on it: Error: draws from "
                "your extra usage. ")
        self.assertEqual(self.ends("--yes"), said + self.ADDED)
        self.assertEqual(self.world.settings(), {})
        # The next time the plugin and the sign-in were both there before.
        self.assertEqual(self.ends("--yes"), said + (
            "The agent is left as it was. This sign-in was there before. To sign Claude's program "
            "in anew: claude auth login --claudeai"))
        self.assertEqual(self.world.settings(), {})

    def test_every_other_ending_after_the_installation_says_what_stays(self):
        with mock.patch.object(accounts, "SIGN_IN_SECONDS", 2):
            self.assertEqual(self.ends("--yes"), (
                f"The sign-in was not approved in time and has ended. {self.ADDED} To start anew: "
                "jobos hermes sign-in claude --yes"))
            self.assertIn("has ended. Nothing was changed.", self.ends())

    def test_a_directory_of_the_agents_own_is_signed_in(self):
        own = self.tmp / "own"
        own.mkdir()
        self.world.approve()
        self.world.set(settings={f"plugins.entries.{CLAUDE}.settings.claude_config_dir": str(own)},
                       plugins={CLAUDE: "enabled"})
        self.jobos("sign-in", "claude")
        self.assertTrue((own / "claude.json").exists())
        self.assertFalse((self.tmp / "claude.json").exists())

    def test_an_apostrophe_in_the_directory_of_the_agents_own_does_not_end_it(self):
        """The name of an account can hold one, and each shell takes it in a form of its own."""
        for windows, own, command in (
                (True, "C:\\Users\\o'user\\its own",
                 "$env:CLAUDE_CONFIG_DIR = 'C:\\Users\\o''user\\its own'; claude auth login"),
                (False, "/home/o'user/its own",
                 """CLAUDE_CONFIG_DIR='/home/o'"'"'user/its own' claude auth login""")):
            with self.subTest(windows=windows), mock.patch.object(accounts, "WINDOWS", windows):
                self.assertEqual(accounts._claude_by_hand(own, "auth login"), command)

    def test_a_command_of_claudes_names_the_directory_of_the_agents_own(self):
        """Without it the command would act on the sign-in that Claude Code uses."""
        own = self.tmp / "its own"
        own.mkdir()
        self.is_ready()
        self.world.set(settings={f"plugins.entries.{CLAUDE}.settings.claude_config_dir": str(own)})
        command = (f"$env:CLAUDE_CONFIG_DIR = '{own}'; claude auth login --claudeai"
                   if files.WINDOWS else
                   f"CLAUDE_CONFIG_DIR='{own}' claude auth login --claudeai")
        self.world.claude(own, authMethod="api_key")
        self.assertTrue(self.ends().endswith(f"with your plan in its place: {command}"))
        self.world.claude(own)
        self.world.play(trial={"status": 2, "says": "Error: no"})
        self.assertTrue(self.ends().endswith(f"To sign Claude's program in anew: {command}"))
        self.world.set(settings={"model.provider": CLAUDE})
        self.world.claude(own, authMethod="api_key")
        self.assertIn(f"with your plan in its place: `{command}`\n", self.jobos("account")[1])


class ClaudeOnAPage(Signing):
    """The same for a page, which takes the code that Claude shows and hands it on."""

    def setUp(self):
        super().setUp()
        self.world.install("claude")
        self.world.set(plugins={CLAUDE: "enabled"})

    def sign_in(self, code):
        """Sign in, and type `code` into the page once the address is there."""
        self.voice = Listens(types=code)
        return accounts.sign_in(accounts.Agent(None, self.home, "acme"), "claude", self.voice,
                                lambda: False)

    def test_the_code_is_handed_on_and_the_page_is_told_that_it_is_checked(self):
        self.assertIn("answers on your Claude plan now", self.sign_in("a-code#of-the-page"))
        address, code, _, _ = self.voice.placed
        self.assertEqual((address, code), (CLAUDE_PAGE, None))
        told = [each for each in self.voice.heard if each != "say"]
        self.assertEqual(told, ["place", "checking", "checking"])
        seen = [call["seen"].get("BROWSER") for call in self.world.noted()
                if "login" in call["words"]]
        self.assertEqual(seen, ["true"])

    def test_a_page_is_not_told_whose_account_it_is(self):
        """Neither after a sign-in nor where Claude's program was signed in before."""
        for says in ("Signed in to Claude, on the plan Ultra. ",
                     "Claude's program on this computer is signed in already. "):
            with self.subTest(says=says):
                said = " ".join([self.sign_in("a-code#of-the-page"), *self.voice.said])
                self.assertIn(says, said)
                self.assertNotIn(WHO, said)

    def test_on_windows_the_sign_in_to_claude_needs_no_terminal(self):
        """Its code comes from the page, and what the program prints comes at once."""
        with mock.patch.object(accounts, "WINDOWS", True):
            self.assertIn("answers on your Claude plan now", self.sign_in("a-code#of-the-page"))

    def test_a_code_that_is_refused_is_not_in_what_is_said(self):
        with self.assertRaises(accounts.Stopped) as stopped:
            self.sign_in("another")
        self.assertEqual((stopped.exception.word, stopped.exception.text), ("failed", (
            "The sign-in did not work: Login failed: The code ... wasn't accepted. Nothing was "
            "changed.")))

    @mock.patch.object(accounts, "HERMES_SECONDS", 20)
    @mock.patch.object(accounts, "ASK_SECONDS", 20)
    def test_a_page_need_not_wait_for_an_answer_of_claudes_program_or_of_npm(self):
        for hangs in ("claude auth status", "npm prefix"):
            with self.subTest(hangs=hangs):
                (self.tmp / "waits.json").unlink(missing_ok=True)
                self.world.play(starts=True, hangs=[hangs])
                program, _, waits = hangs.partition(" ")
                if program == "npm":
                    self.world.install("claude").unlink()
                    self.world.install("npm")
                with self.assertRaises(accounts.Stopped) as stopped:
                    accounts.sign_in(accounts.Agent(None, self.home, "acme"), "claude", Listens(),
                                     lambda: self.is_waiting(waits))
                self.assertEqual(stopped.exception.word, "canceled")
                self.assertEqual(len(self.world.calls(program)), 1, "it went on and asked again")
                self.is_gone(*self.started())

    def test_a_code_that_is_never_checked_ends_after_its_own_time(self):
        self.world.play(checks=False, starts=True)
        with mock.patch.object(accounts, "CODE_SECONDS", 2), \
                self.assertRaises(accounts.Stopped) as stopped:
            self.sign_in("a-code#of-the-page")
        self.assertEqual(stopped.exception.word, "failed")
        self.is_gone(*self.started())


class SignOut(Quick):
    """`jobos hermes sign-out`, which asks nothing: a sign-in brings back what it ends."""

    BY_USE = ("Where Hermes finds an API key of yours, it answers with that, and that is charged "
              "by use.")
    KEPT = ("Claude's own program stays signed in on this computer, because Claude Code and other "
            "agents use the same sign-in. This ends it for all of them: `claude auth logout`")

    def is_on(self, provider, name=None):
        self.world.set(name, settings={"model.provider": provider, "model.default": "a-model"})

    def says(self, *words, name=None):
        """What a sign-out that works says of the agent."""
        with mock.patch("builtins.input", side_effect=AssertionError("a question was asked")):
            status, out, err = self.jobos("sign-out", *words)
        self.assertEqual((status, err), (0, ""), out)
        return out.removeprefix(f"The Hermes agent at {self.world.agent(name)} ").rstrip("\n")

    def logouts(self):
        return [call for call in self.world.calls() if "logout" in call]

    def test_an_agent_is_signed_out_of_the_plan_that_it_answers_on(self):
        for plan, provider in (("ChatGPT", CHATGPT), ("Grok", GROK)):
            with self.subTest(plan=plan):
                self.is_on(provider)
                self.world.set(logins={provider: [{"who": WHO}]})
                self.assertEqual(self.says(), (
                    f"is signed out of {plan} and has no account set now. {self.BY_USE} To sign it "
                    "in again: jobos hermes sign-in"))
                self.assertEqual(self.logouts()[-1], f"-p default auth logout {provider}")
                self.assertIn("has no account set.", self.jobos("account")[1])

    def test_sign_out_of_claude_leaves_claudes_program_signed_in(self):
        self.world.install("claude")
        self.world.claude()
        self.world.set(plugins={CLAUDE: "enabled"})
        self.is_on(CLAUDE)
        self.assertEqual(self.says(), (
            f"does not use your Claude plan any more and has no account set now. {self.BY_USE} "
            f"{self.KEPT}"))
        self.assertEqual(self.logouts(), [f"-p default auth logout {CLAUDE}"])
        self.assertEqual(set(self.world.calls("claude")), {"auth status"})
        self.assertTrue(json.loads((self.tmp / "claude.json").read_text())["loggedIn"])

    def test_claudes_program_is_not_said_to_stay_signed_in_where_it_is_not(self):
        without = ("does not use your Claude plan any more and has no account set now. "
                   f"{self.BY_USE}")
        self.is_on(CLAUDE)
        self.assertEqual(self.says(), without)          # there is no such program
        self.world.install("claude")
        self.is_on(CLAUDE)
        self.assertEqual(self.says(), without)          # nobody is signed in to it

    def test_an_agent_whose_plugin_was_taken_out_is_signed_out_too(self):
        """Hermes then does not know the provider that the settings still name."""
        self.is_on(CLAUDE)
        self.assertIn("has no account set now", self.says())
        self.assertEqual(self.world.settings()["model.provider"], "auto")
        self.is_on("openrouter")
        self.assertIn("is set to the provider openrouter, as before", self.says("claude"))
        self.assertEqual(self.world.settings()["model.provider"], "openrouter")

    def test_a_directory_of_the_agents_own_is_named_with_claudes_command(self):
        own = self.tmp / "own"
        self.world.install("claude")
        self.world.claude(own)
        self.is_on(CLAUDE)
        self.world.set(settings={f"plugins.entries.{CLAUDE}.settings.claude_config_dir": str(own)})
        command = (f"$env:CLAUDE_CONFIG_DIR = '{own}'; claude" if files.WINDOWS
                   else f"CLAUDE_CONFIG_DIR={own} claude")
        self.assertTrue(self.says().endswith(
            f"{self.BY_USE} Claude's own program stays signed in on this computer. This ends it: "
            f"`{command} auth logout`"))

    def test_the_sign_in_of_the_default_agent_stays_where_an_agent_with_a_name_is_signed_out(self):
        self.works_for("acme", "second")
        self.world.set(logins=SIGNED_IN)
        self.is_on(CHATGPT, "second")
        self.is_on(CHATGPT)
        self.assertEqual(self.says("--profile", "second", name="second"), (
            f"is signed out of ChatGPT and has no account set now. {self.BY_USE} The sign-in of "
            "the default agent stays, and Hermes may fall back on it. To end that one as well: "
            "jobos hermes sign-out chatgpt\nTo sign it in again: jobos hermes sign-in --profile "
            "second"))
        self.assertEqual(self.logouts(), [f"-p second auth logout {CHATGPT}"])
        self.assertEqual(self.world.settings()["model.provider"], CHATGPT)

    def test_an_agent_with_a_sign_in_of_its_own_alone_leaves_none(self):
        self.works_for("acme", "second")
        self.world.set("second", logins=SIGNED_IN)
        self.is_on(CHATGPT, "second")
        self.assertNotIn("default agent", self.says("--profile", "second", name="second"))

    def test_the_agents_that_used_the_sign_in_of_the_default_one_are_spoken_of(self):
        others = ("Agents without a sign-in of their own used this one, and they are signed out "
                  "with it.")
        self.world.set(logins=SIGNED_IN)
        self.is_on(CHATGPT)
        self.assertNotIn(others, self.says())           # JobOS knows no other agent
        self.works_for("acme", "second")
        self.is_on(CHATGPT)
        self.assertNotIn(others, self.says())           # nobody was signed in any more
        self.world.set(logins=SIGNED_IN)
        self.is_on(CHATGPT)
        self.assertEqual(self.says(), (
            f"is signed out of ChatGPT and has no account set now. {self.BY_USE} {others} To sign "
            "it in again: jobos hermes sign-in"))

    def test_an_agent_that_answers_on_another_road_goes_on_as_before(self):
        self.world.install("claude")
        self.world.claude()
        self.world.set(logins=SIGNED_IN)
        self.is_on("openrouter")
        self.assertEqual(self.says("chatgpt"), (
            "is signed out of ChatGPT. It is set to the provider openrouter, as before."))
        self.assertEqual(self.says("claude"), (
            "does not use your Claude plan any more. It is set to the provider openrouter, as "
            f"before. {self.KEPT}"))
        self.assertEqual(self.world.settings()["model.provider"], "openrouter")

    def test_an_agent_on_none_of_the_three_plans_is_told_how_a_plan_is_named(self):
        """Hermes is asked for the agent and its settings alone."""
        for provider, name in (("anthropic", None), ("auto", None), ("openrouter", "second")):
            with self.subTest(provider=provider):
                self.is_on(provider, name)
                profile = ["--profile", name] if name else []
                self.assertEqual(self.says(*profile, name=name), " ".join([NO_PLAN, *profile]))
        self.assertEqual([call for call in self.world.calls() if "config" not in call.split()], [])

    def test_a_plan_that_is_set_under_another_name_is_signed_out_of(self):
        """Hermes takes the setting back only where it has the provider's own name. Where the agent
        is signed out of another plan, the setting stays as it was typed."""
        self.world.set(logins=SIGNED_IN)
        self.is_on("Codex")
        self.assertEqual(self.says("grok"), (
            "is signed out of Grok. It is set to the provider openai-codex, as before."))
        self.assertEqual(self.world.settings()["model.provider"], "Codex")
        self.assertEqual(self.says(), (
            f"is signed out of ChatGPT and has no account set now. {self.BY_USE} To sign it in "
            "again: jobos hermes sign-in"))
        self.assertEqual(self.logouts()[-1], f"-p default auth logout {CHATGPT}")
        self.assertEqual(self.world.settings()["model.provider"], "auto")

    def test_only_an_agent_that_was_signed_in_is_to_be_signed_in_again(self):
        """Hermes says that it has signed out also where nobody was signed in and it only changed
        the setting, so it is asked before."""
        self.works_for("acme", "second")
        ended = {"who": WHO, "ended": "the sign-in has ended"}
        for logins, fails in (([], {}), ([ended], {}), ([{"who": "a-key", "kind": "api_key"}], {}),
                              ([{"who": WHO}], {"auth status": "Error: the store is locked"})):
            for name in (None, "second"):
                with self.subTest(logins=logins, fails=fails, name=name):
                    self.is_on(CHATGPT, name)
                    self.world.set(name, logins={CHATGPT: logins})
                    self.world.play(fails=fails)
                    self.assertEqual(self.says(*(["--profile", name] if name else []), name=name), (
                        f"is signed out of ChatGPT and has no account set now. {self.BY_USE} To "
                        f"sign it in: jobos hermes sign-in{' --profile second' if name else ''}"))

    def test_nor_is_one_whose_own_sign_in_had_ended_beside_that_of_the_default_agent(self):
        self.world.set(logins=SIGNED_IN)
        self.world.set("second", logins={CHATGPT: [{"who": WHO, "ended": "it has ended"}]})
        self.is_on(CHATGPT, "second")
        self.assertTrue(self.says("--profile", "second", name="second").endswith(
            "jobos hermes sign-out chatgpt\nTo sign it in: jobos hermes sign-in --profile second"))

    def test_what_hermes_says_where_it_does_not_sign_out(self):
        self.is_on(CHATGPT)
        self.world.play(fails={"auth logout": "Error: the store is locked"})
        status, out, err = self.jobos("sign-out")
        self.assertEqual((status, out), (1, ""))
        self.assertIn("Error: the store is locked", err)
        with mock.patch.object(accounts, "hermes_command", return_value=None):
            status, _, err = self.jobos("sign-out")
        self.assertEqual((status, err), (1, f"jobos: {accounts.NO_HERMES}\n"))

    def test_a_page_has_the_same_sentences(self):
        self.world.set(logins=SIGNED_IN)
        self.is_on(CHATGPT)
        agent = accounts.Agent(None, self.home, "acme")
        self.assertTrue(accounts.sign_out(agent, None).startswith(
            f"The Hermes agent at {self.home} is signed out of ChatGPT and has no account set "))
        self.assertIn("is signed out of Grok", accounts.sign_out(agent, "grok"))
        with mock.patch.object(accounts, "hermes_command", return_value=None), \
                self.assertRaises(accounts.Stopped) as stopped:
            accounts.sign_out(agent, None)
        self.assertEqual(stopped.exception.word, "no_hermes")


class OnWindows(Signing):
    def test_on_windows_the_code_of_chatgpt_is_not_waited_for_in_a_pipe(self):
        with mock.patch.object(accounts, "WINDOWS", True):
            for word in ("chatgpt", "grok"):
                status, _, err = self.jobos("sign-in", word)
                self.assertEqual((status, err), (1, (
                    "jobos: This sign-in shows a code while it waits, and on Windows JobOS runs it "
                    "in a terminal window alone. Have the person run this in one: jobos hermes "
                    f"sign-in {word}\n")))
            self.assertFalse([call for call in self.world.calls() if "auth add" in call])
            # Where somebody is signed in already, no code is needed.
            self.world.set(logins=SIGNED_IN)
            self.assertEqual(self.jobos("sign-in", "chatgpt")[0], 0)


@ON_A_TERMINAL
class InATerminal(Signing):
    """The command with a person before it: its input and its output are a pseudo-terminal."""

    def open(self, *words, outlives=False, **more):
        """Start a command in a terminal of its own. One that `outlives` the terminal does not
        heed its end, and neither do the programs that it starts."""
        import pty
        ours, its = pty.openpty()
        self.addCleanup(os.close, ours)

        def takes_the_terminal():
            """The terminal is the program's own, so that Ctrl-C in it reaches the program."""
            import fcntl
            import termios
            os.setsid()
            fcntl.ioctl(0, termios.TIOCSCTTY, 0)
            if outlives:
                signal.signal(signal.SIGHUP, signal.SIG_IGN)

        self.shown, self.terminal = "", ours
        os.environ.pop("COLUMNS", None)
        started = self.command(*words, preexec_fn=takes_the_terminal,
                               **{"stdin": its, "stdout": its, "stderr": its, **more})
        os.close(its)
        return started

    def until(self, text):
        """Read what the terminal shows until `text` stands there."""
        import select
        until = time.monotonic() + WAIT
        while text not in self.shown:
            self.assertLess(time.monotonic(), until, f"no {text!r} in {self.shown!r}")
            if select.select([self.terminal], [], [], 0.1)[0]:
                try:
                    came = os.read(self.terminal, 65536)
                except OSError:
                    came = b""
                self.assertTrue(came, f"it ended without {text!r}: {self.shown!r}")
                self.shown += came.decode("utf-8", "replace").replace("\r\n", "\n")

    def types(self, text):
        os.write(self.terminal, text.encode())

    def test_hermes_has_the_terminal_itself_and_a_plan_can_be_chosen(self):
        started = self.open("sign-in")
        self.until("Your choice [1]: ")
        self.assertIn("An API key is not a plan: `hermes model` sets one up, and it is charged by "
                      "use.\n\nWhich plan do you pay for? The agent answers on it from then on.\n"
                      "  1  ChatGPT\n  2  Claude (Pro, Max or Ultra)\n"
                      "  3  Grok (SuperGrok or X Premium+)\n",
                      self.shown.replace("by\nuse", "by use"))
        self.types("\n")
        self.until("Waiting for sign-in...")
        self.assertIn("\033[94mABCD-12345\033[0m", self.shown)
        self.world.approve()
        self.until("signs it out.")
        self.assertEqual(started.wait(WAIT), 0)
        for text in ("Show the person", "Open https"):       # a person needs neither
            self.assertNotIn(text, self.shown)
        self.assertEqual(self.world.settings()["model.provider"], CHATGPT)

    def test_ctrl_c_ends_the_sign_in_with_one_sentence_and_without_errors_of_hermes(self):
        """Nor is Hermes waited for, which does not hear it."""
        for word, waits in (("chatgpt", "Waiting for sign-in..."),
                            ("grok", "Waiting for approval")):
            with self.subTest(plan=word):
                started = self.open("sign-in", word, outlives=True,
                                    first=f"accounts.talk.GRACE = {2 * WAIT}")
                self.until(waits)
                self.waits("auth add")
                self.left += self.programs()
                self.types("\x03")
                self.until("Nothing was changed.\n")
                self.assertEqual(self.shown.partition("^C")[2],
                                 "\njobos: The sign-in was canceled. Nothing was changed.\n")
                self.assertEqual(started.wait(WAIT), 130)
                self.is_gone(*self.programs())
                (self.tmp / "waits.json").unlink()

    def test_claudes_program_hears_ctrl_c_itself(self):
        """It has its last word, and it is ended where it goes on after that."""
        self.world.install("claude")
        self.world.play(lingers=True)
        started = self.open("sign-in", "claude", "--yes", outlives=True)
        self.until("Paste code here if prompted > ")
        self.waits("auth login")
        self.left.append(int(self.world_program("login")))
        self.types("\x03")
        self.until("Login canceled.\n\njobos: The sign-in was canceled.")
        self.assertEqual(started.wait(WAIT), 130)
        self.is_gone(self.left[-1])

    def test_on_windows_hermes_hears_ctrl_c_itself(self):
        """It is ended in the same way."""
        self.world.play(lingers=True)
        started = self.open("sign-in", "chatgpt", first="accounts.WINDOWS = True", outlives=True)
        self.until("Waiting for sign-in...")
        self.waits("auth add")
        self.left.append(int(self.world_program()))
        self.types("\x03")
        self.until("Login canceled.\n\njobos: The sign-in was canceled. Nothing was changed.")
        self.assertEqual(started.wait(WAIT), 130)
        self.is_gone(self.left[-1])

    def test_a_program_in_the_terminal_is_ended_when_the_time_is_over(self):
        started = self.open("sign-in", "chatgpt", first="accounts.SIGN_IN_SECONDS = 2",
                            outlives=True)
        self.until("jobos: The sign-in was not approved in time and has ended. Nothing was "
                   "changed.\nTo start anew: jobos hermes sign-in chatgpt")
        self.assertEqual(started.wait(WAIT), 1)
        self.left.append(int(self.world_program()))
        self.is_gone(self.left[-1])

    def test_where_the_output_is_no_terminal_there_is_none(self):
        """The person may see nothing of it, so nothing is asked and each line is passed on."""
        self.world.set(settings={"model.provider": "openrouter"})
        started = self.open("sign-in", "chatgpt", stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        _, err = started.communicate(timeout=WAIT)
        self.assertIn("The agent is set to the provider openrouter now. --yes has it", err)

    def world_program(self, word="add"):
        """The number of the program that signs in, which the name of its call ends in. `word`
        stands in that call alone."""
        return next(path.stem.rpartition("-")[2] for path in (self.tmp / "calls").iterdir()
                    if word in json.loads(path.read_text())["words"])

    def test_a_sign_in_that_does_not_work_leaves_the_programs_words_where_they_are(self):
        self.world.approve("refused")
        started = self.open("sign-in", "grok")
        self.until("To start anew:\njobos hermes sign-in grok\n")
        self.assertIn("Login failed: The sign-in was refused on the provider's page.\n"
                      "jobos: The sign-in did not work. Nothing was changed. To start anew:\n",
                      self.shown)
        self.assertEqual(started.wait(WAIT), 1)

    def test_another_provider_is_replaced_only_after_a_yes(self):
        self.world.approve()
        self.world.set(settings={"model.provider": "openrouter"})
        asks = ("The agent is set to the provider openrouter now. Have it answer on your "
                "ChatGPT plan from now on?")
        for answer, status, provider in (("\n", 1, "openrouter"), ("2\n", 1, "openrouter"),
                                         ("1\n", 0, CHATGPT)):
            with self.subTest(answer=answer):
                started = self.open("sign-in", "chatgpt")
                self.until("Your choice [2]: ")
                self.assertIn(asks, self.shown.replace("\n", " "))
                self.types(answer)
                self.until("jobos: The agent is left as it was." if status else "signs it out.")
                self.assertEqual(started.wait(WAIT), status)
                self.assertEqual(self.world.settings()["model.provider"], provider)
                self.assertEqual("auth" in " ".join(self.world.calls()), not status)

    def test_the_plugin_is_asked_for_with_all_that_a_person_wants_to_know(self):
        self.world.install("claude")
        self.world.claude()
        asks = ("To answer on a Claude plan, Hermes needs a plugin: "
                "`claude-subscription-directsdk`, by the makers of Hermes, who call it "
                "experimental. Hermes downloads it from its own catalog. It runs inside the agent "
                "from then on, and it updates Claude's program by itself. Hermes asks nothing "
                "more before it installs it. Install it?")
        for answer, status, ends in (
                ("\n", 1, "pays.\nNothing was changed."), ("1\n", 0, "signs it out.")):
            with self.subTest(answer=answer):
                started = self.open("sign-in", "claude")
                self.until("Your choice [2]: ")
                self.assertIn(asks, self.shown.replace("\n", " "))
                self.types(answer)
                self.until(ends)
                self.assertEqual(started.wait(WAIT), status)

    def test_claudes_program_has_the_terminal_itself(self):
        self.world.install("claude")
        started = self.open("sign-in", "claude", "--yes")
        self.until("Paste code here if prompted > ")
        self.types("a-code#of-the-page\n")
        self.until("signs it out.")
        self.assertEqual(started.wait(WAIT), 0)
        self.assertNotIn("Open https", self.shown)

    def test_the_end_of_the_input_at_a_question_is_no_answer(self):
        started = self.open("sign-in")
        self.until("Your choice [1]: ")
        self.types("\x04")
        self.until("jobos: The sign-in was canceled. Nothing was changed.")
        self.assertEqual(started.wait(WAIT), 130)


class Listens(accounts.Voice):
    """The voice of a page: it notes what it is told, and answers as the test has it."""

    terminal = False

    def __init__(self, types=None, **answers):
        self.types, self.answers, self.heard, self.said = types, answers, [], []
        self.placed = None

    def say(self, text):
        self.heard.append("say")
        self.said.append(text)

    def choose(self, asks, question):
        self.heard.append((asks, question))
        return self.answers[asks]

    def place(self, address, code, until, typed):
        self.heard.append("place")
        self.placed = address, code, until, typed
        if self.types is not None:
            typed(self.types)

    def checking(self):
        self.heard.append("checking")


@ON_A_TERMINAL
class APage(Signing):
    """What a page has of a sign-in: `accounts.sign_in` itself."""

    def sign_in(self, plan="chatgpt", voice=None, gone=lambda: False):
        self.voice = voice or Listens()
        return accounts.sign_in(accounts.Agent(None, self.home, "acme"), plan, self.voice, gone)

    def test_a_page_is_given_the_place_the_code_and_the_time_once(self):
        self.world.approve()
        said = self.sign_in()
        self.assertTrue(said.startswith(f"The Hermes agent at {self.home} answers on your"), said)
        address, code, until, typed = self.voice.placed
        self.assertEqual((address, code, typed), (
            "https://auth.openai.com/codex/device", "ABCD-12345", None))
        self.assertLess(abs(until - time.time() - accounts.SIGN_IN_SECONDS), WAIT)
        told = [each for each in self.voice.heard if each != "say"]
        self.assertEqual(told, ["place", "checking"])

    def test_no_browser_opens_beside_the_page(self):
        self.world.approve()
        self.sign_in("grok")
        self.assertIn("-p default auth add xai-oauth --no-browser", self.world.calls())
        [call] = [call for call in self.world.noted() if "add" in call["words"]]
        self.assertEqual(call["seen"]["BROWSER"], "true")

    def test_a_question_that_the_page_answers_with_no_ends_it(self):
        self.world.set(settings={"model.provider": "openrouter"})
        with self.assertRaises(accounts.Stopped) as stopped:
            self.sign_in(voice=Listens(provider=False))
        self.assertEqual((stopped.exception.word, stopped.exception.text), (
            "left", "The agent is left as it was."))
        self.assertEqual(self.voice.heard[-1], ("provider", (
            "The agent is set to the provider openrouter now. Have it answer on your ChatGPT "
            "plan from now on?")))

    @mock.patch.object(accounts, "HERMES_SECONDS", 20)
    @mock.patch.object(accounts, "HALF", 0.02)
    def test_a_page_that_is_told_to_end_it_ends_it_within_a_moment(self):
        """It goes on saying so while what was written is taken back, and that is not ended."""
        self.world.play(starts=True)
        for stage in ("config get", "auth status", "auth add", "-z"):
            with self.subTest(stage=stage):
                (self.tmp / "waits.json").unlink(missing_ok=True)
                self.world.play(hangs=[stage] if stage != "auth add" else [])
                if stage == "-z":
                    self.world.approve()
                with self.assertRaises(accounts.Stopped) as stopped:
                    self.sign_in(gone=lambda: self.is_waiting(stage))
                self.assertEqual(stopped.exception.word, "canceled")
                self.is_gone(*self.programs(), *self.started())
                self.assertEqual(self.world.settings(), {})

    def test_the_question_has_ended_before_the_settings_are_taken_back(self):
        """What takes them back is not ended, although the page goes on saying so."""
        self.world.approve()
        self.world.play(starts=True, hangs=["-z"])
        still, take_away = [], accounts._Hermes.take_away

        def takes_away(asked, *words, **more):
            self.is_gone(*self.started())       # a program that was killed can take a moment to go
            still.append(asked.gone())
            return take_away(asked, *words, **more)

        with mock.patch.object(accounts._Hermes, "take_away", takes_away), \
                self.assertRaises(accounts.Stopped):
            self.sign_in(gone=lambda: self.is_waiting("-z"))
        self.assertEqual((still, self.world.settings()), ([False], {}))

    def test_an_error_that_nobody_expected_takes_back_what_was_written(self):
        self.world.approve()
        with mock.patch.object(accounts.files, "read_json", side_effect=RuntimeError("a test's")), \
                self.assertRaises(RuntimeError):
            self.sign_in()
        self.assertEqual((self.world.settings(), len(self.changes())), ({}, 2))

    def test_an_ending_has_a_word_a_sentence_and_a_command(self):
        """The page has its own button in the place of a command that stands alone."""
        again = "jobos hermes sign-in chatgpt"
        self.world.approve("refused")
        for prepare, word, text, command in (
                (lambda: None, "failed", "The sign-in did not work: Login failed: The sign-in was "
                 "refused on the provider's page. Nothing was changed.", again),
                (lambda: self.world.set(logins=SIGNED_IN) or self.world.play(
                    trial={"status": 2, "says": "Error: no"}), "no_answer",
                 "You are signed in to ChatGPT, but the agent got no answer on it: Error: no. The "
                 "agent is left as it was. This sign-in was there before.",
                 "jobos hermes sign-out chatgpt"),
                (lambda: self.world.play(trial={"provider": "nous"}), "other_answered",
                 "You are signed in to ChatGPT, but the provider nous answered in its place. The "
                 "agent is left as it was.", "")):
            with self.subTest(word=word):
                prepare()
                with self.assertRaises(accounts.Stopped) as stopped:
                    self.sign_in()
                ended = stopped.exception
                self.assertEqual((ended.word, ended.text, ended.command), (word, text, command))


if __name__ == "__main__":
    unittest.main()
