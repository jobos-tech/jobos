"""Which chats one pass of the reader opens.

The chat list shows no preview and no time, so a pass cannot tell from the list which chats
hold something new. It opens a few chats, chosen by what the list does show and by how long
ago each was read, and over some passes every chat gets its turn.
"""

from __future__ import annotations

OWN_FOLDER = "custom-folder"
"""The section of a chat that sits in a folder the person made. Such a folder is ordered by
the person and not by what happened last, so a place in it says nothing about news."""

UNREAD_AGAIN = 300
"""Seconds after which a chat that stays unread is read again. A chat the person leaves
unread would otherwise take a read at every pass."""

FIRST_EVERY = 50
"""Seconds after which the first chat of the list is read again: at every pass of a reader
that runs once a minute. A new message in the chat that is first already moves nothing."""

NEXT_EVERY = 180
"""Seconds after which the second and the third chat of the list are read again."""

ROTATION_AFTER = 60
"""Seconds a chat must have gone unread by the reader before the rotation takes it."""


def plan(listed: list, known: dict, force: list, now: float, limits: dict) -> list:
    """The chats this pass opens, the most important first, each with its reason.

    `listed` is the chat list as the page shows it, a row for each chat with `id`,
    `section`, `index` and `unread`. `known` is what the server holds of each conversation:
    `index`, `section`, `unread`, `read` (when it was last read, in seconds) and `last` (the
    id of its newest message, or ""). `force` names the conversations of waiting tasks, and
    `limits` gives the most `reads` of a pass and how many of them the `rotation` may take.

    A pick is `{"id", "reason", "last"}`. The reasons, in the order they are served: `task`,
    a waiting task's chat, at every pass; `new`, `unread` and `moved`, by the list; `top`,
    the first chats of the list; `rotation`, the chats read longest ago. The rotation gets
    the reads the other reasons leave free, and one read even when they leave none, so that
    busy chats cannot keep the quiet ones from ever being read.
    """
    most, turns = int(limits["reads"]), int(limits["rotation"])
    picks: list[dict] = []
    seen: set[str] = set()

    def held(cid: str) -> dict:
        return known.get(cid) or {}

    def read_at(cid: str) -> float:
        return held(cid).get("read") or 0

    def add(cid: str, reason: str) -> None:
        if cid and cid not in seen:
            seen.add(cid)
            picks.append({"id": cid, "reason": reason, "last": held(cid).get("last") or ""})

    rows = [row for row in listed if row.get("id")]
    shown = {row["id"] for row in rows}
    for cid in force or []:
        if cid in shown:
            add(cid, "task")

    # A list seen for the first time would be new from top to bottom.
    first_sight = not known
    for row in rows:
        cid, was = row["id"], held(row["id"])
        if not was:
            if not first_sight:
                add(cid, "new")
        elif row.get("unread") and (not was.get("unread") or now - read_at(cid) > UNREAD_AGAIN):
            add(cid, "unread")
        elif (was.get("index") is not None and row.get("section") != OWN_FOLDER
              and row["index"] < was["index"] and was.get("section") == row.get("section")):
            add(cid, "moved")

    ordered_by_news = [row for row in rows if row.get("section") != OWN_FOLDER]
    for rank, row in enumerate(ordered_by_news[:3]):
        age = now - read_at(row["id"])
        if age > (FIRST_EVERY if rank == 0 else NEXT_EVERY):
            add(row["id"], "top")

    # Never read sorts before every time of reading, and the sort keeps the list's order.
    waiting = [row["id"] for row in sorted(rows, key=lambda row: read_at(row["id"]))
               if row["id"] not in seen and now - read_at(row["id"]) > ROTATION_AFTER]
    if waiting:
        count = max(1, min(turns, most - len(picks)))
        picks = picks[:max(0, most - count)]
        picks += [{"id": cid, "reason": "rotation", "last": held(cid).get("last") or ""}
                  for cid in waiting[:count]]
    return picks[:most]
