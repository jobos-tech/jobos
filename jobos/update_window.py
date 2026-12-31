"""The window in which uv replaces JobOS on Windows, as every other command of JobOS meets it.

uv can replace no file there that a program has open. A `jobos` command that begins while uv works
has `jobos.exe` open and the Python of the tool, and uv then removes JobOS and cannot put the newer
one in its place. So the window (`jobos.update`) holds a file open for as long as uv can be at work,
its mark. A command that finds it held does nothing and says so, before it has loaded more than it
needs for that (`jobos.cli.main`).

Whether the window is still there is for Windows to say. It lets nobody remove a file that a
program has open, and closes the files of a program that ends, in whatever way that is. So a mark
that can be removed was left by a window that was closed or by a computer that was switched off. The
first command that looks removes it, and no such mark holds anybody back.
"""

from __future__ import annotations

import os
from pathlib import Path

from jobos import paths

SAYS = ("JobOS is being updated in the window that has opened, so this command has done nothing: "
        "run it again once that window asks for Enter.")
"""What a command says that does nothing because of the window."""

IN_USE = 32
"""ERROR_SHARING_VIOLATION: another program has the file open."""


def mark(dirs: paths.Dirs) -> Path:
    """The file that the window holds open."""
    return dirs.state / "update.window"


def at_work(mark: Path) -> bool:
    """Whether a window holds this mark. One that nobody holds is gone afterward. Whatever else
    keeps it from being removed holds nobody back: a recorder that did not start for it would
    record nothing until the next login."""
    try:
        os.unlink(mark)
    except OSError as error:
        return getattr(error, "winerror", None) == IN_USE
    return False
