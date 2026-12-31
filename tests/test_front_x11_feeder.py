"""The feeder of an X display with its judge: what it writes while a window of the list is there,
and afterward.

The windows are those of an X server that draws nothing (`x_stand_in`). A small program stands in
for the one that grabs the display, and a file says whether the window is in its pictures.
"""

import contextlib
import io
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos import files
from jobos.client.recorder import front, front_x11, linux, shared
from tests import x_stand_in
from tests.test_front_windows_feeder import GRABS, until
from tests.test_recorder_windows import grabbing

SIZE = 64 * 48 * 4
WITHOUT, WITH, PLAIN = bytes([20]) * SIZE, bytes([200]) * SIZE, front.plain(64, 48, bgr0=True)
MINIMIZED = {"_NET_WM_STATE": ("_NET_WM_STATE_HIDDEN",)}


class Encoder:
    """What reads the feeder's pictures. It is gone once the test is."""

    def __init__(self):
        self.pictures, self.over = [], False

    def write(self, data):
        if len(data) == len(PLAIN):
            self.pictures.append(bytes(data))
        if self.over:
            raise BrokenPipeError

    def flush(self):
        pass


@unittest.skipUnless(sys.platform == "linux", "the feeder of an X display is for Linux")
@x_stand_in.needs_xcb
class Case(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.front = self.root / "state" / "front"
        self.shown, self.starts = self.root / "shown", self.root / "starts"
        self.server = x_stand_in.Server(64, 48)
        self.addCleanup(self.server.close)
        self.vault = self.server.add("vault", "Vault", box=(0, 0, 40, 30))
        self.server.manage(self.vault)
        self.minimize()
        self.enterContext(mock.patch.dict(os.environ, {"DISPLAY": self.server.name}))
        # A test that this computer held up for a while is not a computer that slept.
        self.enterContext(mock.patch.object(shared, "SLEPT_SECONDS", 3600.0))
        self.enterContext(mock.patch.object(shared, "REPEAT_SECONDS", 0.2))
        # What the feeder says is the name of its process, which is that of the tests here.
        self.told = []
        self.enterContext(mock.patch.object(shared, "tell", self.told.append))
        self.list("vault")

    def list(self, *apps):
        files.write_json(self.front / "list.json", {"apps": apps, "titles": []})

    def said(self):
        return shared.read(self.front / "now.json")

    def minimize(self):
        window = self.server.windows[self.vault]
        window.drawn, window.holds = False, {**window.holds, **MINIMIZED}
        self.shown.unlink(missing_ok=True)

    def restore(self):
        window = self.server.windows[self.vault]
        window.drawn, window.holds = True, {**window.holds, "_NET_WM_STATE": ()}
        self.shown.touch()

    def screen(self, pipe=None):
        """Run the feeder until it ends. Returns its exit code."""
        with mock.patch.object(linux, "grab_command", return_value=grabbing(
                f"\n    SIZE = {SIZE}{GRABS}", self.shown, self.starts)), \
                mock.patch.object(linux.sys, "stdout", mock.Mock(buffer=pipe)), \
                contextlib.redirect_stderr(io.StringIO()):
            return linux.screen(str(self.front), "ffmpeg", "bgr0", "10")


class Judged(Case):
    def test_the_feeder_judges_by_the_windows_of_the_display_and_ends_its_judge(self):
        self.server.size = (1367, 769)
        for ends in (None, KeyboardInterrupt):
            with mock.patch.object(shared, "feed_screen", return_value=0,
                                   side_effect=ends) as feeds, \
                    contextlib.suppress(KeyboardInterrupt):
                self.assertEqual(self.screen(), 0)
            given = feeds.call_args
            judge = given.kwargs["judge"]
            self.assertIsInstance(judge.look.__self__, front_x11.Display)
            self.assertEqual((judge.look.__func__, judge.screens, judge.directory, judge.clock,
                              judge.gone_seconds),
                             (front_x11.Display.look, [(0, 0, 1367, 769)], self.front, linux.awake,
                              front_x11.GONE_SECONDS))
            self.assertEqual((judge.idle.__func__, judge.idle.__self__),
                             (front_x11.Display.idle, judge.look.__self__))
            self.assertIsNone(given.kwargs["until"])
            # As large as the pictures that are read from the grabbing program.
            self.assertEqual(given.kwargs["plain"], front.plain(1366, 768, bgr0=True))
            self.assertEqual(len(given.kwargs["plain"]), given.args[1])
            self.assertEqual([thread.is_alive() for thread in judge.threads], [False, False])
            with self.assertRaises(OSError):
                judge.look()        # its connection to the X server is closed

    def test_at_a_lock_the_encoder_does_not_wait_for_the_files(self):
        """At any other end it closes its film once the exit code is there, by which the recorder
        goes then."""
        close = front.Judge.close
        for code in (0, shared.NO_PICTURE, shared.LOCKED):
            done = []

            def files_are_written(judge):
                close(judge)
                done.append("files")
            with self.subTest(code=code), \
                    mock.patch.object(shared, "feed_screen", return_value=code), \
                    mock.patch.object(front.Judge, "close", files_are_written), \
                    mock.patch.object(linux, "let_go_of_the_pipe", lambda: done.append("pipe")):
                self.assertEqual(self.screen(), code)
                self.assertEqual(done, ["pipe", "files"] if code == shared.LOCKED else ["files"])

    def test_a_lock_is_said_also_while_the_last_files_are_written(self):
        """The film is over for another reason by then. The exit code says the same."""
        close = front.Judge.close

        def files_are_written(judge):
            close(judge)
            self.assertEqual(self.told, [0])
            self.server.add("light-locker", "Light-locker", popup=True)
            self.assertTrue(until(lambda: len(self.told) > 1))
        with mock.patch.object(shared, "feed_screen", return_value=0), \
                mock.patch.object(front.Judge, "close", files_are_written):
            self.assertEqual(self.screen(), shared.LOCKED)
        self.assertEqual(self.told, [0, shared.LOCKED])

    def test_a_feeder_that_begins_in_front_of_a_lock_does_nothing_else(self):
        self.server.add("light-locker", "Light-locker", popup=True)
        with mock.patch.object(shared, "feed_screen") as feeds, \
                mock.patch.object(front, "Judge") as judges:
            self.assertEqual(self.screen(), shared.LOCKED)
        self.assertEqual((feeds.called, judges.called, self.told), (False, False, [shared.LOCKED]))
        self.assertEqual([one.name for one in self.front.iterdir()], ["list.json"])
        self.assertTrue(self.server.left())

    def test_the_feeder_knows_when_its_film_is_over(self):
        with mock.patch.dict(os.environ, {shared.FILM_ENDS: "1009.0"}), \
                mock.patch.object(shared, "feed_screen", return_value=0) as feeds:
            self.assertEqual(self.screen(), 0)
        self.assertEqual(feeds.call_args.kwargs["until"], 1009)


class Film(Case):
    def feed(self):
        encoder = Encoder()
        feeder = threading.Thread(target=self.screen, args=(encoder,))

        def end():
            encoder.over = True
            feeder.join(60)
        self.addCleanup(end)
        feeder.start()
        return encoder.pictures

    def test_a_window_of_the_list_is_in_no_picture_and_the_film_goes_on_after_it(self):
        pictures = self.feed()
        self.assertTrue(until(lambda: len(pictures) > 2))
        self.assertEqual(self.starts.read_text(), "x")
        for number in (2, 3):
            self.restore()
            begun = len(pictures)
            self.assertTrue(until(lambda: PLAIN in pictures[begun:]))
            self.assertTrue(until(lambda: self.said().get("left_out") == ["Vault"]))
            time.sleep(0.4)
            self.minimize()
            gone = len(pictures)
            self.assertTrue(until(lambda: WITHOUT in pictures[gone:]))
            self.assertTrue(until(lambda: self.said().get("left_out") == []))
            self.assertEqual(self.starts.read_text(), "x" * number)
        self.assertEqual(set(pictures), {WITHOUT, PLAIN})

    def test_a_minimized_window_is_left_out_while_the_desktop_shows_it_in_small(self):
        pictures = self.feed()
        self.assertTrue(until(lambda: len(pictures) > 2))
        switcher = self.server.add("xfwm4", "Xfwm4", popup=True, box=(10, 10, 20, 20))
        self.shown.touch()
        self.assertTrue(until(lambda: PLAIN in pictures))
        time.sleep(0.4)
        self.shown.unlink()
        del self.server.windows[switcher]
        gone = len(pictures)
        self.assertTrue(until(lambda: WITHOUT in pictures[gone:]))
        self.assertEqual(set(pictures), {WITHOUT, PLAIN})

    def test_a_view_that_came_and_went_between_two_looks_is_in_no_picture(self):
        """As with a short Alt+Tab on Xfce. The pictures of it arrive once it has gone."""
        pictures = self.feed()
        self.assertTrue(until(lambda: len(pictures) > 2))
        for _ in range(3):
            begun = len(pictures)
            self.server.end(self.server.add("xfwm4", "Xfwm4", popup=True))
            self.shown.touch()
            time.sleep(0.05)
            self.shown.unlink()
            self.assertTrue(until(lambda: PLAIN in pictures[begun:]))
            gone = len(pictures)
            self.assertTrue(until(lambda: WITHOUT in pictures[gone:]))
        self.assertEqual(set(pictures), {WITHOUT, PLAIN})

    def test_with_an_empty_list_the_window_is_on_the_film(self):
        self.list()
        self.restore()
        pictures = self.feed()
        self.assertTrue(until(lambda: len(pictures) > 2))
        self.assertEqual((set(pictures), self.starts.read_text()), ({WITH}, "x"))

    def test_the_desktop_of_a_file_manager_on_the_list_is_on_the_film_and_its_files_are_not(self):
        self.list("caja")
        desktop = self.server.add("desktop_window", "Caja", box=(0, 0, 64, 48), holds={
            "_NET_WM_WINDOW_TYPE": ("_NET_WM_WINDOW_TYPE_DESKTOP",)})
        files = self.server.add("caja", "Caja", box=(5, 5, 20, 20), drawn=False, holds=MINIMIZED)
        self.server.holds["_NET_CLIENT_LIST_STACKING"] = desktop, files
        pictures = self.feed()
        self.assertTrue(until(lambda: len(pictures) > 5))
        self.assertEqual((set(pictures), self.said()["left_out"]), ({WITHOUT}, []))
        self.server.windows[files].drawn, self.server.windows[files].holds = True, {
            "WM_CLASS": "caja\0Caja\0"}
        self.assertTrue(until(lambda: PLAIN in pictures))
        self.assertTrue(until(lambda: self.said()["left_out"] == ["Caja"]))

    def test_without_a_list_every_picture_is_plain(self):
        (self.front / "list.json").unlink()
        pictures = self.feed()
        self.assertTrue(until(lambda: len(pictures) > 5))
        self.assertEqual(set(pictures), {PLAIN})


if __name__ == "__main__":
    unittest.main()
