"""What `jobos client join` and `jobos client leave` say where the directory of the recordings is
not found. Neither can look into it then, and what it holds stays there as it is."""

import errno
import json
import unittest
from unittest import mock

from jobos import files, ring
from jobos.client import leaving, pairing
from tests import test_pairing_since as since

T0 = since.T0
LEFT = "This computer no longer records for Acme Ltd."


class NotFound(since.AnotherJob):
    """The computer is paired for acme, and has recorded into a directory on a volume."""

    def setUp(self):
        super().setUp()
        self.settings = self.client_dirs.config / "recorder.json"
        self.made = self.record("v", T0)
        self.aside = self.volume.with_name("in a drawer")

    def goes(self):
        self.volume.rename(self.aside)

    def comes_back(self):
        self.aside.rename(self.volume)

    def ways(self):
        """The three ways in which the directory is not found, each with what makes it so, and with
        what `pairing.ring_unknown` says of it."""
        named = self.volume / "ring"
        return (
            (self.goes, f"The directory that `root` in {self.settings} names is not there: "
                        f"{named}. Attach the volume that it is on, or correct the setting."),
            (lambda: self.settings.write_text("{", encoding="utf-8"),
             f"{self.settings}, which can name another directory for the recordings, does not hold "
             "a JSON object. Correct the file."),
            (lambda: self.settings.write_text('{"root": "rec"}', encoding="utf-8"),
             f"`root` in {self.settings} does not name a directory by its whole path. Correct the "
             "setting."))

    def hidden(self, number):
        """Have the directory not found in the way with this number, on a computer that has not met
        the others. Returns why it is not."""
        if number:
            self.doCleanups()
            self.setUp()
        hides, why = self.ways()[number]
        hides()
        return why


class Joins(NotFound):
    SAID = ("This command could not look for recordings of an earlier pairing. {} What lies there "
            "from before this computer recorded for Globex is not sent to this server, and the "
            "recorder sets it aside once it finds the directory.")

    def joins(self, job="globex", name="Globex"):
        """`join` of the other tests gives every job one name."""
        self.server("job", "add", job, "--name", name)
        invite = json.loads(self.server("invite", job, "--url", self.url, "--json")[1])
        return self.command(self.client_home, *invite["command"].split()[1:], "--name", "laptop")

    def test_it_could_not_look_and_what_becomes_of_what_is_there(self):
        for number in range(3):
            with self.subTest(number):
                why = self.hidden(number)
                self.client("leave")
                self.assertEqual(self.joins(), (0, (
                    f"This computer is paired for Globex: what it records goes to {self.url}.\n"
                    f"{self.SAID.format(why)}\n"), ""))

    def test_it_is_as_the_command_says(self):
        self.goes()
        self.client("leave")
        self.joins()
        self.comes_back()
        new = self.record("v", since.GLOBEX + 200)
        self.client("upload", "--once")
        self.assertEqual((self.arrived("acme"), self.arrived("globex")), ([], [new]))
        self.assertEqual(list(self.set_aside()), [self.made])

    def test_so_it_is_for_the_same_job_whose_recordings_are_sent(self):
        """What lies there is from before the job only where it is older than the first pairing for
        it, which the computer has had since the day before."""
        older = self.record("v", T0 - 86400 - 300)
        self.goes()
        self.client("leave")
        out = self.joins("acme", "Acme Ltd")[1]
        self.assertIn("from before this computer recorded for Acme Ltd is not sent", out)
        self.comes_back()
        self.client("upload", "--once")
        self.assertEqual(self.arrived("acme"), [self.made])
        self.assertEqual(list(self.set_aside()), [older])

    def test_settings_that_the_system_refuses_end_the_pairing_on_both_sides(self):
        """Nobody can tell then where the recordings are. The server has made the pairing by the
        time that this comes out."""
        self.client("leave")
        read = files.read_json

        def reads(path, default=None):
            if path == self.settings:
                raise PermissionError(errno.EACCES, "Permission denied", str(path))
            return read(path, default)

        with mock.patch.object(files, "read_json", reads):
            code, out, err = self.joins()
        self.assertEqual((code, out), (1, ""))
        self.assertIn("This computer was not paired. The code is used up", err)
        self.assertIsNone(pairing.load(self.client_dirs))
        listed = json.loads(self.server("clients", "--json")[1])
        self.assertEqual([one["left_at"] is None for one in listed], [False, False])

    def test_nothing_is_said_where_the_directory_is_there(self):
        self.client("leave", "--delete-recordings")
        self.assertEqual(self.joins(), (0, (
            f"This computer is paired for Globex: what it records goes to {self.url}.\n"), ""))


class Leaves(NotFound):
    STAYS = ("What this computer recorded can be in a directory that was not found, and was "
             "neither delivered nor deleted there. {} After that, `jobos client leave "
             "--delete-recordings` deletes what is there.")
    KEPT = ("jobos: the recordings could not be deleted. What this computer recorded can be in a "
            "directory that was not found. {} Then give the same command once more.")

    def has_left(self):
        """That the pairing has ended on both sides."""
        self.assertIsNone(pairing.load(self.client_dirs))
        self.assertFalse(pairing.paired_flag(self.client_dirs).exists())
        [listed] = json.loads(self.server("clients", "--json")[1])
        self.assertIsNotNone(listed["left_at"])

    def test_it_says_that_what_is_there_was_neither_delivered_nor_deleted(self):
        for number in range(3):
            with self.subTest(number):
                why = self.hidden(number)
                self.assertEqual(self.client("leave"),
                                 (0, f"{LEFT}\n{self.STAYS.format(why)}\n", ""))
                self.has_left()

    def test_with_the_option_it_ends_the_pairing_and_fails(self):
        for number in range(3):
            with self.subTest(number):
                why = self.hidden(number)
                self.assertEqual(self.client("leave", "--delete-recordings"),
                                 (1, f"{LEFT}\n", f"{self.KEPT.format(why)}\n"))
                self.has_left()

    def test_the_same_command_deletes_them_once_the_directory_is_there(self):
        self.goes()
        self.assertEqual(self.client("leave", "--delete-recordings")[0], 1)
        self.comes_back()
        self.assertEqual(self.client("leave", "--delete-recordings"),
                         (0, "This computer was not paired.\n", ""))
        self.assertEqual(ring.list_segments(self.volume / "ring"), [])

    def test_a_volume_that_comes_back_meanwhile_has_been_looked_into(self):
        """The delivery and the server take their time. What counts is what the end found."""
        self.goes()
        ends = pairing.clear

        def ends_then_is_back(dirs):
            ends(dirs)
            self.comes_back()

        with mock.patch.object(pairing, "clear", ends_then_is_back):
            self.assertEqual(self.client("leave", "--delete-recordings"), (0, f"{LEFT}\n", ""))
        self.assertEqual(ring.list_segments(self.volume / "ring"), [])

    def test_what_is_in_the_default_directory_is_told_and_deleted_as_before(self):
        """Settings that are damaged name none, and the default one is looked into."""
        self.settings.write_text("{", encoding="utf-8")
        there = self.record("v", T0 + 300)
        root = self.client_dirs.data / "ring"
        self.assertTrue((root / there).exists())
        out = self.client("leave")[1]
        self.assertIn(f"1 recording (2.0 KB) that was not sent is still in {root}.", out)
        self.assertIn("neither delivered nor deleted there", out)
        self.assertEqual(self.client("leave", "--delete-recordings")[0], 1)
        self.assertEqual(ring.list_segments(root), [])

    def test_a_computer_that_has_recorded_nothing_has_its_directory(self):
        """Without settings the directory is the default one, which the recorder makes."""
        self.settings.unlink()
        self.assertFalse((self.client_dirs.data / "ring").exists())
        self.assertEqual(self.client("leave", "--delete-recordings"), (0, f"{LEFT}\n", ""))

    def test_whoever_leaves_in_another_way_learns_it_as_well(self):
        self.goes()
        with self.at(self.client_home):
            left = leaving.leave(self.client_dirs)
        self.assertEqual(left.unknown, self.ways()[0][1])
        self.comes_back()
        with self.at(self.client_home):
            self.assertIsNone(leaving.leave(self.client_dirs).unknown)


if __name__ == "__main__":
    unittest.main()
