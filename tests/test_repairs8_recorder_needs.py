"""What `jobos client check` says on a Wayland desktop of what it cannot check, and of the
interpreter that the recorder's settings name.

The programs are scripts on a `PATH` of the test's own.
"""

import os
import unittest
from unittest import mock

from jobos.client.recorder import linux, needs
from tests import test_recorder_linux as stand_ins
from tests import test_recorder_needs as shared

INSPECT = "gst-inspect-1.0"
ELEMENTS = "GStreamer's elements"
BINDINGS = "a Python with the D-Bus and GLib bindings"
SETTING = '"holder_python"'


@stand_ins.linux_only
class OnWayland(stand_ins.Desktop):
    """A desktop that has all that the recorder needs. Of its two interpreters the recorder's
    own lacks the bindings, and the system's has them."""

    def setUp(self):
        super().setUp()
        self.wayland()
        self.fact("encoders", shared.ENCODERS)
        self.fact("devices", shared.DEVICES)
        self.program("ffmpeg", 'cat "${2#-}"')
        self.program("gst-launch-1.0", "")
        self.fact("elements", "pipewiresrc\nvideorate\nvideoconvert\nx264enc\nh264parse\n")
        self.program(INSPECT, 'test "$1" = --exists && grep -qx "$2" elements')
        self.cfg = {"ffmpeg": "ffmpeg", "python": self.interpreter("own", False)}
        self.system = self.interpreter("system", True)
        self.enterContext(mock.patch.object(linux, "SYSTEM_PYTHON", self.system))

    def interpreter(self, name, has_bindings):
        """The path of a stand-in interpreter, which can import the bindings or cannot."""
        self.program(name, f"exit {0 if has_bindings else 1}")
        return str(self.bin / name)

    def check(self):
        return {need.what: need for need in needs.check(self.cfg, "linux")}

    def missing(self):
        return self.missing_in(self.check())

    @staticmethod
    def missing_in(found):
        return [what for what, need in found.items() if not need.found]

    def uses(self):
        """The interpreter that a recorder with these settings runs its holder with."""
        capture, _ = stand_ins.recorder_of(stand_ins.settings(
            self.root, **{"holder_python": None, **self.cfg}))
        self.addCleanup(capture.close)
        return capture.holder_python()

    def test_with_everything_there_nothing_is_missing(self):
        found = self.check()
        self.assertEqual(self.missing(), [])
        self.assertIn("GStreamer's x264enc", found)
        self.assertNotIn(INSPECT, found, "it is of use to the check alone")

    def test_without_the_program_that_tells_one_line_says_what_could_not_be_checked(self):
        (self.bin / INSPECT).unlink()
        found = self.check()
        self.assertEqual(self.missing(), [])
        self.assertEqual([what for what in found if what.startswith("GStreamer")], [ELEMENTS])
        self.assertEqual(found[ELEMENTS], needs.Need(
            ELEMENTS, True, "they read and encode the screen, and could not be checked without "
                            "`gst-inspect-1.0`. Debian and Ubuntu: sudo apt install "
                            "gstreamer1.0-tools, then run this check again", checked=False))
        self.assertNotIn(INSPECT, found, "it is of use to the check alone")

    def test_one_that_does_not_end_is_ended_and_counts_as_no_answer(self):
        self.program(INSPECT, 'echo $$ >> inspecting; exec sleep 600')
        with mock.patch.object(needs, "INSPECT_SECONDS", 1):
            found = self.check()
        [pid] = (self.facts / "inspecting").read_text().split()
        with self.assertRaises(ProcessLookupError):
            os.kill(int(pid), 0)
        self.assertFalse(found[ELEMENTS].checked)
        self.assertEqual(self.missing_in(found), [])

    def test_where_it_tells_each_missing_element_is_named_with_its_package(self):
        self.fact("elements", "videorate\nvideoconvert\nh264parse\n")
        self.assertEqual(self.missing(), ["GStreamer's pipewiresrc", "GStreamer's x264enc"])
        self.assertIn("gstreamer1.0-pipewire", self.check()["GStreamer's pipewiresrc"].detail)

    def test_an_interpreter_that_is_set_is_the_one_that_is_tried(self):
        """Also where another one has what the set one lacks: the recorder takes no other."""
        able = self.interpreter("able", True)
        for named, found in ((self.interpreter("unable", False), False), (able, True),
                             (str(self.root / "no-such-python"), False)):
            with self.subTest(named=named):
                self.cfg["holder_python"] = named
                need = self.check()[BINDINGS]
                self.assertEqual(self.uses(), named)
                self.assertIs(need.found, found)
                self.assertIn(named, need.detail)
                self.assertEqual(SETTING in need.detail, not found)
                self.assertEqual(self.missing(), [] if found else [BINDINGS])

    def test_without_the_setting_the_one_that_the_recorder_finds_is_named(self):
        self.assertEqual(self.check()[BINDINGS], needs.Need(BINDINGS, True, self.system))
        self.assertEqual(self.uses(), self.system)
        self.cfg["python"] = self.interpreter("own", True)
        self.assertEqual(self.check()[BINDINGS], needs.Need(BINDINGS, True, self.cfg["python"]))
        self.assertEqual(self.uses(), self.cfg["python"])

    def test_without_any_that_has_them_the_packages_are_named_and_no_setting(self):
        self.interpreter("system", False)
        need = self.check()[BINDINGS]
        self.assertFalse(need.found)
        self.assertIn("apt install python3-dbus python3-gi", need.detail)
        self.assertNotIn(SETTING, need.detail)


if __name__ == "__main__":
    unittest.main()
