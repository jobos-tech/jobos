"""The choice between every screen and the main one on X11, and what the recorder says of them.
The X server is `x_stand_in`, which draws nothing."""

import contextlib
import io
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from jobos.client.recorder import front, front_x11, linux, screens, shared
from tests import test_recorder_x11 as recorders
from tests import x_stand_in

LEFT, RIGHT = (0, 0, 640, 480), (640, 100, 481, 381)
BOTH = [(LEFT, False), (RIGHT, True)]


class Case(unittest.TestCase):
    def setUp(self):
        self.server = x_stand_in.Server(1121, 481)
        self.addCleanup(self.server.close)
        self.server.monitors = BOTH
        self.enterContext(mock.patch.dict(os.environ, {
            "DISPLAY": self.server.name, "DBUS_SESSION_BUS_ADDRESS": "unix:path=/nowhere"}))
        self.enterContext(mock.patch.object(
            linux, "display_environment", lambda: {"DISPLAY": self.server.name}))
        self.enterContext(mock.patch.object(linux, "local_session", lambda: ("2", "x11", False)))


@x_stand_in.needs_xcb
class WhatTheServerNames(Case):
    def there(self):
        return [(one.box, one.size, one.main) for one in linux.Capture.every_screen({})]

    def test_each_screen_has_its_part_of_the_display(self):
        self.assertEqual(self.there(), [(LEFT, (640, 480), False), (RIGHT, (481, 381), True)])

    def test_two_that_show_the_same_are_one(self):
        for main in (0, 1, 2):
            self.server.monitors = [(LEFT, main == 0), (LEFT, main == 1), (RIGHT, main == 2)]
            self.assertEqual(self.there(), [(LEFT, (640, 480), main < 2),
                                            (RIGHT, (481, 381), main == 2)])

    def test_a_server_that_does_not_tell_them_has_nothing_to_choose(self):
        for silent in (None, []):
            self.server.monitors = silent
            with self.assertRaisesRegex(screens.Unknown, "^The whole X display is recorded"):
                self.there()

    def test_without_a_server_there_is_a_sentence(self):
        with x_stand_in.nobody() as nowhere, \
                mock.patch.object(linux, "display_environment", lambda: {"DISPLAY": nowhere}), \
                self.assertRaisesRegex(OSError, "^The X server did not tell its screens: the X "
                                                f"display {nowhere} does not answer$"):
            self.there()

    def test_the_part_that_is_recorded(self):
        display = front_x11.Display()
        self.addCleanup(display.close)
        whole = (0, 0, 1121, 481)
        self.assertEqual(linux.recorded_part(display, "all"), whole)
        self.assertNotIn(x_stand_in.SCREENS, self.server.asked, "nothing more is asked than ever")
        self.assertEqual(linux.recorded_part(display, "main"), RIGHT)
        self.server.monitors = [(LEFT, False), (RIGHT, False)]
        self.assertEqual(linux.recorded_part(display, "main"), LEFT, "none is the main one")
        self.server.monitors = None
        self.assertEqual(linux.recorded_part(display, "main"), whole)

    def test_a_command_looks_at_the_part_that_is_recorded(self):
        with mock.patch.object(linux.files, "read_json", side_effect=OSError):
            self.assertEqual(linux.look({"state_dir": ""})[1], [(0, 0, 1121, 481)])
            self.assertEqual(linux.look({"state_dir": "", "screens": "main"})[1], [RIGHT])


@unittest.skipUnless(sys.platform == "linux", "the feeder of an X display is for Linux")
@x_stand_in.needs_xcb
class Feeder(Case):
    def setUp(self):
        super().setUp()
        self.front = Path(self.enterContext(recorders.tempfile.TemporaryDirectory()), "front")
        self.front.mkdir()
        # What the feeder says is the name of its process, which is that of the tests here.
        self.told = []
        self.enterContext(mock.patch.object(shared, "tell", self.told.append))

    def feeds(self, *more, meanwhile=lambda: None):
        """What `feed_screen` is given, and whether it is still the same screen after that."""
        found = []

        def feed_screen(command, size, out, **options):
            meanwhile()
            found.append((command, size, options, options["same_screen"]()))
            return 0
        with mock.patch.object(shared, "feed_screen", feed_screen), \
                mock.patch.object(linux.sys, "stdout", mock.Mock()), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(linux.screen(str(self.front), "ffmpeg", "bgr0", "10", *more), 0)
        return found[0]

    def test_the_whole_display_is_grabbed_as_ever(self):
        command, size, options, same = self.feeds()
        self.assertEqual(command, linux.grab_command("ffmpeg", "bgr0", 1121, 481, "10"))
        self.assertNotIn("-grab_x", command)
        self.assertEqual((size, same), (1120 * 480 * 4, True))
        self.assertEqual(options["judge"].screens, [(0, 0, 1121, 481)])

    def test_the_main_screen_alone_is_cut_from_it(self):
        command, size, options, same = self.feeds("main")
        at = command.index("-video_size")
        self.assertEqual(command[at - 4:at + 2],
                         ["-grab_x", "640", "-grab_y", "100", "-video_size", "480x380"])
        self.assertEqual([word for word in command if word not in command[at - 4:at + 2]],
                         [word for word in linux.grab_command("ffmpeg", "bgr0", 481, 381, "10")
                          if word not in ("-video_size", "480x380")])
        self.assertEqual((size, same), (480 * 380 * 4, True))
        self.assertEqual(options["judge"].screens, [RIGHT])
        self.assertEqual(options["plain"], front.plain(480, 380, bgr0=True))

    def test_with_one_screen_the_program_is_the_same_whatever_is_chosen(self):
        self.server.monitors = [((0, 0, 1121, 481), True)]
        self.assertEqual(self.feeds("main")[0], self.feeds()[0])

    def test_a_display_that_loses_its_last_row_ends_the_feeder(self):
        """The program that grabs would go on: it never read that row, and no picture has it."""
        def shorter():
            self.server.size = 1121, 480
        self.assertIs(self.feeds(meanwhile=shorter)[3], False)

    def test_the_feeder_is_told_when_the_display_is_locked(self):
        """And the recorder is told at the same moment."""
        said = []

        def feed_screen(_command, _size, _out, ended, **_options):
            said.append(ended())
            self.assertEqual(self.told, [0])
            self.server.add("light-locker", "Light-locker", popup=True)
            said.append(ended())
            self.assertEqual(set(self.told), {0, shared.LOCKED})
            self.server.close()
            said.append(ended())        # `same_screen` ends the feeder then
            return shared.LOCKED
        with mock.patch.object(shared, "feed_screen", feed_screen), \
                mock.patch.object(linux, "let_go_of_the_pipe"), \
                mock.patch.object(linux.sys, "stdout", mock.Mock()):
            self.assertEqual(linux.screen(str(self.front), "ffmpeg", "bgr0", "10"), shared.LOCKED)
        self.assertEqual(said, [0, shared.LOCKED, 0])

    def test_another_main_screen_ends_the_feeder(self):
        def other():
            self.server.monitors = [(LEFT, True), (RIGHT, False)]
        self.assertIs(self.feeds("main", meanwhile=other)[3], False)
        self.server.monitors = BOTH
        self.assertIs(self.feeds(meanwhile=other)[3], True, "the whole display is the same")

    def test_it_notes_what_there_is_to_say_of_them(self):
        def noted():
            return json.loads((self.front / "screens.json").read_text("utf-8"))
        self.feeds()
        self.assertEqual(noted(), {"screens": {
            "recorded": 2,
            "says": "Both of your screens are recorded, side by side in one picture."}})
        self.feeds("main")
        self.assertEqual(noted(), {"screens": {
            "recorded": 1,
            "says": "Your main screen is recorded, and the other one is in no picture."}})
        self.server.monitors = [(LEFT, True)]
        self.feeds()
        self.assertEqual(noted(), {}, "of one screen there is nothing to say")
        with mock.patch.object(linux.files, "write_json", side_effect=OSError(28, "no room")):
            self.feeds()        # a note that cannot be written is none


@recorders.linux_only
class InTheRecorder(recorders.Case):
    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(linux, "session_and_idleness",
                                            lambda _known: ("5", "x11", False, False)))
        self.video, _ = self.writers()
        self.capture = self.video.capture
        self.enterContext(mock.patch.object(self.capture, "_follow_devices"))

    def words(self):
        """What the feeder is started with behind the program of the module, after a pass."""
        self.assertEqual(self.capture.signal(lambda cfg: cfg["display"]), ":7")
        command = self.capture.feeder_command()
        return command[command.index("screen") + 1:]

    def test_the_choice_reaches_the_feeder(self):
        every = self.words()
        self.assertEqual(every[1:], ["ffmpeg" if not recorders.FFMPEG else recorders.FFMPEG,
                                     "bgr0", "10"], "as ever")
        self.cfg["screens"] = "main"
        self.assertEqual(self.words(), [*every, "main"])

    @x_stand_in.needs_xcb
    def test_the_test_of_the_encoder_is_told_the_size_of_what_is_recorded(self):
        """By a program that is asked in the session of the recorder, as the feeder is."""
        server = x_stand_in.Server(1121, 481)
        self.addCleanup(server.close)
        server.monitors = BOTH
        self.capture.env = {"DISPLAY": server.name}
        self.assertEqual(self.capture.x11_size(), "1121x481")
        self.cfg["screens"] = "main"
        self.assertEqual(self.capture.x11_size(), "481x381")
        with x_stand_in.nobody() as nowhere:
            self.capture.env = {"DISPLAY": nowhere}
            self.assertEqual(self.capture.x11_size(), "")

    def test_a_display_that_does_not_say_its_size_in_time_has_none(self):
        with mock.patch.object(linux.subprocess, "run",
                               side_effect=subprocess.TimeoutExpired("size", 5)) as run:
            self.assertEqual(self.capture.x11_size(), "")
        self.assertEqual(run.call_args.kwargs["timeout"], 5)

    def test_another_choice_ends_the_feeder_that_runs(self):
        self.words()
        with mock.patch.object(self.video, "stop") as stop:
            for wanted in ("main", "all"):
                self.cfg["screens"] = wanted
                self.words()
            self.video.feeder = mock.Mock(**{"poll.return_value": None})
            self.words()
            stop.assert_not_called()
            self.cfg["screens"] = "main"
            self.words()
            stop.assert_called_once_with("other screens are to be recorded")
            self.words()
            stop.assert_called_once()
        self.video.feeder = None

    def test_the_report_has_what_the_feeder_noted(self):
        self.words()
        self.assertNotIn("screens", self.capture.report([]))
        self.capture.front.mkdir(parents=True, exist_ok=True)
        noted = {"screens": {"recorded": 2, "says": "Both."}}
        (self.capture.front / "screens.json").write_text(json.dumps(noted), "utf-8")
        self.assertEqual(self.capture.report([])["screens"], noted["screens"])
        self.capture.session = ("5", "wayland")
        self.assertNotIn("screens", self.capture.report([]), "it is of another session")


if __name__ == "__main__":
    unittest.main()
