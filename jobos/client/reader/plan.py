"""Which chats one pass of the reader opens.

The chat list shows no preview and no time, so a pass cannot tell from the list which chats
hold something new. It opens a few chats, chosen by what the list does show and by how long
ago each was read, and over some passes every chat gets its turn.

How long ago a chat was read is an age that the server gives: the seconds from the start of
the pass that last read the chat to the moment of the server's answer, by the server's
clock. No clock of this computer takes part, so two computers of one job whose clocks differ
plan alike. The times below are ten seconds short of whole minutes, because a reader that
runs once a minute does not begin each pass on the second.

A read that failed counts as a read in all of this. The server gives the age, and what the
list showed of the chat, as of the last pass that read the chat or failed to read it, so a
chat that cannot be read takes its turn and no read beyond it.
"""

from __future__ import annotations

OWN_FOLDER = "custom-folder"
"""The section of a chat that sits in a folder the person made. Such a folder is ordered by
the person and not by what happened last, so a place in it says nothing about news."""

UNREAD_AGAIN = 290
"""Seconds after which a chat that stays unread is read again: at every fifth pass of a
reader that runs once a minute. A chat the person leaves unread would otherwise take a read
at every pass."""

FIRST_EVERY = 50
"""Seconds after which the first chat of the list is read again: at every pass. A new
message in the chat that is first already moves nothing."""

NEXT_EVERY = 170
"""Seconds after which the second and the third chat of the list are read again: at every
third pass."""

ROTATION_AFTER = 50
"""Seconds after which the rotation takes a chat again, so that it takes none that the last
pass read."""


def plan(listed: list, known: dict, force: list, limits: dict) -> list:
    """The chats this pass opens, in the order it opens them, each with its reason.

    `listed` is the chat list as the page shows it, a row for each chat with `id`,
    `section`, `index` and `unread`. `known` is what the server holds of each conversation:
    `index`, `section` and `unread` as the list showed them when the conversation was last
    read, or first seen where it was never read; `age`, the seconds since the pass that last
    read it began, or None where it was never read; and `last`, the id of its newest message
    or "". `force` names the conversations of waiting tasks, and `limits` gives the most
    `reads` of a pass and how many of them the `rotation` may take.

    A pick is `{"id", "reason", "last"}`. A chat is of the first of three kinds that takes
    it:

    - what the list shows as changed, in the list's order: `new`, a chat the server does not
      hold; `unread`, a chat that turned unread, or stays unread and was read more than
      `UNREAD_AGAIN` seconds ago; `moved`, a chat that stands higher in its section than
      when it was read; and then `top`, the first three chats outside the person's own
      folders, the first of them when read more than `FIRST_EVERY` seconds ago and the
      other two when more than `NEXT_EVERY`;
    - `task`, the chats of waiting tasks, in the order of `force`;
    - `rotation`, every other chat that was read more than `ROTATION_AFTER` seconds ago,
      those never read first and then the one read longest ago.

    What changed is served first, but one read is kept for a waiting task's chat and one
    for the rotation however much has changed: a list that keeps changing would otherwise
    leave the chats of waiting tasks and the quiet chats unread. Where the rotation may
    take no chat, no read is kept for it. The picks begin with the
    first of each kind and go on with the rest of each, because a pass that runs out of
    time leaves chats out from the end.

    The answer never holds more picks than `reads`, and never a chat twice.
    """
    most, turns = int(limits["reads"]), max(0, int(limits["rotation"]))
    taken: set[str] = set()

    def held(cid: str) -> dict:
        return known.get(cid) or {}

    def older(cid: str, seconds: int) -> bool:
        age = held(cid).get("age")
        return age is None or age > seconds

    def take(kind: list, cid: str, reason: str) -> None:
        if cid not in taken:
            taken.add(cid)
            kind.append({"id": cid, "reason": reason, "last": held(cid).get("last") or ""})

    rows = [row for row in listed if row.get("id")]
    shown = {row["id"] for row in rows}

    news: list[dict] = []
    # A list seen for the first time would be new from top to bottom.
    first_sight = not known
    for row in rows:
        cid, was = row["id"], held(row["id"])
        if not was:
            if not first_sight:
                take(news, cid, "new")
        elif row.get("unread") and (not was.get("unread") or older(cid, UNREAD_AGAIN)):
            take(news, cid, "unread")
        elif (was.get("index") is not None and row.get("section") != OWN_FOLDER
              and row["index"] < was["index"] and was.get("section") == row.get("section")):
            take(news, cid, "moved")
    ordered_by_news = [row for row in rows if row.get("section") != OWN_FOLDER]
    for rank, row in enumerate(ordered_by_news[:3]):
        if older(row["id"], FIRST_EVERY if rank == 0 else NEXT_EVERY):
            take(news, row["id"], "top")

    tasks: list[dict] = []
    for cid in force or []:
        if cid in shown:
            take(tasks, cid, "task")

    def waited(row: dict) -> tuple:
        # Never read sorts before every age and a greater age before a smaller one. The
        # sort keeps the list's order among equals.
        age = held(row["id"]).get("age")
        return (0, 0) if age is None else (1, -age)

    turn: list[dict] = []
    for row in sorted(rows, key=waited):
        if older(row["id"], ROTATION_AFTER):
            take(turn, row["id"], "rotation")

    keep_task = 1 if tasks else 0
    keep_turn = 1 if turn and turns else 0
    n_news = min(len(news), max(0, most - keep_task - keep_turn))
    n_tasks = min(len(tasks), max(0, most - n_news - keep_turn))
    n_turn = min(len(turn), turns, max(0, most - n_news - n_tasks))
    news, tasks, turn = news[:n_news], tasks[:n_tasks], turn[:n_turn]
    return news[:1] + turn[:1] + tasks[:1] + news[1:] + tasks[1:] + turn[1:]
