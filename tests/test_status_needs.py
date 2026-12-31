"""`jobos client status` names a program that the recorder needs and that is gone. A recorder that
runs goes on without it, because what it has started keeps its file open, so nothing else shows it
before the next start. And `jobos client check` names what is missing with the line that brings
it."""

import contextlib
import io
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos import about, cli, paths
from jobos.client import cli as client_cli
from jobos.client import pairing
from jobos.client.recorder import needs, supervisor
from tests import test_client_describe as described

ONE = ("The recorder needs ffmpeg, which is missing here. It can go on with what runs already, and "
       "not after its next start. `jobos client check` says how to get it.")


class ThisComputer(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.gone = ["ffmpeg"]
        for patch in (mock.patch.dict(os.environ, {"JOBOS_HOME": tmp.name}),
                      mock.patch.object(client_cli, "_starts_at_login", lambda: False),
                      mock.patch.object(needs, "programs_gone", lambda cfg, system: self.gone)):
            self.enterContext(patch)
        self.dirs = paths.prepare(paths.dirs())
        self.ring = pairing.ring_dir(self.dirs)
        self.ring.mkdir(parents=True)
        self.recorder()

    def paired(self):
        pairing.save(self.dirs, pairing.Pairing(
            server="http://127.0.0.1:1", client="c_0123456789ab", token="a token",
            job={"slug": "acme", "name": "Acme Ltd"}))

    def recorder(self, written=None):
        found = dict(described.status("recording", written=written or time.time()),
                     jobos=about.version())
        Path(self.ring, "status.json").write_text(json.dumps(found), encoding="utf-8")

    def client(self, *words, status=0):
        """The lines that `jobos client WORDS` prints."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["client", *words])
        self.assertEqual((code, err.getvalue()), (status, ""))
        return out.getvalue().splitlines()


class TheStatus(ThisComputer):
    def test_a_program_that_is_gone_is_named_behind_what_the_recorder_does(self):
        self.paired()
        said = self.client("status")
        self.assertEqual(said.count(ONE), 1)
        self.assertLess(said.index("The recorder is recording the screen and the sound."),
                        said.index(ONE))
        self.gone = ["ffmpeg", "pactl"]
        self.assertIn(ONE.replace("ffmpeg, which is", "ffmpeg and pactl, which are")
                      .replace("get it.", "get them."), self.client("status"))

    def test_of_a_recorder_that_does_not_run_nothing_is_said_to_go_on(self):
        self.paired()
        self.recorder(written=time.time() - 3600)
        self.assertIn("The recorder needs ffmpeg, which is missing here. `jobos client check` says "
                      "how to get it.", self.client("status"))

    def test_where_all_are_there_and_where_nobody_is_to_be_recorded_nothing_is_said(self):
        self.assertNotIn("The recorder needs", " ".join(self.client("status")))
        self.paired()
        self.gone = []
        self.assertNotIn("The recorder needs", " ".join(self.client("status")))

    def test_settings_that_cannot_be_read_leave_the_status_as_it_is(self):
        self.paired()
        for error in (ValueError("no JSON"), PermissionError(13, "Permission denied")):
            with mock.patch.object(supervisor, "load_config", side_effect=error):
                self.assertNotIn("The recorder needs", " ".join(self.client("status")))


class TheCheck(ThisComputer):
    def test_something_that_it_records_without_is_named_with_its_line_and_is_no_failure(self):
        found = [needs.Need("ffmpeg", True, "/usr/bin/ffmpeg"),
                 needs.Need("GStreamer's x264enc", False, "it is for later", packages=("ugly",),
                            spare=True)]
        with mock.patch.object(needs, "check", lambda cfg, system: found), \
                mock.patch.object(needs, "_planned", lambda names: True), \
                mock.patch.object(client_cli, "_system", lambda: "linux"):
            self.assertEqual(self.client("check"), [
                "ok       ffmpeg: /usr/bin/ffmpeg",
                "missing  GStreamer's x264enc: it is for later",
                "1 of 2 missing. The recorder records without it now.",
                "This line installs what is missing, and asks for your password:", "",
                "    sudo apt install ugly"])


if __name__ == "__main__":
    unittest.main()
