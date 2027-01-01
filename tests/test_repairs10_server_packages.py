"""Installed packages of which some cannot be read: what is listed of the others then, and what is
said of these.

Nothing is installed here. A stand-in for an installed package is a directory on the path with
the files that an installer writes there. In two of three the file of the entry points is damaged
afterward: one is cut off in its second line, as a full disk leaves a file, and one holds bytes
that are no text in UTF-8.
"""

import contextlib
import importlib
import io
import json
import os
import tempfile
import threading
import types
import unittest
from importlib import metadata
from pathlib import Path
from unittest import mock

from jobos import cli, entrypoints, paths
from jobos.client.recorder import modules
from jobos.server import engines, passes
from jobos.server.archive import Archive
from tests import test_recorder_modules as with_capture
from tests import test_server_engine_packages as with_engines
from tests import test_server_passes as with_passes

GROUPS = (modules.GROUP, engines.GROUP, passes.GROUP)

WHOLE = f"""[{modules.GROUP}]
whole = stand_in_capture:Capture

[{engines.GROUP}]
whole = stand_in_engine:Engine

[{passes.GROUP}]
whole = stand_in_pass:Pass
"""

CUT_OFF = f"[{modules.GROUP}]\npattern".encode()
NO_TEXT = f"[{passes.GROUP}]\nminutes = \xff\xfe:Minutes\n".encode("latin-1")


def install(directory, package, version, points=None, described=None):
    """Install a stand-in: its metadata, and its entry points where it has any. Returns the
    directory of its metadata."""
    info = directory / f"{package.replace('-', '_')}-{version}.dist-info"
    info.mkdir(parents=True)
    if described is None:
        described = f"Metadata-Version: 2.1\nName: {package}\nVersion: {version}\n"
    (info / "METADATA").write_text(described, encoding="utf-8")
    if points is not None:
        (info / "entry_points.txt").write_text(points, encoding="utf-8")
    # Python keeps what it found in a directory until that has another time of change, and two
    # changes can have the same.
    importlib.invalidate_caches()
    return info


def damage(info, data=CUT_OFF):
    (info / "entry_points.txt").write_bytes(data)


def words(info):
    """Python's own words for what is wrong with the entry points of a package."""
    try:
        metadata.Distribution.at(info).entry_points
    except Exception as error:
        return f"{type(error).__name__}: {error}"
    raise AssertionError(f"the entry points in {info} can be read")


def told(points):
    """Everything that is told of entry points by their names, in its order."""
    return [(name, [(point.value, point.group, point.dist.name, point.dist.version)
                    for point in named]) for name, named in points.items()]


class Case(unittest.TestCase):
    def setUp(self):
        # It has the directory `root` on the path for the length of the test, and a registry of
        # engines that is as new.
        self.packages = with_engines.Packages(self)
        self.root = self.packages.root
        modules._read.cache_clear()
        self.addCleanup(modules._read.cache_clear)


class Reading(Case):
    """`entrypoints.points`, with which each of the three groups is read."""

    def by_python(self, group):
        """What `importlib.metadata.entry_points` gives of a group, by the names."""
        found = {}
        for point in metadata.entry_points(group=group):
            found.setdefault(point.name, []).append(point)
        return told(found)

    def unread(self, group=modules.GROUP):
        with self.assertRaises(entrypoints.Unread) as caught:
            entrypoints.points(group)
        return caught.exception

    def a_set(self):
        """Packages that can all be read. One is there in two versions, and the path leads to
        the newer one first."""
        install(self.root, "jobos-zebra", "2.0", WHOLE + "stripes = stand_in_pass:Pass\n")
        install(self.root, "jobos-apple", "1.0", f"[{modules.GROUP}]\nwhole = apple:Capture\n"
                                                 f"core = apple:Capture\ncore = apple:Capture\n")
        install(self.root, "a-tool", "3.1", "[console_scripts]\na-tool = a_tool:main\n")
        install(self.root, "a-library", "0.4")
        install(self.root, "Jobos.Twice", "1.0", f"[{modules.GROUP}]\nwhole = twice:Capture\n"
                                                 f"older = twice:Capture\n")
        over = self.root / "over"
        install(over, "jobos-twice", "2.0", f"[{modules.GROUP}]\nwhole = twice:Capture\n"
                                            f"newer = twice:Capture\n")
        self.packages.on_path(over)

    def test_packages_that_can_be_read_are_read_as_python_reads_them(self):
        """The names, the packages of each and the order of both."""
        self.a_set()
        for group in (*GROUPS, "console_scripts", "jobos.no-such-group"):
            with self.subTest(group=group):
                self.assertEqual(told(entrypoints.points(group)), self.by_python(group))
        found = entrypoints.points(modules.GROUP)
        self.assertEqual(sorted(found), ["core", "newer", "whole"], "the older one is not read")
        self.assertEqual({point.dist.version for point in found["newer"]}, {"2.0"})

    def test_one_that_cannot_be_read_costs_its_own_names_alone(self):
        self.a_set()
        there = {group: self.by_python(group) for group in GROUPS}
        for data in (CUT_OFF, NO_TEXT):
            damage(install(self.root, "jobos-damaged", str(len(data))), data)
        for group in GROUPS:
            with self.subTest(group=group):
                unread = self.unread(group)
                self.assertEqual(told(unread.points), there[group])
                self.assertEqual(len(unread.packages), 1, "the two are one package, found twice")

    def test_of_a_package_that_is_found_twice_the_first_is_asked(self):
        """Python imports from the first as well. A damaged one behind it costs nothing, and a
        damaged one in front of it is not made up for."""
        over = self.root / "over"
        first = install(over, "jobos-twice", "2.0", f"[{modules.GROUP}]\nnewer = twice:Capture\n")
        damage(install(self.root, "jobos-twice", "1.0"))
        self.packages.on_path(over)
        self.assertEqual(list(entrypoints.points(modules.GROUP)), ["newer"])
        damage(first)
        damage(self.root / "jobos_twice-1.0.dist-info",
               f"[{modules.GROUP}]\nolder = twice:Capture\n".encode())
        unread = self.unread()
        self.assertEqual((unread.points, [name for name, _ in unread.packages]),
                         ({}, ["the package jobos-twice 2.0"]))

    def test_a_package_is_named_as_far_as_its_metadata_says(self):
        """By where that lies, where it gives no name. The names come in their order."""
        lines = "Metadata-Version: 2.1\n"
        for package, described in (("jobos-b", None), ("jobos-a", lines + "Name: jobos-a\n"),
                                   ("jobos-c", lines + "Version: 1.0\n"), ("jobos-d", "")):
            damage(install(self.root, package, "1.0", described=described))
        damage(install(self.root, "jobos-e", "1.0"))
        (self.root / "jobos_e-1.0.dist-info" / "METADATA").write_bytes(b"Name: \xff\xfe\n")
        self.assertEqual([name for name, _ in self.unread().packages], [
            "the package jobos-a", "the package jobos-b 1.0",
            *(f"the package whose metadata lies in {self.root / f'jobos_{letter}-1.0.dist-info'}"
              for letter in "cde")])

    def test_a_package_that_gives_no_name_is_read_too(self):
        """An egg is one whose name stands in its metadata alone. Without it Python cannot
        compare the package with another, and reads none of the installed ones."""
        install(self.root, "jobos-whole", "1.0", WHOLE)
        for name in ("one", "two"):
            info = self.root / f"{name}-1.0.egg" / "EGG-INFO"
            info.mkdir(parents=True)
            (info / "entry_points.txt").write_text(f"[{modules.GROUP}]\n{name} = {name}:Capture\n",
                                                   encoding="utf-8")
            self.packages.on_path(info.parent)
        self.assertEqual(sorted(entrypoints.points(modules.GROUP)), ["one", "two", "whole"])
        self.assertEqual([entry.source for entry in modules.registered()],
                         ["an unnamed package", "an unnamed package", "jobos-whole 1.0"])

    def test_a_package_that_another_finder_gives_is_read_too(self):
        """Such a one may lack what Python's own have: the name by which packages are compared
        and the place of the metadata. None of two is taken for the other then."""
        def given(*names, **more):
            return types.SimpleNamespace(**more, entry_points=metadata.EntryPoints(
                metadata.EntryPoint(name, "a:B", modules.GROUP) for name in names))

        class Broken:
            @property
            def entry_points(self):
                raise RuntimeError("the index is gone.")

        found = [given("one"), given("two"), given("three", _normalized_name="same"),
                 given("four", _normalized_name="same"), Broken()]
        with mock.patch.object(metadata, "distributions", return_value=found):
            unread = self.unread()
        self.assertEqual(list(unread.points), ["one", "two", "three"])
        self.assertEqual(unread.says("capture module"), (
            "What an unnamed package registers could not be read, so any capture module that it "
            "brings is missing here: install that package anew (RuntimeError: the index is gone)"))

    def test_the_sentence_for_one_package_and_for_several(self):
        """With Python's words for each error once, on one line and cut as elsewhere."""
        def says(*errors):
            return entrypoints.Unread({}, [(f"the package {letter} 1.0", error) for letter, error
                                           in zip("cab", errors)]).says("pass")

        self.assertEqual(says(ValueError("a\n  value.")), (
            "What the package c 1.0 registers could not be read, so any pass that it brings is "
            "missing here: install that package anew (ValueError: a value)"))
        self.assertEqual(says(ValueError("x" * 400), KeyError()), (
            "What the package a 1.0 and the package c 1.0 register could not be read, so any pass "
            "that they bring is missing here: install each of them anew "
            f"(KeyError; ValueError: {'x' * 300})"))
        self.assertEqual(says(*(TypeError("cut off") for _ in range(3))), (
            "What the package a 1.0, the package b 1.0 and the package c 1.0 register could not be "
            "read, so any pass that they bring is missing here: install each of them anew "
            "(TypeError: cut off)"))


class Readers(Case):
    """One package that is whole beside two that are damaged, for each kind of extension."""

    def setUp(self):
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(mock.patch.dict(os.environ, {"JOBOS_HOME": tmp.name}))
        install(self.root, "jobos-whole", "1.0", WHOLE)
        for name, source in (("stand_in_capture", with_capture.CAPTURE),
                             ("stand_in_engine", with_engines.ENGINE),
                             ("stand_in_pass", with_passes.PASS)):
            (self.root / f"{name}.py").write_text(source, encoding="utf-8")
            self.packages.modules.add(name)
        cut_off = install(self.root, "jobos-cut-off", "1.1")
        no_text = install(self.root, "jobos-no-text", "2.0")
        damage(cut_off, CUT_OFF)
        damage(no_text, NO_TEXT)
        self.wrong = f"{words(cut_off)}; {words(no_text)}"

    def sentence(self, what):
        return ("What the package jobos-cut-off 1.1 and the package jobos-no-text 2.0 register "
                f"could not be read, so any {what} that they bring is missing here: install each "
                f"of them anew ({self.wrong})")

    def command(self, *words):
        """What a command that lists names prints in a process of its own: the first word of
        each line, and the complaint. It fails, because its list is short of some names. What one
        of them is missing on this computer can stand below the list, behind an empty line."""
        modules._read.cache_clear()
        self.packages.restart()
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(cli.main(list(words)), 1)
        if "--json" in words:
            return [line["name"] for line in json.loads(out.getvalue())], err.getvalue()
        listed = out.getvalue().split("\n\n")[0].splitlines()
        return [line.split()[0] for line in listed], err.getvalue()

    def test_the_capture_modules(self):
        self.assertEqual([(entry.name, entry.source, entry.unused)
                          for entry in modules.registered()], [("whole", "jobos-whole 1.0", None)])
        said = self.sentence("capture module")
        self.assertEqual(modules.unread(), said)
        for more in ((), ("--json",)):
            self.assertEqual(self.command("client", "modules", *more),
                             (["auto", "none", "whole"], f"jobos: {said}.\n"))

    def test_a_recorder_uses_the_module_of_the_package_that_is_whole(self):
        self.assertIsNone(modules.refused({"capture": "whole"}))
        self.assertEqual(modules.refused({"capture": "pattern"}),
                         f"The setting `capture` is 'pattern'. {self.sentence('capture module')}")

    def test_the_engines(self):
        said = f"{self.sentence('engine')}."
        with self.assertLogs("jobos.server", "WARNING") as logged:
            self.assertEqual([(entry.name, entry.source) for entry in engines.registered()],
                             [("faster-whisper", "built in"), ("command", "built in"),
                              ("whole", "jobos-whole 1.0")])
            self.assertEqual(engines.unread(), said)
            engine, missing = engines.choose({"transcribe": {"engine": "whole"}})
        self.assertEqual([record.getMessage() for record in logged.records], [said])
        self.assertEqual((engine.name, missing), ("whole", None))
        for more in ((), ("--json",)):
            self.assertEqual(self.command("server", "engines", *more),
                             (["faster-whisper", "command", "whole"], f"jobos: {said}\n"))

    def test_the_passes(self):
        said = f"{self.sentence('pass')}."
        entries, unread = passes.registered()
        self.assertEqual([(entry.name, entry.source, entry.unused) for entry in entries],
                         [("whole", "jobos-whole 1.0", None)])
        self.assertEqual(unread, said)
        for more in ((), ("--json",)):
            self.assertEqual(self.command("server", "passes", *more),
                             (["whole"], f"jobos: {said}\n"))

    def test_a_name_of_the_settings_that_none_of_the_others_registers_is_not_listed(self):
        """Whether anything registers it cannot be told."""
        listed, unread = passes.listed({"passes": {"minutes": {}, "whole": {}}})
        self.assertEqual([(line["name"], line["chosen"]) for line in listed], [("whole", True)])
        self.assertEqual(unread, f"{self.sentence('pass')}.")

    def test_where_the_others_register_nothing_it_is_not_said_that_no_package_does(self):
        damage(self.root / "jobos_whole-1.0.dist-info", b"")
        self.assertEqual(self.command("server", "passes"),
                         ([], f"jobos: {self.sentence('pass')}.\n"))

    def test_a_server_runs_the_pass_of_the_package_that_is_whole(self):
        """Of a name that no package registers it says nothing beside: it may be one of those
        that could not be read."""
        dirs = paths.prepare(paths.dirs())
        stop = threading.Event()
        with self.assertLogs("jobos.server", "WARNING") as logged:
            threads = passes.start({"passes": {"minutes": {}, "whole": {}}}, None,
                                   Archive(dirs.data), "ffmpeg", "http://127.0.0.1:9", "", stop)
        self.addCleanup(passes.join, threads, 30)
        self.addCleanup(stop.set)
        self.assertEqual([record.getMessage() for record in logged.records],
                         [f"{self.sentence('pass')}."])
        self.assertEqual([thread.entry.name for thread in threads], ["whole"])


if __name__ == "__main__":
    unittest.main()
