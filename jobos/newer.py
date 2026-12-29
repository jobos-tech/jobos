"""Whether there is a newer JobOS: one look a day, where the person has asked for it.

JobOS changes often, and an installed one does not bring itself up to date. So a person can have it
look once a day whether there is a newer one. One look is one request to GitHub for the newest
commit of the main branch, and what it sends is the same for every JobOS (`_newest`).

A look means something only where `jobos update` would bring that commit, which is so for a JobOS
that was installed from the packed archive of the main branch, as the install line does it. One that
was installed from anywhere else is left alone (`installed`).

Two files are kept. The person's answer is in the configuration directory (`wanted`), and only a
command writes it. What the last look found is in the state directory (`last`), and only `look`
writes it. In one file a look that ends as the person switches it off would switch it on again.
"""

from __future__ import annotations

import http.client
import json
import re
import time
from calendar import timegm
from pathlib import Path
from typing import NamedTuple

from jobos import about, files, paths

HOST = "api.github.com"
NEWEST = "/repos/jobos-tech/jobos/commits?sha=main&per_page=1"
"""What GitHub is asked for: a list of the commits of the main branch that ends after the newest
one. The request for that commit itself would bring every change in it as well."""

HEADERS = {"User-Agent": "jobos", "Accept": "application/vnd.github+json"}
"""GitHub refuses a request that does not name its program. The version is not in the name, because
it would tell one JobOS from another."""

SECONDS = 10
"""How long GitHub is waited for at each step of the request."""

MOST_BYTES = 100_000
"""How long an answer may be. One commit is about five thousand bytes, and more where its message is
long."""

DAY = 86400


class Look(NamedTuple):
    """What is kept of the last look."""

    at: float
    """When it was made, in seconds since 1970."""

    installed: str
    """The commit of the JobOS that was installed then. What was found is held against that one, so
    after an update it says nothing until the next look."""

    newest: str | None
    """The newest commit, as this look or an earlier one beside the same JobOS found it. None where
    none has."""

    date: float | None
    """When that commit was made, in seconds since 1970."""

    answered: bool
    """Whether GitHub gave this look an answer that it could use."""


def _now() -> float:
    return time.time()


# -- the person's answer ---------------------------------------------------------------------

def wanted(dirs: paths.Dirs) -> bool | None:
    """Whether the person wants JobOS to look. None as long as nobody has said."""
    found = files.read_json(dirs.config / "look.json")
    wants = found.get("look") if isinstance(found, dict) else None
    return wants if isinstance(wants, bool) else None


def want(dirs: paths.Dirs, look: bool) -> None:
    """Keep the person's answer."""
    files.write_json(dirs.config / "look.json", {"look": look})


# -- the look --------------------------------------------------------------------------------

def installed() -> str | None:
    """The commit of the installed JobOS, where `jobos update` brings the newest commit of the main
    branch in its place. None for a JobOS that was installed from anything but the archive that the
    install line takes: a clone, another address, or the archive of one commit."""
    from jobos.server import engines

    return about._packed() if about.origin().get("url") == engines.REPOSITORY else None


def last(dirs: paths.Dirs) -> Look | None:
    """What is kept of the last look; None where there was none."""
    found = files.read_json(dirs.state / "newer.json")
    try:
        return Look(*(found[name] for name in Look._fields))
    except (KeyError, TypeError):
        return None


def _keep(dirs: paths.Dirs, look: Look) -> None:
    files.write_json(dirs.state / "newer.json", look._asdict())


def look(dirs: paths.Dirs) -> None:
    """Look whether there is a newer JobOS, where the person wants it, where it means something for
    the installed one, and where the last look was a day ago.

    A look that got no answer is not made again before the next day. What an earlier one has found
    stays then, as long as the same JobOS is installed. Raises `OSError` where the look cannot be
    written down, and has asked nobody then."""
    if not wanted(dirs):
        return
    earlier, now = last(dirs), _now()
    # One that is still to come was written down by a clock that has been set back since.
    if earlier is not None and 0 <= now - earlier.at < DAY:
        return
    commit = installed()
    if commit is None:
        return
    known = ((earlier.newest, earlier.date)
             if earlier is not None and earlier.installed == commit else (None, None))
    # Before anybody is asked: a program that is ended in the middle has made its look, and so has
    # one that could not write down more than this.
    _keep(dirs, Look(now, commit, *known, answered=False))
    found = _newest()
    if found is not None:
        _keep(dirs, Look(now, commit, *found, answered=True))


def _connection() -> http.client.HTTPSConnection:
    return http.client.HTTPSConnection(HOST, timeout=SECONDS)


def _newest() -> tuple[str, float] | None:
    """Ask GitHub for the newest commit of the main branch and return it with the moment at which it
    was made. None where no answer comes that has both, each in the form in which GitHub writes it:
    both are shown to a person, so nothing else of an answer goes any further.

    The request has a line that names what is asked for, the name of the host, `HEADERS`, and one
    that says that the answer is to come as it is, which Python adds to every request."""
    connection = _connection()
    try:
        connection.request("GET", NEWEST, headers=HEADERS)
        response = connection.getresponse()
        said = response.read(MOST_BYTES + 1)
        if response.status != 200 or len(said) > MOST_BYTES:
            return None
        [newest] = json.loads(said)
        date = timegm(time.strptime(newest["commit"]["committer"]["date"], "%Y-%m-%dT%H:%M:%SZ"))
        return (newest["sha"], date) if re.fullmatch("[0-9a-f]{40}", newest["sha"]) else None
    except Exception:
        # No network, no answer in time, a certificate that the system does not know, or whatever
        # else came in the place of the answer. It is another's, so no form of it is ruled out.
        return None
    finally:
        connection.close()
