"""Reports of a computer that cannot be given on. Python reads and writes numbers that are no JSON,
and lists nested so deep that it cannot write them again. One such report ended every list of the
computers, for all jobs, and kept the owner from ending the pairing that had sent it.

The server refuses them now. One that an earlier JobOS has kept reads as a report that says nothing
but that it cannot be read.
"""

import contextlib
import io
import json
import os
import tempfile
import unittest
from unittest import mock

from jobos import cli, paths, ring
from jobos.server import run, store as records
from jobos.server.store import Store, StoreError, strict_json
from tests.test_server_app import OWNER, ListenerCase, sha


def nested(levels):
    """An object in which lists are nested, so many levels in all."""
    return '{"a": ' + "[" * (levels - 1) + "]" * (levels - 1) + "}"


BAD = {
    "NaN": '{"waiting": NaN}', "Infinity": '{"waiting": Infinity}',
    "-Infinity": '{"recorder": {"level": -Infinity}}', "a number too large": '{"waiting": 1e999}',
    "one level too many": nested(21), "980 levels": nested(980), "9,995 levels": nested(9995),
    "objects in objects": '{"a": ' * 21 + "1" + "}" * 21}
KEPT = {**BAD, "half of one": '{"waiting": 0, "reco'}
GOOD = {"waiting": 0, "recorder": {"video": {"state": "running"}, "audio": {"state": "running"},
                                   "capture": {"gate": "recording"}}}


def as_a_browser(data):
    """What a browser makes of this answer. It raises where that is an error."""
    def refuses(name):
        raise ValueError(f"{name} is no JSON")
    return json.loads(data, parse_constant=refuses)


class Case(ListenerCase):
    """A computer of Acme Ltd that reports, and one of Globex."""

    def setUp(self):
        super().setUp()
        self.store.add_job("globex", "Globex")
        self.laptop, self.token = self.paired()
        self.tower, self.towers = self.paired("globex", "tower")
        for token in (self.token, self.towers):
            self.assertEqual(self.report(json.dumps(GOOD), token)[0], 200)

    def report(self, text, token=None):
        return self.ask("POST", "/v1/status", text.encode(), token or self.token)

    def owner(self, path, method="GET"):
        status, answer = self.ask(method, f"/v1/owner/{path}", token=OWNER)
        self.assertEqual(status, 200, answer)
        return answer

    def listed(self):
        return {one["id"]: one for one in self.owner("clients")["clients"]}


class Sent(Case):
    def test_it_is_refused_and_the_last_report_stays(self):
        for name, text in BAD.items():
            with self.subTest(name):
                status, answer = self.report(text)
                self.assertEqual((status, answer["error"]), (400, "bad_json"))
                self.assertEqual(self.listed()[self.laptop]["status"], GOOD)

    def test_twenty_levels_are_taken(self):
        self.assertEqual(self.report(nested(20))[0], 200)
        self.assertEqual(self.listed()[self.laptop]["status"], json.loads(nested(20)))

    def test_the_answer_says_what_is_wrong_and_repeats_nothing(self):
        for text, said in ((nested(21), "the request cannot be read: it is nested too deep"),
                           (nested(9995), "the request cannot be read: it is nested too deep"),
                           ('{"a": NaN}', "the request cannot be read: NaN is no number of JSON"),
                           ('{"a": 1e999}', "the request cannot be read: it has a number that is "
                                            "too large"),
                           ('{"a": 1e99', "the request is not JSON")):
            self.assertEqual(self.report(text)[1]["message"], said)

    def test_every_other_request_refuses_it_in_the_same_way(self):
        for path, token in (("/v1/pair", None), ("/v1/reader/pass", self.token),
                            ("/v1/owner/jobs", OWNER), ("/v1/owner/invites", OWNER)):
            for name, text in BAD.items():
                with self.subTest(path, body=name):
                    status, answer = self.ask("POST", path, text.encode(), token)
                    self.assertEqual((status, answer["error"]), (400, "bad_json"))

    def test_the_log_of_the_windows_loses_the_one_stretch_that_has_such_a_thing(self):
        """Another way than with every other request: one damaged file of a computer would hold up
        all the others for good. Only what Python cannot read at all is refused."""
        good = json.dumps({"from": 1773482400, "to": 1773482700,
                           "rows": [[1773482400, "calc", "Calc", None]]})
        for wrong in ("NaN", "Infinity", "-Infinity", "1e999", "[" * 30 + "]" * 30):
            with self.subTest(wrong[:20]):
                bad = f'{{"from": {wrong}, "to": 5, "rows": []}}'
                body = f'{{"stretches": [{good}, {bad}, {good}]}}'
                self.assertEqual(self.ask("POST", "/v1/front", body.encode(), self.token),
                                 (200, {"taken": 2, "damaged": [1]}))
        status, answer = self.ask("POST", "/v1/front", b'{"stretches": [NaN', self.token)
        self.assertEqual((status, answer["error"]), (400, "bad_json"))

    def test_lists_that_are_nested_too_deep_for_most_are_refused_or_damaged(self):
        """From Python 3.14 on, the stack that a system gives to a thread says how deep it reads:
        with 8 MB it refuses these, and with 16 MB it reads them."""
        body = '{"stretches": ' + "[" * 100_000 + "]" * 100_000 + "}"
        status, answer = self.ask("POST", "/v1/front", body.encode(), self.token)
        self.assertIn((status, answer.get("error", answer)),
                      ((400, "bad_json"), (200, {"taken": 0, "damaged": [0]})))


class Kept(Case):
    """In the records of a server that ran an earlier JobOS."""

    def keep(self, text, client=None):
        with self.store._write() as db:
            db.execute("UPDATE clients SET status = ? WHERE id = ?", (text, client or self.laptop))

    def test_the_list_says_so_and_has_the_other_computer_as_before(self):
        before = self.listed()
        for name, text in KEPT.items():
            with self.subTest(name):
                self.keep(text)
                there = self.listed()
                self.assertEqual((there[self.laptop]["status"], there[self.laptop]["state"]),
                                 ({"unreadable": True}, "unreadable"))
                self.assertEqual(there[self.tower], before[self.tower])
                as_a_browser(json.dumps(self.service.clients()))

    def test_the_timeline_of_each_job_answers(self):
        for name, text in KEPT.items():
            with self.subTest(name):
                self.keep(text)
                for job in ("acme", "globex"):
                    self.owner(f"jobs/{job}/timeline")
                    self.owner(f"jobs/{job}/meetings")

    def test_the_owner_ends_the_pairing(self):
        for name, text in KEPT.items():
            with self.subTest(name):
                client, token = self.paired()
                self.keep(text, client)
                ended = self.owner(f"clients/{client}/revoke", "POST")["client"]
                self.assertIsNotNone(ended["revoked_at"])
                self.assertEqual(self.report("{}", token)[1]["error"], "revoked")

    def test_the_computer_goes_on_reporting_and_delivering(self):
        """What it says of a call with a recording is put into the report that is kept."""
        call = {"since": 1773483300, "ended": None}
        for number, (name, text) in enumerate(KEPT.items()):
            with self.subTest(name):
                self.keep(text)
                recording = ring.segment_name("v", call["since"] + number * ring.PERIOD)
                _, answer = self.ask(
                    "PUT", f"/v1/segments/{recording}", b"film", self.token,
                    {"Content-Range": "bytes 0-3/4", "X-JobOS-SHA256": sha(b"film"),
                     "X-JobOS-Call": json.dumps(call)})
                self.assertTrue(answer["complete"], answer)
                self.assertEqual(self.listed()[self.laptop]["status"],
                                 {"unreadable": True, "call": call})
                self.assertEqual(self.report(json.dumps(GOOD))[0], 200)
                self.assertEqual(self.listed()[self.laptop]["state"], "recording")

    def test_a_pairing_ends_before_anything_of_its_computer_is_read(self):
        """Whatever cannot be read, and for whatever reason."""
        for ends, when in ((self.store.revoke, "revoked_at"), (self.store.leave, "left_at")):
            with self.subTest(when):
                with mock.patch.object(records, "_report", side_effect=RecursionError), \
                        self.assertRaises(RecursionError):
                    ends(self.laptop)
                self.assertIsNotNone(getattr(self.store.client(self.laptop), when))

    def test_an_unknown_computer_is_still_said_to_be_none(self):
        for ends in (self.store.revoke, self.store.leave):
            with self.assertRaises(StoreError) as no:
                ends("c_nobody")
            self.assertEqual(no.exception.code, "no_client")
        self.assertEqual(self.ask("POST", "/v1/owner/clients/c_nobody/revoke", token=OWNER)[0], 404)


class Commands(unittest.TestCase):
    """The owner's commands read the records themselves."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(mock.patch.dict(os.environ, {"JOBOS_HOME": tmp.name}))
        store = Store(run.store_path(paths.prepare(paths.dirs())))
        self.addCleanup(store.close)
        store.add_job("acme", "Acme Ltd")
        self.client, _ = store.pair(store.invite("acme"), "laptop", "linux")
        store.record_segment(self.client.id, "acme", "a-20260314T101500.mka", "a", 1773483300, 4,
                             "0" * 64, 1773483600)
        self.store = store

    def command(self, *words):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main(["server", *words])
        return code, out.getvalue()

    def test_they_say_that_the_report_cannot_be_read_and_go_on(self):
        for name, text in BAD.items():
            with self.subTest(name):
                with self.store._write() as db:
                    db.execute("UPDATE clients SET status = ?, seen_at = ?", (
                        text, self.store.clock()))
                code, out = self.command("clients")
                self.assertEqual(code, 0)
                self.assertRegex(
                    out, r"laptop +reported \d+ s ago, and the report cannot be read\n")
                code, out = self.command("clients", "--json")
                self.assertEqual((code, as_a_browser(out)[0]["status"]), (0, {"unreadable": True}))
                code, out = self.command("timeline", "acme")
                self.assertEqual(code, 0)
                self.assertIn("The last report of laptop cannot be read, so nothing is said here "
                              "of pictures that are to come from it.\n", out)

    def test_a_pairing_is_ended_and_its_report_is_of_no_use_any_more(self):
        with self.store._write() as db:
            db.execute("UPDATE clients SET status = ?", (nested(9995),))
        code, out = self.command("revoke", self.client.id)
        self.assertEqual(code, 0)
        self.assertIn("laptop", out)
        self.assertNotIn("cannot be read", self.command("clients")[1])
        self.assertNotIn("cannot be read", self.command("timeline", "acme")[1])

    def test_a_report_that_can_be_read_is_not_spoken_of(self):
        self.store.report(self.client.id, GOOD)
        for words in (("clients",), ("timeline", "acme")):
            self.assertNotIn("cannot be read", self.command(*words)[1])


class Strict(unittest.TestCase):
    """`strict_json`, held against what Python writes."""

    def test_what_it_reads_python_writes_and_it_reads_again(self):
        for text in ('{"a": [1, 2.5, -1e300, "NaN", null, true], "b": {"c": []}}', "[]", "7",
                     '"text"', "null", nested(20)):
            found = strict_json(text)
            self.assertEqual(found, json.loads(text))
            self.assertEqual(strict_json(json.dumps(found)), found)

    def test_what_it_refuses_is_a_value_error(self):
        for text in (*BAD.values(), "", "{", b"\xff", "[" * 100000):
            with self.subTest(text[:20]), self.assertRaises(ValueError):
                strict_json(text)


if __name__ == "__main__":
    unittest.main()
