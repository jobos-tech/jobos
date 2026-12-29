"""Reading Teams chats on the web, in a tab the person does not see.

A pass of the reader looks at the chat list (`look`), then opens a few chats and reads what
is new in each (`read`). Both go through the reader's browser, an object that evaluates a
script in the tab, makes the hidden tab draw a frame, clicks an element and presses a key.
The scripts are in `teams_scripts`; which chats a pass opens is decided in `plan`.

Four things shape the steps taken here.

A read leaves no trace the person can see. Reading a chat in a hidden tab leaves its new
messages unread. It can take away a mark the person set with the application's own "Mark as
unread", though. So the click that opens a chat says whether the chat's row was drawn
unread at that instant, the row is looked at again after the read, and a mark that the read
took is given back through the menu the person uses: a right click on the chat, then the
one item with that label. No other item is ever clicked, and a menu without it is closed
with Escape. The menu has to be that chat's: no menu may be open before the right click,
and the chat's row must stand where it stood when the item is found, because a list that
moved under the pointer has opened another chat's menu.

In a tab the person does see, opening a chat marks it read, and a click or a key goes into
whatever the person is doing there. The person can come to the reader's tab at any moment,
so every step that acts asks first whether the page is hidden: the scripts that click and
scroll ask for themselves, and before each click and each key of the browser the page is
asked. From the first answer that it is not, the pass opens no further chat.

A hidden tab draws nothing by itself, and the application finishes showing a chat it has
switched to only when a frame is drawn. So a frame is asked for after each click and each
scroll.

A message is a row whose id has 13 digits and begins with no zero, which is the time the
service received it in milliseconds. A message that is still being sent shows a longer
number. Taken for the newest message of its chat, that number would hide every later
message, so no such id is ever read or read after.

Nothing here types, sends, reacts or changes a setting.
"""

from __future__ import annotations

import re
import time
from urllib.parse import quote, urlsplit

from jobos.client.reader import teams_scripts as scripts
from jobos.client.reader.plan import plan as choose

ADDRESS = "https://teams.cloud.microsoft/"
"""The address that is loaded into the reader's tab."""

HOSTS = ("teams.cloud.microsoft", "teams.microsoft.com")
"""The hosts of the application. They are those of its commercial service; its other clouds
have hosts of their own and are not read."""

SIGN_IN = "login."
"""How the name of a host begins at which the application has the person sign in."""

APPLICATION, SIGN_IN_PAGE, ELSEWHERE = "application", "sign-in", "elsewhere"
"""What an address leads to, as `place` answers it."""

OPEN_SECONDS = 9.0
"""How long a chat may take to open after the click on it."""

OPEN_AGAIN = 3.0
"""Seconds after which a chat that has not opened yet gets one more frame."""

OPEN_EVERY = 0.35
"""Seconds between two looks at a chat that is opening or loading."""

SETTLE = 0.25
"""Seconds the pane is given after the scroll to its end, before its messages are read."""

RETRY = 0.5
"""Seconds before messages that could not be read are tried once more."""

UP_STEPS = 8
"""How many steps up a read takes at most to reach back to what is known already."""

UP_SETTLE = 0.5
"""Seconds the pane is given after a step up."""

UP_SECONDS = 4.0
"""How long older messages may take to load after a step up."""

CONTEXT = 15
"""How many of the newest older messages the first read of a chat gives with the new ones,
so that whoever works on a new message sees what came before it."""

OVERLAP = 20
"""How many of the newest messages that the server holds already a later read gives again,
as far as they stand at the end of the chat. Nothing in the list or the pane says that a
message was edited, so giving it again is how an edit is seen, and how a message that was
read before the page had drawn its words gets them."""

READ_MOST = 500
"""How many messages a read holds at most. The server takes no more in one read."""

MENU_CLICKS = 2
"""Right clicks made for a chat's menu. Soon after the application has loaded, a right click
can open no menu, and a second one does."""

MENU_LOOKS = 5
"""Looks for the menu's item after one right click."""

MENU_EVERY = 0.4
"""Seconds between two of those looks."""

MARK_LATE = 0.5
"""Seconds before a row that is still drawn unread after its read is looked at again: the
list can draw a mark that the read took a moment late."""

MARK_LOOKS = 10
"""Looks at a row after the menu's item was clicked, until it is drawn unread."""

MARK_EVERY = 0.5
"""Seconds between two of those looks."""

LIST_ROWS = 200
"""How many chats of the list a pass plans on and delivers: the first ones. The server takes
no longer list, and a chat that stands lower is one of the least recent."""

SAFE_ID = re.compile(r"[A-Za-z0-9:@._-]+")
"""The conversation ids that are put into a selector. An id comes from the page, and one
with a quote or a bracket in it would make the selector, and so the click, mean something
else."""

MESSAGE_ID = re.compile(scripts.MESSAGE_ID)

MARKED = ("mentions", "gone")
"""What the page says of some messages and not of others. A message has such a key only where
the page says it, so that a page without the mark gives the message as if nobody had looked."""

KINDS = {
    "two": re.compile(r"19:[A-Za-z0-9:.-]+_[A-Za-z0-9:.-]+@unq\.gbl\.spaces"),
    "group": re.compile(r"19:[0-9A-Fa-f]{32}@thread\.v2"),
    "meeting": re.compile(r"19:meeting_[A-Za-z0-9_-]+@thread\.v2"),
}
"""The form that a conversation's id has in each kind of chat: a chat of two people, whose id
names both, a group, and the chat of a meeting. The forms are those the service is known to
give, and were not compared with the page of a real account."""

CHAT_LINK = "https://teams.microsoft.com/l/chat/%s/0"
"""The address that opens a chat, with the conversation's id in the place of `%s`. It was not
tried with a real account either."""


def place(address: str) -> str:
    """Whether `address` leads to the application, to its sign-in, or elsewhere. The name of
    the host decides, and nothing else of the address does: a sign-in carries the
    application's address in its own."""
    try:
        host = urlsplit(address).hostname or ""
    except ValueError:
        return ELSEWHERE
    if host in HOSTS:
        return APPLICATION
    return SIGN_IN_PAGE if host.startswith(SIGN_IN) else ELSEWHERE


def about(cid: str) -> dict:
    """What the id of a conversation says of its chat, as a delivery holds it: `kind`, which is
    `two`, `group` or `meeting`, and `link`, the address that opens the chat.

    Both are empty where the id has none of the forms in `KINDS`, and the server then goes by
    the chat's title and by the words of a message. An ending alone decides nothing:
    `@thread.v2` ends the ids of groups, of meetings and of others, and a chat of two people
    that was taken for a group would have the messages set aside that do not name the person.
    """
    for kind, form in KINDS.items():
        if form.fullmatch(cid):
            return {"kind": kind, "link": CHAT_LINK % quote(cid)}
    return {"kind": "", "link": ""}


class _Failed(Exception):
    """A chat could not be read. The one argument is the word for why."""


class _Shown(Exception):
    """The page does not say that it is hidden, and the chat at hand was not read yet."""


class _Watch:
    """Whether the page was found shown at some step of a pass."""
    shown = False


def look(browser, tab) -> dict:
    """The chat list as the page shows it now.

    The answer has `rows`, one for each chat with `id`, `title`, `section`, `index` and
    `unread`, and what tells a page of the application from any other page: `visibility`,
    `title` and `host`. Only the chats the application has put on the page are listed: a
    list so long that the application leaves part of it out until one scrolls is read as
    far as it is there.

    A frame is asked for first, because a hidden tab shows what has changed only then. A
    frame that does not come in time is not waited for: the list says what is there.
    """
    _frame(browser, tab)
    return browser.evaluate(tab, scripts.LIST)


def read(browser, tab, listed: list, plan: dict, since: int, clock=time) -> dict:
    """Open the chats this pass is to read, and give what is new in each.

    `listed` is the `rows` of `look`, of which the first `LIST_ROWS` that have an id are
    planned on and given back as `list`. `plan` is what the server answered for this pass:
    `known`, what it holds of each conversation; `force`, the conversations of waiting
    tasks; and `limits`, whose `seconds` are the time the reads of a pass may take. `since`,
    in milliseconds, is the moment from which on a message is work. `clock` is the `time`
    module, or anything else with its `monotonic` and `sleep`.

    The answer has `list` and `reads` as a delivery to the server holds them. A chat of the
    list has what `look` gave of it, and its `kind` and `link` (`about`). A read is

    - `{"id", "ok": True, "kind", "link", "title", "complete", "mark", "messages"}`. `kind`
      and `link` are those of the list. `complete` is false when the read stopped before it
      reached back to the newest message the server holds (at a first read: to `since`)
      without having reached the top of the chat, so that messages in between may be
      missing. `mark` is `restored` when the read took the
      person's unread mark and gave it back, `lost` when it could not make sure that the
      mark stands, and empty otherwise. A message has `id`, `author`, `sent` (the id as a
      number), `text`, `quote`, `files`, `images` and `context`, which is true for a
      message that is not newer than `since`. One that mentions somebody has `mentions` as
      well, the names as the page shows them, and one that was deleted has `gone`, which is
      true, with an empty `author` and `text`. The first read of a chat gives every message
      after `since` and the newest older ones, at most `CONTEXT` of them. A later read
      gives every message newer than the newest one the server holds, and with them the
      newest ones it holds already, at most `OVERLAP` and as far as they stand at the end
      of the chat when the read begins; the server knows which they are. A read holds at
      most `READ_MOST` messages: where it gathered more it keeps the newest, and
      `complete` is false.
    - `{"id", "ok": False, "error"}` for a chat that could not be read. The word is
      `absent`, `not_open`, `wrong_chat` or `no_pane`; `panes` where the page shows more
      than one message pane; `unsure` for a chat whose title in the list stands in a
      button, a link or another control, so that no click on it is safe; or the code of
      the browser's fault. It has a `mark` as well where the mark was restored or lost all
      the same.
    - `{"id", "skipped": True}` for a chat whose turn came after the time was used up. It
      was not opened, and that is no failure.

    `shown` is true when the page did not say that it is hidden at some step that would
    have acted in it. No chat is opened from then on, and the chats that were not reached
    are left out of `reads`. So is the chat at hand where its messages were not read yet.
    Where they were, its read is given as far as it came, and its `mark` is `lost` where a
    mark was to be given back and could not.

    A fault of the browser fails the read it happens in and not the pass: what was read
    before it is kept, and the next chat is tried.
    """
    rows = [row for row in listed if row.get("id")][:LIST_ROWS]
    limits = plan["limits"]
    picks = choose(rows, plan.get("known") or {}, plan.get("force") or [], limits)
    unread = {row["id"] for row in rows if row.get("unread")}
    started = clock.monotonic()
    reads: list[dict] = []
    watch = _Watch()
    for pick in picks:
        if clock.monotonic() - started > float(limits["seconds"]):
            reads.append({"id": pick["id"], "skipped": True})
            continue
        try:
            reads.append(_chat(browser, tab, pick, pick["id"] in unread, since, clock, watch))
        except _Shown:
            watch.shown = True
        if watch.shown:
            break
    given = [{**{key: row.get(key) for key in ("id", "title", "section", "index", "unread")},
              **about(row["id"])} for row in rows]
    return {"list": given, "reads": reads, "shown": watch.shown}


def _chat(browser, tab, pick: dict, listed_unread: bool, since: int, clock, watch) -> dict:
    """One chat's read, with the care for a mark the read may take. `listed_unread` says
    that the list of this pass drew the chat unread. `watch` is told when a step finds the
    page shown."""
    cid = pick["id"]
    try:
        opened = browser.evaluate(tab, scripts.OPEN, cid)
    except Exception as error:
        # A step that ran out of time can have run in the page all the same, so the click
        # may be made. What it saw is lost, and the list is all there is to go by.
        code = _code(error)
        mark = _keep_mark(browser, tab, cid, clock, watch) if listed_unread else ""
        return _failed(cid, code, mark)
    answer = opened["answer"]
    if answer == "shown":
        raise _Shown()
    if answer in ("absent", "unsure"):
        # Nothing was clicked: the list has no such chat, or the chat's title stands in a
        # control of its row.
        return _failed(cid, answer)
    # After a click the pane has to change to this chat. Where the chat was open already
    # nothing changes, and the newest message in the pane stays what it was.
    before = opened["newest"] if answer == "clicked" else ""
    try:
        found = _messages(browser, tab, cid, pick.get("last") or "", since, clock, before,
                          watch)
        failed = ""
    except _Failed as failure:
        failed = str(failure)
    except Exception as error:
        failed = _code(error)
    # The click is made by now, whatever came of the read. Where it saw the row drawn
    # unread, the read may have taken a mark, so the mark is looked after. A mark that the
    # person set after the list was looked at is seen that way as well.
    mark = _keep_mark(browser, tab, cid, clock, watch) if opened["unread"] else ""
    if failed:
        return _failed(cid, failed, mark)
    return {"id": cid, "ok": True, **about(cid), "title": found["title"],
            "complete": found["complete"], "mark": mark, "messages": found["messages"]}


def _failed(cid: str, error: str, mark: str = "") -> dict:
    """A read that failed, with its mark where one was restored or lost all the same."""
    return {"id": cid, "ok": False, "error": error, **({"mark": mark} if mark else {})}


def _messages(browser, tab, cid: str, last: str, since: int, clock, before: str,
              watch) -> dict:
    """What is new in the chat that was just clicked: its title, its messages, and whether
    the read reached back to what is known. `before` is the id of the newest message that
    the pane held before the click, or "" where nothing has to change."""
    browser.frame(tab)
    why_not = _wait_open(browser, tab, cid, clock, OPEN_SECONDS, before)
    if why_not:
        raise _Failed(why_not)
    if browser.evaluate(tab, scripts.BOTTOM) == "shown":
        raise _Shown()
    browser.frame(tab)
    clock.sleep(SETTLE)

    floor = last if MESSAGE_ID.fullmatch(last) else ""
    # What the server holds already is asked for again here, where the chat ends, and not
    # after a step up: the newest messages are the ones that are still edited.
    asked = {"id": cid, "after": floor, "overlap": OVERLAP if floor else 0}
    further = {"id": cid, "after": floor, "overlap": 0}
    seen = browser.evaluate(tab, scripts.MESSAGES, asked)
    if seen.get("error"):
        browser.frame(tab)
        clock.sleep(RETRY)
        seen = browser.evaluate(tab, scripts.MESSAGES, asked)
        if seen.get("error"):
            raise _Failed(seen["error"])
    rows = {row["id"]: row for row in seen["rows"]}

    # While the oldest message on the page is newer than what is known, the messages in
    # between are above the page. The application loads them as the pane is scrolled up,
    # and drops the newest meanwhile, so the rows of every step are put together.
    reach = int(floor or since or 0)
    oldest = seen["oldest"]
    top = False
    for _ in range(UP_STEPS):
        if not oldest or int(oldest) <= reach:
            break
        moved = browser.evaluate(tab, scripts.UP)
        if moved == "shown":
            # The read is given as far as it came, with its gap open.
            watch.shown = True
            break
        browser.frame(tab)
        clock.sleep(UP_SETTLE)
        settled = not _wait_open(browser, tab, cid, clock, UP_SECONDS)
        more = browser.evaluate(tab, scripts.MESSAGES, further)
        if more.get("error"):
            break
        fresh = [row for row in more["rows"] if row["id"] not in rows]
        rows.update((row["id"], row) for row in fresh)
        if more["oldest"] and int(more["oldest"]) < int(oldest):
            oldest = more["oldest"]
        if not fresh:
            # Nothing more has come. Where the pane stood at its top before this step and
            # shows no busy mark now, that is the top of the chat, and nothing is missing.
            top = moved == "top" and settled
            break
    complete = top or not oldest or int(oldest) <= reach

    ordered = sorted(rows.values(), key=lambda row: int(row["id"]))
    start = int(since or 0)
    if not floor:
        older = [row for row in ordered if int(row["id"]) <= start]
        ordered = older[-CONTEXT:] + [row for row in ordered if int(row["id"]) > start]
    if len(ordered) > READ_MOST:
        ordered, complete = ordered[-READ_MOST:], False
    messages = [{"id": row["id"], "author": row["author"], "sent": int(row["id"]),
                 "text": row["text"], "quote": row["quote"], "files": row["files"],
                 "images": row["images"], "context": int(row["id"]) <= start,
                 **{key: row[key] for key in MARKED if key in row}}
                for row in ordered]
    return {"title": seen["title"], "complete": complete, "messages": messages}


def _wait_open(browser, tab, cid: str, clock, seconds: float, before: str = "") -> str:
    """Wait until the chat is open and shows no busy mark. The answer is empty once it is.
    When `seconds` passed first, it is the word for why not: `panes` where the page held
    more than one message pane at the last look, and `not_open` otherwise. A chat that is
    not there after `OPEN_AGAIN` seconds gets one more frame.

    The header takes a conversation's id before the pane has changed to its messages, and
    a read made in between would give the last chat's messages as this chat's. So with
    `before`, the id of the newest message that the pane held before the click, the chat
    is open only once the pane's newest message is another one.
    """
    started = clock.monotonic()
    again = False
    why_not = "not_open"
    while clock.monotonic() - started < seconds:
        state = browser.evaluate(tab, scripts.STATE, cid)
        if (state["open"] and state["pane"] and state["busy"] == 0
                and (not before or state["newest"] != before)):
            return ""
        why_not = "panes" if state["panes"] > 1 else "not_open"
        if not again and clock.monotonic() - started > OPEN_AGAIN:
            browser.frame(tab)
            again = True
        clock.sleep(OPEN_EVERY)
    return why_not


def _keep_mark(browser, tab, cid: str, clock, watch) -> str:
    """After the click on a chat whose row was drawn unread: its mark, given back where
    the read took it.

    The answer is empty when there is nothing to give back: the chat is still drawn unread,
    as it is with new messages. Else it is `restored` or `lost`. A mark that cannot be
    given back is said, and never fails the read.
    """
    try:
        after = browser.evaluate(tab, scripts.ROW, cid)
        if after and after["unread"]:
            _frame(browser, tab)
            clock.sleep(MARK_LATE)
            after = browser.evaluate(tab, scripts.ROW, cid)
        if after is None:
            return "lost"
        if after["unread"]:
            return ""
        return "restored" if _mark_unread(browser, tab, cid, clock, watch) else "lost"
    except Exception as error:
        _code(error)
        return "lost"


def _mark_unread(browser, tab, cid: str, clock, watch) -> bool:
    """Mark a chat unread through the application's own menu, as the person does. True when
    the chat is drawn unread afterward and no menu is left open.

    Neither click is made in a page that does not say that it is hidden, and a menu that
    is open then stays open: the person is in the tab, and Escape would be their key.

    The right click is made only where no menu is open, so that the menu found afterward
    is the one this click opened; a menu that was open before is left as it is. The item
    is clicked only where the row stands where it stood before the right click.
    """
    if not SAFE_ID.fullmatch(cid):
        return False
    try:
        found, place = "none", None
        for _ in range(MENU_CLICKS):
            row = browser.evaluate(tab, scripts.ROW, cid)
            if not row or row["menu"]:
                return False
            place = browser.evaluate(tab, scripts.PLACE, cid)
            if place is None or not _hidden(browser, tab, watch):
                return False
            browser.click(tab, scripts.ROW_SELECTOR % cid, right=True)
            for _ in range(MENU_LOOKS):
                _frame(browser, tab)
                found = browser.evaluate(tab, scripts.MARK_ITEM, scripts.MARK_UNREAD)
                if found != "none":
                    break
                clock.sleep(MENU_EVERY)
            if found != "none":
                break
        if found != "tagged" or browser.evaluate(tab, scripts.PLACE, cid) != place:
            _close_menu(browser, tab, watch)
            return False
        if not _hidden(browser, tab, watch):
            return False
        browser.click(tab, scripts.MARKED_ITEM)
    except Exception as error:
        _code(error)
        _escape(browser, tab, watch)
        return False
    state = None
    for _ in range(MARK_LOOKS):
        _frame(browser, tab)
        state = browser.evaluate(tab, scripts.ROW, cid)
        if state and state["unread"] and not state["menu"]:
            return True
        clock.sleep(MARK_EVERY)
    if state and state["menu"]:
        _close_menu(browser, tab, watch)
    return False


def _hidden(browser, tab, watch) -> bool:
    """Whether the page says that it is hidden, asked before every click and every key.
    A page that does not is remembered in `watch`."""
    if browser.evaluate(tab, scripts.HIDDEN) is True:
        return True
    watch.shown = True
    return False


def _close_menu(browser, tab, watch) -> None:
    """Press Escape to close a menu, unless the page is shown."""
    if _hidden(browser, tab, watch):
        browser.key(tab, "Escape")


def _escape(browser, tab, watch) -> None:
    """Close a menu that a failed step may have left open, if the browser still answers."""
    try:
        _close_menu(browser, tab, watch)
    except Exception as error:
        _code(error)


def _frame(browser, tab) -> None:
    """Ask for a frame, and go on without it when it does not come in time: the page has
    often drawn all the same, and the next look at it tells."""
    try:
        browser.frame(tab)
    except Exception as error:
        if _code(error) != "deadline":
            raise


def _code(error: Exception) -> str:
    """The reason code of a fault of the browser; a fault of any other kind is raised again.

    The browser's errors carry a `code`, a word such as `deadline` or `not_connected`. That
    is all this module needs to know of them, so it does not name their class.
    """
    code = getattr(error, "code", None)
    if not isinstance(code, str):
        raise error
    return code
