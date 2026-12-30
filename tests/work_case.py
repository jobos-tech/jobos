"""An invented Tuesday of the job `acme`, as the records of a server hold it in the evening, for the
tests of what a day went to: how it is cut into stretches, how these get their names, and how a
person sees and changes them.

This is what the computer `desk` recorded on 2026-03-10, by the clock of the job, which is an hour
ahead of UTC:

    09:02  rules for the booking of returns, in an editor, a wiki and a mail
    09:48  nothing that was recorded
    09:56  the rules again
    10:09  their review
    10:25  a meeting, "Weekly planning"
    11:00  the rules again
    11:40  nothing that was recorded
    12:25  the count of the north shelves, in a table and a note
    13:20  the photographs of that count
    13:45  a private mail
    13:54  the same mail, on a screen on which nothing changes but the clock
    14:10  the rules again
    15:05  the update of a test server
    15:48  the log of an import that fails
    16:12  three short mails about deliveries
    16:30  the end

The recordings, the windows and the words in the meeting begin and end some seconds beside these
minutes, as they do on a real day. `CUT` has the stretches into which `jobos.server.work_cut` cuts
the day, and `PIECES` the pieces of work of which it is made. The names, the times and the texts of
the two are for the tests of whoever stores or shows them.

A test that asks for it has a second computer, `rack`, which recorded beside `desk` from 15:05 to
16:30. From 15:20 to 15:35 more happens on its screen than on that of `desk`, and from then on
nothing does.

No computer has a log of its windows there. `windows` has the one that it would have kept, and
`Case.log_windows` puts that into the records.
"""

import contextlib
import dataclasses
import functools
import os
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from jobos import ring
from jobos.server import clock, deletion, engines, meetings, text_engines, text_search, transcribe
from jobos.server import store as store_module
from jobos.server.archive import Archive
from jobos.server.front import Stretch
from jobos.server.store import Client, Store
from tests.clock_case import CASES
from tests.test_clock import zone_file, zones
from tests.text_search_case import ENGINE, SIZE

DAY = date(2026, 3, 10)
ZONE = "Region/City"
"""The time zone of the job. No place has that name: `the_clock` makes a database that has it."""

AHEAD = 3600
START = 1773097200
"""When the day begins by the clock of the job, 2026-03-09 23:00:00 UTC."""

NOW = START + 18 * 3600 + 30 * 60
"""Half past six in the evening, when the records are asked."""

DESK, RACK = "c_3f1a52b08c6d", "c_b07e41d9a2c5"
"""The identifiers of the two computers."""

MEETING = "20260310T0920-3f1a"
"""The identifier of the meeting. The records list it from 10:20 to 11:05."""

P = ring.PERIOD

# From when to when each computer recorded.
RECORDED = {DESK: ("09:01:48 09:48:20", "09:55:45 11:40:12", "12:24:40 16:30:08"),
            RACK: ("15:04:40 16:30:05",)}

# What came to the front: from when on, how many seconds lie between two changes on the screen, and
# the windows in the order in which they follow each other, over and over. With 0 nothing changes
# after that moment.
SHOWN = {
    DESK: """\
09:01:40  50 rules wiki rules returns rules wiki
10:08:50  50 review checks
10:24:45 240 call-who call-north call-south
11:00:10  50 rules returns wiki rules
12:24:30  50 ledger count ledger
13:20:05  40 photographs picture
13:44:50  40 order
13:53:25   0 order
14:10:10  50 rules review wiki rules returns
15:04:55  50 update release
15:47:50  50 import suppliers
16:12:05  45 note gate copy
""",
    RACK: """\
15:04:30  50 console
15:08:00   0 console
15:20:05  20 console
15:34:50   0 console
"""}

STEPS = (0.7, 1.1, 0.8, 1.4, 1.0)
"""How the changes on a screen differ from even ones: by these shares of the seconds between two."""

MISREAD = ("14:00", "telephone", "telephome")
"""The recognizer reads one letter of the standing screen otherwise in the recording that begins at
this time."""

MENU = "File Edit View Insert Format Tools Window Help"
MAIL = "Inbox Drafts Sent Archive Compose Reply Forward"
CALL = "Mute Camera Share Leave"
PAGE = "Back Forward Reload Bookmarks"

WINDOWS = {
    "rules": ("booking-rules.md - Editor", MENU, """\
# Booking rules for the warehouse
Returns are booked on the day on which the pallet reaches the yard.
A return without a delivery note waits in row R until its sender is known.
## Damaged goods
Damaged goods are booked into the blocked stock and not back onto the shelf.
The exception needs a photograph of the damage and the name of the driver.
Goods that were opened are counted again before they are booked.
A return of fewer than five pieces is booked with the next whole pallet.
## Partial returns
Whoever takes back a part of a delivery writes the number of the note on it.
The rest of the delivery stays booked as it was.
The shift leader decides within a day whether blocked stock is sold or scrapped.
"""),
    "wiki": ("Stock booking rules - Wiki", PAGE, """\
Every movement of a pallet is booked once, by whoever moves it.
Blocked stock is kept apart from the shelf and is never delivered.
A rule that changes here is reviewed by the warehouse and by the accounts.
Returns: nothing is said yet about damaged goods and who pays for the way back.
Exceptions stand at the end of the page with the day on which they began.
A booking that was a mistake is taken back on the same day.
See also: delivery notes, blocked stock, opened goods
Last changed by the accounts in February
The number of the delivery note belongs to every booking.
"""),
    "returns": ("Re: Returns from last week - Mail", MAIL, """\
From the warehouse of Globex, to user@example.com
Nine pallets came back last week, and three of them were damaged.
The driver had no form for them, so they stand in row R without a booking.
Is there a rule for damaged goods, or are they booked like every other return?
Two of the pallets were opened, and nobody has counted the goods on them.
We would sell what is whole and scrap the rest, if the accounts agree.
Please tell us before Thursday, because the yard is full.
The next delivery comes on Friday and needs the same row.
The photographs of the damage are in the folder of the week.
"""),
    "review": ("Pull request 118: Exception for damaged goods - Browser", PAGE, """\
Review requested from two people
booking-rules.md: 14 lines added, 3 removed
+ Damaged goods are booked into the blocked stock and not back onto the shelf.
+ The exception needs a photograph of the damage and the name of the driver.
- Damaged goods are booked like every other return.
Comment: who decides once the driver has left the yard?
Comment: please add the sentence about goods that were opened
Merging is possible after one approval
"""),
    "checks": ("Checks of pull request 118 - Browser", PAGE, """\
All checks have passed
Spelling: no findings
Links between the pages: no findings
Length of the lines: one warning in booking-rules.md
Preview of the page as it will look
Started by the last commit, finished after two minutes
Show the output of every step
"""),
    "call-who": ("Weekly planning - Call", CALL, """\
Who counts which shelves
North side: today, by two people
South side: from Thursday on
"""),
    "call-north": ("Weekly planning - Call", CALL, """\
North side
The morning shift takes the first four aisles
The late shift takes the fifth, once the ladder is there
"""),
    "call-south": ("Weekly planning - Call", CALL, """\
South side
The same two people, for three days
The labels of the third aisle are photographed first
"""),
    "ledger": ("north-shelves.csv - Table", MENU, """\
Shelf Goods Pallets Counted by
N-01 wall paint 14 morning shift
N-02 floor tiles 22 morning shift
N-03 copper cable 9 morning shift
N-04 garden hoses 17 late shift
N-05 work gloves 31 late shift
N-06 desk lamps 12 late shift
N-07 wood screws 48 morning shift
N-08 air filters 26 morning shift
N-09 door handles 19 late shift
N-10 cable drums 7 open
N-11 paper rolls 38 open
"""),
    "count": ("north-shelves-count.md - Notes", MENU, """\
Count of the north shelves
What stands on a shelf is entered beside the number of last week.
A shelf that differs by more than two pallets is counted again by the late shift.
The labels of two deliveries of floor tiles were swapped in the third aisle.
Wood screws: one pallet more than in the ledger, booked as found stock
Open: the cable drums behind the gate, where the ladder was missing
Open: the paper rolls, which are moved tomorrow morning
Work gloves and desk lamps agree with the ledger.
Copper cable is weighed and not counted.
"""),
    "photographs": ("Photographs of the shelves - Files", MENU, """\
Folder: pictures from the telephone, sorted by aisle
first-aisle-upper-row.jpg
first-aisle-lower-row.jpg
second-aisle-torn-label.jpg
third-aisle-swapped-label.jpg
third-aisle-corner.jpg
fourth-aisle-empty-place.jpg
fifth-aisle-without-ladder.jpg
gate-behind-the-fence.jpg
unsorted pictures: 23
"""),
    "picture": ("third-aisle-swapped-label.jpg - Viewer", MENU, """\
Picture taken with the telephone and turned by a quarter
Crop Rotate Brighten Rename Remove
Rename the picture by its aisle and its row
Blurred pictures go into the basket
Next picture: third-aisle-corner.jpg
Sorted pictures: 17 of 40
Send the folder to the late shift
Size on the disk, camera, exposure
Hide the details of the picture
"""),
    "order": ("Mail - user@example.com", MAIL, """\
Your order has left our shop
The garden chairs arrive on Saturday between ten and twelve.
Somebody has to be at home, because the parcel is too large for a neighbor.
Another day can be chosen until tomorrow noon.
The bench follows next week, since its color is sold out.
Thank you for buying from us, and enjoy the spring!
Track the parcel or change the address
You get this message because you have an account with the shop.
Questions about chairs and benches are answered by telephone.
Stop these messages
"""),
    "update": ("user@testserver: ~ - Terminal", MENU, """\
upgrade-stock --to 4.2
Stopping the stock service and the import service
Copying the database before the upgrade
Unpacking the release of the stock service
Unpacking the release of the import service
Changing the table of deliveries
Changing the table of bookings
Starting the stock service
Starting the import service
Checking the answers of both services
The upgrade is finished
The old release is kept for a week
"""),
    "release": ("Stock service 4.2: what is new - Browser", PAGE, """\
The stock service keeps blocked stock in a table of its own
The import service reads deliveries in one go and writes bookings once
Before the upgrade: copy the database and stop both services
After the upgrade: check the answers of both services
The table of deliveries gets a column for the reason of a return
The old release can be started again for a week
Changing the table of bookings takes a minute for a million rows
Starting the services takes longer the first time
Unpacking needs twice the room of the release
"""),
    "import": ("nightly-import.log - Terminal", MENU, """\
02:00 nightly run begins
02:01 customers: 1,204 rows read, 1,204 written
02:03 articles: 8,311 rows read, 8,311 written
02:07 prices: 8,290 rows read, 8,290 written
02:09 suppliers: two rows with one key, nothing written
02:09 error: duplicate key in suppliers
02:10 nightly run ends with one error
Trying suppliers alone
Error: duplicate key in suppliers
Skipped: contacts, because suppliers are missing
"""),
    "suppliers": ("suppliers with one key - Table", MENU, """\
Key Name City Written Error
118 paint maker, old address, no contacts
118 paint maker, new address, two contacts
204 tile maker, no address
204 tile maker, duplicate without contacts
Rows with one key: 2 pairs
Keep the newer of the two rows
Nothing is written before both pairs are solved
Customers and articles are not touched
"""),
    "note": ("Re: Delivery note of Tuesday - Mail", MAIL, """\
Good afternoon, your note names eleven pallets and ours says ten.
The eleventh waits outside and was not unloaded.
A corrected delivery note is attached to this answer.
Could you sign the corrected note and send a copy?
Kind regards from the office
"""),
    "gate": ("Re: Which gate on Friday - Mail", MAIL, """\
Good afternoon, which gate do we take on Friday?
Gate two, and please bring the signed delivery note.
The office opens at seven, and somebody waits outside.
Kind regards, and thank you for the quick answer
"""),
    "copy": ("Re: A copy for the office - Mail", MAIL, """\
Could you send a copy of the signed note of last Friday?
The copy is attached, and the original stays in the office.
Thank you for the quick answer
Kind regards
"""),
    "console": ("testserver - Console", "", """\
Stopping the stock service and the import service
Copying the database before the upgrade
Unpacking the release of the stock service
Unpacking the release of the import service
Changing the table of deliveries
Changing the table of bookings
A column for the reason of a return is written
Checking the table of deliveries
Checking the table of bookings
Starting the stock service
Starting the import service
Checking the answers of both services
The upgrade is finished
The old release is kept for a week
"""),
}
"""The title of each window, the words of its menu, and its text, of which `ROWS` lines are seen at
a time."""

ROWS = 7

SAID = (
    (7, 4, "them", "Good morning. Shall we go through the shelves?"),
    (95, 6.5, "me", "I begin with the north side today and need two people for it."),
    (240, 5, "them", "The morning shift can take the first four aisles."),
    (410, 7, "me", "Then the late shift takes the fifth, because the ladder comes at noon."),
    (600, 4.5, "them", "What about the south side?"),
    (790, 6, "me", "From Thursday on, with the same two people."),
    (1010, 5, "them", "The labels in the third aisle were swapped last time."),
    (1230, 6, "me", "I photograph every label and sort the pictures by aisle."),
    (1450, 4, "them", "Good. Who tells the accounts?"),
    (1660, 5.5, "me", "I do, once the ledger is complete."),
    (1880, 4, "them", "Then we are done with the shelves."),
    (2085, 9, "me", "Thank you. Until next Tuesday."),
)
"""What is said in the meeting: the second after 10:25, how many seconds it takes, the side and the
words."""

RECORD = {"title": "Weekly planning",
          "text": "The north side is counted today, and the south side from Thursday on."}
"""The record of the meeting among the notes of the job."""

CUT = """\
09:02 10:09 booking-rules.md - Editor
10:09 10:25 Pull request 118: Exception for damaged goods - Browser
10:25 11:00
11:00 11:40 booking-rules.md - Editor
12:25 13:20 north-shelves.csv - Table
13:20 13:45 Photographs of the shelves - Files
13:45 13:54 Mail - user@example.com
14:10 15:05 booking-rules.md - Editor
15:05 15:48 user@testserver: ~ - Terminal
15:48 16:12 nightly-import.log - Terminal
16:12 16:30 Re: Delivery note of Tuesday - Mail
"""
"""The stretches of the day while nothing of it has a name: from when to when, and the head that the
words of the screen give (`digest.stretches`), which the meeting has not."""

ASIDE = (("09:48", "09:56", "not_recorded"), ("11:40", "12:25", "not_recorded"),
         ("13:54", "14:10", "still"))
"""What of the day is not counted, and why."""

PIECES = (
    ("Booking rules for returns",
     "Wrote the exception for damaged goods into the rules and sent it to be reviewed.",
     ("09:02 09:48", "09:56 10:25", "11:00 11:40", "14:10 15:05")),
    ("Weekly planning",
     "Agreed on who counts which shelves this week.",
     ("10:25 11:00",)),
    ("Count of the north shelves",
     "Entered the count into the ledger; two shelves are still open.",
     ("12:25 13:20",)),
    ("Photographs of the shelves",
     "Sorted the photographs of the count by aisle.",
     ("13:20 13:45",)),
    ("Update of the test server",
     "Moved the test server to the new release; the nightly import still fails on one table.",
     ("15:05 16:12",)),
    ("Mail and small requests",
     "Answered three requests about delivery notes.",
     ("16:12 16:30",)),
)
"""The pieces of work of the day as an agent names them: the title, the sentence, and the times that
belong to the piece. The private mail from 13:45 to 13:54 is in none of them."""


def at(time: str) -> int:
    """The moment at which the clock of the job shows a time of the day, `09:02` or `09:01:48`."""
    hours, minutes, *seconds = map(int, time.split(":"))
    return START + 3600 * hours + 60 * minutes + sum(seconds)


def shown(moment: float) -> str:
    """The time of the day that the clock of the job shows at a moment, `09:02`."""
    minutes = int(moment - START) // 60
    return f"{minutes // 60:02}:{minutes % 60:02}"


def times(first: str, last: str, second: bool = False) -> list[list]:
    """The counted time between two times of the day, as `[client, from, to]` for each part that one
    computer speaks for. Without the `second` computer that is always `desk`."""
    counted: list[list] = []
    for minute in range(at(first), at(last), 60):
        if any(at(begins) <= minute < at(ends) for begins, ends, _ in ASIDE):
            continue
        client = RACK if second and at("15:20") <= minute < at("15:35") else DESK
        if counted and counted[-1][0] == client and counted[-1][2] == minute:
            counted[-1][2] += 60
        else:
            counted.append([client, minute, minute + 60])
    return counted


def cut(second: bool = False) -> dict:
    """What `jobos.server.work_cut.cut` says of the day while nothing of it has a name."""
    stretches = []
    for row in CUT.splitlines():
        first, last, head = (row + " ").split(" ", 2)
        counted = times(first, last, second)
        stretches.append({
            "from": at(first), "to": at(last),
            "minutes": sum(until - since for _, since, until in counted) // 60,
            "clients": list(dict.fromkeys(client for client, _, _ in counted)), "times": counted,
            "gaps": [[at(begins), at(ends), why] for begins, ends, why in ASIDE
                     if at(first) < at(begins) and at(ends) < at(last)],
            "meeting": None if head else MEETING, "words": "read"})
    return {"stretches": stretches, "small": [],
            "aside": [[at(begins), at(ends), why] for begins, ends, why in ASIDE]}


def heads() -> list[str | None]:
    """The heads of the stretches of `cut`, None for the meeting."""
    return [row[12:] or None for row in CUT.splitlines()]


# The screens

def _changes(client: str) -> list[tuple[float, str, int]]:
    """Every change on the screen of a computer: when it came, which window is in front from then
    on, and how far its text is scrolled."""
    rows = [row.split() for row in SHOWN[client].splitlines()]
    found, view = [], 0
    for (since, apart, *order), until in zip(rows, [*(row[0] for row in rows[1:]), "24:00"]):
        moment, number = float(at(since)), 0
        while moment < at(until):
            found.append((moment, order[number // 2 % len(order)], view))
            if apart == "0":
                break
            moment += int(apart) * STEPS[number % len(STEPS)]
            number, view = number + 1, view + 1
    return found


def _line(text: str, top: int, left: int, moved: int) -> dict:
    return {"text": text, "left": left + moved, "top": top, "width": 9 * len(text), "height": 18}


def _screen(moment: float, window: str, view: int, moved: int = 0) -> list[dict]:
    """The lines on a screen, each of them `moved` by so many pixels to the right."""
    title, menu, text = WINDOWS[window]
    lines = text.splitlines()
    first = view % max(1, len(lines) - ROWS + 1)
    return [_line("Activities", 4, 12, moved), _line(f"Tue 10 Mar {shown(moment)}", 4, 900, moved),
            _line(title, 34, 760, moved),
            *(_line(word, 60, 20 + 90 * place, moved) for place, word in enumerate(menu.split())),
            *(_line(said, 130 + 40 * place, 320, moved)
              for place, said in enumerate(lines[first:first + ROWS]))]


def _periods(client: str) -> list[tuple[int, int]]:
    """From when to when each recording of a computer goes: from one period into the next, but where
    the computer began or ended to record."""
    found = []
    for session in RECORDED[client]:
        first, last = map(at, session.split())
        starts = [first, *range(first // P * P + P, last, P)]
        found += list(zip(starts, [*starts[1:], last]))
    return found


def _recorded(store: Store, client: str, track: str, start: int, until: int) -> dict:
    """Have the records hold a recording. The computer names the last second of it, which counts
    whole: the next recording begins right after it."""
    name = ring.segment_name(track, start)
    begun = {"client": client, "name": name, "start": start,
             "sha256": f"{start:063x}{'0' if track == ring.VIDEO else '1'}"}
    store.record_segment(client, "acme", name, track, start, 10, begun["sha256"], until - 1)
    return begun


def _pictures(store: Store, client: str) -> None:
    """The recordings of a computer's screen with their pictures: the first of each recording, and
    one after every change. The first is taken again of a screen that stands there already, and the
    recognizer finds its lines some pixels beside where they were."""
    changes = _changes(client)
    for start, until in _periods(client):
        begun = _recorded(store, client, ring.VIDEO, start, until)
        standing = max(one for one in changes if one[0] <= start)
        views = [(float(start), *standing[1:]), *(one for one in changes if start < one[0] < until)]
        chosen, read = [], []
        for number, ((begins, window, view), ends) in enumerate(
                zip(views, [*(one[0] for one in views[1:]), until])):
            taken = begins + min(2.0, (ends - begins) / 2) if number else begins
            lines = _screen(taken, window, view, 0 if number else 3)
            if (client, start) == (DESK, at(MISREAD[0])):
                lines = [{**line, "text": line["text"].replace(*MISREAD[1:])} for line in lines]
            moment, *ends_of = (round(1000 * (one - start)) for one in (taken, begins, ends))
            chosen.append([moment, *ends_of, 1])
            read.append([moment, lines])
        if not store.screen_text.write(begun, ENGINE, size=SIZE, chosen=chosen, read=read):
            raise AssertionError(f"the words of {begun['name']} were not kept")


# The log of the windows

def windows(client: str, first: str = "00:00", last: str = "24:00",
            left_out: tuple[str, ...] = (), untouched: str | None = None) -> list[Stretch]:
    """The log that a computer would have kept of its windows from one time of the day to another,
    while it recorded: a file for each recording. Of the windows that are `left_out`, which are
    named as in `WINDOWS`, it says no more than that something was left out. `untouched` are the
    times in which nobody touched the computer, as `times` takes them. Without that it says nothing
    of them."""
    def told(window: str) -> tuple:
        title = WINDOWS[window][0]
        before, _, name = title.rpartition(" - ")
        if "@" in name:         # an address stands behind the name of the mail program
            name = before
        return (None, None, None) if window in left_out else (name.lower(), name, title)

    changes, found = _changes(client), []
    for start, until in _periods(client):
        begins, ends = float(max(start, at(first))), float(min(until, at(last)))
        if begins < ends:
            standing = max(one for one in changes if one[0] <= begins)
            came = [(begins, *told(standing[1])),
                    *((at, *told(window)) for at, window, _ in changes if begins < at < ends)]
            found.append(Stretch(begins, ends, [
                row for before, row in zip([None, *came], came) if row[1:] != (before or ())[1:]],
                None if untouched is None else [
                    (max(one, begins - 60), min(other, ends))
                    for one, other in (map(at, span.split("-")) for span in untouched.split())
                    if one < ends and other > begins]))
    return found


# The sound

def _meeting(store: Store) -> None:
    """The sound of `desk`, with the meeting that is found in it, its words and its record."""
    begins = at("10:25")
    for start, until in _periods(DESK):
        begun = _recorded(store, DESK, ring.AUDIO, start, until)
        loud = begins <= start < at("11:00")
        store.note_sound(DESK, "acme", begun["name"], start, begun["sha256"], {
            "far": (3000 if loud else 200) * (until - start), "near": 200 * (until - start),
            "seconds": float(until - start)})
    found, _ = meetings.found(store.sound(DESK, START), NOW)
    [identifier] = store.set_meetings("acme", DESK, START, found)["added"]
    meeting = store.meeting("acme", identifier)
    for file in store.segments("acme", meeting["start"], meeting["end"], ring.AUDIO):
        since = begins - file["start"]
        turns = [{"start": float(since + second), "end": float(since + second + long),
                  "side": side, "text": text}
                 for second, long, side, text in SAID if 0 <= since + second < P]
        store.heard.write(file, {"turns": turns, "seconds": float(P), "engine": "command",
                                 "model": None, "language": "en"})
    store.notes.write("acme", {"kind": "meeting", **RECORD, "meeting": identifier,
                               "input": meeting["sound"]})


# The records

@functools.cache
def _records(second: bool) -> bytes:
    """The file of the records. It is made once in a process."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "server.db"
        store = Store(path, clock=lambda: float(NOW - 1800))
        try:
            # A file that is only read again here need not outlive the computer.
            store._connection.execute("PRAGMA synchronous = OFF")
            store.add_job("acme", "Acme Ltd")
            with store.transaction() as db:
                db.execute("INSERT INTO job_settings VALUES ('acme', 'zone', ?, 5.0, 1)", (ZONE,))
            for client, name in ((DESK, "desk"), (RACK, "rack"))[:2 if second else 1]:
                with mock.patch.object(store_module.secrets, "token_hex",
                                       return_value=client.removeprefix("c_")):
                    store.pair(store.invite("acme"), name, "linux")
                _pictures(store, client)
            _meeting(store)
            store.screen_text.note_state(ENGINE)
        finally:
            store.close()
        return path.read_bytes()


def records(path: Path | str, second: bool = False) -> Path:
    """Put the records of the day at `path`, where a `Store` can open them: with the `second`
    computer if that is asked for. Returns the path."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_records(second))
    return path


@contextlib.contextmanager
def the_clock():
    """This computer with a database of time zones that has the job's (`ZONE`), so that a `Clock` of
    the records and a command both go by it."""
    always = next(case for case in CASES if case.change is None)
    with zones({ZONE: zone_file(dataclasses.replace(always, before=AHEAD))}):
        yield


class Case(unittest.TestCase):
    """The records of the day on a server that can read screens, at half past six in the evening.
    They lie where the commands of `jobos server` look for them: `root` is JobOS's home.

    `store` has the records open, by the clock `now`; `by` is the clock of the job, and `settings`
    are those of the server. `desk` and, in a class that sets `SECOND`, `rack` are the computers.
    """

    maxDiff = None
    SECOND = False

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.data = self.root / "data"
        self.now, self.settings = float(NOW), {}
        self.there = True       # the packages of the recognizer, as far as anybody looks for them
        for patch in (mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.root)}),
                      mock.patch.object(engines, "_importable", lambda name: self.there),
                      mock.patch.object(text_engines, "_version", lambda package: "3.10.1")):
            self.enterContext(patch)
        self.enterContext(the_clock())
        self.store = Store(records(self.data / "server.db", self.SECOND), clock=lambda: self.now)
        self.addCleanup(self.store.close)
        self.store._connection.execute("PRAGMA synchronous = OFF")
        self.by = clock.of(self.store, "acme")
        computers = {client.id: client for client in self.store.clients()}
        self.desk, self.rack = computers[DESK], computers.get(RACK)

    def asked(self, **more) -> dict:
        """The whole day as `jobos.server.text_search` gathers it."""
        first, last = self.by.day(DAY)
        return text_search.asked(self.store, "acme", self.settings, first, last, self.now, **more)

    def log_windows(self, *span: str, **more) -> None:
        """Have the records hold the log of the windows of `desk`, as `windows` gives it."""
        self.store.front.take(DESK, windows(DESK, *span, **more))

    def deletions(self) -> deletion.Deletions:
        """What deletes over these records, as a server that starts makes it."""
        archive, state = Archive(self.data), self.root / "state"
        return deletion.Deletions(
            self.store, archive,
            meetings.Pass(self.store, archive, clock=self.store.clock,
                          maker=transcribe.Maker(self.store, archive, state, {})),
            state, clock=self.store.clock)

    def delete(self, first: int, last: int, *clients: Client, **more) -> dict:
        """Have every recording deleted that holds a moment between the two, as the owner does it:
        of the whole job, or of these computers. Returns the answer."""
        made, asked = self.deletions(), {"from": first, "to": last, **more}
        if clients:
            asked["clients"] = [client.id for client in clients]
        # A deletion looks for pictures of the job in the temporary directory, and this account's
        # may hold some of a real job of that name.
        with mock.patch.object(tempfile, "tempdir", str(self.root)):
            removed = made.by_owner("acme", {**asked, "dry": True})["removed"]
            return made.by_owner("acme", {**asked, "within": removed})
