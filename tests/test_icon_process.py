"""The process of JobOS's icon: the lines between it and the face that shows it, what it does in
each pass, the lock and the note by which others know of it, and how it ends.

The face is the other end of two pipes here, an object of the test, or a small program (`FACE`).
"""

import json
import logging
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from jobos import about, autostart, files, logfile, paths
from jobos.client import icon, pairing, watch
from jobos.client import recorder as recorder_package
from jobos.client.recorder import linux, macos, windows
from tests import zone_case
from tests.test_icon_watch import Clock

ROOT = Path(__file__).resolve().parents[1]
LINES = json.loads((ROOT / "tests" / "face_lines.json").read_text(encoding="utf-8"))
"""Lines of every kind in both directions. The programs that are a face take the same ones."""

PATIENCE = 60


def of(kind):
    """What the lines of one kind hold."""
    return [line[kind] for line in LINES if kind in line]


def menu(items):
    """The items of a menu as this program has them."""
    return tuple(icon.Item(text, key, menu(below)) for text, key, below in items)


class TheLines(unittest.TestCase):
    """`icon.Face`, with the test at the other end of its pipes."""

    def setUp(self):
        reads, self.tells = os.pipe()
        self.hears, writes = os.pipe()
        self.face = icon.Face(reads, writes)
        self.open = [self.tells, self.hears, writes, reads]
        self.addCleanup(self.close, *self.open)

    def close(self, *ends):
        for end in ends:
            if end in self.open:
                self.open.remove(end)
                os.close(end)
            if end == self.tells:
                self.face._reader.join(PATIENCE)

    def tell(self, *lines):
        os.write(self.tells, b"".join(json.dumps(line).encode() + b"\n" for line in lines))

    def heard(self):
        return [json.loads(line) for line in os.read(self.hears, 65536).splitlines()]

    def test_the_two_programs_for_a_face_take_the_same_lines(self):
        self.assertEqual({kind for line in LINES for kind in line},
                         {"show", "say", "ask", "chosen", "idle", "place", "said",
                          "notifications"})
        self.assertEqual({shown["state"] for shown in of("show")},
                         {"recording", "left_out", "paused", "cannot", "stopped"})
        for shown in of("show"):
            self.face.show(icon.Shown(shown["state"], menu(shown["menu"])))
            self.assertEqual(self.heard(), [{"show": shown}])
        for said in of("say"):
            self.face.say(said["title"], said["text"], keep="keep" in said)
            self.assertEqual(self.heard(), [{"say": said}])
        self.face.ask()
        self.assertEqual(self.heard(), [{"ask": asks} for asks in of("ask")])
        for key in of("chosen"):
            self.tell({"chosen": key})
            self.assertEqual(self.face.chosen(PATIENCE), key)
        for age in of("idle"):
            self.tell({"idle": age}, {"chosen": "open"})
            self.assertEqual(self.face.chosen(PATIENCE), "open")
            self.assertEqual(self.face.idle(), age)
        self.assertIsNone(self.face.place)
        for place in of("place"):
            self.tell({"place": place}, {"chosen": "open"})
            self.assertEqual(self.face.chosen(PATIENCE), "open")
            self.assertIs(self.face.place, place)
        self.assertFalse(self.face.refused())
        for said in of("said"):
            self.tell({"said": said}, {"chosen": "open"})
            self.assertEqual(self.face.chosen(PATIENCE), "open")
            self.assertEqual([self.face.refused(), self.face.refused()], [True, False])
        self.assertIsNone(self.face.notifications)
        for state in of("notifications"):
            self.tell({"notifications": state}, {"chosen": "open"})
            self.assertEqual(self.face.chosen(PATIENCE), "open")
            self.assertEqual(self.face.notifications, state)
            self.assertIn(state, icon.NOTIFICATIONS)

    def test_what_the_desktop_gives_with_a_click_counts_once(self):
        """A desktop of Linux alone gives it, so it is none of the lines that each face knows."""
        self.assertIsNone(self.face.token())
        self.tell({"token": "one"}, {"token": "another"}, {"chosen": "page"})
        self.assertEqual(self.face.chosen(PATIENCE), "page")
        self.assertEqual([self.face.token(), self.face.token()], ["another", None])
        self.tell({"token": 7}, {"chosen": "page"})
        self.assertEqual((self.face.chosen(PATIENCE), self.face.token()), ("page", None))

    def test_a_line_comes_in_pieces_and_two_come_in_one(self):
        os.write(self.tells, b'{"chosen": "pau')
        self.assertIsNone(self.face.chosen(0.05))
        os.write(self.tells, b'se"}\n{"chosen": "page"}\n{"cho')
        self.assertEqual([self.face.chosen(PATIENCE), self.face.chosen(PATIENCE)],
                         ["pause", "page"])

    def test_what_is_no_line_of_these_is_passed_over(self):
        os.write(self.tells, b'\n[]\n7\n"open"\n{\n\xff\n{"chosen": 7}\n{"idle": "long"}\n'
                             b'{"place": 1}\n{"notifications": true}\n{"said": 0}\n'
                             b'{"chosen": "page"}\n')
        self.assertEqual(self.face.chosen(PATIENCE), "page")
        self.assertEqual((self.face.idle(), self.face.place, self.face.notifications,
                          self.face.refused()), (None, None, None, False))

    def test_an_age_counts_for_a_minute(self):
        """A face that hangs would have the person away, or there, for good."""
        self.tell({"idle": 700}, {"chosen": "open"})
        self.face.chosen(PATIENCE)
        now = time.monotonic()
        for later, age in ((50, 700), (70, None)):
            with mock.patch.object(icon, "time", Clock(monotonic=lambda: now + later)):
                self.assertEqual(self.face.idle(), age)

    def test_the_end_of_the_face_comes_after_what_it_told(self):
        self.tell({"chosen": "pause"})
        self.close(self.tells)
        self.assertEqual(self.face.chosen(PATIENCE), "pause")
        with self.assertRaises(icon.Gone):
            self.face.chosen(PATIENCE)

    def test_what_nobody_reads_any_more_says_that_the_face_has_ended(self):
        self.close(self.hears)
        with self.assertRaises(icon.Gone):
            self.face.say("JobOS is not recording", "Nothing has been recorded since 14:12.")

    def test_a_line_that_the_pipe_takes_in_pieces_arrives_whole(self):
        written, write = [], os.write
        with mock.patch.object(icon.os, "write", lambda end, text: written.append(end) or write(
                end, text[:10])):
            self.face.say("JobOS records again", "The pause of 30 minutes is over.")
        self.assertGreater(len(written), 5)
        self.assertEqual(self.heard(), [{"say": {
            "title": "JobOS records again", "text": "The pause of 30 minutes is over."}}])


class Shows:
    """A face that is an object. It keeps what it is given, and the person chooses `keys`. The time
    goes on by as much as it is waited for."""

    def __init__(self):
        self.now, self.given, self.keys, self.age = 1000.0, [], [], 0.0
        self.asked = []             # when macOS was to ask about the notifications
        self.place = self.notifications = None
        self.kept, self.refuses, self.told = [], False, False
        self.tokens = []            # what the desktop gives with the clicks

    def show(self, shown):
        self.given.append(shown)

    def say(self, title, text, keep=False):
        self.given.append((title, text))
        self.kept += [title] * keep
        self.told |= self.refuses and not keep      # as `Face` keeps it until it is asked

    def ask(self):
        self.asked.append(self.now)

    def refused(self):
        told, self.told = self.told, False
        return told

    def idle(self):
        return self.age

    def token(self):
        return self.tokens.pop(0) if self.tokens else None

    def chosen(self, seconds):
        self.now += seconds
        return self.keys.pop(0) if self.keys else None


class Menu:
    """A stand-in for `icon_menu.Menu`."""

    def __init__(self, dirs, say):
        self.say, self.chosen, self.tokens = say, [], []
        self.now = icon.Shown("recording", (icon.Item("JobOS records."),))

    def shown(self):
        return self.now

    def choose(self, key, token=None):
        self.chosen.append(key)
        self.tokens.append(token)


class ThePasses(unittest.TestCase):
    """`icon.Icon`, whose watch says what the test has it say."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dirs = paths.prepare(paths._under(Path(tmp.name)))
        self.face, self.looks, self.word = Shows(), [], None
        for change in (mock.patch.object(icon, "time", Clock(monotonic=lambda: self.face.now)),
                       mock.patch.object(icon, "_locked", lambda: False),
                       mock.patch.object(watch.Watch, "look", self.look)):
            change.start()
            self.addCleanup(change.stop)

    def look(self, now, there):
        self.looks.append((self.face.now - 1000, there))
        return self.word() if callable(self.word) else self.word

    def made(self, menu=None):
        """An icon with a menu of this class, and without one with a menu that shows nothing."""
        with mock.patch.object(icon, "_menu", menu or (
                lambda dirs, say: mock.Mock(**{"shown.return_value": None}))):
            return icon.Icon(self.dirs, self.face)

    def passes(self, made, seconds):
        until = self.face.now + seconds
        while self.face.now < until:
            made.step()

    def test_the_watch_looks_every_fifteen_seconds_from_the_start(self):
        self.passes(self.made(), 60)
        self.assertEqual(self.looks, [(0, True), (15, True), (30, True), (45, True)])

    def test_a_click_makes_no_look_and_holds_none_up(self):
        made = self.made()
        self.face.keys = ["page"] * 5
        self.passes(made, 31)
        self.assertEqual([at for at, _there in self.looks], [0, 15, 30])

    def test_the_watch_is_told_whether_somebody_is_there(self):
        made = self.made()
        for age, locked, dark, there in (
                (599.0, False, False, True), (600.0, False, False, False),
                (None, False, False, True), (0.0, True, False, False),
                (29.0, False, True, True), (30.0, False, True, False)):
            self.looks.clear()
            self.face.age = age
            with (mock.patch.object(icon, "_locked", lambda: locked),
                  mock.patch.object(watch, "says_dark", lambda *_: dark)):
                self.passes(made, 15)
            self.assertEqual([one for _at, one in self.looks], [there])

    def test_what_the_watch_says_is_given_to_the_face(self):
        made = self.made()
        self.word = watch.Word("JobOS is still paused", "Choose Resume now.")
        self.passes(made, 15)
        self.word = None
        self.passes(made, 60)
        self.assertEqual(self.face.given, [("JobOS is still paused", "Choose Resume now.")])

    def test_a_word_that_was_not_shown_goes_back_to_the_watch(self):
        """It is the watch that knows whether it is still true later. What came of a click is, so
        the face keeps that."""
        made = self.made(Menu)
        self.word, back = watch.Word("JobOS is not recording", "Nothing."), []
        with mock.patch.object(watch.Watch, "take_back", lambda one: back.append(self.face.now)):
            self.passes(made, 30)
            self.assertEqual(back, [])
            self.face.refuses = True
            made.menu.say("JobOS has deleted it", "Deleted.")
            self.passes(made, 30)
        self.assertEqual(len(back), 2)
        self.assertEqual(self.face.kept, ["JobOS has deleted it"])

    def test_a_fault_in_the_watch_ends_nothing_and_is_noted_once(self):
        """If it ended the process, another one would begin to count anew each time."""
        def fault():
            raise KeyError(f"at {self.face.now}")

        def another():
            raise ValueError("another one")

        made = self.made()
        with self.assertLogs("jobos.icon", logging.ERROR) as logged:
            for self.word in (fault, another, fault):
                self.passes(made, 60)
        self.assertEqual(len(logged.output), 2)
        self.assertIn("KeyError: 'at 1000.0'", logged.output[0])
        self.assertIn("ValueError: another one", logged.output[1])
        self.assertEqual(len(self.looks), 12)

    def test_a_menu_is_shown_when_it_changes_and_no_longer_than_two_seconds_later(self):
        made = self.made(Menu)
        first = made.menu.now
        self.passes(made, 60)
        self.assertEqual(self.face.given, [first])
        made.menu.now = icon.Shown("paused", first.menu)
        self.passes(made, 2)
        self.assertEqual(self.face.given, [first, made.menu.now])

    def test_a_menu_that_is_about_to_be_seen_is_shown_anew(self):
        """The face waits for it, also where nothing has changed."""
        made = self.made(Menu)
        made.step()
        self.face.keys = ["open"]
        made.step()
        self.assertEqual(len(self.face.given), 1)
        made.step()
        self.assertEqual(self.face.given, [made.menu.now] * 2)
        self.passes(made, 30)
        self.assertEqual(len(self.face.given), 2)

    def test_what_is_chosen_goes_to_the_menu_which_can_say_something(self):
        made = self.made(Menu)
        self.face.keys = ["pause 1800", "open"]
        self.passes(made, 10)
        self.assertEqual(made.menu.chosen, ["pause 1800", "open"])
        made.menu.say("The page does not open", "Try it again.")
        self.assertIn(("The page does not open", "Try it again."), self.face.given)

    def test_a_click_comes_to_the_menu_with_what_the_desktop_gave_for_it(self):
        """A desktop can give it before its menu opens, so the opening does not take it."""
        made = self.made(Menu)
        self.face.keys, self.face.tokens = ["open", "page", "pause"], ["a-token"]
        self.passes(made, 6)
        self.assertEqual((made.menu.chosen, made.menu.tokens),
                         (["open", "page", "pause"], [None, "a-token", None]))

    def test_a_menu_that_fails_ends_nothing_and_the_picture_stays_as_it_is(self):
        class Fails(Menu):
            fails = ()

            def shown(self):
                if "shown" in self.fails:
                    raise KeyError("a fault in the menu")
                return super().shown()

            def choose(self, key, token=None):
                super().choose(key)
                if "choose" in self.fails:
                    raise OSError(24, "too many files")

        made = self.made(Fails)
        first = made.menu.now
        made.step()
        made.menu.now = icon.Shown("paused", first.menu)
        with self.assertLogs("jobos.icon", logging.ERROR) as logged:
            made.menu.fails = ("shown",)
            self.face.keys = ["open"]
            made.step()                             # it fails once
            made.menu.fails = ()
            self.passes(made, 2)
            self.assertEqual(self.face.given, [first, made.menu.now])
            made.menu.fails = ("shown", "choose")   # and now at every step
            made.menu.now = first
            self.word = watch.Word("JobOS is not recording", "Nothing has been recorded.")
            self.face.keys = ["pause 300", "resume"]
            self.passes(made, 30)
        self.assertEqual(self.face.given[2:], [("JobOS is not recording",
                                                "Nothing has been recorded.")] * 2)
        self.assertEqual(made.menu.chosen, ["open", "pause 300", "resume"])
        self.assertEqual(len(logged.output), 2)
        self.assertIn("KeyError: 'a fault in the menu'", logged.output[0])
        self.assertIn("too many files", logged.output[1])

    def test_a_face_that_ends_while_the_menu_speaks_ends_the_process(self):
        def speaks(menu):
            raise icon.Gone

        made = self.made(Menu)
        with mock.patch.object(Menu, "shown", speaks), self.assertRaises(icon.Gone):
            made.step()

    def test_the_menu_is_the_one_of_icon_menu(self):
        """On a computer that is not paired. A pause is a file there too."""
        made = icon.Icon(self.dirs, self.face)
        made.step()
        [first] = self.face.given
        self.assertEqual((first.state, first.menu[0].text),
                         ("stopped", "JobOS has stopped. Nothing is recorded."))
        self.face.keys = ["pause 300"]
        made.step()
        self.assertRegex(pairing.whose_pause(self.dirs), r"\Auntil \d+ since \d+\Z")
        made.menu.say("The page does not open", "Try it again.")
        self.assertIn(("The page does not open", "Try it again."), self.face.given)

    def test_a_pass_names_the_times_of_the_zone_that_the_computer_has_by_then(self):
        class Names(Menu):
            def shown(self):
                return icon.Shown("paused", (icon.Item(zone_case.shown()),))

        with zone_case.journey() as travels:
            made = self.made(Names)
            made.step()
            travels()
            made.step()
        self.assertEqual([shown.menu[0].text for shown in self.face.given],
                         [zone_case.BEFORE, zone_case.AFTER])

    def test_macos_asks_once_jobos_has_recorded_for_a_while_and_only_then(self):
        """Until then the person can still be answering what macOS asks about the recording. The
        last of that offers to quit JobOS, and the question about the notifications would be gone
        with the icon."""
        made = self.made(Menu)
        self.face.notifications = "unasked"
        self.passes(made, 89)
        self.assertEqual(self.face.asked, [])
        self.passes(made, 600)
        self.assertEqual(self.face.asked, [1090.0], "and it is told once")

    def test_the_while_begins_anew_where_nothing_is_recorded(self):
        made = self.made(Menu)
        self.face.notifications = "unasked"
        records = made.menu.now
        for state in ("stopped", "cannot", "paused"):
            with self.subTest(state):
                made.menu.now = records
                self.passes(made, 60)
                made.menu.now = icon.Shown(state, ())
                self.passes(made, 60)
                self.assertEqual(self.face.asked, [])
        made.menu.now, began = icon.Shown("left_out", ()), self.face.now
        self.passes(made, 45)
        made.menu.now = records
        self.passes(made, 60)
        self.assertEqual(self.face.asked, [began + 90])

    def test_where_macos_has_asked_or_asks_nobody_nothing_is_asked(self):
        for state in ("asked", "allowed", "refused", None):
            with self.subTest(state):
                self.face.notifications = state
                self.passes(self.made(Menu), 200)
                self.assertEqual(self.face.asked, [])

    def test_it_says_in_a_file_what_it_is(self):
        made = self.made()
        made.step()
        said = icon.told(self.dirs)
        self.assertEqual((said["pid"], said["jobos"], said["place"], said["notifications"]),
                         (os.getpid(), about.version(), None, None))
        for name, value in (("place", False), ("notifications", "asked")):
            setattr(self.face, name, value)
            with mock.patch.object(icon.files, "write_json", wraps=files.write_json) as written:
                self.passes(made, 30)
            self.assertEqual(written.call_count, 1)
            self.assertEqual(icon.told(self.dirs)[name], value)

    def test_a_disk_that_is_full_ends_nothing(self):
        made = self.made()
        with mock.patch.object(icon.files, "write_json", side_effect=OSError(28, "full")):
            self.passes(made, 30)
        self.assertEqual(icon.told(self.dirs), {})
        made.step()
        self.assertEqual(icon.told(self.dirs)["pid"], os.getpid())


class TheScreen(unittest.TestCase):
    def test_each_system_says_whether_it_is_locked(self):
        for system, module, name, answers in (
                ("darwin", macos, "session_state",
                 {(True, False): False, (True, True): True, (False, False): True}),
                ("win32", windows, "session_state", {(True, False): False, (True, True): True}),
                ("linux", linux, "local_session",
                 {("2", "x11", False): False, ("2", "wayland", True): True,
                  ("", "", False): True})):
            for answer, locked in answers.items():
                with self.subTest(system, answer=answer), \
                        mock.patch.object(autostart, "_system", lambda: system), \
                        mock.patch.object(module, name, lambda: answer):
                    self.assertIs(icon._locked(), locked)

    def test_the_recorder_never_waits_for_the_icon(self):
        """Nothing in its code names the icon's module or one of its files."""
        named = re.compile(r"import .*\bicon|client[./]icon|icon\.(lock|json)")
        for path in Path(recorder_package.__file__).parent.glob("*.py"):
            with self.subTest(path.name):
                self.assertIsNone(named.search(path.read_text(encoding="utf-8")))


FACE = """
import sys, time

with open(sys.argv[1], "a") as heard:
    print('{"place": true}', flush=True)
    if sys.argv[2:] != ["ends"]:
        for line in sys.stdin:
            heard.write(line)
        time.sleep(0.5)
    heard.write("the end\\n")
"""
"""A program that is a face. It writes down what it hears, and ends a moment after its input. The
icon is not gone before it: an update cannot replace a program that runs."""

ICON = """
import sys, types
from jobos import autostart
from jobos.client import icon, icon_menu

words = sys.argv[2:]
sys.modules["jobos.client.icon_of_the_test"] = types.SimpleNamespace(command=lambda: words)
icon._FACES = {autostart._system(): {
    "started": lambda: icon._started("icon_of_the_test"),
    "the application": icon._of_the_application}[sys.argv[1]]}


class Menu:
    def __init__(self, dirs, say):
        self.say = say

    def shown(self):
        print("a line that a module prints")
        return icon.Shown("recording", ())

    def choose(self, key, token=None):
        if key == "a program":
            self.program = icon_menu._Program(["a_module"])
        self.say(key, "was chosen")


if sys.argv[1] == "the application":
    icon._menu = Menu
sys.exit(icon.run())
"""
"""`jobos client icon run` on a system whose face is the one of the test."""


class TheProcess(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(files.patiently, tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.heard = self.tmp / "heard"

    def start(self, home="a copy", way="started", face=("-c", FACE), more=(), **streams):
        words = [sys.executable, "-B", *face, str(self.heard), *more] if face else []
        env = {**os.environ, "JOBOS_HOME": str(self.tmp / home)}
        process = subprocess.Popen(
            [sys.executable, "-B", "-c", ICON, way, *words], cwd=ROOT, env=env,
            stderr=subprocess.PIPE, text=True, **streams)
        self.addCleanup(self.end, process)
        return process

    def end(self, process):
        if process.poll() is None:
            process.kill()
        process.wait()
        for stream in (process.stdin, process.stdout, process.stderr):
            if stream is not None:
                stream.close()

    def dirs(self, home="a copy"):
        return paths._under(self.tmp / home)

    def until(self, holds):
        """Wait until something holds."""
        end = time.monotonic() + PATIENCE
        while not holds():
            self.assertLess(time.monotonic(), end, "it never came to that")
            time.sleep(0.02)

    def comes_up(self, home="a copy"):
        """Wait until the icon of this copy runs and its face has told of the place."""
        self.until(lambda: icon.runs(self.dirs(home))
                   and icon.told(self.dirs(home)).get("place") is True)

    def has_ended(self, process):
        """Its status, and what it printed."""
        _, said = process.communicate(timeout=PATIENCE)
        return process.returncode, said

    @unittest.skipIf(sys.platform == "win32", "Windows has no signal that asks a program to end")
    def test_it_ends_well_when_it_is_told_to_and_its_face_with_it(self):
        self.assertIs(icon.runs(self.dirs()), False, "no icon has ever run here")
        for number in (signal.SIGTERM, signal.SIGINT):
            process = self.start()
            self.comes_up()
            self.assertEqual(icon.told(self.dirs())["pid"], process.pid)
            process.send_signal(number)
            process.wait(PATIENCE)
            self.assertTrue(self.heard.read_text(encoding="utf-8").endswith("the end\n"))
            self.assertEqual(self.has_ended(process), (0, ""))
            self.assertIs(icon.runs(self.dirs()), False)
            self.assertEqual(icon.told(self.dirs()), {})
            self.heard.unlink()

    def test_an_icon_that_is_killed_leaves_every_file_as_it_was(self):
        def held():
            home = self.tmp / "a copy"
            return {path.relative_to(home): path.read_bytes() for path in home.rglob("*")
                    if path.is_file() and path.name != icon.LOCK}

        process = self.start()
        self.comes_up()
        before = held()
        process.kill()
        process.communicate()
        self.assertIs(icon.runs(self.dirs()), False)
        self.assertEqual(held(), before)
        self.until(lambda: self.heard.read_text(encoding="utf-8").endswith("the end\n"))
        self.start()
        self.comes_up()

    def test_a_second_icon_of_the_same_copy_ends_at_once_and_one_of_another_copy_does_not(self):
        first = self.start()
        self.comes_up()
        note = icon.told(self.dirs())
        self.assertEqual(self.has_ended(self.start()),
                         (1, "jobos: JobOS's icon runs already.\n"))
        self.assertEqual(icon.told(self.dirs()), note)
        other = self.start("another copy")
        self.comes_up("another copy")
        self.assertEqual((first.poll(), other.poll()), (None, None))

    def test_it_ends_with_an_error_when_its_face_has_ended(self):
        """What started it starts it again then."""
        self.assertEqual(self.has_ended(self.start(more=["ends"])),
                         (1, "jobos: the program that shows JobOS's icon has ended.\n"))
        self.assertEqual(icon.told(self.dirs()), {})

    def test_where_no_program_can_be_the_face_it_ends_well(self):
        """Another start would end in the same way."""
        self.assertEqual(self.has_ended(self.start(face=())),
                         (0, "jobos: This computer has no program that can show JobOS's icon.\n"))
        self.assertIs(icon.runs(self.dirs()), False)

    def test_as_the_child_of_the_application_it_has_its_lines_for_itself(self):
        """What a module prints goes into the log, and not between the lines to the application."""
        process = self.start(way="the application", face=(), stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE)
        self.assertEqual(json.loads(process.stdout.readline()),
                         {"show": {"state": "recording", "menu": []}})
        process.stdin.write('{"chosen": "page"}\n')
        process.stdin.flush()
        self.assertEqual(json.loads(process.stdout.readline()),
                         {"say": {"title": "page", "text": "was chosen", "keep": True}})
        self.assertIs(icon.runs(self.dirs()), True)
        process.stdin.close()
        process.stdin = None
        said, printed = process.communicate(timeout=PATIENCE)
        self.assertEqual((process.returncode, said), (1, ""))
        self.assertIn("a line that a module prints\n", printed)
        self.assertIn("the program that shows JobOS's icon has ended", printed)

    def test_what_a_click_has_started_goes_to_its_end_without_the_icon(self):
        """As a deletion does, or a browser. That the signal of the system goes to the icon alone is
        for its entry to say (`tests/test_icon_autostart.py`)."""
        (self.tmp / "a_module.py").write_text(
            "import pathlib, time\n"
            "here = pathlib.Path(__file__).parent\n"
            "(here / 'begun').touch()\n"
            "while not (here / 'the icon has ended').exists():\n"
            "    time.sleep(0.02)\n"
            "(here / 'done').touch()\n", encoding="utf-8")
        for number, end in enumerate((lambda icon: icon.stdin.close(), lambda icon: icon.kill())):
            with self.subTest(number), \
                    mock.patch.dict(os.environ, {"PYTHONPATH": str(self.tmp)}):
                for name in ("begun", "the icon has ended", "done"):
                    (self.tmp / name).unlink(missing_ok=True)
                process = self.start(way="the application", face=(), stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE)
                process.stdin.write('{"chosen": "a program"}\n')
                process.stdin.flush()
                self.until((self.tmp / "begun").exists)
                end(process)
                process.wait(PATIENCE)
                (self.tmp / "the icon has ended").touch()
                self.until((self.tmp / "done").exists)

    def test_no_application_is_at_the_other_end_of_a_terminal(self):
        for stdin in (None, mock.Mock(isatty=lambda: True)):
            with mock.patch.object(sys, "stdin", stdin), \
                    self.assertRaisesRegex(autostart.Unsupported, "`jobos client icon on`"):
                icon._of_the_application()


class ItsFace(unittest.TestCase):
    """A face that this program has started."""

    def started(self, words):
        module = types.SimpleNamespace(command=lambda: words)
        with mock.patch.dict(sys.modules, {"jobos.client.icon_of_the_test": module}):
            return icon._started("icon_of_the_test")

    def test_it_ends_when_the_icon_closes_it(self):
        face = self.started([sys.executable, "-c", "import sys; sys.stdin.read()"])
        self.assertIsNone(face._process.poll())
        face.close()
        self.assertEqual(face._process.returncode, 0)

    def test_one_that_does_not_end_is_ended(self):
        face = self.started([sys.executable, "-c", "import time; time.sleep(5)"])
        with mock.patch.object(icon, "END_SECONDS", 0.1):
            face.close()
        self.assertNotEqual(face._process.returncode, 0)

    def test_why_it_has_ended_is_in_the_log_of_an_icon_without_a_terminal(self):
        """Such an icon has no standard error that its face could take over."""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "icon.log"
            log = logfile.Log(path)
            self.addCleanup(log.close)
            with mock.patch.object(sys, "stderr", log):
                print("before it", file=log)
                face = self.started([sys.executable, "-c", (
                    "import sys; sys.stdin.read(); sys.exit('a fault')")])
                print("while it runs", file=log)
                self.assertEqual(os.listdir(directory), ["icon.log"])
                face.close()
            self.assertEqual(path.read_text("utf-8"), "before it\nwhile it runs\na fault\n")
            log.close()

    def test_in_a_terminal_it_prints_there(self):
        with mock.patch.object(icon.subprocess, "Popen", side_effect=OSError) as popen, \
                self.assertRaises(OSError):
            self.started([sys.executable])
        self.assertIsNone(popen.call_args.kwargs["stderr"])

    def test_without_a_program_there_is_none(self):
        with self.assertRaises(icon.NoFace):
            self.started([])

    def test_that_of_windows_is_such_a_program(self):
        with mock.patch.object(icon, "_started") as started:
            self.assertIs(icon._FACES["win32"](), started.return_value)
        started.assert_called_once_with("icon_windows")


if __name__ == "__main__":
    unittest.main()
