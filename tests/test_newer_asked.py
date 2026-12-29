"""What a person says of the look for a newer JobOS: the one question, which comes last in `jobos
setup` and at the end of `jobos update`, and the command `jobos update --look`."""

import contextlib
import http.client
import io
import os
import shutil
import ssl
import time
import unittest
from unittest import mock

from jobos import cli, files, newer, setup, update
from jobos.client import cli as client_cli
from tests.test_about import installed
from tests.test_care_update_finish import Finishing
from tests.test_newer import DAY, MAIN, NEW, NOW, OLD, Looking, WhereItMeansSomething, answer
from tests.test_newer_said import LINE
from tests.test_setup import Computer, Person, Tty

QUESTION = "May JobOS ask GitHub daily for a newer one? It sends nothing about you. [Y/n]"
ON = ("JobOS asks GitHub once a day whether there is a newer one, while its server or its recorder "
      "runs. `jobos update --look off` ends that.")
OFF = ("JobOS does not look for a newer one. `jobos update --look on` has it ask GitHub once a "
       "day, and that sends nothing about you or this computer.")


def leaves(error):
    """An answer that is none: the person ends the command, or the input ends."""
    def answer():
        raise error
    return answer


class TheQuestion(Looking):
    def ask(self, *answers, terminal=True):
        """Ask a person who gives these answers. Returns what they were asked, and what was said
        to them besides."""
        person = Person(answers, terminal)
        with contextlib.redirect_stdout(io.StringIO()):
            newer.ask(self.dirs, person)
        self.assertEqual(person.answers, [], "an answer that nobody asked for")
        return person.questions, [text for _, text in person.heard]

    def test_enter_and_every_yes_switch_it_on(self):
        for said in ("", "y", "Y", "yes", "Yes"):
            with self.subTest(said):
                files.remove(self.dirs.config / "look.json")
                self.assertEqual(self.ask(said), ([QUESTION], [ON]))
                self.assertIs(newer.wanted(self.dirs), True)

    def test_a_no_keeps_it_off(self):
        for said in ("n", "N", "no", "NO"):
            with self.subTest(said):
                files.remove(self.dirs.config / "look.json")
                self.assertEqual(self.ask(said), ([QUESTION], [OFF]))
                self.assertIs(newer.wanted(self.dirs), False)

    def test_anything_else_is_asked_again(self):
        asked, said = self.ask("nein", "2", "no")
        self.assertEqual(asked, [QUESTION] * 3)
        self.assertEqual(said, ["Type y or n, or press Enter for y."] * 2 + [OFF])

    def test_it_is_asked_once(self):
        for said in ("y", "n"):
            files.remove(self.dirs.config / "look.json")
            self.ask(said)
            self.assertEqual(self.ask(), ([], []))

    def test_nobody_is_asked_who_is_not_there(self):
        self.assertEqual(self.ask(terminal=False), ([], []))
        self.assertIsNone(newer.wanted(self.dirs))

    def test_nobody_is_asked_about_a_jobos_for_which_no_look_is_made(self):
        for name, said in WhereItMeansSomething.ELSEWHERE.items():
            with self.subTest(name):
                self.has(OLD, said)
                self.assertEqual(self.ask(), ([], []))

    def test_whoever_leaves_it_has_not_answered(self):
        """And is asked the next time. Nothing that was done before the question is undone by it."""
        for error in (KeyboardInterrupt, EOFError):
            with self.subTest(error.__name__):
                self.assertEqual(self.ask(leaves(error)), ([QUESTION], []))
                self.assertIsNone(newer.wanted(self.dirs))
        self.assertEqual(self.ask("")[0], [QUESTION])

    def test_it_is_one_row_of_a_terminal_of_80_columns(self):
        out, prompts = Tty(), []

        def read(prompt):
            prompts.append(prompt)
            return ""

        with mock.patch("builtins.input", read), contextlib.redirect_stdout(out), \
                mock.patch.object(shutil, "get_terminal_size",
                                  lambda *_: os.terminal_size((80, 24))):
            newer.ask(self.dirs, mock.Mock(wraps=setup.Terminal(), interactive=lambda: True))
        self.assertEqual(prompts, [QUESTION + " "])
        self.assertLess(len(prompts[0]), 80)


class AtTheEndOfAnUpdate(Finishing):
    """`jobos update --finish`, with which every update ends, of a JobOS that came with the install
    line."""

    def setUp(self):
        super().setUp()
        there = installed(MAIN, f"{NEW}\n")
        there.__enter__()
        self.addCleanup(there.__exit__, None, None, None)

    def at_a_terminal(self, *answers, out=Tty, terminal=True):
        """Run the command for a person who types these answers. Returns its status, what it wrote,
        its errors, and what was the case at each question."""
        given, stood, said, err = list(answers), [], out(), io.StringIO()

        def read(prompt):
            stood.append((said.getvalue(), dict(self.roles), self.journal()))
            said.write(prompt)
            answer = given.pop(0)
            return answer() if callable(answer) else answer

        with mock.patch("builtins.input", read), \
                mock.patch.object(client_cli, "_at_a_terminal", lambda: terminal), \
                mock.patch.object(setup.Terminal, "interactive", lambda _: terminal), \
                mock.patch.object(shutil, "get_terminal_size",
                                  lambda *_: os.terminal_size((200, 24))), \
                contextlib.chdir(self.tmp), contextlib.redirect_stdout(said), \
                contextlib.redirect_stderr(err):
            code = cli.main(["update", "--finish"])
        self.assertEqual(given, [], "an answer that nobody asked for")
        return code, said.getvalue(), err.getvalue(), stood

    def test_it_is_the_last_thing_and_both_run_by_then(self):
        self.updated()
        code, out, err, [(before, roles, journal)] = self.at_a_terminal("")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, f"{before}{QUESTION} {ON}\n")
        self.assertIn("The server and the recorder were started again", before)
        self.assertEqual((roles, journal), ({"server": "entry", "client": "entry"}, None))
        self.assertIs(newer.wanted(self.dirs), True)

    def test_the_next_update_does_not_ask(self):
        self.at_a_terminal("n")
        self.assertEqual(self.at_a_terminal()[3], [])
        self.assertIs(newer.wanted(self.dirs), False)

    def test_whoever_leaves_it_has_an_update_that_is_done(self):
        self.updated()
        code, out, err, _ = self.at_a_terminal(leaves(KeyboardInterrupt))
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.endswith(f"{QUESTION} \n"))

    def test_without_a_terminal_on_both_sides_nobody_is_asked(self):
        """Where the output goes into a file, the person would not see what the command waits
        for."""
        for how in ({"terminal": False}, {"out": io.StringIO}):
            with self.subTest(how):
                self.assertEqual(self.at_a_terminal(**how)[3], [])
        self.assertIsNone(newer.wanted(self.dirs))

    def test_an_update_that_is_not_finished_does_not_ask(self):
        """The person has something else to do first."""
        self.updated()
        self.falls.add("server")
        with mock.patch.object(update, "_started", side_effect=OSError(13, "denied")):
            code, _, _, stood = self.at_a_terminal()
        self.assertEqual((code, stood), (1, []))


class AtTheEndOfTheSetup(Computer):
    """`jobos setup` of a JobOS that came with the install line."""

    def setUp(self):
        super().setUp()
        self.of(MAIN)

    def of(self, said):
        there = installed(said, f"{OLD}\n")
        there.__enter__()
        self.addCleanup(there.__exit__, None, None, None)

    def test_it_is_the_last_thing_of_a_first_run(self):
        """After the commands that a person may need, so that whoever only wants to begin has all of
        it before a word of GitHub."""
        code, out, err = self.first_run([None, "Acme Ltd", "Yes", "Yes", ""], wait=False)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.person.questions[-1], QUESTION)
        self.assertEqual(self.person.questions.count(QUESTION), 1)
        before, after = out.split(QUESTION)
        self.assertEqual(after, f"\n{ON}\n")
        self.assertIn("What you may need afterward:", before)
        self.assertNotIn("GitHub", before)
        self.assertIs(newer.wanted(self.dirs), True)

    def test_whoever_leaves_it_has_a_computer_that_is_set_up(self):
        code, out, err = self.first_run(
            [None, "Acme Ltd", "Yes", "Yes", leaves(KeyboardInterrupt)], wait=False)
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.endswith(f"{QUESTION}\n\n"), out[-200:])
        self.assertIsNone(newer.wanted(self.dirs))

    def test_where_nobody_is_asked_it_stays_off_and_the_command_is_named(self):
        """As where an agent runs the setup."""
        for how in ({"yes": True}, {"terminal": False}):
            with self.subTest(how):
                files.remove(self.dirs.config / "client.json")
                code, out, _ = self.first_run(job="Acme Ltd", wait=False, **how)
                self.assertEqual((code, out.splitlines()[-1]), (0, OFF))
                self.assertIsNone(newer.wanted(self.dirs))

    def assert_not_a_word(self):
        """Neither to a person nor, after that, where nobody is asked."""
        _, out, _ = self.first_run([None, "Acme Ltd", "Yes", "Yes"], wait=False)
        self.assertNotIn("GitHub", out)
        files.remove(self.dirs.config / "client.json")
        _, out, _ = self.first_run(job="Acme Ltd", wait=False, yes=True)
        self.assertNotIn("GitHub", out)

    def test_nothing_is_said_to_whoever_has_answered_before(self):
        newer.want(self.dirs, False)
        self.assert_not_a_word()

    def test_nor_about_a_jobos_for_which_no_look_is_made(self):
        self.of(WhereItMeansSomething.ELSEWHERE["a clone"])
        self.assert_not_a_word()


class TheCommand(Looking):
    def update(self, *words):
        """`jobos update` with these words. It does nothing of an update."""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.tmp)}), \
                mock.patch.object(update, "look", side_effect=AssertionError("an update began")), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = cli.main(["update", *words])
            except SystemExit as ended:
                code = ended.code
        return code, out.getvalue(), err.getvalue()

    def says(self, *words):
        code, out, err = self.update("--look", *words)
        self.assertEqual((code, err), (0, ""))
        return out.splitlines()

    def at(self, seconds):
        there = time.localtime(seconds)
        return f"30 December at {there.tm_hour:02}:{there.tm_min:02}"

    def test_it_says_that_it_is_off_until_it_is_switched_on(self):
        self.assertEqual(self.says(), [OFF])
        self.assertIsNone(newer.wanted(self.dirs), "a question changes nothing")
        self.assertEqual(self.says("on"), [
            ON, "It has not looked yet. The first look comes within about an hour."])
        self.assertIs(newer.wanted(self.dirs), True)
        self.assertEqual(self.says("off"), [OFF])
        self.assertIs(newer.wanted(self.dirs), False)
        self.assertEqual(self.says(), [OFF])

    def test_no_command_asks_github(self):
        for words in ((), ("on",), (), ("off",)):
            self.says(*words)
        self.assertEqual(self.github.requests, [])

    def test_it_says_when_it_last_looked_and_what_it_found(self):
        self.says("on")
        self.look()
        self.assertEqual(self.says(), [ON, f"It last looked on {self.at(NOW)}.", LINE])
        self.has(NEW)
        self.assertEqual(self.says(), [
            ON, f"It last looked on {self.at(NOW)}, before this JobOS was installed."])

    def test_it_says_that_this_one_is_the_newest(self):
        self.says("on")
        self.has(NEW)
        self.look()
        self.assertEqual(self.says(), [
            ON, f"It last looked on {self.at(NOW)}, and this JobOS was the newest."])

    def test_it_says_that_no_answer_came_beside_what_is_known(self):
        self.says("on")
        self.github.answer = answer({"message": "API rate limit exceeded"}, "403 Forbidden")
        self.look()
        silent = f"It last looked on {self.at(NOW)}, and got no answer that it could use."
        self.assertEqual(self.says(), [ON, silent])
        files.remove(self.dirs.state / "newer.json")
        with mock.patch.object(http.client.HTTPConnection, "connect",
                               side_effect=ssl.SSLCertVerificationError("no such root")):
            self.look()
        self.assertEqual(self.says(), [ON, silent], "a root that this computer lacks")
        found = newer.last(self.dirs)._replace(newest=NEW, date=NOW - DAY / 4)
        files.write_json(self.dirs.state / "newer.json", found._asdict())
        self.assertEqual(self.says(), [ON, silent, LINE])

    def test_it_says_why_no_look_is_made_whatever_the_switch_says(self):
        here = "it was installed from a directory of this computer"
        other = "it was not installed from the archive that the install line takes"
        whys = {"a clone": here, "an archive on this computer": other, "another address": other,
                "one commit": "it was installed from one fixed commit, 4b066ec, and stays at it",
                "another branch": other, "a Git repository": other}
        self.assertEqual(whys.keys(), WhereItMeansSomething.ELSEWHERE.keys())
        for name, said in WhereItMeansSomething.ELSEWHERE.items():
            for words in ((), ("on",), ("off",)):
                with self.subTest(name, words=words):
                    self.has(OLD, said)
                    self.assertEqual(self.says(*words),
                                     [f"JobOS does not look for a newer one: {whys[name]}."])
        self.says("on")
        self.has(OLD)
        self.assertEqual(self.says()[0], ON, "the answer holds once the install line has been run")

    def test_it_goes_with_no_other_option_and_with_no_other_word(self):
        for words, why in ((("--look", "--finish"), "--look goes with no other option"),
                           (("--look", "on", "--copy-records"), "--look goes with no other option"),
                           (("--look", "daily"), "invalid choice: 'daily'")):
            with self.subTest(words):
                code, out, err = self.update(*words)
                self.assertEqual((code, out), (2, ""))
                self.assertIn(why, err)
        self.assertIsNone(newer.wanted(self.dirs))


if __name__ == "__main__":
    unittest.main()
