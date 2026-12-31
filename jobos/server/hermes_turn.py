"""Whether a turn of Hermes started this program.

Some things are the person's alone to say or to set, such as a yes to a step of their agent, or how
they write. A command for one of these asks here first. An agent has a terminal in most chats, those
of the person's own among them, and what a colleague wrote and the agent reads there can ask it for
just that.

It is no wall: a program can take the marks away, and one that has the owner token can ask the
server itself.
"""

from __future__ import annotations

import os

MARKS = ("HERMES_SESSION_ID", "HERMES_TURN_LINEAGE")
"""The marks in the environment of what a turn of Hermes Agent 1.1.2 starts, and of what that starts
in its turn: the chat, for a command in its terminal, and one for the Python of its tool
`execute_code` as well, which has not the first."""


def started_this() -> bool:
    return any(map(os.environ.get, MARKS))
