"""Statements: what was decided, promised or left open in a job, each in one sentence with the words
that it rests on.

These words are the statement's quote, and it stands in a source: in the transcript of a meeting or
in a document. The server looks for it there. That shows that the words were said or written, and
not that the sentence made of them is true.

A quote is compared word by word (`words`), because whoever repeats what was said changes its commas
and capitals. What is compared are whole words: "able to ship" does not stand in "unable to ship".

- A word begins with a letter or a decimal digit and goes on over letters, decimal digits and the
  marks that follow them.
- An apostrophe between two letters belongs to the word, whichever of the three signs for it is
  written.
- A letter of a script that is written without spaces is a word by itself, with its marks.
- Every other sign ends a word and is not compared.
- Two words are the same without regard to case and to how an accented letter is written
  (`notes.compared`). The accent itself counts.

The words of a quote stand in the source one after the other, with no other word between them. In a
meeting they are said on one side and in one piece: in turns that follow each other with no turn of
the other side between them, each beginning at most `PIECE_SECONDS` after the end of the one before
(`place`). A document is one piece (`found`). What is kept as the quote is the source's own text.
"""

from __future__ import annotations

import difflib
import functools
import re
import unicodedata
from bisect import bisect_right
from collections import Counter
from itertools import accumulate
from typing import Iterator, NamedTuple

from jobos.server.clock import Clock
from jobos.server.notes import compared
from jobos.server.refused import Refused

QUOTE_WORDS = 3
"""How many words a quote has at least."""

QUOTE_LIMIT = 500
"""How many characters a quote has at the most, as it is given."""

PASSAGE_LIMIT = 1000
"""How many characters the source has at the most from the first word of a quote to its last. Where
it has more, other signs stand between the words than a quote leaves out."""

PIECE_SECONDS = 10
"""How many seconds lie at the most between two turns of one piece."""

SHOWN = 200
"""How many characters of a source a refusal repeats at the most."""

_SPACELESS = ((0x0E00, 0x0EFF), (0x1000, 0x109F), (0x1780, 0x17FF), (0x3040, 0x30FF),
              (0x3400, 0x9FFF), (0xF900, 0xFAFF), (0x20000, 0x3FFFF))
"""The scripts that are written without spaces: Thai and Lao, Burmese, Khmer, Japanese and
Chinese."""

_APOSTROPHES = "'\u2019\u02bc"
"""The signs that are written as an apostrophe. Unicode counts the last one among the letters."""

_ONE_APOSTROPHE = str.maketrans(dict.fromkeys(_APOSTROPHES, "'"))

# A text is cut by the kinds of its signs (`_kind`), each of which stands as one letter: S for a
# letter that is a word by itself, L for any other, D for a digit, M for a mark, A for an
# apostrophe.
_WORD = re.compile("SM*|(?:LM*(?:A(?=L))?|DM*)+")


@functools.lru_cache(maxsize=1 << 14)
def _kind(sign: str) -> str:
    if sign in _APOSTROPHES:
        return "A"
    category = unicodedata.category(sign)
    if category[0] == "L":
        return "S" if any(first <= ord(sign) <= last for first, last in _SPACELESS) else "L"
    return "D" if category == "Nd" else "M" if category[0] == "M" else " "


def _cut(text: str) -> list[tuple[str, int, int]]:
    """The words of a text, each as it is compared, with the places of its first sign and behind
    its last."""
    return [(compared(text[word.start():word.end()]).translate(_ONE_APOSTROPHE), *word.span())
            for word in _WORD.finditer("".join(map(_kind, text)))]


def words(text: str) -> list[str]:
    """The words of a text, each as it is compared."""
    return [word for word, _, _ in _cut(text)]


def _each(quote: list[str], source: list[str]) -> Iterator[int]:
    """Every place at which the words `quote` stand in the words `source`, one after the other: the
    number of the first of them there. No words stand nowhere."""
    at = -1
    while quote:
        try:
            at = source.index(quote[0], at + 1)
        except ValueError:
            return
        if source[at:at + len(quote)] == quote:
            yield at


def stands(quote: list[str], source: list[str]) -> bool:
    """Whether the words `quote` stand in the words `source`, one after the other."""
    return next(_each(quote, source), None) is not None


def bad_quote(quote: str) -> str | None:
    """Why this can be no quote, whatever its source, in a sentence without its capital and its
    period. None for one that can."""
    if len(quote) > QUOTE_LIMIT:
        return f"the quote has {len(quote)} characters and may have {QUOTE_LIMIT}"
    if len(words(quote)) < QUOTE_WORDS:
        return "a quote has three words at least"
    return None


class _Piece:
    """Texts in which a quote can go on from one to the next: a document, or turns of a meeting.
    They stand in `text` with a line break between two of them, and have the numbers that `texts`
    gives them."""

    def __init__(self, texts: list[tuple[int, str]]):
        self.numbers = [number for number, _ in texts]
        self.text = "\n".join(text for _, text in texts)
        self._nexts = list(accumulate(len(text) + 1 for _, text in texts))
        cut = _cut(self.text)
        self.words = [word for word, _, _ in cut]
        self._spans = [(first, last) for _, first, last in cut]

    def number(self, word: int) -> int:
        """The number of the text that has a word."""
        return self.numbers[bisect_right(self._nexts, self._spans[word][0])]

    def begins(self, word: int) -> int:
        return self._spans[word][0]

    def passage(self, first: int, last: int) -> str:
        """The text from one word to another, both included."""
        return self.text[self._spans[first][0]:self._spans[last][1]]

    def around(self, first: int, last: int) -> str:
        """The text that has these words, which are of one text, on one line and in at most `SHOWN`
        characters. Of a longer one it is the part around them, which begins and ends with a
        word."""
        index = self.numbers.index(self.number(first))
        begin, end = (self._nexts[index - 1] if index else 0), self._nexts[index] - 1
        if end - begin > SHOWN:
            start, stop = self._spans[first][0], self._spans[last][1]
            room = max(0, SHOWN - (stop - start))       # for what stands before and behind them
            begin = max(begin, min(start - room // 2, end - SHOWN))
            begin = next(one for one, _ in self._spans if one >= begin)
            most = min(end, begin + SHOWN)
            end = max((one for _, one in self._spans if begin < one <= most), default=most)
        return " ".join(self.text[begin:end].split())


def _goes_on(before: dict, turn: dict) -> bool:
    """Whether a quote can go on from a turn to the next one of the transcript."""
    return before["side"] == turn["side"] and turn["start"] - before["end"] <= PIECE_SECONDS


def _pieces(turns: list[dict]) -> list[list[int]]:
    """The turns of a transcript, by their numbers, as the pieces in which a quote can stand."""
    pieces: list[list[int]] = []
    for number, turn in enumerate(turns):
        if number and _goes_on(turns[number - 1], turn):
            pieces[-1].append(number)
        else:
            pieces.append([number])
    return pieces


def _cut_turns(turns: list[dict], numbers: list[int]) -> _Piece:
    return _Piece([(number, turns[number]["text"]) for number in numbers])


class Place(NamedTuple):
    """Where a quote stands in a meeting."""

    turn: int
    """The turn in which it begins, by its number among all turns of the transcript, from 0."""

    side: str

    at: float
    """The moment at which that turn begins."""

    until: float
    """The moment by which every turn that has a word of it is over."""

    passage: str
    """The transcript's own text from its first word to its last, with a line break between two
    turns."""


def place(turns: list[dict], quote: str, near: float | None = None,
          side: str | None = None) -> Place | None:
    """Where a quote stands in the turns of a transcript, None where it does not. Of several places
    the first counts, and with `near` the one whose turn begins nearest to that moment. With `side`
    only the turns of that side are looked through."""
    wanted, there = words(quote), []
    for numbers in _pieces(turns):
        if side not in (None, turns[numbers[0]]["side"]):
            continue
        piece = _cut_turns(turns, numbers)
        for first in _each(wanted, piece.words):
            last = first + len(wanted) - 1
            passage = piece.passage(first, last)
            if len(passage) <= PASSAGE_LIMIT:
                begins, ends = piece.number(first), piece.number(last)
                there.append(Place(begins, turns[begins]["side"], turns[begins]["start"],
                                   max(turn["end"] for turn in turns[begins:ends + 1]), passage))
    return min(there, key=lambda one: 0 if near is None else abs(one.at - near), default=None)


def found(text: str, quote: str) -> tuple[int, str] | None:
    """Where a quote stands in the text of a document: the place of its first character, counted
    from 0, and the text's own words from its first to its last. The first of several places counts.
    None where it does not stand there."""
    piece, wanted = _Piece([(0, text)]), words(quote)
    for first in _each(wanted, piece.words):
        passage = piece.passage(first, first + len(wanted) - 1)
        if len(passage) <= PASSAGE_LIMIT:
            return piece.begins(first), passage
    return None


# What a refusal says. An agent can put a quote right by it without reading the source again.

def _most(pieces: list[_Piece], quote: str) -> tuple[int, str] | None:
    """The text that has most of a quote, by its number, and what it says (`_Piece.around`): the one
    with the most words of the longest run of the quote that a piece has. The first of several
    counts. None where no run has `QUOTE_WORDS` words."""
    matcher = difflib.SequenceMatcher(None, "", words(quote), autojunk=False)
    longest, held = 0, None
    for piece in pieces:
        matcher.set_seq1(piece.words)
        run = matcher.find_longest_match()
        if run.size >= max(QUOTE_WORDS, longest + 1):
            longest, held = run.size, (piece, range(run.a, run.a + run.size))
    if held is None:
        return None
    piece, run = held
    [(number, _)] = Counter(map(piece.number, run)).most_common(1)
    its = [word for word in run if piece.number(word) == number]
    return number, piece.around(its[0], its[-1])


def _apart(turns: list[dict], quote: str, side: str | None) -> int | None:
    """The turn in which a quote begins whose words follow each other on one side of a meeting, but
    not in one piece, by its number. None where they do not, and the first of several."""
    wanted, there = words(quote), []
    piece_of = {number: index for index, numbers in enumerate(_pieces(turns)) for number in numbers}
    for one in {turn["side"] for turn in turns} if side is None else {side}:
        whole = _cut_turns(turns, [number for number, turn in enumerate(turns)
                                   if turn["side"] == one])
        there += [whole.number(first) for first in _each(wanted, whole.words)
                  if piece_of[whole.number(first)]
                  != piece_of[whole.number(first + len(wanted) - 1)]]
    return min(there, default=None)


def no_quote_in_meeting(identifier: str, turns: list[dict], quote: str, when: Clock,
                        side: str | None = None) -> Refused:
    """The refusal of a quote that `place` does not find in the turns of the meeting `identifier`,
    with its times on the clock `when`."""
    def at(turn: int) -> str:
        return when.written(turns[turn]["start"], "%H:%M:%S")

    other = place(turns, quote)
    if other is not None:
        says = (f"these words stand in the meeting {identifier} at {at(other.turn)} on the side "
                f"{other.side}, and not on the side {side}")
    elif (apart := _apart(turns, quote, side)) is not None:
        says = (f"these words stand in the meeting {identifier} at {at(apart)}, but not in one "
                f"piece: the other side speaks between them, or more than {PIECE_SECONDS} seconds "
                "pass. Quote one piece")
    else:
        most = _most([_cut_turns(turns, numbers) for numbers in _pieces(turns)], quote)
        has = f', whose transcript has "{most[1]}" at {at(most[0])}' if most else ""
        says = (f"this quote does not stand in the meeting {identifier}{has}. Quote the words as "
                "the transcript has them, without leaving any out")
    return Refused(422, "no_quote", says)


def no_quote_in_document(identifier: str, text: str, quote: str) -> Refused:
    """The refusal of a quote that `found` does not find in the text of the document
    `identifier`."""
    most = _most([_Piece([(0, text)])], quote)
    has = f', which has "{most[1]}"' if most else ""
    return Refused(422, "no_quote",
                   f"this quote does not stand in the document {identifier}{has}. Quote the words "
                   "as the document has them, without leaving any out")
