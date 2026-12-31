"""The pause that a deletion makes. It bears the deletion's name, so it ends by itself also where
the command is gone that made it, and a pause of the person's is never ended with it. And the two
moments that the question of `jobos client delete` names."""

import unittest
from unittest import mock

from jobos import files, ring
from jobos.client import deletions, pairing
from jobos.client import run as client_run
from tests import care_client_support as support

T0, NOW = support.T0, support.NOW

ANOTHER = "0123456789abcdef" * 2
"""The identifier of a deletion that is in no list."""

PAUSED = "Recording is paused. `jobos client resume` allows it again.\n"
AS_BEFORE = "Recording is paused, as it was before. `jobos client resume` allows it again.\n"
MEANWHILE = ("Recording is paused, because you paused it meanwhile. `jobos client resume` allows "
             "it again.\n")
BY_ITSELF = ("Recording is paused for a deletion. The recorder ends that pause by itself, as soon "
             "as it has closed its files and deleted what is to go.\n")
GOES_ON = "Recording goes on.\n"


class Pauses(support.Computer):
    """A computer with a recording that is closed and the two that are being written."""

    def setUp(self):
        super().setUp()
        self.closed = self.recording("v", T0 + 600, ended=T0 + 899)
        self.newest = [self.recording(track, T0 + 900, ended=NOW - 1) for track in "av"]

    def whose(self):
        """The text of the flag, None where there is no pause."""
        return files.patiently(self.flag.read_text, "utf-8") if self.flag.exists() else None

    def while_it_waits(self, happens):
        """Let this happen at the first look of the command that waits for the recorder, and hold
        what the flag says at each look, before it happens."""
        closes, self.looks = self.clock.passes, []

        def passes():
            self.looks.append(self.whose())
            if len(self.looks) == 1:
                happens()
            closes()

        self.clock.passes = passes


class TheCommand(Pauses):
    def test_its_pause_bears_the_identifier_of_the_deletion_and_ends_with_it(self):
        self.a_recorder_runs()
        self.while_it_waits(lambda: None)
        status, out, err = self.delete("--last", "10m")
        self.assertEqual((status, err), (0, ""))
        self.assertIn(GOES_ON, out)
        [asked] = self.server.asked
        self.assertEqual(set(self.looks), {asked["id"]})
        self.assertIsNone(self.whose())

    def test_a_pause_that_is_there_is_left_with_its_text(self):
        for text, said in (("", AS_BEFORE), (ANOTHER, BY_ITSELF)):
            with self.subTest(text):
                self.flag.write_text(text, encoding="utf-8")
                self.recorder_says("no_signal")
                with mock.patch("jobos.autostart.runs", return_value=True):
                    status, out, err = self.delete("--last", "10m")
                self.assertEqual((status, err, self.whose()), (0, "", text))
                self.assertIn(said, out)
                self.assertNotIn(GOES_ON, out)

    def test_pause_makes_the_pause_the_persons_also_while_the_command_waits(self):
        self.a_recorder_runs()
        self.while_it_waits(lambda: self.command("pause"))
        status, out, err = self.delete("--last", "10m")
        self.assertEqual((status, err), (0, ""))
        self.assertIn(MEANWHILE, out)
        self.assertNotIn(GOES_ON, out)
        self.assertEqual((self.whose(), self.in_the_ring()), ("", []))
        self.assertEqual((len(self.looks[0]), set(self.looks[1:])), (32, {""}))

    def test_a_pause_that_the_person_makes_after_it_is_said_as_well(self):
        """The command's own had ended, or it had needed none."""
        for runs in (True, False):
            with self.subTest(runs):
                for track in "av":
                    self.recording(track, T0 + 900, ended=NOW - 1)
                self.a_recorder_runs(closes_after=0)
                self.server.sees = lambda path: self.command("pause")
                with mock.patch("jobos.autostart.runs", return_value=runs):
                    status, out, err = self.delete("--last", "10m")
                self.assertEqual((status, err, self.whose()), (0, "", ""))
                self.assertIn(MEANWHILE, out)
                self.server.sees = lambda path: None
                self.command("resume")
                self.assertFalse(self.flag.exists())

    def test_a_pause_that_takes_the_place_of_another_deletions_is_the_persons(self):
        self.flag.write_text(ANOTHER, encoding="utf-8")
        self.a_recorder_runs()
        self.while_it_waits(lambda: self.command("pause"))
        status, out, err = self.delete("--last", "10m")
        self.assertEqual((status, err, self.whose()), (0, "", ""))
        self.assertIn(MEANWHILE, out)

    def test_resume_ends_the_wait_and_what_is_kept_goes_later(self):
        """The recorder goes on writing the files that it had not closed. They hold moments of the
        stretch, so they go once it has begun the next ones."""
        self.a_recorder_runs(closes_after=5)
        self.while_it_waits(lambda: self.command("resume"))
        status, out, err = self.delete("--last", "10m")
        self.assertEqual((status, len(self.looks), self.whose()), (1, 1, None))
        self.assertIn(GOES_ON, out)
        self.assertEqual(err, (
            "jobos: recording was allowed again before the recorder had closed its files, so "
            f"{self.newest[0]} and {self.newest[1]} were not deleted: it may still be writing "
            "them. Nothing of them is sent, and the recorder deletes them as soon as it can. To go "
            "on at once: `jobos client stop`, then the same command.\n"))
        self.clock.now = T0 + 1230
        following = [self.recording(track, T0 + 1200) for track in "av"]
        self.assertEqual(self.entry().here, True)
        self.loop().step()
        self.assertEqual((self.in_the_ring(), sorted(self.server.kept)), (following, following))
        self.assertEqual(deletions.entries(self.dirs), [])

    def test_a_recorder_that_does_not_close_its_files_leaves_its_pause_in_force(self):
        self.a_recorder_runs(closes_after=None)
        status, out, err = self.delete("--last", "10m")
        self.assertEqual((status, self.whose()), (1, self.entry().id))
        self.assertIn(BY_ITSELF, out)
        self.assertNotIn(GOES_ON, out)
        self.assertEqual(err, (
            f"jobos: the recorder did not close its files within 20 seconds, so {self.newest[0]} "
            f"and {self.newest[1]} were not deleted: it may still be writing them. Nothing of them "
            "is sent, and the recorder deletes them as soon as it can. To go on at once: `jobos "
            "client stop`, then the same command.\n"))

    def test_an_error_on_the_way_ends_its_pause_and_no_other(self):
        self.a_recorder_runs()
        for text in (None, "", ANOTHER):
            with self.subTest(text):
                if text is not None:
                    self.flag.write_text(text, encoding="utf-8")
                with mock.patch.object(deletions, "clear", side_effect=OSError(5, "no", "ring")):
                    self.assertEqual(self.delete("--last", "10m")[0], 1)
                self.assertEqual(self.whose(), text)


class ACommandThatIsGone(Pauses):
    """A terminal that was closed, or a kill, after the entry was written and recording paused."""

    def setUp(self):
        super().setUp()
        self.left = self.deletion(NOW - 600, None, ago=60)
        self.flag.write_text(self.left.id, encoding="utf-8")
        self.recorder_says("running")

    def step(self):
        """One pass of the loop, whose lines in the log are held by other tests."""
        with self.assertLogs("jobos.client"):
            client_run.log.info("a pass")
            self.loop().step()

    def test_the_loop_ends_the_pause_once_the_recorder_has_closed_its_files(self):
        self.step()
        self.assertEqual((self.whose(), self.in_the_ring()), (self.left.id, self.newest))
        self.recorder_says("no_signal")
        self.step()
        self.assertEqual((self.whose(), self.in_the_ring()), (None, []))
        self.assertEqual((deletions.entries(self.dirs), self.server.kept), ([], {}))

    def test_it_leaves_it_to_a_command_that_may_be_at_work(self):
        """Also where that one has removed everything, and is about to end its pause."""
        self.recorder_says("no_signal")
        self.clock.now -= 1
        for more in ({}, {"shut": True}):
            deletions.note(self.dirs, self.left, **more)
            self.step()
            self.assertEqual((self.whose(), len(self.in_the_ring())), (self.left.id, 3))
        self.clock.now += 1
        self.step()
        self.assertEqual((self.whose(), self.in_the_ring()), (None, []))

    def test_it_ends_it_although_a_file_cannot_be_removed(self):
        """The recorder has closed it, so nobody waits for the recorder any more."""
        self.recorder_says("no_signal")
        with self.in_use(self.newest[0]):
            self.step()
        self.assertEqual((self.whose(), self.in_the_ring()), (None, self.newest[:1]))
        self.assertEqual((self.entry().here, self.entry().shut), (True, True))

    def test_it_ends_it_where_no_recording_of_the_stretch_is_left(self):
        """Whatever the recorder says of its files."""
        for name in self.in_the_ring():
            files.remove(self.root / name)
        self.step()
        self.assertIsNone(self.whose())

    def test_it_ends_it_for_an_entry_that_has_nothing_to_do_here_any_more(self):
        for name in self.in_the_ring():
            files.remove(self.root / name)
        deletions.note(self.dirs, self.left, here=False)
        self.server.refuses = 503, "busy", "not now"
        self.step()
        self.assertEqual((self.whose(), self.entry().shut), (None, False))

    def test_it_ends_it_although_the_server_is_away(self):
        self.recorder_says("no_signal")
        self.server.away = True
        with self.assertRaises(client_run.Unreachable):
            self.loop().step()
        self.assertEqual((self.whose(), self.in_the_ring()), (None, []))
        self.assertEqual(self.entry().request, deletions.WAITING)

    def test_it_ends_one_whose_deletion_is_not_in_the_list(self):
        """The person moved a list away that could not be read, or the command was ended between its
        last two steps."""
        for paired in (True, False):
            with self.subTest(paired):
                deletions.deletions_file(self.dirs).unlink()
                self.flag.write_text(ANOTHER, encoding="utf-8")
                self.deletion(T0, T0 + 1)
                if not paired:
                    pairing.clear(self.dirs)
                self.step()
                self.assertIsNone(self.whose())

    def test_it_ends_nobody_elses_pause(self):
        """The person's has no text. Another part of JobOS can give its own."""
        for text in (b"", b"\n", b"leaving", self.left.id.encode() + b"\n", b"\xff\xfe\x00"):
            with self.subTest(text):
                self.flag.write_bytes(text)
                self.recorder_says("no_signal")
                self.step()
                self.assertEqual(self.flag.read_bytes(), text)
                self.assertIn(PAUSED, self.command("status")[1])
        self.assertEqual(self.in_the_ring(), [], "and goes on with the deletion")

    def test_a_deletion_that_is_done_does_not_end_the_pause_of_another(self):
        self.deletion(T0 + 600, T0 + 601)
        self.step()
        self.assertEqual([entry.id for entry in deletions.entries(self.dirs)], [self.left.id])
        self.assertEqual(self.whose(), self.left.id)

    def test_it_stays_while_the_list_cannot_be_read(self):
        """Nobody knows then whether its deletion is finished."""
        deletions.deletions_file(self.dirs).write_bytes(b"[")
        self.recorder_says("no_signal")
        with self.assertRaises(OSError):
            self.step()
        self.assertEqual(self.whose(), self.left.id)

    def test_status_says_that_it_ends_by_itself(self):
        out = self.command("status")[1]
        self.assertIn(BY_ITSELF, out)
        self.assertNotIn("`jobos client resume`", out)
        self.assertEqual(self.command("pause"), (0, PAUSED, ""))
        out = self.command("status")[1]
        self.assertIn(PAUSED, out)
        self.assertNotIn(BY_ITSELF, out)

    def test_a_recorder_whose_settings_name_a_ring_and_no_place_for_its_status(self):
        """It writes its status into the default ring then, and its recordings into the other."""
        elsewhere = self.home / "elsewhere"
        elsewhere.mkdir()
        for name in self.in_the_ring():
            (self.root / name).rename(elsewhere / name)
        files.write_json(self.dirs.config / "recorder.json", {"root": str(elsewhere)})
        self.step()
        self.assertEqual(self.whose(), self.left.id)
        self.recorder_says("no_signal")
        self.step()
        self.assertEqual((self.whose(), ring.list_segments(elsewhere)), (None, []))


class TheTwoMomentsOfTheQuestion(support.Computer):
    """The first and the last that a recording can reach which holds a moment of the stretch, on a
    computer whose recordings are all with a server that does not say what it has."""

    def setUp(self):
        super().setUp()
        self.server.older = True
        self.enterContext(mock.patch("jobos.autostart.runs", return_value=False))

    def names(self, begins, ends, stretch):
        """Hold that the question names this stretch and then these two moments, None for now."""
        first, last = stretch
        self.delete("--from", str(first), "--to", str(last), types="n")
        self.assertIn(f" from {self.at(first)} to {self.at(last)}: ", self.question)
        until = "now" if ends is None else self.at(ends)
        self.assertIn(f"hat is deleted on the server can reach from {self.at(begins)} to {until}. ",
                      self.question)

    def test_the_first(self):
        """Up to ten seconds after a period has begun, the recording of the one before can go on."""
        self.assertEqual(ring.LATE_SECONDS, 10)
        for first, begins in ((T0 + 309, T0), (T0 + 310, T0), (T0 + 311, T0 + 300)):
            with self.subTest(first - T0):
                self.names(begins, T0 + 610, (first, T0 + 400))
                self.assertTrue(ring.may_hold(begins, None, first, T0 + 400))
                self.assertFalse(ring.may_hold(begins - 1, None, first, T0 + 400))

    def test_the_last(self):
        """That of the recording that holds the last second, which can go on for ten more."""
        for last, ends in ((T0 + 599, T0 + 610), (T0 + 600, T0 + 610), (T0 + 601, T0 + 910)):
            with self.subTest(last - T0):
                self.names(T0 + 300, ends, (T0 + 400, last))
                self.assertTrue(ring.may_hold(last - 1, None, ends, last))
                self.assertFalse(ring.may_hold(last - 1, None, ends + 1, ends + 2))

    def test_the_last_is_now_where_it_is_not_over(self):
        for now, ends in ((T0 + 909, None), (T0 + 910, None), (T0 + 911, T0 + 910)):
            with self.subTest(now - T0):
                self.clock.now = now
                self.names(T0 + 600, ends, (T0 + 700, T0 + 800))

    def test_neither_is_nearer_for_what_is_here(self):
        """This computer does not know what the server has beside it: here a recording that begins
        with the period, and there the one before it that went on for some seconds."""
        self.recording("v", T0 + 300, ended=T0 + 599)
        self.server.kept[ring.segment_name("a", T0)] = (T0, T0 + 306)
        self.names(T0, T0 + 610, (T0 + 305, T0 + 400))
        self.assertEqual(self.delete("--from", str(T0 + 305), "--to", str(T0 + 400))[0], 0)
        self.assertEqual((self.in_the_ring(), self.server.kept), ([], {}), "and both go")

    def test_what_is_here_can_reach_further(self):
        """The computer slept while it recorded."""
        self.recording("v", T0 - 600, ended=T0 + 800)
        self.recording("v", T0 + 900)
        self.names(T0 - 600, T0 + 800, (T0 + 100, T0 + 200))

    def test_no_moment_is_before_the_clocks_beginning(self):
        self.names(0, 310, (5, 100))


if __name__ == "__main__":
    unittest.main()
