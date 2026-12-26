"""What installed packages name in an entry-point group.

A Python package adds something to JobOS by naming an object of its own in one of the groups
that JobOS reads, in its `pyproject.toml` for one. The names stand in the metadata of the
installed packages, so they are read without importing any package. The metadata of a package
can be damaged, for one because the disk was full when it was installed. That costs the names
of this package and of no other (`Unread`).
"""

from __future__ import annotations

from typing import Any


class Unread(Exception):
    """The entry points of some installed packages cannot be read.

    `points` has those of all the others, as the function `points` returns them. `packages`
    has the damaged ones, in the order of their names: what each is called in a sentence, and
    the error that reading it raised.
    """

    def __init__(self, points: dict[str, list], packages: list[tuple[str, Exception]]):
        super().__init__(points, packages)
        self.points = points
        self.packages = sorted(packages, key=lambda package: package[0])

    def says(self, what: str) -> str:
        """The sentence for the person, without its full stop. `what` is the word for what a
        package registers in the group. Whether a damaged one registers any cannot be told."""
        names = [name for name, _ in self.packages]
        errors = "; ".join(dict.fromkeys(_said(error) for _, error in self.packages))
        if len(names) == 1:
            return (f"What {names[0]} registers could not be read, so any {what} that it brings "
                    f"is missing here: install that package anew ({errors})")
        return (f"What {', '.join(names[:-1])} and {names[-1]} register could not be read, so "
                f"any {what} that they bring is missing here: install each of them anew "
                f"({errors})")


def _said(error: Exception) -> str:
    """Python's words for an error: its kind and its text, on one line, cut to 300 characters
    and without a full stop."""
    text = " ".join(str(error).split())[:300].rstrip(".")
    return f"{type(error).__name__}: {text}" if text else type(error).__name__


def _told(package: Any, what: str) -> Any:
    """What an installed package says of itself, None where its metadata lacks that or cannot
    be read."""
    try:
        return getattr(package, what) or None
    except Exception:
        return None


def _called(package: Any) -> str:
    """What a damaged package is called in a sentence: its name and its version, as far as its
    metadata gives them, and the place of the metadata where that gives no name."""
    name, version, place = (_told(package, what) for what in ("name", "version", "_path"))
    if name:
        return " ".join(filter(None, ["the package", name, version]))
    return f"the package whose metadata lies in {place}" if place else "an unnamed package"


def points(group: str) -> dict[str, list]:
    """The entry points of `group`, by their names. A name has several where more than one
    package registers it, or where one is read twice. Raises `Unread` where those of a package
    cannot be read.

    `importlib.metadata.entry_points` fails as a whole where one package is damaged, so the
    packages are read one by one here. Otherwise this gives what that function gives: the
    packages come in the order in which Python finds them, and of one that is found twice the
    first counts, which is the one that Python imports from.
    """
    # Imported here and not above: it takes longer to import than most modules of JobOS, and
    # most commands of JobOS never read a group.
    from importlib import metadata
    found: dict[str, list] = {}
    unread: list[tuple[str, Exception]] = []
    seen = set()
    for package in metadata.distributions():
        # The name by which Python tells packages apart, for which it has no public attribute.
        # A package that has none is taken for one that was not found before.
        name = _told(package, "_normalized_name")
        if name in seen:
            continue
        if name:
            seen.add(name)
        try:
            named = [point for point in package.entry_points if point.group == group]
        except Exception as error:
            unread.append((_called(package), error))
            continue
        for point in named:
            found.setdefault(point.name, []).append(point)
    if unread:
        raise Unread(found, unread)
    return found
