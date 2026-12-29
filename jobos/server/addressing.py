"""Whether a message of a chat is meant for the person.

A reader delivers every message of the person's chats, and in a group most of them are for somebody
else. A list with all of them is one that nobody looks at twice. So each message is held against a
few rules when it is filed: what is not for the person, and what is too short to ask anything, is
set aside with one word that says why.

A message that is set aside wrongly may be a question that nobody answers, and one that is left on
the list costs the person a click. So where nothing tells, a message is for the person.

The reader says what it sees, as whom a message mentions, and the rules are here alone. Everything
is a function of its arguments: no records and no clock.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Collection, Iterable

from jobos.server import matching

SHORT = 3
"""How many words a message has at the least that is not too short to ask anything."""

ASIDE_DAYS = 2
"""After how many days a task that was set aside is closed."""

_ASKS = re.compile("[?\uff1f\u061f]")
"""The question mark, that of the scripts of East Asia, and that of the Arabic script."""


def meant(message: dict, chat: dict, names: Collection[str], his: Iterable[str]) -> str:
    """Why a message is not to wait for the person: `not_named`, `short`, or "" where it is.

    `message` is `{"author", "text", "quote", "mentions"}`, with the names that it mentions, and
    `chat` is `{"title", "kind", "follow"}`, where `follow` is the person's own word on the chat:
    `all`, `named` or None. `names` are the person's, and `his` the words of the person's own
    messages in this chat, which are looked at only where the message quotes something.

    A message is for the person where one of these holds:

    - the person wants every message of the chat;
    - the chat has two people, or the reader cannot tell what kind of chat it is, and the person
      does not want to be named there. What somebody asks in a chat of two is missed where it is
      set aside, and a message of a group that waits too much costs a glance;
    - it mentions somebody who can be the person (`mentions`);
    - one of the names stands in its words, or in what it quotes, which is read with the name of
      whoever is quoted;
    - it quotes one of the person's own messages (`matching.shows`).

    One that is for the person is `short` where it has fewer than `SHORT` words, or none, as a
    picture alone, and no question mark. One that is nothing but a name of the person is not: it
    calls them.
    """
    quote = message["quote"]
    everything = chat["follow"] == "all" or (
        chat["follow"] != "named" and chat["kind"] in ("two", ""))
    if not (everything or mentions(message["mentions"], names)
            or any(stands(name, text) for name in names for text in (message["text"], quote))
            or quote and any(matching.shows(quote, text) for text in his)):
        return "not_named"
    text = message["text"]
    return "" if _count(text) >= SHORT or _ASKS.search(text) or _calls(text, names) else "short"


def two(chat: dict, author: str) -> bool:
    """Whether a chat is known to have two people, the person and `author`. Where the reader cannot
    tell its kind, one whose title is the name of the author does."""
    if chat["kind"]:
        return chat["kind"] == "two"
    name = _words(author)
    return bool(name) and name == _words(chat["title"])


def mentions(mentioned: Iterable[str], names: Collection[str]) -> bool:
    """Whether one of the names that a message mentions can be the person's."""
    return any(alike(one, name) for one in mentioned for name in names)


def alike(one: str, other: str) -> bool:
    """Whether two ways to write a name can be one person: each word of the shorter one stands in
    the longer one, without regard to case. "Ben" and "Ben Sample" are alike."""
    shorter, longer = sorted((set(_words(one)), set(_words(other))), key=len)
    return bool(shorter) and shorter <= longer


def stands(name: str, text: str) -> bool:
    """Whether a name stands in a text, whole and without regard to case. In a quote the name of
    whoever is quoted does.

    A name in letters that have no capitals is found within a word as well. Scripts with such
    letters put no spaces between words, or write what belongs to a name together with it.
    """
    wanted, words = _words(name), _words(text)
    if not wanted:
        return False
    if _uncased(name):
        return "".join(wanted) in "".join(words)
    return any(words[at:at + len(wanted)] == wanted for at in range(len(words)))


def _calls(text: str, names: Collection[str]) -> bool:
    """Whether a text is nothing but a name of the person, or a part of one."""
    words = set(_words(text))
    return bool(words) and any(words <= set(_words(name)) for name in names)


def _count(text: str) -> int:
    """How many words a text has. A letter that has no capital counts as a word, because a whole
    sentence of such letters can stand without a space."""
    return max(len(_words(text)), _uncased(text))


def _uncased(text: str) -> int:
    """How many letters of a text belong to a script without capitals."""
    return sum(unicodedata.category(sign) == "Lo" for sign in text)


def _words(text: str) -> list[str]:
    """The words of a text in their order, case set aside."""
    return re.findall(r"\w+", text.casefold())
