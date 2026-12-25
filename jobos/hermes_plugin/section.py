"""The section of the system prompt that tells an agent which job it works for.

Hermes asks for the section's text when a session begins and keeps that text for the whole
session. It names the job and gives what the person wrote about it, the brief. No other note
is put there: what stands in the system prompt is the footing of every chat, and the brief
is the one note that only the person writes.

A chat never waits for JobOS. Finding the server and asking it have `SECONDS` together.
After that, and whenever anything fails, the section is one sentence that says so.
"""

from __future__ import annotations

import json
import threading
from typing import Callable

from .tools import Server

SECONDS = 2.0
"""How long the look-up may take before the chat begins without what it would have found."""

BRIEF_CHARACTERS = 2000
"""How much of the brief the section holds. The section is part of every request to the
model, and `jobos_recall` gives a longer brief whole."""

THREAD = "jobos-brief"
"""The name of the thread that asks the server."""


def content(read: Callable[[], dict]) -> Callable[..., str]:
    """What Hermes calls when a session begins. It is given what Hermes knows about the
    session, which is not looked at, and gives the section for the plugin's settings as
    `read` gives them at that moment. It never raises."""

    def rendered(session=None) -> str:
        try:
            return text(read())
        except Exception:       # a chat begins whatever happens here
            return ""

    return rendered


def text(settings: dict) -> str:
    """The section for an agent with these settings. The empty text where no job is set."""
    job = str(settings.get("job") or "").strip()
    if not job:
        return ""
    try:
        return _told(job, _asked(settings))
    except Exception:           # no answer, or one that is not what a server gives
        return (f"This agent works for the job `{job}`, whose JobOS server did not answer "
                "when this chat began.")


def _asked(settings: dict) -> dict | None:
    """What the server answers about the job and its brief. None where no server is found,
    where it refuses, and where its answer is not there after `SECONDS`."""
    answers: list[dict] = []

    def ask() -> None:
        try:
            answers.append(json.loads(Server(settings).about_job("brief")))
        except Exception:       # the missing answer says it
            pass

    # A daemon: a question that still waits for its answer does not keep Hermes from ending.
    thread = threading.Thread(target=ask, name=THREAD, daemon=True)
    thread.start()
    thread.join(SECONDS)
    return answers[0] if answers else None


def _told(job: str, answer: dict | None) -> str:
    """The section, from what the server answered. It raises for no answer and for one
    that is not what a server gives."""
    name = str(answer["job"].get("name") or job)
    said = [f"This agent works for the job {name}, whose short name on the JobOS server is "
            f"`{job}`. The `jobos_` tools look into the recordings, the meetings and the notes "
            "of this job and of no other."]
    brief = answer["brief"]
    if brief is None:
        said.append("The person has written nothing about this job yet. The command for it "
                    f"is `jobos server brief {job} FILE`.")
        return "\n\n".join(said)
    written = brief["text"]
    # Whatever follows this line is the person's text, to the end of the section. So what
    # is to be said about a cut is said before the text and not after it.
    if len(written) > BRIEF_CHARACTERS:
        said.append("What the person wrote about the job follows, cut after its first "
                    f"{BRIEF_CHARACTERS:,} characters: jobos_recall with kind `brief` gives "
                    "it whole.")
    else:
        said.append("What the person wrote about the job follows.")
    said.append(written[:BRIEF_CHARACTERS])
    return "\n\n".join(said)
