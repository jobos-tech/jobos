"""The calendar of a job at the listener (`jobos.server.calendar_weeks`): the owner's request for
what was read of it, and the one with which an agent says what a picture of it shows.

    GET  /v1/owner/jobs/<job>/calendar?week=...    `week`, the one in which that day lies, and
                                                   without the query the one of today
                                                   (`Weeks.current`); `coming`, the meetings of the
                                                   next seven days; and `now`, the moment from which
                                                   on these are counted
    POST /v1/owner/jobs/<job>/calendar             what an agent says of the picture at `moment`,
                                                   in seconds since 1970, in the form of
                                                   `Weeks.keep`. `clients` names the pairings of the
                                                   computer that is meant, where several recorded
                                                   then. The answer is the `week` as it is kept

A reading is of a picture that there is. So the moment has to be that of the picture about which the
server asks the agent just now, or one close to it that is taken for that (`Reader.meant` in
`jobos.server.calendar_read`), or one of a recording of the job.

A title is a word that stood on somebody's screen. A refusal repeats it to the agent that has said
it, and no line of the server's log has it.
"""

from __future__ import annotations

import math
import re
from datetime import date
from typing import Any
from urllib.parse import parse_qs

from jobos.server import timeline
from jobos.server.refused import Refused
from jobos.server.text_search import LATEST

BODY_BYTES = 256 * 1024
"""The most bytes that a request holds which brings a week."""

_ADDRESS = re.compile("/v1/owner/jobs/([^/]+)/calendar")


def owner(handler, method: str, path: str, query: str) -> tuple[int, dict] | None:
    """Answer a request about the calendar of a job, and None for any other. The listener has let
    the request through its gate for the owner's addresses before."""
    match = _ADDRESS.fullmatch(path)
    if method not in ("GET", "POST") or not match:
        return None
    store, now = handler.service.store, handler.service.clock()
    job = store.job(match.group(1))["slug"]
    if method == "POST":
        return 200, {"week": _kept(handler.service, job, handler._json(BODY_BYTES))}
    asked = parse_qs(query, keep_blank_values=True).get("week")
    return 200, {"now": now, "coming": store.calendar.coming(job, now),
                 "week": store.calendar.week(job, _day(asked[0]) if asked else
                                             store.calendar.current(job, now))}


def _day(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise Refused(400, "bad_query", "week is a day of it, such as 2026-03-14") from None


def _kept(service, job: str, said: dict) -> dict:
    """Keep what an agent says of a picture, and return the week as it is then."""
    store, reader = service.store, service.calendar
    moment, clients = said.get("moment"), said.get("clients")
    if not _is_moment(moment):
        raise Refused(400, "bad_calendar", "moment is the one of the picture, in seconds since "
                                           "1970")
    if clients is not None and not (isinstance(clients, list)
                                    and all(isinstance(one, str) for one in clients)):
        raise Refused(400, "bad_calendar", "clients is a list of identifiers of computers")
    client, moment = (reader.meant(job, moment) if reader else None) or (timeline.holding(
        store, job, math.floor(moment), clients)[0]["client"], moment)
    week = store.calendar.keep(job, client, moment, said)
    if reader:
        reader.took(job, moment, week)
    return week


def _is_moment(value: Any) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and 0 <= value <= LATEST)
