"""The screens of a computer: which of them are recorded, and where each lies in the one picture
that holds them all.

A recording has one picture for all screens, so nothing behind the recorder has to know that there
are several. `arrange` says how they lie in it. It is the same on every system, and asks none.

The person decides whether every screen is recorded or the main one alone: the setting `screens` in
`recorder.json`, which `jobos client screens` changes. The recorder reads it again while it runs
(`supervisor.Ring.see_to_the_screens`), and a capture module goes by `chosen` with each pass.
"""

from __future__ import annotations

from fractions import Fraction
from itertools import combinations
from pathlib import Path
from typing import NamedTuple, Sequence

from jobos import files

ALL, MAIN = "all", "main"
"""The two words of the setting `screens`."""


class Screen(NamedTuple):
    """A screen of the computer."""

    box: tuple[int, int, int, int]
    """Left, top, width and height, as the system has the screens beside each other. They can be in
    another unit than `size`."""
    size: tuple[int, int]
    """The width and the height in which it is recorded, in pixels."""
    main: bool = False
    """Whether it is the one that the system calls the main or the primary screen."""


class Arranged(NamedTuple):
    """Where the screens lie in the picture."""

    size: tuple[int, int]
    """The width and the height of the whole picture. Both are even."""
    places: tuple[tuple[int, int, int, int], ...]
    """Left, top, width and height of each screen in the picture, in the order in which the screens
    were given. All of them are even, because a picture has one sample of color for two by two
    pixels."""


class Unknown(Exception):
    """A capture module does not go by the setting `screens`, or cannot tell which screens there
    are. The text is a sentence for the person, and says what is recorded."""


def arrange(screens: Sequence[Screen], most: tuple[int, int]) -> Arranged:
    """How the screens lie in one picture that is at most `most` wide and high.

    Screens that stand beside each other lie beside each other, from left to right, with their upper
    edges at the top. They lie one below the other where each stands above or below every other one,
    which is so where the two have a column of the desktop in common. No gap is between them. What
    they leave free of the picture is black, and whoever makes the picture sees to that.

    Where the whole is larger than `most`, the screens that have the most pixels for each unit of
    the desktop are made smaller first, until all have as many. From there on all are made smaller
    by one factor. A notebook can spare half of its pixels and is read as well as a monitor. A
    monitor that lost some of its own for it would be read worse."""
    if not screens:
        return Arranged((0, 0), ())
    along, across = (1, 0) if _in_a_column(screens) else (0, 1)
    sizes = [tuple(int(side * factor) & ~1 for side in one.size)
             for one, factor in zip(screens, _factors(screens, along, most))]
    places: dict[int, tuple[int, int, int, int]] = {}
    at = [0, 0]
    for number in sorted(range(len(screens)), key=lambda one: screens[one].box[along]):
        places[number] = (*at, *sizes[number])
        at[along] += sizes[number][along]
    at[across] = max(size[across] for size in sizes)
    return Arranged((at[0], at[1]), tuple(places[number] for number in range(len(screens))))


def _factors(screens: Sequence[Screen], along: int, most: tuple[int, int]) -> list[Fraction]:
    """By what each of the screens is made smaller for the picture. They lie behind each other in
    the direction `along`: 0 is from left to right, and 1 from top to bottom."""
    lengths = [max(1, one.box[2 + along]) for one in screens]
    fine = [Fraction(one.size[along], length) for one, length in zip(screens, lengths)]
    # The pixels for each unit that a screen may have. Its height beside the others, or its width
    # below them, has to fit as well.
    at_most = [density * Fraction(most[1 - along], one.size[1 - along])
               for density, one in zip(fine, screens) if one.size[1 - along] > most[1 - along]]
    room, units = Fraction(most[along]), sum(lengths)
    for density, length in sorted(zip(fine, lengths)):
        if density * units > room:      # for this one and for all that are finer
            at_most.append(room / units)
            break
        room -= density * length
        units -= length
    return [min([Fraction(1), *(limit / density for limit in at_most)]) for density in fine]


def _in_a_column(screens: Sequence[Screen]) -> bool:
    """Whether each has a column of the desktop in common with every other."""
    return all(one.box[0] < other.box[0] + other.box[2] and other.box[0] < one.box[0] + one.box[2]
               for one, other in combinations(screens, 2))


def chosen(settings: dict) -> str:
    """Which screens the person wants recorded, by the settings of the recorder: `ALL` where they
    say nothing of it. Any other word than the two counts as `MAIN`. Whoever has written one does
    not want all of them, and nobody is to find a screen in the recording that they have tried to
    keep out of it."""
    return ALL if settings.get("screens", ALL) == ALL else MAIN


def recorded(there: Sequence[Screen], wanted: str) -> list[Screen]:
    """Those of the screens `there` that are recorded, by what `chosen` says."""
    if wanted == ALL:
        return list(there)
    return ([one for one in there if one.main] or list(there))[:1]


def sentence(there: Sequence[Screen], wanted: str) -> str:
    """What a person is told of the screens `there` and of what is recorded of them."""
    count = len(there)
    if not count:
        return ("JobOS finds no screen on this computer now. "
                f"{'Every screen' if wanted == ALL else 'The main one'} is recorded, as soon as "
                "there is one.")
    if count == 1:
        return "Your screen is recorded. " + (
            "A second one is recorded as well, as soon as there is one." if wanted == ALL else
            "Where there is a second one, only the main one is recorded.")
    if wanted == ALL:
        return (f"{'Both' if count == 2 else f'All {count}'} of your screens are recorded, "
                f"{'one below the other' if _in_a_column(there) else 'side by side'} in one "
                "picture.")
    return ("Your main screen is recorded, and the other "
            f"{'one is' if count == 2 else f'{count - 1} are'} in no picture.")


SINCE = "several-screens.json"
"""The file in the recorder's state directory that says when several screens were recorded for the
first time."""


def told(there: Sequence[Screen], wanted: str) -> dict:
    """The part of a capture module's report about several screens `there`, and nothing of one: how
    many are recorded, and what `jobos client status` says of it."""
    return {"screens": {"recorded": len(recorded(there, wanted)),
                        "says": sentence(there, wanted)}} if len(there) > 1 else {}


# -- screens that the system keeps from JobOS ------------------------------------------------------

def part(recorded: int, there: int) -> str:
    """How many of the screens are recorded, for the middle of a sentence."""
    return f"{'one' if recorded == 1 else recorded} of your {there} screens"


def allow_the_others(recorded: int, there: int) -> str:
    """The item in the menu of the icon that has the desktop ask about the screens again."""
    return f"Allow the other screen{'' if there - recorded == 1 else 's'} now"


TOLD = "screens-told.json"
"""The file with what the icon has told of the screens (`notice`), in its directory."""


def notice(directory: Path, recorded: int, there: int) -> tuple[str, str] | None:
    """The title and the text of the notification that is due where the desktop has let JobOS see
    `recorded` of the screens that are `there` now, and None where none is.

    Each such state is told once. Whoever wants it so puts the computer on the same desk every day,
    and pauses it, and starts it anew. A state is told again where more screens were recorded since:
    the person had allowed them, and does not expect it. One that cannot be kept is not told at all,
    because it would be told at every look, and the menu of the icon says it all the time."""
    try:
        kept = files.read_json(directory / TOLD)
    except (OSError, ValueError):
        kept = None
    told = [one for one in kept if isinstance(one, list) and len(one) == 2
            and all(isinstance(number, int) for number in one)] if isinstance(kept, list) else []
    now = [one for one in told if one[0] >= recorded]
    due = recorded < there and [recorded, there] not in now
    if due:
        now.append([recorded, there])
    if now != told:
        try:
            files.write_json(directory / TOLD, now)
        except OSError:
            return None
    return (f"JobOS records {part(recorded, there)}",
            f"Choose {allow_the_others(recorded, there)} in the menu of the icon, or run `jobos "
            "client allow`. Your desktop asks then which screens JobOS may see.") if due else None
