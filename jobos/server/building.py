"""Building: a stretch of a recorded day as video files that a person can take with him.

For every picture recording of the stretch the file is made that the player plays
(`play.command`), and these pieces are joined in their order by copying. So a stretch that is
watched and its file show the same thing, and no picture is encoded anew. A second that two
recordings both hold is in the file twice, as it is played twice, and where nothing was recorded
the file has a cut. The moment that each piece shows is given with the file (`Made`).

This module is given recordings and a directory, and makes files there. It knows nothing of who
asked for them, and writes nothing down.

A picture that is copied can be cut where one of its pictures stands for itself, which is a key
frame, and nowhere else. So a file begins with the last key frame at or before its stretch, and
that moment is read from the recording before anything is built (`cut`).

The join is told how long each piece is, by the frames of its sound. An encoder of AAC puts one
frame of its own in front of the sound. A player leaves that frame out where a file begins, and
plays it as any other where a piece begins inside a file. If the next piece followed the end of
the picture, there would be a frame too much at every border, and the sound would fall behind the
picture: by 0.77 seconds after 59 borders, in Chrome and in Firefox alike. So the next piece begins
where the last frame of the sound ends. Its own first frame then follows without a gap or an
overlap, and the last picture before a border stands up to 21 milliseconds longer.

No file shows a moment from after its stretch. An encoder can store a picture ahead of those that
are shown before it, because they are made from it, and a join takes a piece in the order in which
it is stored. A cut at the end of the stretch alone let pictures from after it in: from up to 6.5
seconds after it, where the screen stood still. So the picture is joined by a list of its own,
which ends in front of the first of them. What the screen showed anew in the last moments before
the end can be missing for that, and the picture before stands until the sound is over.

A file describes its picture once, at its beginning, and copying keeps every picture as its
encoder wrote it. Where another size of the screen or another encoder comes, a new file begins
(`FORM`).

A paired computer decides what bytes an archived file holds. Every one is therefore given to a
program as Matroska and as an input of its own (`archive.ffmpeg_input`), for a look into it as for
a piece. The only lists of files that are written for ffmpeg to follow are the two of a join. They
name pieces that were made here a moment before, by names that were given here.

A build runs ffmpeg for minutes in a server that goes on recording beside it. So no program of a
build may outlast it, fill the disk or keep it waiting. Every one is started by one function,
which ends it with the build (`worked`).
"""

from __future__ import annotations

import contextlib
import itertools
import json
import logging
import math
import os
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from jobos import programs, ring, talk
from jobos.server import play
from jobos.server.archive import Archive, ffmpeg_input

log = logging.getLogger("jobos.server")

LONGEST_SECONDS = 4 * 3600
"""The longest stretch that is built at once. Whoever takes a wish for a file holds it to this
number. The two limits below were set by builds of this length, with room for slower computers."""

PIECE_SECONDS = 120
"""How long making one piece may take. The slowest took 5 seconds beside other work, and 20 on one
processor that three busy programs shared with it."""

JOIN_SECONDS = 30 * 60
"""How long a join may take. One of 1.7 GB took 63 seconds on that processor. A slow disk can take
much longer: a join reads and writes five times the bytes of its file."""

POLL = 0.2
"""Seconds between two looks at a program that runs."""

LOOK_BYTES = 4 * 1000 ** 2
"""How much a program may write that says what a file holds. The times of the pictures of five
minutes are about 60 KB."""

CUT_SECONDS = 10
"""How far before its stretch a file may begin."""

FRAME = 1024
"""The samples in a frame of AAC."""

SOUND_BYTES = 12_000
"""What a second of a piece's sound takes, at the rate that `play.command` asks for."""

FORM = ("codec_name", "profile", "level", "width", "height", "pix_fmt", "time_base",
        "extradata_hash")
"""What the pictures of two pieces have in common that can be in one file. Behind a border between
two encoders Chrome stood still for some seconds, though the last of these alone told them apart.
Two pieces that count time in other units made a file of another length."""

_NOTHING = "nothing of that time is left to build it from"
_FAILED = "ffmpeg could not build it: the server's log says more"


@dataclass(frozen=True)
class Piece:
    """What one piece is made of, as rows of `segments`."""
    picture: dict
    """A picture recording."""
    sounds: list[dict]
    """The sound recordings that lie under it (`play._sounds`)."""


@dataclass(frozen=True)
class Made:
    """A finished file."""
    path: Path
    """Where it lies, in the directory of the build."""
    begins: float
    """The moment that it shows first, in seconds since 1970."""
    ends: float
    """The moment at which it ends."""
    pieces: list[tuple[float, float]]
    """Of each piece in it the second of the file at which it begins, and the moment that it shows
    there."""


class BuildError(Exception):
    """A build that made nothing. `code` is a stable word for the caller, and the text is a
    sentence for the person."""

    def __init__(self, code: str, message: str, **more):
        super().__init__(message)
        self.code = code
        self.more = more


def cut(archive: Archive, job: str, picture: dict, first: int, ffmpeg: str) -> float:
    """The moment at which a file begins whose stretch begins at `first`: the last key frame at or
    before it in `picture`, the first picture recording of the stretch, as a row of `segments`.
    Where that recording itself begins later, it is its first key frame.

    Raises `BuildError`. `nothing` says that the recording holds nothing of the stretch: it had
    ended before, which only the file knows where its computer never said so, or it cannot be
    read. The recording after it is the first one then. `no_cut` says that the key frame lies more
    than `CUT_SECONDS` before the stretch. Its `more` has the two nearest whole seconds from which
    a stretch can begin there, `before` and `after`, and `after` is None where the recording has
    no key frame that follows. The errors of `worked` can come as well.
    """
    # What ffprobe writes there are times, and nothing of a picture or a sound.
    with tempfile.TemporaryDirectory(prefix="jobos-cut-", ignore_cleanup_errors=True) as where:
        second = _Build(archive, job, Path(where), ffmpeg, lambda: False).begins(picture, first)
    if second is None:
        raise BuildError("nothing", _NOTHING)
    return picture["start"] + second


def size(picture: dict) -> int:
    """How many bytes the piece of a picture recording takes, a row of `segments`: about those of
    the recording, whose picture is copied, and those of its sound. A recording of which nobody
    said when it ended counts to the end of its period, as on the timeline."""
    start, ended = picture["start"], picture["ended"]
    return picture["bytes"] + SOUND_BYTES * (
        (ring.period_end(start) if ended is None else ended) - start)


def build(archive: Archive, job: str, pieces: list[Piece], first: int, last: int, where: Path,
          most: int, ffmpeg: str, gone: Callable[[], bool], spare: Callable[[int], None],
          done: Callable[[int], None]) -> list[Made]:
    """Make the files of the stretch from `first` up to `last` out of recordings of one computer,
    in the order in which `pieces` has them. They are several where the form of the picture
    changes, one behind the other.

    `where` is an empty directory of the caller's, and all that a build writes lies in it, also
    after an error. The finished files lie there beside the pieces that they were made of. So
    whoever calls this moves them away and removes the directory. A build whose files take more
    than `most` bytes together is ended.

    `gone` says that nobody waits for the files any more, and is asked five times a second.
    `spare` is told before each piece and before each join how many bytes are written next, and
    raises where they are not to be had. It is told again after a piece that failed, which can be
    for want of room. `done` is told after each piece how many are behind.

    No file shows a moment from after `last`. A recording that holds nothing of the stretch, or of
    which ffmpeg makes nothing, is left out, as playing passes over it. Where that was the first
    one, the file begins in the next.

    Raises `BuildError` as `cut` and `worked` do, `nothing` where no piece is left, and `failed`
    where ffmpeg could not join them. What `spare` raises passes through.
    """
    work = _Build(archive, job, where, ffmpeg, gone, most)
    parts: list[_Part] = []
    for number, piece in enumerate(pieces):
        if not parts:
            begins = work.begins(piece.picture, first)
        else:
            # Where the one before goes on past the end, this one holds nothing that is not in it.
            begins = None if parts[-1].ends >= last else 0.0
        if begins is not None:
            spare(size(piece.picture))
            part = work.part(f"p{number:04d}.mp4", piece, begins)
            if part is not None:
                parts.append(part)
            else:
                # Where the room ran out meanwhile, the recording is no less whole for that.
                spare(size(piece.picture))
        done(number + 1)
    if not parts:
        raise BuildError("nothing", _NOTHING)
    made: list[Made] = []
    for _, run in itertools.groupby(parts, lambda part: part.form):
        joined = list(run)
        spare(sum(part.bytes for part in joined))
        made.append(work.joined(f"{len(made) + 1}.mp4", joined, last))
    return made


@dataclass(frozen=True)
class _Part:
    """A piece that was made."""
    name: str
    """That of its file, in the directory of the build."""
    start: int
    """When its picture recording began, which is the moment that its first second shows."""
    begins: float
    """The second of it at which it is taken into the file."""
    length: float
    """How long it is."""
    sound: float
    """How long the frames of its sound last together."""
    bytes: int
    form: tuple
    """What `FORM` names, of its picture."""

    @property
    def ends(self) -> float:
        """The moment at which its picture ends."""
        return self.start + self.length


class _Build:
    """The programs of one build, and the directory `where` that it has for itself. All of them
    are started there, so the names of its files are given as they are: ffmpeg takes the path of a
    list for an address, in which a # or a ? would end the name."""

    def __init__(self, archive: Archive, job: str, where: Path, ffmpeg: str,
                 gone: Callable[[], bool], most: int = 0):
        self.archive, self.job, self.where = archive, job, where
        self.gone, self.most = gone, most
        # Looked up for every build: an ffmpeg that was installed while the server ran is found.
        self.ffmpeg = _from_anywhere(programs.find(ffmpeg) or ffmpeg)
        self.ffprobe = _from_anywhere(programs.ffprobe_for(ffmpeg))

    def told(self, *words: str) -> str:
        """What ffprobe writes when it is asked with these words, and nothing where it fails, as
        over a file that it cannot read."""
        status = worked([self.ffprobe, "-v", "error", *words], self.where, play.PROBE_SECONDS,
                        _taken(self.where) + LOOK_BYTES, self.gone)
        return (self.where / "out").read_text("utf-8", "replace") if status == 0 else ""

    def begins(self, picture: dict, first: int) -> float | None:
        """The second of a picture recording at which a file begins whose stretch begins at
        `first`, and None where the recording holds nothing of the stretch (`cut`)."""
        path = self.archive.path(self.job, picture["client"], picture["name"])
        told = self.told(*ffmpeg_input(path), "-select_streams", "v:0", "-show_entries",
                         "packet=pts_time,flags", "-of", "csv=p=0")
        times, keys = [], []
        for line in told.splitlines():
            moment, _, flags = line.partition(",")
            with contextlib.suppress(ValueError):       # a packet that has no time
                times.append(float(moment))
                if flags.startswith("K"):
                    keys.append(times[-1])
        # ffmpeg counts the seconds of a piece from the first picture on, wherever that lies.
        begin, asked = min(times, default=0.0), first - picture["start"]
        keys = [key - begin for key in keys]
        if not keys or max(times) - begin < asked:
            return None
        before = max((key for key in keys if key <= asked), default=None)
        if before is None:
            return min(keys)
        if asked - before > CUT_SECONDS:
            after = min((key for key in keys if key > asked), default=None)
            raise BuildError(
                "no_cut", f"the picture cannot be cut within {CUT_SECONDS} seconds before that "
                          "moment", before=math.ceil(picture["start"] + before),
                after=None if after is None else math.ceil(picture["start"] + after))
        return before

    def streams(self, sound: Path) -> int:
        """How many sound streams a sound recording has, for `play.laid`: 0 for a file that cannot
        be read as a recording."""
        return self.told(*ffmpeg_input(sound), "-show_entries", "stream=codec_type",
                         "-of", "csv=p=0").split().count("audio")

    def part(self, name: str, piece: Piece, begins: float) -> _Part | None:
        """Make the piece of a picture recording, which is taken into its file from its second
        `begins` on. None where ffmpeg makes nothing of the recording."""
        picture = piece.picture
        path = self.archive.path(self.job, picture["client"], picture["name"])
        sounds = play.laid(self.archive, self.job, picture, piece.sounds, self.streams)
        status = worked(play.command(self.ffmpeg, path, sounds, Path(name)), self.where,
                        PIECE_SECONDS, self.most, self.gone)
        length = play.length(self.where / name) if status == 0 else None
        if not length:
            return None
        told = self.told_of(name, "-show_entries",
                            "stream=codec_type,nb_frames,sample_rate," + ",".join(FORM),
                            "-show_data_hash", "sha256", "-of", "json")
        streams = {stream["codec_type"]: stream for stream in json.loads(told)["streams"]}
        sound = streams["audio"]
        return _Part(name, picture["start"], begins, length,
                     int(sound["nb_frames"]) * FRAME / int(sound["sample_rate"]),
                     os.stat(self.where / name).st_size,
                     tuple(streams["video"].get(field) for field in FORM))

    def told_of(self, name: str, *words: str) -> str:
        """What ffprobe says of a piece. ffmpeg made it a moment before, so where nothing is said
        something is wrong with the programs."""
        told = self.told("-f", "mp4", "-protocol_whitelist", "file", "-i", name, *words)
        if not told:
            raise BuildError("failed", _FAILED)
        return told

    def stored(self, name: str, end: float) -> float:
        """How far a piece has pictures from before its second `end` alone, by the times for
        which they are stored: `outpoint` goes by these."""
        told = self.told_of(name, "-select_streams", "v:0", "-show_entries",
                            "packet=pts_time,dts_time", "-of", "csv=p=0")
        times = (map(float, line.split(",")[:2]) for line in told.splitlines())
        return min((stored for shown, stored in times if shown >= end), default=end)

    def joined(self, name: str, parts: list[_Part], last: int) -> Made:
        """Join pieces of one form into the file `name`. It ends with the moment `last` where its
        last piece goes on for longer."""
        lines, places, at = ["ffconcat version 1.0"], [], 0.0
        for part in parts:
            seconds = part.sound - part.begins
            lines += [f"file '{part.name}'", f"duration {seconds:.6f}"]
            if part.begins:
                lines.append(f"inpoint {part.begins:.6f}")
            places.append((at, part.start + part.begins))
            at += seconds
        cuts = {"picture": "", "sound": ""}
        ends = parts[-1].ends
        if last < ends:
            ends, end = last, last - parts[-1].start
            cuts = {"picture": f"outpoint {self.stored(parts[-1].name, end):.6f}\n",
                    "sound": f"outpoint {end:.6f}\n"}
        for kind, cut in cuts.items():
            (self.where / f"{kind}.txt").write_text("\n".join(lines) + "\n" + cut,
                                                    encoding="utf-8", newline="\n")
        pieces = ["-f", "concat", "-protocol_whitelist", "file", "-i"]
        # The times stay as the lists give them (`-copyts`): the file begins with its picture, and
        # not with the frame that lies before the sound.
        status = worked([self.ffmpeg, "-v", "error", "-nostdin", "-y", *pieces, "picture.txt",
                         *pieces, "sound.txt", "-map", "0:v:0", "-map", "1:a:0", "-c", "copy",
                         "-copyts", "-map_metadata", "-1", "-map_chapters", "-1",
                         "-movflags", "+faststart", "-f", "mp4", name],
                        self.where, JOIN_SECONDS, self.most, self.gone)
        if status != 0 or not play.length(self.where / name):
            if status == 0:
                log.info("ffmpeg joined %d pieces to a file without a length: %s", len(parts),
                         _last_words(self.where))
            raise BuildError("failed", _FAILED)
        return Made(self.where / name, places[0][1], ends, places)


def worked(command: list[str], where: Path, seconds: float, most: int,
           gone: Callable[[], bool]) -> int:
    """Run a program to its end and return its status. Its input is empty, and what it writes to
    its two outputs goes into the files `out` and `said` in `where`, which is its current
    directory.

    Five times a second it is asked whether the program is still wanted. It is not once `gone`
    says that nobody waits for the build any more (`gone`), once `seconds` are over (`timeout`),
    or once the files in `where` take more than `most` bytes (`too_large`), also where it has
    ended by then: each is a `BuildError` with that code. No pipe leads to the program, so one
    that stops writing, writes without end or fills its error output does not keep this waiting.

    On every way out the program has ended, with all that it started itself, as the real ffmpeg
    behind the small one that a package manager for Windows puts on the `PATH`.
    """
    if gone():
        raise _unwanted()
    with open(where / "out", "wb") as out, open(where / "said", "wb") as said:
        try:
            process = subprocess.Popen(command, cwd=where, stdin=subprocess.DEVNULL, stdout=out,
                                       stderr=said, start_new_session=True, **programs.quiet())
        except FileNotFoundError:
            raise BuildError("no_ffmpeg", "ffmpeg was not found on the server") from None
        deadline = time.monotonic() + seconds
        try:
            while True:
                with contextlib.suppress(subprocess.TimeoutExpired):
                    process.wait(POLL)
                if gone():
                    raise _unwanted()
                if _taken(where) > most:
                    raise BuildError("too_large", "the file grew larger than it can be")
                if process.returncode is not None:
                    break
                if time.monotonic() >= deadline:
                    raise BuildError("timeout", "ffmpeg took too long over a part of it")
        finally:
            if process.returncode is None:
                talk.end_with_all(process)
    if process.returncode != 0:
        log.info("%s ended with status %s: %s", Path(command[0]).name, process.returncode,
                 _last_words(where))
    return process.returncode


def _from_anywhere(program: str) -> str:
    """How to start a program from another directory than the server's. A setting can name it by a
    path that begins there."""
    return os.path.abspath(program) if os.path.dirname(program) else program


def _unwanted() -> BuildError:
    return BuildError("gone", "nobody waits for the file any more")


def _taken(where: Path) -> int:
    """How many bytes the files in a directory take. Each file is asked itself: the listing of a
    directory of Windows has an old size for one that is being written."""
    taken = 0
    for name in os.listdir(where):
        with contextlib.suppress(OSError):      # it has gone since
            taken += os.stat(where / name).st_size
    return taken


def _last_words(where: Path) -> str:
    """The last line that a program wrote to its error output, as far as a log has room for it."""
    with open(where / "said", "rb") as said:
        said.seek(max(0, os.fstat(said.fileno()).st_size - 4096))
        lines = said.read().decode("utf-8", "replace").strip().splitlines()
    return lines[-1][:200] if lines else "it said nothing"
