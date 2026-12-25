"""Passes that installed packages add to the server.

A pass is work that the running server has done with the recordings beside what it does by
itself. A Python package adds one by naming it in the entry-point group `jobos.passes`, in its
`pyproject.toml` for one:

    [project.entry-points."jobos.passes"]
    minutes = "jobos_pass_minutes:Minutes"

The setting `passes` in `server.json` says which passes run. It is an object whose keys are
the names of entries, and the value of each is an object of options that belongs to that pass
alone:

    {"passes": {"minutes": {"every": 60}}}

The entry's object is called with one argument, a `Context`, and returns the pass, which has a
method `run`. The context is everything that JobOS promises a pass: the package needs to import
nothing of JobOS, and the rest of JobOS can change under one that does.

The code of an installed package runs with the server's rights, so it is the person's setting
that makes it run and not its presence. The group is read as that of the engines is
(`jobos.server.engines`): from the metadata of the installed packages, which imports none of
them, and once, when the server starts. A name that is registered more than once is used from
no package. This interface may change until JobOS has a first release.

`registered` says what there is, and `listed` which of it the settings name.
"""

from __future__ import annotations

import copy
import logging
from pathlib import Path
from typing import Collection

from jobos import entrypoints, files, programs
from jobos.server import engines, timeline
from jobos.server.archive import Archive, ArchiveError
from jobos.server.store import Client, Store, bad_slug

log = logging.getLogger("jobos.server.passes")

GROUP = "jobos.passes"
"""The entry-point group in which an installed package names its passes."""


class Context:
    """What a pass is given when it is made.

    `name` is the name of its entry, and `options` the object that the setting `passes` holds
    under that name: a copy, which the pass may change. `log` is a logger of the pass's own
    below the server's. `directory` is a directory for the pass alone under the server's data
    directory. It is made here, closed to other accounts where the system has such a mode,
    and JobOS never reads, writes or deletes anything in it.

    `server` is the address at which the running server answers on this computer, such as
    `http://127.0.0.1:8760`, and `owner_token` the token that it takes for the requests of its
    owner, which the docstring of `jobos.server.app` lists. With the two a pass reads what the
    server derived itself, such as a job's meetings, and writes a note where the owner's
    commands and the job's agent find it.
    """

    def __init__(self, name: str, options: dict, store: Store, archive: Archive, ffmpeg: str,
                 server: str, owner_token: str):
        self.name = name
        self.options = copy.deepcopy(options)
        self.log = logging.getLogger(f"{log.name}.{name}")
        self.directory = files.private_dir(archive.root / "passes" / name)
        self.server = server
        self.owner_token = owner_token
        self._store = store
        self._archive = archive
        self._ffmpeg = ffmpeg

    @property
    def ffmpeg(self) -> str | None:
        """The path of the ffmpeg that the server cuts pictures with; None while there is
        none. It is looked for each time, so one that is installed later is found."""
        return programs.find(self._ffmpeg)

    def jobs(self) -> list[dict]:
        """The jobs, each with its short name (`slug`), its `name` and `created_at`."""
        return self._store.jobs()

    def clients(self) -> list[Client]:
        """The paired computers of every job, also those whose pairing has ended. A computer
        that was paired again is there once for each pairing."""
        return self._store.clients()

    def arrived(self, after: int, limit: int = 100, job: str | None = None) -> list[dict]:
        """The recordings whose `arrival` is larger than `after`, the oldest arrival first and
        `limit` of them at most: of every job, or of `job` alone.

        Each is a row of the records with one key more, `path`: where the archive has the
        file, and None where the server has deleted it since. A pass that keeps the arrival
        of the last row it has worked through, and asks for what is above it the next time,
        is given every recording once, and again when it is delivered again.
        """
        found = self._store.arrived(after, limit, job)
        for segment in found:
            segment["path"] = self._path(segment)
        return found

    def _path(self, segment: dict) -> Path | None:
        if segment["pruned_at"] is not None:
            return None
        try:
            return self._archive.path(segment["job"], segment["client"], segment["name"])
        except ArchiveError:
            # A row that names no file the archive could have. Raised here, the error would
            # come back at every question, and the pass would never see what follows the row.
            return None

    def frame(self, job: str, at: int, clients: Collection[str] | None = None,
              width: int | None = None) -> bytes:
        """The screen of the job's computer at the moment `at`, in seconds since 1970, as a
        JPEG. `clients` are the identifiers of the pairings to look in, for a moment at which
        more than one computer recorded, and `width` scales the picture.

        Where there is no picture to give, the error that is raised has a `code`, a stable
        word: `no_picture`, `not_kept`, `several_clients`, `no_ffmpeg` or `timeout`.
        """
        return timeline.frame(self._store, self._archive, job, at, clients, width, self._ffmpeg)


def options(settings: dict) -> dict[str, dict]:
    """The `passes` part of the server's settings: the options of each pass that they name,
    by the name; empty where they name none."""
    return settings.get("passes") or {}


def _unused(name: str, packages: list[str]) -> str | None:
    """Why the name that `packages` register is not used, None where it is."""
    if bad_slug(name):
        # The rule for a job's short name, for the same reason: it names a directory too.
        return (f"The name {name} is not used: a pass keeps its files in a directory of its "
                "name, and such a name is lower-case letters, digits and hyphens, at most 63, "
                "does not start with a hyphen and is none that Windows keeps for a device.")
    if len(packages) > 1:
        return (f"The name {name} is registered more than once, by {engines._and(packages)}, so "
                "it is used from none of them. Uninstall all but one.")
    return None


def registered() -> tuple[list[engines.Entry], str | None]:
    """The names that installed packages register in the group, in their order, and None. Where
    the group could not be read there are no names, and one sentence says why.

    The group is read anew by each call. That loads no pass and runs nothing of any package.
    """
    found = []
    try:
        for name, points in sorted(entrypoints.points(GROUP).items()):
            named = engines._once(sorted(((engines._package(point), point) for point in points),
                                         key=lambda pair: pair[0]))
            packages = [package for package, _ in named]
            unused = _unused(name, packages)
            found.append(engines.Entry(name, ", ".join(packages), unused=unused,
                                       point=None if unused else named[0][1]))
    except Exception as error:
        # Metadata that is damaged in one installed package can make all of it unreadable.
        return [], ("The passes that installed packages register could not be read, so none is "
                    f"known: {engines._said(error)}")
    return found, None


def _unregistered(name: str, entries: list[engines.Entry]) -> str:
    """What is said of a name in the settings that no package registers."""
    names = [entry.name for entry in entries if not entry.unused]
    there = (f": there {'is' if len(names) == 1 else 'are'} {engines._and(names)}" if names
             else " or any other")
    return (f"The setting `passes` names {name!r}, and no pass is registered under that name"
            f"{there}. A pass of a package that was installed since the server started is found "
            "when the server is started again.")


def listed(settings: dict) -> tuple[list[dict], str | None]:
    """The passes as `jobos server passes` lists them, and the sentence of `registered` where
    the group could not be read.

    Each is an object with its `name`, its `source` (the name and the version of the
    package), whether the settings name it (`chosen`), whether it is `used`, and `says`: why a
    name is not used, and None for one that is. The names in the settings that nothing
    registers follow the registered ones, with no `source`. No pass is loaded.
    """
    entries, unread = registered()
    wanted = options(settings)
    found = [{"name": entry.name, "source": entry.source, "chosen": entry.name in wanted,
              "used": entry.unused is None, "says": entry.unused} for entry in entries]
    if unread is None:
        known = {entry.name for entry in entries}
        found += [{"name": name, "source": None, "chosen": True, "used": False,
                   "says": _unregistered(name, entries)} for name in wanted if name not in known]
    return found, unread
