"""What the JobOS that runs knows of itself: what its package was installed from, its version
with the commit of that install, and where uv has installed it.

An installer that takes a package from somewhere else than a package index notes where it
took it from, in the file `direct_url.json` among the metadata of the installed package. The
packaging specifications fix the form of that file: the address, and for a Git repository
the commit that was installed. The line that installs the speech recognizer is made of the
address (`jobos.server.engines`), and the version that `jobos --version` and the server's
log give is made of the commit.

An install from the packed archive of a branch has an address in that file and no commit.
Its commit stands in a file beside this module, which Git fills in when it packs a tree
(`COMMIT_FILE`).

uv keeps each tool in a directory of its own, with a receipt of what it installed there. A
person can have it keep them elsewhere than usual, and a uv that is not told so works on
another JobOS or on none (`tool_places`).

Nothing here reads the metadata until it is asked: that takes longer than most commands
take for everything else.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
from pathlib import Path, PurePosixPath, PureWindowsPath

from jobos import __version__

COMMIT_FILE = Path(__file__).with_name("commit.txt")
"""The file in which a packed archive of the repository carries its commit.

In the repository it holds the placeholder `$Format:%H$`, and `.gitattributes` gives it the
attribute `export-subst`. `git archive` then writes the full identifier of the commit that
it packs in the placeholder's place, and the code host packs the archive of a branch the
same way. In a clone the file holds the placeholder, and so it does after an install from
a Git repository or from a clone. It is package data, so that an installed JobOS has it.
"""


def origin() -> dict:
    """What the metadata of the installed JobOS says of where it was installed from: the
    object in its file `direct_url.json`.

    Empty where no package of JobOS is installed for this Python, as when it runs from a
    directory of its source, where the package has no such file, where the file cannot be
    read, and where it holds anything but a JSON object. What the object holds is not
    looked at here: a caller takes the parts that it needs, and has to expect each of them
    to be missing or of another form than the specifications give it.
    """
    try:
        # Imported here and not above, because importing it is the slow part.
        from importlib import metadata
        said = json.loads(metadata.distribution("jobos").read_text("direct_url.json"))
    except Exception:
        # No package, no file, a file that cannot be read, or text that is not JSON.
        return {}
    return said if isinstance(said, dict) else {}


def _packed(file: Path | None = None) -> str | None:
    """The commit that `COMMIT_FILE` names, or that `file` does, which is the same one of another
    JobOS. None where it names none: the file holds one where its content
    is the forty characters of a full identifier, with or without a line end, and nothing
    else. The placeholder of a clone is no commit, and a file that is missing or cannot be
    read names none."""
    try:
        text = (file or COMMIT_FILE).read_text(encoding="utf-8")
    except (OSError, ValueError):
        # No file, one that cannot be read, or bytes that are no text.
        return None
    found = re.fullmatch(r"([0-9a-f]{40})\n?", text)
    return found.group(1) if found else None


def version() -> str:
    """The version of the JobOS that runs, as `jobos --version` and the server's log give
    it: the version of the package and, where the install has a commit, the first seven
    characters of it, as in `0.0.1 (7f424b4)`.

    Every commit of the repository carries the same version of the package until a release
    changes it. The commit is therefore what tells the JobOS that is installed from the one
    that a server or a recorder loaded before an upgrade. After an install from a Git
    repository the metadata holds the commit, and it is shown where it is written as Git
    writes one. Otherwise the commit is the one in `COMMIT_FILE`, which holds one after an
    install from a packed archive of the repository. An install from a clone has neither,
    and its version is that of the package alone.

    The file says what was packed and not what runs: an archive that a person unpacked and
    changed still names the commit that it was packed from.
    """
    try:
        commit = origin()["vcs_info"]["commit_id"]
    except (KeyError, TypeError):
        # Not installed from a repository, or a part of another form.
        commit = None
    if not (isinstance(commit, str) and re.fullmatch(r"[0-9a-f]{7,}", commit)):
        commit = _packed()
    return f"{__version__} ({commit[:7]})" if commit else __version__


def _ours(entries: object) -> dict:
    """The table with the name `jobos` in `entries`, a list of uv's receipt, or an empty one
    where there is none."""
    for entry in entries if isinstance(entries, list) else []:
        if isinstance(entry, dict) and entry.get("name") == "jobos":
            return entry
    return {}


def tool_places() -> dict[str, str]:
    """The variables that make uv work where it has installed this JobOS: `UV_TOOL_DIR` with the
    directory that holds uv's tools, and `UV_TOOL_BIN_DIR` with the one that holds their
    commands.

    uv reads both from its environment, and without them it works in the directories that are
    usual for the account. JobOS can have been installed into others, as where another JobOS
    is in the usual ones already.

    The receipt of a tool lies in the directory that the tool runs from. Without one that can
    be read and that names JobOS there is no variable: JobOS then runs from a directory of its
    source, for one, or was installed with another program. The second is left out where the
    receipt does not give the whole path of the command `jobos`.
    """
    try:
        import tomllib      # which nothing else here needs
        with open(Path(sys.prefix) / "uv-receipt.toml", "rb") as file:
            tool = tomllib.load(file)["tool"]
        if not _ours(tool["requirements"]):
            return {}
    except Exception:
        # No receipt, one that is damaged, or one that another uv writes in another form.
        return {}
    places = {"UV_TOOL_DIR": str(Path(sys.prefix).parent)}
    path = _ours(tool.get("entrypoints")).get("install-path")
    if isinstance(path, str):
        # uv writes it with slashes on Windows as well.
        command = (PureWindowsPath if sys.platform == "win32" else PurePosixPath)(path)
        if command.is_absolute():
            places["UV_TOOL_BIN_DIR"] = str(command.parent)
    return places


def _usual_place() -> str | None:
    """The directory that holds uv's tools where no `UV_TOOL_DIR` names another, or None where
    it cannot be told."""
    if sys.platform == "win32":
        data = os.environ.get("APPDATA", "")
    else:
        data = os.environ.get("XDG_DATA_HOME", "")
        # The XDG specification says a relative path here is invalid and must be ignored.
        if not os.path.isabs(data):
            data = os.path.expanduser("~/.local/share")
    return os.path.join(data, "uv", "tools") if os.path.isabs(data) else None


def in_uvs_place(environment: Path) -> bool:
    """Whether this is the directory in which uv, as it works in this terminal, keeps JobOS.

    That tells a JobOS of uv's where the receipt is missing, as after an install that uv could not
    finish. uv upgrades none without a receipt, and installs one anew only where it is forced."""
    tools = os.environ.get("UV_TOOL_DIR") or _usual_place()     # an empty one is none to uv
    try:
        return tools is not None and os.path.samefile(os.path.join(tools, "jobos"), environment)
    except OSError:
        return False        # no tool of that name is there


def named_places() -> dict[str, str]:
    """The variables of `tool_places` that a line for a person's terminal has to name. There are
    none where uv works in the right directory without them, which is so for nearly everybody.

    A JobOS in another directory than the usual one names them always, also where this process
    has them in its environment, because the terminal in which the line is typed can lack them.
    One in the usual directory names them only where `UV_TOOL_DIR` of this process leads to
    another: typed in the terminal that has it, the line would reach the JobOS there. Where the
    usual directory cannot be told the variables are named: the line is longer then, and does
    the right thing.
    """
    places, usual = tool_places(), _usual_place()
    told = os.environ.get("UV_TOOL_DIR") or usual       # an empty one is none to uv
    try:
        # The file system knows one directory under two spellings: through a link, and on
        # Windows in upper and in lower case.
        if places and usual and all(os.path.samefile(places["UV_TOOL_DIR"], one)
                                    for one in (usual, told)):
            return {}
    except OSError:
        pass        # one of the two is not there, so it is another than this one
    return places


def for_powershell(text: object) -> str:
    """`text` as one word of PowerShell, which reads everything between two of its single
    quotation marks as it stands. Besides the plain mark it takes four typographic ones for
    such a mark, and two of any in a row for one that belongs to the text."""
    return "'" + re.sub("(['\u2018\u2019\u201a\u201b])", r"\1\1", str(text)) + "'"


def powershell_lines(variables: dict[str, str]) -> list[str]:
    """The statements that set these variables in PowerShell, one for each. They hold until its
    window is closed: it has no form that sets a variable for one program."""
    return [f"$env:{name} = {for_powershell(value)}" for name, value in variables.items()]


def line_start() -> str:
    """What a line for a person's terminal begins with, so that uv works on this JobOS: the
    variables of `named_places` as the shell of this system sets them, or nothing where there
    are none.

    It belongs directly before the program that is to get them. A shell of Linux or macOS sets
    them for that one program, and not for the next one of a pipe.
    """
    places = named_places()
    if sys.platform == "win32":
        return "".join(f"{line}; " for line in powershell_lines(places))
    return "".join(f"{name}={shlex.quote(place)} " for name, place in places.items())
