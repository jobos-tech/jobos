"""The workstreams of a job at the listener. `jobos.server.workstreams` has the records and every
rule of them.

    GET  /v1/owner/jobs/<job>/autopilot/workstreams
                                    all of them (`Workstreams.told`)
    POST /v1/owner/jobs/<job>/autopilot/workstreams/move
                                    put a `task` into a workstream: `to` is its number, or null for
                                    a chat of its own, and `new` in its place the title of another
                                    one. The answer says where the task is (`Workstreams.place`)
    POST /v1/owner/jobs/<job>/autopilot/workstreams/title
                                    give a `workstream` another `title`
    POST /v1/owner/jobs/<job>/autopilot/workstreams/finish
                                    finish a `workstream`
    POST /v1/owner/jobs/<job>/autopilot/workstreams/reopen
                                    open a finished `workstream` again

Where a task is worked stands with the task as well (`jobos.server.tasks_api`).
"""

from __future__ import annotations

import re

from jobos.server.refused import Refused
from jobos.server.tasks_api import _body

_ADDRESS = re.compile(r"/v1/owner/jobs/([^/]+)/autopilot/workstreams"
                      r"(?:/(move|title|finish|reopen))?")

_KEYS = {"move": ("task", "to", "new"), "title": ("workstream", "title"),
         "finish": ("workstream",), "reopen": ("workstream",)}
"""The keys that the body of each change may hold."""


def owner(handler, method: str, path: str, query: str) -> tuple[int, dict] | None:
    """Answer a request to one of the owner's addresses of the workstreams, and None for any other.
    The listener has let the request through its gate for them before."""
    match = _ADDRESS.fullmatch(path)
    if not match or method != ("POST" if match[2] else "GET"):
        return None
    store = handler.service.store
    job, streams = store.job(match[1])["slug"], store.workstreams
    if not match[2]:
        return 200, {"workstreams": streams.told(job)}
    body = _body(handler, _KEYS[match[2]])
    if match[2] == "move":
        if ("to" in body) == ("new" in body):
            raise Refused(400, "bad_request", "`to` is the number of a workstream, or null for a "
                                              "chat of its own, and `new` is the title of another "
                                              "one. The request has one of the two.")
        new = "new" in body
        return 200, {"workstream": streams.move(job, body.get("task"),
                                                body["new" if new else "to"], handler.way, new=new)}
    which = body.get("workstream")
    if match[2] == "title":
        return 200, {"workstream": streams.rename(job, which, body.get("title"), handler.way)}
    does = streams.finish if match[2] == "finish" else streams.reopen
    return 200, {"workstream": does(job, which, handler.way)}
