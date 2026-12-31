"""How the feeders on Wayland end their GStreamer: so that it gives back the pictures it holds.

A desktop has a few buffers for all readers of its stream, and drops a picture whose buffer is still
marked as in use. A reader that is killed leaves its marks for good. The stand-in for
`gst-launch-1.0` ends as a real one does (1.26, with PipeWire 1.4): once it is interrupted, and only
where somebody takes what it is still writing. Then it notes that everything is given back.
"""

import contextlib
import os
import signal
import subprocess
import sys
import textwrap
import time
import unittest
from unittest import mock

from jobos.client import recorder
from jobos.client.recorder import gnome, linux, shared, supervisor
from tests import test_recorder_gnome, test_recorder_linux
from tests.test_front_windows_feeder import until

ENDS = """
    trap 'touch interrupted; {first}; head -c 300000 /dev/zero && echo back >> notes; exit 0' INT
    echo $$ > gstreamer
    {begins}
    while :; do sleep 0.02; done
"""
"""The one of the feeder `feed`, a shell script. A pipe holds 64 KB."""

DEAF = "trap '' INT; echo $$ > gstreamer; echo started; exec sleep 12"
"""One that does not listen, as where it waits for its source for ever. It ends by itself long after
every bound, so that a feeder that waits for it is found out."""


@test_recorder_linux.linux_only
class OfH264(test_recorder_linux.Desktop):
    """The feeder `feed`, whose GStreamer encodes."""

    def ends(self, begins="echo started", first=":"):
        self.program("gst-launch-1.0", ENDS.format(begins=begins, first=first))

    def notes(self):
        with contextlib.suppress(OSError):
            return (self.facts / "notes").read_text().split()
        return []


class Encoded(OfH264):
    """What reads GStreamer and ends it."""

    encode = test_recorder_linux.Feeder.encode

    def test_the_feeders_own_end_waits_until_everything_is_given_back(self):
        for begins, patience, code, written in (
                (":", 0.4, linux.NO_PICTURE, b""),
                ("echo started", 30, linux.NEW_FILE, b"started\n")):
            with self.subTest(begins=begins), mock.patch.object(linux, "SLEPT_SECONDS", 0.3):
                self.ends(begins)
                (self.facts / "notes").unlink(missing_ok=True)
                self.assertEqual(self.encode(patience), (code, written),
                                 "nothing of what comes after the interrupt is passed on")
                self.assertEqual((self.notes(), self.gstreamer.returncode), (["back"], 0))

    def test_so_does_one_whose_reader_has_gone(self):
        self.ends()
        gone = mock.Mock(write=mock.Mock(side_effect=BrokenPipeError))
        with self.assertRaises(BrokenPipeError):
            self.encode(30, gone)
        self.assertEqual(self.notes(), ["back"])

    def test_one_that_does_not_listen_is_killed_within_the_bound(self):
        self.program("gst-launch-1.0", DEAF)
        with mock.patch.object(linux, "GIVES_BACK_SECONDS", 0.6), \
                mock.patch.object(linux, "SLEPT_SECONDS", 0.1):
            began = time.monotonic()
            self.assertEqual(self.encode(30), (linux.NEW_FILE, b"started\n"))
            took = time.monotonic() - began
        self.assertEqual(self.gstreamer.returncode, -signal.SIGKILL)
        self.assertGreater(took, 0.6)
        self.assertLess(took, 5)

    def test_the_bound_leaves_the_recorder_time_for_the_rest(self):
        """It ends all programs of a film within five seconds, and kills what has not ended."""
        self.assertLessEqual(linux.GIVES_BACK_SECONDS, supervisor.STOP_SECONDS / 2)
        self.assertGreaterEqual(linux.GIVES_BACK_SECONDS, 1)


class Ended(OfH264):
    """The same feeder as a program, which the recorder ends by SIGTERM."""

    def setUp(self):
        super().setUp()
        self.address = self.root / "runtime" / "holder.sock"

    feeder = test_recorder_linux.FeederProgram.feeder
    fed = test_recorder_linux.FeederProgram.fed

    def begun(self):
        feeder = self.fed(b"")
        self.addCleanup(feeder.stderr.close)
        self.addCleanup(feeder.stdout.close)
        self.assertEqual(feeder.stdout.readline(), b"started\n")
        return feeder

    def test_sigterm_ends_it_as_before_and_everything_is_given_back(self):
        self.ends()
        feeder = self.begun()
        feeder.terminate()
        self.assertEqual(feeder.wait(timeout=60), -signal.SIGTERM)
        self.assertEqual(self.notes(), ["back"])
        self.assertEqual((feeder.stdout.read(), feeder.stderr.read()), (b"", b""))

    def test_a_sigterm_that_comes_while_it_ends_by_itself_changes_nothing_in_that(self):
        self.ends("echo started; sleep 0.1; echo more", first="sleep 0.7")
        feeder = self.begun()
        feeder.stdout.close()       # so it ends when it writes the next time
        self.assertTrue(until(lambda: (self.facts / "interrupted").exists()))
        feeder.terminate()
        self.assertEqual(feeder.wait(timeout=60), -signal.SIGTERM)
        self.assertEqual(self.notes(), ["back"])

    def test_the_recorder_does_not_have_to_kill_it(self):
        """Also where GStreamer does not listen. Its feeder kills it, and ends in time."""
        self.program("gst-launch-1.0", DEAF)
        feeder = self.begun()
        encoder = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"],
                                   stderr=subprocess.DEVNULL)
        supervisor.Writer._stop_pair(encoder, feeder)
        self.assertEqual(feeder.returncode, -signal.SIGTERM)
        self.assertFalse(test_recorder_linux.runs(
            int((self.facts / "gstreamer").read_text())))


INTERRUPTED = """
signal.alarm(12)        # as DEAF
def ends(*_):
    open({notes!r} + ".begun", "a").close()
    time.sleep({slow})
    # Another picture and more than a pipe holds, and all of it has to be taken.
    held = struct.pack(">2x2xHI52x", 1, 4608) + bytes([99]) * 4608 + bytes(300000)
    while held:
        held = held[os.write(1, held):]
    with open({notes!r}, "a") as notes:
        notes.write("back\\n")
    os._exit(0)
signal.signal(signal.SIGINT, {listens})
"""


@unittest.skipUnless(sys.platform == "linux", "GNOME is a desktop of Linux")
class Raw(test_recorder_gnome.Program):
    """The feeder of GNOME, whose GStreamer hands over the pictures as they are."""

    def body(self, body, listens="ends", slow="0"):
        return INTERRUPTED.format(notes=str(self.root / "notes"), listens=listens, slow=slow) \
            + textwrap.dedent(body)

    def gstreamer(self, body=test_recorder_gnome.STILL, listens="ends", words=()):
        return [sys.executable, "-B", "-c", test_recorder_gnome.HEAD + self.body(body, listens),
                *map(str, words)]

    def notes(self):
        with contextlib.suppress(OSError):
            return (self.root / "notes").read_text().split()
        return []

    def share(self):
        share = gnome.Share(os.open(os.devnull, os.O_RDONLY), linux.Stream(46), "10")
        self.addCleanup(share.close)
        self.assertTrue(until(lambda: share.count))
        return share

    def test_a_reader_that_is_closed_gives_everything_back(self):
        self.command = self.gstreamer()
        share = self.share()
        share.close()
        self.assertEqual((self.notes(), share.process.returncode), (["back"], 0))
        self.assertEqual((share.count, share.picture), (1, test_recorder_gnome.WITHOUT),
                         "what it writes after the interrupt is no picture")
        self.assertFalse(share.reader.is_alive())
        share.close()
        self.assertEqual(self.notes(), ["back"])

    def test_so_does_one_whose_stream_could_not_go_on(self):
        """Nobody looks for a picture any more, but what comes is still taken."""
        self.command = self.gstreamer("form(64, 48); picture(20); form(32, 48)\n"
                                      "while True:\n    picture(20)\n    time.sleep(0.001)\n")
        share = self.share()
        self.assertTrue(until(lambda: share.ended))
        self.assertIn("another size", share.why())
        share.close()
        self.assertEqual(self.notes(), ["back"])

    def test_one_that_does_not_listen_is_killed_within_the_bound(self):
        self.command = self.gstreamer(listens="signal.SIG_IGN")
        share = self.share()
        with mock.patch.object(linux, "GIVES_BACK_SECONDS", 0.6):
            began = time.monotonic()
            share.close()
            took = time.monotonic() - began
        self.assertEqual(share.process.returncode, -signal.SIGKILL)
        self.assertGreater(took, 0.6)
        self.assertLess(took, 5)

    def test_those_of_three_screens_end_at_the_same_time(self):
        """By which the screens were measured, and which are read after that."""
        self.command = self.gstreamer(listens="signal.SIG_IGN")
        self.streams = [linux.Stream(number, (640 * number, 0, 640, 480)) for number in range(3)]
        session = gnome.Session(self.address, "10")
        self.addCleanup(session.close)
        self.assertEqual(session.measure(), "")
        first = [*session.first]
        with mock.patch.object(linux, "GIVES_BACK_SECONDS", 1.5):
            began = time.monotonic()
            whole = session.begin()
            self.addCleanup(whole.close)
            self.assertLess(time.monotonic() - began, 3)
            read = [one.grabber for one in whole.parts]
            self.assertTrue(until(lambda: all(one.count for one in read)))
            began = time.monotonic()
            whole.close()
            self.assertLess(time.monotonic() - began, 3)
        self.assertEqual([one.process.returncode for one in first + read], 6 * [-signal.SIGKILL])

    def test_a_new_reader_begins_once_the_one_before_has_given_everything_back(self):
        """As after a window that is left out has gone."""
        self.command = self.gstreamer("""
            with open(sys.argv[2], "a") as starts:
                starts.write("x" if not os.path.exists(sys.argv[3])
                             else str(open(sys.argv[3]).read().count("back")))
            form(64, 48)
            while True:
                picture(200 if os.path.exists(sys.argv[1]) else 20)
                time.sleep(0.02)
        """, words=(self.shown, self.starts, self.root / "notes"))
        self.show()
        pictures = self.feed()
        self.assertTrue(self.comes(lambda: test_recorder_gnome.PLAIN in pictures))
        self.hide()
        self.assertTrue(self.comes(lambda: test_recorder_gnome.WITHOUT in pictures))
        self.assertEqual(self.starts.read_text()[:2], "x1")
        self.assertNotIn(test_recorder_gnome.WITH, pictures)

    def program(self, listens="ends", slow="0"):
        """The feeder as a recorder starts it."""
        tools = self.root / "bin"
        tools.mkdir()
        (tools / "gst-launch-1.0").write_text(
            f"#!{sys.executable}\n{test_recorder_gnome.HEAD}"
            f"{self.body(test_recorder_gnome.STILL, listens, slow)}")
        (tools / "gst-launch-1.0").chmod(0o755)
        os.environ["PATH"] = f"{tools}{os.pathsep}{os.environ['PATH']}"
        feeder = subprocess.Popen(
            recorder.helper("gnome", "desktop", self.address, self.front, 10), cwd=self.root,
            env=recorder.helper_environment(dict(os.environ)), stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        for step in (feeder.stdout.close, feeder.stderr.close, feeder.wait, feeder.kill):
            self.addCleanup(step)
        self.assertEqual(feeder.stdout.read(4), b"\x1a\x45\xdf\xa3")
        return feeder

    def test_sigterm_ends_it_as_before_and_everything_is_given_back(self):
        feeder = self.program()
        feeder.terminate()
        self.assertEqual(feeder.wait(timeout=60), -signal.SIGTERM)
        self.assertEqual((self.notes(), feeder.stderr.read()), (["back"], b""))

    def test_a_second_sigterm_cuts_nothing_off(self):
        """systemd sends one to every program of the recorder, which then sends its own. The last of
        three screens needs the longest here."""
        self.streams = [linux.Stream(number, (640 * number, 0, 640, 480)) for number in range(3)]
        feeder = self.program(
            slow="0.4 * int([word for word in sys.argv if word[:5] == 'path='][0][5:])")
        # The ones that measured the screens have ended before the first picture.
        (self.root / "notes").unlink()
        (self.root / "notes.begun").unlink()
        feeder.terminate()
        self.assertTrue(until((self.root / "notes.begun").exists))
        feeder.terminate()
        self.assertEqual(feeder.wait(timeout=60), -signal.SIGTERM)
        self.assertEqual((self.notes(), feeder.stderr.read()), (3 * ["back"], b""))

    def test_with_three_screens_that_do_not_listen_it_ends_within_the_time_of_the_recorder(self):
        self.streams = [linux.Stream(number, (640 * number, 0, 640, 480)) for number in range(3)]
        feeder = self.program("signal.SIG_IGN")
        began = time.monotonic()
        feeder.terminate()
        self.assertEqual(feeder.wait(timeout=60), -signal.SIGTERM)
        self.assertLess(time.monotonic() - began, supervisor.STOP_SECONDS)


if __name__ == "__main__":
    unittest.main()
