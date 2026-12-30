"""The log of the windows at the listener: the request with which a recorded computer brings it, and
the one with which the owner asks for it.

    POST /v1/front                      up to `STRETCHES` stretches of the log, each what one of the
                                        computer's files says (`delivery`)
    GET  /v1/owner/jobs/<job>/front     which windows were in front between `start` and `end`. The
                                        query has these two and can have `client` and `app`
                                        (`found`). With `applications=1` it is asked which
                                        applications there are, of all that was ever noted where
                                        it does not have the two (`applications`)

`jobos.server.front` says what a stretch is, and keeps it.

`start`, `end` and `client` are read as for the words of the screens (`jobos.server.text_api`).
`app` is a part of the name of an application, in which the case does not count.

A title is a word that stood on somebody's screen, and `app` is what somebody looks for. So no
refusal and no line of the server's log repeats anything of a request, also where it could not be
read.
"""

from __future__ import annotations

import json
import re
from typing import Any, Collection

from jobos.server import text_api, text_engines
from jobos.server.front import DAY, Stretch, named
from jobos.server.refused import Refused
from jobos.server.store import Client, Store
from jobos.server.text_search import LATEST

STRETCHES = 200
"""The most stretches that one request brings. A day at work has about a hundred."""

BODY_BYTES = 256 * 1024
"""The most bytes that a request holds which brings some."""

BOUND = 4000
"""How many characters are read of an application, of its name and of a title: more than any has, so
that a request with an endless one takes no room. The log keeps fewer (`front.LONGEST`)."""

MONTH = 31 * DAY + 3600
"""How many seconds one answer covers at the most: the longest month there is, in which the clocks
are set back. A year of windows would be some seventy megabytes in one answer."""

_ADDRESS = re.compile("/v1/owner/jobs/([^/]+)/front")


def delivery(handler, client: Client) -> tuple[int, dict]:
    """`POST /v1/front`: keep what a recorded computer noted of its windows.

    One stretch that cannot be read does not hold up the others, which are kept. So a number that is
    none of JSON, such as `NaN`, does not have the request refused here, as it has everywhere else.
    The computer lets go of its files with the answer, also of the one that `damaged` names by its
    place in the request, counted from 0: the same bytes could not be read another time either. A
    stretch counts as taken where nothing of it is kept, because its time was deleted or is past the
    days for which the words on the screens are kept.
    """
    sent = handler._json(BODY_BYTES, json.loads).get("stretches")
    if not isinstance(sent, list):
        raise Refused(400, "bad_request", "stretches is a list, and each entry has from, to and "
                                          "rows")
    if len(sent) > STRETCHES:
        raise Refused(413, "too_large", f"one request brings at most {STRETCHES} stretches")
    read = [_stretch(one) for one in sent]
    handler.service.store.front.take(
        client.id, [one for one in read if one is not None],
        text_engines.options(handler.service.settings).get("keep_days", 0))
    damaged = [place for place, one in enumerate(read) if one is None]
    answer: dict[str, Any] = {"taken": len(read) - len(damaged)}
    if damaged:
        answer["damaged"] = damaged
    return 200, answer


def owner(handler, method: str, path: str, query: str) -> tuple[int, dict] | None:
    """Answer the owner's request for the windows, and None for any other request. The listener has
    let the request through its gate for the owner's addresses before."""
    match = _ADDRESS.fullmatch(path)
    if method != "GET" or not match:
        return None
    store = handler.service.store
    job = store.job(match.group(1))["slug"]
    asked = text_api._read(query)
    start, end, clients = text_api._narrowed(asked)
    if asked.get("applications") == ["1"]:
        return 200, applications(store, job, start, end, clients)
    if start is None or end is None:
        raise Refused(400, "bad_query", "start and end, the moments between which the windows were "
                                        "in front, are required")
    return 200, found(store, job, start, end, clients, asked.get("app", [None])[0])


def found(store: Store, job: str, start: float, end: float,
          clients: Collection[str] | None = None, app: str | None = None) -> dict:
    """The answer about the windows of a job: `windows` (`Front.between`), of the pairings `clients`
    or of every one that the job has, and `application`, which is `app` as it was asked for. A
    program that asks a server which does not know `app` is told so by that key: it is missing."""
    if end - start > MONTH:
        raise Refused(400, "bad_query", f"one answer covers {MONTH // DAY} days at the most")
    windows = store.front.between(_pairings(store, job, clients), start, end)
    return {"windows": windows if app is None else named(windows, app), "application": app}


def applications(store: Store, job: str, start: float | None, end: float | None,
                 clients: Collection[str] | None = None) -> dict:
    """The answer about which applications there are, for whoever is to choose one: `applications`,
    their names (`Front.names`), in the log of the pairings `clients` or of every one that the job
    has. It is None where no computer of the job has a log, of whatever time."""
    if not store.front.has(_pairings(store, job, None)):
        return {"applications": None}
    return {"applications": store.front.names(_pairings(store, job, clients), start, end)}


def _pairings(store: Store, job: str, clients: Collection[str] | None) -> list[str]:
    """The pairings of a job, or those of them that are among `clients`."""
    return [client.id for client in store.clients() if client.job == job
            and (clients is None or client.id in clients)]


def _stretch(sent: Any) -> Stretch | None:
    """An entry of a request as a stretch, and None where it is none."""
    if not isinstance(sent, dict) or not isinstance(sent.get("rows"), list):
        return None
    first, last, rows = sent.get("from"), sent.get("to"), [_row(row) for row in sent["rows"]]
    if not _is_moment(first) or not _is_moment(last) or first > last or None in rows:
        return None
    return Stretch(first, last, rows, _untouched(sent.get("untouched")))


def _untouched(sent: Any) -> list[tuple[float, float]] | None:
    """The times of an entry in which nobody touched the computer, None where it does not say it.
    What is no such time is passed over, and the windows are kept: a later JobOS may say it in
    another form."""
    if not isinstance(sent, list):
        return None
    return [(one[0], one[1]) for one in sent
            if isinstance(one, list) and len(one) == 2 and all(map(_is_moment, one))]


def _row(sent: Any) -> tuple | None:
    """A window with the moment at which it came, and None where the entry is none. One that was
    left out has no application, and an entry that names something of it all the same is none."""
    if not isinstance(sent, list) or len(sent) != 4 or not _is_moment(sent[0]):
        return None
    at, app, name, title = sent
    if app is None and name is None and title is None:
        return at, None, None, None
    if not isinstance(app, str) or not isinstance(name, str) or not isinstance(title, str | None):
        return None
    # Half of a surrogate pair is no character, and SQLite takes no text that holds one.
    return at, *(None if text is None else text[:BOUND].encode("utf-8", "replace").decode()
                 for text in (app, name, title))


def _is_moment(value: Any) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and 0 <= value <= LATEST)
