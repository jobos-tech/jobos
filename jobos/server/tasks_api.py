"""Tasks at the listener: what the server does for the requests of a reader and for the
owner's side of tasks.

`jobos.server.tasks` has every rule of the records. The listener keeps the routes and
hands each request over. What is here is what the records leave to their caller: whose
job a request is for, how much of it is read, and which of its values reach the records.

A reader on a work computer reads the person's chats and delivers what it read. It is a
client, and asks with the token of its pairing:

    GET  /v1/reader/plan?source=teams   what the server knows of the person's chats, for
                                        the pass that is about to read them (`Tasks.plan`),
                                        and what the icon of that computer shows of the
                                        tasks (`telling.for_the_icon`)
    POST /v1/reader/pass                what that pass read (`Tasks.file`)

A plan and a delivery are held to the job and the computer of the token they came with.
Neither is ever taken from a body or a query: a client is told of its own job and files
into the records of its own job, whatever else its request says.

The owner's side is the person, with commands and on the page, and the job's agent,
through its tools. It asks at the owner's addresses, behind the listener's gate for them:

    GET  /v1/owner/jobs/<job>/tasks              the tasks, newest first (`Tasks.tasks`);
                                                 `state` narrows them. Beside them `aside`,
                                                 how many are set aside for each reason
                                                 (`Tasks.aside`), `looks`, how many looks of
                                                 the job's agent are used today
                                                 (`Looks.today`), `not_sent`, of which tasks
                                                 the message could not be sent, `told`, which
                                                 the last message was about
                                                 (`Looks.told_last`), `last`, when
                                                 messages of the job were last read
                                                 (`Tasks.last`), and `read_meetings`, the
                                                 setting without which no promise of a
                                                 meeting is found. `standing` of a task says
                                                 why no reply is there yet
                                                 (`Looks.standings`), as it does of one task.
                                                 With `as=chat` they are for an agent, without
                                                 what is secret in their texts (`rests.listed`),
                                                 and the answer says `as` as well: an older server
                                                 passes over the word, and gives them as they were
                                                 read
    GET  /v1/owner/jobs/<job>/tasks/<id>         one task, whole (`Tasks.task`)
    GET  /v1/owner/jobs/<job>/tasks/<id>?as=chat what an agent in a chat is given of it, before it
                                                 writes a reply (`drafts.for_chat`)
    POST /v1/owner/jobs/<job>/tasks/settle       store what an agent made of one task or of several:
                                                 a reply with what it rests on, what is missing for
                                                 one, or another outcome (`drafts.settle`)
    POST /v1/owner/jobs/<job>/tasks/<id>/draft   store the reply that the person is to
                                                 send, `{"text"}` (`Tasks.draft`)
    POST /v1/owner/jobs/<job>/tasks/<id>/close   close a task that needs no reply or is
                                                 done, `{"why", "note"}` (`Tasks.close`)
    POST /v1/owner/jobs/<job>/tasks/<id>/mine    make a task the person's own, also one that
                                                 was set aside or closed, `{}` (`Tasks.mine`)
    POST /v1/owner/jobs/<job>/tasks/<id>/wait    have the person wait for somebody's answer,
                                                 `{"whom"}` (`drafts.wait`)
    POST /v1/owner/jobs/<job>/tasks/<id>/same    have it be one line with an open task, `{"as"}`
                                                 with the number of that, or with null be a line of
                                                 its own again. The answer has the task that leads
                                                 (`Tasks.same`)
    POST /v1/owner/jobs/<job>/tasks/<id>/ask     have an agent write a reply to it, `{}`, or another
                                                 one than the last, `{"word"}`. 202 where no agent
                                                 asks for work: it waits for one (`drafts.ask`)
    POST /v1/owner/jobs/<job>/tasks/<id>/wrong   say that its reply was wrong, `{}` (`drafts.wrong`)
    POST /v1/owner/jobs/<job>/drafts/forget      take out the words of the replies to one task,
                                                 `{"task"}`, or of every one, `{"all": true}`. The
                                                 answer says how many, and under `tasks` of how
                                                 many others what an agent said is forgotten
                                                 (`forgetting.forget_words`)
    POST /v1/owner/jobs/<job>/tasks/<id>/chat    say which messages of its conversation are
                                                 meant for the person, `{"follow"}`
                                                 (`Tasks.follow`)
    POST /v1/owner/jobs/<job>/tasks/<id>/card    report the card on which an agent works
                                                 on a task, `{"card", "state", "note"}`
                                                 (`Tasks.card`)
    GET  /v1/owner/jobs/<job>/reader             how the reading goes on each computer, and
                                                 the newest events (`Tasks.reader`,
                                                 `Tasks.events`); `events` says how many

A job that the server does not have is refused as everywhere. The body of a request that
changes a task is an object with the keys that its address names, and any other key is
refused, so that a misspelled one is noticed. `note` may be left out.

A value of a query reaches the records as it came, also an empty one, so that what the
records refuse is refused here. What they refuse is answered with their word and their
sentence. A fault of the server is answered 500 like every other: a failure of SQLite, or
a draft that the function which knows a sent draft named without having been given it.
The records then keep nothing of the request.
"""

from __future__ import annotations

import re
from urllib.parse import parse_qs

from jobos.server import clock, drafts, forgetting, rests, tasks, telling
from jobos.server.refused import Refused

PASS_BYTES = 4 * 1024 ** 2
"""The most bytes a delivery holds. A longer one is refused before any of it is read. A
reader leaves reads out of a delivery until it fits, and makes them again in a later
pass."""

EVENTS = 50
"""How many events of a job's readers one question is answered with, unless it asks for
another number."""

_TASKS = re.compile(r"/v1/owner/jobs/([^/]+)/tasks")
_TASK = re.compile(r"/v1/owner/jobs/([^/]+)/tasks/([^/]+)")
_SETTLE = re.compile(r"/v1/owner/jobs/([^/]+)/tasks/settle")
_FORGET = re.compile(r"/v1/owner/jobs/([^/]+)/drafts/forget")
_CHANGE = re.compile(r"/v1/owner/jobs/([^/]+)/tasks/([^/]+)/"
                     r"(draft|close|mine|wait|same|ask|wrong|chat|card)")
_READER = re.compile(r"/v1/owner/jobs/([^/]+)/reader")

# The keys that the body of each request that changes a task may hold.
_KEYS = {"draft": ("text",), "close": ("why", "note"), "mine": (), "wait": ("whom",),
         "same": ("as",), "ask": ("word",), "wrong": (), "chat": ("follow",),
         "card": ("card", "state", "note")}


def plan(handler, client, query: str) -> tuple[int, dict]:
    """`GET /v1/reader/plan`: what a reader of the application `source` is told before a
    pass, for the job of `client`. Without `source`, or with one that no reader delivers
    from, the records refuse. `front` and `say` are for the icon of its computer, which asks
    no server. A reader that does not know them passes over them."""
    store = handler.service.store
    return 200, {**store.tasks.plan(client.job, _asked(query, "source")),
                 **telling.for_the_icon(store, client.job, store.clock())}


def delivery(handler, client) -> tuple[int, dict]:
    """`POST /v1/reader/pass`: file what one pass read, for the job of `client` and under
    its identifier as the computer that read. The answer says how many tasks that filed
    and how many it closed.

    The body is the delivery as `Tasks.file` reads it: the records check every value they
    take, pass over a key they do not know, and file a delivery whole or refuse it whole.

    A look whose time is over is taken back before that. An agent that asks for work has this
    done several times a minute. Where none asks any more, the task would be said to be with one.
    """
    body, store = handler._json(PASS_BYTES), handler.service.store
    store.looks.over(client.job)
    return 200, store.tasks.file(client.job, client.id, body)


def owner(handler, method: str, path: str, query: str) -> tuple[int, dict] | None:
    """Answer a request to one of the owner's addresses of tasks, and None for any
    other request. The listener has let the request through its gate for the owner's
    addresses before, and a page key through to what `jobos.server.page` lets it read and
    change.
    """
    store = handler.service.store
    kept = store.tasks
    if method == "GET":
        match = _TASKS.fullmatch(path)
        if match:
            job, now = store.job(match.group(1))["slug"], store.clock()
            store.looks.over(job)
            for_chat, stands = _for_chat(query), store.looks.standings(job, now)
            found = [{**task, "standing": stands.get(task["id"])}
                     for task in kept.tasks(job, _asked(query, "state"))]
            settings = store.job_settings.all(job)
            # The page asks this every minute, and goes by the clock of another zone from then on.
            beside = {"aside": kept.aside(job), "looks": store.looks.today(job, now),
                      "not_sent": store.looks.not_sent(job), "told": store.looks.told_last(job),
                      "last": kept.last(job), "read_meetings": settings["read_meetings"],
                      "zone": settings["zone"]}
            if for_chat:
                return 200, {"tasks": rests.listed(store, job, found, tasks.PREVIEW), **beside,
                             "as": "chat"}
            if store.autopilot.is_on(job):      # the page then has a view of it
                beside["autopilot"] = {"needs": store.autopilot.needs(job)}
            if handler.of_page and (newest := store.newest_deletion(job)) is not None:
                beside["deleted"] = newest      # by which it takes down what it still shows of that
            return 200, {"tasks": found, **beside}
        match = _TASK.fullmatch(path)
        if match:
            job = store.job(match.group(1))["slug"]
            store.looks.over(job)
            if not _for_chat(query):
                task = kept.task(job, match.group(2))
                standing = store.looks.standing(job, task["id"], store.clock())
                pilot = store.autopilot.at(job, task)
                place = store.workstreams.shown(job, task["id"])
                return 200, {"task": {**task, "standing": standing,
                                      **({"autopilot": pilot} if pilot else {}),
                                      **({"workstream": place} if place else {})}}
            return 200, drafts.for_chat(store, handler.service.archive.root, job, match.group(2),
                                        clock.of(store, job))
        match = _READER.fullmatch(path)
        if match:
            job = store.job(match.group(1))["slug"]
            return 200, {"readers": kept.reader(job), "events": kept.events(job, _events(query))}
    match = _SETTLE.fullmatch(path)
    if method == "POST" and match:
        job = store.job(match.group(1))["slug"]
        return 200, drafts.settle(store, handler.service.archive.root, job, handler._json(),
                                  clock.of(store, job), store.clock())
    match = _FORGET.fullmatch(path)
    if method == "POST" and match:
        job = store.job(match.group(1))["slug"]
        gone = forgetting.forget_words(store, job, _forgets(handler._json()), store.clock(),
                                       handler.way)
        return 200, {"forgotten": gone["replies"], "tasks": len(gone["tasks"])}
    match = _CHANGE.fullmatch(path)
    if method == "POST" and match:
        change = match.group(3)
        body = _body(handler, _KEYS[change])
        job, identifier = store.job(match.group(1))["slug"], match.group(2)
        if change == "draft":
            return 201, {"draft": kept.draft(job, identifier, body.get("text"))}
        if change == "close":
            return 200, {"task": kept.close(job, identifier, body.get("why"),
                                            body.get("note", ""), handler.way)}
        if change == "mine":
            return 200, {"task": kept.mine(job, identifier, handler.way)}
        if change == "wait":
            return 200, {"task": drafts.wait(store, job, identifier, body.get("whom"),
                                             store.clock(), handler.way)}
        if change == "same":
            # Without the key it is not the same as with null, which parts them.
            return 200, {"task": kept.same(job, identifier, body.get("as", ""), handler.way)}
        if change == "ask":
            now = store.clock()
            task = drafts.ask(store, job, identifier, body.get("word"), now, handler.way)
            return 200 if store.looks.asks(job, now) else 202, {"task": task}
        if change == "wrong":
            return 200, {"task": drafts.wrong(store, job, identifier, store.clock(),
                                              handler.way)}
        if change == "chat":
            # Without the key it is not the same as with null, which takes the word back.
            return 200, {"task": kept.follow(job, identifier, body.get("follow", ""),
                                             handler.way)}
        return 200, {"task": kept.card(job, identifier, body.get("card"), body.get("state"),
                                       body.get("note", ""))}
    return None


def _for_chat(query: str) -> bool:
    """Whether the tasks are asked for as an agent is given them, which `as=chat` says."""
    how = _asked(query, "as")
    if how not in (None, "chat"):
        raise tasks.TasksError("bad_request", "as must be chat, or be left out")
    return how is not None


def _body(handler, named: tuple) -> dict:
    """The body of a request that changes a task: an object that holds no other key than
    those its address names. A key that is left out is for the records to miss."""
    body = handler._json()
    others = sorted(set(body) - set(named))
    if others:
        raise tasks.TasksError("bad_request", "this request takes "
                                              f"{', '.join(named) or 'no key'} "
                                              f"and not: {', '.join(others)}")
    return body


def _forgets(body: dict) -> int | None:
    """Of which task the words of the replies are to be taken out, and None for every one."""
    [(what, which)] = body.items() if len(body) == 1 else [("", None)]
    if what == "task" and type(which) is int:
        return which
    if what == "all" and which is True:
        return None
    raise Refused(400, "bad_request", 'The words are forgotten of one task, `{"task": 12}`, or of '
                                      'every one, `{"all": true}`.')


def _events(query: str) -> int:
    """How many events a question about a job's readers asks for: `events` of its query,
    a whole number from 1 to `tasks.EVENTS_LIMIT` in digits, and `EVENTS` without it."""
    asked = _asked(query, "events")
    if asked is None:
        return EVENTS
    if not re.fullmatch(r"[0-9]{1,9}", asked) or not 1 <= int(asked) <= tasks.EVENTS_LIMIT:
        raise tasks.TasksError("bad_request", "events must be a whole number from 1 to "
                                              f"{tasks.EVENTS_LIMIT}")
    return int(asked)


def _asked(query: str, key: str) -> str | None:
    """The value of `key` in the query of a request as it came, also an empty one, and
    None where the query does not hold the key. Of a key that is given more than once the
    first value counts, as elsewhere in the listener."""
    return parse_qs(query, keep_blank_values=True).get(key, [None])[0]
