"""The refusal that a module of the server raises for a request which it does not carry out.

The rule and its sentence stand where the request is judged, and each way of asking turns them into
its own answer: the listener gives the status, the word and the sentence (`app.Handler`), and a
command prints the sentence as one line and fails (`cli`). A module that raises `Refused` needs no
error class of its own, and no status for its words in the listener's table.
"""

from __future__ import annotations

from typing import Any


class Refused(ValueError):
    """`status` is the HTTP status of the answer, `code` a stable word for the program that asks,
    and `message` a sentence for a person. `more` is what the answer holds beside the two.

    It is a `ValueError` because the commands of `jobos server` print one as a line of their own.
    """

    def __init__(self, status: int, code: str, message: str, **more: Any):
        super().__init__(message)
        self.status = status
        self.code = code
        self.more = more
