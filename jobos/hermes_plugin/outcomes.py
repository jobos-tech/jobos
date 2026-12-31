"""What an agent stores of a task that the person has handed to it: the tool `jobos_outcome`.

JobOS begins a chat with the agent for such a task (`jobos.server.waking`). The text of a turn has
its number, the rules, and what can come of it. `store` hands that to the server, which holds it to
the rules and answers in words that say what to change. Nothing here sends anything to anybody: a
reply is shown to the person, who sends it.

The server knows the chat that has a turn, and takes nothing of it from another one. A run that
Hermes starts at a time is no such chat, and is refused here.
"""

from __future__ import annotations

import json
import time
from typing import Any

from . import tasks, tools
from .clock import Clock
from .tools import Away, Failed, No, Server, answering

SCHEDULED = ("JobOS hands no task to a run that is scheduled, so nothing was stored. This tool is "
             "for a chat that JobOS itself has begun with a task.")

OLDER = ("This JobOS server hands no task to an agent yet. `jobos update` on its computer brings "
         "it up to date.")

WAITS, EVERY = 90.0, 3.0
"""For how many seconds a server that is away is waited for, and how often it is tried meanwhile. An
update has it away for some ten seconds. Hermes Agent 1.1.2 waits 420 seconds for a tool."""

AWAY = ("The JobOS server is away, so nothing was stored. Call this tool again in a minute with the "
        "same words. If that fails too, say in your answer what came of the task, and end it.")

OVER = "The turn is over, and the person reads what you stored. Do nothing more for this task here."
STEP = ("The yes is used with this. Take that one step now and nothing beyond it, and store what "
        "came of the task when you are done.")
"""What an agent is told once something was stored: of an outcome, and of `step_done`."""


@answering
def store(settings: dict, args: dict) -> dict:
    """`jobos_outcome`. Nobody is there in such a turn who could start a server that is away, and
    what the agent does not store the person never sees. So this waits for the server. One that had
    stored the outcome before the connection broke takes it no second time."""
    until = time.monotonic() + WAITS
    while True:
        try:
            return tasks._given(_stored, settings, args)
        except Away:
            if time.monotonic() + EVERY > until:
                raise Failed(AWAY) from None
            time.sleep(EVERY)


def _stored(settings: dict, server: Server, clock: Clock, args: dict) -> dict:
    """The server stores it or refuses it with a sentence, which the agent is given as it is. Where
    somebody wrote into the conversation meanwhile, that is under `said` beside the sentence."""
    if settings.get("scheduled"):
        raise No(SCHEDULED)
    turn = tools._number(args.get("turn"))
    if not turn:
        raise No(f"`turn` is {args.get('turn')!r}, and is the number of the turn, which the last "
                 "text of JobOS in this chat gives.")
    said = _said(args, clock)
    if isinstance(said.get("reply"), dict):
        said["reply"] = _said(said["reply"], clock)
    try:
        answer = json.loads(server.to_job("autopilot/outcome", {
            **said, "turn": turn, "chat": settings.get("chat", "")}))
    except Failed as failed:
        if failed.more.get("code") == "not_found":
            raise No(OLDER) from None
        failed.more.pop("seen", None)       # the server keeps it with the turn
        raise
    return {"job": server.job, **answer, "note": STEP if answer["stored"] == "step_done" else OVER}


def _said(given: dict[str, Any], clock: Clock) -> dict[str, Any]:
    """What a model said, without the keys that it left empty: it can fill in every one that the
    tool has. A thing on which the words rest is found by the moment that it is by the job's
    clock."""
    said = {key: value for key, value in given.items() if value}
    if isinstance(said.get("rests_on"), list):
        said["rests_on"] = [tasks._timed(one, clock) for one in said["rests_on"]]
    return said
