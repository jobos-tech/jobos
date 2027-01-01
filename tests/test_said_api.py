"""The owner's request about what was said in a job's meetings (`jobos.server.said_search.owner`),
asked of a real listener: what it answers, that it refuses what the search of the screens refuses,
who may ask it, and that the server's log gets no word that somebody searched for."""

import unittest
from unittest import mock
from urllib.parse import urlencode

from jobos.server import engines, said_search
from tests import test_text_api
from tests.said_case import Meetings, turn
from tests.text_search_case import T0

DAY = 24 * 3600
JOB = "/v1/owner/jobs/acme"
SAID = f"{JOB}/said"


class Asked(Meetings, test_text_api.Asked):
    """`get("said", ...)` asks the request."""


class TheRequest(Asked):
    def test_it_answers_with_the_places_the_word_to_go_on_with_and_what_is_missing(self):
        self.meeting(T0 - DAY, state="waiting")
        meeting = self.meeting(T0, (5.2, "them", "The budget has to be with me by Friday.", 5.8),
                               (30, "me", "And the budget of June?"), (45, "them", "Budgets, yes."),
                               (62.9, "me", "So two budgets."), (900, "me", "The budget is out."))
        first = {
            "client": self.studio.id, "meeting": meeting, "from": T0 + 5.2, "to": T0 + 66.9,
            "at": T0 + 5.2, "more_turns": 1, "left_out": 0, "then_missing": None,
            "then": [turn(T0 + 62.9, "me", "So two budgets.")],
            "turns": [turn(T0 + 5.2, "them", "The budget has to be with me by Friday.", 5.8),
                      turn(T0 + 30, "me", "And the budget of June?"),
                      turn(T0 + 45, "them", "Budgets, yes.")]}
        last = {"client": self.studio.id, "meeting": meeting, "from": T0 + 900, "to": T0 + 904,
                "at": T0 + 900, "turns": [turn(T0 + 900, "me", "The budget is out.")],
                "more_turns": 0, "left_out": 0, "then": [], "then_missing": None}
        missing = {"meetings": 2, "without": 1, "in_part": 0, "open": 0, "open_until": [],
                   "sentence": engines.choose(self.service.settings)[1]}
        self.assertEqual(self.get("said", words="budget"),
                         {"places": [last, first], "next": None, "missing": missing})
        after = f"{T0 + 900}000:{self.studio.id}:{meeting}"
        self.assertEqual(self.get("said", words="budget", limit=1),
                         {"places": [last], "next": after, "missing": missing})
        self.assertEqual(self.get("said", words="budget", limit=1, next=after),
                         {"places": [first], "next": None, "missing": missing})

    def test_its_words_are_read_as_an_address_writes_them(self):
        self.meeting(T0, (0, "me", "Caf\u00e9 at 100% & more + \"done\""), (900, "me", "cafe"))
        for words in ("caf%C3%A9", "CAF%C3%89+100%25", "caf%c3%a9%20%20100%25", "cafe%CC%81",
                      "%26+%2B+%22done%22", "%09100%25%0A"):
            with self.subTest(words=words):
                status, answer, _ = self.ask(f"{SAID}?words={words}")
                self.assertEqual((status, [place["from"] - T0 for place in answer["places"]]),
                                 (200, [0]))
        for words in ("caf%C3%A9+200%25", "caf%FF", "%00"):
            with self.subTest(words=words):
                status, answer, _ = self.ask(f"{SAID}?words={words}")
                self.assertEqual((status, answer["places"]), (200, []))

    def test_every_key_narrows_the_answer(self):
        laptop, desk = self.paired("laptop"), self.paired("desk")
        for number, client in enumerate((self.studio, laptop, desk)):
            self.meeting(T0 + number * DAY, (0.5, "me", "One."), (900, "me", "One."), client=client)
        for query, begun, meetings in (
                ({}, (2, 1, 0), 3), ({"start": T0 + DAY}, (2, 1), 2),
                ({"end": f"{T0 + DAY}.5"}, (0,), 2), ({"end": f"{T0 + DAY}.501"}, (1, 0), 2),
                ({"start": T0 + 4.499, "end": T0 + 60}, (0,), 1),
                ({"start": T0 + 4.5, "end": T0 + 60}, (), 1),
                ({"client": laptop.id}, (1,), 1), ({"client": [laptop.id, desk.id]}, (2, 1), 2),
                ({"client": "c_000000000000"}, (), 0), ({"start": 0, "end": 32503680000}, (2, 1, 0),
                                                        3)):
            with self.subTest(query=query):
                answer = self.get("said", words="one", **query)
                self.assertEqual([(place["from"] - T0) // DAY for place in answer["places"]
                                  if (place["from"] - T0) % DAY < 1], list(begun))
                self.assertEqual(answer["missing"]["meetings"], meetings)

    def test_twenty_places_are_given_unless_it_asks_for_another_number(self):
        self.meeting(T0, *((100 * number, "me", "One.") for number in range(130)), lasts=4 * 3600)
        for query, given in (({}, 20), ({"limit": 1}, 1), ({"limit": 100}, 100)):
            with self.subTest(query=query):
                self.assertEqual(len(self.get("said", words="one", **query)["places"]), given)

    def test_what_recognition_lacks_is_said_by_the_settings_of_the_server(self):
        self.meeting(T0, state="waiting")
        self.service.settings = {"transcribe": {"engine": "off"}}
        sentence = self.get("said", words="one")["missing"]["sentence"]
        self.assertIn("turned off", sentence)
        [listed] = self.ask(f"{JOB}/meetings")[1]["meetings"]
        self.assertEqual(listed["reason"], sentence)


class Refusals(Asked):
    def test_it_refuses_what_the_search_of_the_screens_refuses_and_in_the_same_words(self):
        wrong = [*test_text_api.Refusals.WRONG["search"], "words=one&start=5&end=5",
                 "words=one&start=6&end=5", "limit=0&words=one&client="]
        wrong += [urlencode({"words": "one", key: value}) for key in ("start", "end")
                  for value in test_text_api.Refusals.MOMENTS]
        for query in wrong:
            with self.subTest(query=query[:60]):
                status, answer, _ = self.ask(f"{SAID}?{query}")
                self.assertEqual((status, answer["error"]), (400, "bad_query"))
                self.assertEqual((status, answer), self.ask(f"{JOB}/search?{query}")[:2])

    def test_a_word_to_go_on_with_is_not_one_of_the_other_search(self):
        """So nobody goes on in the one with what the other gave."""
        meeting = self.meeting(T0, (0, "me", "One."))
        for address, after in (("search", f"{T0}000:{self.studio.id}:{meeting}"),
                               ("said", f"{self.studio.id}:{T0}000")):
            with self.subTest(address=address):
                status, answer, _ = self.ask(f"{JOB}/{address}?words=one&next={after}")
                self.assertEqual((status, answer["error"]), (400, "bad_query"))

    def test_a_job_that_is_not_there(self):
        status, answer, _ = self.ask("/v1/owner/jobs/globex/said?words=one")
        self.assertEqual((status, answer["error"]), (404, "no_job"))

    def test_nothing_else_is_answered_at_this_address(self):
        for method, address in (("POST", "said"), ("PUT", "said"), ("GET", "said/"),
                                ("GET", "said/20260314T1400-ab12"), ("GET", "saids")):
            with self.subTest(method=method, address=address):
                status, answer, _ = self.ask(f"{JOB}/{address}?words=one", method=method)
                self.assertEqual((status, answer["error"]), (404, "not_found"))


class WhoMayAsk(Asked):
    def setUp(self):
        super().setUp()
        self.meeting(T0, (0, "me", "One."))
        self.path = f"{SAID}?words=one"

    def test_the_owner_on_this_computer_and_nobody_else(self):
        _, token = self.store.pair(self.store.invite("acme"), "laptop", "linux")
        self.assertEqual(self.ask(self.path)[0], 200)
        for other in (None, "wrong", token):
            status, answer, _ = self.ask(self.path, token=other)
            self.assertEqual((status, answer["error"]), (401, "unauthorized"))
        status, answer, _ = self.ask(self.path, headers={"X-Forwarded-For": "192.0.2.7"})
        self.assertEqual((status, answer["error"]), (403, "owner_is_local"))

    def test_a_page_key_may_ask_it_also_one_that_only_reads(self):
        page = self.service.page
        for name, ticket in (("changes", page.ticket()), ("reads", page.ticket(read_only=True))):
            with self.subTest(key=name):
                status, answer, headers = self.ask(self.path, token=page.exchange(ticket))
                self.assertEqual((status, answer), self.ask(self.path)[:2])
                self.assertEqual((len(answer["places"]), headers["Cache-Control"]), (1, "no-store"))


class TheLog(Asked):
    """What is searched for is what somebody said, and the log has none of it."""

    WORDS, QUERY = test_text_api.TheLog.WORDS, test_text_api.TheLog.QUERY
    logged, raw = test_text_api.TheLog.logged, test_text_api.TheLog.raw
    assertKept = test_text_api.TheLog.assertKept

    def test_a_question_that_is_answered(self):
        self.meeting(T0, (0, "me", " ".join(self.WORDS)))
        path = f"{SAID}?words={self.QUERY}&limit=5"
        self.assertEqual(len(self.ask(path)[1]["places"]), 1)
        key = self.service.page.exchange(self.service.page.ticket())
        for asked in ({}, {"token": key}):
            self.assertKept(self.logged(self.ask, path, **asked), f'"GET {SAID}?" 200 -')

    def test_a_question_that_is_refused(self):
        for path, status in ((f"{SAID}?words={self.QUERY}&limit=0", 400),
                             (f"{SAID}?limit=0&words={self.QUERY}", 400),
                             (f"/v1/owner/jobs/globex/said?words={self.QUERY}", 404)):
            address = path.partition("?")[0]
            self.assertKept(self.logged(self.ask, path), f'"GET {address}?" {status} -')
        path = f"{SAID}?words={self.QUERY}"
        self.assertKept(self.logged(self.ask, path, token="wrong"), f'"GET {SAID}?" 401 -')
        self.assertKept(self.logged(self.ask, path, method="POST"), f'"POST {SAID}?" 404 -')

    def test_a_question_that_fails_inside_the_server(self):
        path = f"{SAID}?words={self.QUERY}"
        for error, status, there in ((RuntimeError("no such thing"), 500, "RuntimeError"),
                                     (OSError("the disk is full"), 507, "the disk is full")):
            with self.subTest(status=status), \
                    mock.patch.object(said_search, "search", side_effect=error):
                self.assertKept(self.logged(self.ask, path), f"GET {SAID}? failed", there,
                                f'"GET {SAID}?" {status} -')

    def test_a_question_with_a_blank_in_its_address(self):
        """The library that reads the request complains of such a line and repeats it."""
        for request_line in (f"GET {SAID}?words={' '.join(self.WORDS)} HTTP/1.1",
                             f"GET {SAID}?words={' '.join(self.WORDS)}",
                             f"BREW {SAID}?words={self.QUERY} HTTP/1.1"):
            with self.subTest(request_line=request_line):
                method = request_line.partition(" ")[0]
                self.assertKept(self.logged(self.raw, request_line), f'"{method} {SAID}?" ')

    def test_every_other_address_is_written_as_it_was_asked(self):
        for path in (f"{JOB}/saids?words=one", SAID, f"{JOB}/frame?at=5&then=/said"):
            with self.subTest(path=path):
                self.assertIn(f'"GET {path} HTTP/1.1" ', self.logged(self.ask, path))


if __name__ == "__main__":
    unittest.main()
