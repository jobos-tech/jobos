"""A records file with a made working day on it, for the tests of what rests on the words that
stood on the recorded screens (`jobos.server.screen_text`).

`make(path)` writes the file and says what is in it. `python -m tests.screen_text_rows FILE` does
the same for a person who wants to look at one. Every row is written by the `Store` and by its
`Texts`, and the stretch that is gone was deleted by `jobos.server.deletion`.

The day is 2026-03-14, in UTC, of the job `acme`. The file of a period begins two seconds after it
and goes on until four seconds after the next one began, so that two files that follow each other
overlap. What is recorded, and how its reading stands:

    studio  08:00 to 12:00 and 13:00 to 17:00
        08:00           read; its video was deleted for its age
        09:30           given up
        10:00 to 11:00  read in part: five pictures of eight
        11:20 to 11:40  deleted at the owner's word
        11:55           read; nobody knows when its recording ended
        12:00, 12:05    sound alone, of which there are no pictures
        14:05           failed: one of its pictures could not be read, and nothing waits
        15:30           read, and there was no word on the screen
        16:45           waits; its pictures could not be got out once
        16:50, 16:55    wait
        all the others  read
    laptop  10:00 to 11:30, under its earlier pairing: read
            13:00 to 14:30, paired anew: read, but for the last, which waits

On the screens stand, turn about for a quarter of an hour each, a text that is written, a table
that is scrolled, a mail and a call. `PANEL` stands in every picture of the studio, and a clock
beside it that shows the minute. The rows of the table move by eight pixels from picture to
picture. The last picture of a recording was taken while the next file was being written already.
"""

import functools
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from unittest import mock

from jobos import ring
from jobos.server import deletion, meetings, transcribe
from jobos.server.archive import Archive
from jobos.server.store import Store

DAY = 1773446400  # 2026-03-14 00:00:00 UTC
P = ring.PERIOD
ENGINE = "example 1.0"
SIZE = [1920, 1080]
REASON = "The pictures of this recording could not be got out."

PANEL = {"text": "Files  Notes  Mail  Browser", "left": 0, "top": 4, "width": 420, "height": 20}
WRITTEN = ("The count of the north shelves began on Monday and ended two days later than planned."
           " All 214 pallets are counted now. Ask Globex for the delivery notes of QF-20817.")


def at(hour: int, minute: int = 0) -> int:
    """A moment of the day."""
    return DAY + hour * 3600 + minute * 60


NOW = at(17, 10)
DELETED = (at(11, 20) + 10, at(11, 40) - 10)
"""The stretch that the owner asked to have deleted. What went is the whole recordings of it."""


@dataclass(frozen=True)
class Made:
    """What is in the file. `studio`, `laptop` and `earlier` are the pairings, the last one the
    laptop's before it was paired anew, and `now` is the moment to open the records at.

    `put` has every picture recording that is there, by its pairing and its name, in the form of
    `Texts.recording`, also where nothing was read of it. The boxes are those that each picture
    had, which can differ from the kept ones by twelve pixels. `gone` has those that were deleted.
    """

    studio: str
    laptop: str
    earlier: str
    now: float = NOW
    put: dict = field(default_factory=dict)
    gone: list = field(default_factory=list)


def line(text: str, left: int, top: int, height: int = 18) -> dict:
    return {"text": text, "left": left, "top": top, "width": 9 * len(text), "height": height}


def screen(period: int, picture: int) -> list[dict]:
    """The lines under the panel, in the picture with this number of the recording that began in
    this period of the day."""
    kind, turn = period // 3 % 4, 8 * (period % 3) + picture
    if kind == 0:
        words = WRITTEN.split()
        return [line("north-shelves-count.md - Notes", 760, 34),
                line(" ".join(words[:7 + turn]), 80, 120), line("Suppliers", 80, 300)]
    if kind == 1:
        rows = [line(f"QF-{20800 + number}  A{number % 9}  {number * 17 % 90}.50  not checked", 80,
                     100 + 30 * number - 8 * turn) for number in range(60)]
        return [line("intake_ledger_07.csv - Table", 760, 34),
                *(row for row in rows if 90 <= row["top"] <= 990)]
    if kind == 2:
        return [line("Mail - user@example.com", 760, 34), line("Inbox 12", 40, 90),
                line("Re: Count of the north shelves", 400, 90),
                line("Two pallets of QF-20817 went out on the wrong day.", 400, 160)]
    return [line("Weekly planning - Call", 760, 34), line("4 people", 40, 1000),
            line("Found stock", 700, 400) if turn > 11 else line("Agenda", 700, 400)]


def recording(client: str, start: int, ended: int | None, state: str) -> dict:
    """One recording as `Made.put` has it."""
    period, shown = (start - DAY) // P, 3 + start // P % 6
    if state == "in_part":
        shown = 8
    # Key frames come every five seconds, and not to the thousandth. The first picture stands from
    # the beginning on, and each other one was taken five seconds after its stretch began.
    begins = [0, *(5000 * (59 * number // (shown - 1)) + 37 * number for number in range(1, shown))]
    taken = [0, *(begin + 5009 for begin in begins[1:])]
    last = taken[-1] + 5000 if ended is None else 1000 * (ended - start)
    pictures = []
    for number, (begin, to) in enumerate(zip(begins, [*begins[1:], last])):
        minute = (start + taken[number] // 1000) // 60
        clock = line(f"{minute // 60 % 24:02}:{minute % 60:02}", 900, 4)
        pictures.append({"at": start + taken[number] / 1000, "from": start + begin / 1000,
                         "to": start + to / 1000, "state": "read",
                         "lines": [PANEL, clock, *screen(period, number)]})
    if state == "in_part":
        for number in (1, 2, 4):
            pictures[number].update(state="waiting", lines=[])
    if state == "failed":
        pictures[1].update(state="failed", lines=[])
    if state in ("unread", "given up"):
        pictures = []
    if state == "wordless":
        for picture in pictures:
            picture["lines"] = []
    return {"client": client, "name": ring.segment_name(ring.VIDEO, start), "start": start,
            "end": ring.period_end(start) if ended is None else ended,
            "state": {"given up": "failed", "wordless": "read"}.get(state, state),
            "reason": REASON if state == "given up" else None, "engine": ENGINE,
            "size": SIZE if pictures else None, "pictures": pictures}


STATES = {at(9, 30): "given up", at(14, 5): "failed", at(15, 30): "wordless",
          **{at(10, minute): "in_part" for minute in range(0, 60, 5)},
          **{at(16, minute): "unread" for minute in (45, 50, 55)}}
"""How the reading of the studio's recordings stands, by the period, but for those that are read."""


def _fill(path: Path) -> Made:
    now = [float(at(7, 50))]
    store = Store(path, clock=lambda: now[0])
    try:
        texts = store.screen_text
        store.add_job("acme", "Acme Ltd")
        studio, _ = store.pair(store.invite("acme"), "studio", "linux")
        earlier, _ = store.pair(store.invite("acme"), "laptop", "macos")
        now[0] = at(12)
        store.leave(earlier.id)
        now[0] = at(12, 50)
        laptop, _ = store.pair(store.invite("acme"), "laptop", "macos")
        made = Made(studio.id, laptop.id, earlier.id)
        now[0] = float(NOW)
        planned = [
            *((studio.id, period, STATES.get(period, "read")) for period in
              [*range(at(8), at(12), P), *range(at(13), at(17), P)]),
            *((earlier.id, period, "read") for period in range(at(10), at(11, 30), P)),
            *((laptop.id, period, "unread" if period == at(14, 25) else "read")
              for period in range(at(13), at(14, 30), P))]
        for client, period, state in planned:
            ended = None if period == at(11, 55) else period + P + 4
            one = recording(client, period + 2, ended, state)
            digest = f"{len(made.put):064x}"
            store.record_segment(client, "acme", one["name"], ring.VIDEO, one["start"], 1000,
                                 digest, ended)
            made.put[client, one["name"]] = one
            begun = {"client": client, "name": one["name"], "sha256": digest}
            if state == "given up" or period == at(16, 45):
                texts.write(begun, ENGINE, failure=REASON)
            if state == "given up":
                texts.write(begun, ENGINE, failure=REASON)
            if one["pictures"]:
                _read(texts, begun, one)
        for start in (at(12) + 1, at(12, 5) + 1):
            store.record_segment(studio.id, "acme", ring.segment_name(ring.AUDIO, start),
                                 ring.AUDIO, start, 100, f"{start:064x}", start + P)
        store.mark_pruned(store.segment(studio.id, ring.segment_name(ring.VIDEO, at(8) + 2)))
        texts.note_state(ENGINE)
        _delete(store, made, path.parent)
    finally:
        store.close()
    return made


def _read(texts, begun: dict, one: dict) -> None:
    """Write what was read of a recording. A picture that waits is one of the second go."""
    def moment(picture: dict, key: str) -> int:
        return round((picture[key] - one["start"]) * 1000)

    texts.write(
        begun, ENGINE, size=SIZE,
        chosen=[[*(moment(picture, key) for key in ("at", "from", "to")),
                 2 if picture["state"] == "waiting" else 1] for picture in one["pictures"]],
        read=[[moment(picture, "at"), None if picture["state"] == "failed" else picture["lines"]]
              for picture in one["pictures"] if picture["state"] != "waiting"])


def _delete(store: Store, made: Made, beside: Path) -> None:
    """Have the stretch `DELETED` of the studio deleted, as the owner does it."""
    archive, state = Archive(beside / "data"), beside / "state"
    maker = transcribe.Maker(store, archive, state, {})
    deletions = deletion.Deletions(store, archive, meetings.Pass(store, archive, clock=store.clock,
                                                                 maker=maker), state,
                                   clock=store.clock)
    asked = {"from": DELETED[0], "to": DELETED[1], "clients": [made.studio]}
    # A deletion looks for pictures of the job in the temporary directory, and this account's may
    # hold some of a real job of that name.
    with mock.patch.object(tempfile, "tempdir", str(beside)):
        shown = deletions.by_owner("acme", {**asked, "dry": True})["removed"]
        deletions.by_owner("acme", {**asked, "within": shown})
    for key in list(made.put):
        if store.segment(*key) is None:
            made.gone.append(key)
            del made.put[key]


@functools.cache
def _once() -> tuple[bytes, Made]:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "server.db"
        made = _fill(path)
        return path.read_bytes(), made


def make(path: Path | str) -> Made:
    """Write the records file at `path`. It is made once in a process, and copied after that."""
    data, made = _once()
    Path(path).write_bytes(data)
    return made


def main(argv: list[str]) -> int:
    if len(argv) != 1 or Path(argv[0]).exists():
        print("usage: python -m tests.screen_text_rows FILE, where there is no FILE yet",
              file=sys.stderr)
        return 2
    made = make(argv[0])
    print(f"{argv[0]}: {len(made.put)} picture recordings of the job acme on 2026-03-14\n"
          f"  studio {made.studio}, laptop {made.laptop}, the laptop's earlier pairing "
          f"{made.earlier}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
