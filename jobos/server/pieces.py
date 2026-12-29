"""What a stretch of a job has to play: the picture files of one computer, in the order in which
they are played, and what of the stretch lies in none of them, with the reason.

Whoever goes through a stretch from its first to its last moment asks for this once and goes by the
list. A file is looked up by its own start then, and never by the moment at which the one before it
ended, so nothing is played twice or left out where files overlap or begin in the same second.
"""

from __future__ import annotations

import itertools
import math
import re
from typing import Collection, Iterable
from urllib.parse import parse_qs

from jobos import ring
from jobos.server.refused import Refused
from jobos.server.store import Store
from jobos.server.timeline import LATE_SECONDS, computers

WHY = ("not_kept", "deleted", "sound", "nothing")
"""The words for why there is no picture. For a moment of which several are true the first one is
said, as in the answer for its picture (`timeline.frame`)."""

_ADDRESS = re.compile(r"/v1/owner/jobs/([^/]+)/pieces")


def owner(handler, method: str, path: str, query: str) -> tuple[int, dict] | None:
    """Answer `GET /v1/owner/jobs/<job>/pieces?start=S&end=E&client=C`, and None for any other
    request. The listener has let the request through its gate for the owner's addresses before, and
    a page key through to what `jobos.server.page` lets it read.

    `client` is given once for each pairing of the computer. One that the job has not is passed over
    beside another and refused alone, as `frame` does it. The answer is that of `found`, with the
    pairing, the start and the end of each file. The end is null where the computer never said when
    that recording ended.
    """
    match = _ADDRESS.fullmatch(path)
    if method != "GET" or not match:
        return None
    store = handler.service.store
    job = store.job(match.group(1))["slug"]
    asked = parse_qs(query)
    first, last = _edge(asked, "start"), _edge(asked, "end")
    clients = asked.get("client")
    if clients is None:
        raise Refused(400, "bad_query", "client, the identifier of a pairing, is required, once "
                                        "for each pairing of the computer")
    if not any(client.job == job and client.id in clients for client in store.clients()):
        raise Refused(404, "no_picture", "nothing was recorded for this job by such a pairing")
    answer = found(store, job, clients, first, last)
    return 200, {"pieces": [{"client": row["client"], "start": row["start"], "end": row["ended"]}
                            for row in answer["pieces"]], "gaps": answer["gaps"]}


def _edge(asked: dict[str, list[str]], name: str) -> int:
    """An edge of the stretch, read as the timeline reads it."""
    if name not in asked:
        raise Refused(400, "bad_query", "start and end, the edges of the stretch in seconds since "
                                        "1970, are required")
    try:
        return int(asked[name][0])
    except ValueError:
        raise Refused(400, "bad_query", f"{name} is a whole number") from None


def found(store: Store, job: str, clients: Collection[str], first: int, last: int) -> dict:
    """What of the stretch `[first, last)` these pairings of one computer have to play.

    `pieces`: the picture files that hold a moment of it (`ring.may_hold`) and are kept, in the
    order in which they are played: rows of `segments`, by their start, then by their end, then by
    their pairing. A file of which nobody said when it ended counts as the one that ended last.

    `gaps`: what of the stretch lies in none of them, for longer than `LATE_SECONDS`, each with
    `from`, `to` and `why`: `nothing` where there is no recording, `sound` where there is sound and
    no picture, `not_kept` where the picture was deleted for its age, and `deleted` where a person
    had deleted what was recorded. A file whose end is not known is taken to reach the end of its
    period, as on the timeline.
    """
    kept = sorted((row for row in _files(store, job, clients, first, last)
                   if row["track"] == ring.VIDEO and row["pruned_at"] is None), key=lambda row: (
        row["start"], math.inf if row["ended"] is None else row["ended"], row["client"]))
    return {"pieces": kept,
            "gaps": missing(store, job, clients, first, last, map(span, kept))}


def missing(store: Store, job: str, clients: Collection[str], first: int, last: int,
            held: Iterable[tuple[float, float]]) -> list[dict]:
    """The gaps of a stretch, as `found` gives them, where `held` is what there is to play: from
    when to when, in the order in which it is played."""
    rows = _files(store, job, clients, first, last)
    pictures = [row for row in rows if row["track"] == ring.VIDEO]
    reasons = {"not_kept": [span(row) for row in pictures if row["pruned_at"] is not None],
               "deleted": _deleted(store, job, clients),
               "sound": [span(row) for row in rows if row["track"] == ring.AUDIO],
               "nothing": [(-math.inf, math.inf)]}
    gaps, reached = [], first
    for begin, end in [*held, (last, last)]:
        if min(begin, last) - reached > LATE_SECONDS:
            gaps += _told(reached, min(begin, last), reasons)
        reached = max(reached, end)
    return gaps


def apart(stretches: Collection[dict], stands: dict[str, str]) -> set[str]:
    """The computers of which two pairings recorded at the same time, for longer than the files of
    one recorder can overlap, by `stretches` of the timeline. Only the name says that pairings are
    one computer's (`stands`, as `timeline.computers` gives it), and these are taken for two
    computers that had one name. The page has the same rule for its bars (`doubled` in
    `pagefiles/timeline.js`)."""
    return {stands[one["client"]] for one in stretches for other in stretches
            if one["client"] != other["client"]
            and one["start"] <= other["start"] < one["end"] - LATE_SECONDS
            and stands[one["client"]] == stands[other["client"]]}


def _files(store: Store, job: str, clients: Collection[str], first: int, last: int) -> list[dict]:
    """The files of these pairings that may hold a moment of the stretch, as rows of `segments`."""
    # No file reaches further past its start than a period and the late seconds.
    return [row for row in store.segments(job, first - ring.PERIOD - LATE_SECONDS, last)
            if row["client"] in clients
            and ring.may_hold(row["start"], row["ended"], first, last)]


def span(row: dict) -> tuple[int, int]:
    """From when to when a file reaches on the timeline."""
    ended = row["ended"]
    return row["start"], ring.period_end(row["start"]) if ended is None else ended


def _deleted(store: Store, job: str, clients: Collection[str]) -> list[tuple[int, int]]:
    """From when to when a person had deleted what the computers of these pairings recorded, which
    `timeline.absent` says of a moment too."""
    stands = computers(store.clients())
    asked = {stands.get(client) for client in clients}
    return [(first, last) for made in store.deletions(job)
            for client, (first, last) in made["removed"].items() if stands[client] in asked]


def _told(first: int, last: int, reasons: dict[str, list]) -> list[dict]:
    """The gaps in `[first, last)`, a stretch without a picture: one for each run of one reason.
    `reasons` has the spans in which each word is true. A run that is no longer than `LATE_SECONDS`
    is the change from one file to the next, and goes with the run beside it."""
    edges = sorted({first, last, *(edge for spans in reasons.values() for span in spans
                                   for edge in span if first < edge < last)})
    runs: list[dict] = []
    for begin, end in itertools.pairwise(edges):
        why = next(why for why in WHY if any(one <= begin and end <= other
                                             for one, other in reasons[why]))
        if runs and runs[-1]["why"] == why:
            runs[-1]["to"] = end
        else:
            runs.append({"from": begin, "to": end, "why": why})
    found: list[dict] = []
    for run in runs:
        if found and (run["why"] == found[-1]["why"] or run["to"] - run["from"] <= LATE_SECONDS):
            found[-1]["to"] = run["to"]
        elif found and found[-1]["to"] - found[-1]["from"] <= LATE_SECONDS:
            found[-1].update(to=run["to"], why=run["why"])
        else:
            found.append(run)
    return found
