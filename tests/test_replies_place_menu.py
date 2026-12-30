"""The item of the icon's menu that says how many tasks are the person's, and what a click on it
does. The reader of the chats has kept the number (`jobos.client.reader.run.yours`). The program
that a click starts is held by `tests/test_icon_clicks.py`.
"""

import socket
import unittest
from unittest import mock

from jobos import files
from jobos.client import icon, icon_menu, pairing
from jobos.client.reader import run as reader
from tests import icon_case as case
from tests import test_icon_clicks as clicks
from tests.icon_case import NOW, drawn
from tests.test_icon_process import Shows
from tests.test_icon_watch import Clock

PAGE = "Open the page of today  [page]"
YOURS = "2 tasks of acme are yours  [tasks]"

ELSEWHERE = "The recordings go to office-server. Its page opens there with `jobos server page`."

WORDS = "Ada Example", "Can you send me the numbers?", "Budget round"


class Case(case.Computer):
    """A computer whose reader is switched on and has just had a plan of the server."""

    def setUp(self):
        super().setUp()
        reader.switch_on(self.dirs, ["User Name"])
        self.plan_says(2)
        self.menu = icon_menu.Menu(self.dirs, self.fail, clock=lambda: self.now,
                                   system=self.system)

    def plan_says(self, front, say=(), ago=5, **more):
        files.write_json(reader.status_file(self.dirs), {
            "front": front, "say": list(say), "front_at": int(self.now - ago), **more})

    def last(self, menu=None):
        """The last group of the menu, as text."""
        shown = self.menu.shown().menu if menu is None else menu
        return drawn(shown).rpartition("--------\n")[2]


class TheNumber(Case):
    def test_the_menu_has_a_number_and_no_word_of_a_chat(self):
        self.plan_says(2, [12], detail=" ".join(WORDS), what=WORDS[1], chats=list(WORDS))
        self.assertEqual(self.last(), f"{YOURS}\n{PAGE}")
        for word in WORDS:
            self.assertNotIn(word, drawn(self.menu.shown().menu))

    def test_one_task_is_one(self):
        self.plan_says(1)
        self.assertEqual(self.last(), f"1 task of acme is yours  [tasks]\n{PAGE}")

    def test_there_is_no_item_where_nothing_is_the_persons(self):
        without = {
            "none": lambda: self.plan_says(0, [12]),
            "a plan of eleven minutes ago": lambda: self.plan_says(2, ago=660),
            "an older server": lambda: files.write_json(reader.status_file(self.dirs), {"at": 7}),
            "no plan yet": lambda: reader.status_file(self.dirs).unlink(),
            "a reader that is switched off": lambda: (self.plan_says(2),
                                                      reader.switch_off(self.dirs)),
        }
        for what, comes in without.items():
            with self.subTest(what):
                comes()
                self.assertEqual(self.last(), PAGE)

    def test_on_another_computer_than_the_servers_it_is_a_line_without_a_click(self):
        (self.dirs.state / "server.json").unlink()
        self.pairs_with("http://office-server:8760")
        self.assertEqual(self.last(), "2 tasks of acme are yours. The page opens on office-server "
                                      f"with `jobos server page`.\n{ELSEWHERE}")
        self.plan_says(1)
        self.assertEqual(self.last(), "1 task of acme is yours. The page opens on office-server "
                                      f"with `jobos server page`.\n{ELSEWHERE}")
        self.plan_says(0)
        self.assertEqual(self.last(), ELSEWHERE)

    def test_where_no_page_opens_there_is_no_item(self):
        """The server of this computer does not run, or the computer is not paired."""
        (self.dirs.state / "server.json").unlink()
        self.assertNotIn("acme", drawn(self.menu.shown().menu))
        self.a_server_runs()
        pairing.settings_file(self.dirs).unlink()
        self.assertNotIn("acme", drawn(self.menu.shown().menu))

    def test_the_icon_asks_no_server(self):
        with mock.patch.object(socket.socket, "connect", side_effect=AssertionError("asked")), \
                mock.patch.object(socket, "create_connection", side_effect=AssertionError("asked")):
            self.assertIn(YOURS, self.last())
            self.menu.choose("open")
            self.assertIn(YOURS, self.last())


class WhileItLiesOpen(Case):
    """A face sends `open` before the menu is seen. No face says that it was closed: Xfce's panel
    tells it nobody."""

    CHANGES = {
        "one more": lambda test: test.plan_says(3),
        "one left": lambda test: test.plan_says(1),
        "none": lambda test: test.plan_says(0),
        "no reader any more": lambda test: reader.switch_off(test.dirs),
    }

    def test_a_number_that_changes_leaves_the_menu_as_it_was_when_it_opened(self):
        self.menu.choose("open")
        opened = self.menu.shown()
        self.assertEqual(self.last(opened.menu), f"{YOURS}\n{PAGE}")
        for what, comes in self.CHANGES.items():
            with self.subTest(what):
                comes(self)
                self.assertEqual(self.menu.shown(), opened)
        self.menu.choose("open")
        self.assertEqual(self.last(), PAGE)
        reader.switch_on(self.dirs, ["User Name"])
        self.plan_says(4)
        self.assertEqual(self.last(), PAGE, "an item that comes moves the others as well")
        self.menu.choose("open")
        self.assertEqual(self.last(), f"4 tasks of acme are yours  [tasks]\n{PAGE}")

    def follows(self, front):
        """Whether the menu has the number of a plan that says it now."""
        self.plan_says(front)
        return self.last() == f"{front} tasks of acme are yours  [tasks]\n{PAGE}"

    def test_a_menu_that_is_closed_has_the_number_of_each_moment(self):
        """Xfce shows a menu that gets an item in the moment of its opening in the size that it had
        before, with that item behind an arrow. So the item has to be there before."""
        self.plan_says(0)
        self.assertEqual(self.last(), PAGE)
        self.assertTrue(self.follows(3))
        self.menu.choose("open")
        self.assertFalse(self.follows(4))
        self.menu.choose("pause 300")       # whatever is chosen closes the menu
        self.assertTrue(self.follows(5))

    def test_after_ten_minutes_it_does_not_lie_open_any_more(self):
        for passes, follows in ((0, False), (599, False), (600, True), (-1, True)):
            with self.subTest(passes=passes):
                self.now = NOW
                self.plan_says(2)
                self.menu.choose("open")
                self.now = NOW + passes
                self.assertEqual(self.follows(7), follows)

    def test_the_face_is_told_nothing_while_the_menu_is_open(self):
        """The whole way through the process: on Linux a panel draws an open menu anew with each
        `show` that has changed it."""
        self.front_is(ago=60)
        face = Shows()
        with mock.patch.object(icon, "_menu", lambda dirs, say: self.menu), \
                mock.patch.object(icon, "time", Clock(monotonic=lambda: face.now)), \
                mock.patch.object(icon, "_locked", lambda: True):
            made = icon.Icon(self.dirs, face)
            made.step()
            self.plan_says(3)
            face.keys = ["open"]
            made.step()
            made.step()
            given = [self.last(shown.menu) for shown in face.given]
            self.assertEqual(given[-1], f"3 tasks of acme are yours  [tasks]\n{PAGE}")
            for front in (4, 0, 1):
                self.plan_says(front)
                made.step()
                made.step()
            self.assertEqual(len(face.given), len(given))


class TheClick(clicks.Case):
    def setUp(self):
        super().setUp()
        reader.switch_on(self.dirs, ["User Name"])
        files.write_json(reader.status_file(self.dirs),
                         {"front": 2, "say": [], "front_at": int(NOW)})

    def test_it_starts_the_program_that_opens_the_page(self):
        self.click("2 tasks of acme are yours")
        self.assertEqual([one.command for one in self.started],
                         [["jobos.client.icon_menu", "tasks"]])
        self.started[-1].ends(1, err="jobos: the server does not answer\n")
        self.menu.shown()
        self.assertEqual(self.said, [("JobOS could not open the page",
                                      "The server does not answer.")])


if __name__ == "__main__":
    unittest.main()
