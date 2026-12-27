"""The example of an engine for the words on a screen, `examples/jobos-text-engine-fixed`.

It is found through metadata that is written here from its own `pyproject.toml`, and is neither
built nor installed."""

import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from jobos.server import text_engines
from tests.test_text_engines_seam import ROOT, Packages, jpeg, settings

EXAMPLE = ROOT / "examples" / "jobos-text-engine-fixed"


class Example(unittest.TestCase):
    def setUp(self):
        self.project = tomllib.loads((EXAMPLE / "pyproject.toml").read_text(encoding="utf-8"))
        described = self.project["project"]
        self.entries = described["entry-points"][text_engines.GROUP]
        # Its module is imported from the repository, where a test leaves nothing behind.
        quiet = mock.patch.object(sys, "dont_write_bytecode", True)
        quiet.start()
        self.addCleanup(quiet.stop)
        self.packages = Packages(self)
        self.packages.add(described["name"], described["version"], entries=self.entries,
                          modules={})
        self.packages.on_path(EXAMPLE)
        self.packages.modules.update(value.partition(":")[0] for value in self.entries.values())
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def chosen(self):
        with self.assertNoLogs("jobos.server", "WARNING"):
            engine, sentence = text_engines.choose(settings("fixed-lines"))
        self.assertIsNone(sentence)
        return engine

    def test_it_registers_the_engine_fixed_lines_which_works(self):
        self.assertEqual([(entry.name, entry.source, entry.unused)
                          for entry in text_engines.registered()][2:],
                         [("fixed-lines", "jobos-text-engine-fixed 0.1", None)])
        engine = self.chosen()
        self.assertEqual((text_engines.named(engine), engine.model), ("fixed-lines", None))
        text_engines.prove(engine, self.tmp)
        self.assertEqual(list(self.tmp.iterdir()), [])

    def test_every_picture_has_the_lines_of_the_one_with_known_words(self):
        engine = self.chosen()
        large = engine.read(jpeg(self.tmp / "001.jpg", 1920, 1080))
        self.assertEqual([found["text"] for found in large],
                         ["market window", "yellow paper", "seven letters", "second answer"])
        self.assertEqual({word for found in large for word in found["text"].split()},
                         text_engines.KNOWN)
        # The boxes are those of that picture, so nothing of them is cut there.
        self.assertEqual(large, engine.read(jpeg(self.tmp / "002.jpg", 480, 160)))

    def test_its_module_is_the_one_file_that_its_pyproject_packs(self):
        module = self.entries["fixed-lines"].partition(":")[0]
        self.assertEqual(self.project["tool"]["setuptools"]["py-modules"], [module])
        self.assertEqual([path.name for path in EXAMPLE.glob("*.py")], [f"{module}.py"])
        self.assertEqual(self.project["project"]["dependencies"], [])

    def test_its_readme_says_how_it_is_installed_and_that_it_is_nothing_to_use(self):
        readme = (EXAMPLE / "README.md").read_text(encoding="utf-8")
        for said in ("uv tool install --with ./jobos/examples/jobos-text-engine-fixed ./jobos",
                     "python -m pip install ./jobos/examples/jobos-text-engine-fixed",
                     '{"screen_text": {"engine": "fixed-lines"}}'):
            self.assertIn(said, readme)
        flat = " ".join(readme.split())
        for said in ("makes it an example and nothing to use",
                     "uv keeps beside JobOS what this line names and removes the rest",
                     "needs a `--with` of its own", "`uv tool list --show-with`"):
            self.assertIn(said, flat)


if __name__ == "__main__":
    unittest.main()
