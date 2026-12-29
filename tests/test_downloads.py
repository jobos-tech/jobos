"""The downloads of a server (`jobos.server.downloads`): what is asked for, what is refused, how
much room they take, and how one is taken back.

Where a file is not looked into, the recordings are rows of the records without one, and a stand-in
says where their picture can be cut.
"""

import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos import files, ring
from jobos.server import archive, building, changes, downloads, run
from jobos.server import store as store_module
from jobos.server.building import BuildError
from jobos.server.downloads import Downloads
from jobos.server.refused import Refused
from jobos.server.store import Store
from tests import test_server_run
from tests.test_page_changes import PageCase
from tests.test_server_arrivals import SCHEMA_2
from tests.test_server_store import SCHEMA_1
from tests.test_server_tasks_api import OWNER
from tests.test_server_timeline import T0, TimelineCase

P = ring.PERIOD
GB = archive.GIGABYTE
MB = 1_000_000

ROOT = Path(__file__).resolve().parents[1]

REQUEST = "0123456789abcdef" * 2


class Case(TimelineCase):
    """A laptop, whose recordings a test makes. Its times are counted from `T0`."""

    def setUp(self):
        super().setUp()
        self.downloads = Downloads(self.store, self.archive)
        self.looked = []
        self.uncut = {}     # what is raised for a recording, by its start
        self.enterContext(mock.patch.object(building, "cut", self.cut))

    def cut(self, archive, job, picture, first, ffmpeg):
        """In the place of `building.cut`: every picture can be cut 2.7 seconds before the
        stretch."""
        self.looked.append((job, picture["start"] - T0, first - T0, ffmpeg))
        if picture["start"] - T0 in self.uncut:
            raise self.uncut[picture["start"] - T0]
        return max(picture["start"], first - 2.7)

    def file(self, start, ended=None, track=ring.VIDEO, client=None, size=100):
        """A recording that begins at `start`, and ended at `ended` where the computer said so."""
        return self.index(client or self.one, track, T0 + start, size,
                          None if ended is None else T0 + ended)

    def paired(self, name="laptop", job="acme"):
        return self.store.pair(self.store.invite(job), name, "linux")[0]

    def plan(self, first, last, *clients, **more):
        return self.downloads.plan("acme", T0 + first, T0 + last,
                                   [one.id for one in clients] or None, **more)

    def ask(self, first=0, last=60, *clients, way="page", request=None, job="acme"):
        """Ask for a download, which is new. Its entry."""
        made, new = self.downloads.ask(job, T0 + first, T0 + last,
                                       [one.id for one in clients] or None, way, request)
        self.assertTrue(new)
        return made

    def refused(self, status, code, work, *given, **named):
        with self.assertRaises(Refused) as caught:
            work(*given, **named)
        self.assertEqual((caught.exception.status, caught.exception.code), (status, code))
        return caught.exception

    def gaps(self, plan):
        return [(gap["from"] - T0, gap["to"] - T0, gap["why"]) for gap in plan["gaps"]]

    def of_it(self, number):
        """The recordings of which the records say that a download is made from them."""
        return sorted(tuple(row) for row in self.store._all(
            "SELECT client, name FROM download_recordings WHERE download = ?", (number,)))

    def states(self, job="acme"):
        return [(row["number"], row["state"]) for row in self.store._all(
            "SELECT number, state FROM downloads WHERE job = ? ORDER BY number", (job,))]

    def becomes(self, number, state, size=0):
        """Have a download in a state to which only its build brings it."""
        with self.store.transaction() as db:
            db.execute("UPDATE downloads SET state = ?, bytes = ? WHERE number = ?",
                       (state, size, number))


class Plans(Case):
    def test_a_plan_says_what_a_file_would_hold_and_writes_nothing(self):
        for start in range(0, 4 * P, P):
            self.file(start, start + P, size=8 * MB)
        self.file(4 * P, 5 * P + 3, size=11_264_000)
        begins, ends = 60, 4 * P + 60
        plan = self.plan(begins, ends)
        size = 4 * (8 * MB + P * 12_000) + 11_264_000 + (P + 3) * 12_000
        self.assertEqual(size, 61_300_000)
        self.assertEqual(plan, {
            "from": T0 + begins, "to": T0 + ends, "clients": [self.one.id],
            "begins": T0 + begins - 2.7, "ends": T0 + ends, "pieces": 5, "size": 61_300_000,
            "reserves": 144_860_000, "gaps": []})
        self.assertEqual(self.looked, [("acme", 0, begins, "ffmpeg")])
        self.assertEqual((self.downloads.listed("acme"), self.downloads.taken()), ([], 0))
        self.assertEqual(self.store.changes.listed(), [])

    def test_it_ends_with_its_last_recording_where_that_ends_before_the_stretch(self):
        self.file(0, 100)
        self.assertEqual(self.plan(0, P)["ends"], T0 + 100)
        self.file(P)
        self.assertEqual(self.plan(0, 3 * P)["ends"], T0 + 2 * P, "nobody said when that ended")

    def test_a_moment_that_is_no_whole_second_has_three_places(self):
        self.file(0, P)
        with mock.patch.object(building, "cut", lambda *_: T0 + 1 / 3):
            self.assertEqual(self.plan(5, 60)["begins"], T0 + 0.333)

    def test_a_stretch_has_from_20_seconds_to_4_hours(self):
        self.file(0, P)
        for last in (20, 4 * 3600):
            self.assertEqual(self.plan(0, last)["to"], T0 + last)
        for last, sentence in (
                (19, "a file is 20 seconds long at the least, and this stretch has 19"),
                (4 * 3600 + 1, "a file holds 4 hours at the most, and this stretch is longer: "
                               "choose a shorter one")):
            self.assertEqual(str(self.refused(400, "bad_stretch", self.plan, 0, last)), sentence)

    def test_time_without_a_picture_is_said_before_and_a_stretch_without_any_is_refused(self):
        self.file(0, P - 1)
        self.file(P, 2 * P, ring.AUDIO)
        self.file(3 * P, 4 * P - 1)
        old = self.file(5 * P, 6 * P)
        self.store.mark_pruned(self.store.segment(self.one.id, old))
        self.file(6 * P, 7 * P)
        plan = self.plan(0, 7 * P)
        self.assertEqual(self.gaps(plan), [
            (P - 1, 2 * P, "sound"), (2 * P, 3 * P, "nothing"), (4 * P - 1, 5 * P, "nothing"),
            (5 * P, 6 * P, "not_kept")])
        self.assertEqual(plan["pieces"], 3)
        none = "no picture was recorded for acme in that stretch"
        gone = "the picture of that stretch is no longer kept, and a file needs one"
        for first, last, sentence in ((P, 2 * P, none), (2 * P, 3 * P, none), (5 * P, 6 * P, gone),
                                      (4 * P, 6 * P, gone), (20 * P, 21 * P, none)):
            with self.subTest(first=first // P):
                self.assertEqual(str(self.refused(404, "nothing_recorded", self.plan, first, last)),
                                 sentence)

    def test_a_stretch_that_a_person_deleted_is_no_longer_kept(self):
        self.file(0, P)
        with self.store.transaction() as db:
            db.execute("DELETE FROM segments")
            db.execute("INSERT INTO deletions (job, first, last, keep_notes, day_notes, asked_at, "
                       "state, removed, recordings, bytes, meetings, notes, statements, work, "
                       "replies) "
                       "VALUES ('acme', ?, ?, 0, '[]', 1.0, 'done', ?, 1, 100, 0, 0, 0, 0, 0)",
                       (T0, T0 + P, json.dumps({self.one.id: [T0, T0 + P]})))
        for clients in ((), (self.one,)):
            self.assertIn("no longer kept", str(self.refused(404, "nothing_recorded", self.plan, 0,
                                                             60, *clients)))

    def test_a_recording_that_holds_nothing_of_the_stretch_is_passed_over(self):
        """It had ended before its computer said so. The file begins in the next one then, and what
        lies before that is missing."""
        self.file(0)
        self.file(P, 2 * P)
        self.uncut = {0: BuildError("nothing", "nothing is left")}
        plan = self.plan(100, P + 60)
        self.assertEqual((plan["begins"] - T0, plan["pieces"], self.gaps(plan)),
                         (P, 1, [(100, P, "nothing")]))
        self.assertEqual([start for _, start, *_ in self.looked], [0, P])
        self.assertEqual(self.of_it(self.ask(100, P + 60)["number"]),
                         [(self.one.id, ring.segment_name(ring.VIDEO, T0 + P))])
        self.uncut[P] = BuildError("nothing", "nothing is left")
        self.refused(404, "nothing_recorded", self.plan, 100, P + 60)

    def test_a_picture_that_cannot_be_cut_near_is_refused_with_both_places(self):
        self.file(0, P)
        self.store.job_settings.change("acme", {"zone": "UTC"}, "command")
        for after, sentence in (
                (T0 + 72, "the picture can be cut at 10:15:41 and at 10:16:12, and not nearer to "
                          "10:16:00: ask from one of the two"),
                (None, "the picture can be cut at 10:15:41, and not nearer to 10:16:00: ask from "
                       "there")):
            self.uncut = {0: BuildError("no_cut", "not near", before=T0 + 41, after=after)}
            for work in (self.plan, self.ask):
                error = self.refused(409, "no_cut", work, 60, 200)
                self.assertEqual((str(error), error.more),
                                 (sentence, {"before": T0 + 41, "after": after}))

    def test_a_server_without_ffmpeg_and_a_look_that_takes_too_long_are_said(self):
        self.file(0, P)
        self.uncut = {0: BuildError("no_ffmpeg", "ffmpeg was not found on the server")}
        self.assertEqual(str(self.refused(503, "no_ffmpeg", self.plan, 0, 60)),
                         "ffmpeg was not found on the server; a download is made with it")
        self.uncut = {0: BuildError("timeout", "ffmpeg took too long over a part of it")}
        self.assertEqual(str(self.refused(504, "timeout", self.plan, 0, 60)),
                         "ffmpeg took too long over a part of it")

    def test_a_server_whose_limit_is_0_builds_none_and_still_lists_them(self):
        self.file(0, P)
        number = self.ask()["number"]
        self.downloads = Downloads(self.store, self.archive, limit_gb=0)
        for work in (self.plan, self.ask):
            self.assertEqual(str(self.refused(409, "downloads_off", work, 0, 60)),
                             "this server builds no downloads: downloads_gb in its server.json "
                             "is 0")
        self.assertEqual([one["number"] for one in self.downloads.listed("acme")], [number])
        self.assertEqual(self.downloads.cancel("acme", number, "page")["state"], "canceled")
        self.assertFalse(self.downloads.delete("acme", number, "page"))


class OfOneComputer(Case):
    def refusal(self, *given):
        error = self.refused(409, "several_clients", self.plan, *given)
        self.assertEqual(str(error), "more than one computer recorded then; name one")
        return error.more["clients"]

    def test_where_more_than_one_recorded_one_has_to_be_named(self):
        studio = self.paired("studio")
        self.file(0, P)
        self.file(0, P, client=studio)
        both = sorted([self.one.id, studio.id])
        self.assertEqual(self.refusal(0, 60), both)
        self.assertEqual(self.refusal(0, 60, studio, self.one), both, "two are named")
        self.assertEqual(self.plan(0, 60, studio)["clients"], [studio.id])
        # They are named in one order, whichever of them began first.
        for early in (self.one, studio):
            for client in (self.one, studio):
                self.file(20 * P + (client is not early), 21 * P, client=client)
            self.assertEqual(self.refusal(20 * P, 21 * P), both)
            with self.store.transaction() as db:
                db.execute("DELETE FROM segments WHERE start >= ?", (T0 + 20 * P,))
        # Then one alone recorded: before the other began, and after it had ended.
        self.file(-P, -1, client=studio)
        self.file(P, 2 * P)
        self.assertEqual(self.plan(-60, 0)["clients"], [studio.id])
        self.assertEqual(self.plan(P, P + 60)["clients"], [self.one.id])
        self.assertEqual(self.plan(P, P + 60, studio, self.one)["clients"], [self.one.id],
                         "the other one that is named recorded nothing then")

    def test_a_computer_that_was_paired_anew_is_one_and_is_named_by_all_its_pairings(self):
        self.store.leave(self.one.id)
        again = self.paired()
        self.file(0, P)
        self.file(P - ring.LATE_SECONDS, 2 * P, client=again)
        self.assertEqual(self.plan(0, 2 * P)["clients"], [self.one.id, again.id])
        self.assertEqual(self.plan(0, 60)["clients"], [self.one.id, again.id],
                         "the later one can still deliver what the first had left there")
        self.assertEqual(self.plan(0, 2 * P)["pieces"], 2)
        plan = self.plan(0, 2 * P, again)
        self.assertEqual((plan["clients"], self.gaps(plan)),
                         ([again.id], [(0, P - ring.LATE_SECONDS, "nothing")]))

    def test_two_pairings_of_one_name_that_recorded_at_once_are_two_computers(self):
        self.store.leave(self.one.id)
        again = self.paired()
        self.file(0, P)
        self.file(100, 2 * P, client=again)
        self.assertEqual(self.refusal(0, 60 + P), sorted([self.one.id, again.id]))
        self.assertEqual(self.plan(0, 60 + P, again)["clients"], [again.id])

    def test_each_name_in_the_refusal_finds_recordings_when_it_is_given_back(self):
        """The pairing that stands for a computer can have begun after the stretch."""
        self.store.leave(self.one.id)
        self.paired()
        studio = self.paired("studio")
        self.file(0, P)
        self.file(0, P, client=studio)
        self.assertEqual(self.refusal(0, 60), sorted([self.one.id, studio.id]))

    def test_a_pairing_that_the_job_has_not_is_passed_over_and_alone_has_nothing(self):
        self.store.add_job("globex")
        other = self.paired("laptop", "globex")
        self.file(0, P)
        self.assertEqual(self.plan(0, 60, other, self.one)["clients"], [self.one.id])
        self.refused(404, "nothing_recorded", self.plan, 0, 60, other)


RACE = """
import sys
sys.path.insert(0, sys.argv[1])
from jobos.server import building
from jobos.server.archive import Archive
from jobos.server.downloads import Downloads
from jobos.server.refused import Refused
from jobos.server.store import Store

def cut(archive, job, picture, first, ffmpeg):
    print("looked", flush=True)
    sys.stdin.readline()
    return first

building.cut = cut
store = Store(sys.argv[2] + "/server.db")
try:
    Downloads(store, Archive(sys.argv[2]), limit_gb=1).ask(
        "acme", int(sys.argv[3]), int(sys.argv[3]) + 60, None, "command", sys.argv[4] or None)
    print("asked", flush=True)
except Refused as refused:
    print(refused.code, flush=True)
"""
"""Another process that asks for a download. It waits between its look into the recording and the
writing, until it is given a line."""


class Asking(Case):
    def test_it_waits_with_its_recordings_and_leaves_a_line(self):
        names = [self.file(0, P), self.file(P, 2 * P), self.file(5, P, ring.AUDIO),
                 self.file(P + 5, 2 * P, ring.AUDIO)]
        self.file(2 * P, 3 * P)
        self.file(2 * P + 60, 3 * P, ring.AUDIO)
        self.store.clock = lambda: 1234.5
        made = self.ask(0, P + 60, way="command")
        plan = self.plan(0, P + 60)
        self.assertEqual(made, {
            "number": 1, "clients": [self.one.id], "first": T0, "last": T0 + P + 60,
            "state": "waiting", "bytes": plan["reserves"], "count": 2, "done": 0, "files": None,
            "pieces": None, "asked_at": 1234.5, "ended_at": None, "reason": None})
        self.assertEqual(self.downloads.listed("acme"), [made])
        self.assertEqual(self.downloads.taken(), plan["reserves"])
        self.assertEqual(self.of_it(1), sorted((self.one.id, name) for name in names))
        [line] = self.store.changes.listed()
        self.assertEqual(line, {"number": 1, "at": 1234.5, "way": "command", "job": "acme",
                                "what": "download_asked", "name": "1"})

    def test_the_same_request_twice_is_one_download_and_two_are_two(self):
        self.file(0, P)
        made = self.ask(request=REQUEST)
        self.assertEqual(self.downloads.ask("acme", T0 + 100, T0 + 200, None, "page", REQUEST),
                         (made, False), "whatever stretch is named now")
        self.assertEqual(len(self.looked), 1, "nothing is looked for again")
        self.assertEqual(self.ask(request=REQUEST[::-1])["number"], 2)
        self.assertEqual([self.ask(way="command")["number"] for _ in range(2)], [3, 4],
                         "a command has no identifier")
        self.store.add_job("globex")
        self.file(0, P, client=self.paired("desk", "globex"))
        self.assertEqual(self.ask(job="globex", request=REQUEST)["number"], 5)
        self.assertEqual(len(self.store.changes.listed()), 5)
        self.assertEqual([one["number"] for one in self.downloads.listed("acme")], [4, 3, 2, 1])

    def test_a_request_that_comes_again_while_the_first_one_is_looked_at_is_one_download(self):
        self.file(0, P)
        inner = []

        def cut(*_):
            if not inner:
                inner.append(None)
                inner.append(self.ask(request=REQUEST))
            return T0

        with mock.patch.object(building, "cut", cut):
            made, new = self.downloads.ask("acme", T0, T0 + 60, None, "page", REQUEST)
        self.assertEqual((made, new), (inner[1], False))
        self.assertEqual(self.states(), [(1, "waiting")])

    def raced(self, *requests):
        """What two processes are told that ask at the same moment."""
        asking = [subprocess.Popen(
            [sys.executable, "-c", RACE, str(ROOT), str(self.root), str(T0), request],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) for request in requests]
        for one in asking:
            self.addCleanup(one.wait)
            self.addCleanup(one.stdin.close)
            self.addCleanup(one.stdout.close)
        for one in asking:
            self.assertEqual(one.stdout.readline(), "looked\n")
        for one in asking:
            one.stdin.write("\n")
            one.stdin.flush()
        return sorted(one.stdout.readline().strip() for one in asking)

    def test_two_that_each_fit_and_do_not_fit_together_are_not_both_taken(self):
        """Asked for by two processes, each of which has looked at its recordings before the other
        writes anything."""
        self.file(0, P, size=300 * MB)
        self.assertEqual(self.raced("", ""), ["asked", "downloads_full"])
        self.assertEqual(self.states(), [(1, "waiting")])

    def test_one_request_that_reaches_two_processes_is_one_download(self):
        self.file(0, P)
        self.assertEqual(self.raced(REQUEST, REQUEST), ["asked", "asked"])
        self.assertEqual(self.states(), [(1, "waiting")])


class Room(Case):
    def test_all_downloads_take_no_more_than_the_limit_together(self):
        self.store.add_job("globex")
        self.file(0, P, client=self.paired("desk", "globex"), size=2100 * MB)
        self.file(0, P, size=2100 * MB)
        self.assertEqual(self.ask(job="globex")["bytes"], 4_637_920_000)
        self.assertEqual(self.ask()["bytes"], 4_637_920_000)
        self.assertEqual(self.downloads.taken(), 9_275_840_000)
        for work in (self.plan, self.ask):
            self.assertEqual(
                str(self.refused(409, "downloads_full", work, 0, 60)),
                "the downloads take 9.3 GB of the 10 GB that they may take, and this one needs up "
                "to 4.6 GB while it is built: delete one first")
        self.assertEqual(self.states(), [(2, "waiting")])
        self.downloads.limit = 3 * 4_637_920_000
        self.assertEqual(self.ask()["number"], 3, "up to the last byte of it")

    def test_one_that_can_never_fit_is_told_so(self):
        self.file(0, P, size=5000 * MB)
        self.assertEqual(str(self.refused(409, "downloads_full", self.plan, 0, 60)),
                         "this file needs up to 11.0 GB while it is built, and the downloads may "
                         "take 10 GB together: choose a shorter stretch")

    def test_the_room_for_recordings_stays_free(self):
        self.file(0, P, size=100 * MB)
        needs = self.plan(0, 60)["reserves"]
        self.archive.reserve = 5 * GB
        for free, taken in ((5 * GB + needs, True), (5 * GB + needs - 1, False)):
            with mock.patch.object(archive, "free_room", return_value=free):
                if taken:
                    self.plan(0, 60)
                    continue
                for work in (self.plan, self.ask):
                    self.assertEqual(str(self.refused(507, "no_room", work, 0, 60)),
                                     "this file needs up to 237.9 MB on the server's disk while it "
                                     "is built, and 5 GB stay free there for recordings")
        self.archive.reserve = 0
        with mock.patch.object(archive, "free_room", return_value=needs - 1):
            self.assertEqual(str(self.refused(507, "no_room", self.ask, 0, 60)),
                             "this file needs up to 237.9 MB on the server's disk while it is "
                             "built, and that much is not free there")
        self.assertEqual(self.states(), [])

    def test_the_setting_counts_gigabytes_and_its_example_is_what_a_server_does_without_it(self):
        self.assertEqual(self.downloads.limit, 10 * GB)
        self.assertEqual(Downloads(self.store, self.archive, limit_gb=3).limit, 3 * GB)
        self.assertEqual(json.loads(run.KINDS["downloads_gb"][1]), downloads.LIMIT_GB)


class TakenBack(Case):
    def setUp(self):
        super().setUp()
        self.file(0, P)
        self.store.clock = lambda: 1000.0

    def lines(self):
        return [(line["way"], line["what"], line["name"]) for line in self.store.changes.listed()]

    def built(self, number, *files, size=0):
        """Have a download ready, with these files of three bytes."""
        self.becomes(number, "ready", size)
        where = self.root / "jobs" / "acme" / "downloads"
        where.mkdir(parents=True, exist_ok=True)
        for name in files:
            (where / name).write_bytes(b"abc")
        return where

    def test_one_that_waits_or_is_being_built_is_canceled_and_gives_its_room_back(self):
        for number, state in enumerate(("waiting", "running"), 1):
            self.ask()
            if state == "running":
                self.becomes(number, state, 500)
            self.store.clock = lambda: 2000.0
            found = self.downloads.cancel("acme", number, "page")
            self.assertEqual((found["state"], found["bytes"], found["ended_at"]),
                             ("canceled", 0, 2000.0))
            self.assertEqual(self.lines()[0], ("page", "download_canceled", str(number)))
            self.store.clock = lambda: 3000.0
            self.assertEqual(self.downloads.cancel("acme", number, "command"), found,
                             "a second time it stays as it is")
            self.assertEqual(self.lines()[0][0], "page", "and no line is written")
            self.assertEqual(self.downloads.taken(), 0)

    def test_what_has_ended_is_not_canceled_and_what_has_not_is_not_deleted(self):
        number = self.ask()["number"]
        for state, work, sentence in (
                ("ready", self.downloads.cancel, "download 1 is finished: delete it"),
                ("failed", self.downloads.cancel, "download 1 has failed: delete it"),
                ("waiting", self.downloads.delete, "download 1 waits: cancel it first"),
                ("running", self.downloads.delete, "download 1 is being built: cancel it first")):
            self.becomes(number, state, 7)
            self.assertEqual(str(self.refused(409, "not_so", work, "acme", number, "page")),
                             sentence)
            self.assertEqual((self.states(), self.downloads.taken()), ([(1, state)], 7))
        self.assertEqual(len(self.lines()), 1, "only the asking left one")

    def test_a_number_that_the_job_has_not_is_refused(self):
        self.store.add_job("globex")
        self.ask()
        for job, number in (("acme", 2), ("globex", 1)):
            for work in (self.downloads.cancel, self.downloads.delete):
                self.assertEqual(str(self.refused(404, "no_download", work, job, number, "page")),
                                 f"{job} has no download {number}")
        self.assertEqual(self.states(), [(1, "waiting")])

    def test_deleting_one_removes_its_files_and_its_row_and_nothing_of_another(self):
        for _ in range(11):
            self.ask()
        where = self.built(1, "1-1.mp4", "1-2.mp4", "11-1.mp4", "1-1.mp4.txt", "21-1.mp4")
        self.assertFalse(self.downloads.delete("acme", 1, "page"))
        self.assertEqual(sorted(path.name for path in where.iterdir()),
                         ["1-1.mp4.txt", "11-1.mp4", "21-1.mp4"])
        self.assertEqual([number for number, _ in self.states()], list(range(2, 12)))
        self.assertEqual((self.of_it(1), len(self.of_it(11))), ([], 1))
        self.assertEqual(self.lines()[0], ("page", "download_deleted", "1"))
        self.refused(404, "no_download", self.downloads.delete, "acme", 1, "page")
        self.assertEqual(self.ask()["number"], 12, "a number never comes twice")

    def test_one_that_failed_or_was_canceled_is_deleted_too(self):
        for state in ("failed", "canceled"):
            number = self.ask()["number"]
            self.becomes(number, state)
            self.assertFalse(self.downloads.delete("acme", number, "page"))
            self.assertEqual(self.states(), [])

    def test_a_file_that_is_open_elsewhere_is_removed_later_and_its_bytes_count_until_then(self):
        self.ask()
        where = self.built(1, "1-1.mp4", "1-2.mp4", size=6)
        real = files.remove

        def refuses(path):
            if Path(path).name == "1-1.mp4":
                raise PermissionError(13, "Permission denied", str(path))
            return real(path)

        with mock.patch.object(files, "remove", refuses), \
                self.assertLogs("jobos.server", "WARNING") as logs:
            self.assertTrue(self.downloads.delete("acme", 1, "page"))
            self.assertTrue(self.downloads.delete("acme", 1, "page"), "asked for again")
        self.assertEqual([path.name for path in where.iterdir()], ["1-1.mp4"])
        self.assertEqual({record.getMessage() for record in logs.records},
                         {"a file of the download 1 stays for now: it could not be removed "
                          "(Permission denied)"}, "no line has a path")
        self.assertEqual((self.states(), self.downloads.taken()), ([(1, "removing")], 6))
        self.assertEqual(self.downloads.listed("acme"), [], "the person has deleted it")
        self.refused(404, "no_download", self.downloads.cancel, "acme", 1, "page")
        self.assertEqual(len(self.lines()), 2, "one line for one deletion")
        self.assertFalse(self.downloads.delete("acme", 1, "page"))
        self.assertEqual((self.states(), self.downloads.taken()), ([], 0))
        self.assertEqual(list(where.iterdir()), [])


DOWNLOADS = "/v1/owner/jobs/acme/downloads"

DRY = {"from": T0, "to": T0 + 60, "dry": True}


class Requests(PageCase):
    """The four requests, of a program with the owner token and of a browser that is signed in."""

    def setUp(self):
        super().setUp()
        self.downloads = Downloads(self.store, self.service.archive)
        self.service.downloads = self.downloads
        self.enterContext(mock.patch.object(building, "cut",
                                            lambda archive, job, picture, first, ffmpeg: first - 3))
        name = ring.segment_name(ring.VIDEO, T0)
        self.store.record_segment(self.laptop.id, "acme", name, "v", T0, 1000, "0" * 64, T0 + P)
        self.asks = {"request": REQUEST, "from": T0, "to": T0 + 60, "clients": [self.laptop.id]}
        self.by = {"page": {"token": self.key, "headers": self.own}, "program": {"token": OWNER}}

    def rows(self):
        return self.store._one("SELECT COUNT(*) FROM downloads")[0]

    def test_a_download_is_asked_for_listed_canceled_and_deleted(self):
        for number, (way, by) in enumerate(self.by.items(), 1):
            with self.subTest(way=way):
                request = f"{number:032x}"
                status, answer = self.ask("POST", DOWNLOADS, {**self.asks, "request": request},
                                          **by)
                self.assertEqual((status, list(answer)), (201, ["download"]))
                made = answer["download"]
                self.assertEqual(sorted(made), sorted((
                    "number", "clients", "first", "last", "state", "bytes", "count", "done",
                    "files", "pieces", "asked_at", "ended_at", "reason")))
                self.assertEqual((made["number"], made["state"], made["clients"]),
                                 (number, "waiting", [self.laptop.id]))
                self.assertEqual(self.ask("POST", DOWNLOADS, {**self.asks, "request": request},
                                          **by), (200, answer), "the first answer was lost")
                self.assertEqual(self.ask("GET", DOWNLOADS, **by), (200, {
                    "downloads": [made], "taken": made["bytes"], "most": 10 * GB}))
                status, answer = self.ask("POST", f"{DOWNLOADS}/{number}/cancel", {}, **by)
                self.assertEqual((status, list(answer), answer["download"]["state"]),
                                 (200, ["download"], "canceled"))
                self.assertEqual(self.ask("POST", f"{DOWNLOADS}/{number}/delete", {}, **by),
                                 (200, {"deleted": number, "left": False}))
                self.assertEqual(self.ask("GET", DOWNLOADS, **by),
                                 (200, {"downloads": [], "taken": 0, "most": 10 * GB}))
                self.assertEqual([(line["way"], line["what"], line["name"])
                                  for line in self.store.changes.listed("acme", 3)],
                                 [(way, f"download_{what}", str(number))
                                  for what in ("deleted", "canceled", "asked")])

    def test_dry_says_what_it_would_hold_and_writes_nothing(self):
        for by in self.by.values():
            status, answer = self.ask("POST", DOWNLOADS, DRY, **by)
            self.assertEqual((status, list(answer)), (200, ["plan"]))
            self.assertEqual(sorted(answer["plan"]), sorted((
                "from", "to", "clients", "begins", "ends", "pieces", "size", "reserves", "gaps")))
            self.assertEqual((answer["plan"]["clients"], answer["plan"]["begins"]),
                             ([self.laptop.id], T0 - 3), "one computer alone recorded then")
            self.assertEqual(self.ask("POST", DOWNLOADS, {**self.asks, "dry": True}, **by),
                             (200, answer), "an identifier changes nothing of that")
        self.assertEqual(self.rows(), 0)

    def test_a_file_that_stays_is_said(self):
        with mock.patch.object(self.downloads, "removed", return_value=False):
            self.ask("POST", DOWNLOADS, self.asks, token=OWNER)
            self.ask("POST", f"{DOWNLOADS}/1/cancel", {}, token=OWNER)
            self.assertEqual(self.ask("POST", f"{DOWNLOADS}/1/delete", {}, token=OWNER),
                             (200, {"deleted": 1, "left": True}))

    def test_a_refusal_has_its_status_its_word_its_sentence_and_what_it_carries(self):
        with mock.patch.object(building, "cut", side_effect=BuildError(
                "no_cut", "not near", before=T0 - 20, after=None)):
            status, answer = self.ask("POST", DOWNLOADS, self.asks, token=OWNER)
        self.assertEqual((status, sorted(answer)), (409, ["after", "before", "error", "message"]))
        self.assertEqual((answer["error"], answer["before"], answer["after"]),
                         ("no_cut", T0 - 20, None))
        for number, what in ((7, "cancel"), (7, "delete"), (10 ** 17, "cancel")):
            self.assertEqual(self.ask("POST", f"{DOWNLOADS}/{number}/{what}", {}, token=OWNER),
                             (404, {"error": "no_download",
                                    "message": f"acme has no download {number}"}))
        self.refused((404, "no_job"), "GET", "/v1/owner/jobs/nobody/downloads", token=OWNER)

    def test_what_is_not_well_formed_is_refused_and_writes_nothing(self):
        stretch = ("a stretch is from and to, each in whole seconds since 1970, and from is before "
                   "to")
        clients = ("clients is a list of identifiers of the job's clients, and is left out where "
                   "one computer alone recorded then")
        request = "request is 32 hexadecimal digits in lower case, new ones for each download"
        for word, sentence, bodies in (
                ("bad_stretch", stretch, (
                    {"from": None}, {"from": "1"}, {"from": T0 + 0.5}, {"from": True}, {"from": -1},
                    {"to": None}, {"to": T0}, {"to": 10 ** 12}, {"from": 10 ** 30})),
                ("bad_request", clients, ({"clients": None}, {"clients": []}, {"clients": "c_1"},
                                          {"clients": [1]})),
                ("bad_request", request, ({"request": None}, {"request": REQUEST.upper()},
                                          {"request": REQUEST[1:]}, {"request": REQUEST + "0"},
                                          {"request": 5}, {"dry": False, "request": "x"})),
                ("bad_request", "dry is true or false", ({"dry": 1}, {"dry": None})),
                ("bad_request", "this request takes from, to, clients, request, dry and not: "
                                "client, name", ({"name": "x", "client": "c_1"},))):
            for body in bodies:
                with self.subTest(body=body):
                    self.assertEqual(
                        self.ask("POST", DOWNLOADS, {**self.asks, **body}, token=OWNER),
                        (400, {"error": word, "message": sentence}))
        self.assertEqual(self.ask("POST", f"{DOWNLOADS}/1/cancel", {"why": "x"}, token=OWNER),
                         (400, {"error": "bad_request",
                                "message": "this request takes nothing and not: why"}))
        self.assertEqual(self.rows(), 0)

    def test_no_other_address_and_no_other_method_is_answered(self):
        for method, path in (("PUT", DOWNLOADS), ("GET", f"{DOWNLOADS}/1/cancel"),
                             ("POST", f"{DOWNLOADS}/1"), ("GET", f"{DOWNLOADS}/1"),
                             ("POST", f"{DOWNLOADS}/0/cancel"), ("POST", f"{DOWNLOADS}/x/cancel"),
                             ("POST", f"{DOWNLOADS}/{10 ** 18}/cancel"),
                             ("POST", f"{DOWNLOADS}/1/remove"), ("GET", f"{DOWNLOADS}/")):
            with self.subTest(method=method, path=path):
                self.refused((404, "not_found"), method, path, token=OWNER)

    def test_a_read_only_key_gets_no_plan_no_download_and_no_pass(self):
        """It reads the list."""
        self.ask("POST", DOWNLOADS, self.asks, token=OWNER)
        by = {"token": self.looking(), "headers": self.own}
        status, answer = self.ask("GET", DOWNLOADS, **by)
        self.assertEqual((status, [one["number"] for one in answer["downloads"]]), (200, [1]))
        for path, body in ((DOWNLOADS, DRY), (DOWNLOADS, {**self.asks, "request": "1" * 32}),
                           (f"{DOWNLOADS}/1/cancel", {}), (f"{DOWNLOADS}/1/delete", {}),
                           (f"{DOWNLOADS}/1/pass", {"file": 1})):
            self.refused((403, "read_only"), "POST", path, body, **by)
        self.assertEqual([one["state"] for one in self.downloads.listed("acme")], ["waiting"])

    def test_the_page_sends_nothing_that_its_list_has_not(self):
        for path, body in ((DOWNLOADS, {**DRY, "name": "x"}), (f"{DOWNLOADS}/1/cancel", {"a": 1}),
                           (f"{DOWNLOADS}/1/delete", {"a": 1}),
                           (f"{DOWNLOADS}/1/pass", {"file": 1, "name": "x"})):
            self.refused((403, "page_sends"), "POST", path, body, **self.by["page"])


class Server(test_server_run.Case):
    def made(self, **settings):
        """The downloads of a server that starts beside these settings, and what they are given."""
        self.settings.write_text(json.dumps(settings), encoding="utf-8")
        made = []

        class Noted(Downloads):
            def __init__(self, *given, **named):
                super().__init__(*given, **named)
                made.append(self)

        with mock.patch.object(run.downloads, "Downloads", Noted):
            self.assertEqual(self.started(), 0)
        [one] = made
        return one

    def test_a_server_keeps_downloads_by_its_settings(self):
        one = self.made()
        self.assertEqual((one.limit, one.ffmpeg), (10 * GB, "ffmpeg"))
        self.assertEqual((one.archive.root, one.archive.reserve), (self.dirs.data, 5 * GB))
        one = self.made(downloads_gb=0, ffmpeg="/opt/ffmpeg", min_free_gb=1)
        self.assertEqual((one.limit, one.ffmpeg, one.archive.reserve), (0, "/opt/ffmpeg", GB))
        self.assertEqual(self.made(downloads_gb=3).limit, 3 * GB)


class Form(unittest.TestCase):
    """The step that brings the records of an earlier JobOS to those with downloads."""

    TABLES = ("downloads", "download_recordings", "deletions")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        # Found by what it brings: the step of another part can stand behind it.
        [self.step] = [number for number, statements in store_module._STEPS.items()
                       if any("ADD COLUMN downloads" in statement for statement in statements)]

    def raw(self, path):
        raw = sqlite3.connect(path, isolation_level=None)
        self.addCleanup(raw.close)
        return raw

    def of_form(self, number):
        """A file as a JobOS whose records had this number left it."""
        path = self.tmp / f"form-{number}.db"
        raw = self.raw(path)
        raw.executescript(SCHEMA_1 if number == 1 else SCHEMA_2)
        for step in range(3, number + 1):
            for statement in store_module._STEPS[step]:
                raw.execute(statement)
        raw.execute("UPDATE meta SET value = ? WHERE key = 'schema'", (str(number),))
        return path

    def layout(self, path):
        """The tables of `TABLES` in a file: their columns, what they refer to, and their
        indexes with the columns of each."""
        raw = self.raw(path)
        return {table: (raw.execute(f"PRAGMA table_info({table})").fetchall(),
                        sorted(raw.execute(f"PRAGMA foreign_key_list({table})").fetchall()),
                        sorted((name, unique,
                                raw.execute(f"PRAGMA index_info({name})").fetchall())
                               for _, name, unique, *_ in raw.execute(
                                   f"PRAGMA index_list({table})").fetchall()))
                for table in self.TABLES}

    def test_a_file_of_each_earlier_form_gets_the_tables_of_a_new_one(self):
        new = self.tmp / "new.db"
        Store(new).close()
        wanted = self.layout(new)
        self.assertIn(("downloads", "INTEGER", 1, "0"),
                      [column[1:5] for column in wanted["deletions"][0]])
        self.assertIn("downloads_by_recording",
                      [name for name, *_ in wanted["download_recordings"][2]])
        for number in range(1, store_module.SCHEMA):
            with self.subTest(form=number):
                path = self.of_form(number)
                Store(path).close()
                self.assertEqual(self.layout(path), wanted)

    def test_a_jobos_that_does_not_know_the_downloads_refuses_the_records(self):
        """It would delete a stretch and leave the files that were made of it."""
        path = self.tmp / "server.db"
        Store(path).close()
        with mock.patch.object(store_module, "SCHEMA", self.step - 1), \
                self.assertRaises(store_module.StoreError) as caught:
            Store(path)
        self.assertEqual(caught.exception.code, "schema")

    def test_a_deletion_from_before_took_no_download(self):
        path = self.of_form(self.step - 1)
        raw = self.raw(path)
        raw.execute("INSERT INTO jobs VALUES ('acme', 'Acme Ltd', 100.0)")
        raw.execute("INSERT INTO deletions (job, first, last, keep_notes, day_notes, asked_at, "
                    "state, removed, recordings, bytes, meetings, notes) VALUES "
                    "('acme', 1, 2, 0, '[]', 1.0, 'done', '{}', 0, 0, 0, 0)")
        store = Store(path)
        self.addCleanup(store.close)
        self.assertEqual([made["downloads"] for made in store.deletions("acme")], [0])


class Words(unittest.TestCase):
    def test_every_change_of_a_download_has_its_sentence(self):
        self.assertEqual({word: sentence.format(3) for word, sentence in changes.WHAT.items()
                          if word.startswith("download_")},
                         {"download_asked": "asked for the download 3",
                          "download_ready": "built the download 3",
                          "download_canceled": "canceled the download 3",
                          "download_deleted": "deleted the download 3"})


if __name__ == "__main__":
    unittest.main()
