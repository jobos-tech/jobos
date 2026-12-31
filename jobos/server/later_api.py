"""What is worked at a later time, at the listener. `jobos.server.later` has the records and every
rule of them.

    GET  /v1/owner/jobs/<job>/autopilot/later      what waits for its time (`Later.told`)
    POST /v1/owner/jobs/<job>/autopilot/later      hand a `task` over with the `words` of the person
                                                   and the time `at`, which has a `zone` where it is
                                                   by another clock than that of the job
    POST /v1/owner/jobs/<job>/autopilot/later/now  have a `task` not wait for its time
"""

from __future__ import annotations

import re

from jobos.server.tasks_api import _body

_ADDRESS = re.compile(r"/v1/owner/jobs/([^/]+)/autopilot/later(/now)?")


def owner(handler, method: str, path: str, query: str) -> tuple[int, dict] | None:
    """Answer a request to one of the owner's addresses of these, and None for any other. The
    listener has let the request through its gate for them before."""
    match = _ADDRESS.fullmatch(path)
    if not match or method != "POST" and (match[2] or method != "GET"):
        return None
    store = handler.service.store
    job, later = store.job(match[1])["slug"], store.later
    if method == "GET":
        return 200, {"later": later.told(job)}
    body = _body(handler, ("task",) if match[2] else ("task", "words", "at", "zone"))
    if match[2]:
        return 200, {"turn": later.now(job, body.get("task"), handler.way)}
    at, zone = body.get("at"), body.get("zone")
    return 200, {"later": later.hand_over(job, body.get("task"), body.get("words"),
                                          at if zone is None else f"{at} {zone}", handler.way)}
