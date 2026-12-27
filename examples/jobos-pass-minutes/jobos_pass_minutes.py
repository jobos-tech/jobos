"""An example of a pass for JobOS that comes as a package of its own.

It keeps how many minutes of picture were recorded for each job on each day, in UTC. They are
summed over the computers of the job: an hour that two of them recorded side by side counts as
120 minutes. `pyproject.toml` beside this file names the class below in the entry-point group
`jobos.passes` under the word `minutes`, and the server runs it where its settings say

    {"passes": {"minutes": {}}}

Its one option, `every`, is the number of seconds from one look for new recordings to the
next, as in `{"minutes": {"every": 300}}`; without it, that is 60.

The pass keeps two files in the directory that JobOS gives it:

    minutes.json   by the job and the day, the `minutes`, and under `recordings` the seconds
                   that each recording counted, by its computer and its name
    arrival.json   the arrival of the last recording that was worked through

Each is replaced in one step, `minutes.json` first. A server that is stopped between the two
has counted recordings that `arrival.json` does not cover, and the next run is given them
again. They count nothing twice, because nothing is ever added to the minutes: a recording
sets its seconds under its own name, and the minutes are worked out from the seconds of all
recordings of the day. A recording that is delivered a second time replaces what it counted
before in the same way.
"""

import json
import os
from datetime import datetime, timezone

EVERY = 60
"""Seconds from one look for new recordings to the next, where the options do not say."""

PERIOD = 300
"""The seconds of a period. A recorder ends one recording and begins the next where the seconds
since 1970 are a multiple of this number, which is the one that `docs/protocol.md` of JobOS
gives under "Periods"."""


class Minutes:
    """The pass. JobOS makes it with its context and calls `run`, and looks at nothing else
    of it."""

    def __init__(self, context):
        # An error that is raised here is said in the server's log, and the server runs
        # without this pass.
        self.every = float(context.options.get("every", EVERY))
        if not self.every > 0:
            raise ValueError("the option `every` is a number of seconds above 0")
        self.context = context
        self.days = read(context.directory / "minutes.json", {})
        self.arrival = read(context.directory / "arrival.json", 0)

    def run(self, stop):
        """Count what arrives until `stop` is set, which JobOS does when the server ends.

        JobOS calls this in a thread of its own. Of an error that is raised here, as by a disk
        that is full, the server's log gets the kind and the place and not the text. JobOS makes
        the pass anew and runs it again a little later. It then goes on from the two files."""
        while not stop.is_set():
            found = self.context.arrived(self.arrival, limit=1000)
            if found:
                self.count(found)
            else:
                stop.wait(self.every)

    def count(self, found):
        """Work through recordings, which come with the oldest arrival first."""
        for recording in found:
            if recording["track"] != "v":
                continue        # sound, whose track is `a`
            day = datetime.fromtimestamp(recording["start"], timezone.utc).strftime("%Y-%m-%d")
            days = self.days.setdefault(recording["job"], {})
            counted = days.setdefault(day, {"recordings": {}})
            name = f"{recording['client']}/{recording['name']}"
            counted["recordings"][name] = length(recording)
            counted["minutes"] = round(sum(counted["recordings"].values()) / 60, 1)
        replace(self.context.directory / "minutes.json", self.days)
        self.arrival = found[-1]["arrival"]
        replace(self.context.directory / "arrival.json", self.arrival)


def length(recording):
    """How many seconds a recording lasts. The computer that made it may not have said when it
    ended. It then counts to the end of the period in which it began, which is as far as one
    recording can go."""
    start, ended = recording["start"], recording["ended"]
    if ended is None:
        ended = (start // PERIOD + 1) * PERIOD
    return max(0, ended - start)


def read(path, nothing):
    """What the JSON file at `path` holds, and `nothing` where there is no such file yet."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return nothing


def replace(path, value):
    """Put `value` as JSON in the place of the file at `path`, in one step: a reader finds the
    old file or the new one, and never a part of one. The new one is on the disk before it
    takes the place, so that after a power cut as well no file is there without its content."""
    new = path.with_name(path.name + ".new")
    with open(new, "w", encoding="utf-8") as file:
        json.dump(value, file, indent=1, sort_keys=True)
        file.flush()
        os.fsync(file.fileno())
    os.replace(new, path)
