"""The looks of a job's agents at the listener (`jobos.server.looks`).

    GET  /v1/owner/jobs/<job>/looks/<id>   what whoever is at work on a look is given of the
                                           conversation, as it is now (`drafts.for_look`)
    POST /v1/owner/jobs/<job>/looks/next   an agent asks for work, or reports something. The body is
                                           one of these:

        {} or {"tells": true}              what there is to do now, `{"look": 57, "tell": {...}}`,
                                           each null where there is nothing. `tells` says that the
                                           agent has a place to which it can send something, and
                                           `tell` has what it is to send there (`Looks.next`).
                                           With false it has none and the person wants a message,
                                           so JobOS's bot may send it. Without the word nobody may
                                           (`Looks.told_by`).
                                           While the autopilot of the job is on, `"rates": true`
                                           stands beside a look
        {"not_made": 57}                   a look that was handed out could not be begun
        {"told": [56]}                     the message about these looks was sent
        {"not_told": [56], "why": "2"}     it was not, and what the program ended with that was to
                                           send it. Both have in `turns` which turns of the
                                           autopilot the message told of, where `tell` had that

Both are asked by the plugin of the agent, with the owner token. No page key is let through to them.
A report is answered with two nulls, also one about a look that there is not: whoever reports it can
do nothing about it. What comes of a look is stored with `POST .../tasks/settle`
(`jobos.server.drafts`).
"""

from __future__ import annotations

import re

from jobos.server import clock, drafts
from jobos.server.refused import Refused

_NEXT = re.compile(r"/v1/owner/jobs/([^/]+)/looks/next")
_LOOK = re.compile(r"/v1/owner/jobs/([^/]+)/looks/([0-9]{1,18})")

_TAKES = ("This request has an empty object or `tells`, true or false, to ask for work. To report "
          "something it has `not_made` with the number of a look, `told` with a list of such "
          "numbers, or `not_told` with a list of them and in `why` what the program ended with. "
          "Beside the last two `turns` can have a list of the numbers of turns.")


def owner(handler, method: str, path: str, query: str) -> tuple[int, dict] | None:
    """Answer the request, and None for any other one. The listener has let it through its gate for
    the owner's addresses before.

    An agent asks many times a minute whether there is something to do. An answer that hands out
    nothing leaves no line in the server's log."""
    store, match = handler.service.store, _LOOK.fullmatch(path)
    if method == "GET" and match:
        job = store.job(match.group(1))["slug"]
        return 200, drafts.for_look(store, handler.service.archive.root, job, int(match.group(2)),
                                    clock.of(store, job))
    match = _NEXT.fullmatch(path)
    if method != "POST" or not match:
        return None
    body = handler._json()
    job, now = store.job(match.group(1))["slug"], store.clock()
    what, given = _reported(body)
    if what == "tells":
        answer = store.looks.next(job, given, now)
        handler.quiet = answer == {"look": None, "tell": None}
        return 200, answer
    if what == "not_made":
        store.looks.not_made(job, given)
    else:
        store.looks.told(job, given, now, body.get("why"), body.get("turns", ()))
    return 200, {"look": None, "tell": None}


def _reported(body: dict) -> tuple[str, bool | None | int | list[int]]:
    """What a request says, and of what. A question for work is `tells`, also without that word."""
    keys = set(body)
    if keys <= {"tells"} and type(body.get("tells", False)) is bool:
        return "tells", body.get("tells")
    if keys == {"not_made"} and type(body["not_made"]) is int:
        return "not_made", body["not_made"]
    for word, beside in (("told", set()), ("not_told", {"why"})):
        if keys - {"turns"} == {word} | beside and _are_numbers(body[word]) \
                and _are_numbers(body.get("turns", [])) \
                and all(isinstance(body[key], str) for key in beside):
            return word, body[word]
    raise Refused(400, "bad_request", _TAKES)


def _are_numbers(given: object) -> bool:
    return isinstance(given, list) and all(type(one) is int for one in given)
