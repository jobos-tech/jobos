"""The server's half of counting what the models of a job's agent take (`jobos.server.usage`): the
table of the records, and how the lines that the agent's plugin leaves in the directory `usage` are
taken in, left alone or set aside.

The plugin is another module's. `leave` writes a line here as the plugin is to write it, and
`TheSeam` holds that helper to each form of a line, so that what the two halves agree on stands in
one place. No line of these tests holds a word of a request or of an answer: their numbers and
names are made up.
"""

import contextlib
import http.client
import itertools
import json
import math
import os
import re
import sqlite3
import stat
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from jobos import files, paths
from jobos.server import run, usage
from jobos.server import store as store_module
from jobos.server.store import Store

NOW = 1_773_484_500.0
"""2026-03-14 10:35:00 UTC, the moment at which a test begins."""

DAY = 86400

KEYS = ("id", "job", "at", "what", "task", "chat", "provider", "model", "ended",
        "new", "cached", "written", "output")
"""The thirteen keys of a line."""

COUNTS = ("new", "cached", "written", "output")

ENDED = ("answered", "sign_in", "limit", "model", "time", "rejected", "error")
"""The seven words for how a request ended."""


def _text(form):
    return lambda value: type(value) is str and re.fullmatch(form, value) is not None


def _count(value):
    return value is None or (type(value) is int and value >= 0)


FORMS = {
    "id": _text(r"[0-9a-f]{32}"),
    "job": _text(r"[a-z0-9][a-z0-9-]{0,62}"),
    "at": lambda value: (type(value) in (int, float) and math.isfinite(value)
                         and round(value, 2) == value),
    "what": _text(r"[a-z_]{1,40}"),
    "task": _text(r"[A-Za-z0-9_.:-]{0,60}"),
    "chat": _text(r"[A-Za-z0-9_.:-]{0,100}"),
    "provider": _text(r"[ -~]{0,100}"),
    "model": _text(r"[ -~]{0,100}"),
    "ended": lambda value: value in ENDED,
    **dict.fromkeys(COUNTS, _count),
}
"""What tells for each key whether a value has the form that a line gives it."""

_drawn = itertools.count(1)


def line(**values):
    """A line of one request, with made-up numbers and names. `values` stand in the place of its
    own, or beside them."""
    return {"id": f"{next(_drawn):032x}", "job": "acme", "at": NOW - 60.25, "what": "chats",
            "task": "", "chat": "20260314_103400_1a2b3c", "provider": "example-api",
            "model": "example-large-1", "ended": "answered", "new": 812, "cached": 6040,
            "written": 128, "output": 96, **values}


def counted(path):
    """One more case in a file whose size is a number: a byte at its end."""
    with open(path, "ab") as file:
        file.write(b".")


def lie(state, content, identifier=None):
    """Have a file of the name of a line lie in the directory `usage` beside the state file, as the
    plugin puts one there: the directory is made for its owner alone where it is missing, and
    never the one above it; the file is written under the name `ID.tmp` for its owner alone and
    then moved to `ID.json`; and the file `waiting` gets one byte more. The identifier."""
    directory = Path(state) / "usage"
    if not directory.is_dir():
        directory.mkdir(mode=0o700)
    identifier = identifier or f"{next(_drawn):032x}"
    temporary = directory / f"{identifier}.tmp"
    handle = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                     | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0), 0o600)
    with os.fdopen(handle, "wb") as out:
        out.write(content)
    os.replace(temporary, directory / f"{identifier}.json")
    counted(directory / "waiting")
    return identifier


def leave(state, **values):
    """Leave the line of one request as the plugin leaves it: one JSON object in UTF-8 with the
    thirteen keys, in the file that `lie` makes. The identifier."""
    wrote = line(**values)
    return lie(state, json.dumps(wrote).encode("utf-8"), wrote["id"])


def row(wrote):
    """A line as the table holds it."""
    return tuple(wrote[key] for key in KEYS)


class Clock:
    """The server's clock, which the test sets."""

    def __init__(self, now=NOW):
        self.now = now

    def __call__(self):
        return self.now


class Ended(BaseException):
    """The process ends here. Nothing of the code under test catches it."""


class Records(unittest.TestCase):
    """The server's records and its state directory in a temporary place, with the jobs `acme` and
    `globex`. The directory `usage` is not there until a line is left in it."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.state = self.root / "state"
        self.state.mkdir()
        self.directory = self.state / "usage"
        self.clock = Clock()
        self.store = self.opened()
        self.store.add_job("acme", "Acme Ltd")
        self.store.add_job("globex")

    def opened(self):
        """The records as one more program opens them, or as the next start of the server does."""
        store = Store(self.root / "data" / "server.db", clock=self.clock)
        self.addCleanup(store.close)
        return store

    def take(self, store=None):
        return (store or self.store).usage.take(self.state)

    def rows(self):
        """The rows of the table as another program finds them in the file, by their identifier."""
        with contextlib.closing(sqlite3.connect(self.store.path)) as raw:
            return raw.execute(f"SELECT {', '.join(KEYS)} FROM usage ORDER BY id").fetchall()

    def lying(self):
        """The names of what lies in the directory, none where it is not there."""
        return sorted(os.listdir(self.directory)) if self.directory.is_dir() else []

    def waiting(self):
        """The number that the file `waiting` is, None where there is no such file."""
        with contextlib.suppress(FileNotFoundError):
            return (self.directory / "waiting").stat().st_size

    def left(self, *lines):
        """Leave these lines, and give them back as the table is to hold them, by their
        identifier."""
        for wrote in lines:
            lie(self.state, json.dumps(wrote).encode("utf-8"), wrote["id"])
        return sorted(map(row, lines))


class Running(unittest.TestCase):
    """A server that `run.serve` started in a home of its own, with the job `acme`. It listens on
    a free loopback port and ends with the test."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(files.patiently, tmp.cleanup)
        self.dirs = paths.prepare(paths.dirs(env={"JOBOS_HOME": tmp.name}))
        with contextlib.closing(Store(run.store_path(self.dirs))) as store:
            store.add_job("acme", "Acme Ltd")

    def serve(self):
        """Start the server. Returns the event that ends it and the thread that it runs in."""
        stop, ready = threading.Event(), threading.Event()
        server = threading.Thread(target=run.serve, args=(self.dirs,), kwargs={
            "listen": "127.0.0.1:0", "stop": stop, "ready": ready})
        server.start()
        self.addCleanup(server.join, 60)
        self.addCleanup(stop.set)
        self.assertTrue(ready.wait(60), "the server did not start")
        return stop, server

    def ask(self, path):
        """Ask the server that runs, with the owner token. The status and the answer."""
        running = files.read_json(self.dirs.state / "server.json")
        connection = http.client.HTTPConnection(running["host"], running["port"], timeout=30)
        try:
            connection.request("GET", path, headers={
                "Authorization": f"Bearer {run.owner_token(self.dirs)}"})
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def rows(self):
        """How many rows the table has, as another program finds them in the file."""
        with contextlib.closing(sqlite3.connect(run.store_path(self.dirs))) as raw:
            return raw.execute("SELECT COUNT(*) FROM usage").fetchone()[0]


class TheSeam(Records):
    """What lies in the directory `usage`, which the plugin writes and the server reads."""

    def test_the_helper_leaves_a_line_as_the_seam_has_it_form_by_form(self):
        nothing = dict.fromkeys(COUNTS)
        left = [leave(self.state),
                leave(self.state, what="daily_pass", task="vision", chat="", provider="",
                      model="", ended="limit", at=1_773_484_440, **nothing),
                leave(self.state, job="globex", what="scheduled", new=0, cached=10 ** 12)]
        self.assertEqual(self.lying(), sorted([*(f"{one}.json" for one in left), "waiting"]),
                         "a line is a file ID.json, and nothing else lies there but `waiting`")
        self.assertEqual(self.waiting(), 3, "a byte for each line")
        if not files.WINDOWS:
            self.assertEqual(stat.S_IMODE(self.directory.stat().st_mode), 0o700)
        for identifier in left:
            path = self.directory / f"{identifier}.json"
            data = path.read_bytes()
            held = json.loads(data.decode("utf-8"))
            with self.subTest(line=held):
                self.assertRegex(identifier, r"\A[0-9a-f]{32}\Z")
                if not files.WINDOWS:
                    self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
                self.assertLessEqual(len(data), 2048)
                self.assertIs(type(held), dict)
                self.assertEqual(sorted(held), sorted(KEYS), "exactly the thirteen keys")
                self.assertEqual(held["id"], identifier, "`id` is the ID of the name")
                for key in KEYS:
                    self.assertTrue(FORMS[key](held[key]), f"{key} has another form")

    def test_the_helper_never_makes_the_directory_above(self):
        with self.assertRaises(FileNotFoundError):
            leave(self.root / "nowhere")
        self.assertFalse((self.root / "nowhere").exists())

    def test_the_server_takes_such_lines_in_as_they_are(self):
        lines = [line(), line(job="globex", what="scheduled", task="vision", ended="time",
                              **dict.fromkeys(COUNTS)),
                 line(what="daily_pass", chat="", provider="", model="", at=1_773_484_440)]
        held = self.left(*lines)
        self.assertEqual(self.take(), 0)
        self.assertEqual(self.rows(), held)
        self.assertEqual([[type(value) for value in one] for one in self.rows()][0],
                         [str, str, float, *[str] * 6, *[int] * 4])
        self.assertEqual((self.lying(), self.waiting()), (["waiting"], 0))


class TheTable(Records):
    def test_the_store_has_the_usage_of_its_file_on_its_own_clock(self):
        self.assertIsInstance(self.store.usage, usage.Usage)
        self.assertIs(self.store.usage.clock, self.clock)

    def test_it_has_a_column_for_each_key_of_a_line_and_an_index_by_job_and_time(self):
        with contextlib.closing(sqlite3.connect(self.store.path)) as raw:
            columns = raw.execute("PRAGMA table_info(usage)").fetchall()
            index = raw.execute("PRAGMA index_info(usage_by_job_at)").fetchall()
        self.assertEqual([name for _, name, *_ in columns], list(KEYS))
        self.assertEqual([name for *_, name in index], ["job", "at"])
        self.assertEqual({name: bool(needed) for _, name, _, needed, *_ in columns},
                         {key: key not in ("id", *COUNTS) for key in KEYS},
                         "a count that is missing is null, and nothing else is")
        self.assertEqual(usage.KEYS, KEYS)

    def test_records_that_an_older_jobos_wrote_get_the_table_when_they_are_opened(self):
        """Without a step of their form: an older JobOS opens them afterward as before."""
        self.store.close()
        with contextlib.closing(sqlite3.connect(self.store.path)) as raw:
            raw.execute("DROP TABLE usage")
            raw.commit()
            held = list(raw.iterdump())
        self.assertFalse([made for made in held if "usage" in made])
        store = self.opened()
        [wrote] = self.left(line())
        self.assertEqual(store.usage.take(self.state), 0)
        self.assertEqual(self.rows(), [wrote])
        store.close()
        with contextlib.closing(sqlite3.connect(self.store.path)) as raw:
            now = list(raw.iterdump())
        self.assertEqual([made for made in held if made not in now], [])
        self.assertIn(f"INSERT INTO \"meta\" VALUES('schema','{store_module.SCHEMA}');", held)

    def test_records_that_have_the_table_are_opened_again_with_what_it_holds(self):
        held = self.left(line(), line(job="globex"))
        self.take()
        self.store.close()
        self.opened()
        self.assertEqual(self.rows(), held)


class WhatWaits(Records):
    """What a reader is given who is to change nothing (`Usage.not_taken`)."""

    def test_the_lines_that_wait_are_read_and_stay(self):
        held = self.left(line(), line(job="globex", **dict.fromkeys(COUNTS)))
        lay = self.lying(), self.waiting()
        found = self.store.usage.not_taken(self.state)
        self.assertEqual(sorted(tuple(one[key] for key in KEYS) for one in found), held)
        self.assertEqual((self.lying(), self.waiting(), self.rows()), (*lay, []))

    def test_what_is_no_line_is_passed_over_and_stays(self):
        lie(self.state, b"no line")
        (self.directory / f"{'e' * 32}.json").mkdir()
        [held] = self.left(line())
        lay = self.lying()
        with self.assertNoLogs("jobos.server"):
            [found] = self.store.usage.not_taken(self.state)
        self.assertEqual(tuple(found.values()), held)
        self.assertEqual(self.lying(), lay)

    def test_a_line_that_is_taken_in_meanwhile_is_passed_over(self):
        self.left(line())
        names = usage._lines(self.directory)
        self.take()
        with mock.patch.object(usage, "_lines", return_value=names):
            self.assertEqual(self.store.usage.not_taken(self.state), [])

    def test_there_are_none_where_nobody_knows_the_directory_or_there_is_none(self):
        for state in (None, self.state):
            self.assertEqual(self.store.usage.not_taken(state), [])


class TakingIn(Records):
    """One look."""

    def test_a_look_takes_the_lines_in_and_removes_their_files(self):
        held = self.left(line(), line(job="globex"), line(ended="error", **dict.fromkeys(COUNTS)))
        self.assertEqual(self.waiting(), 3)
        self.assertEqual(self.take(), 0, "nothing waits any more")
        self.assertEqual(self.rows(), held)
        self.assertEqual((self.lying(), self.waiting()), (["waiting"], 0))

    def test_a_line_that_is_taken_in_twice_is_one(self):
        """Its file is still there after the commit, and the look after that finds it again."""
        wrote = line()
        [held] = self.left(wrote)
        with mock.patch.object(usage.files, "remove") as removed:
            self.take()
        self.assertEqual(removed.call_count, 1)
        self.assertEqual((self.rows(), self.lying()), ([held], [f"{wrote['id']}.json", "waiting"]))
        self.assertEqual(self.take(), 0)
        self.assertEqual((self.rows(), self.lying()), ([held], ["waiting"]))
        self.left({**wrote, "new": 1})
        self.assertEqual(self.take(), 0)
        self.assertEqual((self.rows(), self.lying()), ([held], ["waiting"]),
                         "the line that came first is the one that is kept")

    def test_a_server_and_a_command_that_take_in_at_once_count_each_line_once(self):
        """Each of the two has the records open by itself. Both have found the same files before
        either reads one, and both have written their rows before either removes a file."""
        held = self.left(*(line() for _ in range(7)))
        found, written = threading.Barrier(2), threading.Barrier(2)
        reads, removes, met = usage._read, files.remove, threading.local()

        def meet(barrier, name):
            if not getattr(met, name, False):
                setattr(met, name, True)
                barrier.wait(30)

        def read(path):
            meet(found, "found")
            return reads(path)

        def remove(path):
            meet(written, "written")
            return removes(path)

        answers = []

        def look(store):
            try:
                answers.append(store.usage.take(self.state))
            except BaseException as error:      # a barrier that broke is one as well
                answers.append(error)

        looking = [threading.Thread(target=look, args=(store,))
                   for store in (self.store, self.opened())]
        with mock.patch.object(usage, "_read", read), \
                mock.patch.object(usage.files, "remove", remove):
            for thread in looking:
                thread.start()
            for thread in looking:
                thread.join(60)
        self.assertEqual(answers, [0, 0])
        self.assertEqual((self.rows(), self.lying(), self.waiting()), (held, ["waiting"], 0))

    def test_a_server_that_ends_in_the_middle_of_a_look_loses_and_doubles_nothing(self):
        held = self.left(*(line() for _ in range(5)))
        names = self.lying()

        def second_time(does):
            """What does a thing once, and ends the process when it is asked again."""
            def stand_in(path, asked=[]):
                asked.append(path)
                if len(asked) > 1:
                    raise Ended()
                return does(path)
            return stand_in

        with mock.patch.object(usage, "_read", second_time(usage._read)), \
                self.assertRaises(Ended):
            self.take()
        self.assertEqual((self.rows(), self.lying()), ([], names), "it ended while it read")
        with mock.patch.object(usage.files, "remove", second_time(files.remove)), \
                self.assertRaises(Ended):
            self.take()
        self.assertEqual(self.rows(), held, "it ended after it had written its rows")
        self.assertEqual(self.lying(), names[1:], "and before their files were gone")
        self.assertEqual(self.take(self.opened()), 0, "the next start")
        self.assertEqual((self.rows(), self.lying(), self.waiting()), (held, ["waiting"], 0))

    def test_a_backlog_is_taken_in_over_several_looks_of_200_lines_each(self):
        held = self.left(*(line() for _ in range(450)))
        for waits in (250, 50, 0):
            self.assertEqual(self.take(), waits)
            self.assertEqual((len(self.rows()), self.waiting()), (450 - waits, waits))
            self.assertEqual(len(self.lying()), waits + 1)
        self.assertEqual(self.rows(), held)
        self.assertEqual(usage.LOOK, 200)

    def test_a_line_with_a_key_that_is_not_known_is_taken_in_without_it(self):
        wrote = line()
        self.left({**wrote, "later": "a key of a later plugin", "cost": 0.5, "more": [1, {}]})
        self.assertEqual(self.take(), 0)
        self.assertEqual((self.rows(), self.lying()), ([row(wrote)], ["waiting"]))

    def test_a_file_that_is_gone_when_it_is_opened_or_removed_is_no_error(self):
        """Another reader took it in."""
        reads, removes = usage._read, files.remove

        def opened_too_late(path):
            os.unlink(path)
            return reads(path)

        def removed_too_late(path):
            os.unlink(path)
            return removes(path)

        self.left(line())
        with mock.patch.object(usage, "_read", opened_too_late), \
                self.assertNoLogs("jobos.server", "WARNING"):
            self.assertEqual(self.take(), 0)
        self.assertEqual((self.rows(), self.lying(), self.waiting()), ([], ["waiting"], 0))
        [held] = self.left(line())
        with mock.patch.object(usage.files, "remove", removed_too_late):
            self.assertEqual(self.take(), 0)
        self.assertEqual((self.rows(), self.lying(), self.waiting()), ([held], ["waiting"], 0))

    def test_rows_that_cannot_be_written_leave_every_file_and_the_records_in_use(self):
        held = self.left(line(), line())
        names = self.lying()
        with mock.patch.object(usage, "_INSERT", "INSERT INTO nowhere VALUES (?)"), \
                self.assertRaises(sqlite3.OperationalError):
            self.take()
        self.assertEqual((self.rows(), self.lying()), ([], names))
        self.store.add_job("later")     # the connection was not left within a transaction
        self.assertEqual(self.take(), 0)
        self.assertEqual((self.rows(), self.lying()), (held, ["waiting"]))

    def test_a_look_without_a_line_writes_nothing_into_the_records(self):
        """A question makes a look each time, and most find nothing."""
        self.directory.mkdir()
        with mock.patch.object(usage.Usage, "_write", side_effect=AssertionError("it wrote")):
            self.assertEqual(self.take(), 0)
            lie(self.state, b"no line")
            with self.assertLogs("jobos.server", "WARNING"):
                self.assertEqual(self.take(), 0)


class Waiting(Records):
    """The file `waiting`, whose size the plugin reads in place of a look through the directory."""

    def test_where_the_directory_is_missing_nothing_waits_and_nothing_is_made(self):
        self.assertEqual(self.take(), 0)
        self.assertEqual(os.listdir(self.state), [])
        self.assertEqual(self.rows(), [])

    def test_where_it_is_empty_no_file_is_made(self):
        self.directory.mkdir()
        self.assertEqual(self.take(), 0)
        self.assertEqual(self.lying(), [])

    def test_its_size_becomes_the_number_of_lines_that_the_look_left(self):
        self.left(*(line() for _ in range(203)))
        for _ in range(40):
            counted(self.directory / "waiting")     # of lines that an earlier look took in
        self.assertEqual(self.take(), 3)
        self.assertEqual(self.waiting(), 3)
        self.assertEqual(self.take(), 0)
        self.assertEqual(self.waiting(), 0)

    def test_it_is_made_where_it_is_missing_and_lines_lie_there(self):
        self.left(*(line() for _ in range(201)))
        os.unlink(self.directory / "waiting")
        self.assertEqual(self.take(), 1)
        self.assertEqual(self.waiting(), 1)
        if not files.WINDOWS:
            mode = stat.S_IMODE((self.directory / "waiting").stat().st_mode)
            self.assertEqual(mode & 0o077, 0, "it is for its owner alone")

    def test_a_file_that_is_left_alone_counts_in_the_size_and_not_among_what_waits(self):
        """The size is the number of files of the name of a line that lie there. The plugin holds
        its bound against it, and such a file is no line that a later look takes in."""
        (self.directory / f"{'d' * 32}.json").mkdir(parents=True)
        self.left(line())
        with self.assertLogs("jobos.server", "WARNING"):
            self.assertEqual(self.take(), 0)
        self.assertEqual((self.waiting(), len(self.rows())), (1, 1))

    @unittest.skipUnless(hasattr(os, "symlink") and not files.WINDOWS,
                         "a link cannot be made by every account of this system")
    def test_a_link_in_its_place_is_not_followed(self):
        self.directory.mkdir()
        elsewhere = self.root / "elsewhere"
        elsewhere.write_bytes(b"what another file holds")
        os.symlink(elsewhere, self.directory / "waiting")
        self.left(*(line() for _ in range(201)))
        self.assertEqual(elsewhere.stat().st_size, 23 + 201, "the helper is not what is tried")
        self.assertEqual(self.take(), 1)
        self.assertEqual(elsewhere.stat().st_size, 23 + 201)


class LeftAlone(Records):
    """What has not the name of a line, and what has it and is no file of this account."""

    def setUp(self):
        super().setUp()
        self.directory.mkdir()
        self.name = f"{'a' * 32}.json"

    def left_alone(self, why):
        """That a look leaves what lies under `self.name`, takes in the line beside it, and names
        the one in the log with this reason."""
        [held] = self.left(line())
        with self.assertLogs("jobos.server", "WARNING") as logged:
            self.assertEqual(self.take(), 0, "what is left alone does not wait")
        self.assertEqual([(record.levelname, record.getMessage()) for record in logged.records],
                         [("WARNING", f"{self.name} in {self.directory} is left as it is: {why}")])
        self.assertIn(held, self.rows())
        self.assertIn(self.name, self.lying())
        self.assertNotIn(f"{held[0]}.json", self.lying())

    def test_a_foreign_name_a_link_a_directory_and_another_accounts_file_are_left_alone(self):
        """The foreign names and the directory, which every system has. The link, the pipe and the
        file of another account have tests of their own below."""
        digits = "0123456789abcdef" * 2
        # Two names that differ by their capitals alone are one file on some systems.
        foreign = ["README", f"{digits}.JSON", f"{digits[::-1].upper()}.json", f"{digits}0.json",
                   f"{digits[:-1]}.json", f"{digits}.json.bak", f".{digits}.json",
                   f"{digits[:-1]}g.json", f"{digits}.jsonl", f"{digits}json", f"{digits}xjson",
                   f"{digits}.json\n" if not files.WINDOWS else "more", "dropped",
                   "unattributed", f"{digits}.tmp", f"{digits}.odd"]
        content = json.dumps(line(id=digits)).encode("utf-8")
        for name in foreign:
            (self.directory / name).write_bytes(content)
        (self.directory / self.name).mkdir()
        (self.directory / self.name / "inside").write_bytes(content)
        with mock.patch.object(usage, "_read", wraps=usage._read) as read:
            # Windows opens no directory, and so does not get to see what kind of thing it is.
            self.left_alone("it cannot be opened" if files.WINDOWS else "it is no file")
        self.assertEqual(sorted(Path(call.args[0]).name for call in read.call_args_list
                                if Path(call.args[0]).name in (*foreign, "waiting")), [],
                         "a foreign name is not opened")
        self.assertEqual(self.lying(), sorted([*foreign, self.name, "waiting"]))
        for name in foreign:
            self.assertEqual((self.directory / name).read_bytes(), content, name)
        self.assertEqual(os.listdir(self.directory / self.name), ["inside"])
        self.assertEqual(len(self.rows()), 1)

    def test_a_link_of_the_name_of_a_line_is_left_alone(self):
        target = self.root / "elsewhere.json"
        target.write_bytes(json.dumps(line(id="a" * 32)).encode("utf-8"))
        try:
            os.symlink(target, self.directory / self.name)
        except (OSError, NotImplementedError, AttributeError):
            self.skipTest("this account cannot make a link here")
        if not hasattr(os, "O_NOFOLLOW"):
            self.skipTest("this system opens no file without following a link")
        self.left_alone("it is a link")
        self.assertTrue(os.path.islink(self.directory / self.name))
        self.assertTrue(target.exists())

    def test_a_link_to_nothing_is_left_alone_where_the_system_follows_links(self):
        """Such a system finds no file to open there, and the link stays in the directory. Taken
        for a line that another reader took in, it would wait at every look."""
        try:
            os.symlink(self.root / "nowhere.json", self.directory / self.name)
        except (OSError, NotImplementedError, AttributeError):
            self.skipTest("this account cannot make a link here")
        with mock.patch.object(usage, "_NOT_A_LINK", 0):
            self.left_alone("it is a link to nothing")
            self.assertEqual(self.take(), 0)
        self.assertTrue(os.path.islink(self.directory / self.name))

    @unittest.skipUnless(hasattr(os, "mkfifo"), "this system has no pipe with a name")
    def test_a_pipe_of_the_name_of_a_line_is_left_alone_and_holds_no_look_up(self):
        """A program that opens a pipe to read waits for one that writes into it."""
        os.mkfifo(self.directory / self.name)
        failed = []

        def look():
            try:
                self.left_alone("it is no file")
            except BaseException as error:      # a failed assertion is one
                failed.append(error)

        looking = threading.Thread(target=look, daemon=True)
        looking.start()
        looking.join(20)
        waited = looking.is_alive()
        if waited:
            with open(self.directory / self.name, "wb"):    # so that the look ends
                looking.join(20)
        self.assertFalse(waited, "the look waited for somebody to write into the pipe")
        self.assertEqual(failed, [])

    @unittest.skipUnless(hasattr(os, "geteuid"), "this system has no number for an account")
    def test_a_file_of_another_account_is_left_alone(self):
        """The server runs under another account here than the one that wrote the file."""
        [held] = self.left(line(id="a" * 32))
        with mock.patch.object(usage.os, "geteuid", return_value=os.geteuid() + 1), \
                self.assertLogs("jobos.server", "WARNING") as logged:
            self.assertEqual(self.take(), 0)
        self.assertEqual([record.getMessage() for record in logged.records], [
            f"{self.name} in {self.directory} is left as it is: it is a file of another account"])
        self.assertEqual((self.rows(), self.lying()), ([], [self.name, "waiting"]))
        self.assertEqual(self.take(self.opened()), 0, "the account that wrote it takes it in")
        self.assertEqual((self.rows(), self.lying()), ([held], ["waiting"]))

    @unittest.skipIf(files.WINDOWS or not hasattr(os, "geteuid") or os.geteuid() == 0,
                     "a mode keeps this account from no file here")
    def test_a_file_that_this_account_may_not_open_is_left_alone(self):
        self.left(line(id="a" * 32))
        os.chmod(self.directory / self.name, 0)
        self.left_alone("it cannot be opened")

    def test_what_is_left_alone_is_named_once_in_the_log_of_each_start(self):
        (self.directory / self.name).mkdir()
        why = "it cannot be opened" if files.WINDOWS else "it is no file"
        self.left_alone(why)
        with self.assertNoLogs("jobos.server", "WARNING"), \
                mock.patch.object(usage, "_read", wraps=usage._read) as read:
            self.assertEqual(self.take(), 0)
            self.left(line())
            self.assertEqual(self.take(), 0)
        self.assertEqual(read.call_count, 1, "what was left alone is not opened again")
        self.store = self.opened()      # the next start
        self.left_alone(why)
        self.assertEqual(len(self.rows()), 3)

    def test_what_is_left_alone_takes_no_place_in_a_later_look(self):
        """As many as a look takes in, all of them before the one line by their names."""
        for number in range(usage.LOOK):
            (self.directory / f"{number:032x}.json").mkdir()
        [held] = self.left(line(id="f" * 32))
        with self.assertLogs("jobos.server", "WARNING") as logged:
            self.assertEqual(self.take(), 1, "the line waits for the next look")
        self.assertEqual(len(logged.records), usage.LOOK)
        self.assertEqual(self.take(), 0)
        self.assertEqual((self.rows(), self.waiting()), ([held], usage.LOOK))

    def test_a_file_that_cannot_be_read_is_left_alone(self):
        self.left(line(id="a" * 32))
        reads = os.read

        def read(handle, most):
            if os.path.samestat(os.fstat(handle), os.stat(self.directory / self.name)):
                raise OSError(5, "the disk failed")
            return reads(handle, most)

        with mock.patch.object(usage.os, "read", read):
            self.left_alone("it cannot be read")


class SetAside(Records):
    """A file that has the name of a line and is none."""

    def cases(self):
        """What is no line, each with the words of the log for it: its content, or the values that
        such a line has in the place of those of a line."""
        long = json.dumps(line()).encode("utf-8")
        yield "it is longer than 2,048 bytes", long + b" " * (2049 - len(long))
        for content in (b"", b"no json", b"[1, 2]", b'"a text"',
                        b"null", b"7", b"\xff\xfe{}", b"[" * 2048, b"{" * 2048,
                        json.dumps(line()).encode("utf-16")):
            yield "it is no JSON object", content
        for key in KEYS:
            wrote = line()
            del wrote[key]
            yield f"it lacks the key {key}", json.dumps(wrote).encode("utf-8")
        for other in ("f" * 32, "", None, 7, ["f" * 32]):
            yield "its id is not that of its name", {"id": other}
        for job in ("nowhere", "Acme", "acme ", "", None, 7, ["acme"], {"acme": 1}):
            yield "its job is not there", {"job": job}
        for key in COUNTS:
            for count in (-1, 10 ** 12 + 1, 10 ** 30, -10 ** 30, 1.0, 0.5, "5", True, False, [1],
                          {}, ""):
                yield (f"its count {key} is neither null nor a whole number from 0 to a million "
                       "million"), {key: count}
        for at in ("2026-03-14T10:34:00", None, True, [NOW], math.nan, math.inf, -math.inf,
                   NOW + DAY + 0.5, int(NOW) + DAY + 1, 10 ** 400, -10 ** 400, "", {}):
            yield "its time is no finite number or lies more than a day ahead", {"at": at}
        texts = {"what": ("", "Chats", "a" * 41, "chat's", "daily pass", "chats\n"),
                 "task": ("a" * 61, "vi sion", "caf\u00e9", "a\n"),
                 "chat": ("a" * 101, "a b", "a/b", "a\n"),
                 "provider": ("a" * 101, "caf\u00e9", "a\nb", "a\x7f", "a\tb"),
                 "model": ("a" * 101, "caf\u00e9", "a\nb", "a\x7f", "a\x1b[2J"),
                 "ended": ("", "done", "Answered", "answered ", "limit\n")}
        for key, wrong in texts.items():
            for text in (*wrong, None, 7, ["chats"], {}, True):
                yield f"its {key} has another form", {key: text}

    def test_a_file_that_is_no_line_is_set_aside_and_the_log_names_it_without_its_content(self):
        """Each case of what is set aside, all of them in one look beside a line. The log has
        the name of each and which rule it broke, word for word, so nothing of what it held."""
        expected, held = {}, {}
        for words, wrong in self.cases():
            content = wrong if isinstance(wrong, bytes) else None
            if content is None:
                wrote = line(**wrong)
                content = json.dumps(wrote).encode("utf-8")
                name = wrote["id"] if "id" not in wrong else None
            else:
                name = None
            identifier = lie(self.state, content, name)
            expected[identifier], held[f"{identifier}.odd"] = words, content
        self.assertLess(len(expected), usage.LOOK)
        [taken] = self.left(line())
        with self.assertLogs("jobos.server", "DEBUG") as logged:
            self.assertEqual(self.take(), 0)
        self.assertEqual(self.rows(), [taken])
        self.assertEqual(self.lying(), sorted([*held, "waiting"]))
        self.assertEqual(self.waiting(), 0)
        for name, content in held.items():
            self.assertEqual((self.directory / name).read_bytes(), content, name)
        self.assertEqual(
            sorted(record.getMessage() for record in logged.records),
            sorted(f"{identifier}.json in {self.directory} is no line of a request and was set "
                   f"aside as {identifier}.odd: {words}" for identifier, words in expected.items()))
        self.assertEqual({record.levelname for record in logged.records}, {"WARNING"})
        with mock.patch.object(usage, "_read", side_effect=AssertionError("it was read again")), \
                self.assertNoLogs("jobos.server", "WARNING"):
            self.assertEqual(self.take(), 0)

    def test_what_is_as_long_as_large_or_as_late_as_a_line_may_be_is_taken_in(self):
        """The other side of each bound."""
        long = line()
        padded = json.dumps(long).encode("utf-8")
        lie(self.state, padded + b"\n" * (2048 - len(padded)), long["id"])
        printable = "".join(map(chr, range(0x20, 0x7f)))
        lines = [line(new=0, cached=10 ** 12, written=0, output=10 ** 12),
                 line(at=NOW + DAY), line(at=int(NOW) + DAY), line(at=0), line(at=-5.5),
                 line(what="a" * 40, task="A" * 60, chat="a" * 100, provider=printable,
                      model=printable[::-1]),
                 line(what="_", task="a.b:c-d_9", chat="A.b:c-d_9", provider=" ", model="~"),
                 *(line(ended=word) for word in ENDED)]
        held = sorted([row(long), *self.left(*lines)])
        with self.assertNoLogs("jobos.server", "WARNING"):
            self.assertEqual(self.take(), 0)
        self.assertEqual((self.rows(), self.lying()), (held, ["waiting"]))
        self.assertEqual(tuple(usage.ENDED), ENDED)

    def test_a_file_that_cannot_be_set_aside_is_left_alone(self):
        """It would be read at every look otherwise, and named in the log each time."""
        identifier = lie(self.state, b"no line")
        with mock.patch.object(usage.os, "replace", side_effect=PermissionError(13, "refused")), \
                mock.patch.object(usage.files, "PATIENCE", 1), \
                self.assertLogs("jobos.server", "WARNING") as logged:
            self.assertEqual(self.take(), 0)
            self.assertEqual(self.take(), 0)
        self.assertEqual([record.getMessage() for record in logged.records], [
            f"{identifier}.json in {self.directory} is left as it is: it is no line of a request "
            "and cannot be set aside"])
        self.assertEqual((self.lying(), self.waiting()), ([f"{identifier}.json", "waiting"], 1))

    def test_a_file_that_another_reader_sets_aside_meanwhile_is_no_error(self):
        identifier = lie(self.state, b"no line")
        replaces = os.replace

        def too_late(source, target):
            replaces(source, target)
            return replaces(source, target)

        with mock.patch.object(usage.os, "replace", too_late), \
                self.assertNoLogs("jobos.server", "WARNING"):
            self.assertEqual(self.take(), 0)
        self.assertEqual(self.lying(), [f"{identifier}.odd", "waiting"])

    def test_a_line_that_was_taken_in_and_cannot_be_removed_is_left_alone(self):
        """It is one row however often it is taken in, and a look does not come back for it."""
        wrote = line()
        [held] = self.left(wrote)
        with mock.patch.object(usage.files, "remove", side_effect=PermissionError(13, "refused")), \
                self.assertLogs("jobos.server", "WARNING") as logged:
            self.assertEqual(self.take(), 0)
            self.assertEqual(self.take(), 0)
        self.assertEqual([record.getMessage() for record in logged.records], [
            f"{wrote['id']}.json in {self.directory} is left as it is: it was taken in and "
            "cannot be removed"])
        self.assertEqual(self.rows(), [held])


if __name__ == "__main__":
    unittest.main()
