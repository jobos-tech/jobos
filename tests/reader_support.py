"""A stand-in for the reader's browser, for tests.

`StandIn` implements the `Browser` interface of `jobos.client.reader.browser` from what a
test gives it: the tabs that are open, and a function that answers for the page. It starts no
browser and no program. Every call is recorded in its order, so that a test can say what the
reader did and what it left alone:

    stand_in = StandIn([Tab("t1", "https://chat.example.com/", "Chat", True)], answer)
    ...
    self.assertEqual(stand_in.of("click"), [("click", "t1", "[data-row]", True)])
    self.assertEqual(stand_in.of("open"), [])

It keeps the interface's rules as the real browser does: a step ends at `deadline`, frames
are counted in `frames`, a tab that is not its own is refused, only an address a browser
would load is loaded, and what a script takes and returns are JSON values.
"""

from __future__ import annotations

import json
import time
from dataclasses import replace
from typing import Any, Callable, Iterable

from jobos.client.reader import browser
from jobos.client.reader.browser import BrowserError, Tab


class StandIn:
    """A browser made of answers.

    `tabs` are the tabs it starts with. `answer(script, argument)` returns what the script
    returns in the page. An exception as its answer is an exception in the script, and a
    `BrowserError` as its answer, returned or raised, is raised as it is. `clock` is what the
    deadline is read against.

    A test may set `frame_takes`, the seconds of each frame or a function that gives them,
    and may add a tab's id to `refused`, which makes that tab one the person took out of the
    reader's group.
    """

    def __init__(self, tabs: Iterable[Tab] = (),
                 answer: Callable[[str, Any], Any] | None = None,
                 clock: Callable[[], float] = time.monotonic):
        self.deadline: float | None = None
        self.frames = browser.new_frames()
        self.calls: list[tuple] = []
        self.answer = answer
        self.clock = clock
        self.frame_takes: float | Callable[[], float] = 0.0
        self.refused: set[str] = set()
        self._tabs = list(tabs)
        self._opened = len(self._tabs)

    def of(self, name: str) -> list[tuple]:
        """The recorded calls of the method `name`, in their order."""
        return [call for call in self.calls if call[0] == name]

    def tabs(self) -> list[Tab]:
        self._step("list the tabs", "tabs")
        return list(self._tabs)

    def open(self, url: str) -> Tab:
        self._step("open a tab", "open", url)
        browser.check_address(url)
        self._opened += 1
        tab = Tab(f"t{self._opened}", url, "", True)
        self._tabs.append(tab)
        return tab

    def close(self, tab: Tab) -> None:
        self._step("close a tab", "close", tab.id)
        self._tabs.pop(self._own(tab))

    def load(self, tab: Tab, url: str) -> None:
        self._step("load a page", "load", tab.id, url)
        place = self._own(tab)
        browser.check_address(url)
        self._tabs[place] = replace(self._tabs[place], url=url, title="", loaded=True)

    def evaluate(self, tab: Tab, script: str, argument: Any = None,
                 seconds: float = 10.0) -> Any:
        argument = json.loads(json.dumps(argument))
        self._step("run a script", "evaluate", tab.id, script, argument)
        self._own(tab)
        answer = self.answer(script, argument) if self.answer else None
        if isinstance(answer, BrowserError):
            raise answer
        if isinstance(answer, BaseException):
            raise browser.script_error(type(answer).__name__)
        return browser.whole(json.loads(json.dumps(answer)))

    def frame(self, tab: Tab, seconds: float = 25.0) -> float:
        self._step("draw a frame", "frame", tab.id)
        self._own(tab)
        took = self.frame_takes() if callable(self.frame_takes) else self.frame_takes
        browser.count_frame(self.frames, took)
        if took > seconds:
            raise BrowserError("deadline", f"The tab drew no frame within {seconds:g} seconds.")
        return took

    def click(self, tab: Tab, selector: str, right: bool = False) -> None:
        self._step("click", "click", tab.id, selector, right)
        self._own(tab)

    def key(self, tab: Tab, key: str) -> None:
        self._step("press a key", "key", tab.id, key)
        self._own(tab)

    def end(self) -> None:
        self._step("end its session", "end")
        self._tabs.clear()

    def _step(self, doing: str, *call: Any) -> None:
        """Record the call, and end it here when the deadline has come."""
        self.calls.append(call)
        if self.deadline is not None and self.clock() >= self.deadline:
            raise browser.out_of_time(doing)

    def _own(self, tab: Tab) -> int:
        """Where `tab` stands among the tabs, or the refusal of a tab that is not one."""
        for place, own in enumerate(self._tabs):
            if own.id == tab.id and tab.id not in self.refused:
                return place
        raise browser.refusal()
