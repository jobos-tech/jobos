"""Capture modules that Python packages register: the group, the setting that names one, and
what keeps a recorder from starting with it.

Nothing is installed here. `Packages` makes the stand-ins for installed packages that
`tests/test_server_engine_packages.py` makes for the engines, with entries in the group of the
capture modules.
"""

import contextlib
import functools
import io
import json
import logging
import os
import sys
import traceback
import types
import unittest
from pathlib import Path
from unittest import mock

from jobos import cli
from jobos.client.recorder import AlreadyRunning
from jobos.client.recorder import modules as M
from jobos.client.recorder import supervisor as S
from tests import test_recorder_supervisor as recorders
from tests import test_server_engine_packages as installed

CAPTURE = '''"""A stand-in for the module of a package that registers capture modules.

Each time it is imported it adds its name to the file `imported` beside itself, and each time
an object is made the kind of ring that it is made for to `made`. The file `mode`, where there
is one, says what goes wrong.
"""
import os
from pathlib import Path

from jobos.client.recorder import shared

here = Path(__file__).parent


def note(name, line):
    with open(here / name, "a", encoding="utf-8") as notes:
        notes.write(line + "\\n")


def mode():
    try:
        return (here / "mode").read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""


note("imported", __name__)
if mode() == "import fails":
    raise RuntimeError("the driver\\n   is not there.")


class Capture(shared.Capture):
    kind = "stand-in"

    def __init__(self, cfg, writers, die_with_parent):
        note("made", os.path.basename(cfg["root"]))
        if mode() == "making fails":
            raise ValueError("the setting `camera` names no device.")
        super().__init__(cfg, writers, die_with_parent)
        self.given = cfg, writers, die_with_parent

    def login(self):
        return True, False

    def screen(self):
        return "a stand-in"

    def video_arguments(self):
        return "fake264", ["-f", "rawvideo", "-i", "-", "-c:v", "fake264"]

    def feeder_command(self, writer):
        return ["feeder", writer]


class Another(Capture):
    pass


class Stranger:
    """No capture module: it does not derive from the base class."""


def factory(cfg, writers, die_with_parent):
    return Capture(cfg, writers, die_with_parent)


WORD = "not something to call"
'''

PACKAGE = "jobos-capture-stand-in"
WHO = f"The capture module stand-in of the package {PACKAGE} 1.0"
UNREAD = ("The capture modules that installed packages register could not be read, so only auto "
          "and none are known: TypeError: Pair.__new__() missing 1 required positional argument: "
          "'value'")


def damaged():
    return TypeError("Pair.__new__() missing 1 required positional argument: 'value'")


class Packages(installed.Packages):
    """Stand-ins for installed packages that register capture modules, for the length of one
    test. The group is as unread for the test as in a process that has just started."""

    def __init__(self, case):
        super().__init__(case)
        self.restart()
        case.addCleanup(self.restart)

    def add(self, package=PACKAGE, version="1.0", entries=None, modules=None, metadata=None,
            points=None):
        """Install a stand-in package. Without `entries` it registers the one entry `stand-in`,
        and without `modules` it brings the stand-in module; `points` is the whole text of its
        entry points, where a test needs one of its own."""
        if entries is None:
            entries = {"stand-in": "stand_in_capture:Capture"}
        if modules is None:
            modules = {"stand_in_capture": CAPTURE}
        if points is None:
            points = f"[{M.GROUP}]\n" + "".join(f"{name} = {value}\n"
                                                for name, value in entries.items())
        super().add(package, version, {}, modules, metadata, points)

    def restart(self):
        """What a process knows of the group when it has just started: nothing."""
        M._read.cache_clear()


class Case(recorders.Case):
    """A ring in a temporary directory whose settings name the stand-in's module."""

    def setUp(self):
        super().setUp()
        self.packages = Packages(self)
        # The recorder's own check for ffmpeg is no part of these tests.
        self.enterContext(mock.patch.object(S.programs, "find", lambda name: name))
        self.cfg.update(capture="stand-in", display="", far_source="", near_source="")

    def reason(self, capture="stand-in"):
        """Why a recorder with this `capture` does not start."""
        return S.cannot_start(dict(self.cfg, capture=capture))

    def group(self):
        return [(entry.name, entry.source, entry.unused) for entry in M.registered()]


class Group(Case):
    def test_without_packages_nothing_is_registered(self):
        self.assertEqual((self.group(), M.unread()), ([], None))

    def test_a_package_registers_a_module_and_the_setting_names_it_by_the_entrys_name(self):
        self.packages.add()
        self.assertEqual(self.group(), [("stand-in", f"{PACKAGE} 1.0", None)])
        self.assertIsNone(self.reason())
        made = self.new_ring()
        self.assertEqual(type(made.capture).__name__, "Capture")
        self.assertEqual(type(made.capture).__module__, "stand_in_capture")
        # Made as a built-in module's object is: with the settings that the writers have, the
        # writers, and what ties a child to its parent.
        cfg, writers, die_with_parent = made.capture.given
        self.assertIs(cfg, made.cfg)
        self.assertIs(writers, made.writers)
        self.assertIs(die_with_parent, S._die_with_parent)
        self.assertEqual([writer.capture for writer in made.writers], [made.capture] * 2)
        self.assertEqual(self.packages.notes("made"), ["ring"], "it is made once")

    def test_names_come_in_their_order(self):
        self.packages.add("jobos-capture-b", "2.0", modules={"stand_in_b": CAPTURE},
                          entries={"zebra": "stand_in_b:Capture", "apple": "stand_in_b:Capture"})
        self.packages.add("jobos-capture-a", modules={"stand_in_a": CAPTURE},
                          entries={"mango": "stand_in_a:Capture"})
        self.assertEqual([name for name, _, _ in self.group()], ["apple", "mango", "zebra"])

    def test_auto_and_none_read_no_entry_point_and_import_nothing_of_a_package(self):
        """Every recorder that exists has `auto`. An installed package, or a damaged one, is
        no matter of theirs."""
        self.packages.add()
        named = dict(self.cfg, display=":7", far_source="far.monitor", near_source="mic")
        module = types.SimpleNamespace(Capture=recorders.FakeCapture)
        with mock.patch.object(M, "_points", side_effect=damaged()) as read, \
                mock.patch.object(S, "capture_module", return_value=module) as built_in:
            for word in ("auto", "none"):
                self.assertIsNone(S.cannot_start(dict(named, capture=word)), word)
            self.assertIsInstance(self.new_ring(capture="auto").capture, recorders.FakeCapture)
            built_in.assert_called_once_with()
            other = os.path.join(self.tmp, "other")
            self.assertIsNone(self.new_ring(**dict(named, capture="none", root=other)).capture)
            built_in.assert_called_once_with()
        read.assert_not_called()
        self.assertEqual(self.packages.notes("imported"), [])
        self.assertNotIn("stand_in_capture", sys.modules)

    def test_reading_the_group_and_naming_another_module_run_nothing_of_a_package(self):
        self.packages.add(entries={"stand-in": "stand_in_capture:Capture"})
        self.packages.add("jobos-capture-b", modules={"stand_in_b": CAPTURE},
                          entries={"other": "stand_in_b:Capture"})
        self.assertIn("stand-in", self.reason("camera"), "a refusal names it all the same")
        self.assertIsNone(self.reason("other"))
        self.assertEqual(self.packages.notes("imported"), ["stand_in_b"])
        self.assertNotIn("stand_in_capture", sys.modules)

    def test_a_package_cannot_take_the_words_auto_and_none(self):
        self.packages.add(entries={"auto": "stand_in_capture:Capture",
                                   "none": "stand_in_capture:Capture"})
        own = "a capture module of a package needs a name of its own"
        self.assertEqual(self.group(), [
            ("auto", f"{PACKAGE} 1.0", "The name auto is that of the built-in capture modules, "
                                       f"which are the ones used; {own}"),
            ("none", f"{PACKAGE} 1.0", f"The name none stands for no capture module; {own}")])
        self.assertEqual([entry.point for entry in M.registered()], [None, None])
        self.assertEqual(self.reason("camera"),
                         "The setting `capture` is 'camera', and no capture module is registered "
                         "under that name: there are auto and none",
                         "a name that is left out is not offered a second time")
        self.assertEqual(self.packages.notes("imported"), [])

    def test_a_name_that_two_packages_register_is_used_from_neither(self):
        self.packages.add("jobos-capture-b", "2.0", modules={"stand_in_b": CAPTURE},
                          entries={"same": "stand_in_b:Capture", "only-b": "stand_in_b:Capture"})
        self.packages.add("jobos-capture-a", modules={"stand_in_a": CAPTURE},
                          entries={"same": "stand_in_a:Capture"})
        twice = ("The name same is registered more than once, by jobos-capture-a 1.0 and "
                 "jobos-capture-b 2.0, so it is used from none of them. Uninstall all but one")
        self.assertEqual(self.group(), [
            ("only-b", "jobos-capture-b 2.0", None),
            ("same", "jobos-capture-a 1.0, jobos-capture-b 2.0", twice)])
        self.assertEqual(self.reason("same"), f"The setting `capture` is 'same'. {twice}")
        with self.assertRaises(M.Unusable):
            self.new_ring(capture="same")
        self.assertEqual(self.packages.notes("imported"), [])
        # The other name of one of the two packages is used as any other.
        self.assertIsNone(self.reason("only-b"))
        self.assertTrue(self.reason("camera").endswith("there are auto, none and only-b"),
                        "a name that is not used is not offered")

    def test_one_package_that_holds_a_line_twice_registers_its_module_once(self):
        """The same name from the same package, by its name and its version, for the same
        object is one registration that was read twice, and nothing to choose between."""
        self.packages.add(points=f"[{M.GROUP}]\n" + "stand-in = stand_in_capture:Capture\n" * 2)
        self.assertEqual(self.group(), [("stand-in", f"{PACKAGE} 1.0", None)])
        self.assertIsNone(self.reason())

    def test_one_package_that_the_environment_lists_twice_registers_its_module_once(self):
        self.packages.add()
        # Read twice, the entry points are what two listings of the one package give.
        listings = [M._points(), M._points()]
        twice = {name: [point for listing in listings for point in listing[name]]
                 for name in listings[0]}
        self.assertEqual([len(points) for points in twice.values()], [2])
        with mock.patch.object(M, "_points", return_value=twice):
            self.assertEqual(self.group(), [("stand-in", f"{PACKAGE} 1.0", None)])
            self.assertIsNone(self.reason())

    def test_a_name_that_one_package_registers_for_two_objects_is_used_for_neither(self):
        self.packages.add(points=f"[{M.GROUP}]\nstand-in = stand_in_capture:Capture\n"
                                 "stand-in = stand_in_capture:Another\n")
        twice = (f"The name stand-in is registered more than once, by {PACKAGE} 1.0 and "
                 f"{PACKAGE} 1.0, so it is used from none of them. Uninstall all but one")
        self.assertEqual(self.group(), [("stand-in", f"{PACKAGE} 1.0, {PACKAGE} 1.0", twice)])
        self.assertEqual(self.reason(), f"The setting `capture` is 'stand-in'. {twice}")
        self.assertEqual(self.packages.notes("imported"), [])

    def test_two_versions_of_one_package_are_two_packages(self):
        """An environment lists them both where they lie in two of its directories, which is
        stood in for here."""
        versions = [types.SimpleNamespace(
            name="same", value="stand_in_capture:Capture",
            dist=types.SimpleNamespace(name="jobos-capture-a", version=version))
            for version in ("1.0", "2.0")]
        with mock.patch.object(M, "_points", return_value={"same": versions}):
            self.assertEqual(self.group(), [
                ("same", "jobos-capture-a 1.0, jobos-capture-a 2.0",
                 "The name same is registered more than once, by jobos-capture-a 1.0 and "
                 "jobos-capture-a 2.0, so it is used from none of them. Uninstall all but one")])

    def test_the_group_is_read_once_in_a_process(self):
        self.packages.add()
        with mock.patch.object(M, "_points", wraps=M._points) as read:
            first = M.registered()
            self.assertIsNone(self.reason())
            self.reason("camera")
            self.new_ring()
            self.assertIs(M.registered(), first)
            self.assertIsNone(M.unread())
        self.assertEqual(read.call_count, 1)

    def test_a_package_whose_metadata_lacks_its_name_is_listed_all_the_same(self):
        self.packages.add("jobos-capture-nameless", "3",
                          metadata="Metadata-Version: 2.1\nVersion: 3\n")
        self.assertEqual(self.group(), [("stand-in", "an unnamed package 3", None)])
        self.assertIsNone(self.reason())
        # A Python that raises for metadata without a name, and an entry without a package.
        self.assertEqual(M._package(types.SimpleNamespace(dist=None)), "an unnamed package")


class Refused(Case):
    """What is said before anything is started, in one sentence."""

    def test_a_word_that_names_nothing_is_said_with_those_that_do(self):
        """Such a word recorded the X display that the settings happened to name, or failed
        for the settings it lacked."""
        for word in ("camera", "Auto", "", None, False, 7, ["auto"]):
            with self.subTest(word):
                self.assertEqual(self.reason(word),
                                 f"The setting `capture` is {word!r}, and no capture module is "
                                 "registered under that name: there are auto and none")
        named = dict(self.cfg, capture="camera", display=":7", far_source="far.monitor",
                     near_source="mic")
        self.assertIn("'camera'", S.cannot_start(named), "also where a display is named")
        self.packages.add()
        self.packages.restart()
        self.assertTrue(self.reason("camera").endswith("there are auto, none and stand-in"))

    def test_a_ring_is_not_made_with_such_a_word_either(self):
        with self.assertRaises(M.Unusable) as refused:
            self.new_ring(capture="camera", display=":7", far_source="far", near_source="near")
        self.assertIn("'camera'", str(refused.exception))
        self.assertNotIn("stand_in_capture", sys.modules)

    def test_without_a_module_the_devices_are_still_what_must_be_named(self):
        self.assertEqual(self.reason("none"), "without a capture module the settings must name: "
                                              "display, far_source, near_source")

    def test_metadata_that_cannot_be_read_is_said_where_a_module_was_named(self):
        """One line without `=` in the entry points of any installed package makes
        `importlib.metadata` fail for every package. Whether it does is that module's
        business, so its failure is stood in for here."""
        self.packages.add()
        with mock.patch.object(M, "_points", side_effect=damaged()):
            self.assertEqual((self.group(), M.unread()), ([], UNREAD))
            self.assertEqual(self.reason(), f"The setting `capture` is 'stand-in'. {UNREAD}")
            self.assertIsNone(self.reason("auto"))

    def test_a_module_that_fails_when_it_is_imported(self):
        self.packages.add()
        self.packages.mode("import fails")
        # The error's text is put on one line, and its full stop is left out.
        self.assertEqual(self.reason(),
                         f"{WHO} could not be loaded: RuntimeError: the driver is not there")

    def test_an_entry_that_names_what_is_not_there(self):
        self.packages.add(entries={"stand-in": "no_such_module_of_jobos:Capture",
                                   "absent": "stand_in_capture:Absent"})
        self.assertEqual(self.reason(), f"{WHO} could not be loaded: ModuleNotFoundError: No "
                                        "module named 'no_such_module_of_jobos'")
        self.assertEqual(self.reason("absent"),
                         f"The capture module absent of the package {PACKAGE} 1.0 could not be "
                         "loaded: AttributeError: module 'stand_in_capture' has no attribute "
                         "'Absent'")

    def test_an_entry_that_is_no_reference_at_all(self):
        """Up to Python 3.14 such an entry is found to name nothing when it is loaded. From
        3.15 on the metadata that holds it is refused when it is read, for every package."""
        self.packages.add(entries={"words": "not a reference at all"})
        said = self.reason("words")
        if M.unread() is None:
            self.assertTrue(said.startswith(f"The capture module words of the package {PACKAGE} "
                                            "1.0 could not be loaded: "), said)
        else:
            self.assertIn("not a reference at all", M.unread())
            self.assertEqual(said, f"The setting `capture` is 'words'. {M.unread()}")

    def test_an_entry_whose_object_is_no_class_of_a_capture_module(self):
        self.packages.add(entries={name: f"stand_in_capture:{name}"
                                   for name in ("Stranger", "factory", "WORD")})
        for name in ("Stranger", "factory", "WORD"):
            with self.subTest(name):
                self.assertEqual(
                    self.reason(name),
                    f"The capture module {name} of the package {PACKAGE} 1.0 is no capture "
                    "module: what its entry point gave is no class that derives from "
                    "`jobos.client.recorder.shared.Capture`")
        self.assertEqual(self.packages.notes("made"), [], "nothing is made to find that out")

    def test_a_long_error_is_cut_and_one_without_a_text_is_named_by_its_kind(self):
        self.assertEqual(M._said(ValueError("x" * 400)), f"ValueError: {'x' * 300}")
        self.assertEqual(M._said(KeyError()), "KeyError")
        self.assertEqual(M._said(OSError("no\n\tanswer...")), "OSError: no answer")


class NotMade(Case):
    """A module whose object cannot be made. That is found where the object is made: once the
    ring is claimed, so that no source is opened under a recorder that runs already."""

    SAID = f"{WHO} could not be made: ValueError: the setting `camera` names no device"

    def setUp(self):
        super().setUp()
        self.packages.add()
        self.packages.mode("making fails")

    def failure(self, **settings):
        """What the making of a ring with these settings raised. Its traceback holds the
        recorder that was not made, as it does for a program that looks into the failure."""
        try:
            S.Ring(dict(self.cfg, **settings))
        except Exception as error:
            return error
        self.fail("the ring was made")

    def test_the_failure_names_the_entry_its_package_and_what_went_wrong(self):
        failed = self.failure()
        self.assertIsInstance(failed, M.Unusable)
        self.assertEqual(str(failed), self.SAID)
        self.assertIsInstance(failed.__cause__, ValueError)
        self.assertEqual(self.packages.notes("made"), ["ring"])

    def test_the_ring_is_free_again_at_once_and_its_log_is_closed(self):
        failed = self.failure()
        [made] = [frame.f_locals["self"] for frame, _ in traceback.walk_tb(failed.__traceback__)
                  if isinstance(frame.f_locals.get("self"), S.Ring)]
        self.assertEqual((made.lock.closed, made.logfh.closed), (True, True))
        self.assertIsNot(S.claimed(self.root), True)
        self.packages.mode("")
        self.assertTrue(self.new_ring().capture)

    def test_a_built_in_module_that_fails_raises_its_own_error(self):
        broken = types.SimpleNamespace(Capture=mock.Mock(side_effect=OSError("no library")))
        with mock.patch.object(S, "capture_module", return_value=broken):
            failed = self.failure(capture="auto")
        self.assertEqual((type(failed), str(failed)), (OSError, "no library"))
        self.assertIsNot(S.claimed(self.root), True)

    def test_a_module_is_not_made_while_a_recorder_runs_for_the_ring(self):
        self.new_ring(capture="none")
        with self.assertRaises(AlreadyRunning):
            self.new_ring(capture="stand-in")
        self.assertEqual(self.packages.notes("made"), [])


class Commands(Case):
    """The two programs that start a recorder say each reason in one line. The recorder's own
    ends with status 1, and `jobos client run` with that of settings that are refused, where the
    settings alone are the reason."""

    def setUp(self):
        super().setUp()
        self.packages.add()
        self.enterContext(mock.patch.dict(os.environ, {"JOBOS_HOME": self.home}))
        self.settings = Path(self.home, "config", "recorder.json")
        self.settings.parent.mkdir(parents=True)
        # `jobos client run` sets up logging for its process, which here is the test run.
        root = logging.getLogger()
        handlers, level = root.handlers[:], root.level
        self.addCleanup(root.setLevel, level)
        self.addCleanup(lambda: [root.removeHandler(handler) for handler in root.handlers[:]
                                 if handler not in handlers])
        # A recorder that starts all the same must not run for the length of the tests.
        self.ran = self.enterContext(mock.patch.object(
            S.Ring, "run", side_effect=AssertionError("the recorder was started")))

    def run_with(self, command, status, **settings):
        self.settings.write_text(json.dumps(settings), encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = command()
        self.ran.assert_not_called()
        self.assertEqual((code, out.getvalue()), (status, ""), err.getvalue())
        return err.getvalue()

    def refused(self, said, status=S.SETTINGS_REFUSED, **settings):
        client = functools.partial(cli.main, ["client", "run"])
        self.assertEqual(self.run_with(client, status, **settings),
                         f"jobos: {said} ({self.settings})\n")
        self.packages.restart()
        self.assertEqual(self.run_with(functools.partial(S.main, []), 1, **settings), f"{said}\n")

    def test_an_unknown_word(self):
        self.refused("The setting `capture` is 'camera', and no capture module is registered "
                     "under that name: there are auto, none and stand-in", capture="camera")

    def test_a_module_that_cannot_be_loaded(self):
        self.packages.mode("import fails")
        self.refused(f"{WHO} could not be loaded: RuntimeError: the driver is not there",
                     capture="stand-in")

    def test_a_module_whose_object_cannot_be_made(self):
        self.packages.mode("making fails")
        self.refused(NotMade.SAID, status=1, capture="stand-in")
        self.assertFalse(Path(self.home, "data", "ring", "status.json").exists())


if __name__ == "__main__":
    unittest.main()
