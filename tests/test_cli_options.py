"""How `jobos` reads its options: each as it is written out, for every command, and `--home` with
the name of a directory.
"""

import argparse
import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos import cli, uninstall
from tests.care_uninstall_support import Computer


def parsers(parser, words=("jobos",)):
    """The parser of `jobos` and that of every command below it, each with the words that lead to
    it."""
    yield " ".join(words), parser
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, below in action.choices.items():
                yield from parsers(below, (*words, name))


def nothing_required(parser):
    """Have the parser ask for no word and no option, so that one option can be tried alone."""
    for action in [*parser._actions, *parser._mutually_exclusive_groups]:
        action.required = False


class Refused(Exception):
    """What a parser says in the place of its usage."""


class WrittenOut(unittest.TestCase):
    def left(self, parser, word):
        """What the parser leaves over of this one word. Those of the commands for variables refuse
        by themselves what they have left over, and give no reason. argparse gives one for an
        option that it has taken, such as that a value is missing."""
        def refuses(message):
            raise Refused(message)

        taken = "the word was taken for an option"
        with contextlib.redirect_stdout(io.StringIO()), \
                mock.patch.object(parser, "error", refuses):
            try:
                return parser.parse_known_args([word])[1]
            except Refused as refused:
                return taken if str(refused) else [word]
            except SystemExit:
                return taken

    def test_no_command_takes_an_option_from_its_first_letters(self):
        """Held for each option of each command, so for those of a later command as well."""
        tried = set()
        for command, parser in parsers(cli.build_parser()):
            nothing_required(parser)
            options = [option for option in parser._option_string_actions
                       if option.startswith("--")]
            for option in options:
                shorter = option[:-1]
                if shorter in options:
                    continue
                with self.subTest(command=command, option=option):
                    self.assertEqual(self.left(parser, shorter), [shorter])
                tried.add((command, option))
        # The walk has reached the commands of each part, down to the lowest.
        self.assertLessEqual({("jobos", "--home"), ("jobos uninstall", "--delete-data"),
                              ("jobos update", "--finish"), ("jobos paths", "--json"),
                              ("jobos client leave", "--delete-recordings"),
                              ("jobos server note add", "--kind"),
                              ("jobos server env unset", "--yes"),
                              ("jobos hermes install", "--evening")}, tried)

    def test_an_option_that_is_written_out_is_taken_as_before(self):
        for command, parser in parsers(cli.build_parser()):
            nothing_required(parser)
            for option, action in parser._option_string_actions.items():
                if option.startswith("--") and isinstance(action, argparse._StoreTrueAction):
                    with self.subTest(command=command, option=option):
                        self.assertEqual(self.left(parser, option), [])

    def test_the_file_of_a_note_is_still_taken_after_the_options(self):
        """The commands of a note have a class of parsers of their own, which does this."""
        args = cli.build_parser().parse_args(
            ["server", "note", "add", "acme", "--kind", "document", "plan.md"])
        self.assertEqual((args.job, args.kind, args.file), ("acme", "document", "plan.md"))


    def test_a_yes_that_is_not_written_out_removes_no_variable(self):
        """The commands for variables have a class of parsers of their own as well."""
        quiet = io.StringIO()
        for word in ("--ye", "--y"):
            with self.subTest(word), contextlib.redirect_stderr(quiet), \
                    self.assertRaises(SystemExit) as ended:
                cli.build_parser().parse_args(["server", "env", "unset", "acme", "KEY", word])
            self.assertEqual(ended.exception.code, 2)


class Uninstall(Computer):
    def test_a_shortened_yes_ends_at_the_parser(self):
        """Taken for `--delete-data`, `--d` would be the yes to deleting every recording."""
        self.server_is_here()
        self.paired()
        self.recording()
        before = self.all_there()
        for words in (["--yes", "--d"], ["--yes", "--delete-dat"], ["--ye", "--delete-data"],
                      ["--yes", "--keep"]):
            with self.subTest(words=words), mock.patch.object(uninstall, "look") as look, \
                    self.assertRaises(SystemExit) as ended:
                self.uninstall(*words)
            self.assertEqual(ended.exception.code, 2)
            look.assert_not_called()
        self.assertEqual(self.all_there(), before)


class Home(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        # The option changes the environment of this process, which is put back after each test.
        change = mock.patch.dict(os.environ, {"HOME": str(self.tmp), "USERPROFILE": str(self.tmp)})
        change.start()
        self.addCleanup(change.stop)
        os.environ.pop("JOBOS_HOME", None)

    def run_command(self, *words):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                status = cli.main(list(words))
            except SystemExit as ended:     # at the option, before a command is looked for
                status = ended.code
        return status, out.getvalue(), err.getvalue()

    def test_an_empty_home_is_refused(self):
        """As a script gives it whose variable for the directory is not set. Taken for no option
        at all, it would have the command work on the ordinary JobOS of the account."""
        for named in (["--home", ""], ["--home="]):
            for variable in (None, str(self.tmp / "from the variable")):
                with self.subTest(named=named, variable=variable), \
                        mock.patch.object(cli, "_paths") as command:
                    if variable:
                        os.environ["JOBOS_HOME"] = variable
                    self.assertEqual(self.run_command(*named, "paths"), (
                        2, "", "jobos: `--home` was given an empty name. Name the directory that "
                               "holds the files of the run, or leave the option out for the "
                               "ordinary JobOS of this account.\n"))
                    command.assert_not_called()
                    self.assertEqual(os.environ.pop("JOBOS_HOME", None), variable)

    def test_a_home_with_a_name_is_taken(self):
        status, out, err = self.run_command("--home", str(self.tmp / "named"), "paths")
        self.assertEqual((status, err), (0, ""))
        self.assertIn(str(self.tmp / "named" / "state"), out)


if __name__ == "__main__":
    unittest.main()
