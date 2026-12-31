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

`Worker` makes a pass every minute while the reader is switched on and the computer is paired
and not paused. `jobos client run` runs it in a thread of its own (`start`). What the last pass
was is kept in one file of the state directory (`last_pass`), in numbers and in the words for
what went wrong. The same file has what the server said with the last plan of the tasks that are
the person's (`yours`), because JobOS's icon asks no server. The switch and that file belong to
the pairing and are removed with it.
"""

from __future__ import annotations

import contextlib
import logging
import threading
import time
import traceback
from collections import Counter
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable, Iterable, Iterator, NamedTuple

import jobos
from jobos import files, paths
from jobos.client import pairing
from jobos.client.api import PASS_BYTES, Api, Refused, Unreachable, encoded
from jobos.client.reader import browser as browsers
from jobos.client.reader import teams
from jobos.client.reader import teams_scripts as scripts
from jobos.client.reader.browser import Browser, BrowserError, ChromeUse, Tab
from jobos.client.run import ENDED, forget_ended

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

NO_FAULT = ("busy", "shown")
"""Those of them that are nobody's fault: another program had the browser, or the person was
looking at the reader's tab. The server counts them apart as well."""

PAGE_FAULTS = ("script", "failed", "deadline")
"""The codes of a script that did not run in the page, where the page may be the reason. The
browser unloads pages and lets them crash, and loading the page again brings it back."""

GONE = {error.code: error for error in (browsers.closed(), browsers.replaced(),
                                        BrowserError("not_connected", browsers.CLOSED))}
"""The faults after which the reader's tab is gone, by their codes: the person closed the tab or
the browser, or the browser was started again."""

EVERY = 60.0
"""Seconds from the start of one pass to the start of the next."""

PAUSE = 5.0
"""Seconds after a pass that took longer than that."""

LOOK = 3.0
"""Seconds between two looks at the switch, the pairing and the pause. What the person changes
takes effect within ten seconds, in which the chat at hand is brought to its end as well."""

END_SECONDS = 10.0
"""How long the end of the browser's session may take, and how long a client that ends waits
for the reader."""

COUNT_SECONDS = 600
"""For how long it counts what the server has said of the person's tasks with a plan. A reader that
works asks for a plan each minute."""

log = logging.getLogger("jobos.client")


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
                if error.code not in PAGE_FAULTS:
                    raise
                if self._again:
                    self._give_up(error)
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

    def _give_up(self, error: BrowserError) -> None:
        """Close the reader's tab where the browser keeps its tool out of it, as it does
        beside a frame of another extension: no load changes that, and a new tab is like any
        other. The next pass opens one.

        `error` is what the look at the page still ended with after the application was loaded
        again. A script that failed by itself would fail in a new tab too. A tab that this
        pass has opened stays: on a slow computer the application answers only once it has
        started, and it goes on starting until the next pass.
        """
        if error.code == "script" or self._fresh:
            return
        self._unseen()
        with contextlib.suppress(BrowserError):
            self.browser.close(self.tab)

    def _load_again(self) -> None:
        self._again = True
        self._load()

    def _load(self) -> None:
        """Load the application in the reader's tab, unless the person is looking at it."""
        self._unseen()
        self.browser.load(self.tab, teams.ADDRESS)

    def _unseen(self) -> None:
        """End the pass where the person is looking at the reader's tab. A page in which no
        script runs cannot say so, and passes: nothing else would ever bring it back."""
        try:
            hidden = self._hidden(self.tab)
        except BrowserError as error:
            if error.code not in PAGE_FAULTS:
                raise
            hidden = True
        if not hidden:
            raise _shown()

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

class Ended(Exception):
    """The reader is not to go on, so a pass was left. Nothing of it is delivered."""


class _Left:
    """The clock of a pass that is left as soon as `goes_on` says no: the next pause in it
    raises `Ended`."""

    def __init__(self, clock, goes_on: Callable[[], bool]):
        self.clock, self.goes_on = clock, goes_on

    def monotonic(self) -> float:
        return self.clock.monotonic()

    def sleep(self, seconds: float) -> None:
        if not self.goes_on():
            raise Ended()
        self.clock.sleep(seconds)


class _Up(_Left):
    """The same for the reads of a pass, which are not left in the middle: the one at hand may
    have taken an unread mark of the person's, and gives it back at its end. For them the time
    is up instead. No further chat is opened then, and none is waited for."""

    passed = 0.0

    def monotonic(self) -> float:
        if not self.goes_on():
            self.passed += 1e6      # at every question, so that any two lie far apart
        return self.clock.monotonic() + self.passed

    def sleep(self, seconds: float) -> None:
        self.clock.sleep(seconds)


@contextlib.contextmanager
def lease(directory: Path, clock=time, seconds: float = LEASE_SECONDS) -> Iterator[None]:
    """Hold the lease on a job's session in the browser. `directory` is the reader's directory
    for the job, `ChromeUse.directory`.

    The session has one caller at a time: the first tab of a new one ends the session, and
    with it the tabs of any other. The lease is the lock that a recorder takes on its ring,
    taken on this directory instead. The system gives it up when the process ends, however it
    ends. Raises a `BrowserError` with the code `busy` where another program keeps it for
    `seconds`.
    """
    from jobos.client.recorder import AlreadyRunning, supervisor

    began = clock.monotonic()
    while True:
        try:
            held = supervisor.claim(str(files.private_dir(directory)))
            break
        except AlreadyRunning:
            if clock.monotonic() - began >= seconds:
                raise BrowserError("busy", "Another program of JobOS worked with the reader's "
                                   f"tab in Chrome, also after {seconds:.0f} seconds of "
                                   "waiting.") from None
        except OSError as error:
            raise BrowserError("failed", f"The reader's directory {directory} could not be "
                               f"locked: {error.strerror or type(error).__name__}.") from None
        clock.sleep(LEASE_EVERY)
    with held:
        yield


def make_pass(browser: ChromeUse, api: Api, switched: Switch, clock=time,
              goes_on: Callable[[], bool] = lambda: True,
              planned: Callable[[dict], object] = lambda plan: None) -> tuple[dict, dict]:
    """Make one pass of the reader: read what is new in the person's chats and deliver it.

    Returns the delivery, as `Api.reader_pass` takes it, and what the server answered to it. A
    pass that read nothing is delivered as well, with `ok` false, a word for the reason in
    `error` and a sentence for a person in `detail`.

    Raises `Unreachable` or `Refused` where the server gives no plan, and nothing is asked of
    the browser then, or where it does not take the delivery. What was read is dropped then:
    the server holds what it held before, so a later pass reads the same messages again.
    Raises `Ended` where `goes_on` says at some time that the reader is not to go on: the chat
    at hand is brought to its end then, and nothing is delivered.

    `clock` is the `time` module, or anything else with its `monotonic` and `sleep`. `planned` is
    given the server's plan as soon as it has come, before anything is read.
    """
    clock = _Left(clock, goes_on)
    began = clock.monotonic()
    found, error, detail = {"list": [], "reads": []}, "", ""
    with contextlib.ExitStack() as held:
        try:
            held.enter_context(lease(browser.directory, clock))
            began = clock.monotonic()
            plan = api.reader_plan(switched.source)
            planned(plan)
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
        if not goes_on():
            raise Ended()
        return delivery, api.reader_pass(delivery)


def _read(browser: Browser, plan: dict, switched: Switch, clock: _Left) -> dict:
    """The list and the reads of a pass, as `teams.read` gives them. `gone` is the code of the
    fault with which the reader's tab went meanwhile, or empty.

    The pass ends with its tab. The reads that were made before are kept. The chats after them
    were not reached and did not fail, so they are left out, and so is the one at hand, unless
    it has a mark to tell of. A browser that was away for a moment costs the chat at hand and no
    other, so the tab counts as gone only where nothing after that chat was reached either.
    """
    page = Page(browser, clock)
    rows = page.ready()
    browser.deadline = clock.monotonic() + plan["limits"]["seconds"] + MARK_SECONDS
    try:
        found = teams.read(browser, page.tab, rows, plan, max(plan["since"], switched.since),
                           _Up(clock.clock, clock.goes_on))
    finally:
        browser.deadline = None
    reads = found["reads"]
    for number, read in enumerate(reads):
        if read.get("error") in GONE and all(later.get("skipped") or later.get("error") in GONE
                                             for later in reads[number + 1:]):
            return {**found, "gone": read["error"],
                    "reads": reads[:number] + ([read] if read.get("mark") else [])}
    return {**found, "gone": ""}


def _outcome(found: dict) -> tuple[str, str]:
    """The word and the sentence for why a pass that had the list failed. Both are empty where
    it did not: it read a chat, or had none to open."""
    tried = [read for read in found["reads"] if not read.get("skipped")]
    if any(read["ok"] for read in tried):
        return "", ""
    if found["shown"]:
        return _told(_shown())
    if found["gone"]:
        return _told(GONE[found["gone"]])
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


# -- the worker ----------------------------------------------------------------------------

def start(stop: threading.Event, dirs: paths.Dirs) -> threading.Thread:
    """Have the reader work in a thread of its own until `stop` is set. Returns the thread,
    which a program that ends need not wait for."""
    thread = threading.Thread(target=read_until, args=(stop, dirs), name="reader", daemon=True)
    thread.start()
    return thread


def read_until(stop: threading.Event, dirs: paths.Dirs) -> None:
    """Make the passes of the reader until `stop` is set, and close its tab then."""
    worker = Worker(stop, dirs)
    try:
        while not stop.is_set():
            stop.wait(worker.step())
    finally:
        worker.end()


class Worker:
    """What makes a pass every `EVERY` seconds while the reader is switched on and the computer
    is paired and not paused.

    It looks at these every few seconds, so that none of them needs a restart. One browser is
    kept for as long as the reader works, because the first tab of a new one costs some
    seconds. When the reader is not to work any more, its session in the browser is ended, so
    that no tab of the reader is left while nothing reads.

    `browser_for` makes the browser for a job's short name, and `clock` is the `time` module.
    Tests give others.
    """

    def __init__(self, stop: threading.Event, dirs: paths.Dirs,
                 browser_for: Callable[[str], ChromeUse] | None = None, clock=time):
        self.stop, self.dirs, self.clock = stop, dirs, clock
        self.browser_for = browser_for or (lambda job: ChromeUse(job, dirs=dirs))
        self.browser: ChromeUse | None = None
        self.api: Api | None = None
        self.state: tuple[pairing.Pairing, Switch] | None = None    # as the last look found it
        self.due = float("-inf")            # when the next pass is to begin
        self.working: bool | None = None    # None until a pass has told
        self.unexpected = ""                # the last error that nobody expected

    def step(self) -> float:
        """Look at what the reader is to do, and make a pass where one is due. Returns the
        seconds until the next look. Raises nothing."""
        try:
            return self._step()
        except Exception as error:
            self._surprised(error)
            return LOOK

    def end(self) -> None:
        """End the reader's session in the browser, which closes its tab. A failure is neither
        waited for nor told: another program that has the browser now has ended the session
        by itself, and a browser that is closed has no tab of the reader's."""
        browser, api = self.browser, self.api
        self.browser = self.api = self.working = None
        if browser is None:
            return
        api.close()
        with contextlib.suppress(BrowserError), lease(browser.directory, self.clock, 0):
            browser.deadline = self.clock.monotonic() + END_SECONDS
            browser.end()

    def _wanted(self) -> tuple[pairing.Pairing, Switch] | None:
        """The pairing and the switch by which a pass is made now, or None where none is."""
        switched = switch(self.dirs)
        if self.stop.is_set() or not switched.on or pairing.is_paused(self.dirs):
            return None
        current = pairing.load(self.dirs)
        return None if current is None else (current, switched)

    def _step(self) -> float:
        state = self._wanted()
        if state != self.state:
            if state is None or self.state is None or state[0] != self.state[0]:
                self.end()
            self.state, self.due = state, float("-inf")
        if state is None:
            return LOOK
        began = self.clock.monotonic()
        if began >= self.due:
            try:
                self._pass(*state)
            finally:
                ended = self.clock.monotonic()
                self.due = began + EVERY if ended - began < EVERY else ended + PAUSE
        return max(0.0, min(LOOK, self.due - self.clock.monotonic()))

    def _pass(self, current: pairing.Pairing, switched: Switch) -> None:
        """Make one pass, keep what it was, and tell the log what is new."""
        if self.browser is None:
            self.api = Api.of(self.dirs, current)
            self.browser = self.browser_for(str(current.job.get("slug", "")))
        began = self.clock.monotonic()
        try:
            delivery, answer = make_pass(self.browser, self.api, switched, self.clock,
                                         lambda: self._wanted() == self.state, self._planned)
        except Ended:
            return
        except Unreachable as away:
            # The loop for the recordings tells the log and the person of it.
            self._keep(*self._nothing("unreachable", str(away), began))
            return
        except Refused as refused:
            if refused.error in ENDED:
                how = forget_ended(self.dirs, current, refused)
                if how:
                    log.warning("%s; recording stops", how)
                return
            delivery, answer = self._nothing(refused.error, str(refused), began)
        self._keep(delivery, answer)
        if delivery["error"] not in NO_FAULT:
            self._tell(delivery["error"], delivery["detail"])
        if answer["filed"] or answer["closed"]:
            log.info("tasks from the reader: %d filed, %d closed", answer["filed"],
                     answer["closed"])

    def _nothing(self, error: str, detail: str, began: float) -> tuple[dict, dict]:
        """A pass of which the server has taken nothing, in the form of one that it took."""
        return ({"ok": False, "error": error, "detail": detail, "list": [], "reads": [],
                 "seconds": round(self.clock.monotonic() - began, 3),
                 "frames": dict(self.browser.frames) if self.browser else {}},
                {"filed": 0, "closed": 0})

    def _tell(self, error: str, detail: str) -> None:
        """Write one line where the reader begins to work, stops working or works again."""
        if error:
            if self.working is not False:
                log.warning("the reader does not work: %s: %s", error, detail)
        elif self.working is None:
            log.info("the reader works: it looks for new messages once a minute")
        elif not self.working:
            log.info("the reader works again")
        self.working = not error
        if self.working:
            self.unexpected = ""

    def _surprised(self, error: Exception) -> None:
        """Write a line about an error that nobody expected, and keep it as what the last pass
        was. It is told by its kind and its place, because what it says can be a word of a
        page. The same error is told again only once the reader has worked."""
        said = f"{type(error).__name__} in {_place(error)}"
        if said != self.unexpected:
            log.error("the reader met an error that nobody expected: %s", said)
        self.unexpected, self.working = said, False
        self._keep(*self._nothing("failed", "The pass ended with an error that nobody expected: "
                                            f"{said}.", self.clock.monotonic()))

    def _planned(self, plan: dict) -> None:
        """Keep what the server says with a plan of the tasks that are the person's, for JobOS's
        icon. It is kept before a chat is read: the server names each reply once, and the pass can
        be left."""
        said = _numbers(plan)
        self._write(KEPT, {**said, "front_at": int(time.time())} if said else {})

    def _keep(self, delivery: dict, answer: dict) -> None:
        """Keep what a pass was for `jobos client reader status`: numbers, and the word and the
        sentence of its error."""
        reads = delivery["reads"]
        marks = Counter(read.get("mark") for read in reads)
        self._write(OF_THE_PLAN, {
            "at": int(time.time()), "ok": delivery["ok"], "error": delivery["error"],
            "detail": delivery["detail"], "seconds": delivery["seconds"],
            "rows": len(delivery["list"]),
            "read": sum(read.get("ok") is True for read in reads),
            "failed": sum(read.get("ok") is False for read in reads),
            "skipped": sum(read.get("skipped") is True for read in reads),
            "messages": sum(len(read.get("messages", ())) for read in reads),
            "restored": marks["restored"], "lost": marks["lost"],
            "filed": answer["filed"], "closed": answer["closed"],
            "frames": delivery["frames"]})

    def _write(self, stays: Iterable[str], new: dict) -> None:
        """Put `new` into the file of the last pass, beside what that has under the names `stays`.
        What cannot be written is done without."""
        found = _status(self.dirs)
        with contextlib.suppress(OSError):
            files.write_json(status_file(self.dirs),
                             {**{name: found[name] for name in stays if name in found}, **new})


def _place(error: Exception) -> str:
    """The file and the line of JobOS in which `error` came up."""
    package = Path(jobos.__file__).parent
    passed = [(Path(frame.f_code.co_filename), line)
              for frame, line in traceback.walk_tb(error.__traceback__)]
    file, line = [place for place in passed if place[0].is_relative_to(package)][-1]
    return f"{file.relative_to(package.parent).as_posix()}, line {line}"


KEPT = {"at", "ok", "error", "detail", "seconds", "rows", "read", "failed", "skipped", "messages",
        "restored", "lost", "filed", "closed", "frames"}
"""What is kept of a pass (`Worker._keep`)."""

OF_THE_PLAN = ("front", "say", "asks", "front_at")
"""What is kept of the last plan (`Worker._planned`), where the server says it: how many tasks are
the person's, the numbers of those of whose ready reply this computer is to tell them, of those
about which their agent asks something, and when the plan came."""


def status_file(dirs: paths.Dirs) -> Path:
    return dirs.state / "reader-status.json"


def _status(dirs: paths.Dirs) -> dict:
    """What the file has, nothing where it cannot be read."""
    try:
        found = files.read_json(status_file(dirs))
    except OSError:
        return {}
    return found if isinstance(found, dict) else {}


def last_pass(dirs: paths.Dirs) -> dict | None:
    """What the last pass of the reader was: `KEPT`, and not what the file has of the last plan.
    None where there was none, and where that cannot be read or is not whole."""
    found = _status(dirs)
    return {name: found[name] for name in found if name in KEPT} if found.keys() >= KEPT else None


class Yours(NamedTuple):
    """The tasks that are the person's: how many there are, the numbers of those of whose ready
    reply this computer is to tell them, when the plan came that said so, and the numbers of those
    about which their agent asks something."""

    count: int = 0
    say: tuple[int, ...] = ()
    at: int = 0
    asks: tuple[int, ...] = ()


def yours(dirs: paths.Dirs, now: float) -> Yours:
    """What the last plan has said of the person's tasks. Nothing where the reader is switched off,
    where that plan is older than `COUNT_SECONDS`, and where the server does not say it. The server
    is not asked.

    It counts the tasks of the job, whichever application its reader reads. So the number of the
    last plan is the whole number, and those of two readers are not to be added up."""
    found = _status(dirs)
    said, at = _numbers(found), found.get("front_at")
    if (not said or not isinstance(at, int) or abs(now - at) > COUNT_SECONDS
            or not switch(dirs).on):
        return Yours()
    return Yours(said["front"], tuple(said["say"]), at, tuple(said.get("asks", ())))


def _numbers(said: dict) -> dict:
    """`front`, `say` and `asks` of a plan or of the file, which are numbers and nothing else. Empty
    where it has not the first two, as the plan of an older server. The third is there only where
    the agent asks something."""
    front, say, asks = said.get("front"), said.get("say"), said.get("asks")
    if type(front) is not int or front < 0 or not _are_numbers(say):
        return {}
    return {"front": front, "say": say, **({"asks": asks} if asks and _are_numbers(asks) else {})}


def _are_numbers(given: object) -> bool:
    return isinstance(given, list) and all(type(one) is int for one in given)


def forget(dirs: paths.Dirs) -> None:
    """Remove the switch and what the last pass was. Both belong to a pairing that has ended:
    whoever pairs the computer anew, maybe for another job, has switched no reader on for it."""
    for file in (switch_file(dirs), status_file(dirs)):
        files.remove(file)
