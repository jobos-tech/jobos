"""The request with which a recorded computer brings the log of its windows, `POST /v1/front`."""

import json
import math
import sqlite3
import unittest

from jobos.server import front, front_api
from jobos.server.text_search import LATEST
from tests import front_case
from tests import test_protocol as protocol
from tests.care_records_case import P, T0
from tests.front_case import MAIL, NOTES, OUT, SHEET

S, M, N = (window[2] for window in (SHEET, MAIL, NOTES))

SECRET = "words that nobody but the owner reads"


def sent(*rows, start: float = 0, end: float = 300) -> dict:
    """A stretch as a request has it, with a window from each moment on. The moments are given in
    seconds after `T0`."""
    return {"from": T0 + start, "to": T0 + end,
            "rows": [[T0 + at, *window] for at, window in rows]}


def damaged() -> list:
    """Every way in which an entry of a request can be no stretch, each with a title in it."""
    row = [T0 + 10, "app", "App", SECRET]
    good = {"from": T0, "to": T0 + 300, "rows": [row]}
    no_moment = (None, SECRET, str(T0), True, [T0], -1, LATEST + 1, 10 ** 400, math.nan, math.inf)
    no_text = (5, True, [SECRET], {"title": SECRET})
    rows = [None, SECRET, 5, {"0": row}, [], row[:3], [*row, SECRET],
            *([wrong, *row[1:]] for wrong in no_moment),
            *([row[0], wrong, "App", SECRET] for wrong in no_text),
            *([row[0], "app", wrong, SECRET] for wrong in (None, *no_text)),
            *([row[0], "app", "App", wrong] for wrong in no_text),
            # Something was left out, and all the same there is a word of what it was.
            *([row[0], None, *more] for more in ((None, SECRET), ("App", None), ("App", SECRET)))]
    return [None, SECRET, 5, True, [good], {},
            *({key: value for key, value in good.items() if key != left} for left in good),
            *({**good, key: wrong} for key in ("from", "to") for wrong in no_moment),
            {**good, "from": T0 + 301},
            *({**good, "rows": wrong} for wrong in (None, SECRET, 5, {"0": row})),
            *({**good, "rows": [row, wrong]} for wrong in rows)]


class Requests(front_case.Case):
    def setUp(self):
        super().setUp()
        self.token = self.tokens["laptop"]
        self.listening()

    def post(self, *stretches, token=None):
        return self.ask("POST", "/v1/front", token or self.token, {"stretches": list(stretches)})

    def refused(self, body, token=None):
        status, answer = self.ask("POST", "/v1/front", token or self.token, body)
        self.assertTrue(answer["message"])
        return status, answer["error"]


class Bringing(Requests):
    def test_a_request_brings_stretches_of_the_log_and_the_answer_counts_them(self):
        first = sent((130.4, MAIL), (191, OUT), end=300.2)
        self.assertEqual(self.post(first), (200, {"taken": 1}))
        self.assertEqual([(round(start, 3), round(end, 3), title)
                          for start, end, title in self.kept()],
                         [(130.4, 191, M), (191, 300.2, None)])
        self.assertEqual(self.post(sent((400, NOTES), start=400, end=500), first),
                         (200, {"taken": 2}))
        self.assertEqual(self.post(), (200, {"taken": 0}))
        self.assertEqual([title for _, _, title in self.kept()], [M, None, N])

    def test_the_same_files_twice_give_the_same_rows(self):
        files = [sent((0, SHEET), (130, MAIL), end=302), sent((300, MAIL), start=300, end=601)]
        self.assertEqual(self.post(*files), (200, {"taken": 2}))
        kept = self.kept()
        self.assertEqual(kept, [(0, 130, S), (130, 300, M), (300, 601, M)])
        self.assertEqual(self.post(*files), (200, {"taken": 2}))
        self.assertEqual(self.kept(), kept)

    def test_each_computer_brings_a_log_of_its_own(self):
        other = self.paired("desk")
        self.post(sent((0, SHEET)))
        self.post(sent((0, MAIL)), token=self.tokens["desk"])
        self.assertEqual((self.kept(), self.kept(other)), ([(0, 300, S)], [(0, 300, M)]))

    def test_a_day_without_a_server_comes_in_one_request_and_is_not_called_recorded(self):
        """The log is there before the recordings of its time, which are much larger."""
        files = [sent((at, SHEET), (at + 100, MAIL), start=at, end=at + P + 1)
                 for at in range(0, 8 * 3600, P)]
        self.assertEqual(self.post(*files), (200, {"taken": 96}))
        kept = self.kept()
        self.assertEqual((len(kept), kept[0], kept[-1]),
                         (192, (0, 100, S), (8 * 3600 - P + 100, 8 * 3600 + 1, M)))
        self.assertTrue(all(one[1] == other[0] for one, other in zip(kept, kept[1:])))
        self.assertEqual(self.service.timeline("acme", {}), {"stretches": []})


class Untouched(Requests):
    """The times without a key and the mouse, which a stretch can have beside its rows."""

    def test_they_are_kept_with_the_windows(self):
        one = {**sent((0, MAIL)), "untouched": [[T0 + 20.5, T0 + 130], [T0 + 150, T0 + 300]]}
        self.assertEqual(self.post(one, sent((300, MAIL), start=300, end=600)),
                         (200, {"taken": 2}))
        self.assertEqual(self.untouched(), [(20.5, 130), (150, 300)])

    def test_one_without_a_window_is_kept_and_none_goes_on_into_it(self):
        """Nobody was at a bare desktop. What was in front before ended with its own stretch."""
        bare = {**sent(start=200), "untouched": [[T0 + 140, T0 + 290]]}
        self.assertEqual(self.post({**sent((0, MAIL), end=200), "untouched": []}, bare),
                         (200, {"taken": 2}))
        self.assertEqual((self.kept(), self.untouched()), ([(0, 200, M)], [(140, 290)]))

    def test_one_that_cannot_be_read_is_passed_over_and_costs_no_window(self):
        """So a later JobOS can say more of such a time, and this one still takes its windows."""
        right = [T0 + 20, T0 + 130]
        for number, wrong in enumerate((
                None, SECRET, 5, {"0": right}, [None], [SECRET], [5], [{}], [[]], [right[:1]],
                [[*right, 5]], [right[::-1]], [[None, T0]], [[T0, SECRET]], [[True, T0]],
                [[-1, T0]], [[T0, LATEST + 1]], [[T0, 10 ** 400]], [[math.nan, T0]],
                [[T0, math.inf]])):
            with self.subTest(wrong=wrong):
                client = self.paired(f"computer {number}")
                token = self.tokens[client.name]
                self.assertEqual(self.post({**sent((0, MAIL)), "untouched": wrong}, token=token),
                                 (200, {"taken": 1}))
                self.assertEqual((self.kept(client), self.untouched(0, 900, client)),
                                 ([(0, 300, M)], []))
                # Only a list says that the computer tells it at all.
                self.assertEqual(self.untouched(0, 900, client, touched=True),
                                 [(0, 300)] if isinstance(wrong, list) else [])
                if isinstance(wrong, list):
                    self.post({**sent((0, MAIL)), "untouched": [*wrong, right]}, token=token)
                    self.assertEqual(self.untouched(0, 900, client), [(20, 130)])


class Damaged(Requests):
    def test_a_damaged_file_does_not_hold_up_the_others(self):
        """The answer names it by its place, which is counted from 0."""
        before, after = sent((0, SHEET), end=200), sent((300, MAIL), start=300, end=500)
        for number, wrong in enumerate(damaged()):
            with self.subTest(number=number, wrong=str(wrong)[:200]):
                self.take(self.log(end=300), self.log(start=300, end=600))
                self.assertEqual(self.post(before, wrong, after),
                                 (200, {"taken": 2, "damaged": [1]}))
                self.assertEqual(self.kept(), [(0, 200, S), (300, 500, M)])
        self.assertEqual(self.post(None, before, {}), (200, {"taken": 1, "damaged": [0, 2]}))

    def test_what_a_computer_can_send_is_not_damaged(self):
        long, kept = "x" * 301 + SECRET, "x" * 300
        for rows, wanted in (
                ([], []),
                ([[T0, "calc", "Calc", None]], [("calc", "Calc", None)]),       # it keeps no titles
                ([[T0, "", "", ""]], [("", "", "")]),
                ([[T0, long, long, long]], [(kept, kept, kept)]),
                # Half of a surrogate pair, which JSON can spell and the records cannot hold.
                ([[T0, "calc", "Calc", "a\ud83d"]], [("calc", "Calc", "a?")]),
                ([[T0, "calc", "Calc", "\U0001f642" * 301]],
                 [("calc", "Calc", "\U0001f642" * 300)])):
            with self.subTest(rows=str(rows)[:100]):
                self.assertEqual(self.post({"from": T0, "to": T0 + 300, "rows": rows}),
                                 (200, {"taken": 1}))
                self.assertEqual([tuple(row) for row in self.store._all(
                    "SELECT app, name, title FROM front")], wanted)
        self.assertEqual(self.post({**sent((0, SHEET)), "note": "of a newer client"},
                                   sent((0, SHEET), start=0, end=0),
                                   {"from": 0, "to": LATEST, "rows": []}), (200, {"taken": 3}))

    def test_a_title_of_400_characters_is_kept_at_300_and_no_answer_is_another_one(self):
        """The rows of the log cut it, and of an endless one the request reads no more than is
        needed for that."""
        title = "".join(chr(0x4e00 + number) for number in range(front_api.BOUND + 1))
        answers = []
        for length in (300, 301, 400, front_api.BOUND, front_api.BOUND + 1):
            answers.append((self.post(sent((0, SHEET), (100, ("calc", "Calc", title[:length])))),
                            self.kept()))
        self.assertEqual(answers, [((200, {"taken": 1}), [(0, 100, S), (100, 300, title[:300])])]
                         * 5)
        [row] = front_api._stretch(sent((0, ("calc", "Calc", title)))).rows
        self.assertEqual(row[3], title[:front_api.BOUND])
        self.assertGreater(front_api.BOUND, front.LONGEST)

    def test_nothing_of_a_title_is_in_an_answer_or_in_the_log_of_the_server(self):
        good = sent((0, ("calc", "Calc", SECRET)))
        with self.assertLogs(level="DEBUG") as logged:
            answers = [self.post(good, wrong) for wrong in damaged()]
            answers += [self.ask("POST", "/v1/front", self.token, body) for body in (
                {"stretches": SECRET}, {"stretches": {"0": good}}, [good], SECRET,
                json.dumps(good).encode()[:-1], {"stretches": [good] * 201})]
            self.store._connection.execute("PRAGMA query_only = 1")
            answers.append(self.post(good))
        self.assertIn('"POST /v1/front HTTP/1.1" 507', "\n".join(logged.output))
        self.assertNotIn("words that nobody", "\n".join(logged.output) + json.dumps(answers))


class Refused(Requests):
    def test_a_request_has_200_files_or_256_KiB_at_the_most(self):
        one = sent()
        self.assertEqual(self.post(*[one] * 200), (200, {"taken": 200}))
        self.assertEqual(self.refused({"stretches": [one] * 201}), (413, "too_large"))
        body = json.dumps({"stretches": [sent((0, SHEET))]}).encode()
        largest = body + b" " * (256 * 1024 - len(body))
        self.assertEqual(self.ask("POST", "/v1/front", self.token, largest), (200, {"taken": 1}))
        self.assertEqual(self.refused(largest + b" "), (413, "too_large"))

    def test_a_request_without_a_list_of_stretches_is_refused(self):
        for body in ({}, {"stretches": None}, {"stretches": sent()}, {"stretches": "none"}):
            with self.subTest(body=body):
                self.assertEqual(self.refused(body), (400, "bad_request"))

    def test_a_server_that_cannot_write_keeps_nothing_and_takes_the_request_later(self):
        """The computer keeps its files for as long as it gets no answer that takes them."""
        files = [sent((0, SHEET)), sent((300, MAIL), start=300, end=600)]
        self.store._connection.execute("PRAGMA query_only = 1")
        with self.assertLogs("jobos.server", "ERROR"):
            status, answer = self.post(*files)
        self.assertEqual((status, answer["error"], self.kept()), (507, "storage", []))
        self.store._connection.execute("PRAGMA query_only = 0")
        self.assertEqual(self.post(*files), (200, {"taken": 2}))
        self.assertEqual(self.kept(), [(0, 300, S), (300, 600, M)])

    def test_the_document_lists_every_refusal_and_gives_the_answers(self):
        """`docs/protocol.md` is held to this listener, as `tests/test_protocol.py` holds it for the
        other requests."""
        section = protocol.requests()["POST /v1/front"]
        good, ended = {"stretches": [sent((0, SHEET))]}, {}
        for how in ("revoked", "left"):
            one = self.paired(how)
            (self.store.revoke if how == "revoked" else self.store.leave)(one.id)
            ended[how] = self.tokens[how]
        self.assertEqual({
            self.refused(good, "wrong"), self.refused(good, ended["revoked"]),
            self.refused(good, ended["left"]), self.refused(b"not JSON"), self.refused({}),
            self.refused({"stretches": [sent()] * 201})}, protocol.refusals(section))
        example, answer = map(json.loads, protocol.blocks(section, "json"))
        status, had = self.ask("POST", "/v1/front", self.token, example)
        self.assertEqual((protocol.answers(section), had), ({status}, {"taken": 1}))
        [stretch] = example["stretches"]
        self.assertEqual([(row["start"], row["app"], row["name"], row["title"])
                          for row in self.store._all("SELECT * FROM front ORDER BY start")],
                         [tuple(row) for row in stretch["rows"]])
        self.assertEqual({cells[0].strip("`") for cells in protocol.rows(section, "Field")},
                         set(stretch))
        self.assertEqual(self.post(sent(), None, sent()), (200, answer))
        said = " ".join(section.split())
        self.assertIn("up to 200 stretches", said)
        self.assertIn("A stretch counts for 310 seconds at the most", said)
        self.assertIn("300 characters", said)
        self.assertEqual((front_api.STRETCHES, front.REACH, front.LONGEST), (200, 310, 300))
        common = " ".join(protocol.sections()["What every request has in common"].split())
        self.assertIn("that of `front` is one of at most 256 KiB", common)
        self.assertEqual(front_api.BODY_BYTES, 256 * 1024)


if __name__ == "__main__":
    unittest.main()
