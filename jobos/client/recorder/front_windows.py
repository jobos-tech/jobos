"""The look at the windows on Windows (`jobos.client.recorder.front` says what a look is for).

Windows is asked for every window, from the one in front to the one farthest back, and for each that
is on the screen: which program made it, where it is, and whether it hides what is behind it. An
ordinary program may ask all of that, also of the windows of a program that runs with an
administrator's rights.

The system is reached through `ctypes` alone, and only inside the functions, so the module imports
on every system.
"""

from __future__ import annotations

import ctypes
import functools
import sys
import threading
import time
from ctypes import byref, c_int, c_size_t, c_ssize_t, c_uint32, c_ushort, c_void_p, c_wchar_p

from jobos.client.recorder import front
from jobos.client.recorder.windows import GUID, call, function, last_error, release

GONE_SECONDS = 1.2
"""How long a picture can still show a window after the first look that does not have it any more
(`front.Judge`). Windows says at once that a window is minimized or closed, and only then shrinks it
toward the task bar or fades it out. On a slow computer without a graphics chip, pictures showed a
minimized window for up to 0.87 seconds after the last look that had it. This is a third more."""

SHOWS_THROUGH = 0x00080000 | 0x00000020
"""WS_EX_LAYERED and WS_EX_TRANSPARENT: the styles of a window through which the one behind it can
show."""

PREVIEWS = frozenset({
    "XamlExplorerHostIslandWindow",                     # Windows 11
    "MultitaskingViewFrame", "TaskListThumbnailWnd",    # Windows 10
})
"""The classes of the windows in which Windows shows the others in small: Alt+Tab, the task view
and the pictures over the task bar. Windows 11 also shows the layouts for a window and the name of a
virtual desktop in one, for a moment."""

TASK_VIEW = "Windows.UI.Core.CoreWindow"
"""The class of the task view on Windows 10. The start menu, the search, the calendar and others
have the same one, so `is_task_view` tells them apart.

There the task view shows more than the windows: below them stand cards of what was open earlier,
also of programs that have been closed. No look can say what is on those."""

MORE = front.Window("explorer.exe", "Task View", "", (-32768, -32768, 65535, 65535), False, False,
                    shows_more=True)
"""What a look has for the task view of Windows 10, at any place of any screen."""

COMES_UP = 0x8002, 0x8018
"""EVENT_OBJECT_SHOW and EVENT_OBJECT_UNCLOAKED: what Windows says of a window that is shown, and of
one that was there and drawn nowhere until then."""

QUESTION = 0x8000
"""WM_APP, the message by which a look asks the thread of `Views`."""

AGAIN_SECONDS = 10.0
"""How often that thread is started at the most, where it has ended."""

SURFACES = PREVIEWS | {
    "Shell_TrayWnd", "Shell_SecondaryTrayWnd",      # the task bar, on the first and other screens
    "NotifyIconOverflowWindow", "TopLevelWindowForOverflowXamlIsland",      # behind the arrow
    "Progman", "WorkerW",                           # the desktop
}
"""The classes of the windows of Windows itself that a person passes through on the way from one
application to another. None of them counts as the one in front. They are told by their class,
because their titles are in the language of the system or empty."""

DESKTOP = SURFACES - PREVIEWS
"""Those of them that belong to the desktop itself. They are windows of the Explorer, as those with
files are, and nobody can close them. So a look has them without an application. Otherwise the
Explorer on the list would leave out every picture."""

ANYWHERE = -32768, -32768, 32767, 32767
"""The edges of a window that can be at any place of any screen."""

WITHHELD = 0x1, 0x11
"""WDA_MONITOR and WDA_EXCLUDEFROMCAPTURE. With one of them a program keeps a window of its own out
of every picture of the screen, as some password managers do. A person sees the window, and a
picture has a black place there, or what is behind it. The small pictures of `PREVIEWS` have a black
field for it with its title over that, and the title is in a picture of the screen."""

NOWHERE = 0, 0, 0, 0
"""The edges of a window that is in no picture."""

CONSOLE = "PseudoConsoleWindow"
"""The class of the window that a console program has while a terminal shows what it writes. Nobody
sees that window, and the one of the terminal has opened it."""

LONGEST = 32767
"""How many characters of a title are read, which is as many as a window has at the most. What tells
a private window stands at the end of its title, however long the one of the page is."""

PROGRAMS: dict[int, Program] = {}
"""The program of each process that had a window in the last look, by the number of the process."""

EXPLORER = "Microsoft.Windows.Explorer"
"""By which identifier the Start menu has the Explorer. It is no package, and its file says another
name than the menu."""

SYSTEM_FILES = "{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\"
"""With what the identifier begins by which the Start menu has a program from the directory of the
system (FOLDERID_System). The path of its file from there follows."""

MENU_SECONDS = 5.0
"""How long a command waits at the most for what the Start menu calls the programs (`named`)."""

ASKED: dict[int, Asked] = {}
"""What each window of a browser has been asked, by its handle and for as long as it is there."""


def look() -> list[front.Window]:
    """The windows that are on the screen at this moment, from front to back.

    While Windows shows small pictures of the windows (`PREVIEWS`), one that is minimized, covered
    or on another virtual desktop can be seen in such a picture. Every window is in the look then,
    with no place of its own, and none covers another. So it is once more where Windows did that
    since the last look (`Views`): a picture can have been taken meanwhile. In the same way `MORE`
    is the first window of a look while the task view of Windows 10 is there.

    The desktop itself and the task bar are in the look with their place alone (`of_the_desktop`).

    A window that its program keeps out of pictures (`WITHHELD`) is in the look without a place. So
    nothing is left out for it, and it is still known which program has it and that it is in front.
    Among the small pictures it counts as any other one, because its title stands there.

    A window of a browser that says more of itself than its title (`QUESTIONS`) is asked for that
    when a look finds it first, and no look waits for the answer.

    Raises OSError where Windows does not tell them. No two threads may be in it at once.
    """
    visible = function("user32", "IsWindowVisible", c_int, c_void_p)
    minimized = function("user32", "IsIconic", c_int, c_void_p)
    exists = function("user32", "IsWindow", c_int, c_void_p)
    ask = function("dwmapi", "DwmGetWindowAttribute", c_int, c_void_p, c_uint32, c_void_p,
                   c_uint32)
    room = ctypes.create_unicode_buffer(LONGEST + 1)

    def titled(handle):
        room.value = ""
        function("user32", "GetWindowTextW", c_int, c_void_p, c_wchar_p, c_int)(
            handle, room, len(room))
        return room.value

    def cloaked(handle):
        """Whether Windows draws it nowhere, as one on another virtual desktop."""
        value = c_uint32()
        ask(handle, 14, byref(value), 4)        # DWMWA_CLOAKED
        return value.value != 0
    # In this order, so that no view falls between the two. One that has gone before the search was
    # told of before it went. The other way round, Windows would have to tell of a view before it
    # can be seen.
    in_small = any(visible(handle) and not cloaked(handle) for handle in previews())
    task_view = any(visible(handle) and not cloaked(handle) and is_task_view(handle)
                    for handle in task_views())
    came = VIEWS.been()
    in_small, task_view = came[0] or in_small, came[1] or task_view
    ahead = function("user32", "GetForegroundWindow", c_void_p)()
    found, processes, there = [], set(), every()
    for handle in ASKED.keys() - set(there):
        del ASKED[handle]
    for handle in there:
        if not visible(handle) or not in_small and (minimized(handle) or cloaked(handle)):
            continue
        box = (c_int * 4)()
        # DWMWA_EXTENDED_FRAME_BOUNDS: in the pixels of the screen, whatever its zoom is.
        placed = ask(handle, 9, byref(box), 16) == 0
        if not placed and not exists(handle):
            continue        # it went a moment ago
        placed, shown = placed and not in_small, affinity(handle)
        left, top, right, bottom = (NOWHERE if shown in WITHHELD and not in_small else
                                    box if placed else ANYWHERE)
        kind = class_of(handle)
        process = maker(handle, kind)
        processes.add(process)
        app, name, title = ("", "", "") if of_the_desktop(handle, kind, process) else (
            *program(process), titled(handle))
        found.append(front.Window(
            app, name, title, (left, top, right - left, bottom - top),
            placed and shown == 0 and covers(handle), handle == ahead and kind not in SURFACES,
            *says(handle, process, kind, app, title), number=handle))
    for process in PROGRAMS.keys() - processes:
        function("kernel32", "CloseHandle", c_int, c_void_p)(PROGRAMS.pop(process).handle)
    return [MORE, *found] if task_view else found


def idle() -> float | None:
    """For how many seconds nobody has touched a key or the mouse in this session, and None where
    Windows does not say it.

    Windows gives the moment of the last touch by a clock that counts thousandths of a second and
    begins again after 49.7 days. A program that moves the mouse can give that moment itself, also
    one that is still to come. Up to a minute of that is taken for this moment."""
    last = LastInput(ctypes.sizeof(LastInput))
    if not function("user32", "GetLastInputInfo", c_int, c_void_p)(byref(last)):
        return None
    passed = (function("kernel32", "GetTickCount", c_uint32)() - last.time) % 2 ** 32
    return 0.0 if passed > 2 ** 32 - 60_000 else passed / 1000


class LastInput(ctypes.Structure):
    """LASTINPUTINFO."""

    _fields_ = [("size", c_uint32), ("time", c_uint32)]


class Views:
    """Whether Windows has shown the windows in small (`PREVIEWS`), also for less than the time
    between two looks, as with a short Alt+Tab.

    Windows says of every window that comes up that it does (`SetWinEventHook`). It says so to the
    thread that has asked for it, and only while that one takes its messages, so a thread does
    nothing else. It asks each such window for its class at once, and counts those in which Windows
    shows the others. One that has gone by then cannot be asked what it was, and is counted too.

    Where Windows does not say it, or the thread has ended, a look knows of a view that is there at
    that moment and of no other. The log says so once, and the thread is started again."""

    def __init__(self) -> None:
        self.thread: threading.Thread | None = None
        self.number = 0                     # by which Windows knows it, 0 while it hears nothing
        self.tried = float("-inf")          # when it was started last
        self.why = ""                       # why it hears nothing
        self.said = False                   # and whether the log says so
        # The views until now, and those that a look has had. The second number is that of the task
        # views of Windows 10, which the first one leaves out.
        self.count = self.known = 0, 0
        self.asked = self.answered = 0      # the last question to the thread, and its last answer
        self.answers = threading.Condition()

    def been(self) -> tuple[bool, bool]:
        """Whether such a view came up since this was asked last, and whether the task view of
        Windows 10 did (`TASK_VIEW`). No two threads may ask at once.

        The word of it can still be on its way. So the thread is asked as well, and it answers once
        it has taken everything that Windows had sent it by then. Where no answer comes in time,
        nobody can tell, and that is a yes."""
        if not self.hears():
            return False, False
        self.asked += 1
        function("user32", "PostThreadMessageW", c_int, c_uint32, c_uint32, c_size_t, c_ssize_t)(
            self.number, QUESTION, self.asked, 0)
        with self.answers:
            told = self.answers.wait_for(lambda: self.answered == self.asked, ANSWER_SECONDS)
        count = self.count          # read once, because the thread goes on counting
        small, more = (now != before for now, before in zip(count, self.known))
        self.known = count
        return small or not told, more or not told and windows_10()

    def hears(self) -> bool:
        """Whether the thread is there. It is started where it is not."""
        if self.number:
            self.said = False
            return True
        if self.thread is not None and not self.said:
            self.said = True
            print(f"Windows does not say which windows come up ({self.why}). Until it does, a view "
                  "of all windows that is there for a moment alone can be in a picture.",
                  file=sys.stderr, flush=True)
        if time.monotonic() - self.tried < AGAIN_SECONDS:
            return False
        self.tried, ready = time.monotonic(), threading.Event()
        self.thread = threading.Thread(target=self.listen, args=(ready,), daemon=True)
        self.thread.start()
        ready.wait(ANSWER_SECONDS)
        return self.number != 0

    def listen(self, ready: threading.Event) -> None:
        """What the thread does. `ready` is set once it hears, or cannot."""
        take = function("user32", "GetMessageW", c_int, c_void_p, c_void_p, c_uint32, c_uint32)
        more = function("user32", "PeekMessageW", c_int, c_void_p, c_void_p, c_uint32, c_uint32,
                        c_uint32)
        call = ctypes.WINFUNCTYPE(None, c_void_p, c_uint32, c_void_p, c_int, c_int, c_uint32,
                                  c_uint32)(self.comes_up)
        hook = function("user32", "SetWinEventHook", c_void_p, c_uint32, c_uint32, c_void_p,
                        c_void_p, c_uint32, c_uint32, c_uint32)
        message, question = Message(), 0
        self.why = "its thread has ended"
        try:
            for event in COMES_UP:
                # The last 0 is WINEVENT_OUTOFCONTEXT. Windows takes the hooks away with the thread.
                if not hook(event, event, None, call, 0, 0, 0):
                    self.why = ctypes.WinError(last_error()).strerror
                    return
            more(byref(message), None, 0, 0, 0)     # From here on others can post a message to it.
            self.number = function("kernel32", "GetCurrentThreadId", c_uint32)()
            ready.set()
            while take(byref(message), None, 0, 0) > 0:
                if message.number == QUESTION:
                    question = message.first
                # A message that was posted comes before the word of a window, however old that is.
                # Windows calls `comes_up` with all of them before it says that nothing is left.
                if question and not more(byref(message), None, 0, 0, 0):
                    with self.answers:
                        self.answered = question
                        self.answers.notify()
        finally:
            self.number = 0
            ready.set()

    def comes_up(self, _hook, _event, handle, thing, part, _thread, _at) -> None:
        """Windows calls this in the thread for each window that comes up, and with a number in
        `thing` or `part` for something inside of one."""
        if not handle or thing or part:
            return
        kind = class_of(handle)     # "" for one that has gone, which can have been any of them
        self.count = (self.count[0] + (not kind or kind in PREVIEWS),
                      self.count[1] + (windows_10() and (
                          not kind or kind == TASK_VIEW and is_task_view(handle))))


VIEWS = Views()


class Message(ctypes.Structure):
    """MSG."""

    _fields_ = [("window", c_void_p), ("number", c_uint32), ("first", c_size_t),
                ("second", c_ssize_t), ("time", c_uint32), ("x", c_int), ("y", c_int)]


class Asked:
    """The question that a window of a browser is asked, and its answer.

    The answer is that of another program, which can be busy or hang. So a thread waits for it, one
    for each window, and asks again until there is one or the window has gone."""

    def __init__(self, handle: int, process: int, question) -> None:
        self.handle, self.process, self.question = handle, process, question
        self.since = time.monotonic()
        self.said: str | None = None

    def ask(self) -> None:
        function("ole32", "CoInitializeEx", c_int, c_void_p, c_uint32)(None, 0)
        try:
            while self.said is None and ASKED.get(self.handle) is self:
                self.said = self.question(self.handle)
                if self.said is None:
                    time.sleep(front.LOOK_SECONDS)
        finally:
            function("ole32", "CoUninitialize", None)()


def says(handle: int, process: int, kind: str, app: str,
         title: str) -> tuple[str | None, bool, bool]:
    """What the window says of itself beside its title, None while the answer is out, whether the
    pictures are to wait for it, and whether it is late (`front.Window`). A window without a title
    is not asked, because the menus and the tips of a browser have none, and neither is a `DIALOG`.
    An answer counts for as long as the window is there, also while it has no title. A handle that
    another process has by now is that of another window."""
    question, asked = QUESTIONS.get(app.lower()), ASKED.get(handle)
    known = asked is not None and asked.process == process
    if question is None or not (known or title and kind != DIALOG):
        return "", False, False
    if not known:
        asked = ASKED[handle] = Asked(handle, process, question)
        threading.Thread(target=asked.ask, daemon=True).start()
    said = asked.said       # read once, because the thread can have the answer at any moment
    waited = time.monotonic() - asked.since if said is None else float("inf")
    return (said, waited < front.HOLD_SECONDS,
            front.HOLD_SECONDS <= waited < front.DOUBT_SECONDS)


def identifier(handle: int) -> str | None:
    """The identifier by which the task bar groups a window (`System.AppUserModel.ID`), "" for one
    that has none, and None where Windows does not tell it. Firefox gives its private windows one of
    their own, before it shows them and in every language."""
    store, value = c_void_p(), Value()
    if function("shell32", "SHGetPropertyStoreForWindow", c_int, c_void_p, c_void_p, c_void_p)(
            handle, byref(GUID(PROPERTY_STORE)), byref(store)) != 0:
        return None
    try:
        call(store, 5, byref(Key(GROUPED_BY, 5)), byref(value), types=(c_void_p, c_void_p))
        # A text is of the kind VT_LPWSTR.
        return ctypes.wstring_at(value.content) if value.kind == 31 and value.content else ""
    except OSError:
        return None
    finally:
        function("ole32", "PropVariantClear", c_int, c_void_p)(byref(value))
        release(store)


def name_for_readers(handle: int) -> str | None:
    """The name that a window has for screen readers, and None while it has none or does not say it.
    The browsers that are made from Chromium say there what they do not say in the title, that a
    window is a private one.

    The window is asked as a screen reader asks it, for `ANSWER_SECONDS` at the most. Chrome
    switches nothing on for its pages because of that. `AccessibleObjectFromWindow` would ask the
    same, but it answers with the title for a window that does not answer, and a private window
    would count as an ordinary one from then on."""
    answer, there, name = c_size_t(), c_void_p(), c_void_p()
    # WM_GETOBJECT for OBJID_CLIENT, with SMTO_ABORTIFHUNG.
    if not function("user32", "SendMessageTimeoutW", c_ssize_t, c_void_p, c_uint32, c_size_t,
                    c_ssize_t, c_uint32, c_uint32, c_void_p)(
            handle, 0x3D, 0, 0xFFFFFFFC, 2, round(ANSWER_SECONDS * 1000), byref(answer)):
        return None
    if not answer.value or function("oleacc", "ObjectFromLresult", c_int, c_size_t, c_void_p,
                                    c_size_t, c_void_p)(
            answer.value, byref(GUID(ACCESSIBLE)), 0, byref(there)) != 0:
        return None
    try:
        # IAccessible::get_accName of the object itself, which is number 0 (VT_I4).
        call(there, 10, Value(kind=3), byref(name), types=(Value, c_void_p))
        return (ctypes.wstring_at(name.value) if name.value else "") or None
    except OSError:
        return None
    finally:
        function("oleaut32", "SysFreeString", None, c_void_p)(name)
        release(there)


DIALOG = "#32770"
"""The class of the dialogs that Windows itself has. A browser opens one to choose a file, to save a
page or to print, and it has a title and answers no question."""

QUESTIONS = {"firefox.exe": identifier, "chrome.exe": name_for_readers,
             "brave.exe": name_for_readers, "opera.exe": name_for_readers}
"""For the browsers whose private windows are known by more than the title, by the files of their
programs in small letters: the function that asks a window of it."""

ANSWER_SECONDS = 1.0
"""How long a window has for one answer to `name_for_readers`, before it is asked again."""


class Key(ctypes.Structure):
    """PROPERTYKEY."""

    _fields_ = [("format", GUID), ("number", c_uint32)]

    def __init__(self, format, number):
        super().__init__(GUID(format), number)


class Value(ctypes.Structure):
    """PROPVARIANT and VARIANT: the kind of a value and the value, which is an address for a
    text."""

    _fields_ = [("kind", c_ushort), ("reserved", c_ushort * 3), ("content", c_void_p),
                ("more", c_void_p)]


PROPERTY_STORE = "886d8eeb-8cf2-4446-8d02-cdba1dbdcf99"         # IPropertyStore
GROUPED_BY = "9f4c2855-9f79-4b39-a8d0-e1d42de1d5f3"             # with 5, System.AppUserModel.ID
ACCESSIBLE = "618736e0-3c3d-11cf-810c-00aa00389b71"             # IAccessible
APPLICATIONS = "1e87508d-89c2-42f0-8a7e-645a0f50ca58"           # FOLDERID_AppsFolder
SHELL_ITEM = "43826d1e-e718-42ee-bc55-a1e261c37bfe"             # IShellItem


def affinity(handle: int) -> int | None:
    """Where the program of a window wants it to be shown: 0 for everywhere, one of `WITHHELD` for
    no picture of the screen, and None where Windows does not tell."""
    said = c_uint32()
    told = function("user32", "GetWindowDisplayAffinity", c_int, c_void_p, c_void_p)(
        handle, byref(said))
    return said.value if told else None


def covers(handle: int) -> bool:
    """Whether it is known that nothing of what is behind this window can be seen in its box."""
    style = function("user32", "GetWindowLongW", c_int, c_void_p, c_int)(handle, -20)
    if style & SHOWS_THROUGH:       # its GWL_EXSTYLE
        return False
    # A window with a region is cut to it, and the box says nothing of that.
    return not function("user32", "GetWindowRgnBox", c_int, c_void_p, c_void_p)(
        handle, byref((c_int * 4)()))


def previews() -> list[int]:
    """The handles of the windows in which Windows shows others in small. Its list of all windows
    has some of them only."""
    return [handle for kind in PREVIEWS for handle in every_of_class(kind)]


def task_views() -> list[int]:
    """The handles of the windows of which one can be the task view of Windows 10."""
    return every_of_class(TASK_VIEW) if windows_10() else []


def is_task_view(handle: int) -> bool:
    """Whether a window of the class `TASK_VIEW` is the task view. That one belongs to the process
    of the desktop itself, and each other one to a program of its own."""
    desktop = function("user32", "GetShellWindow", c_void_p)()
    return maker(handle, TASK_VIEW) == maker(desktop, TASK_VIEW)


@functools.cache
def windows_10() -> bool:
    """Whether this is a Windows before 11, whose first build is number 22000."""
    return sys.getwindowsversion().build < 22000


def every_of_class(kind: str) -> list[int]:
    """The handles of all windows of a class, also of those that `every` does not have."""
    find = function("user32", "FindWindowExW", c_void_p, c_void_p, c_void_p, c_wchar_p, c_wchar_p)
    found, handle = [], find(None, None, kind, None)
    while handle and handle not in found:
        found.append(handle)
        handle = find(None, handle, kind, None)
    return found


def every() -> list[int]:
    """The handles of all windows, from front to back."""
    handles = []

    @ctypes.WINFUNCTYPE(c_int, c_void_p, ctypes.c_ssize_t)
    def each(handle, _):
        handles.append(handle)
        return 1
    if not function("user32", "EnumWindows", c_int, c_void_p, ctypes.c_ssize_t)(each, 0):
        raise ctypes.WinError(last_error())
    return handles


def class_of(handle: int) -> str:
    """The class of a window, by which Windows tells what kind of window it is.

    No class has a name of more than 256 characters. The room has to be a small one: Windows counts
    its bytes in 16 bits, so the 32,768 characters that a title can need would be none."""
    room = ctypes.create_unicode_buffer(257)
    function("user32", "GetClassNameW", c_int, c_void_p, c_wchar_p, c_int)(handle, room, len(room))
    return room.value


def maker(handle: int, kind: str) -> int:
    """The number of the process whose window a person sees there. It is not always the one that
    made the window, whose class is `kind`."""
    if kind == "ApplicationFrameWindow":
        # An application of the Store stands in a frame that Windows makes.
        handle = function("user32", "FindWindowExW", c_void_p, c_void_p, c_void_p, c_wchar_p,
                          c_wchar_p)(handle, None, "Windows.UI.Core.CoreWindow", None) or handle
    elif kind == "Ghost":
        # Windows puts this one in the place of a window that does not answer, with what stood in
        # that one last.
        handle = function("user32", "HungWindowFromGhostWindow", c_void_p, c_void_p)(
            handle) or handle
    number = c_uint32()
    function("user32", "GetWindowThreadProcessId", c_uint32, c_void_p, c_void_p)(
        handle, byref(number))
    return number.value


def terminals(app: str) -> list[tuple[str, str]]:
    """The programs that show the console program `app` in their windows, each as `program` has it.
    There are none where it has a window of its own. Windows 11 opens the Command Prompt and
    PowerShell in the Terminal.

    Raises OSError where Windows does not tell the windows."""
    visible = function("user32", "IsWindowVisible", c_int, c_void_p)
    found = []
    for handle in every():
        kind = class_of(handle)
        if not visible(handle) or program(maker(handle, kind))[0].lower() != app.lower():
            continue
        if kind != CONSOLE:
            return []
        # GA_ROOTOWNER, which is the window itself where no other one has opened it.
        first = function("user32", "GetAncestor", c_void_p, c_void_p, c_uint32)(handle, 3)
        if first not in (None, handle):
            found.append(maker(first, ""))
    named()
    return list(dict.fromkeys(map(program, found)))


def of_the_desktop(handle: int, kind: str, process: int) -> bool:
    """Whether a window is the desktop itself or the task bar (`DESKTOP`), or one that these have
    opened, as the tip of a button. On Windows 11 such a tip stayed for more than a minute, until
    somebody moved the mouse. Another program can tie its window to the task bar as well, and that
    one stays its own."""
    if kind in SURFACES:
        return kind in DESKTOP
    # GA_ROOTOWNER, which is the window itself where no other one has opened it.
    first = function("user32", "GetAncestor", c_void_p, c_void_p, c_uint32)(handle, 3)
    return first not in (None, handle) and class_of(first) in DESKTOP \
        and maker(first, "") == process


class Program:
    """What a process runs that has a window.

    Paint, the Terminal and most of what comes with Windows 11 or from its Store are packages, and a
    person knows them by the Start menu. Their files say nothing of that, or something else: the one
    of the Clock says "Time". So it is with the Explorer, which is no package: its file says
    "Windows Explorer", and the menu "File Explorer". On a slow computer the menu took half a second
    for the first question of a process and a tenth for the next. So a thread asks it, once, and no
    look waits. Until it has answered, and where it has no such application, the file gives the
    name."""

    def __init__(self, handle: int, path: str) -> None:
        self.handle = handle        # Open, so that no other process gets the number of this one.
        self.file = path.rpartition("\\")[2]
        self.name = description(path) or self.file.rpartition(".")[0]
        self.asks: threading.Thread | None = None
        room, size = ctypes.create_unicode_buffer(130), c_uint32(130)   # No identifier is longer.
        identity = EXPLORER if self.file.lower() == "explorer.exe" else ""
        if function("kernel32", "GetApplicationUserModelId", c_int, c_void_p, c_void_p, c_wchar_p)(
                handle, byref(size), room) == 0:
            identity = room.value
        if identity:
            self.asks = threading.Thread(target=self.ask, args=(identity,), daemon=True)
            self.asks.start()

    def ask(self, identity: str) -> None:
        self.name = in_the_menu(identity) or self.name


def in_the_menu(identity: str) -> str:
    """What the Start menu calls the application with this identifier (`AppUserModelID`), in the
    language of Windows, and "" for one that it does not have."""
    item, name = c_void_p(), c_void_p()
    function("ole32", "CoInitializeEx", c_int, c_void_p, c_uint32)(None, 0)
    try:
        if function("shell32", "SHCreateItemInKnownFolder", c_int, c_void_p, c_uint32, c_wchar_p,
                    c_void_p, c_void_p)(byref(GUID(APPLICATIONS)), 0, identity,
                                        byref(GUID(SHELL_ITEM)), byref(item)) != 0:
            return ""
        # IShellItem::GetDisplayName, with SIGDN_NORMALDISPLAY.
        call(item, 5, 0, byref(name), types=(c_uint32, c_void_p))
        return ctypes.wstring_at(name.value).strip()
    except OSError:
        return ""
    finally:
        function("ole32", "CoTaskMemFree", None, c_void_p)(name)
        release(item)
        function("ole32", "CoUninitialize", None)()


def named() -> bool:
    """Wait until the Start menu has said what the programs of the last look are called, for
    `MENU_SECONDS` at the most. Returns whether it was asked: another look has the names then."""
    asked = [one.asks for one in PROGRAMS.values() if one.asks]
    until = time.monotonic() + MENU_SECONDS
    for thread in asked:
        thread.join(max(0, until - time.monotonic()))
    return bool(asked)


def program(process: int) -> tuple[str, str]:
    """The name of the file that a process runs, and what a person calls the program. Both are
    empty where Windows does not let it be opened."""
    if process not in PROGRAMS:
        # 0x1000 is PROCESS_QUERY_LIMITED_INFORMATION, which is granted for a program with an
        # administrator's rights too.
        handle = function("kernel32", "OpenProcess", c_void_p, c_uint32, c_int, c_uint32)(
            0x1000, 0, process)
        if not handle:
            return "", ""
        room, size = ctypes.create_unicode_buffer(1024), c_uint32(1024)
        function("kernel32", "QueryFullProcessImageNameW", c_int, c_void_p, c_uint32, c_wchar_p,
                 c_void_p)(handle, 0, room, byref(size))
        PROGRAMS[process] = Program(handle, room.value)
    return PROGRAMS[process].file, PROGRAMS[process].name


def description(path: str) -> str:
    """What the file of a program says that the program is called, "" where it says nothing. The
    Task Manager shows the same."""
    size = function("version", "GetFileVersionInfoSizeW", c_uint32, c_wchar_p, c_void_p)(path, None)
    data = ctypes.create_string_buffer(size or 1)
    if not size or not function("version", "GetFileVersionInfoW", c_int, c_wchar_p, c_uint32,
                                c_uint32, c_void_p)(path, 0, size, data):
        return ""
    query = function("version", "VerQueryValueW", c_int, c_void_p, c_wchar_p, c_void_p, c_void_p)
    value, length = c_void_p(), c_uint32()
    # The languages in which the file says it, each as two numbers. The first is taken.
    if not query(data, "\\VarFileInfo\\Translation", byref(value), byref(length)) \
            or length.value < 4:
        return ""
    language, page = (ctypes.c_ushort * 2).from_address(value.value)
    if not query(data, f"\\StringFileInfo\\{language:04x}{page:04x}\\FileDescription",
                 byref(value), byref(length)):
        return ""
    # The length counts characters here, and the last one is a zero.
    said = ctypes.string_at(value.value, 2 * length.value).decode("utf-16-le", "replace")
    return said.partition("\0")[0].strip()
