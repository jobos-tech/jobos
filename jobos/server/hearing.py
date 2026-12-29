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
is missing leaves open is said. Where two files meet, the recognizer had begun anew. What it wrote
on both sides of that border is mended here, in the text (`_mend`).

Where a transcript stands follows from the files as well (`stands`). It is written with the meeting
in every transaction that changes a file of the meeting or what is kept of one (`Heard.restate`),
and where its stretch changed, once the transcript of the old one is removed.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3

from jobos import ring

TRIES = 2
"""How often it is tried to hear a file before that has failed for good."""

BORDER_SECONDS = 2.0
"""A piece that ends this close before the border of two files, and one of the same side that begins
this close behind it, are given as one turn: a sentence does not end because a file does."""

SHARED_WORDS = 5
"""How many words a second of sound that two files both hold can have, at the most."""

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
       h.tries, h.reason{turns}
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


def stands(files: list[sqlite3.Row]) -> tuple[str, str | None]:
    """Where the transcript of a meeting stands, by its files, and the reason where it has failed.

    It is `waiting` for as long as a file waits to be heard, `ready` where every one was heard or
    has failed for good, and `failed` where none could be heard."""
    if not files or any(map(_waits, files)):
        return "waiting", None
    if any(file["heard"] for file in files):
        return "ready", None
    return "failed", files[0]["reason"]


def _end(file: sqlite3.Row) -> float:
    """When the recording in a file ended: by the sound that it gave, or else when its computer
    says, or with its period."""
    if file["heard"]:
        return file["start"] + file["seconds"]
    return ring.period_end(file["start"]) if file["ended"] is None else file["ended"]


def _said_until(files: list[sqlite3.Row]) -> int | None:
    """Up to when the words of a meeting go, in whole seconds: the end of the last of its files that
    was heard or has failed for good. None where there is no such file."""
    return next((int(_end(file)) for file in reversed(files) if not _waits(file)), None)


def _missing(files: list[sqlite3.Row], lacks: str | None) -> list[dict]:
    """The stretches before `_said_until` that have no words, each with its `start`, its `end`,
    whether it `waits` to be heard, and the `reason`."""
    last = max((place for place, file in enumerate(files) if not _waits(file)), default=-1)
    holes = []
    for place, file in enumerate(files[:last + 1]):
        if not file["heard"]:
            following = [int(_end(file)), *(one["start"] for one in files[place + 1:place + 2])]
            waits = _waits(file)
            holes.append({"start": file["start"], "end": min(following), "waits": waits,
                          "reason": (lacks or BEING_MADE) if waits else file["reason"]})
    return holes


def _plain(word: str) -> str:
    """A word as two files are compared by it: without marks, and in one case."""
    return re.sub(r"[\W_]+", "", word).casefold()


def _once(turns: list[dict], more: list[dict], border: float, shared: float) -> None:
    """Take out of `more`, the turns of one side in a file, the words that the file before holds as
    well, whose turns of that side are `turns`. Both hold `shared` seconds of sound. The words with
    which the one ends and the other begins alike are given once, as far as that sound reaches."""
    most = round(SHARED_WORDS * shared)
    ends = [word for turn in turns if turn["end"] > border - shared
            for word in map(_plain, turn["text"].split()) if word][-most:]
    begins = [word for turn in more if turn["start"] < border + shared
              for word in map(_plain, turn["text"].split()) if word][:most]
    doubled = next((count for count in range(min(len(ends), len(begins), most), 0, -1)
                    if ends[-count:] == begins[:count]), 0)
    for turn in more:
        if doubled:
            words = turn["text"].split()
            while doubled and words:
                doubled -= bool(_plain(words.pop(0)))
            turn["text"] = " ".join(words)


def _mend(turns: list[dict], more: list[dict], border: float, shared: float) -> list[dict]:
    """`turns` and behind them `more`, the turns of the next file, whose sound follows at the moment
    `border`. By their own times the two files both hold `shared` seconds of sound, where that is
    above 0.

    What a person says twice stays twice, and so do words that the recognizer wrote in two ways."""
    for side in {turn["side"] for turn in more}:
        before = [turn for turn in turns if turn["side"] == side]
        behind = [turn for turn in more if turn["side"] == side]
        if shared > 0:
            _once(before, behind, border, shared)
            behind = [turn for turn in behind if turn["text"]]
        if (before and behind and border - before[-1]["end"] <= BORDER_SECONDS
                and behind[0]["start"] - border <= BORDER_SECONDS):
            last, first = before[-1], behind.pop(0)
            last["end"], last["text"] = first["end"], f"{last['text']} {first['text']}"
        more = [turn for turn in more
                if turn["side"] != side or any(turn is one for one in behind)]
    return turns + more


class Heard:
    """What the records of one server hold of the words in its sound files. `store` is the records,
    whose connection and lock everything here goes over.

    A `file` is a row of `segments`, or its `client`, `name` and `sha256`: one delivery of a file.
    """

    def __init__(self, store):
        self._store = store

    def row(self, client: str, name: str) -> dict | None:
        """What is kept of a file, None where nothing is."""
        row = self._store._one("SELECT * FROM heard WHERE client = ? AND name = ?",
                               (client, name))
        return dict(row) if row is not None else None

    def _files(self, meeting: dict | sqlite3.Row, words: bool = False) -> list[sqlite3.Row]:
        """The sound files that begin within a meeting, in the order of time, each with what is
        kept of the delivery that is there. The words themselves come along with `words` alone."""
        return self._store._all(
            _FILES.format(turns=", h.turns" if words else ""),
            (meeting["job"], meeting["client"], ring.AUDIO, meeting["start"], meeting["end"]))

    def transcript(self, meeting: dict, lacks: str | None = None) -> dict | None:
        """The transcript of a meeting, as far as its files were heard. None where nothing is kept
        of any of them, as of a meeting whose transcript was made as a whole.

        Beside what a kept transcript has (`transcribe.make`) it has `said_until`, the moment up to
        which the words go, and `missing`, the stretches before that moment that have none
        (`_missing`). `lacks` is what recognition lacks on this server, where it lacks something:
        a file that waits is then not being made into words.

        The words of each file lie where the joined sound of the meeting would have them
        (`transcribe.placed`): right behind the sound before it, unless its name says that it
        began later."""
        from jobos.server import transcribe     # it imports the records, which import this module

        files = self._files(meeting, words=True)
        if not any(file["known"] for file in files):
            return None
        turns: list[dict] = []
        before, reached = None, None
        for file in files:
            if file["heard"]:
                begins = transcribe.placed(
                    reached, (file["start"] - meeting["start"]) * transcribe.RATE)
                border = meeting["start"] + begins / transcribe.RATE
                more = [{**turn, "start": round(border + turn["start"], 2),
                         "end": round(border + turn["end"], 2)}
                        for turn in json.loads(file["turns"])]
                if before is not None and before["heard"]:
                    turns = _mend(turns, more, border, _end(before) - file["start"])
                else:
                    turns += more
                reached = begins + round(file["seconds"] * transcribe.RATE)
            before = file
        newest = max((file for file in files if file["heard"]), default=None,
                     key=lambda file: file["made_at"])
        return {"meeting": {key: meeting[key] for key in ("id", "job", "client", "start", "end")},
                **{key: newest and newest[key]
                   for key in ("engine", "model", "language", "made_at")},
                "input": meeting["sound"], "turns": turns, "said_until": _said_until(files),
                "missing": _missing(files, lacks)}

    def said_until(self, meeting: dict) -> int | None:
        """Up to when the words of a meeting go, None where there are none yet. Those of one whose
        transcript was made as a whole go to the end of its sound."""
        files = self._files(meeting)
        if meeting["state"] == "ready" and files and not any(file["known"] for file in files):
            return int(_end(files[-1]))
        return _said_until(files)

    def restate(self, db: sqlite3.Connection, client: str, first: int, last: int) -> None:
        """Work out by their files where the transcripts of the client's meetings stand that have a
        moment of `[first, last)`, in the transaction `db` that changed something of them."""
        for meeting in db.execute('SELECT * FROM meetings WHERE client = ? AND "end" > ? '
                                  "AND start < ?", (client, first, last)).fetchall():
            state, reason = stands(self._files(meeting))
            if (state, reason) != (meeting["state"], meeting["reason"]):
                db.execute("UPDATE meetings SET state = ?, reason = ?, changed_at = ? "
                           "WHERE job = ? AND id = ?",
                           (state, reason, self._store.clock(), meeting["job"], meeting["id"]))

    def work_out(self, client: str, first: int, last: int) -> None:
        """`restate` in a transaction of its own."""
        with self._store.transaction() as db:
            self.restate(db, client, first, last)

    def write(self, file: dict, made: dict) -> bool:
        """Keep what was heard in a file: its `turns`, each with `start` and `end` in seconds from
        the file's beginning, `side` and `text`; the `seconds` of sound that it gave; and the
        `engine`, the `model` and the `language`. Returns whether it was kept. It is not where the
        records hold another delivery of the file by now, or none."""
        with self._store.transaction() as db:
            return self._put(db, file, {
                "turns": json.dumps(made["turns"]), "digest": digest(made["turns"]),
                **{key: made[key] for key in ("seconds", "engine", "model", "language")},
                "tries": 0})

    def failed(self, file: dict, reason: str) -> bool:
        """Note that a file could not be heard, with the `reason` in one sentence. Returns whether
        it was noted, as `write` does."""
        with self._store.transaction() as db:
            before = db.execute("SELECT tries FROM heard WHERE client = ? AND name = ?",
                                (file["client"], file["name"])).fetchone()
            return self._put(db, file, {"tries": (before["tries"] if before else 0) + 1,
                                        "reason": reason})

    def _put(self, db: sqlite3.Connection, file: dict, values: dict) -> bool:
        """Write the row of a file anew, where `segments` still names this delivery of it."""
        named = db.execute("SELECT job, start FROM segments WHERE client = ? AND name = ? "
                           "AND sha256 = ?",
                           (file["client"], file["name"], file["sha256"])).fetchone()
        if named is None:
            return False
        row = {**{key: file[key] for key in ("client", "name", "sha256")}, **dict(named),
               "made_at": self._store.clock(), **values}
        db.execute(f"INSERT OR REPLACE INTO heard ({', '.join(row)}) "
                   f"VALUES ({', '.join('?' * len(row))})", list(row.values()))
        self.restate(db, row["client"], row["start"], row["start"] + 1)
        return True
