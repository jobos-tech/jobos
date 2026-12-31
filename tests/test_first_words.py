"""What somebody types who does not know the commands yet: it works, or the answer names the line
that does it.
"""

import re
import shlex
import unittest

import jobos
from jobos import cli
from tests.test_about import not_installed
from tests.test_which_job import BAKERY, JobsCase


def below(parser):
    """The parser of each command that stands below this one, by its word."""
    return parser.commands.choices if parser.commands else {}


class Words(JobsCase):
    def commands_in(self, text):
        """The commands that a sentence names, each of which has to be one that JobOS takes."""
        found = re.findall("`(jobos [^`]+)`", text)
        for line in found:
            with self.subTest(line=line):
                if line == "jobos --version":       # it does its work while the line is taken
                    self.assertEqual(self.jobos("--version")[0], 0)
                else:
                    self.assertTrue(cli.build_parser().parse_args(shlex.split(line)[1:]).run)
        return found


class BehindJobos(Words):
    """A word of the recorder's or of the server's commands, without `client` or `server`."""

    def test_the_whole_command_is_named_before_the_list(self):
        for typed, whole in (
                (["status"], ["client status"]), (["pause", "10"], ["client pause"]),
                (["resume"], ["client resume"]), (["meetings", "Acme Bakery"], ["server meetings"]),
                (["search", "lamp"], ["server search"]), (["page"], ["server page"]),
                (["stop"], ["client stop", "server stop"]),
                (["delete", "--last", "15m"], ["client delete", "server delete"])):
            with self.subTest(typed=typed):
                said = self.wrong(*typed)
                self.assertTrue(said.startswith(f"there is no command `jobos {typed[0]}`. Type "
                                                f"`jobos {whole[0]}` ("), said)
                named, _, rest = said.partition(" argument COMMAND: ")
                self.assertEqual(re.findall("`jobos ((?:client|server) [a-z]+)` [(]", named), whole)
                self.assertIn(f"invalid choice: '{typed[0]}'", rest)
                self.assertIn("setup", rest)

    def test_each_word_of_the_two_is_found_and_said_with_what_it_does(self):
        """Made of the parsers, so it holds for a later command as well."""
        top = cli.build_parser()
        parts = {name: below(below(top)[name]) for name in ("client", "server")}
        words = {word for part in parts.values() for word in part} - set(below(top))
        self.assertLessEqual({"status", "pause", "stop", "invite", "meetings"}, words)
        for word in sorted(words):
            with self.subTest(word=word):
                said = " ".join(self.wrong(word).partition(" argument COMMAND: ")[0].split())
                for name, part in parts.items():
                    self.assertEqual(f"`jobos {name} {word}` (" in said, word in part, said)
        self.assertIn("`jobos client stop` (end the recorder that runs on this computer) or `jobos "
                      "server stop` (end the server that runs on this computer).",
                      self.wrong("stop"))

    def test_nothing_is_done(self):
        for word in ("pause", "resume", "stop", "run"):
            with self.subTest(word=word):
                self.wrong(word)
        self.assertFalse((self.tmp / "jobos").exists())

    def test_a_word_of_the_one_behind_the_other(self):
        self.assertTrue(self.wrong("server", "status").startswith(
            "there is no command `jobos server status`. Type `jobos client status` (show the "))
        self.assertTrue(self.wrong("client", "meetings").startswith(
            "there is no command `jobos client meetings`. Type `jobos server meetings` (list "))

    def test_a_word_of_nobody_is_answered_as_before(self):
        for words in (["statsu"], ["stat"], ["server", "statsu"], ["client", "statsu"],
                      ["hermes", "stop"], ["hermes", "open"]):
            with self.subTest(words=words):
                self.assertTrue(self.wrong(*words).startswith("argument "))

    def test_a_few_words_that_are_none_of_ours(self):
        """Typed by people who tried JobOS for the first time. Each leads to a command that is
        there, and none of them hides one."""
        self.assertLessEqual(len(cli.MEANT), 6)
        self.assertLessEqual({"open", "start"}, set(cli.MEANT))
        top = cli.build_parser()
        ours = {*below(top), *below(below(top)["client"]), *below(below(top)["server"])}
        self.assertEqual(ours & set(cli.MEANT), set())
        for word, meant in cli.MEANT.items():
            self.assertTrue(self.commands_in(meant), word)
            for before in ([], ["server"], ["client"]):
                with self.subTest(word=word, before=before):
                    whole = " ".join(["jobos", *before, word])
                    self.assertTrue(self.wrong(*before, word).startswith(
                        f"there is no command `{whole}`. {meant} argument "))
        self.assertIn("jobos server page --open", self.commands_in(cli.MEANT["open"]))


class Help(Words):
    def helped(self, *words):
        status, out, err = self.jobos(*words)
        self.assertEqual((status, err), (0, ""))
        return out

    def test_the_word_help_prints_the_help(self):
        self.assertEqual(self.helped("help"), self.helped("--help"))
        self.assertTrue(self.helped("help").startswith("usage: jobos "))

    def test_with_a_command_behind_it_that_is_the_one(self):
        self.assertEqual(self.helped("help", "client"), self.helped("client", "--help"))
        self.assertEqual(self.helped("help", "server", "job", "set"),
                         self.helped("server", "job", "set", "--help"))
        self.assertIn("`jobos client pause`", self.wrong("help", "pause"))

    def test_a_word_that_has_commands_below_it_prints_them_when_it_stands_alone(self):
        for words in (["client"], ["server"], ["server", "job"], ["hermes"]):
            with self.subTest(words=words):
                self.assertEqual(self.jobos(*words), (2, "", self.helped(*words, "--help")))
        self.has(BAKERY)
        self.assertIn("`jobos server autopilot acme-bakery`", self.wrong("server", "autopilot"),
                      "a job is what it lacks")

    def test_a_command_that_lacks_a_word_does_not(self):
        self.has(BAKERY)
        for words in (["server", "search"], ["client", "delete"], ["server", "job", "add"]):
            with self.subTest(words=words):
                self.assertRegex(self.wrong(*words), "required")

    def test_the_version_by_its_letter(self):
        with not_installed():
            self.assertEqual(self.helped("-v"), f"jobos {jobos.__version__}\n")
            self.assertEqual(self.helped("-v"), self.helped("--version"))


if __name__ == "__main__":
    unittest.main()
