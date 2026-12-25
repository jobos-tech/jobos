"""The workflow that runs the tests on GitHub (`.github/workflows/tests.yml`), held against
what the package and the install scripts say about Pythons.

The file is read as text: JobOS has no reader for YAML, and what is held here is one kind
of line, the list of Pythons of a job's matrix.
"""

import re
import tomllib
import unittest
from pathlib import Path

from jobos.server import engines

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / ".github" / "workflows" / "tests.yml"


def matrices(text: str | None = None) -> dict:
    """The Pythons of each job's matrix, by the job's name, in the order the workflow lists
    them."""
    if text is None:
        text = WORKFLOW.read_text(encoding="utf-8")
    found, job = {}, None
    for line in text.splitlines():
        named = re.fullmatch(r"  ([a-z][a-z0-9-]*):", line)
        if named:
            job = named[1]
        listed = re.fullmatch(r"\s+python: \[(.*)\]", line)
        if listed and job:
            found[job] = re.findall(r'"([0-9.]+)"', listed[1])
    return found


def number(python: str) -> tuple:
    return tuple(int(part) for part in python.split("."))


class Reading(unittest.TestCase):
    def test_a_matrix_is_read_by_its_job(self):
        text = ('jobs:\n  one:\n    strategy:\n      matrix:\n        python: ["3.11", "3.13"]\n'
                '  two-more:\n    strategy:\n      matrix:\n        os: [a, b]\n'
                '        python: ["3.15"]\n')
        self.assertEqual(matrices(text), {"one": ["3.11", "3.13"], "two-more": ["3.15"]})


class Pythons(unittest.TestCase):
    def test_both_jobs_have_a_matrix_of_pythons(self):
        self.assertEqual(sorted(matrices()), ["linux", "macos-and-windows"])

    def test_every_system_runs_the_python_that_the_install_scripts_install(self):
        # A person who follows the README gets JobOS on this Python on each of the three
        # systems, so each of them runs the tests on it.
        for job, pythons in matrices().items():
            with self.subTest(job=job):
                self.assertIn(engines.PYTHON, pythons)

    def test_linux_runs_the_oldest_python_that_the_package_allows(self):
        with open(ROOT / "pyproject.toml", "rb") as file:
            allowed = tomllib.load(file)["project"]["requires-python"]
        self.assertEqual(allowed, ">=" + min(matrices()["linux"], key=number))

    def test_each_matrix_goes_from_older_to_newer_and_names_no_python_twice(self):
        for job, pythons in matrices().items():
            with self.subTest(job=job):
                self.assertEqual(pythons, sorted(set(pythons), key=number))


if __name__ == "__main__":
    unittest.main()
