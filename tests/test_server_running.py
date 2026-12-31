"""`jobos server stop`, and how the server that runs on this computer is found."""

import contextlib
import hmac
import http.client
import http.server
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos import autostart, cli, files, paths
from jobos import proof as jobos_proof
from jobos.server import run, running
from jobos.server.app import Service
from tests.proof_stand_in import STRANGERS, StandIn, holder, passing_on, proof, shown

TOKEN = "the-owner-token-of-these-tests"


class Case(unittest.TestCase):
    """A temporary home, and real servers that are started for it on free ports."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        patch = mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.tmp / "home")})
        patch.start()
        self.addCleanup(patch.stop)
        self.dirs = paths.prepare(paths.dirs())

    def serve(self, dirs=None):
        """Start a server for `dirs`, which ends with the test at the latest. Its thread."""
        stop, ready = threading.Event(), threading.Event()
        thread = threading.Thread(target=run.serve, args=(dirs or self.dirs,), kwargs={
            "listen": "127.0.0.1:0", "stop": stop, "ready": ready})
        thread.start()
        self.addCleanup(thread.join, 10)
        self.addCleanup(stop.set)
        self.assertTrue(ready.wait(10))
        return thread

    def run_command(self, *words):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.chdir(self.tmp), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            code = cli.main(list(words))
        return code, out.getvalue(), err.getvalue()

    def ask(self, method, path, token=None, headers=None):
        """One request to the server of this home. Returns `(status, answer)`."""
        state = json.loads((self.dirs.state / "server.json").read_text())
        headers = dict(headers or {})
        if token:
            headers["Authorization"] = f"Bearer {token}"
        connection = http.client.HTTPConnection("127.0.0.1", state["port"], timeout=10)
        try:
            connection.request(method, path, headers=headers)
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def ended(self, thread):
        thread.join(10)
        return not thread.is_alive()

    def listener(self, handler):
        """Another program that listens on this computer. Returns its port."""
        handler.log_message = lambda *args: None
        listener = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        listener.daemon_threads = True
        self.addCleanup(listener.server_close)
        threading.Thread(target=listener.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(listener.shutdown)
        return listener.server_address[1]


class Stop(Case):
    def test_stop_ends_the_server_and_waits_until_its_state_file_is_gone(self):
        thread = self.serve()
        self.assertTrue((self.dirs.state / "server.json").exists())
        code, out, err = self.run_command("server", "stop")
        self.assertEqual((code, out, err), (
            0, "The server has ended. To start it again: jobos server run\n", ""))
        self.assertFalse((self.dirs.state / "server.json").exists(),
                         "the command returned before the server had ended")
        self.assertTrue(self.ended(thread))

    def test_one_that_starts_at_login_is_had_back_by_its_entry(self):
        self.serve()
        with mock.patch.object(autostart, "has_entry", {"server": True}.get):
            said = self.run_command("server", "stop")
        self.assertEqual(said, (
            0, "The server has ended. To start it again: jobos server autostart on\n", ""))

    def test_stop_says_so_when_no_server_runs(self):
        code, out, err = self.run_command("server", "stop")
        self.assertEqual((code, out.strip(), err), (0, "No server runs on this computer.", ""))

    def test_only_the_owner_on_this_computer_can_ask_the_server_to_end(self):
        thread = self.serve()
        token = run.owner_token(self.dirs)
        for given, headers, refusal in (
                (None, {}, (401, "unauthorized")),
                ("not the token", {}, (401, "unauthorized")),
                (token, {"X-Forwarded-For": "192.0.2.7"}, (403, "owner_is_local"))):
            status, answer = self.ask("POST", "/v1/owner/stop", given, headers)
            self.assertEqual((status, answer["error"]), refusal)
        self.assertEqual(self.ask("GET", "/v1/owner/stop", token)[0], 404, "asking is a POST")
        self.assertIsNotNone(running.find(self.dirs), "none of these ended the server")
        self.assertEqual(self.ask("POST", "/v1/owner/stop", token), (200, {"ok": True}))
        self.assertTrue(self.ended(thread))

    def test_a_server_that_does_not_end_in_time_is_an_error(self):
        self.serve()
        with mock.patch.object(running, "STOP_SECONDS", 0.3), \
                mock.patch.object(Service, "stop", lambda self: {"ok": True}):
            code, out, err = self.run_command("server", "stop")
        self.assertEqual((code, out), (1, ""))
        self.assertTrue(err.startswith("jobos: "), err)
        self.assertIn("did not end within 0.3 seconds", err)

    def test_each_copy_on_one_account_ends_its_own_server(self):
        elsewhere = self.tmp / "other copy"
        other = paths.prepare(paths.dirs(env={"JOBOS_HOME": str(elsewhere)}))
        mine, theirs = self.serve(), self.serve(other)
        with mock.patch.dict(os.environ, {"JOBOS_HOME": str(elsewhere)}):
            self.assertEqual(self.run_command("server", "stop")[0], 0)
        self.assertTrue(self.ended(theirs))
        self.assertTrue(mine.is_alive())
        self.assertIsNotNone(running.find(self.dirs))

        # A state file that names the other copy's listener does not make that server this
        # copy's: it does not hold this copy's owner token, and is sent nothing.
        theirs = self.serve(other)
        self.assertEqual(self.run_command("server", "stop")[0], 0)
        self.assertTrue(self.ended(mine))
        named = json.loads((other.state / "server.json").read_text())
        files.write_json(self.dirs.state / "server.json", named)
        code, out, err = self.run_command("server", "stop")
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(err, f"jobos: {running.no_proof('127.0.0.1', named['port'])}\n")
        self.assertTrue(theirs.is_alive())
        self.assertIsNotNone(running.find(other))


class Found(Case):
    """A server that was killed leaves its state file behind. The file alone names no server:
    its process must exist, and the address in it must answer as a JobOS server."""

    def closed_port(self):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            return probe.getsockname()[1]

    def test_a_running_server_is_found_by_what_it_wrote(self):
        self.assertIsNone(running.find(self.dirs))
        thread = self.serve()
        found = running.find(self.dirs)
        self.assertEqual((found["pid"], found["host"]), (os.getpid(), "127.0.0.1"))
        self.assertEqual(found, json.loads((self.dirs.state / "server.json").read_text()))
        running.stop(self.dirs)
        self.assertTrue(self.ended(thread))
        self.assertIsNone(running.find(self.dirs))

    def test_a_file_whose_process_has_ended_names_no_server(self):
        # The address answers, as it would if another server had taken the port since.
        self.serve()
        answering = json.loads((self.dirs.state / "server.json").read_text())["port"]
        gone = subprocess.Popen([sys.executable, "-c", "pass"])
        gone.wait(30)
        stale = paths.prepare(paths.dirs(env={"JOBOS_HOME": str(self.tmp / "stale")}))
        files.write_json(stale.state / "server.json",
                         {"pid": gone.pid, "host": "127.0.0.1", "port": answering})
        self.assertIsNone(running.find(stale))
        files.write_json(stale.state / "server.json",
                         {"pid": os.getpid(), "host": "127.0.0.1", "port": answering})
        self.assertIsNotNone(running.find(stale), "the control: with a living process it counts")

    def test_a_file_whose_address_does_not_answer_names_no_server(self):
        files.write_json(self.dirs.state / "server.json",
                         {"pid": os.getpid(), "host": "127.0.0.1", "port": self.closed_port()})
        self.assertIsNone(running.find(self.dirs))
        code, out, _ = self.run_command("server", "stop")
        self.assertEqual((code, out.strip()), (0, "No server runs on this computer."))

    def test_an_address_that_answers_as_something_else_names_no_server(self):
        """Another program may listen by now where the server did."""
        answers = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                status, body = answers[0]
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        files.write_json(self.dirs.state / "server.json", {
            "pid": os.getpid(), "host": "127.0.0.1", "port": self.listener(Handler)})
        for answer in ((404, b'{"error": "not_found"}'), (500, b'{"ok": true}'),
                       (200, b'{"ok": false}'), (200, b"[true]"), (200, b"<html></html>")):
            answers[:] = [answer]
            self.assertIsNone(running.find(self.dirs), answer)
        answers[:] = [(200, b'{"ok": true, "version": "0"}')]
        self.assertIsNotNone(running.find(self.dirs), "the control: this is how a server answers")

    def test_a_file_that_says_nothing_usable_names_no_server(self):
        for content in ("[1, 2]", "not JSON", '{"pid": "7", "port": 8760}', '{"pid": 7}'):
            (self.dirs.state / "server.json").write_text(content, encoding="utf-8")
            self.assertIsNone(running.find(self.dirs), content)

    def test_a_listener_on_every_address_is_reached_on_this_computer(self):
        self.assertEqual(running.reach("0.0.0.0"), "127.0.0.1")
        self.assertEqual(running.reach("::"), "::1")
        self.assertEqual(running.reach("127.0.0.1"), "127.0.0.1")
        self.assertEqual(running.reach("192.0.2.10"), "192.0.2.10")

    def test_a_process_that_runs_exists_and_one_that_ended_does_not(self):
        self.assertTrue(running.alive(os.getpid()))
        ended = subprocess.Popen([sys.executable, "-c", "pass"])
        ended.wait(30)
        self.assertFalse(running.alive(ended.pid))


class HoldsTheToken(Case):
    """The owner token is sent only to a listener that has shown that it holds the token.
    Another program can listen where the server did, and it is sent nothing."""

    def named(self, stand_in):
        """Have the state file of this home name the stand-in as its running server."""
        files.write_json(self.dirs.state / "server.json", {
            "pid": os.getpid(), "host": "127.0.0.1", "port": stand_in.port})

    def test_the_server_of_this_installation_shows_that_it_holds_the_token(self):
        self.serve()
        port = json.loads((self.dirs.state / "server.json").read_text())["port"]
        token = run.owner_token(self.dirs)
        self.assertIs(running.holds_token("127.0.0.1", port, token), True)
        self.assertIs(running.holds_token("127.0.0.1", port, token + "x"), False)

    def test_a_listener_that_holds_the_token_is_asked_once_and_without_it(self):
        stand_in = StandIn(self, holder(TOKEN))
        self.assertIs(running.holds_token("127.0.0.1", stand_in.port, TOKEN), True)
        self.assertEqual(stand_in.requests(), [("GET", "/v1/owner/proof")])
        self.assertEqual(stand_in.credentials(), [])
        # The token as UTF-8, where it is no ASCII.
        other = "t\u00f8ken-\u2713-of-these-tests"
        stand_in.answers = holder(other)
        self.assertIs(running.holds_token("127.0.0.1", stand_in.port, other), True)
        self.assertIs(running.holds_token("127.0.0.1", stand_in.port, TOKEN), False)

    def test_the_nonce_is_new_at_every_question(self):
        stand_in = StandIn(self, holder(TOKEN))
        for _ in range(3):
            self.assertIs(running.holds_token("127.0.0.1", stand_in.port, TOKEN), True)
        self.assertEqual(len(set(stand_in.nonces)), 3, stand_in.nonces)
        for nonce in stand_in.nonces:
            self.assertRegex(nonce, r"\A[0-9a-f]{32}\Z")

    def test_an_answer_that_is_no_proof_or_a_wrong_one_is_a_no(self):
        def right(nonce, address, port):
            return proof(TOKEN, nonce, address, port)

        # `asked` is the nonce of the question, and the address and the port of the
        # stand-in's end of the connection: what the right proof is made of.
        answers = dict(STRANGERS) | {
            "a proof that is no text": lambda *asked: (200, {"proof": 7}),
            "a proof that is a list": lambda *asked: (200, {"proof": [right(*asked)]}),
            "no proof in the object": lambda *asked: (200, {"ok": True}),
            "an empty proof": lambda *asked: (200, {"proof": ""}),
            "the proof in a list": lambda *asked: (200, [right(*asked)]),
            "the proof and no object": lambda *asked: (200, right(*asked)),
            "the right proof under another status":
                lambda *asked: (500, {"proof": right(*asked)}),
            "the right proof in capital letters":
                lambda *asked: (200, {"proof": right(*asked).upper()}),
            "the right proof and one digit more":
                lambda *asked: (200, {"proof": right(*asked) + "0"}),
            "the right proof but for its last digit":
                lambda *asked: (200, {"proof": right(*asked)[:-1]}),
            "the proof of another nonce":
                lambda nonce, address, port: (200, {"proof": right("0" * 32, address, port)}),
            "the proof of another address":
                lambda nonce, address, port: (200, {"proof": right(nonce, "127.0.0.2", port)}),
            "the proof of another port":
                lambda nonce, address, port: (200, {"proof": right(nonce, address, port + 1)}),
            "the proof of another token":
                lambda *asked: (200, {"proof": proof(TOKEN + "x", *asked)}),
            "a proof that is no ASCII": lambda *asked: (200, {"proof": "\u00e9" * 64}),
            "a proof that is half a character":
                lambda *asked: (200, b'{"proof": "\\ud83d"}'),
            "an empty answer": lambda *asked: (200, b""),
            "an answer that is no HTTP":
                lambda *asked: (None, b"220 mail.example.com ready\r\n"),
            "no answer": lambda *asked: None,
        }
        stand_in = StandIn(self, None)
        for name, how in answers.items():
            with self.subTest(answer=name):
                stand_in.answers = how
                self.assertIs(running.holds_token("127.0.0.1", stand_in.port, TOKEN), False)
        self.assertEqual(len(stand_in.nonces), len(answers), "each was asked once")
        self.assertEqual(stand_in.credentials(), [])
        stand_in.answers = holder(TOKEN)        # the control: the listener itself can be asked
        self.assertIs(running.holds_token("127.0.0.1", stand_in.port, TOKEN), True)

    def test_where_nothing_listens_the_answer_is_no(self):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            closed = probe.getsockname()[1]
        self.assertIs(running.holds_token("127.0.0.1", closed, TOKEN), False)

    def test_a_listener_that_passes_the_question_on_to_the_server_is_not_taken_for_it(self):
        """The server answers for the port that the question reached it at, so its answer is
        of no use to a program that listens on another port and hands the question on."""
        self.serve()
        real = json.loads((self.dirs.state / "server.json").read_text())["port"]
        token = run.owner_token(self.dirs)
        stand_in = StandIn(self, passing_on(real))
        self.assertIs(running.holds_token("127.0.0.1", stand_in.port, token), False)
        self.assertEqual(len(stand_in.nonces), 1, "the stand-in was asked")
        # The controls: what it handed back is the server's own proof, which the server is
        # taken by where it is asked itself.
        status, handed = passing_on(real)("0" * 32, "127.0.0.1", stand_in.port)
        self.assertEqual((status, json.loads(handed)),
                         (200, {"proof": proof(token, "0" * 32, "127.0.0.1", real)}))
        self.assertIs(running.holds_token("127.0.0.1", real, token), True)

    def test_a_listener_on_the_servers_port_at_another_address_is_not_taken_for_it(self):
        """A program of another account can listen on the server's port at another address
        of this computer, here `::1`, and hand the question on to the server. The port of
        the server's answer is then the one that was asked. The address is not: the server
        answers for its own end of the connection from that program, at 127.0.0.1."""
        self.serve()
        state = self.dirs.state / "server.json"
        real = json.loads(state.read_text())["port"]
        token = run.owner_token(self.dirs)
        stand_in = StandIn(self, passing_on(real), bound=("::1", real))
        self.assertIs(running.holds_token("::1", real, token), False)
        self.assertEqual(len(stand_in.nonces), 1, "the stand-in was asked")
        # `jobos server stop`, where the state file names the stand-in's address: it is
        # asked whether it runs and for the proof, and is not sent the token.
        files.write_json(state, {"pid": os.getpid(), "host": "::1", "port": real})
        with self.assertRaises(running.Refused) as refused:
            running.stop(self.dirs)
        self.assertEqual(str(refused.exception), running.no_proof("::1", real))
        self.assertEqual(stand_in.requests(), [
            ("GET", "/v1/owner/proof"), ("GET", "/v1/health"), ("GET", "/v1/owner/proof")])
        self.assertEqual(stand_in.credentials(), [])
        # The controls: what it handed back is the server's own proof, made for the
        # server's address, and the server is taken by it where it is asked itself.
        status, handed = passing_on(real)("0" * 32, "::1", real)
        self.assertEqual((status, json.loads(handed)),
                         (200, {"proof": proof(token, "0" * 32, "127.0.0.1", real)}))
        self.assertIs(running.holds_token("127.0.0.1", real, token), True)

    def test_what_the_proof_names_is_the_address_that_the_connection_reached(self):
        """The address is read from the connection and not from the text that named it, so
        a listener that holds the token is taken however its address was written. An
        address of IPv6 can be written in more than one way, so the stand-in listens on
        `::1`, where the server itself never does."""
        stand_in = StandIn(self, holder(TOKEN), bound=("::1", 0))
        for written in ("::1", "0:0:0:0:0:0:0:1"):
            with self.subTest(written=written):
                self.assertIs(running.holds_token(written, stand_in.port, TOKEN), True)
        self.assertIs(running.holds_token("::1", stand_in.port, TOKEN + "x"), False)

    def test_a_listener_that_says_nothing_is_not_waited_for_longer_than_an_answer_may_take(self):
        release = threading.Event()

        def silent(nonce, address, port):
            release.wait(20)

        stand_in = StandIn(self, silent)
        self.addCleanup(release.set)
        started = time.monotonic()
        with mock.patch.object(running, "ANSWER_SECONDS", 0.3):
            self.assertIs(running.holds_token("127.0.0.1", stand_in.port, TOKEN), False)
        self.assertLess(time.monotonic() - started, 10, "the listener was waited for")

    def test_the_proof_is_compared_in_constant_time(self):
        stand_in = StandIn(self, holder(TOKEN))
        with mock.patch.object(jobos_proof.hmac, "compare_digest",
                               wraps=hmac.compare_digest) as compared:
            self.assertIs(running.holds_token("127.0.0.1", stand_in.port, TOKEN), True)
        [call] = compared.call_args_list
        expected = proof(TOKEN, stand_in.nonces[0], "127.0.0.1", stand_in.port).encode()
        self.assertEqual(call.args, (expected, expected))

    def test_stop_sends_nothing_to_a_listener_that_does_not_show_that_it_holds_the_token(self):
        """A server that was killed leaves its state file behind, and another program may
        listen by now where it did. It answers as a JobOS server when it is asked whether it
        runs, and cannot read the token file."""
        for name, how in STRANGERS.items():
            with self.subTest(answer=name):
                stand_in = StandIn(self, how)
                self.named(stand_in)
                sentence = running.no_proof("127.0.0.1", stand_in.port)
                with self.assertRaises(running.Refused) as refused:
                    running.stop(self.dirs)
                self.assertEqual(str(refused.exception), sentence)
                code, out, err = self.run_command("server", "stop")
                self.assertEqual((code, out, err), (1, "", f"jobos: {sentence}\n"))
                self.assertEqual(stand_in.credentials(), [])
                self.assertEqual(stand_in.requests(),
                                 [("GET", "/v1/health"), ("GET", "/v1/owner/proof")] * 2)

    def test_stop_asks_a_listener_that_has_shown_that_it_holds_the_token(self):
        token = run.owner_token(self.dirs)
        stand_in = StandIn(self, holder(token))
        self.named(stand_in)
        with mock.patch.object(running, "STOP_SECONDS", 0.2):
            self.assertIs(running.stop(self.dirs), False, "the stand-in does not end")
        self.assertEqual(stand_in.requests(), [("GET", "/v1/health"), ("GET", "/v1/owner/proof"),
                                               ("POST", "/v1/owner/stop")])
        self.assertTrue(stand_in.credentials() == [f"Bearer {token}"],
                        "the request to end did not carry the owner token of this home")

    def test_the_sentence_says_what_was_found_and_what_to_do(self):
        for system in ("linux", "darwin", "win32"):
            with self.subTest(system=system):
                said = running.no_proof("127.0.0.1", 8760, system)
                self.assertTrue(said.startswith(
                    "what answers at 127.0.0.1:8760 did not show that it holds this "
                    "installation's owner token, so nothing was sent to it. "), said)
                for part in ("Another program may be using the port.",
                             "started before JobOS was upgraded or before the token file was "
                             "replaced", "`jobos server stop` cannot end such a server",
                             "Ctrl-C in the terminal it runs in", "`jobos server run`"):
                    self.assertIn(part, said)
        elsewhere = running.no_proof("127.0.0.1", 8760, "linux")
        self.assertTrue(elsewhere.endswith(
            "or, if it starts at login, with `jobos server autostart off` and `jobos server "
            "autostart on`."), elsewhere)
        self.assertEqual(running.no_proof("127.0.0.1", 8760, "darwin"), elsewhere)
        # On Windows the entry's server is ended as `jobos server stop` ends one.
        windows = running.no_proof("127.0.0.1", 8760, "win32")
        self.assertTrue(windows.endswith("or, if it starts at login, by logging out and in "
                                         "again."), windows)
        self.assertNotIn("autostart", windows)
        self.assertEqual(running.no_proof("127.0.0.1", 8760),
                         running.no_proof("127.0.0.1", 8760, sys.platform))
        self.assertIn("at 192.0.2.10:9000 did not", running.no_proof("192.0.2.10", 9000))


class EndsWithoutAnswering(Case):
    def test_a_server_that_ends_before_it_answers_has_still_ended(self):
        """The answer and the end race each other. A connection that breaks after the request
        was sent is not a refusal, and the state file still tells when the server is gone."""
        state = self.dirs.state / "server.json"
        token = run.owner_token(self.dirs)

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"       # the request comes over the connection of the proof

            def do_GET(self):
                # It passes for the server of this home, so it holds the home's owner token.
                asked = self.path.startswith("/v1/owner/proof")
                body = json.dumps(shown(token, self) if asked else {"ok": True}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                files.remove(state)
                self.close_connection = True       # and no answer at all

        files.write_json(state, {"pid": os.getpid(), "host": "127.0.0.1",
                                 "port": self.listener(Handler)})
        self.assertIs(running.stop(self.dirs), True)


if __name__ == "__main__":
    unittest.main()
