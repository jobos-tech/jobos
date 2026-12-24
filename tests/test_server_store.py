import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path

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

    def test_a_job_cannot_be_added_twice(self):
        self.store.add_job("acme")
        self.refused("job_exists", self.store.add_job, "acme")

    def test_an_unknown_job_is_refused(self):
        self.refused("no_job", self.store.job, "nowhere")
        self.refused("no_job", self.store.invite, "nowhere")


class Pairing(StoreCase):
    def setUp(self):
        super().setUp()
        self.store.add_job("acme")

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

    def put(self, client, name, start, sha="aa", size=10):
        self.store.record_segment(client.id, client.job, name, name[0], start, size, sha)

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
        raw.commit()
        raw.close()
        with self.assertRaises(StoreError) as caught:
            Store(self.path)
        self.assertEqual(caught.exception.code, "schema")


if __name__ == "__main__":
    unittest.main()
