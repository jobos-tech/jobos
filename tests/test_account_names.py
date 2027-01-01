"""Accounts whose names have other letters than ASCII, a blank or an apostrophe: what other programs
write of their homes is read rightly, and what JobOS has the system start there is started."""

import ast
import json
import os
import plistlib
import re
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import jobos
from jobos import autostart
from jobos.client.recorder import linux, supervisor
from jobos.server import meetings, play
from tests.account_names import NAMES

WINDOWS = os.name == "nt"

ANSWER = {"streams": [{"index": 0, "codec_type": "audio", "tags": {"title": "far"}},
                      {"index": 1, "codec_type": "audio", "tags": {"title": "near"}}],
          "packets": [{"stream_index": 0, "pts_time": "0", "duration_time": "2", "size": "300"},
                      {"stream_index": 1, "pts_time": "0", "duration_time": "2", "size": "40"}]}
"""What ffprobe says of a sound segment of two seconds."""

COMPLAINT = "Мария/a.mkv: File ended prematurely\n".encode("utf-8") + b"\xff\x81\n"
"""What it says of a damaged one on the standard error, with the path of the file. The last two
bytes are no UTF-8, so that the test holds on every system. Python for Windows fails on the name
itself before 3.15, where the code page of the account is 1252."""


class AComplaintOfFfprobe(unittest.TestCase):

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.tmp = Path(directory.name)

    def ffprobe(self, status):
        """A stand-in for ffprobe that answers, complains, and ends with `status`."""
        script = self.tmp / f"ffprobe-{status}.py"
        script.write_text(
            "import sys\n"
            f"sys.stderr.buffer.write({COMPLAINT!r})\n"
            f"print({json.dumps(ANSWER)!r})\n"
            f"sys.exit({status})\n", encoding="utf-8")
        program = self.tmp / f"ffprobe-{status}{'.cmd' if WINDOWS else ''}"
        program.write_text(f'@"{sys.executable}" "{script}" %*\n' if WINDOWS else
                           f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n',
                           encoding="mbcs" if WINDOWS else "utf-8")
        program.chmod(0o755)
        return str(program)

    def test_it_changes_nothing_in_what_is_read_of_the_file(self):
        """On Linux and macOS the reading of the answer failed with it. On Windows a thread of
        Python's failed, and wrote a page of errors into the log for every such file."""
        path = self.tmp / "a.mkv"
        reads = ((meetings.measure, {"far": 300, "near": 40, "seconds": 2.0, "loud": 0}, None),
                 (play._streams, [0, 0], []),
                 (supervisor.track_bytes, {"far": 300, "near": 40}, None))
        with mock.patch.object(threading, "excepthook") as failed:
            for read, answer, nothing in reads:
                with self.subTest(read.__qualname__):
                    self.assertEqual(read(path, self.ffprobe(0)), answer)
                    self.assertEqual(read(path, self.ffprobe(1)), nothing)
        failed.assert_not_called()


class EveryReading(unittest.TestCase):

    ELSEWHERE = {"linux.py", "macos.py", "macos_build.py", "autostart.py:_ask",
                 "supervisor.py:display_size", "supervisor.py:process_start"}
    """The modules and functions that start programs of Linux or macOS alone."""

    def test_the_encoding_of_what_a_program_writes_is_named(self):
        """Where none is named, Python takes the code page of the account on Windows, and UTF-8
        from 3.15 on: one path is then right on one Python and wrong on another. Read in the
        source, because no other system shows it. A piece of a transcript has a `text` too, and
        starts no program."""
        unnamed = set()
        for path in sorted(Path(jobos.__file__).parent.rglob("*.py")):
            for function in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if not isinstance(function, ast.FunctionDef):
                    continue
                for node in ast.walk(function):
                    given = {word.arg for word in getattr(node, "keywords", ())}
                    if (isinstance(node, ast.Call) and "encoding" not in given
                            and getattr(node.func, "id", "") != "SimpleNamespace"
                            and given & {"text", "universal_newlines"}):
                        unnamed.add(path.name if path.name in self.ELSEWHERE
                                    else f"{path.name}:{function.name}")
        self.assertEqual(unnamed - self.ELSEWHERE, set())


class TheDisplayOfASession(unittest.TestCase):
    """The recorder on Linux reads where the display is, and the file that gives the right to it,
    from what `systemctl --user show-environment` prints. That file can lie in the home."""

    def read(self, *lines):
        with mock.patch.object(linux, "_output", return_value="\n".join(("LANG=C.UTF-8", *lines))):
            return linux.display_environment()

    @staticmethod
    def printed(value):
        """A value as systemctl(1) says that it is printed: as it is, or as `$'...'` where it has a
        blank or a sign that a shell reads as another. Letters outside ASCII are no such signs."""
        if re.fullmatch(r"[\w/.:-]+", value):
            return value
        return "$'" + re.sub(r"([\\'])", r"\\\1", value) + "'"

    def test_the_file_is_found_in_the_home_of_a_person_with_any_name(self):
        for name in NAMES:
            with self.subTest(name):
                path = f"/{name}/.Xauthority"
                self.assertEqual(self.read("DISPLAY=:2", f"XAUTHORITY={self.printed(path)}"),
                                 {"DISPLAY": ":2", "XAUTHORITY": path})

    def test_a_value_is_read_as_systemd_has_written_it(self):
        """The left column is written by hand after systemctl(1). An accent and an equals sign are
        nothing that it quotes a value for."""
        for printed, value in (
                ("/run/user/1000/gdm/Xauthority", "/run/user/1000/gdm/Xauthority"),
                ("/José/.Xauthority", "/José/.Xauthority"),
                ("/seat=1/.Xauthority", "/seat=1/.Xauthority"),
                (r"$'/a b/.Xauthority'", "/a b/.Xauthority"),
                (r"$'/O\'Neill/.Xauthority'", "/O'Neill/.Xauthority"),
                (r"$'/back\\slash/.Xauthority'", "/back\\slash/.Xauthority"),
                (r"$'/seat=1/José O\'Neill/back\\slash'", "/seat=1/José O'Neill/back\\slash")):
            with self.subTest(printed):
                self.assertEqual(self.read(f"XAUTHORITY={printed}", "DISPLAY=:2"),
                                 {"XAUTHORITY": value, "DISPLAY": ":2"})

    def test_a_value_that_breaks_off_is_none_and_the_others_are_read(self):
        self.assertEqual(self.read("XAUTHORITY=$'/a b/O", "DISPLAY=:2", "WAYLAND_DISPLAY="),
                         {"DISPLAY": ":2"})


class TheEntryForTheLogin(unittest.TestCase):
    """The program of an entry lies in the home, as uv installs a tool, and the entry is a text
    that the system takes apart again."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.tmp = Path(directory.name)

    def test_each_system_reads_the_command_back_as_it_is(self):
        for name in NAMES:
            words = [f"/{name}/uv/tools/jobos/bin/python", "-P", "-m", "jobos", "server", "run"]
            of_windows = [f"C:\\{name}\\uv\\tools\\jobos\\Scripts\\pythonw.exe", *words[1:]]
            with self.subTest(name), mock.patch.object(autostart, "_python", lambda: words[0]), \
                    mock.patch.object(autostart, "_home", lambda: None), \
                    mock.patch.object(autostart, "_uid", lambda: 1000, create=True), \
                    mock.patch.object(Path, "home", lambda: self.tmp / name):
                unit = autostart._Systemd("server").text().encode("utf-8").decode("utf-8")
                line, = re.findall(r"^ExecStart=(.*)$", unit, re.MULTILINE)
                self.assertEqual(self.taken_apart(line), ["/usr/bin/env", *words])

                agent = plistlib.loads(autostart._Launchd("server").definition())
                self.assertEqual(agent["ProgramArguments"], words)

                line = autostart._windows_line(of_windows)
                self.assertEqual(self.taken_apart(line), of_windows)

    @staticmethod
    def taken_apart(line):
        """The words of a command line, of which one with a blank stands in double quotes. No name
        here has a sign that systemd or Windows reads as another."""
        return [quoted or plain for quoted, plain in re.findall(r'"([^"]*)"|(\S+)', line)]


if __name__ == "__main__":
    unittest.main()
