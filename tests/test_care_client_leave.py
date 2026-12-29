"""Ending the pairing of a computer with a deletion that is not finished."""

import dataclasses
import errno
import unittest
from unittest import mock

from jobos import files, ring
from jobos.client import api, deletions, describe, leaving, pairing
from jobos.client import run as client_run
from tests import care_client_support as support

T0, NOW = support.T0, support.NOW

FIRST, LAST = T0 + 300, T0 + 600


class Leaves(support.Computer):
    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch("jobos.autostart.runs", return_value=False))
        self.there = ring.segment_name("v", FIRST)
        self.server.kept[self.there] = (FIRST, LAST - 1)

    def pairs_anew(self):
        """Pair the computer for another job, as `jobos client join` does it."""
        new = dataclasses.replace(self.known, client="c_another",
                                  job={"slug": "globex", "name": "Globex"})
        moved = client_run.set_aside(self.dirs, new)
        pairing.save(self.dirs, new)
        self.server.ended = None
        return [segment.name for segment in moved[0]]


class TheRequest(Leaves):
    def test_one_that_waits_is_sent_before_the_server_is_told(self):
        self.deletion(FIRST, LAST, here=False)
        left = leaving.leave(self.dirs)
        self.assertEqual([path for _method, path in self.server.requests],
                         ["/v1/delete", "/v1/leave"])
        self.assertEqual((left.server, left.deletions), (api.TOLD, []))
        self.assertEqual((self.server.kept, deletions.entries(self.dirs)), ({}, []))

    def test_it_is_sent_as_well_where_the_recordings_are_deleted(self):
        self.recording("v", T0 + 900)
        self.deletion(FIRST, LAST, here=False)
        left = leaving.leave(self.dirs, delete_recordings=True)
        self.assertEqual((left.deletions, left.recordings, self.server.kept), ([], [], {}))

    def test_it_is_sent_though_its_command_may_be_at_work(self):
        """There is no later pass for it. A server knows it by its identifier."""
        self.deletion(FIRST, LAST, ago=0, here=False)
        self.assertEqual(leaving.leave(self.dirs).deletions, [])
        self.assertEqual(len(self.server.asked), 1)

    def test_a_server_that_is_away_is_asked_once_and_each_is_returned(self):
        """Nobody can ask for them later: the token goes with the pairing."""
        waits = [self.deletion(FIRST, LAST, here=False), self.deletion(T0, FIRST, here=False)]
        self.server.away = True
        with mock.patch.object(api.Api, "delete", side_effect=api.Unreachable) as asks:
            left = leaving.leave(self.dirs)
        self.assertEqual((left.server, asks.call_count), (api.NOT_TOLD, 1))
        closed = [dataclasses.replace(one, request=deletions.CLOSED, reason=deletions.UNPAIRED,
                                      closed=NOW) for one in waits]
        self.assertEqual(left.deletions, closed)
        self.assertEqual(deletions.entries(self.dirs), closed, "for `jobos client status` to say")
        self.assertEqual(deletions.waiting(self.dirs), [])

    def test_one_that_the_server_refuses_now_or_for_good_is_returned_with_the_reason(self):
        for status, error, reason in ((503, "busy", deletions.UNPAIRED),
                                      (403, "too_old", "too_old")):
            with self.subTest(error):
                pairing.save(self.dirs, self.known)
                files.remove(deletions.deletions_file(self.dirs))
                self.server.ended, self.server.refuses = None, (status, error, "it is not done")
                self.deletion(FIRST, LAST, here=False)
                self.deletion(T0, FIRST, here=False)
                left = leaving.leave(self.dirs)
                self.assertEqual([one.reason for one in left.deletions], [reason, reason])
                self.assertEqual(left.server, api.TOLD)
                self.assertIsNone(pairing.load(self.dirs))

    def test_what_had_been_decided_before_is_not_returned(self):
        """The person was told of it at the command, and `jobos client status` says it."""
        self.deletion(FIRST, LAST, here=False, request=deletions.CLOSED, reason="too_old",
                      closed=NOW)
        self.assertEqual(leaving.leave(self.dirs).deletions, [])
        self.assertEqual((len(self.server.asked), self.entry().reason), (0, "too_old"))

    def test_one_of_an_earlier_pairing_is_not_asked_for(self):
        earlier = dataclasses.replace(self.known, client="c_before")
        self.deletion(FIRST, LAST, known=earlier, here=False)
        [closed] = leaving.leave(self.dirs).deletions
        self.assertEqual((closed.client, closed.reason), ("c_before", deletions.UNPAIRED))
        self.assertEqual(self.server.asked, [])

    def test_a_computer_that_is_not_paired_has_nobody_to_ask(self):
        self.deletion(FIRST, LAST)
        pairing.clear(self.dirs)
        left = leaving.leave(self.dirs)
        self.assertEqual((left.known, len(left.deletions), self.server.requests), (None, 1, []))

    def test_the_loop_closes_one_of_another_pairing_for_the_same_reason(self):
        self.deletion(FIRST, LAST, known=dataclasses.replace(self.known, client="c_before"))
        self.loop().step()
        self.assertEqual(self.entry().reason, deletions.UNPAIRED)


class WhatIsStillHere(Leaves):
    """The recorder had not closed its files, or another program holds one."""

    def setUp(self):
        super().setUp()
        self.kept = self.recording("v", FIRST)

    def test_it_stays_and_no_later_pairing_delivers_it(self):
        self.deletion(FIRST, None, request=deletions.DONE)
        left = leaving.leave(self.dirs)
        self.assertEqual((left.recordings, self.in_the_ring()), ([], [self.kept]),
                         "it is not among what waits to be sent")
        self.assertEqual((self.entry().here, self.entry().last), (True, None))
        self.server.kept.clear()
        self.assertEqual(self.pairs_anew(), [], "it stays in the ring for the next pass")
        new = self.recording("v", T0 + 900)
        loop = self.loop()
        with self.assertLogs("jobos.client"):
            client_run.log.info("a pass")
            loop.step()
        self.assertEqual(list(self.server.kept), [new])
        self.assertEqual(list(client_run.set_aside_dir(self.dirs).glob("*/*.mkv")), [])
        self.assertEqual(deletions.entries(self.dirs), [])

    def test_what_no_deletion_is_to_remove_is_moved_aside_at_the_next_pairing(self):
        """Nobody records while the computer is not paired. So the newest recording has its end, and
        a stretch up to the present whose command is gone has it where the command was given."""
        files.remove(pairing.ring_dir(self.dirs) / self.kept)
        before = self.recording("v", T0, ended=T0 + 60)
        after = self.recording("a", T0 + 900, ended=T0 + 960)
        self.deletion(FIRST, LAST, request=deletions.DONE)
        self.deletion(FIRST, None, ago=NOW - LAST, request=deletions.DONE)
        self.assertEqual(deletions.covered(self.dirs), {before, after}, "as far as a pass can tell")
        leaving.leave(self.dirs, keep_ring=True)
        self.assertEqual((sorted(self.pairs_anew()), self.in_the_ring()), ([after, before], []))

    def test_a_pass_of_the_new_pairing_does_not_deliver_it_from_the_ring_either(self):
        """It is moved out of the ring at the pairing. This is for a ring that was recorded for
        the same server and job, whose recordings stay in it."""
        self.recording("v", T0 + 900)
        self.deletion(FIRST, LAST)
        leaving.leave(self.dirs)
        pairing.save(self.dirs, dataclasses.replace(self.known, client="c_another"))
        self.server.ended = None
        self.server.kept.clear()
        with self.in_use(self.kept), self.assertLogs("jobos.client"):
            client_run.log.info("a pass")
            self.loop().step()
        self.assertNotIn(self.kept, self.server.kept)
        self.assertIn(self.kept, self.in_the_ring())


class WhatCameBack(Leaves):
    """A deletion was finished on this computer, and a disk or a copy has brought recordings of it
    back since. The server has not done its part yet. Once it has, the deletion leaves the list, and
    nobody would know any more that the person has had them deleted."""

    def setUp(self):
        super().setUp()
        self.back = [self.recording("v", FIRST), self.recording("a", FIRST)]
        self.later = self.recording("v", T0 + 900)
        self.waits = self.deletion(FIRST, LAST, here=False, shut=True)

    def names(self, left):
        return sorted(one.path.name for one in left.came_back)

    def test_it_goes_before_the_server_is_asked_and_is_not_sent(self):
        there = []
        self.server.sees = lambda path: (
            there.append(self.in_the_ring()) if path == "/v1/delete" else None)
        left = leaving.leave(self.dirs)
        self.assertEqual((there, self.names(left)), ([[self.later]], sorted(self.back)))
        self.assertEqual((left.recordings, deletions.entries(self.dirs)), ([], []))
        self.assertEqual([*self.server.kept], [self.later], "which was not deleted")

    def test_it_goes_as_well_where_the_server_is_away(self):
        self.server.away = True
        left = leaving.leave(self.dirs)
        self.assertEqual((self.names(left), self.in_the_ring()), (sorted(self.back), [self.later]))
        self.assertEqual([one.name for one in left.recordings], [self.later])
        self.assertEqual(self.entry().reason, deletions.UNPAIRED)

    def test_one_that_is_in_use_keeps_the_deletion_on_the_list(self):
        with self.in_use(self.back[0]):
            left = leaving.leave(self.dirs)
            self.assertEqual((self.names(left), self.in_the_ring()),
                             ([self.back[1]], [self.back[0]]))
        self.assertEqual((left.deletions, left.recordings), ([], []))
        self.assertEqual((self.entry().here, self.entry().request), (True, deletions.DONE))
        self.assertEqual((self.pairs_anew(), self.in_the_ring()), ([], [self.back[0]]))
        self.loop().step()
        self.assertEqual((self.in_the_ring(), deletions.entries(self.dirs)), ([], []))

    def test_one_that_the_server_has_refused_long_ago_is_carried_out_too(self):
        """The person is not told of the refusal any more. The deletion stays on the list."""
        files.write_json(deletions.deletions_file(self.dirs), [
            dataclasses.asdict(dataclasses.replace(
                self.waits, id="0" * 32, request=deletions.CLOSED, reason="too_old",
                closed=NOW - deletions.SAID_SECONDS - 1)),
            dataclasses.asdict(dataclasses.replace(self.waits, first=T0, last=FIRST))])
        left = leaving.leave(self.dirs)
        self.assertEqual((self.names(left), [one.id for one in deletions.entries(self.dirs)]),
                         (sorted(self.back), ["0" * 32]))

    def no_note(self):
        """Nothing can be written to the list, as on a disk that locks no file."""
        return mock.patch.object(deletions, "_alone", side_effect=OSError(
            errno.ENOLCK, "No locks available"))

    def test_where_that_cannot_be_noted_they_are_gone_all_the_same(self):
        """The list says already that nothing of the deletion is here."""
        deletions.note(self.dirs, self.waits, request=deletions.CLOSED, reason="too_old",
                       closed=NOW)
        with self.no_note():
            left = leaving.leave(self.dirs)
        self.assertEqual((self.names(left), self.in_the_ring()), (sorted(self.back), []))
        self.assertFalse(pairing.load(self.dirs) or self.entry().here)

    def test_one_that_is_in_use_then_keeps_the_computer_paired(self):
        """Nothing would say that it is still here, and the deletion could leave the list."""
        deletions.note(self.dirs, self.waits, request=deletions.CLOSED, reason="too_old",
                       closed=NOW)
        with self.no_note(), self.in_use(self.back[0]), self.assertRaises(OSError):
            leaving.leave(self.dirs)
        self.assertTrue(pairing.load(self.dirs))
        self.assertIn(self.back[0], self.in_the_ring())

    def away(self):
        """The recorder's settings name a directory that is not there. Returns a function that
        brings it back."""
        root = pairing.ring_dir(self.dirs)
        files.write_json(self.dirs.config / "recorder.json", {"root": str(root)})
        root.rename(root.with_name("in a drawer"))
        return lambda: root.with_name("in a drawer").rename(root)

    def test_where_the_ring_is_not_found_the_deletion_stays_on_the_list(self):
        """Nobody can tell whether something of it is there, and the server has done its part."""
        comes_back = self.away()
        left = leaving.leave(self.dirs)
        self.assertEqual((left.came_back, left.server), ((), api.TOLD))
        self.assertEqual((self.entry().here, self.entry().request), (True, deletions.DONE))
        comes_back()
        self.assertEqual([one.name for one in client_run.unsent(self.dirs)], [self.later])

    def test_and_where_that_cannot_be_noted_the_computer_stays_paired(self):
        self.away()
        with self.no_note(), self.assertRaises(OSError):
            leaving.leave(self.dirs)
        self.assertEqual((pairing.load(self.dirs), self.server.asked), (self.known, []))

    def test_one_that_was_refused_is_on_the_list_already_and_nobody_is_told_of_it(self):
        deletions.note(self.dirs, self.waits, request=deletions.CLOSED, reason="too_old",
                       closed=NOW - deletions.SAID_SECONDS)
        self.away()
        out = self.command("leave")[1]
        self.assertFalse(self.entry().here)
        self.assertNotIn("deletion", out)
        self.assertNotIn(describe.LIST.capitalize(), out)

    def test_a_ring_that_is_left_as_it_is_keeps_them(self):
        """Whoever asks for that carries the deletion out itself."""
        left = leaving.leave(self.dirs, keep_ring=True)
        self.assertEqual((left.came_back, sorted(self.in_the_ring())),
                         ((), sorted([*self.back, self.later])))

    def test_the_command_says_how_many_went(self):
        self.assertEqual(self.command("leave"), (0, (
            "Delivering the last recordings first, for at most 30 seconds.\n"
            "This computer no longer records for Acme Ltd.\n"
            "2 recordings (4.0 KB) that you have had deleted were here again, and are deleted "
            "now.\n"), ""))
        self.assertEqual(self.in_the_ring(), [])

    def test_and_where_it_is_one(self):
        files.remove(pairing.ring_dir(self.dirs) / self.back[0])
        self.assertIn("\n1 recording (2.0 KB) that you have had deleted was here again, and is "
                      "deleted now.\n", self.command("leave", "--delete-recordings")[1])


class TheCommand(Leaves):
    def test_it_names_each_stretch_and_who_can_delete_it(self):
        self.deletion(FIRST, LAST, here=False)
        self.deletion(T0, FIRST, here=False)
        self.server.away = True
        status, out, err = self.command("leave")
        self.assertEqual((status, err), (0, ""))
        said = (f"The server at {self.known.server} has not deleted what this computer recorded "
                "from {} to {}: this computer is no longer paired with it. What it has of that "
                "time stays there until its owner deletes it.")
        self.assertEqual(out.splitlines(), [
            "This computer no longer records for Acme Ltd.",
            "The server could not be told, so it still lists this computer as paired; `jobos "
            f"server revoke {self.known.client}` ends the pairing there.",
            said.format(self.at(FIRST), self.at(LAST)), said.format(self.at(T0), self.at(FIRST))])
        self.assertIn(said.format(self.at(FIRST), self.at(LAST)), self.command("status")[1])

    def test_nothing_is_said_where_the_server_took_them(self):
        self.deletion(FIRST, LAST, here=False)
        self.assertEqual(self.command("leave"),
                         (0, "This computer no longer records for Acme Ltd.\n", ""))

    def test_it_says_what_is_still_on_this_computer(self):
        """Behind what the server did not take. What it had refused before is for `jobos client
        status` to say."""
        used = [self.recording("v", FIRST), self.recording("v", T0)]
        self.deletion(FIRST, LAST)
        self.deletion(T0, FIRST, request=deletions.CLOSED, reason="too_old", closed=NOW)
        self.server.away = True
        with self.in_use(*used):
            status, out, err = self.command("leave", "--delete-recordings")
        self.assertEqual((status, err), (0, ""))
        refused, *here = out.splitlines()[2:]
        self.assertTrue(refused.startswith(f"The server at {self.known.server} has not deleted "
                                           f"what this computer recorded from {self.at(FIRST)} "))
        self.assertEqual(here, [
            support.STILL_HERE.format(self.at(FIRST), self.at(LAST)),
            support.STILL_HERE.format(self.at(T0), self.at(FIRST)),
            f"The list of what you asked to be deleted stays in "
            f"{deletions.deletions_file(self.dirs)}, and keeps a later pairing from delivering "
            "it."])
        self.assertEqual(self.command("leave")[1].splitlines(),
                         ["This computer was not paired.", *here], "and as long as it is here")

    def test_what_the_leaving_has_deleted_is_not_said_to_be_here(self):
        self.recording("v", FIRST)
        self.deletion(FIRST, LAST)
        self.server.away = True
        out = self.command("leave", "--delete-recordings")[1]
        self.assertEqual(self.in_the_ring(), [])
        self.assertIn("\nThe server at ", out)
        self.assertNotIn("A deletion is not finished", out)

    def test_entries_that_cannot_be_read_are_named_and_the_computer_stays_paired(self):
        """What waits for the server could not be asked for later."""
        for words in ((), ("--delete-recordings",)):
            with self.subTest(words), self.unreadable():
                self.assertEqual(self.command("leave", *words), (1, "", (
                    f"jobos: {deletions.deletions_file(self.dirs)} cannot be used: Input/output "
                    "error\n")))
        self.assertEqual((pairing.load(self.dirs), self.server.requests), (self.known, []))


if __name__ == "__main__":
    unittest.main()
