"""What the tools answer about the words that stood on the recorded screens.

Where a recognizer is installed, the server reads the words on the recorded screens some minutes
after they were recorded. With each answer about them it says what it knows of the time that was
asked about: what is recorded, and how far that is read. An agent that is not told of a gap takes
the words that are missing for words that were never on a screen, so what is missing goes into the
answer as its `note` (`_note`). Where nothing is read, and the server says why, the reason stands in
the place of an answer (`_refuse_unread`).
"""

from __future__ import annotations

from . import tools
from .tools import No

NOTE = 1000
"""How many characters a note has at the most."""

SENTENCE = 800
"""How many characters a note has at the most of the sentence with which the server says why nothing
new is read. That can be the sentence of a recognizer's package, which nobody bounds. The longest of
JobOS's own has the command that installs a recognizer, and between 500 and 600 characters."""

TIMES = 3
"""How many times of one kind a note tells for a computer. It counts the others."""

LATELY = 15 * 60
"""Seconds after which the words of a time are to be there: a recording ends with its period of five
minutes, is then sent, and is read when its turn comes."""

KINDS = {"unread": "The words of these times{of} are not read",
         "in_part": "The words of these times{of} are read in part",
         "failed": "The words of these times{of} could not be read",
         "deleted": "These times{of} were deleted at a person's word"}
"""What a note says of the lists of times that the server gives for each computer, in this order.
`{of}` is the place of the computer's name."""


def _nothing_read(reading: dict) -> bool:
    """Whether of what was asked about no time is read, not even in part."""
    return not any(one["read"] or one["in_part"] for one in reading["computers"])


def _refuse_unread(reading: dict) -> None:
    """Refuse to answer where nothing is read and the server says why. The server has done its work,
    and the other tools do theirs, so this is no failure. The sentence can end with a command, which
    therefore stands on a line of its own."""
    if reading["sentence"] and _nothing_read(reading):
        raise No("The words on this job's recorded screens are not read. Tell the person why:\n"
                 f"{reading['sentence']}\n"
                 "jobos_timeline and jobos_screen work without the words.")


def _note(reading: dict, names: dict[str, str], end: float | None, now: float,
          deleted: bool = False, found: bool = True) -> str | None:
    """What an answer cannot know, by the server's `reading` for what was asked about
    (`text_search.reading`): a remark on each line, and None where there is nothing to say.

    `names` has what each computer is called, by its identifier, and is empty where the job has one
    computer, which then needs no name. `end` is where what was asked about ends, None where it goes
    on. With `deleted` the times are told that a person had deleted, and where no place was `found`
    the note says from when to when the screens are read.

    A note has `NOTE` characters at the most. The remarks are told in their order as far as there is
    room for them, and the last sentence counts the others.
    """

    def of(one: dict) -> str:
        # A computer gives itself its name, so the name is told in quotes and on one line.
        return f" of {names[one['client']]!r}" if one["client"] in names else ""

    computers, sentence, said = reading["computers"], reading["sentence"], []
    if sentence:
        said.append("The words of new recordings are not read. Tell the person why: "
                    + _cut(sentence, SENTENCE))
    said += [f"By the server's settings the screen{of(one)} is not read."
             for one in computers if one["skipped"]]
    if not any(one["recorded"] for one in computers):
        said.append(f"No screen{of(computers[0]) if len(computers) == 1 else ''} is recorded in "
                    "what was asked for.")
    for kind, begins in KINDS.items():
        if kind != "deleted" or deleted:
            said += [f"{begins.format(of=of(one))}: {_times(one[kind])}."
                     for one in computers if one[kind]]
    if not found:
        said += [f"The screen{of(one)} is read from {tools._local(one['read_from'])} to "
                 f"{tools._local(one['read_to'])}."
                 for one in computers if one["read_from"] is not None]
    # Where new recordings are not read, a person would wait for these words in vain.
    if ((end is None or now - end < LATELY) and not sentence
            and not all(one["skipped"] for one in computers)):
        said.append("The words of the last minutes come once their recording has arrived and is "
                    "read.")
    return _fitting(said) or None


def _times(stretches: list) -> str:
    """The longest of these stretches in the order of time, and the number of the others. Of two
    that are as long the earlier one is told."""
    longest = sorted(sorted(stretches, key=lambda one: one[0] - one[1])[:TIMES])
    others = len(stretches) - len(longest)
    return (", ".join(f"{tools._local(begins)} to {tools._local(ends)}" for begins, ends in longest)
            + (f" and {others} more" if others else ""))


def _fitting(remarks: list[str]) -> str:
    """The first of these remarks, each on a line, in `NOTE` characters together with the sentence
    that counts the others."""
    text = "\n".join(remarks)
    told = len(remarks)
    while len(text) > NOTE:
        told -= 1
        others = len(remarks) - told
        text = "\n".join([*remarks[:told],
                          f"There is no room here for {others} more "
                          f"remark{'' if others == 1 else 's'}: ask about one computer or a "
                          "shorter time."])
    return text


def _cut(text: str, most: int) -> str:
    """A text with `most` characters at the most. One that is cut ends with `\u2026`."""
    return text if len(text) <= most else text[:most - 1] + "\u2026"
