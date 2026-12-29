"""The person's stop and a change of files, in the recorder's own passes.

Where a module's writers do not last, the recorder starts the writers of the next files and then
ends the old ones, and a feeder can tell of the stop only as it is ended there
(`AtAChangeOfFiles`). Where both last, no program is started or ended at a change of files
(`WhereBothStreamsLast`). Of macOS's module the writer of the picture lasts and that of the sound
does not (`OnMacOS`).

The recorder's writers and their way to end a program are the real ones here. The programs are
only pretended, and so is what macOS answers."""

import signal
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from jobos import files
from jobos.client import pairing
from jobos.client.recorder import macos
from jobos.client.recorder import supervisor as S
from tests import test_delete_client_h as at_the_sign
from tests import test_recorder_supervisor as shared

DELETION = at_the_sign.DELETION
BEFORE, AFTER = shared.T0 + 290.0, shared.T0 + 301.0
"""Two moments of the recorder's clock, with the end of a period between them."""
GOES_ON = ("recording", ["running", "running"], None, [4, 5, 6, 7])
"""What stands after a change of files (`InTheLoop.changes`) while the recording goes on."""
PAUSED = ("paused", ["no_signal", "no_signal"], "", [])
"""And what stands once the person has stopped it."""


class Program:
    """A program that a writer has started. It ends when it is told to, with the exit code `last`,
    or never where that is None, and is killed then."""

    def __init__(self, command):
        self.command, self.code, self.last = command, None, 0
        self.pid, self.stdout = 2 ** 22 + 7, mock.Mock(closed=False)
        self.reads = None                   # its standard input
        self.told = lambda: None            # what happens as it is told to end

    def poll(self):
        return self.code

    def send_signal(self, _number):
        self.told()
        self.code = self.last

    def kill(self):
        self.code = -9

    def wait(self, timeout=None):
        return self.code


class InTheLoop(at_the_sign.MacOSInTheRecordersLoop):
    """A recorder with macOS's module, whose programs a test ends as it likes."""

    def setUp(self):
        super().setUp()
        self.programs, self.waits, self.now = [], 0, BEFORE
        self.starts = lambda: None          # what happens as a program is started
        # The programs begin no file, so nothing is to be waited for (`Writer.await_file`).
        for name, value in (("now", lambda: self.now), ("PASS_SECONDS", 0.25),
                            ("BEGINS_SECONDS", 0), ("process_cpu_seconds", lambda _pid: None)):
            self.enterContext(mock.patch.object(S, name, value))

    def popen(self, command, **options):
        self.programs.append(Program(command))
        self.programs[-1].reads = options.get("stdin")
        self.starts()
        return self.programs[-1]

    def feeders(self):
        """The feeders that were started, the oldest first: of the picture, of the sound, and those
        of the next files in the same order."""
        return [one for one in self.programs if one.command[0] != self.cfg["ffmpeg"]]

    def passes(self, *happens):
        """Have the recorder make a pass before each of `happens`, and end after the last. The
        waits are those of its own module alone: `files.patiently` waits as well, on Windows."""
        happens = list(happens)

        def sleeps(seconds):
            if seconds == 0.25:
                happens.pop(0)()
                self.made.stop_flag = not happens
            else:
                self.assertEqual(seconds, S.STOP_LOOK)
                self.waits += 1

        before = {number: signal.getsignal(number) for number in (signal.SIGTERM, signal.SIGINT)}
        try:
            with mock.patch.object(S, "time", SimpleNamespace(**{**vars(time), "sleep": sleeps})), \
                    mock.patch.object(S.subprocess, "Popen", self.popen):
                self.assertEqual(self.made.run(), 0)
        finally:
            for number, handler in before.items():
                signal.signal(number, handler)

    def stands(self):
        """What stands after a pass: the gate and the writers' states in the status, whose pause it
        is, and which of the programs run."""
        said = self.says(self.named)
        return (said["capture"]["gate"], [said[one]["state"] for one in ("video", "audio")],
                pairing.whose_pause(self.dirs),
                [number for number, one in enumerate(self.programs) if one.code is None])

    def changes(self, last, writer=1, after=lambda: None):
        """Record up to a change of files, at which the old feeder of the picture (0) or of the
        sound (1) ends with the code `last` where the recorder ends it. Returns what stands after
        that pass (`stands`)."""
        def changes():
            self.assertEqual(len(self.programs), 4)
            self.feeders()[writer].last = last
            self.now = AFTER

        found = []

        def looks():
            found.append(self.stands())
            after()

        self.passes(changes, looks, lambda: found.append(len(self.programs)))
        self.assertEqual(found[1], len(self.programs), "the recorder has ended since")
        return found[0]

    def afresh(self):
        """Another recorder, for the next case of a test."""
        self.doCleanups()
        self.setUp()


class AtAChangeOfFiles(InTheLoop):
    """The recorder ends both streams at a change of files and begins new ones, as it does for every
    module whose writers do not last. That of macOS stands for one of a package that tells of the
    person's stop (`stop_codes`)."""

    def setUp(self):
        super().setUp()
        self.made.capture.lasting = ()

    def test_the_pass_that_changes_the_files_takes_up_the_stop(self):
        """The writer whose old feeder tells of it has begun its next file by then, and that of the
        picture, which has the first turn, in either case. Both are ended as well, and the pass
        after it starts none."""
        for writer, (name, started) in enumerate((("video", 6), ("audio", 8))):
            with self.subTest(name):
                self.assertEqual(self.changes(macos.STOPPED, writer),
                                 ("paused", ["no_signal", "no_signal"], "", []))
                self.assertEqual(len(self.programs), started)
                self.assertEqual(self.log_text().count("signal: none"), 1)
            self.afresh()

    def test_every_other_end_there_goes_on_with_the_next_files(self):
        """The recorder has ended the feeder, or it had ended for another reason. The module is told
        of neither."""
        for code in (0, macos.REFUSED, macos.NO_PICTURE, -15):
            with self.subTest(code), \
                    mock.patch.object(self.made.capture, "feeder_exit") as told:
                self.assertEqual(self.changes(code), GOES_ON)
                told.assert_not_called()
            self.afresh()

    def test_a_stream_that_a_lock_has_ended_is_no_stop(self):
        with mock.patch.object(macos, "session_state",
                               side_effect=[(True, False)] * 2 + [(True, True)] * 9):
            self.assertEqual(self.changes(macos.STOPPED), GOES_ON)

    def test_a_feeder_that_does_not_end_has_said_nothing(self):
        """It is killed after the five seconds that a pair has to end, and nothing waits longer."""
        self.assertEqual(self.changes(None), GOES_ON)
        self.assertEqual((self.feeders()[1].code, self.waits), (-9, 50))

    def test_a_stop_after_the_modules_look_is_taken_up_in_the_same_pass(self):
        """The writer of the picture finds the end of its feeder itself (`Writer.tick`). It starts
        nothing, that of the sound begins no new file, and what runs ends before the pass is over.
        """
        looks, found = self.made.capture.signal, []

        def signal_(desktop_signal):
            screen = looks(desktop_signal)
            if self.programs:
                self.feeders()[0].code = macos.STOPPED
            return screen

        for name, moment in (("within a file", BEFORE + 5), ("at a change of files", AFTER)):
            with self.subTest(name), mock.patch.object(self.made.capture, "signal", signal_):
                self.passes(lambda: setattr(self, "now", moment), lambda: found.append((
                    self.says(self.named)["capture"]["gate"], pairing.whose_pause(self.dirs),
                    [one for one in self.programs if one.code is None], len(self.programs))))
                self.assertEqual(found, [("paused", "", [], 4)])
            self.afresh()
            looks = self.made.capture.signal
            found.clear()

    def known_when_the_files_change(self, code, writer):
        """At a change of files the feeder of the writer with this number has ended by itself with
        `code`, after the module's look and before either writer has its turn. Returns what stands
        after that pass (`changes`), how many programs were started in all, and what the module was
        told since that look, with the number of programs that had been started until then."""
        looks, told = self.made.capture.signal, []

        def signal_(desktop_signal):
            screen = looks(desktop_signal)
            if self.now == AFTER and self.feeders()[writer].code is None:
                self.feeders()[writer].code = code
                exits = self.made.capture.feeder_exit
                self.enterContext(mock.patch.object(
                    self.made.capture, "feeder_exit",
                    lambda *said: (told.append((*said, len(self.programs))), exits(*said))))
            return screen

        with mock.patch.object(self.made.capture, "signal", signal_):
            return self.changes(0), len(self.programs), told

    def test_no_writer_begins_a_file_after_a_stop_that_is_known(self):
        """Whichever feeder tells of it: that of the sound has its turn after the picture's."""
        for writer, name in enumerate(("video", "audio")):
            with self.subTest(name):
                self.assertEqual(self.known_when_the_files_change(macos.STOPPED, writer), (
                    ("paused", ["no_signal", "no_signal"], "", []), 4,
                    [(macos.STOPPED, name, 4)]))
            self.afresh()

    def test_a_feeder_that_has_ended_otherwise_keeps_no_writer_from_the_next_files(self):
        """And the module is told in the turn of that writer, as docs/capture.md says."""
        for code in (0, macos.REFUSED, -15):
            for writer, (name, started) in enumerate((("video", 4), ("audio", 6))):
                with self.subTest(code=code, writer=name):
                    self.assertEqual(self.known_when_the_files_change(code, writer),
                                     (GOES_ON, 8, [(code, name, started)]))
                self.afresh()

    def test_the_next_files_begin_before_the_old_ones_end(self):
        """So that as little as possible is missing between them where nobody has stopped it."""
        happened = []

        def starts():
            number = len(self.programs) - 1
            happened.append(("starts", number))
            self.programs[number].told = lambda: happened.append(("ends", number))

        self.starts = starts
        self.assertEqual(self.changes(0), GOES_ON)
        self.assertEqual(happened[4:12], [
            ("starts", 4), ("starts", 5), ("ends", 1), ("ends", 0),
            ("starts", 6), ("starts", 7), ("ends", 3), ("ends", 2)])

    def between_the_turns(self, happens):
        """`happens` while the writer of the picture has its turn at a change of files: the two
        programs for its next file have been started. Returns what stands after that pass
        (`changes`) and how many programs were started in all."""
        self.starts = lambda: len(self.programs) == 6 and happens()
        return self.changes(0), len(self.programs)

    def test_a_writer_that_hears_of_a_stop_starts_nothing_for_it(self):
        """The feeder of the sound has ended by itself, and its writer tells the module."""
        def stops():
            self.feeders()[1].code = macos.STOPPED

        self.assertEqual(self.between_the_turns(stops),
                         (("paused", ["no_signal", "no_signal"], "", []), 6))

    def test_a_pause_of_the_persons_keeps_the_next_writer_from_new_files(self):
        """`jobos client pause`, for one. No feeder tells of that."""
        self.assertEqual(
            self.between_the_turns(lambda: pairing.pause(pairing.paused_flag(self.dirs))),
            (("paused", ["no_signal", "no_signal"], "", []), 6))

    def test_the_pause_of_a_deletion_keeps_no_writer_from_new_files(self):
        gate, states, _whose, run = GOES_ON
        self.assertEqual(self.between_the_turns(lambda: pairing.pause_for(self.dirs, DELETION)),
                         ((gate, states, DELETION, run), 8))

    def test_both_writers_start_again_once_nothing_is_in_the_way(self):
        flag = pairing.paused_flag(self.dirs)
        locked = mock.patch.object(macos, "session_state", return_value=(True, True))
        for name, comes, goes in (
                ("the person resumes", lambda: pairing.pause(flag), flag.unlink),
                ("the screen is unlocked", locked.start, locked.stop),
                ("a deletion is done", lambda: pairing.pause_for(self.dirs, DELETION),
                 lambda: pairing.end_pause_of(self.dirs, DELETION))):
            with self.subTest(name):
                run = []

                def count():
                    run.append(sum(one.code is None for one in self.programs))

                self.passes(comes, lambda: (count(), goes()), count)
                self.assertEqual((run, len(self.programs)), ([0, 4], 8))
            self.afresh()
            flag = pairing.paused_flag(self.dirs)

    def test_the_pause_of_a_deletion_is_left_to_the_next_pass(self):
        """That one hears how the feeders end, and so does not lose a stop that follows the pause.
        Until then the status does not say that the files are closed."""
        self.starts = lambda: len(self.programs) == 8 and pairing.pause_for(self.dirs, DELETION)

        def stops():
            self.feeders()[3].last = macos.STOPPED

        gate, states, _whose, run = GOES_ON
        self.assertEqual(self.changes(0, after=stops), (gate, states, DELETION, run))
        self.assertEqual(pairing.whose_pause(self.dirs), "")
        self.assertEqual([one for one in self.programs if one.code is None], [])

    def test_a_flag_that_cannot_be_read_does_not_end_the_recorder(self):
        with mock.patch.object(files, "patiently", side_effect=PermissionError(13, "in use")):
            self.assertFalse(self.made.stopped_since())
        self.cfg["pause_path"] = None           # nor do settings that name no flag
        self.assertFalse(self.made.stopped_since())


class WhereBothStreamsLast(InTheLoop):
    """A module that names both its writers in `lasting`: one pair of programs for the picture and
    one for the sound, from the first file to the last. What ends one of them, and what the recorder
    does then. macOS's module stands for it, because it tells how each stream has ended."""

    LASTING = ("video", "audio")
    PICTURE, SOUND = [0, 1], [2, 3]
    """The numbers of the programs that the first pass starts: a feeder and its ffmpeg."""

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(macos.Capture, "lasting", self.LASTING))

    def but_for_the_file(self, command):
        """The command without the file that it writes. A writer that does not last names it by the
        second in which it begins."""
        return [word for word in command if not word.startswith(str(self.named))]

    def after(self, happens, moment=BEFORE + 5):
        """Let `happens` come about between two passes and return what stands after the second
        (`stands`), and the commands of the programs that it has started."""
        found = []

        def comes():
            self.assertEqual(self.stands(),
                             ("recording", ["running"] * 2, None, self.PICTURE + self.SOUND))
            self.now = moment
            happens()

        self.passes(comes, lambda: found.append(
            (self.stands(), [one.command for one in self.programs[4:]])))
        return found[0]

    def ends(self, writer, code):
        """The feeder of the writer with this number ends by itself."""
        def ends():
            self.feeders()[writer].code = code
        return ends

    def test_a_change_of_files_ends_and_starts_nothing(self):
        found, programs = [], self.PICTURE + self.SOUND

        def next_files():
            """The clock passes a full five minutes, and ffmpeg begins the files there."""
            found.append(self.stands())
            self.now += self.cfg["segment_seconds"]
            for track in "va":
                shared.put(self.named, track, self.now, 100 * len(found))

        self.passes(*[next_files] * 4)
        self.assertEqual(found, [("recording", ["running"] * 2, None, programs)] * 4)
        self.assertEqual(len(self.programs), 4)
        for number, track in ((1, "v"), (3, "a")):
            command = self.programs[number].command
            self.assertEqual(command[-1], str(self.named / f"{track}-%Y%m%dT%H%M%S.mkv"))
            self.assertIn("-segment_atclocktime", command)

    def test_the_persons_stop_ends_both_whichever_stream_it_ended(self):
        """And at a change of files it is heard as anywhere else."""
        for name, moment in (("within a file", BEFORE + 5), ("at a change of files", AFTER)):
            for writer, page in enumerate(("the screen", "the sound")):
                with self.subTest(name, page=page):
                    self.assertEqual(self.after(self.ends(writer, macos.STOPPED), moment),
                                     (PAUSED, []))
                self.afresh()

    def test_a_stop_after_the_modules_look_starts_nothing_either(self):
        """The pass that has begun by then ends both streams as well."""
        for writer, page in enumerate(("the screen", "the sound")):
            looks = self.made.capture.signal

            def signal_(desktop_signal, looks=looks, writer=writer):
                screen = looks(desktop_signal)
                if self.now == AFTER:
                    self.feeders()[writer].code = macos.STOPPED
                return screen

            with self.subTest(page), mock.patch.object(self.made.capture, "signal", signal_):
                self.assertEqual(self.after(lambda: None, AFTER), (PAUSED, []))
            self.afresh()

    def test_a_stream_that_macos_refuses_is_begun_again_and_the_other_goes_on(self):
        """The module asks macOS at once what it allows now. Where that is not the screen any more,
        both end."""
        for writer, goes_on in ((0, self.SOUND), (1, self.PICTURE)):
            with self.subTest(writer=writer):
                stands, started = self.after(self.ends(writer, macos.REFUSED))
                self.assertEqual(stands,
                                 ("recording", ["running"] * 2, None, sorted(goes_on + [4, 5])))
                self.assertEqual([self.but_for_the_file(one) for one in started],
                                 [self.but_for_the_file(one.command)
                                  for one in self.programs[2 * writer:2 * writer + 2]])
            self.afresh()

        def taken_back():
            macos.subprocess.run.return_value.stdout = (
                b'{"screen": false, "microphone": "granted"}')
            self.feeders()[0].code = macos.REFUSED

        found = []
        self.passes(taken_back, lambda: None, lambda: found.append(self.stands()))
        self.assertEqual(found, [("consent_needed", ["no_signal"] * 2, None, [])])

    def test_another_size_of_the_screen_begins_a_file_of_that_size_and_the_sound_goes_on(self):
        """The feeder of the picture ends by itself then, with 0 (`shared.feed_screen`)."""
        def another_size():
            macos.main_screen.return_value = (1, 1280, 720, 1.0)
            self.feeders()[0].code = 0

        stands, (feeder, encoder) = self.after(another_size)
        self.assertEqual(stands, ("recording", ["running"] * 2, None, self.SOUND + [4, 5]))
        self.assertEqual(feeder[-3:-1], ["1280", "720"])
        self.assertIn("1280x720", encoder)
        self.assertIn("1920x1080", self.programs[1].command)

    def quiet(self):
        """The others in a call have fallen silent, and the recorder closes the sound's file."""
        self.made.writers[1].cut = True

    def test_a_file_of_the_sound_that_is_closed_early_ends_no_stream(self):
        """So nothing changes in the menu bar, and no click there falls into a moment without a
        stream. The next ffmpeg takes over the pipe, once the one before has ended: two that read
        one pipe would share out what comes."""
        happened = []

        def starts():
            number = len(self.programs) - 1
            happened.append(("starts", number))
            self.programs[number].told = lambda: happened.append(("ends", number))

        self.starts = starts
        stands, started = self.after(lambda: (happened.clear(), self.quiet()))
        self.assertEqual(stands, ("recording", ["running"] * 2, None, [0, 1, 2, 4]))
        self.assertEqual(started, [self.programs[3].command])
        self.assertEqual(happened[:2], [("ends", 3), ("starts", 4)])
        self.assertIs(self.programs[4].reads, self.programs[2].stdout)

    def test_the_pipe_of_the_sound_alone_stays_open_for_the_next_ffmpeg(self):
        """The recorder closes that of the picture once its ffmpeg has it, as that of every feeder
        that does not go on: a feeder whose ffmpeg has died ends by itself then."""
        closed = []

        def look():
            closed.append([one.stdout.close.called for one in self.feeders()])

        self.passes(lambda: (look(), self.quiet()), look)
        look()
        self.assertEqual(closed, [[True, False], [True, False], [True, True]])

    def test_a_stop_while_the_sounds_file_is_closed_early_is_heard(self):
        """The person ends the stream while the old ffmpeg ends. No file is begun after that."""
        def stops():
            self.quiet()
            self.programs[3].told = self.ends(1, macos.STOPPED)

        self.assertEqual(self.after(stops), (PAUSED, []))

    def test_a_mac_that_has_slept_begins_new_files_at_once(self):
        """Both feeders end by themselves then (`shared.SLEPT_SECONDS`), so that the name of a file
        says when its content began."""
        def slept():
            for feeder in self.feeders():
                feeder.code = 0

        stands, started = self.after(slept, AFTER + 3600)
        self.assertEqual(stands, ("recording", ["running"] * 2, None, [4, 5, 6, 7]))
        self.assertEqual([self.but_for_the_file(one) for one in started],
                         [self.but_for_the_file(one.command) for one in self.programs[:4]])

    def test_a_screen_that_is_locked_ends_both_and_new_files_begin_once_it_is_not(self):
        """A writer that has begun again after that is `idle` until its file grows."""
        locked = mock.patch.object(macos, "session_state", return_value=(True, True))
        found = []
        self.passes(locked.start, lambda: (found.append(self.stands()), locked.stop()),
                    lambda: found.append(self.stands()))
        self.assertEqual(found, [("locked", ["no_signal"] * 2, None, []),
                                 ("recording", ["idle"] * 2, None, [4, 5, 6, 7])])


class OnMacOS(WhereBothStreamsLast):
    """macOS's module as it is: the picture goes on over a change of files, and the sound has a pair
    of programs for each file. Whatever else ends a stream ends it as where both last."""

    LASTING = macos.Capture.lasting

    test_a_change_of_files_ends_and_starts_nothing = None
    test_a_file_of_the_sound_that_is_closed_early_ends_no_stream = None
    test_the_pipe_of_the_sound_alone_stays_open_for_the_next_ffmpeg = None
    test_a_stop_while_the_sounds_file_is_closed_early_is_heard = None

    def test_a_change_of_files_leaves_the_picture_and_begins_the_sound_anew(self):
        """The new pair before the old one ends, and the file is named by the second in which it
        began."""
        happened = []

        def starts():
            number = len(self.programs) - 1
            happened.append(("starts", number))
            self.programs[number].told = lambda: happened.append(("ends", number))

        self.starts = starts
        self.assertEqual(self.changes(0),
                         ("recording", ["running"] * 2, None, self.PICTURE + [4, 5]))
        self.assertEqual(happened[4:8],
                         [("starts", 4), ("starts", 5), ("ends", 3), ("ends", 2)])
        self.assertIn("-segment_atclocktime", self.programs[1].command)
        for number in (3, 5):
            self.assertNotIn("-segment_atclocktime", self.programs[number].command)
        self.assertEqual(self.programs[5].command[-1],
                         str(self.named / time.strftime("a-%Y%m%dT%H%M%S.mkv", time.gmtime(AFTER))))

    def test_a_stop_that_the_old_stream_of_the_sound_tells_of_only_as_it_ends(self):
        """The next file of the sound has begun by then. It ends in the same pass, and so does the
        picture."""
        self.assertEqual(self.changes(macos.STOPPED), PAUSED)
        self.assertEqual(len(self.programs), 6)


if __name__ == "__main__":
    unittest.main()
