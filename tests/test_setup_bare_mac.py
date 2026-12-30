"""`jobos setup` and `jobos client check` on a Mac as it comes out of its box: it has no Homebrew
and none of Apple's command line tools, so neither ffmpeg nor the helper application can be had yet.

The Mac is made of answers, as in `tests/test_recorder_needs.py`. Nothing here is fetched or
installed: what would run the line is a stand-in, or a `curl` of the test's own.
"""

import contextlib
import io
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos import cli, hermes, programs, setup
from jobos.client import cli as client_cli
from jobos.client.recorder import macos, macos_build, needs
from tests import test_recorder_needs as computers
from tests import test_setup as first_runs

HOMEBREW = ('/bin/bash -c "$(curl -fsSL '
            'https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"')
"""The line that https://brew.sh shows."""

LINE = f"{HOMEBREW} && HOMEBREW_NO_ASK=1 /opt/homebrew/bin/brew install ffmpeg"
ABOVE = ("This line installs Homebrew (https://brew.sh) with Apple's command line tools, and then "
         "ffmpeg. It asks for your password, which does not show while you type it, and then for "
         "Return. It needs an account that administers this Mac, as yours does. It fetches about "
         "700 MB and takes about five minutes with a fast connection:")
NOW, AGAIN = "Run it now, in this terminal?", "Run it again, in this terminal?"
BUILD = "Build the helper application now?"
WHAT_NOW = "JobOS installs nothing itself. What now?"
ALL_THERE = "This computer has what the recorder needs."
FFMPEG = ("missing  ffmpeg: it makes the recordings. Where it lies elsewhere, name its place as "
          "\"ffmpeg\" in the recorder's settings")
NO_WAY = "Could not resolve host: raw.githubusercontent.com"


class Mac(computers.Computer):
    """A new Mac. `ran` are the lines that the setup has run in the terminal, and `built` counts the
    builds of the helper application. `brings` is what a run of a line brings, by the name of a
    program where Homebrew links it, and `ends` is its status."""

    def setUp(self):
        super().setUp()
        self.programs, self.tools = set(), False
        self.ran, self.built, self.fetched = [], 0, []
        self.brings, self.ends = {"brew", "ffmpeg"}, 0
        self.fails = ""         # what `curl` says where it cannot fetch the installer
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.app = Path(directory.name) / "Applications" / "JobOS.app" / "Contents" / "MacOS" / \
            "JobOS"
        self.enterContext(mock.patch.dict(os.environ, {"JOBOS_HOME": directory.name}))
        for target, name, put in (
                (needs.platform, "mac_ver", lambda: ("27.3.1", ("", "", ""), "arm64")),
                (macos, "app_dirs", lambda: (Path(directory.name) / "Applications",)),
                (macos_build, "build", self.build), (hermes, "in_terminal", self.run_line),
                (client_cli, "_system", lambda: "darwin")):
            self.enterContext(mock.patch.object(target, name, put))

    def answer(self, command, **options):
        if command[0] != "curl":
            return super().answer(command, **options)
        self.fetched.append(command[-1])
        self.assertEqual(options["stdin"], subprocess.DEVNULL)
        return subprocess.CompletedProcess(command, 6 if self.fails else 0, None,
                                           f"curl: (6) {self.fails}\n" if self.fails else "")

    def run_line(self, command):
        self.assertEqual(command[:2], ["sh", "-c"])
        self.ran.append(command[2])
        self.brewed |= self.brings
        self.tools = self.tools or "brew" in self.brings
        return self.ends

    def build(self, to, system):
        self.built += 1
        if self.tools:
            self.app.parent.mkdir(parents=True)
            self.app.touch()
        return 0 if self.tools else 1

    def step(self, *answers, **more):
        """What the setup's step for the needs prints for a person who gives these answers."""
        self.person, out = first_runs.Person(answers), io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertTrue(setup.Setup(self.person, None, system="darwin", **more).check())
        self.assertEqual(self.person.answers, [])
        return out.getvalue()

    def by_the_command(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["client", "check"]), 1)
        return out.getvalue()

    def helper(self, how):
        return f"missing  the helper application: it is not at {self.app}; {how}"


class TheWayThere(Mac):
    def test_enter_brings_everything_and_enter_builds_the_application(self):
        said = self.step(None, None)
        self.assertEqual(self.ran, [LINE])
        self.assertEqual(self.built, 1)
        self.assertEqual(self.person.questions, [NOW, BUILD],
                         "the application is asked about once it can be built")
        self.assertEqual(said, "\n".join((
            FFMPEG,
            self.helper("it is built with Apple's command line tools, which come with Homebrew"),
            "2 of 3 missing. The recorder does not start without ffmpeg, and records once all of "
            "them are there.",
            ABOVE, "", f"    {LINE}",
            NOW, "  1  Yes.", "  2  I have installed it: check again.", "  3  Go on without it.",
            self.helper("build it with `jobos client helper build`"),
            "1 of 5 missing. The recorder starts all the same, and records once they are there.",
            BUILD, "  1  Yes.", "  2  No.", ALL_THERE, "")))

    def test_a_mac_with_the_tools_is_asked_about_the_application_first(self):
        """It can be built at once, and the line brings no tools."""
        self.tools = True
        said = self.step(None, None)
        self.assertEqual((self.person.questions, self.built), ([BUILD, NOW], 1))
        self.assertIn("\nThis line installs Homebrew (https://brew.sh) and then ffmpeg. It asks "
                      "for your password, which does not show while you type it, and then for "
                      "Return. It needs an account that administers this Mac, as yours does. It "
                      "fetches about 200 MB and takes about two minutes with a fast connection:"
                      f"\n\n    {LINE}\n", said)
        self.assertIn(self.helper("build it with `jobos client helper build`"), said)

    def test_without_the_line_nothing_is_asked_about_the_application(self):
        """It could not be built."""
        self.step("Go on without")
        self.assertEqual((self.person.questions, self.ran, self.built), ([NOW], [], 0))

    def test_an_ffmpeg_from_elsewhere_leaves_apples_own_way_to_the_tools(self):
        def installs():
            self.programs.add("ffmpeg")
            return "check again"

        self.step(installs, "Yes", "Go on without")
        self.assertEqual(self.person.questions, [NOW, BUILD, WHAT_NOW])
        self.assertEqual((self.ran, self.built), ([], 1), "the build says what it lacks")

    def test_an_ffmpeg_that_the_settings_name_is_none_that_the_line_brings(self):
        (Path(os.environ["JOBOS_HOME"]) / "config").mkdir()
        settings = Path(os.environ["JOBOS_HOME"]) / "config" / "recorder.json"
        settings.write_text('{"ffmpeg": "/opt/tools/ffmpeg"}', encoding="utf-8")
        said = self.step("No", "Go on without")
        self.assertEqual((self.person.questions, self.ran), ([BUILD, WHAT_NOW], []))
        self.assertIn(self.helper("build it with `jobos client helper build`"), said)


class WithHomebrew(Mac):
    def test_one_that_the_terminal_does_not_find_by_its_name_is_started_by_its_path(self):
        """As one that was open when Homebrew was installed. A Mac with an Intel processor can have
        a Homebrew from the time when its installer took such a one."""
        self.tools, self.brings = True, {"ffmpeg"}
        for self.processor, brew in (("arm64", "/opt/homebrew/bin/brew"),
                                     ("x86_64", "/usr/local/bin/brew")):
            with self.subTest(self.processor):
                self.brewed = {"brew"}
                self.ran.clear()
                said = self.step("No", None, "No", "Go on without")
                self.assertEqual(self.ran, [f"{brew} install ffmpeg"])
                self.assertIn(f"\nThis line installs ffmpeg:\n\n    {brew} install ffmpeg\n", said)
        self.assertEqual(self.fetched, [], "nothing of Homebrew's is fetched")

    def test_one_that_it_finds_is_started_by_its_name(self):
        self.tools, self.programs = True, {"brew"}
        self.step("No", None, "No", "Go on without")
        self.assertEqual(self.ran, ["brew install ffmpeg"])

    def test_the_tools_do_not_come_with_one_that_is_there_already(self):
        """The build says how they come back, before ffmpeg and after it."""
        self.programs, self.brings = {"brew"}, {"ffmpeg"}
        said = self.step(None, None, "No", "Go on without")
        self.assertEqual((self.person.questions, self.built, self.ran),
                         ([BUILD, NOW, BUILD, WHAT_NOW], 1, ["brew install ffmpeg"]))
        self.assertNotIn("come with Homebrew", said)

    def test_where_only_the_tools_are_gone_the_build_says_how_they_come_back(self):
        """As after an upgrade of macOS."""
        self.programs = {"brew", "ffmpeg"}
        said = self.step(None, "Go on without")
        self.assertEqual((self.person.questions, self.built, self.ran), ([BUILD, WHAT_NOW], 1, []))
        self.assertIn(self.helper("build it with `jobos client helper build`"), said)


class WhereNothingIsRun(Mac):
    def test_the_check_and_a_setup_that_asks_nobody_name_the_line(self):
        ends = f"\n{ABOVE}\n\n    {LINE}\n"
        self.assertTrue(self.by_the_command().endswith(ends))
        self.assertTrue(self.step(yes=True).endswith(ends))
        self.assertEqual((self.ran, self.built, self.fetched), ([], 0, []))

    def test_an_account_that_homebrews_installer_refuses_gets_one_sentence_and_no_line(self):
        for self.user, self.groups, refuses in (
                (502, [20, 12, 61], "and somebody who administers this Mac has to install the two, "
                                    "because this account may not"),
                (0, [0, 80], "whose installer does not run as root: run this again in your own "
                             "account, without `sudo`")):
            with self.subTest(refuses):
                said = self.step(None)
                self.assertEqual(self.person.questions, [WHAT_NOW])
                self.assertIn(f"{FFMPEG}. It comes with Homebrew (https://brew.sh), {refuses}\n",
                              said)
                self.assertIn(self.helper("it is built with Apple's command line tools, which come "
                                          "with Homebrew"), said)
                self.assertEqual(said.count(refuses), 1)
                self.assertNotIn("brew install", said)
                checked = [line for line in self.by_the_command().splitlines()
                           if not line.startswith("ok ")]
                self.assertEqual(checked, said.splitlines()[:len(checked)],
                                 "the command says the same")
        self.assertEqual((self.ran, self.built, self.fetched), ([], 0, []))

    def test_a_mac_with_an_intel_processor_gets_no_homebrew_and_is_told_so(self):
        """Its installer ends at once there. Apple's tools do not come with it then, so the
        application is asked about at once, and the build names Apple's own way to them."""
        self.processor = "x86_64"
        said = self.step("Yes", "Go on without")
        self.assertEqual((self.person.questions, self.built), ([BUILD, WHAT_NOW], 1))
        self.assertIn(f"{FFMPEG}. It comes with Homebrew (https://brew.sh), whose installer takes "
                      "no Mac with an Intel processor: install one from elsewhere\n", said)
        self.assertIn(self.helper("build it with `jobos client helper build`"), said)
        self.assertNotIn("brew install", said)
        self.assertEqual((self.ran, self.fetched), ([], []))

    def test_beside_homebrew_nobody_is_refused(self):
        """Whoever has it can install with it. Whether the account administers the Mac is only what
        Homebrew's own installer asks for."""
        self.groups, self.tools, self.programs = [20, 12, 61], True, {"brew"}
        self.assertNotIn("administers", self.step("No", None, "No", "Go on without"))
        self.assertEqual(self.ran, ["brew install ffmpeg"])


class WhereItGoesWrong(Mac):
    """The person gets one sentence, and is asked again. What was listed above is not said again."""

    def after(self, said, sentence):
        """What was printed after this sentence, which stands there once."""
        self.assertEqual(said.count(sentence), 1, said)
        return said.partition(f"{sentence}\n")[2]

    QUESTION = "\n".join((AGAIN, "  1  Yes.", "  2  I have installed it: check again.",
                          "  3  Go on without it.", ""))

    def test_an_installer_that_cannot_be_fetched_is_not_started(self):
        """A shell would run `bash` with nothing, and then a Homebrew that is not there."""
        self.fails = NO_WAY
        said = self.step(None, None)
        self.assertEqual(self.after(said, "Homebrew was not installed, because its installer could "
                                          f"not be fetched: {NO_WAY}."), self.QUESTION)
        self.assertEqual((self.ran, self.person.questions), ([], [NOW, AGAIN]))
        self.assertEqual(self.person.progressed, ["Asking for the installer of Homebrew.", ""],
                         "a network can leave it without an answer for half a minute")
        self.assertEqual(self.fetched, [
            "https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh"])

    def test_once_the_network_is_there_the_same_line_is_run(self):
        def connects():
            self.fails = ""
            return "Yes"

        self.fails = NO_WAY
        self.step(None, connects, None)
        self.assertEqual((self.ran, self.built), ([LINE], 1))

    def test_an_installer_that_breaks_off(self):
        self.brings, self.ends = set(), 1
        said = self.step(None, "Yes", None)
        sentence = ("Homebrew was not installed, because its installer broke off, as it does "
                    "without the password or where the network goes away: what it said last stands "
                    "above.")
        self.assertEqual(said.count(sentence), 2)
        self.assertEqual(said.partition(f"{sentence}\n")[2],
                         f"{self.QUESTION}{sentence}\n{self.QUESTION}")
        self.assertEqual((self.ran, self.person.questions), ([LINE] * 2, [NOW, AGAIN, AGAIN]))

    def test_what_was_answered_about_the_application_is_not_asked_again_after_it(self):
        """The Mac has the tools, and the person wants no application now."""
        self.tools, self.brings, self.ends = True, set(), 1
        self.step("No", None, None)
        self.assertEqual(self.person.questions, [BUILD, NOW, AGAIN])

    def test_an_installer_that_ended_well_and_brought_no_homebrew_broke_off_too(self):
        """`bash` ends well where `curl` has brought it nothing, and the shell then finds no
        Homebrew."""
        self.brings, self.ends = set(), 127
        self.assertIn("because its installer broke off", self.step(None, None))

    def test_where_homebrew_came_and_ffmpeg_did_not_its_own_line_is_offered(self):
        def once_the_network_is_back():
            self.brings, self.ends = {"ffmpeg"}, 0      # and Enter, which runs a new line

        self.brings, self.ends = {"brew"}, 1
        said = self.step(None, None, once_the_network_is_back)
        self.assertEqual(self.person.questions, [NOW, BUILD, NOW])
        self.assertEqual((self.ran, self.built),
                         ([LINE, "/opt/homebrew/bin/brew install ffmpeg"], 1))
        rest = self.after(said, "The line did not end well, and what it said last stands above.")
        self.assertIn("\nThis line installs what is missing:\n\n"
                      "    /opt/homebrew/bin/brew install ffmpeg\n", rest)

    def test_whoever_has_it_checked_again_is_told_what_is_missing_again(self):
        self.brings, self.ends = set(), 1
        said = self.step(None, "check again", None)
        self.assertEqual(self.person.questions, [NOW, AGAIN, NOW])
        self.assertEqual(said.count(f"    {LINE}\n"), 2)


@unittest.skipIf(os.name == "nt", "the line is a shell's")
class InAShell(unittest.TestCase):
    """The line as `sh` runs it, with a `curl` that brings an installer of the test's own."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.homebrew = self.root / "homebrew"
        self.enterContext(mock.patch.object(programs, "HOMEBREW", (str(self.homebrew),) * 2))
        self.enterContext(mock.patch.object(needs.platform, "machine", lambda: "arm64"))
        self.enterContext(mock.patch.dict(os.environ, {
            "PATH": f"{self.root}{os.pathsep}{os.environ['PATH']}"}))
        found = [needs.Need("ffmpeg", False, packages=("ffmpeg",))]
        with mock.patch.object(needs.shutil, "which", lambda name, path=None: None):
            self.line = needs.one_line(found, "darwin")

    def curl(self, brings, ends=0):
        """Put a `curl` there that notes how it was called, prints `brings` and ends so."""
        script = self.root / "installer"
        script.write_text(brings, encoding="utf-8")
        program = self.root / "curl"
        program.write_text(f'#!/bin/sh\necho "curl $*" >> "{self.root}/called"\n'
                           f'cat "{script}"\nexit {ends}\n', encoding="utf-8")
        program.chmod(0o755)

    def run_line(self):
        """The status of the line, and what was called on the way."""
        with contextlib.redirect_stderr(io.StringIO()):
            done = subprocess.run(needs.command(self.line, "darwin"), stdin=subprocess.DEVNULL,
                                  capture_output=True)
        return done.returncode, (self.root / "called").read_text(encoding="utf-8").splitlines()

    def installer(self, ends=0):
        """An installer that puts a Homebrew there and notes that it runs, and ends so."""
        brew = self.homebrew / "brew"
        return (f'echo "the installer in $0" >> "{self.root}/called"\n'
                f'mkdir "{self.homebrew}"\n'
                "printf '#!/bin/sh\\necho \"brew $*, $HOMEBREW_NO_ASK\" >> "
                f"\"{self.root}/called\"\\n' > \"{brew}\"\n"
                f'chmod 755 "{brew}"\nexit {ends}\n')

    ADDRESS = "https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh"

    def test_homebrews_installer_runs_first_and_then_homebrew(self):
        """Which asks nothing of its own: it would wait for a `y` after minutes in which nobody has
        been asked anything, and the person has said yes to this very line."""
        self.curl(self.installer())
        self.assertEqual(self.run_line(), (0, [
            f"curl -fsSL {self.ADDRESS}", "the installer in /bin/bash", "brew install ffmpeg, 1"]))

    def test_after_an_installer_that_failed_homebrew_is_not_run(self):
        self.curl(self.installer(ends=3))
        status, called = self.run_line()
        self.assertEqual((status, called[-1]), (3, "the installer in /bin/bash"))

    def test_an_installer_that_cannot_be_fetched_is_told_of_in_the_words_of_curl(self):
        self.curl("")
        self.assertEqual(needs.unfetched(self.ADDRESS), "")
        (self.root / "curl").write_text('#!/bin/sh\necho "curl: (6) Could not resolve host: '
                                        'example.com" >&2\nexit 6\n', encoding="utf-8")
        self.assertEqual(needs.unfetched(self.ADDRESS), "Could not resolve host: example.com")
        (self.root / "curl").write_text("#!/bin/sh\nexit 5\n", encoding="utf-8")
        self.assertEqual(needs.unfetched(self.ADDRESS), "`curl` ended with status 5")

    def test_the_look_whether_it_can_be_fetched_ends_after_half_a_minute_and_keeps_nothing(self):
        """A network can take every word and give no answer, as one behind a proxy does."""
        self.curl("")
        self.assertEqual(needs.unfetched(self.ADDRESS), "")
        self.assertEqual((self.root / "called").read_text(encoding="utf-8"),
                         f"curl -fsSL --max-time 30 -o {os.devnull} {self.ADDRESS}\n")
        (self.root / "curl").unlink()
        with mock.patch.dict(os.environ, {"PATH": str(self.root)}):
            self.assertEqual(needs.unfetched(self.ADDRESS),
                             "curl cannot be used: No such file or directory")


if __name__ == "__main__":
    unittest.main()
