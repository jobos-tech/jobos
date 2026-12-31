"""The tests of JobOS."""

import functools
import os

from jobos import programs
from jobos.client.recorder import supervisor
from jobos.server import archive


def _with_more_room_than_any_reserve(look):
    @functools.wraps(look)
    def found(directory):
        return 10 ** 18
    return found


# A server keeps some of its disk free and takes no recording that would leave less than that
# (`min_free_gb`), and a recorder writes nothing while its disk has less than it keeps free
# (`min_free_bytes`). Whether a test passes must not depend on how full the disk of this computer
# is, so every one that runs in the process of the tests finds this in the place of the real look.
# A test of the reserve puts a function of its own there, and the test of the real look gets at it
# with `inspect.unwrap`. One that a test starts as a program of its own does not come by here: where
# it is to take or make a recording, the settings that the test writes for it say
# `"min_free_gb": 0` or `"min_free_bytes": 0`.
archive.free_room = _with_more_room_than_any_reserve(archive.free_room)
supervisor.disk_free = _with_more_room_than_any_reserve(supervisor.disk_free)

# Nor must it depend on what Homebrew has installed on the Mac that runs the tests: many tests are
# about a computer that lacks ffmpeg, and take it off the `PATH` for that. A test of a Mac with
# Homebrew puts directories of its own there. `HOMEBREW` has the real ones.
HOMEBREW = programs.HOMEBREW
programs.HOMEBREW = ("/nowhere/homebrew/bin", "/nowhere/local/bin")

# Nor on who runs the tests. In a terminal of Hermes, where an agent does, `jobos server autopilot`
# refuses what the person alone may say. A test of that sets these marks itself.
for _mark in ("HERMES_SESSION_ID", "HERMES_TURN_LINEAGE"):
    os.environ.pop(_mark, None)
