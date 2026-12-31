"""The words of the recorded screens at the listener: the owner's three requests about them.

`jobos.server.text_search` finds the answers in the records, and `jobos.server.digest` writes the
text of a stretch. The listener keeps the routes and hands each request over. What is here is how
a query is read and what an answer is made of:

    GET  /v1/owner/jobs/<job>/search     when words stood on the screens, the newest place first.
                                         The query has `words` and can have `start`, `end`,
                                         `client`, `limit`, `next` and `app` (`found`)
    GET  /v1/owner/jobs/<job>/activity   what stood on the screens between `start` and `end`, in
                                         one text. The query has these two and can have `offset`,
                                         `client` and `app` (`told`)
    GET  /v1/owner/jobs/<job>/text       how far the screens are read, in numbers. The query can
                                         have `start`, `end` and `client` (`text_search.progress`)

Every answer has `reading`, which says what the stretch holds and what is missing in it
(`text_search.reading`).

A moment is in seconds since 1970, and one of a picture has three decimals. A query can give any
moment with as many, so a place that was found can be asked for again as it was given.

A place has the moment of its picture twice: as the number `at`, and as the text `moment`, such as
`1773500295.000`. Whoever goes on to the picture hands that text to the request `frame` as `at`, as
it is. Most programs that read the number and write it again drop a fraction of nothing, and `frame`
takes a moment without a fraction for a whole second, which can be another picture.

`client` is the identifier of a pairing. It can be given more than once, because one computer can
have had several, and without it every computer of the job is meant. A pairing that the job does not
have is no error: the answer has nothing of it. Of any other key the first value counts, and a key
that is not named here is passed over, as elsewhere in the listener.

`app` is a part of the name of an application, in which the case does not count. The answer to a
query that has it repeats it as `application`, and `reading` then says of which times no window is
noted. A server from before there was a log of the windows passes the key over and answers for all
applications, which is told by the `application` that its answer lacks.

What a key does not take is refused with `bad_query`, and a job that the server does not have with
`no_job`. No answer holds a picture.
"""

from __future__ import annotations

import re
from typing import Collection
from urllib.parse import parse_qs

from jobos.server import digest, text_search
from jobos.server.store import Store
from jobos.server.text_search import GIVEN, LATEST, MOST, TextError

LONGEST = 25 * 3600
"""How many seconds one text covers at the most: the longest day there is, on which the clocks are
set back."""

OFFSET = 24 * 60
"""How many minutes the clock of the one who asks can be from UTC at the most."""

_ADDRESS = re.compile(r"/v1/owner/jobs/([^/]+)/(search|activity|text)")
_MOMENT = re.compile(r"[0-9]{1,11}(?:\.[0-9]{1,3})?")
_NUMBER = re.compile(r"-?[0-9]{1,4}")


def owner(handler, method: str, path: str, query: str) -> tuple[int, dict] | None:
    """Answer a request to one of the three addresses, and None for any other request. The listener
    has let the request through its gate for the owner's addresses before, and a page key through
    to what `jobos.server.page` lets it read."""
    match = _ADDRESS.fullmatch(path)
    if method != "GET" or not match:
        return None
    service = handler.service
    store, settings, now = service.store, service.settings, int(service.clock())
    job, kind = store.job(match.group(1))["slug"], match.group(2)
    asked = _read(query)
    app = asked.get("app", [None])[0]
    if kind == "search":
        return 200, found(store, job, settings, *searched(query), app, now)
    start, end, clients = _narrowed(asked)
    if kind == "text":
        return 200, text_search.progress(store, job, settings, now, start, end, clients)
    if start is None or end is None:
        raise TextError("bad_query", "start and end, the moments between which the text tells "
                                     "what stood on the screens, are required")
    return 200, told(store, job, settings, start, end, now,
                     _number(asked, "offset", -OFFSET, OFFSET, 0), clients, app)


def found(store: Store, job: str, settings: dict, question: str, start: float | None = None,
          end: float | None = None, clients: Collection[str] | None = None, limit: int = GIVEN,
          after: str | None = None, app: str | None = None, now: float | None = None) -> dict:
    """The answer of `search` at the moment `now`: `places` and `next` (`text_search.search`),
    `reading` for the stretch or, without one, for all that was ever recorded, and `application`
    where there is an `app`."""
    return {**text_search.search(store, job, question, start, end, clients, limit, after, app),
            "reading": text_search.reading(store, job, settings, start, end, clients,
                                           windows=app is not None, now=now),
            **({} if app is None else {"application": app})}


def told(store: Store, job: str, settings: dict, start: float, end: float, now: float,
         offset: int = 0, clients: Collection[str] | None = None, app: str | None = None) -> dict:
    """The answer of `activity`: `start`, `end` and `now`; `text` (`digest.tell`), whose times are
    those of a clock that is `offset` minutes from UTC; `meetings`, those that overlap the stretch,
    the oldest first; `reading`; and `application` where there is an `app`. A stretch longer than
    `LONGEST` is refused, and so is one that begins before 1970 on that clock: Windows has no date
    for such a time."""
    if end - start > LONGEST:
        raise TextError("bad_query", f"one text covers {LONGEST // 3600} hours at the most")
    if start + 60 * offset < 0:
        raise TextError("bad_query", "a text begins in 1970 at the earliest")
    asked = text_search.asked(store, job, settings, start, end, now, offset, clients, app)
    return {"start": start, "end": end, "now": now, "text": digest.tell(asked),
            "meetings": sorted(({key: value for key, value in meeting.items()
                                 if key not in text_search.FOR_THE_CUT}
                                for computer in asked["computers"]
                                for meeting in computer["meetings"]),
                               key=lambda meeting: meeting["began"]),
            "reading": text_search.reading(store, job, settings, start, end, clients,
                                           windows=app is not None, now=now),
            **({} if app is None else {"application": app})}


# How a query is read

def searched(query: str) -> tuple:
    """What a query asks a search for, in the order in which `found` takes it: the words, the start,
    the end, the pairings, the limit and the word that goes on. The search in what was said takes
    the same keys with the same rules (`said_search.owner`)."""
    asked = _read(query)
    return (asked.get("words", [""])[0], *_narrowed(asked),
            _number(asked, "limit", 1, MOST, GIVEN), asked.get("next", [None])[0])


def _read(query: str) -> dict[str, list[str]]:
    # An empty value is one that a key does not take, and not the same as a key that is left out.
    return parse_qs(query, keep_blank_values=True)


def _narrowed(asked: dict[str, list[str]]) -> tuple:
    """The start, the end and the pairings to which a query narrows an answer, None for each that it
    does not have."""
    start, end, clients = _moment(asked, "start"), _moment(asked, "end"), asked.get("client")
    if start is not None and end is not None and end <= start:
        raise TextError("bad_query", "end is a moment after start")
    if clients is not None and "" in clients:
        raise TextError("bad_query", "client is the identifier of a pairing")
    return start, end, clients


def _moment(asked: dict[str, list[str]], key: str) -> float | None:
    """The moment that a key has, and None where the query does not have the key."""
    if key not in asked:
        return None
    given = asked[key][0]
    if not _MOMENT.fullmatch(given) or float(given) > LATEST:
        raise TextError("bad_query", f"{key} is a moment in seconds since 1970, with three "
                                     "decimals at the most")
    return float(given) if "." in given else int(given)


def _number(asked: dict[str, list[str]], key: str, least: int, most: int, otherwise: int) -> int:
    """The whole number that a key has, and `otherwise` where the query does not have the key."""
    if key not in asked:
        return otherwise
    given = asked[key][0]
    if not _NUMBER.fullmatch(given) or not least <= int(given) <= most:
        raise TextError("bad_query", f"{key} is a whole number from {least} to {most}")
    return int(given)
