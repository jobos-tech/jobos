"""A deletion that a person asks for while a recording of its stretch is on its way to the server.

A recording is sent in pieces, which can take minutes on a slow line. The command that deletes and
the upload loop are two programs. What tells the loop is the list of the deletions, which the
command writes before it does anything else.
"""

import functools
import json
import unittest
from unittest import mock

from jobos import files
from jobos.client import deletions, uploader
from jobos.client import run as client_run
from jobos.client.api import Api
from tests import care_client_support as support

T0, NOW = support.T0, support.NOW


class UnderWay(support.Computer):
    """A recording that takes five pieces, and one after it that takes two."""

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(
            client_run, "Uploader", functools.partial(client_run.Uploader, piece=1000)))
        self.long = self.recording("v", T0, size=5000)
        self.next = self.recording("v", T0 + 300, size=2000)
        # What happens as a piece arrives, by its number, and what once the server has taken it.
        self.pieces, self.as_it_arrives, self.after_it = [], {}, {}
        delivery = self.server.delivery

        def arrives(name, data, headers):
            if data:
                self.pieces.append(name)
                self.as_it_arrives.get(len(self.pieces), lambda: None)()
            answer = delivery(name, data, headers)
            if data:
                self.after_it.get(len(self.pieces), lambda: None)()
            return answer

        self.server.delivery = arrives

    def deletes(self, first=T0, last=T0 + 300):
        """The first step of `jobos client delete` for a stretch, by default that of the recording
        in five pieces."""
        return self.deletion(first, last, ago=0)

    def asked_of(self, name):
        """How many requests were made for this recording."""
        return self.server.requests.count(("PUT", f"/v1/segments/{name}"))

    def noted(self):
        """The recordings that are noted as delivered."""
        return list(json.loads(files.patiently(
            client_run.uploaded_file(self.dirs).read_text, "utf-8")))


class NothingMoreIsSent(UnderWay):
    def test_of_a_recording_whose_deletion_is_written_down_between_two_pieces(self):
        """The pass does with it what it does with one that was in the list before it began."""
        self.as_it_arrives[2] = self.deletes
        done = client_run.deliver_the_rest(self.dirs)
        self.assertEqual(self.pieces, [self.long] * 2 + [self.next] * 2)
        self.assertEqual((done.sent, done.sent_bytes, done.waiting), ([self.next], 2000, 0))
        self.assertEqual((done.removed, done.deleted, done.undeleted), ([], [], []))
        self.assertEqual((self.noted(), list(self.server.kept)), ([self.next], [self.next]))
        self.assertEqual(self.in_the_ring(), [self.long, self.next], "nobody has removed it yet")

    def test_whichever_piece_it_is(self):
        """The one that is on its way as the list is written still arrives, and with the last one
        the server has the recording."""
        for piece in range(1, 6):
            with self.subTest(piece):
                for path in (client_run.uploaded_file(self.dirs),
                             deletions.deletions_file(self.dirs)):
                    files.remove(path)
                self.pieces.clear()
                self.server.kept.clear()
                self.server.parts.clear()
                self.as_it_arrives = {piece: self.deletes}
                done = client_run.deliver_the_rest(self.dirs)
                self.assertEqual(self.pieces.count(self.long), piece)
                self.assertEqual(self.long in self.server.kept, piece == 5)
                self.assertEqual(self.long in done.sent, piece == 5)

    def test_by_the_loop_which_then_waits_for_nothing(self):
        self.as_it_arrives[1] = self.deletes
        self.assertEqual(self.loop().step(), 15.0)
        self.assertEqual(self.pieces, [self.long] + [self.next] * 2)

    def test_not_even_the_question_where_its_upload_stands(self):
        """That one names it, and can complete an upload of which every byte has arrived."""
        reads = uploader._sha256

        def read(path):
            if path.name == self.long:
                self.deletes()
            return reads(path)

        with mock.patch.object(uploader, "_sha256", read):
            done = client_run.deliver_the_rest(self.dirs)
        self.assertEqual((done.sent, self.asked_of(self.long)), ([self.next], 0))

    def test_where_the_list_cannot_be_read_any_more(self):
        """Nobody knows then what must stay, so the pass ends."""
        self.as_it_arrives[2] = lambda: deletions.deletions_file(self.dirs).write_bytes(b"[")
        with self.assertRaises(deletions.Unreadable):
            client_run.deliver_the_rest(self.dirs)
        self.assertEqual(self.pieces, [self.long] * 2)

    def test_by_an_uploader_that_is_told_only_what_is_covered(self):
        """It asks that before each piece."""
        covered = set()
        self.as_it_arrives[2] = lambda: covered.add(self.long)
        sends = uploader.Uploader(Api(self.known.server, self.known.token), self.root,
                                  client_run.uploaded_file(self.dirs), clock=lambda: NOW,
                                  piece=1000, covered=lambda: covered)
        self.assertEqual(sends.run_once(quiet=0).sent, [self.next])
        self.assertEqual(self.pieces.count(self.long), 2)

    def test_where_the_file_has_changed_as_well(self):
        """It is not said to wait then."""
        def changes():
            self.deletes()
            with open(self.root / self.long, "ab") as out:
                out.write(b"more")

        self.as_it_arrives[2] = changes
        done = client_run.deliver_the_rest(self.dirs)
        self.assertEqual((done.sent, done.waiting), ([self.next], 0))


removes_what_is_open = unittest.skipIf(
    files.WINDOWS, "Windows removes no file that is open, and the uploader has a recording open "
                   "while it sends it")


class TheCommand(UnderWay):
    """`jobos client delete`, given while the uploader has the recording open."""

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch("jobos.autostart.runs", return_value=False))
        self.said = []

    def command_given(self):
        self.said.append(self.delete("--from", str(T0), "--to", str(T0 + 300)))

    def test_a_file_that_the_system_does_not_remove_meanwhile_goes_with_the_next_pass(self):
        """As on Windows. The uploader lets go of it at the next piece."""
        self.server.refuses = 403, "not_allowed", "only the owner deletes"

        def given():
            with self.in_use(self.long):
                self.command_given()

        self.after_it = {2: given}
        upload = self.loop()
        upload.step()
        self.assertIn(self.long, self.said[0][2], "the command names what it could not remove")
        self.assertEqual(self.pieces, [self.long] * 2 + [self.next] * 2)
        self.assertEqual(self.in_the_ring(), [self.long, self.next])
        self.clock.now += deletions.AT_WORK_SECONDS
        upload.step()
        self.assertEqual((self.in_the_ring(), list(self.server.kept)), ([self.next], [self.next]))

    @removes_what_is_open
    def test_nothing_more_is_sent_where_the_server_refuses_or_does_not_answer(self):
        """Nobody else would keep the recording from the server's archive."""
        for refuses in ((403, "not_allowed", "only the owner deletes"), (503, "busy", "not now")):
            with self.subTest(refuses[1]):
                files.remove(deletions.deletions_file(self.dirs))
                self.recording("v", T0, size=5000)
                self.server.refuses = refuses
                self.server.parts.clear()
                self.pieces.clear()
                self.said.clear()
                self.after_it = {2: self.command_given}
                done = client_run.deliver_the_rest(self.dirs)
                self.assertIn("Deleted here: 1 recording from ", self.said[0][1])
                self.assertEqual(self.pieces.count(self.long), 2)
                self.assertNotIn(self.long, done.sent)
                self.assertNotIn(self.long, self.server.kept)
                self.assertEqual(self.in_the_ring(), [self.next])

    @removes_what_is_open
    def test_a_deletion_that_the_server_has_carried_out_by_then_is_the_servers_to_keep(self):
        """It has left the list, and the server turns the next piece away."""
        self.after_it = {2: self.command_given}
        done = client_run.deliver_the_rest(self.dirs)
        self.assertEqual(deletions.entries(self.dirs), [])
        self.assertEqual((self.pieces.count(self.long), done.deleted), (3, [self.long]))
        self.assertEqual((list(self.server.kept), self.server.parts), ([self.next], {}))


class WhatIsAskedForEachPiece(UnderWay):
    """The list alone is asked, by the moments of the recording under way. The deletion removes the
    file from the ring, which then says nothing of it."""

    def test_a_recording_is_held_where_a_moment_of_it_is_in_the_stretch(self):
        ended = T0 + 100
        for first, last, held in ((T0 - 50, T0, False), (T0 - 50, T0 + 1, True),
                                  (T0 + 50, T0 + 60, True), (ended, ended + 5, True),
                                  (ended + 1, ended + 5, False), (ended + 1, None, False),
                                  (ended, None, True)):
            with self.subTest(first=first - T0, last=last and last - T0):
                files.remove(deletions.deletions_file(self.dirs))
                self.deletes(first, last)
                self.assertEqual(deletions.holds(self.dirs, self.long, ended), held)

    def test_one_whose_end_nobody_knows_can_reach_the_end_of_its_period(self):
        self.deletes(T0 + 250, T0 + 260)
        self.assertTrue(deletions.holds(self.dirs, self.long, None))
        self.assertFalse(deletions.holds(self.dirs, self.long, T0 + 100))

    def test_any_deletion_of_the_list_holds_it(self):
        """One that a server has refused is kept for a week. One that names its files has no
        stretch."""
        self.assertFalse(deletions.holds(self.dirs, self.long, T0 + 299), "there is no list")
        self.deletes(T0 - 600, T0 - 500)
        self.deletion(T0, T0 + 300, here=False, request=deletions.CLOSED, closed=NOW)
        self.assertTrue(deletions.holds(self.dirs, self.long, T0 + 299))
        self.assertFalse(deletions.holds(self.dirs, self.next, T0 + 599))
        with self.in_use(self.next):
            self.assertFalse(deletions.remove_named(self.dirs, self.next))
        self.assertTrue(deletions.holds(self.dirs, self.next, T0 + 599))

    def test_it_says_of_a_finished_recording_in_the_ring_what_the_pass_is_told(self):
        for first in range(T0 - 2, T0 + 302, 19):
            for last in (first + 1, first + 150, None):
                files.remove(deletions.deletions_file(self.dirs))
                self.deletes(first, last)
                self.assertEqual(deletions.holds(self.dirs, self.long, T0 + 300),
                                 self.long in deletions.covered(self.dirs), (first - T0, last))

    def test_the_newest_of_a_track_that_ended_before_the_stretch_is_sent_to_its_end(self):
        """The bytes that are sent are those that it had. That its writer may go on does not
        matter for them."""
        files.remove(self.root / self.next)
        self.recording("v", T0, ended=T0 + 100, size=5000)
        self.as_it_arrives[2] = lambda: self.deletes(T0 + 200, T0 + 250)
        self.assertEqual(client_run.deliver_the_rest(self.dirs).sent, [self.long])
        self.assertIn(self.long, deletions.covered(self.dirs), "no pass would begin with it")

    def test_the_ring_is_gone_through_no_more_often_than_before(self):
        self.deletes(T0 - 600, T0 - 500)
        with mock.patch.object(deletions, "covered", side_effect=deletions.covered) as covered:
            done = client_run.deliver_the_rest(self.dirs)
        self.assertEqual(done.sent, [self.long, self.next])
        self.assertEqual(covered.call_count, 3, "before the pass, and before each recording")


if __name__ == "__main__":
    unittest.main()
