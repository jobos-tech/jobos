"""What somebody reads who waits for JobOS to end one of its programs (`autostart.still_waiting`).
After ten seconds one line says that the command still waits, for what, and for how long at the
most. On a slow computer nothing stood there for a minute, and the command was taken for one that
hangs."""

import contextlib
import threading
import unittest
from unittest import mock

from jobos import autostart, uninstall, update
from jobos.client import cli as client_cli
from jobos.client import icon
from jobos.server import running
from tests import care_uninstall_support, care_update_support
from tests.test_care_update_finish import Finishing

LINE = "Still waiting for the recorder to end"


class TheLine(unittest.TestCase):
    def setUp(self):
        self.said, self.told = [], threading.Event()
        self.threads = threading.active_count()

    def say(self, line):
        self.said.append(line)
        self.told.set()

    def test_after_some_seconds_it_says_once_what_is_waited_for_and_for_how_long(self):
        with mock.patch.object(autostart, "STILL_SECONDS", 0.01), \
                autostart.still_waiting(self.say, LINE, 100):
            self.assertTrue(self.told.wait(60))
        self.assertEqual(self.said, [f"{LINE}. This takes 2 minutes at the most."])

    def test_nothing_is_said_of_what_ends_sooner_and_nothing_comes_after_it(self):
        self.assertEqual(autostart.STILL_SECONDS, 10)
        with autostart.still_waiting(self.say, LINE, 100):
            self.assertEqual(threading.active_count(), self.threads + 1)
        self.assertEqual((self.said, threading.active_count()), ([], self.threads))

    def test_what_fails_or_is_broken_off_ends_it_too(self):
        for error in (OSError(5, "x"), KeyboardInterrupt()):
            with self.assertRaises(type(error)), autostart.still_waiting(self.say, LINE, 100):
                raise error
            self.assertEqual((self.said, threading.active_count()), ([], self.threads))

    def test_a_terminal_that_is_gone_keeps_nothing_from_its_end(self):
        def gone(line):
            self.say(line)
            raise OSError(5, "Input/output error")

        with mock.patch.object(autostart, "STILL_SECONDS", 0.01), \
                mock.patch.object(threading, "excepthook") as hook, \
                autostart.still_waiting(gone, LINE, 100):
            self.assertTrue(self.told.wait(60))
        self.assertEqual(hook.mock_calls, [])

    def test_the_longest_time_is_said_in_whole_minutes(self):
        for seconds, said in ((1, "a minute"), (60, "a minute"), (61, "2 minutes"),
                              (120, "2 minutes"), (250, "5 minutes")):
            self.assertEqual(autostart.at_the_most(LINE, seconds),
                             f"{LINE}. This takes {said} at the most.")


class HowLong(unittest.TestCase):
    def test_it_is_the_sum_of_what_each_step_may_take(self):
        """On Windows each look at what runs starts PowerShell, which can take a minute there."""
        alone = {"server": running.STOP_SECONDS, "client": client_cli.STOP_SECONDS,
                 "icon": icon.STOP_SECONDS}
        for system in care_update_support.SYSTEMS:
            for role, seconds in alone.items():
                with self.subTest(system=system, role=role), \
                        mock.patch.object(autostart, "_system", lambda: system):
                    entry = seconds if system == "win32" else autostart.STOP_SECONDS + 10
                    looks = 3 * uninstall.ASK_SECONDS if system == "win32" else 0
                    self.assertEqual(autostart.longest_stop(role), entry)
                    self.assertEqual(update._longest(role), entry + autostart.STARTED_SECONDS)
                    self.assertEqual(uninstall._longest(role),
                                     entry + seconds + uninstall.GONE_SECONDS + looks)


class Noted:
    """`waits` has what each wait would say and what was done while it went on, in its order."""

    def noting(self):
        self.events = events = []

        @contextlib.contextmanager
        def waiting(say, sentence, seconds):
            events.append((sentence, seconds))
            yield
            events.append("over")

        return mock.patch.object(autostart, "still_waiting", waiting)


class Uninstalling(Noted, care_uninstall_support.Computer):
    def ends(self, *looks, entry=False):
        """End a recorder of which each of these looks says whether it runs."""
        if entry:
            self.entry("client")
        looks, terminal = iter(looks), mock.Mock()

        def look(*_):
            runs = next(looks)
            self.events.append("runs" if runs else "is gone")
            return runs, 7 if runs else None

        plan = uninstall.look(self.dirs)
        with self.noting(), mock.patch.object(uninstall, "_running", look), \
                mock.patch.object(uninstall, "_stop",
                                  lambda *_: self.events.append("stop") or []):
            terminal.say.side_effect = self.events.append
            uninstall._end("client", plan, uninstall.Report(), terminal)
        return self.events

    def test_a_role_is_waited_for_from_the_line_on_which_it_is_ended(self):
        self.assertEqual(self.ends(True, True, True, False, False), [
            "runs", "Ending the recorder.", (LINE, uninstall._longest("client")), "runs", "stop",
            "runs", "is gone", "is gone", "over"])

    def test_the_entry_of_a_role_that_does_not_run_is_waited_for_by_nobody(self):
        self.assertEqual(self.ends(False, False, False, entry=True), [
            "is gone", "Removing what starts the recorder at login.", "is gone", "is gone"])

    def test_the_last_look_at_all_of_them_is_waited_for_as_well(self):
        """It is made before the files go, and on Windows it takes a while for each role."""
        rounds, end = [], uninstall._end_roles

        def ending(*words):
            rounds.append(list(self.events))
            return end(*words)

        with self.noting(), mock.patch.object(uninstall, "_end_roles", ending):
            status, out, _ = self.uninstall("--yes")
        self.assertEqual(status, 0, out)
        last = ("Still looking whether something of JobOS was started again",
                len(uninstall._roles()) * uninstall.ASK_SECONDS)
        self.assertEqual((rounds[-1], self.events), ([last], [last, "over"]))
        self.assertTrue(all(last not in before for before in rounds[:-1]))


class Updating(Noted, Finishing):
    def test_each_role_that_is_ended_is_waited_for_until_it_is_gone(self):
        self.updated()
        gone = update._gone

        def looks(role):
            self.events.append(f"look for the {role}")
            return gone(role)

        with self.noting(), mock.patch.object(update, "_gone", looks):
            waits = self.events
            self.finish()
        self.assertEqual(waits[:8], [
            ("Still waiting for the server to end", update._longest("server")), "end server",
            "look for the server", "over",
            (LINE, update._longest("client")), "end client", "look for the client", "over"])


if __name__ == "__main__":
    unittest.main()
