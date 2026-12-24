import contextlib
import http.client
import io
import json
import os
import stat
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from jobos import cli, paths
from jobos.server import run
from jobos.server.store import Store


class ServerCommands(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "home"
        patch = mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.home)})
        patch.start()
        self.addCleanup(patch.stop)

    def run_command(self, *words):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(words))
        return code, out.getvalue(), err.getvalue()

    def test_a_job_is_added_listed_and_invited_to(self):
        code, out, _ = self.run_command("server", "job", "list")
        self.assertEqual(code, 0)
        self.assertIn("No jobs yet", out)
        code, out, _ = self.run_command("server", "job", "add", "acme", "--name", "Acme Ltd")
        self.assertEqual((code, out.strip()), (0, "Added the job acme (Acme Ltd)."))
        code, out, _ = self.run_command("server", "job", "list", "--json")
        self.assertEqual([job["slug"] for job in json.loads(out)], ["acme"])

        code, out, _ = self.run_command("server", "invite", "acme", "--json")
        invite = json.loads(out)
        self.assertEqual(invite["url"], "http://127.0.0.1:8760")
        self.assertEqual(invite["command"], f"jobos client join {invite['url']} {invite['code']}")
        store = Store(run.store_path(paths.dirs()))
        self.addCleanup(store.close)
        client, _ = store.pair(invite["code"], "laptop", "linux")
        self.assertEqual(client.job, "acme")

        code, out, _ = self.run_command("server", "clients")
        self.assertIn(client.id, out)
        self.assertIn("never reported", out)
        code, out, _ = self.run_command("server", "revoke", client.id)
        self.assertEqual(code, 0)
        code, out, _ = self.run_command("server", "clients")
        self.assertIn("revoked", out)

    def test_what_the_records_refuse_is_one_line_and_a_failure(self):
        self.run_command("server", "job", "add", "acme")
        for words in (("server", "job", "add", "acme"), ("server", "job", "add", "Bad Name"),
                      ("server", "invite", "nowhere"), ("server", "revoke", "c_missing")):
            code, out, err = self.run_command(*words)
            self.assertEqual(code, 1, words)
            self.assertTrue(err.startswith("jobos: "), err)
            self.assertEqual(len(err.strip().splitlines()), 1, err)

    def test_the_address_given_to_clients(self):
        dirs = paths.prepare(paths.dirs())
        self.assertEqual(run.client_url(dirs), "http://127.0.0.1:8760")
        self.assertEqual(run.client_url(dirs, "192.0.2.10:9000"), "http://192.0.2.10:9000")
        self.assertEqual(run.client_url(dirs, "[::1]:9000"), "http://[::1]:9000")
        with mock.patch("jobos.server.run.socket.gethostname", return_value="tower"):
            self.assertEqual(run.client_url(dirs, "0.0.0.0:8760"), "http://tower:8760")
        (dirs.config / "server.json").write_text(
            json.dumps({"url": "https://jobos.example.com/", "listen": "0.0.0.0:1"}))
        self.assertEqual(run.client_url(dirs), "https://jobos.example.com")
        code, out, _ = self.run_command("server", "job", "add", "acme")
        code, out, _ = self.run_command("server", "invite", "acme", "--url", "http://tower:8760/")
        self.assertIn("jobos client join http://tower:8760 ", out)

    def test_an_address_to_listen_on_is_host_and_port(self):
        self.assertEqual(run.parse_listen("127.0.0.1:8760"), ("127.0.0.1", 8760))
        self.assertEqual(run.parse_listen("[::1]:80"), ("::1", 80))
        for bad in ("8760", "host:", ":80", "host:port", "host:70000"):
            with self.assertRaises(ValueError, msg=bad):
                run.parse_listen(bad)

    @unittest.skipUnless(os.name == "posix", "mode bits are a POSIX matter")
    def test_the_servers_files_are_for_their_owner_alone(self):
        self.run_command("server", "job", "add", "acme")
        dirs = paths.dirs()
        for directory in (self.home, dirs.config, dirs.data, dirs.state):
            self.assertEqual(stat.S_IMODE(directory.stat().st_mode), 0o700, directory)
        token = run.owner_token(dirs)
        self.assertEqual(stat.S_IMODE((dirs.config / "owner-token").stat().st_mode), 0o600)
        self.assertEqual(run.owner_token(dirs), token, "the token is made once")


class Serving(unittest.TestCase):
    def test_the_server_runs_answers_and_stops(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"JOBOS_HOME": tmp}):
                dirs = paths.prepare(paths.dirs())
            stop, ready = threading.Event(), threading.Event()
            thread = threading.Thread(
                target=run.serve, args=(dirs,), kwargs={"listen": "127.0.0.1:0", "stop": stop,
                                                        "ready": ready})
            thread.start()
            try:
                self.assertTrue(ready.wait(10))
                running = json.loads((dirs.state / "server.json").read_text())
                connection = http.client.HTTPConnection("127.0.0.1", running["port"], timeout=10)
                connection.request("GET", "/v1/owner/jobs",
                                   headers={"Authorization": f"Bearer {run.owner_token(dirs)}"})
                response = connection.getresponse()
                self.assertEqual((response.status, json.loads(response.read())),
                                 (200, {"jobs": []}))
                connection.close()
            finally:
                stop.set()
                thread.join(10)
            self.assertFalse(thread.is_alive())
            self.assertFalse((dirs.state / "server.json").exists())


if __name__ == "__main__":
    unittest.main()
