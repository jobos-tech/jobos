"""How the computers of a job stand, as the bot says it: whether each records (`Status`), and
whether each answers (`Ping`).

What a computer does is the server's own word for it (`timeline.state`). Since when it does that is
told by the recordings, because a report says how things are and not how long they have been so. A
computer calls the server once a minute and takes no call from it, so "answers" means that it was
heard from lately.
"""

from __future__ import annotations

from typing import NamedTuple

from jobos import paths, ring
from jobos.server import agent_state, clock, timeline
from jobos.server.bot import times
from jobos.server.bot.feature import MENU, Bold, Button, Feature, Press, Screen
from jobos.server.clock import Clock
from jobos.server.store import Client

DAY = 86400

RECORDING, SILENT, PAUSED = "recording", "silent", "paused"
"""Three words of `timeline.state` that are said in a way of their own."""

WHY = {
    "locked": "its screen is locked",
    "dark": "its screen is off",
    "no_session": "nobody is logged in at its screen",
    "consent_needed": "its system does not let JobOS record the screen",
    "opening": "its recorder is opening the share of the screen",
    "share_ended": "its desktop has ended the sharing of the screen",
    "unbound": "its recorder waits for the pairing",
    "ring_away": "the directory for its recordings is not there",
    "disk_full": "its disk has too little room",
    "stopped": "its recorder was stopped",
    "unreadable": "its last report cannot be read",
}
"""Why a computer records nothing, by the word that the server has for it. The page has a sentence
for each of them as well (`pagefiles/computers.js`)."""

AGAIN = (Button("Look again"), MENU)

NO_PASS = "The agent has no daily pass."
ANEW = "The agent's daily pass comes once Hermes's gateway was started anew."

_NO_PASS = {
    agent_state.NONE: NO_PASS,
    agent_state.PAUSED: "The agent's daily pass is paused in Hermes.",
    agent_state.NO_GATEWAY: "The agent's daily pass does not come, because no gateway of Hermes "
                            "runs.",
    agent_state.NO_ACCOUNT: "The agent's daily pass does not come, because no account is signed in "
                            "for the agent.",
    agent_state.RESTART: ANEW, agent_state.STAYS_OPEN: ANEW,
}
"""Why the daily pass of an agent does not come (`jobos.server.agent_state`)."""


class Computer(NamedTuple):
    """A computer that is paired with a job."""

    client: Client
    """The pairing that is in force."""

    pairings: tuple[str, ...]
    """All of its pairings, the newest first (`timeline.computers`)."""

    word: str | None
    """What it does now (`timeline.state`)."""

    since: float | None
    """Since when it records, or when its last recording ended where it does not. None where nobody
    can say."""

    @property
    def waiting(self) -> int:
        """How many recordings wait there to be sent, by its last report."""
        said = self.client.status.get("waiting") if isinstance(self.client.status, dict) else None
        return said if type(said) is int and said > 0 else 0


def standing(store, job: str) -> list[Computer]:
    """The computers of a job by their names, as they stand now."""
    now, paired = store.clock(), store.clients()
    stands = timeline.computers(paired)
    there = [client for client in paired if client.job == job and client.ended_at is None]
    # A period more than a day, so that what has gone on for longer is seen to have.
    found = timeline.stretches(store, job, int(now) - DAY - ring.PERIOD) if there else []
    computers = []
    for client in sorted(there, key=lambda client: (client.name.casefold(), client.id)):
        pairings = tuple(one.id for one in reversed(paired) if stands[one.id] == client.id)
        word = timeline.state(client.status, None if client.seen_at is None
                              else now - client.seen_at)
        one = Computer(client, pairings, word, None)
        own = [stretch for stretch in found if stretch["client"] in pairings]
        computers.append(one._replace(since=_since(store, one, own, now)))
    return computers


def _since(store, one: Computer, own: list[dict], now: float) -> float | None:
    """`Computer.since` by the recordings of the last day. What waits on the computer can lie in a
    gap of them, and then nobody can say."""
    last = max(own, key=lambda stretch: stretch["end"], default=None)
    if one.word == RECORDING:
        opened = _opened(one.client.status)
        if last and (now - last["end"] <= ring.PERIOD + timeline.COMES_SECONDS if opened is None
                     else opened <= last["end"] + timeline.LATE_SECONDS):
            return last["start"]
        return None if last and one.waiting else opened
    if one.waiting:
        return None
    if last:
        return last["end"]
    return max((films[0]["end"] for pairing in one.pairings
                if (films := store.screen_text.lately(pairing))), default=None)


def _opened(status: object) -> int | None:
    """When the file began that the recorder of a computer writes now, by its report."""
    writing = timeline._part(timeline._part(status, "recorder"), "writing")
    names = (ring.parse_name(name) for name in writing.values() if isinstance(name, str))
    return min((name[1] for name in names if name), default=None)


def line(one: Computer, by: Clock, now: float) -> str:
    """Whether a computer records, without a full stop: "Recording since 08:02"."""
    since = "" if one.since is None else f" since {times.written(by, one.since, now)}"
    if one.word == RECORDING:
        is_long = one.since is not None and one.since < now - DAY
        return "Recording for more than a day" if is_long else f"Recording{since}"
    if one.word == SILENT:
        return (f"Not heard from since {times.written(by, one.client.seen_at, now)}: it is off, "
                "asleep or offline, or JobOS does not run there")
    if one.word is None:
        return ("Paired, and not heard from yet" if one.client.seen_at is None else
                "Not recording: no recorder runs there")
    if one.word == PAUSED:
        return f"Paused{since}"
    # A capture module that was installed beside JobOS can have a word of its own.
    return f"Not recording{since}: {WHY.get(one.word) or f'its recorder says {one.word[:40]}'}"


class Status(Feature):
    """What each computer does, and up to when what it recorded is here."""

    name = "status"
    label = "Status"

    def __init__(self, present, archive):
        """`present` is the server's `jobos.server.present.Present`, which knows what has arrived,
        and `archive` its `jobos.server.archive.Archive`."""
        self._present, self._archive = present, archive

    def line(self, job: str) -> str:
        """Whether the job's computer records, for the home menu. Of several it is how many do."""
        store = self.bots.store
        found = standing(store, job)
        if not found:
            return "No computer records for this job yet"
        if len(found) == 1:
            return line(found[0], clock.of(store, job), store.clock())
        records = sum(one.word == RECORDING for one in found)
        return f"{records} of {len(found)} computers are recording"

    def pressed(self, press: Press) -> Screen:
        store = self.bots.store
        by, now, parts = clock.of(store, press.job), store.clock(), []
        for one in standing(store, press.job):
            parts += [Bold(one.client.name), "\n", self._of(one, by, now), "\n\n"]
        if not parts:
            parts = ["No computer records for this job yet.\n\n"]
        if self._archive.no_room():
            parts.append("The server takes no recordings now, because its disk has too little "
                         "room. They wait on the computers.\n\n")
        if said := daily_pass(self.bots.dirs, press.job, by, now):
            parts.append(f"{said}\n\n")
        parts.append(f"Times are the job's, {times.zone(by, now)}.")
        return Screen(tuple(parts), (AGAIN,))

    def _of(self, one: Computer, by: Clock, now: float) -> str:
        said = [f"{line(one, by, now)}."]
        if one.word not in (None, SILENT):
            said.append(f"Last heard from at {times.written(by, one.client.seen_at, now)}.")
        said.append(self._here(one, by, now))
        if one.waiting:
            wait = "recording waits" if one.waiting == 1 else "recordings wait"
            said.append(f"{one.waiting} {wait} there to be sent.")
        return "\n".join(said)

    def _here(self, one: Computer, by: Clock, now: float) -> str:
        """Up to when the pictures of a computer are here, and the words on them."""
        pictures, words, are_read = next(
            (here for pairing in one.pairings if (here := self._present.here(pairing))[0]),
            (None, None, True))
        if pictures is None:
            return "No picture of it is here yet."
        upto = f"Its pictures are here up to {times.written(by, pictures, now)}"
        if not are_read:
            return f"{upto}. The words on them are not read."
        if words is None:
            return f"{upto}. The words on them are still to be read."
        return f"{upto}, and the words on them up to {times.written(by, words, now)}."


class Ping(Feature):
    """Whether the server and each computer answer, and nothing of what they hold."""

    name = "ping"
    label = "Ping"
    least = "maintenance"

    def pressed(self, press: Press) -> Screen:
        store = self.bots.store
        by, now = clock.of(store, press.job), store.clock()
        said = ["The server answers.",
                *(self._of(one, by, now) for one in standing(store, press.job))]
        if len(said) == 1:
            said.append("No computer is paired with this job yet.")
        return Screen(("\n".join(said),), (AGAIN,))

    @staticmethod
    def _of(one: Computer, by: Clock, now: float) -> str:
        seen, name = one.client.seen_at, one.client.name
        if seen is None:
            return f"{name} is paired and has not been heard from yet."
        if now - seen <= timeline.SILENT_SECONDS:
            return f"{name} answers."
        return f"{name} does not answer. It was last heard from at {times.written(by, seen, now)}."


def daily_pass(dirs: paths.Dirs, job: str, by: Clock, now: float) -> str:
    """When the daily pass of the job's agent comes, in a sentence, and before that whether the last
    one failed. Empty for a job without a Hermes agent (`agent_state.told`)."""
    agent = agent_state.told(dirs, job)
    if agent["has"] != agent_state.HERMES:
        return ""
    stands, at = agent["daily"]["stands"], agent["daily"]["at"]
    if stands == agent_state.FAILED:
        ran, because = (agent["daily"]["failed"][key] for key in ("at", "because"))
        return (f"The agent's last daily pass failed at {times.written(by, ran, now)}"
                + (f", because {because}" if because else "") + "."
                + (f" The next one comes at {times.written(by, at, now)}." if at else ""))
    if stands == agent_state.COMES:
        return ("Hermes does not say when the agent's daily pass comes." if at is None else
                f"The agent's daily pass comes at {times.written(by, at, now)}.")
    return _NO_PASS[stands]
