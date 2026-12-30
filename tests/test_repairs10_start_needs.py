"""What `jobos client check` and `jobos setup` say on a Wayland desktop without `gst-inspect-1.0`,
with which the check looks for the elements of GStreamer. The recorder never starts that program.

The computer is the one of `tests/test_recorder_needs.py`, made of answers.
"""

import contextlib
import io
import tempfile
import unittest
from unittest import mock

from jobos import cli, setup
from jobos.client import cli as client_cli
from tests import test_recorder_needs as computers
from tests import test_setup as first_runs

INSPECT, LAUNCH = "gst-inspect-1.0", "gst-launch-1.0"
UNKNOWN = ("unknown  GStreamer's elements: they read and encode the screen, and could not be "
           "checked without `gst-inspect-1.0`. Debian and Ubuntu: sudo apt install "
           "gstreamer1.0-tools, then run this check again")
LACKS = ("missing  gst-launch-1.0: it reads the screen that the desktop shares. Debian and Ubuntu: "
         "sudo apt install gstreamer1.0-tools")


class OnWayland(computers.Computer):
    """A desktop that has all that the recorder needs, and lacks what a test takes away."""

    def setUp(self):
        super().setUp()
        self.session = ("2", "wayland", False)
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.enterContext(mock.patch.dict("os.environ", {"JOBOS_HOME": home.name}))
        self.enterContext(mock.patch.object(client_cli, "_system", lambda: "linux"))

    def by_the_command(self):
        """The status of `jobos client check`, its lines, and the sentence below them."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["client", "check"])
        self.assertEqual(err.getvalue(), "")
        *lines, sentence = out.getvalue().splitlines()
        return code, lines, sentence

    def by_the_setup(self):
        """What the setup's step for the needs says to a person who can be asked. A question
        would fail the test."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            goes_on = setup.Setup(first_runs.Person(), None, system="linux").check()
        self.assertTrue(goes_on)
        return out.getvalue().splitlines()

    def test_without_the_program_the_elements_are_one_line_that_counts_as_nothing_missing(self):
        self.programs.discard(INSPECT)
        code, lines, sentence = self.by_the_command()
        self.assertEqual((code, sentence), (0, "Nothing that JobOS can check is missing."))
        self.assertEqual([line for line in lines if not line.startswith("ok       ")], [UNKNOWN])
        self.assertEqual(len(lines), 9)
        self.assertEqual(self.by_the_setup(), [UNKNOWN, sentence])

    def test_what_the_recorder_lacks_beside_it_is_counted_alone(self):
        self.programs -= {INSPECT, LAUNCH}
        code, lines, sentence = self.by_the_command()
        self.assertEqual((code, sentence), (1, "1 of 9 missing. The recorder starts all the "
                                               "same, and records once they are there."))
        self.assertEqual([line for line in lines if not line.startswith("ok       ")],
                         [LACKS, UNKNOWN])

    def test_with_the_program_each_element_has_a_line_of_its_own(self):
        self.elements.discard("x264enc")
        code, lines, sentence = self.by_the_command()
        self.assertEqual((code, sentence.split(".")[0]), (1, "1 of 13 missing"))
        self.assertEqual([line for line in lines if not line.startswith("ok       ")], [
            "missing  GStreamer's x264enc: it encodes the pictures. Debian and Ubuntu: sudo apt "
            "install gstreamer1.0-plugins-ugly"])
        self.assertEqual(sum("GStreamer's " in line for line in lines), 5)


if __name__ == "__main__":
    unittest.main()
