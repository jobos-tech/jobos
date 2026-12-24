"""The helper application for macOS, built with stand-ins for the Mac's own tools.

No test here compiles anything or needs a Mac. `swiftc`, `codesign` and `uname` are small
scripts in a temporary directory, which is the whole `PATH` while a build runs, beside links
to the few programs of the system that the build script uses. The script runs on a copy of
the application's sources, so that nothing is written into the repository.
"""

import contextlib
import io
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos import cli, programs
from jobos.client import cli as client_cli
from jobos.client.recorder import macos

SOURCES = Path(__file__).resolve().parents[1] / "helpers" / "macos"
FILES = ("JobOS.swift", "Info.plist", "JobOS.entitlements", "build.sh")

SH = shutil.which("sh")
LINKED = ("sh", "dirname", "rm", "mkdir", "cp")
"""The programs of the system that the build script uses besides the Mac's tools."""

# The shells that stand behind the name `sh` on most computers, where they are installed.
SHELLS = [(name, [found, *more]) for name, more in (("dash", []), ("bash", ["--posix"]))
          if (found := shutil.which(name))]

with_a_shell = unittest.skipUnless(
    os.name == "posix" and all(shutil.which(name) for name in LINKED),
    "shell scripts stand in for the Mac's tools")

NOTE = """note={name}
for word in "$@"; do
    note="$note <$word>"
done
echo "$note" >> "$STAND_IN_CALLS"
if [ "${{STAND_IN_FAILS:-}}" = {name} ]; then
    echo "the stand-in for {name} fails" >&2
    exit 1
fi
"""

STAND_INS = {
    "swiftc": """#!/bin/sh
# A stand-in for swiftc: it notes its arguments and writes the program that -o names.
""" + NOTE.format(name="swiftc") + """while [ $# -gt 1 ]; do
    if [ "$1" = -o ]; then
        echo "${STAND_IN_BUILD:-compiled by the stand-in}" > "$2"
    fi
    shift
done
""",
    "codesign": """#!/bin/sh
# A stand-in for codesign: it notes its arguments.
""" + NOTE.format(name="codesign"),
    "uname": """#!/bin/sh
# A stand-in for uname: a Mac with Apple silicon, or the system that STAND_IN_SYSTEM names.
case "$1" in
    -s) echo "${STAND_IN_SYSTEM:-Darwin}" ;;
    -m) echo arm64 ;;
esac
""",
}


def call(name, *words):
    """A call of a stand-in as it is noted: the name, and each argument in angle brackets."""
    return " ".join([name, *(f"<{word}>" for word in words)])


class Tools:
    """The tools of a Mac as stand-ins, in a directory that is to be the whole `PATH`.

    `swiftc` and `codesign` note every call in one file, a line each, and the one that
    STAND_IN_FAILS names fails. What `swiftc` writes as the program is the text in
    STAND_IN_BUILD, so that one build can be told from another.
    """

    def __init__(self, root):
        self.bin = root / "bin"
        self.bin.mkdir()
        self.noted = root / "calls.txt"
        for name, text in STAND_INS.items():
            (self.bin / name).write_text(text, encoding="utf-8")
            (self.bin / name).chmod(0o755)
        for name in LINKED:
            os.symlink(shutil.which(name), self.bin / name)

    def environment(self):
        return {"PATH": str(self.bin), "STAND_IN_CALLS": str(self.noted)}

    def calls(self):
        """What the stand-ins were asked, in order. The notes are then begun anew."""
        if not self.noted.exists():
            return []
        found = self.noted.read_text(encoding="utf-8").splitlines()
        self.noted.unlink()
        return found


def tree(root):
    """Every file under `root` with what it holds, by its path from there."""
    return {path.relative_to(root).as_posix(): path.read_bytes()
            for path in sorted(root.rglob("*")) if path.is_file()}


@with_a_shell
class BuildScript(unittest.TestCase):
    """`build.sh`, run as a person runs it, on a Mac made of stand-ins."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.tools = Tools(self.tmp)
        self.sources = self.tmp / "sources"
        self.sources.mkdir()
        for name in FILES:
            shutil.copy2(SOURCES / name, self.sources / name)

    def build(self, *arguments, shell=(SH,), **changes):
        done = subprocess.run([*shell, str(self.sources / "build.sh"), *arguments],
                              env=dict(self.tools.environment(), **changes), cwd=self.tmp,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              timeout=60)
        return done.returncode, done.stdout, done.stderr

    def built(self, app, identity="-"):
        """The calls that build and sign the application at `app`."""
        return [
            call("swiftc", "-O", "-swift-version", "5", "-target", "arm64-apple-macos15.0",
                 self.sources / "JobOS.swift", "-o", app / "Contents" / "MacOS" / "JobOS"),
            call("codesign", "--force", "--timestamp=none", "--options", "runtime",
                 "--entitlements", self.sources / "JobOS.entitlements", "-s", identity, app),
            call("codesign", "--verify", "--strict", app)]

    def test_without_an_argument_the_application_is_written_beside_the_script(self):
        code, out, err = self.build()
        app = self.sources / "build" / "JobOS.app"
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, f"{app}\n", "the script names what it built")
        self.assertEqual(tree(app), {
            "Contents/Info.plist": (SOURCES / "Info.plist").read_bytes(),
            "Contents/MacOS/JobOS": b"compiled by the stand-in\n"})
        self.assertEqual(self.tools.calls(), self.built(app))

    def test_the_application_is_written_into_the_directory_that_is_named(self):
        # A blank in the path: the script quotes every use of it.
        named = self.tmp / "another place"
        code, out, err = self.build(str(named))
        app = named / "JobOS.app"
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, f"{app}\n")
        self.assertEqual(sorted(tree(app)), ["Contents/Info.plist", "Contents/MacOS/JobOS"])
        self.assertEqual(self.tools.calls(), self.built(app))
        self.assertEqual(sorted(path.name for path in self.sources.iterdir()), sorted(FILES),
                         "nothing is written beside the script then")

    def test_it_builds_the_same_under_the_shells_that_stand_behind_sh(self):
        for name, shell in SHELLS:
            for arguments, app in (((), self.sources / "build" / "JobOS.app"),
                                   ((str(self.tmp / name),), self.tmp / name / "JobOS.app")):
                with self.subTest(name, arguments=arguments):
                    code, out, err = self.build(*arguments, shell=shell)
                    self.assertEqual((code, out, err), (0, f"{app}\n", ""))
                    self.assertEqual(self.tools.calls(), self.built(app))

    def test_it_is_signed_with_the_identity_that_the_environment_names(self):
        named = self.tmp / "out"
        code, _, err = self.build(str(named), JOBOS_SIGN_IDENTITY="JobOS signing")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.tools.calls(), self.built(named / "JobOS.app", "JobOS signing"))

    def test_an_identity_that_is_empty_means_the_ad_hoc_signature(self):
        named = self.tmp / "out"
        code, _, err = self.build(str(named), JOBOS_SIGN_IDENTITY="")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.tools.calls(), self.built(named / "JobOS.app"))

    def test_an_application_that_is_there_is_built_anew_as_a_whole(self):
        named = self.tmp / "out"
        self.build(str(named), STAND_IN_BUILD="the first build")
        left = named / "JobOS.app" / "Contents" / "left by the first build"
        left.write_text("", encoding="utf-8")
        code, _, err = self.build(str(named), STAND_IN_BUILD="the second build")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(tree(named / "JobOS.app"), {
            "Contents/Info.plist": (SOURCES / "Info.plist").read_bytes(),
            "Contents/MacOS/JobOS": b"the second build\n"})

    def test_on_another_system_it_refuses_and_writes_nothing(self):
        named = self.tmp / "out"
        for arguments in ((), (str(named),)):
            with self.subTest(arguments):
                code, out, err = self.build(*arguments, STAND_IN_SYSTEM="Linux")
                self.assertEqual((code, out), (2, ""))
                self.assertEqual(err, "build.sh: JobOS.app can only be built on macOS.\n")
                self.assertEqual(self.tools.calls(), [])
                self.assertFalse(named.exists())
                self.assertEqual(sorted(path.name for path in self.sources.iterdir()),
                                 sorted(FILES))

    def test_it_ends_at_the_first_tool_that_fails(self):
        named = self.tmp / "out"
        app = named / "JobOS.app"
        for fails, calls in (("swiftc", 1), ("codesign", 2)):
            with self.subTest(fails):
                code, out, err = self.build(str(named), STAND_IN_FAILS=fails)
                self.assertNotEqual(code, 0)
                self.assertEqual(out, "", "no application is named as built")
                self.assertEqual(err, f"the stand-in for {fails} fails\n")
                self.assertEqual(self.tools.calls(), self.built(app)[:calls])


ALLOWED = """#!/bin/sh
# A stand-in for the program of the helper application, on a Mac that allows everything.
echo "JobOS $*" >> "$0.calls"
if [ "$1" = state ]; then
    echo '{"microphone":"granted","screen":true}'
fi
"""


class AMac(unittest.TestCase):
    """This computer as a Mac: a temporary home for the account and for JobOS, and the two
    directories in which the helper application is looked for, both the test's own."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.own, self.of_the_mac = self.home / "Applications", self.tmp / "Applications"
        self.program = self.own / "JobOS.app" / "Contents" / "MacOS" / "JobOS"
        for patch in (
                mock.patch.dict(os.environ, {"HOME": str(self.home),
                                             "USERPROFILE": str(self.home),
                                             "JOBOS_HOME": str(self.tmp / "jobos")}),
                mock.patch.object(client_cli, "_system", lambda: "darwin"),
                mock.patch.object(macos, "app_dirs", lambda: (self.own, self.of_the_mac))):
            patch.start()
            self.addCleanup(patch.stop)

    def client(self, *words):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["client", *words])
        return code, out.getvalue(), err.getvalue()


class CheckAndAllow(AMac):
    """What `jobos client check` and `jobos client allow` say about the application."""

    def checked(self):
        """The line of `jobos client check` about the helper application."""
        with mock.patch.object(programs, "find", lambda name, platform=None: None):
            _, out, _ = self.client("check")
        [line] = [line for line in out.splitlines() if "the helper application" in line]
        return line

    def test_check_names_the_place_where_the_application_is_or_is_missing(self):
        self.assertTrue(self.checked().startswith(
            f"missing  the helper application: it is not at {self.program}; "))
        self.program.parent.mkdir(parents=True)
        self.program.touch()
        self.assertEqual(self.checked(), f"ok       the helper application: {self.program}")

    def test_allow_says_where_the_application_is_missing(self):
        code, out, err = self.client("allow")
        self.assertEqual((code, out), (1, ""))
        self.assertTrue(err.startswith(
            f"jobos: the helper application is not at {self.program}. "), err)

    @with_a_shell
    def test_allow_asks_through_the_application_that_is_found(self):
        self.program.parent.mkdir(parents=True)
        self.program.write_text(ALLOWED, encoding="utf-8")
        self.program.chmod(0o755)
        code, out, err = self.client("allow")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("macOS allows the screen, the sound the Mac plays and the microphone.",
                      out)
        self.assertEqual(self.program.with_name("JobOS.calls").read_text(encoding="utf-8"),
                         "JobOS \nJobOS state\n", "asked, and then asked what is allowed")


if __name__ == "__main__":
    unittest.main()
