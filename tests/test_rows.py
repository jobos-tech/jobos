"""How what a command prints stands in a terminal (`jobos.rows`): in rows that end between words.

A stand-in takes the place of the terminal below the layers in which Python holds text back, so
these tests run on every system. The last ones give a real command a real pseudo-terminal.
"""

import ast
import contextlib
import errno
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import jobos
from jobos import cli, files, rows

PACKAGE = Path(jobos.__file__).resolve().parent
WIDTHS = (80, 60, 40)
VALUE = "acme-ltd"

SENTENCE = ("The recordings are kept on this computer, and nothing of them is sent to anybody. "
            "`jobos client pause` stops the recording until `jobos client resume`.")


def text_of(node):
    """The text of a string in the source, with a word in the place of every value that is filled
    in; None for anything else."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(part.value if isinstance(part, ast.Constant) else VALUE
                       for part in node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        sides = text_of(node.left), text_of(node.right)
        return "".join(sides) if None not in sides else None
    return None


def printed():
    """Every line of text that a command of JobOS hands to `print`, or to a function that prints a
    sentence, as it stands in the source."""
    names, found = {"print", "say", "_say", "_print", "_refused", "tell"}, set()
    for file in sorted(PACKAGE.rglob("*.py")):
        for call in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
            if isinstance(call, ast.Call) and getattr(
                    call.func, "attr", getattr(call.func, "id", None)) in names:
                for given in call.args:
                    found.update((text_of(given) or "").split("\n"))
    return sorted(found)


class Broken(unittest.TestCase):
    """`rows.broken`, which knows no terminal: the text and the columns that a row has."""

    def test_a_row_ends_where_the_next_word_has_no_room(self):
        self.assertEqual(rows.broken("one two three four five", 9), "one two\nthree\nfour five")
        self.assertEqual(rows.broken("one two", 7), "one two")
        self.assertEqual(rows.broken("one two", 6), "one\ntwo")

    def test_a_line_that_has_room_stays_as_it_is(self):
        for line in ("", " ", "two  blanks", "a blank at the end ", "a\ttab", " one before"):
            self.assertEqual(rows.broken(line, 20), line)

    def test_each_line_is_broken_by_itself_and_an_empty_one_stays(self):
        self.assertEqual(rows.broken("one two\n\nthree four\n", 6), "one\ntwo\n\nthree\nfour\n")

    def test_a_line_that_begins_with_two_blanks_belongs_to_a_table(self):
        self.assertEqual(rows.broken("  one two three", 6), "  one two three")
        self.assertEqual(rows.broken(" one two three", 6), " one\ntwo\nthree")
        self.assertEqual(rows.broken(" recordings two", 6), " recordings\ntwo")

    def test_a_text_that_goes_on_behind_what_is_in_the_row(self):
        self.assertEqual(rows.broken(" two three", 7, "one"), " two\nthree")
        self.assertEqual(rows.broken("two three", 7, "one, "), "\ntwo\nthree")
        self.assertEqual(rows.broken("s two", 7, "recording"), "s\ntwo", "the end of a word")
        self.assertEqual(rows.broken(".\none two", 7, "three"), ".\none two", "of that line alone")

    def test_a_carriage_return_goes_back_to_the_start_of_the_row(self):
        self.assertEqual(rows.broken("\r     \rone two three\n", 7, "four"),
                         "\r     \rone two\nthree\n")
        self.assertEqual(rows.broken("\rone two three", 7), "\rone two three", "a progress line")

    def test_a_word_is_not_cut(self):
        address = "https://recordings.example.com/a/very/long/way/to/a/page"
        self.assertEqual(rows.broken(f"See {address} for more.", 20), f"See\n{address}\nfor more.")
        self.assertEqual(rows.broken("a well-known name", 8), "a\nwell-known\nname")

    def test_without_room_every_blank_ends_a_row(self):
        for room in (1, 0, -1):
            self.assertEqual(rows.broken("It is `not of` use. ", room), "It\nis\n`not of`\nuse. ")

    def test_what_is_to_be_copied_is_in_one_row(self):
        """At every width, so that a row would end at each blank of it."""
        mac = "/Users/ada/Library/Application Support/jobos/config/server.json"
        windows = r"C:\Users\Ada King Lovelace\AppData\Local\jobos\config\server.json"
        for text, piece in (
                ("Then `jobos client pause --for 5m` stops it.", "`jobos client pause --for 5m`"),
                ("Start it by hand with: jobos client run --once. It goes on.",
                 "jobos client run --once."),
                ("jobos client join http://192.0.2.7:8760 ABCD-EFGH", None),
                ("This switches it on: hermes -p acme plugins enable jobos",
                 "hermes -p acme plugins enable jobos"),
                ("This installs what is missing: uv tool install --with onnxruntime jobos, and "
                 "more", "uv tool install --with onnxruntime jobos,"),
                ("It is missing: UV_TOOL_DIR=/opt/uv UV_TOOL_BIN_DIR=/opt/bin uv tool install "
                 "jobos", "UV_TOOL_DIR=/opt/uv UV_TOOL_BIN_DIR=/opt/bin uv tool install jobos"),
                ("It is missing: $env:UV_TOOL_DIR = 'C:\\My Tools'; uv tool install jobos",
                 "$env:UV_TOOL_DIR = 'C:\\My Tools'; uv tool install jobos"),
                ("It is missing: /opt/python/bin/python3 -m pip install one two",
                 "/opt/python/bin/python3 -m pip install one two"),
                ("Debian and Ubuntu: sudo apt update; sudo apt install one two",
                 "sudo apt update; sudo apt install one two"),
                ("With Homebrew: brew install ffmpeg", "brew install ffmpeg"),
                (f"The settings file {mac} sets it, and no other one.", mac),
                (f"jobos: {mac} cannot be used: Permission denied", mac),
                (f"It is written down in {windows}.", windows + "."),
                ('args = ["mcp", "--home", "/srv/jobos of acme", "acme"]', None)):
            piece = text if piece is None else piece
            for room in range(1, 100):
                broken = rows.broken(text, room)
                self.assertEqual(broken.replace("\n", " "), text)
                self.assertTrue(any(piece in row for row in broken.split("\n")), broken)

    def test_what_stands_around_it_is_broken_like_the_rest(self):
        """A sentence goes on behind a path and behind a command. The rules that keep those whole
        end where they do."""
        for text in (
                "jobos: /srv/jobos/config/server.json cannot be used: the disk is away, and "
                "nothing of it can be read until it is there again",
                "jobos: /srv/jobos/config/server.json cannot be read by this account of the "
                "computer",
                "Start it by hand with: jobos client run. Then the recorder goes on until you log "
                "out of this computer",
                "jobos server: error: argument ACTION: invalid choice: 'status' (choose from run, "
                "stop, autostart, job, env, invite)",
                "The file /srv/one was moved to /srv/two and the server reads it from there from "
                "now on"):
            for room in (39, 59, 79):
                longest = max(map(len, rows.broken(text, room).split("\n")))
                self.assertLessEqual(longest, room, rows.broken(text, room))
        self.assertEqual(rows.broken("It went from /srv/one to /srv/two now", 15),
                         "It went from\n/srv/one to\n/srv/two now", "two paths are not one")

    def test_a_sign_can_take_two_columns_or_none(self):
        wide = "\N{CJK UNIFIED IDEOGRAPH-8A18}\N{CJK UNIFIED IDEOGRAPH-9332}"
        self.assertEqual(rows.broken(f"{wide} {wide}", 9), f"{wide} {wide}")
        self.assertEqual(rows.broken(f"{wide} {wide}", 8), f"{wide}\n{wide}")
        word = 3 * "e\N{COMBINING ACUTE ACCENT}"
        self.assertEqual(rows.broken(f"{word} {word}", 7), f"{word} {word}")
        self.assertEqual(rows.broken(f"{word} {word}", 6), f"{word}\n{word}")
        self.assertEqual(rows.broken("\N{GRINNING FACE} two", 5), "\N{GRINNING FACE}\ntwo")

    def test_what_sets_a_color_takes_no_column(self):
        colored = "\x1b[1;34musage:\x1b[0m \x1b[32mjobos\x1b[0m"
        self.assertEqual(rows.broken(colored, 12), colored)
        self.assertEqual(rows.broken(colored, 11), colored.replace(" ", "\n"))

    def test_a_tab_counts_as_the_most_that_it_can_take(self):
        self.assertEqual(rows.broken("a\tb c", 11), "a\tb\nc")

    def test_every_sentence_of_the_source(self):
        """No word is cut or lost, no row is too long but for a word or a piece that is to be
        copied, and what `jobos setup` has broken by itself is not broken once more."""
        found = printed()
        self.assertGreater(len(found), 300, "the sentences were found in the source")
        self.assertGreater(len([text for text in found if len(text) > 79]), 150)
        whole = re.compile(r"`[^`]*`|(?:^|(?<=: ))jobos .*|(?:sudo apt|brew|winget) .*|(?<=: )/.*")
        for columns in WIDTHS:
            for text in found:
                with self.subTest(columns=columns, text=text):
                    broken = rows.broken(text, columns - 1)
                    if text.startswith("  "):
                        self.assertEqual(broken, text)
                        continue
                    self.assertEqual(re.sub("[ \n]+", " ", broken), re.sub(" +", " ", text))
                    self.assertEqual(rows.broken(broken, columns - 1), broken)
                    for row in broken.split("\n"):
                        if len(row) >= columns:
                            self.assertLessEqual(whole.sub("x", row).strip().count(" "), 1, row)


class Screen(io.RawIOBase):
    """A terminal, below the two layers in which Python holds back what is written to it."""

    def __init__(self):
        super().__init__()
        self.got, self.gone = b"", False

    def isatty(self):
        if self.closed:
            raise ValueError("I/O operation on closed file")
        return True

    def writable(self):
        return True

    def write(self, data):
        if self.gone:
            raise OSError(errno.EIO, "Input/output error")
        self.got += bytes(data)
        return len(data)


def stream_to(file):
    """A stream as Python opens its standard output on a terminal."""
    return io.TextIOWrapper(io.BufferedWriter(file), encoding="utf-8", newline="\n",
                            line_buffering=True)


class InATerminal(unittest.TestCase):
    """What a stream passes on while a command runs (`cli._watched`)."""

    def setUp(self):
        self.columns = 40
        self.enterContext(mock.patch.object(
            shutil, "get_terminal_size",
            lambda fallback=(80, 24): os.terminal_size((self.columns, 24))))
        self.screen = Screen()
        self.stream = stream_to(self.screen)
        self.addCleanup(lambda: setattr(self.screen, "gone", False))

    def shown(self):
        return self.screen.got.decode("utf-8")

    def test_a_sentence_is_broken_between_two_words(self):
        with cli._watched(self.stream):
            print(SENTENCE, file=self.stream)
            self.assertEqual(self.shown(), rows.broken(SENTENCE, 39) + "\n", "it is there at once")
        self.assertGreater(self.shown().count("\n"), 4)

    def test_what_is_written_in_pieces_is_one_line(self):
        for number in (1, 2, 7, 1000):
            self.screen.got = b""
            with self.subTest(number=number), cli._watched(self.stream):
                for start in range(0, len(SENTENCE), number):
                    print(SENTENCE[start:start + number], end="", file=self.stream)
                print(file=self.stream)
            self.assertEqual(self.shown(), rows.broken(SENTENCE, 39) + "\n")
        self.screen.got = b""
        with cli._watched(self.stream):
            print(*SENTENCE.split(" "), file=self.stream)
        self.assertEqual(self.shown(), rows.broken(SENTENCE, 39) + "\n")

    def test_the_rest_goes_on_behind_what_is_in_the_row_already(self):
        """At every place at which a program can have the first part shown: before a blank, behind
        one, and in a word, whose end then belongs into the same row."""
        for cut in range(1, 80):
            self.screen.got = b""
            with self.subTest(first=SENTENCE[:cut]), cli._watched(self.stream):
                print(SENTENCE[:cut], end="", file=self.stream, flush=True)
                self.assertEqual(self.shown().replace("\n", " "), SENTENCE[:cut])
                print(SENTENCE[cut:], file=self.stream)
            self.assertEqual(re.sub(" ?\n", " ", self.shown()), SENTENCE + " ")
            if " " in SENTENCE[cut - 1:cut + 1]:
                self.assertLessEqual(max(len(row.rstrip()) for row in self.shown().split("\n")), 39)

    def test_a_row_of_a_table_that_comes_in_pieces_stays_in_one(self):
        with cli._watched(self.stream):
            print("  1Password", end="", file=self.stream, flush=True)
            print(" is left out of the pictures and of the words", file=self.stream)
        self.assertEqual(self.shown(),
                         "  1Password is left out of the pictures and of the words\n")

    def test_a_row_can_be_shown_word_by_word(self):
        with cli._watched(self.stream):
            for word in SENTENCE.split(" "):
                print(word, end=" ", file=self.stream, flush=True)
        self.assertLessEqual(max(len(row.rstrip()) for row in self.shown().split("\n")), 39)
        self.assertEqual(self.shown().split(), SENTENCE.split())

    def test_a_progress_line_goes_back_to_the_start_of_its_row(self):
        """It is written as it is, however long, and what follows begins at the start of a row."""
        line = "The next recording is closed in 4 min 12 s, and is sent then."
        with cli._watched(self.stream):
            for said in (f"\r{line}", f"{line}\r"):
                self.screen.got = b""
                self.stream.write(said)
                self.assertEqual(self.shown(), said, "it does not wait for the end of a line")
            self.screen.got = b""
            self.stream.write("\r" + " " * 39 + "\r")
            print("The first recording has arrived, and this is it.", file=self.stream)
        self.assertEqual(self.shown(), "\r" + " " * 39 + "\rThe first recording has arrived, and\n"
                                                         "this is it.\n")

    def test_the_answer_to_a_question_stands_behind_its_last_word(self):
        question = "Is anything else to be deleted with the recordings of that hour? [y/N] "
        with cli._watched(self.stream):
            self.stream.write(question)
            self.stream.flush()
            self.assertEqual(self.shown(), "Is anything else to be deleted with the\n"
                                           "recordings of that hour? [y/N] ")

    def test_a_terminal_can_become_narrower_and_wider_while_the_command_runs(self):
        with cli._watched(self.stream):
            for self.columns in (40, 20, 200, 60):
                self.screen.got = b""
                print(SENTENCE, file=self.stream)
                self.assertEqual(self.shown(), rows.broken(SENTENCE, self.columns - 1) + "\n")

    def test_the_last_column_stays_free(self):
        """The older console of Windows goes on in a new row as soon as the last column is written,
        and the end of the line would then leave a row empty."""
        with cli._watched(self.stream):
            for self.columns in range(20, 90):
                self.screen.got = b""
                print(SENTENCE.replace("`", ""), file=self.stream)
                self.assertLess(max(map(len, self.shown().split("\n"))), self.columns)

    def test_an_output_that_is_no_terminal_gets_every_byte_as_it_was_printed(self):
        for binary in (io.BytesIO(), tempfile.TemporaryFile()):
            with self.subTest(binary), binary:
                stream = io.TextIOWrapper(binary, encoding="utf-8", newline="\n")
                with cli._watched(stream):
                    self.assertFalse({"write", "flush"} & set(vars(stream)),
                                     "nothing stands between")
                    print(SENTENCE, " \t ", sep="\r", file=stream, flush=True)
                binary.seek(0)
                self.assertEqual(binary.read().decode("utf-8"), f"{SENTENCE}\r \t \n")

    def test_a_stream_that_is_closed_or_none_is_left_alone(self):
        with cli._watched(None):
            pass
        self.stream.close()
        with rows.between_words(self.stream):
            self.assertRaises(ValueError, print, "one", file=self.stream)
        with stream_to(Screen()) as closed, rows.between_words(closed):
            print("one", end="", file=closed)
            closed.close()

    def test_a_thread_waits_until_the_line_of_another_is_written(self):
        """The first is held up while it breaks its text, and the second has come by then."""
        broken, within, over = rows.broken, threading.Event(), threading.Event()

        def slowly(text, *more):
            if text == "one":
                within.set()
                over.wait(0.5)
            return broken(text, *more)

        with mock.patch.object(rows, "broken", slowly), cli._watched(self.stream):
            first = threading.Thread(target=print, args=("one",), kwargs={
                "end": "", "file": self.stream, "flush": True})
            first.start()
            self.assertTrue(within.wait(60))
            print(" two", file=self.stream)
            over.set()
            first.join()
        self.assertEqual(self.shown(), "one two\n")

    def test_a_terminal_that_is_gone_is_an_error_as_before_and_its_text_is_dropped(self):
        with cli._watched(self.stream):
            self.screen.gone = True
            with self.assertRaises(OSError):
                print("one two", file=self.stream)
            self.screen.gone = False
            print("three", file=self.stream)
        self.assertNotIn("two\none", self.shown())
        self.assertTrue(self.shown().endswith("three\n"))
        self.screen.gone = True
        with cli._watched(self.stream):
            print("four", end="", file=self.stream)

    def test_what_has_no_end_of_a_line_is_there_when_the_command_ends(self):
        with cli._watched(self.stream):
            print("one", end="", file=self.stream)
            self.assertEqual(self.shown(), "")
        self.assertEqual(self.shown(), "one")

    def test_afterward_the_stream_is_as_it_was(self):
        with self.assertRaises(KeyError), cli._watched(self.stream):
            raise KeyError
        self.assertFalse({"write", "flush"} & set(vars(self.stream)))
        print(SENTENCE, file=self.stream)
        self.assertEqual(self.shown(), f"{SENTENCE}\n")

    def test_what_a_program_reads_is_printed_as_it_is(self):
        """`--json` in a terminal: a line that is broken within a text is no JSON any more."""
        with tempfile.TemporaryDirectory() as home, \
                mock.patch.dict(os.environ, {"JOBOS_HOME": home}), \
                contextlib.redirect_stdout(self.stream):
            self.assertEqual(cli.main(["server", "job", "add", "acme", "--name", "Acme Ltd"]), 0)
            self.screen.got = b""
            self.assertEqual(cli.main(["server", "invite", "acme", "--json"]), 0)
            shown = self.shown()
            self.assertEqual(shown.count("\n"), 1)
            self.assertIn("jobos client join ", json.loads(shown)["command"])
            self.screen.got = b""
            self.assertEqual(cli.main(["server", "invite", "acme"]), 0)
        self.assertIn("\n    jobos client join http", self.shown())
        self.assertIn("On the computer that records for acme,\nwithin 15 minutes, run:",
                      self.shown())


@unittest.skipIf(files.WINDOWS, "there no program is given a pseudo-terminal")
class AtATerminal(unittest.TestCase):
    """A real command. Its standard error is a pseudo-terminal, and its output that or a file."""

    def run_command(self, columns, *words, out=None):
        """Run `jobos` with these words in a terminal of so many columns. Returns the rows that it
        wrote there."""
        import fcntl
        import pty
        import struct
        import termios
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        ours, its = pty.openpty()
        self.addCleanup(os.close, ours)
        fcntl.ioctl(its, termios.TIOCSWINSZ, struct.pack("HHHH", 24, columns, 0, 0))
        environment = {**os.environ, "JOBOS_HOME": tmp.name, "PYTHONPATH": str(PACKAGE.parent)}
        environment.pop("COLUMNS", None)
        program = subprocess.Popen(
            [sys.executable, "-B", "-m", "jobos", *words], cwd=tmp.name, env=environment,
            stdin=subprocess.DEVNULL, stdout=its if out is None else out, stderr=its)
        os.close(its)
        came = b""
        with contextlib.suppress(OSError):          # what Linux says when the program has ended
            while more := os.read(ours, 65536):
                came += more
        program.wait(120)
        return came.decode("utf-8").replace("\r\n", "\n").removesuffix("\n").split("\n")

    def test_its_sentences_are_broken_at_the_width_of_the_terminal(self):
        for columns in WIDTHS:
            shown = self.run_command(columns, "hermes", "status")
            self.assertGreater(len(shown), 1)
            self.assertLess(max(map(rows.width, shown)), columns)

    def test_an_error_is_broken_at_the_width_of_its_own_terminal(self):
        """`jobos ... > file` leaves the errors in the terminal, which has to be asked itself."""
        with tempfile.TemporaryFile() as out:
            shown = self.run_command(50, "server", "timeline", "acme", "--home", "", out=out)
            self.assertGreater(len(shown), 1)
            self.assertLess(max(map(rows.width, shown)), 50)
            self.assertGreater(max(map(rows.width, shown)), 35)

    def test_a_terminal_that_does_not_know_its_width_counts_as_one_of_80_columns(self):
        shown = self.run_command(0, "hermes", "status")
        self.assertLess(max(map(len, shown)), 80)
        self.assertGreater(max(map(len, shown)), 60)


if __name__ == "__main__":
    unittest.main()
