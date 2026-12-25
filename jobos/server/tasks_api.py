"""Tasks at the listener: what the server does for the requests of a reader.

A reader on a work computer reads the person's chats and delivers what it read
(`jobos.server.tasks` has every rule of what becomes of that). It is a client, and asks
with the token of its pairing:

    GET  /v1/reader/plan?source=teams   what the server knows of the person's chats, for
                                        the pass that is about to read them (`Tasks.plan`)
    POST /v1/reader/pass                what that pass read (`Tasks.file`)

The listener keeps the routes and hands each request over, with the client whose token
came with it. What is here is what the records leave to their caller.

A plan and a delivery are held to the job and the computer of the token they came with.
Neither is ever taken from a body or a query: a client is told of its own job and files
into the records of its own job, whatever else its request says.

A value of the query reaches the records as it came, also an empty one, so that what the
records refuse is refused here. What they refuse is answered with their word and their
sentence. A fault of the server is answered 500 like every other: a failure of SQLite, or
a draft that the function which knows a sent draft named without having been given it.
The records then keep nothing of the request.
"""

from __future__ import annotations

from urllib.parse import parse_qs

PASS_BYTES = 4 * 1024 ** 2
"""The most bytes a delivery holds. A longer one is refused before any of it is read. A
reader leaves reads out of a delivery until it fits, and makes them again in a later
pass."""


def plan(handler, client, query: str) -> tuple[int, dict]:
    """`GET /v1/reader/plan`: what a reader of the application `source` is told before a
    pass, for the job of `client`. Without `source`, or with one that no reader delivers
    from, the records refuse."""
    return 200, handler.service.store.tasks.plan(client.job, _asked(query, "source"))


def delivery(handler, client) -> tuple[int, dict]:
    """`POST /v1/reader/pass`: file what one pass read, for the job of `client` and under
    its identifier as the computer that read. The answer says how many tasks that filed
    and how many it closed.

    The body is the delivery as `Tasks.file` reads it: the records check every value they
    take, pass over a key they do not know, and file a delivery whole or refuse it whole.
    """
    body = handler._json(PASS_BYTES)
    return 200, handler.service.store.tasks.file(client.job, client.id, body)


def _asked(query: str, key: str) -> str | None:
    """The value of `key` in the query of a request as it came, also an empty one, and
    None where the query does not hold the key. Of a key that is given more than once the
    first value counts, as elsewhere in the listener."""
    return parse_qs(query, keep_blank_values=True).get(key, [None])[0]
