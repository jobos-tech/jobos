"""What the JobOS that runs knows of itself: what its package was installed from, and its
version with the commit of that install.

An installer that takes a package from somewhere else than a package index notes where it
took it from, in the file `direct_url.json` among the metadata of the installed package. The
packaging specifications fix the form of that file: the address, and for a Git repository
the commit that was installed. The line that installs the speech recognizer is made of the
address (`jobos.server.engines`), and the version that `jobos --version` and the server's
log give is made of the commit.

Nothing here reads the metadata until it is asked: that takes longer than most commands
take for everything else.
"""

from __future__ import annotations

import json
import re

from jobos import __version__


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


def version() -> str:
    """The version of the JobOS that runs, as `jobos --version` and the server's log give
    it: the version of the package and, after an install from a Git repository, the first
    seven characters of the commit that was installed, as in `0.0.1 (7f424b4)`.

    Every commit of the repository carries the same version of the package until a release
    changes it. The commit is therefore what tells the JobOS that is installed from the one
    that a server or a recorder loaded before an upgrade. An install from a directory or
    from a packed file has no commit in its metadata, and its version is that of the
    package alone. What the metadata gives as a commit is shown only where it is written
    as Git writes one.
    """
    try:
        commit = origin()["vcs_info"]["commit_id"]
    except (KeyError, TypeError):
        # Not installed from a repository, or a part of another form.
        commit = None
    if isinstance(commit, str) and re.fullmatch(r"[0-9a-f]{7,}", commit):
        return f"{__version__} ({commit[:7]})"
    return __version__
