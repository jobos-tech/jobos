"""What holds the recognizer back: how many threads it gets, how the server knows whether somebody
is in a call at its own computer, and the setting with which nothing is heard beside a call."""

import os
import threading
import time
import unittest
from unittest import mock

from jobos import files, paths
from jobos.client import pairing
from jobos.server import run, transcribe
from tests.care_records_case import P, T0, Case
from tests.test_fast_words_child import Hearing

FAR = "http://192.0.2.10:8760"


def written_at(moment):
    """A time as a recorder writes it into its status."""
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(moment))


class OwnHome(Case):
    """A server, and a recorder of the same home, whose computer is paired with it."""

    def setUp(self):
        super().setUp()
        self.client = self.paired()
        self.dirs = self.home("own")
        self.pairs(self.client.id)

    def home(self, name):
        with mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.tmp / name)}):
            return paths.prepare(paths.dirs())

    def pairs(self, client, dirs=None):
        files.write_json(pairing.settings_file(dirs or self.dirs), {
            "server": FAR, "client": client, "token": "none", "job": {"slug": "acme"}})

    def records(self, age=3, dirs=None, **audio):
        """What the recorder says of the sound, `age` seconds ago: that it records it, unless it is
        told otherwise."""
        ring = pairing.ring_dir(dirs or self.dirs)
        ring.mkdir(parents=True, exist_ok=True)
        files.write_json(ring / "status.json", {
            "written_at": written_at(self.now - age), "video": {"state": "running"},
            "audio": {"state": "running", "alive": True, **audio}})

    def in_a_call(self):
        return transcribe.in_a_call(self.store, self.dirs)

    def goes_on(self, client, kinds="qqqqLL"):
        """Have a meeting of this client found that may still be going on."""
        self.now = T0 + len(kinds) * P + 5
        self.day(client, T0, kinds)
        self.watch.once()
        self.assertEqual([one["open"] for one in self.store.meetings("acme", open=True)
                          if one["client"] == client.id], [1])


class HowTheServerKnows(OwnHome):
    def test_the_recorder_says_whether_the_others_are_quiet(self):
        """Where it does, that alone decides, whatever the records say of a meeting."""
        for goes_on in (False, True):
            if goes_on:
                self.goes_on(self.client)
            with self.subTest(goes_on=goes_on):
                self.records(quiet_since=None)
                self.assertTrue(self.in_a_call())
                self.records(quiet_since=self.now - 50.5)
                self.assertFalse(self.in_a_call())

    def test_one_that_does_not_say_it_counts_as_in_a_call_while_a_meeting_may_go_on(self):
        self.goes_on(self.client)
        self.records()
        self.assertTrue(self.in_a_call())

    def test_one_that_does_not_say_it_counts_as_in_no_call_otherwise(self):
        """No meeting, one of another computer, one that is over, and no pairing."""
        self.records()
        self.assertFalse(self.in_a_call())
        self.goes_on(self.paired("desktop"))
        self.records()
        self.assertFalse(self.in_a_call())
        self.goes_on(self.client, "qqqqLLq")
        self.records()
        self.assertTrue(self.in_a_call())
        self.now += 600
        self.watch.once()
        self.records()
        self.assertFalse(self.in_a_call(), "it is over")
        self.now -= 600
        with self.store.transaction() as db:
            db.execute("UPDATE meetings SET open = 1")
        self.records()
        self.assertTrue(self.in_a_call())
        pairing.settings_file(self.dirs).unlink()
        self.assertFalse(self.in_a_call())

    def test_a_server_without_a_recorder_of_its_own_home_holds_nothing_back(self):
        self.goes_on(self.client)
        self.assertFalse(self.in_a_call(), "no ring")
        other = self.home("other")
        self.pairs(self.client.id, other)
        self.records(dirs=other, quiet_since=None)
        self.assertFalse(self.in_a_call(), "a recorder of another home")
        ring = pairing.ring_dir(self.dirs)
        ring.mkdir(parents=True, exist_ok=True)
        self.assertFalse(self.in_a_call(), "a ring without a status")
        for damaged in ("", "[]", "{", '"text"', "{}", '{"written_at": 5}',
                        '{"written_at": "%s"}' % written_at(self.now),
                        '{"written_at": "%s", "audio": []}' % written_at(self.now)):
            with self.subTest(damaged=damaged):
                (ring / "status.json").write_text(damaged)
                self.assertFalse(self.in_a_call())

    def test_a_status_that_the_system_refuses_holds_nothing_back(self):
        self.records(quiet_since=None)
        self.assertTrue(self.in_a_call())
        with mock.patch.object(files, "read_json", side_effect=PermissionError("refused")):
            self.assertFalse(self.in_a_call())

    def test_the_ring_that_the_recorders_settings_name_is_the_one_that_is_read(self):
        files.write_json(self.dirs.config / "recorder.json", {"root": str(self.tmp / "disk")})
        self.records(quiet_since=None)
        self.assertTrue((self.tmp / "disk" / "status.json").exists())
        self.assertTrue(self.in_a_call())

    def test_a_status_file_that_is_old_holds_nothing_back(self):
        self.now = float(T0)
        for age, called in ((0, True), (29, True), (30, False), (31, False), (3600, False),
                            (-1, True), (-30, False)):
            with self.subTest(age=age):
                self.records(age, quiet_since=None)
                self.assertEqual(self.in_a_call(), called)

    def test_sound_that_is_not_recorded_is_no_call(self):
        for state in ("no_signal", "waiting", "idle", "stopped", None):
            with self.subTest(state=state):
                self.records(quiet_since=None, state=state)
                self.assertFalse(self.in_a_call())


class Held(Hearing):
    """A maker that is told whether somebody is in a call. `self.environments` has what each child
    was given."""

    def setUp(self):
        super().setUp()
        self.called = False
        self.asked = 0
        self.environments = []
        self.another()

    def another(self, **settings):
        self.maker = self.watch.maker = transcribe.Maker(
            self.store, self.archive, self.state, {"transcribe": settings}, self.is_called)

    def is_called(self):
        self.asked += 1
        return self.called

    def start(self, command, env=None, **more):
        self.environments.append(env)
        return super().start(command, **more)

    def threads(self, processors, called):
        """How many threads a child is given on a computer with so many processors."""
        self.called = called
        self.store.heard.anew("acme", self.meeting()["id"])
        with mock.patch.object(os, "cpu_count", return_value=processors):
            self.maker.tend()
        self.maker.end()
        return self.environments[-1]["OMP_NUM_THREADS"]


class HowManyThreads(Held):
    def setUp(self):
        super().setUp()
        self.day(self.client, T0, "qqqqLLqqqq")
        self.watch.once()

    def test_a_quarter_of_the_processors_while_this_computer_plays_something(self):
        for processors, threads in ((None, "1"), (1, "1"), (2, "1"), (4, "1"), (7, "1"), (8, "2"),
                                    (12, "3"), (15, "3"), (16, "4")):
            with self.subTest(processors=processors):
                self.assertEqual(self.threads(processors, called=True), threads)

    def test_a_large_computer_gives_the_recognizer_four_threads_beside_a_call_and_no_more(self):
        for processors in (20, 24, 128):
            with self.subTest(processors=processors):
                self.assertEqual(self.threads(processors, called=True), "4")

    def test_outside_a_call_it_gets_four_threads_and_never_more_than_there_are_processors(self):
        for processors, threads in ((None, "1"), (1, "1"), (2, "2"), (3, "3"), (4, "4"), (5, "4"),
                                    (24, "4")):
            with self.subTest(processors=processors):
                self.assertEqual(self.threads(processors, called=False), threads)

    def test_the_number_is_set_whatever_the_server_was_started_with(self):
        with mock.patch.dict(os.environ, {"OMP_NUM_THREADS": "32"}):
            self.assertEqual(self.threads(24, called=True), "4")
            self.assertEqual(self.threads(2, called=False), "2")
            self.assertEqual(os.environ["OMP_NUM_THREADS"], "32")

    def test_a_maker_that_nobody_tells_of_a_call_holds_nothing_back(self):
        self.maker = self.watch.maker = transcribe.Maker(self.store, self.archive, self.state, {})
        with mock.patch.object(os, "cpu_count", return_value=8):
            self.maker.tend()
        self.assertEqual(self.environments[-1]["OMP_NUM_THREADS"], "4")


class BesideACall(Held):
    def setUp(self):
        super().setUp()
        for period, kind in enumerate("qqqLLL"):
            self.arrives(period, kind)

    def test_the_look_is_made_before_each_file_and_a_child_is_left_to_its_work(self):
        with mock.patch.object(os, "cpu_count", return_value=8):
            self.maker.tend()
            for number, called in enumerate((True, False, True), 1):
                self.assertEqual(self.asked, number)
                self.called = called
                self.maker.tend()
                self.assertEqual((self.asked, self.children[-1].returncode), (number, None))
                self.says()
                self.maker.tend()
        self.assertEqual(self.begun(), [2, 3, 4, 5])
        self.assertEqual([one["OMP_NUM_THREADS"] for one in self.environments],
                         ["4", "2", "4", "2"])

    def test_nothing_is_begun_during_a_call_where_the_setting_says_so(self):
        self.another(during_calls=False)
        self.called = True
        self.maker.tend()
        self.maker.tend()
        self.assertEqual((self.children, self.meeting()["state"]), ([], "waiting"))
        self.called = False
        self.maker.tend()
        self.assertEqual((self.begun(), self.meeting()["state"]), ([2], "running"))

    def test_a_child_is_ended_when_a_call_begins_where_the_setting_says_so(self):
        """That is no failure, and the file is the next one when the call is over."""
        self.another(during_calls=False)
        self.maker.tend()
        self.maker.tend()
        self.assertIsNone(self.children[0].returncode, "there is no call")
        self.called = True
        with self.assertLogs("jobos.server", "INFO") as logged:
            self.maker.tend()
        [line] = [record.getMessage() for record in logged.records]
        self.assertTrue(line.endswith(": ended, since a call has begun; it waits again"), line)
        self.assertEqual((self.children[0].returncode, self.maker.child), (-9, None))
        self.assertEqual((self.meeting()["state"], self.row(2)), ("waiting", None))
        self.assertEqual(list((self.state / "transcribe").iterdir()), [], "nor its copy")
        self.maker.tend()
        self.assertEqual(self.begun(), [2])
        self.called = False
        self.maker.tend()
        self.assertEqual(self.begun(), [2, 2])

    def test_what_a_child_has_heard_as_a_call_begins_is_kept(self):
        self.another(during_calls=False)
        self.maker.tend()
        self.says("two words")
        self.called = True
        self.maker.tend()
        self.assertIn("two words", str(self.row(2)["turns"]))
        self.assertEqual(self.begun(), [2])

    def test_the_two_files_of_a_meeting_are_written_beside_a_call(self):
        """They cost next to nothing."""
        self.another(during_calls=False)
        for period in (6, 7):
            self.arrives(period, "q")
        self.now += 600
        self.watch.once()
        self.hear()
        document, words = transcribe.kept(self.data, "acme", self.meeting()["id"])
        self.assertTrue(document.exists())
        self.called = True
        self.assertTrue(self.maker.forget("acme", self.meeting()["id"]))
        self.assertFalse(document.exists())
        self.maker.tend()
        self.assertTrue(document.exists() and words.exists())


class TheServer(OwnHome):
    def test_it_asks_the_recorder_of_its_own_home(self):
        made, real = [], transcribe.Maker

        def maker(*given):
            made.append((given[0], given[4]))
            looked.append(given[4]())
            return real(*given)

        looked, stop = [], threading.Event()
        stop.set()
        self.now = time.time()
        for quiet in (None, self.now):
            self.records(quiet_since=quiet)
            with mock.patch.object(transcribe, "Maker", maker):
                thread = threading.Thread(target=run.serve, args=(self.dirs, "127.0.0.1:0", stop))
                thread.start()
                thread.join(60)
            self.assertFalse(thread.is_alive())
        self.assertEqual(looked, [True, False])


if __name__ == "__main__":
    unittest.main()
