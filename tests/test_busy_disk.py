"""A disk that another program keeps busy holds up what is written to it, and not the recorder.

On a disk as slow as one with spinning plates, beside a program that wrote all the time, the system
took up to 23 seconds for a file of a few hundred bytes. The recorder has to see meanwhile that the
person pauses. The disk is pretended here: while it is busy, whoever has it make, keep, move or
remove a file waits until it is idle again. So does whoever reads a file or a directory, unless they
ask Linux not to note the time of that.
"""

import contextlib
import errno
import io
import json
import os
import signal
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from jobos import autostart, files, paths, ring, setup
from jobos.client import cli, icon_menu, pairing, run, uploader, watch
from jobos.client.recorder import linux, notes
from jobos.client.recorder import shared as capturing
from jobos.client.recorder import supervisor as S
from jobos.server import present, transcribe, unattended
from tests import test_recorder_ring_away as away
from tests import test_recorder_supervisor as shared
from tests import test_segment_end as recordings
from tests.test_recorder_supervisor import all_written


class BusyDisk:
    """The disk of the test from now to its end. It is busy while `idle` is not set.

    What the thread of the test asks of it meanwhile is in `held`: the recorder makes its passes in
    that one, and would wait there. Of what is read those files count that are in the directory of
    the test."""

    CALLS = ((os, "fsync"), (os, "replace"), (os, "unlink"), (os, "remove"), (os, "utime"),
             (tempfile, "mkstemp"))

    def __init__(self, case):
        self.idle, self.passes = threading.Event(), threading.current_thread()
        self.idle.set()
        self.held, self.asked = [], []
        for module, name in self.CALLS:
            case.enterContext(mock.patch.object(
                module, name, self.waiting(name, getattr(module, name))))
        self.directory = os.path.realpath(case.tmp)
        for where in ("builtins.open", "io.open"):
            case.enterContext(mock.patch(where, self.opening(open)))
        if hasattr(os, "O_NOATIME"):        # no other system can be asked not to note the time
            case.enterContext(mock.patch.object(os, "listdir", self.listing(os.listdir)))
        case.addCleanup(self.idle.set)

    def waiting(self, name, call):
        def waits(*given, **more):
            self.asked.append(name)
            if not self.idle.is_set():
                if threading.current_thread() is self.passes:
                    self.held.append(name)
                elif not self.idle.wait(20):
                    raise AssertionError("nobody has the disk idle again")
            return call(*given, **more)
        return waits

    def opening(self, call):
        def opens(path, mode="r", *given, opener=None, **more):
            if set(mode) <= set("rbt") and opener not in (files.without_access_time,
                                                          files.removable):
                self.is_read(path)
            return call(path, mode, *given, opener=opener, **more)
        return opens

    def listing(self, call):
        def lists(path="."):
            self.is_read(path)
            return call(path)
        return lists

    def is_read(self, path):
        if (not self.idle.is_set() and threading.current_thread() is self.passes
                and not isinstance(path, int) and os.path.exists(path)
                and os.path.realpath(path).startswith(self.directory)):
            self.held.append(f"to read {os.path.basename(path)}")

    @contextlib.contextmanager
    def of_the_test(self):
        """What is done meanwhile is not the recorder's."""
        held = len(self.held)
        yield
        del self.held[held:]


def pause(flag):
    """What the menu does, without a call that the pretended disk would take for the recorder's."""
    with open(flag, "w", encoding="utf-8"):
        pass


def written_out(made):
    """Wait for the thread of `write_out`. Windows removes no file of the test that it has open."""
    if made.writing_out:
        made.writing_out.join(20)


class ThePasses(recordings.Recording):
    def setUp(self):
        super().setUp()
        self.addCleanup(written_out, self.made)
        self.disk = BusyDisk(self)
        self.made.logfh = io.StringIO()

    def launch(self, command, **kwargs):
        """What a program does that the recorder starts holds up that one."""
        with self.disk.of_the_test():
            return super().launch(command, **kwargs)

    def said(self):
        return files.read_json(self.cfg["status_path"])

    def goes_on(self):
        self.moment += 5

    def test_none_waits_for_a_file(self):
        self.record(self.disk.idle.clear, *[self.goes_on] * 6, self.disk.idle.set)
        self.assertEqual(self.disk.held, [])

    def test_none_waits_for_the_list_that_the_person_has_changed(self):
        there = Path(self.cfg["leave_out_path"])
        there.parent.mkdir(parents=True, exist_ok=True)
        there.write_text("{}", encoding="utf-8")
        self.record(*[self.goes_on] * 2, self.disk.idle.clear, *[self.goes_on] * 2,
                    self.disk.idle.set)
        self.assertEqual(self.disk.held, [])

    def test_a_pause_counts_while_the_disk_is_busy(self):
        signals = []

        def encoders_end():
            with self.disk.of_the_test():
                for encoder in self.encoders:
                    encoder.finish()

        def looks():
            signals.append(self.made.signal_text)

        self.assertFalse(os.path.exists(self.cfg["pause_path"]))
        self.record(self.disk.idle.clear, self.goes_on, looks,
                    lambda: pause(self.cfg["pause_path"]), encoders_end, looks, self.disk.idle.set)
        self.assertEqual((bool(signals[0]), signals[1]), (True, ""))
        self.assertEqual(self.disk.held, [])

    def test_the_newest_status_is_written_once_the_disk_is_idle(self):
        """A module can go on with the object that it has reported before."""
        said, there = {"gate": "recording", "number": 0}, []

        def report(_films):
            said["number"] += 1
            return said

        self.made.capture.report = report

        def looks():
            there.append(self.said()["capture"]["number"])

        self.record(looks, self.disk.idle.clear, *[self.goes_on] * 3, looks,
                    lambda: (self.disk.idle.set(), all_written(self.made), looks()))
        self.assertEqual(there, [1, 2, 7], "one step is taken after each pass")
        self.assertEqual([one["number"] for one in self.made.capture.written], [1, 2, 7, 8, 9],
                         "eight passes and the end, without those that did not begin")

    def test_none_waits_for_what_the_uploader_is_woken_with(self):
        """It is woken once it finds in the status which file of the sound is closed."""
        there, request = [], Path(self.tmp, "deliver-now.request")

        def wake():
            there.append(self.said()["writing"]["a"])
            files.write_json(request, {"id": "now"})

        def next_files():
            self.disk.idle.clear()
            self.moment += ring.PERIOD

        def the_first_end():
            with self.disk.of_the_test():
                for encoder in self.encoders[:2]:
                    encoder.finish()

        self.made.wake = wake
        self.record(lambda: None, next_files, the_first_end, *[self.goes_on] * 3,
                    lambda: there.append("busy"), self.disk.idle.set,
                    lambda: all_written(self.made))
        self.assertEqual(self.disk.held, [])
        [name] = [one.path.name for one in self.encoders[2:] if one.path.name.startswith("a-")]
        self.assertEqual(there, ["busy", name])
        self.assertTrue(request.exists())

    def test_only_the_first_that_meets_the_busy_disk_waits_a_moment_for_it(self):
        waits, waited = self.made.notes._changed.wait_for, []

        def wait_for(until, seconds):
            waited.append(seconds)
            return waits(until, seconds)

        self.made.notes._changed.wait_for = wait_for
        self.record(waited.clear, self.disk.idle.clear, *[self.goes_on] * 5,
                    lambda: self.assertEqual(waited, [notes.WAIT_SECONDS] * 2), self.disk.idle.set)

    def test_the_status_does_not_wait_behind_the_report_of_the_module(self):
        """On Wayland the disk has to have that one before the next is written."""
        there = []
        self.made.capture.report = lambda _films: {"gate": "recording", "number": len(there)}
        self.made.capture.write_status = lambda report: there.append(
            self.said()["capture"] == report)
        self.record(*[self.goes_on] * 2)
        self.assertEqual(there, [True] * 4, "in three passes and at the end")

    def test_what_was_laid_down_and_not_begun_is_never_written(self):
        """One status is under way. Those of the passes between it and the newest would only hold
        that up."""
        written = []

        def idle_again():
            self.disk.asked.clear()
            self.disk.idle.set()
            all_written(self.made)
            written.append(self.disk.asked.count("replace"))

        self.record(self.disk.idle.clear, *[self.goes_on] * 5, idle_again)
        self.assertEqual(written, [2])


class TheEnd(recordings.Recording):
    def setUp(self):
        super().setUp()
        self.addCleanup(written_out, self.made)
        self.disk = BusyDisk(self)
        self.made.logfh = io.StringIO()
        self.path = Path(self.cfg["status_path"])

    def test_it_waits_for_the_last_status(self):
        idle_again = threading.Timer(0.6, self.disk.idle.set)
        self.addCleanup(idle_again.join)
        self.made.capture.close = idle_again.start      # it comes right before the last status
        # What the recorder waits for before that is the end of the recordings.
        with mock.patch.multiple(self.made, write_out=lambda: None, seen_written=lambda: True):
            self.record(self.disk.idle.clear, lambda: None)
        self.assertEqual(files.read_json(self.path)["video"]["state"], "stopped")
        self.assertNotIn("the last status", self.made.logfh.getvalue())

    def test_it_waits_for_a_bounded_time_and_nothing_is_written_from_then_on(self):
        """The status is taken away after the end of the recorder, as an uninstall does it."""
        with mock.patch.object(S, "STOP_SECONDS", 0.05):
            self.record(self.disk.idle.clear, lambda: None)
        self.assertEqual(self.made.logfh.getvalue().count("has not taken the last status"), 1)
        self.path.rename(self.path.with_name("taken-away"))
        reports = len(self.made.capture.written)
        self.disk.idle.set()
        all_written(self.made)
        self.assertEqual([one.name for one in self.path.parent.glob("status.json*")], [])
        self.made.write_status(self.made.status([{}, {}]))
        all_written(self.made)
        self.assertFalse(self.path.exists())
        self.assertEqual(len(self.made.capture.written), reports, "nor is that of the module")

    def test_an_exception_of_the_capture_module_ends_the_recorder(self):
        """As one from any other of its methods does."""
        def fails(_report):
            raise RuntimeError("the module's own fault")

        with mock.patch.object(self.made.capture, "write_status", fails), \
                self.assertRaisesRegex(RuntimeError, "the module's own fault"):
            self.record(lambda: None)


@unittest.skipIf(os.name == "nt", "encoders are not told to end there, they end with their input")
class BothWriters(recordings.Recording):
    """A busy disk can hold up the end of a film for seconds. What a microphone hears meanwhile was
    said after the person's word, and is not recorded."""

    def told(self, *enter):
        """What each encoder has been told when the recorder first waits for one after `enter`."""
        found = []

        def looks():
            found.extend(list(one.signals) for one in self.encoders)
            for one in self.encoders:
                one.finish()

        self.record(*enter, looks)
        self.assertEqual([one.signals for one in self.encoders], [[signal.SIGINT]] * 2,
                         "ffmpeg can leave out the end of a file at a second interrupt")
        return found

    def test_a_pause_ends_them_in_the_same_time(self):
        self.assertEqual(self.told(lambda: pause(self.cfg["pause_path"])), [[signal.SIGINT]] * 2)

    def test_so_does_the_end_of_the_recorder(self):
        def is_told():
            self.made.stop_flag = True

        self.assertEqual(self.told(is_told), [[signal.SIGINT]] * 2)

    def test_after_a_pause_neither_counts_as_one_that_ended_by_itself(self):
        """The log would say so, and the next start could be put off for it."""
        flag = Path(self.cfg["pause_path"])

        def end():
            for one in self.encoders:
                one.finish()

        with mock.patch.object(S.Writer, "over") as over:
            self.record(lambda: pause(flag), end, flag.unlink, lambda: None)
        over.assert_not_called()
        self.assertEqual(len(self.encoders), 4)


class ForWhomTheStatusIs(shared.Case):
    """The commands wait for a word in the status after they have paused."""

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.dict(os.environ, {"JOBOS_HOME": self.home}))
        self.dirs = paths.prepare(paths.dirs())
        self.cfg = dict(S.defaults(), min_free_bytes=0)
        Path(self.cfg["root"]).mkdir(parents=True, exist_ok=True)
        self.made = self.capturing_ring()
        self.disk = BusyDisk(self)
        self.flag = pairing.paused_flag(self.dirs)

    def stopped(self):
        """A pass in which both writers are stopped, as behind a locked screen."""
        self.made.write_status(self.made.status([{"state": "no_signal"}] * 2))

    def test_a_status_from_before_the_pause_does_not_say_that_the_files_are_closed(self):
        """The writers can have begun since, and a deletion goes by the time of the file."""
        self.disk.idle.clear()
        self.stopped()
        pause(self.flag)
        self.disk.idle.set()
        all_written(self.made)
        self.assertEqual(files.read_json(self.cfg["status_path"])["video"]["state"], "no_signal")
        self.assertFalse(run.closed_for_a_pause(self.dirs))
        self.stopped()
        self.assertTrue(run.closed_for_a_pause(self.dirs))

    def test_nor_does_one_from_right_before_it(self):
        """The clock by which a system gives a file its time goes in steps, of 16 thousandths of a
        second on Windows. So a pause can have an earlier time than a status from before it."""
        moment = time.time()
        self.disk.idle.clear()
        with mock.patch.object(S.time, "time", return_value=moment):
            self.stopped()
        pause(self.flag)
        with self.disk.of_the_test():
            os.utime(self.flag, (moment - 0.015, moment - 0.015))
        self.disk.idle.set()
        all_written(self.made)
        self.assertFalse(run.closed_for_a_pause(self.dirs))

    def test_one_from_after_it_says_so_however_late_the_disk_has_it(self):
        self.disk.idle.clear()
        pause(self.flag)
        time.sleep(2 * notes.CLOCK_STEP)
        self.stopped()
        self.assertFalse(run.closed_for_a_pause(self.dirs))
        self.disk.idle.set()
        all_written(self.made)
        self.assertTrue(run.closed_for_a_pause(self.dirs))


class ThePause(shared.Case):
    """The recorder sees it as soon as its flag is there. A busy disk can take many seconds for the
    flag, and whoever pauses does not want to be recorded meanwhile."""

    def setUp(self):
        super().setUp()
        self.flag, self.synced = Path(self.tmp, "paused"), []
        sync = os.fsync

        def syncs(handle):
            there = self.flag.exists() and os.path.samestat(os.fstat(handle), self.flag.stat())
            self.synced.append(there and self.flag.read_text(encoding="utf-8"))
            sync(handle)

        self.enterContext(mock.patch.object(files, "fcntl", None))      # no Mac here
        self.enterContext(mock.patch.object(os, "fsync", syncs))

    def test_it_counts_before_the_disk_has_it_and_outlasts_a_loss_of_power_after_that(self):
        pairing.pause(self.flag)
        self.assertEqual(self.synced, [""])
        self.assertEqual(pairing.whose(self.flag), "")

    def test_so_does_one_with_an_end(self):
        pairing.pause(self.flag, time.time() + 600)
        self.assertEqual(self.synced, [self.flag.read_text(encoding="utf-8")])
        self.assertAlmostEqual(pairing.paused_until(self.flag), time.time() + 600, delta=5)

    def test_one_that_is_ended_in_that_moment_is_over(self):
        def ended(path, _through=False):
            os.unlink(path)
            raise FileNotFoundError(errno.ENOENT, "No such file or directory")

        with mock.patch.object(files, "write_out", ended):
            pairing.pause(self.flag)
        self.assertFalse(self.flag.exists())

    def test_what_a_loss_of_power_leaves_of_it_in_between_is_a_pause(self):
        for torn in (b"", b"until 17", b"\0" * 32):
            self.flag.write_bytes(torn)
            self.assertIsNotNone(pairing.whose(self.flag), torn)

    def test_the_pause_of_a_deletion_has_its_name_before_it_counts(self):
        """Without the name it would read as the person's, and nobody would end it."""
        dirs = paths.prepare(paths.dirs({"JOBOS_HOME": self.home}))
        self.flag = pairing.paused_flag(dirs)
        self.assertTrue(pairing.pause_for(dirs, "a deletion"))
        self.assertEqual(self.synced, [False])
        self.assertEqual(pairing.whose(self.flag), "a deletion")


class WhenTheRingIsBack(away.OnAVolume):
    def test_the_status_in_the_default_ring_is_gone_however_late_the_disk_has_it(self):
        made = self.recorder()
        left = self.default / "status.json"
        self.assertEqual(Path(made.at), self.default)
        made.write_status(made.status([{}, {}]))
        self.assertTrue(left.exists())
        disk = BusyDisk(self)
        disk.idle.clear()
        made.write_status(made.status([{}, {}]))
        self.named.mkdir()
        made.follow()
        self.assertEqual([one for one in disk.held if not one.startswith("to read")], [],
                         "it looks once for what an earlier run has left, and not in each pass")
        made.write_status(made.status([{}, {}]))
        disk.idle.set()
        all_written(made)
        self.assertEqual((left.exists(), (self.named / "status.json").exists()), (False, True))


class WhatIsRead(shared.Case):
    """Linux notes when a file or a directory was read that has changed since the last time. On ext4
    the reader waits for that until the disk has taken what was written before."""

    def setUp(self):
        super().setUp()
        self.file = Path(self.tmp, "said.json")
        self.file.write_text('{"id": "a word"}', encoding="utf-8")

    @unittest.skipUnless(hasattr(os, "O_NOATIME"), "for Linux")
    def test_the_time_of_it_is_not_noted(self):
        for path, read in ((self.file, files.read_json), (self.file, files.read_text),
                           (Path(self.root), files.names), (Path(self.root), ring.list_segments)):
            with self.subTest(path.name, by=read.__name__):
                os.utime(path, (1_000_000_000, time.time()))
                read(path)
                self.assertEqual(path.stat().st_atime, 1_000_000_000)

    def test_what_another_account_owns_is_read_as_well(self):
        """The system lets only the owner ask for this."""
        real, asked = os.open, []

        def opens(path, flags, *given, **more):
            asked.append(flags)
            if flags & 0o1000000:
                raise PermissionError(errno.EPERM, "Operation not permitted")
            return real(path, flags, *given, **more)

        with mock.patch.object(os, "O_NOATIME", 0o1000000, create=True), \
                mock.patch.object(os, "open", opens):
            self.assertEqual(files.read_json(self.file), {"id": "a word"})
        self.assertEqual(len(asked), 2)

    def test_a_directory_is_listed_and_one_that_is_not_there_is_said_to_be_missing(self):
        self.assertEqual(sorted(files.names(self.tmp)), sorted(os.listdir(self.tmp)))
        with self.assertRaises(FileNotFoundError):
            files.names(Path(self.tmp, "nowhere"))
        self.assertEqual(ring.list_segments(Path(self.tmp, "nowhere")), [])


class WhatHasToLast(shared.Case):
    """What is written anew in every pass need not outlast a loss of power. Nobody waits until the
    disk has it."""

    def setUp(self):
        super().setUp()
        self.synced = []
        sync = os.fsync
        self.enterContext(mock.patch.object(
            os, "fsync", lambda handle: (self.synced.append(handle), sync(handle))))

    def test_the_status_of_the_recorder_need_not(self):
        made = self.new_ring()
        made.write_status(made.status([{}, {}]))
        self.assertTrue(os.path.exists(self.cfg["status_path"]))
        self.assertEqual(self.synced, [])

    def test_nor_need_the_request_that_wakes_the_uploader(self):
        dirs = paths.dirs({"JOBOS_HOME": self.home})
        run.ask_for_a_pass(dirs)
        self.assertTrue(run.request_file(dirs).exists())
        self.assertEqual(self.synced, [])

    def write(self, module, report):
        made = object.__new__(module.Capture)
        made.status, made.request = Path(self.tmp, "capture.json"), Path(self.tmp, "request")
        made.answered = ""
        module.Capture.write_status(made, report)
        self.assertEqual(files.read_json(made.status), report)
        return len(self.synced)

    def test_nor_need_the_report_of_a_capture_module(self):
        self.assertEqual(self.write(capturing, {"consent": "not_needed"}), 0)
        self.assertEqual(self.write(linux, {"consent": "not_needed"}), 0)

    def test_the_answer_of_a_person_has_to(self):
        """A recorder that starts after a loss of power does not ask again where it was no."""
        self.assertEqual(self.write(linux, {"consent": "denied"}), 1)

    def test_a_request_is_removed_once_the_report_that_answers_it_is_there(self):
        request = Path(self.tmp, "request")
        for answered, stays in (("another", True), ("asked", False)):
            files.write_json(request, {"id": "asked"})
            self.write(linux, {"consent": "granted", "consent_request": answered})
            self.assertEqual(request.exists(), stays, answered)


class ATornStatus(shared.Case):
    """A loss of power can leave a file empty, cut off, or full of zeros where the disk did not have
    it yet. Whoever reads it takes that for a file that is not there."""

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.dict(os.environ, {"JOBOS_HOME": self.home}))
        self.dirs = paths.prepare(paths.dirs())
        self.cfg = dict(S.defaults(), min_free_bytes=0)
        Path(self.cfg["root"]).mkdir(parents=True, exist_ok=True)
        self.status = Path(self.cfg["status_path"])
        self.report = Path(self.cfg["state_dir"], "capture.json")
        store = types.SimpleNamespace(clock=time.time)
        here = types.SimpleNamespace(_dirs=self.dirs, _store=store, dirs=self.dirs)
        self.readers = {
            "the server, for a call": lambda: transcribe.in_a_call(store, self.dirs),
            "the server, for the person": lambda: unattended.now(store, self.dirs),
            "the server, for the present": lambda: self.method(present, "_doing")(here),
            "the setup": lambda: self.method(setup, "status")(here),
            "the commands": lambda: cli._read(self.status),
            "the command that ends it": lambda: cli._recorder_pid(self.dirs),
            "the command that waits for a permission": lambda: cli._read(self.report),
            "the icon": lambda: icon_menu._object(self.status),
            "the watch": lambda: watch._read(self.status),
            "the uploader": lambda: uploader.being_written(self.status.parent),
            "the report to the server": lambda: run.report(self.dirs)["recorder"],
            "the last call": lambda: run.last_call(self.dirs),
            "a deletion": lambda: run.closed_for_a_pause(self.dirs),
            "a pause": lambda: run.still_open_in_a_pause(self.dirs),
            "the ring of earlier settings": lambda: pairing.earlier_ring(self.dirs),
            "the entries at the login": lambda: autostart._wrote(self.status),
            "the next recorder": lambda: capturing.read(self.report),
            "the next recorder on Linux": lambda: linux._read(self.report),
            "what is left out": lambda: linux.Capture.leaves_out(self.cfg),
            "--status": self.printed}

    def method(self, module, name):
        """The method of the one class of `module` that reads the status in it."""
        return next(vars(one)[name] for one in vars(module).values()
                    if isinstance(one, type) and one.__module__ == module.__name__
                    and name in vars(one))

    def printed(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            return S.main(["--status"]), out.getvalue()

    def test_every_reader_takes_it_for_none(self):
        pause(pairing.paused_flag(self.dirs))
        long_ago = time.time() - 100
        os.utime(pairing.paused_flag(self.dirs), (long_ago, long_ago))
        whole = json.dumps({"written_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                            "video": {"state": "no_signal"}, "audio": {"state": "no_signal"},
                            "error": "nicht verfügbar"}, ensure_ascii=False).encode()
        within_a_letter = whole.index("ü".encode()) + 1
        none = {name: reads() for name, reads in self.readers.items()}
        for torn in (b"", whole[:40], whole[:within_a_letter], b"\0" * len(whole)):
            self.status.write_bytes(torn)
            self.report.write_bytes(torn)
            for name, reads in self.readers.items():
                with self.subTest(name, torn=torn[:12]):
                    self.assertEqual(reads(), none[name])
        self.status.write_bytes(whole)
        self.assertTrue(run.closed_for_a_pause(self.dirs), "the whole one is read here")


if __name__ == "__main__":
    unittest.main()
