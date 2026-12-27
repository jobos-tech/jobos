"""The tests of JobOS."""

import functools

from jobos.server import archive


@functools.wraps(archive.free_room)
def _more_room_than_any_reserve(directory):
    return 10 ** 18


# A server keeps some of its disk free and takes no recording that would leave less than that
# (`min_free_gb`). Whether a test passes must not depend on how full the disk of this computer is,
# so every server that runs in the process of the tests finds this in the place of the real look.
# A test of the reserve puts a function of its own there, and the test of the real look gets at it
# with `inspect.unwrap`. A server that a test starts as a program of its own does not come by here:
# where it is to take a recording, the settings that the test writes for it say `"min_free_gb": 0`.
archive.free_room = _more_room_than_any_reserve
