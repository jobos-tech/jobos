import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests
from jobos import app_control, programs
from jobos.client.recorder import (front_x11, gnome_extension, linux, macos, macos_build,
                                   modules, needs)

ENCODERS = """Encoders:
 V..... = Video
 ------
 V....D libx264              libx264 H.264 / AVC / MPEG-4 AVC / MPEG-4 part 10 (codec h264)
 V....D h264_videotoolbox    VideoToolbox H.264 Encoder (codec h264)
 A....D libopus              libopus Opus (codec opus)
"""
DEVICES = """Devices:
 D. = Demuxing supported
 .E = Muxing supported
 ---
 DE pulse           Pulse audio output
 D  x11grab         X11 screen capture, using XCB
 D  gdigrab         GDI API Windows frame grabber
"""
FILTERS = """Filters:
  T.. = Timeline support
 ... ddagrab           |->V       Grab Windows Desktop images using Desktop Duplication API
 ... scale             V->V       Scale the input video size and/or convert the image format.
"""


class Computer(unittest.TestCase):
    """A computer made of answers: which programs exist and what they say."""

    def setUp(self):
        self.programs = {"ffmpeg", "pactl", "loginctl", "xdpyinfo", "gst-launch-1.0",
                         "gst-inspect-1.0"}
        self.login = None       # the `PATH` of a login where the system tells it, else None
        self.at_login = set()   # the programs on that one
        self.brewed = set()     # the programs that a Mac has where Homebrew links them alone
        self.tools = True       # whether it has Apple's command line tools
        self.processor = "arm64"
        # The account: the first one of a Mac administers it, by the group with the number 80.
        self.user, self.groups = 501, [20, 12, 61, 80, 98]
        self.lists = {"encoders": ENCODERS, "devices": DEVICES, "filters": FILTERS}
        self.elements = {"pipewiresrc", "videorate", "videoconvert", "x264enc", "h264parse"}
        self.session = ("2", "x11", False)
        self.libxcb = True
        self.bindings = {linux.SYSTEM_PYTHON}
        self.cfg = {"ffmpeg": "ffmpeg", "python": "/venv/bin/python"}
        local = tempfile.TemporaryDirectory()
        self.addCleanup(local.cleanup)
        # Where winget links what it installs. The links of this computer are no part of
        # the test.
        self.links = Path(local.name) / "Microsoft" / "WinGet" / "Links"
        for stand_in in (
                # The settings of the account that runs the tests are no part of them either.
                mock.patch.dict(os.environ, {"LOCALAPPDATA": local.name,
                                             "JOBOS_HOME": str(Path(local.name, "home"))}),
                mock.patch.object(needs.shutil, "which", self.which),
                mock.patch.object(needs.autostart, "login_path", self.login_path),
                mock.patch.object(needs.subprocess, "run", self.answer),
                mock.patch.object(linux, "local_session", lambda: self.session),
                # No desktop is asked, neither that of this computer nor one that it cannot have.
                mock.patch.object(gnome_extension, "on_wayland", lambda: ""),
                mock.patch.object(front_x11, "there", lambda: self.libxcb),
                mock.patch.object(linux, "has_bindings", lambda python: python in self.bindings),
                mock.patch.object(programs, "HOMEBREW", tests.HOMEBREW),
                mock.patch.object(needs.platform, "machine", lambda: self.processor),
                mock.patch.object(macos_build, "_has_tools", lambda: self.tools),
                mock.patch.object(os, "geteuid", lambda: self.user, create=True),
                mock.patch.object(os, "getgroups", lambda: self.groups, create=True)):
            stand_in.start()
            self.addCleanup(stand_in.stop)

    def which(self, name, path=None):
        if path == os.pathsep.join(tests.HOMEBREW):
            [place] = {"arm64": tests.HOMEBREW[:1], "x86_64": tests.HOMEBREW[1:]}[self.processor]
            return f"{place}/{name}" if name in self.brewed else None
        if path is not None:
            return f"{path}/{name}" if (path, name in self.at_login) == (self.login, True) else None
        return f"/usr/bin/{name}" if name in self.programs else None

    def login_path(self):
        return self.login

    def answer(self, command, **options):
        """What a program of this computer says when it is run."""
        program = os.path.basename(command[0]).removesuffix(".exe")
        if program == "ffmpeg":
            return subprocess.CompletedProcess(command, 0, self.lists[command[-1].lstrip("-")], "")
        if program == "gst-inspect-1.0":
            return subprocess.CompletedProcess(command, 0 if command[-1] in self.elements else 1)
        raise AssertionError(f"not expected: {command}")

    def check(self, system="linux"):
        return {need.what: need for need in needs.check(self.cfg, system)}

    def missing(self, system="linux"):
        return sorted(what for what, need in self.check(system).items() if not need.found)


class Lists(Computer):
    def test_the_names_of_one_of_ffmpegs_lists(self):
        self.assertTrue({"libx264", "libopus"} <= needs.listed("/usr/bin/ffmpeg", "encoders"))
        self.assertIn("ddagrab", needs.listed("/usr/bin/ffmpeg", "filters"))
        self.assertNotIn("libvpx", needs.listed("/usr/bin/ffmpeg", "encoders"))

    def test_no_ffmpeg_or_one_that_does_not_run_lists_nothing(self):
        self.assertEqual(needs.listed(None, "encoders"), set())
        with mock.patch.object(needs.subprocess, "run", side_effect=OSError("exec format")):
            self.assertEqual(needs.listed("/usr/bin/ffmpeg", "encoders"), set())


class OnLinux(Computer):
    def test_on_x11_with_everything_there_nothing_is_missing(self):
        found = self.check()
        self.assertEqual(self.missing(), [])
        self.assertEqual(found["ffmpeg"].detail, "/usr/bin/ffmpeg")
        self.assertIn("ffmpeg's x11grab", found)
        self.assertIn("xdpyinfo", found)
        self.assertFalse([what for what in found if "GStreamer" in what or "Python" in what],
                         "what only Wayland needs is not asked for")

    def test_a_missing_program_is_named_with_its_use_and_its_package(self):
        self.programs -= {"xdpyinfo", "pactl"}
        found = self.check()
        self.assertEqual(self.missing(), ["pactl", "xdpyinfo"])
        self.assertIn("apt install x11-utils", found["xdpyinfo"].detail)
        self.assertIn("whether the display answers", found["xdpyinfo"].detail)
        self.assertIn("apt install pulseaudio-utils", found["pactl"].detail)

    def test_the_library_by_which_a_display_is_asked_is_looked_for_on_x11_alone(self):
        self.assertIn("libxcb", self.check())
        self.libxcb = False
        self.assertEqual(self.missing(), ["libxcb"])
        self.assertEqual(self.check()["libxcb"].detail,
                         "it asks the display for its size and its windows. Debian and Ubuntu: "
                         "sudo apt install libxcb1")
        self.session = ("2", "wayland", False)
        self.assertNotIn("libxcb", self.check())

    def test_an_ffmpeg_without_an_encoder_or_a_device_is_said_to_lack_it(self):
        self.lists["encoders"] = ENCODERS.replace("libopus", "opus")
        self.lists["devices"] = DEVICES.replace("x11grab", "xcbgrab")
        found = self.check()
        self.assertEqual(self.missing(), ["ffmpeg's libopus", "ffmpeg's x11grab"])
        self.assertIn("to encode the sound", found["ffmpeg's libopus"].detail)

    def test_without_ffmpeg_only_ffmpeg_is_said_to_be_missing_of_what_it_would_bring(self):
        self.programs.discard("ffmpeg")
        found = self.check()
        self.assertEqual(self.missing(), ["ffmpeg"])
        self.assertIn("apt install ffmpeg", found["ffmpeg"].detail)
        self.assertNotIn("ffmpeg's libx264", found)

    def test_on_wayland_the_desktops_own_way_is_asked_for(self):
        self.session = ("2", "wayland", False)
        found = self.check()
        self.assertEqual(self.missing(), [])
        self.assertNotIn("xdpyinfo", found)
        self.assertNotIn("ffmpeg's x11grab", found)
        self.assertEqual(found["a Python with the D-Bus and GLib bindings"].detail,
                         linux.SYSTEM_PYTHON, "the recorder's own has none; the system's does")

    def test_on_wayland_each_missing_part_names_its_package(self):
        self.session = ("2", "wayland", False)
        self.elements -= {"x264enc", "pipewiresrc"}
        self.programs.discard("gst-launch-1.0")
        self.bindings = set()
        found = self.check()
        self.assertEqual(self.missing(), ["GStreamer's pipewiresrc", "GStreamer's x264enc",
                                          "a Python with the D-Bus and GLib bindings",
                                          "gst-launch-1.0"])
        self.assertIn("gstreamer1.0-plugins-ugly", found["GStreamer's x264enc"].detail)
        self.assertIn("gstreamer1.0-pipewire", found["GStreamer's pipewiresrc"].detail)
        self.assertIn("python3-dbus python3-gi",
                      found["a Python with the D-Bus and GLib bindings"].detail)

    def test_on_gnome_the_encoder_is_for_when_the_extension_does_not_run(self):
        """While GNOME runs it the recorder reads the pictures as they are, and ffmpeg encodes
        them. Everywhere else on Wayland they come out of GStreamer encoded."""
        self.session, self.cfg["capture"] = ("2", "wayland", False), "auto"
        self.elements.discard("x264enc")
        for state in ("runs", "missing", "waits", "off", "all off", "fails", ""):
            with self.subTest(state), \
                    mock.patch.object(gnome_extension, "on_wayland", lambda: state):
                found = self.check()
                need, count = found["GStreamer's x264enc"], f"1 of {len(found)} missing. "
                self.assertEqual((need.found, need.spare), (False, state == "runs"))
                self.assertEqual(needs.verdict(self.cfg, list(found.values())), (
                    f"{count}The recorder records without it now.", False) if state == "runs" else (
                    f"{count}The recorder starts all the same, and records once they are there.",
                    True))
                self.assertEqual(need.line().partition(". Debian")[0], (
                    "missing  GStreamer's x264enc: JobOS records without it while GNOME runs "
                    "JobOS's extension. Once GNOME does not, it encodes the pictures, and no "
                    "picture is recorded without it") if state == "runs" else (
                    "missing  GStreamer's x264enc: it encodes the pictures"))

    def test_beside_something_that_it_needs_now_the_encoder_changes_nothing(self):
        self.session, self.cfg["capture"] = ("2", "wayland", False), "auto"
        self.elements -= {"x264enc", "pipewiresrc"}
        with mock.patch.object(gnome_extension, "on_wayland", lambda: "runs"):
            found = list(self.check().values())
        self.assertEqual(needs.verdict(self.cfg, found), (
            f"2 of {len(found)} missing. The recorder starts all the same, and records once they "
            "are there.", True))

    def test_the_status_looks_for_the_programs_alone_and_starts_none(self):
        """It is asked for often, and answers at once."""
        there, self.elements, self.libxcb = self.programs, set(), False
        for kind, own in (("x11", ["xdpyinfo"]), ("wayland", ["gst-launch-1.0"]), ("", [])):
            self.session = ("2", kind, False)
            with self.subTest(kind), mock.patch.object(
                    needs.subprocess, "run", side_effect=AssertionError("a program was started")):
                self.programs = there
                self.assertEqual(needs.programs_gone(self.cfg, "linux"), [])
                self.programs = set()
                self.assertEqual(needs.programs_gone(self.cfg, "linux"),
                                 ["ffmpeg", "pactl", "loginctl", *own])

    def test_what_gives_no_answer_about_the_elements_is_given_time_once(self):
        """The first run of `gst-inspect-1.0` on a computer reads every plugin of GStreamer. Where
        it has not ended after a long time, nothing is known of any element, whatever it has told
        of others before, and asking for the next one would take as long again."""
        self.session = ("2", "wayland", False)
        asked = []

        def answer(command, **options):
            if not command[0].endswith("gst-inspect-1.0"):
                return self.answer(command, **options)
            asked.append((command[1:], options["timeout"]))
            if command[-1] in told:
                return subprocess.CompletedProcess(command, told[command[-1]])
            raise error

        for error in (subprocess.TimeoutExpired("gst-inspect-1.0", 120), OSError("exec format")):
            for told in ({}, {"pipewiresrc": 0, "videorate": 1}):
                with self.subTest(error=error, told=told), \
                        mock.patch.object(needs.subprocess, "run", answer):
                    asked.clear()
                    found = self.check()
                    until = ("pipewiresrc", "videorate", "videoconvert")[:len(told) + 1]
                    self.assertEqual(asked, [(["--exists", name], 120) for name in until])
                    self.assertEqual([what for what in found if what.startswith("GStreamer")],
                                     ["GStreamer's elements"])
                    self.assertEqual(found["GStreamer's elements"], needs.Need(
                        "GStreamer's elements", True,
                        "they read and encode the screen, and could not be checked, because "
                        "`gst-inspect-1.0` gave no answer. Run this check again later",
                        checked=False))
                    self.assertEqual(needs.verdict(dict(self.cfg, capture="auto"),
                                                   list(found.values())),
                                     ("Nothing that JobOS can check is missing.", False))

    def test_a_named_interpreter_for_the_holder_counts(self):
        self.session = ("2", "wayland", False)
        self.bindings = {"/opt/python"}
        self.cfg["holder_python"] = "/opt/python"
        self.assertEqual(self.check()["a Python with the D-Bus and GLib bindings"].detail,
                         "/opt/python")

    def test_without_loginctl_nothing_is_said_about_a_session_that_cannot_be_known(self):
        self.programs.discard("loginctl")
        found = self.check()
        self.assertEqual(self.missing(), ["loginctl"])
        self.assertNotIn("xdpyinfo", found)
        self.assertNotIn("a login at this computer's screen", found)

    def test_without_a_login_at_the_screen_that_is_what_is_missing(self):
        self.session = ("", "none", False)
        found = self.check()
        self.assertEqual(self.missing(), ["a login at this computer's screen"])
        self.assertIn("SSH", found["a login at this computer's screen"].detail)


class AtLogin(Computer):
    """Linux with a systemd user manager: what counts is what a program finds that starts at login,
    and this terminal can find more."""

    def setUp(self):
        super().setUp()
        self.login, self.at_login = "/login/bin", set(self.programs)

    def test_what_a_login_finds_counts_and_is_named(self):
        self.programs = {"gst-inspect-1.0"}
        found = self.check()
        self.assertEqual(self.missing(), [])
        for name in ("ffmpeg", "pactl", "loginctl", "xdpyinfo"):
            self.assertEqual(found[name].detail, f"/login/bin/{name}")
        self.session = ("2", "wayland", False)
        self.assertEqual(self.check()["gst-launch-1.0"].detail, "/login/bin/gst-launch-1.0")
        self.assertEqual(self.missing(), [])

    def test_an_ffmpeg_that_this_terminal_alone_finds_is_missing_and_named(self):
        self.at_login.discard("ffmpeg")
        found = self.check()
        self.assertEqual(self.missing(), ["ffmpeg"])
        self.assertEqual(
            found["ffmpeg"].line(),
            "missing  ffmpeg: this terminal finds /usr/bin/ffmpeg, and a program that starts at "
            "login does not. Install the system's (Debian and Ubuntu: sudo apt install ffmpeg), or "
            "name that path as \"ffmpeg\" in the recorder's settings")
        self.assertEqual(needs.verdict(dict(self.cfg, capture="auto"), list(found.values())), (
            "1 of 5 missing. The recorder does not start without ffmpeg.", True))

    def test_an_ffmpeg_that_neither_finds_is_missing_as_on_every_computer(self):
        self.at_login.discard("ffmpeg")
        self.programs.discard("ffmpeg")
        self.assertEqual(self.check()["ffmpeg"].line(),
                         "missing  ffmpeg: install it (Debian and Ubuntu: sudo apt install ffmpeg) "
                         "or name its place as \"ffmpeg\" in the recorder's settings")

    def test_a_program_that_this_terminal_alone_finds_is_missing_too(self):
        self.at_login -= {"pactl", "xdpyinfo"}
        self.programs.discard("xdpyinfo")
        found = self.check()
        self.assertEqual(self.missing(), ["pactl", "xdpyinfo"])
        self.assertEqual(found["pactl"].detail,
                         "this terminal finds /usr/bin/pactl, and a program that starts at login "
                         "does not. It tells which sound devices are in use. Debian and Ubuntu: "
                         "sudo apt install pulseaudio-utils")
        self.assertEqual(found["xdpyinfo"].detail,
                         "it tells whether the display answers. Debian and Ubuntu: sudo apt "
                         "install x11-utils")

    def test_no_other_system_is_asked(self):
        self.programs.discard("ffmpeg")
        for system in ("darwin", "win32"):
            self.assertIn("ffmpeg", self.missing(system))


class OnAMac(Computer):
    def setUp(self):
        super().setUp()
        self.release = "27.2.1"
        # The two directories in which the helper application is looked for, and the
        # application in the first of them, as its build leaves it.
        applications = tempfile.TemporaryDirectory()
        self.addCleanup(applications.cleanup)
        self.own = Path(applications.name) / "home" / "Applications"
        self.of_the_mac = Path(applications.name) / "Applications"
        self.program = self.own / "JobOS.app" / "Contents" / "MacOS" / "JobOS"
        self.program.parent.mkdir(parents=True)
        self.program.touch()
        for stand_in in (mock.patch.object(needs.platform, "mac_ver",
                                           lambda: (self.release, ("", "", ""), "arm64")),
                         mock.patch.object(macos, "app_dirs",
                                           lambda: (self.own, self.of_the_mac))):
            stand_in.start()
            self.addCleanup(stand_in.stop)

    def test_with_the_application_built_and_a_recent_macos_nothing_is_missing(self):
        found = self.check("darwin")
        self.assertEqual(self.missing("darwin"), [])
        self.assertIn("ffmpeg's h264_videotoolbox", found)
        self.assertEqual(found["macOS 15 or later"].detail, "27.2.1")
        self.assertEqual(found["the helper application"].detail, str(self.program))

    def test_the_status_names_ffmpeg_and_the_application_where_they_are_gone(self):
        self.assertEqual(needs.programs_gone(self.cfg, "darwin"), [])
        self.program.unlink()
        self.programs.discard("ffmpeg")
        self.assertEqual(needs.programs_gone(self.cfg, "darwin"), ["ffmpeg", needs.HELPER])

    def test_the_application_is_found_in_the_macs_directory_and_where_the_settings_name_it(self):
        self.program.unlink()
        of_the_mac = self.of_the_mac / "JobOS.app" / "Contents" / "MacOS" / "JobOS"
        named = self.own.parent / "elsewhere" / "JobOS"
        self.cfg["app"] = str(named)
        # First the one in the Mac's directory alone, then the one that the settings name
        # as well, which comes before it.
        for program in (of_the_mac, named):
            with self.subTest(program):
                program.parent.mkdir(parents=True)
                program.touch()
                found = self.check("darwin")
                self.assertEqual(self.missing("darwin"), [])
                self.assertEqual(found["the helper application"].detail, str(program))

    def test_an_old_macos_and_a_missing_application_are_named(self):
        self.release = "14.7"
        self.program.unlink()
        found = self.check("darwin")
        self.assertEqual(self.missing("darwin"), ["macOS 15 or later", "the helper application"])
        self.assertIn("14.7", found["macOS 15 or later"].detail)
        self.assertEqual(found["the helper application"].detail,
                         f"it is not at {self.program}; build it with `jobos client helper "
                         "build`")

    def test_an_ffmpeg_that_homebrew_has_just_installed_is_found_where_it_is_linked(self):
        """This terminal does not have that directory on its `PATH`."""
        self.programs.discard("ffmpeg")
        self.assertEqual(self.missing("darwin"), ["ffmpeg"])
        self.brewed.add("ffmpeg")
        for self.processor, place in (("arm64", "/opt/homebrew/bin"), ("x86_64", "/usr/local/bin")):
            found = self.check("darwin")
            self.assertEqual(self.missing("darwin"), [])
            self.assertEqual(found["ffmpeg"].detail, f"{place}/ffmpeg")
            self.assertIn("ffmpeg's h264_videotoolbox", found, "that one is asked what it can do")
        for system in ("linux", "win32"):
            self.assertIn("ffmpeg", self.missing(system), "no other system looks there")

    def test_an_ffmpeg_that_the_settings_name_and_that_is_not_there_names_homebrew(self):
        """Where the Mac has that."""
        self.cfg["ffmpeg"] = "/opt/ffmpeg/bin/ffmpeg-7"
        self.assertEqual(self.check("darwin")["ffmpeg"].detail,
                         "install it or name its place as \"ffmpeg\" in the recorder's settings")
        self.brewed.add("brew")
        self.assertEqual(self.check("darwin")["ffmpeg"].detail,
                         "install it (with Homebrew: brew install ffmpeg) or name its place as "
                         "\"ffmpeg\" in the recorder's settings")

    def test_an_ffmpeg_without_videotoolbox_is_said_to_lack_it(self):
        self.lists["encoders"] = ENCODERS.replace("h264_videotoolbox", "h264_vt")
        self.assertEqual(self.missing("darwin"), ["ffmpeg's h264_videotoolbox"])


class OnWindows(Computer):
    def test_the_status_names_ffmpeg_alone(self):
        self.assertEqual(needs.programs_gone(self.cfg, "win32"), [])
        self.programs.clear()
        self.assertEqual(needs.programs_gone(self.cfg, "win32"), ["ffmpeg"])

    def test_of_the_module_of_a_package_the_status_knows_no_program(self):
        self.programs.clear()
        self.cfg["capture"] = "example"
        with mock.patch.object(modules, "needs", side_effect=AssertionError("it was loaded")):
            for system in ("linux", "darwin", "win32"):
                self.assertEqual(needs.programs_gone(self.cfg, system), ["ffmpeg"], system)

    def test_both_ways_to_the_screen_are_asked_for(self):
        found = self.check("win32")
        self.assertEqual(self.missing("win32"), [])
        self.assertTrue({"ffmpeg's ddagrab", "ffmpeg's gdigrab", "ffmpeg's libx264",
                         "ffmpeg's libopus"} <= set(found))

    def test_one_that_windows_does_not_run_is_said_to_be_refused_and_not_to_lack_anything(self):
        """The file is there, and none of its lists can be read. Whoever read that it lacks what the
        recorder needs would look for another ffmpeg."""
        refused = OSError(22, "An Application Control policy has blocked this file")
        refused.winerror = 4551
        for state, more in ((app_control.ON, " Smart App Control does that with a file that it does "
                                             "not know yet, as with a new version for some hours."),
                            (0, "")):
            with self.subTest(state), mock.patch.object(app_control, "state", lambda: state), \
                    mock.patch.object(needs.subprocess, "run", side_effect=refused):
                found = needs.check(self.cfg, "win32")
            self.assertEqual(found, [needs.Need("ffmpeg", False, (
                "Windows does not run /usr/bin/ffmpeg: An Application Control policy has blocked "
                f"this file.{more} Once it does, start the recorder again with `jobos client "
                "autostart on`"))])
            self.assertIn(" does not start ", needs.verdict(self.cfg, found)[0])

    def test_one_that_the_settings_name_and_that_is_not_there_names_winget_and_the_new_terminal(
            self):
        """Where this Windows has that. An ffmpeg without a name of its own is installed by the
        line below."""
        self.programs.add("winget")
        self.cfg["ffmpeg"] = "ffmpeg-7"
        found = self.check("win32")
        self.assertEqual(self.missing("win32"), ["ffmpeg"])
        self.assertIn("winget install Gyan.FFmpeg", found["ffmpeg"].detail)
        self.assertIn("new terminal", found["ffmpeg"].detail)

    def test_an_ffmpeg_that_winget_has_just_installed_is_found_where_it_is_linked(self):
        """winget adds the directory of its links to the `PATH` of programs started
        afterward. The terminal it ran in does not have it, nor does what that starts."""
        self.programs.discard("ffmpeg")
        self.links.mkdir(parents=True)
        (self.links / "ffmpeg.exe").write_bytes(b"")
        found = self.check("win32")
        self.assertEqual(self.missing("win32"), [])
        self.assertEqual(found["ffmpeg"].detail, str(self.links / "ffmpeg.exe"))
        self.assertIn("ffmpeg's ddagrab", found, "and that program is asked what it can do")
        for system in ("linux", "darwin"):
            self.assertIn("ffmpeg", self.missing(system), "no other system looks there")


class Elsewhere(Computer):
    def test_another_system_has_no_capture_module(self):
        self.assertEqual(self.missing("freebsd14"), ["a capture module for freebsd14"])

    def test_where_no_package_is_known_none_is_named(self):
        """The hints name what was tried. A system of which nothing is known gets the
        sentence without a package, and no guess."""
        self.programs.discard("ffmpeg")
        found = self.check("freebsd14")
        self.assertEqual(found["ffmpeg"].detail,
                         "install it or name its place as \"ffmpeg\" in the recorder's settings")


if __name__ == "__main__":
    unittest.main()
