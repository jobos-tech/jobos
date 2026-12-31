"""Whether the others in a call have fallen silent, as the open file of the sound tells it.

The last words of a call lie in a file that stays open until its period ends, up to five minutes
later. The recorder closes that file early instead, once the far side has been quiet for a while
after talk, and has it sent.

It judges by the packets that the encoder has written. The far side is what the computer plays:
when a call was left and nothing else plays, that is digital silence, of which Opus makes packets of
one size. No program is started and nothing is decoded. On each pass of the recorder `SoundFile`
walks through what was added to the file since the pass before, and `Listening` keeps what the far
side took in each second.

What silence costs depends on what the encoder had before it. One that has begun in silence spends 3
bytes on a packet. After speech, noise and most chimes it stays in its mode for speech and spends 42
or 45, for as long as the silence lasts, also in the files after this one where the writer goes on
from file to file (`Capture.lasting`). The server finds a meeting by the bytes of the far side: a
period with six times those of a silent one has sound (`jobos.server.meetings`). Hours of such a
silence would be a meeting that does not end, and would then be taken for what silence costs, so
that no meeting is found at all. So the file is also closed for a silence that still costs, because
the next file has a new encoder.

Where the recorder knows that the call is over (`calls`), the file is closed for that, and no
silence is waited for.

Nothing here judges whether something was a meeting. That is for the server to say. A quiet that was
no end costs one or two files more, and nobody sees them.
"""

from __future__ import annotations

import os
import struct
from typing import BinaryIO, Iterable

from jobos import files, ring

LOUD_BYTES = 900
"""A second in which the far side took more than this is loud, unless all its packets have one size:
then it was silent, and the encoder in its mode for speech."""

QUIET_SECONDS = 45
"""The far side is quiet when at most `CHIME_SECONDS` of the last so many seconds were loud, and
each of them is known."""

CHIME_SECONDS = 3
"""As many loud seconds do not end a quiet: a chime, or the tone with which a call ends."""

TALK_SECONDS = 15
"""The file is closed for a quiet that follows talk: at least so many of the `TALK_WITHIN_SECONDS`
before it were loud. So a video of ten seconds closes nothing."""

TALK_WITHIN_SECONDS = 300

AGAIN_SECONDS = 60
"""How long after that close the file is closed once more, where the far side has been quiet since.
The person may have spoken on, or have said goodbye just before the first close."""

NO_HELP_SECONDS = 3600
"""How long no other new encoder is asked for where silence did not cost less with the last one. So
it is on a device whose silence is constant and not quite zero, and with a steady tone: Opus makes
packets of one size of these too, and spends as much on them with any encoder."""

EDGE_SECONDS = 10
"""No file is closed early within so many seconds of its beginning, because two files that begin in
one second have one name. Nor is one closed within so many seconds of its period's end, which closes
it anyway."""

CHANGE_SECONDS = 5
"""Up to so many seconds that are in neither of two files in a row are taken for quiet ones: the
encoder of the next file can take a while to start. Longer ones are not known."""

STALE_SECONDS = 10
"""Where the newest second in the file is further from the clock than this, nothing is known of the
present."""

ENDED_SECONDS = 5
"""A side that got nothing in more than the last so many seconds of a file, while the other one did,
has lost its input."""

NEW_ENCODER = "new encoder"
"""The close of a file for the sake of its encoder (`Listening._due`)."""

CALL_OVER = "call over"
"""The close of a file that has the end of a call in it."""

SEGMENT, INFO, TIMESTAMP_SCALE, DURATION = 0x18538067, 0x1549A966, 0x2AD7B1, 0x4489
TRACKS, TRACK_ENTRY, TRACK_NUMBER, NAME = 0x1654AE6B, 0xAE, 0xD7, 0x536E
CLUSTER, TIMESTAMP = 0x1F43B675, 0xE7
SIMPLE_BLOCK, BLOCK_GROUP, BLOCK = 0xA3, 0xA0, 0xA1
"""The identifiers of the elements of a Matroska file that matter here (RFC 9559)."""

LACING = 0x06
"""The bits in the flags of a block that say that it holds several packets."""


def _number(data: bytes, at: int, longest: int = 8) -> tuple[int, int, int] | None:
    """The number of variable length at this place of `data`: as it is written, its value, and the
    place after it. None where `data` ends inside it. Raises ValueError where there is none.

    The zero bits in front of the first one say how many bytes it has. An identifier is known as it
    is written, and a size is what follows that first one.
    """
    if at >= len(data):
        return None
    length = 9 - data[at].bit_length()
    if length > longest:
        raise ValueError(f"no number at {at}")
    after = at + length
    if after > len(data):
        return None
    written = int.from_bytes(data[at:after], "big")
    return written, written & ((1 << 7 * length) - 1), after


def length(path: str | os.PathLike) -> float | None:
    """How many seconds of recording the file at `path` says that it holds, of the picture or of the
    sound. None where it says nothing: a writer puts that into the head of the file as it closes it,
    so one that was killed has not."""
    at, unit = 0, 1_000_000
    try:
        with open(path, "rb") as file:
            data = file.read(ring.HEADER_BYTES)
        while ((identifier := _number(data, at, longest=4))
               and (size := _number(data, identifier[2]))):
            _written, size, at = size
            content = data[at:at + size]
            if identifier[0] == TIMESTAMP_SCALE:
                unit = int.from_bytes(content, "big")
            elif identifier[0] == DURATION:
                [units] = struct.unpack(">f" if size == 4 else ">d", content)
                return units * unit / 1_000_000_000
            if identifier[0] not in (SEGMENT, INFO):
                at += size
    except (OSError, ValueError, struct.error):
        pass
    return None


class SoundFile:
    """One file of the sound, read as it grows."""

    def __init__(self, path: str) -> None:
        self.path, self.name = path, os.path.basename(path)
        self.held: BinaryIO | None = None       # the file, from a call of `more` until `close`
        self.start = ring.parse_name(self.name)[1]
        self.at = 0             # how much of it was read
        self.lost = False       # whether it has something that cannot be followed
        self.scale = 1_000_000  # the nanoseconds in one unit of its times
        self.tracks: list[dict] = []
        self.cluster = 0        # the time of the cluster that is being read
        self.first: int | None = None       # the time of its first packet
        self.newest: dict[bytes, int] = {}  # the time of the newest packet of each side

    def more(self) -> list[tuple[int, int]]:
        """The second and the size of each packet of the far side that was added since the last
        call. A second is one since the epoch, by the file's name and the packet's time in it.

        The file is a row of elements: an identifier, a size, and that many bytes. The row is
        followed into those that hold the tracks and the packets, and every other element is passed
        over. One that is not all there yet is taken up by the next call. After something that
        cannot be followed the file is not read any more.
        """
        if self.lost:
            return []
        if self.held is None:
            self.held = open(self.path, "rb", buffering=0, opener=files.removable)
        self.held.seek(self.at)
        data = self.held.read()
        found: list[tuple[int, int]] = []
        at = 0
        try:
            while (after := self._element(data, at, found)) is not None:
                at = after
        except (ValueError, LookupError, TypeError):
            self.lost = True
        self.at += at
        return found

    def close(self) -> None:
        """Let go of the file. The next call of `more` opens it again and reads on."""
        if self.held:
            self.held.close()
            self.held = None

    def _element(self, data: bytes, at: int, found: list[tuple[int, int]]) -> int | None:
        """Read the element at this place of `data`. Returns the place of the next one, None where
        this one is not all there."""
        identifier = _number(data, at, longest=4)
        size = identifier and _number(data, identifier[2])
        if not size:
            return None
        identifier = identifier[0]
        written, size, body = size
        unknown = written == (1 << written.bit_length()) - 1        # the bits are all set
        if unknown and identifier not in (SEGMENT, CLUSTER):
            raise ValueError("an element of unknown size")
        if identifier == TRACK_ENTRY:
            self.tracks.append({})
        if identifier in (SEGMENT, INFO, TRACKS, TRACK_ENTRY, CLUSTER, BLOCK_GROUP):
            return body
        if body + size > len(data):
            return None
        content = data[body:body + size]
        if identifier == TIMESTAMP_SCALE:
            self.scale = int.from_bytes(content, "big")
        elif identifier in (TRACK_NUMBER, NAME):
            self.tracks[-1][identifier] = content
        elif identifier == TIMESTAMP:
            self.cluster = int.from_bytes(content, "big")
        elif identifier in (SIMPLE_BLOCK, BLOCK):
            self._block(content, found)
        return body + size

    def _block(self, content: bytes, found: list[tuple[int, int]]) -> None:
        """Take one packet: the number of its track, its time against the cluster's in two bytes,
        one byte of flags, and the packet itself. The sides are told apart by the titles that the
        writer gives the tracks, not by their order."""
        _written, number, at = _number(content, 0)
        titles = {int.from_bytes(track[TRACK_NUMBER], "big"): track[NAME] for track in self.tracks}
        side = titles[number]
        if side not in (b"far", b"near") or content[at + 2] & LACING:
            raise ValueError("a block that is not one packet of the far or the near side")
        time = self.cluster + int.from_bytes(content[at:at + 2], "big", signed=True)
        if self.first is None:
            self.first = time
        self.newest[side] = time
        if side == b"far":
            second = self.start + (time - self.first) * self.scale // 1_000_000_000
            found.append((second, len(content) - at - 3))

    def one_sided(self) -> bool:
        """Whether one side has lost its input (`ENDED_SECONDS`). ffmpeg writes on without it."""
        if self.lost or self.first is None:
            return False
        ends = [self.newest.get(side, self.first) for side in (b"far", b"near")]
        return (max(ends) - min(ends)) * self.scale > ENDED_SECONDS * 1_000_000_000


class Listening:
    """How loud the far side was in the last minutes, and whether the file of the sound is to be
    closed for its silence. `period` is the length of a file in seconds.

    With `keeps` the file that is being written stays open from one call of `hear` to the next,
    until `close`. While other programs take every processor of a Windows computer, an open of such
    a file took up to 23 seconds, and a read from one that was open already took no time. The
    uploader can remove it all the same (`files.removable`). Whoever keeps it says when to let go of
    it, because a removed file takes its room on the disk until then."""

    def __init__(self, period: int, keeps: bool = False) -> None:
        self.period, self.keeps = period, keeps
        self.file: SoundFile | None = None
        # What the far side took, by the second: its bytes, its smallest and its largest packet.
        self.taken: dict[int, tuple[int, int, int]] = {}
        self.end = 0                        # the newest second, which may not be over
        self.quiet_since: int | None = None
        self.closed_at = 0                  # when a file was last closed early
        self.helped = True                  # whether silence has cost little since the new encoder
        self.again = False                  # whether the second close of that quiet is to come
        self.ended = ""                     # this file, where one side of it has ended
        self.call_ended: float | None = None    # when the last call ended, as the recorder says it

    def hear(self, paths: Iterable[str]) -> None:
        """Read what the files of the sound have got since the last call, over a change of files as
        well. `paths` are the files of the sound in the ring. Of those that were there before the
        first call only the newest is read."""
        paths = sorted(paths)
        for path in paths if self.file else paths[-1:]:
            name = os.path.basename(path)
            if self.file and name < self.file.name:
                continue
            if self.file is None or name > self.file.name:
                self._change(SoundFile(path))
            try:
                packets = self.file.more()
            except OSError:
                self.close()        # and the next call opens it again
                continue
            for second, size in packets:
                took, least, most = self.taken.get(second, (0, size, size))
                self.taken[second] = took + size, min(least, size), max(most, size)
                self.end = max(self.end, second)
        self.ended = self.file.name if self.file and self.file.one_sided() else ""
        if not self.keeps:
            self.close()
        kept = self.end - QUIET_SECONDS - TALK_WITHIN_SECONDS
        self.taken = {second: took for second, took in self.taken.items() if second >= kept}
        if 0 < self.taken.get(self.end - 1, (0,))[0] <= LOUD_BYTES:
            self.helped = True
        if not self._quiet(self.end):
            self.quiet_since, self.again = None, False
        elif self.quiet_since is None:
            self.quiet_since = self._beginning(self.end - QUIET_SECONDS)

    def close(self) -> None:
        """Let go of the file that is open. The next call of `hear` reads on in it."""
        if self.file:
            self.file.close()

    def _change(self, file: SoundFile) -> None:
        """Go on with the next file. One that was closed in a quiet for which it was to be closed is
        as good as closed early, so that no file of silence alone is made at the end of a period.
        But the end of a period gives a writer that lasts no new encoder."""
        if self.end < file.start <= self.end + 1 + CHANGE_SECONDS:
            for second in range(self.end + 1, file.start):
                self.taken[second] = 0, 0, 0
        if (close := self._due(file.start)) != NEW_ENCODER:
            self._note(close, file.start)
        self.close()
        self.file = file

    def _loud(self, second: int) -> bool:
        took, least, most = self.taken.get(second, (0, 0, 0))
        return took > LOUD_BYTES and least < most

    def _costs(self, second: int) -> bool:
        """Whether this second was silent and took as much as a loud one all the same."""
        return self.taken[second][0] > LOUD_BYTES and not self._loud(second)

    def _quiet(self, at: int) -> bool:
        """Whether the far side was quiet in the `QUIET_SECONDS` before this second."""
        before = range(at - QUIET_SECONDS, at)
        return (all(second in self.taken for second in before)
                and sum(map(self._loud, before)) <= CHIME_SECONDS)

    def _beginning(self, second: int) -> int:
        """When the quiet began of which this second is one of the first."""
        while self._loud(second):
            second += 1
        while second - 1 in self.taken and not self._loud(second - 1):
            second -= 1
        return second

    def _due(self, at: int) -> str:
        """Which close of the file is due at this second: `CALL_OVER` where no file was closed since
        the call ended, the `first` one of a quiet after talk, the `second` one, `NEW_ENCODER` where
        the quiet still costs, whatever was heard before it, or none. The talk is counted from the
        last close on."""
        if (self.file and self.call_ended is not None
                and max(self.file.start, self.closed_at) <= self.call_ended):
            return CALL_OVER
        if not self._quiet(at):
            return ""
        if self.again:
            return "second" if at >= self.closed_at + AGAIN_SECONDS else ""
        quiet = at - QUIET_SECONDS
        talk = range(max(quiet - TALK_WITHIN_SECONDS, self.closed_at), quiet)
        if sum(map(self._loud, talk)) >= TALK_SECONDS:
            return "first"
        costs = self._costs(at - 1) and not any(map(self._loud, range(quiet, at)))
        can_help = self.helped or at >= self.closed_at + NO_HELP_SECONDS
        return NEW_ENCODER if costs and can_help else ""

    def _note(self, close: str, at: int) -> None:
        """Note that the file was closed at this second, and for which close."""
        if close:
            self.again, self.closed_at = close == "first", at
            self.helped = close != NEW_ENCODER

    def _current(self, t: float) -> bool:
        """Whether the file has the sound of the present moment."""
        return self.file is not None and abs(t - self.end) <= STALE_SECONDS

    def close_now(self, t: float) -> str | bool:
        """For which close the file is to be closed early at this moment, False where for none. It
        is taken for closed then, so the caller does it, or ends the writer altogether."""
        if (not self._current(t) or t - self.file.start < EDGE_SECONDS
                or self.period - t % self.period <= EDGE_SECONDS):
            return False
        close = self._due(self.end)
        self._note(close, int(t))
        return close or False

    def report(self, t: float) -> dict:
        """What the status says of the far side: `quiet_since`, the second since which it has been
        quiet, and None while it is not. The key is missing where that is not known."""
        if not self._current(t):
            return {}
        last = range(self.end - QUIET_SECONDS, self.end)
        if self.quiet_since is None and sum(map(self._loud, last)) <= CHIME_SECONDS:
            return {}
        return {"quiet_since": self.quiet_since}
