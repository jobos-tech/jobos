"""What Hermes does at some words of an answer, and how the words of others stand in one so that it
does nothing.

Hermes looks through each answer that it sends to a messenger. At `MEDIA:` with a path it attaches
that file of the person's computer, and in a chat it does so for the bare path of a file as well.
For a picture that stands there by its address, in Markdown or in HTML, it fetches that address and
sends the picture, which tells whoever chose the address that somebody read it. A mark in double
brackets says how a file is sent, and is cut out. An agent sends a file to the person in this way,
so what it writes itself is left alone.

Some things it hands on word for word because JobOS asks for it: the list of a day's work, and a
reply with what it rests on. The title of a web page or a message can have such a word in it, and
somebody else has chosen that. `broken` puts a blank into each of them. A sign that nobody sees, as
`replies` puts into a message that no model writes, would not hold here: a model leaves out what it
does not see.

The rules of Hermes are `extract_media`, `extract_images` and `extract_local_files` of
`BasePlatformAdapter` in `gateway/platforms/base.py`, read in its source of 30 December 2026.

In a prompt Hermes replaces some words before any model reads it. `inert` keeps it from that.
"""

from __future__ import annotations

import re
from typing import Any

FORMS = re.compile(r"media(?=:)|\[(?=\[(?:as_document|audio_as_voice)\]\])", re.IGNORECASE)
"""What Hermes acts on wherever it sends a text, also in the message of a scheduled job and in what
`hermes send` is given. For `media:` with a path or with words in quotation marks it attaches that
file, and it has no switch against this."""

HIDES = re.compile(r"\](?=\()|<(?=[a-z/])", re.IGNORECASE)
"""Where a link or a picture begins whose address a messenger does not show, `[your
bank](https://...)` or `<a href="https://...">`. A tag also makes Hermes send the whole message to
Telegram as HTML, where ``` is no mark."""

BEGINS = re.compile(r"(?<![/:\w.])(?:~/|/|[a-z]:[/\\])(?=[\w.-])", re.IGNORECASE)
"""Where Hermes sees the path of a file begin."""

RUN = re.compile(r"[\w./\\:~-]+")
"""The signs of which a path is made, as many as stand together."""

ENDING = re.compile(r".*[\w.-]\.\w")
"""A run up to the last ending of a file in it. Hermes has a list of the endings that it sends, and
every one counts here, because that list grows."""

PUTS_IN = re.compile(r"(?<![\w/])@(?=[a-z][\w-]*:\S|(?:diff|staged)\b)", re.IGNORECASE)
"""Where Hermes puts something of the computer into a prompt: at `@file:NAME` that file of the
folder in which the chat works, at `@url:ADDRESS` what it fetches from there, and likewise at
`@folder:`, `@git:`, `@diff`, `@staged` and the words that a plugin adds. It stands at the end of
the prompt then, so a quotation does not hold it. (`agent/context_references.py` in Hermes Agent
1.1.2, tried there with a file.)"""

UNSEEN = re.compile("[\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180b-\u180f\u200b-\u200f"
                    "\u202a-\u202e\u2060-\u206f\u3164\ufe00-\ufe0f\ufeff\uffa0\ufff0-\ufff8"
                    "\U000e0000-\U000e0fff]")
"""The signs that Unicode has nobody see (`Default_Ignorable_Code_Point`). One of them within such a
word hides the word from a rule, and a model that leaves it out makes the word whole again."""


def broken(given: Any) -> Any:
    """A text of others in which Hermes finds nothing to act on, or an answer of a tool with each of
    its texts so. A text that has nothing of the kind is given back as it is."""
    if isinstance(given, dict):
        return {key: broken(one) for key, one in given.items()}
    if isinstance(given, list):
        return [broken(one) for one in given]
    if not isinstance(given, str):
        return given
    seen = UNSEEN.sub("", given)
    apart = RUN.sub(_apart, HIDES.sub(_with_a_blank, FORMS.sub(_with_a_blank, seen)))
    return given if apart == seen else apart


def inert(prompt: str) -> str:
    """A prompt in which Hermes replaces nothing. The `@` of such a word becomes the wide one, as
    Hermes itself does it with words that the person did not write, and a model reads on."""
    return PUTS_IN.sub("\uff20", prompt)


def _with_a_blank(mark: re.Match) -> str:
    return mark[0] + " "


def _apart(run: re.Match) -> str:
    """A run with a blank behind each beginning of a path that goes on to the ending of a file. A
    blank behind the first alone would let a path begin at the next one."""
    ends = ENDING.match(run[0])
    return BEGINS.sub(_with_a_blank, run[0][:ends.end()]) + run[0][ends.end():] if ends else run[0]
