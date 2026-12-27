"""Which pictures of a recorded screen are read for the words that stood on it.

A recording of five minutes has about sixty key frames, one every five seconds. Most of them show
what the one before them showed, and a recognizer takes seconds for one. So a small gray copy is
made of each, in which a dot stands for 12 by 12 pixels, and the copies are compared. How many dots
of two copies differ tells what happened on the screen between them. On recorded screens of 1920
by 1080 pixels, whose copies have 14,400 dots, it was

    nothing changed, or the last digit of a clock did        0
    a text cursor appeared                                   2
    one word was replaced                                   29
    one more line was written                               56
    a text was scrolled by three lines                   1,489
    another window came to the front                     2,868

and a mouse pointer that was moved is reckoned to change ten at most, five where it was and five
where it is.
"""

from __future__ import annotations

from typing import Callable

FAINT = 4
"""By how much, of 255, a dot may differ between two copies and count as the same. The encoder
draws a screen on which nothing changes a little differently from picture to picture, and no dot of
the copies differed by more then."""

SAME = 16
"""In how many dots two copies may differ and count as the same screen: more than a text cursor and
a pointer that was moved change together, and fewer than one word does."""

MANY = 0.1
"""The share of all dots from which on a change is taken for another window or another page."""

REST = 30_000
"""How long a screen that never stands still goes unread, in thousandths of a second."""

MOST = 20
"""How many pictures of one recording are read at the most."""

EVERY = 5_000
"""Thousandths of a second from one key frame to the next, as the recorder makes them."""


def differing(one: bytes, other: bytes) -> int:
    """In how many dots two small copies of the same size differ."""
    return sum(abs(a - b) > FAINT for a, b in zip(one, other, strict=True))


def end_after(last: int, lasted: int | None) -> int:
    """Where the stretch of the last key frame ends, which came at `last`: `EVERY` after it, or
    already where the recording ended. `lasted` is for how many seconds that went on, None where it
    is not known. It is a whole number and can lie before the last picture, for which a second is
    left in any case."""
    end = last + EVERY if lasted is None else min(last + EVERY, 1000 * lasted)
    return max(end, last + 1000)


def choose(moments: list[int], differ: Callable[[int, int], int], dots: int,
           end: int) -> list[list[int]]:
    """Which key frames of a recording are read, as `[at, from, to]`, in the order of time.

    `moments` are the key frames, in thousandths of a second from the first one. `differ(i, j)`
    says in how many dots the copies `i` and `j` differ, and `dots` how many a copy has. `end` is
    where the stretch of the last one ends.

    A picture is held against the last chosen one, and not against the one before it: whoever types
    slowly adds a letter or two from one key frame to the next, and only against the chosen picture
    do they add up. One that differs from it is chosen

    - where the screen rests: the next one is the same, or there is none;
    - where the screen goes: the next one differs in many dots, while the one before did not, so
      that this is the last sight of what somebody worked on;
    - where the screen never rests, as in a film, when the chosen one was last seen `REST` ago.

    The first one is always chosen, whatever the recording before it showed. So the words of a
    recording depend on that recording alone.

    `at` is the moment at which the picture was taken, and `from` and `to` are the stretch for which
    it stands. The stretches follow each other without a gap: each begins with the first key frame
    that no longer was the same as the chosen one before it. A change that went back before it was
    chosen belongs to the stretch in which it came.

    Of more than `MOST` the one that stood the shortest is given up, of two alike the earlier one,
    and the one after it takes over its stretch. The first and the last are never given up.
    """
    chosen: list[list[int]] = []
    held = seen = None      # the last chosen one, and the last that was the same as it
    for k, at in enumerate(moments):
        if held is not None and differ(held, k) <= SAME:
            seen = k
            continue
        last = k + 1 == len(moments)
        rests = last or differ(k, k + 1) <= SAME
        goes = k > 0 and not last and differ(k, k + 1) >= MANY * dots > differ(k - 1, k)
        waited = held is None or at - moments[seen] >= REST
        if rests or goes or waited:
            begins = at if held is None else moments[seen + 1]
            if chosen:
                chosen[-1][2] = begins
            chosen.append([at, begins, end])
            held = seen = k
    while len(chosen) > MOST:
        i = min(range(1, len(chosen) - 1), key=lambda i: chosen[i][2] - chosen[i][1])
        chosen[i + 1][1] = chosen[i][1]
        del chosen[i]
    return chosen
