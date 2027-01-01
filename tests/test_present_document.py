"""What the documents say of the questions about the last minutes holds of the code: for how long is
waited, how often a film is closed and when, which file asks for it, and which question causes it.
"""

import unittest

from jobos.client import front_log
from jobos.client.recorder import supervisor
from jobos.hermes_plugin import schemas, tools, words
from jobos.server import present, text_pass
from tests.documents import read
from tests.test_fast_told_documents import section as part

NUMBERS = {1: "one", 12: "twelve", 15: "fifteen", 20: "twenty"}


class Case(unittest.TestCase):
    def says(self, text, *sentences):
        for sentence in sentences:
            with self.subTest(sentence=sentence):
                self.assertIn(sentence, text)


class TheDesign(Case):
    def setUp(self):
        self.part = part("ARCHITECTURE.md", "### The last minutes")

    def test_the_waits_and_the_limits(self):
        shortest, near = (NUMBERS[seconds] for seconds in (supervisor.SHORTEST_SECONDS,
                                                           supervisor.NEAR_A_CUT_SECONDS))
        self.says(self.part, f"for {present.LONGEST:.0f} seconds at the most",
                  f"for {sum(words.UP_TO_NOW)} seconds at the most (`UP_TO_NOW`)",
                  f"after {words.UP_TO_NOW[0]} of them",
                  f"`minutes` of {tools.LATELY // 60} or less",
                  f"one of the last {tools.LATELY // 60} minutes that has not arrived",
                  "The recorder is asked once a minute at the most",
                  f"a film has at least {shortest} seconds",
                  f"one within {near} seconds of the end of its period is left to that end")
        self.assertEqual(present.EVERY, 60)
        self.assertEqual(text_pass.LOOK / text_pass.SOON, 8, "four times a second, not every two")
        self.says(self.part, "looks four times a second", "ten minutes at the most")
        self.assertEqual(text_pass.LONGEST, 600)

    def test_the_files_and_the_module_by_their_names(self):
        self.says(self.part, "`jobos/server/present.py`", f"`{text_pass.HURRY}`")
        early = part("ARCHITECTURE.md", "### Store and forward")
        self.says(early, f"`{supervisor.film_request('').name}`", "`Ring.close_on_request`",
                  f"Once its film has {NUMBERS[supervisor.SHORTEST_SECONDS]} seconds")
        waits = {who: seconds for who, (_why, seconds) in supervisor.ASKED_BY.items()}
        self.assertEqual(waits, {supervisor.SETUP: 600, supervisor.QUESTION: 60})
        self.says(early, "after ten minutes it is removed", "removed after one minute")

    def test_the_address_stands_in_the_list(self):
        self.assertIn("POST /v1/owner/jobs/<job>/now ", read("ARCHITECTURE.md"))


class TheGuides(Case):
    def test_an_agent(self):
        text = part("docs/agents.md", "## Giving a Hermes agent the recordings")
        self.says(text, "are answered up to the moment at which you ask, where the server runs on "
                        "the recorded computer",
                  "which takes up to half a minute",
                  "While nothing is recorded, as during a pause, nothing is waited for",
                  "up to this moment for the last 15 minutes or less",
                  f"That takes up to {NUMBERS[sum(words.UP_TO_NOW)]} seconds, and once in a minute at "
                  "the most")
        self.assertIn("The third sends the agent to the tools anew", read("docs/agents.md"))
        for schema in (schemas.ACTIVITY, schemas.SCREEN):
            self.assertIn("half a minute", schema["description"])

    def test_the_recorder(self):
        self.says(part("docs/capture.md", "### Where a file begins"),
                  "the one that is being recorded when an agent is asked about the last minutes",
                  "It has twenty seconds at the least", "once a minute at the most")

    def test_the_log_of_the_windows_and_the_reading(self):
        self.assertEqual(front_log.QUIET_SECONDS, 10, "after which a file counts as complete")
        self.assertIn("or at once where an agent is asked about the last minutes",
                      " ".join(read("docs/privacy.md").split()))
        self.assertIn("goes before all others and is read without the rests, which are taken "
                      "afterward", " ".join(read("docs/screen-words.md").split()))


if __name__ == "__main__":
    unittest.main()
