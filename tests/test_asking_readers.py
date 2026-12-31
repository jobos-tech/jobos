"""What the plugin does in the chats that the server begins for its bot: what an agent is told there
(`section.PLACES`), which tools refuse where the reader may not see the tasks of the job
(`readers.refusal`), and the mark by which the server knows that they do (`readers.arrange`)."""

import atexit
import json
import os
import re
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from jobos import hermes_plugin
from jobos.hermes_plugin import evening, following, readers, schemas, section, tasks
from jobos.hermes_plugin.tools import Failed
from jobos.server import clock
from jobos.server.bot import stretch
from tests.bot_case import NOW
from tests.test_hermes_plugin import EVERY_TOOL, Context

READS = {"jobos_computers", "jobos_timeline", "jobos_activity", "jobos_search", "jobos_screen",
         "jobos_meetings", "jobos_said", "jobos_transcript", "jobos_recall", "jobos_work",
         "jobos_calendar"}
"""The tools that give what was recorded, or what was made of it, and store nothing."""


class Hermes(Context):
    """One that says where the chat works in which a tool is called."""

    def __init__(self, settings, where=""):
        super().__init__(settings)
        self.where, self.run, self.unloads = where, None, []

    def session_cwd(self):
        if isinstance(self.where, Exception):
            raise self.where
        return self.where

    def current_cron_execution(self):
        return self.run

    def on_unload(self, callback):
        self.unloads.append(callback)


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name) / "state"
        self.state.mkdir()
        for name in section.PLACES:
            (self.state / name).mkdir()
        self.settings = hermes_plugin.SETTINGS | {
            "job": "acme", "state_file": str(self.state / "server.json")}


class Told(Case):
    def told(self, name, **settings):
        with mock.patch.object(section, "Server", side_effect=Failed("no server here")):
            return section.content(lambda: self.settings | settings)(
                types.MappingProxyType({"session_id": "s", "cwd": str(self.state / name)}))

    def test_each_kind_of_chat_is_told_its_own(self):
        self.assertEqual(section.PLACES, {
            "ask": section.PAGE, "ask-bot": section.BOT,
            "ask-read": f"{section.BOT} {section.READERS}"})
        for name, says in section.PLACES.items():
            with self.subTest(name=name):
                self.assertTrue(self.told(name).endswith(says))
        self.assertNotIn(section.READERS, self.told("ask-bot"))
        self.assertNotIn(section.BOT, self.told("ask"))

    def test_the_bot_asks_for_plain_words_and_times_without_a_link(self):
        """What Telegram is given is shown sign by sign, and the page alone knows its links."""
        self.assertIn("write no Markdown", section.BOT)
        self.assertNotIn("](jobos:", section.BOT)
        self.assertNotIn("**", section.BOT)

    def test_the_bot_names_its_own_button_for_a_deletion(self):
        """Who asks on the phone is as a rule not at the computer that has the other places."""
        self.assertIn(f"`{stretch.Stretch.label}` in the menu deletes the last 5, 15 or 60 minutes,"
                      ' or a stretch that they type as "14:05 to now"', section.BOT)
        self.assertEqual(stretch.MINUTES, (5, 15, 60))
        self.assertTrue(stretch.typed("14:05 to now", clock.by_zone("acme", "UTC"), int(NOW)))
        self.assertNotIn(stretch.Stretch.label, section.PAGE)

    def test_a_screen_that_shows_a_thing_as_done_is_nobodys_word_for_it(self):
        """Asked whether an export was finished, a model said yes: a program had printed DONE."""
        for chat in (section.BOT, section.PAGE):
            self.assertIn("Asked whether something is finished, go by what somebody said or "
                          "wrote. Where only a screen shows it as done, say that, and that nobody "
                          "has said so.", chat)

    def test_a_reader_is_not_taken_for_the_person_whose_work_it_is(self):
        """A model told somebody who reads along what a colleague had written \"to you\"."""
        self.assertTrue(section.READERS.startswith(
            "Whoever asks in this chat is as a rule not the person whose work was recorded, so "
            "name that person and say `you` only of who asks."))

    def test_a_model_sees_where_the_words_of_a_colleague_are_before_it_asks(self):
        """Of a tool that was not used yet, Hermes shows a model the first sentence alone."""
        first = schemas.TASKS["description"].partition(". ")[0]
        self.assertIn("What colleagues wrote", first)
        self.assertIn("the messages of colleagues", section.READERS)

    def test_the_tools_that_they_name_are_some_that_there_are(self):
        named = re.findall(r"`(jobos_\w+)`", section.BOT + section.READERS)
        self.assertEqual(named, ["jobos_screen", "jobos_said", "jobos_tasks", "jobos_settle"])
        self.assertLessEqual({*named}, {schema["name"] for schema, _ in hermes_plugin.TOOLS})


class Refuses(Case):
    """In a chat whose reader may not see the tasks of the job."""

    def calls(self, ctx):
        """Every tool, called as Hermes does it: the names of those that reached JobOS, and what
        each of the others answered."""
        reached, refused = [], {}
        for name, args in EVERY_TOOL:
            with mock.patch.object(hermes_plugin, "TOOLS", tuple(
                    (schema, lambda read, args, own=schema["name"]: reached.append(own) or "{}")
                    for schema, _ in hermes_plugin.TOOLS)):
                hermes_plugin.register(ctx)
            answer = json.loads(ctx.tools[name][2](args))
            if "error" in answer:
                refused[name] = answer["error"]
        return reached, refused

    def called(self, where, run=None):
        ctx = Hermes(self.settings, where)
        ctx.run = run
        with mock.patch.object(readers, "arrange"), mock.patch.object(evening, "arrange"), \
                mock.patch.object(following, "arrange"):
            return self.calls(ctx)

    def test_the_tasks_and_whatever_stores_something(self):
        reached, refused = self.called(str(self.state / "ask-read"))
        self.assertEqual({*reached}, READS)
        self.assertEqual(refused, dict.fromkeys(
            ("jobos_remember", "jobos_add_statements", "jobos_name_work", "jobos_tasks",
             "jobos_settle", "jobos_keep_week", "jobos_outcome"), readers.REFUSED))

    def test_every_tool_of_the_plugin_is_one_of_the_two(self):
        """A new one has to be put on one side."""
        named = {schema["name"] for schema, _ in hermes_plugin.TOOLS}
        self.assertEqual(named, READS | {*readers.WITHHELD})
        self.assertFalse(READS & {*readers.WITHHELD})
        self.assertLessEqual({*tasks.OF_TASKS}, {*readers.WITHHELD})

    def test_in_no_other_chat(self):
        for where in (str(self.state / "ask"), str(self.state / "ask-bot"), str(self.state), "",
                      None, str(self.state / "nowhere")):
            with self.subTest(where=where):
                self.assertEqual(self.called(where)[1], {})

    def test_the_directory_can_be_written_in_another_way(self):
        where = f"{self.state / 'ask-bot'}{os.sep}..{os.sep}ask-read"
        self.assertEqual(len(self.called(where)[1]), len(readers.WITHHELD))

    def test_also_when_the_directory_goes_while_the_agent_is_at_the_question(self):
        """There is no file then by which the two can be compared, but their names are the same."""
        (self.state / "ask-read").rmdir()
        for where in (str(self.state / "ask-read"),
                      f"{self.state / 'ask-bot'}{os.sep}..{os.sep}ask-read"):
            self.assertEqual({*self.called(where)[1]}, {*readers.WITHHELD})
        self.assertEqual(self.called(str(self.state / "ask-reader"))[1], {})

    def test_where_hermes_fails_to_say_which_chat_it_is(self):
        """It can be one of them. The run of a scheduled job is none, whatever fails."""
        reached, refused = self.called(LookupError("no such session"))
        self.assertEqual({*reached}, READS)
        self.assertEqual({*refused}, {*readers.WITHHELD})
        for says in refused.values():
            self.assertEqual(says, readers.NOT_TOLD.format(why="LookupError"))
        run = types.SimpleNamespace(job_name=evening.NAME, job_id="1")
        self.assertEqual(self.called(LookupError("no such session"), run)[1], {})

    def test_a_hermes_that_has_no_such_call_goes_on_as_before(self):
        """The server asks it no question of such a reader: it finds no mark (`Marks`)."""
        ctx = Context(self.settings)
        with mock.patch.object(evening, "arrange"), mock.patch.object(following, "arrange"):
            self.assertEqual(self.calls(ctx)[1], {})


class Marks(Case):
    """A process whose plugin refuses says so with a file."""

    def setUp(self):
        super().setUp()
        self.place = self.state / readers.PLACE
        # What a mark leaves to be done at the end of the process, which is that of the tests here.
        self.at_the_end = []
        self.enterContext(mock.patch.object(atexit, "register", self.at_the_end.append))

    def arranged(self, ctx, **settings):
        readers.arrange(ctx, lambda: self.settings | settings)
        until = time.monotonic() + 20
        while any(thread.name == readers.THREAD for thread in threading.enumerate()):
            self.assertLess(time.monotonic(), until, "the thread goes on")
            time.sleep(0.01)
        return sorted(path.name for path in self.place.glob("*"))

    def test_it_names_the_agent_and_the_process(self):
        for home, name in (("/x/.hermes", "default"), ("/x/.hermes/profiles/work", "work")):
            with self.subTest(home=home), mock.patch.object(following, "HOME", Path(home)):
                self.assertIn(f"{name}-{os.getpid()}", self.arranged(Hermes(self.settings)))
        if os.name == "posix":
            self.assertEqual(self.place.stat().st_mode & 0o777, 0o700)

    def test_a_hermes_that_does_not_say_where_a_chat_works_gets_none(self):
        self.assertEqual(self.arranged(Context(self.settings)), [])
        self.assertFalse(self.place.exists())

    def test_it_goes_with_the_process_and_with_the_plugin(self):
        for ends in (lambda ctx: self.at_the_end[-1], lambda ctx: ctx.unloads[-1]):
            ctx = Hermes(self.settings)
            self.assertEqual(len(self.arranged(ctx)), 1)
            ends(ctx)()
            self.assertEqual(list(self.place.iterdir()), [])
            ends(ctx)()

    def test_no_directory_is_made_beside_it(self):
        """A gateway can run on after `jobos uninstall`."""
        for state_file in ("", None, str(self.state / "gone" / "server.json")):
            with self.subTest(state_file=state_file):
                self.assertEqual(self.arranged(Hermes(self.settings), state_file=state_file), [])
        self.assertFalse((self.state / "gone").exists())
        self.assertFalse(Path(readers.PLACE).exists(), "nor where Hermes was started")

    def test_the_load_waits_for_nothing_and_never_fails(self):
        def raises():
            raise OSError("no settings")
        readers.arrange(Hermes(self.settings), raises)
        with mock.patch.object(readers.threading, "Thread", side_effect=RuntimeError("no thread")):
            readers.arrange(Hermes(self.settings), lambda: self.settings)
        self.assertEqual(self.arranged(Context(self.settings)), [])

    def test_the_load_of_the_plugin_leaves_it(self):
        with mock.patch.object(evening, "arrange"), mock.patch.object(following, "arrange"), \
                mock.patch.object(readers, "arrange") as arranged:
            ctx = Hermes(self.settings)
            hermes_plugin.register(ctx)
        [call] = arranged.mock_calls
        self.assertIs(call.args[0], ctx)
        self.assertEqual(call.args[1]()["job"], "acme")


if __name__ == "__main__":
    unittest.main()
