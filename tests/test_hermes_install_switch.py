"""That what `jobos hermes install` sets reaches a Hermes gateway that is running: the order in
which the command asks Hermes, and the switch of the plugin, which is when the gateway loads it."""

import ast
import json
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from jobos import hermes
from jobos.server import run
from jobos.server.store import Store
from tests import forked
from tests import test_hermes_install as their
from tests.test_hermes_plugin_evening import Context, Cron, load

SETTINGS = "plugins.entries.jobos.settings."


class Gateway(their.Install):
    """The computer of `tests/test_hermes_install.py`, with its stand-in for `hermes`, whose
    gateway runs. The tests of that module are run there and not here a second time."""

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(subprocess, "run", forked.run("fake_hermes.py")))
        self.cron = Cron()
        self.named = self.root / "profiles" / "acme-agent"

    def install(self, *words):
        """An install that goes through. Returns what it printed, but for the records of
        meetings."""
        code, out, err = self.run_command("hermes", "install", "acme", *words)
        self.assertEqual((code, err), (0, ""))
        return their.without_meetings(out)

    def asked(self):
        """The calls of `hermes` since this was last asked, each by its first three words,
        without the agent that it names and without the way to a setting of the plugin. The
        question for the agent's provider, with which an install ends, is left out."""
        calls = [call[2:] if call[0] == "-p" else call for call in self.calls()]
        (self.root / "calls.json").unlink()
        return [" ".join(call[:3]).replace(SETTINGS, "") for call in calls
                if call[:3] != ["config", "get", "model.provider"]]

    def plugins(self, home=None, **lists):
        """Have the agent's settings hold these lists of plugins, `enabled` and `disabled`.
        Returns the two as they are, None for one that is not set."""
        files = {name: (home or self.root) / f"{name}.json" for name in ("enabled", "disabled")}
        for name, plugins in lists.items():
            files[name].unlink(missing_ok=True)
            if plugins is not None:
                files[name].write_text(json.dumps(plugins))
        return tuple(json.loads(path.read_text()) if path.exists() else None
                     for path in files.values())

    def platforms(self, home=None):
        """The file in which the stand-in keeps the toolsets of the agent's platforms."""
        return (home or self.root) / "platform_toolsets.json"

    def gateway(self, home=None):
        """Load the plugin as the gateway did since this was last asked: once for each time that
        it was switched on, with the settings that were written at that moment. Returns the
        daily jobs that there are after each load, as (schedule, state, delivery)."""
        noted = (home or self.root) / "loads.json"
        loads = json.loads(noted.read_text()) if noted.exists() else []
        noted.unlink(missing_ok=True)
        after = []
        for settings in loads:
            load(Context({key.removeprefix(SETTINGS): value for key, value in settings.items()},
                         self.cron))
            after.append([(job["schedule"], job["state"], job["deliver"])
                          for job in self.cron.jobs.values()])
        return after


for _name in dir(their.Install):
    if _name.startswith("test_"):
        setattr(Gateway, _name, None)


class Reaches(Gateway):
    def test_the_daily_job_is_as_the_command_was_told_right_after_it(self):
        """Nothing but the switch has the gateway load the plugin here, and it does so once for
        each install."""
        for words, jobs in (
                ((), []),
                (("--evening", "18:30"), [("30 18 * * *", "scheduled", "local")]),
                (("--evening", "07:05"), [("5 7 * * *", "scheduled", "local")]),
                (("--deliver", "inbox"), [("5 7 * * *", "scheduled", "inbox")]),
                (("--evening", "18:30", "--deliver", "off"),
                 [("30 18 * * *", "scheduled", "local")]),
                (("--evening", "off"), [("30 18 * * *", "paused", "local")])):
            with self.subTest(words=words):
                self.install(*words)
                self.assertEqual(self.gateway(), [jobs])

    def test_a_new_agent_has_its_daily_job_with_the_first_install(self):
        self.install("--evening", "18:30", "--deliver", "inbox", "--profile", "acme-agent")
        self.assertEqual(self.gateway(self.named), [[("30 18 * * *", "scheduled", "inbox")]])
        self.assertEqual(self.gateway(), [], "another agent was switched on")

    WRITTEN = ["config path", f"config get {SETTINGS.removesuffix('.')}", "send --list --json"] + [
        f"config set {key}" for key in (
            "job", "server", "token_file", "state_file", "evening", "deliver", "records")]
    """What Hermes is asked first, whether the agent has the plugin or not: what was set before and
    which chats it knows, and then the settings."""

    ON, OFF = "plugins enable jobos", "plugins disable jobos"
    ENABLED, DISABLED = "config get plugins.enabled", "config get plugins.disabled"
    PLATFORMS = "config get platform_toolsets"

    def test_every_setting_is_written_before_the_switch_and_a_plugin_that_is_on_goes_off(self):
        """Hermes loads a plugin that the list `enabled` names and the list `disabled` does not.
        Only one that is on needs to be switched off, and one that both name is off."""
        for had, enabled, disabled, asked in (
                ("never the plugin", None, None, [self.ENABLED, self.ON]),
                ("other plugins only", ["another"], ["one more"], [self.ENABLED, self.ON]),
                ("the plugin switched off", [], ["jobos"], [self.ENABLED, self.ON]),
                ("the plugin switched on", ["jobos"], None,
                 [self.ENABLED, self.DISABLED, self.PLATFORMS, self.OFF, self.ON]),
                ("it and others switched on", ["another", "jobos"], ["one more"],
                 [self.ENABLED, self.DISABLED, self.PLATFORMS, self.OFF, self.ON]),
                ("the plugin in both lists", ["jobos"], ["jobos"],
                 [self.ENABLED, self.DISABLED, self.ON]),
                ("a text for a list, which names nothing to Hermes", "jobos", None,
                 [self.ENABLED, self.ON]),
                ("a text for the other list", ["jobos"], "jobos",
                 [self.ENABLED, self.DISABLED, self.PLATFORMS, self.OFF, self.ON])):
            for profile, home in (((), self.root), (("--profile", "acme-agent"), self.named)):
                with self.subTest(had=had, profile=profile):
                    self.plugins(home, enabled=enabled, disabled=disabled)
                    (home / "set.json").unlink(missing_ok=True)
                    self.install("--evening", "18:30", "--deliver", "inbox", *profile)
                    calls = self.calls()
                    self.assertEqual(self.asked(), self.WRITTEN + asked)
                    # Every one of them is about the agent that was named, or about none by name.
                    self.assertEqual({tuple(call[:2]) for call in calls if call[0] == "-p"},
                                     {("-p", "acme-agent")} if profile else set())
                    others = [[each for each in names if each != "jobos"]
                              if isinstance(names, list) else []
                              for names in (enabled, disabled)]
                    self.assertEqual(self.plugins(home), (sorted(others[0] + ["jobos"]), others[1]))
                    self.assertEqual(len(self.gateway(home)), 1)

    def test_a_list_that_hermes_does_not_tell_leaves_the_plugin_as_it_is(self):
        """Without an answer it is not known whether the plugin is on. A switch that does nothing
        would leave the gateway without the settings, and nobody would be told."""
        self.install()
        self.asked()
        with mock.patch.dict(os.environ, {"FAKE_HERMES_FAILS": "config get plugins.enabled"}):
            code, out, err = self.run_command("hermes", "install", "acme", "--evening", "18:30")
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(err, "jobos: `hermes config get plugins.enabled --json` failed: hermes: "
                              "that did not work\n")
        self.assertEqual([call for call in self.asked() if call.startswith("plugins")], [])


class Platforms(Gateway):
    """Switching a plugin on gives its tools to every platform that has a list of toolsets. So one
    that is on is switched off and on only where Hermes says that each such list has them."""

    AGENTS = ((), None), (("--profile", "acme-agent"), "named")

    def again(self, saved, profile, home):
        """Set the agent up, have its settings hold this for the toolsets of its platforms, as
        JSON or as any text, and set it up again with a time. Returns what that printed, and the
        calls of Hermes after the settings were written."""
        self.platforms(home).unlink(missing_ok=True)
        self.install(*profile)
        self.gateway(home)
        self.asked()
        if saved is not None:
            self.platforms(home).write_text(saved)
        out = self.install("--evening", "07:05", *profile)
        self.assertEqual(self.set_to(home)["evening"], "07:05")
        self.assertEqual([agent["job"] for agent in hermes.known_agents(self.dirs)
                          if agent["home"] == str(home)], ["acme"])
        self.assertEqual(self.plugins(home)[0], ["jobos"])
        calls = self.asked()
        return out, calls[calls.index("config set evening") + 1:]

    READ = [Reaches.ENABLED, Reaches.DISABLED, Reaches.PLATFORMS]

    def test_the_plugin_is_switched_where_no_platform_lacks_its_tools(self):
        for saved in (None, "null", "{}", '{"telegram": ["hermes-telegram", "jobos"]}',
                      '{"cli": ["jobos", "vision"], "telegram": ["hermes-telegram", "jobos"]}'):
            for profile, home in self.AGENTS:
                with self.subTest(saved=saved, profile=profile):
                    home = getattr(self, home) if home else self.root
                    self.cron.jobs.clear()
                    out, calls = self.again(saved, profile, home)
                    self.assertEqual(calls, self.READ + [Reaches.OFF, Reaches.ON])
                    self.assertEqual(self.gateway(home), [[("5 7 * * *", "scheduled", "local")]])
                    self.assertNotIn("goes on by what it had", out)
                    # Each platform has what it had.
                    if saved is not None:
                        self.assertEqual(
                            {name: sorted(toolsets) for name, toolsets in
                             (json.loads(self.platforms(home).read_text()) or {}).items()},
                            json.loads(saved) or {})

    def stays(self, home, because, restart="`hermes -p default gateway restart`"):
        """The line that says why the plugin was left on, and when a gateway has the settings."""
        return (f"The plugin is in {home / 'plugins' / 'jobos'}. It was switched on already and "
                f"was not switched off and on again, because {because}. A gateway that is running "
                f"goes on by what it had, and has what was set now after {restart}.")

    OWN = ("`hermes -p default gateway restart`, or, where this agent has a gateway of its own, "
           "after `hermes -p acme-agent gateway restart`")

    def test_tools_that_were_taken_from_a_platform_are_not_given_back(self):
        """The settings are written, so the command ends well, and says what the gateway has."""
        for saved, named in (
                ({"cli": ["hermes-cli", "jobos"], "telegram": ["hermes-telegram"]},
                 "the platform telegram"),
                ({"telegram": []}, "the platform telegram"),
                ({"telegram": ["vision"], "cli": ["jobos"], "discord": ["terminal"]},
                 "the platforms telegram and discord"),
                ({"telegram": ["vision"], "discord": ["terminal"], "slack": ["web"]},
                 "the platforms telegram, discord and slack")):
            for profile, home in self.AGENTS:
                with self.subTest(saved=saved, profile=profile):
                    home, restart = (self.named, self.OWN) if home else (
                        self.root, "`hermes -p default gateway restart`")
                    out, calls = self.again(json.dumps(saved), profile, home)
                    self.assertEqual(calls, self.READ)
                    self.assertEqual(json.loads(self.platforms(home).read_text()), saved)
                    self.assertEqual(self.gateway(home), [])
                    self.assertEqual(out.splitlines()[1], self.stays(
                        home, f"Hermes would then give JobOS's tools back to {named}, from which "
                              "they were taken", restart))

    def test_an_answer_that_does_not_tell_it_for_certain_switches_nothing(self):
        """Hermes reads some texts as a list, as earlier versions of it wrote one. Nothing here
        guesses which."""
        unread = ("Hermes did not say for certain whether that would give JobOS's tools back to a "
                  "platform from which they were taken")
        for saved, fails in (
                ('{"cli": ["jobos"], "telegram": "[\'jobos\']"}', ""),
                ('{"cli": ["jobos"], "telegram": "jobos"}', ""),
                ('{"cli": ["jobos"], "telegram": null}', ""),
                ('{"cli": ["jobos"], "telegram": {"jobos": true}}', ""),
                ('["jobos"]', ""), ('"jobos"', ""), ("false", ""), ("cli: [jobos]", ""),
                ('{"cli": ["jobos"]}', "config get platform_toolsets")):
            with self.subTest(saved=saved, fails=fails), \
                    mock.patch.dict(os.environ, {"FAKE_HERMES_FAILS": fails}):
                out, calls = self.again(saved, (), self.root)
                self.assertEqual(calls, self.READ)
                self.assertEqual(self.platforms().read_text(), saved)
                self.assertEqual(self.gateway(), [])
                self.assertEqual(out.splitlines()[1], self.stays(self.root, unread))

    def test_a_plugin_that_is_off_is_switched_on_whatever_a_platform_has(self):
        """Nobody can have taken the tools of a plugin that was never there."""
        self.platforms().write_text('{"telegram": ["hermes-telegram"]}')
        self.install("--evening", "07:05")
        self.assertEqual(self.asked()[-2:], [Reaches.ENABLED, Reaches.ON])
        self.assertEqual(self.gateway(), [[("5 7 * * *", "scheduled", "local")]])

    def test_the_toolset_that_is_looked_for_is_the_one_of_the_plugins_tools(self):
        context = Context({})
        load(context)
        self.assertEqual({toolset for toolset, _, _ in context.tools.values()}, {hermes.PLUGIN})


class Says(Gateway):
    """All that the command prints. A gateway that is running has what was set at once where the
    plugin was switched on for it, and at its next start where the plugin was left on."""

    NOW = "from now on where a gateway runs, and otherwise from the gateway's next start on"
    LATER = "from the gateway's next start on"

    DAILY = ("Every day at 18:30 the agent makes the records of the job's meetings and of the "
             "day. Hermes has the cron job `jobos-evening` for that {since}. Scheduled jobs run "
             "only while Hermes's gateway runs: `{hermes} cron status` says whether it does.")
    NO_PASS = "The daily pass is off {since}."
    SENT = ("The day's record is sent to `telegram` when a daily pass is done, {since}. A day "
            "that holds nothing to record brings no message.")
    NO_TIME = " A pass runs only where a time is set for it with `--evening HH:MM`."
    KEPT = ("The records are kept as notes on the JobOS server, and the answer of a run is "
            "written to a file in the agent's home.")
    NOT_SENT = "No message is sent when a daily pass is done, {since}. " + KEPT
    NOT_SAID = KEPT + (" `--deliver TARGET` has the day's record sent to you as a message, to "
                       "`telegram` for example. A delivery that was set before is kept.")

    ASKED = (
        ((), []),
        (("--evening", "18:30"), [DAILY, NOT_SAID]),
        (("--evening", "off"), [NO_PASS]),
        (("--deliver", "telegram"), [SENT + NO_TIME]),
        (("--deliver", "off"), [NOT_SENT]),
        (("--evening", "18:30", "--deliver", "telegram"), [DAILY, SENT]),
        (("--evening", "18:30", "--deliver", "off"), [DAILY, NOT_SENT]),
        (("--evening", "off", "--deliver", "telegram"), [NO_PASS, SENT + NO_TIME]),
        (("--evening", "off", "--deliver", "off"), [NO_PASS, NOT_SENT]))
    """What the command is asked to set, and the lines after the two about the tools."""

    HAS_IT = (", so a gateway that is running has loaded it with what was set, and a session that "
              "is started from now on has the tools. A gateway that still answers without them has "
              "them after {restart}.")
    PLUGIN = (
        (None, None, "It was switched on" + HAS_IT, NOW),
        (["jobos"], None, "It was switched off and on again" + HAS_IT, NOW),
        (["jobos"], {"telegram": []},
         "It was switched on already and was not switched off and on again, because Hermes would "
         "then give JobOS's tools back to the platform telegram, from which they were taken. A "
         "gateway that is running goes on by what it had, and has what was set now after "
         "{restart}.", LATER))
    """What the agent has before: the plugins that are switched on and the toolsets of its
    platforms. Then what is said of the plugin, and since when a gateway has what was set."""

    AGENTS = (
        ((), None, "hermes", "`hermes -p default gateway restart`"),
        (("--profile", "acme-agent"), "named", "hermes -p acme-agent",
         "`hermes -p default gateway restart`, or, where this agent has a gateway of its own, "
         "after `hermes -p acme-agent gateway restart`"))

    def test_each_thing_that_is_set_is_said_with_when_a_gateway_has_it(self):
        for enabled, platforms, switch, since in self.PLUGIN:
            for profile, home, command, restart in self.AGENTS:
                home = getattr(self, home) if home else self.root
                for words, lines in self.ASKED:
                    with self.subTest(words=words, enabled=enabled, platforms=platforms,
                                      profile=profile):
                        self.plugins(home, enabled=enabled, disabled=None)
                        self.platforms(home).write_text(json.dumps(platforms))
                        tools, *rest = self.install(*words, *profile).splitlines()
                        self.assertRegex(tools, rf"^The Hermes agent at {re.escape(str(home))} "
                                                r"has the JobOS tools for Acme Ltd: jobos_")
                        self.assertEqual(rest, [
                            line.format(since=since, hermes=command, restart=restart) for line in
                            [f"The plugin is in {home / 'plugins' / 'jobos'}. {switch}", *lines]])

    def test_no_text_of_the_module_says_that_a_chat_or_any_start_of_hermes_does_it(self):
        """A chat is a client of the gateway and makes nothing. It is the gateway that loads the
        plugin, at its own start and when the plugin is switched on."""
        source = Path(hermes.__file__).read_text(encoding="utf-8")
        texts = [" ".join(node.value.split()) for node in ast.walk(ast.parse(source))
                 if isinstance(node, ast.Constant) and isinstance(node.value, str)]
        self.assertTrue("The daily pass is off" in texts, "the module's texts were not read")
        for said in ("starts a chat", "Hermes's next start"):
            self.assertEqual([text for text in texts if said in text], [])


class Fails(Gateway):
    """Where Hermes does not switch the plugin off, or not on again. What was written stays, and
    the list of agents is as it was: an agent on it was set up to the end."""

    def setUp(self):
        super().setUp()
        store = Store(run.store_path(self.dirs))
        store.add_job("globex", "Globex")
        store.close()

    def again(self, fails, *profile):
        """Set the agent up for `acme`, and then for `globex` and with a time, where Hermes fails
        at this. Returns what the second install printed to its standard error."""
        self.install(*profile)
        self.gateway(self.named if profile else self.root)
        self.asked()
        with mock.patch.dict(os.environ, {"FAKE_HERMES_FAILS": fails}):
            code, out, err = self.run_command("hermes", "install", "globex", "--evening", "07:05",
                                              *profile)
        self.assertEqual((code, out), (1, ""))
        return err

    def assertWritten(self, home):
        """The settings are those of the second install, and the list has the first."""
        settings = self.set_to(home)
        self.assertEqual((settings["job"], settings["evening"]), ("globex", "07:05"))
        self.assertEqual([(agent["home"], agent["job"]) for agent in
                          hermes.known_agents(self.dirs)], [(str(home), "acme")])

    OFF = "plugins disable jobos"
    AGENTS = (((), "root", "`hermes -p default gateway restart`", "hermes"),
              (("--profile", "acme-agent"), "named",
               "`hermes -p default gateway restart`, or, where this agent has a gateway of its "
               "own, after `hermes -p acme-agent gateway restart`", "hermes -p acme-agent"))
    """The options that name an agent, its home, what restarts its gateway, and the beginning of
    a command of Hermes for it."""

    def test_a_plugin_that_hermes_does_not_switch_off_stays_on(self):
        for profile, home, restart, _ in self.AGENTS:
            with self.subTest(profile=profile):
                home = getattr(self, home)
                (self.dirs.config / "agents.json").unlink(missing_ok=True)
                self.assertEqual(self.again("plugins disable", *profile), (
                    "jobos: `hermes plugins disable jobos` failed: hermes: that did not work\n"
                    "jobos: What was set is written, and a gateway that is running has it after "
                    f"{restart}.\n"))
                self.assertEqual(self.plugins(home)[0], ["jobos"])
                self.assertEqual(self.asked()[-1], self.OFF, "it was switched on all the same")
                self.assertEqual(self.gateway(home), [])
                self.assertWritten(home)

    def test_a_plugin_that_is_not_switched_on_again_is_off_and_the_command_for_it_is_named(self):
        for profile, home, _, command in self.AGENTS:
            with self.subTest(profile=profile):
                home = getattr(self, home)
                (self.dirs.config / "agents.json").unlink(missing_ok=True)
                self.cron.jobs.clear()
                err = self.again("plugins enable", *profile)
                self.assertEqual(err, (
                    "jobos: `hermes plugins enable jobos` failed: hermes: that did not work\n"
                    f"jobos: The JobOS plugin is switched off now in the Hermes agent at {home}, "
                    f"and `{command} plugins enable jobos` switches it on.\n"))
                self.assertEqual(self.plugins(home), ([], ["jobos"]))
                self.assertWritten(home)
                # The command that is named does it, and the gateway has what was set.
                [words] = re.findall(r"and `hermes ([^`]+)` switches it on", err)
                subprocess.run([*hermes.program(), *words.split()], check=True,
                               capture_output=True, timeout=60)
                self.assertEqual(self.plugins(home), (["jobos"], []))
                self.assertEqual(self.gateway(home), [[("5 7 * * *", "scheduled", "local")]])

    def test_the_next_install_goes_on_after_either(self):
        for fails in ("plugins disable", "plugins enable"):
            with self.subTest(fails=fails):
                self.platforms().write_text('{"telegram": ["hermes-telegram", "jobos"]}')
                self.again(fails)
                code, _, err = self.run_command("hermes", "install", "globex")
                self.assertEqual((code, err, self.plugins()), (0, "", (["jobos"], [])))
                self.assertEqual(self.gateway(), [[("5 7 * * *", "scheduled", "local")]])
                self.assertEqual([agent["job"] for agent in hermes.known_agents(self.dirs)],
                                 ["globex"])
                self.assertEqual(json.loads(self.platforms().read_text()),
                                 {"telegram": ["hermes-telegram", "jobos"]})

    def test_a_plugin_that_was_off_before_is_not_said_to_have_been_switched_off(self):
        for disabled in (None, ["jobos"]):
            with self.subTest(disabled=disabled):
                self.plugins(enabled=None, disabled=disabled)
                with mock.patch.dict(os.environ, {"FAKE_HERMES_FAILS": "plugins enable"}):
                    code, out, err = self.run_command("hermes", "install", "acme")
                self.assertEqual((code, out), (1, ""))
                self.assertEqual(err, "jobos: `hermes plugins enable jobos` failed: hermes: that "
                                      "did not work\n")
                self.assertEqual(hermes.known_agents(self.dirs), [])

    def test_a_list_of_agents_that_cannot_be_written_is_no_fault_of_the_switch(self):
        self.install()
        (self.dirs.config / "agents.json").unlink()
        (self.dirs.config / "agents.json").mkdir()
        code, out, err = self.run_command("hermes", "install", "acme")
        self.assertEqual((code, out, len(err.splitlines())), (1, "", 1), err)
        self.assertIn("agents.json", err)
        self.assertEqual(self.plugins(), (["jobos"], []))


if __name__ == "__main__":
    unittest.main()
