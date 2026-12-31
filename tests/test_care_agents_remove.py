"""`jobos hermes remove`, with a stand-in for the `hermes` command that has what a removal asks."""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from jobos import files, hermes
from jobos.client.recorder import supervisor
from tests import test_hermes_install as their

STOCK = '''"""A stand-in for `hermes` that answers `jobos hermes` in the words that the source of
Hermes Agent 1.1.1 has.

Its agents live under the directory in FAKE_HERMES_ROOT: the one that Hermes calls `default`
there, a named one in `profiles/NAME`. Where no agent is named, it speaks for the one in the
file `active_profile`, which `hermes profile use` writes. An agent's settings are in
`settings.json` and its scheduled jobs in `cron.json`. Every call is appended to `calls.json`.
"""
import json
import os
import shutil
import sys
from pathlib import Path

root = Path(os.environ["FAKE_HERMES_ROOT"])
words = sys.argv[1:]
log = root / "calls.json"
calls = json.loads(log.read_text()) if log.exists() else []
log.write_text(json.dumps(calls + [words]))


def end(said, where=sys.stderr):
    print(said, file=where)
    sys.exit(1)


name = "default"
if (root / "active_profile").exists():
    name = (root / "active_profile").read_text()
if words[:1] == ["-p"]:
    name, words = words[1], words[2:]
home = root if name == "default" else root / "profiles" / name
if not home.is_dir():
    end(f"Error: Profile '{name}' does not exist.")
if os.environ.get("FAKE_HERMES_FAILS") == " ".join(words[:2]):
    print("a line of noise")
    end("hermes: that did not work")


def read(name, otherwise):
    path = home / name
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else otherwise


def write(name, value):
    (home / name).write_text(json.dumps(value), encoding="utf-8")


settings, jobs = read("settings.json", {}), read("cron.json", [])
plugins = settings.setdefault("plugins", {})
enabled, disabled = plugins.setdefault("enabled", []), plugins.setdefault("disabled", [])


def way(key):
    """The mappings on the way to a setting, the outermost first, and the last word of its
    name. No mapping at all where the way is not there."""
    *between, last = key.split(".")
    found = [settings]
    for word in between:
        if word not in found[-1]:
            return [], last
        found.append(found[-1][word])
    return (found if last in found[-1] else []), last


def plugin(name):
    if not (home / "plugins" / name / "plugin.yaml").is_file():
        # Hermes breaks its lines at eighty characters where nobody watches.
        end(f"No plugin named '{name}'. Run `hermes plugins list` to see the exact names (nested\\n"
            "plugins use their full key, e.g. web/firecrawl).", sys.stdout)
    return name


if words == ["config", "path"]:
    print("a notice that Hermes prints first")
    print(home / "config.yaml")
elif words[:2] == ["config", "set"]:
    *between, last = words[2].split(".")
    at = settings
    for word in between:
        at = at.setdefault(word, {})
    at[last] = words[3]
    write("settings.json", settings)
elif words[:2] == ["config", "get"] and words[3:] == ["--json"]:
    found, last = way(words[2])
    if not found:
        end(f"Config key not set: {words[2]}")
    print("a notice that Hermes prints first")
    print(os.environ.get("FAKE_HERMES_SAYS") or json.dumps(found[-1][last], ensure_ascii=False))
elif words[:2] == ["config", "unset"]:
    found, last = way(words[2])
    if not found:
        end(f"Config key not set: {words[2]}")
    del found[-1][last]
    write("settings.json", settings)
    print(f"Unset {words[2]} from {home / 'config.yaml'}")
elif words[:2] == ["plugins", "enable"]:
    enabled.append(plugin(words[2]))
    disabled[:] = [each for each in disabled if each != words[2]]
    write("settings.json", settings)
elif words[:2] == ["plugins", "disable"]:
    if plugin(words[2]) in disabled and words[2] not in enabled:
        print(f"Plugin '{words[2]}' is already disabled.")
    else:
        # Before Hermes writes that a plugin is off, it can load it once more. JobOS's then
        # makes its daily job where a time is set for it and there is none.
        found, last = way("plugins.entries.jobos.settings.evening")
        if found and found[-1][last] and "jobos-evening" not in [job["name"] for job in jobs]:
            write("cron.json", jobs + [{"id": "0123456789ff", "name": "jobos-evening"}])
        enabled[:] = [each for each in enabled if each != words[2]]
        disabled[:] = [each for each in disabled if each != words[2]] + [words[2]]
        write("settings.json", settings)
        print(f"Plugin {words[2]} disabled.")
elif words[:2] == ["cron", "remove"]:
    found = [job["id"] for job in jobs if words[2] in (job["id"], job["name"])]
    if not found:
        end(f"Failed to remove job: Job with ID or name '{words[2]}' not found. Use "
            "cronjob(action='list') to inspect jobs.", sys.stdout)
    if len(found) > 1:
        end(f"Failed to remove job: Job name '{words[2]}' is ambiguous - matches {len(found)} "
            f"jobs: {', '.join(found)}. Use the job ID instead.", sys.stdout)
    write("cron.json", [job for job in jobs if job["id"] not in found])
    shutil.rmtree(home / "cron" / "output" / found[0], ignore_errors=True)
    print(f"Removed job: {words[2]} ({words[2]})")
else:
    print(f"hermes: unknown command {words}", file=sys.stderr)
    sys.exit(2)
'''

EVENING = {"id": "0123456789ab", "name": "jobos-evening"}
MINE = {"id": "ba9876543210", "name": "backup"}


class Stock(their.Install):
    """The computer of `tests/test_hermes_install.py` with the stand-in above. The tests of
    that module are run there and not here a second time."""

    def setUp(self):
        super().setUp()
        (self.tmp / "fake_hermes.py").write_text(STOCK, encoding="utf-8")
        self.named = self.root / "profiles" / "acme-agent"

    def install(self, *words):
        """Set an agent up with a daily pass, as a person does, and have it the daily job that
        the plugin makes. One of the person's own is beside it."""
        code, _, err = self.run_command("hermes", "install", "acme", "--evening", "18:30", *words)
        self.assertEqual((code, err), (0, ""))
        home = self.named if "--profile" in words else self.root
        self.write(home, "cron.json", [EVENING, MINE])
        (self.root / "calls.json").unlink()
        return home

    def remove(self, *words):
        return self.run_command("hermes", "remove", *words)

    def read(self, home, name):
        return json.loads((home / name).read_text(encoding="utf-8"))

    def write(self, home, name, value):
        (home / name).write_text(json.dumps(value), encoding="utf-8")

    def change(self, home, key, value):
        """Give one of the plugin's settings another value, or take it out with a None."""
        settings = self.read(home, "settings.json")
        kept = settings["plugins"]["entries"]["jobos"]["settings"]
        kept[key] = value
        if value is None:
            del kept[key]
        self.write(home, "settings.json", settings)

    def known(self):
        return [agent["home"] for agent in hermes.known_agents(self.dirs)]

    def state(self, home):
        """What of JobOS an agent has: whether its plugin is on, whether it has settings, the
        names of its scheduled jobs, and the files of its plugin."""
        plugins = self.read(home, "settings.json")["plugins"]
        return ("jobos" in plugins["enabled"], "jobos" in plugins.get("entries", {}),
                [job["name"] for job in self.read(home, "cron.json")],
                self.tree(home / "plugins" / "jobos"))

    GONE = (False, False, ["backup"], [])


for _name in dir(their.Install):
    if _name.startswith("test_"):
        setattr(Stock, _name, None)


class Remove(Stock):
    NO_GATEWAY = ("A session or a gateway that is started from now on has none of the JobOS "
                  "tools.")
    GATEWAY = ("A gateway that is running drops the JobOS tools at once, and a session that is "
               "started from now on has none. A gateway that still answers with them has none "
               "after {}.")
    TERMINAL = (" One that was started in a terminal runs from then on in the terminal in which "
                "that is typed.")
    STAYS = (" JobOS ends no gateway, also none that it had started for the records, because a "
             "messenger can hang on it. Where you need it for nothing else, `hermes -p default "
             "gateway stop` ends it, and `hermes -p default gateway uninstall` ends its start at "
             "login.")

    def said(self, home):
        """What the command prints of an agent that it took everything out of, while no gateway
        runs. Hermes keeps the name of what is switched off."""
        return (f"The JobOS plugin is switched off in the Hermes agent at {home}, which Hermes "
                f"notes under `plugins.disabled` in {home / 'config.yaml'}. {self.NO_GATEWAY}\n"
                f"The plugin's settings are out of {home / 'config.yaml'}.\n"
                f"The daily job `jobos-evening` of the Hermes agent at {home} is removed, and "
                "with it the answers that Hermes had saved of its runs. This changes none of the "
                "records that it made.\n"
                f"The plugin's files are removed from {home / 'plugins' / 'jobos'}.\n")

    def test_everything_of_jobos_is_taken_out_of_the_agent_and_nothing_else(self):
        home = self.install()
        settings = self.read(home, "settings.json")
        settings["plugins"]["enabled"].insert(0, "another")
        settings["plugins"]["entries"]["another"] = {"settings": {"job": "mine"}}
        self.write(home, "settings.json", settings)
        other = home / "plugins" / "another" / "plugin.yaml"
        other.parent.mkdir()
        other.write_text("name: another\n")
        self.assertEqual(self.remove(), (0, self.said(home), ""))
        self.assertEqual(self.state(home), self.GONE)
        self.assertFalse((home / "plugins" / "jobos").exists())
        self.assertTrue(other.is_file())
        self.assertEqual(self.read(home, "settings.json")["plugins"], {
            "enabled": ["another"], "disabled": ["jobos"],
            "entries": {"another": {"settings": {"job": "mine"}}}})
        self.assertEqual(self.known(), [])

    def test_the_plugin_is_off_before_its_job_is_removed(self):
        """Hermes can load a plugin once more while it switches it off, and this one makes its
        daily job where a time is set and the job is missing."""
        home = self.install()
        self.assertEqual(self.remove()[0], 0)
        self.assertEqual([call[2:4] for call in self.calls()], [
            ["config", "path"], ["config", "get"], ["plugins", "disable"], ["config", "unset"],
            ["cron", "remove"]])
        # The agent is named in every call, also the one that has no name of its own.
        self.assertEqual({tuple(call[:2]) for call in self.calls()}, {("-p", "default")})
        self.assertEqual(self.read(home, "cron.json"), [MINE])

    def test_the_line_that_restarts_a_gateway_is_given_where_one_runs(self):
        """Typed where none runs, it starts one. Hermes is not asked: a gateway notes its number
        in the home of its agent, and the one without a name serves every agent."""
        own, default = ("`hermes -p acme-agent gateway restart`",
                        "`hermes -p default gateway restart`")
        here = {"pid": os.getpid(), "start_time": int(supervisor.process_start(os.getpid()) or 0)
                if sys.platform.startswith("linux") else 1}
        ended = subprocess.Popen([sys.executable, "-c", ""])
        ended.wait()
        for name, noted, runs in (
                ("gateway.pid", here, True), ("gateway.pid", {"pid": os.getpid()}, True),
                ("gateway.pid", os.getpid(), True), ("gateway.pid", {"pid": ended.pid}, False),
                ("gateway.pid", {"pid": 0}, False), ("gateway.pid", {"pid": -1}, False),
                ("gateway.pid", {}, False),
                ("gateway.pid", {**here, "start_time": here["start_time"] - 1},
                 not sys.platform.startswith("linux")),
                ("gateway_state.json", {**here, "gateway_state": "running"}, True),
                ("gateway_state.json", {**here, "gateway_state": "stopped"}, False),
                ("gateway_state.json", {**here, "gateway_state": "startup_failed"}, False),
                ("gateway_state.json", here, False)):
            for at, line in ((self.root, default), (self.named, own)):
                with self.subTest(name, noted=noted, at=at):
                    home = self.install("--profile", "acme-agent")
                    self.write(at, name, noted)
                    status, out, _ = self.remove("--profile", "acme-agent")
                    (at / name).unlink()
                    self.assertEqual((status, home), (0, self.named))
                    self.assertIn(self.GATEWAY.format(line) if runs else self.NO_GATEWAY, out)
                    self.assertEqual("gateway restart" in out, runs)
                    self.assertEqual(self.TERMINAL in out, "in a terminal" in out)
        for at in (self.root, self.named):
            self.write(at, "gateway.pid", here)
        self.install("--profile", "acme-agent")
        self.assertIn(self.GATEWAY.format(f"{default} and {own}"),
                      self.remove("--profile", "acme-agent")[1])
        self.install()
        self.assertIn(self.GATEWAY.format(default), self.remove()[1])

    def test_where_the_gateway_goes_on_is_said_of_one_that_is_no_service(self):
        """The command that restarts it does not come back then: it is the gateway from there on."""
        line = self.GATEWAY.format("`hermes -p default gateway restart`")
        for can, ends in ((True, self.TERMINAL), (False, "")):
            with self.subTest(can), mock.patch.object(
                    hermes, "_can_have_a_terminal", return_value=can) as asked:
                self.install()
                self.write(self.root, "gateway.pid", {"pid": os.getpid()})
                self.assertIn(f"{line}{ends}{self.STAYS}\n", self.remove()[1])
                asked.assert_called_with(os.getpid())

    def test_one_that_stays_is_named_with_what_ends_it_and_its_start_at_login(self):
        """JobOS can have had it start at each login. It never does that in the name of one agent,
        and a gateway that Hermes started for a chat ends by itself."""
        for at, argv, stays in (
                (self.root, ["hermes", "gateway", "run"], True), (self.root, None, True),
                (self.root, ["hermes", "gateway", "run", "--quiet", "--idle-exit"], False),
                (self.named, ["hermes", "-p", "acme-agent", "gateway", "run"], False)):
            with self.subTest(at=at.name, argv=argv):
                self.install("--profile", "acme-agent")
                self.write(at, "gateway.pid", {"pid": os.getpid(), "argv": argv})
                out = self.remove("--profile", "acme-agent")[1]
                (at / "gateway.pid").unlink()
                self.assertIn("gateway restart`", out)
                self.assertEqual((self.STAYS in out, "login" in out), (stays, stays))

    @unittest.skipUnless(sys.platform.startswith("linux"), "asks what only Linux tells")
    def test_a_service_has_no_terminal(self):
        import pty

        waits = [sys.executable, "-c", "import sys; print('there', flush=True); sys.stdin.read()"]
        service = subprocess.Popen(waits, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   start_new_session=True)
        self.addCleanup(service.communicate)
        service.stdout.readline()
        self.assertFalse(hermes._can_have_a_terminal(service.pid))
        pid, end = pty.fork()
        if not pid:
            os.execv(waits[0], waits)
        try:
            os.read(end, 7)
            self.assertTrue(hermes._can_have_a_terminal(pid))
        finally:
            os.close(end)       # which ends it
            os.waitpid(pid, 0)
        self.assertTrue(hermes._can_have_a_terminal(pid), "nobody can tell any more")

    def test_a_named_agent_is_the_only_one_that_is_touched(self):
        home, default = self.install("--profile", "acme-agent"), self.install()
        before = self.state(default)
        self.assertEqual(self.remove("--profile", "acme-agent"), (0, self.said(home), ""))
        self.assertEqual((self.state(home), self.state(default)), (self.GONE, before))
        self.assertEqual(self.known(), [str(default)])

    def test_an_agent_without_a_daily_job_has_the_rest_taken_out(self):
        home = self.install()
        self.write(home, "cron.json", [MINE])
        self.change(home, "evening", "")
        code, out, err = self.remove()
        self.assertEqual((code, err, self.state(home)), (0, "", self.GONE))
        self.assertNotIn("daily job", out)

    def test_removed_twice_there_is_nothing_left_to_remove(self):
        home = self.install()
        self.assertEqual(self.remove()[0], 0)
        before = self.read(home, "settings.json")
        self.assertEqual(self.remove(), (0, (
            f"The Hermes agent at {home} was not on JobOS's list of agents. One that was "
            "installed before there was a list is not on it.\n"
            f"There was nothing of JobOS in the Hermes agent at {home}.\n"), ""))
        self.assertEqual((self.read(home, "settings.json"), self.known()), (before, []))

    def test_an_agent_that_is_not_on_the_list_is_told_of_and_removed_all_the_same(self):
        for words in ((), ("--profile", "acme-agent")):
            with self.subTest(words=words):
                home = self.install(*words)
                (self.dirs.config / "agents.json").unlink()
                self.assertEqual(self.remove(*words), (0, (
                    f"The Hermes agent at {home} was not on JobOS's list of agents. One that was "
                    f"installed before there was a list is not on it.\n{self.said(home)}"), ""))
                self.assertEqual(self.state(home), self.GONE)

    def test_a_file_that_jobos_did_not_put_there_stays_and_is_named(self):
        home = self.install()
        target = home / "plugins" / "jobos"
        mine = ("notes.txt", "skills/evening/mine.md", "sub/module.py")
        # An older version's files, and what Python keeps beside the plugin's.
        others = ("old_module.py", "skills/morning/SKILL.md", "__pycache__/tools.cpython-311.pyc",
                  "__pycache__/gone.cpython-315.opt-1.pyc")
        for name in mine + others:
            (target / name).parent.mkdir(parents=True, exist_ok=True)
            (target / name).write_text("not of this version\n")
        code, out, err = self.remove()
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.tree(target), sorted(mine))
        self.assertEqual(sorted(path.name for path in (target / "skills").iterdir()), ["evening"],
                         "a directory of the plugin's that is empty stays")
        self.assertEqual(out.splitlines()[-2:], [
            f"The plugin's files are removed from {target}.",
            f"What JobOS did not put there stays: {target / 'notes.txt'}, "
            f"{target / 'skills' / 'evening' / 'mine.md'}, {target / 'sub' / 'module.py'}."])
        self.assertEqual(self.known(), [], "a file of the person's is nothing that is left to do")

    def test_a_directory_that_is_a_link_is_the_persons_and_what_it_leads_to_is_kept(self):
        home = self.install()
        target, elsewhere = home / "plugins" / "jobos", self.tmp / "checkout"
        shutil.move(target, elsewhere)
        try:
            target.symlink_to(elsewhere, target_is_directory=True)
        except OSError as error:        # Windows lets only some accounts make one
            self.skipTest(f"no link can be made here: {error}")
        kept = self.tree(elsewhere)
        code, out, err = self.remove()
        self.assertEqual((code, err, self.tree(elsewhere)), (0, "", kept))
        self.assertTrue(target.is_symlink())
        self.assertEqual(out.splitlines()[-1], f"What JobOS did not put there stays: {target}.")
        self.assertNotIn("The plugin's files are removed", out)

    def test_the_function_returns_what_the_command_says_and_prints_nothing(self):
        home = self.install()
        [agent] = hermes.known_agents(self.dirs)
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(printed), \
                mock.patch.dict(os.environ, {"FAKE_HERMES_FAILS": "cron remove"}):
            removed = hermes.remove(self.dirs, agent)
        self.assertEqual(printed.getvalue(), "")
        done, left = removed
        self.assertEqual((done, left), (removed.done, removed.left))
        lines = self.said(home).splitlines()
        self.assertEqual(done, lines[:2] + lines[3:])
        self.assertEqual(left, [
            f"The daily job `jobos-evening` of the Hermes agent at {home} is still there: `hermes "
            "cron remove jobos-evening` failed: hermes: that did not work"])


class WhoseAgent(Stock):
    """Which agent is meant, and whose it is. Nothing is removed before both are clear."""

    ASKED = [["config", "path"], ["config", "get"]]

    def test_an_agent_of_another_jobos_keeps_everything_and_leaves_the_list(self):
        for key in ("token_file", "state_file"):
            with self.subTest(key=key):
                home = self.install()
                other = str(self.tmp / "other" / key)
                self.change(home, key, other)
                before = self.state(home)
                code, out, err = self.remove()
                self.assertEqual((code, out, err), (0, (
                    f"The Hermes agent at {home} works for another JobOS: its settings name "
                    f"{other}. Nothing was removed from it.\n"), ""))
                self.assertEqual((self.state(home), self.known()), (before, []))
                self.assertEqual([call[2:4] for call in self.calls()], self.ASKED)

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_an_agent_that_was_set_up_under_another_name_of_this_home_is_this_ones(self):
        """A link is on the way to the files that its settings name. That of the server is not
        there, because no server runs."""
        home = self.install()
        for key, path in hermes.own_files(self.dirs).items():
            os.symlink(Path(path).parent, self.tmp / key)
            self.change(home, key, str(self.tmp / key / Path(path).name))
        self.assertFalse((self.tmp / "state_file" / "server.json").exists())
        code, out, err = self.remove()
        self.assertEqual((code, err, self.state(home), self.known()), (0, "", self.GONE, []))
        self.assertNotIn("another JobOS", out)

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_an_agent_of_another_jobos_is_told_of_as_its_settings_name_that_one(self):
        """By a link, too, that has the name of this one's directory. A name that is no whole path
        is for the directory in which the agent runs, and not for that of this command, from which
        this one would lead to the file of this JobOS."""
        other = self.tmp / "other" / "config"
        other.mkdir(parents=True)
        os.symlink(self.tmp / "other", self.tmp / "way")
        from_here = os.path.relpath(hermes.own_files(self.dirs)["token_file"], self.tmp)
        for name in (str(self.tmp / "way" / "config" / "owner-token"), from_here, 7):
            with self.subTest(name):
                home = self.install()
                self.change(home, "token_file", name)
                before = self.state(home)
                self.assertEqual(self.remove(), (0, (
                    f"The Hermes agent at {home} works for another JobOS: its settings name "
                    f"{name}. Nothing was removed from it.\n"), ""))
                self.assertEqual((self.state(home), self.known()), (before, []))

    def test_settings_that_name_no_file_of_another_jobos_are_this_ones(self):
        """An agent that was installed before the plugin read the server's state file has no
        such setting. One that lost its settings has none."""
        for left_out in (("state_file",), ("token_file",), ("state_file", "token_file")):
            for value in (None, ""):
                with self.subTest(left_out=left_out, value=value):
                    home = self.install()
                    for key in left_out:
                        self.change(home, key, value)
                    self.assertEqual(self.remove()[0], 0)
                    self.assertEqual(self.state(home), self.GONE)
        home = self.install()
        settings = self.read(home, "settings.json")
        settings["plugins"]["entries"]["jobos"]["settings"] = "none that can be read"
        self.write(home, "settings.json", settings)
        self.assertEqual(self.remove()[0], 0)
        self.assertEqual(self.state(home), self.GONE)

    def test_nothing_but_the_two_files_decides_whose_agent_it_is(self):
        """A server that was given another port, and one whose settings name an address that
        cannot be used. The owner token is not made for the question."""
        home = self.install()
        (self.dirs.config / "owner-token").unlink()
        (self.dirs.config / "server.json").write_text(json.dumps({"listen": "nowhere"}))
        self.change(home, "server", "http://127.0.0.1:9999")
        code, _, err = self.remove()
        self.assertEqual((code, err, self.state(home)), (0, "", self.GONE))
        self.assertFalse((self.dirs.config / "owner-token").exists())

    def test_another_default_agent_is_not_taken_for_the_one_that_was_installed(self):
        """`hermes profile use` names the agent that `hermes` uses when none is named. The
        agent of the list is still the one that JobOS was installed for."""
        home = self.install()
        (self.root / "active_profile").write_text("acme-agent")
        self.assertEqual(self.remove()[0], 0)
        self.assertEqual((self.state(home), self.known()), (self.GONE, []))
        self.assertFalse((self.named / "settings.json").exists(), "the other agent was asked")

    def test_an_agent_that_was_the_default_when_it_was_installed_is_found_again(self):
        (self.root / "active_profile").write_text("acme-agent")
        code, _, err = self.run_command("hermes", "install", "acme")
        self.assertEqual((code, err, self.known()), (0, "", [str(self.named)]))
        self.write(self.named, "cron.json", [EVENING, MINE])
        (self.root / "active_profile").unlink()
        self.assertEqual(self.remove()[0], 0)
        self.assertEqual((self.state(self.named), self.known()), (self.GONE, []))
        self.assertFalse((self.root / "settings.json").exists(), "the other agent was asked")

    def test_of_two_agents_without_a_name_the_one_that_hermes_uses_now_is_meant(self):
        home = self.install()
        (self.root / "active_profile").write_text("acme-agent")
        self.assertEqual(self.run_command("hermes", "install", "acme")[0], 0)
        self.write(self.named, "cron.json", [EVENING, MINE])
        self.assertEqual(self.known(), [str(home), str(self.named)])
        code, out, _ = self.remove()
        self.assertEqual((code, self.known()), (0, [str(home)]))
        self.assertNotIn("was not on JobOS's list", out)
        self.assertEqual((self.state(self.named), self.state(home)[0]), (self.GONE, True))

    def test_an_agent_is_found_under_another_name_than_it_was_installed_under(self):
        home = self.install()
        code, out, _ = self.remove("--profile", "default")
        self.assertEqual((code, self.known(), self.state(home)), (0, [], self.GONE))
        self.assertNotIn("was not on JobOS's list", out)

    def test_nothing_is_removed_where_hermes_speaks_for_another_home(self):
        home = self.install()
        elsewhere = self.tmp / "elsewhere"
        elsewhere.mkdir()
        before = self.state(home)
        with mock.patch.dict(os.environ, {"FAKE_HERMES_ROOT": str(elsewhere)}):
            code, out, err = self.remove()
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(err.splitlines()[0], (
            f"jobos: Nothing was removed from the Hermes agent at {home}: `hermes -p default` "
            f"speaks for the one at {elsewhere}."))
        self.assertEqual((self.state(home), self.known()), (before, [str(home)]))
        self.assertEqual([call[2:4] for call in json.loads(
            (elsewhere / "calls.json").read_text())], self.ASKED[:1])

    def test_an_agent_whose_home_is_gone_leaves_the_list_and_hermes_is_not_asked(self):
        home = self.install("--profile", "acme-agent")
        shutil.rmtree(home)
        self.assertEqual(self.remove("--profile", "acme-agent"), (0, (
            f"The Hermes agent at {home} is off JobOS's list of agents: there is no such "
            "directory any more.\n"), ""))
        self.assertEqual(self.known(), [])
        self.assertFalse((self.root / "calls.json").exists())

    @unittest.skipUnless(os.name == "posix" and os.getuid() != 0, "needs a directory that is shut")
    def test_an_agent_that_this_account_cannot_look_into_is_not_said_to_be_gone(self):
        """Some versions of Python take what cannot be looked for as not there."""
        self.enterContext(mock.patch.object(Path, "is_dir", lambda path: os.path.isdir(path)))
        home = self.install("--profile", "acme-agent")
        home.parent.chmod(0)
        self.addCleanup(home.parent.chmod, 0o700)
        nothing = (f"jobos: Nothing was removed from the Hermes agent at {home}, because the "
                   "plugin cannot be looked for there: Permission denied.\n"
                   "jobos: Run `jobos hermes remove --profile acme-agent` again when that is put "
                   "right. It goes on from there.\n")
        self.assertEqual(self.remove("--profile", "acme-agent"), (1, "", nothing))
        self.assertEqual(self.known(), [str(home)])
        # Off the list, with a Hermes that names a home for it all the same.
        hermes.agents_file(self.dirs).unlink()
        stand_in = self.tmp / "fake_hermes.py"
        knows, names = stand_in.read_bytes(), their.FAKE
        stand_in.write_text(names, encoding="utf-8")
        self.assertEqual(self.remove("--profile", "acme-agent"), (1, (
            f"The Hermes agent at {home} was not on JobOS's list of agents. One that was "
            "installed before there was a list is not on it.\n"), nothing))
        stand_in.write_bytes(knows)
        home.parent.chmod(0o700)
        self.assertEqual(self.remove("--profile", "acme-agent")[0], 0)
        self.assertEqual(self.state(home), self.GONE)

    @unittest.skipUnless(os.name == "posix" and os.getuid() != 0, "needs a directory that is shut")
    def test_nor_is_it_by_an_update_which_gives_each_agent_the_new_files(self):
        self.enterContext(mock.patch.object(Path, "is_dir", lambda path: os.path.isdir(path)))
        home = self.install("--profile", "acme-agent")
        [agent] = hermes.known_agents(self.dirs)
        home.parent.chmod(0)
        self.addCleanup(home.parent.chmod, 0o700)
        with self.assertRaises(PermissionError):
            hermes.refresh(self.dirs, agent)
        self.assertEqual(self.known(), [str(home)])

    def test_an_agent_that_neither_the_list_nor_hermes_knows_is_an_error(self):
        code, out, err = self.remove("--profile", "nobody")
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(err, "jobos: `hermes config path` failed: Error: Profile 'nobody' does "
                              "not exist.\n")
        # A Hermes that names a home for it all the same.
        (self.tmp / "fake_hermes.py").write_text(their.FAKE, encoding="utf-8")
        code, out, err = self.remove("--profile", "nobody")
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(err, (
            f"jobos: Hermes names {self.root / 'profiles' / 'nobody'} as the home of the agent "
            "nobody, and there is no such directory. `hermes profile list` shows the agents "
            "there are.\n"))

    def test_without_hermes_an_agent_that_is_not_on_the_list_cannot_be_found(self):
        home = self.install()
        for words, who in ((("--profile", "acme-agent"), "the agent acme-agent"),
                           ((), "the default agent")):
            (self.dirs.config / "agents.json").unlink(missing_ok=True)
            with self.subTest(words=words), mock.patch.object(hermes, "program", lambda: None):
                code, out, err = self.remove(*words)
                self.assertEqual((code, out), (1, ""))
                self.assertEqual(err, (
                    "jobos: the `hermes` command was not found, and JobOS's list of agents does "
                    f"not say where {who} is. Put `hermes` on the PATH, then run this again.\n"))
        self.assertTrue(self.state(home)[3], "the plugin's files went")


class Pictures(Stock):
    """The pictures of the recorded screen that an agent looked at. They lie below its home and go
    or stay with the plugin: once the agent is off JobOS's list, nothing else finds them."""

    def looked_at(self, home):
        """Two of a job and one of an earlier plugin, with a file of the person's beside them.
        Returns the directory that holds them, and them."""
        self.top = home / "cache" / "scratch" / "jobos-screens"
        self.mine = self.top / "acme" / "holiday.jpg"
        seen = [self.top / name for name in ("acme/c_0123456789ab-1773483300.jpg",
                                             "acme/screen-1773483300.4711.tmp",
                                             "screen-1773483300.jpg")]
        for path in (*seen, self.mine):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"x")
        return seen

    def there(self, seen):
        return [path for path in seen if path.exists()]

    def test_they_go_with_the_plugin(self):
        home = self.install()
        seen = self.looked_at(home)
        code, out, err = self.remove()
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.endswith(
            f"The plugin's files are removed from {home / 'plugins' / 'jobos'}.\nThe pictures "
            f"that an agent looked at are removed from {self.top / 'acme'} and {self.top}.\n"), out)
        self.assertEqual((self.there(seen), self.mine.exists()), ([], True))

    def test_a_directory_that_is_empty_then_goes_and_that_of_hermes_stays(self):
        home = self.install()
        self.looked_at(home)
        self.mine.unlink()
        self.assertEqual(self.remove()[0], 0)
        self.assertEqual([*self.top.parent.iterdir()], [])

    def test_they_stay_where_the_plugin_does(self):
        home = self.install()
        seen = self.looked_at(home)
        for name in ("plugins disable", "config path"):
            with self.subTest(name), mock.patch.dict(os.environ, {"FAKE_HERMES_FAILS": name}):
                self.assertEqual(self.remove()[0], 1)
            self.assertEqual(self.there(seen), seen)

    def test_they_stay_where_the_files_of_the_plugin_do(self):
        """The agent stays on the list then, and the next time takes both out."""
        home = self.install()
        seen = self.looked_at(home)
        with mock.patch.object(hermes, "_remove_files",
                               side_effect=PermissionError(13, "is in use")):
            code, _, err = self.remove()
        self.assertEqual((code, self.there(seen), self.known()), (1, seen, [str(home)]))
        self.assertIn("jobos: Files of the plugin are still in ", err)
        self.assertEqual((self.remove()[0], self.there(seen), self.known()), (0, [], []))

    def test_they_stay_where_the_plugin_is_of_another_jobos(self):
        home = self.install()
        seen = self.looked_at(home)
        self.change(home, "token_file", str(self.tmp / "another" / "owner-token"))
        code, out, err = self.remove()
        self.assertEqual((code, err, self.there(seen), self.known()), (0, "", seen, []))
        self.assertTrue((home / "plugins" / "jobos" / "plugin.yaml").is_file(), out)

    @unittest.skipUnless(os.name == "posix", "makes a link")
    def test_nothing_goes_behind_a_link_and_that_is_said(self):
        home = self.install()
        seen, disk = self.looked_at(home), self.tmp / "disk"
        (home / "cache").rename(disk)
        os.symlink(disk, home / "cache")
        code, out, err = self.remove()
        self.assertEqual((code, err, self.there(seen)), (0, "", seen))
        self.assertIn(f"\n{home / 'cache'} is a link to {os.path.realpath(disk)}. Pictures of the "
                      f"recorded screen that the Hermes agent at {home} looked at can be there, "
                      "and stay.\n", out)

    def test_one_that_the_system_does_not_let_go_keeps_the_agent_on_the_list(self):
        home = self.install()
        seen, removes = self.looked_at(home), hermes.files.remove

        def refuses(path):
            if path == seen[0]:
                raise PermissionError(13, "is in use", str(path))
            return removes(path)

        with mock.patch.object(hermes.files, "remove", refuses):
            code, out, err = self.remove()
        self.assertEqual((code, self.known(), self.there(seen)), (1, [str(home)], seen[:1]))
        self.assertIn(f"jobos: A picture that an agent looked at is still there: {seen[0]}", err)
        code, out, err = self.remove()
        self.assertEqual((code, err, self.known(), self.there(seen)), (0, "", [], []))
        self.assertIn(f"The pictures that an agent looked at are removed from {self.top / 'acme'}.",
                      out)


class LeftToDo(Stock):
    """A step that fails leaves the agent on the list, and the next removal goes on."""

    AGAIN = ("jobos: Run `jobos hermes remove` again when that is put right. It goes on from "
             "there.\n")

    def failed(self, step, home):
        """What the command prints to its standard error where this call of Hermes fails."""
        words = {"config path": "config path",
                 "config get": "config get plugins.entries.jobos.settings --json",
                 "plugins disable": "plugins disable jobos",
                 "config unset": "config unset plugins.entries.jobos",
                 "cron remove": "cron remove jobos-evening"}[step]
        nothing = f"Nothing was removed from the Hermes agent at {home}: "
        told = {"config path": nothing, "config get": nothing,
                "plugins disable": "The JobOS plugin is still switched on in the Hermes agent at "
                                   f"{home}, and its files stay until it is off: ",
                "config unset": f"The plugin's settings are still in {home / 'config.yaml'}: ",
                "cron remove": f"The daily job `jobos-evening` of the Hermes agent at {home} is "
                               "still there: "}[step]
        return f"jobos: {told}`hermes {words}` failed: hermes: that did not work\n"

    def test_each_call_of_hermes_failing_in_turn_and_a_second_removal_after_it(self):
        all_of_it = self.tree(Path(hermes.hermes_plugin.__file__).parent)
        files_of_it = [name for name in all_of_it if "__pycache__" not in name]
        untouched = (True, True, ["jobos-evening", "backup"], files_of_it)
        for step, state in (
                ("config path", untouched), ("config get", untouched),
                # Hermes switches off a plugin that it finds, so the files wait for that.
                ("plugins disable", (True, False, ["backup"], files_of_it)),
                ("config unset", (False, True, ["backup"], [])),
                ("cron remove", (False, False, ["jobos-evening", "backup"], []))):
            with self.subTest(step=step):
                home = self.install()
                with mock.patch.dict(os.environ, {"FAKE_HERMES_FAILS": step}):
                    code, _, err = self.remove()
                self.assertEqual((code, err), (1, self.failed(step, home) + self.AGAIN))
                self.assertEqual((self.state(home), self.known()), (state, [str(home)]))
                code, out, err = self.remove()
                self.assertEqual((code, err), (0, ""))
                self.assertEqual((self.state(home), self.known()), (self.GONE, []))
                self.assertNotIn("nothing of JobOS", out)

    def test_the_line_that_goes_on_names_the_agent(self):
        self.install("--profile", "acme-agent")
        with mock.patch.dict(os.environ, {"FAKE_HERMES_FAILS": "cron remove"}):
            _, _, err = self.remove("--profile", "acme-agent")
        self.assertEqual(err.splitlines()[-1], (
            "jobos: Run `jobos hermes remove --profile acme-agent` again when that is put right. "
            "It goes on from there."))

    def test_without_hermes_the_files_go_and_the_rest_is_named(self):
        home = self.install()
        with mock.patch.object(hermes, "program", lambda: None):
            code, out, err = self.remove()
        target = home / "plugins" / "jobos"
        self.assertEqual((code, out), (1, f"The plugin's files are removed from {target}.\n"))
        self.assertEqual(err, (
            "jobos: The `hermes` command was not found. So the plugin's lines are still in "
            f"{home / 'config.yaml'}, and the daily job `jobos-evening` is still there if the "
            f"agent had one.\n{self.AGAIN}"))
        self.assertEqual((self.state(home), self.known()),
                         ((True, True, ["jobos-evening", "backup"], []), [str(home)]))
        # Hermes switches off only a plugin that it finds, and its files are gone.
        code, out, err = self.remove()
        self.assertEqual((code, err), (0, ""))
        self.assertEqual((self.state(home), self.known()), (self.GONE, []))
        self.assertFalse(target.exists())

    def test_more_than_one_job_of_the_name_is_named_with_what_hermes_says(self):
        home = self.install()
        twin = EVENING | {"id": "0123456789cd"}
        self.write(home, "cron.json", [EVENING, twin, MINE])
        code, _, err = self.remove()
        self.assertEqual(code, 1)
        self.assertIn("matches 2 jobs: 0123456789ab, 0123456789cd. Use the job ID instead.", err)
        self.assertEqual(self.known(), [str(home)])

    def test_settings_that_cannot_be_read_from_the_answer_remove_nothing(self):
        for says in ("Welcome to Hermes", '{"token_file":'):
            with self.subTest(says=says):
                home = self.install()
                before = self.state(home)
                with mock.patch.dict(os.environ, {"FAKE_HERMES_SAYS": says}):
                    code, out, err = self.remove()
                self.assertEqual((code, out), (1, ""))
                self.assertIn("`hermes config get plugins.entries.jobos.settings --json` failed: "
                              f"it did not answer with JSON: {says}\n", err)
                self.assertEqual((self.state(home), self.known()), (before, [str(home)]))

    def test_what_hermes_says_is_read_as_utf_8_whatever_the_system_reads(self):
        """Hermes writes UTF-8 on every system, and a home can have any letter in its name.
        Python reads a pipe on Windows in a code page, and here, where it is told to, in ASCII.
        A byte that is no UTF-8 ends no removal either."""
        says = self.tmp / "says.py"
        says.write_text("import sys\nsys.stdout.buffer.write("
                        "'\\u2713 /\\u00c1cme\\n'.encode('utf-8') + b'\\xff\\n')\n",
                        encoding="utf-8")
        done = subprocess.run(
            [sys.executable, "-B", "-c", "import sys; from jobos import hermes; "
             "print(ascii(hermes.Hermes([sys.executable, sys.argv[1]]).ask()))", str(says)],
            env=dict(os.environ, PYTHONPATH=str(Path(hermes.__file__).resolve().parent.parent),
                     LC_ALL="C", PYTHONUTF8="0", PYTHONCOERCECLOCALE="0"),
            cwd=self.tmp, capture_output=True, text=True, timeout=120)
        self.assertEqual((done.returncode, done.stdout),
                         (0, ascii("\u2713 /\u00c1cme\n\ufffd\n") + "\n"), done.stderr)

    def test_a_file_that_the_system_does_not_let_go_is_left_to_do(self):
        home = self.install()
        target = home / "plugins" / "jobos"
        gone = files.remove

        def refuses(path):
            if Path(path).name == "tools.py":
                raise PermissionError(13, "Permission denied", str(path))
            return gone(path)

        with mock.patch.object(files, "remove", refuses):
            code, out, err = self.remove()
        self.assertEqual(code, 1)
        self.assertIn(f"jobos: Files of the plugin are still in {target}: ", err)
        self.assertIn("Permission denied", err)
        self.assertNotIn("The plugin's files are removed", out)
        self.assertEqual(self.known(), [str(home)])
        self.assertEqual(self.remove()[0], 0)
        self.assertEqual((self.state(home), self.known()), (self.GONE, []))

    def test_a_list_that_cannot_be_written_is_left_to_do(self):
        home = self.install()
        refused = PermissionError(13, "Permission denied", "agents.json")
        with mock.patch.object(files, "write_json", side_effect=refused):
            code, _, err = self.remove()
        self.assertEqual((code, self.state(home)), (1, self.GONE))
        self.assertIn(f"jobos: The Hermes agent at {home} is still on JobOS's list of agents: ",
                      err)
        self.assertEqual(self.remove()[0], 0)
        self.assertEqual(self.known(), [])


if __name__ == "__main__":
    unittest.main()
