"""What JobOS was installed from, as the line that installs the recognizer names it
(`engines._source`): a packed archive, and every form that the line named before. And the
source that is installed where a person names none, which the two install scripts and the
package hold as one address.

No package of this computer is read. The stand-ins of `tests/test_about.py` take the place
of the metadata of the installed JobOS.
"""

import os
import re
import unittest
from pathlib import Path
from unittest import mock

from jobos.server import engines
from tests.test_about import installed, not_installed

ROOT = Path(__file__).resolve().parent.parent

PUBLIC = "https://github.com/jobos-tech/jobos/archive/refs/heads/main.tar.gz"
"""What is installed where a person names no source: the packed archive of the public
repository's main branch, which the code host gives at one address."""

COMMIT = "0123456789abcdef0123456789abcdef01234567"

ELSEWHERE = "https://example.com/user/jobos/archive/refs/heads/main.tar.gz"
"""The address of a packed archive on another computer."""

# A directory and a packed archive of this computer as this system writes their paths, the
# archive once more in a directory with a space in its name, and the address of each as an
# installer writes it into the metadata of what it installs from there.
if os.name == "nt":
    DIRECTORY, DIRECTORY_ADDRESS = "C:\\opt\\jobos", "file:///C:/opt/jobos"
    PACKED, PACKED_ADDRESS = "C:\\opt\\jobos-main.tar.gz", "file:///C:/opt/jobos-main.tar.gz"
    SPACED = "C:\\my files\\jobos-main.tar.gz"
    SPACED_ADDRESS = "file:///C:/my%20files/jobos-main.tar.gz"
else:
    DIRECTORY, DIRECTORY_ADDRESS = "/opt/jobos", "file:///opt/jobos"
    PACKED, PACKED_ADDRESS = "/opt/jobos-main.tar.gz", "file:///opt/jobos-main.tar.gz"
    SPACED = "/opt/my files/jobos-main.tar.gz"
    SPACED_ADDRESS = "file:///opt/my%20files/jobos-main.tar.gz"


def source(said):
    """What JobOS was installed from, for a JobOS whose metadata says `said`."""
    with installed(said):
        return engines._source()


class ThePublicSource(unittest.TestCase):
    """The source that is installed where a person names none. It stands in three places:
    once in each install script, and once in the package, for the line that installs the
    recognizer where JobOS cannot tell what it was installed from. Were the three to
    differ, that line would install another JobOS than the script did."""

    HELD = {"install.sh": r"^    from=\$\{JOBOS_SOURCE:-([^}\s]+)\}$",
            "install.ps1": r'^ +\$from = "([^"]+)"$'}

    def setUp(self):
        self.texts = {name: (ROOT / name).read_text(encoding="utf-8") for name in self.HELD}

    def test_the_two_scripts_and_the_package_hold_one_address(self):
        for name, shape in self.HELD.items():
            with self.subTest(name):
                self.assertEqual(re.findall(shape, self.texts[name], re.MULTILINE), [PUBLIC])
        self.assertEqual(engines.REPOSITORY, PUBLIC)

    def test_a_script_names_the_repository_in_no_other_form(self):
        """Once where the address is used and once in the comment at the script's head,
        which says what is fetched, so that no two places of a script can come to differ."""
        for name, text in self.texts.items():
            with self.subTest(name):
                lines = text.splitlines()
                head = "\n".join(lines[:next(number for number, line in enumerate(lines)
                                             if not line.startswith("#"))])
                self.assertEqual(head.count(PUBLIC), 1)
                self.assertEqual(text.count(PUBLIC), 2)
                self.assertEqual(text.count("jobos-tech"), 2)

    def test_it_is_an_archive_that_uv_fetches_without_git(self):
        """uv fetches a Git repository with the `git` command, which a computer may lack,
        and an archive at an address by itself."""
        self.assertRegex(PUBLIC, r"^https://[^/]+/[^/]+/jobos/archive/refs/heads/main\.tar\.gz$")
        for name, text in self.texts.items():
            with self.subTest(name):
                self.assertNotIn("git+http", text)

    def test_the_recognizers_line_names_it_where_jobos_cannot_tell_its_source(self):
        with mock.patch.object(engines, "_importable", lambda name: False), not_installed():
            self.assertEqual(engines.install_line(), "uv tool install --python "
                             f"{engines.PYTHON} --with faster-whisper {PUBLIC}")


class FromAnArchive(unittest.TestCase):
    """An install from a packed archive. Its metadata holds the address of the archive, and
    uv is given that address again to install the recognizer beside JobOS."""

    def test_an_archive_at_an_address_is_named_by_that_address(self):
        for address in (ELSEWHERE, "http://192.0.2.7:8000/jobos/main.tar.gz",
                        "https://example.com/files/jobos-0.0.1-py3-none-any.whl"):
            # With and without what an installer notes of the file that it fetched.
            for noted in ({}, {"hash": "sha256=" + "0" * 64}, {"hashes": {"sha256": "0" * 64}}):
                self.assertEqual(source({"url": address, "archive_info": noted}), address)

    def test_an_archive_of_this_computer_is_named_by_its_path(self):
        self.assertEqual(source({"url": PACKED_ADDRESS, "archive_info": {}}), PACKED)
        self.assertEqual(source({"url": SPACED_ADDRESS, "archive_info": {}}), SPACED)

    def test_the_line_for_the_recognizer_ends_with_the_archive(self):
        uv = f"uv tool install --python {engines.PYTHON} --with faster-whisper "
        with mock.patch.object(engines, "_importable", lambda name: False):
            with installed({"url": ELSEWHERE, "archive_info": {}}):
                self.assertEqual(engines.install_line(), uv + ELSEWHERE)
            with installed({"url": PACKED_ADDRESS, "archive_info": {}}):
                self.assertEqual(engines.install_line(), uv + PACKED)
            # A path with a space in it is quoted, as that of a directory is.
            with installed({"url": SPACED_ADDRESS, "archive_info": {}}):
                self.assertEqual(engines.install_line(), f'{uv}"{SPACED}"')

    def test_an_archive_that_is_neither_at_such_an_address_nor_of_this_computer_is_not_named(self):
        for address in ("ftp://example.com/user/jobos-main.tar.gz",
                        # A file of another computer, and a path where an address belongs.
                        "file://files.example.com/share/jobos-main.tar.gz", PACKED,
                        "example.com/user/jobos-main.tar.gz", "",
                        # Nothing that is an address at all.
                        7, None, [ELSEWHERE], {"address": ELSEWHERE}):
            self.assertEqual(source({"url": address, "archive_info": {}}), engines.REPOSITORY,
                             address)
        self.assertEqual(source({"archive_info": {}}), engines.REPOSITORY)


class AsBefore(unittest.TestCase):
    """What the line named before an archive was given back. It names all of it still."""

    def test_a_git_repository_by_its_address_and_the_revision_that_was_asked_for(self):
        said = {"url": "https://example.com/user/jobos.git",
                "vcs_info": {"vcs": "git", "commit_id": COMMIT}}
        self.assertEqual(source(said), "git+https://example.com/user/jobos.git")
        said["vcs_info"]["requested_revision"] = "v0.1"
        self.assertEqual(source(said), "git+https://example.com/user/jobos.git@v0.1")
        # What says that it is a Git repository is named as one, whatever else it says.
        said["archive_info"] = {}
        self.assertEqual(source(said), "git+https://example.com/user/jobos.git@v0.1")

    def test_a_directory_of_this_computer_by_its_path(self):
        for kind in ({}, {"editable": True}):
            self.assertEqual(source({"url": DIRECTORY_ADDRESS, "dir_info": kind}), DIRECTORY)

    def test_a_directory_is_not_named_by_an_address_as_an_archive_is(self):
        for address in ("https://example.com/user/jobos", "http://example.com/user/jobos",
                        "file://files.example.com/share/jobos", DIRECTORY):
            self.assertEqual(source({"url": address, "dir_info": {}}), engines.REPOSITORY,
                             address)

    def test_the_public_source_where_the_metadata_says_nothing_or_names_anything_else(self):
        for said in (None, "", "this is not JSON", "[]", "null", {},
                     # An address, and nothing that says what kind of thing it names.
                     {"url": ELSEWHERE}, {"url": DIRECTORY_ADDRESS},
                     # uv installs from no other version control than Git.
                     {"url": "https://example.com/user/jobos",
                      "vcs_info": {"vcs": "hg", "commit_id": COMMIT}},
                     {"url": "https://example.com/user/jobos.git", "vcs_info": {}}):
            self.assertEqual(source(said), engines.REPOSITORY, said)
        with not_installed():
            self.assertEqual(engines._source(), engines.REPOSITORY)


if __name__ == "__main__":
    unittest.main()
