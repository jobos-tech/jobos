"""A pause that ends by itself: `jobos client pause --for 30m`.

The flag of such a pause says when it ends and when it began. The recorder lets go of it, and to
everybody else a pause whose time is over is none, because no recorder need be there that would
remove its flag. It is the person's own pause in everything else.

No recorder is started here. The recorder's passes are its own, with pretended programs and with
what macOS and a Wayland desktop would answer.
"""

import os
import shutil
import signal
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from jobos import about, files, paths, setup
from jobos.client import cli as client_cli
from jobos.client import deletions, describe, pairing
from jobos.client import run as client_run
from jobos.client.recorder import linux, macos, needs
from jobos.client.recorder import supervisor as S
from tests import care_client_support as support
from tests import test_client_describe as described
from tests import test_reader_run_cli as reader_command
from tests import test_reader_run_worker as reader
from tests import test_recorder_change_of_files as recorder
from tests import test_recorder_wayland as on_wayland
from tests import test_repairs5_leave as leave
from tests import test_setup as at_setup

NOW, DELETION = support.NOW, recorder.DELETION
ALLOWS = "`jobos client resume` allows it again"
RECORDS_AGAIN = ("recording", ["idle", "idle"], None)
"""What stands after the pass that has started the writers again (`recorder.InTheLoop.stands`), but
for the programs. A writer counts as idle until its file is seen to grow."""
RESUME = ("The recorder runs and has not taken up the end of the pause yet. That takes it a few "
          "seconds.")


def text(until, since):
    return f"until {until} since {since}"


class TheFlag(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dirs = paths.Dirs(*[Path(tmp.name)] * 3)
        self.flag = pairing.paused_flag(self.dirs)
        self.clock = support.Clock()
        self.enterContext(mock.patch.object(pairing, "time", self.clock))

    def says(self):
        return self.flag.read_text("utf-8") if self.flag.exists() else None

    def test_it_says_when_the_pause_ends_and_when_it_began(self):
        """In whole seconds. The end is rounded up, so that no pause is shorter than asked for."""
        self.clock.now = NOW + 0.7
        pairing.pause(self.flag, NOW + 600.2)
        self.assertEqual(self.says(), text(NOW + 601, NOW))
        self.assertEqual(pairing.paused_until(self.flag), NOW + 601)

    def test_every_other_pause_has_no_end(self):
        self.assertIsNone(pairing.paused_until(self.flag), "there is none")
        for words in ("", DELETION, "until", f"until {NOW + 9}", f"until {NOW + 9} since",
                      f"until {NOW + 9} since noon", text(NOW + 9, NOW) + "\n"):
            with self.subTest(words):
                self.flag.write_text(words, "utf-8")
                self.assertIsNone(pairing.paused_until(self.flag))
                self.assertFalse(pairing.let_go(self.flag, NOW + 10 ** 6))
                self.assertEqual(self.says(), words)

    def test_it_is_the_persons_own(self):
        for whose, persons in (("", True), (text(NOW + 9, NOW), True), (None, False),
                               (DELETION, False), ("something else", False)):
            with self.subTest(whose):
                self.assertIs(pairing.persons(whose), persons)

    def test_the_newest_word_of_the_person_counts(self):
        pairing.pause(self.flag, NOW + 600)
        pairing.pause(self.flag)
        self.assertEqual(self.says(), "", "it lasts until the person resumes")
        pairing.pause(self.flag, NOW + 60)
        self.assertEqual(self.says(), text(NOW + 60, NOW))

    def test_once_its_time_is_over_it_is_none(self):
        """Also while its flag is still there."""
        pairing.pause(self.flag, NOW + 600)
        for later, paused in ((0, True), (599.9, True), (600, False), (10 ** 6, False)):
            with self.subTest(later):
                self.clock.now = NOW + later
                self.assertIs(pairing.is_paused(self.dirs), paused)
                self.assertEqual(pairing.whose_pause(self.dirs),
                                 text(NOW + 600, NOW) if paused else None)
                self.assertEqual(pairing.paused_until(self.flag), NOW + 600 if paused else None)
        self.assertTrue(self.flag.exists())

    def test_whether_it_is_paused_goes_by_the_flag(self):
        self.assertFalse(pairing.is_paused(self.dirs))
        for make in (lambda: pairing.pause(self.flag),
                     lambda: pairing.pause_for(self.dirs, DELETION)):
            make()
            self.assertTrue(pairing.is_paused(self.dirs))
            files.remove(self.flag)

    def test_a_flag_that_cannot_be_read_is_a_pause(self):
        """Nobody can tell then whether its time is over."""
        for make, paused in ((lambda: pairing.pause(self.flag, NOW + 600), True),
                             (lambda: files.remove(self.flag), False)):
            make()
            with mock.patch.object(files, "patiently", side_effect=PermissionError(13, "in use")):
                self.assertIs(pairing.is_paused(self.dirs), paused)

    # The recorder lets go of it

    def test_it_is_let_go_of_once_its_time_is_over(self):
        pairing.pause(self.flag, NOW + 600)
        for later, gone in ((0, False), (599.9, False), (600, True), (601, False)):
            with self.subTest(later):
                self.assertIs(pairing.let_go(self.flag, NOW + later), gone)
                self.assertEqual(self.flag.exists(), later < 600)
        self.assertEqual(os.listdir(self.dirs.state), [])

    def test_the_flag_of_a_pause_that_goes_on_is_not_written_again(self):
        """The recorder has closed its files for a pause once its status is newer than the flag
        (`run.closed_for_a_pause`), so the flag keeps its time."""
        for until in (None, NOW + 600):
            with self.subTest(until):
                pairing.pause(self.flag, until)
                os.utime(self.flag, (NOW - 50, NOW - 50))
                self.assertFalse(pairing.let_go(self.flag, NOW + 10))
                self.assertEqual(self.flag.stat().st_mtime, NOW - 50)

    def test_a_clock_that_is_set_back_to_before_its_beginning_begins_it_anew(self):
        """By the new clock and for the same time, so that it is not shorter than asked for. A step
        of up to a minute is a clock that was corrected, and lengthens it by as much alone."""
        for back, until in ((1, NOW + 600), (60, NOW + 600), (61, NOW + 539), (86400, NOW - 85800)):
            with self.subTest(back):
                self.clock.now = NOW
                pairing.pause(self.flag, NOW + 600)
                self.clock.now = NOW - back
                self.assertEqual(pairing.paused_until(self.flag), until, "before the next pass")
                self.assertFalse(pairing.let_go(self.flag, NOW - back))
                since = NOW if until == NOW + 600 else NOW - back
                self.assertEqual(self.says(), text(until, since))
                self.assertEqual(os.listdir(self.dirs.state), ["paused"])
                self.assertFalse(pairing.let_go(self.flag, until - 1))
                self.assertTrue(pairing.let_go(self.flag, until))

    def at_that_moment(self, happens):
        """Let go of a pause whose time is over, and do what `happens` does as soon as its flag has
        been read. Returns whether it was let go of, and what the flag says then."""
        pairing.pause(self.flag, NOW + 600)
        self.clock.now = NOW + 600
        look, happened = files.patiently, []

        def looks(*arguments):
            found = look(*arguments)
            if not happened:
                happened.append(True)
                happens()
            return found

        with mock.patch.object(files, "patiently", looks):
            gone = pairing.let_go(self.flag, NOW + 600)
        self.assertEqual(happened, [True])
        return gone, self.says()

    def test_a_pause_that_the_person_makes_at_that_moment_is_kept(self):
        """The recorder has looked at the flag of the old one and would remove the new one's."""
        for words, make in (("", lambda: pairing.pause(self.flag)),
                            (text(NOW + 1200, NOW + 600),
                             lambda: pairing.pause(self.flag, NOW + 1200))):
            with self.subTest(words):
                self.clock.now = NOW
                self.assertEqual(self.at_that_moment(make), (False, words))
                self.assertEqual(os.listdir(self.dirs.state), ["paused"])

    def test_so_is_the_end_that_the_person_puts_to_it(self):
        self.assertEqual(self.at_that_moment(self.flag.unlink), (False, None))
        self.assertEqual(os.listdir(self.dirs.state), [])

    # A work of JobOS that pauses

    def test_a_work_of_jobos_leaves_it_as_it_is(self):
        pairing.pause(self.flag, NOW + 600)
        self.assertFalse(pairing.pause_for(self.dirs, DELETION))
        pairing.end_pause_of(self.dirs, DELETION)
        self.assertEqual(self.says(), text(NOW + 600, NOW))

    def test_one_whose_time_is_over_is_not_in_the_way_of_a_work_of_jobos(self):
        pairing.pause(self.flag, NOW + 600)
        self.clock.now = NOW + 600
        self.assertTrue(pairing.pause_for(self.dirs, DELETION))
        self.assertEqual(self.says(), DELETION)


class Computer(support.Computer):
    """The commands on a computer whose clock is one for all of them."""

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(pairing, "time", self.clock))
        self.enterContext(mock.patch.object(client_cli, "_starts_at_login", lambda: False))
        # The programs of the computer on which the tests run are not asked for.
        self.enterContext(mock.patch.object(needs, "programs_gone", lambda *_: []))

    def status(self):
        code, out, err = self.command("status")
        self.assertEqual((code, err), (0, ""))
        return out.splitlines()

    def recorder(self, gate, **more):
        files.write_json(self.root / "status.json", dict(
            described.status(gate, written=self.clock.now, **more), jobos=about.version()))

    def sentence(self, seconds, how=""):
        """What is said of a pause that ends that many seconds after `NOW`."""
        return (f"Recording is paused until {self.at(NOW + seconds)}{how}, and goes on by itself "
                f"then. {ALLOWS} now.")


class TheCommand(Computer):
    def test_it_says_until_when_and_how_to_go_on_now(self):
        code, out, err = self.command("pause", "--for", "30m")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, f"Recording is paused until {self.at(NOW + 1800)}, and goes on by "
                              f"itself then.\n{ALLOWS} now.\n")
        self.assertEqual(self.flag.read_text("utf-8"), text(NOW + 1800, NOW))

    def test_it_takes_the_durations_that_a_deletion_takes(self):
        for words, seconds in (("90s", 90), ("5m", 300), ("2h", 7200)):
            with self.subTest(words):
                self.assertEqual(self.command("pause", "--for", words)[0], 0)
                self.assertEqual(pairing.paused_until(self.flag), NOW + seconds)

    def test_what_is_no_duration_pauses_nothing(self):
        for words in ("30", "0m", "m", "1h30m", "-5m", "", "30 m", "2d"):
            with self.subTest(words):
                code, out, err = self.command("pause", f"--for={words}")
                self.assertEqual((code, out), (1, ""))
                self.assertEqual(err, f"jobos: not a duration: {words} (try 15m, 90s or 2h)\n")
                self.assertFalse(self.flag.exists())

    def test_nor_does_one_that_ends_beyond_the_calendar(self):
        for hours in ("9" * 15, "9" * 400):
            code, out, err = self.command("pause", "--for", hours + "h")
            self.assertEqual((code, out), (1, ""))
            self.assertEqual(err, f"jobos: {hours}h is too long. Without --for the pause lasts "
                                  "until `jobos client resume`.\n")
            self.assertFalse(self.flag.exists())

    def test_nor_one_whose_end_this_system_has_no_date_for(self):
        """Windows refuses a year after 3000 with an error of the system."""
        with mock.patch.object(describe, "moment", side_effect=OSError(22, "Invalid argument")):
            code, out, err = self.command("pause", "--for", "9000000h")
        self.assertEqual((code, out, self.flag.exists()), (1, "", False))
        self.assertIn("9000000h is too long. ", err)

    def test_without_an_end_it_is_as_before_and_takes_the_place_of_one_with_an_end(self):
        self.command("pause", "--for", "30m")
        self.assertEqual(self.command("pause"), (0, f"Recording is paused. {ALLOWS}.\n", ""))
        self.assertEqual(self.flag.read_text("utf-8"), "")
        self.assertIn(f"Recording is paused. {ALLOWS}.", self.status())

    def test_resume_ends_it_before_its_time(self):
        self.recorder("paused")
        self.command("pause", "--for", "30m")
        for _ in range(2):      # where nothing is paused it is no error
            self.assertEqual(self.command("resume"), (0, "Recording is allowed again.\n", ""))
            self.assertFalse(self.flag.exists())

    def test_resume_notes_its_moment_also_where_nothing_is_paused(self):
        """For a stop at the desktop's sign that is no pause yet (`ResumedBehindAStop`)."""
        note = pairing.resumed_note(self.flag)
        for seconds in (0, 60):
            self.clock.now = NOW + seconds
            self.recorder("recording")
            self.assertEqual(self.command("resume"), (0, "Recording is allowed again.\n", ""))
            self.assertEqual(float(note.read_text("utf-8")), NOW + seconds)

    def test_a_home_whose_settings_cannot_be_used_keeps_nobody_from_resuming(self):
        """Whoever ends a pause needs its flag alone, and none of the other directories. A recorder
        runs, because Windows takes a file below a file for one that is not there: it tells what
        stands beside such a fault, and without a recorder that is told."""
        self.recorder("paused")
        self.command("pause")
        shutil.rmtree(self.dirs.config)
        self.dirs.config.write_text("", "utf-8")
        self.assertEqual(self.command("resume"), (0, "Recording is allowed again.\n", ""))
        self.assertFalse(self.flag.exists())
        self.assertTrue(pairing.resumed_note(self.flag).exists())

    def test_where_no_recorder_has_run_a_resume_leaves_nothing_behind(self):
        shutil.rmtree(self.dirs.state)
        self.assertEqual(self.command("resume")[:2], (1, ""))
        self.assertFalse(self.dirs.state.exists())

    def test_a_disk_that_takes_no_note_keeps_nobody_from_resuming(self):
        self.recorder("paused")
        self.command("pause")
        with mock.patch.object(files, "write_atomic", side_effect=OSError(28, "No space left")):
            self.assertEqual(self.command("resume"), (0, "Recording is allowed again.\n", ""))
        self.assertFalse(self.flag.exists())


class ResumeWithoutARecorder(Computer):
    """Somebody who mixes up `stop` and `pause` goes back to work in the belief that everything is
    recorded. The pause ends all the same."""

    def resumes(self):
        self.command("pause")
        code, out, err = self.command("resume")
        self.assertEqual((code, out, self.flag.exists()), (1, "", False))
        return err

    def test_it_says_so_in_the_words_of_the_status(self):
        at = time.strftime("%Y-%m-%d %H:%M", time.localtime(NOW))
        silent = (f"The recorder is not running: its last report is from {at}, and it did not say "
                  "that it stopped. ")
        for writers, since, held, words in (
                (None, 0, None, "The recorder has not run yet. "),
                ("stopped", 1, True, f"The recorder is stopped since {at}. "),
                ("running", 1, False, silent), ("running", 600, None, silent)):
            for entry, line in ((True, "jobos client autostart on"), (False, "jobos client run")):
                with self.subTest(writers=writers, held=held, entry=entry), \
                        mock.patch.object(client_cli, "_starts_at_login", lambda: entry), \
                        mock.patch.object(client_cli, "_held", return_value=held), \
                        mock.patch.object(client_cli.autostart, "unheard", return_value=""):
                    self.clock.now = NOW
                    if writers:
                        self.recorder("recording", video=writers, audio=writers)
                    self.clock.now += since
                    self.assertEqual(self.resumes(), (
                        "jobos: recording is allowed again, but nothing is recorded. "
                        f"{words}Start it with: {line}\n"))
                    self.assertIn(f"{words}Start it with: {line}", self.status())

    def test_one_that_its_entry_has_started_and_that_is_not_heard_of(self):
        with mock.patch.object(client_cli, "_starts_at_login", lambda: True), \
                mock.patch.object(client_cli.autostart, "unheard", return_value="It broke."):
            self.assertEqual(self.resumes(), "jobos: recording is allowed again, but nothing is "
                                             "recorded. It broke.\n")


class TheStatus(Computer):
    def test_it_says_until_when(self):
        self.command("pause", "--for", "30m")
        self.recorder("paused")
        self.assertEqual(self.status()[1:3], [
            "The recorder runs and waits: recording is paused.", self.sentence(1800)])
        self.assertIs(client_run.report(self.dirs)["paused"], True)

    def test_an_end_on_another_day_has_its_date(self):
        self.command("pause", "--for", "48h")
        self.assertIn(self.sentence(48 * 3600), self.status())
        self.assertIn(time.strftime("%Y-%m-%d ", time.localtime(NOW + 48 * 3600)),
                      self.sentence(48 * 3600))

    def test_one_that_is_over_and_that_no_recorder_has_let_go_of_is_not_mentioned(self):
        self.command("pause", "--for", "30m")
        self.clock.now += 1800
        self.assertTrue(self.flag.exists())
        self.assertNotIn("paused", "\n".join(self.status()))
        self.assertIs(client_run.report(self.dirs)["paused"], False, "nor does the server hear it")

    def test_once_the_clock_was_set_back_it_says_the_new_end(self):
        self.command("pause", "--for", "30m")
        self.clock.now -= 7200
        self.assertIn(self.sentence(1800 - 7200), self.status())

    def test_in_the_seconds_after_its_end_the_recorder_has_yet_to_take_that_up(self):
        self.command("pause", "--for", "30m")
        self.clock.now += 1800
        self.recorder("paused")
        said = self.status()
        self.assertEqual(said[1], RESUME)

    def test_in_the_seconds_after_the_computer_has_left_no_pause_is_told_of(self):
        """`jobos client leave` pauses the recorder to have its last recordings delivered. The
        person paused nothing, and nothing is recorded until the computer is paired again."""
        self.recorder("paused")
        self.assertEqual(self.status()[1], RESUME, "while it is paired somebody had paused it")
        self.assertEqual(self.command("leave")[0], 0)
        self.recorder("paused")
        said = self.status()
        self.assertTrue(said[0].startswith("Not paired. "), said)
        self.assertEqual(said[1], "The recorder runs and waits for this computer to be paired.")
        # A pause of the person's own is theirs also then.
        self.command("pause")
        self.recorder("paused")
        self.assertEqual(self.status()[1], "The recorder runs and waits: recording is paused.")
        self.assertNotIn("Recording is paused", "\n".join(said))


class ADeletion(Computer):
    """One that begins during such a pause, or beside one whose time is over."""

    def setUp(self):
        super().setUp()
        self.newest = self.recording("v", NOW - NOW % 300, ended=NOW - 1)

    def deletes(self):
        code, out, err = self.delete("--last", "10m")
        self.assertEqual((code, err, self.in_the_ring()), (0, "", []))
        return out

    def test_the_pause_stays_and_the_command_says_how_long_it_lasts(self):
        self.a_recorder_runs()
        pairing.pause(self.flag, NOW + 600)
        self.recorder_says("no_signal")
        self.assertIn(self.sentence(600, ", as it was before") + "\n", self.deletes())
        self.assertEqual(self.clock.waits, [], "the files were closed")
        self.assertEqual(self.flag.read_text("utf-8"), text(NOW + 600, NOW))

    def test_one_whose_time_is_over_does_not_stand_for_the_pause_that_it_needs(self):
        pairing.pause(self.flag, NOW + 600)
        self.clock.now += 600
        self.newest = self.recording("v", self.clock.now - self.clock.now % 300,
                                     ended=self.clock.now - 1)
        self.a_recorder_runs()
        self.assertIn("Recording goes on.\n", self.deletes())
        self.assertGreater(sum(self.clock.waits), 0, "the recorder had to close its files")
        self.assertFalse(self.flag.exists())

    def meanwhile(self, happens):
        """What the command says where `happens` comes about while it waits for the recorder."""
        self.a_recorder_runs()
        closes, happened = self.clock.passes, []

        def passes():
            if not happened:
                happened.append(True)
                happens()
            closes()

        self.clock.passes = passes
        return self.deletes()

    def test_one_that_the_person_makes_meanwhile_takes_the_place_of_the_deletions(self):
        out = self.meanwhile(lambda: pairing.pause(self.flag, NOW + 600))
        self.assertIn(self.sentence(600, ", because you paused it meanwhile") + "\n", out)
        self.assertEqual(pairing.paused_until(self.flag), NOW + 600)

    def test_a_pause_without_an_end_that_is_made_meanwhile_is_not_the_one_from_before(self):
        pairing.pause(self.flag, NOW + 600)
        out = self.meanwhile(lambda: pairing.pause(self.flag))
        self.assertIn("Recording is paused, because you paused it meanwhile. "
                      f"{ALLOWS}.\n", out)

    def test_the_loop_does_not_end_it_as_one_that_a_deletion_has_left_behind(self):
        pairing.pause(self.flag, NOW + 600)
        self.deletion(NOW - 900, NOW - 600)
        self.recorder_says("no_signal")
        deletions.go_on(self.dirs, None, None, True)
        self.assertEqual(self.flag.read_text("utf-8"), text(NOW + 600, NOW))


class TheRecorder(recorder.InTheLoop):
    """The recorder's own passes, on a clock that moves only when a test moves it."""

    def setUp(self):
        super().setUp()
        self.flag, self.found = pairing.paused_flag(self.dirs), []
        self.enterContext(mock.patch.object(pairing, "time", types.SimpleNamespace(
            time=lambda: self.now)))

    def pauses(self, seconds):
        """Pause for so long. Returns what stands from the next pass on."""
        pairing.pause(self.flag, self.now + seconds)
        gate, states, _whose, run = recorder.PAUSED
        return gate, states, self.flag.read_text("utf-8"), run

    def looks(self, later=0):
        """Note what stands after a pass, and let so many seconds go by."""
        def look():
            self.found.append(self.stands())
            self.now += later

        return look

    def test_it_records_again_in_the_pass_after_the_end(self):
        paused = []
        self.passes(lambda: paused.append(self.pauses(5)), self.looks(4), self.looks(1),
                    self.looks())
        self.assertEqual(self.found, [paused[0], paused[0], (*RECORDS_AGAIN, [4, 5, 6, 7])])
        self.assertFalse(self.flag.exists())
        self.assertEqual(self.log_text().count("the pause has ended, because its time is over"), 1)

    def test_no_program_begins_while_its_flag_is_there(self):
        """The feeder of the sound on Windows ends wherever it finds one."""
        there, start = [], recorder.S.Writer.start

        def starts(writer, *given):
            there.append(self.flag.exists())
            return start(writer, *given)
        with mock.patch.object(recorder.S.Writer, "start", starts):
            self.passes(lambda: self.pauses(5), self.looks(4), self.looks(1), self.looks())
        self.assertEqual(there, [False] * 4)

    def test_a_clock_that_is_set_back_ends_no_pause_early_and_keeps_none_for_hours(self):
        paused, anew = [], text(int(recorder.BEFORE) - 7200 + 5, int(recorder.BEFORE) - 7200)
        self.passes(lambda: paused.append(self.pauses(5)), self.looks(-7200), self.looks(4),
                    self.looks(1), self.looks())
        first, second = paused[0], (*recorder.PAUSED[:2], anew, [])
        self.assertEqual(self.found, [first, second, second, (*RECORDS_AGAIN, [4, 5, 6, 7])])

    def test_a_pause_without_an_end_goes_on(self):
        self.passes(lambda: pairing.pause(self.flag), self.looks(10 ** 6), self.looks())
        self.assertEqual(self.found, [recorder.PAUSED] * 2)

    def test_the_flag_goes_also_while_the_ring_is_not_there(self):
        """Nothing is recorded then, and what stands against it is not a pause any more."""
        self.pauses(5)
        self.now += 5
        with mock.patch.object(self.made, "away", return_value="It is not there."):
            self.passes(lambda: None)
        self.assertFalse(self.flag.exists())

    def test_a_flag_that_cannot_be_removed_pauses_on_and_does_not_end_the_recorder(self):
        self.pauses(5)
        self.now += 5
        refuses = mock.patch.object(pairing, "let_go", side_effect=PermissionError(13, "in use"))
        refuses.start()
        self.addCleanup(mock.patch.stopall)
        self.passes(lambda: (self.looks()(), refuses.stop()), self.looks())
        self.assertEqual(self.found, [(*recorder.PAUSED[:2], None, []),
                                      (*RECORDS_AGAIN, [0, 1, 2, 3])])

    def test_settings_that_name_no_flag_are_asked_for_none(self):
        self.cfg["pause_path"] = None
        self.made.let_go_of_the_pause()

    def test_a_stop_in_the_menu_bar_takes_the_end_away(self):
        """A person who stops the stream there has paused until they resume, also where a pause with
        an end was made a moment before or after."""
        def stops():
            self.feeders()[0].code = macos.STOPPED

        for name, happens in (("before", (lambda: self.pauses(5), stops)),
                              ("after", (stops, lambda: self.pauses(5)))):
            with self.subTest(name):
                self.passes(lambda: [one() for one in happens], self.looks(6), self.looks())
                self.assertEqual(self.found, [recorder.PAUSED] * 2)
            self.afresh()

    def test_it_keeps_the_next_writer_from_new_files(self):
        """Where the recorder begins a file for one track after the other, a pause that comes in
        between counts for the second. That of a deletion is left to the next pass."""
        self.made.capture.lasting = ()
        self.starts = lambda: len(self.programs) == 6 and self.pauses(60)
        gate, states, whose, run = self.changes(0)
        self.assertEqual((gate, states, run, len(self.programs)), (*recorder.PAUSED[:2], [], 6))
        self.assertEqual(whose, text(int(recorder.AFTER) + 60, int(recorder.AFTER)))


class OnWayland(on_wayland.Passes):
    def test_a_stop_at_the_desktops_sign_before_it_outlasts_it(self):
        """The pass that ends the holder of the share for the pause is the last that can learn of
        the stop."""
        flag, now = self.capture.pause, time.time()
        self.recording()
        self.capture.holder.say(closed=True, why="")
        pairing.pause(flag, now + 600)
        self.assertEqual(self.tick()["gate"], "paused")
        self.assertTrue(pairing.let_go(flag, now + 601))
        self.assertEqual(self.tick()["gate"], "share_ended")
        self.capture.closed_at = time.monotonic() - 1
        self.assertEqual(self.tick()["gate"], "paused")
        self.assertEqual(pairing.whose(flag), "")


class ResumedBehindAStop(on_wayland.Passes):
    """A stop at the desktop's sign becomes a pause some seconds after it, once no lock and no
    logout explains the end of the share. A person can have typed `jobos client resume` by then."""

    def setUp(self):
        super().setUp()
        self.flag = self.capture.pause
        self.dirs = paths.Dirs(*[self.flag.parent] * 3)
        self.assertEqual(self.flag, pairing.paused_flag(self.dirs))
        self.recording()

    def stop(self, seconds_ago=0.0, says_when=True):
        """The person ends the share, and the holder says so to whoever asks it next. An older one
        does not say when that was."""
        self.capture.holder.say(closed=True, why="",
                                **({"at": time.time() - seconds_ago} if says_when else {}))

    def judged(self):
        """The gate in the pass that finds whose doing the end of the share was."""
        self.assertTrue(self.capture.closed_at)
        self.capture.closed_at = time.monotonic() - 1
        return self.tick()["gate"]

    def assertRecordsAgain(self, gate):
        self.assertEqual((gate, self.flag.exists(), len(self.holders)), ("opening", False, 2))
        self.assertEqual(self.capture.holder.args[-1], "restore")
        self.capture.holder.say(consent="granted")
        self.assertEqual(self.tick()["gate"], "recording")

    def assertPauses(self, gate):
        self.assertEqual((gate, pairing.whose(self.flag), len(self.holders)), ("paused", "", 1))

    def test_a_resume_before_the_recorder_has_heard_of_the_stop_is_the_last_word(self):
        self.stop(seconds_ago=4)
        pairing.resume(self.flag)
        self.assertEqual(self.tick()["gate"], "share_ended")
        # Not even for a moment: a busy disk can take seconds for a pause.
        with mock.patch.object(pairing, "pause", side_effect=AssertionError("it was paused")):
            self.assertRecordsAgain(self.judged())

    def test_nor_does_it_matter_that_the_share_was_just_being_opened_again(self):
        self.writers[0].feeder.returncode = linux.NEW_FILE
        self.tick()
        self.assertEqual(self.capture.holder.signals, [signal.SIGHUP])
        self.stop(seconds_ago=4)
        pairing.resume(self.flag)
        self.assertEqual(self.tick()["gate"], "share_ended")
        self.assertRecordsAgain(self.judged())

    def test_so_is_one_that_comes_while_it_is_not_decided_whose_doing_it_was(self):
        for says_when in (True, False):
            with self.subTest(says_when=says_when):
                self.stop(1, says_when)
                self.assertEqual(self.tick()["gate"], "share_ended")
                pairing.resume(self.flag)
                self.assertRecordsAgain(self.judged())
                self.holders.pop(0)

    def test_a_resume_that_came_before_the_stop_changes_nothing(self):
        for says_when in (True, False):
            with self.subTest(says_when=says_when):
                pairing.resume(self.flag)
                self.stop(0, says_when)
                self.assertEqual(self.tick()["gate"], "share_ended")
                self.assertPauses(self.judged())
                pairing.resume(self.flag)
                self.assertRecordsAgain(self.tick()["gate"])
                self.holders.pop(0)

    def test_the_moment_of_the_stop_is_known_also_where_the_pause_of_a_deletion_ends_the_holder(
            self):
        self.stop(seconds_ago=4)
        pairing.resume(self.flag)
        self.assertTrue(pairing.pause_for(self.dirs, DELETION))
        self.assertEqual(self.tick()["gate"], "paused")
        pairing.end_pause_of(self.dirs, DELETION)
        self.assertRecordsAgain(self.judged())

    def test_a_note_that_tells_no_moment_or_one_that_is_still_to_come_ends_no_pause(self):
        """The clock can have been set back since the resume."""
        note = pairing.resumed_note(self.flag)
        for number, said in enumerate(("", "yesterday", "nan", "inf", str(time.time() + 3600))):
            with self.subTest(said):
                note.write_text(said, "utf-8")
                self.stop()
                self.tick()
                self.assertPauses(self.judged())
                files.remove(self.flag)
                self.assertRecordsAgain(self.tick()["gate"])
                self.holders.pop(0)

    def test_a_resume_in_the_moment_in_which_the_recorder_pauses_ends_that_pause(self):
        pause = pairing.pause

        def late(flag):
            pairing.resume(flag)        # it finds no flag to remove yet
            pause(flag)

        self.stop(seconds_ago=4)
        self.tick()
        with mock.patch.object(pairing, "pause", late):
            self.assertRecordsAgain(self.judged())


class Leaving(leave.Leaving):
    """`jobos client leave` pauses the recorder until the last recordings are delivered."""

    def leaves(self):
        """Leave beside a recorder. Returns what the flag said while the recordings were
        delivered.

        The loop of the recorder begins when it is asked for a pass. Here a flag was there before,
        and the stand-in for the recorder takes any for a pause, so the loop could have delivered
        the recording before the leave looks for one."""
        self.being_recorded("v", leave.T0)
        self.a_recorder_runs(delivers=False)
        asks, said = client_run.ask_for_a_pass, []

        def noted(dirs):
            if not said:
                self.its_loop_runs()
            said.append(self.flag.read_text("utf-8"))
            asks(dirs)

        with mock.patch.object(client_run, "ask_for_a_pass", noted):
            self.assertEqual(self.leave(), [leave.FIRST, leave.LEFT])
        return set(said)

    def test_a_pause_that_can_end_before_that_is_taken_over(self):
        """The recorder would begin to record again, and what it records then is never complete."""
        for seconds in (-60, 0, leave.client_cli.LEAVE_SECONDS - 1):
            with self.subTest(seconds):
                now = int(time.time())
                self.flag.write_text(text(now + seconds, now - 3600), "utf-8")
                self.assertEqual(self.leaves(), {""})
                self.assertFalse(self.flag.exists())
            self.doCleanups()       # the next case begins with two new computers
            self.setUp()

    def test_a_longer_one_is_left_with_its_end(self):
        until = int(time.time()) + 3600
        pairing.pause(self.flag, until)
        said = self.flag.read_text("utf-8")
        self.assertEqual(self.leaves(), {said})
        self.assertEqual(self.flag.read_text("utf-8"), said)


class TheReader(reader.Case):
    def test_it_reads_again_once_the_time_of_the_pause_is_over(self):
        now = int(time.time())
        for until, passes in ((now + 3600, 0), (now - 1, 1)):
            with self.subTest(passes=passes):
                self.fresh()
                pairing.paused_flag(self.dirs).write_text(text(until, now - 3600), "utf-8")
                self.worker.step()
                self.assertEqual(len(self.starts), passes)


class TheReadersStatus(reader_command.Case):
    def test_it_says_until_when_nothing_is_read(self):
        self.switches_on()
        flag, now = pairing.paused_flag(self.dirs), int(time.time())
        pairing.pause(flag)
        self.assertIn("The client is paused, so nothing is read until `jobos client resume`.\n",
                      self.reader("status"))
        # Two days from now, so that the sentence has the date and no midnight changes it.
        pairing.pause(flag, now + 2 * 86400)
        at = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(pairing.paused_until(flag)))
        self.assertIn(f"The client is paused until {at}, so nothing is read until then.\n",
                      self.reader("status"))
        flag.write_text(text(now - 1, now - 60), "utf-8")
        self.assertNotIn("paused", self.reader("status"))


class TheSetup(at_setup.Computer):
    def test_a_pause_whose_time_is_over_is_none(self):
        flow = setup.Setup(at_setup.Person((), False), None, clock=self.clock,
                           sleep=self.clock.sleep, system=self.system)
        flow.dirs = self.dirs
        flag, now = pairing.paused_flag(self.dirs), int(time.time())
        for until, paused in ((now + 3600, True), (now - 1, False)):
            flag.write_text(text(until, now - 3600), "utf-8")
            self.assertIs(flow.paused(), paused)


if __name__ == "__main__":
    unittest.main()
