"""`jobos update` on Windows: a window of its own asks uv, once nothing of JobOS runs any more."""

import contextlib
import inspect
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos import about, app_control, autostart, files, update, update_window
from jobos.server import engines
from tests import test_install_scripts as scripts
from tests.care_update_support import NEW, OLD, Computer
from tests.test_about import receipt
from tests.test_app_control import EVALUATION, ON, Policy
from tests.test_autostart import Registry

INSTALL_LINE = "irm https://raw.githubusercontent.com/jobos-tech/jobos/main/install.ps1 | iex"

ARCHIVE = "https://github.com/jobos-tech/jobos/archive/refs/heads/main.tar.gz"

COMMIT = "4b066ec000000000000000000000000000000000"

GOES_ON = ("The update goes on in the window that has opened, and ends there. Type no other "
           "`jobos` command until that window asks for Enter. If it is closed before, "
           "`jobos update --finish` goes on from there.\n")


class Window:
    """A stand-in for the PowerShell in its window. It writes the mark when it is looked at for the
    `begins`th time, never with None, and has ended from the `ends`th look on."""

    def __init__(self, computer, begins=1, ends=None):
        self.computer, self.begins, self.ends = computer, begins, ends
        self.looks, self.killed, self.words, self.events = 0, False, None, None

    def opens(self, words):
        self.words, self.events = words, list(self.computer.events)
        return self

    def poll(self):
        self.looks += 1
        if self.looks == self.begins:
            # Until its first line runs no role may have been ended.
            self.events += self.computer.events
            (self.computer.dirs.state / "update.window").write_text("4713", encoding="utf-8")
        return 1 if self.killed or self.ends is not None and self.looks >= self.ends else None

    def kill(self):
        self.killed = True


class Clock:
    """The clock by which the command waits. It moves when the command sleeps, and only then."""

    def __init__(self):
        self.at = 0.0

    def monotonic(self):
        return self.at

    def sleep(self, seconds):
        self.at += seconds
        if self.at > 3 * update.BEGIN_SECONDS:
            raise AssertionError("the command waits without end")


class Update(Computer):
    """The command, with a stand-in for the window."""

    def setUp(self):
        super().setUp()
        self.system = "win32"
        self.shell = ["powershell.exe"]
        self.clock = Clock()
        patch = mock.patch.object(update, "time", self.clock)
        patch.start()
        self.addCleanup(patch.stop)
        self.set_up()

    def program(self, name, path=None):
        return {"uv": self.uv, "powershell": self.shell}.get(name)

    def run_with(self, window, *words):
        """The command with these words, for which this window opens, or this error comes in its
        place."""
        opens = {"side_effect": window if isinstance(window, Exception) else window.opens}
        with mock.patch.object(update, "_open_window", **opens):
            return self.run_command(*words)

    def test_the_roles_are_ended_only_once_the_window_runs_and_then_the_command_ends(self):
        window = Window(self, begins=3)
        code, out, err = self.run_with(window)
        self.assertEqual((code, err, window.killed), (0, "", False))
        self.assertEqual(window.events, [], "a role was ended before the window ran")
        self.assertEqual(self.events, ["end server", "end client"])
        self.assertTrue(out.endswith(f" for a moment.\n{GOES_ON}"), out)
        self.assertEqual(self.journal()["ends"], {"server": 1_000_000.0, "client": 1_000_002.0})
        self.assertTrue((self.dirs.state / "update.window").exists(), "the window still needs it")

    def test_the_window_gets_its_lines_as_a_command_and_reads_no_profile(self):
        window = Window(self)
        self.run_with(window)
        *words, lines = window.words
        self.assertEqual(words, ["powershell.exe", "-NoProfile", "-Command"])
        self.assertEqual(lines, update._window_lines(
            self.uv, self.python, self.tool, [os.getpid(), 61, 60],
            self.dirs.state / "update.window", copy=False))

    def test_the_journal_tells_which_command_was_there_before_uv_is_asked(self):
        for written in (1_700_000_000_123_456_700, None):
            with mock.patch.object(app_control, "written", lambda: written):
                self.run_with(Window(self))
            self.assertEqual(self.journal()["command"], written)

    def receipt(self, *entries):
        """uv's receipt of the tool, with these requirements."""
        (self.tool / "uv-receipt.toml").write_text(
            f"[tool]\nrequirements = [{', '.join(entries)}]\n", encoding="utf-8")

    def fetching(self, status=0, commit=None):
        """uv, asked before a window opens, which fetches a JobOS of this commit. `fetched` is what
        it was asked then, and what of the roles was ended by that time."""
        self.fetched = []

        def asks(words):
            aside = words[words.index("--target") + 1]
            self.fetched.append(([word if word != aside else "ASIDE" for word in words],
                                 list(self.events), Path(aside).is_dir()))
            self.aside = Path(aside)
            if isinstance(status, OSError):
                raise status
            if commit is not None:
                (self.aside / "jobos").mkdir()
                (self.aside / "jobos" / "commit.txt").write_text(commit, encoding="utf-8")
            return status

        return mock.patch.object(update, "_ask_uv", asks)

    def installed_of(self, commit):
        """The installed JobOS carries this commit, as one from an archive does."""
        file = self.tmp / "commit.txt"
        file.write_text(commit, encoding="utf-8")
        return mock.patch.object(about, "COMMIT_FILE", file)

    def test_where_the_newest_is_installed_nothing_is_ended_and_no_window_opens(self):
        """An agent that updates every day would cost a recording each time."""
        self.receipt(f"{{ name = 'jobos', url = '{ARCHIVE}' }}")
        with self.installed_of(f"{COMMIT}\n"), self.fetching(commit=f"{COMMIT}\n"):
            code, out, err = self.run_with(AssertionError("a window was opened"))
        self.assertEqual((code, err, self.events), (0, "", []))
        self.assertIn(f"\nAsking uv for the newest ...\nInstalled as before: JobOS {OLD}.\n", out)
        self.assertTrue(out.endswith(", the server and the recorder.\n"), out)
        self.assertIsNone(self.journal())

    def test_where_windows_can_refuse_a_package_beside_the_newest_the_window_opens_once(self):
        """A person whose recognizer does not load any more types this command, and there need not
        be a newer JobOS. Once the receipt has the limit of a week, nothing is ended again."""
        self.registry = Policy(ON)
        for limit, opens in ((None, 1), ("2026-12-20T00:00:07Z", 0)):
            with self.subTest(limit), self.installed_of(COMMIT), self.fetching(commit=COMMIT), \
                    mock.patch.object(sys, "prefix", str(self.tool)):
                self.set_up()
                self.events.clear()
                self.receipt(f"{{ name = 'jobos', url = '{ARCHIVE}' }}")
                if limit:
                    with open(self.tool / "uv-receipt.toml", "a", encoding="utf-8") as file:
                        file.write(f'[tool.options]\nexclude-newer = "{limit}"\n')
                code, out, err = self.run_with(
                    Window(self) if opens else AssertionError("a window was opened"))
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(self.events, ["end server", "end client"] * opens)
                self.assertEqual(out.endswith(GOES_ON), bool(opens), out)
                files.remove(update.journal_file(self.dirs))

    def test_a_role_that_runs_from_an_older_jobos_is_started_again_there_too(self):
        """As after the install line, where the finish was not run."""
        self.receipt(f"{{ name = 'jobos', url = '{ARCHIVE}' }}")
        self.starts("client", jobos=NEW)
        with self.installed_of(COMMIT), self.fetching(commit=COMMIT):
            code, _, err = self.run_with(AssertionError("a window was opened"))
        self.assertEqual((code, err, self.events), (0, "", ["end client", "start client"]))

    def test_a_copy_that_was_asked_for_is_made_there_too(self):
        self.receipt(f"{{ name = 'jobos', url = '{ARCHIVE}' }}")
        with self.installed_of(COMMIT), self.fetching(commit=COMMIT):
            _, out, _ = self.run_with(AssertionError("a window was opened"), "--copy-records")
        self.assertIn("This computer has no server's records, so none were copied.\n", out)

    def test_where_a_commit_cannot_be_told_the_window_decides_as_before(self):
        self.receipt(f"{{ name = 'jobos', url = '{ARCHIVE}' }}")
        for installed, fetched in ((COMMIT, "a" * 40), (COMMIT, "$Format:%H$\n"), (COMMIT, None),
                                   ("$Format:%H$\n", "$Format:%H$\n"), ("$Format:%H$\n", COMMIT)):
            with self.subTest(installed=installed, fetched=fetched), \
                    self.installed_of(installed), self.fetching(commit=fetched):
                self.set_up()
                self.events.clear()
                code, out, _ = self.run_with(Window(self))
                self.assertEqual((code, self.events), (0, ["end server", "end client"]))
                self.assertTrue(out.endswith(GOES_ON), out)
                files.remove(update.journal_file(self.dirs))

    def test_the_newest_is_fetched_before_anything_is_ended(self):
        fetch = [*self.uv, "pip", "install", "--target", "ASIDE", "--refresh-package", "jobos",
                 "--python", self.python]
        for more, named in (("", f"jobos @ {ARCHIVE}"),
                            (", extras = ['transcribe']", f"jobos[transcribe] @ {ARCHIVE}")):
            with self.subTest(named), self.fetching():
                self.set_up()
                self.events.clear()
                self.receipt("{ name = 'faster-whisper' }",
                             f"{{ name = 'jobos', url = '{ARCHIVE}'{more} }}")
                window = Window(self)
                code, out, err = self.run_with(window)
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(self.fetched, [([*fetch, named], [], True)])
                self.assertFalse(self.aside.exists(), "what uv has installed there is thrown away")
                self.assertTrue(out.endswith(f"Asking uv for the newest ...\n{GOES_ON}"), out)
                self.assertEqual(self.events, ["end server", "end client"])
                self.assertEqual(window.words[-1], update._window_lines(
                    self.uv, self.python, self.tool, [os.getpid(), 61, 60],
                    self.dirs.state / "update.window", copy=False, fetched=True))
                files.remove(update.journal_file(self.dirs))

    def test_without_a_network_nothing_is_ended_and_no_window_opens(self):
        self.receipt(f"{{ name = 'jobos', url = '{ARCHIVE}' }}")
        with self.fetching(status=2):
            code, _, err = self.run_with(AssertionError("a window was opened"))
        self.assertEqual((code, err), (1, (
            "jobos: uv did not fetch the newest JobOS. What it said stands above. Nothing was "
            "changed, and what runs goes on. If this computer has no network now, run `jobos "
            "update` again once it has one.\n")))
        self.assertEqual((self.events, self.journal()), ([], None))

    def test_a_uv_that_does_not_start_is_named_with_the_install_line(self):
        self.receipt(f"{{ name = 'jobos', url = '{ARCHIVE}' }}")
        with self.fetching(status=OSError(1260, "This program is blocked by group policy")):
            code, _, err = self.run_with(AssertionError("a window was opened"))
        self.assertEqual((code, self.events), (1, []))
        self.assertTrue(err.startswith("jobos: uv did not fetch the newest JobOS: This program is "
                                       "blocked by group policy. The update has ended nothing. "),
                        err)
        self.assertIn(f"\n    {INSTALL_LINE}\n", err)

    def test_from_another_source_uv_is_asked_in_the_window_as_before(self):
        for entry in ("{ name = 'jobos', directory = 'C:/clone' }",
                      "{ name = 'jobos', git = 'https://example.org/jobos?rev=main' }",
                      f"{{ name = 'jobos', url = '{ARCHIVE}', subdirectory = 'part' }}",
                      "{ name = 'jobos' }", "{ name = 'another' }", "7"):
            with self.subTest(entry), self.fetching():
                self.receipt(entry)
                self.assertIsNone(update._archive())
        window = Window(self)
        with self.fetching():
            self.run_with(window)
        self.assertEqual(self.fetched, [])
        self.assertNotIn("--offline", window.words[-1])

    def test_what_uv_installs_anew_is_what_was_there(self):
        """The source with its extras, and every package beside JobOS. uv has forgotten them by
        then, with the receipt."""
        beside = "{ name = 'rapidocr', specifier = '==3.10.1' }"
        for entry, source in ((f"{{ name = 'jobos', url = '{ARCHIVE}' }}", f"jobos @ {ARCHIVE}"),
                              (f"{{ name = 'jobos', url = '{ARCHIVE}', extras = ['transcribe'] }}",
                               f"jobos[transcribe] @ {ARCHIVE}"),
                              ("{ name = 'jobos', directory = '/home/you/clone' }",
                               str(Path("/home/you/clone")))):
            self.receipt(entry, beside)
            origin = {"url": Path("/home/you/clone").absolute().as_uri(), "dir_info": {}}
            with self.subTest(source), mock.patch.object(sys, "prefix", str(self.tool)), \
                    mock.patch.object(about, "origin", lambda: origin):
                lines = update._window_lines(["uv"], "python", self.tool, [1], Path("mark"), False)
                source = source if source.startswith("jobos") else engines._source()
            words = ["uv", "tool", "install", "--python", "3.13", "--with", "rapidocr==3.10.1",
                     source, "--force"]
            self.assertIn(f"& {' '.join(map(about.for_powershell, words))}\n", lines)

    def test_where_windows_judges_programs_it_is_installed_anew_on_the_python_that_it_has(self):
        """By the number uv takes one of its own where it has one, and Windows refuses that."""
        self.receipt(f"{{ name = 'jobos', url = '{ARCHIVE}' }}")
        self.registry = Policy(ON)
        words = ["install", "--python", self.python, *app_control.of_age(), "--reinstall",
                 f"jobos @ {ARCHIVE}", "--force"]
        with mock.patch.object(sys, "prefix", str(self.tool)), \
                mock.patch.object(sys, "_base_executable", self.python, create=True):
            lines = update._window_lines(["uv"], "python", self.tool, [1], Path("mark"), False)
        self.assertIn(f" {' '.join(map(about.for_powershell, words))}\n", lines)

    def test_where_windows_judges_programs_no_package_is_a_new_one(self):
        """uv is told so when it fetches, and in the window, which says so as well."""
        limit = app_control.OURS
        said = f"\nWrite-Host {about.for_powershell(update.AGED)}\n"
        for state, options, anew in ((ON, "", True), (ON, f'"2026-12-20{limit}"', False),
                                     (EVALUATION, f'"2026-12-20{limit}"', False)):
            with self.subTest(state=state, options=options), self.fetching(), \
                    mock.patch.object(sys, "prefix", str(self.tool)):
                self.registry = Policy(state)
                self.set_up()
                self.receipt(f"{{ name = 'jobos', url = '{ARCHIVE}' }}")
                if options:
                    with open(self.tool / "uv-receipt.toml", "a", encoding="utf-8") as file:
                        file.write(f"[tool.options]\nexclude-newer = {options}\n")
                window = Window(self)
                code, _, err = self.run_with(window)
                self.assertEqual((code, err), (0, ""))
                told = app_control.of_age()
                self.assertEqual(self.fetched[0][0][3:5], told)
                more = [*told, "--reinstall"] if anew else told
                asks = " ".join([*update.UPGRADE, *map(about.for_powershell, more)])
                lines = window.words[-1]
                self.assertIn(f" {asks}\n", lines)
                self.assertEqual(f" {asks} --offline\n" in lines, not anew)
                self.assertIn(said, lines)
                files.remove(update.journal_file(self.dirs))
        self.registry = Policy(None)
        self.assertNotIn(said, update._window_lines(["uv"], "python", self.tool, [1],
                                                    Path("mark"), False))

    def test_a_copy_that_was_asked_for_is_the_windows_to_make(self):
        window = Window(self)
        self.run_with(window, "--copy-records")
        self.assertTrue(self.journal()["copy_records"])
        self.assertIn(" With `--copy-records` it copies the ", window.words[-1])

    def test_the_installed_jobos_starts_in_the_window_what_was_ended(self):
        self.run_with(Window(self))
        self.installed = NEW
        self.now += 40
        code, out, err = self.run_command("--finish")
        self.assertEqual((code, err, self.journal()), (0, "", None))
        self.assertEqual(self.events[2:], ["start client", "start server"])
        self.assertIn("The server and the recorder were started again from the installed JobOS "
                      "(the recorder had stopped for 45 s, ", out)

    def test_after_a_window_that_was_closed_too_early_the_finish_goes_on(self):
        """The older JobOS is the installed one still, and the roles run from it again."""
        self.run_with(Window(self))
        code, out, _ = self.run_command("--finish")
        self.assertEqual((code, self.journal()), (0, None))
        self.assertTrue(out.startswith(f"Installed as before: JobOS {OLD}.\n"), out)
        self.assertEqual(self.roles, {"server": "entry", "client": "entry"})

    def assert_nothing_was_ended(self, done, why):
        code, _, err = done
        self.assertEqual(code, 1)
        self.assertTrue(err.startswith(
            f"jobos: the window in which the update goes on did not start{why}. The update has "
            "ended nothing. The install line brings JobOS up to date as well, and installs it anew "
            f"where uv cannot upgrade it:\n    {INSTALL_LINE}\n"), err)
        self.assertEqual((self.events, self.journal()), ([], None))
        self.assertEqual(self.roles, {"server": "entry", "client": "entry"})

    def test_a_window_that_takes_long_to_begin_is_waited_for_with_a_word(self):
        waits = []

        @contextlib.contextmanager
        def waiting(say, sentence, seconds):
            waits.append((sentence, seconds, self.clock.at))
            yield
            waits.append(self.clock.at)

        with mock.patch.object(autostart, "still_waiting", waiting):
            self.run_with(Window(self, begins=3))
        self.assertEqual(waits[0], ("Still waiting for the window in which it goes on",
                                    update.BEGIN_SECONDS, 0))
        self.assertGreater(waits[1], 0, "the window had not begun by then")

    def test_a_window_that_does_not_open_leaves_every_role_running(self):
        refused = OSError(1260, "This program is blocked by group policy")
        self.assert_nothing_was_ended(self.run_with(refused),
                                      ": This program is blocked by group policy")

    def test_a_window_that_ends_before_its_first_line_leaves_every_role_running(self):
        """And is not waited for any longer."""
        self.assert_nothing_was_ended(self.run_with(Window(self, begins=None, ends=2)), "")
        self.assertLess(self.clock.at, 1)

    def test_a_window_that_was_closed_as_soon_as_it_ran_leaves_every_role_running(self):
        self.assert_nothing_was_ended(self.run_with(Window(self, begins=1, ends=2)), "")

    def test_a_window_that_does_not_begin_in_time_is_closed(self):
        """It would otherwise ask uv beside the roles, after the command has said that it did not
        start."""
        window = Window(self, begins=None)
        self.assert_nothing_was_ended(self.run_with(window), "")
        self.assertTrue(window.killed)
        self.assertGreaterEqual(self.clock.at, 60)

    def test_the_mark_of_an_earlier_window_counts_for_nothing(self):
        (self.dirs.state / "update.window").write_text("4713", encoding="utf-8")
        self.assert_nothing_was_ended(self.run_with(Window(self, begins=None)), "")

    def test_beside_another_window_that_is_at_work_none_opens(self):
        """That one began while this command was fetching."""
        with mock.patch.object(update_window, "at_work", return_value=True):
            self.assert_nothing_was_ended(self.run_with(AssertionError("a window was opened")),
                                          ": another one is at work on JobOS already")

    def test_without_powershell(self):
        self.shell = None
        self.assert_nothing_was_ended(self.run_with(AssertionError("a window was opened")),
                                      ": the program `powershell` was not found")

    def test_a_role_that_does_not_end_is_named_and_the_window_judges(self):
        self.deaf.add("server")
        window = Window(self)
        code, out, err = self.run_with(window)
        self.assertEqual((code, window.killed), (1, False))
        self.assertEqual(err, "jobos: the server could not be ended: the server did not end within "
                              "15 seconds.\n")
        self.assertIn(GOES_ON, out)
        self.assertEqual(self.events, ["end server", "end client"])

    def test_an_update_that_is_broken_off_closes_the_window(self):
        window, end = Window(self), update._end

        def ends(way):
            if way.role == "client":
                raise KeyboardInterrupt
            end(way)

        with mock.patch.object(update, "_end", ends):
            code, _, err = self.run_with(window)
        self.assertEqual((code, window.killed), (1, True))
        self.assertEqual(err, "\njobos: the update was broken off, and the server did not start "
                              "again. `jobos update --finish` goes on from there.\n")

    def test_a_role_that_an_earlier_update_ended_is_the_windows_to_start(self):
        self.ends("client")
        files.write_json(update.journal_file(self.dirs), {"jobos": OLD, "ends": {"client": 5.5}})
        self.run_with(Window(self))
        self.assertEqual(self.events, ["end server"])
        self.assertEqual(self.journal()["ends"], {"server": 1_000_000.0, "client": 5.5})

    def test_where_no_role_runs_the_window_does_the_rest(self):
        for role in autostart.ROLES:
            self.ends(role)
        code, out, _ = self.run_with(Window(self))
        self.assertEqual((code, self.events), (0, []))
        self.assertIn(GOES_ON, out)

    def test_what_waits_for_the_end_of_this_command_is_waited_for_and_no_shell(self):
        """The launcher in the directory of the tool and uv's `jobos.exe`, but not what the person
        has typed the command into, which does not end."""
        self.assertEqual(update._own_line(), [os.getpid(), 61, 60])

    @unittest.skipUnless(sys.platform == "win32", "opens a window")
    def test_a_window_opens_and_runs_what_it_is_given(self):
        with tempfile.TemporaryDirectory() as directory:
            mark = Path(directory).resolve() / "it's the mark"
            window = OPEN([scripts.POWERSHELL, "-NoProfile", "-Command",
                           f"Set-Content -LiteralPath {about.for_powershell(mark)} -Value $PID"])
            self.assertEqual(window.wait(120), 0)
            self.assertEqual(mark.read_text(encoding="utf-8").strip(), str(window.pid))


OPEN = update._open_window


def is_held(path):
    """Whether a program has this file open and lets nobody remove it. Windows says so itself. On
    the other systems PowerShell puts a lock on a file that it opens, which nobody has to heed."""
    try:
        if os.name == "nt":
            os.rename(path, path)
        else:
            import fcntl
            with open(path) as file:
                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return False


STAND_IN = '''"""A stand-in for uv and for the Python of the tool. Each call is one line of the
file NOTES, and the one that FAILS names ends with an error.

TAKES has a word for each of the first calls of uv. Such a call ends with an error too, and leaves
JobOS without what the word names, as uv does where a program is in its way: `jobos`, which is the
whole directory TOOL, or the `package` or the `receipt` in it alone. Without the package the Python
of the tool ends with an error. A call of uv that ends well brings back all. Where WAITS names a
file, uv waits until it is there. When uv was asked stands in TIMES, and in HELD for each call
whether the window held its MARK."""
import os
import shutil
import sys
import time


''' + inspect.getsource(is_held) + '''

name, *words = sys.argv[1:]
with open(os.environ["HELD"], "a", encoding="utf-8") as noted:
    noted.write(f"{name} {is_held(os.environ['MARK'])}\\n")
with open(os.environ["NOTES"], "a", encoding="utf-8") as notes:
    notes.write(" ".join([name, *words]) + "\\n")
print(f"the words of {name}", flush=True)
fails = os.environ.get("FAILS", "").split()
failed = name in fails or words[-1] in fails
tool = os.environ["TOOL"]
held = {"package": os.path.join(tool, "package"), "receipt": os.path.join(tool, "uv-receipt.toml")}
if name == "uv":
    with open(os.environ["TIMES"], "a+", encoding="utf-8") as times:
        times.write(f"{time.time()}\\n")
        times.seek(0)
        asked = len(times.readlines())
    for _ in range(600):
        if os.path.exists(os.environ.get("WAITS", __file__)):
            break
        time.sleep(0.05)
    takes = os.environ.get("TAKES", "").split()[asked - 1:asked]
    if takes == ["jobos"]:
        shutil.rmtree(tool, ignore_errors=True)
    elif takes or not failed:
        os.makedirs(tool, exist_ok=True)
        for what, path in held.items():
            open(path, "a").close()
            if [what] == takes:
                os.remove(path)
    failed = failed or bool(takes)
elif not os.path.exists(held["package"]):
    sys.exit("No module named 'jobos'")
sys.exit(3 if failed else 0)
'''

ASKED = "uv tool upgrade jobos --reinstall-package jobos"
FINISHED = "python -P -m jobos update --finish"
LOOKED = "python -P -m jobos --version"
FORCED = " ".join(["uv", *engines.uv_words(), "--force"])
"""What uv is asked where it has failed and left JobOS damaged."""


@unittest.skipUnless(scripts.POWERSHELL, "needs PowerShell")
class Lines(unittest.TestCase):
    """The lines of the window in a real PowerShell, with stand-ins for uv and for the installed
    JobOS. Every path holds a space, an apostrophe and a typographic one."""

    program_of_the_tool = scripts.InstallPs1.program_of_the_tool
    answers = scripts.InstallPs1.answers
    runs_from = scripts.InstallPs1.runs_from
    end = scripts.InstallPs1.end

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve() / "o'brien\u2019s account"
        self.kept = self.tmp / "uv tools"
        self.tool = self.kept / "jobos"
        (self.tmp / "bin").mkdir(parents=True)
        self.tool.mkdir(parents=True)
        for name in ("uv-receipt.toml", "package"):
            (self.tool / name).write_text("", encoding="utf-8")
        self.script = self.tmp / "stand_in.py"
        self.script.write_text(STAND_IN, encoding="utf-8")
        self.notes, self.mark = self.tmp / "notes.txt", self.tmp / "the mark"
        self.times, self.held = self.tmp / "times.txt", self.tmp / "held.txt"
        self.uv, self.python = self.stand_in("uv"), self.stand_in("python")

    def stand_in(self, name):
        if os.name == "nt":
            # The batch file names nothing beside itself by a path: `cmd.exe` reads it in a code
            # page that can lack a letter of one.
            path = self.tmp / "bin" / f"{name}.cmd"
            path.write_text(f'@"{sys.executable}" "%~dp0..\\stand_in.py" {name} %*\n',
                            encoding="ascii", errors="replace")
        else:
            path = self.tmp / "bin" / name
            path.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$(dirname "$0")/../stand_in.py" '
                            f'{name} "$@"\n', encoding="utf-8")
            path.chmod(0o755)
        return path

    def run_lines(self, waits_for=(), seconds=30, meanwhile=lambda: None, fetched=False,
                  beside=None, apart=0, **changes):
        """Run the lines, with Enter pressed from the start, and with `apart` seconds before uv is
        asked again. Returns their output and what the stand-ins noted."""
        with mock.patch.object(autostart, "_system", lambda: "win32"), \
                mock.patch.object(autostart, "_winreg", Registry), \
                mock.patch.object(update, "AGAIN_SECONDS", apart):
            lines = update._window_lines([str(self.uv)], str(self.python), self.tool,
                                         [*waits_for] or [99999999], self.mark, False, seconds,
                                         fetched, beside)
        env = {**os.environ, "NOTES": str(self.notes), "TIMES": str(self.times),
               "HELD": str(self.held), "MARK": str(self.mark), "TOOL": str(self.tool),
               "HOME": str(self.tmp), "PYTHONIOENCODING": "utf-8", **changes}
        timer = threading.Timer(1, meanwhile)
        timer.start()
        self.addCleanup(timer.join)
        with open(self.tmp / "printed.txt", "wb") as printed:
            done = subprocess.run([scripts.POWERSHELL, "-NoProfile", "-Command", lines],
                                  input=b"\n", env=env, cwd=self.tmp, stdout=printed,
                                  stderr=subprocess.PIPE, timeout=120)
        timer.join()
        self.err = done.stderr.decode(errors="replace")
        noted = self.notes.read_text(encoding="utf-8").splitlines() if self.notes.exists() else []
        return self.printed(), noted

    def printed(self):
        """What the window shows by now."""
        said = (self.tmp / "printed.txt").read_bytes().decode(errors="replace")
        return said.replace("\r\n", "\n")

    def holding(self):
        """For each call of a stand-in whether the window held its mark."""
        return self.held.read_text(encoding="utf-8").splitlines()

    def test_uv_is_asked_and_the_installed_jobos_finishes_and_the_window_waits_for_enter(self):
        out, noted = self.run_lines()
        self.assertEqual((noted, self.err), ([ASKED, FINISHED], ""))
        self.assertTrue(out.startswith(
            "JobOS is brought up to date in this window. Leave it open until it asks for Enter.\n"
            "Asking uv for the newest ...\nthe words of uv\nthe words of python\nPress Enter to "
            "close this window.\n"), out)

    def test_it_begins_once_the_command_has_ended(self):
        """The command is one of the programs that uv is to replace. The next one can follow at
        once, so the window holds its mark by then."""
        command = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
        noted = []

        def ends():
            until = time.monotonic() + 60
            while not is_held(self.mark) and time.monotonic() < until:
                time.sleep(0.05)
            noted.extend((is_held(self.mark), self.notes.exists()))
            command.communicate(b"\n")

        _, asked = self.run_lines(waits_for=[command.pid, 99999999], meanwhile=ends)
        self.assertEqual((noted, asked), ([True, False], [ASKED, FINISHED]))

    def test_a_command_that_takes_long_to_end_is_said_to_be_waited_for(self):
        """Once, after some seconds, and with the longest time that it can take."""
        command = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
        says = ("\nStill waiting for the command that has opened this window to end the programs "
                "of JobOS. This takes 2 minutes at the most.\n")

        def ends():
            until = time.monotonic() + 30
            while says not in self.printed() and time.monotonic() < until:
                time.sleep(0.05)
            time.sleep(2.5)     # in which it could be said again
            command.communicate(b"\n")

        with mock.patch.object(autostart, "STILL_SECONDS", 1):
            out, noted = self.run_lines(waits_for=[command.pid, 99999999], meanwhile=ends)
        self.assertEqual((noted, self.err, out.count(says)), ([ASKED, FINISHED], "", 1), out)
        out, _ = self.run_lines()
        self.assertNotIn("Still waiting", out)

    def test_what_goes_on_in_the_directory_of_the_tool_is_said_to_be_waited_for(self):
        self.program_of_the_tool()
        with mock.patch.object(autostart, "STILL_SECONDS", 1):
            out, noted = self.run_lines(seconds=3)
        self.assertEqual((noted, out.count(
            "\nStill waiting for what runs from the directory of JobOS to end. This takes a minute "
            "at the most.\n")), ([FINISHED], 1), out)

    def test_the_mark_is_held_while_uv_works_and_never_while_jobos_is_asked(self):
        """The installed JobOS would take the window for one that it must not disturb. The person
        can pause a recorder that runs again, too, while the window is still at the rest."""
        for takes, calls in (("", ["uv", "python"]),
                             ("package", ["uv", "python", "uv", "python"]),
                             ("jobos jobos jobos jobos", ["uv"] * 4 + ["python"])):
            with self.subTest(takes):
                for noted in (self.times, self.held):
                    noted.unlink(missing_ok=True)
                self.run_lines(TAKES=takes)
                self.assertEqual(self.holding(), [f"{name} {name == 'uv'}" for name in calls])

    def test_where_a_policy_forbids_it_to_hold_its_mark_it_writes_one(self):
        """PowerShell then calls nothing of .NET, and does the rest as ever."""
        lines, forbidden = update._window_lines, "[IO.File]::Open("
        with mock.patch.object(update, "_window_lines", lambda *words: lines(*words).replace(
                forbidden, "[IO.File]::Forbidden(")):
            _, noted = self.run_lines(TAKES="package")
        self.assertEqual((noted, self.err), ([ASKED, LOOKED, FORCED, FINISHED], ""))
        self.assertTrue(self.mark.exists())

    def test_what_ends_a_little_later_is_waited_for(self):
        running = self.program_of_the_tool()
        _, noted = self.run_lines(meanwhile=lambda: self.end(running))
        self.assertEqual(noted, [ASKED, FINISHED])

    def test_beside_a_program_that_goes_on_uv_is_not_asked_and_the_roles_are_started(self):
        running = self.program_of_the_tool()
        out, noted = self.run_lines(seconds=1)
        self.assertEqual(noted, [FINISHED])
        self.assertEqual(self.holding(), ["python False"], "the finish would do nothing")
        # The output of a PowerShell on Windows can lack a letter of the directory's name.
        name = re.escape(Path(running.args[0]).name)
        self.assertRegex(out, "\nWindows cannot replace a program that runs, and from the "
                              rf"directory of JobOS runs:\n    .+{name} "
                              rf"\(process {running.pid}\)\n"
                              r"So uv was not asked\. Run `jobos update` again once that has "
                              r"ended\.\n")

    def test_a_program_beside_the_directory_of_the_tool_is_in_nobodys_way(self):
        self.kept = self.tmp / "other tools"
        self.program_of_the_tool()
        _, noted = self.run_lines(seconds=1)
        self.assertEqual(noted, [ASKED, FINISHED])

    def test_what_uv_has_fetched_it_installs_without_a_network(self):
        out, noted = self.run_lines(fetched=True)
        self.assertEqual((noted, self.err), ([f"{ASKED} --offline", FINISHED], ""))
        self.assertIn("\nuv installs what it has fetched ...\nthe words of uv\n", out)

    def test_where_that_fails_uv_is_asked_once_more_with_the_network(self):
        out, noted = self.run_lines(fetched=True, FAILS="--offline")
        self.assertEqual(noted, [f"{ASKED} --offline", ASKED, FINISHED])
        self.assertNotIn("uv did not bring JobOS up to date", out)

    def test_where_uv_fails_the_same_command_is_named_and_the_roles_are_started(self):
        out, noted = self.run_lines(FAILS="uv")
        self.assertEqual(noted, [ASKED, LOOKED, FINISHED])
        self.assertIn("the words of uv\nuv did not bring JobOS up to date. What it said stands "
                      "above.\nNothing was changed. If this computer has no network now, run\n"
                      "`jobos update` again once it has one.\nthe words of python\n", out)

    DAMAGED = "That has left JobOS damaged. uv installs it anew in 0 seconds ...\n"

    def test_where_uv_took_jobos_away_it_is_asked_again_by_force(self):
        """As where a command that began in between holds `jobos.exe`: uv says that it exists
        already, and removes the environment."""
        out, noted = self.run_lines(TAKES="jobos")
        self.assertEqual((noted, self.err), ([ASKED, FORCED, FINISHED], ""))
        self.assertIn(f"the words of uv\n{self.DAMAGED}the words of uv\nthe words of python\n",
                      out)
        for said in ("did not bring JobOS up to date", "The install line", "Nothing was changed"):
            self.assertNotIn(said, out)

    def test_a_jobos_that_does_not_answer_or_has_no_receipt_is_damaged_too(self):
        """Without the receipt it answers, and uv takes it for one that is not installed: no later
        update would go through."""
        for takes, noted in (("package", [ASKED, LOOKED, FORCED, FINISHED]),
                             ("receipt", [ASKED, FORCED, FINISHED]),
                             ("jobos receipt package", [ASKED, FORCED, FORCED, LOOKED, FORCED,
                                                        FINISHED])):
            with self.subTest(takes):
                self.notes.unlink(missing_ok=True)
                self.times.unlink(missing_ok=True)
                self.assertEqual(self.run_lines(TAKES=takes), (mock.ANY, noted))
                self.assertEqual(self.err, "", "what a damaged JobOS says is no news")

    def test_a_jobos_whose_python_is_gone_is_damaged_too(self):
        self.python.unlink()
        self.assertEqual(self.run_lines(FAILS="uv")[1], [ASKED, FORCED, FORCED, FORCED])

    def test_it_is_asked_again_without_a_network_first_where_it_has_fetched_all(self):
        _, noted = self.run_lines(fetched=True, TAKES="receipt jobos")
        self.assertEqual(noted, [f"{ASKED} --offline", ASKED, f"{FORCED} --offline", FINISHED])

    def test_after_three_more_that_fail_the_install_line_is_named(self):
        out, noted = self.run_lines(TAKES="jobos", FAILS="--force")
        self.assertEqual(noted, [ASKED, *[FORCED] * 3, FINISHED])
        self.assertEqual(out.count(self.DAMAGED), 3)
        self.assertIn("the words of uv\nuv did not bring JobOS up to date. What it said stands "
                      f"above.\nThe install line installs it anew:\n    {INSTALL_LINE}\nAfter an "
                      "update by other means, `jobos update --finish` brings everything that runs "
                      "or was copied from JobOS in line with it.\n", out)

    def test_some_seconds_lie_between_two_that_fail(self):
        """What was in the way can be a program that looks at every new file."""
        self.run_lines(apart=3, TAKES="jobos")
        asked = [float(at) for at in self.times.read_text(encoding="utf-8").split()]
        self.assertEqual(len(asked), 2)
        self.assertGreaterEqual(asked[1] - asked[0], 3)

    def beside_uv(self, goes_on):
        """Run the lines while a program begins in the directory of JobOS as soon as uv is at
        work, and ends a little after uv has failed, or `goes_on`. Returns their output, what was
        noted, the program, and what had been noted right before it ended."""
        self.end(self.program_of_the_tool("first"))     # or the test is skipped, as there is none
        waits, begun = self.tmp / "go on", []

        def begins():
            while not self.notes.exists():
                time.sleep(0.05)
            begun.append(self.program_of_the_tool())
            waits.touch()
            if not goes_on:
                time.sleep(3)
                begun.append(self.notes.read_text(encoding="utf-8").splitlines())
                self.end(begun[0])

        out, noted = self.run_lines(seconds=1 if goes_on else 30, meanwhile=begins,
                                    TAKES="receipt", WAITS=str(waits))
        return out, noted, *begun

    def test_what_began_while_uv_worked_is_waited_for_before_it_is_asked_again(self):
        _, noted, _, before = self.beside_uv(goes_on=False)
        self.assertEqual(before, [ASKED])
        self.assertEqual(noted, [ASKED, FORCED, FINISHED])

    def test_beside_a_program_that_goes_on_then_the_install_line_is_for_afterward(self):
        out, noted, running = self.beside_uv(goes_on=True)
        self.assertEqual(noted, [ASKED, FINISHED])
        self.assertEqual(self.holding(), ["uv True", "python False"])
        self.assertRegex(out, "\nWindows cannot replace a program that runs, and from the "
                              rf"directory of JobOS runs:\n    .+ \(process {running.pid}\)\n"
                              r"Once that has ended, JobOS has to be installed anew\.\n"
                              r"The install line installs it anew:\n    irm ")
        self.assertNotIn("So uv was not asked", out)

    def test_uv_is_told_where_it_keeps_this_jobos_whatever_the_terminal_says(self):
        commands = self.tmp / "bin"
        (self.tool / "uv-receipt.toml").write_text(
            receipt().replace("/opt/bin", commands.as_posix()), encoding="utf-8")
        self.script.write_text(STAND_IN.replace(
            "*words]) +", "*words, *map(os.environ.get, ('UV_TOOL_DIR', 'UV_TOOL_BIN_DIR'))]) +"),
            encoding="utf-8")
        with mock.patch.object(sys, "prefix", str(self.tool)):
            _, noted = self.run_lines(UV_TOOL_DIR="another", UV_TOOL_BIN_DIR="another")
        self.assertEqual((noted, self.err), (
            [f"{asked} {self.kept} {commands}" for asked in (ASKED, FINISHED)], ""))

    def test_where_uv_does_not_start_that_counts_as_a_failure(self):
        self.uv.unlink()
        out, noted = self.run_lines()
        self.assertEqual(noted, [LOOKED, FINISHED])
        self.assertIn("uv did not bring JobOS up to date.", out)


class Quoted(unittest.TestCase):
    def test_the_lines_hold_no_double_quotation_mark(self):
        """A command line would carry one in another form."""
        self.assertNotIn('"', update._window_lines(
            ["uv"], "python", Path("tool"), [1], Path("mark"), copy=True))


if __name__ == "__main__":
    unittest.main()
