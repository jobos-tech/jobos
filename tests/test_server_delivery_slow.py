"""A computer that delivers a recording a few bytes at a time. While a piece arrives, nobody else
can have its recording, and the owner's deletion of that hour waited for as long as the computer
liked, also after its pairing had ended.

The server gives up a piece that comes too slowly, a deletion waits for a minute in all, and the
pass that deletes old video goes past such a recording. The minutes are shorter here. The computers
are sockets that send what a test tells them.
"""

import contextlib
import functools
import json
import os
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import urlsplit

from jobos import ring
from jobos.client import pairing
from jobos.server import app, deletion, retention
from jobos.server import run as server_run
from jobos.server.archive import Archive
from jobos.server.store import Store
from tests import test_client_cli as their
from tests.test_server_app import sha

T0 = their.T0
HOUR = ("--from", "2026-03-14T10:00", "--to", "2026-03-14T11:00")


class Case(their.TwoComputers):
    """A server whose minute for a piece is short, and a computer that is paired with it."""

    SLOW, PACE, PATIENCE = 0.6, 600, 60.0

    def setUp(self):
        self.enterContext(mock.patch.multiple(app, SLOW_SECONDS=self.SLOW, PACE_BYTES=self.PACE))
        self.enterContext(mock.patch.object(deletion, "PATIENCE", self.PATIENCE))
        # The server goes on twice a second, and not once an hour, with what a deletion has left.
        self.enterContext(mock.patch.object(deletion.start, "__defaults__", (0.5,)))
        super().setUp()
        self.assertEqual(self.join()[0], 0)
        self.known = pairing.load(self.client_dirs)
        self.store = Store(server_run.store_path(self.server_dirs))
        self.addCleanup(self.store.close)
        self.archive = Archive(self.server_dirs.data)

    def sender(self, name, data, first=0, piece=None):
        """A connection over which the head of a piece has gone: of `data` from `first` on."""
        length = len(data) - first if piece is None else piece
        there = urlsplit(self.url)
        connection = socket.create_connection((there.hostname, there.port), timeout=20)
        self.addCleanup(connection.close)
        head = {"Host": there.netloc, "Authorization": "Bearer " + self.known.token,
                "Content-Length": length, "X-JobOS-SHA256": sha(data),
                "Content-Range": f"bytes {first}-{first + length - 1}/{len(data)}"}
        connection.sendall("".join([f"PUT /v1/segments/{name} HTTP/1.1\r\n",
                                    *(f"{key}: {value}\r\n" for key, value in head.items()),
                                    "\r\n"]).encode())
        return connection

    def answered(self, connection, sends=iter(()), every=0.05):
        """Send what `sends` gives, one after the other, until the server answers. Returns the
        status, the answer and the seconds that it took."""
        began, over = time.monotonic(), threading.Event()

        def goes():
            for data in sends:
                if over.wait(every):
                    return
                try:
                    connection.sendall(data)
                except OSError:
                    return

        thread = threading.Thread(target=goes)
        thread.start()
        try:
            with connection.makefile("rb") as answer:
                status = int(answer.readline().split()[1])
                length = 0
                while (line := answer.readline().strip()):
                    name, _, value = line.partition(b":")
                    length = int(value) if name.lower() == b"content-length" else length
                body = json.loads(answer.read(length))
        finally:
            over.set()
            thread.join(10)
        return status, body, time.monotonic() - began

    def stands(self, name, data):
        """How much of a recording the server has."""
        return self.archive.received(self.known.client, name, sha(data))

    @staticmethod
    def one_by_one(data, size=1):
        return (data[at:at + size] for at in range(0, len(data), size))


for _name in dir(their.TwoComputers):       # they are run where they stand
    if _name.startswith("test_"):
        setattr(Case, _name, None)


class TooSlow(Case):
    def test_a_piece_that_trickles_is_given_up_and_goes_on_from_there(self):
        name, data = ring.segment_name("v", T0), os.urandom(5000)
        status, answer, took = self.answered(self.sender(name, data), self.one_by_one(data))
        self.assertEqual((status, answer["error"]), (408, "too_slow"), answer)
        self.assertGreater(took, self.SLOW - 0.1)
        self.assertLess(took, 10)
        held = self.stands(name, data)
        self.assertGreater(held, 0)
        status, answer, _ = self.answered(self.sender(name, data, held), iter([data[held:]]), 0)
        self.assertEqual((status, answer), (201, {"complete": True, "received": 5000}))
        self.assertEqual(self.archive.path("acme", self.known.client, name).read_bytes(), data)

    def test_a_quick_start_buys_no_time(self):
        """Every minute has to bring something. Most of a piece could come at once otherwise, and
        the rest of it take a day."""
        name, data = ring.segment_name("v", T0), os.urandom(300000)
        sends = (part for parts in ([data[:290000]], self.one_by_one(data[290000:]))
                 for part in parts)
        status, answer, took = self.answered(self.sender(name, data), sends)
        self.assertEqual((status, answer["error"]), (408, "too_slow"), answer)
        self.assertLess(took, 10)
        self.assertGreaterEqual(self.stands(name, data), 290000)

    def test_one_that_falls_silent_is_given_up_as_well(self):
        name, data = ring.segment_name("v", T0), os.urandom(5000)
        status, answer, took = self.answered(self.sender(name, data), iter([data[:10]]), 0)
        self.assertEqual((status, answer["error"]), (408, "too_slow"), answer)
        self.assertLess(took, 10)

    def test_a_slow_one_that_brings_enough_in_each_minute_is_taken(self):
        # Thirty times what it has to bring: a busy machine sends nothing for a good part of such a
        # minute now and then.
        name, data = ring.segment_name("v", T0), os.urandom(60000)
        status, answer, took = self.answered(self.sender(name, data), self.one_by_one(data, 1500))
        self.assertEqual((status, answer), (201, {"complete": True, "received": 60000}))
        self.assertGreater(took, 2 * self.SLOW, "it was as slow as it was meant to be")

    def test_the_time_in_which_the_server_does_something_else_is_not_the_senders(self):
        """Such as while another request has the recording, or a disk takes its time."""
        received, name = Archive.received, ring.segment_name("v", T0)

        def slow(archive, *words):
            time.sleep(1.5 * self.SLOW)
            return received(archive, *words)

        with mock.patch.object(Archive, "received", slow):
            self.assertEqual(self.answered(self.sender(name, b"film"), iter([b"film"]), 0)[0], 201)

    def test_the_recorder_keeps_its_file_and_says_what_the_server_said(self):
        """Nothing of a real recorder is slow here, so the server is given no time at all."""
        name = self.record("v", T0, 200000)
        with mock.patch.object(app, "SLOW_SECONDS", -1.0):
            code, _, err = self.client("upload", "--once")
        self.assertEqual((code, err), (1, "jobos: this recording comes too slowly, at less than a "
                                          "kilobyte a second. What has arrived is kept\n"))
        self.assertTrue((pairing.ring_dir(self.client_dirs) / name).exists())
        self.assertEqual(self.client("upload", "--once")[0], 0)
        self.assertEqual([one["name"] for one in self.store.segments("acme")], [name])


class Deletion(Case):
    """What the owner deletes while a computer holds recordings of that hour in hand."""

    SLOW, PATIENCE = 60.0, 1.0

    def held(self, *names):
        """The connections of these recordings, of each of which half has come."""
        data, found = os.urandom(4000), {}
        for name in names:
            found[name] = self.sender(name, data)
            found[name].sendall(data[:2000])
        deadline = time.monotonic() + 10
        while not all(self.archive._part(self.known.client, name, sha(data)).exists()
                      for name in names):       # the server makes it with the name in hand
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.02)
        return data, found

    def test_it_waits_a_minute_in_all_and_the_server_goes_on_with_it(self):
        whole = ring.segment_name("a", T0)
        content = os.urandom(3000)
        self.assertEqual(self.answered(self.sender(whole, content), iter([content]), 0)[0], 201)
        names = [ring.segment_name(track, T0 + at) for track in "va" for at in (300, 600)]
        data, senders = self.held(*names)
        began = time.monotonic()
        code, out, err = self.server("delete", "acme", *HOUR, "--yes")
        took = time.monotonic() - began
        self.assertGreater(took, self.PATIENCE - 0.1, "it waited for the recordings")
        self.assertLess(took, 3 * self.PATIENCE, "and not once for each of them")
        self.assertFalse(self.archive.path("acme", self.known.client, whole).exists())
        self.assertEqual(self.store.segments("acme"), [])
        [made] = self.store.deletions()
        self.assertGreater(made["unfinished"], 0)
        self.assertIn("jobos: 1 thing could not be removed yet", err)
        # The computer gets on with it, and the server takes none of it.
        for name, connection in senders.items():
            status, answer, _ = self.answered(connection, iter([data[2000:]]), 0)
            self.assertEqual((status, answer["complete"], answer.get("deleted")),
                             (200, True, True), name)
        deadline = time.monotonic() + 20
        while (made := self.store.deletions()[0])["state"] != "done":
            self.assertLess(time.monotonic(), deadline, made)
            time.sleep(0.05)
        self.assertEqual(self.archive.names("acme", self.known.client, 0, T0 + 86400), [])


class OldVideo(unittest.TestCase):
    """`retention.prune`, which the server does every hour."""

    def test_it_goes_past_a_recording_that_is_being_delivered(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store, archive = Store(Path(tmp.name) / "server.db"), Archive(tmp.name)
        self.addCleanup(store.close)
        store.add_job("acme", "Acme Ltd")
        client, _ = store.pair(store.invite("acme"), "laptop", "linux")
        names = [ring.segment_name("v", T0 + at) for at in (0, 300, 600)]
        for name in names:
            path = archive.path("acme", client.id, name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"film")
            store.record_segment(client.id, "acme", name, "v", ring.parse_name(name)[1], 4,
                                 sha(b"film"))
        has, over = threading.Event(), threading.Event()

        def delivers():
            with archive.locked(client.id, names[0]):
                has.set()
                over.wait(30)

        thread = threading.Thread(target=delivers)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(over.set)
        self.assertTrue(has.wait(10))
        goes = functools.partial(retention.prune, store, archive, 1, T0 + 10 * 86400)
        began = time.monotonic()
        with self.assertLogs("jobos.server", "WARNING") as said:
            self.assertEqual(goes(), (2, 8))
        self.assertLess(time.monotonic() - began, 10)
        self.assertIn(f"old video stays for now: {names[0]}", said.output[0])
        self.assertTrue(archive.path("acme", client.id, names[0]).exists())
        over.set()
        thread.join()
        self.assertEqual(goes(), (1, 4), "the next pass has it")

    def test_a_name_is_waited_for_no_longer_than_somebody_likes(self):
        archive = Archive(tempfile.gettempdir())
        with archive.locked("c_1", "one"), archive.locked("c_1", "one", patience=0):
            found = []

            def tries(name, patience):
                try:
                    with archive.locked("c_1", name, patience):
                        found.append(name)
                except TimeoutError as error:
                    found.append(str(error))

            for name in ("one", "another"):
                thread = threading.Thread(target=tries, args=(name, 0.1))
                thread.start()
                thread.join(10)
            self.assertEqual(found, ["it is being delivered at this moment", "another"])
        self.assertEqual(archive._locks, {}, "nothing is left of a name that nobody has")

    def test_who_waits_for_a_name_has_it_after_an_error_as_well(self):
        """Such as a deletion that waits while a piece of the recording is given up."""
        archive, found = Archive(tempfile.gettempdir()), []

        def waits():
            with contextlib.suppress(TimeoutError), archive.locked("c_1", "one", patience=20):
                found.append("one")

        thread = threading.Thread(target=waits)
        self.addCleanup(thread.join)
        with self.assertRaises(LookupError), archive.locked("c_1", "one"):
            thread.start()
            deadline = time.monotonic() + 10
            while archive._locks["c_1", "one"][1] < 2 and time.monotonic() < deadline:
                time.sleep(0.01)
            raise LookupError
        thread.join(10)
        self.assertEqual(found, ["one"])


class NoSuchDay(Case):
    """A recording is shown by the clock of its job and with the days around it. One of the last day
    of the year 9999 was taken, and no timeline of the job could be printed from then on. Windows
    has no day before 1970 and none after the year 3000."""

    def test_a_recording_of_a_day_that_not_every_system_has_is_refused_as_any_odd_name(self):
        for name in ("v-99991231T235959.mkv", "v-30000101T000000.mkv", "v-19691231T235959.mkv",
                     "a-00010101T000000.mkv"):
            with self.subTest(name):
                status, answer, _ = self.answered(self.sender(name, b"film"), iter([b"film"]), 0)
                self.assertEqual((status, answer["error"]), (400, "bad_name"))

    def test_of_the_others_every_clock_has_the_day(self):
        for name in ("v-29991231T235959.mkv", "v-19700101T000000.mkv"):
            self.assertEqual(self.answered(self.sender(name, b"film"), iter([b"film"]), 0)[0], 201)
        for zone in ("Pacific/Kiritimati", "Etc/GMT+12", "UTC"):
            with self.subTest(zone):
                self.store.job_settings.change("acme", {"zone": zone}, "command")
                code, out, err = self.server("timeline", "acme")
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(out.count("laptop"), 2, out)


if __name__ == "__main__":
    unittest.main()
