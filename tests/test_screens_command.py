"""`jobos client screens`, and how the choice reaches a recorder that runs. The capture module of
this computer is replaced, so no screen of it is asked for."""

import contextlib
import io
import json
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from jobos import about, cli, files, setup
from jobos.client import cli as client_cli
from jobos.client import leave_out_cli, screens_cli
from jobos.client.recorder import AlreadyRunning, linux, modules, needs, screens, shared
from jobos.client.recorder import supervisor as S
from tests import care_client_support as support
from tests import test_client_describe as described
from tests import test_recorder_supervisor as recorders
from tests.test_screens_arrange import FULL_HD, ON_THE_RIGHT

BOTH = "Both of your screens are recorded, side by side in one picture.\n"
MAIN_ALONE = "Your main screen is recorded, and the other one is in no picture.\n"
TO_MAIN = "`jobos client screens main` records the main one alone.\n"
TO_ALL = "`jobos client screens all` records every one.\n"
STAYS = ("What was recorded of the other one before stays. `jobos client delete` deletes a stretch "
         "of\ntime.\n")


class Computer(support.Computer):
    def setUp(self):
        super().setUp()
        self.there, self.asked = [FULL_HD, ON_THE_RIGHT], []
        self.enterContext(mock.patch.object(S, "capture_module", lambda: SimpleNamespace(
            Capture=SimpleNamespace(every_screen=self.every_screen))))
        self.file = self.dirs.config / "recorder.json"

    def every_screen(self, cfg):
        self.asked.append(cfg)
        if isinstance(self.there, Exception):
            raise self.there
        return self.there

    def says(self, *words):
        code, out, err = self.command("screens", *words)
        self.assertEqual((code, err), (0, ""))
        return out

    def refuses(self, *words):
        code, out, err = self.command("screens", *words)
        self.assertEqual((code, out), (1, ""))
        return " ".join(err.split())


class TheCommand(Computer):
    def test_it_says_what_is_recorded_and_how_that_is_changed(self):
        self.assertEqual(self.says(), BOTH + TO_MAIN)
        self.assertFalse(self.file.exists(), "whoever asks has chosen nothing")
        files.write_json(self.file, {"screens": "main"})
        self.assertEqual(self.says(), MAIN_ALONE + TO_ALL)
        self.assertEqual(self.asked[-1]["screens"], "main", "the module gets the settings")

    def test_the_choice_is_kept_and_said(self):
        self.assertEqual(self.says("main"), MAIN_ALONE + STAYS + TO_ALL)
        self.assertEqual(files.read_json(self.file), {"screens": "main"})
        self.assertEqual(self.says("all"), BOTH + TO_MAIN)
        self.assertEqual(files.read_json(self.file), {"screens": "all"},
                         "whoever says `all` has been asked, and is not told of it any more")

    def test_with_one_screen_nothing_is_said_of_what_stays(self):
        self.there = [FULL_HD]
        self.assertEqual(self.says("main"), "Your screen is recorded. Where there is a second one, "
                                            "only the main one is recorded.\n" + TO_ALL)

    def test_whoever_had_it_so_already_is_not_told_that_it_is_new(self):
        files.write_json(self.file, {"screens": "main"})
        self.assertEqual(self.says("main"), MAIN_ALONE + TO_ALL)

    def test_the_other_settings_stay_as_the_person_wrote_them(self):
        self.file.write_bytes(b'\xef\xbb\xbf{"root": "/r\xc3\xa4um", "fps": 7, "a": [1]}')
        self.says("main")
        self.assertEqual(self.file.read_text("utf-8"), json.dumps(
            {"root": "/räum", "fps": 7, "a": [1], "screens": "main"}, indent=2,
            ensure_ascii=False) + "\n")

    def test_settings_that_cannot_be_read_are_not_written_over(self):
        for text in ('{"screens": ', "[1]"):
            self.file.write_text(text, "utf-8")
            for words in ((), ("main",)):
                self.assertIn(f"jobos: cannot read {self.file}: ", self.refuses(*words))
            self.assertEqual(self.file.read_text("utf-8"), text)

    def test_where_the_module_does_not_go_by_it_nothing_is_changed(self):
        self.there = screens.Unknown("Your desktop asks you which screen.")
        self.assertEqual(self.says(), "Your desktop asks you which screen.\n")
        self.assertEqual(self.refuses("main"), "jobos: Your desktop asks you which screen.")
        self.assertFalse(self.file.exists())

    def test_a_system_that_does_not_answer_keeps_nobody_from_choosing(self):
        """The command can be typed where the screens cannot be seen, as over ssh."""
        self.there = OSError("Windows names no screen that could be recorded")
        self.assertEqual(self.refuses(),
                         "jobos: Windows names no screen that could be recorded.")
        self.assertEqual(
            " ".join(self.says("main").split()),
            "The main screen is recorded, and no other one. JobOS cannot look at the screens now: "
            "Windows names no screen that could be recorded. " + TO_ALL.strip())
        self.assertEqual(files.read_json(self.file), {"screens": "main"})
        self.assertIn("Every screen is recorded.", self.says("all"))

    def test_another_word_is_no_choice(self):
        with contextlib.redirect_stderr(io.StringIO()) as err, \
                self.assertRaises(SystemExit) as ended:
            cli.main(["client", "screens", "second"])
        self.assertEqual(ended.exception.code, 2)
        self.assertIn("second", err.getvalue())
        self.assertFalse(self.file.exists())

    def test_a_module_of_a_package_can_answer_anything(self):
        files.write_json(self.file, {"capture": "pattern"})
        plain = SimpleNamespace(every_screen=shared.Capture.every_screen)
        with mock.patch.object(modules, "load", return_value=plain) as load:
            self.assertIn("does not tell the screens", self.says())
            load.return_value = SimpleNamespace(every_screen=lambda cfg: 1 / 0)
            self.assertIn("ZeroDivisionError", self.says())
            load.side_effect = modules.Unusable("The setting names no module")
            self.assertEqual(self.says(), "The setting names no module.\n")
        self.assertEqual(self.asked, [], "the module of this system is not meant")

    def test_a_recorder_without_a_module_records_what_its_settings_name(self):
        files.write_json(self.file, {"capture": "none", "display": ":7"})
        self.assertIn("X display that the settings name", self.says())


class TheStatus(Computer):
    """What `jobos client status` and the setup say of several screens."""

    RECORDS = "The recorder is recording the screen and the sound."

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(client_cli, "_starts_at_login", lambda: False))
        self.enterContext(mock.patch.object(leave_out_cli, "in_the_status", return_value=[]))
        # The programs of the computer on which the tests run are not asked for.
        self.enterContext(mock.patch.object(needs, "programs_gone", lambda *_: []))
        self.told = screens.told(self.there, "all")

    def status(self, gate="recording"):
        """The rows about the recorder."""
        files.write_json(self.root / "status.json", dict(
            described.status(gate, written=self.clock.now, **self.told), jobos=about.version()))
        code, out, err = self.command("status")
        self.assertEqual((code, err), (0, ""))
        rows = out.splitlines()
        return rows[1:next(at for at, row in enumerate(rows) if " in the ring at " in row)]

    def since(self, days):
        files.write_json(self.dirs.state / "several-screens.json",
                         {"at": self.clock.now - days * 86400})

    def test_for_a_week_it_says_how_the_second_screen_is_left_out(self):
        self.since(0)
        self.assertEqual(self.status(), [self.RECORDS, (BOTH + TO_MAIN).replace("\n", " ").strip()])
        self.since(6.9)
        self.assertEqual(self.status(), [self.RECORDS, (BOTH + TO_MAIN).replace("\n", " ").strip()])
        self.since(7)
        self.assertEqual(self.status(), [self.RECORDS, BOTH.strip()])

    def test_whoever_has_chosen_is_not_told_how(self):
        self.since(0)
        files.write_json(self.file, {"screens": "all"})
        self.assertEqual(self.status(), [self.RECORDS, BOTH.strip()])
        files.write_json(self.file, {"screens": "main"})
        self.told = screens.told(self.there, "main")
        self.assertEqual(self.status(), [self.RECORDS, MAIN_ALONE.strip()])

    def test_of_one_screen_and_of_no_recording_nothing_is_said(self):
        self.since(0)
        self.assertEqual(len(self.status("locked")), 1)
        self.told = screens.told([FULL_HD], "all")
        self.assertEqual(self.status(), [self.RECORDS])

    def test_what_is_damaged_keeps_nothing_from_being_said(self):
        (self.dirs.state / "several-screens.json").write_text('{"at": "soon"}', "utf-8")
        self.assertEqual(self.status(), [self.RECORDS, BOTH.strip()])
        self.since(0)
        self.file.write_text("[", "utf-8")
        self.assertEqual(screens_cli.in_the_status(
            self.dirs, described.status(**self.told), self.clock.now), [BOTH.strip()])
        for status in (None, {}, {"capture": None}, described.status(screens="two")):
            self.assertEqual(screens_cli.in_the_status(self.dirs, status, self.clock.now), [])

    def explained(self):
        said = []
        made = setup.Setup(SimpleNamespace(say=lambda text="": said.append(text),
                                           interactive=lambda: False), None)
        made.dirs = self.dirs
        with mock.patch.object(setup.leave_out, "asked", side_effect=ValueError):
            made.explain()
        return said[1:-3]

    def test_the_setup_says_it_before_anything_is_recorded(self):
        self.assertEqual(self.explained(), [(BOTH + TO_MAIN).replace("\n", " ").strip()])
        files.write_json(self.file, {"screens": "main"})
        self.assertEqual(self.explained(), [(MAIN_ALONE + TO_ALL).replace("\n", " ").strip()])
        self.there = [FULL_HD]
        self.assertEqual(self.explained(), [])
        for silent in (screens.Unknown("Nobody knows."), OSError("no answer")):
            self.there = silent
            self.assertEqual(self.explained(), [])
        self.there = [FULL_HD, ON_THE_RIGHT]
        self.file.write_text("[", "utf-8")
        self.assertEqual(self.explained(), [])


class OnLinux(unittest.TestCase):
    def test_on_wayland_the_person_has_chosen_the_screen(self):
        with mock.patch.object(linux, "local_session", lambda: ("2", "wayland", False)), \
                mock.patch.object(linux.front_gnome, "there", return_value=False), \
                self.assertRaises(screens.Unknown) as unknown:
            linux.Capture.every_screen({})
        self.assertIn("your desktop asks", str(unknown.exception))


class InTheRecorder(recorders.Case):
    """The settings file is read again with each pass, for this one setting."""

    def setUp(self):
        super().setUp()
        self.file = Path(self.tmp, "recorder.json")
        self.made = self.capturing_ring()
        self.made.settings = self.file

    def reads(self):
        self.made.see_to_the_screens()
        return screens.chosen(self.made.capture.cfg)

    def test_every_screen_is_recorded_until_the_file_says_otherwise(self):
        self.assertEqual((self.defaults()["screens"], self.reads()), ("all", "all"))
        for text, word in (('{"screens": "main"}', "main"), ('{"screens": "all"}', "all"),
                           ('{"screens": "mian"}', "main"), ('{"fps": 3}', "all")):
            self.file.write_text(text, "utf-8")
            self.assertEqual(self.reads(), word, text)
        self.assertNotEqual(self.made.cfg["fps"], 3, "no other setting changes while it runs")

    def test_a_file_that_cannot_be_read_changes_nothing(self):
        self.file.write_text('{"screens": "main"}', "utf-8")
        self.reads()
        for text in ('{"screens": ', "[]", ""):
            self.file.write_text(text, "utf-8")
            self.assertEqual(self.reads(), "main", text)
        with mock.patch.object(files, "read_json", side_effect=PermissionError(13, "in use")):
            self.assertEqual(self.reads(), "main")
        self.file.unlink()
        self.assertEqual(self.reads(), "all", "without the file nothing is set")

    def test_the_log_has_each_change_once(self):
        self.reads()
        self.file.write_text('{"screens": "main"}', "utf-8")
        self.reads(), self.reads()
        self.assertEqual(self.log_text().count("screens: main"), 1)
        self.assertNotIn("screens: all", self.log_text())

    def test_a_recorder_that_knows_no_file_goes_by_what_it_was_given(self):
        self.made.settings = None
        self.made.cfg["screens"] = "main"
        self.assertEqual(self.reads(), "main")

    def test_each_pass_reads_it_before_the_module_is_asked(self):
        self.file.write_text('{"screens": "main"}', "utf-8")
        found = []

        def signal(_desktop_signal):
            found.append(screens.chosen(self.made.cfg))
            self.made.stop_flag = True
            return ""
        with mock.patch.object(self.made.capture, "signal", signal), \
                mock.patch.object(S.signal, "signal"):
            self.made.run()
        self.assertEqual(found, ["main"])

    def rests(self, changes_at=None):
        """How many quarters of a second the recorder waits, where the file changes in one."""
        waits = []

        def sleep(_seconds):
            waits.append(1)
            if len(waits) == changes_at:
                self.file.write_text(json.dumps({"screens": "main", "n": self.id()}), "utf-8")

        with mock.patch.object(S, "time", SimpleNamespace(sleep=sleep, time=lambda: 0.0)):
            self.made.rest(S.PASS_SECONDS)
        return len(waits)

    def test_the_next_pass_comes_as_soon_as_the_file_has_changed(self):
        self.made.signal_text = "screen 1"
        self.reads()
        self.assertEqual(self.rests(), 20)
        self.assertEqual(self.rests(changes_at=3), 3)
        self.reads()
        self.assertEqual(self.rests(), 20, "the change is in force by now")
        self.made.signal_text = ""
        self.assertEqual(self.rests(changes_at=3), 20, "nothing is recorded")

    def test_the_first_recording_of_several_screens_is_noted_once(self):
        noted, both = Path(self.made.cfg["state_dir"], "several-screens.json"), [FULL_HD] * 2
        for at, report in enumerate((None, {}, screens.told([FULL_HD], "all"),
                                     screens.told(both, "main"))):
            self.made.note_the_screens(report)
            self.assertFalse(noted.exists(), at)
        with mock.patch.object(S, "now", return_value=1000.0):
            with mock.patch.object(files, "write_json", side_effect=OSError(28, "no room")):
                self.made.note_the_screens(screens.told(both, "all"))
            self.made.note_the_screens(screens.told(both, "all"))
        self.assertEqual(files.read_json(noted), {"at": 1000.0}, "tried again after a failure")
        self.made.several_noted = False
        self.made.note_the_screens(screens.told(both, "all"))
        self.assertEqual(files.read_json(noted), {"at": 1000.0}, "another run changes nothing")

    def test_each_status_goes_by_it(self):
        with mock.patch.object(self.made, "note_the_screens") as note:
            self.made.write_status(self.made.status([{}, {}]))
        note.assert_called_once_with(self.made.capture.reports and mock.ANY)

    def test_whoever_starts_the_recorder_tells_it_the_file(self):
        """Both programs that make a `Ring`: the recorder by itself and `jobos client run`."""
        given = []

        class Recorder:
            settings = None

            def __init__(self, cfg):
                pass

            def run(self):
                given.append(str(self.settings))
                raise AlreadyRunning

        elsewhere = Path(self.tmp, "other.json")
        elsewhere.write_text("{}", "utf-8")
        with mock.patch.dict(os.environ, {"JOBOS_HOME": self.home}), \
                mock.patch.object(S, "Ring", Recorder), \
                mock.patch.object(S, "cannot_start", return_value=None), \
                mock.patch.multiple(client_cli.run, upload_until=mock.DEFAULT), \
                mock.patch.object(client_cli.reader_run, "start"), \
                mock.patch.object(client_cli.newer, "start"), \
                mock.patch.object(client_cli.logging, "basicConfig"), \
                contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual([S.main([]), S.main(["--config", str(elsewhere)]),
                              client_cli._run(SimpleNamespace())], [1, 1, 1])
            usual = str(S.settings_path())
        self.assertEqual(given, [usual, str(elsewhere), usual])


if __name__ == "__main__":
    unittest.main()
