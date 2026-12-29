"""What the helper application for macOS leaves out of the pictures.

The rule itself is written in Swift, so a Mac with Apple's compiler is needed to run it. There the
application is built from its sources and answers the cases of this module with `JobOS judge`, which
looks at no screen. On every other system the cases are held against a second way to find their
answers, and a script stands in for the application.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from jobos.client.recorder import macos

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / "jobos" / "client" / "recorder" / "macos_app"
SHARED_CASES = ROOT / "tests" / "front_cases.json"
"""The cases that every system's judge answers."""

SCREEN = [1920, 1080]
VAULT, EDITOR, BROWSER = "com.example.vault", "com.example.editor", "com.example.browser"


def window(app, box, solid=True, front=False, title=""):
    """A window as a look gives it."""
    return {"app": app, "name": app.rpartition(".")[2].capitalize(), "title": title, "box": box,
            "solid": solid, "front": front}


def case(says, windows, seen, left_out, apps=(VAULT,), titles=(), screen=SCREEN):
    """One case: windows from front to back, and the places of those that can be seen and of those
    that are left out."""
    return {"case": says, "screen": screen, "list": {"apps": [*apps], "titles": [*titles]},
            "windows": windows, "seen": seen, "left_out": left_out}


WHOLE = [0, 0, 1920, 1080]

CASES = [
    case("a window of the list that nothing covers is left out",
         [window(VAULT, [100, 100, 400, 300], front=True), window(EDITOR, WHOLE)], [0, 1], [0]),
    case("a window that one other covers wholly cannot be seen",
         [window(EDITOR, WHOLE, front=True), window(VAULT, [100, 100, 400, 300])], [0], []),
    case("a window that is as large as the one before it cannot be seen",
         [window(EDITOR, [100, 100, 400, 300]), window(VAULT, [100, 100, 400, 300])], [0], []),
    case("a window that three others cover together cannot be seen",
         [window(EDITOR, [0, 0, 300, 1080]), window(BROWSER, [300, 0, 1620, 250]),
          window(EDITOR, [250, 200, 1670, 880]), window(VAULT, [100, 100, 400, 300])],
         [0, 1, 2], []),
    case("one row of pixels that is left open makes a window seen",
         [window(EDITOR, [0, 0, 1920, 399], front=True), window(VAULT, [100, 100, 400, 300])],
         [0, 1], [1]),
    case("one column of pixels on the left does so too",
         [window(EDITOR, [101, 0, 1819, 1080]), window(VAULT, [100, 100, 400, 300])],
         [0, 1], [1]),
    case("one column on the right and one row above",
         [window(EDITOR, [100, 101, 399, 299]), window(VAULT, [100, 100, 400, 300])],
         [0, 1], [1]),
    case("a hole between four windows is enough",
         [window(EDITOR, [0, 0, 200, 1080]), window(EDITOR, [201, 0, 1719, 1080]),
          window(EDITOR, [0, 0, 1920, 200]), window(EDITOR, [0, 201, 1920, 879]),
          window(VAULT, [100, 100, 400, 300])], [0, 1, 2, 3, 4], [4]),
    case("a window that shows what is behind it covers nothing",
         [window(EDITOR, WHOLE, solid=False, front=True), window(VAULT, [100, 100, 400, 300])],
         [0, 1], [1]),
    case("a window covers only what is behind it",
         [window(VAULT, [100, 100, 400, 300], front=True), window(EDITOR, WHOLE),
          window(BROWSER, WHOLE)], [0, 1], [0]),
    case("a window that lies beside the recorded screen cannot be seen",
         [window(VAULT, [1920, 0, 400, 300]), window(VAULT, [-400, 0, 400, 300]),
          window(VAULT, [0, 1080, 400, 300]), window(VAULT, [0, -300, 400, 300])], [], []),
    case("of a window that reaches onto the screen the part there counts",
         [window(VAULT, [1919, 1079, 400, 300]), window(VAULT, [-399, -299, 400, 300])],
         [0, 1], [0, 1]),
    case("what covers that part covers the window",
         [window(EDITOR, [1900, 1000, 20, 80]), window(VAULT, [1900, 1000, 400, 300])], [0], []),
    case("a window without a surface cannot be seen",
         [window(VAULT, [100, 100, 0, 300]), window(VAULT, [100, 100, 400, 0])], [], []),
    case("each window of an application is looked at by itself",
         [window(EDITOR, [0, 0, 1000, 1080]), window(VAULT, [100, 100, 400, 300]),
          window(VAULT, [900, 100, 400, 300])], [0, 2], [2]),
    case("an application is compared without regard to case",
         [window("com.Example.VAULT", [0, 0, 9, 9])], [0], [0]),
    case("a part of an application's name is not its name",
         [window("com.example.vault.helper", [0, 0, 9, 9]), window("vault", [10, 0, 9, 9])],
         [0, 1], []),
    case("nothing is left out with an empty list",
         [window(VAULT, [0, 0, 9, 9])], [0], [], apps=()),
    case("a word of a title leaves out a window of any application",
         [window(BROWSER, [0, 0, 900, 900], title="Accounts - Example BANK - Browser"),
          window(BROWSER, [900, 0, 900, 900], title="Example news - Browser"),
          window(EDITOR, [0, 900, 900, 100])], [0, 1, 2], [0], titles=["example bank"]),
    case("a covered window is not left out for its title either",
         [window(EDITOR, WHOLE), window(BROWSER, [0, 0, 900, 900], title="Example Bank")],
         [0], [], titles=["example bank"]),
    case("the application and the title are two questions",
         [window(BROWSER, [0, 0, 9, 9], title=VAULT), window(VAULT, [9, 0, 9, 9], title="Notes")],
         [0, 1], [1], titles=["example bank"]),
    case("a screen without windows", [], [], []),
]


def by_the_pixels(one):
    """The places of the windows that can be seen, found by laying them on the screen piece by
    piece. The edges of all windows divide the screen into pieces that are each of one kind."""
    boxes = [(x, y, x + w, y + h) for x, y, w, h in (each["box"] for each in one["windows"])]
    across, down = ({0, size, *(edge for box in boxes for edge in (box[at], box[at + 2])
                                if 0 < edge < size)}
                    for at, size in enumerate(one["screen"]))
    shown = set()
    for x in sorted(across)[:-1]:
        for y in sorted(down)[:-1]:
            for place, (left, top, right, bottom) in enumerate(boxes):
                if left <= x < right and top <= y < bottom:
                    shown.add(place)
                    if one["windows"][place]["solid"]:
                        break
    return sorted(shown)


class TheCases(unittest.TestCase):
    """The cases by themselves, which every system can look at."""

    def test_the_answers_are_what_the_pixels_say(self):
        for one in CASES:
            with self.subTest(one["case"]):
                self.assertEqual(one["seen"], by_the_pixels(one))
                self.assertLessEqual(set(one["left_out"]), set(one["seen"]))

    def test_no_two_cases_have_one_name(self):
        self.assertEqual(len({one["case"] for one in CASES}), len(CASES))


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("swiftc"),
                     "only a Mac with Apple's compiler can build the helper application")
class TheHelperItself(unittest.TestCase):
    """The application, built from its sources as they are."""

    @classmethod
    def setUpClass(cls):
        directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.program = str(Path(directory.name, "JobOS"))
        subprocess.run(["swiftc", "-swift-version", "5",
                        "-target", f"{os.uname().machine}-apple-macos15.0",
                        *map(str, sorted(HELPER.glob("*.swift"))), "-o", cls.program],
                       check=True, stdin=subprocess.DEVNULL)

    def judged(self, cases):
        """What `JobOS judge` answers for the cases, one answer for each."""
        with tempfile.TemporaryDirectory() as directory:
            file = Path(directory, "cases.json")
            file.write_text(json.dumps(cases), encoding="utf-8")
            done = subprocess.run([self.program, "judge", str(file)], capture_output=True,
                                  stdin=subprocess.DEVNULL, timeout=60)
        self.assertEqual((done.returncode, done.stderr), (0, b""))
        answers = json.loads(done.stdout)
        self.assertEqual(len(answers), len(cases))
        return answers

    def test_the_table_of_cases_gives_the_same_answers_in_the_helper(self):
        shared = json.loads(SHARED_CASES.read_bytes()) if SHARED_CASES.exists() else []
        for one, answer in zip(CASES + shared, self.judged(CASES + shared)):
            with self.subTest(one["case"]):
                self.assertEqual(answer, {name: one[name] for name in ("seen", "left_out")})

    def test_a_file_that_holds_no_cases_is_refused_with_a_sentence(self):
        with tempfile.TemporaryDirectory() as directory:
            missing, broken = Path(directory, "missing.json"), Path(directory, "broken.json")
            broken.write_text('{"case": ', encoding="utf-8")
            for file in (missing, broken):
                done = subprocess.run([self.program, "judge", str(file)], capture_output=True,
                                      stdin=subprocess.DEVNULL, text=True, timeout=60)
                self.assertEqual((done.returncode, done.stdout), (1, ""))
                self.assertEqual(done.stderr, f"{file} holds no cases\n")

    def test_the_windows_of_this_mac_are_told_with_the_fields_of_a_window(self):
        done = subprocess.run([self.program, "windows"], capture_output=True,
                              stdin=subprocess.DEVNULL, text=True, timeout=60)
        if done.returncode:                 # a Mac at whose screen nobody is logged in
            self.assertEqual((done.returncode, done.stdout, done.stderr),
                             (1, "", "macOS gives no list of the windows\n"))
            return
        found = json.loads(done.stdout)
        for one in found:
            self.assertEqual(sorted(one), sorted(window(VAULT, WHOLE)))
            self.assertEqual([type(one[name]) for name in ("app", "name", "title")], [str] * 3)
            self.assertEqual([type(one[name]) for name in ("solid", "front")], [bool] * 2)
            self.assertEqual([type(each) for each in one["box"]], [int] * 4)
        self.assertLessEqual(sum(one["front"] for one in found), 1)
        # macOS says of no window whether one can see through it.
        self.assertFalse(any(one["solid"] for one in found))


class TheHelpersWindows(unittest.TestCase):
    """The module's question for the windows, with a stand-in for what the application prints."""

    def asked(self, stdout=b"", stderr=b"", code=0, fails=None):
        """What `macos.windows` makes of such an answer, or the words of its error."""
        def run(command, **how):
            self.assertEqual(command, ["the application", "windows"])
            self.assertEqual(how["stdin"], subprocess.DEVNULL)
            self.assertLessEqual(how["timeout"], 20)
            if fails:
                raise fails
            return types.SimpleNamespace(stdout=stdout, stderr=stderr, returncode=code)

        with mock.patch.object(macos.subprocess, "run", run):
            try:
                return macos.windows("the application")
            except OSError as error:
                return str(error)

    def test_they_come_from_front_to_back_as_the_application_has_them(self):
        found = [window(VAULT, [1, 2, 3, 4], front=True), window(EDITOR, WHOLE, title="Ünïcode")]
        self.assertEqual(self.asked(json.dumps(found).encode()), found)
        self.assertEqual(self.asked(b"[]"), [])

    def test_an_application_that_does_not_know_the_word_is_named_as_an_older_one(self):
        self.assertEqual(self.asked(stderr=b"usage: JobOS [--for PID | state]\n", code=2),
                         "the helper application is older than this JobOS and cannot tell the "
                         "windows")

    def test_what_the_application_says_of_a_failure_is_passed_on(self):
        self.assertEqual(self.asked(stderr=b"macOS gives no list of the windows\n", code=1),
                         "macOS gives no list of the windows")
        self.assertEqual(self.asked(b"[]", stderr=b"\n", code=1),
                         "the helper application gave no list of the windows")

    def test_an_answer_that_is_no_list_of_windows_is_an_error(self):
        for answer in (b"", b"{}", b"[1]", b"[", b"\xff"):
            with self.subTest(answer):
                self.assertEqual(self.asked(answer),
                                 "the helper application gave no list of the windows")
        for fails in (subprocess.TimeoutExpired("the application", 20),
                      PermissionError(13, "Permission denied")):
            with self.subTest(fails):
                self.assertEqual(self.asked(fails=fails),
                                 "the helper application gave no list of the windows")

    def test_the_screen_has_the_pixels_in_which_the_boxes_are_told(self):
        for screen, pixels in (((1, 1512, 982, 2.0), (3024, 1964)),
                               ((1, 1920, 1080, 1.0), (1920, 1080)), ((0, 0, 0, 1.0), (0, 0))):
            with mock.patch.object(macos, "main_screen", lambda: screen):
                self.assertEqual(macos.screen_pixels(), pixels)


if __name__ == "__main__":
    unittest.main()
