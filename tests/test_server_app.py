import contextlib
import hashlib
import http.client
import io
import json
import logging
import os
import socket
import struct
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos import ring
from jobos.server import app, retention, timeline
from jobos.server.app import Refusal, Service, make_server
from jobos.server.archive import Archive
from jobos.server.store import Store

NAME = "v-20260314T101500.mkv"
T0 = 1773483300  # 2026-03-14 10:15:00 UTC, the start of a period and of the segment NAME
OWNER = "owner-token-for-tests"


def sha(data):
    return hashlib.sha256(data).hexdigest()


class ListenerCase(unittest.TestCase):
    """A real listener on a free loopback port, with records and archive in a temporary place."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = Store(self.root / "server.db")
        self.addCleanup(self.store.close)
        self.archive = Archive(self.root)
        self.service = Service(self.store, self.archive, OWNER)
        self.server = make_server(self.service)
        self.addCleanup(self.server.server_close)
        thread = threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(self.server.shutdown)
        self.host, self.port = self.server.server_address[:2]
        self.store.add_job("acme", "Acme Ltd")

    def ask(self, method, path, body=None, token=None, headers=None, connection=None):
        """One request. Returns `(status, answer)`."""
        headers = dict(headers or {})
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if isinstance(body, dict):
            body = json.dumps(body).encode()
        own = connection is None
        connection = connection or http.client.HTTPConnection(self.host, self.port, timeout=10)
        try:
            connection.request(method, path, body=body, headers=headers)
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            if own:
                connection.close()

    def paired(self, job="acme", name="laptop"):
        status, answer = self.ask("POST", "/v1/pair", {
            "code": self.store.invite(job), "name": name, "system": "linux"})
        self.assertEqual(status, 201, answer)
        return answer["client"], answer["token"]

    def put(self, token, data, first=None, total=None, digest=None, name=NAME, piece=None,
            connection=None, ended=None):
        total = len(data) if total is None else total
        piece = data if piece is None else piece
        if first is None:
            content_range = f"bytes */{total}"
        else:
            content_range = f"bytes {first}-{first + len(piece) - 1}/{total}"
        headers = {"Content-Range": content_range, "X-JobOS-SHA256": digest or sha(data)}
        if ended is not None:
            headers["X-JobOS-Ended"] = str(ended)
        return self.ask("PUT", f"/v1/segments/{name}", body=piece if first is not None else b"",
                        token=token, connection=connection, headers=headers)


class Listening(ListenerCase):
    def test_a_listener_is_made_without_a_question_to_the_resolver(self):
        """`HTTPServer` has the resolver name the address it binds, for an attribute that
        nothing here reads. Until the resolver has answered, the server does not listen."""
        asked = AssertionError("the resolver was asked")
        with mock.patch.object(socket, "getfqdn", side_effect=asked), \
                mock.patch.object(socket, "gethostbyaddr", side_effect=asked):
            server = make_server(self.service)
        self.addCleanup(server.server_close)
        self.assertEqual((server.server_name, server.server_port), server.server_address[:2])
        self.assertTrue(server.daemon_threads)

    def test_an_answer_is_sent_without_waiting_for_the_other_side(self):
        """The head of an answer and its body are two writes. With Nagle's algorithm the second one
        waits until the other side has acknowledged the first, and a computer puts that off by
        40 milliseconds on a connection that is kept."""
        handler, seen = self.server.RequestHandlerClass, []
        handle = handler._handle

        def watched(self, method):
            seen.append(self.connection.getsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY) != 0)
            handle(self, method)

        connection = http.client.HTTPConnection(self.host, self.port, timeout=10)
        self.addCleanup(connection.close)
        with mock.patch.object(handler, "_handle", watched):
            for _ in range(2):
                self.assertEqual(self.ask("GET", "/v1/health", connection=connection)[0], 200)
        self.assertEqual(seen, [True, True])

    def test_on_windows_a_listener_takes_its_address_for_itself_alone(self):
        """Windows lets a second program bind an address that is in use, where the first one
        asked for reuse. Two servers would then answer on one port, each some of the time."""
        self.assertEqual(app.socket_options("nt"), [(socket.SOL_SOCKET, app.EXCLUSIVE, 1)])
        self.assertNotEqual(app.EXCLUSIVE, socket.SO_REUSEADDR)

    def test_elsewhere_a_listener_asks_for_reuse_so_that_a_restart_need_not_wait(self):
        self.assertEqual(app.socket_options("posix"),
                         [(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)])

    def test_a_listener_sets_the_options_of_its_system_itself(self):
        server = make_server(self.service)
        self.addCleanup(server.server_close)
        self.assertIs(app.Listener.allow_reuse_address, False)
        wanted = app.socket_options(os.name)
        self.assertEqual(len(wanted), 1)
        for level, name, value in wanted:
            self.assertEqual(server.socket.getsockopt(level, name) != 0, value != 0)

    def test_a_second_listener_on_the_address_of_one_that_listens_is_refused(self):
        first = make_server(self.service)
        self.addCleanup(first.server_close)
        with self.assertRaises(OSError):
            make_server(self.service, *first.server_address[:2]).server_close()


class Errors(ListenerCase):
    """What is left of a request whose handler ended by an error: lines in the log, and
    nothing that is printed around it."""

    def peer(self):
        """A connection to the listener, and its own end as the listener names it."""
        peer = socket.create_connection((self.host, self.port), timeout=60)
        self.addCleanup(peer.close)
        return peer, "%s:%s" % peer.getsockname()[:2]

    def until(self, holds, seconds=60):
        """Wait until `holds()` is true, for a minute at most. What it says then."""
        deadline = time.monotonic() + seconds
        while not holds() and time.monotonic() < deadline:
            time.sleep(0.02)
        return holds()

    def ended_by(self, error, peer=("192.0.2.7", 50000)):
        """What the listener leaves of a request of `peer` whose handler ended by `error`,
        asked as `socketserver` asks: while the error is handled. The records of the log
        about it, and what was printed."""
        printed = io.StringIO()
        with self.assertLogs("jobos.server", "INFO") as logs, \
                contextlib.redirect_stderr(printed):
            try:
                raise error
            except Exception:
                self.server.handle_error(None, peer)
        return logs.records, printed.getvalue()

    def test_a_peer_that_resets_its_connection_leaves_one_line_and_no_traceback(self):
        peer, name = self.peer()
        printed = io.StringIO()

        def about():
            return [record for record in logs.records if name in record.getMessage()]

        with self.assertLogs("jobos.server", "INFO") as logs, \
                contextlib.redirect_stderr(printed):
            # One request is answered first, so the listener is known to read this
            # connection when it is reset.
            peer.sendall(b"GET /v1/health HTTP/1.1\r\nHost: server\r\n\r\n")
            answer = http.client.HTTPResponse(peer)
            answer.begin()
            self.assertEqual((answer.status, json.loads(answer.read())["ok"]), (200, True))
            peer.sendall(b"GET /v1/hea")       # half a request, and then a reset
            linger = struct.pack("hh" if os.name == "nt" else "ii", 1, 0)
            peer.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, linger)
            peer.close()
            self.until(lambda: about() or printed.getvalue())
        self.assertEqual(printed.getvalue(), "", "it was printed around the log")
        found = about()
        self.assertEqual([(record.levelno, record.exc_info) for record in found],
                         [(logging.INFO, None)], logs.output)
        self.assertEqual(found[0].getMessage(),
                         f"the connection from {name} broke off (ConnectionResetError)")

    def test_a_fault_of_the_server_leaves_its_traceback_in_the_log(self):
        peer, name = self.peer()
        printed = io.StringIO()
        with mock.patch.object(app.Handler, "do_GET",
                               side_effect=RuntimeError("the handler failed")), \
                self.assertLogs("jobos.server", "INFO") as logs, \
                contextlib.redirect_stderr(printed):
            peer.sendall(b"GET /v1/health HTTP/1.1\r\nHost: server\r\n\r\n")
            # The listener closes the connection once it has noted the error.
            self.assertEqual(peer.recv(1024), b"", "a request that failed was answered")
        self.assertEqual(printed.getvalue(), "", "it was printed around the log")
        found = [record for record in logs.records if name in record.getMessage()]
        self.assertEqual([record.levelno for record in found], [logging.ERROR], logs.output)
        self.assertEqual(found[0].getMessage(), f"a request from {name} failed")
        self.assertIsNotNone(found[0].exc_info, "the log has no traceback of it")
        self.assertIsInstance(found[0].exc_info[1], RuntimeError)
        written = "\n".join(logs.output)
        self.assertIn("Traceback (most recent call last):", written)
        self.assertIn("RuntimeError: the handler failed", written)

    def test_every_way_in_which_a_peer_ends_a_connection_is_one_line(self):
        for error in (ConnectionResetError(104, "Connection reset by peer"),
                      BrokenPipeError(32, "Broken pipe"), ConnectionAbortedError("aborted"),
                      TimeoutError("timed out")):
            with self.subTest(error=error):
                found, printed = self.ended_by(error)
                self.assertEqual(printed, "")
                self.assertEqual([(record.levelno, record.exc_info) for record in found],
                                 [(logging.INFO, None)])
                self.assertEqual(found[0].getMessage(), "the connection from 192.0.2.7:50000 "
                                                        f"broke off ({type(error).__name__})")

    def test_any_other_error_is_a_fault_of_the_server(self):
        """Among them the errors of the system that no peer causes, as a disk that is
        full."""
        for error in (OSError(28, "No space left on device"), ValueError("a fault"),
                      KeyError("a fault")):
            with self.subTest(error=error):
                found, printed = self.ended_by(error)
                self.assertEqual(printed, "")
                self.assertEqual([record.levelno for record in found], [logging.ERROR])
                self.assertIsNotNone(found[0].exc_info, "the log has no traceback of it")
                self.assertIs(found[0].exc_info[1], error)
                self.assertEqual(found[0].getMessage(), "a request from 192.0.2.7:50000 failed")


class Pairing(ListenerCase):
    def test_health_needs_no_token(self):
        status, answer = self.ask("GET", "/v1/health")
        self.assertEqual((status, answer["ok"]), (200, True))

    def test_a_code_gives_a_token_that_reports_status(self):
        client, token = self.paired()
        status, answer = self.ask("POST", "/v1/status", {"recorder": {"state": "recording"}},
                                  token=token)
        self.assertEqual(status, 200, answer)
        self.assertEqual(answer["job"], {"slug": "acme", "name": "Acme Ltd"})
        self.assertEqual(self.store.client(client).status, {"recorder": {"state": "recording"}})

    def test_a_wrong_code_is_refused(self):
        status, answer = self.ask("POST", "/v1/pair", {"code": "AAAA-AAAA-AAAA", "name": "x",
                                                       "system": "linux"})
        self.assertEqual((status, answer["error"]), (403, "bad_code"))

    def test_without_a_token_nothing_is_reported_or_stored(self):
        for token in (None, "wrong"):
            status, answer = self.ask("POST", "/v1/status", {}, token=token)
            self.assertEqual((status, answer["error"]), (401, "unauthorized"))
            status, answer = self.put(token, b"data", first=0)
            self.assertEqual((status, answer["error"]), (401, "unauthorized"))
        self.assertFalse((self.root / "incoming").exists())

    def test_a_token_counts_only_as_a_bearer_token(self):
        _, token = self.paired()
        status, answer = self.ask("POST", "/v1/status", {},
                                  headers={"Authorization": f"Basic {token}"})
        self.assertEqual((status, answer["error"]), (401, "unauthorized"))

    def test_a_revoked_client_is_told_so(self):
        client, token = self.paired()
        self.store.revoke(client)
        status, answer = self.ask("POST", "/v1/status", {}, token=token)
        self.assertEqual((status, answer["error"]), (410, "revoked"))
        status, answer = self.put(token, b"data", first=0)
        self.assertEqual((status, answer["error"]), (410, "revoked"))


    def test_a_client_that_leaves_is_refused_from_then_on(self):
        client, token = self.paired()
        status, answer = self.ask("POST", "/v1/leave", {}, token=token)
        self.assertEqual((status, answer), (200, {"ok": True}))
        self.assertIsNotNone(self.store.client(client).left_at)
        for again in (lambda: self.ask("POST", "/v1/status", {}, token=token),
                      lambda: self.put(token, b"data", first=0),
                      lambda: self.ask("POST", "/v1/leave", {}, token=token)):
            status, answer = again()
            self.assertEqual((status, answer.get("error")), (410, "left"))
        self.assertFalse((self.root / "incoming").exists())
        _, answer = self.ask("GET", "/v1/owner/clients", token=OWNER)
        self.assertEqual([(found["id"], found["left_at"]) for found in answer["clients"]],
                         [(client, self.store.client(client).left_at)])

    def test_a_client_ends_no_pairing_but_its_own(self):
        client, token = self.paired()
        other, other_token = self.paired(name="desktop")
        for wrong in (None, "wrong", OWNER):
            status, answer = self.ask("POST", "/v1/leave", {}, token=wrong)
            self.assertEqual((status, answer.get("error")), (401, "unauthorized"))
        status, _ = self.ask("POST", "/v1/leave", token=other_token)   # a body is not needed
        self.assertEqual(status, 200)
        self.assertIsNone(self.store.client(client).left_at)
        self.assertEqual(self.ask("POST", "/v1/status", {}, token=token)[0], 200)
        self.store.revoke(client)
        status, answer = self.ask("POST", "/v1/leave", {}, token=token)
        self.assertEqual((status, answer.get("error")), (410, "revoked"))
        self.assertIsNone(self.store.client(client).left_at)


class Delivery(ListenerCase):
    def setUp(self):
        super().setUp()
        self.client, self.token = self.paired()
        self.data = bytes(range(256)) * 64

    def stored(self):
        return self.archive.path("acme", self.client, NAME)

    def test_a_segment_sent_whole_is_archived_and_indexed(self):
        status, answer = self.put(self.token, self.data, first=0)
        self.assertEqual((status, answer), (201, {"complete": True, "received": len(self.data)}))
        self.assertEqual(self.stored().read_bytes(), self.data)
        row = self.store.segment(self.client, NAME)
        self.assertEqual((row["job"], row["track"], row["bytes"], row["sha256"]),
                         ("acme", "v", len(self.data), sha(self.data)))

    def test_a_segment_sent_in_pieces_over_one_connection(self):
        connection = http.client.HTTPConnection(self.host, self.port, timeout=10)
        self.addCleanup(connection.close)
        status, answer = self.put(self.token, self.data, connection=connection)
        self.assertEqual((status, answer), (200, {"complete": False, "received": 0}))
        status, answer = self.put(self.token, self.data, first=0, piece=self.data[:5000],
                                  connection=connection)
        self.assertEqual((status, answer), (202, {"complete": False, "received": 5000}))
        status, answer = self.put(self.token, self.data, first=5000, piece=self.data[5000:],
                                  connection=connection)
        self.assertEqual(status, 201, answer)
        self.assertEqual(self.stored().read_bytes(), self.data)

    def test_a_piece_out_of_step_learns_where_to_continue(self):
        self.put(self.token, self.data, first=0, piece=self.data[:5000])
        status, answer = self.put(self.token, self.data, first=9000, piece=self.data[9000:])
        self.assertEqual((status, answer["error"], answer["received"]), (409, "out_of_step", 5000))
        status, answer = self.put(self.token, self.data)
        self.assertEqual(answer["received"], 5000)
        status, answer = self.put(self.token, self.data, first=5000, piece=self.data[5000:])
        self.assertEqual(status, 201, answer)

    def test_a_segment_the_server_has_is_not_sent_again(self):
        self.put(self.token, self.data, first=0)
        status, answer = self.put(self.token, self.data)
        self.assertEqual((status, answer), (200, {"complete": True, "received": len(self.data)}))
        status, answer = self.put(self.token, self.data, first=0)
        self.assertEqual((status, answer["complete"]), (200, True))

    def test_a_segment_whose_archived_file_is_gone_is_not_acknowledged_and_is_taken_again(self):
        """The records hold the segment and the archive does not, as after a disk that was
        restored or a file that was removed by hand. A client deletes its copy when it is
        told that the server has the segment, and that copy is the only one."""
        self.put(self.token, self.data, first=0, ended=T0 + 170)
        first = self.store.segment(self.client, NAME)
        self.stored().unlink()
        status, answer = self.put(self.token, self.data)
        self.assertEqual((status, answer), (200, {"complete": False, "received": 0}),
                         "the question is answered from the state of the upload")
        self.store.clock = lambda: first["received_at"] + 60
        status, answer = self.put(self.token, self.data, first=0, ended=T0 + 180)
        self.assertEqual((status, answer), (201, {"complete": True, "received": len(self.data)}),
                         "the piece is taken, and not answered from the records")
        self.assertEqual(self.stored().read_bytes(), self.data)
        row = self.store.segment(self.client, NAME)
        self.assertEqual((row["received_at"], row["ended"], row["pruned_at"]),
                         (first["received_at"] + 60, T0 + 180, None),
                         "the row is that of the second delivery, and in force")
        status, answer = self.put(self.token, self.data)
        self.assertEqual((status, answer), (200, {"complete": True, "received": len(self.data)}))

    def test_a_segment_whose_archived_file_has_another_size_is_not_acknowledged(self):
        self.put(self.token, self.data, first=0)
        for left in (self.data[:-1], self.data + b"more", b""):
            self.stored().write_bytes(left)
            status, answer = self.put(self.token, self.data)
            self.assertEqual((status, answer), (200, {"complete": False, "received": 0}),
                             len(left))
            status, answer = self.put(self.token, self.data, first=0)
            self.assertEqual(status, 201, answer)
            self.assertEqual(self.stored().read_bytes(), self.data)
            self.assertIsNone(self.store.segment(self.client, NAME)["pruned_at"])

    def left_in_the_part(self, data):
        """Leave `data` as what has arrived of the segment, the way a request leaves it that
        ended after it had written its bytes and before the segment was finished."""
        self.archive.append(self.client, NAME, sha(self.data), 0, len(self.data),
                            io.BytesIO(data), len(data))

    def test_a_question_finishes_an_upload_that_holds_every_byte(self):
        """The request that brought the last piece ended before the segment was archived.
        The client has nothing left to send, so all it can do is ask."""
        self.left_in_the_part(self.data)
        self.assertFalse(self.stored().exists())
        self.assertIsNone(self.store.segment(self.client, NAME))
        status, answer = self.put(self.token, self.data, ended=T0 + 170)
        self.assertEqual((status, answer), (201, {"complete": True, "received": len(self.data)}),
                         "as the last piece is answered")
        self.assertEqual(self.stored().read_bytes(), self.data)
        row = self.store.segment(self.client, NAME)
        self.assertEqual((row["job"], row["track"], row["start"], row["bytes"], row["sha256"]),
                         ("acme", "v", T0, len(self.data), sha(self.data)))
        self.assertEqual(row["ended"], T0 + 170, "the end that the question reported")
        self.assertEqual(self.archive.received(self.client, NAME, sha(self.data)), 0)
        status, answer = self.put(self.token, self.data)
        self.assertEqual((status, answer), (200, {"complete": True, "received": len(self.data)}),
                         "from then on the server has the segment")

    def test_a_question_about_every_byte_of_other_bytes_is_answered_as_their_last_piece_is(self):
        damaged = b"X" + self.data[1:]
        refused = self.put(self.token, self.data, first=0, piece=damaged)
        self.assertEqual((refused[0], refused[1]["error"]), (422, "checksum"))
        self.left_in_the_part(damaged)
        self.assertEqual(self.put(self.token, self.data, ended=T0 + 170), refused)
        self.assertFalse(self.stored().exists())
        self.assertIsNone(self.store.segment(self.client, NAME))
        # What arrived is dropped, as after the piece, and the segment is taken from its start.
        status, answer = self.put(self.token, self.data)
        self.assertEqual((status, answer), (200, {"complete": False, "received": 0}))
        status, _ = self.put(self.token, self.data, first=0)
        self.assertEqual(status, 201)
        self.assertEqual(self.stored().read_bytes(), self.data)

    def test_a_question_about_an_upload_that_lacks_bytes_finishes_nothing(self):
        size = len(self.data)
        status, answer = self.put(self.token, self.data, ended=T0 + 170)
        self.assertEqual((status, answer), (200, {"complete": False, "received": 0}))
        self.left_in_the_part(self.data[:-1])
        status, answer = self.put(self.token, self.data, ended=T0 + 170)
        self.assertEqual((status, answer), (200, {"complete": False, "received": size - 1}))
        self.assertFalse(self.stored().exists())
        self.assertIsNone(self.store.segment(self.client, NAME))
        status, answer = self.put(self.token, self.data, first=size - 1, piece=self.data[-1:])
        self.assertEqual((status, answer), (201, {"complete": True, "received": size}))

    def test_a_question_about_another_size_than_the_upload_holds_finishes_nothing(self):
        self.left_in_the_part(self.data)
        size = len(self.data)
        for total in (size - 1, size + 1):
            status, answer = self.put(self.token, self.data, total=total)
            self.assertEqual((status, answer), (200, {"complete": False, "received": size}), total)
        self.assertFalse(self.stored().exists())
        self.assertIsNone(self.store.segment(self.client, NAME))

    def test_a_question_about_a_segment_of_no_bytes_finishes_nothing(self):
        """Nothing has arrived, and nothing is all there is: that is no upload to finish."""
        status, answer = self.put(self.token, b"")
        self.assertEqual((status, answer), (200, {"complete": False, "received": 0}))
        self.assertEqual(self.store.segments("acme"), [])

    def test_damaged_bytes_are_refused_and_a_second_try_works(self):
        damaged = b"X" + self.data[1:]
        status, answer = self.put(self.token, self.data, first=0, piece=damaged)
        self.assertEqual((status, answer["error"], answer["received"]), (422, "checksum", 0))
        self.assertFalse(self.stored().exists())
        self.assertIsNone(self.store.segment(self.client, NAME))
        status, _ = self.put(self.token, self.data, first=0)
        self.assertEqual(status, 201)

    def test_a_changed_file_replaces_the_one_sent_before(self):
        self.put(self.token, self.data, first=0)
        longer = self.data + b"grown"
        status, answer = self.put(self.token, longer)
        self.assertEqual(answer, {"complete": False, "received": 0})
        status, _ = self.put(self.token, longer, first=0)
        self.assertEqual(status, 201)
        self.assertEqual(self.stored().read_bytes(), longer)
        self.assertEqual(self.store.segment(self.client, NAME)["bytes"], len(longer))

    def arrived(self):
        """The uploads that are not finished, each by its name and the beginning of its digest."""
        return sorted(path.name.removesuffix(".part")
                      for path in (self.root / "incoming").rglob("*.part"))

    def part(self, data, name=NAME):
        return f"{name}.{sha(data)[:16]}"

    def test_a_segment_that_was_placed_leaves_no_unfinished_upload_of_its_name(self):
        """A file that changed while it was sent is sent anew with another digest, and nobody goes
        on with what had arrived of the first try. The uploads of other names and of other
        computers stay, and until the segment is in its place so do those of its own name."""
        first, second, sound = b"a first try", b"a second one", "a-20260314T101500.mkv"
        _other, token = self.paired(name="desk")
        for whose, data, name in ((self.token, first, NAME), (self.token, second, NAME),
                                  (self.token, first, sound), (token, second, NAME)):
            self.put(whose, data, first=0, piece=data[:5], name=name)
        self.put(self.token, self.data, first=0, piece=self.data[:5000])
        before = sorted([self.part(first), self.part(second), self.part(first, sound),
                         self.part(second), self.part(self.data)])
        self.assertEqual(self.arrived(), before)
        self.put(self.token, self.data)
        self.assertEqual(self.arrived(), before, "a question finishes nothing here")
        status, _ = self.put(self.token, self.data, first=5000, piece=self.data[5000:])
        self.assertEqual(status, 201)
        self.assertEqual(self.arrived(), sorted([self.part(first, sound), self.part(second)]))
        self.assertEqual(self.archive.received(self.client, NAME, sha(second)), 0,
                         "the one that is left is the other computer's")

    def test_nor_does_one_that_a_question_has_finished(self):
        self.put(self.token, b"a first try", first=0, piece=b"a fi")
        self.left_in_the_part(self.data)
        self.assertEqual(self.put(self.token, self.data)[0], 201)
        self.assertEqual(self.arrived(), [])

    def test_a_delivery_that_is_not_placed_leaves_the_other_uploads(self):
        first = b"a first try"
        self.put(self.token, first, first=0, piece=first[:5])
        status, _ = self.put(self.token, self.data, first=0, piece=b"X" + self.data[1:])
        self.assertEqual((status, self.arrived()), (422, [self.part(first)]))
        with mock.patch.object(self.archive, "place", side_effect=OSError("no space")), \
                self.assertLogs("jobos.server", "ERROR"):
            status, _ = self.put(self.token, self.data, first=0)
        self.assertEqual((status, self.arrived()),
                         (507, sorted([self.part(first), self.part(self.data)])))
        self.assertEqual(self.put(self.token, self.data + b"grown", first=0)[0], 201)
        self.assertEqual(self.arrived(), [], "also the one of the row that this one has replaced")

    def test_who_still_sends_such_an_upload_is_told_to_begin_again(self):
        """Two programs of one computer can send one name, each with the file as it found it."""
        longer = self.data + b"grown"
        self.put(self.token, longer, first=0, piece=longer[:5000])
        self.put(self.token, self.data, first=0)
        status, answer = self.put(self.token, longer, first=5000, piece=longer[5000:])
        self.assertEqual((status, answer["error"], answer["received"]), (409, "out_of_step", 0))
        self.assertEqual(self.put(self.token, longer, first=0)[0], 201)
        self.assertEqual(self.stored().read_bytes(), longer)

    def test_an_upload_that_cannot_be_removed_does_not_fail_the_delivery(self):
        """As where another program has it open on Windows. The recording is held, and that is
        what its client is told."""
        self.put(self.token, b"a first try", first=0, piece=b"a fi")
        refused = PermissionError(13, "in use", "it.part")
        with mock.patch("jobos.server.archive.files.remove", side_effect=refused), \
                self.assertLogs("jobos.server", "WARNING") as said:
            status, answer = self.put(self.token, self.data, first=0)
        self.assertEqual((status, answer), (201, {"complete": True, "received": len(self.data)}))
        self.assertEqual([record.getMessage() for record in said.records],
                         [f"an unfinished upload of {NAME} of {self.client} stays: "
                          "it.part cannot be used: in use"])
        self.assertEqual(self.stored().read_bytes(), self.data)

    def test_the_end_a_client_reports_is_kept_with_the_segment(self):
        self.put(self.token, self.data, first=0, piece=self.data[:5000], ended=T0 + 170)
        status, _ = self.put(self.token, self.data, first=5000, piece=self.data[5000:],
                             ended=T0 + 170)
        self.assertEqual(status, 201)
        self.assertEqual(self.store.segment(self.client, NAME)["ended"], T0 + 170)
        _, answer = self.ask("GET", "/v1/owner/jobs/acme/segments", token=OWNER)
        self.assertEqual([found["ended"] for found in answer["segments"]], [T0 + 170])

    def test_an_end_that_cannot_be_true_is_not_kept_and_the_segment_is_taken(self):
        # The screen of a moment is looked for up to the late seconds past a period, so a
        # later end would name a time for which no picture can be found.
        latest = T0 + ring.PERIOD + timeline.LATE_SECONDS
        cases = [(None, None), ("soon", None), ("12.5", None), (f"{T0 + 170}.0", None),
                 (-5, None), (T0 - 1, None), (T0, T0), (latest, latest), (latest + 1, None),
                 (latest + 60, None), (10 ** 30, None)]
        for index, (sent, kept) in enumerate(cases):
            with self.subTest(sent=sent):
                # Other bytes each time, so that every case is a delivery of its own. The
                # one before left an end behind, which this one has to replace.
                data = self.data + bytes([index])
                status, answer = self.put(self.token, data, first=0, ended=sent)
                self.assertEqual(status, 201, answer)
                self.assertEqual(self.store.segment(self.client, NAME)["ended"], kept)

    def test_the_latest_end_is_counted_from_the_period_not_from_the_start(self):
        """A recording that began within a period ends with that period all the same."""
        name = ring.segment_name("v", T0 + 162)
        for sent, kept in ((T0 + 162 + ring.PERIOD, None), (T0 + ring.PERIOD + 3, T0 + 303)):
            data = self.data + str(sent).encode()
            status, _ = self.put(self.token, data, first=0, name=name, ended=sent)
            self.assertEqual(status, 201)
            self.assertEqual(self.store.segment(self.client, name)["ended"], kept)

    def test_a_segment_delivered_again_after_its_file_was_deleted_is_taken(self):
        """A client with an old ring delivers what the server no longer keeps."""
        self.put(self.token, self.data, first=0)
        self.assertEqual(retention.prune(self.store, self.archive, 1, T0 + 3 * 86400),
                         (1, len(self.data)))
        self.assertFalse(self.stored().exists())
        status, answer = self.put(self.token, self.data)
        self.assertEqual((status, answer), (200, {"complete": False, "received": 0}),
                         "the server does not say that it has what it deleted")
        status, answer = self.put(self.token, self.data, first=0)
        self.assertEqual(status, 201, answer)
        self.assertEqual(self.stored().read_bytes(), self.data)
        self.assertIsNone(self.store.segment(self.client, NAME)["pruned_at"], "in force again")
        _, answer = self.ask("GET", "/v1/owner/jobs/acme/segments", token=OWNER)
        self.assertEqual([found["pruned_at"] for found in answer["segments"]], [None])
        # The next pass deletes it once more, and it is taken again with other bytes too.
        self.assertEqual(retention.prune(self.store, self.archive, 1, T0 + 3 * 86400)[0], 1)
        self.assertIsNotNone(self.store.segment(self.client, NAME)["pruned_at"])
        other = self.data + b"written since"
        status, answer = self.put(self.token, other, first=0)
        self.assertEqual(status, 201, answer)
        self.assertEqual(self.stored().read_bytes(), other)
        self.assertIsNone(self.store.segment(self.client, NAME)["pruned_at"])

    def test_a_picture_that_is_no_longer_kept_is_answered_as_gone(self):
        self.put(self.token, self.data, first=0)
        retention.prune(self.store, self.archive, 1, T0 + 3 * 86400)
        status, answer = self.ask("GET", f"/v1/owner/jobs/acme/frame?at={T0 + 1}", token=OWNER)
        self.assertEqual((status, answer.get("error")), (410, "not_kept"))
        self.assertIn("no longer kept", answer["message"])
        self.assertIn("keep_video_days", answer["message"])
        _, answer = self.ask("GET", "/v1/owner/jobs/acme/timeline", token=OWNER)
        self.assertEqual([(found["start"], found["end"]) for found in answer["stretches"]],
                         [(T0, T0 + ring.PERIOD)], "the stretch is still shown")
        status, answer = self.ask("GET", f"/v1/owner/jobs/acme/frame?at={T0 - 60}", token=OWNER)
        self.assertEqual((status, answer.get("error")), (404, "no_picture"))

    def test_what_is_not_a_segment_is_refused(self):
        for name in ("status.json", "..%2Fv-20260314T101500.mkv", "v-20260314T101500.mkv/x"):
            status, answer = self.put(self.token, self.data, first=0, name=name)
            self.assertEqual((status, answer["error"]), (400, "bad_name"), name)

    def test_a_request_that_does_not_add_up_is_refused(self):
        cases = {
            "no range": {"X-JobOS-SHA256": sha(self.data)},
            "body longer than its range": {"X-JobOS-SHA256": sha(self.data),
                                           "Content-Range": "bytes 0-9/100"},
            "body shorter than its range": {
                "X-JobOS-SHA256": sha(self.data),
                "Content-Range": f"bytes 0-{len(self.data)}/{len(self.data) + 1}"},
            "no digest": {"Content-Range": f"bytes 0-{len(self.data) - 1}/{len(self.data)}"},
            "digest malformed": {"X-JobOS-SHA256": "abc",
                                 "Content-Range": f"bytes 0-{len(self.data) - 1}/{len(self.data)}"},
        }
        for why, headers in cases.items():
            status, answer = self.ask("PUT", f"/v1/segments/{NAME}", body=self.data,
                                      token=self.token, headers=headers)
            self.assertEqual(status, 400, (why, answer))
        self.assertFalse(self.stored().exists())

    def test_a_refused_request_with_a_body_still_gets_its_answer(self):
        status, answer = self.ask("PUT", f"/v1/segments/{NAME}", body=self.data * 20,
                                  token="wrong", headers={
                                      "Content-Range": f"bytes 0-{len(self.data) * 20 - 1}/"
                                                       f"{len(self.data) * 20}",
                                      "X-JobOS-SHA256": sha(self.data * 20)})
        self.assertEqual((status, answer["error"]), (401, "unauthorized"))

    def test_a_sender_still_sending_when_it_is_refused_reads_the_answer(self):
        # The refusal is written as soon as the token is seen. The body keeps coming for a
        # while after that, as a piece does on a slow line.
        size = 512 * 1024
        sender = socket.create_connection((self.host, self.port), timeout=10)
        self.addCleanup(sender.close)
        sender.sendall(f"PUT /v1/segments/{NAME} HTTP/1.1\r\nHost: server\r\n"
                       f"Authorization: Bearer wrong\r\nContent-Length: {size}\r\n"
                       f"Content-Range: bytes 0-{size - 1}/{size}\r\n"
                       f"X-JobOS-SHA256: {'0' * 64}\r\n\r\n".encode())
        for _ in range(8):
            time.sleep(0.05)
            sender.sendall(bytes(size // 8))
        answer = http.client.HTTPResponse(sender)
        answer.begin()
        self.assertEqual((answer.status, json.loads(answer.read())["error"]),
                         (401, "unauthorized"))
        self.assertTrue(answer.will_close, "what was not read cannot be followed by a request")

    def test_a_body_without_a_length_is_refused(self):
        connection = http.client.HTTPConnection(self.host, self.port, timeout=10)
        self.addCleanup(connection.close)
        connection.request("POST", "/v1/status", body=iter([b"{}"]),
                           headers={"Authorization": f"Bearer {self.token}"})
        response = connection.getresponse()
        self.assertEqual((response.status, json.loads(response.read())["error"]),
                         (411, "length_required"))

    def test_segments_of_two_clients_of_a_job_are_kept_apart(self):
        other, other_token = self.paired(name="desktop")
        self.put(self.token, self.data, first=0)
        twin = bytes(reversed(self.data))
        self.put(other_token, twin, first=0)
        self.assertEqual(self.stored().read_bytes(), self.data)
        self.assertEqual(self.archive.path("acme", other, NAME).read_bytes(), twin)
        self.assertEqual(len(self.store.segments("acme")), 2)


class Owner(ListenerCase):
    def test_the_owner_adds_a_job_invites_a_client_and_sees_it(self):
        status, answer = self.ask("POST", "/v1/owner/jobs", {"slug": "beta", "name": "Beta"},
                                  token=OWNER)
        self.assertEqual((status, answer["job"]["slug"]), (201, "beta"))
        status, answer = self.ask("GET", "/v1/owner/jobs", token=OWNER)
        self.assertEqual([job["slug"] for job in answer["jobs"]], ["acme", "beta"])
        status, answer = self.ask("POST", "/v1/owner/invites", {"job": "beta"}, token=OWNER)
        self.assertEqual(status, 201, answer)
        status, paired = self.ask("POST", "/v1/pair", {"code": answer["code"], "name": "pc",
                                                       "system": "windows"})
        self.assertEqual(paired["job"]["slug"], "beta")
        status, answer = self.ask("GET", "/v1/owner/clients", token=OWNER)
        self.assertEqual([(c["id"], c["job"], c["system"]) for c in answer["clients"]],
                         [(paired["client"], "beta", "windows")])
        self.assertNotIn("token", json.dumps(answer))

    def test_the_owner_lists_a_jobs_segments_and_revokes_a_client(self):
        client, token = self.paired()
        data = b"segment"
        self.put(token, data, first=0)
        status, answer = self.ask("GET", "/v1/owner/jobs/acme/segments?track=v", token=OWNER)
        self.assertEqual([(s["name"], s["client"]) for s in answer["segments"]], [(NAME, client)])
        status, answer = self.ask("GET", "/v1/owner/jobs/acme/segments?track=a", token=OWNER)
        self.assertEqual(answer["segments"], [])
        status, answer = self.ask("POST", f"/v1/owner/clients/{client}/revoke", token=OWNER)
        self.assertEqual(status, 200, answer)
        self.assertIsNotNone(answer["client"]["revoked_at"])
        self.assertEqual(self.ask("POST", "/v1/status", {}, token=token)[0], 410)

    def test_owner_addresses_refuse_everyone_else(self):
        _, client_token = self.paired()
        for token in (None, "wrong", client_token):
            status, answer = self.ask("GET", "/v1/owner/jobs", token=token)
            self.assertEqual((status, answer["error"]), (401, "unauthorized"))
        status, answer = self.ask("POST", "/v1/status", {}, token=OWNER)
        self.assertEqual(status, 401, "the owner token is not a client's token")

    def test_a_forwarded_request_is_not_local(self):
        status, answer = self.ask("GET", "/v1/owner/jobs", token=OWNER,
                                  headers={"X-Forwarded-For": "192.0.2.7"})
        self.assertEqual((status, answer["error"]), (403, "owner_is_local"))

    def test_the_owner_is_served_on_this_computer_only(self):
        self.service.owner(f"Bearer {OWNER}", "127.0.0.1", False)
        self.service.owner(f"Bearer {OWNER}", "::1", False)
        for peer in ("192.0.2.7", "2001:db8::1", "not-an-address"):
            with self.assertRaises(Refusal) as caught:
                self.service.owner(f"Bearer {OWNER}", peer, False)
            self.assertEqual(caught.exception.status, 403, peer)

    def test_unknown_things_are_answered_plainly(self):
        self.assertEqual(self.ask("GET", "/v1/nothing")[0], 404)
        self.assertEqual(self.ask("GET", "/v1/owner/nothing", token=OWNER)[0], 404)
        self.assertEqual(self.ask("GET", "/v1/owner/jobs/nowhere/segments", token=OWNER)[0], 404)
        self.assertEqual(self.ask("POST", "/v1/owner/invites", {"job": "nowhere"}, token=OWNER)[0],
                         404)
        self.assertEqual(self.ask("POST", "/v1/owner/jobs", {"slug": "acme"}, token=OWNER)[0], 409)
        self.assertEqual(self.ask("POST", "/v1/owner/jobs", {"slug": "Bad Name"}, token=OWNER)[0],
                         400)
        status, answer = self.ask("GET", "/v1/owner/jobs/acme/segments?start=soon", token=OWNER)
        self.assertEqual((status, answer["error"]), (400, "bad_query"))
        status, answer = self.ask("POST", "/v1/pair", body=b"not json")
        self.assertEqual((status, answer["error"]), (400, "bad_json"))


if __name__ == "__main__":
    unittest.main()
