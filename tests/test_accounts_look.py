"""What `jobos hermes account` says of an agent, and what `accounts.look` gives of it, with
stand-ins for Hermes and for Claude's program."""

import contextlib
import io
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from jobos import accounts, cli, files, hermes, paths
from tests import fake_accounts
from tests.fake_accounts import CATALOG, CHATGPT, CLAUDE, GROK, OTHER_NAMES, World

PROGRAM = hermes.program        # how the command is looked for, unreplaced

WHO = "you@example.com"
SIGNED_IN = {CHATGPT: [{"who": WHO}]}
"""A sign-in that has an address for its name in Hermes's list, which JobOS does not pass on."""


class Case(unittest.TestCase):
    """A computer with nothing on it but the stand-ins, and a job `acme` for the default agent."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(files.patiently, tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.world = World(self.tmp)
        user = str(self.world.user)
        kept = {name: value for name, value in os.environ.items()
                if name not in fake_accounts.SEEN and not name.startswith(("XDG_", "HERMES"))}
        for patch in (
                mock.patch.dict(os.environ, {
                    **kept, "HOME": user, "USERPROFILE": user, "LOCALAPPDATA": user,
                    "APPDATA": user, "PATH": str(self.world.bin),
                    "JOBOS_HOME": str(self.tmp / "jobos")}, clear=True),
                mock.patch.object(tempfile, "tempdir", str(self.tmp / "tmp")),
                # What a real Homebrew or npm of this computer has is not the test's.
                mock.patch.object(accounts, "SYSTEM_PLACES", ()),
                mock.patch.object(hermes, "program", self.world.hermes)):
            patch.start()
            self.addCleanup(patch.stop)
        self.home = self.world.home
        self.works_for("acme")

    def works_for(self, job, *names):
        """Have JobOS's list hold the default agent, and an agent for each further name."""
        dirs = paths.prepare(paths.dirs())
        files.write_json(hermes.agents_file(dirs), [
            {"home": str(self.world.agent(name)), "profile": name, "job": job}
            for name in (None, *names)])

    def jobos(self, *words):
        """Run `jobos hermes ...` and return its status and what it said."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.chdir(self.tmp), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            try:
                status = cli.main(["hermes", *words])
            except SystemExit as error:         # so argparse ends
                status = error.code
        return status, out.getvalue(), err.getvalue()


class Account(Case):
    def says(self, *words, status=0):
        """What `jobos hermes account` says of the one agent, without the words on which agent."""
        code, out, err = self.jobos("account", *words)
        self.assertEqual((code, err), (status, ""), out)
        who = f"The Hermes agent at {self.home}, which works for acme, "
        self.assertTrue(out.startswith(who), out)
        return out.removeprefix(who).rstrip("\n")

    def on_chatgpt(self, **more):
        self.world.set(settings={"model.provider": CHATGPT, "model.default": "gpt-6-sol", **more},
                       logins=SIGNED_IN)

    def on_claude(self, **auth):
        self.world.install("claude")
        self.world.claude(**auth)
        self.world.set(settings={"model.provider": CLAUDE, "model.default": "sonnet"},
                       plugins={CLAUDE: "enabled"})

    ON_CHATGPT = "is set to your ChatGPT plan, Plus, with the model gpt-6-sol, and is signed in. "
    LIMITS = "Used of the plan's limits: Session 3%, Weekly 12%."

    def test_the_help_promises_no_name_of_an_account(self):
        said = " ".join(self.jobos("--help")[1].split())
        self.assertIn("show what each Hermes agent runs on, and what is used of its plan", said)
        self.assertNotIn("which account", said)

    def test_it_says_which_plan_answers_and_how_much_is_used(self):
        self.on_chatgpt()
        self.assertEqual(self.says(), self.ON_CHATGPT + self.LIMITS)

    def test_a_claude_plan_is_said_with_the_name_that_claudes_program_gives(self):
        self.on_claude()
        self.world.play(windows=[["Session", 3.4], ["Weekly", 12.0], ["Opus week", None]])
        self.assertEqual(self.says(), "is set to your Claude plan, Max, with the model sonnet, "
                                      f"and is signed in as {WHO}. {self.LIMITS}")

    def test_a_plan_is_said_with_the_name_that_its_maker_gives_it(self):
        """The word that a sign-in has for a plan is not always the one that a person knows."""
        self.on_chatgpt()
        self.world.play(plan="prolite")
        self.assertIn("is set to your ChatGPT plan, Pro 100, with the model", self.says())
        for auth, name in (({"planTier": "max_20x"}, "Ultra"), ({"planTier": "max_5x"}, "Max"),
                           ({"subscriptionType": "pro", "planTier": None}, "Pro")):
            with self.subTest(auth=auth):
                self.on_claude(**auth)
                self.assertIn(f"is set to your Claude plan, {name}, with the model", self.says())

    def test_a_word_that_nobody_knows_is_no_name_of_a_plan(self):
        """It is said in quotes and in small letters, for a person to look it up."""
        self.on_chatgpt()
        self.world.play(plan="edu_plus")
        self.assertIn('is set to your ChatGPT plan, "edu plus", with the model', self.says())
        self.on_claude(subscriptionType="premium")
        self.assertIn('is set to your Claude plan, "premium", with the model', self.says())

    def test_a_claude_plan_of_an_unknown_tier_is_said_by_its_kind(self):
        self.on_claude(planTier="max_40x")
        self.assertIn("is set to your Claude plan, Max, with the model", self.says())

    def test_of_grok_it_says_that_the_plan_cannot_be_asked(self):
        self.world.set(settings={"model.provider": GROK, "model.default": "grok-4.6"},
                       logins={GROK: [{"who": WHO}]})
        self.assertEqual(self.says(), "is set to your Grok plan, with the model grok-4.6, and is "
                                      "signed in. xAI does not tell Hermes the plan or its limits.")
        self.assertFalse([call for call in self.world.calls() if "usage" in call])

    def test_the_name_that_hermes_has_for_a_sign_in_is_not_said(self):
        """It makes one up for ChatGPT and for Grok, and a person can have given another."""
        self.on_chatgpt()
        for name in ("openai-codex-oauth-1", "two words", WHO):
            with self.subTest(name=name):
                self.world.set(logins={CHATGPT: [{"who": name}]})
                self.assertEqual(self.says(), self.ON_CHATGPT + self.LIMITS)

    def test_the_sign_in_that_hermes_uses_is_the_one_that_counts(self):
        """An API key that is stored beside it is not used, so nothing is charged by use."""
        self.on_chatgpt()
        self.world.set(logins={CHATGPT: [{"who": "a key", "kind": "api_key", "used": False},
                                         {"who": "openai-codex-oauth-1", "used": True}]})
        self.assertEqual(self.says(), self.ON_CHATGPT + self.LIMITS)

    def test_where_the_two_programs_differ_the_name_is_left_out(self):
        """Hermes has the last word, and what Claude's program says is of another sign-in. So is
        the word for which of the Max plans it is."""
        self.world.play(says={"auth status": f"{CLAUDE}: signed in (Claude Pro)"})
        for other in ({"loggedIn": False}, {"authMethod": "api_key"}):
            with self.subTest(other=other):
                self.on_claude(email="other@example.com", planTier="max_20x", **other)
                self.assertEqual(self.says(), (
                    "is set to your Claude plan, Pro, with the model sonnet, and is signed in. "
                    f"{self.LIMITS}"))

    def test_of_several_claude_accounts_the_one_in_use_is_named(self):
        self.on_claude()
        self.world.play(says={"auth status": (
            f"{CLAUDE}: 2 Claude login(s) in this profile's pool\n"
            "  #1  one@example.com  a folder  signed in\n"
            "  #2  two@example.com  a folder  signed in\n"
            "  Requests use 'two@example.com' until it reaches its plan limit.")})
        self.assertIn("is set to your Claude plan, with the model sonnet, and is signed in as "
                      "two@example.com. ", self.says())

    def test_an_agent_that_is_signed_out_is_told_how_to_be_signed_in(self):
        for provider, name, word, why in (
                (CHATGPT, "ChatGPT", "chatgpt", "No credentials stored"),
                (GROK, "Grok", "grok", "No credentials stored"),
                (CLAUDE, "Claude", "claude", "Claude Code isn't signed in")):
            with self.subTest(plan=name):
                self.world.install("claude")
                self.world.set(settings={"model.provider": provider, "model.default": "one"},
                               plugins={CLAUDE: "enabled"})
                self.assertEqual(self.says(), f"is set to your {name} plan and is signed out: "
                                              f"{why}. To sign it in: jobos hermes sign-in {word}")

    def test_a_claude_plan_without_its_plugin_is_signed_out(self):
        self.on_claude()
        self.world.play(says={"auth status": f"{CLAUDE}: logged out"})
        self.assertEqual(self.says(), "is set to your Claude plan and is signed out. To sign it "
                                      "in: jobos hermes sign-in claude")

    def test_account_says_by_use_for_the_provider_anthropic_and_for_a_stored_api_key(self):
        self.world.set(settings={"model.provider": "anthropic", "model.default": "one"})
        self.assertEqual(self.says(), (
            "is set to Hermes's provider anthropic. That is charged by use, with a Claude plan "
            "too: the plan pays only on the other road. To take it: jobos hermes sign-in claude"))
        self.on_chatgpt()
        self.world.set(logins={CHATGPT: [{"who": "openai-codex-key-1", "kind": "api_key"},
                                         {"who": WHO, "used": False}]})
        self.assertEqual(self.says(), (
            "is set to your ChatGPT plan, but an API key is stored for it. That is charged by "
            "use, with a ChatGPT plan too. To take the key out: `hermes auth remove openai-codex "
            "1`"))

    def test_a_key_of_the_makers_of_a_plan_is_said_to_be_charged_by_use(self):
        """By every name that Hermes takes for its provider."""
        for name, word, providers in (
                ("ChatGPT", "chatgpt", ("openai-api", "openai")),
                ("Grok", "grok", ("xai", "x-ai", "x.ai", "grok")),
                ("Claude", "claude", ("anthropic", "claude", "claude-code", "claude-oauth"))):
            for provider in providers:
                with self.subTest(provider=provider):
                    self.world.set(settings={"model.provider": provider, "model.default": "one"})
                    self.assertEqual(self.says(), (
                        f"is set to Hermes's provider {provider}. That is charged by use, with a "
                        f"{name} plan too: the plan pays only on the other road. To take it: "
                        f"jobos hermes sign-in {word}"))

    def test_a_claude_program_that_is_charged_by_use_is_said_to_be_so(self):
        for auth, kind in (({"authMethod": "api_key"}, "an API key"),
                           ({"authMethod": "api_key_helper"},
                            "a program that hands out API keys"),
                           ({"authMethod": "third_party"}, "another company's cloud"),
                           ({"apiProvider": "bedrock"}, "another company's cloud")):
            with self.subTest(auth=auth):
                self.on_claude(**auth)
                where = ("" if kind == "an API key" else " This is set in Claude's settings or in "
                         "the environment, and has to be taken out there first.")
                self.assertEqual(self.says(), (
                    f"is set to your Claude plan, but Claude's program is signed in with {kind}. "
                    f"That is charged by use.{where} To sign it in with your plan in its place: "
                    "`claude auth login --claudeai`"))

    def test_a_plan_that_is_set_under_another_name_is_that_plan(self):
        """A person can have typed any name that Hermes takes, and it stays as it was typed."""
        self.on_chatgpt(**{"model.provider": "ChatGPT"})
        self.assertEqual(self.says(), f"{self.ON_CHATGPT}{self.LIMITS}")
        self.assertEqual(self.world.settings()["model.provider"], "ChatGPT")

    def reads(self, provider, **others):
        """What is read in these settings, without a program."""
        asked = mock.Mock()
        asked.setting.side_effect = {"model.provider": provider, **others}.get
        return accounts._now(asked)

    def test_every_name_that_hermes_takes_for_a_plan_is_known_and_no_other(self):
        self.assertEqual(accounts.OTHER_NAMES, OTHER_NAMES)
        for name, provider in OTHER_NAMES.items():
            for typed in (name, name.upper(), f" {name} "):
                with self.subTest(typed=typed):
                    self.assertEqual(self.reads(typed).provider, provider)
        for typed in ("codex-cli", "chat-gpt", "supergrok", "claude-max", CATALOG):
            with self.subTest(typed=typed):
                self.assertEqual(self.reads(typed).provider, typed)
                self.assertIsNone(accounts._plan_of(self.reads(typed)))

    def test_a_plan_under_another_name_does_not_step_in_for_itself(self):
        entries = [{"provider": name} for name in (CHATGPT, "ChatGPT", "openrouter")]
        self.assertEqual(self.reads("codex", fallback_providers=entries).steps_in, ("openrouter",))

    def test_any_other_provider_is_named_and_its_price_is_left_open(self):
        self.world.set(settings={"model.provider": "openrouter", "model.default": "one"})
        self.assertEqual(self.says(), (
            "is set to the provider openrouter, which is none of the three plans that JobOS "
            "knows. What it costs is between you and that provider."))

    def test_an_agent_without_a_provider_has_no_account_set(self):
        for settings in ({}, {"model.provider": "auto"}, {"model.provider": ""}):
            with self.subTest(settings=settings):
                self.world.set(settings=settings, logins=SIGNED_IN)
                self.assertEqual(self.says(), (
                    "has no account set. It answers with whatever Hermes finds, an API key for "
                    "example, or not at all. To sign it in to a plan: jobos hermes sign-in"))

    def test_a_missing_model_is_said_because_the_daily_pass_needs_one(self):
        self.world.set(settings={"model.provider": CHATGPT}, logins=SIGNED_IN)
        self.assertEqual(self.says(), (
            "is set to your ChatGPT plan, Plus, and is signed in. No model is set, so the daily "
            f"pass does not run: `hermes model` chooses one. {self.LIMITS}"))
        self.world.set(settings={"model.provider": GROK}, logins={GROK: [{"who": WHO}]})
        self.assertEqual(self.says(), (
            "is set to your Grok plan and is signed in. xAI does not tell Hermes the plan or its "
            "limits. No model is set, so the daily pass does not run: `hermes model` chooses one."))

    def test_credits_and_extra_usage_are_said_in_hermess_own_words(self):
        self.on_chatgpt()
        self.world.play(details=["You have 1 reset banked - use /usage reset to activate",
                                 "Credits balance: $12.34"])
        self.assertEqual(self.says(), f"{self.ON_CHATGPT}{self.LIMITS} Apart from the plan: "
                                      "Credits balance: $12.34.")
        self.on_claude()
        self.world.play(details=["Extra usage: on, 1.20 USD used", "Usage credits spent: 1.20 USD",
                                 "This week by surface: Other 3%"])
        self.assertTrue(self.says().endswith(
            f"{self.LIMITS} Apart from the plan: Extra usage: on, 1.20 USD used. Usage credits "
            "spent: 1.20 USD."))
        self.world.play(details=["Extra usage: off (by the user)"])
        self.assertTrue(self.says().endswith(self.LIMITS))

    def test_limits_that_cannot_be_asked_cost_their_part_of_the_sentence(self):
        self.on_chatgpt()
        self.world.play(fails={"usage": "No account usage available: the fetch failed"})
        self.assertEqual(self.says(), (
            "is set to your ChatGPT plan, with the model gpt-6-sol, and is signed in. How much of "
            "the plan is used could not be asked: No account usage available: the fetch failed."))
        self.world.play(fails={}, says={"usage": "no JSON at all"})
        self.assertIn("could not be asked: no JSON at all.", self.says())

    def test_only_the_limits_that_are_given_are_said(self):
        """OpenAI can give the one of the week alone."""
        self.on_chatgpt()
        self.world.play(windows=[["Weekly", 3.0]])
        self.assertEqual(self.says(), f"{self.ON_CHATGPT}Used of the plan's limits: Weekly 3%.")

    def test_that_openai_was_asked_too_often_is_said_in_place_of_the_limits(self):
        """Hermes ends well then, and gives neither the limits nor the plan."""
        self.on_chatgpt()
        self.world.play(untold="Rate limited; retry after in 2m (2026-01-01 00:02 UTC)")
        self.assertEqual(self.says(), (
            "is set to your ChatGPT plan, with the model gpt-6-sol, and is signed in. How much of "
            "the plan is used could not be asked: Rate limited; retry after in 2m (2026-01-01 "
            "00:02 UTC)."))

    def test_that_claudes_program_does_not_tell_the_limits_is_said_in_their_place(self):
        self.on_claude(planTier="max_20x")
        self.world.play(untold="Claude Code did not answer in time")
        self.assertEqual(self.says(), (
            f"is set to your Claude plan, Ultra, with the model sonnet, and is signed in as {WHO}. "
            "How much of the plan is used could not be asked: Claude Code did not answer in time."))

    def test_a_program_that_never_answers_is_waited_for_no_longer_than_its_time(self):
        self.on_chatgpt()
        self.world.play(hangs=["usage"])
        with mock.patch.object(accounts, "ASK_SECONDS", 5):
            self.assertTrue(self.says().endswith(
                "could not be asked: it did not answer within 5 seconds."))

    def test_a_provider_that_steps_in_is_named(self):
        """Hermes reads both settings, and the second one is a single entry in an old file."""
        self.on_chatgpt(fallback_providers=[
            {"provider": "openrouter", "model": "one", "base_url": "https://example.com/v1"},
            {"provider": CHATGPT, "model": "another"}, {"provider": "openrouter", "model": "two"}],
            fallback_model={"provider": "nous", "model": "three"})
        self.assertEqual(self.says(), (
            f"{self.ON_CHATGPT}Where the plan does not answer, Hermes goes on with openrouter or "
            f"nous, which is set for that. It can be charged by use. {self.LIMITS}"))

    def test_where_hermes_does_not_say_whether_it_is_signed_in_the_status_is_one(self):
        self.on_chatgpt()
        self.world.play(fails={"auth status": "Error: the store is locked"})
        self.assertEqual(self.says(status=1), (
            "is set to your ChatGPT plan. Whether it is signed in could not be asked: Error: the "
            "store is locked."))

    def test_an_agent_that_cannot_be_asked_is_named_and_the_status_is_one(self):
        self.works_for("acme", "second")
        self.world.play(fails={"config get model.provider": "Error: config.yaml is broken"})
        status, out, err = self.jobos("account")
        self.assertEqual((status, out.strip()), (1, ""))
        for home in (self.home, self.world.agent("second")):
            self.assertIn(f"jobos: The Hermes agent at {home} could not be asked: Error: "
                          "config.yaml is broken\n", err)

    def test_every_agent_of_the_list_is_spoken_of_in_its_own_name(self):
        self.works_for("acme", "second")
        self.on_chatgpt()
        status, out, err = self.jobos("account")
        self.assertEqual((status, err), (0, ""))
        first, second = out.strip().split("\n\n")
        self.assertTrue(first.startswith(f"The Hermes agent at {self.home}, which works for acme, "
                                         "is set to your ChatGPT plan"))
        self.assertEqual(second, (
            f"The Hermes agent at {self.world.agent('second')}, which works for acme, has no "
            "account set. It answers with whatever Hermes finds, an API key for example, or not "
            "at all. To sign it in to a plan: jobos hermes sign-in --profile second"))
        # `hermes profile use` changes which agent `hermes` means where none is named.
        self.assertTrue(all(call.startswith(("-p default ", "-p second "))
                            for call in self.world.calls()), self.world.calls())

    def test_one_agent_can_be_asked_for_by_its_name(self):
        self.world.set("second", settings={"model.provider": CHATGPT}, logins=SIGNED_IN)
        status, out, _ = self.jobos("account", "--profile", "second")
        self.assertEqual(status, 0)
        self.assertTrue(out.startswith(f"The Hermes agent at {self.world.agent('second')} is set "
                                       "to your ChatGPT plan"), out)
        self.assertIn("does not run: `hermes -p second model` chooses one.", out)
        status, out, err = self.jobos("account", "--profile", "third")
        self.assertEqual((status, out), (1, ""))
        self.assertEqual(err, "jobos: `hermes config path` failed: Error: Profile 'third' does "
                              "not exist\n")

    def test_where_the_list_is_empty_the_default_agent_is_spoken_of(self):
        files.remove(hermes.agents_file(paths.dirs()))
        self.on_chatgpt()
        status, out, _ = self.jobos("account")
        self.assertEqual((status, out), (
            0, f"The Hermes agent at {self.home} {self.ON_CHATGPT}{self.LIMITS}\n"))

    def test_account_changes_nothing(self):
        self.works_for("acme", "second")
        self.on_claude()
        self.jobos("account")
        self.jobos("account", "--profile", "second")
        asks = ("config path", "config get ", "auth status ", "auth list ", "usage ")
        for call in self.world.calls():
            self.assertTrue(call.partition(" ")[2].partition(" ")[2].startswith(asks), call)
        self.assertEqual(set(self.world.calls("claude")), {"auth status"})

    def test_without_hermes_it_says_what_the_installation_says(self):
        with mock.patch.object(hermes, "program", return_value=None):
            status, out, err = self.jobos("account")
        self.assertEqual((status, out, err), (1, "", (
            "jobos: the `hermes` command was not found. Install Hermes Agent first "
            "(https://github.com/NousResearch/hermes-agent), then run this again.\n")))

    def test_a_word_that_can_be_a_token_is_in_no_message(self):
        token = "sk-" + "made-up-" * 6
        self.on_chatgpt()
        for first in ("usage", "auth status", "config get model.provider"):
            with self.subTest(fails=first):
                self.world.play(fails={first: f"refused {token} by https://example.com/{'a' * 40}"})
                _, out, err = self.jobos("account")
                self.assertNotIn(token, out + err)
                self.assertIn(f"refused ... by https://example.com/{'a' * 40}", out + err)

    def test_of_a_long_line_no_more_than_its_beginning_is_said(self):
        self.on_chatgpt()
        self.world.play(fails={"usage": "word " * 200})
        self.assertLess(len(self.says()), 600)

    def test_a_program_is_given_the_name_of_the_account_that_runs_it(self):
        """A server that is started at login can lack it, and then Claude's program says that
        nobody is signed in."""
        if files.WINDOWS:
            self.skipTest("Windows always names the account")
        import pwd
        name = pwd.getpwuid(os.getuid()).pw_name
        self.on_claude()
        self.jobos("account")
        for call in self.world.noted():
            self.assertEqual((call["seen"].get("USER"), call["seen"].get("LOGNAME")), (name, name))
        os.environ["USER"] = "another"
        self.jobos("account")
        self.assertEqual(self.world.noted()[-1]["seen"]["USER"], "another")

    def test_claudes_program_is_asked_without_the_keys_that_the_plugin_takes_away(self):
        self.on_claude()
        keys = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_FOUNDRY_API_KEY")
        os.environ.update(dict.fromkeys(keys, "made-up"))
        self.says()
        seen = {call["program"]: call["seen"].keys() & set(keys) for call in self.world.noted()}
        self.assertEqual(seen, {"claude": set(), "hermes": set(keys)})

    def test_a_directory_that_the_agent_is_set_to_is_handed_to_claudes_program(self):
        self.on_claude(email="other@example.com")
        own = self.tmp / "own"
        key = f"plugins.entries.{CLAUDE}.settings.claude_config_dir"
        self.world.claude(own)
        self.world.set(settings={key: str(own)})
        self.assertIn(f"as {WHO}. ", self.says())
        # The one that the program has by itself is not named to it: on a Mac it then looks for
        # the sign-in under another name.
        self.world.set(settings={key: "~/.claude"})
        self.assertIn("as other@example.com. ", self.says())
        self.assertNotIn("CLAUDE_CONFIG_DIR", self.world.noted()[-1]["seen"])


class Finds(Case):
    def test_hermes_is_found_where_its_installer_puts_it(self):
        for windows, place in ((False, ".local/bin"), (True, ".local/bin"), (True, "hermes/bin")):
            with self.subTest(windows=windows, place=place), \
                    mock.patch.object(hermes, "program", PROGRAM), \
                    mock.patch.object(files, "WINDOWS", windows):
                self.assertIsNone(accounts.hermes_command())
                path = self.world.install("hermes", self.world.user / place)
                self.assertEqual([Path(word) for word in accounts.hermes_command()], [path])
                path.unlink()

    def test_the_hermes_on_the_path_goes_first(self):
        self.world.install("hermes", self.world.user / ".local/bin")
        path = self.world.install("hermes")
        with mock.patch.object(hermes, "program", PROGRAM):
            self.assertEqual([Path(word) for word in accounts.hermes_command()], [path])

    def test_claudes_program_is_found_where_the_plugin_looks(self):
        self.assertIsNone(accounts._claude())
        with mock.patch.object(accounts, "SYSTEM_PLACES", (str(self.tmp / "system"),)):
            path = self.world.install("claude", self.tmp / "system")
            # On Windows the plugin looks in no directory of the system.
            for windows, found in ((True, None), (False, path)):
                with self.subTest(windows=windows), \
                        mock.patch.object(accounts, "WINDOWS", windows):
                    there = accounts._claude()
                    self.assertEqual(there and Path(there), found)
            for directory in (self.world.user / ".volta/bin", self.world.user / ".local/bin",
                              self.world.bin):
                with self.subTest(directory=directory):
                    path = self.world.install("claude", directory)
                    self.assertEqual(Path(accounts._claude()), path)


class Look(Case):
    """What the page is to show, plan by plan."""

    def look(self, profile=None):
        return accounts.look(accounts.Agent(profile, self.world.agent(profile), "acme"))

    def block(self, word):
        return next(block for block in self.look()["plans"] if block["plan"] == word)

    def test_every_plan_has_its_block_and_the_agent_its_sentence(self):
        self.world.install("claude")
        self.world.claude(planTier="max_20x")
        self.world.set(settings={"model.provider": CHATGPT, "model.default": "gpt-6-sol"},
                       logins=SIGNED_IN | {GROK: [{"who": WHO}]}, plugins={CLAUDE: "enabled"})
        limits = [{"label": "Session", "percent": 3.0}, {"label": "Weekly", "percent": 12.0}]
        with mock.patch.object(accounts, "has_button", lambda plan: plan != "grok"):
            found = self.look()
        self.assertEqual(found, {
            "profile": None, "name": "the default agent",
            "says": "The agent is set to your ChatGPT plan, Plus, with the model gpt-6-sol, and "
                    "is signed in.",
            "plans": [
                {"plan": "chatgpt", "name": "ChatGPT", "state": "answers",
                 "text": "Signed in, on the plan Plus. The agent is set to it.",
                 "used": limits, "besides": [], "button": True,
                 "command": "jobos hermes sign-in chatgpt"},
                {"plan": "claude", "name": "Claude", "state": "signed_in",
                 "text": "Signed in, on the plan Ultra. The agent is not set to it.",
                 "used": limits, "besides": [], "button": True,
                 "command": "jobos hermes sign-in claude"},
                {"plan": "grok", "name": "Grok", "state": "signed_in",
                 "text": "Signed in. The agent is not set to it.",
                 "used": [], "besides": [], "button": False,
                 "command": "jobos hermes sign-in grok"}]})

    def test_whose_account_it_is_stands_in_nothing_that_a_page_shows(self):
        """Claude's program says it, and the command alone passes it on."""
        self.world.install("claude")
        self.world.claude()
        self.world.set(settings={"model.provider": CLAUDE, "model.default": "sonnet"},
                       plugins={CLAUDE: "enabled"})
        found = self.look()
        self.assertIn("with the model sonnet, and is signed in.", found["says"])
        self.assertNotIn(WHO, json.dumps(found))
        self.assertIn(f"and is signed in as {WHO}.", self.jobos("account")[1])

    def test_an_agent_with_a_name_is_asked_and_named_by_it(self):
        self.world.set("second", settings={"model.provider": CHATGPT}, logins=SIGNED_IN)
        found = self.look("second")
        self.assertEqual((found["profile"], found["name"]), ("second", "second"))
        self.assertEqual(found["plans"][0]["state"], "answers")
        self.assertEqual(found["plans"][0]["command"],
                         "jobos hermes sign-in chatgpt --profile second")

    def test_a_plan_that_nobody_is_signed_in_to(self):
        self.world.install("claude")
        for word in accounts.PLANS:
            block = self.block(word)
            self.assertEqual((block["state"], block["text"]), ("signed_out", "Not signed in."))

    def test_a_claude_that_is_charged_by_use(self):
        """Claude's program alone says it here: without the plugin Hermes knows nothing of it."""
        self.world.install("claude")
        first = (" This is set in Claude's settings or in the environment, and has to be taken out "
                 "there first.")
        for auth, kind in (({"authMethod": "api_key"}, "an API key"),
                           ({"apiProvider": "bedrock"}, "another company's cloud")):
            with self.subTest(kind=kind):
                self.world.claude(**auth)
                block = self.block("claude")
                self.assertEqual((block["state"], block["text"], block["command"]), ("by_use", (
                    f"Claude's program on this computer is signed in with {kind}, which is charged "
                    f"by use and not on a plan.{first if 'cloud' in kind else ''}"),
                    "claude auth login --claudeai"))
                self.world.claude(loggedIn=False, **auth)
                self.assertEqual(self.block("claude")["state"], "signed_out")

    def test_a_stored_api_key_is_charged_by_use(self):
        self.world.set(logins={GROK: [{"who": "xai-key-1", "kind": "api_key"}]})
        block = self.block("grok")
        self.assertEqual((block["state"], block["text"], block["command"]), ("by_use", (
            "An API key is stored for Grok, which is charged by use and not on a plan."),
            "hermes auth remove xai-oauth 1"))

    def test_claudes_program_is_missing(self):
        block = self.block("claude")
        self.assertEqual(block["state"], "no_program")
        self.assertIn("needs Claude's own program", block["text"])
        self.assertIn("https://claude.ai/install.", block["command"])

    def test_the_line_that_installs_claude_is_the_one_for_this_system(self):
        for windows, install, words in (
                (False, "curl -fsSL https://claude.ai/install.sh | bash",
                 "Its makers install it with"),
                (True, "irm https://claude.ai/install.ps1 | iex",
                 "Its makers install it in PowerShell with")):
            # No program is started here. Where the system is no Windows, that asks for the
            # module `pwd`, and a real Windows has none.
            with self.subTest(windows=windows), mock.patch.object(accounts, "WINDOWS", windows):
                missing = accounts._no_claude()
                self.assertEqual(missing.command, install)
                self.assertTrue(missing.text.endswith(words), missing.text)

    def test_a_plan_that_cannot_be_asked_says_why(self):
        self.world.install("claude")
        self.world.play(fails={"auth status": "Error: the store is locked"})
        for word in accounts.PLANS:
            block = self.block(word)
            self.assertEqual((block["state"], block["text"]), (
                "not_told", "This could not be asked just now: Error: the store is locked."))

    def test_limits_that_cannot_be_asked_are_said_in_the_block(self):
        self.world.set(settings={"model.provider": CHATGPT}, logins=SIGNED_IN)
        self.world.play(fails={"usage": "the fetch failed"})
        self.assertEqual(self.block("chatgpt")["text"], (
            "Signed in. The agent is set to it. How much of the plan is used could not be asked: "
            "the fetch failed."))

    def test_no_more_than_four_programs_run_side_by_side(self):
        self.world.install("claude")
        self.world.claude()
        self.world.set(settings={"model.provider": CHATGPT}, logins=SIGNED_IN,
                       plugins={CLAUDE: "enabled"})
        began = [time for call in self.world_after_look() for time in (
            (call["began"], 1), (call["ended"], -1))]
        running = most = 0
        for _, change in sorted(began):
            running += change
            most = max(most, running)
        self.assertLessEqual(most, 4)

    def world_after_look(self):
        self.look()
        return self.world.noted()

    def test_four_questions_are_asked_at_the_same_time(self):
        """None of the four is answered before all of them were asked."""
        asked, four = accounts._Hermes([], None), threading.Barrier(4, timeout=30)
        self.assertEqual(sorted(accounts._side_by_side(asked, [four.wait] * 8)),
                         [0, 0, 1, 1, 2, 2, 3, 3])
        five = threading.Barrier(5, timeout=0.5)        # a fifth waits for one of them to end
        with self.assertRaises(threading.BrokenBarrierError):
            accounts._side_by_side(asked, [five.wait] * 5)

    def test_which_plans_a_page_can_sign_in_to_on_each_system(self):
        for system, plans in (("linux", {"chatgpt", "claude", "grok"}),
                              ("darwin", {"chatgpt", "grok"}), ("win32", {"claude"})):
            with self.subTest(system=system), mock.patch.object(sys, "platform", system):
                self.assertEqual({word for word in accounts.PLANS if accounts.has_button(word)},
                                 plans)


class Table(unittest.TestCase):
    def test_the_plans_are_those_of_the_table(self):
        self.assertEqual([tuple(plan) for plan in accounts.PLANS.values()], [
            ("chatgpt", "ChatGPT", "openai-codex", "gpt-6-sol", ("openai.com",)),
            ("claude", "Claude", "claude-subscription-directsdk-experimental", "sonnet",
             ("claude.com", "claude.ai", "anthropic.com")),
            ("grok", "Grok", "xai-oauth", "grok-4.6", ("x.ai",))])
        self.assertEqual(list(accounts.PLANS), ["chatgpt", "claude", "grok"])

    NAMES = {"chatgpt": {"free": "Free", "go": "Go", "plus": "Plus", "prolite": "Pro 100",
                         "pro": "Pro 200", "promax": "Pro 500", "team": "Business",
                         "business": "Enterprise", "enterprise": "Enterprise", "edu": "Edu"},
             "claude": {"max_20x": "Ultra", "max_5x": "Max", "max": "Max", "pro": "Pro",
                        "team": "Team", "enterprise": "Enterprise"},
             "grok": {}}

    def test_each_plan_has_the_names_that_its_maker_gives_it(self):
        self.assertEqual(accounts.PLAN_NAMES, self.NAMES)
        for word, names in self.NAMES.items():
            for said, name in names.items():
                for typed in (said, said.title(), said.upper(), f" {said} "):
                    with self.subTest(plan=word, typed=typed):
                        self.assertEqual(accounts._called(accounts.PLANS[word], typed), name)

    def test_of_each_plan_an_unknown_word_stays_what_it_is(self):
        for word, plan in accounts.PLANS.items():
            with self.subTest(plan=word):
                self.assertEqual(accounts._called(plan, "Unheard Of"), '"unheard of"')
                self.assertEqual([accounts._called(plan, none) for none in (None, "", " ")],
                                 ["", "", ""])


if __name__ == "__main__":
    unittest.main()
