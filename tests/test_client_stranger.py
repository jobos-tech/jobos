"""What the recorder's side sends to a program that listens where the server of this computer is
expected: nothing. Any account of the computer can take the server's port while the server does not
run, and would be given the token of the pairing and every recording that waits.

One home has both roles here, as an installation for one computer has. The server is a real one, and
the program in its place is the one of `tests.proof_stand_in`.
"""

import json
import os
import secrets
import select
import threading
import types
import unittest
from unittest import mock
from urllib.parse import urlsplit

from jobos import files, proof, ring, uninstall
from jobos.client import api, pairing
from jobos.client import run as client_run
from jobos.client.reader import run as reader_run
from jobos.client.uploader import Pass
from jobos.server import run as server_run
from jobos.server import running
from jobos.server.app import Handler, Refusal, Service
from jobos.server.store import Store
from tests import test_client_cli as their
from tests.proof_stand_in import STRANGERS, StandIn, holder, passing_on
from tests.test_care_records_commands import Keyboard

T0 = their.T0
ASKED = [("GET", "/v1/owner/proof")]
OTHERS = STRANGERS | {
    "no HTTP": lambda *asked: (None, b"220 mail.example.com ready\r\n"),
    "nested lists": lambda *asked: (200, b"[" * 60000),
}


class Case(their.TwoComputers):
    """This computer, paired with the server that it runs itself."""

    def setUp(self):
        super().setUp()
        self.client_home, self.client_dirs = self.server_home, self.server_dirs
        self.dirs, self.port = self.server_dirs, urlsplit(self.url).port
        code, _, err = self.join()
        self.assertEqual((code, err), (0, ""))
        self.known = pairing.load(self.dirs)

    def one_pass(self):
        """What the recorder's upload loop does in one step. Why the server did not answer, None
        where it did."""
        loop = client_run._Loop(self.dirs, 15.0, 0.0)
        try:
            loop.step()
        except api.Unreachable as away:
            return away
        finally:
            loop.close()

    def ends(self):
        """End the server."""
        with self.at(self.server_home):
            self.assertTrue(running.stop(self.dirs))

    def taken_by(self, answers, other=None, keeps=False):
        """End the server and have another program listen at its address."""
        self.ends()
        return StandIn(self, answers, other, ("127.0.0.1", self.port), keeps)

    def status(self):
        return self.client("status")[1]

    def assertSentNothing(self, stand_in):
        self.assertEqual(set(stand_in.requests()), set(ASKED), "it is asked for the proof alone")
        self.assertEqual(stand_in.credentials(), [])


for _name in dir(their.TwoComputers):       # they are run where they stand
    if _name.startswith("test_"):
        setattr(Case, _name, None)


class AnotherProgramHasThePort(Case):
    def test_a_pass_sends_it_nothing_and_every_recording_stays(self):
        names = [self.record("v", T0), self.record("a", T0), self.record("v", T0 + 300)]
        stand_in = self.taken_by(None)
        for name, how in OTHERS.items():
            with self.subTest(answer=name):
                stand_in.answers = how
                stand_in.asked.clear()
                self.assertIsInstance(self.one_pass(), api.Stranger)
                self.assertSentNothing(stand_in)
        self.assertEqual([one.name for one in client_run.unsent(self.dirs)], sorted(
            names, key=lambda name: (ring.parse_name(name)[1], name)))

    def test_a_program_that_passes_the_question_on_is_sent_nothing(self):
        """The server runs on another port of this computer, as after a change of its settings. It
        shows itself for its own port, and not for the one that was asked."""
        self.record("v", T0)
        self.ends()
        stop, ready = threading.Event(), threading.Event()
        thread = threading.Thread(target=server_run.serve, args=(self.dirs,), kwargs={
            "listen": "127.0.0.1:0", "stop": stop, "ready": ready})
        thread.start()
        self.addCleanup(thread.join, 10)
        self.addCleanup(stop.set)
        self.assertTrue(ready.wait(10))
        moved = json.loads((self.dirs.state / "server.json").read_text())["port"]
        stand_in = StandIn(self, passing_on(moved), bound=("127.0.0.1", self.port))
        self.assertIsInstance(self.one_pass(), api.Stranger)
        self.assertSentNothing(stand_in)

    def test_no_command_and_no_reader_sends_it_anything(self):
        """Each way in which the token of a pairing leaves this computer."""
        def read():
            worker = reader_run.Worker(threading.Event(), self.dirs, lambda job: browser)
            browser = types.SimpleNamespace(directory=self.dirs.state / "chrome", frames={})
            worker._pass(self.known, reader_run.Switch(True, 1, ("Ada",)))
            self.assertEqual(files.read_json(reader_run.status_file(self.dirs))["error"],
                             "unreachable")

        def send():
            with self.assertRaises(api.Stranger):
                uninstall._send(self.dirs, self.known, Pass())

        def last():
            with self.assertRaises(api.Stranger):
                client_run.deliver_the_rest(self.dirs)

        self.record("v", T0)
        stand_in = self.taken_by(STRANGERS["no proof"])
        for name, does in {
                "the recorder at its end": last,
                "the reader of chats": read,
                "jobos client upload --once": lambda: self.assertEqual(
                    self.client("upload", "--once")[0], 1),
                "jobos client delete": lambda: self.client(
                    "delete", "--from", "2026-03-14T08:00", "--to", "2026-03-14T09:00", "--yes"),
                "a request to delete that waits": self.one_pass,
                "jobos uninstall": send,
                "jobos client leave": lambda: self.assertIn(
                    their.NOT_TOLD.format(self.known.client), self.client("leave")[1])}.items():
            with self.subTest(name):
                stand_in.asked.clear()
                does()
                self.assertSentNothing(stand_in)
        self.assertEqual(len(ring.list_segments(pairing.ring_dir(self.dirs))), 1)

    def test_the_question_before_a_deletion_says_it_in_a_sentence(self):
        stand_in = self.taken_by(STRANGERS["no proof"])
        with mock.patch("sys.stdin", Keyboard("n")):
            _, out, _ = self.client("delete", "--from", "2026-03-14T08:00",
                                    "--to", "2026-03-14T09:00")
        self.assertIn(f". What answers at {self.url} did not show that it is the JobOS server of "
                      "this computer, so nothing was sent to it, and what the server has of that "
                      "time is not known now. While the recorder runs, ", out)
        self.assertSentNothing(stand_in)

    def test_a_pairing_code_of_this_computers_server_is_not_given_to_it(self):
        """It would answer with a pairing of its own, and be sent every recording from then on."""
        self.assertEqual(self.client("leave")[0], 0)
        invite = json.loads(self.server("invite", "acme", "--url", self.url, "--json")[1])
        stand_in = self.taken_by(STRANGERS["no proof"])
        for code in (invite["code"], invite["code"].lower().replace("-", " ")):
            stand_in.asked.clear()
            self.assertEqual(self.client("join", self.url, code), (
                1, "", f"jobos: what answers at {self.url} did not show that it is the JobOS "
                       "server of this computer, so nothing was sent to it\n"))
            self.assertSentNothing(stand_in)
        self.assertIsNone(pairing.load(self.dirs))

    def test_the_status_says_that_another_program_answers(self):
        self.record("v", T0)
        self.ends()
        self.one_pass()
        silent = f"The server at {self.url} has not answered since "
        self.assertIn(silent, self.status())
        begun = client_run.standstill(self.dirs, self.known).since
        stand_in = StandIn(self, STRANGERS["no proof"], bound=("127.0.0.1", self.port))
        self.one_pass()
        self.assertIn(f"Another program answers in the place of the server at {self.url} and is "
                      "sent nothing. The server has not answered since ", self.status())
        self.assertNotIn(silent, self.status())
        stand_in.answers = lambda *asked: None      # as a server that is just ending does
        self.one_pass()
        self.assertIn(silent, self.status())
        self.assertEqual(client_run.standstill(self.dirs, self.known).since, begun,
                         "the server has been away the whole time")

    def test_what_waited_is_delivered_once_the_server_has_its_port_again(self):
        name = self.record("v", T0)
        stand_in = self.taken_by(STRANGERS["no proof"])
        self.assertIsInstance(self.one_pass(), api.Stranger)
        stand_in.listener.shutdown()
        stand_in.listener.server_close()
        stop, ready = threading.Event(), threading.Event()
        thread = threading.Thread(target=server_run.serve, args=(self.dirs,), kwargs={
            "listen": f"127.0.0.1:{self.port}", "stop": stop, "ready": ready})
        thread.start()
        self.addCleanup(thread.join, 10)
        self.addCleanup(stop.set)
        self.assertTrue(ready.wait(10))
        self.assertIsNone(self.one_pass())
        store = Store(server_run.store_path(self.dirs))
        self.addCleanup(store.close)
        self.assertEqual([one["name"] for one in store.segments("acme")], [name])
        self.assertNotIn("answer", self.status())


class EachConnection(Case):
    """The proof is asked over the very connection that is then used."""

    def questions(self):
        """Count the questions that the server is asked, with those that it is sent after them."""
        asked, prove, take = [], Service.proof, Service.status

        def proves(service, *words):
            asked.append("proof")
            return prove(service, *words)

        def takes(service, *words):
            asked.append("report")
            return take(service, *words)

        self.enterContext(mock.patch.multiple(Service, proof=proves, status=takes))
        return asked

    def test_one_question_goes_ahead_of_the_requests_of_a_connection(self):
        asked, server = self.questions(), api.Api.of(self.dirs, self.known)
        self.addCleanup(server.close)
        for _ in range(3):
            server.status({})
        self.assertEqual(asked, ["proof"] + ["report"] * 3)
        server.close()
        server.status({})
        self.assertEqual(asked[4:], ["proof", "report"])

    def test_nobody_comes_between_the_question_and_the_token(self):
        """The server ends while the connection is idle, and another program has its port when the
        next request is due."""
        self.enterContext(mock.patch.object(Handler, "timeout", 0.2))
        server = api.Api.of(self.dirs, self.known)
        self.addCleanup(server.close)
        server.status({})
        self.assertTrue(select.select([server._connection.sock], [], [], 10)[0], "it is closed")
        stand_in = self.taken_by(STRANGERS["no proof"])
        with self.assertRaises(api.Stranger):
            server.status({})
        self.assertSentNothing(stand_in)

    def test_a_connection_that_is_lost_after_the_proof_is_not_opened_anew_unasked(self):
        """`http.client` opens a closed connection by itself when it is given a request."""
        stand_in = self.taken_by(holder(server_run.owner_token(self.dirs)))
        server = api.Api.of(self.dirs, self.known)
        self.addCleanup(server.close)
        shown = proof.shown

        def closes(connection, token):
            answer = shown(connection, token)
            connection.close()
            return answer

        with mock.patch.object(proof, "shown", closes), self.assertRaises(api.Unreachable):
            server.status({})
        self.assertSentNothing(stand_in)

    def test_a_token_file_that_was_replaced_is_read_anew(self):
        """The recorder goes on running while the server is started again with another token."""
        stand_in = self.taken_by(holder(server_run.owner_token(self.dirs)), keeps=True)
        server = api.Api.of(self.dirs, self.known)
        self.addCleanup(server.close)
        server.status({})
        files.write_atomic(self.dirs.config / "owner-token", "another\n", private=True)
        server.close()
        with self.assertRaises(api.Stranger):
            server.status({})
        stand_in.answers = holder("another")
        server.status({})
        self.assertEqual(len(stand_in.credentials()), 2)
        server.close()      # or the stand-in waits for the next request


class WhoseServerItIs(Case):
    """Only the server of this home can be asked: nobody here holds the owner token of another."""

    def delivers_unasked(self):
        """Whether a pass goes to a listener at this address without a question."""
        self.record("v", T0)
        stand_in = self.taken_by(None, lambda method, path: (
            200, {"complete": True, "received": 2000, "taken": 0, "time": 0}))
        self.assertIsNone(self.one_pass())
        self.assertNotIn(ASKED[0], stand_in.requests())
        self.assertEqual(set(stand_in.credentials()), {f"Bearer {self.known.token}"})

    def test_a_tunnel_to_another_computers_server_is_used_as_before(self):
        """This computer has a token and records of its own, from when the person tried a server
        here. The records do not know the pairing."""
        with mock.patch.object(pairing, "time", types.SimpleNamespace(time=lambda: T0 - 86400)):
            pairing.save(self.dirs, pairing.Pairing(self.url, "c_of_another", self.known.token,
                                                    self.known.job))
        self.delivers_unasked()

    def test_while_there_is_no_owner_token_nothing_is_sent(self):
        """Such as after somebody has removed it to have a new one. The server makes that when it
        starts, and until then nobody can show that it is the server."""
        self.record("v", T0)
        stand_in = self.taken_by(holder(""))
        path = self.dirs.config / "owner-token"
        for removes in (path.unlink, lambda: path.write_text("\n", encoding="utf-8")):
            removes()
            self.assertIn("owner-token", str(self.one_pass()))
            self.assertEqual(stand_in.requests(), [])

    def test_a_computer_without_records_asks_nothing_and_gets_none(self):
        self.ends()
        (self.dirs.config / "owner-token").unlink()
        records = server_run.store_path(self.dirs)
        records.unlink()
        self.assertIsNone(proof.of_pairing(self.dirs, self.known.client)())
        self.assertFalse(records.exists())

    def test_records_that_cannot_be_asked_want_the_proof(self):
        self.ends()
        server_run.store_path(self.dirs).write_bytes(b"no database" * 1000)
        self.assertEqual(proof.of_pairing(self.dirs, "c_whoever")(),
                         server_run.owner_token(self.dirs))

    @unittest.skipIf(os.name == "nt" or getattr(os, "geteuid", lambda: 0)() == 0,
                     "the system refuses this account no file by its mode")
    def test_a_token_file_that_is_refused_keeps_everything_here(self):
        self.record("v", T0)
        stand_in = self.taken_by(None)
        path = self.dirs.config / "owner-token"
        path.chmod(0)
        self.addCleanup(path.chmod, 0o600)
        self.assertIn("owner-token", str(self.one_pass()))
        self.assertEqual(stand_in.requests(), [])

    def test_a_code_of_another_server_is_sent_as_before(self):
        self.assertEqual(self.client("leave")[0], 0)
        stand_in = self.taken_by(None, lambda method, path: (401, {"error": "bad_code"}))
        self.client("join", self.url, "ABCD-EFGH-JKLM")
        self.assertEqual(stand_in.requests(), [("GET", "/v1/health"), ("POST", "/v1/pair")])

    def test_a_listener_on_another_computer_is_not_asked(self):
        """The server's own address can lead to a router that hands the connection back. The server
        shows itself to this computer alone."""
        stand_in = self.taken_by(None)
        server = api.Api.of(self.dirs, self.known)
        self.addCleanup(server.close)
        with mock.patch.object(proof, "is_here", return_value=False):
            server.status({})
        self.assertEqual(stand_in.requests(), [("POST", "/v1/status")])


class TheAddressOfThisComputer(Case):
    """A computer can be paired with its own server by the address that others use."""

    def test_the_server_shows_itself_over_a_connection_that_stays_on_this_computer(self):
        store = Store(server_run.store_path(self.dirs))
        self.addCleanup(store.close)
        service, nonce = Service(store, None, "the owner's"), {"nonce": [secrets.token_hex(16)]}
        self.assertIn("proof", service.proof(nonce, "192.0.2.7", False, "192.0.2.7", 8760))
        for peer, forwarded in (("192.0.2.8", False), ("192.0.2.7", True)):
            with self.subTest(peer=peer, forwarded=forwarded), self.assertRaises(Refusal) as no:
                service.proof(nonce, peer, forwarded, "192.0.2.7", 8760)
            self.assertEqual(no.exception.status, 403)

    def test_a_connection_to_an_own_address_is_one_on_this_computer(self):
        def connection(here, there):
            return types.SimpleNamespace(sock=types.SimpleNamespace(
                getsockname=lambda: (here, 50000), getpeername=lambda: (there, 8760)))

        for here, there, stays in (
                ("127.0.0.1", "127.0.0.1", True), ("127.0.0.1", "127.0.0.2", True),
                ("192.0.2.7", "192.0.2.7", True), ("::1", "::1", True),
                ("192.0.2.7", "192.0.2.8", False), ("fe80::1%eth0", "fe80::2%eth0", False)):
            with self.subTest(here=here, there=there):
                self.assertIs(proof.is_here(connection(here, there)), stays)


if __name__ == "__main__":
    unittest.main()
