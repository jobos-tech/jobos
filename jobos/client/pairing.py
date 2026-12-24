"""What this computer knows about its server: the address, its own token and the job.

The pairing is one private file. Beside it stands a flag file that the recorder watches: while
the flag exists this computer is paired and may record. Removing the pairing removes the flag,
and the recorder stops within one of its passes.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path

from jobos import files, paths


@dataclass(frozen=True)
class Pairing:
    server: str
    client: str
    token: str
    job: dict


def settings_file(dirs: paths.Dirs) -> Path:
    return dirs.config / "client.json"


def paired_flag(dirs: paths.Dirs) -> Path:
    return dirs.state / "paired"


def paused_flag(dirs: paths.Dirs) -> Path:
    return dirs.state / "paused"


def ring_dir(dirs: paths.Dirs) -> Path:
    """The ring: where the recorder writes its segments and the uploader finds them.

    The recorder's settings file may name another place than the default, and whoever reads
    the ring has to look where the recorder writes.
    """
    named = files.read_json(dirs.config / "recorder.json")
    root = named.get("root") if isinstance(named, dict) else None
    return Path(root) if root else dirs.data / "ring"


def load(dirs: paths.Dirs) -> Pairing | None:
    found = files.read_json(settings_file(dirs))
    try:
        return Pairing(server=str(found["server"]), client=str(found["client"]),
                       token=str(found["token"]), job=dict(found["job"]))
    except (TypeError, KeyError, ValueError):
        return None


def save(dirs: paths.Dirs, pairing: Pairing) -> None:
    files.write_json(settings_file(dirs), asdict(pairing), private=True)
    files.write_atomic(paired_flag(dirs), pairing.job.get("slug", "") + "\n")


def clear(dirs: paths.Dirs) -> None:
    """Forget the server. The flag goes first, so that recording stops even if the rest fails."""
    for path in (paired_flag(dirs), settings_file(dirs)):
        files.remove(path)
