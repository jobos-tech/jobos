"""The recorder's read of its settings file where Windows refuses the file for a moment."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos import files
from jobos.client.recorder import supervisor

IN_USE = (13, "The process cannot access the file because it is being used by another process")


class AFileThatAnotherProgramHasOpen(unittest.TestCase):
    """Windows does not open a file at times while another program has it open: an editor
    that saves it, a virus scanner, the search index. That is over after a moment."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = mock.patch.dict(os.environ, {"JOBOS_HOME": str(Path(tmp.name) / "home")})
        home.start()
        self.addCleanup(home.stop)
        self.path = Path(tmp.name) / "recorder.json"
        self.path.write_text(json.dumps({"fps": 7}), encoding="utf-8")
        self.tries = 0
        self.waits = []
        waiting = mock.patch.object(files.time, "sleep", self.waits.append)
        waiting.start()
        self.addCleanup(waiting.stop)

    def refused(self, times, system_is_windows=True):
        """Read the settings while the system refuses to open the file the first `times`
        times, on Windows or on another system. Every way of opening a file is refused."""
        real = open

        def opening(file, *arguments, **options):
            if not isinstance(file, int) and os.fspath(file) == str(self.path):
                self.tries += 1
                if self.tries <= times:
                    raise PermissionError(*IN_USE)
            return real(file, *arguments, **options)

        with mock.patch("builtins.open", opening), mock.patch("io.open", opening), \
                mock.patch.object(files, "WINDOWS", system_is_windows):
            return supervisor.load_config(self.path)

    def test_the_file_is_read_once_where_nothing_refuses_it(self):
        self.assertEqual(self.refused(0)["fps"], 7)
        self.assertEqual((self.tries, self.waits), (1, []))

    def test_on_windows_a_refusal_is_tried_again_until_the_file_opens(self):
        self.assertEqual(self.refused(3)["fps"], 7)
        self.assertEqual((self.tries, self.waits), (4, [0.1] * 3))

    def test_it_is_tried_for_two_seconds_as_the_servers_settings_are(self):
        self.assertEqual(self.refused(files.PATIENCE)["fps"], 7)
        self.assertEqual(self.waits, [0.1] * 20)

    def test_a_file_that_stays_refused_is_said_to_be_so(self):
        with self.assertRaises(PermissionError):
            self.refused(files.PATIENCE + 1)
        self.assertEqual(self.tries, files.PATIENCE + 1)

    def test_on_the_other_systems_a_refusal_is_not_waited_out(self):
        """There a file is refused for the rights it has, which no waiting changes."""
        with self.assertRaises(PermissionError):
            self.refused(1, system_is_windows=False)
        self.assertEqual((self.tries, self.waits), (1, []))

    def test_what_the_file_holds_is_read_as_before(self):
        self.path.write_bytes(b"\xef\xbb\xbf" + json.dumps({"fps": 3}).encode("utf-8"))
        self.assertEqual(self.refused(1)["fps"], 3, "a byte order mark is read past")
        self.path.write_text("[1]", encoding="utf-8")
        with self.assertRaises(ValueError) as refused:
            supervisor.load_config(self.path)
        self.assertEqual(str(refused.exception), f"{self.path} does not hold a JSON object")
        for content in (b'{"fps": ', '{"fps": 5}'.encode("utf-16")):
            self.path.write_bytes(content)
            with self.assertRaises(ValueError):
                supervisor.load_config(self.path)
        self.path.unlink()
        self.assertEqual(supervisor.load_config(self.path), supervisor.defaults())


if __name__ == "__main__":
    unittest.main()
