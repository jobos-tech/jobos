"""A job with something of every kind that the commands of `jobos server` print a time of, for the
tests that ask by whose clock they print and read it (`jobos.server.clock`).

`job_times_before.txt` is what these commands printed of that job before a job could have a time
zone, as a session in a terminal: a line `$ jobos server ...` for each command, and what it printed
under it. A job without a zone goes by the clock of the computer still, so it has to print the same
today. The texts are those of a computer in the invented zone of `test_text_cli`, whose clock is an
hour ahead of UTC on that day. `search` found what stood on the screens alone then, so its lines
have `--screens`. What `delete` says of a meeting, of the stretch and of the replies is in the words
of today, and so is what `tasks` and `task` say of a reply that awaits the person. A meeting goes
from its first word to its last, as it is told today.

Of a job with a zone the session says what has to be printed as well: every time in it stands for a
moment, and `told` writes that moment as another clock shows it. So one session holds each command
to each clock of `clock_case`, and the records of the job can lie around the change of that clock.
"""

import contextlib
import dataclasses
import json
import math
import os
import re
import shlex
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from jobos import files
from jobos.server import engines, text_engines, timeline, transcribe
from jobos.server import store as store_module
from tests.care_records_case import P
from tests.clock_case import CASES, NOBODYS_ZONE
from tests.test_care_records_commands import LATER, STAYS, CommandCase, Keyboard
from tests.test_clock import package, zone_file, zones
from tests.test_server_tasks import own, read
from tests.test_text_cli import clocks_that_change
from tests.text_search_case import ENGINE, SIZE, lines

HOUR = 3600
START = 1784024100  # 2026-07-14 10:15:00 UTC, the start of a period
AHEAD = HOUR
"""How far the clock of the computer in the session is ahead of UTC."""

CASE = {case.name: case for case in CASES}
CHANGED = [case for case in CASES if case.change is not None]
BACK, FORWARD = CASE["back at 3:00"], CASE["forward at 2:00"]
OWN = dataclasses.replace(CASE["none"], before=AHEAD)
"""The clock of the computer in the session, on the days of which that tells."""

SAID = f"Times are acme's clock, {NOBODYS_ZONE}.\n"
"""The last line of what a command prints of the times of a job whose zone is known."""

UNKNOWN = ("Times are this computer's clock: its database of time zones does not have "
           f"{NOBODYS_ZONE}.\n")
"""The last line where the rules of the zone are not known on this computer."""

_SESSION = Path(__file__).with_name("job_times_before.txt")

_TIME = re.compile(
    r"(?P<day>\d{4}-\d\d-\d\d)(?P<between>[ T])(?P<time>\d\d:\d\d(?P<second>:\d\d)?)"
    r"(?P<fraction>\.\d{3})?(?: to (?P<until>\d{4}-\d\d-\d\d )?(?P<ends>\d\d:\d\d(?::\d\d)?))?")
"""A date and a time, and behind it the end of the stretch that begins there."""

_NAMED = re.compile(r"(?<=acme-)(?P<name>\d{8}T\d{6})(?P<fraction>\.\d{3})?(?=\.jpg)")
"""The time in the name of a picture."""

_NUMBER = re.compile(r"(?<=--at )\d{10}")
"""A moment that somebody types in seconds since 1970."""

_MEETING = re.compile(r"\d{8}T\d{4}(?=-ab12)")
"""The time in the identifier of a meeting, which is by UTC whatever clock the job has."""

_ALONE = re.compile(r"^(?P<begins>\d\d:\d\d:\d\d)(?: to (?P<ends>\d\d:\d\d:\d\d))?(?=  )",
                    re.MULTILINE)
"""The time of a line of a transcript, and the two of a line about the screens. They say no day."""


def session(*commands: str) -> list[tuple[str, str]]:
    """The lines of `job_times_before.txt`, each with what was printed under it: all of them, or
    those that begin with one of `commands`."""
    found = [one.split("\n", 1)
             for one in _SESSION.read_text(encoding="utf-8").split("$ jobos server ")[1:]]
    return [(line, printed) for line, printed in found
            if not commands or any(f"{line} ".startswith(f"{command} ") for command in commands)]


def comes_twice(case, moment: float) -> bool:
    """Whether the clock of a case shows the time of this moment at another moment as well."""
    again = 0 if case.change is None else max(0, case.before - case.after)
    return again > 0 and case.change - again <= moment < case.change + again


def shown(case, moment: float, form: str = "%Y-%m-%d %H:%M:%S", sure: bool = False) -> str:
    """A moment as a command has to print it by the clock of a case: with the offset behind a time
    that comes twice, and with `sure` behind every time."""
    text = case.written(moment, form)
    return f"{text[:-6]} {text[-6:]}" if sure or comes_twice(case, moment) else text[:-6]


def span(case, first: int, last: int, sure: bool = False) -> str:
    """A stretch as a command has to print it by the clock of a case, with the day of its end where
    that is another one."""
    same = shown(case, first, "%Y-%m-%d")[:10] == shown(case, last, "%Y-%m-%d")[:10]
    form = "%H:%M:%S" if same else "%Y-%m-%d %H:%M:%S"
    return f"{shown(case, first, sure=sure)} to {shown(case, last, form, sure)}"


def told(text: str, case, start: int = START, sure: bool = False) -> str:
    """A text of the session as it has to read where the job goes by the clock of a case and its
    records begin at `start`."""
    later = start - START

    def moment(day: str, at: str) -> int:
        shows = datetime.fromisoformat(f"{day}T{at}").replace(tzinfo=timezone.utc)
        return int(shows.timestamp()) - AHEAD + later

    def by_the_clock(found: re.Match) -> str:
        first, fraction = moment(found["day"], found["time"]), found["fraction"] or ""
        form = "%H:%M:%S" if found["second"] else "%H:%M"
        begins = shown(case, first, f"%Y-%m-%d{found['between']}{form}{fraction}", sure)
        if found["between"] == "T":
            # As somebody types it, in one word.
            return begins.replace(" ", "")
        if not found["ends"]:
            return begins
        last = moment((found["until"] or found["day"]).strip(), found["ends"])
        same = shown(case, first, "%Y-%m-%d")[:10] == shown(case, last, "%Y-%m-%d")[:10]
        return f"{begins} to {shown(case, last, form if same else f'%Y-%m-%d {form}', sure)}"

    def in_a_name(found: re.Match) -> str:
        at = datetime.strptime(found["name"], "%Y%m%dT%H%M%S")
        name = shown(case, moment(f"{at:%Y-%m-%d}", f"{at:%H:%M:%S}"),
                     f"%Y%m%dT%H%M%S{found['fraction'] or ''}")
        return name.replace(" ", "").replace(":", "")

    def in_an_identifier(found: re.Match) -> str:
        begins = datetime.strptime(found[0], "%Y%m%dT%H%M") + timedelta(seconds=later)
        return f"{begins:%Y%m%dT%H%M}"

    def without_a_day(found: re.Match) -> str:
        return " to ".join(shown(case, moment("2026-07-14", at), "%H:%M:%S")
                           for at in filter(None, found.group("begins", "ends")))

    text = _NUMBER.sub(lambda found: str(int(found[0]) + later), text)
    text = _TIME.sub(by_the_clock, _NAMED.sub(in_a_name, _MEETING.sub(in_an_identifier, text)))
    return _ALONE.sub(without_a_day, text)


def listed(printed: str, case, start: int = START, said: str = SAID) -> str:
    """What a command prints in place of a text of the session."""
    return told(printed, case, start) + said


def confirmed(printed: str, case, start: int = START, said: str = SAID) -> str:
    """The same for `delete`. Each time that a person confirms has its offset, and the last of the
    lines above the question says whose clock it is."""
    plan, between, answered = printed.partition("...\n")
    return told(plan, case, start, sure=True) + between + said + told(answered, case, start)


@contextlib.contextmanager
def this_computer():
    """This computer in the invented zone of the session: by the system where that has a zone for
    one program alone, and otherwise by a stand-in for the one function that the clock of a job asks
    for this computer's own."""
    def localtime(seconds):
        summer = 1774749600 <= seconds < 1792890000     # 2026-03-29 02:00 to 2026-10-25 01:00 UTC
        return SimpleNamespace(tm_gmtoff=HOUR if summer else 0)

    with (clocks_that_change() if hasattr(time, "tzset") else
          mock.patch.object(time, "localtime", localtime)):
        yield


class TimesCase(CommandCase):
    """The job `acme` with the computer `laptop`, and beside it a server that runs."""

    maxDiff = None

    def setUp(self):
        with mock.patch.object(store_module.secrets, "token_hex", side_effect=["ab1200000001"]):
            super().setUp()
        self.store._connection.execute("PRAGMA synchronous = OFF")
        # Under its tasks a job says otherwise that no promise of a meeting is looked for. It is
        # written into the records past the command, so that no change is noted.
        with self.store.transaction() as db:
            db.execute("INSERT INTO job_settings VALUES ('acme', 'read_meetings', 'on', 5.0, 1)")
        self.asked = []
        for patch in (mock.patch.object(engines, "_importable", lambda name: True),
                      mock.patch.object(text_engines, "_version", lambda package: "3.10.1"),
                      mock.patch.object(timeline, "frame", self.frame)):
            patch.start()
            self.addCleanup(patch.stop)
        # A command writes a picture into the directory in which it is run.
        self.here = self.tmp / "here"
        self.here.mkdir()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.here)

    def frame(self, store, archive, job, at, clients=None, *_):
        """In the place of the picture of a moment, which needs ffmpeg. It notes the moment, and
        refuses one that no recording holds."""
        timeline.holding(store, job, math.floor(at), clients)
        self.asked.append(at)
        return b"a picture"

    def run_line(self, line: str, answer: str = "n") -> str:
        """What `jobos server LINE` prints, with what it says on stderr behind it. A person who is
        asked types `answer`. Two paragraphs about a deletion that name no time are left out."""
        _, out, err = self.command(*shlex.split(line), keyboard=Keyboard(answer))
        return out.replace(f"{STAYS}\n{LATER}\n", "...\n") + err

    @contextlib.contextmanager
    def zone(self, case, name: str = NOBODYS_ZONE):
        """The job has a time zone, whose clock in the database of this computer is that of a case.
        It is written into the records past the command, so that no change is noted."""
        with self.store.transaction() as db:
            db.execute("INSERT OR REPLACE INTO job_settings VALUES ('acme', 'zone', ?, 5.0, 1)",
                       (name,))
        with zones({NOBODYS_ZONE: zone_file(case)}):
            yield

    def goes_by_the_clock_of_the_job(self, *commands: str, says=listed) -> None:
        """That each of these commands of the session, typed by the clock of the job's zone, prints
        by that clock what stands in the session, and whose clock it is, as `says` has the two. The
        computer has another clock. Where that of the zone changes, it does so in the hour that has
        something of every kind.

        A day is another stretch by another clock, so a line with `--day` is left out. So is one
        that was refused."""
        for name in ("none", "forward at 2:00", "back at 3:00", "west of UTC, back at 2:00"):
            case = CASE[name]
            start = START if case.change is None else (case.change - 1500) // P * P
            self.doCleanups()
            self.setUp()
            self.lay(start)
            with self.zone(case), this_computer():
                for line, printed in session(*commands):
                    if "--day " in line or printed.startswith("jobos: "):
                        continue
                    with self.subTest(case=name, line=line):
                        self.assertEqual(self.run_line(told(line, case, start)),
                                         says(printed, case, start))

    def goes_on_by_this_computers_clock(self, *commands: str) -> None:
        """That each of these commands prints what it printed before the job had a zone, where this
        computer does not know the rules of that, and says so under it."""
        self.lay()
        with self.zone_that_is_not_known(), this_computer():
            for line, printed in session(*commands):
                if printed.startswith("jobos: "):
                    continue
                with self.subTest(line=line):
                    self.assertEqual(self.run_line(line), printed + UNKNOWN)

    @contextlib.contextmanager
    def zone_that_is_not_known(self):
        """The job has a time zone, and what this computer has of a database has others alone."""
        others = {"Nowhere/Town": zone_file(FORWARD)}
        with self.zone(FORWARD), zones(others), package(others):
            yield

    def prints_the_same_for_a_program(self, *lines: str) -> None:
        """That these commands print the same with `--json` whether the job has a zone or none."""
        self.lay()
        for line in lines:
            printed = self.run_line(f"{line} --json")
            with self.subTest(line=line), self.zone(FORWARD):
                self.assertEqual(self.run_line(f"{line} --json"), printed)
                json.loads(printed)
            with self.store.transaction() as db:
                db.execute("DELETE FROM job_settings WHERE name = 'zone'")

    def at(self, moment: float) -> None:
        """The clock of the server from now on."""
        self.now = moment

    def recorded(self, first: int, last: int) -> None:
        """Have pictures of a whole stretch, in recordings of five minutes each."""
        self.at(last + HOUR)
        for start in range(first // P * P, last, P):
            self.deliver(self.client, start, start + P - 1)

    def lay(self, start: int = START) -> None:
        """Everything that the commands print a time of, from two hours before `start` to twelve and
        three quarters after it. An hour of sound has a meeting in its middle, and what else
        belongs to the job lies in that hour too. The clock of the server ends thirteen hours after
        `start`."""
        client = self.client
        self.at(start - 2 * HOUR + 400)
        self.deliver(client, start - 2 * HOUR, start - 2 * HOUR + P - 1)
        self.day(client, start, "qqqqLLLLqqqq")
        for begins, *pictures in (
                (start, (0, ["north.md - Notes", "Booked as found stock."]), (60, "Nothing")),
                (start + P, (0.204, ["A guide - Browser", "What was found"]))):
            self.words(begins, pictures)
        late = start + 45900        # which is midnight in the session
        self.deliver(client, late - 180, late - 1)
        self.deliver(client, late, late + 200)
        self.at(late + 300)
        self.watch.once()
        [self.meeting] = self.store.meetings("acme")
        self.transcript(self.meeting)
        self.notes(start)
        self.chat(start)
        self.at(start + 1300)
        self.store.screen_text.note_state("rapidocr 3.10.1", "It could not read a picture.")
        self.at(start + 2600)
        self.store.job_settings.change("acme", {"person": "Sam Example"}, "command")
        self.at(start + 3500)
        self.delete(start - 2 * HOUR + 10, start - 2 * HOUR + 60)
        self.at(start + 3560)
        self.asks(client, start - HOUR, start - HOUR + 90)
        self.at(start + 13 * HOUR)

    def words(self, start: int, pictures: list) -> None:
        """A recording of five minutes whose pictures show these lines, each from its second on."""
        name = self.deliver(self.client, start, start + P)
        begins = [round(1000 * second) for second, _ in pictures]
        begun = {"client": self.client.id, "name": name,
                 "sha256": self.store.segment(self.client.id, name)["sha256"]}
        self.assertTrue(self.store.screen_text.write(
            begun, ENGINE, size=SIZE,
            chosen=[[at, at, until, 1] for at, until in zip(begins, [*begins[1:], 1000 * P])],
            read=[[at, lines(shows)] for at, (_, shows) in zip(begins, pictures)]))

    def transcript(self, meeting: dict) -> None:
        turns = [{"start": meeting["start"] + second, "end": meeting["start"] + second + 2.5,
                  "side": side, "text": text}
                 for second, side, text in ((1.25, "them", "Good morning."),
                                            (840, "me", "The count is not done."),
                                            (1500.5, "them", "Then on Friday."))]
        files.write_json(transcribe.kept(self.data, "acme", meeting["id"])[0],
                         {"meeting": meeting, "input": meeting["sound"], "turns": turns})
        self.assertTrue(self.store.mark_meeting("acme", meeting["id"], "ready"))

    def notes(self, start: int) -> None:
        identifiers = (f"ab{number:010}" for number in range(1, 4))
        with mock.patch.object(store_module.secrets, "token_hex", lambda _: next(identifiers)):
            self.at(start + 60)
            self.written("fact", "The door code")
            self.at(start + 2800)
            self.written("meeting", "The count", meeting=self.meeting["id"],
                         input=self.meeting["sound"])
            self.at(start + 3000)
            self.written("day", "A day", day="2026-07-01")

    def chat(self, start: int) -> None:
        """A chat with two tasks. The first has a draft that took the place of another one."""
        def message(second, author, text):
            return {**own(0, text), "id": str(1000 * (start + second)), "author": author,
                    "sent": 1000 * (start + second)}

        asks = message(700, "Ben Sample", "Can you send the count?")
        for second, complete, *messages in (
                (720, True, message(120, "User Name", "Good morning."), asks),
                (2400, False, message(2100, "Ben Sample", "By Friday, please."))):
            self.at(start + second)
            self.store.tasks.file("acme", self.client.id, {
                "source": "teams", "since": 1000 * start, "self": ["User Name"], "ok": True,
                "error": "", "detail": "", "seconds": 9.25, "list": [],
                "frames": {"asked": 14, "late": 0, "worst": 0.4, "redraws": 0, "redraw": "x11"},
                "reads": [read(*messages, complete=complete)]})
        for second, text in ((1500, "Tomorrow."), (2500, "It is attached.")):
            self.at(start + second)
            self.store.tasks.draft("acme", 1, text)
