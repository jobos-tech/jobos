"""What the recorder writes for others to read, written beside its passes.

Every pass ends with a new status. On an old disk to which another program writes all the time, the
system took up to 23 seconds for such a small file, and the recorder has to see meanwhile that the
person pauses. So a pass lays down what there is to write, and a thread writes it.
"""

from __future__ import annotations

import threading
from collections.abc import Callable

WAIT_SECONDS = 0.25
"""How long a pass waits for what it has laid down. A disk that answers has it in some thousandths
of a second, and whoever reads the status right after a pass finds it there: the uploader, which is
woken then, and a command that waits for its word."""

CLOCK_STEP = 0.02
"""By how many seconds the time that a system gives a file can be behind its clock."""


class Notes:
    """Writes one thing at a time, and of each kind the newest alone."""

    def __init__(self) -> None:
        self._changed = threading.Condition()
        self._waiting: dict[str, Callable[[], None]] = {}
        self._working = False
        self._failed: Exception | None = None
        self.awaited = False
        """Whether the pass that has laid down what is written now still waits for it. Then nothing
        has happened in the recorder since."""
        self.over = False
        """Whether the recorder has ended. Nothing is written from then on."""

    def busy(self) -> bool:
        """Whether something is under way or waits."""
        return self._working

    def lay(self, **kinds: Callable[[], None]) -> None:
        """Have these done in their order. Each takes the place of one of its kind that has not
        begun.

        Waits for that, but no longer than `WAIT_SECONDS`, and not at all where something of an
        earlier pass is still under way. Raises what one of them has raised since the last time."""
        with self._changed:
            if self.over:
                return
            self.awaited = not self._working
            self._waiting.update(kinds)
            if not self._working:
                self._working = True
                threading.Thread(target=self._work, daemon=True).start()
            if self.awaited:
                self._changed.wait_for(lambda: not self._working, WAIT_SECONDS)
                self.awaited = False
            failed, self._failed = self._failed, None
        if failed is not None:
            raise failed

    def end(self, seconds: float) -> bool:
        """Wait until everything is written, but no longer than `seconds`. Nothing is begun after
        that. Returns whether everything is."""
        with self._changed:
            written = self._changed.wait_for(lambda: not self._working, seconds)
            self.over = True
            self._waiting.clear()
        return written

    def _work(self) -> None:
        while True:
            with self._changed:
                if not self._waiting:
                    self._working = False
                    self._changed.notify_all()
                    return
                work = self._waiting.pop(next(iter(self._waiting)))
            try:
                work()
            except Exception as error:      # the next pass raises it (`lay`)
                self._failed = error
