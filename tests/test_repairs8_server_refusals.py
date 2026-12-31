"""What a command says when the system refuses it a file or a directory.

A file that this account may not read and a directory that cannot be made are for the person to
put right. These tests hold that such a refusal ends a command with status 1 and with one
sentence on the standard error, which names the file or the directory and says what the system
said of it, where Python would print its traceback.
"""

import contextlib
import errno
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path, PureWindowsPath
from unittest import mock

from jobos import cli, files, paths, ring
from jobos.server import run, timeline
from jobos.server.store import Store

T0 = 1773483300  # 2026-03-14 10:15:00 UTC, the start of a period

needs_rights = unittest.skipUnless(
    os.name == "posix" and os.geteuid() != 0,
    "the rights of a directory do not stop this account: it is root, or the system is Windows")
posix_only = unittest.skipUnless(
    os.name == "posix", "a path that leads through a file is one that is not there on Windows")


def words_of(action, *arguments):
    """What the system says when it refuses `action`."""
    try:
        action(*arguments)
    except OSError as error:
        return error.strerror
    raise AssertionError("the system refused nothing")


def process(*words):
    """`jobos` with these words as a process of its own: its status, what it printed and what
    it wrote to its standard error."""
    done = subprocess.run([sys.executable, "-m", "jobos", *map(str, words)], text=True,
                          stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
    return done.returncode, done.stdout, done.stderr


class Refusals(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        # `--home` changes this process's environment, which is put back after each test.
        patch = mock.patch.dict(os.environ)
        patch.start()
        self.addCleanup(patch.stop)
        os.environ.pop("JOBOS_HOME", None)
        self.file = self.tmp / "file.txt"
        self.file.write_text("a file, and no directory", encoding="utf-8")

    def shut(self, path, rights):
        """Leave the file or directory `path` with these rights until the test ends."""
        path.chmod(rights)
        self.addCleanup(path.chmod, 0o700)
        return path

    def closed(self, rights=0o500):
        """A directory in which nothing can be made, or into which nobody can look."""
        path = self.tmp / "closed"
        path.mkdir()
        return self.shut(path, rights)

    def run_command(self, *words):
        """`jobos` with these words in this process, as `process` gives it. A command that
        ends with an exception, which would be a traceback, fails the test."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.chdir(self.tmp), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            try:
                code = cli.main(list(map(str, words)))
            except Exception as error:
                self.fail(f"jobos {' '.join(map(str, words))} ended with {error!r}")
        return code, out.getvalue(), err.getvalue()

    def assertSays(self, answer, sentence):
        self.assertEqual(answer, (1, "", f"jobos: {sentence}\n"))


class AHomeThatCannotBeUsed(Refusals):
    """`jobos --home DIR` with a directory that cannot be made or read."""

    @needs_rights
    def test_a_home_that_cannot_be_made_is_said_by_the_directory_that_was_asked_for(self):
        home = self.closed() / "missing" / "home"
        for words in (("server", "job", "list"), ("server", "run", "--listen", "127.0.0.1:0"),
                      ("client", "join", "http://127.0.0.1:9", "AAAA-BBBB-CCCC")):
            with self.subTest(words=words):
                self.assertSays(process("--home", home, *words),
                                f"{home / 'config'} cannot be used: Permission denied")

    @needs_rights
    def test_the_status_of_a_client_whose_home_cannot_be_read(self):
        home = self.closed(0o000) / "home"
        self.assertSays(process("--home", home, "client", "status"),
                        f"{home / 'config' / 'client.json'} cannot be used: Permission denied")

    @posix_only
    def test_the_status_of_a_client_whose_home_is_a_file(self):
        self.assertSays(process("--home", self.file, "client", "status"),
                        f"{self.file / 'config' / 'client.json'} cannot be used: "
                        "Not a directory")

    def test_a_home_that_is_a_file_on_every_system(self):
        said = words_of((self.file / "config").mkdir)
        self.assertSays(self.run_command("--home", self.file, "server", "job", "list"),
                        f"{self.file / 'config'} cannot be used: {said}")

    @posix_only
    def test_every_command_that_uses_a_file_of_its_home(self):
        """By what it asks for first. None of them comes to where it would ask a server, start
        anything or change anything."""
        asks_for = {
            "config": (
                "server job list", "server job add acme", "server clients", "server revoke 0123",
                "server run", "client join http://127.0.0.1:9 AAAA-BBBB-CCCC", "client pause",
                "client upload --once", "client upload", "client allow", "hermes install acme"),
            "data/server.db": (     # which job is meant
                "server invite acme", "server timeline acme", "server timeline",
                "server frame acme", "server meetings acme", "server transcript acme 1",
                "server transcribe acme 1", "server note list acme",
                "server note search acme plan", "server brief acme", "server task acme 1"),
            "config/server.json": ("server engines", "server passes"),
            "config/client.json": ("client status", "client status --json", "client leave"),
            "config/recorder.json": ("client stop",),
            "state/paused": ("client resume",),
        }
        for path, commands in asks_for.items():
            for command in commands:
                with self.subTest(command=command):
                    self.assertSays(self.run_command("--home", self.file, *command.split()),
                                    f"{self.file / path} cannot be used: Not a directory")

    @needs_rights
    def test_one_directory_of_a_home_that_cannot_be_read_or_written(self):
        """The pairing can be read here, and what a command asks for after it cannot."""
        for name, rights, command, path in (
                ("data", 0o000, "client status", "data/ring"),
                ("state", 0o000, "client resume", "state/paused"),
                ("state", 0o500, "client pause", "state/paused"),
                ("config", 0o500, "server run --listen 127.0.0.1:0", "config/owner-token"),
                ("state", 0o500, "server run --listen 127.0.0.1:0", "state/server.json")):
            with self.subTest(name=name, command=command):
                home = self.tmp / f"home-{name}-{rights}-{command.split()[1]}"
                with mock.patch.dict(os.environ, {"JOBOS_HOME": str(home)}):
                    paths.prepare(paths.dirs())
                self.shut(home / name, rights)
                self.assertSays(process("--home", home, *command.split()),
                                f"{home / path} cannot be used: Permission denied")


class Prepare(Refusals):
    def dirs(self, home):
        return paths.dirs(env={"JOBOS_HOME": str(home)})

    def test_a_directory_that_is_a_file_is_named_with_the_systems_words(self):
        for name in ("config", "data", "state"):
            with self.subTest(name=name):
                home = self.tmp / f"home-{name}"
                home.mkdir()
                (home / name).write_text("a file", encoding="utf-8")
                with self.assertRaises(NotADirectoryError) as raised:
                    paths.prepare(self.dirs(home))
                self.assertEqual(raised.exception.filename, str(home / name))
                self.assertEqual(raised.exception.strerror, os.strerror(errno.ENOTDIR))
                self.assertSays(self.run_command("--home", home, "server", "clients"),
                                f"{home / name} cannot be used: "
                                f"{os.strerror(errno.ENOTDIR)}")

    def test_the_systems_own_words_and_number_are_kept(self):
        """Windows has words of its own for some refusals, which are not those of the number."""
        found = self.dirs(self.tmp / "home")
        said = PermissionError(errno.EPERM, "words of the system", "/above")
        with mock.patch.object(files, "private_dir", side_effect=said), \
                self.assertRaises(PermissionError) as raised:
            paths.prepare(found)
        self.assertEqual((raised.exception.errno, raised.exception.strerror,
                          raised.exception.filename),
                         (errno.EPERM, "words of the system", str(found.config)))

    def test_a_drive_that_is_not_there_is_refused_instead_of_searched_for_ever(self):
        """The nearest directory that exists is looked for upward from the one that is
        missing, and the root of a drive has nothing above it."""
        gone = next(root for root in map("{}:\\".format, "QXYZBA") if not os.path.exists(root))
        found = paths.Dirs(*(PureWindowsPath(gone, "jobos", name)
                             for name in ("config", "data", "state")))
        # Without the refusal the paths are made here on a system that has no drives.
        with contextlib.chdir(self.tmp), \
                mock.patch.object(files, "private_dir", side_effect=AssertionError("searched")), \
                self.assertRaises(FileNotFoundError) as raised:
            paths.prepare(found)
        self.assertEqual(raised.exception.filename, str(found.config))
        self.assertEqual(raised.exception.strerror, os.strerror(errno.ENOENT))

    def test_directories_that_can_be_made_are_made_and_given_back(self):
        found = self.dirs(self.tmp / "new" / "home")
        self.assertIs(paths.prepare(found), found)
        self.assertIs(paths.prepare(found), found, "they are there already")
        for directory in (found.config, found.data, found.state):
            self.assertTrue(directory.is_dir())


class TheSentence(Refusals):
    """`paths.refused` and the one place that asks it, `cli.main`."""

    def ends_with(self, error):
        """`jobos paths` ends with `error`: what the command did."""
        with mock.patch.object(cli, "_paths", side_effect=error):
            return self.run_command("paths")

    def test_an_error_that_names_a_path_is_the_path_and_the_systems_words(self):
        for name in ("/x/ring", b"/x/ring", Path("/x/ring")):
            with self.subTest(name=name):
                error = PermissionError(errno.EACCES, "Permission denied", name)
                said = f"{os.fsdecode(name)} cannot be used: Permission denied"
                self.assertEqual(paths.refused(error), said)
                self.assertSays(self.ends_with(error), said)

    def test_the_file_that_was_to_be_replaced_is_named_and_not_the_one_written_first(self):
        target = self.tmp / "absent" / "server.json"
        with mock.patch.object(Path, "mkdir"), self.assertRaises(OSError) as raised:
            files.write_atomic(target, "{}")
        self.assertNotEqual(raised.exception.filename, str(target))
        self.assertEqual(paths.refused(raised.exception),
                         f"{target} cannot be used: {os.strerror(errno.ENOENT)}")
        # Any other name is that of the file itself.
        for kept in ("ring/plan.notes.tmp", "ring.0a1b2c3d.tmp/plan", "ring/0a1b2c3d.tmp"):
            with self.subTest(kept=kept):
                self.assertEqual(paths.refused(PermissionError(errno.EACCES, "denied", kept)),
                                 f"{kept} cannot be used: denied")

    def test_an_error_that_names_no_path_keeps_its_traceback(self):
        for error in (ConnectionResetError(errno.ECONNRESET, "Connection reset by peer"),
                      BrokenPipeError(errno.EPIPE, "Broken pipe"), TimeoutError("timed out"),
                      OSError(errno.EBADF, "Bad file descriptor", 7)):
            with self.subTest(error=error):
                self.assertIsNone(paths.refused(error))
                with mock.patch.object(cli, "_paths", side_effect=error), \
                        self.assertRaises(type(error)) as raised:
                    cli.main(["paths"])
                self.assertIs(raised.exception, error)

    def test_any_other_error_keeps_its_traceback(self):
        with mock.patch.object(cli, "_paths", side_effect=KeyError("a fault")), \
                self.assertRaises(KeyError):
            cli.main(["paths"])


class SettingsThatCannotBeRead(Refusals):
    """`jobos server run` beside a `server.json` that the system does not let it read."""

    def setUp(self):
        super().setUp()
        self.home = self.tmp / "home"
        self.dirs = paths.prepare(paths.dirs(env={"JOBOS_HOME": str(self.home)}))
        self.settings = self.dirs.config / "server.json"
        patch = mock.patch.object(files, "PATIENCE", 0)     # which Windows is given to wait
        patch.start()
        self.addCleanup(patch.stop)

    @needs_rights
    def test_the_server_does_not_start_beside_a_file_that_the_account_may_not_read(self):
        self.settings.write_text("{}", encoding="utf-8")
        self.shut(self.settings, 0o000)
        self.assertSays(process("--home", self.home, "server", "run", "--listen", "127.0.0.1:0"),
                        f"the settings file {self.settings} cannot be read: Permission denied")
        self.assertFalse((self.dirs.data / "server.db").exists(), "the records were opened")

    def test_a_directory_in_the_place_of_the_file_on_every_system(self):
        self.settings.mkdir()
        said = words_of(self.settings.read_text)
        with self.assertRaises(ValueError) as refused:
            run.checked_settings(self.dirs)
        self.assertEqual(str(refused.exception),
                         f"the settings file {self.settings} cannot be read: {said}")

    def test_an_error_of_the_system_without_words_is_said_as_it_is(self):
        with mock.patch.object(files, "patiently", side_effect=OSError("no words")), \
                self.assertRaises(ValueError) as refused:
            run.checked_settings(self.dirs)
        self.assertEqual(str(refused.exception),
                         f"the settings file {self.settings} cannot be read: no words")

    def test_no_file_is_no_settings_as_before(self):
        self.assertEqual(run.checked_settings(self.dirs), {})


class APictureThatCannotBeWritten(Refusals):
    """`jobos server frame JOB -o PLACE`."""

    def setUp(self):
        super().setUp()
        self.home = self.tmp / "home"
        dirs = paths.prepare(paths.dirs(env={"JOBOS_HOME": str(self.home)}))
        store = Store(run.store_path(dirs))
        try:
            store.add_job("acme", "Acme Ltd")
            client, _ = store.pair(store.invite("acme"), "laptop", "linux")
            store.record_segment(client.id, "acme", ring.segment_name("v", T0), "v", T0, 1000,
                                 "0" * 64)
        finally:
            store.close()
        patch = mock.patch.object(timeline, "frame", lambda *_: b"\xff\xd8 a picture")
        patch.start()
        self.addCleanup(patch.stop)

    def frame(self, *words):
        return self.run_command("--home", self.home, "server", "frame", "acme", *words)

    @needs_rights
    def test_a_directory_that_is_not_there_and_cannot_be_made(self):
        target = self.closed() / "missing" / "screen.jpg"
        self.assertSays(self.frame("-o", target),
                        f"the picture cannot be written to {target}: Permission denied")

    @needs_rights
    def test_a_directory_that_the_account_may_not_write(self):
        target = self.closed() / "screen.jpg"
        self.assertSays(self.frame("-o", target),
                        f"the picture cannot be written to {target}: Permission denied")

    def test_a_directory_in_the_place_of_the_file_is_told_that_a_file_is_wanted(self):
        """With a name that works when it is given."""
        name = self.given_name()
        for place in ("pictures", str(self.tmp / "pictures"), "."):
            with self.subTest(place=place):
                (self.tmp / "pictures").mkdir(exist_ok=True)
                target = Path(place)
                self.assertSays(self.frame("-o", place),
                                f"{target} is a directory, and -o wants the name of a file, "
                                f"such as {target / name}")
                self.assertEqual(self.left_behind(), [])
                code, out, err = self.frame("-o", target / name)
                self.assertEqual((code, err), (0, ""))
                self.assertTrue(out.startswith(str(target / name)), out)
                (self.tmp / target / name).unlink()

    def given_name(self):
        """The name that a picture is given without `-o`."""
        code, out, err = self.frame()
        self.assertEqual((code, err), (0, ""))
        name = out.split()[0]
        self.assertRegex(name, r"\Aacme-\d{8}T\d{6}\.jpg\Z")
        (self.tmp / name).unlink()
        return name

    def left_behind(self):
        return sorted(str(path) for path in self.tmp.rglob("*.tmp"))

    def test_a_file_in_the_place_of_the_directory_on_every_system(self):
        target = self.file / "screen.jpg"
        said = words_of(lambda: self.file.mkdir(parents=True, exist_ok=True))
        self.assertSays(self.frame("-o", target),
                        f"the picture cannot be written to {target}: {said}")

    def test_a_full_disk_is_said_with_the_picture_that_was_to_be_written(self):
        """The system names no file when a write fails."""
        full = OSError(errno.ENOSPC, "No space left on device")
        with mock.patch.object(files, "write_atomic", side_effect=full):
            self.assertSays(self.frame("-o", "screen.jpg"), "the picture cannot be written to "
                                                            "screen.jpg: No space left on device")
        with mock.patch.object(files, "write_atomic", side_effect=OSError("no words")):
            self.assertSays(self.frame("-o", "screen.jpg"),
                            "the picture cannot be written to screen.jpg: no words")

    def test_a_picture_that_can_be_written_is_written_as_before(self):
        code, out, err = self.frame("-o", "new/screen.jpg")
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.startswith(f"{Path('new/screen.jpg')}  ("), out)
        self.assertEqual((self.tmp / "new" / "screen.jpg").read_bytes(), b"\xff\xd8 a picture")


if __name__ == "__main__":
    unittest.main()
