"""On a Mac the recorder is asked about, and allowed, in the name of its own application.

No test here needs a Mac. The programs of macOS that the commands start are one stand-in, which
behaves about permissions as macOS 27 does:

- A question carries the name of the application that is responsible for the program that asks,
  and the answer is that application's alone. An application that macOS opened is responsible
  for itself. A program that a terminal started is the terminal's.
- What a person allowed holds for one exact build of an ad hoc signed application, and for every
  build that is signed with one certificate. For another one the entry stays in the list, switched
  on, and allows nothing: the screen is refused without a question until the entry is gone. For the
  microphone macOS asks anew by itself.
- An entry can be removed once macOS has opened the application, and not before.
- `open -o` writes at the end of a file that is there.
- A keychain is a file with a password. A program that wants something of a locked one has macOS ask
  the person for that password, and so has one that wants a key which it was not given. An unlocking
  with a wrong password, or of a file that is gone or damaged, asks nothing and fails at once.
- `security -i` reads its commands from the standard input, and ends with the status of the last.

The stand-in's programs are the whole `PATH` while a test runs, beside links to the few programs
of the system that the build script uses. The account's home is a temporary directory.
"""

import contextlib
import io
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import warnings
from pathlib import Path
from unittest import mock

from jobos import cli, paths, update
from jobos.client import cli as client_cli
from jobos.client import describe, icon_menu, leave_out, pairing, private_mac
from jobos.client.recorder import gnome_extension, macos, macos_build, macos_sign
from tests import forked, reader_chrome, test_page_browser
from tests import test_client_describe as described
from tests import test_setup as first_runs
from tests.documents import flat

ROOT = Path(__file__).resolve().parents[1]

APPLICATION, TERMINAL = "JobOS", "Terminal"
"""The names in macOS's questions: that of the application, and that of the terminal in which
the person types a command."""

LINKED = ("sh", "dirname", "rm", "mkdir", "cp", "env")
"""The programs of the system that the build script uses besides the Mac's tools."""

PROGRAMS = ("open", "tccutil", "defaults", "codesign", "xcode-select", "swiftc", "security",
            "openssl")
"""The programs of macOS that the stand-in takes the place of. `uname` is one more."""

MICROPHONE_REFUSED = (
    "macOS lets JobOS record the screen and the sound the Mac plays. The microphone is not "
    "allowed, so your own voice is not recorded. macOS does not ask about it again: turn JobOS on "
    "in System Settings, under Privacy & Security, Microphone. Choose Later where macOS then "
    "offers to quit JobOS and to open it again, because that switch is all it takes: within half "
    "a minute your voice is recorded as well.")
"""The last words of a command where macOS allows the screen and has the microphone on no."""

WAITS = ("JobOS waits for your answers, for five minutes at most. macOS does not tell it when you "
         "choose Deny for the screen: press Ctrl-C here then, and {}.")
"""What stands below macOS's questions where somebody is waited for. The braces are for what comes
after the wait."""

BOTH = f"{client_cli.MACOS_MICROPHONE}, {client_cli.MACOS_SCREEN}"
"""Both questions of macOS, in the order in which they come."""

NOT_ASKED = (
    "macOS does not ask about the microphone again after a Don't Allow. So that your voice is "
    "recorded as well, turn JobOS on in System Settings, under Privacy & Security, Microphone, and "
    "choose Later where macOS then offers to quit JobOS")
"""What stands behind the question about the screen where the microphone was refused."""

GOES_ON = (
    "To allow the screen, run `jobos client allow` at the Mac. macOS asks about it only once: "
    "after a Deny that command opens the list in which you turn JobOS on, in System Settings under "
    "Privacy & Security, Screen & System Audio Recording.")
"""What stands behind a wait that ended without the permission for the screen."""

NO_RESTART = (
    "Do not restart the Mac before macOS has been answered: a restart while it asks about the "
    "microphone counts as Don't Allow, and it does not ask about that again.")

WINDOWS = {"is requesting to bypass the system private window picker": "Allow",
           "may not be able to record the contents of your screen until it is quit": "Later"}
"""What macOS 27 says of the application in the two windows that follow the password, each with the
button to press there. The first has another one that reads as the step before did (Open System
Settings), so whoever goes by the order of the windows presses that."""


def buttons(text):
    """The button that `text` names for each of these windows: the first one behind its words."""
    found = {says: re.search(r"\bchoose (\w+)", text.partition(says)[2]) for says in WINDOWS}
    return {says: name and name[1] for says, name in found.items()}
"""The end of whatever a command says while a question of macOS can stand on the screen."""

on_a_stand_in_mac = unittest.skipUnless(
    os.name == "posix" and all(shutil.which(name) for name in LINKED),
    "shell scripts stand in for the programs of macOS")

MAC = r'''"""Stand-ins for the programs of macOS, and for the program of the application.

The first word says which program is meant. What macOS would keep is in the file that
STAND_IN_MAC names:

    calls       every call of a program, in order
    asked       every question that was shown: the name in it, and what it was about
    screen      for each name that macOS has an entry for: the code it holds for, its switch
    microphone  the same for the microphone
    noted       whether the application has noted for itself that it has asked before
    known       whether macOS has opened the application, and so knows its identifier
    tools       whether Apple's command line tools are installed
    allows      which of the two the person allows when asked
    told        every command that `security` was given on its standard input
    open        the keychain files that are open. A login locks them all
    home        the account's home directory
    listed      the account's own list of keychains. That of another home is in a file there
    default     its default one, or none, as a list
    set         how often one of these two was set
    mute        whether `security` writes no list into another home directory
    newer       whether `codesign` finds a certificate in the file that `--keychain` names, as on
                macOS 27. That of macOS 15 and 26 finds it only where the list of the home directory
                that it was started with has the file
    mild        whether `security -i` ends well whatever became of its commands
    shuts       whether a keychain is locked once it was made
    adopts      whether macOS puts a new keychain into the list, and takes it for the default one
                where there is none
    clings      whether macOS then keeps it there, whatever the list is set to
    refuses     the certificates that `codesign` does not sign with
    sessions    the sessions of the programs that work with keychains
    made        how many certificates were made
"""
import json
import os
import re
import signal
import sys
import time
from pathlib import Path

# What only some of the programs need is imported by them: the build script starts three of these,
# each as a Python of its own.

FILE = Path(os.environ["STAND_IN_MAC"])
tool, words = sys.argv[1], sys.argv[2:]
mac = json.loads(FILE.read_text())
IDENTIFIER = "tech.jobos.recorder"
HOME = os.environ.get("HOME", "")
PREFERENCES = Path(HOME, "Library", "Preferences", "com.apple.security.plist")


def end(status=0, said="", complaint=""):
    FILE.write_text(json.dumps(mac))
    if said:
        print(said)
    if complaint:
        print(complaint, file=sys.stderr)
    sys.exit(status)


def code(program):
    """What macOS goes by for an application: the certificate that has signed it, and of an ad hoc
    signature the code hash of its program."""
    import hashlib
    signed = Path(program).parents[1] / "certificate"
    return (signed.read_text() if signed.is_file() else
            hashlib.sha1(Path(program).read_bytes()).hexdigest())


def keychain(path):
    """What a keychain file holds. None where there is no file, and for one that is damaged."""
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None


def lists():
    """The list of keychains and the default one of the home directory that the program was started
    with: the account's own, or those of another home."""
    if HOME == mac["home"]:
        return mac
    try:
        return json.loads(PREFERENCES.read_text())
    except (OSError, ValueError):
        return {"listed": [], "default": []}


def stand():
    """Not end by itself, and say that it has begun."""
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    FILE.write_text(json.dumps(mac))
    FILE.with_name("begun").touch()
    time.sleep(120)


def wants(who, what):
    """Have macOS ask the person for the password of a keychain. Nobody knows it."""
    mac["asked"].append([who, what])


def security(words):
    """One command of `security`: its status, what it prints and what it complains of."""
    name, given, rest = words[0], {}, []
    words = words[1:]
    while words:
        word = words.pop(0)
        if word in ("-p", "-P", "-k", "-S", "-T", "-d"):
            given[word] = words.pop(0)
        elif word.startswith("-"):
            given[word] = True
        else:
            rest.append(word)
    if f"security {name}" in mac["fails"]:
        return 1, "", f"security: the stand-in for {name} fails"
    if name in ("list-keychains", "default-keychain"):
        which = {"list-keychains": "listed", "default-keychain": "default"}[name]
        if "-s" in given and HOME == mac["home"]:
            mac["set"] += 1
            mac[which] = rest if not mac["clings"] else mac[which]
            return 0, "", ""
        if "-s" in given:
            # Where it cannot write, as in a home without the directory, it says nothing of it.
            if PREFERENCES.parent.is_dir() and not mac["mute"]:
                PREFERENCES.write_text(json.dumps(
                    {**lists(), which: [os.path.realpath(path) for path in rest]}))
            return 0, "", ""
        if which == "default" and not lists()["default"]:
            return 1, "", f"security: {name}: A default keychain could not be found."
        return 0, "\n".join(f'    "{path}"' for path in lists()[which]), ""
    path = given["-k"] if name == "import" else rest[0]
    held = keychain(path)
    if name == "create-keychain":
        if os.path.lexists(path):
            return 48, "", f"security: {name} {path}: A keychain with the same name already exists."
        Path(path).write_text(json.dumps(
            {"password": given["-p"], "identities": [], "locks itself": True}))
        if not mac["shuts"]:
            mac["open"].append(path)
        if mac["adopts"]:
            mac["listed"].insert(0, path)
            mac["default"] = mac["default"] or [path]
        return 0, "", ""
    if held is None:
        return 50, "", f"security: {name} {path}: The specified keychain could not be found."
    if name == "unlock-keychain":
        if given["-p"] != held["password"]:
            return 51, "", (f"security: {name} {path}: The user name or passphrase you entered is "
                            "not correct.")
        mac["open"].append(path)
        return 0, "", ""
    if name == "delete-keychain":
        try:
            os.unlink(path)
        except OSError as error:
            return 1, "", f"security: {name} {path}: {error.strerror}"
        for which in ("open", "listed", "default"):
            mac[which] = [one for one in mac[which] if one != path]
        return 0, "", ""
    if name == "find-identity":
        # Nobody trusts these certificates, so with -v none of them is shown.
        shown = [] if "-v" in given else [one for one in held["identities"]
                                          if "codeSigning" in one["for"]]
        lines = [f'  {number}) {one["sha1"]} "{one["name"]}" (CSSMERR_TP_NOT_TRUSTED)'
                 for number, one in enumerate(shown, 1)]
        return 0, "\n".join(["", "Policy: Code Signing", "  Matching identities", *lines,
                             f"     {len(shown)} identities found", "",
                             "  Valid identities only", "     0 valid identities found"]), ""
    if path not in mac["open"]:
        wants("security", "the password of the keychain")
        return 36, "", f"security: {name} {path}: User interaction is not allowed."
    if name == "set-keychain-settings":
        held["locks itself"] = bool(given)
    elif name == "import":
        key = json.loads(Path(rest[0]).read_text())
        if key.pop("password") != given["-P"]:
            return 1, "", f"security: {name}: MAC verification failed during PKCS12 import"
        held["identities"].append({**key, "program": given["-T"], "partitions": []})
    elif name == "set-key-partition-list":
        if given["-k"] != held["password"]:
            return 51, "", f"security: {name}: The passphrase you entered is not correct."
        for one in held["identities"]:
            one["partitions"] = given["-S"].split(",")
    else:
        return 2, "", f"security: no stand-in for {name}"
    Path(path).write_text(json.dumps(held))
    return 0, "1 identity imported." if name == "import" else "", ""


if tool != "JobOS":
    mac["calls"].append([tool, *words])
    if tool in ("security", "openssl", "codesign"):
        mac["sessions"].append(os.getsid(0))
    if tool in mac["fails"]:
        end(1, complaint=f"the stand-in for {tool} fails")
    if tool in mac["stands"] and "state" not in words:
        stand()

if tool == "JobOS":
    program, words = words[0], words[1:]
    # Whom macOS holds responsible: the application itself where macOS opened it.
    name = os.environ.get("STAND_IN_OPENED", "Terminal")
    build = code(program) if name == "JobOS" else "the terminal"
    mac["calls"].append(["JobOS", name, *words])

    def entry(about):
        """What macOS keeps for this name, where it holds for this build."""
        kept = mac[about].get(name)
        return kept if kept and kept["code"] == build else None

    def allowed(about):
        return bool(entry(about) and entry(about)["on"])

    def ask(about):
        mac["asked"].append([name, about])
        mac[about][name] = {"code": build, "on": about in mac["allows"]}

    if words == ["state"]:
        microphone = entry("microphone")
        end(0, json.dumps({
            "microphone": "unknown" if not microphone else
                          "granted" if microphone["on"] else "denied",
            "screen": allowed("screen")}))
    if words and not words[0].startswith("-"):
        end(2, complaint="usage: JobOS")
    if entry("microphone") is None:
        ask("microphone")
    if not allowed("screen"):
        kept = mac["screen"].get(name)
        if mac["noted"]:
            # The application has asked before, so it opens System Settings by itself, and
            # has macOS ask after that.
            mac["asked"].append([name, "System Settings"])
        if kept is None:
            ask("screen")
        elif not kept["on"] and "screen" in mac["allows"]:
            kept["on"] = True       # in System Settings
        mac["noted"] = True
    end(0 if allowed("screen") else 6)

if tool == "open":
    options, answer = [], None
    while words and words[0].startswith("-"):
        options.append(words.pop(0))
        if options[-1] == "-o":
            answer = words.pop(0)
    bundle, words = words[0], words[2:] if words[1:2] == ["--args"] else []
    if not bundle.endswith(".app"):
        # macOS opens a plain program in Terminal, and everything it does is Terminal's.
        mac["asked"].append(["Terminal", "whatever the program does"])
        end()
    program = Path(bundle, "Contents", "MacOS", "JobOS")
    if not program.is_file():
        end(1, complaint=f"The file {bundle} does not exist.")
    if "-n" not in options or ("-W" not in options and words):
        end(1, complaint="this stand-in only opens a new instance that is waited for, or one that "
                         "is given no word and asks by itself")
    mac["known"] = True
    FILE.write_text(json.dumps(mac))
    import subprocess
    with open(answer or os.devnull, "a") as out:
        subprocess.run([str(program), *words], env=dict(os.environ, STAND_IN_OPENED="JobOS"),
                       stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.DEVNULL)
    # `open` says this of a program that ended at once, and ends well whatever became of it.
    print("Unable to block on application (GetProcessPID() returned 18446744073709551016)",
          file=sys.stderr)
    sys.exit(0)
if tool == "xcode-select" and words == ["-p"]:
    if not mac["tools"]:
        end(2, complaint="xcode-select: error: Unable to get active developer directory.")
    end(0, "/Library/Developer/CommandLineTools")
if tool in ("swiftc", "codesign") and not mac["tools"]:
    # Every Mac has programs of these names. Without the tools they open Apple's dialog.
    mac["asked"].append(["Apple", "the command line tools"])
    end(1, complaint="xcode-select: note: No developer tools were found, requesting install.")
if tool == "swiftc":
    # What is compiled is the program of a stand-in application, with the text in
    # STAND_IN_BUILD in it, so that one build can be told from another.
    program = words[words.index("-o") + 1]
    fake = f"'{sys.executable}' -I -S '{__file__}' JobOS"
    build = os.environ.get("STAND_IN_BUILD", "the first build")
    Path(program).write_text(f'#!/bin/sh\n# {build}\nexec {fake} "$0" "$@"\n')
    Path(program).chmod(0o755)
    end()
if tool == "security" and words == ["-i"]:
    if "security -i" in mac["fails"]:
        end(1)
    import shlex
    status = 0
    for line in sys.stdin:
        mac["told"].append(line)
        status, said, complaint = security(shlex.split(line))
        if f"security {line.split()[0]}" in mac["stands"]:
            stand()
        print(said, end="")
        if status:
            print(complaint, f"{line.split()[0]}: returned {status}", sep="\n", file=sys.stderr)
    end(0 if mac["mild"] else status)
if tool == "security":
    done = security(words)
    if f"security {words[0]}" in mac["stands"]:
        stand()
    end(*done)
if tool == "openssl":
    def after(option):
        return Path(words[words.index(option) + 1].removeprefix("file:"))

    if words[0] == "req":
        import hashlib
        mac["made"] += 1
        wanted = after("-config").read_text()
        after("-keyout").write_text(f"the key of certificate {mac['made']}")
        after("-out").write_text(json.dumps({
            "sha1": hashlib.sha1(f"certificate {mac['made']}".encode()).hexdigest().upper(),
            "name": re.search("CN = (.*)", wanted)[1], "days": int(str(after("-days"))),
            "for": re.search("extendedKeyUsage = (.*)", wanted)[1]}))
    else:
        after("-inkey").read_text()
        after("-out").write_text(json.dumps({**json.loads(after("-in").read_text()),
                                             "password": after("-passout").read_text()}))
    end()
if tool == "codesign" and words[0] == "--force":
    # A signature with a certificate is one file more in the bundle.
    identity, signed = words[words.index("-s") + 1], Path(words[-1])
    if "--keychain" in words:
        path = words[words.index("--keychain") + 1]
        found = [one for one in (keychain(path) or {"identities": []})["identities"]
                 if one["sha1"] == identity
                 and (mac["newer"] or os.path.realpath(path) in lists()["listed"])]
        if not found or identity in mac["refuses"]:
            end(1, complaint=f"{identity}: no identity found")
        if path not in mac["open"] or "codesign:" not in found[0]["partitions"] \
                or found[0]["program"] != "/usr/bin/codesign":
            wants("codesign", "the password of the keychain")
            end(1, complaint=f"{signed}: replacing existing signature\n"
                             f"{signed}: errSecInternalComponent")
        identity = identity.lower()     # as macOS writes it into what it goes by
    if identity != "-" and signed.is_dir():
        Path(signed, "Contents", "certificate").write_text(identity)
    end()
if tool == "codesign" and words[0] == "--verify":
    end()
if tool == "codesign" and words[:2] == ["-d", "-r-"]:
    # What a signature is held to: the certificate, or the one build that was signed ad hoc.
    program = Path(words[2], "Contents", "MacOS", "JobOS")
    if not program.is_file():
        end(1, complaint=f"{words[2]}: code object is not signed at all")
    end(0, f'designated => identifier "{IDENTIFIER}" and certificate leaf = H"{code(program)}"'
        if Path(words[2], "Contents", "certificate").is_file()
        else f'# designated => cdhash H"{code(program)}"', f"Executable={program}")
if tool == "tccutil" and words[0] == "reset":
    # macOS knows the identifier of an application once it has opened it.
    if words[2] != IDENTIFIER or not mac["known"]:
        end(64, complaint=f'tccutil: No such bundle identifier "{words[2]}"')
    kept = {"ScreenCapture": "screen", "Microphone": "microphone", "Accessibility": "titles",
            "AccessibilityPerTarget": "titles of one application"}
    mac.setdefault(kept[words[1]], {}).pop("JobOS", None)
    end(0, f"Successfully reset {words[1]} approval status for {words[2]}")
if tool == "defaults" and words == ["delete", IDENTIFIER, "asked"]:
    if not mac["noted"]:
        end(1, complaint=f"Could not find key 'asked' in domain '{IDENTIFIER}'.")
    mac["noted"] = False
    end()
end(2, complaint=f"no stand-in for {tool} {words}")
'''


class Mac:
    """The stand-in Mac: its programs in a directory that is to be the whole `PATH`, and what
    it keeps about permissions, which a test reads and changes as `kept`. The account's home
    directory is `home`."""

    def __init__(self, root, home):
        self.root, self.bin = root, root / "bin"
        self.bin.mkdir()
        self.file, self.fake = root / "mac.json", root / "mac.py"
        self.fake.write_text(MAC, encoding="utf-8")
        login = [str(root / "Library" / "Keychains" / "login.keychain-db")]
        self.put({"calls": [], "asked": [], "screen": {}, "microphone": {}, "noted": False,
                  "known": False, "tools": True, "allows": ["microphone", "screen"],
                  "fails": [], "stands": [], "told": [], "open": [], "home": str(home),
                  "listed": login, "default": login, "set": 0, "mute": False, "newer": False,
                  "mild": False,
                  "shuts": False, "adopts": False, "clings": False,
                  "refuses": [], "sessions": [], "made": 0})
        for name in PROGRAMS:
            self.script(self.bin / name, name)
        # The build script asks this one twice, and it needs nothing of the Mac.
        (self.bin / "uname").write_text(
            '#!/bin/sh\ncase "$*" in -s) echo Darwin ;; -m) echo arm64 ;; *) exit 2 ;; esac\n',
            encoding="utf-8")
        (self.bin / "uname").chmod(0o755)
        for name in LINKED:
            os.symlink(shutil.which(name), self.bin / name)

    def script(self, path, name, *words, more=""):
        """Write a program that hands its words to the stand-in."""
        fixed = " ".join(f"'{word}'" for word in (sys.executable, "-I", "-S", self.fake, name,
                                                  *words))
        path.write_text(f'#!/bin/sh\n{more}exec {fixed} "$@"\n', encoding="utf-8")
        path.chmod(0o755)

    def install(self, bundle):
        """The application at `bundle`, as the build leaves it. Returns its program."""
        program = bundle / "Contents" / "MacOS" / "JobOS"
        program.parent.mkdir(parents=True, exist_ok=True)
        self.script(program, "JobOS", more="# the first build\n")
        program.write_text(program.read_text(encoding="utf-8").replace('"$@"', '"$0" "$@"'),
                           encoding="utf-8")
        return program

    def environment(self):
        return {"PATH": str(self.bin), "STAND_IN_MAC": str(self.file)}

    @property
    def kept(self):
        return json.loads(self.file.read_text(encoding="utf-8"))

    def put(self, kept):
        self.file.write_text(json.dumps(kept), encoding="utf-8")

    def change(self, **changes):
        self.put({**self.kept, **changes})

    def calls(self, name):
        """The calls of the program `name` so far, without its name."""
        return [words for tool, *words in self.kept["calls"] if tool == name]

    @contextlib.contextmanager
    def standing(self, name):
        """The program `name` does not end where JobOS gives it a time. That is over here as soon as
        the program has begun, and the time of the others is as JobOS gives it: a slow computer
        needs it. The build script gives none, and the program ends there: the moment is over by
        then. One command of `security`, such as `security import`, has done its work by the time
        that it stands still, so it is told what JobOS tells it."""
        run, begun = subprocess.run, self.file.with_name("begun")
        program, _, command = name.partition(" ")

        def hurries(words, **options):
            told = options.get("input") or ""
            if words[0] != program or "timeout" not in options or \
                    not (command in words or told.startswith(command)):
                return run(words, **options)
            seconds, told = options.pop("timeout"), options.pop("input", None)
            if options.pop("capture_output", False):
                options.update(stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            if told is not None:
                options["stdin"] = subprocess.PIPE
            begun.unlink(missing_ok=True)
            self.change(stands=[name])
            try:
                with subprocess.Popen(words, **options) as standing:
                    if told is not None:
                        standing.stdin.write(told)
                        standing.stdin.close()
                    while not begun.exists() and standing.poll() is None:
                        time.sleep(0.002)
                    standing.kill()
                raise subprocess.TimeoutExpired(words, seconds)
            finally:
                self.change(stands=[])

        with mock.patch.object(subprocess, "run", hurries):
            yield


@contextlib.contextmanager
def a_failure(test):
    """Make a Ctrl-C that goes through a whole command a failure of the test. Left to itself it
    would end the test run."""
    try:
        yield
    except KeyboardInterrupt:
        test.fail("a Ctrl-C went through the whole command")


class OnAMac(unittest.TestCase):
    """This computer as a Mac of the stand-in's, with an account of its own."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home, self.temporary = self.tmp / "home", self.tmp / "temporary"
        self.home.mkdir()
        self.temporary.mkdir()
        self.mac = Mac(self.tmp, self.home)
        self.terminal = True
        self.app = self.home / "Applications" / "JobOS.app"
        self.openssl_of_macos = macos_sign.OPENSSL
        for patch in (
                mock.patch.object(macos_sign, "OPENSSL", "openssl"),
                mock.patch.dict(os.environ, {"HOME": str(self.home),
                                             "JOBOS_HOME": str(self.tmp / "jobos"),
                                             **self.mac.environment()}),
                mock.patch.object(client_cli, "_system", lambda: "darwin"),
                mock.patch.object(client_cli, "_at_a_terminal", lambda: self.terminal),
                mock.patch.object(macos_build, "_system", lambda: "darwin"),
                mock.patch.object(macos, "app_dirs", lambda: (
                    self.home / "Applications", self.tmp / "Applications")),
                mock.patch.object(subprocess, "Popen", forked.popen("mac.py")),
                # The system's place for temporary files is the test's, so that it can be seen
                # that nothing is left in it.
                mock.patch.object(tempfile, "tempdir", str(self.temporary))):
            patch.start()
            self.addCleanup(patch.stop)
        os.environ.pop("JOBOS_SIGN_IDENTITY", None)

    def client(self, *words):
        """Run `jobos client ...` as the person would, in their home directory: its status,
        what it printed and what went to the errors."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.chdir(self.home), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err), a_failure(self):
            code = cli.main(["client", *words])
        return code, out.getvalue(), err.getvalue()


@on_a_stand_in_mac
class Allow(OnAMac):
    """`jobos client allow`: macOS asks about the application, and the command ends with what
    the application is told."""

    def setUp(self):
        super().setUp()
        self.program = self.mac.install(self.app)

    def test_macos_asks_about_the_application_and_not_about_the_terminal(self):
        code, out, err = self.client("allow")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.mac.kept["asked"], [[APPLICATION, "microphone"],
                                                  [APPLICATION, "screen"]])
        self.assertEqual({name for name, *_ in self.mac.calls("JobOS")}, {APPLICATION},
                         "the terminal never starts the program itself")
        first, waits, last = out.splitlines()
        self.assertIn("macOS asks about the application JobOS", first)
        self.assertEqual(waits, WAITS.format("this command ends"),
                         "it stands below the questions while the person answers them")
        steps = [first.find(step) for step in (
            "microphone (choose Allow)", "Open System Settings", "turn JobOS on", "password",
            "Two more windows can follow, and either can lie on top of the other")]
        self.assertNotIn(-1, steps, first)
        self.assertEqual(steps, sorted(steps), "in the order in which the application asks")
        self.assertEqual(buttons(first), WINDOWS)
        for word in ("microphone", "Allow", "screen", "Open System Settings", "turn JobOS on"):
            self.assertIn(word, first)
        self.assertEqual(last, "macOS lets JobOS record the screen, the sound the Mac plays and "
                               "the microphone.")

    def test_the_command_ends_with_what_the_application_was_told(self):
        everything = {TERMINAL: {"code": "the terminal", "on": True}}
        self.mac.change(screen=everything, microphone=everything, allows=[])
        code, out, err = self.client("allow")
        self.assertEqual(code, 1, "a terminal that may record is not what the recorder runs as")
        self.assertNotIn("lets JobOS record", out)
        self.assertIn("macOS does not let JobOS record the screen", err)

    def test_a_microphone_that_is_refused_is_told(self):
        self.mac.change(allows=["screen"])
        code, out, err = self.client("allow")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.splitlines()[-1], MICROPHONE_REFUSED)

    def test_a_question_about_the_microphone_that_nobody_has_answered_is_named(self):
        """It is no refusal, and stands on the screen after the command has ended too."""
        self.client("allow")
        self.mac.change(microphone={})
        run = subprocess.run

        def stands(words, **more):
            if words[0] != "open" or "state" in words:
                return run(words, **more)
            raise subprocess.TimeoutExpired(words, more["timeout"])

        with mock.patch.object(macos.subprocess, "run", stands):
            code, out, err = self.client("allow")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.splitlines()[-1], (
            "macOS lets JobOS record the screen and the sound the Mac plays. The microphone is not "
            "allowed, so your own voice is not recorded. macOS's question about it still stands on "
            f"the screen: choose Allow there. {NO_RESTART}"))

    def test_where_the_screen_is_refused_the_switch_is_named_and_the_way_past_an_older_entry(
            self):
        self.mac.change(allows=["microphone"])
        code, _, err = self.client("allow")
        self.assertEqual((code, err.count("\n")), (1, 1))
        self.assertTrue(err.startswith("jobos: macOS does not let JobOS record the screen"), err)
        steps = [err.find(step) for step in (
            "run `jobos client allow` at the Mac",
            "System Settings under Privacy & Security, Screen & System Audio Recording",
            "minus sign under the list", "run the command once more")]
        self.assertNotIn(-1, steps, err)
        self.assertEqual(steps, sorted(steps), "its list is empty until macOS has asked")

    def test_after_a_deny_the_list_is_named_where_it_is_open_and_the_command_where_it_is_not(self):
        """macOS asks about the screen once. From then on the application opens the list, and the
        command does not hear which of the two comes. So what it says as it asks is true of both.
        Behind its wait the person may have chosen Deny just now, and nothing is open."""
        self.mac.change(allows=["microphone"])
        before, behind = [], []
        for self.terminal in (True, True, False):
            code, out, err = self.client("allow")
            self.assertEqual(code, 1)
            before.append(out.splitlines()[0] if self.terminal else err)
            behind += [err] * self.terminal
        self.assertEqual([about for _, about in self.mac.kept["asked"]],
                         ["microphone", "screen", "System Settings", "System Settings"])
        for text in before:
            self.assertIn(
                "for the screen (choose Open System Settings, turn JobOS on in the list there and "
                "give the password of the account). Where macOS does not ask about the screen, as "
                "after a Deny, the list is open already: turn JobOS on in it. Two more ", text)
            self.assertNotIn("asks nothing about the screen", text, "the same once more")
        for text in behind:
            self.assertTrue(text.startswith(
                f"jobos: macOS does not let JobOS record the screen. {GOES_ON}"), text)
            self.assertNotIn("open already", text)

    def test_an_answer_is_not_read_from_an_earlier_one(self):
        self.mac.change(allows=["microphone"])
        self.assertEqual(self.client("allow")[0], 1)
        self.mac.change(allows=["microphone", "screen"])
        code, _, err = self.client("allow")
        self.assertEqual((code, err), (0, ""))
        answers = [words[words.index("-o") + 1] for words in self.mac.calls("open")
                   if "-o" in words]
        self.assertEqual(len(answers), 4, "one before the question and one after it, each time")
        self.assertEqual(len(set(answers)), 4, "macOS writes at the end of a file that is there")
        self.assertEqual(list(self.temporary.iterdir()), [], "nothing is left of the answers")

    def test_what_open_itself_prints_is_not_shown(self):
        """`open` complains of an application that has ended already, which every reading of
        the state has."""
        with tempfile.TemporaryFile() as err:
            kept = os.dup(2)
            try:
                os.dup2(err.fileno(), 2)
                self.client("allow")
            finally:
                os.dup2(kept, 2)
                os.close(kept)
            err.seek(0)
            self.assertEqual(err.read(), b"")

    def test_the_application_is_told_of_no_program_with_which_it_would_end(self):
        self.client("allow")
        asking = [words for words in self.mac.calls("open") if "state" not in words]
        self.assertEqual(asking, [["-n", "-W", str(self.app)]])

    def test_the_command_waits_for_five_minutes_and_no_longer(self):
        """The application waits on, for as long as macOS's question about the microphone stands."""
        run, waited = subprocess.run, []

        def stands(words, **more):
            if words[0] != "open" or "state" in words:
                return run(words, **more)
            waited.append(more["timeout"])
            raise subprocess.TimeoutExpired(words, more["timeout"])

        with mock.patch.object(macos.subprocess, "run", stands):
            code, _, err = self.client("allow")
        self.assertEqual((code, waited), (1, [300.0]))
        self.assertTrue(err.startswith("jobos: macOS does not let JobOS record the screen. "
                                       f"{GOES_ON}"), err)
        self.assertTrue(err.endswith(f", and run the command once more. {NO_RESTART}\n"), err)

    def test_without_a_terminal_macos_asks_and_nobody_is_waited_for(self):
        """As an agent's tool runs the command. What it prints is what the agent passes on."""
        self.terminal = False
        code, out, err = self.client("allow")
        self.assertEqual(code, 1)
        self.assertEqual(out, "macOS asks about the application JobOS now, on the screen of this "
                              "Mac. This command has no terminal, so it does not wait for the "
                              "answers.\n")
        self.assertEqual(err, (
            f"jobos: somebody at the Mac has to answer: {BOTH}. The recording "
            "begins by itself a few seconds after the last answer. `jobos client status` says then "
            f"whether the recorder records. {NO_RESTART}\n"))
        self.assertEqual(self.mac.kept["asked"], [[APPLICATION, "microphone"],
                                                  [APPLICATION, "screen"]])
        [asking] = [words for words in self.mac.calls("open") if "state" not in words]
        self.assertEqual(asking, ["-n", str(self.app)], "it does not end with this command")

    def test_only_the_questions_that_come_are_named_and_the_icon_has_their_answers(self):
        """The command speaks to whoever passes its words on, as an agent does. The icon runs it
        for a click, and speaks to the person who has clicked. After a Deny no window offers to
        open the settings, which are open already, so its words name no button for that."""
        microphone, screen = "Choose Allow for the microphone.", (
            "Open System Settings, turn JobOS on in the list there and give the password of your "
            "account. Then choose Allow for the private window picker, and Later for Quit & "
            "Reopen. It records a few seconds after your last answer.")
        for missing, steps, answers in (
                (("microphone", "screen"), BOTH, f"{microphone} {screen}"),
                (("screen",), client_cli.MACOS_SCREEN, screen),
                (("microphone",), client_cli.MACOS_MICROPHONE, microphone)):
            with self.subTest(missing):
                self.terminal = True
                self.assertEqual(self.client("allow")[0], 0)
                self.mac.change(asked=[], noted=False, **{what: {} for what in missing})
                self.terminal = False
                code, out, err = self.client("allow")
                self.assertEqual(self.mac.kept["asked"],
                                 [[APPLICATION, what] for what in missing])
                self.assertIn(f" has to answer: {steps}. The recording begins by itself ", err)
                self.assertEqual(icon_menu._word("allow", code, out, err),
                                 ("macOS asks you now", answers))

    def test_before_the_wait_only_the_questions_that_come_are_announced(self):
        """The person looks for a window that is announced. Where the microphone was refused, they
        read where it is turned on, and not first once the screen is allowed."""
        deny = WAITS.format("this command ends")
        for allows, kept, questions, wait in (
                (["microphone"], "microphone", client_cli.MACOS_SCREEN, deny),
                ([], "microphone", f"{client_cli.MACOS_SCREEN}. {NOT_ASKED}", deny),
                (["screen"], "screen", client_cli.MACOS_MICROPHONE, deny.partition(" macOS ")[0])):
            with self.subTest(kept, allows=allows):
                self.terminal = True
                self.mac.change(allows=allows, screen={}, microphone={}, noted=False)
                self.client("allow")
                if kept == "screen":
                    self.mac.change(microphone={})
                _, out, err = self.client("allow")
                self.assertEqual(out.splitlines()[:2], [
                    "macOS asks about the application JobOS now, for what it may not do yet: "
                    f"{questions}.", wait])
                self.assertNotIn(NO_RESTART, err, "the microphone has its answer")
                if kept == "microphone":
                    self.terminal = False
                    _, _, err = self.client("allow")
                    self.assertEqual(err, f"jobos: somebody at the Mac has to answer: {questions}. "
                                          "The recording begins by itself a few seconds after the "
                                          "last answer. `jobos client status` says then whether "
                                          "the recorder records.\n")

    def test_no_question_is_announced_where_macos_has_none(self):
        """An agent would tell its person of questions that never come."""
        for allows, said in ((["microphone", "screen"], (
                "macOS lets JobOS record the screen, the sound the Mac plays and the "
                "microphone.\n")), (["screen"], f"{MICROPHONE_REFUSED}\n")):
            self.terminal = True
            self.mac.change(allows=allows, screen={}, microphone={}, noted=False)
            self.client("allow")
            for self.terminal in (True, False):
                with self.subTest(allows, terminal=self.terminal):
                    self.mac.change(asked=[])
                    self.assertEqual(self.client("allow"), (0, said, ""))
                    self.assertEqual(self.mac.kept["asked"], [])

    def test_without_a_terminal_a_microphone_that_was_never_asked_about_is_asked_about(self):
        self.client("allow")
        self.mac.change(asked=[], microphone={})
        self.terminal = False
        self.assertEqual(self.client("allow")[0], 1)
        self.assertEqual(self.mac.kept["asked"], [[APPLICATION, "microphone"]])

    def test_without_a_terminal_an_application_that_does_not_open_is_named_too(self):
        self.terminal = False
        self.mac.change(fails=["open"])
        code, _, err = self.client("allow")
        self.assertEqual(code, 1)
        self.assertTrue(err.startswith("jobos: macOS did not open the helper application at "), err)

    def test_an_application_that_macos_does_not_open_is_named_with_what_macos_said(self):
        self.mac.change(fails=["open"])
        code, _, err = self.client("allow")
        self.assertEqual((code, err), (
            1, f"jobos: macOS did not open the helper application at {self.app}: the stand-in "
               "for open fails\n"))

    def test_a_program_that_is_in_no_application_is_not_opened(self):
        """macOS opens a plain program in Terminal, and would ask about Terminal."""
        plain = self.home / "bin" / "JobOS"
        self.mac.install(plain.parent)
        shutil.copy(self.program, plain)
        settings = self.tmp / "jobos" / "config" / "recorder.json"
        settings.parent.mkdir(parents=True)
        settings.write_text(json.dumps({"app": str(plain)}), encoding="utf-8")
        code, _, err = self.client("allow")
        self.assertEqual((code, err), (
            1, f"jobos: {plain} is not in an application (a directory whose name ends in .app), "
               "and macOS asks about an application only.\n"))
        self.assertEqual((self.mac.kept["asked"], self.mac.calls("open")), ([], []))

    def test_an_application_that_gives_no_answer_is_one_that_is_not_allowed(self):
        for body in ("exit 0\n", "echo '[1]'\n", "echo 'no JSON'\n"):
            with self.subTest(body):
                self.program.write_text(f"#!/bin/sh\n{body}", encoding="utf-8")
                self.program.chmod(0o755)
                code, _, err = self.client("allow")
                self.assertEqual(code, 1)
                self.assertIn("macOS does not let JobOS record the screen", err)


class TheReadme(unittest.TestCase):
    def test_the_question_about_the_microphone_is_to_be_answered_before_a_restart(self):
        self.assertIn(
            "A microphone that was refused can only be turned on in System Settings, under "
            "Microphone. So answer before you restart the Mac: a restart while that question "
            "stands counts as a refusal.", flat("helpers/macos/README.md"))

    def test_every_text_about_the_two_windows_goes_by_what_they_say(self):
        """macOS lays one over the other, and not always the same one, so a text that counts them
        up sends the person to a button of the other window."""
        for where, text in (("what macOS asks", client_cli.MACOS_SCREEN),
                            ("the document", flat("helpers/macos/README.md"))):
            with self.subTest(where):
                self.assertEqual(buttons(text), WINDOWS)
                self.assertIn("either can lie on top of the other", text)


class Building(OnAMac):
    """An account whose application was built before, for `jobos client helper build`."""

    def setUp(self):
        super().setUp()
        self.program = self.mac.install(self.app)
        self.before = self.program.read_bytes()

    def build(self, *words, build="the second build", **environment):
        with mock.patch.dict(os.environ, {"STAND_IN_BUILD": build, **environment}):
            return self.client("helper", "build", *words)

    def recorder(self, written=0.0, state="running", gate="recording"):
        """Leave the status file of a recorder that wrote it `written` seconds ago."""
        ring = pairing.ring_dir(paths.prepare(paths.dirs()))
        ring.mkdir(parents=True, exist_ok=True)
        found = described.status(gate, written=time.time() - written, video=state, audio=state)
        (ring / "status.json").write_text(json.dumps(found), encoding="utf-8")


@on_a_stand_in_mac
class BesideARecorder(Building):
    """A recorder works through the application, and loses the screen when another one is put
    in its place."""

    def test_nothing_is_built_and_the_two_commands_are_named(self):
        self.recorder()
        code, out, err = self.build()
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(err.count("\n"), 1)
        self.assertTrue(err.startswith("jobos: a recorder runs on this computer"), err)
        ends, starts = err.find("`jobos client stop`"), err.find("`jobos client autostart on`")
        self.assertTrue(0 < ends < starts, err)
        self.assertEqual(self.program.read_bytes(), self.before)
        self.assertEqual(self.mac.calls("swiftc"), [])

    def test_a_recorder_that_waits_for_the_application_gets_it(self):
        """A recorder starts without the application too, and records once it is there. Where
        no application is replaced, none is taken away from it."""
        shutil.rmtree(self.app)
        self.recorder(state="idle", gate="consent_needed")
        code, _, err = self.build()
        self.assertEqual((code, err), (0, ""))
        self.assertIn("the second build", self.program.read_text(encoding="utf-8"))

    def test_in_a_directory_that_is_named_the_same_holds(self):
        self.recorder()
        elsewhere = str(self.home / "elsewhere")
        self.assertEqual(self.build("--to", elsewhere)[0], 0)
        self.assertEqual(self.build("--to", elsewhere)[0], 1)

    def test_whether_one_runs_is_decided_as_the_status_decides_it(self):
        minute = describe.STALE_SECONDS
        for name, held, written, state, runs in (
                ("no recorder ever wrote a status", None, None, None, False),
                ("one that said that it stopped", None, 0, "stopped", False),
                ("one that fell silent", None, minute + 5, "running", False),
                ("one that wrote a moment ago", None, 5, "running", True),
                # Where the lock on the ring tells, it is believed.
                ("one that was ended from outside", False, 5, "running", False),
                ("one that cannot write its status", True, minute + 5, "running", True)):
            with self.subTest(name), \
                    mock.patch.object(client_cli, "_held", lambda dirs, held=held: held):
                if state is not None:
                    self.recorder(written, state)
                said = " ".join(self.client("status")[1].splitlines())
                self.assertEqual("The recorder is recording" in said, runs, said)
                self.assertEqual(self.build(build=name)[0], 1 if runs else 0)
                self.assertEqual(name in self.program.read_text(encoding="utf-8"), not runs)


@on_a_stand_in_mac
class AnotherBuild(Building):
    """What macOS keeps about the application once another build is in its place. The builds are
    signed ad hoc; those with the certificate of the Mac are in `tests.test_macos_sign_build`."""

    SAME = "It is the same as the one that was there, so what macOS allows it stays."
    FORGOTTEN = ("It is a different build from the one that was there, so macOS was told to "
                 "forget what it allowed that one.")

    def setUp(self):
        super().setUp()
        os.environ["JOBOS_SIGN_IDENTITY"] = "-"
        self.enterContext(mock.patch.object(private_mac.platform, "mac_ver", lambda: ("27.2",)))
        self.assertEqual(self.client("allow")[0], 0)
        self.mac.change(asked=[], calls=[])

    def test_a_changed_application_is_new_to_macos_which_asks_anew(self):
        code, out, err = self.build()
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.mac.kept["asked"], [[APPLICATION, "microphone"],
                                                  [APPLICATION, "screen"]],
                         "both questions, and no window of System Settings before them")
        at = out.find(self.FORGOTTEN)
        self.assertTrue(0 < at < out.find("macOS asks about the application JobOS now"), out)
        self.assertEqual(out.splitlines()[-1],
                         "macOS lets JobOS record the screen, the sound the Mac plays and the "
                         "microphone.")
        self.assertEqual(self.mac.calls("tccutil"),
                         [["reset", "ScreenCapture", "tech.jobos.recorder"],
                          ["reset", "Accessibility", "tech.jobos.recorder"]],
                         "for the microphone macOS asks anew by itself")
        self.assertNotIn("Safari", out, "the person had not said yes to that")

    def test_macos_27_3_forgets_what_it_allowed_for_single_applications_too(self):
        """`Accessibility` leaves that in force there, and Safari's is one of these."""
        self.enterContext(mock.patch.object(private_mac.platform, "mac_ver", lambda: ("27.3.1",)))
        self.build()
        self.assertEqual([words[1] for words in self.mac.calls("tccutil")],
                         ["ScreenCapture", "Accessibility", "AccessibilityPerTarget"])

    def test_whoever_had_allowed_the_titles_of_safari_hears_that_it_is_over(self):
        """macOS shows the switch as on for the new build and refuses it. Nobody is asked for that
        by a build, so it is said what holds now and which command asks."""
        leave_out.ask_safari(paths.dirs())
        _, out, err = self.build()
        self.assertEqual(err, "")
        self.assertIn(f"{self.FORGOTTEN}\nThat includes the titles of Safari's windows: its "
                      "private windows are recorded like any other window from now on. `jobos "
                      "client leave-out private on` asks about it again.\n", out)
        self.assertEqual(self.mac.kept["asked"], [[APPLICATION, "microphone"],
                                                  [APPLICATION, "screen"]])
        self.mac.change(screen={}, noted=False)
        _, out, _ = self.build()
        self.assertIn("It is the same as the one that was there, and macOS does not let it", out)
        self.assertNotIn("Safari", out, "it is allowed for this one as before")
        for case, change in (("they have them recorded",
                              lambda: leave_out.leave_private_out(paths.dirs(), False)),
                             ("their list is damaged",
                              lambda: leave_out.settings_file(paths.dirs()).write_text("{"))):
            with self.subTest(case):
                change()
                _, out, err = self.build(build=case)
                self.assertEqual(err, "")
                self.assertIn(self.FORGOTTEN, out)
                self.assertNotIn("Safari", out)

    def test_a_build_that_changes_nothing_leaves_what_macos_keeps_alone(self):
        self.build(build="the first build")
        kept = self.mac.kept
        self.mac.change(asked=[], calls=[])
        code, out, err = self.build(build="the first build")
        self.assertEqual((code, err), (0, ""))
        self.assertIn(self.SAME, out)
        self.assertNotIn("asks", out)
        after = self.mac.kept
        self.assertEqual([after[name] for name in ("screen", "microphone", "noted")],
                         [kept[name] for name in ("screen", "microphone", "noted")])
        self.assertEqual((after["asked"], self.mac.calls("tccutil")), ([], []))
        self.assertEqual([words[-1] for words in self.mac.calls("open")], ["state"],
                         "the application says that macOS lets it")

    def test_one_that_changes_nothing_and_that_macos_does_not_let_record_is_asked_about(self):
        """As after a question that nobody has answered: what macOS allowed stays nowhere."""
        self.build(build="the first build")
        self.mac.change(asked=[], calls=[], screen={}, noted=False)
        code, out, err = self.build(build="the first build")
        self.assertEqual((code, err), (0, ""))
        for sentence in (self.SAME, self.FORGOTTEN):
            self.assertNotIn(sentence, out)
        self.assertIn("\nIt is the same as the one that was there, and macOS does not let it "
                      "record the screen, so macOS was told to forget what it kept of it.\nmacOS "
                      "asks about the application JobOS now", out)
        self.assertEqual(self.mac.kept["asked"], [[APPLICATION, "screen"]])
        self.assertEqual(self.mac.calls("tccutil"),
                         [["reset", "ScreenCapture", "tech.jobos.recorder"]])
        self.mac.change(asked=[], screen={}, fails=["tccutil"])
        _, out, err = self.build(build="the first build")
        self.assertEqual(self.mac.kept["asked"], [])
        self.assertTrue(err.startswith(
            "jobos: macOS does not let this application record the screen, and did not forget what "
            "it keeps of it (the stand-in for tccutil fails). "), err)

    def test_a_caller_can_have_the_question_left_to_it(self):
        """macOS has forgotten the build before by then, so that it asks at all."""
        left = []
        with mock.patch.dict(os.environ, {"STAND_IN_BUILD": "the second build"}), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(macos_build.build(None, "darwin", left.append), 0)
        self.assertEqual(left, [{"app": str(self.program)}])
        self.assertTrue(out.getvalue().endswith(f"{self.FORGOTTEN}\n"), out.getvalue())
        self.assertEqual((self.mac.kept["asked"], self.mac.kept["screen"]), ([], {}))

    def test_builds_that_are_signed_with_one_certificate_are_one_to_macos(self):
        """Only the first of them is new to it, because the one before was signed ad hoc."""
        code, out, err = self.build(JOBOS_SIGN_IDENTITY="JobOS signing")
        self.assertEqual((code, err), (0, ""))
        self.assertIn(self.FORGOTTEN, out)
        self.assertEqual(self.mac.kept["asked"], [[APPLICATION, "microphone"],
                                                  [APPLICATION, "screen"]])
        self.mac.change(asked=[], calls=[])
        code, out, err = self.build(build="the third build", JOBOS_SIGN_IDENTITY="JobOS signing")
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.endswith("\nIt is signed with the same certificate as the one that was "
                                     "there, so what macOS allows it stays.\n"), out)
        self.assertEqual((self.mac.kept["asked"], self.mac.calls("tccutil")), ([], []))

    def test_where_none_was_there_nothing_is_forgotten_and_the_command_that_asks_is_named(self):
        shutil.rmtree(self.app)
        code, out, err = self.build()
        self.assertEqual((code, err), (0, ""))
        self.assertEqual((self.mac.calls("tccutil"), self.mac.calls("open")), ([], []))
        self.assertEqual(out.splitlines()[-1], "`jobos client allow` has macOS ask whether it "
                                               "may use the screen and the microphone.")

    def test_an_application_that_macos_never_opened_can_be_replaced_too(self):
        self.mac.change(known=False, noted=False, screen={}, microphone={})
        code, out, err = self.build()
        self.assertEqual((code, err), (0, ""))
        self.assertIn(self.FORGOTTEN, out)
        self.assertEqual(self.mac.kept["asked"], [[APPLICATION, "microphone"],
                                                  [APPLICATION, "screen"]])

    def test_a_build_into_a_directory_that_is_named_asks_about_the_one_that_is_there(self):
        elsewhere = self.home / "elsewhere"
        self.mac.install(elsewhere / "JobOS.app")
        self.build("--to", str(elsewhere))
        opened = {next(word for word in words if word.endswith(".app"))
                  for words in self.mac.calls("open")}
        self.assertEqual(opened, {str(elsewhere / "JobOS.app")})

    def test_where_macos_does_not_forget_it_the_steps_by_hand_are_named(self):
        for number, (how, said) in enumerate((
                (lambda: self.mac.change(fails=["tccutil"]), "the stand-in for tccutil fails"),
                ((self.mac.bin / "tccutil").unlink, "'tccutil'"))):
            with self.subTest(said):
                how()
                code, out, err = self.build(build=f"build {number}")
                self.assertEqual((code, self.mac.kept["asked"]), (0, []),
                                 "built, and nothing asked")
                self.assertNotIn(self.FORGOTTEN, out)
                self.assertEqual(err.count("\n"), 1)
                self.assertTrue(err.startswith("jobos: "), err)
                self.assertIn(said, err)
                steps = [err.find(step) for step in (
                    "Privacy & Security, Screen & System Audio Recording", "select JobOS",
                    "minus sign under the list", "`jobos client allow`")]
                self.assertNotIn(-1, steps, err)
                self.assertEqual(steps, sorted(steps))

    def test_a_person_who_refuses_has_the_application_all_the_same(self):
        self.mac.change(allows=[])
        code, out, err = self.build()
        self.assertEqual(code, 0, "the application is in place")
        self.assertIn(self.FORGOTTEN, out)
        self.assertIn("macOS does not let JobOS record the screen", err)


@on_a_stand_in_mac
class WithoutTheTools(Building):
    """A Mac without Apple's command line tools has programs of their names all the same."""

    SENTENCE = ("jobos: the helper application is built with Apple's command line tools, and this "
                "Mac has none. Install them with `xcode-select --install`, then run this again. "
                "Apple's dialog for that may open behind this window.\n")

    def setUp(self):
        super().setUp()
        self.mac.change(tools=False)

    def test_it_says_what_is_missing_and_starts_no_build(self):
        code, out, err = self.build()
        self.assertEqual((code, out, err), (1, "", self.SENTENCE))
        self.assertEqual(self.mac.kept["asked"], [], "no dialog of Apple's was opened")
        self.assertEqual(self.mac.kept["calls"], [["xcode-select", "-p"]])
        self.assertEqual(self.program.read_bytes(), self.before)

    def test_nobody_is_sent_to_end_a_recorder_for_a_build_that_cannot_be_made(self):
        self.recorder()
        self.assertEqual(self.build()[2], self.SENTENCE)

    def test_with_the_tools_it_builds(self):
        self.mac.change(tools=True)
        self.assertEqual(self.build()[0], 0)
        self.assertNotEqual(self.program.read_bytes(), self.before)


COMMAND = """
import sys
from pathlib import Path
from jobos import cli
from jobos.client import cli as client_cli
from jobos.client.recorder import macos, macos_build, macos_sign
client_cli._system = macos_build._system = lambda: "darwin"
macos_sign.OPENSSL = "openssl"
macos.app_dirs = lambda: (Path.home() / "Applications", Path.home() / "none")
sys.exit(cli.main(sys.argv[1:]))
"""


@on_a_stand_in_mac
class CtrlC(Building):
    """A person who leaves a command with Ctrl-C, which the terminal sends to the command and
    to every program that it has started."""

    ENDED = ("jobos: the build was ended before it was done, and nothing of it is left. An "
             "application that was there is as it was.\n")
    LEFT = ("jobos: this command waits no longer. A question of macOS that stands on the screen "
            "can still be answered, and a recorder that runs begins to record a few seconds after "
            f"the last answer. {GOES_ON} {NO_RESTART}\n")

    def leaves(self, *words, at, **environment):
        """Run `jobos client ...` and press Ctrl-C once the program `at` stands."""
        self.mac.change(stands=[at])
        ends = os.openpty()
        for end in ends:
            self.addCleanup(os.close, end)
        with subprocess.Popen(
                [sys.executable, "-c", COMMAND, "client", *words], start_new_session=True,
                env=dict(os.environ, PYTHONPATH=str(ROOT), TMPDIR=str(self.temporary),
                         **environment),
                cwd=self.home, stdin=ends[1], stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, text=True) as command:
            try:
                deadline = time.monotonic() + 60
                while not (self.tmp / "begun").exists() and command.poll() is None:
                    self.assertLess(time.monotonic(), deadline, f"{at} was never started")
                    time.sleep(0.02)
                os.killpg(command.pid, signal.SIGINT)
                out, err = command.communicate(timeout=60)
            finally:
                # Whatever of it is still there: the group goes by the number of its first.
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    os.killpg(command.pid, signal.SIGKILL)
        return command.returncode, out, err

    def test_the_build_ends_with_one_sentence_and_leaves_nothing_behind(self):
        status, out, err = self.leaves("helper", "build", at="swiftc")
        self.assertEqual((status, err), (1, self.ENDED))
        self.assertTrue(out.endswith("\n\n"), "the sentence stands below what ^C wrote")
        self.assertEqual(self.program.read_bytes(), self.before)
        self.assertEqual([path.name for path in self.app.parent.iterdir()], ["JobOS.app"])
        self.assertEqual(list(self.temporary.iterdir()), [])

    def test_the_wait_for_the_person_ends_with_one_sentence(self):
        status, out, err = self.leaves("allow", at="open")
        self.assertEqual((status, err), (1, self.LEFT))
        self.assertTrue(out.endswith("\n\n"), out)
        self.assertEqual(list(self.temporary.iterdir()), [])

    def test_a_build_that_waits_for_the_person_says_what_the_wait_says(self):
        """The application is in place by then, and what is left is the question."""
        self.mac.change(stands=["tccutil"])
        status, out, err = self.leaves("helper", "build", at="tccutil",
                                       STAND_IN_BUILD="the second build")
        self.assertEqual((status, err), (1, self.LEFT))
        self.assertNotEqual(self.program.read_bytes(), self.before)

    def interrupted(self, moves):
        """Build with a Ctrl-C that comes when `moves` moves have been made, and once only:
        whatever is moved after it is moved as ever."""
        rename, made = os.rename, []

        def moving(old, new):
            if len(made) < moves:
                rename(old, new)
            made.append(new)
            if len(made) == max(moves, 1):
                raise KeyboardInterrupt
            if len(made) > moves:
                rename(old, new)

        with mock.patch.object(macos_build.os, "rename", moving):
            return self.build()

    def test_at_every_moment_of_the_two_moves_one_application_is_in_place(self):
        for moves, there in ((0, "the old one"), (1, "the old one"), (2, "the new one")):
            with self.subTest(moves=moves):
                self.program.write_bytes(self.before)
                code, _, err = self.interrupted(moves)
                self.assertEqual((code, err), (1, self.ENDED))
                self.assertEqual(self.program.read_bytes() == self.before,
                                 there == "the old one")
                self.assertEqual([path.name for path in self.app.parent.iterdir()],
                                 ["JobOS.app"])

    def test_where_none_was_there_none_is_put_back(self):
        shutil.rmtree(self.app)
        code, _, err = self.interrupted(0)
        self.assertEqual((code, err), (1, self.ENDED))
        self.assertEqual(list(self.app.parent.iterdir()), [])

    def test_the_setup_hears_of_it_and_ends_with_a_sentence_of_its_own(self):
        """It builds through the same code, and does not go on for a person who has left."""
        with mock.patch.object(macos_build, "_put", side_effect=KeyboardInterrupt), \
                contextlib.redirect_stdout(io.StringIO()), self.assertRaises(KeyboardInterrupt):
            macos_build.build(None, "darwin")


class OnADesktopThatIsNoMac(unittest.TestCase):
    """`jobos client allow` waits for the person's answer on Wayland too."""

    def left(self, module, name):
        """Press Ctrl-C when the command calls the function `name` of `module`."""
        with tempfile.TemporaryDirectory() as home, \
                mock.patch.dict(os.environ, {"JOBOS_HOME": home}), \
                mock.patch.object(client_cli, "_system", lambda: "linux"), \
                mock.patch.object(client_cli.describe, "runs", lambda *_: True), \
                mock.patch.object(gnome_extension, "state", lambda: ""), \
                mock.patch.object(module, name, side_effect=KeyboardInterrupt):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                    warnings.catch_warnings(), a_failure(self):
                # Python can clear away a program that another test left running just now, and it
                # writes its warning of that to the same place.
                warnings.simplefilter("ignore", ResourceWarning)
                code = cli.main(["client", "allow"])
            self.assertEqual((code, err.getvalue()), (
                1, "jobos: nobody waits for your answer any more. `jobos client allow` asks "
                   "again.\n"))
            self.assertFalse((paths.dirs().state / "allow-screen.request").exists())

    def test_the_wait_ends_with_the_same_sentence_and_the_request_is_withdrawn(self):
        self.left(client_cli.time, "sleep")

    def test_whoever_leaves_while_the_desktop_is_asked_leaves_no_request(self):
        self.left(gnome_extension, "state")


class TheStatus(unittest.TestCase):
    """What `jobos client status` says where macOS does not let the recorder see the screen."""

    def said(self, system):
        found = described.status("consent_needed", video="idle", audio="idle")
        return " ".join(describe.lines(found, described.NOW, system))

    def test_it_names_a_way_out_for_either_way_of_starting_the_recorder(self):
        said = self.said("darwin")
        self.assertTrue(said.startswith("The recorder runs, but macOS does not let it record the "
                                        "screen. Allow it with: jobos client allow"), said)
        # The command asks about the application. A recorder that was started in a terminal
        # does not run as that application, and the command alone cannot help it.
        at_login, _, by_hand = said.partition("`jobos client run`")
        self.assertIn("the application JobOS", at_login)
        self.assertIn("`jobos client autostart on`", by_hand)

    def test_behind_a_lock_it_says_that_unlocking_is_not_enough(self):
        """macOS's questions stand behind the lock, and whoever asks over SSH sees neither."""
        locked = "The recorder runs. The screen is locked, so nothing is recorded."
        both = [locked, (
            "macOS does not let JobOS record the screen either, so unlocking it is not enough: "
            "after that, somebody at the Mac has to answer macOS's questions. Where none is on the "
            "screen, `jobos client allow` has macOS ask.")]
        for system, known, said in (
                ("darwin", {"consent": "needed"}, both),
                ("darwin", {"consent": "granted"}, [locked]),
                # The application gave the recorder no answer, or an older recorder wrote this.
                ("darwin", {"consent": "unknown"}, [locked]), ("darwin", {}, [locked]),
                # The word is the same where a desktop on Linux has not shared its screen.
                ("linux", {"consent": "needed"}, [locked])):
            with self.subTest(system=system, **known):
                found = described.status("locked", video="idle", audio="idle", **known)
                self.assertEqual(describe.lines(found, described.NOW, system), said)

    def test_that_unlocking_is_not_enough_is_said_of_a_lock_alone(self):
        for gate, said in (
                ("paused", "The recorder runs and waits: recording is paused."),
                ("unbound", "The recorder runs and waits for this computer to be paired.")):
            found = described.status(gate, video="idle", audio="idle", consent="needed")
            self.assertEqual(describe.lines(found, described.NOW, "darwin"), [said])

    def test_a_desktop_that_is_no_mac_is_told_nothing_of_it(self):
        self.assertEqual(self.said("linux"), "The recorder runs, but the desktop has not been "
                                             "allowed to share the screen. Allow it with: jobos "
                                             "client allow")


class TheChromeOfTheTests(unittest.TestCase):
    """The tests that run a page's script in a Chrome give it a home of its own. On a Mac there
    is no keychain in that home, and without the switch for a Chrome under test macOS asks about
    it on the screen while every such test class waits two minutes and is then skipped."""

    def test_it_is_told_to_ask_for_no_keychain(self):
        self.assertIn("--use-mock-keychain", reader_chrome.FLAGS)
        with mock.patch.object(test_page_browser.subprocess, "Popen",
                               side_effect=FileNotFoundError) as started, \
                self.assertRaises(FileNotFoundError):
            test_page_browser.loaded("a Chrome", Path("home"), "http://127.0.0.1/")
        self.assertIn("--use-mock-keychain", started.call_args.args[0])


class TheSetup(first_runs.Computer):
    """What `jobos setup` says and does where macOS has to be asked."""

    def setUp(self):
        super().setUp()
        self.gate = "consent_needed"
        # On a Mac that has JobOS its real application would be found.
        found = mock.patch.object(macos, "app_dirs", lambda: (self.tmp / "Applications",))
        found.start()
        self.addCleanup(found.stop)
        self.program = self.tmp / "my apps" / "JobOS.app" / "Contents" / "MacOS" / "JobOS"
        self.program.parent.mkdir(parents=True)
        self.program.touch()
        (self.dirs.config / "recorder.json").write_text(json.dumps({"app": str(self.program)}),
                                                        encoding="utf-8")

    def test_a_recorder_that_starts_at_login_is_asked_about_as_the_application(self):
        code, out, err = self.first_run(job="Acme Ltd", yes=True, wait=False, system="darwin")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.allowed, ["consent_needed"], "asked once")
        self.assertInOrder(out, ["macOS has to be asked",
                                 "The stand-in for the system allows the recording."])

    def test_a_recorder_that_was_started_by_hand_is_not_asked_about_as_the_application(self):
        """It runs with the permissions of its terminal, and what macOS allows the
        application would not help it. What asks in the terminal's name is named, and the
        person has time to type it into another window and to answer there."""
        self.serve()
        self.clock.after(20, self.recorder)
        self.clock.after(300, lambda: self.recorder("recording"))
        code, out, err = self.first_run(job="Acme Ltd", yes=True, autostart=False, wait=False,
                                        system="darwin")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.allowed, [], "the application is not what records")
        self.assertInOrder(out, ["jobos client run", "macOS has to be asked",
                                 "that terminal's permissions",
                                 f"\n    {shlex.quote(str(self.program))}\n",
                                 "The recorder is recording the screen and the sound."])
        self.assertNotIn("jobos client allow", out)
        # What is left out of the pictures is said before, and there an older application is named.
        self.assertNotIn("helper application", out[out.index("macOS has to be asked"):])

    def test_a_person_who_leaves_the_terminal_without_a_permission_is_told_how_it_stands(self):
        self.serve()
        self.clock.after(20, self.recorder)
        code, out, _ = self.first_run(job="Acme Ltd", yes=True, autostart=False, wait=False,
                                      system="darwin")
        self.assertEqual(code, 0)
        self.assertInOrder(out, [str(self.program),
                                 "The recorder runs, but macOS does not let it record the screen."])

    def test_without_the_application_the_command_that_misses_it_is_asked_all_the_same(self):
        """`jobos client allow` then says that it is not there and how it is built."""
        self.program.unlink()
        self.serve()
        self.clock.after(20, self.recorder)
        code, out, _ = self.first_run(job="Acme Ltd", yes=True, autostart=False, wait=False,
                                      system="darwin")
        self.assertEqual((code, self.allowed), (0, ["consent_needed"]))
        self.assertNotIn(str(self.program), out)


if __name__ == "__main__":
    unittest.main()
