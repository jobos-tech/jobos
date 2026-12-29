"""The face of the icon on a Mac: the helper application, built and started with the word `face`.

Without a Mac no test here runs. With one they need Apple's compiler, a person's login at the screen
and the word of whoever runs them (`JOBOS_TEST_FACE=1`), because macOS asks a question there:
whether this application may give notifications. The application is built with an identifier of its
own, so that no answer counts for the JobOS of that Mac. Its name stays in the list of System
Settings, Notifications.

What a person sees of a notification, no program can tell.
"""

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from jobos.client import icon
from jobos.client.recorder import macos_build

PATIENCE = 60

CHILD = """
import json, signal, sys

told = {}
signal.signal(signal.SIGTERM, lambda *_: sys.exit(3))
print(json.dumps({"say": {"title": "A test", "text": "of the notifications of JobOS"}}), flush=True)
for line in sys.stdin:
    told.update(json.loads(line))
    if {"idle", "place", "notifications"} <= set(told):
        print(json.dumps(told), file=sys.stderr, flush=True)
        if sys.argv[1] == "ends":
            sys.exit(7)
if sys.argv[1] == "waits":
    print("the end", file=sys.stderr, flush=True)
"""
"""The program of the icon in these tests. It ends with the status 7 once it was told everything, or
goes on until it is asked to end, or until its face is gone."""


@unittest.skipUnless(sys.platform == "darwin" and os.environ.get("JOBOS_TEST_FACE")
                     and shutil.which("swiftc"),
                     "it asks a question on the screen of a Mac: JOBOS_TEST_FACE=1 there")
class OnAMac(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        sources = Path(tmp.name) / "sources"
        shutil.copytree(macos_build.source("build.sh").parent, sources,
                        ignore=shutil.ignore_patterns("build"))
        plist = sources / "Info.plist"
        text = plist.read_text(encoding="utf-8")
        own = text.replace("tech.jobos.recorder", "tech.jobos.recorder.test")
        assert own != text
        plist.write_text(own, encoding="utf-8")
        subprocess.run(["sh", str(sources / "build.sh"), tmp.name], check=True,
                       capture_output=True)
        cls.program = str(Path(tmp.name) / "JobOS.app" / "Contents" / "MacOS" / "JobOS")

    def start(self, *words):
        process = subprocess.Popen([self.program, *words], stdin=subprocess.DEVNULL,
                                   stderr=subprocess.PIPE, text=True)
        self.addCleanup(process.stderr.close)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        return process

    def face(self, how):
        return self.start("face", sys.executable, "-B", "-c", CHILD, how)

    def says(self, process, begins):
        """The next line of the program that begins so. macOS writes lines of its own there, as for
        an application in a temporary directory."""
        return next(line for line in process.stderr if line.startswith(begins))

    def test_the_word_alone_ends_well_and_one_that_is_not_known_does_not(self):
        self.assertEqual(self.start("face").wait(PATIENCE), 0)
        self.assertEqual(self.start("mask").wait(PATIENCE), 2)

    def test_it_ends_with_its_program_every_time(self):
        """macOS tells of the end of a process once, and a moment before the process can be waited
        for. A face that only looked at that moment missed the end in one of eight starts. It then
        stayed for good, and launchd starts no other one beside it."""
        for _ in range(50):
            self.assertEqual(self.face("ends").wait(PATIENCE), 7)

    def test_it_tells_what_the_program_of_the_icon_has_to_know_and_ends_with_it(self):
        process = self.face("ends")
        told = json.loads(self.says(process, "{"))
        self.assertEqual(process.wait(PATIENCE), 7)
        self.assertIs(told["place"], True)
        self.assertIn(told["notifications"], icon.NOTIFICATIONS)
        self.assertGreaterEqual(told["idle"], 0)
        self.assertLess(told["idle"], 86400 * 30)

    def test_a_request_to_end_goes_to_the_program_of_the_icon(self):
        process = self.face("waits")
        self.says(process, "{")
        process.send_signal(signal.SIGTERM)
        self.assertEqual(process.wait(PATIENCE), 3)

    def test_it_ends_with_an_error_when_macos_has_it_quit(self):
        """So that launchd starts it again."""
        process = self.face("waits")
        self.says(process, "{")
        subprocess.run(["osascript", "-l", "JavaScript", "-e", (
            "ObjC.import('AppKit'); $.NSRunningApplication.runningApplicationWithProcessIdentifier"
            f"({process.pid}).terminate")], check=True, capture_output=True)
        self.assertEqual(process.wait(PATIENCE), 1)

    def test_the_program_of_the_icon_sees_the_end_of_its_face(self):
        process = self.face("waits")
        self.says(process, "{")
        process.kill()
        started = time.monotonic()
        self.says(process, "the end")
        self.assertLess(time.monotonic() - started, 5)


if __name__ == "__main__":
    unittest.main()
