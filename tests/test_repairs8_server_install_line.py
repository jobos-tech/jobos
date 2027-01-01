"""The line that installs a package beside JobOS, and what it names: the packages that are
there, and the place where uv keeps JobOS.

`uv tool install` makes the environment of a tool hold what its line names, and removes every
other package from it. uv keeps a receipt of what the tool was installed with. The receipts here
are written by the tests into a temporary directory that stands for the tool's own, and in the
form that uv 0.12 writes. uv itself is not run, and nothing is installed.
"""

import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos import app_control, cli
from jobos.server import engines
from tests.test_about import installed

ROOT = Path(__file__).resolve().parent.parent

SOURCE = "https://example.com/user/jobos/archive/refs/heads/main.tar.gz"
"""What the JobOS of these tests was installed from."""

UV = f"uv tool install --python {engines.PYTHON} "
TODAY = f"{UV}--with faster-whisper {SOURCE}"
"""The line for a JobOS that has nothing beside it."""

FORCED = TODAY.replace(" --with ", " --force --with ", 1)
"""And for a JobOS that lies where uv keeps it and has no receipt. uv would remove it otherwise."""

LEFT_OUT = ("uv installs what that line names and nothing else: a package that was installed "
            "beside JobOS before needs a `--with` of its own in it.")
"""What follows the line where nobody can tell what is beside JobOS."""

JOBOS = f'{{ name = "jobos", url = "{SOURCE}" }}'
RECOGNIZER = '{ name = "faster-whisper" }'

POWERSHELL = shutil.which("pwsh") or shutil.which("powershell")


def receipt(*requirements):
    """The text of uv's receipt of a tool that was installed with these."""
    listed = "".join(f"    {requirement},\n" for requirement in requirements)
    return (f'[tool]\nrequirements = [\n{listed}]\npython = "3.13"\nentrypoints = [\n'
            '    { name = "jobos", install-path = "/opt/bin/jobos", from = "jobos" },\n]\n')


class Line(unittest.TestCase):
    def setUp(self):
        cli.build_parser()      # imports zoneinfo, which looks for a file named after the platform
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.pip = False
        for patch in (
                mock.patch.dict(os.environ, {"XDG_DATA_HOME": tmp.name, "APPDATA": tmp.name}),
                mock.patch.object(engines, "_importable",
                                  lambda name: self.pip and name == "pip"),
                mock.patch.object(engines, "_python", lambda: engines.PYTHON),
                mock.patch.object(app_control, "state", lambda: 0),
                mock.patch.object(sys, "platform", "linux")):
            patch.start()
            self.addCleanup(patch.stop)
        metadata = installed({"url": SOURCE, "archive_info": {}})
        metadata.__enter__()
        self.addCleanup(metadata.__exit__, None, None, None)
        self.install(self.tmp / "uv" / "tools")

    def install(self, tools):
        """Have uv keep its tools in this directory, and JobOS there. The first one is the
        directory that uv uses where nobody names another."""
        self.tool = tools / "jobos"
        self.tool.mkdir(parents=True)
        patch = mock.patch.object(sys, "prefix", str(self.tool))
        patch.start()
        self.addCleanup(patch.stop)

    def keep(self, content):
        """Have the tool's directory hold this receipt; None for none."""
        path = self.tool / "uv-receipt.toml"
        path.unlink(missing_ok=True)
        if content is not None:
            path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))

    def assertPrints(self, line, *after):
        """The recognizer's line, and what the engine says of itself with that line in it. With
        sentences `after` it the line stands alone: whoever copies it has no word more."""
        self.assertEqual(engines.install_line(), line)
        self.assertEqual(engines.FasterWhisper({}).missing(),
                         "No speech recognition is installed. Install it with:"
                         + (f"\n\n    {line}\n\n{' '.join(after)}" if after else f" {line}"))

    def assertBrings(self, line):
        """The recognizer's line, which `jobos words install` can run here: so the engine names
        that command in its place."""
        self.assertEqual(engines.install_line(), line)
        self.assertEqual(engines.FasterWhisper({}).missing(),
                         "No speech recognition is installed. `jobos words install` brings it.")


class WhatIsBesideJobOS(Line):
    def test_without_a_receipt_the_line_says_what_it_leaves_out(self):
        """It is forced only for a JobOS that lies where uv keeps it. Another one was not installed
        with uv, and a `jobos` that uv finds then belongs to something else."""
        self.keep(None)
        self.assertPrints(FORCED, LEFT_OUT)
        self.install(self.tmp / "elsewhere")
        self.assertPrints(TODAY, LEFT_OUT)

    def test_with_nothing_or_the_recognizer_alone_the_line_is_as_it_was(self):
        """The recognizer can be in the receipt and not in the environment, as after an
        install that was broken off. It is named once."""
        for held in ((JOBOS,), (JOBOS, RECOGNIZER), (RECOGNIZER, JOBOS)):
            with self.subTest(held=held):
                self.keep(receipt(*held))
                self.assertBrings(TODAY)

    def test_every_other_package_has_a_with_of_its_own(self):
        directory = os.path.join(os.sep, "opt", "jobos-engine-fixed")
        two = (f"{{ name = \"jobos-engine-fixed\", directory = '{directory}' }}",
               '{ name = "jobos-pass-minutes" }')
        line = (f"{UV}--with {directory} --with jobos-pass-minutes --with faster-whisper "
                f"{SOURCE}")
        for held in ((JOBOS, *two), (JOBOS, *two, RECOGNIZER)):
            with self.subTest(held=held):
                self.keep(receipt(*held))
                self.assertBrings(line)

    def test_a_receipt_that_cannot_be_read_is_as_none(self):
        """Also where one entry alone has a form that is not known here: a line that left
        that package out and did not say so would remove it."""
        other = '{ name = "jobos-pass-minutes" }'
        for content in (
                "", "requirements = [", "\0", b"\xff\xfe", "[tool]\n", 'tool = "jobos"\n',
                "[tool]\nrequirements = 5\n", '[tool]\nrequirements = ["jobos", "other"]\n',
                receipt(JOBOS, other, "{ }"), receipt(JOBOS, other, '{ url = "x" }'),
                receipt(JOBOS, other, '{ name = "virtual-one", virtual = "/opt/one" }'),
                receipt(JOBOS, other, '{ name = "two-places", directory = "/a", path = "/b" }'),
                receipt(JOBOS, other, '{ name = "later", of-later = "/opt/one" }'),
                receipt(JOBOS, other, "{ name = \"for-some\", marker = \"os_name == 'nt'\" }"),
                receipt(JOBOS, other, '{ name = "with-more", directory = "/a", '
                                      'extras = ["more"] }'),
                receipt(JOBOS, other, '{ name = "a-number", directory = 5 }')):
            with self.subTest(content=content):
                self.keep(content)
                self.assertPrints(TODAY, LEFT_OUT)

    def test_a_directory_in_the_place_of_the_receipt_is_as_none(self):
        (self.tool / "uv-receipt.toml").mkdir()
        self.assertPrints(FORCED, LEFT_OUT)

    def test_the_sentence_stands_between_the_line_and_what_is_to_be_done_before_it(self):
        self.keep(None)
        before = "Before you run that line, do something."
        with mock.patch.object(engines, "before_install", lambda: before):
            self.assertPrints(FORCED, LEFT_OUT, before)
            self.keep(receipt(JOBOS))
            self.assertBrings(TODAY)

    def test_the_command_that_lists_the_engines_names_the_one_that_installs_them(self):
        """Where that cannot run the line, the line is printed."""
        for held, said in ((receipt(JOBOS, '{ name = "jobos-pass-minutes" }'),
                            "No speech recognition is installed. `jobos words install` brings "
                            "it.\n"),
                           (None, f"Install it with:\n\n    {FORCED}\n\n{LEFT_OUT}\n")):
            self.keep(held)
            out = io.StringIO()
            with mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.tool / "home")}), \
                    contextlib.redirect_stdout(out):
                self.assertEqual(cli.main(["server", "engines"]), 0)
            self.assertIn(said, out.getvalue())


class HowAPackageIsNamed(Line):
    """What the line holds for each form in which uv notes a package."""

    def named(self, entry):
        self.keep(receipt(JOBOS, entry))
        line = engines.line_for("jobos-pass-minutes")
        start, end = UV, f" --with jobos-pass-minutes {SOURCE}"
        self.assertEqual((line[:len(start)], line[-len(end):]), (start, end))
        return line[len(start):-len(end)]

    def test_by_the_name_that_an_index_has(self):
        for entry, words in (
                ('{ name = "one" }', "--with one"),
                ('{ name = "one", specifier = "==1.2" }', "--with one==1.2"),
                ('{ name = "one", specifier = ">=1.2,<2" }', '--with "one>=1.2,<2"'),
                ('{ name = "one", extras = ["a", "b"] }', '--with "one[a,b]"'),
                ('{ name = "one", extras = [] }', "--with one"),
                ('{ name = "one", extras = ["a"], specifier = "~=1.0" }', '--with "one[a]~=1.0"')):
            with self.subTest(entry=entry):
                self.assertEqual(self.named(entry), words)

    def test_by_a_place_on_this_computer(self):
        for entry, words in (
                ('{ name = "one", directory = "/opt/one" }', "--with /opt/one"),
                ('{ name = "one", directory = "/opt/my one" }', '--with "/opt/my one"'),
                ("{ name = \"one\", directory = 'C:\\opt\\one' }", "--with C:\\opt\\one"),
                ('{ name = "one", path = "/opt/one-1-py3-none-any.whl" }',
                 "--with /opt/one-1-py3-none-any.whl"),
                ('{ name = "one", editable = "/opt/one" }', "--with-editable /opt/one")):
            with self.subTest(entry=entry):
                self.assertEqual(self.named(entry), words)

    def test_by_an_address(self):
        archive = "https://example.com/user/one.tar.gz"
        for entry, words in (
                (f'{{ name = "one", url = "{archive}" }}', f"--with {archive}"),
                (f'{{ name = "one", url = "{archive}?of=1" }}', f'--with "{archive}?of=1"'),
                (f'{{ name = "one", url = "{archive}", subdirectory = "examples/one" }}',
                 f'--with "{archive}#subdirectory=examples/one"')):
            with self.subTest(entry=entry):
                self.assertEqual(self.named(entry), words)

    def test_by_a_git_repository(self):
        """uv notes what was asked for as the address's query, and the commit it took behind
        that. The commit is not named, because nobody asked for that one."""
        commit = "0123456789abcdef0123456789abcdef01234567"
        for noted, words in (
                (f"https://example.com/one.git#{commit}", "git+https://example.com/one.git"),
                (f"https://example.com/one.git?rev=v1#{commit}",
                 "git+https://example.com/one.git@v1"),
                ("https://example.com/one.git?tag=v2", "git+https://example.com/one.git@v2"),
                ("https://example.com/one.git?branch=feat%2Fone",
                 "git+https://example.com/one.git@feat/one"),
                (f"https://example.com/all.git?subdirectory=examples%2Fone&rev=v1#{commit}",
                 '"git+https://example.com/all.git@v1#subdirectory=examples/one"'),
                ("ssh://git@example.com/user/one.git", "git+ssh://git@example.com/user/one.git"),
                ("file:///opt/one.git", "git+file:///opt/one.git")):
            with self.subTest(noted=noted):
                self.assertEqual(self.named(f'{{ name = "one", git = "{noted}" }}'),
                                 f"--with {words}")

    def test_an_account_in_an_address_is_not_printed(self):
        """uv keeps it in the receipt, and the line is shown in more places than a terminal."""
        for account in ("someone:secret@", "secret@", "some@one:secret@"):
            for kind, shown in (("url", "--with https://example.com/one.tar.gz"),
                                ("git", "--with git+https://example.com/one.tar.gz")):
                with self.subTest(account=account, kind=kind):
                    noted = f"https://{account}example.com/one.tar.gz"
                    self.assertEqual(self.named(f'{{ name = "one", {kind} = "{noted}" }}'), shown)


class AnyPackage(Line):
    def test_the_line_for_another_package_keeps_the_recognizer(self):
        self.keep(receipt(JOBOS, RECOGNIZER))
        self.assertEqual(engines.line_for("jobos-pass-minutes"),
                         f"{UV}--with faster-whisper --with jobos-pass-minutes {SOURCE}")

    def test_a_package_that_is_there_is_named_once_and_as_uv_has_it(self):
        self.keep(receipt(JOBOS, '{ name = "faster-whisper", specifier = "==1.2" }',
                          '{ name = "one" }'))
        self.assertEqual(engines.install_line(),
                         f"{UV}--with faster-whisper==1.2 --with one {SOURCE}")

    def test_a_place_with_a_space_in_it_is_one_word_for_uv_and_for_pip(self):
        self.keep(receipt(JOBOS))
        self.assertEqual(engines.line_for("./my engine"), f'{UV}--with "./my engine" {SOURCE}')
        self.pip = True
        with mock.patch.object(sys, "executable", "/opt/python"):
            self.assertEqual(engines.line_for("./my engine"),
                             '/opt/python -m pip install "./my engine"')

    def test_the_line_for_pip_names_the_package_alone(self):
        """pip adds a package to what is there, so nothing is left out and nothing is said."""
        self.pip = True
        for held in (None, receipt(JOBOS, '{ name = "one" }')):
            with self.subTest(held=held), mock.patch.object(sys, "executable", "/opt/python"):
                self.keep(held)
                self.assertPrints("/opt/python -m pip install faster-whisper")


class WhereUvKeepsJobOS(Line):
    """A uv that is not told the place works on the JobOS in its usual directory, or installs
    one there."""

    def test_elsewhere_the_line_begins_with_the_place_and_goes_on_as_before(self):
        self.install(self.tmp / "a user's tools")
        tools = os.path.join(self.tmp, "a user")        # as far as the apostrophe
        for system, command, start in (
                ("linux", "/opt/my bin/jobos",
                 f"""UV_TOOL_DIR='{tools}'"'"'s tools' UV_TOOL_BIN_DIR='/opt/my bin' """),
                ("darwin", "/opt/bin/jobos",
                 f"""UV_TOOL_DIR='{tools}'"'"'s tools' UV_TOOL_BIN_DIR=/opt/bin """),
                ("win32", "C:/my bin/jobos.exe",
                 f"$env:UV_TOOL_DIR = '{tools}''s tools'; "
                 "$env:UV_TOOL_BIN_DIR = 'C:\\my bin'; ")):
            with self.subTest(system=system), mock.patch.object(sys, "platform", system):
                self.keep(receipt(JOBOS, '{ name = "one" }').replace("/opt/bin/jobos", command))
                self.assertBrings(f"{start}{UV}--with one --with faster-whisper {SOURCE}")

    def test_in_uvs_own_place_not_one_character_is_added(self):
        self.keep(receipt(JOBOS))
        for system in ("linux", "darwin", "win32"):
            with self.subTest(system=system), mock.patch.object(sys, "platform", system):
                self.assertEqual(engines.install_line(), TODAY)

    def test_the_line_for_pip_does_not_name_the_place(self):
        """pip installs into the environment that JobOS runs from, wherever that is."""
        self.install(self.tmp / "tools")
        self.keep(receipt(JOBOS))
        self.pip = True
        for system in ("linux", "darwin", "win32"):
            with self.subTest(system=system), mock.patch.object(sys, "platform", system), \
                    mock.patch.object(sys, "executable", "/opt/python"):
                self.assertPrints("/opt/python -m pip install faster-whisper")

    def test_the_place_is_named_also_where_a_package_beside_jobos_is_not_understood(self):
        self.install(self.tmp / "my tools")
        self.keep(receipt(JOBOS, '{ url = "x" }'))
        self.assertPrints(f"UV_TOOL_DIR='{self.tmp / 'my tools'}' UV_TOOL_BIN_DIR=/opt/bin {TODAY}",
                          LEFT_OUT)

    def printed(self, name, command):
        """The line of a JobOS that uv keeps in the directory `name`, and what a uv that is
        started by it has to get: the values of the two variables, then its arguments."""
        self.install(self.tmp / name)
        self.keep(receipt(JOBOS).replace("/opt/bin/jobos", command))
        return engines.install_line(), [str(self.tmp / name), *TODAY.split()[1:]]

    @unittest.skipUnless(os.name == "posix", "needs the shell of Linux or macOS")
    def test_a_shell_gives_uv_the_place(self):
        line, (tools, *words) = self.printed("a user's $HOME `of` \\ tools", "/opt/my bin/jobos")
        uv = self.tmp / "bin" / "uv"
        uv.parent.mkdir()
        uv.write_text("#!/bin/sh\n"
                      "printf '%s\\n' \"$UV_TOOL_DIR\" \"$UV_TOOL_BIN_DIR\" \"$@\"\n")
        uv.chmod(0o755)
        done = subprocess.run(["sh", "-c", line], stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, timeout=60,
                              env={**os.environ, "PATH": f"{uv.parent}:{os.environ['PATH']}"})
        self.assertEqual((done.stdout.splitlines(), done.stderr),
                         ([tools, "/opt/my bin", *words], ""))

    @unittest.skipUnless(POWERSHELL, "needs PowerShell")
    def test_powershell_gives_uv_the_place(self):
        """What it was given is asked for in numbers, because a pipe can lose a character."""
        with mock.patch.object(sys, "platform", "win32"):
            line, (tools, *words) = self.printed("a user's $HOME `of` \u2018tools\u2019",
                                                 "C:/my \u201abin\u201b/jobos.exe")
        uv = ("function uv { foreach ($one in @($env:UV_TOOL_DIR, $env:UV_TOOL_BIN_DIR) + $args) "
              "{ [Console]::Out.WriteLine(([int[]][char[]][string]$one -join ' ')) } }; ")
        done = subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", uv + line],
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=120,
                              env={**os.environ, "HOME": str(self.tmp)})
        expected = [" ".join(str(ord(one)) for one in text)
                    for text in (tools, "C:\\my \u201abin\u201b", *words)]
        self.assertEqual((done.stdout.decode(errors="replace").splitlines(), done.stderr),
                         (expected, b""))


class TheExamples(unittest.TestCase):
    def test_each_readme_says_what_a_line_of_uv_keeps_and_how_to_see_what_is_there(self):
        for name in ("jobos-engine-fixed", "jobos-pass-minutes", "jobos-capture-pattern"):
            with self.subTest(name=name):
                text = (ROOT / "examples" / name / "README.md").read_text(encoding="utf-8")
                [sentence] = [one for one in " ".join(text.split()).split(". ")
                              if "removes the rest" in one]
                self.assertTrue(sentence.startswith("uv keeps beside JobOS what this line names"))
                for said in ("needs a `--with` of its own", "`uv tool list --show-with`"):
                    self.assertIn(said, sentence)


if __name__ == "__main__":
    unittest.main()
