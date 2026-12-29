"""How a server builds the downloads (`jobos.server.downloads`): one after the other, in the order
in which they were asked for, with nothing left of one that is not ready.

A stand-in makes the files where nothing else is said, so ffmpeg is needed by one class alone.
"""

import contextlib
import json
import os
import sqlite3
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos import files, own_files, paths, ring
from jobos.server import archive, building, downloads, play, run
from jobos.server.building import BuildError, Made
from jobos.server.downloads import Downloads
from tests import test_building, test_server_run
from tests.care_records_case import Doing
from tests.test_downloads import GB, ROOT, Case, P
from tests.test_server_timeline import T0

WAIT = 30
"""Seconds after which a test gives up what is due at once."""


def until(true, what="it did not happen"):
    """Wait for something that another thread does."""
    end = time.monotonic() + WAIT
    while not true():
        if time.monotonic() > end:
            raise AssertionError(what)
        time.sleep(0.01)


def dead():
    """The number of a process that has ended."""
    process = subprocess.Popen([sys.executable, "-c", ""])
    process.wait()
    return process.pid


class Built(Case):
    """Two recordings of a laptop, and a stand-in for `building.build`."""

    def setUp(self):
        super().setUp()
        self.stop = threading.Event()
        self.given = []                         # the pieces and the bound of each build
        self.at_once = 0
        self.meanwhile = lambda count: None     # what happens while a piece is made
        self.enterContext(mock.patch.object(building, "build", self.build_it))
        self.names = [self.file(0, P), self.file(P, 2 * P)]
        self.where = self.root / "jobs" / "acme" / "downloads"

    def build_it(self, kept, job, made_from, first, last, where, most, ffmpeg, gone, spare, done):
        """In the place of `building.build`: it asks and tells what that does, and makes a file of
        a thousand bytes."""
        self.at_once += 1
        self.assertEqual(self.at_once, 1, "two are built at once")
        try:
            self.assertEqual((kept, ffmpeg, list(where.iterdir())), (self.archive, "ffmpeg", []))
            self.given.append(([piece.picture["name"] for piece in made_from], most))
            places, at = [], 0.0
            for count, piece in enumerate(made_from, 1):
                if gone():
                    raise BuildError("gone", "nobody waits for the file any more")
                spare(building.size(piece.picture))
                (where / f"p{count - 1:04d}.mp4").write_bytes(b"piece")
                self.meanwhile(count)
                begins = max(piece.picture["start"], first - 2.7)
                places.append((at, begins))
                at += piece.picture["ended"] + 0.02 - begins
                done(count)
            if not places:
                raise BuildError("nothing", "nothing of that time is left to build it from")
            if gone():
                raise BuildError("gone", "nobody waits for the file any more")
            spare(1000)
            (where / "1.mp4").write_bytes(bytes(1000))
            return [Made(where / "1.mp4", places[0][1], min(last, piece.picture["ended"]), places)]
        finally:
            self.at_once -= 1

    def row(self, number):
        return dict(self.store._one("SELECT * FROM downloads WHERE number = ?", (number,)))

    def there(self):
        """What lies in the directory of the downloads."""
        return sorted(path.name for path in self.where.iterdir()) if self.where.is_dir() else []

    def build(self):
        return self.downloads.build(self.stop)

    def nothing_is_left(self, number, state, bytes=0):
        self.assertEqual(self.there(), [])
        row = self.row(number)
        self.assertEqual((row["state"], row["bytes"], row["mark"]), (state, bytes, None))


class One(Built):
    def test_what_is_ready_says_its_files_its_pieces_and_its_real_size(self):
        self.file(P + 100, 2 * P, ring.AUDIO)
        self.file(3 * P, 4 * P)
        self.ask(60, 4 * P - 60)
        seen = []

        def meanwhile(count):
            row = self.row(1)
            seen.append((row["state"], row["count"], row["done"], bool(row["mark"])))

        self.meanwhile = meanwhile
        self.store.clock = lambda: 5000.0
        with self.assertLogs("jobos.server", "INFO") as logs:
            self.assertTrue(self.build())
        self.assertEqual(seen, [("running", 3, done, True) for done in range(3)])
        [made] = self.downloads.listed("acme")
        begins = T0 + 57.3
        self.assertEqual(made["files"], [{"name": "1-1.mp4", "bytes": 1000, "begins": begins,
                                          "ends": T0 + 4 * P - 60, "gap": []}])
        self.assertEqual(made["pieces"], [
            {"file": 1, "second": 0.0, "moment": begins, "gap": []},
            {"file": 1, "second": P - 57.28, "moment": T0 + P, "gap": []},
            {"file": 1, "second": 2 * P - 57.26, "moment": T0 + 3 * P,
             "gap": [{"from": T0 + 2 * P, "to": T0 + 3 * P, "why": "nothing"}]}])
        self.assertEqual((made["state"], made["bytes"], made["count"], made["done"],
                          made["ended_at"], made["reason"]), ("ready", 1000, 3, 3, 5000.0, None))
        self.assertEqual((self.row(1)["mark"], self.there()), (None, ["1-1.mp4"]))
        self.assertEqual((self.where / "1-1.mp4").read_bytes(), bytes(1000))
        self.assertEqual({key: self.store.changes.listed("acme")[0][key]
                          for key in ("at", "way", "what", "name")},
                         {"at": 5000.0, "way": "server", "what": "download_ready", "name": "1"})
        self.assertEqual([record.getMessage() for record in logs.records],
                         ["the download 1 of acme is ready: 1000 bytes"])
        self.assertFalse(self.build(), "nothing waits any more")

    @unittest.skipUnless(os.name == "posix", "Windows has no modes")
    def test_its_directory_is_for_the_account_alone(self):
        self.ask()
        self.build()
        self.assertEqual(self.where.stat().st_mode & 0o777, 0o700)

    def test_each_file_has_its_own_line_and_the_pieces_say_which_is_theirs(self):
        self.ask(0, 2 * P)

        def two(kept, job, made_from, first, last, where, *_):
            for name, size in (("1.mp4", 10), ("2.mp4", 20)):
                (where / name).write_bytes(bytes(size))
            return [Made(where / "1.mp4", T0 + 1 / 3, T0 + 200.0415, [(0.0, T0 + 1 / 3)]),
                    Made(where / "2.mp4", T0 + P, T0 + 2 * P, [(0.0, T0 + P)])]

        with mock.patch.object(building, "build", two):
            self.build()
        [made] = self.downloads.listed("acme")
        self.assertEqual([(one["name"], one["bytes"], one["begins"], one["ends"])
                          for one in made["files"]],
                         [("1-1.mp4", 10, T0 + 0.333, T0 + 200.042),
                          ("1-2.mp4", 20, T0 + P, T0 + 2 * P)])
        self.assertEqual(made["pieces"][0]["moment"], T0 + 0.333)
        self.assertEqual([(one["file"], one["gap"]) for one in made["pieces"]],
                         [(1, []), (2, [{"from": T0 + 200, "to": T0 + P, "why": "nothing"}])])
        self.assertEqual((made["bytes"], self.there()), (30, ["1-1.mp4", "1-2.mp4"]))

    def test_a_beginning_that_nothing_was_made_of_is_missing_before_the_first_piece(self):
        self.ask(0, 2 * P)

        def second(kept, job, made_from, first, last, where, *_):
            (where / "1.mp4").write_bytes(b"x")
            return [Made(where / "1.mp4", T0 + P, T0 + 2 * P, [(0.0, T0 + P)])]

        with mock.patch.object(building, "build", second):
            self.build()
        [piece] = self.downloads.listed("acme")[0]["pieces"]
        self.assertEqual(piece["gap"], [{"from": T0, "to": T0 + P, "why": "nothing"}])

    def test_what_is_missing_behind_the_last_file_stands_with_it(self):
        """What lies between two files is told before the second one, and with neither of them."""
        self.file(3 * P, 4 * P, ring.AUDIO)
        self.ask(0, 5 * P)

        def two(kept, job, made_from, first, last, where, *_):
            for name in ("1.mp4", "2.mp4"):
                (where / name).write_bytes(b"x")
            return [Made(where / "1.mp4", T0, T0 + P, [(0.0, T0)]),
                    Made(where / "2.mp4", T0 + 2 * P, T0 + 2 * P + 200.4, [(0.0, T0 + 2 * P)])]

        with mock.patch.object(building, "build", two):
            self.build()
        [made] = self.downloads.listed("acme")
        self.assertEqual([one["gap"] for one in made["files"]], [[], [
            {"from": T0 + 2 * P + 200, "to": T0 + 3 * P, "why": "nothing"},
            {"from": T0 + 3 * P, "to": T0 + 4 * P, "why": "sound"},
            {"from": T0 + 4 * P, "to": T0 + 5 * P, "why": "nothing"}]])
        self.assertEqual([len(one["gap"]) for one in made["pieces"]], [0, 1])

    def test_nothing_is_missing_behind_what_an_earlier_piece_has_shown(self):
        """Two recordings lie beside each other, and the one that began first ended last."""
        self.ask(0, 2 * P)

        def beside(kept, job, made_from, first, last, where, *_):
            (where / "1.mp4").write_bytes(b"x")
            return [Made(where / "1.mp4", T0, T0 + P + 100, [(0.0, T0), (2 * P - 10, T0 + P)])]

        with mock.patch.object(building, "build", beside):
            self.build()
        self.assertEqual(self.downloads.listed("acme")[0]["files"][0]["gap"], [])

    def test_what_begins_after_a_recording_that_reaches_the_end_is_not_missing(self):
        """The later one is not made, and the file has every moment of the stretch."""
        self.ask(0, P + 5)

        def first_alone(kept, job, made_from, first, last, where, *_):
            self.assertEqual(len(made_from), 2)
            (where / "1.mp4").write_bytes(b"x")
            return [Made(where / "1.mp4", T0, T0 + P + 5, [(0.0, T0)])]

        with mock.patch.object(building, "build", first_alone):
            self.build()
        [made] = self.downloads.listed("acme")
        self.assertEqual((made["pieces"], made["files"][0]["gap"]),
                         ([{"file": 1, "second": 0.0, "moment": T0, "gap": []}], []))

    def test_its_recordings_are_looked_up_anew_when_its_build_begins(self):
        """One was deleted since it was asked for, and another one came."""
        self.ask(0, 3 * P)
        with self.store.transaction() as db:
            db.execute("DELETE FROM segments WHERE name = ?", (self.names[0],))
        late = [self.file(2 * P, 3 * P, size=5_000_000), self.file(2 * P, 3 * P, ring.AUDIO)]
        self.build()
        most = (100 + 5_000_000 + 2 * P * 12_000) * 22 // 10 + 10_000_000
        self.assertEqual(self.given, [([self.names[1], late[0]], most)])
        self.assertEqual(self.of_it(1), sorted((self.one.id, name)
                                               for name in (self.names[1], *late)))
        self.assertEqual(self.row(1)["count"], 2)

    def test_a_look_that_finds_nothing_waits_for_nobody_who_writes(self):
        with contextlib.closing(sqlite3.connect(self.store.path, isolation_level=None)) as other:
            other.execute("BEGIN IMMEDIATE")
            look = Doing(self.build)
            self.assertTrue(look.ended())
        self.assertEqual((look.answer, look.error), (False, None))

    def test_one_that_is_taken_back_right_after_the_look_is_not_built(self):
        self.ask()
        real = self.store._one

        def looked(*given):
            found = real(*given)
            self.becomes(1, "canceled")
            return found

        with mock.patch.object(self.store, "_one", looked):
            self.assertFalse(self.build())
        self.assertEqual((self.states(), self.given), ([(1, "canceled")], []))

    def test_the_room_is_held_for_what_it_needs_now(self):
        held = self.ask(0, 3 * P)["bytes"]
        self.file(2 * P, 3 * P, size=50_000_000)
        seen = []
        self.meanwhile = lambda count: seen.append(self.downloads.taken())
        self.build()
        self.assertGreater(seen[0], held + 100_000_000)
        self.assertEqual(seen[0], self.given[0][1])

    def test_an_end_of_the_server_in_the_middle_leaves_it_waiting(self):
        self.ask(0, 2 * P)
        held = self.row(1)["bytes"]
        self.meanwhile = lambda count: self.stop.set()
        self.assertTrue(self.build())
        self.nothing_is_left(1, "waiting", held)
        self.assertEqual((self.row(1)["done"], self.row(1)["reason"]), (0, None))
        self.stop.clear()
        self.meanwhile = lambda count: None
        self.build()
        self.assertEqual((self.row(1)["state"], self.there()), ("ready", ["1-1.mp4"]))


class Refusing(Built):
    """The builds that end without a file."""

    def failed(self, number, reason):
        self.nothing_is_left(number, "failed")
        self.assertEqual(self.row(number)["reason"], reason)
        self.assertIsNotNone(self.row(number)["ended_at"])

    def test_a_reservation_goes_at_every_end_but_the_good_one(self):
        self.ask()
        self.ask()
        self.meanwhile = lambda count: self.downloads.cancel("acme", 1, "page")
        self.build()
        self.nothing_is_left(1, "canceled")
        with mock.patch.object(building, "build", side_effect=BuildError("timeout", "too long")):
            self.build()
        self.failed(2, "too long")
        self.assertEqual(self.downloads.taken(), 0)

    def test_the_reason_is_the_sentence_of_what_ended_it(self):
        for error, reason, lines in (
                (BuildError("no_ffmpeg", "ffmpeg was not found on the server"),
                 "ffmpeg was not found on the server", 1),
                (BuildError("too_large", "the file grew larger than it can be"),
                 "the file grew larger than it can be", 1),
                (OSError(28, "No space left on device", str(self.root / "secret")),
                 "the server could not build it: its log says more", 2),
                (KeyError("a fault"), "the server could not build it: its log says more", 2)):
            with self.subTest(reason=reason), \
                    mock.patch.object(building, "build", side_effect=error), \
                    self.assertLogs("jobos.server", "INFO") as logs:
                number = self.ask()["number"]
                self.assertTrue(self.build())
                self.failed(number, reason)
                self.assertEqual(len(logs.records), lines)
                self.assertEqual(logs.records[-1].getMessage(),
                                 f"the download {number} of acme was not built: {reason}")
                self.assertNotIn("secret", "".join(logs.output))
                if isinstance(error, OSError):
                    self.assertEqual(logs.records[0].getMessage(),
                                     f"a file of the download {number} of acme could not be "
                                     "written: No space left on device")
                if isinstance(error, KeyError):
                    self.assertIsNotNone(logs.records[0].exc_info, "where the fault is")
        self.assertEqual([line["what"] for line in self.store.changes.listed("acme")],
                         ["download_asked"] * 4)

    def test_one_of_which_nothing_is_left_says_so(self):
        self.ask()
        with self.store.transaction() as db:
            db.execute("DELETE FROM segments")
        self.build()
        self.failed(1, "nothing of that time is left to build it from")
        self.assertEqual((self.row(1)["count"], self.of_it(1)), (0, []))

    def test_a_limit_below_what_is_kept_removes_nothing_and_refuses_the_one_that_waits(self):
        self.ask()
        self.build()
        self.ask()
        self.ask()
        self.downloads.limit = self.row(1)["bytes"] + self.row(2)["bytes"] + self.row(3)["bytes"]
        self.build()
        self.assertEqual(self.row(2)["state"], "ready", "up to the last byte")
        self.becomes(1, "ready", 3 * GB)
        self.downloads.limit = 2 * GB
        self.build()
        self.assertEqual([one["state"] for one in self.downloads.listed("acme")],
                         ["failed", "ready", "ready"])
        self.assertEqual(self.row(3)["reason"],
                         "the downloads may take 2 GB together, and there is no room left")
        self.assertEqual(self.there(), ["1-1.mp4", "2-1.mp4"])
        self.assertEqual(len(self.given), 2, "nothing was begun")

    def test_a_server_that_builds_none_any_more_says_so_of_the_one_that_waits(self):
        self.ask()
        self.downloads.limit = 0
        self.build()
        self.failed(1, "this server builds no downloads: downloads_gb in its server.json is 0")
        self.assertEqual(self.given, [])

    def test_a_build_ends_before_it_takes_from_the_room_of_the_recordings(self):
        """Before the first piece, before the second and before the join. Each time the room is
        looked at anew."""
        self.archive.reserve = 5 * GB
        piece = 100 + P * 12_000
        for number, (looks, given) in enumerate(((1, 1), (2, 1), (3, 1)), 1):
            with mock.patch.object(archive, "free_room", return_value=9 * GB):
                self.ask(0, 2 * P)
            left = [5 * GB + piece] * (looks - 1)
            left += [5 * GB + (999 if looks == 3 else piece - 1)]
            with self.subTest(looks=looks), \
                    mock.patch.object(archive, "free_room", side_effect=left):
                self.build()
                self.failed(number, "the server's disk has no room left beside what it keeps for "
                                    "recordings")


class TakenBack(Built):
    """A person takes a download back while it is being built."""

    def test_a_cancel_ends_the_build_and_nothing_of_it_stays(self):
        self.ask(0, 2 * P)

        def cancels(count):
            self.assertEqual(self.downloads.cancel("acme", 1, "page")["state"], "canceled")

        self.meanwhile = cancels
        self.build()
        self.nothing_is_left(1, "canceled")
        self.assertEqual(self.row(1)["done"], 1, "the second piece was not begun")
        self.assertIsNone(self.row(1)["reason"])

    def test_a_row_that_was_canceled_while_its_file_was_moved_does_not_become_ready(self):
        self.ask()
        real, seen = self.downloads._placed, []

        def placed(work, made):
            found = real(work, made)
            seen.extend(name for name in self.there() if name.endswith(".mp4"))
            self.downloads.cancel("acme", 1, "page")
            return found

        with mock.patch.object(self.downloads, "_placed", placed):
            self.build()
        self.assertEqual(seen, ["1-1.mp4"], "it was in its place already")
        self.nothing_is_left(1, "canceled")
        self.assertNotIn("download_ready", [line["what"] for line in self.store.changes.listed()])

    def held(self):
        """Have a build stand in the middle. What lets it go on, and its thread."""
        self.ask()
        begun, goes_on = threading.Event(), threading.Event()
        self.addCleanup(goes_on.set)

        def meanwhile(count):
            begun.set()
            goes_on.wait(WAIT)

        self.meanwhile = meanwhile
        build = Doing(self.build)
        self.assertTrue(begun.wait(WAIT))
        return goes_on, build

    def test_who_deletes_one_that_was_canceled_waits_until_its_build_has_let_go(self):
        goes_on, build = self.held()
        self.downloads.cancel("acme", 1, "page")
        delete = Doing(self.downloads.delete, "acme", 1, "page")
        self.assertTrue(delete.waits(), "the build can still write")
        self.assertEqual(self.states(), [(1, "removing")])
        goes_on.set()
        self.assertTrue(build.ended() and delete.ended())
        self.assertEqual((delete.answer, delete.error, build.error), (False, None, None))
        self.assertEqual((self.states(), self.there()), ([], []))

    def test_a_build_that_does_not_let_go_is_waited_for_no_longer_than_that(self):
        goes_on, build = self.held()
        self.downloads.cancel("acme", 1, "page")
        with mock.patch.object(downloads, "LET_GO_SECONDS", 0.2):
            self.assertTrue(self.downloads.delete("acme", 1, "page"), "something is left")
        self.assertEqual(self.states(), [(1, "removing")])
        goes_on.set()
        self.assertTrue(build.ended())
        self.assertEqual(self.states(), [(1, "removing")])
        self.downloads._sweep()
        self.assertEqual((self.states(), self.there()), ([], []))

    def test_a_server_that_was_killed_holds_nobody_up(self):
        self.ask()
        self.becomes(1, "canceled")
        (self.where / "1-0123abcd.part").mkdir(parents=True)
        (self.where / "1-0123abcd.part" / "p0000.mp4").write_bytes(b"piece")
        with self.store.transaction() as db:
            db.execute("UPDATE downloads SET mark = ?", (f"{dead()}-0123abcd",))
        with mock.patch.object(downloads.time, "sleep", side_effect=AssertionError("it waits")):
            self.assertFalse(self.downloads.delete("acme", 1, "command"))
        self.assertEqual((self.states(), self.there()), ([], []))


KILLED = """
import os
import sys
import threading

sys.path.insert(0, sys.argv[1])
from jobos.server import building
from jobos.server.archive import Archive
from jobos.server.building import Made
from jobos.server.downloads import Downloads
from jobos.server.store import Store

root, step, side = sys.argv[2:]


def build(archive, job, made_from, first, last, where, *_):
    (where / "p0000.mp4").write_bytes(b"piece")
    if side == "within":
        os._exit(9)
    (where / "1.mp4").write_bytes(b"whole")
    return [Made(where / "1.mp4", first, last, [(0.0, first)])]


building.build = build
downloads = Downloads(Store(root + "/server.db"), Archive(root))
real = getattr(downloads, step)


def stepped(*given):
    if side == "before":
        os._exit(9)
    found = real(*given)
    if side == "after":
        os._exit(9)
    return found


setattr(downloads, step, stepped)
downloads.build(threading.Event())
os._exit(0)
"""
"""A server that is killed before or after a step of a build, or in the middle of the making. It
ends as a process that is killed does: nothing of its own runs any more."""

STEPS = ("_claimed", "_made", "_placed", "_ready", "_let_go")


class Starting(Built):
    """What a server finds when it starts."""

    def test_a_server_that_ended_at_each_step_of_a_build_leaves_no_copy_and_builds_it_again(self):
        number, seen = 0, set()
        for step, side in [*((step, side) for step in STEPS for side in ("before", "after")),
                           ("_made", "within")]:
            with self.subTest(step=step, side=side):
                self.ask()
                number += 1
                ended = subprocess.run([sys.executable, "-c", KILLED, str(ROOT), str(self.root),
                                        step, side], timeout=WAIT)
                self.assertEqual(ended.returncode, 9)
                ready = (step, side) in ((STEPS[3], "after"), (STEPS[4], "before"),
                                         (STEPS[4], "after"))
                seen.update(name.rpartition(".")[2] for name in self.there())
                self.downloads.begin()
                row = self.row(number)
                self.assertEqual((row["state"], row["mark"], row["done"] == 0),
                                 ("ready" if ready else "waiting", None, True))
                self.assertEqual(self.there(), [f"{number}-1.mp4"] if ready else [])
                self.assertEqual(self.build(), not ready)
                self.assertEqual((self.row(number)["state"], self.there()),
                                 ("ready", [f"{number}-1.mp4"]))
                self.assertFalse(self.downloads.delete("acme", number, "page"))
        self.assertEqual(seen, {"part", "mp4"}, "something was left for the next server")

    def test_every_file_goes_that_no_finished_download_names_and_nothing_else(self):
        self.store.add_job("globex")
        other = self.root / "jobs" / "globex" / "downloads"
        for number, state in ((1, "ready"), (2, "failed"), (3, "canceled"), (4, "removing"),
                              (5, "running")):
            self.ask()
            self.becomes(number, state)
        with self.store.transaction() as db:
            for number, count in ((1, 2), (4, 1)):
                db.execute("UPDATE downloads SET files = ? WHERE number = ?",
                           (json.dumps([{"name": f"{number}-{file}.mp4"}
                                        for file in range(1, count + 1)]), number))
            db.execute("UPDATE downloads SET done = 1, mark = '1-0123abcd' WHERE number = 5")
        stays = ["1-1.mp4", "1-2.mp4", "1-1.txt", "notes.mp4", "x-1.mp4", "0-1.mp4", "1-1.mp4.bak"]
        goes = ["1-3.mp4", "2-1.mp4", "3-1.mp4", "4-1.mp4", "5-1.mp4", "6-1.mp4", "77-12.mp4"]
        self.where.mkdir(parents=True)
        other.mkdir(parents=True)
        for name in (*stays, *goes):
            (self.where / name).write_bytes(b"x")
        (other / "1-1.mp4").write_bytes(b"x")
        for name in ("5-0123abcd.part", "9-00000000.part"):
            (self.where / name).mkdir()
            (self.where / name / "p0000.mp4").write_bytes(b"x")
        (self.where / "kept.part").mkdir()
        self.downloads.begin()
        self.assertEqual(self.there(), sorted([*stays, "kept.part"]))
        self.assertEqual(list(other.iterdir()), [], "it is of another job")
        self.assertEqual(self.states(), [(1, "ready"), (2, "failed"), (3, "canceled"),
                                         (5, "waiting")])
        self.assertEqual((self.row(5)["done"], self.row(5)["mark"]), (0, None))

    def test_a_file_that_cannot_be_removed_keeps_no_server_from_starting(self):
        self.ask()
        self.becomes(1, "removing", 7)
        self.where.mkdir(parents=True)
        for name in ("1-1.mp4", "2-1.mp4", "3-1.mp4"):
            (self.where / name).write_bytes(b"x")
        real = files.remove

        def refuses(path):
            if Path(path).name in ("1-1.mp4", "2-1.mp4"):
                raise PermissionError(13, "Permission denied", str(path))
            return real(path)

        with mock.patch.object(files, "remove", refuses), \
                self.assertLogs("jobos.server", "WARNING") as logs:
            self.downloads.begin()
        self.assertEqual(self.there(), ["1-1.mp4", "2-1.mp4"])
        self.assertEqual((self.states(), self.downloads.taken()), ([(1, "removing")], 7))
        self.assertNotIn(str(self.root), "".join(logs.output))
        self.downloads.begin()
        self.assertEqual((self.states(), self.there()), ([], []))

    def test_a_directory_that_was_never_made_is_nothing(self):
        self.downloads.begin()
        self.assertFalse(self.where.exists())


class Running(Built):
    """The thread that builds."""

    def running(self, **more):
        """Have the thread run until the test ends."""
        thread = Doing(self.downloads.run, self.stop, **{"every": 0.01, **more})
        self.addCleanup(thread.ended)
        self.addCleanup(self.stop.set)
        return thread

    def test_one_is_built_at_a_time_in_the_order_of_asking(self):
        """Two are there when it begins, and the third is asked for while the first is built."""
        self.ask(0, 60)
        self.ask(P + 1, P + 61)
        seen = []

        def meanwhile(count):
            seen.append(self.states())
            if len(seen) == 1:
                self.ask(0, 60)

        self.meanwhile = meanwhile
        self.running()
        until(lambda: [state for _, state in self.states()] == ["ready"] * 3)
        self.assertEqual(seen, [
            [(1, "running"), (2, "waiting")],
            [(1, "ready"), (2, "running"), (3, "waiting")],
            [(1, "ready"), (2, "ready"), (3, "running")]])
        self.assertEqual([names for names, _ in self.given],
                         [self.names[:1], self.names[1:], self.names[:1]])

    def test_the_next_one_does_not_wait_for_the_next_look(self):
        self.ask()
        self.ask()
        self.running(every=10 * WAIT)
        until(lambda: self.states() == [(1, "ready"), (2, "ready")])

    def test_it_ends_with_the_server_also_in_the_middle_of_a_build(self):
        thread = self.running(every=WAIT)
        self.assertTrue(thread.waits())
        self.stop.set()
        self.assertTrue(thread.ended(), "it waits for the next look")
        self.stop.clear()
        self.ask()
        self.meanwhile = lambda count: self.stop.set()
        thread = self.running()
        self.assertTrue(thread.ended())
        self.assertEqual(self.states(), [(1, "waiting")])

    def test_what_could_not_be_removed_is_tried_again(self):
        self.ask()
        self.becomes(1, "removing")
        self.where.mkdir(parents=True)
        (self.where / "1-1.mp4").write_bytes(b"x")
        (self.where / "8-1.mp4").write_bytes(b"x")
        self.running(again=0.05)
        until(lambda: self.states() == [] and self.there() == [])

    def test_before_that_time_nothing_is_swept(self):
        self.ask()
        self.becomes(1, "removing")
        self.running()
        self.ask()
        until(lambda: self.states()[-1] == (2, "ready"))
        self.assertEqual(self.states(), [(1, "removing"), (2, "ready")])

    def test_an_error_of_the_records_is_logged_and_everything_is_begun_anew(self):
        """The error leaves a row that is said to be built, and the next look finds it."""
        self.ask()
        real, failing = self.downloads._claimed, [True]

        def claimed():
            work = real()
            if failing.pop() if failing else False:
                raise OSError("the records cannot be read")
            return work

        with mock.patch.object(self.downloads, "_claimed", claimed), \
                self.assertLogs("jobos.server", "INFO") as logs:
            self.running(again=0.05)
            until(lambda: self.states() == [(1, "ready")])
        self.assertIn("the downloads could not be looked at; the server tries it again",
                      [record.getMessage() for record in logs.records])

    def test_after_an_error_it_waits_and_does_not_fill_the_log(self):
        with mock.patch.object(self.downloads, "build", side_effect=OSError) as build, \
                self.assertLogs("jobos.server", "ERROR"):
            thread = self.running(again=WAIT)
            self.assertTrue(thread.waits())
        self.assertEqual(build.call_count, 1)


class InAServer(test_server_run.Case):
    def test_the_worker_has_ended_before_the_records_are_closed(self):
        """A server is ended in the middle of a build, which needs a moment to see it."""
        closed, begun, stop, ready = [], threading.Event(), threading.Event(), threading.Event()

        class Noted(run.Store):
            def close(self):
                closed.append([thread.name for thread in threading.enumerate()
                               if thread.name == "jobos-downloads"])
                super().close()

        def build(kept, job, made_from, first, last, where, most, ffmpeg, gone, *_):
            begun.set()
            until(gone)
            time.sleep(0.3)
            raise BuildError("gone", "nobody waits for the file any more")

        with contextlib.closing(run.Store(run.store_path(self.dirs))) as store:
            store.add_job("acme")
            laptop, _ = store.pair(store.invite("acme"), "laptop", "linux")
            store.record_segment(laptop.id, "acme", ring.segment_name("v", T0), "v", T0, 100,
                                 "0" * 64, T0 + P)
            with mock.patch.object(building, "cut", lambda *_: T0):
                Downloads(store, archive.Archive(self.dirs.data)).ask(
                    "acme", T0, T0 + 60, None, "command")
        with mock.patch.object(run, "Store", Noted), mock.patch.object(building, "build", build), \
                mock.patch.object(downloads, "EVERY", 0.01):
            server = Doing(run.serve, self.dirs, listen="127.0.0.1:0", stop=stop, ready=ready)
            self.addCleanup(server.ended)
            self.addCleanup(stop.set)
            self.assertTrue(ready.wait(WAIT) and begun.wait(WAIT))
            stop.set()
            server.join(WAIT)
        self.assertEqual((server.is_alive(), server.error, closed), (False, None, [[]]))
        with contextlib.closing(run.Store(run.store_path(self.dirs))) as store:
            self.assertEqual([(one["state"], one["mark"]) for one in store._all(
                "SELECT state, mark FROM downloads")], [("waiting", None)])

    def test_what_an_earlier_server_left_goes_before_anybody_is_answered(self):
        """A deletion that is not done is gone on with after that, and finds no file of a build."""
        order, begin, listener = [], downloads.Downloads.begin, run.listener

        def listening(*given):
            server = listener(*given)
            serve = server.serve_forever
            server.serve_forever = lambda *more: (order.append("answers"), serve(*more))
            return server

        with mock.patch.object(downloads.Downloads, "begin",
                               lambda one: (order.append("downloads"), begin(one))), \
                mock.patch.object(run.deletion.Deletions, "finish",
                                  lambda one, stop: order.append("deletions")), \
                mock.patch.object(run, "listener", listening):
            self.assertEqual(self.started(), 0)
        self.assertEqual(order, ["downloads", "deletions", "answers"])


@unittest.skipUnless(test_building.FFMPEG and test_building.FFPROBE, "needs ffmpeg and ffprobe")
class WithFfmpeg(test_building.Case):
    """One download from the asking to the finished file, with real recordings."""

    def test_it_is_planned_asked_for_and_built(self):
        self.picture(T0, 30, (0, 5, 10, 15, 20, 25), ended=T0 + 30)
        self.picture(T0 + 60, 30, (0, 10, 20), ended=T0 + 90)
        self.picture(T0 + 90, 20, (0, 10), size="320x240", ended=T0 + 110)
        one = Downloads(self.store, self.archive)
        plan = one.plan("acme", T0 + 7, T0 + 105)
        self.assertEqual((plan["begins"], plan["ends"], plan["pieces"], plan["gaps"]),
                         (T0 + 5.0, T0 + 105, 3,
                          [{"from": T0 + 30, "to": T0 + 60, "why": "nothing"}]))
        one.ask("acme", T0 + 7, T0 + 105, None, "page")
        self.assertTrue(one.build(threading.Event()))
        [made] = one.listed("acme")
        self.assertEqual((made["state"], made["reason"]), ("ready", None))
        self.assertEqual([(file["begins"], file["ends"]) for file in made["files"]],
                         [(T0 + 5.0, T0 + 90.0), (T0 + 90.0, T0 + 105)])
        self.assertEqual([(piece["file"], piece["moment"], len(piece["gap"]))
                          for piece in made["pieces"]],
                         [(1, T0 + 5.0, 0), (1, T0 + 60, 1), (2, T0 + 90, 0)])
        self.assertAlmostEqual(made["pieces"][1]["second"], 25.0, delta=0.03)
        where = self.archive.root / "jobs" / "acme" / "downloads"
        self.assertEqual(sorted(path.name for path in where.iterdir()), ["1-1.mp4", "1-2.mp4"])
        for file, seconds in zip(made["files"], (55.0, 15.0)):
            path = where / file["name"]
            self.assertEqual(path.stat().st_size, file["bytes"])
            self.assertAlmostEqual(play.length(path), seconds, delta=0.1)
        self.assertLess(made["bytes"], plan["size"])
        self.assertFalse(one.delete("acme", 1, "page"))
        self.assertEqual(list(where.iterdir()), [])

    def test_whatever_lies_there_while_it_is_built_is_known_as_jobos_own(self):
        """A server that is killed leaves it as it is, and `jobos uninstall` takes away what
        `own_files` knows and nothing else."""
        self.picture(T0, 30, (0, 10, 20), ended=T0 + 30)
        self.picture(T0 + 30, 20, (0, 10), size="320x240", ended=T0 + 50)
        dirs = paths.Dirs(config=self.root / "config", data=self.archive.root,
                          state=self.root / "state")
        one, real, seen = Downloads(self.store, self.archive), building.worked, {}

        def look():
            for entry in own_files.walk(dirs):
                path = Path(entry.path)
                if entry.kind is own_files.Kind.FILE and "downloads" in path.parts:
                    seen[path.name] = entry.what

        def worked(*given):
            status = real(*given)
            look()
            return status

        one.ask("acme", T0, T0 + 50, None, "page")
        with mock.patch.object(building, "worked", worked):
            self.assertTrue(one.build(threading.Event()))
        look()
        self.assertEqual(one.listed("acme")[0]["state"], "ready")
        self.assertEqual(seen, {
            **dict.fromkeys(("p0000.mp4", "p0001.mp4", "1.mp4", "2.mp4", "1-1.mp4", "1-2.mp4"),
                            own_files.Class.RECORDINGS),
            **dict.fromkeys(("out", "said", "picture.txt", "sound.txt"),
                            own_files.Class.WORKING)})


if __name__ == "__main__":
    unittest.main()
