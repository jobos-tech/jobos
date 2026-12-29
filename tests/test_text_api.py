"""The owner's three requests about the words of the recorded screens (`jobos.server.text_api`),
asked of a real listener: what each one answers, what it refuses, who may ask, and that the
server's log gets no word that somebody searched for."""

import json
import socket
import unittest
from unittest import mock
from urllib.parse import urlencode

from jobos.server import digest, text_api, text_search
from tests.text_search_case import FAILED, T0, WAITS, Served, line

HOUR = 3600
DAY = 24 * HOUR
JOB = "/v1/owner/jobs/acme"


class Asked(Served):
    def get(self, address: str, **query) -> dict:
        """The answer to one of the three requests, which has to be one. A list gives its key more
        than once."""
        status, answer, _ = self.ask(f"{JOB}/{address}?{urlencode(query, doseq=True)}")
        self.assertEqual(status, 200, answer)
        return answer

    def told(self, answer: dict) -> dict:
        """An answer as it arrives."""
        return json.loads(json.dumps(answer))


class TheSearch(Asked):
    def test_it_answers_with_the_places_the_word_to_go_on_with_and_the_reading(self):
        notes = [line("north.md - Notes", 34, 700, 18, 144), line("The north shelves", 120, 320)]
        self.shown(T0 + 5, (0, "north"), ended=T0 + 300)
        self.shown(T0 + 600, (0, notes), (4.2, notes, 9.204), (60, "nothing"), ended=T0 + 900)
        self.assertEqual(self.get("search", words="north", limit=1), {
            "places": [{"client": self.studio.id, "at": T0 + 609.204, "moment": f"{T0 + 609}.204",
                        "size": [1920, 1080], "from": T0 + 600, "to": T0 + 660,
                        "title": "north.md - Notes", "more_lines": 0,
                        "lines": [{"text": "The north shelves", "box": [320, 120, 90, 18]}]}],
            "next": f"{self.studio.id}:{T0 + 600}000",
            "reading": {"engine": None, "sentence": self.said(), "computers": [{
                "client": self.studio.id, "skipped": False,
                "recorded": [[T0 + 5, T0 + 300], [T0 + 600, T0 + 900]], "deleted": [],
                "read": [[T0 + 5, T0 + 300], [T0 + 600, T0 + 900]], "in_part": [], "unread": [],
                "failed": [], "read_from": T0 + 5, "read_to": T0 + 900}]}})

    def said(self):
        """What the settings of the server say of the reading on this computer."""
        return text_search.reading(self.store, "acme", self.service.settings)["sentence"]

    def test_a_moment_of_a_picture_has_its_thousandths_and_no_more(self):
        self.shown(T0, (0, "one", 9.207), ended=T0 + 60)
        status, answer, _ = self.ask(f"{JOB}/search?words=one")
        self.assertEqual((status, answer["places"][0]["at"]), (200, 1773496809.207))
        self.assertIn('"at": 1773496809.207', json.dumps(answer))

    def test_its_words_are_read_as_an_address_writes_them(self):
        self.shown(T0, (0, "Caf\u00e9 at 100% & more + \"done\""), (60, "cafe"), ended=T0 + 120)
        for words in ("caf%C3%A9", "CAF%C3%89+100%25", "caf%c3%a9%20%20100%25", "cafe%CC%81",
                      "%26+%2B+%22done%22", "%09100%25%0A"):
            with self.subTest(words=words):
                status, answer, _ = self.ask(f"{JOB}/search?words={words}")
                self.assertEqual((status, [place["from"] - T0 for place in answer["places"]]),
                                 (200, [0]))
        for words in ("caf%C3%A9+200%25", "caf%FF", "%00"):
            with self.subTest(words=words):
                status, answer, _ = self.ask(f"{JOB}/search?words={words}")
                self.assertEqual((status, answer["places"]), (200, []))

    def test_a_stretch_narrows_the_places_and_what_is_said_of_the_reading(self):
        self.shown(T0, (0, "one"), (60, "two"), (120, "one"), ended=T0 + 300)
        self.recorded(T0 + 600, T0 + 900)
        for query, places, recorded in (
                ({}, [[120, 300], [0, 60]], [[0, 300], [600, 900]]),
                ({"start": T0 + 30}, [[120, 300], [30, 60]], [[30, 300], [600, 900]]),
                ({"end": T0 + 200}, [[120, 200], [0, 60]], [[0, 200]]),
                ({"start": T0 + 40, "end": T0 + 100}, [[40, 60]], [[40, 100]]),
                ({"start": f"{T0 + 59}.75", "end": f"{T0 + 60}.5"}, [[59.75, 60]], [[59.75, 60.5]]),
                ({"start": 0, "end": 32503680000}, [[120, 300], [0, 60]], [[0, 300], [600, 900]])):
            with self.subTest(query=query):
                answer = self.get("search", words="one", **query)
                self.assertEqual([[place["from"] - T0, place["to"] - T0]
                                  for place in answer["places"]], places)
                [computer] = answer["reading"]["computers"]
                self.assertEqual([[begins - T0, ends - T0] for begins, ends in
                                  computer["recorded"]], recorded)

    def test_a_client_can_be_given_more_than_once(self):
        laptop, desk = self.paired("laptop"), self.paired("desk")
        for client in (self.studio, laptop, desk):
            self.shown(T0, (0, "one"), ended=T0 + 300, client=client)
        every = {self.studio.id, laptop.id, desk.id}
        for client, there in (([], every), (laptop.id, {laptop.id}),
                              ([laptop.id, desk.id], {laptop.id, desk.id}),
                              ([desk.id, "c_000000000000"], {desk.id}), ("c_000000000000", set())):
            with self.subTest(client=client):
                answer = self.get("search", words="one", client=client)
                self.assertEqual({place["client"] for place in answer["places"]}, there)
                self.assertEqual({one["client"] for one in answer["reading"]["computers"]}, there)

    def test_every_answer_but_the_last_has_the_word_for_the_next_one(self):
        self.shown(T0, *((10 * place, "other" if place % 2 else f"one {place}")
                         for place in range(18)), ended=T0 + 300)
        found, after = [], {}
        while after is not None:
            answer = self.get("search", words="one", limit=4, **after)
            found.append([place["title"] for place in answer["places"]])
            after = answer["next"] and {"next": answer["next"]}
        self.assertEqual(found, [["one 16", "one 14", "one 12", "one 10"],
                                 ["one 8", "one 6", "one 4", "one 2"], ["one 0"]])

    def test_twenty_places_are_given_unless_it_asks_for_another_number(self):
        self.shown(T0, *((place, "one" if place % 2 else "other") for place in range(250)),
                   ended=T0 + 300)
        for query, given in (({}, 20), ({"limit": 1}, 1), ({"limit": 100}, 100)):
            self.assertEqual(len(self.get("search", words="one", **query)["places"]), given)


class TheActivity(Asked):
    """The hour from 14:00, of which the notes stood on the screen, and the mail."""

    def setUp(self):
        super().setUp()
        self.recorded(T0 - 1200, T0 - 900)
        self.shown(T0 + 5, (0, ["north.md - Notes", "The count began at eight."]),
                   (600, ["north.md - Notes", "The count began at eight.", "Aisle 14 is done."]),
                   (1200, ["Mail - user@example.com", "Two pallets went out."]),
                   ended=T0 + 1805)
        self.stretch = {"start": T0, "end": T0 + HOUR}

    def test_it_answers_with_the_text_of_the_stretch(self):
        answer = self.get("activity", **self.stretch)
        self.assertEqual(answer.pop("text").split("\n"), [
            "14:00:05 to 14:20:05  north.md - Notes",
            "  = The count began at eight.",
            "  + Aisle 14 is done.",
            "14:20:05 to 14:30:05  Mail - user@example.com",
            "  = Two pallets went out.",
            "14:30:05 to 15:00:00  (no recording of the screen)"])
        reading = answer.pop("reading")
        self.assertEqual(answer, {**self.stretch, "now": T0 + 7200, "meetings": []})
        self.assertEqual({type(answer[key]) for key in ("start", "end", "now")}, {int})
        self.assertEqual(reading, self.told(text_search.reading(
            self.store, "acme", self.service.settings, T0, T0 + HOUR)))
        self.assertEqual(reading["computers"][0]["unread"], [],
                         "what was recorded before it is not told")

    def test_its_text_is_the_one_of_the_digest_for_the_same_question(self):
        laptop = self.paired("laptop")
        self.shown(T0 + 60, (0, "Weekly planning - Call"), (60, WAITS), (120, FAILED),
                   ended=T0 + 300, client=laptop)
        answer = self.get("activity", start=T0 + 30, end=T0 + 2000, offset=600)
        self.assertEqual(answer["text"], digest.tell(text_search.asked(
            self.store, "acme", {}, T0 + 30, T0 + 2000, self.now, 600)))
        self.assertIn("studio:", answer["text"].split("\n"))
        self.assertIn("laptop:", answer["text"].split("\n"))
        one = self.get("activity", client=laptop.id, **self.stretch)
        self.assertNotIn("Notes", one["text"])
        self.assertEqual([one["client"] for one in one["reading"]["computers"]], [laptop.id])

    def test_its_times_are_those_of_the_one_who_asks(self):
        for query, times in (({}, "14:00:05 to 14:20:05"), ({"offset": 0}, "14:00:05 to 14:20:05"),
                             ({"offset": 90}, "15:30:05 to 15:50:05"),
                             ({"offset": -90}, "12:30:05 to 12:50:05"),
                             ({"offset": 1440}, "14:00:05 to 14:20:05"),
                             ({"offset": -1440}, "14:00:05 to 14:20:05")):
            with self.subTest(query=query):
                answer = self.get("activity", **self.stretch, **query)
                self.assertEqual(answer["text"].split("\n")[0], f"{times}  north.md - Notes")
                self.assertEqual((answer["start"], answer["end"], answer["reading"]["computers"][0]
                                  ["recorded"]), (T0, T0 + HOUR, [[T0 + 5, T0 + 1805]]),
                                 "the moments of the answer are what they are")

    def test_what_is_still_to_come_is_not_missing(self):
        self.now = T0 + 2400.9
        answer = self.get("activity", **self.stretch)
        self.assertEqual(answer["now"], T0 + 2400, "in whole seconds")
        self.assertEqual(answer["text"].split("\n")[-1],
                         "14:30:05 to 14:40:00  (no recording of the screen)")

    def test_its_meetings_are_those_that_overlap_the_stretch(self):
        """Also one that began before it. They go by when they began."""
        laptop, desk = self.paired("laptop"), self.paired("desk")
        for client, spans in ((self.studio, [(-HOUR, 0), (-1800, 60), (1800, 2400)]),
                              (laptop, [(600, 900), (HOUR, HOUR + 60)]), (desk, [(300, 400)])):
            self.store.set_meetings("acme", client.id, 0, [
                {"start": T0 + begins, "end": T0 + ends, "sound": "0" * 64}
                for begins, ends in spans])
        answer = self.get("activity", client=[self.studio.id, laptop.id], **self.stretch)
        self.assertEqual([(meeting["start"] - T0, meeting["client"])
                          for meeting in answer["meetings"]],
                         [(-1800, self.studio.id), (600, laptop.id), (1800, self.studio.id)])
        listed = self.ask(f"{JOB}/meetings")[1]["meetings"]
        for meeting in answer["meetings"]:
            [same] = [one for one in listed if one["id"] == meeting["id"]]
            self.assertEqual(meeting, {key: same[key] for key in meeting})
            self.assertIn(meeting["id"], answer["text"])

    def test_it_covers_the_longest_day_and_no_more(self):
        answer = self.get("activity", start=T0, end=T0 + 25 * HOUR)
        self.assertEqual(answer["end"] - answer["start"], 25 * HOUR)
        status, refused, _ = self.ask(f"{JOB}/activity?start={T0}&end={T0 + 25 * HOUR + 1}")
        self.assertEqual((status, refused["error"]), (400, "bad_query"))
        self.assertIn("25 hours", refused["message"])

    def test_the_first_and_the_last_days_that_a_calendar_has_are_no_error(self):
        """Windows has no date before 1970 and none long after the year 3000."""
        for start, end, offset in ((0, 60, 0), (DAY, DAY + 60, -1440), (0, 60, 1440),
                                   (32503679940, 32503680000, 1440)):
            with self.subTest(start=start, offset=offset):
                self.get("activity", start=start, end=end, offset=offset)


class TheNumbers(Asked):
    def test_it_answers_with_the_numbers_of_each_computer_and_the_reading(self):
        self.shown(T0, (0, "one"), ended=T0 + 300)
        self.shown(T0 + 300, (0, "one"), (60, WAITS), ended=T0 + 600)
        self.recorded(T0 + 600, T0 + 900)
        laptop = self.paired("laptop")
        answer = self.get("text")
        numbers = {"recordings": 3, "read": 1, "in_part": 1, "waiting": 1, "passed_over": 0,
                   "failed": 0, "wordless": 0}
        self.assertEqual(answer["computers"], sorted(
            [{"client": self.studio.id, **numbers},
             {"client": laptop.id, **dict.fromkeys(numbers, 0)}], key=lambda one: one["client"]))
        self.assertEqual(sorted(answer), ["computers", "reading"])
        self.assertEqual(answer["reading"], self.told(text_search.reading(
            self.store, "acme", self.service.settings, self.now - 7 * DAY)))
        self.assertEqual([one["client"] for one in
                          self.get("text", client=laptop.id)["computers"]], [laptop.id])

    def test_without_a_stretch_it_covers_the_days_that_are_read(self):
        for days in (1, 6, 8, 40):
            self.recorded(int(self.now) - DAY * days)
        for query, recordings in (({}, 2), ({"start": 0}, 4), ({"end": T0 - 7 * DAY}, 2),
                                  ({"start": T0 - 10 * DAY, "end": T0 - 2 * DAY}, 2)):
            with self.subTest(query=query):
                [computer] = self.get("text", **query)["computers"]
                self.assertEqual(computer["recordings"], recordings)
        self.service.settings = {"screen_text": {"back_days": 30}}
        self.assertEqual(self.get("text")["computers"][0]["recordings"], 3)

    def test_the_settings_of_the_server_say_what_is_read(self):
        self.service.settings = {"screen_text": {"engine": "off", "skip_computers": ["studio"]}}
        for address, query in (("text", {}), ("search", {"words": "one"}),
                               ("activity", {"start": T0, "end": T0 + 60})):
            reading = self.get(address, **query)["reading"]
            self.assertIn("turned off", reading["sentence"])
            self.assertTrue(reading["computers"][0]["skipped"])


class Refusals(Asked):
    STRETCH = f"start={T0}&end={T0 + 60}"
    MOMENTS = ("now", "", "-1", "1e9", "+5", " 5", "1773496800.1234", "1773496800.", ".5",
               "1_773", "\u0661", "32503680001", "32503680000.001", "9" * 40, "nan", "inf")
    WRONG = {
        "search": ("", "words=", "words=%20+%09", "word=one", "words=one&limit=0",
                   "words=one&limit=101", "words=one&limit=-1", "words=one&limit=ten",
                   "words=one&limit=", "words=one&limit=1.0", "words=one&limit=%D9%A1",
                   "words=one&limit=" + "9" * 40, "words=one&next=", "words=one&next=older",
                   "words=one&next=c_1:", "words=one&client=", "words=one&client=c_1&client=",
                   "words=" + "+".join(f"w{number}" for number in range(998))),
        "activity": ("", f"start={T0}", f"end={T0}", f"{STRETCH}&offset=1441",
                     f"{STRETCH}&offset=-1441", f"{STRETCH}&offset=", f"{STRETCH}&offset=90.5",
                     f"{STRETCH}&offset=+90", f"{STRETCH}&offset=--9", f"{STRETCH}&offset=one",
                     f"{STRETCH}&client=", "start=60&end=120&offset=-2",
                     f"start={T0}&end={T0 + 25 * HOUR}.001"),
        "text": ("client=",)}

    def refused(self, address: str, query: str) -> str:
        """The sentence with which a query is refused as one that cannot be answered."""
        status, answer, _ = self.ask(f"{JOB}/{address}?{query}")
        self.assertEqual((status, answer.get("error")), (400, "bad_query"), answer)
        self.assertEqual(sorted(answer), ["error", "message"])
        return answer["message"]

    def test_a_query_that_a_key_does_not_take(self):
        for address, queries in self.WRONG.items():
            for query in queries:
                with self.subTest(address=address, query=query[:60]):
                    self.refused(address, query)

    def test_a_moment_that_is_none(self):
        for address in ("search", "activity", "text"):
            for key, other in (("start", {"end": 32503680000}), ("end", {"start": 0})):
                for value in self.MOMENTS:
                    query = {"words": "one", key: value, **other}
                    with self.subTest(address=address, key=key, value=ascii(value)):
                        self.assertTrue(self.refused(address, urlencode(query)).startswith(key))

    def test_an_end_that_is_not_after_its_start(self):
        for address in ("search", "activity", "text"):
            for start, end in ((T0, T0), (T0 + 1, T0), (f"{T0}.001", T0)):
                with self.subTest(address=address, start=start, end=end):
                    self.assertIn("after", self.refused(address, urlencode(
                        {"words": "one", "start": start, "end": end})))

    def test_what_a_refusal_says_names_the_key_and_what_it_takes(self):
        for address, query, words in (
                ("search", "words=one&limit=0", ("limit", "1 to 100")),
                ("activity", f"{self.STRETCH}&offset=1441", ("offset", "-1440 to 1440")),
                ("activity", "", ("start and end", "required")),
                ("text", "client=", ("client", "identifier"))):
            with self.subTest(query=query):
                for word in words:
                    self.assertIn(word, self.refused(address, query))

    def test_a_job_that_is_not_there(self):
        for address, query in (("search", "words=one"), ("activity", self.STRETCH), ("text", "")):
            status, answer, _ = self.ask(f"/v1/owner/jobs/globex/{address}?{query}")
            self.assertEqual((status, answer["error"]), (404, "no_job"), address)

    def test_another_jobs_words_are_never_in_an_answer(self):
        self.store.add_job("globex")
        other = self.paired("studio", "globex")
        self.shown(T0, (0, "secret"), ended=T0 + 60, client=other)
        for query in ("", f"&client={other.id}"):
            for address, asked in (("search", "words=secret"), ("activity", self.STRETCH),
                                   ("text", "")):
                status, answer, _ = self.ask(f"{JOB}/{address}?{asked}{query}")
                self.assertEqual(status, 200)
                self.assertNotIn("secret", json.dumps(answer))
                self.assertNotIn(other.id, json.dumps(answer))

    def test_nothing_else_is_answered_at_these_addresses(self):
        for method, address in (("POST", "search"), ("PUT", "activity"), ("POST", "text"),
                                ("GET", "search/"), ("GET", "text/c_1"), ("GET", "activities")):
            with self.subTest(method=method, address=address):
                status, answer, _ = self.ask(f"{JOB}/{address}?words=one&{self.STRETCH}",
                                             method=method)
                self.assertEqual((status, answer["error"]), (404, "not_found"))


class WhoMayAsk(Asked):
    QUERIES = {"search": "words=one", "activity": f"start={T0}&end={T0 + 60}", "text": ""}

    def test_the_owner_on_this_computer_and_nobody_else(self):
        code = self.store.invite("acme")
        _, token = self.store.pair(code, "laptop", "linux")
        for address, query in self.QUERIES.items():
            path = f"{JOB}/{address}?{query}"
            with self.subTest(address=address):
                self.assertEqual(self.ask(path)[0], 200)
                for other in (None, "wrong", token):
                    status, answer, _ = self.ask(path, token=other)
                    self.assertEqual((status, answer["error"]), (401, "unauthorized"))
                status, answer, _ = self.ask(path, headers={"X-Forwarded-For": "192.0.2.7"})
                self.assertEqual((status, answer["error"]), (403, "owner_is_local"))

    def test_a_page_key_reads_the_search_and_the_numbers_and_not_the_activity(self):
        """The page does not show the text of a stretch."""
        self.shown(T0, (0, "one"), ended=T0 + 300)
        key = self.service.page.exchange(self.service.page.ticket())
        for address in ("search", "text"):
            path = f"{JOB}/{address}?{self.QUERIES[address]}"
            status, answer, headers = self.ask(path, token=key)
            self.assertEqual((status, answer), self.ask(path)[:2])
            self.assertEqual((status, headers["Cache-Control"]), (200, "no-store"))
        status, answer, _ = self.ask(f"{JOB}/activity?{self.QUERIES['activity']}", token=key)
        self.assertEqual((status, answer["error"]), (403, "page_reads"))
        status, answer, _ = self.ask(f"{JOB}/search?words=one&limit=0", token=key)
        self.assertEqual((status, answer["error"]), (400, "bad_query"))


class TheLog(Asked):
    """The words that somebody searches for are what stood on a screen, and the server's log has
    none of them."""

    WORDS = ("zebra4711", "quagga")
    QUERY = "+".join(WORDS)

    def logged(self, ask, *asked, **more) -> str:
        """What the server writes into its log while it is asked."""
        with self.assertLogs("jobos.server", "DEBUG") as logged:
            ask(*asked, **more)
        return "\n".join(logged.output)

    def raw(self, request_line: str) -> None:
        """A request with a line that no library would send. The answer is read to its end."""
        with socket.create_connection(self.address, timeout=60) as connection:
            connection.sendall(request_line.encode("utf-8") + b"\r\nHost: server\r\n\r\n")
            connection.shutdown(socket.SHUT_WR)
            while connection.recv(65536):
                pass

    def assertKept(self, log: str, *there: str) -> None:
        for word in self.WORDS:
            self.assertNotIn(word, log)
        for one in there:
            self.assertIn(one, log)

    def test_a_search_that_is_answered(self):
        self.shown(T0, (0, " ".join(self.WORDS)), ended=T0 + 60)
        path = f"{JOB}/search?words={self.QUERY}&limit=5"
        self.assertEqual(len(self.ask(path)[1]["places"]), 1)
        line = f'"GET {JOB}/search?" 200 -'
        self.assertKept(self.logged(self.ask, path), line)
        key = self.service.page.exchange(self.service.page.ticket())
        self.assertKept(self.logged(self.ask, path, token=key), line)

    def test_a_search_that_is_refused(self):
        for path, status in ((f"{JOB}/search?words={self.QUERY}&limit=0", 400),
                             (f"{JOB}/search?limit=0&words={self.QUERY}", 400),
                             (f"/v1/owner/jobs/globex/search?words={self.QUERY}", 404)):
            address = path.partition("?")[0]
            self.assertKept(self.logged(self.ask, path), f'"GET {address}?" {status} -')
        path = f"{JOB}/search?words={self.QUERY}"
        self.assertKept(self.logged(self.ask, path, token="wrong"), f'"GET {JOB}/search?" 401 -')
        self.assertKept(self.logged(self.ask, path, method="POST"), f'"POST {JOB}/search?" 404 -')

    def test_a_search_that_fails_inside_the_server(self):
        path = f"{JOB}/search?words={self.QUERY}"
        for error, status, there in ((RuntimeError("no such thing"), 500, "RuntimeError"),
                                     (OSError("the disk is full"), 507, "the disk is full")):
            with self.subTest(status=status), \
                    mock.patch.object(text_api.text_search, "search", side_effect=error):
                self.assertKept(self.logged(self.ask, path), f"GET {JOB}/search? failed", there,
                                f'"GET {JOB}/search?" {status} -')

    def test_a_search_with_a_blank_in_its_address(self):
        """The library that reads the request complains of such a line and repeats it, or its last
        word where it takes that for the version."""
        for request_line in (f"GET {JOB}/search?words={' '.join(self.WORDS)} HTTP/1.1",
                             f"GET {JOB}/search?words={' '.join(self.WORDS)}",
                             f"GET {JOB}/search?words=' {' '.join(self.WORDS)}' HTTP/1.1",
                             f"GET {JOB}/search?words={self.QUERY}\u00a0 HTTP/1.1",
                             f"BREW {JOB}/search?words={self.QUERY} HTTP/1.1"):
            with self.subTest(request_line=request_line):
                method = request_line.partition(" ")[0]
                self.assertKept(self.logged(self.raw, request_line),
                                f'"{method} {JOB}/search?" ')

    def test_every_other_address_is_written_as_it_was_asked(self):
        for path in (f"{JOB}/timeline?start={T0}", f"{JOB}/activity?start={T0}&end={T0 + 60}",
                     f"{JOB}/text?end={T0}", f"{JOB}/searches?words=one", f"{JOB}/search",
                     f"{JOB}/frame?at=5&then=/search"):
            with self.subTest(path=path):
                self.assertIn(f'"GET {path} HTTP/1.1" ', self.logged(self.ask, path))
        self.assertIn(f"'GET {JOB}/timeline?start=1 2 HTTP/1.1'",
                      self.logged(self.raw, f"GET {JOB}/timeline?start=1 2 HTTP/1.1"))


if __name__ == "__main__":
    unittest.main()
