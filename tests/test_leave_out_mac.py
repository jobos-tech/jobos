"""What the helper application for macOS leaves out of the pictures.

The rules are written in Swift, so a Mac with Apple's compiler is needed to run them. There the
application is built from its sources and answers the cases and the stories of this module with
`JobOS judge`, which looks at no screen. On every other system the cases are held against a second
way to find their answers, and a stand-in takes the place of the application.
"""

from __future__ import annotations

import io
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


# -- stories: what gets into the film -------------------------------------------------------------

LISTED = {"apps": [VAULT], "titles": []}
WORK = [window(EDITOR, WHOLE, front=True)]
OPEN = [window(VAULT, [100, 100, 400, 300], front=True), window(EDITOR, WHOLE)]
IN_FRONT = {"app": EDITOR, "name": "Editor"}


def story(says, steps, film, until, **told):
    """One story. `steps` are the moment and what happens then, `film` is the moment of each picture
    in the film and which one it is, and `until` is the end. `told` is what else the application
    has to answer: the number of its looks (`looks`), or what `now.json` says (`now`)."""
    return {"case": says, "screen": SCREEN, "until": until, "film": film,
            "story": [{"at": at, **what} for at, what in sorted(steps, key=lambda one: one[0])],
            **told}


def begin(listed=LISTED, running=(VAULT, EDITOR), windows=WORK):
    return (0.0, {"list": listed, "running": [*running], "windows": windows})


def stream(first, last, late=0.01):
    """A picture of the stream every tenth of a second, each `late` when it arrives."""
    return [(at / 100, {"picture": round(at / 100 - late, 3)})
            for at in range(round(first * 100), round(last * 100) + 1, 10)]


def written(first, last, late=0.01):
    """The same pictures as the film has them, where all of them are written."""
    return [[at, what["picture"]] for at, what in stream(first, last, late)]


STORIES = [
    story("a picture is written at once and without a look while nothing of the list runs",
          [begin(running=[EDITOR]), *stream(0.05, 2.95)], written(0.05, 2.95), 2.99, looks=3),
    story("so it is with an empty list, whatever has a window",
          [begin({"apps": [], "titles": []}, windows=OPEN), *stream(0.05, 2.95)],
          written(0.05, 2.95), 2.99, looks=3),
    story("a look is made with each picture and ten times a second while something of it runs",
          [begin(), *stream(0.05, 2.95)], written(0.05, 2.95), 2.99, looks=60),
    story("a window comes up and goes while the screen moves",
          [begin(), *stream(0.05, 4.05), (1.0, {"windows": OPEN}), (2.0, {"windows": WORK})],
          written(0.05, 0.95) + [[1.0, "plain"]] + written(2.55, 4.05), 4.09),
    story("the look is made after the picture has arrived",
          [begin(), (1.02, {"windows": OPEN}), (1.05, {"picture": 1.04})], [[1.05, "plain"]], 1.09),
    story("on a screen that stands still a single picture brings the film back",
          [begin(), (0.05, {"picture": 0.04}), (1.0, {"windows": OPEN}), (1.05, {"picture": 1.04}),
           (2.0, {"windows": WORK}), (2.05, {"picture": 2.04})],
          [[0.05, 0.04], [1.0, "plain"], [2.65, "single"]], 9.0),
    story("the film begins plain where the window is there already, and ends plain with it",
          [begin(windows=OPEN), *stream(0.15, 2.95)], [[0.0, "plain"]], 2.99),
    story("a window that came and went between two pictures is known",
          [begin(), (0.05, {"picture": 0.04}), (1.0, {"windows": OPEN}), (1.25, {"windows": WORK}),
           (1.6, {"picture": 1.15})],
          [[0.05, 0.04], [1.0, "plain"], [1.95, "single"]], 9.0),
    story("a picture that shows the window is never written, however late it comes",
          [begin(), (0.05, {"picture": 0.04}), (1.0, {"windows": OPEN}), (2.0, {"windows": WORK}),
           (7.0, {"picture": 1.5}), (8.0, {"picture": 7.95})],
          [[0.05, 0.04], [1.0, "plain"], [2.65, "single"], [8.0, 7.95]], 9.0),
    story("a window that comes back meanwhile is left out again",
          [begin(), *stream(0.05, 4.05), (1.0, {"windows": OPEN}), (2.0, {"windows": WORK}),
           (2.3, {"windows": OPEN}), (3.0, {"windows": WORK})],
          written(0.05, 0.95) + [[1.0, "plain"]] + written(3.55, 4.05), 4.09),
    story("one that comes back while the single picture is taken is not on it",
          [begin(), (1.0, {"windows": OPEN}), (2.0, {"windows": WORK}), (2.62, {"windows": OPEN}),
           (4.0, {"windows": WORK})], [[1.0, "plain"], [4.65, "single"]], 9.0),
    story("a single picture that macOS does not give is asked for again a second later",
          [begin(), (1.0, {"windows": OPEN, "single": None}), (2.0, {"windows": WORK}),
           (3.0, {"single": 0.05})], [[1.0, "plain"], [3.65, "single"]], 9.0),
    story("while one is on its way no other is asked for",
          [begin(), (1.0, {"windows": OPEN, "single": 2.0}), (2.0, {"windows": WORK})],
          [[1.0, "plain"], [4.6, "single"]], 9.0),
    story("a window beside the recorded screen changes nothing",
          [begin(windows=[window(VAULT, [1920, 0, 400, 300], front=True), *WORK]),
           *stream(0.05, 0.95)], written(0.05, 0.95), 0.99),
    story("a word of a title is looked for with each picture, whatever runs",
          [begin({"apps": [], "titles": ["example bank"]}, running=[]), *stream(0.05, 2.05),
           (1.0, {"windows": [window(BROWSER, WHOLE, title="Example Bank - Browser")]}),
           (1.3, {"windows": [window(BROWSER, WHOLE, title="Example news - Browser")]})],
          written(0.05, 0.95) + [[1.0, "plain"]] + written(1.85, 2.05), 2.09),
    story("a window whose application macOS did not tell of is found within a second",
          [begin(running=[]), *stream(0.05, 2.35), (0.42, {"windows": OPEN}),
           (1.42, {"windows": WORK})],
          written(0.05, 0.95) + [[1.0, "plain"]] + written(1.95, 2.35), 2.39),
    story("after an application has ended its last pictures still wait",
          [begin(), *stream(0.05, 2.05), (1.0, {"windows": OPEN}),
           (1.41, {"windows": WORK, "running": [EDITOR]})],
          written(0.05, 0.95) + [[1.0, "plain"]] + written(1.95, 2.05), 2.09),
    story("an application that comes on the list is left out from then on, and back when it goes",
          [begin({"apps": [], "titles": []}, windows=OPEN), *stream(0.05, 3.05),
           (1.0, {"list": LISTED}), (2.0, {"list": {"apps": [], "titles": []}})],
          written(0.05, 0.95) + [[1.0, "plain"]] + written(2.55, 3.05), 3.09),
    story("a look that fails while something of the list runs leaves the film plain, and says so",
          [begin(), *stream(0.05, 12.05), (1.0, {"windows": None})],
          written(0.05, 0.95) + [[1.0, "plain"]], 12.09,
          now={"at": 12.09, "front": IN_FRONT, "left_out": [], "how": "plain", "since": 1.0,
               "seen": 12.05, "error": "macOS gives no list of the windows"}),
    story("before ten seconds have passed nothing is said of it",
          [begin(), (1.0, {"windows": None})], [[1.0, "plain"]], 10.89,
          now={"at": 10.89, "front": IN_FRONT, "left_out": [], "how": "plain", "since": None,
               "seen": 10.8, "error": ""}),
    story("a look that fails while nothing of the list runs changes nothing",
          [begin(running=[EDITOR], windows=None), *stream(0.05, 12.05)],
          written(0.05, 12.05), 12.09,
          now={"at": 12.09, "front": None, "left_out": [], "how": "plain", "since": None,
               "seen": None, "error": ""}),
    story("without a list that can be read the film is plain",
          [(0.0, {"windows": WORK}), *stream(0.05, 12.05)], [[0.0, "plain"]], 12.09,
          now={"at": 12.09, "front": IN_FRONT, "left_out": [], "how": "plain", "since": 0.0,
               "seen": 12.05, "error": "the list of what is left out cannot be read"}),
    story("a list that cannot be read any more counts on",
          [begin(windows=OPEN), (1.0, {"list": None})], [[0.0, "plain"]], 2.05,
          now={"at": 2.05, "front": {"app": VAULT, "name": "Vault"}, "left_out": ["Vault"],
               "how": "plain", "since": 0.0, "seen": 2.0, "error": ""}),
    story("what is left out is told by its name, with the moments",
          [begin(), (1.0, {"windows": [*OPEN, window(VAULT, [0, 0, 50, 50])]})], [[1.0, "plain"]],
          3.09, now={"at": 3.09, "front": {"app": VAULT, "name": "Vault"}, "left_out": ["Vault"],
                     "how": "plain", "since": 1.0, "seen": 3.0, "error": ""}),
    story("the last application in front stays for a minute while there is none",
          [begin(running=[]), (1.0, {"windows": []})], [], 60.5,
          now={"at": 60.5, "front": IN_FRONT, "left_out": [], "how": "plain", "since": None,
               "seen": None, "error": ""}),
    story("and no longer",
          [begin(running=[]), (1.0, {"windows": []})], [], 61.5,
          now={"at": 61.5, "front": None, "left_out": [], "how": "plain", "since": None,
               "seen": None, "error": ""}),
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
        named = [one["case"] for one in CASES + STORIES]
        self.assertEqual(len(set(named)), len(named))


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

    def test_each_story_has_its_film(self):
        """The pictures, the looks and what is told, on a clock that nobody waits for."""
        for one, answer in zip(STORIES, self.judged(STORIES)):
            with self.subTest(one["case"]):
                for name in ("film", "looks", "now"):
                    if name in one:
                        self.assertEqual(answer[name], one[name], name)

    def test_a_file_that_holds_no_cases_is_refused_with_a_sentence(self):
        with tempfile.TemporaryDirectory() as directory:
            missing, broken = Path(directory, "missing.json"), Path(directory, "broken.json")
            broken.write_text('{"case": ', encoding="utf-8")
            for file in (missing, broken):
                done = subprocess.run([self.program, "judge", str(file)], capture_output=True,
                                      stdin=subprocess.DEVNULL, text=True, timeout=60)
                self.assertEqual((done.returncode, done.stdout), (1, ""))
                self.assertEqual(done.stderr, f"{file} holds no cases\n")

    def test_its_state_says_that_it_knows_the_list(self):
        done = subprocess.run([self.program, "state"], capture_output=True, check=True,
                              stdin=subprocess.DEVNULL, timeout=60)
        self.assertEqual(json.loads(done.stdout)["leaves_out"], 1)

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


class Process:
    """A process that the recorder has started. It runs until the test gives it an exit code."""

    def __init__(self, command):
        self.args, self.code = command, None

    def poll(self):
        return self.code


class Writer:
    """What the capture module uses of a writer: its name, its processes and `stop`."""

    def __init__(self, name):
        self.name, self.proc, self.feeder, self.started_at = name, None, None, 0.0

    def stop(self):
        self.proc = self.feeder = None


class TheRecorder(unittest.TestCase):
    """What the capture module makes of an application that knows the list, and of one that was
    built before. The test plays the supervisor. `answer` is what the application says to `state`."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.app = str(self.root / "JobOS")
        Path(self.app).touch()
        self.cfg = {"state_dir": str(self.root / "state"), "pause_path": str(self.root / "paused"),
                    "python": "python3", "app": self.app, "fps": 10, "gop_seconds": 2}
        self.front = str(self.root / "state" / "front")
        self.older = {"screen": True, "microphone": "granted"}
        self.answer, self.now, self.asked = {**self.older, "leaves_out": 1}, 1000.0, 0
        self.writers = Writer("video"), Writer("audio")
        self.capture = macos.Capture(self.cfg, self.writers, None)
        self.started = []
        self.enterContext(mock.patch.object(macos, "session_state", lambda: (True, False)))
        self.enterContext(mock.patch.object(macos, "main_screen", lambda: (1, 1920, 1080, 1.0)))
        self.enterContext(mock.patch.object(macos, "clock", lambda: self.now))
        self.enterContext(mock.patch.object(macos.subprocess, "run", self.state))

    def state(self, command, **_):
        self.assertEqual(command, [self.app, "state"])
        self.asked += 1
        if isinstance(self.answer, Exception):
            raise self.answer
        return types.SimpleNamespace(stdout=json.dumps(self.answer).encode(), returncode=0)

    def passes(self, seconds=0.0):
        """One pass of the supervisor, so many seconds after the last. The answer has what was
        started in it, by the words behind the module's name."""
        self.now += seconds
        self.started = []
        allowed = self.capture.signal(None)
        for writer in self.writers:
            if allowed and writer.proc is None:
                writer.feeder = Process(self.capture.feeder_command(writer.name))
                writer.proc = Process([])
                self.started.append(writer.feeder.args[4:])
        return self.started

    SCREEN = "1920", "1080", "10"

    def test_an_application_that_knows_the_list_is_told_where_it_is(self):
        self.assertEqual(self.passes(), [["screen", self.app, *self.SCREEN, "front", self.front],
                                         ["sound", self.app]])

    def test_one_that_was_built_before_gets_the_words_that_it_knows(self):
        """It ends at once where it is given one more."""
        self.answer = self.older
        self.assertEqual(self.passes(), [["screen", self.app, *self.SCREEN], ["sound", self.app]])

    def test_once_it_is_built_anew_the_picture_starts_again_with_the_list(self):
        """Where every build has one signature, macOS goes on allowing it, and nothing else would
        end the stream of the old one."""
        self.answer = self.older
        self.passes()
        sound = self.writers[1].feeder
        self.answer = {**self.older, "leaves_out": 1}
        self.assertEqual(self.passes(59), [])
        self.assertEqual(self.passes(1),
                         [["screen", self.app, *self.SCREEN, "front", self.front]])
        self.assertIs(self.writers[1].feeder, sound)
        self.assertEqual(self.passes(60), [], "once is enough")

    def test_a_question_without_an_answer_changes_nothing(self):
        self.passes()
        for answer in (OSError("gone"), subprocess.TimeoutExpired("JobOS", 20), {}, [], 7,
                       "the screen"):
            self.answer = answer
            self.assertEqual(self.passes(60), [], answer)
            self.assertIn("front", self.capture.feeder_command("video"))

    def test_what_is_left_out_is_promised_by_the_application_that_is_there(self):
        for answer, how in (({**self.older, "leaves_out": 1}, "plain"), (self.older, "older"),
                            ({}, "older"), (["leaves_out"], "older"), (7, "older"),
                            (OSError("broken"), "older")):
            with self.subTest(answer):
                self.answer = answer
                self.assertEqual(macos.Capture.leaves_out(self.cfg), how)

    def test_where_there_is_none_yet_the_one_that_will_be_built_counts(self):
        """`jobos setup` says what is recorded before it builds the application, and without one
        nothing is recorded."""
        Path(self.app).unlink()
        with mock.patch.object(macos, "app_dirs", lambda: (self.root / "a", self.root / "b")):
            self.assertEqual(macos.Capture.leaves_out(self.cfg), "plain")
        self.assertEqual(self.asked, 0)


@unittest.skipUnless(os.name == "posix", "a shell script stands in for the application")
class TheFeeder(unittest.TestCase):
    """The module as the program that feeds a writer: it hands the words on to the application."""

    def test_the_application_gets_the_words_behind_the_rate(self):
        with tempfile.TemporaryDirectory() as directory:
            program, noted = Path(directory, "JobOS"), Path(directory, "noted")
            program.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" >"{noted}"\nexit 5\n')
            program.chmod(0o755)
            out = types.SimpleNamespace(buffer=io.BytesIO())
            for words in ([], ["front", f"{directory}/a directory"]):
                with self.subTest(words), mock.patch.object(macos.signal, "signal"), \
                        mock.patch.object(macos.sys, "stdout", out), \
                        mock.patch.object(macos.sys, "stderr", io.StringIO()):
                    code = macos.main(["screen", str(program), "64", "48", "10", *words])
                self.assertEqual(code, macos.STOPPED)
                self.assertEqual(noted.read_text().splitlines(),
                                 ["screen", "64", "48", "10", *words])


if __name__ == "__main__":
    unittest.main()
