"""The page of a server that goes on while an update replaces the installed files under it.

The page and the server that answers it belong together: a newer page expects answers that an
older server does not give, and shows its days as empty. So a server answers with the page that
it was started with.

The servers here are real ones, on free ports and for a temporary account. A directory stands
for the installed package, and a test replaces the page's files in it as an update does.
"""

import http.client
import importlib.resources
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from jobos import paths
from jobos.server import page, run

ROOT = Path(__file__).resolve().parent.parent

LIMIT = 60
"""Seconds a test waits at most for what is due at once."""

NAMES = {address: name for address, (name, _) in page.FILES.items()}
"""The page's own addresses, and the file behind each."""

OPENED = """import sys

opened = []


def note(event, given):
    if event == "open" and "pagefiles" in str(given[0]):
        opened.append(str(given[0]))


sys.addaudithook(note)
from jobos import cli

code = cli.main(["server", "page"])
before = len(opened)
from jobos.server import page

page.file("page.css")
print(before, len(opened), file=sys.stderr)
sys.exit(code)
"""
"""`jobos server page` in a program that counts how often one of the page's files is opened:
by the command, its imports among it, and then by a reading of one of them, which shows that
such an opening is seen."""


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.enterContext(mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.tmp / "home")}))
        self.dirs = paths.prepare(paths.dirs())

    def serve(self):
        """Start a server. It ends with the test at the latest."""
        self.stop, ready = threading.Event(), threading.Event()
        self.server = threading.Thread(target=run.serve, args=(self.dirs,), kwargs={
            "listen": "127.0.0.1:0", "stop": self.stop, "ready": ready})
        self.server.start()
        self.addCleanup(self.server.join, LIMIT)
        self.addCleanup(self.stop.set)
        while not ready.wait(0.05):
            self.assertTrue(self.server.is_alive(), "the server did not start")

    def end(self):
        self.stop.set()
        self.server.join(LIMIT)
        self.assertFalse(self.server.is_alive(), "the server did not end")

    def ask(self, address):
        """What the server answers a browser on this computer: the status and the body."""
        port = json.loads((self.dirs.state / "server.json").read_text(encoding="utf-8"))["port"]
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=LIMIT)
        try:
            connection.request("GET", address)
            response = connection.getresponse()
            return response.status, response.read()
        finally:
            connection.close()


class Updated(Case):
    """A server, and an update of the package that it runs from."""

    def setUp(self):
        super().setUp()
        self.installed = self.tmp / "installed"
        self.install("first")
        found = importlib.resources.files
        self.enterContext(mock.patch.object(
            importlib.resources, "files",
            lambda package: self.installed if package == "jobos.server" else found(package)))

    def install(self, version):
        """Put the page's files of a version where the installed ones lie."""
        shutil.rmtree(self.installed, ignore_errors=True)
        (self.installed / "pagefiles").mkdir(parents=True)
        for name in NAMES.values():
            (self.installed / "pagefiles" / name).write_bytes(self.wrote(name, version)[1])

    @staticmethod
    def wrote(name, version):
        """The answer that gives a file of that version."""
        return 200, f"{name} of the {version} version".encode()

    def test_a_server_shows_the_page_that_it_was_started_with(self):
        self.serve()
        self.install("second")
        for turn in ("at first", "again"):
            for address, name in NAMES.items():
                with self.subTest(address=address, asked=turn):
                    self.assertEqual(self.ask(address), self.wrote(name, "first"))

    def test_each_file_is_read_when_the_server_starts_and_not_when_it_is_first_asked_for(self):
        """An update can come between the two. Here no file can be read after the start."""
        self.serve()
        shutil.rmtree(self.installed)
        for address, name in NAMES.items():
            with self.subTest(address=address):
                self.assertEqual(self.ask(address), self.wrote(name, "first"))

    def test_the_server_that_is_started_after_the_update_shows_the_newer_page(self):
        self.serve()
        self.end()
        self.install("second")
        self.serve()
        for address, name in NAMES.items():
            with self.subTest(address=address):
                self.assertEqual(self.ask(address), self.wrote(name, "second"))

    def test_a_file_that_cannot_be_read_costs_the_page_and_not_the_server(self):
        """A server is there to take recordings, so it starts beside a page that is damaged. A
        request for the file looks for it again, and the log says why it fails."""
        damaged = self.installed / "pagefiles" / "page.css"
        damaged.unlink()
        self.serve()
        self.assertEqual(self.ask("/v1/health")[0], 200)
        with self.assertLogs("jobos.server", "ERROR") as logged:
            self.assertEqual(self.ask("/page/page.css")[0], 507)
        self.assertIn("page.css", logged.records[0].getMessage())
        self.install("second")
        self.assertEqual(self.ask("/page/page.css"), self.wrote("page.css", "second"))
        for address in ("/", "/page/page.js"):
            self.assertEqual(self.ask(address), self.wrote(NAMES[address], "first"), address)


class Command(Case):
    """`jobos server page`, which prints an address and shows no page itself."""

    def test_the_command_that_prints_the_address_reads_none_of_the_files(self):
        self.serve()
        done = subprocess.run([sys.executable, "-B", "-c", OPENED], capture_output=True, text=True,
                              cwd=ROOT, timeout=LIMIT)
        self.assertEqual((done.returncode, done.stderr), (0, "0 1\n"))
        self.assertIn("/#ticket=", done.stdout)


if __name__ == "__main__":
    unittest.main()
