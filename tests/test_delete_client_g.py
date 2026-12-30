"""What the delivery and the request say of a deletion. A recording that the server calls deleted
and that cannot be removed here is written down, and goes later. A request is done when nothing is
left on the server, and only the answer of one that has deleted counts. And after Ctrl-C the command
says what is so."""

import dataclasses
import errno
import json
import os
import unittest
from unittest import mock

from jobos import files, ring
from jobos.client import deletions, leaving, pairing
from jobos.client import run as client_run
from jobos.client.api import Api, Unreachable
from jobos.client.recorder import supervisor
from jobos.client.uploader import Uploader
from tests import care_client_support as support

T0, NOW = support.T0, support.NOW

FIRST, LAST = T0 + 300, T0 + 600

GONE = "the server had deleted the stretch of a recording, which is deleted here as well"
LEFT = ("the server had deleted the stretch of a recording, which could not be deleted here; "
        "nothing of it is sent, and it is deleted as soon as it can be")


class DeletedOnTheServer(support.Computer):
    """The answer `deleted` to a delivery, for a recording that another program has open here."""

    def setUp(self):
        super().setUp()
        self.gone = self.recording("v", FIRST)
        self.server.stretches.append((FIRST + 1, FIRST + 2))

    def passes(self, *in_use):
        """One pass of the loop with these recordings in use. Returns what the pass did and what
        the log says."""
        loop = self.loop()
        with self.in_use(*in_use), self.assertLogs("jobos.client") as said:
            client_run.log.info("a pass")
            loop.step()
        return loop.last, [record.getMessage() for record in said.records[1:]]

    def asked_about(self, name):
        return self.server.requests.count(("PUT", f"/v1/segments/{name}"))

    def test_it_is_counted_apart_and_written_down_by_its_name(self):
        done, said = self.passes(self.gone)
        self.assertEqual((done.deleted, done.undeleted), ([], [self.gone]))
        self.assertEqual((done.sent, done.removed, done.waiting), ([], [], 0))
        self.assertEqual(said, [LEFT])
        entry = self.entry()
        self.assertEqual((entry.names, entry.first, entry.last), ([self.gone], 0, 0))
        self.assertEqual((entry.here, entry.shut, entry.request, entry.server),
                         (True, True, None, None))

    def test_it_goes_at_the_pass_that_finds_it_free(self):
        """And until then the server is not asked about it any more."""
        self.passes(self.gone)
        self.passes(self.gone)
        self.assertEqual((self.in_the_ring(), self.entry().names), ([self.gone], [self.gone]))
        self.passes()
        self.assertEqual((self.in_the_ring(), deletions.entries(self.dirs)), ([], []))
        self.assertEqual((self.asked_about(self.gone), self.server.asked), (1, []))

    def test_it_goes_where_the_pairing_has_ended(self):
        self.passes(self.gone)
        pairing.clear(self.dirs)
        self.server.away = True
        self.passes(self.gone)
        self.assertEqual(self.in_the_ring(), [self.gone])
        self.passes()
        self.assertEqual((self.in_the_ring(), deletions.entries(self.dirs)), ([], []))

    def test_it_goes_where_it_was_set_aside_for_another_job(self):
        """Pairing a computer anew moves what the ring holds into a directory of its own, and this
        one too where the list of the deletions cannot be read at that moment."""
        self.passes(self.gone)
        other = self.recording("v", T0)
        new = dataclasses.replace(self.known, client="c_another", job={"slug": "globex"})
        with self.unreadable():
            moved, where = client_run.set_aside(self.dirs, new)
        self.assertEqual([one.name for one in moved], [other, self.gone])
        pairing.save(self.dirs, new)
        self.passes()
        self.assertEqual([path.name for path in where.iterdir()], [other])
        self.assertEqual(deletions.entries(self.dirs), [])

    def test_nothing_else_is_covered_or_removed_by_it(self):
        """The recordings before and after it, and the sound of its own moments, are delivered while
        it waits, and stay when it goes."""
        def others():
            return sorted([self.recording("v", T0), self.recording("a", FIRST),
                           self.recording("v", LAST)])

        self.passes(self.gone)
        names = others()
        self.assertEqual(deletions.covered(self.dirs), {self.gone})
        self.server.stretches.clear()           # which speaks for the server alone
        self.passes(self.gone)
        self.assertEqual((sorted(self.server.kept), self.entry().names), (names, [self.gone]))
        others()
        deletions.go_on(self.dirs, self.known, None, closed=True)
        self.assertEqual((sorted(self.in_the_ring()), deletions.entries(self.dirs)), (names, []))

    def test_an_uploader_that_is_given_no_way_to_delete_leaves_it(self):
        api = Api(self.known.server, self.known.token)
        self.addCleanup(api.close)
        with self.assertLogs("jobos.client"):
            done = Uploader(api, self.root, client_run.uploaded_file(self.dirs)).run_once()
        self.assertEqual((done.deleted, done.undeleted, self.in_the_ring()),
                         ([], [self.gone], [self.gone]))

    def test_the_names_of_what_is_gone_are_in_no_list(self):
        """It had been delivered before its file changed, and somebody has asked for the sizes."""
        newest = self.recording("v", LAST)
        lists = client_run.uploaded_file(self.dirs), self.root / supervisor.TRACKS_CACHE
        for in_use in ((), (self.gone,)):
            with self.subTest(in_use=in_use):
                self.recording("v", FIRST)
                for path in lists:
                    files.write_json(path, {self.gone: [1, 1], newest: [1, 1]})
                self.passes(*in_use)
                self.passes()
                self.assertEqual(self.in_the_ring(), [newest])
                for path in lists:
                    held = json.loads(files.patiently(path.read_text, "utf-8"))
                    self.assertEqual(list(held), [newest])

    def test_a_pass_that_a_person_makes_says_each_as_it_is(self):
        """With one removed and one not, and with two of each."""
        others = [self.recording("a", FIRST), self.recording("a", T0), self.recording("v", T0)]
        self.server.stretches.append((T0 + 1, T0 + 2))
        for in_use, gone, left in (
                (1, "3 recordings, which are deleted here as well.",
                 "1 recording, which could not be deleted here. Nothing of it is sent, and the "
                 "recorder deletes it as soon as it can."),
                (3, "1 recording, which is deleted here as well.",
                 "3 recordings, which could not be deleted here. Nothing of them is sent, and the "
                 "recorder deletes them as soon as it can.")):
            with self.subTest(in_use):
                for name in (self.gone, *others):
                    self.recording(*ring.parse_name(name))
                with self.in_use(*(self.gone, *others)[:in_use]), \
                        self.assertLogs("jobos.client") as said:
                    status, out, err = self.command("upload", "--once")
                had = "The server had deleted the stretch of "
                self.assertEqual((status, out, err), (
                    0, "Sent 0 recordings (0 bytes); 0 are waiting.\n"
                       f"{had}{gone}\n{had}{left}\n", ""))
                words = [record.getMessage() for record in said.records]
                self.assertEqual((words.count(GONE), words.count(LEFT)), (4 - in_use, in_use))
                deletions.deletions_file(self.dirs).unlink()

    def test_status_says_how_many_wait(self):
        said = ("A deletion is not finished: {} whose time was deleted on the server {} still on "
                "this computer. Nothing of {} is sent, and the recorder deletes {} as soon as it "
                "can, while it runs.\n")
        one, two = said.format("1 recording", "is", *["it"] * 2), said.format(
            "2 recordings", "are", *["them"] * 2)
        self.passes(self.gone)
        self.assertIn(one, self.command("status")[1])
        other = self.recording("a", FIRST)
        self.passes(self.gone, other)
        self.assertIn(two, self.command("status")[1])
        self.assertIn(two, self.command("leave")[1], "and as long as they are here")
        files.remove(self.root / other)
        out = self.command("status")[1]
        self.assertIn(one, out)
        self.assertNotIn("1970", out)
        self.passes()
        self.assertNotIn("not finished", self.command("status")[1])

    def test_status_says_that_it_waits_for_the_ring(self):
        self.passes(self.gone)
        settings = self.dirs.config / "recorder.json"
        settings.write_text("{", encoding="utf-8")
        self.passes()
        self.assertEqual((self.entry().here, self.entry().shut), (True, True))
        self.assertIn(
            "A deletion is not finished: 1 recording whose time was deleted on the server can "
            "still be on this computer, because its ring is not found now. "
            f"{pairing.ring_unknown(self.dirs)} Nothing of it is sent, and the recorder deletes "
            "it once it finds the ring, while it runs.\n", self.command("status")[1])

    def test_a_server_that_says_so_has_answered(self):
        """The note that it does not answer goes, as after a recording that it took."""
        api = Api(self.known.server, self.known.token)
        for passes in ("loop", "last"):
            with self.subTest(passes):
                self.recording("v", FIRST)
                client_run.unanswered(self.dirs, self.known)
                with self.in_use(self.gone), self.assertLogs("jobos.client"):
                    if passes == "loop":
                        loop = self.loop()
                        loop.reported, loop.known, loop.api = float("inf"), self.known, api
                        loop.step()
                    else:
                        with mock.patch.object(Api, "status", side_effect=Unreachable("away")):
                            client_run.deliver_the_rest(self.dirs)
                self.assertIsNone(client_run.standstill(self.dirs, self.known))
                deletions.deletions_file(self.dirs).unlink()

    def test_an_entry_whose_names_are_none_cannot_be_read(self):
        self.passes(self.gone)
        path = deletions.deletions_file(self.dirs)
        [held] = json.loads(files.patiently(path.read_text, "utf-8"))
        for names in ([5], [None], [[self.gone]], self.gone, {self.gone: 1}):
            with self.subTest(names):
                files.write_json(path, [{**held, "names": names}])
                with self.assertRaises(deletions.Unreadable):
                    deletions.covered(self.dirs)


class TheAnswer(support.Computer):
    """What the server answers to the request for a deletion."""

    STILL_THERE = ("A deletion is not finished on the server at http://192.0.2.10:8760: {} of what "
                   "this computer recorded from {} to {} {} still to be removed there. The server "
                   "goes on with {} by itself, and while the recorder runs, it asks the server "
                   "again until nothing is left.\n")

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch("jobos.autostart.runs", return_value=False))
        self.recording("v", FIRST, ended=LAST - 1)

    def deletes(self):
        return self.delete("--from", str(FIRST), "--to", str(LAST))

    def step(self):
        """A pass of the loop when the command has long ended. Returns what the log says."""
        self.clock.now += deletions.AT_WORK_SECONDS
        with self.assertLogs("jobos.client") as said:
            client_run.log.info("a pass")
            self.loop().step()
        return [record.getMessage() for record in said.records[1:]]

    def leaves(self, count):
        """Let the server have this many things left of what it was asked to delete."""
        self.server.counts["unfinished"] = count
        for answer in self.server.answers.values():
            answer["unfinished"] = count

    def test_what_is_left_there_is_asked_about_until_nothing_is(self):
        self.leaves(2)
        status, out, err = self.deletes()
        self.assertEqual((status, err), (1, (
            "jobos: the server has not removed everything of it yet: 2 things are left, and it "
            "goes on with them by itself.\n")))
        self.assertNotIn("The server had nothing of that time", out, "it had no recording of it")
        self.assertEqual((self.entry().here, self.entry().request, self.entry().answer["number"]),
                         (False, deletions.WAITING, 1))
        stretch = self.at(FIRST), self.at(LAST)
        self.assertIn(self.STILL_THERE.format("2 things", *stretch, "are", "them"),
                      self.command("status")[1])
        self.assertEqual(self.step(), [], "which is for `jobos client status` to say")
        self.leaves(1)
        self.step()
        self.assertIn(self.STILL_THERE.format("1 thing", *stretch, "is", "it"),
                      self.command("status")[1])
        self.leaves(0)
        self.assertEqual(self.step(), ["the server has carried out a deletion that had waited"])
        self.assertEqual(deletions.entries(self.dirs), [])
        self.assertEqual(len(self.server.asked), 4)
        self.assertEqual(len({json.dumps(body, sort_keys=True) for body in self.server.asked}), 1)
        self.assertEqual(self.server.stretches, [(FIRST, LAST)])

    def test_status_knows_where_a_stretch_to_the_present_ends_once_its_command_is_gone(self):
        """It ends when it was asked for, and what was recorded afterward is not left of it."""
        asked = NOW - 59
        self.deletion(FIRST, None, ago=59)
        files.remove(self.root / self.in_the_ring()[0])
        self.recording("v", asked + 1)
        waits = support.STILL_HERE.format(self.at(FIRST), "now")
        self.assertIn(waits, self.command("status")[1], "its command may be at work")
        self.clock.now += 1
        out = self.command("status")[1]
        self.assertIn(f"what this computer recorded from {self.at(FIRST)} to {self.at(asked)} is "
                      "still to be deleted there.", out)
        self.assertNotIn("still on this computer", out)
        self.assertIsNone(self.entry().last, "and it is not for status to write that down")

    def test_the_end_of_the_pairing_ends_the_asking_and_not_the_deletion(self):
        """The server has it, and goes on by itself. So nobody says that it did not delete."""
        def the_computer_leaves():
            self.assertEqual(self.command("leave"), (
                0, "This computer no longer records for Acme Ltd.\n", ""))
            self.assertEqual(self.server.asked[-1], self.server.asked[0], "and asks once more")

        def the_owner_ends_it():
            self.server.ended = "revoked"
            self.step()

        def another_begins():
            pairing.save(self.dirs, dataclasses.replace(self.known, client="c_another"))
            self.step()

        self.leaves(2)
        for ends in (the_computer_leaves, the_owner_ends_it, another_begins):
            with self.subTest(ends.__name__):
                self.server.ended = None
                pairing.save(self.dirs, self.known)
                self.recording("v", FIRST, ended=LAST - 1)
                self.deletes()
                self.assertEqual(self.entry().request, deletions.WAITING)
                ends()
                self.assertEqual(deletions.entries(self.dirs), [])

    def test_leaving_does_not_count_it_among_those_that_the_server_did_not_take(self):
        self.leaves(2)
        self.deletes()
        self.assertEqual(leaving.leave(self.dirs).deletions, [])

    def test_a_server_that_knows_it_no_longer_and_refuses_has_not_deleted_it(self):
        """Its records are those of an earlier day, for one, and so are its recordings."""
        self.leaves(2)
        self.deletes()
        self.server.refuses = 403, "too_old", "this stretch begins too early."
        self.assertEqual(self.step(), ["the server refuses a deletion for good (too_old)"])
        self.assertEqual((self.entry().request, self.entry().reason), (deletions.CLOSED, "too_old"))

    def test_an_answer_that_is_none_leaves_the_request_waiting(self):
        whole = {"number": 7, "recordings": 0, "bytes": 0, "meetings": 0, "notes": 0,
                 "unfinished": 0, "removed": None}
        span = {"from": FIRST, "to": LAST}
        others = [{}, {"ok": True}, {**whole, "removed": 5}, {**whole, "removed": []},
                  {**whole, "removed": {}}, {**whole, "removed": {**span, "to": None}},
                  {**whole, "removed": {**span, "from": "10:20"}}]
        others += [{name: value for name, value in whole.items() if name != left}
                   for left in whole]
        others += [{**whole, name: value} for name in whole if name != "removed"
                   for value in (None, -1, 1.5, "1", True)]
        api = Api(self.known.server, self.known.token)
        self.addCleanup(api.close)
        entry = self.deletion(FIRST, LAST)
        for answer in others:
            with self.subTest(answer), self.assertRaisesRegex(
                    Unreachable, "^http://192.0.2.10:8760 did not answer as a JobOS server$"), \
                    mock.patch.object(self.server, "delete", lambda body: (200, answer)):
                deletions.ask(self.dirs, entry, api)
        self.assertEqual(self.entry(), entry)
        for answer in (whole, {**whole, "removed": span}, {**whole, "more": "of a newer JobOS"}):
            with self.subTest(answer), \
                    mock.patch.object(self.server, "delete", lambda body: (200, answer)):
                done = deletions.ask(self.dirs, entry, api)
                self.assertEqual((done.request, done.answer), (deletions.DONE, answer))

    def test_the_command_says_so_and_the_loop_asks_again(self):
        with mock.patch.object(self.server, "delete", lambda body: (200, {})):
            status, out, err = self.deletes()
            self.assertEqual(self.step(), [])
        self.assertEqual((status, err), (1, (
            "jobos: http://192.0.2.10:8760 did not answer as a JobOS server. The server still has "
            "its recordings of that time. While the recorder runs, it asks the server again by "
            "itself; `jobos client status` says as long as the deletion waits.\n")))
        self.assertNotIn("The server had nothing", out)
        self.assertEqual((self.entry().request, self.entry().answer), (deletions.WAITING, None))
        self.step()
        self.assertEqual(self.server.stretches, [(FIRST, LAST)])
        self.assertEqual(deletions.entries(self.dirs), [])

    def test_a_stretch_is_none_for_good_only_by_a_clock_that_was_read(self):
        """The server says `bad_stretch` also of one that ends in the future by its clock."""
        self.server.refuses = 400, "bad_stretch", "this stretch ends in the future."
        entry, answer = self.deletion(FIRST, LAST), self.server.answer
        api = Api(self.known.server, self.known.token)
        self.addCleanup(api.close)
        for says, waits in (
                ((500, {"error": "internal", "message": "it failed"}), True),
                ((200, {"ok": True}), True), ((200, {"time": None}), True),
                ((200, {"time": "noon"}), True), ((200, {"time": LAST - 1}), True),
                ((200, {"time": LAST}), False), ((200, {"time": LAST + 0.5}), False)):
            def answers(method, path, body, headers):
                return says if path == "/v1/status" else answer(method, path, body, headers)

            with self.subTest(says), mock.patch.object(self.server, "answer", answers):
                if waits:
                    with self.assertRaises(client_run.Refused):
                        deletions.ask(self.dirs, entry, api)
                    self.assertEqual(self.entry(), entry)
                else:
                    closed = deletions.ask(self.dirs, entry, api)
                    self.assertEqual((closed.request, closed.reason),
                                     (deletions.CLOSED, "bad_stretch"))


class AFullDisk(support.Computer):
    def test_nothing_is_deleted_that_cannot_be_written_down_and_the_command_says_why(self):
        """The status of a recorder that waits for room sends the person here."""
        gone = self.recording("v", FIRST)
        with mock.patch.object(os, "fsync", side_effect=OSError(errno.ENOSPC, "No space left")):
            status, _out, err = self.delete("--from", str(FIRST), "--to", str(LAST))
        self.assertEqual((status, err), (1, (
            f"jobos: {deletions.deletions_file(self.dirs)} cannot be used: No space left\n")))
        self.assertEqual((self.in_the_ring(), self.server.requests, deletions.entries(self.dirs)),
                         ([gone], [], []))


class CtrlC(support.Computer):
    """The person ends the command, and it says what is so by then."""

    ENDED = "jobos: the command was ended before it was done. "
    WRITTEN = (1, ENDED + "The deletion is written down: nothing of that time is sent, and the "
                          "recorder goes on with it by itself.\n")
    NOTHING = 1, ENDED + "Nothing was written down or removed. Run the command again.\n"
    COMPLETE = 1, ENDED + "The deletion itself is complete.\n"

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch("jobos.autostart.runs", return_value=False))
        self.gone, self.newest = self.recording("v", FIRST), self.recording("v", T0 + 900)
        self.earlier = self.deletion(T0, T0 + 1, here=False)

    def deletes(self):
        """The status of the command and its last words, with the ids of the deletions that are
        written down beside the one that was before it."""
        status, _out, err = self.delete("--from", str(FIRST), "--to", str(LAST))
        return (status, err), len(deletions.entries(self.dirs)) - 1

    def ctrl_c(self, *_arguments):
        raise KeyboardInterrupt

    def test_before_the_deletion_is_written_down(self):
        with mock.patch.object(files, "write_json", self.ctrl_c):
            self.assertEqual(self.deletes(), (self.NOTHING, 0))
        self.assertEqual((self.in_the_ring(), self.server.requests), ([self.gone, self.newest], []))

    def test_right_after_it(self):
        write = files.write_json

        def writes(path, value):
            write(path, value)
            raise KeyboardInterrupt

        with mock.patch.object(files, "write_json", writes):
            self.assertEqual(self.deletes(), (self.WRITTEN, 1))
        self.assertEqual(self.in_the_ring(), [self.gone, self.newest])

    def test_while_the_recordings_are_removed_and_while_the_server_is_asked(self):
        for name, place in (("remove", files), ("delete", Api)):
            with self.subTest(name), mock.patch.object(place, name, self.ctrl_c):
                self.recording("v", FIRST)
                self.assertEqual(self.deletes()[0], self.WRITTEN)
                self.assertEqual(self.gone in self.in_the_ring(), place is files)

    def test_when_the_loop_has_finished_it_meanwhile(self):
        """The server is slow for the command, which the loop has taken for one that is gone."""
        def asked(path):
            self.server.sees = lambda path: None
            self.clock.now += deletions.AT_WORK_SECONDS
            with self.assertLogs("jobos.client"):
                self.loop().step()
            raise KeyboardInterrupt

        self.server.sees = asked
        self.assertEqual(self.deletes(), (self.COMPLETE, -1), "with the one from before")
        self.assertEqual(self.in_the_ring(), [self.newest])


if __name__ == "__main__":
    unittest.main()
