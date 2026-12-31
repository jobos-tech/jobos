"""The owner's requests about the bot of a job in Telegram (`jobos.server.bot`), as the page sends
them: how it stands and who is on it, connecting one, giving and taking roles, and taking it away.

Whoever sends one is the person at this computer, who has the records. So they may do what the owner
of the bot may, as with the commands `jobos server bot`. Handing the bot over is not among it: that
is asked about twice, and the bot and its command do so.

A token comes in with one request and goes out with none. Until somebody says that the bot is theirs
it is in the memory of the server (`connecting.Begun`), and from then on in its file.
"""

from __future__ import annotations

import re

from jobos.server.bot import connecting, live, members, menu, people
from jobos.server.bot.feature import ROLES, TITLES
from jobos.server.refused import Refused

_ADDRESS = re.compile(r"/v1/owner/jobs/([^/]+)/bot"
                      r"(?:/(connect|wrote|owner|cancel|role|disconnect))?")

_KEYS = {"connect": {"token"}, "owner": {"number"}, "role": {"number", "role"}}
"""The keys that the body of a request has. The others have an empty one."""


def owner(handler, method: str, path: str, query: str) -> tuple[int, dict] | None:
    """Answer the requests about the bot of a job, and None for any other. Each is answered with how
    the bot stands after it (`standing`).

        GET  .../bot              nothing is done
        POST .../bot/connect      `{"token"}`: ask Telegram whose it is, and wait for its owner
        POST .../bot/wrote        `{}`: ask Telegram who has pressed Start by now
        POST .../bot/owner        `{"number"}`: that one is the person, and the bot is connected
        POST .../bot/cancel       `{}`: wait for nobody any more
        POST .../bot/role         `{"number", "role"}`: give somebody a role, or with null take them
                                  off the bot
        POST .../bot/disconnect   `{}`: take the bot away, with its people and its token
    """
    match = _ADDRESS.fullmatch(path)
    what = match and match[2]
    if not match or method != ("POST" if what else "GET"):
        return None
    bots = handler.service.bots
    job = bots.store.job(match[1])["slug"]
    if what:
        body, keys = handler._json(), _KEYS.get(what, set())
        if set(body) != keys:
            raise Refused(400, "bad_request", "this request takes "
                                              f"{' and '.join(sorted(keys)) or 'no key'}")
        number = body.get("number")
        if "number" in keys and type(number) is not int:
            raise Refused(400, "bad_request", "number is the one that the list has for somebody")
        if what == "connect":
            _connect(bots, job, body["token"])
        elif what == "wrote":
            bots.begun.look(job)
        elif what == "owner":
            bots.begun.own(job, number, bots, handler.way)
        elif what == "cancel":
            bots.begun.cancel(job)
        elif what == "role":
            _give(bots, job, number, body["role"], handler.way)
        else:
            connecting.disconnect(bots.store, bots.dirs, job, handler.way)
    return 200, standing(bots, job)


def standing(bots, job: str) -> dict:
    """How the bot of a job stands, who is on it and who wrote to it. `model` is what there is to
    say of the speech model for calls while it is not here, and empty otherwise. `nameless` is
    whether it is to tell that somebody said the person's name and has none to listen for
    (`live.nameless`). `connecting` is the one that somebody is waited for in, until the moment
    `until`."""
    store, begun = bots.store, bots.begun.at(job)
    there, calls = store.people.bot(job), bots.features.get("live")
    return {
        "bot": there and {
            "name": there.name, "link": people.link(there.name),
            "connected_at": there.connected_at, "token": bool(people.token(bots.dirs, job)),
            "well_at": there.well_at, "failed_at": there.failed_at, "failure": there.failure},
        "model": calls.model(job) if calls else "",
        "nameless": bool(calls) and live.nameless(store, job),
        "people": [{"number": one.number, "name": one.name, "at": one.at, "role": one.role,
                    "blocked": one.blocked} for one in store.people.all(job)],
        "wrote": [one._asdict() for one in store.people.strangers(job)],
        "roles": [{"role": role, "title": TITLES[role], "sees": members.SEES[role]}
                  for role in reversed(ROLES)],
        "connecting": begun and {
            "name": begun.there.name, "link": begun.there.link, "until": begun.until,
            "wrote": [{"number": one.number, "name": one.name, "at": one.at}
                      for one in begun.wrote]},
    }


def _connect(bots, job: str, token: object) -> None:
    try:
        bots.begun.begin(job, token if isinstance(token, str) else "")
    except Refused:
        raise
    except ValueError as error:         # what is no token, in a sentence that does not repeat it
        raise Refused(400, "bad_token", str(error)) from None


def _give(bots, job: str, number: int, role: str | None, way: str) -> None:
    """Give somebody a role, who is told so by the bot. What they are already is no news."""
    before = bots.store.people.person(job, number)
    now = bots.store.people.give(job, "owner", number, role, way)
    if now is None or before and before.role == now.role:
        return
    menu.told_role(bots.store, job, now)
    desk = bots.desk(job, members.NAME)
    if desk:
        desk.wake()
