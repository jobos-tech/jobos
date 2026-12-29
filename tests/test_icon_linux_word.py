"""The word of the system on a Linux desktop, and how old the last key or movement of the mouse is.

The face runs as a program on a bus of the tests' own (`tests/icon_linux_case.py`). Whoever knows
the last key there is made up: GNOME's shell, the service manager and the logins of systemd on the
bus, and an X server (`tests/icon_linux_x.py`).
"""

import ctypes
import shutil
import time
import unittest
from pathlib import Path

from jobos.client import icon_linux, mark
from tests import icon_linux_case as case
from tests import icon_linux_x as x

SHOWS_WORDS = "org.freedesktop.Notifications"
GNOME, MANAGER, LOGINS = ("org.gnome.Mutter.IdleMonitor", "org.freedesktop.systemd1",
                          "org.freedesktop.login1")


def has_libraries_for_x():
    try:
        return bool(ctypes.CDLL("libX11.so.6") and ctypes.CDLL("libXext.so.6"))
    except OSError:
        return False


class TheWord(case.Faced):
    def test_the_desktop_is_given_the_title_and_the_text(self):
        self.desktop.own(SHOWS_WORDS)
        self.start()
        self.face.tell(say={"title": "JobOS is not recording",
                            "text": "Nothing has been recorded since 14:12."})
        *said, hints, stays = self.desktop.called("Notify")
        self.assertEqual((said, stays), (["JobOS", 0, "", "JobOS is not recording",
                                          "Nothing has been recorded since 14:12.", []], -1))
        # The picture is JobOS's mark: its width and height, the bytes of a row, whether it can be
        # seen through, the bits of a color and the colors of a pixel, and the pixels.
        self.assertEqual(hints, {"image-data": [128, 128, 512, True, 8, 4, [*mark.rgba(128)]]})
        self.assertEqual((self.face.end(), self.said()), (0, ""))

    def test_it_comes_where_the_desktop_has_no_place_for_an_icon(self):
        self.desktop.own(SHOWS_WORDS)
        self.start()
        self.assertIs(self.face.next("place"), False)
        for text, more in (("one", {}), ("another", {"keep": True})):
            self.face.tell(say={"title": "JobOS", "text": text, **more})
            self.assertEqual(self.desktop.called("Notify")[4], text)

    def test_a_name_has_no_marks_of_html(self):
        # By the protocol the text can be marked up, and the title cannot.
        self.desktop.own(SHOWS_WORDS)
        self.start()
        self.face.tell(say={"title": "A & B", "text": "The ring's disk <data> & more"})
        _, _, _, title, text, *_ = self.desktop.called("Notify")
        self.assertEqual((title, text), ("A & B", "The ring's disk &lt;data&gt; &amp; more"))

    def test_a_desktop_that_shows_none_is_named_in_the_log(self):
        self.start()
        self.face.tell(say={"title": "JobOS", "text": "x"})
        until = time.monotonic() + case.SECONDS
        while not self.said() and time.monotonic() < until:
            time.sleep(.01)
        self.desktop.own(SHOWS_WORDS)
        self.face.tell(say={"title": "JobOS", "text": "y"})
        self.assertEqual(self.desktop.called("Notify")[4], "y")
        self.assertEqual(self.face.end(), 0)
        self.assertRegex(self.said(), r"\Ajobos: the desktop has shown no notification: .+\n\Z")


class TheLastKey(case.Faced):
    def knows(self, name, **answers):
        """Have `name` on the bus, which answers so."""
        self.desktop.tell(answers=answers)
        self.desktop.own(name)

    def login(self, **variables):
        """What the desktop has told the service manager of its display."""
        self.knows(MANAGER, Environment=["as", [f"{name}={value}"
                                                for name, value in variables.items()]])

    def told(self, **env):
        self.start(**env)
        return self.face.next("idle")

    def key(self, *path):
        """A file with the key for the made-up X servers."""
        file = self.directory.joinpath(*path)
        file.write_bytes(x.key_file())
        return file

    def test_gnome_tells_it(self):
        self.knows(GNOME, GetIdletime=["(t)", [61500]])
        self.assertEqual(self.told(), 61.5)

    def test_it_is_told_before_anything_else(self):
        # `icon.py` looks at once whether somebody is at the computer.
        self.start()
        self.assertIs(self.face.next("place"), False)
        self.assertEqual(self.face.kept, [{"idle": None}])

    def test_it_is_told_again_and_again(self):
        # The program as it is waits fifteen seconds, and `icon.py` takes a number of the last
        # minute.
        source = Path(icon_linux.__file__).read_text(encoding="utf-8")
        self.assertEqual(source.count("\nIDLE_SECONDS = 15\n"), 1)
        shutil.copy(mark.__file__, self.directory)
        faster = self.directory / "icon_linux.py"
        faster.write_text(source.replace("\nIDLE_SECONDS = 15\n", "\nIDLE_SECONDS = 1\n"),
                          encoding="utf-8")
        self.knows(GNOME, GetIdletime=["(t)", [1000]])
        self.face = case.Program(self, [*case.COMMAND[:-1], str(faster)], self.env,
                                 self.directory / "face.errors")
        self.assertEqual(self.face.next("idle"), 1)
        self.desktop.tell(answers={"GetIdletime": ["(t)", [2000]]})
        while (idle := self.face.next("idle")) == 1:
            pass
        self.assertEqual(idle, 2)
        self.desktop.leave(GNOME)
        while (idle := self.face.next("idle")) == 2:
            pass
        self.assertIsNone(idle)

    @unittest.skipUnless(has_libraries_for_x(), "needs the libraries for X11")
    def test_the_x_server_tells_it_where_the_login_has_one(self):
        # A program that starts at login has no display of its own, or that of an earlier login.
        for idle, tells in ((3250, 3.25), (2 ** 32 + 1000, 4294968.296)):
            with self.subTest(idle):
                server = x.Server(self, self.directory / f"x-{idle}", idle)
                self.login(DISPLAY=server.path, XAUTHORITY=self.key(f"key-{idle}"),
                           XDG_SESSION_TYPE="x11")
                self.assertEqual(self.told(DISPLAY=":987", XAUTHORITY="/nonexistent"), tells)
                self.assertEqual((server.greeted, server.refused), (1, 0))
                self.assertTrue(server.left.wait(case.SECONDS))     # while the face goes on
                self.assertEqual((self.face.end(), self.said()), (0, ""))
                self.desktop.leave(MANAGER)

    @unittest.skipUnless(has_libraries_for_x(), "needs the libraries for X11")
    def test_the_key_of_a_login_that_names_none_is_in_the_home(self):
        self.key(".Xauthority")
        server = x.Server(self, self.directory / "x", 3250)
        self.login(DISPLAY=server.path)
        self.assertEqual(self.told(XAUTHORITY="/nonexistent"), 3.25)

    @unittest.skipUnless(has_libraries_for_x(), "needs the libraries for X11")
    def test_the_x_server_of_a_wayland_login_is_not_asked(self):
        # It hears of the keys that are typed into its own windows alone.
        server = x.Server(self, self.directory / "x", 3250)
        self.login(DISPLAY=server.path, XAUTHORITY=self.key("key"), WAYLAND_DISPLAY="wayland-0")
        self.assertIsNone(self.told())
        self.assertEqual((server.greeted, server.refused), (0, 0))

    @unittest.skipUnless(has_libraries_for_x(), "needs the libraries for X11")
    def test_an_x_server_that_does_not_tell_it(self):
        key = self.key("key")
        without = x.Server(self, self.directory / "without", None)
        closed = x.Server(self, self.directory / "closed", 3250)
        for display, authority in ((without.path, key), (closed.path, "/nonexistent"),
                                   (str(self.directory / "gone"), key)):
            with self.subTest(Path(display).name):
                self.login(DISPLAY=display, XAUTHORITY=authority)
                self.assertIsNone(self.told())
                self.face.tell(show={"state": "paused", "menu": [["x", "", []]]})
                self.assertEqual(self.face.end(), 0)        # it goes on without
                self.desktop.leave(MANAGER)
        self.assertEqual((without.greeted, closed.refused), (1, 1))

    def test_the_login_says_since_when_nobody_was_there(self):
        # As swayidle and the like tell it.
        since = time.time() - 700
        self.knows(LOGINS, IdleHint=["b", True], IdleSinceHint=["t", int(since * 1_000_000)])
        idle = self.told()
        self.assertGreaterEqual(idle, 699.9)
        self.assertLess(idle, 700 + case.SECONDS)

    def test_a_login_that_says_that_somebody_is_there_tells_no_age(self):
        self.knows(LOGINS, IdleHint=["b", False], IdleSinceHint=["t", 0])
        self.assertIsNone(self.told())

    def test_gnome_goes_before_the_others(self):
        self.knows(LOGINS, IdleHint=["b", True], IdleSinceHint=["t", 0])
        self.knows(GNOME, GetIdletime=["(t)", [250]])
        self.assertEqual(self.told(), .25)

    def test_nobody_tells_it(self):
        # A number of a moment ago would go on to count, and one above ten minutes would have the
        # person away for good.
        self.assertIsNone(self.told())
        self.assertEqual((self.face.end(), self.said()), (0, ""))


if __name__ == "__main__":
    unittest.main()
