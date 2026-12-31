"""The words of the recorded sound, as the server's records keep them: file by file.

What was heard in one sound file is one row of the table `heard`. The row belongs to the delivery
that was heard, which `segments` names by its SHA-256. So it goes in the transaction that takes the
file's own row out of the records, and in the one that notes a delivery of other bytes under the
same name. And no row is written for a delivery that `segments` does not name any more, whatever is
still at work on it.

A row holds nothing of the files beside its own: a file that goes or is replaced changes no other
file's words, and no other file is heard again for it.

The transcript of a meeting is put together from the rows of its files when it is asked for
(`Heard.transcript`). So nothing is kept that could be older than the words, and what a file that
is missing leaves open is said. A word lies where its own file began, and behind that where it is
in the sound of the file. So no other file moves it, whatever sound the others have and whichever
of them goes or arrives late. Where two files meet, the recognizer had begun anew. What it wrote on
both sides of that border is mended here, in the text (`_mend`).

Which words a transcript has is said by its wording (`Heard.wording`), a text that stands for the
words of the files up to the last one that was heard. While a meeting goes on, words are added
behind those that somebody was given. The files that a wording stands for are found again by the
text alone (`Heard.up_to`), for as long as nothing in them is another.

Where a transcript stands follows from the files as well (`stands`). It is written with the meeting
in every transaction that changes a file of the meeting or what is kept of one (`Heard.restate`),
and where its stretch changed, once the transcript of the old one is removed.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
from typing import Collection, Iterable

from jobos import ring

TRIES = 2
"""How often it is tried to hear a file before that has failed for good."""

BORDER_SECONDS = 2.0
"""A piece that ends this close before the sound of its file does, and one of the same side that
begins this close behind the beginning of the next file, are given as one turn: a sentence does not
end because a file does."""

GAP_SECONDS = 3.0
"""How much less sound a file can have than the time to the beginning of the next one, where the
sound of the two still follows each other. Recorders write a file that is a second or two shorter
or longer than its period. After a longer gap nothing goes on over the border."""

SHARED_WORDS = 5
"""How many words a second of sound that two files both hold can have, at the most."""

_HOLD = "heard_waits"
"""The key of `meta` under which it stands why no file is heard for now (`Heard.hold`)."""

RECENT = 3600
"""For how many seconds after its end a meeting is one whose files go before those of others."""

BEING_MADE = "being made into words"
"""Why there are no words of a file that waits, where something will hear it."""

TABLES = """
CREATE TABLE IF NOT EXISTS heard (
    client   TEXT NOT NULL,
    name     TEXT NOT NULL,         -- of the sound file, as in `segments`
    job      TEXT NOT NULL,
    start    INTEGER NOT NULL,
    sha256   TEXT NOT NULL,         -- the delivery that was heard
    turns    TEXT,                  -- as JSON, NULL for a file that could not be heard
    seconds  REAL,                  -- of sound that the file gave when it was decoded
    digest   TEXT,                  -- of its turns, NULL where nobody said a word
    engine   TEXT,
    model    TEXT,
    language TEXT,
    made_at  REAL NOT NULL,
    tries    INTEGER NOT NULL,      -- how often it could not be heard
    reason   TEXT,                  -- why not, the last time
    gave_way INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (client, name),
    FOREIGN KEY (client, name) REFERENCES segments (client, name) ON DELETE CASCADE
);
"""


_FILES = """
SELECT s.client, s.name, s.start, s.sha256, s.ended, h.name IS NOT NULL AS known,
       h.turns IS NOT NULL AS heard, h.seconds, h.engine, h.model, h.language, h.made_at,
       h.tries, h.reason, h.digest{turns}
FROM segments s
LEFT JOIN heard h ON h.client = s.client AND h.name = s.name
WHERE s.job = ? AND s.client = ? AND s.track = ? AND s.start >= ? AND s.start < ?
ORDER BY s.start
"""


def install(connection: sqlite3.Connection) -> None:
    """Create the table in the file that `connection` has open. Safe to run again."""
    for statement in filter(None, map(str.strip, TABLES.split(";"))):
        connection.execute(statement)


def digest(turns: list[dict]) -> str | None:
    """The SHA-256 over the words of one file, in one written form: for each turn its side, its
    start and its end in hundredths of a second from the file's beginning, and its text. None
    where nothing was said."""
    if not turns:
        return None
    said = [[turn["side"], round(turn["start"] * 100), round(turn["end"] * 100), turn["text"]]
            for turn in turns]
    return hashlib.sha256(json.dumps(said, separators=(",", ":")).encode()).hexdigest()


def _waits(file: sqlite3.Row) -> bool:
    return not file["heard"] and (file["tries"] or 0) < TRIES


def _is(file: dict | sqlite3.Row, other: dict | None) -> bool:
    """Whether the two are one delivery of one file."""
    return other is not None and all(file[key] == other[key] for key in ("client", "name",
                                                                         "sha256"))


def stands(files: list[sqlite3.Row], at_work: dict | None = None) -> tuple[str, str | None]:
    """Where the transcript of a meeting stands, by its files, and the reason where it has failed.

    It is `waiting` for as long as a file waits to be heard, and `running` while `at_work` is one
    of these. It is `ready` where every file was heard or has failed for good, and `failed` where
    none could be heard."""
    waiting = [file for file in files if _waits(file)]
    if waiting or not files:
        return "running" if any(_is(file, at_work) for file in waiting) else "waiting", None
    if any(file["heard"] for file in files):
        return "ready", None
    return "failed", files[0]["reason"]


def _end(file: sqlite3.Row) -> float:
    """When the recording in a file ended: by the sound that it gave, or else when its computer
    says, or with its period."""
    if file["heard"]:
        return file["start"] + file["seconds"]
    return ring.period_end(file["start"]) if file["ended"] is None else file["ended"]


def ends(files: list[sqlite3.Row]) -> float:
    """When the sound of these files ends: that of the one which goes furthest."""
    return max(map(_end, files))


def said_in(file: sqlite3.Row) -> list[dict]:
    """The turns of one file, each at the moment that the file has for it. None where it has no
    words."""
    return [{**turn, "start": round(file["start"] + turn["start"], 2),
             "end": round(file["start"] + turn["end"], 2)}
            for turn in json.loads(file["turns"] or "[]")]


def silence(files: list[sqlite3.Row]) -> float:
    """For how many seconds nobody had said a word when the sound of these files ended, which come
    in the order of time. Only sound that was heard is silent. So the silence begins behind the
    last word, behind a stretch that is missing between two files, and behind one that waits to be
    heard or has failed, whichever is the latest."""
    begins = reached = -math.inf
    for file in files:
        if file["start"] - reached > GAP_SECONDS:
            begins = file["start"]
        reached = max(reached, _end(file))
        begins = max([begins, *(turn["end"] for turn in said_in(file))] if file["heard"]
                     else [begins, _end(file)])
    return reached - begins


def _said_until(files: list[sqlite3.Row]) -> int | None:
    """Up to when the words of a meeting go, in whole seconds: the end of the last of its files that
    was heard or has failed for good. None where there is no such file."""
    return next((int(_end(file)) for file in reversed(files) if not _waits(file)), None)


def _so_far(files: list[sqlite3.Row]) -> list[sqlite3.Row]:
    """The files of a meeting up to the last one that was heard or has failed for good."""
    return files[:max((count for count, file in enumerate(files, 1) if not _waits(file)),
                      default=0)]


def _missing(files: list[sqlite3.Row], lacks: str | None) -> list[dict]:
    """The stretches before `_said_until` that have no words, each with its `start`, its `end`,
    whether it `waits` to be heard, and the `reason`."""
    holes = []
    for place, file in enumerate(_so_far(files)):
        if not file["heard"]:
            following = [int(_end(file)), *(one["start"] for one in files[place + 1:place + 2])]
            waits = _waits(file)
            holes.append({"start": file["start"], "end": min(following), "waits": waits,
                          "reason": (lacks or BEING_MADE) if waits else file["reason"]})
    return holes


def _wording(files: list[sqlite3.Row], meeting: dict | sqlite3.Row) -> str:
    """The text that stands for what these files of a meeting have: the SHA-256 over the start of
    each in which somebody spoke, with the digest of the words, and over the start of each that has
    no words, with whether it waits to be heard or has failed. Whoever reads the words is told of
    such a stretch as well.

    A file in which nobody spoke changes nothing. Where there is no other, the text is made of the
    meeting's start, because no two meetings of a computer may have one wording."""
    said = [[file["start"], file["digest"] if file["heard"] else
             "waits" if _waits(file) else "failed"]
            for file in files if file["digest"] or not file["heard"]]
    return hashlib.sha256(json.dumps(said or [[meeting["start"], None]],
                                     separators=(",", ":")).encode()).hexdigest()


def _named(files: list[sqlite3.Row], meeting: dict | sqlite3.Row,
           wording: str) -> list[sqlite3.Row] | None:
    """The most of a meeting's `files`, from the first one on, for which `wording` stands. None
    where it stands for no such run of them."""
    for count in range(len(files), 0, -1):
        if not _waits(files[count - 1]) and _wording(files[:count], meeting) == wording:
            return files[:count]
    return None


def _plain(word: str) -> str:
    """A word as two files are compared by it: without marks, and in one case."""
    return re.sub(r"[\W_]+", "", word).casefold()


def _once(turns: list[dict], more: list[dict], begins: float, ended: float) -> None:
    """Take out of `more`, the turns of one side in a file, the words that the file before holds as
    well, whose turns of that side are `turns`. Both hold the sound from where the one `begins` to
    where the other `ended`. The words with which the turns of the one end and those of the other
    begin alike are given once, as far as that sound reaches."""
    most = round(SHARED_WORDS * (ended - begins))
    last = [word for turn in turns if turn["end"] > begins
            for word in map(_plain, turn["text"].split()) if word][-most:]
    first = [word for turn in more if turn["start"] < ended
             for word in map(_plain, turn["text"].split()) if word][:most]
    doubled = next((count for count in range(min(len(last), len(first), most), 0, -1)
                    if last[-count:] == first[:count]), 0)
    for turn in more:
        if doubled:
            words = turn["text"].split()
            while doubled and words:
                doubled -= bool(_plain(words.pop(0)))
            turn["text"] = " ".join(words)


def _mend(turns: list[dict], more: list[dict], begins: float, ended: float) -> list[dict]:
    """`turns` and behind them `more`, the turns of the next file, whose sound `begins` at the one
    moment. That of the file before it `ended` at the other. Where that is the later one, the two
    files both hold the sound in between.

    What a person says twice stays twice, and so do words that the recognizer wrote in two ways."""
    for side in {turn["side"] for turn in more}:
        before = [turn for turn in turns if turn["side"] == side]
        behind = [turn for turn in more if turn["side"] == side]
        if ended > begins:
            _once(before, behind, begins, ended)
            behind = [turn for turn in behind if turn["text"]]
        if (before and behind and begins - ended <= GAP_SECONDS
                and ended - before[-1]["end"] <= BORDER_SECONDS
                and behind[0]["start"] - begins <= BORDER_SECONDS):
            last, first = before[-1], behind.pop(0)
            last["end"] = max(last["end"], first["end"])
            last["text"] = f"{last['text']} {first['text']}"
        more = [turn for turn in more
                if turn["side"] != side or any(turn is one for one in behind)]
    return turns + more


_DUE = """
SELECT m.id AS meeting, m.anew_at, s.job, s.client, s.name, s.start, s.sha256, q.seconds,
       COALESCE(h.gave_way, 0) AS gave_way, {new} AS new
FROM meetings m
CROSS JOIN segments s ON s.job = m.job AND s.client = m.client AND s.track = ?
     AND s.start >= m.start AND s.start < m."end"
LEFT JOIN sound q ON q.client = s.client AND q.name = s.name AND q.sha256 = s.sha256
LEFT JOIN heard h ON h.client = s.client AND h.name = s.name
WHERE m.state IN ('waiting', 'running') AND h.turns IS NULL AND {which}
ORDER BY {order}
"""
"""The files that wait. SQLite keeps to the order of the tables in a CROSS JOIN. So it goes from the
few meetings that wait to their files, and not through every file that was ever recorded."""

_NEW = _DUE.format(
    new=1, which="(m.open OR m.over_at > ?) AND COALESCE(h.tries, 0) = 0",
    order="s.received_at, s.start")
"""Those of meetings that go on or have just ended, by their arrival."""

_OTHERS = """
EXISTS (SELECT 1 FROM segments o LEFT JOIN heard k ON k.client = o.client AND k.name = o.name
        WHERE o.job = m.job AND o.client = m.client AND o.track = s.track AND o.name <> s.name
        AND o.start >= m.start AND o.start < m."end" AND {which})
"""

_LAST = f"""
CASE WHEN {_OTHERS.format(which="k.turns IS NULL AND COALESCE(k.tries, 0) < ?")} THEN 0
     ELSE {_OTHERS.format(which="k.turns IS NOT NULL")} END
"""
"""Whether a file is the only one that waits of a meeting of which others were heard. In a year of
meetings that all wait SQLite finds a second one that does at once, and looks no further."""

_OLD = _DUE.format(
    new=0, which="(NOT (m.open OR COALESCE(m.over_at, 0) > ?) OR h.tries > 0) "
                 "AND COALESCE(h.tries, 0) < ?",
    order=f"COALESCE(h.tries, 0) = 0, {_LAST} DESC, m.start DESC, m.client, s.start LIMIT 1")
"""The first of all others: before them go those that failed once. Then come those with which the
words of a meeting are all there: such a one is a few minutes of sound, and the newer meeting before
which it goes can take hours."""


class Heard:
    """What the records of one server hold of the words in its sound files. `store` is the records,
    whose connection and lock everything here goes over.

    A `file` is a row of `segments`, or its `client`, `name` and `sha256`: one delivery of a file.

    `at_work` is the file that a child of this server hears now, as `begin` gave it, or None.
    """

    def __init__(self, store):
        self._store = store
        self.at_work: dict | None = None

    def row(self, client: str, name: str) -> dict | None:
        """What is kept of a file, None where nothing is."""
        row = self._store._one("SELECT * FROM heard WHERE client = ? AND name = ?",
                               (client, name))
        return dict(row) if row is not None else None

    def files(self, meeting: dict | sqlite3.Row) -> list[sqlite3.Row]:
        """The sound files of a meeting in the order of time, each with its words."""
        return self._files(meeting, words=True)

    def _files(self, meeting: dict | sqlite3.Row, words: bool = False) -> list[sqlite3.Row]:
        """The sound files that begin within a meeting, in the order of time, each with what is
        kept of the delivery that is there. The words themselves come along with `words` alone."""
        return self._store._all(
            _FILES.format(turns=", h.turns" if words else ""),
            (meeting["job"], meeting["client"], ring.AUDIO, meeting["start"], meeting["end"]))

    def transcript(self, meeting: dict, lacks: str | None = None,
                   wording: str | None = None) -> dict | None:
        """The transcript of a meeting, as far as its files were heard, or as far as `wording` goes
        (`up_to`). None where nothing is kept of any of them, as of a meeting whose transcript was
        made as a whole, and where the wording stands for none of its words.

        Beside what a kept transcript has (`transcribe.make`) it has `said_until`, the moment up to
        which the words go, and `missing`, the stretches before that moment that have none
        (`_missing`). `lacks` is what recognition lacks on this server, where it lacks something:
        a file that waits is then not being made into words.

        The turns are in the order of time. Each lies at the moment that its own file has for it.
        One that goes on over a border of two files begins where the first says and ends where the
        second does."""
        files = self.files(meeting)
        if not any(file["known"] for file in files):
            return None
        if wording is not None:
            files = _named(files, meeting, wording)
            if files is None:
                return None
        turns: list[dict] = []
        before = None
        for file in files:
            if file["heard"]:
                more = said_in(file)
                if before is not None and before["heard"]:
                    turns = _mend(turns, more, file["start"], _end(before))
                else:
                    turns += more
            before = file
        turns.sort(key=lambda turn: turn["start"])
        newest = max((file for file in files if file["heard"]), default=None,
                     key=lambda file: file["made_at"])
        return {"meeting": {key: meeting[key] for key in ("id", "job", "client", "start", "end")},
                **{key: newest and newest[key]
                   for key in ("engine", "model", "language", "made_at")},
                "input": meeting["sound"], "turns": turns, "said_until": _said_until(files),
                "missing": _missing(files, lacks)}

    def raw(self, meeting: dict) -> str | None:
        """The words of a meeting as the records hold them: the JSON of the turns of its files, one
        file behind the other. None where nothing is kept of any of them, as `transcript` has it.

        It is for a search, which reads the JSON only of what can have a word. A word that is
        nowhere in this text is in no turn of the transcript: where two files meet, words are left
        out, and those that are joined have a blank between them (`_mend`)."""
        files = self.files(meeting)
        if not any(file["known"] for file in files):
            return None
        return "".join(file["turns"] for file in files if file["heard"])

    def wording(self, meeting: dict | sqlite3.Row) -> str | None:
        """Which words the files of a meeting have, up to the last one that was heard or has failed
        for good (`_wording`). None where there is no such file, as of a meeting whose transcript
        was made as a whole."""
        files = _so_far(self._files(meeting))
        return _wording(files, meeting) if files else None

    def up_to(self, meeting: dict | sqlite3.Row, wording: str,
              without: Collection[str] = ()) -> list[sqlite3.Row] | None:
        """The files of a meeting whose words `wording` stands for, from the first one on, and
        behind them those in which nobody spoke. What is there behind these does not matter. None
        where the words are others by now: one of the files was deleted, replaced or heard anew
        since, or one came late. The files that `without` names are taken for deleted."""
        return _named([file for file in self.files(meeting) if file["name"] not in without],
                      meeting, wording)

    def spoken(self, meeting: dict, first: int, last: int) -> list[int]:
        """When the sound files of a meeting begin that begin in `[first, last)` or in which
        somebody spoke, in the order of time. Of a transcript that was made as a whole nobody knows
        which files have its words, so all of them are given then."""
        files = self._files(meeting)
        whole = meeting["state"] == "ready" and not any(file["known"] for file in files)
        return [file["start"] for file in files
                if whole or file["digest"] or first <= file["start"] < last]

    def whole_until(self, meeting: dict) -> int | None:
        """Up to when the words of a meeting are all there that were recorded: the beginning of the
        first file that waits to be heard, and the end of the last one where none does. A file can
        wait between two that were heard, so words can be there of what is behind this moment. None
        where nobody has said a word in what was heard so far."""
        files = self._files(meeting)
        if not any(file["digest"] for file in files):
            return None
        return next((file["start"] for file in files if _waits(file)), int(_end(files[-1])))

    def talk(self, meeting: dict) -> tuple[float | None, float | None]:
        """When the first word of a meeting was said and when the last one ended. Either is None
        where nobody said a word, and for as long as a file waits to be heard that can have an
        earlier word, or a later one."""
        files = self.files(meeting)

        def outermost(files: Iterable[sqlite3.Row]) -> list[dict]:
            for file in files:
                if _waits(file):
                    break
                if turns := said_in(file):
                    return turns
            return []

        first, last = outermost(files), outermost(reversed(files))
        return (min((turn["start"] for turn in first), default=None),
                max((turn["end"] for turn in last), default=None))

    def said_until(self, meeting: dict) -> int | None:
        """Up to when the words of a meeting go, None where there are none yet. Those of one whose
        transcript was made as a whole go to the end of its sound."""
        files = self._files(meeting)
        if meeting["state"] == "ready" and files and not any(file["known"] for file in files):
            return int(_end(files[-1]))
        return _said_until(files)

    def has_all(self, meeting: dict, until: float) -> bool:
        """Whether every word is there that was said in a meeting before the moment `until`: its
        files go that far, and none that begins before it waits to be heard."""
        files = self._files(meeting)
        up_to = _said_until(files)
        return up_to is not None and up_to >= until and not any(
            _waits(file) for file in files if file["start"] < until)

    def stretches(self, client: str, since: float) -> list[tuple[int, float]]:
        """The stretches of a client's sound whose words are here: when each file began that was
        heard, and when its sound ended, for those that go on after `since`."""
        return [(row["start"], row["start"] + row["seconds"]) for row in self._store._all(
            "SELECT s.start, h.seconds FROM segments s "
            "JOIN heard h ON h.client = s.client AND h.name = s.name "
            "WHERE s.client = ? AND s.track = ? AND s.start > ? AND h.turns IS NOT NULL "
            "AND s.start + h.seconds > ? ORDER BY s.start",
            (client, ring.AUDIO, since - 2 * ring.PERIOD, since))]

    def restate(self, db: sqlite3.Connection, client: str, first: int, last: int) -> None:
        """Work out by their files where the transcripts of the client's meetings stand that have a
        moment of `[first, last)`, in the transaction `db` that changed something of them."""
        for meeting in db.execute('SELECT * FROM meetings WHERE client = ? AND "end" > ? '
                                  "AND start < ?", (client, first, last)).fetchall():
            state, reason = stands(self._files(meeting), self.at_work)
            if (state, reason) != (meeting["state"], meeting["reason"]):
                db.execute("UPDATE meetings SET state = ?, reason = ?, changed_at = ? "
                           "WHERE job = ? AND id = ?",
                           (state, reason, self._store.clock(), meeting["job"], meeting["id"]))

    def work_out(self, client: str, first: int, last: int) -> None:
        """`restate` in a transaction of its own."""
        with self._store.transaction() as db:
            self.restate(db, client, first, last)

    # Why none is heard for now

    def hold(self, sentence: str | None) -> None:
        """Note what the files that wait to be heard wait for, beside their turn, or with None that
        it is nothing."""
        with self._store.transaction() as db:
            if sentence is None:
                db.execute("DELETE FROM meta WHERE key = ?", (_HOLD,))
            else:
                db.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                           (_HOLD, sentence))

    def has_words(self) -> bool:
        """Whether anything is kept of what an engine has heard."""
        return self._store._one(
            "SELECT 1 FROM heard WHERE turns IS NOT NULL LIMIT 1") is not None

    def held(self) -> str | None:
        """The sentence of `hold`, None where nothing waits for anything but its turn."""
        row = self._store._one("SELECT value FROM meta WHERE key = ?", (_HOLD,))
        return None if row is None else row["value"]

    # What a child is to hear

    def _new(self) -> list[dict]:
        """The files that wait of meetings that go on or have just ended, in the order in which they
        arrived. One that failed once is none of them."""
        return [dict(row) for row in self._store._all(
            _NEW, (ring.AUDIO, self._store.clock() - RECENT))]

    def due(self, old_first: bool = False) -> dict | None:
        """The next file to hear, None where none waits. It is `new` where its meeting goes on or
        has just ended, and those go first, by their arrival. With `old_first` one of the others
        does, where there is one: first those that failed once, then the last one that a meeting
        with words lacks, and then those of the newest meeting, in the order of time.

        With the file come the `meeting` in which it begins, when somebody last asked for that one
        `anew_at`, the `seconds` that were measured of the delivery that is there, None where they
        were not, and whether a child on it `gave_way` (`give_way`). A meeting whose transcript was
        made as a whole and is `ready` has no file that waits."""
        new = self._new()
        if new and not old_first:
            return new[0]
        old = self._store._one(_OLD, (ring.AUDIO, self._store.clock() - RECENT, TRIES, TRIES))
        return dict(old) if old is not None else new[0] if new else None

    def is_overtaken(self, file: dict) -> bool:
        """Whether a `new` file waits while `file`, which is being heard, is none."""
        new = self._new()
        return bool(new) and not any(_is(one, file) for one in new)

    def begin(self, file: dict) -> None:
        """Note that a child hears `file`, as `due` gave it, from now on."""
        self.at_work = file
        self.work_out(file["client"], file["start"], file["start"] + 1)

    def rest(self) -> None:
        """Note that no child hears a file any more. One that was not heard waits again."""
        file, self.at_work = self.at_work, None
        if file is not None:
            self.work_out(file["client"], file["start"], file["start"] + 1)

    def recover(self) -> None:
        """For a server that starts: work out where every transcript stands that waits or that an
        earlier server was making. That server can have ended before it had worked one out. What it
        waited for is looked at anew."""
        self.hold(None)
        with self._store.transaction() as db:
            for meeting in db.execute("SELECT client, start FROM meetings "
                                      "WHERE state IN ('waiting', 'running')").fetchall():
                self.restate(db, meeting["client"], meeting["start"], meeting["start"] + 1)

    def is_wanted(self, file: dict) -> bool:
        """Whether what a child makes of `file` is still to be kept: `segments` names this delivery
        of it, and nobody has asked since the child began for its meeting to be heard anew."""
        return self._store._one(
            "SELECT 1 FROM segments s WHERE client = ? AND name = ? AND sha256 = ? "
            "AND NOT EXISTS (SELECT 1 FROM meetings m WHERE m.client = s.client "
            'AND m.start <= s.start AND m."end" > s.start '
            "AND m.anew_at IS NOT NULL AND m.anew_at IS NOT ?)",
            (file["client"], file["name"], file["sha256"], file.get("anew_at"))) is not None

    def anew(self, job: str, identifier: str) -> None:
        """Have every file of a meeting heard again, because somebody asks for it. What a child
        makes that is at work on one of them by then is not kept."""
        meeting = self._store.meeting(job, identifier)
        with self._store.transaction() as db:
            db.execute("DELETE FROM heard WHERE client = ? AND start >= ? AND start < ?",
                       (meeting["client"], meeting["start"], meeting["end"]))
            db.execute("UPDATE meetings SET anew_at = ? WHERE job = ? AND id = ?",
                       (self._store.clock(), job, identifier))
            self.restate(db, meeting["client"], meeting["start"], meeting["end"])

    def whole(self) -> dict[tuple[str, str], float | None]:
        """The meetings that are over, of which no file waits and the words of one at least are
        there: their jobs and identifiers, each with when somebody last asked for it anew."""
        return {(row["job"], row["id"]): row["anew_at"] for row in self._store._all(
            "SELECT job, id, anew_at FROM meetings WHERE state = 'ready' AND open = 0")}

    # What became of it

    def write(self, file: dict, made: dict) -> bool:
        """Keep what was heard in a file: its `turns`, each with `start` and `end` in seconds from
        the file's beginning, `side` and `text`; the `seconds` of sound that it gave; and the
        `engine`, the `model` and the `language`. Returns whether it was kept. It is not where
        nobody wants it any more (`is_wanted`)."""
        with self._store.transaction() as db:
            return self._put(db, file, {
                "turns": json.dumps(made["turns"]), "digest": digest(made["turns"]),
                **{key: made[key] for key in ("seconds", "engine", "model", "language")},
                "tries": 0})

    def failed(self, file: dict, reason: str) -> int:
        """Note that a file could not be heard, with the `reason` in one sentence. Returns how often
        that was so by now, and 0 where nothing was noted, as `write` does."""
        with self._store.transaction() as db:
            before = self._noted(file)
            tries = before["tries"] + 1
            return self._put(db, file, {**before, "tries": tries, "reason": reason}) * tries

    def give_way(self, file: dict) -> None:
        """Note that the child on a file was ended for a `new` one. It is no failure. The next child
        on the file is left to its end."""
        with self._store.transaction() as db:
            self._put(db, file, {**self._noted(file), "gave_way": 1})

    def _noted(self, file: dict) -> dict:
        """What was noted of a file that has no words yet."""
        row = self.row(file["client"], file["name"]) or {"tries": 0, "reason": None, "gave_way": 0}
        return {key: row[key] for key in ("tries", "reason", "gave_way")}

    def _put(self, db: sqlite3.Connection, file: dict, values: dict) -> bool:
        """Write the row of a file anew, where it is still wanted."""
        if not self.is_wanted(file):
            return False
        named = db.execute("SELECT job, start FROM segments WHERE client = ? AND name = ?",
                           (file["client"], file["name"])).fetchone()
        row = {**{key: file[key] for key in ("client", "name", "sha256")}, **dict(named),
               "made_at": self._store.clock(), **values}
        db.execute(f"INSERT OR REPLACE INTO heard ({', '.join(row)}) "
                   f"VALUES ({', '.join('?' * len(row))})", list(row.values()))
        self.restate(db, row["client"], row["start"], row["start"] + 1)
        return True
