"""The face of the icon on Linux, run as the program that it is, for its tests.

The test plays `icon.py`: it writes the lines that a face is given and reads those that it gives.
The desktop is `tests/icon_linux_desktop.py`, on a bus of the tests' own. That bus starts no other
program, and the face is given no display, so that nothing reaches the desktop of whoever runs the
tests.
"""

import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

from jobos.client import icon_linux

SECONDS = 30
"""How long a line is waited for that has to come. No test waits so long unless it fails."""

WATCHER = "org.kde.StatusNotifierWatcher"
ITEM = "org.kde.StatusNotifierItem"
MENU = "com.canonical.dbusmenu"

BUS = """<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig>
  <type>session</type>
  <listen>unix:path={address}</listen>
  <auth>EXTERNAL</auth>
  <policy context="default">
    <allow send_destination="*" eavesdrop="true"/>
    <allow eavesdrop="true"/>
    <allow own="*"/>
  </policy>
</busconfig>
"""
"""The settings of a bus that knows of no program that it could start."""

COMMAND = icon_linux.command() if sys.platform == "linux" else []

needs_a_bus = unittest.skipUnless(
    COMMAND and shutil.which("dbus-daemon"), "needs dbus-daemon and a Python with `gi`")


class Program:
    """A program that takes and gives lines of JSON. What it writes to its standard error is in
    the file `errors`."""

    def __init__(self, test, words, env, errors):
        self.kept, self.lines, self.errors = [], queue.Queue(), errors
        with open(errors, "wb") as log:
            self.process = subprocess.Popen(words, env=env, stdin=subprocess.PIPE,
                                            stdout=subprocess.PIPE, stderr=log)
        self.reader = threading.Thread(target=self._read)
        self.reader.start()
        test.addCleanup(self.end)

    def _read(self):
        for line in self.process.stdout:
            self.lines.put(json.loads(line))
        self.lines.put(None)

    def tell(self, **line):
        self.write(json.dumps(line).encode() + b"\n")

    def write(self, data):
        self.process.stdin.write(data)
        self.process.stdin.flush()

    def next(self, word, until=None):
        """What the next line with this word says. Lines with other words are kept for later, and do
        not lengthen the time: some come every few seconds for as long as the program runs."""
        until = until or time.monotonic() + SECONDS
        for number, line in enumerate(self.kept):
            if word in line:
                return self.kept.pop(number)[word]
        while True:
            try:
                line = self.lines.get(timeout=max(0, until - time.monotonic()))
            except queue.Empty:
                raise AssertionError(f"no line with {word!r} came; others: {self.kept}") from None
            if line is None:
                self.lines.put(None)
                raise AssertionError(f"the program has ended without a line with {word!r}: "
                                     f"{self.errors.read_text()}")
            if word in line:
                return line[word]
            self.kept.append(line)

    def rest(self):
        """The lines that nobody has asked for, of a program that has ended."""
        while (line := self.lines.get(timeout=SECONDS)) is not None:
            self.kept.append(line)
        return self.kept

    def end(self):
        """End it by its pipe, and give the status with which it ended."""
        if not self.process.stdin.closed:
            try:
                self.process.stdin.close()
            except BrokenPipeError:
                pass        # it has ended, with a line of the test still in the pipe
        try:
            status = self.process.wait(SECONDS)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
            status = "it did not end with its pipe"
        self.reader.join()
        self.process.stdout.close()
        return status


class Desktop(Program):
    """The desktop's side: `tests/icon_linux_desktop.py`."""

    def __init__(self, test, env):
        super().__init__(test, [COMMAND[0], "-I", "-B",
                                str(Path(__file__).with_name("icon_linux_desktop.py"))],
                         env, test.directory / "desktop.errors")

    def own(self, name):
        self.tell(own=name)
        assert self.next("owns") == name

    def leave(self, name):
        self.tell(leave=name)
        assert self.next("left") == name

    def ask(self, *question):
        """What another program answers. An error of the bus is an AssertionError here."""
        self.tell(ask=question)
        return self.answer()

    def answer(self):
        """The answer to the question that was told first and has none yet."""
        until = time.monotonic() + SECONDS
        while True:
            for number, line in enumerate(self.kept):
                if "answer" in line or "refused" in line:
                    del self.kept[number]
                    if "refused" in line:
                        raise AssertionError(line["refused"])
                    return line["answer"]
            line = self.lines.get(timeout=max(0, until - time.monotonic()))
            self.kept.append(line if line is not None else {"refused": "the desktop has ended"})

    def called(self, method):
        """The arguments of the next call of that method."""
        return self._named("called", method)

    def signal(self, name):
        """The arguments of the next signal of that name."""
        return self._named("signal", name)

    def _named(self, word, wanted):
        until = time.monotonic() + SECONDS
        while True:
            name, arguments = self.next(word, until)
            if name == wanted:
                return arguments

    def heard(self, word):
        """What the lines with this word say that have come by now and were not asked for."""
        self.ask("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "GetId",
                 None, None)        # the lines before its answer are kept by that
        return [line[word] for line in self.kept if word in line]


@needs_a_bus
class Faced(unittest.TestCase):
    """A test with a bus of its own, a made-up desktop on it (`desktop`) and, once it is started,
    the face (`face`)."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        address = self.directory / "bus"
        settings = self.directory / "bus.conf"
        settings.write_text(BUS.format(address=address))
        daemon = subprocess.Popen(
            ["dbus-daemon", f"--config-file={settings}", "--nofork", "--print-address=1"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, env={"PATH": os.environ["PATH"]})
        self.addCleanup(daemon.stdout.close)
        self.addCleanup(daemon.wait)
        self.addCleanup(daemon.terminate)
        daemon.stdout.readline()        # it is there once it has said where
        self.env = {"PATH": os.environ["PATH"], "HOME": directory.name, "LANG": "C.UTF-8",
                    "DBUS_SESSION_BUS_ADDRESS": f"unix:path={address}",
                    "DBUS_SYSTEM_BUS_ADDRESS": f"unix:path={address}"}
        self.desktop = Desktop(self, self.env)

    def start(self, **env):
        """Start the face, with these variables beside the ones that every program here has."""
        self.face = Program(self, COMMAND, {**self.env, **env}, self.directory / "face.errors")
        return self.face

    def show(self, state="recording", menu=(("JobOS records the screen and the sound.", ""),)):
        """Give the face what it is to show. An entry of `menu` is `(text, key[, entries])`."""
        def entry(text, key="", entries=()):
            return [text, key, [entry(*one) for one in entries]]
        self.face.tell(show={"state": state, "menu": [entry(*one) for one in menu]})

    def said(self):
        """What the face has written to its standard error."""
        return self.face.errors.read_text()

    def until(self, holds):
        """Wait until something holds."""
        end = time.monotonic() + SECONDS
        while not holds():
            self.assertLess(time.monotonic(), end, "it never came to that")
            time.sleep(.01)
