"""What a phone hears of the call that goes on at a recorded computer.

A meeting has begun once a program holds the microphone and the others were heard, and it is over
when the recorder says that the call is (`jobos.client.recorder.calls`). A video that plays while a
microphone is open looks the same. The server's own computer is judged by its sound, within seconds
(`jobos.server.live.Listener`). Any other one is judged by its reports, which come once a minute.

What was told stands in the records by its key, which is the computer and the second at which the
call began. So a server that is started anew in a meeting does not tell its beginning again, and
still tells its end. The end of a meeting is told where its beginning was.
"""

from __future__ import annotations

from typing import NamedTuple

from jobos.server import clock, live, timeline
from jobos.server.bot import times
from jobos.server.bot.feature import MENU, Bold, Feature, Screen
from jobos.server.live import Call
from jobos.server.store import Client

MEETINGS = "meetings"
"""The kind of the messages about a beginning and an end."""

NEWS = 1200.0
"""A call that has gone on for longer when the others are first heard in it is no news any more: the
server was away when it began, or a program has held the microphone since the morning."""

BEGAN_LASTS, OVER_LASTS = 300.0, 1800.0
"""For how many seconds it is worth to be told that a meeting began, and that it is over."""


class Heard(NamedTuple):
    """The last call of a computer by its report, and whether the others were heard in it."""

    call: Call
    others: bool


class Calls(live.Follower, Feature):
    """Tells that a meeting began and that it is over."""

    name = "live"
    tells = (MEETINGS,)

    def __init__(self, listener: live.Listener):
        """`listener` hears the calls at the server's own computer, and tells this part of them."""
        self._listener = listener
        listener.follower = self

    # What the listener tells

    def began(self, call: Call) -> None:
        desk = self.desk(call.job)
        store = self.bots.store
        by, now = clock.of(store, call.job), store.clock()
        if desk is None or now - call.since > NEWS:
            return
        desk.tell(MEETINGS, _key(call), Screen(
            (Bold(f"A meeting began at {times.written(by, call.since, now)}{self._where(call)}."),),
            ((MENU,),)), until=now + BEGAN_LASTS)

    def ended(self, call: Call) -> None:
        desk = self.desk(call.job)
        if desk is None or not self._was_told(call):
            return
        store = self.bots.store
        by, now = clock.of(store, call.job), store.clock()
        # Whoever has not got the beginning yet is told the whole of it by this message.
        desk.withdraw(MEETINGS, _key(call))
        desk.tell(MEETINGS, f"{_key(call)}:over", Screen(
            (Bold(f"The meeting{self._where(call)} is over."),
             f"\nIt began at {times.written(by, call.since, now)} and took "
             f"{times.length(call.ended - call.since)}."),
            ((MENU,),)), until=call.ended + OVER_LASTS)

    # What the reports of the other computers tell

    def look(self, desk) -> None:
        own = self._listener.own(desk.job)
        for client in _paired(desk.store, desk.job):
            heard = _reported(client, desk.store.clock())
            if heard is None:
                continue
            if heard.call.is_over:
                self.ended(heard.call)
            elif client.id != own and heard.others:
                self.began(heard.call)

    # The words

    def _where(self, call: Call) -> str:
        """The computer of a call, where the job has several."""
        names = {client.id: client.name for client in _paired(self.bots.store, call.job)}
        return f" on {names[call.client]}" if call.client in names and len(names) > 1 else ""

    def _was_told(self, call: Call) -> bool:
        """Whether the beginning of a call was told, also by an earlier server."""
        return self.bots.store._one(
            "SELECT 1 FROM bot_messages WHERE job = ? AND kind = ? AND key = ?",
            (call.job, MEETINGS, _key(call))) is not None


def _key(call: Call) -> str:
    return f"{call.client}:{call.since}"


def _paired(store, job: str) -> list[Client]:
    """The computers that are paired with a job now."""
    return [client for client in store.clients() if client.job == job and client.ended_at is None]


def _reported(client: Client, now: float) -> Heard | None:
    """The last call of a computer as its report has it, None where nobody knows of one."""
    said = timeline.last_call(client.status, None if client.seen_at is None
                              else now - client.seen_at)
    if said is None:
        return None
    audio = timeline._part(timeline._part(client.status, "recorder"), "audio")
    # The second since which the others are quiet, None while they are heard. A recorder that cannot
    # tell gives none.
    quiet = audio.get("quiet_since", said["since"])
    return Heard(Call(client.job, client.id, said["since"], said["ended"]),
                 now - said["since"] >= live.SOUNDS and (
                     quiet is None or type(quiet) is int
                     and quiet >= said["since"] + live.SOUNDS))
