"""The number that each recording gets when the server takes it, its arrival: how it is given,
how the records are asked with it, what a file of an earlier JobOS gets, and the owner's
address that takes one."""

import sqlite3
import tempfile
import unittest
from pathlib import Path

from jobos import ring
from jobos.server import app
from jobos.server.store import Store
from tests import test_server_app as listener
from tests.test_server_store import SCHEMA_1

T0 = 1773483300  # 2026-03-14 10:15:00 UTC, the start of a period
OWNER = listener.OWNER

SCHEMA_2 = """
CREATE TABLE meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE jobs (
    slug       TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE clients (
    id         TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    system     TEXT NOT NULL,
    job        TEXT NOT NULL REFERENCES jobs(slug),
    token_hash TEXT NOT NULL UNIQUE,
    created_at REAL NOT NULL,
    seen_at    REAL,
    status     TEXT,
    revoked_at REAL,
    left_at    REAL
);
CREATE TABLE pairings (
    code_hash  TEXT PRIMARY KEY,
    job        TEXT NOT NULL REFERENCES jobs(slug),
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    used_at    REAL
);
CREATE TABLE segments (
    client      TEXT NOT NULL REFERENCES clients(id),
    name        TEXT NOT NULL,
    job         TEXT NOT NULL REFERENCES jobs(slug),
    track       TEXT NOT NULL,
    start       INTEGER NOT NULL,
    bytes       INTEGER NOT NULL,
    sha256      TEXT NOT NULL,
    received_at REAL NOT NULL,
    ended       INTEGER,
    pruned_at   REAL,
    PRIMARY KEY (client, name)
);
CREATE INDEX segments_by_job_start ON segments (job, start);
CREATE TABLE sound (
    client      TEXT NOT NULL REFERENCES clients(id),
    name        TEXT NOT NULL,
    job         TEXT NOT NULL REFERENCES jobs(slug),
    start       INTEGER NOT NULL,
    sha256      TEXT NOT NULL,
    far         INTEGER,
    near        INTEGER,
    seconds     REAL,
    taken       INTEGER NOT NULL DEFAULT 0,
    measured_at REAL NOT NULL,
    PRIMARY KEY (client, name)
);
CREATE INDEX sound_by_client_start ON sound (client, start);
CREATE TABLE meetings (
    job        TEXT NOT NULL REFERENCES jobs(slug),
    id         TEXT NOT NULL,
    client     TEXT NOT NULL REFERENCES clients(id),
    start      INTEGER NOT NULL,
    "end"      INTEGER NOT NULL,
    sound      TEXT NOT NULL,
    state      TEXT NOT NULL,
    reason     TEXT,
    changed_at REAL NOT NULL,
    PRIMARY KEY (job, id)
);
CREATE INDEX meetings_by_client_start ON meetings (client, start);
INSERT INTO meta (key, value) VALUES ('schema', '2');
"""
"""What made a file of schema 2, the last one without arrivals, for the files that exist."""

OLD_WRITE = ("INSERT INTO segments "
             "(client, name, job, track, start, bytes, sha256, received_at, ended) "
             "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
             "ON CONFLICT (client, name) DO UPDATE SET job = excluded.job, "
             "bytes = excluded.bytes, sha256 = excluded.sha256, "
             "received_at = excluded.received_at, ended = excluded.ended, "
             "pruned_at = NULL")
"""How a server of schema 2 records a segment."""


class Clock:
    def __init__(self, now=1_000_000.0):
        self.now = now

    def __call__(self):
        return self.now


class Standing:
    """Stands around the connection of a `Store` and runs its statements. It keeps them, and
    calls `before` ahead of each."""

    def __init__(self, connection, before=lambda: None):
        self.connection, self.before = connection, before
        self.ran = []

    def execute(self, statement, *values):
        self.before()
        self.ran.append((statement, *values))
        return self.connection.execute(statement, *values)

    def close(self):
        self.connection.close()


class Case(unittest.TestCase):
    """Records in a temporary place, with a clock that stands still unless a test moves it.
    The jobs `acme` and `globex` have a paired computer each."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "server.db"
        self.clock = Clock()
        self.store = self.open()
        self.store.add_job("acme")
        self.store.add_job("globex")
        self.laptop = self.store.pair(self.store.invite("acme"), "laptop", "linux")[0]
        self.tower = self.store.pair(self.store.invite("globex"), "tower", "windows")[0]

    def open(self):
        store = Store(self.path, clock=self.clock)
        self.addCleanup(store.close)
        return store

    def put(self, client, start, track="v", **more):
        """Record one segment, as the server does with a delivery. Returns its name."""
        name = ring.segment_name(track, start)
        given = {"size": 10, "sha256": "0" * 64} | more
        self.store.record_segment(client.id, client.job, name, track, start, **given)
        return name

    def arrival(self, client, name):
        return self.store.segment(client.id, name)["arrival"]


class Numbers(Case):
    """The number is given by the records file and by nothing else: not by a clock, and not
    by the rows that happen to be there."""

    def test_each_recording_gets_a_larger_number_than_every_one_before_it(self):
        """All of them within one moment of the clock, and of two jobs."""
        names = [self.put(self.laptop, T0 + 300), self.put(self.laptop, T0)]
        other = self.put(self.tower, T0)
        numbers = [self.arrival(self.laptop, name) for name in names]
        numbers.append(self.arrival(self.tower, other))
        self.assertEqual(numbers, [1, 2, 3])
        self.assertEqual({found["received_at"] for found in self.store.arrived(0, 9)},
                         {self.clock.now})

    def test_a_second_upload_of_a_name_gets_a_number_of_its_own(self):
        first, second = self.put(self.laptop, T0), self.put(self.laptop, T0 + 300)
        self.put(self.laptop, T0, sha256="1" * 64)
        self.assertEqual([(found["name"], found["arrival"]) for found in
                          self.store.arrived(0, 9)], [(second, 2), (first, 3)])
        self.assertEqual([found["name"] for found in self.store.segments("acme")],
                         [first, second], "in the order of time it is where it was")

    def test_a_clock_that_is_set_back_sets_no_number_back(self):
        first = self.put(self.laptop, T0)
        self.clock.now -= 3600
        second = self.put(self.laptop, T0 + 300)
        self.assertLess(self.arrival(self.laptop, first), self.arrival(self.laptop, second))

    def test_the_number_of_a_row_that_is_gone_is_not_given_again(self):
        """A program that has worked through that number would never ask for the recording
        that got it a second time."""
        self.put(self.laptop, T0)
        self.put(self.laptop, T0 + 300)
        raw = sqlite3.connect(self.path)
        raw.execute("DELETE FROM segments")
        raw.commit()
        raw.close()
        self.assertEqual(self.arrival(self.laptop, self.put(self.laptop, T0 + 600)), 3)
        self.store = self.open()
        self.assertEqual(self.arrival(self.laptop, self.put(self.laptop, T0 + 900)), 4)

    def test_a_deleted_file_leaves_the_number_of_its_row(self):
        name = self.put(self.laptop, T0)
        self.put(self.laptop, T0 + 300)
        self.store.mark_pruned(self.store.segment(self.laptop.id, name))
        row = self.store.segment(self.laptop.id, name)
        self.assertEqual((row["arrival"], row["pruned_at"]), (1, self.clock.now))

    def test_the_number_is_given_in_the_write_that_writes_the_row(self):
        """So no other program can record between the two. If one could, its larger number
        might be there before the smaller one is, and whoever asked at that moment would go
        on from the larger and never be given the other row."""
        other = sqlite3.connect(self.path, timeout=0, isolation_level=None)
        self.addCleanup(other.close)
        free = []

        def ask():
            try:
                other.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError:
                free.append(False)
            else:
                other.execute("ROLLBACK")
                free.append(True)

        self.store._connection = standing = Standing(self.store._connection, before=ask)
        self.put(self.laptop, T0)
        wrote = [place for place, (statement, *_) in enumerate(standing.ran)
                 if statement.startswith("INSERT INTO segments")]
        self.assertEqual(len(wrote), 1, standing.ran)
        self.assertEqual(free[:wrote[0] + 1], [True] + [False] * wrote[0],
                         "another program can write before the first statement alone")
        self.assertGreater(wrote[0], 1, "the number is asked for before the row is written")


class Asking(Case):
    """`Store.arrived`: what is new since a number."""

    def setUp(self):
        super().setUp()
        # Recorded in another order than they arrive in.
        self.names = [self.put(self.laptop, T0 + 600), self.put(self.laptop, T0, "a"),
                      self.put(self.tower, T0 + 300), self.put(self.laptop, T0)]

    def numbers(self, *asked, **narrowed):
        return [found["arrival"] for found in self.store.arrived(*asked, **narrowed)]

    def test_the_recordings_above_a_number_come_with_the_oldest_arrival_first(self):
        self.assertEqual(self.numbers(0, 9), [1, 2, 3, 4])
        self.assertEqual([found["name"] for found in self.store.arrived(0, 9)], self.names)
        self.assertEqual(self.numbers(2, 9), [3, 4], "above the number, and not from it on")
        self.assertEqual(self.numbers(4, 9), [])

    def test_at_most_as_many_come_as_are_asked_for(self):
        self.assertEqual(self.numbers(0, 2), [1, 2])
        self.assertEqual(self.numbers(2, 1), [3])

    def test_they_are_those_of_every_job_or_of_one(self):
        self.assertEqual(self.numbers(0, 9, "acme"), [1, 2, 4])
        self.assertEqual(self.numbers(0, 9, "globex"), [3])
        self.assertEqual(self.numbers(1, 1, "acme"), [2], "counted among the job's own")

    def test_a_track_narrows_them_as_it_narrows_the_list_by_time(self):
        self.assertEqual(self.numbers(0, 9, "acme", "a"), [2])
        self.assertEqual(self.numbers(0, 2, "acme", "v"), [1, 4])
        self.assertEqual(self.numbers(0, 9, track="v"), [1, 3, 4])

    def test_a_row_is_the_one_that_the_list_by_time_gives(self):
        self.store.mark_pruned(self.store.segment(self.laptop.id, self.names[0]))
        by_time = {found["name"]: found for found in self.store.segments("acme")}
        arrived = {found["name"]: found for found in self.store.arrived(0, 9, "acme")}
        self.assertEqual(arrived, by_time)
        self.assertEqual(len(arrived), 3)
        self.assertLessEqual({"client", "name", "job", "track", "start", "bytes", "sha256",
                              "received_at", "ended", "pruned_at", "arrival"},
                             set(arrived[self.names[0]]))

    def test_a_question_reads_no_further_than_its_answer(self):
        """A program asks again and again. So the rows are read in the order of an index
        from the number on, and neither all of them nor all of a job's are read and sorted
        for a question that finds nothing new."""
        self.store._connection = standing = Standing(self.store._connection)
        for asked, index in (((3, 9), r"segments_by_arrival \(arrival>\?\)"),
                             ((3, 9, None, "v"), r"segments_by_arrival \(arrival>\?\)"),
                             ((3, 9, "acme"), r"segments_by_job_arrival \(job=\? AND arrival>\?\)"),
                             ((3, 9, "acme", "v"),
                              r"segments_by_job_arrival \(job=\? AND arrival>\?\)")):
            with self.subTest(asked=asked):
                standing.ran.clear()
                self.store.arrived(*asked)
                [(question, values)] = standing.ran
                plan = [row["detail"] for row in standing.connection.execute(
                    "EXPLAIN QUERY PLAN " + question, values)]
                self.assertEqual(len(plan), 1, plan)
                self.assertRegex(plan[0], rf"\ASEARCH segments USING INDEX {index}\Z")


class Older(unittest.TestCase):
    """A file that an earlier JobOS made gets the numbers when this one opens it."""

    ONE, TWO = "c_0000000000aa", "c_0000000000bb"

    ROWS = (
        # client, start, received_at: written in this order, which is not the one wanted.
        (TWO, T0, 500.0),
        (ONE, T0 + 600, 900.0),
        (ONE, T0 + 300, 500.0),
        (TWO, T0 + 300, 400.0),
        (ONE, T0, 500.0),
    )
    NUMBERED = [(TWO, T0 + 300), (ONE, T0), (ONE, T0 + 300), (TWO, T0), (ONE, T0 + 600)]
    """In the order of `received_at`, then of the client, then of the name."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "server.db"

    def make(self, schema, rows=ROWS):
        """The file as an earlier JobOS left it: made by `schema`, with these rows."""
        self.path.unlink(missing_ok=True)
        raw = sqlite3.connect(self.path)
        raw.execute("PRAGMA journal_mode = WAL")
        raw.executescript(schema)
        raw.execute("INSERT INTO jobs VALUES ('acme', 'Acme Ltd', 100.0)")
        for client in (self.ONE, self.TWO):
            raw.execute("INSERT INTO clients (id, name, system, job, token_hash, created_at) "
                        "VALUES (?, 'laptop', 'linux', 'acme', ?, 200.0)", (client, client))
        raw.executemany("INSERT INTO segments (client, name, job, track, start, bytes, sha256, "
                        "received_at) VALUES (?, ?, 'acme', 'v', ?, 10, ?, ?)",
                        [(client, ring.segment_name("v", start), start, "0" * 64, received)
                         for client, start, received in rows])
        raw.commit()
        raw.close()

    def open(self):
        store = Store(self.path)
        self.addCleanup(store.close)
        return store

    def dump(self):
        raw = sqlite3.connect(self.path)
        try:
            return list(raw.iterdump())
        finally:
            raw.close()

    def layout(self, path):
        """The columns of each table and what each index is made of."""
        raw = sqlite3.connect(path)
        try:
            named = raw.execute("SELECT type, name FROM sqlite_master "
                                "WHERE name NOT LIKE 'sqlite_%' ORDER BY name").fetchall()
            return {name: raw.execute(f"PRAGMA {kind}_info({name})").fetchall()
                    for kind, name in named}
        finally:
            raw.close()

    def test_every_row_gets_a_number_in_the_order_in_which_the_server_took_them(self):
        for schema in (SCHEMA_1, SCHEMA_2):
            with self.subTest(schema=schema.count("CREATE TABLE")):
                self.make(schema)
                store = self.open()
                found = store.arrived(0, 99)
                self.assertEqual([(row["client"], row["start"]) for row in found], self.NUMBERED)
                self.assertEqual([row["arrival"] for row in found], [1, 2, 3, 4, 5])
                store.record_segment(self.ONE, "acme", ring.segment_name("a", T0), "a", T0, 10,
                                     "0" * 64)
                [row] = store.arrived(5, 99)
                self.assertEqual((row["track"], row["arrival"]), ("a", 6),
                                 "what arrives afterward is above all of them")
                store.close()

    def test_the_rows_keep_what_they_held(self):
        self.make(SCHEMA_2)
        raw = sqlite3.connect(self.path)
        raw.execute("UPDATE segments SET ended = start + 290, pruned_at = 950.0 "
                    "WHERE client = ?", (self.TWO,))
        raw.commit()
        before = raw.execute("SELECT * FROM segments ORDER BY client, name").fetchall()
        raw.close()
        found = sorted(self.open().segments("acme"), key=lambda row: (row["client"], row["name"]))
        self.assertEqual([tuple(row.values())[:-1] for row in found], before)
        self.assertEqual({tuple(row)[-1] for row in found}, {"arrival"})

    def test_a_file_that_has_the_numbers_is_opened_again_unchanged(self):
        self.make(SCHEMA_2)
        self.open().close()
        numbered = self.dump()
        self.open().close()
        self.assertEqual(self.dump(), numbered)

    def test_a_file_brought_up_to_date_is_laid_out_as_a_new_one(self):
        """With the indexes that a question for new recordings is answered through."""
        new = self.path.with_name("new.db")
        Store(new).close()
        for schema in (SCHEMA_1, SCHEMA_2):
            with self.subTest(schema=schema.count("CREATE TABLE")):
                self.make(schema)
                self.open().close()
                self.assertEqual(self.layout(self.path), self.layout(new))
        self.assertLessEqual({"segments_by_arrival", "segments_by_job_arrival"},
                             set(self.layout(new)))

    def test_what_a_server_of_an_older_jobos_still_records_gets_its_number_at_the_next_open(self):
        """A server goes on with the code it loaded when a newer JobOS is installed, and a
        command of the newer one brings the file up to date under it. What that server
        records from then on has no number, until the file is opened the next time, which
        the newer server does when it starts."""
        self.make(SCHEMA_2)
        server = sqlite3.connect(self.path, isolation_level=None)
        self.addCleanup(server.close)
        self.assertEqual(server.execute("SELECT COUNT(*) FROM segments").fetchone(), (5,))
        self.open().close()
        for start, received in ((T0 + 1200, 2000.0), (T0 + 900, 1999.0)):
            server.execute(OLD_WRITE, (self.ONE, ring.segment_name("v", start), "acme", "v",
                                       start, 10, "0" * 64, received, None))
        found = self.open().arrived(0, 99)
        self.assertEqual([(row["client"], row["start"]) for row in found],
                         [*self.NUMBERED, (self.ONE, T0 + 900), (self.ONE, T0 + 1200)])
        self.assertEqual([row["arrival"] for row in found], [1, 2, 3, 4, 5, 6, 7])


class Address(listener.ListenerCase):
    """`GET /v1/owner/jobs/<job>/segments` with `after` and `limit`."""

    def setUp(self):
        super().setUp()
        self.store.add_job("globex")
        self.laptop, _ = self.store.pair(self.store.invite("acme"), "laptop", "linux")
        self.tower, _ = self.store.pair(self.store.invite("globex"), "tower", "linux")

    def put(self, client, start, track="v"):
        self.store.record_segment(client.id, client.job, ring.segment_name(track, start), track,
                                  start, 10, "0" * 64)

    def get(self, query="", job="acme"):
        """The arrivals in the answer to a question with this query."""
        status, answer = self.ask("GET", f"/v1/owner/jobs/{job}/segments{query}", token=OWNER)
        self.assertEqual(status, 200, answer)
        return [found["arrival"] for found in answer["segments"]]

    def refused(self, query):
        status, answer = self.ask("GET", f"/v1/owner/jobs/acme/segments{query}", token=OWNER)
        self.assertEqual((status, answer.get("error")), (400, "bad_query"), query)
        return answer["message"]

    def test_after_a_number_the_jobs_recordings_come_in_the_order_of_their_arrival(self):
        for client, start in ((self.laptop, T0 + 600), (self.tower, T0), (self.laptop, T0)):
            self.put(client, start)
        self.assertEqual(self.get("?after=0"), [1, 3])
        self.assertEqual(self.get("?after=1"), [3])
        self.assertEqual(self.get("?after=3"), [])
        self.assertEqual(self.get("?after=0", "globex"), [2])
        self.put(self.laptop, T0 + 600)
        self.assertEqual(self.get("?after=3"), [4], "a second delivery is new")
        _, answer = self.ask("GET", "/v1/owner/jobs/acme/segments?after=0", token=OWNER)
        self.assertEqual(answer["segments"], self.store.arrived(0, 9, "acme"))

    def test_without_after_the_answer_is_the_one_by_time_with_the_arrival_of_each(self):
        for start in (T0 + 600, T0, T0 + 300):
            self.put(self.laptop, start)
        self.assertEqual(self.get(), [2, 3, 1])
        self.assertEqual(self.get(f"?start={T0 + 300}&end={T0 + 600}"), [3])
        self.assertEqual(self.get("?limit=1"), [2, 3, 1], "a limit belongs to `after`")
        _, answer = self.ask("GET", "/v1/owner/jobs/acme/segments", token=OWNER)
        self.assertEqual(answer["segments"], self.store.segments("acme"))

    def test_a_hundred_come_unless_the_limit_asks_for_another_number(self):
        for place in range(101):
            self.put(self.laptop, T0 + place * ring.PERIOD)
        self.assertEqual(self.get("?after=0"), list(range(1, 101)))
        self.assertEqual(self.get("?after=100"), [101], "and the rest with the last number")
        self.assertEqual(self.get("?after=0&limit=1"), [1])
        self.assertEqual(self.get("?after=0&limit=1000"), list(range(1, 102)))
        self.assertEqual(app.ARRIVALS_MOST, 1000)

    def test_a_track_narrows_the_answer_with_after_as_without(self):
        self.put(self.laptop, T0)
        self.put(self.laptop, T0, "a")
        self.assertEqual(self.get("?after=0&track=a"), [2])
        self.assertEqual(self.get("?track=a"), [2])

    def test_what_is_no_such_number_is_refused(self):
        self.put(self.laptop, T0)
        self.assertEqual(self.refused("?after=soon"), "after is a whole number")
        self.assertEqual(self.refused("?after=1.5"), "after is a whole number")
        self.assertEqual(self.refused("?after=0&limit=ten"), "limit is a whole number")
        for limit in (0, -1, 1001):
            self.assertEqual(self.refused(f"?after=0&limit={limit}"),
                             "limit is between 1 and 1000")

    def test_after_goes_with_neither_a_start_nor_an_end(self):
        self.put(self.laptop, T0)
        for query in (f"?after=0&start={T0}", f"?after=0&end={T0 + 1}",
                      f"?after=0&start={T0}&end={T0 + 1}", "?after=0&start=0"):
            self.assertRegex(self.refused(query), r"\Aafter goes with neither start nor end")

    def test_a_job_that_is_not_there_is_refused_as_without_after(self):
        status, answer = self.ask("GET", "/v1/owner/jobs/nowhere/segments?after=0", token=OWNER)
        self.assertEqual((status, answer["error"]), (404, "no_job"))


if __name__ == "__main__":
    unittest.main()
