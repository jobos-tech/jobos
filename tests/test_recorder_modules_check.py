"""`jobos client check` where the settings name the capture module of a package, and
`jobos client modules`, the list of what the setting can name.
"""

import contextlib
import io
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from jobos import cli
from jobos.client.recorder import needs, shared
from jobos.client.recorder import modules as M
from tests import test_recorder_modules as packaged
from tests.test_recorder_modules import PACKAGE, UNREAD, WHO

CHECKS = '''"""Capture modules that say what they need here, each in its way."""
from stand_in_capture import Capture


class Says(Capture):
    @classmethod
    def needs(cls, cfg):
        there = cfg.get("light") == "on"
        return [("a camera", True, "/dev/camera"),
                ("a light", there, "" if there else f"switch it on, says {cfg['ffmpeg']}")]


class Yields(Capture):
    @classmethod
    def needs(cls, cfg):
        yield "a camera", False, f"none answers {cfg['ffmpeg']}"


class Nothing(Capture):
    @classmethod
    def needs(cls, cfg):
        return []


class Raises(Capture):
    @classmethod
    def needs(cls, cfg):
        raise RuntimeError("the driver\\n   is not there.")


class Pairs(Capture):
    @classmethod
    def needs(cls, cfg):
        return [("a camera", True, ""), ("a light", True)]


class Numbers(Capture):
    @classmethod
    def needs(cls, cfg):
        return [("a camera", 1, "")]


class Things(Capture):
    @classmethod
    def needs(cls, cfg):
        return [(b"a camera", True, "")]


class Unsaid(Capture):
    @classmethod
    def needs(cls, cfg):
        return [("a camera", False, None)]
'''

NAMES = ("Says", "Yields", "Nothing", "Raises", "Pairs", "Numbers", "Things", "Unsaid")
FFMPEG = "/a/place/ffmpeg"
FOUND = f"ok       ffmpeg: {FFMPEG}"
ALL_THERE = "This computer has what the recorder needs."


class Case(packaged.Case):
    """The client's commands with a home of their own, whose settings name a module."""

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(needs.programs, "find",
                                            lambda name, system=None, path=None: FFMPEG))
        # The service manager of this computer is no part of the test, nor is an agent on it.
        self.enterContext(mock.patch.object(needs.autostart, "login_path", return_value=None))
        self.enterContext(mock.patch.object(needs.programs, "of_hermes", return_value=None))
        self.enterContext(mock.patch.dict(os.environ, {"JOBOS_HOME": self.home}))
        self.settings = Path(self.home, "config", "recorder.json")
        self.packages.add(modules={"stand_in_capture": packaged.CAPTURE,
                                   "stand_in_checks": CHECKS},
                          entries={"stand-in": "stand_in_capture:Capture",
                                   **{name.lower(): f"stand_in_checks:{name}" for name in NAMES}})

    def configure(self, **settings):
        self.settings.parent.mkdir(parents=True, exist_ok=True)
        self.settings.write_text(json.dumps(settings), encoding="utf-8")

    def client(self, *arguments):
        """A command as in a process of its own: its status, its lines and its errors."""
        self.packages.restart()
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["client", *arguments])
        return code, out.getvalue().splitlines(), err.getvalue()


class Check(Case):
    def check(self, capture, **more):
        self.configure(capture=capture, **more)
        code, lines, err = self.client("check")
        self.assertEqual(err, "")
        self.assertEqual(lines.pop(0), FOUND, "ffmpeg comes first, as for every module")
        self.assertEqual(self.packages.notes("made"), [], "no module is made to ask it")
        return code, lines

    def test_a_module_says_what_it_needs_here(self):
        """It is given the settings as the recorder has them: its own option, and the ffmpeg
        that was found."""
        self.assertEqual(self.check("says"), (1, [
            "ok       a camera: /dev/camera",
            f"missing  a light: switch it on, says {FFMPEG}",
            "1 of 3 missing. The recorder records once they are there."]))
        self.assertEqual(self.check("says", light="on"), (0, [
            "ok       a camera: /dev/camera", "ok       a light", ALL_THERE]))
        self.assertEqual(self.check("nothing"), (0, [ALL_THERE]))
        self.assertEqual(self.check("yields")[1][0],
                         f"missing  a camera: none answers {FFMPEG}")

    def test_without_an_ffmpeg_a_module_is_asked_with_the_name_in_the_settings(self):
        cfg = {"ffmpeg": "my-ffmpeg", "capture": "yields"}
        with mock.patch.object(needs.programs, "find", return_value=None):
            ffmpeg, camera = needs.check(cfg, "linux")
        self.assertFalse(ffmpeg.found)
        self.assertEqual(camera.detail, "none answers my-ffmpeg")

    def test_a_module_that_does_not_say_is_named_with_its_package(self):
        self.assertEqual(self.check("stand-in"), (0, [
            f"unknown  the capture module stand-in of the package {PACKAGE} 1.0: it records "
            "here, and JobOS cannot check what it needs",
            "Nothing that JobOS can check is missing."]))

    def test_a_check_that_fails_is_a_need_that_is_not_met(self):
        """That the recorder starts without what is missing is said of the modules of JobOS.
        Of another one it is not known: what its check found can keep it from being made."""
        for name, said in (
                ("raises", "RuntimeError: the driver is not there"),
                ("pairs", "ValueError: not enough values to unpack (expected 3, got 2)"),
                ("numbers", "TypeError: ('a camera', 1, '') is not a text, whether it is there "
                            "(True or False) and a text"),
                ("things", "TypeError: (b'a camera', True, '') is not a text, whether it is "
                           "there (True or False) and a text"),
                ("unsaid", "TypeError: ('a camera', False, None) is not a text, whether it is "
                           "there (True or False) and a text")):
            with self.subTest(name):
                self.assertEqual(self.check(name), (1, [
                    f"missing  the capture module {name} of the package {PACKAGE} 1.0: its "
                    f"check of what it needs failed: {said}",
                    "1 of 2 missing. The recorder records once they are there."]))

    def test_a_module_that_cannot_be_used_keeps_the_recorder_from_starting(self):
        without = "1 of 2 missing. The recorder does not start without its capture module."
        code, lines = self.check("camera")
        self.assertEqual((code, len(lines), lines[1]), (1, 2, without))
        self.assertTrue(lines[0].startswith(
            "missing  the capture module: The setting `capture` is 'camera', and no capture "
            "module is registered under that name: there are auto, none, "), lines[0])
        self.packages.mode("import fails")
        self.assertEqual(self.check("stand-in"), (1, [
            f"missing  the capture module: {WHO} could not be loaded: RuntimeError: the driver "
            "is not there", without]))

    def test_no_system_is_asked_for_what_a_module_of_a_package_needs(self):
        """Also on a system that JobOS has no module for."""
        cfg = {"ffmpeg": "ffmpeg", "capture": "nothing"}
        for system in ("linux", "darwin", "win32", "freebsd14"):
            self.assertEqual(needs.check(cfg, system), [needs.Need("ffmpeg", True, FFMPEG)])
        self.assertEqual(cfg, {"ffmpeg": "ffmpeg", "capture": "nothing"})

    def test_the_words_of_the_built_in_modules_ask_the_system_and_no_package(self):
        asked = [needs.Need("a system", True)]
        for name, system in (("_linux", "linux"), ("_macos", "darwin"), ("_windows", "win32")):
            with mock.patch.object(needs, name, return_value=asked), \
                    mock.patch.object(M, "_points", side_effect=AssertionError):
                for settings in ({}, {"capture": "auto"}, {"capture": "none"}):
                    self.assertEqual(needs.check({"ffmpeg": "ffmpeg", **settings}, system)[1:],
                                     asked, f"{settings} on {system}")

    def test_the_command_goes_on_saying_that_the_recorder_starts_without_what_jobos_needs(self):
        for word in ("auto", "none"):
            self.configure(capture=word, display=":7", far_source="far", near_source="near")
            with mock.patch.object(needs, "check",
                                   return_value=[needs.Need("a screen", False, "log in")]):
                self.assertEqual(self.client("check"), (1, [
                    "missing  a screen: log in",
                    "1 of 1 missing. The recorder starts all the same, and records once they "
                    "are there."], ""), word)

    def test_the_base_class_says_that_it_does_not_know(self):
        self.assertIsNone(shared.Capture.needs({}))


class Listing(Case):
    """`jobos client modules`, in the form of `jobos server engines`."""

    def setUp(self):
        super().setUp()
        self.packages.add("jobos-capture-b", "2.0", modules={"stand_in_b": packaged.CAPTURE},
                          entries={"camera": "stand_in_b:Capture"})
        self.names = sorted(["camera", "stand-in", *map(str.lower, NAMES)])
        self.wide = len(f"{PACKAGE} 1.0")

    def line(self, name, chosen="", says=""):
        source = ("built in" if name in ("auto", "none")
                  else "jobos-capture-b 2.0" if name == "camera" else f"{PACKAGE} 1.0")
        return f"{name:8}   {source:{self.wide}}   {chosen:6}   {says}".rstrip()

    def test_every_name_is_a_line_and_the_one_in_the_settings_is_marked(self):
        # Without a settings file the choice is the module of this system, and the listing
        # leaves nothing behind.
        self.assertEqual(self.client("modules"), (0, [
            self.line("auto", "chosen"), self.line("none"), *map(self.line, self.names)], ""))
        self.assertFalse(Path(self.home).exists())
        self.configure(capture="none")
        self.assertEqual(self.client("modules")[1][:2],
                         [self.line("auto"), self.line("none", "chosen")])
        self.assertEqual(self.packages.notes("imported"), [], "the listing loads no module")
        self.configure(capture="camera")
        self.assertEqual(self.client("modules"), (0, [
            self.line("auto"), self.line("none"), self.line("camera", "chosen"),
            *map(self.line, self.names[1:])], ""))
        self.assertEqual(self.packages.notes("imported"), ["stand_in_b"])
        code, lines, err = self.client("modules", "--json")
        self.assertEqual((code, err), (0, ""))
        listed = json.loads("\n".join(lines))
        self.assertEqual(listed[0], {"name": "auto", "source": "built in", "chosen": False,
                                     "used": True, "says": None})
        self.assertEqual(listed[2], {"name": "camera", "source": "jobos-capture-b 2.0",
                                     "chosen": True, "used": True, "says": None})
        self.assertEqual([entry["name"] for entry in listed], ["auto", "none", *self.names])

    def test_the_chosen_module_says_what_is_wrong_with_it_and_no_other_line_does(self):
        self.packages.mode("import fails")
        self.configure(capture="stand-in")
        broken = self.line("stand-in", "chosen", f"{WHO} could not be loaded: RuntimeError: "
                                                 "the driver is not there.")
        self.assertEqual(self.client("modules"), (0, [
            broken if name == "stand-in" else self.line(name)
            for name in ("auto", "none", *self.names)], ""))
        self.assertEqual(self.packages.notes("made"), [])

    def test_a_name_that_is_not_used_has_its_reason_on_its_line(self):
        self.packages.add("jobos-capture-c", "3.0", modules={"stand_in_c": packaged.CAPTURE},
                          entries={"auto": "stand_in_c:Capture", "camera": "stand_in_c:Capture"})
        self.configure(capture="camera")
        code, lines, err = self.client("modules")
        both = "jobos-capture-b 2.0, jobos-capture-c 3.0"
        twice = ("The name camera is registered more than once, by jobos-capture-b 2.0 and "
                 "jobos-capture-c 3.0, so it is used from none of them. Uninstall all but one.")
        self.assertEqual((code, lines[:4], err), (0, [
            "auto       built in",
            "none       built in",
            f"auto       {'jobos-capture-c 3.0':{len(both)}}            The name auto is that "
            "of the built-in capture modules, which are the ones used; a capture module of a "
            "package needs a name of its own.",
            f"camera     {both}   chosen   {twice}"], ""))
        listed = json.loads("\n".join(self.client("modules", "--json")[1]))
        self.assertEqual([(entry["name"], entry["chosen"], entry["used"])
                          for entry in listed[:4]],
                         [("auto", False, True), ("none", False, True), ("auto", False, False),
                          ("camera", True, False)])
        # With the word itself in the settings, the built-in modules are the choice.
        self.configure(capture="auto")
        self.assertEqual([entry["chosen"] for entry in json.loads(
            "\n".join(self.client("modules", "--json")[1]))][:3], [True, False, False])

    def test_a_name_that_is_not_registered_is_said_in_a_last_line(self):
        self.configure(capture="screen")
        code, lines, err = self.client("modules")
        self.assertEqual((code, err, len(lines)), (0, "", 3 + len(self.names)))
        self.assertTrue(lines[-1].startswith("The setting `capture` is 'screen', and no capture "
                                             "module is registered under that name: there are "
                                             "auto, none, camera, "), lines[-1])
        self.assertTrue(lines[-1].endswith(" and yields."), lines[-1])

    def test_where_the_packages_cannot_be_read_the_listing_says_so_and_fails(self):
        self.configure(capture="camera")
        for more in ((), ("--json",)):
            with mock.patch.object(M, "_points", side_effect=packaged.damaged()):
                code, lines, err = self.client("modules", *more)
            self.assertEqual((code, err), (1, f"jobos: {UNREAD}.\n"))
            if more:
                self.assertEqual([entry["name"] for entry in json.loads("\n".join(lines))],
                                 ["auto", "none"])
            else:
                self.assertEqual(lines, ["auto   built in", "none   built in",
                                         f"The setting `capture` is 'camera'. {UNREAD}."])

    def test_settings_that_cannot_be_read_are_said_as_by_the_other_commands(self):
        self.configure()
        self.settings.write_text("[1, 2]", encoding="utf-8")
        for command in ("modules", "check"):
            code, lines, err = self.client(command)
            self.assertEqual((code, lines), (1, []), command)
            self.assertTrue(err.startswith(f"jobos: cannot read {self.settings}: "), err)


if __name__ == "__main__":
    unittest.main()
