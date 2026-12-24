"""`jobos server stop`, and how the server that runs on this computer is found."""

import contextlib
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
import unittest
from pathlib import Path
from unittest import mock

from jobos import cli, files, paths
from jobos.server import run, running
from jobos.server.app import Service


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
        self.assertEqual((code, out.strip(), err), (0, "The server has ended.", ""))
        self.assertFalse((self.dirs.state / "server.json").exists(),
                         "the command returned before the server had ended")
        self.assertTrue(self.ended(thread))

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
        # copy's: the request carries this copy's owner token, and the other refuses it.
        theirs = self.serve(other)
        self.assertEqual(self.run_command("server", "stop")[0], 0)
        self.assertTrue(self.ended(mine))
        files.write_json(self.dirs.state / "server.json",
                         json.loads((other.state / "server.json").read_text()))
        code, out, err = self.run_command("server", "stop")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("needs the owner token", err)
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


class EndsWithoutAnswering(Case):
    def test_a_server_that_ends_before_it_answers_has_still_ended(self):
        """The answer and the end race each other. A connection that breaks after the request
        was sent is not a refusal, and the state file still tells when the server is gone."""
        state = self.dirs.state / "server.json"

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                body = b'{"ok": true}'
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
