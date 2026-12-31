"""What is said in the call that goes on at the server's own computer, for the bot in Telegram.

The recorder knows when somebody is in a call at its computer (`jobos.client.recorder.calls`), and
writes what is heard there into the ring as it comes. Where that is the computer of the server, the
server can read it there a second later. `Listener` looks for such a call every `EVERY` seconds and
tells whoever follows it (`Follower`) that it began, what is said, and that it ended.

A call has begun once the others were heard for `SOUNDS` seconds. A program that holds the
microphone and plays nothing is no conversation, and a tone that calls the person is over sooner.

The words come from a process that hears the open recording (`jobos.server.live_hearing`). It runs
for as long as the call goes on and somebody wants its words (`Follower.wants`), and at no other
time. It has the lowest priority, asks for its room as the other passes do (`memory.Room`), and ends
with the call, with the server, and where the memory runs short.

The recordings of the same call are heard again later, whole, and what is kept is made of those. The
words from here are for the moment: they are in the memory of the server and in no record and no
log, and go when the words of that stretch are in the records, when the stretch is deleted, and when
the next call begins. While the process runs, a recording waits for half an hour before it is heard
(`transcribe.Maker`), so that a call does not pay twice at the same time.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
from bisect import insort
from pathlib import Path
from typing import Callable, Iterator, NamedTuple

import jobos
from jobos import files, paths, ring
from jobos.client import describe, pairing
from jobos.client.recorder import listening
from jobos.server import (battery, engines, live_hearing, live_model, memory, text_pass, timeline,
                          transcribe)
from jobos.server.bot.desk import attempted
from jobos.server.store import Client

log = logging.getLogger("jobos.server")

EVERY = 2.0
"""Seconds from one look for a call to the next. The recorder looks as often."""

SOUNDS = 12
"""For how many seconds the others were heard before a call has begun."""

GRACE = 10.0
"""For how many seconds the recorder may say nothing of a call before it is taken for lost."""

BACK = 30.0
"""How far back the process begins to hear where a call goes on for longer already."""

LAST = 20.0
"""How many seconds the process has for the last words after the end of a call."""

CATCH_UP = 6.0
"""How many seconds somebody waits for the words that are being spoken."""

AGAIN, TRIES = 60.0, 2
"""Seconds until a process that has failed is started once more, and how often that is done in one
call."""

LEFT = 300_000_000
"""How many bytes of memory have to be free for the process to go on. It can run for hours, and what
was free when it was started can be taken by the person's own programs since."""

KEEPS = 3 * 3600.0
"""For how many seconds after a call its words stay at the most, where the recordings of it have
none."""

THREADS = 4

DAY = 86400

PICTURE_LASTS = 30.0
"""How many seconds old a picture of the screen may be that goes to the agent as what is on it now.
The recorder decides when a picture reaches the disk. On X11, where ffmpeg writes the film in pieces
of some seconds, the newest one there is ten to sixteen seconds old, and on GNOME one second."""

ROOM = "live"
"""The name of this process in `memory.Room`."""

HEARING = "hearing the call that goes on"
"""What it does, in the sentence that says that it waits for memory."""

DURING_CALLS = ("The setting transcribe.during_calls of the server is false, so nothing is made "
                "into words while a call goes on.")

GETS_READY = "The recognizer is being loaded. The first words come in about a minute."

STILL_LOADS = "The recognizer is still being loaded."
"""The same after `live_hearing.SLOW` seconds. The computer is too slow for the call then."""


class Call(NamedTuple):
    """A call at a computer, by its own clock in whole seconds."""

    job: str
    client: str
    since: int
    ended: int | None = None

    @property
    def is_over(self) -> bool:
        return self.ended is not None

    def is_same(self, other: Call | None) -> bool:
        """Whether both are the same call, one of which may have ended since."""
        return other is not None and self[:3] == other[:3]


class Follower:
    """Whoever follows the calls. All of it is to be quick. `said` comes from another thread than
    the rest."""

    def wants(self, job: str) -> list[str] | None:
        """The names that the recognizer is to know, where somebody wants the words of a call for
        this job now, and None where nobody does."""
        return None

    def began(self, call: Call) -> None:
        """A call has begun."""

    def said(self, call: Call, turn: dict) -> None:
        """Somebody has said something, given as a turn of `transcribe.turns`."""

    def passed(self, call: Call) -> None:
        """Something of a call is not heard at once, because this computer is too slow for it."""

    def ended(self, call: Call) -> None:
        """A call is over of which `began` was called."""


def threads() -> int:
    """How many threads the recognizer has: half of the processors, `THREADS` at the most and one at
    the least. The call itself needs the others."""
    return max(1, min(THREADS, (os.cpu_count() or 1) // 2))


def start_child(work: Path, task: dict) -> subprocess.Popen:
    """Start the process that hears a call, with `task` in its working directory `work`, which is
    there."""
    files.write_json(work / "task.json", {**task, "work": str(work)})
    return _started("live_hearing", str(work / "task.json"))


def start_fetch(model: str) -> subprocess.Popen:
    """Start the process that fetches a model."""
    return _started("live_model", model)


def _started(module: str, argument: str) -> subprocess.Popen:
    """Start a module of the server as the one that makes a transcript is started, so that all that
    it starts can be ended with it (`text_pass.end_child`)."""
    environment = dict(os.environ)
    # So that it finds this JobOS also where that was not installed but is run from a directory.
    environment["PYTHONPATH"] = os.pathsep.join(filter(None, [
        str(Path(jobos.__file__).resolve().parent.parent), environment.get("PYTHONPATH")]))
    environment["OMP_NUM_THREADS"] = str(threads())
    more = ({"creationflags": transcribe.NEW_GROUP | transcribe._LOWEST} if transcribe.WINDOWS
            else {"start_new_session": True})
    return subprocess.Popen(
        [sys.executable, *(["-B"] if sys.dont_write_bytecode else []),
         "-P", "-m", f"jobos.server.{module}", argument],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        env=environment, **more)


class Sounding:
    """For how many seconds the others were heard in a call, by the size of the packets in the
    recording (`jobos.client.recorder.listening`). Nothing is decoded for it."""

    def __init__(self, where: Path, since: int):
        self._ring, self._since = where, since
        self._listening = listening.Listening(ring.PERIOD)

    def seconds(self) -> int:
        self._listening.hear(str(self._ring / segment.name) for segment
                             in ring.list_segments(self._ring) if segment.track == ring.AUDIO)
        # As there, a second whose packets all have one size was silent.
        return sum(took > listening.LOUD_BYTES and least < most
                   for second, (took, least, most) in self._listening.taken.items()
                   if second >= self._since)


class Listener:
    """The calls at the server's own computer. `store` is the server's records, `settings` its
    settings, `dirs` JobOS's directories, those of its own account, and `room` the memory that its
    passes share.

    `low` says whether the battery of this computer is to be spared (`battery.Battery.is_low`). No
    call is heard then, and one that is being heard no longer: that would go on for as long as
    people talk. The recordings of it are made into words once there is power.

    `run` is its thread. Everything else can be called from any thread."""

    def __init__(self, store, dirs: paths.Dirs, settings: dict | None = None,
                 room: memory.Room | None = None, low: Callable[[], bool] = lambda: False):
        self.follower: Follower | None = None
        self._store, self._dirs, self._settings = store, dirs, settings or {}
        self._room, self._low = room or memory.Room(), low
        self._model = live_model.Model(self._settings, start_fetch)
        self._work = dirs.state / "live"
        self._told = threading.Condition(threading.RLock())     # around all that follows
        self._call: Call | None = None          # the last one, as it is known now
        self._goes_on = False
        self._seen = 0.0                        # when the recorder last said something of it
        self._sounding: Sounding | None = None  # until it has begun
        self._turns: list[dict] = []            # what was said in it
        self._upto: float | None = None         # up to when that was heard
        self._missed = 0.0                      # seconds of talk that were passed over
        self._is_behind = False                 # something waits for a minute to be heard
        self._child: subprocess.Popen | None = None
        self._lacks = ""                        # why nothing is heard, in a sentence
        self._caught_up = 0.0                   # the last answer to the file `now`
        self._began = 0.0                       # when the process was started
        self._until = 0.0                       # when it is ended after the call
        self._not_before = 0.0                  # when one is started at the earliest
        self._tries = 0

    # What a part of the bot asks

    def now(self, job: str) -> Call | None:
        """The call that goes on at this computer, where that is recorded for the job."""
        with self._told:
            return self._call if self._goes_on and self._call.job == job else None

    def last(self, job: str) -> Call | None:
        """The call that goes on, or the last one that this server knows of."""
        with self._told:
            return self._call if self._call and self._call.job == job else None

    def turns(self, job: str) -> list[dict]:
        """What was said in that call, as turns in the order of time, as far as its words are in no
        record yet. Nothing of a stretch that was deleted is among them."""
        self._throw_away()
        with self._told:
            return list(self._turns) if self.last(job) else []

    def words(self, job: str) -> list[dict]:
        """All that was said in that call, in the order of time: what the records have of it by now,
        and what was heard since."""
        live = self.turns(job)                  # first, or a recording could come in between
        call = self.last(job)
        return sorted([*kept(self._store, call), *live], key=lambda turn: turn["start"]) \
            if call else []

    def missed(self, job: str) -> float:
        """How many seconds of talk in that call nobody heard, because this computer is too slow to
        hear everything as it comes. The recordings of it are heard whole later."""
        with self._told:
            return self._missed if self.last(job) else 0.0

    def is_behind(self, job: str) -> bool:
        """Whether something that was said in that call a minute ago is not heard yet, because this
        computer is too slow."""
        with self._told:
            return self._is_behind and self._child is not None and self.now(job) is not None

    def upto(self, job: str) -> float | None:
        """Up to when all of that call was heard, None where nothing is known of that yet. Some of
        `turns` can be from after it."""
        with self._told:
            return self._upto if self.last(job) else None

    def is_listening(self) -> bool:
        """Whether a process hears a call now."""
        with self._told:
            return self._child is not None

    def lacks(self, job: str) -> str:
        """Why the words of the call that goes on do not come, in a sentence. Empty where they
        do."""
        with self._told:
            return self._lacks if self.now(job) else ""

    def model(self, job: str) -> str:
        """What there is to say of the speech model for the calls of this job while it is not here
        (`live_model.says`). Empty where it is, and where this computer is not recorded for the
        job, whose calls nobody hears at once then."""
        if self.own(job) is None:
            return ""
        call = self._recorded(self._here())
        return self._model.told(call is not None and not call.is_over)

    def own(self, job: str) -> str | None:
        """The pairing of the server's own computer where that is recorded for the job, None
        otherwise. No other computer is heard."""
        client = self._here()
        return client.id if client is not None and client.job == job else None

    def catch_up(self, seconds: float = CATCH_UP) -> bool:
        """Have what is being spoken heard at once, and wait for it. False where that was not done
        after so many seconds, or where nothing is heard."""
        moment, until = self._store.clock(), time.monotonic() + seconds
        with self._told:
            if self._child is None or self._lacks:
                return False
            self._ask_for(moment)
            while self._caught_up < moment and self._child is not None:
                left = until - time.monotonic()
                if left <= 0:
                    return False
                self._told.wait(left)
            return self._caught_up >= moment

    # The thread

    def begin(self) -> None:
        """For a server that starts: remove what the process of an earlier one left."""
        shutil.rmtree(self._work, ignore_errors=True)

    def run(self, stop: threading.Event, every: float = EVERY) -> None:
        """Follow the calls until `stop` is set."""
        try:
            while not stop.is_set():
                attempted(self.look, "the look for a call")
                stop.wait(every)
        finally:
            self.end()

    def end(self) -> None:
        """End the process that hears and the one that fetches, and forget what was said."""
        self._model.end()
        self._end_child()
        with self._told:
            self._call, self._goes_on, self._turns, self._upto = None, False, [], None
            self._told.notify_all()

    def look(self) -> None:
        """See how the call stands, tell the follower, and look after the process."""
        if self.follower is None or not self._store.people.bots():
            self.end()
            return
        client = self._here()
        call = self._recorded(client)
        self._model.look(client is not None and self.follower.wants(client.job) is not None,
                         self._goes_on if call is None else not call.is_over)
        if call is None:
            # The recorder was stopped or paused, or its file could not be read at this moment.
            if self._goes_on and time.monotonic() - self._seen > GRACE:
                self._lose()
        else:
            self._seen = time.monotonic()
            if not call.is_same(self._call):
                self._change(call)
            if not call.is_over:
                self._goes_on = True            # also where nothing was known of it for a while
                self._go_on(call)
            elif self._goes_on:
                self._over(call)
        # The recorder can say nothing any more by the time a call has ended.
        if self._child is not None and not self._goes_on and (
                self._caught_up >= self._call.ended or time.monotonic() >= self._until):
            self._end_child()
        self._throw_away()

    def _here(self) -> Client | None:
        """The pairing under which the recorder of this account records for this server."""
        try:
            paired = pairing.load(self._dirs)
        except OSError:
            return None
        client = paired and self._store.client_by_token(paired.token)
        return client if client and client.ended_at is None else None

    def _recorded(self, client: Client | None) -> Call | None:
        """The last call at this computer, as its recorder tells it in its status. None where it
        knows of none, or where the status is older than that of a recorder which runs."""
        if client is None:
            return None
        try:
            status = files.read_json(self.ring() / "status.json")
        except OSError:
            return None
        written = describe.written(status)
        if written is None or abs(self._store.clock() - written) >= transcribe.FRESH_SECONDS:
            return None
        said = timeline.call(status.get("call"))
        return Call(client.job, client.id, said["since"], said["ended"]) if said else None

    def ring(self) -> Path:
        """Where the recorder of this computer writes."""
        return pairing.recorder_dir(self._dirs)

    def _change(self, call: Call) -> None:
        """Another call than the last one. What was said in that one goes."""
        self._end_child()
        with self._told:
            self._call, self._goes_on = call, not call.is_over
            self._turns, self._upto, self._missed, self._lacks = [], None, 0.0, ""
            self._sounding = None if call.is_over else Sounding(self.ring(), call.since)
            self._not_before, self._tries = 0.0, 0

    def _go_on(self, call: Call) -> None:
        if self._sounding is not None and self._sounding.seconds() >= SOUNDS:
            self._sounding = None
            attempted(lambda: self.follower.began(call), "the beginning of a call")
        names = self.follower.wants(call.job)
        if names is None:
            self._end_child()
            self._lacks = ""
        elif self._child is None:
            self._start(call, names)
        else:
            self._look_after()

    def _over(self, call: Call) -> None:
        with self._told:
            self._call, self._goes_on = call, False
            self._until = time.monotonic() + LAST
            if self._child is not None:
                self._ask_for(call.ended)
        if self._sounding is None:
            attempted(lambda: self.follower.ended(call), "the end of a call")

    def _lose(self) -> None:
        """Nobody knows any more whether the call goes on, and nothing of it is recorded."""
        self._end_child()
        with self._told:
            self._goes_on = False

    # The process

    def _start(self, call: Call, names: list[str]) -> None:
        """Start the process for a call, unless something stands against it. `_lacks` says then
        what."""
        if lacks := self._model.lacks(in_call=True):
            # At the first look after it has come, the process is started.
            self._lacks, self._not_before = lacks, 0.0
            return
        if time.monotonic() < self._not_before:
            return
        self._not_before = time.monotonic() + memory.LOOK
        if not engines.options(self._settings).get("during_calls", True):
            self._lacks = DURING_CALLS
            return
        lacks = (engines.choose(live_hearing.chosen(self._settings))[1]
                 or self._low() and battery.WAITS)
        free = None if lacks else self._room.takes(ROOM, engines.NEED)
        if lacks or free is not None:
            self._lacks = lacks or memory.waits(HEARING, engines.NEED, free)
            return
        # Of a call that goes on for longer nobody waits for what was said long ago, and what was
        # heard up to `_upto` is not heard again. Of what was heard after that something had been
        # left out, so it is heard anew, each turn from its beginning.
        since = max(call.since, self._store.clock() - BACK, self._upto or 0)
        for turn in reversed(self._turns):
            if turn["end"] > since:
                since = min(since, turn["start"])
        task = {"ring": str(self.ring()), "since": since, "settings": self._settings,
                "ffmpeg": transcribe.tools(self._settings)[0], "names": names}
        try:
            shutil.rmtree(self._work, ignore_errors=True)
            self._work.mkdir(parents=True)
            with memory.shortage():
                child = start_child(self._work, task)
        except (OSError, memory.Short) as error:
            self._room.gives_back(ROOM)
            self._failed(f"The process that hears a call could not be started: {error}."
                         if isinstance(error, OSError) else memory.waits(HEARING, engines.NEED),
                         memory.AFTER)
            return
        self._room.began(ROOM, child.pid)
        self._not_before, self._began = 0.0, time.monotonic()
        with self._told:
            self._child, self._lacks, self._caught_up = child, GETS_READY, 0.0
            self._is_behind = False
            self._turns = [turn for turn in self._turns if turn["end"] <= since]
        threading.Thread(target=self._read, args=(child, call), name="jobos-live",
                         daemon=True).start()
        log.info("the call at this computer since %s is heard for %s", call.since, call.job)

    def _look_after(self) -> None:
        """End the process where the memory or the battery runs short, and take note of one that has
        ended."""
        free, status = memory.free(), self._child.poll()
        if status is None:
            if free is not None and free < LEFT:
                self._end_child()
                self._failed(memory.waits(HEARING, engines.NEED), memory.AFTER)
            elif self._low():
                self._end_child()
                self._failed(battery.WAITS, battery.ASKED_SECONDS)
            elif time.monotonic() - self._began >= live_hearing.SLOW:
                self._still_loads()
            return
        said = self._lacks if self._lacks not in (GETS_READY, STILL_LOADS) else ""
        self._end_child()
        if memory.was_ended(status):
            self._failed(memory.waits(HEARING, engines.NEED), memory.AFTER)
        else:
            self._tries += 1
            self._failed(said or f"The process that hears a call has ended with status {status}.",
                         AGAIN if self._tries < TRIES else float("inf"))

    def _still_loads(self) -> None:
        """Say that this computer is too slow, where the recognizer is not loaded by now. A process
        that has none of its sound to lag behind yet does not say so itself."""
        with self._told:
            if self._lacks != GETS_READY:
                return
            self._lacks, self._is_behind = STILL_LOADS, True
        attempted(lambda: self.follower.passed(self._call), "a recognizer that is not loaded")

    def _failed(self, sentence: str, seconds: float) -> None:
        """Start no process for so many seconds. The sentence is for the person: what an engine says
        of its error can repeat what it heard, so the log does not have it."""
        self._lacks, self._not_before = sentence, time.monotonic() + seconds
        log.warning("the call at this computer is not heard now. Transcript in the bot says why")

    def _end_child(self) -> None:
        with self._told:
            child, self._child = self._child, None
            self._told.notify_all()
        if child is not None:
            text_pass.end_child(child)
            self._room.gives_back(ROOM)
            shutil.rmtree(self._work, ignore_errors=True)

    def _ask_for(self, moment: float) -> None:
        """Have the process hear at once what was said up to this moment."""
        try:
            files.write_atomic(self._work / live_hearing.NOW, repr(float(moment)))
        except OSError:
            pass                                # it says what it hears all the same, a bit later

    def _read(self, child: subprocess.Popen, call: Call) -> None:
        """Take what the process says, line by line, until it ends."""
        with child.stdout as lines:
            for line in lines:
                attempted(lambda: self._take(child, call, json.loads(line)), "a line of a call")

    def _take(self, child: subprocess.Popen, call: Call, said: dict) -> None:
        turn = said if "text" in said else None
        with self._told:
            if self._child is not child:
                return
            if turn is not None:
                insort(self._turns, turn, key=lambda one: one["start"])
            elif "upto" in said:
                self._upto = max(self._upto or 0, said["upto"])
            elif "passed" in said:
                self._missed += said["passed"][1] - said["passed"][0]
            elif "slow" in said:
                self._is_behind = said["slow"]
            elif "now" in said:
                self._caught_up = said["now"]
            elif "ready" in said:
                self._lacks, self._is_behind = "", False
            elif "error" in said:
                self._lacks = said["error"]
            self._told.notify_all()
        if turn is not None:
            attempted(lambda: self.follower.said(call, turn), "a sentence of a call")
        elif "passed" in said or said.get("slow"):
            attempted(lambda: self.follower.passed(call), "a stretch of a call that nobody hears")

    # What is not kept

    def _throw_away(self) -> None:
        """Forget what the records have by now, and what was deleted."""
        with self._told:
            call = self._call
            if not self._turns:
                return
        kept = self._store.heard.stretches(call.client, call.since)
        deleted = []
        for one in self._store.deletions(call.job):
            if one["clients"] is None or call.client in one["clients"]:
                deleted.append((one["first"], one["last"]))
            if call.client in one["removed"]:       # whole recordings, which can be more than that
                deleted.append(tuple(one["removed"][call.client]))
        late = call.is_over and self._store.clock() - call.ended > KEEPS
        with self._told:
            if call.is_same(self._call):
                self._turns = [] if late else [
                    turn for turn in self._turns
                    if not any(first <= turn["start"] < last for first, last in kept)
                    and not any(turn["start"] < last and turn["end"] > first
                                for first, last in deleted)]


class Look(NamedTuple):
    """The screen of the server's own computer as it was a moment ago."""

    jpeg: bytes
    at: float


class NoLook(Exception):
    """There is no such picture. The words say why, in a sentence for the person."""


def look(service, listener: Listener, job: str) -> Look:
    """The screen of the server's own computer as it is now, for an agent: the newest picture in the
    film that the recorder is writing. It is read there, as the sound of a call is, so the recorder
    does nothing for it. Where one is asked for what it has up to now, as `jobos.server.present`
    does, it begins another film, and on Wayland a screen at rest can hold that up for a minute.
    `service` is the server's (`jobos.server.app.Service`). Raises `NoLook`."""
    store, own = service.store, listener.own(job)
    if own is None:
        raise NoLook("Only the screen of the server's own computer can be had at once.")
    if not store.job_settings.all(job)["agent_pictures"]:
        raise NoLook("Your agent gets no pictures of the screen, by the settings of this job.")
    now = store.clock()
    for start, film in _films(service, job, own, listener.ring(), now):
        try:
            newest = timeline.newest_picture(film, service.ffmpeg)
            if newest is None:
                continue
            if start + newest < now - PICTURE_LASTS:
                break
            # From a moment before it, so that no rounding of its time leaves it out.
            jpeg = timeline.cut_frame(film, newest - 0.01, None, service.ffmpeg)
        except timeline.TimelineError as error:
            raise NoLook(f"There is no picture of the screen: {error}.") from None
        if jpeg:
            return Look(jpeg, start + newest)
    raise NoLook("There is no picture of the last half minute. Status says whether the screen is "
                 "recorded.")


def _films(service, job: str, own: str, where: Path, now: float) -> Iterator[tuple[int, Path]]:
    """When the films of the server's own computer began that can have a picture of now, and where
    they are, the newest first: the two last ones of the recorder, and the last one that arrived.
    One that has just begun has no picture on the disk for some seconds, and the one before it can
    be in the archive by then, for which the records are asked when it comes to that."""
    films = [film for film in ring.list_segments(where)
             if film.track == ring.VIDEO and film.start <= now]
    for film in reversed(films[-2:]):
        yield film.start, where / film.name
    since = int(now - ring.PERIOD - ring.LATE_SECONDS - PICTURE_LASTS)
    for film in reversed(service.store.segments(job, since, track=ring.VIDEO)):
        if film["client"] == own and film["pruned_at"] is None:
            yield film["start"], service.archive.path(job, own, film["name"])
            return


def kept(store, call: Call) -> list[dict]:
    """What the records have of the words of a call, as turns in the order of time. It is a part of
    a meeting there, or of several (`jobos.server.meetings`)."""
    turns = []
    for meeting in store.meetings(call.job, call.since - DAY, open=True):
        if meeting["client"] == call.client and meeting["end"] >= call.since:
            found = transcribe.published(store, store.path.parent, meeting, open=True)
            turns += found["turns"] if found else []
    return [turn for turn in turns if turn["end"] > call.since
            and (call.ended is None or turn["start"] < call.ended)]


def start(listener: Listener, stop: threading.Event) -> threading.Thread:
    """Follow the calls in a thread of its own. Returns it, which ends once `stop` is set and which
    the caller joins before it closes the records."""
    thread = threading.Thread(target=listener.run, args=(stop,), name="jobos-calls", daemon=True)
    thread.start()
    return thread
