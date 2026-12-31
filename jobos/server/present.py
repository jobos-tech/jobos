"""The last minutes: what was recorded up to now, sent and read because somebody asks about it.

A recording is closed when its period of five minutes ends, is sent then, and its words are read
after that. So what is on a screen now would reach an agent after five to ten minutes. A tool of an
agent that is asked about the last minutes, or for the screen as it is now, sends this request first
and reads the records after it, as it always does:

    POST /v1/owner/jobs/<job>/now
    {"wait": 30, "for": "words", "clients": null, "from": 1773483150}

    {"now": 1773483450.7, "computers": [
        {"client": "c_5f3a...", "up_to": 1773483449, "why": null},
        {"client": "c_91d0...", "up_to": 1773483299, "why": "elsewhere"}]}

The server has the recorder close the film that is being recorded (`supervisor.ask_for_the_film`).
Then it waits until what was recorded up to the request has arrived (`picture`), or until the first
go at its words has been made as well (`words`), for `wait` seconds at the most. It can do that on
its own computer alone, where the recorder of the same account and the same home records for the job
(`Present._own`). No other computer is asked for anything.

`from` is the moment from which on the words are asked for. The words of a film that has nothing of
the time since then are not waited for, are not read before others for this request, and do not put
`up_to` back. It is `BACK` seconds ago where the request does not say it, as the tools from before
do not, and where it says an earlier one.

`computers` has the pairings of the job that are in force, or those of them that `clients` names.
Where the server's own is none of these, nothing is asked for. `up_to` is the moment up to which the
pictures of one are there, or its words, and null where none are. Nothing before it is missing.

The first go at a film reads its newest picture before the others, and an answer about the words has
all that is read. So of words a computer has `in_part_to` as well where something after `up_to` is
read already: the moment up to which that goes. Between the two some pictures are not read yet.

`why` is null where `up_to` is all that was recorded up to the request, and otherwise a word for what
stands against it:

    elsewhere    the computer is another one than the server's, so nothing was asked of it
    late         it was not there when the wait was over, and is on its way
    unread       for `words`: the server does not read them. It says why in every answer about them.
                 A low battery is no such reason, because what is asked for is read all the same
    paused, locked, stopped, ...
                 nothing is recorded there now, and nothing was waited for. The word is that of
                 `timeline.state`, or `stopped` where no recorder runs

A recorder is asked once in `EVERY` seconds at the most, whoever asks. A second question within that
time waits for what the first one has asked for. A film is closed once it has twenty seconds and not
close to the end of its period, which closes it anyway (`Ring.close_on_request`). So the wait can be
over before the film has come, and always ends.

The request gives nothing out of a recording and changes none. The page has the server ask the
recorder as soon as a person has sent a question to the agent (`Present.ask`), because the agent
needs some seconds until it asks for the recordings.
"""

from __future__ import annotations

import contextlib
import re
import threading
import time
from typing import Callable, Collection

from jobos import files, paths
from jobos.client import describe, leave_out, pairing
from jobos.server import battery, job_settings, text_engines, timeline
from jobos.server.refused import Refused
from jobos.server.store import Client

PICTURE, WORDS = "picture", "words"
"""What a question waits for."""

ELSEWHERE, LATE, UNREAD, STOPPED = "elsewhere", "late", "unread", "stopped"

RECORDING = "recording"
"""The word of `timeline.state` for a computer that records."""

LONGEST = 30.0
"""For how many seconds a request waits at the most, whatever it asks for."""

EVERY = 60.0
"""Seconds from one request to the recorder to the next. Each begins a new file of each track."""

LOOK = 0.25
"""Seconds between two looks at the records while a request waits."""

BACK = 15 * 60
"""How many seconds back the words are waited for at the most. No tool asks this for a longer
time."""

WINDOWS_LATER = ("GNOME tells JobOS which window is in front from your next login on. Until then a "
                 "time without a name has a line of its screen here.")
"""What a day says once where `windows_later` holds."""

_ADDRESS = re.compile("/v1/owner/jobs/([^/]+)/now")


def own(store, dirs: paths.Dirs, job: str) -> str | None:
    """The pairing under which this computer records for the job, None where it does not. A pairing
    with another server has a token that this one does not know."""
    paired = None
    with contextlib.suppress(OSError):
        paired = pairing.load(dirs)
    client = paired and store.client_by_token(paired.token)
    return client.id if client and client.job == job else None


def windows_later(store, dirs: paths.Dirs, job: str, unnamed: list[dict]) -> str | None:
    """`WINDOWS_LATER` where one of the times without a name (`work.Work.day`) was recorded on this
    computer without its windows, and GNOME tells them from the next login on: JobOS's extension is
    installed and waits for it. None otherwise, and of another computer nothing is known. GNOME is
    asked last, because that starts programs."""
    from jobos.client.recorder import gnome_extension

    mine = own(store, dirs, job)
    if leave_out.SYSTEM == "linux" and any(
            one["head"] and one["meeting"] is None and mine in one["clients"]
            and not store.front.between([mine], one["from"], one["to"]) for one in unnamed):
        with contextlib.suppress(OSError):      # GNOME's settings cannot be read
            if gnome_extension.state() == "waits":
                return WINDOWS_LATER
    return None


class Present:
    """The questions about the last minutes to one server. `store` is its records, `settings` are
    its settings, and `dirs` JobOS's directories, those of its own account. `reader` is the pass
    that reads the words (`text_pass.Pass`). A request that waits ends with `stopping`, the event
    that ends the server. `clock` counts the seconds of the waits, and the moments are those of the
    store's clock."""

    def __init__(self, store, settings: dict, dirs: paths.Dirs, reader, stopping: threading.Event,
                 clock: Callable[[], float] = time.monotonic):
        self._store, self._settings, self._dirs = store, settings, dirs
        self._reader, self._stopping, self._clock = reader, stopping, clock
        self._guard = threading.Lock()      # around the last request to the recorder:
        # for which pairing it was, when it was by `clock`, and the moment.
        self._asked: tuple[str, float, float] | None = None

    def ask(self, job: str) -> None:
        """Have what is recorded for the job closed and sent now. Nothing is waited for, and nothing
        is said where it cannot be had: the question of a person goes to the agent all the same."""
        own = self._own(job)
        if own is not None and self._against(own, PICTURE) is None:
            self._request(own)

    def told(self, job: str, what: str, wait: float, clients: Collection[str] | None = None,
             since: float | None = None) -> dict:
        """The answer to a request of a tool. `what` is `PICTURE` or `WORDS`, and `wait` is for how
        many seconds it waits at the most. `clients` are the pairings that it asks about, None for
        all, and `since` is the moment from which on it asks for words, None for `BACK`."""
        own, said, since = self._own(job), {}, self._from(since)
        for client in self._store.clients():
            if (client.job == job and client.revoked_at is None and client.left_at is None
                    and (clients is None or client.id in clients)):
                said[client.id] = {} if client.id == own else {
                    **self._there(client.id, self._lately(client.id), what, since),
                    "why": ELSEWHERE}
        if own in said:     # last, because the server can end while this waits
            said[own] = self._waited(own, what, wait, since)
        return {"now": self._store.clock(),
                "computers": [{"client": client, **one} for client, one in said.items()]}

    def here(self, client: str) -> tuple[int | None, int | None, bool]:
        """Up to which moment the pictures of a pairing are there and up to which their words, None
        where none are, and whether the words are read at all. It is for a person who looks: no
        recorder is asked for anything, and nothing is waited for."""
        films, since = self._lately(client), self._from(None)
        return (self._up_to(films, PICTURE, since), self._up_to(films, WORDS, since),
                not self._is_unread(client))

    # This computer

    def has_ended(self, client: Client) -> bool:
        """Whether no recorder runs for this pairing although its computer is on. That is known of
        the server's own computer alone, and False says that it is not so or not known."""
        from jobos.client.recorder import supervisor

        if self._own(client.job) != client.id:
            return False
        try:
            return supervisor.claimed(pairing.recorder_dir(self._dirs)) is False
        except OSError:
            return False

    def windows_later(self, job: str, unnamed: list[dict]) -> str | None:
        """`windows_later` for the records of this server."""
        return windows_later(self._store, self._dirs, job, unnamed)

    def _own(self, job: str) -> str | None:
        return own(self._store, self._dirs, job)

    def _against(self, own: str, what: str) -> str | None:
        """What stands against an answer about this moment, None where nothing does."""
        if what == WORDS and self._is_unread(own):
            return UNREAD
        doing = self._doing()
        return None if doing == RECORDING else doing

    def _is_unread(self, own: str) -> bool:
        state = self._store.screen_text.state()
        return bool(text_engines.choose(self._settings)[1]
                    or state and state["sentence"] not in (None, battery.WAITS)
                    or own in text_engines.skipped(self._settings, self._store.clients()))

    def _doing(self) -> str:
        """What the recorder of this computer does, in the words of `timeline.state`. That is read
        in its own status and not in the last report, which can be a minute old. Where the files
        cannot be read at this moment, it is taken to record: whoever waits then waits on."""
        from jobos.client.recorder import supervisor

        try:
            where = pairing.recorder_dir(self._dirs)
            status = files.read_json(where / "status.json")
            if not describe.runs(status, self._store.clock(), supervisor.claimed(where)):
                return STOPPED
            paused = pairing.is_paused(self._dirs)
        except OSError:
            return RECORDING
        return timeline.state({"paused": paused, "recorder": status}, 0) or STOPPED

    def _request(self, own: str) -> float:
        """Have the recorder close its film, unless it was asked to within `EVERY`. Returns the
        moment of the request that holds now: what was recorded up to it is on its way."""
        from jobos.client import leave_out
        from jobos.client.recorder import supervisor

        with self._guard:
            if (self._asked is None or self._asked[0] != own
                    or not 0 <= self._clock() - self._asked[1] < EVERY):
                self._asked = own, self._clock(), self._store.clock()
                with contextlib.suppress(OSError):      # settings that cannot be read
                    supervisor.ask_for_the_film(leave_out.kept_in(self._dirs), self._asked[2],
                                                supervisor.QUESTION)
            return self._asked[2]

    def _waited(self, own: str, what: str, wait: float, since: float) -> dict:
        """Have what was recorded up to now closed, and wait until it is there. Returns what is said
        of this computer. As soon as nothing is recorded any more, nothing is waited for."""
        until, why, who = self._clock() + wait, self._against(own, what), object()
        asked = None if why else self._request(own)
        try:
            while True:
                films = self._lately(own)
                if why:
                    return {**self._there(own, films, what, since), "why": why}
                unread = self._unread(films, asked, since) if what == WORDS else []
                if films and films[0]["end"] >= int(asked) and not unread:
                    return {**self._there(own, films, what, since), "why": None}
                left = until - self._clock()
                if left <= 0:
                    return {**self._there(own, films, what, since), "why": LATE}
                self._reader.wait_for(who, [(own, one["name"]) for one in unread])
                if self._stopping.wait(min(left, LOOK)):
                    # The records can be closed from here on.
                    return {"up_to": self._up_to(films, what, since), "why": LATE}
                why = self._against(own, what)
        finally:
            self._reader.wait_for(who, ())

    # What is there

    def _lately(self, client: str) -> list[dict]:
        return self._store.screen_text.lately(client)

    def _from(self, since: float | None) -> float:
        return max(since or 0, self._store.clock() - BACK)

    @staticmethod
    def _unread(films: list[dict], moment: float, since: float) -> list[dict]:
        """Those of the films with anything between `since` and this moment that wait for the first
        go at their words."""
        return [one for one in films
                if one["waits"] and one["end"] > since and one["start"] <= moment]

    def _up_to(self, films: list[dict], what: str, since: float) -> int | None:
        """The moment up to which the pictures of a computer are there, or the words of them. Of
        these nothing counts that lies behind a film which waits to be read, where that has anything
        of the time after `since`."""
        now = self._store.clock()
        if what == WORDS:
            unread = self._unread(films, now, since)
            films = [one for one in films if not one["waits"]
                     and (not unread or one["start"] < unread[-1]["start"])]
        return int(min(now, films[0]["end"])) if films else None

    def _there(self, client: str, films: list[dict], what: str, since: float) -> dict:
        """`up_to` for these films of a computer, and `in_part_to` where words of a later time are
        read: the end of the newest film whose newest picture is read. A question about pictures has
        no such moment."""
        found, now = {"up_to": self._up_to(films, what, since)}, self._store.clock()
        unread = self._unread(films, now, since) if what == WORDS else []
        for one in films[:films.index(unread[-1]) + 1] if unread else ():
            if self._newest_is_read(client, one["name"]):
                return {**found, "in_part_to": int(min(now, one["end"]))}
        return found

    def _newest_is_read(self, client: str, name: str) -> bool:
        kept = self._store.screen_text.recording(client, name)
        return bool(kept and kept["pictures"]) and kept["pictures"][-1]["state"] == "read"


def owner(handler, method: str, path: str, query: str) -> tuple[int, dict] | None:
    """Answer the request, and None for any other. The listener has let it through its gate for the
    owner's addresses before, which no page key passes with it. A longer wait than `LONGEST` is
    taken for that."""
    match, asked = _ADDRESS.fullmatch(path), handler.service.present
    if not match or method != "POST" or asked is None:
        return None
    job, body = handler.service.store.job(match[1])["slug"], handler._json()
    what, wait, clients = body.get("for"), body.get("wait", 0), body.get("clients")
    since = body.get("from")
    numbers = (wait,) if since is None else (wait, since)
    if (what not in (PICTURE, WORDS) or not isinstance(clients, list | None)
            or any(type(one) not in (int, float) or not one >= 0 for one in numbers)):
        raise Refused(400, "bad_request", f"`for` is `{PICTURE}` or `{WORDS}`, `wait` a number of "
                                          "seconds from 0 on, `clients` a list, and `from` a "
                                          "moment in seconds since 1970")
    if what == PICTURE:
        job_settings.give_a_picture(handler.service.store, job)     # no agent is given one then
    return 200, asked.told(job, what, min(wait, LONGEST), clients, since)
