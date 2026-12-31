"""What somebody types who does not know the commands yet: it works, or the answer names the line
that does it.
"""

import contextlib
import io
import re
import shlex
import sys
import unittest
from unittest import mock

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

    def test_the_words_of_the_shell_are_answered_like_those_of_a_caller(self):
        """`jobos` itself hands `main` nothing. What was typed is in `sys.argv` then."""
        for typed in (["status"], ["open"], ["statsu"], ["server", "search", "lamp"], ["server"]):
            with self.subTest(typed=typed), mock.patch.object(sys, "argv", ["jobos", *typed]), \
                    contextlib.redirect_stderr(io.StringIO()) as err:
                with self.assertRaises(SystemExit) as ended:
                    cli.main()
                self.assertEqual((ended.exception.code, "", err.getvalue()), self.jobos(*typed))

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
        top = cli.build_parser()
        ours = {*below(top), *below(below(top)["client"]), *below(below(top)["server"])}
        self.assertEqual(ours & set(cli.MEANT), set())
        for word in cli.MEANT:
            for before in ([], ["server"], ["client"]):
                with self.subTest(word=word, before=before):
                    self.assertTrue(self.commands_in(self.meant(*before, word)))
        for before in ([], ["server"], ["client"]):
            self.assertEqual(self.meant(*before, "open"),
                             "`jobos server page --open` opens the page in your browser.")

    def meant(self, *typed):
        """What is said of a word that is no command, before the list of those that are."""
        said, listed, _ = self.wrong(*typed).partition(" argument ")
        self.assertTrue(listed)
        begins = f"there is no command `jobos {' '.join(typed)}`. "
        self.assertTrue(said.startswith(begins), said)
        return said.removeprefix(begins)

    def test_what_starts_the_recorder_and_the_server(self):
        """`autostart on` leaves one that runs as it is, so one is ended before it starts anew."""
        for typed, line in (
                ("start", "To start the {1}, type `jobos {0} autostart on`."),
                ("restart", "To start the {1} anew, type `jobos {0} stop` and then `jobos {0} "
                            "autostart on`.")):
            recorder, server = line.format("client", "recorder"), line.format("server", "server")
            for before, said in ((["client"], recorder), (["server"], server),
                                 ([], f"{recorder} {server}")):
                with self.subTest(typed=typed, before=before):
                    self.assertEqual(self.meant(*before, typed), said)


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


class WithoutItsOption(Words):
    """A duration that is typed as one says it, and a job where none belongs."""

    def test_a_duration_is_answered_with_the_line_that_has_its_option(self):
        """A number alone is said as minutes there."""
        for typed, line in (("pause 10", "pause --for 10m"), ("pause 10m", "pause --for 10m"),
                            ("pause 1h", "pause --for 1h"), ("delete 15m", "delete --last 15m"),
                            ("delete 15", "delete --last 15m"),
                            ("delete 90s --yes", "delete --last 90s"),
                            ("delete --yes 90s", "delete --last 90s")):
            with self.subTest(typed=typed):
                [word] = re.findall(r"\b\d+[mhs]?\b", typed)
                said = self.refused("client", *typed.split())
                self.assertEqual(said, f"{line.split()[1]} is missing before {word} (try `jobos "
                                       f"client {line}`)")
                self.commands_in(said)
        self.assertFalse((self.tmp / "jobos").exists(), "something was done")

    def test_whatever_else_is_typed_there_is_answered_as_before(self):
        for typed, wrong in (("pause now", "unrecognized arguments: now"),
                             ("pause 0", "unrecognized arguments: 0"),
                             ("pause 10 20", "unrecognized arguments: 10 20"),
                             ("pause --for 5m 10", "unrecognized arguments: 10"),
                             ("delete today", "is required"), ("delete 15m 20m", "is required"),
                             ("delete --last 15m 20", "unrecognized arguments: 20")):
            with self.subTest(typed=typed):
                self.assertIn(wrong, self.wrong("client", *typed.split()))
        self.assertFalse((self.tmp / "jobos").exists(), "something was done")

    def test_the_page_names_its_line_without_the_job(self):
        """It is the one command of the server that shows recordings and takes no job."""
        self.has(BAKERY)
        for options in ([], ["--open"], ["--read-only", "--open"]):
            with self.subTest(options=options):
                line = " ".join(["jobos server page", *options])
                self.assertEqual(self.refused("server", "page", "acme-bakery", *options),
                                 f"the page has every job, so it takes none (try `{line}`)")
        for typed in (["acme", "bakery"], ["acme", "--nonsense"], ["--nonsense"]):
            with self.subTest(typed=typed):
                self.assertIn("unrecognized arguments", self.wrong("server", "page", *typed))


class OneWordForAnother(Words):
    """The name of an option, of an agent and of a switch, as somebody types it who has not read
    the help."""

    def test_the_time_zone_by_its_whole_name(self):
        self.has(BAKERY)
        self.assertEqual(self.jobos("server", "job", "set", "acme-bakery", "--timezone", "UTC"),
                         (0, "Set for acme-bakery: the time zone.\n", ""))
        self.assertIn("UTC", self.jobos("server", "job", "show")[1])
        for words in (["work", "1"], ["repeat", "Look at the orders", "--every", "day"]):
            line = ["server", "autopilot", "acme-bakery", *words, "--at", "09:00"]
            with self.subTest(line=line):
                self.assertEqual(
                    cli.build_parser().parse_args([*line, "--timezone", "UTC"]).zone, "UTC")

    def test_an_agent_without_its_job_is_answered_with_the_line_that_has_both(self):
        """`claude` alone is two of the agents."""
        self.has(BAKERY)
        for typed, agents in (("claude", ["claude-code", "claude-app"]), ("codex", ["codex"]),
                              ("Claude", ["claude-code", "claude-app"]), ("Codex", ["codex"])):
            with self.subTest(typed=typed):
                said = self.refused("connect", typed)
                lines = " or ".join(f"`jobos connect acme-bakery {agent}`" for agent in agents)
                self.assertEqual(said, (
                    f'there is no job called {typed}. Your job is acme-bakery ("Acme Bakery"). The '
                    f"job comes first, as in {lines}."))
                self.assertEqual(len(self.commands_in(said)), len(agents))
        for command in ("connect", "disconnect"):
            with self.subTest(command=command):
                self.assertTrue(self.refused(command, "codex", "Acme Bakery", status=2).endswith(
                    f" The job comes first, as in `jobos {command} acme-bakery codex`."))

    def test_with_several_jobs_the_line_has_the_place_of_the_job(self):
        self.has(BAKERY, ("globex", "Globex"))
        self.assertTrue(self.refused("connect", "claude").endswith(
            '("Globex"). The job comes first, as in `jobos connect JOB claude-code` or `jobos '
            "connect JOB claude-app`."))

    def test_what_is_one_word_of_a_few_goes_by_those(self):
        for command, words in (("client icon", "on|off|status|run"),
                               ("client autostart", "on|off|status"),
                               ("server autostart", "on|off|status"),
                               ("client leave-out private", "on|off")):
            with self.subTest(command=command):
                self.assertEqual(self.wrong(*command.split()),
                                 f"the following arguments are required: {words}")
                self.assertTrue(self.wrong(*command.split(), "maybe").startswith(
                    f"argument {words}: invalid choice: 'maybe'"))
        self.assertRegex(self.jobos("server", "job", "set", "--help")[1], r"--[a-z-]+ on\|off")


if __name__ == "__main__":
    unittest.main()
