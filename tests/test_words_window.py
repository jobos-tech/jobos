"""`jobos words install` on Windows: the window of `jobos update` puts what reads the words beside
JobOS, once nothing of JobOS runs any more."""

import contextlib
import errno
import io
import os
import unittest
from unittest import mock

from jobos import app_control, update
from jobos.server import page
from tests import test_care_update_window as updates
from tests import test_install_scripts as scripts
from tests.care_update_support import PIDS, Computer

SOURCE = "https://example.com/user/jobos/archive/refs/heads/main.tar.gz"

BESIDE = update.Beside(["tool", "install", "--python", "3.13", "--with", "it's-one", SOURCE],
                       ["words", "install", "screens", "--placed"])

STOPS = ("The server and the recorder run and were started by their entries; both are started "
         "again in a moment, and the recorder stops for a moment.\n")

GOES_ON = ("It goes on in the window that has opened, and ends there. Type no other `jobos` command "
           "until that window asks for Enter. If it is closed before, `jobos update --finish` "
           "starts again what was ended.\n")


class Puts(Computer):
    """The command's part, with a stand-in for the window."""

    def setUp(self):
        super().setUp()
        self.system, self.shell = "win32", ["powershell.exe"]
        patch = mock.patch.object(update, "time", updates.Clock())
        patch.start()
        self.addCleanup(patch.stop)
        self.set_up()

    def program(self, name, path=None):
        return {"uv": self.uv, "powershell": self.shell}.get(name)

    def put(self, window, beside=BESIDE):
        """`put_beside`, for which this window opens, or this error comes in its place."""
        opens = {"side_effect": window if isinstance(window, Exception) else window.opens}
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(update, "_open_window", **opens), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            code = update.put_beside(self.dirs, beside, print)
        return code, out.getvalue(), err.getvalue()

    def assertRunsOn(self, answer, why):
        """Nothing was ended, and nothing is left that an update would go on with."""
        code, out, err = answer
        self.assertEqual((code, self.events, self.journal()), (1, [], None))
        self.assertEqual(err, f"jobos: {why} Nothing was changed, and what runs goes on. `jobos "
                              "words install` tries it again.\n")

    def test_what_runs_is_ended_only_once_the_window_runs(self):
        window, noted = updates.Window(self, begins=3), []
        opens = window.opens
        window.opens = lambda words: noted.append(self.journal()["ends"]) or opens(words)
        self.assertEqual(self.put(window), (0, STOPS + GOES_ON, ""))
        self.assertEqual(noted, [{"server": None, "client": None}], "noted before it is ended")
        self.assertEqual(window.events, [], "a role was ended before the window ran")
        self.assertEqual(self.events, ["end server", "end client"])
        self.assertEqual(self.journal()["ends"], {"server": 1_000_000.0, "client": 1_000_002.0})
        self.assertEqual(window.words[-1], update._window_lines(
            self.uv, self.python, self.tool, [os.getpid(), 61, 60],
            self.dirs.state / "update.window", False, fetched=True, beside=BESIDE))

    def test_the_journal_tells_which_command_was_there_before_uv_is_asked(self):
        with mock.patch.object(app_control, "written", lambda: 1_700_000_000_123_456_700):
            self.put(updates.Window(self))
        self.assertEqual(self.journal()["command"], 1_700_000_000_123_456_700)

    def test_where_nothing_runs_nothing_is_said_of_it(self):
        for role in ("server", "client"):
            self.ends(role)
        self.assertEqual(self.put(updates.Window(self)), (0, GOES_ON, ""))

    def test_what_a_person_or_an_agent_runs_is_named_and_nothing_is_changed(self):
        self.starts("client", by="hand")
        self.others = [(77, 50, str(self.tool / "Scripts" / "python.exe"))]
        code, out, err = self.put(AssertionError("a window was opened"))
        self.assertEqual((code, out, self.events, self.journal()), (1, "", [], None))
        self.assertEqual(err, f"jobos: {update.hindered_beside(self.dirs)}\n")
        self.assertIn("the recorder, which was started by hand", err)
        self.assertIn("Then run `jobos words install` again.", err)

    def test_on_another_system_nothing_is_in_the_way(self):
        self.starts("client", by="hand")
        self.assertIn("by hand", update.hindered_beside(self.dirs))
        self.system = "linux"
        with mock.patch.object(update, "look", side_effect=AssertionError):
            self.assertIsNone(update.hindered_beside(self.dirs))

    def test_without_a_powershell_everything_runs_on(self):
        self.shell = None
        self.assertRunsOn(self.put(AssertionError("a window was opened")),
                          "the window in which it goes on did not start: the program `powershell` "
                          "was not found.")

    def test_where_the_window_does_not_begin_everything_runs_on(self):
        window = updates.Window(self, begins=10**6)
        self.assertRunsOn(self.put(window), "the window in which it goes on did not start.")
        self.assertTrue(window.killed)

    def test_what_an_earlier_update_ended_stays_noted(self):
        self.put(updates.Window(self))
        self.shell = None
        self.assertEqual(self.put(AssertionError("a window was opened"))[0], 1)
        self.assertEqual(set(self.journal()["ends"]), {"server", "client"})

    def test_after_a_window_that_was_closed_the_finish_opens_no_page(self):
        """The person types it then. It starts again what was ended, and only the window has the
        words for what comes after that."""
        again = BESIDE._replace(then=[*BESIDE.then, "--page-again"])
        self.assertEqual(self.put(updates.Window(self), again)[0], 0)
        self.assertEqual(self.roles, {}, "ended for a window that never came to its end")
        with mock.patch.object(page, "show", side_effect=AssertionError("a page was opened")):
            code, out, err = self.run_command("--finish")
        self.assertEqual((code, err, self.journal()), (0, "", None), out)
        self.assertEqual(self.roles, {"server": "entry", "client": "entry"})
        self.assertNotIn("page", out)

    def test_on_a_full_disk_everything_runs_on(self):
        full = OSError(errno.ENOSPC, "No space left on device")
        with mock.patch.object(update, "_write_journal", side_effect=full):
            code, out, err = self.put(AssertionError("a window was opened"))
        self.assertEqual((code, self.events), (1, []))
        self.assertEqual(err, "jobos: nothing was put beside JobOS: the disk is full. Nothing was "
                              "changed, and what runs goes on. Run `jobos words install` again "
                              "once that is put right.\n")


ASKED = f"uv tool install --python 3.13 --with it's-one {SOURCE}"
THEN = "python -P -m jobos words install screens --placed"


@unittest.skipUnless(scripts.POWERSHELL, "needs PowerShell")
class Lines(unittest.TestCase):
    """The lines of the window in a real PowerShell."""

    setUp, stand_in = updates.Lines.setUp, updates.Lines.stand_in
    run_lines, end = updates.Lines.run_lines, updates.Lines.end
    printed = updates.Lines.printed
    program_of_the_tool = updates.Lines.program_of_the_tool
    answers, runs_from = updates.Lines.answers, updates.Lines.runs_from

    def lines(self, **more):
        return self.run_lines(fetched=True, beside=BESIDE, **more)

    def test_they_are_put_there_out_of_the_cache_and_tried_once_the_roles_run_again(self):
        out, noted = self.lines()
        self.assertEqual((noted, self.err), ([f"{ASKED} --offline", updates.FINISHED, THEN], ""))
        self.assertTrue(out.startswith(
            "What reads the words is put beside JobOS in this window. Leave it open until it asks "
            "for Enter.\nuv installs what it has fetched ...\n"), out)
        self.assertTrue(out.rstrip().endswith("Press Enter to close this window."), out)

    def test_what_is_not_in_the_cache_is_fetched(self):
        _, noted = self.lines(FAILS="--offline")
        self.assertEqual(noted, [f"{ASKED} --offline", ASKED, updates.FINISHED, THEN])

    def test_where_uv_fails_the_roles_run_again_and_nothing_is_tried(self):
        out, noted = self.lines(FAILS="uv")
        self.assertEqual(noted, [f"{ASKED} --offline", ASKED, updates.LOOKED, updates.FINISHED])
        self.assertIn("\nuv did not put it beside JobOS. What it said stands above.\n", out)
        self.assertIn("Nothing was changed. If this computer has no network now, run\n`jobos words "
                      "install` again once it has one.\n", out)

    def test_where_uv_took_jobos_away_the_same_is_put_there_by_force_and_then_tried(self):
        """The next command on the line in which this one was typed can be in its way."""
        out, noted = self.lines(TAKES="jobos jobos")
        by_force = f"{ASKED} --force --offline"
        self.assertEqual((noted, self.err), (
            [f"{ASKED} --offline", ASKED, by_force, updates.FINISHED, THEN], ""))
        self.assertNotIn("uv did not put it beside JobOS", out)

    def test_beside_a_program_that_goes_on_nothing_is_tried(self):
        running = self.program_of_the_tool()
        self.addCleanup(self.end, running)
        out, noted = self.lines(seconds=1)
        self.assertEqual(noted, [updates.FINISHED])
        self.assertIn("\nSo uv was not asked. Run `jobos words install` again once that has "
                      "ended.\n", out)

    def test_an_update_tries_nothing(self):
        _, noted = self.run_lines(fetched=True)
        self.assertEqual(noted, [f"{updates.ASKED} --offline", updates.FINISHED])


if __name__ == "__main__":
    unittest.main()
