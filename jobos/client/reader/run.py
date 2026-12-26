"""The reader as a running thing.

The switch is one file of the client's configuration directory, and it is the person's:
whether the reader is on, since when, and the names by which their own messages are known.
Nothing that was read is kept on this computer.

The reader works in one tab of the person's own browser, in the background. `Page` finds that
tab or makes it, and says when the page in it can be read. It never starts a browser, and it
does nothing in a tab that the person is looking at.

`make_pass` is one pass: it asks the server what is known, reads what is new, and delivers it.
What a page says goes into the delivery and nowhere else. An error says what is wrong in words
of this module's or the browser's, and never in a page's.
"""

from __future__ import annotations

import contextlib
import time
from collections import Counter
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable, Iterable, Iterator

from jobos import files, paths
from jobos.client.api import PASS_BYTES, Api, encoded
from jobos.client.reader import browser as browsers
from jobos.client.reader import teams
from jobos.client.reader import teams_scripts as scripts
from jobos.client.reader.browser import Browser, BrowserError, Tab

SOURCE = "teams"
"""The application whose chats are read, as the server names it."""

BLANK = ("", "about:blank")
"""The addresses of a tab that shows nothing."""

LOOK_EVERY = 1.0
"""Seconds between two looks at a page whose list has no rows yet."""

RELOAD_AFTER = 8.0
"""Seconds without rows after which the application is loaded again, once a pass."""

READY_SECONDS = 40.0
"""Seconds without rows after which a pass gives the page up."""

LEASE_SECONDS = 20.0
"""How long a pass waits for another program that works with the same job's browser session."""

LEASE_EVERY = 0.5
"""Seconds between two tries for the lease."""

MARK_SECONDS = 15.0
"""Seconds that the browser is given beyond those of the reads. A read that began in time may
have an unread mark to give back at its end."""

ERRORS = ("not_installed", "too_old", "not_connected", "signed_out", "not_ready", "busy",
          "shown", "deadline", "refused", "script", "failed")
"""The words for why a pass failed that are delivered. Any other is delivered as `failed`."""

PAGE_FAULTS = ("script", "failed", "deadline")
"""The codes of a script that did not run in the page, where the page may be the reason. The
browser unloads pages and lets them crash, and loading the page again brings it back."""


# -- the switch ----------------------------------------------------------------------------

@dataclass(frozen=True)
class Switch:
    """Whether the reader is on, as the person has set it on this computer."""

    on: bool = False
    since: int = 0
    """When it was last switched on, in milliseconds since 1970 by this computer's clock. A
    message is work only if it was sent later."""
    names: tuple[str, ...] = ()
    """The names the chats show for the person. A message by one of them is their own."""
    source: str = SOURCE


def switch_file(dirs: paths.Dirs) -> Path:
    return dirs.config / "reader.json"


def switch(dirs: paths.Dirs) -> Switch:
    """The switch as it stands. A file that is missing, that cannot be read or that holds
    anything but a whole switch reads as a reader that is off and was never on."""
    try:
        found = files.read_json(switch_file(dirs))
    except OSError:
        return Switch()
    if not isinstance(found, dict):
        return Switch()
    on, since, names = found.get("on"), found.get("since"), found.get("names")
    if (isinstance(on, bool) and type(since) is int and since > 0
            and isinstance(names, list) and names
            and all(isinstance(name, str) and name.strip() for name in names)
            and found.get("source") == SOURCE):
        return Switch(on, since, tuple(names))
    return Switch()


def switch_on(dirs: paths.Dirs, names: Iterable[str],
              clock: Callable[[], float] | None = None) -> Switch:
    """Switch the reader on from the clock's present moment, for the person whom the chats
    show under `names`. Switched on again, it goes by the new moment and the new names.

    Raises `ValueError` for no name or an empty one: without a name the person's own
    messages would be taken for other people's.
    """
    kept = tuple(" ".join(name.split()) for name in names)
    if not kept or not all(kept):
        raise ValueError("the reader needs the name that the chats show for you, and an "
                         "empty one names nobody")
    now = time.time() if clock is None else clock()
    return _keep(dirs, Switch(True, int(now * 1000), kept))


def switch_off(dirs: paths.Dirs) -> Switch:
    """Switch the reader off. The names and the moment it was last switched on stay."""
    return _keep(dirs, replace(switch(dirs), on=False))


def _keep(dirs: paths.Dirs, made: Switch) -> Switch:
    files.write_json(switch_file(dirs), {"on": made.on, "since": made.since,
                                         "names": list(made.names), "source": made.source},
                     private=True)
    return made


# -- the tab -------------------------------------------------------------------------------

class Page:
    """The one tab a pass works in, and the care for it.

    The reader's tabs are those of its session in the browser. The one it works in is found
    by its address, so nothing about it has to be kept between two passes. The address says
    where a tab was sent and not what stands there: a page that did not load keeps its
    address, and a page can go on to another. So the page is asked for its host before
    anything is read in it.

    `ready` gives the rows of the list. After it, or after it has failed, `tab` is the tab it
    took and `seen` what the last look at the page gave; each is None where it did not come
    to that.
    """

    def __init__(self, browser: Browser, clock=time):
        self.browser, self.clock = browser, clock
        self.tab: Tab | None = None
        self.seen: dict | None = None
        self._fresh = False                 # this pass has loaded the application in the tab
        self._again = False                 # and has loaded it once more
        self._twice = False                 # the tabs were gone through a second time
        self._sizeless: set[str] = set()    # tabs that a step has found to be unloaded

    def ready(self) -> list[dict]:
        """The rows of the chat list, as soon as the application shows them in the reader's
        tab.

        Raises a `BrowserError` where it does not come to that: `signed_out` where the
        application asks for a sign-in, `shown` where the person is looking at the tab,
        `not_ready` where the application or its list does not come, `closed` where the
        person closes the tab meanwhile, and any code of the browser's own.

        A tab that is no longer the one that was found, or that the browser has unloaded, is
        nobody's doing. The tabs are gone through again for it, once a pass.
        """
        while True:
            try:
                self._take()
                return self._rows()
            except BrowserError as error:
                if error.code not in ("replaced", "unloaded") or self._twice:
                    raise
                self._twice = True
                if error.code == "unloaded":
                    self._sizeless.add(self.tab.id)

    def _take(self) -> None:
        """Find the reader's tab among those of its session, or make it.

        A tab at the application is taken as it is. An unloaded one is not: it can be loaded
        again and still draws no frame and takes no click, so a new tab takes its place. Where
        the application has gone on to its sign-in, a new tab would end there too, so the tab
        is left for the person. A tab with any other page is left alone: the person may have
        gone there in it.
        """
        tabs = self.browser.tabs()
        own = [tab for tab in tabs if teams.place(tab.url) == teams.APPLICATION]
        empty = [tab for tab in tabs if tab.url in BLANK]
        usable = [tab for tab in own if self._whole(tab)]
        spare = [tab for tab in empty if self._whole(tab) and not own]
        self._fresh = not usable
        if usable:
            self.tab = usable[0]
        elif not own and any(teams.place(tab.url) == teams.SIGN_IN_PAGE for tab in tabs):
            raise _signed_out()
        elif spare:
            self.tab = spare[0]
            self._load()
        else:
            self.tab = self.browser.open(teams.ADDRESS)
        for tab in own + empty:
            if tab.id != self.tab.id:
                self._close(tab)

    def _whole(self, tab: Tab) -> bool:
        """Whether `tab` draws and takes clicks: the browser has never unloaded it. One that
        was loaded again since is loaded in the list, and is known by the step that failed."""
        return tab.loaded and tab.id not in self._sizeless

    def _close(self, tab: Tab) -> None:
        """Close a tab of the reader's that it does not need. A fault that makes a tab at each
        pass would fill the person's browser otherwise. One that the person may be looking at
        stays, and so does one that cannot be closed now: the next pass finds it again."""
        with contextlib.suppress(BrowserError):
            # A script would load the page of an unloaded tab again. Nobody looks at one.
            if not tab.loaded or self._hidden(tab):
                self.browser.close(tab)

    def _rows(self) -> list[dict]:
        """Look at the page until its list has rows."""
        waiting = None
        while True:
            try:
                self.seen = teams.look(self.browser, self.tab)
            except BrowserError as error:
                if error.code not in PAGE_FAULTS or self._again:
                    raise
                self._load_again()
                continue
            if self.seen["visibility"] != "hidden":
                raise _shown()
            where = teams.place("https://" + self.seen["host"])
            if where == teams.SIGN_IN_PAGE:
                raise _signed_out()
            if where != teams.APPLICATION:
                if self._again:
                    # Left open, the tab would stand at a page that the next pass leaves
                    # alone, and that pass would open one more.
                    self._close(self.tab)
                    raise BrowserError("not_ready", "The address of Teams led to another page "
                                       "in the reader's tab in Chrome, also when it was loaded "
                                       "again. Open Teams in a tab of your own to see what is "
                                       "there.")
                self._load_again()
                continue
            if self.seen["rows"]:
                return self.seen["rows"]
            now = self.clock.monotonic()
            waiting = now if waiting is None else waiting
            if now - waiting >= READY_SECONDS:
                raise BrowserError("not_ready", "Teams showed no list of chats in the reader's "
                                   f"tab in Chrome for {now - waiting:.0f} seconds.")
            # An application that this pass has loaded is still starting, and would begin anew.
            if now - waiting >= RELOAD_AFTER and not self._fresh and not self._again:
                self._load_again()
            self.clock.sleep(LOOK_EVERY)

    def _load_again(self) -> None:
        self._again = True
        self._load()

    def _load(self) -> None:
        """Load the application in the reader's tab, unless the person is looking at it. A
        page in which no script runs cannot say so. It is loaded all the same: nothing else
        brings it back."""
        try:
            hidden = self._hidden(self.tab)
        except BrowserError as error:
            if error.code not in PAGE_FAULTS:
                raise
            hidden = True
        if not hidden:
            raise _shown()
        self.browser.load(self.tab, teams.ADDRESS)

    def _hidden(self, tab: Tab) -> bool:
        return self.browser.evaluate(tab, scripts.HIDDEN) is True


def _signed_out() -> BrowserError:
    return BrowserError("signed_out", "Teams asks for a sign-in in the reader's tab in Chrome. "
                                      f"The tab is in the group {browsers.GROUP}: sign in "
                                      "there, and the reader goes on.")


def _shown() -> BrowserError:
    return BrowserError("shown", "The reader's tab in Chrome was in front, and the reader does "
                                 "nothing in a tab that somebody may be looking at.")


# -- one pass ------------------------------------------------------------------------------

@contextlib.contextmanager
def lease(directory: Path, clock=time) -> Iterator[None]:
    """Hold the lease on a job's session in the browser. `directory` is the reader's directory
    for the job, `ChromeUse.directory`.

    The session has one caller at a time: the first tab of a new one ends the session, and
    with it the tabs of any other. The lease is the lock that a recorder takes on its ring,
    taken on this directory instead. The system gives it up when the process ends, however it
    ends. Raises a `BrowserError` with the code `busy` where another program keeps it for
    `LEASE_SECONDS`.
    """
    from jobos.client.recorder import AlreadyRunning, supervisor

    began = clock.monotonic()
    while True:
        try:
            held = supervisor.claim(str(files.private_dir(directory)))
            break
        except AlreadyRunning:
            if clock.monotonic() - began >= LEASE_SECONDS:
                raise BrowserError("busy", "Another program of JobOS worked with the reader's "
                                   f"tab in Chrome, also after {LEASE_SECONDS:.0f} seconds of "
                                   "waiting.") from None
        except OSError as error:
            raise BrowserError("failed", f"The reader's directory {directory} could not be "
                               f"locked: {error.strerror or type(error).__name__}.") from None
        clock.sleep(LEASE_EVERY)
    with held:
        yield


def make_pass(browser: browsers.ChromeUse, api: Api, switched: Switch,
              clock=time) -> tuple[dict, dict]:
    """Make one pass of the reader: read what is new in the person's chats and deliver it.

    Returns the delivery, as `Api.reader_pass` takes it, and what the server answered to it. A
    pass that read nothing is delivered as well, with `ok` false, a word for the reason in
    `error` and a sentence for a person in `detail`.

    Raises `Unreachable` or `Refused` where the server gives no plan, and nothing is asked of
    the browser then, or where it does not take the delivery. What was read is dropped then:
    the server holds what it held before, so a later pass reads the same messages again.

    `clock` is the `time` module, or anything else with its `monotonic` and `sleep`.
    """
    began = clock.monotonic()
    found, error, detail = {"list": [], "reads": []}, "", ""
    with contextlib.ExitStack() as held:
        try:
            held.enter_context(lease(browser.directory, clock))
            began = clock.monotonic()
            plan = api.reader_plan(switched.source)
            found = _read(browser, plan, switched, clock)
            error, detail = _outcome(found)
        except BrowserError as fault:
            error, detail = _told(fault)
        delivery = {"source": switched.source, "since": switched.since,
                    "self": list(switched.names), "ok": not error, "error": error,
                    "detail": detail, "seconds": round(clock.monotonic() - began, 3),
                    "frames": dict(browser.frames), "list": found["list"],
                    "reads": list(found["reads"])}
        while delivery["reads"] and len(encoded(delivery)) > PASS_BYTES:
            delivery["reads"].pop()     # it is not filed, so a later pass reads it again
        return delivery, api.reader_pass(delivery)


def _read(browser: Browser, plan: dict, switched: Switch, clock) -> dict:
    """The list and the reads of a pass, as `teams.read` gives them. `closed` is true where
    the person closed the reader's tab meanwhile.

    The pass ends with its tab. The reads that were made before are kept. The chats after them
    were not reached and did not fail, so they are left out, and so is the one at hand, unless
    it has a mark to tell of.
    """
    page = Page(browser, clock)
    rows = page.ready()
    browser.deadline = clock.monotonic() + plan["limits"]["seconds"] + MARK_SECONDS
    try:
        found = teams.read(browser, page.tab, rows, plan, max(plan["since"], switched.since),
                           clock)
    finally:
        browser.deadline = None
    for number, read in enumerate(found["reads"]):
        if read.get("error") == "closed":
            return {**found, "closed": True,
                    "reads": found["reads"][:number] + ([read] if read.get("mark") else [])}
    return {**found, "closed": False}


def _outcome(found: dict) -> tuple[str, str]:
    """The word and the sentence for why a pass that had the list failed. Both are empty where
    it did not: it read a chat, or had none to open."""
    tried = [read for read in found["reads"] if not read.get("skipped")]
    if any(read["ok"] for read in tried):
        return "", ""
    if found["shown"]:
        return _told(_shown())
    if found["closed"]:
        return _told(browsers.closed())
    if not tried:
        return "", ""
    counts = Counter(read["error"] for read in tried).most_common()
    return "failed", (f"{len(tried)} chat{'' if len(tried) == 1 else 's'} could not be read: "
                      + ", ".join(f"{count} {word}" for word, count in counts) + ".")


def _told(fault: BrowserError) -> tuple[str, str]:
    """The word and the sentence with which a fault that ended a pass is delivered."""
    if fault.code == "closed":
        return "failed", ("The reader's tab was closed in Chrome, and the pass ended there. The "
                          "next pass opens a new one.")
    return fault.code if fault.code in ERRORS else "failed", fault.message
