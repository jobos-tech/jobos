"""`jobos server delete --app`: delete what was recorded while one application was in front.

The log of the windows (`jobos.server.front`) says when that was. Each such time is deleted as a
stretch is that a person names (`jobos.server.deletion`): whole recordings go, with all that goes
with them, and one of that time that comes later is turned away. An entry of the records says so of
one stretch, so the server is asked for a deletion for each. The person is shown what all of them
remove as one plan, and is asked once.

Nothing is deleted by a part of a name that several applications have: they are named, and the
person gives the whole name of one.
"""

from __future__ import annotations

import argparse
import bisect
import math
import re
import sys
from dataclasses import dataclass, replace

from jobos import paths, ring
from jobos.server import (clock, deletion, front, notes, run, tasks_cli, text_cli, text_search)
from jobos.server.store import Store

TIMES = 8
"""Of how many times the question says of each computer that their recordings go. Of the others it
says how many they are."""


@dataclass(frozen=True)
class _There:
    """Where the application was in front of one computer."""

    name: str
    """What the computer is called."""

    pairings: list[str]
    visits: list[dict]
    """The turns of the application (`front.turns`), in the order of time."""

    stretches: list[tuple[int, int]]
    """What is asked for: each from its first second up to the one after its last."""

    recordings: list[dict]
    """The recordings that go with them, as rows of `segments`, in the order of time. Two stretches
    can share one, as the sound of five minutes in which the picture was begun anew, and that
    counts once."""


def delete(args: argparse.Namespace, dirs: paths.Dirs, terminal, first: int, last: int) -> int:
    """Show what goes between the two moments, ask, and have the server carry out what was shown.
    Where more would go of a stretch by then, the server deletes nothing of it, and the person is
    shown what is left and asked again. The status is 0 where all of it is gone.

    The log goes with the recordings, so what was shown and is not deleted yet is remembered here.
    Where the command ends before that is gone, it says how to delete it."""
    from jobos.client import deletions

    cli, app, done = text_cli._cli(), None, []
    meetings: set[str] = set()
    still: set[str] = set()         # what of it the ring of this computer still has
    left: list[_There] = []
    try:
        while True:
            store = Store(run.store_path(dirs))
            try:
                by = clock.of(store, args.job)
                app, there, unnoted = _found(store, args, app, left, first, last, by)
                asked = [{"from": begins, "to": ends, "keep_notes": args.keep_notes,
                          "clients": one.pairings}
                         for one in there for begins, ends in one.stretches]
                plans = [cli._would_go(dirs, args, one) for one in asked]
                # After the plans, by which the server judges later whether more goes than was
                # shown. So none goes unseen that arrives meanwhile.
                there = [replace(one, recordings=_recordings(store, args.job, one))
                         for one in there]
            finally:
                store.close()
            if left:
                terminal.say("By now more would go than you were shown, so this was stopped there. "
                             + ("This is what goes now:" if there else
                                f"Nothing is left of {tasks_cli._line(app)}."))
            if not there:
                break
            for line in _planned(app, _as_one(plans), there, unnoted, args, by):
                terminal.say(line)
            if args.yes:
                terminal.say("It cannot be undone.")
            elif not cli._agreed(terminal):
                terminal.say("Nothing more was deleted." if done else "Nothing was deleted.")
                if done:
                    terminal.say(_deleted(done, meetings, by))
                return 1
            left = there
            for one, plan in zip(asked, plans):
                status, answer = cli._deletion(dirs, args.job, {
                    **one, "day_notes": cli._days_that_go(args, plan["plan"]),
                    "within": plan["removed"] or {"from": one["from"], "to": one["to"]}})
                if status != 200:
                    break
                done.append(answer)
                still |= deletions.remove_deleted_there(dirs, one["clients"], one["from"],
                                                        one["to"])
                meetings.update(meeting["id"] for meeting in plan["plan"]["meetings"])
                left = _after_the_first(left)
            if not left:
                break
    except KeyboardInterrupt:
        if not left:
            raise
        print(file=sys.stderr)      # below the sign that the terminal wrote for the Ctrl-C
        raise ValueError("the command was ended before everything was deleted. The server goes on "
                         f"with what it was asked for: `jobos server deletions {args.job}` says "
                         f"where it stands. {_the_rest(left, args, by)}") from None
    except ValueError as error:
        if not left:
            raise
        raise ValueError(f"{error}. {_the_rest(left, args, by)}") from None
    terminal.say(_deleted(done, meetings, by) if done else "Nothing was deleted.")
    cli._refuse_unfinished(sum(answer["unfinished"] for answer in done), args.job, len(still))
    return 0


def _after_the_first(there: list[_There]) -> list[_There]:
    """What is left of these when the first of their stretches is deleted."""
    one, *others = there
    return [replace(one, stretches=one.stretches[1:]), *others] if one.stretches[1:] else others


def _the_rest(left: list[_There], args: argparse.Namespace, by: clock.Clock) -> str:
    """How the person deletes what is left: a line for each stretch, which can be typed as it
    stands. A computer is named by the pairings that brought the log of the stretch where its name
    is not one word, or not its alone (`text_cli._names`), and where `--client` named a pairing."""
    more = [f"--{name}" for name in ("keep-notes", "day-notes", "yes")
            if getattr(args, name.replace("-", "_"))]
    lines = ["The same command may not find the rest any more, because the log goes with the "
             "recordings. These delete it:"]
    for one in left:
        by_name = re.fullmatch(r"\w[\w.-]*", one.name) and args.client not in one.pairings
        for first, last in one.stretches:
            whose = [one.name] if by_name else dict.fromkeys(
                visit["client"] for visit in front.during(one.visits, first, last))
            lines += [" ".join(["  jobos server delete", args.job, "--from",
                                by.at(first).isoformat(), "--to", by.at(last).isoformat(),
                                "--client", client, *more]) for client in whose]
    return "\n".join(lines)


def _found(store: Store, args: argparse.Namespace, app: str | None, left: list[_There], first: int,
           last: int, by: clock.Clock) -> tuple[str, list[_There], list[str]]:
    """The whole name of the application that is meant, where it was in front, and the sentences
    that say of which times nothing is noted.

    The first time `app` is None, and nothing is `left`. After that the application is that of the
    first time, and never another one that has the name in its own. `left` is what the person was
    shown of it and what is not deleted yet. The log can have lost that: a recording of the sound
    takes the log of all its time with it, and a recording of the picture in that time can be one
    that is still to go. So each of these visits counts for as long as there is a recording of it,
    beside those that the log has."""
    names, computers = text_cli._names(store, args.job), []
    for client, pairings in text_search._computers(store, args.job,
                                                   text_cli._asked_for(store, args)):
        windows = store.front.between(pairings, first, last)
        computers.append((names[client.id], pairings, windows))
    computers.sort(key=lambda one: one[0])
    noted = [window for *_, windows in computers for window in windows]
    if not noted and app is None:
        raise ValueError(f"nothing is noted of the windows of {args.job} in that time, so nothing "
                         "can be found by the name of an application. Without --app a stretch is "
                         "deleted, whatever was in front")
    # Before anything is said of the name: where the log has not all of the time, an application
    # that it does not have can have been in front all the same.
    unnoted = [text_cli._without_a_log(name, without, by) for name, pairings, _ in computers
               if (without := text_search.unnoted(store, args.job, pairings, first, last))]
    if app is None:
        app = _meant(noted, args.app, args.job, unnoted)
    # The name can be written in two ways, and is one application all the same.
    ways, there = {window["name"] for window in front.named(noted, app)
                   if notes.compared(window["name"]) == notes.compared(app)}, []
    for name, pairings, windows in computers:
        visits = [turn for turn in front.turns(
                      {**window, "name": app} if window["name"] in ways else window
                      for window in windows) if turn["name"] == app]
        shown = [visit for one in left if one.pairings == pairings for visit in one.visits
                 if _held(store, args.job, pairings, *_seconds(visit))]
        visits = _as_visits([*visits, *shown])
        if visits:
            there.append(_There(name, pairings, visits,
                                _stretches(store, args.job, pairings, visits), []))
    return app, there, unnoted


def _seconds(visit: dict) -> tuple[int, int]:
    """The whole seconds that hold a visit: the first, and the one after the last."""
    return math.floor(visit["start"]), math.ceil(visit["until"])


def _as_visits(visits: list[dict]) -> list[dict]:
    """These visits to one application in the order of time, with those that overlap made one."""
    found: list[dict] = []
    for visit in sorted(visits, key=lambda one: one["start"]):
        if found and visit["start"] <= found[-1]["until"]:
            found[-1] = {**found[-1], "until": max(found[-1]["until"], visit["until"])}
        else:
            found.append(visit)
    return found


def _meant(windows: list[dict], asked: str, job: str, unnoted: list[str]) -> str:
    """The whole name of the one application that is meant by a name or a part of one: the one that
    is called so, whatever the case, or else the only one that has it in its name. Where none has,
    the refusal has the sentences `unnoted`."""
    called = {notes.compared(window["name"]): window["name"]
              for window in front.named(windows, asked)}
    whole = called.get(notes.compared(asked.strip()))
    if whole is not None:
        return whole
    part = tasks_cli._line(asked)
    if not called:
        raise ValueError(". ".join([
            f'no application with "{part}" in its name was in front of a recorded computer of '
            f"{job}, as far as that is noted", *(said.rstrip(".") for said in unnoted)]))
    if len(called) > 1:
        raise ValueError(f'more than one application has "{part}" in its name: '
                         f"{', '.join(tasks_cli._line(called[name]) for name in sorted(called))}. "
                         "Give the whole name of one")
    return next(iter(called.values()))


def _stretches(store: Store, job: str, pairings: list[str],
               visits: list[dict]) -> list[tuple[int, int]]:
    """The stretches to delete for these visits on one computer, of which no two overlap. Those in
    one recording or in neighboring ones are one stretch, so that a day is not as many deletions as
    somebody went back to an application. That is so only where the one stretch takes no recording
    that neither visit takes.

    The recordings of the whole time are read once: a year has more than a hundred thousand, and
    the application can have been in front in each of them."""
    ends = [_seconds(visit) for visit in visits]
    rows = [*_held(store, job, pairings, ends[0][0], ends[-1][1]).values()]
    starts = [row["start"] for row in rows]

    def held(first: int, last: int) -> set[int]:
        """The places in `rows` of the recordings that go with a stretch."""
        earliest = bisect.bisect_left(starts, first - ring.PERIOD - ring.LATE_SECONDS)
        return {at for at in range(earliest, bisect.bisect_left(starts, last))
                if ring.may_hold(starts[at], rows[at]["ended"], first, last)}

    found: list[tuple[int, int]] = []
    before: set[int] = set()
    for first, last in ends:
        its = held(first, last)
        # One that neither takes lies between the two.
        if found and (first // ring.PERIOD - (found[-1][1] - 1) // ring.PERIOD <= 1
                      and held(found[-1][1], first) <= before | its):
            found[-1] = found[-1][0], last
        else:
            found.append((first, last))
        before = its
    return found


def _held(store: Store, job: str, pairings: list[str], first: int,
          last: int) -> dict[tuple[str, str], dict]:
    """The recordings of one computer that go with a stretch, each by its pairing and its name."""
    return {(row["client"], row["name"]): row for row in store.segments(
                job, first - ring.PERIOD - ring.LATE_SECONDS, last)
            if row["client"] in pairings
            and ring.may_hold(row["start"], row["ended"], first, last)}


def _recordings(store: Store, job: str, one: _There) -> list[dict]:
    """The recordings that go with the stretches of one computer (`_There.recordings`)."""
    found: dict[tuple[str, str], dict] = {}
    for first, last in one.stretches:
        found |= _held(store, job, one.pairings, first, last)
    return sorted(found.values(), key=lambda row: row["start"])


def _times(one: _There, by: clock.Clock) -> list[tuple[str, str]]:
    """From when to when recordings of one computer go, as rows of a table: up to `TIMES`, and then
    how many more there are. Two recordings are of one time where no more than `ring.LATE_SECONDS`
    lie between them, and one whose end is not known counts to the end of its period."""
    found: list[list[int]] = []
    for row in one.recordings:
        end = ring.period_end(row["start"]) if row["ended"] is None else row["ended"]
        if found and row["start"] - found[-1][1] <= ring.LATE_SECONDS:
            found[-1][1] = max(found[-1][1], end)
        else:
            found.append([row["start"], end])
    more = [(one.name, f"and {len(found) - TIMES} more")] if len(found) > TIMES else []
    return [*((one.name, by.span(*span, sure=True)) for span in found[:TIMES]), *more]


def _as_one(answers: list[dict]) -> dict:
    """What the server says of each stretch, as what it would say of all of them. Of a meeting that
    loses the words of more than one of them no answer knows what becomes. A reply can rest on
    several of them, and on the record of a day that is in the plan of each: it counts once. What is
    certain of a record for one of them is not in doubt because of another."""
    removed = [answer["removed"] for answer in answers if answer["removed"] is not None]
    found: dict[str, dict] = {kind: {} for kind in ("clients", "meetings", "notes", "day_notes",
                                                    "statements", "downloads", "preparations")}
    writing = {}
    # A server that still runs an older JobOS does not count the recordings with words, and does not
    # say which replies it has counted.
    read = [answer["plan"].get("with_words") for answer in answers]
    replies = {tuple(one) for answer in answers
               for one in answer["plan"]["replies"].get("each", ())}
    for answer in answers:
        for one in answer.get("being_written", []):
            writing[one["from"], one["to"]] = one
        for kind, known in found.items():
            for one in answer["plan"].get(kind, []):
                which = one["number" if kind == "downloads" else "id"]
                if kind == "meetings" and which in known:
                    one = {**one, "becomes": "either"}
                if which not in known or not (one.get("near") or one.get("unsure")):
                    known[which] = one
    return {"removed": {"from": min(one["from"] for one in removed),
                        "to": max(one["to"] for one in removed)} if removed else None,
            **{key: sum(answer.get(key, 0) for answer in answers)
               for key in ("recordings", "bytes", "notes", "statements", "downloads",
                           "unfinished")},
            "replies": len(replies) or sum(answer["replies"] for answer in answers),
            "being_written": [*writing.values()],
            "plan": {**{kind: list(known.values()) for kind, known in found.items()},
                     "copies": answers[0]["plan"]["copies"],
                     "windows": sum(answer["plan"].get("windows", 0) for answer in answers),
                     "calendars": sorted({week for answer in answers
                                          for week in answer["plan"].get("calendars", ())}),
                     "with_words": None if None in read else sum(read),
                     "so_far": sorted({meeting for answer in answers
                                       for meeting in answer["plan"].get("so_far", ())}),
                     "promises": sorted({line for answer in answers
                                         for line in answer["plan"].get("promises", ())}),
                     "read": _read([answer["plan"]["read"] for answer in answers]),
                     "replies": _replied([answer["plan"]["replies"] for answer in answers]),
                     "work": _worked([answer["plan"]["work"] for answer in answers])}}


def _read(plans: list[dict]) -> dict:
    """What agents have read of these stretches, as the plan of one stretch has it."""
    return {"reads": sum(plan.get("reads", 0) for plan in plans),
            "searches": max(plan.get("searches", 0) for plan in plans),
            "agents": sorted({name for plan in plans for name in plan.get("agents", ())})}


def _replied(plans: list[dict]) -> dict:
    """What the replies lose with these stretches. What names nothing that it rests on is the same
    in the plan of each."""
    return {**{key: sorted({task for plan in plans for task in plan[key]})
               for key in ("of", "tasks")},
            **{key: max(plan[key] for plan in plans) for key in ("unnamed", "unnamed_tasks")}}


def _worked(plans: list[dict]) -> dict:
    """What the pieces of work lose with these stretches. A piece goes when no minute of it is
    left."""
    pieces: dict[int, dict] = {}
    for one in (piece for plan in plans for piece in plan["pieces"]):
        known = pieces.setdefault(one["id"], {**one, "days": []})
        days = dict(known["days"])
        for day, minutes in one["days"]:
            days[day] = days.get(day, 0) + minutes
        spent = sum(minutes for _, minutes in one["days"])
        known["left"] = one["left"] if not known["days"] else max(0, known["left"] - spent)
        known["days"] = sorted(days.items())
        known["rested"] = known["rested"] or one["rested"]
        known["goes"] = not known["left"]
    return {"pieces": [*pieces.values()], "minutes": sum(plan["minutes"] for plan in plans),
            "sentences": sorted({tuple(one) for plan in plans for one in plan["sentences"]})}


def _planned(app: str, whole: dict, there: list[_There], unnoted: list[str],
             args: argparse.Namespace, by: clock.Clock) -> list[str]:
    """What the person is shown before anything of the application is deleted, line by line, as for
    a stretch (`cli._planned`)."""
    cli, app, lines = text_cli._cli(), tasks_cli._line(app) or front.NAMELESS, []
    for one in there:
        seconds = sum(visit["until"] - visit["start"] for visit in one.visits)
        times = len(one.visits)
        when = by.span(one.visits[0]["start"], one.visits[-1]["until"], sure=True)
        lines.append(f"{app} was in front of {one.name} for {front.duration(seconds)}, "
                     f"{'once' if times == 1 else f'{times} times'}, from {when}.")
    beside = (f"Only the window in front is noted. What was recorded of {app} beside another "
              "window stays")
    rows = [row for one in there for row in one.recordings]
    if rows:
        lines += ["Whole recordings of five minutes are deleted, with all else that they show: "
                  f"{cli._with_words(len(rows), deletion._bytes(rows), whole['plan'])}.",
                  "These are the times of the recordings that go:",
                  *cli._columns([line for one in there for line in _times(one, by)])]
        if any(row["ended"] is None for row in rows):
            lines.append("A recording without a known end counts to the end of its five minutes.")
        lines.append(f"{beside}, unless it lies in one of these recordings.")
    else:
        lines += ["The server has no recording of that time.", f"{beside}."]
    return [*lines, *unnoted, *cli._with_them(whole, args, by)]


def _deleted(answers: list[dict], meetings: set[str], by: clock.Clock) -> str:
    """What was deleted by these answers, with the number of the `meetings` that lost words. One can
    lose them in several of the stretches, so the numbers of the answers have no sum."""
    return text_cli._cli()._deleted({**_as_one(answers), "meetings": len(meetings)}, by,
                                    len(answers))
