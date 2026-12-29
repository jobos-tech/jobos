"""A recording goes only to the pairing that it was made under.

`jobos client join` sets aside what an earlier pairing has left in the ring. It can look only into
the directory that the recorder's settings name at that moment. The recordings can lie on a volume
that is not attached then, or in a directory that the settings name again later. So the note of whom
this computer records for also says since when, and no pass sends a recording that began earlier.
"""

import dataclasses
import json
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from jobos import files, ring
from jobos.client import cli as client_cli
from jobos.client import leaving, pairing
from jobos.client import run as client_run
from jobos.client.api import Api, Refused
from jobos.server import run as server_run
from jobos.server.store import Store
from tests import care_client_support as support
from tests import test_repairs5_unanswered as shared

T0 = support.T0
ACME, GLOBEX = T0 - 3600, T0 + 1000     # when the computer was paired for the one and the other
AGAIN = "`jobos client leave` and `jobos client join` pair this computer anew"


class PairedAt:
    """The clock by which a pairing is made. The rest of the module `time` is not asked there."""

    def __init__(self, now):
        self.now = now

    def time(self):
        return self.now


class AnotherJob(shared.Computers):
    """A computer that has recorded for acme and is paired for globex by now, with a server that has
    both jobs. The recorder's settings name a directory on a volume."""

    def setUp(self):
        super().setUp()     # which pairs the computer for acme
        self.paired = PairedAt(GLOBEX)
        self.enterContext(mock.patch.object(pairing, "time", self.paired))
        self.enterContext(mock.patch("jobos.autostart.runs", return_value=False))
        self.volume = self.client_home.parent / "volume"
        self.names(self.volume / "ring")
        (self.volume / "ring").mkdir(parents=True)

    def names(self, root):
        """Have the recorder's settings name this directory for the recordings."""
        files.write_json(self.client_dirs.config / "recorder.json", {"root": str(root)})

    def changes_jobs(self, away=lambda: None, back=lambda: None):
        """One recording is made for acme and never sent. `away` happens before the person leaves,
        and `back` once the computer is paired for globex. Returns the name of the recording."""
        made = self.record("v", T0)
        away()
        self.assertEqual(self.client("leave")[0], 0)
        self.assertEqual(self.join("globex")[0], 0)
        back()
        return made

    def the_volume_is_away(self):
        """The volume is taken off while the person changes jobs, and is there again afterward."""
        aside = self.volume.with_name("in a drawer")
        return self.changes_jobs(lambda: self.volume.rename(aside),
                                 lambda: aside.rename(self.volume))

    def the_settings_name_another(self):
        """The settings name another directory while the person changes jobs."""
        other = self.volume.with_name("other")
        other.mkdir()
        return self.changes_jobs(lambda: self.names(other),
                                 lambda: self.names(self.volume / "ring"))

    def arrived(self, job):
        """The names of the recordings that the server has for this job."""
        store = Store(server_run.store_path(self.server_dirs))
        try:
            return [found["name"] for found in store.segments(job)]
        finally:
            store.close()


class TheDirectoryIsThere(AnotherJob):
    def test_join_sets_the_recording_aside(self):
        made = self.changes_jobs()
        self.assertIn("Sent 0 recordings (0 bytes); 0 are waiting.",
                      self.client("upload", "--once")[1])
        self.assertEqual((self.arrived("acme"), self.arrived("globex")), ([], []))
        self.assertEqual(list(self.set_aside()), [made])


class NothingOfAcmeIsSent:
    """The tests of the two ways in which `join` does not find the recording (`changes`)."""

    def nothing_of_acme_is_sent(self, sends):
        """That `sends` sends what was recorded for globex and not the recording made for acme."""
        self.changes()
        new = self.record("v", GLOBEX + 200)
        sends()
        self.assertEqual((self.arrived("acme"), self.arrived("globex")), ([], [new]))

    def test_by_the_command_that_uploads(self):
        def uploads():
            code, out, err = self.client("upload", "--once")
            self.assertEqual((code, err), (0, ""))
            self.assertIn("Sent 1 recording (2.0 KB); 0 are waiting.", out)

        self.nothing_of_acme_is_sent(uploads)

    def test_by_one_pass_of_the_recorders_own_loop(self):
        def passes():
            loop = client_run._Loop(self.client_dirs, 15.0, 60.0)
            try:
                self.assertEqual(loop.step(), 15.0, "nothing waits")
            finally:
                loop.close()

        self.nothing_of_acme_is_sent(passes)

    def test_by_the_last_pass_of_a_recorder_that_ends(self):
        self.nothing_of_acme_is_sent(lambda: client_run.deliver_the_rest(self.client_dirs))

    def test_by_the_delivery_before_the_next_leave(self):
        delivers = mock.patch.object(client_cli, "_deliver_the_last", leaving.deliver_the_last)

        def leaves():
            with delivers:
                self.assertEqual(self.client("leave")[0], 0)

        self.nothing_of_acme_is_sent(leaves)


class WhereTheVolumeWasAway(NothingOfAcmeIsSent, AnotherJob):
    changes = AnotherJob.the_volume_is_away


class WhereTheSettingsNamedAnother(NothingOfAcmeIsSent, AnotherJob):
    changes = AnotherJob.the_settings_name_another


class TheMoment(support.Computer):
    """From which second on a recording is the pairing's. The computer is paired for acme."""

    def setUp(self):
        super().setUp()
        self.paired = PairedAt(ACME)
        self.enterContext(mock.patch.object(pairing, "time", self.paired))
        self.note = pairing.recorded_for_file(self.dirs)
        self.pairs_first(ACME)

    def pairs(self, at=ACME, **changed):
        """Pair the computer at this moment, as `jobos client join` does it. `changed` is what the
        pairing has otherwise than the one before."""
        self.paired.now = at
        self.known = dataclasses.replace(self.known, **changed)
        pairing.save(self.dirs, self.known)

    def pairs_first(self, at):
        """Pair a computer that has never been paired."""
        self.note.unlink()
        self.pairs(at)

    def said(self):
        return json.loads(files.patiently(self.note.read_text, "utf-8"))

    def says(self, written=None, **words):
        """Write a note of the pairing with these words beside its two, last written in the second
        `written`."""
        files.write_json(self.note, {**pairing.records_for(self.known), **words})
        if written is not None:
            os.utime(self.note, (written, written))

    def sent(self):
        """What one pass of the loop sends."""
        self.server.kept.clear()
        files.remove(client_run.uploaded_file(self.dirs))
        loop = self.loop()
        loop.step()
        return sorted(self.server.kept)

    def since(self):
        return pairing.recorded_since(self.dirs, self.known)


class WhichAreSent(TheMoment):
    def test_one_that_began_in_the_second_of_the_pairing_or_later(self):
        self.pairs_first(T0 + 0.9)
        for start in (T0 - 300, T0 - 1, T0, T0 + 1):
            self.recording("v", start, ended=start + 60)
        self.assertEqual(self.sent(), [ring.segment_name("v", T0), ring.segment_name("v", T0 + 1)])

    def test_of_either_track(self):
        self.pairs_first(T0)
        for track in "av":
            self.recording(track, T0 - 300)
            self.recording(track, T0)
        self.assertEqual(self.sent(), [ring.segment_name(track, T0) for track in "av"])

    def test_the_others_do_not_wait_to_be_sent(self):
        self.recording("v", ACME - 300)
        loop = self.loop()
        self.assertEqual(loop.step(), 15.0, "and the next pass does not follow at once")
        self.assertEqual((loop.last.waiting, loop.last.sent), (0, []))


class TheNote(TheMoment):
    def test_it_has_the_second_of_the_pairing(self):
        self.pairs_first(T0 + 0.9)
        self.assertEqual(self.said(), {"server": self.known.server, "job": "acme", "since": T0})
        self.assertEqual(self.since(), T0)
        self.assertEqual(pairing.recorded_for(self.dirs), pairing.records_for(self.known))

    def test_a_pairing_for_the_same_job_goes_on_with_the_earlier_moment(self):
        """What the one before has left in the ring is its own as well."""
        self.pairs(at=T0, client="c_another")
        self.assertEqual(self.since(), ACME)
        self.assertEqual(self.sent(), [])
        left = self.recording("v", ACME + 300)
        self.assertEqual(self.sent(), [left])

    def test_one_for_another_job_or_with_another_server_does_not(self):
        for changed in ({"job": {"slug": "globex"}}, {"server": "http://192.0.2.11:8760"}):
            with self.subTest(changed):
                self.pairs(at=self.paired.now + 100, **changed)
                self.assertEqual(self.since(), self.paired.now)

    def test_one_that_an_earlier_jobos_wrote_says_it_by_the_time_of_its_file(self):
        """A note without the word was last written when the computer was paired."""
        self.says(written=T0)
        self.recording("v", T0 - 1, ended=T0 + 60)
        after = self.recording("v", T0)
        self.assertEqual((self.since(), self.sent()), (T0, [after]))

    def test_that_moment_goes_on_as_well(self):
        self.says(written=T0)
        self.pairs(at=T0 + 500, client="c_another")
        self.assertEqual(self.said()["since"], T0)

    def test_a_word_that_is_no_whole_number_is_none(self):
        for word in (None, str(ACME), ACME + 0.5, True, [ACME], {}):
            with self.subTest(word):
                self.says(written=T0, since=word)
                self.assertEqual(self.since(), T0)

    def test_so_it_is_for_a_note_that_is_damaged(self):
        for text in ("", "[", "[]", "null", '{"server": 5', f'{{"job": "acme", "since": {ACME}}}'):
            with self.subTest(text):
                self.note.write_text(text, encoding="utf-8")
                os.utime(self.note, (T0, T0))
                self.assertEqual(self.since(), T0)
                self.pairs(at=T0 + 500)
                self.assertEqual(self.since(), T0 + 500, "nobody knows whose it was")

    def test_a_moment_that_is_still_to_come_does_not_go_on(self):
        """The clock was ahead when the computer was paired, and has been set right. By that moment
        nothing would be sent for as long as it was ahead."""
        self.pairs_first(T0 + 86400)
        self.recording("v", T0 + 300)
        self.assertEqual(self.sent(), [])
        self.pairs(at=T0 + 600, client="c_another")
        new = self.recording("v", T0 + 600)
        self.assertEqual((self.since(), self.sent()), (T0 + 600, [new]))


class WhereNobodyCanTell(TheMoment):
    """Nothing is sent then, and the pass says why."""

    def setUp(self):
        super().setUp()
        self.made = self.recording("v", T0)

    def refuses(self, why):
        """That neither the loop nor the command sends, and that both say this of the note."""
        said = f"{self.note} cannot be used: {why}"
        code, out, err = self.command("upload", "--once")
        self.assertEqual((code, out, err), (1, "", f"jobos: {said}\n"))
        with self.assertRaises(OSError) as raised:
            self.loop().step()
        self.assertEqual(str(raised.exception), said)
        self.assertEqual((self.server.kept, self.server.parts), ({}, {}))

    def test_there_is_no_note(self):
        self.note.unlink()
        self.refuses("it is not there. It says since when this computer records for its job, and "
                     f"nothing is sent without it. {AGAIN}")
        self.pairs(at=T0)
        self.assertEqual(self.sent(), [self.made])

    def test_it_is_about_another_pairing(self):
        for other in ({"job": {"slug": "globex"}}, {"server": "http://192.0.2.11:8760"}):
            with self.subTest(other):
                files.write_json(self.note, {
                    **pairing.records_for(dataclasses.replace(self.known, **other)),
                    "since": ACME})
                self.refuses("it is about another job or another server than this computer is "
                             "paired with, so it does not say which recordings are for this one, "
                             f"and nothing is sent. {AGAIN}")

    def test_the_system_does_not_let_it_be_read(self):
        read = files.read_json

        def reads(path, default=None):
            if path == self.note:
                raise PermissionError(13, "Permission denied", str(path))
            return read(path, default)

        with mock.patch.object(files, "read_json", reads):
            code, _out, err = self.command("upload", "--once")
        self.assertEqual((code, err), (1, f"jobos: {self.note} cannot be used: "
                                          "Permission denied\n"))
        self.assertEqual(self.server.kept, {})

    def test_the_loop_tries_again_and_its_log_says_why(self):
        self.note.unlink()
        waits = []
        with mock.patch.object(client_run._Loop, "wait", lambda _loop, _stop, s: waits.append(s)), \
                self.assertLogs("jobos.client", "WARNING") as logged:
            client_run.upload_until(SimpleNamespace(is_set=lambda: bool(waits)), self.dirs)
        [line] = logged.output
        self.assertIn(f"a pass over the ring failed: {self.note} cannot be used: ", line)
        self.assertTrue(line.endswith("; trying again in 15 s"), line)

    def test_the_pairing_is_another_one_since_the_pass_began(self):
        """A pass sends to the server of the pairing that it found. What the note says by now is
        said of another one."""
        api = Api(self.known.server, self.known.token)
        self.addCleanup(api.close)
        sends = client_run.uploader_for(self.dirs, api)
        for change in (lambda: pairing.clear(self.dirs), lambda: self.pairs(token="another")):
            change()
            with self.assertRaisesRegex(OSError, "the pairing has ended or is another one"):
                sends.run_once()
        self.assertEqual(self.server.kept, {})


class UnderAPass(AnotherJob):
    """The pairing ends, or becomes another one, once a step of the recorder's loop has read it. The
    pass has not failed then. The next step goes by what is in force, and comes at once."""

    def passes(self, count, question, happens):
        """Have the loop make so many passes. As the first one comes to `question`, a function that
        is named with its module, `happens` comes before it. Returns for each pass the job of its
        pairing, how many passes in a row have failed by its end, and the seconds until the next."""
        (module, name), waiting, done = question, [happens], []
        asks = getattr(module, name)

        def asks_late(*arguments):
            if waiting:
                waiting.pop()()
            return asks(*arguments)

        def waits(loop, _stop, seconds):
            job = None if loop.known is None else loop.known.job["slug"]
            done.append((job, loop.failures, seconds))

        with mock.patch.object(module, name, asks_late), \
                mock.patch.object(client_run._Loop, "wait", waits):
            client_run.upload_until(SimpleNamespace(is_set=lambda: len(done) >= count),
                                    self.client_dirs)
        return done

    def the_server_was_away(self):
        """Have it noted that the server has not answered a pass before."""
        client_run.answered(self.client_dirs)
        client_run.unanswered(self.client_dirs, self.known)

    def next_try(self):
        """When the recorder makes its next pass, as far as it is noted of the pairing for acme."""
        return client_run.standstill(self.client_dirs, self.known).again

    def leaves(self, *words):
        self.assertEqual(self.client("leave", *words)[::2], (0, ""))

    def ends(self, question, happens):
        """That a pass under which the pairing ends has not failed and says nothing."""
        self.record("v", T0)
        self.the_server_was_away()
        with self.assertNoLogs("jobos.client"):
            done = self.passes(2, question, happens)
        self.assertEqual(done, [("acme", 0, 0.0), (None, 0, client_run.INTERVAL)])
        self.assertIsNone(self.next_try())
        self.assertEqual(self.arrived("acme"), [])

    def test_the_pairing_ends(self):
        self.ends((client_run, "_since"), self.leaves)

    def test_it_ends_and_the_pass_meets_what_the_leave_does_to_the_files(self):
        """Windows does not open a file for a moment while another program deletes it."""
        def happens():
            self.leaves("--delete-recordings")
            raise PermissionError(13, "Permission denied", "the recording")

        self.ends((ring, "list_segments"), happens)

    def test_it_ends_and_what_was_delivered_cannot_be_noted(self):
        """The leave has taken the note away, or the directory for it."""
        name = self.record("v", T0)

        def happens():
            self.leaves()
            raise FileNotFoundError(2, "No such file or directory", "the note")

        with self.assertNoLogs("jobos.client"):
            done = self.passes(2, (files, "write_json"), happens)
        self.assertEqual(done, [("acme", 0, 0.0), (None, 0, client_run.INTERVAL)])
        self.assertEqual(self.arrived("acme"), [name])

    def test_a_full_disk_is_said_once_in_a_pass_and_not_of_each_recording(self):
        """The pairing stays, so that is a failed pass, and the loop waits longer after each."""
        made = [self.record("v", T0 + 300 * number) for number in range(3)]
        note, write = client_run.uploaded_file(self.client_dirs), files.write_json

        def writes(path, value, *more):
            if path == note:
                raise OSError(28, "No space left on device", str(path))
            write(path, value, *more)

        with mock.patch.object(files, "write_json", writes), \
                self.assertLogs("jobos.client") as logged:
            done = self.passes(2, (client_run, "_since"), lambda: None)
        waits = client_run._WAITS[:2]
        self.assertEqual(done, [("acme", 1, waits[0]), ("acme", 2, waits[1])])
        self.assertEqual([line.getMessage() for line in logged.records], [
            f"a pass over the ring failed: [Errno 28] No space left on device: {str(note)!r}; "
            f"trying again in {wait:.0f} s" for wait in waits])
        self.assertEqual(sorted(self.arrived("acme")), made)

    def becomes_another(self, question):
        """That the step after it is the first pass of the new pairing, which sends nothing that was
        recorded before that one was made."""
        made = []

        def happens():
            made.extend([self.the_volume_is_away(), self.record("v", GLOBEX + 200)])

        with self.assertLogs("jobos.client", "INFO") as logged:
            done = self.passes(2, question, happens)
        self.assertEqual(done, [("acme", 0, 0.0), ("globex", 0, client_run.INTERVAL)])
        self.assertEqual([line.getMessage().split(" segment")[0] for line in logged.records],
                         ["sent 1", "moved 1"], "which the new pairing's pass says")
        self.assertEqual((self.arrived("acme"), self.arrived("globex")), ([], [made[1]]))
        self.assertEqual(list(self.set_aside()), [made[0]])

    def test_it_becomes_another_one(self):
        self.becomes_another((client_run, "_since"))

    def test_it_becomes_another_one_as_the_pass_comes_to_the_note(self):
        """The note is about the new pairing by then, and the pass is one of the pairing before."""
        self.becomes_another((pairing, "recorded_since"))

    def test_only_an_end_that_is_not_the_computers_own_doing_is_a_warning(self):
        """The server says `left` where this computer has told it so: by a leave that is under way,
        or by one that was cut off before it forgot the pairing."""
        for word, level, how in (
                ("revoked", "WARNING", "the server ended this computer's pairing"),
                ("left", "INFO", "this computer's pairing has ended on the server")):
            def refuses(word=word):
                raise Refused(410, {"error": word, "message": "this pairing has ended"})

            with self.subTest(word):
                pairing.save(self.client_dirs, self.known)
                with self.assertLogs("jobos.client", "INFO") as logged:
                    done = self.passes(1, (client_run, "_since"), refuses)
                self.assertEqual(logged.output, [f"{level}:jobos.client:{how}; recording stops"])
                self.assertEqual(done, [("acme", 0, 0.0)])
                self.assertIsNone(pairing.load(self.client_dirs))

    def test_a_pass_whose_pairing_stays_has_failed(self):
        note = pairing.recorded_for_file(self.client_dirs)
        noted = files.read_json(note)

        def refused():
            raise PermissionError(13, "Permission denied", "the recording")

        for why, happens in (
                ("it is not there", note.unlink),
                ("it is about another job", lambda: files.write_json(note, {**noted,
                                                                            "job": "globex"})),
                ("Permission denied", refused)):
            with self.subTest(why):
                files.write_json(note, noted)
                self.the_server_was_away()
                with self.assertLogs("jobos.client", "WARNING") as logged:
                    done = self.passes(1, (client_run, "_since"), happens)
                self.assertEqual(done, [("acme", 1, 15.0)])
                [line] = logged.output
                self.assertIn("a pass over the ring failed: ", line)
                self.assertIn(why, line)
                self.assertTrue(line.endswith("; trying again in 15 s"), line)
                self.assertIsNotNone(self.next_try())

    def test_so_has_one_whose_pairing_cannot_be_read_again(self):
        """Nobody can tell then whether it is still in force. The loop goes on."""
        def happens():
            self.enterContext(mock.patch.object(
                pairing, "load", side_effect=PermissionError(13, "Permission denied")))

        with self.assertLogs("jobos.client", "WARNING") as logged:
            done = self.passes(2, (client_run, "_since"), happens)
        self.assertEqual(done, [("acme", 1, 15.0), ("acme", 2, 30.0)])
        self.assertEqual(len(logged.output), 2)

    def test_and_so_has_one_that_cannot_forget_a_pairing_that_the_server_has_ended(self):
        """The loop has forgotten it but for one file, and says so. No other line would say that
        recording has stopped."""
        self.record("v", T0)
        self.assertEqual(self.server("revoke", self.known.client)[0], 0)
        with mock.patch("jobos.client.reader.run.forget",
                        side_effect=PermissionError(13, "Permission denied", "the switch")), \
                self.assertLogs("jobos.client", "WARNING") as logged:
            done = self.passes(1, (client_run, "_since"), lambda: None)
        self.assertIsNone(pairing.load(self.client_dirs))
        self.assertEqual(done, [("acme", 1, 15.0)])
        self.assertIn("a pass over the ring failed: ", logged.output[0])


if __name__ == "__main__":
    unittest.main()
