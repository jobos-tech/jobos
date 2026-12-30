"""What the plugin tells an agent in a chat whose questions are asked on the server's page
(`section.PAGE`), and by what it knows such a chat."""

import os
import re
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from jobos import hermes_plugin
from jobos.hermes_plugin import section
from jobos.hermes_plugin.tools import Failed


class OfThePage(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name) / "state"
        self.place = self.state / "ask"
        self.place.mkdir(parents=True)
        self.settings = hermes_plugin.SETTINGS | {
            "job": "acme", "state_file": str(self.state / "server.json")}
        patch = mock.patch.object(section, "Server", side_effect=Failed("no server here"))
        patch.start()
        self.addCleanup(patch.stop)

    def told(self, session, **settings):
        """The section for a chat of which Hermes says this."""
        return section.content(lambda: self.settings | settings)(session)

    def test_a_chat_in_the_servers_directory_is_told_how_the_page_shows_an_answer(self):
        """Hermes gives a mapping that nobody can write into, with texts alone."""
        told = self.told(types.MappingProxyType({"session_id": "s", "cwd": str(self.place)}))
        self.assertTrue(told.endswith(section.PAGE), told)
        self.assertIn("[10:17](jobos:2026-03-14T10:17)", section.PAGE)

    def test_the_tool_that_it_is_not_to_call_is_one_that_it_has(self):
        named = re.findall(r"`(jobos_\w+)`", section.PAGE)
        self.assertEqual(named, ["jobos_screen"])
        self.assertIn(named[0], [schema["name"] for schema, _ in hermes_plugin.TOOLS])

    def test_every_other_chat_is_told_nothing_of_it(self):
        other = self.state / "other" / "ask"
        other.mkdir(parents=True)
        for session in (None, {}, {"cwd": ""}, {"cwd": None}, {"cwd": str(self.state)},
                        {"cwd": str(other)}, {"cwd": str(self.state / "nowhere")}, "a text"):
            with self.subTest(session=session):
                told = self.told(session)
                self.assertIn("works for the job `acme`", told)
                self.assertNotIn(section.PAGE, told)

    def test_an_agent_that_knows_no_state_file_is_told_nothing_of_it(self):
        for kept in ("", None):
            self.assertNotIn(section.PAGE, self.told({"cwd": str(self.place)}, state_file=kept))
            self.assertIsNone(section.asked_in({"state_file": kept}))
        self.assertIsNone(section.asked_in({}))

    @unittest.skipUnless(hasattr(os, "symlink") and os.name == "posix", "needs a link")
    def test_the_directory_can_be_written_in_two_ways(self):
        link = self.state.parent / "link"
        link.symlink_to(self.state)
        self.assertIn(section.PAGE, self.told({"cwd": str(link / "ask")}))

    def test_the_agents_of_other_programs_are_told_nothing_of_it(self):
        self.assertNotIn(section.PAGE, section.text(self.settings | {"mcp": True}))


if __name__ == "__main__":
    unittest.main()
