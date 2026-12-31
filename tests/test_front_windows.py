"""The look at the windows of a desktop on Windows.

`Desktop` stands in for the system, so that every rule of the look runs on every system. The class
`OnWindows` at the end opens windows of its own on a real one and reads no other.
"""

import collections
import contextlib
import ctypes
import dataclasses
import io
import itertools
import json
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos.client import front_log, leave_out
from jobos.client.recorder import front, windows
from jobos.client.recorder import front_windows as W

SCREEN = 1920, 1080
FRAME, LAYERED, THROUGH = 0x00000100, 0x00080000, 0x00000020
"""WS_EX_WINDOWEDGE, which most windows have, WS_EX_LAYERED and WS_EX_TRANSPARENT."""
HANDLES = itertools.count(0x10010, 2)
IN_SMALL = {"XamlExplorerHostIslandWindow", "MultitaskingViewFrame", "TaskListThumbnailWnd"}
"""The windows in which Windows shows others in small, as their classes were read off Windows 11 and
as they are called on Windows 10."""
CORE = "Windows.UI.Core.CoreWindow"
"""The class of the task view on Windows 10, and of the start menu, the search, the calendar and
others."""


class Made:
    """A window of a `Desktop`. `process` is the number of the one that made it."""

    def __init__(self, process, title="", box=(0, 0, 800, 600), *, kind="Editor", style=FRAME,
                 visible=True, minimized=False, cloaked=0, affinity=0, region=0, inside=None,
                 behind=None, opener=None):
        self.process, self.title, self.box, self.kind = process, title, box, kind
        self.style, self.visible, self.minimized = style, visible, minimized
        self.cloaked = cloaked
        self.affinity = affinity    # where it is to be shown, None where Windows does not tell
        self.region = region        # the kind of the region to which it is cut, 0 for none
        self.inside = inside        # the window that an application of the Store has in its frame
        self.behind = behind        # the one that does not answer, for which this one stands
        self.opener = opener        # the window that has opened it, as for a menu
        self.gone, self.handle = False, next(HANDLES)


class Desktop:
    """What the system answers to a look. `windows` stand from front to back, and `apart` are those
    of Windows itself that its list of windows leaves out. `programs` has the path of the file for
    the number of each process."""

    def __init__(self, *windows):
        self.windows, self.ahead, self.fails = list(windows), None, 0
        self.apart = []
        self.shell = Made(30, kind="Progman")       # the desktop itself, None where there is none
        self.programs = {10: "C:\\Apps\\Editor.exe", 20: "C:\\Apps\\Vault.exe"}
        self.descriptions = {"C:\\Apps\\Editor.exe": "Example Editor"}
        self.packages = {}          # the identifier of the application, for a process of a package
        self.refused = set()        # the numbers of processes that nobody may open
        self.open, self.calls, self.kept = {}, [], []
        self.ticks, self.touched = 0, 0     # of its clock: now, and at the last key or mouse event
        self.deaf = False           # whether it refuses to say which windows come up
        self.busy = False           # whether a thread that waits for a message gets no word of them
        self.silent = False         # and none of what another thread has posted
        self.hooks, self.moved = [], threading.Condition()
        self.queues = collections.defaultdict(lambda: ([], []))     # by the number of the thread

    def __call__(self, library, name, result, *kinds):
        method = getattr(self, name)

        def call(*given):
            assert len(given) == len(kinds), (name, given)
            for kind, value in zip(kinds, given):
                kind.from_param(value)
            self.calls.append((library, name))
            return method(*given)
        return call

    def called(self, name):
        return sum(called == name for _, called in self.calls)

    def window(self, handle):
        inside = [one.inside for one in self.windows if one.inside]
        behind = [one.behind for one in self.windows if one.behind]
        shell = [self.shell] if self.shell else []
        return next((one for one in [*self.windows, *self.apart, *inside, *behind, *shell]
                     if one.handle == handle and not one.gone), None)

    # The last touch.

    def GetLastInputInfo(self, info):
        assert info._obj.size == 8, "cbSize"
        info._obj.time = (self.touched or 0) % 2 ** 32
        return int(self.touched is not None)

    def GetTickCount(self):
        return self.ticks % 2 ** 32

    # The windows.

    def EnumWindows(self, each, extra):
        for one in self.windows:
            assert each(one.handle, extra), "the list ends where the caller says no"
        return 0 if self.fails else 1

    def GetForegroundWindow(self):
        return self.ahead.handle if self.ahead else None

    def IsWindow(self, handle):
        return int(bool(self.window(handle)))

    def IsWindowVisible(self, handle):
        return int(self.window(handle).visible)

    def IsIconic(self, handle):
        return int(self.window(handle).minimized)

    def GetWindowLongW(self, handle, index):
        assert index == -20, "GWL_EXSTYLE"
        return self.window(handle).style

    def GetWindowDisplayAffinity(self, handle, value):
        affinity = self.window(handle).affinity
        value._obj.value = affinity or 0
        return int(affinity is not None)

    def GetWindowRgnBox(self, handle, box):
        return self.window(handle).region

    def GetClassNameW(self, handle, room, size):
        one = self.window(handle)
        size = 2 * size % 65536 // 2        # Windows counts the bytes of the room in 16 bits.
        room.value = one.kind[:max(0, size - 1)] if one else ""
        return len(room.value)

    def GetWindowTextW(self, handle, room, size):
        room.value = self.window(handle).title[:size - 1]
        return len(room.value)

    def GetWindowThreadProcessId(self, handle, number):
        if handle is None:
            return 0        # and the number stays as it is
        number._obj.value = self.window(handle).process
        return 1

    def GetShellWindow(self):
        return self.shell.handle if self.shell else None

    def FindWindowExW(self, parent, after, kind, title):
        if parent is None:
            there = [one.handle for one in [*self.apart, *self.windows] if one.kind == kind]
            return next(iter(there[there.index(after) + 1 if after else 0:]), None)
        inside = self.window(parent).inside
        return inside.handle if inside and inside.kind == kind else None

    def GetAncestor(self, handle, which):
        assert which == 3, "GA_ROOTOWNER"
        one = self.window(handle)
        while one and one.opener:
            one = one.opener
        return one.handle if one else None

    def HungWindowFromGhostWindow(self, handle):
        behind = self.window(handle).behind
        return behind.handle if behind else None

    def DwmGetWindowAttribute(self, handle, number, value, size):
        one = self.window(handle)
        if one is None or one.box is None and number == 9:
            return -2147024890      # E_HANDLE
        if number == 14:            # DWMWA_CLOAKED
            assert size == 4
            value._obj.value = one.cloaked
        else:
            assert (number, size) == (9, 16)        # DWMWA_EXTENDED_FRAME_BOUNDS
            left, top, width, height = one.box
            value._obj[:] = [left, top, left + width, top + height]
        return 0

    # The windows that come up, and the messages of a thread. As on Windows, a thread gets what was
    # posted to it before the word of a window that came up earlier.

    def comes(self, window, event=0x8002, thing=0, part=0):
        """Say to whoever asked for it that a window has come up: EVENT_OBJECT_SHOW is 0x8002, and
        EVENT_OBJECT_UNCLOAKED 0x8018."""
        with self.moved:
            for events, call, words in self.hooks:
                if event in events:
                    words.append((call, event, window.handle, thing, part))
            self.moved.notify_all()

    def SetWinEventHook(self, first, last, module, call, process, thread, how):
        assert (module, process, thread, how) == (None, 0, 0, 0), "of all programs, out of context"
        if self.deaf:
            return None
        self.hooks.append((range(first, last + 1), call,
                           self.queues[threading.get_native_id()][1]))
        return next(HANDLES)

    def GetCurrentThreadId(self):
        assert self.called("PeekMessageW"), "nobody can post a message to it yet"
        return threading.get_native_id()

    def PostThreadMessageW(self, thread, number, first, second):
        with self.moved:
            self.queues[thread][0].append((number, first))
            self.moved.notify_all()
        return 1

    def GetMessageW(self, message, window, first, last):
        posted, words = self.queues[threading.get_native_id()]
        while True:
            with self.moved:
                self.moved.wait_for(lambda: posted and not self.silent or words and not self.busy)
                call = None if posted and not self.silent else words.pop(0)
                if call is None:
                    message._obj.number, message._obj.first = posted.pop(0)
                    self.moved.notify_all()
                    return int(message._obj.number != 0x12)      # WM_QUIT
            self.tell(call)

    def PeekMessageW(self, message, window, first, last, how):
        assert how == 0, "PM_NOREMOVE"
        posted, words = self.queues[threading.get_native_id()]
        while words and not posted:
            self.tell(words.pop(0))
        return int(bool(posted))

    def tell(self, word):
        call, *said = word
        call(None, *said, 0, 0)

    # What a thread needs that asks a browser.

    def CoInitializeEx(self, reserved, kind):
        assert (reserved, kind) == (None, 0), "COINIT_MULTITHREADED"
        return 0

    def CoUninitialize(self):
        return None

    # The programs.

    def OpenProcess(self, access, inherit, number):
        assert (access, inherit) == (0x1000, 0), "PROCESS_QUERY_LIMITED_INFORMATION"
        if number in self.refused or number not in self.programs:
            return None
        handle = next(HANDLES)
        self.open[handle] = number
        return handle

    def CloseHandle(self, handle):
        del self.open[handle]
        return 1

    def QueryFullProcessImageNameW(self, handle, form, room, size):
        path = self.programs[self.open[handle]]
        assert form == 0 and size._obj.value > len(path)
        room.value, size._obj.value = path, len(path)
        return 1

    def GetApplicationUserModelId(self, handle, size, room):
        identity = self.packages.get(self.open[handle])
        if identity is None:
            return 15703            # APPMODEL_ERROR_NO_APPLICATION
        assert size._obj.value > len(identity)
        room.value = identity
        return 0

    def GetFileVersionInfoSizeW(self, path, ignored):
        return 8 if self.descriptions.get(path) is not None else 0

    def GetFileVersionInfoW(self, path, ignored, size, room):
        self.about = self.descriptions[path]
        return 1

    def VerQueryValueW(self, room, key, value, length):
        said = {"\\VarFileInfo\\Translation": b"\x09\x04\xb0\x04",
                "\\StringFileInfo\\040904b0\\FileDescription":
                (self.about + "\0").encode("utf-16-le")}.get(key)
        if said is None:
            return 0
        self.kept.append(ctypes.create_string_buffer(said, len(said)))
        value._obj.value = ctypes.addressof(self.kept[-1])
        # In bytes for the languages, and in characters for a text.
        length._obj.value = len(said) if "Translation" in key else len(said) // 2
        return 1


class Case(unittest.TestCase):
    """The look, asked of a stand-in."""

    def setUp(self):
        self.desktop = Desktop()
        self.enterContext(mock.patch.object(W, "function", self.desktop))
        self.enterContext(mock.patch.dict(W.PROGRAMS, clear=True))
        self.enterContext(mock.patch.object(W, "VIEWS", mock.Mock(been=lambda: (False, False))))
        self.enterContext(mock.patch.object(W, "windows_10", lambda: False))
        if not hasattr(ctypes, "WINFUNCTYPE"):
            self.enterContext(mock.patch.object(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE,
                                                create=True))

    def look(self, *windows):
        self.desktop.windows = list(windows)
        return W.look()

    def apps(self, *windows):
        return [(one.app, one.name) for one in self.look(*windows)]

    def seen(self, *windows):
        """The titles of those that can be seen."""
        return [one.title for one in front.seen(self.look(*windows), [(0, 0, *SCREEN)])]


class Windows(Case):
    def test_a_look_has_the_windows_from_front_to_back_with_all_that_is_known_of_them(self):
        first = Made(20, "Example Bank - Vault", (100, 50, 700, 500))
        self.desktop.ahead = first
        self.assertEqual(self.look(first, Made(10, "Untitled", (-8, 0, 1936, 1040))), [
            front.Window("Vault.exe", "Vault", "Example Bank - Vault", (100, 50, 700, 500), True,
                         True),
            front.Window("Editor.exe", "Example Editor", "Untitled", (-8, 0, 1936, 1040), True,
                         False)])

    def test_a_look_has_a_title_to_its_end(self):
        """There stands whether the window of a browser is a private one, and a page can have a
        title of 4096 letters. The log keeps the beginning of it."""
        for title in ("x" * front_log.TITLE_LONGEST, "x" * 4096 + " - [InPrivate] - Edge"):
            self.assertEqual(self.look(Made(10, title))[0].title, title)

    def test_a_minimized_a_hidden_and_a_cloaked_window_are_not_in_a_look(self):
        """A window on another virtual desktop is cloaked: there, and drawn nowhere."""
        found = self.look(Made(20, "minimized", minimized=True), Made(20, "hidden", visible=False),
                          Made(20, "by itself", cloaked=1), Made(20, "elsewhere", cloaked=2),
                          Made(20, "there"))
        self.assertEqual([one.title for one in found], ["there"])

    def test_a_window_that_shows_what_is_behind_it_covers_nothing(self):
        vault = Made(20, "vault", (300, 300, 200, 200))
        for style, titles in ((FRAME, ["over it"]), (FRAME | LAYERED, ["over it", "vault"]),
                              (FRAME | THROUGH, ["over it", "vault"])):
            self.assertEqual(self.seen(Made(10, "over it", (0, 0, *SCREEN), style=style), vault),
                             titles, hex(style))

    def test_a_window_that_its_program_keeps_out_of_pictures_has_no_place_in_one(self):
        """A person sees it, and the picture has what is behind it or a black place. So nothing is
        left out for it, and it hides nothing that a picture could have."""
        vault, whole = Made(20, "vault", (300, 300, 200, 200)), (0, 0, *SCREEN)
        for affinity, titles in ((0, ["over it"]), (0x1, ["vault"]), (0x11, ["vault"]),
                                 # What is not known can be in a picture, and covers nothing.
                                 (0x2, ["over it", "vault"]), (None, ["over it", "vault"])):
            self.assertEqual(self.seen(Made(10, "over it", whole, affinity=affinity), vault),
                             titles, affinity)

    def test_a_window_that_is_kept_out_of_pictures_is_still_known(self):
        """A person can put its program on the list by its name, and it is the one in front."""
        vault = Made(20, "Example Bank - Vault", affinity=0x11)
        self.desktop.ahead = vault
        (one,) = self.look(vault)
        self.assertEqual((one.app, one.name, one.title, one.front),
                         ("Vault.exe", "Vault", "Example Bank - Vault", True))

    def test_a_window_counts_again_as_soon_as_its_program_lets_it_into_pictures(self):
        vault = Made(20, "vault", affinity=0x11)
        self.assertEqual(self.seen(vault), [])
        vault.affinity = 0
        self.assertEqual(self.seen(vault), ["vault"])

    def test_a_window_that_is_cut_to_a_shape_covers_nothing(self):
        """As the notifications of Windows, whose box is larger than what is shown of them."""
        vault = Made(20, "vault", (300, 300, 200, 200))
        for region in (1, 2, 3):        # an empty one, a rectangle and any other shape
            self.assertEqual(self.seen(Made(10, "over it", (0, 0, *SCREEN), region=region), vault),
                             ["over it", "vault"], region)

    def test_a_window_that_goes_during_the_look_is_passed_over(self):
        gone, there = Made(20, "gone"), Made(10, "there")
        real = self.desktop.IsIconic

        def minimized(handle):
            answer = real(handle)
            gone.gone = gone.gone or handle == gone.handle
            return answer
        with mock.patch.object(self.desktop, "IsIconic", minimized):
            self.assertEqual([one.title for one in self.look(gone, there)], ["there"])

    def test_a_window_whose_place_is_not_told_can_be_seen_and_covers_nothing(self):
        self.assertEqual(self.seen(Made(10, "somewhere", None), Made(20, "vault")),
                         ["somewhere", "vault"])
        # A window over the whole screen covers it wherever it is, and no smaller one does.
        for width, titles in ((1920, ["over it"]), (1919, ["over it", "vault"])):
            self.assertEqual(self.seen(Made(10, "over it", (0, 0, width, 1080)),
                                       Made(20, "vault", None)), titles)

    def test_what_windows_does_not_tell_is_an_error_with_its_words(self):
        self.desktop.fails = 1
        with mock.patch.object(ctypes, "WinError", create=True,
                               side_effect=lambda code: OSError(code, "Access is denied.")), \
                mock.patch.object(W, "last_error", return_value=5):
            with self.assertRaises(OSError) as raised:
                self.look(Made(10))
        self.assertEqual((raised.exception.errno, raised.exception.strerror),
                         (5, "Access is denied."))


class Gone(unittest.TestCase):
    def test_a_picture_waits_a_third_longer_than_one_was_seen_to_show_a_window_that_had_gone(self):
        """The next computer can be slower than the one on which 0.87 seconds were measured."""
        self.assertGreaterEqual(W.GONE_SECONDS, 0.87 * 4 / 3)


class SmallPictures(Case):
    """Alt+Tab, the task view and the task bar show each window in small, also one that is
    minimized, behind another one or on another virtual desktop."""

    WINDOWS = (("over it", {}), ("covered", {}), ("minimized", {"minimized": True}),
               ("elsewhere", {"cloaked": 2}), ("in the tray", {"visible": False}))

    def titles(self, *before):
        whole = (0, 0, *SCREEN)
        return self.seen(*before, *(Made(10, title, whole, **how) for title, how in self.WINDOWS))

    def test_each_window_can_be_seen_while_windows_shows_small_pictures_of_them(self):
        self.assertEqual(self.titles(), ["over it"])
        for kind in sorted(IN_SMALL):
            pictures = Made(30, "small", (0, 0, 9, 9), kind=kind)
            for self.desktop.apart, before in (([pictures], ()), ([], (pictures,))):
                self.assertEqual([title for title in self.titles(*before) if title != "small"],
                                 ["over it", "covered", "minimized", "elsewhere"], kind)

    def test_the_title_of_a_window_that_is_kept_out_of_pictures_can_be_seen_there_too(self):
        """Windows shows a black field for the window, and writes its title over that. The title
        of a password manager can be the name of a file with passwords."""
        self.desktop.apart = [Made(30, kind=kind) for kind in IN_SMALL]
        for affinity in (0, 0x1, 0x11, None):
            for how in ({}, {"minimized": True}, {"cloaked": 2}, {"box": None}):
                self.assertEqual(self.seen(Made(20, "vault", affinity=affinity, **how)),
                                 ["vault"], (affinity, how))

    def test_such_a_window_that_is_not_shown_makes_no_difference(self):
        (kind, *_) = IN_SMALL
        hidden = [Made(30, kind=kind, visible=False), Made(30, kind=kind, cloaked=1)]
        self.desktop.apart = hidden
        self.assertEqual(self.titles(), ["over it"])
        self.desktop.apart = [*hidden, Made(30, kind=kind)]
        self.assertEqual(len(self.titles()), 4)


class TaskView(Case):
    """The task view of Windows 10 (Win+Tab). Beside the open windows it has cards of what was open
    earlier, also of a program that has been closed."""

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(W, "windows_10", lambda: True))

    def more(self, *apart):
        """For each window of a look whether it shows more than the windows, while Windows has the
        windows `apart` beside its list."""
        self.desktop.apart = list(apart)
        return [one.shows_more for one in self.look(Made(10, "over it", (0, 0, *SCREEN)))]

    def test_while_it_is_there_a_look_has_a_window_that_shows_more_than_the_windows(self):
        self.assertEqual(self.more(), [False])
        self.assertEqual(self.more(Made(30, "Task View", kind=CORE)), [True, False])

    def test_it_can_be_seen_on_every_screen_and_covers_nothing(self):
        self.more(Made(30, kind=CORE))
        found = W.look()
        for screen in ((0, 0, *SCREEN), (-1920, -200, *SCREEN), (1920, 0, 3840, 2160)):
            self.assertIs(front.seen(found, [screen])[0], found[0], screen)
        self.assertEqual(front.seen(found, [(0, 0, *SCREEN)]), found)

    def test_the_other_windows_of_its_class_make_no_difference(self):
        """The start menu, the search and the calendar are of programs of their own. The task view
        is there all the time, and hidden or drawn nowhere until somebody opens it."""
        others = [Made(40, "Start", kind=CORE), Made(30, kind=CORE, cloaked=1),
                  Made(30, kind=CORE, visible=False), Made(30, "a window of the shell")]
        self.assertEqual(self.more(*others), [False])
        self.assertEqual(self.more(*others, Made(30, kind=CORE)), [True, False])

    def test_there_is_none_without_a_shell(self):
        self.desktop.shell = None
        self.assertEqual(self.more(Made(30, kind=CORE)), [False])

    def test_on_windows_11_a_window_of_that_class_is_none(self):
        with mock.patch.object(W, "windows_10", lambda: False):
            self.assertEqual(self.more(Made(30, kind=CORE)), [False])

    def test_the_picture_is_plain_as_soon_as_anything_is_left_out(self):
        """Nobody can say what is on the cards. With nothing left out at all the picture goes on."""
        edge = {"msedge.exe": {"ends": [" - Edge"], "first": []}}
        for listed, plain in (({"apps": ["vault.exe"]}, True), ({"titles": ["bank"]}, True),
                              ({"private": edge}, True), ({}, False)):
            with self.subTest(listed), tempfile.TemporaryDirectory() as directory:
                Path(directory, "list.json").write_text(json.dumps(
                    {"apps": [], "titles": [], "private": {}, "keep_titles": True, **listed}),
                    "utf-8")
                self.desktop.windows = [Made(10, "over it", (0, 0, *SCREEN))]
                self.desktop.apart = [Made(30, kind=CORE)]
                judge = front.Judge(W.look, [(0, 0, *SCREEN)], directory, gone_seconds=1.2)
                try:
                    self.assertIs(judge.allows(time.monotonic()), not plain)
                    self.assertEqual(judge.told()["left_out"], ["Task View"] if plain else [])
                finally:
                    judge.close()


class TheVersion(unittest.TestCase):
    def test_windows_10_is_every_version_before_11(self):
        for build, ten in ((10240, True), (19045, True), (20348, True), (21999, True),
                           (22000, False), (26200, False)):
            with mock.patch.object(W.sys, "getwindowsversion", lambda: mock.Mock(build=build),
                                   create=True):
                self.assertIs(W.windows_10.__wrapped__(), ten, build)


class ForAMoment(Case):
    """A view that is there for less than the time between two looks, as with a short Alt+Tab. The
    look after it counts as one that was made while it was there, and the next one does not."""

    def setUp(self):
        super().setUp()
        self.views = W.Views()
        self.enterContext(mock.patch.object(W, "VIEWS", self.views))
        self.addCleanup(self.end)
        self.log = self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        self.vault = Made(20, "vault", minimized=True)
        self.desktop.windows = [self.vault, Made(10, "over it")]
        self.assertEqual(self.found(), ["over it"])

    def end(self):
        """End the thread, as the end of the program does."""
        self.desktop.silent = False
        if self.views.number:
            self.desktop.PostThreadMessageW(self.views.number, 0x12, 0, 0)
        self.views.thread.join(20)
        self.assertFalse(self.views.thread.is_alive())

    def found(self):
        return [one.title for one in W.look()]

    def flash(self, kind, event=0x8002, process=30, **where):
        """A window comes up and is hidden again before the next look."""
        view = Made(process, kind=kind)
        self.desktop.apart.append(view)
        self.desktop.comes(view, event, **where)
        view.visible = False

    def test_a_view_that_came_and_went_since_the_last_look_counts_once(self):
        for kind in sorted(IN_SMALL):
            for event in (0x8002, 0x8018):      # It was shown, or it was there and drawn nowhere.
                self.flash(kind, event)
                self.assertEqual(self.found(), ["vault", "over it"], (kind, event))
                self.assertEqual(self.found(), ["over it"], (kind, event))

    def test_a_view_of_which_the_word_is_still_on_its_way_counts(self):
        """On a computer that is busy the thread that hears of it gets no time until the look."""
        self.desktop.busy = True
        for _ in range(3):
            self.flash("MultitaskingViewFrame")
            self.assertEqual(self.found(), ["vault", "over it"])
            self.assertEqual(self.found(), ["over it"])

    def test_a_view_that_goes_during_the_look_counts_although_windows_said_nothing_yet(self):
        """Nobody promises that Windows tells of a window before it can be seen. So the look has to
        search for a view before it asks what was said."""
        view, asked = Made(30, kind="MultitaskingViewFrame"), self.views.been
        self.desktop.apart.append(view)

        def been():
            said = asked()
            if view.visible:
                self.desktop.comes(view)
                view.visible = False
            return said
        with mock.patch.object(self.views, "been", been):
            self.assertEqual(self.found(), ["vault", "over it"])

    def test_a_view_that_a_look_has_seen_does_not_count_again(self):
        view = Made(30, kind="MultitaskingViewFrame")
        self.desktop.apart.append(view)
        self.desktop.comes(view)
        self.assertEqual(self.found(), ["vault", "over it"])
        view.visible = False
        self.assertEqual(self.found(), ["over it"])

    def test_a_view_that_comes_while_the_look_counts_is_left_to_the_next(self):
        # One more each time that somebody reads it, and no more.
        counts = iter(((1, 0), (2, 0), (2, 0)))

        class Counting(W.Views):
            count = property(lambda self: next(counts), lambda self, value: None)
        self.views.__class__ = Counting
        self.assertEqual([self.found(), self.found()], [["vault", "over it"]] * 2)
        self.assertEqual(self.found(), ["over it"])

    def test_a_message_that_is_no_question_is_answered_by_nothing(self):
        """Whoever knows the number of a thread can post one to it."""
        self.desktop.PostThreadMessageW(self.views.number, 0x401, self.views.asked + 1, 0)
        self.desktop.PostThreadMessageW(self.views.number, 0x402, 0, 0)
        posted = self.desktop.queues[self.views.number][0]
        with self.desktop.moved:
            self.assertTrue(self.desktop.moved.wait_for(lambda: not posted, 20))
        self.desktop.busy = True
        self.flash("MultitaskingViewFrame")
        self.assertEqual(self.found(), ["vault", "over it"])

    def test_the_first_look_waits_until_the_thread_hears(self):
        hook = self.desktop.SetWinEventHook

        def late(*given):
            time.sleep(0.05)
            return hook(*given)
        self.end()
        self.views = W.Views()
        self.enterContext(mock.patch.object(W, "VIEWS", self.views))
        with mock.patch.object(self.desktop, "SetWinEventHook", late):
            self.assertEqual(self.found(), ["over it"])
        self.flash("MultitaskingViewFrame")
        self.assertEqual(self.found(), ["vault", "over it"])

    def more(self):
        """For each window of a look whether it shows more than the windows."""
        return [one.shows_more for one in W.look()]

    def test_the_task_view_of_windows_10_counts_once_as_what_it_is(self):
        """It shows more than the windows, and a short Alt+Tab does not."""
        self.enterContext(mock.patch.object(W, "windows_10", lambda: True))
        for event in (0x8002, 0x8018):
            self.flash(CORE, event)
            self.assertEqual(self.more(), [True, False], event)
            self.assertEqual(self.more(), [False], event)
        self.flash("MultitaskingViewFrame")
        self.assertEqual(self.more(), [False, False])

    def test_another_window_of_its_class_or_of_the_shell_that_comes_up_is_none(self):
        """The start menu comes up many times a day, and it belongs to a program of its own. The
        shell opens a window for each folder. On Windows 11 the task view is not of this class."""
        self.enterContext(mock.patch.object(W, "windows_10", lambda: True))
        for kind, process in ((CORE, 40), ("CabinetWClass", 30)):
            self.flash(kind, process=process)
            self.assertEqual(self.more(), [False], kind)
        with mock.patch.object(W, "windows_10", lambda: False):
            self.flash(CORE)
            self.assertEqual(self.more(), [False])

    def test_where_the_thread_does_not_answer_more_can_be_seen_on_windows_10_alone(self):
        self.enterContext(mock.patch.object(W, "ANSWER_SECONDS", 0.05))
        self.desktop.silent = True
        self.assertEqual(self.more(), [False, False])
        self.enterContext(mock.patch.object(W, "windows_10", lambda: True))
        self.assertEqual(self.more(), [True, False, False])

    def test_two_views_since_the_last_look_count_once(self):
        for _ in range(2):
            self.flash("XamlExplorerHostIslandWindow")
        self.assertEqual(self.found(), ["vault", "over it"])
        self.assertEqual(self.found(), ["over it"])

    def test_a_window_that_has_gone_before_it_could_be_asked_counts(self):
        """Nobody can tell any more what it was. On Windows 10 it can have been the task view."""
        self.desktop.comes(Made(10))
        self.assertEqual(self.found(), ["vault", "over it"])
        self.assertEqual(self.found(), ["over it"])
        self.enterContext(mock.patch.object(W, "windows_10", lambda: True))
        self.desktop.comes(Made(10))
        self.assertEqual(self.more(), [True, False, False])
        self.assertEqual(self.more(), [False])

    def test_another_window_that_comes_up_is_none(self):
        """A tip, or a window that somebody opens; and what comes up inside of a window, which
        Windows tells as well."""
        tip = Made(10, "tip", kind="tooltips_class32")
        self.desktop.windows.append(tip)
        self.desktop.comes(tip)
        self.desktop.comes(tip, 0x8018)
        for place in ({"thing": -8}, {"thing": 1}, {"part": 1}):
            self.flash("MultitaskingViewFrame", **place)
        self.desktop.comes(mock.Mock(handle=0), thing=0)
        self.assertEqual(self.found(), ["over it", "tip"])

    def test_the_picture_that_was_taken_meanwhile_is_not_written(self):
        """The judge has the picture after the view has gone."""
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "list.json").write_text(json.dumps(
                {"apps": ["vault.exe"], "titles": [], "private": {}}), "utf-8")
            judge = front.Judge(W.look, [(0, 0, *SCREEN)], directory, gone_seconds=1.2)
            try:
                self.assertTrue(judge.allows(time.monotonic()))
                self.flash("XamlExplorerHostIslandWindow")
                taken = time.monotonic()
                self.assertFalse(judge.allows(taken))
                self.assertFalse(judge.gone())
            finally:
                judge.close()

    def test_where_the_thread_does_not_answer_nobody_can_tell(self):
        """That counts as a view. An answer that comes late is none to the next question."""
        self.enterContext(mock.patch.object(W, "ANSWER_SECONDS", 0.05))
        self.desktop.silent = True
        for _ in range(2):
            self.assertEqual(self.found(), ["vault", "over it"])
        self.desktop.silent, self.desktop.busy, began = False, True, time.monotonic()
        self.enterContext(mock.patch.object(W, "ANSWER_SECONDS", 40))
        self.assertEqual(self.found(), ["over it"])
        self.flash("MultitaskingViewFrame")
        self.assertEqual(self.found(), ["vault", "over it"])
        self.assertLess(time.monotonic() - began, 20, "a look goes on once it has its answer")
        self.assertEqual(self.log.getvalue(), "")

    def test_one_thread_hears_for_all_looks(self):
        thread = self.views.thread
        for _ in range(5):
            self.found()
        self.assertIs(self.views.thread, thread)
        self.assertTrue(thread.daemon, "it keeps no program")
        self.assertEqual(self.desktop.called("SetWinEventHook"), 2)

    def test_after_the_end_of_the_thread_the_looks_go_on_and_it_is_started_again(self):
        first = self.views.thread
        self.end()
        self.flash("MultitaskingViewFrame")
        for _ in range(3):
            self.assertEqual(self.found(), ["over it"])
        self.view_is_seen_while_it_is_there()
        self.assertRegex(self.log.getvalue(), r"\AWindows does not say .* \(its thread has ended\)"
                                              r".*\n\Z", "one line")
        with mock.patch.object(W, "AGAIN_SECONDS", 0):
            self.assertEqual(self.found(), ["over it"])
        self.assertIsNot(self.views.thread, first)
        self.flash("MultitaskingViewFrame")
        self.assertEqual(self.found(), ["vault", "over it"])
        self.end()
        self.found()
        self.assertEqual(self.log.getvalue().count("\n"), 2, "it ended once more")

    def view_is_seen_while_it_is_there(self):
        view = Made(30, kind="MultitaskingViewFrame")
        self.desktop.apart.append(view)
        self.assertEqual(self.found(), ["vault", "over it"])
        self.desktop.apart.remove(view)
        self.assertEqual(self.found(), ["over it"])


class Unheard(Case):
    def test_where_windows_does_not_say_what_comes_up_the_looks_go_on_and_it_is_tried_again(self):
        views, vault = W.Views(), Made(20, "vault", minimized=True)
        self.enterContext(mock.patch.object(W, "VIEWS", views))
        self.enterContext(mock.patch.object(ctypes, "WinError", create=True,
                                            side_effect=lambda code: OSError(code, "No room.")))
        self.enterContext(mock.patch.object(W, "last_error", return_value=8))
        log = self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        self.enterContext(mock.patch.object(W, "ANSWER_SECONDS", 40))
        self.desktop.deaf, now, began = True, [500.0], time.monotonic()
        self.enterContext(mock.patch.object(W, "time", mock.Mock(monotonic=lambda: now[0])))
        for later, tries in ((0, 1), (0.1, 1), (9.9, 1), (10, 2), (19.9, 2), (20, 3)):
            now[0] = 500.0 + later
            self.assertEqual(self.look(vault), [])
            views.thread.join(20)
            self.assertEqual(self.desktop.called("SetWinEventHook"), tries, later)
        self.assertRegex(log.getvalue(), r"\AWindows does not say .* \(No room\.\).*\n\Z",
                         "one line")
        view = Made(30, kind="MultitaskingViewFrame")
        self.desktop.apart = [view]
        self.assertEqual(len(self.look(vault)), 1, "it is there at the moment of the look")
        self.desktop.apart, self.desktop.deaf, now[0] = [], False, 530.0
        self.assertEqual(self.look(vault), [])
        self.assertLess(time.monotonic() - began, 20, "a look waits for no thread that has ended")
        self.desktop.comes(view)
        self.assertEqual(len(self.look(vault)), 1)
        self.assertEqual(log.getvalue().count("\n"), 1)
        self.desktop.PostThreadMessageW(views.number, 0x12, 0, 0)
        views.thread.join(20)
        self.look(vault)
        self.assertIn("(its thread has ended)", log.getvalue().splitlines()[1])


class Front(Case):
    def test_the_task_bar_and_the_desktop_leave_the_last_window_in_front(self):
        editor = Made(10, "Untitled")
        for kind in ("Shell_TrayWnd", "Shell_SecondaryTrayWnd", "NotifyIconOverflowWindow",
                     "TopLevelWindowForOverflowXamlIsland", "Progman", "WorkerW", *IN_SMALL):
            surface = Made(10, "", kind=kind)
            for ahead, there in ((editor, [True, False]), (surface, [False, False])):
                self.desktop.ahead = ahead
                self.assertEqual([one.front for one in self.look(editor, surface)], there, kind)
        self.assertEqual(len(W.SURFACES), 9)

    def test_no_window_is_in_front_while_a_hidden_one_takes_what_is_typed(self):
        """As the one that owns the menu of an icon in the tray."""
        owner = Made(10, "owner", visible=False)
        self.desktop.ahead = owner
        self.assertEqual([one.front for one in self.look(owner, Made(20))], [False])
        self.desktop.ahead = None
        self.assertEqual([one.front for one in self.look(Made(20))], [False])


class TheExplorerOnTheList(Case):
    """Its windows with files are left out. The task bar and the desktop are its windows too. They
    are in sight at every moment, and nobody can close them."""

    def setUp(self):
        super().setUp()
        self.desktop.programs[60] = "C:\\Windows\\explorer.exe"
        self.desktop.descriptions["C:\\Windows\\explorer.exe"] = "Windows Explorer"
        self.enterContext(mock.patch.object(W, "in_the_menu", lambda identity: ""))
        self.bar = self.of_it("Shell_TrayWnd", (0, 1032, 1920, 48))
        self.behind = self.of_it("Progman", (0, 0, *SCREEN))

    def of_it(self, kind, box, **how):
        return Made(60, "Example", box, kind=kind, **how)

    def left_out(self, *windows):
        listed = {"apps": {"explorer.exe"}, "titles": ("example",)}
        return [one.name for one in front.left_out(self.look(*windows), [(0, 0, *SCREEN)], listed)]

    def test_the_task_bar_and_the_desktop_are_recorded(self):
        """Neither the application nor a word of the title names them."""
        self.assertEqual(self.left_out(self.bar, self.behind), [])
        for kind in ("Shell_TrayWnd", "Shell_SecondaryTrayWnd", "NotifyIconOverflowWindow",
                     "TopLevelWindowForOverflowXamlIsland", "Progman", "WorkerW"):
            self.assertEqual(self.left_out(self.of_it(kind, (0, 0, *SCREEN))), [], kind)

    def test_a_window_with_files_is_left_out(self):
        files = self.of_it("CabinetWClass", (300, 200, 900, 600))
        self.assertEqual(self.left_out(self.bar, files, self.behind), ["Windows Explorer"])

    def test_one_that_is_wholly_behind_the_task_bar_is_not_seen(self):
        for top, found in ((1040, []), (1020, ["Windows Explorer"])):
            files = self.of_it("CabinetWClass", (300, top, 900, 40))
            self.assertEqual(self.left_out(self.bar, files, self.behind), found, top)

    def test_what_the_task_bar_has_opened_is_recorded_and_what_a_window_with_files_has_is_not(self):
        """The tips of both have a class that every program can have."""
        files = self.of_it("CabinetWClass", (300, 1040, 900, 40))
        menu = self.of_it("#32768", (700, 800, 60, 40), opener=self.bar)
        for opener, found in ((self.bar, []), (self.behind, []), (menu, []),
                              (files, ["Windows Explorer"]), (None, ["Windows Explorer"])):
            tip = self.of_it("Xaml_WindowedPopupClass", (700, 980, 60, 40), opener=opener)
            self.assertEqual(self.left_out(tip, menu, self.bar, files, self.behind), found,
                             opener and opener.kind)

    def test_a_window_that_another_program_ties_to_the_task_bar_stays_its_own(self):
        vault = Made(20, "Example Bank", (700, 600, 300, 400), opener=self.bar)
        self.assertEqual([(one.app, one.title) for one in self.look(vault, self.bar)],
                         [("Vault.exe", "Example Bank"), ("", "")])

    def test_the_view_of_all_windows_is_left_out(self):
        for kind in sorted(IN_SMALL):
            for opener in (None, self.bar):
                view = self.of_it(kind, (0, 0, 9, 9), opener=opener)
                self.assertEqual(self.left_out(view, self.bar, self.behind), ["Windows Explorer"],
                                 kind)


class InATerminal(Case):
    """Windows 11 opens a console program in the Terminal. The program has a window then that nobody
    sees, and the Terminal has opened that one."""

    def setUp(self):
        super().setUp()
        self.desktop.programs |= {40: "C:\\Windows\\System32\\cmd.exe",
                                  50: "C:\\Apps\\WindowsTerminal.exe"}
        self.desktop.packages = {50: "Example.Terminal_1!App"}
        self.enterContext(mock.patch.object(W, "in_the_menu",
                                            lambda _: time.sleep(0.2) or "Terminal"))
        self.terminal = Made(50, "Command Prompt", kind="CASCADIA_HOSTING_WINDOW_CLASS")

    def prompt(self, **how):
        return Made(40, box=(0, 0, 0, 0), kind="PseudoConsoleWindow", **how)

    def of(self, app, *windows):
        self.desktop.windows = [*windows]
        return W.terminals(app)

    def test_the_terminal_that_shows_a_console_program_is_known(self):
        there = [self.terminal, *(self.prompt(opener=self.terminal) for _ in range(2))]
        self.assertEqual(self.of("CMD.exe", *there), [("WindowsTerminal.exe", "Terminal")])
        for other in ("WindowsTerminal.exe", "powershell.exe"):
            self.assertEqual(self.of(other, *there), [], other)

    def test_there_is_none_for_a_program_that_has_a_window_of_its_own(self):
        """As the Command Prompt in the console window that Windows had before. One that is hidden
        is none."""
        prompt, own = self.prompt(opener=self.terminal), Made(40, kind="ConsoleWindowClass")
        hidden = Made(40, kind="IME", visible=False)
        for there in ((own,), (prompt, self.terminal, own), (own, self.terminal, prompt)):
            self.assertEqual(self.of("cmd.exe", *there), [])
        self.assertEqual(len(self.of("cmd.exe", hidden, self.terminal, prompt)), 1)

    def test_nor_where_no_terminal_has_opened_that_window(self):
        for prompt in (self.prompt(), self.prompt(opener=self.terminal, visible=False)):
            self.assertEqual(self.of("cmd.exe", self.terminal, prompt), [])


class Programs(Case):
    def test_a_program_that_says_nothing_of_itself_is_named_by_its_file(self):
        for said in (None, "", "  "):
            self.desktop.descriptions["C:\\Apps\\Vault.exe"] = said
            W.PROGRAMS.clear()
            self.assertEqual(self.apps(Made(20)), [("Vault.exe", "Vault")])

    def test_a_store_application_is_told_by_its_own_process_and_not_by_its_frame(self):
        self.desktop.programs |= {30: "C:\\Windows\\System32\\ApplicationFrameHost.exe",
                                  40: "C:\\Program Files\\WindowsApps\\Vault\\VaultApp.exe"}
        inside = Made(40, kind="Windows.UI.Core.CoreWindow")
        frame = Made(30, "Vault", kind="ApplicationFrameWindow", inside=inside)
        self.assertEqual(self.apps(frame), [("VaultApp.exe", "VaultApp")])
        # While it starts, its window is not in the frame yet.
        frame.inside = None
        self.assertEqual(self.apps(frame), [("ApplicationFrameHost.exe", "ApplicationFrameHost")])

    def test_a_window_that_stands_for_one_that_does_not_answer_is_that_programs(self):
        """Windows shows what stood in it last, in a window of its own."""
        self.desktop.programs[50] = "C:\\Windows\\System32\\dwm.exe"
        ghost = Made(50, "Vault (Not Responding)", kind="Ghost", behind=Made(20, "Vault"))
        self.assertEqual(self.apps(ghost), [("Vault.exe", "Vault")])
        ghost.behind = None
        self.assertEqual(self.apps(ghost), [("dwm.exe", "dwm")])

    def test_the_file_of_a_program_is_asked_for_once_while_it_has_a_window(self):
        for _ in range(3):
            self.assertEqual(self.apps(Made(20), Made(20), Made(10)),
                             [("Vault.exe", "Vault")] * 2 + [("Editor.exe", "Example Editor")])
        self.assertEqual(self.desktop.called("QueryFullProcessImageNameW"), 2)
        self.assertEqual(self.desktop.called("GetFileVersionInfoSizeW"), 2)

    def test_a_number_that_windows_gives_to_another_process_is_that_processs(self):
        """Windows gives it away once nobody holds a handle of the old one, so the look holds one
        for as long as the process has a window."""
        self.look(Made(20), Made(10))
        self.assertEqual(sorted(self.desktop.open.values()), [10, 20])
        self.look(Made(10))
        self.assertEqual(sorted(self.desktop.open.values()), [10])
        self.desktop.programs[20] = "C:\\Apps\\Browser.exe"
        self.assertEqual(self.apps(Made(20)), [("Browser.exe", "Browser")])

    def test_a_program_that_nobody_may_open_has_no_name(self):
        self.desktop.refused = {20}
        self.assertEqual(self.apps(Made(20), Made(10)),
                         [("", ""), ("Editor.exe", "Example Editor")])
        self.assertEqual(sorted(self.desktop.open.values()), [10])


class Packages(Case):
    """The programs that Windows has as packages, which a person knows by the Start menu. It answers
    when the test says so."""

    PAINT, CLOCK = "Example.Paint_1!App", "Example.Clock_1!App"

    def setUp(self):
        super().setUp()
        self.desktop.programs |= {30: "C:\\Packages\\mspaint.exe", 40: "C:\\Packages\\Time.exe"}
        self.desktop.descriptions["C:\\Packages\\Time.exe"] = "Time"
        self.desktop.packages = {30: self.PAINT, 40: self.CLOCK}
        self.menu = {self.PAINT: "Paint", self.CLOCK: "Clock"}
        self.asked, self.answers = [], threading.Event()
        self.addCleanup(self.answers.set)
        self.enterContext(mock.patch.object(W, "in_the_menu", self.in_the_menu))

    def in_the_menu(self, identity):
        self.asked.append(identity)
        self.answers.wait(20)
        return self.menu.get(identity, "")

    def told(self):
        """Have the menu answer, and wait until each program has its answer."""
        self.answers.set()
        self.assertTrue(W.named())

    def test_it_is_called_as_the_start_menu_calls_it_and_no_look_waits_for_that(self):
        """Also where its file says something."""
        there = Made(30), Made(40), Made(30), Made(10)
        for _ in range(3):
            self.assertEqual(self.apps(*there), [
                ("mspaint.exe", "mspaint"), ("Time.exe", "Time"), ("mspaint.exe", "mspaint"),
                ("Editor.exe", "Example Editor")])
        self.told()
        self.assertEqual(self.apps(*there), [
            ("mspaint.exe", "Paint"), ("Time.exe", "Clock"), ("mspaint.exe", "Paint"),
            ("Editor.exe", "Example Editor")])
        self.assertEqual(sorted(self.asked), [self.CLOCK, self.PAINT], "each process once")

    def test_the_explorer_is_called_so_too_although_it_is_no_package(self):
        self.desktop.programs[60] = "C:\\Windows\\Explorer.EXE"
        self.desktop.descriptions["C:\\Windows\\Explorer.EXE"] = "Explorador de Windows"
        self.menu["Microsoft.Windows.Explorer"] = "Explorador de archivos"
        there = Made(60), Made(10), Made(60)
        self.assertEqual(self.apps(*there), [
            ("Explorer.EXE", "Explorador de Windows"), ("Editor.exe", "Example Editor"),
            ("Explorer.EXE", "Explorador de Windows")])
        self.told()
        self.assertEqual(self.apps(*there), [
            ("Explorer.EXE", "Explorador de archivos"), ("Editor.exe", "Example Editor"),
            ("Explorer.EXE", "Explorador de archivos")])
        self.assertEqual(self.asked, ["Microsoft.Windows.Explorer"])

    def test_one_that_the_start_menu_does_not_have_is_called_by_its_file(self):
        self.menu = {}
        self.look(Made(30), Made(40))
        self.told()
        self.assertEqual(self.apps(Made(30), Made(40)),
                         [("mspaint.exe", "mspaint"), ("Time.exe", "Time")])

    def test_what_is_left_out_goes_by_the_file_before_the_answer_and_after_it(self):
        listed = {"apps": {"mspaint.exe"}, "titles": ()}
        for name in ("mspaint", "Paint"):
            [found] = front.left_out(self.look(Made(30)), [(0, 0, *SCREEN)], listed)
            self.assertEqual(front.called(found, listed), name)
            self.told()

    def test_an_answer_that_comes_after_its_program_has_gone_names_no_other_one(self):
        self.look(Made(30))
        late = W.PROGRAMS[30].asks
        self.look(Made(10))
        self.desktop.programs[30], self.desktop.packages = "C:\\Apps\\Vault.exe", {}
        self.look(Made(30))
        self.answers.set()
        late.join(20)
        self.assertEqual(self.apps(Made(30)), [("Vault.exe", "Vault")])
        self.assertFalse(W.named(), "nobody asks the menu for a program of no package")

    def test_the_log_has_the_name_of_the_start_menu_alone_where_that_comes_in_a_moment(self):
        """A window counts there once it has been in front for a second."""
        with tempfile.TemporaryDirectory() as tmp:
            log = front_log.Log(tmp)
            for at in (0.0, 0.5, 1.0, 1.6):
                [one] = self.look(Made(30, "Untitled"))
                log.look(1773483300 + at, (one.app, one.name, one.title))
                self.told()
            log.write()
            [file] = Path(tmp).glob("w-*.jsonl")
            lines = [json.loads(line) for line in file.read_text("utf-8").splitlines()]
        self.assertEqual([line["name"] for line in lines], ["Paint"])


class Browsers(Case):
    """What a browser is asked for beside the title of its window. In these tests a thread runs at
    the moment that it is started, or not before the test says so."""

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.dict(W.ASKED, clear=True))
        self.enterContext(mock.patch.dict(W.QUESTIONS, {"fox.exe": self.answer}, clear=True))
        self.desktop.programs |= {30: "C:\\Apps\\Fox.exe", 31: "C:\\Apps\\Fox.exe"}
        self.now, self.waits, self.started, self.asked = 100.0, False, [], []
        self.answers = {}           # by the handle: a text, or None for no answer
        self.enterContext(mock.patch.object(W, "threading", mock.Mock(Thread=self.thread)))
        self.enterContext(mock.patch.object(W, "time", mock.Mock(monotonic=lambda: self.now,
                                                                 sleep=self.sleep)))

    def answer(self, handle):
        self.asked.append(handle)
        return self.answers.get(handle, "")

    def thread(self, target, daemon):
        self.assertTrue(daemon, "a browser that hangs keeps no feeder")
        self.started.append(target)
        return mock.Mock(start=lambda: None if self.waits else target())

    def sleep(self, seconds):
        """The question goes on without an answer: the window goes after ten of them."""
        self.assertEqual(seconds, front.LOOK_SECONDS)
        self.assertLess(len(self.asked), 11, "a window that has gone is asked on")
        if len(self.asked) == 10:
            W.ASKED.clear()

    def said(self, *windows):
        return [(one.mark, one.new) for one in self.look(*windows)]

    def test_two_new_windows_of_one_browser_have_a_number_each(self):
        """By it the judge tells them from each other."""
        one, other = Made(30, "Fox"), Made(30, "Fox")
        for _ in range(2):
            self.assertEqual([row.number for row in self.look(one, other)],
                             [one.handle, other.handle])

    def test_an_answer_counts_for_as_long_as_the_window_is_there(self):
        one, other = Made(30, "Shelves - Fox"), Made(30, "Shelves - Fox")
        self.answers = {one.handle: "PRIVATE"}
        self.assertEqual(self.said(one, other), [("PRIVATE", False), ("", False)])
        for title in ("Tick 1 - Fox", "Tick 2 - Fox"):
            one.title = title
            self.assertEqual(self.said(one, other)[0], ("PRIVATE", False))
        one.minimized = True
        self.assertEqual(self.said(one, other), [("", False)])
        one.minimized, self.now = False, self.now + 60
        self.assertEqual(self.said(one, other)[0], ("PRIVATE", False))
        self.assertEqual(self.asked, [one.handle, other.handle], "each was asked once")

    def test_it_counts_also_while_the_window_has_no_title(self):
        """A browser can take the title away for a moment, and the window shows the same page."""
        one = Made(30, "Shelves - Fox")
        self.answers = {one.handle: "PRIVATE"}
        self.said(one)
        one.title = ""
        self.assertEqual(self.said(one), [("PRIVATE", False)])
        one.process = 31
        self.assertEqual(self.said(one), [("", False)], "a menu of another process")
        self.assertEqual(self.asked, [one.handle])

    def test_a_handle_that_stands_for_another_window_is_asked_anew(self):
        one = Made(30, "Shelves - Fox")
        self.answers = {one.handle: "PRIVATE"}
        self.said(one)
        self.answers = {}
        one.process = 31
        self.assertEqual(self.said(one), [("", False)], "another process")
        self.answers = {one.handle: "PRIVATE"}
        self.assertEqual(self.said(one), [("", False)])
        self.assertEqual(self.said(), [])
        self.assertEqual(self.said(one), [("PRIVATE", False)], "it was gone for a look")

    def test_no_look_waits_and_the_pictures_do_so_for_a_second(self):
        self.waits = True
        one = Made(30, "Shelves - Fox")
        for later, new in ((0, True), (0.9, True), (0.99, True), (1.0, False), (600, False)):
            self.now = 100.0 + later
            self.assertEqual(self.said(one), [(None, new)], later)
        self.assertEqual(len(self.started), 1, "one thread waits for the answer")
        self.answers = {one.handle: "PRIVATE"}
        self.started[0]()
        self.assertEqual(self.said(one), [("PRIVATE", False)], "it counts whenever it comes")

    def test_behind_that_second_the_window_is_left_out_for_ten_seconds_at_the_most(self):
        """The browser hangs, or the computer is busy. A window that never answers would leave out
        every picture for good otherwise."""
        self.waits = True
        one = Made(30, "Shelves - Fox")
        for later, late in ((0, False), (0.875, False), (1, True), (9.875, True), (10, False),
                            (600, False)):
            self.now = 100.0 + later
            self.assertEqual([each.late for each in self.look(one)], [late], later)

    def test_it_is_left_out_until_it_has_said_what_it_is(self):
        self.waits = True
        for said in ("PRIVATE", ""):
            self.now, one = 100.0, Made(30, "Shelves - Fox")
            self.look(one)
            self.now += 5
            self.assertTrue(self.look(one)[0].late)
            self.answers = {one.handle: said}
            self.started.pop()()
            self.assertEqual([(each.mark, each.late) for each in self.look(one)], [(said, False)])

    def test_the_picture_is_plain_meanwhile_and_the_log_has_no_title(self):
        """Where private windows are recorded, nobody has to know what the window is."""
        self.waits = True
        fox = {"fox.exe": {"ends": ["PRIVATE"], "first": []}}
        for private, plain in ((fox, True), ({}, False)):
            with self.subTest(private), tempfile.TemporaryDirectory() as directory:
                Path(directory, "list.json").write_text(json.dumps(
                    {"apps": ["vault.exe"], "titles": [], "private": private,
                     "keep_titles": True}), "utf-8")
                self.now, one = 100.0, Made(30, "Shelves - Fox", (0, 0, *SCREEN))
                self.desktop.windows, self.desktop.ahead = [one], one
                judge = front.Judge(W.look, [(0, 0, *SCREEN)], directory, gone_seconds=1.2)
                try:
                    judge.see()
                    self.now += 5
                    self.assertIs(judge.allows(time.monotonic()), not plain)
                    self.assertEqual(judge.told()["left_out"], ["Fox"] if plain else [])
                finally:
                    judge.close()
                noted = "".join(each.read_text("utf-8") for each in Path(directory).glob("w-*"))
                self.assertNotIn("Shelves" if plain else "left_out", noted)

    def test_a_dialog_of_windows_is_not_asked(self):
        """A browser opens one to choose a file, to save a page or to print. It has a title and
        never answers."""
        self.waits = True
        for later in (0, 5):
            self.now = 100.0 + later
            self.assertEqual([(one.mark, one.new, one.late)
                              for one in self.look(Made(30, "Open", kind="#32770"))],
                             [("", False, False)], later)
        self.assertEqual(self.started, [])

    def test_a_question_without_an_answer_is_asked_again_until_the_window_has_gone(self):
        one = Made(30, "Shelves - Fox")
        self.answers = {one.handle: None}
        self.look(one)
        self.assertEqual(self.asked, [one.handle] * 10)

    def test_only_a_window_with_a_title_is_asked_and_only_one_of_these_browsers(self):
        """A menu and a tip of a browser are windows too, and have none."""
        self.assertEqual(self.said(Made(30), Made(20, "Vault"), Made(10, "Fox")),
                         [("", False)] * 3)
        self.assertEqual(self.started, [])

    def test_the_browsers_that_are_asked_are_those_of_the_file(self):
        """Whoever is asked and not known there would be asked for nothing."""
        with mock.patch.object(leave_out, "SYSTEM", "windows"):
            known = leave_out.in_force(leave_out.List((), (), ()))["private"]
        self.assertLessEqual(set(QUESTIONS), set(known))
        self.assertEqual(QUESTIONS, {
            "firefox.exe": W.identifier, "chrome.exe": W.name_for_readers,
            "brave.exe": W.name_for_readers, "opera.exe": W.name_for_readers})


QUESTIONS = dict(W.QUESTIONS)


class ForACommand(Case):
    """`windows.look`, by which the commands print what is open."""

    def on_a_screen(self, width, height):
        """On a computer with one screen of this size, or without one that Windows names."""
        there = [windows.Monitor("", (0, 0, width, height), True, 0)] if width else []
        return mock.patch.object(windows, "monitors", return_value=there)

    def test_a_browser_gets_its_second_to_answer(self):
        waiting, looks = front.Window("fox.exe", "Fox", "Fox", (0, 0, 9, 9), True, True, None,
                                      True), []

        def look():
            looks.append(None)
            return [waiting if len(looks) < 4 else dataclasses.replace(waiting, mark="PRIVATE",
                                                                       new=False)]
        with self.on_a_screen(64, 48), mock.patch.object(windows.time, "sleep") as sleep, \
                mock.patch.object(W, "look", look):
            [found], _screen = windows.look({})
        self.assertEqual((found.mark, sleep.call_count), ("PRIVATE", 3))

    def test_the_start_menu_gets_a_moment_to_say_what_the_programs_are_called(self):
        """Whoever types the name that the log has is understood at once. A menu that hangs keeps
        no command."""
        self.desktop.programs[30] = "C:\\Packages\\mspaint.exe"
        self.desktop.packages = {30: "Example.Paint_1!App"}
        self.desktop.windows = [Made(30)]
        hangs = threading.Event()
        self.addCleanup(hangs.set)
        for answer, seconds, name in ((lambda _: time.sleep(0.2) or "Paint", 20, "Paint"),
                                      (lambda _: hangs.wait(20) and "Paint", 0.1, "mspaint")):
            W.PROGRAMS.clear()
            with self.on_a_screen(64, 48), mock.patch.object(W, "in_the_menu", answer), \
                    mock.patch.object(W, "MENU_SECONDS", seconds):
                began = time.monotonic()
                self.assertEqual([one.name for one in windows.look({})[0]], [name])
                self.assertLess(time.monotonic() - began, 10)

    def test_the_windows_and_the_screen_that_is_recorded(self):
        self.desktop.windows = [Made(20, "vault", (0, 0, 10, 10))]
        with self.on_a_screen(2560, 1440):
            found, screens = windows.look({"fps": 15})
        self.assertEqual(([one.app for one in found], screens),
                         (["Vault.exe"], [(0, 0, 2560, 1440)]))

    def test_a_sentence_where_windows_does_not_tell(self):
        refused = OSError(5, "Access is denied.")
        for size, side_effect, sentence in (
                ((1920, 1080), refused,
                 "Windows did not tell which windows are open: Access is denied."),
                ((0, 0), None, "Windows names no screen that could be recorded.")):
            with self.on_a_screen(*size), \
                    mock.patch.object(W, "look", side_effect=side_effect, return_value=[]):
                with self.assertRaises(OSError) as raised:
                    windows.look({})
            self.assertEqual(str(raised.exception), sentence)


OPENS = textwrap.dedent('''
    """Opens a window for the test that started it and does with it what the test writes."""
    import ctypes, sys, threading, time
    from ctypes import c_int, c_uint32, c_void_p, c_wchar_p
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    make = user32.CreateWindowExW
    make.restype = c_void_p
    make.argtypes = (c_uint32, c_wchar_p, c_wchar_p, c_uint32, c_int, c_int, c_int, c_int, c_void_p,
                     c_void_p, c_void_p, c_void_p)
    user32.ShowWindow.argtypes = c_void_p, c_int
    user32.SetWindowDisplayAffinity.argtypes = c_void_p, c_uint32
    user32.SetWindowRgn.argtypes = c_void_p, c_void_p, c_int
    def group(window, _number):
        """Give the window an identifier for the task bar, as Firefox does with a private one."""
        def guid(text):
            made = (ctypes.c_ubyte * 16)()
            ctypes.windll.ole32.CLSIDFromString(c_wchar_p(text), made)
            return bytes(made)
        store = c_void_p()
        words = ctypes.create_unicode_buffer("Example.Group;PrivateBrowsingAUMID")
        key = ctypes.create_string_buffer(guid("{9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3}")
                                          + (5).to_bytes(4, "little"), 20)
        value = (c_void_p * 3)(31, ctypes.addressof(words), None)      # VT_LPWSTR
        ctypes.windll.ole32.CoInitializeEx(None, 0)
        ctypes.windll.shell32.SHGetPropertyStoreForWindow(
            c_void_p(window), guid("{886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}"), ctypes.byref(store))
        table = ctypes.cast(ctypes.cast(store, ctypes.POINTER(c_void_p))[0],
                            ctypes.POINTER(c_void_p))
        ctypes.WINFUNCTYPE(c_int, c_void_p, c_void_p, c_void_p)(table[6])(store, key, value)
        ctypes.WINFUNCTYPE(c_int, c_void_p)(table[7])(store)
    region = ctypes.WinDLL("gdi32").CreateRectRgn
    region.restype = c_void_p
    # The window says its name to screen readers as a browser does, after `waits` seconds.
    oleacc, waits, kept = ctypes.WinDLL("oleacc"), [0], []
    ctypes.windll.ole32.CoInitializeEx(None, 2)
    ACCESSIBLE = (ctypes.c_ubyte * 16)()
    ctypes.windll.ole32.CLSIDFromString("{618736E0-3C3D-11CF-810C-00AA00389B71}", ACCESSIBLE)
    procedure = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, c_void_p, c_uint32, ctypes.c_size_t,
                                   ctypes.c_ssize_t)
    user32.DefWindowProcW.restype = ctypes.c_ssize_t
    user32.DefWindowProcW.argtypes = c_void_p, c_uint32, ctypes.c_size_t, ctypes.c_ssize_t
    user32.SetWindowLongPtrW.argtypes = c_void_p, c_int, procedure
    oleacc.CreateStdAccessibleObject.argtypes = c_void_p, c_uint32, c_void_p, c_void_p
    oleacc.LresultFromObject.argtypes = c_void_p, ctypes.c_size_t, c_void_p
    oleacc.LresultFromObject.restype = ctypes.c_ssize_t
    @procedure
    def answers(window, message, first, second):
        if message != 0x3D or second & 0xFFFFFFFF != 0xFFFFFFFC:
            return user32.DefWindowProcW(window, message, first, second)
        time.sleep(waits[0])
        there = c_void_p()
        oleacc.CreateStdAccessibleObject(window, 0xFFFFFFFC, ACCESSIBLE, ctypes.byref(there))
        kept.append(there)
        return oleacc.LresultFromObject(ACCESSIBLE, first, there)
    def answer(window, seconds):
        waits[0] = seconds
        user32.SetWindowLongPtrW(window, -4, answers)      # GWLP_WNDPROC
    class Kind(ctypes.Structure):       # WNDCLASSW
        _fields_ = [("style", c_uint32), ("procedure", c_void_p), ("extra", c_int),
                    ("window_extra", c_int), ("instance", c_void_p), ("icon", c_void_p),
                    ("cursor", c_void_p), ("brush", c_void_p), ("menu", c_wchar_p),
                    ("name", c_wchar_p)]
    user32.DestroyWindow.argtypes = (c_void_p,)
    view = "XamlExplorerHostIslandWindow"
    user32.RegisterClassW(ctypes.byref(Kind(
        procedure=ctypes.cast(user32.DefWindowProcW, c_void_p), name=view)))
    def flash(_window, milliseconds):
        """Show a window of the class in which Windows shows the others in small, for so long."""
        shown = make(0x08000000, view, None, 0x90000000, 40, 30, 20, 10, None, None, None, None)
        time.sleep(milliseconds / 1000)
        user32.DestroyWindow(shown)
    does = {"show": user32.ShowWindow, "keep": user32.SetWindowDisplayAffinity, "group": group,
            "name": user32.SetWindowTextW, "answer": answer, "flash": flash,
            "cut": lambda window, side: user32.SetWindowRgn(window, region(0, 0, side, side), 1)}
    # A visible window without a border, which takes the front from nobody (WS_EX_NOACTIVATE).
    window = make(0x08000000 | int(sys.argv[2], 16), "STATIC", sys.argv[1], 0x90000000,
                  40, 30, 200, 100, None, None, None, None)
    print("made" if window else f"refused: {ctypes.get_last_error()}", flush=True)
    def obey():
        for line in sys.stdin:
            what, number = line.split()
            does[what](window, int(number) if what != "name" else None)
            print("done", flush=True)
    threading.Thread(target=obey, daemon=True).start()
    message = (ctypes.c_ubyte * 48)()
    while user32.GetMessageW(message, None, 0, 0) > 0:
        user32.DispatchMessageW(message)
''')


class TheLastTouch(Case):
    def test_it_is_for_how_many_seconds_nobody_has_touched_a_key_or_the_mouse(self):
        """The clock of Windows begins again after 49.7 days, and the last touch can lie before
        that. A program that moves the mouse can say that it did so in a moment to come."""
        again, day = 2 ** 32, 24 * 3600 * 1000
        for touched, now, seconds in (
                (1000, 1000, 0), (1000, 61016, 60.016), (0, 30 * day, 2592000),
                (again - 30000, again + 31000, 61), (again - 1, again, 0.001),
                (1016, 1000, 0), (again + 5, again - 5, 0), (59999, 0, 0)):
            self.desktop.touched, self.desktop.ticks = touched, now
            with self.subTest(touched=touched, now=now):
                self.assertEqual(W.idle(), seconds)

    def test_where_windows_does_not_say_it_nobody_knows(self):
        self.desktop.touched = None
        self.assertIsNone(W.idle())


@unittest.skipUnless(sys.platform == "win32", "needs Windows")
class OnWindows(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(W, "VIEWS", W.Views()))
        self.addCleanup(self.end)

    def post(self, number, first=0):
        """A message to the thread that hears of the views."""
        W.function("user32", "PostThreadMessageW", ctypes.c_int, ctypes.c_uint32, ctypes.c_uint32,
                   ctypes.c_size_t, ctypes.c_ssize_t)(W.VIEWS.number, number, first, 0)

    def end(self):
        if W.VIEWS.number:
            self.post(0x12)         # WM_QUIT
        if W.VIEWS.thread:
            W.VIEWS.thread.join(20)
            self.assertFalse(W.VIEWS.thread.is_alive())

    def open(self, title, style="0"):
        child = subprocess.Popen([sys.executable, "-B", "-c", OPENS, title, style],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)

        def end():
            child.kill()
            child.communicate()
        self.addCleanup(end)
        said = child.stdout.readline().strip()
        if said != "made":
            self.skipTest(f"this session has no desktop for a window ({said})")
        return child

    def tell(self, child, command):
        child.stdin.write(f"{command}\n")
        child.stdin.flush()
        self.assertEqual(child.stdout.readline().strip(), "done")

    def find(self, title, there=True, seconds=20):
        """The test's own window in a look, once it is there, or gone."""
        until = time.monotonic() + seconds
        while True:
            found = [one for one in W.look() if one.title == title]
            if bool(found) == there or time.monotonic() > until:
                return found
            time.sleep(0.05)

    def test_windows_says_for_how_long_nobody_has_touched_the_computer(self):
        """Its clock counts in steps of 16 milliseconds. Whoever runs the tests can touch a key
        meanwhile, and the time begins again then."""
        before = W.idle()
        time.sleep(0.5)
        after = W.idle()
        self.assertGreaterEqual(before, 0)
        self.assertTrue(before + 0.4 <= after <= before + 30 or 0 <= after < 0.6, (before, after))

    def test_a_window_is_in_the_look_while_it_is_on_the_screen(self):
        child = self.open("JobOS test window")
        (one,) = self.find("JobOS test window")
        self.assertRegex(one.app.lower(), r"^python.*\.exe$")
        self.assertTrue(one.name)
        self.assertEqual((one.solid, one.front), (True, False))
        self.assertGreater(one.box[2] * one.box[3], 0)
        self.tell(child, "show 0")      # SW_HIDE
        self.assertEqual(self.find("JobOS test window", there=False), [])
        self.tell(child, "show 4")      # SW_SHOWNOACTIVATE
        self.assertEqual(len(self.find("JobOS test window")), 1)
        self.tell(child, "show 7")      # SW_SHOWMINNOACTIVE
        self.assertEqual(self.find("JobOS test window", there=False), [])

    def test_the_class_of_a_window_is_told(self):
        self.open("JobOS class test window")
        self.find("JobOS class test window")
        [handle] = [one for one in W.every() if self.title(one) == "JobOS class test window"]
        self.assertEqual(W.class_of(handle), "Static")

    def minimized(self, title):
        """A window that no look has but one that counts every window."""
        child = self.open(title)
        self.assertEqual(len(self.find(title)), 1)
        self.tell(child, "show 7")      # SW_SHOWMINNOACTIVE
        self.assertEqual(self.find(title, there=False), [])
        return child

    def looks(self, title):
        """Whether the next look has the window, and whether the one after it does."""
        return [any(one.title == title for one in W.look()) for _ in range(2)]

    def test_a_view_that_was_there_for_a_moment_is_in_the_next_look_alone(self):
        child = self.minimized("JobOS small test window")
        for milliseconds in (0, 1, 20) * 10:
            self.tell(child, f"flash {milliseconds}")
            self.assertEqual(self.looks("JobOS small test window"), [True, False], milliseconds)

    def test_a_view_is_known_although_the_thread_that_hears_of_it_is_held_up(self):
        """It has an old question to answer and waits for the lock, while the view comes up and the
        look asks. Windows gives it the new question first, and the word of the view after that."""
        child = self.minimized("JobOS held test window")
        for _ in range(5):
            with W.VIEWS.answers:
                self.post(W.QUESTION, W.VIEWS.asked)
                time.sleep(0.1)
                self.tell(child, "flash 0")
                self.assertEqual(self.looks("JobOS held test window"), [True, False])

    def test_the_thread_that_hears_of_the_views_is_started_again(self):
        child = self.minimized("JobOS lost test window")
        self.end()
        with contextlib.redirect_stderr(io.StringIO()) as log, \
                mock.patch.object(W, "AGAIN_SECONDS", 0):
            self.assertEqual(self.looks("JobOS lost test window"), [False, False])
        self.assertEqual(log.getvalue().count("\n"), 1)
        self.tell(child, "flash 0")
        self.assertEqual(self.looks("JobOS lost test window"), [True, False])

    def test_the_start_menu_says_what_an_application_is_called_and_leaves_no_handle_behind(self):
        """The settings of Windows are a package on every computer, with a name in its language."""
        settings = "windows.immersivecontrolpanel_cw5n1h2txyewy!microsoft.windows." \
                   "immersivecontrolpanel"
        name = W.in_the_menu(settings)
        self.assertTrue(name)
        self.assertEqual(W.in_the_menu("Example.Nothing_1!App"), "")
        me, count, kernel32 = ctypes.c_void_p(-1), ctypes.c_uint32(), ctypes.WinDLL("kernel32")
        kernel32.GetProcessHandleCount(me, ctypes.byref(count))
        before = count.value
        for _ in range(30):
            self.assertEqual(W.in_the_menu(settings), name)
        kernel32.GetProcessHandleCount(me, ctypes.byref(count))
        self.assertLess(count.value, before + 20)

    def test_a_window_that_shows_what_is_behind_it_is_not_solid(self):
        self.open("JobOS layered test window", "80000")
        (one,) = self.find("JobOS layered test window")
        self.assertFalse(one.solid)

    def test_a_window_that_no_picture_has_has_no_place_and_one_that_is_cut_is_not_solid(self):
        child = self.open("JobOS kept test window")
        for command, placed, solid in (
                ("keep 0", True, True), ("keep 1", False, False), ("keep 17", False, False),
                ("keep 0", True, True), ("cut 50", True, False)):
            self.tell(child, command)       # WDA_MONITOR is 1, WDA_EXCLUDEFROMCAPTURE is 17
            (one,) = self.find("JobOS kept test window")
            self.assertEqual((one.box[2] * one.box[3] > 0, one.solid), (placed, solid), command)

    def test_the_identifier_of_a_window_is_told(self):
        """One that the program gave it, none for another window, and no answer for no window."""
        child = self.open("JobOS grouped test window")
        self.find("JobOS grouped test window")
        [handle] = [one for one in W.every() if self.title(one) == "JobOS grouped test window"]
        ole32 = ctypes.WinDLL("ole32")
        ole32.CoInitializeEx(None, 0)
        self.addCleanup(ole32.CoUninitialize)
        self.assertEqual(W.identifier(handle), "")
        self.tell(child, "group 0")
        self.assertEqual(W.identifier(handle), "Example.Group;PrivateBrowsingAUMID")
        self.assertIsNone(W.identifier(0))

    def test_a_window_says_its_name_to_a_screen_reader(self):
        """The one that it gives itself, as a browser does, and nothing in the place of an answer:
        Windows would say the title of a window that gives none."""
        child = self.open("JobOS read test window")
        self.find("JobOS read test window")
        [handle] = [one for one in W.every() if self.title(one) == "JobOS read test window"]
        ole32 = ctypes.WinDLL("ole32")
        ole32.CoInitializeEx(None, 0)
        self.addCleanup(ole32.CoUninitialize)
        self.assertIsNone(W.name_for_readers(handle), "it does not answer by itself")
        self.tell(child, "answer 0")
        self.assertEqual(W.name_for_readers(handle), "JobOS read test window")
        self.tell(child, "name 0")
        self.assertIsNone(W.name_for_readers(handle), "it has no name yet")
        self.assertIsNone(W.name_for_readers(0))

    def test_a_window_that_hangs_costs_the_question_a_second_and_a_look_nothing(self):
        child = self.open("JobOS slow test window")
        [mine] = self.find("JobOS slow test window")
        [handle] = [one for one in W.every() if self.title(one) == "JobOS slow test window"]
        self.tell(child, "answer 4")
        began = time.monotonic()
        self.assertIsNone(W.name_for_readers(handle))
        self.assertLess(time.monotonic() - began, 2)
        self.addCleanup(W.ASKED.clear)
        with mock.patch.dict(W.QUESTIONS, {mine.app.lower(): W.name_for_readers}):
            began = time.monotonic()
            [mine] = self.find("JobOS slow test window")
            self.assertLess(time.monotonic() - began, 0.5)
            self.assertEqual((mine.mark, mine.new), (None, True))

    def settle(self):
        """Wait until each browser that is open has answered, and the Start menu for every program
        of a package. The first question starts up COM in this process, which keeps the handles that
        it opens for that."""
        W.named()
        end = time.monotonic() + 10
        while any(one.said is None for one in list(W.ASKED.values())):
            self.assertLess(time.monotonic(), end, "a browser did not answer")
            time.sleep(0.02)

    def test_a_question_leaves_no_handle_behind(self):
        """Fifty questions to a window of this test, each on a thread of its own."""
        self.open("JobOS asked test window")
        [mine] = self.find("JobOS asked test window")
        [handle] = [one for one in W.every() if self.title(one) == "JobOS asked test window"]
        me, count = ctypes.c_void_p(-1), ctypes.c_uint32()
        kernel32 = ctypes.WinDLL("kernel32")
        with mock.patch.dict(W.QUESTIONS, {mine.app.lower(): W.identifier}):
            for turn in range(51):
                W.ASKED.clear()
                W.look()
                self.settle()
                self.assertEqual(W.ASKED[handle].said, "")
                if turn == 0:
                    kernel32.GetProcessHandleCount(me, ctypes.byref(count))
                    before = count.value
        kernel32.GetProcessHandleCount(me, ctypes.byref(count))
        self.assertLess(count.value, before + 20)

    def title(self, handle):
        room = ctypes.create_unicode_buffer(100)
        W.function("user32", "GetWindowTextW", ctypes.c_int, ctypes.c_void_p, ctypes.c_wchar_p,
                   ctypes.c_int)(handle, room, 100)
        return room.value

    def test_a_look_costs_little_and_leaves_no_handle_behind(self):
        count = ctypes.c_uint32()
        kernel32 = ctypes.WinDLL("kernel32")
        me = ctypes.c_void_p(-1)
        W.look()
        self.settle()
        kernel32.GetProcessHandleCount(me, ctypes.byref(count))
        before, began = count.value, time.perf_counter()
        for _ in range(100):
            W.look()
        spent = time.perf_counter() - began
        kernel32.GetProcessHandleCount(me, ctypes.byref(count))
        self.assertLess(count.value, before + 20)
        self.assertLess(spent / 100, 0.1)


if __name__ == "__main__":
    unittest.main()
