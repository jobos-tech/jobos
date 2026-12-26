"""What the tests of the reader's pass, its worker and its commands have in common.

`Served` is a test with a server of its own: the real listener on a free port of this
computer, with its records in a temporary place and a clock that the test can set ahead.
"""

from __future__ import annotations

import tempfile
import threading
import time
import unittest
from pathlib import Path

from jobos import paths
from jobos.client.api import Api
from jobos.server import run as server_run
from jobos.server.app import Service, make_server
from jobos.server.archive import Archive
from jobos.server.store import Store


class Served(unittest.TestCase):
    """A server with the job `acme`, for which computers can be paired."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.ahead = 0.0
        self.server_dirs = self.home("server")
        self.store = Store(server_run.store_path(self.server_dirs), clock=self.now)
        self.addCleanup(self.store.close)
        listener = make_server(Service(self.store, Archive(self.server_dirs.data),
                                       "owner-token-of-the-test", clock=self.now))
        self.addCleanup(listener.server_close)
        threading.Thread(target=listener.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(listener.shutdown)
        self.url = "http://%s:%s" % listener.server_address[:2]
        self.store.add_job("acme", "Acme Ltd")
        self.tasks = self.store.tasks

    def home(self, name: str) -> paths.Dirs:
        """The directories of a copy of JobOS that has `name` as its `JOBOS_HOME`."""
        return paths.prepare(paths.dirs(env={"JOBOS_HOME": str(self.tmp / name)}))

    def now(self) -> float:
        """The server's clock: this computer's, set `ahead` by as many seconds."""
        return time.time() + self.ahead

    def computer(self, name: str = "laptop", job: str = "acme"):
        """A computer that is paired with the server: the client and its token."""
        return self.store.pair(self.store.invite(job), name, "linux")

    def api(self, token: str | None = None, **more) -> Api:
        api = Api(self.url, token, timeout=20, **more)
        self.addCleanup(api.close)
        return api
