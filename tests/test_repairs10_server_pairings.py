"""One computer across its pairings at one moment: which files are looked through for the picture,
the picture itself, the recording that is played, and what the command says.

A computer that leaves and is paired anew goes on under another pairing of the same name, which
also delivers what the one before had left on the computer. So a file of the one can end in the
second in which a file of the other begins, and around that moment both have one that can hold the
picture. Most of the times here are those of a computer whose files up to 07:35:04 were delivered
by its first pairing and all later ones by its second.
"""

import contextlib
import http.client
import io
import itertools
import json
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from jobos import cli, paths, ring
from jobos.server import play, run, timeline
from jobos.server.app import Service, make_server
from jobos.server.archive import Archive
from jobos.server.store import Store

DAY = 1773446400  # 2026-03-14 00:00:00 UTC
FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")

OLD, NEW = ("old", "07:30:00"), ("new", "07:35:04")
"""The two files around the moment at which the one pairing follows the other."""


def moment(clock):
    """The seconds since 1970 of a time of that day."""
    hours, minutes, seconds = map(int, clock.split(":"))
    return DAY + hours * 3600 + minutes * 60 + seconds


def clock(seconds):
    return f"{datetime.fromtimestamp(seconds, timezone.utc):%H:%M:%S}"


class Case(unittest.TestCase):
    """A server's records in a temporary place, with pairings that a test calls by a word."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.root / "home")}))
        self.dirs = paths.prepare(paths.dirs())
        # Every look at the clock is a second later, so each pairing is newer than the last.
        self.store = Store(run.store_path(self.dirs), clock=itertools.count(1_000_000).__next__)
        self.addCleanup(self.store.close)
        self.archive = Archive(self.dirs.data)
        self.store.add_job("acme", "Acme Ltd")
        self.who = {}

    def paired(self, key, name="laptop", ended=False):
        """Pair a computer. The identifiers are in the order in which this is called."""
        digits = f"{len(self.who) + 1:012x}"
        with mock.patch("jobos.server.store.secrets.token_hex", return_value=digits):
            client, _ = self.store.pair(self.store.invite("acme"), name, "linux")
        if ended:
            self.store.leave(client.id)
        self.who[key] = client.id

    def recorded(self, key, *files):
        """The picture files of a pairing, each with the time at which it begins and the one
        at which its client said that the recording in it ended, None where it said none."""
        for begin, ended in files:
            start = moment(begin)
            self.store.record_segment(self.who[key], "acme", ring.segment_name("v", start), "v",
                                      start, 1000, "0" * 64, ended and moment(ended))

    def anew(self):
        """A computer whose second pairing goes on where the files of its first one end."""
        self.paired("old", ended=True)
        self.paired("new")
        self.recorded("old", ("07:25:00", "07:30:00"), ("07:30:00", "07:35:04"))
        self.recorded("new", ("07:35:04", "07:40:02"), ("07:40:02", "07:45:00"))

    def clients(self, *keys):
        return [self.who[key] for key in keys] or None

    def looked(self, at, *keys):
        """The files that are looked through for the picture of a moment, in their order: the
        pairing of each and the time at which it begins. For an error, its code and the
        pairings that it names."""
        called = {identifier: key for key, identifier in self.who.items()}
        try:
            found = timeline.holding(self.store, "acme", moment(at), self.clients(*keys))
        except timeline.TimelineError as error:
            return error.code, [called[one] for one in error.more.get("clients", [])]
        return [(called[segment["client"]], clock(segment["start"])) for segment in found]


class Rule(Case):
    """`timeline.holding`, by which the picture and the recording to play are both found."""

    def test_the_pairings_of_one_computer_are_looked_through_together(self):
        self.anew()
        for at, files in (("07:34:53", [OLD]),              # eleven seconds before the new file
                          ("07:34:54", [OLD, NEW]),         # and ten
                          ("07:34:55", [OLD, NEW]),
                          ("07:35:00", [OLD, NEW]),
                          ("07:35:03", [OLD, NEW]),
                          ("07:35:04", [NEW, OLD]),
                          ("07:35:05", [NEW])):             # the old file had ended
            with self.subTest(at=at):
                self.assertEqual(self.looked(at), files)
                self.assertEqual(self.looked(at, "old", "new"), files, "by the computer's name")
        self.assertEqual(self.looked("07:34:55", "new"), [NEW], "one that is named is asked alone")
        self.assertEqual(self.looked("07:35:04", "old"), [OLD])

    def test_a_pause_between_the_two_belongs_to_the_later_one(self):
        self.paired("old", ended=True)
        self.paired("new")
        self.recorded("old", ("07:30:00", "07:35:00"))
        self.recorded("new", ("07:35:04", None))
        self.assertEqual(self.looked("07:35:00"), [OLD, NEW])
        self.assertEqual(self.looked("07:35:01"), [NEW])
        self.assertEqual(self.looked("07:35:03"), [NEW])

    def test_the_two_can_overlap_by_as_much_as_the_files_of_one_recorder(self):
        """A recorder goes on with a file until the next one is open, and the later pairing
        can have sent the file that the earlier one had left. One second more is taken for two
        computers that share a name, and then each pairing is named by its own identifier."""
        self.paired("old", ended=True)
        self.paired("new")
        self.recorded("old", ("07:30:00", "07:35:10"), ("08:30:00", "08:35:10"))
        self.recorded("new", ("07:35:00", "07:40:00"), ("08:34:59", "08:35:00"),
                      ("08:35:00", "08:40:00"))
        for at in ("07:35:00", "07:35:05", "07:35:10"):
            with self.subTest(at=at):
                self.assertEqual(self.looked(at), [("new", "07:35:00"), OLD])
        for at in ("08:34:59", "08:35:05", "08:35:10"):
            with self.subTest(at=at):
                self.assertEqual(self.looked(at), ("several_clients", ["old", "new"]))
        self.assertEqual(self.looked("08:35:11"), [("new", "08:35:00")])

    def test_a_file_that_nobody_said_the_end_of_may_have_gone_on(self):
        """So both pairings may have recorded at the same time, from the moment on at which the
        later one began."""
        self.paired("old", ended=True)
        self.paired("new")
        self.recorded("old", ("07:30:00", None))
        self.recorded("new", ("07:33:20", "07:35:00"))
        self.assertEqual(self.looked("07:33:19"), [OLD, ("new", "07:33:20")])
        for keys in ((), ("old", "new")):
            with self.subTest(named=keys):
                self.assertEqual(self.looked("07:33:20", *keys),
                                 ("several_clients", ["old", "new"]))
        for key, file in (("old", OLD), ("new", ("new", "07:33:20"))):
            self.assertEqual(self.looked("07:33:20", key), [file])

    def test_two_pairings_in_force_under_one_name_are_two_computers(self):
        """Also where the one ends as the other begins."""
        self.paired("one")
        self.paired("two")
        self.recorded("one", ("07:30:00", "07:35:04"))
        self.recorded("two", ("07:35:04", None))
        for at in ("07:34:55", "07:35:04"):
            for keys in ((), ("one", "two")):
                with self.subTest(at=at, named=keys):
                    self.assertEqual(self.looked(at, *keys), ("several_clients", ["one", "two"]))

    def test_a_pairing_that_was_made_beside_one_in_force_is_another_computer(self):
        """Also when that one has ended since, whether or not both of them recorded then."""
        self.paired("old")
        self.paired("new")
        self.store.leave(self.who["old"])
        self.recorded("old", ("07:30:00", "07:35:04"))
        self.recorded("new", ("07:35:04", "07:40:02"))
        self.assertEqual(self.looked("07:34:55"), ("several_clients", ["old", "new"]))
        self.assertEqual(self.looked("07:35:05"), [NEW])

    def test_one_that_is_made_beside_it_takes_nothing_from_a_computer(self):
        self.anew()
        self.paired("another")
        self.assertEqual(self.looked("07:34:55"), [OLD, NEW])

    def test_the_name_is_that_of_a_computer_of_this_job(self):
        self.store.add_job("globex")
        self.anew()
        self.store.pair(self.store.invite("globex"), "laptop", "linux")
        self.assertEqual(self.looked("07:34:55"), [OLD, NEW])

    def test_the_error_names_each_computer_once(self):
        """One of the two has files of two pairings around the moment. The identifiers come in
        their order, whichever of the pairings recorded first."""
        self.paired("old", ended=True)
        self.paired("desk", "desktop")
        self.paired("new")
        self.recorded("old", ("07:30:00", "07:35:04"))
        self.recorded("desk", ("07:30:01", "07:35:03"), ("07:35:03", None))
        self.recorded("new", ("07:35:04", None))
        for at in ("07:34:55", "07:35:03", "07:35:04"):
            with self.subTest(at=at):
                self.assertEqual(self.looked(at), ("several_clients", ["desk", "new"]))

    def test_what_the_error_names_finds_a_picture(self):
        """The identifier is what the asker gives back to choose a computer. The pairing in
        force stands for the computer and had recorded nothing by then, so the error names the
        pairing in whose file the picture is looked for first."""
        self.anew()
        self.store.leave(self.who["new"])
        self.paired("newest")
        self.recorded("newest", ("09:00:00", None))
        self.paired("desk", "desktop")
        self.recorded("desk", ("07:30:01", "07:35:03"), ("07:35:03", None))
        for at, names in (("07:31:00", "old"), ("07:34:55", "old"), ("07:35:04", "new")):
            with self.subTest(at=at):
                self.assertEqual(self.looked(at), ("several_clients", [names, "desk"]))
                self.assertEqual(self.looked(at, names)[0][0], names)

    def test_two_computers_of_one_name_are_told_apart_where_a_period_ends_too(self):
        """Their files change at the same clock and seconds apart, so for some seconds the file
        of the one has just begun and that of the other is about to end, as if the one had
        followed the other."""
        self.paired("one", ended=True)
        self.paired("two")
        self.recorded("one", ("09:55:00", "10:00:00"), ("10:00:00", "10:05:00"))
        self.recorded("two", ("09:55:03", "10:00:04"), ("10:00:04", "10:05:03"))
        for at in ("09:59:00", "09:59:59", "10:00:00", "10:00:02", "10:00:04", "10:01:00"):
            with self.subTest(at=at):
                self.assertEqual(self.looked(at), ("several_clients", ["one", "two"]))

    def test_the_files_come_in_the_order_in_which_the_picture_is_looked_for(self):
        """Of those that began by the moment the last one first, then the earlier ones, and
        then those that follow, the earliest first."""
        self.paired("first", ended=True)
        self.paired("second", ended=True)
        self.paired("third")
        first, second, third = files = [("first", "07:30:00"), ("second", "07:35:03"),
                                        ("third", "07:35:06")]
        for (key, begin), ended in zip(files, ("07:35:07", "07:35:08", None)):
            self.recorded(key, (begin, ended))
        for at, order in (("07:34:58", [first, second, third]),
                          ("07:35:04", [second, first, third]),
                          ("07:35:07", [third, second, first]),
                          ("07:35:08", [third, second])):
            with self.subTest(at=at):
                self.assertEqual(self.looked(at), order)

    def test_of_two_files_that_began_in_one_second_the_one_that_ended_first_is_the_earlier(self):
        """Whichever of the pairings it is of."""
        self.paired("old", ended=True)
        self.paired("new")
        self.recorded("old", ("07:35:00", "07:35:10"), ("08:35:00", "08:35:11"),
                      ("09:35:00", None))
        self.recorded("new", ("07:35:00", "07:40:00"), ("08:35:00", "08:40:00"),
                      ("09:35:00", "09:35:10"))
        self.assertEqual(self.looked("07:35:05"), [("new", "07:35:00"), ("old", "07:35:00")])
        self.assertEqual(self.looked("08:35:05"), ("several_clients", ["old", "new"]))
        self.assertEqual(self.looked("09:35:05"), [("old", "09:35:00"), ("new", "09:35:00")])

    def test_of_one_pairing_two_files_are_looked_through_as_before(self):
        """The one that was being written and the first that follows it. What the pairing
        recorded before has ended, whether or not anybody said so."""
        self.paired("old", ended=True)
        self.paired("new")
        self.recorded("new", ("07:31:00", None), ("07:32:00", "07:33:50"), ("07:33:00", None),
                      ("07:34:05", None), ("07:34:09", None))
        expected = [("new", "07:33:00"), ("new", "07:34:05")]
        self.assertEqual(self.looked("07:34:00"), expected)
        # One pairing's files are not held against each other, also beside another pairing.
        self.recorded("old", ("07:30:00", "07:31:05"))
        self.assertEqual(self.looked("07:31:04"), [("new", "07:31:00"), OLD])
        self.recorded("old", ("07:29:50", "07:30:30"))
        self.assertEqual(self.looked("07:31:04"), [("new", "07:31:00"), OLD])

    def test_where_every_pairing_had_stopped_there_is_no_picture(self):
        self.paired("old", ended=True)
        self.paired("new")
        self.recorded("old", ("07:30:00", "07:31:00"))
        self.recorded("new", ("07:31:05", "07:32:00"))
        self.assertEqual(self.looked("07:32:01"), ("no_picture", []))


class Asked(Case):
    """What asks for a moment, with a stand-in for the cut: the picture says from which
    pairing's file it was cut, and at which second of it."""

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(timeline, "cut_frame", self.cut))

    def cut(self, path, offset, width, ffmpeg):
        called = {identifier: key for key, identifier in self.who.items()}
        return f"{called[path.parts[-3]]} {offset:g}".encode()

    def command(self, at, *words):
        """`jobos server frame acme` for a moment: its status, the picture, its complaint."""
        target = self.root / "picture.jpg"
        target.unlink(missing_ok=True)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["server", "frame", "acme", "--at", str(moment(at)), "-o", str(target),
                             *words])
        return code, target.read_bytes() if target.exists() else None, err.getvalue()

    def test_the_command_finds_the_picture_with_the_computers_name_and_without(self):
        self.anew()
        for at, picture in (("07:34:55", b"old 295"), ("07:35:00", b"old 300"),
                            ("07:35:03", b"old 303"), ("07:35:04", b"new 0"),
                            ("07:35:10", b"new 6")):
            for words in ((), ("--client", "laptop")):
                with self.subTest(at=at, words=words):
                    self.assertEqual(self.command(at, *words), (0, picture, ""))

    def test_the_command_names_two_computers_where_one_was_paired_anew(self):
        self.anew()
        self.paired("desk", "desktop")
        self.recorded("desk", ("07:30:01", None))
        self.assertEqual(self.command("07:34:55"), (
            1, None, "jobos: more than one computer was recorded then: laptop, desktop. Name one "
                     "with --client.\n"))
        self.assertEqual(self.command("07:34:55", "--client", "laptop"), (0, b"old 295", ""))
        self.assertEqual(self.command("07:34:55", "--client", "desktop"), (0, b"desk 294", ""))

    def test_every_identifier_that_the_command_lists_finds_a_picture(self):
        """Two kiosks share a name, and the laptop was paired anew since."""
        self.anew()
        for key in ("left", "right"):
            self.paired(key, "kiosk")
            self.recorded(key, ("07:30:01", None))
        code, picture, said = self.command("07:31:00")
        old, left, right = self.clients("old", "left", "right")
        self.assertEqual((code, picture, said), (
            1, None, "jobos: more than one pairing was recorded then, and their names do not tell "
                     f"them apart: laptop ({old}), kiosk ({left}), kiosk ({right}). Give the "
                     "identifier of one with --client.\n"))
        for identifier, cut in ((old, b"old 60"), (left, b"left 59"), (right, b"right 59")):
            self.assertEqual(self.command("07:31:00", "--client", identifier), (0, cut, ""))

    def test_the_owners_request_finds_it_with_every_pairing_named_and_with_none(self):
        self.anew()
        server = make_server(Service(self.store, self.archive, "owner-token-for-tests"))
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(server.shutdown)
        both = "".join(f"&client={client}" for client in self.clients("old", "new"))
        for at, picture in (("07:34:55", b"old 295"), ("07:35:04", b"new 0")):
            for named in ("", both):
                with self.subTest(at=at, named=named):
                    connection = http.client.HTTPConnection(*server.server_address, timeout=30)
                    self.addCleanup(connection.close)
                    connection.request("GET", f"/v1/owner/jobs/acme/frame?at={moment(at)}{named}",
                                       headers={"Authorization": "Bearer owner-token-for-tests"})
                    response = connection.getresponse()
                    self.assertEqual((response.status, response.read()), (200, picture))


@unittest.skipUnless(FFMPEG and FFPROBE, "needs ffmpeg and ffprobe")
class Recordings(Case):
    """The same with real files, one picture a second that shows the second it is of."""

    def setUp(self):
        super().setUp()
        self.anew()
        self.old, self.new = (self.film(key, begin, seconds) for (key, begin), seconds in (
            (OLD, 304), (NEW, 4)))
        self.enterContext(mock.patch.object(play, "_where", self.root / "work"))

    def film(self, key, begin, seconds):
        path = self.archive.path("acme", self.who[key], ring.segment_name("v", moment(begin)))
        path.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i",
                        f"testsrc=size=160x120:rate=1:duration={seconds}", "-c:v", "libx264",
                        "-preset", "ultrafast", "-g", "5", "-pix_fmt", "yuv420p", str(path)],
                       check=True)
        return path

    def test_the_picture_comes_from_the_pairing_that_recorded_the_moment(self):
        for keys in ((), ("old", "new")):
            for at, path, offset in (("07:34:55", self.old, 295), ("07:35:03", self.old, 303),
                                     ("07:35:04", self.new, 0), ("07:35:06", self.new, 2)):
                with self.subTest(at=at, named=keys):
                    picture = timeline.frame(self.store, self.archive, "acme", moment(at),
                                             self.clients(*keys), ffmpeg=FFMPEG)
                    self.assertEqual(picture[:2], b"\xff\xd8")
                    self.assertEqual(picture, timeline.cut_frame(path, offset, None, FFMPEG))

    def test_who_played_the_first_to_its_end_is_given_the_second_from_its_start(self):
        for keys in ((), ("old", "new")):
            with self.subTest(named=keys):
                first = self.play(moment("07:34:55"), *keys)
                self.assertEqual((first.start, first.at), (moment("07:30:00"), 295.0))
                second = self.play(int(first.start + first.seconds), *keys)
                self.assertEqual((second.start, second.at), (moment("07:35:04"), 0.0))
                self.assertAlmostEqual(second.seconds, 4.0, delta=0.05)

    def play(self, at, *keys):
        made = play.recording(self.store, self.archive, "acme", at, self.clients(*keys), FFMPEG)
        self.addCleanup(play.remove, made.path)
        return made


if __name__ == "__main__":
    unittest.main()
