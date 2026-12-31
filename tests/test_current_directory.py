"""No Python that JobOS starts loads a module out of the current directory.

Python looks there first, for the module that `-m` names and for every one that this imports. The
current directory of a role is the one in which the system starts its entry, on Linux the home of
the account, or the one in which a person started it, and a file of theirs can have the name of a
module of Python's own. It would be run in its place.

Every program that JobOS starts in a Python is started here with the words and the environment that
JobOS gives it, in a directory that holds such files, and takes its first step. Each of the files
leaves a mark when it is loaded.
"""

import contextlib
import hashlib
import os
import plistlib
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import jobos
from jobos import autostart, files, paths, ring
from jobos.client import icon_linux, icon_menu, icon_windows, recorder
from jobos.client.recorder import linux, supervisor
from jobos.server import text_pass, transcribe
from jobos.server.archive import Archive
from jobos.server.store import Store
from tests import care_update_support
from tests.documents import flat

NAMES = ("calendar", "dbus", "json", "wave")
"""The modules that have a namesake in the directory. `dbus` is the one that is no module of
Python's own: whether an interpreter has it is asked before it is to hold a share of the screen."""

FIRST = 1_750_000_200
"""A time at which a segment of sound begins."""


class AmongNamesakes(unittest.TestCase):
    """An installation of its own, and the directory `there` with the files."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.there = self.tmp / "there"
        self.there.mkdir()
        for name in NAMES:
            (self.there / f"{name}.py").write_text('open(__file__ + ".loaded", "w").close()\n')
        known = os.environ.get("PYTHONPATH")
        # An installed JobOS is found without a path. The one that is tested may not be installed.
        package = str(Path(jobos.__file__).resolve().parent.parent)
        self.enterContext(mock.patch.dict(os.environ, {
            "JOBOS_HOME": str(self.tmp / "installation"), "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONPATH": os.pathsep.join(filter(None, [package, known]))}))
        os.environ.pop("PYTHONSAFEPATH", None)
        self.dirs = paths.prepare(paths.dirs())

    def loaded(self):
        return sorted(path.name.partition(".")[0] for path in self.there.glob("*.loaded"))

    def runs(self, words, env=None):
        """Start this in the directory and wait for its end. Returns its status and what it said
        on its standard error."""
        done = subprocess.run(words, cwd=self.there, env=env, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=120)
        return done.returncode, done.stderr


class Starts(AmongNamesakes):
    def test_without_a_word_about_it_every_one_of_the_files_is_loaded(self):
        for name in NAMES:
            self.runs([sys.executable, "-m", name])
        self.assertEqual(self.loaded(), list(NAMES))

    def test_the_roles_as_an_entry_for_the_login_starts_them(self):
        """Each reads its settings first, and these are refused."""
        files.write_json(self.dirs.config / "server.json", {"listen": 5})
        files.write_json(self.dirs.config / "recorder.json", {"capture": "none"})
        for role, status, said in (("server", 1, "jobos: "),
                                   ("client", supervisor.SETTINGS_REFUSED, "must name: ")):
            with self.subTest(role):
                code, errors = self.runs(autostart.command(role))
                self.assertEqual((code, said in errors), (status, True), errors)
                self.assertEqual(self.loaded(), [])

    def test_the_program_that_makes_a_transcript(self):
        """The server starts it in its own directory. This one is given a recording that holds no
        sound, and says so."""
        store, archive = Store(self.tmp / "data" / "server.db"), Archive(self.tmp / "data")
        self.addCleanup(store.close)
        store.add_job("acme", "Acme Ltd")
        laptop, _ = store.pair(store.invite("acme"), "laptop", "linux")
        name, data = ring.segment_name("a", FIRST), b"no sound"
        path = archive.path("acme", laptop.id, name)
        path.parent.mkdir(parents=True)
        path.write_bytes(data)
        sha256 = hashlib.sha256(data).hexdigest()
        store.record_segment(laptop.id, "acme", name, "a", FIRST, len(data), sha256)
        store.note_sound(laptop.id, "acme", name, FIRST, sha256,
                         {"far": 1000, "near": 1000, "seconds": 300.0})
        store.set_meetings("acme", laptop.id, FIRST, [
            {"start": FIRST, "end": FIRST + 300, "sound": "0" * 16}])
        maker = transcribe.Maker(store, archive, self.dirs.state, {
            "transcribe": {"engine": "command", "command": [sys.executable]}})
        self.addCleanup(maker.end)
        with self.assertLogs(transcribe.log), contextlib.chdir(self.there):
            maker.tend()
            self.assertIsNotNone(maker.child, "nothing was started")
            deadline = time.monotonic() + 120
            while maker.child is not None:
                self.assertLess(time.monotonic(), deadline)
                time.sleep(0.05)
                maker.tend()
        [meeting] = store.meetings("acme")
        self.assertEqual(meeting["state"], "failed")
        self.assertNotIn("ended with status", meeting["reason"], "the program said nothing itself")
        self.assertEqual(self.loaded(), [])

    def test_the_program_that_reads_the_text_of_the_screen(self):
        """It is given a task in a form that it does not know."""
        work = self.tmp / "work"
        work.mkdir()
        with contextlib.chdir(self.there):
            child = text_pass.start_child(work, {"form": 0})
        self.addCleanup(child.stdin.close)
        self.assertEqual(child.wait(120), text_pass.OTHER_FORM)
        self.assertEqual(self.loaded(), [])

    def test_the_programs_of_the_recorder(self):
        """That of macOS is told to start an application which is not there. Windows does not say in
        its error which one that is."""
        env = recorder.helper_environment(dict(os.environ))
        gone = self.tmp / "gone"
        for module, words, said in (("linux", (), "usage: "), ("windows", (), "usage: "),
                                    ("macos", ("screen", gone, 2, 2, 1), "FileNotFoundError: ")):
            with self.subTest(module):
                code, errors = self.runs(recorder.helper(module, *words), env)
                self.assertEqual((code != 0, said in errors), (True, True), errors)
                self.assertEqual(self.loaded(), [])

    def test_the_face_of_the_icon_on_windows(self):
        """It is given a word that it does not know. The Python in the command is one that opens no
        window, which only Windows has."""
        code, errors = self.runs([sys.executable, *icon_windows.command()[1:], "no-such-word"])
        self.assertEqual((code, "usage: " in errors), (2, True), errors)
        self.assertEqual(self.loaded(), [])

    def test_what_a_click_in_the_menu_of_the_icon_starts(self):
        """It is given a command that JobOS does not have."""
        with contextlib.chdir(self.there):
            program = icon_menu._Program(["jobos", "client", "no-such-command"])
            deadline = time.monotonic() + 120
            while (ended := program.ended()) is None:
                self.assertLess(time.monotonic(), deadline)
                time.sleep(0.05)
        self.assertEqual((ended[0], "no-such-command" in ended[2]), (2, True), ended)
        self.assertEqual(self.loaded(), [])

    def test_the_program_that_shows_the_icon_on_linux(self):
        """It runs with the system's Python, for which JobOS is no package, and with an option that
        also passes over what the person's environment names. It ends at once: the bus that it is
        given is not there, or this Python has no bindings for one."""
        with mock.patch.object(icon_linux, "_has_gi", lambda python: python == sys.executable):
            words = icon_linux.command()
        code, errors = self.runs(words, {
            **os.environ, "PYTHONPATH": str(self.there),
            "DBUS_SESSION_BUS_ADDRESS": f"unix:path={self.tmp / 'nobody'}"})
        self.assertEqual((code, self.loaded()), (1, []), errors)

    def test_the_question_whether_an_interpreter_can_show_the_icon(self):
        (self.there / "gi.py").write_text('open(__file__ + ".loaded", "w").close()\n')
        with contextlib.chdir(self.there):
            icon_linux._has_gi(sys.executable)
        self.assertEqual(self.loaded(), [])

    def test_the_question_whether_an_interpreter_can_hold_a_share_of_the_screen(self):
        with contextlib.chdir(self.there):
            linux.has_bindings(sys.executable)
        self.assertEqual(self.loaded(), [])


@unittest.skipUnless(sys.platform == "linux", "the recorder starts another Python on Linux alone")
class InAnOlderPython(AmongNamesakes):
    """The distribution's Python, which has the bindings of the desktop, can be older than 3.11. To
    such a one the variable of a helper says nothing. Here the variable is taken from it."""

    def setUp(self):
        super().setUp()
        self.older = self.tmp / "older"
        self.older.write_text(
            f"#!/bin/sh\nunset PYTHONSAFEPATH\nexec '{sys.executable}' \"$@\"\n", encoding="utf-8")
        self.older.chmod(0o755)

    def test_it_loads_the_files_of_the_directory_whatever_a_helper_is_told(self):
        self.runs([self.older, "-m", "wave"], recorder.helper_environment(dict(os.environ)))
        self.assertEqual(self.loaded(), ["wave"])

    def test_the_question_whether_it_can_hold_a_share_of_the_screen(self):
        with contextlib.chdir(self.there):
            linux.has_bindings(str(self.older))
        self.assertEqual(self.loaded(), [])

    def test_the_program_that_holds_the_share(self):
        """It ends at once: the bus that it is given is not there, or it has no bindings for one."""
        cfg = {**supervisor.defaults(), "holder_python": str(self.older)}
        writers = [mock.Mock(cfg=cfg, logfh=subprocess.DEVNULL) for _ in range(2)]
        capture = linux.Capture(cfg, writers, None)
        self.addCleanup(capture.close)
        with contextlib.chdir(self.there), mock.patch.dict(os.environ, {
                "XDG_RUNTIME_DIR": str(self.tmp),
                "DBUS_SESSION_BUS_ADDRESS": f"unix:path={self.tmp / 'nobody'}"}):
            capture._start("one")
        self.assertIsNotNone(capture.holder, "it was started")
        self.assertIn(b"error", capture.holder.stdout.read())
        self.assertNotEqual(capture.holder.wait(60), None)
        self.assertEqual(self.loaded(), [])


class WhereAnEntryStarts(AmongNamesakes):
    def test_it_is_left_to_the_system_and_the_document_says_where_that_is(self):
        """An entry that named a directory of its own would make the sentence wrong."""
        with mock.patch.object(autostart, "_uid", lambda: 4242):
            agent = plistlib.loads(autostart._Launchd("server").definition())
        self.assertNotIn("WorkingDirectory", agent)
        for role in autostart.ROLES:
            self.assertNotIn("WorkingDirectory", autostart._Systemd(role).text())
        self.assertIn(
            "`-P` keeps Python from looking for modules in the current directory: a `calendar.py` "
            "there would be run in the place of Python's own. At login that directory is the home "
            "of the account on Linux, `/` on macOS and `C:\\Windows\\System32` on Windows.",
            flat("ARCHITECTURE.md"))


class WhatAFeederIsGiven(AmongNamesakes):
    """The holder of a share is given the same, which `tests/test_recorder_linux.py` holds."""

    def test_each_writer_starts_its_feeder_in_the_environment_of_a_helper(self):
        command = recorder.helper("windows", "sound")
        capture = mock.Mock(**{"feeder_command.return_value": command,
                               "video_arguments.return_value": ("a", ["-fps_mode", "vfr"]),
                               "audio_inputs.return_value": []},
                            audio_maps=("far", "near"), lasting=())
        cfg = {**supervisor.defaults(), "root": str(self.tmp)}
        for name in ("video", "audio"):
            with self.subTest(name), \
                    mock.patch.object(supervisor.shared, "version_of", return_value=(59, 39)), \
                    mock.patch.object(supervisor.subprocess, "Popen") as started:
                writer = supervisor.Writer(name, name[0], cfg, subprocess.DEVNULL)
                writer.capture = capture
                writer.start()
                feeder, _ = started.call_args_list
                self.assertEqual(feeder.args, (command,))
                self.assertEqual(feeder.kwargs["env"]["PYTHONSAFEPATH"], "1")


class EntriesFromBefore(care_update_support.Computer):
    """An older JobOS wrote its entries without the option. `jobos update` brings them to it."""

    def older(self, role):
        """The entry of this role as it was written before, and as it is written now."""
        self.entry(role)
        now = self.written(role)
        if self.system == "darwin":
            agent = plistlib.loads(now)
            agent["ProgramArguments"].remove("-P")
            return plistlib.dumps(agent).decode(), now
        text = now if isinstance(now, str) else now.decode()
        self.assertEqual(text.count(" -P -m jobos "), 1)
        return text.replace(" -P -m jobos ", " -m jobos "), now

    def test_an_entry_without_the_option_is_written_anew(self):
        for system in care_update_support.SYSTEMS:
            with self.on(system):
                wanted = {}
                for role in autostart.ROLES:
                    text, wanted[role] = self.older(role)
                    self.entry(role, text=text)
                    self.assertNotEqual(self.written(role), wanted[role])
                code, out, err = self.run_command("--finish")
                self.assertEqual((code, err), (0, ""))
                self.assertEqual({role: self.written(role) for role in autostart.ROLES}, wanted)
                self.assertEqual(out.count(" was not as this JobOS writes it, and was written "
                                           "anew."), 2, out)
                self.forget()


if __name__ == "__main__":
    unittest.main()
