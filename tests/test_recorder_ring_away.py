"""A ring in a directory that the recorder's settings name, on a volume that is not attached. The
recorder makes no directory in its place, because recordings in it would lie hidden once the volume
is back, and a deletion would take it for the ring. It waits in the default ring, records nothing,
says why, and goes on by itself once the directory is there.

The status of the recorder is in the ring that the settings name, also where they name no file for
it. The recorder notes which ring it has claimed. So the commands find it also once the settings
name another one, which it takes at its next start only."""

import contextlib
import io
import json
import os
import signal
import stat
import subprocess
import sys
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from jobos import autostart, cli, files, logfile, paths, ring, setup, update
from jobos.client import cli as client_cli
from jobos.client import describe, pairing, uploader
from jobos.client import run as client_run
from jobos.client.recorder import AlreadyRunning, helper_environment, macos_build, windows
from jobos.client.recorder import supervisor as S
from tests import test_recorder_supervisor as shared

MOVED_AWAY = unittest.skipIf(
    os.name == "nt",
    "the test moves the ring away for a volume that goes, and Windows moves no directory in "
    "which a file is open, as the recorder's lock is")


class OnAVolume(shared.Case):
    """A computer whose settings put the ring, its status and its log on a volume. The bare mount
    point is there, and the account may write to it."""

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.dict(os.environ, {"JOBOS_HOME": self.home}))
        self.dirs = paths.prepare(paths.dirs())
        self.default = self.dirs.data / "ring"
        self.volume = Path(self.tmp, "volume")
        self.volume.mkdir()
        self.named, self.detached = self.volume / "ring", Path(self.tmp, "detached")
        self.file = self.dirs.config / "recorder.json"
        self.settings(root=self.named, status_path=self.named / "status.json",
                      log_path=self.named / "recorder.log")
        pairing.paired_flag(self.dirs).touch()
        # `at_once` has a list for each time that writers were ended in one go.
        self.started, self.stopped, self.at_once = [], [], []

    def settings(self, **named):
        self.file.write_text(json.dumps(
            {name: str(value) for name, value in named.items()}
            | {"signal_poll_seconds": 0.25, "video_encoder": "libx264"}), encoding="utf-8")

    def recorder(self):
        """The recorder as its settings start it, with a capture module that allows recording."""
        self.cfg = S.load_config(self.file)
        made = self.capturing_ring()
        self.addCleanup(lambda: made.lock.close())      # the lock that it has by then
        return made

    def passes(self, made, *happens):
        """Have the recorder make a pass before each of `happens`, which is called while the
        recorder waits for the next one. After the last it ends. No program is started. The waits
        are those of its own module alone: `files.patiently` waits as well, on Windows."""
        happens = list(happens)

        def waits(seconds):
            if seconds == 0.25:
                happens.pop(0)()
                made.stop_flag = not happens

        def starts(writer):
            self.started.append(os.path.dirname(writer.target()))
            writer.proc = writer.feeder = mock.Mock()
            writer.proc.poll.return_value = None
            writer.started_at = writer.segment_started_at = writer.last_growth_at = S.now()

        def stops(writer, others=()):
            running = [one.name for one in (writer, *others) if one.proc]
            self.stopped += running
            self.at_once.append(running)
            for one in (writer, *others):
                one.proc = one.feeder = None

        before = {number: signal.getsignal(number) for number in (signal.SIGTERM, signal.SIGINT)}
        try:
            # The clock stands inside a period of the ring. At the end of one the recorder would
            # begin new files.
            with mock.patch.object(S, "time", types.SimpleNamespace(
                    **{**vars(time), "sleep": waits})), \
                    mock.patch.object(S, "now", lambda: shared.T0 + 10.0), \
                    mock.patch.object(S, "PASS_SECONDS", 0.25), \
                    mock.patch.object(S.Writer, "start", starts), \
                    mock.patch.object(S.Writer, "stop", stops):
                self.assertEqual(made.run(), 0)
        finally:
            for number, handler in before.items():
                signal.signal(number, handler)

    def says(self, where):
        return files.read_json(Path(where, "status.json"))

    def why(self):
        return (f"The directory that `root` in {self.file} names is not there: {self.named}. "
                "Attach the volume that it is on, or correct the setting.")


class ARecorderThatWaits(OnAVolume):
    def test_it_makes_no_directory_on_the_volume(self):
        for root in (self.named, self.volume / "one" / "in another"):
            with self.subTest(root):
                self.settings(root=root, status_path=root / "status.json",
                              log_path=root / "logs" / "recorder.log")
                made = self.recorder()
                self.passes(made, lambda: None, lambda: None)
                self.assertEqual(list(self.volume.iterdir()), [])
                self.assertEqual(self.started, [])
                self.assertIn("recorder stopped",
                              (self.default / "recorder.log").read_text(encoding="utf-8"))
                made.lock.close()

    @unittest.skipIf(os.name == "nt", "mode bits are a POSIX matter")
    def test_what_an_earlier_jobos_left_open_there_is_closed_once_the_volume_is_back(self):
        """A disk is often there only some time after the login that has started the recorder."""
        left = self.named / "v-20260314T101500.mkv"

        def attached():
            self.named.mkdir()
            left.write_bytes(b"x")
            self.named.chmod(0o755)
            left.chmod(0o644)

        self.passes(self.recorder(), attached, lambda: None)
        self.assertEqual([stat.S_IMODE(path.stat().st_mode) for path in (left, self.named)],
                         [0o600, 0o755])

    def test_it_says_why_and_does_not_ask_the_capture_module(self):
        """A module that is asked can open a share of the screen, and nothing would be recorded."""
        made = self.recorder()

        def says():
            status = self.says(self.default)
            self.assertEqual(status["ring_away"], self.why())
            self.assertEqual(status["ring_away"], pairing.ring_unknown(self.dirs))
            self.assertEqual((status["signal"], status["capture"]["gate"]), ("", "ring_away"))
            self.assertEqual([status[track]["state"] for track in ("video", "audio")],
                             ["no_signal"] * 2)

        self.passes(made, says)
        self.assertEqual(made.capture.asked, ["close"])
        self.assertEqual(self.says(self.default)["video"]["state"], "stopped")

    def test_it_says_so_without_a_capture_module(self):
        self.cfg = S.load_config(self.file)
        made = self.new_ring(capture="none", display=":7", far_source="far", near_source="near")
        self.addCleanup(lambda: made.lock.close())
        with mock.patch.object(S, "desktop_signal", side_effect=AssertionError("asked")):
            self.passes(made, lambda: self.assertEqual(self.says(self.default)["ring_away"],
                                                       self.why()))

    def test_it_records_by_itself_once_the_directory_is_there(self):
        made = self.recorder()

        def back():
            self.assertIs(S.claimed(self.default), True)
            self.named.mkdir()

        def records():
            status = self.says(self.named)
            self.assertNotIn("ring_away", status)
            self.assertEqual((status["signal"], status["capture"]["gate"]),
                             ("screen 1", "recording"))
            self.assertEqual(self.started, [str(self.named)] * 2)
            self.assertIs(S.claimed(self.named), True)
            self.assertIs(S.claimed(self.default), False)
            self.assertFalse((self.default / "status.json").exists(), "it says nothing true now")

        self.passes(made, back, records)

    def test_what_an_earlier_run_left_in_the_ring_is_removed_once_it_is_there(self):
        left = self.named / "status.json.abcdefgh.tmp"

        def back():
            self.named.mkdir()
            left.touch()

        self.passes(self.recorder(), back, lambda: self.assertFalse(left.exists()))

    @MOVED_AWAY
    def test_a_ring_that_goes_while_it_is_recorded_into_is_not_made_anew(self):
        self.named.mkdir()
        made = self.recorder()

        def goes():
            self.assertEqual(self.started, [str(self.named)] * 2)
            self.named.rename(self.detached)

        def waits():
            self.assertEqual(self.stopped, ["video", "audio"])
            self.assertEqual(self.says(self.default)["ring_away"], self.why())
            self.assertIs(S.claimed(self.default), True)
            self.assertEqual(list(self.volume.iterdir()), [])
            self.detached.rename(self.named)

        def records():
            self.assertEqual(self.started, [str(self.named)] * 4)
            self.assertEqual(self.says(self.named)["capture"]["gate"], "recording")

        self.passes(made, goes, waits, records)

    @MOVED_AWAY
    def test_a_writer_that_lost_one_of_its_two_programs_with_the_ring_is_ended(self):
        """The other one, as the one that reads the screen, would go on."""
        self.named.mkdir()
        made = self.recorder()

        def goes():
            self.named.rename(self.detached)
            for writer in made.writers:
                writer.proc = mock.Mock()
                writer.proc.poll.return_value = 1

        self.passes(made, goes, lambda: self.assertEqual(self.at_once, [["video", "audio"]]))

    @MOVED_AWAY
    def test_one_that_goes_in_the_middle_of_a_pass_is_not_made_anew_by_its_end(self):
        self.named.mkdir()
        made = self.recorder()
        made.prune = lambda listing: self.named.rename(self.detached)
        self.passes(made, lambda: self.assertEqual(list(self.volume.iterdir()), []))

    def test_no_second_recorder_waits_beside_it(self):
        self.recorder()
        with self.assertRaises(AlreadyRunning):
            S.Ring(S.load_config(self.file))

    @unittest.skipIf(os.name == "nt", "Windows has no mode bits")
    def test_the_directory_in_which_it_waits_is_closed_to_other_accounts(self):
        self.recorder()
        self.assertEqual(stat.S_IMODE(self.default.stat().st_mode), 0o700)


class WhatIsMade(OnAVolume):
    def test_the_default_ring_also_where_the_settings_name_it(self):
        """It is not there on a computer that has never recorded."""
        for name in (None, self.default, f"{self.default}{os.sep}"):
            with self.subTest(name):
                self.file.write_text("{}" if name is None else json.dumps({"root": str(name)}),
                                     encoding="utf-8")
                made = self.recorder()
                self.assertNotIn("default_root", made.cfg)
                self.assertTrue(self.default.is_dir())
                self.passes(made, lambda: self.assertEqual(
                    self.says(self.default)["capture"]["gate"], "recording"))
                made.lock.close()
                shared.shutil.rmtree(self.default)

    def test_the_directory_that_the_command_line_names(self):
        def runs(made):
            made.lock.close()
            made.logfh.close()
            return 0

        with mock.patch.object(S.programs, "find", lambda name: name), \
                mock.patch.object(S.Ring, "run", runs), \
                mock.patch.object(S, "capture_module", return_value=types.SimpleNamespace(
                    Capture=shared.FakeCapture)):
            self.assertEqual(S.main(["--root", str(self.named)]), 0)
        self.assertTrue(self.named.is_dir())

    def test_a_settings_file_does_not_say_itself_which_ring_is_the_default_one(self):
        self.file.write_text(json.dumps({"default_root": str(self.volume)}), encoding="utf-8")
        self.assertNotIn("default_root", S.load_config(self.file))

    def test_the_settings_are_read_also_where_the_name_is_a_number(self):
        """No recorder starts with it. But they are read for other things as well, as by `jobos
        client check` and for the ffprobe of a delivery."""
        self.file.write_text(json.dumps({"root": 5}), encoding="utf-8")
        cfg = S.load_config(self.file)
        self.assertEqual((cfg["root"], "default_root" in cfg), (5, False))


class TheNameOfTheRingAlone(OnAVolume):
    """The settings name the ring and no file for the status. The status is in that ring, where
    every command looks for the recorder and the uploader reads which files are open."""

    def setUp(self):
        super().setUp()
        self.settings(root=self.named)

    def test_the_status_is_in_that_ring(self):
        self.assertEqual(S.load_config(self.file)["status_path"], str(self.named / "status.json"))
        self.named.mkdir()
        self.passes(self.recorder(), lambda: self.assertEqual(
            self.says(self.named)["capture"]["gate"], "recording"))
        self.assertEqual(self.says(self.named)["video"]["state"], "stopped")
        self.assertFalse(self.default.exists())

    def test_a_file_that_the_settings_name_for_it_is_taken(self):
        other = Path(self.tmp, "other", "the status.json")
        self.settings(root=self.named, status_path=other)
        self.named.mkdir()
        self.passes(self.recorder(), lambda: self.assertTrue(other.exists()))
        self.assertFalse((self.named / "status.json").exists())

    def test_a_default_ring_keeps_it_where_it_was(self):
        there = str(self.default / "status.json")
        self.assertEqual(S.load_config(Path(self.tmp, "no such file"))["status_path"], there)
        for name in (self.default, f"{self.default}{os.sep}", 5, None):
            with self.subTest(name):
                self.file.write_text(json.dumps(
                    {"root": str(name) if isinstance(name, Path) else name}), encoding="utf-8")
                self.assertEqual(S.load_config(self.file)["status_path"], there)

    def test_a_computer_that_has_never_recorded_has_none_to_print(self):
        self.file.unlink()
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(S.main(["--status"]), 1)
        self.assertTrue(err.getvalue().startswith("no status: "), err.getvalue())

    def test_the_uploader_has_the_recorders_word_on_the_files_that_are_open(self):
        self.named.mkdir()
        made = self.recorder()

        def says():
            for writer in made.writers:
                writer.encoders = [(writer.proc, os.path.basename(writer.target()))]

        def reads():
            name = self.says(self.named)["writing"]["v"]
            self.assertEqual(uploader.being_written(pairing.ring_dir(self.dirs))["v"],
                             ring.parse_name(name)[1])

        self.passes(made, says, reads)

    def test_one_that_waits_says_so_in_the_default_ring_and_then_goes_on_in_its_own(self):
        """The recorder's own program prints the one as well as the other."""
        def printed():
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(S.main(["--status"]), 0)
            return json.loads(out.getvalue())

        def waits():
            self.assertEqual(self.says(self.default)["ring_away"], self.why())
            self.assertEqual(printed(), self.says(self.default))
            self.named.mkdir()

        def records():
            self.assertEqual(self.says(self.named)["capture"]["gate"], "recording")
            self.assertEqual(printed(), self.says(self.named))
            self.assertFalse((self.default / "status.json").exists())

        for more in ({}, {"status_path": self.named / "status.json"}):
            with self.subTest(**more):
                shared.shutil.rmtree(self.named, ignore_errors=True)
                self.settings(root=self.named, **more)
                made = self.recorder()
                self.passes(made, waits, records)
                made.lock.close()


class AStatusLeftInTheDefaultRing(OnAVolume):
    """Its recorder was one whose settings named no other ring, or it waited there and was killed.
    This one records into the ring that its settings name."""

    def setUp(self):
        super().setUp()
        self.settings(root=self.named)
        self.named.mkdir()
        self.left = self.default / "status.json"
        files.write_json(self.left, {"video": {"state": "stopped"}, "audio": {"state": "stopped"}})

    def test_it_is_gone_once_the_recorder_has_started(self):
        self.recorder()
        self.assertFalse(self.left.exists())

    def test_it_tells_nobody_that_the_files_of_this_recorder_are_closed(self):
        """It would where the clock was set back since: every pause is older than it then."""
        flag, found = pairing.paused_flag(self.dirs), []

        def pauses():
            flag.touch()
            os.utime(flag, (shared.T0, shared.T0))
            found.append(client_run.closed_for_a_pause(self.dirs))

        self.passes(self.recorder(), pauses)
        self.assertEqual(found, [False])

    def test_that_of_a_recorder_that_runs_there_stays(self):
        with S.claim(str(self.default)):
            self.recorder()
        self.assertTrue(self.left.exists())

    def test_a_recorder_in_the_default_ring_writes_over_it(self):
        self.settings()
        made = self.recorder()
        self.assertTrue(self.left.exists())
        self.passes(made, lambda: self.assertEqual(self.says(self.default)["capture"]["gate"],
                                                   "recording"))

    def test_a_run_beside_this_accounts_own_leaves_it(self):
        """`jobos client status` tells by it since when this account's recorder is stopped."""
        cfg = S.load_config(self.file)
        cfg.pop("note_path")
        with mock.patch.object(S, "load_config", return_value=cfg):
            self.recorder()
        self.assertTrue(self.left.exists())

    def test_one_that_cannot_be_removed_does_not_keep_the_recorder_from_starting(self):
        with mock.patch.object(files, "remove", side_effect=PermissionError(13, "in use")) as asked:
            self.recorder()
        asked.assert_called_once_with(str(self.left))


class TheNote(OnAVolume):
    """The recorder notes in the state directory which ring it has claimed, while it runs."""

    def setUp(self):
        super().setUp()
        self.settings(root=self.named)
        self.note = pairing.ring_note(self.dirs)

    def noted(self):
        return pairing.noted(self.note).get("ring")

    def corrected(self):
        """Have the settings name another ring, and return it."""
        other = Path(self.tmp, "other")
        other.mkdir(exist_ok=True)
        self.settings(root=other)
        return other

    def test_it_follows_the_claim_and_goes_at_the_end(self):
        found = []

        def looks():
            found.append((self.noted(), pairing.recorder_dir(self.dirs)))

        def comes_back():
            looks()
            self.named.mkdir()

        self.passes(self.recorder(), comes_back, looks)
        self.assertEqual(found, [(str(place), place) for place in (self.default, self.named)])
        self.assertFalse(self.note.exists())

    def test_it_holds_the_ring_of_the_settings_by_its_whole_path_as_well(self):
        """A program that asks later can run in another directory."""
        made, found = self.recorder(), []
        made.cfg["root"] = "a ring that is not there"
        self.passes(made, lambda: found.append(files.read_json(self.note)))
        self.assertEqual(found, [{"ring": str(self.default),
                                  "root": os.path.abspath("a ring that is not there")}])

    def test_one_that_a_killed_recorder_has_left_for_the_same_ring_is_written_anew(self):
        """It lacks the second word, as the note of an earlier JobOS, or has another name of the
        directory. This recorder holds the lock there itself."""
        self.named.mkdir()
        other_name = os.path.join(self.volume, "ring", "..", "ring")
        for left in ({"ring": str(self.named)}, {"ring": other_name, "root": other_name}):
            with self.subTest(left):
                files.write_json(self.note, left)
                made, found = self.recorder(), []
                self.passes(made, lambda: found.append(files.read_json(self.note)))
                made.lock.close()
                self.assertEqual(found, [{"ring": str(self.named), "root": str(self.named)}])

    def test_the_ring_that_it_names_is_asked_first(self):
        self.named.mkdir()
        made = self.recorder()
        other = self.corrected()
        self.assertEqual(pairing.recorder_dir(self.dirs), other, "there is no note yet")
        self.passes(made, lambda: self.assertEqual(pairing.recorder_dir(self.dirs), self.named))
        self.assertEqual(pairing.recorder_dir(self.dirs), other, "the recorder has ended")

    def test_that_of_a_recorder_that_was_killed_is_not_believed(self):
        """Its lock is gone with its process. The next recorder puts its own in the place."""
        killed, other = Path(self.tmp, "killed"), self.corrected()
        killed.mkdir()
        S.claim(str(killed)).close()
        files.write_json(self.note, {"ring": str(killed)})
        self.assertEqual(pairing.recorder_dir(self.dirs), other)
        self.passes(self.recorder(), lambda: self.assertEqual(self.noted(), str(other)))

    def test_one_that_cannot_be_read_is_none(self):
        self.named.mkdir()
        made = self.recorder()
        for text in ("", "{", '["ring"]', "{}", '{"ring": 5}', '{"ring": null}',
                     '{"ring": "/a\\u0000b"}', "\udcff", '{"root": "/a"}',
                     '{"ring": 5, "root": "/a"}', '{"ring": "/a\\u0000b", "root": "/a"}'):
            with self.subTest(text), mock.patch.object(S, "claimed", wraps=S.claimed) as asked:
                self.note.write_text(text, encoding="utf-8", errors="surrogateescape")
                self.assertEqual(pairing.recorder_dir(self.dirs), self.named)
                self.assertEqual(pairing.recorder_root(self.dirs), self.named)
                self.assertNotIn(mock.call(""), asked.call_args_list, "the current directory")
        self.note.unlink()
        self.note.mkdir()                       # what no program can read or write as a file
        self.assertEqual(pairing.recorder_dir(self.dirs), self.named)
        self.passes(made, lambda: self.assertEqual(self.says(self.named)["capture"]["gate"],
                                                   "recording"))

    def test_one_that_cannot_be_removed_does_not_keep_the_recorder_from_ending_well(self):
        """An entry that has started it would start it again after a failure."""
        self.named.mkdir()
        remove = files.remove

        def refuses(path):
            if Path(path) == self.note:
                raise PermissionError(13, "not allowed")
            return remove(path)

        with mock.patch.object(files, "remove", refuses):
            self.passes(self.recorder(), lambda: self.assertTrue(self.note.exists()))
        self.assertTrue(self.note.exists())

    def test_one_that_is_lost_is_written_again(self):
        self.named.mkdir()
        self.passes(self.recorder(), lambda: files.remove(self.note),
                    lambda: self.assertEqual(self.noted(), str(self.named)))

    def test_that_of_an_older_recorder_stands_for_as_long_as_that_one_runs(self):
        """The settings were changed, and another one was started while the first still runs."""
        self.named.mkdir()
        older = S.claim(str(self.named))
        self.addCleanup(older.close)
        files.write_json(self.note, {"ring": str(self.named)})
        other, noted = self.corrected(), []
        newer = self.recorder()
        self.passes(newer, lambda: noted.append(self.noted()))
        self.assertEqual(noted + [self.noted()], [str(self.named)] * 2, "also at its end")
        newer.lock.close()

        def ends():
            older.close()
            files.remove(self.note)

        self.passes(self.recorder(), ends, lambda: self.assertEqual(self.noted(), str(other)))

    def test_a_run_whose_ring_the_command_line_names_makes_none(self):
        """It is a run beside the recorder of this computer, which the commands are about."""
        self.named.mkdir()
        cfg = S.load_config(self.file)
        cfg.pop("note_path")
        with mock.patch.object(S, "load_config", return_value=cfg):
            made = self.recorder()
        self.passes(made, lambda: self.assertFalse(self.note.exists()))

    def status(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), \
                mock.patch.object(client_cli, "_system", lambda: "linux"), \
                mock.patch.object(client_cli, "_starts_at_login", lambda: False):
            self.assertEqual(cli.main(["client", "status"]), 0)
        return out.getvalue().splitlines()

    def test_the_status_says_that_the_settings_have_changed_since(self):
        self.named.mkdir()
        said = []
        self.passes(self.recorder(), lambda: said.append(self.status()),
                    lambda: (self.corrected(), said.append(self.status())))
        before, after = said
        sentence = (f"It was started before its settings were changed, and its ring is "
                    f"{self.named}. It takes {Path(self.tmp, 'other')}, which they name now, at "
                    "its next start.")
        self.assertNotIn(sentence, "\n".join(before))
        self.assertEqual(after[1:3], [before[1], f"{sentence} `jobos client stop` ends it."])

    def test_the_status_says_it_of_no_other_recorder(self):
        """One that waits says by itself which ring it waits for. A name that is not a whole path
        tells nobody but the recorder which directory it is. And the same directory can have two
        names."""
        waits, said = self.recorder(), []
        self.passes(waits, lambda: said.append(self.status()))
        waits.lock.close()
        self.named.mkdir()
        (self.volume / "another").mkdir()

        def named(root):
            self.settings(root=root)
            said.append(self.status())

        self.passes(self.recorder(), lambda: named("ring"),
                    lambda: named(self.volume / "another" / ".." / "ring"))
        said.append(self.status())                      # it has ended
        self.assertEqual(len(said), 4)
        for lines in said:
            self.assertRegex(lines[1], "^The recorder ")
            self.assertNotIn("It was started before", "\n".join(lines))


class WhoAsksForTheRecorder(OnAVolume):
    """Every command that asks whether the recorder runs, or what it does, finds the one that
    waits."""

    def test_its_lock_and_its_status_are_looked_for_where_they_are(self):
        self.assertEqual(pairing.recorder_dir(self.dirs), self.default, "the volume is away")
        self.named.mkdir()
        self.assertEqual(pairing.recorder_dir(self.dirs), self.named)
        self.file.unlink()
        self.assertEqual(pairing.recorder_dir(self.dirs), self.default)

    def test_one_that_waits_is_found_also_where_the_setting_was_corrected_since(self):
        """It knows nothing of that, and `jobos client stop` has to end it."""
        self.recorder()
        other = Path(self.tmp, "other")
        other.mkdir()
        self.settings(root=other)
        self.assertEqual(pairing.recorder_dir(self.dirs), self.default)

    def test_a_lock_that_cannot_be_asked_is_nobodys(self):
        self.named.mkdir()
        with mock.patch.object(S, "claimed", side_effect=PermissionError):
            self.assertEqual(pairing.recorder_dir(self.dirs), self.named)

    def command(self, *words):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["client", *words])
        return code, out.getvalue(), err.getvalue()

    def test_status_says_what_it_waits_for(self):
        said = []
        self.passes(self.recorder(), lambda: said.append(self.command("status")))
        [(code, out, err)] = said
        self.assertEqual((code, err), (0, ""))
        self.assertIn("\nThe recorder runs and records nothing, because its ring is not found. "
                      f"{self.why()} It looks for the ring every few seconds, and takes a "
                      "corrected setting at its next start.\n", out)

    def test_allow_does_not_wait_for_an_answer_that_does_not_come(self):
        """The recorder that waits does not look at the request."""
        said = []
        with mock.patch.object(client_cli, "_system", lambda: "linux"), \
                mock.patch.object(client_cli, "ALLOW_SECONDS", 1):
            self.passes(self.recorder(), lambda: said.append(self.command("allow")))
        self.assertEqual(said, [(1, "", "jobos: the recorder does not ask the desktop while its "
                                        f"ring is not found. {self.why()}\n")])
        self.assertFalse((self.dirs.state / "allow-screen.request").exists())

    def test_every_other_reader_of_the_status(self):
        waits = Path(self.tmp, "where it waits")
        waits.mkdir()
        (waits / "status.json").write_text(json.dumps({
            "jobos": "the one that waits", "pid": 4711, "started": "then",
            "written_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}), encoding="utf-8")
        with mock.patch.object(pairing, "recorder_dir", lambda dirs: waits):
            self.assertEqual(client_run.report(self.dirs)["recorder"]["pid"], 4711)
            with mock.patch.object(S, "process_start", lambda pid: "then"):
                self.assertEqual(client_cli._recorder_pid(self.dirs), 4711)
            self.assertIsNone(client_cli._held(self.dirs))
            (waits / S.LOCK).touch()
            self.assertIs(client_cli._held(self.dirs), False)
            with mock.patch.object(client_cli, "_held", lambda dirs: None):
                self.assertTrue(macos_build._recorder_runs())
                with mock.patch.object(autostart, "_starts_are_told", lambda: False):
                    self.assertTrue(autostart.runs("client"))
            self.assertEqual(
                setup.Setup.status(types.SimpleNamespace(dirs=self.dirs))["pid"], 4711)
            with mock.patch.object(autostart, "runs", lambda role: True):
                self.assertEqual(update._role(self.dirs, "client", None).pid, 4711)
            entry = autostart._RunKey("client")
            with mock.patch.object(autostart._RunKey, "exists", lambda self: True), \
                    mock.patch.object(logfile, "writer", lambda log: 4711):
                self.assertTrue(entry.active())


class ItsNameOnWindows(OnAVolume):
    """Windows knows a recorder by the ring that its settings named at its start (`windows.names`).
    `jobos client stop` and the entry that starts it at login end it by that name."""

    def setUp(self):
        super().setUp()
        self.settings(root=self.named)
        self.other = Path(self.tmp, "other")
        self.other.mkdir()

    def asks(self):
        """The rings by which the two ask at this moment, each until the recorder has ended."""
        rings = []
        for ends in (lambda: cli.main(["client", "stop"]), autostart._RunKey("client").stop):
            asked = mock.create_autospec(windows.request_stop, side_effect=[True, False, False])
            with mock.patch.object(windows, "request_stop", asked), \
                    mock.patch.object(client_cli, "_system", lambda: "win32"), \
                    mock.patch.object(client_cli, "time", types.SimpleNamespace(
                        **{**vars(time), "sleep": lambda _seconds: None})), \
                    mock.patch.object(autostart, "POLL_SECONDS", 0), \
                    contextlib.redirect_stdout(io.StringIO()) as out:
                ends()
            self.assertGreaterEqual(asked.call_count, 2)
            rings.append({Path(os.path.abspath(*call.args)) for call in asked.call_args_list})
        self.assertIn(out.getvalue(), ("", "The recorder has ended.\n"))
        return rings

    def names(self, root, lacks_the_word=False):
        """Have the settings name `root` by now, and return `asks`. The note can be that of a
        recorder of an earlier JobOS, which holds the claimed directory alone."""
        self.settings(**({} if root is None else {"root": root}))
        if lacks_the_word:
            note = pairing.ring_note(self.dirs)
            files.write_json(note, {"ring": pairing.noted(note)["ring"]})
        return self.asks()

    def test_one_that_records(self):
        self.named.mkdir()
        found = []
        self.passes(self.recorder(), lambda: found.append(self.names(self.named)),
                    lambda: found.append(self.names(self.other)),
                    lambda: found.append(self.names(None)),
                    lambda: found.append(self.names(self.other, lacks_the_word=True)))
        self.assertEqual(found, [[{self.named}] * 2] * 4)

    def test_one_that_waits_for_its_ring(self):
        found = []
        self.passes(self.recorder(), lambda: found.append(self.names(self.named)),
                    lambda: found.append(self.names(self.other)),
                    lambda: found.append(self.names(None)))
        self.assertEqual(found, [[{self.named}] * 2] * 3)

    def test_one_that_waits_and_has_not_noted_for_which(self):
        """It is found while the settings are as they were at its start."""
        found = []
        self.passes(self.recorder(),
                    lambda: found.append(self.names(self.named, lacks_the_word=True)),
                    lambda: found.append(self.names(self.other, lacks_the_word=True)))
        self.assertEqual(found, [[{self.named}] * 2, [{self.other}] * 2])

    def test_one_that_makes_no_note(self):
        """The recorder of an earlier JobOS, which records into the default ring."""
        self.settings()
        cfg, found = S.load_config(self.file), []
        cfg.pop("note_path")
        with mock.patch.object(S, "load_config", return_value=cfg):
            made = self.recorder()
        self.passes(made, lambda: found.append(self.names(self.other)))
        self.assertEqual(found, [[{self.default}] * 2])

    def test_none_that_was_killed(self):
        S.claim(str(self.other)).close()
        files.write_json(pairing.ring_note(self.dirs),
                         {"ring": str(self.other), "root": str(self.other)})
        self.assertEqual(pairing.recorder_root(self.dirs), self.named)


@unittest.skipUnless(os.name == "posix", "Windows ends a recorder through a named event")
class ARealOne(OnAVolume):
    """`jobos client run` as a program. It records nothing: the computer is not paired."""

    def setUp(self):
        super().setUp()
        pairing.paired_flag(self.dirs).unlink()

    def runs(self):
        program = subprocess.Popen(
            [sys.executable, "-B", "-m", "jobos", "client", "run"], cwd=self.tmp,
            env=helper_environment(dict(os.environ)), stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)

        def end():
            if program.poll() is None:
                program.kill()
            program.wait()
            program.stderr.close()

        self.addCleanup(end)
        return program

    def status(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), \
                mock.patch.object(client_cli, "_starts_at_login", lambda: False):
            self.assertEqual(cli.main(["client", "status"]), 0)
        return out.getvalue()

    def wait_for(self, holds, what):
        until = time.monotonic() + 60
        while not holds():
            self.assertLess(time.monotonic(), until, f"no {what} after a minute")
            time.sleep(0.1)

    def test_it_waits_goes_on_and_is_ended_by_the_command_wherever_it_is(self):
        """It ends well also while it waits, so the entry that has started it does not start it
        again: systemd and launchd do so after a failure only."""
        for more in ({"status_path": str(self.named / "status.json")}, {}):
            for back in (False, True):
                with self.subTest(back=back, **more):
                    shared.shutil.rmtree(self.named, ignore_errors=True)
                    self.names(**more)
                    program = self.runs()
                    self.wait_for(lambda: self.is_in(self.default, program),
                                  "status while it waits")
                    self.assertEqual(list(self.volume.iterdir()), [])
                    if back:
                        self.named.mkdir()
                        self.wait_for(lambda: "ring_away" not in client_cli._read(
                            self.default / "status.json"), "end of the wait")
                        self.wait_for(self.wrote, "status")
                    self.is_seen_and_ended(program, waits=not back)

    def test_it_is_seen_and_ended_where_the_settings_name_the_ring_alone(self):
        self.names()
        self.named.mkdir()
        program = self.runs()
        self.wait_for(self.wrote, "status")
        self.is_seen_and_ended(program, waits=False)

    def test_it_is_seen_and_ended_also_once_the_settings_name_another_ring(self):
        """It goes by the settings that it was started with."""
        other = Path(self.tmp, "other")
        for before, after in ((self.named, None), (self.named, other), (None, self.named)):
            with self.subTest(before=before, after=after):
                for ring_dir in (self.named, other):
                    ring_dir.mkdir(exist_ok=True)
                self.names(root=before and str(before))
                program = self.runs()
                self.wait_for(lambda: self.is_in(before or self.default, program), "status")
                self.names(root=after and str(after))
                self.is_seen_and_ended(program, waits=False)

    def test_it_is_seen_and_ended_from_any_directory_where_the_name_is_not_whole(self):
        """`root` is then taken from the directory in which the recorder was started."""
        Path(self.tmp, "rings").mkdir()
        self.names(root="rings")
        program = self.runs()
        self.wait_for(lambda: self.is_in(Path(self.tmp, "rings"), program), "status")
        self.assertFalse(Path("rings").exists(), "the test runs in another directory")
        self.is_seen_and_ended(program, waits=False)

    def test_one_that_was_killed_is_not_taken_for_one_that_runs(self):
        self.named.mkdir()
        self.names()
        program = self.runs()
        self.wait_for(lambda: self.is_in(self.named, program), "status")
        program.kill()
        program.wait()
        self.assertTrue(pairing.ring_note(self.dirs).exists())
        for root in (str(self.named), None):
            with self.subTest(root):
                self.names(root=root)
                self.assertFalse(autostart.runs("client"))
                self.assertEqual(self.stop(), "No recorder runs on this computer.\n")

    def test_two_that_were_started_by_other_settings_are_ended_one_after_the_other(self):
        self.named.mkdir()
        self.names()
        older = self.runs()
        self.wait_for(lambda: self.is_in(self.named, older), "status")
        self.names(root=None)
        newer = self.runs()
        self.wait_for(lambda: self.is_in(self.default, newer), "status")
        self.assertEqual(client_cli._recorder(self.dirs)[0], older.pid)
        for program in (older, newer):
            self.assertEqual(self.stop(), "The recorder has ended.\n")
            self.assertEqual(program.poll(), 0)
        self.assertEqual(self.stop(), "No recorder runs on this computer.\n")

    def test_another_jobos_has_a_note_of_its_own(self):
        """Both were started by other settings than they have now, which name the same ring."""
        homes, programs = (self.home, os.path.join(self.tmp, "another home")), []
        for number, home in enumerate(homes):
            ring_dir = Path(self.tmp, f"ring {number}")
            ring_dir.mkdir()
            with self.at_home(home):
                self.names(root=str(ring_dir))
                programs.append(self.runs())
                self.wait_for(lambda: self.is_in(ring_dir, programs[-1]), "status")
                self.names(root=str(self.volume))
        for home, program in zip(homes, programs):
            with self.at_home(home):
                self.is_seen_and_ended(program, waits=False)

    @contextlib.contextmanager
    def at_home(self, home):
        """As the JobOS whose home is `home`."""
        with mock.patch.dict(os.environ, {"JOBOS_HOME": home}):
            before = self.dirs, self.file
            self.dirs = paths.prepare(paths.dirs())
            self.file = self.dirs.config / "recorder.json"
            try:
                yield
            finally:
                self.dirs, self.file = before

    def test_stop_waits_for_the_program_that_it_has_asked(self):
        """The note goes before the program ends, which first delivers the rest. The status that is
        found from then on is another one, or none."""
        self.named.mkdir()
        self.names()
        ring_dir, looks, signals = self.named, [], []
        files.write_json(ring_dir / "status.json", {"pid": 4711, "started": "then"})

        def process_start(pid):
            looks.append(pid)
            return "then" if len(looks) < 5 else None

        def asks(pid, number):
            signals.append((pid, number))
            if number == signal.SIGTERM:
                self.names(root=None)

        with mock.patch.object(S, "process_start", process_start), \
                mock.patch.object(client_cli.os, "kill", asks), \
                mock.patch.object(client_cli.time, "sleep", lambda seconds: None):
            self.assertEqual(self.stop(), "The recorder has ended.\n")
            # One that Ctrl-Z has stopped takes the second only when the first has it go on.
            self.assertEqual(signals, [(4711, signal.SIGCONT), (4711, signal.SIGTERM)])
            self.assertGreaterEqual(looks.count(4711), 5)
            err = io.StringIO()
            self.names()
            looks.clear()                       # one that has not ended when the time is over
            with mock.patch.object(client_cli, "STOP_SECONDS", 0), contextlib.redirect_stderr(err):
                self.assertEqual(cli.main(["client", "stop"]), 1)
            self.assertEqual(err.getvalue(),
                             "jobos: the recorder did not end within 0 seconds\n")

    def test_one_that_finds_another_in_its_ring_ends_as_at_a_start(self):
        """Another recorder can be at work in the ring by the time it is back."""
        self.names()
        waited = self.runs()
        self.wait_for(lambda: self.is_in(self.default, waited), "status while it waits")
        self.detached.mkdir()
        other = S.claim(str(self.detached))
        self.addCleanup(other.close)
        self.detached.rename(self.named)
        ends = []
        for program in (waited, self.runs()):
            _nothing, said = program.communicate(timeout=60)
            ends.append((program.returncode,
                         [line for line in said.splitlines() if line.startswith("jobos: ")]))
        self.assertEqual(ends, [(1, [f"jobos: {AlreadyRunning()}"])] * 2)
        self.assertNotIn("Traceback",
                         (self.dirs.state / "recorder.log").read_text(encoding="utf-8"))

    def names(self, **more):
        """Write the settings, without the names whose value is None."""
        settings = {
            "root": str(self.named), "capture": "none", "display": ":7", "far_source": "far",
            "near_source": "near", "ffmpeg": sys.executable, "signal_poll_seconds": 0.25, **more}
        self.file.write_text(json.dumps(
            {name: value for name, value in settings.items() if value is not None}),
            encoding="utf-8")

    def stop(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["client", "stop"]), 0)
        return out.getvalue()

    def wrote(self):
        """The status files of this computer's JobOS, wherever they are."""
        return list(Path(self.tmp).rglob("status.json"))

    def is_in(self, where, program):
        return client_cli._read(where / "status.json").get("pid") == program.pid

    def is_seen_and_ended(self, program, waits):
        self.assertTrue(autostart.runs("client"))
        _paired, said, *_ = self.status().splitlines()
        self.assertRegex(said, "^The recorder runs")
        self.assertEqual(self.why() in said, waits)
        self.assertEqual(self.stop(), "The recorder has ended.\n")
        self.assertEqual(program.poll(), 0)
        self.assertFalse(autostart.runs("client"))


class TheSentence(unittest.TestCase):
    def test_it_comes_before_whatever_else_the_recorder_does(self):
        """Also while recording is paused, and of a recorder that runs."""
        at = time.gmtime()
        status = {"written_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", at), "ring_away": "WHY.",
                  "video": {"state": "no_signal"}, "audio": {"state": "no_signal"},
                  "capture": {"gate": "ring_away"}}
        for paused in (None, True, False):
            with self.subTest(paused):
                [said] = describe.lines(status, time.time(), paused=paused)
                self.assertEqual(said, (
                    "The recorder runs and records nothing, because its ring is not found. WHY. It "
                    "looks for the ring every few seconds, and takes a corrected setting at its "
                    "next start."))
        [said] = describe.lines(status, time.time(), held=False)
        self.assertTrue(said.startswith("The recorder is not running: "))


if __name__ == "__main__":
    unittest.main()
