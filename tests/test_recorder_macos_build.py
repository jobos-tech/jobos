"""The helper application for macOS, built with stand-ins for the Mac's own tools.

No test here compiles anything or needs a Mac. `swiftc`, `codesign` and `uname` are small
scripts in a temporary directory, which is the whole `PATH` while a build runs, beside links
to the few programs of the system that the build script uses. The script runs on a copy of
the application's sources, so that nothing is written into the repository, and the command
`jobos client helper build` runs for an account whose home is a temporary directory. So does
the step of `jobos setup` that offers the build. The command signs ad hoc here, as
`JOBOS_SIGN_IDENTITY` asks it to; the certificate of a Mac is the subject of
`tests.test_macos_sign_build`.
"""

import contextlib
import fnmatch
import io
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from jobos import cli, programs, setup
from jobos.client import cli as client_cli
from jobos.client.recorder import macos, macos_build, needs, supervisor

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ROOT / "jobos" / "client" / "recorder" / "macos_app"
FILES = ("main.swift", "Browsers.swift", "Calls.swift", "Events.swift", "Face.swift", "Front.swift",
         "Log.swift", "Menu.swift", "Titles.swift", "Info.plist", "JobOS.entitlements",
         "JobOS.icns", "build.sh")
SWIFT = tuple(sorted(name for name in FILES if name.endswith(".swift")))
"""Those of them that are compiled, in the order in which the shell names them."""

SH = shutil.which("sh")
LINKED = ("sh", "dirname", "rm", "mkdir", "cp", "env")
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
echo "{name} $1 in ${{HOME-no home}}" >> "${{STAND_IN_HOMES:-/dev/null}}"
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
# A compiler may leave a file of its own in the directory it runs in.
: > JobOS.o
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
    STAND_IN_BUILD, so that one build can be told from another. In the file that STAND_IN_HOMES
    names stands the home directory of each call.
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
        # The shell sorts `*.swift` as the language of the account does, and `SWIFT` is in the order
        # of the bytes.
        return {"PATH": str(self.bin), "STAND_IN_CALLS": str(self.noted), "LC_ALL": "C"}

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


def built(sources, app, identity="-", keychain=(), swift=SWIFT):
    """The calls that build the application at `app` from the files `swift` of `sources` and sign
    it."""
    return [
        call("swiftc", "-O", "-swift-version", "5", "-target", "arm64-apple-macos15.0",
             *(sources / name for name in swift), "-o", app / "Contents" / "MacOS" / "JobOS"),
        call("codesign", "--force", "--timestamp=none", "--options", "runtime",
             "--entitlements", sources / "JobOS.entitlements", *keychain, "-s", identity, app),
        call("codesign", "--verify", "--strict", app)]


class Sources(unittest.TestCase):
    """The files that the application is built from, as the package holds and ships them."""

    def test_the_package_holds_the_files(self):
        self.assertEqual(sorted(macos_build.SOURCES), sorted(FILES))
        for name in FILES:
            with self.subTest(name):
                self.assertTrue((SOURCES / name).read_bytes())
                self.assertEqual(macos_build.source(name).read_bytes(),
                                 (SOURCES / name).read_bytes())

    def test_their_directory_holds_nothing_else_and_is_no_package_of_its_own(self):
        held = sorted(path.name for path in SOURCES.iterdir()
                      if path.is_file() and not path.name.startswith("."))
        self.assertEqual(held, sorted(FILES))

    def test_the_project_ships_them_with_the_package(self):
        project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        setuptools = project["tool"]["setuptools"]
        shipped = setuptools["package-data"]["jobos.client.recorder"]
        for name in FILES:
            with self.subTest(name):
                self.assertTrue(any(fnmatch.fnmatchcase(f"macos_app/{name}", pattern)
                                    for pattern in shipped), shipped)
        # Data is shipped with a package that is itself shipped.
        self.assertTrue((SOURCES.parent / "__init__.py").is_file())
        self.assertTrue(any(fnmatch.fnmatchcase("jobos.client.recorder", pattern)
                            for pattern in setuptools["packages"]["find"]["include"]))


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
        return built(self.sources, app, identity)

    def test_without_an_argument_the_application_is_written_beside_the_script(self):
        code, out, err = self.build()
        app = self.sources / "build" / "JobOS.app"
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, f"{app}\n", "the script names what it built")
        self.assertEqual(tree(app), {
            "Contents/Info.plist": (SOURCES / "Info.plist").read_bytes(),
            "Contents/Resources/JobOS.icns": (SOURCES / "JobOS.icns").read_bytes(),
            "Contents/MacOS/JobOS": b"compiled by the stand-in\n"})
        self.assertEqual(self.tools.calls(), self.built(app))

    def test_the_application_is_written_into_the_directory_that_is_named(self):
        # A blank in the path: the script quotes every use of it.
        named = self.tmp / "another place"
        code, out, err = self.build(str(named))
        app = named / "JobOS.app"
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, f"{app}\n")
        self.assertEqual(sorted(tree(app)), ["Contents/Info.plist", "Contents/MacOS/JobOS",
                                             "Contents/Resources/JobOS.icns"])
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

    def test_the_keychain_file_that_the_identity_is_in_is_named_to_codesign(self):
        named, sha1 = self.tmp / "out", "0123456789ABCDEF" * 2 + "01234567"
        for name, shell in SHELLS:
            for file in ("/a place/with \"two\"  blanks.keychain-db", ""):
                with self.subTest(name, file=file):
                    code, _, err = self.build(str(named), shell=shell, JOBOS_SIGN_IDENTITY=sha1,
                                              JOBOS_SIGN_KEYCHAIN=file)
                    self.assertEqual((code, err), (0, ""))
                    self.assertEqual(self.tools.calls(), built(
                        self.sources, named / "JobOS.app", sha1,
                        ("--keychain", file) if file else ()))

    def test_the_home_directory_that_is_named_is_that_of_the_signing_alone(self):
        """`codesign` looks into the list of keychains there, and nothing else needs it."""
        noted = self.tmp / "homes.txt"
        for name, shell in SHELLS:
            for own in ("/a place/with \"two\"  blanks", ""):
                for account in ({"HOME": "/the account's"}, {}):
                    with self.subTest(name, own=own, account=account):
                        code, _, err = self.build(str(self.tmp / "out"), shell=shell, **account,
                                                  JOBOS_SIGN_HOME=own, STAND_IN_HOMES=str(noted))
                        self.assertEqual((code, err), (0, ""))
                        theirs = account.get("HOME", "no home")
                        self.assertEqual(noted.read_text(encoding="utf-8").splitlines(), [
                            f"swiftc -O in {theirs}", f"codesign --force in {own or theirs}",
                            f"codesign --verify in {theirs}"])
                        noted.unlink()

    def test_every_swift_file_beside_the_script_is_compiled_into_the_one_program(self):
        named = self.tmp / "out"
        for name in ("Another.swift", "notes.txt"):
            (self.sources / name).write_text("of the second file", encoding="utf-8")
        code, _, err = self.build(str(named))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.tools.calls(), built(self.sources, named / "JobOS.app",
                                                   swift=("Another.swift", *SWIFT)))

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
            "Contents/Resources/JobOS.icns": (SOURCES / "JobOS.icns").read_bytes(),
            "Contents/MacOS/JobOS": b"the second build\n"})

    def test_the_picture_is_in_the_application_before_it_is_signed(self):
        """macOS refuses an application to which something was added behind its signature."""
        named = self.tmp / "out"
        code, _, _ = self.build(str(named), STAND_IN_FAILS="codesign")
        self.assertNotEqual(code, 0)
        self.assertIn("Contents/Resources/JobOS.icns", tree(named / "JobOS.app"))
        name = plistlib.loads((SOURCES / "Info.plist").read_bytes())["CFBundleIconFile"]
        self.assertTrue((named / "JobOS.app" / "Contents" / "Resources" / f"{name}.icns").exists())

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
# A stand-in for the program of the helper application, on a Mac whose person allows everything
# once they are asked.
echo "JobOS $*" >> "$0.calls"
if [ "$1" != state ]; then
    touch "$0.asked"
elif [ -e "$0.asked" ]; then
    echo '{"microphone":"granted","screen":true}'
else
    echo '{"microphone":"unknown","screen":false}'
fi
"""


OPEN = """#!/bin/sh
# A stand-in for `open` of macOS: it runs the program of the application that it is given, with
# the words after --args, and writes what the program prints into the file after -o.
answer=/dev/null
while [ $# -gt 0 ] && [ "$1" != --args ]; do
    case "$1" in
        -o) answer=$2; shift ;;
        -*) ;;
        *) app=$1 ;;
    esac
    shift
done
[ $# = 0 ] || shift
exec "$app/Contents/MacOS/JobOS" "$@" >> "$answer"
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
                mock.patch.object(client_cli, "_at_a_terminal", lambda: True),
                mock.patch.object(macos, "app_dirs", lambda: (self.own, self.of_the_mac))):
            patch.start()
            self.addCleanup(patch.stop)

    def client(self, *words):
        """Run `jobos client ...` as the person would, in their home directory."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.chdir(self.home), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            code = cli.main(["client", *words])
        return code, out.getvalue(), err.getvalue()

    def checked(self):
        """The line of `jobos client check` about the helper application."""
        with mock.patch.object(programs, "find", lambda name, platform=None, path=None: None):
            _, out, _ = self.client("check")
        [line] = [line for line in out.splitlines() if "the helper application" in line]
        return line


class CheckAndAllow(AMac):
    """What `jobos client check` and `jobos client allow` say about the application."""

    def test_check_names_the_place_where_the_application_is_or_is_missing(self):
        self.assertEqual(self.checked(),
                         f"missing  the helper application: it is not at {self.program}; "
                         "build it with `jobos client helper build`")
        self.program.parent.mkdir(parents=True)
        self.program.touch()
        self.assertEqual(self.checked(), f"ok       the helper application: {self.program}")

    def test_allow_names_the_command_that_builds_the_missing_application(self):
        code, out, err = self.client("allow")
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(err, f"jobos: the helper application is not at {self.program}. "
                              "Build it with `jobos client helper build`.\n")

    @with_a_shell
    def test_allow_asks_through_the_application_that_is_found(self):
        self.program.parent.mkdir(parents=True)
        self.program.write_text(ALLOWED, encoding="utf-8")
        self.program.chmod(0o755)
        opens = self.tmp / "opens"
        opens.mkdir()
        (opens / "open").write_text(OPEN, encoding="utf-8")
        (opens / "open").chmod(0o755)
        with mock.patch.dict(os.environ, {
                "PATH": os.pathsep.join((str(opens), os.environ["PATH"]))}):
            code, out, err = self.client("allow")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("macOS lets JobOS record the screen, the sound the Mac plays and the "
                      "microphone.", out)
        self.assertEqual(self.program.with_name("JobOS.calls").read_text(encoding="utf-8"),
                         "JobOS state\nJobOS \nJobOS state\n",
                         "asked, and then asked what is allowed")


class WithoutBuilding(AMac):
    """What `jobos client helper` does where it builds nothing."""

    def test_on_another_system_there_is_nothing_to_build(self):
        self.assertEqual(macos_build._system(), sys.platform)
        for system in ("linux", "win32"):
            for words in ((), ("--to", str(self.home / "elsewhere"))):
                with self.subTest(system, words=words), \
                        mock.patch.object(macos_build, "_system", lambda: system):
                    code, out, err = self.client("helper", "build", *words)
                    self.assertEqual((code, out, err), (
                        0, "Nothing to build: the helper application is needed on macOS "
                           "only.\n", ""))
        self.assertEqual(list(self.home.iterdir()), [])

    def test_helper_takes_the_one_command_build(self):
        for words in (("helper",), ("helper", "sign"), ("helper", "build", "more")):
            with self.subTest(words), self.assertRaises(SystemExit) as left:
                self.client(*words)
            self.assertEqual(left.exception.code, 2)

    def test_an_application_that_cannot_be_put_in_place_leaves_the_one_that_is_there(self):
        target = self.home / "JobOS.app"
        target.mkdir()
        (target / "the one that is there").touch()
        with self.assertRaises(OSError):
            macos_build._put(self.home / "never built", target, self.home / "aside")
        self.assertEqual(tree(self.home), {"JobOS.app/the one that is there": b""})
        self.assertEqual([path.name for path in self.home.iterdir()], ["JobOS.app"])


BUILT = """Building the JobOS helper application. This takes about a minute.
The helper application is at {app}.
{more}`jobos client allow` has macOS ask whether it may use the screen and the microphone.
"""
NOT_BUILT = "jobos: the helper application was not built: its build script ended with status 1."


@with_a_shell
class AMacWithTools(AMac):
    """A Mac whose tools are the stand-ins, and whose `PATH` holds nothing else."""

    def setUp(self):
        super().setUp()
        self.tools = Tools(self.tmp)
        os.environ.update(self.tools.environment(), JOBOS_SIGN_IDENTITY="-")
        for name in ("STAND_IN_FAILS", "STAND_IN_BUILD", "STAND_IN_SYSTEM"):
            os.environ.pop(name, None)
        # The system's directory for temporary files is the test's too, so that it can be
        # seen that the build keeps out of it.
        (self.tmp / "temporary").mkdir()
        for patch in (mock.patch.object(macos_build, "_system", lambda: "darwin"),
                      mock.patch.object(tempfile, "tempdir", str(self.tmp / "temporary"))):
            patch.start()
            self.addCleanup(patch.stop)
        self.app = self.own / "JobOS.app"

    def build(self, *words, **changes):
        """Run the command, with `changes` to the environment."""
        with mock.patch.dict(os.environ, changes):
            return self.client("helper", "build", *words)

    def fresh(self, program="compiled by the stand-in"):
        """What a directory holds in which the application was built, and nothing else."""
        return {"JobOS.app/Contents/Info.plist": (SOURCES / "Info.plist").read_bytes(),
                "JobOS.app/Contents/Resources/JobOS.icns": (SOURCES / "JobOS.icns").read_bytes(),
                "JobOS.app/Contents/MacOS/JobOS": f"{program}\n".encode()}


class Build(AMacWithTools):
    """`jobos client helper build`."""

    def outside(self):
        """All that the test's directory holds outside the account's home, but for the
        notes of the stand-ins."""
        return sorted(str(path) for path in self.tmp.rglob("*")
                      if self.home not in path.parents
                      and path not in (self.home, self.tools.noted))

    def test_it_builds_the_application_into_the_applications_directory_of_the_account(self):
        outside = self.outside()
        self.assertFalse(self.own.exists(), "a home without that directory")
        code, out, err = self.build()
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, BUILT.format(app=self.app, more=""),
                         "and nothing of what the script printed")
        self.assertEqual(tree(self.home), {f"Applications/{name}": held
                                           for name, held in self.fresh().items()})
        self.assertEqual([path.name for path in self.own.iterdir()], ["JobOS.app"],
                         "nothing is left of the build")
        calls = self.tools.calls()
        work = Path(re.fullmatch(r".* <-o> <(.+)/out/JobOS\.app/Contents/MacOS/JobOS>",
                                 calls[0]).group(1))
        self.assertEqual(work.parent, self.own, "it is built beside the place it is put at")
        self.assertEqual(calls, built(work, work / "out" / "JobOS.app"))
        self.assertEqual(self.outside(), outside, "nothing is written outside the home")

    def test_a_second_build_replaces_the_first_and_has_macos_asked_about_it(self):
        self.build(STAND_IN_BUILD="the first build")
        for number, identity in enumerate(("-", "JobOS signing")):
            with self.subTest(identity), \
                    mock.patch.object(macos_build, "_ask_anew") as asks_anew:
                (self.app / "Contents" / "left by the build before").touch()
                code, out, err = self.build(STAND_IN_BUILD=f"build {number}",
                                            JOBOS_SIGN_IDENTITY=identity)
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(out, "".join(BUILT.format(app=self.app, more="")
                                              .splitlines(keepends=True)[:2]))
                asks_anew.assert_called_once_with(self.program, client_cli._allow_macos, False)
                self.assertEqual(tree(self.own), self.fresh(f"build {number}"))
                self.assertEqual([path.name for path in self.own.iterdir()], ["JobOS.app"])

    def test_an_identity_of_the_persons_own_signs_the_build(self):
        code, out, err = self.build(JOBOS_SIGN_IDENTITY="JobOS signing")
        self.assertEqual((code, out, err), (0, BUILT.format(app=self.app, more=""), ""))
        self.assertIn("<-s> <JobOS signing> <", self.tools.calls()[1])

    def test_a_build_that_fails_shows_what_the_script_said_and_puts_nothing_in_place(self):
        for fails in ("swiftc", "codesign"):
            with self.subTest(fails):
                code, out, err = self.build(STAND_IN_FAILS=fails)
                self.assertEqual(code, 1)
                self.assertEqual(out, BUILT.splitlines(keepends=True)[0])
                self.assertEqual(err, f"the stand-in for {fails} fails\n{NOT_BUILT}\n")
                self.assertEqual(list(self.own.iterdir()), [])

    def test_a_build_that_fails_leaves_the_application_that_is_there_as_it_was(self):
        self.build(STAND_IN_BUILD="the first build")
        before = tree(self.home)
        code, _, err = self.build(STAND_IN_FAILS="codesign", STAND_IN_BUILD="the second build")
        self.assertEqual(code, 1)
        self.assertEqual(err, "the stand-in for codesign fails\n"
                              f"{NOT_BUILT} The one at {self.app} is as it was.\n")
        self.assertEqual(tree(self.home), before)
        self.assertEqual(before, {f"Applications/{name}": held
                                  for name, held in self.fresh("the first build").items()})
        self.assertEqual([path.name for path in self.own.iterdir()], ["JobOS.app"])

    def test_an_interrupted_build_leaves_the_application_that_is_there_and_nothing_else(self):
        self.build()
        before = tree(self.home)
        with mock.patch.object(macos_build.subprocess, "run", side_effect=KeyboardInterrupt):
            code, _, err = self.build()
        self.assertEqual((code, err.count("\n")), (1, 1), "one sentence")
        self.assertEqual(tree(self.home), before)
        self.assertEqual([path.name for path in self.own.iterdir()], ["JobOS.app"])

    def test_to_writes_into_the_directory_that_is_named_and_says_what_the_settings_need(self):
        settings = supervisor.settings_path()
        # A blank and a quotation mark in a name: the line for the settings is JSON.
        for named, directory in ((str(self.home / "a place" / 'the "other" apps'),
                                  self.home / "a place" / 'the "other" apps'),
                                 ("~/more", self.home / "more"),
                                 ("near", self.home / "near")):
            with self.subTest(named):
                code, out, err = self.build("--to", named)
                self.assertEqual((code, err), (0, ""))
                program = str(directory / "JobOS.app" / "Contents" / "MacOS" / "JobOS")
                self.assertEqual(out, BUILT.format(app=directory / "JobOS.app", more=(
                    "The recorder does not look there by itself. Its settings have to name "
                    f"the application as `app`, in {settings}:\n"
                    '    {"app": "%s"}\n' % program.replace('"', '\\"'))))
                self.assertEqual(tree(directory), self.fresh())
        self.assertFalse(settings.exists(), "the settings are the person's to change")
        self.assertFalse(self.own.exists())

    def test_to_a_directory_in_which_the_recorder_looks_needs_no_setting(self):
        for directory in (self.of_the_mac, self.own):
            with self.subTest(directory):
                code, out, err = self.build("--to", str(directory))
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(out, BUILT.format(app=directory / "JobOS.app", more=""))

    def test_a_place_that_cannot_be_written_to_is_named_with_what_the_system_said(self):
        taken = self.home / "a file"
        taken.write_text("no directory", encoding="utf-8")
        code, _, err = self.build("--to", str(taken))
        self.assertEqual(code, 1)
        self.assertTrue(err.startswith("jobos: the helper application could not be built at "
                                       f"{taken / 'JobOS.app'}: "), err)
        self.assertEqual(err.count("\n"), 1)
        self.assertEqual(tree(self.home), {"a file": b"no directory"})
        self.assertEqual(self.tools.calls(), [])

    def test_without_xcodes_command_line_tools_it_says_how_to_install_them(self):
        for tool in ("swiftc", "codesign"):
            with self.subTest(tool):
                away = self.tmp / "away"
                (self.tools.bin / tool).rename(away)
                try:
                    code, out, err = self.build()
                finally:
                    away.rename(self.tools.bin / tool)
                self.assertEqual((code, out), (1, ""))
                self.assertEqual(err, (
                    "jobos: the helper application is built with Xcode's command line "
                    f"tools, and `{tool}` was not found: install them with `xcode-select "
                    "--install`, then run this again.\n"))
                self.assertEqual(list(self.home.iterdir()), [], "nothing was changed")
                self.assertEqual(self.tools.calls(), [])

    def test_check_names_the_command_and_then_finds_what_it_built(self):
        self.assertIn("build it with `jobos client helper build`", self.checked())
        self.assertEqual(self.build()[0], 0)
        self.assertEqual(self.checked(), f"ok       the helper application: {self.program}")


class Person:
    """The terminal's stand-in for the setup. What is said is printed. A question is
    answered from a list, in order, by a part of the text of one choice; None presses Enter,
    and an answer may be a function that does something first and returns the answer."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.questions = []

    def interactive(self):
        return True

    def say(self, text=""):
        print(text)

    def choose(self, question, choices, default=0):
        print(question)
        self.questions.append((question, list(choices), default))
        if not self.answers:
            raise AssertionError(f"a question that nobody expected: {question}")
        answer = self.answers.pop(0)
        answer = answer() if callable(answer) else answer
        if answer is None:
            return default
        [chosen] = [index for index, choice in enumerate(choices) if answer in choice]
        return chosen


OFFER = ("Build the helper application now?", ["Yes.", "No."], 0)
WHAT_NOW = ("JobOS installs nothing itself. What now?",
            ["I have installed it: check again.", "Go on without it."], 1)


class TheSetupsOffer(AMacWithTools):
    """Step 4 of `jobos setup` on a Mac without the helper application."""

    def setUp(self):
        super().setUp()
        self.looks = 0
        self.also = []              # what else the recorder needs here
        self.found_once_built = True
        as_on_a_mac = needs._macos

        def check(cfg, system):
            """Of what a Mac is checked for, the helper application alone is real here."""
            self.assertEqual(system, "darwin")
            self.looks += 1
            self.assertLess(self.looks, 6, "the needs are checked over and over")
            [helper] = [need for need in as_on_a_mac(cfg, None) if need.what == needs.HELPER]
            if not self.found_once_built:
                helper = needs.Need(needs.HELPER, False, "it is nowhere")
            return [needs.Need("ffmpeg", True, "/usr/bin/ffmpeg"), helper, *self.also]

        patch = mock.patch.object(needs, "check", check)
        patch.start()
        self.addCleanup(patch.stop)

    def step(self, answers=(), yes=False, **changes):
        """Take the step with a person who gives `answers`: whether the setup goes on, what
        was printed and what went to the errors."""
        self.person = Person(answers)
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, changes), contextlib.chdir(self.home), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            goes_on = setup.Setup(self.person, None, job="Acme Ltd", yes=yes,
                                  system="darwin").check()
        self.assertEqual(self.person.answers, [], "every answer was asked for")
        return goes_on, out.getvalue(), err.getvalue()

    def assertInOrder(self, text, parts):
        at = 0
        for part in parts:
            found = text.find(part, at)
            self.assertNotEqual(found, -1, f"{part!r} is missing or comes too early in:\n{text}")
            at = found + len(part)

    def test_the_build_is_offered_and_what_it_built_is_found(self):
        for answer in ("Yes", None):                    # None: Enter takes the default
            with self.subTest(answer):
                shutil.rmtree(self.own, ignore_errors=True)
                self.looks = 0
                goes_on, out, err = self.step([answer])
                self.assertEqual((goes_on, err), (True, ""))
                self.assertEqual(self.person.questions, [OFFER])
                self.assertInOrder(out, [
                    f"missing  the helper application: it is not at {self.program}; build it "
                    "with `jobos client helper build`\n",
                    "1 of 2 missing.", OFFER[0],
                    "Building the JobOS helper application. This takes about a minute.\n",
                    f"The helper application is at {self.app}.\n",
                    "`jobos client allow` has macOS ask whether it may use the screen and the "
                    "microphone.\n",
                    "This computer has what the recorder needs.\n"])
                self.assertEqual(tree(self.own), self.fresh())
                self.assertEqual(self.looks, 2, "checked again after the build, and no more")

    def test_where_nobody_is_asked_the_application_is_built(self):
        goes_on, out, err = self.step(yes=True)
        self.assertEqual((goes_on, err), (True, ""))
        self.assertEqual(self.person.questions, [])
        self.assertInOrder(out, ["Building the JobOS helper application.",
                                 "This computer has what the recorder needs."])
        self.assertTrue(self.program.is_file())

    def test_a_person_who_declines_is_asked_what_now_as_for_any_missing_need(self):
        goes_on, out, err = self.step(["No", "check again", "No", "Go on without"])
        self.assertEqual((goes_on, err), (True, ""))
        self.assertEqual(self.person.questions, [OFFER, WHAT_NOW, OFFER, WHAT_NOW])
        self.assertEqual(self.tools.calls(), [], "nothing was built")
        self.assertFalse(self.own.exists())
        self.assertNotIn("has what the recorder needs", out)

    def test_a_build_that_fails_is_shown_and_the_setup_goes_on_without(self):
        goes_on, out, err = self.step(yes=True, STAND_IN_FAILS="swiftc")
        self.assertEqual(goes_on, True)
        self.assertEqual(err, f"the stand-in for swiftc fails\n{NOT_BUILT}\n")
        self.assertNotIn("has what the recorder needs", out)
        self.assertEqual(self.looks, 1, "nothing changed that a second look could find")
        self.assertEqual(list(self.own.iterdir()), [])

    def test_after_a_build_that_failed_the_person_can_have_it_built_again(self):
        def repairs_it():
            del os.environ["STAND_IN_FAILS"]
            return "check again"

        goes_on, out, err = self.step(["Yes", repairs_it, "Yes"], STAND_IN_FAILS="codesign")
        self.assertEqual(goes_on, True)
        self.assertEqual(self.person.questions, [OFFER, WHAT_NOW, OFFER])
        self.assertEqual(err, f"the stand-in for codesign fails\n{NOT_BUILT}\n")
        self.assertInOrder(out, [f"The helper application is at {self.app}.",
                                 "This computer has what the recorder needs."])
        self.assertEqual(tree(self.own), self.fresh())

    def test_a_build_that_ends_well_and_does_not_bring_it_is_not_tried_again(self):
        self.found_once_built = False
        for answers, yes in (((), True), (["Yes", "check again", "Go on without"], False)):
            with self.subTest(yes=yes):
                self.looks = 0
                goes_on, out, _ = self.step(answers, yes=yes)
                self.assertEqual(goes_on, True)
                compiled = [noted for noted in self.tools.calls() if noted.startswith("swiftc ")]
                self.assertEqual(len(compiled), 1, "one build")
                self.assertEqual(out.count("Building the JobOS helper application."), 1)
                self.assertEqual(self.person.questions, [OFFER, WHAT_NOW, WHAT_NOW][:len(answers)])

    def test_what_else_is_missing_does_not_keep_the_build_from_being_offered(self):
        self.also = [needs.Need("ffmpeg's libopus", False, "this ffmpeg lacks it")]
        goes_on, out, err = self.step(["Yes", "Go on without"])
        self.assertEqual((goes_on, err), (True, ""))
        self.assertEqual(self.person.questions, [OFFER, WHAT_NOW])
        self.assertInOrder(out, ["2 of 3 missing.", f"The helper application is at {self.app}.",
                                 "missing  ffmpeg's libopus: this ffmpeg lacks it\n",
                                 "1 of 3 missing."])
        self.assertEqual(out.count("missing  the helper application"), 1)

    def test_nothing_is_offered_where_the_application_is_not_what_is_missing(self):
        self.program.parent.mkdir(parents=True)
        self.program.touch()
        goes_on, out, _ = self.step()
        self.assertEqual((goes_on, self.person.questions), (True, []))
        self.assertIn("This computer has what the recorder needs.", out)
        self.also = [needs.Need("ffmpeg's libopus", False, "this ffmpeg lacks it")]
        goes_on, _, _ = self.step(["Go on without"])
        self.assertEqual((goes_on, self.person.questions), (True, [WHAT_NOW]))
        self.assertEqual(self.tools.calls(), [])


if __name__ == "__main__":
    unittest.main()
