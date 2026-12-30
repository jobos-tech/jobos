"""The icon in the panel of a Linux desktop: its picture for each state, and that it is there.

The pictures are looked at place by place, on every system. The rest runs the face as a program on
a bus of the tests' own (`tests/icon_linux_case.py`).
"""

import itertools
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos.client import icon_linux
from tests import icon_linux_case as case

STATES = ("recording", "left_out", "paused", "cannot", "stopped")

DARK, LIGHT = (43, 43, 43), (246, 245, 244)
"""The colors of a dark and of a light panel."""


def light(color):
    """The relative luminance of a color, by the definition of the contrast that WCAG has."""
    parts = [part / 255 for part in color]
    red, green, blue = (part / 12.92 if part <= .03928 else ((part + .055) / 1.055) ** 2.4
                        for part in parts)
    return .2126 * red + .7152 * green + .0722 * blue


class Pictures(unittest.TestCase):
    def covered(self, state, side=100):
        """How much of a place the shape covers, from 0 to 255: `covered(...)(x, y)` with x and y
        from 0 to 1, to the right and down."""
        data = icon_linux.picture(state, side)
        return lambda x, y: data[4 * (int(y * side) * side + int(x * side))]

    def shape(self, state, inside, outside):
        covered = self.covered(state)
        for place in inside:
            self.assertEqual(covered(*place), 255, (state, place))
        for place in (*outside, (.02, .02), (.98, .02), (.02, .98), (.98, .98)):
            self.assertEqual(covered(*place), 0, (state, place))

    def test_it_records_a_filled_disc(self):
        self.shape("recording", [(.5, .5), (.2, .5), (.8, .5), (.5, .2), (.5, .8)],
                   [(.15, .15), (.85, .85)])

    def test_something_is_left_out_a_ring_with_a_bar_across_it(self):
        self.shape("left_out", [(.13, .5), (.87, .5), (.5, .13), (.5, .87),
                                (.5, .5), (.3, .7), (.7, .3), (.14, .86), (.86, .14)],
                   [(.3, .3), (.7, .7), (.5, .3), (.5, .7)])

    def test_it_is_paused_two_bars(self):
        self.shape("paused", [(.3, .5), (.7, .5), (.3, .2), (.7, .8)],
                   [(.5, .5), (.5, .2), (.5, .8), (.1, .5), (.9, .5), (.3, .05), (.7, .95)])

    def test_it_cannot_record_an_exclamation_mark_in_a_triangle(self):
        self.shape("cannot", [(.5, .2), (.1, .88), (.9, .88), (.35, .7), (.65, .7), (.5, .67)],
                   [(.5, .4), (.5, .55), (.5, .76), (.2, .3), (.8, .3), (.5, .97)])

    def test_it_has_stopped_an_empty_ring(self):
        self.shape("stopped", [(.13, .5), (.87, .5), (.5, .13), (.5, .87)],
                   [(.5, .5), (.3, .7), (.7, .3), (.3, .3)])

    def test_the_shapes_tell_the_states_apart_and_not_the_colors(self):
        # On the smallest panels too, a fifteenth of all places differ by more than half. That is
        # the bar across a ring.
        for side in (16, 22):
            for one, other in itertools.combinations(STATES, 2):
                pair = zip(icon_linux.picture(one, side)[::4],
                           icon_linux.picture(other, side)[::4])
                differ = sum(abs(a - b) > 127 for a, b in pair)
                self.assertGreater(differ, side * side / 15, (one, other, side))

    def test_every_color_can_be_told_from_a_dark_and_from_a_light_panel(self):
        for state in STATES:
            data = icon_linux.picture(state, 22)
            [color] = {tuple(data[at + 1:at + 4]) for at in range(0, len(data), 4)}
            for panel in (DARK, LIGHT):
                darker, lighter = sorted((light(color), light(panel)))
                self.assertGreaterEqual((lighter + .05) / (darker + .05), 2.9, (state, panel))

    def test_a_picture_has_four_bytes_for_each_place_the_opacity_first(self):
        for side in icon_linux.SIDES:
            self.assertEqual(len(icon_linux.picture("recording", side)), 4 * side * side)
        middle = 4 * (11 * 22 + 11)
        opacity, red, green, blue = icon_linux.picture("recording", 22)[middle:middle + 4]
        self.assertEqual(opacity, 255)
        self.assertGreater(red, 2 * max(green, blue))

    def test_an_edge_is_soft(self):
        # An opacity between none and all, without which a disc of this size has corners.
        edge = [opacity for opacity in icon_linux.picture("recording", 22)[::4]
                if 0 < opacity < 255]
        self.assertGreater(len(edge), 30)


class TheProgram(unittest.TestCase):
    """Which program shows the icon, and that JobOS does without it."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def python(self, name, has_gi):
        """A stand-in for a Python that can import `gi`, or cannot."""
        path = self.root / name
        path.write_text(f"#!/bin/sh\nexit {0 if has_gi else 1}\n")
        path.chmod(0o755)
        return str(path)

    def command(self, system, own):
        with mock.patch.object(icon_linux, "SYSTEM_PYTHON", system), \
                mock.patch.object(sys, "executable", own):
            return icon_linux.command()

    @unittest.skipIf(os.name == "nt", "the stand-ins are shell scripts")
    def test_the_systems_python_shows_it_and_jobos_own_where_only_that_has_gi(self):
        with_gi, without = self.python("with", True), self.python("without", False)
        other = self.python("other", True)
        file = str(Path(icon_linux.__file__).resolve())
        self.assertEqual(self.command(with_gi, other), [with_gi, "-I", "-B", file])
        self.assertEqual(self.command(without, other), [other, "-I", "-B", file])
        self.assertEqual(self.command(str(self.root / "missing"), other)[0], other)

    @unittest.skipIf(os.name == "nt", "the stand-ins are shell scripts")
    def test_there_is_no_command_where_no_python_has_gi(self):
        self.assertEqual(self.command(self.python("one", False), self.python("two", False)), [])

    def test_what_a_computer_lacks_for_it(self):
        there = mock.Mock(return_value=["the face"])
        with mock.patch.object(icon_linux, "command", there):
            self.assertEqual((icon_linux.missing(True), icon_linux.missing(None)), ("", ""))
            self.assertEqual(icon_linux.missing(False), (
                "This desktop has no place for JobOS's icon. On GNOME the extension AppIndicator "
                "gives it one."))
            there.return_value = []
            self.assertEqual(icon_linux.missing(None), (
                "JobOS's icon needs a Python with the GLib bindings, which this computer lacks, so "
                "nobody tells you when the recording stops. Debian and Ubuntu: sudo apt install "
                "python3-gi, then run `jobos client icon on`."))
            # An icon that has told of its place runs, so nobody has to look for a Python for it.
            there.side_effect = AssertionError("each look starts a program")
            self.assertEqual(icon_linux.missing(True), "")
            self.assertIn("no place", icon_linux.missing(False))

    def test_the_module_is_imported_without_gi_and_without_the_rest_of_jobos(self):
        # The system's Python can be older than the one that JobOS needs, and does not find the
        # package `jobos` of an installed tool.
        said = subprocess.run(
            [sys.executable, "-I", "-c",
             "import runpy, sys; runpy.run_path(sys.argv[1]);"
             "print([name for name in sys.modules if name.split('.')[0] in ('gi', 'jobos')])",
             icon_linux.__file__], capture_output=True, text=True, timeout=60)
        self.assertEqual((said.stdout, said.stderr), ("[]\n", ""))


class TheIcon(case.Faced):
    """The face on a bus, with a panel that comes and goes."""

    def item(self):
        """Everything that the panel can ask of the icon that has registered itself."""
        [name] = self.desktop.called("RegisterStatusNotifierItem")
        self.name = name
        return self.properties()

    def properties(self):
        [found] = self.desktop.ask(self.name, "/StatusNotifierItem",
                                   "org.freedesktop.DBus.Properties", "GetAll", "(s)",
                                   [case.ITEM])
        return found

    def test_the_panel_gets_the_picture_of_the_state(self):
        self.desktop.own(case.WATCHER)
        self.start()
        self.assertIs(self.face.next("place"), True)
        for state in STATES:
            self.show(state)
            if state == "recording":
                found = self.item()
                self.assertEqual((found["Category"], found["Id"], found["Title"], found["Status"]),
                                 ("ApplicationStatus", "jobos", "JobOS", "Active"))
            else:
                self.assertEqual(self.desktop.signal("NewIcon"), [])
                found = self.properties()
            pictures = [(wide, high, bytes(data)) for wide, high, data in found["IconPixmap"]]
            self.assertEqual(pictures, [(side, side, icon_linux.picture(state, side))
                                        for side in icon_linux.SIDES], state)
            self.assertEqual(found["IconName"], "")
        self.assertEqual((self.face.end(), self.said()), (0, ""))

    def test_nothing_is_said_to_the_panel_where_nothing_has_changed(self):
        self.desktop.own(case.WATCHER)
        self.start()
        self.show("paused")
        self.item()
        self.show("paused")
        self.show("stopped")
        self.desktop.signal("NewIcon")
        self.properties()       # what the face said before this answer has come by now
        self.assertEqual(self.desktop.heard("signal"), [])

    def test_the_first_line_of_the_menu_stands_where_the_mouse_rests(self):
        # By the protocol that text can be marked up, so what a name has of it is not taken for it.
        self.desktop.own(case.WATCHER)
        self.start()
        self.show("left_out", [("Q&A's <beta> is left out.", ""), ("Pause", "pause")])
        self.assertEqual(self.item()["ToolTip"],
                         ["", [], "JobOS", "Q&amp;A's &lt;beta&gt; is left out."])
        self.show("left_out", [("Signal is left out. The rest is recorded.", "")])
        self.desktop.signal("NewToolTip")
        self.assertEqual(self.properties()["ToolTip"][3],
                         "Signal is left out. The rest is recorded.")

    def test_it_comes_back_when_the_panel_is_started_again(self):
        self.desktop.own(case.WATCHER)
        self.start()
        self.show("paused")
        before = self.item()
        self.assertIs(self.face.next("place"), True)
        self.desktop.leave(case.WATCHER)
        self.assertIs(self.face.next("place"), False)
        self.desktop.own(case.WATCHER)
        self.assertEqual(self.item(), before)
        self.assertIs(self.face.next("place"), True)

    def test_a_desktop_without_a_place_gets_the_icon_once_it_has_one(self):
        # At a login the face can be there before the panel, and an extension of GNOME can be
        # switched on at any time.
        self.start()
        self.assertIs(self.face.next("place"), False)
        self.show("recording")
        self.desktop.own(case.WATCHER)
        self.item()
        self.assertIs(self.face.next("place"), True)

    def test_somebody_who_keeps_the_icons_and_shows_none_is_no_place(self):
        # On KDE the two are programs of their own, and the one that shows them can come later.
        self.desktop.tell(answers={"IsStatusNotifierHostRegistered": ["b", False]})
        self.desktop.own(case.WATCHER)
        self.start()
        self.show("recording")
        self.item()
        self.assertIs(self.face.next("place"), False)
        for there, signal in ((True, "StatusNotifierHostRegistered"),
                              (False, "StatusNotifierHostUnregistered")):
            self.desktop.tell(answers={"IsStatusNotifierHostRegistered": ["b", there]})
            self.desktop.tell(emit=[case.WATCHER, signal])
            self.assertIs(self.face.next("place"), there)

    def test_somebody_who_does_not_say_whether_he_shows_icons_is_no_place(self):
        self.desktop.tell(answers={"IsStatusNotifierHostRegistered": None})
        self.desktop.own(case.WATCHER)
        self.start()
        self.assertIs(self.face.next("place"), False)

    def test_the_place_is_said_again_only_when_it_changes(self):
        self.desktop.own(case.WATCHER)
        self.start()
        self.show()
        self.item()
        self.assertIs(self.face.next("place"), True)
        for _ in range(3):
            self.desktop.tell(emit=[case.WATCHER, "StatusNotifierHostRegistered"])
        for _ in range(2):
            self.properties()       # by the second answer the face has heard all of it
        self.desktop.leave(case.WATCHER)
        self.assertIs(self.face.next("place"), False)
        self.assertEqual(self.face.end(), 0)
        self.assertEqual([line for line in self.face.rest() if "place" in line], [])

    def test_there_is_no_icon_before_there_is_something_to_show(self):
        self.desktop.own(case.WATCHER)
        self.start()
        self.assertIs(self.face.next("place"), True)
        self.assertEqual(self.desktop.heard("called"), [])
        self.show("stopped")
        self.assertEqual(self.item()["ToolTip"][3], "JobOS records the screen and the sound.")

    def test_a_line_can_be_longer_than_what_is_read_at_once(self):
        self.desktop.own(case.WATCHER)
        self.start()
        text = "\N{LATIN SMALL LETTER A WITH DIAERESIS}" * 100_001
        self.face.write(b'{"show": {"state": "paused", "menu": [["%s", "", []]]}}\n'
                        % text.encode())
        self.assertEqual(self.item()["ToolTip"][3], text)

    def test_it_ends_with_its_pipe(self):
        self.start()
        self.face.next("place")
        self.assertEqual((self.face.end(), self.said()), (0, ""))

    def test_an_error_ends_it(self):
        # GLib prints an error of what it calls and goes on. The icon would then stay as it was
        # and say for days what is no longer so.
        self.start()
        self.face.next("place")
        self.face.write(b"no such line\n")
        self.assertEqual(self.face.process.wait(case.SECONDS), 1)
        self.assertIn("JSONDecodeError", self.said())

    def test_without_a_bus_it_says_so_and_ends(self):
        self.start(DBUS_SESSION_BUS_ADDRESS=f"unix:path={self.directory / 'nobody'}")
        self.assertEqual(self.face.end(), 1)
        self.assertRegex(self.said(), r"\Ajobos: the bus of the session does not answer: .+\n\Z")


if __name__ == "__main__":
    unittest.main()
