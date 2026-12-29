"""What the documents say of the records of meetings that come by themselves holds of the code."""

import re
import unittest
from pathlib import Path

from jobos import hermes_plugin, hermes_records
from jobos.hermes_plugin import following
from jobos.server import records

TOP = Path(__file__).parents[1]


def section(path, title):
    """The text of one section, in one line."""
    text = (TOP / path).read_text(encoding="utf-8")
    level = title.split(" ")[0]
    after = text.split(f"\n{title}\n", 1)[1]
    return " ".join(re.split(rf"\n#{{1,{len(level)}}} ", after, maxsplit=1)[0].split())


class Documents(unittest.TestCase):
    def setUp(self):
        self.told = section("ARCHITECTURE.md", "### The record of a meeting that comes by itself")
        self.guide = section("docs/agents.md", "### The record of each meeting")
        self.status = section("docs/agents.md",
                              "### What comes by itself, and what stands in the way")

    def says(self, text, *sentences):
        for sentence in sentences:
            with self.subTest(sentence=sentence):
                self.assertIn(sentence, text)

    def test_the_numbers_of_the_thread(self):
        self.says(self.told,
                  f"asks {following.FIRST_SECONDS} seconds after the load and then every "
                  f"{following.EVERY_SECONDS} seconds",
                  f"is {following.FRESH_SECONDS} seconds old at the most",
                  f"which counts as no try, and waits for {following.AGAIN_SECONDS // 60} minutes")
        self.assertEqual(following.OLDER_SECONDS, 3600)
        self.says(self.told, "A server from before the question is asked once an hour.")
        self.assertLessEqual(following.EVERY_SECONDS, 30)
        self.says(self.guide, "A gateway that runs goes by such a change within half a minute.")

    def test_the_numbers_of_the_server(self):
        self.assertEqual((records.TRY_SECONDS, records.TRIES, records.RECENT),
                         (15 * 60, 3, 24 * 3600))
        self.says(self.guide, "Where a run brings no record within fifteen minutes, the meeting is "
                              "given to another one, three times in all.",
                  "one that ended more than 24 hours before the agent could ask for it")
        self.says(self.status, "A meeting of the last 24 hours has no record after three runs.")

    def test_the_names_of_the_code(self):
        self.says(self.told, f"`{following.NAME}`", f"the skill `{following.SKILLS[0]}`",
                  *(f"`{role}`" for role in following.ROLES), "`jobos/hermes_status.py`",
                  "`jobos/hermes_records.py`")
        self.assertLessEqual({"records", "deliver"}, set(hermes_plugin.SETTINGS))
        self.assertIn("`origin` Hermes would then choose a chat by itself", self.told)
        self.assertFalse(hermes_records.held_against("inbox", {})[0])

    def test_the_time_is_told_as_minutes_after_the_end(self):
        """How long a silence has to be is the server's to say, and it changes."""
        manifest = (TOP / "jobos/hermes_plugin/plugin.yaml").read_text(encoding="utf-8")
        skill = (TOP / "jobos/hermes_plugin/skills/meeting/SKILL.md").read_text(encoding="utf-8")
        for name, text in (("the guide", self.guide), ("the architecture", self.told),
                           ("the manifest", manifest), ("the skill", skill)):
            with self.subTest(name):
                self.assertNotRegex(text, r"(?i)\bsilen(t|ce)\b.{0,60}seconds|seconds of silence")
        self.says(self.guide, "a few minutes after the meeting's end")

    def test_what_is_off_until_the_person_says_so(self):
        self.says(self.guide, "Nothing of this happens until you have named a place.",
                  "Without a terminal it asks nothing and turns nothing on")
        self.assertFalse(following.is_on(hermes_plugin.SETTINGS["records"]))
        self.assertEqual(following.place(hermes_plugin.SETTINGS["deliver"]), "")


if __name__ == "__main__":
    unittest.main()
