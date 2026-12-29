"""`jobos update` that is ended from outside: by a tool that gives a command its time, and by a
terminal that is closed. It goes the way of a Ctrl-C."""

import io
import os
import signal
import subprocess
import time
import unittest
from unittest import mock

from jobos.client.recorder import macos_build
from jobos.server import store
from tests import test_care_update_uv as real_programs
from tests.test_care_update_finish import Finishing
from tests.test_care_update_macos import OnAMac
from tests.test_macos_permissions import on_a_stand_in_mac

SIGNALS = [getattr(signal, name) for name in ("SIGTERM", "SIGHUP") if hasattr(signal, name)]

BROKEN_OFF = ("\njobos: the update was broken off, and the server and the recorder did not start "
              "again. `jobos update --finish` goes on from there.\n")


class Caught(unittest.TestCase):
    """What a test sends to itself reaches this program and not the one that runs the tests: a
    command that does not hear a signal would otherwise end them."""

    def setUp(self):
        super().setUp()
        self.missed = []
        for number in SIGNALS:
            before = signal.signal(number, lambda *_: self.missed.append("a signal was not heard"))
            self.addCleanup(signal.signal, number, before)
        self.before = {number: signal.getsignal(number) for number in SIGNALS}

    def assert_as_before(self):
        self.assertEqual({number: signal.getsignal(number) for number in SIGNALS}, self.before)
        self.assertEqual(self.missed, [])


@unittest.skipUnless(os.name == "posix", "Windows ends a program without a signal that it hears")
class Ended(Caught, Finishing):
    def test_the_sentence_of_a_ctrl_c_says_what_does_not_run(self):
        self.records()
        for number in SIGNALS:
            with self.subTest(number):
                self.updated()
                with mock.patch.object(store, "Store",
                                       side_effect=lambda *_: signal.raise_signal(number)):
                    code, _, err = self.run_command("--finish")
                self.assertEqual((code, err), (1, BROKEN_OFF))
                self.assert_as_before()
                self.finish()
                self.assert_in_line()
                self.forget()

    def test_a_signal_that_is_ignored_stays_so(self):
        """As SIGHUP is for a command that `nohup` has started."""
        self.records()
        opened = store.Store
        for number in SIGNALS:
            with self.subTest(number):
                signal.signal(number, signal.SIG_IGN)
                self.updated()

                def opens(path, number=number):
                    signal.raise_signal(number)
                    return opened(path)

                with mock.patch.object(store, "Store", opens):
                    self.finish()
                self.assert_in_line()
                self.assertIs(signal.getsignal(number), signal.SIG_IGN)
                self.forget()


class Terminal(io.StringIO):
    """A terminal's end of an output. Once its window is closed it is none any more, and every
    write to it fails."""

    there = True

    def isatty(self):
        return self.there

    def write(self, text):
        if not self.there:
            raise OSError(5, "Input/output error")
        return super().write(text)


@on_a_stand_in_mac
class EndedWhileTheApplicationIsBuilt(Caught, OnAMac):
    """The recorder is down for the build, which can take a minute."""

    def ended_by(self, number, meanwhile=lambda: None):
        """The command, ended by this signal while the application is compiled, and once more while
        the recorder is started, as a shell sends SIGHUP after the terminal has. Returns its
        status."""
        run, started = subprocess.run, self.start_by_entry

        def builds(words, **more):
            if words[0] != "sh":
                return run(words, **more)
            meanwhile()
            signal.raise_signal(number)

        def starts(role):
            if role == "client":
                signal.raise_signal(number)
            started(role)

        with mock.patch.object(macos_build.subprocess, "run", builds), \
                mock.patch.object(self, "start_by_entry", starts):
            return self.run_command("--finish")[0]

    def test_the_roles_run_again(self):
        for number in SIGNALS:
            with self.subTest(number):
                self.assertEqual(self.ended_by(number), 1, "the build was not made")
                self.assertEqual(self.roles, {"server": "entry", "client": "entry"})
                self.assert_as_before()
                self.forget()
                self.updated()

    def test_a_terminal_that_is_gone_keeps_nothing_from_being_started(self):
        terminals = Terminal(), Terminal()

        def closes():
            for terminal in terminals:
                terminal.there = False

        # The fixture runs the command with an output and an error output that it makes so.
        output = mock.Mock(StringIO=mock.Mock(side_effect=terminals))
        with mock.patch("tests.care_update_support.io", output):
            self.assertEqual(self.ended_by(signal.SIGHUP, closes), 1)
        self.assertEqual(self.roles, {"server": "entry", "client": "entry"})
        self.assertIn("Building the JobOS helper application.", terminals[0].getvalue())
        self.assert_as_before()


SLOW = '''"""A stand-in for `uv` that has taken the installed JobOS away, and puts the newer one in
its place once it is told to go on."""
import os
import shutil
import time
from pathlib import Path

shutil.rmtree(os.environ["INSTALLED"])
Path(os.environ["BEGUN"]).touch()
while not os.path.exists(os.environ["GOES_ON"]):
    time.sleep(0.05)
shutil.copytree(os.environ["NEWER"], os.environ["INSTALLED"])
Path(os.environ["DONE"]).touch()
'''


class WhileUvWorks(real_programs.TakingOver):
    """uv ended at that moment would leave a computer without a `jobos` command."""

    # Its own tests run in its own module.
    test_the_jobos_that_uv_has_installed_finishes_the_update = None
    test_the_older_jobos_reads_nothing_of_its_package_once_uv_has_begun = None

    def waits_for(self, path):
        deadline = time.monotonic() + 60
        while not path.exists():
            self.assertLess(time.monotonic(), deadline, f"{path.name} did not come")
            time.sleep(0.05)

    def test_uv_comes_to_its_end_when_the_command_is_ended(self):
        (self.tmp / "uv.py").write_text(SLOW, encoding="utf-8")
        begun, goes_on, done = (self.tmp / name for name in ("begun", "goes on", "done"))
        self.addCleanup(goes_on.touch)
        errors = self.tmp / "errors.txt"
        with open(errors, "wb") as err:
            command = subprocess.Popen(
                [str(self.python), str(self.command), "update"], cwd=self.clone,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=err,
                env={"HOME": str(self.tmp / "account"), "JOBOS_HOME": str(self.copy),
                     "PATH": str(self.tmp / "bin"), "PYTHONDONTWRITEBYTECODE": "1",
                     "INSTALLED": str(self.package), "NEWER": str(self.tmp / "newer" / "jobos"),
                     "BEGUN": str(begun), "GOES_ON": str(goes_on), "DONE": str(done)})
        try:
            self.waits_for(begun)
            command.send_signal(signal.SIGTERM)
            self.assertEqual(command.wait(60), 1)
        finally:
            if command.poll() is None:
                command.kill()
                command.wait()
        self.assertEqual(errors.read_text(encoding="utf-8"), (
            "\njobos: the update was broken off. `jobos update --finish` goes on from there.\n"))
        self.assertFalse(self.package.exists())
        goes_on.touch()
        self.waits_for(done)
        self.assertIn("a27b6a9", (self.package / "commit.txt").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
