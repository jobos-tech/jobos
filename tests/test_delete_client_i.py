"""A deletion beside a recorder that goes by earlier settings. They name another directory by now,
and a deletion looks into that one, while the recorder still records into the one that it was
started with. What lies there is not deleted. The command says so, and the deletion is not
finished."""

import json
import unittest
from unittest import mock

from jobos import files, ring
from jobos.client import deletions, pairing
from jobos.client import run as client_run
from jobos.client.recorder import supervisor
from tests import care_client_support as support

T0, NOW = support.T0, support.NOW

NOTHING = "Nothing of that time was on this computer.\n"
PLAN = " It does not delete {} in {}, where the recorder records. It cannot be undone."


class EarlierSettings(support.Computer):
    """The settings name the directory `named`. The recorder was started when they named `earlier`,
    unless a test says something else."""

    def setUp(self):
        super().setUp()
        self.settings = self.dirs.config / "recorder.json"
        self.named, self.earlier = self.home / "named", self.home / "earlier"
        for place in (self.named, self.earlier):
            place.mkdir()
        self.names(self.named)
        # A lock that is held is asked for three times. No other program asks here, so no try has
        # to wait for the next.
        self.enterContext(mock.patch.object(supervisor, "LOCK_PAUSE", 0))

    def names(self, root):
        files.write_json(self.settings, {"root": str(root)})

    def records_into(self, place, noted=True, **says):
        """Let a recorder run that has claimed `place`. Its status says `says` as well."""
        lock = supervisor.claim(str(place))
        self.addCleanup(lock.close)
        if noted:
            files.write_json(pairing.ring_note(self.dirs), {"ring": str(place)})
        files.write_json(place / "status.json", {
            "video": {"state": "running"}, "audio": {"state": "running"}, **says})
        return lock

    def ends(self, lock):
        """The recorder ends in order."""
        lock.close()
        files.remove(pairing.ring_note(self.dirs))

    def two_of_the_last_minutes(self, place):
        """One recording that is finished and one that the recorder is writing."""
        return [self.recording("v", T0 + 600, where=place),
                self.recording("v", T0 + 900, ended=NOW - 1, where=place)]

    def left(self, place):
        return [one.name for one in ring.list_segments(place)]

    def step(self):
        """One pass of the loop, once the command is no longer at work. Its lines in the log are
        held by other tests."""
        self.clock.now += deletions.AT_WORK_SECONDS
        with self.assertLogs("jobos.client"):
            client_run.log.info("a pass")
            self.loop().step()

    def sentence(self, place, count):
        are, them = ("1 recording of that time is not deleted. It is", "file") if count == 1 else (
            f"{count} recordings of that time are not deleted. They are", "files")
        return (f"jobos: {are} in {place}, where the recorder records: it was started before "
                "its settings were changed, and a deletion looks into the directory that they name "
                f"now. Name {place} as `root` in {self.settings} and give the same command once "
                f"more, or remove the {them} there by hand.\n")


class TheCommand(EarlierSettings):
    def setUp(self):
        super().setUp()
        self.server.older = True        # so the question is about this computer

    def test_it_names_the_directory_and_says_what_to_do(self):
        for place in (self.earlier, self.root):         # the second is the default ring
            finished, _written = self.two_of_the_last_minutes(place)
            for count, held in ((2, "2 recordings of that time (4.0 KB)"),
                                (1, "1 recording of that time (2.0 KB)")):
                with self.subTest(place=place.name, count=count), self.records_into(place):
                    inside = self.left(place)
                    status, out, err = self.delete("--last", "10m")
                    self.assertEqual((status, err), (1, self.sentence(place, count)))
                    self.assertNotIn(NOTHING, out)
                    self.assertIn(": no recordings in the directory that the recorder's settings "
                                  "name now, and on its server (Acme Ltd) ", self.question)
                    self.assertIn(PLAN.format(held, place), self.question)
                    self.assertEqual(self.left(place), inside)
                    self.assertIsNone(pairing.whose_pause(self.dirs), "nothing is to be closed")
                (place / finished).unlink(missing_ok=True)

    def test_the_directory_that_is_named_and_the_server_lose_the_stretch(self):
        inside = self.two_of_the_last_minutes(self.earlier)
        self.recording("v", T0 + 600, where=self.named)
        self.server.kept["v-there"] = (T0 + 600, T0 + 899)
        self.records_into(self.earlier)
        status, out, err = self.delete("--last", "10m")
        self.assertIn(": 1 recording here (2.0 KB), and on its server ", self.question)
        self.assertIn("Deleted here: 1 recording from ", out)
        self.assertIn("Deleted on the server: 1 recording from ", out)
        self.assertEqual((status, err), (1, self.sentence(self.earlier, 2)))
        self.assertEqual((self.left(self.named), self.server.kept), ([], {}))
        self.assertEqual(self.left(self.earlier), inside)

    def test_nothing_is_said_where_nothing_of_the_time_is_there(self):
        """The first ended before it, and the second began after it."""
        self.recording("v", T0, ended=T0 + 200, where=self.earlier)
        self.recording("v", T0 + 900, ended=NOW - 1, where=self.earlier)
        self.records_into(self.earlier)
        status, out, err = self.delete("--from", str(T0 + 400), "--to", str(T0 + 500))
        self.assertEqual((status, err), (0, ""))
        self.assertIn(": no recordings here, and on its server ", self.question)
        self.assertNotIn("does not delete", self.question)
        self.assertIn(NOTHING, out)
        self.assertEqual(deletions.entries(self.dirs), [])

    def test_a_computer_that_is_not_paired_is_told_as_well(self):
        pairing.clear(self.dirs)
        self.two_of_the_last_minutes(self.earlier)
        self.records_into(self.earlier)
        status, _out, err = self.delete("--last", "10m")
        self.assertEqual((status, err), (1, self.sentence(self.earlier, 2)))
        self.assertIn("This computer is not paired, so no server is asked."
                      + PLAN.format("2 recordings of that time (4.0 KB)", self.earlier),
                      self.question, "and nothing goes that could reach further")
        self.assertTrue(self.entry().here)

    def test_a_ring_that_is_not_found_is_said_beside_it(self):
        self.names(self.home / "away")
        self.two_of_the_last_minutes(self.earlier)
        self.records_into(self.earlier)
        status, _out, err = self.delete("--last", "10m")
        self.assertIn(": the recordings in its ring, which is not found now, and on ",
                      self.question)
        self.assertIn(PLAN.format("2 recordings of that time (4.0 KB)", self.earlier),
                      self.question)
        said = self.sentence(self.earlier, 2)
        self.assertEqual((status, err[:len(said)]), (1, said))
        self.assertRegex(err[len(said):], "^jobos: what this computer recorded of that time can "
                                          "still be on it, because its ring is not found now. "
                                          "[^\n]*\n$")


class TheList(EarlierSettings):
    def setUp(self):
        super().setUp()
        self.inside = self.two_of_the_last_minutes(self.earlier)
        self.lock = self.records_into(self.earlier)
        self.assertEqual(self.delete("--last", "10m")[0], 1)

    def stands(self):
        entry = self.entry()
        return entry.here, entry.shut, entry.request

    def test_the_loop_finishes_it_once_the_settings_name_that_directory_again(self):
        """Until then no pass finishes it, or sends what is there. The recording that the recorder
        is writing goes when it is finished: nobody has seen it closed."""
        self.step()
        self.assertEqual((self.stands(), self.left(self.earlier)),
                         ((True, False, deletions.DONE), self.inside))
        self.names(self.earlier)
        self.step()
        self.assertEqual((self.stands(), self.left(self.earlier)),
                         ((True, False, deletions.DONE), self.inside[1:]))
        following = self.recording("v", T0 + 1200, where=self.earlier)
        self.step()
        self.assertEqual((deletions.entries(self.dirs), self.left(self.earlier)), ([], [following]))
        self.assertEqual(set(self.server.kept) - {following}, set())

    def test_it_is_finished_as_well_where_the_recorder_ends_before_the_setting_is_corrected(self):
        self.ends(self.lock)
        client_run.deliver_the_rest(self.dirs)      # with which `jobos client run` ends
        self.names(self.earlier)
        self.records_into(self.earlier)
        following = self.recording("v", T0 + 1200, where=self.earlier)
        self.step()
        self.assertEqual((deletions.entries(self.dirs), self.left(self.earlier)), ([], [following]))

    def test_status_says_what_it_says_of_every_unfinished_one(self):
        first, last = self.entry().first, self.entry().last
        self.assertIn(support.STILL_HERE.format(self.at(first), self.at(last)),
                      self.command("status")[1].splitlines())
        [told] = json.loads(self.command("status", "--json")[1])["deletions"]
        self.assertEqual((told["here"], told["from"], told["to"]), (True, first, last))

    def test_what_was_removed_there_by_hand_is_not_left(self):
        for name in self.inside:
            (self.earlier / name).unlink()
        self.assertNotIn("A deletion is not finished", self.command("status")[1])
        self.step()
        self.assertEqual(deletions.entries(self.dirs), [])

    def test_a_pause_that_a_command_has_left_behind_ends(self):
        """Nobody would see that recorder close its files (`run.closed_for_a_pause`)."""
        self.flag.write_text(self.entry().id, encoding="utf-8")
        self.step()
        self.assertEqual((self.flag.exists(), self.entry().here), (False, True))


class WhereTheRecorderRecords(EarlierSettings):
    def test_an_earlier_directory(self):
        """Also where the settings of that recorder name another place for its status."""
        self.records_into(self.earlier)
        self.assertEqual(pairing.earlier_ring(self.dirs), self.earlier)
        (self.earlier / "status.json").unlink()
        self.assertEqual(pairing.earlier_ring(self.dirs), self.earlier)

    def test_the_default_one_of_a_recorder_that_notes_nothing(self):
        self.records_into(self.root, noted=False)
        self.assertEqual(pairing.earlier_ring(self.dirs), self.root)

    def test_none(self):
        """No recorder runs, it records where the settings say, or it waits and records nothing."""
        self.records_into(self.earlier).close()
        for name in (self.named, self.home / "away"):
            with self.subTest(name=name):
                self.names(name)
                self.assertIsNone(pairing.earlier_ring(self.dirs))
        for name, place, says in (
                (self.named, self.named, {}), (self.earlier / ".." / "named", self.named, {}),
                (self.named, self.root, {"ring_away": "The directory is not there."})):
            with self.subTest(name=name, place=place), self.records_into(place, **says):
                self.names(name)
                self.assertIsNone(pairing.earlier_ring(self.dirs))


if __name__ == "__main__":
    unittest.main()
