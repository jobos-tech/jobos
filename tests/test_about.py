"""What the JobOS that runs knows of itself (`jobos.about`): what its package was installed
from, as the metadata of the package says it, and its version with the commit of an install
from a Git repository.

Nothing is read of the packages that this computer has. `installed` and `not_installed` put
a stand-in in the place of the metadata, for these tests and for those of what is made of
it elsewhere.
"""

import contextlib
import io
import json
import unittest
from importlib import metadata
from unittest import mock

import jobos
from jobos import about, cli

COMMIT = "0123456789abcdef0123456789abcdef01234567"

GIT = {"url": "https://example.com/user/jobos.git",
       "vcs_info": {"vcs": "git", "commit_id": COMMIT}}
"""What the metadata holds after an install from a Git repository."""


def installed(said):
    """Stand in for the JobOS that is installed for this Python, for the length of a `with`.

    `said` is what its metadata says of where it was installed from: the object that the
    file `direct_url.json` holds, the text of that file as it is, or None for a JobOS
    without the file. Nothing is read of the packages that this computer has.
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

    return mock.patch.object(metadata, "distribution", distribution)


def not_installed():
    """As where JobOS runs from a directory of its source and no package of it is
    installed, for the length of a `with`."""
    def distribution(name):
        raise metadata.PackageNotFoundError(name)

    return mock.patch.object(metadata, "distribution", distribution)


def unreadable():
    """As where the metadata of the installed JobOS cannot be read, for the length of a
    `with`: the file is there, and reading it fails."""
    class Distribution:
        def read_text(self, filename):
            raise PermissionError(13, "Permission denied", filename)

    return mock.patch.object(metadata, "distribution", lambda name: Distribution())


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


if __name__ == "__main__":
    unittest.main()
