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

    def test_read_json_gives_the_default_for_a_missing_or_broken_file(self):
        self.assertEqual(files.read_json(self.dir / "absent.json", default={}), {})
        broken = self.dir / "broken.json"
        broken.write_text("{not json", encoding="utf-8")
        self.assertIsNone(files.read_json(broken))


if __name__ == "__main__":
    unittest.main()
