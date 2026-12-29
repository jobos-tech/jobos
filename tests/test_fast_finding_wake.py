"""A sound file that arrives wakes the pass for meetings, and so does the end of the server. A
picture does not. What the pass is woken for while somebody holds its lock waits, and is not lost.

A pass that runs here has an hour from one round to the next, so a round that comes after the first
one was called for."""

import hashlib
import http.client
import json
import queue
import threading
import unittest
from unittest import mock

from jobos import files, ring
from jobos.server import engines, meetings, run
from tests.care_records_case import MOMENT, P, T0, WAIT, Case, Doing, content
from tests.test_server_meetings import Home

HOUR = 3600

MEASURED = {"far": 60_000, "near": 60_000, "seconds": 299.0}


class TheWord(Case):
    """When the service says that a sound file has arrived."""

    def setUp(self):
        super().setUp()
        self.client = self.paired()
        self.told = []
        self.service.sound_arrived = self.is_told
        self.name = ring.segment_name(ring.AUDIO, T0)
        self.data = content(self.name)

    def is_told(self):
        """Note which recordings the records and the archive hold at that moment."""
        self.told.append([name for name in self.names(self.client)
                          if self.file(self.client, name).exists()])

    def test_it_comes_once_the_records_and_the_archive_have_the_file(self):
        self.assertEqual(self.request(self.client, self.name, self.data)[0], 201)
        self.assertEqual(self.told, [[self.name]])

    def test_a_service_that_nobody_listens_to_takes_the_file_all_the_same(self):
        del self.service.sound_arrived      # as it is before `run.serve` gives it one
        self.assertEqual(self.request(self.client, self.name, self.data)[0], 201)
        self.assertEqual(self.told, [])

    def test_a_picture_file_brings_none(self):
        self.deliver(self.client, T0)
        self.assertEqual(self.told, [])

    def test_a_piece_of_a_file_brings_none_before_the_last(self):
        digest, half = hashlib.sha256(self.data).hexdigest(), len(self.data) // 2
        for first, status, told in ((0, 202, []), (half, 201, [[self.name]])):
            piece = self.data[first:first + half]
            answer = self.service.upload(
                self.client, self.name, f"bytes {first}-{first + half - 1}/{len(self.data)}",
                digest, half, mock.Mock(read=mock.Mock(side_effect=[piece, b""])))
            self.assertEqual((answer[0], self.told), (status, told))

    def test_a_question_that_finishes_a_file_brings_one(self):
        """Every byte had arrived with a request that did not come to its end."""
        with mock.patch.object(self.store, "record_segment", side_effect=ConnectionError), \
                self.assertRaises(ConnectionError):
            self.request(self.client, self.name, self.data)
        self.assertEqual(self.told, [])
        self.assertEqual(self.question(self.client, self.name, self.data)[0], 201)
        self.assertEqual(self.told, [[self.name]])

    def test_a_file_that_is_held_already_brings_none(self):
        self.request(self.client, self.name, self.data)
        self.assertEqual(self.request(self.client, self.name, self.data)[0], 200)
        self.assertEqual(len(self.told), 1)

    def test_a_file_that_a_deletion_turns_away_brings_none(self):
        self.request(self.client, self.name, self.data, T0 + 299)
        self.delete(T0, T0 + 10)
        status, answer = self.request(self.client, self.name, self.data, T0 + 299)
        self.assertEqual((status, answer["deleted"]), (200, True))
        self.assertEqual(len(self.told), 1)


class ThePass(Case):
    """A pass that runs in a thread of its own."""

    def setUp(self):
        super().setUp()
        self.client = self.paired()
        self.may_measure = threading.Event()
        self.may_measure.set()
        self.measuring = threading.Event()
        # No transcript is made, whatever recognizer is installed where the tests run.
        for patch in (mock.patch.object(meetings, "measure", self.measure),
                      mock.patch.object(engines, "choose", return_value=(None, "There is none."))):
            patch.start()
            self.addCleanup(patch.stop)
        self.rounds = queue.Queue()
        self.stop = threading.Event()

    def measure(self, path, ffprobe):
        self.measuring.set()
        self.assertTrue(self.may_measure.wait(WAIT))
        return MEASURED

    def running(self, stop=None, every=HOUR):
        """Have the pass of the deletions run. Its first round is over, and it waits."""
        real = self.watch.once

        def once(stop=None):
            done = real(stop)
            self.rounds.put(done["measured"])
            return done

        self.watch.once = once
        passing = Doing(self.watch.run, stop or self.stop, every=every, tick=HOUR)
        self.addCleanup(passing.ended)
        self.addCleanup(self.stop.set)
        self.addCleanup(self.may_measure.set)
        self.service.sound_arrived = self.watch.wake
        self.assertEqual(self.round(), 0)
        return passing

    def round(self):
        """How many files the next round measures, once it is over."""
        return self.rounds.get(timeout=WAIT)

    def no_round(self):
        try:
            self.fail(f"a round that measured {self.rounds.get(timeout=MOMENT)}")
        except queue.Empty:
            pass

    def sound(self, period):
        self.deliver(self.client, T0 + period * P, T0 + period * P + 299, ring.AUDIO)

    def test_a_sound_file_begins_a_round_at_once_and_a_picture_none(self):
        self.running()
        self.sound(0)
        self.assertEqual(self.round(), 1)
        self.deliver(self.client, T0)
        self.no_round()
        self.sound(1)
        self.assertEqual(self.round(), 1)
        self.no_round()

    def test_the_clock_goes_on_beginning_rounds(self):
        """It alone says that a meeting is over after which nothing is recorded."""
        self.running(every=0.01)
        self.assertEqual((self.round(), self.round()), (0, 0))

    def test_what_arrives_during_a_round_is_for_one_more(self):
        self.running()
        self.may_measure.clear()
        self.sound(0)
        self.assertTrue(self.measuring.wait(WAIT))
        for period in (1, 2, 3):
            self.sound(period)
        self.may_measure.set()
        self.assertEqual((self.round(), self.round()), (1, 3))
        self.no_round()

    def test_a_wake_before_the_first_round_is_for_that_one(self):
        """The listener answers before the pass runs."""
        self.sound(0)
        self.watch.wake()
        self.watch.run(mock.Mock(**{"is_set.side_effect": [False, False, False, True, True],
                                    "wait.return_value": True}), every=HOUR, tick=0)
        self.assertEqual([row["far"] for row in self.store.sound(self.client.id, 0)], [60_000])

    def test_a_wake_during_a_deletion_waits_and_is_not_lost(self):
        """A deletion holds the lock of the pass from before the rows of the recordings go until
        the transcripts are gone. The delivery does not wait for that, and the pass does."""
        self.day(self.client, T0, "qqqqLLLqqq")
        self.running()
        self.assertEqual(self.meetings(), [(3, 8, "waiting")])
        at_work, may_end, give_up = threading.Event(), threading.Event(), self.maker.give_up
        self.addCleanup(may_end.set)

        def held(*given):
            at_work.set()
            self.assertTrue(may_end.wait(WAIT))
            return give_up(*given)

        with mock.patch.object(self.maker, "give_up", held):
            deleting = Doing(self.delete, T0 + 5 * P, T0 + 5 * P + 10)
            self.assertTrue(at_work.wait(WAIT))
            delivery = Doing(self.sound, 20)
            self.assertTrue(delivery.ended(), "the delivery waited for the deletion")
            self.assertIsNone(delivery.error)
            self.no_round()
            self.assertEqual(self.store.sound(self.client.id, T0 + 20 * P), [])
            may_end.set()
            self.assertTrue(deleting.ended())
        self.assertIsNone(deleting.error)
        self.assertEqual(self.round(), 1)
        self.assertEqual([(row["start"] - T0) // P for row in self.store.sound(self.client.id, 0)],
                         [0, 1, 2, 3, 4, 6, 7, 8, 9, 20])

    def test_a_server_that_ends_does_not_wait_for_the_tick(self):
        passing = self.running()
        self.stop.set()
        self.assertTrue(passing.ended())
        self.assertIsNone(passing.error)
        self.no_round()

    def test_an_end_that_comes_while_the_pass_takes_its_wakes_is_not_lost_either(self):
        class JustThen(threading.Event):
            """Is set once the pass has asked for it for the first time, and has woken the pass
            before that one looks at its wakes."""

            def is_set(ending):
                was = super().is_set()
                if not was:
                    ending.set()
                    self.assertTrue(self.watch._woken.wait(WAIT))
                return was

        self.assertTrue(self.running(JustThen()).ended())


class Arrivals(threading.Event):
    """The wakes of a pass, with sound files that arrive `at` these seconds of a time that goes by
    only while the pass waits. The server ends when that time is past `until`."""

    def __init__(self, at, until, stop):
        super().__init__()
        self.now, self.at, self.until, self.stop = 0.0, list(at), until, stop

    def wait(self, timeout=None):
        if self.at and self.at[0] <= self.now + timeout:
            self.now = self.at.pop(0)
            self.set()
        else:
            self.now += timeout
        if self.now > self.until:
            self.stop.set()
        return self.is_set()


class TheMaker(Case):
    """A computer that could not deliver sends its files one after the other, the oldest first. A
    transcript that is begun in between is of half a meeting, and the next file has it given up."""

    def looks(self, *arrivals, until):
        """At which seconds the pass looks after its maker, where sound files arrive at these, and
        at which it works the meetings out."""
        stop, looks, rounds = threading.Event(), [], []
        wakes = Arrivals(arrivals, until, stop)
        with mock.patch.object(self.watch, "_woken", wakes), \
                mock.patch.object(self.watch, "once", lambda stop: rounds.append(wakes.now)), \
                mock.patch.object(self.maker, "tend", lambda: looks.append(wakes.now)):
            passing = Doing(self.watch.run, stop, every=HOUR)
            ended = passing.ended()
            stop.set()
            self.assertTrue(passing.ended() and ended, "the pass did not wait for its wakes")
        self.assertIsNone(passing.error)
        return looks, rounds

    def test_it_is_looked_after_when_no_file_has_come_for_two_seconds(self):
        self.assertEqual(self.looks(5, 6, 7.5, 9, until=11),
                         ([0, 2, 4, 11], [0, 5, 6, 7.5, 9]))

    def test_files_that_come_more_slowly_do_not_keep_it_waiting(self):
        self.assertEqual(self.looks(3, 6, until=8), ([0, 2, 5, 8], [0, 3, 6]))


class TheServer(Home):
    """The two together, in a server as `jobos server run` starts it."""

    def setUp(self):
        super().setUp()
        files.write_json(self.dirs.config / "server.json", {**self.settings, "min_free_gb": 0})
        _, self.token = self.store.pair(self.store.invite("acme"), "tower", "linux")
        self.rounds, real = queue.Queue(), meetings.Pass.once

        def once(watch, stop=None):
            done = real(watch, stop)
            self.rounds.put(done["measured"])
            return done

        for name, put in (("measure", lambda path, ffprobe: MEASURED), ("EVERY", HOUR)):
            self.patched(meetings, name, put)
        self.patched(meetings.Pass, "once", once)
        stop, ready = threading.Event(), threading.Event()
        served = threading.Thread(target=run.serve, args=(self.dirs,), kwargs={
            "listen": "127.0.0.1:0", "stop": stop, "ready": ready})
        served.start()
        self.addCleanup(served.join, 2 * WAIT)
        self.addCleanup(stop.set)
        self.assertTrue(ready.wait(WAIT))
        self.port = files.read_json(self.dirs.state / "server.json")["port"]

    def patched(self, *given):
        patch = mock.patch.object(*given)
        patch.start()
        self.addCleanup(patch.stop)

    def delivered(self, track):
        name = ring.segment_name(track, T0)
        data = content(name)
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=WAIT)
        try:
            connection.request("PUT", f"/v1/segments/{name}", data, {
                "Authorization": f"Bearer {self.token}",
                "Content-Range": f"bytes 0-{len(data) - 1}/{len(data)}",
                "X-JobOS-SHA256": hashlib.sha256(data).hexdigest()})
            answer = connection.getresponse()
            self.assertEqual((answer.status, json.loads(answer.read())),
                             (201, {"complete": True, "received": len(data)}))
        finally:
            connection.close()

    def test_a_delivered_sound_file_wakes_the_pass_and_a_picture_does_not(self):
        self.assertEqual(self.rounds.get(timeout=WAIT), 0)
        self.delivered(ring.VIDEO)
        with self.assertRaises(queue.Empty):
            self.rounds.get(timeout=MOMENT)
        self.delivered(ring.AUDIO)
        self.assertEqual(self.rounds.get(timeout=WAIT), 1)


if __name__ == "__main__":
    unittest.main()
