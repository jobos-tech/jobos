"""That a computer records nothing although it should, told once when it has lasted five minutes and
once when it is over.

What counts is the rule of the icon on the recorded computer (`jobos.client.watch`), as far as a
server can know it. A computer that is paused, locked, asleep or switched off records nothing and is
well. One whose recorder says what keeps it from recording is not, and neither is one whose recorder
runs and writes nothing.

A recorder that ends by itself says nothing any more, and to the server that looks like a computer
that sleeps. The two are told apart on the server's own computer alone, which is on while the server
runs. Elsewhere the icon there tells the person.

Time is counted in looks, as the icon counts it: nobody looks while the server's computer sleeps. An
outage that was told stands in the records until it is over, so a server that is started anew does
not tell it again and still tells its end.
"""

from __future__ import annotations

from typing import NamedTuple

from jobos.client import describe
from jobos.server import clock, timeline
from jobos.server.bot import times
from jobos.server.bot.computers import RECORDING, SILENT, WHY, Computer, standing
from jobos.server.bot.feature import MENU, Bold, Button, Feature, Screen

KIND = "recording"

LOOK = 15.0
"""How many seconds a look stands for (`bots.LOOKS`)."""

AFTER = 300.0
"""After how many seconds of an outage it is told."""

LASTS = 86400.0
"""For how many seconds it is worth to be told, where a person cannot be reached."""

OPENS = "If its desktop asks which screen to share, choose the screen there and allow it."

DO = {
    "consent_needed": "The command jobos client allow there has the system ask for it.",
    "ring_away": "The command jobos client status there says where it looks for it.",
    "disk_full": "It goes on by itself once there is more room.",
    "opening": OPENS,
    "share_ended": OPENS,
}
"""The words of `timeline.state` that are an outage once they last, each with what can be done."""


class Outage(NamedTuple):
    """What is not recorded, why not, and what can be done about it."""

    what: str
    why: str
    do: str
    since: float | None


class Outages(Feature):
    """Tells everybody on the bot when a computer records nothing, and when it does again."""

    name = "outages"
    least = "maintenance"
    tells = (KIND,)

    def __init__(self, present):
        """`present` is the server's `jobos.server.present.Present`, which knows whether a recorder
        runs on the server's own computer."""
        self._present = present
        self._lasts: dict[str, float] = {}      # by its pairing, how long each outage has lasted

    def look(self, desk) -> None:
        store = self.bots.store
        told = {client: (what, since) for client, what, since in store._all(
            "SELECT client, what, since FROM bot_outages WHERE job = ?", (desk.job,))}
        for one in standing(store, desk.job):
            known = next((pairing for pairing in one.pairings if pairing in told), None)
            outage = self._outage(one)
            if outage is None:
                self._lasts.pop(one.client.id, None)
                if known and one.word == RECORDING:
                    self._over(desk, one, known, *told[known])
                continue
            lasts = self._lasts[one.client.id] = self._lasts.get(one.client.id, 0.0) + LOOK
            if lasts >= AFTER and not known:
                self._began(desk, one, outage, lasts)

    def _outage(self, one: Computer) -> Outage | None:
        """What a computer lacks now, None where it lacks nothing or that is as it should be."""
        if one.word in DO:
            return Outage("Nothing", WHY[one.word], DO[one.word], one.since)
        if one.word == SILENT and self._present.has_ended(one.client):
            return Outage("Nothing", "its recorder has ended by itself",
                          f"The command {describe.AT_LOGIN} there starts it again.", one.since)
        return _written(one) if one.word == RECORDING else None

    def _began(self, desk, one: Computer, outage: Outage, lasts: float) -> None:
        store = self.bots.store
        by, now = clock.of(store, desk.job), store.clock()
        since = now - lasts if outage.since is None else outage.since
        # First told and then noted: where the server ends in between, the message has its key.
        desk.tell(KIND, _key(one.client.id, since), Screen(
            (Bold(f"{outage.what} is recorded on {one.client.name} since "
                  f"{times.written(by, since, now)}."),
             f"\n{outage.why[0].upper()}{outage.why[1:]}. {outage.do}"), LOOK_AT),
            least=self.least, until=now + LASTS)
        with store.transaction() as db:
            db.execute("INSERT INTO bot_outages VALUES (?, ?, ?, ?)",
                       (desk.job, one.client.id, outage.what, since))

    def _over(self, desk, one: Computer, client: str, what: str, since: float) -> None:
        store = self.bots.store
        by, now = clock.of(store, desk.job), store.clock()
        until = one.since if one.since is not None and one.since > since else now
        # Whoever did not get the first message yet is told the whole of it by this one.
        desk.withdraw(KIND, _key(client, since))
        desk.tell(KIND, f"{_key(client, since)}:over", Screen(
            (Bold(f"{one.client.name} records again."),
             f"\n{what} was recorded from {times.written(by, since, now)} to "
             f"{times.written(by, until, now)}: {times.length(until - since)}."), LOOK_AT),
            least=self.least, until=now + LASTS)
        with store.transaction() as db:
            db.execute("DELETE FROM bot_outages WHERE job = ? AND client = ?", (desk.job, client))


LOOK_AT = ((Button("Status", of="status"), Button("Ping", of="ping")), (MENU,))


def _key(client: str, since: float) -> str:
    return f"{client}:{int(since)}"


def _written(one: Computer) -> Outage | None:
    """What a recorder does not write although it says that it records. The two moments in its
    report are both on the clock of its own computer."""
    recorder = timeline._part(one.client.status, "recorder")
    at, silent = describe.written(recorder), {}
    for track, what in (("video", "No picture"), ("audio", "No sound")):
        since = timeline._part(recorder, track).get("silent_since")
        if at is not None and type(since) in (int, float) and at - since > describe.SILENT_SECONDS:
            silent[what] = one.client.seen_at - (at - since)
    if not silent:
        return None
    what, since = "Nothing" if len(silent) > 1 else [*silent][0], min(silent.values())
    if why := describe.refusal(recorder):
        return Outage(what, why, describe.TRIES_AGAIN, since)
    return Outage(what, "its recorder runs and does not write it",
                  f"There, the command jobos client stop ends it, and {describe.AT_LOGIN} starts "
                  "it again.", since)
