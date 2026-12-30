"""The workflow that runs the tests on GitHub (`.github/workflows/tests.yml`), held against
what the package and the install scripts say about Pythons, and against what the package
depends on.

The file is read as text: JobOS has no reader for YAML, and what is held here are four kinds of
line, the Pythons and the parts of a job's matrix, the system that the macOS jobs run on and the
commands that a job runs, and of one job what it gives its command. The step that installs packages
on Linux is run, with stand-ins for the programs that it starts.
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from jobos.server import engines
from tests import parts
from tests.documents import read

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / ".github" / "workflows" / "tests.yml"


def matrices(text: str | None = None, of: str = "python") -> dict:
    """The Pythons of each job's matrix, or its parts, by the job's name, in the order the
    workflow lists them."""
    if text is None:
        text = WORKFLOW.read_text(encoding="utf-8")
    found, job = {}, None
    for line in text.splitlines():
        named = re.fullmatch(r"  ([a-z][a-z0-9-]*):", line)
        if named:
            job = named[1]
        listed = re.fullmatch(rf"\s+{of}: \[(.*)\]", line)
        if listed and job:
            found[job] = re.findall(r"[0-9.]+", listed[1])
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
                '        part: [1, 2]\n  two-more:\n    strategy:\n      matrix:\n'
                '        os: [a, b]\n        python: ["3.15"]\n')
        self.assertEqual(matrices(text), {"one": ["3.11", "3.13"], "two-more": ["3.15"]})
        self.assertEqual(matrices(text, "part"), {"one": ["1", "2"]})

    def test_the_commands_are_read_by_their_job_and_in_their_order(self):
        text = ("jobs:\n  one:\n    steps:\n      - uses: some/action@v1\n      - run: >\n"
                "          a command\n          on two lines\n      - run: first\n"
                "      - if: runner.os == 'macOS'\n        run: second -v\n"
                "  two-more:\n    steps:\n      - shell: bash\n        run: third || true\n")
        self.assertEqual(commands(text), {"one": ["first", "second -v"],
                                          "two-more": ["third || true"]})


class Pythons(unittest.TestCase):
    def test_each_system_has_a_matrix_of_pythons(self):
        self.assertEqual(sorted(matrices()), ["linux", "macos", "windows"])

    def test_every_system_runs_the_python_that_the_install_scripts_install(self):
        # A person who follows the guide gets JobOS on this Python on each of the three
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


class Systems(unittest.TestCase):
    def test_macos_runs_the_newest_version_and_the_oldest_that_the_guide_allows(self):
        allowed = re.search(r"^\| macOS (\d+) or later \|", read("docs/install.md"),
                            re.MULTILINE)
        self.assertIsNotNone(allowed, "the guide's table of systems")
        chosen = re.search(r"^    runs-on: (.*macos.*)$", WORKFLOW.read_text(encoding="utf-8"),
                           re.MULTILINE)
        self.assertEqual(chosen[1], f"${{{{ matrix.python == '{engines.PYTHON}' && "
                                    f"'macos-latest' || 'macos-{allowed[1]}' }}}}")


class Parts(unittest.TestCase):
    """A job runs one part of the test modules. A part that no job runs would be missed by nobody,
    because the other jobs pass."""

    def test_every_part_of_a_system_has_its_job(self):
        numbers = matrices(of="part")
        self.assertEqual(sorted(numbers), ["linux", "macos", "windows"])
        for job in numbers:
            with self.subTest(job=job):
                runs = commands()[job]
                tests = [run for run in runs if "-m unittest" in run]
                self.assertEqual(len(tests), 1, runs)
                asked = re.fullmatch(r"python -B -m unittest -v \$\(python -B tests/parts\.py "
                                     r"\$\{\{ matrix\.part \}\} (\d+)\)", tests[0])
                self.assertIsNotNone(asked, tests[0])
                self.assertEqual(numbers[job],
                                 [str(part) for part in range(1, int(asked[1]) + 1)])

    def test_the_parts_have_every_test_module_once_and_take_as_long_each(self):
        # What unittest finds by itself from the root: a file named `test*.py`, wherever it is.
        every = []
        for place, below, files in os.walk(ROOT):
            below[:] = [name for name in below if not name.startswith(".")]
            every += [Path(place, name).relative_to(ROOT).as_posix() for name in files
                      if name.startswith("test") and name.endswith(".py")]
        for count in (1, *{len(numbers) for numbers in matrices(of="part").values()}):
            with self.subTest(parts=count):
                dealt = [parts.modules(part, count) for part in range(1, count + 1)]
                self.assertEqual(sorted(sum(dealt, [])), sorted(every))
                self.assertEqual(dealt, [sorted(part) for part in dealt])
                takes = [sum(parts.SECONDS.get(Path(name).stem, parts.OTHERS) for name in part)
                         for part in dealt]
                # The modules of the last seconds, which are many, level what the long ones leave.
                self.assertLessEqual(max(takes) - min(takes), parts.OTHERS)

    def test_the_longest_module_is_dealt_first_and_each_into_the_part_that_has_the_least(self):
        seconds = {"test_b": 50, "test_a": 50, "test_c": 40, "test_d": 20}
        names = [f"{name}.py" for name in ("test_e", *seconds, "test_f")]
        with tempfile.TemporaryDirectory() as directory, \
                mock.patch.object(parts, "SECONDS", seconds), \
                mock.patch.object(parts, "__file__", str(Path(directory, "parts.py"))):
            for name in (*names, "support.py"):
                Path(directory, name).touch()
            self.assertEqual([[Path(name).stem for name in parts.modules(part, 3)]
                              for part in (1, 2, 3)],
                             [["test_a", "test_e"], ["test_b", "test_f"], ["test_c", "test_d"]])

    def test_the_table_names_modules_of_the_tree_that_take_long(self):
        """A name that no module has any more would deal out seconds that nothing takes."""
        there = {path.stem for path in (ROOT / "tests").glob("test*.py")}
        self.assertEqual(sorted(parts.SECONDS.keys() - there), [])
        self.assertGreaterEqual(min(parts.SECONDS.values()), 15)

    def test_a_part_that_there_is_not_is_refused(self):
        for part, count in ((0, 3), (4, 3)):
            with self.subTest(part=part), self.assertRaises(ValueError):
                parts.modules(part, count)

    def test_the_program_prints_a_module_on_each_line(self):
        done = subprocess.run([sys.executable, "-B", str(ROOT / "tests" / "parts.py"), "2", "3"],
                              cwd=ROOT, capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertEqual(done.stdout.splitlines(), parts.modules(2, 3))


class States(unittest.TestCase):
    """The parts take some of the states of a computer in which `jobos uninstall` is tried."""

    def test_one_job_takes_all_of_them(self):
        job = re.search(r"(?ms)^  states:\n(.*?)(?=^  \S|\Z)", WORKFLOW.read_text(encoding="utf-8"))
        self.assertIsNotNone(job, "the workflow has no job `states`")
        self.assertIn(f'python-version: "{engines.PYTHON}"\n', job[1])
        module = "test_care_uninstall_states"
        self.assertTrue((ROOT / "tests" / f"{module}.py").is_file())
        self.assertIn(f"      - run: python -B -m unittest -v tests.{module}\n        env:\n"
                      "          JOBOS_TEST_STATES: all\n", job[1])


class Packages(unittest.TestCase):
    def test_each_job_installs_what_jobos_depends_on_before_it_runs_the_tests(self):
        # The tests run from the checkout, where nothing has brought what an install brings.
        with open(ROOT / "pyproject.toml", "rb") as file:
            depends = tomllib.load(file)["project"]["dependencies"]
        install = "python -m pip install " + " ".join(depends)
        self.assertEqual(sorted(commands()), ["linux", "macos", "states", "windows"])
        for job, run in commands().items():
            with self.subTest(job=job):
                tests = [at for at, command in enumerate(run) if "-m unittest" in command]
                self.assertEqual(len(tests), 1, run)
                self.assertIn(install, run[:tests[0]])


@unittest.skipUnless(os.name == "posix" and shutil.which("bash"), "needs the shell of the runner")
class SystemPackages(unittest.TestCase):
    """The step that installs packages on Linux. Its package server can be too slow to wait for."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.notes = self.tmp / "notes"
        [self.step] = [textwrap.dedent(block) for block in re.findall(
            r"^      - run: \|\n((?: {10}.*\n)+)", WORKFLOW.read_text(encoding="utf-8"), re.M)
            if "apt-get" in block]
        self.stand_in("sudo", 'exec "$@"')
        # A runner of another kind has no such list: the tries go on without it.
        self.stand_in("sed", 'echo "sed $*" >> "$NOTES"\nexit 2')

    def stand_in(self, name, lines):
        path = self.tmp / name
        path.write_text(f"#!/bin/sh\n{lines}\n", encoding="utf-8")
        path.chmod(0o755)

    def run_step(self, step):
        """Run the step as the runner does. Returns its status and what the stand-ins noted."""
        self.notes.unlink(missing_ok=True)
        done = subprocess.run(["bash", "-e", "-c", step], stdin=subprocess.DEVNULL, timeout=60,
                              capture_output=True, env={"NOTES": str(self.notes),
                                                        "PATH": f"{self.tmp}:{os.environ['PATH']}"})
        return done.returncode, self.notes.read_text(encoding="utf-8").splitlines()

    def test_it_has_three_tries_and_goes_past_the_slow_mirror_after_the_first(self):
        self.stand_in("timeout", 'echo "limit $1 $2 $3" >> "$NOTES"\nshift 3\nexec "$@"')
        limit, update = "limit -k 10 240", "apt-get update -q"
        past = "sed -i /azure/d /etc/apt/apt-mirrors.txt"
        for fails, status, tries in ((0, 0, [True]), (1, 0, [False, True]),
                                     (2, 0, [False, False, True]), (9, 1, [False, False, False])):
            with self.subTest(fails=fails):
                self.stand_in("apt-get", 'echo "apt-get $*" >> "$NOTES"\n'
                                         f'[ "$(grep -c ^apt-get "$NOTES")" -gt {fails} ]')
                code, noted = self.run_step(self.step)
                installs = [line for line in noted if line.startswith("apt-get install -y -q ")]
                self.assertEqual((code, [line for line in noted if line not in installs]),
                                 (status, [limit, update, past, *[limit, update] * (len(tries) - 1)]
                                  if len(tries) > 1 else [limit, update]))
                self.assertEqual(len(installs), sum(tries))
                for line in installs:
                    self.assertIn(" --no-install-recommends ffmpeg gstreamer1.0-tools ", line)

    @unittest.skipUnless(shutil.which("timeout"), "needs the program that ends another in time")
    def test_a_try_that_hangs_is_ended_and_the_next_one_goes_on(self):
        self.stand_in("apt-get", 'echo "apt-get $1" >> "$NOTES"\n'
                                 '[ "$(grep -c ^apt-get "$NOTES")" -gt 1 ] || exec sleep 50')
        # The first try has to have begun when its time is over, also where a program that was
        # written a moment ago takes some tenths of a second to start.
        self.assertEqual(self.run_step(self.step.replace(" 240 ", " 3 ")),
                         (0, ["apt-get update", "sed -i /azure/d /etc/apt/apt-mirrors.txt",
                              "apt-get update", "apt-get install"]))


if __name__ == "__main__":
    unittest.main()
