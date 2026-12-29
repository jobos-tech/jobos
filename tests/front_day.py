"""A day at a computer as the log of its windows has it (`jobos.server.front`), made up.

A person stays with one thing for an hour, looks into another one for some seconds and comes back.
So a day has a few parts that he could name, and hundreds of windows, a third of which were in front
for less than ten seconds. `windows` gives such a day, and the same one with every call."""

import random

from jobos import ring
from jobos.server.front import Stretch

HOUR = 3600

SHEET = ("calc", "LibreOffice Calc", ("north-shelves-count.ods", "orders-march.ods"))
MAIL = ("mail", "Mail", ("Inbox - user@example.com", "Re: The shelves in the north aisle"))
BROWSER = ("firefox", "Firefox", ("Shelf systems compared", "Delivery times", "Search"))
CALL = ("zoom", "Zoom", ("Zoom Meeting",))
EDITOR = ("editor", "Text Editor", ("found stock.txt", "minutes.txt"))
FILES = ("files", "Files", ("Documents", "Downloads"))
TERMINAL = ("terminal", "Terminal", ("user@laptop: ~", "user@laptop: ~/stock"))
CODE = ("code", "Visual Studio Code", ("stock.py", "shelves.py", "test_stock.py"))
CHAT = ("chat", "Chat", ("Warehouse", "The team"))
OUT = (None, None, (None,))

PARTS = (
    (8.0, 8.8, (MAIL,) * 5 + (BROWSER, BROWSER, CHAT), 1.0),
    (8.8, 10.05, (SHEET,) * 7 + (MAIL, FILES, BROWSER), 0.8),
    (10.05, 10.8, (CALL,) * 4 + (EDITOR, BROWSER), 0.3),
    (10.8, 12.0, (CODE,) * 4 + (TERMINAL, TERMINAL, BROWSER), 1.8),
    (12.7, 13.4, (BROWSER,) * 4 + (MAIL, CHAT), 1.0),
    (13.4, 13.55, (OUT,), 0),
    (13.55, 15.0, (SHEET,) * 6 + (BROWSER, MAIL, CHAT), 0.8),
    (15.0, 15.5, (CALL,) * 4 + (EDITOR,), 0.3),
    (15.5, 17.0, (MAIL, CHAT, BROWSER, EDITOR), 2.0),
)
"""The parts of the day: from when to when, by its hours, the applications of each, of which every
window has one at random, and how restless the person was in it. In the last part four alternate,
and none of them has the half. Between 12:00 and 12:42 nobody noted anything."""


def windows(day: float, count: int = 600) -> list[tuple]:
    """The windows of the day that begins at the moment `day`, `count` of them or a few more or
    less, in the order of time. Each is `(start, end, application, name, title)`."""
    by = random.Random(4)
    whole = sum((until - start) * restless for start, until, _, restless in PARTS)
    found = []
    for start, until, applications, restless in PARTS:
        at, end = day + start * HOUR, day + until * HOUR
        made = []
        for _ in range(max(1, round(count * (until - start) * restless / whole))):
            app = applications[int(by.random() * len(applications))]
            # A third of the windows are passed on the way to another one.
            made.append((app, 2 + 7 * by.random(), 0) if by.random() < 1 / 3 else
                        (app, 10, 0.1 + by.random() ** 4))
        least, more = (sum(one[column] for one in made) for column in (1, 2))
        over = max(0, end - at - least) / (more or 1)
        pace = (end - at) / (least + more * over)
        for (app, name, titles), seconds, stays in made:
            then = at + (seconds + stays * over) * pace
            found.append((at, then, app, name, titles[int(by.random() * len(titles))]))
            at = then
    return found


def files(found: list[tuple]) -> list[Stretch]:
    """These windows as the files of a recorder say them, one for each period."""
    made: dict[int, tuple] = {}
    for start, until, *window in found:
        while start < until:
            ends = ring.period_end(int(start))
            first, _, rows = made.get(ends, (start, None, []))
            made[ends] = first, min(until, ends), [*rows, (start, *window)]
            start = ends
    return [Stretch(*one) for one in made.values()]
