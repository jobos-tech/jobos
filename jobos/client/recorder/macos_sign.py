"""The certificate of this Mac, with which JobOS signs the helper application that it builds.

macOS ties what a person has allowed an application to the application's signature. An ad hoc
signature stands for one exact build, so an update that changes the application has macOS ask for
the screen and the microphone again, and nothing is recorded until somebody at the Mac has answered.
For an application that is signed with a certificate macOS goes by the certificate, whichever build
it is. The certificate need not be one that anybody trusts, but it has to be the same one each time.
So JobOS makes one on the Mac, once, with the programs that macOS brings, and keeps it.

The certificate and its key are in a keychain file of their own, in the directory `signing` of
JobOS's configuration, and the password of that file lies beside it. The password keeps nobody from
the key who can read this account's files. It is there because a keychain has one.

Nobody knows that password, so no program may ever have macOS ask the person for it. macOS locks the
file at every login, and it asks as soon as a program wants the key of a locked one. The question
outlives the program that brought it up, so a limit of time is no help against it. `security` itself
asks as well where it is to tell whether a file is open. An unlocking asks nothing and says at once
whether it went well. So the file is unlocked each time before it is used, in the session in which
it is used, and whatever could ask is started only after an unlocking without a complaint.

The file is not in the account's list of keychains, because any program that looks through that list
could then have macOS ask for the password. But the `codesign` of macOS 15 and 26 finds a
certificate only in a file that is in the list, also where it is told the file. The list belongs to
the home directory that a program runs in. So `codesign` gets one of its own, `home` beside the
file, whose list has this one file, and the account's list is left alone.
"""

from __future__ import annotations

import os
import re
import secrets
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import NamedTuple

from jobos import files, paths

DIRECTORY, KEYCHAIN, PASSWORD = "signing", "jobos-signing.keychain-db", "password"
"""The directory of all this in JobOS's configuration, and its two files. The password is written
last, so a keychain without one is one whose making was broken off."""

HOME = "home"
"""The directory beside these two files that is the home directory of `codesign`."""

OPENSSL = "/usr/bin/openssl"
"""The one of macOS. Another one, which can come first on the `PATH`, can write the key in a form
that `security` does not read."""

REQUEST = """\
[req]
distinguished_name = dn
x509_extensions = ext
prompt = no
[dn]
CN = JobOS on this Mac
[ext]
keyUsage = critical, digitalSignature
extendedKeyUsage = critical, codeSigning
basicConstraints = critical, CA:false
"""
"""What `openssl` is told about the certificate: its name, and that it is for signing code."""

DAYS = 7300
"""How long the certificate is valid. Every new one has macOS ask the person once more."""

ROOM = 262_144
"""How many bytes the disk has to take before a certificate is deleted for a new one. The keychain
file with a certificate has 25,788 on macOS 27.2, and the other files of a making are smaller. This
is about ten times as much."""

SECONDS = 20
"""How long a program may take. Each of them is done in a moment. One that is not would keep the
recorder of a build ended."""


class Unusable(Exception):
    """There is no certificate to sign with. The text says why, as a part of a sentence."""


class _NoAnswer(Unusable):
    """A program could not be started or did not end, or `codesign` could not be given its home
    directory. That says nothing about the certificate."""


class Identity(NamedTuple):
    """The certificate of this Mac, by its SHA-1, and the keychain file that it is in."""

    sha1: str
    keychain: Path

    @property
    def home(self) -> Path:
        """The home directory for the `codesign` that signs with this certificate, and for no other
        program. `identity` has brought it in order."""
        return self.keychain.with_name(HOME)

    def has_signed(self, app: Path) -> bool:
        """Whether the application at `app` is signed with this certificate. What macOS allows such
        a one holds for the next build that is signed with it, too."""
        return f'H"{self.sha1.lower()}"' in requirement(app)


def requirement(app: Path) -> str:
    """What macOS goes by when it looks up what it allows the application at `app`, in the words
    of `codesign`: the certificate that signed it, and of an ad hoc signature the hash of the one
    build that was signed. Empty where the application has no signature that can be read."""
    try:
        return _run("codesign", "-d", "-r-", str(app)).stdout.strip()
    except Unusable:
        return ""


def identity(dirs: paths.Dirs) -> Identity:
    """The certificate of this Mac, ready to sign with: the programs of this session can use it
    from now on without a question.

    It is made where there is none, and where the one that is there cannot be used any more: a file
    is gone or damaged, the password does not open the keychain, or nothing can be signed with it.
    Raises `Unusable` where none can be made either, and leaves nothing of it then.

    The one that is there can be whole, and a new one would have macOS ask the person once more. So
    it is kept, and `Unusable` raised, where a program that looks at it cannot be started or does
    not end, and where nothing can be written, on a full disk or in a directory that takes no
    change.
    """
    place = dirs.config / DIRECTORY
    try:
        try:
            return _opened(place)
        except _NoAnswer:
            raise
        except Unusable:
            if place.is_dir():
                _find_room(place)
    except OSError as error:
        raise Unusable(_refused(error)) from None
    try:
        _make(place)
        return _opened(place)
    except (Unusable, OSError) as error:
        _delete(place)
        raise Unusable(_refused(error) if isinstance(error, OSError) else str(error)) from None


def is_there(dirs: paths.Dirs) -> bool:
    """Whether the keychain with the certificate of this Mac is there. Where it still is once
    `identity` has raised `Unusable`, the certificate was kept and cannot be used at this moment."""
    return os.path.lexists(dirs.config / DIRECTORY / KEYCHAIN)


def remove(dirs: paths.Dirs) -> list[str]:
    """Delete the certificate of this Mac with its key and its directory. Returns what the system
    refused, a part of a sentence for each, and nothing where nothing of it is left.

    The application that it has signed stays as it is and keeps what macOS allows it. The next
    build makes another certificate, and macOS then asks the person again.
    """
    return _delete(dirs.config / DIRECTORY)


def _opened(place: Path) -> Identity:
    """The certificate at `place`, with its keychain unlocked, once it has signed something. Raises
    `Unusable` where it does not come to that, and `OSError` where the file that it was to sign
    could not be written."""
    keychain = place / KEYCHAIN
    try:
        word = re.fullmatch(rb"([0-9a-f]+)\s*", (place / PASSWORD).read_bytes())
    except OSError:
        word = None
    if word is None:
        raise Unusable("the password of its keychain is gone")
    _tell(word[1].decode(), "unlock-keychain -p {word} {}", keychain)
    # Without -v, which leaves out a certificate that nobody trusts.
    listed = _ask("security", "find-identity", "-p", "codesigning", str(keychain))
    found = re.search(r"\) ([0-9A-F]{40}) ", listed)
    if not found:
        raise Unusable("its keychain holds no certificate")
    own = Identity(found[1], keychain)
    _give_home(own)
    # A build fails with its signature. So whether the certificate signs anything is tried on a
    # small file before, while another certificate can still be made.
    with _directory(place) as work:
        Path(work, "trial").write_text("JobOS\n", encoding="utf-8")
        _sign(own, "trial", cwd=work)
    return own


def _give_home(own: Identity) -> None:
    """Bring the home directory of `codesign` in order: its list of keychains has the file of `own`
    alone. That is done before each use, because the directory of all this can have been moved, and
    a JobOS from before has made none. Raises `_NoAnswer` or `OSError` where it fails."""
    own.home.mkdir(mode=0o700, exist_ok=True)
    (own.home / "Library" / "Preferences").mkdir(parents=True, exist_ok=True)
    listing = "security", "list-keychains", "-d", "user"
    try:
        _ask(*listing, "-s", str(own.keychain), home=own.home)
        listed = _ask(*listing, home=own.home).strip()
    except Unusable as error:
        raise _NoAnswer(str(error)) from None
    # Where `security` cannot write the list, it says nothing of it. It prints the path without the
    # links in it, and one that is not plain in another form, which is taken for that of the file.
    plain = re.fullmatch(r'"([^"\\]*)"', listed)
    if not listed or plain and os.path.realpath(plain[1]) != os.path.realpath(own.keychain):
        raise _NoAnswer(f"`security` wrote no list of keychains for `codesign` in {own.home}")


def _sign(own: Identity, what: str, cwd: str | None = None) -> None:
    """Sign the file or the application `what` with `own`. Raises `Unusable` where that fails."""
    _ask("codesign", "--force", "--timestamp=none", "--keychain", str(own.keychain), "-s", own.sha1,
         what, cwd=cwd, home=own.home)


def _find_room(place: Path) -> None:
    """Write a file as large as `ROOM` beside `place`, and remove it again. Raises `OSError` where
    the disk or the directory does not take it."""
    room = place.with_name(f".{DIRECTORY}-room")
    try:
        files.write_atomic(room, bytes(ROOM), private=True)
    finally:
        room.unlink(missing_ok=True)


def _make(place: Path) -> None:
    """Make the certificate at `place`, in the stead of what is there. Raises `Unusable` or
    `OSError` where that fails, and can leave a part of it then."""
    refused = _delete(place)
    if refused and not place.is_dir():
        raise Unusable(refused[-1])
    keychain, word = place / KEYCHAIN, secrets.token_hex(24)
    before = _of_the_account()
    try:
        with _directory(place) as work:
            # The key is in this directory as it is until the keychain has taken it.
            Path(work, "password").write_text(word, encoding="utf-8")
            Path(work, "request").write_text(REQUEST, encoding="utf-8")
            _ask(OPENSSL, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", "key.pem",
                 "-out", "certificate.pem", "-days", str(DAYS), "-config", "request", cwd=work)
            _ask(OPENSSL, "pkcs12", "-export", "-inkey", "key.pem", "-in", "certificate.pem",
                 "-out", "both.p12", "-passout", "file:password", cwd=work)
            _tell(word, "create-keychain -p {word} {}", keychain)
            _tell(word, "unlock-keychain -p {word} {}", keychain)
            # Without an option the file does not lock itself, neither after a time nor in a sleep.
            _tell(word, "set-keychain-settings {}", keychain)
            _tell(word, "import {} -k {} -P {word} -T /usr/bin/codesign", Path(work, "both.p12"),
                  keychain)
            # Both this list and the program after -T have to name `codesign`, or it has macOS ask
            # the person whether it may use the key.
            _tell(word, "set-key-partition-list -S apple-tool:,apple:,codesign: -s -k {word} {}",
                  keychain)
    finally:
        _put_back(before)
    files.write_atomic(place / PASSWORD, word, private=True)


def _delete(place: Path) -> list[str]:
    """Delete the keychain, by macOS's own command, which takes it from the account's list of
    keychains as well, and then the directory with whatever is in it. Returns what was refused."""
    refused = []
    if os.path.lexists(place / KEYCHAIN):
        try:
            _ask("security", "delete-keychain", str(place / KEYCHAIN))
        except Unusable as error:
            refused.append(str(error))
    try:
        shutil.rmtree(place)
    except OSError as error:
        refused.append(_refused(error))
    return refused if os.path.lexists(place) else []


# -- the account's own keychains --------------------------------------------------------------

def _of_the_account() -> dict[str, list[str]]:
    """The account's own list of keychains and its default one, by the commands of `security` that
    show and set them, with a line for each keychain as they print it."""
    said = {"list-keychains": _ask("security", "list-keychains", "-d", "user"),
            # It fails where there is none, as in an account that nobody has signed in to at the
            # screen.
            "default-keychain": _run("security", "default-keychain", "-d", "user").stdout}
    return {name: [line.strip() for line in lines.splitlines()] for name, lines in said.items()}


def _put_back(before: dict[str, list[str]]) -> None:
    """Take the new keychain out of the account's list, and from the place of its default one, where
    macOS has put it there. In the list, any program that looks for a password would have macOS ask
    the person to open this file too. Raises `Unusable` where it does not go."""
    known = {line for lines in before.values() for line in lines}
    for name, lines in _of_the_account().items():
        if set(lines) <= known:
            continue
        # A path that is not plain is printed in another form. Such a list is not written back.
        plain = [re.fullmatch(r'"([^"\\]*)"', line) for line in before[name]]
        if all(plain):
            _ask("security", name, "-d", "user", "-s", *[line[1] for line in plain])
        if not set(_of_the_account()[name]) <= known:
            raise Unusable("macOS keeps the new keychain in the account's list of keychains")


# -- the programs -----------------------------------------------------------------------------

def _directory(place: Path) -> tempfile.TemporaryDirectory:
    """A directory for the files of one step, inside `place`. This account alone can open either."""
    return tempfile.TemporaryDirectory(dir=files.private_dir(place), prefix=".new-")


def _run(*words: str, told: str = "", cwd: str | None = None,
         home: Path | None = None) -> subprocess.CompletedProcess:
    """Run a program, which reads `told` and has no terminal to ask in, with the home directory
    `home` or else the account's. The files that it makes are this account's alone. Raises
    `_NoAnswer` where it cannot be started or does not end."""
    name = os.path.basename(words[0])
    try:
        return subprocess.run(words, input=told, capture_output=True, encoding="utf-8",
                              errors="replace", cwd=cwd, timeout=SECONDS, umask=0o077,
                              start_new_session=True,
                              env={**os.environ, "HOME": str(home)} if home else None)
    except subprocess.TimeoutExpired:
        raise _NoAnswer(f"`{name}` did not end within {SECONDS} seconds") from None
    except OSError as error:
        raise _NoAnswer(f"`{name}` could not be started: {error.strerror}") from None


def _ask(*words: str, told: str = "", cwd: str | None = None, home: Path | None = None) -> str:
    """What a program prints. Raises `Unusable` with its last complaint where it fails."""
    name, done = os.path.basename(words[0]), _run(*words, told=told, cwd=cwd, home=home)
    said = done.stderr.strip().splitlines()
    complaints = [line for line in said if line.startswith(f"{name}: ")]
    # Of a command that it has read, `security` ends with the status. A complaint about it counts by
    # itself as well, because what comes after an unlocking that failed has macOS ask the person.
    if done.returncode == 0 and not (told and complaints):
        return done.stdout
    said = complaints or said
    raise Unusable(f"`{name}` said: {said[-1].removeprefix(f'{name}: ').rstrip('.')}" if said else
                   f"`{name}` ended with status {done.returncode}")


def _tell(word: str, command: str, *named: Path) -> None:
    """Have `security` carry out a command with the password `word`. It reads the command from its
    standard input, because every program of this Mac can read the command line of another one.
    `{word}` and each `{}` in the command stand for the password and for a path. Raises `Unusable`
    where it complains."""
    for path in named:
        if re.search(r'["\\\x00-\x1f]', str(path)):
            raise Unusable(f"`security` cannot be told the path {str(path)!r}")
    try:
        _ask("security", "-i", told=command.format(
            *(f'"{path}"' for path in named), word=f'"{word}"') + "\n")
    except Unusable as error:
        raise type(error)(str(error).replace(word, "...")) from None


def _refused(error: OSError) -> str:
    return (paths.refused(error) or error.strerror or str(error)).rstrip(".")
