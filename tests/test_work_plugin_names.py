"""`jobos_name_work` (`jobos.hermes_plugin.work`): how an agent gives the time of a day its names,
who may do it, and what becomes of what is refused, beside the server that has the invented
Tuesday."""

import contextlib
import http.client
import json
import unittest
from unittest import mock

from jobos import mcp, paths
from jobos.hermes_plugin import evening, schemas, tools, work
from jobos.server import work_names
from tests import work_plugin_case
from tests.test_work_cli import CommandCase
from tests.work_case import DESK, at
from tests.work_plugin_case import CLOCK, OTHER, PASS

SAID = {"today": "2026-03-10", "clock": CLOCK, "job": "acme"}
"""What every answer has."""

BEGINS = ["09:02", "10:09", "10:25", "11:00", "12:25", "13:20", "13:45", "14:10", "15:05", "15:48",
          "16:12"]
"""The times at which the stretches of the day begin."""

NAMED = [
    {"stretches": ["09:02", "10:09", "11:00", "14:10"], "piece": 14,
     "sentence": "Wrote the exception for damaged goods into the rules and sent it to be "
                 "reviewed."},
    {"stretches": ["10:25"], "title": "Weekly planning",
     "sentence": "Agreed on who counts which shelves this week."},
    {"stretches": ["12:25", "13:20"], "title": "Count of the north shelves",
     "sentence": "Entered the count into the ledger and sorted the photographs."},
    {"stretches": ["15:05", "15:48"], "title": "Update of the test server"},
    {"stretches": ["16:12"], "piece": 9, "sentence": "Answered three requests about delivery "
                                                     "notes."}]
"""What an agent makes of the day. The private mail at 13:45 it leaves out."""

PERSONS = ("The person has set {} himself, and no agent changes it. He can do so in the view Work "
           "of JobOS's page, or with `jobos server piece`.")


class Case(work_plugin_case.Case, CommandCase):
    def setUp(self):
        super().setUp()
        self.store.job_settings.change("acme", {"name_work": True}, "command")
        self.piece("Booking rules for returns", "-1 13:20 15:00", id=14)
        self.piece("Mail and small requests", "-1 16:00 16:42", id=9)
        self.asked()

    def has(self, *spans: str) -> dict:
        """What the records say of these times: the piece of each, or None where it has no row."""
        rows = self.held("work_times")
        return {span: next(((row["work"], row["writer"]) for row in rows
                            if row["start"] <= at(span) < row["until"]), None) for span in spans}

    def records(self) -> list:
        return [self.held(table) for table in ("work", "work_times", "work_sentences")]

    def unchanged(self, answer: dict, before: list) -> dict:
        self.assertEqual(self.records(), before)
        return answer

    def why(self, *entries, **args) -> list[str]:
        """Why each entry is refused, of which none may leave anything."""
        before = self.records()
        answer = self.unchanged(self.name(*entries, **args), before)
        self.assertEqual(answer["named"], [])
        return [one["why"] for one in answer["refused"]]


class ADay(Case):
    def test_the_names_of_a_day_that_was_listed(self):
        self.work()
        self.asked()
        answer = self.name(*NAMED)
        [(method, what, body)] = self.asked()
        self.assertEqual((method, what), ("POST", "work/names"))
        self.assertEqual({key: body[key] for key in ("writer", "day", "left")},
                         {"writer": "chat", "day": "2026-03-10", "left": []})
        self.assertEqual(body["names"][1], {
            "title": "Weekly planning", "times": [[DESK, at("10:25"), at("11:00")]],
            "sentence": "Agreed on who counts which shelves this week."})
        self.assertEqual({key: value for key, value in answer.items() if key != "list"}, {
            **SAID, "day": "2026-03-10", "refused": [], "named": [
                {"piece": 14}, {"piece": 15, "new": True}, {"piece": 16, "new": True},
                {"piece": 17, "new": True}, {"piece": 9}]})
        self.assertEqual(answer["list"].splitlines(), self.printed().splitlines()[:-1])
        self.assertIn("acme: 6 h 10 min of work in 5 pieces.\n", answer["list"])
        self.assertIn("\nWithout a name: 9 min\n      13:45 to 13:54  Mail - user@example.com\n",
                      answer["list"])
        self.assertEqual({row["writer"] for row in self.held("work_times") if row["start"] >=
                          at("00:00")}, {"chat"})

    def test_a_day_that_was_not_listed_is_named_by_how_it_is_now(self):
        answer = self.name(*NAMED)
        self.assertEqual(len(answer["named"]), 5)
        self.assertEqual([(method, what) for method, what, _ in self.asked()],
                         [("GET", "work"), ("POST", "work/names")])

    def test_an_answer_without_entries_changes_nothing(self):
        before = self.records()
        for args in ({}, {"correct": []}, {"correct": None}):
            answer = self.unchanged(self.name(**args), before)
            self.assertEqual((answer["named"], answer["refused"]), ([], []))
            self.assertIn("6 h 19 min without a name.", answer["list"])

    def test_a_day_without_time(self):
        self.assertEqual(self.name({"stretches": ["09:02"], "piece": 14}, day="2026-03-05"), {
            **SAID, "day": "2026-03-05", "named": [],
            "list": "Nothing was recorded on 2026-03-05.",
            "refused": [{"stretches": ["09:02"], "why": "No stretch of 2026-03-05 that has no name "
                                                        "begins at 09:02."}]})

    def test_a_day_that_is_none(self):
        self.assertEqual(self.name(day="tuesday"), {
            "error": "`day` is 'tuesday', which is not a day like 2026-03-14.",
            "today": "2026-03-10", "clock": CLOCK})

    def test_an_answer_has_ten_refusals_and_says_how_many_more_there_are(self):
        self.assertEqual(self.name(*NAMED)["refused"], [])
        at_night = [f"0{number // 60}:{number % 60:02}" for number in range(70)]
        for entries, corrections, more in ((10, 0, 0), (11, 0, 1), (70, 0, 60), (6, 6, 2)):
            with self.subTest(entries=entries, corrections=corrections):
                answer = self.name(
                    *({"stretches": [begins], "piece": 14} for begins in at_night[:entries]),
                    correct=[{"piece": 41 + number, "title": "Rules"}
                             for number in range(corrections)])
                self.assertEqual(answer["refused"][10:],
                                 [f"... and {more} more"] if more else [])
                self.assertEqual([one["stretches"] for one in answer["refused"][:6]],
                                 [[begins] for begins in at_night[:6]])
                self.assertNotIn("no room here", answer["list"])

    def test_a_refusal_repeats_eighty_characters_of_an_argument(self):
        times = [f"0{number // 60}:{number % 60:02}" for number in range(400)]
        [refused] = self.name({"stretches": times * 9, "piece": 14})["refused"]
        self.assertEqual(refused["stretches"], [*times[:10], "390 more"])
        self.assertLessEqual(len(", ".join(refused["stretches"])), 80)
        self.assertTrue(refused["why"].startswith(
            "No stretch of 2026-03-10 that has no name begins at " + ", ".join(times[:10])
            + " or 390 more. Those that do begin at 09:02, "), refused["why"])
        [refused] = self.name({"stretches": times[:11], "piece": 14})["refused"]
        self.assertEqual(refused["stretches"], times[:11])
        [refused] = self.name({"stretches": ["09:02"], "title": "Rules " * 500})["refused"]
        self.assertIn(f"`{('Rules ' * 10).strip()}", refused["why"])
        self.assertLess(len(refused["why"]), 300)
        for name in ("jobos_work", "jobos_name_work"):
            error = json.loads(self.said(name, day="x" * 20_000))["error"]
            self.assertEqual(error, f"`day` is '{'x' * 79}\u2026', which is not a day like "
                                    "2026-03-14.")

    def test_a_call_with_very_many_wrong_entries_names_ten_of_them(self):
        for entries, correct, of, more in (
                ([{}] * 70, [], "work", 60), ([], ["x"] * 11, "correct", 1),
                ([{"stretches": ["09:02"]}] * 70, [], "work", 59)):
            with self.subTest(of=of, more=more):
                error = self.name(*entries, correct=correct)["error"]
                self.assertEqual(error.count(f" of `{of}`"), 10)
                self.assertTrue(error.endswith(f" ... and {more} more"), error[-60:])
                self.assertLess(len(error), 1_600)

    def test_the_list_gives_way_to_long_refusals(self):
        """What was refused has to be sent again."""
        minutes = range(at("05:00"), at("05:00") + 60 * 110, 60)
        day = self.day()
        day["pieces"] = [{"id": number, "title": "x " * 20, "counts": True, "writer": "pass",
                          "minutes": 1, "before": None, "sentences": [{"text": "x" * 290}],
                          "stretches": [{"from": begins, "to": begins + 60, "minutes": 1,
                                         "clients": [DESK], "gaps": [],
                                         "times": [[DESK, begins, begins + 60]]}]}
                         for number, begins in enumerate(minutes)]
        day["sums"]["work"] = len(minutes)
        with mock.patch.object(type(self.store.work), "day", return_value=day):
            said = self.said("jobos_name_work", day="2026-03-10", work=[
                {"stretches": [f"0{hour}:{minute}" for minute in range(10, 21)], "piece": 14}
                for hour in range(4)] + [{"stretches": [f"1{hour}:{minute}"], "piece": 14}
                                         for hour in range(8, 10) for minute in range(20, 25)])
        self.assertLessEqual(len(said), 17_000)
        self.assertGreater(len(said), 16_000)
        self.assertRegex(json.loads(said)["list"], r"\n\(no room here for \d+ more of this day\)$")

    def test_the_list_of_a_day_with_very_many_names_has_a_bound(self):
        day = self.day()
        day["pieces"] = [{"id": number, "title": "x " * 20, "counts": True, "writer": "pass",
                          "minutes": 9, "before": None, "sentences": [{"text": "x" * 290}],
                          "stretches": [{"from": at("05:00"), "to": at("05:09"), "minutes": 9,
                                         "clients": [DESK], "gaps": [],
                                         "times": [[DESK, at("05:00"), at("05:09")]]}]}
                         for number in range(90)]
        day["sums"]["work"] = 9 * 90
        with mock.patch.object(type(self.store.work), "day", return_value=day):
            told = self.name()["list"]
        self.assertLessEqual(len(json.dumps(told)), 12_000)
        self.assertRegex(told, r"\n\(no room here for \d\d more of this day\)$")


class WhatWasListed(Case):
    """A name is for the time that the agent was shown, however the day is cut by then."""

    @contextlib.contextmanager
    def before_all_is_read(self):
        """In it the last ten minutes are not read yet, so that the stretch from 16:12 ends at
        16:20. Behind it that goes on until 16:30."""
        late = "16:20", "16:30"
        rows = self.store._all("SELECT * FROM screen_text WHERE (client, name) IN (SELECT client, "
                               "name FROM segments WHERE track = 'v' AND start >= ? AND start < ?)",
                               [*map(at, late)])
        self.forget(*late)
        yield
        with self.store.transaction() as db:
            db.executemany(f"INSERT INTO screen_text VALUES ({', '.join('?' * len(rows[0]))})",
                           map(tuple, rows))

    def test_the_time_that_is_named_is_that_of_the_list(self):
        with self.before_all_is_read():
            self.work(chat="s1")
        self.name({"stretches": ["16:12"], "piece": 9}, chat="s1")
        self.assertEqual(self.has("16:12", "16:19", "16:20"),
                         {"16:12": (9, "chat"), "16:19": (9, "chat"), "16:20": None})

    def test_two_chats_with_the_same_day_do_not_take_each_other_s_stretches(self):
        with self.before_all_is_read():
            self.work(chat="s1")
        self.work(chat="s2")
        self.name({"stretches": ["16:12"], "piece": 14}, chat="s2")
        self.assertEqual(self.has("16:12", "16:19", "16:20", "16:29"),
                         {one: (14, "chat") for one in ("16:12", "16:19", "16:20", "16:29")})
        self.name({"stretches": ["16:12"], "piece": 9}, chat="s1")
        self.assertEqual(self.has("16:12", "16:19", "16:20", "16:29"),
                         {"16:12": (9, "chat"), "16:19": (9, "chat"),
                          "16:20": (14, "chat"), "16:29": (14, "chat")})

    def test_a_list_in_which_everything_has_a_name_counts_as_well(self):
        """What two stretches were before is one stretch in it, and that is what was shown last."""
        self.work()
        self.timed(14, "09:02 09:48", "09:56 11:40", "12:25 13:54", "14:10 16:30")
        told = self.work()
        self.assertNotIn("without_a_name", told)
        self.assertIn("\n      09:02 to 11:40 (2 h 30 min), 12:25 to 13:54,", told["list"])
        self.name({"stretches": ["09:02"], "piece": 9})
        self.assertEqual(self.has("09:02", "10:09", "11:39", "12:25"),
                         {"09:02": (9, "chat"), "10:09": (9, "chat"), "11:39": (9, "chat"),
                          "12:25": (14, "pass")})

    def test_another_chat_and_one_without_a_name_go_by_the_day_as_it_is(self):
        self.work(chat="s1")
        self.work(chat="")
        self.assertEqual({chat for chat, *_ in work.LISTED}, {"s1"})
        for chat in ("s2", ""):
            with self.subTest(chat=chat):
                with mock.patch.object(tools.Server, "about_job", autospec=True,
                                       side_effect=tools.Server.about_job) as asked:
                    self.name({"stretches": ["09:00"], "piece": 9}, chat=chat)
                self.assertIn(mock.call(mock.ANY, "work", handed_on=True, day="2026-03-10"),
                              asked.mock_calls)

    def test_the_newest_fifty_days_are_kept(self):
        self.assertEqual(work.MOST_LISTED, 50)
        with mock.patch.object(work, "MOST_LISTED", 4):
            for chat in ("s0", "s1", "s2", "s3", "s1", "s4"):
                self.work(chat=chat)
        self.assertEqual([chat for chat, *_ in work.LISTED], ["s2", "s3", "s1", "s4"])

    def test_a_job_and_a_day_have_a_list_each(self):
        self.work()
        self.assertEqual([*work.LISTED], [("s1", "acme", "2026-03-10")])
        self.assertEqual(len(self.why({"stretches": ["09:02"], "piece": 14}, day="2026-03-09")), 1)

    def test_a_part_of_a_stretch_can_still_be_called_by_when_it_began(self):
        """The two are one stretch once they have the same name, and the list shows one."""
        self.work()
        answer = self.name({"stretches": ["09:02", "10:09"], "piece": 14})
        self.assertIn("\n      09:02 to 10:25 (1 h 15 min)\n", answer["list"])
        self.name({"stretches": ["10:09"], "title": "Review of pull requests"})
        self.assertEqual(self.has("09:02", "10:09"), {"09:02": (14, "chat"), "10:09": (15, "chat")})

    def test_what_begins_there_in_the_last_list_is_what_is_meant(self):
        self.work()
        self.name({"stretches": ["09:02", "10:09"], "piece": 14})
        self.name({"stretches": ["09:02"], "piece": 9})
        self.assertEqual(self.has("09:02", "10:09"), {"09:02": (9, "chat"), "10:09": (9, "chat")})

    def test_a_time_that_comes_twice_is_called_with_its_offset(self):
        listing = work.Listing("2026-10-25", {"02:30 +02:00": [["c", 0, 60]],
                                              "02:30 +01:00": [["c", 3600, 3660]]},
                               ["02:30 +02:00", "02:30 +01:00"], {})
        one = work._to_give({"stretches": ["  02:30  +01:00"], "piece": 1})
        entry = work._entry(one, listing, "chat")
        self.assertEqual(entry, {"times": [["c", 3600, 3660]], "piece": 1})
        with self.assertRaisesRegex(tools.No, r"begins at 02:30\. Those that do begin at 02:30 "
                                              r"\+02:00 and 02:30 \+01:00\.$"):
            work._entry({"stretches": ["02:30"], "piece": 1}, listing, "chat")


class WrongForms(Case):
    """A call in which something has the wrong form is refused as a whole, before the server is
    asked for anything of the job's work. In the daily pass nothing is noted as left by it."""

    LISTS = "`{}` is a list with an object for each piece of work."
    STRETCHES = "`stretches` is a list of the times at which they begin, such as 09:02."
    CORRECT = ("it has `piece`, the number of a piece of work, and what is to change: `title`, "
               "`into` or `no_work`.")

    def refused(self, *said: str, **args) -> None:
        """Hold a call to be refused with these sentences, for a chat and for the pass."""
        self.work(PASS)
        before = self.records()
        self.asked()
        for run in (None, PASS):
            with self.subTest(args=args, run=run):
                answer = self.unchanged(json.loads(self.said("jobos_name_work", run, **{
                    "day": "2026-03-10", **args})), before)
                self.assertEqual(answer, {
                    "today": "2026-03-10", "clock": CLOCK,
                    "error": " ".join([work.NOT_READ, *said])})
                self.assertEqual(self.asked(), [])

    def test_what_is_no_list(self):
        for name in ("work", "correct"):
            for given in ({}, {"stretches": ["09:02"], "piece": 14}, "x", "", "[]", 0, False, 14):
                self.refused(self.LISTS.format(name), **{name: given})

    def test_an_entry_without_times(self):
        for entry in (None, "09:02", [], {}, {"stretches": [], "piece": 14}, {"piece": 14},
                      {"stretches": {"09:02": 14}}, {"stretches": 902}, {"stretches": ""},
                      {"stretches": "09:02 and 10:09", "piece": 14}, {"stretches": [902]},
                      {"stretches": ["09:02", "booking-rules.md - Editor"], "piece": 14},
                      {"stretches": ["09:02", None], "piece": 14}, {"stretches": [["09:02"]]},
                      {"stretches": ["09:02 to 10:09"], "piece": 14},
                      {"stretches": ["2026-03-10T09:02:00"], "piece": 14}):
            self.refused(f"Entry 1 of `work`: {self.STRETCHES}", work=[entry])

    def test_a_key_of_an_entry_that_is_something_else(self):
        number, text = "`{}` is the number of a piece of work.", "`{}` is a text."
        for more, said in (
                *(({"piece": given}, number.format("piece"))
                  for given in ("the rules", [14], -14, 14.5, True, False, "9" * 16)),
                *(({"title": given}, text.format("title")) for given in (14, ["Rules"], False)),
                *(({"sentence": given}, text.format("sentence")) for given in (14, {}, True))):
            self.refused(f"Entry 2 of `work`: {said}", work=[
                {"stretches": ["10:09"], "piece": 14}, {"stretches": ["09:02"], **more}])
        for more, said in (({"piece": "the rules"}, number.format("piece")),
                           ({"into": [9]}, number.format("into")),
                           ({"title": 9}, text.format("title"))):
            self.refused(f"Entry 1 of `correct`: {said}", correct=[
                {"piece": 14, "title": "Rules", **more}])

    def test_a_yes_or_no_that_is_neither(self):
        said = "`{}` is true or false."
        for given in ("yes", "no", "", "1", "none", 1, 0, [], {}, [True]):
            self.refused(f"Entry 2 of `work`: {said.format('out')}", work=[
                {"stretches": ["10:09"], "piece": 14}, {"stretches": ["09:02"], "out": given}])
            self.refused(f"Entry 1 of `correct`: {said.format('no_work')}", correct=[
                {"piece": 14, "title": "Rules", "no_work": given}])

    def test_a_yes_or_no_as_a_text_is_what_it_says(self):
        self.name(*NAMED)
        for no in (False, "false", "False", " FALSE "):
            with self.subTest(no=no):
                answer = self.name({"stretches": ["10:09"], "piece": 14, "out": no},
                                   correct=[{"piece": 14, "title": f"Rules {no!r}", "no_work": no}])
                self.assertEqual((answer["named"], answer["corrected"]), ([{"piece": 14}], [14]))
                self.assertEqual({row["id"]: row["counts"] for row in self.held("work")}[14], 1)
        for yes in (True, "true", "True", " TRUE "):
            with self.subTest(yes=yes):
                self.name({"stretches": ["10:09"], "piece": 14}, correct=[
                    {"piece": 14, "no_work": "false"}])
                answer = self.name({"stretches": ["10:09"], "out": yes},
                                   correct=[{"piece": 14, "no_work": yes}])
                self.assertEqual((answer["named"], answer["corrected"]), ([{"out": True}], [14]))
                self.assertEqual(self.has("10:09"), {"10:09": (None, "chat")})
                self.assertEqual({row["id"]: row["counts"] for row in self.held("work")}[14], 0)

    TWICE = ("Entries {} and {} of `work` both have the time from {}, and a stretch belongs into "
             "one of them.")

    def test_a_stretch_that_two_entries_name(self):
        one, other = {"stretches": ["09:02"], "piece": 14}, {"stretches": ["11:00", "09:02"]}
        self.refused(self.TWICE.format(1, 3, "09:02"), work=[
            one, {"stretches": ["10:09", "10:09"], "piece": 14}, other | {"piece": 9}])
        for more in ({"out": True}, {"title": "Another"}, {"piece": 14}):
            self.refused(self.TWICE.format(1, 2, "09:02"), work=[one, other | more])
        self.refused(self.TWICE.format(1, 2, "09:02"), self.TWICE.format(2, 3, "11:00"),
                     self.TWICE.format(1, 3, "09:02"), work=[one, other, other])

    def test_two_stretches_that_have_the_same_minutes(self):
        """What two stretches were before is one of them by now, and can still be called by either
        time. Nothing of the call is done, not even what stands first in it."""
        self.work()
        self.name({"stretches": ["09:02", "10:09"], "piece": 14})
        before = self.records()
        self.asked()
        answer = self.unchanged(self.name(
            {"stretches": ["09:02"], "piece": 9}, {"stretches": ["10:09"], "out": True},
            correct=[{"piece": 14, "title": "Rules"}]), before)
        self.assertEqual(answer["error"], f"{work.NOT_READ} {self.TWICE.format(1, 2, '10:09')}")
        self.assertEqual(self.asked(), [])

    def test_two_stretches_of_a_day_that_was_not_listed(self):
        """The day is asked for, and then nothing is changed."""
        self.timed(14, "09:02 09:48", "09:56 10:25", writer="chat")
        before = self.records()
        with mock.patch.object(work, "_listing", return_value=work.Listing("2026-03-10", {
                "09:02": [[DESK, at("09:02"), at("10:25")]],
                "10:09": [[DESK, at("10:09"), at("10:25")]]}, [], {})):
            answer = self.unchanged(self.name({"stretches": ["09:02"], "piece": 9},
                                              {"stretches": ["10:09"], "piece": 9}), before)
        self.assertEqual(answer["error"], f"{work.NOT_READ} {self.TWICE.format(1, 2, '10:09')}")
        self.assertEqual([(method, what) for method, what, _ in self.asked()], [("GET", "work")])

    def test_a_correction_that_changes_nothing(self):
        for one in (None, "14", [], {}, {"piece": 14}, {"piece": 14, "title": ""},
                    {"title": "Rules"}, {"piece": 0, "title": "Rules"},
                    {"piece": 14, "no_work": None}):
            self.refused(f"Entry 1 of `correct`: {self.CORRECT}", correct=[one])

    def test_each_wrong_entry_is_named_by_its_place(self):
        self.refused(f"Entry 2 of `work`: {self.STRETCHES}", f"Entry 3 of `work`: {self.STRETCHES}",
                     f"Entry 1 of `correct`: {self.CORRECT}",
                     work=[*NAMED[:1], {}, {"stretches": []}], correct=[{"piece": 14}])

    def test_a_time_as_a_text_is_a_list_of_one(self):
        for run, chat in ((None, "s1"), (PASS, "s2")):
            self.work(run, chat)
            with self.subTest(run=run):
                begins = "09:02" if run is None else " 10:09 "
                answer = self.name({"stretches": begins, "piece": 14}, run=run, chat=chat)
                self.assertEqual((answer["named"], answer["refused"]), ([{"piece": 14}], []))
        self.assertEqual(self.has("09:02", "10:09"), {"09:02": (14, "chat"), "10:09": (14, "pass")})

    def test_a_number_as_a_text_is_a_number(self):
        answer = self.name({"stretches": ["09:02"], "piece": "14"},
                           {"stretches": ["10:09"], "piece": 9.0},
                           correct=[{"piece": " 14 ", "title": "Rules"}])
        self.assertEqual((answer["named"], answer["corrected"], answer["refused"]),
                         ([{"piece": 14}, {"piece": 9}], [14], []))


class InTheDescriptions(unittest.TestCase):
    """What an error asks for, or an answer has without a word on it, stands in the description of
    the tool: a model does what that text asks for more often than what an answer does."""

    def test_what_to_do_with_a_call_that_was_refused_or_failed(self):
        for asked in ("Where the whole call is refused for its form, nothing of it was written: "
                      "put it right and send all of it again.",
                      "After a failure ask jobos_work what is there by now, and send only what is "
                      "missing."):
            self.assertIn(asked, schemas.NAME_WORK["description"])

    def test_what_the_earlier_days_of_an_answer_are(self):
        self.assertIn("`open` names earlier days that still have time without a name.",
                      schemas.WORK["description"])


class Refusals(Case):
    """What is refused reaches the agent as a sentence, and costs the other entries nothing."""

    def test_a_time_at_which_no_stretch_begins_names_those_at_which_one_does(self):
        self.work()
        self.asked()
        answer = self.name({"stretches": ["09:02", "09:00", "10:10"], "piece": 14},
                           {"stretches": ["16:12"], "piece": 9})
        self.assertEqual(answer["refused"], [{
            "stretches": ["09:02", "09:00", "10:10"],
            "why": "No stretch of 2026-03-10 that has no name begins at 09:00 or 10:10. Those that "
                   "do begin at 09:02, 10:09, 10:25, 11:00, 12:25, 13:20, 13:45, 14:10, 15:05, "
                   "15:48 and 16:12."}])
        self.assertEqual(answer["named"], [{"piece": 9}])
        self.assertEqual(len(self.asked()[0][2]["names"]), 1, "nothing is sent of the other one")
        self.assertEqual(self.has("09:02", "16:12"), {"09:02": None, "16:12": (9, "chat")})

    def test_a_chat_is_told_too_where_the_others_begin_and_the_pass_is_not(self):
        self.work()
        self.name(*NAMED)
        [why] = self.why({"stretches": ["09:00"], "piece": 14})
        self.assertEqual(why, "No stretch of 2026-03-10 that has no name begins at 09:00. Those "
                              "that do begin at 13:45. Those that have one begin at 09:02, 10:09, "
                              "10:25, 11:00, 12:25, 13:20, 14:10, 15:05, 15:48 and 16:12.")
        [why] = self.why({"stretches": ["09:00"], "piece": 14}, run=PASS, chat="s2")
        self.assertEqual(why, "No stretch of 2026-03-10 that has no name begins at 09:00. Those "
                              "that do begin at 13:45.")

    def test_the_server_refuses_in_its_own_words(self):
        self.work()
        one = {"stretches": ["09:02"]}
        for entry, said in (
                (one, "Give either `piece` or `title` with the stretches that belong to it."),
                (one | {"piece": 14, "title": "Another"},
                 "Give either `piece` or `title` with the stretches that belong to it."),
                (one | {"piece": 41},
                 "This job has no piece of work 41. Its pieces are listed under `pieces`."),
                (one | {"title": "Wrote it down."},
                 "`Wrote it down.` is not a title. A title is two to eight words for what was "
                 "worked on, such as `Booking rules for returns`, without a period at its end. "
                 "What was done belongs into `sentence`."),
                (one | {"title": "booking RULES for returns"},
                 "Piece 14 has this title already: `Booking rules for returns`. Give its number if "
                 "this goes on with it, or another title."),
                (one | {"piece": 14, "sentence": "x" * 301},
                 "The sentence has 301 characters, and 300 are the most. Say in one what was done "
                 "and where it stood.")):
            with self.subTest(entry=entry):
                self.assertEqual(self.why(entry), [said])

    def test_time_that_was_deleted_since_it_was_listed(self):
        self.work()
        self.delete(at("11:00"), at("11:10"))
        self.assertEqual(self.why({"stretches": ["11:00"], "piece": 14}), [
            "Nothing is recorded from 11:00 to 11:10, or it was deleted since. JobOS counts only "
            "what was recorded."])

    def test_more_new_pieces_than_a_day_can_have(self):
        with mock.patch.object(work_names, "NEW", 1):
            answer = self.name({"stretches": ["09:02"], "title": "One"},
                               {"stretches": ["10:09"], "title": "Two"})
        self.assertEqual((answer["named"], [one["stretches"] for one in answer["refused"]]),
                         ([{"piece": 15, "new": True}], [["10:09"]]))
        self.assertIn("were begun for this day already.", answer["refused"][0]["why"])

    def test_those_that_were_taken_and_those_that_were_not_keep_their_order(self):
        answer = self.name({"stretches": ["09:02"], "title": "One"},
                           {"stretches": ["09:00"], "piece": 14},
                           {"stretches": ["10:09"], "out": True},
                           {"stretches": ["10:25"], "title": "No."},
                           {"stretches": ["11:00"], "piece": 9},
                           correct=[{"piece": 41, "title": "Four"},
                                    {"piece": 14, "title": "Rules"}])
        self.assertEqual(answer["named"], [{"piece": 15, "new": True}, {"out": True}, {"piece": 9}])
        self.assertEqual(answer["corrected"], [14])
        self.assertEqual([one.get("stretches") or one["piece"] for one in answer["refused"]],
                         [["09:00"], ["10:25"], 41])

    def test_what_a_model_fills_in_without_a_need_does_no_harm(self):
        answer = self.name(
            {"stretches": ["09:02"], "piece": "14", "title": "", "out": False, "sentence": None},
            {"stretches": ["10:09", "10:09"], "piece": 0, "title": "Review of pull requests",
             "minutes": 16})
        self.assertEqual((answer["named"], answer["refused"]),
                         ([{"piece": 14}, {"piece": 15, "new": True}], []))


class ThePass(Case):
    def left(self) -> list[str]:
        """The times that the server was last told of as left without a name."""
        [*_, body] = [body for _, what, body in self.asked() if what == "work/names"]
        return [f"{self.by.written(begins, '%H:%M')} {self.by.written(ends, '%H:%M')}"
                for _, begins, ends in body["left"]]

    def test_what_it_was_shown_and_does_not_name_is_not_shown_to_it_again(self):
        self.work(PASS)
        answer = self.name(*NAMED, run=PASS)
        self.assertEqual(len(answer["named"]), 5)
        self.assertEqual(self.left(), ["13:45 13:54"])
        self.assertEqual(self.has("09:02", "13:45"), {"09:02": (14, "pass"),
                                                      "13:45": (None, "pass")})
        self.assertIn("  Mail - user@example.com (the daily pass did not say what this was)",
                      answer["list"])
        self.assertNotIn("without_a_name", self.work(PASS))

    def test_what_is_refused_is_not_left_out_yet_and_is_when_it_is_not_put_right(self):
        self.work(PASS)
        first = [{"stretches": ["09:02"], "title": "No."}, {"stretches": ["10:09"], "title": "No."},
                 {"stretches": ["10:25", "10:26"], "piece": 14}]
        self.assertEqual(len(self.name(*first, run=PASS)["refused"]), 3)
        self.assertEqual(self.left(), [
            "11:00 11:40", "12:25 13:20", "13:20 13:45", "13:45 13:54", "14:10 15:05",
            "15:05 15:48", "15:48 16:12", "16:12 16:30"])
        self.assertEqual(self.has("09:02", "10:09", "10:25"),
                         dict.fromkeys(("09:02", "10:09", "10:25")))
        answer = self.name({"stretches": ["09:02"], "piece": 14}, run=PASS)
        self.assertEqual(answer["named"], [{"piece": 14}])
        self.assertEqual(self.has("09:02", "10:09", "10:25"), {
            "09:02": (14, "pass"), "10:09": (None, "pass"), "10:25": (None, "pass")})

    def test_what_has_no_words_is_not_left_out_because_it_can_get_some(self):
        self.forget("15:50", "16:30")
        self.assertIn("15:50 to 16:30  40 min  recorded, not read yet",
                      self.work(PASS)["without_a_name"])
        self.name(run=PASS)
        self.assertEqual(self.left()[-1], "15:05 15:50")
        self.assertIsNone(self.has("15:50")["15:50"])

    def test_where_nothing_reads_the_words_it_goes_by_the_windows(self):
        """What it was shown and does not name is not shown to it again, as with words."""
        self.forget("09:00", "16:30")
        self.there = False
        self.log_windows()
        told = self.work(PASS)["without_a_name"]
        self.assertIn("\n15:05 to 15:48  43 min\n  22 min  user@testserver: ~, Terminal\n", told)
        self.name({"stretches": ["09:02"], "piece": 14}, run=PASS)
        self.assertEqual(self.left()[0], "10:09 10:25")
        self.assertEqual(self.has("09:02", "15:05"), {"09:02": (14, "pass"),
                                                      "15:05": (None, "pass")})
        self.assertNotIn("without_a_name", self.work(PASS))

    def test_what_still_gets_words_is_not_left_out_for_its_windows(self):
        self.forget("15:50", "16:30")
        self.log_windows()
        self.assertIn("  6 min  Re: Delivery note of Tuesday, Mail\n",
                      self.work(PASS)["without_a_name"] + "\n")
        self.name(run=PASS)
        self.assertEqual(self.left()[-1], "15:48 16:12", "of which two minutes are read")
        self.assertIsNone(self.has("16:12")["16:12"])

    def test_what_had_no_room_in_the_answer_is_not_left_out(self):
        with mock.patch.object(work, "MOST", 2_400):
            told = self.work(PASS)["without_a_name"]
        self.assertRegex(told, r"\n\(no room here for \d more of the stretches\)$")
        shown = [line[:5] for line in told.splitlines() if line[2:3] == ":"]
        self.assertLess(len(shown), 11)
        self.name(run=PASS)
        # The first stretch has two parts, because a time that was not recorded lies in it.
        self.assertEqual([one[:5] for one in self.left()], ["09:02", "09:56", *shown[1:]])

    def test_what_came_since_the_list_is_not_left_out(self):
        self.work(PASS)
        [listing] = work.LISTED.values()
        del listing.shown["16:12"]
        self.name(run=PASS)
        self.assertEqual(self.left()[-1], "15:48 16:12")

    def test_a_call_without_a_list_leaves_nothing_out_and_an_empty_one_does(self):
        """The skill has the pass send an empty list where it can name nothing."""
        self.work(PASS)
        for args in ({}, {"work": None}):
            self.said("jobos_name_work", PASS, day="2026-03-10", **args)
            self.assertEqual(self.left(), [])
        self.name(run=PASS)
        # Eleven stretches, of which the first has a time in it that was not recorded.
        self.assertEqual(len(self.left()), 12)

    def test_where_nothing_was_listed_nothing_is_left_out(self):
        self.name({"stretches": ["09:02"], "piece": 14}, run=PASS)
        self.assertEqual(self.left(), [])

    def test_a_chat_and_an_agent_over_mcp_leave_nothing_out(self):
        self.work()
        self.name({"stretches": ["09:02"], "piece": 14})
        self.assertEqual(self.left(), [])

    def test_it_names_and_changes_nothing(self):
        """Neither what the person did, nor what an agent did before."""
        self.timed(14, "09:02 09:48", "09:56 10:09", "10:09 10:25", writer="chat")
        self.timed(9, "10:25 11:00", writer="person")
        before = self.records()
        nothing = "The daily pass gives names to time that has none, and changes nothing."
        answer = self.unchanged(self.name(
            {"stretches": ["09:02"], "piece": 9}, {"stretches": ["13:45"], "out": True},
            {"stretches": ["10:25"], "piece": 9}, run=PASS,
            correct=[{"piece": 14, "title": "Rules"}, {"piece": 14, "into": 9},
                     {"piece": 14, "no_work": True}]), before)
        self.assertEqual([one["why"] for one in answer["refused"]], [
            "The time from 09:02 has a name by now: 14, `Booking rules for returns`. Leave it out.",
            nothing, "The time from 10:25 has a name by now: 9, `Mail and small requests`. Leave "
                     "it out.", nothing, nothing, nothing])
        self.assertNotIn("corrected", answer)

    def test_with_the_switch_off_it_names_nothing(self):
        self.store.job_settings.change("acme", {"name_work": False}, "command")
        before = self.records()
        answer = self.unchanged(self.name(*NAMED, run=PASS, correct=[
            {"piece": 14, "title": "Rules"}]), before)
        self.assertEqual(answer, {**SAID, "note": work.SWITCHED_OFF})
        self.assertEqual([what for _, what, _ in self.asked()], ["settings"])
        self.assertEqual(len(self.name(*NAMED)["named"]), 5, "the switch holds the pass alone")

    def test_with_the_switch_turned_off_while_it_runs_the_server_refuses(self):
        self.store.job_settings.change("acme", {"name_work": False}, "command")
        before = self.records()
        with mock.patch.object(work, "_names_work", return_value=True):
            answer = self.unchanged(self.name(*NAMED, run=PASS), before)
        self.assertEqual(answer, {
            "today": "2026-03-10", "clock": CLOCK, "code": "naming_off",
            "error": "The daily pass does not name the work of this job. `jobos server job set "
                     "acme --name-work on` has it do so."})

    def test_a_pass_without_the_screens_does_not_get_the_tool(self):
        self.context.settings["evening_screens"] = "without"
        before = self.records()
        self.assertEqual(self.unchanged(self.name(*NAMED, run=PASS), before),
                         {"error": evening.REFUSED})
        self.assertEqual(self.asked(), [])


class AnotherRun(Case):
    def test_another_scheduled_run_names_nothing(self):
        """Nor does one of which Hermes does not say what it is. The person is told of no reading:
        the agent is given nothing of the day."""
        self.timed(14, "09:02 09:48", writer="chat")
        before = self.records()
        for run in (OTHER, {}, 0, RuntimeError("Hermes does not say")):
            for args in ({"entries": NAMED}, {"entries": [{"stretches": ["09:02"], "out": True}]},
                         {"correct": [{"piece": 14, "title": "Rules"}]},
                         {"correct": [{"piece": 14, "into": 9}]},
                         {"correct": [{"piece": 14, "no_work": True}]}, {}):
                with self.subTest(run=run, args=args):
                    given = dict(args)
                    answer = self.unchanged(self.name(*given.pop("entries", ()), run=run, **given),
                                            before)
                    self.assertEqual(answer, {
                        "today": "2026-03-10", "clock": CLOCK, "code": "unattended",
                        "error": "JobOS takes names from the person, from a chat and from its own "
                                 "daily pass. This run is none of these, or Hermes did not say "
                                 "what it is, so nothing was written"})
        with mock.patch.object(tools.Server, "about_job", autospec=True,
                               side_effect=tools.Server.about_job) as asked:
            self.name(run=OTHER)
        self.assertIn(mock.call(mock.ANY, "work", handed_on=False, day="2026-03-10"),
                      asked.mock_calls)


class InAChat(Case):
    """What the person asks an agent to change."""

    def setUp(self):
        super().setUp()
        self.work()
        self.name(*NAMED)

    def test_a_stretch_goes_to_another_piece_or_to_a_new_one(self):
        answer = self.name({"stretches": ["10:09"], "piece": 9},
                           {"stretches": ["13:20"], "title": "Photographs of the shelves"})
        self.assertEqual((answer["named"], answer["refused"]),
                         ([{"piece": 9}, {"piece": 18, "new": True}], []))
        self.assertEqual(self.has("09:02", "10:09", "12:25", "13:20"), {
            "09:02": (14, "chat"), "10:09": (9, "chat"), "12:25": (16, "chat"),
            "13:20": (18, "chat")})

    def test_a_stretch_goes_to_no_piece(self):
        self.asked()
        answer = self.name({"stretches": ["16:12", "10:09"], "out": True})
        self.assertEqual(self.asked()[0], ("POST", "work/put", {"writer": "chat", "out": True,
                                                                "times": [
            [at("10:09"), at("10:25")], [at("16:12"), at("16:30")]]}))
        self.assertEqual((answer["named"], answer["refused"]), ([{"out": True}], []))
        self.assertEqual(self.has("10:09", "16:12"),
                         {"10:09": (None, "chat"), "16:12": (None, "chat")})
        self.assertIn("\nIn no piece: 34 min\n", answer["list"])

    def test_a_stretch_that_is_called_by_two_of_its_times_goes_to_no_piece(self):
        """10:09 was the beginning of a stretch of its own, and is within the one from 09:02 now."""
        self.asked()
        answer = self.name({"stretches": ["10:09", "09:02"], "out": True})
        self.assertEqual(self.asked()[0][2]["times"], [
            [at("09:02"), at("09:48")], [at("09:56"), at("10:25")]])
        self.assertEqual((answer["named"], answer["refused"]), ([{"out": True}], []))
        self.assertEqual(self.has("09:02", "10:09"),
                         {"09:02": (None, "chat"), "10:09": (None, "chat")})
        # The one from 13:20 ended at 13:45, and the one that it is a part of goes on after that.
        self.name({"stretches": ["13:45"], "piece": 16})
        self.asked()
        self.name({"stretches": ["12:25", "13:20"], "out": True})
        self.assertEqual(self.asked()[0][2]["times"], [[at("12:25"), at("13:54")]])

    def test_what_belongs_to_no_piece_has_nothing_beside_it(self):
        for more in ({"piece": 14}, {"title": "News and mail"}, {"sentence": "Read the news."}):
            with self.subTest(more=more):
                self.assertEqual(self.why({"stretches": ["16:12"], "out": True, **more}), [
                    "Time that belongs to no piece has `out` alone beside its `stretches`."])

    def test_the_sentence_of_a_piece_for_the_day_is_another(self):
        self.name({"stretches": ["15:05"], "piece": 17, "sentence": "The nightly import runs."})
        self.assertIn("The nightly import runs.", self.said_of(17))

    def said_of(self, piece: int) -> list[str]:
        return [row["text"] for row in self.held("work_sentences") if row["work"] == piece]

    def test_a_piece_is_renamed_joined_and_no_work(self):
        answer = self.name(correct=[
            {"piece": 14, "title": "Rules for returned goods"}, {"piece": 15, "into": 9},
            {"piece": 17, "no_work": True},
            {"piece": 16, "title": "Shelves in the north", "no_work": True}])
        self.assertEqual((answer["corrected"], answer["refused"], answer["named"]),
                         ([14, 15, 17, 16], [], []))
        self.assertTrue(answer["list"].startswith(
            "Tuesday 2026-03-10, acme: 3 h 43 min of work in 2 pieces.\n\n"
            "  14  Rules for returned goods "), answer["list"])
        self.assertIn("\nNo work: 2 h 27 min\n", answer["list"])
        self.assertEqual({row["id"]: (row["title"], row["part_of"], row["counts"])
                          for row in self.held("work")}[16], ("Shelves in the north", None, 0))
        self.name(correct=[{"piece": 17, "no_work": False}])
        self.assertEqual({row["id"]: row["counts"] for row in self.held("work")}[17], 1)

    def test_a_no_work_that_a_model_filled_in_says_nothing(self):
        self.name(correct=[{"piece": 17, "no_work": True}])
        for more in ({"title": "Update of the server for tests"}, {"into": 14}):
            self.asked()
            self.name(correct=[{"piece": 17, "no_work": False, **more}])
            self.assertEqual([body for _, _, body in self.asked()][:-1],
                             [{"writer": "chat", "piece": 17, **more}])

    def test_the_server_refuses_a_correction_in_its_own_words(self):
        for one, said in (
                ({"piece": 41, "title": "Four"},
                 "This job has no piece of work 41. Its pieces are listed under `pieces`."),
                ({"piece": 14, "into": 14}, "A piece of work cannot be joined to itself."),
                ({"piece": 14, "title": "weekly planning"},
                 "Piece 15 has this title already: `Weekly planning`. Give its number if this goes "
                 "on with it, or another title.")):
            with self.subTest(one=one):
                before = self.records()
                answer = self.unchanged(self.name(correct=[one]), before)
                self.assertEqual(answer["refused"], [{"piece": one["piece"], "why": said}])


class WhatThePersonDid(Case):
    def test_no_agent_changes_it(self):
        """Neither in a chat nor over MCP, and the answer says how the person can."""
        self.timed(14, "09:02 09:48", "09:56 10:09", "14:10 15:05", writer="person")
        self.timed(None, "16:12 16:30", writer="person")
        self.sentence(14, "Read the rules.", "09:02 09:48", writer="person")
        self.piece("Shelves", "11:00 11:40", id=20, writer="person", counted="person", counts=0)
        self.piece("Count", "12:25 13:20", id=21, writer="chat", part_of=20, joined="person")
        persons = {"stretches": ["10:09"], "piece": 14, "sentence": "Something else."}
        for writer in ("chat", "mcp"):
            self.work()
            before = self.records()
            with self.subTest(writer=writer), mock.patch.dict(self.context.settings,
                                                              {"writer": writer}):
                answer = self.unchanged(self.as_writer(
                    writer, {"stretches": ["09:02"], "piece": 9},
                    {"stretches": ["14:10"], "out": True}, {"stretches": ["16:12"], "piece": 9},
                    {"stretches": ["11:00"], "title": "Another"}, persons, correct=[
                        {"piece": 20, "title": "Another"}, {"piece": 20, "no_work": False},
                        {"piece": 21, "into": 14}]), before)
                self.assertEqual([one["why"] for one in answer["refused"]], [
                    PERSONS.format("the time from 09:02"), PERSONS.format("the time from 14:10"),
                    PERSONS.format("the time from 16:12"), PERSONS.format("the time from 11:00"),
                    PERSONS.format("the sentence of piece 14 for this day")
                    + " Without `sentence` the time is taken.",
                    *[PERSONS.format("this")] * 3])
                self.assertEqual(answer["named"], [])
                self.assertNotIn("failed", answer)

    def as_writer(self, writer: str, *entries, **more) -> dict:
        """The answer to an agent that writes as this one."""
        settings = {**self.context.settings, "writer": writer, "chat": "s1"}
        return json.loads(work.name(settings, {"day": "2026-03-10", "work": list(entries), **more}))


class TwoComputers(Case):
    SECOND = True

    def test_a_stretch_of_two_computers_is_named_with_the_parts_of_each(self):
        self.work()
        self.asked()
        self.name({"stretches": ["15:05"], "piece": 14})
        [(_, _, body)] = self.asked()[:1]
        self.assertEqual(len({client for client, *_ in body["names"][0]["times"]}), 2)
        self.name({"stretches": ["15:05"], "out": True})
        self.assertEqual(self.has("15:05", "15:47"), dict.fromkeys(("15:05", "15:47"),
                                                                   (None, "chat")))


class ByMcp(Case):
    def call(self, name: str, **args) -> dict:
        answer = mcp._call("acme", {"name": name, "arguments": args})
        return json.loads(answer["content"][0]["text"])

    def test_an_agent_over_mcp_names_a_day_and_is_said_to_write(self):
        paths.prepare(paths.dirs())
        with mock.patch.object(mcp.hermes, "settings", lambda dirs, job: self.context.settings):
            self.assertIn("without_a_name", self.call("jobos_work"))
            answer = self.call("jobos_name_work", day="2026-03-10", work=NAMED)
        self.assertEqual((len(answer["named"]), answer["refused"]), (5, []))
        self.assertEqual(self.has("09:02"), {"09:02": (14, "mcp")})
        self.assertEqual(work.LISTED, {}, "one program can have several conversations")
        [tool] = [one for one in mcp._list("acme", {})["tools"] if one["name"] == "jobos_name_work"]
        self.assertEqual(tool["annotations"], {"readOnlyHint": False})


class WhereSomethingFails(Case):
    def test_an_older_server_is_told_in_one_sentence(self):
        ask = tools.Server._ask

        def older(server, method, target, body=None, **more):
            if "/work" in target or "/settings" in target:
                raise tools.No("there is nothing at this address", code="not_found")
            return ask(server, method, target, body, **more)

        self.work()
        with mock.patch.object(tools.Server, "_ask", older):
            for chat in ("s1", "s2"):
                for run in (None, PASS):
                    with self.subTest(chat=chat, run=run):
                        self.assertEqual(self.name(*NAMED, run=run, chat=chat, correct=[
                            {"piece": 14, "title": "Rules"}]), {
                                "today": "2026-03-10", "clock": CLOCK, "error": work.OLDER})

    NOTE = ("What stands in `done` went through before this. jobos_work shows what is there now, "
            "and whether the rest went through as well.")

    EVERYTHING = {"correct": [{"piece": 14, "title": "Rules"}, {"piece": 9, "into": 14},
                              {"piece": 9, "no_work": True}, {"piece": 14, "no_work": False}]}
    DONE = ["piece 14 renamed", "piece 9 joined to 14", "piece 9 marked as no work",
            "piece 14 marked as work", "10:09 and 16:12 taken out of every piece"]

    def broken(self, name: str, *entries, side_effect=None, **args) -> dict:
        """The answer where this function of the server breaks."""
        if side_effect is not None:
            with mock.patch.object(work_names, name, side_effect=side_effect):
                return self.name(*entries, **args)
        with mock.patch.object(work_names, name, side_effect=RuntimeError("broken")), \
                self.assertLogs("jobos.server", "ERROR"):
            return self.name(*entries, **args)

    def test_a_server_that_fails_is_a_failure_and_no_refusal(self):
        self.work()
        answer = self.broken("set_piece", **self.EVERYTHING)
        self.assertEqual((answer["failed"], answer["done"], answer["note"]), (True, [], self.NOTE))
        self.assertNotIn("refused", answer)

    def test_what_went_through_before_a_failure_is_said_beside_it(self):
        self.work()
        out = {"stretches": ["10:09", "16:12"], "out": True}
        named = {"stretches": ["09:02"], "piece": 14}
        answer = self.broken("join", out, named, **self.EVERYTHING)
        self.assertEqual((answer["failed"], answer["done"]), (True, self.DONE[:1]))
        answer = self.broken("put", out, named, **self.EVERYTHING)
        self.assertEqual((answer["failed"], answer["done"]), (True, self.DONE[:4]))
        answer = self.broken("name", named, out, **self.EVERYTHING)
        self.assertEqual((answer["failed"], answer["done"], answer["note"]),
                         (True, self.DONE, self.NOTE))
        self.assertEqual({row["id"]: row["title"] for row in self.held("work")}[14], "Rules")
        self.assertEqual(self.has("09:02", "10:09"), {"09:02": None, "10:09": (None, "chat")})

    def test_what_went_through_before_the_whole_call_is_refused_is_said_too(self):
        self.work()
        refused = work_names.Refused(409, "bad_work", "Not now.")
        answer = self.broken("name", side_effect=refused, correct=self.EVERYTHING["correct"][:1])
        self.assertEqual(answer, {
            "today": "2026-03-10", "clock": CLOCK, "code": "bad_work", "error": "Not now.",
            "done": self.DONE[:1], "note": self.NOTE})
        self.assertEqual(self.broken("name", side_effect=refused), {
            "today": "2026-03-10", "clock": CLOCK, "code": "bad_work", "error": "Not now."})

    def test_an_answer_that_breaks_off_is_such_a_failure_too(self):
        """The server was ended while it sent the answer, and has written the names by then."""
        self.work()
        asked, out = tools.Server.to_job, {"stretches": ["10:09"], "out": True}

        def ended(server, what: str, body: dict) -> bytes:
            answer = asked(server, what, body)
            if what == "work/names":
                raise http.client.IncompleteRead(answer[:9])
            return answer

        def half(server, what: str, body: dict) -> bytes:
            answer = asked(server, what, body)
            return answer[:9] if what == "work/names" else answer

        for breaks, error in ((ended, "IncompleteRead: "), (half, "JSONDecodeError: ")):
            with self.subTest(error=error), mock.patch.object(tools.Server, "to_job", breaks):
                answer = self.name({"stretches": ["09:02"], "piece": 14}, out)
                self.assertTrue(answer["error"].startswith(error), answer["error"])
                self.assertEqual((answer["failed"], answer["done"], answer["note"]),
                                 (True, ["10:09 taken out of every piece"], self.NOTE))
        self.assertEqual(self.has("09:02"), {"09:02": (14, "chat")})

    def test_names_that_went_through_are_said_where_the_answer_cannot_be_written(self):
        """It asks the server for the names of the computers, and the names are there by then."""
        self.work()
        with mock.patch.object(tools.Server, "clients", side_effect=tools.Failed("It is gone.")):
            answer = self.name({"stretches": ["09:02", "10:09"], "piece": 14},
                               {"stretches": ["10:25"], "title": "No."},
                               {"stretches": ["16:12"], "title": "Three mails"})
        self.assertEqual({key: answer[key] for key in ("error", "failed", "done", "note")}, {
            "error": "It is gone.", "failed": True, "note": self.NOTE,
            "done": ["09:02 and 10:09 put into piece 14", "16:12 put into piece 15"]})
        self.assertEqual(self.has("09:02", "16:12"), {"09:02": (14, "chat"), "16:12": (15, "chat")})


if __name__ == "__main__":
    unittest.main()
