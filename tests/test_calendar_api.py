"""The two requests about the calendar of a job (`jobos.server.calendar_api`), and what the person
is told of an agent that has read it."""

import http.client
import json
import unittest

from jobos.server import reads
from tests.calendar_case import COUNT, STAND_UP, WEEK, Case, at, said, shifted

START = at("2026-12-28T11:50")
PICTURE = START + 100
ADDRESS = "/v1/owner/jobs/acme/calendar"


class Case(Case):
    def setUp(self):
        super().setUp()
        self.listening()
        self.deliver(self.client, START, START + 299)

    def get(self, query="", headers=None):
        return self.ask("GET", ADDRESS + query, "the owner's token", headers=headers)

    def says(self, given: dict = WEEK, moment=PICTURE, **more):
        return self.ask("POST", ADDRESS, "the owner's token",
                        {**given, "moment": moment, **more})


class WhatWasRead(Case):
    def test_this_week_and_what_is_to_come(self):
        self.keeps()
        self.assertEqual(self.get(), (200, json.loads(json.dumps({
            "now": self.now, "coming": self.calendar.coming("acme", self.now),
            "week": self.week()}))))

    def test_the_week_of_a_day(self):
        self.keeps(shifted(WEEK, 7))
        self.assertEqual(self.get("?week=2027-01-06")[1]["week"], self.week("2027-01-04"))
        self.assertEqual(self.get()[1]["week"]["state"], "unread")
        self.now = at("2027-01-02T12:00")
        self.assertEqual(self.get()[1]["week"]["week"], "2027-01-04")

    def test_what_is_no_day_is_refused(self):
        for query in ("?week=monday", "?week="):
            status, answer = self.get(query)
            self.assertEqual((status, answer["error"], answer["message"]),
                             (400, "bad_query", "week is a day of it, such as 2026-03-14"))

    def test_only_the_owner_is_answered(self):
        self.assertEqual(self.ask("GET", ADDRESS, self.tokens["laptop"])[0], 401)
        self.assertEqual(self.ask("GET", ADDRESS.replace("acme", "nowhere"),
                                  "the owner's token")[1]["error"], "no_job")
        self.assertEqual(self.ask("PUT", ADDRESS, "the owner's token")[0], 404)


class WhatAnAgentSays(Case):
    def test_it_is_kept_as_of_the_picture(self):
        status, answer = self.says()
        self.assertEqual((status, answer), (200, {"week": self.week()}))
        self.assertEqual((answer["week"]["picture"], answer["week"]["client"]),
                         (PICTURE, self.client.id))

    def test_a_refusal_has_its_sentence(self):
        status, answer = self.says(said(STAND_UP, STAND_UP))
        self.assertEqual((status, answer["error"]), (400, "bad_calendar"))
        self.assertIn("is there twice", answer["message"])

    def test_the_moment_is_one_of_a_recording_of_the_job(self):
        self.store.add_job("globex")
        self.deliver(self.paired("tower", job="globex"), START - 600, START - 301)
        for moment in (START - 500, self.now + 4000, 0):
            status, answer = self.says(moment=moment)
            self.assertEqual((status, answer["error"]), (404, "no_picture"), moment)
        for moment in (None, "2026-12-28T11:51", True, -1, 1e20):
            status, answer = self.says(moment=moment)
            self.assertEqual((status, answer["error"]), (400, "bad_calendar"), moment)
        self.assertEqual(self.week()["state"], "unread")

    def test_an_exact_moment_is_one_too(self):
        self.assertEqual(self.says(moment=PICTURE + 0.204)[1]["week"]["picture"], PICTURE + 0.204)

    def test_of_two_computers_one_is_named(self):
        other = self.paired("tower")
        self.deliver(other, START, START + 299)
        status, answer = self.says()
        self.assertEqual((status, answer["error"], answer["clients"]),
                         (409, "several_clients", sorted((self.client.id, other.id))))
        self.assertEqual(self.says(clients=[other.id])[1]["week"]["client"], other.id)
        for clients in ("c_1", [1], {}):
            self.assertEqual(self.says(clients=clients)[1]["error"], "bad_calendar")

    def test_of_a_deleted_time_nothing_is_kept(self):
        self.delete(START + 10, START + 20)
        self.assertEqual(self.says()[0], 410)
        self.assertEqual(self.week()["state"], "unread")

    def test_no_title_is_in_the_log_of_the_server(self):
        with self.assertLogs("jobos.server", "INFO") as logged:
            self.says(said(STAND_UP, STAND_UP))
            self.says()
        self.assertNotIn("Stand-up", "".join(logged.output))


class WhatThePersonIsTold(Case):
    """A line for each answer that gave an agent something of the calendar."""

    def lines(self) -> list[tuple]:
        self.store.reads.write()
        return [tuple(row) for row in self.store._all(
            "SELECT agent, what, first, last FROM reads ORDER BY number")]

    def asks(self, query=""):
        """An agent asks. A line is left once the answer is sent, and the next request of the
        connection is read after that."""
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        self.addCleanup(connection.close)
        for path in (ADDRESS + query, "/v1/health"):
            connection.request("GET", path, headers={
                "Authorization": "Bearer the owner's token", "X-JobOS-Agent": "Example"})
            self.assertEqual(connection.getresponse().read()[:1], b"{")
        return self.lines()

    def test_the_moment_of_the_picture(self):
        self.keeps(said(STAND_UP), picture=PICTURE)
        self.keeps(shifted(said(COUNT), 7), picture=PICTURE + 60)
        self.assertEqual(self.asks(), [("Example", "calendar", PICTURE, PICTURE)])
        self.assertEqual(self.asks("?week=2027-01-04")[1:],
                         [("Example", "calendar", PICTURE + 60, PICTURE + 60)])
        self.assertEqual(reads.WHAT["calendar"].said, "the calendar, as it stood on the screen at "
                                                      "{}")

    def test_of_several_pictures_the_latest(self):
        """What is to come can be of another one than the week that was asked for."""
        self.keeps(said(STAND_UP, COUNT), picture=PICTURE + 60)
        self.keeps(shifted(said(STAND_UP), 7), picture=PICTURE)
        self.assertEqual(self.asks("?week=2027-01-04"),
                         [("Example", "calendar", PICTURE + 60, PICTURE + 60)])
        self.assertEqual(self.asks("?week=2027-01-11")[1:],
                         [("Example", "calendar", PICTURE + 60, PICTURE + 60)])

    def test_also_of_two_that_show_the_same_day(self):
        """The older one has a column for the Monday, and the later one shows its first hours."""
        self.keeps(shifted(said(STAND_UP, zone="GMT-08"), 14), picture=PICTURE)
        self.keeps(shifted(said({**COUNT, "day": "2027-01-03", "begin": "17:00", "end": "17:30"},
                                zone="GMT-08"), 7), picture=PICTURE + 60)
        self.assertEqual(self.asks("?week=2027-01-11"),
                         [("Example", "calendar", PICTURE + 60, PICTURE + 60)])

    def test_the_plan_of_a_deletion_counts_it(self):
        self.keeps(said(COUNT), picture=PICTURE)
        self.asks()
        self.assertEqual(self.plan(START, START + 60)["plan"]["read"],
                         {"reads": 1, "searches": 0, "agents": ["Example"]})

    def test_nothing_is_said_where_nothing_was_given(self):
        self.asks()
        self.keeps(said(), picture=PICTURE)
        self.asks()
        self.keeps(shifted({"unreadable": "It is too small.", "days": WEEK["days"],
                            "meetings": [], "left_out": []}, 7), picture=PICTURE)
        self.assertEqual(self.asks("?week=2027-01-04"), [])
        self.says()
        self.assertEqual(self.lines(), [])


if __name__ == "__main__":
    unittest.main()
