"""Which waiting draft a message of the person's own is.

An agent writes the reply to a colleague's message as a draft, and the person sends it: as
it stands, with changes, or not at all, answering in their own words instead. Nobody tells
the server which. It reads the person's message a minute or an hour later and has to know
which waiting draft, if any, that message is, so that the draft's task is closed and the
person is not asked again.

Both mistakes cost. A task closed for a message that was not its answer is lost to the
person, and one left open costs them a click. So every rule here answers "none" where it
cannot tell. That does not say that the task still waits: whoever asks (`jobos.server.tasks`)
sets aside what the message may have answered, where the person can bring it back.

Everything here is a function of its arguments: no database and no clock.
"""

from __future__ import annotations

import re
from operator import itemgetter

MATCH = 0.7
"""The share of a draft's distinct words that a message must carry to be that draft, sent
with changes. A trial value."""

MOVED_WORDS = 8
"""The fewest distinct words by which a draft is known in another conversation than the one
it was written for. A short reply reads the same about anything. A trial value."""

LONGER = 2
"""How many times as long as a draft a message can be that shows how the person changes one. A
trial value."""

QUOTE_LETTERS = 20
"""The fewest letters and digits of the beginning of a message by which a quote is tied to
that message."""

_WORD = re.compile(r"\w+")

# How the identifiers that name a piece of work are written, one pattern for each kind.
_WORK = (
    # A pull request by its number: "PR 12", "PR #12", "pull request 12", and the two forms
    # of a link to one, ".../pull/12" and ".../pullrequest/12".
    re.compile(r"\b(?:PR\s*#?\s*|pull\s*requests?\s*[#/:]?\s*|pull/)(\d+)\b", re.IGNORECASE),
    # A ticket by its key, which is written in capitals: "OPS-311".
    re.compile(r"\b([A-Z][A-Z0-9]{1,9}-\d+)\b"),
    # A service-desk number, a known prefix and four digits or more: "INC0012345".
    re.compile(r"\b((?:REQ|RITM|INC|CHG|SCTASK|PRB)\d{4,})\b", re.IGNORECASE),
)


def share(draft: str, message: str) -> float:
    """How much of `draft` the text `message` carries, from 0 to 1.

    The share of the draft's distinct words that occur in the message, whatever else it says
    and in whatever order, with spaces and case set aside. Words count whole. A message that
    holds the whole draft between words has every word of it and so the share 1, but where
    the draft's text begins or ends inside a longer word of the message, as `ok` does in
    `book`, that word of the draft is not in the message.

    A draft with fewer than two distinct words is not measured so, because one word stands
    in many messages that are not the draft. It is carried, with the share 1, only by a
    message that says the same and nothing else: the message's words, in their order, are
    the draft's, or, for a draft without any word, such as an emoji, the two texts are equal
    with spaces and case set aside. Any other message carries nothing of it.

    An empty text carries nothing and is carried by nothing.

    A word is a run of letters, digits and underscores. In a script that puts no spaces
    between words, a word is therefore what stands between two punctuation marks, often a
    whole sentence, and a draft of one such sentence is carried only by a message that is
    that sentence.
    """
    held, holding = _flat(draft), _flat(message)
    if not held:
        return 0.0    # two empty texts are equal, and neither says anything
    words = _words(held)
    if len(words) >= 2:
        return len(words & _words(holding)) / len(words)
    same = _wording(held) == _wording(holding) if words else held == holding
    return 1.0 if same else 0.0


def teaches(draft: str, message: str) -> bool:
    """Whether a message that was sent for `draft` shows how the person changes one.

    The two are given to whoever writes the next reply, as the person's own way to write. `answered`
    can be wrong there: a colleague whose name is written like the person's is taken for them, and
    what they send while a draft waits is an answer to its task where it quotes the question. Nobody
    but the person has seen the draft. So the message carries it by the share that `answered` asks
    for, the draft has words enough that they do not stand together by chance, and the message says
    at most as much again.
    """
    return (len(_words(draft)) >= MOVED_WORDS and share(draft, message) >= MATCH
            and len(_flat(message)) <= LONGER * len(_flat(draft)))


def answered(message, drafts, others=()) -> dict | None:
    """The waiting draft that the person's own `message` is, or None.

    `message` is the new message, `{"conversation", "title", "id", "sent", "text",
    "quote"}`: `sent` in milliseconds, `title` the title of the conversation it was sent in,
    `text` the message without the reply it quotes, and `quote` what was read of that
    quoted reply, or `""`: the quoted words, which may be cut short, and with them the name
    of whoever is quoted and sometimes a time.

    `drafts` are the drafts that are `ready` or `superseded`, each `{"id", "conversation",
    "text", "created", "state", "replaced", "asked"}`: `created` and `replaced` in
    milliseconds, `replaced` being when a newer draft took its place and None for a ready
    one, and `asked` the message the draft's task was filed for, `{"conversation", "title",
    "author", "id", "text"}`. A draft is written for the conversation of its task.

    `others` are the other stored messages of the message's conversation, each `{"id",
    "text"}`. Only the rule about a quote reads them.

    The answer is `{"draft": <id>, "share": <0 to 1, to three places>, "how": <word>}`:
    which draft, how much of it the message carries, and how it was sent. `how` is `same`
    where the draft was sent as written, `respaced` where only its lines, spaces or capitals
    differ, `words` where the message carries the draft's words with changes, and `quoted`
    where the person answered in their own words, quoting the message they were asked in.

    The rules:

    - A draft counts only if it was written before the message was sent and was the
      person's to send at that moment: a ready one, or one that was replaced no earlier. A
      message is often read long after it was sent, and the draft may have been replaced
      meanwhile. Of a draft and its replacement exactly one stands at any moment.
    - The message carries a draft from `MATCH` of its words (`share`), and a draft of fewer
      than two distinct words only where it says nothing else. For a draft written for the
      message's conversation that is enough. One written for another conversation is known
      only by `MOVED_WORDS` distinct words or more, and only where the message's
      conversation is the person's chat with whoever asked: its title is the name of the
      author of the message the task was filed for, with spaces and case set aside.
    - The message is the one draft it carries best. Of several carried equally well it is
      the one written for its conversation, if that is one draft, and otherwise none. Several
      drafts of one task are replies to choose from, and count as one here: the task is
      settled whichever of them it was. Of these it is the one with the lowest id.
    - A message that carries no draft is one only as an answer in the person's own words:
      exactly one draft that counts was written for the message's conversation, and the
      message quotes the message that draft's task was filed for. A quote shows a message
      by that message's beginning, its first whole words, as few as have `QUOTE_LETTERS`
      letters and digits: they stand in the quote as one run, in their order, whatever
      stands before and after them. The quote shows the task's message and no other
      message of the conversation, and the person's message has a letter or a digit of its
      own besides the quote. `share` is then what the message carries of the draft, which
      may be nothing. A message with fewer letters and digits than `QUOTE_LETTERS`, such
      as "Can you review?", is shown by no quote, so an answer to it in the person's own
      words leaves its task open, which is the cheaper of the two mistakes.
    - A message that names other work than a draft is not that draft, in whichever of the
      two ways it was found. The message on one side, and the draft with the message its
      task was filed for on the other, then name identifiers of one kind (pull requests by
      number, tickets by key, service-desk numbers) and share none of that kind; a plain
      number that both name ties nothing. No other draft is taken in its place.
    """
    here, text = message["conversation"], message["text"]
    stood = [draft for draft in drafts if _stood(draft, message["sent"])]
    carried = []
    for draft in stood:
        part = share(draft["text"], text)
        if part >= MATCH and (draft["conversation"] == here or _moved(draft, message)):
            carried.append((part, draft))
    if not carried:
        return _quoted(message, stood, others)
    best = max(part for part, _ in carried)
    top = [draft for part, draft in carried if part == best]
    if not _of_one_task(top):
        top = [draft for draft in top if draft["conversation"] == here]
    if not top or not _of_one_task(top):
        return None
    draft = min(top, key=itemgetter("id"))
    if _other_work(draft, text):
        return None
    return {"draft": draft["id"], "share": round(best, 3), "how": _how(draft["text"], text)}


def quoted(message, asked, others=()) -> str | None:
    """The id of the message that the person's own `message` answers by quoting it, or None.

    `message` and `others` are those of `answered`. `asked` are the messages of the same
    conversation that may have been answered, each `{"id", "text"}`, whether a draft was written
    for them or not. The rules are those for a quote there: it shows one message by its
    beginning and no other of the conversation, the person says something of their own besides,
    and what they say names no other work than the message that they quote.
    """
    shown = {one["id"] for one in asked if _quotes(message, {"asked": one}, others)
             and not _other_work({"text": "", "asked": one}, message["text"])}
    return shown.pop() if len(shown) == 1 else None


def _of_one_task(drafts) -> bool:
    """Whether all of these drafts answer the message of one task."""
    return all(draft["asked"] == drafts[0]["asked"] for draft in drafts)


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


def _quoted(message, stood, others) -> dict | None:
    """What `answered` says of a message that carries no draft: the one draft that stood
    for its conversation, where the message quotes the message of that draft's task."""
    here, text = message["conversation"], message["text"]
    own = [draft for draft in stood if draft["conversation"] == here]
    if len(own) != 1 or not _quotes(message, own[0], others) or _other_work(own[0], text):
        return None
    return {"draft": own[0]["id"], "share": round(share(own[0]["text"], text), 3),
            "how": "quoted"}


def _quotes(message, draft, others) -> bool:
    """Whether a message quotes the message a draft's task was filed for and says something
    of its own. The quote must show that message and no other message of the conversation:
    a quote that shows two messages ties the answer to neither."""
    quote, asked = message["quote"], draft["asked"]
    if not _letters(message["text"]) or not shows(quote, asked["text"]):
        return False
    return not any(shows(quote, other["text"])
                   for other in others if other["id"] != asked["id"])


def shows(quote: str | None, text: str | None) -> bool:
    """Whether a quote shows the message `text`: the words of the message's head stand in
    the quote as one run, in their order. What stands before and after them in the quote
    does not matter, because a quote is read with the name of whoever is quoted and may end
    before the quoted words do."""
    head, wording = _head(text), _wording(quote)
    return bool(head) and any(wording[at:at + len(head)] == head
                              for at in range(len(wording)))


def _head(text: str | None) -> list:
    """The beginning by which a message is known in a quote: its first words, as few as have
    `QUOTE_LETTERS` letters and digits between them, case set aside. A text with fewer in
    all has no head, and the list is empty."""
    head, letters = [], 0
    for word in _wording(text):
        head.append(word)
        letters += _letters(word)
        if letters >= QUOTE_LETTERS:
            return head
    return []


def _other_work(draft, text: str) -> bool:
    """Whether a message names other work than a draft: the message on one side, and the
    draft with the message its task was filed for on the other, name identifiers of one
    kind and share none of that kind."""
    about = _named(f'{draft["text"]}\n{draft["asked"]["text"]}')
    return any(one and other and not one & other for one, other in zip(about, _named(text)))


def _named(text: str) -> list:
    """The identifiers of work that a text names: a set for each kind of `_WORK`, their
    letters in capitals."""
    return [{found.upper() for found in kind.findall(text)} for kind in _WORK]


def _lines(text: str | None) -> str:
    """A text as it was written, but for the kind of its line ends and for the spaces and
    empty lines around it."""
    return (text or "").replace("\r\n", "\n").replace("\r", "\n").strip()


def _flat(text: str | None) -> str:
    """A text with its spaces and case set aside: every run of spaces and line breaks is one
    space, none is at either end, and capitals are folded."""
    return " ".join((text or "").split()).casefold()


def _wording(text: str | None) -> list:
    """The words of a text in the order they stand, case set aside."""
    return _WORD.findall(_flat(text))


def _words(text: str | None) -> frozenset:
    """The distinct words of a text, case set aside."""
    return frozenset(_wording(text))


def _letters(text: str | None) -> int:
    """How many letters and digits a text has."""
    return sum(1 for sign in text or "" if sign.isalnum())
