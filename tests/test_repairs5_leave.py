"""`jobos client leave` has the last recordings delivered before it ends the pairing.

The two computers are those of `tests/test_client_cli.py`. A recorder is its status file,
written by a thread as a recorder writes it, with the real upload loop beside it.
"""

import json
import os
import threading
import time
import unittest
from unittest import mock

from jobos import autostart, files, ring
from jobos.client import cli as client_cli
from jobos.client import pairing
from jobos.client import run as client_run
from jobos.client.api import Api, Refused
from jobos.client.recorder import supervisor
from jobos.server import run as server_run
from jobos.server.store import Store
from tests import test_client_cli as their
from tests import test_repairs5_unanswered as shared

T0 = their.T0
DELIVERS = client_cli._deliver_the_last     # what `leave` does first, unreplaced
FIRST = "Delivering the last recordings first, for at most 30 seconds."
LEFT = "This computer no longer records for Acme Ltd."


class Clock:
    """The clock of the command that leaves. It moves only when the command waits, and a
    wait takes `real` seconds, in which the threads of a test do their work."""

    def __init__(self):
        self.now, self.waits, self.real = 1000.0, [], 0.05

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.waits.append(seconds)
        if len(self.waits) > 200:
            raise AssertionError("the leaving waits without an end")
        self.now += seconds
        time.sleep(self.real)

    def __getattr__(self, name):
        return getattr(time, name)


class Leaving(shared.Computers):
    def setUp(self):
        super().setUp()
        self.root = pairing.ring_dir(self.client_dirs)
        self.flag = pairing.paused_flag(self.client_dirs)
        self.started = supervisor.process_start(os.getpid())
        self.clock = Clock()
        # The fixture of the two computers leaves without the delivery. Here it is made.
        for patch in (mock.patch.object(client_cli, "time", self.clock),
                      mock.patch.object(client_cli, "_deliver_the_last", DELIVERS)):
            patch.start()
            self.addCleanup(patch.stop)

    def being_recorded(self, track, start):
        """A recording in the ring that was written to a moment ago, as the newest file of
        a track is while a recorder runs and for a minute after it has ended."""
        name = self.record(track, start)
        os.utime(self.root / name)
        return name

    def arrived(self):
        """The names of the recordings that the server holds."""
        store = Store(server_run.store_path(self.server_dirs))
        try:
            return sorted(found["name"] for found in store.segments("acme"))
        finally:
            store.close()

    def leave(self, *words):
        code, out, err = self.client("leave", *words)
        self.assertEqual((code, err), (0, ""))
        return out.splitlines()

    def says(self, state):
        """Write the status of a recorder that runs in this process, with both writers in
        `state`."""
        files.write_json(self.root / "status.json", {
            "written_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "pid": os.getpid(), "started": self.started,
            "video": {"state": state}, "audio": {"state": state},
            "capture": {"gate": "recording" if state == "running" else "paused", "error": ""}})

    def a_recorder_runs(self, delivers=True):
        """A recorder for the client. It stops its writers when recording is paused, and
        says so in its status. With `delivers` its upload loop runs beside it."""
        self.root.mkdir(parents=True, exist_ok=True)
        self.says("running")

        def record(stop):
            while not stop.wait(0.02):
                self.says("no_signal" if self.flag.exists() else "running")

        self.runs(record)
        if delivers:
            self.its_loop_runs()

    def its_loop_runs(self):
        """The upload loop of that recorder."""
        self.runs(lambda stop: client_run.upload_until(stop, self.client_dirs, interval=0.05,
                                                       report_every=3600.0))

    def runs(self, work):
        """Have `work(stop)` run beside the test until it ends."""
        stop = threading.Event()
        thread = threading.Thread(target=work, args=(stop,))
        thread.start()
        self.addCleanup(thread.join, 10)
        self.addCleanup(stop.set)


class WithoutARecorder(Leaving):
    def test_what_the_ring_holds_is_delivered_before_the_pairing_ends(self):
        names = sorted([self.record("v", T0), self.being_recorded("v", T0 + 300),
                        self.being_recorded("a", T0 + 300)])
        self.assertEqual(self.leave(), [FIRST, LEFT])
        self.assertEqual(self.arrived(), names)
        self.assertEqual(ring.list_segments(self.root), [], "what the server has is dropped")
        self.assertIsNone(pairing.load(self.client_dirs))
        self.assertEqual((client_cli.LEAVE_SECONDS, self.clock.waits), (30, []))

    def test_the_pass_is_that_of_a_recorder_that_has_ended_with_thirty_seconds_to_send(self):
        self.being_recorded("v", T0)
        with mock.patch.object(client_run, "deliver_the_rest") as delivers:
            self.leave()
        delivers.assert_called_once_with(self.client_dirs, budget_seconds=30)

    def test_nothing_is_said_or_asked_where_the_ring_holds_nothing_to_deliver(self):
        (self.root / self.record("v", T0)).write_bytes(b"")     # a file without a recording
        with mock.patch.object(client_run, "deliver_the_rest") as delivers:
            self.assertEqual(self.leave(), [LEFT])
        delivers.assert_not_called()

    def test_what_the_server_did_not_take_is_said_as_before(self):
        name = self.being_recorded("v", T0)
        with self.away():
            said = self.leave()
        since = time.localtime(client_run.unanswered_since(self.client_dirs, self.known))
        self.assertEqual(said, [
            FIRST, LEFT, their.NOT_TOLD.format(self.known.client),
            f"The server at {self.url} has not answered since "
            f"{time.strftime('%Y-%m-%d %H:%M', since)}.",
            f"1 recording (2.0 KB) that was not sent is still in {self.root}. `jobos client "
            "leave --delete-recordings` deletes it."])
        self.assertTrue((self.root / name).exists())
        self.assertIsNone(pairing.load(self.client_dirs))

    def test_a_pass_that_fails_in_another_way_does_not_keep_the_computer_paired(self):
        self.being_recorded("v", T0)
        for failure in (Refused(500, {"message": "the disk is full"}),
                        PermissionError(13, "in use")):
            with self.subTest(failure):
                pairing.save(self.client_dirs, self.known)
                with mock.patch.object(client_run, "deliver_the_rest", side_effect=failure):
                    said = self.leave()
                self.assertEqual(said[:2], [FIRST, LEFT])
                self.assertIsNone(pairing.load(self.client_dirs))

    def test_where_it_cannot_be_told_whether_a_recorder_runs_the_pass_is_made_here(self):
        name = self.being_recorded("v", T0)
        with mock.patch.object(autostart, "runs", side_effect=PermissionError(13, "denied")):
            self.assertEqual(self.leave(), [FIRST, LEFT])
        self.assertEqual(self.arrived(), [name])
        self.assertFalse(self.flag.exists())

    def test_deleting_the_recordings_delivers_none_of_them(self):
        self.being_recorded("v", T0)
        with mock.patch.object(client_run, "deliver_the_rest") as delivers:
            self.assertEqual(self.leave("--delete-recordings"), [LEFT])
        delivers.assert_not_called()
        self.assertEqual((self.arrived(), ring.list_segments(self.root)), ([], []))

    def test_a_computer_that_is_not_paired_delivers_nothing(self):
        self.being_recorded("v", T0)
        pairing.clear(self.client_dirs)
        with mock.patch.object(client_run, "deliver_the_rest") as delivers:
            said = self.leave()
        self.assertEqual(said[0], "This computer was not paired.")
        self.assertNotIn(FIRST, said)
        delivers.assert_not_called()


class BesideARecorder(Leaving):
    def test_the_recorder_closes_what_it_records_and_delivers_it(self):
        names = sorted([self.record("v", T0), self.being_recorded("v", T0 + 300),
                        self.being_recorded("a", T0 + 300)])
        self.a_recorder_runs()
        with mock.patch.object(client_run, "deliver_the_rest") as own_pass:
            self.assertEqual(self.leave(), [FIRST, LEFT])
        self.assertLess(len(self.clock.waits), 60, "it waits no longer than the delivery")
        own_pass.assert_not_called()
        self.assertEqual(self.arrived(), names)
        self.assertIsNone(pairing.load(self.client_dirs))
        self.assertFalse(self.flag.exists(), "the recorder is left paused")

    def leaves_under_a_pass(self, question, moment):
        """Leave while a pass of the recorder's loop is under way, and hold that nothing is in the
        standard error of the leave. The pass stands at `question` until the leave has done what
        `moment` does. The leave stands still there until the pass is over. Each is a function,
        named with what it belongs to. Returns the seconds until the loop's next pass."""
        asked, done, over, waits = threading.Event(), threading.Event(), threading.Event(), []
        asks, does, wait = getattr(*question), getattr(*moment), client_run._Loop.wait

        def asks_late(*arguments):
            asked.set()
            done.wait(30)
            return asks(*arguments)

        def does_and_stands(*arguments, **words):
            answer = does(*arguments, **words)
            done.set()
            self.assertTrue(over.wait(30), "the pass does not end")
            return answer

        def then_waits(loop, stop, seconds):
            waits.append(seconds)
            over.set()
            wait(loop, stop, seconds)

        with mock.patch.object(*question, asks_late), \
                mock.patch.object(*moment, does_and_stands), \
                mock.patch.object(client_run._Loop, "wait", then_waits):
            self.a_recorder_runs()
            self.addCleanup(done.set)
            self.assertTrue(asked.wait(30), "the loop makes no pass")
            self.assertEqual(self.leave(), [LEFT])
        return waits[0]

    def test_a_pass_under_which_the_pairing_ends_says_nothing(self):
        """The loop has read the pairing, and asks for it again once the leave has ended it."""
        self.assertEqual(self.leaves_under_a_pass((client_run, "_since"), (pairing, "clear")), 0.0)

    def test_nor_does_one_that_the_server_refuses_as_soon_as_it_is_told(self):
        """The leave tells the server before it ends the pairing here. The report of the loop comes
        in between, and the loop ends the pairing itself."""
        self.assertEqual(self.leaves_under_a_pass((client_run, "report"), (Api, "leave")), 0.0)

    def test_it_waits_thirty_seconds_at_most_and_says_what_was_not_sent(self):
        name = self.being_recorded("v", T0)
        self.a_recorder_runs(delivers=False)
        self.clock.real = 0
        said = self.leave()
        self.assertEqual(self.clock.waits, [0.5] * 60, "it looks twice a second")
        self.assertEqual(said, [
            FIRST, LEFT,
            f"1 recording (2.0 KB) that was not sent is still in {self.root}. `jobos client "
            "leave --delete-recordings` deletes it."])
        self.assertTrue((self.root / name).exists())
        self.assertFalse(self.flag.exists(), "the recorder is left paused")

    def test_a_recorder_with_nothing_to_deliver_is_neither_paused_nor_waited_for(self):
        """What a recorder is recording is in the ring from its first second on."""
        self.a_recorder_runs(delivers=False)
        touched = []
        real = type(self.flag).touch

        def touch(path, *more):
            touched.append(path)
            return real(path, *more)

        with mock.patch.object(type(self.flag), "touch", touch):
            self.assertEqual(self.leave(), [LEFT])
        self.assertNotIn(self.flag, touched)

    def test_a_pause_that_the_person_made_is_left_as_it_is(self):
        """The recorder has closed its files by then, so its loop delivers them as soon as it runs.
        Here it begins with the leave, which would find nothing to deliver otherwise."""
        self.assertEqual(self.client("pause")[0], 0)
        self.being_recorded("v", T0)
        self.a_recorder_runs(delivers=False)

        def delivers(dirs):
            self.its_loop_runs()
            return DELIVERS(dirs)

        with mock.patch.object(client_cli, "_deliver_the_last", delivers):
            self.assertEqual(self.leave(), [FIRST, LEFT])
        self.assertTrue(self.flag.exists())

    def test_a_leaving_that_is_broken_off_takes_its_pause_back(self):
        self.being_recorded("v", T0)
        self.a_recorder_runs(delivers=False)
        real, paused = client_run.unsent, []

        def unsent(dirs):
            paused.append(self.flag.exists())
            if len(paused) > 1:
                raise KeyboardInterrupt     # at the first look of the wait
            return real(dirs)

        with mock.patch.object(client_run, "unsent", unsent):
            code, _, err = self.client("leave")
        self.assertEqual((code, err), (130, "\njobos: ended by Ctrl-C, before it was done.\n"))
        self.assertEqual(paused, [False, True])
        self.assertFalse(self.flag.exists())
        self.assertEqual(pairing.load(self.client_dirs), self.known)

    def test_the_pause_ends_after_the_pairing_and_not_before(self):
        """A recorder that is allowed to record while it is still paired would go on
        recording for the pairing that is being ended."""
        self.being_recorded("v", T0)
        self.a_recorder_runs(delivers=False)
        self.clock.real = 0
        order = []
        real_clear, real_remove = pairing.clear, files.remove

        def clear(dirs):
            order.append(("the pairing ends", self.flag.exists()))
            return real_clear(dirs)

        def remove(path):
            if path == self.flag:
                order.append(("the pause ends", pairing.load(self.client_dirs) is None))
            return real_remove(path)

        with mock.patch.object(pairing, "clear", clear), \
                mock.patch.object(files, "remove", remove):
            self.leave()
        self.assertEqual(order, [("the pairing ends", True), ("the pause ends", True)])

    def test_deleting_the_recordings_pauses_nothing_and_asks_for_no_recorder(self):
        self.being_recorded("v", T0)
        self.a_recorder_runs(delivers=False)
        with mock.patch.object(autostart, "runs") as asked:
            self.assertEqual(self.leave("--delete-recordings"), [LEFT])
        asked.assert_not_called()
        self.assertFalse(self.flag.exists())
        self.assertEqual(self.arrived(), [])


class ThePassesOfAPausedRecorder(Leaving):
    """The upload loop leaves the newest file of a track alone until it has been still for a
    minute, because its writer may have it open. A recorder that has stopped its writers for
    a pause has closed it."""

    passes = 0

    def paused_since(self, seconds):
        """Make the flag of a pause that began `seconds` ago. Returns that moment, in
        nanoseconds as a file's times are kept."""
        self.flag.touch()
        began = time.time_ns() - seconds * 10 ** 9
        os.utime(self.flag, ns=(began, began))
        return began

    def waits(self, flag, status, said=5):
        """Make one pass beside a file that was written to a moment ago, with or without
        the flag of a pause that began ten seconds ago, and with what the recorder's status
        says, written `said` seconds after that moment. Whether the pass left the file
        alone."""
        for path in (self.flag, self.root / "status.json"):
            files.remove(path)
        for segment in ring.list_segments(self.root):
            files.remove(self.root / segment.name)
        self.passes += 1
        name = self.being_recorded("v", T0 + ring.PERIOD * self.passes)
        began = self.paused_since(10) if flag else time.time_ns() - 10 * 10 ** 9
        if status is not None:
            path = self.root / "status.json"
            path.write_text(json.dumps(status), encoding="utf-8")
            os.utime(path, ns=(began + said * 10 ** 9, began + said * 10 ** 9))
        loop = client_run._Loop(self.client_dirs, 15.0, 0.0)
        self.addCleanup(loop.close)
        loop.step()
        self.assertIn(loop.last.sent, ([], [name]))
        return not loop.last.sent

    def test_a_file_that_a_writer_may_have_open_is_left_for_a_minute(self):
        closed = {"video": {"state": "no_signal"}, "audio": {"state": "no_signal"}}
        self.assertFalse(self.waits(True, closed), "paused, and both writers are stopped")
        self.assertFalse(self.waits(True, {"video": {"state": "stopped"},
                                           "audio": {"state": "no_signal"}}))
        self.assertTrue(self.waits(False, closed), "a locked screen: recording may go on")
        self.assertTrue(self.waits(True, None), "no recorder says that it closed the file")
        self.assertTrue(self.waits(True, {}))
        for track in ("video", "audio"):
            for state in ("running", "idle", "waiting"):
                with self.subTest(track=track, state=state):
                    self.assertTrue(self.waits(True, dict(closed, **{track: {"state": state}})))

    def test_what_the_recorder_said_before_the_pause_began_is_not_believed(self):
        """A recorder that said that its writers are stopped, as for a locked screen, may
        have started them since. It says so only at the end of its pass."""
        closed = {"video": {"state": "no_signal"}, "audio": {"state": "no_signal"}}
        self.assertTrue(self.waits(True, closed, said=-5))
        self.assertTrue(self.waits(True, closed, said=0), "written in the same moment")
        self.assertFalse(self.waits(True, closed, said=1))

    def test_the_pass_is_told_for_how_long_a_file_has_to_be_still(self):
        self.record("v", T0)
        loop = client_run._Loop(self.client_dirs, 15.0, 0.0)
        self.addCleanup(loop.close)
        with mock.patch.object(client_run.Uploader, "run_once",
                               return_value=client_run.Pass()) as passes:
            loop.step()
            self.paused_since(10)
            self.says("no_signal")
            loop.step()
        self.assertEqual([(call.kwargs["budget_seconds"], call.kwargs["quiet"])
                          for call in passes.call_args_list],
                         [(client_run.PASS_BUDGET, ring.QUIET), (client_run.PASS_BUDGET, 0.0)])


if __name__ == "__main__":
    unittest.main()
