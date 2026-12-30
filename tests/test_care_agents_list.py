"""The list of the Hermes agents that JobOS was installed for, and bringing the plugin's files up
to date in each of them."""

import contextlib
import io
import json
import os
import shutil
import unittest
from pathlib import Path
from unittest import mock

from jobos import hermes, hermes_plugin
from jobos.server import run
from jobos.server.store import Store
from tests import test_hermes_install as their


class Agents(their.Install):
    """The computer of `tests/test_hermes_install.py`, with its stand-in for `hermes`. The
    tests of that module are run there and not here a second time."""

    def setUp(self):
        super().setUp()
        self.named = self.root / "profiles" / "acme-agent"
        self.list = self.dirs.config / "agents.json"

    def install(self, *words):
        code, _, err = self.run_command("hermes", "install", *words)
        self.assertEqual((code, err), (0, ""))

    def known(self):
        return hermes.known_agents(self.dirs)

    def agent(self, home=None, profile=None, job="acme"):
        return {"home": str(home or self.root), "profile": profile, "job": job}


for _name in dir(their.Install):
    if _name.startswith("test_"):
        setattr(Agents, _name, None)


class Listed(Agents):
    def test_an_install_puts_the_agent_on_the_list(self):
        self.assertEqual(self.known(), [])
        self.install("acme")
        self.assertEqual(self.known(), [self.agent()])
        self.assertEqual(json.loads(self.list.read_text(encoding="utf-8")), [self.agent()])

    def test_two_agents_are_two_entries_and_one_that_is_installed_again_stays_one(self):
        store = Store(run.store_path(self.dirs))
        store.add_job("globex", None)
        store.close()
        self.install("acme")
        self.install("acme", "--profile", "acme-agent")
        named = self.agent(self.named, "acme-agent")
        self.assertEqual(self.known(), [self.agent(), named])
        # The agent works for the job of its last install.
        self.install("globex")
        self.assertEqual(self.known(), [named, self.agent(job="globex")])
        self.install("globex")
        self.assertEqual(self.known(), [named, self.agent(job="globex")])
        # An empty name is no name, for Hermes as for the list.
        self.install("globex", "--profile", "")
        self.assertEqual(self.known(), [named, self.agent(job="globex")])

    def test_a_home_that_hermes_spells_in_another_way_is_the_same_agent(self):
        self.install("acme")
        spelled = self.root / "profiles" / ".." / "config.yaml"
        with mock.patch.dict(os.environ, {"FAKE_HERMES_SAYS": str(spelled)}):
            self.install("acme")
        self.assertEqual(self.known(), [self.agent(spelled.parent)])

    def test_an_install_that_did_not_come_to_its_end_lists_nothing(self):
        for fails in ("config path", "plugins enable", "config set"):
            with self.subTest(fails=fails), \
                    mock.patch.dict(os.environ, {"FAKE_HERMES_FAILS": fails}):
                self.assertEqual(self.run_command("hermes", "install", "acme")[0], 1)
                self.assertFalse(self.list.exists(), "an agent was listed that is not set up")

    def test_a_list_that_cannot_be_written_is_said(self):
        self.list.mkdir()
        code, out, err = self.run_command("hermes", "install", "acme")
        self.assertEqual((code, out), (1, ""))
        self.assertTrue(err.startswith("jobos: "), err)
        self.assertIn("agents.json", err)
        self.assertEqual(self.known(), [], "a directory in the list's place is an empty list")

    def test_a_file_that_is_no_list_is_an_empty_one(self):
        for wrote in (b"", b"{", b"\xff\xfe[]", b"null", b"7", b'"home"', b"{}",
                      json.dumps({"agents": [self.agent()]}).encode()):
            with self.subTest(wrote=wrote):
                self.list.write_bytes(wrote)
                self.assertEqual(self.known(), [])
        # The next install writes a list again.
        self.install("acme")
        self.assertEqual(self.known(), [self.agent()])

    def test_an_entry_that_is_none_is_left_out_and_the_others_are_kept(self):
        named = self.agent(self.named, "acme-agent")
        wrong = [None, 7, "acme", [], {}, [str(self.root), None, "acme"],
                 self.agent() | {"home": None}, self.agent() | {"home": "hermes"},
                 self.agent() | {"home": ""}, self.agent() | {"job": None},
                 self.agent() | {"job": 7}, self.agent() | {"profile": 7},
                 self.agent() | {"profile": ""}]
        # Without one of the three it cannot be told which agent is meant. One without a
        # profile would be taken for the default agent.
        wrong += [{key: value for key, value in self.agent().items() if key != left}
                  for left in ("home", "profile", "job")]
        for entry in wrong:
            with self.subTest(entry=entry):
                self.list.write_text(json.dumps([entry, named]), encoding="utf-8")
                self.assertEqual(self.known(), [named])
        # Of an entry that holds more, the three are given.
        self.list.write_text(json.dumps([named | {"since": 7}]), encoding="utf-8")
        self.assertEqual(self.known(), [named])


class Refreshed(Agents):
    def refresh(self, agent):
        """What `refresh` returns. It prints nothing, asks `hermes` nothing and writes none of
        the agent's settings."""
        def beside():
            return {path: path.read_bytes() for path in self.root.rglob("*")
                    if path.name in ("calls.json", "set.json", "enabled.json")}

        before, printed = beside(), io.StringIO()
        with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(printed):
            said = hermes.refresh(self.dirs, agent)
        self.assertEqual((printed.getvalue(), beside()), ("", before))
        return said

    def test_an_agent_gets_the_files_that_the_plugin_has_now(self):
        """The package that JobOS is updated to can have a file more and a file less."""
        source = self.tmp / "package"
        shutil.copytree(Path(hermes_plugin.__file__).parent, source,
                        ignore=shutil.ignore_patterns("__pycache__"))
        (source / "gone.py").write_text("GONE = 1\n", encoding="utf-8")
        with mock.patch.object(hermes_plugin, "__file__", str(source / "__init__.py")):
            self.install("acme", "--profile", "acme-agent")
            target = self.named / "plugins" / "jobos"
            (target / "notes.txt").write_text("the person's own\n", encoding="utf-8")
            self.assertIn("gone.py", self.tree(target))

            (source / "gone.py").unlink()
            (source / "added.py").write_text("ADDED = 1\n", encoding="utf-8")
            (source / "skills" / "added").mkdir()
            (source / "skills" / "added" / "SKILL.md").write_text("added\n", encoding="utf-8")
            (source / "tools.py").write_text("CHANGED = 1\n", encoding="utf-8")
            [agent] = self.known()
            said = self.refresh(agent)
        self.assertEqual(self.tree(target), sorted(self.tree(source) + ["notes.txt"]))
        for name in self.tree(source):
            self.assertEqual((target / name).read_bytes(), (source / name).read_bytes(), name)
        self.assertEqual(said, f"The Hermes agent at {self.named} has the plugin of this JobOS. "
                               "A gateway that is running has it after `hermes -p default "
                               "gateway restart`, or, where this agent has a gateway of its own, "
                               "after `hermes -p acme-agent gateway restart`. A chat that goes on "
                               "keeps what it was told when it began, until you write `/new` in "
                               "it.")
        self.assertEqual(self.known(), [agent])

    def test_the_default_agent_has_the_gateway_that_serves_every_agent(self):
        """Hermes runs one gateway for all agents, as the default one. A restart in the name of
        another agent only connects that agent again: the gateway keeps the plugin it loaded."""
        self.install("acme")
        for name in (None, "default"):
            with self.subTest(name=name):
                self.assertEqual(self.refresh(self.agent(profile=name)), (
                    f"The Hermes agent at {self.root} has the plugin of this JobOS. A gateway "
                    "that is running has it after `hermes -p default gateway restart`. A chat "
                    "that goes on keeps what it was told when it began, until you write `/new` in "
                    "it."))

    def test_an_agent_whose_home_is_gone_is_taken_off_the_list_and_named(self):
        self.install("acme")
        self.install("acme", "--profile", "acme-agent")
        shutil.rmtree(self.named)
        said = self.refresh(self.agent(self.named, "acme-agent"))
        self.assertEqual(said, f"The Hermes agent at {self.named} is off JobOS's list of agents: "
                               "there is no such directory any more.")
        self.assertFalse(self.named.exists(), "a home was made up")
        self.assertEqual(self.known(), [self.agent()])
        # Of one that is not on it, the list is left as it is, or as missing as it is.
        before = self.list.stat().st_mtime_ns, self.list.read_bytes()
        self.refresh(self.agent(self.named, "acme-agent"))
        self.assertEqual((self.list.stat().st_mtime_ns, self.list.read_bytes()), before)
        self.list.unlink()
        self.refresh(self.agent(self.named, "acme-agent"))
        self.assertFalse(self.list.exists())

    def test_a_plugin_that_cannot_be_written_raises_and_the_agent_stays_on_the_list(self):
        self.install("acme")
        shutil.rmtree(self.root / "plugins")
        (self.root / "plugins").write_text("a file where the directory belongs\n")
        with self.assertRaises(OSError):
            self.refresh(self.agent())
        self.assertEqual(self.known(), [self.agent()])


if __name__ == "__main__":
    unittest.main()
