"""The owner's request for the windows that were in front, `GET /v1/owner/jobs/<job>/front`."""

import json
import socket
import unittest
from unittest import mock
from urllib.parse import urlencode

from jobos.server import front_api
from jobos.server.text_search import LATEST
from tests import front_case, test_text_api
from tests.care_records_case import P, T0
from tests.front_case import MAIL, NOTES, OUT, SHEET

OWNER = "the owner's token"
FRONT = "/v1/owner/jobs/acme/front"
S, M, N = (window[2] for window in (SHEET, MAIL, NOTES))
DAY = 24 * 3600


class Asked(front_case.Case):
    def setUp(self):
        super().setUp()
        self.listening()

    def get(self, start: float = 0, end: float = 300, path: str = FRONT, **more) -> dict:
        """The answer about a stretch, which is given in seconds after `T0`."""
        query = urlencode({"start": T0 + start, "end": T0 + end, **more}, doseq=True)
        status, answer = self.ask("GET", f"{path}?{query}", OWNER)
        self.assertEqual(status, 200, answer)
        self.assertEqual(sorted(answer), ["application", "windows"])
        return answer

    def titles(self, *stretch, **more) -> list:
        return [window["title"] for window in self.get(*stretch, **more)["windows"]]

    def refused(self, query: str, path: str = FRONT) -> str:
        """The sentence with which a query is refused as one that cannot be answered."""
        status, answer = self.ask("GET", f"{path}?{query}", OWNER)
        self.assertEqual((status, answer.get("error")), (400, "bad_query"), answer)
        return answer["message"]


class Windows(Asked):
    def test_the_answer_has_the_windows_of_a_stretch_in_the_order_of_time(self):
        self.take(self.log((0, SHEET), (100.5, MAIL)), self.log((300, MAIL), start=300, end=600))
        self.assertEqual(self.get(50, 400), {"application": None, "windows": [
            {"client": self.client.id, "start": T0 + 50, "until": T0 + 100.5, "app": "calc",
             "name": "LibreOffice Calc", "title": S, "left_out": False},
            {"client": self.client.id, "start": T0 + 100.5, "until": T0 + 400, "app": "mail",
             "name": "Mail", "title": M, "left_out": False}]})
        self.assertEqual(self.get(600, 700), {"application": None, "windows": []})

    def test_the_answer_for_the_windows_has_no_name_for_a_stretch_that_was_left_out(self):
        self.take(self.log((0, OUT)))
        self.assertEqual(self.get()["windows"], [
            {"client": self.client.id, "start": T0, "until": T0 + 300, "app": None, "name": None,
             "title": None, "left_out": True}])

    def test_a_moment_can_have_a_fraction(self):
        self.take(self.log((0, SHEET)))
        [window] = self.get(10.25, 20.125)["windows"]
        self.assertEqual((window["start"], window["until"]), (T0 + 10.25, T0 + 20.125))

    def test_what_a_computer_brings_is_in_the_answer_until_it_is_deleted(self):
        body = {"stretches": [{"from": T0 + at, "to": T0 + at + P, "rows": [[T0 + at, *window]]}
                              for at, window in ((0, SHEET), (P, MAIL), (2 * P, NOTES))]}
        self.assertEqual(self.ask("POST", "/v1/front", self.tokens["laptop"], body)[0], 200)
        self.assertEqual(self.titles(0, 3 * P), [S, M, N])
        self.delete(T0 + P + 50, T0 + P + 60)
        self.assertEqual(self.titles(0, 3 * P), [S, N])


class Narrowed(Asked):
    def test_client_names_the_pairings_and_without_it_every_computer_of_the_job_is_meant(self):
        other = self.paired("desk")
        self.store.add_job("globex", "Globex")
        elsewhere = self.paired("tablet", job="globex")
        self.take(self.log((0, SHEET)))
        self.take(self.log((10, MAIL)), client=other)
        self.take(self.log((0, NOTES)), client=elsewhere)
        for clients, wanted in ((None, [S, M]), ([other.id], [M]), ([self.client.id], [S]),
                                ([other.id, self.client.id], [S, M]), (["c_nowhere"], []),
                                ([elsewhere.id], []), ([elsewhere.id, other.id], [M])):
            with self.subTest(clients=clients):
                self.assertEqual(self.titles(**({} if clients is None else {"client": clients})),
                                 wanted)
        self.assertEqual(self.titles(path="/v1/owner/jobs/globex/front"), [N])

    def test_app_is_a_part_of_the_applications_name_whatever_its_case(self):
        """Neither one of its identifier nor one of a title. An accent can be typed as a letter
        of its own or together with its letter."""
        cafe = ("bistro", "Caf\u00e9 Planner", "calc of the week")
        self.take(self.log((0, SHEET), (50, MAIL), (100, cafe), (150, OUT), (200, SHEET)))
        for app, wanted in (("calc", [S, S]), ("LIBREOFFICE", [S, S]), ("Office C", [S, S]),
                            (" Mail ", [M]), ("cafe\u0301", [cafe[2]]), ("CAF\u00c9", [cafe[2]]),
                            ("cafe", []), ("bistro", []), ("inbox", []), ("none", []),
                            ("left out", []), ("a", [S, M, cafe[2], S])):
            with self.subTest(app=app):
                answer = self.get(app=app)
                self.assertEqual([window["title"] for window in answer["windows"]], wanted)
                self.assertEqual(answer["application"], app, "what was asked for, as it came")

    def test_of_a_key_that_is_given_twice_the_first_one_counts_and_others_are_passed_over(self):
        self.take(self.log((0, SHEET), (50, MAIL)))
        self.assertEqual(self.titles(app=["mail", "calc"], limit=1), [M])


class Refused(Asked):
    STRETCH = f"start={T0}&end={T0 + 60}"

    def test_a_query_that_a_key_does_not_take(self):
        for query in ("", f"start={T0}", f"end={T0}", f"start={T0}&end={T0}",
                      f"start={T0 + 1}&end={T0}", f"start=now&end={T0}", f"start={T0}&end=",
                      f"start=0&end={LATEST + 1}", f"{self.STRETCH}&client=",
                      f"{self.STRETCH}&app=", f"{self.STRETCH}&app=+%09"):
            with self.subTest(query=query):
                self.assertTrue(self.refused(query))
        self.assertIn("start and end", self.refused(""))

    def test_one_answer_covers_the_longest_month_there_is(self):
        """It has 31 days, and an hour more where the clocks are set back in it."""
        longest = 31 * DAY + 3600
        self.assertEqual(front_api.MONTH, longest)
        self.take(self.log((0, SHEET)))
        self.assertEqual(self.titles(0, longest), [S])
        self.assertIn("31 days", self.refused(f"start={T0}&end={T0 + longest}.001"))

    def test_a_job_that_is_not_there(self):
        status, answer = self.ask("GET", f"/v1/owner/jobs/nowhere/front?{self.STRETCH}", OWNER)
        self.assertEqual((status, answer["error"]), (404, "no_job"))

    def test_nobody_but_the_owner_on_this_computer_may_ask(self):
        path = f"{FRONT}?{self.STRETCH}"
        self.assertEqual(self.ask("GET", path, OWNER)[0], 200)
        for token in (None, "wrong", self.tokens["laptop"]):
            status, answer = self.ask("GET", path, token)
            self.assertEqual((status, answer["error"]), (401, "unauthorized"))
        status, answer = self.ask("GET", path, OWNER, headers={"X-Forwarded-For": "192.0.2.7"})
        self.assertEqual((status, answer["error"]), (403, "owner_is_local"))

    def test_a_page_key_reads_the_windows_and_changes_nothing_of_them(self):
        """Be it one that may change something of the job or one that only reads. No request of the
        page brings a log, and none takes one away."""
        self.take(self.log((0, SHEET), (20, OUT), (40, MAIL)))
        path = f"{FRONT}?{self.STRETCH}"
        wanted = self.ask("GET", path, OWNER)
        self.assertEqual(len(wanted[1]["windows"]), 3)
        kept = self.kept()
        for read_only in (False, True):
            key = self.service.page.exchange(self.service.page.ticket(read_only))
            with self.subTest(read_only=read_only):
                self.assertEqual(self.ask("GET", path, key), wanted)
                for method, address in (("POST", FRONT), ("PUT", FRONT), ("POST", path),
                                        ("POST", "/v1/front")):
                    status, _ = self.ask(method, address, key, {"stretches": []},
                                         headers={"Origin": f"http://127.0.0.1:{self.port}"})
                    self.assertGreaterEqual(status, 400, (method, address))
                self.assertEqual(self.kept(), kept)

    def test_no_other_address_and_no_other_method_is_answered(self):
        for method, path in (("POST", FRONT), ("PUT", FRONT), ("GET", f"{FRONT}/"),
                             ("GET", f"{FRONT}s"), ("GET", f"{FRONT}/1"), ("GET", "/v1/front")):
            with self.subTest(method=method, path=path):
                status, answer = self.ask(method, f"{path}?{self.STRETCH}", OWNER)
                self.assertEqual((status, answer["error"]), (404, "not_found"))


class TheLog(Asked):
    """`app` is what somebody looks for. The server's log has nothing of it, also of a request that
    is refused."""

    WORDS, QUERY = test_text_api.TheLog.WORDS, test_text_api.TheLog.QUERY
    logged, assertKept = test_text_api.TheLog.logged, test_text_api.TheLog.assertKept
    PATH = f"{FRONT}?start={T0}&end={T0 + 60}&app={QUERY}"

    def raw(self, request_line: str) -> None:
        """A request with a line that no library would send. The answer is read to its end."""
        with socket.create_connection(("127.0.0.1", self.port), timeout=60) as connection:
            connection.sendall(request_line.encode("utf-8") + b"\r\nHost: server\r\n\r\n")
            connection.shutdown(socket.SHUT_WR)
            while connection.recv(65536):
                pass

    def test_a_question_that_is_answered_or_refused(self):
        for path, token, status in (
                (self.PATH, OWNER, 200), (self.PATH, "wrong", 401),
                (f"{FRONT}?app={self.QUERY}", OWNER, 400),
                (f"{FRONT}?start={self.QUERY}&end={T0}", OWNER, 400),
                (self.PATH.replace("acme", "nowhere"), OWNER, 404)):
            address = path.partition("?")[0]
            with self.subTest(path=path, token=token):
                self.assertKept(self.logged(self.ask, "GET", path, token),
                                f'"GET {address}?" {status} -')

    def test_no_refusal_names_the_words_again(self):
        for query in (f"app={self.QUERY}", f"start={self.QUERY}&end={T0}",
                      f"start={T0}&end={T0 + 60}&app={self.QUERY}&client="):
            said = self.refused(query)
            for word in self.WORDS:
                self.assertNotIn(word, said)

    def test_a_question_that_fails_inside_the_server(self):
        for error, status, there in ((RuntimeError("no such thing"), 500, "RuntimeError"),
                                     (OSError("the disk is full"), 507, "the disk is full")):
            with self.subTest(status=status), \
                    mock.patch.object(self.store.front, "between", side_effect=error):
                self.assertKept(self.logged(self.ask, "GET", self.PATH, OWNER),
                                f"GET {FRONT}? failed", there, f'"GET {FRONT}?" {status} -')

    def test_a_question_with_a_blank_in_its_address(self):
        """The library that reads the request complains of such a line and repeats it, or its last
        word where it takes that for the version."""
        said = ("a request for a search, for notes, for statements, for a piece of work, "
                "for windows or for a file could not be read")
        for request_line in (f"GET {FRONT}?app={' '.join(self.WORDS)} HTTP/1.1",
                             f"GET {FRONT}?app={' '.join(self.WORDS)}",
                             f"BREW {self.PATH} HTTP/1.1"):
            with self.subTest(request_line=request_line):
                method = request_line.partition(" ")[0]
                self.assertKept(self.logged(self.raw, request_line), said,
                                f'"{method} {FRONT}?" ')

    def test_an_address_that_only_resembles_it_is_written_as_it_was_asked(self):
        for path in (FRONT, f"{FRONT}s?app=one", f"{FRONT}/1?app=one"):
            with self.subTest(path=path):
                self.assertIn(f'"GET {path} HTTP/1.1" ', self.logged(self.ask, "GET", path, OWNER))

    def test_no_title_is_in_it(self):
        self.take(self.log((0, ("calc", "Calc", " ".join(self.WORDS)))))
        self.assertKept(self.logged(self.get))
        self.assertEqual(json.dumps(self.get()).count(self.WORDS[0]), 1)


if __name__ == "__main__":
    unittest.main()
