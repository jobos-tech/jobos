"""Whether there is a newer JobOS: one look a day, where the person has asked for it.

JobOS changes often, and an installed one does not bring itself up to date. So a person can have it
look once a day whether there is a newer one. One look is one request to GitHub for the newest
commit of the main branch, and what it sends is the same for every JobOS (`_newest`). A server and
a recorder make it while they run (`start`), and no command does or waits for it.

A look means something only where `jobos update` would bring that commit, which is so for a JobOS
that was installed from the packed archive of the main branch, as the install line does it. One that
was installed from anywhere else is left alone (`installed`).

Two files are kept. The person's answer is in the configuration directory (`wanted`), and only a
command writes it. What the last look found is in the state directory (`last`), and only `look`
writes it. In one file a look that ends as the person switches it off would switch it on again.
"""

from __future__ import annotations

import contextlib
import http.client
import json
import random
import re
import threading
import time
from calendar import timegm
from pathlib import Path
from typing import NamedTuple

from jobos import about, files, network, paths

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

BETWEEN = (60, 3600)
"""The shortest and the longest time in seconds after which a server or a recorder asks again
whether a look is due. Each wait is drawn anew, so that the computers of an office, which start at
the same hour and have one address together, do not ask GitHub at the same moment. The time that a
computer sleeps is in no wait, so none is as long as a day."""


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

    silent_since: float | None
    """When the first of the looks was made that have got no answer they could use since. None where
    this one has got one."""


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
    silent = now if earlier is None or earlier.silent_since is None else earlier.silent_since
    # Before anybody is asked: a program that is ended in the middle has made its look, and so has
    # one that could not write down more than this.
    _keep(dirs, Look(now, commit, *known, silent_since=silent))
    found = _newest()
    if found is not None:
        _keep(dirs, Look(now, commit, *found, silent_since=None))


def watch(stop: threading.Event, dirs: paths.Dirs) -> None:
    """Make the look of each day once it is due, until `stop` is set."""
    while not stop.wait(random.uniform(*BETWEEN)):
        # A disk that is full or away for now is no reason to end. The next pass tries again.
        with contextlib.suppress(OSError):
            look(dirs)


def start(stop: threading.Event, dirs: paths.Dirs) -> threading.Thread:
    """Run `watch` in a thread of its own. A program that ends need not wait for it.

    The server and the recorder of a computer each do this. What is kept of a look is one file for
    both, so the first of them whose turn comes makes the look of the day, and the other one finds
    it made."""
    thread = threading.Thread(target=watch, args=(stop, dirs), name="jobos-newer", daemon=True)
    thread.start()
    return thread


# -- what is said of it ----------------------------------------------------------------------

def _date(seconds: float) -> str:
    """The date of a moment by this computer's clock, such as `30 December`."""
    there = time.localtime(seconds)
    return f"{there.tm_mday} {time.strftime('%B', there)}"


def day(dirs: paths.Dirs) -> str | None:
    """The date of the newer JobOS that the last look has found. None where it has found none,
    where the person wants no look any more, and where `jobos update` would not bring it: another
    JobOS is installed by now, or this one was installed to stay at its commit.

    A file that cannot be read says nothing either: this is an addition to what a person asked."""
    with contextlib.suppress(OSError):
        found = last(dirs)
        # What was installed from where is asked last, because that alone takes some time.
        if (found is not None and found.newest not in (None, found.installed) and wanted(dirs)
                and found.installed == installed()):
            return _date(found.date)
    return None


def line(dirs: paths.Dirs) -> str | None:
    """What the status says of it: that there is a newer JobOS, and what brings it, or that for a
    week no look has got an answer. A person would take silence for the word that this JobOS is the
    newest, and it can last for good: where a network lets nothing through to GitHub, or where the
    system does not know the root of its certificate. None where neither is so."""
    if newest := day(dirs):
        return f"There is a newer JobOS, from {newest}. `jobos update` brings it."
    with contextlib.suppress(OSError):
        found = last(dirs)
        if (found is not None and found.silent_since is not None and wanted(dirs)
                and _now() - found.silent_since >= 7 * DAY and installed() is not None):
            return (f"JobOS has not been able to find out since {_date(found.silent_since)} "
                    "whether there is a newer one: `jobos update` tries it in another way.")
    return None


QUESTION = "May JobOS ask GitHub daily for a newer one? It sends nothing about you. [Y/n]"
"""The one question. With the blank behind it, it is one row of a terminal of 80 columns."""

ON = ("JobOS asks GitHub once a day whether there is a newer one, while its server or its recorder "
      "runs. `jobos update --look off` ends that.")
OFF = ("JobOS does not look for a newer one. `jobos update --look on` has it ask GitHub once a "
       "day, and that sends nothing about you or this computer.")


def unsaid(dirs: paths.Dirs) -> bool:
    """Whether the person is still to be asked: nobody has said anything so far, and a look means
    something for the installed JobOS."""
    return wanted(dirs) is None and installed() is not None


def ask(dirs: paths.Dirs, terminal=None) -> None:
    """Ask the person whether JobOS shall look, where that is still to be asked, and keep the
    answer. Enter is a yes. Whoever leaves the question with a Ctrl-C has given no answer and is
    asked the next time, and what the command has done before stays done. `terminal` is the one of
    the setup (`jobos.setup.Terminal`)."""
    from jobos.setup import Terminal        # which uses this module itself

    terminal = terminal or Terminal()
    if not terminal.interactive() or not unsaid(dirs):
        return
    try:
        while (answer := terminal.line(QUESTION).lower()) not in ("", "y", "yes", "n", "no"):
            terminal.say("Type y or n, or press Enter for y.")
    except (KeyboardInterrupt, EOFError):
        print()     # below the question
        return
    want(dirs, answer not in ("n", "no"))
    terminal.say(ON if wanted(dirs) else OFF)


def _why_not() -> str | None:
    """Why no look is made for the installed JobOS, as a part of a sentence. None where one is."""
    from jobos import update        # which uses this module itself

    if installed() is not None:
        return None
    commit = update._fixed_commit()
    if commit:
        return f"it was installed from one fixed commit, {commit[:7]}, and stays at it"
    if "dir_info" in about.origin():
        return "it was installed from a directory of this computer"
    return "it was not installed from the archive that the install line takes"


def _account(dirs: paths.Dirs) -> list[str]:
    """Whether JobOS looks, or why not, when it last did, and what came of it."""
    why = _why_not()
    if why:
        return [f"JobOS does not look for a newer one: {why}."]
    if not wanted(dirs):
        return [OFF]
    found = last(dirs)
    if found is None:
        return [ON, "It has not looked yet. The first look comes within about an hour."]
    came = (", and got no answer that it could use" if found.silent_since is not None else
            ", before this JobOS was installed" if found.installed != installed() else
            ", and this JobOS was the newest" if found.newest == found.installed else "")
    at = time.strftime("%H:%M", time.localtime(found.at))
    return [ON, f"It last looked on {_date(found.at)} at {at}{came}.",
            *filter(None, [line(dirs)])]


def command(dirs: paths.Dirs, switch: str | bool) -> int:
    """`jobos update --look`: with `on` or `off` keep that as the person's answer, and in every case
    say how it stands. Returns the status of the command."""
    if switch in ("on", "off"):
        want(paths.prepare(dirs), switch == "on")
    print("\n".join(_account(dirs)))
    return 0


# -- GitHub ----------------------------------------------------------------------------------

def _connection() -> http.client.HTTPSConnection:
    """The way to GitHub: through the proxy that is named for such an address, by the variables that
    uv goes by or in the system's settings, and straight where there is none or where GitHub is an
    exception from it.

    The proxy is asked to pass the connection on. It is told the name of the host and, where its
    address has them, the name and the password for itself. Behind it the connection is encrypted
    as without one, so it can read nothing of the request, and GitHub is sent what it is always
    sent. Python has no words for a proxy that speaks SOCKS or that wants to be spoken to over TLS
    itself. There is no way where one of these is named, and none around it: whoever set it can want
    that no site learns the address of this computer's network."""
    import base64
    from urllib import parse, request

    named = request.getproxies()
    # Where the settings of a computer name one of SOCKS alone, only the name of the entry says so:
    # on a Mac Python gives it an address that begins with `http://`.
    address = named.get("https") or named.get("all") or (named.get("socks") and "socks://")
    checks = network.context()
    if not address or request.proxy_bypass(HOST):
        return http.client.HTTPSConnection(HOST, timeout=SECONDS, context=checks)
    proxy = parse.urlsplit(address if "://" in address else f"http://{address}")
    if proxy.scheme != "http" or not proxy.hostname:
        raise ValueError("a proxy to which Python cannot speak")
    connection = http.client.HTTPSConnection(proxy.hostname, proxy.port or 80, timeout=SECONDS,
                                             context=checks)
    word = ":".join(parse.unquote(part or "") for part in (proxy.username, proxy.password))
    connection.set_tunnel(HOST, headers={} if word == ":" else {
        "Proxy-Authorization": f"Basic {base64.b64encode(word.encode()).decode()}"})
    return connection


def _newest() -> tuple[str, float] | None:
    """Ask GitHub for the newest commit of the main branch and return it with the moment at which it
    was made. None where no answer comes that has both, each in the form in which GitHub writes it.
    So no text of somebody else's server goes any further.

    The request has a line that names what is asked for, the name of the host, `HEADERS`, and one
    that says that the answer is to come as it is, which Python adds to every request."""
    try:
        with contextlib.closing(_connection()) as connection:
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
        # else came in the place of the answer. It is another's, so no form of it is ruled out. Nor
        # is an address of a proxy that is none. It can hold a password, so nothing is said of it.
        return None
