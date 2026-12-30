"""What the tests of the log of the windows share (`jobos.server.front`): a job with a computer,
windows that were in front of it, and what the records keep of them."""

from jobos.server.front import Stretch
from tests import care_records_case
from tests.care_records_case import P, T0

SHEET = ("calc", "LibreOffice Calc", "north-shelves-count.ods")
MAIL = ("mail", "Mail", "Inbox - user@example.com")
NOTES = ("editor", "Text Editor", "found stock.txt")
OUT = (None, None, None)
"""Three windows, and one that was left out: the application, its name and the title."""


class Log:
    """What a case with the computer `client` does with its log. Every moment is given in seconds
    after `began`, the beginning of a period."""

    began = T0

    def log(self, *rows, start: float = 0, end: float = 300, untouched=None) -> Stretch:
        """A stretch of a log from `start` to `end`, with a window from each moment on. The moment
        stands before its window. `untouched` are the times in which nobody touched the computer,
        None where it does not say it."""
        return Stretch(self.began + start, self.began + end,
                       [(self.began + at, *window) for at, window in rows],
                       None if untouched is None else
                       [(self.began + since, self.began + until) for since, until in untouched])

    def take(self, *stretches: Stretch, client=None) -> None:
        self.store.front.take((client or self.client).id, stretches)

    def noted(self, *windows, end: int, client=None) -> None:
        """Have the log of a computer with these windows, each given with the moment at which it
        came, up to `end`. It comes in files of a period, as a recorder writes it."""
        first = windows[0][0]
        for start in range(int(first // P * P), end, P):
            begins, ends = max(first, start), min(end, start + P)
            rows = [(at, window) for at, window in windows if at < ends]
            there = max(at for at, _ in rows if at <= begins)
            self.take(self.log(*((max(at, begins), window) for at, window in rows if at >= there),
                               start=begins, end=ends), client=client)

    def kept(self, client=None) -> list[tuple]:
        """The windows that the records keep of a computer, as `(start, end, title)` in the order
        of time. The title of one that was left out is None."""
        return [(row["start"] - self.began, row["until"] - self.began, row["title"])
                for row in self.store._all("SELECT * FROM front WHERE client = ? ORDER BY start",
                                           ((client or self.client).id,))]

    def untouched(self, first: float = -86400, last: float = 86400, *clients,
                  touched=False) -> list[tuple]:
        """The times that the records give in which nobody touched a computer, or `touched` for
        those in which somebody did."""
        given = self.store.front.touches([one.id for one in clients or (self.client,)],
                                         self.began + first, self.began + last)[touched]
        return [(since - self.began, until - self.began) for since, until in given]


class Case(Log, care_records_case.Case):
    def setUp(self):
        super().setUp()
        self.client = self.paired()
