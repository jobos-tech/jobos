"""Notices that nothing is recorded although the person is at the computer, and has words for it.

A recorder that has ended says nothing, and one that runs can be wrong about what it writes. So
another process looks, that of the icon (`jobos.client.icon`), and it goes by the files: whether
the recordings in the ring have grown since the look before. What the recorder says of itself is
asked for the reason alone, once it is known that nothing is written.

Time counts while the person is at the computer. Who is away, has locked the screen or lets the
computer sleep misses nothing and is told nothing. The hours below are therefore hours at the
computer too.

The watch keeps nothing on the disk. Where its process starts anew, its counts begin anew.
"""

from __future__ import annotations

import functools
import os
import re
import sys
import time
from datetime import date
from pathlib import Path
from typing import NamedTuple

from jobos import files, paths, ring
from jobos.client import deletions, describe, leave_out, pairing

LOOK_SECONDS = 15
"""How often the watch looks. Each look stands for as many seconds, however long ago the last one
was: nobody looks while the computer sleeps, and that time counts for nothing."""

AWAY_SECONDS = 600
"""Nobody is at a computer whose keys and mouse have been still for this long. It is ten minutes and
not two, because a person who listens in a call touches nothing for a while, and a call that is not
recorded is what they would miss most."""

DARK_SECONDS = 30
"""The same while the recorder says that the screen is off. Whoever switches a monitor off has touched
the computer just before and is gone. A recorder can also be wrong about it, and then the person
works on and touches the computer all the time."""

GAP_SECONDS = 300
"""After how long without a recording the person is told."""

LOST_SECONDS = 60
"""The same where the system lets JobOS record the screen no more, although it has recorded before.
As a rule nobody but the person ends that, so more patience would only make the gap longer."""

HOUR = 3600
"""After how long a pause without an end counts as forgotten, and how far apart two words of the
same kind are at least."""

HIDDEN_SECONDS = 900
"""After how long the person is told that a window of an application on the list keeps the picture
from being recorded. That is what the list is for, and not a fault. But a password manager that
stays open in a corner would cost the picture of the whole day."""

TEXT_MOST = 255
"""How many characters the text of a notification may have. A longer one would lose its end, which
says what to do. This is for the desktops of Linux, which have shown one of 253 whole."""

TEXT_MOST_ON_WINDOWS = 180
"""The same on Windows, which takes 255 characters and shows four lines of them. How much that is
depends on where they break: Windows 11 has cut one text after 206."""

TEXT_MOST_ON_A_MAC = 160
"""The same on a Mac, which gives it four lines too. macOS 27.2 has cut texts after 152 to 173
characters. It is the length of the longest text of the watch whose lines all end well."""

RECORDS = "The recorder is recording the screen and the sound."
"""What `describe.lines` says of a recorder by whose own account nothing is missing."""

START = "Choose Start recording in the menu of the icon, or run `jobos client autostart on`."

_WITH_AN_END = re.compile("until ([0-9]+) since ([0-9]+)")
"""The text of the flag of a pause that ends by itself: when, and when it began."""


class Word(NamedTuple):
    """A notification: its title and its text."""

    title: str
    text: str


def at_the_computer(locked: bool, idle: float | None, dark: bool) -> bool:
    """Whether somebody is at the computer: its screen is not locked, and `idle`, the seconds since
    the last key or movement of the mouse, are few. For a screen that is `dark` (`says_dark`) they
    are fewer. None for `idle` is a system that does not tell them, and there the screen alone
    counts."""
    if locked or idle is None:
        return not (locked or dark)
    return idle < (DARK_SECONDS if dark else AWAY_SECONDS)


def says_dark(dirs: paths.Dirs, now: float) -> bool:
    """Whether a recorder runs that says that the screen is off."""
    status = _read(_recorder_dir(dirs) / "status.json")
    capture = status.get("capture")
    return (isinstance(capture, dict) and capture.get("gate") == "dark"
            and describe.runs(status, now))


class Watch:
    """One look after the other at what is recorded on this computer (`look`)."""

    def __init__(self, dirs: paths.Dirs, system: str = sys.platform) -> None:
        self.dirs, self.system = dirs, system
        self.text_most = {"win32": TEXT_MOST_ON_WINDOWS,
                          "darwin": TEXT_MOST_ON_A_MAC}.get(system, TEXT_MOST)
        self.recordings = _Recordings()
        self.there = 0          # seconds at the computer so far, by which the hours are counted
        self.told: dict[str, int] = {}      # when each kind of word was last said, by these seconds
        self.missing = {ring.VIDEO: _Stretch(GAP_SECONDS), ring.AUDIO: _Stretch(GAP_SECONDS)}
        self.hidden, self.still = _Stretch(HIDDEN_SECONDS), _Stretch(HOUR)
        self.still_told_on = time.localtime(0)[:3]  # the day of the last word of a pause
        self.picture_at: float | None = None        # the last look at which there was a picture
        self.pause: tuple[int, int] | None = None   # the one in force: its end and its length
        self.over: int | None = None                # the length of one whose end is not said yet
        self.full = False       # whether the last word of a gap was that the disk lacks room
        self.gone: tuple[str, ...] = ()             # what was missing at the last look
        self.before: tuple | None = None            # what the last word has changed, as it was

    def look(self, now: float, there: bool) -> Word | None:
        """What the person is to be told at the moment `now`, None for nothing. `there` is whether
        they are at the computer (`at_the_computer`). Where two things are to be said, the second
        is said at the next look."""
        seen = _Seen(self.dirs, now, there, self.recordings)
        if there:
            self.there += LOOK_SECONDS
        if not os.path.exists(pairing.paired_flag(self.dirs)):
            # Nothing is to be recorded here, and the time of that is no gap of a later pairing.
            for stretch in (*self.missing.values(), self.hidden, self.still):
                stretch.ends()
            self.pause = self.over = None
            self.full = False
            return None
        return (self._gap(seen) or self._window(seen) or self._forgotten(seen)
                or self._end_of_a_pause(seen) or self._room_again(seen))

    def take_back(self) -> None:
        """The last word was not shown to the person. What it is about is said at a later look, if
        it is still so then."""
        if self.before is not None:
            self.told, self.still_told_on, self.over, self.full, stretches = self.before
            for stretch, told in stretches:
                stretch.told = told

    def _gap(self, seen: _Seen) -> Word | None:
        """Nothing is recorded, or only the picture or only the sound, and the person has not asked
        for that. The pause of a deletion is not theirs: it takes some seconds, and one that does
        not end is a fault."""
        if seen.has_picture():
            self.picture_at = seen.now
        if seen.pause_with_an_end() or seen.whose == "" or seen.was_told_to_end():
            for stretch in self.missing.values():
                stretch.ends()
            return None
        gone = seen.missing()
        # The two writers of a recorder that begins again do not begin in one moment. Whether the
        # other one stays away shows the next look.
        begins, self.gone = len(gone) < len(self.gone), gone
        for track, stretch in self.missing.items():
            if track not in gone and seen.written:
                stretch.ends()
        if not seen.there or not gone:
            return None
        for track in gone:
            self.missing[track].goes_on()
        title, what = {
            (ring.VIDEO,): ("JobOS is not recording the picture", "No picture"),
            (ring.AUDIO,): ("JobOS is not recording the sound", "No sound"),
        }.get(gone, ("JobOS is not recording", "Nothing"))
        stretches = [self.missing[track] for track in gone]
        plain = seen.blind and gone == (ring.VIDEO,)        # its file grows all the same
        last = self.picture_at if plain else self.recordings.last(*gone)
        after = LOST_SECONDS if last is not None and seen.is_not_allowed() else GAP_SECONDS
        if begins or not any(self._is_due(stretch, title, after) for stretch in stretches):
            return None
        if last is None:
            began, there = f"{what} is recorded", ", and you are at the computer"
        else:
            began = f"{what} has been recorded since {_moment(last, seen.now)}"
            there = ", while you were at the computer"
        self._say(title, *stretches)
        self.full = describe.lack_of_room(seen.status) is not None
        return Word(title, _within(self.text_most, began, there, seen.why(plain, self.system)))

    def _window(self, seen: _Seen) -> Word | None:
        """A window of the list has kept the picture from being recorded for a long time."""
        names, since = seen.front.get("left_out"), seen.front.get("since")
        if (seen.blind or seen.front.get("how") != "plain" or not names
                or not isinstance(names, list)):
            self.hidden.ends()
            return None
        if not seen.there:
            return None
        self.hidden.goes_on()
        if self.hidden.told is not None or not self._is_due(self.hidden, "window"):
            return None
        # A program that films knows of no time before its start where it could take none over.
        lasts = max(seen.now - since if isinstance(since, (int, float)) else 0, self.hidden.lasts)
        *others, last = _some(names)
        which = (f"Windows of {', '.join(others)} and {last} can be seen. Minimize them or close "
                 "them" if others else
                 f"A window of {last} can be seen. Minimize it or close it")
        self._say("window", self.hidden)
        return Word(f"JobOS has recorded no picture for {_length(60 * round(lasts / 60))}",
                    f"{which}, and the picture goes on.")

    def _forgotten(self, seen: _Seen) -> Word | None:
        """The person has paused the recording without an end or has told the recorder to end, and
        that is long ago. It is said once more on each later day."""
        paused = seen.whose == ""
        if not paused and not seen.was_told_to_end():
            self.still.ends()
            return None
        if not seen.there:
            return None
        self.still.goes_on()
        today = time.localtime(seen.now)[:3]
        if (self.still.told is not None and today <= self.still_told_on
                or not self._is_due(self.still, "still")):
            return None
        last = self.recordings.last(ring.VIDEO, ring.AUDIO)
        began = ("Nothing is recorded." if last is None
                 else f"Nothing has been recorded since {_moment(last, seen.now)}.")
        self._say("still", self.still)
        self.still_told_on = today
        if paused:
            return Word("JobOS is still paused", f"{began} Choose Resume now in the menu of the "
                                                 "icon, or run `jobos client resume`.")
        return Word("JobOS is still stopped", f"{began} {START}")

    def _end_of_a_pause(self, seen: _Seen) -> Word | None:
        """A pause has ended by itself. It is said once something is recorded again, so that it is
        true and the person is there to read it: who has paused for something private must not be
        surprised by the end. So each end is said, also a second one within an hour."""
        if pause := seen.pause_with_an_end():
            self.pause, self.over = pause, None
            return None
        if seen.whose == "":
            self.pause = self.over = None
        elif self.pause is not None:
            until, length = self.pause
            self.pause = None
            if seen.now >= until:
                self.over = length
        if self.over is None or not any(seen.written.values()):
            return None
        self._say("again")
        length, self.over = self.over, None
        return Word("JobOS records again", f"The pause of {_length(length)} is over.")

    def _room_again(self, seen: _Seen) -> Word | None:
        """The person was told that the disk has too little room, and something is recorded again:
        what they have deleted there was enough. Whoever was not told of the one hears nothing of
        the other, so that room which comes and goes brings no more words than any other fault."""
        if not self.full or not any(seen.written.values()):
            return None
        self._say("again")
        self.full = False
        return Word("JobOS records again", "The disk has room again.")

    def _is_due(self, stretch: _Stretch, kind: str, after: int | None = None) -> bool:
        """Whether a stretch has lasted long enough to be told, which is its own number of seconds
        or `after`, and an hour has passed since it was told last. For one that was not told yet it
        is the hour since the same kind of word was said of an earlier one."""
        last = self.told.get(kind) if stretch.told is None else stretch.told
        return (stretch.lasts >= (stretch.after if after is None else after)
                and (last is None or self.there - last >= HOUR))

    def _say(self, kind: str, *stretches: _Stretch) -> None:
        """Note that these stretches are told now, by a word of this kind."""
        self.before = (dict(self.told), self.still_told_on, self.over, self.full,
                       [(stretch, stretch.told) for stretch in stretches])
        self.told[kind] = self.there
        for stretch in stretches:
            stretch.told = self.there


class _Stretch:
    """Something that goes on while the person is at the computer, and is to be told after so many
    seconds of that."""

    def __init__(self, after: int) -> None:
        self.after = after
        self.ends()

    def ends(self) -> None:
        self.lasts = 0
        self.told: int | None = None

    def goes_on(self) -> None:
        self.lasts += LOOK_SECONDS


class _Seen:
    """What one look finds on the disk."""

    def __init__(self, dirs: paths.Dirs, now: float, there: bool, recordings: _Recordings) -> None:
        self.now, self.there = now, there
        self.root = _recorder_dir(dirs)
        self.written = recordings.look(self.root)
        self.whose = _whose_pause(dirs)
        self.status = _read(self.root / "status.json")
        self.front = _front(dirs, now)
        # The film is plain, and not because a window of the list can be seen.
        self.blind = bool(self.front.get("error"))

    @functools.cached_property
    def held(self) -> bool | None:
        """Whether a recorder holds the ring, None where the lock does not tell."""
        from jobos.client.recorder import supervisor

        try:
            return supervisor.claimed(self.root)
        except OSError:
            return None

    def has_picture(self) -> bool:
        return bool(self.written.get(ring.VIDEO)) and not self.blind

    def missing(self) -> tuple[str, ...]:
        """The tracks of which nothing was recorded since the look before."""
        return tuple(track for track, written in self.written.items()
                     if not (self.has_picture() if track == ring.VIDEO else written))

    def pause_with_an_end(self) -> tuple[int, int] | None:
        """The pause that is in force and ends by itself: when, and how long it is. The flag of one
        that is over stays where no recorder removes it."""
        found = _WITH_AN_END.fullmatch(self.whose or "")
        if found is None or self.now >= int(found[1]):
            return None
        return int(found[1]), int(found[1]) - int(found[2])

    def was_told_to_end(self) -> bool:
        """Whether the last recorder has ended because it was told to. One that starts holds the
        ring before it has written a status of its own."""
        return describe._stopped(self.status) and not self.held

    def is_not_allowed(self) -> bool:
        """Whether a recorder runs that the system does not let record the screen."""
        capture = self.status.get("capture")
        return (isinstance(capture, dict) and capture.get("gate") == "consent_needed"
                and not describe.portal_is_silent(capture)
                and bool(self.held or describe.runs(self.status, self.now, self.held)))

    def why(self, plain: bool, system: str) -> str:
        """Why something is missing, and what the person can do. `plain` is whether that is a
        picture whose file grows."""
        if not self.held and not describe.runs(self.status, self.now, self.held):
            return (f"The recorder has {'ended by itself' if self.status else 'not run yet'}. "
                    f"{START}")
        if self.whose is not None:
            # Of one of the person's nobody asks here, but for one that is over by its own text
            # and is in force all the same, because the recorder is of an earlier JobOS.
            return (describe.PAUSED_FOR_A_DELETION if deletions.pauses(self.whose)
                    else describe.PAUSED)
        if plain:
            return describe.word(self.status, self.front, self.now, self.held, self.whose,
                                 system)[1]
        if (lack := describe.lack_of_room(self.status)) is not None:
            return (f"The disk {'has' if lack.free < lack.least else 'had'} less than "
                    f"{describe.size(lack.least)} free. Make more room on it, and JobOS goes on by "
                    "itself.")
        if system == "darwin" and self.is_not_allowed():
            return ("macOS does not let JobOS record the screen. Choose Allow it now in the menu "
                    "of the icon, or run `jobos client allow`.")
        if why := describe.refusal(self.status):
            return f"{why}. {describe.TRIES_AGAIN}"
        said = [RECORDS]
        if self.status and not describe._stopped(self.status):      # else it is of another one
            said = describe.lines(self.status, self.now, system, entry=True, held=self.held,
                                  paused=False)
        if said[0] == RECORDS:
            return ("The recorder runs and writes nothing. `jobos client stop` ends it, and "
                    f"`{describe.AT_LOGIN}` starts it again.")
        return " ".join(said)


class _Recordings:
    """The recordings in a ring, from one look to the next."""

    def __init__(self) -> None:
        self.root: Path | None = None
        self.found: list[ring.Segment] = []

    def look(self, root: Path) -> dict[str, bool]:
        """For the picture and the sound, whether something was written since the look before. Empty
        where there was none: at the first look, and at the first one at another ring.

        A file that has grown counts, and so does a new one. All of them are looked at and not the
        newest alone, because a clock that was set back gives the file of now an earlier name and an
        earlier time than others have. Its size counts and not its time, which Windows does not
        change for as long as a file is open. A file that holds a header and nothing else is no
        recording: a writer that gets no picture leaves one at each start.
        """
        before = {one.name: one.size for one in self.found} if root == self.root else None
        try:
            self.found = ring.list_segments(root)
        except OSError:
            self.found = []
        self.root = root
        if before is None:
            return {}
        return {track: any(one.track == track and before.get(one.name) != one.size
                           and not ring.holds_nothing(root / one.name) for one in self.found)
                for track in (ring.VIDEO, ring.AUDIO)}

    def last(self, *tracks: str) -> float | None:
        """When something was last written into a recording of these tracks, None without one."""
        return next((one.mtime for one in sorted(self.found, key=lambda one: -one.mtime)
                     if one.track in tracks and not ring.holds_nothing(self.root / one.name)), None)


def _recorder_dir(dirs: paths.Dirs) -> Path:
    """The directory in which the recorder has its recordings, its lock and its status. Where the
    system refuses the settings that name it, no recorder starts either, and nothing is written into
    the usual one."""
    try:
        return pairing.recorder_dir(dirs)
    except OSError:
        return dirs.data / "ring"


def _front(dirs: paths.Dirs, now: float) -> dict:
    """What was seen at the last look at the windows. Where the system refuses the recorder's
    settings, which can name another directory for it, it is looked for at the usual place."""
    try:
        state = leave_out.kept_in(dirs)
    except OSError:
        state = dirs.state
    return leave_out.seen_now(state, now)


def _whose_pause(dirs: paths.Dirs) -> str | None:
    """`pairing.whose_pause`. A flag that cannot be read at this moment is taken for the person's
    pause."""
    try:
        return pairing.whose_pause(dirs)
    except OSError:
        return "" if os.path.exists(pairing.paused_flag(dirs)) else None


def _read(path: Path) -> dict:
    """The JSON object in `path`, an empty one where there is none that can be read."""
    try:
        found = files.read_json(path)
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def _within(most: int, began: str, there: str, why: str) -> str:
    """What is missing and why, in `most` characters. The reason ends with what the person can do,
    so that they were at the computer (`there`) gives way to it first. Of a reason that is too long
    all the same, as with the path of a ring in it, the first sentence is said, and where the rest
    stands."""
    more = f"{why.partition('. ')[0]}. `jobos client status` says more."
    return next((text for text in (f"{began}{there}. {why}", f"{began}. {why}",
                                   f"{began}{there}. {more}", f"{began}. {more}")
                 if _size(text) <= most), f"{began}{there}. `jobos client status` says why.")


def _size(text: str) -> int:
    """How many characters a text has as Windows counts them."""
    return len(text.encode("utf-16-le")) // 2


def _some(names: list) -> list[str]:
    """The names of applications for a notification, three at the most, and each so short that the
    text has room for three on Windows."""
    short = [_short(str(name), 30) for name in names]
    return short if len(short) <= 3 else [*short[:2], f"{len(short) - 2} more"]


def _short(name: str, most: int) -> str:
    """A name in so many characters, with a sign for what is left out of it."""
    if _size(name) <= most:
        return name
    while _size(name) >= most:
        name = name[:-1]
    return name.rstrip() + "\N{HORIZONTAL ELLIPSIS}"


def _moment(at: float, now: float) -> str:
    """When something was, in one word, because a notification on a Mac has no room for more: the
    time of today or of the last half day, `yesterday`, or the day."""
    days = (date.fromtimestamp(now) - date.fromtimestamp(at)).days
    if days == 1 and now - at >= 12 * HOUR:
        return "yesterday"
    return time.strftime("%H:%M" if days <= 1 else "%Y-%m-%d", time.localtime(at))


def _length(seconds: int) -> str:
    """A length of time in the largest unit that has it whole. The two moments in the flag of a
    pause are whole seconds, so its length can be one more or less than what was asked for."""
    for unit, name in ((3600, "hour"), (60, "minute")):
        count = round(seconds / unit)
        if count and abs(seconds - count * unit) <= 1:
            break
    else:
        count, name = seconds, "second"
    return f"{count} {name}{'' if count == 1 else 's'}"
