"""The icon in the tray of Windows: its picture in each state, its tip, its menu, and its end.

The tests run on every system against the stand-in of `icon_windows_case`. Those at the end need
Windows and start the program itself. None of them needs a taskbar, which the session of a test
runner can be without.
"""

import contextlib
import ctypes
import hashlib
import io
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos.client import icon_windows as W
from jobos.client import recorder
from tests.icon_windows_case import (LINE, MENU, OTHER, RECORDS, TASKBAR, WINDOW, Desktop, Pipe,
                                     WithDesktop, choices, pixels, show, text)

STATES = ("recording", "left_out", "paused", "cannot", "stopped")
SIDES = (16, 20, 24, 28, 32, 40, 48, 64)
"""The icon on a screen of 100, 125, 150, 175, 200, 250, 300 and 400 percent."""


def solid(state, side=16):
    """How solid each place of a picture is, by row and column."""
    return [[place[3] for place in row] for row in pixels(W.picture(state, side))]


def light(color):
    """The relative luminance of a color by WCAG 2.2."""
    red, green, blue = (part / 255 / 12.92 if part <= 10 else ((part / 255 + 0.055) / 1.055) ** 2.4
                        for part in color)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


class Pictures(unittest.TestCase):
    def test_each_state_has_a_picture(self):
        self.assertEqual(sorted(W.PICTURES), sorted(STATES))

    def test_the_shapes_tell_the_states_apart_and_not_the_colors(self):
        for side in SIDES:
            shapes = {state: solid(state, side) for state in STATES}
            for one in STATES:
                for other in STATES[:STATES.index(one)]:
                    differ = sum(abs(a - b) > 127 for row, line in zip(shapes[one], shapes[other])
                                 for a, b in zip(row, line))
                    with self.subTest(one=one, other=other, side=side):
                        self.assertGreater(differ, side * side // 16)

    def test_what_each_picture_shows(self):
        middle, full, none = 8, 255, 0
        disc, ring, barred, bars, sign = (solid(state) for state in (
            "recording", "stopped", "left_out", "paused", "cannot"))
        self.assertEqual({disc[y][x] for y in range(5, 11) for x in range(5, 11)}, {full})
        self.assertEqual({ring[y][x] for y in range(6, 10) for x in range(6, 10)}, {none})
        for shape in (disc, ring, barred):
            self.assertEqual(shape[middle][2], full, "at the left edge of the round")
            self.assertEqual(shape[0][0], none)
        # The bar crosses the ring from one side to the other, and leaves both halves open.
        self.assertEqual({barred[at][at] for at in range(4, 12)}, {full})
        self.assertEqual((barred[5][10], barred[10][5]), (none, none))
        # Two bars with a gap between them.
        row = bars[middle]
        self.assertEqual((row[4], row[5], row[7], row[8], row[10], row[11]),
                         (full, full, none, none, full, full))
        # A triangle that stands on its side, with an exclamation mark left open in it.
        self.assertGreater(sum(sign[13]), 2 * sum(sign[4]))
        column = [sign[y][middle] for y in range(16)]
        self.assertEqual((column[3], column[8], column[10], column[12], column[14]),
                         (full, none, full, none, full))

    def test_no_picture_reaches_out_of_its_square(self):
        """A shape that is cut off at the edge looks like another one."""
        for state in STATES:
            for side in SIDES:
                rows = solid(state, side)
                self.assertEqual(len(rows), side)
                self.assertFalse(any(rows[0]) or any(rows[-1]), (state, side))
                self.assertFalse(any(row[0] or row[-1] for row in rows), (state, side))

    def test_each_color_can_be_seen_on_a_light_and_on_a_dark_taskbar(self):
        """Three to one is what WCAG 2.2 asks of a picture that says something (1.4.11)."""
        for state in STATES:
            (color,) = {place[:3] for row in pixels(W.picture(state, 16)) for place in row}
            for taskbar in ((243, 243, 243), (32, 32, 32)):
                dark, bright = sorted((light(color), light(taskbar)))
                with self.subTest(state=state, color=color, taskbar=taskbar):
                    self.assertGreaterEqual((bright + 0.05) / (dark + 0.05), 3)


class InTheTray(WithDesktop):
    def test_nothing_stands_in_the_tray_before_the_first_line(self):
        self.face()
        self.desktop.explorer_starts()
        self.desktop.tell(W.TIMER, 1)
        self.work()
        self.assertEqual((self.desktop.tray, self.pipe.of("place")), ({}, []))

    def test_each_state_is_shown_by_the_one_icon_with_its_sentence_as_the_tip(self):
        self.face()
        for state in STATES:
            self.lines(show(state, [f"This is {state}.", "", []], ["Pause", "pause", []]))
            picture, tip = self.desktop.icon
            self.assertEqual(picture, pixels(W.picture(state, 16)))
            self.assertEqual(tip, f"This is {state}.")
        self.assertEqual(self.pipe.of("place"), [True], "said once")

    def test_the_picture_has_the_size_that_the_scale_of_the_taskbars_screen_asks_for(self):
        for scale, side in ((96, 16), (120, 20), (144, 24), (192, 32)):
            self.desktop = Desktop()
            self.desktop.scale = scale
            self.face()
            self.lines(show())
            self.assertEqual(len(self.desktop.icon[0]), side)
        # Windows tells a program the true scale only once it has said that it goes by it.
        self.assertEqual(self.desktop.calls[0][0], "SetProcessDpiAwarenessContext")
        self.assertEqual(self.desktop.calls[0][1], (-4,), "each screen by its own scale")

    def test_a_screen_reader_says_how_things_stand_and_no_state_that_has_passed(self):
        self.face()
        self.lines(show(), show("paused", ["JobOS is paused.", "", []]))
        self.assertEqual(self.desktop.heard(), " JobOS is paused.")
        self.desktop.explorer_ends()
        self.desktop.explorer_starts()
        self.work()
        self.lines(show("cannot", ["The recorder has not said anything since 14:12.", "", []]))
        self.assertEqual(self.desktop.heard(), " The recorder has not said anything since 14:12.")

    def test_a_tip_that_is_too_long_ends_at_the_end_of_a_word(self):
        self.face()
        for longest in ("word " * 24 + "endings", "word " * 24 + "ends\U0001F600\U0001F600"[:5]):
            self.lines(show("cannot", [longest, "", []]))
            self.assertEqual(self.desktop.icon[1], longest)
        for longer in ("word " * 24 + "endings1", "word " * 24 + "ends\U0001F600\U0001F600"):
            self.lines(show("cannot", [longer, "", []]))
            self.assertEqual(self.desktop.icon[1], ("word " * 24).strip() + "\u2026")

    def test_the_icon_is_there_again_when_explorer_has_started_anew(self):
        """Explorer forgets every icon at its end, and tells each window at its next start."""
        self.face()
        self.lines(show("paused", ["JobOS is paused until 14:45. Nothing is recorded.", "", []]))
        self.desktop.explorer_ends()
        self.desktop.explorer_starts()
        self.work()
        picture, tip = self.desktop.icon
        self.assertEqual(picture, pixels(W.picture("paused", 16)))
        self.assertEqual(tip, "JobOS is paused until 14:45. Nothing is recorded.")

    def test_another_scale_of_the_screen_draws_the_icon_anew(self):
        """Windows 11 says then that the display has changed. Windows 10 says it in the same words
        as a new taskbar, although the icon is still there."""
        for message in (0x7E, 0xC0DE):      # WM_DISPLAYCHANGE and TaskbarCreated
            self.face()
            self.lines(show())
            self.desktop.scale = 192
            self.desktop.tell(message, 32, 0x04380780)
            self.work()
            self.assertEqual(self.desktop.icon[0], pixels(W.picture("recording", 32)))
            self.assertEqual(self.desktop.handles, {}, "Windows has a limited number of them")
            self.assertEqual(self.pipe.of("place"), [True])

    def test_a_taskbar_that_takes_its_new_scale_late_is_seen_at_the_next_look(self):
        self.face()
        self.lines(show())
        self.desktop.tell(0x7E, 32, 0x04380780)
        self.work()
        self.desktop.scale = 144
        self.desktop.tell(W.TIMER, 1)
        self.work()
        self.assertEqual(len(self.desktop.icon[0]), 24)

    def test_without_a_taskbar_there_is_no_place_until_there_is_one(self):
        """At a login the icon can be started before the taskbar is there."""
        self.desktop.taskbar = False
        self.face()
        self.lines(show())
        self.assertEqual(self.pipe.of("place"), [False])
        self.desktop.explorer_starts()
        self.work()
        self.assertEqual(self.desktop.icon[1], RECORDS)
        self.assertEqual(self.pipe.of("place"), [False, True])

    def test_an_icon_that_the_taskbar_did_not_take_is_offered_again(self):
        """A taskbar that is busy at that moment takes none and says nothing later."""
        self.desktop.taskbar = False
        self.face()
        self.lines(show())
        self.desktop.taskbar = True
        self.desktop.tell(W.TIMER, 1)
        self.work()
        self.assertEqual(self.desktop.icon[1], RECORDS)
        self.assertEqual(self.pipe.of("place"), [False, True])

    def test_an_icon_that_is_in_the_tray_is_left_alone(self):
        self.face()
        self.lines(show())
        before = len(self.desktop.called("Shell_NotifyIconW"))
        for _ in range(3):
            self.desktop.tell(W.TIMER, 1)
            self.desktop.tell(0x7E, 32, 0x04380780)     # another resolution, and the same scale
        self.work()
        self.assertEqual(len(self.desktop.called("Shell_NotifyIconW")), before)

    def test_what_the_face_does_not_answer_is_left_to_windows(self):
        self.face()
        with mock.patch.object(self.desktop, "DefWindowProcW", return_value=4711):
            self.assertEqual(self.desktop.receive(0x5150, 0x11, 0, 0), 4711)


class TheMenu(WithDesktop):
    def test_either_button_and_the_keyboard_open_it(self):
        """The right button and Shift+F10 come as WM_CONTEXTMENU. The left one and Enter come as
        NIN_SELECT, in the overflow of Windows 11, or as NIN_KEYSELECT."""
        for event in (0x7B, 0x400, 0x401):
            self.face()
            self.lines(show("recording", *MENU))
            self.desktop.click(event)
            self.work()
            self.assertEqual(len(self.desktop.opened), 1, hex(event))
            self.assertEqual(self.pipe.of("chosen"), ["open"])

    def test_what_else_the_mouse_does_with_the_icon_opens_nothing(self):
        """Each button comes three times: it goes down, it goes up, and then what that means. A
        mouse that passes and a word of the system that goes are told as well."""
        self.face()
        self.lines(show("recording", *MENU))
        for event in (0x200, 0x201, 0x202, 0x203, 0x204, 0x205, 0x402, 0x403, 0x404, 0x406, 0x407):
            self.desktop.click(event)
        self.work()
        self.assertEqual((self.desktop.opened, self.pipe.of("chosen")), ([], []))

    def test_it_opens_at_the_icon(self):
        """Also on a screen at the left of the main one or above it, where places are negative."""
        for place in ((1455, 932), (-3, 1070), (700, -12), (0, 0)):
            self.face()
            self.lines(show("recording", *MENU))
            self.desktop.click(0x7B, *place)
            self.work()
            self.assertEqual(self.desktop.opened, [place])

    def test_it_has_every_item_in_its_order_with_the_menus_below(self):
        self.assertEqual(self.menu(), [
            RECORDS, LINE,
            ["Pause", "For 5 minutes", "For an hour", "Until I resume"],
            "Leave out Firefox from now on",
            ["What is left out", "Record Signal again",
             "1Password, KeePassXC and 10 more, which JobOS brings", LINE, "The sound goes on."],
            ["Delete the last minutes", "Whole recordings go. It cannot be undone.",
             "Delete the last 5 minutes"],
            LINE, "Open the page of today"])
        self.assertEqual(self.desktop.menus, {}, "Windows has a limited number of them")

    def test_what_is_chosen_is_told_by_its_key(self):
        for path, key in choices(MENU):
            self.menu(lambda: path)
            self.assertEqual(self.pipe.of("chosen"), ["open", key])

    def test_a_menu_that_is_closed_chooses_nothing(self):
        self.menu(lambda: None)
        self.assertEqual(self.pipe.of("chosen"), ["open"])
        self.assertEqual(self.desktop.called("AllowSetForegroundWindow"), [])

    def test_the_page_may_come_to_the_front(self):
        """Another process opens it. On Windows 11 the browser stayed behind the window in front
        without this, and also where the task bar was given the keyboard."""
        items = [["3 tasks are yours", "tasks", []], *MENU]
        for path, key in choices(items):
            allowed = []

            def answer(line):
                if line == {"chosen": key}:
                    allowed.append((self.desktop.called("AllowSetForegroundWindow"),
                                    self.desktop.front))
            self.menu(lambda: path, items, answer=answer)
            self.assertEqual(allowed, [([(0xFFFFFFFF,)], WINDOW) if key in ("page", "tasks") else
                                       ([], TASKBAR)], "before the other process is told")

    def test_it_opens_again_after_a_choice(self):
        self.menu(lambda: ["Open the page of today"])
        for _ in range(2):
            self.desktop.click()
            self.work()
        self.assertEqual(self.pipe.of("chosen"), ["open", "page"] * 3)

    def test_it_shows_how_things_stand_when_it_opens(self):
        """What is shown can be two seconds old, and a pause can have ended since."""
        def answer(line):
            if line == {"chosen": "open"}:
                return show("paused", ["JobOS is paused until 14:45.", "", []],
                            ["Resume now", "resume", []])
        self.assertEqual(self.menu(lambda: ["Resume now"], answer=answer),
                         ["JobOS is paused until 14:45.", "Resume now"])
        self.assertEqual(self.pipe.of("chosen"), ["open", "resume"])
        self.assertEqual(self.desktop.icon[0], pixels(W.picture("paused", 16)))

    def test_it_waits_for_the_answer(self):
        """The answer takes some milliseconds, and other lines can come before it."""
        def answer(line):
            if line == {"chosen": "open"}:
                face, newest = self.pipe.face, show("paused", ["Paused.", "", []])
                late = threading.Timer(0.2, face.lines.put, [json.dumps(newest).encode()])
                late.start()
                self.addCleanup(late.join)
                return {"later": "a line of a kind that this face does not know"}
        self.assertEqual(self.menu(answer=answer), ["Paused."])

    def test_an_answer_that_says_nothing_new_opens_it_at_once(self):
        with mock.patch.object(W, "OPEN_SECONDS", 20):
            began = time.monotonic()
            self.assertEqual(self.menu()[0], RECORDS)
            self.assertLess(time.monotonic() - began, 10)

    def test_a_line_from_before_the_click_is_no_answer(self):
        def answer(line):
            if line == {"chosen": "open"}:
                return show("stopped", ["JobOS has stopped.", "", []])
        self.face(answer)
        self.lines(show("recording", *MENU))
        self.desktop.person = lambda: seen.append(self.desktop.texts())
        seen = []
        self.pipe.face.lines.put(json.dumps(show("paused", ["Paused.", "", []])).encode())
        self.desktop.click()
        self.work()
        self.assertEqual(seen, [["JobOS has stopped."]])

    def test_without_an_answer_it_opens_all_the_same(self):
        with mock.patch.object(W, "OPEN_SECONDS", 0.05):
            self.assertEqual(self.menu(answer=lambda line: None)[0], RECORDS)
        self.assertLessEqual(W.OPEN_SECONDS, 0.5, "a person takes a longer wait for a fault")

    def test_a_second_click_while_it_is_open_opens_no_other(self):
        def person():
            self.desktop.click()
            self.desktop.click(0x7B)
            self.desktop.handle_messages()
            return ["Open the page of today"]
        self.menu(person)
        self.assertEqual(len(self.desktop.opened), 1)
        self.assertEqual(self.pipe.of("chosen"), ["open", "page"])

    def test_it_stays_as_it_was_read_while_the_state_changes(self):
        """What the person clicks on is what they have read. The icon does not wait."""
        def person():
            self.pipe.face.hear(json.dumps(show("stopped", ["JobOS has stopped.", "", []],
                                                ["Start recording", "start", []])).encode())
            self.desktop.handle_messages()
            self.assertEqual(self.desktop.icon[1], "JobOS has stopped.")
            return ["Pause", "For an hour"]
        self.menu(person)
        self.assertEqual(self.pipe.of("chosen"), ["open", "pause 3600"])

    def test_an_ampersand_is_shown(self):
        """Windows takes a single one for the mark of a key, and swallows it."""
        read = self.menu(menu=[["A & B is left out.", "", []], ["Record A & B again", "x", []],
                               ["A & B", "", [["C && D", "y", []]]]])
        self.assertEqual(read, ["A & B is left out.", "Record A & B again", ["A & B", "C && D"]])

    def test_a_long_sentence_stands_on_several_lines(self):
        """A menu is as wide as its widest item, and Windows breaks none. What can be chosen is
        never on two of them, because each line would be an item."""
        sentence = ("JobOS goes by the application's own window: what another program shows of it, "
                    "such as its name in the task bar, is recorded. " * 2).strip()
        chosen = "Leave out " + "a program with a long name " * 4 + "from now on"
        first, *lines, last = self.menu(menu=[[RECORDS, "", []], [sentence, "", []],
                                              [chosen, "z", []]])
        self.assertEqual((first, last), (RECORDS, chosen))
        self.assertGreater(len(lines), 2)
        self.assertLessEqual(max(map(len, lines)), 60)
        self.assertEqual(" ".join(lines), sentence)

    def test_the_keyboard_goes_back_to_the_tray(self):
        """The face has taken it for the menu, and nobody can type into a window that is not
        seen."""
        for does in (lambda: None, lambda: ["Pause", "For an hour"]):
            self.menu(does)
            self.assertEqual(self.desktop.front, TASKBAR)

    def test_the_keyboard_stays_with_a_window_that_the_person_has_gone_to(self):
        def person():
            self.desktop.front = OTHER
        self.menu(person)
        self.assertEqual(self.desktop.front, OTHER)

    def test_the_end_closes_it(self):
        """It would stand on the screen, and the icon in the tray, without a JobOS behind it."""
        def ends():
            self.pipe.face.hear(None)

        def is_asked_to():
            self.assertTrue(W.request_stop())

        def fails():
            self.pipe.face.hear(b"no JSON\n")
        for way in (ends, is_asked_to, fails):
            def person():
                way()
                self.desktop.handle_messages()
                self.assertIsNone(self.desktop.seen, "it is still open")
            with self.subTest(way.__name__), \
                    self.assertRaises(ValueError) if way is fails else contextlib.nullcontext():
                self.menu(person)
            self.assertTrue(self.ended)
            self.assertEqual(self.desktop.menus, {})

    def test_it_does_not_open_once_the_face_ends(self):
        def ends(line):
            if line == {"chosen": "open"}:
                self.pipe.face.lines.put(None)

        def is_gone(line):
            if line == {"chosen": "open"}:
                raise BrokenPipeError(32, "The pipe has been ended")
        for answer in (ends, is_gone):
            with self.subTest(answer.__name__):
                self.assertIsNone(self.menu(answer=answer))
                self.assertTrue(self.ended)


def say(title, words, **more):
    """The line that has the face give a word of the system."""
    return {"say": {"title": title, "text": words, **more}}


class TheWordOfTheSystem(WithDesktop):
    STOPPED = "JobOS is not recording", "Nothing has been recorded since 14:12."
    AGAIN = "JobOS records again", "The pause of 30 minutes is over."
    DELETED = "JobOS has deleted it", "Deleted: what was recorded from 14:10 to 14:21."

    def test_it_is_said_with_its_title_and_its_text(self):
        self.face()
        self.lines(show("paused", *MENU), say(*self.STOPPED))
        self.assertEqual(self.desktop.said, [self.STOPPED])
        self.lines(say(*self.AGAIN), say(*self.DELETED, keep=True))
        self.assertEqual(self.desktop.said, [self.STOPPED, self.AGAIN, self.DELETED])
        self.assertEqual(self.desktop.icon, (pixels(W.picture("paused", 16)), RECORDS),
                         "the icon shows what it has shown before")
        self.assertEqual(self.pipe.of("said"), [])

    def test_one_that_is_too_long_ends_at_the_end_of_a_word(self):
        """A text of 255 letters is whole, and so is a title of 63."""
        title, words = "word " * 11 + "endings1", "word " * 49 + "0123456789"
        self.face()
        self.lines(show(), say(title, words), say(title + "x", words + "x"))
        self.assertEqual((len(title), len(words)), (63, 255))
        self.assertEqual(self.desktop.said, [
            (title, words), (("word " * 11).strip() + "\u2026", ("word " * 49).strip() + "\u2026")])

    def test_one_is_refused_while_windows_shows_none(self):
        """It shows none and keeps none while a program fills the screen, while that is locked, and
        in the first hour of a new account. Who has given the word knows whether it is true later.
        One that is, as what came of a click, waits."""
        self.face()
        self.lines(show())
        for at, state in enumerate((1, 2, 3, 4, 6, 7), 1):
            self.desktop.said.clear()
            self.desktop.shows = state
            self.lines(say(*self.STOPPED), say(*self.DELETED, keep=True))
            self.assertEqual(self.pipe.of("said"), [False] * at)
            self.desktop.tell(W.TIMER, 1)
            self.work()
            self.desktop.shows = 5
            self.assertEqual(self.desktop.said, [])
            for _ in range(2):
                self.desktop.tell(W.TIMER, 1)
                self.work()
            self.assertEqual(self.desktop.said, [self.DELETED], state)

    def test_the_same_holds_without_a_taskbar(self):
        """Windows says a word beside the icon alone."""
        self.desktop.taskbar = False
        self.face()
        self.lines(show(), say(*self.STOPPED), say(*self.DELETED, keep=True))
        self.assertEqual((self.desktop.said, self.pipe.of("said")), ([], [False]))
        self.desktop.explorer_starts()
        self.work()
        self.lines(show("paused"))
        self.assertEqual(self.desktop.said, [self.DELETED])

    def test_of_those_that_wait_under_the_same_title_the_newest_is_said(self):
        self.face()
        self.desktop.shows = 2
        later = self.DELETED[0], "Deleted: what was recorded from 14:21 to 14:26."
        failed = "JobOS has not deleted everything", "The server does not answer."
        self.lines(show(), *(say(*one, keep=True) for one in (self.DELETED, failed, later)))
        self.desktop.shows = 5
        self.desktop.tell(W.TIMER, 1)
        self.work()
        self.assertEqual(self.desktop.said, [failed, later])

    def test_one_is_given_where_windows_does_not_tell_whether_it_shows_any(self):
        self.face()
        self.desktop.shows = 0
        with mock.patch.object(self.desktop, "change", wraps=self.desktop.change) as change:
            self.lines(show(), say(*self.STOPPED))
        self.assertEqual(text(change.call_args.args[0].title), self.STOPPED[0])
        self.assertEqual(self.pipe.of("said"), [])

    def test_one_that_comes_before_any_state_is_said_as_well(self):
        """Somebody has to hear that nothing is recorded, also where the state cannot be told."""
        self.face()
        self.lines(say(*self.STOPPED))
        self.assertEqual(self.desktop.said, [self.STOPPED])
        self.assertEqual(self.desktop.icon,
                         (pixels(W.picture("cannot", 16)), "JobOS is not recording"))
        self.lines(show("recording", *MENU), say(*self.AGAIN))
        self.assertEqual(self.desktop.icon, (pixels(W.picture("recording", 16)), RECORDS))
        self.assertEqual(self.desktop.said, [self.STOPPED, self.AGAIN])


class TheName(WithDesktop):
    """Windows signs a word of the system with the name of the program that gives it, which is
    Python. It takes another name from the registry."""

    KEY = r"Software\Classes\AppUserModelId\tech.jobos.icon"

    def runs(self):
        with mock.patch.multiple(W.sys, stdin=mock.Mock(buffer=io.BytesIO()),
                                 stdout=mock.Mock(buffer=self.pipe)):
            self.assertEqual(W.main([]), 0)

    def test_windows_is_told_jobos_name_and_its_picture(self):
        self.runs()
        picture = self.state / "front" / "icon.png"
        self.assertEqual(self.registry.keys, {
            self.KEY: {"DisplayName": "JobOS", "IconUri": str(picture)}})
        self.assertEqual(self.desktop.identifier, "tech.jobos.icon")
        self.assertEqual(len(pixels(picture.read_bytes())), W.MARK)

    def test_each_copy_takes_a_name_of_its_own_and_gives_back_no_other(self):
        self.runs()
        home = os.environ["JOBOS_HOME"] = os.path.abspath("a second copy")
        self.desktop = Desktop()
        self.runs()
        suffix = hashlib.sha256(home.encode()).hexdigest()[:8]
        self.assertEqual(sorted(self.registry.keys), [self.KEY, f"{self.KEY}.{suffix}"])
        self.assertEqual(self.desktop.identifier, f"tech.jobos.icon.{suffix}")
        W.forget_name()
        self.assertEqual(list(self.registry.keys), [self.KEY])
        W.forget_name()

    def test_where_it_cannot_be_had_the_icon_is_there_all_the_same(self):
        """The titles have JobOS's name in them. An identifier alone would be shown as it is."""
        def disk():
            self.state.write_bytes(b"no directory")

        def registry():
            self.registry.refuses = True
        self.state.parent.mkdir(exist_ok=True)
        for refuses in (disk, registry):
            refuses()
            self.desktop = Desktop()
            self.runs()
            self.assertIsNone(self.desktop.identifier, refuses.__name__)
            self.state.unlink(missing_ok=True) if refuses is disk else None


class TheLastKey(WithDesktop):
    def test_its_age_is_told_every_fifteen_seconds(self):
        self.face()
        self.assertEqual(self.desktop.timer, 15_000)
        for ticks, key, age in ((5_003_200, 5_000_000, 3.2), (5_000_000, 5_000_000, 0.0),
                                ((1 << 32) + 500, (1 << 32) - 1000, 1.5)):
            self.desktop.ticks, self.desktop.last_key = ticks, key
            self.desktop.tell(W.TIMER, 1)
            self.work()
            self.assertEqual(self.pipe.said[-1], {"idle": age})
        self.assertEqual(len(self.pipe.said), 3)

    def test_nobody_is_taken_for_away_where_windows_does_not_tell_it(self):
        """An age from before would go on to count, and one above ten minutes says that nobody is
        there."""
        self.desktop.last_key = None
        self.face()
        self.desktop.tell(W.TIMER, 1)
        self.work()
        self.assertEqual(self.pipe.said, [{"idle": None}])


class TheEnd(WithDesktop):
    """The face ends with the process that started it, and takes its icon out of the tray: one that
    stays behind goes only when the mouse passes over it."""

    def run_with(self, lines, before=lambda: None):
        """`main` with these bytes as its standard input. Returns its exit status."""
        with mock.patch.multiple(W.sys, stdin=mock.Mock(buffer=lines),
                                 stdout=mock.Mock(buffer=self.pipe)):
            before()
            return W.main([])

    def test_it_ends_when_its_standard_input_does(self):
        lines = io.BytesIO(b"".join(json.dumps(line).encode() + b"\n" for line in (
            show("recording"), show("paused"))))
        self.assertEqual(self.run_with(lines), 0)
        shown = self.desktop.called("Shell_NotifyIconW")
        self.assertEqual(self.desktop.tray, {})
        self.assertGreaterEqual(len(shown), 3)
        self.assertEqual(self.desktop.handles, {})
        self.assertEqual(self.pipe.of("place"), [True])

    def test_a_standard_input_that_fails_has_ended_as_well(self):
        """Windows gives a reader an error where the process at the other end was killed."""
        class Broken(io.RawIOBase):
            def readable(self):
                return True

            def readinto(self, buffer):
                raise OSError(22, "Invalid argument")
        with contextlib.redirect_stderr(io.StringIO()) as said:
            self.assertEqual(self.run_with(Broken()), 0)
        self.assertEqual(said.getvalue(), "")

    def test_it_ends_when_nobody_reads_what_it_says(self):
        self.face()
        self.pipe.gone = True
        self.lines(show())
        self.assertTrue(self.ended)

    def test_it_ends_when_its_window_is_closed(self):
        self.face()
        self.lines(show())
        self.assertTrue(W.request_stop())
        self.work()
        self.assertTrue(self.ended)

    def test_there_is_nobody_to_ask_where_no_icon_runs(self):
        self.assertFalse(W.request_stop())
        self.assertEqual(self.desktop.called("PostMessageW"), [])
        with mock.patch.object(W, "WINDOWS", False):
            self.desktop.window = 0x5150
            self.assertFalse(W.request_stop())
        self.assertEqual(self.desktop.called("PostMessageW"), [])

    def test_a_line_that_cannot_be_shown_ends_it_with_an_error(self):
        """The picture before it would go on to say what is no longer so."""
        for line in (show("asleep"), {"show": {"state": "paused"}}, {"show": 5}):
            self.desktop.window = None
            self.desktop.messages = W.queue.Queue()
            lines = io.BytesIO(b"".join(json.dumps(one).encode() + b"\n" for one in (show(), line)))
            with self.subTest(line=line), self.assertRaises((KeyError, TypeError)):
                self.run_with(lines)
            self.assertEqual(self.desktop.tray, {})

    def test_such_a_line_ends_it_at_once_and_not_with_its_standard_input(self):
        self.face()
        with self.assertRaises(KeyError):
            self.lines(show("asleep"))
        self.assertTrue(self.ended)

    def test_without_a_window_it_does_not_go_on(self):
        """It would wait for messages that nobody can send it, and the icon would seem to run."""
        with mock.patch.object(self.desktop, "CreateWindowExW", return_value=None), \
                mock.patch.object(W, "last_error", return_value=8), \
                self.assertRaises(OSError) as failed:
            self.run_with(io.BytesIO())
        self.assertEqual(failed.exception.errno, 8)

    def test_without_two_pipes_it_says_how_it_is_started(self):
        said = io.StringIO()
        with mock.patch.multiple(W.sys, stdin=None, stdout=None, stderr=said):
            self.assertEqual(W.main([]), 2)
        with mock.patch.multiple(W.sys, stdin=mock.Mock(), stdout=mock.Mock(), stderr=said):
            self.assertEqual(W.main(["run"]), 2)
            with mock.patch.object(W, "WINDOWS", False):
                self.assertEqual(W.main([]), 2)
        self.assertEqual(said.getvalue().count("python -m jobos.client.icon_windows"), 3)
        self.assertEqual(self.desktop.calls, [])


class EachCopy(WithDesktop):
    def test_a_second_copy_of_jobos_has_an_icon_of_its_own(self):
        """The name of the window tells them apart, and a stop reaches the icon of its own copy."""
        self.face()
        self.assertEqual(self.desktop.kind.name, "JobOS icon")
        home = os.path.abspath("a second copy")
        os.environ["JOBOS_HOME"] = home
        suffix = hashlib.sha256(home.encode()).hexdigest()[:8]
        self.assertEqual(W.window_name(), f"JobOS icon {suffix}")
        with mock.patch.object(self.desktop, "FindWindowW", return_value=None) as asked:
            self.assertFalse(W.request_stop())
        asked.assert_called_once_with(f"JobOS icon {suffix}", None)

    def test_it_is_started_by_the_python_that_opens_no_console(self):
        python, pythonw = (os.path.join("py", name) for name in ("python.exe", "pythonw.exe"))
        with mock.patch.object(W.autostart, "_python", lambda: python):
            self.assertEqual(W.command(), [pythonw, "-P", "-B", "-m",
                                           "jobos.client.icon_windows"])


class Structures(unittest.TestCase):
    @unittest.skipUnless(ctypes.sizeof(ctypes.c_void_p) == 8, "the layout of a 64-bit Windows")
    def test_the_icon_has_the_layout_that_windows_reads(self):
        """NOTIFYICONDATAW of the Windows SDK."""
        self.assertEqual(ctypes.sizeof(W.IconData), 976)
        at = {name: getattr(W.IconData, name).offset for name, _ in W.IconData._fields_}
        self.assertEqual(at, {
            "size": 0, "window": 8, "number": 16, "flags": 20, "message": 24, "icon": 32,
            "tip": 40, "state": 296, "state_mask": 300, "info": 304, "version": 816,
            "title": 820, "info_flags": 948, "guid": 952, "balloon": 968})

    def test_a_field_for_text_holds_it_as_windows_does(self):
        icon = W.IconData()
        W.write(icon.tip, "caf\u00e9 \U0001F600")
        self.assertEqual(bytes(icon.tip)[:16], "caf\u00e9 \U0001F600".encode("utf-16-le") + b"\0\0")
        self.assertEqual(text(icon.tip), "caf\u00e9 \U0001F600")


STARTER = """\
import subprocess, sys, time
face = subprocess.Popen(sys.argv[1:], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
print(face.pid, flush=True)
time.sleep(120)
"""


@unittest.skipUnless(sys.platform == "win32", "needs Windows")
class OnWindows(unittest.TestCase):
    """The program itself. The copy of JobOS whose icon it is has its home in the test's own
    directory, so that an icon which runs in this session is neither found nor ended."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(directory.cleanup)
        change = mock.patch.dict(os.environ, {"JOBOS_HOME": str(Path(directory.name) / "home")})
        change.start()
        self.addCleanup(change.stop)
        self.addCleanup(W.forget_name)      # which is in the registry of the account
        self.env = recorder.helper_environment(dict(os.environ))

    def start(self, *before, **options):
        started = subprocess.Popen([*before, *W.command()], env=self.env, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, **options)
        self.addCleanup(started.stderr.close)
        self.addCleanup(started.stdout.close)
        self.addCleanup(started.wait, 60)
        self.addCleanup(subprocess.run, ["taskkill", "/PID", str(started.pid), "/T", "/F"],
                        capture_output=True)
        return started

    def window(self, there, seconds=30, name=None):
        """Wait until the face's window is there, or the one that is called `name`, or until it is
        gone. Whether that came true."""
        until = time.monotonic() + seconds
        find = W.function("user32", "FindWindowW", ctypes.c_void_p, ctypes.c_wchar_p,
                          ctypes.c_wchar_p)
        while bool(find(name or W.window_name(), None)) != there:
            if time.monotonic() > until:
                return False
            time.sleep(0.1)
        return True

    def test_it_ends_with_its_standard_input(self):
        face = self.start(stdin=subprocess.PIPE)
        self.assertTrue(self.window(there=True))
        face.stdin.write(json.dumps(show("paused")).encode() + b"\n")
        face.stdin.close()
        self.assertEqual(face.wait(60), 0, face.stderr.read())
        self.assertTrue(self.window(there=False))

    def test_it_ends_when_it_is_asked_to(self):
        self.assertFalse(W.request_stop())
        face = self.start(stdin=subprocess.PIPE)
        self.addCleanup(face.stdin.close)
        self.assertTrue(self.window(there=True))
        self.assertTrue(W.request_stop())
        self.assertEqual(face.wait(60), 0)
        self.assertFalse(W.request_stop())

    def test_it_ends_when_the_process_that_started_it_is_killed(self):
        starter = self.start(sys.executable, "-B", "-c", STARTER)
        self.assertTrue(starter.stdout.readline().strip().isdigit())
        self.assertTrue(self.window(there=True))
        starter.kill()
        starter.wait(60)
        self.assertTrue(self.window(there=False), "it stays in the tray of a JobOS that is gone")

    def with_an_open_menu(self):
        """A face whose menu is open, with a queue of the lines that it has said since. The click is
        told as the taskbar tells it, so this needs no taskbar."""
        face, said = self.start(stdin=subprocess.PIPE), queue.SimpleQueue()

        def read():
            for line in face.stdout:
                said.put(json.loads(line))
        reader = threading.Thread(target=read)
        reader.start()
        self.addCleanup(reader.join, 60)        # before its pipe is closed
        self.addCleanup(subprocess.run, ["taskkill", "/PID", str(face.pid), "/F"],
                        capture_output=True)
        self.addCleanup(face.stdin.close)
        self.assertTrue(self.window(there=True))
        line = json.dumps(show("recording", *MENU)).encode() + b"\n"
        face.stdin.write(line)
        face.stdin.flush()
        self.assertIn("place", said.get(timeout=30))
        self.post(W.CLICKED, 300 << 16 | 400, W.NUMBER << 16 | 0x7B)
        self.assertEqual(said.get(timeout=30), {"chosen": "open"})
        face.stdin.write(line)
        face.stdin.flush()
        self.assertTrue(self.window(there=True, name=self.OPEN_MENU))
        return face, said

    OPEN_MENU = "#32768"
    """The name by which Windows knows the window of every menu that is open."""

    def post(self, message, first, second=0):
        window = W.function("user32", "FindWindowW", ctypes.c_void_p, ctypes.c_wchar_p,
                            ctypes.c_wchar_p)(W.window_name(), None)
        W.function("user32", "PostMessageW", ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32,
                   ctypes.c_size_t, ctypes.c_ssize_t)(window, message, first, second)

    def test_the_menu_of_windows_has_the_items(self):
        self.with_an_open_menu()
        window = W.function("user32", "FindWindowW", ctypes.c_void_p, ctypes.c_wchar_p,
                            ctypes.c_wchar_p)(self.OPEN_MENU, None)
        # MN_GETHMENU
        menu = W.function("user32", "SendMessageW", ctypes.c_void_p, ctypes.c_void_p,
                          ctypes.c_uint32, ctypes.c_size_t, ctypes.c_ssize_t)(window, 0x01E1, 0, 0)
        count = W.function("user32", "GetMenuItemCount", ctypes.c_int, ctypes.c_void_p)
        below = W.function("user32", "GetSubMenu", ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int)
        name = W.function("user32", "GetMenuStringW", ctypes.c_int, ctypes.c_void_p,
                          ctypes.c_uint32, ctypes.c_wchar_p, ctypes.c_int, ctypes.c_uint32)
        state = W.function("user32", "GetMenuState", ctypes.c_uint32, ctypes.c_void_p,
                           ctypes.c_uint32, ctypes.c_uint32)

        def items(menu):
            for at in range(count(menu)):
                words = ctypes.create_unicode_buffer(200)
                name(menu, at, words, 200, 0x0400)              # MF_BYPOSITION
                inside = below(menu, at)
                yield (words.value, None if inside else bool(state(menu, at, 0x0400) & 1),
                       list(items(inside)) if inside else [])

        def wanted(items):
            for words, key, inside in items:
                yield words, None if inside else not key, list(wanted(inside))
        self.assertEqual(list(items(menu)), list(wanted(MENU)))

    def test_what_the_keyboard_chooses_there_comes_back(self):
        face, said = self.with_an_open_menu()
        for key in (0x26, 0x0D):            # the arrow up, which begins at the last item, and Enter
            self.post(0x0100, key)          # WM_KEYDOWN
        self.assertEqual(said.get(timeout=30), {"chosen": "page"})
        self.assertTrue(self.window(there=False, name=self.OPEN_MENU))
        self.assertIsNone(face.poll())

    def test_the_end_of_the_lines_closes_the_menu(self):
        face, _ = self.with_an_open_menu()
        face.stdin.close()
        self.assertEqual(face.wait(30), 0)
        self.assertTrue(self.window(there=False, name=self.OPEN_MENU))

    def test_windows_makes_an_icon_of_each_picture(self):
        make = W.function("user32", "CreateIconFromResourceEx", *W.MAKE_ICON)
        shape = (ctypes.c_uint32 * 8)()     # ICONINFO: two handles from byte 16 on
        about = W.function("user32", "GetIconInfo", ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)
        measure = W.function("gdi32", "GetObjectW", ctypes.c_int, ctypes.c_void_p, ctypes.c_int,
                             ctypes.c_void_p)
        for state in STATES:
            for side in SIDES:
                picture = W.picture(state, side)
                icon = make(picture, len(picture), 1, 0x00030000, side, side, 0)
                self.assertTrue(icon, (state, side))
                self.assertTrue(about(icon, ctypes.byref(shape)))
                colors = int.from_bytes(bytes(shape)[24:32], "little")
                bitmap = (ctypes.c_int32 * 8)()     # BITMAP: type, width, height
                self.assertTrue(measure(colors, ctypes.sizeof(bitmap), ctypes.byref(bitmap)))
                self.assertEqual(tuple(bitmap[1:3]), (side, side))


if __name__ == "__main__":
    unittest.main()
