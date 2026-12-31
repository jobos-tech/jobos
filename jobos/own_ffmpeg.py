"""The ffmpeg that JobOS fetches itself, on a Windows that has no `winget`.

JobOS records through ffmpeg, and Windows comes without one. `winget` installs it where there is a
`winget`. A new Windows can be without that, and so can one in a virtual machine or that of a
company without the Microsoft Store. To install `winget` first would take several servers more, and
each of them can fail. So JobOS fetches one archive from GitHub and takes the programs out of it.

The archive is named here with its size and its digest, so JobOS takes this file and no other. It is
one of the builds for Windows that https://ffmpeg.org points to, of the release from which `winget`
installs as well.

It comes the way of all that JobOS fetches (`jobos.network`): through the proxy of the system, and
from a server whose certificate the system trusts. It lies in a directory of JobOS's own, which
`programs.find` knows and `jobos uninstall` removes. Nothing is installed, no administrator is
needed, and the `PATH` stays as it is.
"""

from __future__ import annotations

import contextlib
import hashlib
import http.client
import os
import shutil
import socket
import ssl
import time
import zipfile
from pathlib import Path
from typing import BinaryIO, Callable, Iterator
from urllib import parse

from jobos import files, network, programs

VERSION = "9.1"
MAKERS = "https://github.com/GyanD/codexffmpeg"
_FOLDER = f"ffmpeg-{VERSION}-essentials_build"
ADDRESS = f"{MAKERS}/releases/download/{VERSION}/{_FOLDER}.zip"
BYTES = 119_467_219
SHA256 = "b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd"
"""The digest that GitHub names for the file. In the list of `winget` the package
`Gyan.FFmpeg.Essentials` has the same."""

_ARCHIVE = "ffmpeg.zip"
_HALF = "ffmpeg.part"
"""The name of the program until it is whole. By its own name it is found and started."""

TAKEN = {f"{_FOLDER}/LICENSE": "LICENSE", f"{_FOLDER}/bin/ffprobe.exe": "ffprobe.exe",
         f"{_FOLDER}/bin/ffmpeg.exe": _HALF}
"""What is taken out of the archive, and the name under which it is written. The rest is a player
and documentation. No name in the archive says where a file goes."""

ON_THE_DISK = 221_000_000
"""How many bytes that takes."""

ROOM = 341_000_000
"""How many it takes together with the archive, which is there until all is unpacked."""

SECONDS = 15
"""How long a server is waited for at each step. On Windows Python hears a Ctrl-C only after it."""

WAITS = (1, 2, 4, 8, 16)
"""The seconds before each try to go on with a file of which a part has come. A connection that is
lost for a moment is back by then. The first piece that comes begins the row anew."""

HOPS = 5
"""How many addresses are asked for one answer. GitHub sends on to the place where the file lies."""

PIECE = 65536

_FACTS = (f"version {VERSION} from {MAKERS}, one of the builds for Windows that https://ffmpeg.org "
          f"points to. These are {BYTES // 1_000_000} MB, which take a minute or two, and "
          f"{ON_THE_DISK // 1_000_000} MB on the disk. It is for JobOS in your account alone: "
          "nothing else is installed, and no administrator is needed.")
OFFER = ("This Windows has no `winget`, which would install ffmpeg, so JobOS fetches it itself: "
         + _FACTS)
BY_THE_SETUP = ("This Windows has no `winget`, which would install ffmpeg. `jobos setup` fetches "
                "it: " + _FACTS)
"""What the setup says before it fetches ffmpeg, and what a command says that does not fetch it."""


def by_hand(settings: Path) -> str:
    """How a person has an ffmpeg whom GitHub gives none, with the file of the recorder's `settings`
    and what is to stand there. The makers have the same programs on a server of their own."""
    return ("The other way is by hand: `ffmpeg-release-essentials.zip` from "
            "https://www.gyan.dev/ffmpeg/builds/ has it too. Unpack that and name the place of its "
            f"`ffmpeg.exe` in {settings}, a file that you may have to make: "
            '{"ffmpeg": "C:/ffmpeg/bin/ffmpeg.exe"}')


class Failed(Exception):
    """ffmpeg was not fetched. The text is a sentence that says why, without its last period."""


def bring(tell: Callable[[str], None], system: str | None = None) -> Path:
    """Fetch ffmpeg, and return the directory in which it is then (`programs.fetched`). `tell` is
    given a short row each time that there is something new to say of how far it is.

    Raises `Failed` where it could not be fetched. However this ends, nothing that is half done is
    left. A process that is killed leaves it, and the next one removes it before it begins."""
    from jobos.update import _refused       # which uses the module of the server and of the setup

    place, whole = programs.fetched(system), False
    try:
        _clear(place)
        files.private_dir(place)
        free = shutil.disk_usage(place).free
        if free < ROOM:
            raise Failed(f"ffmpeg could not be fetched: there is too little room for it. "
                         f"{free // 1_000_000} MB are free on the disk of {place.parent}, and "
                         f"{ROOM // 1_000_000} MB are needed until it is unpacked")
        with open(place / _ARCHIVE, "w+b") as file:
            _Fetch(file, tell).run()
            tell("ffmpeg: unpacking it.")
            _unpack(file, place)
        files.remove(place / _ARCHIVE)
        files.patiently(os.replace, place / _HALF, place / "ffmpeg.exe")
        whole = True
        return place
    except OSError as error:
        raise Failed(f"ffmpeg could not be fetched: {_refused(error)}") from error
    finally:
        if not whole:
            with contextlib.suppress(OSError):
                _clear(place)


def _clear(place: Path) -> None:
    """Remove what JobOS writes into its directory, and the directory unless somebody else has put
    something there."""
    for name in (_ARCHIVE, *TAKEN.values(), "ffmpeg.exe"):
        files.remove(place / name)
    with contextlib.suppress(OSError):
        os.rmdir(place)


def _unpack(file: BinaryIO, place: Path) -> None:
    """Take out of the archive what JobOS needs of it (`TAKEN`)."""
    with zipfile.ZipFile(file) as archive:
        for name, to in TAKEN.items():
            with archive.open(name) as packed, open(place / to, "wb") as made:
                shutil.copyfileobj(packed, made, 1 << 20)
                made.flush()
                files.sync(made.fileno())       # a loss of power leaves no program of zeros


class _Fetch:
    """One fetch of the archive into the empty `file`. `tell` is as for `bring`."""

    def __init__(self, file: BinaryIO, tell: Callable[[str], None]) -> None:
        self.file, self.tell = file, tell
        self.host = ""
        """The server that was asked last."""
        self._row = ""

    def run(self) -> None:
        """Return once `file` is the archive that JobOS knows, and raise `Failed` where it cannot
        be. A connection that breaks off is made anew, and goes on with what is missing. That is
        given up after some tries in which nothing more has come than before, and at once where
        nothing has come at all: somebody waits for it then, and can have it tried again."""
        farthest, waits = 0, iter(WAITS)
        while True:
            why = self._go_on()
            have = self.file.tell()
            if have == BYTES:
                break
            if have > farthest:
                farthest, waits = have, iter(WAITS)
            seconds = next(waits, None) if farthest else None
            if seconds is None:
                raise Failed(f"ffmpeg could not be fetched from {self.host}: {why}")
            self._say("ffmpeg: waiting for the network.")
            time.sleep(seconds)
        self.file.seek(0)
        if hashlib.file_digest(self.file, "sha256").hexdigest() != SHA256:
            raise self._another()

    def _say(self, row: str) -> None:
        if row != self._row:
            self.tell(row)
        self._row = row

    def _another(self) -> Failed:
        return Failed(f"ffmpeg could not be fetched: what {self.host} gave is another file than "
                      "the one that JobOS knows")

    def _go_on(self) -> str:
        """Fetch what `file` still lacks, as far as one connection brings it. Returns why it broke
        off, for the end of a sentence."""
        try:
            with self._answer() as answer:
                if answer.status == 200:        # the whole file, also where the rest was asked for
                    self.file.seek(0)
                have = self.file.tell()
                if answer.length not in (None, BYTES - have):
                    raise self._another()
                while piece := answer.read1(PIECE):
                    self._keep(piece)
        except (OSError, http.client.HTTPException) as error:
            return _why(error)
        return _CUT

    def _keep(self, piece: bytes) -> None:
        """Write what has come. An error of the disk is none of the connection."""
        from jobos.update import _refused

        try:
            self.file.write(piece)
        except OSError as error:
            raise Failed(f"ffmpeg could not be fetched: {_refused(error)}") from error
        have = self.file.tell()
        if have > BYTES:
            raise self._another()
        self._say(f"ffmpeg: fetched {have // 1_000_000} of {BYTES // 1_000_000} MB.")

    @contextlib.contextmanager
    def _answer(self) -> Iterator[http.client.HTTPResponse]:
        """The answer to a request for the file, from the first byte on that is missing. GitHub
        names a place for it that holds for some minutes, so it is asked anew each time."""
        have, address = self.file.tell(), ADDRESS
        headers = {"User-Agent": "jobos", **({"Range": f"bytes={have}-"} if have else {})}
        for _ in range(HOPS):
            url = parse.urlsplit(address)
            self.host = url.hostname or ""
            with contextlib.closing(network.connection(self.host, SECONDS)) as connection:
                try:
                    connection.connect()
                except ssl.SSLCertVerificationError:
                    if not network.have_windows_ask(self.host, SECONDS):
                        raise
                    connection.connect()
                connection.request("GET", parse.urlunsplit(("", "", url.path, url.query, "")),
                                   headers=headers)
                answer = connection.getresponse()
                if answer.status in (200, 206):
                    yield answer
                    return
                if not (300 < answer.status < 400 and answer.headers["Location"]):
                    raise OSError(None, f"it answered {answer.status} {answer.reason}")
                address = parse.urljoin(address, answer.headers["Location"])
        raise OSError(None, "it sends on again and again")


_CUT = "the connection was cut"


def _why(error: Exception) -> str:
    """Why nothing more came, for the end of a sentence that names the server."""
    if isinstance(error, TimeoutError):
        return f"no answer in {SECONDS} seconds"
    if isinstance(error, ssl.SSLCertVerificationError):
        return f"its certificate was refused: {error.verify_message}"
    if isinstance(error, socket.gaierror):
        return "its address was not found, as without a network"
    if isinstance(error, http.client.HTTPException | ssl.SSLEOFError):
        return _CUT
    return getattr(error, "strerror", None) or str(error) or _CUT
