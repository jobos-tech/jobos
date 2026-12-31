"""The look at the windows of a GNOME desktop on Wayland, with a stand-in for its session bus."""

import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos import files
from jobos.client import leave_out
from jobos.client.recorder import front, front_gnome
from tests import x_stand_in
from tests.test_private_windows import EDGE, known

SCREEN = [(0, 0, 640, 480)]
PLACE = [100, 90, 300, 200]


def window(*apps, file=None, number=1, name="", title="a title", box=PLACE, shows=True,
           copied=False, front=False):
    """A window as the extension tells of it. `file` is the desktop file of its application."""
    return {"id": number, "apps": [*apps, file], "name": name or None, "title": title,
            "box": list(box), "shows": shows, "copied": copied, "front": front}


def told(*windows, **more):
    """The whole answer of the extension."""
    return json.dumps({"windows": windows, **more})


@unittest.skipUnless(sys.platform == "linux", "GNOME is a desktop of Linux")
class Case(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.dict(os.environ))
        self.bus = self.new_bus()
        self.desktop = front_gnome.Desktop()
        self.addCleanup(self.desktop.close)

    def new_bus(self):
        bus = x_stand_in.Bus()
        self.addCleanup(bus.close)
        ends = threading.Timer(20, bus.close)
        ends.start()
        self.addCleanup(ends.cancel)
        os.environ["DBUS_SESSION_BUS_ADDRESS"] = bus.address
        return bus

    def look(self, *windows, **more):
        self.bus.windows = told(*windows, **more)
        return self.desktop.look()

    def left_out(self, listed, *windows, screens=SCREEN):
        """Which of the applications `listed` is left out while these windows are there."""
        return [one.app for one in front.left_out(self.look(*windows), screens,
                                                  {"apps": listed, "titles": ()})]


class Windows(Case):
    def test_they_come_from_front_to_back_with_what_is_known_of_each(self):
        self.assertEqual(
            self.look(window("editor", number=7, name="Text Editor", title="a.txt", front=True),
                      window("files", number=8, box=(-5, 0, 20, 30))),
            [front.Window("editor", "Text Editor", "a.txt", tuple(PLACE), False, True),
             front.Window("files", "files", "a title", (-5, 0, 20, 30), False, False)])
        self.assertEqual(self.bus.asked, [("org.gnome.Shell", "/tech/jobos/Windows")])
        self.assertEqual(self.look(), [])
        self.assertEqual(len(self.bus.clients), 1)      # one connection for all looks

    def test_one_that_the_compositor_does_not_show_has_no_place(self):
        """It is minimized, on another workspace or wholly behind other windows. A command still
        names it."""
        [found] = self.look(window("vault", shows=False))
        self.assertEqual((found.app, found.box), ("vault", front_gnome.NOWHERE))
        self.assertEqual(self.left_out({"vault"}, window("vault", shows=False)), [])
        self.assertEqual(self.left_out({"vault"}, window("vault")), ["vault"])

    def test_no_window_hides_another_because_the_compositor_has_told_that_already(self):
        self.assertEqual(self.left_out({"vault"}, window("editor", box=(0, 0, 640, 480)),
                                       window("vault", number=2)), ["vault"])

    def test_one_beside_the_recorded_screen_is_not_left_out(self):
        there = window("vault", box=(700, 0, 300, 200))
        self.assertEqual(self.left_out({"vault"}, there), [])
        self.assertEqual(self.left_out({"vault"}, there, screens=[(640, 0, 640, 480)]), ["vault"])

    def test_a_copy_of_it_can_be_on_every_screen(self):
        """The overview draws a window where it likes, also a minimized one."""
        for screens in (SCREEN, [(-3000, -2000, 640, 480)], [(9000, 5000, 640, 480)]):
            self.assertEqual(self.left_out({"vault"}, window("vault", shows=False, copied=True),
                                           screens=screens), ["vault"])

    def test_every_row_has_the_number_of_its_window(self):
        """By it the judge tells two new windows of one browser from each other."""
        for _ in range(2):
            self.assertEqual([(row.app, row.number) for row in self.look(
                window("firefox", "org.mozilla.firefox", number=7), window("firefox", number=8))],
                [("org.mozilla.firefox", 7), ("firefox", 7), ("firefox", 8)])

    def test_a_window_is_new_for_a_second_whatever_becomes_of_it(self):
        now = time.monotonic()
        with mock.patch.object(front_gnome.time, "monotonic", side_effect=lambda: now):
            self.assertEqual([one.new for one in self.look(window("a", number=1))], [True])
            now += front.HOLD_SECONDS - 0.01
            self.assertEqual([one.new for one in self.look(window("a", number=1, shows=False),
                                                           window("a", number=2))], [True, True])
            now += 0.02
            self.assertEqual([one.new for one in self.look(window("a", number=1),
                                                           window("a", number=2))], [False, True])
            now += 5
            self.look()
            self.assertEqual([one.new for one in self.look(window("a", number=2))], [True])


class Names(Case):
    def apps(self, *apps, **known):
        return [(one.app, one.name, one.front) for one in self.look(window(*apps, **known))]

    def test_it_is_left_out_by_each_name_that_the_desktop_has_for_it(self):
        self.assertEqual(self.apps("one", "two", "three", name="One", front=True),
                         [("two", "One", False), ("three", "One", False), ("one", "One", True)])
        for listed in ("one", "two", "three"):
            self.assertEqual(self.left_out({listed}, window("one", "two", "three")), [listed])

    def test_a_name_that_says_the_same_is_there_once(self):
        self.assertEqual(self.apps("Code", "code", file="code.desktop", name="Code"),
                         [("Code", "Code", False)])

    def test_a_name_that_ends_as_a_desktop_file_does_is_whole(self):
        """That of Bitwarden's flatpak is `com.bitwarden.desktop`."""
        self.assertEqual(self.apps("a.desktop", file="a.desktop.desktop"),
                         [("a.desktop", "a.desktop", False)])
        self.assertEqual(self.apps("window:3", file="a.desktop"), [("a", "a", False)])

    def test_the_number_of_a_window_without_a_desktop_file_is_no_name(self):
        self.assertEqual(self.apps("tool", "window:12"), [("tool", "tool", False)])
        self.assertEqual(self.apps("window:12"), [("", "", False)])

    def test_a_window_of_which_nothing_is_said_is_there_without_a_name(self):
        nothing = {**window(), "title": None}
        without = {key: value for key, value in nothing.items() if key != "name"}
        for one in nothing, {**nothing, "name": ""}, without:
            self.bus.windows = told(one)
            self.assertEqual(self.desktop.look(),
                             [front.Window("", "", "", tuple(PLACE), False, False)])

    def test_a_listed_window_without_an_application_is_left_out(self):
        """By what its own class says. Its name in the desktop is empty."""
        self.assertEqual(self.left_out(["vault"], {**window("vault"), "name": ""}), ["vault"])

    def test_the_password_managers_of_jobos_s_own_list_are_found(self):
        """From a package of the system, from a snap and from a flatpak, as GNOME 48 on Debian 13
        and GNOME 50 on Ubuntu 26.04 name them: the class of the window, the sandbox and the
        desktop file. The last three are flatpaks by the name that their sandbox has at Flathub."""
        with mock.patch.object(leave_out, "SYSTEM", "linux"):
            listed = {one.app for one in leave_out._merged({"add": [], "remove": []}).brought}
        for *apps, file in (
                ("org.keepassxc.KeePassXC", None, "org.keepassxc.KeePassXC.desktop"),
                ("org.keepassxc.KeePassXC", "keepassxc_keepassxc", "keepassxc_keepassxc.desktop"),
                ("keepassxc", "KeePassXC", None), ("Bitwarden", "bitwarden", None),
                ("bitwarden", None, "bitwarden.desktop"),
                ("bitwarden", "bitwarden_bitwarden", "bitwarden_bitwarden.desktop"),
                ("com.onepassword.OnePassword", None, "com.onepassword.OnePassword.desktop"),
                ("org.gnome.seahorse.Application", None, None),
                (None, "com.bitwarden.desktop", None), (None, "me.proton.Pass", None),
                (None, "io.enpass.Enpass", None)):
            self.assertEqual(len(self.left_out(listed, window(*apps, file=file))), 1, apps)

    def test_a_private_window_is_known_wherever_the_browser_comes_from(self):
        """Ubuntu has Firefox as a snap, and its windows have the name of that alone."""
        listed = {"apps": (), "titles": (), "private": known("linux")}
        for browser, *apps in (("Firefox", "firefox-esr", None),
                               ("Firefox", "firefox_firefox", "firefox_firefox"),
                               ("Firefox", "org.mozilla.firefox", "org.mozilla.firefox"),
                               ("Edge", "com.microsoft.Edge", "com.microsoft.Edge"),
                               ("Edge", "microsoft-edge", None)):
            ordinary, private = {
                "Firefox": ("Welcome to Firefox \u2014 Mozilla Firefox",
                            "Example Domain \u2014 Mozilla Firefox Private Browsing"),
                "Edge": (f"Example Domain - Profile 1 - {EDGE}",
                         f"Example Domain - [InPrivate] - {EDGE}")}[browser]
            for title, count in ((ordinary, 0), (private, 1)):
                with self.subTest(apps=apps, title=title):
                    found = front.left_out(self.look(window(*apps, title=title)), SCREEN, listed)
                    self.assertEqual(len(found), count)


class Menus(Case):
    """A menu or a tip of a browser, of which the extension tells as of every window. It has no
    title, and by that it would be a new window whose browser has yet to say what it is."""

    FIREFOX = ["org.mozilla.firefox"] * 2 + [None] * 2
    FILE = "org.mozilla.firefox.desktop"

    def setUp(self):
        super().setUp()
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        files.write_json(Path(directory.name, "list.json"),
                         {"apps": [], "titles": [], "private": known("linux")})
        self.now = 1000.0
        self.enterContext(mock.patch.object(front_gnome.time, "monotonic", lambda: self.now))
        with mock.patch.object(front.threading, "Thread"):
            self.judge = front.Judge(self.desktop.look, SCREEN, Path(directory.name),
                                     lambda: self.now, gone_seconds=front_gnome.GONE_SECONDS)

    def browser(self, title):
        return window(*self.FIREFOX, *self.FIREFOX, file=self.FILE, number=1, title=title)

    def menu(self, own=(None,) * 4):
        """One of that window. The desktop has its names from the window, and from the sandbox."""
        return window(*own, *self.FIREFOX, file=self.FILE, number=2, title=None)

    def after(self, seconds, *windows):
        """Whether a picture may be written and whether it waits, so much later and with these."""
        self.now += seconds
        self.bus.windows = told(*windows)
        return self.judge.allows(1000.0), self.judge.holds()

    WRITTEN, WAITS, LEFT_OUT = (True, False), (True, True), (False, False)

    def test_no_picture_waits_for_one_or_for_the_end_of_it(self):
        there = self.browser("Shelves \u2014 Mozilla Firefox")
        self.assertEqual(self.after(0, there), self.WRITTEN)
        for own in ((None,) * 4, (None, None, None, "org.mozilla.firefox")):
            for windows in ([self.menu(own), there], [there], [there], [there]):
                self.assertEqual(self.after(0.25, *windows), self.WRITTEN)
        self.assertFalse(self.judge.missed(1000.0))

    def test_that_of_a_private_window_is_left_out_with_it(self):
        private = self.browser("Shelves \u2014 Mozilla Firefox Private Browsing")
        for windows in ([private], [self.menu(), private], [private], [self.menu(), private]):
            self.assertEqual(self.after(0.25, *windows), self.LEFT_OUT)

    def test_that_of_a_window_that_has_said_nothing_yet_waits_for_as_long_as_that_one(self):
        self.assertEqual(self.after(0, self.browser("Mozilla Firefox")), self.WAITS)
        for title, said in (("Mozilla Firefox", self.WAITS),
                            ("Shelves \u2014 Mozilla Firefox", self.WRITTEN)):
            self.assertEqual(self.after(0.125, self.menu(), self.browser(title)), said)

    def test_a_window_of_its_own_is_none(self):
        """It has a class, or nobody has one: neither it nor the window that it belongs to."""
        for apps in ([*self.FIREFOX, *self.FIREFOX], [None, "firefox", None, None, *self.FIREFOX],
                     [None] * 8):
            with self.subTest(apps):
                self.look()
                self.assertTrue(front.undecided(self.look(window(
                    *apps, file=self.FILE, title=None)), SCREEN, self.judge.listed))


class Idle(Case):
    """How long nobody has touched a key or the mouse comes with each look."""

    def test_it_is_that_of_the_last_look(self):
        self.assertIsNone(self.desktop.idle)
        for seconds in (0, 12.5, 7200):
            self.look(window("editor"), idle=seconds)
            self.assertEqual(self.desktop.idle, seconds)

    def test_without_it_nobody_knows(self):
        for more in ({}, {"idle": None}, {"idle": "long"}, {"idle": [3]}):
            with self.subTest(more):
                self.look(idle=3)
                self.look(window("editor"), **more)
                self.assertIsNone(self.desktop.idle)

    def test_a_look_that_fails_does_not_leave_the_one_before_it(self):
        self.look(idle=3)
        for said in (OSError("it broke"), told("x", idle=4)):
            self.bus.windows = said
            self.assertRaises(OSError, self.desktop.look)
            self.assertIsNone(self.desktop.idle)
            self.look(idle=3)


class Named(Case):
    """The windows for which the extension looks whether one in front hides them."""

    VAULT, EDITOR = window("vault", "org.example.Vault", number=5), window("editor", number=6)

    def asked(self, *windows, of=("vault",)):
        """What a look asks while these windows are there, if those applications matter: for each
        question the numbers of the windows that it names, and None for the plain list."""
        self.bus.asked.clear()
        self.bus.windows = told(*windows)
        found = self.desktop.look(lambda row: row.app in of)
        self.assertEqual({row.number for row in found}, {one["id"] for one in windows})
        self.assertEqual({one[:2] for one in self.bus.asked},
                         {("org.gnome.Shell", "/tech/jobos/Windows")})
        return [json.loads(one[2]) if len(one) > 2 else None for one in self.bus.asked]

    def test_none_is_named_where_none_matters(self):
        self.assertEqual(self.asked(self.EDITOR), [None])
        self.assertEqual(self.asked(self.EDITOR, self.VAULT, of=()), [None])
        self.look(self.VAULT)       # and where nobody says what matters
        self.assertEqual(len(self.bus.asked), 2)

    def test_one_that_matters_is_named_in_the_same_look_and_asked_for_once_from_then_on(self):
        self.assertEqual(self.asked(self.EDITOR, self.VAULT), [None, [5]])
        self.assertEqual(self.asked(self.EDITOR, self.VAULT), [[5]])
        second = window("vault", number=7)
        self.assertEqual(self.asked(self.VAULT, second), [[5], [5, 7]])
        self.assertEqual(self.asked(self.VAULT, second), [[5, 7]])
        self.assertEqual(self.asked(second), [[5, 7]])
        self.assertEqual(self.asked(self.EDITOR), [[7]])        # that one has gone as well
        self.assertEqual(self.asked(self.EDITOR), [None])

    def test_every_name_of_it_counts(self):
        self.assertEqual(self.asked(self.VAULT, of=("org.example.Vault",)), [None, [5]])

    def test_the_answer_that_names_it_is_the_one_that_counts(self):
        """The first one has the word of the compositor alone."""
        answers = [told(window("vault", number=5), idle=1),
                   told(window("vault", number=5, shows=False), idle=2)]
        with mock.patch.object(self.desktop, "ask", lambda: json.loads(answers.pop(0))):
            [found] = self.desktop.look(lambda row: True)
        self.assertEqual((found.box, self.desktop.idle), (front_gnome.NOWHERE, 2))

    def test_the_extension_of_an_older_jobos_is_asked_for_the_plain_list(self):
        """It runs until the next login, and must not cost the person the list until then."""
        self.bus.older = True
        self.assertEqual(self.asked(self.VAULT), [None, [5], None])
        self.assertEqual(self.asked(self.VAULT), [[5], None])
        self.assertEqual(self.left_out({"vault"}, self.VAULT), ["vault"])

    def test_one_that_has_failed_is_known_for_that(self):
        self.asked(self.VAULT)
        self.bus.windows = OSError("it broke")
        with self.assertRaisesRegex(OSError, "it broke"):
            self.desktop.look(lambda row: True)
        self.assertIs(front_gnome.there(), False)


class NoAnswer(Case):
    def fails(self, there=None):
        """What a look says that fails. `there` is what this tells of the extension."""
        with self.assertRaises(OSError) as caught:
            self.desktop.look()
        self.assertIs(front_gnome.there(), there)
        return str(caught.exception)

    def test_an_extension_that_answers_is_there(self):
        self.bus.windows = told()
        self.assertTrue(front_gnome.there())

    def test_without_the_extension_the_look_says_so(self):
        self.assertEqual(self.fails(there=False), front_gnome.ABSENT + ": No such object")
        self.bus.windows = told()       # it can come later, with the next login
        self.assertEqual(self.desktop.look(), [])

    def test_without_a_session_bus_the_look_says_so(self):
        self.bus.close()
        self.assertIn(front_gnome.ABSENT, self.fails())
        self.new_bus().windows = told()
        self.assertEqual(self.desktop.look(), [])

    def test_a_connection_that_breaks_says_nothing_of_the_extension(self):
        with mock.patch.object(front_gnome.Bus, "answer", side_effect=[b"", OSError("gone")]):
            self.assertIsNone(front_gnome.there())

    def test_an_answer_that_cannot_be_read_is_none(self):
        for said in ("", "{", "7", "null", "[]", "{}", '{"windows": 7}', told("x"), told({}),
                     told({**window(), "box": [1]}), told({**window(), "box": None})):
            with self.subTest(said):
                self.bus.windows = said
                self.assertIn(front_gnome.ABSENT, self.fails())

    def test_a_shell_that_is_busy_gets_a_second_and_the_next_look_asks_anew(self):
        self.bus.windows, self.bus.silent = told(), True
        began = time.monotonic()
        self.assertRaises(OSError, self.desktop.look)
        self.assertTrue(0.9 < time.monotonic() - began < 5)
        self.assertIsNone(front_gnome.there())      # which says nothing of the extension
        self.bus.silent = False
        self.assertEqual(self.look(window("late"))[0].app, "late")
        self.assertEqual(len(self.bus.clients), 3)

    def test_two_threads_look_at_once(self):
        self.bus.windows = told(window("editor"))
        found = []
        threads = [threading.Thread(target=lambda: found.extend(
            self.desktop.look()[0].app for _ in range(60))) for _ in range(3)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(60)
        self.assertEqual((found, len(self.bus.clients)), (["editor"] * 180, 1))

    def test_the_connection_ends_with_the_look(self):
        self.look()
        self.desktop.close()
        self.assertTrue(self.bus.left())


class WithTheJudge(Case):
    """What the look cannot tell is left out, as on every system."""

    def setUp(self):
        super().setUp()
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        files.write_json(self.directory / "list.json", {"apps": ["vault"], "titles": []})

    def test_a_listed_window_and_an_extension_that_fails_both_hold_a_picture_back(self):
        self.bus.windows = told(window("editor"))
        judge = front.Judge(self.desktop.look, SCREEN, self.directory,
                            gone_seconds=front_gnome.GONE_SECONDS)
        self.addCleanup(judge.close)
        self.assertTrue(judge.allows(time.monotonic()))
        for said in (told(window("editor"), window("vault")), OSError("it broke")):
            self.bus.windows = said
            self.assertFalse(judge.allows(time.monotonic()))
            self.bus.windows = told(window("editor"))
            deadline = time.monotonic() + 10
            while not judge.allows(time.monotonic()) and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertTrue(judge.allows(time.monotonic()))

    def test_it_names_the_windows_by_which_a_picture_goes(self):
        self.bus.windows = told(window("editor", number=6), window("vault", number=5))
        with mock.patch.object(front.threading, "Thread"):
            judge = front.Judge(self.desktop.look, SCREEN, self.directory, closer=True,
                                gone_seconds=front_gnome.GONE_SECONDS)
        judge.see()
        self.assertEqual([one[2:] for one in self.bus.asked], [(), ("[5]",)])


if __name__ == "__main__":
    unittest.main()
