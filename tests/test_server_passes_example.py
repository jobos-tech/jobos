"""The example of a pass, `examples/jobos-pass-minutes`, in a real server.

It is the example itself that runs here and no copy of it. It is found through metadata that
is written from its own `pyproject.toml`, and is neither built nor installed."""

import ast
import importlib
import json
import sys
import tomllib
import unittest
from datetime import datetime, timezone
from unittest import mock

from jobos import ring
from jobos.server import passes, run
from jobos.server.store import Store
from tests import test_server_passes_running as running

T0 = running.T0
DAY = 24 * 3600
EXAMPLE = running.ROOT / "examples" / "jobos-pass-minutes"
PROJECT = tomllib.loads((EXAMPLE / "pyproject.toml").read_text(encoding="utf-8"))
WHO = "The pass minutes of the package jobos-pass-minutes 0.1"


class Example(running.Served):
    def setUp(self):
        super().setUp()
        described = PROJECT["project"]
        # Its module is imported from the repository, where a test leaves nothing behind.
        quiet = mock.patch.object(sys, "dont_write_bytecode", True)
        quiet.start()
        self.addCleanup(quiet.stop)
        entries = described["entry-points"][passes.GROUP]
        self.packages.add(described["name"], described["version"], entries=entries, modules={})
        self.packages.on_path(EXAMPLE)
        self.packages.modules.update(value.partition(":")[0] for value in entries.values())
        self.directory = self.dirs.data / "passes" / "minutes"

    def read(self, name):
        """What the file `name` of the pass holds, None while it is not there."""
        try:
            return json.loads((self.directory / name).read_text(encoding="utf-8"))
        except (FileNotFoundError, IsADirectoryError, PermissionError):
            return None

    def counted(self):
        """The minutes in the file, by the job and the day."""
        return {(job, day): found["minutes"] for job, days in self.read("minutes.json").items()
                for day, found in days.items()}

    def count(self, **options):
        """Start a server that runs the example, which looks often enough for a test."""
        self.serve(passes={"minutes": {"every": 0.05} | options})

    def until_arrival(self, arrival):
        self.until(lambda: self.read("arrival.json") == arrival, f"the arrival {arrival}")


class Counting(Example):
    def test_it_keeps_the_minutes_of_picture_of_each_job_and_each_day(self):
        self.count()
        first = self.deliver("acme", T0, b"four minutes", ended=T0 + 240)
        self.deliver("acme", T0 + 300)      # without its end, from the start of a period
        self.deliver("globex", T0, ended=T0 + 90)
        self.deliver("acme", T0, track="a", ended=T0 + 300)
        self.deliver("acme", T0 + DAY, ended=T0 + DAY + 60)
        self.until_arrival(5)
        self.assertEqual(self.counted(), {("acme", "2026-03-14"): 9.0, ("acme", "2026-03-15"): 1.0,
                                          ("globex", "2026-03-14"): 1.5})
        # A recording that arrives again has another end, and replaces what it counted.
        self.deliver("acme", T0, b"five minutes", ended=T0 + 300)
        self.until_arrival(6)
        self.assertEqual(self.counted()["acme", "2026-03-14"], 10.0)
        [key] = [key for key in self.read("minutes.json")["acme"]["2026-03-14"]["recordings"]
                 if key.endswith("/" + first)]
        self.assertRegex(key, r"\Ac_[0-9a-f]+/")
        self.end()

    def test_a_recording_without_its_end_lasts_to_the_end_of_its_period(self):
        """Its file holds no more than that, so one that began two minutes into a period is
        three minutes long at most."""
        self.count()
        name = self.deliver("acme", T0 + 120)
        self.until_arrival(1)
        self.assertEqual(self.counted(), {("acme", "2026-03-14"): 3.0})
        [(key, seconds)] = self.read("minutes.json")["acme"]["2026-03-14"]["recordings"].items()
        self.assertEqual((key.partition("/")[2], seconds), (name, 180))
        self.end()

    def test_how_long_a_recording_is(self):
        """The period's length is that of the recorder, and a boundary begins a period."""
        length = importlib.import_module("jobos_pass_minutes").length
        for start, ended, seconds in ((T0, T0 + 240, 240), (T0 + 120, T0 + 130, 10),
                                      (T0, None, ring.PERIOD), (T0 + 1, None, 299),
                                      (T0 + 299, None, 1), (T0, T0, 0), (T0, T0 - 5, 0)):
            with self.subTest(start=start - T0, ended=ended and ended - T0):
                self.assertEqual(length({"start": start, "ended": ended}), seconds)

    def test_the_last_second_of_a_day_and_the_first_of_the_next_lie_in_two_days(self):
        midnight = T0 // DAY * DAY + DAY
        self.count()
        self.deliver("acme", midnight - 1, ended=midnight + 5)
        self.deliver("acme", midnight, ended=midnight + 30)
        self.until_arrival(2)
        self.assertEqual(self.counted(), {("acme", "2026-03-14"): 0.1,
                                          ("acme", "2026-03-15"): 0.5})
        self.end()

    def test_a_day_is_one_of_utc_whatever_the_servers_own_time_is(self):
        class Elsewhere(datetime):
            """The time of a computer that is a whole day ahead."""

            @classmethod
            def fromtimestamp(cls, seconds, tz=None):
                return super().fromtimestamp(seconds if tz else seconds + DAY, timezone.utc)

        example = importlib.import_module("jobos_pass_minutes")
        recording = {"track": "v", "start": T0, "ended": T0 + 60, "job": "acme", "arrival": 1,
                     "client": "c_0123456789ab", "name": "v-20260314T101500.mkv"}
        self.directory = self.home
        with mock.patch.object(example, "datetime", Elsewhere):
            example.Minutes(mock.Mock(options={}, directory=self.home)).count([recording])
        self.assertEqual(self.counted(), {("acme", "2026-03-14"): 1.0})

    def test_the_minutes_are_summed_over_the_computers_of_a_job(self):
        store = Store(run.store_path(self.dirs))
        _, self.tokens["the second"] = store.pair(store.invite("acme"), "tower", "windows")
        store.close()
        self.count()
        for computer in ("acme", "the second"):
            self.deliver(computer, T0, ended=T0 + 60)
        self.until_arrival(2)
        self.assertEqual(self.counted(), {("acme", "2026-03-14"): 2.0})
        self.end()

    def test_a_server_that_is_started_again_goes_on_from_the_two_files(self):
        """The first recording is not asked for again, and what was counted is kept: here an
        entry that no recording would have made."""
        self.count()
        self.deliver("acme", T0, ended=T0 + 60)
        self.until_arrival(1)
        self.end()
        (self.directory / "minutes.json").write_text(json.dumps({"acme": {"2026-03-14": {
            "minutes": 3.0, "recordings": {"earlier": 180}}}}), encoding="utf-8")
        self.count()
        self.deliver("acme", T0 + 300, ended=T0 + 360)
        self.until_arrival(2)
        self.assertEqual(self.counted(), {("acme", "2026-03-14"): 4.0})
        self.end()

    def test_a_pass_that_ends_between_its_two_files_counts_nothing_twice(self):
        """The arrival cannot be replaced where a directory has its name. So the count is
        there, and what it counted is given to the next run once more."""
        noted = self.directory / "arrival.json"
        with mock.patch.object(passes, "PAUSE", 0.05), \
                self.assertLogs("jobos.server", "WARNING") as logged:
            self.count()
            self.deliver("acme", T0, ended=T0 + 60)
            self.until_arrival(1)
            noted.unlink()
            noted.mkdir()
            self.deliver("acme", T0 + 300, ended=T0 + 360)
            self.until(lambda: logged.records, "the arrival not to be replaced")
            self.assertEqual(self.counted(), {("acme", "2026-03-14"): 2.0},
                             "the count is replaced before the arrival")
            noted.rmdir()
            self.until_arrival(2)
            self.end()
        self.assertTrue(logged.records[0].getMessage().startswith(f"{WHO} failed. "))
        self.assertEqual(self.counted(), {("acme", "2026-03-14"): 2.0})
        self.assertEqual(sorted(path.name for path in self.directory.iterdir()),
                         ["arrival.json", "minutes.json"])

    def test_how_often_it_looks_is_a_number_of_seconds_above_0(self):
        for every, said in ((0, "ValueError: the option `every` is a number of seconds above 0."),
                            (-5, "ValueError: the option `every` is a number of seconds above 0."),
                            ("often", "ValueError: could not convert string to float: 'often'.")):
            with self.subTest(every=every), self.assertLogs("jobos.server", "WARNING") as logged:
                self.count(every=every)
                self.until(lambda: logged.records and not self.running(), "the pass to be refused")
                self.assertEqual(self.ask("GET", "/v1/health")[0], 200)
                self.end()
            self.assertEqual([record.getMessage() for record in logged.records],
                             [f"{WHO} could not be made: {said}"])

    def test_without_the_option_it_looks_once_a_minute(self):
        example = importlib.import_module("jobos_pass_minutes")
        context = mock.Mock(options={}, directory=self.home)
        self.assertEqual(example.Minutes(context).every, 60.0)


class Form(unittest.TestCase):
    """What a reader copies."""

    def test_it_is_one_module_that_imports_nothing_of_jobos(self):
        [path] = EXAMPLE.glob("*.py")
        self.assertEqual(PROJECT["tool"]["setuptools"]["py-modules"], [path.stem])
        self.assertEqual(PROJECT["project"]["entry-points"],
                         {passes.GROUP: {"minutes": f"{path.stem}:Minutes"}})
        self.assertEqual(PROJECT["project"]["dependencies"], [])
        imported = set()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                imported.update(name.name.partition(".")[0] for name in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported.add((node.module or "").partition(".")[0])
        self.assertLessEqual(imported, set(sys.stdlib_module_names))

    def test_its_readme_shows_the_whole_way(self):
        readme = (EXAMPLE / "README.md").read_text(encoding="utf-8")
        places = [readme.find(said) for said in (
            "uv tool install --with ./jobos/examples/jobos-pass-minutes ./jobos",
            "pip install ./jobos/examples/jobos-pass-minutes",
            '{"passes": {"minutes": {}}}', "jobos server passes", "passes/minutes/minutes.json")]
        self.assertNotIn(-1, places)
        self.assertEqual(places, sorted(places), "in the order in which a person does it")


if __name__ == "__main__":
    unittest.main()
