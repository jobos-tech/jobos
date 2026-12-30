"""The rows into which `jobos setup` breaks a sentence in a terminal of 80, 60 and 40 columns.

The sentences are those of `jobos/setup.py` itself, read from the module, and those about the
recorder's status and about what it needs, which the setup prints as well.
"""

import ast
import contextlib
import io
import os
import re
import shutil
import unittest
from pathlib import Path
from unittest import mock

from jobos import setup
from jobos.client import describe
from jobos.client.recorder import needs
from tests import test_setup as stand_ins

NOW = 1773483330.0  # 2026-03-14 10:15:30 UTC
WIDTHS = (80, 60, 40)
VALUE = "acme-ltd"

PICTURE = ("This is your screen as it was recorded at 10:15:02: /Users/ada/Library/Application "
           "Support/JobOS/state/acme-ltd-20260314T101502.jpg")


def words(node):
    """The text of a string in the source, with a word in the place of every value that is
    filled in; None for anything else."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(part.value if isinstance(part, ast.Constant) else VALUE
                       for part in node.values)
    return None


def sentences():
    """Every text that `jobos/setup.py` hands to its terminal as it stands in the module."""
    found = []
    for call in ast.walk(ast.parse(Path(setup.__file__).read_text(encoding="utf-8"))):
        if (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                and call.func.attr in ("say", "choose", "offer", "line") and call.args):
            text = words(call.args[0])
            if text:
                found.append(text)
    return found


def of_the_status():
    """What the setup prints of the recorder's status, in each state that ends in a command."""
    waits = {"written_at": "2026-03-14T10:15:27Z",
             "video": {"state": "running"}, "audio": {"state": "running"},
             "capture": {"gate": "consent_needed", "error": "the desktop's service for sharing "
                                                            "the screen did not answer in time"}}
    stopped = {**waits, "video": {"state": "stopped"}, "audio": {"state": "stopped"}}
    return [line for status in ({}, waits, stopped, {**waits, "written_at": ""})
            for entry in (False, True) for system in ("linux", "darwin")
            for line in describe.lines(status, NOW, system, entry=entry, installed="0.0.1")]


class Rows(unittest.TestCase):
    def setUp(self):
        self.columns = 80
        self.enterContext(mock.patch.object(
            shutil, "get_terminal_size",
            lambda *fallback: os.terminal_size((self.columns, 24))))

    def said(self, text, out=None):
        """The rows that the terminal prints of `text`."""
        out = stand_ins.Tty() if out is None else out
        with contextlib.redirect_stdout(out):
            setup.Terminal().say(text)
        self.assertTrue(out.getvalue().endswith("\n"))
        return out.getvalue()[:-1].split("\n")

    def holds(self, text, commands):
        """What holds of the rows of every sentence: none is too long but for a command or a
        word that is, each of the `commands` stands in one row, and the rows with a blank
        between them are the sentence, so no word was broken."""
        rows = self.said(text)
        self.assertEqual(" ".join(rows), text)
        for command in commands:
            self.assertTrue(any(command in row for row in rows), rows)
        for row in rows:
            if len(row) > self.columns - 1:
                self.assertTrue(" " not in row or any(
                    row.strip(".,:;") == command.strip(".,:;") for command in commands), row)

    def test_the_setups_own_sentences(self):
        texts = sentences()
        self.assertGreater(len(texts), 50, "the sentences were found in the module")
        long = [text for text in texts if len(text) > 79]
        self.assertGreater(len(long), 20, "and many of them need more than one row")
        for self.columns in WIDTHS:
            for text in texts:
                with self.subTest(columns=self.columns, text=text):
                    if text.startswith("  "):
                        self.assertEqual(self.said(text), [text])
                    else:
                        self.holds(text, re.findall("`[^`]*`", text)
                                   + re.findall("(?<=: )jobos .*", text))

    def test_the_sentences_about_the_recorder(self):
        """They name a command at the end of a line without backticks."""
        texts = of_the_status()
        for ends in ("jobos client run", "jobos client autostart on", "jobos client allow"):
            self.assertTrue(any(text.endswith(f": {ends}") for text in texts), ends)
        for self.columns in WIDTHS:
            for text in texts:
                with self.subTest(columns=self.columns, text=text):
                    self.holds(text, re.findall("`[^`]*`", text)
                               + re.findall("(?<=: )jobos .*", text))

    def test_the_rows_are_as_full_as_the_window_is_wide_less_one_column(self):
        text = "The recordings are kept on a computer that you choose, and nothing is sent."
        self.assertEqual(self.said(text), [text])
        self.columns = len(text) + 1
        self.assertEqual(self.said(text), [text], "a row may end one column before the last")
        self.columns = len(text)
        self.assertEqual(self.said(text), [text.removesuffix(" sent."), "sent."])
        self.columns = 40
        self.assertEqual(self.said(text), [
            "The recordings are kept on a computer", "that you choose, and nothing is sent."])

    def test_a_command_is_in_one_row_also_where_it_is_longer_than_one(self):
        self.columns = 40
        self.assertEqual(self.said("To stop it, `jobos client autostart off` keeps it off."), [
            "To stop it,", "`jobos client autostart off` keeps it", "off."])
        self.assertEqual(self.said("Run `jobos server engine install faster-whisper --yes`, then "
                                   "go on."), [
            "Run", "`jobos server engine install faster-whisper --yes`,", "then go on."])

    def test_a_path_at_the_end_of_a_line_is_in_one_row(self):
        """Many directories on a Mac have a blank in their name."""
        for self.columns in WIDTHS:
            self.assertEqual(self.said(PICTURE)[-1], PICTURE.partition("02: ")[2])
        windows = "The picture is here: C:\\Users\\Ada Lovelace\\AppData\\Local\\JobOS\\a.jpg"
        self.assertEqual(self.said(windows)[-1], windows.partition(": ")[2])

    def test_a_command_that_installs_what_is_missing_is_in_one_row(self):
        """What the recorder needs is named with such a command in a sentence or at the end
        of one. At every width, so that a row would end at each of its blanks."""
        with mock.patch.object(needs, "_has_manager", return_value=True):
            lacks = [(f"missing  ffmpeg: {needs.no_ffmpeg('no such program', system)}", command)
                     for system, command in (
                         ("linux", "sudo apt install ffmpeg"), ("darwin", "brew install ffmpeg"),
                         ("win32", "winget install Gyan.FFmpeg --source winget"))]
        for here, of_an_agent in (("/home/ada/bin/ffmpeg", None),
                                  (None, "/home/ada/.hermes/tools/ffmpeg-9.0.1/bin/ffmpeg")):
            with mock.patch.object(needs.programs, "find", return_value=here), \
                    mock.patch.object(needs.programs, "of_hermes", return_value=of_an_agent):
                lacks.append((f"missing  ffmpeg: {needs.no_ffmpeg('ffmpeg', 'linux')}",
                              "sudo apt install ffmpeg"))
        with mock.patch.object(needs, "_has_manager", return_value=False):
            bindings = needs._program("no such program", "it asks the desktop", "one two", None)
        lacks.append((bindings.line(), "sudo apt install one two"))
        for self.columns in range(30, 121):
            for text, command in lacks:
                rows = self.said(text)
                self.assertEqual(" ".join(rows), text)
                self.assertTrue(any(command in row for row in rows), rows)
                self.assertLessEqual(max(map(len, rows)), max(
                    self.columns - 1, len(command) + 2, *map(len, text.split())))

    def test_what_a_colon_sets_apart_and_is_no_command_is_broken_like_the_rest(self):
        self.columns = 40
        self.assertEqual(self.said("It reports: the picture of the screen did not come in time"),
                         ["It reports: the picture of the screen", "did not come in time"])

    def test_a_word_that_is_longer_than_the_row_is_left_whole(self):
        self.columns = 40
        address = "https://recordings.example.com/a/very/long/way/to/a/page"
        self.assertEqual(self.said(f"See {address} for more."), ["See", address, "for more."])

    def test_a_single_backtick_ends_nothing_and_keeps_nothing(self):
        self.columns = 40
        text = "The name holds a ` and the sentence goes on after it for a while."
        self.assertEqual(self.said(text), ["The name holds a ` and the sentence",
                                           "goes on after it for a while."])

    def test_a_line_that_begins_with_two_blanks_is_printed_as_it_is(self):
        self.columns = 40
        table = "  jobos client pause  stops the recording until `jobos client resume`"
        self.assertEqual(self.said(table), [table])
        self.assertEqual(self.said(" one blank is no table, and this is broken"),
                         [" one blank is no table, and this is", "broken"])

    def test_each_line_of_a_text_is_broken_by_itself(self):
        self.columns = 40
        self.assertEqual(self.said("The entry is installed: it starts at login.\n"
                                   "The recorder was started now.\n\n    jobos client run"), [
            "The entry is installed: it starts at", "login.", "The recorder was started now.",
            "", "    jobos client run"])

    def test_where_the_output_is_no_terminal_a_sentence_is_one_line(self):
        self.columns = 40
        for text in sentences():
            self.assertEqual(self.said(text, io.StringIO()), [text])

    def test_a_window_without_room_breaks_at_every_blank(self):
        for self.columns in (2, 1, 0):
            self.assertEqual(self.said("It is `not of` use."), ["It", "is", "`not of`", "use."])

    def test_the_row_of_a_wait_is_cleared_once_and_then_the_rows_follow(self):
        self.columns = 40
        out = stand_ins.Tty()
        with contextlib.redirect_stdout(out):
            terminal = setup.Terminal()
            terminal.progress("a minute")
            terminal.say("The first recording has arrived, and this is it.")
        self.assertEqual(out.getvalue(), "\ra minute\r" + " " * 39 + "\rThe first recording has "
                                         "arrived, and\nthis is it.\n")

    def test_a_question_is_broken_too_and_its_last_row_waits_for_the_answer(self):
        [question] = [text for text in sentences() if text.startswith("What is the job called?")]
        for self.columns in WIDTHS:
            out, prompts = stand_ins.Tty(), []
            with contextlib.redirect_stdout(out), mock.patch(
                    "builtins.input", lambda prompt="": prompts.append(prompt) or " Acme Ltd "):
                self.assertEqual(setup.Terminal().line(question), "Acme Ltd")
            [prompt] = prompts
            blank, *rows = (out.getvalue() + prompt).split("\n")
            self.assertEqual((blank, " ".join(rows)), ("", f"{question} "))
            self.assertLessEqual(max(map(len, rows)), self.columns)
            self.assertGreater(len(rows), 1)


if __name__ == "__main__":
    unittest.main()
