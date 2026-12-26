"""What the tests of the reader's pass, its worker and its commands have in common.

`Served` is a test with a server of its own: the real listener on a free port of this
computer, with its records in a temporary place and a clock that the test can set ahead.

`Chrome` is the stand-in browser of the reader's tests (`tests/reader_support.py`) with a
page in each of its tabs, and with a person who closes a tab, comes to one, or closes the
browser and starts it again. The page of the application is `Site`, the page in Python on
which the reading of chats is tested (`tests/test_reader_teams.py`), with words of a test's
own; every other page is a `Page`, which says what it is and has nothing to read.
"""

from __future__ import annotations

import contextlib
import io
import logging
import os
import tempfile
import threading
import time
import unittest
from dataclasses import replace
from pathlib import Path
from typing import Callable
from unittest import mock

from jobos import cli, paths
from jobos.client.api import Api
from jobos.client.reader import browser, teams
from jobos.client.reader import teams_scripts as scripts
from jobos.client.reader.browser import Tab
from jobos.server import run as server_run
from jobos.server.app import Service, make_server
from jobos.server.archive import Archive
from jobos.server.store import Store
from tests.reader_support import StandIn
from tests.test_reader_teams import Clock, Teams

SIGN_IN = "https://login.example.com/oauth?for=teams"
ELSEWHERE = "https://portal.example.com/"

MOST_CALLS = 5000
"""How many steps the stand-in browser takes in one test. A reader that goes round without
end in time that only the test moves would never fail otherwise."""


class Served(unittest.TestCase):
    """A server with the job `acme`, for which computers can be paired."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.ahead = 0.0
        self.server_dirs = self.home("server")
        self.store = Store(server_run.store_path(self.server_dirs), clock=self.now)
        self.addCleanup(self.store.close)
        listener = make_server(Service(self.store, Archive(self.server_dirs.data),
                                       "owner-token-of-the-test", clock=self.now))
        self.addCleanup(listener.server_close)
        threading.Thread(target=listener.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(listener.shutdown)
        self.url = "http://%s:%s" % listener.server_address[:2]
        self.store.add_job("acme", "Acme Ltd")
        self.tasks = self.store.tasks

    def home(self, name: str) -> paths.Dirs:
        """The directories of a copy of JobOS that has `name` as its `JOBOS_HOME`."""
        return paths.prepare(paths.dirs(env={"JOBOS_HOME": str(self.tmp / name)}))

    def now(self) -> float:
        """The server's clock: this computer's, set `ahead` by as many seconds."""
        return time.time() + self.ahead

    def computer(self, name: str = "laptop", job: str = "acme"):
        """A computer that is paired with the server: the client and its token."""
        return self.store.pair(self.store.invite(job), name, "linux")

    def command(self, *words: str, home: str) -> tuple[int, str, str]:
        """`jobos` with `words`, as a person runs it with `home` as the `JOBOS_HOME`: its
        status, and what it printed on its two outputs."""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.tmp / home)}), \
                mock.patch.object(logging, "basicConfig"), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(words))
        return code, out.getvalue(), err.getvalue()

    def api(self, token: str | None = None, **more) -> Api:
        api = Api(self.url, token, timeout=20, **more)
        self.addCleanup(api.close)
        return api


class Page:
    """A page that is not the application's, or is it and shows no chat. `host` is the one
    it says it has, which on the browser's own page for an error is not that of the tab's
    address. A `fault` ends the script that looks at the list, and in a page that is `dead`
    every script."""

    def __init__(self, host: str, visibility: str = "hidden", fault: Exception | None = None,
                 dead: bool = False):
        self.host, self.visibility, self.fault, self.dead = host, visibility, fault, dead

    def evaluate(self, tab, script, argument=None):
        if self.fault is not None and (self.dead or script == scripts.LIST):
            raise self.fault
        if script == scripts.HIDDEN:
            return self.visibility == "hidden"
        if script == scripts.LIST:
            return {"visibility": self.visibility, "title": "A title of the page",
                    "host": self.host, "rows": []}
        raise AssertionError("the reader ran a script that acts in a page without a chat")

    def frame(self, tab):
        pass

    def click(self, tab, selector, right=False):
        raise AssertionError(f"the reader clicked {selector!r} in a page without a chat")

    def key(self, tab, key):
        raise AssertionError(f"the reader pressed {key!r} in a page without a chat")


class Site(Teams):
    """The application's page. `words` gives a message by its id other words than the ones
    it has in `Teams`: its `author`, its `text`, or anything else of it."""

    def __init__(self, clock, *chats, **how):
        super().__init__(clock, *chats, **how)
        self.host = teams.HOSTS[0]
        self.words: dict[str, dict] = {}

    def _list(self, argument):
        return {**super()._list(argument), "host": self.host}

    def _messages(self, asked):
        found = super()._messages(asked)
        for row in found.get("rows", ()):
            row.update(self.words.get(row["id"], {}))
        return found


class Chrome(StandIn):
    """The browser, with a page in each tab.

    `leads` gives the page that an address leads to: the one that a new tab or a load of
    that address shows. It is a function of the address, or one page for every address. A
    tab that a test puts in with `put` shows the page that the test names.

    `when` holds, for the first, second, ... call of a method, what happens in the browser
    just before it: `when["evaluate", 2] = lambda: chrome.closes("t1")`.

    A tab that is loaded or closed while the person looks at it fails the test, as a click
    and a key there do.

    `clock` is the one by which whoever works with the browser sets its deadlines.
    `directory` is where the lease on the browser is taken, as `ChromeUse` has it.
    """

    def __init__(self, leads=None, clock: Clock | None = None, directory: Path | None = None):
        self.passing = clock or Clock()
        super().__init__(clock=self.passing.monotonic)
        self.directory = directory
        self.leads: Callable = leads if callable(leads) else lambda url: leads
        self.pages: dict[str, object] = {}
        self.when: dict[tuple[str, int], Callable] = {}
        self._closed: set[str] = set()       # by the person, and not told yet
        self._quit = False
        self._sizeless: set[str] = set()     # unloaded once, and drawing nothing since

    # What a test and its person do

    def put(self, url: str, page=None, loaded: bool = True) -> Tab:
        """A tab of the session's that is there already."""
        self._opened += 1
        tab = Tab(f"t{self._opened}", url, "", loaded)
        self._tabs.append(tab)
        self.pages[tab.id] = page
        if not loaded:
            self._sizeless.add(tab.id)
        return tab

    def closes(self, identifier: str) -> None:
        """The person closes a tab."""
        self._tabs = [tab for tab in self._tabs if tab.id != identifier]
        self._closed.add(identifier)

    def unloads(self, identifier: str) -> None:
        """The browser unloads a tab, which has another identifier from then on."""
        for place, tab in enumerate(self._tabs):
            if tab.id == identifier:
                self._opened += 1
                self._tabs[place] = replace(tab, id=f"t{self._opened}", loaded=False)
                self.pages[f"t{self._opened}"] = self.pages[identifier]
                self._sizeless.add(f"t{self._opened}")

    def wakes(self, identifier: str) -> None:
        """The person comes to an unloaded tab and leaves it again. It is loaded then."""
        self._tabs = [replace(tab, loaded=True) if tab.id == identifier else tab
                      for tab in self._tabs]

    def quits(self) -> None:
        """The person closes the browser. Nothing is asked of it from then on."""
        self._tabs.clear()
        self._quit = True

    def restarts(self) -> None:
        """The person closes the browser and starts it again. The tool then has a blank tab
        of its own making, as it has after its session's own list was asked for."""
        self._tabs.clear()
        self._quit = False
        self.put("about:blank", Page(""))

    def shown(self) -> list[tuple[str, str]]:
        """The tabs that stand open, each with its address."""
        return [(tab.id, tab.url) for tab in self._tabs]

    def asked(self) -> list[tuple]:
        """The calls so far, each with the tab or the address it was made for. A script goes
        by its name, and the frame before a look at the list is left out."""
        named = {scripts.LIST: "list", scripts.HIDDEN: "hidden", scripts.OPEN: "read"}
        return [(named.get(call[2], "script"), call[1]) if call[0] == "evaluate"
                else call for call in self.calls if call[0] != "frame"]

    # The interface

    def open(self, url: str) -> Tab:
        tab = super().open(url)
        self.pages[tab.id] = self.leads(url)
        return tab

    def load(self, tab: Tab, url: str) -> None:
        super().load(tab, url)
        self._unseen(tab, "loaded a page in")
        self.pages[tab.id] = self.leads(url)

    def close(self, tab: Tab) -> None:
        super().close(tab)
        self._unseen(tab, "closed")

    def evaluate(self, tab, script, argument=None, seconds=10.0):
        self.answer = lambda script, argument: self.pages[tab.id].evaluate(tab, script, argument)
        return super().evaluate(tab, script, argument, seconds)

    def frame(self, tab, seconds=25.0):
        took = super().frame(tab, seconds)
        self.pages[tab.id].frame(tab)
        return took

    def click(self, tab, selector, right=False):
        super().click(tab, selector, right)
        self.pages[tab.id].click(tab, selector, right)

    def key(self, tab, key):
        super().key(tab, key)
        self.pages[tab.id].key(tab, key)

    def _unseen(self, tab: Tab, what: str) -> None:
        if getattr(self.pages[tab.id], "visibility", "hidden") != "hidden":
            raise AssertionError(f"the reader {what} a tab that is shown")

    def _step(self, doing, *call):
        if len(self.calls) >= MOST_CALLS:
            raise AssertionError("the reader does not come to an end")
        event = self.when.pop((call[0], len(self.of(call[0])) + 1), None)
        if event is not None:
            event()
        if self._quit:
            raise browser.BrowserError("not_connected", browser.CLOSED)
        super()._step(doing, *call)

    def _own(self, tab):
        for place, own in enumerate(self._tabs):
            if own.id == tab.id:
                if tab.id in self._sizeless and self.calls[-1][0] in ("frame", "click"):
                    raise browser.unloaded()
                return place
        if tab.id in self._closed:
            self._closed.discard(tab.id)
            raise browser.closed()
        raise browser.replaced()


class Caller:
    """One caller of the job's session in the browser `chrome`, as `ChromeUse` is one.

    A caller asks for no list of tabs before it has opened one, and its first tab ends the
    session with every tab that another caller has there. `found` is what `describe` answers.
    """

    def __init__(self, chrome: Chrome, found: dict | None = None):
        self.chrome, self.begun, self.found = chrome, False, found
        self.directory, self.frames, self._deadline = chrome.directory, chrome.frames, None

    @property
    def deadline(self) -> float | None:
        return self._deadline

    @deadline.setter
    def deadline(self, moment: float | None) -> None:
        self._deadline = self.chrome.deadline = moment

    def tabs(self) -> list[Tab]:
        found = self.chrome.tabs() if self.begun else []
        self.begun = bool(found)
        return found

    def open(self, url: str) -> Tab:
        if not self.begun:
            self.chrome.end()
        self.begun = True
        return self.chrome.open(url)

    def end(self) -> None:
        self.begun = False
        self.chrome.end()

    def describe(self) -> dict:
        return self.found

    def __getattr__(self, name):
        return getattr(self.chrome, name)
