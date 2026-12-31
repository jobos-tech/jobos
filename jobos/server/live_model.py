"""The speech model with which a call is heard while it goes on, brought to this computer before the
first call.

A call is heard with a smaller model than its recordings (`live_hearing.chosen`). `jobos words
install` brings the one for the recordings alone, because most computers never need the other: only
the server's own is heard, and only for a job with a bot. So the server fetches it by itself as soon
as somebody wants the words of the calls at this computer. No fetch begins in a call, which needs
the line to the network itself, and one that has begun before goes on in it.

`Model.look` is called every few seconds by the thread that follows the calls (`live.Listener`). The
package asks the publisher of the model, in a process of its own (`main`) that has the lowest
priority and ends with the server. There is one of it at the most. Where a model lies, whether it is
whole and how much room the disk has to keep is what `jobos.words` says of every model.
"""

from __future__ import annotations

import contextlib
import json
import logging
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable

from jobos import files
from jobos.server import engines, live_hearing, text_pass

log = logging.getLogger("jobos.server")

AGAIN = 300.0
"""Seconds until the model is asked for once more where it could not be fetched."""

LOOK = 60.0
"""Seconds from one look at the disk to the next while the model is there. Somebody can remove
it."""


def missing(settings: dict) -> str | None:
    """The model with which a call is heard by these settings of the server, where it has to be
    fetched. None where it is on this computer, and where no call is heard with it: the recognizer
    that JobOS brings is not installed or not chosen, or nothing is heard while a call goes on."""
    from jobos import words                     # which imports the start of the server

    engine = engines.choose(live_hearing.chosen(settings))[0]
    if (not isinstance(engine, engines.FasterWhisper) or words._has_model(engine.model)
            or not engines.options(settings).get("during_calls", True)):
        return None
    return engine.model


def says(model: str, why: str = "", in_call: bool = False) -> str:
    """What a person is told of a model that is not here yet: that the server fetches it, or `why`
    it could not. `in_call` is for a call that goes on, after which that begins."""
    from jobos import words

    size = words.MODELS.get(model)
    about = f", about {size} MB" if size else ""
    if why:
        when = "once this call is over" if in_call else f"every {AGAIN / 60:.0f} minutes"
        what = f"The speech model for calls could not be fetched: {why} It is tried again {when}."
    else:
        when = ", once this call is over" if in_call else ""
        what = f"The server fetches the speech model for calls{about} from Hugging Face{when}."
    return f"{what} Names and words come from the moment it is here."


class Model:
    """That model, as one server brings it. `start` starts the process that fetches the model it is
    given. `lacks` and `told` can be asked from any thread, and `look` is for the one that follows
    the calls."""

    def __init__(self, settings: dict, start: Callable[[str], subprocess.Popen]):
        self._settings, self._start = settings, start
        self._missing: str | None = None
        self._why = ""                          # it could not be fetched, in a sentence
        self._next = 0.0                        # the next look at the disk
        self._owed = False                      # a call has lacked it
        self._child: subprocess.Popen | None = None
        self._halves: set[Path] = set()         # what was there of the model before this try

    def lacks(self, in_call: bool = False) -> str:
        """Why no call can be heard yet, in sentences, `in_call` while one goes on. Empty where the
        model is here, and where nobody wants it."""
        model, why = self._missing, self._why
        if model is None:
            return ""
        return says(model) if self._child else says(model, why, in_call)

    def told(self, in_call: bool = False) -> str:
        """The same for whoever has just asked for names, before the next look."""
        name = None if self._missing else missing(self._settings)
        return says(name, in_call=in_call) if name else self.lacks(in_call)

    def look(self, wanted: bool, in_call: bool = False) -> None:
        """Have the model fetched where it is `wanted` and not here, and begin with that in no call.
        The process of one that nobody wants any more is ended."""
        # The meeting chat that wanted it in a call can be closed before the model is here.
        wanted = wanted or self._owed
        if self._child is not None:
            status = self._child.poll()
            if status is None and wanted:
                return
            self._over(status)
        if not wanted:
            self._missing, self._why, self._next = None, "", 0.0
        elif time.monotonic() >= self._next:
            self._missing = missing(self._settings)
            if self._missing is None:
                self._why, self._owed, self._next = "", False, time.monotonic() + LOOK
            elif in_call:
                self._owed = True
            else:
                self._fetch(self._missing)

    def end(self) -> None:
        """Fetch it for nobody any more, whatever a call has lacked."""
        self._owed = False
        self.look(False)

    def _fetch(self, model: str) -> None:
        from jobos import words

        hub = words._hub()
        free, size = words._free(hub), words.MODELS.get(model, 0)
        if free is not None and free < size + words.KEEP_FREE:
            self._failed(f"There is too little room for it. {words.size(free)} are free on the "
                         f"disk of {hub}, and {words.size(words.KEEP_FREE)} are to stay free "
                         "beside it for the recordings.")
            return
        self._halves = words.half_fetched(model)
        try:
            self._child = self._start(model)
        except OSError as error:
            self._failed(engines._said(error))
            return
        log.info("the speech model %s for calls is being fetched", model)

    def _over(self, status: int | None) -> None:
        """The process has ended with this status, or is ended now where that is None."""
        from jobos import words

        child, self._child, model = self._child, None, self._missing
        text_pass.end_child(child)
        with child.stdout as lines:
            said = [json.loads(line) for line in lines] if status is not None else []
        # Of a file that did not arrive whole nothing is used again. Windows still holds it for a
        # moment after the process that wrote it was ended.
        for file in words.half_fetched(model) - self._halves:
            with contextlib.suppress(OSError):
                files.remove(file)
        if status is None:
            return
        self._missing = missing(self._settings)
        if self._missing is None:
            self._why = ""
            log.info("the speech model %s for calls is here", model)
        else:
            self._failed(said[-1]["error"] if said else
                         f"The process that fetches it has ended with status {status}." if status
                         else "It did not arrive whole.")

    def _failed(self, why: str) -> None:
        self._next = time.monotonic() + AGAIN
        if why != self._why:
            log.warning("the speech model %s for calls could not be fetched: %s", self._missing,
                        why)
        self._why = why


def main(argv: list[str], say: Callable[[dict], object]) -> int:
    """Fetch the model `argv[0]`. What keeps it from that is said as an `error`, in a sentence."""
    try:
        engines.FasterWhisper({"model": argv[0]}).fetch()
    except engines.EngineError as error:
        say({"error": str(error)})
    except Exception as error:
        say({"error": engines._said(error)})
    else:
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(live_hearing.as_child(main))
