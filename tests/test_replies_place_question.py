"""The question where the person wants to read the replies that their agent drafts: its words, who
is asked and when, and what `jobos client reader on` does with the answer.
"""

import argparse
import io
import unittest
from unittest import mock

from jobos import files, hermes, hermes_records, replies_place, setup
from jobos.client import pairing
from jobos.client.reader import run as reader
from tests import test_hermes_install_records as records
from tests import test_reader_run_cli as commands
from tests.test_hermes_install_records import CHATS, Asked

TEXT = """\
Your agent can draft the replies that you owe in your work chats.

A few minutes after somebody asks you something, a reply is ready, with what it rests on. You read
it, change it, and send it yourself. JobOS sends nothing.

For this your agent reads what is asked of you, what was said around it, and what it finds in the
recordings of acme. All that goes to OpenAI (gpt-6.2-sol), as in your chats with it. It looks 20
times a day at the most. With a key, a full day costs 50 cents to 1.10 dollars with a usual model.
On a plan it counts on the plan's limit.

Where do you want to read it? Take a place that nobody else reads.
  1  on the computer that reads your chats: a notice without the words, and the page
  2  telegram:123456, your chat with the agent. The question and the reply go through Telegram
  3  nowhere. No replies are drafted
Your choice [3]:"""

HERE = "  1  on the computer that reads your chats: a notice without the words, and the page"
CHOICE = "Your choice [3]:"
AGAIN = "Type a number from 1 to 3, or press Enter for 3."

LINE = "Your agent can draft the replies. On office-server: `jobos hermes install acme`."

OWN = {"provider": "openai", "default": "gpt-6.2-sol"}


class Keyboard(io.StringIO):
    """What the person types at the terminal, line by line, and after that the end of the input. An
    exception among the lines is raised in its place."""

    def __init__(self, *answers):
        super().__init__()
        self.answers = list(answers)

    def readline(self, *size):
        if not self.answers:
            return ""
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return f"{answer}\n"


def paragraphs(text):
    """Each paragraph of a text in one line, wherever a terminal has broken it. The lines of a list
    stay lines."""
    return [" ".join(part.split()) if "\n  " not in part else part for part in text.split("\n\n")]


class TheWords(unittest.TestCase):
    def ask(self, *answers, model="OpenAI (gpt-6.2-sol)", places=("telegram:123456",), first=""):
        """What comes of the question for a person who gives these answers. `self.said` has the
        lines."""
        self.said, answers = [], list(answers)

        def read():
            if not answers:
                raise EOFError
            return answers.pop(0)

        found = replies_place.ask("acme", model, list(places), first, self.said.append, read)
        self.assertEqual(answers, [], "it did not wait for the answer")
        return found

    def choices(self):
        return [line for line in self.said if line.startswith("  ")]

    def test_they_are_those_of_the_design(self):
        self.ask("")
        self.assertEqual(paragraphs("\n".join(self.said)), paragraphs(TEXT))

    def test_enter_is_a_no(self):
        for typed in ("", "   "):
            self.assertEqual(self.ask(typed), ("off", ""))

    def test_the_end_of_the_input_is_a_no(self):
        self.assertEqual(self.ask(), ("off", ""))
        self.assertEqual(self.ask("yes"), ("off", ""), "also behind an answer that is none")

    def test_each_number_is_its_line(self):
        for typed, found in (("1", ("here", "")), ("2", ("on", "telegram:123456")),
                             ("3", ("off", "")), (" 1 ", ("here", ""))):
            with self.subTest(typed):
                self.assertEqual(self.ask(typed), found)

    def test_what_is_no_number_of_a_line_is_asked_again(self):
        for typed in ("0", "4", "-1", "1.", "yes", "y", "on", "here", "\N{SUPERSCRIPT ONE}",
                      "\N{ARABIC-INDIC DIGIT ONE}", "telegram:123456"):
            with self.subTest(typed):
                self.assertEqual(self.ask(typed, "1"), ("here", ""))
                self.assertEqual(self.said[-3:], [CHOICE, AGAIN, CHOICE])

    def test_the_place_of_the_records_stands_before_the_others_and_once(self):
        two = ("telegram:123456", "discord:77")
        self.ask("", places=two, first="discord:77")
        self.assertEqual([line[5:].partition(",")[0] for line in self.choices()[1:3]],
                         ["discord:77", "telegram:123456"])
        self.assertEqual(len(self.choices()), 4)
        self.assertEqual(self.ask("2", first="telegram:-100777"), ("on", "telegram:-100777"))
        self.assertEqual(self.choices()[1], "  2  telegram:-100777, where the records of meetings "
                                            "go. The question and the reply go through Telegram")

    def test_without_a_place_there_are_two_lines(self):
        self.assertEqual(self.ask("2", places=()), ("off", ""))
        self.assertEqual(self.choices(), [HERE, "  2  nowhere. No replies are drafted"])

    def test_a_platform_has_its_name(self):
        for place, name in (("slack:C0B0", "Slack"), ("whatsapp:49", "WhatsApp"),
                            ("whatsapp_cloud:49", "WhatsApp"), ("Matrix:!a", "Matrix")):
            with self.subTest(place):
                self.ask("", places=(place,))
                self.assertTrue(self.choices()[1].endswith(f" go through {name}"), self.choices())

    def test_whoever_answers_for_the_agent_is_named_as_hermes_says_it(self):
        for model, named in (("openai, gpt-6.2-sol", "openai (gpt-6.2-sol)"),
                             ("openrouter", "openrouter"),
                             ("", "the provider that Hermes is set up with")):
            with self.subTest(model):
                self.ask("", model=model)
                self.assertIn(f" All that goes to {named}, as in your chats with it. ",
                              "\n".join(self.said))


class WhoIsAsked(unittest.TestCase):
    def asked(self, *answers, offered=True, had=None, chats=CHATS, terminal=True, deliver=None,
              **settings):
        """What comes of it for an agent with these settings. `self.lines` has what was printed."""
        person, typed, self.lines = setup.Terminal(), Keyboard(*answers), []
        person.say = lambda text="": self.lines.append(text)
        self.agent = Asked(chats, had, **{"model": OWN, **settings})
        with mock.patch.object(replies_place, "OFFERED", offered), \
                mock.patch("sys.stdin", typed):
            found = replies_place.answer(self.agent, "acme", person if terminal else None, deliver)
        self.assertEqual(typed.answers, [], "it did not wait for the answer")
        return found

    def test_it_is_asked_once_and_not_before_it_is_offered(self):
        self.assertIs(replies_place.OFFERED, False, "the lead turns it")
        self.assertIsNone(self.asked(offered=False))
        self.assertEqual(self.lines, [])
        self.assertEqual(self.asked("1"), ("here", ""))
        for kept in (True, False, "here", "on", "off", "", 1, 0):
            with self.subTest(kept=kept):
                self.assertIsNone(self.asked(had={"replies": kept}))
                self.assertEqual(self.lines, [])
        self.assertEqual(self.asked("1", had={"job": "acme", "records": True}), ("here", ""))

    def test_an_agent_is_not_asked_for_anything_before_the_question_is_offered(self):
        silent = mock.Mock(side_effect=AssertionError("Hermes was asked"))
        with mock.patch.object(Asked, "setting", silent), mock.patch.object(Asked, "ask", silent):
            self.assertIsNone(self.asked(offered=False))
            self.assertIsNone(self.asked(terminal=False))

    def test_the_places_are_the_chats_with_one_person(self):
        self.assertEqual(self.asked("2"), ("on", "telegram:123456"))
        self.assertEqual([line for line in self.lines if line.startswith("  ")], [
            HERE, "  2  telegram:123456, your chat with the agent. The question and the reply go "
                  "through Telegram", "  3  nowhere. No replies are drafted"])
        self.assertIn("All that goes to openai (gpt-6.2-sol), as", "\n".join(self.lines))

    def test_it_has_twelve_lines_at_the_most(self):
        many = {"telegram": [{"id": str(number), "type": "private"} for number in range(30)]}
        self.assertEqual(self.asked("12", chats=many, had={"deliver": "telegram"}), ("off", ""))
        self.assertEqual(self.lines[-2].partition(".")[0], "  12  nowhere")

    def test_the_place_of_the_records_is_offered_where_a_message_can_go_there(self):
        for deliver in ("telegram:123456", "telegram:-100777", "discord:#team", "telegram",
                        "ntfy"):
            with self.subTest(deliver):
                self.assertEqual(self.asked("2", had={"deliver": deliver}), ("on", deliver))
        for deliver in ("inbox", "local", "all", "bot-chat:7", "origin", "", None, 7,
                        "telegram,ntfy", "telegram:-100777,discord", "slack:C0B0",
                        "telegram:999"):
            with self.subTest(deliver):
                self.assertEqual(self.asked("2", had={"deliver": deliver}),
                                 ("on", "telegram:123456"))
                self.assertEqual(self.lines[-2].partition(".")[0], "  3  nowhere")

    def test_the_place_of_the_records_is_the_one_that_the_command_is_about_to_write(self):
        for had in ({}, {"deliver": "telegram:123456"}):
            with self.subTest(had=had):
                self.assertEqual(self.asked("2", had=had, deliver="telegram:-100777"),
                                 ("on", "telegram:-100777"))
                self.assertIn("  2  telegram:-100777, where the records of meetings go.",
                              "\n".join(self.lines))
        self.assertEqual(self.asked("2", had={"deliver": "telegram:-100777"}, deliver="local"),
                         ("on", "telegram:123456"), "the command ends the sending")

    def test_a_hermes_that_does_not_answer(self):
        """One that lists no chats leaves the two other lines. One that does not say what is set
        does not say either whether the person has answered."""
        self.assertEqual(self.asked("2", chats=None, had={"deliver": "telegram"}), ("off", ""))
        with mock.patch.object(Asked, "setting", side_effect=hermes.HermesFailed(("config",), "")):
            self.assertIsNone(self.asked())
        self.assertEqual(self.lines, [])


class AtTheReader(commands.Case):
    """`jobos client reader on`, at a terminal, on the computer of an agent of the job."""

    def setUp(self):
        super().setUp()
        self.agents({"profile": "one", "job": "acme"}, {"profile": "two", "job": "acme"},
                    {"profile": "other", "job": "globex"})
        self.installed, self.profiles = [], []
        self.enterContext(mock.patch.object(hermes, "_install", self.installed.append))
        self.enterContext(mock.patch.object(hermes, "program", lambda: ["hermes"]))
        self.enterContext(mock.patch.object(hermes, "Hermes", self.hermes))

    def agents(self, *agents):
        """The list of the agents. The home of one is a whole path of the system that this runs on,
        since the list is read without any other."""
        home = self.dirs.data / "hermes"
        files.write_json(hermes.agents_file(self.dirs), [
            {"home": str(home / (agent["profile"] or "default")), **agent} for agent in agents])

    def hermes(self, command, profile):
        self.profiles.append(profile)
        return Asked(CHATS, model=OWN)

    def pairs_with(self, server):
        pairing.save(self.dirs, pairing.Pairing(server, self.pairing.client, self.pairing.token,
                                                self.pairing.job))

    def on(self, *answers, offered=True, there=True):
        """What it prints for a person who gives these answers."""
        typed = Keyboard(*answers)
        with mock.patch.object(replies_place, "OFFERED", offered), \
                mock.patch.object(hermes_records, "somebody_there",
                                  lambda: setup.Terminal() if there else None), \
                mock.patch("sys.stdin", typed):
            out = self.reader("on", "--name", "User Name")
        self.assertEqual(typed.answers, [], "a question was not asked")
        self.assertTrue(reader.switch(self.dirs).on)
        return out

    def test_before_it_is_offered_it_prints_neither_the_question_nor_the_line(self):
        self.agents()
        without = self.on(offered=False)
        self.agents({"profile": None, "job": "acme"})
        reader.switch_file(self.dirs).unlink()
        self.assertEqual(self.on(offered=False), without)
        self.agents()
        self.pairs_with("http://office-server:8760")
        reader.switch_file(self.dirs).unlink()
        self.assertEqual(self.on(offered=False), without)
        self.assertNotIn("draft", without)
        self.assertEqual((self.installed, self.profiles), ([], []))

    def test_the_answer_is_kept_as_jobos_hermes_install_keeps_it(self):
        for typed, replies in (("1", "here"), ("2", "telegram:123456"), ("3", "off"), ("", "off")):
            with self.subTest(typed):
                self.installed.clear()
                self.assertIn("Where do you want to read it?", self.on(typed))
                self.assertEqual(self.installed, [argparse.Namespace(
                    job="acme", profile="two", replies=replies)])
                self.assertEqual(self.profiles[-1], "two", "the agent that was installed last")

    def test_a_server_of_this_computer_can_have_another_address(self):
        """Its name in the network, by which this computer was paired as the others are."""
        self.pairs_with("http://office-server:8760")
        self.assertNotIn(LINE, self.on("1"))
        self.assertEqual(self.installed[0].replies, "here")

    def test_whoever_leaves_the_question_has_not_answered(self):
        out = self.on(KeyboardInterrupt())
        self.assertTrue(out.endswith("Your choice [3]:\n\n"), out[-80:])
        self.assertEqual(self.installed, [])

    def test_where_nobody_can_be_asked_nothing_is_said(self):
        self.assertNotIn("draft", self.on(there=False))
        with mock.patch.object(hermes, "program", lambda: None):
            self.assertNotIn("draft", self.on())
        self.assertEqual(self.installed, [])

    def test_on_another_computer_one_line_names_the_command(self):
        self.agents({"profile": None, "job": "globex"})
        self.pairs_with("http://office-server:8760")
        for there in (True, False):
            with self.subTest(there=there):
                self.assertEqual(self.on(there=there).splitlines()[-1], LINE)
        self.assertEqual((self.installed, self.profiles), ([], []))

    def test_beside_the_server_without_an_agent_there_is_nothing_to_say(self):
        """The one that is installed later asks."""
        self.agents()
        self.assertNotIn("draft", self.on())


class AtTheInstall(records.Records):
    def test_before_it_is_offered_an_install_at_a_terminal_asks_nothing_about_replies(self):
        lines = "\n".join(self.at_a_terminal(answers=[""]))     # the question about the records
        self.assertNotIn("draft", lines)
        self.assertNotIn("Where do you want to read it?", lines)
        self.assertNotIn("replies", self.set_to())


if __name__ == "__main__":
    unittest.main()
