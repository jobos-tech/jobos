"""`jobos hermes install`, with a stand-in for the `hermes` command."""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos import cli, hermes, hermes_plugin, paths
from jobos.server import run
from jobos.server.store import Store

FAKE = '''"""A stand-in for `hermes`: it answers the four things `jobos hermes install` asks.

Its agents live under the directory in FAKE_HERMES_ROOT: the default one there, a named one
in `profiles/NAME`. Every call is appended to `calls.json`.
"""
import json
import os
import sys
from pathlib import Path

root = Path(os.environ["FAKE_HERMES_ROOT"])
words = sys.argv[1:]
log = root / "calls.json"
calls = json.loads(log.read_text()) if log.exists() else []
calls.append(words)
log.write_text(json.dumps(calls))

home = root
if words[:1] == ["-p"]:
    home, words = root / "profiles" / words[1], words[2:]
if os.environ.get("FAKE_HERMES_FAILS") == " ".join(words[:2]):
    print("a line of noise")
    print("hermes: that did not work", file=sys.stderr)
    sys.exit(1)
if words == ["config", "path"]:
    if os.environ.get("FAKE_HERMES_SAYS"):
        print(os.environ["FAKE_HERMES_SAYS"])
    else:
        print("a notice that Hermes prints first")
        print(home / "config.yaml")
elif words[:2] == ["plugins", "enable"]:
    if not (home / "plugins" / words[2] / "plugin.yaml").is_file():
        print(f"hermes: no plugin {words[2]}", file=sys.stderr)
        sys.exit(1)
    (home / "enabled.json").write_text(json.dumps([words[2]]))
elif words[:2] == ["config", "set"]:
    stored = home / "set.json"
    values = json.loads(stored.read_text()) if stored.exists() else {}
    values[words[2]] = words[3]
    stored.write_text(json.dumps(values))
else:
    print(f"hermes: unknown command {words}", file=sys.stderr)
    sys.exit(2)
'''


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
                mock.patch.object(hermes, "program", lambda: [sys.executable, str(fake)])):
            patch.start()
            self.addCleanup(patch.stop)
        self.dirs = paths.prepare(paths.dirs())
        store = Store(run.store_path(self.dirs))
        store.add_job("acme", "Acme Ltd")
        store.close()

    def run_command(self, *words):
        out, err = io.StringIO(), io.StringIO()
        # In the temporary directory, so that nothing a fault writes lands in the work tree.
        with contextlib.chdir(self.tmp), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            code = cli.main(list(words))
        return code, out.getvalue(), err.getvalue()

    def calls(self):
        return json.loads((self.root / "calls.json").read_text())

    def test_the_plugin_is_copied_enabled_and_set_to_the_job(self):
        code, out, err = self.run_command("hermes", "install", "acme")
        self.assertEqual((code, err), (0, ""))
        target = self.root / "plugins" / "jobos"
        source = Path(hermes_plugin.__file__).parent
        self.assertEqual(sorted(path.name for path in target.iterdir()),
                         ["__init__.py", "plugin.yaml", "schemas.py", "tools.py"])
        for path in target.iterdir():
            self.assertEqual(path.read_bytes(), (source / path.name).read_bytes())
        self.assertEqual(json.loads((self.root / "enabled.json").read_text()), ["jobos"])
        token_file = self.dirs.config / "owner-token"
        self.assertEqual(json.loads((self.root / "set.json").read_text()), {
            "plugins.entries.jobos.settings.job": "acme",
            "plugins.entries.jobos.settings.server": "http://127.0.0.1:8760",
            "plugins.entries.jobos.settings.token_file": str(token_file)})
        self.assertEqual(token_file.read_text().strip(), run.owner_token(self.dirs),
                         "the file the setting names holds the owner token")
        self.assertIn("Acme Ltd", out)
        self.assertIn(str(target), out)
        # The plugin is in place before Hermes is asked to enable it.
        self.assertEqual([call[:2] for call in self.calls()],
                         [["config", "path"], ["plugins", "enable"]] + [["config", "set"]] * 3)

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
        (target / "old_module.py").write_text("gone in this version\n")
        (target / "tools.py").write_text("edited\n")
        (target / "notes.txt").write_text("the person's own\n")
        self.assertEqual(self.run_command("hermes", "install", "acme")[0], 0)
        self.assertFalse((target / "old_module.py").exists())
        self.assertNotEqual((target / "tools.py").read_text(), "edited\n")
        self.assertTrue((target / "notes.txt").exists(), "only the plugin's kinds of file go")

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
