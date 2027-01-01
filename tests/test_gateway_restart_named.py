"""The command that starts Hermes's gateway anew, wherever a text of JobOS names it: with the
profile for which it is. Without one, Hermes takes the agent that the person has chosen for their
commands, and the restart of another agent leaves the gateway with the plugin that it has
(`jobos.hermes.gateway_restart`). And what is said behind it where Hermes has no service for its
gateway: the command is the gateway itself then, until somebody closes its terminal."""

import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import jobos
from jobos import hermes, paths
from jobos.server import asking, autopilot

IN_ITS_TERMINAL = hermes.in_its_terminal        # unreplaced
HALF = ", in a terminal that has to stay open"

TEXTS = {".py", ".js", ".html", ".md", ".yaml", ".sh", ".ps1", ".json", ".txt"}

WITHOUT = re.compile(r"\bhermes gateway (?:re)?start\b")
"""The command for no agent in particular."""


def names_it_without_a_profile(text):
    """Whether a file has it so, also where a string of its source goes on in the next line."""
    joined = re.sub(r"(['\"`])\s*(?:\+\s*|\\\s*)?[fr]*\1", "", text)
    return bool(WITHOUT.search(re.sub(r"\s+", " ", joined)))


class Named(unittest.TestCase):
    def test_every_text_names_it_with_its_profile(self):
        files = [path for path in Path(jobos.__file__).parent.rglob("*") if path.suffix in TEXTS]
        self.assertGreater(len(files), 200)
        self.assertEqual([path.name for path in files if names_it_without_a_profile(
            path.read_text(encoding="utf-8"))], [])

    def test_the_look_sees_a_command_that_is_cut_by_the_end_of_a_line(self):
        for text in ("do (hermes gateway restart)",
                     'x = ("to be (hermes "\n     "gateway restart)")',
                     "say(`run hermes gateway ` +\n  `start`)", 'f"hermes " f"gateway\nrestart"'):
            with self.subTest(text=text):
                self.assertTrue(names_it_without_a_profile(text))
        self.assertFalse(names_it_without_a_profile(
            f"{hermes.by_hand('default', 'gateway restart')} or `hermes -p acme gateway start`"))

    def test_the_reason_of_the_autopilot_has_the_command_that_jobos_names_elsewhere(self):
        for half in ("", HALF):
            with self.subTest(half=half), \
                    mock.patch.object(hermes, "in_its_terminal", lambda half=half: half):
                self.assertIn(f"({hermes.gateway_restart({'profile': None}).replace('`', '')})",
                              autopilot.because("old_gateway"))
        for why in autopilot.RESTS:
            self.assertNotRegex(autopilot.because(why), "[{}]")


class WhereItDoesNotComeBack(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name)
        self.units = self.top / "config" / "systemd" / "user"
        for directory in (self.units, self.top / "system"):
            directory.mkdir(parents=True)
        for patch in (mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.top / "config")}),
                      mock.patch.object(hermes, "UNITS", self.top / "system"),
                      mock.patch.object(hermes, "LAUNCHED", self.top / "launched.plist")):
            self.enterContext(patch)

    def test_it_comes_back_where_the_system_runs_the_gateway(self):
        """Hermes writes a file for it, which it names after the agent where that has a gateway of
        its own. On Windows the gateway starts apart from the terminal in every case."""
        for system, half in (("linux", HALF), ("darwin", HALF), ("win32", "")):
            self.assertEqual(IN_ITS_TERMINAL(system), half, system)
        (self.units / "jobos-server.service").touch()
        self.assertEqual(IN_ITS_TERMINAL("linux"), HALF, "another program's")
        for file in (self.units / "hermes-gateway.service", self.top / "launched.plist",
                     self.units / "hermes-gateway-acme-agent.service",
                     self.top / "system" / "hermes-gateway.service"):
            with self.subTest(file=file.name):
                file.touch()
                its, other = (("darwin", "linux") if file.suffix == ".plist" else
                              ("linux", "darwin"))
                self.assertEqual((IN_ITS_TERMINAL(its), IN_ITS_TERMINAL(other)), ("", HALF))
                file.unlink()

    def test_every_text_with_the_command_says_it(self):
        """What a page or `jobos hermes remove` says is with their own tests."""
        default, own = ("`hermes -p default gateway restart`",
                        "`hermes -p acme-agent gateway restart`")
        texts = asking.Asking(None, paths.dirs({"JOBOS_HOME": str(self.top)}))
        for half in ("", HALF):
            with self.subTest(half=half), \
                    mock.patch.object(hermes, "in_its_terminal", lambda half=half: half), \
                    mock.patch.object(texts, "_agent", lambda job: None), \
                    mock.patch.object(texts, "install", lambda job: ""):
                self.assertEqual(hermes.gateway_restart({"profile": None}), default + half)
                self.assertEqual(hermes.gateway_restart({"profile": "acme-agent"}), (
                    f"{default}, or, where this agent has a gateway of its own, after {own}{half}"))
                self.assertEqual(texts._says("old_gateway", "acme"), {
                    "says": "Hermes's gateway has not loaded JobOS's present tools. This starts "
                            f"it anew{half}:", "does": default.strip("`")})


if __name__ == "__main__":
    unittest.main()
