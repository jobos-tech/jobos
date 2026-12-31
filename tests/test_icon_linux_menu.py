"""The menu of JobOS's icon on a Linux desktop: what a panel gets of it, and what a click sends.

The face runs as a program on a bus of the tests' own (`tests/icon_linux_case.py`), and the test
asks it what the panels of the desktops ask.
"""

import subprocess
import sys
import unittest
from pathlib import Path

import jobos
from jobos import paths
from jobos.client import icon, icon_linux, pairing
from tests import icon_linux_case as case

PAUSES = (("For 5 minutes", "pause 300"), ("Until I resume", "pause"))
SAYS = "Whole recordings of five minutes go, here and on the server. It cannot be undone."

RECORDS = (
    ("JobOS records the screen and the sound.", ""),
    ("", ""),
    ("Pause", "", PAUSES),
    ("Delete the last minutes", "", ((SAYS, ""), ("Delete the last hour", "delete 1h"))),
    ("", ""),
    ("Open the page of today", "page"),
)
"""A menu with an item of every kind."""


class Menu(case.Faced):
    def setUp(self):
        super().setUp()
        self.desktop.own(case.WATCHER)
        self.start()

    def begin(self, menu=RECORDS):
        """Show a first menu, which the panel hears of with the icon."""
        self.show(menu=menu)
        [self.name] = self.desktop.called("RegisterStatusNotifierItem")

    def ask(self, method, kind, arguments):
        return self.desktop.ask(self.name, "/Menu", case.MENU, method, kind, arguments)

    def layout(self, number=0, depth=-1):
        """The number of the state of the menu, and what stands in it: `(number, properties, below)`
        for the item that was asked for."""
        def item(one):
            number, properties, below = one
            return number, properties, [item(each) for each in below]
        revision, found = self.ask("GetLayout", "(iias)", [number, depth, []])
        return revision, item(found)

    def numbers(self):
        """The number of each item by its text. Lines between groups are left out."""
        found = {}

        def look(one):
            number, properties, below = one
            if "label" in properties:
                found[properties["label"]] = number
            for each in below:
                look(each)
        look(self.layout()[1])
        return found


class WhatThePanelGets(Menu):
    def test_the_icon_is_a_menu_and_nothing_else(self):
        # A panel opens it with either button then. To another icon it gives the left one's click.
        self.begin()
        [found] = self.desktop.ask(self.name, "/StatusNotifierItem",
                                   "org.freedesktop.DBus.Properties", "GetAll", "(s)", [case.ITEM])
        self.assertEqual((found["ItemIsMenu"], found["Menu"]), (True, "/Menu"))
        [found] = self.desktop.ask(self.name, "/Menu", "org.freedesktop.DBus.Properties",
                                   "GetAll", "(s)", [case.MENU])
        self.assertEqual(found, {"Version": 3, "Status": "normal"})

    def test_the_whole_menu(self):
        def shape(one):
            _number, properties, below = one
            return properties, [shape(each) for each in below]

        def text(label, **more):
            return {"label": label, **more}, []

        def menu(label, *below):
            return {"label": label, "children-display": "submenu"}, list(below)

        line = {"type": "separator"}, []
        self.begin()
        self.assertEqual(shape(self.layout()[1]), ({"children-display": "submenu"}, [
            text("JobOS records the screen and the sound.", enabled=False),
            line,
            menu("Pause", text("For 5 minutes"), text("Until I resume")),
            menu("Delete the last minutes",
                 text("Whole recordings of five minutes go, here and on the server. It",
                      enabled=False),
                 text("cannot be undone.", enabled=False),
                 text("Delete the last hour")),
            line,
            text("Open the page of today")]))

    def test_a_panel_can_ask_for_one_level_at_a_time(self):
        self.begin()
        _, (_, _, whole) = self.layout()
        _, (number, _, first) = self.layout(depth=1)
        self.assertEqual(number, 0)
        self.assertEqual(first, [(number, properties, []) for number, properties, _ in whole])
        pause = whole[2]
        self.assertEqual(self.layout(pause[0], 1)[1], pause)
        self.assertEqual(self.layout(pause[0], 0)[1], (*pause[:2], []))

    def test_an_item_that_is_not_there_is_refused(self):
        self.begin()
        gone = self.numbers()["Open the page of today"]
        self.show(menu=RECORDS[:-1])
        for number in (gone, 99):
            with self.assertRaisesRegex(AssertionError, "no such item"):
                self.layout(number)
        self.assertEqual(self.layout()[1][0], 0)        # and the icon goes on

    def test_the_properties_of_some_items(self):
        self.begin()
        items = {number: properties for number, properties, _ in self.layout()[1][2]}
        wanted = list(items)[1:3]
        [found] = self.ask("GetGroupProperties", "(aias)", [[*wanted, 99], []])
        self.assertEqual([tuple(one) for one in found],
                         [(number, items[number]) for number in wanted])
        [found] = self.ask("GetGroupProperties", "(aias)", [[], []])
        self.assertEqual(len(found), 1 + 6 + 2 + 3)     # none named is all of them

    def test_an_underscore_in_a_name_is_one(self):
        # By the protocol a single one marks the letter by which a key chooses the item.
        self.begin([("Leave out my_app from now on", "leave-out my_app")])
        self.assertEqual(list(self.numbers()), ["Leave out my__app from now on"])

    def test_a_long_sentence_takes_several_lines_and_an_item_does_not(self):
        # A menu is as wide as its widest item, and a sentence can have 250 characters.
        words = "one two-three four " * 15
        self.begin([(words, ""), (words, "page"), (words, "", [("x", "pause")])])
        *lines, item, menu = [one["label"] for _, one, _ in self.layout()[1][2]]
        self.assertEqual((item, menu), (words, words))
        self.assertGreater(len(lines), 3)
        self.assertLessEqual(max(map(len, lines)), icon_linux.LINE_MOST)
        self.assertEqual(" ".join(lines), words.strip())

    def test_a_changed_menu_is_told_to_the_panel(self):
        self.begin()
        revision, _ = self.layout()
        self.show(menu=RECORDS)
        self.show("paused", menu=RECORDS)
        self.show("paused", menu=RECORDS[2:])
        told = self.desktop.signal("LayoutUpdated")
        now, (_, _, below) = self.layout()
        self.assertGreater(now, revision)
        self.assertEqual((told, len(below)), ([now, 0], 4))
        self.assertNotIn("LayoutUpdated", [name for name, _ in self.desktop.heard("signal")])


class WhatAClickSends(Menu):
    def event(self, number, what="clicked"):
        self.ask("Event", "(isvu)", f"({number}, '{what}', <0>, 1633048)")

    def group(self, *numbers):
        events = ", ".join(f"({number}, 'clicked', <0>, 1633048)" for number in numbers)
        return self.ask("EventGroup", "(a(isvu))", f"([{events}],)")

    def test_a_choice_arrives_by_event_and_by_eventgroup(self):
        # Xfce's panel knows the second alone.
        self.begin()
        numbers = self.numbers()
        self.event(numbers["For 5 minutes"])
        self.assertEqual(self.face.next("chosen"), "pause 300")
        self.assertEqual(self.group(numbers["Until I resume"], numbers["Open the page of today"]),
                         [[]])
        self.assertEqual([self.face.next("chosen"), self.face.next("chosen")], ["pause", "page"])

    def test_what_the_panel_gives_for_a_click_is_told_before_the_choice(self):
        """GNOME's extension gives it first. By it the desktop knows what the click opens."""
        self.begin()
        numbers = self.numbers()
        self.desktop.ask(self.name, "/StatusNotifierItem", case.ITEM, "ProvideXdgActivationToken",
                         "(s)", ["a-shell/JobOS/4711-0-here_TIME1633048"])
        self.event(numbers["Open the page of today"])
        self.assertEqual(self.face.next("chosen"), "page")
        self.assertEqual([line for line in self.face.kept if "token" in line],
                         [{"token": "a-shell/JobOS/4711-0-here_TIME1633048"}],
                         "it came before")

    def test_nothing_else_is_a_choice(self):
        self.begin()
        numbers = self.numbers()
        page = numbers["Open the page of today"]
        for what in ("opened", "hovered", "closed"):
            self.event(page, what)
        self.group(0, numbers["Pause"], numbers["JobOS records the screen and the sound."], 99, -1)
        self.event(page)
        self.assertEqual(self.face.next("chosen"), "page")
        self.assertEqual(self.face.end(), 0)
        self.assertEqual([line for line in self.face.rest() if "chosen" in line], [])

    def test_a_click_does_what_was_read_also_when_the_menu_has_changed_since(self):
        # A panel shows the menu of a moment ago for as long as it takes to fetch the new one. By
        # their places the click on "Delete the last 5 minutes" would delete an hour.
        self.begin([("Delete the last 5 minutes", "delete 5m"), ("Resume now", "resume")])
        before = self.numbers()
        self.show(menu=[("Delete the last hour", "delete 1h"), ("Start recording", "start"),
                        ("Resume now", "resume")])
        after = self.numbers()
        self.assertEqual(after["Resume now"], before["Resume now"])
        self.assertEqual(len({*before.values(), *after.values()}), 4)
        self.event(before["Delete the last 5 minutes"])
        self.assertEqual(self.face.next("chosen"), "delete 5m")
        self.show(menu=[("Delete the last 5 minutes", "delete 5m")])
        self.assertEqual(self.numbers(), {"Delete the last 5 minutes":
                                          before["Delete the last 5 minutes"]})

    def test_an_item_that_becomes_a_menu_is_another_item(self):
        # GNOME's panel fetches the properties of a number once, and would never open it.
        self.begin([("What is left out", "")])
        before = self.numbers()
        self.show(menu=[("What is left out", "", [("Record Signal again", "record a")])])
        self.assertNotEqual(self.numbers()["What is left out"], before["What is left out"])

    def test_items_that_look_the_same_have_numbers_of_their_own(self):
        # The application in front stands in the menu and in the one behind "What is left out".
        self.begin([("", ""), ("Record Signal again", "record a"), ("", ""),
                    ("Record Signal again", "record b"),
                    ("What is left out", "", [("Record Signal again", "record a"), ("", "")])])
        _, (_, _, below) = self.layout()
        numbers = [number for number, *_ in [*below, *below[-1][2]]]
        self.assertEqual(len(set(numbers)), 7)
        for at in (1, 3, 5):
            self.event(numbers[at])
        self.assertEqual([self.face.next("chosen") for _ in range(3)],
                         ["record a", "record b", "record a"])


class WhenItOpens(Menu):
    """The program behind the face makes the menu anew before the person reads it."""

    def opens(self, method, kind, arguments, menu):
        """The answer to a panel that opens the menu. What is shown on the word of the face is
        `menu`, and nothing for None."""
        self.desktop.tell(ask=[self.name, "/Menu", case.MENU, method, kind, arguments])
        self.assertEqual(self.face.next("chosen"), "open")
        if menu is not None:
            self.show(menu=menu)
        return self.desktop.answer()

    def test_the_menu_is_made_anew_before_a_panel_hears_that_it_can_show_it(self):
        self.begin()
        ways = (("AboutToShow", "(i)", [0], [False], [True]),
                ("AboutToShowGroup", "(ai)", [[0]], [[], []], [[0], []]))
        for number, (method, kind, words, same, changed) in enumerate(ways):
            with self.subTest(method):
                self.assertEqual(self.opens(method, kind, words, RECORDS[number:]), same)
                self.assertEqual(self.opens(method, kind, words, RECORDS[number + 1:]), changed)
                self.assertEqual(len(self.layout()[1][2]), 5 - number)
        self.assertEqual((self.face.end(), self.said()), (0, ""))

    def test_the_panel_waits_no_longer_than_until_something_has_come(self):
        self.begin()
        self.desktop.tell(ask=[self.name, "/Menu", case.MENU, "AboutToShow", "(i)", [0]])
        self.assertEqual(self.face.next("chosen"), "open")
        self.show(menu=RECORDS[1:])
        self.desktop.signal("LayoutUpdated")
        # The first question has its answer before a second one is asked.
        self.desktop.tell(ask=[self.name, "/Menu", case.MENU, "GetLayout", "(iias)", [0, 0, []]])
        self.assertEqual(self.desktop.answer(), [True])
        self.assertEqual(len(self.desktop.answer()), 2)

    def test_a_menu_opens_as_it_is_where_nothing_new_comes(self):
        self.begin()
        self.assertEqual(self.opens("AboutToShow", "(i)", [0], None), [False])
        self.assertEqual(self.opens("AboutToShowGroup", "(ai)", [[0]], None), [[], []])

    def test_a_menu_behind_an_item_opens_without_a_question(self):
        self.begin()
        pause = self.numbers()["Pause"]
        self.assertEqual(self.ask("AboutToShow", "(i)", [pause]), [False])
        self.assertEqual(self.ask("AboutToShowGroup", "(ai)", [[pause]]), [[], []])
        self.assertEqual(self.face.end(), 0)
        self.assertEqual([line for line in self.face.rest() if "chosen" in line], [])


class OfJobos(Menu):
    """The menu of `jobos client icon run`, which starts the face itself. The computer is one that
    is not paired, and all that JobOS has on it is in the test's directory."""

    def setUp(self):
        case.Faced.setUp(self)
        self.desktop.own(case.WATCHER)
        self.dirs, self.errors = paths._under(self.directory / "jobos"), self.directory / "errors"
        with open(self.errors, "wb") as errors:
            self.icon = subprocess.Popen(
                [sys.executable, "-P", "-B", "-m", "jobos", "client", "icon", "run"],
                cwd=self.directory, stdin=subprocess.DEVNULL, stderr=errors, env={
                    **self.env, "JOBOS_HOME": str(self.directory / "jobos"),
                    "PYTHONPATH": str(Path(jobos.__file__).resolve().parent.parent)})
        self.addCleanup(self.icon.wait)
        self.addCleanup(self.icon.kill)     # its face ends with its pipe
        [self.name] = self.desktop.called("RegisterStatusNotifierItem")

    def place(self):
        return icon.told(self.dirs).get("place")

    def test_what_is_clicked_in_the_panel_is_done(self):
        flag = pairing.paused_flag(self.dirs)
        numbers = self.numbers()
        self.assertEqual(min(numbers, key=numbers.get), "JobOS has stopped. Nothing is recorded.")
        self.assertFalse(flag.exists())
        self.ask("Event", "(isvu)", f"({numbers['Until I resume']}, 'clicked', <''>, 0)")
        self.until(flag.exists)

    def test_it_notes_whether_the_desktop_has_a_place_for_it_and_ends_when_it_is_told_to(self):
        self.until(lambda: self.place() is True)
        self.desktop.leave(case.WATCHER)
        self.until(lambda: self.place() is False)
        self.icon.terminate()
        self.assertEqual((self.icon.wait(case.SECONDS), self.errors.read_text()), (0, ""))
        self.assertEqual(icon.told(self.dirs), {})

    def test_nothing_of_it_stays_in_the_panel_when_its_process_is_killed(self):
        """The entry has systemd end that process alone, so the face has to end by itself."""
        self.icon.kill()
        self.until(lambda: self.desktop.ask(
            "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
            "NameHasOwner", "(s)", [self.name]) == [False])


del Menu        # it has no test of its own


if __name__ == "__main__":
    unittest.main()
