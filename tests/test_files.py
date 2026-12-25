import os
import stat
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from jobos import files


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

    @unittest.skipUnless(os.name == "posix", "mode bits are a POSIX matter")
    def test_private_file_is_readable_by_its_owner_alone(self):
        target = self.dir / "token"
        files.write_atomic(target, "secret", private=True)
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)

    @unittest.skipUnless(os.name == "posix", "mode bits are a POSIX matter")
    def test_ordinary_file_is_readable(self):
        target = self.dir / "status.json"
        files.write_atomic(target, "{}")
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o644)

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
        (self.dir / "taken").write_text("x", encoding="utf-8")
        with self.assertRaises(NotADirectoryError):
            files.private_dir(self.dir / "taken")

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
