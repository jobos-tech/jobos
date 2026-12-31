"""The tasks that were handed to the job's agent, at the listener. `jobos.server.autopilot` has the
records and every rule of them.

    GET  /v1/owner/jobs/<job>/autopilot          what the person sees of it (`Autopilot.told`)
    POST /v1/owner/jobs/<job>/autopilot/outcome  store what came of a turn, as the agent says it
                                                 with its tool: the number of the `turn`, the
                                                 `chat` from which it comes, and what
                                                 `Autopilot.outcome` takes

The switch, the instructions and the folder of a job have no address here: a command alone sets them
(`jobos.server.autopilot_cli`).
"""

from __future__ import annotations

import re

from jobos.server.refused import Refused

_ADDRESS = re.compile(r"/v1/owner/jobs/([^/]+)/autopilot(/outcome)?")


def owner(handler, method: str, path: str, query: str) -> tuple[int, dict] | None:
    """Answer a request to one of the owner's addresses of the autopilot, and None for any other.
    The listener has let the request through its gate for them before."""
    match = _ADDRESS.fullmatch(path)
    if not match or method != ("POST" if match[2] else "GET"):
        return None
    store = handler.service.store
    job = store.job(match[1])["slug"]
    if not match[2]:
        return 200, store.autopilot.told(job)
    body = handler._json()
    turn, chat = body.pop("turn", None), body.pop("chat", "")
    if not isinstance(chat, str):
        raise Refused(400, "bad_request", "`chat` is the identifier of a chat.")
    return 200, store.autopilot.outcome(job, turn, body, handler.service.archive.root, chat)
