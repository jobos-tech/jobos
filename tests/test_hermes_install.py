"""`jobos hermes install`, with a stand-in for the `hermes` command."""

import argparse
import contextlib
import io
import json
import os
import sqlite3
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

from jobos import cli, hermes, hermes_plugin, hermes_records, paths
from jobos.server import run, running
from jobos.server.store import SCHEMA, Store, StoreError
from tests.test_hermes_plugin_evening import Context as Loaded
from tests.test_hermes_plugin_evening import Cron, load

FAKE = '''"""A stand-in for `hermes`: it answers what `jobos hermes install` asks, as the source of
Hermes Agent 1.1.1 has it.

Its agents live under the directory in FAKE_HERMES_ROOT: the default one there, a named one
in `profiles/NAME`. Every call is appended to `calls.json`.

The plugins that are switched on are in `enabled.json` and those that were switched off in
`disabled.json`, and a plugin that both name is off. Switching one on that is on does nothing.
Otherwise the gateway, which runs here, loads the plugin at that moment: `loads.json` has the
settings that it found at each load.

`platform_toolsets.json` has the toolsets of each platform for which a person chose them. A
plugin that is switched on is put into every such list, whatever the person chose, and one that
is switched off is taken out of them.

What was set is read back from `set.json`, in which `on`, `off` and their like have become the two
values of a switch, as Hermes makes them. `chats.json` has what the agent lists as the places that
it can send to. Without that file this is a Hermes that cannot list them. `auth_list.txt` has what
`hermes auth list` prints of the keys and the sign-ins that the agent can use.

A gateway that is installed or started looks at the scheduled jobs of every agent at once.
"""
import json
import os
import sys
import time
from pathlib import Path

root = Path(os.environ["FAKE_HERMES_ROOT"])
words = sys.argv[1:]
log = root / "calls.json"
calls = json.loads(log.read_text()) if log.exists() else []
calls.append(words)
log.write_text(json.dumps(calls))

home = root
if words[:1] == ["-p"]:
    if words[1] != "default":       # the name of the one that has none
        home = root / "profiles" / words[1]
    words = words[2:]
fails = os.environ.get("FAKE_HERMES_FAILS")
if fails and " ".join(words).startswith(fails):
    print("a line of noise")
    print("hermes: that did not work", file=sys.stderr)
    sys.exit(1)


def read(name, otherwise):
    return json.loads((home / name).read_text()) if (home / name).exists() else otherwise


def names(name):
    """A list of plugins. A setting that is no list names none."""
    found = read(name, [])
    return found if isinstance(found, list) else []


if words == ["config", "path"]:
    if os.environ.get("FAKE_HERMES_SAYS"):
        print(os.environ["FAKE_HERMES_SAYS"])
    else:
        print("a notice that Hermes prints first")
        print(home / "config.yaml")
elif words[:2] in (["plugins", "enable"], ["plugins", "disable"]):
    if not (home / "plugins" / words[2] / "plugin.yaml").is_file():
        print(f"hermes: no plugin {words[2]}", file=sys.stderr)
        sys.exit(1)
    to, other = "enabled.json", "disabled.json"
    if words[1] == "disable":
        to, other = other, to
    if words[2] in names(to) and words[2] not in names(other):
        print(f"Plugin '{words[2]}' is already {words[1]}d.")
        sys.exit()
    for name, plugins in ((to, names(to) + [words[2]]), (other, names(other))):
        kept = [each for each in plugins if name == to or each != words[2]]
        (home / name).write_text(json.dumps(sorted(set(kept))))
    platforms = read("platform_toolsets.json", None)
    if isinstance(platforms, dict):
        for toolsets in platforms.values():
            if isinstance(toolsets, list) and (words[1] == "enable") != (words[2] in toolsets):
                (toolsets.append if words[1] == "enable" else toolsets.remove)(words[2])
        (home / "platform_toolsets.json").write_text(json.dumps(platforms))
    if words[1] == "enable":
        loads = read("loads.json", []) + [read("set.json", {})]
        (home / "loads.json").write_text(json.dumps(loads))
elif words == ["config", "get", "plugins.entries.jobos.settings", "--json"]:
    kept = {key.rsplit(".", 1)[1]: value for key, value in read("set.json", {}).items()
            if key.startswith(words[2] + ".")}
    if not kept:
        print(f"Config key not set: {words[2]}", file=sys.stderr)
        sys.exit(1)
    print("a notice that Hermes prints first")
    print(json.dumps(kept))
elif words == ["send", "--list", "--json"] and (home / "chats.json").exists():
    print("a notice that Hermes prints first")
    print(json.dumps(json.loads((home / "chats.json").read_text()), indent=2))
elif words[:2] == ["config", "get"] and words[3:] == ["--json"]:
    name = words[2].removeprefix("plugins.") + ".json"
    if not (home / name).exists():
        print(f"Config key not set: {words[2]}", file=sys.stderr)
        sys.exit(1)
    print("a notice that Hermes prints first")
    print((home / name).read_text())
elif words == ["auth", "list"] and (home / "auth_list.txt").exists():
    print((home / "auth_list.txt").read_text())
elif words[:2] in (["gateway", "install"], ["gateway", "start"]):
    for each in (root, *(root / "profiles").iterdir()):
        (each / "cron").mkdir(exist_ok=True)
        (each / "cron" / "ticker_heartbeat").write_text(str(time.time()))
elif words[:2] == ["config", "set"]:
    value = {"on": True, "yes": True, "true": True, "off": False, "no": False,
             "false": False}.get(words[3].lower(), words[3])
    (home / "set.json").write_text(json.dumps(read("set.json", {}) | {words[2]: value}))
else:
    print(f"hermes: unknown command {words}", file=sys.stderr)
    sys.exit(2)
'''

MEETINGS = ("The record of each meeting ", "No record of a meeting ", "Meetings are not told: ",
            "Records are written only while ", "Hermes did not say which chats ",
            "Hermes lists no chat ", "Nobody has said yet whether this agent writes ")
"""How the lines begin that an install prints about the records of meetings. They have tests of
their own in `tests/test_hermes_install_records.py`."""


def about_meetings(lines):
    return [line for line in lines if line.startswith(MEETINGS)]


def as_on(system):
    """Have an install start Hermes in the background as on this system, whichever runs the tests.
    What it prints of that differs by system."""
    return mock.patch.object(hermes_records.Meetings.start, "__defaults__", (system,))


def without_meetings(out):
    """What an install prints of everything else."""
    return "".join(line for line in out.splitlines(True) if not line.startswith(MEETINGS))


class Install(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.root = self.tmp / "hermes"
        (self.root / "profiles" / "acme-agent").mkdir(parents=True)
        fake = self.tmp / "fake_hermes.py"
        fake.write_text(FAKE, encoding="utf-8")
        for patch in (
                mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.tmp / "jobos"),
                                             "FAKE_HERMES_ROOT": str(self.root)}),
                mock.patch.object(hermes, "LAUNCHED", self.tmp / "launched.plist"),
                # The system runs the gateway. What is said where it does not is in
                # `tests/test_gateway_restart_named.py`.
                mock.patch.object(hermes, "in_its_terminal", lambda: ""),
                as_on("linux"),
                mock.patch.object(hermes, "program", lambda: [sys.executable, str(fake)])):
            patch.start()
            self.addCleanup(patch.stop)
        self.dirs = paths.prepare(paths.dirs())
        store = Store(run.store_path(self.dirs))
        store.add_job("acme", "Acme Ltd")
        store.close()
        self.answers_with("openrouter")         # so the installation has nothing to say of it
        self.answers_with("openrouter", "acme-agent")

    def answers_with(self, provider, agent=None):
        """Have an agent's settings name the provider that answers, or none."""
        file = (self.root / "profiles" / agent if agent else self.root) / "model.provider.json"
        file.unlink(missing_ok=True)
        if provider is not None:
            file.write_text(json.dumps(provider))

    def run_command(self, *words):
        out, err = io.StringIO(), io.StringIO()
        # In the temporary directory, so that nothing a fault writes lands in the work tree.
        with contextlib.chdir(self.tmp), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            code = cli.main(list(words))
        return code, out.getvalue(), err.getvalue()

    def calls(self):
        return json.loads((self.root / "calls.json").read_text())

    def tree(self, top):
        """The files under `top`, each by its place below it."""
        return sorted(path.relative_to(top).as_posix()
                      for path in top.rglob("*") if path.is_file())

    def sets(self):
        """What Hermes was asked to set in all calls so far, as (key, value)."""
        return [tuple(call[-2:]) for call in self.calls() if "set" in call]

    def set_to(self, home=None):
        """The plugin's settings as the command left them with the agent, by their keys."""
        stored = json.loads(((home or self.root) / "set.json").read_text())
        return {key.removeprefix("plugins.entries.jobos.settings."): value
                for key, value in stored.items()}

    def test_the_plugin_is_copied_enabled_and_set_to_the_job(self):
        code, out, err = self.run_command("hermes", "install", "acme")
        self.assertEqual((code, err), (0, ""))
        target = self.root / "plugins" / "jobos"
        source = Path(hermes_plugin.__file__).parent
        self.assertEqual(self.tree(target), [
            "__init__.py", "clock.py", "evening.py", "following.py", "marks.py", "memory.py",
            "outcomes.py", "outward.py", "plugin.yaml", "powershell.py", "readers.py", "replies.py",
            "saved.py", "schemas.py", "section.py",
            "skills/evening/SKILL.md", "skills/meeting/SKILL.md", "skills/reply/SKILL.md",
            "statements.py", "tasks.py", "tools.py", "usage.py", "weeks.py", "words.py",
            "work.py"])
        for name in self.tree(target):
            self.assertEqual((target / name).read_bytes(), (source / name).read_bytes(), name)
        self.assertEqual(json.loads((self.root / "enabled.json").read_text()), ["jobos"])
        token_file = self.dirs.config / "owner-token"
        self.assertEqual(json.loads((self.root / "set.json").read_text()), {
            "plugins.entries.jobos.settings.job": "acme",
            "plugins.entries.jobos.settings.server": "http://127.0.0.1:8760",
            "plugins.entries.jobos.settings.token_file": str(token_file),
            "plugins.entries.jobos.settings.state_file": str(self.dirs.state / "server.json")})
        self.assertEqual(token_file.read_text().strip(), run.owner_token(self.dirs),
                         "the file the setting names holds the owner token")
        self.assertIn("Acme Ltd", out)
        self.assertIn(str(target), out)
        # The plugin is in place and has its settings before Hermes is asked to enable it. The
        # first question is for what was set before, and the last one for the agent's provider.
        self.assertEqual([call[:2] for call in self.calls()],
                         [["config", "path"], ["config", "get"]] + [["config", "set"]] * 4
                         + [["config", "get"], ["plugins", "enable"], ["config", "get"]])
        self.assertEqual(self.calls()[-1], ["config", "get", "model.provider", "--json"])

    def test_the_job_by_its_name_is_set_by_its_short_name(self):
        code, _, err = self.run_command("hermes", "install", " acme  LTD")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.set_to()["job"], "acme")
        self.assertEqual([agent["job"] for agent in hermes.known_agents(self.dirs)], ["acme"])

    def test_every_setting_that_the_plugin_reads_is_set_but_for_the_daily_pass(self):
        """`evening` turns the daily pass on, and `records` the records of meetings that come by
        themselves. Both are the person's to set, and an install that does not name one leaves it
        as it is."""
        self.assertEqual(self.run_command("hermes", "install", "acme")[0], 0)
        self.assertEqual(sorted(self.set_to()),
                         sorted(set(hermes_plugin.SETTINGS)
                                - {"evening", "evening_screens", "records", "replies",
                                   "replies_to", "deliver"}))
        self.assertEqual(hermes_plugin.SETTINGS["evening"], "")
        self.assertEqual(self.set_to()["state_file"], str(running.state_file(self.dirs)))

    def test_a_time_for_the_daily_pass_is_set_and_said(self):
        code, out, err = self.run_command("hermes", "install", "acme", "--evening", "18:30")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.set_to()["evening"], "18:30")
        self.assertEqual(self.sets()[-1], ("plugins.entries.jobos.settings.evening", "18:30"))
        self.assertEqual(sorted(self.set_to()),
                         sorted(set(hermes_plugin.SETTINGS)
                                - {"evening_screens", "records", "replies", "replies_to",
                                   "deliver"}))
        self.assertIn(
            "Every day at 18:30 the agent makes the records of the job's meetings and of the "
            "day. Hermes has the cron job `jobos-evening` for that from now on where a gateway "
            "runs, and otherwise from the gateway's next start on. Scheduled jobs run only while "
            "Hermes's gateway runs: `hermes cron status` says whether it does.\n", out)
        self.assertEqual(len(without_meetings(out).splitlines()), 4,
                         "the two lines about the tools, this one, and the one about the answer "
                         "of a run")

    def test_the_way_to_see_the_gateway_is_named_for_the_agent_that_was_named(self):
        code, out, _ = self.run_command("hermes", "install", "acme", "--evening", "07:05",
                                        "--profile", "acme-agent")
        self.assertEqual(code, 0)
        self.assertEqual(self.set_to(self.root / "profiles" / "acme-agent")["evening"], "07:05")
        self.assertIn("Every day at 07:05 the agent", out)
        self.assertIn("`hermes -p acme-agent cron status` says whether it does.\n", out)

    def test_off_writes_the_empty_text_and_says_that_the_pass_is_off(self):
        self.assertEqual(self.run_command("hermes", "install", "acme", "--evening", "18:30")[0], 0)
        code, out, err = self.run_command("hermes", "install", "acme", "--evening", "off")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.set_to()["evening"], "")
        self.assertEqual(self.sets()[-1], ("plugins.entries.jobos.settings.evening", ""))
        self.assertEqual(without_meetings(out).splitlines()[2:],
                         ["The daily pass is off from now on where a gateway runs, and otherwise "
                          "from the gateway's next start on."])
        self.assertNotIn("Every day", out)

    def test_without_the_option_the_daily_pass_is_left_as_it_is(self):
        code, out, _ = self.run_command("hermes", "install", "acme")
        self.assertEqual(code, 0)
        self.assertNotIn("evening", self.set_to(), "a first install turned a pass on or off")
        self.assertEqual(len(without_meetings(out).splitlines()), 2)
        self.assertEqual(self.run_command("hermes", "install", "acme", "--evening", "18:30")[0], 0)
        asked = len(self.calls())
        code, out, _ = self.run_command("hermes", "install", "acme")
        self.assertEqual(code, 0)
        self.assertEqual(self.set_to()["evening"], "18:30", "a second install changed the pass")
        self.assertNotIn("plugins.entries.jobos.settings.evening",
                         [call[2] for call in self.calls()[asked:] if call[1:2] == ["set"]])
        self.assertEqual(len(without_meetings(out).splitlines()), 2)
        self.assertNotIn("daily pass", out)

    def test_an_agent_without_an_account_is_told_how_to_be_signed_in(self):
        """The last line says it, and only where the agent's settings name no provider."""
        told = ("No account is set for this agent yet. If you pay for ChatGPT, Claude or Grok, "
                "this signs it in to that plan: jobos hermes sign-in")
        for provider, last in ((None, True), ("auto", True), ("", True), ("openrouter", False)):
            with self.subTest(provider=provider):
                self.answers_with(provider)
                code, out, err = self.run_command("hermes", "install", "acme", "--evening", "off")
                self.assertEqual((code, err), (0, ""))
                self.assertEqual((out.splitlines()[-1] == told, out.count("No account")),
                                 (last, last))
        self.answers_with(None, "acme-agent")
        _, out, _ = self.run_command("hermes", "install", "acme", "--profile", "acme-agent")
        self.assertEqual(out.splitlines()[-1], f"{told} --profile acme-agent")

    def test_the_installation_has_worked_where_hermes_does_not_say_who_answers(self):
        with mock.patch.dict(os.environ, {"FAKE_HERMES_FAILS": "config get model.provider"}):
            code, out, err = self.run_command("hermes", "install", "acme")
        self.assertEqual((code, err), (0, ""))
        self.assertNotIn("No account", out)

    def test_a_time_that_is_none_is_wrong_usage_and_nothing_is_copied_or_set(self):
        for given in ("25:00", "7:5", "18:30 ", "6pm", "1830", "on", " off", "", "18:30:00"):
            with self.subTest(given=given):
                code, out, err = self.run_command("hermes", "install", "acme", "--evening", given)
                self.assertEqual((code, out), (2, ""))
                self.assertEqual(err, "jobos: --evening takes a time of day written HH:MM, such "
                                      f"as 18:30, or the word off. It was given {given!r}.\n")
                self.assertFalse((self.root / "calls.json").exists(), "Hermes was asked")
                self.assertFalse((self.root / "plugins").exists(), "the plugin was copied")
        # Wrong usage is said before the job is looked for.
        code, _, err = self.run_command("hermes", "install", "nowhere", "--evening", "late")
        self.assertEqual(code, 2)
        self.assertIn("--evening", err)

    def test_the_install_that_the_setup_offers_names_no_time_and_changes_none(self):
        """`jobos setup` installs with a job and an agent, and with nothing else."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            try:
                code = hermes._install(argparse.Namespace(job="acme", profile=None))
            except AttributeError as error:
                self.fail(f"the install needs more than a job and an agent: {error}")
        self.assertEqual(code, 0, out.getvalue())
        self.assertNotIn("evening", self.set_to())

    def test_the_plugin_reads_what_the_command_wrote_as_the_command_meant_it(self):
        """The command writes through `hermes config set`, which keeps a time and the empty
        text as text. The plugin, loaded with what was written, makes the job and pauses
        it."""
        cron = Cron()

        def start():
            loaded = Loaded(self.set_to(), cron)
            with self.assertNoLogs("jobos.hermes_plugin", "WARNING"):
                load(loaded)
            return [(job["schedule"], job["state"]) for job in cron.jobs.values()]

        self.assertEqual(self.run_command("hermes", "install", "acme")[0], 0)
        self.assertEqual(start(), [])
        self.assertEqual(self.run_command("hermes", "install", "acme", "--evening", "07:05")[0], 0)
        self.assertEqual(start(), [("5 7 * * *", "scheduled")])
        self.assertEqual(self.run_command("hermes", "install", "acme", "--evening", "off")[0], 0)
        self.assertEqual(start(), [("5 7 * * *", "paused")])
        self.assertEqual(self.run_command("hermes", "install", "acme", "--evening", "23:59")[0], 0)
        self.assertEqual(start(), [("59 23 * * *", "scheduled")])

    WRITTEN = (("off", '"off"'), ("no", '"no"'), ("007", '"007"'), ("1e5", '"1e5"'),
               ("2025", '"2025"'), ("0", '"0"'), ("3m", '"3m"'), ("inf", '"inf"'),
               ("acme", "acme"), ("y", "y"), ("one-2", "one-2"))
    """Short names of jobs, each with what `hermes config set` is handed for it."""

    def test_a_short_name_that_hermes_might_not_keep_as_text_is_handed_over_in_quotes(self):
        """`hermes config set` stores `off` as a switch and `007` as the number 7. A value
        in double quotes it stores as that text, with its quotes."""
        store = Store(run.store_path(self.dirs))
        for slug, _ in self.WRITTEN:
            if slug != "acme":
                store.add_job(slug, None)
        store.close()
        key = "plugins.entries.jobos.settings.job"
        for slug, written in self.WRITTEN:
            with self.subTest(job=slug):
                code, out, err = self.run_command("hermes", "install", slug)
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(self.sets()[-4], (key, written))
                self.assertEqual(self.set_to()["job"], written)
                self.assertIn(f"has the JobOS tools for {slug if slug != 'acme' else 'Acme Ltd'}: ",
                              out)
        # Only the job is written so: the other values are paths and an address.
        self.assertEqual({key: value for key, value in self.set_to().items() if key != "job"}, {
            "server": "http://127.0.0.1:8760",
            "token_file": str(self.dirs.config / "owner-token"),
            "state_file": str(self.dirs.state / "server.json")})

    def test_the_names_that_are_written_in_quotes_are_those_that_might_not_stay_text(self):
        words = ("true", "false", "yes", "no", "on", "off", "null", "none", "nil", "nan",
                 "inf", "infinity")
        self.assertEqual(sorted(hermes.NOT_KEPT), sorted(words))
        for word in words:
            self.assertEqual(hermes.as_text(word), f'"{word}"')
        for digit in "0123456789":
            for name in (digit, digit + "-job", digit + "e5", digit * 4):
                self.assertEqual(hermes.as_text(name), f'"{name}"')
        # Every other short name is written as it is, also one that holds such a word or
        # has a digit further on. `y` and `n` were seen to stay text.
        for name in ("acme", "globex", "y", "n", "t", "f", "o", "of", "one", "nonesuch", "no-1",
                     "on-call", "offer", "truely", "falsetto", "yes-or-no", "nulls", "nil-0",
                     "nano", "info", "infinity-1", "a0", "x-007", "e5", "job-2025"):
            self.assertEqual(hermes.as_text(name), name)

    def test_an_agent_of_a_job_whose_name_was_written_in_quotes_has_the_tools_of_that_job(self):
        """The stand-in keeps a value in double quotes as stock Hermes does: as that text
        with its quotes. The plugin, called with what the command set, asks for the job."""
        store = Store(run.store_path(self.dirs))
        store.add_job("off", "Off Ltd")
        store.close()
        self.assertEqual(self.run_command("hermes", "install", "off")[0], 0)
        stop, ready = threading.Event(), threading.Event()
        thread = threading.Thread(target=run.serve, args=(self.dirs,), kwargs={
            "listen": "127.0.0.1:0", "stop": stop, "ready": ready})
        thread.start()
        self.addCleanup(thread.join, 10)
        self.addCleanup(stop.set)
        self.assertTrue(ready.wait(10))
        settings, handlers = self.set_to(), {}
        self.assertEqual(settings["job"], '"off"')
        load(types.SimpleNamespace(
            get_config=lambda key, default=None: settings.get(key, default),
            register_tool=lambda name, toolset, schema, handler: handlers.update({name: handler}),
            register_skill=lambda name, path: None,
            cron=types.SimpleNamespace(list_jobs=lambda: [])))
        self.assertEqual(json.loads(handlers["jobos_computers"]({})),
                         {"job": "off", "computers": []})

    def test_the_agent_finds_the_server_on_whatever_port_it_listens(self):
        """The agent is set up while the server's settings name one port, and the server is
        then started on another. The plugin, called with what the command set, finds it."""
        self.assertEqual(self.run_command("hermes", "install", "acme")[0], 0)
        stop, ready = threading.Event(), threading.Event()
        thread = threading.Thread(target=run.serve, args=(self.dirs,), kwargs={
            "listen": "127.0.0.1:0", "stop": stop, "ready": ready})
        thread.start()
        self.addCleanup(thread.join, 10)
        self.addCleanup(stop.set)
        self.assertTrue(ready.wait(10))
        settings, handlers = self.set_to(), {}
        self.assertNotEqual(settings["server"],
                            f"http://127.0.0.1:{running.find(self.dirs)['port']}")
        load(types.SimpleNamespace(
            get_config=lambda key, default=None: settings.get(key, default),
            register_tool=lambda name, toolset, schema, handler: handlers.update({name: handler}),
            register_skill=lambda name, path: None,
            cron=types.SimpleNamespace(list_jobs=lambda: [])))
        self.assertEqual(json.loads(handlers["jobos_computers"]({})),
                         {"job": "acme", "computers": []})

    def test_the_tools_it_names_are_the_ones_the_plugin_registers(self):
        """The sentence that names the tools is made from the plugin's own list, so that it
        names a tool that is added to the plugin without a change to the command."""
        registered = []
        load(types.SimpleNamespace(
            get_config=lambda key, default=None: default,
            register_tool=lambda name, **more: registered.append(name),
            register_skill=lambda name, path: None,
            cron=types.SimpleNamespace(list_jobs=lambda: [])))
        code, out, _ = self.run_command("hermes", "install", "acme")
        self.assertEqual(code, 0)
        self.assertIn("has the JobOS tools for Acme Ltd: "
                      f"{', '.join(registered[:-1])} and {registered[-1]}.\n", out)

        further = {"name": "jobos_further", "description": "A tool that is still to come.",
                   "parameters": {"type": "object", "properties": {}, "required": []}}
        with mock.patch.object(hermes_plugin.schemas, "FURTHER", further, create=True):
            code, out, _ = self.run_command("hermes", "install", "acme")
        self.assertEqual(code, 0)
        self.assertIn(f"for Acme Ltd: {', '.join(registered)} and jobos_further.\n", out)

    def test_the_address_is_loopback_on_the_servers_own_port(self):
        (self.dirs.config / "server.json").write_text(
            json.dumps({"listen": "0.0.0.0:8899", "url": "http://tower:8899"}))
        self.assertEqual(self.run_command("hermes", "install", "acme")[0], 0)
        self.assertEqual(json.loads((self.root / "set.json").read_text())[
            "plugins.entries.jobos.settings.server"], "http://127.0.0.1:8899")

    def test_a_named_agent_gets_it_in_its_own_home(self):
        code, _, err = self.run_command("hermes", "install", "acme", "--profile", "acme-agent")
        self.assertEqual((code, err), (0, ""))
        home = self.root / "profiles" / "acme-agent"
        self.assertTrue((home / "plugins" / "jobos" / "plugin.yaml").is_file())
        self.assertTrue((home / "set.json").is_file())
        self.assertFalse((self.root / "plugins").exists(), "not into the default agent")
        self.assertTrue(all(call[:2] == ["-p", "acme-agent"] for call in self.calls()))

    def test_a_second_install_replaces_the_first(self):
        self.assertEqual(self.run_command("hermes", "install", "acme")[0], 0)
        target = self.root / "plugins" / "jobos"
        # What an older version of the plugin had, and this one has not.
        gone = ("old_module.py", "old.yaml", "skills/morning/SKILL.md")
        # What the person put there, and what Python and other programs keep there.
        stays = ("notes.txt", "skills/morning/notes.txt", "skills/evening/mine.md",
                 "skills/README.md", "skills/deep/down/SKILL.md",
                 "__pycache__/tools.cpython-311.pyc", "sub/module.py")
        for name in gone + stays:
            (target / name).parent.mkdir(parents=True, exist_ok=True)
            (target / name).write_text("not of this version\n")
        edited = ("tools.py", "skills/evening/SKILL.md")
        for name in edited:
            (target / name).write_text("edited\n")
        # A directory where a skill's file would be is nobody's file to remove.
        (target / "skills" / "odd" / "SKILL.md").mkdir(parents=True)
        code, _, err = self.run_command("hermes", "install", "acme")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual([name for name in gone if (target / name).exists()], [])
        self.assertEqual([name for name in stays if not (target / name).exists()], [],
                         "only the plugin's own files go")
        self.assertTrue((target / "skills" / "odd" / "SKILL.md").is_dir())
        source = Path(hermes_plugin.__file__).parent
        for name in edited:
            self.assertEqual((target / name).read_bytes(), (source / name).read_bytes(), name)

    def test_only_the_plugins_own_kinds_of_file_are_copied(self):
        """The `.py` and `.yaml` files of the plugin's directory, and the `SKILL.md` of each
        directory under `skills`."""
        source = self.tmp / "source"
        for name in ("__init__.py", "plugin.yaml", "notes.txt", "SKILL.md",
                     "skills/a/SKILL.md", "skills/a/other.md", "skills/a/skill.py",
                     "skills/README.md", "skills/b/deeper/SKILL.md",
                     "__pycache__/tools.cpython-311.pyc", "sub/module.py", "sub/plugin.yaml"):
            (source / name).parent.mkdir(parents=True, exist_ok=True)
            (source / name).write_text(name)
        (source / "directory.py").mkdir()
        (source / "skills" / "c" / "SKILL.md").mkdir(parents=True)
        home = self.tmp / "home"
        with mock.patch.object(hermes_plugin, "__file__", str(source / "__init__.py")):
            try:
                target = hermes.copy_plugin(home)
            except OSError as error:
                self.fail(f"something that is no file of the plugin was copied: {error}")
        self.assertEqual(target, home / "plugins" / "jobos")
        self.assertEqual(self.tree(target), ["__init__.py", "plugin.yaml", "skills/a/SKILL.md"])
        self.assertEqual((target / "skills" / "a" / "SKILL.md").read_text(), "skills/a/SKILL.md")
        self.assertEqual(sorted(path.name for path in target.iterdir()),
                         ["__init__.py", "plugin.yaml", "skills"], "an empty directory was made")

    def test_what_keeps_it_from_working_is_said(self):
        code, _, err = self.run_command("hermes", "install", "nowhere")
        self.assertEqual(code, 1)
        self.assertIn("nowhere", err)
        self.assertFalse((self.root / "calls.json").exists(), "Hermes is not asked for a job "
                                                              "that does not exist")

        code, _, err = self.run_command("hermes", "install", "acme", "--profile", "nobody")
        self.assertEqual(code, 1)
        self.assertIn("nobody", err)
        self.assertIn("hermes profile list", err)
        self.assertFalse((self.root / "profiles" / "nobody").exists(), "no home is made up")

        for fails in ("config path", "plugins enable", "config set"):
            with self.subTest(fails=fails), \
                    mock.patch.dict(os.environ, {"FAKE_HERMES_FAILS": fails}):
                code, _, err = self.run_command("hermes", "install", "acme")
                self.assertEqual(code, 1)
                self.assertIn(f"`hermes {fails}", err)
                self.assertIn("that did not work", err)
                self.assertNotIn("noise", err)

        with mock.patch.object(hermes, "program", lambda: None):
            code, _, err = self.run_command("hermes", "install", "acme")
        self.assertEqual(code, 1)
        self.assertIn("Install Hermes Agent first", err)

    def one_line(self, *words):
        """The one line that the command prints to standard error where it cannot go on. It
        ends with status 1 there and prints nothing else, a traceback least of all."""
        try:
            code, out, err = self.run_command(*words)
        except Exception as error:
            self.fail(f"the command ended in a traceback: {error!r}")
        self.assertEqual((code, out), (1, ""))
        self.assertTrue(err.startswith("jobos: "), err)
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertNotIn("Traceback", err)
        return err

    def asked_to_change(self):
        """What Hermes was asked to enable, to disable or to set."""
        log = self.root / "calls.json"
        return [call for call in (self.calls() if log.exists() else [])
                if {"enable", "disable", "set"} & set(call)]

    def test_records_that_cannot_be_opened_are_said_in_one_line(self):
        raw = sqlite3.connect(run.store_path(self.dirs))
        raw.execute("UPDATE meta SET value = ? WHERE key = 'schema'", (str(SCHEMA + 1),))
        raw.commit()
        raw.close()
        err = self.one_line("hermes", "install", "acme")
        self.assertIn(f"{run.store_path(self.dirs)} has schema {SCHEMA + 1}", err)
        self.assertIn("a newer JobOS wrote it", err)
        self.assertFalse((self.root / "calls.json").exists(), "Hermes was asked")
        # Whatever the records refuse when they are opened is said so, and not this alone.
        with mock.patch.object(hermes, "Store", side_effect=StoreError(
                "records", "the records are in a file that cannot be read")):
            err = self.one_line("hermes", "install", "acme", "--evening", "18:30")
        self.assertEqual(err, "jobos: the records are in a file that cannot be read\n")
        self.assertFalse((self.root / "plugins").exists(), "the plugin was copied")

    def test_a_listen_setting_that_cannot_be_used_is_said_before_the_agent_is_touched(self):
        """The plugin is told the port from the server's settings. Where they name no
        address that can be listened on, nothing of the agent is changed."""
        for listen in ("tower", "127.0.0.1:port", ":8760", "127.0.0.1:70000"):
            for profile in ((), ("--profile", "acme-agent")):
                with self.subTest(listen=listen, profile=profile):
                    (self.dirs.config / "server.json").write_text(
                        json.dumps({"listen": listen}), encoding="utf-8")
                    err = self.one_line("hermes", "install", "acme", *profile)
                    self.assertEqual(
                        err, f"jobos: an address to listen on is HOST:PORT, not {listen!r}\n")
                    self.assertEqual(self.asked_to_change(), [])
                    self.assertEqual([path for path in self.root.rglob("*")
                                      if path.name in ("plugins", "enabled.json", "set.json")],
                                     [], "the agent's home was changed")
        # The control: with an address that can be listened on, the same command goes through.
        (self.dirs.config / "server.json").write_text(
            json.dumps({"listen": "127.0.0.1:8899"}), encoding="utf-8")
        self.assertEqual(self.run_command("hermes", "install", "acme")[0], 0)
        self.assertEqual(len(self.asked_to_change()), 5)

    def test_an_owner_token_that_cannot_be_read_is_said_before_the_agent_is_touched(self):
        token = self.dirs.config / "owner-token"
        token.mkdir()       # where the file with the token belongs
        err = self.one_line("hermes", "install", "acme")
        # The file is named as it is written. Python's own words for an error of the system
        # begin with its number and have the path in quotes, on Windows with every backslash
        # twice.
        self.assertTrue(err.startswith(f"jobos: {token} cannot be used: "), err)
        self.assertEqual(self.asked_to_change(), [])
        self.assertFalse((self.root / "plugins").exists(), "the plugin was copied")

    def test_what_hermes_prints_is_taken_for_the_home_only_if_it_names_the_config_file(self):
        for says in ("Welcome to Hermes", "config.yaml", str(self.root / "notes.txt")):
            with self.subTest(says=says), \
                    mock.patch.dict(os.environ, {"FAKE_HERMES_SAYS": says}):
                code, _, err = self.run_command("hermes", "install", "acme")
                self.assertEqual(code, 1)
                self.assertIn("`hermes config path`", err)
                self.assertFalse((self.tmp / "plugins").exists())
                self.assertFalse((self.root / "plugins").exists())


if __name__ == "__main__":
    unittest.main()
