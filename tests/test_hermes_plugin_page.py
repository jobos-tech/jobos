"""What the plugin tells an agent in a chat whose questions are asked on the server's page
(`section.PAGE`), and by what it knows such a chat."""

import os
import re
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from jobos import cli, hermes_plugin
from jobos.hermes_plugin import section, usage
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
        self.assertIn("[21:17](jobos:2026-03-14T21:17)", section.PAGE)

    def test_the_tools_that_it_names_are_some_that_it_has(self):
        """The one that it is not to call, and the one that it is to ask again."""
        named = re.findall(r"`(jobos_\w+)`", section.PAGE)
        self.assertEqual(named, ["jobos_screen", "jobos_said"])
        self.assertLessEqual({*named}, {schema["name"] for schema, _ in hermes_plugin.TOOLS})

    def test_what_a_later_meeting_has_changed_is_looked_up(self):
        """That each question is asked anew stands in the section of every chat (`section.NOW`)."""
        self.assertIn("Ask `jobos_said` for the matter by one name, such as \"pilot\". Where two "
                      "places differ, the newest is the answer, and you name the older one too.",
                      section.PAGE)
        self.assertNotIn("anew", section.PAGE)

    def test_the_command_that_it_names_is_one_that_there_is(self):
        """What the person alone can do it names with its place. `tests/test_icon_menu.py` holds the
        menu to it."""
        self.assertIn("Only the person can delete, pause or leave an application out: say so, and "
                      "name the place.", section.PAGE)
        [command] = re.findall(r"`jobos ([^`]+)`", section.PAGE)
        args = cli.build_parser().parse_args(command.split())
        self.assertEqual((args.command, args.action, args.day), ("client", "delete", "2026-03-14"))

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

    def test_the_question_on_workstreams_is_told_nothing_and_is_counted_apart(self):
        """The chat has no tool of which the section tells."""
        place = self.state / "sort"
        place.mkdir()
        with mock.patch.object(usage, "asked_for") as noted:
            self.assertEqual(self.told({"session_id": "s-1", "cwd": str(place)}), "")
            self.assertNotEqual(self.told({"session_id": "s-2", "cwd": str(self.place)}), "")
            self.assertNotEqual(self.told({"session_id": "s-3", "cwd": str(self.state)}), "")
        noted.assert_called_once_with("s-1", "sorting")


if __name__ == "__main__":
    unittest.main()
