"""What installed packages name in an entry-point group.

A Python package adds something to JobOS by naming an object of its own in one of the groups
that JobOS reads, in its `pyproject.toml` for one. The names stand in the metadata of the
installed packages, so they are read without importing any package.
"""

from __future__ import annotations


def points(group: str) -> dict[str, list]:
    """The entry points of `group`, by their names. A name has several where more than one
    package registers it, or where one is read twice."""
    # Imported here and not above: it takes longer to import than most modules of JobOS, and
    # most commands of JobOS never read a group.
    from importlib import metadata
    found: dict[str, list] = {}
    for point in metadata.entry_points(group=group):
        found.setdefault(point.name, []).append(point)
    return found
