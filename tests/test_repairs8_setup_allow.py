"""Whether a recorder runs that can have the desktop ask, as `jobos client allow` decides it on
Linux: by the lock on the ring, as `jobos client status` does, and by the age of the status file
where the lock does not tell.

The lock is the system's own. `tests/test_repairs7_lock.py` has the ring and holds what the
lock tells.
"""

import contextlib
import io
import json
import time
from pathlib import Path
from unittest import main, mock

from jobos import cli, files, paths
from jobos.client import cli as client_cli
from tests import test_repairs7_lock as locks

NOT_RUNNING = ("jobos: the recorder is not running, and it is the recorder that asks the desktop. "
               "Start it with: jobos client run\n")
SHARED = ("If the desktop asks which screen to share, choose the whole screen and allow it.\n"
          "The desktop shares the screen with the recorder, and will not ask again unless the "
          "share is ended.\n")
WRITE_JSON = files.write_json


class Allow(locks.Ring):
    def setUp(self):
        super().setUp()
        self.requests = []
        for target, name, put in ((client_cli, "_system", lambda: "linux"),
                                  (client_cli, "_starts_at_login", lambda: False),
                                  (files, "write_json", self.answered_at_once)):
            self.enterContext(mock.patch.object(target, name, put))

    def answered_at_once(self, path, value, **more):
        """Write the file. A request has its answer in the same moment, as from a recorder
        whose person allows the share."""
        WRITE_JSON(path, value, **more)
        if Path(path).name == "allow-screen.request":
            self.requests.append(value["id"])
            WRITE_JSON(Path(path).with_name("capture.json"),
                       {"consent": "granted", "error": "", "consent_request": value["id"]})

    def wrote(self, ago):
        """The status file of a recorder, written `ago` seconds before now."""
        Path(self.ring, "status.json").write_text(json.dumps(locks.status(time.time() - ago)),
                                                  encoding="utf-8")

    def allow(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["client", "allow"])
        return code, out.getvalue(), err.getvalue()

    def test_a_recorder_that_was_ended_a_moment_ago_is_not_asked(self):
        """It was ended from outside: its status file is new, and nobody holds the lock."""
        self.lock.touch()
        self.wrote(ago=2)
        self.assertEqual(self.allow(), (1, "", NOT_RUNNING))
        self.assertEqual(self.requests, [])
        self.assertFalse((paths.dirs().state / "allow-screen.request").exists())

    def test_a_recorder_that_holds_the_ring_is_asked_however_old_its_status_is(self):
        self.hold()
        for ago in (2, 3600):
            with self.subTest(ago=ago):
                self.wrote(ago)
                self.assertEqual(self.allow(), (0, SHARED, ""))
        self.assertEqual(len(self.requests), 2)

    def test_where_the_lock_does_not_tell_the_age_of_the_status_does(self):
        """As for a ring without the lock's file, which an older JobOS leaves."""
        self.wrote(ago=2)
        self.assertEqual(self.allow(), (0, SHARED, ""))
        self.wrote(ago=3600)
        self.assertEqual(self.allow(), (1, "", NOT_RUNNING))
        self.assertEqual(len(self.requests), 1)
        self.assertFalse(self.lock.exists(), "asking makes no lock")


if __name__ == "__main__":
    main()
