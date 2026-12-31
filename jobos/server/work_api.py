"""What the days of a job went to, at the listener: the owner's requests about its pieces of work
and how long each of them took.

`jobos.server.work` keeps the pieces and reads a day, and `jobos.server.work_names` changes them and
has every rule about who may change what. The listener keeps the gate and hands each request over.
What is here is how a query and a body are read, and what an answer is made of:

    GET  /v1/owner/jobs/<job>/work?day=...             what a day went to: its pieces of work, each
                                                       with its stretches, and what has no name or
                                                       is not counted (`Work.day`)
    GET  /v1/owner/jobs/<job>/work/hours?from=...&to=...
                                                       how many minutes each piece took on each of
                                                       several days (`Work.hours`)
    GET  /v1/owner/jobs/<job>/work/piece?of=...        one piece, by its number or by words, with
                                                       its days and where it stopped (`Work.piece`)
    POST /v1/owner/jobs/<job>/work/names               what an agent calls the time of a day
                                                       (`work_names.name`). The answer has under
                                                       `names` what became of each entry, and under
                                                       `day` the day as it is then
    POST /v1/owner/jobs/<job>/work/set                 give a piece another title, give it another
                                                       sentence for a day, or say whether it counts
    POST /v1/owner/jobs/<job>/work/join                join a piece to another, or take it apart
                                                       where `into` is null
    POST /v1/owner/jobs/<job>/work/put                 put `times`, each from one minute to another,
                                                       into a piece, into a new one, out of every
                                                       one, or back to what has no name. With a
                                                       `sentence` the piece says that of the day.
                                                       The answer has under `took` what other pieces
                                                       lost by it (`work_names.put`)

A day is written `YYYY-MM-DD` and is one by the clock of the job. Without `day` the first request
gives today. It takes `words` as well: how many characters the rows of the stretches may have
together, up to `digest.ROOM`. Without it they have none.

The last three answer with the piece as the third request gives it: the one that has the time now,
after a join the one to which it counts, and null for time that is in none. They and `names` can say
who writes in `writer`, one of `work_names.WRITERS`, and without it that is the person.

What a key does not take is refused in a sentence that does not repeat it. Of a key of a query that
is given more than once the first value counts, and one that is not named here is passed over, as
elsewhere in the listener.
"""

from __future__ import annotations

import re
from datetime import date
from urllib.parse import parse_qs

from jobos.server import agent_state, clock, digest
from jobos.server.refused import Refused

BELOW = 10 ** 11
"""The number of a piece and a moment in a body are below this. The records hold no number of any
length, and no calendar goes on for ever."""

_ADDRESSES = {method: re.compile(f"/v1/owner/jobs/([^/]+)/work{more}") for method, more in (
    ("GET", "(?:/(hours|piece))?"), ("POST", "/(names|set|join|put)"))}


def owner(handler, method: str, path: str, query: str) -> tuple[int, dict] | None:
    """Answer a request about what the days of a job went to, and None for any other request. The
    listener has let the request through its gate for the owner's addresses before, and a page key
    through to what `jobos.server.page` lets it read and change."""
    match = method in _ADDRESSES and _ADDRESSES[method].fullmatch(path)
    if not match:
        return None
    job, what = match.groups()
    by = clock.of(handler.service.store, job)
    if method == "POST":
        return 200, _changed(handler, job, what, by)
    return 200, _asked(handler, job, what, by, parse_qs(query, keep_blank_values=True))


def _asked(handler, job: str, what: str | None, by: clock.Clock,
           query: dict[str, list[str]]) -> dict:
    """The answer to a question: for several days, for a piece, or for one day."""
    service = handler.service
    work, settings, now = service.store.work, service.settings, service.clock()

    def one(key: str) -> str | None:
        return query[key][0] if key in query else None

    if what == "hours":
        first, last = (_day(one(key), key, "bad_query", by) for key in ("from", "to"))
        return work.hours(job, first, last, by, settings, now)
    if what == "piece":
        of = (one("of") or "").strip()
        if not of:
            raise Refused(400, "bad_query", "of is the number of a piece of work, or words of its "
                                            "title or of a sentence")
        return work.piece(job, of, by, settings, now)
    words = one("words") if "words" in query else "0"
    if not (re.fullmatch("[0-9]{1,6}", words) and int(words) <= digest.ROOM):
        raise Refused(400, "bad_query", f"words is a whole number from 0 to {digest.ROOM}")
    day = _day(one("day"), "day", "bad_query", by) if "day" in query else by.date(now)
    return {**_of_day(service, job, day, by, now, int(words)), **agent_state.beside(handler, job)}


def _of_day(service, job: str, day: date, by: clock.Clock, now: float, *words: int) -> dict:
    """What a day went to (`Work.day`), and beside it `windows`, a sentence for the person, where
    the names of the windows come with the next login (`present.windows_later`)."""
    found = service.store.work.day(job, day, by, service.settings, now, *words)
    said = service.present and service.present.windows_later(job, found["unnamed"])
    return {**found, "windows": said} if said else found


def _changed(handler, job: str, what: str, by: clock.Clock) -> dict:
    """The answer to a change. Whether it may be made is for `work_names` to say. What is seen to
    here is that the body names one change, whole."""
    # The listener imports this module, and what writes the names is looked up when it is needed.
    from jobos.server import work_names

    service, way = handler.service, handler.way
    store, settings, now = service.store, service.settings, service.clock()
    body = dict(handler._json())
    if what == "names":
        agents = [one for one in work_names.WRITERS if one != "person"]
        names, left = body.get("names"), body.get("left", [])
        if (not set(body) <= {"writer", "day", "names", "left"} or body.get("writer") not in agents
                or not _all(names, dict) or not _all(left, list)):
            raise Refused(400, "bad_work", f"names are given with `writer`, one of {_or(agents)}, "
                                           "`day`, `names`, a list of objects, and `left`, a list "
                                           "of lists")
        day = _day(body.get("day"), "day", "bad_work", by)
        return {"names": work_names.name(store, job, body["writer"], day, names, left, by,
                                         settings, now, way),
                "day": _of_day(service, job, day, by, now)}
    writer, piece, more = body.pop("writer", "person"), body.get("piece"), {}
    if writer not in work_names.WRITERS:
        raise Refused(400, "bad_work", f"writer is one of {_or(work_names.WRITERS)}")
    if what == "set":
        change = {key: value for key, value in body.items() if key != "piece"}
        if not _whole(piece) or not (
                set(change) == {"title"} and isinstance(change["title"], str)
                or set(change) == {"counts"} and isinstance(change["counts"], bool)
                or set(change) == {"day", "sentence"} and isinstance(change["sentence"], str)):
            raise Refused(400, "bad_work", "a piece of work is changed with `piece`, its number, "
                                           "and one of `title`, `counts`, which is true or false, "
                                           "and `sentence` with its `day`")
        if "day" in change:
            change["day"] = _day(change["day"], "day", "bad_work", by)
        work_names.set_piece(store, job, writer, piece, by, now, way, **change)
    elif what == "join":
        into = body.get("into")
        if set(body) != {"piece", "into"} or not _whole(piece) or not (
                into is None or _whole(into)):
            raise Refused(400, "bad_work", "two pieces of work are joined with `piece` and `into`, "
                                           "their numbers, and taken apart where `into` is null")
        work_names.join(store, job, writer, piece, into, now, way)
        piece = piece if into is None else into
    else:
        times = _times(body.pop("times", None))
        if (not times or len(set(body) - {"sentence"}) != 1
                or not isinstance(body.get("sentence", ""), str) or not (
                    _whole(piece) or isinstance(body.get("title"), str)
                    or body.get("out") is True or body.get("again") is True)):
            raise Refused(400, "bad_work", "time is put with `times`, a list of [from, to] in the "
                                           "order of time, whole minutes in seconds since 1970, "
                                           "and one of `piece`, a number, `title`, `out` and "
                                           "`again`, which are true. It can have `sentence`, a "
                                           "text, beside them")
        piece, more["took"] = work_names.put(store, job, writer, times, by, settings, now, way,
                                             **body)
    if piece is None:
        return {"piece": None, **more}
    return {"piece": store.work.piece(job, str(piece), by, settings, now)["piece"], **more}


def _day(text: str | None, key: str, code: str, by: clock.Clock) -> date:
    """The day that a request names under `key`. One at the end of the calendar is no day by every
    clock."""
    if isinstance(text, str) and re.fullmatch("[0-9]{4}-[0-9]{2}-[0-9]{2}", text):
        try:
            day = date.fromisoformat(text)
            by.day(day)
            return day
        except ValueError:
            pass
    raise Refused(400, code, f"{key} is a date that exists, written YYYY-MM-DD")


def _whole(value) -> bool:
    """Whether this is a whole number that the records can hold. Python takes `true` for one."""
    return type(value) is int and 0 <= value < BELOW


def _times(given) -> list[tuple[int, int]]:
    """The times of a body, each from one minute to a later one and none before the end of the one
    before it. An empty list for anything else."""
    if not _all(given, list) or any(len(one) != 2 for one in given):
        return []
    moments = [moment for one in given for moment in one]
    if not all(_whole(moment) and moment % 60 == 0 for moment in moments) or any(
            first >= until for first, until in given) or moments != sorted(moments):
        return []
    return [(first, until) for first, until in given]


def _all(value, kind: type) -> bool:
    return isinstance(value, list) and all(isinstance(one, kind) for one in value)


def _or(words) -> str:
    *others, last = words
    return f"{', '.join(others)} and {last}"
