"""What the tests of the log of the windows share (`jobos.server.front`): a job with a computer,
windows that were in front of it, and what the records keep of them."""

from jobos.server.front import Stretch
from tests import care_records_case
from tests.care_records_case import T0

SHEET = ("calc", "LibreOffice Calc", "north-shelves-count.ods")
MAIL = ("mail", "Mail", "Inbox - user@example.com")
NOTES = ("editor", "Text Editor", "found stock.txt")
OUT = (None, None, None)
"""Three windows, and one that was left out: the application, its name and the title."""


class Log:
    """What a case with the computer `client` does with its log."""

    def log(self, *rows, start: float = 0, end: float = 300) -> Stretch:
        """A stretch of a log from `start` to `end`, with a window from each moment on. Every moment
        is given in seconds after `T0`, and stands before its window."""
        return Stretch(T0 + start, T0 + end, [(T0 + at, *window) for at, window in rows])

    def take(self, *stretches: Stretch, client=None) -> None:
        self.store.front.take((client or self.client).id, stretches)

    def kept(self, client=None) -> list[tuple]:
        """The windows that the records keep of a computer, as `(start, end, title)` in seconds
        after `T0`, in the order of time. The title of one that was left out is None."""
        return [(row["start"] - T0, row["until"] - T0, row["title"]) for row in self.store._all(
            "SELECT * FROM front WHERE client = ? ORDER BY start", ((client or self.client).id,))]


class Case(Log, care_records_case.Case):
    def setUp(self):
        super().setUp()
        self.client = self.paired()
