"""Several screens on Windows, as far as another system can run it: what Windows answers is
replaced, and ffmpeg gets a made picture in the place of a desktop. No screen is read."""

import ctypes
import os
import shutil
import subprocess
import unittest
from unittest import mock

from jobos.client.recorder import front, screens, shared
from jobos.client.recorder import windows as W
from tests import test_recorder_windows as recorders

FFMPEG = shutil.which("ffmpeg")
ENCODES = W.Capture.encodes


def monitor(name, box, main=False, turn=0):
    return W.Monitor(rf"\\.\DISPLAY{name}", box, main, turn)


FULL_HD = monitor(1, (0, 0, 1920, 1080), main=True)
ON_THE_RIGHT = monitor(2, (1920, 0, 1920, 1080))
ON_THE_LEFT = monitor(3, (-1280, -200, 1280, 1024))


class Display:
    """Stands in for `function` where Windows is asked for the screens. `devices` has the name of
    each display device, its flags, and the place, the size and the quarter turns of its screen."""

    def __init__(self, *devices):
        self.devices = devices

    def __call__(self, library, name, result, *arguments):
        return getattr(self, name)

    def EnumDisplayDevicesW(self, device, number, out, flags):
        assert (device, flags) == (None, 0)
        room = out._obj
        assert int.from_bytes(bytes(room[:4]), "little") == ctypes.sizeof(room) == 840
        if number >= len(self.devices):
            room[324:328] = b"\x05\0\0\0"      # what a call that fails leaves behind is no answer
            return 0
        name, state, _ = self.devices[number]
        said = name.encode("utf-16-le")
        room[4:4 + len(said)] = said
        room[324:328] = state.to_bytes(4, "little")
        return 1

    def EnumDisplaySettingsW(self, name, which, out):
        assert which == 0xFFFFFFFF
        found = [place for called, state, place in self.devices
                 if (called == name if name else state & 0x4)]
        if not found or found[0] is None:
            return 0
        room, (left, top, width, height, turn) = out._obj, found[0]
        for at, value in ((76, left), (80, top), (84, turn), (172, width), (176, height)):
            room[at:at + 4] = value.to_bytes(4, "little", signed=True)
        return 1


class WhatWindowsNames(unittest.TestCase):
    def named(self, *devices):
        with mock.patch.object(W, "function", Display(*devices)):
            return W.monitors()

    def test_the_main_one_is_first_and_each_has_its_place(self):
        self.assertEqual(
            self.named((r"\\.\DISPLAY3", 0x1, (-1280, -200, 1280, 1024, 0)),
                       (r"\\.\DISPLAY1", 0x5, (0, 0, 1920, 1080, 0)),
                       (r"\\.\DISPLAY4", 0x1, (1920, -300, 1080, 1920, 3))),
            [FULL_HD, ON_THE_LEFT, monitor(4, (1920, -300, 1080, 1920), turn=3)])

    def test_a_device_without_a_part_of_the_desktop_is_no_screen(self):
        self.assertEqual(
            self.named((r"\\.\DISPLAY1", 0x5, (0, 0, 1920, 1080, 0)),
                       (r"\\.\DISPLAY2", 0x0, (1920, 0, 800, 600, 0)),      # an unused output
                       (r"\\.\DISPLAY5", 0x1, None)),                       # it went a moment ago
            [FULL_HD])

    def test_without_a_main_screen_there_is_none(self):
        self.assertEqual(self.named(), [])
        self.assertEqual(self.named((r"\\.\DISPLAY1", 0x5, None),
                                    (r"\\.\DISPLAY2", 0x1, (0, 0, 800, 600, 0))), [])

    def test_a_windows_that_names_devices_without_an_end_is_asked_for_so_many(self):
        with mock.patch.object(W, "function", recorders.System()), \
                mock.patch.object(W, "display_mode", return_value=(800, 600, 0)):
            self.assertEqual([one.box for one in W.monitors()], [(0, 0, 800, 600)])

    def test_the_commands_get_them_or_a_sentence(self):
        with mock.patch.object(W, "monitors", return_value=[FULL_HD, ON_THE_RIGHT]):
            self.assertEqual(W.Capture.every_screen({}), [FULL_HD, ON_THE_RIGHT])
        with mock.patch.object(W, "monitors", return_value=[]), \
                self.assertRaisesRegex(OSError, "names no screen that could be recorded$"):
            W.Capture.every_screen({})

    def test_the_windows_are_judged_on_the_recorded_screens(self):
        from jobos.client.recorder import front_windows
        with mock.patch.object(W, "monitors", return_value=[FULL_HD, ON_THE_LEFT]), \
                mock.patch.object(front_windows, "look", return_value=[]):
            self.assertEqual(W.look({}), ([], [FULL_HD.box, ON_THE_LEFT.box]))
            self.assertEqual(W.look({"screens": "main"}), ([], [FULL_HD.box]))


class Recording(recorders.WithCapture):
    def setUp(self):
        super().setUp()
        self.there = [FULL_HD, ON_THE_RIGHT]
        self.enterContext(mock.patch.object(W, "monitors", lambda: list(self.there)))
        self.clock = 1000.0
        self.enterContext(mock.patch.object(W.time, "time", lambda: self.clock))

    def feeder(self):
        """What the picture's feeder was started with, from its first word on."""
        return self.video.command[self.video.command.index("jobos.client.recorder.windows") + 1:]

    BOTH = ["0,0,1920,1080,0", "1920,0,1920,1080,0"]

    def reads(self, *words):
        return ["screens", os.path.join(self.cfg["state_dir"], "front"), "ffmpeg.exe", "15",
                "gdigrab", *words]

    ALONE = ["1920", "1080", "0", "15"]

    def alone(self):
        """Whether the main screen is recorded alone, by the command line of ever."""
        return self.feeder()[0] == "screen" and self.feeder()[3:7] == self.ALONE

    def test_two_screens_have_one_feeder(self):
        report = self.tick()
        self.assertEqual(self.feeder(), self.reads(*self.BOTH, "first"))
        self.assertEqual((report["gate"], report["grabber"], report["error"]),
                         ("recording", "gdigrab", ""))
        self.assertEqual(self.capture.signal(None), "3840x1080")
        self.assertEqual(self.audio.command[-1], "sound")

    def test_the_main_one_alone_is_read_as_on_a_computer_with_one(self):
        self.cfg["screens"] = "main"
        self.assertEqual(self.tick()["grabber"], "ddagrab")
        self.assertTrue(self.alone())
        self.assertEqual(self.capture.signal(None), "1920x1080")

    def test_a_choice_counts_with_the_pass_that_reads_it(self):
        self.tick()
        before, sound = self.video.proc, self.audio.proc
        self.tick()
        self.assertIs(self.video.proc, before, "nothing has changed")
        self.cfg["screens"] = "main"
        self.tick()
        self.assertTrue(self.alone())
        self.assertIsNot(self.video.proc, before)
        self.assertIs(self.audio.proc, sound, "the sound goes on")
        self.cfg["screens"] = "all"
        self.tick()
        self.assertEqual(self.feeder()[5:7], self.BOTH)

    def test_a_screen_that_comes_or_goes_begins_a_new_file(self):
        self.there = [FULL_HD]
        self.tick()
        self.assertTrue(self.alone())
        for there, words in (([FULL_HD, ON_THE_RIGHT], self.BOTH),
                             ([FULL_HD, ON_THE_LEFT], [self.BOTH[0], "-1280,-200,1280,1024,0"]),
                             ([FULL_HD, monitor(3, (0, 1080, 1280, 1024), turn=2)],
                              [self.BOTH[0], "0,1080,1280,1024,2"])):
            before, self.there = self.video.proc, there
            self.tick()
            self.assertIsNot(self.video.proc, before)
            self.assertEqual(self.feeder()[5:7], words)
        self.there = [FULL_HD]
        self.tick()
        self.assertTrue(self.alone())

    def test_another_size_of_the_one_screen_is_left_to_its_feeder(self):
        """As ever: the feeder sees it within a second and ends by itself."""
        self.there = [FULL_HD]
        self.tick()
        before = self.video.proc
        self.there = [monitor(1, (0, 0, 1280, 720), main=True)]
        self.tick()
        self.assertIs(self.video.proc, before)
        self.there = [monitor(2, (0, 0, 1280, 720), main=True)]
        self.tick()
        self.assertIsNot(self.video.proc, before, "another screen has become the main one")

    def test_where_they_cannot_be_read_together_the_main_one_goes_on(self):
        self.tick()
        self.video.feeder.code = W.CANNOT_GRAB
        self.tick()
        self.assertTrue(self.alone(), "in the same pass")
        report = self.tick()
        self.assertEqual((report["gate"], report["error"], report["grabber"]),
                         ("recording", W.ALONE, "ddagrab"))
        self.there = [FULL_HD, ON_THE_LEFT]
        self.assertEqual(self.tick()["error"], "")
        self.assertEqual(self.feeder()[-1], "first", "others are tried at once")

    def test_they_are_tried_again_after_a_while(self):
        """Another desktop can have been in front, as the one of an administrator's approval."""
        self.tick()
        self.video.feeder.code = W.CANNOT_GRAB
        self.tick()
        self.clock += W.AGAIN_SECONDS - 1
        self.tick()
        self.assertTrue(self.alone())
        self.clock += 1
        self.tick()
        self.assertEqual(self.feeder(), self.reads(*self.BOTH, "first"))
        self.video.feeder.code = W.CANNOT_GRAB
        self.tick()
        self.assertTrue(self.alone())
        self.clock += W.AGAIN_SECONDS - 1
        self.tick()
        self.assertTrue(self.alone(), "the time counts from the last try")

    def test_a_feeder_of_both_that_gets_no_picture_twice_leaves_the_main_one(self):
        self.tick()
        self.assertEqual(self.feeder()[-1], "first")
        self.video.feeder.code = W.NO_PICTURE
        self.tick()
        self.assertEqual(self.feeder(), self.reads(*self.BOTH), "a later one is patient")
        self.video.feeder.code = W.NO_PICTURE
        self.tick()
        self.assertTrue(self.alone())
        self.assertEqual(self.capture.grabber, "ddagrab", "the way of one screen stays")

    def test_the_main_one_keeps_its_two_ways_meanwhile(self):
        self.tick()
        self.video.feeder.code = W.CANNOT_GRAB
        self.tick()
        self.video.feeder.code = W.CANNOT_GRAB
        self.assertEqual(self.tick()["grabber"], "gdigrab")
        self.assertTrue(self.alone())

    def test_an_encoder_is_tried_again_for_another_size(self):
        tried = []

        def encodes(capture, name):
            tried.append((name, capture.size()))
            return name == "h264_qsv" and capture.size()[0] <= 4096
        with mock.patch.object(W.Capture, "encodes", encodes):
            self.tick(), self.tick()
            self.assertEqual((self.video.encoder, tried),
                             ("h264_qsv", [("h264_qsv", (3840, 1080))]))
            self.there = [FULL_HD, monitor(2, (1920, 0, 2560, 1440))]
            self.tick()
            self.assertEqual((self.video.encoder, tried[1:]), ("libx264", [
                (name, (4480, 1440)) for name in W.ENCODERS if name != "libx264"]))
            self.there = [FULL_HD]
            self.tick()
            self.assertEqual(self.video.encoder, "h264_qsv")

    def test_one_that_has_failed_in_the_film_is_not_tried_again(self):
        self.tick()
        for _ in range(3):
            self.video.proc.code = 1
            self.tick()
        self.assertEqual(self.video.encoder, "libx264")
        self.there = [FULL_HD]
        self.tick()
        self.assertEqual(self.video.encoder, "libx264")

    def test_an_encoder_is_tested_at_the_size_that_is_recorded(self):
        self.there = [FULL_HD, monitor(2, (1920, 0, 1367, 901))]
        self.tick()
        with mock.patch.object(W.subprocess, "run") as run:
            ENCODES(self.capture, "h264_qsv")
        self.assertIn("testsrc2=size=3286x1080:rate=15", run.call_args.args[0])


class Feeder(unittest.TestCase):
    WORDS = "screens", "front", "ffmpeg.exe", "15", "gdigrab"

    def run_main(self, *argv):
        with mock.patch.object(W, "own_job"), mock.patch.object(front, "Judge") as judge, \
                mock.patch.object(W, "feed_screen", return_value=0) as fed, \
                mock.patch.object(W.sys, "stdout", mock.Mock()), \
                mock.patch.object(W.sys, "stderr", mock.Mock()):
            return W.main(argv), judge, fed

    def test_both_are_written_as_one_picture_and_judged_on_both(self):
        there = [FULL_HD, ON_THE_LEFT]
        code, judge, fed = self.run_main(*self.WORDS, "0,0,1920,1080,0", "-1280,-200,1280,1024,0",
                                         "first")
        self.assertEqual(code, 0)
        command, size, out, still, same_screen = fed.call_args.args
        self.assertEqual(command, W.grab_desktop("ffmpeg.exe", there, 15))
        self.assertEqual((size, still), (3200 * 1080 * 3 // 2, None))
        self.assertEqual(judge.call_args.args[1], [FULL_HD.box, ON_THE_LEFT.box])
        self.assertEqual(fed.call_args.kwargs["plain"], front.plain(3200, 1080))
        self.assertIs(fed.call_args.kwargs["strict"], True)
        head = shared.Dated(None, 3200, 1080, b"NV12", 15).head
        self.assertEqual(out.head, head)
        for now, same in ((there, True), (there[:1], False), ([FULL_HD, ON_THE_RIGHT], False),
                          ([*there, ON_THE_RIGHT], False), ([], False),
                          ([FULL_HD, ON_THE_LEFT._replace(turn=2)], False),
                          ([FULL_HD, ON_THE_LEFT._replace(name="renamed")], True)):
            with mock.patch.object(W, "monitors", return_value=now):
                self.assertIs(same_screen(), same, now)

    def test_a_later_one_is_patient(self):
        _, _, fed = self.run_main(*self.WORDS, "0,0,1920,1080,0", "1920,0,1920,1080,0")
        self.assertIs(fed.call_args.kwargs["strict"], False)

    def test_one_screen_is_judged_at_its_place(self):
        _, judge, _ = self.run_main("screen", "front", "ffmpeg.exe", "1920", "1080", "0", "15",
                                    "gdigrab")
        self.assertEqual(judge.call_args.args[1], [(0, 0, 1920, 1080)])

    def test_other_words_are_refused(self):
        good = "0,0,1920,1080,0"
        for words in ((), (good,), ("first",), (good, "first"), (good, "1920,0,1920,1080"),
                      (good, "1920,0,1920,1080,4"), (good, "x,0,1920,1080,0"),
                      (good, "1920,0,-1920,1080,0"), (good, good, "second"),
                      (good, good, "first", "first")):
            code, judge, fed = self.run_main(*self.WORDS, *words)
            self.assertEqual(code, 2, words)
            judge.assert_not_called(), fed.assert_not_called()
        self.assertEqual(self.run_main("screens", "front", "ffmpeg.exe", "x", "gdigrab", good,
                                       good)[0], 2)


class ThePicture(unittest.TestCase):
    """The filters of the GDI command, with a picture that a test makes in the place of the
    desktop."""

    def grabs(self, there, colors, once=True):
        """What the command writes of a desktop on which each screen has one color, and what is on
        none of them is white."""
        left, top = (min(one.box[side] for one in there) for side in (0, 1))
        width, height = (max(one.box[side] + one.box[side + 2] for one in there) - start
                         for side, start in ((0, left), (1, top)))
        command = W.grab_desktop(FFMPEG, there, 15, once=once)
        begins, ends = command.index("-f"), command.index("desktop") + 1
        self.assertEqual(command[begins:ends], [
            "-f", "gdigrab", "-framerate", "10", "-offset_x", str(left), "-offset_y", str(top),
            "-video_size", f"{width}x{height}", "-i", "desktop"])
        boxes = ",".join(f"drawbox={one.box[0] - left}:{one.box[1] - top}:{one.box[2]}:"
                         f"{one.box[3]}:{color}:fill" for one, color in zip(there, colors))
        made = ["-f", "lavfi", "-i", f"color=white:size={width}x{height}:rate=10,format=bgra,"
                                     f"{boxes}"]
        return subprocess.run([*command[:begins], *made, *command[ends:]], capture_output=True,
                              check=True, timeout=60).stdout

    @unittest.skipUnless(FFMPEG, "needs ffmpeg")
    def test_each_screen_is_in_its_place_and_the_rest_is_black(self):
        for there in ([monitor(1, (0, 0, 64, 36), main=True), monitor(2, (-32, -10, 32, 24))],
                      [monitor(1, (0, 0, 33, 25), main=True), monitor(2, (33, 40, 40, 51)),
                       monitor(3, (-20, 3, 20, 20))],
                      [monitor(1, (0, 0, 64, 36), main=True), monitor(2, (10, 36, 40, 20))]):
            with self.subTest([one.box for one in there]):
                (width, height), places = screens.arrange(there, W.MOST)
                found = self.grabs(there, ("red", "blue", "lime"))
                self.assertEqual(len(found), width * height * 3 // 2)
                light = [[16] * width for _ in range(height)]       # black
                # The light of red, blue and green by BT.709, from 16 to 235.
                for (x, y, wide, high), value in zip(places, (63, 32, 173)):
                    for row in range(y, y + high):
                        light[row][x:x + wide] = [value] * wide
                for row in range(height):
                    for a, b in zip(found[row * width:(row + 1) * width], light[row], strict=True):
                        self.assertAlmostEqual(a, b, delta=2)

    @unittest.skipUnless(FFMPEG, "needs ffmpeg")
    def test_a_whole_that_is_too_large_is_made_smaller(self):
        there = [monitor(1, (0, 0, 64, 36), main=True), monitor(2, (64, 0, 64, 36))]
        with mock.patch.object(W, "MOST", (64, 99)):
            found = self.grabs(there, ("red", "blue"))
        self.assertEqual(len(found), 64 * 18 * 3 // 2)
        self.assertEqual((found[5], found[40]), (63, 32))

    def test_pictures_go_on_without_an_end_unless_one_is_asked_for(self):
        there = [FULL_HD, ON_THE_RIGHT]
        self.assertNotIn("-frames:v", W.grab_desktop("ffmpeg", there, 15))
        command = W.grab_desktop("ffmpeg", there, 15, once=True)
        self.assertEqual(command[command.index("-frames:v") + 1], "1")


if __name__ == "__main__":
    unittest.main()
