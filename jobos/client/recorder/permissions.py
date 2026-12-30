"""What a desktop on Wayland has allowed for the next time: the tokens with which its portal opens a
session again without a question (`jobos.client.recorder.linux`).

A permission is for the screens that the person chose. GNOME opens it where all of them are there.
It uses a token up that it gets while one of them is missing, and shows its dialog. So where several
screens can be chosen there is a permission for each set of them that was allowed, as for a laptop
by itself and for the same one at its dock, and none is asked for without its screens. KDE does the
same with a token. One screen is chosen there, so a permission is for the monitors that were on at
the choice, and for the chosen one without the others.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from jobos import files

LIST = "portal-tokens.json"
"""The file beside the one with the token that has the permissions for each set of screens."""

Kept = tuple[list[str] | None, str]
"""The names of the screens of a permission, None where nobody knows them, and its token."""


class Permissions:
    """The token in the file `path`, and with `several` those for each set of screens.

    The file has the latest token and nothing else, also with `several`, because a JobOS from before
    the list can be installed again and reads it so. A token in it that is not on the list is from
    such a one, which has used up the first on the list to get it. So it takes the place of that one
    and has its screens until an opening tells others. A list stays in use, also when `several` is
    over."""

    def __init__(self, path: Path, several: bool) -> None:
        self.path, self.list = path, path.with_name(LIST)
        self.several = several or self.list.exists()

    def kept(self) -> list[Kept]:
        """All of them, with the latest first."""
        latest = self.path.read_text().strip() if self.path.exists() else ""
        found: list[Kept] = []
        if self.several and self.list.exists():
            try:
                found = [(names, str(token)) for names, token in json.loads(self.list.read_text())]
            except (ValueError, TypeError):
                pass        # a damaged list allows nothing, and the next permission replaces it
        if latest and latest not in [token for _, token in found]:
            found[:1] = [(found[0][0] if found else None, latest)]
        return found

    def token(self, there: list[str]) -> str:
        """The one to open a session with while the screens `there` are on: that with the most
        screens among those whose screens are all there. One whose screens nobody knows comes last.
        Empty where there is none."""
        return _best(self.kept(), there)

    def save(self, token: str, names: list[str] | None, used: str,
             alone: list[str] | None = None) -> None:
        """Keep `token`, which came with a session of the screens `names`, in the place of the one
        that was `used` for it and of an earlier one for the same screens. A token is good for one
        use. Where it is good for some of the screens without the others, those are `alone`."""
        new = [names] if alone is None or sorted(alone) == sorted(names or ()) else [names, alone]
        taken = [sorted(one or ()) for one in new]
        self._write([*((one, token) for one in new), *(
            (one, old) for one, old in self.kept()
            if old not in (used, token) and sorted(one or ()) not in taken)])

    def give_way(self, token: str, there: list[str]) -> bool:
        """Take the one off the list with which the desktop has opened nothing while the screens
        `there` were on, where another one fits. Returns whether one does. The last one stays: with
        it the desktop asks the person."""
        others = [one for one in self.kept() if one[1] != token]
        if not _best(others, there):
            return False
        self._write(others)
        return True

    def forget(self) -> None:
        for file in (self.list, self.path):
            file.unlink(missing_ok=True)

    def _write(self, kept: list[Kept]) -> None:
        # In this order: where the second write does not come, the list is one behind, as after a
        # JobOS that does not know it.
        files.write_atomic(self.path, kept[0][1], private=True)
        if self.several:
            files.write_atomic(self.list, json.dumps(kept), private=True)


def _best(kept: list[Kept], there: list[str]) -> str:
    fits = [(len(names or ()), token) for names, token in kept
            if not names or not Counter(names) - Counter(there)]
    return max(fits, key=lambda one: one[0])[1] if fits else ""
