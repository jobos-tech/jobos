"""The built-in engine `tesseract`: how its program is found, what it and ffmpeg are run with, the
pieces that a wide picture is read in, what becomes of the table that it writes, and what is said
where it lacks its data or fails.

The two programs are stand-ins, which the tests write into a temporary directory.
`tests/test_text_engines_real.py` has the real ones.
"""

import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos import files, programs
from jobos.server import engines, text_engines
from tests import test_text_engines_seam as seam

WINDOWS = sys.platform == "win32"

REAL_FFMPEG = shutil.which("ffmpeg")
"""By its path, since the tests have a `PATH` of their own."""

TESSERACT = '''"""A stand-in for Tesseract.

It adds what it was run with to the file `tesseract.called` beside itself, and writes the table in
the file `table` to the place that it is told, or that in the file `table.2` where there is one and
it is run for the second time. The file `tesseract.mode`, where there is one, says what goes wrong,
with ` the second time` at its end where it does so only then.
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

here, given = Path(__file__).parent, sys.argv[1:]
image, out = map(Path, given[:2])
with open(here / "tesseract.called", "a", encoding="utf-8") as notes:
    notes.write(json.dumps({"words": given, "threads": os.environ.get("OMP_THREAD_LIMIT"),
                            "size": image.read_bytes().split(b"\\n")[1].decode()}) + "\\n")
turn = len((here / "tesseract.called").read_text(encoding="utf-8").splitlines())
mode = here / "tesseract.mode"
mode, second, _ = (mode.read_text(encoding="utf-8") if mode.exists() else "").partition(
    " the second time")
if second and turn != 2:
    mode = ""
if mode == "keeps its picture":
    (here / f"kept.{turn}").write_bytes(image.read_bytes())
if mode == "has no data":
    language = given[given.index("-l") + 1]
    sys.exit(f"Error opening data file /opt/tessdata/{language}.traineddata\\n"
             "Please make sure the TESSDATA_PREFIX environment variable is set to your "
             f'"tessdata" directory.\\nFailed loading language \\'{language}\\'\\n'
             "Tesseract couldn't load any languages!\\nCould not initialize tesseract.")
if mode == "lacks one of its data":
    print("Failed loading language 'xyz'", file=sys.stderr)
if mode in ("prints", "fails"):
    print("a line of the screen")
    print("a line of the screen", file=sys.stderr)
if mode == "fails":
    out.with_name(out.name + ".tsv").write_text("a line of the screen", encoding="utf-8")
    sys.exit(3)
if mode == "hangs":
    started = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
    (here / "new").write_text(str(started.pid), encoding="utf-8")
    os.replace(here / "new", here / "running")
    time.sleep(600)
if mode != "writes no table":
    table = here / f"table.{turn}"
    out.with_name(out.name + ".tsv").write_bytes(
        (table if table.exists() else here / "table").read_bytes())
'''

FFMPEG = '''"""A stand-in for ffmpeg, which writes a picture of two pixels, whatever it is given.

Where the file `ffmpeg.mode` says that it fails, it ends with the status 1: each time, or the second
time alone.
"""
import json
import sys
from pathlib import Path

here, given = Path(__file__).parent, sys.argv[1:]
with open(here / "ffmpeg.called", "a", encoding="utf-8") as notes:
    notes.write(json.dumps({"words": given}) + "\\n")
Path(given[-1]).write_bytes(b"P6\\n2 1\\n255\\n" + bytes(6))
turn = len((here / "ffmpeg.called").read_text(encoding="utf-8").splitlines())
mode = here / "ffmpeg.mode"
mode = mode.read_text(encoding="utf-8") if mode.exists() else ""
if mode == "fails" or mode == "fails the second time" and turn == 2:
    sys.exit("a line of the screen")
'''

HEAD = "\t".join("level page_num block_num par_num line_num word_num left top width height conf "
                 "text".split())


def row(text, block=1, par=1, line=1, word=1, left=20, top=40, width=60, height=24, level=5,
        page=1):
    return "\t".join(map(str, (level, page, block, par, line, word, left, top, width, height,
                               96.5 if level == 5 else -1, text)))


KNOWN = [row("market", 1, left=50, width=114), row("window", 1, word=2, left=174, width=127),
         row("yellow", 2), row("paper", 2, word=2), row("seven", 3), row("second", 4)]


class Case(seam.Case):
    def setUp(self):
        super().setUp()
        self.bin = self.tmp / "bin"
        self.work = self.tmp / "work"
        self.work.mkdir()
        self.picture = seam.jpeg(self.work / "001.jpg", 640, 480)
        # Only what a test puts there is found. A shell script needs nothing of the `PATH`: it
        # names this Python by its path.
        path = mock.patch.dict(os.environ, {"PATH": str(self.bin)})
        path.start()
        self.addCleanup(path.stop)
        self.ffmpeg = self.program("ffmpeg", FFMPEG)

    def program(self, name, source, directory=None, called=None):
        """Lay out a stand-in program that can be started by its name. Returns its path."""
        directory = directory or self.bin
        directory.mkdir(exist_ok=True)
        script = directory / f"{called or name}.py"
        script.write_text(source, encoding="utf-8")
        if WINDOWS:
            path = directory / f"{name}.cmd"
            path.write_text(f'@"{sys.executable}" "{script}" %*\n', encoding="mbcs")
        else:
            path = directory / name
            path.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n',
                            encoding="utf-8")
            path.chmod(0o755)
        return str(path)

    def engine(self, *rows, mode=None, ffmpeg="ffmpeg", **more):
        """The engine as the settings choose it, whose program writes a table of these rows."""
        self.program("tesseract", TESSERACT)
        self.table(*rows)
        self.mode("tesseract", mode)
        engine, sentence = text_engines.choose(
            seam.settings("tesseract", **more) | {"ffmpeg": ffmpeg})
        self.assertIsNone(sentence)
        return engine

    def table(self, *rows, head=HEAD, turn=None):
        """The table that the program writes, each time or in this `turn` alone."""
        (self.bin / (f"table.{turn}" if turn else "table")).write_bytes(
            "\n".join([head, *rows, ""]).encode("utf-8"))

    def mode(self, program, word):
        place = self.bin / f"{program}.mode"
        place.write_text(word, encoding="utf-8") if word else place.unlink(missing_ok=True)

    def called(self, program, directory=None):
        """What the stand-in was run with, each time."""
        notes = (directory or self.bin) / f"{program}.called"
        if not notes.exists():
            return []
        return [json.loads(line) for line in notes.read_text(encoding="utf-8").splitlines()]

    def forget(self):
        """What the programs were run with is forgotten, so that the next time is their first."""
        for program in ("ffmpeg", "tesseract"):
            (self.bin / f"{program}.called").unlink(missing_ok=True)

    def left(self):
        return sorted(os.listdir(self.work))


class WhereItIs(Case):
    LACKS = ("`screen_text.engine` is `tesseract`, and no program of that name is found. Install "
             "Tesseract with your system's packages, or name its program with "
             "`screen_text.program` in the server's settings.")

    def test_it_is_there_where_its_program_is_found_by_its_name(self):
        self.assertEqual(self.choose("tesseract"), (None, self.LACKS))
        self.program("tesseract", TESSERACT)
        engine, sentence = self.choose("tesseract")
        self.assertIsNone(sentence)
        self.assertEqual((engine.name, engine.model), ("tesseract", "eng"))
        self.assertEqual(text_engines.named(engine), "tesseract eng")
        self.assertEqual(self.called("tesseract"), [], "nothing is run to know that")

    def test_the_setting_names_another_program_and_that_one_is_used(self):
        self.program("tesseract", TESSERACT)
        elsewhere = self.tmp / "opt"
        other = self.program("reader-5", TESSERACT, elsewhere, called="tesseract")
        (elsewhere / "table").write_text(f"{HEAD}\n{row('found')}\n", encoding="utf-8")
        engine, _ = self.choose("tesseract", program=other)
        self.assertEqual([line["text"] for line in engine.read(self.picture)], ["found"])
        self.assertEqual((len(self.called("tesseract", elsewhere)), self.called("tesseract")),
                         (1, []))

    def test_a_program_that_the_setting_names_and_that_is_not_there(self):
        """Also where there is one of the name `tesseract`: the setting asks for another."""
        self.program("tesseract", TESSERACT)
        self.assertEqual(self.choose("tesseract", program="reader-5"), (
            None, "The program reader-5, which the setting `screen_text.program` names, was not "
                  "found."))

    def test_a_setting_of_another_kind_is_taken_as_not_set(self):
        self.program("tesseract", TESSERACT)
        for more in ({"program": 5, "language": ["eng"]}, {"program": "", "language": ""}):
            with self.subTest(more=more):
                self.assertEqual(text_engines.named(self.choose("tesseract", **more)[0]),
                                 "tesseract eng")

    def test_it_is_not_used_where_the_settings_do_not_name_it(self):
        self.program("tesseract", TESSERACT)
        with mock.patch.object(engines, "_importable", lambda name: False):
            self.assertIn("No text recognition is installed", self.choose()[1])

    def test_a_package_that_registers_its_name_does_not_get_it(self):
        self.packages.add(entries={"tesseract": f"{seam.MODULE}:Engine"})
        self.program("tesseract", TESSERACT)
        self.assertIs(type(self.choose("tesseract")[0]), text_engines.Tesseract)


class Running(Case):
    def test_the_two_programs_are_run_as_they_were_measured(self):
        """The picture is enlarged to twice its size, and read in the mode for sparse text."""
        engine = self.engine(row("found"))
        with mock.patch.dict(os.environ, text_engines.environment()):
            engine.read(self.picture)
        large = f"{self.picture}.ppm"
        self.assertEqual([noted["words"] for noted in self.called("ffmpeg")], [
            ["-v", "error", "-nostdin", "-y", "-threads", "1", "-filter_threads", "1",
             "-i", str(self.picture), "-vf", "scale=iw*2:ih*2:flags=lanczos", "-frames:v", "1",
             "-pix_fmt", "rgb24", large]])
        self.assertEqual(self.called("tesseract"), [
            {"words": [large, str(self.picture), "-l", "eng", "--psm", "11",
                       "-c", "tessedit_create_tsv=1"], "threads": "1", "size": "2 1"}])

    def test_the_settings_name_the_data_and_the_ffmpeg(self):
        other = self.program("ffmpeg-7", FFMPEG, self.tmp / "opt", called="ffmpeg")
        engine = self.engine(row("found"), language="abc+def", ffmpeg=other)
        self.assertEqual(text_engines.named(engine), "tesseract abc+def")
        engine.read(self.picture)
        [noted] = self.called("tesseract")
        self.assertEqual(noted["words"][2:4], ["-l", "abc+def"])
        self.assertEqual((len(self.called("ffmpeg", self.tmp / "opt")), self.called("ffmpeg")),
                         (1, []))

    def test_the_programs_are_started_by_the_path_by_which_jobos_finds_them(self):
        """As on Windows right after winget has installed one: the `PATH` of the server does not
        lead to it, and it is found among the links of winget."""
        engine = self.engine(row("found"))
        ending = ".cmd" if WINDOWS else ""
        with mock.patch.dict(os.environ, {"PATH": str(self.work)}), mock.patch.object(
                programs, "find", lambda name, platform=None: str(self.bin / (name + ending))):
            self.assertIsNone(engine.missing())
            self.assertEqual([line["text"] for line in engine.read(self.picture)], ["found"])

    def test_nothing_is_left_beside_the_picture(self):
        engine = self.engine(row("found"))
        engine.read(self.picture)
        self.assertEqual(self.left(), ["001.jpg"])
        for program, mode in (("tesseract", "fails"), ("ffmpeg", "fails")):
            with self.subTest(program=program):
                self.mode(program, mode)
                self.refused(engine.read, self.picture)
                self.assertEqual(self.left(), ["001.jpg"])

    @unittest.skipUnless(REAL_FFMPEG, "the real ffmpeg enlarges the picture")
    def test_the_real_ffmpeg_makes_the_picture_twice_as_large(self):
        engine = self.engine(*KNOWN, ffmpeg=REAL_FFMPEG)
        text_engines.prove(engine, self.work)
        self.assertEqual([noted["size"] for noted in self.called("tesseract")], ["480 320"] * 2,
                         "the picture with known words, in halves")
        # The picture of the other tests has a size and nothing that could be decoded.
        self.assertRegex(self.refused(engine.read, self.picture), r"^tesseract failed on a "
                         r"picture: ffmpeg ended with status -?\d+\.$")


class Wide(Case):
    """Two screens side by side are one picture. Where one of them is dark and the other light,
    Tesseract misses words of it that it finds on each alone. So a picture that is more than twice
    as wide as it is high is read in pieces."""

    WHOLE = "scale=iw*2:ih*2:flags=lanczos"

    def assertPieces(self, width, height, *pieces):
        """Has a picture of this size read and holds what the two programs were run with to the
        `pieces`, each given by its left edge and its width, and each line to the place of the
        piece that it was found in. No piece stands for a picture that is read whole."""
        engine = self.engine()
        self.forget()
        picture = seam.jpeg(self.work / "002.jpg", width, height)
        places = pieces or [(0, width)]
        for turn in range(1, len(places) + 1):
            self.table(row(f"word-{turn}"), turn=turn)
        self.assertEqual(engine.read(picture), [
            seam.line(f"word-{turn}", left + 10, 20, 30, 12)
            for turn, (left, _) in enumerate(places, 1)])
        cut, read = ([noted["words"] for noted in self.called(program)]
                     for program in ("ffmpeg", "tesseract"))
        filters = [f"crop=w={wide}:x={left}:exact=1,{self.WHOLE}" for left, wide in pieces]
        larges = [words[-1] for words in cut]
        self.assertEqual(cut, [
            ["-v", "error", "-nostdin", "-y", "-threads", "1", "-filter_threads", "1",
             "-i", str(picture), "-vf", chain, "-frames:v", "1", "-pix_fmt", "rgb24", large]
            for chain, large in zip(filters or [self.WHOLE], larges, strict=True)])
        outs = [words[1] for words in read]
        self.assertEqual(read, [
            [large, out, "-l", "eng", "--psm", "11", "-c", "tessedit_create_tsv=1"]
            for large, out in zip(larges, outs, strict=True)])
        if not pieces:
            self.assertEqual((larges, outs), ([f"{picture}.ppm"], [str(picture)]))
        # Each piece has files of its own, whose names begin with that of the picture.
        self.assertEqual((len(set(larges)), len(set(outs))), (len(places), len(places)))
        for name in larges + outs:
            self.assertTrue(name.startswith(str(picture)), name)
        self.assertEqual(self.left(), ["001.jpg", "002.jpg"])

    def test_a_screen_is_read_whole_with_the_two_commands_that_were_measured(self):
        self.assertPieces(1920, 1080)

    def test_two_screens_are_read_apart_and_their_lines_stand_where_they_stood(self):
        self.assertPieces(3840, 1080, (0, 1920), (1920, 1920))
        self.assertPieces(2161, 1080, (0, 1080), (1080, 1081))
        self.assertPieces(4000, 1000, (0, 2000), (2000, 2000))
        self.assertPieces(1000, 400, (0, 500), (500, 500))

    def test_a_picture_whose_halves_are_still_too_wide_is_read_in_more_pieces(self):
        self.assertPieces(5760, 1080, (0, 1920), (1920, 1920), (3840, 1920))
        self.assertPieces(4001, 1000, (0, 1333), (1333, 1334), (2667, 1334))
        self.assertPieces(8001, 1000, (0, 1600), (1600, 1600), (3200, 1600), (4800, 1600),
                          (6400, 1601))

    def test_a_picture_that_is_no_more_than_twice_as_wide_as_high_is_read_whole(self):
        self.assertPieces(2160, 1080)
        self.assertPieces(3840, 2160)
        self.assertPieces(6400, 3200)

    def test_a_program_that_fails_on_the_second_piece_fails_the_picture(self):
        """The lines of the first piece are not given for the picture, and beside it stands what
        stood there before."""
        picture = seam.jpeg(self.work / "002.jpg", 3840, 1080)
        for name in ("002.jpg.before", "003.jpg"):
            (self.work / name).write_text(name, encoding="utf-8")
        there = self.left()
        for program, mode, said in (
                ("tesseract", "fails", "tesseract ended with status 3"),
                ("ffmpeg", "fails", "ffmpeg ended with status 1"),
                ("tesseract", "writes no table", "FileNotFoundError")):
            with self.subTest(program=program, mode=mode):
                engine = self.engine(row("found"))
                self.forget()
                self.mode(program, f"{mode} the second time")
                self.assertEqual(self.refused(engine.read, picture),
                                 f"tesseract failed on a picture: {said}.")
                self.assertEqual(len(self.called(program)), 2)
                self.mode(program, None)
                self.assertEqual(self.left(), there)
                self.assertEqual((self.work / "002.jpg.before").read_text(encoding="utf-8"),
                                 "002.jpg.before")

    @unittest.skipUnless(REAL_FFMPEG, "the real ffmpeg cuts the picture")
    def test_the_real_ffmpeg_cuts_where_the_piece_begins(self):
        """Also at an uneven column. ffmpeg takes the even one before it for a picture of the kind
        that the server makes, unless it is told to be exact."""
        picture = self.work / "002.jpg"
        # Black up to the edge between the two pieces, and white from there on.
        subprocess.run([REAL_FFMPEG, "-v", "error", "-nostdin", "-y", "-f", "lavfi", "-i",
                        "color=c=black:s=1003x400,format=yuv444p,"
                        "drawbox=x=501:y=0:w=502:h=400:color=white:t=fill", "-frames:v", "1",
                        "-pix_fmt", "yuvj420p", "-q:v", "4", str(picture)], check=True)
        engine = self.engine(row("found"), mode="keeps its picture", ffmpeg=REAL_FFMPEG)
        self.assertEqual([line["left"] for line in engine.read(picture)], [10, 511])
        kept = [(self.bin / f"kept.{turn}").read_bytes().split(b"\n", 3) for turn in (1, 2)]
        self.assertEqual([size for _, size, _, _ in kept], [b"1002 800", b"1004 800"])
        black, white = (pixels for _, _, _, pixels in kept)
        self.assertLess(max(black[1002 * 3 - 3:1002 * 3]), 60, "the last column of the left one")
        self.assertGreater(min(white[:3]), 200, "the first column of the right one")


class Table(Case):
    def read(self, *rows):
        return self.engine(*rows).read(self.picture)

    def test_the_words_of_one_line_are_joined_and_the_box_is_halved(self):
        """The box is the smallest that holds the halves of the words' boxes."""
        self.assertEqual(self.read(
            row("", level=1, block=0, par=0, line=0, word=0, left=0, top=0, width=1280),
            row("", level=4, word=0, left=9, top=9, width=900, height=900),
            row("found", left=51, top=48, width=114, height=28),
            row("stock", word=2, left=174, top=47, width=127, height=30)),
            [seam.line("found stock", 25, 23, 126, 16)])
        self.assertEqual(self.read(row("wide", left=20, top=40, width=60, height=24)),
                         [seam.line("wide", 10, 20, 30, 12)])
        # The first word is not always the one that begins first or ends last.
        self.assertEqual(self.read(row("b", left=60, top=40, width=60, height=40),
                                   row("a", word=2, left=20, top=44, width=20, height=20)),
                         [seam.line("b a", 10, 20, 50, 20)])

    def test_another_number_of_a_page_a_block_a_paragraph_or_a_line_begins_another_line(self):
        self.assertEqual([line["text"] for line in self.read(
            row("one"), row("line", word=2), row("two", line=2), row("three", par=2),
            row("four", block=2), row("five", page=2), row("more", word=3))],
            ["one line more", "two", "three", "four", "five"])

    def test_a_table_without_words_is_a_picture_without_words(self):
        self.assertEqual(self.read(row("", level=1, word=0)), [])
        self.assertEqual(self.read(), [])
        self.assertEqual(self.read(row(" ")), [])

    def test_the_text_of_a_word_is_taken_as_it_stands(self):
        """The table has no quotes around a text, so one in it is a sign like any other."""
        for text, kept in (('"found', '"found'), ("QF-20817", "QF-20817"),
                           ("caf\u00e9", "caf\u00e9"), ("a\u2028b", "a b")):
            with self.subTest(text=text):
                self.assertEqual([line["text"] for line in self.read(row(text), row("x", word=2))],
                                 [f"{kept} x"])

    def test_a_table_whose_lines_end_as_on_windows(self):
        self.assertEqual([line["text"] for line in self.read(row("found") + "\r",
                                                             row("stock", word=2) + "\r")],
                         ["found stock"])

    def test_a_table_of_another_form_is_a_failure_and_no_empty_screen(self):
        engine = self.engine()
        for wrong in (row("a").replace("\t20\t", "\ta line of the screen\t"),
                      row("a").rpartition("\t")[0], row("a") + "\ta line of the screen"):
            with self.subTest(wrong=wrong):
                self.table(wrong)
                self.assertEqual(self.refused(engine.read, self.picture),
                                 "tesseract failed on a picture: ValueError.")


class Failing(Case):
    """Each sentence says what is wrong without a word that a program printed: `refused` holds
    that, and the log has nothing at all."""

    def refused(self, call, *given):
        with self.assertNoLogs("jobos.server", "DEBUG"):
            return super().refused(call, *given)

    def test_data_that_is_not_there_is_named_with_the_setting_that_names_it(self):
        engine = self.engine(mode="has no data", language="xyz")
        sentence = ("tesseract is installed, and has no data named `xyz`. Install that data with "
                    "your system's packages, or name data that is there with "
                    "`screen_text.language` in the server's settings.")
        self.assertEqual(self.refused(text_engines.prove, engine, self.work), sentence)
        self.assertEqual(self.refused(engine.read, self.picture), sentence)
        self.assertIn("has no data named `eng`.", self.refused(
            text_engines.prove, self.engine(mode="has no data"), self.work))
        self.assertEqual(self.left(), ["001.jpg"])

    def test_a_program_that_lacks_one_of_several_data_and_reads_with_the_others(self):
        """It says so in the same words, and ends with the status 0."""
        engine = self.engine(*KNOWN, mode="lacks one of its data", language="eng+xyz")
        self.assertIsNone(text_engines.prove(engine, self.work))

    def test_a_program_that_ends_with_another_status(self):
        for program, status in (("tesseract", 3), ("ffmpeg", 1)):
            with self.subTest(program=program):
                engine = self.engine(*KNOWN)
                self.mode(program, "fails")
                self.assertEqual(self.refused(engine.read, self.picture), "tesseract failed on a "
                                 f"picture: {program} ended with status {status}.")
                self.assertEqual(self.refused(text_engines.prove, engine, self.work),
                                 "tesseract failed on the picture that JobOS tries it with: "
                                 f"{program} ended with status {status}.")
                self.mode(program, None)

    def test_a_program_that_prints_a_line_of_the_screen_and_works(self):
        engine = self.engine(row("found"), mode="prints")
        with self.assertNoLogs("jobos.server", "DEBUG"):
            self.assertEqual([line["text"] for line in engine.read(self.picture)], ["found"])

    def test_a_program_that_writes_no_table_or_cannot_be_started(self):
        engine = self.engine(mode="writes no table")
        self.assertEqual(self.refused(engine.read, self.picture),
                         "tesseract failed on a picture: FileNotFoundError.")
        engine = self.engine(row("found"), ffmpeg=str(self.tmp / "no-ffmpeg"))
        self.assertEqual(self.refused(engine.read, self.picture),
                         "tesseract failed on a picture: FileNotFoundError.")

    def test_a_program_that_never_comes_back_can_be_ended_with_what_it_started(self):
        """The server ends the process that reads with everything below it. Here the program is
        ended alone, and the reading ends with it."""
        engine = self.engine(mode="hangs")
        told = []
        reading = threading.Thread(
            target=lambda: told.append(self.refused(engine.read, self.picture)))
        reading.start()
        running, until = self.bin / "running", time.monotonic() + 60
        while not running.exists() and time.monotonic() < until:
            time.sleep(0.05)
        # The stand-in has just put the file in its place, and for a moment after that Windows
        # can refuse to open it.
        below = int(files.patiently(running.read_text, "utf-8"))
        if WINDOWS:
            [child] = engines._children
            subprocess.run([programs.of_windows("taskkill"), "/PID", str(child.pid), "/T", "/F"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            engines.stop_children()
            os.kill(below, signal.SIGKILL)
        reading.join(60)
        self.assertFalse(reading.is_alive())
        [sentence] = told
        self.assertRegex(sentence, r"^tesseract failed on a picture: tesseract ended with status "
                                   r"-?\d+\.$")
        self.assertEqual(self.left(), ["001.jpg"])


if __name__ == "__main__":
    unittest.main()
