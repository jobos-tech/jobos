import errno
import os
import shutil
import stat
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from jobos import files, paths


def another_volume(case, volume):
    """Let the directory `volume` be on a file system of its own for the rest of this test: the
    system renames no file from there to another place, or the other way."""
    replace = os.replace

    def refused(source, target):
        if (volume in Path(source).parents) != (volume in Path(target).parents):
            raise OSError(errno.EXDEV, "Invalid cross-device link", str(source), None, str(target))
        return replace(source, target)

    case.enterContext(mock.patch.object(os, "replace", refused))


class AtomicFiles(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def test_write_creates_missing_directories(self):
        target = self.dir / "a" / "b" / "value.json"
        files.write_json(target, {"n": 1})
        self.assertEqual(files.read_json(target), {"n": 1})

    def test_write_replaces_and_leaves_no_temporary_file(self):
        target = self.dir / "value.txt"
        files.write_atomic(target, "one")
        files.write_atomic(target, "two")
        self.assertEqual(target.read_text(encoding="utf-8"), "two")
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["value.txt"])

    def test_an_error_of_the_write_names_the_file(self):
        """The system names none where a disk has no room left for what is written. A command says
        by the path and the words of the error what is in the way (`paths.refused`)."""
        target = self.dir / "value.txt"
        files.write_atomic(target, "one")
        full = OSError(errno.ENOSPC, "No space left on device")
        with mock.patch.object(os, "fsync", side_effect=full), \
                self.assertRaises(OSError) as raised:
            files.write_atomic(target, "two")
        self.assertEqual(paths.refused(raised.exception),
                         f"{target} cannot be used: No space left on device")
        self.assertEqual(target.read_text(encoding="utf-8"), "one")
        self.assertEqual(os.listdir(self.dir), ["value.txt"])

    def test_every_other_error_of_it_stays_as_it_is(self):
        named = PermissionError(errno.EACCES, "Permission denied", "/another/file")
        for error in (named, KeyboardInterrupt()):
            with self.subTest(error), mock.patch.object(os, "fsync", side_effect=error), \
                    self.assertRaises(type(error)) as raised:
                files.write_atomic(self.dir / "value.txt", "one")
            self.assertIs(raised.exception, error)
        self.assertEqual(named.filename, "/another/file")
        self.assertEqual(os.listdir(self.dir), [])

    def test_a_file_that_is_no_longer_the_same_is_not_replaced(self):
        target = self.dir / "value.txt"
        self.assertIs(files.write_atomic(target, "one", still=lambda: not target.exists()), True)
        self.assertIs(files.write_atomic(target, "two", still=lambda: not target.exists()), False)
        self.assertEqual(target.read_text(encoding="utf-8"), "one")
        self.assertEqual([p.name for p in self.dir.iterdir()], ["value.txt"])

    def test_that_is_asked_again_before_each_further_try(self):
        """Windows refuses while another program has the file open, which may be writing it."""
        target = self.dir / "value.txt"
        files.write_atomic(target, "one")
        same = iter([True, False])
        with mock.patch.object(files, "WINDOWS", True), \
                mock.patch.object(files.time, "sleep"), \
                mock.patch.object(files.os, "replace", side_effect=PermissionError):
            self.assertIs(files.write_atomic(target, "two", still=lambda: next(same)), False)
        self.assertEqual(target.read_text(encoding="utf-8"), "one")
        self.assertEqual([p.name for p in self.dir.iterdir()], ["value.txt"])

    @unittest.skipUnless(os.name == "posix", "mode bits are a POSIX matter")
    def test_private_file_is_readable_by_its_owner_alone(self):
        target = self.dir / "token"
        files.write_atomic(target, "secret", private=True)
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)

    @unittest.skipUnless(os.name == "posix", "mode bits are a POSIX matter")
    def test_an_ordinary_file_has_the_rights_that_the_umask_gives(self):
        target = self.dir / "status.json"
        self.addCleanup(os.umask, os.umask(0))
        for umask, rights in ((0o022, 0o644), (0o077, 0o600), (0o002, 0o664)):
            os.umask(umask)
            files.write_atomic(target, "{}")
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), rights)
            files.write_atomic(target, "{}", private=True)
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)
            files.write_atomic(target, "{}", mode=0o640)
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o640)
            self.assertEqual(os.umask(umask), umask, "it is as it was")

    @unittest.skipUnless(os.name == "posix", "mode bits are a POSIX matter")
    def test_a_private_directory_is_made_for_its_owner_alone(self):
        made = files.private_dir(self.dir / "one" / "two")
        self.assertEqual(stat.S_IMODE(made.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE((self.dir / "one").stat().st_mode), 0o700)

    @unittest.skipUnless(os.name == "posix", "mode bits are a POSIX matter")
    def test_an_existing_directory_keeps_its_mode(self):
        shared = self.dir / "shared"
        shared.mkdir(mode=0o755)
        os.chmod(shared, 0o755)
        files.private_dir(shared)
        self.assertEqual(stat.S_IMODE(shared.stat().st_mode), 0o755)

    def test_a_file_in_the_way_of_a_directory_is_an_error(self):
        """It has a number and names the path, so that a command can say what is in the way."""
        (self.dir / "taken").write_text("x", encoding="utf-8")
        with self.assertRaises(NotADirectoryError) as raised:
            files.private_dir(self.dir / "taken")
        self.assertEqual((raised.exception.errno, raised.exception.filename),
                         (errno.ENOTDIR, str(self.dir / "taken")))

    def test_read_json_gives_the_default_for_a_missing_or_broken_file(self):
        self.assertEqual(files.read_json(self.dir / "absent.json", default={}), {})
        broken = self.dir / "broken.json"
        broken.write_text("{not json", encoding="utf-8")
        self.assertIsNone(files.read_json(broken))

    def test_read_json_reads_past_a_byte_order_mark(self):
        """Editors and shells on Windows put the mark in front of text that they write as
        UTF-8. Such a file holds what the person wrote."""
        marked = self.dir / "marked.json"
        marked.write_bytes(b"\xef\xbb\xbf" + b'{\n  "listen": "127.0.0.1:8760"\n}\n')
        self.assertEqual(files.read_json(marked, default={}), {"listen": "127.0.0.1:8760"})
        marked.write_bytes(b"\xef\xbb\xbf" + b"{not json")
        self.assertEqual(files.read_json(marked, default={}), {}, "the mark makes no JSON")

    def test_read_json_gives_the_default_for_a_file_that_is_not_text_in_utf_8(self):
        """Such a file is no JSON, as a file is none that holds half an object."""
        other = self.dir / "other.json"
        for content in ('{"listen": "127.0.0.1:8760"}'.encode("utf-16"), b'{"name": "\xff"}'):
            with self.subTest(content=content):
                other.write_bytes(content)
                self.assertIsNone(files.read_json(other))
                self.assertEqual(files.read_json(other, default={}), {})


class Patience(unittest.TestCase):
    """What Windows refuses while another program has a file open is tried again."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        sleeping = mock.patch.object(files.time, "sleep")
        self.sleep = sleeping.start()
        self.addCleanup(sleeping.stop)

    def refusing(self, times, error=PermissionError):
        calls = []

        def action(*arguments):
            calls.append(arguments)
            if len(calls) <= times:
                raise error(13, "in use")
            return "done"
        return action, calls

    def test_on_windows_a_refused_action_is_tried_again(self):
        action, calls = self.refusing(3)
        with mock.patch.object(files, "WINDOWS", True):
            self.assertEqual(files.patiently(action, "a", "b"), "done")
        self.assertEqual(calls, [("a", "b")] * 4)
        self.assertEqual(self.sleep.call_count, 3)

    def test_on_windows_patience_ends(self):
        action, calls = self.refusing(10 ** 6)
        with mock.patch.object(files, "WINDOWS", True), self.assertRaises(PermissionError):
            files.patiently(action)
        self.assertEqual(len(calls), files.PATIENCE + 1)

    def test_on_windows_another_error_is_not_waited_out(self):
        action, calls = self.refusing(5, error=FileNotFoundError)
        with mock.patch.object(files, "WINDOWS", True), self.assertRaises(FileNotFoundError):
            files.patiently(action)
        self.assertEqual(len(calls), 1)

    def test_elsewhere_a_refusal_is_final(self):
        action, calls = self.refusing(1)
        with mock.patch.object(files, "WINDOWS", False), self.assertRaises(PermissionError):
            files.patiently(action)
        self.assertEqual(len(calls), 1)
        self.sleep.assert_not_called()

    def test_remove_says_whether_there_was_a_file(self):
        target = self.dir / "flag"
        target.write_text("x", encoding="utf-8")
        self.assertTrue(files.remove(target))
        self.assertFalse(target.exists())
        self.assertFalse(files.remove(target))


class WrittenToADrive(unittest.TestCase):
    """What a Mac is asked for beside `fsync`, which leaves a file in a memory of the drive."""

    def syncs(self, number):
        """Whether the plain request follows on an answer with this error."""
        refused = mock.Mock(side_effect=OSError(number, os.strerror(number)))
        with mock.patch.object(files, "fcntl", SimpleNamespace(F_FULLFSYNC=51, fcntl=refused)), \
                mock.patch.object(os, "fsync") as plain:
            try:
                files.sync(7, through=True)
            except OSError as error:
                self.assertEqual(error.errno, number)
                plain.assert_not_called()
                return False
        plain.assert_called_once_with(7)
        return True

    def test_a_volume_that_does_not_know_the_request_is_given_the_plain_one(self):
        for number in (errno.ENOTSUP, errno.EINVAL, errno.ENOTTY):
            with self.subTest(errno.errorcode[number]):
                self.assertTrue(self.syncs(number))

    def test_a_disk_that_has_not_taken_the_file_is_no_such_volume(self):
        for number in (errno.EIO, errno.ENOSPC, errno.EDQUOT):
            with self.subTest(errno.errorcode[number]):
                self.assertFalse(self.syncs(number))


class Moved(unittest.TestCase):
    """A file that is moved, on one volume and to another one."""

    WRITTEN = 1773483300_123456700      # to the tenth of a microsecond, as Windows keeps it

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.volume, self.home = Path(tmp.name) / "volume", Path(tmp.name) / "home"
        self.volume.mkdir()
        self.home.mkdir()
        self.source, self.target = self.volume / "one.mkv", self.home / "one.mkv"
        self.content = os.urandom(3_000_000)
        self.source.write_bytes(self.content)
        os.utime(self.source, ns=(self.WRITTEN, self.WRITTEN))

    def assertMoved(self):
        self.assertEqual(self.target.read_bytes(), self.content)
        self.assertEqual(self.target.stat().st_mtime_ns // 1000, self.WRITTEN // 1000)
        self.assertEqual((list(self.volume.iterdir()), list(self.home.iterdir())),
                         ([], [self.target]))

    def assertNotMoved(self, error, words, where=None):
        """That the move fails with this error, and that nothing of the file is at the new place."""
        with self.assertRaises(OSError) as raised:
            files.move(self.source, self.target, keep_free=1000)
        self.assertEqual((raised.exception.errno, raised.exception.filename),
                         (error, str(where or self.source)))
        self.assertIn(words, raised.exception.strerror)
        self.assertEqual(list(self.home.iterdir()), [])

    def assertStays(self):
        self.assertEqual(self.source.read_bytes(), self.content)

    def test_on_one_volume(self):
        with mock.patch.object(files.shutil, "copyfileobj") as copies:
            files.move(self.source, self.target)
        self.assertMoved()
        copies.assert_not_called()

    def test_to_another_volume(self):
        another_volume(self, self.volume)
        files.move(self.source, self.target)
        self.assertMoved()

    def test_the_copy_is_on_the_disk_before_the_file_goes(self):
        another_volume(self, self.volume)
        done, sync, replace, unlink = [], os.fsync, os.replace, os.unlink
        with mock.patch.object(os, "fsync", lambda handle: (done.append("synced"), sync(handle))), \
                mock.patch.object(os, "replace", lambda source, target: (
                    replace(source, target), done.append("in its place"))), \
                mock.patch.object(os, "unlink", lambda path: (
                    done.append("removed"), unlink(path))):
            files.move(self.source, self.target)
        self.assertEqual(done, ["synced", "in its place", "removed"])
        self.assertMoved()

    def test_a_refusal_for_another_reason_is_no_other_volume(self):
        refused = PermissionError(errno.EACCES, "Permission denied", str(self.source))
        with mock.patch.object(os, "replace", side_effect=refused), \
                mock.patch.object(files.time, "sleep"), \
                mock.patch.object(files.shutil, "copyfileobj") as copies:
            self.assertNotMoved(errno.EACCES, "Permission denied")
        copies.assert_not_called()
        self.assertStays()

    def test_no_copy_is_made_where_too_little_is_free(self):
        another_volume(self, self.volume)
        for free, moved in ((len(self.content) + 999, False), (len(self.content) + 1000, True)):
            with self.subTest(moved=moved), mock.patch.object(
                    files.shutil, "disk_usage", return_value=SimpleNamespace(free=free)) as asked:
                if moved:
                    files.move(self.source, self.target, keep_free=1000)
                    self.assertMoved()
                else:
                    self.assertNotMoved(errno.ENOSPC, "too little is free there", self.home)
                    self.assertStays()
                asked.assert_called_once_with(self.home)

    def test_none_is_made_where_the_file_could_not_be_removed_afterward(self):
        """As on a volume that is mounted for reading alone."""
        another_volume(self, self.volume)
        with mock.patch.object(os, "access", lambda path, mode: (path, mode) != (
                self.volume, os.W_OK)), mock.patch.object(files.shutil, "copyfileobj") as copies:
            self.assertNotMoved(errno.EACCES, "nothing can be removed from its directory")
        copies.assert_not_called()
        self.assertStays()

    def test_none_stays_where_the_system_does_not_remove_the_file(self):
        """Windows removes none that a program has open."""
        another_volume(self, self.volume)
        remove = files.remove

        def refused(path):
            if path == self.source:
                raise PermissionError(errno.EACCES, "in use", str(path))
            return remove(path)

        with mock.patch.object(files, "remove", refused):
            self.assertNotMoved(errno.EACCES, "in use")
        self.assertStays()

    def while_it_is_copied(self, happens):
        """Let this happen once every byte is copied, and before the copy gets its name."""
        another_volume(self, self.volume)
        copy = shutil.copyfileobj

        def copies(source, out):
            copy(source, out)
            happens()

        return mock.patch.object(files.shutil, "copyfileobj", copies)

    def test_one_that_grows_while_it_is_copied_stays(self):
        with self.while_it_is_copied(lambda: self.grow()):
            self.assertNotMoved(errno.EBUSY, "it is still being written")
        self.assertStays()

    def grow(self):
        with open(self.source, "ab") as writer:
            writer.write(b"more")
        os.utime(self.source, ns=(self.WRITTEN, self.WRITTEN))      # Windows can leave it there
        self.content += b"more"

    def test_one_that_is_written_anew_while_it_is_copied_stays(self):
        with self.while_it_is_copied(lambda: os.utime(self.source)):
            self.assertNotMoved(errno.EBUSY, "it is still being written")
        self.assertStays()

    def test_a_copy_that_breaks_off_leaves_nothing(self):
        def full():
            raise OSError(errno.ENOSPC, "No space left on device", str(self.source))

        with self.while_it_is_copied(full):
            self.assertNotMoved(errno.ENOSPC, "No space left on device")
        self.assertStays()

    def test_one_that_is_removed_while_it_is_copied_is_gone(self):
        """A person has deleted it, or the recorder has made room."""
        another_volume(self, self.volume)
        remove = files.remove

        def gone(path):
            if path == self.source:
                os.unlink(path)
            return remove(path)

        with mock.patch.object(files, "remove", gone):
            self.assertNotMoved(errno.ENOENT, os.strerror(errno.ENOENT))
        self.assertFalse(self.source.exists())


class ReadForLong(unittest.TestCase):
    """One program has a file open for long, and another one removes it or moves it."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "a.mkv"
        self.path.write_bytes(b"its beginning")
        self.held = open(self.path, "rb", buffering=0, opener=files.removable)
        self.addCleanup(self.held.close)

    def test_it_is_gone_at_once_and_can_be_read_on(self):
        with open(self.path, "ab") as out:
            out.write(b" and more")
        os.unlink(self.path)
        self.assertEqual(os.listdir(self.path.parent), [])
        self.assertEqual(self.held.read(), b"its beginning and more")

    def test_it_can_be_moved(self):
        os.replace(self.path, self.path.with_name("b.mkv"))
        self.assertEqual(os.listdir(self.path.parent), ["b.mkv"])
        self.assertEqual(self.held.read(), b"its beginning")

    def test_a_file_that_is_not_there_is_the_error_of_every_open(self):
        with self.assertRaises(FileNotFoundError):
            open(self.path.with_name("none.mkv"), "rb", opener=files.removable)


@unittest.skipUnless(os.name == "nt", "only Windows refuses a file that is in use")
class InUseOnWindows(unittest.TestCase):
    """The real thing: another reader holds the file for a moment."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.target = Path(tmp.name) / "value.json"
        files.write_json(self.target, {"n": 1})
        self.holder = open(self.target, "rb")
        self.addCleanup(self.holder.close)
        timer = threading.Timer(0.35, self.holder.close)
        timer.start()
        self.addCleanup(timer.join)

    def test_the_system_refuses_while_the_file_is_held(self):
        with self.assertRaises(PermissionError):
            os.unlink(self.target)

    def test_it_is_removed_once_the_reader_lets_go(self):
        self.assertTrue(files.remove(self.target))
        self.assertFalse(self.target.exists())

    def test_it_is_replaced_once_the_reader_lets_go(self):
        files.write_json(self.target, {"n": 2})
        self.assertEqual(files.read_json(self.target), {"n": 2})


if __name__ == "__main__":
    unittest.main()
