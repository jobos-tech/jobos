"""The owner's requests for what a day of a job went to (`jobos.server.work_api`), asked of a real
listener: what each one hands to the records and answers, what it refuses, who may ask, and that the
server's log gets no word that somebody looked for."""

import json
import re
import unittest
from datetime import date
from unittest import mock
from urllib.parse import urlencode

from jobos.server import clock, digest, page, work_names
from jobos.server.refused import Refused
from tests import test_server_tasks_api as served
from tests import test_text_api
from tests.clock_case import NOBODYS_ZONE
from tests.work_laid import laid

WORK = "/v1/owner/jobs/acme/work"
DAY = 1773144000        # 2026-03-10 by the job's clock, which is twelve hours behind UTC
HOUR, MINUTE = 3600, 60
SETTINGS = {"screen_text": {"skip_jobs": []}}
TITLE_KNOWN = Refused(409, "title_known", "Piece 14 has this title already: `Stock report`. Give "
                                          "its number if this goes on with it, or another title.",
                      piece=14)


def at(time, day=0):
    """A moment of the day by the job's clock, or of one so many days later."""
    hours, minutes = map(int, time.split(":"))
    return DAY + 24 * HOUR * day + hours * HOUR + minutes * MINUTE


class Asked(served.AddressCase):
    """The job `acme` has a clock of its own, and what its days went to is asked for."""

    def setUp(self):
        super().setUp()
        self.service.settings = SETTINGS
        self.store.job_settings.change("acme", {"zone": NOBODYS_ZONE}, "command")
        self.clock.now = at("16:30") + 0.5
        self.work = self.store.work

    def get(self, path="", **query):
        """The answer to a question, which has to be one."""
        status, answer = self.ask("GET", f"{WORK}{path}?{urlencode(query)}")
        self.assertEqual(status, 200, answer)
        return answer

    def post(self, what, body, **more):
        """The answer to a change, which has to be made."""
        status, answer = self.ask("POST", f"{WORK}/{what}", body, **more)
        self.assertEqual(status, 200, answer)
        return answer

    def instead(self, holder, name, **what):
        """A stand-in for the function `name` that takes the arguments which that one takes."""
        patch = mock.patch.object(holder, name, autospec=True, **what)
        self.addCleanup(patch.stop)
        return patch.start()

    def of_the_job(self, clock):
        """Whether this is the clock of the job."""
        self.assertEqual((clock.job, clock.name), ("acme", NOBODYS_ZONE))
        return clock


class BeforeTheWindowsAreTold(Asked):
    """The sentence that `present.windows_later` has for a day, which the page shows as it is."""

    def test_a_day_has_it_as_a_question_and_as_the_answer_to_a_change_gives_it(self):
        self.instead(work_names, "name", return_value=[])
        for says in ("A sentence.", None):
            with self.subTest(says):
                asked = self.service.present = mock.Mock()
                asked.windows_later.return_value = says
                day = self.get(day="2026-03-10")
                self.assertEqual(day.get("windows"), says)
                self.assertEqual("windows" in day, says is not None)
                self.assertEqual(self.post("names", {
                    "writer": "pass", "day": "2026-03-10", "names": [], "left": []})["day"], day)
                asked.windows_later.assert_called_with("acme", day["unnamed"])


class Reading(Asked):
    """The three questions, and what of each reaches the records."""

    def setUp(self):
        super().setUp()
        kind = type(self.work)
        self.day = self.instead(kind, "day", return_value={"day": "as it is"})
        self.hours = self.instead(kind, "hours", return_value={"days": "as they are"})
        self.piece = self.instead(kind, "piece", return_value={"piece": "as it is"})

    def test_a_day_is_asked_for_by_its_date_with_as_many_words_as_the_question_says(self):
        for query, words in (({}, 0), ({"words": 0}, 0), ({"words": 1}, 1),
                             ({"words": digest.ROOM}, digest.ROOM)):
            with self.subTest(query=query):
                self.assertEqual(self.get(day="2026-03-09", **query), {"day": "as it is"})
                (_, *given), more = self.day.call_args
                self.of_the_job(given.pop(2))
                self.assertEqual((given, more), (
                    ["acme", date(2026, 3, 9), SETTINGS, self.clock.now, words], {}))

    def test_without_a_day_it_is_today_by_the_clock_of_the_job(self):
        """And not by UTC, on whose clock the last hours of the day are of the next one."""
        for time, today in (("0:00", 10), ("11:59", 10), ("12:00", 10), ("23:59", 10),
                            ("24:00", 11)):
            self.clock.now = at(time)
            self.get()
            self.assertEqual(self.day.call_args.args[2], date(2026, 3, today), time)

    def test_the_hours_are_asked_for_by_the_first_and_the_last_day(self):
        self.assertEqual(self.get("/hours", **{"from": "2026-03-09", "to": "2026-03-13"}),
                         {"days": "as they are"})
        (_, *given), more = self.hours.call_args
        self.of_the_job(given.pop(3))
        self.assertEqual((given, more), (["acme", date(2026, 3, 9), date(2026, 3, 13), SETTINGS,
                                          self.clock.now], {}))

    def test_a_piece_is_asked_for_by_its_number_or_by_words(self):
        for of in ("14", "booking rules", "\u00c5ngstr\u00f6m & co", "  2026 "):
            with self.subTest(of=of):
                self.assertEqual(self.get("/piece", of=of), {"piece": "as it is"})
                (_, *given), more = self.piece.call_args
                self.of_the_job(given.pop(2))
                self.assertEqual((given, more),
                                 (["acme", of.strip(), SETTINGS, self.clock.now], {}))

    def test_what_a_question_does_not_take_is_refused_in_a_sentence_that_does_not_repeat_it(self):
        day = "{} is a date that exists, written YYYY-MM-DD"
        for path, query, says in (
                *(("", {"day": given}, day.format("day")) for given in (
                    "", "2026-02-30", "20260310", "2026-W11-2", "2026-3-10", "yesterday",
                    "9999-12-31",
                    "2026-03-10 ", "2026-03-10T10:15", "\u0662\u0660\u0662\u0666-03-10")),
                *(("", {"words": given}, f"words is a whole number from 0 to {digest.ROOM}")
                  for given in ("", "-1", "many", digest.ROOM + 1, "1.5", "\u0661", "9" * 5000)),
                ("/hours", {"to": "2026-03-10"}, day.format("from")),
                ("/hours", {"from": "2026-03-10"}, day.format("to")),
                ("/hours", {"from": "2026-03-10", "to": "zebra"}, day.format("to")),
                *(("/piece", query, "of is the number of a piece of work, or words of its title "
                                    "or of a sentence")
                  for query in ({}, {"of": ""}, {"of": " "}))):
            with self.subTest(path=path, query=query):
                self.assertEqual(self.refused((400, "bad_query"), "GET",
                                              f"{WORK}{path}?{urlencode(query)}"), says)
        for asked in (self.day, self.hours, self.piece):
            asked.assert_not_called()

    def test_of_a_key_that_is_given_twice_the_first_value_counts(self):
        self.ask("GET", f"{WORK}?day=2026-03-09&day=2026-03-10&more=1")
        self.assertEqual(self.day.call_args.args[2], date(2026, 3, 9))

    def test_what_the_records_refuse_is_answered_with_its_word_and_its_sentence(self):
        self.hours.side_effect = Refused(400, "bad_query", "the last day is before the first")
        self.assertEqual(self.refused((400, "bad_query"), "GET",
                                      f"{WORK}/hours?from=2026-03-10&to=2026-03-09"),
                         "the last day is before the first")


class Naming(Asked):
    """The names that an agent gives."""

    ENTRY = {"times": [["c_1", at("9:02", -1), at("9:48", -1)]], "piece": 14,
             "sentence": "Wrote it."}
    LEFT = [["c_1", at("13:45", -1), at("13:54", -1)]]
    BODY = {"writer": "pass", "day": "2026-03-09", "names": [ENTRY], "left": LEFT}
    SAYS = ("names are given with `writer`, one of pass, chat, mcp and unattended, `day`, `names`, "
            "a list of objects, and `left`, a list of lists")

    def setUp(self):
        super().setUp()
        self.name = self.instead(work_names, "name", return_value=[{"named": 14}])
        self.day = self.instead(type(self.work), "day", return_value={"day": "as it is then"})

    def test_they_are_handed_on_and_the_answer_has_the_day_as_it_is_then(self):
        """The day is the one that was named, and here that is not today."""
        calls = mock.Mock()
        calls.attach_mock(self.name, "name")
        calls.attach_mock(self.day, "day")
        for writer, left in (("pass", self.LEFT), ("chat", []), ("mcp", []), ("unattended", [])):
            body = {**self.BODY, "writer": writer, "left": left}
            if not left:
                del body["left"]
            with self.subTest(writer=writer):
                calls.mock_calls.clear()
                self.assertEqual(self.post("names", body), {"names": [{"named": 14}],
                                                            "day": {"day": "as it is then"}})
                (named, given, more), (asked, (_, *its), its_more) = calls.mock_calls
                store, *given = given
                self.assertEqual((named, asked), ("name", "day"), "the day is read after it")
                self.assertIs(store, self.store)
                self.of_the_job(given.pop(5))
                self.of_the_job(its.pop(2))
                self.assertEqual((given, more), (
                    ["acme", writer, date(2026, 3, 9), [self.ENTRY], left, SETTINGS,
                     self.clock.now, "program"], {}))
                self.assertEqual((its, its_more), (
                    ["acme", date(2026, 3, 9), SETTINGS, self.clock.now], {}), "without words")

    def test_an_answer_in_which_every_entry_was_refused_is_an_answer(self):
        refused = [{"refused": TITLE_KNOWN.code, "message": str(TITLE_KNOWN)}]
        self.name.return_value = refused
        self.assertEqual(self.post("names", self.BODY)["names"], refused)

    def test_what_refuses_the_whole_request_is_said_and_no_day_is_read(self):
        self.name.side_effect = Refused(403, "naming_off", "The daily pass does not name it.")
        self.assertEqual(self.refused((403, "naming_off"), "POST", f"{WORK}/names", self.BODY),
                         "The daily pass does not name it.")
        self.day.assert_not_called()

    def test_a_body_that_cannot_be_read_is_refused_as_a_whole(self):
        def without(key):
            return {name: value for name, value in self.BODY.items() if name != key}
        for body in ({}, without("writer"), without("names"), {**self.BODY, "writer": "person"},
                     {**self.BODY, "writer": "somebody"}, {**self.BODY, "writer": ["pass"]},
                     {**self.BODY, "names": {}}, {**self.BODY, "names": ["one"]},
                     {**self.BODY, "left": "c_1"}, {**self.BODY, "left": ["c_1"]},
                     {**self.BODY, "words": 5}):
            with self.subTest(body=body):
                self.assertEqual(self.refused((400, "bad_work"), "POST", f"{WORK}/names", body),
                                 self.SAYS)
        for day in (None, "2026-02-30", 20260310):
            self.assertEqual(self.refused((400, "bad_work"), "POST", f"{WORK}/names",
                                          {**self.BODY, "day": day}),
                             "day is a date that exists, written YYYY-MM-DD")
        self.name.assert_not_called()


class Changing(Asked):
    """The three changes: what of each reaches the records, and that the answer has the piece."""

    SET = ("a piece of work is changed with `piece`, its number, and one of `title`, `counts`, "
           "which is true or false, and `sentence` with its `day`")
    JOIN = ("two pieces of work are joined with `piece` and `into`, their numbers, and taken apart "
            "where `into` is null")
    PUT = ("time is put with `times`, a list of [from, to] in the order of time, whole minutes in "
           "seconds since 1970, and one of `piece`, a number, `title`, `out` and `again`, which "
           "are true. It can have `sentence`, a text, beside them")

    def setUp(self):
        super().setUp()
        self.set_piece = self.instead(work_names, "set_piece", return_value=None)
        self.join = self.instead(work_names, "join", return_value=None)
        self.put = self.instead(work_names, "put", return_value=(16, []))
        self.piece = self.instead(type(self.work), "piece", side_effect=lambda _, job, of, *more: {
            "piece": {"id": int(of)}, "stopped": {}, "others": []})

    def test_a_piece_is_set_by_what_the_body_says_and_by_whom(self):
        for body, more in (
                ({"title": "Rules for returns"}, {"title": "Rules for returns"}),
                ({"title": ""}, {"title": ""}),
                ({"counts": False}, {"counts": False}), ({"counts": True}, {"counts": True}),
                ({"day": "2026-03-10", "sentence": "Wrote it."},
                 {"day": date(2026, 3, 10), "sentence": "Wrote it."}),
                ({"day": "2026-03-10", "sentence": ""},
                 {"day": date(2026, 3, 10), "sentence": ""})):
            for writer in ({}, {"writer": "person"}, {"writer": "chat"}, {"writer": "mcp"},
                           {"writer": "pass"}, {"writer": "unattended"}):
                with self.subTest(body=body, writer=writer):
                    self.assertEqual(self.post("set", {"piece": 14, **body, **writer}),
                                     {"piece": {"id": 14}})
                    (store, *given), named = self.set_piece.call_args
                    self.assertIs(store, self.store)
                    self.of_the_job(given.pop(3))
                    self.assertEqual((given, named), (
                        ["acme", writer.get("writer", "person"), 14, self.clock.now, "program"],
                        more))

    def test_a_piece_is_joined_to_another_and_taken_apart(self):
        """The answer has the one to which it counts then."""
        for into, counts_to in ((16, 16), (None, 17)):
            with self.subTest(into=into):
                self.assertEqual(self.post("join", {"piece": 17, "into": into}),
                                 {"piece": {"id": counts_to}})
                (store, *given), named = self.join.call_args
                self.assertIs(store, self.store)
                self.assertEqual((given, named), (["acme", "person", 17, into, self.clock.now,
                                                   "program"], {}))
        self.post("join", {"piece": 17, "into": 16, "writer": "chat"})
        self.assertEqual(self.join.call_args.args[2], "chat")

    def test_time_is_put_into_a_piece_into_a_new_one_out_of_every_one_and_back(self):
        """Of a stretch with a gap both parts, and also two that touch each other. Where it can have
        no sentence is for the names to say."""
        parts = ([(at("13:45"), at("13:54"))],
                 [(at("9:02"), at("9:48")), (at("9:56"), at("10:25"))],
                 [(at("9:02"), at("9:48")), (at("9:48"), at("10:25"))])
        for times, more in ((times, more) for times in parts for more in (
                {"piece": 9}, {"title": "Mail and small requests"}, {"out": True},
                {"again": True}, {"piece": 9, "sentence": "Answered three requests."},
                {"title": "Mail and small requests", "sentence": ""},
                {"out": True, "sentence": "Answered three requests."})):
            with self.subTest(times=times, more=more):
                self.assertEqual(self.post("put", {"times": times, **more}),
                                 {"piece": {"id": 16}, "took": []}, "the piece that has it then")
                (store, *given), named = self.put.call_args
                self.assertIs(store, self.store)
                self.of_the_job(given.pop(3))
                self.assertEqual((given, named), (["acme", "person", times, SETTINGS,
                                                   self.clock.now, "program"], more))
        self.put.return_value = None, []
        self.piece.reset_mock()
        self.assertEqual(self.post("put", {"times": parts[0], "out": True, "writer": "mcp"}),
                         {"piece": None, "took": []})
        self.assertEqual(self.put.call_args.args[2], "mcp")
        self.piece.assert_not_called()

    def test_what_other_pieces_lost_is_said_as_the_records_say_it(self):
        lost = [{"id": 9, "title": "Mail and small requests", "counts_to": 11, "minutes": 9,
                 "ended": True}]
        for piece, body in ((16, {"piece": 16}), (None, {"out": True})):
            self.put.return_value = piece, lost
            answer = self.post("put", {"times": [[at("13:45"), at("13:54")]], **body})
            self.assertEqual(answer["took"], lost)

    def test_the_piece_is_that_of_the_question_for_one(self):
        self.post("set", {"piece": 14, "counts": True})
        (_, *given), more = self.piece.call_args
        self.of_the_job(given.pop(2))
        self.assertEqual((given, more), (["acme", "14", SETTINGS, self.clock.now], {}))

    def test_a_body_that_says_nothing_too_much_or_something_else_is_refused(self):
        first, until = at("13:45"), at("13:54")
        times, day = {"times": [[first, until]]}, {"day": "2026-03-10"}
        for what, says, bodies in (
                ("set", self.SET, (
                    {}, {"piece": 14}, {"title": "Rules"}, {"piece": "14", "title": "Rules"},
                    {"piece": True, "title": "Rules"}, {"piece": 14, "title": None},
                    {"piece": 14, "title": ["Rules"]}, {"piece": 14, "counts": 0},
                    {"piece": 14, "counts": None}, {"piece": 14, "sentence": "Wrote it."},
                    {"piece": 14, **day}, {"piece": 14, **day, "title": "Rules"},
                    {"piece": 14, **day, "sentence": None},
                    {"piece": 14, "title": "Rules", "counts": True},
                    {"piece": 14, "title": "Rules", "sentence": "Wrote it.", **day},
                    {"piece": 14, "title": "Rules", "was": None})),
                ("join", self.JOIN, (
                    {}, {"piece": 17}, {"into": 16}, {"piece": 17, "into": "16"},
                    {"piece": 17, "into": False}, {"piece": None, "into": 16},
                    {"piece": 17, "into": 16, "title": "Rules"})),
                ("put", self.PUT, (
                    {}, times, {**times, "piece": 9, "title": "Mail"}, {**times, "piece": "9"},
                    {**times, "piece": True}, {**times, "piece": None}, {**times, "title": None},
                    {**times, "out": False}, {**times, "out": 1}, {**times, "again": False},
                    {**times, "again": "true"}, {**times, "out": True, "again": True},
                    {"piece": 9}, {**times, "piece": 9, "from": first},
                    {**times, "sentence": "Answered three requests."},
                    {**times, "piece": 9, "sentence": None}, {**times, "piece": 9, "sentence": 1},
                    {**times, "piece": 9, "day": "2026-03-10"}, {**times, "piece": -9},
                    {**times, "piece": 10 ** 11},
                    *({"times": given, "piece": 9} for given in (
                        None, [], {}, "", [first, until], [[first]], [[first, until, until]],
                        [["c_1", first, until]], [[until, first]], [[first, first]],
                        [[first + 1, until]], [[first, until - 1]], [[float(first), until]],
                        [[False, until]], [[first, 60 * 10 ** 11]], [[-60, until]],
                        [[first, until], [until - 60, until + 60]],
                        [[first, until], [first - 120, first - 60]],
                        [[first, until], [first, until]]))))):
            for body in bodies:
                with self.subTest(what=what, body=body):
                    self.assertEqual(self.refused((400, "bad_work"), "POST", f"{WORK}/{what}",
                                                  body), says)
        for writer in ("somebody", None, "", ["person"], {"person": 1}):
            for what, body in (("set", {"piece": 14, "counts": True}),
                               ("join", {"piece": 17, "into": 16}),
                               ("put", {**times, "out": True})):
                self.assertEqual(self.refused((400, "bad_work"), "POST", f"{WORK}/{what}",
                                              {**body, "writer": writer}),
                                 "writer is one of person, pass, chat, mcp and unattended")
        self.assertEqual(self.refused((400, "bad_work"), "POST", f"{WORK}/set",
                                      {"piece": 14, "day": "2026-02-30", "sentence": "Wrote it."}),
                         "day is a date that exists, written YYYY-MM-DD")
        for change in (self.set_piece, self.join, self.put):
            change.assert_not_called()

    def test_what_the_records_refuse_is_said_with_the_piece_that_has_the_title(self):
        for change, what, body in (
                (self.set_piece, "set", {"piece": 14, "title": "Stock report"}),
                (self.join, "join", {"piece": 17, "into": 16}),
                (self.put, "put", {"times": [[at("13:45"), at("13:54")]], "out": True})):
            change.side_effect = TITLE_KNOWN
            with self.subTest(what=what):
                self.assertEqual(self.ask("POST", f"{WORK}/{what}", body), (409, {
                    "error": "title_known", "message": str(TITLE_KNOWN), "piece": 14}))
        self.piece.assert_not_called()


class WhoMayAsk(Asked):
    CHANGES = (("set", {"piece": 1, "title": "Rules for returns"}),
               ("join", {"piece": 2, "into": 1}),
               ("put", {"times": [[at("9:00"), at("9:10")]], "out": True}))
    NAMES = {"writer": "chat", "day": "2026-03-10", "names": []}

    def setUp(self):
        super().setUp()
        laid(self.store, "acme", [[self.laptop.id, at("9:00"), at("10:00")]], "rules.md - Editor")
        for title, first, until in (("Booking rules", "9:00", "9:30"), ("Mail", "9:30", "10:00")):
            work_names.put(self.store, "acme", "person", [(at(first), at(until))],
                           clock.of(self.store, "acme"), SETTINGS, self.clock.now, "command",
                           title=title)
        self.key = self.page_key()
        self.own = {"Origin": f"http://127.0.0.1:{self.server.server_address[1]}"}

    def standing(self):
        """What the day is then, by whoever may ask."""
        return self.get(day="2026-03-10")

    def test_a_page_key_reads_the_day_the_hours_and_a_piece_as_the_owner_does(self):
        looking = self.service.page.exchange(self.service.page.ticket(read_only=True))
        for path in ("?day=2026-03-10", "/hours?from=2026-03-09&to=2026-03-10", "/piece?of=1"):
            status, answer = self.ask("GET", WORK + path)
            self.assertEqual(status, 200)
            for key in (self.key, looking):
                self.assertEqual(self.ask("GET", WORK + path, token=key), (200, answer), path)

    def test_the_writer_of_a_page_key_is_the_person_whatever_it_says(self):
        """It cannot say that somebody else writes: such a body is refused, and nothing changes."""
        for (what, body), function in zip(self.CHANGES, ("set_piece", "join", "put")):
            with mock.patch.object(work_names, function, autospec=True,
                                   return_value=(1, [])) as change:
                for writer in work_names.WRITERS:
                    with self.subTest(what=what, writer=writer):
                        self.refused((403, "page_sends"), "POST", f"{WORK}/{what}",
                                     {**body, "writer": writer}, token=self.key, headers=self.own)
                change.assert_not_called()
                self.post(what, body, token=self.key, headers=self.own)
                self.assertEqual((change.call_args.args[2], change.call_args.args[-1]),
                                 ("person", "page"))

    def test_a_page_key_cannot_write_the_names_of_an_agent(self):
        for token in (self.key, self.service.page.exchange(
                self.service.page.ticket(read_only=True))):
            with mock.patch.object(work_names, "name", autospec=True) as name:
                self.refused((403, "page_reads"), "POST", f"{WORK}/names", self.NAMES,
                             token=token, headers=self.own)
                name.assert_not_called()

    def test_a_page_key_that_only_reads_changes_nothing(self):
        looking = self.service.page.exchange(self.service.page.ticket(read_only=True))
        before = self.standing()
        for what, body in self.CHANGES:
            with self.subTest(what=what):
                self.refused((403, "read_only"), "POST", f"{WORK}/{what}", body, token=looking,
                             headers=self.own)
        self.assertEqual(self.standing(), before)
        for what, body in self.CHANGES:
            self.post(what, body, token=self.key, headers=self.own)
        self.assertNotEqual(self.standing(), before)

    def test_nobody_but_the_owner_on_this_computer_may_ask(self):
        questions = (("GET", "", None), ("GET", "/hours?from=2026-03-09&to=2026-03-10", None),
                     ("GET", "/piece?of=1", None), ("POST", "/names", self.NAMES),
                     *(("POST", f"/{what}", body) for what, body in self.CHANGES))
        for method, path, body in questions:
            for token in (None, "wrong", self.laptop_token):
                self.refused((401, "unauthorized"), method, WORK + path, body, token=token)
            self.refused((403, "owner_is_local"), method, WORK + path, body,
                         headers={"X-Forwarded-For": "192.0.2.7"})
        self.assertEqual([piece["title"] for piece in self.standing()["pieces"]],
                         ["Booking rules", "Mail"])

    def test_a_job_that_is_not_there_is_said_and_another_job_has_a_day_of_its_own(self):
        for method, path, body in (("GET", "", None), ("GET", "/piece?of=1", None),
                                   ("POST", "/set", self.CHANGES[0][1]),
                                   ("POST", "/names", self.NAMES)):
            self.assertEqual(self.refused((404, "no_job"), method,
                                          f"/v1/owner/jobs/nowhere/work{path}", body),
                             "there is no job called nowhere")
        self.assertEqual(self.ask("GET", "/v1/owner/jobs/globex/work?day=2026-03-10")[1]["pieces"],
                         [])
        self.refused((404, "no_piece"), "GET", "/v1/owner/jobs/globex/work/piece?of=1")

    def test_no_other_address_and_no_other_method_is_answered(self):
        for method, path in (("POST", ""), ("PUT", ""), ("GET", "/"), ("GET", "/names"),
                             ("GET", "/set"), ("GET", "/join"), ("GET", "/put"), ("PUT", "/put"),
                             ("POST", "/hours"), ("POST", "/piece"), ("GET", "/piece/1"),
                             ("GET", "/days"), ("GET", "s"), ("POST", "/set/1")):
            self.refused((404, "not_found"), method, WORK + path, {} if method == "POST" else None)

    def test_the_page_may_send_what_the_view_sends_and_nothing_beside_it(self):
        entries = {change.path.pattern.rpartition("/")[2]: change for change in page.CHANGES
                   if "/work/" in change.path.pattern}
        self.assertEqual({name: change.keys for name, change in entries.items()}, {
            "set": ("piece", "title", "counts", "day", "sentence"), "join": ("piece", "into"),
            "put": ("times", "piece", "title", "out", "again", "sentence")})


class OverAWeek(Asked):
    """The answers together, of a Monday and a Tuesday."""

    def setUp(self):
        super().setUp()
        for day in (-1, 0):
            for first, until, head in (("9:00", "10:00", "rules.md - Editor"),
                                       ("10:00", "10:30", "Mail"), ("11:00", "12:00", "Shelves"),
                                       ("12:30", "12:33", "News")):
                laid(self.store, "acme", [[self.laptop.id, at(first, day), at(until, day)]], head)
        laid(self.store, "acme", [[self.laptop.id, at("12:33"), at("12:50")]], "News", still=True)
        self.rules, self.mail, self.shelves = (self.put(*one) for one in (
            ("9:00", "9:50", -1, "Booking rules"), ("10:00", "10:30", -1, "Mail"),
            ("11:00", "12:00", 0, "Count of the shelves")))
        self.put("9:10", "9:40", 0, piece=self.rules)
        self.post("set", {"piece": self.mail, "counts": False})

    def put(self, first, until, day=0, title=None, **more):
        body = {"times": [[at(first, day), at(until, day)]], **more}
        return self.post("put", {**body, "title": title} if title else body)["piece"]["id"]

    def test_the_sums_of_a_week_are_those_of_its_days(self):
        self.post("put", {"times": [[at("11:00", -1), at("11:20", -1)]], "out": True})
        self.put("12:33", "12:50", piece=self.shelves)
        week = self.get("/hours", **{"from": "2026-03-08", "to": "2026-03-11"})
        days = [self.get(day=day) for day in week["days"]]
        self.assertEqual(week["days"], ["2026-03-08", "2026-03-09", "2026-03-10", "2026-03-11"])
        for name in ("work", "no_work", "unnamed", "out"):
            self.assertEqual(week[name], [day["sums"][name] for day in days], name)
        self.assertEqual([week[name] for name in ("work", "no_work", "unnamed", "out")],
                         [[0, 50, 107, 0], [0, 30, 0, 0], [0, 53, 63, 0], [0, 20, 0, 0]])
        for number, day in enumerate(days):
            self.assertEqual({piece["id"]: piece["minutes"][number] for piece in week["pieces"]
                              if piece["minutes"][number]},
                             {piece["id"]: piece["minutes"] for piece in day["pieces"]})
        self.assertEqual([(piece["id"], piece["sum"]) for piece in week["pieces"]],
                         [(self.rules, 80), (self.shelves, 77), (self.mail, 30)],
                         "the most time first, and what is no work last")

    def test_every_change_answers_with_the_piece_as_the_question_for_it_does(self):
        """After a join that is the one to which it counts, and null for time that went into
        none."""
        for what, body, of in (
                ("set", {"piece": self.rules, "title": "Rules for returns"}, self.rules),
                ("set", {"piece": self.rules, "day": "2026-03-10", "sentence": "Wrote it."},
                 self.rules),
                ("join", {"piece": self.shelves, "into": self.rules}, self.rules),
                ("set", {"piece": self.shelves, "counts": True}, self.rules),
                ("join", {"piece": self.shelves, "into": None}, self.shelves)):
            with self.subTest(what=what, body=body):
                answer = self.post(what, body)
                self.assertEqual(answer, {"piece": self.get("/piece", of=of)["piece"]})
                self.assertEqual(answer["piece"]["id"], of)

    def test_time_that_is_put_answers_with_the_pieces_that_lost_it_too(self):
        """Somebody else has named a part of it since the list was made that the person sees."""
        times = {"times": [[at("10:00"), at("10:30")]]}
        call = self.put("10:10", "10:20", title="Call with the doctor", sentence="Agreed on it.")
        answer = self.post("put", {**times, "piece": self.shelves})
        self.assertEqual(answer, {"piece": self.get("/piece", of=self.shelves)["piece"], "took": [
            {"id": call, "title": "Call with the doctor", "counts_to": call, "minutes": 10,
             "ended": True}]})
        self.assertEqual(self.post("put", {**times, "out": True}), {"piece": None, "took": [
            {"id": self.shelves, "title": "Count of the shelves", "counts_to": self.shelves,
             "minutes": 30, "ended": False}]})
        self.assertEqual(self.post("put", {**times, "again": True}), {"piece": None, "took": []})

    def test_what_was_put_away_and_joined_is_as_before_once_it_is_taken_back(self):
        def standing():
            return [self.get(day=day) for day in ("2026-03-09", "2026-03-10")]

        before = standing()
        parts = {"times": [[at("9:10"), at("9:20")], [at("9:30"), at("9:40")]]}
        still = {"times": [[at("12:33"), at("12:50")]]}
        for there, back in (
                (("set", {"piece": self.rules, "title": "Rules for returns"}),
                 ("set", {"piece": self.rules, "title": "Booking rules"})),
                (("set", {"piece": self.rules, "counts": False}),
                 ("set", {"piece": self.rules, "counts": True})),
                (("join", {"piece": self.shelves, "into": self.rules}),
                 ("join", {"piece": self.shelves, "into": None})),
                (("put", {**parts, "out": True}), ("put", {**parts, "piece": self.rules})),
                (("put", {**still, "piece": self.rules}), ("put", {**still, "again": True}))):
            with self.subTest(there=there):
                self.post(*there)
                self.assertNotEqual(standing(), before)
                self.post(*back)
                self.assertEqual(standing(), before)


class TheLog(Asked):
    """The words by which somebody looks for a piece of work stood on his screens, and what he types
    into a title or a sentence is his. The server's log has none of them, also of a request that is
    refused or that fails."""

    WORDS, QUERY = test_text_api.TheLog.WORDS, test_text_api.TheLog.QUERY
    assertKept = test_text_api.TheLog.assertKept
    logged = test_text_api.TheLog.logged
    PIECE = f"{WORK}/piece"

    def raw(self, request_line):
        self.address = self.server.server_address[:2]
        test_text_api.TheLog.raw(self, request_line)

    def test_the_words_of_a_question_are_not_in_the_log(self):
        key = self.page_key()
        for path, status in ((f"{self.PIECE}?of={self.QUERY}", 200),
                             (f"{self.PIECE}?more=1&of={self.QUERY}", 200),
                             (f"/v1/owner/jobs/nowhere/work/piece?of={self.QUERY}", 404)):
            address = path.partition("?")[0]
            for token in (served.OWNER, key):
                self.assertKept(self.logged(self.ask, "GET", path, token=token),
                                f'"GET {address}?" {status} -')
        self.assertKept(self.logged(self.ask, "GET", f"{self.PIECE}?of={self.QUERY}",
                                    token="wrong"), f'"GET {self.PIECE}?" 401 -')

    def test_neither_are_those_of_one_that_fails_or_cannot_be_read(self):
        with mock.patch.object(type(self.work), "piece", side_effect=RuntimeError("no such thing")):
            self.assertKept(self.logged(self.ask, "GET", f"{self.PIECE}?of={self.QUERY}"),
                            f"GET {self.PIECE}? failed", "RuntimeError",
                            f'"GET {self.PIECE}?" 500 -')
        said = ("a request for a search, for notes, for statements, for a piece of work, for "
                "windows or for a file could not be read")
        for request_line in (f"GET {self.PIECE}?of={' '.join(self.WORDS)} HTTP/1.1",
                             f"GET {self.PIECE}?of={' '.join(self.WORDS)}",
                             f"BREW {self.PIECE}?of={self.QUERY} HTTP/1.1"):
            with self.subTest(request_line=request_line):
                method = request_line.partition(" ")[0]
                self.assertKept(self.logged(self.raw, request_line), said,
                                f'"{method} {self.PIECE}?" ')

    def test_neither_is_what_a_change_or_a_question_was_given(self):
        text = " ".join(self.WORDS)
        for method, path, body in (
                ("POST", "/set", {"piece": 1, "title": text}),
                ("POST", "/set", {"piece": 1, "title": text, "more": text}),
                ("POST", "/set", {"piece": 1, "day": text, "sentence": text}),
                ("POST", "/set", {"piece": 1, "counts": True, "writer": text}),
                ("POST", "/put", {"times": [[at("9:00"), at("9:10")]], "title": text}),
                ("POST", "/names", {"writer": "chat", "day": text, "names": []})):
            answered = []
            log = self.logged(lambda: answered.append(self.ask(method, WORK + path, body)))
            self.assertKept(log, f'"{method} {WORK}{path} HTTP/1.1" ')
            if answered[0][1]["error"] == "bad_work":
                self.assertKept(json.dumps(answered[0][1]))

    def test_the_other_addresses_are_written_as_they_were_asked(self):
        for path in (f"{WORK}?day=2026-03-10", f"{WORK}/hours?from=2026-03-09&to=2026-03-10",
                     self.PIECE, "/v1/owner/jobs/acme/pieces?start=1&end=2",
                     f"{WORK}/timepiece?of=one"):
            with self.subTest(path=path):
                self.assertIn(f'"GET {path} HTTP/1.1" ', self.logged(self.ask, "GET", path))


class TheList(unittest.TestCase):
    def test_the_listener_names_every_request_and_so_does_the_module(self):
        """The two lists of addresses, which nobody reads together, have the same ones."""
        from jobos.server import app, work_api
        for module in (app, work_api):
            with self.subTest(module=module.__name__):
                self.assertEqual(sorted(re.findall(r"(GET|POST) +/v1/owner/jobs/<job>/work(\S*)",
                                                   module.__doc__)), [
                    ("GET", "/hours?from=...&to=..."), ("GET", "/piece?of=..."),
                    ("GET", "?day=..."), ("POST", "/join"), ("POST", "/names"), ("POST", "/put"),
                    ("POST", "/set")])


if __name__ == "__main__":
    unittest.main()
