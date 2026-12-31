"""What is said of a server that answers and refuses the recordings, as one whose disk is full.

The two computers are those of `tests/test_client_cli.py`. The server is the real one, whose
archive finds no room: it answers every piece of a recording with status 507 and its own words,
and takes the recordings again once it has room.
"""

import errno
import os
import re
import stat
import time
import unittest
from unittest import mock

from jobos import files
from jobos.client import leave_out_cli, pairing
from jobos.client import run as client_run
from jobos.client.api import Refused
from jobos.server.archive import Archive
from tests import test_repairs5_leave as leaving
from tests import test_repairs10_uploader_away as away

T0, SILENT = away.T0, away.SILENT
WORDS = "the server could not store this"
NOT_TOLD = leaving.their.NOT_TOLD


class Case(away.Case):
    def full(self):
        """Let the server's archive have no room for as long as the block runs."""
        return mock.patch.object(Archive, "append",
                                 side_effect=OSError(errno.ENOSPC, "No space left on device"))

    def refused(self, words=WORDS, error="storage", status=507):
        return Refused(status, {"error": error, "message": words})

    def moment(self, seconds):
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(seconds))

    def status(self):
        """The lines of `jobos client status`."""
        code, out, err = self.client("status")
        self.assertEqual((code, err), (0, ""))
        return out.splitlines()

    def server_line(self):
        found = [line for line in self.status() if line.startswith("The server at ")]
        self.assertLessEqual(len(found), 1)
        return found[0] if found else None


class ADiskThatFails(Case):
    @unittest.skipUnless(os.name == "posix", "Windows writes no directory to the disk")
    def test_a_recording_stays_here_until_the_disk_of_the_server_has_it(self):
        """The computer asks about it again and again, and deletes its own once it is told that the
        server has it. What the disk of the server fails at here is the name of the file."""
        name, writes = self.record("v", T0), os.fsync
        self.record("v", T0 + 300)      # the newest one stays in any case

        def fails(handle):
            if stat.S_ISDIR(os.fstat(handle).st_mode):
                raise OSError(errno.EIO, "Input/output error")
            writes(handle)

        here = pairing.ring_dir(self.client_dirs) / name
        with mock.patch.object(os, "fsync", fails), \
                mock.patch.object(files, "fcntl", None), \
                self.assertLogs("jobos.server") as logs:        # no Mac, whatever system this is
            _, notes, _ = self.loop_makes(None, None, None)
        self.assertEqual([note and note["refusal"] for note in notes], [WORDS] * 3)
        self.assertTrue(here.exists())
        self.assertIn(f" has refused the recordings since {self.moment(T0)} and says: {WORDS}. "
                      "What is recorded waits in the ring until ", self.server_line())
        self.assertEqual(len([line for line in logs.output
                              if line.endswith(" failed: [Errno 5] Input/output error")]), 3)
        self.loop_makes(None)
        self.assertEqual((here.exists(), self.server_line()), (False, None))


class TheNote(Case):
    def test_it_holds_the_servers_words_since_when_and_the_next_try(self):
        self.record("v", T0)
        with self.full(), self.assertLogs("jobos.server"):
            waits, notes, _ = self.loop_makes(None, None, None, None, None)
        self.assertEqual(waits, [15, 30, 60, 120, 300])
        whose = {"server": self.url, "client": self.known.client, "since": T0,
                 "refusal": WORDS}
        self.assertEqual(notes, [dict(whose, again=T0 + seconds)
                                 for seconds in (15, 45, 105, 225, 525)])

    def test_it_is_gone_once_the_server_takes_a_recording(self):
        self.record("v", T0)
        with self.full(), self.assertLogs("jobos.server"):
            self.loop_makes(None)
        self.assertIn(WORDS, self.server_line())
        _, [note], _ = self.loop_makes(None)
        self.assertEqual(client_run.unsent(self.client_dirs), [])
        self.assertIsNone(note)
        self.assertIsNone(self.server_line())

    def test_the_words_are_the_last_ones_and_the_beginning_is_the_first(self):
        _, notes, _ = self.loop_makes(self.refused("no room"), self.refused("no key", "server"))
        self.assertEqual([(note["since"], note["refusal"]) for note in notes],
                         [(T0, "no room"), (T0, "no key")])

    def test_the_words_are_kept_in_one_line_and_without_the_stop_at_their_end(self):
        """They stand in the middle of a sentence. Those of JobOS need nothing done to them,
        and an answer in JSON may come from another program in front of the server."""
        _, [note], _ = self.loop_makes(self.refused("No route\n  matched. Try again.\n", ""))
        self.assertEqual(note["refusal"], "No route matched. Try again")

    def test_a_note_whose_words_are_no_text_says_nothing(self):
        note = {"server": self.url, "client": self.known.client, "since": T0}
        for words in (7, True, [WORDS], {}):
            with self.subTest(words):
                files.write_json(self.note, dict(note, refusal=words))
                self.assertIsNone(self.server_line())

    def test_a_silence_and_a_refusal_follow_each_other_each_from_its_own_beginning(self):
        _, notes, _ = self.loop_makes(SILENT, SILENT, self.refused(), self.refused(), SILENT)
        self.assertEqual(
            [(note["since"] - T0, note.get("refusal"), note["again"] - T0) for note in notes],
            [(0, None, 15), (0, None, 45), (45, WORDS, 105), (45, WORDS, 225),
             (225, None, 285)])

    def test_a_refusal_that_ends_the_pairing_is_not_noted(self):
        for word in client_run.ENDED:
            with self.subTest(word):
                pairing.save(self.client_dirs, self.known)
                _, notes, _ = self.loop_makes(self.refused("it has ended", word, 410))
                self.assertEqual(notes, [None])
                self.assertIsNone(pairing.load(self.client_dirs))

    def test_a_refused_report_is_noted_as_well(self):
        """Nothing waits to be sent here, and the server cannot write its records."""
        with mock.patch.object(client_run.Api, "status", side_effect=self.refused()):
            _, [note], _ = self.loop_makes(None)
        self.assertEqual(note["refusal"], WORDS)

    def test_the_pass_after_the_recorders_end_notes_it(self):
        self.record("v", T0)
        with self.full(), self.assertLogs("jobos.server"), self.assertRaises(Refused):
            client_run.deliver_the_rest(self.client_dirs)
        self.assertEqual(sorted(self.noted()), ["client", "refusal", "server", "since"])

    def test_the_pass_after_the_recorders_end_notes_no_end_of_the_pairing(self):
        self.record("v", T0)
        with mock.patch.object(client_run.Uploader, "run_once",
                               side_effect=self.refused("it has ended", "revoked", 410)), \
                self.assertRaises(Refused):
            client_run.deliver_the_rest(self.client_dirs)
        self.assertIsNone(self.noted())
        self.assertEqual(pairing.load(self.client_dirs), self.known, "as before")

    def test_a_pass_by_hand_notes_it_and_leaves_the_next_try_of_the_loop(self):
        self.record("v", T0)
        self.loop_makes(SILENT)
        with self.full(), self.assertLogs("jobos.server"):
            code, out, err = self.client("upload", "--once")
            self.assertEqual((code, out, err), (1, "", f"jobos: {WORDS}\n"))
            self.assertEqual(sorted(self.noted()), ["client", "refusal", "server", "since"],
                             "the silence is over")
            self.loop_makes(None)
            noted = self.noted()
            self.assertEqual(self.client("upload", "--once")[0], 1)
        self.assertEqual(self.noted(), noted)
        self.assertIn("again", noted)


class TheReport(Case):
    """How this computer stands is told to a server that takes no recording. Without it the server's
    page and the agent's tool would say after three minutes that nothing is heard of a computer that
    records, or that has a reason of its own for recording nothing."""

    def setUp(self):
        super().setUp()
        self.reports, self.happens = [], {}
        send = client_run.Api.status

        def status(api, report):
            self.reports.append((self.loop_clock.now - T0, report["waiting"]))
            return send(api, report)

        self.enterContext(mock.patch.object(client_run.Api, "status", status))

    def runs(self, seconds, *ends):
        """The upload loop runs for so long by the test's clock, with its real waits. `ends` are the
        errors in which its passes end, None for a real pass, which every later one is. What is to
        `happens` at some second does."""
        case, ends, real = self, iter(ends), client_run.Uploader.run_once

        class Stop:
            def is_set(self):
                return case.loop_clock.now - T0 >= seconds

            def wait(self, for_seconds):
                case.loop_clock.now += for_seconds
                for at in [at for at in case.happens if case.loop_clock.now - T0 >= at]:
                    case.happens.pop(at)()

        def run_once(sending, **more):
            if (end := next(ends, None)) is not None:
                raise end
            return real(sending, **more)

        with mock.patch.object(client_run.Uploader, "run_once", run_once), \
                mock.patch.object(client_run, "time", self.loop_clock), \
                self.assertLogs("jobos.client", level="INFO"):
            client_run.upload_until(Stop(), self.client_dirs)

    def test_it_goes_every_minute_while_the_recordings_are_refused(self):
        """The waits after a refusal become longer than the time after which a computer counts as
        silent."""
        self.record("v", T0)
        with self.full(), self.assertLogs("jobos.server"):
            self.runs(900)
        self.assertEqual(self.reports, [(60 * n, 1) for n in range(15)])
        self.assertEqual((self.noted()["since"], self.noted()["refusal"]), (T0, WORDS),
                         "the recordings are refused all the same")
        self.runs(901)
        self.assertEqual(client_run.unsent(self.client_dirs), [])
        self.assertIsNone(self.noted())

    def test_a_pass_that_sends_something_makes_it_too(self):
        """Where every pass has something to send, it would never be made otherwise."""
        self.record("v", T0)
        self.runs(10)
        self.assertEqual((self.reports, client_run.unsent(self.client_dirs)), ([(0, 0)], []))

    def test_a_server_that_does_not_answer_gets_one_call_in_each_pass(self):
        """A report beside it would wait in vain a second time. One that has refused the pass before
        is told how this computer stands, and where it does not answer that, the next pass is the
        next call."""
        self.record("v", T0)
        calls = []

        def send(_api, method, path, *_more):
            calls.append((self.loop_clock.now - T0, f"{method} {path.split('/')[2]}"))
            raise ConnectionRefusedError(errno.ECONNREFUSED, "Connection refused")

        for first, call in (([], "PUT segments"), ([self.refused()], "POST status")):
            with self.subTest(call), mock.patch.object(client_run.Api, "_send", send):
                calls.clear()
                self.loop_clock.now = T0
                self.runs(100, *first)
                self.assertEqual(calls, [(0, call), (15, "PUT segments"), (45, "PUT segments")])

    def test_a_report_that_is_refused_as_well_is_made_once_in_a_wait(self):
        self.record("v", T0)
        for end in (self.refused(), SILENT, OSError(errno.EIO, "Input/output error")):
            with self.subTest(end):
                self.reports.clear()
                self.loop_clock.now = T0

                def status(_api, report):
                    self.reports.append(self.loop_clock.now - T0)
                    raise end

                with mock.patch.object(client_run.Api, "status", status):
                    self.runs(100, *[self.refused()] * 9)
                self.assertEqual(self.reports, [0, 15, 45])

    def test_after_the_person_has_left_the_server_is_told_nothing(self):
        """Whether they leave in the middle of a wait, in which a report would be due, or at its
        end, where the next step finds no pairing."""
        self.record("v", T0)
        known = pairing.load(self.client_dirs)
        for left in (110, 105):
            with self.subTest(left):
                pairing.save(self.client_dirs, known)
                self.reports.clear()
                self.loop_clock.now = T0
                self.happens[left] = lambda: pairing.clear(self.client_dirs)
                self.runs(300, *[self.refused()] * 9)
                self.assertEqual([at for at, _waiting in self.reports], [0, 60])


class TheStatus(Case):
    """The line about the server. Whether a recorder runs is told by its status file here."""

    def line(self, runs=True, words=WORDS, **note):
        state = {"state": "running" if runs else "stopped"}
        self.recorder_status(video=state, audio=state)
        files.write_json(self.note, {"server": self.url, "client": self.known.client,
                                     "since": T0, "refusal": words, **note})
        return self.server_line()

    def refuses(self, words=WORDS):
        return (f"The server at {self.url} has refused the recordings since {self.moment(T0)} "
                f"and says: {words}. ")

    def test_it_says_the_servers_words_and_when_the_recorder_tries_again(self):
        again = int(time.time()) + 200
        self.assertEqual(self.line(again=again), self.refuses()
                         + "What is recorded waits in the ring until it takes them, and the "
                           f"recorder tries again at {self.moment(again)}.")

    def test_a_moment_that_has_come_is_not_named(self):
        self.assertEqual(client_run._WAITS[-1], 300)
        for more in ({"again": int(time.time()) - 1}, {}):
            with self.subTest(more):
                self.assertEqual(self.line(**more), self.refuses()
                                 + "What is recorded waits in the ring until it takes them, and "
                                   "the recorder tries again within five minutes.")

    def test_nobody_is_said_to_try_again_where_no_recorder_runs(self):
        for more in ({"again": int(time.time()) + 200}, {}):
            with self.subTest(more):
                self.assertEqual(self.line(runs=False, **more), self.refuses()
                                 + "What is recorded waits in the ring until the recorder runs "
                                   "and the server takes them.")

    def test_a_silence_that_follows_is_said_in_its_place(self):
        self.record("v", T0)
        self.recorder_status()
        with self.full(), self.assertLogs("jobos.server"):
            self.loop_makes(None)
        self.assertIn(" has refused the recordings since ", self.server_line())
        self.loop_makes(SILENT)
        self.assertIn(" has not answered since ", self.server_line())

    def test_it_stands_where_the_line_about_a_silence_does(self):
        self.line()
        with mock.patch.object(leave_out_cli, "in_the_status", return_value=[]):
            lines = self.status()
        [at] = [number for number, line in enumerate(lines) if line.startswith("The server at ")]
        self.assertEqual(lines[at - 1][:13], "The recorder ")
        self.assertIn(" in the ring at ", lines[at + 1])


class TheLeave(Case, leaving.Leaving):
    """`jobos client leave` says why recordings stay behind, where that is known."""

    def left_behind(self, count=1):
        """The sentence that counts what was not sent."""
        size = f"{2.0 * count:.1f} KB"
        what = (f"{count} recording ({size}) that was not sent is" if count == 1
                else f"{count} recordings ({size}) that were not sent are")
        return (f"{what} still in {self.root}. `jobos client leave --delete-recordings` deletes "
                f"{'it' if count == 1 else 'them'}.")

    def test_a_refusal_of_its_own_pass_is_the_reason(self):
        self.being_recorded("v", T0)
        with self.full(), self.assertLogs("jobos.server"):
            said = self.leave()
        self.assertEqual(said, [leaving.FIRST, leaving.LEFT, said[2], self.left_behind()])
        self.assertRegex(said[2], rf"\AThe server at {re.escape(self.url)} has refused the "
                                  r"recordings since \d{4}-\d\d-\d\d \d\d:\d\d and says: "
                                  rf"{WORDS}\.\Z")
        self.assertIsNone(pairing.load(self.client_dirs))

    def test_a_refusal_that_the_recorders_loop_has_noted_is_the_reason(self):
        self.record("v", T0)
        self.record("v", T0 + 300)
        with self.full(), self.assertLogs("jobos.server"):
            self.loop_makes(None)
        self.a_recorder_runs(delivers=False)
        self.clock.real = 0
        self.assertEqual(self.leave(), [
            leaving.FIRST, leaving.LEFT,
            f"The server at {self.url} has refused the recordings since {self.moment(T0)} and "
            f"says: {WORDS}.", self.left_behind(2)])

    def test_a_silence_is_the_reason_as_well(self):
        self.being_recorded("v", T0)
        self.loop_makes(SILENT)
        with self.away():
            said = self.leave()
        self.assertEqual(said, [
            leaving.FIRST, leaving.LEFT, NOT_TOLD.format(self.known.client),
            f"The server at {self.url} has not answered since {self.moment(T0)}.",
            self.left_behind()])

    def test_no_reason_is_given_where_nothing_stays_behind(self):
        """Nothing had to be sent here, so nothing has asked the server since."""
        self.loop_makes(SILENT)
        self.assertEqual(self.leave(), [leaving.LEFT])
        self.assertIsNotNone(self.noted())

    def test_a_note_of_another_pairing_is_no_reason(self):
        self.being_recorded("v", T0)
        self.a_recorder_runs(delivers=False)
        self.clock.real = 0
        files.write_json(self.note, {"server": self.url, "client": "another", "since": T0})
        self.assertEqual(self.leave(), [leaving.FIRST, leaving.LEFT, self.left_behind()])

    def test_a_computer_that_is_not_paired_is_told_of_no_server(self):
        self.being_recorded("v", T0)
        self.loop_makes(SILENT)
        pairing.clear(self.client_dirs)
        self.assertEqual(self.leave(), ["This computer was not paired.", self.left_behind()])


if __name__ == "__main__":
    unittest.main()
