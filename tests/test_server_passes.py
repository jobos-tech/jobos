"""Passes that Python packages add to the server: which are registered, which of them the
settings name, and the listing.

Nothing is installed here. `Packages` is the one of the engines' tests: it writes the metadata
and the modules of stand-in packages into a temporary directory and puts that on the path.
"""

import contextlib
import io
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from jobos import cli, entrypoints, files, paths
from jobos.server import passes, run
from tests import test_server_engine_packages as engine_packages

PASS = '''"""A stand-in for the module of a package that registers passes.

Each time it is imported it adds its name to the file `imported` beside itself.
"""
from pathlib import Path

here = Path(__file__).parent


def note(name, line):
    with open(here / name, "a", encoding="utf-8") as notes:
        notes.write(line + "\\n")


note("imported", __name__)


class Pass:
    def __init__(self, context):
        self.context = context

    def run(self, stop):
        stop.wait()
'''

PACKAGE = "jobos-pass-stand-in"

TWICE = ("The name same is registered more than once, by jobos-pass-a 1.0 and jobos-pass-b "
         "2.0, so it is used from none of them. Uninstall all but one.")

AGAIN = ("A pass of a package that was installed since the server started is found when the "
         "server is started again.")

DAMAGED = TypeError("Pair.__new__() missing 1 required positional argument: 'value'")
"""It stands in for an error that ends the reading of the whole group, as when Python's search
for the installed packages fails. One damaged package does not (`entrypoints.Unread`)."""

UNREAD = ("The passes that installed packages register could not be read, so none is known: "
          "TypeError: Pair.__new__() missing 1 required positional argument: 'value'.")


class Packages(engine_packages.Packages):
    """Stand-ins for installed packages that register passes."""

    def add(self, package=PACKAGE, version="1.0", entries=None, modules=None, metadata=None,
            points=None):
        """Install a stand-in package. Without `entries` it registers the one pass
        `stand-in`, and without `modules` it brings the stand-in module."""
        if entries is None:
            entries = {"stand-in": "stand_in_pass:Pass"}
        if points is None:
            points = f"[{passes.GROUP}]\n" + "".join(
                f"{name} = {value}\n" for name, value in entries.items())
        super().add(package, version, metadata=metadata, points=points,
                    modules={"stand_in_pass": PASS} if modules is None else modules)

    def add_two(self):
        """Two packages that both register the name `same`, and one of them another."""
        self.add("jobos-pass-b", "2.0", modules={"stand_in_b": PASS},
                 entries={"same": "stand_in_b:Pass", "only-b": "stand_in_b:Pass"})
        self.add("jobos-pass-a", modules={"stand_in_a": PASS},
                 entries={"same": "stand_in_a:Pass"})


class Case(unittest.TestCase):
    """Stand-in packages, and a server's directories in a temporary place."""

    def setUp(self):
        self.packages = Packages(self)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "home"
        patch = mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.home)})
        patch.start()
        self.addCleanup(patch.stop)

    def configure(self, settings):
        """Write the settings file, `settings` as they are to stand in it."""
        self.dirs = paths.prepare(paths.dirs())
        files.write_json(self.dirs.config / "server.json", settings)

    def registry(self):
        entries, unread = passes.registered()
        self.assertIsNone(unread)
        return [(entry.name, entry.source, entry.unused) for entry in entries]


class Registry(Case):
    """What is registered in the group `jobos.passes`."""

    def test_without_a_package_nothing_is_registered(self):
        self.assertEqual(passes.registered(), ([], None))

    def test_a_package_registers_passes_under_the_names_of_its_entries(self):
        self.packages.add("jobos-pass-b", "2.0", modules={"stand_in_b": PASS},
                          entries={"zebra": "stand_in_b:Pass", "apple": "stand_in_b:Pass"})
        self.packages.add("jobos-pass-a", modules={"stand_in_a": PASS},
                          entries={"mango": "stand_in_a:Pass"})
        self.assertEqual(self.registry(), [("apple", "jobos-pass-b 2.0", None),
                                           ("mango", "jobos-pass-a 1.0", None),
                                           ("zebra", "jobos-pass-b 2.0", None)])
        self.assertEqual(self.packages.notes("imported"), [], "the metadata alone is read")
        entries, _ = passes.registered()
        self.assertEqual([entry.point.load().__module__ for entry in entries],
                         ["stand_in_b", "stand_in_a", "stand_in_b"])

    def test_an_engine_is_no_pass_and_a_pass_is_no_engine(self):
        self.packages.add(entries={"command": "stand_in_pass:Pass", "off": "stand_in_pass:Pass"})
        self.packages.add("jobos-engine-b", points="[jobos.engines]\nheard = stand_in_pass:Pass\n",
                          modules={})
        # The words that the setting of the engines keeps for itself mean nothing here.
        self.assertEqual(self.registry(), [("command", f"{PACKAGE} 1.0", None),
                                           ("off", f"{PACKAGE} 1.0", None)])
        self.assertEqual([entry.name for entry in engine_packages.engines.registered()],
                         ["faster-whisper", "command", "heard"])

    def test_a_name_that_two_packages_register_is_used_from_neither(self):
        self.packages.add_two()
        self.assertEqual(self.registry(), [
            ("only-b", "jobos-pass-b 2.0", None),
            ("same", "jobos-pass-a 1.0, jobos-pass-b 2.0", TWICE)])
        self.assertEqual([entry.point is None for entry in passes.registered()[0]], [False, True])

    def test_the_packages_of_one_name_are_said_in_their_order_however_they_are_found(self):
        found = [types.SimpleNamespace(value="a:B", dist=types.SimpleNamespace(
            name=f"jobos-pass-{letter}", version="1.0")) for letter in "cab"]
        with mock.patch.object(entrypoints, "points", return_value={"same": found}):
            [(_, source, unused)] = self.registry()
        self.assertEqual(source, "jobos-pass-a 1.0, jobos-pass-b 1.0, jobos-pass-c 1.0")
        self.assertIn(" by jobos-pass-a 1.0, jobos-pass-b 1.0 and jobos-pass-c 1.0, ", unused)

    def test_a_name_that_a_job_could_not_have_is_not_used(self):
        """A pass keeps its files in a directory of its name, as a job's recordings are kept
        in one of the job's short name, so the rule for the two is one."""
        names = ("..", "Minutes", "a/b", "a\\b", "con", "screen_text", "-x", "a" * 64)
        self.packages.add(entries=dict.fromkeys((*names, "a" * 63, "7-days"),
                                                "stand_in_pass:Pass"))
        entries, unread = passes.registered()
        self.assertIsNone(unread)
        used = {entry.name: entry.unused is None for entry in entries}
        self.assertEqual(used, dict.fromkeys(names, False) | {"a" * 63: True, "7-days": True})
        [entry] = [entry for entry in entries if entry.name == "Minutes"]
        self.assertEqual((entry.point, entry.unused), (None, (
            "The name Minutes is not used: a pass keeps its files in a directory of its name, "
            "and such a name is lower-case letters, digits and hyphens, at most 63, does not "
            "start with a hyphen and is none that Windows keeps for a device.")))

    def test_one_package_that_says_an_entry_twice_registers_it_once(self):
        self.packages.add(points=f"[{passes.GROUP}]\n" + "stand-in = stand_in_pass:Pass\n" * 2)
        self.assertEqual(self.registry(), [("stand-in", f"{PACKAGE} 1.0", None)])

    def test_metadata_that_cannot_be_read_leaves_none_and_a_sentence(self):
        self.packages.add()
        with mock.patch.object(entrypoints, "points", side_effect=DAMAGED):
            self.assertEqual(passes.registered(), ([], UNREAD))


class Setting(Case):
    """`passes` in `server.json`: an object, with the options of each pass that is to run."""

    def refused(self, settings):
        """What `checked_settings` says of the file, without the words that every such
        sentence begins and ends with."""
        self.configure(settings)
        with self.assertRaises(ValueError) as caught:
            run.checked_settings(self.dirs)
        said, front = str(caught.exception), f"the settings file {self.dirs.config / 'server.json'}"
        end = "; correct the file or remove the setting"
        self.assertTrue(said.startswith(front + " holds ") and said.endswith(end), said)
        return said[len(front) + 1:-len(end)]

    def test_what_is_no_object_is_refused_with_the_name_of_the_setting(self):
        for wrote, held in (([], "[]"), ("minutes", '"minutes"'), (True, "true"), (None, "null"),
                            (["minutes"], '["minutes"]')):
            with self.subTest(wrote=wrote):
                self.assertEqual(self.refused({"passes": wrote}), (
                    f"holds {held} as the setting passes, which is written as an object between "
                    '{ and }, such as {"minutes": {"every": 60}}'))
                self.assertEqual(run.settings(self.dirs), {})

    def test_an_entry_that_is_no_object_is_refused_with_its_name(self):
        """And with nothing of the entries beside it: what they hold is theirs."""
        for wrote, held in ((60, "60"), (True, "true"), (None, "null"), ("on", '"on"'),
                            ([], "[]")):
            with self.subTest(wrote=wrote):
                others = {"stand-in": {"key": "a secret of the pass"}}
                self.assertEqual(self.refused({"passes": others | {"minutes": wrote}}), (
                    f"holds {held} as the setting passes.minutes, which is written as an object "
                    'between { and }, such as {"every": 60}'))
                self.assertEqual(run.settings(self.dirs), {"passes": others},
                                 "a command goes on without this entry alone")

    def test_of_several_wrong_entries_the_first_of_the_file_is_named_and_all_are_left_out(self):
        self.configure({})
        (self.dirs.config / "server.json").write_text(
            '{"passes": {"zebra": 1, "apple": 2, "mango": {}}}', encoding="utf-8")
        with self.assertRaises(ValueError) as caught:
            run.checked_settings(self.dirs)
        self.assertIn(" holds 1 as the setting passes.zebra, ", str(caught.exception))
        self.assertEqual(run.settings(self.dirs), {"passes": {"mango": {}}})

    def test_what_the_options_of_a_pass_hold_is_not_looked_into(self):
        for wrote in ({}, {"minutes": {}},
                      {"minutes": {"listen": 8760, "every": "often", "*": [1, None, {"a": []}]},
                       "a name with spaces": {"passes": 5}}):
            with self.subTest(wrote=wrote):
                self.configure({"passes": wrote})
                self.assertEqual(run.checked_settings(self.dirs), {"passes": wrote})
                self.assertEqual(run.settings(self.dirs), {"passes": wrote})
                self.assertEqual(passes.options(run.settings(self.dirs)), wrote)
        self.assertEqual(passes.options({}), {})


class Listing(Case):
    """`jobos server passes`."""

    def listing(self, *more, fails=""):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["server", "passes", *more])
        self.assertEqual((code, err.getvalue()), (1 if fails else 0, fails))
        self.assertEqual(self.packages.notes("imported"), [], "the listing imports no pass")
        return out.getvalue()

    def lines(self, *more):
        return self.listing(*more).splitlines()

    def test_every_registered_pass_is_a_line_with_its_package_and_whether_it_is_chosen(self):
        self.packages.add(entries={"stand-in": "stand_in_pass:Pass", "bare": "stand_in_pass:Pass"})
        self.packages.add("jobos-pass-other", "12.0", entries={"other": "stand_in_pass:Pass"},
                          modules={})
        self.configure({"passes": {"other": {}, "stand-in": {"every": 5}}})
        self.assertEqual(self.lines(), [f"bare       {PACKAGE} 1.0",
                                        "other      jobos-pass-other 12.0     chosen",
                                        f"stand-in   {PACKAGE} 1.0   chosen"])
        self.assertEqual(json.loads(self.listing("--json")), [
            {"name": "bare", "source": f"{PACKAGE} 1.0", "chosen": False, "used": True,
             "says": None},
            {"name": "other", "source": "jobos-pass-other 12.0", "chosen": True, "used": True,
             "says": None},
            {"name": "stand-in", "source": f"{PACKAGE} 1.0", "chosen": True, "used": True,
             "says": None}])

    def test_a_name_of_the_settings_that_nothing_registers_is_said_under_them(self):
        self.packages.add(entries={"stand-in": "stand_in_pass:Pass", "bare": "stand_in_pass:Pass"})
        self.configure({"passes": {"minutes": {}, "bare": {}, "hours": {}}})
        said = [f"The setting `passes` names {name!r}, and no pass is registered under that "
                f"name: there are bare and stand-in. {AGAIN}" for name in ("hours", "minutes")]
        self.assertEqual(self.lines(), [f"bare       {PACKAGE} 1.0   chosen",
                                        f"stand-in   {PACKAGE} 1.0", *said])
        self.assertEqual(json.loads(self.listing("--json"))[2:], [
            {"name": name, "source": None, "chosen": True, "used": False, "says": sentence}
            for name, sentence in zip(("hours", "minutes"), said)])

    def test_the_sentence_counts_what_is_registered(self):
        """And it does not offer a name that is used from no package."""
        self.packages.add_two()
        self.configure({"passes": {"minutes": {}}})
        self.assertEqual(self.lines()[-1], (
            "The setting `passes` names 'minutes', and no pass is registered under that name: "
            f"there is only-b. {AGAIN}"))

    def test_without_a_registered_pass_the_listing_says_so(self):
        self.assertEqual(self.lines(), ["No installed package registers a pass."])
        self.assertEqual(self.listing("--json"), "[]\n")
        self.assertFalse(self.home.exists(), "the listing leaves nothing behind")
        self.configure({"passes": {"minutes": {}}})
        self.assertEqual(self.lines(), [
            "No installed package registers a pass.",
            "The setting `passes` names 'minutes', and no pass is registered under that name or "
            f"any other. {AGAIN}"])

    def test_a_name_that_is_not_used_has_its_reason_on_its_line(self):
        self.packages.add_two()
        both = "jobos-pass-a 1.0, jobos-pass-b 2.0"
        self.assertEqual(self.lines(), ["only-b   jobos-pass-b 2.0",
                                        f"same     {both}            {TWICE}"])
        self.configure({"passes": {"same": {}}})
        self.assertEqual(self.lines(), ["only-b   jobos-pass-b 2.0",
                                        f"same     {both}   chosen   {TWICE}"])
        self.assertEqual(json.loads(self.listing("--json"))[1:], [{
            "name": "same", "source": both, "chosen": True, "used": False, "says": TWICE}])

    def test_the_records_are_not_read(self):
        self.packages.add()
        self.configure({"passes": {"stand-in": {}}})
        run.store_path(self.dirs).write_bytes(b"no records at all")
        self.assertEqual(self.lines(), [f"stand-in   {PACKAGE} 1.0   chosen"])

    def test_beside_a_setting_that_the_server_refuses_it_goes_on_and_says_so(self):
        self.packages.add()
        self.configure({"passes": {"stand-in": 5, "minutes": {}}})
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(cli.main(["server", "passes"]), 0)
        self.assertEqual(out.getvalue().splitlines()[0], f"stand-in   {PACKAGE} 1.0")
        self.assertRegex(err.getvalue(), r"\Ajobos: the settings file .* holds 5 as the setting "
                                         r"passes\.stand-in, .* went on without it\.\n\Z")

    def test_where_the_passes_of_packages_cannot_be_read_the_listing_says_so_and_fails(self):
        self.packages.add()
        self.configure({"passes": {"stand-in": {}}})
        with mock.patch.object(entrypoints, "points", side_effect=DAMAGED):
            # Whether the name of the settings is registered cannot be told, so nothing is
            # said of it.
            self.assertEqual(self.listing(fails=f"jobos: {UNREAD}\n"), "")
            self.assertEqual(self.listing("--json", fails=f"jobos: {UNREAD}\n"), "[]\n")

    def test_the_command_is_listed_with_the_servers_others(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            cli.main(["server", "--help"])
        self.assertRegex(out.getvalue(), r"\n\s+passes\s+list the passes")


class Reading(unittest.TestCase):
    """`jobos.entrypoints`, which the engines and the passes both read their group with."""

    def test_the_entry_points_of_the_group_come_by_their_names(self):
        packages = Packages(self)
        packages.add(entries={"stand-in": "stand_in_pass:Pass", "bare": "stand_in_pass:Pass"})
        packages.add("jobos-pass-other", entries={"bare": "stand_in_pass:Other"}, modules={})
        found = entrypoints.points(passes.GROUP)
        self.assertEqual({name: sorted(point.value for point in points)
                          for name, points in found.items()},
                         {"stand-in": ["stand_in_pass:Pass"],
                          "bare": ["stand_in_pass:Other", "stand_in_pass:Pass"]})
        self.assertEqual(entrypoints.points("jobos.no-such-group"), {})
        self.assertNotIn("stand_in_pass", sys.modules)

    def test_the_engines_read_theirs_with_it(self):
        with mock.patch.object(entrypoints, "points", return_value={
                "heard": [types.SimpleNamespace(value="a:B", dist=None)]}) as read:
            self.assertEqual(list(engine_packages.engines._points()), ["heard"])
        read.assert_called_once_with(engine_packages.engines.GROUP)


if __name__ == "__main__":
    unittest.main()
