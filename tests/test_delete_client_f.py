"""What is still here of a stretch after its removal. The recordings are looked for once more,
because one can have been moved in between. And where the ring itself cannot be found, nobody says
that this computer has nothing: the deletion stays until the ring is known again."""

import contextlib
import dataclasses
import errno
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from jobos import files, ring
from jobos.client import api, deletions, pairing
from jobos.client import run as client_run
from tests import care_client_support as support

T0, NOW = support.T0, support.NOW

FIRST, LAST = T0 + 300, T0 + 600


class TheSecondLook(support.Computer):
    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch("jobos.autostart.runs", return_value=False))
        self.gone, self.other = self.recording("v", FIRST), self.recording("a", FIRST)
        self.newest = self.recording("v", T0 + 900)

    def before_its_removal(self, name, happens):
        """Let this happen to the recording `name` when it is about to be removed."""
        remove = files.remove

        def removes(path):
            if Path(path) == self.root / name:
                happens(Path(path))
            return remove(path)

        return mock.patch.object(files, "remove", removes)

    def deletes(self):
        return self.delete("--from", str(FIRST), "--to", str(LAST))

    def moves(self):
        """Another command sets the recording aside, as pairing a computer anew does."""
        where = self.aside()
        return self.before_its_removal(self.gone, lambda path: path.rename(where / path.name))

    def test_one_that_is_moved_aside_in_between_goes_at_the_next_pass(self):
        with self.moves():
            status, out, err = self.deletes()
        self.assertEqual(status, 1)
        self.assertIn("Deleted here: 1 recording from ", out)
        self.assertEqual(err, (
            "jobos: something of that time is still on this computer. Nothing of it is sent, and "
            "the recorder deletes it as soon as it can.\n"))
        [aside] = client_run.set_aside_dir(self.dirs).iterdir()
        self.assertEqual([path.name for path in aside.iterdir()], [self.gone])
        self.assertEqual((self.entry().here, self.entry().shut), (True, True))
        self.clock.now += deletions.AT_WORK_SECONDS
        self.loop().step()
        self.assertEqual((list(aside.iterdir()), deletions.entries(self.dirs)), ([], []))

    def test_only_what_was_removed_is_counted(self):
        entry = self.deletion(FIRST, LAST)
        with self.moves():
            done = deletions.clear(self.dirs, entry, closed=True)
        self.assertEqual([one.path.name for one in done.removed], [self.other])
        self.assertEqual((done.kept, done.failed, done.entry.here), ([], [], True))

    def test_one_that_went_by_another_road_is_neither_counted_nor_left(self):
        (self.root / self.other).unlink()
        with self.before_its_removal(self.gone, os.unlink):
            status, out, err = self.deletes()
        self.assertEqual((status, err), (0, ""))
        self.assertIn("\nNothing of that time was on this computer.\n", out)
        self.assertEqual(deletions.entries(self.dirs), [])

    def test_one_that_appears_while_a_recorder_runs_is_not_taken_for_closed(self):
        """The second look knows no more of the writers than the first."""
        entry = self.deletion(T0 + 900, NOW)
        done = deletions.clear(self.dirs, entry, closed=False)
        self.assertEqual([one.path.name for one in done.kept], [self.newest])
        self.assertEqual((done.entry.here, done.entry.shut), (True, False))


class Settings(support.Computer):
    def setUp(self):
        super().setUp()
        self.settings = self.dirs.config / "recorder.json"

    def refused(self):
        """The system refuses the recorder's settings file, as without the right to read it."""
        read = files.read_json

        def reads(path, default=None):
            if path == self.settings:
                raise PermissionError(errno.EACCES, "Permission denied", str(path))
            return read(path, default)

        return mock.patch.object(files, "read_json", reads)


class WhereTheRingIs(Settings):
    """What the recorder's settings file says of it. The recorder waits for the directory that is
    named there, and does not start with a name that is no text or with a file that holds no JSON
    object."""

    def setUp(self):
        super().setUp()
        self.elsewhere = self.home / "elsewhere"
        self.elsewhere.mkdir()
        self.default = self.dirs.data / "ring"

    def says(self, text):
        self.settings.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
        return pairing.ring_dir(self.dirs), pairing.ring_unknown(self.dirs)

    def test_it_is_known(self):
        self.assertEqual((pairing.ring_dir(self.dirs), pairing.ring_unknown(self.dirs)),
                         (self.default, None), "without a file")
        for text, where in (("{}", self.default), ('{"fps": 5}', self.default),
                            (json.dumps({"root": str(self.elsewhere)}), self.elsewhere)):
            with self.subTest(text):
                self.assertEqual(self.says(text), (where, None))
        self.root.rmdir()
        self.assertEqual(self.says("{}"), (self.default, None), "nothing was recorded so far")

    def test_the_directory_that_is_named_is_not_there(self):
        for missing in (self.elsewhere / "ring", self.settings):        # the second is a file
            with self.subTest(missing.name):
                where, why = self.says(json.dumps({"root": str(missing)}))
                self.assertEqual((where, why), (missing, (
                    f"The directory that `root` in {self.settings} names is not there: {missing}. "
                    "Attach the volume that it is on, or correct the setting.")))

    def test_the_name_is_no_whole_path(self):
        """The recorder takes a path that is not whole from the directory that it was started in,
        which is right in its own process, where the uploader runs, and a guess in a command."""
        said = (f"`root` in {self.settings} does not name a directory by its whole path. Correct "
                "the setting.")
        for root in (5, 0, 1.5, None, True, [str(self.elsewhere)], {}, ""):
            with self.subTest(root):
                self.assertEqual(self.says(json.dumps({"root": root})), (self.default, said))
        for root in ("rec", os.path.join("a", "ring"), "~/ring"):
            with self.subTest(root):
                self.assertEqual(self.says(json.dumps({"root": root})), (Path(root), said))

    def test_the_file_holds_no_settings(self):
        said = (f"{self.settings}, which can name another directory for the recordings, does not "
                "hold a JSON object. Correct the file.")
        for text in ("", "[]", "null", '"text"', '{"root": ', b"\xff\xfe{", "5"):
            with self.subTest(text):
                self.assertEqual(self.says(text), (self.default, said))

    def test_a_file_that_the_system_refuses_is_an_error(self):
        """With the default ring in its place `jobos client stop` would say that no recorder runs,
        and nobody can tell that."""
        for asks in (pairing.ring_dir, pairing.ring_unknown):
            with self.subTest(asks.__name__), self.refused(), \
                    self.assertRaises(PermissionError) as raised:
                asks(self.dirs)
            self.assertEqual(raised.exception.filename, str(self.settings))


class ADeletionWithoutTheRing(Settings):
    """The ring is on a volume that is not attached, or the file that names it is damaged."""

    def setUp(self):
        super().setUp()
        self.volume, self.detached = self.home / "volume", self.home / "detached"
        self.volume.mkdir()
        self.whole = json.dumps({"root": str(self.volume)})
        self.settings.write_text(self.whole, encoding="utf-8")
        self.gone = self.recording("v", FIRST, where=self.volume)
        self.newest = self.recording("v", T0 + 900, where=self.volume)
        self.server.older = True        # so the question goes by what can be

    def cases(self):
        """What hides the ring, and what brings it back."""
        return (
            ("no volume", lambda: self.volume.rename(self.detached),
             lambda: self.detached.rename(self.volume)),
            ("no JSON", lambda: self.settings.write_text("{", encoding="utf-8"),
             lambda: self.settings.write_text(self.whole, encoding="utf-8")),
            ("a number", lambda: self.settings.write_text('{"root": 5}', encoding="utf-8"),
             lambda: self.settings.write_text(self.whole, encoding="utf-8")),
        )

    def hidden(self):
        for name, hides, shows in self.cases():
            self.recording("v", FIRST, where=self.volume)
            self.server.kept.clear()
            hides()
            yield name, shows

    def step(self):
        """One pass of the loop, whose lines in the log are held by other tests."""
        with self.assertLogs("jobos.client"):
            client_run.log.info("a pass")
            self.loop().step()

    def test_the_command_says_so_and_the_loop_removes_it_once_the_ring_is_there(self):
        for name, shows in self.hidden():
            with self.subTest(name):
                why = pairing.ring_unknown(self.dirs)
                status, out, err = self.delete("--from", str(FIRST), "--to", str(LAST))
                self.assertIn(": the recordings in its ring, which is not found now, and on its "
                              "server (Acme Ltd) ", self.question)
                self.assertIn("What is deleted here and on the server can reach from "
                              f"{self.at(T0)} to {self.at(LAST + 10)}. ", self.question)
                self.assertNotIn("Nothing of that time was on this computer", out)
                self.assertIn("The server has nothing of that time.\n", out, "which was asked")
                self.assertEqual((status, err), (1, (
                    "jobos: what this computer recorded of that time can still be on it, because "
                    f"its ring is not found now. {why} The deletion is written down: nothing of "
                    "that time is sent, and the recorder deletes it once it finds the ring.\n")))
                self.clock.now += deletions.AT_WORK_SECONDS
                self.step()
                self.assertEqual((self.entry().here, self.entry().shut, self.entry().request),
                                 (True, False, deletions.DONE))
                shows()
                self.step()
                self.assertEqual([one.name for one in ring.list_segments(self.volume)],
                                 [self.newest])
                self.assertEqual(deletions.entries(self.dirs), [])
                self.assertEqual(list(self.server.kept), [self.newest])

    def test_what_was_found_closed_stays_so_while_the_ring_is_away(self):
        """Another program holds the newest recording. When the ring is back nobody waits for the
        recorder to close it once more."""
        self.deletion(T0 + 900, NOW, request=deletions.DONE, shut=True)
        for name, shows in self.hidden():
            with self.subTest(name):
                self.step()
                self.assertEqual((self.entry().here, self.entry().shut), (True, True))
                shows()
        self.step()
        self.assertEqual([one.name for one in ring.list_segments(self.volume)], [self.gone])
        self.assertEqual(deletions.entries(self.dirs), [])

    def test_the_pause_of_a_command_that_is_gone_ends_all_the_same(self):
        """Once the recorder has closed its files, which its status says in the default ring. The
        deletion waits for the ring without it."""
        for name, shows in self.hidden():
            with self.subTest(name):
                left = self.deletion(FIRST, LAST, request=deletions.DONE)
                self.flag.write_text(left.id, encoding="utf-8")
                self.recorder_says("running")
                self.step()
                self.assertTrue(self.flag.exists())
                self.recorder_says("no_signal")
                self.step()
                self.assertFalse(self.flag.exists())
                self.assertEqual((self.entry().here, self.entry().shut), (True, False))
                shows()
                deletions.deletions_file(self.dirs).unlink()

    def test_a_pause_ends_by_what_the_deletion_knows_as_well(self):
        """The recorder had closed every recording of the stretch, and there is no status any more
        that says so. Another program has the newest one open."""
        left = self.deletion(T0 + 900, NOW, shut=True)
        self.flag.write_text(left.id, encoding="utf-8")
        with self.in_use(self.newest):
            self.step()
        self.assertEqual((self.flag.exists(), self.entry().here), (False, True))

    def test_a_computer_that_is_not_paired_writes_it_down_as_well(self):
        pairing.clear(self.dirs)
        for name, shows in self.hidden():
            with self.subTest(name):
                self.assertEqual(self.delete("--from", str(FIRST), "--to", str(LAST))[0], 1)
                self.assertIn(": the recordings in its ring, which is not found now. This "
                              "computer is not paired, ", self.question)
                self.assertIn(f"What is deleted here can reach from {self.at(T0)} to "
                              f"{self.at(LAST + 10)}. ", self.question)
                self.assertTrue(self.entry().here)
                shows()
                self.clock.now += deletions.AT_WORK_SECONDS
                self.step()
                self.assertFalse(self.entry().here)
                deletions.deletions_file(self.dirs).unlink()        # it would stay for good

    def test_what_was_set_aside_is_found_all_the_same(self):
        where = self.aside()
        for name, shows in self.hidden():
            with self.subTest(name):
                self.recording("v", FIRST, where=where, ended=LAST + 40)
                status, out, _err = self.delete("--from", str(FIRST), "--to", str(LAST))
                self.assertIn(": 1 recording here (2.0 KB) and the recordings in its ring, which "
                              "is not found now, and on ", self.question)
                self.assertIn("What is deleted here and on the server can reach from "
                              f"{self.at(T0)} to {self.at(LAST + 40)}. ", self.question)
                self.assertIn("Deleted here: 1 recording from ", out)
                self.assertEqual((status, self.entry().here, list(where.iterdir())), (1, True, []))
                shows()
                deletions.deletions_file(self.dirs).unlink()

    def test_status_says_that_it_waits_for_the_ring(self):
        for name, shows in self.hidden():
            with self.subTest(name):
                deletions.deletions_file(self.dirs).unlink(missing_ok=True)
                self.deletion(FIRST, LAST, request=deletions.DONE)
                why = pairing.ring_unknown(self.dirs)
                self.assertIn(
                    "A deletion is not finished: what this computer recorded from "
                    f"{self.at(FIRST)} to {self.at(LAST)} can still be on it, because its ring is "
                    f"not found now. {why} Nothing of it is sent, and the recorder deletes it once "
                    "it finds the ring, while it runs.\n", self.command("status")[1])
                shows()
                self.assertIn(support.STILL_HERE.format(self.at(FIRST), self.at(LAST)),
                              self.command("status")[1])

    def test_a_settings_file_that_the_system_refuses_keeps_the_deletion(self):
        """No pass sends anything meanwhile, and the command writes no other deletion down."""
        kept = self.deletion(FIRST, LAST, request=deletions.DONE)
        with self.refused():
            with self.assertRaises(PermissionError):
                self.step()
            self.assertEqual(self.command("delete", "--last", "10m", "--yes"), (
                1, "", f"jobos: {self.settings} cannot be used: Permission denied\n"))
        self.assertEqual((self.entry(), self.server.requests), (kept, []))
        self.step()
        self.assertEqual([one.name for one in ring.list_segments(self.volume)], [self.newest])
        self.assertEqual(deletions.entries(self.dirs), [])
        self.assertEqual(list(self.server.kept), [self.newest])

    def test_a_volume_that_comes_back_is_not_delivered_before_the_deletion(self):
        self.volume.rename(self.detached)
        self.delete("--from", str(FIRST), "--to", str(LAST))
        self.detached.rename(self.volume)
        client_run.deliver_the_rest(self.dirs)
        self.assertEqual(list(self.server.kept), [self.newest])

    def test_a_name_that_is_a_number_raises_nothing_in_any_command(self):
        self.settings.write_text('{"root": 5}', encoding="utf-8")
        with mock.patch("jobos.autostart.status", return_value={"installed": False}):
            for words in (("status",), ("status", "--json"), ("pause",), ("resume",),
                          ("upload", "--once"), ("delete", "--last", "10m", "--yes"), ("stop",),
                          ("reader", "status"), ("leave",), ("leave", "--delete-recordings")):
                with self.subTest(words):
                    status, _out, err = self.command(*words)
                    # What was to be deleted can still be there, and no recorder runs.
                    fails = words[0] in ("delete", "resume") or "--delete-recordings" in words
                    self.assertEqual(status, 1 if fails else 0, err)


class ARingThatComesBack(Settings):
    """The directory of the ring is there and empty, as one on the bare mount point of a volume that
    is away. A deletion finds nothing in it and is finished. Then the volume is back, with the
    recordings of the stretch."""

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch("jobos.autostart.runs", return_value=False))
        self.volume, self.detached = self.home / "volume", self.home / "detached"
        self.volume.mkdir()
        self.settings.write_text(json.dumps({"root": str(self.volume)}), encoding="utf-8")
        self.within = [self.recording(track, FIRST, where=self.volume) for track in "va"]
        self.beside = [self.recording("v", T0, ended=FIRST - 1, where=self.volume),
                       self.recording("v", LAST, where=self.volume)]
        self.volume.rename(self.detached)
        self.volume.mkdir()

    def comes_back(self):
        self.volume.rmdir()
        self.detached.rename(self.volume)

    def deletes(self):
        """The command, on the empty directory, and a minute after it."""
        status, out, err = self.delete("--from", str(FIRST), "--to", str(LAST))
        self.assertIn("\nNothing of that time was on this computer.\n", out)
        self.clock.now += deletions.AT_WORK_SECONDS
        return status, err

    def refused(self):
        """Let the server refuse it for good, as one that lets no computer delete."""
        self.server.refuses = (403, "not_allowed", "only the owner deletes recordings here")
        self.assertEqual(self.deletes()[0], 1)
        entry = self.entry()
        self.assertEqual((entry.here, entry.request), (False, deletions.CLOSED))

    def on_the_volume(self):
        return sorted(one.name for one in ring.list_segments(self.volume))

    def assertNeverSent(self):
        """The server has not been asked for a recording of the stretch, let alone been sent one."""
        asked = [path for _method, path in self.server.requests if path.endswith(".mkv")]
        self.assertEqual([path for path in asked if path.rsplit("/", 1)[1] in self.within], [])

    def assertGone(self):
        self.assertEqual(self.on_the_volume(), [self.beside[1]], "the newest stays in the ring")
        self.assertEqual(sorted(self.server.kept), self.beside)
        self.assertNeverSent()

    def test_what_the_server_refused_is_removed_by_the_next_pass_and_not_delivered(self):
        self.refused()
        kept = self.entry()
        self.comes_back()
        self.loop().step()
        self.assertGone()
        self.assertEqual(self.entry(), kept, "the refusal is said for as long as before")

    def test_an_earlier_ring_that_the_settings_name_again(self):
        """The deletion was asked for while they named another directory, which held nothing of
        it."""
        self.comes_back()
        named = self.settings.read_text(encoding="utf-8")
        other = self.home / "other"
        other.mkdir()
        self.settings.write_text(json.dumps({"root": str(other)}), encoding="utf-8")
        self.refused()
        self.settings.write_text(named, encoding="utf-8")
        self.assertIn(support.STILL_HERE.format(self.at(FIRST), self.at(LAST)),
                      self.command("status")[1])
        self.assertEqual(deletions.covered(self.dirs), set(self.within))
        self.loop().step()
        self.assertGone()

    def test_no_pass_delivers_it_before_it_is_removed(self):
        self.refused()
        self.comes_back()
        self.assertEqual(deletions.covered(self.dirs), set(self.within))
        done = client_run.deliver_the_rest(self.dirs)
        self.assertEqual((sorted(done.sent), done.waiting), (self.beside, 0))
        self.assertEqual(self.command("upload", "--once")[0], 0)
        self.assertNeverSent()
        self.assertEqual(client_run.unsent(self.dirs), [])

    def test_status_names_it_as_not_finished_meanwhile(self):
        self.refused()
        still = support.STILL_HERE.format(self.at(FIRST), self.at(LAST))
        self.assertNotIn(still, self.command("status")[1])
        self.comes_back()
        said = self.command("status")[1]
        self.assertIn(still, said)
        self.assertIn(" has not deleted what this computer recorded from ", said)
        self.loop().step()
        self.assertNotIn(still, self.command("status")[1])

    def test_status_does_not_doubt_one_that_was_finished_while_the_ring_is_away_again(self):
        """What the entry noted stands: a look at a ring that is not found tells nothing new."""
        self.refused()
        self.volume.rmdir()
        self.assertIsNotNone(pairing.ring_unknown(self.dirs))
        self.assertFalse(deletions.as_they_stand(self.dirs)[0].here)
        self.assertNotIn("A deletion is not finished: ", self.command("status")[1])

    def test_a_pass_that_finds_nothing_of_one_writes_nothing(self):
        """There is a pass every few seconds, and a refused one stays for good. The newest recording
        began before the stretch, and no writer of a finished one has a file open, also while the
        recorder runs."""
        self.refused()
        self.comes_back()
        for name in (*self.within, self.beside[1]):
            (self.volume / name).unlink()
        with mock.patch("jobos.autostart.runs", return_value=True), \
                mock.patch.object(deletions, "clear", side_effect=AssertionError("gone on with")):
            self.loop().step()

    def test_one_that_waits_for_the_server_is_removed_here_without_it(self):
        self.server.away = True
        self.assertEqual(self.deletes()[0], 1)
        self.assertEqual((self.entry().here, self.entry().request), (False, deletions.WAITING))
        self.comes_back()
        with self.assertLogs("jobos.client", "WARNING"):
            client_run.log.warning("a pass")
            with contextlib.suppress(api.Unreachable):
                self.loop().step()
        self.assertEqual(self.on_the_volume(), self.beside)
        self.server.away = False
        self.loop().step()
        self.assertEqual(deletions.entries(self.dirs), [])
        self.assertGone()

    def test_the_pairing_that_it_was_made_for_does_not_matter(self):
        """This computer has left since and is paired anew, for the same job of the same server, so
        nothing in the ring is set aside."""
        self.server.away = True
        self.deletes()
        deletions.give_up(self.dirs, deletions.waiting(self.dirs))
        self.assertEqual(self.entry().reason, deletions.UNPAIRED)
        self.server.away = False
        pairing.save(self.dirs, dataclasses.replace(self.known, client="c_ba9876543210"))
        self.comes_back()
        self.assertEqual(client_run.set_aside(self.dirs, pairing.load(self.dirs)), ([], None))
        self.loop().step()
        self.assertGone()

    def test_one_that_is_in_use_is_removed_by_a_later_pass(self):
        self.refused()
        self.comes_back()
        with self.in_use(self.within[0]):
            self.loop().step()
        self.assertEqual((self.entry().here, self.entry().shut), (True, True))
        self.assertNeverSent()
        self.loop().step()
        self.assertFalse(self.entry().here)
        self.assertGone()

    def test_what_was_set_aside_goes_as_well(self):
        self.refused()
        where = self.aside()
        self.recording("v", FIRST, where=where)
        self.loop().step()
        self.assertEqual(list(where.iterdir()), [])

    def test_the_newest_that_ended_before_the_stretch_is_delivered_all_the_same(self):
        """While recording is paused, no newer one comes that would show its end. One that is
        finished has found every file closed, so what the file says is believed."""
        self.refused()
        self.comes_back()
        for name in (*self.within, self.beside[1]):
            (self.volume / name).unlink()
        self.assertEqual(deletions.covered(self.dirs), set())
        self.loop().step()
        self.assertEqual(list(self.server.kept), self.beside[:1])
        self.assertEqual(self.on_the_volume(), self.beside[:1])

    def test_one_that_the_server_carried_out_leaves_the_list_and_is_turned_away_there(self):
        self.assertEqual(self.deletes(), (0, ""))
        self.assertEqual(deletions.entries(self.dirs), [])
        self.comes_back()
        with self.assertLogs("jobos.client", "INFO"):
            self.loop().step()
        self.assertEqual(self.on_the_volume(), [self.beside[1]])
        self.assertEqual(sorted(self.server.kept), self.beside)


if __name__ == "__main__":
    unittest.main()
