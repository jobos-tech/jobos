"""What a phone hears of the call that goes on at a recorded computer.

A meeting has begun once a program holds the microphone and the others were heard, and it is over
when the recorder says that the call is (`jobos.client.recorder.calls`). A video that plays while a
microphone is open looks the same. The server's own computer is judged by its sound, within seconds
(`jobos.server.live.Listener`). Any other one is judged by its reports, which come once a minute.

What was told stands in the records by its key, which is the computer and the second at which the
call began. So a server that is started anew in a meeting does not tell its beginning again, and
still tells its end. The end of a meeting is told where its beginning was.

That somebody said the person's name is shown and not told (`desk.Desk.show`). The words of a call
come into no record, and a message that is told waits there for its people.
"""

from __future__ import annotations

import threading
import time
import zlib
from typing import NamedTuple

from jobos.server import addressing, clock, live, timeline
from jobos.server.bot import desk, times
from jobos.server.bot.feature import MENU, Bold, Button, Feature, Press, Screen
from jobos.server.live import Call
from jobos.server.store import Client

MEETINGS, NAME = "meetings", "name"
"""The kinds of the messages about a beginning and an end, and about the person's name."""

NEWS = 1200.0
"""A call that has gone on for longer when the others are first heard in it is no news any more: the
server was away when it began, or a program has held the microphone since the morning."""

BEGAN_LASTS, OVER_LASTS = 300.0, 1800.0
"""For how many seconds it is worth to be told that a meeting began, and that it is over."""

BEFORE, AFTER = 120.0, 20.0
"""Of the sentences before a name the last two are shown, where they began no more than so many
seconds before it. Those that begin within so many seconds behind it follow into the message."""

NAME_LASTS = 120.0
"""For how many seconds after a sentence with the name it is worth to be told of it."""

QUIET = 600.0
"""For how many seconds a name is quiet for whoever said that they were not meant."""

WHO = {"them": "Them", "me": "You"}
"""How a side of a call is called, by the word that a turn has for it."""

IS_OVER = "This call is over."


class Heard(NamedTuple):
    """The last call of a computer by its report, and whether the others were heard in it."""

    call: Call
    others: bool


class Mention:
    """A name that somebody said, and the message that each person has about it. Its words are the
    listener's, so what is deleted there is not shown here either."""

    def __init__(self, call: Call, name: str, turn: dict, until: float):
        self.call, self.name = call, name
        self.start, self.end = turn["start"], turn["end"]
        self.until = until                      # when it is too late to tell somebody
        self.lock = threading.Lock()            # held while its messages change
        self.screen: Screen | None = None       # as they were shown last
        self.messages: dict[int, int] = {}      # the number of each, by the person


class Calls(live.Follower, Feature):
    """Tells that a meeting began and that it is over, and that somebody said the person's name."""

    name = "live"
    tells = (MEETINGS, NAME)

    def __init__(self, listener: live.Listener):
        """`listener` hears the calls at the server's own computer, and tells this part of them."""
        self._listener = listener
        self._mentions: dict[str, Mention] = {}         # the last one of each job
        self._quiet: dict[tuple[str, int, int, str], float] = {}
        listener.follower = self

    # What the listener asks and tells

    def wants(self, job: str) -> list[str] | None:
        store = self.bots.store
        if store.people.bot(job) is None or not store.outbox.is_on(job, NAME):
            return None
        return names(store, job)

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

    def said(self, call: Call, turn: dict) -> None:
        line = self.desk(call.job)
        if line is None or not self.bots.store.outbox.is_on(call.job, NAME):
            return
        last = self._mentions.get(call.job)
        if last is None or last.call != call or turn["start"] >= last.end + AFTER:
            name = self._called(call.job, turn["text"]) if turn["side"] == "them" else None
            if name is None:
                return
            late = turn["end"] + NAME_LASTS - self.bots.store.clock()
            last = self._mentions[call.job] = Mention(call, name, turn, time.monotonic() + late)
        line.later(lambda: self._show(line, last))

    # The name

    def _called(self, job: str, text: str) -> str | None:
        """The person's name that stands in a sentence, None where none does."""
        return next((name for name in _said_as(names(self.bots.store, job))
                     if addressing.stands(name, text)), None)

    def _show(self, line: desk.Desk, mention: Mention) -> None:
        """Bring the messages about a name up to date. The first one of each person makes a sound,
        and what follows changes it."""
        with mention.lock:
            screen = self._mentioned(mention)
            if screen is None or screen == mention.screen:
                return
            mention.screen = screen
            for person in line.people():
                if self._is_quiet(person.number, mention):
                    continue
                shown = line.show(person, screen, on=mention.messages.get(person.number),
                                  until=mention.until)
                if shown is not None:
                    mention.messages[person.number] = shown

    def _mentioned(self, mention: Mention) -> Screen | None:
        """The message about a name, None where its sentence is not there any more."""
        turns = self._listener.turns(mention.call.job)
        said = next((turn for turn in turns if turn["start"] == mention.start
                     and turn["side"] == "them"), None)
        if said is None:
            return None
        before = [turn for turn in turns
                  if mention.start - BEFORE <= turn["start"] < mention.start][-2:]
        after = [turn for turn in turns if mention.start < turn["start"] < mention.end + AFTER]
        parts = [Bold(f"Somebody said {mention.name}:"), f" {said['text']}"]
        for words, some in (("Before it", before), ("After it", after)):
            if some:
                parts += ["\n\n", Bold(words), "".join(f"\n{line_of(turn)}" for turn in some)]
        return Screen(tuple(parts), ((
            Button("Not meant", f"not:{mention.call.since}:{_mark(mention.name)}"),),))

    def _is_quiet(self, who: int, mention: Mention) -> bool:
        key = mention.call.job, who, mention.call.since, _mark(mention.name)
        return self._quiet.get(key, 0.0) > self.bots.store.clock()

    def pressed(self, press: Press) -> Screen | str | None:
        """"Not meant": the name is quiet for this person for a while, in this call."""
        word, _, rest = press.data.partition(":")
        since, _, mark = rest.partition(":")
        call = self._listener.now(press.job)
        if call is None or word != "not" or since != str(call.since):
            return IS_OVER
        name = next((name for name in _said_as(names(self.bots.store, press.job))
                     if _mark(name) == mark), None)
        if name is None:
            return None
        self._quiet[press.job, press.who.number, call.since, mark] = \
            self.bots.store.clock() + QUIET
        return f"{name} is quiet for ten minutes of this call."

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


def names(store, job: str) -> list[str]:
    """What the person of a job is called, by its settings: the name, and then the others."""
    given = store.job_settings.all(job)
    return [name for name in (given["person"], *given["others"]) if name]


def _said_as(given: list[str]) -> list[str]:
    """How somebody with these names is called in a talk. That is also the first word of a whole
    name, without a title such as "Dr."."""
    found = dict.fromkeys(given)
    for name in given:
        words = [word for word in name.split() if len(word) > 1 and not word.endswith(".")]
        found.update(dict.fromkeys(words[:1]))
    return sorted(found, key=len, reverse=True)


def _mark(name: str) -> str:
    """A name in the data of a button, which has no room for a long one."""
    return f"{zlib.crc32(name.casefold().encode()):x}"


def line_of(turn: dict) -> str:
    """A turn of a call as a line of a message."""
    return f"{WHO[turn['side']]}: {turn['text']}"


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
