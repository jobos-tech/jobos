"""The log of the windows at the listener: the request with which a recorded computer brings it.

    POST /v1/front      up to `STRETCHES` stretches of the log, each what one of the computer's
                        files says (`delivery`)

`jobos.server.front` says what a stretch is, and keeps it.

A title is a word that stood on somebody's screen. So no answer and no line of the server's log
repeats anything of a request, also where it could not be read.
"""

from __future__ import annotations

from typing import Any

from jobos.server import text_engines
from jobos.server.front import Stretch
from jobos.server.refused import Refused
from jobos.server.store import Client
from jobos.server.text_search import LATEST

STRETCHES = 200
"""The most stretches that one request brings. A day at work has about a hundred."""

BODY_BYTES = 256 * 1024
"""The most bytes that a request holds which brings some."""

LONGEST = 300
"""How many characters are kept of an application, of its name and of a title."""


def delivery(handler, client: Client) -> tuple[int, dict]:
    """`POST /v1/front`: keep what a recorded computer noted of its windows.

    One stretch that cannot be read does not hold up the others, which are kept. The computer lets
    go of its files with the answer, also of the one that `damaged` names by its place in the
    request, counted from 0: the same bytes could not be read another time either. A stretch counts
    as taken where nothing of it is kept, because its time was deleted or is past the days for which
    the words on the screens are kept.
    """
    sent = handler._json(BODY_BYTES).get("stretches")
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


def _stretch(sent: Any) -> Stretch | None:
    """An entry of a request as a stretch, and None where it is none."""
    if not isinstance(sent, dict) or not isinstance(sent.get("rows"), list):
        return None
    first, last, rows = sent.get("from"), sent.get("to"), [_row(row) for row in sent["rows"]]
    if not _is_moment(first) or not _is_moment(last) or first > last or None in rows:
        return None
    return Stretch(first, last, rows)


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
    return at, *(None if text is None else text[:LONGEST].encode("utf-8", "replace").decode()
                 for text in (app, name, title))


def _is_moment(value: Any) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and 0 <= value <= LATEST)
