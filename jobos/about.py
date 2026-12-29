"""What the JobOS that runs knows of itself: what its package was installed from, and its
version with the commit of that install.

An installer that takes a package from somewhere else than a package index notes where it
took it from, in the file `direct_url.json` among the metadata of the installed package. The
packaging specifications fix the form of that file: the address, and for a Git repository
the commit that was installed. The line that installs the speech recognizer is made of the
address (`jobos.server.engines`), and the version that `jobos --version` and the server's
log give is made of the commit.

An install from the packed archive of a branch has an address in that file and no commit.
Its commit stands in a file beside this module, which Git fills in when it packs a tree
(`COMMIT_FILE`).

Nothing here reads the metadata until it is asked: that takes longer than most commands
take for everything else.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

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
