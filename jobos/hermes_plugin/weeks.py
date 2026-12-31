"""The calendar of a job in the tools: `tell` says which meetings are still to come and what stands
in a week, and `keep` hands the server what the agent has read in a picture of a calendar.

The server has every rule about what is taken, and which reading of a week counts
(`jobos.server.calendar_weeks`). Its sentences go to the agent as they are: what it refuses is put
right by looking at the picture again.

Both answer with a week in the same form, so an agent sees at once what became of what it has said:
the times by the clock of the job, also where the picture named another one.
"""

from __future__ import annotations

import json
from datetime import date

from .clock import Clock
from .tools import No, Server, _client, _local, _moment, _several, answering, dated

OLDER = ("This JobOS server does not know calendars yet. `jobos update` on its computer brings it "
         "up to date.")

SAYS = ("days", "from", "to", "zone", "lines", "columns", "meetings", "left_out", "unreadable")
"""What an agent says of a picture, by the names that the server takes."""

TIME = "%H:%M"

WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")

WHOLE = "the whole day"
"""What stands in `seen` of a day of which the picture showed every hour."""

CHANGED = ("The time zone of the job was changed since this was read. If the one before was wrong, "
           "these times are too.")


@answering
@dated
def tell(server: Server, clock: Clock, args: dict) -> dict:
    """`jobos_calendar`."""
    try:
        found = json.loads(server.about_job("calendar", week=args.get("week") or None))
    except No as no:
        raise _older(no) from None
    return {"job": server.job, "now": _local(found["now"], clock),
            "coming": [{**_timed(one, clock), "as_of": _local(one["picture"], clock)}
                       for one in found["coming"]],
            "week": _week(found["week"], clock)}


@answering
@dated
def keep(server: Server, clock: Clock, args: dict) -> dict:
    """`jobos_keep_week`."""
    if not args.get("moment"):
        raise No("`moment` is missing: the moment of the picture, as the question or jobos_screen "
                 "gave it.")
    said = {key: args[key] for key in SAYS if args.get(key) is not None}
    said["moment"] = _moment(str(args["moment"]), "moment", clock)
    if pairings := _client(server, args.get("computer")):
        said["clients"] = [one["id"] for one in pairings]
    try:
        week = json.loads(server.to_job("calendar", said))["week"]
    except No as no:
        if no.more.get("code") == "several_clients":
            raise _several(server, no.more.get("clients", [])) from None
        raise _older(no) from None
    return {"job": server.job, "week": _week(week, clock)}


def _older(no: No) -> No:
    """The same refusal, and of a server that has no such address that it is older."""
    return No(OLDER) if no.more.get("code") == "not_found" else no


def _week(week: dict, clock: Clock) -> dict:
    """A week as an agent reads it. What there is nothing of is left out, but for the two that a
    model could take for one another: a day that was not seen has null in `seen`."""
    failed = week["failed"]
    return {"from": week["days"][0]["day"], "to": week["days"][-1]["day"], "state": week["state"],
            "as_of": None if week["picture"] is None else _local(week["picture"], clock),
            "days": [_day(one, clock) for one in week["days"]],
            **({"not_read": week["left_out"]} if week["left_out"] else {}),
            **({"failed": {"at": _local(failed["picture"], clock), "why": failed["reason"]}}
               if failed else {}),
            **({"note": CHANGED} if week["moved"] else {})}


def _day(day: dict, clock: Clock) -> dict:
    on = date.fromisoformat(day["day"])
    begins, ends = clock.day(on)
    hours = [f"{clock.written(first, TIME)} to "
             f"{'24:00' if last == ends else clock.written(last, TIME)}"
             for first, last in day["seen"]]
    return {"day": day["day"], "weekday": WEEKDAYS[on.weekday()],
            "seen": WHOLE if day["seen"] == [[begins, ends]] else " and ".join(hours) or None,
            **({"all_day": [one["title"] for one in day["all_day"]]} if day["all_day"] else {}),
            **({"meetings": [_timed(one, clock) for one in day["meetings"]]}
               if day["meetings"] else {}),
            **({"not_read": day["left_out"]} if day["left_out"] else {})}


def _timed(meeting: dict, clock: Clock) -> dict:
    return {"title": meeting["title"], "begin": _local(meeting["start"], clock),
            "end": None if meeting["end"] is None else _local(meeting["end"], clock)}
