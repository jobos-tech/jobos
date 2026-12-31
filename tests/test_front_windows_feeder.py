"""The screen feeder of Windows with its judge: where it finds the list, what it writes while a
window of the list is there and afterward, and what a feeder that was ended leaves behind.

A small program stands in for the one that grabs the screen, and a file for the window.
"""

import contextlib
import io
import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos import files, paths
from jobos.client import leave_out
from jobos.client.recorder import front, front_windows, shared, supervisor
from jobos.client.recorder import windows as W
from tests import test_recorder_supervisor as recorders
from tests import test_recorder_windows as theirs

VAULT = front.Window("Vault.exe", "Vault", "", (0, 0, 40, 30), True, True)
GRABS = """
    # Each picture is white while the window is there and black otherwise, and is handed over late.
    # One letter stands in the second file for each start of this program.
    with open(sys.argv[2], "a") as starts:
        starts.write("x")
    pictures = []
    while True:
        pictures.append(bytes([200 if os.path.exists(sys.argv[1]) else 20]) * SIZE)
        if len(pictures) > 10:
            out.write(pictures.pop(0))
            out.flush()
        time.sleep(0.02)
"""
WITHOUT, WITH, PLAIN = theirs.picture(20), theirs.picture(200), front.plain(64, 48)


def until(true, seconds=60):
    """Wait for `true()`, for as long as a slow computer may take."""
    for _ in range(int(seconds / 0.02)):
        if true():
            return True
        time.sleep(0.02)
    return False


class Command(theirs.WithCapture):
    def test_the_feeder_is_told_the_directory_in_which_the_list_lies(self):
        command = self.capture.feeder_command("video")
        self.assertEqual(command[command.index("screen") + 1],
                         os.path.join(self.cfg["state_dir"], "front"))
        self.assertNotIn("front", " ".join(self.capture.feeder_command("audio")))


class Case(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.front = self.root / "state" / "front"
        self.front.mkdir(parents=True)
        self.shown, self.starts = self.root / "shown", self.root / "starts"
        self.list("vault.exe")
        self.enterContext(mock.patch.object(
            front_windows, "look", lambda: [VAULT] if self.shown.exists() else []))
        # A test that this computer held up for a while is not a computer that slept.
        self.enterContext(mock.patch.object(shared, "SLEPT_SECONDS", 3600.0))
        self.enterContext(mock.patch.object(W, "running", time.monotonic))
        self.enterContext(mock.patch.object(W, "session_state", lambda: (True, False)))

    def list(self, *apps):
        files.write_json(self.front / "list.json", {"apps": apps, "titles": []})

    def said(self):
        return shared.read(self.front / "now.json")

    def main(self, pipe=None, size=("64", "48")):
        """Run the feeder until it ends. Returns its exit code."""
        with mock.patch.object(W, "own_job"), mock.patch.object(W, "in_turns"), \
                mock.patch.object(W, "display_mode", return_value=(64, 48, 0)), \
                mock.patch.object(W, "grab_command", return_value=theirs.grabbing(
                    GRABS, self.shown, self.starts)), \
                mock.patch.object(W.sys, "stdout", mock.Mock(buffer=pipe)), \
                contextlib.redirect_stderr(io.StringIO()):
            return W.main(["screen", str(self.front), "ffmpeg.exe", *size, "0", "15", "gdigrab"])


class Judged(Case):
    def test_the_feeder_judges_by_the_windows_of_windows_and_ends_its_judge(self):
        for ends in (None, KeyboardInterrupt):
            with mock.patch.object(W, "feed_screen", return_value=0, side_effect=ends) as feeds:
                self.assertEqual(self.main(size=("1081", "1921")), 0)
            given = feeds.call_args
            judge = given.kwargs["judge"]
            self.assertEqual((judge.look, judge.screens, judge.directory, judge.gone_seconds,
                              judge.idle),
                             (front_windows.look, [(0, 0, 1081, 1921)], self.front,
                              front_windows.GONE_SECONDS, front_windows.idle))
            # As large as the pictures that are read from the grabbing program.
            self.assertEqual(given.kwargs["plain"], front.plain(1080, 1920))
            self.assertEqual(len(given.kwargs["plain"]), given.args[1])
            self.assertEqual([thread.is_alive() for thread in judge.threads], [False, False])


class Told(Case):
    def test_a_person_is_promised_what_the_judge_does(self):
        """The word of the module, by which every sentence goes, is the one that the judge writes
        beside the names of what it leaves out."""
        with mock.patch.object(W, "feed_screen", return_value=0) as feeds:
            self.main()
        self.assertEqual(W.Capture.leaves_out({}), "plain")
        self.assertEqual(feeds.call_args.kwargs["judge"].told()["how"], "plain")

    def test_the_commands_the_setup_and_the_icon_say_it_on_windows(self):
        dirs = paths.Dirs(*(self.root / name for name in ("config", "data", "state")))
        with mock.patch.object(leave_out, "SYSTEM", "windows"), \
                mock.patch.object(supervisor, "capture_module", return_value=W):
            self.assertEqual(leave_out.asked(dirs), ("plain", [
                front.PROMISE["picture"], front.PROMISE["sound"], front.PROMISE["window"]]))


class Encoder:
    """What reads the feeder's stream, for the pictures in it. It is gone once the test is."""

    def __init__(self):
        self.pictures, self.over = [], False

    def write(self, data):
        if len(data) == len(PLAIN):
            self.pictures.append(bytes(data))
        if self.over:
            raise BrokenPipeError

    def flush(self):
        pass


class Film(Case):
    def feed(self):
        encoder = Encoder()
        feeder = threading.Thread(target=self.main, args=(encoder,))

        def end():
            encoder.over = True
            feeder.join(60)
        self.addCleanup(end)
        feeder.start()
        return encoder.pictures

    def test_a_window_of_the_list_is_in_no_picture_and_the_film_goes_on_after_it(self):
        pictures = self.feed()
        self.assertTrue(until(lambda: len(pictures) > 5))
        self.assertEqual(self.starts.read_text(), "x")
        for number in (2, 3):
            self.shown.touch()
            begun = len(pictures)
            self.assertTrue(until(lambda: PLAIN in pictures[begun:]))
            self.assertTrue(until(lambda: self.said().get("left_out") == ["Vault"]))
            time.sleep(0.4)
            self.shown.unlink()
            gone = len(pictures)
            self.assertTrue(until(lambda: WITHOUT in pictures[gone:]))
            self.assertTrue(until(lambda: self.said().get("left_out") == []))
            self.assertEqual(self.starts.read_text(), "x" * number)
        self.assertEqual(set(pictures), {WITHOUT, PLAIN})

    def test_with_an_empty_list_the_window_is_on_the_film(self):
        self.list()
        self.shown.touch()
        pictures = self.feed()
        self.assertTrue(until(lambda: len(pictures) > 5))
        self.assertEqual((set(pictures), self.starts.read_text()), ({WITH}, "x"))

    def test_without_a_list_every_picture_is_plain(self):
        (self.front / "list.json").unlink()
        pictures = self.feed()
        with mock.patch.object(shared, "REPEAT_SECONDS", 0.05):
            self.assertTrue(until(lambda: len(pictures) > 5))
        self.assertEqual(set(pictures), {PLAIN})


class Leftovers(recorders.Case):
    """Windows ends a feeder without a warning, also in the middle of a write."""

    def test_a_start_of_the_recorder_removes_what_a_feeder_has_left_of_such_a_file(self):
        directory = Path(self.cfg["state_dir"], "front")
        directory.mkdir(parents=True)
        kept = ("now.json", "list.json", "now.json.tmp", "icon.json.k0r_qnid.tmp")
        for name in (*kept, "now.json.k0r_qnid.tmp", "now.json.00000000.tmp"):
            (directory / name).write_text(json.dumps({}), encoding="utf-8")
        self.new_ring()
        self.assertEqual(sorted(os.listdir(directory)), sorted(kept))


if __name__ == "__main__":
    unittest.main()
