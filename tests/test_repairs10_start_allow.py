"""`jobos client allow` where the recorder's settings say `"capture": "none"`. The recorder loads no
capture module then, and it is a capture module that would read the request and ask the system.
`jobos setup` asks through the same code.
"""

import contextlib
import io
import json
import time
import unittest
from unittest import mock

from jobos import files, paths, setup
from jobos.client import cli as client_cli
from jobos.client import pairing
from jobos.client.recorder import macos, windows
from tests import test_recorder_modules_check as checks
from tests import test_repairs9_client_allow as asking
from tests import test_setup as first_runs

NOTHING = ("Nothing is asked: the recorder's settings say `\"capture\": \"none\"`, and the "
           "recorder then records what they name without asking the system for anything.")
NONE = {"capture": "none", "display": ":7", "far_source": "far.monitor", "near_source": "mic"}


class TheCommand(checks.Case):
    def setUp(self):
        super().setUp()
        self.configure(app=asking.application(self.tmp), **NONE)
        # A command that asks all the same is not waited for.
        self.enterContext(mock.patch.object(client_cli, "ALLOW_SECONDS", 0.1))
        self.asks = self.enterContext(mock.patch.object(macos, "ask", return_value=None))

    def allow(self, system):
        with mock.patch.object(client_cli, "_system", lambda: system):
            return self.client("allow")

    def test_it_says_in_one_sentence_that_nothing_is_asked(self):
        for system in ("linux", "darwin"):
            with self.subTest(system):
                self.assertEqual(self.allow(system), (0, [NOTHING], ""))
        self.asks.assert_not_called()

    def test_a_recorder_that_runs_is_left_no_request(self):
        ring = pairing.ring_dir(paths.prepare(paths.dirs()))
        ring.mkdir(parents=True, exist_ok=True)
        (ring / "status.json").write_text(json.dumps({
            "written_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}), encoding="utf-8")
        with mock.patch.object(files, "write_json", wraps=files.write_json) as wrote:
            self.assertEqual(self.allow("linux"), (0, [NOTHING], ""))
        wrote.assert_not_called()

    def test_windows_keeps_its_own_sentence(self):
        with mock.patch.object(windows, "microphone_allowed", lambda: True):
            code, [said], err = self.allow("win32")
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(said.startswith("Nothing to allow: Windows lets a program record "), said)


class TheSetup(first_runs.Computer):
    """The recorder that runs was started before the settings said so, and waits to be allowed."""

    def test_it_announces_no_question(self):
        (self.dirs.config / "recorder.json").write_text(json.dumps(dict(
            NONE, app=asking.application(self.tmp))), encoding="utf-8")
        self.recorder("consent_needed")
        for system in ("linux", "darwin"):
            for started in ("login", "hand"):
                with self.subTest(system, started=started):
                    flow = setup.Setup(first_runs.Person(), self.starts, job="Acme Ltd",
                                       system=system, clock=self.clock, sleep=self.clock.sleep)
                    flow.dirs, flow.started["client"] = self.dirs, started
                    out, err = io.StringIO(), io.StringIO()
                    with mock.patch.object(client_cli, "_allow", asking.ALLOW), \
                            mock.patch.object(client_cli, "ALLOW_SECONDS", 0.1), \
                            mock.patch.object(client_cli, "_system", lambda: system), \
                            mock.patch.object(macos, "ask", return_value=None), \
                            contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                        goes_on = flow.allow()
                    self.assertEqual((goes_on, out.getvalue(), err.getvalue()),
                                     (True, f"{NOTHING}\n", ""))


if __name__ == "__main__":
    unittest.main()
