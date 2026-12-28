"""The workflow that runs the tests on GitHub (`.github/workflows/tests.yml`), held against
what the package and the install scripts say about Pythons, and against what the package
depends on.

The file is read as text: JobOS has no reader for YAML, and what is held here are two kinds
of line, the list of Pythons of a job's matrix and the commands that a job runs.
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


def commands(text: str | None = None) -> dict:
    """The commands that each job runs and that stand on one line, by the job's name, in the
    order of its steps."""
    if text is None:
        text = WORKFLOW.read_text(encoding="utf-8")
    found, job = {}, None
    for line in text.splitlines():
        named = re.fullmatch(r"  ([a-z][a-z0-9-]*):", line)
        if named:
            job = named[1]
        run = re.fullmatch(r"\s+(?:- )?run: ([^>|].*)", line)
        if run and job:
            found.setdefault(job, []).append(run[1])
    return found


class Reading(unittest.TestCase):
    def test_a_matrix_is_read_by_its_job(self):
        text = ('jobs:\n  one:\n    strategy:\n      matrix:\n        python: ["3.11", "3.13"]\n'
                '  two-more:\n    strategy:\n      matrix:\n        os: [a, b]\n'
                '        python: ["3.15"]\n')
        self.assertEqual(matrices(text), {"one": ["3.11", "3.13"], "two-more": ["3.15"]})

    def test_the_commands_are_read_by_their_job_and_in_their_order(self):
        text = ("jobs:\n  one:\n    steps:\n      - uses: some/action@v1\n      - run: >\n"
                "          a command\n          on two lines\n      - run: first\n"
                "      - if: runner.os == 'macOS'\n        run: second -v\n"
                "  two-more:\n    steps:\n      - shell: bash\n        run: third || true\n")
        self.assertEqual(commands(text), {"one": ["first", "second -v"],
                                          "two-more": ["third || true"]})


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


class Packages(unittest.TestCase):
    def test_each_job_installs_what_jobos_depends_on_before_it_runs_the_tests(self):
        # The tests run from the checkout, where nothing has brought what an install brings.
        with open(ROOT / "pyproject.toml", "rb") as file:
            depends = tomllib.load(file)["project"]["dependencies"]
        install = "python -m pip install " + " ".join(depends)
        self.assertEqual(sorted(commands()), ["linux", "macos-and-windows"])
        for job, run in commands().items():
            with self.subTest(job=job):
                tests = [at for at, command in enumerate(run) if "-m unittest" in command]
                self.assertEqual(len(tests), 1, run)
                self.assertIn(install, run[:tests[0]])


if __name__ == "__main__":
    unittest.main()
