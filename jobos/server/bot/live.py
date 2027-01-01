"""What a phone hears of the call that goes on at a recorded computer: that it began and that it is
over, that somebody said the person's name, and its last words.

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

from jobos.server import (addressing, clock, live, live_hearing, meetings, timeline,
                          transcribe)
from jobos.server.bot import desk, times
from jobos.server.bot.feature import MENU, Bold, Button, Feature, Press, Screen, size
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

NAME_LASTS = live_hearing.SLOW
"""For how many seconds after somebody said the name it is worth to be told of it. The others have
gone on to something else then."""

QUIET = 600.0
"""For how many seconds a name is quiet for whoever said that they were not meant."""

WHO = {"them": "Them", "me": "You"}
"""How a side of a call is called, by the word that a turn has for it."""

IS_OVER = "This call is over."

TOO_SLOW = "The server's computer is too slow to hear this call as it goes on."

LINES, ROOM = 60, 3600
"""How many lines a transcript has here at the most, and how many characters, so that it is one
message with what stands around it. The newest ones are shown."""

LATELY = 30 * 86400
"""The last meeting is looked for so many seconds back."""

ELSEWHERE = ("Only the server's own computer is heard at once. What is said at another one comes "
             "here five to ten minutes later.")

NOT_WANTED = ("What is said is heard at once only while \"Somebody said your name\" is on in "
              "Settings or a meeting chat is open. Otherwise it comes here five to ten minutes "
              "later.")


NAMELESS = "JobOS does not know your name yet, so nobody can be told that it was said."
"""What stands beside the switch of the names where there is none to listen for (`nameless`)."""


class Heard(NamedTuple):
    """The last call of a computer by its report, and whether the others were heard in it."""

    call: Call
    others: bool


class Mention:
    """A name that somebody said, and the message that each person has about it. Its words are the
    listener's, and none of them is kept here. So what goes there is shown here no more."""

    def __init__(self, call: Call, name: str, turn: dict, until: float):
        self.call, self.name = call, name
        self.start, self.end = turn["start"], turn["end"]
        self.until = until                      # when it is too late to tell somebody
        self.lock = threading.Lock()            # held while its messages change
        self.shown: int | None = None           # a number for the words that were shown last
        self.messages: dict[int, int] = {}      # the number of each, by the person


class Calls(live.Follower, Feature):
    """Tells that a meeting began and that it is over, and that somebody said the person's name."""

    name = "live"
    tells = (MEETINGS, NAME)

    def __init__(self, listener: live.Listener):
        """`listener` hears the calls at the server's own computer, and tells this part of them."""
        self._listener = listener
        self._mentions: dict[str, Mention] = {}         # the last one of each job
        self._late: dict[str, tuple[str, int]] = {}     # names that came too late in its last call
        self._quiet: dict[tuple[str, int, int, str], float] = {}
        listener.follower = self

    # What the listener asks and tells

    def wants(self, job: str) -> list[str] | None:
        store, chat = self.bots.store, self.bots.features.get("meeting")
        if store.people.bot(job) is None or not (store.outbox.is_on(job, NAME)
                                                 or chat is not None and chat.is_open(job)):
            return None
        return names(store, job)

    def model(self, job: str) -> str:
        """What the page says of the speech model for the calls of this job, where somebody wants
        their words and the model is not here yet. Empty otherwise."""
        return self._listener.model(job) if self.wants(job) is not None else ""

    def beside(self, job: str) -> tuple[str, tuple[Button, ...]]:
        return (f"{NAMELESS} Set it under Settings of the job."
                if nameless(self.bots.store, job) else ""), ()

    def began(self, call: Call) -> None:
        desk = self.desk(call.job)
        if desk is None:
            return
        if (chat := self.bots.features.get("meeting")) is not None:
            chat.look_up(call.job)
        store = self.bots.store
        by, now = clock.of(store, call.job), store.clock()
        if now - call.since > NEWS:
            return
        desk.tell(MEETINGS, _key(call), Screen(
            (Bold(f"A meeting began at {times.written(by, call.since, now)}"
                  f"{where(store, call.job, call.client)}."),),
            ((Button("Meeting chat", f"open:{call.since}", of="meeting"), WORDS), (MENU,))),
            until=now + BEGAN_LASTS)

    def ended(self, call: Call) -> None:
        desk = self.desk(call.job)
        if desk is None or not self._was_told(call):
            return
        store = self.bots.store
        by, now = clock.of(store, call.job), store.clock()
        # Whoever has not got the beginning yet is told the whole of it by this message.
        desk.withdraw(MEETINGS, _key(call))
        desk.tell(MEETINGS, f"{_key(call)}:over", Screen(
            (Bold(f"The meeting{where(store, call.job, call.client)} is over."),
             f"\nIt began at {times.written(by, call.since, now)} and took {_lasted(call)}."),
            ((WORDS,), (MENU,))), until=call.ended + OVER_LASTS)

    def said(self, call: Call, turn: dict) -> None:
        line, now = self.desk(call.job), self.bots.store.clock()
        if line is None or not self.bots.store.outbox.is_on(call.job, NAME):
            return
        name = self._called(call.job, turn["text"]) if turn["side"] == "them" else None
        if turn["side"] == "them" and now - turn["end"] >= NAME_LASTS:
            self.passed(call)
        last = self._mentions.get(call.job)
        if last is not None and last.call == call and turn["start"] < last.end + AFTER:
            # A computer that is behind hears the newest first. Whoever was told of that name is not
            # told of one before it.
            if name is not None and turn["start"] < last.start:
                self._too_late(call)
        elif name is None:
            return
        elif (left := _when(name, turn) + NAME_LASTS - now) <= 0:
            self._too_late(call)
            return
        else:
            last = self._mentions[call.job] = Mention(call, name, turn, time.monotonic() + left)
        line.later(lambda: self._show(line, last))

    def passed(self, call: Call) -> None:
        """Say once in a call that a name can be missed in it."""
        desk = self.desk(call.job)
        if desk is not None:
            desk.tell(NAME, f"{_key(call)}:slow", Screen(
                (Bold(TOO_SLOW), "\nSo you may not be told when somebody says your name."),
                ((WORDS,), (MENU,))), until=self.bots.store.clock() + BEGAN_LASTS)

    def _too_late(self, call: Call) -> None:
        self._late[call.job] = _key(call), self.late(call) + 1
        self.passed(call)

    def late(self, call: Call) -> int:
        """How many times the name was heard too late in a call to tell the person."""
        key, count = self._late.get(call.job, ("", 0))
        return count if key == _key(call) else 0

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
            if screen is None or hash(screen) == mention.shown:
                return
            mention.shown = hash(screen)
            for person in line.people():
                if self._is_quiet(person.number, mention):
                    continue
                shown = line.show(person, lambda: self._mentioned(mention),
                                  on=mention.messages.get(person.number), until=mention.until)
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
        return Screen(tuple(parts), (
            (Button("Suggest reply", f"reply:{mention.call.since}", of="meeting"),),
            (Button("Not meant", f"not:{mention.call.since}:{_mark(mention.name)}"),)))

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

    def _was_told(self, call: Call) -> bool:
        """Whether the beginning of a call was told, also by an earlier server."""
        return self.bots.store._one(
            "SELECT 1 FROM bot_messages WHERE job = ? AND kind = ? AND key = ?",
            (call.job, MEETINGS, _key(call))) is not None


class Transcript(Feature):
    """The last words of the call that goes on at the server's own computer, and of the last meeting
    where none does."""

    name = "words"
    label = "Transcript"

    def __init__(self, listener: live.Listener):
        self._listener = listener

    def pressed(self, press: Press) -> Screen:
        return self.screen(press.job)

    def screen(self, job: str) -> Screen:
        store = self.bots.store
        call = self._listener.last(job)
        meeting = next(reversed(store.meetings(job, int(store.clock()) - LATELY, open=True)), None)
        if call is not None and (not call.is_over or meeting is None
                                 or meeting["start"] < call.ended):
            head, words, more = self._of_the_call(call)
        elif meeting is not None:
            head, words, more = self._of_the_meeting(meeting)
        else:
            head, words, more = "Transcript", [], ["No meeting was recorded in the last 30 days."]
        going = going_on(self._listener, store, job)
        if going is not None and going != call:
            more.append(ELSEWHERE)
        parts = [Bold(head), "".join(f"\n{line}" for line in lines_of(words))]
        parts += [f"\n\n{sentence}" for sentence in more]
        return Screen(tuple(filter(None, parts)), ((Button("Look again"), MENU),))

    def _of_the_call(self, call: Call) -> tuple[str, list[dict], list[str]]:
        """Its headline, its words, and what is to be said about them."""
        listener, store = self._listener, self.bots.store
        by, now = clock.of(store, call.job), store.clock()
        on, turns = where(store, call.job, call.client), listener.words(call.job)
        late = self.bots.features[Calls.name].late(call)
        names_ = f"your name {'once' if late == 1 else f'{late} times'} too late to tell you"
        if call.is_over:
            return (f"The call from {by.written(call.since, '%H:%M')} to "
                    f"{times.written(by, meetings.until(call.since, call.ended), now)}{on}", turns,
                    ([] if turns else ["No words were heard in it."])
                    + ([f"The server's computer was too slow for it, and heard {names_}."]
                       if late else []))
        more, upto, is_behind = [], listener.upto(call.job), listener.is_behind(call.job)
        if listener.follower.wants(call.job) is None:
            more.append(NOT_WANTED)
        elif why := listener.lacks(call.job):
            more.append(why)
        elif turns and upto:
            more.append(f"Up to {by.written(upto, '%H:%M:%S')}.")
        elif not turns and not is_behind:
            more.append("Nobody has said anything yet.")
        missed = listener.missed(call.job)
        did = ([f"passed over {times.length(missed)} of talk"] if missed else []) + (
            [f"heard {names_}"] if late else [])
        if did or is_behind:
            more.append(f"{TOO_SLOW}{' It ' + ' and '.join(did) + '.' if did else ''} The "
                        "recordings of it are heard whole later.")
        return f"The call since {times.written(by, call.since, now)}{on}", turns, more

    def _of_the_meeting(self, recorded: dict) -> tuple[str, list[dict], list[str]]:
        """The same of a meeting of the records, as far as its words are there."""
        store = self.bots.store
        by, now = clock.of(store, recorded["job"]), store.clock()
        meeting = meetings.given(store, recorded, open=True)
        found = transcribe.published(store, store.path.parent, recorded, open=True)
        on, upto = where(store, recorded["job"], recorded["client"]), meeting["said_until"]
        head = (f"The meeting since {times.written(by, meeting['began'], now)}{on}"
                if meeting["so_far"] else
                f"The meeting from {by.written(meeting['began'], '%H:%M')} to "
                f"{times.written(by, meeting['until'], now)}{on}")
        turns = found["turns"] if found else []
        if meeting["transcript"] == "ready" and not meeting["so_far"]:
            return head, turns, [] if turns else ["No words were heard in it."]
        if not turns:
            return head, turns, [meeting["reason"] or "It waits to be made into words."]
        rest = "" if meeting["so_far"] else " The rest of its sound waits to be made into words."
        return head, turns, [f"Up to {by.written(meetings.nearest(upto), '%H:%M')}.{rest}"]


WORDS = Button("Transcript", of=Transcript.name)


def names(store, job: str) -> list[str]:
    """What the person of a job is called, by its settings: the name, and then the others."""
    given = store.job_settings.all(job)
    return [name for name in (given["person"], *given["others"]) if name]


def nameless(store, job: str) -> bool:
    """Whether the bot of a job is to tell that somebody said the name of its person, and has none
    to listen for."""
    return store.outbox.is_on(job, NAME) and not names(store, job)


def _said_as(given: list[str]) -> list[str]:
    """How somebody with these names is called in a talk. That is also the first word of a whole
    name, without a title such as "Dr."."""
    found = dict.fromkeys(given)
    for name in given:
        words = [word for word in name.split() if len(word) > 1 and not word.endswith(".")]
        found.update(dict.fromkeys(words[:1]))
    return sorted(found, key=len, reverse=True)


def _when(name: str, turn: dict) -> float:
    """About when a name was said that stands in a turn. The recognizer gives no times of the words,
    and a turn of a computer that is behind can be half a minute long."""
    words = turn["text"].split()
    upto = next((count for count in range(1, len(words) + 1)
                 if addressing.stands(name, " ".join(words[:count]))), len(words))
    return turn["start"] + (turn["end"] - turn["start"]) * upto / max(1, len(words))


def _mark(name: str) -> str:
    """A name in the data of a button, which has no room for a long one."""
    return f"{zlib.crc32(name.casefold().encode()):x}"


def line_of(turn: dict) -> str:
    """A turn of a call as a line of a message."""
    return f"{WHO[turn['side']]}: {turn['text']}"


def lines_of(turns: list[dict]) -> list[str]:
    """The newest turns as lines, as many as one message shows."""
    lines, room = [], ROOM
    for turn in reversed(turns[-LINES:]):
        line = line_of(turn)
        room -= size(line) + 1
        if room < 0 and lines:
            break
        lines.append(line)
    return lines[::-1]


def where(store, job: str, client: str) -> str:
    """The computer of a call or a meeting, where the job has several: " on laptop"."""
    there = {one.id: one.name for one in _paired(store, job)}
    return f" on {there[client]}" if client in there and len(there) > 1 else ""


def _key(call: Call) -> str:
    return f"{call.client}:{call.since}"


def _lasted(call: Call) -> str:
    """How long a call was that is over: as many minutes as the list of meetings has for it."""
    seconds = call.ended - call.since
    return times.length(seconds if seconds < 60 else 60 * meetings.minutes(call.since, call.ended))


def last_call(store, job: str, client: str) -> Call | None:
    """The last call of a computer by its report, None where nobody knows of one."""
    heard = next((_reported(one, store.clock()) for one in _paired(store, job)
                  if one.id == client), None)
    return heard.call if heard else None


def going_on(listener: live.Listener, store, job: str) -> Call | None:
    """The call that goes on: the one at the server's own computer, and otherwise the one of any
    other computer that began last."""
    if (call := listener.now(job)) is not None:
        return call
    own, now = listener.own(job), store.clock()
    said = [_reported(client, now) for client in _paired(store, job) if client.id != own]
    return max((heard.call for heard in said if heard and not heard.call.is_over),
               key=lambda call: call.since, default=None)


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
