"""What the upload side does with the deletions of a recorded computer, and what it does with a
recording whose stretch was deleted on the server."""

import json
import unittest
from unittest import mock

from jobos import files, ring
from jobos.client import api, deletions, leaving, pairing
from jobos.client import run as client_run
from jobos.client.api import Api
from tests import care_client_support as support

T0, NOW = support.T0, support.NOW
DAY = 86400

BEFORE, WITHIN, AFTER = T0, T0 + 300, T0 + 600
"""The beginnings of three periods. The tests delete the one in the middle."""


class NothingOfTheStretchIsDelivered(support.Computer):
    """While the command that a person gave is still at work, or has not finished."""

    def setUp(self):
        super().setUp()
        self.beside = [self.recording("v", BEFORE, ended=BEFORE + 299),
                       self.recording("v", AFTER)]
        self.within = self.recording("v", WITHIN)

    def held_back(self):
        """Hold that the server has what lies beside the stretch and nothing of it, and that this
        computer still has that recording."""
        self.assertEqual(sorted(self.server.kept), self.beside)
        self.assertIn(self.within, self.in_the_ring())

    def test_by_the_loop(self):
        self.deletion(WITHIN, AFTER, ago=0)
        self.assertEqual(self.loop().step(), 15.0, "and nothing is said to wait")
        self.held_back()

    def test_by_the_pass_after_the_end_of_a_recorder(self):
        self.deletion(WITHIN, AFTER, ago=0)
        done = client_run.deliver_the_rest(self.dirs)
        self.assertEqual((done.sent, done.waiting), (self.beside, 0))
        self.held_back()

    def test_by_leaving(self):
        self.deletion(WITHIN, AFTER, ago=0)
        left = leaving.leave(self.dirs)
        self.assertEqual((left.server, left.recordings), (api.TOLD, []))
        self.held_back()

    def test_one_without_an_end_covers_everything_from_its_start_on(self):
        self.recording("a", WITHIN)
        later = self.recording("v", T0 + 900)
        self.deletion(WITHIN, None, ago=0)
        self.loop().step()
        self.assertEqual(list(self.server.kept), self.beside[:1])
        self.assertIn(later, self.in_the_ring())

    def test_either_thing_that_is_left_to_do_keeps_it_back(self):
        for more in ({"here": False}, {"request": deletions.DONE}, {"request": None}):
            with self.subTest(more):
                files.remove(deletions.deletions_file(self.dirs))
                self.server.kept.clear()
                self.deletion(WITHIN, AFTER, ago=0, **more)
                client_run.deliver_the_rest(self.dirs)
                self.assertNotIn(self.within, self.server.kept)

    def test_one_of_which_nothing_is_left_to_do_keeps_it_back_while_it_is_in_the_list(self):
        """A recording of the stretch can turn up later, as on a volume that was away."""
        kept = self.deletion(WITHIN, AFTER, here=False, request=deletions.CLOSED, closed=NOW)
        client_run.deliver_the_rest(self.dirs)
        self.held_back()
        self.loop().step()
        self.assertEqual(sorted(self.server.kept), self.beside)
        self.assertNotIn(self.within, self.in_the_ring())
        self.assertEqual(self.entry(), deletions.note(self.dirs, kept, shut=True))

    def test_one_that_is_asked_for_while_a_pass_runs(self):
        """The first of three is on its way as the person asks."""
        self.server.when[self.beside[0]] = lambda: self.deletion(WITHIN, AFTER, ago=0)
        done = client_run.deliver_the_rest(self.dirs)
        self.assertEqual((done.sent, done.waiting), (self.beside, 0))
        self.held_back()

    def test_a_pass_that_has_no_time_does_not_count_it_as_waiting(self):
        self.deletion(WITHIN, AFTER, ago=0)
        done = client_run.deliver_the_rest(self.dirs, budget_seconds=0)
        self.assertEqual((done.sent, done.waiting), ([], len(self.beside)))

    def test_what_the_last_pass_did_is_there_also_where_it_ends_in_an_error(self):
        """For a command that says what the server took."""
        write, done = files.write_json, client_run.Pass()

        def writes(path, value):
            if path == client_run.uploaded_file(self.dirs):
                raise OSError(28, "No space left on device", str(path))
            write(path, value)

        with mock.patch.object(files, "write_json", writes), self.assertRaises(OSError):
            client_run.deliver_the_rest(self.dirs, done=done)
        self.assertEqual(sorted(done.sent), sorted([*self.beside, self.within]))
        self.assertEqual(sorted(self.server.kept), sorted(done.sent))
        self.assertEqual(done.unnoted.errno, 28)

    @unittest.skipIf(files.WINDOWS, "Windows removes no file that is open, and the uploader has "
                                    "a recording open while it sends it")
    def test_a_recording_that_is_deleted_while_it_is_sent_is_not_noted_as_delivered(self):
        """Not even the newest of its track, which is noted as long as it stays in the ring."""
        newest = self.beside[1]
        self.server.when[newest] = lambda: files.remove(self.root / newest)
        done = client_run.deliver_the_rest(self.dirs)
        self.assertIn(newest, done.sent)
        noted = json.loads(client_run.uploaded_file(self.dirs).read_text(encoding="utf-8"))
        self.assertEqual(noted, {})

    def test_a_recording_that_is_deleted_before_its_first_piece_does_not_fail_the_pass(self):
        """The server has been asked where its upload stands."""
        def sees(path):
            if path.endswith(self.within):
                files.remove(self.root / self.within)

        self.server.sees = sees
        done = client_run.deliver_the_rest(self.dirs)
        self.assertEqual((done.sent, sorted(self.server.kept)), (self.beside, self.beside))

    def test_entries_that_cannot_be_read_stop_the_pass(self):
        """Nobody knows then what must not be delivered."""
        path = deletions.deletions_file(self.dirs)
        path.mkdir()
        with self.assertLogs("jobos.client", "WARNING"), self.assertRaises(OSError):
            self.loop().step()
        self.assertEqual(self.server.kept, {})


class TheLoopGoesOn(support.Computer):
    """With a deletion that the command left unfinished."""

    def step(self, loop=None):
        """One pass of the loop, whose lines in the log are held by other tests."""
        with self.assertLogs("jobos.client") as said:
            client_run.log.info("a pass")
            (loop or self.loop()).step()
        return [record.getMessage() for record in said.records[1:]]

    def asked(self):
        """The identifiers of the requests for a deletion, in their order."""
        return [body["id"] for body in self.server.asked]

    def test_a_request_that_waited_is_sent_before_anything_is_delivered(self):
        newest = self.recording("v", AFTER)
        self.server.kept[ring.segment_name("v", WITHIN)] = (WITHIN, AFTER - 1)
        entry = self.deletion(WITHIN, AFTER)
        said = self.step()
        self.assertEqual(self.server.requests[0], ("POST", "/v1/delete"))
        self.assertEqual(self.server.asked, [{"id": entry.id, "from": WITHIN, "to": AFTER}])
        self.assertEqual(list(self.server.kept), [newest])
        self.assertEqual(deletions.entries(self.dirs), [], "nothing is left to do")
        self.assertIn("the server has carried out a deletion that had waited", said)

    def test_a_server_that_is_away_is_asked_again_with_the_same_identifier(self):
        entry = self.deletion(WITHIN, AFTER)
        loop = self.loop()
        self.server.away = True
        with self.assertRaises(client_run.Unreachable):
            loop.step()
        self.assertEqual(self.entry(), deletions.replace(entry, here=False, shut=True))
        self.server.away = False
        self.step(loop)
        self.assertEqual(self.asked(), [entry.id])
        self.assertEqual(deletions.entries(self.dirs), [])

    def test_a_server_that_is_away_is_asked_for_one_of_several_in_a_pass(self):
        for number in range(3):
            self.deletion(T0 + 60 * number, T0 + 60 * number + 60)
        self.server.away = True
        with mock.patch.object(Api, "delete", side_effect=client_run.Unreachable) as asks, \
                self.assertRaises(client_run.Unreachable):
            self.loop().step()
        self.assertEqual(asks.call_count, 1)
        self.assertEqual(len(deletions.waiting(self.dirs)), 3)

    def test_an_answer_that_was_lost_is_given_again(self):
        """The server has done it, and knows the second request by its identifier."""
        self.server.kept[ring.segment_name("v", WITHIN)] = (WITHIN, AFTER)
        entry = self.deletion(WITHIN, AFTER)
        loop = self.loop()
        self.server.loses = True
        with self.assertRaises(client_run.Unreachable):
            loop.step()
        self.assertEqual(deletions.waiting(self.dirs),
                         [deletions.replace(entry, here=False, shut=True)])
        self.server.loses = False
        self.step(loop)
        self.assertEqual(self.asked(), [entry.id, entry.id])
        self.assertEqual((deletions.entries(self.dirs), len(self.server.stretches)), ([], 1))

    def test_a_server_that_refuses_for_good_is_not_asked_again(self):
        for status, error in ((403, "not_allowed"), (403, "too_old"), (400, "bad_stretch")):
            with self.subTest(error):
                files.remove(deletions.deletions_file(self.dirs))
                self.server.asked.clear()
                self.server.refuses = status, error, "it does\nnot do this."
                entry = self.deletion(WITHIN, AFTER)
                loop = self.loop()
                said = self.step(loop)
                self.assertEqual(self.entry(), deletions.replace(
                    entry, here=False, shut=True, request=deletions.CLOSED, reason=error,
                    words="it does not do this", closed=NOW))
                self.assertIn(f"the server refuses a deletion for good ({error})", said)
                self.step(loop)
                self.assertEqual(len(self.server.asked), 1)

    def test_a_stretch_that_has_ended_there_and_is_refused_is_refused_for_good(self):
        """Also in the second in which it ended by the server's clock."""
        self.server.refuses = 400, "bad_stretch", "it is none"
        self.deletion(WITHIN, NOW)
        self.assertEqual(self.server.clock.time(), NOW)
        self.step()
        self.assertEqual((self.entry().request, self.entry().reason),
                         (deletions.CLOSED, "bad_stretch"))

    def test_a_server_that_does_not_know_the_address(self):
        """Its JobOS is an older one, whose words are for whoever writes a client."""
        self.server.refuses = 404, "not_found", "nothing is served at this address"
        self.deletion(WITHIN, AFTER)
        self.step()
        closed = self.entry()
        self.assertEqual((closed.request, closed.reason, closed.words, closed.closed),
                         (deletions.CLOSED, deletions.NOT_SERVED, None, NOW))

    def test_a_server_that_says_not_now_is_asked_again_and_the_pass_goes_on(self):
        newest = self.recording("v", AFTER)
        entry = self.deletion(WITHIN, AFTER)
        loop = self.loop()
        for status, error in ((503, "busy"), (507, "no_space"), (500, "failed"),
                              (401, "unauthorized")):
            self.server.refuses = status, error, "not now"
            self.assertEqual(self.step(loop), ["sent 1 segment, 2000 bytes; 0 waiting"]
                             if status == 503 else [])
            self.assertEqual(self.entry().request, deletions.WAITING)
        self.assertEqual(list(self.server.kept), [newest])
        self.server.refuses = None
        self.step(loop)
        self.assertEqual((set(self.asked()), len(self.asked())), ({entry.id}, 5))
        self.assertEqual(deletions.entries(self.dirs), [])

    def test_a_server_whose_clock_is_behind_takes_it_once_the_moment_has_passed(self):
        """It takes no stretch that ends in the future, by its own clock."""
        entry = self.deletion(WITHIN, AFTER)
        self.server.clock = support.Clock(AFTER - 1)
        loop = self.loop()
        self.step(loop)
        self.assertEqual(self.entry(), deletions.replace(entry, here=False, shut=True))
        self.server.clock.now = AFTER
        self.step(loop)
        self.assertEqual(self.server.stretches, [(WITHIN, AFTER)])
        self.assertEqual(deletions.entries(self.dirs), [])

    def test_a_pairing_that_the_server_has_ended(self):
        """The request is closed, and the delivery after it ends the pairing here."""
        self.recording("v", BEFORE)
        self.deletion(WITHIN, AFTER)
        self.server.ended = "revoked"
        self.assertIn("the server ended this computer's pairing; recording stops", self.step())
        self.assertEqual((self.entry().request, self.entry().reason),
                         (deletions.CLOSED, "revoked"))
        self.assertIsNone(pairing.load(self.dirs))

    def test_one_of_another_pairing_is_not_asked_for_and_covers_as_before(self):
        """Its token went with the pairing, and this server has nothing of its recordings."""
        used, newest = self.recording("v", WITHIN), self.recording("v", AFTER)
        other = pairing.Pairing(server=self.known.server, client="c_another", token="another",
                                job={"slug": "globex", "name": "Globex"})
        self.deletion(WITHIN, AFTER, known=other)
        with self.in_use(used):
            said = self.step()
        self.assertEqual(self.server.asked, [])
        self.assertEqual((self.entry().here, self.entry().request, self.entry().reason),
                         (True, deletions.CLOSED, deletions.UNPAIRED))
        self.assertEqual(list(self.server.kept), [newest])
        self.assertNotIn("carried out", "".join(said))
        self.step()
        self.assertEqual((self.in_the_ring(), self.entry().here), ([newest], False))

    def test_a_computer_that_is_not_paired_removes_what_is_left_all_the_same(self):
        self.recording("v", WITHIN)
        newest = self.recording("v", AFTER)
        self.deletion(WITHIN, AFTER)
        pairing.clear(self.dirs)
        self.step()
        self.assertEqual((self.in_the_ring(), self.server.requests), ([newest], []))
        self.assertEqual((self.entry().here, self.entry().reason),
                         (False, deletions.UNPAIRED))

    def test_what_was_in_use_is_removed_by_a_later_pass(self):
        used = self.recording("v", WITHIN)
        self.recording("v", AFTER)
        self.deletion(WITHIN, AFTER, request=deletions.DONE)
        loop = self.loop()
        with self.in_use(used):
            self.step(loop)
        self.assertIn(used, self.in_the_ring())
        self.step(loop)
        self.assertNotIn(used, self.in_the_ring())
        self.assertEqual(deletions.entries(self.dirs), [])

    def test_a_deletion_is_left_to_its_command_for_a_minute(self):
        self.assertEqual(deletions.AT_WORK_SECONDS, 60)
        self.recording("v", WITHIN)
        self.recording("v", AFTER)
        self.deletion(WITHIN, AFTER, ago=0)
        loop = self.loop()
        self.clock.now += 59
        self.step(loop)
        self.assertEqual((self.server.asked, len(self.in_the_ring())), ([], 2))
        self.clock.now += 1
        self.step(loop)
        self.assertEqual((len(self.server.asked), len(self.in_the_ring())), (1, 1))

    def test_one_that_was_asked_for_in_the_future_does_not_wait_for_it(self):
        """The clock of this computer has been set back since."""
        self.deletion(WITHIN, AFTER, ago=-3600)
        self.step()
        self.assertEqual(len(self.server.asked), 1)

    def test_what_is_recorded_after_a_command_that_was_broken_off_is_kept(self):
        """It had not paused the recording, so its stretch ends where the person asked."""
        self.clock.now = AFTER + 60
        self.recording("v", WITHIN)
        entry = self.deletion(WITHIN, None, ago=0)
        self.recording("v", AFTER)          # which held the moment of the asking
        later = self.recording("v", T0 + 900)
        self.clock.now = NOW + 600
        self.step()
        self.assertEqual((self.in_the_ring(), list(self.server.kept)), ([later], [later]))
        self.assertEqual(self.server.asked,
                         [{"id": entry.id, "from": WITHIN, "to": AFTER + 60}])
        self.assertEqual(deletions.entries(self.dirs), [])

    def test_a_recorder_that_closes_its_files_late_loses_them_while_the_pause_lasts(self):
        """The command had waited for it in vain, and the person has not resumed since."""
        self.recording("v", WITHIN)
        newest = self.recording("v", AFTER)
        self.flag.touch()
        entry = self.deletion(WITHIN, None, ago=60, request=deletions.DONE)
        loop = self.loop()
        self.step(loop)
        self.assertEqual((self.in_the_ring(), self.server.kept), ([newest], {}))
        self.assertEqual(self.entry(), deletions.replace(entry, last=NOW - 60),
                         "it ends when it was asked for")
        self.paused_and_closed()
        self.step(loop)
        self.assertEqual((self.in_the_ring(), self.server.kept), ([], {}))
        self.assertEqual(deletions.entries(self.dirs), [])

    def test_one_that_was_refused_is_dropped_after_seven_days(self):
        self.deletion(WITHIN, AFTER, here=False, request=deletions.CLOSED, reason="too_old",
                      closed=NOW)
        loop = self.loop()
        self.clock.now = NOW + 7 * DAY - 1
        self.step(loop)
        self.assertEqual(self.entry().reason, "too_old")
        self.clock.now += 1
        self.step(loop)
        self.assertEqual(json.loads(deletions.deletions_file(self.dirs).read_text()), [])

    def test_a_deletion_that_cannot_go_on_does_not_keep_the_pass_from_delivering(self):
        newest = self.recording("v", AFTER)
        self.deletion(WITHIN, AFTER)
        refused = OSError(28, "No space left on device", "deletions.json")
        with mock.patch.object(deletions, "note", side_effect=refused):
            said = self.step()
        self.assertEqual(list(self.server.kept), [newest])
        self.assertEqual(said[0], "a deletion could not go on: [Errno 28] No space left on "
                                  "device: 'deletions.json'")


class DeletedOnTheServer(support.Computer):
    """The answer `deleted` to a delivery: the server had deleted that stretch before."""

    def setUp(self):
        super().setUp()
        self.gone = self.recording("v", WITHIN)
        self.other = self.recording("v", AFTER)

    def deletes(self):
        """The owner deletes the stretch on the server."""
        self.server.stretches.append((WITHIN + 1, WITHIN + 2))

    def passes(self, piece=1000):
        """A pass that sends pieces of this size, and what it says in the log."""
        api = Api(self.known.server, self.known.token)
        uploader = client_run.uploader_for(self.dirs, api)
        uploader.piece = piece
        with self.assertLogs("jobos.client") as said:
            client_run.log.info("a pass")
            done = uploader.run_once()
        return done, [record.getMessage() for record in said.records[1:]]

    def removed_here(self, done, said):
        """Hold that it is removed at once, counted apart and noted nowhere."""
        self.assertEqual(self.in_the_ring(), [self.other])
        self.assertEqual((done.sent, done.sent_bytes, done.waiting), ([self.other], 2000, 0))
        self.assertEqual((done.deleted, done.removed), ([self.gone], []))
        noted = json.loads(client_run.uploaded_file(self.dirs).read_text(encoding="utf-8"))
        self.assertEqual(list(noted), [self.other])
        self.assertEqual(said, ["the server had deleted the stretch of a recording, which is "
                                "deleted here as well"])

    def test_as_the_answer_to_the_question_where_the_upload_stands(self):
        self.deletes()
        self.removed_here(*self.passes())
        self.assertEqual(self.server.requests.count(("PUT", f"/v1/segments/{self.gone}")), 1,
                         "nothing of it is sent")

    def test_as_the_answer_to_a_piece(self):
        self.server.when[self.gone] = self.deletes
        self.removed_here(*self.passes())
        self.assertEqual(self.server.requests.count(("PUT", f"/v1/segments/{self.gone}")), 2)

    def test_as_the_answer_to_the_last_piece(self):
        """The first of two has arrived before the owner deletes."""
        self.server.when[self.gone] = lambda: self.server.when.update({self.gone: self.deletes})
        self.removed_here(*self.passes())
        self.assertEqual(self.server.requests.count(("PUT", f"/v1/segments/{self.gone}")), 3)
        self.assertEqual(self.server.parts, {})

    def test_the_newest_of_a_track_is_removed_as_well(self):
        self.server.stretches.append((AFTER + 1, AFTER + 2))
        done, _said = self.passes()
        self.assertEqual((done.sent, done.deleted), ([self.gone], [self.other]))
        self.assertEqual(self.in_the_ring(), [], "and what was delivered goes as it always does")

    def test_one_that_is_in_use_is_left_to_the_deletions(self):
        """No later pass asks about it again. The loop removes it (`deletions.go_on`)."""
        self.deletes()
        with self.in_use(self.gone):
            done, _said = self.passes()
        self.assertEqual((done.deleted, done.undeleted, self.in_the_ring()),
                         ([], [self.gone], [self.gone, self.other]))
        done, _said = self.passes()
        self.assertEqual((done.deleted, done.undeleted), ([], []))
        self.assertEqual((self.in_the_ring(), deletions.covered(self.dirs)),
                         ([self.gone, self.other], {self.gone}))

    def test_a_server_that_says_so_has_answered(self):
        """The note that it does not answer goes, as after a recording that it took."""
        self.server.stretches.append((0, NOW))
        loop = self.loop()
        client_run.unanswered(self.dirs, self.known)
        loop.reported = float("inf")            # no report is due in this pass
        loop.known, loop.api = self.known, Api(self.known.server, self.known.token)
        loop.step()
        self.assertIsNone(client_run.standstill(self.dirs, self.known))
        self.assertEqual(self.in_the_ring(), [])

    def test_so_it_has_in_the_pass_after_a_recorders_end(self):
        self.server.stretches.append((0, NOW))
        client_run.unanswered(self.dirs, self.known)
        with mock.patch.object(Api, "status", side_effect=client_run.Unreachable), \
                self.assertLogs("jobos.client"):
            done = client_run.deliver_the_rest(self.dirs)
        self.assertEqual(len(done.deleted), 2)
        self.assertIsNone(client_run.standstill(self.dirs, self.known))

    def test_a_pass_that_a_person_makes_says_so(self):
        for stretch, said in (
                ((WITHIN + 1, WITHIN + 2),
                 "Sent 1 recording (2.0 KB); 0 are waiting.\n"
                 "The server had deleted the stretch of 1 recording, which is deleted here as "
                 "well.\n"),
                ((0, NOW), "Sent 0 recordings (0 bytes); 0 are waiting.\n"
                           "The server had deleted the stretch of 2 recordings, which are "
                           "deleted here as well.\n")):
            with self.subTest(stretch):
                self.gone, self.other = self.recording("v", WITHIN), self.recording("v", AFTER)
                files.remove(client_run.uploaded_file(self.dirs))
                self.server.stretches[:] = [stretch]
                with self.assertLogs("jobos.client"):
                    self.assertEqual(self.command("upload", "--once"), (0, said, ""))


if __name__ == "__main__":
    unittest.main()
