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

MOVED_WORDS = 8
"""The fewest distinct words by which a draft is known in another conversation than the one
it was written for. A short reply reads the same about anything. A trial value."""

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


def answered(message, drafts) -> dict | None:
    """The waiting draft that the person's own `message` is, or None.

    `message` is the new message, `{"conversation", "title", "id", "sent", "text",
    "quote"}`: `sent` in milliseconds, `title` the title of the conversation it was sent in,
    and `text` the message without the reply it quotes.

    `drafts` are the drafts that are `ready` or `superseded`, each `{"id", "conversation",
    "text", "created", "state", "replaced", "asked"}`: `created` and `replaced` in
    milliseconds, `replaced` being when a newer draft took its place and None for a ready
    one, and `asked` the message the draft's task was filed for, `{"conversation", "title",
    "author", "id", "text"}`. A draft is written for the conversation of its task.

    The answer is `{"draft": <id>, "share": <0 to 1, to three places>, "how": <word>}`:
    which draft, how much of it the message carries, and how it was sent. `how` is `same`
    where the draft was sent as written, `respaced` where only its lines, spaces or capitals
    differ, and `words` where the message carries the draft's words with changes.

    The rules:

    - A draft counts only if it was written before the message was sent and was the
      person's to send at that moment: a ready one, or one that was replaced no earlier. A
      message is often read long after it was sent, and the draft may have been replaced
      meanwhile. Of a draft and its replacement exactly one stands at any moment.
    - The message carries a draft from `MATCH` of its words (`share`). For a draft written
      for the message's conversation that is enough. One written for another conversation
      is known only by `MOVED_WORDS` distinct words or more, and only where the message's
      conversation is the person's chat with whoever asked: its title is the name of the
      author of the message the task was filed for, with spaces and case set aside.
    - The message is the one draft it carries best. Of several carried equally well it is
      the one written for its conversation, if that is one draft, and otherwise none.
    """
    here, text = message["conversation"], message["text"]
    stood = [draft for draft in drafts if _stood(draft, message["sent"])]
    carried = []
    for draft in stood:
        part = share(draft["text"], text)
        if part >= MATCH and (draft["conversation"] == here or _moved(draft, message)):
            carried.append((part, draft))
    if not carried:
        return None
    best = max(part for part, _ in carried)
    top = [draft for part, draft in carried if part == best]
    if len(top) > 1:
        top = [draft for draft in top if draft["conversation"] == here]
    if len(top) != 1:
        return None
    return {"draft": top[0]["id"], "share": round(best, 3), "how": _how(top[0]["text"], text)}


def _stood(draft, sent) -> bool:
    """Whether a draft was the person's to send at the moment `sent`."""
    if draft["created"] >= sent:
        return False
    if draft["state"] == "ready":
        return True
    return (draft["state"] == "superseded" and draft["replaced"] is not None
            and draft["replaced"] >= sent)


def _moved(draft, message) -> bool:
    """Whether a draft written for another conversation can be known in the message's: it
    has words enough, and the conversation is the person's chat with whoever asked."""
    name = _flat(draft["asked"]["author"])
    return (len(_words(draft["text"])) >= MOVED_WORDS and name != ""
            and name == _flat(message["title"]))


def _how(draft: str, text: str) -> str:
    """How a carried draft was sent: as written, respaced, or with other words."""
    if _flat(draft) != _flat(text):
        return "words"
    return "same" if _lines(draft) == _lines(text) else "respaced"


def _lines(text: str | None) -> str:
    """A text as it was written, but for the kind of its line ends and for the spaces and
    empty lines around it."""
    return (text or "").replace("\r\n", "\n").replace("\r", "\n").strip()


def _flat(text: str | None) -> str:
    """A text with its spaces and case set aside: every run of spaces and line breaks is one
    space, none is at either end, and capitals are folded."""
    return " ".join((text or "").split()).casefold()


def _words(text: str | None) -> frozenset:
    """The distinct words of a text, case set aside."""
    return frozenset(_WORD.findall(_flat(text)))
