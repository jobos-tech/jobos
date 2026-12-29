"""What the job's agent asks of a model, counted: one line for each request.

JobOS calls no model, so it has no request of its own to count. It counts each request that the
job's agent makes to a model in Hermes: those of the chats, of the helpers that a chat sends off,
of scheduled runs, and the side requests that Hermes makes beside them, such as looking at a
picture. Hermes calls a hook of a plugin when such a request was answered or has failed, and
tells it the provider, the model and the numbers of tokens.

A line holds numbers and names: the job, the time, what the request was for, the name that
Hermes gives a side request, the chat, the provider and the model, how the request ended, and
four numbers of tokens. No word of a request, of an answer or of an error is in it. Every text
is held to a form here, and a text of another form is written as the empty text. Of an error
only its status and the name of its class are read, and neither is written.

The names and types of what a hook is given are those of Hermes Agent 1.1.2.
"""

from __future__ import annotations

import os
import re
import time
from collections.abc import Mapping

from . import evening

MOST = 10 ** 12
"""The largest number of tokens that a line gives for one count, which is the largest that the
server takes in. A larger one is left out, as a count that is missing."""

NAMES = {"new": ("input_tokens",),
         "cached": ("cache_read_tokens", "cache_read_input_tokens", "cached_tokens"),
         "written": ("cache_write_tokens", "cache_creation_input_tokens"),
         "output": ("output_tokens", "completion_tokens")}
"""The four counts of a line, each with the names under which a hook's `usage` can hold it. `new`
is the input that the provider did not have in its cache, `cached` what it read from there,
`written` what it put there for later, and `output` what the model wrote.

Hermes gives the first name of each row, and its `input_tokens` is the input without what was
read from the cache and without what was written there. The further names are what providers
call the same count. Hermes's `prompt_tokens` is not among the names of `new`: it is the whole
input, with the cached and the written part."""

CHATS, PASS, SCHEDULED = "chats", "daily_pass", "scheduled"
"""What a request was for: a chat of the person, with the helpers that it sends off; the daily
pass; another scheduled run."""

ANSWERED, FAILED, LATE = "answered", "error", "time"
STATUS = {401: "sign_in", 403: "sign_in", 402: "limit", 429: "limit", 404: "model",
          408: LATE, 504: LATE, 400: "rejected", 413: "rejected", 422: "rejected"}
"""How a request ended that got no answer, by the status with which the provider refused it: the
provider refused the sign-in, its limit was reached, it does not have the model, it did not answer
in time, or it refused the request. A failure with another status or with none is `FAILED`,
unless the name of the error's class has `Timeout` in it, which is `LATE` as well."""

JOB = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")
CHAT = re.compile(r"[A-Za-z0-9_.:-]{0,100}")
TASK = re.compile(r"[A-Za-z0-9_.:-]{0,60}")
NAMED = re.compile(r"[ -~]{0,100}")
"""The forms of the texts of a line: a job's short name as the server takes one, the identifier
of a chat, the name of a side request, and the name of a provider or of a model, which is of
printable characters of ASCII."""


def text(value, form: re.Pattern) -> str:
    """`value` where it is a text of the form `form`, and the empty text for everything else:
    nothing that a hook is given reaches a line in a form of its own."""
    return value if type(value) is str and form.fullmatch(value) else ""


def job(setting) -> str:
    """The job's short name from what the setting `job` holds, and the empty text where that
    names no job.

    One pair of double quotes around the name is taken off, as the tools take it off: `jobos
    hermes install` writes a name that Hermes would keep as a number or as a switch in quotes,
    and Hermes keeps that text with them.
    """
    if type(setting) is not str:
        return ""
    name = setting.strip()
    if name[:1] == '"' == name[-1:]:
        name = name[1:-1]
    return text(name, JOB)


def what(ctx) -> str:
    """What a request is for that is made where this is called. Hermes says which run of a cron
    job executes there: none is a chat, the run of the plugin's own job is the daily pass, and
    every other run is a scheduled one. So is a run that Hermes cannot be asked for, or whose
    name it does not give: nobody watches such a request either."""
    try:
        run = ctx.current_cron_execution()
        if run is None:
            return CHATS
        return PASS if run.job_name == evening.NAME else SCHEDULED
    except Exception:
        return SCHEDULED


def ended(status, kind) -> str:
    """How a request ended that failed with the status `status` and an error whose class is
    called `kind`. Either can be missing, or be something else than a number and a text."""
    word = STATUS.get(status) if type(status) is int else None
    if word is not None:
        return word
    return LATE if type(kind) is str and "Timeout" in kind else FAILED


def counts(usage) -> dict:
    """The four counts from what a hook is given as `usage`, a mapping or an object.

    Each count is taken from the first of its names that is there with a whole number from 0
    to `MOST`. A count without such a number is `None`, each of the four by itself: one that is
    missing is not 0, and the others are kept.
    """
    def number(name: str):
        try:
            value = usage[name] if isinstance(usage, Mapping) else getattr(usage, name)
        except Exception:
            return None
        return value if type(value) is int and 0 <= value <= MOST else None

    return {count: next((value for value in map(number, names) if value is not None), None)
            for count, names in NAMES.items()}


def how(hook: str, given: dict) -> str:
    """How the request ended for which Hermes called the hook `hook` with the keywords `given`.

    `post_api_request` is called for an answer, and `api_request_error` for a failure, with its
    status and with the error's class under `type` in `error`. `post_auxiliary_call` is called
    for each attempt of a side request, with a text in `error` and the class's name in
    `error_type` where the attempt failed.
    """
    error = given.get("error")
    kind = error.get("type") if type(error) is dict else given.get("error_type")
    if hook == "post_api_request" or (hook == "post_auxiliary_call" and error is None
                                      and kind is None):
        return ANSWERED
    return ended(given.get("status_code"), kind)


def line(hook: str, given: dict, name: str, word: str, chat: str) -> dict | None:
    """The line of one request: of the job `name`, made for `word` in the chat `chat`, for which
    Hermes called the hook `hook` with the keywords `given`. `None` where `name` is empty: a
    request whose job cannot be told has no line.

    The time is this computer's at the call, which Hermes makes when the answer or the failure
    has come. A request that failed has no counts, whatever the hook is given.
    """
    if not name:
        return None
    result = how(hook, given)
    return {"id": os.urandom(16).hex(), "job": name, "at": round(time.time(), 2), "what": word,
            "task": text(given.get("aux_task"), TASK) if hook == "post_auxiliary_call" else "",
            "chat": chat, "provider": text(given.get("provider"), NAMED),
            "model": text(given.get("model"), NAMED), "ended": result,
            **counts(given.get("usage") if result == ANSWERED else None)}
