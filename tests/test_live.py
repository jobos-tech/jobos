"""Which call the server follows at its own computer, when a process hears it, and what becomes of
its words. The process is a stand-in here, but for the last class, which has the real one hear a
recording with a recognizer that the test writes."""

import contextlib
import json
import logging
import math
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from jobos import files, ring
from jobos.client import pairing
from jobos.server import (battery, deletion, engines, hearing, live, live_hearing, live_model,
                          meetings, memory, transcribe)
from jobos.server.archive import Archive
from jobos.server.live import Call
from tests.bot_case import NOW, BotCase
from tests.test_live_hearing import FFMPEG, SILENCE, beeps, recorded

SINCE = int(NOW) - 20
"""When the call of the tests began."""


class Follower(live.Follower):
    """Notes what it is told."""

    def __init__(self):
        self.names: list[str] | None = ["Maria"]
        self.told: list[tuple] = []

    def wants(self, job):
        self.told.append(("wants", job))
        return self.names

    def began(self, call):
        self.told.append(("began", call))

    def said(self, call, turn):
        self.told.append(("said", call, turn["text"]))

    def passed(self, call):
        self.told.append(("passed", call))

    def ended(self, call):
        self.told.append(("ended", call))

    def of(self, *kinds):
        return [one for one in self.told if one[0] in kinds]


class Child:
    """Stands in the place of the process that hears. What it says goes through a real pipe."""

    pid = 4711

    def __init__(self, work, task):
        self.work, self.task = work, task
        self.status = None
        self.is_ended = False
        reads, writes = os.pipe()
        self.stdout, self._out = os.fdopen(reads, "rb"), os.fdopen(writes, "w", encoding="utf-8")

    def says(self, **what):
        self._out.write(json.dumps(what) + "\n")
        self._out.flush()

    def poll(self):
        return self.status

    def ends(self, status=None):
        """It is gone, by itself with a status or because the server has ended it."""
        self.status = self.status if status is None else status
        if not self._out.closed:
            self._out.close()


def turn(text, start, seconds=2.0, side="them"):
    return {"start": SINCE + start, "end": SINCE + start + seconds, "side": side, "text": text}


class Case(BotCase):
    """The computer of the server records for `acme`, which has a bot, and is in a call."""

    def setUp(self):
        super().setUp()
        self.client, token = self.store.pair(self.store.invite(self.job), "studio", "linux")
        pairing.save(self.dirs, pairing.Pairing("http://127.0.0.1:8760", self.client.id, token,
                                                {"slug": self.job}))
        self.ring = self.dirs.data / "ring"
        self.children: list[Child] = []
        self.heard_for = 0                      # for how many seconds the others were heard
        self.free = 8 * memory.GIGABYTE
        self.ticks = float(math.ceil(time.monotonic()))
        self.fetches: list[Child] = []          # the processes that fetch the speech model
        self.missing = None                     # the one that is not here
        self.patched(live, "start_child", self.start)
        self.patched(live, "start_fetch", self.start_fetch)
        self.patched(live_model, "missing", lambda settings: self.missing)
        self.patched(live.text_pass, "end_child", self.end)
        self.patched(live.Sounding, "seconds", lambda _: self.heard_for)
        self.patched(live.engines, "choose", lambda settings: (object(), self.lacks))
        self.patched(live.memory, "free", lambda: self.free)
        self.patched(live, "time", mock.Mock(wraps=time, monotonic=lambda: self.ticks))
        self.lacks = None
        self.follower = Follower()
        self.low = False                        # the battery
        self.listener = live.Listener(self.store, self.dirs, low=lambda: self.low)
        self.listener.follower = self.follower
        self.addCleanup(self.listener.end)
        self.call(SINCE)

    def start(self, work, task):
        self.assertTrue(work.is_dir())
        self.children.append(Child(work, task))
        return self.children[-1]

    def start_fetch(self, model):
        self.fetches.append(Child(None, model))
        return self.fetches[-1]

    def end(self, child):
        child.is_ended = True
        child.ends()

    def call(self, since=None, ended=None, at=0.0, **more):
        """What the recorder says of the call, `at` so many seconds from now."""
        said = {} if since is None else {"call": {"since": since, "ended": ended}}
        written = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.now + at))
        files.write_json(self.ring / "status.json",
                         {"written_at": written, "audio": {"state": "running"}, **said, **more})

    def look(self, seconds=2.0):
        """The next look, so many seconds after the last one."""
        self.now += seconds
        self.ticks += seconds
        call = (files.read_json(self.ring / "status.json") or {}).get("call") or {}
        self.call(call.get("since"), call.get("ended"))
        self.listener.look()

    @property
    def child(self) -> Child:
        return self.children[-1]

    def until(self, what):
        """What the process says is taken by a thread of the listener."""
        end = time.time() + 20
        while not what() and time.time() < end:
            time.sleep(0.005)
        self.assertTrue(what())

    def hears(self, *turns):
        """The process is ready and says these turns."""
        self.child.says(ready=True)
        before = len(self.follower.of("said"))
        for one in turns:
            self.child.says(**one)
        self.until(lambda: len(self.follower.of("said")) == before + len(turns))

    def texts(self):
        return [one["text"] for one in self.listener.turns(self.job)]


class WhenItListens(Case):
    def test_a_process_hears_the_call_that_goes_on(self):
        self.look()
        [child] = self.children
        self.assertEqual(self.listener.own(self.job), self.client.id)
        self.assertIsNone(self.listener.own("globex"))
        self.assertEqual(child.task, {
            "ring": str(self.ring), "since": SINCE, "settings": {}, "names": ["Maria"],
            "ffmpeg": transcribe.tools({})[0]})
        self.assertTrue(self.listener.is_listening())
        self.look()
        self.assertEqual(len(self.children), 1)

    def test_nobody_is_listened_to_without_a_call(self):
        self.call(None)
        self.look()
        self.call(SINCE, SINCE + 10)
        self.look()
        self.assertEqual((self.children, self.follower.of("began", "ended")), ([], []))
        self.assertFalse(self.listener.is_listening())

    def test_nobody_is_listened_to_without_a_bot(self):
        self.store.people.disconnect(self.job)
        with mock.patch.object(live.files, "read_json", side_effect=AssertionError("it looked")):
            self.listener.look()
        self.assertEqual((self.children, self.follower.told), ([], []))

    def test_a_bot_that_is_taken_away_in_a_call_ends_it(self):
        self.look()
        self.hears(turn("Good morning.", 1))
        self.store.people.disconnect(self.job)
        self.look()
        self.assertTrue(self.child.is_ended)
        self.assertEqual(self.texts(), [])

    def test_nobody_is_listened_to_whose_words_nobody_wants(self):
        self.follower.names = None
        self.look()
        self.assertEqual(self.children, [])
        self.follower.names = []
        self.look()
        self.assertEqual(len(self.children), 1, "somebody opened a chat")
        self.follower.names = None
        self.look()
        self.assertTrue(self.child.is_ended, "and closed it")

    def test_another_computer_and_another_job_are_not_listened_to(self):
        """What the recorder here records goes to a server that does not know this pairing."""
        pairing.save(self.dirs, pairing.Pairing("http://192.0.2.10:8760", "c_1", "another",
                                                {"slug": self.job}))
        self.look()
        self.assertEqual(self.children, [])
        self.assertIsNone(self.listener.own(self.job))

    def test_a_pairing_that_has_ended_is_none(self):
        self.store.revoke(self.client.id)
        self.look()
        self.assertEqual(self.children, [])

    def test_a_recorder_that_has_stopped_tells_of_no_call(self):
        """Its last status can say for days that a call goes on."""
        self.call(SINCE, at=-60)
        self.listener.look()
        self.assertEqual(self.children, [])

    def test_a_call_that_goes_on_for_longer_is_heard_from_now_on(self):
        self.call(int(NOW) - 900)
        self.look(0)
        self.assertEqual(self.child.task["since"], NOW - live.BACK)

    def test_the_process_has_the_threads_that_the_call_does_not_need(self):
        for processors, threads in ((None, 1), (1, 1), (2, 1), (4, 2), (8, 4), (24, 4)):
            with mock.patch.object(live.os, "cpu_count", return_value=processors):
                self.assertEqual(live.threads(), threads)


class TheEnd(Case):
    def test_the_process_ends_with_the_call(self):
        """It gets a moment for the last words, and says when it has them."""
        self.look()
        self.hears(turn("Good morning.", 1))
        self.call(SINCE, int(self.now) + 1)
        self.look()
        self.assertFalse(self.child.is_ended)
        moment = float((self.child.work / live_hearing.NOW).read_text())
        self.assertEqual(moment, self.listener.last(self.job).ended)
        self.hears(turn("Bye.", 20))
        self.child.says(now=moment)
        self.until(lambda: self.listener._caught_up == moment)
        self.look()
        self.assertTrue(self.child.is_ended)
        self.assertFalse(self.listener.is_listening())
        self.assertEqual(self.texts(), ["Good morning.", "Bye."])
        self.assertFalse(self.child.work.exists())

    def test_it_ends_also_where_it_does_not_answer(self):
        self.look()
        self.call(SINCE, int(self.now) + 1)
        self.look()
        self.look(live.LAST - 1)
        self.assertFalse(self.child.is_ended)
        self.look(1.5)
        self.assertTrue(self.child.is_ended)

    def test_and_where_the_recorder_says_nothing_any_more(self):
        """It is stopped right after the call. The words go some hours later all the same."""
        self.look()
        self.hears(turn("Good morning.", 1))
        self.call(SINCE, int(self.now) + 1)
        self.look()
        self.call(None)
        self.look(live.LAST - 1)
        self.assertFalse(self.child.is_ended)
        self.look(1.5)
        self.assertTrue(self.child.is_ended)
        self.assertEqual((self.listener.is_listening(), self.listener._room._held), (False, {}))
        self.assertEqual(len(self.listener._turns), 1)
        self.look(live.KEEPS + 10)
        self.assertEqual(self.listener._turns, [])

    def test_the_process_ends_with_the_server(self):
        self.look()
        stop = threading.Event()
        stop.set()
        self.listener.run(stop)
        self.assertTrue(self.child.is_ended)
        self.assertIsNone(self.listener.last(self.job))

    def test_a_recorder_that_is_paused_ends_it_after_a_moment(self):
        """One status that says nothing of the call is no end of it."""
        self.look()
        self.call(None)
        self.look()
        self.assertFalse(self.child.is_ended)
        self.look(live.GRACE)
        self.assertTrue(self.child.is_ended)
        self.assertIsNone(self.listener.now(self.job))
        self.assertEqual(self.follower.of("ended"), [])
        self.call(SINCE)
        self.look()
        self.assertIsNotNone(self.listener.now(self.job), "it is known again")
        self.assertEqual(len(self.children), 2)

    def test_the_next_call_gets_a_process_of_its_own(self):
        self.look()
        self.hears(turn("Good morning.", 1))
        self.call(SINCE + 60)
        self.look(70)
        self.assertEqual([child.is_ended for child in self.children], [True, False])
        self.assertEqual(self.texts(), [])
        # A line that the first one had said is read after its end.
        self.listener._take(self.children[0], Call(self.job, self.client.id, SINCE),
                            turn("Late.", 3))
        self.assertEqual(self.texts(), [])

    def test_the_memory_is_given_back(self):
        self.look()
        self.assertIn(live.ROOM, self.listener._room._held)
        self.follower.names = None
        self.look()
        self.assertEqual(self.listener._room._held, {})


class BeganAndEnded(Case):
    def test_a_call_has_begun_once_the_others_were_heard(self):
        self.look()
        self.heard_for = live.SOUNDS - 1
        self.look()
        self.assertEqual(self.follower.of("began"), [])
        self.heard_for = live.SOUNDS
        self.look()
        self.look()
        call = Call(self.job, self.client.id, SINCE)
        self.assertEqual(self.follower.of("began"), [("began", call)])
        self.assertEqual(self.listener.now(self.job), call)
        self.call(SINCE, int(self.now) + 1)
        self.look()
        self.look()
        over = call._replace(ended=int(self.now) - 3)
        self.assertEqual(self.follower.of("ended"), [("ended", over)])
        self.assertIsNone(self.listener.now(self.job))
        self.assertEqual(self.listener.last(self.job), over)

    def test_one_that_did_not_begin_does_not_end(self):
        self.look()
        self.call(SINCE, int(self.now) + 1)
        self.look()
        self.assertEqual(self.follower.of("began", "ended"), [])

    def test_that_does_not_hang_on_whether_somebody_wants_its_words(self):
        self.follower.names, self.heard_for = None, 60
        self.look()
        self.call(SINCE, int(self.now) + 1)
        self.look()
        self.assertEqual([one[0] for one in self.follower.of("began", "ended")],
                         ["began", "ended"])

    def test_a_follower_that_fails_keeps_nothing_from_going_on(self):
        self.heard_for = 60
        self.follower.began = mock.Mock(side_effect=ValueError("Maria"))
        with self.assertLogs("jobos.server.bot", logging.ERROR) as logged:
            self.look()
        self.assertNotIn("Maria", "".join(logged.output))
        self.assertTrue(self.listener.is_listening())

    def test_a_call_is_known_for_its_own_job_alone(self):
        self.look()
        self.store.add_job("globex", "Globex")
        self.assertIsNone(self.listener.now("globex"))
        self.assertIsNone(self.listener.last("globex"))
        self.assertEqual(self.listener.turns("globex"), [])


class WhatStandsAgainstIt(Case):
    def lack(self):
        return self.listener.lacks(self.job)

    def test_without_a_recognizer_it_says_what_is_missing(self):
        self.lacks = "No speech recognition is installed."
        self.look()
        self.assertEqual((self.children, self.lack()), ([], self.lacks))
        self.lacks = None
        self.look(memory.LOOK)
        self.assertEqual(len(self.children), 1)

    def test_the_setting_for_calls_holds_here_too(self):
        self.listener = live.Listener(self.store, self.dirs,
                                      {"transcribe": {"during_calls": False}})
        self.listener.follower = self.follower
        self.look()
        self.assertEqual((self.children, self.lack()), ([], live.DURING_CALLS))

    def test_it_asks_for_its_room(self):
        self.free = engines.NEED - 1
        with mock.patch.object(memory, "figures", lambda: {"MemTotal": 1}):
            self.look()
            self.assertEqual(self.children, [])
            self.assertIn("0.9 GB of it are free", self.lack())
            self.free = engines.NEED
            self.look(2)
            self.assertEqual(self.children, [], "it does not look all the time")
            self.look(memory.LOOK)
        self.assertEqual(len(self.children), 1)

    def test_it_ends_where_the_memory_runs_short(self):
        self.look()
        self.free = live.LEFT - 1
        self.look()
        self.assertTrue(self.child.is_ended)
        self.assertIn("ran out", self.lack())
        self.free = 8 * memory.GIGABYTE
        self.look(memory.AFTER - 10)
        self.assertEqual(len(self.children), 1)
        self.look(20)
        self.assertEqual(len(self.children), 2)

    def test_none_is_started_while_the_battery_is_to_be_spared(self):
        self.low = True
        self.look()
        self.assertEqual((self.children, self.lack()), ([], battery.WAITS))
        self.low = False
        self.look(memory.LOOK)
        self.assertEqual((len(self.children), self.lack()), (1, live.GETS_READY))

    def test_it_ends_where_the_battery_gets_low_in_a_call(self):
        """A call can go on for hours, and the hearing with it."""
        self.look()
        self.low = True
        self.look()
        self.assertEqual((self.child.is_ended, self.lack()), (True, battery.WAITS))
        self.low = False
        self.look(battery.ASKED_SECONDS - 4)
        self.assertEqual(len(self.children), 1)
        self.look(4)
        self.assertEqual(len(self.children), 2, "the power was plugged in")

    def test_one_that_linux_has_ended_is_no_failure(self):
        self.look()
        self.child.ends(memory.KILLED)
        with mock.patch.object(memory, "figures", lambda: {"MemTotal": 1}):
            self.look()
        self.assertIn("ran out", self.lack())

    def test_one_that_fails_is_tried_once_more_in_a_call(self):
        self.look()
        self.child.says(error="The model could not be loaded: Maria said no.")
        self.until(lambda: "Maria" in self.lack())
        self.child.ends(1)
        with self.assertLogs("jobos.server", logging.WARNING) as logged:
            self.look()
        self.assertNotIn("Maria", "".join(logged.output))
        self.assertIn("The model could not be loaded", self.lack())
        self.look(live.AGAIN)
        self.assertEqual(len(self.children), 2)
        self.child.ends(3)
        self.look()
        self.assertIn("ended with status 3", self.lack())
        self.look(3600)
        self.assertEqual(len(self.children), 2)
        self.call(int(self.now))
        self.look()
        self.assertEqual(len(self.children), 3, "the next call is another matter")

    def test_the_second_one_hears_nothing_twice(self):
        """Somebody closes a chat and opens it again. What was heard by then is not heard anew, and
        of a longer time in between no more than the last half minute is."""
        self.look()
        self.hears(turn("Good morning.", 15, 5))
        self.child.says(upto=SINCE + 20.5)
        self.until(lambda: self.listener.upto(self.job))
        for apart, since in ((2, SINCE + 20.5), (live.BACK, None)):
            self.again(apart)
            self.assertEqual(self.child.task["since"], since or self.now - live.BACK)
        self.assertEqual(self.texts(), ["Good morning."])

    def again(self, apart):
        """Somebody closes the chat, and opens it again so many seconds later."""
        self.follower.names = None
        self.look()
        self.follower.names = []
        self.look(apart)

    def test_the_second_one_hears_what_the_first_one_had_left_out(self):
        """A computer that falls behind hears the newest first. The second one goes on where
        nothing was left out, and what the first one had heard after that comes from it anew."""
        self.look()
        self.hears(turn("At first.", 2), turn("Both speak.", 8, 3.5),
                   turn("Yes.", 11, 4, side="me"), turn("Newest.", 17))
        self.child.says(upto=SINCE + 12.0)
        self.until(lambda: self.listener.upto(self.job))
        self.again(2)
        self.assertEqual(self.child.task["since"], SINCE + 8, "from the beginning of each turn")
        self.assertEqual(self.texts(), ["At first."])
        self.hears(turn("Both speak.", 8, 3.5), turn("Yes.", 11, 4, side="me"),
                   turn("Left out.", 13), turn("Newest.", 17))
        self.assertEqual(self.texts(), ["At first.", "Both speak.", "Yes.", "Left out.",
                                        "Newest."])

    def test_one_that_cannot_be_started_says_so(self):
        with mock.patch.object(live, "start_child", side_effect=OSError(8, "no such program")):
            self.look()
        self.assertIn("could not be started", self.lack())
        self.assertFalse(self.listener.is_listening())
        self.assertEqual(self.listener._room._held, {})

    def test_while_it_gets_ready_that_is_said(self):
        self.look()
        self.assertEqual(self.lack(), live.GETS_READY)
        self.child.says(ready=True)
        self.until(lambda: self.lack() == "")

    def test_one_that_is_not_ready_after_a_minute_makes_the_computer_too_slow(self):
        """Where all processors of a Windows are busy, a process of the lowest priority gets next to
        no turn, and the recognizer can be loaded for longer than the call goes on."""
        def stands():
            return (self.lack(), self.listener.is_behind(self.job),
                    len(self.follower.of("passed")))

        self.look()
        self.look(live_hearing.SLOW - 2)
        self.assertEqual(stands(), (live.GETS_READY, False, 0))
        self.look(2)
        self.assertEqual(stands(), (live.STILL_LOADS, True, 1))
        self.look(60)
        self.assertEqual(stands(), (live.STILL_LOADS, True, 1), "it is said once")
        self.child.says(ready=True)
        self.until(lambda: self.lack() == "")
        self.look(60)
        self.assertEqual(stands(), ("", False, 1), "now the process tells whether it keeps up")

    def test_nor_is_that_the_reason_why_one_has_ended(self):
        self.look()
        self.look(live_hearing.SLOW)
        self.child.ends(3)
        self.look()
        self.assertIn("ended with status 3", self.lack())


class TheWords(Case):
    def setUp(self):
        super().setUp()
        self.look()

    def test_they_come_in_the_order_of_time(self):
        self.hears(turn("Second.", 5), turn("First.", 1, side="me"), turn("Third.", 9))
        self.assertEqual(self.texts(), ["First.", "Second.", "Third."])
        call = self.listener.now(self.job)
        self.assertEqual(self.follower.of("said")[1], ("said", call, "First."))

    def test_up_to_when_they_go_is_what_the_process_says_of_it(self):
        """A computer that falls behind hears the newest first, and what was said before that
        still waits."""
        self.hears(turn("Newest.", 40))
        self.assertIsNone(self.listener.upto(self.job))
        for upto in (12.0, 18.0):
            self.child.says(upto=SINCE + upto)
            self.until(lambda: self.listener.upto(self.job) == SINCE + upto)

    def test_they_are_in_no_record_and_in_no_log(self):
        with self.assertLogs("jobos", logging.DEBUG) as logged:
            logging.getLogger("jobos").debug("the test")
            self.hears(turn("Quokka said hello.", 1))
            self.child.says(text="Quokka", start="no number")
            self.child.says(error="Quokka")
            self.until(lambda: self.listener.lacks(self.job) == "Quokka")
            self.child.ends(1)
            self.look()
        self.assertNotIn("Quokka", "".join(logged.output))
        dump = "\n".join(self.store._connection.iterdump())
        self.assertNotIn("Quokka", dump)
        for path in self.home.rglob("*"):
            if path.is_file():
                self.assertNotIn(b"Quokka", path.read_bytes(), path)

    def heard(self, start, seconds, turns=()):
        """The recording that began at this second of the call was made into words."""
        self.store.record_segment(self.client.id, self.job, ring.segment_name("a", SINCE + start),
                                  "a", SINCE + start, 1000, "0" * 64, None)
        file = {"client": self.client.id, "name": ring.segment_name("a", SINCE + start),
                "sha256": "0" * 64}
        self.assertTrue(self.store.heard.write(file, {
            "turns": list(turns), "seconds": seconds, "engine": "x", "model": None,
            "language": None}))

    def test_they_go_when_the_records_have_that_stretch(self):
        self.hears(turn("One.", 1), turn("Two.", 9), turn("Three.", 12))
        self.assertEqual(self.store.heard.stretches(self.client.id, SINCE), [])
        self.heard(0, 10.0)
        self.assertEqual(self.store.heard.stretches(self.client.id, SINCE), [(SINCE, SINCE + 10)])
        self.assertEqual(self.texts(), ["Three."])

    def test_the_records_and_the_live_words_are_one_talk(self):
        """And nothing of another computer, or of the time before the call, is in it."""
        self.hears(turn("Live.", 12))
        self.assertEqual([one["text"] for one in self.listener.words(self.job)], ["Live."])
        laptop, _ = self.store.pair(self.store.invite(self.job), "laptop", "linux")
        # A file of each computer began 200 seconds before the call, and has 205 of them.
        for client, said in ((self.client, ((10, "Before the call."), (202, "Kept."))),
                             (laptop, ((203, "Elsewhere."),))):
            name = ring.segment_name("a", SINCE - 200)
            self.store.record_segment(client.id, self.job, name, "a", SINCE - 200, 1000, "0" * 64,
                                      None)
            self.assertTrue(self.store.heard.write(
                {"client": client.id, "name": name, "sha256": "0" * 64},
                {"turns": [{"start": float(at), "end": at + 2.0, "side": "them", "text": text}
                           for at, text in said],
                 "seconds": 205.0, "engine": "x", "model": None, "language": None}))
            self.store.set_meetings(self.job, client.id, 0, [
                {"start": SINCE - 200, "end": SINCE + 300, "sound": "0" * 64, "open": True}])
        self.assertEqual([one["text"] for one in self.listener.words(self.job)],
                         ["Kept.", "Live."])

    def test_a_recording_that_was_not_heard_yet_takes_nothing(self):
        self.hears(turn("One.", 1))
        self.store.record_segment(self.client.id, self.job, ring.segment_name("a", SINCE), "a",
                                  SINCE, 1000, "0" * 64, None)
        self.assertEqual(self.texts(), ["One."])

    def test_they_go_with_what_the_person_deletes(self):
        """Also a sentence that only reaches into the stretch, and one that is said to have been
        heard after the deletion."""
        self.hears(turn("One.", 1), turn("Two.", 9, 3), turn("Three.", 14))
        self.deletes(11, 14)
        self.assertEqual(self.texts(), ["One.", "Three."])
        self.hears(turn("Late.", 12))
        self.assertEqual(self.texts(), ["One.", "Three."])

    def test_they_go_with_the_whole_recording_that_a_deletion_removes(self):
        """A recording is deleted as a whole, whatever part of it was asked for."""
        self.hears(turn("One.", 1), turn("Two.", 9), turn("Three.", 30))
        self.store.record_segment(self.client.id, self.job, ring.segment_name("a", SINCE), "a",
                                  SINCE, 1000, "0" * 64, SINCE + 20)
        self.now += 60
        self.deletes(5, 7)
        self.assertEqual(self.texts(), ["Three."])

    def test_a_deletion_on_another_computer_takes_nothing_here(self):
        other, _ = self.store.pair(self.store.invite(self.job), "laptop", "linux")
        self.hears(turn("One.", 1))
        self.deletes(0, 15, [other.id])
        self.assertEqual(self.texts(), ["One."])
        self.deletes(0, 15)
        self.assertEqual(self.texts(), [])

    def deletes(self, first, last, clients=None):
        """The owner has a stretch of the call deleted."""
        archive = Archive(self.dirs.data)
        maker = transcribe.Maker(self.store, archive, self.dirs.state, {})
        deletions = deletion.Deletions(
            self.store, archive, meetings.Pass(self.store, archive, clock=lambda: self.now,
                                               maker=maker), self.dirs.state,
            clock=lambda: self.now)
        asked = {"from": SINCE + first, "to": SINCE + last,
                 **({"clients": clients} if clients else {})}
        shown = deletions.by_owner(self.job, {**asked, "dry": True})["removed"]
        deletions.by_owner(self.job, {**asked, "within": shown or {
            "from": asked["from"], "to": asked["to"]}})

    def test_they_go_some_hours_after_the_call(self):
        """Its recordings can have been too quiet for a meeting, and are never heard then."""
        self.hears(turn("One.", 1))
        self.call(SINCE, int(self.now))
        self.look()
        self.assertEqual(self.texts(), ["One."])
        self.look(live.KEEPS + 10)
        self.assertEqual(self.texts(), [])

    def test_whoever_asks_gets_what_is_being_said_now(self):
        self.hears(turn("Good morning.", 1))
        answers = []
        thread = threading.Thread(target=lambda: answers.append(self.listener.catch_up()))
        thread.start()
        asked = self.child.work / live_hearing.NOW
        self.until(asked.exists)
        self.assertEqual(float(asked.read_text()), self.now)
        self.hears(turn("Maria, what do you think?", 18))
        self.assertEqual(answers, [])
        self.child.says(now=self.now)
        thread.join(20)
        self.assertEqual(answers, [True])

    def test_what_it_did_not_get_to_is_counted_for_this_call(self):
        self.child.says(passed=[SINCE + 1.0, SINCE + 31.5])
        self.child.says(passed=[SINCE + 40.0, SINCE + 70.0])
        self.until(lambda: self.listener.missed(self.job) == 60.5)
        self.until(lambda: len(self.follower.of("passed")) == 2)
        self.call(SINCE + 60)
        self.look(70)
        self.assertEqual(self.listener.missed(self.job), 0, "that is another call")

    def test_a_computer_that_does_not_keep_up_is_known_as_long_as_it_does_not(self):
        self.look()
        self.child.says(ready=True)
        self.assertFalse(self.listener.is_behind(self.job))
        self.child.says(slow=True)
        self.until(lambda: self.listener.is_behind(self.job))
        self.until(lambda: len(self.follower.of("passed")) == 1)
        self.assertFalse(self.listener.is_behind("globex"))
        self.child.says(slow=False)
        self.until(lambda: not self.listener.is_behind(self.job))
        self.assertEqual(len(self.follower.of("passed")), 1)
        self.child.says(slow=True)
        self.until(lambda: self.listener.is_behind(self.job))
        self.child.ends(memory.KILLED)
        with mock.patch.object(memory, "figures", lambda: {"MemTotal": 1}):
            self.look()
        self.assertFalse(self.listener.is_behind(self.job), "nobody hears it now")
        self.look(memory.AFTER)
        self.assertEqual(len(self.children), 2)
        self.assertFalse(self.listener.is_behind(self.job), "nor is the next one behind")
        self.call(SINCE + 100)
        self.look(110)
        self.assertEqual(self.listener.missed(self.job), 0)

    def test_nobody_waits_for_a_process_that_does_not_answer(self):
        self.child.says(ready=True)
        self.until(lambda: not self.listener.lacks(self.job))
        ticks = iter(range(0, 1000))
        with mock.patch.object(live.time, "monotonic", lambda: next(ticks)), \
                mock.patch.object(threading.Condition, "wait"):
            self.assertFalse(self.listener.catch_up())

    def test_nobody_waits_where_nothing_is_heard(self):
        self.assertFalse(self.listener.catch_up(), "the model is not loaded yet")
        self.follower.names = None
        self.look()
        self.assertFalse(self.listener.catch_up())

    def test_the_end_of_the_process_lets_go_of_who_waits(self):
        self.child.says(ready=True)
        self.until(lambda: not self.listener.lacks(self.job))
        answers = []
        thread = threading.Thread(target=lambda: answers.append(self.listener.catch_up(3600)))
        thread.start()
        self.until((self.child.work / live_hearing.NOW).exists)
        self.follower.names = None
        self.look()
        thread.join(20)
        self.assertEqual(answers, [False])


class TheRecordingsOfTheCall(Case):
    """They are heard later, so that a call does not pay twice while it goes on."""

    def setUp(self):
        super().setUp()
        self.listens = True
        self.begun: list[dict] = []
        self.maker = transcribe.Maker(self.store, mock.Mock(root=self.dirs.data), self.dirs.state,
                                      {}, live=lambda: self.listens)
        self.patched(transcribe.engines, "choose", lambda settings: (object(), None))
        self.patched(transcribe.Maker, "_start", lambda _, file, count: self.begun.append(file))
        self.due = {"client": "c", "name": "a", "sha256": "0", "start": int(self.now) - 600,
                    "meeting": "m", "job": self.job, "new": 1, "gave_way": 0, "seconds": 300.0}
        self.patched(hearing.Heard, "due", lambda *_, **__: self.due)
        self.patched(hearing.Heard, "begin", lambda *_: None)

    def test_a_recording_waits_while_the_call_is_heard(self):
        self.maker.tend()
        self.assertEqual(self.begun, [])
        self.listens = False
        self.maker.tend()
        self.assertEqual(self.begun, [self.due])

    def test_but_for_half_an_hour_at_the_most(self):
        self.due["start"] = int(self.now) - transcribe.LIVE_SECONDS + 1
        self.maker.tend()
        self.assertEqual(self.begun, [])
        self.now += 1
        self.maker.tend()
        self.assertEqual(self.begun, [self.due])

    def test_the_wait_is_no_trouble_that_a_person_hears_of(self):
        self.maker.tend()
        self.assertIsNone(self.store.heard.held())


@unittest.skipUnless(FFMPEG, "ffmpeg makes and reads the sound here")
class HowLongTheOthersWereHeard(unittest.TestCase):
    def test_by_the_packets_of_the_far_side(self):
        with tempfile.TemporaryDirectory() as where:
            path = Path(where, ring.segment_name("a", SINCE - 5))
            recorded(path, beeps((1, 3), (8, 14)), beeps((2, 20)), 20)
            sounding = live.Sounding(Path(where), SINCE)
            self.assertAlmostEqual(sounding.seconds(), 6, delta=1)
            self.assertAlmostEqual(sounding.seconds(), 6, delta=1)


@unittest.skipUnless(FFMPEG, "needs ffmpeg")
class TheScreenNow(Case):
    """The picture that goes with a question to the agent, out of the film that is being written."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Ten seconds of red and ten of blue, without the end that a closed film has.
        cls.film = subprocess.run(
            [shutil.which("ffmpeg"), "-v", "error", "-nostdin", "-filter_complex",
             "color=red:s=64x64:r=2:d=10[a];color=blue:s=64x64:r=2:d=10[b];[a][b]concat",
             "-c:v", "libx264", "-tune", "zerolatency", "-g", "20", "-f", "matroska",
             "-cluster_time_limit", "1000", "-"], stdout=subprocess.PIPE, check=True).stdout

    def setUp(self):
        super().setUp()
        # Without `present`, so it would be seen if the recorder was asked for anything.
        self.archive = Archive(self.dirs.data / "server")
        self.service = SimpleNamespace(store=self.store, ffmpeg=shutil.which("ffmpeg"),
                                       archive=self.archive)

    def films(self, start, data=None):
        (self.ring / ring.segment_name("v", int(NOW) + start)).write_bytes(
            self.film if data is None else data)

    def arrived(self, start, client=None):
        """A film that is closed, and has left the ring for the archive."""
        name = ring.segment_name("v", int(NOW) + start)
        client = client or self.client.id
        path = self.archive.path(self.job, client, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(self.film)
        self.store.record_segment(client, self.job, name, ring.VIDEO, int(NOW) + start,
                                  len(self.film), "0" * 64)
        return name

    def seen(self):
        """How many seconds ago the picture was, and its color."""
        look = live.look(self.service, self.listener, self.job)
        [red, _green, blue] = subprocess.run(
            [self.service.ffmpeg, "-v", "error", "-i", "-", "-vf", "scale=1:1", "-pix_fmt", "rgb24",
             "-f", "rawvideo", "-"], input=look.jpeg, stdout=subprocess.PIPE, check=True).stdout
        return round(self.now - look.at, 3), "red" if red > blue else "blue"

    def refused(self, why):
        with self.assertRaisesRegex(live.NoLook, why):
            live.look(self.service, self.listener, self.job)

    def test_it_is_the_newest_in_the_film_and_says_of_when(self):
        """The film has two pictures for each second, the last one 19.5 seconds after the first."""
        self.films(-20)
        self.assertEqual(self.seen(), (0.5, "blue"))
        self.films(-11, self.film[:3 * len(self.film) // 4])        # its first ten seconds
        self.assertEqual(self.seen(), (1.5, "red"), "the newest film")

    def test_a_film_that_reaches_the_disk_late_has_an_older_one(self):
        """As on X11, where that takes ten to sixteen seconds."""
        self.films(-35)
        self.assertEqual(self.seen(), (15.5, "blue"))

    def test_the_film_before_serves_while_the_new_one_has_no_picture(self):
        self.films(-22)
        self.films(-2, b"")
        self.assertEqual(self.seen(), (2.5, "blue"))

    def test_so_does_one_that_has_left_the_recorder_already(self):
        self.arrived(-330)
        name = self.arrived(-28)
        self.films(-2, b"")
        self.assertEqual(self.seen(), (8.5, "blue"))
        self.store.mark_pruned(self.store.segment(self.client.id, name))
        self.refused("There is no picture of the last half minute.")

    def test_the_film_of_another_computer_does_not(self):
        other, _token = self.store.pair(self.store.invite(self.job), "laptop", "linux")
        self.arrived(-27, other.id)
        self.refused("There is no picture of the last half minute.")
        self.arrived(-28)
        self.assertEqual(self.seen(), (8.5, "blue"), "its own, though the other one is newer")

    def test_an_old_picture_is_none_of_now(self):
        self.refused("There is no picture of the last half minute.")
        self.films(-49)
        self.assertEqual(self.seen(), (29.5, "blue"))
        self.now += 1
        self.refused("There is no picture of the last half minute.")

    def test_the_agent_gets_none_where_the_person_gives_none(self):
        self.films(-20)
        self.store.job_settings.change(self.job, {"agent_pictures": False}, "command")
        self.refused("gets no pictures")

    def test_no_other_computer_has_one(self):
        self.films(-20)
        self.store.revoke(self.client.id)
        self.refused("server's own computer")

    def test_without_ffmpeg_it_says_so(self):
        self.films(-20)
        self.service.ffmpeg = str(self.ring / "ffmpeg")
        self.refused("ffmpeg was not found on the server")
        self.patched(live.timeline.programs, "ffprobe_for", lambda _: str(self.ring / "ffprobe"))
        self.refused("ffprobe was not found on the server")


class TheSpeechModel(Case):
    """When the server fetches the model with which a call is heard. What the fetching itself does
    is held by `tests.test_live_model`. No call goes on when these begin."""

    def setUp(self):
        super().setUp()
        self.missing = "base"
        self.call(None)

    def here(self):
        """The model has come."""
        self.missing = None
        self.fetches[-1].ends(0)

    def test_it_is_fetched_as_soon_as_the_job_has_a_bot(self):
        self.store.people.disconnect(self.job)
        self.look()
        self.assertEqual(self.fetches, [])
        self.connect(self.job)
        self.look()
        self.assertEqual([one.task for one in self.fetches], ["base"])

    def test_nobody_fetches_it_who_wants_to_be_told_of_no_name(self):
        self.follower.names = None
        self.look()
        self.assertEqual(self.fetches, [])
        self.follower.names = []
        self.look()
        self.assertEqual(len(self.fetches), 1)

    def test_nor_does_a_server_whose_own_computer_is_not_recorded(self):
        self.store.revoke(self.client.id)
        self.look()
        self.assertEqual((self.fetches, self.listener.model(self.job)), ([], ""))

    def test_a_call_waits_for_it_and_is_heard_from_the_moment_it_is_here(self):
        self.look()
        self.call(SINCE)
        for _ in range(3):
            self.look()
        self.assertEqual((len(self.fetches), self.children), (1, []))
        self.assertIn("The server fetches the speech model for calls, about 150 MB",
                      self.listener.lacks(self.job))
        self.assertFalse(self.listener.catch_up(0))
        self.here()
        self.look()
        self.assertEqual(len(self.children), 1)
        self.child.says(ready=True)
        self.until(lambda: not self.listener.lacks(self.job))

    def test_none_begins_in_a_call(self):
        self.call(SINCE)
        self.assertIn("once this call is over", self.listener.model(self.job))
        self.look()
        (self.ring / "status.json").unlink()
        self.listener.look()
        self.assertEqual((self.fetches, self.children), ([], []), "nor while nobody can read it")
        for said in (self.listener.lacks(self.job), self.listener.model(self.job)):
            self.assertIn("Hugging Face", said)
        self.call(SINCE)
        self.look()
        self.assertIn("once this call is over", self.listener.lacks(self.job))
        self.call(SINCE, int(self.now))
        self.assertNotIn("once this call is over", self.listener.model(self.job))
        self.look()
        self.assertEqual(len(self.fetches), 1)

    def test_the_meeting_chat_of_a_call_has_it_for_the_next_one(self):
        """Somebody has closed it by the end of the call, and "Somebody said your name" is off."""
        self.call(SINCE)
        self.look()
        self.follower.names = None
        self.call(SINCE, int(self.now))
        self.look()
        self.assertEqual(len(self.fetches), 1)
        self.look()
        self.assertFalse(self.fetches[0].is_ended)

    def test_it_is_fetched_no_longer_once_the_bot_is_gone_or_the_server_ends(self):
        self.look()
        self.store.people.disconnect(self.job)
        self.look()
        self.assertTrue(self.fetches[0].is_ended)
        self.connect(self.job)
        self.call(SINCE)
        self.look()
        self.call(SINCE, int(self.now))
        self.look()
        self.assertFalse(self.fetches[1].is_ended)
        self.listener.end()
        self.assertTrue(self.fetches[1].is_ended, "also where a call has lacked it")

    def test_what_is_said_of_it_is_for_the_job_whose_computer_this_is(self):
        self.assertIn("The server fetches the speech model for calls",
                      self.listener.model(self.job))
        self.assertEqual(self.listener.model("globex"), "")
        self.missing = None
        self.assertEqual(self.listener.model(self.job), "")


class StartedOnWindows(unittest.TestCase):
    def test_it_has_a_group_of_its_own_no_window_and_the_lowest_priority(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        with mock.patch.object(transcribe, "WINDOWS", True), \
                mock.patch.object(live.subprocess, "Popen") as started:
            live.start_child(Path(directory.name), {})
            live.start_fetch("base")
        for call in started.call_args_list:
            self.assertNotIn("start_new_session", call.kwargs)
            for flag in (transcribe.NEW_GROUP, 0x08000000, 0x40):
                self.assertTrue(call.kwargs["creationflags"] & flag, hex(flag))
        self.assertEqual([call.args[0][-2] for call in started.call_args_list],
                         ["jobos.server.live_hearing", "jobos.server.live_model"])


RECOGNIZER = '''"""Prints that it heard something from the first loud sample to the last one."""
import array, json, sys, wave
with wave.open(sys.argv[1]) as sound:
    samples = array.array("h", sound.readframes(sound.getnframes()))
loud = [at for at, value in enumerate(samples) if abs(value) > 1000]
print(json.dumps([{"start": loud[0] / 16000, "end": loud[-1] / 16000, "text": "Heard."}]))
'''


@unittest.skipUnless(FFMPEG, "ffmpeg makes and reads the sound here")
class TheRealProcess(unittest.TestCase):
    """The process as the server starts it, with a recognizer that is a program of the person's."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(files.patiently, directory.cleanup)
        self.home = Path(directory.name)
        self.ring, self.work = self.home / "ring", self.home / "work"
        self.ring.mkdir()
        self.work.mkdir()
        (self.home / "recognizer.py").write_text(RECOGNIZER, encoding="utf-8")
        data = recorded(self.home / "whole.mkv", beeps((1, 8)), SILENCE, 12)
        (self.ring / ring.segment_name("a", SINCE)).write_bytes(data)
        self.child = live.start_child(self.work, {
            "ring": str(self.ring), "since": SINCE, "ffmpeg": shutil.which("ffmpeg"), "names": [],
            "settings": {"transcribe": {"engine": "command", "command": [
                sys.executable, str(self.home / "recognizer.py")]}}})
        self.addCleanup(self.child.stdout.close)
        self.addCleanup(live.text_pass.end_child, self.child)

    def said(self, key):
        """What it says next that has this key."""
        for line in self.child.stdout:
            if key in (one := json.loads(line)):
                return one
        raise AssertionError(f"it has ended and said no {key}")

    def test_it_hears_the_recording_that_is_being_written(self):
        self.assertEqual(self.said("ready"), {"ready": True})
        turn = self.said("text")
        self.assertEqual((turn["side"], turn["text"]), ("them", "Heard."))
        self.assertAlmostEqual(turn["start"] - SINCE, 1, delta=0.2)
        self.assertAlmostEqual(turn["end"] - SINCE, 8, delta=0.2)
        (self.work / live_hearing.NOW).write_text(str(SINCE + 11.0))
        self.assertEqual(self.said("now"), {"now": SINCE + 11})
        self.assertEqual({path.name for path in self.work.iterdir()}, {"task.json"})

    def test_it_ends_when_the_server_is_gone(self):
        """The server can have been killed, so nobody ends it. Its standard input is closed then."""
        self.said("ready")
        self.child.stdin.close()
        self.child.wait(30)
        self.assertNotEqual(self.child.returncode, 0)
        self.child.stdout.read()                # which ends, because nobody has it any more

    @unittest.skipUnless(Path("/proc").is_dir(), "Linux lists the programs of a session here")
    def test_it_ends_with_all_that_it_started(self):
        self.said("text")
        started = self.started()
        self.assertGreaterEqual(len(started), 3, "the process, and an ffmpeg for each side")
        live.text_pass.end_child(self.child)
        until = time.monotonic() + 20
        while self.started() and time.monotonic() < until:
            time.sleep(0.05)
        self.assertEqual(self.started(), [])

    def started(self):
        """The numbers of the programs in the session of the process that are not over."""
        found = []
        for path in Path("/proc").glob("[0-9]*/stat"):
            with contextlib.suppress(OSError):
                state, _parent, _group, session = path.read_text().rpartition(")")[2].split()[:4]
                if int(session) == self.child.pid and state != "Z":
                    found.append(int(path.parent.name))
        return found


if __name__ == "__main__":
    unittest.main()
