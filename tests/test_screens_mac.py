"""Several screens on a Mac, as far as another system can run it: what macOS and the helper
application answer is replaced. How the application puts the pictures together and judges them is in
`tests/test_leave_out_mac.py` and, for a Mac, in the last class here. No screen is recorded."""

import ctypes
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from jobos.client.recorder import macos, screens, shared
from tests import test_leave_out_mac as left_out
from tests import test_recorder_macos as recorders

ROOT = Path(__file__).resolve().parents[1]


def display(number, box, size=None, main=False):
    return macos.Display(box, size or box[2:], main, number)


FULL_HD = display(1, (0, 0, 1920, 1080), main=True)
ON_THE_RIGHT = display(4, (1920, 0, 1920, 1080))
BOTH = [FULL_HD, ON_THE_RIGHT]
SIDE_BY_SIDE = ["1,0,0,1920,1080", "4,1920,0,1920,1080"]


class CoreGraphics:
    """Stands in for `function`. `there` has for each screen its number, its place in points, and
    the points and the pixels in a row of its mode, None where macOS does not tell it."""

    def __init__(self, *there, main=1, mirrors=(), error=0):
        self.there = {number: (place, mode) for number, place, mode in there}
        self.main, self.mirrors, self.error, self.released = main, dict(mirrors), error, []

    def __call__(self, library, name, result, *arguments):
        assert library == "CoreGraphics"
        return getattr(self, name)

    def CGMainDisplayID(self):
        return self.main

    def CGGetActiveDisplayList(self, most, numbers, count):
        assert most == len(numbers) >= 16
        for at, number in enumerate(self.there):
            numbers[at] = number
        count._obj.value = len(self.there)
        return self.error

    def CGDisplayMirrorsDisplay(self, number):
        return self.mirrors.get(number, 0)

    def CGDisplayBounds(self, number):
        return macos._Rectangle(*map(float, self.there[number][0]))

    def CGDisplayPixelsWide(self, number):
        return self.there[number][0][2] if number in self.there else 0

    def CGDisplayPixelsHigh(self, number):
        return self.there[number][0][3] if number in self.there else 0

    def CGDisplayCopyDisplayMode(self, number):
        return number * 100 if self.there.get(number, (0, None))[1] else None

    def CGDisplayModeGetWidth(self, mode):
        return self.there[mode // 100][1][0]

    def CGDisplayModeGetPixelWidth(self, mode):
        return self.there[mode // 100][1][1]

    def CGDisplayModeRelease(self, mode):
        self.released.append(mode)


class WhatMacOSNames(unittest.TestCase):
    """The screens, and the pixels of one that came after the start of this process."""

    def setUp(self):
        self.enterContext(mock.patch.dict(macos._scales, clear=True))
        self.asked, self.answer = [], b"2.0\n"
        self.enterContext(mock.patch.object(macos.subprocess, "run", self.run_))

    def run_(self, command, **how):
        self.asked.append(command[-2:])
        self.assertEqual(command, macos.helper("macos", "scale", command[-1]))
        self.assertEqual((how["stdin"], how["env"]["PYTHONSAFEPATH"]), (subprocess.DEVNULL, "1"))
        self.assertLessEqual(how["timeout"], 20)
        if isinstance(self.answer, Exception):
            raise self.answer
        return types.SimpleNamespace(stdout=self.answer)

    def there(self, *there, **more):
        macos_ = CoreGraphics(*there, **more)
        with mock.patch.object(macos, "function", macos_):
            return macos.displays(), macos.main_screen()

    def test_each_has_its_place_and_the_size_in_which_it_is_recorded_alone(self):
        found, main = self.there((4, (1512, -300, 1920, 1080), (1920, 1920)),
                                 (1, (0, 0, 1512, 982), (1512, 3024)))
        self.assertEqual(found, [display(1, (0, 0, 1512, 982), (2560, 1662), main=True),
                                 display(4, (1512, -300, 1920, 1080))])
        self.assertEqual(main, (1, 1512, 982, 2.0))
        self.assertEqual(self.asked, [])

    def test_a_screen_that_shows_the_same_as_another_is_none_of_its_own(self):
        found, _ = self.there((1, (0, 0, 1920, 1080), (1920, 1920)),
                              (4, (0, 0, 1920, 1080), (1920, 1920)), mirrors={4: 1})
        self.assertEqual(found, [FULL_HD])

    def test_the_mode_of_each_is_given_back(self):
        macos_ = CoreGraphics((1, (0, 0, 1920, 1080), (1920, 1920)),
                              (4, (1920, 0, 1920, 1080), (1920, 1920)))
        with mock.patch.object(macos, "function", macos_):
            macos.displays()
        self.assertEqual(macos_.released, [100, 400])

    def test_without_an_answer_there_is_none(self):
        self.assertEqual(self.there(main=0), ([], (0, 0, 0, 1.0)))
        self.assertEqual(self.there((1, (0, 0, 800, 600), (800, 800)), error=1000)[0], [])
        self.assertEqual(self.asked, [])

    def test_of_a_screen_that_came_later_a_new_process_is_asked_once(self):
        """macOS tells a process the modes of those alone that were there at its first question. The
        new screen can be the main one from then on, and it is recorded all the same."""
        there = (4, (0, 0, 1512, 982), None), (1, (-1920, 0, 1920, 1080), (1920, 1920))
        for _ in range(3):
            found, main = self.there(*there, main=4)
            self.assertEqual(main, (4, 1512, 982, 2.0))
            self.assertEqual(found, [display(4, (0, 0, 1512, 982), (2560, 1662), main=True),
                                     display(1, (-1920, 0, 1920, 1080))])
        self.assertEqual(self.asked, [["scale", "4"]])
        self.there((4, (0, 0, 1800, 1169), None), main=4)       # another size, another question
        self.assertEqual(len(self.asked), 2)

    def test_where_the_new_process_does_not_know_it_either_it_is_asked_again(self):
        there = (1, (0, 0, 1920, 1080), (1920, 1920)), (4, (1920, 0, 1920, 1080), None)
        for self.answer in (b"\n", b"", subprocess.TimeoutExpired("python", 20), OSError("busy")):
            with self.subTest(self.answer):
                before = len(self.asked)
                self.assertEqual(self.there(*there), ([FULL_HD], (1, 1920, 1080, 1.0)))
                self.assertEqual(len(self.asked), before + 1)
        self.answer = b"1.0\n"
        self.assertEqual(self.there(*there)[0], BOTH)

    def test_the_new_process_prints_what_it_is_told(self):
        """It ends without the interpreter's own shutdown, as every feeder does, so what it prints
        has to be on its way by then."""
        for told, printed in (("2.0", b"2.0"), ("None", b"")):
            script = ("from jobos.client.recorder import macos\n"
                      f"macos.told_scale = lambda screen: {told} if screen == 7 else 9.0\n"
                      "macos.end(macos.main(['scale', '7']))")
            done = REAL_RUN([sys.executable, "-B", "-c", script], cwd=ROOT, timeout=60,
                            stdin=subprocess.DEVNULL, capture_output=True)
            self.assertEqual((done.returncode, done.stdout.strip(), done.stderr), (0, printed, b""))

    @unittest.skipUnless(sys.platform == "darwin", "asks macOS itself")
    def test_macos_names_its_screens(self):
        found = macos.displays()
        self.assertEqual([one.main for one in found], ([True] + [False] * len(found))[:len(found)])
        for one in found:
            self.assertEqual(one.size[0] % 2 + one.size[1] % 2, 0)


REAL_RUN = subprocess.run


class ThePicture(unittest.TestCase):
    def test_each_screen_has_its_place_in_the_words(self):
        self.assertEqual(macos.together(BOTH), ((3840, 1080), SIDE_BY_SIDE))
        above = display(7, (0, -1440, 2560, 1440))
        self.assertEqual(macos.together([FULL_HD, above]),
                         ((2340, 2302), ["1,0,1316,1754,986", "7,0,0,2340,1316"]))

    def test_the_whole_is_no_larger_than_the_encoder_takes(self):
        book, desk = display(1, (0, 0, 1512, 982), (2560, 1662), main=True), \
            display(4, (1512, 0, 2560, 1440))
        (width, height), words = macos.together([book, desk])
        self.assertEqual((width, height, words),
                         (4096, 1440, ["1,0,0,1536,996", "4,1536,0,2560,1440"]))

    def test_there_is_no_word_for_one_that_is_recorded_alone(self):
        self.assertEqual(macos.together([FULL_HD]), ((1920, 1080), []))


class TheRecorder(recorders.Supervised):
    """The capture module, with the supervisor's part played as in the class that this one has its
    beginning from. The tests of that class run here as well, with an application that knows
    several screens and a Mac that has one."""

    def setUp(self):
        super().setUp()
        self.allows["every_screen"] = True
        self.screens = None
        self.enterContext(mock.patch.object(macos, "displays", self.now_there))

    def now_there(self):
        """The screens that a test names, or the one of `self.display`."""
        if self.screens is not None:
            return self.screens
        number, wide, high, scale = self.display
        return [display(number, (0, 0, wide, high), macos.recorded_size(wide, high, scale),
                        main=True)] if wide else []

    def feeders(self):
        """The words of the feeders that were started since the last question, without the first
        ones that are the same for all."""
        found = [process.args[4:] for process in self.started if process.args[:1] == ["python3"]]
        self.started.clear()
        return found

    ONE = ["1920", "1080", "15"]
    TWO = ["3840", "1080", "15", *SIDE_BY_SIDE]

    def test_two_screens_are_recorded_in_one_picture(self):
        self.screens = BOTH
        report = self.tick()
        self.assertEqual(self.capture.signal(None), "3840x1080")
        self.assertIn("-video_size 3840x1080", " ".join(self.started[1].args))
        self.assertEqual(self.feeders(), [["screen", self.app, *self.TWO], ["sound", self.app]])
        self.assertEqual(report["screens"], {
            "recorded": 2, "says": "Both of your screens are recorded, side by side in one "
                                   "picture."})

    def test_the_words_of_the_screens_stand_before_those_of_the_list(self):
        self.screens, self.allows["leaves_out"] = BOTH, 2
        self.tick()
        front = ["front", str(self.root / "state" / "front")]
        self.assertEqual(self.feeders(), [["screen", self.app, *self.TWO, *front],
                                          ["sound", self.app, *front]])

    def test_with_the_main_one_chosen_the_command_is_the_one_of_a_single_screen(self):
        self.screens, self.cfg["screens"] = BOTH, "main"
        report = self.tick()
        self.assertEqual(self.feeders(), [["screen", self.app, *self.ONE], ["sound", self.app]])
        self.assertEqual(report["screens"], {
            "recorded": 1, "says": "Your main screen is recorded, and the other one is in no "
                                   "picture."})

    def test_an_application_that_was_built_before_records_the_main_one_and_the_status_says_so(self):
        """It ends at once where it is given a word more."""
        del self.allows["every_screen"]
        self.screens = BOTH
        report = self.tick()
        self.assertEqual(self.feeders(), [["screen", self.app, *self.ONE], ["sound", self.app]])
        self.assertEqual(report["screens"], {"recorded": 1, "says": macos.ALONE})
        self.assertEqual(report["allowed"]["screens"], [1, 2])
        self.cfg["screens"] = "main"
        report = self.tick()
        self.assertEqual(report["screens"]["says"],
                         "Your main screen is recorded, and the other one is in no picture.")
        self.assertNotIn("screens", report["allowed"], "the person has chosen it")
        self.screens, self.cfg["screens"] = [FULL_HD], "all"
        self.assertNotIn("screens", self.tick())

    def test_a_change_of_the_screens_or_of_the_choice_begins_a_file_and_the_sound_goes_on(self):
        self.tick()
        self.feeders()
        sound = self.audio.feeder
        for change, words in (
                (lambda: setattr(self, "screens", BOTH), self.TWO),
                (lambda: self.cfg.update(screens="main"), self.ONE),
                (lambda: self.cfg.update(screens="all"), self.TWO),
                (lambda: setattr(self, "screens", [FULL_HD, display(4, (-1920, 0, 1920, 1080))]),
                 ["3840", "1080", "15", "1,1920,0,1920,1080", "4,0,0,1920,1080"]),
                (lambda: setattr(self, "screens", [FULL_HD]), self.ONE)):
            change()
            self.tick()
            self.assertEqual(self.feeders(), [["screen", self.app, *words]])
            self.assertEqual(self.video.ended, "other screens are to be recorded")
            self.tick()
            self.assertEqual(self.feeders(), [], "and nothing begins without a change")
        self.assertIs(self.audio.feeder, sound)

    def test_while_the_screens_sleep_they_are_the_ones_of_before(self):
        """macOS names none then, and their streams end. The next feeder begins with both."""
        self.screens = BOTH
        self.tick()
        self.feeders()
        for self.screens in ([], [], BOTH):
            report = self.tick()
            self.assertEqual(self.feeders(), [])
            self.assertEqual(self.capture.signal(None), "3840x1080")
            self.assertEqual(report["screens"]["recorded"], 2)
        self.screens = []
        self.video.feeder.code = 1
        self.tick()
        self.now += 60
        self.tick()
        self.assertEqual(self.feeders(), [["screen", self.app, *self.TWO]])
        self.screens = [FULL_HD]            # one was unplugged meanwhile
        self.tick()
        self.assertEqual(self.feeders(), [["screen", self.app, *self.ONE]])

    def test_an_application_that_is_built_anew_records_all_from_then_on(self):
        del self.allows["every_screen"]
        self.screens = BOTH
        self.tick()
        self.feeders()
        self.allows["every_screen"] = True
        self.now += 60
        self.tick()
        self.assertEqual(self.feeders(), [["screen", self.app, *self.TWO]])

    def test_where_the_screens_cannot_be_asked_for_the_main_one_is_recorded(self):
        """An error here would end the recorder."""
        with mock.patch.object(macos, "displays", side_effect=OSError("no such library")):
            self.assertNotIn("screens", self.tick())
        self.assertEqual(self.feeders()[0], ["screen", self.app, *self.ONE])

    def test_what_a_new_process_told_is_forgotten_where_a_feeder_ends_by_itself(self):
        """It sees the screens as they are now, and can have ended because they are not so."""
        with mock.patch.dict(macos._scales, {(4, 1920, 1080): 2.0}, clear=True):
            self.tick()
            self.assertTrue(macos._scales)
            self.video.feeder.code = 0
            self.tick()
            self.assertFalse(macos._scales)


class TheCommands(unittest.TestCase):
    """What `jobos client screens` and `jobos client leave-out` learn of the module."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.app = Path(directory.name, "JobOS")
        self.app.touch()
        self.cfg = {"app": str(self.app)}
        self.answer, self.there = {"screen": True, "every_screen": True}, BOTH
        self.enterContext(mock.patch.object(macos, "state", lambda app: self.answer))
        self.enterContext(mock.patch.object(macos, "displays", lambda: self.there))
        self.enterContext(mock.patch.object(macos, "main_screen", lambda: (1, 1920, 1080, 2.0)))
        self.enterContext(mock.patch.object(macos, "app_dirs", lambda: (Path("/a"), Path("/b"))))

    def test_the_screens_are_named_where_the_application_can_record_them(self):
        self.assertEqual(macos.Capture.every_screen(self.cfg), BOTH)

    def test_of_an_older_one_it_is_said_what_is_recorded_and_what_builds_another(self):
        for self.answer in ({"screen": True, "leaves_out": 2}, {}):
            with self.assertRaises(screens.Unknown) as unknown:
                macos.Capture.every_screen(self.cfg)
            self.assertEqual(str(unknown.exception), macos.ALONE)
            self.assertIn("records your main screen alone. `jobos client helper build`",
                          macos.ALONE)

    def test_where_there_is_none_yet_the_one_that_will_be_built_counts(self):
        self.app.unlink()
        self.answer = {}
        self.assertEqual(macos.Capture.every_screen(self.cfg), BOTH)

    def test_without_a_screen_there_is_a_sentence(self):
        self.there = []
        with self.assertRaisesRegex(OSError, "names no screen that could be recorded$"):
            macos.Capture.every_screen(self.cfg)

    def test_the_windows_are_looked_for_on_the_recorded_screens(self):
        """In the pixels of the main one, whatever the other one has."""
        main = [(0, 0, 3840, 2160)]
        self.assertEqual(macos.recorded_boxes(self.cfg), [*main, (3840, 0, 3840, 2160)])
        self.assertEqual(macos.recorded_boxes({**self.cfg, "screens": "main"}), main)
        self.answer = {"leaves_out": 2}
        self.assertEqual(macos.recorded_boxes(self.cfg), main)
        self.answer, self.there = {"every_screen": True}, []
        self.assertEqual(macos.recorded_boxes(self.cfg), main)


@recorders.with_a_shell
class TheFeeder(unittest.TestCase):
    """The program that reads the application's pictures, with a script in the application's
    place."""

    SIZE = 96 * 48 * 3 // 2
    WORDS = ["1,0,0,64,48", "4,64,0,32,16"]
    THERE = [display(1, (0, 0, 64, 48), main=True), display(4, (64, 0, 32, 16))]

    def feed(self, there, *words, script="exit 5"):
        """The exit code of the feeder, the pictures that it wrote, and the words that the
        application got, while the screens are `there`."""
        with tempfile.TemporaryDirectory() as directory:
            program = Path(directory, "JobOS")
            program.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" >"$0.words"\nhead -c {self.SIZE} '
                               f'/dev/zero\n{script}\n')
            program.chmod(0o755)
            out, seconds = recorders.Until(3 * self.SIZE), iter(range(1, 10 ** 6))
            with mock.patch.object(macos.signal, "signal"), \
                    mock.patch.object(macos, "displays", lambda: there), \
                    mock.patch.object(macos, "main_screen", lambda: (1, 96, 48, 1.0)), \
                    mock.patch.object(macos, "clock", lambda: float(next(seconds))), \
                    mock.patch.object(macos, "session_state", lambda: (True, False)), \
                    mock.patch.object(shared, "REPEAT_SECONDS", 0.01), \
                    mock.patch.object(shared, "LOST_SECONDS", 500.0), \
                    mock.patch.object(macos.sys, "stdout", types.SimpleNamespace(buffer=out)):
                code = macos.main(["screen", str(program), "96", "48", "10", *words])
            given = Path(f"{program}.words")
            return code, len(out.getvalue()) // self.SIZE, \
                given.read_text().splitlines() if given.exists() else []

    def test_the_application_gets_the_words_of_the_screens(self):
        words = [*self.WORDS, "front", "/a directory"]
        code, _, given = self.feed(self.THERE, *words)
        self.assertEqual((code, given), (macos.STOPPED, ["screen", "96", "48", "10", *words]))

    def test_it_goes_on_only_while_the_screens_are_the_ones_of_its_start(self):
        one, other = self.THERE
        for there, pictures in (
                (self.THERE, 3), ([], 3),               # for a moment macOS can name none
                ([one], 0), ([one, other, display(9, (96, 0, 32, 16))], 0),
                ([one, display(5, other.box)], 0),
                ([one, display(4, (-32, 0, 32, 16))], 0),
                ([one, display(4, (64, 0, 32, 32))], 0)):
            for front in ([], ["front", "/a directory"]):
                with self.subTest(there=there, front=front):
                    code, written, _ = self.feed(there, *self.WORDS, *front,
                                                 script="exec sleep 30")
                    self.assertEqual((code, written), (0, pictures))

    def test_of_a_screen_that_is_recorded_alone_the_others_count_for_nothing(self):
        self.assertEqual(self.feed(self.THERE, script="exec sleep 30")[:2], (0, 3))


if __name__ == "__main__":
    unittest.main()
