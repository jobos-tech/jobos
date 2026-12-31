"""The command that starts Hermes's gateway anew, wherever a text of JobOS names it: with the
profile for which it is. Without one, Hermes takes the agent that the person has chosen for their
commands, and the restart of another agent leaves the gateway with the plugin that it has
(`jobos.hermes.gateway_restart`)."""

import re
import unittest
from pathlib import Path

import jobos
from jobos import hermes
from jobos.server import autopilot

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
        self.assertIn(hermes.gateway_restart({"profile": None}).strip("`"),
                      autopilot.because("old_gateway"))
        for why in autopilot.RESTS:
            self.assertNotRegex(autopilot.because(why), "[{}]")


if __name__ == "__main__":
    unittest.main()
