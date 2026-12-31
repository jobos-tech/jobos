"""The look at the windows of an X display, asked of an X server that draws nothing
(`x_stand_in`)."""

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
from jobos.client.recorder import front, linux
from jobos.client.recorder import front_x11 as X
from tests import x_stand_in
from tests.documents import read

OWN = json.loads(Path(front.__file__).with_name("password_managers.json").read_text("utf-8"))
SCREEN = 1920, 1080
FRAME = {"_NET_FRAME_EXTENTS": (5, 6, 29, 7)}       # left, right, top, bottom
GONE = {"_NET_WM_STATE": ("_NET_WM_STATE_HIDDEN",)}


@unittest.skipUnless(sys.platform == "linux", "an X display is looked at on Linux alone")
@x_stand_in.needs_xcb
class Case(unittest.TestCase):
    def setUp(self):
        self.server = x_stand_in.Server(*SCREEN)
        self.addCleanup(self.server.close)
        # A look that waits for more than comes is ended by this.
        ends = threading.Timer(20, self.server.close)
        ends.start()
        self.addCleanup(ends.cancel)
        # The session bus of the person who runs the tests is not asked for anything.
        self.enterContext(mock.patch.dict(os.environ, {
            "DISPLAY": self.server.name, "DBUS_SESSION_BUS_ADDRESS": "unix:path=/nowhere"}))

    def display(self):
        display = X.Display()
        self.addCleanup(display.close)
        return display

    def new_bus(self, **says):
        bus = x_stand_in.Bus()
        self.addCleanup(bus.close)
        ends = threading.Timer(20, bus.close)
        ends.start()
        self.addCleanup(ends.cancel)
        bus.says = says
        os.environ["DBUS_SESSION_BUS_ADDRESS"] = bus.address
        return bus

    def look(self):
        return self.display().look()

    def apps(self):
        """The applications of the windows in a look, from front to back, each window once."""
        return [one.window.app for one in self.display().windows()]

    def left_out(self, *listed):
        return [one.app for one in front.left_out(self.look(), [(0, 0, *SCREEN)],
                                                  {"apps": listed, "titles": ()})]


class TheDisplay(Case):
    def test_whether_the_library_is_there_that_opens_it(self):
        self.assertTrue(X.there())
        with mock.patch.object(X, "LIBRARY", "libxcb-that-nobody-has.so.1"):
            self.assertFalse(X.there())
            self.assertRaises(OSError, X.Display)

    def test_its_size_is_the_one_of_this_moment(self):
        display = self.display()
        self.assertEqual(display.size(), SCREEN)
        self.server.size = (1367, 769)
        self.assertEqual(display.size(), (1367, 769))

    def test_a_server_that_does_not_answer_is_an_error_that_names_the_display(self):
        with x_stand_in.nobody() as name, self.assertRaises(OSError) as caught:
            os.environ["DISPLAY"] = name
            X.Display()
        self.assertIn(name, str(caught.exception))

    def test_a_server_that_goes_away_is_an_error_and_ends_no_program(self):
        display, ended = self.display(), []

        def asks():
            for ask in (display.size, display.look):
                with self.assertRaises(OSError):
                    ask()
                ended.append(ask)
        self.server.close()
        thread = threading.Thread(target=asks, daemon=True)
        thread.start()
        thread.join(20)
        self.assertEqual(len(ended), 2)

    def test_a_question_that_the_server_refuses_has_no_answer(self):
        """As one about a window that has just gone. The answers behind it stay in their places."""
        window = self.server.add("vault", "Vault", box=(0, 0, 30, 20))
        gone, there, kind = self.display().ask([
            X.question(14, 0x7777), X.question(14, window), X.question(20, window, 67, 0, 0, 9)])
        self.assertIsNone(gone)
        self.assertEqual((X.extent(there), X.words(kind)), ((30, 20), ("", "Vault")))

    def test_the_screen_is_the_one_that_the_display_names(self):
        """An X server can have several, each with windows of its own, though few have today."""
        self.server.before = 0x90, 0x91
        os.environ["DISPLAY"] += ".2"
        self.assertEqual(self.display().size(), SCREEN)

    def test_two_threads_ask_at_once(self):
        """The look at the windows and the feeder's look at the size are made by two threads."""
        self.server.manage(self.server.add("vault", "Vault"))
        display, wrong, before = self.display(), [], len(self.server.asked)

        def sizes():
            wrong.extend(size for size in (display.size() for _ in range(300)) if size != SCREEN)

        def looks():
            wrong.extend(look for look in (display.look() for _ in range(100))
                         if [one.app for one in look] != ["Vault", ""])
        threads = [threading.Thread(target=one) for one in (sizes, looks, sizes)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(60)
        self.assertEqual(wrong, [])
        self.assertGreater(len(self.server.asked), before + 700)

    def test_what_nobody_asked_for_is_passed_over(self):
        self.server.manage(self.server.add("vault", "Vault"))
        self.server.events = True
        self.assertEqual(self.apps(), ["Vault"])


class TheLastTouch(Case):
    """For how long nobody has touched a key or the mouse, which the server counts."""

    def test_the_server_says_it_in_thousandths_of_a_second(self):
        """Also for longer than a number of 32 bits holds, which is 49.7 days."""
        self.server.counters = {"SERVERTIME": 7, "DEVICEIDLETIME 11": 1, "IDLETIME": 0, "X": 2}
        display = self.display()
        for value in (0, 40, 2500, 60000, 50 * 24 * 3600 * 1000):
            self.server.counters["IDLETIME"] = value
            self.assertEqual(display.idle(), value / 1000)

    def test_the_counter_is_looked_for_once(self):
        self.server.counters = {"SERVERTIME": 7, "IDLETIME": 40}
        display = self.display()
        display.idle()
        before = len(self.server.asked)
        self.assertEqual([display.idle() for _ in range(3)], [0.04] * 3)
        self.assertEqual(self.server.asked[before:], [x_stand_in.COUNTERS] * 3)

    def test_a_server_that_does_not_count_it_says_nothing(self):
        for counters in (None, {}, {"SERVERTIME": 7, "DEVICEIDLETIME 2": 40}):
            with self.subTest(counters=counters):
                self.server.counters = counters
                display = self.display()
                self.assertEqual([display.idle(), display.idle()], [None, None])
        self.server.counters = {"IDLETIME": 40}
        self.assertIsNone(display.idle(), "it is not asked for its list with every look")

    def test_a_counter_that_has_gone_says_nothing(self):
        self.server.counters = {"IDLETIME": 40}
        display = self.display()
        display.idle()
        self.server.counters = {}
        self.assertIsNone(display.idle())


class Windows(Case):
    def test_they_come_from_front_to_back_with_what_is_known_of_each(self):
        editor = self.server.add("mousepad", "Mousepad", box=(100, 200, 640, 480),
                                 holds={"_NET_WM_NAME": "caf\u00e9.txt - Mousepad", **FRAME})
        vault = self.server.add("vault", "Vault", box=(-40, 20, 300, 400))
        self.server.manage(editor, vault, _NET_ACTIVE_WINDOW=(editor, 0))
        self.assertEqual([one.window for one in self.display().windows()], [
            front.Window("Vault", "Vault", "", (-40, 20, 300, 400), False, False),
            front.Window("Mousepad", "Mousepad", "caf\u00e9.txt - Mousepad", (95, 171, 651, 516),
                         False, True)])

    def test_a_window_in_a_frame_is_where_the_display_shows_it(self):
        frame = self.server.add(box=(300, 100, 500, 400))
        self.server.manage(self.server.add("vault", "Vault", within=frame,
                                           box=(305, 129, 489, 364), holds=FRAME))
        [window, _part] = self.look()
        self.assertEqual(window.box, (300, 100, 500, 400))

    def test_a_minimized_and_a_hidden_window_are_not_in_a_look(self):
        there = self.server.add("there", "There")
        minimized = self.server.add("small", "Small", drawn=False, holds=GONE)
        kept_drawn = self.server.add("still", "Still", holds=GONE)
        away = self.server.add("away", "Away", drawn=False, holds={"_NET_WM_DESKTOP": (1,)})
        frame = self.server.add(drawn=False)
        framed = self.server.add("framed", "Framed", within=frame)
        self.server.manage(there, minimized, kept_drawn, away, framed)
        self.assertEqual(self.apps(), ["There"])

    def test_a_window_of_another_desktop_that_stays_drawn_is_told_by_the_window_manager(self):
        """GNOME and KDE show one desktop on all screens. Others can show two at once, each on a
        screen of its own, and take away what is on none."""
        self.server.add("away", "Away", holds={"_NET_WM_DESKTOP": (1,)})
        self.server.add("here", "Here", holds={"_NET_WM_DESKTOP": (0,)})
        self.server.add("everywhere", "Everywhere", holds={"_NET_WM_DESKTOP": (0xFFFFFFFF,)})
        self.server.add("silent", "Silent")
        here = ["Silent", "Everywhere", "Here"]
        for name, found in (("i3", [*here, "Away"]), ("Xfwm4", [*here, "Away"]),
                            ("GNOME Shell", here), ("KWin", here), ("Mutter (Muffin)", here)):
            with self.subTest(name):
                self.server.windows = {number: one for number, one in self.server.windows.items()
                                       if one.holds.get("_NET_WM_NAME") is None}
                self.server.manage(*self.server.windows, name=name)
                self.assertEqual(self.apps(), found)

    def test_a_window_that_is_rolled_up_still_shows_its_title(self):
        """The window itself is taken away then, and its frame stays on its own desktop alone."""
        rolled = {"_NET_WM_STATE": ("_NET_WM_STATE_SHADED",)}
        here = self.server.add("here", "Here", drawn=False,
                               holds={**rolled, "_NET_WM_DESKTOP": (0,)})
        away = self.server.add("away", "Away", drawn=False,
                               holds={**rolled, "_NET_WM_DESKTOP": (1,)})
        small = self.server.add("small", "Small", drawn=False, holds={
            "_NET_WM_STATE": ("_NET_WM_STATE_SHADED", "_NET_WM_STATE_HIDDEN")})
        self.server.manage(here, away, small)
        self.assertEqual(self.apps(), ["Here"])

    def test_one_that_goes_between_two_questions_is_passed_over(self):
        there = self.server.add("there", "There")
        self.server.manage(there, 0x7777, self.server.add("vault", "Vault"))
        self.assertEqual(self.apps(), ["Vault", "There"])

    def test_the_panel_and_the_desktop_leave_the_last_window_in_front(self):
        kinds = {}
        for kind in ("DESKTOP", "DOCK", "NORMAL", "DIALOG"):
            kinds[kind] = self.server.add(kind.lower(), kind, holds={
                "_NET_WM_WINDOW_TYPE": ("_KDE_NET_WM_WINDOW_TYPE_OVERRIDE",
                                        f"_NET_WM_WINDOW_TYPE_{kind}")})
        self.server.manage(*kinds.values())
        for kind, ahead in (("DESKTOP", []), ("DOCK", []), ("NORMAL", ["NORMAL"]),
                            ("DIALOG", ["DIALOG"])):
            self.server.holds["_NET_ACTIVE_WINDOW"] = (kinds[kind],)
            self.assertEqual([one.app for one in self.look() if one.front], ahead, kind)

    def test_a_long_list_and_a_damaged_title_are_read(self):
        many = [self.server.add(f"one{number}", f"One{number}") for number in range(300)]
        self.server.windows[many[0]].holds["_NET_WM_NAME"] = b"a\xffb"
        self.server.manage(*many)
        found = self.display().windows()
        self.assertEqual([one.window.app for one in found],
                         [f"One{number}" for number in reversed(range(300))])
        self.assertEqual(found[-1].window.title, "a\ufffdb")

    def test_a_title_is_read_to_its_end(self):
        """There stands whether the window of a browser is a private one. A page can have a title of
        4096 letters, each of three bytes."""
        title = "\u4e00" * 4096 + " \u2014 Mozilla Firefox Private Browsing"
        self.server.manage(self.server.add("Navigator", "firefox",
                                           holds={"_NET_WM_NAME": title}))
        self.assertEqual(self.display().windows()[0].window.title, title)

    def test_every_row_has_the_number_of_its_window(self):
        """By it the judge tells two new windows of one browser from each other."""
        one, other = (self.server.add("Navigator", "firefox") for _ in range(2))
        self.server.manage(one, other)
        display = self.display()
        for _ in range(2):
            self.assertEqual([(row.app, row.number) for row in display.look() if row.app],
                             [("Navigator", other), ("firefox", other),
                              ("Navigator", one), ("firefox", one)])

    def test_a_window_is_new_for_a_second_whatever_becomes_of_it(self):
        """From the first look that knows it on, also where that is one that did not show it."""
        old = self.server.add("Navigator", "firefox", holds={"_NET_WM_NAME": "Mozilla Firefox"})
        small = self.server.add("Navigator", "firefox", drawn=False)
        self.server.manage(old, small)
        display, now = self.display(), [100.0]
        with mock.patch.object(X, "time", mock.Mock(monotonic=lambda: now[0])):
            def new():
                return [one.new for one in display.look() if one.app == "firefox"]
            self.assertEqual(new(), [True])
            now[0] += 0.99
            self.assertEqual(new(), [True])
            now[0] += 0.01
            self.assertEqual(new(), [False])
            self.server.windows[small].drawn = True
            self.assertEqual(new(), [False, False], "it was there all the time")
            self.server.manage(small)
            self.assertEqual(new(), [False])
            self.server.manage(small, old)
            self.assertEqual(new(), [True, False], "a number that was gone is that of another one")

    def test_no_window_is_open(self):
        """A list without a window is no missing list, and what is drawn beside it, as a tip, is not
        taken for a window."""
        self.server.add("tip", "Tip", popup=True)
        self.server.manage()
        self.assertEqual(self.look(), [])


class Names(Case):
    def test_an_application_is_known_by_either_word_of_its_class(self):
        self.server.manage(self.server.add("crx_vault", "Google-chrome"))
        for listed in ("crx_vault", "google-chrome"):
            self.assertEqual([one.lower() for one in self.left_out(listed)], [listed])
        self.assertEqual(self.left_out("chrome"), [])

    def test_a_password_manager_of_jobos_s_own_list_is_found_by_its_window(self):
        """The two words of each class stood so on the windows of KeePassXC 2.7.10 and Seahorse
        47.0.1, on Debian 13 with Xfce, and the last two on that of the Seahorse of Ubuntu 24.04."""
        for name, *words in (("KeePassXC", "keepassxc", "KeePassXC"),
                             ("Passwords and Keys", "org.gnome.seahorse.Application", "Seahorse"),
                             ("Passwords and Keys", "seahorse", "Seahorse")):
            with self.subTest(name):
                self.server.windows.clear()
                self.server.manage(self.server.add(*words))
                [listed] = [one["linux"] for one in OWN if one["name"] == name]
                self.assertTrue(self.left_out(*listed))

    def test_what_is_in_front_is_said_once(self):
        window = self.server.add("Navigator", "firefox")
        self.server.manage(window, _NET_ACTIVE_WINDOW=(window,))
        self.assertEqual([(one.app, one.name, one.front) for one in self.look() if one.app],
                         [("Navigator", "firefox", False), ("firefox", "firefox", True)])

    def test_a_program_from_a_snap_is_called_as_the_menu_calls_it(self):
        """Its windows can have the name of the desktop file for a class, which Snap makes of the
        snap and of the program. The list goes by both words of the class as ever."""
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(X, "SNAPS", Path(tmp)):
            X.name_of_a_snap.cache_clear()
            self.addCleanup(X.name_of_a_snap.cache_clear)
            Path(tmp, "firefox_firefox.desktop").write_text(
                "[Desktop Action new-window]\nName=New Window\n\n[Desktop Entry]\n"
                "X-SnapInstanceName=firefox\nVersion=1.0\nGenericName=Web Browser\n"
                "Name[de]=Feuerfuchs\nName = Firefox \nExec=/snap/bin/firefox %u\n\n"
                "[Desktop Action new-private-window]\nName=New Private Window\n", "utf-8")
            Path(tmp, "vault_vault.desktop").write_text(
                "[Desktop Entry]\nExec=vault\n[Desktop Action one]\nName=One\n", "utf-8")
            title = "Example \N{EM DASH} Mozilla Firefox Private Browsing"
            self.server.manage(
                self.server.add("vault_vault", "vault_vault"),
                self.server.add("away_away", "away_away"), self.server.add("up", "../up_up"),
                self.server.add("Navigator", "firefox_firefox", holds={"_NET_WM_NAME": title}))
            self.assertEqual(
                [(one.app, one.name) for one in self.look() if one.app],
                [("Navigator", "Firefox"), ("firefox_firefox", "Firefox"), ("up", "../up_up"),
                 ("../up_up", "../up_up"), ("away_away", "away_away"),
                 ("vault_vault", "vault_vault")])
            for word in ("navigator", "firefox_firefox"):
                [found] = front.left_out(self.look(), [(0, 0, *SCREEN)],
                                         {"apps": {word}, "titles": ()})
                self.assertEqual(front.called(found, {"apps": {word}}), "Firefox")
            private = {"apps": (), "titles": (), "private": {
                "firefox_firefox": {"ends": [" Private Browsing"], "first": []}}}
            [found] = front.left_out(self.look(), [(0, 0, *SCREEN)], private)
            self.assertEqual(front.called(found, private), "Firefox (private)")

    def test_the_file_of_a_snap_is_read_once_and_no_file_for_any_other_program(self):
        """A picture waits for each look."""
        read = []

        def patched(path, *_):
            read.append(path.name)
            raise FileNotFoundError(path)

        X.name_of_a_snap.cache_clear()
        self.addCleanup(X.name_of_a_snap.cache_clear)
        with mock.patch.object(X.Path, "read_text", patched):
            self.server.manage(self.server.add("Navigator", "firefox_firefox"),
                               self.server.add("Navigator", "firefox"),
                               self.server.add("up", "../up_up"))
            for _ in range(3):
                self.look()
        self.assertEqual(read, ["firefox_firefox.desktop"])

    def test_words_that_differ_in_capital_letters_alone_are_one(self):
        self.server.manage(self.server.add("keepassxc", "KeePassXC"))
        self.assertEqual([one.app for one in self.look()], ["KeePassXC", ""])

    def test_a_window_can_have_one_word_or_none(self):
        self.server.manage(self.server.add("vault", ""), self.server.add())
        self.assertEqual([one.window.app for one in self.display().windows()], ["", "vault"])


class TheFileManagerOnTheList(Case):
    """In MATE the desktop is a window of the file manager Caja. Like the panels it is in sight at
    every moment, and nobody can close it."""

    def setUp(self):
        super().setUp()
        self.behind = self.of_a_kind("DESKTOP", "desktop_window", "Caja", (0, 0, *SCREEN))
        self.panel = self.of_a_kind("DOCK", "mate-panel", "Mate-panel", (0, 1032, 1920, 48))
        self.server.manage()

    def of_a_kind(self, kind, *words):
        *words, box = words
        return self.server.add(*words, box=box, holds={
            "_NET_WM_NAME": "Example", "_NET_WM_WINDOW_TYPE": (f"_NET_WM_WINDOW_TYPE_{kind}",)})

    def left_out(self, *windows):
        self.server.holds["_NET_CLIENT_LIST_STACKING"] = self.behind, *windows, self.panel
        listed = {"apps": {"caja", "desktop_window", "mate-panel"}, "titles": ("example",)}
        return [one.name for one in front.left_out(self.look(), [(0, 0, *SCREEN)], listed)]

    def test_the_desktop_and_the_panels_are_recorded(self):
        """Neither word of the class and no word of the title names them."""
        self.assertEqual(self.left_out(), [])

    def test_a_window_with_files_is_left_out(self):
        files = self.of_a_kind("NORMAL", "caja", "Caja", (300, 200, 900, 600))
        self.assertEqual(self.left_out(files), ["Caja"])

    def test_one_that_is_wholly_behind_a_panel_is_not_seen(self):
        for top, found in ((1040, []), (1020, ["Caja"])):
            files = self.of_a_kind("NORMAL", "caja", "Caja", (300, top, 900, 40))
            self.assertEqual(self.left_out(files), found, top)


class Hides(Case):
    """Whether a password manager that lies behind a window, in the same place, can be seen."""

    def behind(self, box=(100, 100, 400, 300), **known):
        """Whether it can be seen behind a window in the place `box`."""
        self.server.windows.clear()
        vault = self.server.add("vault", "Vault", box=(100, 100, 400, 300), holds=FRAME)
        self.server.manage(vault, self.server.add("editor", "Editor", box=box, **known))
        return bool(self.left_out("vault"))

    def region(self, *numbers, **known):
        return self.behind(holds={"_NET_WM_OPAQUE_REGION": numbers, **FRAME}, **known)

    def test_a_window_without_transparency_hides_it_with_its_frame(self):
        self.assertFalse(self.behind(holds=FRAME))
        self.assertTrue(self.behind(), "without a frame the title of the other one can be seen")

    def test_one_with_transparency_hides_nothing_unless_it_says_which_part_does(self):
        self.assertTrue(self.behind(depth=32, holds=FRAME))
        self.assertTrue(self.region(depth=32))
        self.assertTrue(self.region(0, 0, 400, 299, depth=32))
        self.assertFalse(self.region(0, 0, 400, 300, depth=32))

    def test_what_a_window_says_of_its_parts_counts_before_its_pixels(self):
        self.assertTrue(self.region(0, 0, 400, 299))
        self.assertTrue(self.region(), "it says that no part does")

    def test_two_parts_hide_it_together(self):
        bare = {"box": (60, 60, 500, 400), "depth": 32}
        self.assertFalse(self.region(0, 0, 500, 200, 0, 200, 500, 200, **bare))
        self.assertTrue(self.region(0, 0, 500, 200, 0, 201, 500, 199, **bare))

    def test_a_part_hides_nothing_beside_its_window(self):
        """A program can be late with what it says, as while its window is made smaller."""
        small = {"box": (60, 60, 300, 200)}
        self.assertTrue(self.region(0, 0, 500, 400, **small))
        self.server.windows.clear()
        self.server.manage(self.server.add("editor", "Editor", box=(60, 60, 300, 200), holds={
            "_NET_WM_OPAQUE_REGION": (0, 0, 500, 90, 10, 95, 30, 400, 300, 0, 9, 9, 0, 200, 9, 9)}))
        self.assertEqual([one.box for one in self.look()],
                         [(60, 60, 300, 200), (60, 60, 300, 90), (70, 155, 30, 105)])

    def test_a_window_that_is_cut_to_a_shape_hides_nothing_in_its_holes(self):
        """As the frame around the whole screen that some programs draw while they share it."""
        edges = (0, 0, *SCREEN)
        frame = ((0, 0, 1920, 90), (0, 90, 10, 900), (1910, 90, 10, 900), (0, 990, 1920, 90))
        self.assertFalse(self.behind(edges))
        self.assertTrue(self.behind(edges, shape=frame))
        self.assertTrue(self.behind(edges, shape=()))
        self.assertFalse(self.behind(edges, shape=(*frame, (10, 90, 1900, 900))))
        # What it names is only true of what is there of it.
        named = {"_NET_WM_OPAQUE_REGION": edges}
        self.assertFalse(self.behind(edges, holds=named, depth=32))
        self.assertTrue(self.behind(edges, holds=named, depth=32, shape=frame))

    def test_a_window_of_many_pieces_costs_a_look_no_more_than_some(self):
        rows = tuple((0, number, 1920, 1) for number in range(1080))
        self.server.manage(self.server.add("clock", "Clock", box=(0, 0, *SCREEN), shape=rows))
        self.assertEqual([one.box for one in self.look()][1:], list(rows[:64]))

    def test_without_shapes_on_the_server_every_window_is_whole(self):
        self.server.shapes = False
        self.assertFalse(self.behind(holds=FRAME, shape=()))

    def test_a_window_that_is_drawn_as_see_through_hides_nothing(self):
        for opacity, seen in ((0xFFFFFFFF, False), (0xF0000000, True)):
            holds = {"_NET_WM_WINDOW_OPACITY": (opacity,), **FRAME}
            self.assertEqual(self.behind(holds=holds), seen)
            holds["_NET_WM_OPAQUE_REGION"] = (0, 0, 400, 300)
            self.assertEqual(self.behind(holds=holds), seen)

    def test_the_first_row_of_a_window_hides_none_of_its_second(self):
        self.server.manage(self.server.add("first", "Second"))
        self.assertEqual(self.left_out("second"), ["Second"])


class Kept(Case):
    """A window that is minimized, one on another desktop, and one that covers the whole display."""

    def setUp(self):
        super().setUp()
        self.kept = [
            self.server.add("vault", "Vault", drawn=False, holds=GONE),
            self.server.add("away", "Away", drawn=False, holds={"_NET_WM_DESKTOP": (1,)}),
            self.server.add("editor", "Editor", box=(0, 0, *SCREEN))]
        self.server.manage(*self.kept)


class InSmall(Kept):
    """While a desktop shows its windows in small, as for Alt+Tab."""

    def test_every_window_counts_as_shown_and_none_hides_another(self):
        """The classes are those of the switchers of Xfce, KDE and MATE."""
        for words in (("xfwm4", "Xfwm4"), ("kwin_x11", "kwin"), ("marco", "Marco")):
            with self.subTest(words):
                self.assertEqual(self.apps(), ["Editor"])
                switcher = self.server.add(*words, popup=True, box=(600, 300, 600, 300))
                self.assertEqual(self.look(), [
                    front.Window(app, app, "", (0, 0, *SCREEN), False, False)
                    for app in ("Editor", "Away", "Vault")])
                self.assertEqual(self.left_out("vault", "away"), ["Away", "Vault"])
                self.server.windows[switcher].drawn = False
                self.assertEqual(self.apps(), ["Editor"])

    def test_the_view_of_all_windows_on_kde_is_told_by_a_window_that_only_takes_the_mouse(self):
        """KDE draws that view itself and lays such a window over the whole screen meanwhile. On
        Cinnamon there always is one."""
        catcher = self.server.windows[self.server.add(popup=True, mouse_only=True)]
        for name, box, drawn, found in (
                ("KWin", (0, 0, *SCREEN), True, ["Editor", "Away", "Vault"]),
                ("KWin", (0, 0, *SCREEN), False, ["Editor"]),
                ("KWin", (0, 0, 36, 36), True, ["Editor"]),
                ("Mutter (Muffin)", (0, 0, *SCREEN), True, ["Editor"])):
            [own] = self.server.holds["_NET_SUPPORTING_WM_CHECK"]
            self.server.windows[own].holds["_NET_WM_NAME"] = name
            catcher.box, catcher.drawn = box, drawn
            self.assertEqual(self.apps(), found, (name, box, drawn))

    def test_a_window_of_that_class_that_nobody_sees_is_none(self):
        """MATE's window manager keeps one at (-200, -200) for as long as it runs."""
        width, height = SCREEN
        kept = self.server.windows[self.server.add("marco", "Marco", popup=True)]
        for box, found in (((-200, -200, 1, 1), ["Editor"]), ((-9, 40, 9, 9), ["Editor"]),
                           ((width, 40, 9, 9), ["Editor"]), ((40, height, 9, 9), ["Editor"]),
                           ((-8, 40, 9, 9), ["Editor", "Away", "Vault"]),
                           ((width - 1, height - 1, 9, 9), ["Editor", "Away", "Vault"])):
            kept.box = box
            self.assertEqual(self.apps(), found, box)

    def test_a_view_that_goes_before_it_is_asked_for_its_place_counts(self):
        """Its class was known by then."""
        self.server.add("marco", "Marco", popup=True)
        shown = self.display()
        ask, asked = shown.ask, []

        def goes(questions, *more):
            said = ask(questions, *more)
            asked.append(questions)
            return [*said[:-1], None] if len(asked) == 3 else said
        with mock.patch.object(shown, "ask", goes):
            self.assertEqual([one.window.app for one in shown.windows()],
                             ["Editor", "Away", "Vault"])

    def test_other_windows_beside_the_list_are_no_such_pictures(self):
        """A menu, one that only takes the mouse, and one that a window manager frames."""
        self.server.add("editor", "Editor", popup=True)
        self.server.add("xfwm4", "Xfwm4", popup=True, mouse_only=True)
        self.server.add("xfwm4", "Xfwm4")
        self.assertEqual(self.apps(), ["Editor"])


class ForAMoment(Kept):
    """A view that is there for less than the time between two looks, as with a short Alt+Tab. The
    look after it counts as one that was made while it was there, and the next one does not."""

    ALL, WITHOUT = ["Editor", "Away", "Vault"], ["Editor"]

    def setUp(self):
        super().setUp()
        self.shown = self.display()
        self.assertEqual(self.found(), self.WITHOUT)

    def found(self):
        return [one.window.app for one in self.shown.windows()]

    def called(self, name):
        """Have a window manager of this name."""
        [own] = self.server.holds["_NET_SUPPORTING_WM_CHECK"]
        self.server.windows[own].holds["_NET_WM_NAME"] = name

    def flash(self, *words, end=None, **known):
        """A window comes up and goes before the next look."""
        (end or self.server.end)(self.server.add(*words, **{"popup": True, **known}))

    def test_a_view_that_came_and_went_since_the_last_look_counts_once(self):
        """Xfce ends the window of its switcher with every Alt+Tab. Others take it off and keep
        it."""
        for words in (("xfwm4", "Xfwm4"), ("kwin_x11", "kwin"), ("marco", "Marco")):
            for end in (self.server.end, self.server.hide):
                with self.subTest(words, end=end.__name__):
                    self.flash(*words, end=end)
                    self.assertEqual(self.shown.look(), [
                        front.Window(app, app, "", (0, 0, *SCREEN), False, False)
                        for app in self.ALL])
                    self.assertEqual(self.found(), self.WITHOUT)

    def test_a_view_that_a_look_has_seen_does_not_count_again(self):
        switcher = self.server.add("xfwm4", "Xfwm4", popup=True)
        self.assertEqual(self.found(), self.ALL)
        self.assertEqual(self.found(), self.ALL)
        self.server.end(switcher)
        self.assertEqual(self.found(), self.WITHOUT)

    def test_one_that_comes_during_a_look_is_in_the_next(self):
        """The look has its first answers by then, and they know nothing of it."""
        ask, asked = self.shown.ask, []

        def comes(questions, *more):
            asked.append(questions)
            if len(asked) == 2:
                self.flash("xfwm4", "Xfwm4")
            return ask(questions, *more)
        with mock.patch.object(self.shown, "ask", comes):
            self.assertEqual(self.found(), self.WITHOUT)
        self.assertEqual(self.found(), self.ALL)
        self.assertEqual(self.found(), self.WITHOUT)

    def test_a_question_of_another_kind_in_between_loses_none(self):
        """The feeder asks for the size of the display from another thread."""
        self.flash("xfwm4", "Xfwm4", end=self.server.hide)
        self.assertEqual(self.shown.size(), SCREEN)
        self.assertEqual(self.found(), self.ALL)

    def test_a_window_that_went_too_soon_to_be_asked_counts_where_it_can_be_such_a_view(self):
        """Nobody can tell any more what it was. GNOME, Cinnamon and a desktop that shows no such
        pictures have none in a window, so there it was something else."""
        for name, found in (("Xfwm4", self.ALL), ("KWin", self.ALL),
                            ("Metacity (Marco)", self.ALL), ("GNOME Shell", self.WITHOUT),
                            ("Mutter (Muffin)", self.WITHOUT), ("Openbox", self.WITHOUT)):
            self.called(name)
            self.flash("editor", "Editor")
            self.assertEqual(self.found(), found, name)
            self.assertEqual(self.found(), self.WITHOUT, name)

    def ends_within(self, window):
        """`Display.ask`, but the window ends once a look knows its attributes and not its class,
        which is after the second time that it asks."""
        ask, asked = self.shown.ask, []

        def ends(questions, *more):
            said = ask(questions, *more)
            asked.append(questions)
            if len(asked) == 2:
                self.server.end(window)
            return said
        return ends

    def test_one_that_goes_between_the_questions_of_a_look_counts_as_well(self):
        tip = self.server.add("editor", "Editor", popup=True)
        with mock.patch.object(self.shown, "ask", self.ends_within(tip)):
            self.assertEqual(self.found(), self.ALL)
        self.assertNotIn(tip, self.server.windows)
        self.assertEqual(self.found(), self.WITHOUT)

    def test_one_that_a_look_has_asked_already_does_not_count_when_it_goes_during_the_next(self):
        """It was known not to be such a view."""
        tip = self.server.add("editor", "Editor", popup=True)
        self.assertEqual(self.found(), self.WITHOUT)
        with mock.patch.object(self.shown, "ask", self.ends_within(tip)):
            self.assertEqual(self.found(), self.WITHOUT)
        self.assertNotIn(tip, self.server.windows)

    def test_what_came_is_taken_while_no_other_thread_can_add_to_it(self):
        """The feeder asks for the size of the display while the judge looks, and the answer to that
        brings word of the windows as well."""
        taken, plain = [], vars(self.shown)

        class Watched(X.Display):
            @property
            def came(self):
                return plain["came"]

            @came.setter
            def came(self, value):
                taken.append(self.lock.locked())
                plain["came"] = value
        self.shown.__class__ = Watched
        self.flash("xfwm4", "Xfwm4")
        self.assertEqual((self.found(), self.found()), (self.ALL, self.WITHOUT))
        self.assertEqual(taken, [True, True])

    def test_a_tooltip_that_came_and_went_is_no_view(self):
        self.flash("editor", "Editor", end=self.server.hide)
        self.flash(end=self.server.hide)        # one without a class
        self.assertEqual(self.found(), self.WITHOUT)

    def test_a_window_that_somebody_opens_is_none(self):
        """The window manager puts a frame around it, and it can go at once."""
        self.flash("editor", "Editor", popup=False)
        self.flash("xfwm4", "Xfwm4", popup=False, end=self.server.hide)
        self.assertEqual(self.found(), self.WITHOUT)

    def test_the_view_of_all_windows_on_kde_is_a_window_that_only_takes_the_mouse(self):
        for name, box, found in (("KWin", (0, 0, *SCREEN), self.ALL),
                                 ("KWin", (0, 0, 36, 36), self.WITHOUT),
                                 ("Mutter (Muffin)", (0, 0, *SCREEN), self.WITHOUT)):
            self.called(name)
            self.flash(box=box, mouse_only=True, end=self.server.hide)
            self.assertEqual(self.found(), found, (name, box))
            self.assertEqual(self.found(), self.WITHOUT)
            # A window that is drawn is told by its class alone, however large it is.
            self.flash("editor", "Editor", box=box, end=self.server.hide)
            self.assertEqual(self.found(), self.WITHOUT)

    def test_the_window_of_a_window_manager_that_starts_is_none(self):
        """It has one of its own from then on, of the same class as its switcher, and that counts
        nowhere, also where it can be seen."""
        [own] = self.server.holds["_NET_SUPPORTING_WM_CHECK"]
        window = self.server.windows.pop(own)
        self.assertEqual(self.found(), self.WITHOUT)
        new = self.server.add("xfwm4", "Xfwm4", popup=True, box=(9, 9, 5, 5), holds=window.holds)
        for holds in (self.server.holds, self.server.windows[new].holds):
            holds["_NET_SUPPORTING_WM_CHECK"] = (new,)
        self.assertEqual(self.found(), self.WITHOUT)

    def test_nobody_is_told_of_the_windows_before_the_first_look(self):
        """A program that asks for the size of the display alone reads nothing in between, and the
        X server would keep all of that for it."""
        display = self.display()
        display.size()
        self.assertEqual(len(self.server.hearing), 1)
        before = len(self.server.asked)
        display.windows()
        display.windows()
        self.assertEqual((len(self.server.hearing), self.server.asked.count(2)), (2, 2))
        self.assertEqual(self.server.asked[before], 2, "before the first look asks what is there")


class TheShell(Case):
    """GNOME and Cinnamon draw their view of all windows themselves. Whether it is open they say to
    whoever asks for it on the session bus."""

    def setUp(self):
        super().setUp()
        self.bus = self.new_bus()
        self.own = self.server.manage(
            self.server.add("vault", "Vault", box=(100, 100, 50, 50)),
            self.server.add("editor", "Editor", box=(0, 0, *SCREEN)), name="GNOME Shell")

    def seen(self, display):
        """Whether the covered window counts as seen."""
        return bool(front.left_out(display.look(), [(0, 0, *SCREEN)],
                                   {"apps": ["vault"], "titles": ()}))

    def test_every_window_counts_as_shown_while_the_shell_shows_all_of_them(self):
        for name, owner, path, views in (
                ("GNOME Shell", "org.gnome.Shell", "/org/gnome/Shell", ["OverviewActive"]),
                ("Mutter (Muffin)", "org.Cinnamon", "/org/Cinnamon",
                 ["OverviewActive", "ExpoActive"])):
            self.server.windows[self.own].holds["_NET_WM_NAME"] = name
            display, before = self.display(), len(self.bus.clients)
            for active in (*views, None):
                with self.subTest(name, active=active):
                    self.bus.says = {view: view == active for view in views}
                    self.bus.asked.clear()
                    self.assertEqual(self.seen(display), active is not None)
                    self.assertEqual(self.bus.asked, [(owner, path, owner, view) for view in views])
            self.assertEqual(len(self.bus.clients), before + 1)     # one connection for all looks

    def test_another_window_manager_is_not_asked(self):
        self.bus.says = {"OverviewActive": True, "ExpoActive": True}
        for name in ("Xfwm4", "KWin", "Mutter", ""):
            self.server.windows[self.own].holds["_NET_WM_NAME"] = name
            self.assertFalse(self.seen(self.display()), name)
        self.assertEqual(self.bus.clients, [])

    def test_a_shell_that_does_not_answer_counts_as_showing_them(self):
        display, self.bus.silent = self.display(), True
        began = time.monotonic()
        self.assertTrue(self.seen(display))
        self.assertTrue(0.2 < time.monotonic() - began < 5)
        # What it says later is no answer to the next question.
        self.bus.silent = False
        for yes in (True, False):
            self.bus.says = {"OverviewActive": yes}
            self.assertEqual(self.seen(display), yes)

    def test_without_a_bus_or_a_shell_on_it_no_view_is_known(self):
        """Each can come later than the recorder, and go away before it."""
        display = self.display()
        self.assertFalse(self.seen(display))
        self.bus.says = {"OverviewActive": True}
        self.assertTrue(self.seen(display))
        self.bus.leaves = True
        self.assertFalse(self.seen(display))
        self.bus.close()
        self.assertFalse(self.seen(display))
        self.new_bus(OverviewActive=True)
        self.assertTrue(self.seen(display))

    def test_a_bus_that_does_not_let_the_recorder_in(self):
        self.bus.says = {"OverviewActive": True}
        with mock.patch.object(os, "getuid", side_effect=(4711, 4712)):
            self.assertFalse(self.seen(self.display()))

    def test_where_the_bus_is(self):
        for address, place in (
                ("unix:path=/run/user/1000/bus", "/run/user/1000/bus"),
                ("unix:abstract=/tmp/dbus-Ab1,guid=12", "\0/tmp/dbus-Ab1"),
                ("tcp:host=localhost,port=4;unix:guid=12,path=/tmp/a%20b;unix:path=/c", "/tmp/a b"),
                ("", f"/run/user/{os.getuid()}/bus")):
            os.environ["DBUS_SESSION_BUS_ADDRESS"] = address
            self.assertEqual(X.bus_place(), place)
        os.environ["DBUS_SESSION_BUS_ADDRESS"] = "tcp:host=localhost,port=4"
        self.assertRaises(OSError, X.bus_place)
        self.assertFalse(self.seen(self.display()))

    def test_two_threads_ask_it_at_once(self):
        """The judge looks with each picture, and ten times a second from a thread of its own."""
        self.bus.says = {"OverviewActive": False}
        display, found = self.display(), []
        threads = [threading.Thread(target=lambda: found.extend(
            self.seen(display) for _ in range(60))) for _ in range(3)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(60)
        self.assertEqual((found, len(self.bus.clients)), ([False] * 180, 1))

    def test_the_connection_ends_with_that_to_the_display(self):
        self.bus.says = {"OverviewActive": True}
        display = X.Display()
        self.assertTrue(self.seen(display))
        display.close()
        self.assertTrue(self.bus.left())


class TheLock(Case):
    """Xfce can have one of two programs that lock the screen. Each covers it with windows of its
    own, which no window manager puts a frame around."""

    LOCKS, WITH_THE_SAVER = "/lock/enabled", "/lock/saver-activation/enabled"

    def setUp(self):
        super().setUp()
        self.bus = self.new_bus()
        self.server.manage(self.server.add("editor", "Editor", box=(0, 0, *SCREEN)))
        self.asks = self.display()

    def covered(self, name, **known):
        return self.server.add(name, name.capitalize(), **{"popup": True, **known})

    def test_the_window_of_light_locker_comes_with_a_lock_alone(self):
        self.assertIs(self.asks.locked(), False)
        window = self.covered("light-locker")
        self.assertIs(self.asks.locked(), True)
        self.server.end(window)
        self.assertIs(self.asks.locked(), False)
        self.assertEqual(self.bus.clients, [])

    def test_that_of_xfce4_screensaver_is_a_lock_where_its_settings_have_the_saver_lock(self):
        """Its saver covers the screen with the same window, and a call goes on behind that. A
        setting that nobody has changed is refused, and is on."""
        window = self.covered("xfce4-screensaver")
        for says, locked in (({}, True), ({self.LOCKS: True, self.WITH_THE_SAVER: True}, True),
                             ({self.LOCKS: False}, False), ({self.WITH_THE_SAVER: False}, False),
                             ({self.LOCKS: False, self.WITH_THE_SAVER: True}, False)):
            with self.subTest(says):
                self.bus.says = says
                self.bus.asked.clear()
                self.assertIs(self.asks.locked(), locked)
                self.assertEqual(self.bus.asked, [
                    ("org.xfce.Xfconf", "/org/xfce/Xfconf", "xfce4-screensaver", name)
                    for name in (self.LOCKS, self.WITH_THE_SAVER)])
        self.assertEqual(len(self.bus.clients), 1)
        self.server.end(window)
        self.bus.asked.clear()
        self.assertIs(self.asks.locked(), False)
        self.assertEqual(self.bus.asked, [])

    def test_settings_that_are_not_told_are_on(self):
        """Nothing is recorded behind a lock, whatever else fails. The next question opens a new
        connection."""
        self.covered("xfce4-screensaver")
        self.bus.says = {self.LOCKS: False}
        for fault in ("silent", "leaves"):
            setattr(self.bus, fault, True)
            self.assertIs(self.asks.locked(), True, fault)
            setattr(self.bus, fault, False)
            self.assertIs(self.asks.locked(), False)
        self.bus.close()
        self.assertIs(self.asks.locked(), True)

    def test_no_other_window_is_one(self):
        self.covered("light-locker", drawn=False)
        self.covered("xfce4-screensaver", mouse_only=True)
        self.covered("xfce4-screensaver-preferences")
        self.server.add("editor", "Editor", holds={"_NET_WM_NAME": "Light-locker"})
        self.server.add()
        self.assertIs(self.asks.locked(), False)

    def test_one_that_goes_between_the_questions_is_passed_over(self):
        window = self.covered("light-locker")
        with mock.patch.object(X, "inside", lambda _said: (window + 1000, window)):
            self.assertIs(self.asks.locked(), True)
            self.server.end(window)
            self.assertIs(self.asks.locked(), False)

    def test_a_server_that_has_gone_does_not_say_it(self):
        self.server.close()
        self.assertRaises(OSError, self.asks.locked)

    def test_the_guide_names_each_program_whose_lock_is_known(self):
        told = read("docs/privacy.md").split("\n## When you lock the screen\n")[-1].split("\n## ")[0]
        for name in X.LOCKERS:
            with self.subTest(name):
                self.assertIn(name, told)

    def test_the_connection_to_the_settings_ends_with_that_to_the_display(self):
        self.covered("xfce4-screensaver")
        display = X.Display()
        self.assertIs(display.locked(), True)
        display.close()
        self.assertTrue(self.bus.left())


class WithoutAWindowManager(Case):
    def test_a_display_without_a_window_manager_is_looked_at_through_its_tree(self):
        """As one that shows a single program, or whose window manager keeps no list."""
        self.server.add("behind", "Behind", box=(0, 0, 640, 480))
        self.server.add("leader", "Leader", drawn=False)
        self.server.add("mouse", "Mouse", mouse_only=True)
        frame = self.server.add(box=(200, 100, 300, 200))
        inner = self.server.add(within=frame, box=(202, 120, 296, 178))
        self.server.add("vault", "Vault", within=inner, box=(202, 120, 296, 178))
        self.server.add("vault", "Vault", within=inner, box=(0, 0, 1, 1), drawn=False)
        self.server.add(box=(0, 0, 50, 50))
        found = self.look()
        self.assertEqual([(one.app, one.box, one.solid) for one in found], [
            ("Vault", (202, 120, 296, 178), False), ("", (202, 120, 296, 178), True),
            ("Behind", (0, 0, 640, 480), False), ("", (0, 0, 640, 480), True)])
        self.assertEqual(self.left_out("vault"), ["Vault"])

    def test_a_window_is_found_in_a_frame_that_has_a_class_of_its_own(self):
        """As every window with a title bar on GNOME. A shell that has taken the place of another
        one there can be without the mark of a window manager."""
        frame = self.server.add("mutter-x11-frames", "mutter-x11-frames", box=(5, 325, 800, 639))
        self.server.add("vault", "Vault", within=frame, box=(5, 362, 800, 602))
        editor = self.server.add("editor", "Editor", box=(0, 0, 20, 400))
        self.assertEqual(self.apps(), ["Editor", "Vault", "mutter-x11-frames"])
        self.assertEqual(self.left_out("vault"), ["Vault"])
        self.server.windows[editor].box = 0, 0, *SCREEN
        self.assertEqual(self.left_out("vault"), [])

    def test_a_list_that_a_window_manager_has_left_there_is_not_gone_by(self):
        """It has none of the windows that came since."""
        before = self.server.add("before", "Before")
        own = self.server.manage(before)
        self.server.add("since", "Since")
        self.assertEqual(self.apps(), ["Before"])
        del self.server.windows[own]
        self.assertEqual(self.apps(), ["Since", "Before"])
        # The number of its window is another program's by now.
        self.server.windows[own] = x_stand_in.Window(drawn=False)
        self.assertEqual(self.apps(), ["Since", "Before"])

    def test_a_window_manager_that_keeps_no_list_is_not_asked_for_one(self):
        self.server.manage()
        del self.server.holds["_NET_CLIENT_LIST_STACKING"]
        self.server.add("vault", "Vault")
        self.assertEqual(self.apps(), ["Vault", "Xfwm4"])


class ForACommand(Case):
    """`linux.look`, by which `jobos client leave-out` says what is open."""

    def setUp(self):
        super().setUp()
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.state = Path(directory.name)
        # The command itself was typed where no display is.
        self.enterContext(mock.patch.dict(os.environ))
        del os.environ["DISPLAY"]
        self.enterContext(mock.patch.object(linux, "display_environment",
                                            lambda: {"DISPLAY": self.server.name}))

    def look(self):
        return linux.look({"state_dir": str(self.state)})

    def test_each_window_is_there_once_and_one_that_is_covered_has_no_place(self):
        covered = self.server.add("Navigator", "firefox", box=(300, 200, 200, 100))
        half = self.server.add("Mail", "thunderbird", box=(900, 700, 800, 300))
        editor = self.server.add("editor", "Editor", box=(0, 0, 1000, 1000))
        self.server.manage(covered, half, editor, _NET_ACTIVE_WINDOW=(editor,))
        there, screen = self.look()
        self.assertEqual(screen, [(0, 0, *SCREEN)])
        self.assertEqual([(one.app, one.name, one.box, one.front) for one in there], [
            ("Editor", "Editor", (0, 0, 1000, 1000), True),
            ("thunderbird", "thunderbird", (900, 700, 800, 300), False),
            ("firefox", "firefox", (0, 0, 0, 0), False)])
        self.assertTrue(self.server.left(), "the connection stays open")
        self.assertEqual([one.app for one in front.seen(there, screen)], ["Editor", "thunderbird"])

    def test_a_window_is_named_by_the_word_that_is_on_the_list(self):
        self.server.manage(self.server.add("crx_vault", "Google-chrome", box=(0, 0, 50, 50)),
                           self.server.add("crx_other", "Google-chrome", box=(60, 0, 50, 50)))
        for listed, found in (([], ["Google-chrome", "Google-chrome"]),
                              (["crx_vault"], ["Google-chrome", "crx_vault"])):
            files.write_json(self.state / "front" / "list.json", {"apps": listed})
            there, screen = self.look()
            self.assertEqual([one.app for one in there], found)
            self.assertEqual([one.app for one in front.left_out(
                there, screen, {"apps": listed, "titles": ()})], listed)

    def test_a_list_that_is_missing_or_damaged_names_none(self):
        self.server.manage(self.server.add("crx_vault", "Google-chrome"))
        for damage in (None, "{", "[]", "{}"):
            if damage:
                (self.state / "front").mkdir(exist_ok=True)
                (self.state / "front" / "list.json").write_text(damage)
            self.assertEqual([one.app for one in self.look()[0]], ["Google-chrome"], damage)

    def test_a_display_that_does_not_tell_them_is_named_in_a_sentence(self):
        with x_stand_in.nobody() as name, self.assertRaises(OSError) as caught, \
                mock.patch.object(linux, "display_environment", lambda: {"DISPLAY": name}):
            self.look()
        self.assertEqual(str(caught.exception), "The X server did not tell which windows are open: "
                                                f"the X display {name} does not answer")
        self.assertIsNone(caught.exception.filename)


if __name__ == "__main__":
    unittest.main()
