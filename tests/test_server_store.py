import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from jobos.server import store as store_module
from jobos.server.store import Store, StoreError


class Clock:
    def __init__(self, now=1_000_000.0):
        self.now = now

    def __call__(self):
        return self.now


class StoreCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "server.db"
        self.clock = Clock()
        self.store = Store(self.path, clock=self.clock)
        # Some tests reopen the store; the one that is current at the end is closed.
        self.addCleanup(lambda: self.store.close())

    def refused(self, code, call, *args, **kwargs):
        with self.assertRaises(StoreError) as caught:
            call(*args, **kwargs)
        self.assertEqual(caught.exception.code, code)


class Jobs(StoreCase):
    def test_a_job_is_added_and_listed(self):
        self.store.add_job("acme", "Acme Ltd")
        self.store.add_job("beta")
        self.assertEqual([(j["slug"], j["name"]) for j in self.store.jobs()],
                         [("acme", "Acme Ltd"), ("beta", "beta")])

    def test_a_short_name_is_checked(self):
        for bad in ("", "Acme", "-acme", "ac me", "a/b", "..", "a" * 64):
            self.refused("bad_slug", self.store.add_job, bad)

    def test_a_short_name_is_checked_as_a_whole(self):
        """A line feed at its end is no part of a name, and would be part of the name of the
        job's directory."""
        for bad in ("acme\n", "\nacme", "ac\nme", "acme\r\n", "acme\n\n"):
            with self.subTest(bad=bad):
                self.refused("bad_slug", self.store.add_job, bad)
        self.assertEqual(self.store.jobs(), [])

    def test_the_names_that_windows_keeps_for_devices_are_refused_on_every_system(self):
        """No directory of such a name can be made on Windows, and a job's recordings are
        kept in a directory of its short name."""
        kept = ["con", "prn", "aux", "nul"] + [f"{port}{number}" for port in ("com", "lpt")
                                               for number in range(1, 10)]
        self.assertEqual(len(kept), 22)
        for name in kept:
            with self.subTest(name=name):
                with self.assertRaises(StoreError) as caught:
                    self.store.add_job(name, "Acme Ltd")
                self.assertEqual(caught.exception.code, "bad_slug")
                self.assertIn(f"the short name {name}:", str(caught.exception))
                self.assertIn("Windows keeps that name for a device", str(caught.exception))
        self.assertEqual(self.store.jobs(), [])
        for name in ("console", "com10"):
            with self.subTest(name=name):
                try:
                    added = self.store.add_job(name)
                except StoreError as error:
                    self.fail(f"a name that is no device's was refused: {error}")
                self.assertEqual(added["slug"], name)

    def test_a_job_that_has_such_a_name_already_is_left_as_it_is(self):
        self.store.close()
        raw = sqlite3.connect(self.path)
        raw.execute("INSERT INTO jobs (slug, name, created_at) VALUES ('con', 'Acme Ltd', 9.0)")
        raw.commit()
        raw.close()
        self.store = Store(self.path, clock=self.clock)
        self.assertEqual(self.store.jobs(),
                         [{"slug": "con", "name": "Acme Ltd", "created_at": 9.0}])
        client, _ = self.store.pair(self.store.invite("con"), "laptop", "linux")
        self.assertEqual(client.job, "con")

    def test_a_job_cannot_be_added_twice(self):
        self.store.add_job("acme")
        self.refused("job_exists", self.store.add_job, "acme")

    def test_an_unknown_job_is_refused(self):
        self.refused("no_job", self.store.job, "nowhere")
        self.refused("no_job", self.store.invite, "nowhere")


class Standing:
    """Stands around the connection of a `Store` and runs its statements, but for those a
    test names in `instead`: such a statement is answered once by what is given for it,
    which raises."""

    def __init__(self, connection):
        self.connection = connection
        self.instead = {}
        self.failed = []        # the statements that SQLite itself refused

    def execute(self, statement, *values):
        if statement in self.instead:
            self.instead.pop(statement)()
        try:
            return self.connection.execute(statement, *values)
        except sqlite3.Error:
            self.failed.append(statement)
            raise

    def close(self):
        self.connection.close()


class Commits(StoreCase):
    """A change whose commit fails. Every later call uses the same connection, so the
    transaction of the failed change must not stay open on it."""

    def setUp(self):
        super().setUp()
        self.standing = self.store._connection = Standing(self.store._connection)

    def add(self, slug):
        """Add a job. Returns the error that reached the caller, if one did."""
        try:
            self.store.add_job(slug)
        except Exception as error:
            return error
        return None

    def test_a_change_whose_commit_fails_is_rolled_back_and_the_next_one_succeeds(self):
        busy = sqlite3.OperationalError("database is locked")

        def commit():       # as when the file stays locked past the timeout
            raise busy

        self.standing.instead["COMMIT"] = commit
        self.assertIs(self.add("acme"), busy, "the error reaches the caller as it was")
        error = self.add("globex")
        self.assertIsNone(error, f"the next change failed: {error}")
        self.assertEqual([job["slug"] for job in self.store.jobs()], ["globex"],
                         "the change that was not committed is gone")
        self.assertEqual(self.standing.failed, [])

    def test_a_rollback_that_fails_as_well_does_not_hide_the_error_of_the_commit(self):
        """SQLite ends a transaction itself where it cannot go on, as on a full disk. The
        rollback that follows is then refused, with words that say nothing of the cause."""
        full = sqlite3.OperationalError("database or disk is full")

        def commit():
            self.standing.connection.execute("ROLLBACK")
            raise full

        self.standing.instead["COMMIT"] = commit
        self.assertIs(self.add("acme"), full)
        self.assertEqual(self.standing.failed, ["ROLLBACK"],
                         "the failed commit was followed by a rollback, which SQLite refused")
        self.assertIsNone(self.add("globex"))
        self.assertEqual([job["slug"] for job in self.store.jobs()], ["globex"])


class Pairing(StoreCase):
    def setUp(self):
        super().setUp()
        self.store.add_job("acme")

    def test_the_name_of_a_computer_drives_no_terminal(self):
        """The commands write it as it is: these signs would set the title, clear the screen, color
        the line and turn it round."""
        given = "\x1b]0;mine\x07\x1b[2J lap\x9b31mtop\u202e \ud83d\r"
        shown = "]0;mine [2J lap 31mtop"
        client, _ = self.store.pair(self.store.invite("acme"), given, "linux")
        self.assertEqual(client.name, shown)
        self.assertEqual(self.store._one("SELECT name FROM clients")["name"], shown)
        nothing, _ = self.store.pair(self.store.invite("acme"), "\x1b\x07", "linux")
        self.assertEqual(nothing.name, "computer")
        letters = "Büro 2 – 工作站 🖥\ufe0f مكتب"
        other, _ = self.store.pair(self.store.invite("acme"), letters, "macos")
        self.assertEqual(other.name, letters)
        # One that an earlier JobOS has kept.
        self.store._connection.execute("UPDATE clients SET name = ? WHERE id = ?",
                                       ("\x1b[2Jlaptop\x07", client.id))
        self.assertEqual(self.store.client(client.id).name, "[2Jlaptop")

    def test_a_code_pairs_one_client_with_its_job(self):
        code = self.store.invite("acme")
        self.assertRegex(code, r"^[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}$")
        client, token = self.store.pair(code, "laptop", "linux")
        self.assertEqual((client.job, client.name, client.system), ("acme", "laptop", "linux"))
        self.assertEqual(self.store.client_by_token(token).id, client.id)

    def test_a_code_is_accepted_as_a_person_types_it(self):
        code = self.store.invite("acme")
        typed = " " + code.lower().replace("-", " ") + " "
        client, _ = self.store.pair(typed, "laptop", "macos")
        self.assertEqual(client.job, "acme")

    def test_a_code_works_once(self):
        code = self.store.invite("acme")
        self.store.pair(code, "one", "linux")
        self.refused("bad_code", self.store.pair, code, "two", "linux")

    def test_a_code_expires(self):
        code = self.store.invite("acme", seconds=60)
        self.clock.now += 61
        self.refused("bad_code", self.store.pair, code, "late", "linux")

    def test_a_wrong_code_is_refused(self):
        self.store.invite("acme")
        self.refused("bad_code", self.store.pair, "AAAA-AAAA-AAAA", "guess", "linux")

    def test_an_unknown_system_is_refused_and_leaves_the_code_usable(self):
        code = self.store.invite("acme")
        self.refused("bad_system", self.store.pair, code, "odd", "beos")
        self.store.pair(code, "fine", "windows")

    def test_two_computers_cannot_use_one_code(self):
        code = self.store.invite("acme")
        results = []

        def attempt(name):
            other = Store(self.path, clock=self.clock)
            try:
                other.pair(code, name, "linux")
                results.append("paired")
            except StoreError as error:
                results.append(error.code)
            finally:
                other.close()

        threads = [threading.Thread(target=attempt, args=(f"c{i}",)) for i in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sorted(results), ["bad_code"] * 7 + ["paired"])
        self.assertEqual(len(self.store.clients()), 1)

    def test_neither_code_nor_token_is_stored(self):
        code = self.store.invite("acme")
        _, token = self.store.pair(code, "laptop", "linux")
        self.store.close()
        raw = sqlite3.connect(self.path)
        dump = "\n".join(raw.iterdump())
        raw.close()
        self.store = Store(self.path, clock=self.clock)
        self.assertNotIn(token, dump)
        self.assertNotIn(code, dump)
        self.assertNotIn(store_module.normal_code(code), dump)


class Clients(StoreCase):
    def setUp(self):
        super().setUp()
        self.store.add_job("acme")
        self.client, self.token = self.store.pair(self.store.invite("acme"), "laptop", "linux")

    def test_a_report_is_kept_with_its_time(self):
        self.clock.now += 5
        self.store.report(self.client.id, {"recorder": {"state": "recording"}})
        got = self.store.client(self.client.id)
        self.assertEqual(got.seen_at, self.clock.now)
        self.assertEqual(got.status, {"recorder": {"state": "recording"}})

    def test_a_revoked_client_is_still_known_by_its_token(self):
        self.store.revoke(self.client.id)
        got = self.store.client_by_token(self.token)
        self.assertIsNotNone(got.revoked_at)
        first = got.revoked_at
        self.clock.now += 10
        self.assertEqual(self.store.revoke(self.client.id).revoked_at, first)

    def test_a_client_that_left_is_still_known_by_its_token(self):
        self.assertIsNone(self.client.left_at)
        self.clock.now += 5
        left = self.store.leave(self.client.id)
        self.assertEqual((left.left_at, left.revoked_at), (self.clock.now, None))
        self.assertEqual(self.store.client_by_token(self.token).left_at, left.left_at)
        self.clock.now += 10
        self.assertEqual(self.store.leave(self.client.id).left_at, left.left_at,
                         "it left when it first said so")
        self.refused("no_client", self.store.leave, "c_missing")

    def test_a_pairing_ends_when_either_side_first_ends_it(self):
        self.assertIsNone(self.client.ended_at)
        other, _ = self.store.pair(self.store.invite("acme"), "desktop", "windows")
        self.clock.now += 5
        left = self.store.leave(self.client.id).left_at
        revoked = self.store.revoke(other.id).revoked_at
        self.clock.now += 5
        self.assertEqual(self.store.revoke(self.client.id).ended_at, left)
        self.assertEqual(self.store.client(other.id).ended_at, revoked)
        self.assertEqual((left, revoked), (self.clock.now - 5, self.clock.now - 5))

    def test_an_unknown_token_belongs_to_nobody(self):
        self.assertIsNone(self.store.client_by_token("not-a-token"))
        self.refused("no_client", self.store.revoke, "c_missing")


class Segments(StoreCase):
    def setUp(self):
        super().setUp()
        self.store.add_job("acme")
        self.store.add_job("beta")
        self.a, _ = self.store.pair(self.store.invite("acme"), "one", "linux")
        self.b, _ = self.store.pair(self.store.invite("beta"), "two", "windows")

    def put(self, client, name, start, sha="aa", size=10, **more):
        self.store.record_segment(client.id, client.job, name, name[0], start, size, sha, **more)

    def test_segments_are_listed_per_job_oldest_first(self):
        self.put(self.a, "v-20260314T102000.mkv", 600)
        self.put(self.a, "a-20260314T101500.mkv", 300)
        self.put(self.b, "v-20260314T101500.mkv", 300)
        self.assertEqual([s["name"] for s in self.store.segments("acme")],
                         ["a-20260314T101500.mkv", "v-20260314T102000.mkv"])
        self.assertEqual([s["client"] for s in self.store.segments("beta")], [self.b.id])

    def test_a_range_and_a_track_narrow_the_list(self):
        for start in (0, 300, 600):
            self.put(self.a, f"v-{start}", start)
            self.put(self.a, f"a-{start}", start)
        got = self.store.segments("acme", start=300, end=600, track="a")
        self.assertEqual([(s["track"], s["start"]) for s in got], [("a", 300)])

    def test_a_second_upload_of_a_name_replaces_the_first(self):
        self.put(self.a, "v-20260314T101500.mkv", 300, sha="one", size=10)
        self.clock.now += 9
        self.put(self.a, "v-20260314T101500.mkv", 300, sha="two", size=20)
        got = self.store.segment(self.a.id, "v-20260314T101500.mkv")
        self.assertEqual((got["sha256"], got["bytes"], got["received_at"]),
                         ("two", 20, self.clock.now))
        self.assertEqual(len(self.store.segments("acme")), 1)

    def test_a_segment_keeps_the_end_it_was_delivered_with(self):
        self.put(self.a, "v-20260314T101500.mkv", 300, sha="one", ended=470)
        self.assertEqual(self.store.segment(self.a.id, "v-20260314T101500.mkv")["ended"], 470)
        self.assertEqual([s["ended"] for s in self.store.segments("acme")], [470])
        # A second upload of the name is another file, whose end may not be known.
        self.put(self.a, "v-20260314T101500.mkv", 300, sha="two")
        self.assertIsNone(self.store.segment(self.a.id, "v-20260314T101500.mkv")["ended"])

    def test_the_same_name_from_two_clients_is_two_segments(self):
        self.store.add_job("shared")
        c1, _ = self.store.pair(self.store.invite("shared"), "one", "linux")
        c2, _ = self.store.pair(self.store.invite("shared"), "two", "linux")
        self.put(c1, "v-20260314T101500.mkv", 300)
        self.put(c2, "v-20260314T101500.mkv", 300)
        self.assertEqual(len(self.store.segments("shared")), 2)
        self.assertIsNone(self.store.segment(c1.id, "v-absent.mkv"))


class Reopening(StoreCase):
    def test_records_survive_and_a_newer_schema_is_refused(self):
        self.store.add_job("acme")
        self.store.close()
        self.store = Store(self.path)
        self.assertEqual([j["slug"] for j in self.store.jobs()], ["acme"])
        self.store.close()
        raw = sqlite3.connect(self.path)
        raw.execute("UPDATE meta SET value = '99' WHERE key = 'schema'")
        raw.execute("ALTER TABLE pairings RENAME TO invitations")   # as a later JobOS might
        raw.commit()
        before = list(raw.iterdump())
        raw.close()
        with self.assertRaises(StoreError) as caught:
            Store(self.path)
        self.assertEqual(caught.exception.code, "schema")
        raw = sqlite3.connect(self.path)
        after = list(raw.iterdump())
        raw.close()
        self.assertEqual(after, before, "a file this JobOS cannot read is not written to")


    def test_a_newer_file_is_refused_before_anything_in_it_is_created_or_altered(self):
        """A later JobOS may lay its tables out so that what this one would create or add
        cannot even be run against them. The refusal must not depend on that."""
        self.store.close()
        raw = sqlite3.connect(self.path)
        raw.execute("UPDATE meta SET value = ? WHERE key = 'schema'",
                    (str(store_module.SCHEMA + 1),))
        raw.execute("DROP TABLE pairings")
        raw.execute("DROP TABLE segments")
        raw.execute("CREATE TABLE segments (client TEXT, name TEXT, work TEXT, begun INTEGER)")
        raw.commit()
        raw.close()

        def layout():
            raw = sqlite3.connect(self.path)
            try:
                made = raw.execute("SELECT type, name, sql FROM sqlite_master "
                                   "ORDER BY type, name").fetchall()
                return made, {name: raw.execute(f"PRAGMA table_info({name})").fetchall()
                              for kind, name, _ in made if kind == "table"}
            finally:
                raw.close()

        before = layout()
        self.assertNotIn("pairings", before[1])
        try:
            Store(self.path).close()
        except StoreError as error:
            self.assertEqual(error.code, "schema")
            self.assertIn(str(store_module.SCHEMA + 1), str(error))
        except Exception as error:
            self.fail(f"the file was not refused for its schema: {error!r}")
        else:
            self.fail("a file of a newer schema was opened")
        self.assertEqual(layout(), before, "the same tables and columns as before")


class RecordsThatSqliteRefuses(unittest.TestCase):
    """Records that SQLite cannot open are refused in one sentence, and nothing of the
    attempt stays open."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "server.db"

    def refused(self):
        """Open the records, which has to be refused with SQLite's words. Returns the
        sentence, after a look at every connection that was made on the way."""
        made, real = [], sqlite3.connect

        def connect(*args, **kwargs):
            made.append(real(*args, **kwargs))
            self.addCleanup(made[-1].close)
            return made[-1]

        with mock.patch.object(sqlite3, "connect", connect):
            try:
                Store(self.path).close()
            except StoreError as error:
                self.assertEqual(error.code, "records", str(error))
                said = str(error)
            except Exception as error:
                self.fail(f"the open ended with {error!r}")
            else:
                self.fail("the records were opened")
        for connection in made:
            try:
                connection.execute("SELECT 1")
            except sqlite3.ProgrammingError:
                continue        # a closed connection answers nothing
            except sqlite3.Error:
                pass
            self.fail("a connection to the records was left open")
        self.assertIn(str(self.path), said)
        return said

    def test_a_file_that_is_no_database_is_refused_with_what_sqlite_says_of_it(self):
        written = bytes(range(100))
        self.path.write_bytes(written)
        raw = sqlite3.connect(self.path)
        try:
            with self.assertRaises(sqlite3.DatabaseError) as plain:
                raw.execute("PRAGMA journal_mode = WAL")
        finally:
            raw.close()
        self.assertIn(str(plain.exception), self.refused())
        self.assertEqual(self.path.read_bytes(), written)

    def test_a_path_that_sqlite_cannot_open_is_refused(self):
        self.path.mkdir()
        self.assertNotIn("\n", self.refused())


class SchemaNumbers(unittest.TestCase):
    """Records whose schema number does not say which schema they have. No JobOS writes
    such a file: the tables and the number are made in one transaction."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "server.db"
        store = Store(self.path)
        store.add_job("acme", "Acme Ltd")
        store.close()

    def change(self, *statements):
        raw = sqlite3.connect(self.path)
        try:
            for statement in statements:
                raw.execute(statement)
            raw.commit()
        finally:
            raw.close()

    def refused(self):
        """Open the file, which has to be refused for its schema and left byte for byte as
        it was. Returns the sentence of the refusal."""
        before = self.path.read_bytes()
        try:
            Store(self.path).close()
        except StoreError as error:
            self.assertEqual(error.code, "schema", str(error))
            said = str(error)
        except Exception as error:
            self.fail(f"the file was not refused for its schema: {error!r}")
        else:
            self.fail("the file was opened")
        self.assertEqual(self.path.read_bytes(), before, "the file is not written to")
        self.assertIn(str(self.path), said)
        self.assertIn("this JobOS cannot read it", said)
        return said

    def test_a_file_without_a_schema_number_is_refused(self):
        self.change("DELETE FROM meta WHERE key = 'schema'")
        self.assertIn("no schema number", self.refused())

    def test_a_schema_number_that_is_no_whole_number_from_1_on_is_refused(self):
        for value in ("0", "-1", "two", "1.5", ""):
            with self.subTest(value=value):
                self.change(f"UPDATE meta SET value = '{value}' WHERE key = 'schema'")
                self.assertIn("no whole number from 1 on", self.refused())

    def test_a_schema_number_that_is_null_is_refused(self):
        """The table of a JobOS takes no null there. One of another making may."""
        self.change("DROP TABLE meta", "CREATE TABLE meta (key TEXT PRIMARY KEY, value)",
                    "INSERT INTO meta (key) VALUES ('schema')")
        self.refused()

    def test_such_a_file_is_refused_before_anything_in_it_is_created_or_altered(self):
        """Nothing says how the tables of such a file are laid out, so the refusal must not
        depend on whether the statements of this JobOS can be run against them."""
        self.change("DELETE FROM meta WHERE key = 'schema'", "DROP TABLE segments",
                    "CREATE TABLE segments (client TEXT, name TEXT, work TEXT, begun INTEGER)")
        self.refused()

    def test_a_file_at_a_schema_this_jobos_knows_is_opened_as_before(self):
        self.change(f"UPDATE meta SET value = '{store_module.SCHEMA}' WHERE key = 'schema'")
        store = Store(self.path)
        self.addCleanup(store.close)
        self.assertEqual([job["slug"] for job in store.jobs()], ["acme"])


SCHEMA_1 = """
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
    revoked_at REAL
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
    PRIMARY KEY (client, name)
);
CREATE INDEX segments_by_job_start ON segments (job, start);
INSERT INTO meta (key, value) VALUES ('schema', '1');
"""
"""What made a file of schema 1. The package describes the newest schema and the steps that
lead to it, so the first one is kept here, for the files that exist."""

TABLES = ("meta", "jobs", "clients", "pairings", "segments")


class Upgrading(unittest.TestCase):
    """A file that an earlier JobOS wrote is brought up to date when it is opened."""

    CLIENT = "c_0123456789ab"
    START = 1773483300  # 2026-03-14 10:15:00 UTC

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "server.db"
        raw = sqlite3.connect(self.path)
        raw.execute("PRAGMA journal_mode = WAL")
        raw.executescript(SCHEMA_1)
        raw.execute("INSERT INTO jobs VALUES ('acme', 'Acme Ltd', 100.0)")
        raw.execute("INSERT INTO clients VALUES (?, 'laptop', 'linux', 'acme', ?, 200.0, 250.0, "
                    "'{\"paused\": false}', NULL)",
                    (self.CLIENT, store_module.digest("token-of-schema-1")))
        for name, track, size in (("v-20260314T101500.mkv", "v", 1000),
                                  ("a-20260314T101500.mkv", "a", 10)):
            raw.execute("INSERT INTO segments VALUES (?, ?, 'acme', ?, ?, ?, ?, 300.0)",
                        (self.CLIENT, name, track, self.START, size, "0" * 64))
        raw.commit()
        raw.close()

    def read(self, query, path=None):
        raw = sqlite3.connect(path or self.path)
        try:
            return raw.execute(query).fetchall()
        finally:
            raw.close()

    def columns(self, table):
        return [column[1] for column in self.read(f"PRAGMA table_info({table})")]

    def dump(self):
        raw = sqlite3.connect(self.path)
        try:
            return list(raw.iterdump())
        finally:
            raw.close()

    def test_the_file_gains_the_new_columns_and_keeps_its_rows(self):
        before = {table: self.read(f"SELECT * FROM {table}")
                  for table in ("jobs", "clients", "pairings", "segments")}
        store = Store(self.path)
        self.addCleanup(store.close)
        self.assertEqual(self.read("SELECT value FROM meta WHERE key = 'schema'"),
                         [(str(store_module.SCHEMA),)])
        self.assertGreater(store_module.SCHEMA, 1)
        self.assertLessEqual({"ended", "pruned_at"}, set(self.columns("segments")))
        self.assertIn("left_at", self.columns("clients"))
        for table, rows in before.items():
            found = self.read(f"SELECT * FROM {table}")
            self.assertEqual(len(found), len(rows), table)
            for row, old in zip(found, rows):
                self.assertEqual(row[:len(old)], old, "what the row held, it still holds")
                gained = dict(zip(self.columns(table)[len(old):], row[len(old):]))
                gained.pop("arrival", None)     # every segment gets one
                self.assertEqual(set(gained.values()) - {None}, set(), "the new columns are empty")
        client = store.client_by_token("token-of-schema-1")
        self.assertEqual((client.id, client.name, client.job, client.seen_at, client.status),
                         (self.CLIENT, "laptop", "acme", 250.0, {"paused": False}))
        self.assertEqual([(s["name"], s["bytes"]) for s in store.segments("acme")],
                         [("a-20260314T101500.mkv", 10), ("v-20260314T101500.mkv", 1000)])

    def test_a_second_open_changes_nothing(self):
        Store(self.path).close()
        upgraded = self.dump()
        Store(self.path).close()
        self.assertEqual(self.dump(), upgraded)

    def test_an_upgraded_file_has_the_columns_of_a_new_one(self):
        Store(self.path).close()
        new = self.path.with_name("new.db")
        Store(new).close()
        for table in TABLES:
            self.assertEqual(self.read(f"PRAGMA table_info({table})"),
                             self.read(f"PRAGMA table_info({table})", new), table)

    def test_an_upgrade_that_fails_leaves_the_file_as_it_was(self):
        before = self.dump()
        failing = {store_module.SCHEMA: ["ALTER TABLE segments ADD COLUMN ended INTEGER",
                                         "ALTER TABLE no_such_table ADD COLUMN nothing TEXT"]}
        with mock.patch.dict(store_module._STEPS, failing):
            try:
                Store(self.path).close()
            except StoreError as error:
                self.assertEqual(error.code, "records", str(error))
                self.assertIn(str(self.path), str(error))
                self.assertIsInstance(error.__cause__, sqlite3.OperationalError)
                self.assertIn(str(error.__cause__), str(error), "what SQLite said of the step")
            except Exception as error:
                self.fail(f"the open ended with {error!r}")
            else:
                self.fail("the upgrade did not fail")
        self.assertEqual(self.dump(), before, "the column that was added went with the failure")
        Store(self.path).close()
        self.assertIn("ended", self.columns("segments"))

    def test_programs_that_open_an_old_file_at_once_upgrade_it_once(self):
        failed = []

        def open_it():
            try:
                Store(self.path).close()
            except Exception as error:
                failed.append(error)

        threads = [threading.Thread(target=open_it) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(failed, [])
        self.assertEqual(self.columns("segments").count("ended"), 1)


if __name__ == "__main__":
    unittest.main()
