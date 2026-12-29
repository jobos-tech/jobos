"""Reading Teams chats: the order of the reader's steps, and whole reads of a page.

The order of steps is tested against a stand-in for the reader's browser with a page of
Teams in its tab. It is a few lines of Python that behave as the application does where the
reader can tell: a chat opens some frames after the click on it, older messages come as the
pane is scrolled up, a click takes a mark the person set, and a menu gives it back. Time is
a clock that moves only when the reader sleeps or when a test says that a step took long.

The last class reads the page that stands in for Teams in a headless Chrome
(`tests/reader_chrome.py`), which shows that the steps and the page scripts fit together.
"""

import re
import unittest

from jobos.client.reader import teams
from jobos.client.reader import teams_scripts as scripts
from tests import reader_chrome
from tests import reader_teams_page as fixture

TAB = "tab"
BASE = 1798000000000
SINCE = BASE - 1
"""From when on messages are work, unless a test says otherwise: before every message."""

A, B, C, D = "19:a@thread.v2", "19:b@thread.v2", "19:c@thread.v2", "19:d@thread.v2"
ODD = '19:x"],[a@thread.v2'
"""An id that would end the selector it is put into."""

NAMES = {scripts.LIST: "list", scripts.OPEN: "open", scripts.STATE: "state",
         scripts.BOTTOM: "bottom", scripts.UP: "up", scripts.MESSAGES: "messages",
         scripts.ROW: "row", scripts.MARK_ITEM: "item", scripts.HIDDEN: "hidden",
         scripts.PLACE: "place"}
NOTHING = "nothing"
"""In the answers a test gives the stand-in: the page answers null."""
ROW = re.compile(re.escape(scripts.ROW_SELECTOR).replace("%s", "(.+)"))
READ = ["open", "frame", "state", "bottom", "frame", "messages"]
"""The steps of a plain read."""


def at(number):
    """The id of the message sent `number` minutes after the first."""
    return str(BASE + number * 60_000)


def row(number, shift=0):
    """A message as the page gives it. `shift` is added to its id."""
    return {"id": str(int(at(number)) + shift), "author": "Ada Example",
            "text": f"Message {number}", "quote": "", "files": [], "images": 0}


def message(number, context=False, shift=0):
    """The same message as a read gives it."""
    return {"id": str(int(at(number)) + shift), "author": "Ada Example",
            "sent": int(at(number)) + shift, "text": f"Message {number}", "quote": "",
            "files": [], "images": 0, "context": context}


def asked(cid, after="", overlap=0):
    """What the reader asks the script for a chat's messages with."""
    return {"id": cid, "after": after, "overlap": overlap}


def state(open=True, pane=True, busy=0, newest="", panes=1):
    """What the look at a chat that is opening answers."""
    return {"open": open, "panes": panes, "pane": pane, "busy": busy, "newest": newest}


def opened(answer, unread=False, newest=""):
    """What the click on a chat answers."""
    return {"answer": answer, "unread": unread, "newest": newest}


def chat(cid, numbers=range(5), views=None, **more):
    """A chat of the stand-in with the messages `numbers`. `views` are the messages on the
    page at each place of the pane, the newest place first, where not all are there at once.

    `unread` says that the list draws it unread, and `mark` what a click does to that:
    `hand` takes it at once, as with a mark the person set, `late` takes it but draws it once
    more, and without either it stays, as with new messages. `frames` is how many frames
    the chat needs to open, `stuck` that scrolling up brings nothing, and `control` that
    the row's title stands in a control. `lag` is how many frames the pane goes on showing
    the chat that was open before, under this chat's header."""
    return {"id": cid, "title": "Chat " + cid[3:4], "section": "chats", "unread": False,
            "views": [list(view) for view in views or [numbers]], **more}


UNKNOWN = {"kind": "", "link": ""}
"""What the ids of the stand-in's chats say of them: they have none of the known forms."""

FIVE = [message(number) for number in range(5)]
"""What a read of a chat of five messages gives where the server holds the first three: the
two that are new, and the three it holds once more."""


class BrowserError(Exception):
    """An error in the form of the reader's browser."""

    def __init__(self, code, message=""):
        super().__init__(message or code)
        self.code = code
        self.message = message or code


class Clock:
    """Time that passes when somebody sleeps."""

    def __init__(self):
        self.now = 500.0
        self.slept = []

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


class Teams:
    """The stand-in: the steps of the reader's browser, answered as a page of Teams would.

    `steps` records every step in order. `answers` holds, by the name of a step, answers that
    come before the usual ones (an exception is raised, None is the usual answer), and
    `costs` the seconds a step takes. `shows` names a step and a count: at that step of
    that name the person brings the tab to the front. A click or a key the reader has no
    business with fails the test, and so does any click or key in a tab that is shown."""

    def __init__(self, clock, *chats, menu="first"):
        self.clock = clock
        self.chats = {entry["id"]: entry for entry in chats}
        for shift, entry in enumerate(chats):
            # No two chats share a message's id: the ids of the first chat are those of
            # `at`, the second chat's are a millisecond later, and so on.
            entry.setdefault("shift", shift)
        self.kind_of_menu = menu        # first, second, never or bare
        self.visibility = "hidden"
        self.shows = None               # ("bottom", 1): shown from the first such step on
        self.moves = False              # a right click moves the rows down by one
        self.moved = 0
        self.panes = 1                  # how many message panes an open chat's page holds
        self.steps, self.answers, self.costs = [], {}, {}
        self.opened = []
        self.header, self.pane, self.lag, self.loading, self.place = None, None, 0, 0, 0
        self.menu, self.rights, self.tagged, self.late = None, 0, False, set()
        self.sticks = True              # the menu item does mark the chat
        self.closes = True              # and the menu closes when it was clicked

    def names(self):
        return [step[0] for step in self.steps]

    def clicks(self):
        return [step[1:] for step in self.steps if step[0] == "click"]

    def keys(self):
        return [step[1] for step in self.steps if step[0] == "key"]

    def rows(self):
        return [{"id": entry["id"], "title": entry["title"], "section": entry["section"],
                 "index": index, "unread": entry["unread"]}
                for index, entry in enumerate(self.chats.values())]

    def _step(self, name, *more):
        if self.shows and self.shows[0] == name:
            self.shows = (name, self.shows[1] - 1)
            if not self.shows[1]:
                self.visibility, self.shows = "visible", None
        if name in ("click", "key") and self.visibility != "hidden":
            raise AssertionError(f"the reader made a {name} in a tab that is shown: {more}")
        self.steps.append((name, *more))
        self.clock.now += self.costs.get(name, 0.0)
        answer = self.answers[name].pop(0) if self.answers.get(name) else None
        if isinstance(answer, Exception):
            raise answer
        return answer

    def frame(self, tab, seconds=3.0):
        self._step("frame")
        if self.lag:
            self.lag -= 1
            if not self.lag:
                self.pane, self.place = self.header, 0
        else:
            self.loading = max(0, self.loading - 1)
        return 0.01

    def evaluate(self, tab, script, argument=None, seconds=10.0):
        name = NAMES[script]
        answer = self._step(name, argument)
        if answer == NOTHING:
            return None
        return getattr(self, "_" + name)(argument) if answer is None else answer

    def click(self, tab, selector, right=False):
        self._step("click", selector, right)
        if right and ROW.fullmatch(selector):
            self.rights += 1
            self.moved += self.moves
            opens = {"first": True, "second": self.rights > 1, "never": False, "bare": True}
            if opens[self.kind_of_menu]:
                self.menu, self.tagged = ROW.fullmatch(selector).group(1), False
        elif not right and selector == scripts.MARKED_ITEM and self.tagged:
            self.chats[self.menu]["unread"] = self.sticks
            self.menu = None if self.closes else self.menu
        else:
            raise AssertionError(f"the reader clicked {selector!r}, right={right}")

    def key(self, tab, key):
        self._step("key", key)
        if key != "Escape":
            raise AssertionError(f"the reader pressed {key!r}")
        self.menu = None

    def _list(self, _):
        return {"visibility": self.visibility, "title": "Chat | Teams",
                "host": "teams.example.com", "rows": self.rows()}

    def _open(self, cid):
        entry = self.chats.get(cid)
        found = {"unread": bool(entry and entry["unread"]), "newest": self._newest()}
        if self.visibility != "hidden":
            return opened("shown", **found)
        if entry is None:
            return opened("absent", **found)
        if self.header == cid:
            return opened("open", **found)
        if entry.get("control"):
            return opened("unsure", **found)
        self.opened.append(cid)
        self.header, self.lag, self.loading = cid, entry.get("lag", 0), entry.get("frames", 1)
        if not self.lag:
            self.pane, self.place = cid, 0
        if entry.get("mark") == "hand":
            entry["unread"] = False
        elif entry.get("mark") == "late":
            self.late.add(cid)
        return opened("clicked", **found)

    def _busy(self):
        """How many busy marks the pane shows. While it lags behind the header it shows
        the last chat as it was, and no busy mark."""
        return 0 if self.lag else self.loading

    def _rows(self):
        """The chat whose messages the pane holds, and their numbers."""
        entry = self.chats.get(self.pane)
        return entry, (entry["views"][self.place] if entry and not self._busy() else [])

    def _newest(self):
        """The id of the newest message that the pane holds now."""
        entry, there = self._rows()
        return row(max(there), entry["shift"])["id"] if there else ""

    def _state(self, cid):
        there = self.header == cid and self.pane is not None and self.panes == 1
        return state(self.header == cid, there, self._busy() if there else -1,
                     self._newest() if self.panes == 1 else "",
                     self.panes if self.pane is not None else 0)

    def _hidden(self, _):
        return self.visibility == "hidden"

    def _place(self, cid):
        if cid not in self.chats:
            return None
        return {"left": 0, "top": 40 * (list(self.chats).index(cid) + self.moved),
                "width": 240, "height": 40}

    def _bottom(self, _):
        if self.visibility != "hidden":
            return "shown"
        self.place = 0
        return "ok"

    def _up(self, _):
        if self.visibility != "hidden":
            return "shown"
        entry = self.chats[self.pane]
        if entry.get("stuck"):
            return "ok"
        if self.place >= len(entry["views"]) - 1:
            return "top"
        self.place += 1
        return "ok"

    def _messages(self, asked):
        if self.header != asked["id"] or self._busy():
            return {"error": "wrong_chat"}
        if self.pane is None:
            return {"error": "no_pane"}
        # Whatever the pane holds is given under the header's chat, as the page does.
        entry, there = self._rows()
        floor = int(asked["after"] or 0)
        rows = [row(number, entry["shift"]) for number in there]
        held = sorted(int(found["id"]) for found in rows if int(found["id"]) <= floor)
        again = held[max(0, len(held) - asked["overlap"]):]
        return {"title": self.chats[self.header]["title"],
                "oldest": min((found["id"] for found in rows), default=""),
                "rows": [found for found in rows
                         if int(found["id"]) > floor or int(found["id"]) in again]}

    def _row(self, cid):
        if cid not in self.chats:
            return None
        unread = self.chats[cid]["unread"]
        if cid in self.late:
            # Drawn unread this once more, and no longer at the next look.
            self.late.discard(cid)
            self.chats[cid]["unread"] = False
            unread = True
        return {"unread": unread, "menu": self.menu is not None}

    def _item(self, label):
        self.tagged = False
        if self.menu is None:
            return "none"
        offered = "Mark as read" if self.chats[self.menu]["unread"] else "Mark as unread"
        self.tagged = self.kind_of_menu != "bare" and label == offered
        return "tagged" if self.tagged else "absent"


class Case(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()

    def page(self, *chats, **how):
        self.teams = Teams(self.clock, *chats, **how)
        return self.teams

    def plan(self, *ids, last=None, seconds=40):
        """The server's answer by which exactly the chats `ids` are opened, in this order:
        each has a waiting task, and every chat of the list was read ten seconds ago. `last`
        gives the newest message the server holds of a chat."""
        known = {entry["id"]: {"index": entry["index"], "section": entry["section"],
                               "unread": entry["unread"], "age": 10,
                               "last": (last or {}).get(entry["id"], "")}
                 for entry in self.teams.rows()}
        return {"known": known, "force": list(ids),
                "limits": {"reads": 5, "rotation": 3, "seconds": seconds}}

    def read(self, *ids, last=None, since=SINCE, seconds=40):
        return teams.read(self.teams, TAB, self.teams.rows(),
                          self.plan(*ids, last=last, seconds=seconds), since, self.clock)

    def one(self, *ids, **how):
        """The read of the first chat asked for."""
        return self.read(*ids, **how)["reads"][0]

    def assert_a_frame_follows_every_click_and_scroll(self):
        names = self.teams.names()
        for index, name in enumerate(names):
            if name in ("open", "bottom", "up", "click"):
                self.assertEqual(names[index + 1:index + 2], ["frame"],
                                 f"no frame after step {index}, {name}: {names}")


class Look(Case):
    def test_a_frame_is_asked_for_and_then_the_list_is_read(self):
        page = self.page(chat(A), chat(B, unread=True))
        seen = teams.look(page, TAB)
        self.assertEqual(page.names(), ["frame", "list"])
        self.assertEqual(seen, {"visibility": "hidden", "title": "Chat | Teams",
                                "host": "teams.example.com", "rows": page.rows()})
        self.assertEqual([entry["unread"] for entry in seen["rows"]], [False, True])

    def test_a_frame_that_does_not_come_in_time_is_not_fatal(self):
        page = self.page(chat(A))
        page.answers["frame"] = [BrowserError("deadline")]
        self.assertEqual(len(teams.look(page, TAB)["rows"]), 1)
        self.assertEqual(page.names(), ["frame", "list"])

    def test_any_other_fault_is_the_callers_to_handle(self):
        page = self.page(chat(A))
        page.answers["frame"] = [BrowserError("not_connected")]
        with self.assertRaises(BrowserError) as raised:
            teams.look(page, TAB)
        self.assertEqual(raised.exception.code, "not_connected")
        page.answers["list"] = [BrowserError("deadline")]
        with self.assertRaises(BrowserError):
            teams.look(page, TAB)


class WhichChats(Case):
    def test_the_chats_are_those_of_the_plan_in_its_order(self):
        page = self.page(chat(A), chat(B), chat(C))
        result = self.read(C, A, last={A: at(4), B: at(4), C: at(4)})
        self.assertEqual(page.opened, [C, A])
        self.assertEqual([entry["id"] for entry in result["reads"]], [C, A])
        self.assertEqual(page.names(), READ + READ)

    def test_the_plan_goes_by_the_ages_the_server_gave_and_by_no_clock_of_its_own(self):
        page = self.page(chat(A), chat(B))
        plan = self.plan(last={A: at(4), B: at(4)})
        plan["known"][A]["age"] = 45
        teams.read(page, TAB, page.rows(), plan, SINCE, self.clock)
        self.assertEqual(page.opened, [], "the first chat was read 45 seconds ago")
        self.clock.sleep(600)
        teams.read(page, TAB, page.rows(), plan, SINCE, self.clock)
        self.assertEqual(page.opened, [], "time that passes here changes no age")
        plan["known"][A]["age"] = 51
        teams.read(page, TAB, page.rows(), plan, SINCE, self.clock)
        self.assertEqual(page.opened, [A])

    def test_a_list_seen_for_the_first_time_has_its_top_read_and_one_chat_below_it(self):
        page = self.page(*(chat(cid) for cid in (A, B, C, D, "19:e@thread.v2",
                                                  "19:f@thread.v2")))
        plan = {"known": {}, "force": [], "limits": {"reads": 4, "rotation": 3, "seconds": 40}}
        result = teams.read(page, TAB, page.rows(), plan, int(at(9)), self.clock)
        self.assertEqual(page.opened, [A, D, B, C], "the rotation's chat is the second read")
        self.assertEqual([entry["ok"] for entry in result["reads"]], [True] * 4)

    def test_a_pass_plans_on_the_first_200_chats_of_the_list_and_gives_exactly_those(self):
        ids = ["19:c%d@thread.v2" % number for number in range(203)]
        page = self.page(*(chat(cid) for cid in ids))
        plan = self.plan(ids[200], ids[199], ids[7], last={cid: at(4) for cid in ids})
        del plan["known"][ids[201]]     # new to the server, and below the 200th chat
        listed = page.rows()
        listed.insert(5, {"id": "", "title": "", "section": "", "index": 5, "unread": False})
        result = teams.read(page, TAB, listed, plan, SINCE, self.clock)
        self.assertEqual(page.opened, [ids[199], ids[7]],
                         "the 200th chat is planned on, and no chat below it")
        self.assertEqual(result["list"], [{**entry, **UNKNOWN} for entry in page.rows()[:200]],
                         "a row without an id does not count among the 200")

    def test_the_list_is_given_as_it_was_listed_in_the_form_of_a_delivery(self):
        page = self.page(chat(A, unread=True), chat(B))
        listed = [{**entry, "badge": 3} for entry in page.rows()]
        listed.insert(1, {"id": "", "title": "", "section": "", "index": 1, "unread": False})
        result = teams.read(page, TAB, listed, self.plan(), SINCE, self.clock)
        self.assertEqual(result, {"list": [{**entry, **UNKNOWN} for entry in page.rows()],
                                  "reads": [], "shown": False})
        self.assertEqual(page.steps, [], "with nothing to open the page is not asked")


class ReadingAChat(Case):
    def test_the_steps_of_a_read_and_what_it_gives(self):
        page = self.page(chat(A), chat(B))
        result = self.read(A, last={A: at(2)})
        self.assertEqual(page.steps, [
            ("open", A), ("frame",), ("state", A), ("bottom", None), ("frame",),
            ("messages", asked(A, at(2), 20))])
        self.assertEqual(self.clock.slept, [0.25])
        self.assertEqual(result, {
            "list": [{**entry, **UNKNOWN} for entry in page.rows()], "shown": False, "reads": [
                {"id": A, "ok": True, **UNKNOWN, "title": "Chat a", "complete": True,
                 "mark": "", "messages": FIVE}]})

    def test_a_chat_that_is_open_already_is_read_as_any_other(self):
        page = self.page(chat(A))
        page.header = page.pane = A
        self.assertEqual(self.one(A, last={A: at(2)})["messages"], FIVE)
        self.assertEqual((page.names(), page.opened), (READ, []),
                         "nothing was clicked, so the pane need not change")

    def test_a_chat_the_list_no_longer_has_is_absent_and_nothing_more_is_asked(self):
        page = self.page(chat(A), chat(B))
        listed, plan = page.rows(), self.plan(A, B, last={B: at(4)})
        del page.chats[A]
        result = teams.read(page, TAB, listed, plan, SINCE, self.clock)
        self.assertEqual(result["reads"][0], {"id": A, "ok": False, "error": "absent"})
        self.assertEqual(page.names(), ["open"] + READ)

    def test_a_chat_whose_title_stands_in_a_control_is_not_clicked_and_fails_as_unsure(self):
        page = self.page(chat(A, control=True, unread=True, mark="hand"), chat(B))
        result = self.read(A, B, last={B: at(4)})
        self.assertEqual(result["reads"][0], {"id": A, "ok": False, "error": "unsure"})
        self.assertEqual(page.opened, [B], "the next chat is read all the same")
        self.assertTrue(page.chats[A]["unread"], "nothing was clicked, so its mark stands")
        self.assertEqual(page.names(), ["open"] + READ)

    def test_a_chat_is_open_when_its_header_its_pane_and_no_busy_mark_are_there(self):
        page = self.page(chat(A))
        page.answers["state"] = [state(open=False), state(pane=False), state(busy=2)]
        self.assertTrue(self.one(A, last={A: at(4)})["ok"])
        self.assertEqual(page.names(), ["open", "frame"] + ["state"] * 4
                         + ["bottom", "frame", "messages"])
        self.assertEqual(self.clock.slept, [0.35] * 3 + [0.25])

    def test_after_a_click_a_chat_is_open_only_when_the_pane_shows_another_newest_message(self):
        page = self.page(chat(A), chat(B))
        # Open by its header, while the pane still holds the chat that was read before.
        page.answers["state"] = [None, state(newest=at(4)), state(newest=at(4))]
        result = self.read(A, B, last={A: at(2), B: at(2)})
        self.assertEqual(page.names(), READ + ["open", "frame", "state", "state", "state",
                                               "bottom", "frame", "messages"])
        self.assertEqual(result["reads"][1]["messages"],
                         [message(number, shift=1) for number in range(5)],
                         "the second chat's own messages, whose ids are a millisecond later")

    def test_a_pane_that_keeps_the_last_chat_is_not_read_under_the_new_chats_id(self):
        page = self.page(chat(A), chat(B, lag=3), chat(C))
        result = self.read(A, B, C, last={A: at(2), C: at(2)})
        self.assertEqual(result["reads"][1], {"id": B, "ok": False, "error": "not_open"})
        self.assertEqual(page.names().count("messages"), 2, "one read for each other chat")
        self.assertEqual(result["reads"][2]["messages"],
                         [message(number, shift=2) for number in range(5)])

    def test_a_chat_that_has_not_opened_after_three_seconds_gets_one_more_frame(self):
        page = self.page(chat(A, frames=2))
        self.assertTrue(self.one(A, last={A: at(4)})["ok"])
        self.assertEqual(page.names(), ["open", "frame"] + ["state"] * 10 + ["frame", "state"]
                         + ["bottom", "frame", "messages"])
        self.assertEqual(self.clock.slept, [0.35] * 10 + [0.25])

    def test_a_chat_that_does_not_open_in_nine_seconds_is_not_read(self):
        page = self.page(chat(A, frames=3), chat(B))
        result = self.read(A, B, last={A: at(4), B: at(4)})
        self.assertEqual(result["reads"][0], {"id": A, "ok": False, "error": "not_open"})
        self.assertEqual(page.names()[:-6], ["open", "frame"] + ["state"] * 10 + ["frame"]
                         + ["state"] * 16)
        self.assertEqual(self.clock.slept[:26], [0.35] * 26)
        self.assertTrue(result["reads"][1]["ok"], "the next chat is read all the same")

    def test_a_chat_that_does_not_open_beside_a_second_message_pane_fails_as_panes(self):
        page = self.page(chat(A, unread=True, mark="hand"), chat(B))
        page.panes = 2
        result = self.read(A, B)
        self.assertEqual(result["reads"][0], {"id": A, "ok": False, "error": "panes",
                                              "mark": "restored"})
        self.assertEqual(result["reads"][1], {"id": B, "ok": False, "error": "panes"})
        self.assertEqual(page.names().count("messages"), 0)
        self.assertEqual(page.names()[:29], ["open", "frame"] + ["state"] * 10 + ["frame"]
                         + ["state"] * 16, "it is waited for as long as any chat")

        # What counts is the last look: a second pane that went away is not the reason.
        page = self.page(chat(A, frames=3))
        page.answers["state"] = [state(open=False, pane=False, busy=-1, panes=2)]
        self.assertEqual(self.one(A), {"id": A, "ok": False, "error": "not_open"})

    def test_messages_that_cannot_be_read_are_tried_once_more_after_a_frame(self):
        page = self.page(chat(A))
        page.answers["messages"] = [{"error": "wrong_chat"}]
        self.assertEqual(self.one(A, last={A: at(2)})["messages"], FIVE)
        self.assertEqual(page.names(), READ + ["frame", "messages"])
        self.assertEqual(self.clock.slept, [0.25, 0.5])

    def test_messages_that_cannot_be_read_twice_fail_the_read_with_the_pages_word(self):
        page = self.page(chat(A))
        page.answers["messages"] = [{"error": "wrong_chat"}, {"error": "no_pane"}]
        self.assertEqual(self.one(A), {"id": A, "ok": False, "error": "no_pane"})
        self.assertEqual(page.names(), READ + ["frame", "messages"])

    def test_a_fault_of_the_browser_fails_that_read_and_not_the_pass(self):
        for name, code in (("frame", "deadline"), ("open", "script"), ("state", "refused"),
                           ("bottom", "failed"), ("messages", "not_connected")):
            with self.subTest(name):
                self.clock = Clock()
                page = self.page(chat(A), chat(B))
                page.answers[name] = [BrowserError(code)]
                result = self.read(A, B, last={A: at(4), B: at(4)})
                self.assertEqual(result["reads"][0], {"id": A, "ok": False, "error": code})
                self.assertTrue(result["reads"][1]["ok"])

    def test_a_fault_that_is_not_the_browsers_is_not_swallowed(self):
        for name in ("open", "state"):
            with self.subTest(name):
                page = self.page(chat(A))
                page.answers[name] = [ValueError("a fault of the reader itself")]
                with self.assertRaises(ValueError):
                    self.read(A)


class OlderMessages(Case):
    def test_a_gap_is_closed_by_scrolling_up_and_the_rows_are_put_together(self):
        page = self.page(chat(A, views=[range(10, 15), range(6, 13), range(2, 9)]))
        found = self.one(A, last={A: at(3)})
        self.assertEqual(found["messages"], [message(number) for number in range(4, 15)])
        self.assertEqual(found["complete"], True)
        step_up = ["up", "frame", "state", "messages"]
        self.assertEqual(page.names(), READ + step_up + step_up)
        self.assertEqual(self.clock.slept, [0.25, 0.5, 0.5])
        self.assertEqual([step[1] for step in page.steps if step[0] == "messages"],
                         [asked(A, at(3), 20), asked(A, at(3)), asked(A, at(3))],
                         "what is held is asked for again once, where the chat ends")

    def test_no_step_up_where_the_page_reaches_back_to_what_is_held(self):
        page = self.page(chat(A, views=[range(3, 8), range(0, 5)]))
        found = self.one(A, last={A: at(3)})
        self.assertEqual((found["messages"], found["complete"]),
                         ([message(number) for number in range(3, 8)], True))
        self.assertEqual(page.names(), READ)

    def test_after_eight_steps_a_gap_that_is_still_open_is_said(self):
        views = [range(100 - 4 * place, 105 - 4 * place) for place in range(12)]
        page = self.page(chat(A, views=views))
        found = self.one(A, last={A: at(3)})
        self.assertEqual(page.names().count("up"), 8)
        self.assertEqual(found["complete"], False)
        self.assertEqual(found["messages"], [message(number) for number in range(68, 105)])

    def test_eight_steps_that_close_the_gap_are_a_complete_read(self):
        views = [range(100 - 4 * place, 105 - 4 * place) for place in range(12)]
        page = self.page(chat(A, views=views))
        found = self.one(A, last={A: at(68)})
        self.assertEqual((page.names().count("up"), found["complete"]), (8, True))
        self.assertEqual(found["messages"], [message(number) for number in range(69, 105)])

    def test_at_the_top_of_a_chat_there_is_no_gap(self):
        page = self.page(chat(A, views=[range(7, 10), range(5, 8)]))
        found = self.one(A, since=int(at(2)))
        self.assertEqual(page.names().count("up"), 2, "the second step finds the top")
        self.assertEqual((found["complete"], len(found["messages"])), (True, 5))

    def test_a_step_from_the_top_that_still_brings_messages_is_not_the_last(self):
        # The pane can stand at its top while the application still loads what is older.
        page = self.page(chat(A, views=[range(7, 10), range(5, 8), range(3, 6)]))
        usual = page._up

        def up_from_the_top(argument):
            usual(argument)
            return "top"

        page._up = up_from_the_top
        found = self.one(A, last={A: at(4)})
        self.assertEqual(page.names().count("up"), 2)
        self.assertEqual((found["complete"], found["messages"]),
                         (True, [message(number) for number in range(5, 10)]))

    def test_a_pane_that_is_still_busy_at_its_top_is_not_taken_for_the_top_of_the_chat(self):
        page = self.page(chat(A, views=[range(7, 10)]))
        page.answers["state"] = [None] + [state(busy=1)] * 12
        found = self.one(A, last={A: at(3)})
        self.assertEqual(page.steps[6], ("up", None))
        self.assertEqual((page.names().count("up"), found["complete"]), (1, False))

    def test_a_step_that_brings_nothing_new_ends_the_scrolling_with_the_gap_open(self):
        page = self.page(chat(A, views=[range(7, 10)], stuck=True))
        found = self.one(A, last={A: at(3)})
        self.assertEqual(page.names().count("up"), 1)
        self.assertEqual((found["complete"], found["messages"]),
                         (False, [message(7), message(8), message(9)]))

    def test_older_messages_that_are_slow_to_load_are_waited_for_four_seconds(self):
        page = self.page(chat(A, views=[range(7, 10), range(2, 8)]))
        page.answers["state"] = [None] + [state(busy=1)] * 12
        found = self.one(A, last={A: at(3)})
        self.assertEqual(found["messages"], [message(number) for number in range(4, 10)])
        self.assertEqual(page.names(), READ + ["up", "frame"] + ["state"] * 10 + ["frame"]
                         + ["state"] * 2 + ["messages"])
        self.assertEqual(self.clock.slept, [0.25, 0.5] + [0.35] * 12)

    def test_messages_that_cannot_be_read_after_a_step_end_the_scrolling(self):
        page = self.page(chat(A, views=[range(7, 10), range(2, 8)]))
        page.answers["messages"] = [None, {"error": "no_pane"}]
        found = self.one(A, last={A: at(3)})
        self.assertEqual((found["ok"], found["complete"]), (True, False))
        self.assertEqual(found["messages"], [message(7), message(8), message(9)])

    def test_an_empty_chat_is_read_without_a_step_up(self):
        page = self.page(chat(A, numbers=[]))
        self.assertEqual(self.one(A), {"id": A, "ok": True, **UNKNOWN, "title": "Chat a",
                                       "complete": True, "mark": "", "messages": []})
        self.assertEqual(page.names(), READ)


class TheFirstRead(Case):
    def test_it_gives_every_row_since_the_moment_and_the_fifteen_newest_older_ones(self):
        page = self.page(chat(A, numbers=range(30)))
        found = self.one(A, since=int(at(20)))
        self.assertEqual(found["messages"],
                         [message(number, context=True) for number in range(6, 21)]
                         + [message(number) for number in range(21, 30)])
        self.assertEqual(found["complete"], True)
        self.assertEqual(page.steps[-1], ("messages", asked(A)),
                         "a chat of which nothing is held has nothing to give again")
        self.assertEqual(page.names(), READ, "what is on the page reaches back far enough")

    def test_fewer_older_rows_than_fifteen_are_all_given(self):
        self.page(chat(A, numbers=range(30)))
        found = self.one(A, since=int(at(3)))
        self.assertEqual([entry["context"] for entry in found["messages"]],
                         [True] * 4 + [False] * 26)

    def test_an_id_that_is_no_message_id_is_not_read_after(self):
        # A message that is being sent shows a longer number; taken as the newest message
        # held it would hide every later one. And an id is a time, which begins with no zero.
        for last in ("1798000600000123456", "0798000600000"):
            with self.subTest(last):
                self.clock = Clock()
                page = self.page(chat(A))
                found = self.one(A, last={A: last}, since=int(at(1)))
                self.assertEqual(page.steps[5], ("messages", asked(A)))
                self.assertEqual(found["messages"], [message(0, True), message(1, True),
                                                     message(2), message(3), message(4)])

    def test_a_later_read_marks_what_came_while_switched_off_as_context(self):
        self.page(chat(A, numbers=range(40)))
        found = self.one(A, last={A: at(2)}, since=int(at(30)))
        self.assertEqual(found["messages"],
                         [message(number, context=True) for number in range(0, 31)]
                         + [message(number) for number in range(31, 40)],
                         "and the three that are held are context by the same rule")


class WhatIsHeldAlready(Case):
    def test_a_later_read_gives_the_newest_twenty_held_messages_again(self):
        page = self.page(chat(A, numbers=range(60)))
        found = self.one(A, last={A: at(49)}, since=int(at(40)))
        self.assertEqual(page.steps[5], ("messages", asked(A, at(49), 20)))
        self.assertEqual(found["messages"],
                         [message(number, context=True) for number in range(30, 41)]
                         + [message(number) for number in range(41, 60)],
                         "twenty that are held, each context or not as any message is")
        self.assertEqual((found["complete"], page.names()), (True, READ))

    def test_the_second_try_at_the_messages_asks_for_them_again_as_well(self):
        page = self.page(chat(A))
        page.answers["messages"] = [{"error": "wrong_chat"}]
        self.assertEqual(self.one(A, last={A: at(2)})["messages"], FIVE)
        self.assertEqual([step[1] for step in page.steps if step[0] == "messages"],
                         [asked(A, at(2), 20)] * 2)

    def test_a_read_holds_the_newest_500_messages_and_says_when_it_left_some_out(self):
        for count, complete in ((500, True), (501, False)):
            with self.subTest(count):
                self.clock = Clock()
                self.page(chat(A, numbers=range(count)))
                found = self.one(A)
                self.assertEqual(found["complete"], complete)
                self.assertEqual([entry["id"] for entry in found["messages"]],
                                 [at(number) for number in range(count - 500, count)])

        # Of a later read too: what is new, and what is held again, counted together.
        self.page(chat(A, numbers=range(600)))
        found = self.one(A, last={A: at(50)})
        self.assertEqual(found["complete"], False)
        self.assertEqual([entry["id"] for entry in found["messages"]],
                         [at(number) for number in range(100, 600)])


class TheBudget(Case):
    def test_a_chat_whose_turn_comes_after_the_budget_is_skipped_and_not_touched(self):
        page = self.page(chat(A), chat(B), chat(C, unread=True), chat(D))
        page.costs["open"] = 39.75
        result = self.read(A, B, C, D, last={A: at(4), B: at(4), C: at(4)})
        self.assertEqual([entry.get("ok") for entry in result["reads"][:2]], [True, True],
                         "at the budget's very end a chat is still read")
        self.assertEqual(result["reads"][2:], [{"id": C, "skipped": True},
                                               {"id": D, "skipped": True}])
        self.assertEqual((page.opened, page.names()), ([A, B], READ + READ))

    def test_the_budget_is_the_plans(self):
        page = self.page(chat(A), chat(B), chat(C))
        page.costs["frame"] = 3.0
        result = self.read(A, B, C, last={A: at(4), B: at(4), C: at(4)}, seconds=10)
        self.assertEqual([entry.get("skipped", False) for entry in result["reads"]],
                         [False, False, True])
        self.assertEqual(page.opened, [A, B])


class AShownPage(Case):
    def test_in_a_page_that_is_shown_no_chat_is_opened_and_the_read_says_so(self):
        page = self.page(chat(A, unread=True), chat(B))
        page.visibility = "visible"
        result = self.read(A, B)
        self.assertEqual(result, {"list": [{**entry, **UNKNOWN} for entry in page.rows()],
                                  "reads": [], "shown": True})
        self.assertEqual(page.names(), ["open"])
        self.assertEqual(page.opened, [])

    def test_a_page_that_comes_to_be_shown_ends_the_reads_there(self):
        page = self.page(chat(A), chat(B), chat(C))
        page.answers["open"] = [None, opened("shown")]
        result = self.read(A, B, C, last={A: at(4)})
        self.assertEqual([entry["id"] for entry in result["reads"]], [A])
        self.assertEqual((result["shown"], page.opened), (True, [A]))
        self.assertEqual(page.names(), READ + ["open"])


class ATabThatComesToTheFront(Case):
    """The person can come to the reader's tab at any moment of a read. From then on the
    reader makes no step that acts in it, and opens no further chat."""

    def test_before_the_scroll_to_the_end_the_chat_is_left_out(self):
        page = self.page(chat(A, unread=True, mark="hand"), chat(B))
        page.shows = ("bottom", 1)
        result = self.read(A, B)
        self.assertEqual((result["reads"], result["shown"]), ([], True))
        self.assertEqual(page.names(), ["open", "frame", "state", "bottom"])
        self.assertEqual(page.opened, [A])

    def test_before_a_step_up_the_read_is_given_as_far_as_it_came(self):
        page = self.page(chat(A, views=[range(10, 15), range(6, 13), range(2, 9)]), chat(B))
        page.shows = ("up", 2)
        result = self.read(A, B, last={A: at(3)})
        self.assertEqual(result["shown"], True)
        self.assertEqual(result["reads"], [
            {"id": A, "ok": True, **UNKNOWN, "title": "Chat a", "complete": False, "mark": "",
             "messages": [message(number) for number in range(6, 15)]}])
        self.assertEqual(page.names()[-5:], ["up", "frame", "state", "messages", "up"])
        self.assertEqual(page.opened, [A], "and no further chat is opened")

    def test_before_the_right_click_nothing_is_clicked_and_the_mark_is_lost(self):
        page = self.page(chat(A, unread=True, mark="hand"), chat(B))
        page.shows = ("hidden", 1)
        result = self.read(A, B, last={A: at(2)})
        self.assertEqual(result["shown"], True)
        self.assertEqual(result["reads"], [
            {"id": A, "ok": True, **UNKNOWN, "title": "Chat a", "complete": True,
             "mark": "lost", "messages": FIVE}])
        self.assertEqual(page.names(), READ + ["row", "row", "place", "hidden"])
        self.assertEqual((page.clicks(), page.keys(), page.opened), ([], [], [A]))

    def test_before_the_click_on_the_item_neither_a_click_nor_escape_is_made(self):
        page = self.page(chat(A, unread=True, mark="hand"), chat(B))
        page.shows = ("hidden", 2)
        result = self.read(A, B, last={A: at(2)})
        self.assertEqual((result["shown"], result["reads"][0]["mark"]), (True, "lost"))
        self.assertEqual(page.names()[-6:],
                         ["hidden", "click", "frame", "item", "place", "hidden"])
        self.assertEqual(page.clicks(), [(scripts.ROW_SELECTOR % A, True)])
        self.assertEqual((page.keys(), page.menu, page.opened), ([], A, [A]),
                         "the menu stays open: a key would go into what the person is doing")
        self.assertFalse(page.chats[A]["unread"])

    def test_before_escape_no_key_is_pressed(self):
        closing = {"a menu without the item": dict(menu="bare"),
                   "a right click that failed": dict(fails=True),
                   "a menu that stays open after its item": dict(closes=False)}
        for name, how in closing.items():
            with self.subTest(name):
                self.clock = Clock()
                page = self.page(chat(A, unread=True, mark="hand"), chat(B),
                                 menu=how.get("menu", "first"))
                page.closes = how.get("closes", True)
                if how.get("fails"):
                    page.answers["click"] = [BrowserError("failed")]
                page.shows = ("hidden", 2 if page.closes else 3)
                result = self.read(A, B, last={A: at(2)})
                self.assertEqual((result["shown"], result["reads"][0]["mark"]), (True, "lost"))
                self.assertEqual(page.names()[-1], "hidden")
                self.assertEqual((page.keys(), page.opened), ([], [A]))

    def test_a_tab_that_is_hidden_again_gets_its_mark_back_and_the_pass_ends_all_the_same(self):
        page = self.page(chat(A, views=[range(10, 15), range(6, 13)], unread=True, mark="hand"),
                         chat(B))
        page.answers["up"] = ["shown"]
        result = self.read(A, B, last={A: at(3)})
        self.assertEqual((result["shown"], page.opened), (True, [A]))
        self.assertEqual((result["reads"][0]["mark"], result["reads"][0]["complete"]),
                         ("restored", False))


class TheUnreadMark(Case):
    RIGHT = (scripts.ROW_SELECTOR % A, True)
    ITEM = (scripts.MARKED_ITEM, False)

    def test_a_mark_the_read_took_is_given_back_through_the_menu(self):
        page = self.page(chat(A, unread=True, mark="hand"), chat(B))
        found = self.one(A, last={A: at(2)})
        self.assertEqual((found["ok"], found["mark"]), (True, "restored"))
        self.assertEqual(found["messages"], FIVE)
        self.assertTrue(page.chats[A]["unread"])
        self.assertEqual(page.names(), READ + [
            "row", "row", "place", "hidden", "click", "frame", "item", "place", "hidden",
            "click", "frame", "row"])
        self.assertEqual(page.steps[-6:-4], [("item", "Mark as unread"), ("place", A)])
        self.assertEqual((page.clicks(), page.keys()), ([self.RIGHT, self.ITEM], []))
        self.assert_a_frame_follows_every_click_and_scroll()

    def test_a_chat_the_read_leaves_unread_is_left_alone(self):
        page = self.page(chat(A, unread=True))
        self.assertEqual(self.one(A, last={A: at(2)})["mark"], "")
        self.assertEqual(page.names(), READ + ["row", "frame", "row"])
        self.assertEqual(self.clock.slept, [0.25, 0.5])
        self.assertEqual(page.clicks(), [])

    def test_a_mark_that_is_drawn_as_taken_a_moment_late_is_given_back_too(self):
        page = self.page(chat(A, unread=True, mark="late"))
        self.assertEqual(self.one(A, last={A: at(2)})["mark"], "restored")
        self.assertTrue(page.chats[A]["unread"])
        self.assertEqual(page.names()[6:9], ["row", "frame", "row"])

    def test_a_frame_that_does_not_come_while_the_mark_is_looked_after_is_not_fatal(self):
        page = self.page(chat(A, unread=True, mark="late"))
        page.answers["frame"] = [None, None] + [BrowserError("deadline")] * 3
        self.assertEqual(self.one(A, last={A: at(2)})["mark"], "restored")

    def test_a_chat_that_the_click_saw_as_read_is_not_looked_at(self):
        page = self.page(chat(A, mark="hand"), chat(B, unread=True, mark="hand"))
        result = self.read(A, B, last={A: at(4), B: at(4)})
        self.assertEqual([entry["mark"] for entry in result["reads"]], ["", "restored"])
        self.assertEqual(page.names()[:6], READ)
        self.assertNotIn(("row", A), page.steps)

    def test_a_mark_set_after_the_look_at_the_list_is_given_back_too(self):
        page = self.page(chat(A, mark="hand"))
        listed, plan = page.rows(), self.plan(A, last={A: at(2)})
        page.chats[A]["unread"] = True      # the person marks the chat unread meanwhile
        found = teams.read(page, TAB, listed, plan, SINCE, self.clock)["reads"][0]
        self.assertEqual((found["mark"], found["messages"]), ("restored", FIVE))
        self.assertTrue(page.chats[A]["unread"])
        self.assertEqual(page.clicks(), [self.RIGHT, self.ITEM])

    def test_a_chat_the_person_read_before_its_turn_does_not_get_a_mark(self):
        page = self.page(chat(A, unread=True, mark="hand"))
        listed = page.rows()
        page.chats[A]["unread"] = False
        result = teams.read(page, TAB, listed, self.plan(A, last={A: at(4)}), SINCE, self.clock)
        self.assertEqual(result["reads"][0]["mark"], "")
        self.assertEqual((page.names(), page.clicks()), (READ, []))
        self.assertFalse(page.chats[A]["unread"])

    def test_a_click_whose_answer_was_lost_is_followed_by_the_care_for_the_mark(self):
        def page_whose_click_runs_out_of_time(*chats, **how):
            page = self.page(*chats, **how)
            usual = page._open

            def click_and_then_fail(cid):
                usual(cid)
                raise BrowserError("deadline")

            page._open = click_and_then_fail
            return page

        page = page_whose_click_runs_out_of_time(chat(A, unread=True, mark="hand"))
        self.assertEqual(self.one(A), {"id": A, "ok": False, "error": "deadline",
                                       "mark": "restored"})
        self.assertTrue(page.chats[A]["unread"])
        self.assertEqual(page.names(), ["open", "row", "row", "place", "hidden", "click",
                                        "frame", "item", "place", "hidden", "click", "frame",
                                        "row"])

        page_whose_click_runs_out_of_time(chat(A, unread=True, mark="hand"), menu="bare")
        self.assertEqual(self.one(A), {"id": A, "ok": False, "error": "deadline",
                                       "mark": "lost"})

        page = page_whose_click_runs_out_of_time(chat(A, unread=True))
        self.assertEqual(self.one(A), {"id": A, "ok": False, "error": "deadline"},
                         "a mark that stands is not worth a word")
        self.assertEqual(page.names(), ["open", "row", "frame", "row"])

    def test_a_click_that_failed_on_a_chat_the_list_drew_as_read_is_not_followed_up(self):
        page = self.page(chat(A, mark="hand"), chat(B))
        page.answers["open"] = [BrowserError("deadline")]
        result = self.read(A, B, last={B: at(4)})
        self.assertEqual(result["reads"][0], {"id": A, "ok": False, "error": "deadline"})
        self.assertEqual(page.names(), ["open"] + READ)
        self.assertTrue(result["reads"][1]["ok"], "the next chat is read all the same")

    def test_a_menu_without_the_item_is_closed_with_escape_and_the_mark_is_lost(self):
        page = self.page(chat(A, unread=True, mark="hand"), menu="bare")
        found = self.one(A, last={A: at(2)})
        self.assertEqual((found["ok"], found["mark"]), (True, "lost"))
        self.assertEqual(found["messages"], FIVE)
        self.assertEqual((page.clicks(), page.keys()), ([self.RIGHT], ["Escape"]))
        self.assertIsNone(page.menu)
        self.assertEqual(page.names()[-5:], ["click", "frame", "item", "hidden", "key"])

    def test_a_menu_that_opens_at_the_second_right_click_is_used(self):
        page = self.page(chat(A, unread=True, mark="hand"), menu="second")
        self.assertEqual(self.one(A, last={A: at(2)})["mark"], "restored")
        self.assertEqual(page.clicks(), [self.RIGHT, self.RIGHT, self.ITEM])
        before_a_right_click = ["row", "place", "hidden", "click"]
        self.assertEqual(page.names()[7:21], before_a_right_click + ["frame", "item"] * 5)
        self.assertEqual(page.names()[21:25], before_a_right_click,
                         "the menu and the row's place are looked at anew")
        self.assertEqual(self.clock.slept, [0.25] + [0.4] * 5)
        self.assert_a_frame_follows_every_click_and_scroll()

    def test_a_menu_that_is_open_before_the_right_click_is_not_taken_for_the_chats(self):
        # Another chat's menu is open, and the right click opens none.
        page = self.page(chat(A, unread=True, mark="hand"), chat(B), menu="never")
        page.menu = B
        self.assertEqual(self.one(A, last={A: at(2)})["mark"], "lost")
        self.assertEqual((page.clicks(), page.keys()), ([], []))
        self.assertEqual(page.names(), READ + ["row", "row"])
        self.assertFalse(page.chats[B]["unread"], "the other chat was not marked")

    def test_a_row_that_moved_between_the_right_click_and_the_menu_loses_the_mark(self):
        page = self.page(chat(A, unread=True, mark="hand"), chat(B))
        page.moves = True
        found = self.one(A, last={A: at(2)})
        self.assertEqual((found["ok"], found["mark"]), (True, "lost"))
        self.assertEqual((page.clicks(), page.keys()), ([self.RIGHT], ["Escape"]))
        self.assertEqual(page.names()[-6:], ["click", "frame", "item", "place", "hidden", "key"])
        self.assertIsNone(page.menu)
        self.assertFalse(page.chats[A]["unread"])

    def test_a_row_without_a_place_is_not_clicked_and_one_that_went_gets_no_item_clicked(self):
        cases = {"no row when the menu is looked for": ({"row": [None, NOTHING]}, [], []),
                 "no place before the right click": ({"place": [NOTHING]}, [], []),
                 "no place when the item is found": ({"place": [None, NOTHING]},
                                                     [self.RIGHT], ["Escape"])}
        for name, (answers, clicks, keys) in cases.items():
            with self.subTest(name):
                self.clock = Clock()
                page = self.page(chat(A, unread=True, mark="hand"))
                page.answers.update(answers)
                self.assertEqual(self.one(A, last={A: at(2)})["mark"], "lost")
                self.assertEqual((page.clicks(), page.keys()), (clicks, keys))

    def test_a_menu_that_never_opens_is_given_up_after_two_right_clicks(self):
        page = self.page(chat(A, unread=True, mark="hand"), menu="never")
        self.assertEqual(self.one(A, last={A: at(2)})["mark"], "lost")
        self.assertEqual((page.clicks(), page.keys()), ([self.RIGHT, self.RIGHT], ["Escape"]))
        self.assertEqual(page.names().count("item"), 10)
        self.assertEqual(self.clock.slept, [0.25] + [0.4] * 10)

    def test_an_item_that_does_not_mark_the_chat_is_a_lost_mark(self):
        page = self.page(chat(A, unread=True, mark="hand"))
        page.sticks = False
        self.assertEqual(self.one(A, last={A: at(2)})["mark"], "lost")
        self.assertEqual(page.names()[-21:], ["click"] + ["frame", "row"] * 10)
        self.assertEqual(self.clock.slept, [0.25] + [0.5] * 10)
        self.assertEqual(page.keys(), [], "the menu has closed by itself")

    def test_a_menu_that_stays_open_after_its_item_is_closed_with_escape(self):
        page = self.page(chat(A, unread=True, mark="hand"))
        page.closes = False
        self.assertEqual(self.one(A, last={A: at(2)})["mark"], "lost")
        self.assertEqual((page.keys(), page.menu), (["Escape"], None))

    def test_a_click_that_fails_loses_the_mark_and_not_the_read(self):
        for clicks, pressed in (([BrowserError("failed")], 1), ([None, BrowserError("failed")], 2)):
            with self.subTest(pressed):
                self.clock = Clock()
                page = self.page(chat(A, unread=True, mark="hand"), chat(B))
                page.answers["click"] = clicks
                result = self.read(A, B, last={A: at(2), B: at(4)})
                self.assertEqual(result["reads"][0], {
                    "id": A, "ok": True, **UNKNOWN, "title": "Chat a", "complete": True,
                    "mark": "lost", "messages": FIVE})
                self.assertEqual((len(page.clicks()), page.keys()), (pressed, ["Escape"]))
                self.assertIsNone(page.menu)
                self.assertTrue(result["reads"][1]["ok"])

    def test_an_id_that_could_break_the_selector_is_never_put_into_one(self):
        page = self.page(chat(ODD, unread=True, mark="hand"))
        found = self.one(ODD, last={ODD: at(2)})
        self.assertEqual((found["ok"], found["mark"]), (True, "lost"))
        self.assertEqual((page.clicks(), page.keys()), ([], []))
        self.assertEqual(page.names(), READ + ["row"])

    def test_a_row_that_is_gone_after_the_read_is_a_lost_mark(self):
        page = self.page(chat(A, unread=True, mark="hand"))
        usual = page._messages

        def messages_and_then_the_row_goes(asked):
            found = usual(asked)
            del page.chats[A]
            return found

        page._messages = messages_and_then_the_row_goes
        self.assertEqual(self.one(A, last={A: at(2)})["mark"], "lost")
        self.assertEqual(page.clicks(), [])

    def test_a_read_that_failed_after_its_click_still_has_its_mark_given_back(self):
        page = self.page(chat(A, unread=True, mark="hand", frames=3))
        self.assertEqual(self.one(A), {"id": A, "ok": False, "error": "not_open",
                                       "mark": "restored"})
        self.assertEqual(page.clicks(), [self.RIGHT, self.ITEM])
        page = self.page(chat(A, unread=True, mark="hand", frames=3), menu="bare")
        self.assertEqual(self.one(A), {"id": A, "ok": False, "error": "not_open",
                                       "mark": "lost"})
        page = self.page(chat(A, unread=True, frames=3))
        self.assertEqual(self.one(A), {"id": A, "ok": False, "error": "not_open"},
                         "a mark that stands is not worth a word")

    def test_a_fault_of_the_browser_while_the_row_is_looked_at_afterward_is_a_lost_mark(self):
        page = self.page(chat(A, unread=True, mark="hand"))
        page.answers["row"] = [BrowserError("deadline")]
        found = self.one(A, last={A: at(2)})
        self.assertEqual((found["ok"], found["mark"], found["messages"]), (True, "lost", FIVE))


class OnThePage(unittest.TestCase):
    """Whole reads of the page that stands in for Teams, in a headless Chrome."""

    @classmethod
    def setUpClass(cls):
        program = reader_chrome.find()
        if not program:
            raise unittest.SkipTest(reader_chrome.MISSING)
        cls.chrome = reader_chrome.Chrome(program)
        cls.addClassCleanup(cls.chrome.close)

    def setUp(self):
        self.clock = Clock()

    def read(self, *ids, last=None, since=fixture.BASE - 1, listed=None, hidden=True,
             between=None, **options):
        """Show a fresh copy of the page, look at its list and read the chats `ids`.
        `between` is called after the look at the list and before the read."""
        self.chrome.show(fixture.page(listed, **options), hidden=hidden)
        self.seen = teams.look(self.chrome, TAB)
        if between:
            between()
        known = {entry["id"]: {"index": entry["index"], "section": entry["section"],
                               "unread": entry["unread"], "age": 10,
                               "last": (last or {}).get(entry["id"], "")}
                 for entry in self.seen["rows"]}
        plan = {"known": known, "force": list(ids),
                "limits": {"reads": 5, "rotation": 3, "seconds": 40}}
        return teams.read(self.chrome, TAB, self.seen["rows"], plan, since, self.clock)

    def in_page(self, script, argument=None):
        return self.chrome.evaluate(TAB, script, argument)

    def test_look_draws_a_frame_and_gives_the_list_and_what_the_page_is(self):
        self.chrome.show(fixture.page())
        seen = teams.look(self.chrome, TAB)
        self.assertEqual([entry["id"] for entry in seen["rows"]],
                         [fixture.RELEASE, fixture.ADA, fixture.BEN, fixture.SYNC, fixture.BUDGET])
        self.assertEqual([entry["unread"] for entry in seen["rows"]],
                         [True, True, False, False, False])
        self.assertEqual((seen["visibility"], seen["title"], seen["host"]),
                         ("hidden", "Chat | Teams stand-in",
                          self.chrome.address.removeprefix("http://")))

    def test_three_chats_are_read_and_the_one_mark_the_read_took_is_given_back(self):
        result = self.read(fixture.RELEASE, fixture.ADA, fixture.BEN,
                           last={fixture.RELEASE: fixture.at(8), fixture.ADA: fixture.at(1),
                                 fixture.BEN: fixture.at(20)})
        self.assertEqual(result["list"], [{**entry, **teams.about(entry["id"])}
                                          for entry in self.seen["rows"]])
        self.assertEqual(result["shown"], False)
        release, ada, ben = result["reads"]

        self.assertEqual({key: release[key] for key in ("id", "ok", "title", "complete", "mark")},
                         {"id": fixture.RELEASE, "ok": True, "title": "Release planning",
                          "complete": True, "mark": ""})
        self.assertEqual([entry["id"] for entry in release["messages"]],
                         [fixture.at(number) for number in (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 12)],
                         "the nine that are held are given again with the two new ones")
        self.assertEqual(release["messages"][-2:], [
            {"id": fixture.at(9), "author": "Ben Sample", "sent": int(fixture.at(9)),
             "text": "x" * 5999, "quote": "", "files": [], "images": 0, "context": False},
            {"id": fixture.at(12), "author": "Ada Example", "sent": int(fixture.at(12)),
             "text": "See you there.", "quote": "", "files": [], "images": 0,
             "context": False}])

        self.assertEqual((ada["mark"], [entry["id"] for entry in ada["messages"]]),
                         ("restored", [fixture.at(0), fixture.at(1), fixture.at(2)]))

        # The pane holds sixteen messages; the others come in four steps up.
        self.assertEqual((ben["complete"], ben["mark"]), (True, ""))
        self.assertEqual([entry["id"] for entry in ben["messages"]],
                         [fixture.at(number) for number in range(21, 60)])

        self.assertEqual(self.in_page("() => window.fixture.opened"),
                         [fixture.RELEASE, fixture.ADA, fixture.BEN])
        self.assertEqual(self.in_page("() => window.fixture.pressed"), ["Mark as unread"])
        self.chrome.frame(TAB)
        self.assertEqual([entry["unread"] for entry in teams.look(self.chrome, TAB)["rows"]],
                         [True, True, False, False, False], "the list is drawn as before")
        clicks = [step[1:] for step in self.chrome.log if step[0] == "click"]
        self.assertEqual(clicks, [(scripts.ROW_SELECTOR % fixture.ADA, True),
                                  (scripts.MARKED_ITEM, False)])
        self.assertEqual([step for step in self.chrome.log if step[0] == "key"], [])

    def test_a_mark_the_person_sets_after_the_look_at_the_list_is_given_back(self):
        def the_person_marks_the_chat():
            self.in_page("(id) => { window.fixture.mark(id); }", fixture.BEN)
            self.chrome.frame(TAB)

        result = self.read(fixture.BEN, last={fixture.BEN: fixture.at(59)},
                           between=the_person_marks_the_chat)
        self.assertEqual(self.seen["rows"][2]["unread"], False)
        self.assertEqual(result["reads"][0]["mark"], "restored")
        self.assertEqual(self.in_page("() => window.fixture.pressed"), ["Mark as unread"])
        self.chrome.frame(TAB)
        self.assertEqual(self.in_page(scripts.ROW, fixture.BEN)["unread"], True)

    def test_a_header_that_changes_before_the_pane_does_is_waited_out(self):
        result = self.read(fixture.ADA, fixture.BEN, last={fixture.BEN: fixture.at(55)},
                           open_frames=1, lag_frames=1)
        self.assertEqual([entry["id"] for entry in result["reads"][1]["messages"]],
                         [fixture.at(number) for number in range(44, 60)])

        # A pane that does not change in the frames a read asks for is not read at all.
        result = self.read(fixture.ADA, fixture.BEN, open_frames=1, lag_frames=2)
        self.assertEqual(len(result["reads"][0]["messages"]), 3)
        self.assertEqual(result["reads"][1],
                         {"id": fixture.BEN, "ok": False, "error": "not_open"},
                         "and no message of the chat read before is given as this chat's")

    def test_beside_a_second_message_pane_no_chat_is_read(self):
        result = self.read(fixture.ADA, side_pane=True)
        self.assertEqual(result["reads"], [{"id": fixture.ADA, "ok": False, "error": "panes",
                                            "mark": "restored"}])

    def test_a_message_shown_twice_on_the_page_is_read_as_the_pane_shows_it(self):
        ada = self.read(fixture.ADA, pinned=True)["reads"][0]
        self.assertEqual([(entry["id"], entry["author"], entry["text"], entry["files"])
                          for entry in ada["messages"]],
                         [(fixture.at(number), "Ada Example", f"Message {number}", [])
                          for number in range(3)])

    def test_an_edit_of_a_message_that_is_held_already_is_read(self):
        def the_author_edits_a_message():
            self.in_page("""(id) => {
                const chat = window.fixture.state.chats.find((entry) => entry.id === id);
                chat.messages[1].text = 'An edited message.';
            }""", fixture.ADA)

        result = self.read(fixture.ADA, last={fixture.ADA: fixture.at(2)},
                           between=the_author_edits_a_message)
        self.assertEqual([(entry["id"], entry["text"]) for entry in result["reads"][0]["messages"]],
                         [(fixture.at(0), "Message 0"), (fixture.at(1), "An edited message."),
                          (fixture.at(2), "Message 2")])

    def test_a_gap_that_eight_steps_do_not_close_is_said(self):
        listed = fixture.chats()
        listed[2]["messages"] = [fixture.message(number, "Ben Sample") for number in range(100)]
        ben = self.read(fixture.BEN, last={fixture.BEN: fixture.at(10)},
                        listed=listed)["reads"][0]
        self.assertEqual((ben["ok"], ben["complete"]), (True, False))
        self.assertEqual([entry["id"] for entry in ben["messages"]],
                         [fixture.at(number) for number in range(36, 100)])

    def test_a_first_read_gives_what_is_on_the_page_as_context_and_stops_at_the_top(self):
        result = self.read(fixture.BEN, fixture.ADA, fixture.RELEASE,
                           since=int(fixture.at(50)))
        ben, ada, release = result["reads"]
        self.assertEqual([(entry["id"], entry["context"]) for entry in ben["messages"]],
                         [(fixture.at(number), number <= 50) for number in range(44, 60)])
        self.assertEqual(ben["complete"], True)
        self.assertEqual([entry["context"] for entry in ada["messages"]], [True] * 3)
        files = {entry["id"]: entry for entry in release["messages"]}[fixture.at(7)]
        self.assertEqual((files["files"], files["author"], files["text"]),
                         (["plan.pdf", "2 files", "diagram.png"], "Ben Sample",
                          "Here is the plan."))
        self.assertEqual(len(release["messages"]), 11)

        # A chat whose every message is work is read up to its top.
        ada = self.read(fixture.ADA)["reads"][0]
        self.assertEqual(([entry["context"] for entry in ada["messages"]], ada["complete"]),
                         ([False] * 3, True))

    def test_the_menu_that_opens_at_the_second_right_click_gives_the_mark_back(self):
        ada = self.read(fixture.ADA, last={fixture.ADA: fixture.at(2)}, menu="second")
        self.assertEqual(ada["reads"][0]["mark"], "restored")
        self.assertEqual(self.in_page("() => window.fixture.pressed"), ["Mark as unread"])

    def test_a_menu_without_the_item_is_closed_and_nothing_in_it_is_pressed(self):
        ada = self.read(fixture.ADA, last={fixture.ADA: fixture.at(2)}, menu="bare")
        self.assertEqual((ada["reads"][0]["ok"], ada["reads"][0]["mark"]), (True, "lost"))
        self.assertEqual(self.in_page("() => window.fixture.pressed"), [])
        self.assertEqual([step for step in self.chrome.log if step[0] == "key"],
                         [("key", "Escape")])
        self.chrome.frame(TAB)
        self.assertEqual(self.in_page(scripts.ROW, fixture.ADA), {"unread": False, "menu": False})

    def test_a_chat_whose_title_stands_in_a_button_is_not_opened_and_the_next_one_is(self):
        listed = fixture.chats()
        listed[1]["control"] = "button"
        result = self.read(fixture.ADA, fixture.RELEASE, listed=listed,
                           last={fixture.RELEASE: fixture.at(9)})
        self.assertEqual(result["reads"][0], {"id": fixture.ADA, "ok": False, "error": "unsure"})
        self.assertEqual([entry["id"] for entry in result["reads"][1]["messages"]][-2:],
                         [fixture.at(9), fixture.at(12)])
        self.assertEqual(self.in_page("() => window.fixture.opened"), [fixture.RELEASE])
        self.assertEqual(self.in_page("() => window.fixture.controls"), [])
        self.assertEqual(self.in_page(scripts.ROW, fixture.ADA)["unread"], True)

    def test_a_tab_that_comes_to_the_front_when_a_chat_has_opened_ends_the_pass_there(self):
        result = self.read(fixture.ADA, fixture.BEN, shown_when="opened")
        self.assertEqual((result["reads"], result["shown"]), ([], True))
        self.assertEqual(self.in_page("() => window.fixture.opened"), [fixture.ADA])
        self.assertEqual([step for step in self.chrome.log if step[0] in ("click", "key")], [])

    def test_a_tab_that_comes_to_the_front_while_older_messages_load_keeps_what_was_read(self):
        result = self.read(fixture.BEN, fixture.ADA, last={fixture.BEN: fixture.at(10)},
                           shown_when="older")
        self.assertEqual(result["shown"], True)
        self.assertEqual(len(result["reads"]), 1)
        ben = result["reads"][0]
        self.assertEqual((ben["ok"], ben["complete"], ben["mark"]), (True, False, ""))
        self.assertEqual([entry["id"] for entry in ben["messages"]],
                         [fixture.at(number) for number in range(38, 60)])
        self.assertEqual(self.in_page("() => window.fixture.opened"), [fixture.BEN])

    def test_a_tab_that_comes_to_the_front_with_the_menu_open_is_left_as_it_is(self):
        result = self.read(fixture.ADA, fixture.BEN, last={fixture.ADA: fixture.at(1)},
                           shown_when="menu")
        self.assertEqual(result["shown"], True)
        self.assertEqual([(entry["id"], entry["ok"], entry["mark"]) for entry in result["reads"]],
                         [(fixture.ADA, True, "lost")])
        self.assertEqual([entry["id"] for entry in result["reads"][0]["messages"]],
                         [fixture.at(0), fixture.at(1), fixture.at(2)])
        self.assertEqual(self.in_page("() => window.fixture.pressed"), [])
        self.assertEqual([step[1:] for step in self.chrome.log if step[0] in ("click", "key")],
                         [(scripts.ROW_SELECTOR % fixture.ADA, True)])
        self.assertEqual(self.in_page(scripts.ROW, fixture.ADA), {"unread": False, "menu": True})

    def test_a_list_that_moves_under_the_menu_loses_the_mark_and_the_menu_is_closed(self):
        result = self.read(fixture.ADA, last={fixture.ADA: fixture.at(2)}, moves=True)
        self.assertEqual((result["reads"][0]["ok"], result["reads"][0]["mark"]), (True, "lost"))
        self.assertEqual(self.in_page("() => window.fixture.pressed"), [])
        self.assertEqual([step[1:] for step in self.chrome.log if step[0] in ("click", "key")],
                         [(scripts.ROW_SELECTOR % fixture.ADA, True), ("Escape",)])
        self.chrome.frame(TAB)
        self.assertEqual(self.in_page(scripts.ROW, fixture.ADA), {"unread": False, "menu": False})

    def test_beside_a_menu_that_is_open_already_nothing_is_clicked_for_the_mark(self):
        result = self.read(fixture.ADA, last={fixture.ADA: fixture.at(2)}, other_menu=True)
        self.assertEqual((result["reads"][0]["ok"], result["reads"][0]["mark"]), (True, "lost"))
        self.assertEqual(self.in_page("() => window.fixture.pressed"), [])
        self.assertEqual([step for step in self.chrome.log if step[0] in ("click", "key")], [])

    def test_in_a_page_that_is_shown_nothing_is_opened(self):
        result = self.read(fixture.ADA, fixture.BEN, hidden=False)
        self.assertEqual(self.seen["visibility"], "visible")
        self.assertEqual((result["reads"], result["shown"]), ([], True))
        self.assertEqual(self.in_page("() => window.fixture.opened"), [])


if __name__ == "__main__":
    unittest.main()
