"""What JobOS itself writes into its three directories, and a list of what is in them.

`TABLE` has, for each of the three directories of `jobos.paths`, the files and the directories that
JobOS makes at its top, each by its name or by the form of a name with a part that changes. Each has
a class, which says what it is to the person whose computer this is: a working file, a recording, a
setting. Of a directory the table says how its inside is known as well. Most are laid out by JobOS,
and there each file has a name or a form again. Some are filled by another program under names of
its own, such as the working directory of a transcript, and are of one class with all that is in
them.

`walk` makes one list of everything that is in the three directories, each entry once and with its
class. What the table does not know is somebody else's (`Class.UNKNOWN`), and `jobos uninstall`
leaves it where it is. So whatever JobOS writes there has to be in the table.

Nothing here changes a file, but for `close_to_others` and `close_ring`, which change the rights of
some.
"""

from __future__ import annotations

import contextlib
import enum
import json
import logging
import os
import re
import stat
import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from jobos import files, paths, ring, windows_rights

log = logging.getLogger(__name__)


class Class(enum.Enum):
    """What an entry is to the person. It does not depend on what the person is asked."""

    WORKING = "working"
    """A log, a flag, a cache, a picture that JobOS made for the moment."""
    PAIRING = "pairing"
    """The pairing with a server, and the switch of the reader of chats, which belongs to it."""
    RECORDINGS = "recordings"
    """A recording, finished or not, and what was made of recordings: a transcript, or a file that
    a person had built of a stretch."""
    RECORDS = "records"
    """The server's database, SQLite's own files beside it, the copies that an update makes, and
    what waits to be taken into the database."""
    SETTINGS = "settings"
    PASSES = "passes"
    """What the passes of installed packages keep. It is theirs (`docs/passes.md`)."""
    LINK = "link"
    """A link, or a junction of Windows. JobOS makes none, so it is a person's."""
    UNKNOWN = "unknown"
    """What is under no name that JobOS gives."""


_STRICTEST = (Class.PASSES, Class.SETTINGS, Class.RECORDS, Class.RECORDINGS, Class.PAIRING,
              Class.WORKING)
"""Where two of the three directories are one place, a name can be in the tables of both. It has the
class that comes first here, which is the one that needs the most before the file may go."""


class Kind(enum.Enum):
    FILE = "file"
    DIRECTORY = "directory"
    LINK = "link"
    OTHER = "other"
    """A socket, a pipe or a device, and what the system does not let be looked at."""


UNFINISHED = r"\.[a-z0-9_]{8}\.tmp(?:\.sb-[0-9A-Za-z]+-[0-9A-Za-z]+)?"
"""What follows a file's name in that of the file which `files.write_atomic` writes first. A program
that is ended in the middle of it leaves such a file.

The helper application of a Mac does the same for its own file (`FrontFiles.keep` in `Front.swift`).
It has macOS write the first one, which macOS does under a name of its own, with `.sb-` behind
it."""


WRITE_SECONDS = 60.0
"""A file that has not changed for this long is not being written any more, also on a disk that is
so busy that a write waits for it."""


def remove_unfinished(path: Path | str, older_than: float = 0.0) -> None:
    """Remove what programs that were ended while they wrote the file `path` have left beside it.
    What cannot be removed is left where it is.

    With `older_than`, which is for a time at which another program can be writing the file, only
    what has not changed for so many seconds goes, or has a moment to come by a clock that was set
    back. The rest is for whoever looks next."""
    (directory, name), now = os.path.split(os.path.abspath(path)), time.time()
    with contextlib.suppress(OSError):
        for left in os.listdir(directory):
            if left.startswith(name) and re.fullmatch(UNFINISHED, left[len(name):]):
                with contextlib.suppress(OSError):
                    left = os.path.join(directory, left)
                    if not older_than or abs(now - os.lstat(left).st_mtime) > older_than:
                        os.unlink(left)


@dataclass(frozen=True)
class Row:
    """A name that JobOS gives, or a form of names."""

    form: str
    """A regular expression for the whole name."""
    what: Class
    directory: bool = False
    replaced: bool = False
    """Whether `files.write_atomic` writes the file, so that one can be left beside it which was not
    written to its end."""
    theirs: bool = False
    """Whether a person writes the file and JobOS reads it."""
    inside: tuple[Row, ...] | None = ()
    """What JobOS makes in the directory. None where another program fills it, and everything in it
    is of the class of the directory."""

    def fits(self, name: str) -> bool:
        ending = f"(?:{UNFINISHED})?" if self.replaced else ""
        return re.fullmatch(f"(?:{self.form}){ending}", name) is not None


def _replaced(form: str, what: Class) -> Row:
    return Row(form, what, replaced=True)


def _directory(form: str, what: Class, *inside: Row) -> Row:
    return Row(form, what, directory=True, inside=inside)


def _filled(form: str, what: Class) -> Row:
    return Row(form, what, directory=True, inside=None)


_JOB = "[a-z0-9][a-z0-9-]{0,62}"
_CLIENT = "c_[0-9a-f]{6,32}"
_SECOND = "[0-9]{8}T[0-9]{6}"
_MEETING = "[0-9]{8}T[0-9]{4}-[0-9a-f]{4,32}"
_SEGMENT = rf"[a-z]-{_SECOND}\.mkv"

_IN_A_RING = (_replaced(r"(?:status|tracks)\.json", Class.WORKING),
              Row(r"recorder\.lock", Class.WORKING))

TABLE: dict[str, tuple[Row, ...]] = {
    "config": (
        # The certificate of a Mac, with which JobOS signs the helper application that it builds
        # (`jobos.client.recorder.macos_sign`). It is in a keychain file, and macOS writes beside
        # such a one under names of its own.
        _filled("signing", Class.WORKING),
        _replaced(r"\.signing-room", Class.WORKING),
        _replaced(r"client\.json", Class.PAIRING),
        _replaced(r"reader\.json", Class.PAIRING),
        _replaced(r"owner-token", Class.SETTINGS),
        _replaced(r"agents\.json", Class.SETTINGS),
        # Whether JobOS looks once a day for a newer one (`jobos.newer`).
        _replaced(r"look\.json", Class.SETTINGS),
        _replaced(r"leave-out\.json", Class.SETTINGS),
        # A person writes these two. JobOS only reads them.
        Row(r"(?:server|recorder)\.json", Class.SETTINGS, theirs=True),
    ),
    "data": (
        # The recordings themselves are known by their names wherever they are (`_Walk`), so they
        # have no row here.
        _directory("ring", Class.RECORDINGS, *_IN_A_RING),
        _directory("jobs", Class.RECORDINGS, _directory(
            _JOB, Class.RECORDINGS,
            _directory("recordings", Class.RECORDINGS, _directory(
                _CLIENT, Class.RECORDINGS, _directory("[0-9]{8}", Class.RECORDINGS))),
            _directory("meetings", Class.RECORDINGS,
                       _replaced(rf"{_MEETING}\.(?:json|txt)", Class.RECORDINGS)),
            # The files that were built of a stretch. A server that is killed while it builds one
            # leaves the directory of that build beside them.
            _directory("downloads", Class.RECORDINGS,
                       Row(r"[1-9][0-9]*-[1-9][0-9]*\.mp4", Class.RECORDINGS),
                       _directory(r"[1-9][0-9]*-[0-9a-f]{8}\.part", Class.RECORDINGS,
                                  Row(r"(?:p[0-9]{4,}|[1-9][0-9]*)\.mp4", Class.RECORDINGS),
                                  Row(r"out|said|(?:picture|sound)\.txt", Class.WORKING))))),
        _directory("incoming", Class.RECORDINGS, _directory(
            _CLIENT, Class.RECORDINGS,
            Row(rf"{_SEGMENT}\.[0-9a-f]{{16}}\.part", Class.RECORDINGS))),
        _directory("set-aside", Class.RECORDINGS,
                   _directory(rf"{_SECOND}(?:\.sent)?-[a-z0-9-]+", Class.RECORDINGS)),
        _filled("passes", Class.PASSES),
        # SQLite keeps files of its own beside the records, and beside a copy that is being made.
        Row(r"server\.db(?:-(?:wal|shm|journal))?", Class.RECORDS),
        # The copy of an update, with the version from which it went on. That begins with a digit.
        Row(r"server\.db\.before-[0-9][\w.-]*", Class.RECORDS),
    ),
    "state": (
        _replaced(r"server\.json", Class.WORKING),
        Row(r"(?:server|client|icon)\.log(?:\.1)?", Class.WORKING),
        _replaced(r"(?:server|client|icon)\.log\.pid", Class.WORKING),
        Row(r"(?:recorder|transcribe|words)\.log|words\.lock", Class.WORKING),
        # Where `jobos words install` lays packages out. One that was killed leaves it.
        _filled("words-[a-z0-9_]{8}", Class.WORKING),
        # The ffmpeg that JobOS fetches where Windows has no `winget` (`jobos.own_ffmpeg`), with
        # the archive and the program that is not whole yet, which a fetch that was killed leaves.
        _directory("ffmpeg", Class.WORKING,
                   Row(r"ffmpeg\.(?:exe|zip|part)|ffprobe\.exe|LICENSE", Class.WORKING)),
        # One for each recording that is heard. An older JobOS made one for a whole meeting.
        _directory("transcribe", Class.WORKING,
                   _filled(rf"{_CLIENT}-{_SEGMENT}|{_JOB}-{_MEETING}", Class.WORKING)),
        _filled("screen-text", Class.WORKING),
        # What the process that hears a call is told, while it runs. No word of the call is in it.
        _filled("live", Class.WORKING),
        # Where an agent works that answers a question of the page or of the bot, for each kind of
        # chat (`hermes_plugin.section.PLACES`). JobOS puts nothing into it.
        _filled("ask(?:-bot|-read)?", Class.WORKING),
        # The same for one that says to which workstream a task belongs.
        _filled("sort", Class.WORKING),
        # A picture that is handed to an agent with a question, until the answer is there.
        _directory("asked", Class.WORKING,
                   Row(r"[a-z0-9_]{8}\.(?:jpg|png|webp)", Class.WORKING)),
        # Which processes of Hermes have a plugin that refuses the tasks to whoever may not see
        # them.
        _directory("readers", Class.WORKING, Row(r"[^/]+-[0-9]+", Class.WORKING)),
        # The tokens of the bots in Telegram (`jobos.server.bot.people`).
        _directory("bots", Class.WORKING, _replaced(rf"{_JOB}\.token", Class.WORKING)),
        # Copies, which a server makes to have a recording played. The recording is not one of them.
        _directory("play", Class.WORKING,
                   Row(rf"jobos-play-{_JOB}-[0-9]+-[a-z0-9_]{{8}}\.mp4", Class.WORKING)),
        _replaced(rf"{_JOB}-{_SECOND}\.jpg", Class.WORKING),
        _replaced("(?:paired|paused|resumed)", Class.WORKING),
        _replaced(r"(?:recorded-for|recorder-ring|uploaded|unanswered|untaken)\.json",
                  Class.WORKING),
        _replaced(r"(?:deliver-now|close-film|first-film)\.request", Class.WORKING),
        _replaced(r"reader-status\.json", Class.WORKING),
        _directory("reader", Class.WORKING, _filled(f"jobos-{_JOB}", Class.WORKING)),
        _replaced(r"(?:capture|several-screens)\.json", Class.WORKING),
        # The log of the windows says what a person did, as a recording does.
        _directory("front", Class.WORKING,
                   _replaced("(?:list|now|sound|screens|screens-told|icon|replies|counted|"
                             r"counted-told)\.json", Class.WORKING),
                   Row(rf"w-{_SECOND}\.jsonl", Class.RECORDINGS),
                   Row(r"icon\.lock", Class.WORKING), _replaced(r"icon\.png", Class.WORKING)),
        _replaced(r"allow-screen\.request", Class.WORKING),
        _replaced(r"portal-token(?:s\.json)?", Class.WORKING),
        _replaced(r"deletions\.json", Class.WORKING),
        _directory("(?:deletions|ring-kept)", Class.WORKING, Row(r"recorder\.lock", Class.WORKING)),
        _replaced(r"(?:update|helper|newer|told|closed|plasma-rule)\.json", Class.WORKING),
        # What JobOS has entered into the settings of AI agents (`jobos.connect`).
        _replaced(r"agent-entries\.json", Class.WORKING),
        Row(r"update\.window", Class.WORKING),
        # A file for each request that a job's agent makes to a model, with what the model took. The
        # plugin writes it, and the server takes it into its records. The size of each of the three
        # others is a number.
        _directory("usage", Class.RECORDS,
                   Row(r"[0-9a-f]{32}\.(?:json|tmp|odd)", Class.RECORDS),
                   Row("waiting|dropped|unattributed", Class.RECORDS)),
    ),
}
"""What JobOS writes at the top of each of the three directories, and below that."""

_THREE = {"config": Class.SETTINGS, "data": Class.RECORDS, "state": Class.WORKING}
"""The class of each of the three directories itself."""


@dataclass(frozen=True, slots=True)
class Entry:
    """Something that is in one of the three directories, or one of them itself."""

    path: str
    kind: Kind
    what: Class
    top: str
    """The nearest of the three directories above it, or itself where it is one of them, as
    `jobos.paths` writes it."""
    size: int = 0
    """How many bytes a file holds."""
    leads_to: str = ""
    """The place to which a link leads, which need not be there."""
    instead: Class | None = None
    """Of a link: the class of what JobOS has under this name. None where it has nothing."""
    error: str = ""
    """The system's words where it did not let the entry be looked at. What is in such a directory
    is not known."""

    @property
    def own(self) -> bool:
        """Whether it is a directory that JobOS has made."""
        return self.kind is Kind.DIRECTORY and self.what not in (Class.PASSES, Class.UNKNOWN)


JUNCTION = 0xA0000003
"""How Windows marks a directory that leads to another one, by which people there have a directory
on another disk. `stat` has the name on Windows alone."""


def is_link(path: Path | str) -> bool:
    """Whether what is at `path` is a link or a junction. To Python a junction is a directory, and a
    walk or a removal that did not ask would go on in what it leads to."""
    try:
        return _leads_on(os.lstat(path))
    except OSError:
        return False


def _leads_on(info: os.stat_result) -> bool:
    return stat.S_ISLNK(info.st_mode) or getattr(info, "st_reparse_tag", 0) == JUNCTION


def walk(dirs: paths.Dirs, theirs: Iterable[Path] = ()) -> list[Entry]:
    """Everything that is in the three directories, and each of them itself, a directory before
    what is in it. No link is followed: it is an entry, and what it leads to is on the list only
    where that lies in one of the three itself, at its own place and once. What is at the places
    `theirs`, with all that is in it, is not JobOS's, whatever its name and whatever is around it.

    Raises `OSError` where one of the three cannot be read. A directory below them that cannot be
    read is an entry that says so.
    """
    return _Walk(dirs, theirs).found


def close_to_others(dirs: paths.Dirs) -> int:
    """Take from the other accounts of this computer what they may do with what an earlier JobOS has
    made in a directory that is open to them. A later one makes it closed (`programs.close_files`).
    Returns how many files and directories were closed.

    Those at the top of the three directories are, and with a directory all that is below it. The
    three themselves are the person's to arrange and stay as they are. So does what JobOS has not
    made: what the table does not know, a link and what it leads to, the settings that a person
    writes and what the passes keep. On Windows a file has its rights from the directory in which it
    is made, and there the three themselves are closed (`_close_on_windows`).

    What cannot be closed stays as it is. There are disks that keep no rights of files."""
    if os.name != "posix":
        return _close_on_windows((dirs.config, dirs.data, dirs.state), dirs.state)
    return _close({getattr(dirs, name): rows for name, rows in TABLE.items()})


def close_ring(at: Path | str, state: Path | str) -> int:
    """The same for the directory `at` of a ring, once a recorder has claimed it. The recorder's
    settings can name one that a person has made, and `ring` in the data directory can be a link to
    such a one. JobOS's recordings and files in it are closed. The directory stays as it is, with
    whatever else it holds.

    On Windows the directory itself is what can be closed, and it is where nothing but these files
    is in it. Beside other things the recordings stay open, and the log has a warning. `state` is
    the directory for the note of `told_of_closing`."""
    if os.name == "posix":
        return _close({at: _RING})
    try:
        if all(_row(_RING, name) for name in os.listdir(at)):
            return _close_on_windows([Path(at)], Path(state))
        if windows_rights.others(Path(at)):
            log.warning("other accounts of this computer can read the recordings in %s. Other "
                        "things are in that directory as well, so its rights stay as they are. "
                        "Name a directory for the recordings alone as `root` in recorder.json, and "
                        "the next start closes it", at)
    except FileNotFoundError:
        pass        # its disk is away
    except OSError as error:
        log.warning("Windows does not say who can read the recordings in %s: %s", at,
                    _words(error))
    return 0


_RING = (*_IN_A_RING, Row(_SEGMENT, Class.RECORDINGS), Row(r"recorder\.log", Class.WORKING))
"""What JobOS makes in a ring at another place, where the settings can have the log as well."""

_OTHERS = stat.S_IRWXG | stat.S_IRWXO


def _close(tops: dict[Path | str, tuple[Row, ...]]) -> int:
    """Close what JobOS has made under the names of its rows at the top of each of these
    directories, where that is open to others."""
    closed = 0
    for top, rows in tops.items():
        with contextlib.suppress(OSError):
            for entry in os.scandir(top) if os.stat(top).st_mode & _OTHERS else ():
                directory = entry.is_dir(follow_symlinks=False)
                row = _row(rows, entry.name, directory)
                if (row is None or row.theirs or row.what is Class.PASSES or not of_this_account(
                        Path(entry.path), stat.S_ISDIR if directory else stat.S_ISREG)):
                    continue
                mode = stat.S_IMODE(entry.stat(follow_symlinks=False).st_mode)
                if mode & _OTHERS:
                    with contextlib.suppress(OSError):
                        os.chmod(entry.path, mode & ~_OTHERS)
                        # Linux says yes for a disk with FAT or exFAT, and changes nothing there.
                        closed += not os.lstat(entry.path).st_mode & _OTHERS
    if closed:
        log.info("files and directories that an earlier JobOS left open to other accounts of this "
                 "computer, and that are closed now: %d", closed)
    return closed


def _close_on_windows(tops: Iterable[Path], state: Path) -> int:
    """Close each of these directories of JobOS that is open to other accounts. JobOS makes the
    three closed, and so one was copied to where it is, or made by the person. A note of it waits
    for the next `jobos client status` (`told_of_closing`)."""
    closed = []
    for top in tops:
        try:
            if top.is_dir() and windows_rights.close(top):
                closed.append(str(top))
        except OSError as error:
            log.warning("other accounts of this computer can read %s, and that could not be "
                        "changed: %s", top, _words(error))
    if closed:
        log.info("closed to the other accounts of this computer: %s", ", ".join(closed))
        note = state / _CLOSED
        with contextlib.suppress(OSError):
            files.private_dir(state)
            files.write_json(note, [*files.read_json(note, default=()), *closed])
    return len(closed)


_CLOSED = "closed.json"


def told_of_closing(dirs: paths.Dirs) -> str:
    """The sentence for the person about directories that a start has closed, once; else an empty
    one."""
    note = dirs.state / _CLOSED
    try:
        closed = json.loads(note.read_text(encoding="utf-8"))
        note.unlink()
    except (OSError, ValueError):
        return ""
    return (f"Other accounts of this computer could read what JobOS keeps in {', '.join(closed)}. "
            "A folder that is made in another place or copied there has the rights of that place. "
            "JobOS has closed it to them now.")


class _Walk:
    def __init__(self, dirs: paths.Dirs, theirs: Iterable[Path]) -> None:
        self.found: list[Entry] = []
        self.theirs = {(info.st_dev, info.st_ino) for info in map(_stat, theirs) if info}
        three = [(name, str(getattr(dirs, name))) for name in ("data", "config", "state")]
        passes = os.path.join(str(dirs.data), "passes")
        self.passes = _place(passes)
        # By place, because two of the three can be one directory, in two spellings as well, and
        # one that is a link leads to a place too: the rows for what is in it.
        self.rows: dict[tuple[int, int], tuple[Row, ...]] = {}
        for name, path in three:
            place = _place(path)
            if place is not None:
                self.rows[place] = (*self.rows.get(place, ()), *TABLE[name])
        self.three = {_place(path) for _, path in three if not is_link(path)}
        self.walked: set[tuple[int, int]] = set()
        for name, path in three:
            if is_link(path):
                self._link(path, path, _THREE[name])
            elif (place := _place(path)) is not None and place not in self.walked:
                os.listdir(path)        # raises where the walk would only note it
                held = Path(os.path.realpath(path)).is_relative_to(os.path.realpath(passes))
                self._directory(path, place, path, _THREE[name], self.rows[place], held)

    def _directory(self, path: str, place: tuple[int, int], top: str, what: Class,
                   rows: tuple[Row, ...] | None, held: bool) -> None:
        """Note the directory at `path` and what is in it. `rows` is what JobOS makes there, None
        where all of it is of the class `what`. `held` is whether it lies in the directory of the
        passes, or in the place to which that is a link."""
        self.walked.add(place)
        try:
            names = sorted(os.listdir(path))
        except FileNotFoundError:
            return
        except OSError as error:
            self.found.append(Entry(path, Kind.DIRECTORY, what, top, error=_words(error)))
            return
        self.found.append(Entry(path, Kind.DIRECTORY, what, top))
        for name in names:
            self._entry(os.path.join(path, name), name, top, what, rows,
                        held or place == self.passes)

    def _entry(self, path: str, name: str, top: str, above: Class,
               rows: tuple[Row, ...] | None, held: bool) -> None:
        try:
            info = os.lstat(path)
        except FileNotFoundError:
            return
        except OSError as error:
            self.found.append(Entry(path, Kind.OTHER, Class.UNKNOWN, top, error=_words(error)))
            return
        if _leads_on(info):
            row = _row(rows or (), name)
            instead = (Class.RECORDINGS if ring.parse_name(name) else
                       None if row is None else row.what)
            self._link(path, top, instead, Class.PASSES if above is Class.PASSES else Class.LINK)
        elif stat.S_ISDIR(info.st_mode):
            self._below(path, (info.st_dev, info.st_ino), name, top, above, rows, held)
        else:
            whole = stat.S_ISREG(info.st_mode)
            row = _row(rows or (), name, directory=False) if whole else None
            what = (Class.UNKNOWN if (info.st_dev, info.st_ino) in self.theirs else
                    above if rows is None else
                    Class.RECORDINGS if whole and ring.parse_name(name) else
                    Class.UNKNOWN if row is None else row.what)
            self.found.append(Entry(path, Kind.FILE if whole else Kind.OTHER, what, top,
                                    info.st_size))

    def _below(self, path: str, place: tuple[int, int], name: str, top: str, above: Class,
               rows: tuple[Row, ...] | None, held: bool) -> None:
        """Go on in a directory below one of the three."""
        if place in self.three:
            return      # it is one of them, and has a walk and a table of its own
        if place in self.theirs:
            self._directory(path, place, top, Class.UNKNOWN, None, held)
            return
        if rows is None:
            self._directory(path, place, top, above, None, held)
            return
        row = _row(rows, name, directory=True)
        if (row is not None and row.inside is None and row.what is not Class.PASSES
                and (held or not self._of_one_kind(path, place))):
            row = None
        if row is None:
            self._directory(path, place, top, Class.UNKNOWN, (), held)
        else:
            self._directory(path, place, top, row.what, row.inside, held)

    def _of_one_kind(self, path: str, place: tuple[int, int]) -> bool:
        """Whether a directory that another program fills holds nothing that is to stay when it
        goes: none of the three directories, nothing that the passes keep, no link, no recording,
        and nothing that cannot be looked at. One of the three or the directory of the passes can
        also be a link that leads into it."""
        if place in self.rows or place == self.passes:
            return False
        try:
            names = os.listdir(path)
        except FileNotFoundError:
            return True         # gone meanwhile, as the program that fills it removes it
        except OSError:
            return False
        for name in names:
            at = os.path.join(path, name)
            try:
                info = os.lstat(at)
            except FileNotFoundError:
                continue
            except OSError:
                return False
            if (_leads_on(info) or ring.parse_name(name)
                    or (info.st_dev, info.st_ino) in self.theirs):
                return False
            if (stat.S_ISDIR(info.st_mode)
                    and not self._of_one_kind(at, (info.st_dev, info.st_ino))):
                return False
        return True

    def _link(self, path: str, top: str, instead: Class | None, what: Class = Class.LINK) -> None:
        self.found.append(Entry(path, Kind.LINK, what, top, leads_to=os.path.realpath(path),
                                instead=instead))


def _stat(path: str | Path) -> os.stat_result | None:
    try:
        return os.stat(path)
    except OSError:
        return None


def _place(path: str) -> tuple[int, int] | None:
    """Which directory is at `path`, or at the end of the link there: what the system knows it by,
    however it is spelled. None where there is none."""
    info = _stat(path)
    return (info.st_dev, info.st_ino) if info and stat.S_ISDIR(info.st_mode) else None


def _row(rows: tuple[Row, ...], name: str, directory: bool | None = None) -> Row | None:
    """The row that knows `name`, of a file or of a directory or, without a word, of either."""
    fitting = [row for row in rows
               if directory in (None, row.directory) and row.fits(name)]
    return min(fitting, key=lambda row: _STRICTEST.index(row.what), default=None)


def _words(error: OSError) -> str:
    return error.strerror or str(error)


# -- what an agent looked at ---------------------------------------------------------------------

SCREENS = "jobos-screens"
"""The directory of the pictures that agents looked at, in the temporary directory of whoever wrote
them."""

_PICTURE = re.compile(r"[A-Za-z0-9_-]{1,64}-[0-9]+\.(?:jpg|[0-9]+\.tmp)")
"""A picture of the screen that an agent looked at, or one that was not written to its end. The
plugin (`jobos.hermes_plugin.tools`) writes them in a directory `jobos-screens` of the temporary
directory, below it in one with the short name of the job. An earlier one wrote no such name."""

_PICTURES_OF = re.compile(_JOB)
"""The name of such a directory of a job."""


def picture_dirs(temporary: Path) -> list[Path]:
    """The directories of the pictures that agents looked at in this temporary directory. The one
    that holds them all is the last. One whose name the plugin would not write is a person's, and
    what is in it stays.

    Other accounts can write to the temporary directory, and a directory or a link of that name
    which one of them made could lead to any place."""
    top = temporary / SCREENS
    if not of_this_account(top, stat.S_ISDIR):
        return []
    return [*(path for path in readable(top, _PICTURES_OF)
              if of_this_account(path, stat.S_ISDIR)), top]


def pictures(temporary: Path) -> list[Path]:
    """The pictures of recorded screens that agents looked at, in the directories of
    `picture_dirs`."""
    return [path for directory in picture_dirs(temporary) for path in readable(directory, _PICTURE)
            if of_this_account(path, stat.S_ISREG)]


def matching(directory: Path, form: re.Pattern) -> list[Path]:
    """What is in `directory` under a name that is wholly of this form. Nothing where there is no
    such directory. Raises `OSError` where it does not let itself be read."""
    try:
        return [directory / name for name in sorted(os.listdir(directory))
                if form.fullmatch(name)]
    except (FileNotFoundError, NotADirectoryError):
        return []


def readable(directory: Path, form: re.Pattern) -> list[Path]:
    """`matching`, for what is left where it is when the system does not show it."""
    try:
        return matching(directory, form)
    except OSError:
        return []


def of_this_account(path: Path, kind) -> bool:
    """Whether what is at `path` itself, and not what a link there leads to, is of this `kind`, a
    question of the module `stat`, and belongs to this account."""
    try:
        found = os.lstat(path)
    except OSError:
        return False
    return (kind(found.st_mode) and not is_link(path)
            and (os.name != "posix" or found.st_uid == os.getuid()))
