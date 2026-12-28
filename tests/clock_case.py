"""The made-up clocks for the tests of whatever reckons with the clock of a job, read from
`clock_changes.json`.

No place has such a clock. The clocks of all places are whole quarters of an hour away from UTC, and
every offset here but zero is eleven minutes off that.

The file has a list of cases. Moments are seconds since 1970, offsets are seconds from UTC. A case
has these:

- `name`;
- `before`, `change`, `after`: the offset up to the moment `change`, and the one from it on. A clock
  that never changes has null for the last two;
- `day`, `begins`, `ends`: a date, its first second, and the first second of the next one. Where the
  clock passes over the date both are the moment of the change, and it has no hours;
- `hours`: for each hour of that day its first second, the hour that the clock shows then, and
  whether that hour comes twice: the clock shows it before the change and after it. Where the clock
  is put back over midnight one of the two can lie in the day before;
- `typed`: times as a person types them, each with the moments at which the clock shows it and the
  one as which it is read. A time that comes twice is not read, and has null there.

The file has no text with an offset, and no test has one that is not zero. A test that expects such
a text builds it with `signed`, `Case.written` or `Case.names`.
"""

import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

FILE = Path(__file__).with_name("clock_changes.json")

NOBODYS_ZONE = "Etc/GMT+12"
"""The one zone beside UTC that a test takes from the system's database: nobody lives in it, so its
name is the name of no place. Its clock never changes. It is behind UTC, because the sign in such a
name is the reverse of the offset's."""


def signed(offset: int) -> str:
    """An offset as it stands behind a time: `+HH:MM` or `-HH:MM`."""
    hours, minutes = divmod(abs(offset) // 60, 60)
    return f"{'-' if offset < 0 else '+'}{hours:02}:{minutes:02}"


@dataclass(frozen=True)
class Hour:
    start: int
    hour: int
    twice: bool


@dataclass(frozen=True)
class Typed:
    time: str
    moments: tuple[int, ...]
    read: int | None


@dataclass(frozen=True)
class Case:
    name: str
    before: int
    change: int | None
    after: int | None
    day: str
    begins: int
    ends: int
    hours: tuple[Hour, ...]
    typed: tuple[Typed, ...]

    def offset(self, moment: float) -> int:
        """Seconds from UTC at a moment. This is all that a clock is made of."""
        return self.before if self.change is None or moment < self.change else self.after

    def written(self, moment: float, form: str = "%Y-%m-%d %H:%M:%S ") -> str:
        """A moment as the clock shows it, in `form`, and the offset behind that."""
        offset = self.offset(moment)
        shown = datetime(1970, 1, 1) + timedelta(seconds=moment + offset)
        return shown.strftime(form) + signed(offset)

    def names(self) -> list[str]:
        """What the hours of the day are called: `0` to `23`, with the offset behind an hour that
        comes twice."""
        return [f"{one.hour} {signed(self.offset(one.start))}" if one.twice else str(one.hour)
                for one in self.hours]


def _case(given: dict) -> Case:
    hours = tuple(Hour(*one) for one in given.pop("hours"))
    typed = tuple(Typed(one["time"], tuple(one["moments"]), one["read"])
                  for one in given.pop("typed"))
    return Case(**given, hours=hours, typed=typed)


CASES = tuple(map(_case, json.loads(FILE.read_text(encoding="utf-8"))["cases"]))
