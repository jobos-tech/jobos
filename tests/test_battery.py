"""How the server learns that its computer is at the end of its battery (`jobos.server.battery`):
what each system answers, which of it counts, and how often it is asked."""

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos.server import battery

MINUTE = 60


class OnLinux(unittest.TestCase):
    """The files of the kernel, in a directory of the test's own."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.supplies = Path(tmp.name) / "power_supply"
        patch = mock.patch.object(battery, "SUPPLIES", self.supplies)
        patch.start()
        self.addCleanup(patch.stop)

    def has(self, name, **said):
        """A supply with these files, each with the line feed that the kernel ends it with."""
        directory = self.supplies / name
        directory.mkdir(parents=True, exist_ok=True)
        for file, text in said.items():
            (directory / file).write_text(f"{text}\n", encoding="utf-8")

    def battery(self, name="BAT0", capacity=22, status="Discharging", **more):
        self.has(name, type="Battery", status=status, capacity=capacity, **more)

    def left(self):
        return battery.left("linux")

    def test_a_laptop_without_its_cable_runs_on_what_its_battery_has(self):
        self.has("AC", type="Mains", online=0)
        self.has("ucsi-source-psy-USBC000", type="USB", online=0)
        self.battery(present=1)
        self.assertEqual(self.left(), 22)

    def test_a_cable_counts_whatever_the_battery_says(self):
        """A charger that gives less than the computer takes leaves the battery emptying."""
        for name, kind, online in (("AC", "Mains", 1), ("usb", "USB", 1), ("usb", "USB", 2)):
            with self.subTest(kind=kind, online=online):
                self.battery()
                self.assertEqual(self.left(), 22)
                self.has(name, type=kind, online=online)
                self.assertIsNone(self.left())
                self.has(name, type=kind, online=0)

    def test_a_battery_that_does_not_empty_is_none_to_spare(self):
        for status in ("Charging", "Full", "Not charging", "Unknown", ""):
            with self.subTest(status=status):
                self.battery(status=status)
                self.assertIsNone(self.left())

    def test_a_computer_without_a_battery(self):
        self.assertIsNone(self.left(), "a system without the directory")
        self.supplies.mkdir()
        self.assertIsNone(self.left())
        self.has("AC", type="Mains", online=0)
        self.assertIsNone(self.left())

    def test_the_battery_of_a_mouse_is_not_the_computers(self):
        self.battery("hidpp_battery_0", capacity=5, scope="Device")
        self.assertIsNone(self.left())
        self.battery("BAT0", capacity=80, scope="System")
        self.assertEqual(self.left(), 80)

    def test_an_empty_bay_is_no_battery(self):
        self.battery("BAT0", capacity=60, present=1)
        self.battery("BAT1", capacity=0, present=0)
        self.assertEqual(self.left(), 60)

    def test_two_batteries_count_by_what_each_holds(self):
        """One of the two empties first, and the other one waits meanwhile."""
        for file in ("energy_full", "charge_full"):
            for empties, waits in (("Discharging", "Unknown"), ("Unknown", "Discharging")):
                with self.subTest(file=file, first=empties):
                    self.battery("BAT0", capacity=90, status=empties, **{file: 24_000_000})
                    self.battery("BAT1", capacity=5, status=waits, **{file: 72_000_000})
                    self.assertEqual(self.left(), 26)
            for name in ("BAT0", "BAT1"):
                (self.supplies / name / file).unlink()
        self.assertEqual(self.left(), 47, "as large as each other, where nobody says it")

    def test_a_battery_that_is_said_to_hold_nothing_when_it_is_full_counts_for_nothing(self):
        """Alone it is an answer that nobody understands. Beside a good one that one counts."""
        for file in ("energy_full", "charge_full"):
            with self.subTest(file=file):
                shutil.rmtree(self.supplies, ignore_errors=True)
                self.battery("BAT0", capacity=90, **{file: 0})
                self.assertIsNone(self.left())
                self.battery("BAT1", capacity=22, **{file: 48_000_000})
                self.assertEqual(self.left(), 22)
                self.battery("BAT1", **{file: 0})
                self.assertIsNone(self.left())

    def test_an_answer_that_nobody_understands_is_a_cable(self):
        for capacity in ("", "many", "2.5"):
            with self.subTest(capacity=capacity):
                self.battery(capacity=capacity)
                self.assertIsNone(self.left())
        (self.supplies / "BAT0" / "capacity").unlink()
        self.assertIsNone(self.left())

    def test_a_battery_that_the_kernel_cannot_ask_is_one_too(self):
        self.battery()
        real = Path.read_text

        def read_text(path, *given, **named):
            if path.name == "status":
                raise OSError(19, "No such device")
            return real(path, *given, **named)

        with mock.patch.object(Path, "read_text", read_text):
            self.assertIsNone(self.left())


class OnWindows(unittest.TestCase):
    def test_what_the_system_says_and_what_counts(self):
        """The line, 0 without the cable, the bits of the battery, of which 128 stands for none, and
        the percent. 255 stands for each that is not known."""
        for said, left in (((0, 0, 22), 22), ((0, 4, 3), 3), ((0, 1, 100), 100), ((0, 0, 0), 0),
                           ((1, 0, 22), None), ((1, 8, 22), None), ((255, 0, 22), None),
                           ((0, 128, 22), None), ((1, 128, 255), None), ((0, 0, 255), None),
                           ((255, 255, 255), None), (None, None)):
            with self.subTest(said=said), \
                    mock.patch.object(battery, "_windows_says", return_value=said):
                self.assertEqual(battery.left("win32"), left)

    @unittest.skipUnless(sys.platform == "win32", "asks Windows")
    def test_the_call_itself(self):
        said = battery._windows_says()
        self.assertEqual(len(said), 3)
        self.assertTrue(all(0 <= one <= 255 for one in said), said)
        self.assertIn(battery.left(), (None, *range(101)))


class OnAMac(unittest.TestCase):
    ON_BATTERY = ("Now drawing from 'Battery Power'\n"
                  " -InternalBattery-0 (id=1234567)\t22%; discharging; 1:07 remaining present: "
                  "true\n")

    def left(self, answer=None, **more):
        done = subprocess.CompletedProcess([], 0, stdout=answer)
        with mock.patch.object(battery.subprocess, "run", return_value=done, **more) as run:
            left = battery.left("darwin")
        self.assertEqual(run.call_args.args[0], ["/usr/bin/pmset", "-g", "batt"])
        return left

    def test_what_the_program_prints(self):
        self.assertEqual(self.left(self.ON_BATTERY), 22)
        self.assertEqual(self.left(self.ON_BATTERY.replace("22%", "100%")), 100)

    def test_a_mac_on_its_cable_or_without_a_battery(self):
        for answer in (self.ON_BATTERY.replace("'Battery Power'", "'AC Power'"),
                       "Now drawing from 'AC Power'\n", "Now drawing from 'Battery Power'\n",
                       "No batteries\n", ""):
            with self.subTest(answer=answer):
                self.assertIsNone(self.left(answer))

    def test_a_program_that_fails_or_does_not_end(self):
        for error in (FileNotFoundError(2, "No such file or directory"),
                      subprocess.TimeoutExpired("pmset", 5)):
            with self.subTest(error=error):
                self.assertIsNone(self.left(side_effect=error))

    @unittest.skipUnless(sys.platform == "darwin", "asks macOS")
    def test_the_call_itself(self):
        self.assertIn(battery.left(), (None, *range(101)))


class OnAnotherSystem(unittest.TestCase):
    def test_nobody_asks(self):
        self.assertIsNone(battery.left("freebsd15"))


class Asked(unittest.TestCase):
    """The one answer that the passes of a server share."""

    def setUp(self):
        self.now, self.has, self.asked = 1000.0, None, 0
        self.battery = battery.Battery(self.left, lambda: self.now)

    def left(self):
        self.asked += 1
        return self.has

    def low(self, has):
        """Whether the battery is low once it has that many percent, None for the cable."""
        self.has = has
        self.now += MINUTE
        return self.battery.is_low()

    def test_it_is_low_below_thirty_until_it_is_above_or_the_cable_is_there(self):
        for has, low in ((100, False), (31, False), (30, False), (29, True), (30, True),
                         (31, False), (30, False), (29, True), (3, True), (None, False),
                         (30, False), (29, True), (None, False)):
            with self.subTest(has=has):
                self.assertEqual(self.low(has), low)

    def test_the_system_is_asked_once_a_minute_at_the_most(self):
        self.has = 20
        self.assertTrue(self.battery.is_low())
        self.has = None
        self.now += MINUTE - 0.125
        self.assertTrue(self.battery.is_low())
        self.assertEqual(self.asked, 1)
        self.now += 0.125
        self.assertFalse(self.battery.is_low())
        self.assertEqual(self.asked, 2)


if __name__ == "__main__":
    unittest.main()
