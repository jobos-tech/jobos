"""What the JobOS that runs knows of itself (`jobos.about`): what its package was installed
from, as the metadata of the package says it, its version with the commit of an install
from a Git repository or from a packed archive, and where uv has installed it.

Nothing is read of the packages that this computer has, and the stand-ins do not read the
file in which this tree carries its commit either: that file holds a placeholder in a clone
and a commit in a tree that was unpacked from an archive. `installed` and `not_installed`
put a stand-in in the place of both, for these tests and for those of what is made of them
elsewhere. What the file of this tree holds has tests of its own, the last here.
"""

import contextlib
import io
import json
import os
import sys
import tempfile
import tomllib
import unittest
from importlib import metadata
from pathlib import Path
from unittest import mock

import jobos
from jobos import about, cli

ROOT = Path(__file__).resolve().parent.parent

COMMIT = "0123456789abcdef0123456789abcdef01234567"

GIT = {"url": "https://example.com/user/jobos.git",
       "vcs_info": {"vcs": "git", "commit_id": COMMIT}}
"""What the metadata holds after an install from a Git repository."""

ARCHIVE = {"url": "https://example.com/user/jobos/archive/refs/heads/main.tar.gz",
           "archive_info": {}}
"""What the metadata holds after an install from a packed archive: an address, and no
commit."""

PACKED = "89abcdef0123456789abcdef0123456789abcdef"
"""The commit that a packed archive carries in its file. It is another than `COMMIT`."""

PLACEHOLDER = "$Format:%H$\n"
"""What that file holds in the repository and in a clone of it, where Git has filled
nothing in."""


@contextlib.contextmanager
def packed(text):
    """Stand in for the file in which a packed archive carries its commit, for the length
    of a `with`. `text` is what the file holds, as text or as bytes, and None stands for a
    JobOS without the file."""
    with tempfile.TemporaryDirectory() as directory:
        file = Path(directory) / "commit.txt"
        if text is not None:
            file.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
        with mock.patch.object(about, "COMMIT_FILE", file):
            yield


@contextlib.contextmanager
def installed(said, file=PLACEHOLDER):
    """Stand in for the JobOS that is installed for this Python, for the length of a `with`.

    `said` is what its metadata says of where it was installed from: the object that the
    file `direct_url.json` holds, the text of that file as it is, or None for a JobOS
    without the file. `file` is what its file for the commit of an archive holds
    (`packed`): the placeholder, unless a test says otherwise. Nothing is read of the
    packages that this computer has, nor of the file of this tree.
    """
    class Distribution:
        def read_text(self, filename):
            if filename != "direct_url.json":
                return None
            return json.dumps(said) if isinstance(said, dict) else said

    def distribution(name):
        if name != "jobos":
            raise metadata.PackageNotFoundError(name)
        return Distribution()

    with mock.patch.object(metadata, "distribution", distribution), packed(file):
        yield


@contextlib.contextmanager
def not_installed(file=PLACEHOLDER):
    """As where JobOS runs from a directory of its source and no package of it is
    installed, for the length of a `with`. `file` is as for `installed`."""
    def distribution(name):
        raise metadata.PackageNotFoundError(name)

    with mock.patch.object(metadata, "distribution", distribution), packed(file):
        yield


@contextlib.contextmanager
def unreadable(file=PLACEHOLDER):
    """As where the metadata of the installed JobOS cannot be read, for the length of a
    `with`: the file is there, and reading it fails. `file` is as for `installed`."""
    class Distribution:
        def read_text(self, filename):
            raise PermissionError(13, "Permission denied", filename)

    with mock.patch.object(metadata, "distribution", lambda name: Distribution()), \
            packed(file):
        yield


NO_OBJECT = (None, "", "this is not JSON", '{"url": "https://example.com/user/jobos"',
             "[]", "null", "7", '"https://example.com/user/jobos.git"')
"""What a file `direct_url.json` can hold that is no JSON object, and no file at all."""


class Origin(unittest.TestCase):
    def test_it_is_the_object_that_the_metadata_holds(self):
        for said in (GIT, {"url": "file:///opt/jobos", "dir_info": {}}, {}):
            with installed(said):
                self.assertEqual(about.origin(), said)

    def test_it_is_empty_where_the_metadata_holds_no_object(self):
        for said in NO_OBJECT:
            with installed(said):
                self.assertEqual(about.origin(), {}, said)

    def test_it_is_empty_where_no_package_is_installed_and_where_reading_fails(self):
        with not_installed():
            self.assertEqual(about.origin(), {})
        with unreadable():
            self.assertEqual(about.origin(), {})


class Version(unittest.TestCase):
    def test_an_install_from_a_git_repository_names_the_first_seven_of_its_commit(self):
        with installed(GIT):
            self.assertEqual(about.version(), f"{jobos.__version__} (0123456)")
        # A longer identifier, as a repository with another hash has it.
        longer = dict(GIT, vcs_info={"vcs": "git", "commit_id": "fedcba9876543210" * 4})
        with installed(longer):
            self.assertEqual(about.version(), f"{jobos.__version__} (fedcba9)")

    def test_without_a_commit_it_is_the_version_of_the_package(self):
        for said in ({"url": "file:///opt/jobos", "dir_info": {}},
                     {"url": "file:///opt/jobos", "dir_info": {"editable": True}},
                     {"url": "https://example.com/user/jobos-0.0.1.tar.gz", "archive_info": {}},
                     {}, {"url": "https://example.com/user/jobos.git"}):
            with installed(said):
                self.assertEqual(about.version(), jobos.__version__, said)
        with not_installed():
            self.assertEqual(about.version(), jobos.__version__)

    def test_with_metadata_that_cannot_be_read_it_is_the_version_of_the_package(self):
        for said in NO_OBJECT:
            with installed(said):
                self.assertEqual(about.version(), jobos.__version__, said)
        with unreadable():
            self.assertEqual(about.version(), jobos.__version__)

    def test_what_is_no_commit_is_not_shown_as_one(self):
        for commit in (None, 7, 1234567, "", "012345", "0123456 ", " 0123456", "0123456\n",
                       "master", "v0.0.1-rc", "0123456789abcdefg", "0123456; echo", ["0123456"],
                       {"id": COMMIT}, True):
            said = dict(GIT, vcs_info={"vcs": "git", "commit_id": commit})
            with installed(said):
                self.assertEqual(about.version(), jobos.__version__, repr(commit))
        for part in ("git", ["commit_id", COMMIT], None, 7):
            with installed(dict(GIT, vcs_info=part)):
                self.assertEqual(about.version(), jobos.__version__, repr(part))

    def test_seven_characters_are_enough(self):
        with installed(dict(GIT, vcs_info={"vcs": "git", "commit_id": "abcdef0"})):
            self.assertEqual(about.version(), f"{jobos.__version__} (abcdef0)")


class Packed(unittest.TestCase):
    """The commit of an install from a packed archive. The metadata of such an install
    holds an address and no commit, and the archive carries the commit in a file that Git
    filled in when it packed the tree."""

    def test_an_install_from_an_archive_names_the_first_seven_of_its_commit(self):
        # With the line end that Git leaves after it, with that of another system, and
        # with none.
        for end in ("\n", "\r\n", ""):
            with installed(ARCHIVE, file=PACKED + end):
                self.assertEqual(about.version(), f"{jobos.__version__} (89abcde)", repr(end))

    def test_the_file_counts_wherever_the_metadata_holds_no_commit(self):
        # A JobOS that runs from an unpacked archive, an install from such a directory,
        # and metadata that cannot be read or says nothing.
        for stand_in in (not_installed(file=PACKED + "\n"), unreadable(file=PACKED + "\n"),
                         installed(None, file=PACKED + "\n"),
                         installed({"url": "file:///opt/jobos", "dir_info": {}},
                                   file=PACKED + "\n")):
            with stand_in:
                self.assertEqual(about.version(), f"{jobos.__version__} (89abcde)")

    def test_the_commit_of_the_metadata_is_shown_where_both_hold_one(self):
        with installed(GIT, file=PACKED + "\n"):
            self.assertEqual(about.version(), f"{jobos.__version__} (0123456)")

    def test_what_the_metadata_gives_that_is_no_commit_leaves_the_one_of_the_file(self):
        for commit in ("master", "012345", None, 7):
            said = dict(GIT, vcs_info={"vcs": "git", "commit_id": commit})
            with installed(said, file=PACKED + "\n"):
                self.assertEqual(about.version(), f"{jobos.__version__} (89abcde)",
                                 repr(commit))

    def test_the_placeholder_of_a_clone_is_no_commit(self):
        for text in (PLACEHOLDER, "$Format:%H$", "$Format:%h$\n"):
            with installed(ARCHIVE, file=text):
                self.assertEqual(about.version(), jobos.__version__, repr(text))

    def test_a_file_that_is_missing_or_cannot_be_read_is_no_commit(self):
        with installed(ARCHIVE, file=None):
            self.assertEqual(about.version(), jobos.__version__)
        # A directory in the file's place, which no system reads as a file.
        with tempfile.TemporaryDirectory() as directory, installed(ARCHIVE), \
                mock.patch.object(about, "COMMIT_FILE", Path(directory)):
            self.assertEqual(about.version(), jobos.__version__)
        # Bytes that are no text.
        with installed(ARCHIVE, file=b"\xff\xfe" * 20 + b"\n"):
            self.assertEqual(about.version(), jobos.__version__)

    def test_anything_but_one_full_commit_in_the_file_is_no_commit(self):
        other = (
            "", "\n",
            # Shorter and longer than a full identifier, among them the short form.
            PACKED[:39] + "\n", PACKED[:7] + "\n", PACKED + "0\n", PACKED + PACKED + "\n",
            # Other characters than Git writes.
            PACKED.upper() + "\n", "g" + PACKED[1:] + "\n", "\uff10" * 40 + "\n",
            PACKED[:20] + " " + PACKED[21:] + "\n",
            # More than the identifier: words, spaces, an empty line, a second line.
            f"commit {PACKED}\n", " " + PACKED + "\n", PACKED + " \n", "\n" + PACKED + "\n",
            PACKED + "\n\n", PACKED + "\n" + COMMIT + "\n", PACKED + "\x00\n")
        for text in other:
            with installed(ARCHIVE, file=text):
                self.assertEqual(about.version(), jobos.__version__, repr(text))


def receipt(requirements='{ name = "jobos" }',
            entrypoints='{ name = "jobos", install-path = "/opt/bin/jobos", from = "jobos" }'):
    """The text of uv's receipt of a tool, with these tables in its two lists."""
    return f"[tool]\nrequirements = [{requirements}]\nentrypoints = [{entrypoints}]\n"


class Place(unittest.TestCase):
    """Where uv has installed JobOS. A temporary directory stands for the tool's own, with a
    receipt in the form that uv 0.12 writes. uv itself is not run."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.data = self.tmp / "data"
        self.home = self.tmp / "home"
        self.elsewhere = self.tmp / "tools"

    def install(self, tools, content=receipt()):
        """Have uv keep its tools in the directory `tools`, and JobOS there with this receipt;
        None for none."""
        tool = tools / "jobos"
        tool.mkdir(parents=True, exist_ok=True)
        (tool / "uv-receipt.toml").unlink(missing_ok=True)
        if content is not None:
            content = content if isinstance(content, bytes) else content.encode("utf-8")
            (tool / "uv-receipt.toml").write_bytes(content)
        patch = mock.patch.object(sys, "prefix", str(tool))
        patch.start()
        self.addCleanup(patch.stop)

    @contextlib.contextmanager
    def on(self, system, **env):
        """Stand in for this system, for the length of a `with`: of the variables that say where
        something is kept, its environment has these and no other."""
        home = {"HOME": str(self.home), "USERPROFILE": str(self.home)}
        with mock.patch.object(sys, "platform", system), mock.patch.dict(os.environ, home | env):
            for name in {"XDG_DATA_HOME", "APPDATA", "UV_TOOL_DIR", "UV_TOOL_BIN_DIR"} - env.keys():
                os.environ.pop(name, None)
            yield

    def assertNamed(self, tools):
        """That the variables are named, with `tools` as the directory of uv's tools."""
        self.assertEqual(about.named_places(),
                         {"UV_TOOL_DIR": str(tools), "UV_TOOL_BIN_DIR": "/opt/bin"})

    def test_they_are_the_directories_of_the_tools_and_of_the_command(self):
        self.install(self.elsewhere)
        for system in ("linux", "darwin"):
            with self.subTest(system=system), self.on(system):
                self.assertEqual(about.tool_places(), {"UV_TOOL_DIR": str(self.elsewhere),
                                                       "UV_TOOL_BIN_DIR": "/opt/bin"})

    def test_on_windows_the_path_of_the_command_is_one_of_windows(self):
        """uv writes it with slashes into the receipt on every system."""
        self.install(self.elsewhere, receipt(
            entrypoints='{ name = "jobos", install-path = "C:/my tools/bin/jobos.exe" }'))
        with self.on("win32"):
            self.assertEqual(about.tool_places(), {"UV_TOOL_DIR": str(self.elsewhere),
                                                   "UV_TOOL_BIN_DIR": "C:\\my tools\\bin"})

    def test_without_a_receipt_that_names_jobos_there_are_none(self):
        """As where JobOS runs from a directory of its source."""
        for content in (None, "", "requirements = [", b"\xff\xfe", 'tool = "jobos"\n', "[tool]\n",
                        "[tool]\nrequirements = 5\n", receipt(requirements=""),
                        receipt(requirements='{ name = "another" }')):
            with self.subTest(content=content), self.on("linux"):
                self.install(self.elsewhere, content)
                self.assertEqual((about.tool_places(), about.named_places()), ({}, {}))

    def test_a_directory_in_the_place_of_the_receipt_is_as_none(self):
        self.install(self.elsewhere, None)
        (self.elsewhere / "jobos" / "uv-receipt.toml").mkdir()
        with self.on("linux"):
            self.assertEqual((about.tool_places(), about.named_places()), ({}, {}))

    def test_what_else_the_receipt_lists_changes_nothing(self):
        """Also where it has a form that is not known here."""
        others = '"another", 5, { }, { name = 5 }, '
        self.install(self.elsewhere, receipt(
            others + '{ name = "another" }, { name = "jobos" }',
            others + '{ name = "another", install-path = "/usr/bin/another" }, '
                     '{ name = "jobos", install-path = "/opt/bin/jobos" }'))
        with self.on("linux"):
            self.assertNamed(self.elsewhere)

    def test_without_the_whole_path_of_the_command_its_directory_is_left_out(self):
        alone = '[tool]\nrequirements = [{ name = "jobos" }]\n'
        for system, content in (
                ("linux", alone), ("linux", alone + "entrypoints = 5\n"),
                ("linux", receipt(entrypoints="")),
                ("linux", receipt(entrypoints='{ name = "jobos" }')),
                ("linux", receipt(entrypoints='{ name = "jobos", install-path = 5 }')),
                ("linux", receipt(entrypoints='{ name = "jobos", install-path = "bin/jobos" }')),
                ("linux", receipt(entrypoints='{ name = "other", install-path = "/a/other" }')),
                ("win32", receipt())):
            with self.subTest(system=system, content=content), self.on(system):
                self.install(self.elsewhere, content)
                self.assertEqual(about.tool_places(), {"UV_TOOL_DIR": str(self.elsewhere)})

    def test_in_uvs_own_directory_none_is_named(self):
        share = self.home / ".local" / "share"
        for system, env, data in (
                ("linux", {"XDG_DATA_HOME": str(self.data)}, self.data),
                ("darwin", {"XDG_DATA_HOME": str(self.data)}, self.data),
                ("linux", {}, share), ("darwin", {}, share),
                ("linux", {"XDG_DATA_HOME": ""}, share),
                ("linux", {"XDG_DATA_HOME": "relative"}, share),
                ("win32", {"APPDATA": str(self.data)}, self.data)):
            with self.subTest(system=system, env=env), self.on(system, **env):
                self.install(data / "uv" / "tools")
                self.assertEqual(about.tool_places()["UV_TOOL_DIR"], str(data / "uv" / "tools"))
                self.assertEqual(about.named_places(), {})

    def test_the_directory_tells_a_jobos_of_uvs_without_a_receipt(self):
        """An install that uv could not finish can leave it there without one."""
        usual, other = self.data / "uv" / "tools", self.home / "others"
        for tools in (usual, other):
            self.install(tools, None)
        data = {"XDG_DATA_HOME": str(self.data), "APPDATA": str(self.data)}
        for system in ("linux", "darwin", "win32"):
            for told, place in (({}, usual), ({"UV_TOOL_DIR": ""}, usual),
                                ({"UV_TOOL_DIR": str(other)}, other)):
                with self.subTest(system=system, told=told), self.on(system, **data, **told):
                    self.assertEqual(
                        [about.in_uvs_place(tools / "jobos") for tools in (usual, other)],
                        [place == usual, place == other])
        with self.on("linux", UV_TOOL_DIR=str(self.home / "nowhere")):
            self.assertFalse(about.in_uvs_place(usual / "jobos"))
        # Another tool of uv's can have JobOS in its environment.
        (usual / "another").mkdir()
        with self.on("linux", **data):
            self.assertFalse(about.in_uvs_place(usual / "another"))

    def test_in_every_other_directory_they_are_named(self):
        """Also in one that would be uv's own with another environment or on another system."""
        share, data = self.home / ".local" / "share" / "uv" / "tools", self.data / "uv" / "tools"
        share.mkdir(parents=True)
        for env, tools in (({}, self.elsewhere), ({}, data), ({"APPDATA": str(self.data)}, data),
                           ({"XDG_DATA_HOME": str(self.data)}, share),
                           ({"XDG_DATA_HOME": str(self.data)}, self.data / "uv")):
            with self.subTest(env=env, tools=tools), self.on("linux", **env):
                self.install(tools)
                self.assertNamed(tools)
        for env, tools in (({"APPDATA": str(self.data)}, share),
                           ({"APPDATA": str(self.home), "XDG_DATA_HOME": str(self.data)}, data)):
            with self.subTest(env=env, tools=tools), self.on("win32", **env):
                self.install(tools)
                self.assertEqual(about.named_places(), {"UV_TOOL_DIR": str(tools)})

    def test_what_this_process_was_started_with_does_not_shorten_them(self):
        """The terminal that a line is typed in can lack the variable that this process has."""
        self.install(self.elsewhere)
        with self.on("linux", UV_TOOL_DIR=str(self.elsewhere), UV_TOOL_BIN_DIR="/opt/bin"):
            self.assertNamed(self.elsewhere)

    def test_in_uvs_own_directory_they_are_named_to_a_terminal_that_names_another(self):
        """Typed there, a line without them reaches the JobOS in that other directory."""
        other = self.tmp / "other tools"
        other.mkdir()
        for system, env in (("linux", {}), ("darwin", {}), ("win32", {"APPDATA": str(self.data)})):
            data = self.data if env else self.home / ".local" / "share"
            tools = data / "uv" / "tools"
            self.install(tools, receipt().replace("/opt/bin", "C:/opt/bin") if env else receipt())
            for named, there in ((str(other), True), (str(self.tmp / "not there yet"), True),
                                 (str(tools), False), (str(tools / ".." / "tools"), False),
                                 ("", False)):
                with self.subTest(system=system, named=named), \
                        self.on(system, UV_TOOL_DIR=named, **env):
                    self.assertEqual(about.named_places(), about.tool_places() if there else {})
                    self.assertEqual(len(about.tool_places()), 2)

    def test_a_link_to_uvs_own_directory_is_that_directory(self):
        """And so is the directory that uv's own is a link to, as one on a larger disk."""
        own, other = self.data / "uv" / "tools", self.tmp / "other" / "uv" / "tools"
        other.parent.mkdir(parents=True)
        for link, tools, data in ((self.elsewhere, own, self.data),
                                  (other, self.tmp / "larger", self.tmp / "other")):
            with self.subTest(link=link), self.on("linux", XDG_DATA_HOME=str(data)):
                self.install(tools)
                try:
                    link.symlink_to(tools, target_is_directory=True)
                except OSError as error:        # Windows lets only some accounts make one
                    self.skipTest(f"no link can be made here: {error}")
                for spelled in (link, tools):
                    self.install(spelled)
                    self.assertEqual(about.tool_places()["UV_TOOL_DIR"], str(spelled))
                    self.assertEqual(about.named_places(), {})

    @unittest.skipUnless(os.name == "nt", "other systems can tell the two apart")
    def test_on_windows_a_path_in_the_other_case_is_the_same(self):
        self.install(self.data / "uv" / "tools")
        with self.on("win32", APPDATA=str(self.data).swapcase()):
            self.assertEqual(about.named_places(), {})

    def test_where_uvs_own_directory_cannot_be_told_they_are_named(self):
        """No directory is taken for it that lies below the one that JobOS was started in."""
        tools = self.data / "uv" / "tools"
        self.install(tools)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.data)
        for env in ({}, {"APPDATA": ""}, {"APPDATA": "."}):
            with self.subTest(env=env), self.on("win32", **env):
                self.assertEqual(about.named_places(), {"UV_TOOL_DIR": str(tools)})
        # Python leaves the mark for the home directory as it is where the account has none.
        tools = self.data / "~" / ".local" / "share" / "uv" / "tools"
        self.install(tools)
        with self.on("linux"), mock.patch.object(os.path, "expanduser", lambda path: path):
            self.assertNamed(tools)


class LineStart(unittest.TestCase):
    """What a line for a terminal begins with, as the shell of each system sets a variable."""

    def start(self, system, *places):
        named = dict(zip(("UV_TOOL_DIR", "UV_TOOL_BIN_DIR"), places))
        with mock.patch.object(about, "named_places", lambda: named), \
                mock.patch.object(sys, "platform", system):
            return about.line_start()

    def test_it_is_empty_where_no_place_has_to_be_named(self):
        for system in ("linux", "darwin", "win32"):
            with self.subTest(system=system):
                self.assertEqual(self.start(system), "")

    def test_the_variables_stand_before_the_program_on_linux_and_macos(self):
        for system in ("linux", "darwin"):
            for places, start in (
                    (("/opt/tools",), "UV_TOOL_DIR=/opt/tools "),
                    (("/opt/tools", "/opt/bin"),
                     "UV_TOOL_DIR=/opt/tools UV_TOOL_BIN_DIR=/opt/bin "),
                    (("/opt/my tools", "/opt/bin"),
                     "UV_TOOL_DIR='/opt/my tools' UV_TOOL_BIN_DIR=/opt/bin "),
                    (("/opt/tools", "/opt/a user's bin"),
                     """UV_TOOL_DIR=/opt/tools UV_TOOL_BIN_DIR='/opt/a user'"'"'s bin' """)):
                with self.subTest(system=system, places=places):
                    self.assertEqual(self.start(system, *places), start)

    def test_every_mark_that_powershell_takes_for_the_end_of_a_text_is_doubled(self):
        """Besides the plain apostrophe it takes four typographic ones for that, and two of any
        in a row for one that belongs to the text."""
        self.assertEqual(about.for_powershell("C:\\o'b \u2018c\u2019 \u201ad\u201b"),
                         "'C:\\o''b \u2018\u2018c\u2019\u2019 \u201a\u201ad\u201b\u201b'")
        self.assertEqual(about.for_powershell(Path("a b")), "'a b'")

    def test_powershell_sets_them_in_statements_of_their_own(self):
        for places, start in (
                (("D:\\tools",), "$env:UV_TOOL_DIR = 'D:\\tools'; "),
                (("D:\\my tools", "D:\\bin"),
                 "$env:UV_TOOL_DIR = 'D:\\my tools'; $env:UV_TOOL_BIN_DIR = 'D:\\bin'; "),
                (("D:\\a user's", "D:\\\u2018a\u2019 \u201ab\u201b"),
                 "$env:UV_TOOL_DIR = 'D:\\a user''s'; $env:UV_TOOL_BIN_DIR = "
                 "'D:\\\u2018\u2018a\u2019\u2019 \u201a\u201ab\u201b\u201b'; ")):
            with self.subTest(places=places):
                self.assertEqual(self.start("win32", *places), start)


class CommandLine(unittest.TestCase):
    """`jobos --version`."""

    def printed(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as stop:
            cli.main(["--version"])
        self.assertEqual(stop.exception.code, 0)
        return out.getvalue()

    def test_it_names_the_commit_of_an_install_from_a_git_repository(self):
        with installed(GIT):
            self.assertEqual(self.printed(), f"jobos {jobos.__version__} (0123456)\n")

    def test_it_names_the_commit_of_an_install_from_a_packed_archive(self):
        with installed(ARCHIVE, file=PACKED + "\n"):
            self.assertEqual(self.printed(), f"jobos {jobos.__version__} (89abcde)\n")

    def test_otherwise_it_prints_the_version_of_the_package(self):
        for stand_in in (not_installed(), unreadable(), installed(None),
                         installed({"url": "file:///opt/jobos", "dir_info": {}})):
            with stand_in:
                self.assertEqual(self.printed(), f"jobos {jobos.__version__}\n")

    def test_the_metadata_is_read_for_the_version_and_for_no_other_command(self):
        """A parser is built for every command, and reading the metadata of the installed
        packages takes longer than most commands take."""
        with mock.patch.object(about, "origin", return_value=GIT) as read:
            cli.build_parser()
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main(["paths"]), 0)
                self.assertEqual(cli.main([]), 2)
            self.assertEqual(read.call_count, 0)
            self.assertEqual(self.printed(), f"jobos {jobos.__version__} (0123456)\n")
            self.assertEqual(read.call_count, 1)

    def test_the_help_names_the_option_as_before(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            cli.main(["--help"])
        self.assertRegex(out.getvalue(), r"--version +show program's version number and exit")


class InTheTree(unittest.TestCase):
    """The file for the commit as it lies in this tree, what has Git fill it in, and what
    has an install carry it. All of it is read as text and nothing asks Git: these tests
    also run in a tree that was unpacked from an archive, where the file holds the commit,
    and on a computer without Git."""

    def test_the_file_holds_the_placeholder_or_one_full_commit_and_nothing_else(self):
        text = (ROOT / "jobos" / "commit.txt").read_text(encoding="utf-8")
        self.assertRegex(text, r"\A(\$Format:%H\$|[0-9a-f]{40})\n\Z")

    def test_it_is_the_file_that_the_version_is_read_from(self):
        self.assertEqual(about.COMMIT_FILE.resolve(), (ROOT / "jobos" / "commit.txt").resolve())
        text = about.COMMIT_FILE.read_text(encoding="utf-8")
        commit = "" if text == PLACEHOLDER else f" ({text[:7]})"
        with mock.patch.object(about, "origin", dict):
            self.assertEqual(about.version(), jobos.__version__ + commit)

    def test_git_is_told_to_fill_in_that_file_and_no_other(self):
        text = (ROOT / ".gitattributes").read_text(encoding="utf-8")
        lines = [line.split() for line in text.splitlines()
                 if line.strip() and not line.lstrip().startswith("#")]
        self.assertEqual([line for line in lines
                          if any("export-subst" in word for word in line[1:])],
                         [["jobos/commit.txt", "export-subst"]])

    def test_an_install_carries_the_file(self):
        with open(ROOT / "pyproject.toml", "rb") as file:
            setuptools = tomllib.load(file)["tool"]["setuptools"]
        self.assertIn("commit.txt", setuptools["package-data"]["jobos"])
        # The package is found by its name, so what is named for `jobos` goes with it.
        self.assertEqual(setuptools["packages"]["find"]["include"], ["jobos*"])


if __name__ == "__main__":
    unittest.main()
