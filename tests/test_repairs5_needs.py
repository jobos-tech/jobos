"""The line that installs ffmpeg on Windows, as JobOS prints it for a computer without one."""

import unittest
from unittest import mock

from jobos import programs
from jobos.client.recorder import needs


class TheLineThatInstallsFfmpegOnWindows(unittest.TestCase):
    def missing(self):
        """What is said on a Windows with winget of the ffmpeg that the settings name, where it is
        not there."""
        with mock.patch.object(programs, "find", return_value=None), \
                mock.patch.object(needs, "_has_manager", return_value=True), \
                mock.patch.object(programs, "of_hermes", return_value=None):
            [ffmpeg] = needs.check({"ffmpeg": "ffmpeg-7"}, "win32")
        self.assertEqual((ffmpeg.what, ffmpeg.found), ("ffmpeg", False))
        return ffmpeg.detail

    def test_the_line_names_the_source_that_has_the_package(self):
        """A winget that knows more than one source stops where another of them does not
        answer, installs nothing, and asks for `--source`. With its own source named, the
        line installs as it is printed."""
        self.assertEqual(self.missing(), "install it (winget install Gyan.FFmpeg --source "
                                         "winget, then open a new terminal) or name its place "
                                         "as \"ffmpeg\" in the recorder's settings")

    def test_the_source_stands_in_the_command_and_not_after_it(self):
        command = self.missing().partition("(")[2].partition(",")[0]
        self.assertEqual(command.split(), ["winget", "install", "Gyan.FFmpeg", "--source",
                                           "winget"])


if __name__ == "__main__":
    unittest.main()
