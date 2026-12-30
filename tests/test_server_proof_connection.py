"""The connection over which a listener shows that it holds the owner token. The token goes over
that one alone: the server can end right after its answer, and whoever has its port by then has
shown nothing. And the proof has its time in all, so that a listener which sends a byte now and then
holds nobody up.
"""

import contextlib
import http.client
import io
import os
import select
import socket
import threading
import time
import types
from unittest import mock

from jobos import files, proof, setup
from jobos.client import api, deletions, pairing
from jobos.server import cli, page, passes, run, running
from jobos.server.archive import Archive
from tests.proof_stand_in import StandIn, holder
from tests.test_server_running import Case

TOKEN = "the-owner-token-of-these-tests"
PROOF = ("GET", "/v1/owner/proof")


class Asks(Case):
    def setUp(self):
        super().setUp()
        files.write_atomic(self.dirs.config / "owner-token", TOKEN + "\n", private=True)
        self.assertEqual(run.owner_token(self.dirs), TOKEN)

    def named(self, port):
        """Have the state file of this home name a listener as its running server."""
        files.write_json(self.dirs.state / "server.json", {
            "pid": os.getpid(), "host": "127.0.0.1", "port": port})


class OneConnection(Asks):
    """Whatever sends the owner token to a listener that has shown that it holds it."""

    def stops(self, port):
        self.named(port)
        with mock.patch.object(running, "STOP_SECONDS", 0.1):
            return running.stop(self.dirs)

    def deletes(self, port):
        self.named(port)
        return cli._deletion(self.dirs, "acme", {"dry": True})

    def opens(self, port):
        return page.address("127.0.0.1", port, TOKEN)

    def passes(self, port):
        return passes.Context("stand-in", {}, None, Archive(self.tmp), "ffmpeg",
                              f"http://127.0.0.1:{port}", TOKEN).request("GET", "/v1/owner/jobs")

    def sets_up(self, port):
        flow = types.SimpleNamespace(
            dirs=self.dirs, url=f"http://127.0.0.1:{port}", slug="acme", new_job=None, name=None,
            terminal=types.SimpleNamespace(say=lambda words: None))
        with mock.patch.object(setup.client_cli, "_join", return_value=1), \
                contextlib.redirect_stderr(io.StringIO()):
            return setup.Setup.pair(flow, None)

    WAYS = {"jobos server stop": (stops, "/v1/owner/stop"),
            "jobos server delete": (deletes, "/v1/owner/jobs/acme/deletions"),
            "jobos server page": (opens, "/v1/owner/page-ticket"),
            "jobos setup": (sets_up, "/v1/owner/invites"),
            "a pass": (passes, "/v1/owner/jobs")}

    def test_the_token_goes_over_the_connection_of_the_proof(self):
        for name, (does, path) in self.WAYS.items():
            with self.subTest(name):
                stand_in = StandIn(self, holder(TOKEN), other=lambda method, path: (
                    201, {"ticket": "a-ticket", "code": "a-code", "work": [], "replies": []}))
                try:
                    does(self, stand_in.port)
                except running.Refused:
                    pass        # it says 201 to the request to end
                asked = [(way[1], over, "authorization" in way[2])
                         for way, over in zip(stand_in.asked, stand_in.over)
                         if way[1] != "/v1/health"]
                [one] = {over for _, over, _ in asked}
                self.assertEqual(asked, [(PROOF[1], one, False), (path, one, True)])

    def test_a_server_that_ends_after_its_proof_is_not_followed_by_whoever_has_its_port(self):
        """Here the listener ends the connection, and what comes over another one is somebody
        else's."""
        said = {"jobos server page": "did not answer the request",
                "jobos server delete": "gave no answer", "a pass": "nothing answers at"}
        for name, (does, _) in self.WAYS.items():
            with self.subTest(name):
                stand_in = StandIn(self, holder(TOKEN), keeps=False)
                try:
                    self.assertIs(does(self, stand_in.port), False, "it has not been done")
                except (ValueError, passes.RequestError) as error:
                    self.assertIn(said[name], str(error))
                self.assertEqual(set(stand_in.requests()) - {("GET", "/v1/health")}, {PROOF})
                self.assertEqual(stand_in.credentials(), [])


class InAll(Asks):
    """`proof.SECONDS`, which is shorter here."""

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(proof, "SECONDS", 0.6))

    def trickles(self, says=b"HTTP/1.1 200 OK\r\nContent-Length: 77\r\n\r\n", every=0.1,
                 again=b""):
        """The port of a listener that sends `says` a byte at a time and then `again` for as long as
        somebody listens."""
        over = threading.Event()
        listener = socket.create_server(("127.0.0.1", 0))

        def sends():
            while True:
                try:
                    peer, _ = listener.accept()
                except OSError:
                    return
                with peer:
                    try:
                        for at in range(len(says)):
                            peer.sendall(says[at:at + 1])
                            if over.wait(every):
                                return
                        while again and not over.is_set():
                            peer.sendall(again)
                    except OSError:
                        pass

        thread = threading.Thread(target=sends)
        thread.start()

        def ends():
            over.set()
            with socket.socket() as last:       # or it waits for the next one
                last.connect_ex(listener.getsockname())
            listener.close()
            thread.join(10)

        self.addCleanup(ends)
        return listener.getsockname()[1]

    def took(self, does):
        began = time.monotonic()
        found = does()
        return found, time.monotonic() - began

    def test_a_listener_that_sends_a_byte_now_and_then_has_shown_nothing(self):
        answer = b"HTTP/1.1 200 OK\r\nContent-Length: 77\r\n\r\n"
        for name, port in {
                "a byte at a time": self.trickles(),
                "with the body alone": self.trickles(b"", again=answer[:40] + b"x" * 40),
                "interim answers without an end": self.trickles(
                    b"", again=b"HTTP/1.1 100 Continue\r\n\r\n")}.items():
            with self.subTest(name):
                shown, took = self.took(lambda: running.holds_token("127.0.0.1", port, TOKEN))
                self.assertIs(shown, False)
                self.assertLess(took, 5)

    def test_what_comes_after_its_time_is_not_read(self):
        """Where there is always something to read, no waiting ends it."""
        with socket.create_server(("127.0.0.1", 0)) as listener, \
                mock.patch.object(proof, "SECONDS", 0.0):
            connection = http.client.HTTPConnection(*listener.getsockname(), timeout=5)
            self.addCleanup(connection.close)
            connection.connect()
            peer, _ = listener.accept()
            with peer:
                peer.sendall(b"HTTP/1.1 100 Continue\r\n\r\n" * 50)
                self.assertTrue(select.select([connection.sock], [], [], 5)[0])
                self.assertRaises(TimeoutError, proof.shown, connection, TOKEN)

    def test_the_recorder_takes_it_for_another_program(self):
        """And `jobos client delete` goes on to what is on this computer."""
        port = self.trickles()
        url = f"http://127.0.0.1:{port}"
        for seconds in (30.0, deletions.LOOK_SECONDS):
            server = api.Api(url, "a pairing's", seconds, own=lambda: TOKEN)
            self.addCleanup(server.close)
            self.assertRaises(api.Stranger, server.status, {})
        known = pairing.Pairing(url, "c_1", "a pairing's", {"slug": "acme", "name": "Acme"})
        with mock.patch.object(proof, "of_pairing", return_value=lambda: TOKEN):
            found, took = self.took(lambda: deletions.look(self.dirs, known, 0, 60))
        self.assertIsInstance(found.silent, api.Stranger)
        self.assertLess(took, 5)

    def test_one_that_says_nothing_does_not_answer(self):
        """It can be the server, which has no time. It is no other program for that."""
        with socket.create_server(("127.0.0.1", 0)) as silent:
            server = api.Api(f"http://127.0.0.1:{silent.getsockname()[1]}", "a pairing's",
                             own=lambda: TOKEN)
            self.addCleanup(server.close)
            began = time.monotonic()
            with self.assertRaises(api.Unreachable) as away:
                server.status({})
            self.assertNotIsInstance(away.exception, api.Stranger)
            self.assertLess(time.monotonic() - began, 5)

    def test_what_is_asked_after_the_proof_has_the_time_of_its_own(self):
        """The bound is that of the proof alone. A deletion takes the server some minutes."""
        def slow(method, path):
            time.sleep(1.0)
            return 200, {"ok": True}

        stand_in = StandIn(self, holder(TOKEN), other=slow)
        connection = running.connected("127.0.0.1", stand_in.port, TOKEN, 20.0)
        self.addCleanup(connection.close)
        self.assertEqual(connection.sock.gettimeout(), 20.0)
        for _ in range(2):
            connection.request("GET", "/v1/owner/jobs")
            self.assertEqual(connection.getresponse().read(), b'{"ok": true}')
        server = api.Api(f"http://127.0.0.1:{stand_in.port}", "a pairing's", 20.0,
                         own=lambda: TOKEN)
        self.addCleanup(server.close)
        self.assertEqual(server.status({}), {"ok": True})
        self.assertEqual(server._connection.sock.gettimeout(), 20.0)

    def test_the_time_of_each_byte_counts_as_before(self):
        """A connection that waits for less than the proof has in all."""
        with socket.create_server(("127.0.0.1", 0)) as silent, \
                mock.patch.object(proof, "SECONDS", 30.0):
            connection = http.client.HTTPConnection(*silent.getsockname(), timeout=0.2)
            self.addCleanup(connection.close)
            connection.connect()
            began = time.monotonic()
            self.assertRaises(TimeoutError, proof.shown, connection, TOKEN)
            self.assertLess(time.monotonic() - began, 10)
            self.assertEqual(connection.sock.gettimeout(), 0.2)
