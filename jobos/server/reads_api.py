"""The reads of a job's agents at the listener: which answer leaves a line in the records
(`jobos.server.reads`), and the owner's two requests about the lines.

The tools of an agent ask the server with the owner token, as every program of the owner's account
may, and name the agent in the header `X-JobOS-Agent`: the plugin for Hermes and `jobos mcp` share
the code that asks (`jobos/hermes_plugin/tools.py`). The name is what an agent says of itself, so
nothing is decided by it: it is shown to the person and is good for nothing else.

A program that asks with the token and sends no such header leaves a line as well, as one that
gives no name (`UNNAMED`). It is a script of the person's, or a Hermes that was running when JobOS
was updated: that one goes on with its older copy of the plugin until its next start. Without a line
the person would take it that nothing was read. The page asks with a key of its own and leaves none,
and no command asks here for anything of a job.

    GET  /v1/owner/jobs/<job>/reads?edges=...    what the agents of the job have read, by day
                                                 (`Reads.asked`). `edges` are the moments between
                                                 the days, as for `usage`. With `first` and `last`,
                                                 two whole seconds since 1970, it is only what was
                                                 read of the time between them
    POST /v1/owner/jobs/<job>/reads/clear        remove the lines of the job, with an empty body

`GIVES` has the addresses whose answers leave a line, and `SILENT` the others, each with why. An
address that is new to the listener has to stand in one of the two
(`tests/test_reads_requests.py`): whoever lets an agent's tool ask for something new decides what a
person is told of it.
"""

from __future__ import annotations

import contextlib
import logging
import math
import re
from datetime import date
from urllib.parse import parse_qs, unquote, urlsplit

from jobos.server import clock, meetings, timeline
from jobos.server.refused import Refused
from jobos.server.usage import edges_of

HEADER = "X-JobOS-Agent"
"""The header in which a tool names the agent that it works for: UTF-8, percent-encoded."""

HANDED_ON = "X-JobOS-Handed-On"
"""The header with which a tool says `no` where the agent is given nothing of the answer, or was
given some of it before. Such a look is no reading, and leaves no line."""

NAMELESS = "an agent over MCP"
"""What an agent is called whose name is empty. One in Hermes always has one."""

UNNAMED = "a program that gives no name"
"""What a program is called that sends no `HEADER`."""

CHARACTERS = 60
"""How many characters of an agent's name are kept."""

_ADDRESS = re.compile(r"/v1/owner/jobs/([^/]+)/([a-z]+)(?:/([^/]+))?(?:/source)?")
_READS = re.compile(r"/v1/owner/jobs/([^/]+)/reads(/clear)?")
_SECOND = re.compile(r"[0-9]{1,11}")

log = logging.getLogger("jobos.server")


def named(given: str) -> str:
    """The name of an agent as it is kept and shown, from what the header has. Another program chose
    it, so whatever does not print goes out of it, also what turns the direction of writing."""
    text = "".join(sign if sign.isprintable() else " " for sign in unquote(given))
    return " ".join(text.split())[:CHARACTERS].strip() or NAMELESS


# What an answer gives of the job: a word of `reads.WHAT`, the time that it is of, and the pairing
# of whose recordings it was, where one is known. Each function is given the server's records, the
# short name of the job, the query as `parse_qs` reads it and the body of the answer, and returns
# None where the answer holds nothing.

def _asked(query: dict) -> tuple[float | None, float | None]:
    """The time that a query names with `start` and `end`."""
    return tuple(float(query[key][0]) if key in query else None for key in ("start", "end"))


def _activity(store, job: str, query: dict, body: dict) -> tuple | None:
    """The text says what stood on the screens where these were read, and otherwise only when there
    are recordings. It is of the computer of which the most was read."""
    computers = body["reading"]["computers"]
    for what, lists in (("words", ("read", "in_part")), ("recorded", ("recorded",))):
        lasted = {one["client"]: sum(ends - begins for name in lists for begins, ends in one[name])
                  for one in computers}
        if any(lasted.values()):
            return what, *_asked(query), max(lasted, key=lasted.get)
    return None


def _frame(store, job: str, query: dict, body: bytes) -> tuple:
    at, client = timeline.moment(query["at"][0]), None
    # The picture is cut from the first of these files as a rule.
    with contextlib.suppress(timeline.TimelineError):
        client = timeline.holding(store, job, math.floor(at), query.get("client"))[0]["client"]
    return "picture", at, at, client


def _timeline(store, job: str, query: dict, body: dict) -> tuple | None:
    stretches = body["stretches"]
    return ("recorded", *_asked(query), stretches[0]["client"]) if stretches else None


def _meetings(store, job: str, query: dict, body: dict) -> tuple | None:
    """The list has when there were meetings, and one of them what was said in it."""
    if "meeting" in body:
        meeting = body["meeting"]
        return ("said", meeting["start"], meeting["end"], meeting["client"]) \
            if body["turns"] else None
    return ("meetings", *_asked(query), None) if body["meetings"] else None


def _notes(store, job: str, query: dict, body: dict) -> tuple | None:
    """The record of a day is of that day, and the one of a meeting of its time."""
    note = body.get("note")
    if note is None:
        return ("notes", None, None, None) if body["notes"] else None
    if note["day"]:
        return "notes", *clock.of(store, job).day(date.fromisoformat(note["day"])), None
    if note["meeting"]:
        met = {one["id"]: one for one in store.meetings(job, open=True)}.get(note["meeting"])
        if met is None:         # its sound was judged anew since, and the identifier has its start
            began, _ = store.meeting_began(note["meeting"])
            return "notes", began, began, None
        met = meetings.told(store, met)
        return "notes", met["start"], met["end"], met["client"]
    return "notes", None, None, None


def _statements(store, job: str, query: dict, body: dict) -> tuple | None:
    return ("statements", None, None, None) if body.get("statements", True) else None


def _work(store, job: str, query: dict, body: dict) -> tuple | None:
    """The day or the days that were asked for. Of a piece of work these are the ones of which it
    has time in the answer, and where several fit those on which each was worked on last."""
    if "sums" in body:
        return ("work", body["from"], body["to"], None) if any(body["sums"].values()) else None
    if "days" in body:
        held = any(any(body[name]) for name in ("work", "no_work", "unnamed", "out"))
        days = body["days"] if held else []
    else:
        days = [one["day"] for one in body["piece"]["days"]] if body["piece"] else [
            one["last"] for one in body["others"]]
    if not days:
        return None
    by = clock.of(store, job)
    first, last = (by.day(date.fromisoformat(day)) for day in (min(days), max(days)))
    return "work", first[0], last[1], None


def _tasks(store, job: str, query: dict, body: dict) -> tuple | None:
    """The list has what colleagues asked, and one task what was written around it as well."""
    return ("tasks", None, None, None) if body.get("tasks", True) else None


def _calendar(store, job: str, query: dict, body: dict) -> tuple | None:
    """The meetings stood on the screen at the moment of the picture from which they were read. Of
    several pictures it is the latest."""
    days = body["week"]["days"]
    shown = [day["picture"] for day in days if day["all_day"] or day["left_out"]]
    shown += [one["picture"] for day in days for one in day["meetings"]]
    shown += [one["picture"] for one in body["coming"]]
    return ("calendar", max(shown), max(shown), None) if shown else None


GIVES = {
    "activity": _activity,
    # A reply to a conversation that went on is told what was written there, as by `tasks`, and the
    # titles of the workstreams are made of that.
    "autopilot": lambda store, job, query, body: ("tasks", None, None, None)
    if body.get("workstreams", True) else None,
    "calendar": _calendar,
    "frame": _frame,
    "looks": _tasks,
    "meetings": _meetings,
    "notes": _notes,
    "record": lambda store, job, query, body: (
        _notes(store, job, query, {"note": body["record"]}) if body["record"] else None),
    # A search is told also where it found nothing.
    "said": lambda store, job, query, body: ("search_said", *_asked(query), None),
    "search": lambda store, job, query, body: ("search", *_asked(query), None),
    "statements": _statements,
    "tasks": _tasks,
    "timeline": _timeline,
    "work": _work,
}
"""What an answer gives of a job, by the word of its address behind the job."""

SILENT = {
    "brief": "the person writes it for the agent, and it stands at the beginning of every chat",
    "clock": "the tools write their times by it",
    "deletions": "the plugin removes the pictures and the answers that can hold what was deleted",
    "downloads": "a person has a stretch saved as files, on the page or by a command",
    "segments": "the tool for a picture looks here for the newest recording, and hands on none",
    "text": "how far the screens are read, in numbers",
    "bot": "no tool asks for it",
    "changes": "no tool asks for it",
    "front": "no tool asks for it",
    "pieces": "no tool asks for it",
    "play": "no tool asks for it",
    "questions": "the person asks the agent there, and no tool does",
    "reader": "no tool asks for it",
    "reads": "no tool asks for it",
    "settings": "a tool looks here for whether the daily pass names the work, and hands on none",
    "usage": "no tool asks for it",
    "variables": "no tool asks for it",
}
"""The other words, each with why an answer leaves no line. The list of the jobs and that of the
computers, which the tools need to find their own, are of no one job and leave none either."""


def leave(handler, method: str, status: int, body: dict | bytes) -> None:
    """Have a line written of an answer that gave an agent, or a program that gives no name,
    something of a job. The listener calls this once the answer is sent, so that nobody waits for
    it, and nothing that fails here reaches who asked. An answer to the page goes another way
    (`page.send`) and does not come here.

    A question is asked with GET. A reply that is refused because its conversation went on is told
    what was written there since (`drafts.settle`), and that is the one refusal with such words."""
    gave = status == 200 if method == "GET" else (
        status == 409 and body.get("error") == "went_on")
    if handler.headers.get(HANDED_ON) == "no" or not gave:
        return
    try:
        url = urlsplit(handler.path)
        match = _ADDRESS.fullmatch(url.path)
        gives = GIVES.get(match.group(2)) if match else None
        given = gives and gives(handler.service.store, match.group(1), parse_qs(url.query), body)
        if given:
            agent = handler.headers.get(HEADER)
            handler.service.store.reads.leave(
                match.group(1), UNNAMED if agent is None else named(agent), *given)
    except Exception:
        log.exception("what an agent was given could not be noted")


def owner(handler, method: str, path: str, query: str) -> tuple[int, dict] | None:
    """Answer the two requests about the lines, and None for any other. The listener has let the
    request through its gate for the owner's addresses before."""
    match = _READS.fullmatch(path)
    if not match or method != ("POST" if match.group(2) else "GET"):
        return None
    store = handler.service.store
    job = store.job(match.group(1))["slug"]
    if match.group(2):
        if handler._json():
            raise Refused(400, "bad_request", "the list is cleared with an empty body")
        return 200, {"cleared": store.reads.clear(job, handler.way)}
    # An empty value is one that a key does not take, and not the same as a key that is left out.
    asked = parse_qs(query, keep_blank_values=True)
    edges = edges_of(asked.get("edges", [""])[0])
    of = [asked[key][0] for key in ("first", "last") if key in asked]
    if of and (len(of) != 2 or not all(map(_SECOND.fullmatch, of)) or int(of[0]) >= int(of[1])):
        raise Refused(400, "bad_query", "first and last go together: two whole seconds since 1970, "
                                        "of which the first is the earlier")
    return 200, store.reads.asked(job, edges, tuple(map(int, of)) or None)
