"""The requests that delete, as a recorded computer and the owner make them, and the setting that
bounds the first."""

import secrets
import sqlite3
import unittest
from unittest import mock

from jobos import ring
from jobos.server import app, deletion, page, run, store
from tests import tasks_before
from tests import test_protocol as protocol
from tests.care_records_case import NOW, P, T0, Case, Doing, content

OWNER = "the owner's token"
OWNERS = "/v1/owner/jobs/acme/deletions"
ID = "0123456789abcdef" * 2


class ByAComputer(Case):
    def setUp(self):
        super().setUp()
        self.client = self.paired()
        self.token = self.tokens["laptop"]
        self.listening()

    def post(self, body, token=None):
        return self.ask("POST", "/v1/delete", token or self.token, body)

    def refused(self, body, token=None):
        status, answer = self.post(body, token)
        self.assertTrue(answer["message"])
        return status, answer["error"]

    def test_the_answer_has_numbers_and_times_and_nothing_of_the_owners(self):
        self.day(self.client, T0, "qqqqLLLLqqqq")
        self.watch.once()
        [meeting] = self.store.meetings("acme")
        self.written("meeting", "The plan", meeting=meeting["id"], input=meeting["sound"])
        status, answer = self.post({"id": ID, "from": T0 + 4 * P, "to": T0 + 5 * P})
        self.assertEqual((status, answer), (200, {
            "number": 1, "removed": {"from": T0 + 4 * P, "to": T0 + 5 * P - 1}, "recordings": 1,
            "bytes": 100, "meetings": 1, "notes": 1, "statements": 0, "downloads": 0, "work": 0,
            "replies": 0, "unfinished": 0,
            "records_of": [{"from": meeting["start"], "to": meeting["end"]}]}))

    def test_a_stretch_of_which_the_server_has_nothing_is_deleted_all_the_same(self):
        """What the computer has not delivered yet is then turned away."""
        status, answer = self.post({"id": ID, "from": T0, "to": T0 + 10})
        self.assertEqual((status, answer["removed"], answer["recordings"]), (200, None, 0))
        name = ring.segment_name(ring.VIDEO, T0)
        self.assertTrue(self.request(self.client, name, content(name), T0 + 60)[1]["deleted"])

    def test_a_request_that_is_repeated_gets_its_answer_again_and_deletes_nothing(self):
        self.deliver(self.client, T0, T0 + 299)
        body = {"id": ID, "from": T0, "to": T0 + 10}
        first = self.post(body)
        later = self.deliver(self.client, T0 + P, T0 + P + 299)
        self.now = NOW + 3 * 86400      # and by now it would be too old, and not allowed
        self.deletions.hours = 0
        self.assertEqual(self.post(body), first)
        self.assertEqual(self.post({**body, "from": T0 + P, "to": T0 + P + 10}), first)
        self.assertEqual(self.held(self.client), [later])
        self.assertEqual(len(self.store.deletions()), 1)

    def test_the_identifier_of_another_computer_is_another_request(self):
        self.paired("tower")
        self.deliver(self.client, T0, T0 + 299)
        self.assertEqual(self.post({"id": ID, "from": T0, "to": T0 + 10}, self.tokens["tower"])
                         [1]["recordings"], 0)
        self.assertEqual(self.post({"id": ID, "from": T0, "to": T0 + 10})[1]["recordings"], 1)

    def test_two_requests_with_one_identifier_at_the_same_moment_are_one_deletion(self):
        with self.watch.lock:
            both = [Doing(self.post, {"id": ID, "from": T0, "to": T0 + 10}) for _ in range(2)]
            self.assertTrue(all(one.waits() for one in both))
        self.assertTrue(all(one.ended() for one in both))
        self.assertEqual([one.answer[1]["number"] for one in both], [1, 1])
        self.assertEqual(len(self.store.deletions()), 1)

    def test_a_stretch_is_whole_seconds_in_their_order_that_have_passed(self):
        for first, last in ((T0, T0), (T0 + 1, T0), (-1, T0), (None, T0), (T0, None),
                            (T0, "now"), (T0 + 0.5, T0 + 9), (T0, T0 + 9.0), (True, T0),
                            (T0, NOW + 301)):
            with self.subTest(first=first, last=last):
                self.assertEqual(self.refused({"id": secrets.token_hex(16), "from": first,
                                               "to": last}), (400, "bad_stretch"))
        self.assertEqual(self.store.deletions(), [])

    def test_a_computer_whose_clock_is_ahead_can_delete_up_to_now(self):
        name = self.deliver(self.client, NOW + 290, NOW + 299)
        status, _ = self.post({"id": ID, "from": NOW - 60, "to": NOW + 300})
        self.assertEqual((status, self.held(self.client)), (200, []), name)

    def test_the_identifier_is_32_hexadecimal_digits_in_lower_case(self):
        for wrong in (None, 5, "", ID[:-1], ID + "0", ID.upper(), "g" * 32, ID + "\n"):
            with self.subTest(wrong=wrong):
                self.assertEqual(self.refused({"id": wrong, "from": T0, "to": T0 + 10}),
                                 (400, "bad_request"))

    def test_a_key_that_is_not_known_is_refused_and_not_passed_over(self):
        self.deliver(self.client, T0, T0 + 299)
        self.assertEqual(self.refused({"id": ID, "from": T0, "to": T0 + 10, "track": "a"}),
                         (400, "bad_request"))
        self.assertEqual(len(self.held(self.client)), 1)

    def test_a_stretch_of_exactly_the_hours_is_taken_when_the_request_was_on_its_way(self):
        """`--last 24h` is reckoned back from the moment at which a person asks for it. The
        command can wait for the recorder then, and the request takes its time."""
        self.deliver(self.client, NOW - 24 * 3600, NOW - 24 * 3600 + 60)
        self.now = NOW + 30
        status, answer = self.post({"id": ID, "from": NOW - 24 * 3600, "to": NOW})
        self.assertEqual((status, answer.get("recordings")), (200, 1))
        self.assertEqual(self.held(self.client), [])

    def test_a_stretch_begins_up_to_600_seconds_further_back_than_the_setting_says(self):
        self.now = NOW + 0.9        # a second that has only begun does not count
        for hours, back, status in ((24, 24 * 3600 + 600, 200), (24, 24 * 3600 + 601, 403),
                                    (1, 3600 + 600, 200), (1, 3600 + 601, 403),
                                    (10 ** 400, NOW, 200)):
            with self.subTest(hours=hours, back=back):
                self.deletions.hours = hours
                had, answer = self.post({"id": secrets.token_hex(16), "from": NOW - back,
                                         "to": NOW})
                self.assertEqual((had, answer.get("error")),
                                 (status, None if status == 200 else "too_old"))
        self.deletions.hours = 1
        self.assertIn("more than 1 hour ago", self.post({"id": secrets.token_hex(16), "from": T0,
                                                         "to": NOW})[1]["message"])

    def test_with_0_every_request_of_a_computer_is_refused(self):
        """The 600 seconds open nothing by themselves."""
        self.deletions.hours = 0
        for first, last in ((NOW - 600, NOW), (NOW - 60, NOW), (NOW, NOW - 60), (T0, NOW)):
            self.assertEqual(self.refused({"id": secrets.token_hex(16), "from": first,
                                           "to": last}), (403, "not_allowed"))

    def test_a_pairing_that_has_ended_deletes_nothing(self):
        self.store.leave(self.client.id)
        self.assertEqual(self.refused({"id": ID, "from": T0, "to": T0 + 10}), (410, "left"))

    def test_the_document_lists_every_refusal_and_gives_the_answer(self):
        """`docs/protocol.md` is held to this listener, as `tests/test_protocol.py` holds it for
        the other requests."""
        section = protocol.requests()["POST /v1/delete"]
        good = {"id": ID, "from": NOW - 60, "to": NOW}
        ended = {}
        for how in ("revoked", "left"):
            one = self.paired(how)
            (self.store.revoke if how == "revoked" else self.store.leave)(one.id)
            ended[how] = self.tokens[how]
        had = {self.refused(good, "wrong"), self.refused(good, ended["revoked"]),
               self.refused(good, ended["left"]), self.refused(b"not JSON"),
               self.refused(b"{" + b" " * app.MAX_JSON_BYTES + b"}"),
               self.refused({**good, "id": "1"}), self.refused({**good, "to": NOW - 60}),
               self.refused({**good, "from": NOW - 25 * 3600})}
        self.deletions.hours = 0
        had.add(self.refused(good))
        self.assertEqual(had, protocol.refusals(section))
        self.deletions.hours = 24
        status, answer = self.post(good)
        self.assertEqual(protocol.answers(section), {status})
        example = protocol.json.loads(protocol.blocks(section, "json")[-1])
        self.assertEqual(sorted(example), sorted(answer))
        self.assertEqual(sorted(example["removed"]), ["from", "to"])
        self.assertEqual({cells[0].strip("`") for cells in protocol.rows(section, "Field")},
                         {"id", "from", "to"})
        said = " ".join(section.split())
        self.assertIn("24 hours", said)
        self.assertEqual((deletion.CLIENT_HOURS, deletion.AHEAD_SECONDS, deletion.GRACE_SECONDS),
                         (24, 300, 600))
        self.assertIn("more than 300 seconds ahead", said)
        self.assertIn("up to 600 seconds further back", said)

    def test_the_document_gives_the_answer_to_a_delivery_that_is_turned_away(self):
        section = protocol.requests()["PUT /v1/segments/<name>"]
        said = [(int(cells[0]), cells[1].strip("`")) for cells in protocol.rows(section, "Status")
                if "deleted" in cells[1]]
        self.asks(self.client, T0 + 10, T0 + 20)
        name = ring.segment_name(ring.VIDEO, T0)
        status, answer = self.ask("PUT", f"/v1/segments/{name}", self.token, headers={
            "Content-Range": "bytes */100", "X-JobOS-SHA256": "0" * 64})
        self.assertEqual(said, [(status, protocol.json.dumps(answer).replace("100", "<total>"))])
        self.assertIn(f"{ring.LATE_SECONDS} seconds after the end of its period",
                      " ".join(section.split()))


class ByTheOwner(Case):
    def setUp(self):
        super().setUp()
        self.client = self.paired()
        self.listening()

    def post(self, body, token=OWNER, job="acme", **more):
        return self.ask("POST", f"/v1/owner/jobs/{job}/deletions", token, body, **more)

    def refused(self, body, **more):
        status, answer = self.post(body, **more)
        self.assertTrue(answer["message"])
        return status, answer["error"]

    def test_the_owner_looks_confirms_and_reads_the_list(self):
        self.deliver(self.client, T0, T0 + 299)
        asked = {"from": T0 + 10, "to": T0 + 20}
        status, plan = self.post({**asked, "dry": True})
        self.assertEqual((status, plan["number"], plan["recordings"]), (200, None, 1))
        self.assertEqual(self.ask("GET", OWNERS, OWNER), (200, {"deletions": []}))
        status, answer = self.post({**asked, "within": plan["removed"]})
        self.assertEqual((status, answer), (200, {**plan, "number": 1}))
        self.now += 60
        self.asks(self.client, T0 + P, T0 + P + 10, ID)
        status, answer = self.ask("GET", OWNERS, OWNER)
        self.assertEqual(status, 200)
        nothing = {"recordings": 0, "bytes": 0, "meetings": 0, "notes": 0, "statements": 0,
                   "downloads": 0, "work": 0, "replies": 0, "unfinished": 0, "left": [],
                   "keep_notes": False, "day_notes": [], "state": "done"}
        self.assertEqual(answer["deletions"], [
            {**nothing, "number": 2, "from": T0 + P, "to": T0 + P + 10,
             "clients": [self.client.id], "asked_by": self.client.id, "asked_at": NOW + 60,
             "done_at": NOW + 60, "removed": None},
            {**nothing, "number": 1, **asked, "clients": None, "asked_by": None,
             "asked_at": NOW, "done_at": NOW, "removed": {"from": T0, "to": T0 + 299},
             "recordings": 1, "bytes": 100}])

    def test_a_plan_that_has_grown_is_answered_with_changed(self):
        self.deliver(self.client, T0 + 10, T0 + 200)
        status, answer = self.post({"from": T0 + 100, "to": T0 + 110,
                                    "within": {"from": T0 + 11, "to": T0 + 200}})
        self.assertEqual((status, answer.pop("error")), (409, "changed"))
        self.assertTrue(answer.pop("message"))
        self.assertEqual(answer, self.plan(T0 + 100, T0 + 110))

    def test_what_is_refused(self):
        good = {"from": T0, "to": T0 + 10, "within": {"from": T0, "to": T0 + 10}}
        for change, had in (
                ({"to": T0}, (400, "bad_stretch")),
                ({"to": NOW + 301}, (400, "bad_stretch")),
                ({"within": None}, (400, "bad_request")),
                ({"within": {"from": T0}}, (400, "bad_request")),
                ({"within": {"from": T0, "to": "now"}}, (400, "bad_request")),
                ({"client": [self.client.id]}, (400, "bad_request")),
                ({"clients": []}, (400, "bad_request")),
                ({"clients": None}, (400, "bad_request")),
                ({"clients": self.client.id}, (400, "bad_request")),
                ({"clients": ["c_000000000000"]}, (404, "no_client")),
                ({"keep_notes": 1}, (400, "bad_request")),
                ({"dry": "no"}, (400, "bad_request")),
                ({"day_notes": "all"}, (400, "bad_request"))):
            with self.subTest(change=change):
                self.assertEqual(self.refused({**good, **change}), had)
        without = {key: good[key] for key in ("from", "to")}
        self.assertEqual(self.refused(without), (400, "bad_request"))
        self.assertEqual(self.refused(good, job="globex"), (404, "no_job"))
        self.assertEqual(self.ask("GET", "/v1/owner/jobs/globex/deletions", OWNER)[0], 404)
        self.assertEqual(self.store.deletions(), [])

    def test_a_computer_of_another_job_is_none_of_this_one(self):
        self.store.add_job("globex")
        other = self.paired("laptop", job="globex")
        self.deliver(other, T0, T0 + 299)
        self.assertEqual(self.refused({"from": T0, "to": T0 + 10, "clients": [other.id],
                                       "dry": True}), (404, "no_client"))

    def test_a_deletion_is_the_owners_alone_and_a_page_key_reads_none(self):
        key = self.service.page.exchange(self.service.page.ticket())
        body = {"from": T0, "to": T0 + 10, "dry": True}
        self.assertEqual(self.refused(body, token=self.tokens["laptop"])[0], 401)
        self.assertEqual(self.refused(body, headers={"X-Forwarded-For": "192.0.2.7"})[0], 403)
        self.assertEqual(self.refused(body, token=key), (403, "page_reads"))
        self.assertEqual(self.ask("GET", OWNERS, key)[1]["error"], "page_reads")
        self.assertFalse(page.reads("GET", OWNERS))


class TheRecords(Case):
    def test_records_of_the_form_before_are_brought_up_and_an_older_jobos_refuses_them(self):
        self.deliver(self.paired(), T0, T0 + 299)
        self.store.close()
        raw = sqlite3.connect(self.store.path)
        self.addCleanup(raw.close)
        with raw:
            for table in ("deletion_work", "deleted", "deletions", "heard", "handouts",
                          "download_recordings", "downloads"):
                raw.execute(f"DROP TABLE {table}")
            for column in ("open", "over_at", "anew_at"):
                raw.execute(f"ALTER TABLE meetings DROP COLUMN {column}")
            raw.execute("ALTER TABLE notes DROP COLUMN wording")
            for change in (*tasks_before.TABLES, tasks_before.SOUND):
                raw.execute(change)
            raw.execute("UPDATE meta SET value = '3' WHERE key = 'schema'")
        opened = store.Store(self.store.path)
        self.addCleanup(opened.close)
        self.assertEqual((len(opened.segments("acme")), opened.deletions()), (1, []))
        self.assertEqual(raw.execute("SELECT value FROM meta WHERE key = 'schema'").fetchone(),
                         (str(store.SCHEMA),))
        with mock.patch.object(store, "SCHEMA", 3), \
                self.assertRaises(store.StoreError) as refused:
            store.Store(self.store.path)
        self.assertIn("a newer JobOS wrote it", str(refused.exception))


class TheSetting(unittest.TestCase):
    def test_it_is_a_whole_number_of_hours_from_0_on(self):
        (fits, _), example = run.KINDS["client_delete_hours"]
        self.assertEqual(int(example), deletion.CLIENT_HOURS)
        for right in (0, 1, 24, 10 ** 6):
            self.assertTrue(fits(right), right)
        for wrong in (-1, 1.0, 0.5, True, False, None, "24", [24], {}):
            self.assertFalse(fits(wrong), wrong)


if __name__ == "__main__":
    unittest.main()
