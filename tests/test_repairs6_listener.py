"""What the server's log holds of a connection that says nothing.

A browser keeps a connection open after its last request, and the listener gives such a
connection up when nothing has arrived on it for a while. The standard library's handler
reports that in a line of its own words, which reads like a failure and is none. These
tests hold that the server writes no line for it, and that what the standard library
reports otherwise still reaches the log.
"""

import http.client
import json
import logging
import socket
import tempfile
import threading
import unittest
from pathlib import Path

from jobos.server.app import Service, make_server
from jobos.server.archive import Archive
from jobos.server.store import Store

GIVEN_UP = 0.3
"""After how many seconds of silence the listener of a test gives a connection up."""

HEALTH = b"GET /v1/health HTTP/1.1\r\nHost: server\r\n\r\n"


class Silence(unittest.TestCase):
    """A real listener on a free loopback port that gives a silent connection up early."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        store = Store(root / "server.db")
        self.addCleanup(store.close)
        self.server = make_server(Service(store, Archive(root), "owner-token-for-tests"))
        self.addCleanup(self.server.server_close)
        # The handlers of this listener alone: every listener has a class of its own.
        self.server.RequestHandlerClass.timeout = GIVEN_UP
        thread = threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(self.server.shutdown)

    def peer(self):
        """A connection to the listener, and its own end as the log names it."""
        peer = socket.create_connection(self.server.server_address[:2], timeout=60)
        self.addCleanup(peer.close)
        return peer, peer.getsockname()[0]

    def until_closed(self, peer):
        """Wait until the listener has closed the connection. What it sent before that."""
        sent = b""
        while True:
            piece = peer.recv(65536)
            if not piece:
                return sent
            sent += piece

    def test_a_connection_that_says_nothing_is_given_up_without_a_line(self):
        with self.assertNoLogs("jobos.server", logging.INFO):
            peer, _ = self.peer()
            self.assertEqual(self.until_closed(peer), b"")

    def test_a_connection_that_was_kept_open_leaves_the_line_of_its_request_alone(self):
        """As a browser's does that asked for something and then for nothing more."""
        with self.assertLogs("jobos.server", logging.INFO) as logs:
            peer, name = self.peer()
            peer.sendall(HEALTH)
            answer = http.client.HTTPResponse(peer)
            answer.begin()
            self.assertEqual((answer.status, json.loads(answer.read())["ok"]), (200, True))
            self.assertEqual(self.until_closed(peer), b"")
        self.assertEqual([record.getMessage() for record in logs.records],
                         [f'{name} "GET /v1/health HTTP/1.1" 200 -'])

    def test_a_request_that_falls_silent_in_its_head_leaves_no_line_either(self):
        """The handler writes nothing for a peer that falls silent in the middle of a
        request's body, and there is as little to say of one that stops earlier."""
        for said in (b"GET /v1/hea", HEALTH[:-2]):
            with self.subTest(said=said), self.assertNoLogs("jobos.server", logging.INFO):
                peer, _ = self.peer()
                peer.sendall(said)
                self.assertEqual(self.until_closed(peer), b"")

    def test_a_request_that_the_listener_cannot_serve_still_leaves_its_lines(self):
        """What the standard library reports besides a silent connection stays: here a
        method that the server does not have."""
        with self.assertLogs("jobos.server", logging.INFO) as logs:
            peer, name = self.peer()
            peer.sendall(HEALTH.replace(b"GET", b"DELETE"))
            self.assertTrue(self.until_closed(peer).startswith(b"HTTP/1.1 501 "))
        written = [record.getMessage() for record in logs.records]
        self.assertEqual(len(written), 2, written)
        reported, asked = written
        self.assertTrue(reported.startswith(f"{name} code 501, message "), reported)
        self.assertIn("DELETE", reported)
        self.assertEqual(asked, f'{name} "DELETE /v1/health HTTP/1.1" 501 -')


if __name__ == "__main__":
    unittest.main()
