"""Questions of an agent about the last minutes: `jobos_activity` with a few minutes, and
`jobos_screen` for the screen as it is now. They have the server see to it first that what was
recorded up to then is there (`jobos.server.present`), and say up to when it is. `jobos_search` does
so where it finds nothing.
"""

import io
import json
import os
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

from jobos import hermes_plugin
from jobos.hermes_plugin import schemas, section, tools, words
from jobos.server import present
from tests.test_hermes_plugin import local
from tests.test_hermes_plugin_answers import (CLIENTS, JOB, LAPTOP, NO_ZONE, NOTHING, STOPPED,
                                              TOWER, BothWays, Telling, load, refusal)
from tests.test_hermes_plugin_words import OWN, T, Noting
from tests.test_hermes_plugin_words_activity import ACTIVITY, OFF, TEXT, told
from tests.test_hermes_plugin_words_note import LAST, computer
from tests.test_hermes_plugin_words_search import ELSEWHERE as SAID_ELSEWHERE
from tests.test_hermes_plugin_words_search import NOT_READ, SEARCH, found, place

NOW, FRAME, SEGMENTS = (f"{JOB}/{what}" for what in ("now", "frame", "segments"))
NEXT = local(T // 300 * 300 + 300)
"""The end of the period in which the question comes. `T` is 195 seconds into it."""

LATE = (f"What was recorded after that is on its way, and is there soon after {NEXT} if not "
        "before.")
ELSEWHERE = ("That computer sends what it records every five minutes, the next time at about "
             f"{NEXT}, if it records then.")
AFTER = "What came after that is not in this answer."
MISSING = f"What is missing is on its way, and is there soon after {NEXT} if not before."


def says(*computers, now=T + 5, **more):
    """What the server answers: for each of the computers its pairing, up to when, and why. `more`
    is what it says of each beside that."""
    return 200, {"now": now, "computers": [
        {"client": client, "up_to": up_to, "why": why, **more}
        for client, up_to, why in computers]}


class Case(Noting, BothWays):
    """Beside a stand-in for the server that has the computer `laptop`, at the moment `T`. The film
    of its last period has arrived, and has a picture in each of the seconds `pictures`."""

    def setUp(self):
        super().setUp()
        self.now = T + 0.75
        self.films = [{"client": "c_1", "start": T - 195, "ended": T - 1}]
        self.pictures = range(T - 195, T)
        self.answers |= {CLIENTS: (200, {"clients": [LAPTOP]}), ACTIVITY: told(now=T + 5),
                         NOW: says(("c_1", T - 1, None))}
        self.sent, reply = [], self.listener.reply

        def noting(handler, method):
            if method == "POST":
                body = handler.rfile.read(int(handler.headers["Content-Length"]))
                self.sent.append((handler.path, json.loads(body)))
                handler.rfile = io.BytesIO(body)
            reply(handler, method)

        self.listener.reply = noting

    def answer(self, method, path):
        if path == SEGMENTS and path not in self.answers:
            since = int(self.queries[-1][1]["start"][0])
            return 200, {"segments": [one for one in self.films if one["start"] >= since]}
        if path == FRAME and path not in self.answers:
            at = float(self.queries[-1][1]["at"][0])
            return (200, b"a picture") if at in self.pictures else STOPPED
        return super().answer(method, path)

    def paths(self):
        """The addresses of the job that were asked, in their order and each once in a row."""
        asked = [path.removeprefix(JOB + "/") for path, _query in self.queries
                 if path.startswith(JOB) and not path.endswith("/clock")]
        return [one for one, before in zip(asked, [None, *asked]) if one != before]

    def activity(self, **args):
        self.queries.clear(), self.sent.clear()
        return self.by_the_plugin("jobos_activity", args)

    def screen(self, **args):
        self.queries.clear(), self.sent.clear()
        return self.by_the_plugin("jobos_screen", args)

    def frames(self):
        """For which moments a picture was asked for, in seconds from `T`."""
        return [int(query["at"][0]) - T for query in self.asked("frame")]


class WhatWasDone(Case):
    def test_a_few_minutes_are_sent_and_read_before_they_are_asked_for(self):
        for minutes in (1, 15, "15"):
            answer = self.activity(minutes=minutes)
            self.assertEqual(self.sent, [(NOW, {"wait": 30, "for": "words", "clients": None,
                                                "from": T - 60 * int(minutes)})])
            self.assertEqual(self.paths(), ["now", "activity"])
            self.assertEqual((answer["from"], answer["to"], answer["now"], answer["text"]),
                             (local(T - 60 * int(minutes)), local(T), local(T + 5), TEXT))

    def test_a_longer_time_and_a_time_between_two_moments_cause_nothing(self):
        for args in ({"minutes": 16}, {"minutes": 1440}, {}, {"from": local(T - 600)},
                     {"from": local(T - 600), "to": local(T - 60)}):
            with self.subTest(args=args):
                self.assertNotIn("error", self.activity(**args))
                self.assertEqual((self.sent, self.paths()), ([], ["activity"]))

    def test_nor_does_a_question_that_is_refused(self):
        for args in ({"minutes": 0}, {"minutes": 5, "computer": "desk"}):
            self.assertIn("error", self.activity(**args))
            self.assertEqual(self.sent, [])

    def test_it_is_about_the_computer_that_is_named(self):
        ended = LAPTOP | {"id": "c_0", "left_at": T - 9000}
        self.answers[CLIENTS] = 200, {"clients": [ended, LAPTOP, TOWER]}
        self.activity(minutes=5, computer="laptop")
        self.assertEqual(self.sent[0][1]["clients"], ["c_0", "c_1"])

    def test_the_note_says_up_to_which_time_of_day_the_screen_is_read(self):
        for up_to, why, note in (
                (T - 1, None, f"The screen is read up to {local(T - 1)}. {AFTER}"),
                (T - 195, "late", f"The screen is read up to {local(T - 195)}. {LATE}"),
                (None, "late", f"No word is read yet. {LATE}"),
                (T - 195, "elsewhere", f"The screen is read up to {local(T - 195)}. {ELSEWHERE}"),
                (T - 195, "locked", f"The screen is read up to {local(T - 195)}. Nothing is "
                                    "recorded there at the moment: its state is `locked`."),
                (None, "paused", "No word is read yet. Nothing is recorded there at the moment: "
                                 "its state is `paused`.")):
            with self.subTest(up_to=up_to, why=why):
                self.answers[NOW] = says(("c_1", up_to, why))
                self.assertEqual(self.activity(minutes=5)["note"], note)

    def test_where_newer_words_are_there_it_says_so_and_between_which_moments_some_are_missing(
            self):
        """An agent that is told of the earlier moment alone says that it cannot know yet what it
        has in front of it."""
        between = f", but some pictures between {local(T - 195)} and then are not read yet. "
        before = ", but some pictures before that are not read yet. "
        for up_to, why, but, note in (
                (T - 195, "late", between, MISSING), (None, "late", before, MISSING),
                (T - 195, None, between, AFTER), (T - 195, "elsewhere", between, ELSEWHERE),
                (None, "elsewhere", before, ELSEWHERE),
                (T - 195, "paused", between, "Nothing is recorded there at the moment: its state "
                                             "is `paused`.")):
            with self.subTest(up_to=up_to, why=why):
                self.answers[NOW] = says(("c_1", up_to, why), in_part_to=T - 4)
                by_the_plugin, by_mcp, _failed = self.ask("jobos_activity", {"minutes": 5})
                self.assertEqual(by_the_plugin["note"],
                                 f"The screen is read up to {local(T - 4)}{but}{note}")
                self.assertEqual(by_mcp["note"], by_the_plugin["note"])

    def test_what_was_read_from_behind_the_question_is_in_the_answer(self):
        """A film is not closed in the last seconds of its period, which end it anyway. It goes on
        behind the moment of the question then, and its newest picture is the first that is read.
        The note says up to when the screen is read, and an agent takes the answer for all of it."""
        for up_to, more, ends in ((T + 4, {}, T + 4), (T - 195, {"in_part_to": T + 4}, T + 4),
                                  (None, {"in_part_to": T + 4}, T + 4), (T - 1, {}, T),
                                  (T - 195, {"in_part_to": T - 4}, T), (None, {}, T)):
            with self.subTest(up_to=up_to, **more):
                self.answers[NOW] = says(("c_1", up_to, "late"), **more)
                answer = self.activity(minutes=5)
                [query] = self.asked("activity")
                self.assertEqual((float(query["start"][0]), float(query["end"][0])),
                                 (T - 300, ends))
                self.assertEqual((answer["from"], answer["to"]), (local(T - 300), local(ends)))

    def test_of_several_computers_the_one_that_is_read_the_furthest_ends_the_answer(self):
        self.answers |= {CLIENTS: (200, {"clients": [LAPTOP, TOWER]}), NOW: says(
            ("c_1", T + 4, None), ("c_2", T + 2, "elsewhere"))}
        self.assertEqual(self.activity(minutes=5)["to"], local(T + 4))

    def test_of_several_computers_it_names_each(self):
        self.answers |= {CLIENTS: (200, {"clients": [LAPTOP, TOWER]}), NOW: says(
            ("c_1", T - 1, None), ("c_2", T - 195, "elsewhere"))}
        self.assertEqual(self.activity(minutes=5)["note"],
                         f"The screen of 'laptop' is read up to {local(T - 1)}. {AFTER}\n"
                         f"The screen of 'tower' is read up to {local(T - 195)}. {ELSEWHERE}")

    def test_of_another_one_that_has_sent_nothing_lately_it_says_nothing(self):
        """Nobody knows whether it records. What is said then is what is said of any stretch."""
        for up_to, note in ((T + 5 - 901, LAST), (None, LAST), (T + 5 - 900, None)):
            with self.subTest(up_to=up_to):
                self.answers[NOW] = says(("c_1", up_to, "elsewhere"))
                found = self.activity(minutes=5)["note"]
                self.assertEqual(found, note or f"The screen is read up to {local(up_to)}. "
                                                + ELSEWHERE)
        for ends, told in ((T + 5 - 901, False), (T + 5 - 900, True)):
            with self.subTest(in_part_to=ends):
                self.answers[NOW] = says(("c_1", T - 1500, "elsewhere"), in_part_to=ends)
                self.assertIs(self.activity(minutes=5)["note"].startswith(
                    f"The screen is read up to {local(ends)}, but "), told)

    def test_of_what_is_on_its_way_nobody_says_that_it_was_not_recorded(self):
        """The first recording of a server comes later than the half minute."""
        self.answers[ACTIVITY] = told(now=T + 5, computers=[
            computer(recorded=[], read=[], read_from=None, read_to=None)])
        for computers, said in (([("c_1", None, "late")], False),
                                ([("c_2", None, "elsewhere"), ("c_1", None, "late")], False),
                                ([("c_1", None, "paused")], True)):
            with self.subTest(computers=computers):
                self.answers[NOW] = says(*computers)
                note = self.activity(minutes=5)["note"]
                self.assertTrue(note.startswith("No word is read yet. "))
                self.assertEqual("No screen is recorded in what was asked for." in note, said)

    def test_what_else_the_note_says_stands_after_it(self):
        self.answers[ACTIVITY] = told(now=T + 5, computers=[computer(failed=[[T - 90, T - 60]])])
        self.assertEqual(self.activity(minutes=5)["note"], (
            f"The screen is read up to {local(T - 1)}. {AFTER}\n"
            f"The words of these times could not be read: {local(T - 90)} to {local(T - 60)}."))

    def test_where_nothing_reads_the_words_the_answer_says_why_as_ever(self):
        self.answers |= {NOW: says(("c_1", None, "unread")), ACTIVITY: told(
            now=T + 5, sentence=OFF, computers=[computer(read=[], unread=[[T - 90, T - 60]])])}
        self.assertIn(OFF, self.activity(minutes=5)["error"])
        self.answers[ACTIVITY] = told(now=T + 5, sentence=OFF)
        self.assertTrue(self.activity(minutes=5)["note"].endswith(OFF))

    def test_a_server_from_before_and_one_that_fails_at_it_answer_as_before(self):
        for answer in (refusal(404, "not_found", "there is nothing at this address"),
                       refusal(500, "internal", "it failed"), refusal(400, "bad_request", "no"),
                       (None, b"")):
            with self.subTest(answer=answer):
                self.answers[NOW] = answer
                found = self.activity(minutes=5)
                self.assertEqual((found["text"], found["note"]), (TEXT, LAST))


class TheScreen(Case):
    def test_without_a_moment_it_is_the_newest_picture_there_is(self):
        """The one of the film that ended last, whenever it began."""
        self.films = [{"client": "c_1", "start": T - 900, "ended": T - 600},
                      {"client": "c_1", "start": T - 400, "ended": T - 1},
                      {"client": "c_1", "start": T - 390, "ended": T - 200}]
        answer = self.screen()
        self.assertEqual(self.sent, [(NOW, {"wait": 30, "for": "picture", "clients": None})])
        self.assertEqual(self.paths(), ["now", "segments", "frame"])
        self.assertEqual((answer["at"], self.frames()), (local(T - 3), [-3]))
        self.assertEqual(set(answer), {"path", "at", "clock", "note"})

    def test_a_film_whose_end_was_long_in_coming_has_its_last_picture_before_that(self):
        """A computer that is busy closes the file of an encoder late."""
        for last, asked in ((T - 4, [-3, -11]), (T - 100, [-3, -11, -195])):
            with self.subTest(last=last):
                self.pictures = range(T - 195, last)
                self.assertEqual(self.screen()["at"], local(T + asked[-1]))
                self.assertEqual(self.frames(), asked)

    def test_a_film_of_seconds_is_asked_for_from_its_beginning(self):
        self.films, self.pictures = [{"client": "c_1", "start": T - 6, "ended": T - 1}], [T - 6]
        self.assertEqual(self.screen()["at"], local(T - 6))
        self.assertEqual(self.frames(), [-3, -6])

    def test_one_whose_end_nobody_said_is_shown_from_its_beginning(self):
        """A computer with a JobOS from before does not send the end."""
        self.films = [{"client": "c_1", "start": T - 195, "ended": None}]
        self.assertEqual((self.screen()["at"], self.frames()), (local(T - 195), [-195]))

    def test_it_says_up_to_when_there_are_pictures_and_why_no_more_are(self):
        for up_to, why, missing in (
                (T - 195, "late", f"There are pictures up to {local(T - 195)}. {LATE}"),
                (None, "late", f"No picture is there yet. {LATE}"),
                (T - 195, "elsewhere", f"There are pictures up to {local(T - 195)}. {ELSEWHERE}"),
                (T - 195, "stopped", f"There are pictures up to {local(T - 195)}. Nothing is "
                                     "recorded there at the moment: its state is `stopped`."),
                (T - 901, "elsewhere", None), (T - 1, None, None)):
            with self.subTest(up_to=up_to, why=why):
                self.answers[NOW] = says(("c_1", up_to, why))
                answer = self.screen()
                self.assertIn("path", answer)
                self.assertEqual(answer.get("missing"), missing)

    def test_the_second_question_in_a_minute_is_not_told_that_its_picture_is_of_now(self):
        """It has the film of the first one, which ended with that."""
        for before in (5, 6, 58):       # and the server's clock is five seconds on by then
            with self.subTest(before=before):
                self.films = [{"client": "c_1", "start": T - 195, "ended": T - before}]
                self.answers[NOW] = says(("c_1", T - before, None))
                answer = self.screen()
                self.assertEqual(answer["at"], local(T - before - 2))
                self.assertEqual(answer.get("missing"), None if before == 5 else (
                    f"There are pictures up to {local(T - before)}. What came after that is not in "
                    "this answer."))

    def test_an_agent_without_the_plugin_reads_it_beside_the_picture(self):
        self.answers[NOW] = says(("c_1", T - 195, "late"))
        _, by_mcp, marked = self.ask("jobos_screen", {})
        self.assertEqual((by_mcp["missing"], marked),
                         (f"There are pictures up to {local(T - 195)}. {LATE}", False))

    def test_of_a_first_recording_on_its_way_nobody_says_that_nothing_was_recorded(self):
        self.films = []
        for computers in ([("c_1", None, "late")],
                          [("c_2", None, "elsewhere"), ("c_1", None, "late")]):
            with self.subTest(computers=computers):
                self.answers[NOW] = says(*computers)
                self.assertEqual(self.screen(), {"clock": self.activity()["clock"],
                                                 "missing": f"No picture is there yet. {LATE}"})

    def test_two_calls_for_one_picture_at_once_each_write_a_file_of_their_own(self):
        """An agent can ask twice in one turn, and Hermes runs the two in threads of one process."""
        both, one_by_one = threading.Barrier(2, timeout=20), threading.Lock()
        real = os.replace

        def replace(*given):
            both.wait()
            with one_by_one:
                real(*given)

        with mock.patch.object(os, "replace", replace), ThreadPoolExecutor(2) as pool:
            one, other = pool.map(lambda picture: tools._keep(picture, "acme", T, "c_1"),
                                  (b"a picture", b"a picture"))
        self.assertEqual((one, one.read_bytes()), (other, b"a picture"))
        self.assertEqual(list(one.parent.iterdir()), [one])

    def test_where_nothing_was_recorded_for_days_it_says_what_it_said(self):
        self.films, self.answers[NOW] = [], says(("c_1", None, "stopped"))
        answer = self.screen()
        self.assertEqual(answer["recorded"], False)
        self.assertTrue(answer["note"].startswith("Nothing was recorded in the last 2 days."))
        self.assertIn("`stopped`", answer["missing"])

    def test_of_several_computers_it_says_whose_picture_it_is(self):
        """The server's own is up to date, and the other one has sent what it has every period."""
        self.answers |= {CLIENTS: (200, {"clients": [LAPTOP, TOWER]}), NOW: says(
            ("c_1", T - 1, None), ("c_2", T - 200, "elsewhere"))}
        answer = self.screen()
        self.assertEqual((answer["computer"], answer["missing"]), (
            "laptop", f"There are pictures of 'tower' up to {local(T - 200)}. {ELSEWHERE}"))
        self.answers[NOW] = says(("c_2", T - 200, "elsewhere"))
        self.films.append({"client": "c_2", "start": T - 500, "ended": T - 200})
        self.pictures = range(T - 500, T)
        answer = self.screen(computer="tower")
        self.assertEqual((self.sent[0][1]["clients"], answer["computer"], self.frames()),
                         (["c_2"], "tower", [-202]))

    def test_a_person_who_gives_no_pictures_gives_none_of_now(self):
        off = refusal(409, "pictures_off", "the person gives no picture")
        self.answers |= {NOW: off, FRAME: off}
        self.assertEqual(self.screen()["error"], tools.NO_PICTURES)

    def test_a_server_from_before_gives_the_newest_that_it_has(self):
        self.answers[NOW] = refusal(404, "not_found", "there is nothing at this address")
        answer = self.screen()
        self.assertEqual((answer["at"], "missing" in answer), (local(T - 3), False))


class AMomentOfTheLastMinutes(Case):
    """`jobos_screen` with `at`."""

    def setUp(self):
        super().setUp()
        self.films = [{"client": "c_1", "start": T - 495, "ended": T - 195}]
        self.pictures = range(T - 495, T - 195)

    def test_one_that_is_later_than_what_has_arrived_is_sent_first(self):
        self.pictures = range(T - 495, T)
        answer = self.screen(at=local(T - 60))
        self.assertEqual(self.sent, [(NOW, {"wait": 30, "for": "picture", "clients": None})])
        self.assertEqual((answer["at"], self.frames()), (local(T - 60), [-60]))

    def test_every_other_one_causes_nothing(self):
        for ago, asks in ((200, True), (196, True), (3600, False), (901, False), (-1, False),
                          (-3600, False)):
            with self.subTest(ago=ago):
                self.screen(at=local(T - ago))
                self.assertEqual((self.sent, bool(self.asked("segments"))), ([], asks))

    def test_the_last_ones_that_do(self):
        for ago in (0, 195, 194):
            self.screen(at=local(T - ago))
            self.assertEqual(len(self.sent), 1, ago)
        self.films = []
        self.screen(at=local(T - 899))
        self.assertEqual(len(self.sent), 1)

    def test_a_film_whose_end_nobody_said_reaches_to_the_end_of_its_period(self):
        self.films = [{"client": "c_1", "start": T - 495, "ended": None}]
        for ago, count in ((196, 0), (195, 1)):
            self.screen(at=local(T - ago))
            self.assertEqual(len(self.sent), count, ago)

    def test_what_another_computer_has_sent_does_not_answer_for_the_one_that_is_named(self):
        self.answers[CLIENTS] = 200, {"clients": [LAPTOP, TOWER]}
        self.films.append({"client": "c_2", "start": T - 195, "ended": T - 1})
        self.screen(at=local(T - 60), computer="laptop")
        self.assertEqual([body["clients"] for _path, body in self.sent], [["c_1"]])
        self.screen(at=local(T - 60), computer="tower")
        self.assertEqual(self.sent, [])

    def test_nobody_says_that_nothing_was_recorded_then_while_it_can_still_come(self):
        for why, after in (("late", LATE), ("elsewhere", ELSEWHERE)):
            self.answers[NOW] = says(("c_1", T - 195, why))
            self.assertEqual(self.screen(at=local(T - 60)), {
                "at": local(T - 60), "clock": NO_ZONE,
                "missing": f"There are pictures up to {local(T - 195)}. {after}"})

    def test_what_ended_before_it_does_not_say_that_it_was_not_recorded(self):
        """The second question in a minute has the film of the first, and the recorder goes on."""
        self.answers[FRAME] = NOTHING
        for up_to in (T - 60, T - 61, T - 3):
            with self.subTest(up_to=up_to):
                self.answers[NOW] = says(("c_1", up_to, None), ("c_2", T - 400, "paused"))
                answer = self.screen(at=local(max(up_to, T - 60)))
                self.assertNotIn("recorded", answer)
                self.assertIn(f"There are pictures up to {local(up_to)}. {AFTER}",
                              answer["missing"].splitlines()[0])

    def test_where_no_more_comes_it_was_not_recorded(self):
        there, paused = ("c_1", T - 59, None), ("c_2", T - 195, "paused")
        for computers, missing in (([there], None), ([paused], "`paused`"),
                                   ([there, paused], "`paused`")):
            self.answers[NOW] = says(*computers)
            answer = self.screen(at=local(T - 60))
            self.assertEqual((answer["recorded"], answer["note"]),
                             (False, STOPPED[1]["message"]))
            self.assertEqual("missing" in answer, missing is not None)
            self.assertIn(missing or "", answer.get("missing", ""))

    def test_another_computer_of_which_nobody_knows_whether_it_records(self):
        self.answers |= {NOW: says(("c_1", None, "elsewhere")), FRAME: NOTHING}
        self.assertEqual(self.screen(at=local(T - 60)), {
            "recorded": False, "at": local(T - 60), "clock": NO_ZONE,
            "note": NOTHING[1]["message"]})


class ASearch(Case):
    """`jobos_search` for what a person wrote a moment ago. It stands in the recording that goes on,
    which the server has read `after` the tool had it sent, and not `before`."""

    COMING = computer(coming=[[T - 1, T + 5]])

    def setUp(self):
        super().setUp()
        self.before, self.after = found(computers=(self.COMING,)), found(place())
        self.then = None        # what is said to the second wait of a search, if it is another

    def answer(self, method, path):
        if path == SEARCH:
            return self.after if self.sent else self.before
        if path == NOW and self.then and len(self.sent) > 1:
            return self.then
        return super().answer(method, path)

    def search(self, **args):
        for noted in (self.queries, self.sent, self.listener.asked):
            noted.clear()
        return self.by_the_plugin("jobos_search", {"words": "qf"} | args)

    def test_where_nothing_is_found_what_is_being_recorded_is_read_and_searched_too(self):
        for args, more in (({}, {}), ({"from": local(T - 600)}, {"from": T - 600}),
                           ({"to": local(T + 60)}, {}), ({"computer": "laptop"}, {})):
            with self.subTest(args=args):
                answer = self.search(**args)
                self.assertEqual(self.sent, [(NOW, {
                    "wait": 9, "for": "words", "clients": ["c_1"] if "computer" in args else None,
                    **more})])
                self.assertEqual(self.paths(), ["search", "now", "search"])
                first, second = self.asked("search")
                self.assertEqual(first, second)
                self.assertEqual(len(answer["places"]), 1)
                self.assertEqual(answer["note"], f"The screen is read up to {local(T - 1)}. {AFTER}"
                                                 f"\n{words.THE_REST}")

    def test_a_word_that_is_nowhere_is_missed_as_soon_as_all_is_read(self):
        self.after = self.before
        answer = self.search()
        self.assertEqual((len(self.sent), self.paths()), (1, ["search", "now", "search"]))
        self.assertEqual(answer["places"], [])
        self.assertTrue(answer["note"].startswith(
            f"{SAID_ELSEWHERE}\nThe screen is read up to {local(T - 1)}. {AFTER}"))

    def test_the_person_is_told_of_one_search(self):
        self.search()
        self.assertEqual([headers.get("x-jobos-handed-on") for _, path, headers
                          in self.listener.asked if path.startswith(SEARCH)], [None, "no"])

    def test_what_is_found_at_once_is_told_at_once(self):
        self.before = found(place(), computers=(self.COMING,))
        self.assertEqual(len(self.search()["places"]), 1)
        self.assertEqual((self.sent, self.paths()), ([], ["search"]))

    def test_nor_does_one_wait_that_is_about_an_earlier_time_or_goes_on_with_the_older_places(self):
        for args in ({"to": local(T)}, {"from": local(T - 600), "to": local(T - 60)},
                     {"next": "c_1:7"}):
            with self.subTest(args=args):
                self.assertEqual(self.search(**args)["places"], [])
                self.assertEqual((self.sent, self.paths()), ([], ["search"]))

    def test_nor_one_where_nothing_is_to_come(self):
        """No computer records at the moment, the settings leave its screen out, or the server is
        one from before and does not say it."""
        for computers in ((computer(),), (self.COMING | {"skipped": True},), ()):
            with self.subTest(computers=computers):
                self.before = found(computers=computers)
                self.search()
                self.assertEqual((self.sent, self.paths()), ([], ["search"]))

    def test_nor_one_of_a_run_that_nobody_watches(self):
        """Nobody waits for its answer, and each request ends a file of the recorder."""
        context = Telling(self.settings)
        load(context)
        search = context.tools["jobos_search"][2]
        for run, requests in (({"job_id": "0123456789ab"}, 0), (None, 1)):
            context.run = run
            self.sent.clear()
            self.assertNotIn("error", json.loads(search({"words": "qf"})))
            self.assertEqual(len(self.sent), requests, run)

    def test_what_was_not_there_in_time_is_named(self):
        """It waits twice, for fifteen seconds in all."""
        self.answers[NOW] = says(("c_1", T - 195, "late"))
        self.after = found(computers=(computer(coming=[[T - 195, T + 5]]),))
        answer = self.search()
        self.assertEqual([body["wait"] for _, body in self.sent], [9, 6])
        self.assertEqual(self.paths(), ["search", "now", "search", "now", "search"])
        self.assertEqual(answer["places"], [])
        self.assertTrue(answer["note"].startswith(
            f"{SAID_ELSEWHERE}\nThe screen is read up to {local(T - 195)}. {LATE}\n"))
        self.assertNotIn(LAST, answer["note"])

    def test_what_the_newest_picture_shows_is_told_before_the_others_are_read(self):
        """A film's newest picture is read first, and what a person wrote a moment ago is on it."""
        self.answers[NOW] = says(("c_1", T - 195, "late"), in_part_to=T - 1)
        answer = self.search()
        self.assertEqual(self.paths(), ["search", "now", "search"])
        self.assertEqual(len(answer["places"]), 1)
        self.assertTrue(answer["note"].startswith(
            f"The screen is read up to {local(T - 1)}, but some pictures between {local(T - 195)} "
            f"and then are not read yet. {MISSING}"))

    def test_where_it_shows_nothing_of_it_the_others_are_waited_for(self):
        self.answers[NOW] = says(("c_1", T - 195, "late"), in_part_to=T - 1)
        self.after, self.then = self.before, says(("c_1", T - 1, None))
        answer = self.search()
        self.assertEqual([body["wait"] for _, body in self.sent], [9, 6])
        self.assertEqual(self.paths(), ["search", "now", "search", "now", "search"])
        self.assertTrue(answer["note"].startswith(
            f"{SAID_ELSEWHERE}\nThe screen is read up to {local(T - 1)}. {AFTER}"))

    def test_where_the_recorder_was_not_asked_it_does_not_search_again(self):
        """On another computer than the server's, in a pause, or where nothing reads the words."""
        for why, told in (("elsewhere", ELSEWHERE), ("unread", LAST),
                          ("paused", "Nothing is recorded there at the moment: its state is "
                                     "`paused`.")):
            with self.subTest(why=why):
                self.answers[NOW] = says(("c_1", T - 195, why))
                answer = self.search()
                self.assertEqual(self.paths(), ["search", "now"])
                self.assertEqual(answer["places"], [])
                self.assertIn(told, answer["note"])

    def test_where_nothing_reads_the_words_it_says_why_as_ever(self):
        self.before = found(computers=(computer(
            coming=[[T - 1, T + 5]], read=[], unread=[[T - 90, T - 60]], read_from=None,
            read_to=None),), sentence=OFF)
        self.answers[NOW] = says(("c_1", None, "unread"))
        self.assertEqual(self.search(), {"error": NOT_READ})

    def test_a_server_that_does_not_know_the_request_and_one_that_fails_at_it_answer_as_before(
            self):
        self.before = found(computers=(self.COMING | {"recorded": []},))
        for answer in (refusal(404, "not_found", "there is nothing at this address"),
                       refusal(500, "internal", "it failed"), (None, b"")):
            with self.subTest(answer=answer):
                self.answers[NOW] = answer
                told = self.search()
                self.assertEqual(self.paths(), ["search", "now"])
                self.assertEqual(told["places"], [])
                self.assertTrue(told["note"].startswith(SAID_ELSEWHERE))
                self.assertTrue(told["note"].endswith(LAST))

    def test_a_sign_in_on_the_screen_is_waited_for_once(self):
        self.before = refusal(409, tools.OPENS, "The page of JobOS opens.")
        answer = self.search()
        self.assertEqual((self.sent, self.paths()), ([], ["search"]))
        self.assertEqual(answer["code"], tools.OPENS)


class WhatIsTold(unittest.TestCase):
    def test_the_words_between_the_server_and_the_tools_are_the_same(self):
        self.assertEqual((tools.FOR_A_PICTURE, tools.FOR_THE_WORDS, tools.WAIT, tools.LATELY),
                         (present.PICTURE, present.WORDS, present.LONGEST, present.BACK))
        for word in (present.ELSEWHERE, present.LATE):
            said = {"now": T, "computers": [{"client": "c", "up_to": T - 9, "why": word}]}
            [remark] = tools.behind(said, tools.FOR_THE_WORDS, {}, OWN)
            self.assertNotIn("state", remark, word)

    def test_no_wait_is_longer_than_a_request_may_take(self):
        self.assertLess(tools.WAIT, tools.TIMEOUT - 10)
        self.assertLess(sum(words.UP_TO_NOW), tools.WAIT)

    def test_the_model_is_told_how_to_ask_and_that_a_later_question_needs_a_new_look(self):
        activity, screen = schemas.ACTIVITY["description"], schemas.SCREEN["description"]
        self.assertIn("For what was done just now give `minutes` of 15 or less", activity)
        self.assertIn("Without `at` it is the screen as it was last recorded", screen)
        self.assertIn("`missing` says up to which time there are pictures", screen)
        for text in (activity, screen):
            self.assertIn("can take half a minute", text)
            self.assertIn("A later question needs a new look.", text)
            for word in ("wait", "again in", "loop", "repeat"):
                self.assertNotIn(word, text)
        self.assertIn("Default: the newest picture.",
                      schemas.SCREEN["parameters"]["properties"]["at"]["description"])
        self.assertIn("`minutes` of 15 or less", section.NOW)

    def test_what_was_agreed_is_asked_anew_as_well(self):
        """A model named the day that the chat had read, and a later meeting had moved it."""
        self.assertIn("Ask the tools anew for each question about the job, also where this chat "
                      "seems to hold the answer: what they gave before ends with the time that "
                      "they named, and a later meeting can have changed it.", section.NOW)

    def test_the_section_says_it_to_every_agent(self):
        for more in ({}, {"mcp": True}):
            settings = hermes_plugin.SETTINGS | {"job": "acme"} | more
            self.assertIn(section.NOW, section.text(settings))


if __name__ == "__main__":
    unittest.main()
