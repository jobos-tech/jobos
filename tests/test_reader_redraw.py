"""Making a still browser window draw, with stand-ins for the X11 tools.

The desktop is a file that says which windows there are, and one program answers for
`xwininfo`, `xprop` and `xrefresh` from it. No test reaches a display.
"""

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos.client.reader import browser, redraw

FAKE = '''"""A stand-in for `xwininfo`, `xprop` and `xrefresh`: argv[1] says which it is.

It answers for the desktop in `desktop.json` beside it, whose windows are listed lowest
first, and appends each call to `calls.jsonl`.
"""
import json
import os
import sys
import time
from pathlib import Path

here = Path(__file__).parent
name, words = sys.argv[1], sys.argv[2:]
with open(here / "calls.jsonl", "a", encoding="utf-8") as log:
    log.write(json.dumps({"tool": name, "argv": words, "at": time.time(),
                          "display": os.environ.get("DISPLAY"),
                          "lc_all": os.environ.get("LC_ALL")}) + "\\n")
desktop = json.loads((here / "desktop.json").read_text(encoding="utf-8"))
if name in desktop.get("fails", ()):
    print("unable to open display", file=sys.stderr)
    sys.exit(1)

INFO = """
xwininfo: Window id: {id} "{title}"

  Absolute upper-left X:  {x}
  Absolute upper-left Y:  {y}
  Relative upper-left X:  0
  Relative upper-left Y:  0
  Width: {w}
  Height: {h}
  Depth: 24
  Visual: 0x21
  Border width: 0
  Class: InputOutput
  Map State: {state}
  Override Redirect State: no
  Corners:  +{x}+{y}  -0+{y}  -0-0  +{x}-0
  -geometry {w}x{h}+{x}+{y}
"""
windows = {window["id"]: window for window in desktop["windows"]}
if name == "xwininfo" and words == ["-root"]:
    print(INFO.format(id="0x3b1", title="the root window", state="IsViewable",
                      **desktop["screen"]))
elif name == "xwininfo" and words[:1] == ["-id"]:
    window = windows[words[1]]
    print(INFO.format(**dict({"title": "a title that is not read", "state": "IsViewable"},
                             **window)))
elif name == "xprop" and words == ["-root", "_NET_CLIENT_LIST_STACKING"]:
    print(desktop.get("stacking", "_NET_CLIENT_LIST_STACKING(WINDOW): window id # "
                      + ", ".join(windows)))
elif name == "xprop" and words[:1] == ["-id"] and words[2:] == ["WM_CLASS", "_NET_WM_STATE"]:
    window = windows[words[1]]
    print('WM_CLASS(STRING) = "%s", "%s"' % (window["class"].lower(), window["class"]))
    print("_NET_WM_STATE(ATOM) = " + window.get("hints", ""))
elif name == "xrefresh":
    pass
else:
    print(f"the stand-in does not know {name} {words}", file=sys.stderr)
    sys.exit(64)
'''


def window(wm_class, x, y, w, h, **more):
    return dict({"class": wm_class, "x": x, "y": y, "w": w, "h": h}, **more)


SCREEN = {"x": 0, "y": 0, "w": 1600, "h": 900}
BROWSER = window("Google-chrome", 0, 30, 1600, 870,
                 hints="_NET_WM_STATE_MAXIMIZED_VERT, _NET_WM_STATE_MAXIMIZED_HORZ")
DESKTOP = [window("Desktop", 0, 0, 1600, 900), window("Files", 100, 150, 700, 500),
           BROWSER, window("Panel", 0, 0, 1600, 30)]
"""A desktop, lowest window first: a file manager under a maximized browser, and a panel
along the screen's upper edge."""


class Desk(unittest.TestCase):
    """A desktop made of a file, and the stand-in that answers for its X11 tools."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(self.settled)
        self.tmp = Path(tmp.name)
        self.fake = self.tmp / "fake_x11.py"
        self.fake.write_text(FAKE, encoding="utf-8")
        self.missing = set()
        self.desktop(DESKTOP)
        # Nothing of this computer's own session: a display that does not exist, and no
        # `PATH` on which a real tool could be found.
        self.env = {"DISPLAY": ":7", "PATH": ""}
        if "SYSTEMROOT" in os.environ:
            self.env["SYSTEMROOT"] = os.environ["SYSTEMROOT"]
        patch = mock.patch.object(redraw, "tool", self.tool)
        patch.start()
        self.addCleanup(patch.stop)

    def tool(self, name, env):
        return None if name in self.missing else [sys.executable, str(self.fake), name]

    def desktop(self, windows, **more):
        listed = [dict(found, id=f"0x{0x2a00001 + place:x}") for place, found in enumerate(windows)]
        (self.tmp / "desktop.json").write_text(
            json.dumps(dict({"screen": SCREEN, "windows": listed}, **more)), encoding="utf-8")

    def redraw(self, platform="linux", **timing):
        return redraw.Redraw(**dict({"after": 0.02, "every": 0.02}, **timing), env=self.env,
                             platform=platform)

    def calls(self, tool=None):
        try:
            lines = (self.tmp / "calls.jsonl").read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            return []
        return [call for call in map(json.loads, lines) if tool in (None, call["tool"])]

    def wait(self, made, redraws=1):
        """A wait for a frame that comes when the window was drawn again `redraws` times."""
        deadline = time.monotonic() + 30
        with made.during():
            while len(self.calls("xrefresh")) < redraws:
                # A redraw that has turned itself off draws nothing, however long the wait.
                self.assertEqual(made.word, "x11", "the window will not be drawn again")
                self.assertLess(time.monotonic(), deadline, "the window was not drawn again")
                time.sleep(0.01)

    def late(self, made, seconds=0.1):
        """A wait that lasts and that no redraw ends; what the redraw says afterward.

        Where the wait looks at the windows, it lasts until the first tool was asked and
        `seconds` more. The look begins when the redraw's thread is run again after its
        pause, and a busy computer runs it late: a wait of a fixed time can be over before
        that, and then nothing was looked at."""
        looks, before = made.word == "x11", len(self.calls())
        deadline = time.monotonic() + 30
        with made.during():
            while looks and len(self.calls()) == before:
                self.assertLess(time.monotonic(), deadline, "the windows were not looked at")
                time.sleep(0.005)
            time.sleep(seconds)
        self.settled()
        return made.word

    def settled(self):
        """Wait until no thread of a redraw is left."""
        deadline = time.monotonic() + 30
        while any(thread.name == "jobos-redraw" for thread in threading.enumerate()):
            self.assertLess(time.monotonic(), deadline, "a redraw outlived its wait")
            time.sleep(0.005)

    def places(self):
        return sorted({call["argv"][-1] for call in self.calls("xrefresh")})


class LongWait(Desk):
    def test_a_wait_that_lasts_has_four_pixels_of_the_browsers_window_drawn_until_it_ends(self):
        made = self.redraw()
        self.assertEqual((made.word, made.count), ("x11", 0))
        self.wait(made, redraws=3)
        self.settled()
        drawn = self.calls("xrefresh")
        self.assertGreaterEqual(len(drawn), 3)
        self.assertEqual(made.count, len(drawn))
        self.assertEqual(made.word, "x11")
        # Ten pixels inside the browser's window from its upper left corner, and nothing
        # painted there: the X server only tells the browser to draw the place again.
        self.assertEqual({tuple(call["argv"]) for call in drawn},
                         {("-none", "-geometry", "4x4+10+40")})
        time.sleep(0.15)
        self.assertEqual(len(self.calls("xrefresh")), len(drawn), "it went on after the wait")

    def test_a_wait_that_ends_at_once_starts_nothing(self):
        made = self.redraw(after=0.5)
        for _ in range(3):
            with made.during():
                pass
        self.settled()
        self.assertEqual(self.calls(), [])
        self.assertEqual((made.word, made.count), ("x11", 0))

    def test_the_window_is_drawn_again_at_the_pace_that_is_set(self):
        self.wait(self.redraw(after=0.02, every=0.3), redraws=2)
        self.settled()
        first, second = (call["at"] for call in self.calls("xrefresh")[:2])
        self.assertGreaterEqual(second - first, 0.29)

    def test_the_windows_are_looked_at_once(self):
        made = self.redraw()
        self.wait(made)
        self.settled()
        looked = [call for call in self.calls() if call["tool"] != "xrefresh"]
        self.assertEqual([(call["tool"], call["argv"][0]) for call in looked][:2],
                         [("xwininfo", "-root"), ("xprop", "-root")])
        before = len(self.calls("xrefresh"))
        self.wait(made, redraws=before + 2)
        self.settled()
        self.assertEqual([call for call in self.calls() if call["tool"] != "xrefresh"], looked)

    def test_the_tools_are_asked_on_the_sessions_display_in_one_language(self):
        self.wait(self.redraw())
        self.settled()
        self.assertGreater(len(self.calls()), 5)
        for call in self.calls():
            self.assertEqual((call["display"], call["lc_all"]), (":7", "C"), call)

    def test_a_tool_that_fails_or_hangs_costs_the_wait_nothing(self):
        real = subprocess.run
        for error in (subprocess.TimeoutExpired(["xrefresh"], 5), FileNotFoundError("xrefresh"),
                      None):
            def run(command, error=error, **options):
                if command[2] != "xrefresh":
                    return real(command, **options)
                if error is None:
                    return subprocess.CompletedProcess(command, 1, "", "unable to open display")
                raise error

            made = self.redraw()
            with self.subTest(error=error), \
                    mock.patch.object(redraw.subprocess, "run", side_effect=run) as ran, \
                    mock.patch.object(threading, "excepthook") as escaped:
                with made.during():
                    deadline = time.monotonic() + 30
                    while sum(call.args[0][2] == "xrefresh" for call in ran.call_args_list) < 2:
                        self.assertEqual(made.word, "x11", "the window will not be drawn again")
                        self.assertLess(time.monotonic(), deadline)
                        time.sleep(0.01)
                self.settled()
                escaped.assert_not_called()
                self.assertEqual(made.count, 0, "what was not done is not counted")
                self.assertEqual(made.word, "x11")
                for call in ran.call_args_list:
                    self.assertLessEqual(call.kwargs["timeout"], 5)
                    self.assertEqual(call.kwargs["stdin"], subprocess.DEVNULL)


class WhereToDraw(Desk):
    def found(self, *above, under=DESKTOP[:3]):
        """The places drawn again when `above` lie over the desktop's browser, lowest first."""
        self.desktop(list(under) + list(above))
        made = self.redraw()
        return sorted(made.places) if made.look() == "x11" else made.word

    def test_a_corner_that_another_window_covers_is_not_the_place(self):
        self.assertEqual(self.found(), ["4x4+10+40"])
        self.assertEqual(self.found(window("Editor", 0, 30, 900, 400)), ["4x4+1586+40"])
        self.assertEqual(self.found(window("Editor", 0, 30, 1600, 400)), ["4x4+10+886"])
        self.assertEqual(self.found(window("Editor", 0, 30, 1600, 400),
                                    window("Files", 0, 500, 700, 400)), ["4x4+1586+886"])
        # A window that only touches the place's edge does not cover it.
        self.assertEqual(self.found(window("Editor", 0, 30, 10, 870)), ["4x4+10+40"])
        self.assertEqual(self.found(window("Editor", 0, 30, 11, 870)), ["4x4+1586+40"])

    def test_a_window_under_the_browser_covers_nothing(self):
        self.assertEqual(self.found(under=[window("Editor", 0, 0, 1600, 900), BROWSER]),
                         ["4x4+10+40"])

    def test_a_window_that_is_not_shown_covers_nothing(self):
        self.assertEqual(self.found(window("Editor", 0, 0, 1600, 900, state="IsUnMapped")),
                         ["4x4+10+40"])
        self.assertEqual(self.found(window("Editor", 0, 0, 1600, 900,
                                           hints="_NET_WM_STATE_HIDDEN")), ["4x4+10+40"])
        # What a window is called decides nothing.
        self.assertEqual(self.found(window("Editor", 0, 0, 1600, 900, state="IsUnMapped",
                                           title="Map State: IsViewable")), ["4x4+10+40"])

    def test_the_place_is_on_the_screen(self):
        # A browser window dragged half off the upper left of the screen, and one half off
        # its lower right: the part that is on the screen counts.
        self.assertEqual(self.found(under=[window("Chromium", -500, -300, 1200, 800)]),
                         ["4x4+10+10"])
        self.assertEqual(self.found(under=[window("Chromium", 1200, 600, 1200, 800)]),
                         ["4x4+1210+610"])
        # Too little of it shows to hold the four pixels with their margin.
        self.assertEqual(self.found(under=[window("Chromium", 1580, 30, 1200, 800)]),
                         "off:window")
        self.assertEqual(self.found(under=[window("Chromium", 1576, 30, 1200, 800)]),
                         ["4x4+1586+40"])

    def test_each_browser_window_that_shows_has_its_place(self):
        self.assertEqual(self.found(window("Chromium-browser", 800, 30, 800, 870)),
                         ["4x4+10+40", "4x4+810+40"])
        self.wait(self.redraw(), redraws=2)
        self.settled()
        self.assertEqual(self.places(), ["4x4+10+40", "4x4+810+40"])

    def test_the_browsers_are_known_by_their_window_class(self):
        for name in ("Google-chrome", "Chromium", "Chromium-browser"):
            with self.subTest(name=name):
                self.assertEqual(self.found(under=[window(name, 0, 0, 800, 600)]), ["4x4+10+10"])
        self.assertEqual(self.found(under=[window("Editor", 0, 0, 800, 600)]), "off:window")

    def test_the_places_are_a_matter_of_boxes(self):
        screen = (0, 0, 1600, 900)
        self.assertEqual(redraw.places(screen, [("Panel", (0, 0, 1600, 30)),
                                                ("Google-chrome", (0, 30, 1600, 900))]),
                         ["4x4+10+40"])
        self.assertEqual(redraw.places(screen, [("Google-chrome", (0, 0, 24, 900))]),
                         ["4x4+10+10"])
        self.assertEqual(redraw.places(screen, [("Google-chrome", (0, 0, 23, 900))]), [])
        self.assertEqual(redraw.places(screen, [("Google-chrome", (0, 0, 900, 23))]), [])
        self.assertEqual(redraw.places(screen, [("Google-chrome", (-80, -80, 24, 24))]),
                         ["4x4+10+10"])
        self.assertEqual(redraw.places(screen, []), [])


class Off(Desk):
    """Where nothing is drawn again the wait goes on as it would, and a word says why."""

    def test_only_an_x11_session_of_linux_is_known(self):
        for platform in ("darwin", "win32", "freebsd14"):
            with self.subTest(platform=platform):
                self.assertEqual(self.late(self.redraw(platform)), "off:system")
        for more in ({"WAYLAND_DISPLAY": "wayland-0"}, {"XDG_SESSION_TYPE": "wayland"}):
            with self.subTest(more=more), mock.patch.dict(self.env, more):
                self.assertEqual(self.late(self.redraw()), "off:system")
        with mock.patch.dict(self.env, {"XDG_SESSION_TYPE": "x11"}):
            self.assertEqual(self.redraw().word, "x11")
        self.assertEqual(self.calls(), [])

    def test_a_process_without_a_display(self):
        del self.env["DISPLAY"]
        self.assertEqual(self.late(self.redraw()), "off:display")
        self.assertEqual(self.calls(), [])

    def test_a_desktop_without_the_tools(self):
        for name in ("xrefresh", "xprop", "xwininfo"):
            with self.subTest(tool=name):
                self.missing = {name}
                made = self.redraw()
                self.assertEqual(made.word, "off:tools")
                self.assertEqual(self.late(made), "off:tools")
                self.assertEqual(self.calls(), [])

    def test_no_browser_window_that_shows(self):
        for windows in (DESKTOP[:2] + DESKTOP[3:],
                        DESKTOP[:3] + [window("Editor", 0, 0, 1600, 900)],
                        DESKTOP[:2] + [dict(BROWSER, hints="_NET_WM_STATE_HIDDEN")],
                        DESKTOP[:2] + [dict(BROWSER, state="IsUnMapped")]):
            with self.subTest(windows=windows):
                self.desktop(windows)
                made = self.redraw()
                self.assertEqual(self.late(made), "off:window")
                self.assertEqual((made.count, self.calls("xrefresh")), (0, []))

    def test_a_window_list_that_cannot_be_read(self):
        for more in ({"fails": ["xprop"]}, {"fails": ["xwininfo"]},
                     {"stacking": "_NET_CLIENT_LIST_STACKING:  not found."}):
            with self.subTest(more=more):
                self.desktop(DESKTOP, **more)
                self.assertEqual(self.late(self.redraw()), "off:unreadable")
                self.assertEqual(self.calls("xrefresh"), [])

    def test_once_it_is_off_a_wait_starts_nothing(self):
        self.desktop(DESKTOP[:2])
        made = self.redraw()
        self.assertEqual(self.late(made), "off:window")
        asked = self.calls()
        with mock.patch.object(redraw.threading, "Thread") as thread:
            self.late(made, seconds=0.1)
        thread.assert_not_called()
        self.assertEqual(self.calls(), asked)


class Look(Desk):
    def test_a_look_says_what_a_wait_would_find_and_draws_nothing(self):
        made = self.redraw()
        self.assertEqual(made.look(), "x11")
        asked = self.calls()
        self.assertGreater(len(asked), 5)
        self.assertEqual(self.calls("xrefresh"), [])
        self.assertEqual(made.look(), "x11")
        self.assertEqual(self.calls(), asked, "the windows are looked at once")
        self.desktop(DESKTOP[:2])
        self.assertEqual(self.redraw().look(), "off:window")
        self.missing = {"xprop"}
        self.assertEqual(self.redraw().look(), "off:tools")


class Tools(unittest.TestCase):
    def test_a_frame_is_late_when_the_redraw_begins(self):
        self.assertEqual((redraw.AFTER, redraw.EVERY), (browser.LATE, 0.25))

    @unittest.skipUnless(os.name == "posix", "a program without a suffix is a POSIX program")
    def test_a_tool_is_looked_for_on_the_path_it_is_given_and_nowhere_else(self):
        with tempfile.TemporaryDirectory() as tmp:
            program = Path(tmp) / "xprop"
            program.write_text("#!/bin/sh\n", encoding="utf-8")
            program.chmod(0o755)
            self.assertEqual(redraw.tool("xprop", {"PATH": tmp}), [str(program)])
            self.assertIsNone(redraw.tool("xwininfo", {"PATH": tmp}))
            # `sh` is on this process's own path; an environment without one finds nothing.
            self.assertIsNone(redraw.tool("sh", {}))
            self.assertIsNone(redraw.tool("sh", {"PATH": ""}))


if __name__ == "__main__":
    unittest.main()
