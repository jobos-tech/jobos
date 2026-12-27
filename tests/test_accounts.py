"""`jobos hermes sign-in`, with a stand-in for Hermes."""

import json
import os
import re
import signal
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos import accounts, files
from tests.fake_accounts import CHATGPT, CLAUDE, DEVICE, GROK
from tests.test_accounts_look import SIGNED_IN, WHO, Case
from tests.test_talk import WAIT, alive

ROOT = Path(__file__).resolve().parent.parent
COMMAND = "import sys; from jobos import accounts, cli; {}; sys.exit(cli.main(sys.argv[1:]))"
ON_A_TERMINAL = unittest.skipIf(
    files.WINDOWS, "the code of ChatGPT and Grok needs a pseudo-terminal, which Windows lacks")

OPENS = {
    "chatgpt": "Open https://auth.openai.com/codex/device and enter the code ABCD-12345 there.",
    "grok": "Open https://accounts.x.ai/device and enter the code ABCD-1234 there."}
SHOW = ("Show the person the next lines at once, and leave this command running. It ends by "
        "itself, after twenty minutes at the latest.")
QUESTION = "The agent is asked one short question now, which uses a little of the plan."


class Signing(Case):
    def setUp(self):
        super().setUp()
        self.left = []
        self.addCleanup(self.end_what_was_left)

    def end_what_was_left(self):
        started = self.tmp / "started.json"
        for pid in self.left + (json.loads(started.read_text()) if started.exists() else []):
            if alive(pid):
                os.kill(pid, signal.SIGTERM)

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

    def started(self):
        """The numbers of the program that waited last and of the one that it started."""
        return json.loads(files.patiently((self.tmp / "started.json").read_text))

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
            f'Added openai-codex OAuth credential #1: "{WHO}"',
            f"Signed in to ChatGPT as {WHO}, on the plan Plus. {QUESTION}",
            f"The Hermes agent at {self.home} answers on your ChatGPT plan now, with the model "
            "gpt-6-sol. `hermes model` chooses another one. `jobos hermes account` says at any "
            "time which account the agent runs on, and `jobos hermes sign-out` signs it out."])

    def test_what_is_said_of_grok(self):
        self.assertEqual(self.signs_in("grok"), [
            f"Signing the Hermes agent at {self.home} in to Grok. You approve this on xAI's own "
            "page. JobOS sees no password and keeps no sign-in.",
            SHOW,
            OPENS["grok"],
            "Waiting for approval (polling every 5s)...",
            f'Added xai-oauth OAuth credential #1: "{WHO}"',
            f"Signed in to Grok as {WHO}. xAI does not tell Hermes which plan this is. {QUESTION}",
            f"The Hermes agent at {self.home} answers on your Grok plan now, with the model "
            "grok-4.6. `hermes model` chooses another one. `jobos hermes account` says at any "
            "time which account the agent runs on, and `jobos hermes sign-out` signs it out."])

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
        self.assertEqual(said[1], f"Hermes is signed in to ChatGPT already, as {WHO}. {QUESTION}")
        self.assertEqual(len(said), 3)
        self.assertFalse([call for call in self.world.calls() if "auth add" in call])
        self.assertEqual(self.world.settings()["model.provider"], CHATGPT)

    def test_a_named_agent_is_signed_in_through_the_default_one(self):
        """Two sign-ins of one account put each other out, and every agent finds this one."""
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
            "--profile second` says at any time which account the agent runs on, and `jobos "
            "hermes sign-out --profile second` signs it out."))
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
                "Name the plan: jobos hermes sign-in chatgpt or grok."))
            self.world.set(settings={"model.provider": "openrouter"})
            self.assertEqual(self.ends("chatgpt"), (
                "The agent answers with the provider openrouter now. --yes has it answer on your "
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
        self.world.play(trial={"status": 2, "completed": False, "says": "Error: no answer"})
        self.assertNotIn("xAI", self.ends("grok"))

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
                (0, {}, ("chatgpt",)), (0, {}, ("chatgpt",)), (2, {}, ("claude",))):
            with self.subTest(play=play, words=words):
                self.world.play(**{"fails": {}, "trial": {}, **play})
                self.assertEqual(self.jobos("sign-in", *words)[0], status)
        with mock.patch.object(accounts, "hermes_command", return_value=None):
            status, _, err = self.jobos("sign-in", "chatgpt")
        self.assertEqual((status, err), (1, (
            "jobos: the `hermes` command was not found. Install Hermes Agent first "
            "(https://github.com/NousResearch/hermes-agent), then run this again.\n")))


class OnWindows(Signing):
    def test_on_windows_the_code_of_chatgpt_is_not_waited_for_in_a_pipe(self):
        with mock.patch.object(accounts, "WINDOWS", True):
            for word in ("chatgpt", "grok"):
                status, _, err = self.jobos("sign-in", word)
                self.assertEqual((status, err), (1, (
                    "jobos: This sign-in shows a code while it waits, and on Windows only a "
                    "terminal window shows it in time. Have the person run this in one: jobos "
                    f"hermes sign-in {word}\n")))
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
                      "  1  ChatGPT\n  2  Grok (SuperGrok or X Premium+)\n",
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

    def test_ctrl_c_reaches_the_program_and_jobos_alike(self):
        started = self.open("sign-in", "chatgpt")
        self.until("Waiting for sign-in...")
        self.types("\x03")
        self.until("The sign-in was canceled. Nothing was changed.")
        self.assertEqual(started.wait(WAIT), 130)
        self.is_gone(int(self.world_program()))

    def test_a_program_in_the_terminal_is_ended_when_the_time_is_over(self):
        started = self.open("sign-in", "chatgpt", first="accounts.SIGN_IN_SECONDS = 2",
                            outlives=True)
        self.until("jobos: The sign-in was not approved in time and has ended. Nothing was "
                   "changed. To start anew: jobos hermes sign-in chatgpt")
        self.assertEqual(started.wait(WAIT), 1)
        self.left.append(int(self.world_program()))
        self.is_gone(self.left[-1])

    def test_where_the_output_is_no_terminal_there_is_none(self):
        """The person may see nothing of it, so nothing is asked and each line is passed on."""
        self.world.set(settings={"model.provider": "openrouter"})
        started = self.open("sign-in", "chatgpt", stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        _, err = started.communicate(timeout=WAIT)
        self.assertIn("The agent answers with the provider openrouter now. --yes has it", err)

    def world_program(self):
        """The number of the program that waited, which the name of its call ends in."""
        return next(path.stem.rpartition("-")[2] for path in (self.tmp / "calls").iterdir()
                    if "add" in json.loads(path.read_text())["words"])

    def test_a_sign_in_that_does_not_work_leaves_the_programs_words_where_they_are(self):
        self.world.approve("refused")
        started = self.open("sign-in", "grok")
        self.until("To start anew: jobos hermes sign-in grok\n")
        self.assertIn("Login failed: The sign-in was refused on the provider's page.\n"
                      "jobos: The sign-in did not work. Nothing was changed. To start anew: ",
                      self.shown)
        self.assertEqual(started.wait(WAIT), 1)

    def test_another_provider_is_replaced_only_after_a_yes(self):
        self.world.approve()
        self.world.set(settings={"model.provider": "openrouter"})
        asks = ("The agent answers with the provider openrouter now. Have it answer on your "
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

    def test_the_end_of_the_input_at_a_question_is_no_answer(self):
        started = self.open("sign-in")
        self.until("Your choice [1]: ")
        self.types("\x04")
        self.until("jobos: The sign-in was canceled. Nothing was changed.")
        self.assertEqual(started.wait(WAIT), 130)


class Listens(accounts.Voice):
    """The voice of a page: it notes what it is told, and answers as the test has it."""

    terminal = False

    def __init__(self, **answers):
        self.answers, self.heard = answers, []
        self.placed = None

    def say(self, text):
        self.heard.append("say")

    def choose(self, asks, question):
        self.heard.append((asks, question))
        return self.answers[asks]

    def place(self, address, code, until, typed):
        self.heard.append("place")
        self.placed = address, code, until, typed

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
            "The agent answers with the provider openrouter now. Have it answer on your ChatGPT "
            "plan from now on?")))

    def test_a_page_that_is_told_to_end_it_ends_it_within_a_moment(self):
        self.world.play(starts=True)
        for stage in ("auth add", "-z"):
            with self.subTest(stage=stage):
                (self.tmp / "waits.json").unlink(missing_ok=True)
                if stage == "-z":
                    self.world.approve()
                    self.world.play(hangs=["-z"])
                with self.assertRaises(accounts.Stopped) as stopped:
                    self.sign_in(gone=lambda: self.is_waiting(stage))
                self.assertEqual(stopped.exception.word, "canceled")
                self.is_gone(*self.started())
                self.assertEqual(self.world.settings(), {})

    def test_the_question_has_ended_before_the_settings_are_taken_back(self):
        self.world.approve()
        self.world.play(starts=True, hangs=["-z"])
        still, take_away = [], accounts._Hermes.take_away

        def takes_away(*words, **more):
            still.extend(alive(pid) for pid in self.started())
            return take_away(*words, **more)

        with mock.patch.object(accounts._Hermes, "take_away", takes_away), \
                self.assertRaises(accounts.Stopped):
            self.sign_in(gone=lambda: self.is_waiting("-z"))
        self.assertEqual((still, self.world.settings()), ([False, False], {}))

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
