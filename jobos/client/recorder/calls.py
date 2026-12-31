"""Whether a call goes on at this computer, told by the programs that use its sound.

The program in which one talks holds the microphone for as long as the call goes on and lets go of
it at the end, within a second. Silence says much less: in every third meeting nobody says a word
for a minute or longer, and then it goes on. So the recorder asks the system every `LOOK_SECONDS`
which programs listen to a microphone and which play sound (`Capture.sound_users` of the capture
modules), and `Calls` says by it since when a call goes on and when it ended. The file of the sound
is closed then, which sends the last words, and the server takes no pause for the end of a meeting
(`jobos.server.records`).

Two times are all that goes on from here. What stands for a program is compared with what stood for
it at the look before, and its name is written down nowhere. Where a feeder has the look, which is a
process of its own, it hands on what cannot be read as a name (`Handed`).
"""

from __future__ import annotations

import hmac
import math
import secrets
import threading
import time
from collections.abc import Collection, Hashable, Mapping, MutableMapping
from dataclasses import dataclass
from pathlib import Path

from jobos.client.recorder import shared

LOOK_SECONDS = 2
"""From one look to the next. The end of a call is known a few seconds after it, and that is as good
as at once: the words of the last minutes take longer to be heard."""

HOLD_SECONDS = 10
"""A program is in a call once it has held the microphone for so long. A page that asks which
microphone there is, a word that is dictated and most voice messages are shorter."""

NEITHER_SECONDS = 5
"""The call is over when its program has neither listened nor played for so long. One that changes
to another headset or connects anew is back sooner."""

QUIET_SECONDS = 45
"""A program that has let go of the microphone and plays on has ended the call when the far side was
quiet for so long since. It may have muted its person, who then hears the others: of 45 seconds in
which nobody else says a word there are few in a call to which somebody only listens."""

ALONE_SECONDS = 600
"""A program that holds the microphone and has had no sound open for so long is in no call. The
program of a call keeps its sound open while nobody speaks. A page that was left open in a room
where nobody is any more does not, nor does one that takes dictation and gave a signal once."""

PLAYS_ON_SECONDS = 120
"""And it has ended the call so long after it let go of the microphone, whatever it plays. A browser
goes on with the music of another tab, and nothing tells that from the voices of a call. Most
programs hold the microphone while their person is muted, so few mutes are taken for an end."""

STALE_SECONDS = 30
"""Where the last look is longer ago, nobody knows whether the call goes on."""

HEADSET_SECONDS = 10
"""How long a microphone over Bluetooth stays open after the last look that found another program
listening. A program can let go of its microphone while its person is muted, and the headphones are
not to change over each time."""


@dataclass
class _Use:
    """What a program has done with the sound since the look that found it at the microphone."""

    began: float                    # that look
    listened: float                 # the last one that found it at the microphone
    let_go: float | None = None     # the first one behind that: it did not listen
    first: float | None = None      # the first one that found it playing while it listened
    played: float = -math.inf       # the last one that found it playing
    still: float | None = None      # the first one behind that: it did not play

    def see(self, t: float, listens: bool, plays: bool) -> None:
        if listens:
            self.listened, self.let_go = t, None
            if plays and self.first is None:
                self.first = t
        elif self.let_go is None:
            self.let_go = t
        if plays:
            self.played, self.still = t, None
        elif self.still is None:
            self.still = t

    def is_call(self) -> bool:
        return self.first is not None and self.listened - self.began >= HOLD_SECONDS

    def idle(self) -> float | None:
        """The look that found it doing neither for the first time, None where it does something."""
        if self.let_go is None or self.still is None:
            return None
        return max(self.let_go, self.still)

    def used(self) -> float:
        """The last look that found it listening or playing."""
        return max(self.listened, self.played)

    def over(self, t: float, quiet_since: float | None) -> float | None:
        """When the call of this program ended, None while it goes on. Each stretch is counted from
        the look that found it begun: the computer can have slept since the one before."""
        if self.let_go is None:
            alone = self.still is not None and t - self.still >= ALONE_SECONDS
            return self.played if alone else None
        if (idle := self.idle()) is not None and t - idle >= NEITHER_SECONDS:
            return self.used()
        quiet = t if quiet_since is None else max(quiet_since, self.let_go)
        if t - self.let_go >= PLAYS_ON_SECONDS or t - quiet >= QUIET_SECONDS:
            return self.listened
        return None


class Calls:
    """The last call at this computer. Its moments are those of the computer's clock, in seconds
    since 1970. Calls of several programs that overlap are one."""

    def __init__(self) -> None:
        self.uses: dict[Hashable, _Use] = {}    # the programs that listen or are in a call
        self.at = -math.inf                     # the last look
        self.since: float | None = None         # when the last call began, None where none is known
        self.ended: float | None = None         # when it ended, None while it goes on
        self.latest = -math.inf                 # the latest end of one program's call

    def look(self, t: float, listening: Collection[Hashable], playing: Collection[Hashable],
             quiet_since: float | None = None) -> bool:
        """Take in which programs listen and which play at the moment `t`, and since when the far
        side has been quiet, None where it is not. Returns whether the call is over by that."""
        if t < self.at:
            self.__init__()         # the clock was set back: no time that was noted fits any more
        self.at = t
        for program in listening:
            self.uses.setdefault(program, _Use(t, t))
        for program, use in list(self.uses.items()):
            use.see(t, program in listening, program in playing)
            if not use.is_call():
                if program not in listening:
                    del self.uses[program]
            elif (end := use.over(t, quiet_since)) is not None:
                del self.uses[program]
                self.latest = max(self.latest, end)
        calls, went_on = self._calls(), self.goes_on()
        if calls and not went_on:
            self.since, self.ended = min(use.first for use in calls), None
        elif went_on and not calls:
            self.ended = self.latest
        return went_on and not calls

    def stop(self) -> None:
        """Nobody looks any more, because the sound is not recorded. A call has ended where the last
        look found its program doing neither. Of any other one nobody knows what becomes of it."""
        calls = self._calls()
        if any(use.idle() is None for use in calls):
            self.since = None
        elif calls:
            self.ended = max([self.latest, *(use.used() for use in calls)])
        self.uses = {}

    def goes_on(self) -> bool:
        return self.since is not None and self.ended is None

    def _calls(self) -> list[_Use]:
        return [use for use in self.uses.values() if use.is_call()]

    def report(self, t: float) -> dict:
        """What the status says at the moment `t` of the last call, in whole seconds: `since` when
        it goes on or went on, and when it `ended`, None while it goes on. Nothing where none is
        known."""
        if self.since is None or self.goes_on() and t - self.at > STALE_SECONDS:
            return {}
        return {"since": int(self.since), "ended": None if self.ended is None else int(self.ended)}


class Headset:
    """When a microphone that comes over Bluetooth is open.

    Headphones over Bluetooth play music well or have a microphone, and not both at once. As soon as
    any program opens their microphone the system changes them over to the sound of a telephone, and
    back when the last one has closed it. The recorder would hold it open all day. So it opens such
    a microphone only while another program listens, to this microphone or to another one: a call is
    worth more than the music beside it. Any other microphone is open for as long as the sound is
    recorded, and nobody asks here for it.
    """

    def __init__(self) -> None:
        self.at = -math.inf     # the last look that found a listener, or that could not tell

    def open(self, others: Collection[Hashable] | None, now: float) -> bool:
        """Whether it is open now. `others` are the programs that listen to a microphone by the last
        look, without those of JobOS. Where nobody can tell which do, they are None, and it is
        open. `now` is in seconds, by the same clock each time."""
        if others is None or others:
            self.at = now
        # Behind a clock that was set back no moment that was noted fits any more.
        return 0 <= now - self.at < HEADSET_SECONDS


KEEP_SECONDS = 10
"""How often a feeder writes down what it found although it is the same as before."""

FRESH_SECONDS = 20
"""The age from which on that says nothing about the present."""

WAIT_SECONDS = 0.25
"""How long the recorder waits at most until it has read that."""


class Handed:
    """What a feeder finds, on its way to the recorder: the file `front/sound.json` in the state
    directory, with who listens, who plays, and whether the microphone is open for calls alone.

    A program stands there as a digest that is made with a key. The recorder thinks the key up when
    it starts and gives it to its feeders in their environment, so a program is the same in each of
    them. Once the recorder has ended nobody has the key, and nothing tells which program it was.
    """

    FILE, KEY = "JOBOS_SOUND_USERS", "JOBOS_SOUND_KEY"

    def __init__(self, path: Path | str, key: str) -> None:
        self.path, self.key = Path(path), key
        self.written: tuple = ()        # what the file has, as this feeder wrote it
        self.at = -math.inf             # and when
        self.found: dict = {}           # what it had when this recorder read it last
        self.reads: threading.Thread | None = None      # the one that does so

    @classmethod
    def of_recorder(cls, state_dir: Path | str) -> Handed:
        return cls(Path(state_dir, "front", "sound.json"), secrets.token_hex(16))

    @classmethod
    def of_feeder(cls, env: Mapping[str, str]) -> Handed | None:
        """As the environment of a feeder says it. None for one that no recorder has started."""
        return cls(env[cls.FILE], env[cls.KEY]) if cls.FILE in env and cls.KEY in env else None

    def give(self, env: MutableMapping[str, str]) -> None:
        """Put into the environment of a feeder what `of_feeder` reads there."""
        env[self.FILE], env[self.KEY] = str(self.path), self.key

    def write(self, listening: Collection[str], playing: Collection[str],
              headset: bool = False) -> None:
        """What a look of the feeder has found, by names or paths of programs. `headset` is whether
        the microphone comes over Bluetooth and the feeder has it open for calls alone
        (`Headset`)."""
        found = (*(sorted(map(self._digest, programs)) for programs in (listening, playing)),
                 headset)
        now = time.time()
        if found == self.written and 0 <= now - self.at < KEEP_SECONDS:
            return
        try:
            shared.save(self.path, {"at": now, "listening": found[0], "playing": found[1],
                                    "headset": headset})
        except OSError:
            return      # as on Windows while the recorder reads it. The next look writes it
        self.written, self.at = found, now

    def _digest(self, program: str) -> str:
        return hmac.new(self.key.encode(), program.encode(), "sha256").hexdigest()[:16]

    def read(self) -> tuple[set[str], set[str]] | None:
        """The programs that listen and those that play, by the last look of a feeder. None where
        none was made lately."""
        try:
            left = self._left()
            return set(left["listening"]), set(left["playing"])
        except (LookupError, TypeError):
            return None

    def headset(self) -> bool:
        """Whether the microphone is open for calls alone, by the last look of a feeder."""
        try:
            return self._left().get("headset") is True
        except (LookupError, TypeError):
            return False

    def _left(self) -> dict:
        """What the file has. Raises LookupError or TypeError where it is not there, says nothing of
        the present or is damaged.

        A thread reads it, because a feeder writes it anew every few seconds. While other programs
        take every processor of a Windows computer, an open of a file that has just been written
        took up to 23 seconds, and nothing else would be done in the recorder's loop. Where the
        thread is not done within `WAIT_SECONDS`, what it read before counts."""
        if not (self.reads and self.reads.is_alive()):
            self.reads = threading.Thread(target=self._read, daemon=True)
            self.reads.start()
        self.reads.join(WAIT_SECONDS)
        left = self.found
        if not abs(time.time() - left["at"]) < FRESH_SECONDS:
            raise LookupError
        return left

    def _read(self) -> None:
        self.found = shared.read(self.path)
