"""The tasks that were handed to the job's agent, at the listener. `jobos.server.autopilot` has the
records and every rule of them.

    GET  /v1/owner/jobs/<job>/autopilot          how it stands and what the agent has
                                                 (`Taking.told`)
    GET  /v1/owner/jobs/<job>/autopilot/view     what the view of the page shows of it
                                                 (`jobos.server.autopilot_view`)
    GET  /v1/owner/jobs/<job>/autopilot/turn/<number>
                                                 whether the agent goes on in a turn, for the plugin
                                                 -> `over`, as `Autopilot.why_over` has it
    POST /v1/owner/jobs/<job>/autopilot/work     hand a `task` to the agent, with what the person
                                                 adds as `words`
    POST /v1/owner/jobs/<job>/autopilot/answer   answer the question of a `turn` with `words`
    POST /v1/owner/jobs/<job>/autopilot/stop     take the task of a `turn` from the agent
    POST /v1/owner/jobs/<job>/autopilot/first    have a `task` given to the agent before all others
                                                 that wait
    POST /v1/owner/jobs/<job>/autopilot/rank     set the `urgency` or the `size` of a `task`
    POST /v1/owner/jobs/<job>/autopilot/keep     say that a `task` is not for the agent
    POST /v1/owner/jobs/<job>/autopilot/reach    whether a yes of the person holds in a `turn`, for
                                                 the plugin that is about to let `what` reach
                                                 somebody else -> `yes`
    POST /v1/owner/jobs/<job>/autopilot/outcome  store what came of a turn, as the agent says it
                                                 with its tool: the number of the `turn`, the
                                                 `chat` from which it comes, and what
                                                 `Autopilot.outcome` takes

What the person changes answers with the `turn` as they are shown it, `rank` with what holds of the
task then, and `keep` with the number of the `task`. All of that but the last one and the stop is
refused while the switch is off.
The switch, what it takes, the instructions and the folder of a job have no address here: a command
alone sets them (`jobos.server.autopilot_cli`).
"""

from __future__ import annotations

import re

from jobos.server import autopilot_view
from jobos.server.refused import Refused
from jobos.server.tasks_api import _body

_ADDRESS = re.compile(r"/v1/owner/jobs/([^/]+)/autopilot"
                      r"(?:/(view|work|answer|stop|first|rank|keep|reach|outcome)|/turn/(\d+))?")

_KEYS = {"work": ("task", "words"), "answer": ("turn", "words"), "stop": ("turn",),
         "first": ("task",), "rank": ("task", "urgency", "size"), "keep": ("task",),
         "reach": ("turn", "what")}
"""What the body of each change may have."""


def owner(handler, method: str, path: str, query: str) -> tuple[int, dict] | None:
    """Answer a request to one of the owner's addresses of the autopilot, and None for any other.
    The listener has let the request through its gate for them before, and a page key through to
    what `jobos.server.page` lets it change."""
    match = _ADDRESS.fullmatch(path)
    if not match or method != ("GET" if match[2] in (None, "view") else "POST"):
        return None
    store, what = handler.service.store, match[2]
    job, pilot = store.job(match[1])["slug"], store.autopilot
    if match[3]:
        return 200, {"over": pilot.why_over(job, match[3])}
    if not what:
        return 200, store.taking.told(job)
    if what == "view":
        return 200, autopilot_view.seen(store, job)
    if what == "outcome":
        body = handler._json()
        turn, chat = body.pop("turn", None), body.pop("chat", "")
        if not isinstance(chat, str):
            raise Refused(400, "bad_request", "`chat` is the identifier of a chat.")
        return 200, pilot.outcome(job, turn, body, handler.service.archive.root, chat)
    body, more = _body(handler, _KEYS[what]), {}
    if what == "reach":
        return 200, {"yes": pilot.may_reach(job, body.get("turn"), str(body.get("what") or ""))}
    if "task" in _KEYS[what] and type(body.get("task")) is not int:
        raise Refused(400, "bad_request", "`task` is the number of a task.")
    if what == "work":
        turn = pilot.hand_over(job, body["task"], body.get("words"), handler.way)
    elif what == "first":
        turn = store.taking.first(job, body["task"], handler.way)
    elif what == "rank":
        more = {"task": body["task"], **store.taking.rank(
            job, body["task"], handler.way, body.get("urgency"), body.get("size"))}
    elif what == "keep":
        store.taking.keep(job, body["task"], handler.way)
        more = {"task": body["task"]}
    elif what == "answer":
        turn = pilot.answer(job, body.get("turn"), body.get("words"), handler.way)
    else:
        turn = body.get("turn")
        pilot.stop(job, turn, handler.way)
    if handler.service.waking is not None:      # else its next look sees that
        handler.service.waking.wake()
    return 200, more or {"turn": pilot.shown(job, turn)}
