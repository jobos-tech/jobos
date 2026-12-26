"""`docs/capture.md` against the code: that it leaves out nothing of the interface, that its order
of a pass and its words for the gate are the recorder's, that its links lead somewhere, and that
the module it prints records.
"""

import json
import os
import re
import shutil
import subprocess
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from jobos import ring
from jobos.client import describe
from jobos.client.recorder import modules as M
from jobos.client.recorder import shared
from jobos.client.recorder import supervisor as S
from tests import test_recorder_modules_example as example
from tests import test_recorder_modules_recording as recording

DOCUMENT = example.ROOT / "docs" / "capture.md"


def text():
    return DOCUMENT.read_text(encoding="utf-8")


def section(title):
    """The text under the heading `title`, up to the next heading of the same level or above."""
    level, found = title.split(" ")[0], []
    lines = iter(text().splitlines())
    for line in lines:
        if line == title:
            break
    else:
        raise AssertionError(f"no heading {title!r}")
    for line in lines:
        if line.startswith("#") and len(line.split(" ")[0]) <= len(level):
            break
        found.append(line)
    return "\n".join(found)


def blocks(language):
    """The blocks of code of one language, in their order."""
    return re.findall(rf"^```{language}\n(.*?)^```$", text(), re.S | re.M)


def first_cells(table):
    """What stands in backquotes in the first cell of the rows of a table."""
    return [name for row in re.findall(r"^\|([^|]*)\|", table, re.M)
            for name in re.findall(r"`([^`]+)`", row)]


class Said(unittest.TestCase):
    def test_every_part_of_the_interface_has_a_row(self):
        rows = {cell.partition("(")[0] for cell in first_cells(section("### The methods"))}
        self.assertEqual(rows, {name for name, value in vars(shared.Capture).items()
                                if not name.startswith("_")
                                and (callable(value) or isinstance(value, classmethod))})
        rows = set(first_cells(section("### The attributes of the class")))
        self.assertEqual(rows, {name for name, value in vars(shared.Capture).items()
                                if not name.startswith("_")
                                and not (callable(value) or isinstance(value, classmethod))})

    def test_the_methods_without_a_default_are_said_to_have_none(self):
        without = re.findall(r"^\| `(\w+)\([^|]*\| none \|", section("### The methods"), re.M)
        self.assertEqual(set(without), set(shared.REQUIRED))

    def test_the_words_of_the_gate_are_those_that_the_status_has_a_sentence_for(self):
        self.assertEqual(set(first_cells(section("## The gate"))),
                         {"recording", "consent_needed", *describe._NOT_RECORDING})

    def test_what_a_recorder_does_without_a_sentence_is_quoted_as_it_is_said(self):
        status = {"written_at": "2026-03-14T10:15:00Z", "capture": {"gate": "no_signal"},
                  "video": {"state": "no_signal"}, "audio": {"state": "no_signal"}}
        [said] = describe.lines(status, describe.written(status))
        self.assertIn(f"`{said}`", section("## The gate").replace("\n", " "))

    def test_the_settings_it_names_are_settings_of_the_recorder(self):
        named = first_cells(section("### What a module has"))
        settings = {name for name in named if not name.startswith("self.")}
        [by_hand] = re.findall(r"^\| `none` \|.*", text(), re.M)
        settings.update(re.findall(r"`(\w+)`", by_hand.partition("the X display")[2]))
        self.assertEqual(len(settings), 11)
        with mock.patch.dict(os.environ, {"JOBOS_HOME": "unused"}):
            self.assertLessEqual(settings, set(S.defaults()))
        for value in map(json.loads, blocks("json")):
            self.assertIn("capture", value)

    def test_its_entry_in_the_group_is_that_of_the_example(self):
        [printed] = blocks("toml")
        project = tomllib.loads((example.EXAMPLE / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertEqual(tomllib.loads(printed)["project"]["entry-points"],
                         {M.GROUP: project["project"]["entry-points"][M.GROUP]})

    def test_its_links_and_those_of_the_example_lead_to_what_is_there(self):
        for page in (DOCUMENT, example.EXAMPLE / "README.md"):
            links = re.findall(r"\]\(([^)\s]+)\)", page.read_text(encoding="utf-8"))
            self.assertTrue(links, page)
            for link in links:
                self.assertNotIn("://", link, "links within the repository are relative")
                path, _, anchor = link.partition("#")
                target = (page.parent / path).resolve() if path else page
                self.assertTrue(target.exists(), f"{link} in {page.name}")
                if anchor:
                    headings = [re.sub(r"[^\w\- ]", "", line.lstrip("# ")).lower().replace(" ", "-")
                                for line in target.read_text(encoding="utf-8").splitlines()
                                if line.startswith("#")]
                    self.assertIn(anchor, headings, f"{link} in {page.name}")


class Order(recording.Case):
    def test_a_pass_asks_in_the_order_that_is_written_down(self):
        """The numbered list names each method once, where a pass that starts both writers
        asks it first."""
        written = re.findall(r"^\d\. (.*?)(?=^\d\. |^$)", section("### When it asks") + "\n",
                             re.S | re.M)
        written = [name for item in written for name in re.findall(r"`(\w+)`", item)]
        self.launcher()
        made = self.new_ring()
        self.run_passes(made)
        asked = [line.split(" ")[0] for line in made.capture.asked]
        asked = asked[asked.index("signal"):asked.index("close")]
        self.assertEqual([name for name in written if name != "feeder_exit"],
                         list(dict.fromkeys(asked)))


@example.REAL
class Printed(recording.RealWriters):
    def test_the_module_with_a_feeder_records_as_it_is_printed(self):
        [module] = [block for block in blocks("python") if "class " in block]
        self.packages.add(entries={"gray": "stand_in_gray:Gray"},
                          modules={"stand_in_gray": module})
        Path(self.cfg["bound_path"]).touch()
        self.cfg.update(capture="gray", segment_seconds=2, ffmpeg=shutil.which("ffmpeg"))
        self.assertIsNone(S.cannot_start(self.cfg))
        # The feeder is a program of its own and imports the module as the recorder did.
        with mock.patch.dict(os.environ, {"PYTHONPATH": str(self.packages.root)}):
            self.record(self.new_ring(), lambda path: not ring.holds_nothing(path))
        pictures, sounds = self.files(ring.VIDEO), self.files(ring.AUDIO)
        self.assertEqual((len(pictures), len(sounds)), (2, 2))
        for path in pictures:
            self.assertEqual(example.said_by_ffprobe(
                path, "-select_streams", "v:0", "-show_entries",
                "stream=codec_name,width,height,pix_fmt"), ["h264,640,360,yuv420p"], path)
            # Bytes that were read in another form than the feeder writes them have a color.
            red, green, blue = subprocess.run(
                [self.cfg["ffmpeg"], "-v", "error", "-nostdin", "-i", path, "-frames:v", "1",
                 "-vf", "format=rgb24,scale=1:1:flags=area", "-f", "rawvideo", "-"],
                capture_output=True, check=True, timeout=60).stdout
            self.assertLess(max(red, green, blue) - min(red, green, blue), 8, "not gray")
        for path in sounds:
            self.assertEqual(example.said_by_ffprobe(path, "-show_entries", "stream=codec_name"),
                             ["opus", "opus"], path)


if __name__ == "__main__":
    unittest.main()
