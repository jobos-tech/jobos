"""The record of a meeting, which an agent writes: when it is due.

The words of a meeting are there within a minute or two of the last one, and what the meeting came
to is worth most then. So the server says when the record of a meeting is due (`due`), and the job's
agent, which asks for it, writes it and tells the person. The rule stands here alone, and whoever
asks knows nothing of it.

A person is told of a meeting twice at the most. The first message comes when neither side has said
a word for a while. That is well before the server can tell by the bytes of the recordings that the
meeting is over (`jobos.server.meetings`), and it can be wrong: people pause. So there is a second
one where much was said after the first, once the meeting is over.
"""

from __future__ import annotations

import math
import sqlite3

from jobos.server import hearing
from jobos.server.statements import words

TOOK_PART = 10
"""How many words the person has said at least in a meeting that they took part in.

It is a guess, and it errs both ways. The voices of the others in the microphone, or a few words to
somebody in the room beside a video, pass for taking part. Somebody who says yes four times in an
hour does not. The record of such a meeting is written by the daily pass, or when it is asked
for."""

SILENCE_SECONDS = 30
"""For how long neither side has said a word where a meeting that has the mark of one that may
still be going on is taken to be over. The mark goes ten minutes and more after the last word,
because the bytes of a recording tell an end from a pause only after two periods without sound.
While a meeting goes on, somebody speaks."""

MORE_WORDS = 100
"""How many words the others have said at least after a message, where a second one is worth
reading: about forty seconds of talk. A goodbye that took a while is less."""

RECENT = 24 * 3600
"""How many seconds ago the sound of a meeting ended at the most, where its record is due by itself.
After an absence the older ones are the daily pass's."""


def stretch(files: list[sqlite3.Row]) -> tuple[float, float] | None:
    """When the first word in these files begins and when the last one ends, None where nobody
    spoke."""
    turns = [turn for file in files for turn in hearing.said_in(file)]
    if not turns:
        return None
    return min(turn["start"] for turn in turns), max(turn["end"] for turn in turns)


def _count(files: list[sqlite3.Row], side: str, after: float = -math.inf) -> int:
    """How many words one side has said in these files, in turns that end after a moment."""
    return sum(len(words(turn["text"])) for file in files for turn in hearing.said_in(file)
               if turn["side"] == side and turn["end"] > after)


def due(files: list[sqlite3.Row], open: bool, current: bool, told: list[dict],
        now: float) -> bool:
    """Whether the record of a meeting is due at the moment `now`.

    `files` are the sound files of the meeting in the order of time, each with its words. `open`
    says that the meeting may still be going on, and `current` that a record of the words that it
    has now is there. `told` is the messages that the person got of the time in which the meeting
    lies, each with the stretch of the words that it covers, from `first` to `last`.

    Nothing is due while a file waits to be heard, or where none could be; of a meeting whose
    record is there; and of one whose sound ended more than `RECENT` seconds ago. Beside that, the
    first message is due when the person has taken part (`TOOK_PART`) and both sides are silent
    (`SILENCE_SECONDS`) or the meeting is over. The second is due when the meeting is over and the
    others have said something more (`MORE_WORDS`). There is no third."""
    if current or hearing.stands(files)[0] != "ready" or now - hearing.ends(files) > RECENT:
        return False
    if not told:
        return (_count(files, "me") >= TOOK_PART
                and (not open or hearing.silence(files) >= SILENCE_SECONDS))
    # Every word that a message covers has ended by its last moment, also where the next file had
    # begun by then. What ends later was said in the files behind.
    return (len(told) == 1 and not open
            and _count(files, "them", told[0]["last"]) >= MORE_WORDS)
