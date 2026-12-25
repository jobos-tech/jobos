"""Passes that installed packages add to the server.

A pass is work that the running server has done with the recordings beside what it does by
itself. A Python package adds one by naming it in the entry-point group `jobos.passes`, in its
`pyproject.toml` for one:

    [project.entry-points."jobos.passes"]
    minutes = "jobos_pass_minutes:Minutes"

The setting `passes` in `server.json` says which passes run. It is an object whose keys are
the names of entries, and the value of each is an object of options that belongs to that pass
alone:

    {"passes": {"minutes": {"every": 60}}}

The code of an installed package runs with the server's rights, so it is the person's setting
that makes it run and not its presence. The group is read as that of the engines is
(`jobos.server.engines`): from the metadata of the installed packages, which imports none of
them, and once, when the server starts. A name that is registered more than once is used from
no package. This interface may change until JobOS has a first release.

`registered` says what there is, and `listed` which of it the settings name.
"""

from __future__ import annotations

from jobos import entrypoints
from jobos.server import engines

GROUP = "jobos.passes"
"""The entry-point group in which an installed package names its passes."""


def options(settings: dict) -> dict[str, dict]:
    """The `passes` part of the server's settings: the options of each pass that they name,
    by the name; empty where they name none."""
    return settings.get("passes") or {}


def _unused(name: str, packages: list[str]) -> str | None:
    """Why the name that `packages` register is not used, None where it is."""
    if len(packages) > 1:
        return (f"The name {name} is registered more than once, by {engines._and(packages)}, so "
                "it is used from none of them. Uninstall all but one.")
    return None


def registered() -> tuple[list[engines.Entry], str | None]:
    """The names that installed packages register in the group, in their order, and None. Where
    the group could not be read there are no names, and one sentence says why.

    The group is read anew by each call. That loads no pass and runs nothing of any package.
    """
    found = []
    try:
        for name, points in sorted(entrypoints.points(GROUP).items()):
            named = engines._once(sorted(((engines._package(point), point) for point in points),
                                         key=lambda pair: pair[0]))
            packages = [package for package, _ in named]
            unused = _unused(name, packages)
            found.append(engines.Entry(name, ", ".join(packages), unused=unused,
                                       point=None if unused else named[0][1]))
    except Exception as error:
        # Metadata that is damaged in one installed package can make all of it unreadable.
        return [], ("The passes that installed packages register could not be read, so none is "
                    f"known: {engines._said(error)}")
    return found, None


def _unregistered(name: str, entries: list[engines.Entry]) -> str:
    """What is said of a name in the settings that no package registers."""
    names = [entry.name for entry in entries if not entry.unused]
    there = (f": there {'is' if len(names) == 1 else 'are'} {engines._and(names)}" if names
             else " or any other")
    return (f"The setting `passes` names {name!r}, and no pass is registered under that name"
            f"{there}. A pass of a package that was installed since the server started is found "
            "when the server is started again.")


def listed(settings: dict) -> tuple[list[dict], str | None]:
    """The passes as `jobos server passes` lists them, and the sentence of `registered` where
    the group could not be read.

    Each is an object with its `name`, its `source` (the name and the version of the
    package), whether the settings name it (`chosen`), whether it is `used`, and `says`: why a
    name is not used, and None for one that is. The names in the settings that nothing
    registers follow the registered ones, with no `source`. No pass is loaded.
    """
    entries, unread = registered()
    wanted = options(settings)
    found = [{"name": entry.name, "source": entry.source, "chosen": entry.name in wanted,
              "used": entry.unused is None, "says": entry.unused} for entry in entries]
    if unread is None:
        known = {entry.name for entry in entries}
        found += [{"name": name, "source": None, "chosen": True, "used": False,
                   "says": _unregistered(name, entries)} for name in wanted if name not in known]
    return found, unread
