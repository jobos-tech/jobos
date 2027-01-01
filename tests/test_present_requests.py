"""The request about the last minutes, asked of a real listener, and a server that is ended while
somebody waits for its answer. What is waited for is in `tests/test_present.py`.
"""

import http.client
import json
import os
import threading
import time
import unittest
from unittest import mock

from jobos import files, hermes, paths, ring
from jobos.client import pairing
from jobos.client.recorder import supervisor
from jobos.server import app, present, run
from tests.care_records_case import P, T0, WAIT, Doing
from tests.present_case import SAYS, Case
from tests.test_asking_requests import QUESTIONS, Asked
from tests.test_hermes_plugin import local
from tests.test_hermes_plugin_answers import TOKEN
from tests.test_mcp_frame import Program
from tests.test_mcp_tools import registered
from tests.text_pass_case import line

OWNER = "the owner's token"
NOW = "/v1/owner/jobs/acme/now"


def ask(address, method="POST", path=NOW, body=None, token=OWNER, **more):
    """The status of one request and its answer."""
    connection = http.client.HTTPConnection(*address[:2], timeout=WAIT)
    try:
        connection.request(method, path, None if body is None else json.dumps(body),
                           {"Authorization": f"Bearer {token}", **more})
        response = connection.getresponse()
        return response.status, json.loads(response.read())
    finally:
        connection.close()


class Requests(Case):
    def setUp(self):
        super().setUp()
        self.service.present = self.present
        self.service.film_arrived = self.reading.wake
        self.server = app.make_server(self.service)
        self.addCleanup(self.server.server_close)
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(self.server.shutdown)

    def ask(self, body=None, **more):
        return ask(self.server.server_address, body=body, **more)

    def test_the_answer_says_up_to_when_it_is_there(self):
        status, told = self.ask({"wait": 30, "for": "picture"})
        self.assertEqual((status, told), (200, {"now": T0 + 102.25, "computers": [
            {"client": self.studio.id, "up_to": T0 + 100, "why": None}]}))

    def test_it_can_be_about_some_of_the_computers(self):
        status, told = self.ask({"wait": 30, "for": "picture", "clients": ["c_gone"]})
        self.assertEqual((status, told), (200, {"now": T0 + 100, "computers": []}))
        self.assertFalse(self.asked_for.exists())

    def test_no_request_waits_longer_than_half_a_minute(self):
        self.obeys = False
        before = self.ticks.now
        self.assertEqual(self.ask({"wait": 10 ** 9, "for": "picture"})[0], 200)
        self.assertAlmostEqual(self.ticks.now - before, 30)

    def test_a_search_finds_what_stands_in_the_film_that_is_being_recorded(self):
        """By the tool of the plugin. A word that is nowhere makes the person wait for the film once
        in a minute."""
        self.reader_works()
        with self.store.transaction() as db:    # it was paired before the film began
            db.execute("UPDATE clients SET created_at = ?", (T0,))
        self.store.report(self.studio.id, {"recorder": SAYS | {
            "writing": {ring.VIDEO: ring.segment_name(ring.VIDEO, T0)}}})
        self.service.owner_token, self.service.settings = TOKEN, self.reading.settings
        (self.tmp / "token").write_text(TOKEN, encoding="utf-8")
        search = registered({"job": "acme", "token_file": str(self.tmp / "token"),
                             "server": f"http://127.0.0.1:{self.server.server_address[1]}"})[
            "jobos_search"][2]
        for word, places, waits in (("last", 1, True), ("nowhere", 0, False), ("last", 1, False)):
            with self.subTest(word=word):
                before = self.ticks.now
                answer = json.loads(search({"words": word}))
                self.assertEqual(len(answer["places"]), places, answer)
                self.assertIs(0 < self.ticks.now - before < 15, waits)
                self.assertEqual(len(self.requests), 1)

    def test_without_a_wait_it_answers_at_once(self):
        before = self.ticks.now
        self.assertEqual(self.ask({"for": "words"})[0], 200)
        self.assertEqual(self.ticks.now, before)
        self.assertTrue(self.asked_for.exists())

    def test_it_says_from_when_on_it_asks(self):
        """The film of the period before is not read, and lies before the last minute."""
        self.film, self.runs = None, False
        self.recorded(-1)
        name = self.recorded(0, ended=100)
        self.texts.write(self.texts.due(1, 7), "hooked 1.0", size=[1, 1],
                         chosen=[[0, 0, 1000, 1]], read=[[0, []]])
        self.assertIsNotNone(self.read(name))
        for more, up_to in (({"from": T0 + 40}, T0 + 100), ({"from": T0 + 40.5}, T0 + 100),
                            ({"from": T0 - 10}, None), ({"from": None}, None), ({}, None)):
            with self.subTest(more=more):
                status, told = self.ask({"for": "words", **more})
                self.assertEqual((status, told["computers"][0]["up_to"]), (200, up_to))

    def test_what_is_no_such_question_is_refused_and_asks_nobody(self):
        for body in ({}, {"for": "sound"}, {"for": ["words"]}, {"for": "words", "wait": "30"},
                     {"for": "words", "wait": -1}, {"for": "words", "wait": True},
                     {"for": "words", "wait": None},
                     {"for": "words", "clients": self.studio.id}, {"for": "words", "clients": 7},
                     {"for": "words", "from": "1773483400"}, {"for": "words", "from": -1},
                     {"for": "words", "from": True}):
            with self.subTest(body=body):
                status, told = self.ask(body)
                self.assertEqual((status, told["error"]), (400, "bad_request"))
        for name in ("wait", "from"):       # Python writes it, and it is no JSON
            status, told = self.ask({"for": "words", name: float("nan")})
            self.assertEqual((status, told["error"]), (400, "bad_json"))
        self.assertFalse(self.asked_for.exists())

    def test_no_film_is_closed_for_a_picture_that_no_agent_is_given(self):
        """By the setting of the job. The words are to be had as ever."""
        self.store.job_settings.change("acme", {"agent_pictures": False}, "command")
        status, told = self.ask({"wait": 30, "for": "picture"})
        self.assertEqual((status, told["error"]), (409, "pictures_off"))
        self.assertFalse(self.asked_for.exists())
        self.assertEqual(self.ask({"for": "words"})[0], 200)

    def test_other_addresses_jobs_and_ways_of_asking(self):
        self.assertEqual(self.ask({"for": "words"}, path="/v1/owner/jobs/initech/now")[1]["error"],
                         "no_job")
        self.assertEqual(self.ask(method="GET")[0], 404)
        self.assertEqual(self.ask({"for": "words"}, path=NOW + "/")[0], 404)
        self.assertEqual(self.ask({"for": "words"}, token="another")[0], 401)
        self.assertFalse(self.asked_for.exists())

    def test_the_page_cannot_ask_it(self):
        """The server does so for it, once a question was taken."""
        host, port = self.server.server_address[:2]
        key = self.service.page.exchange(self.service.page.ticket(False))
        status, _told = self.ask({"for": "picture"}, token=key, Origin=f"http://{host}:{port}")
        self.assertEqual(status, 403)
        self.assertFalse(self.asked_for.exists())

    def test_a_server_that_answers_for_no_last_minutes_does_not_know_the_address(self):
        """As one from before."""
        self.service.present = None
        status, told = self.ask({"for": "picture"})
        self.assertEqual((status, told["error"]), (404, "not_found"))

    def test_it_leaves_no_line_among_the_reads(self):
        self.ask({"for": "picture"}, **{"X-JobOS-Agent": "Claude Code"})
        self.store.reads.write()
        self.assertEqual(self.store.reads.asked("acme", [0, 2_000_000_000])["agents"], [])

    def test_a_film_that_arrives_wakes_the_reading_and_a_sound_does_not(self):
        for track, wakes in (("v", True), ("a", False)):
            with self.subTest(track=track):
                self.reading._woken.clear()
                self.deliver(self.studio, T0 - 2 * P, T0 - P, track=track)
                self.assertEqual(self.reading._woken.is_set(), wakes)


class OnThePage(Asked):
    def setUp(self):
        super().setUp()
        self.service.present = mock.Mock(spec=present.Present)

    def test_a_question_has_the_last_minutes_sent(self):
        self.send("POST", QUESTIONS, {"question": "tell a"}, token=self.key)
        self.assertEqual(self.service.present.mock_calls, [mock.call.ask("acme")])

    def test_one_that_is_refused_and_a_look_at_the_answers_do_not(self):
        self.send("POST", QUESTIONS, {}, token=self.key)
        self.send("POST", "/v1/owner/jobs/globex/questions", {"question": "tell a"}, token=self.key)
        self.send("GET", QUESTIONS, token=self.key)
        self.assertEqual(self.service.present.mock_calls, [])

    def test_a_server_without_them_answers_as_before(self):
        self.service.present = None
        status, *_ = self.send("POST", QUESTIONS, {"question": "tell a"}, token=self.key)
        self.assertEqual(status, 201)


class TheServer(Case):
    """`run.serve` with the recorder of its own computer, which records and closes no film."""

    def setUp(self):
        super().setUp()
        patch = mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.tmp)})
        patch.start()
        self.addCleanup(patch.stop)
        self.dirs = paths.prepare(paths.dirs())
        self.pairs("studio", self.studio)
        self.records(**SAYS)
        (self.dirs.config / "server.json").write_text(json.dumps(
            {"min_free_gb": 0, "transcribe": {"engine": "off"}, "ffmpeg": "ffmpeg"}
            | self.reading.settings))
        self.stop, ready, made = threading.Event(), threading.Event(), []
        begun = app.Service.__init__

        def init(service, *given, **more):
            begun(service, *given, **more)
            made.append(service)

        with mock.patch.object(app.Service, "__init__", init):
            self.serving = Doing(run.serve, self.dirs, "127.0.0.1:0", stop=self.stop, ready=ready)
            self.addCleanup(self.serving.ended)
            self.addCleanup(self.stop.set)
            self.assertTrue(ready.wait(WAIT), self.serving.error)
        [self.served] = made

    def test_one_that_is_ended_while_somebody_waits_ends_as_soon_as_ever(self):
        asked = supervisor.film_request(self.dirs.state)
        waits = Doing(self.served.present.told, "acme", present.WORDS, 30)
        until = time.monotonic() + WAIT
        while not asked.is_file():
            self.assertLess(time.monotonic(), until)
            time.sleep(0.02)
        began = time.monotonic()
        self.stop.set()
        self.assertTrue(waits.ended())
        self.assertEqual(waits.answer["computers"][0]["why"], "late")
        self.assertTrue(self.serving.ended())
        self.assertLess(time.monotonic() - began, 10)
        self.assertIsNone(self.serving.error)
        while left := [one.name for one in threading.enumerate() if one.name.startswith("jobos-")]:
            self.assertLess(time.monotonic() - began, WAIT, left)
            time.sleep(0.02)

    def test_it_wakes_the_reading_and_answers_with_what_it_has(self):
        self.assertEqual(self.served.film_arrived.__name__, "wake")
        told = self.served.present.told("acme", present.PICTURE, 0)
        self.assertEqual(told["computers"], [
            {"client": self.studio.id, "up_to": None, "why": "late"}])

    def test_an_agent_has_the_newest_words_and_is_told_what_is_missing_before_them(self):
        """By the tool of the plugin and by `jobos mcp`. Of the five pictures of the period before
        this one, the newest is read when the wait is over."""
        self.now = time.time()
        start = int(self.now) // P * P - P
        self.deliver(self.studio, start, start + 299)
        self.assertTrue(self.texts.write(
            self.texts.due(1, 7), "hooked 1.0", size=[1920, 1080],
            chosen=[[at, at, at + 60000, 1] for at in range(0, 300000, 60000)],
            read=[[240000, [line("violet meadow")]]]))
        asked = {"minutes": 15}
        with mock.patch.object(present, "LONGEST", 0):
            by_the_plugin = json.loads(registered(hermes.settings(self.dirs, "acme"))[
                "jobos_activity"][2](asked))
            result = Program(self, self.tmp).ask(
                "tools/call", {"name": "jobos_activity", "arguments": asked})["result"]
        for answer in by_the_plugin, json.loads(result["content"][0]["text"]):
            self.assertIn("violet meadow", answer["text"])
            self.assertTrue(answer["note"].startswith(
                f"The screen is read up to {local(start + 299)}, but some pictures before that are "
                "not read yet. What is missing is on its way, and is there soon after "),
                answer["note"])


if __name__ == "__main__":
    unittest.main()
