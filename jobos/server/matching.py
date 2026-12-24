"""Which waiting draft a message of the person's own is.

An agent writes the reply to a colleague's message as a draft, and the person sends it: as
it stands, with changes, or not at all, answering in their own words instead. Nobody tells
the server which. It reads the person's message a minute or an hour later and has to know
which waiting draft, if any, that message is, so that the draft's task is closed and the
person is not asked again.

Both mistakes cost. A task closed for a message that was not its answer is lost to the
person, and one left open costs them a click. So every rule here answers "none" where it
cannot tell.

Everything here is a function of its arguments: no database and no clock.
"""

from __future__ import annotations

import re

MATCH = 0.7
"""The share of a draft's distinct words that a message must carry to be that draft, sent
with changes. A trial value."""

_WORD = re.compile(r"\w+")


def share(draft: str, message: str) -> float:
    """How much of `draft` the text `message` carries, from 0 to 1.

    1 where the message holds the draft whole, with spaces and case set aside. Otherwise the
    share of the draft's distinct words that occur in the message, whatever else it says and
    in whatever order. An empty text carries nothing and is carried by nothing.

    A word is a run of letters, digits and underscores. In a script that puts no spaces
    between words, a word is therefore what stands between two punctuation marks, often a
    whole sentence. A draft without any word, such as an emoji, is carried only whole.
    """
    held, holding = _flat(draft), _flat(message)
    if not held:
        return 0.0    # an empty text would be found in every message
    if held in holding:
        return 1.0
    words = _words(held)
    return len(words & _words(holding)) / len(words) if words else 0.0


def _flat(text: str | None) -> str:
    """A text with its spaces and case set aside: every run of spaces and line breaks is one
    space, none is at either end, and capitals are folded."""
    return " ".join((text or "").split()).casefold()


def _words(text: str | None) -> frozenset:
    """The distinct words of a text, case set aside."""
    return frozenset(_WORD.findall(_flat(text)))
