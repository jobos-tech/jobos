import os
import stat
import tempfile
import unittest
from pathlib import Path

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


if __name__ == "__main__":
    unittest.main()
