"""`jobos client delete`: what it asks, in which order it does what, and what it says."""

import contextlib
import io
import json
import shutil
import unittest
from datetime import date, datetime, timedelta
from unittest import mock

from jobos import cli, files, ring
from jobos.client import cli as client_cli
from jobos.client import deletions, pairing
from jobos.client import run as client_run
from jobos.server import cli as server_cli
from tests import care_client_support as support
from tests.documents import flat

T0, NOW = support.T0, support.NOW

FIRST = NOW - 600
"""Where the stretch of `--last 10m` begins: 2 minutes and 31 seconds into the second period."""

LOGS = ("The logs of this computer are kept: they say when it recorded, and nothing of what it "
        "recorded.\n")
WHOLE = "A recording that holds some of that time is deleted as a whole, and any other stays. "
GOES_ON = "Recording goes on.\n"
PAUSED = "Recording is paused, as it was before. `jobos client resume` allows it again.\n"
FOR_A_DELETION = ("Recording is paused for a deletion. The recorder ends that pause by itself, as "
                  "soon as it has closed its files and deleted what is to go.\n")


class Deletes(support.Computer):
    """The computer with the recordings of four periods, the last of which are being written, and a
    server that has those of the first three."""

    def setUp(self):
        super().setUp()
        self.before = [self.recording(track, T0, ended=T0 + 299) for track in "av"]
        self.within = [self.recording(track, T0 + 300 * number, ended=T0 + 300 * number + 299)
                       for number in (1, 2) for track in "av"]
        self.newest = [self.recording(track, T0 + 900, ended=NOW - 1) for track in "av"]
        for name in (*self.before, *self.within):
            _track, start = ring.parse_name(name)
            self.server.kept[name] = (start, start + 299)
        self.server.counts.update(meetings=1, notes=1)

    def here(self, count, first, last):
        return (f"Deleted here: {count} recording{'' if count == 1 else 's'} from "
                f"{self.at(first)} to {self.at(last)}.\n")

    def whole(self, begins=T0 + 300, ends=None):
        """How far the recordings reach that went, before the stretch and after it."""
        after = "" if ends is None else f" and up to {self.at(ends)}"
        return (f"Recordings go whole, so a part of what was recorded from {self.at(begins)} on"
                f"{after} went too.\n")

    def everything(self, whole=None, first=FIRST, last=NOW, where="here and on the server"):
        """What stands first where nothing of the time that was asked for is left."""
        whole = self.whole() if whole is None else whole
        return (f"Deleted: everything from {self.at(first)} to {self.at(last)}, {where}."
                f"{' ' if whole else ''}{whole or chr(10)}")

    def there(self, count=4, first=T0 + 300, last=T0 + 899, more=None):
        more = ("; 1 meeting loses the words of that time; 1 record of a meeting is deleted"
                if more is None else more)
        return (f"Deleted on the server: {count} recording{'' if count == 1 else 's'} from "
                f"{self.at(first)} to {self.at(last)}{more}.\n")


class BesideARecorder(Deletes):
    def test_the_recorder_closes_its_files_and_goes_on(self):
        self.a_recorder_runs()
        status, out, err = self.delete("--last", "10m")
        self.assertEqual((status, err), (0, ""))
        self.assertEqual(out, "\n" + self.everything(last=NOW + 4)
                         + self.here(6, T0 + 300, NOW + 4) + self.there() + GOES_ON + LOGS)
        self.assertEqual(self.in_the_ring(), self.before)
        self.assertEqual(sorted(self.server.kept), self.before)
        self.assertFalse(self.flag.exists())
        self.assertEqual(self.server.asked[0]["from"], FIRST, "as it was asked, not as it widened")
        self.assertEqual(self.server.asked[0]["to"], NOW + 4)
        self.assertEqual(deletions.entries(self.dirs), [], "nothing is left to do")

    def test_the_steps_come_in_their_order(self):
        """Look, ask, the entry, the pause, the files, the end of the pause, the server, the
        answer."""
        self.a_recorder_runs()
        steps, closes = [], self.clock.passes
        everything = self.in_the_ring()

        def note(step):
            steps.append((step, len(deletions.entries(self.dirs)), self.flag.exists(),
                          self.in_the_ring() == everything))

        def types():
            note("asked")
            return "y"

        def passes():
            note("waits")
            closes()

        self.clock.passes = passes
        self.server.sees = note
        with mock.patch("builtins.print", side_effect=lambda *_a, **_k: note("says")):
            self.delete("--last", "10m", types=types)
        waits = [step for step in steps if step[0] == "waits"]
        self.assertEqual(steps[:2], [("says", 0, False, True), ("asked", 0, False, True)])
        self.assertEqual(steps[2:2 + len(waits)], [("waits", 1, True, True)] * len(waits))
        self.assertEqual(steps[2 + len(waits):], [("/v1/delete", 1, False, False),
                                                  *[("says", 0, False, False)] * 5])

    def test_one_that_does_not_close_its_files_keeps_the_newest_and_the_pause(self):
        self.a_recorder_runs(closes_after=None)
        status, out, err = self.delete("--last", "10m")
        self.assertEqual(self.clock.now - NOW, deletions.CLOSE_SECONDS)
        self.assertEqual(deletions.CLOSE_SECONDS, 20)
        self.assertEqual((status, out),
                         (1, "\n" + self.here(4, T0 + 300, T0 + 899) + self.there()
                          + self.whole() + FOR_A_DELETION + LOGS))
        self.assertEqual(err, (
            f"jobos: the recorder did not close its files within 20 seconds, so {self.newest[0]} "
            f"and {self.newest[1]} were not deleted: it may still be writing them. Nothing of "
            "them is sent, and the recorder deletes them as soon as it can. To go on at once: "
            "`jobos client stop`, then the same command.\n"))
        self.assertEqual(self.in_the_ring(), [*self.before, *self.newest])
        self.assertTrue(self.flag.exists())
        entry = self.entry()
        self.assertEqual((entry.first, entry.last, entry.here, entry.request),
                         (FIRST, NOW, True, deletions.DONE), "it ends when it was asked for")
        client_run.deliver_the_rest(self.dirs)
        self.assertEqual(sorted(self.server.kept), self.before, "and nothing of them is sent")

    def test_the_same_command_after_the_recorders_end_deletes_the_rest(self):
        self.a_recorder_runs(closes_after=None)
        self.delete("--last", "10m")
        with mock.patch("jobos.autostart.runs", return_value=False):
            status, out, err = self.delete("--last", "10m")
        self.assertEqual((status, err), (0, ""))
        self.assertEqual(out, "\n" + self.everything("", FIRST + 20, NOW + 20)
                         + self.here(2, T0 + 900, NOW - 1)
                         + "The server has nothing of that time.\n" + FOR_A_DELETION + LOGS,
                         "the first one's pause, which the recorder ends when it runs again")
        self.assertEqual(self.in_the_ring(), self.before)

    def test_a_stretch_in_the_past_that_touches_the_file_being_written(self):
        """That file is deleted up to now, and the question says so behind what was asked for."""
        self.server.older = True
        self.a_recorder_runs()
        first, last = T0 + 960, T0 + 1000
        status, out, err = self.delete("--from", str(first), "--to", str(last))
        self.assertIn(f" from {self.at(first)} to {self.at(last)}: 2 recordings here (4.0 KB)",
                      self.question)
        self.assertIn(f"What is deleted here reaches from {self.at(T0 + 900)} to now, ",
                      self.question)
        self.assertEqual((status, err), (0, ""))
        self.assertEqual(out, "\n" + self.here(2, T0 + 900, NOW + 4)
                         + "The server has nothing of that time.\n"
                         + self.whole(T0 + 900, NOW + 4) + GOES_ON + LOGS)
        self.assertEqual(self.in_the_ring(), [*self.before, *self.within])
        self.assertEqual((self.server.asked[0]["from"], self.server.asked[0]["to"]), (first, last))

    def test_a_stretch_that_touches_no_file_being_written_pauses_nothing(self):
        self.a_recorder_runs()
        status, out, _err = self.delete("--from", str(T0 + 320), "--to", str(T0 + 330))
        self.assertEqual((status, self.clock.waits), (0, []))
        self.assertEqual(out, "\n" + self.everything(self.whole(ends=T0 + 599), T0 + 320, T0 + 330)
                         + self.here(2, T0 + 300, T0 + 599)
                         + self.there(2, T0 + 300, T0 + 599) + LOGS)
        self.assertEqual(self.in_the_ring(), [*self.before, *self.within[2:], *self.newest])

    def test_a_pause_that_the_person_made_goes_on_and_is_not_waited_for(self):
        self.a_recorder_runs()
        self.paused_and_closed()
        status, out, _err = self.delete("--last", "10m")
        self.assertEqual((status, self.clock.waits), (0, []))
        self.assertEqual(out, "\n" + self.everything() + self.here(6, T0 + 300, NOW - 1)
                         + self.there() + PAUSED + LOGS)
        self.assertTrue(self.flag.exists())

    def test_what_begins_while_the_ring_is_empty_is_not_part_of_it(self):
        """A recorder that starts to record in this moment is not paused for a file that holds
        nothing of the stretch."""
        for name in self.in_the_ring():
            files.remove(self.root / name)
        self.a_recorder_runs()
        look, looks = deletions.held, []

        def held(dirs, first, last=None, closed=False, looked=None):
            found = look(dirs, first, last, closed, looked)
            looks.append(found)
            if len(looks) == 2:         # the first is for the question
                self.recording("v", NOW)
            return found

        with mock.patch.object(deletions, "held", held):
            status, _out, err = self.delete("--last", "10m")
        self.assertEqual((status, err, self.clock.waits), (0, "", []))
        self.assertEqual(self.in_the_ring(), [ring.segment_name("v", NOW)])
        self.assertEqual(self.server.asked[0]["to"], NOW)

    def test_where_it_cannot_be_told_whether_a_recorder_runs_one_is_taken_to(self):
        self.a_recorder_runs()
        with mock.patch("jobos.autostart.runs", side_effect=OSError(5, "no answer")):
            self.assertEqual(self.delete("--last", "10m")[0], 0)
        self.assertEqual(sum(self.clock.waits), 4.25, "it is waited for until it has closed them")

    def test_ctrl_c_while_it_waits_ends_the_pause_and_leaves_the_deletion_to_the_recorder(self):
        self.a_recorder_runs(closes_after=None)

        def ctrl_c():
            raise KeyboardInterrupt

        self.clock.passes = ctrl_c
        status, out, err = self.delete("--last", "10m")
        self.assertEqual((status, out), (1, "\n\n"))
        self.assertEqual(err, (
            "jobos: the command was ended before it was done. The deletion is written down: "
            "nothing of that time is sent, and the recorder goes on with it by itself.\n"))
        self.assertFalse(self.flag.exists())
        self.assertEqual((self.entry().here, self.entry().request), (True, deletions.WAITING))


class InUse(Deletes):
    """Two recordings of the stretch that another program has open, as a player or a scanner has
    one, so that the system does not remove them: the newest of the sound, and one of the picture
    that is not the newest."""

    def setUp(self):
        super().setUp()
        self.a_recorder_runs()
        self.picture, self.sound = self.used = self.within[1], self.newest[0]

    def deletes(self, *used):
        with self.in_use(*(used or self.used)):
            return self.delete("--last", "10m")

    def a_minute_later(self, *in_use):
        """A pass of the loop when the command has long ended, with these still in use."""
        self.clock.now += deletions.AT_WORK_SECONDS
        with self.in_use(*in_use), self.assertLogs("jobos.client"):
            client_run.log.info("a pass")
            self.loop().step()

    def test_it_is_named_and_recording_goes_on(self):
        """The recorder has closed its files, so it writes to none of them any more."""
        status, out, err = self.deletes(self.picture)
        self.assertEqual((status, out), (1, "\n" + self.here(5, T0 + 300, NOW + 4) + self.there()
                                         + self.whole() + GOES_ON + LOGS))
        self.assertEqual(err, (
            f"jobos: {self.root / self.picture} (in use) could not be deleted. Nothing of it is "
            "sent, and the recorder deletes it as soon as it can.\n"))
        self.assertFalse(self.flag.exists())
        self.assertEqual((self.entry().here, self.entry().last), (True, NOW + 4),
                         "what is recorded from now on is not of the stretch")

    def test_the_loop_removes_it_while_recording_goes_on(self):
        """Once it is free, and the recorder has begun the next file of its track."""
        self.deletes()
        self.assertEqual((self.in_the_ring(), self.flag.exists()),
                         ([*self.before, *self.used], False))
        following = [self.recording(track, NOW + 8) for track in "av"]
        self.assertEqual(deletions.covered(self.dirs), set(self.used))
        self.a_minute_later(*self.used)
        self.assertEqual(self.in_the_ring(), [*self.used, *following])
        self.assertEqual(sorted(self.server.kept), sorted([*self.before, *following]))
        self.a_minute_later()
        self.assertEqual(self.in_the_ring(), following)
        self.assertEqual(sorted(self.server.kept), sorted([*self.before, *following]))
        self.assertEqual(deletions.entries(self.dirs), [])

    def test_it_goes_also_where_its_track_begins_no_other_file(self):
        """As without a microphone, or behind a locked screen. It is the newest of its track then,
        and its writer had closed it before the command tried to remove it."""
        self.deletes()
        picture = self.recording("v", NOW + 8)
        self.a_minute_later(self.sound)
        self.assertEqual(self.in_the_ring(), [self.sound, picture])
        self.assertEqual(sorted(self.server.kept), sorted([*self.before, picture]))
        self.a_minute_later()
        self.assertEqual((self.in_the_ring(), deletions.entries(self.dirs)), ([picture], []))
        self.assertNotIn(self.sound, self.server.kept)

    def test_it_goes_also_after_the_computer_has_left(self):
        """Which ends the recording, so no track begins another file."""
        self.deletes()
        with mock.patch("jobos.autostart.runs", return_value=False), self.in_use(*self.used):
            self.assertEqual(self.command("leave")[0], 0)
        self.assertEqual(self.in_the_ring(), [*self.used])
        self.a_minute_later()
        self.assertEqual((self.in_the_ring(), deletions.entries(self.dirs)), ([], []))
        self.assertEqual(sorted(self.server.kept), self.before)

    def test_a_pause_that_the_person_made_stays_and_the_loop_removes_it_in_the_pause(self):
        self.paused_and_closed()
        status, out, err = self.deletes()
        self.assertEqual((status, out), (1, "\n" + self.here(4, T0 + 300, NOW - 1) + self.there()
                                         + self.whole() + PAUSED + LOGS))
        self.assertEqual(err, (
            f"jobos: {self.root / self.picture} (in use), {self.root / self.sound} (in use) could "
            "not be deleted. Nothing of them is sent, and the recorder deletes them as soon as it "
            "can.\n"))
        self.assertEqual(deletions.covered(self.dirs), set(self.used))
        self.a_minute_later(*self.used)
        self.assertEqual(self.in_the_ring(), [*self.used])
        self.a_minute_later()
        self.assertEqual((self.in_the_ring(), deletions.entries(self.dirs)), ([], []))
        self.assertEqual(sorted(self.server.kept), self.before)
        self.assertTrue(self.flag.exists())

    def test_a_recorder_that_did_not_close_its_files_keeps_the_pause(self):
        """Whatever else could not be removed."""
        self.a_recorder_runs(closes_after=None)
        status, out, err = self.deletes(self.picture)
        self.assertEqual((status, out), (1, "\n" + self.here(3, T0 + 300, T0 + 899)
                                         + self.there() + self.whole() + FOR_A_DELETION + LOGS))
        kept, failed = err.splitlines()
        self.assertIn(f"so {self.newest[0]} and {self.newest[1]} were not deleted: ", kept)
        self.assertIn(" Nothing of them is sent, and the recorder deletes them as soon as it can. "
                      "To go on at once: ", kept)
        self.assertEqual(failed, (
            f"jobos: {self.root / self.picture} (in use) could not be deleted. Nothing of it is "
            "sent, and the recorder deletes it as soon as it can."))
        self.assertTrue(self.flag.exists())
        self.a_minute_later()
        self.assertEqual(self.in_the_ring(), self.newest, "which it may still be writing")


class WithoutARecorder(Deletes):
    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch("jobos.autostart.runs", return_value=False))

    def test_nothing_is_paused_and_the_newest_are_deleted_at_once(self):
        status, out, err = self.delete("--last", "10m")
        self.assertEqual((status, err, self.clock.waits), (0, "", []))
        self.assertEqual(out, "\n" + self.everything() + self.here(6, T0 + 300, NOW - 1)
                         + self.there() + LOGS)
        self.assertEqual(self.in_the_ring(), self.before)
        self.assertFalse(self.flag.exists())

    def test_a_pass_that_runs_while_the_entry_is_written_sends_nothing_more_of_it(self):
        """The pass has begun with the first of the stretch when the person asks."""
        self.server.kept.clear()
        self.server.when[self.within[0]] = lambda: self.delete("--last", "10m")
        done = client_run.deliver_the_rest(self.dirs)
        self.assertEqual((done.sent, done.deleted), (self.before, [self.within[0]]))
        client_run.deliver_the_rest(self.dirs)
        self.assertEqual(sorted(self.server.kept), self.before)

    def test_what_was_set_aside_goes_and_its_job_is_named_in_the_question(self):
        where, other = self.aside("globex"), self.aside("one-more", "20260313T090000")
        kept = self.recording("v", T0 - 300, ended=T0, where=where)
        self.recording("v", T0 + 300, ended=T0 + 500, where=where)
        self.assertEqual(self.delete("--last", "10m", types="n")[0], 1)
        self.assertIn(" 7 recordings here (14.0 KB), and on its server (Acme Ltd) ", self.question)
        self.assertIn(" Of the recordings here, 1 was made for globex: it was set aside when this "
                      "computer was paired anew. ", self.question)
        for track in "av":
            self.recording(track, T0 + 600, ended=T0 + 899, where=other)
        status, out, _err = self.delete("--last", "10m")
        self.assertIn(" Of the recordings here, 1 was made for globex and 2 were made for "
                      "one-more: they were set aside when this computer was paired anew. ",
                      self.question)
        self.assertEqual((status, out.splitlines()[2]), (0, self.here(9, T0 + 300, NOW - 1)[:-1]))
        self.assertEqual([path.name for path in where.iterdir()], [kept])
        self.assertEqual(list(other.iterdir()), [])

    def test_a_job_that_is_not_known_is_said_to_be_none(self):
        self.recording("v", T0 + 300, ended=T0 + 500, where=self.aside("unknown"))
        self.delete("--last", "10m", types="n")
        self.assertIn(" 1 was made for a job that is not known: it was ", self.question)

    def test_what_says_how_the_recorder_did_is_kept_and_so_are_the_logs(self):
        """They hold counts and times, and nothing of what was recorded."""
        kept = {self.root / "status.json": '{"segments": {"video": 4}}',
                self.dirs.state / "capture.json": '{"gate": "recording"}',
                self.dirs.state / "recorder.log": "recorder stopped",
                self.dirs.state / "client.log": "sent 4 segments"}
        for path, text in kept.items():
            path.write_text(text, encoding="utf-8")
        out = self.delete("--last", "10m")[1]
        self.assertTrue(out.endswith(LOGS))
        self.assertEqual({path: path.read_text(encoding="utf-8") for path in kept}, kept)

    def test_no_list_of_the_ring_names_what_is_gone(self):
        names = self.in_the_ring()
        uploaded, tracks = client_run.uploaded_file(self.dirs), self.root / "tracks.json"
        for path in (uploaded, tracks):
            files.write_json(path, {name: [2000, 1] for name in names})
        self.delete("--last", "10m")
        for path in (uploaded, tracks):
            self.assertEqual(sorted(json.loads(path.read_text(encoding="utf-8"))),
                             sorted(self.before))

    def test_a_computer_that_is_not_paired_deletes_what_it_has(self):
        pairing.clear(self.dirs)
        status, out, err = self.delete("--last", "10m")
        self.assertIn(": 6 recordings here (12.0 KB). This computer is not paired, so no server is "
                      "asked. ", self.question)
        self.assertEqual((status, err), (0, ""))
        self.assertEqual(out, "\n" + self.everything(where="here")
                         + self.here(6, T0 + 300, NOW - 1) + LOGS)
        self.assertEqual((self.server.requests, self.entry().here), ([], False))

    def test_there_is_nothing_to_delete_without_a_pairing_and_a_recording(self):
        pairing.clear(self.dirs)
        self.assertEqual(self.delete("--from", str(T0 - 100), "--to", str(T0)), (0, (
            "This computer has no recording of that time, and it is not paired with a server that "
            "could have one. Nothing is to be deleted.\n"), ""))
        self.assertIsNone(self.question)

    def finds_none(self, first, last):
        """What the command says where the ring holds no recording at all."""
        line = " ".join(["jobos client delete --from", datetime.fromtimestamp(first).isoformat(),
                         "--to", datetime.fromtimestamp(last).isoformat()])
        return (1, "", (
            f"jobos: nothing was deleted. There is no recording at all in {self.root}, and this "
            "computer is not paired with a server that could have one. If its recordings lie on a "
            "disk that is not connected, they are still there, and nothing was written down to "
            f"delete them later. Connect the disk and run: {line}\n")), line

    def test_without_a_pairing_an_empty_ring_can_be_a_disk_that_is_away(self):
        """The recordings would be sent once the computer is paired again. The line that is named
        deletes what was asked for, also where `--last` counted from another moment."""
        pairing.clear(self.dirs)
        disk = self.root.with_name("disk")
        self.root.rename(disk)
        self.root.mkdir()                                   # the empty directory in its place
        said, line = self.finds_none(NOW - 600, NOW)
        self.assertEqual(self.delete("--last", "10m"), said)
        self.assertIsNone(self.question)
        self.assertEqual(deletions.entries(self.dirs), [])
        self.root.rmdir()
        disk.rename(self.root)
        self.clock.now += 3600
        self.assertEqual(self.delete(*line.split()[3:])[0], 0)
        self.assertEqual(self.in_the_ring(), self.before)

    def test_it_names_the_time_that_was_asked_for_in_every_form(self):
        pairing.clear(self.dirs)
        for name in self.in_the_ring():
            files.remove(self.root / name)
        self.recorder_says("stopped")                       # a file that is no recording
        for words, first, last in ((("--from", str(T0)), T0, NOW),
                                   (("--from", str(T0), "--to", str(T0 + 60)), T0, T0 + 60)):
            with self.subTest(words):
                self.assertEqual(self.delete(*words), self.finds_none(first, last)[0])

    def test_so_it_is_where_nothing_was_ever_recorded(self):
        pairing.clear(self.dirs)
        shutil.rmtree(self.root)
        self.assertEqual(self.delete("--last", "10m"), self.finds_none(NOW - 600, NOW)[0])

    def taken_away(self):
        """An empty directory in the place of the ring, whose disk is away. Returns what brings the
        disk back, an hour later."""
        disk = self.root.with_name("disk")
        self.root.rename(disk)
        self.root.mkdir()

        def comes_back():
            self.root.rmdir()
            disk.rename(self.root)
            self.clock.now += 3600

        return comes_back

    def test_behind_a_deletion_of_what_was_set_aside_an_empty_ring_is_named_too(self):
        """What the disk holds of that time is neither sent nor kept once it is back: this deletion
        is written down, because the person has agreed to what was found of it."""
        self.recording("v", T0 + 300, ended=T0 + 500, where=self.aside())
        pairing.clear(self.dirs)
        comes_back = self.taken_away()
        self.assertEqual(self.delete("--last", "10m"), (
            1, "\n" + self.here(1, T0 + 300, T0 + 500) + self.whole() + LOGS,
            f"jobos: there is no recording at all in {self.root}. If the recordings of this "
            "computer lie on a disk that is not connected, what they hold of that time is still "
            "there. The deletion is written down: nothing of it is sent, and the recorder deletes "
            "it once the disk is back.\n"))
        comes_back()
        pairing.save(self.dirs, self.known)
        self.server.kept.clear()
        with self.assertLogs("jobos.client"):
            client_run.log.info("a pass")
            self.loop().step()
        self.assertEqual((self.in_the_ring(), sorted(self.server.kept)), (self.before, self.before))

    def test_what_was_never_written_down_is_sent_after_a_pairing_for_the_same_job(self):
        """So the page has a person run the line that the command names."""
        pairing.clear(self.dirs)
        comes_back = self.taken_away()
        self.assertEqual(self.delete("--last", "10m")[0], 1)
        comes_back()
        pairing.save(self.dirs, self.known)
        self.server.kept.clear()
        with self.assertLogs("jobos.client"):
            self.loop().step()
        self.assertLess(set(self.within), set(self.server.kept))
        self.assertIn(
            "On a computer that is not paired there is no server to ask. So where the directory "
            "holds no recording at all, the command says so and ends with an error, because the "
            "volume can be away. If it has deleted recordings of that time that were set aside, "
            "the deletion is written down, and what the volume holds is treated as above. If it "
            "has found nothing, it writes nothing down and names the line to run once the volume "
            "is back. Without that line, what the volume holds of that time is sent once the "
            "computer is paired again for the same job on the same server.",
            flat("docs/privacy.md"))

    def test_a_ring_that_the_deletion_has_emptied_was_not_empty(self):
        pairing.clear(self.dirs)
        status, _out, err = self.delete("--from", str(T0))
        self.assertEqual((status, err, self.in_the_ring()), (0, "", []))

    def test_of_the_ring_of_a_paired_computer_nothing_is_said(self):
        """Its server has what was sent, and is asked."""
        self.taken_away()
        self.assertEqual(self.delete("--last", "10m")[::2], (0, ""))

    def test_a_ring_that_is_not_found_is_named_once(self):
        self.recording("v", T0 + 300, ended=T0 + 500, where=self.aside())
        pairing.clear(self.dirs)
        files.write_json(self.dirs.config / "recorder.json", {"root": f"{self.root}-elsewhere"})
        status, _out, err = self.delete("--last", "10m")
        self.assertEqual((status, err.count("jobos: ")), (1, 1))
        self.assertNotIn("no recording at all", err)

    def test_a_paired_computer_without_a_recording_of_that_time_asks_its_server(self):
        for name in self.within:
            files.remove(self.root / name)
        status, out, _err = self.delete("--from", str(T0 + 400), "--to", str(T0 + 700))
        self.assertIn(": no recordings here, and on its server (Acme Ltd) 4 recordings (8.0 KB) "
                      "of that time, the ", self.question)
        self.assertEqual((status, out), (
            0, "\n" + self.everything(self.whole(ends=T0 + 899), T0 + 400, T0 + 700)
            + "Nothing of that time was on this computer.\n" + self.there() + LOGS))


class TheServer(Deletes):
    """What becomes of the half of a deletion that is the server's."""

    WAITS = (" The server still has its recordings of that time. While the recorder runs, it asks "
             "the server again by itself; `jobos client status` says as long as the deletion "
             "waits.\n")
    OWNER = " What it has of that time stays there until its owner deletes it.\n"

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch("jobos.autostart.runs", return_value=False))
        self.done_here = "\n" + self.here(6, T0 + 300, NOW - 1) + self.whole() + LOGS

    def loops(self):
        """The upload loop makes a pass, some minutes later."""
        self.clock.now += 600
        with self.assertLogs("jobos.client"):
            client_run.log.info("a pass")
            self.loop().step()

    def test_that_is_away_and_comes_back(self):
        self.server.away = True
        status, out, err = self.delete("--last", "10m")
        self.assertEqual((status, out), (1, self.done_here))
        self.assertEqual(err, (f"jobos: {self.known.server} did not answer: [Errno 111] Connection "
                               "refused." + self.WAITS))
        [waits] = deletions.waiting(self.dirs)
        self.assertEqual((waits.first, waits.last, waits.here), (FIRST, NOW, False))
        self.server.away = False
        self.loops()
        self.assertEqual(self.server.asked, [{"id": waits.id, "from": FIRST, "to": NOW}])
        self.assertEqual((sorted(self.server.kept), deletions.entries(self.dirs)),
                         (self.before, []))

    def test_that_has_done_it_and_whose_answer_was_lost(self):
        self.server.loses = True
        self.assertEqual(self.delete("--last", "10m")[0], 1)
        self.server.loses = False
        self.loops()
        self.assertEqual(len({body["id"] for body in self.server.asked}), 1)
        self.assertEqual((len(self.server.asked), len(self.server.stretches)), (2, 1))
        self.assertEqual(deletions.entries(self.dirs), [])

    def test_that_does_not_delete_now(self):
        self.server.refuses = 503, "busy", "the records are\nin use."
        status, out, err = self.delete("--last", "10m")
        self.assertEqual((status, out), (1, self.done_here))
        self.assertEqual(err, ("jobos: the server does not delete it now and says: the records are "
                               "in use." + self.WAITS))
        self.assertEqual(self.entry().request, deletions.WAITING)

    def test_that_refuses_for_good(self):
        for status, error in ((403, "not_allowed"), (403, "too_old"), (400, "bad_stretch")):
            with self.subTest(error):
                self.server.refuses = status, error, "this server does not."
                self.assertEqual(self.delete("--last", "10m")[::2], (1, (
                    "jobos: the server does not delete it and says: this server does not."
                    + self.OWNER)))
                self.assertEqual(deletions.entries(self.dirs)[-1].reason, error)

    def test_that_is_an_older_one(self):
        self.server.refuses = 404, "not_found", "nothing is served at this address"
        self.assertEqual(self.delete("--last", "10m")[::2], (1, (
            "jobos: the server does not delete it: its JobOS is an older one, which cannot delete "
            "a stretch." + self.OWNER)))

    def test_that_has_ended_the_pairing(self):
        for word, said in (("revoked", "the server ended this computer's pairing"),
                           ("left", "this computer's pairing has ended on the server")):
            with self.subTest(word):
                self.server.ended = word
                self.assertEqual(self.delete("--last", "10m")[::2], (
                    1, f"jobos: the server does not delete it: {said}." + self.OWNER))

    def test_that_could_not_remove_everything_yet(self):
        self.server.counts.update(unfinished=3, meetings=2, notes=2)
        status, out, err = self.delete("--last", "10m")
        self.assertEqual(status, 1)
        self.assertIn(self.there(more="; 2 meetings lose the words of that time; 2 records of "
                                      "meetings are deleted"), out)
        self.assertEqual(err, ("jobos: the server has not removed everything of it yet: 3 things "
                               "are left, and it goes on with them by itself.\n"))
        self.server.counts.update(unfinished=1, meetings=0, notes=0)
        self.server.kept[self.within[0]] = (T0 + 300, T0 + 599)
        _status, out, err = self.delete("--last", "10m")
        self.assertIn(self.there(1, T0 + 300, T0 + 599, ""), out)
        self.assertIn(": 1 thing is left, and it goes on with it by itself.\n", err)


class TheQuestion(Deletes):
    """What it says by this computer alone, where its server does not say what it has."""

    def setUp(self):
        super().setUp()
        self.server.older = True
        self.enterContext(mock.patch("jobos.autostart.runs", return_value=False))

    def unchanged(self):
        """Hold that nothing was deleted, written down or asked of the server but what it has."""
        self.assertEqual(self.in_the_ring(), [*self.before, *self.within, *self.newest])
        self.assertEqual((deletions.entries(self.dirs), self.server.requests), ([], []))

    def test_it_says_what_goes_here_and_on_the_server(self):
        self.server.older = False
        self.delete("--last", "10m")
        self.assertEqual(self.question, (
            f"This deletes what this computer recorded from {self.at(FIRST)} to now: 6 "
            "recordings here (12.0 KB), and on its server (Acme Ltd) 4 recordings (8.0 KB) of "
            "that time, the words read from them, the words heard in them of a meeting that may "
            "still be going on, the downloads made from them, the transcripts of the meetings in "
            "it, the records and the statements about those meetings, and the hours of that time "
            "in the pieces of work. Where enough of a meeting is left, it has "
            "a new transcript with the words of the recordings that are left. A promise leaves "
            "the list of tasks with its statement. A reply to a colleague that names something of "
            "that time as what it rests on loses its words there. What was said of a task goes "
            "where it names something of that time as what it rests on. The log of the windows of "
            f"that time is deleted. {WHOLE}"
            f"What is deleted here reaches from {self.at(T0 + 300)} to {self.at(NOW - 1)}, and "
            f"what is deleted on the server reaches from {self.at(T0 + 300)} to "
            f"{self.at(T0 + 899)}. It cannot be undone. Go on? [y/N] "))

    def nothing_anywhere(self):
        """Take the recordings of the fixture away, for a test that makes its own."""
        for name in self.in_the_ring():
            files.remove(self.root / name)
        self.server.kept.clear()

    def test_a_recording_that_holds_nothing_of_the_asked_time_is_not_said_to_go(self):
        """A person asks for the last minute. A recording that began before it goes, and one that
        the server has from before a pause is of the same minutes and stays."""
        self.nothing_anywhere()
        self.clock.now = T0 + 960
        self.server.kept[ring.segment_name("v", T0 + 620)] = (T0 + 620, T0 + 660)
        self.recording("v", T0 + 700, ended=T0 + 901)
        self.recording("v", T0 + 902, ended=T0 + 959)
        self.a_recorder_runs()
        status, out, _err = self.delete("--last", "1m")
        self.assertIn(f" from {self.at(T0 + 900)} to now: 2 recordings here (4.0 KB)",
                      self.question)
        self.assertIn(f"{WHOLE}What is deleted here reaches from {self.at(T0 + 700)} to now, and "
                      f"what is deleted on the server can reach from {self.at(T0 + 600)} to now. ",
                      self.question)
        self.assertEqual((status, self.in_the_ring()), (0, []))
        self.assertIn("The server has nothing of that time.\n", out)
        self.assertEqual(list(self.server.kept), [ring.segment_name("v", T0 + 620)])

    def test_nor_is_one_at_a_computer_that_is_not_paired(self):
        """The recorder had to begin a new file of the sound, and not of the picture."""
        self.nothing_anywhere()
        pairing.clear(self.dirs)
        ended = self.recording("a", T0 + 300, ended=T0 + 400)
        self.recording("a", T0 + 410, ended=T0 + 599)
        self.recording("v", T0 + 300, ended=T0 + 599)
        self.delete("--from", str(T0 + 450), "--to", str(T0 + 500))
        self.assertEqual(self.question, (
            f"This deletes what this computer recorded from {self.at(T0 + 450)} to "
            f"{self.at(T0 + 500)}: 2 recordings here (4.0 KB). This computer is not paired, so no "
            f"server is asked. {WHOLE}What is deleted here reaches from {self.at(T0 + 300)} to "
            f"{self.at(T0 + 599)}. It cannot be undone. Go on? [y/N] "))
        self.assertEqual(self.in_the_ring(), [ended])

    def test_anything_but_yes_deletes_nothing(self):
        for types in ("", "n", "no", "maybe", "yesterday"):
            with self.subTest(types):
                self.assertEqual(self.delete("--last", "10m", types=types),
                                 (1, "\nNothing was deleted.\n", ""))
                self.unchanged()
        for types in ("Y", "yes"):
            with self.subTest(types):
                self.assertEqual(self.delete("--last", "10m", types=types)[0], 0)

    def test_the_end_of_the_input_and_ctrl_c_delete_nothing(self):
        for ends in (EOFError, KeyboardInterrupt):
            def types():
                raise ends

            with self.subTest(ends):
                self.assertEqual(self.delete("--last", "10m", types=types),
                                 (1, "\n\nNothing was deleted.\n", ""))
                self.unchanged()

    def test_yes_on_the_command_line_asks_nothing_and_says_what_goes(self):
        status, out, _err = self.delete("--last", "10m", "--yes", types=None)
        self.assertEqual((status, self.question), (0, None))
        said = out.splitlines()
        self.assertTrue(said[0].startswith("This deletes what this computer recorded from "))
        self.assertTrue(said[0].endswith(" It cannot be undone."))
        self.assertEqual(said[1] + "\n", self.here(6, T0 + 300, NOW - 1))

    def test_without_a_terminal_it_refuses(self):
        self.assertEqual(self.delete("--last", "10m", types=None), (1, "", (
            "jobos: this deletes recordings, and nobody is there to be asked. `--yes` deletes "
            "them without the question.\n")))
        self.unchanged()

    def test_a_stretch_whose_recordings_are_with_the_server_is_widened_all_the_same(self):
        """Nobody here knows them by name. They begin with a period, and go on for up to ten
        seconds after it has ended."""
        for name in (*self.before, *self.within):
            files.remove(self.root / name)
        for asked, first, last in (
                ((FIRST, None), T0 + 300, None),
                ((T0 + 400, T0 + 700), T0 + 300, T0 + 910),
                # The recording of the period before goes on for some seconds into the next.
                ((T0 + 300, T0 + 600), T0, T0 + 610),
                ((T0 + 311, T0 + 601), T0 + 300, T0 + 910)):
            with self.subTest(asked):
                begin, end = asked
                self.delete("--from", str(begin), *(["--to", str(end)] if end else []), types="n")
                to, until = ("now" if one is None else self.at(one) for one in (end, last))
                self.assertIn(f" from {self.at(begin)} to {to}: ", self.question)
                self.assertIn(f"hat is deleted on the server can reach from {self.at(first)} to "
                              f"{until}. ", self.question)

    def test_a_computer_that_is_not_paired_is_told_the_stretch_of_what_it_has(self):
        pairing.clear(self.dirs)
        self.delete("--from", str(T0 + 300), "--to", str(T0 + 600), types="n")
        self.assertIn(f" from {self.at(T0 + 300)} to {self.at(T0 + 600)}: ", self.question)
        self.assertIn("so no server is asked. It cannot be undone. ", self.question,
                      "no more goes than was asked for")
        for first, last in ((T0 + 310, T0 + 590), (T0 + 300, T0 + 590), (T0 + 310, T0 + 600)):
            with self.subTest(first=first, last=last):
                self.delete("--from", str(first), "--to", str(last), types="n")
                self.assertIn(f" from {self.at(first)} to {self.at(last)}: ", self.question)
                self.assertIn(f"{WHOLE}What is deleted here reaches from {self.at(T0 + 300)} to "
                              f"{self.at(T0 + 599)}. It cannot", self.question)

    def test_what_is_here_is_not_told_of_where_it_lies_within_the_asked_time(self):
        self.delete("--from", str(T0 + 300), "--to", str(T0 + 600), types="n")
        self.assertIn(f"{WHOLE}What is deleted on the server can reach from {self.at(T0)} to "
                      f"{self.at(T0 + 610)}. ", self.question)

    def test_what_is_here_of_the_first_moment_and_of_the_last_tells_how_much_wider_it_is(self):
        """The recorder was started in the middle of a period, and ended in the middle of one. A
        server may have more of both periods than this computer, which does not know."""
        self.nothing_anywhere()
        self.recording("v", T0 + 320, ended=T0 + 599)
        self.recording("v", T0 + 600, ended=T0 + 777)
        self.recording("v", T0 + 1000)
        here = f"What is deleted here reaches from {self.at(T0 + 320)} to {self.at(T0 + 777)}"
        self.delete("--from", str(T0 + 400), "--to", str(T0 + 700), types="n")
        self.assertIn(f"{here}, and what is deleted on the server can reach from "
                      f"{self.at(T0 + 300)} to {self.at(T0 + 910)}. ", self.question)
        pairing.clear(self.dirs)
        self.delete("--from", str(T0 + 400), "--to", str(T0 + 700), types="n")
        self.assertIn(f"{here}. ", self.question)

    def test_without_a_server_it_ends_where_it_was_asked_to(self):
        pairing.clear(self.dirs)
        for name in self.within[2:]:
            files.remove(self.root / name)
        self.delete("--from", str(T0 + 300), "--to", str(T0 + 700), types="n")
        self.assertIn(f" from {self.at(T0 + 300)} to {self.at(T0 + 700)}: 2 rec", self.question)

    def test_the_end_of_a_period_that_is_not_over_is_now(self):
        self.nothing_anywhere()
        self.delete("--from", str(T0 + 911), "--to", str(T0 + 920), types="n")
        self.assertIn(f" from {self.at(T0 + 911)} to {self.at(T0 + 920)}: no recordings here, ",
                      self.question)
        self.assertIn(f"{WHOLE}What is deleted on the server can reach from {self.at(T0 + 900)} to "
                      "now. ", self.question)

    def test_the_newest_of_a_recorder_that_does_not_run_ends_where_it_was_written_last(self):
        """Nobody writes it, so what is deleted does not reach to now."""
        pairing.clear(self.dirs)
        self.clock.now = NOW + 7200
        self.delete("--from", str(T0 + 960), "--to", str(T0 + 1000), types="n")
        self.assertIn(f"What is deleted here reaches from {self.at(T0 + 900)} to "
                      f"{self.at(NOW - 1)}. ", self.question)

    def test_a_moment_of_another_day_has_its_date(self):
        self.clock.now = NOW + 2 * 86400
        self.delete("--from", str(T0 + 310), "--to", str(T0 + 320), types="n")
        day = f"{datetime.fromtimestamp(T0):%Y-%m-%d}"
        self.assertIn(f" from {day} ", self.question)


class TheStretch(Deletes):
    """How the words of the command are read."""

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch("jobos.autostart.runs", return_value=False))
        self.asked = []
        add = deletions.add

        def notes(dirs, first, last, current):
            self.asked.append((first, last))
            return add(dirs, first, last, current)

        self.enterContext(mock.patch.object(deletions, "add", notes))

    def reads(self, *words):
        """The stretch that these words ask for. What the command says is kept in `said`."""
        self.asked.clear()
        status, self.said, err = self.delete(*words)
        self.assertEqual((status, err), (0, ""))
        [stretch] = self.asked
        return stretch

    def test_a_duration_ends_now(self):
        for words, seconds in (("90s", 90), ("15m", 900), ("2h", 7200), ("010m", 600)):
            with self.subTest(words):
                self.assertEqual(self.reads("--last", words), (NOW - seconds, None))

    def test_a_duration_from_before_the_clock_began_is_taken_from_its_beginning(self):
        self.server.older = True
        self.assertEqual(self.reads("--last", "9999999h"), (0, None))
        self.assertIn(f"can reach from {self.at(0)} to now", self.question,
                      "Windows prints none before it")

    def test_moments(self):
        said = datetime.fromtimestamp(T0 + 60).isoformat()
        self.assertEqual(self.reads("--from", said), (T0 + 60, None))
        self.assertEqual(self.reads("--from", said, "--to", str(T0 + 90)), (T0 + 60, T0 + 90))
        self.assertEqual(self.reads("--from", str(T0), "--to", str(NOW)), (T0, NOW), "up to now")

    def test_a_moment_is_read_as_the_command_of_the_server_reads_one(self):
        with mock.patch.object(server_cli, "_moment", return_value=T0 + 7) as reads:
            self.assertEqual(self.reads("--from", "any"), (T0 + 7, None))
        reads.assert_called_once_with("any")

    def test_a_day_is_one_of_this_computers_own_time(self):
        day = date.fromtimestamp(NOW) - timedelta(days=1)
        midnight = [int(datetime(some.year, some.month, some.day).timestamp())
                    for some in (day, day + timedelta(days=1))]
        self.assertEqual(self.reads("--day", day.isoformat()), tuple(midnight))

    def test_today_is_what_was_recorded_on_it_so_far(self):
        """The stretch from its first second to now, as `--from` asks for it without `--to`: the
        same is shown, deleted here and asked of the server."""
        today = date.fromtimestamp(NOW)
        ring_before, there_before = self.in_the_ring(), dict(self.server.kept)
        outcomes = []
        for words in (("--from", f"{today}T00:00:00"), ("--day", str(today))):
            for name in ring_before:
                track, start = ring.parse_name(name)
                self.recording(track, start, ended=NOW - 1 if name in self.newest else start + 299)
            self.server.kept = dict(there_before)
            self.assertEqual(self.reads(*words), (
                int(datetime(today.year, today.month, today.day).timestamp()), None))
            [asked] = self.server.asked
            self.server.asked.clear()
            outcomes.append((self.question, self.said, asked["from"], asked["to"],
                             self.in_the_ring(), self.server.kept))
        self.assertEqual(*outcomes)
        self.assertIn(" to now: ", self.question)
        self.assertNotIn(self.newest[0], self.in_the_ring())

    def test_in_its_first_second_nothing_was_recorded_on_a_day(self):
        today = date.fromtimestamp(NOW)
        self.clock.now = int(datetime(today.year, today.month, today.day).timestamp())
        for words in (("--from", f"{today}T00:00:00"), ("--day", str(today))):
            with self.subTest(words):
                self.assertEqual(self.delete(*words), (1, "", (
                    f"jobos: the stretch has to begin in the past, not at {today}T00:00:00\n")))

    def test_what_is_no_stretch_is_refused(self):
        today = date.fromtimestamp(NOW)
        later = datetime.fromtimestamp(NOW + 60).isoformat()
        for words, said in (
                (("--last", "15"), "not a duration: 15 (try 15m, 90s or 2h)"),
                (("--last", "0m"), "not a duration: 0m (try 15m, 90s or 2h)"),
                (("--last", "-5m"), "not a duration: -5m (try 15m, 90s or 2h)"),
                (("--last", "5 m"), "not a duration: 5 m (try 15m, 90s or 2h)"),
                (("--from", "ten"), "not a moment: ten (try 2026-03-14T10:17:30)"),
                (("--last", "15m3"), "not a duration: 15m3 (try 15m, 90s or 2h)"),
                (("--from", later), f"the stretch has to begin in the past, not at {later}"),
                (("--from", str(NOW)), f"the stretch has to begin in the past, not at {NOW}"),
                (("--from", str(T0), "--to", later),
                 f"{later} is still to come. Without --to the stretch reaches to now"),
                (("--from", str(T0), "--to", str(T0)), "--to has to be later than --from"),
                (("--day", "noon"), f"not a day: noon (try {today - timedelta(days=1)})"),
                (("--day", (today + timedelta(days=1)).isoformat()),
                 f"{today + timedelta(days=1)} is still to come")):
            with self.subTest(words):
                option = words[0] + "=" + words[1]      # a value may begin with a hyphen
                self.assertEqual(self.delete(option, *words[2:]), (1, "", f"jobos: {said}\n"))
                self.assertIsNone(self.question)
        self.assertEqual((self.asked, deletions.entries(self.dirs)), ([], []))

    def test_wrong_usage(self):
        for words in ((), ("--last", "5m", "--day", "2026-03-14"), ("--to", str(T0)),
                      ("--last", "5m", "--from", str(T0)), ("--last", "5m", "--to", str(T0))):
            err = io.StringIO()
            with self.subTest(words), contextlib.redirect_stderr(err), \
                    self.assertRaises(SystemExit) as ended:
                cli.main(["client", "delete", *words])
            self.assertEqual(ended.exception.code, 2)
            self.assertIn("usage: jobos client delete", err.getvalue())


if __name__ == "__main__":
    unittest.main()
