"""What `jobos update` asks of uv, and how the installed JobOS takes over from the one that ran."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import venv
from pathlib import Path
from unittest import mock

import jobos
from jobos import files, update
from tests.care_update_support import NEW, OLD, Computer

ROOT = Path(__file__).resolve().parents[1]

UV = '''"""A stand-in for `uv`. It notes what it is asked in the file that its first argument
names, and ends with the status that its second one names."""
import json
import sys

notes, status, *words = sys.argv[1:]
with open(notes, "a", encoding="utf-8") as out:
    out.write(json.dumps(words) + "\\n")
sys.exit(int(status))
'''

INSTALL_LINE = "curl -LsSf https://raw.githubusercontent.com/jobos-tech/jobos/main/install.sh | sh"


class Uv(Computer):
    """The first half of an update, with a stand-in for uv and for the hand-over."""

    def setUp(self):
        super().setUp()
        self.script, self.notes = self.tmp / "uv.py", self.tmp / "asked.txt"
        self.script.write_text(UV, encoding="utf-8")
        self.answers(0)
        self.became = []
        patch = mock.patch.object(update, "_become", self.becomes)
        patch.start()
        self.addCleanup(patch.stop)

    def answers(self, status):
        self.uv = [sys.executable, str(self.script), str(self.notes), str(status)]

    def becomes(self, words):
        self.became.append((words, list(self.events), self.asked()))

    def asked(self):
        if not self.notes.exists():
            return []
        return [json.loads(line) for line in self.notes.read_text(encoding="utf-8").splitlines()]

    def test_uv_is_asked_and_then_the_installed_jobos_goes_on_and_no_role_was_ended(self):
        for system in ("linux", "darwin"):
            with self.on(system):
                self.set_up()
                code, out, err = self.run_command()
                self.assertEqual((code, err), (0, ""))
                self.assertTrue(out.endswith(" moment.\nAsking uv for the newest ...\n"), out)
                [(words, events, asked)] = self.became
                self.assertEqual(words, [self.python, "-P", "-m", "jobos", "update", "--finish"])
                self.assertEqual(events, [], "a role was ended before the installed JobOS went on")
                self.assertEqual(asked, [["tool", "upgrade", "jobos", "--reinstall-package",
                                          "jobos"]])
                self.assertEqual(self.journal()["ends"], {"server": None, "client": None})
                self.became.clear()
                self.notes.unlink()
                self.forget()

    def test_uv_is_asked_with_the_line_of_the_install_scripts(self):
        for name in ("install.sh", "install.ps1"):
            with self.subTest(name):
                self.assertIn(f" {' '.join(update.UPGRADE)}",
                              (ROOT / name).read_text(encoding="utf-8"))

    def test_where_uv_fails_and_leaves_jobos_whole_the_same_command_is_named(self):
        """The install line would need the network as well."""
        self.set_up()
        self.answers(2)
        before = self.standing()
        for words, again in (((), "`jobos update`"),
                             (("--copy-records",), "`jobos update --copy-records`")):
            with self.subTest(words), mock.patch.object(update, "_is_whole", lambda: True):
                code, _, err = self.run_command(*words)
                self.assertEqual((code, self.became), (1, []))
                self.assertEqual(err, (
                    "jobos: uv did not bring JobOS up to date. What it said stands above. Nothing "
                    "was changed, and what runs goes on. If this computer has no network now, run "
                    f"{again} again once it has one.\n"))
                self.assertEqual(self.standing(), before)
                self.assertIsNone(self.journal())

    def test_where_uv_fails_and_leaves_no_jobos_the_install_line_is_named(self):
        self.set_up()
        self.answers(2)
        before = self.standing()
        code, _, err = self.run_command()
        self.assertEqual((code, self.became), (1, []))
        self.assertEqual(err, (
            "jobos: uv did not bring JobOS up to date. What it said stands above. The update has "
            "ended nothing. The install line brings JobOS up to date as well, and installs it anew "
            f"where uv cannot upgrade it:\n    {INSTALL_LINE}\nAfter an update by other means, "
            "`jobos update --finish` brings everything that runs or was copied from JobOS in line "
            "with it.\n"))
        self.assertEqual(self.standing(), before)
        self.assertIsNone(self.journal())

    def test_a_uv_that_does_not_start_has_failed(self):
        self.set_up()
        self.uv = [str(self.tmp / "no such program")]
        code, _, err = self.run_command()
        self.assertEqual((code, self.became, self.events), (1, [], []))
        self.assertRegex(err, r"^jobos: uv did not bring JobOS up to date: .+\. The update has "
                              r"ended nothing\. ")
        self.assertNotIn("Errno", err)
        self.assertIsNone(self.journal())

    def test_where_uv_fails_a_role_that_an_earlier_update_ended_is_not_forgotten(self):
        self.entry("client")
        files.write_json(update.journal_file(self.dirs), {"jobos": OLD, "ends": {"client": 5.5}})
        self.answers(2)
        _, _, err = self.run_command()
        self.assertEqual(self.journal()["ends"], {"client": 5.5})
        self.assertTrue(err.endswith(" `jobos update --finish` starts the recorder again, which an "
                                     "earlier update had ended.\n"), err)

    def test_an_update_that_is_broken_off_while_uv_works(self):
        """Where uv has ended with it, `--finish` would finish the older JobOS."""
        self.set_up()
        for words, again in (((), "`jobos update`"),
                             (("--copy-records",), "`jobos update --copy-records`")):
            with self.subTest(words), \
                    mock.patch.object(update, "_ask_uv", side_effect=KeyboardInterrupt):
                code, _, err = self.run_command(*words)
                self.assertEqual((code, err, self.events), (1, (
                    f"\njobos: the update was broken off. {again} goes on from there.\n"), []))

    def test_an_installed_jobos_that_does_not_start_is_said(self):
        self.set_up()
        refused = FileNotFoundError(2, "No such file or directory", self.python)
        with mock.patch.object(update, "_become", side_effect=refused):
            code, _, err = self.run_command()
        self.assertEqual((code, self.events), (1, []))
        self.assertTrue(err.startswith(
            f"jobos: the installed JobOS did not start: {self.python} cannot be used: No such file "
            "or directory. The update has ended nothing. "), err)
        self.assertIn(f"\n    {INSTALL_LINE}\n", err)


REPLACES = '''"""A stand-in for `uv` that replaces the package of JobOS in the tool's environment:
the package is removed as a whole before the newer one is there, or none comes."""
import os
import shutil
import sys

assert sys.argv[1:] == ["tool", "upgrade", "jobos", "--reinstall-package", "jobos"], sys.argv
shutil.rmtree(os.environ["INSTALLED"])
if "NEWER" not in os.environ:
    sys.exit("error: no newer JobOS could be fetched")
shutil.copytree(os.environ["NEWER"], os.environ["INSTALLED"])
print("uv has installed the newer one", flush=True)
'''

COMMAND = "import sys\nfrom jobos.cli import main\nsys.exit(main())\n"

WRITES = """from jobos import autostart, files
for role in autostart.ROLES:
    way = autostart._way(role)
    linux = isinstance(way, autostart._Systemd)
    files.write_atomic(way.path, way.text() if linux else way.definition())
    print(way.path)
"""
"""What a JobOS writes for the start at login, without the system's tools, which a test has not."""
"""What an installer writes as the command of the package."""


@unittest.skipUnless(os.name == "posix", "on Windows no program becomes another one")
class TakingOver(unittest.TestCase):
    """The whole command as real programs: a JobOS that is installed in an environment of its own,
    with a receipt of uv's in it, is replaced by another one while it runs."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.tool = self.tmp / "uv tools" / "jobos"
        venv.EnvBuilder(symlinks=True).create(self.tool)
        (self.tool / "uv-receipt.toml").write_text("[tool]\n", encoding="utf-8")
        self.python = self.tool / "bin" / "python"
        [library] = (self.tool / "lib").glob("python3.*")
        self.package = library / "site-packages" / "jobos"
        self.put(self.package, "4b066ec")
        self.put(self.tmp / "newer" / "jobos", "a27b6a9")
        self.command = self.tool / "bin" / "jobos"
        self.command.write_text(COMMAND, encoding="utf-8")
        (self.tmp / "bin").mkdir()
        (self.tmp / "uv.py").write_text(REPLACES, encoding="utf-8")
        uv = self.tmp / "bin" / "uv"
        uv.write_text(f"#!/bin/sh\nexec '{sys.executable}' '{self.tmp / 'uv.py'}' \"$@\"\n",
                      encoding="utf-8")
        uv.chmod(0o755)
        # The recorder of this copy of JobOS has a program named to work through. Without that, a
        # Mac on which these tests run would have its own application in `/Applications` found.
        self.copy = self.tmp / "account" / "a copy"
        (self.copy / "config").mkdir(parents=True)
        (self.copy / "config" / "recorder.json").write_text(
            json.dumps({"app": str(self.command)}), encoding="utf-8")
        # The person works in a clone of JobOS, whose package is not the installed one.
        self.clone = self.tmp / "clone"
        (self.clone / "jobos").mkdir(parents=True)
        (self.clone / "jobos" / "__init__.py").write_text("raise SystemExit('the clone ran')\n",
                                                          encoding="utf-8")

    def put(self, place, commit):
        """The package as an archive of the repository at `commit` holds it."""
        shutil.copytree(Path(jobos.__file__).parent, place,
                        ignore=shutil.ignore_patterns("__pycache__"))
        (place / "commit.txt").write_text(f"{commit:0<40}\n", encoding="utf-8")

    def update(self, **changes):
        return subprocess.run(
            [str(self.python), str(self.command), "update"], cwd=self.clone, timeout=120,
            stdin=subprocess.DEVNULL, capture_output=True, text=True,
            env={"HOME": str(self.tmp / "account"), "JOBOS_HOME": str(self.copy),
                 "PATH": str(self.tmp / "bin"), "PYTHONDONTWRITEBYTECODE": "1",
                 "INSTALLED": str(self.package), **changes})

    def journals(self):
        return list((self.tmp / "account").rglob("update.json"))

    def test_the_jobos_that_uv_has_installed_finishes_the_update(self):
        done = self.update(NEWER=str(self.tmp / "newer" / "jobos"))
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertEqual(done.stdout, (
            f"JobOS {OLD} is installed. Neither the server nor the recorder runs, and the update "
            "starts neither.\nAsking uv for the newest ...\nuv has installed the newer one\n"
            f"Installed: JobOS {NEW}, in the place of {OLD}.\n"))
        self.assertEqual(self.journals(), [])

    def test_what_another_jobos_has_at_the_login_stays_as_that_one_has_written_it(self):
        """The Pythons of the two are links to one file, as uv makes them."""
        theirs = self.tmp / "it's here" / "jobos"
        venv.EnvBuilder(symlinks=True).create(theirs)
        [library] = (theirs / "lib").glob("python3.*")
        self.put(library / "site-packages" / "jobos", "cc1f5a3")
        python = theirs / "bin" / "python"
        self.assertTrue(os.path.samefile(python, self.python))
        written = subprocess.run(
            [str(python), "-P", "-c", WRITES], check=True, capture_output=True, text=True,
            env={"HOME": str(self.tmp / "account"), "JOBOS_HOME": str(self.copy),
                 "PATH": str(self.tmp / "bin"), "PYTHONDONTWRITEBYTECODE": "1"}).stdout
        entries = {Path(path): Path(path).read_bytes() for path in written.splitlines()}
        self.assertEqual(len(entries), 2)
        done = self.update(NEWER=str(self.tmp / "newer" / "jobos"))
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertEqual({path: path.read_bytes() for path in entries}, entries)
        first, _, second = done.stdout.partition("Asking uv for the newest ...\n")
        for said in (first, second):
            for noun in ("server", "recorder"):
                self.assertIn(f"The entry for the {noun} starts another JobOS, that of {python}, "
                              "so the update leaves ", said)
        self.assertNotIn("does not run", second)
        self.assertIn(f"Installed: JobOS {NEW}, in the place of {OLD}.\n", second)

    def test_the_older_jobos_reads_nothing_of_its_package_once_uv_has_begun(self):
        """Here nothing is left to be read, and the command says to its end what has happened."""
        done = self.update()
        self.assertEqual(done.returncode, 1)
        self.assertFalse(self.package.exists())
        self.assertTrue(done.stderr.startswith(
            "error: no newer JobOS could be fetched\njobos: uv did not bring JobOS up to date. "),
            done.stderr)
        self.assertIn(INSTALL_LINE, done.stderr)
        self.assertEqual(self.journals(), [])

    def test_where_uv_has_not_begun_the_installed_jobos_is_asked_and_still_starts(self):
        (self.tmp / "uv.py").write_text("raise SystemExit('error: no network')\n",
                                        encoding="utf-8")
        done = self.update()
        self.assertEqual((done.returncode, done.stderr), (1, (
            "error: no network\njobos: uv did not bring JobOS up to date. What it said stands "
            "above. Nothing was changed, and what runs goes on. If this computer has no network "
            "now, run `jobos update` again once it has one.\n")))
        self.assertTrue(self.package.exists())


if __name__ == "__main__":
    unittest.main()
