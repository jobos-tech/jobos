"""A meeting whose record is due is handed out to one who asks, and to nobody else while that one
can be at work on it (`jobos.server.records.Records`): the request, the tries, and what ends
them."""

import http.client
import secrets
import threading
import unittest
from unittest import mock

from jobos import files, ring
from jobos.server import records, transcribe
from jobos.server.store import Store
from tests.care_records_case import P, SIZES, T0, WAIT, Doing
from tests.test_fast_records_due import TEN, said
from tests.test_fast_records_note import NOTES
from tests.test_fast_records_words import MEETINGS, TOKEN, Worded
from tests.test_fast_words_transcript import BEGAN, turn

NEXT = "/v1/owner/jobs/acme/records/next"
NOTHING = {"meeting": None}

FIRST, LAST = BEGAN + 10.0, BEGAN + P + 100.0
"""When the first word of the meeting begins and when the last one ends."""


class Handed(Worded):
    """Both sides speak in the first two of the six files, and nobody does after that."""

    def setUp(self):
        super().setUp()
        self.listening()
        self.say(0, turn(10, 200, "Good morning. " * 20), turn(210, 220, TEN, "me"))
        self.say(1, turn(5, 100, "So this is the plan."))
        self.quiet(2, 3, 4, 5)

    def meeting(self):
        """The first meeting of the laptop, which these tests are about."""
        return next(one for one in self.store.meetings("acme", open=True)
                    if one["client"] == self.client.id)

    def next(self, **body):
        """Ask for the next meeting whose record is due. The answer."""
        status, answer = self.ask("POST", NEXT, TOKEN, body)
        self.assertEqual(status, 200, answer)
        return answer

    def given(self, **body):
        """The identifier of the meeting that is handed out, None where none is."""
        meeting = self.next(**body)["meeting"]
        return meeting and meeting["id"]

    def record(self, wording=None, status=201, **more):
        """Have the record of the meeting be written from these words, or without a wording."""
        body = {"kind": "meeting", "title": "The plan", "text": "They agreed on it.",
                "input": self.meeting()["sound"], "meeting": self.meeting()["id"], **more}
        found, answer = self.ask("POST", NOTES, TOKEN,
                                 {**body, "wording": wording} if wording else body)
        self.assertEqual(found, status, answer)

    def rows(self, *keys):
        """What the records hold of the handouts, the oldest first."""
        found = [dict(row) for row in self.store._all("SELECT * FROM handouts ORDER BY id")]
        return [tuple(row[key] for key in keys) for row in found] if keys else found

    def one_more(self, period, client=None, text=TEN):
        """One more meeting, whose first period with sound is this one. Its identifier."""
        client = client or self.client
        names = self.day(client, T0 + (period - 1) * P, "qLLq")
        self.watch.once()
        for name, turns in zip(names, ([], [turn(1, 50, text, "me"), turn(60, 90, "Yes.")], [],
                                       [])):
            self.assertTrue(self.keep(self.store.segment(client.id, name), turns, seconds=300.0))
        [meeting] = [one for one in self.store.meetings(client.job, open=True)
                     if one["client"] == client.id and one["start"] == T0 + (period - 1) * P]
        return meeting["id"]


class TheQuestion(Handed):
    def test_a_due_meeting_is_handed_out_as_the_list_has_it_with_the_time_of_its_words(self):
        for open in (1, 0):
            self.goes_on(open)
            with self.subTest(open=open):
                answer = self.next()
                [listed] = self.ask("GET", MEETINGS + "?open=1", TOKEN)[1]["meetings"]
                self.assertEqual(answer, {
                    "meeting": {**listed, "first": FIRST, "last": LAST}, "again": None,
                    "last_try": False, "call_ended": False})
                self.assertEqual((listed["so_far"], listed["wording"]),
                                 (bool(open), self.wording()))
                self.assertEqual(self.next(), NOTHING)
                self.assertEqual(self.next(not_made=listed["id"]), NOTHING)

    def test_a_handout_is_there_after_a_restart(self):
        identifier = self.given()
        again = Store(self.store.path, clock=self.clock)
        self.addCleanup(again.close)
        self.assertEqual(again.records.next("acme"), NOTHING)
        self.now += records.TRY_SECONDS
        self.assertEqual(again.records.next("acme")["meeting"]["id"], identifier)
        self.assertEqual(self.next(), NOTHING)
        self.assertEqual(self.rows("meeting", "tries"), [(identifier, 2)])

    def test_two_askers_at_once_get_one_meeting_between_them(self):
        """Some of them ask one server, and the others another process with the same records."""
        other = Store(self.store.path, clock=self.clock)
        self.addCleanup(other.close)
        for _ in range(5):
            together = threading.Barrier(8, timeout=WAIT)

            def ask(store):
                together.wait()
                return store.records.next("acme")

            asking = [Doing(ask, store) for store in (self.store, other) * 4]
            self.assertTrue(all(one.ended() for one in asking))
            self.assertEqual([one.error for one in asking], [None] * 8)
            given = [one.answer["meeting"] for one in asking if one.answer != NOTHING]
            self.assertEqual([one["id"] for one in given], [self.meeting()["id"]])
            self.next(not_made=self.meeting()["id"])
        self.assertEqual(self.rows("tries"), [(0,)])

    def test_a_question_that_hands_out_nothing_leaves_the_log_alone(self):
        """And it writes nothing into the records: an agent asks many times a minute."""
        def proven():
            path = f"/v1/owner/proof?nonce={secrets.token_hex(16)}"
            self.assertEqual(self.ask("GET", path, None)[0], 200)

        def kept():
            self.store.settle()
            return self.store.path.read_bytes()

        def nothing():
            before = kept()
            with self.assertNoLogs("jobos.server", level="DEBUG"):
                proven()
                self.assertEqual(self.next(), NOTHING)
            log = self.store.path.with_name(self.store.path.name + "-wal")
            self.assertEqual(log.stat().st_size, 0)
            self.assertEqual(kept(), before)

        with self.assertLogs("jobos.server", level="INFO") as written:
            proven()
            identifier = self.given()
        self.assertEqual(len(written.output), 1, written.output)
        self.assertIn(f"POST {NEXT}", written.output[0])
        nothing()
        for _ in range(records.TRIES - 1):
            self.now += records.TRY_SECONDS
            self.assertEqual(self.given(), identifier)
        nothing()
        self.now += records.TRY_SECONDS
        nothing()
        with self.assertLogs("jobos.server", level="INFO") as written:
            self.assertEqual(self.ask("POST", NEXT, "wrong", {})[0], 401)
            self.assertEqual(self.ask("POST", NEXT, TOKEN, {"wrong": 1})[0], 400)
            self.assertEqual(self.ask("GET", "/v1/owner/proof", None)[0], 400)
            self.next(not_made=identifier)
        self.assertEqual(len(written.output), 4)

    def test_a_question_that_leaves_no_line_hides_none_of_the_next_request(self):
        """Also of one that the listener does not serve, over the connection that is still
        open."""
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=WAIT)
        self.addCleanup(connection.close)
        with self.assertLogs("jobos.server", level="INFO") as written:
            for method, path, status in (
                    ("GET", f"/v1/owner/proof?nonce={secrets.token_hex(16)}", 200),
                    ("GET", "/v1/health", 200),
                    ("GET", f"/v1/owner/proof?nonce={secrets.token_hex(16)}", 200),
                    ("DELETE", "/v1/health", 501)):
                connection.request(method, path)
                answer = connection.getresponse()
                answer.read()
                self.assertEqual(answer.status, status)
        self.assertEqual([line.split('"')[1] for line in written.output if '"' in line],
                         ["GET /v1/health HTTP/1.1", "DELETE /v1/health HTTP/1.1"])

    def test_who_may_ask_and_what(self):
        key = self.service.page.exchange(self.service.page.ticket())
        for token, status, word in ((None, 401, "unauthorized"), (key, 403, "page_reads"),
                                    (self.tokens["laptop"], 401, "unauthorized")):
            found, answer = self.ask("POST", NEXT, token, {})
            self.assertEqual((found, answer["error"]), (status, word))
        for body in ({"wrong": 1}, {"not_made": 1}, {"not_made": None}, {"not_made": "x", "y": 1}):
            with self.subTest(body=body):
                self.assertEqual(self.ask("POST", NEXT, TOKEN, body), (400, {
                    "error": "bad_request", "message": "this request has an empty object, or "
                    "not_made with the identifier of a meeting to give back"}))
        self.assertEqual(self.ask("POST", NEXT.replace("acme", "none"), TOKEN, {})[1]["error"],
                         "no_job")
        self.assertEqual(self.ask("GET", NEXT, TOKEN)[0], 404)
        self.assertEqual(self.rows(), [])

    def test_two_jobs_hand_out_their_own(self):
        self.store.add_job("globex")
        theirs = self.one_more(3, self.paired("desktop", job="globex"))
        ours = self.given()
        self.assertEqual(self.store.records.next("globex")["meeting"]["id"], theirs)
        self.assertEqual(self.rows("job", "meeting"), [("acme", ours), ("globex", theirs)])
        self.store.records.give_back("globex", ours)
        self.assertEqual(len(self.rows()), 2)


class WhatIsDue(Handed):
    """The rule itself is held by `tests/test_fast_records_due.py`. Here it is given what the
    records have."""

    def test_nothing_is_handed_out_while_somebody_speaks(self):
        self.goes_on()
        self.say(4, turn(1, 270.01, "So we go on."))
        self.say(5, seconds=270.0)
        self.assertIsNone(self.given())
        self.say(4, turn(1, 270, "So we go on."))
        self.assertEqual(self.given(), self.meeting()["id"])

    def test_nothing_is_handed_out_of_which_a_file_waits(self):
        late = self.deliver(self.client, BEGAN + 5 * P + 100, None, ring.AUDIO)
        self.assertIsNone(self.given())
        self.keep(self.store.segment(self.client.id, late), [])
        self.assertIsNotNone(self.given())

    def test_nothing_is_handed_out_whose_record_was_written_already(self):
        self.record(self.wording())
        self.assertIsNone(self.given())
        self.say(1, turn(5, 100, "So this is the plan."), turn(110, 120, "Not quite."))
        self.assertIsNotNone(self.given(), "the record is older, and nobody was told")

    def test_a_meeting_of_the_day_before_yesterday_is_left_to_the_daily_pass(self):
        self.now = BEGAN + 6 * P + records.RECENT + 1
        self.assertIsNone(self.given())
        self.now -= 1
        self.assertIsNotNone(self.given())

    def test_a_transcript_that_was_made_as_a_whole_is_left_to_the_daily_pass(self):
        identifier = self.one_more(20)
        meeting = self.store.meeting("acme", identifier)
        self.assertIsNotNone(self.given())
        self.record(self.wording(), meeting=self.meeting()["id"])
        with self.store.transaction() as db:
            db.execute("DELETE FROM heard WHERE start >= ?", (meeting["start"],))
        files.write_json(transcribe.kept(self.data, "acme", identifier)[0], {
            "input": meeting["sound"], "turns": [turn(meeting["start"], meeting["end"], TEN,
                                                      "me")]})
        self.assertEqual(self.store.meeting("acme", identifier)["state"], "ready")
        self.assertIsNone(self.given())


class TheTries(Handed):
    def test_a_meeting_without_a_record_after_15_minutes_is_handed_out_again_three_times(self):
        self.assertEqual((records.TRY_SECONDS, records.TRIES), (900, 3))
        identifier = self.meeting()["id"]
        for number in range(3):
            began = self.now
            self.assertEqual(self.given(), identifier)
            self.assertEqual(self.rows("tries", "began"), [(number + 1, began)])
            self.now += 899
            self.assertIsNone(self.given())
            self.now += 1
        for _ in range(3):
            self.assertIsNone(self.given())
            self.now += 900
        self.assertEqual(self.rows("tries", "how", "ended"), [(3, "given_up", began + 900)])

    def test_who_is_given_a_meeting_for_the_last_time_is_told_so(self):
        """Nobody is given it after that, so a run that cannot write the record then is the one that
        can still say so to the person."""
        for number in range(3):
            for back in (True, False):
                self.assertIs(self.next()["last_try"], number == 2)
                if back:
                    self.next(not_made=self.meeting()["id"])
            self.now += records.TRY_SECONDS
        self.assertEqual(self.next(), NOTHING)

    def test_the_clock_of_the_server_can_be_set_back(self):
        self.given()
        self.now -= 600
        self.assertIsNone(self.given())
        self.now -= 300
        self.assertIsNotNone(self.given())

    def test_a_meeting_that_was_given_up_counts_as_told(self):
        """So a meeting whose record fails does not cost without end."""
        for _ in range(3):
            self.given()
            self.now += 900
        self.say(3, said(99))
        self.assertIsNone(self.given())
        self.say(3, said(100))
        answer = self.next()
        self.assertEqual((answer["meeting"]["id"], answer["again"]), (self.meeting()["id"], None),
                         "there was no record that the person knows of")
        self.assertEqual(self.rows("tries", "how"), [(3, "given_up"), (1, None)])

    def test_the_next_try_has_the_words_that_are_there_then(self):
        self.goes_on()
        first = self.next()["meeting"]
        self.now += 900
        self.say(3, turn(1, 299, "So we go on."))
        self.say(4, turn(1, 2, "Goodbye."))
        second = self.next()["meeting"]
        self.assertEqual((second["id"], second["last"]), (first["id"], BEGAN + 4 * P + 2.0))
        self.assertEqual(self.rows("wording", "first", "last", "tries"),
                         [(self.wording(), FIRST, BEGAN + 4 * P + 2.0, 2)])

    def test_a_try_that_ran_out_does_not_hand_out_what_is_not_due_any_more(self):
        self.goes_on()
        self.given()
        self.now += 900
        self.say(5, turn(1, 299, "So we go on."))
        self.assertIsNone(self.given())

    def test_no_other_meeting_is_given_while_one_is_being_written(self):
        """After an absence they come one after the other, in the order of time, and one that was
        tried already comes behind the others."""
        first, (third, second) = self.meeting()["id"], (self.one_more(30), self.one_more(20))
        self.assertEqual(self.given(), first)
        self.assertIsNone(self.given())
        self.now += 900
        self.assertEqual(self.given(), second)
        self.assertIsNone(self.given())
        self.now += 900
        self.assertEqual([self.given(), self.given()], [third, None])
        self.now += 900
        self.assertEqual(self.given(), first, "the tried ones come in the order of time as well")
        self.assertEqual(sorted(self.rows("meeting", "tries")),
                         sorted([(first, 2), (second, 1), (third, 1)]))


class GivenBack(Handed):
    def test_a_meeting_that_was_not_made_into_a_job_is_given_back_and_counts_no_try(self):
        identifier = self.given()
        self.assertEqual(self.next(not_made=identifier), NOTHING)
        for number in range(3):
            for back in (True, False):
                self.assertEqual(self.given(), identifier)
                for _ in range(2 * back):       # the second time nobody is at work on it
                    self.next(not_made=identifier)
                    self.assertEqual(self.rows("tries", "began", "ended", "how"),
                                     [(number, None, None, None)])
            self.now += 900
        self.assertIsNone(self.given())
        self.assertEqual(self.rows("tries", "how"), [(3, "given_up")])

    def test_one_that_could_not_begin_five_times_is_handed_out_as_at_the_first_time(self):
        for _ in range(5):
            self.next(not_made=self.given())
            self.now += 3600
        answer = self.next()
        self.assertEqual((answer["meeting"]["id"], answer["last_try"]),
                         (self.meeting()["id"], False))
        self.record(self.wording())
        self.assertEqual(self.rows("tries", "how"), [(1, "written")])

    def test_a_run_that_failed_counts_beside_those_that_did_not_begin(self):
        for _ in range(3):
            self.next(not_made=self.given())
            self.assertIsNotNone(self.given())
            self.now += 900
        self.assertIsNone(self.given())
        self.assertEqual(self.rows("tries", "how"), [(3, "given_up")])

    def test_giving_back_the_second_message_leaves_what_became_of_the_first(self):
        """The first was given up, which counts as a message as before."""
        for _ in range(3):
            self.given()
            self.now += 900
        self.say(3, said(100))
        self.next(not_made=self.given())
        self.assertEqual(self.rows("tries", "how"), [(3, "given_up"), (0, None)])
        self.assertIsNotNone(self.given())
        self.assertEqual(self.rows("tries", "how"), [(3, "given_up"), (1, None)])

    def test_only_one_that_somebody_is_at_work_on_is_given_back(self):
        identifier = self.given()
        for other in ("", "x", identifier + "0", identifier[:-1], identifier.lower()):
            self.next(not_made=other)
        self.assertIsNone(self.given())
        self.record(self.wording())
        written = self.rows()
        self.next(not_made=identifier)
        self.assertEqual((self.rows(), self.given()), (written, None))


class WhatBecomesOfIt(Handed):
    """What the page is told of a meeting that was handed out and has no record."""

    def handed(self, identifier=None):
        return self.store.records.handed("acme", identifier or self.meeting()["id"])

    def test_since_when_somebody_is_at_work_on_it_and_when_it_is_handed_out_again(self):
        self.assertIsNone(self.handed())
        for number in range(3):
            began, last = self.now, number == 2
            self.given()
            again = None if last else began + 900
            self.assertEqual(self.handed(), {"began": began, "again": again})
            self.now += 899
            self.assertEqual(self.handed(), {"began": began, "again": again})
            self.now += 1
            self.assertEqual(self.handed(), {"began": None, "again": again})
        self.now += 900
        self.assertEqual(self.handed(), {"began": None, "again": None})

    def test_one_that_was_given_back_waits_for_the_next_who_asks(self):
        self.next(not_made=self.given())
        self.now += 60
        self.assertEqual(self.handed(), {"began": None, "again": self.now})

    def test_one_that_is_too_old_when_its_time_comes_is_not_handed_out_any_more(self):
        """The sound of it ends with the last of its files."""
        ends = self.meeting()["end"]
        self.now = ends + records.RECENT - records.TRY_SECONDS
        began = self.now
        self.given()
        self.assertEqual(self.handed(), {"began": began, "again": began + 900})
        self.now += 900
        self.next(not_made=self.given())
        self.now += 1
        self.assertEqual(self.handed(), {"began": None, "again": None})
        self.assertIsNone(self.given())

    def test_one_that_nobody_has_asked_for_in_time_is_not_handed_out_any_more(self):
        self.now = self.meeting()["end"] + records.RECENT - records.TRY_SECONDS
        self.given()
        self.now += records.TRY_SECONDS + 1
        self.assertEqual(self.handed(), {"began": None, "again": None})
        self.assertIsNone(self.given())

    def test_one_whose_sound_is_not_there_any_more_is_not_handed_out_any_more(self):
        began = self.now
        self.given()
        with mock.patch.object(self.store.heard, "files", return_value=[]):
            self.assertEqual(self.handed(), {"began": began, "again": None})

    def test_a_record_ends_it_and_one_that_was_given_up_before_is_not_meant(self):
        for _ in range(3):
            self.given()
            self.now += 900
        self.say(3, said(100))
        began = self.now
        self.given()
        self.assertEqual(self.handed(), {"began": began, "again": began + 900})
        self.record(self.wording())
        self.assertIsNone(self.handed())

    def test_of_another_meeting_or_job_nothing_is_known(self):
        other = self.one_more(20)
        self.given()
        self.assertEqual((self.handed(other), self.handed("x")), (None, None))
        self.assertIsNone(self.store.records.handed("globex", self.meeting()["id"]))

    def test_the_page_is_told_beside_the_meeting_and_a_program_is_not(self):
        address = f"{MEETINGS}/{self.meeting()['id']}?open=1"
        key = self.service.page.exchange(self.service.page.ticket())
        self.assertIsNone(self.ask("GET", address, key)[1]["meeting"]["handed"])
        began = self.now
        self.given()
        self.assertEqual(self.ask("GET", address, key)[1]["meeting"]["handed"],
                         {"began": began, "again": began + 900})
        self.assertNotIn("handed", self.ask("GET", address, TOKEN)[1]["meeting"])
        self.assertNotIn("handed", str(self.ask("GET", MEETINGS + "?open=1", key)))


class TheRecord(Handed):
    def ended(self):
        return self.rows("how", "began", "ended", "record", "first", "last")

    def test_a_record_ends_the_handout_and_nobody_is_told_again(self):
        self.given()
        self.now += 100
        self.record(self.wording())
        self.assertEqual(self.ended(), [("written", None, self.now, self.wording(), FIRST, LAST)])
        self.assertIsNone(self.given())
        self.now += 900
        self.assertIsNone(self.given())

    def test_the_record_of_the_daily_pass_ends_a_handout_only_when_it_reaches_as_far(self):
        self.say(1)
        read = self.wording()
        self.say(1, turn(5, 100, "So this is the plan."))
        self.given()
        self.record(read)
        self.assertEqual(self.rows("how", "began"), [(None, self.now)])
        self.assertIsNone(self.given())
        self.now += 900
        self.assertIsNotNone(self.given(), "that one was older")
        self.record(self.wording(), 200)
        self.assertEqual(self.rows("how", "tries"), [("written", 2)])

    def test_a_record_that_reaches_further_says_up_to_when_the_person_was_told(self):
        self.goes_on()
        self.given()
        self.say(3, turn(1, 50, "One more thing."))
        self.record(self.wording())
        self.assertEqual(self.ended(), [("written", None, self.now, self.wording(), FIRST,
                                         BEGAN + 3 * P + 50.0)])

    def test_a_record_without_a_wording_has_all_the_words(self):
        """The daily pass of an older plugin writes one."""
        self.given()
        self.record()
        self.assertEqual(self.ended(), [("written", None, self.now, self.wording(), FIRST, LAST)])

    def test_a_record_of_all_the_words_ends_it_also_where_they_are_fewer_by_now(self):
        self.given()
        self.say(1, turn(5, 60, "So this is it."))
        self.record(self.wording())
        self.assertEqual(self.ended(), [("written", None, self.now, self.wording(), FIRST,
                                         BEGAN + P + 60.0)])

    def test_a_record_that_comes_after_the_last_try_is_the_one_that_was_awaited(self):
        for _ in range(3):
            self.given()
            self.now += 900
        self.record(self.wording())
        self.assertEqual(self.rows("how", "ended", "tries"), [("written", self.now, 3)])

    def test_a_record_of_another_meeting_ends_nothing(self):
        other = self.one_more(20)
        ours = self.store.meetings("acme")[0]
        self.assertEqual(self.given(), ours["id"])
        meeting = self.store.meeting("acme", other)
        self.record(transcribe.wording(self.store, self.data, meeting), meeting=other,
                    input=meeting["sound"])
        self.assertEqual(self.rows("meeting", "how"), [(ours["id"], None)])

    def test_a_refused_record_frees_its_handout_at_once(self):
        """A file came late, or a hole was healed. The next who asks gets the words as they are."""
        self.given()
        read = self.wording()
        self.say(0, turn(10, 200, "Good evening. " * 20), turn(210, 220, TEN, "me"))
        self.assertIsNone(self.given(), "nobody has brought a record of the other words yet")
        self.record(read, 409)
        self.assertEqual(self.rows("tries", "how", "began"), [(1, None, None)])
        self.assertEqual(self.next()["meeting"]["wording"], self.wording())
        self.assertEqual(self.rows("tries", "began"), [(2, self.now)])

    def test_the_last_one_that_is_refused_is_given_up(self):
        self.given()
        for number in range(3):
            read = self.wording()
            self.say(0, turn(10, 200, f"Good evening {number}. " * 9), turn(210, 220, TEN, "me"))
            self.record(read, 409)
            self.assertEqual(self.given() is None, number == 2)
        self.assertEqual(self.rows("tries", "how", "began"), [(3, "given_up", None)])

    def test_a_record_that_somebody_else_read_too_early_leaves_the_try_alone(self):
        """The words that were handed out are there, so the record of who has them will be taken.
        A second one at work on them would tell the person twice."""
        self.fails(1, "It ended.", "It ended.")
        read = self.wording()
        self.say(1, turn(5, 100, "So this is the plan."))
        self.given()
        self.record(read, 409)
        self.assertIsNone(self.given())
        self.assertEqual(self.rows("tries", "began"), [(1, self.now)])

    def test_a_record_that_is_no_note_leaves_the_try_alone(self):
        self.given()
        self.record(self.wording(), 400, text="")
        self.assertIsNone(self.given())


class TheSecondMessage(Handed):
    def told(self):
        """The first message was sent, while the meeting may still go on."""
        self.goes_on()
        self.given()
        self.record(self.wording())

    def test_the_second_message_waits_for_the_mark_and_a_hundred_words(self):
        self.told()
        self.say(4, said(99))
        self.goes_on(0)
        self.assertIsNone(self.given())
        self.say(4, said(100))
        self.goes_on()
        self.assertIsNone(self.given())
        self.goes_on(0)
        answer = self.next()
        self.assertEqual((answer["meeting"]["id"], answer["again"], answer["meeting"]["first"],
                          answer["meeting"]["last"], answer["meeting"]["record"]),
                         (self.meeting()["id"], LAST, FIRST, BEGAN + 4 * P + 70.0, "older"))
        self.assertEqual(self.rows("how", "tries", "last"),
                         [("written", 1, LAST), (None, 1, BEGAN + 4 * P + 70.0)])
        self.assertIsNone(self.given())

    def test_there_is_never_a_third_message(self):
        self.told()
        self.say(4, said(100))
        self.goes_on(0)
        self.assertIsNotNone(self.given())
        self.record(self.wording(), 200)
        self.assertEqual(self.rows("how"), [("written",), ("written",)])
        self.say(5, said(1000))
        self.now += 900
        self.assertIsNone(self.given())

    def test_the_second_has_its_own_tries(self):
        self.told()
        self.say(4, said(100))
        self.goes_on(0)
        for _ in range(3):
            self.assertEqual(self.next()["again"], LAST)
            self.now += 900
        self.assertIsNone(self.given())
        self.assertEqual(self.rows("how", "tries"), [("written", 1), ("given_up", 3)])


class TheStretchOfTime(Handed):
    """What is found in the sound of a computer can change with a recording that comes late, and
    where another size is taken for silence. A meeting can begin earlier then."""

    def turns_out(self, kind, *periods):
        """These periods turn out to have sound, or to have none."""
        for start in (T0 + period * P for period in periods):
            name = ring.segment_name(ring.AUDIO, start)
            self.store.note_sound(self.client.id, "acme", name, start,
                                  self.store.segment(self.client.id, name)["sha256"],
                                  {"far": SIZES[kind], "near": SIZES["q"], "seconds": 300.0})
        self.watch.once()

    def begins_earlier(self, *turns):
        """The first period of the meeting turns out to have sound, and it begins with the one
        before, in which these words were said."""
        before = self.meeting()["id"]
        self.turns_out("L", 3)
        self.files = self.store.segments("acme", BEGAN - P, BEGAN + 6 * P)
        self.say(0, *turns)
        self.assertEqual(self.stands()[0], "ready")
        self.assertEqual((self.meeting()["id"], self.meeting()["start"]), (before, BEGAN - P))

    def test_what_was_told_is_not_told_again_for_another_beginning(self):
        self.given()
        self.record(self.wording())
        self.begins_earlier()
        self.assertEqual(self.ask("GET", MEETINGS, TOKEN)[1]["meetings"][0]["record"], "current")
        self.assertIsNone(self.given())
        self.say(5, said(100))
        self.assertEqual(self.next()["again"], LAST)

    def test_a_handout_whose_words_are_not_the_first_any_more_was_no_message(self):
        """Its record is refused, and the meeting as it is now is handed out at once."""
        meeting, read = self.given(), self.wording()
        self.begins_earlier(turn(1, 5, "Good morning."))
        self.assertEqual(self.rows("how", "began", "ended"), [("gone", None, self.now)])
        self.record(read, 409)
        answer = self.next()
        self.assertEqual((answer["meeting"]["id"], answer["again"]), (meeting, None))
        self.assertEqual(self.rows("meeting", "how", "tries"),
                         [(meeting, "gone", 1), (meeting, None, 1)])

    def test_where_nobody_spoke_before_these_words_the_record_of_them_is_taken(self):
        read = self.given() and self.wording()
        self.begins_earlier()
        self.record(read)
        self.assertEqual(self.ask("GET", MEETINGS, TOKEN)[1]["meetings"][0]["record"], "current")
        self.assertIsNone(self.given())

    def test_a_handout_between_two_tries_ends_with_its_meeting_as_well(self):
        self.given()
        self.now += records.TRY_SECONDS
        self.begins_earlier()
        self.assertEqual(self.rows("how", "ended"), [("gone", self.now)])

    def test_one_that_was_given_up_before_that_counts_as_told(self):
        for _ in range(3):
            self.given()
            self.now += 900
        self.begins_earlier()
        self.assertEqual(self.rows("how"), [("given_up",)])
        self.assertIsNone(self.given())

    def test_the_last_try_ends_with_the_meeting_as_well(self):
        for _ in range(2):
            self.given()
            self.now += 900
        self.given()
        self.begins_earlier()
        self.assertEqual(self.rows("how"), [("gone",)])
        self.assertIsNotNone(self.given())

    def test_where_a_meeting_falls_into_two_the_handout_of_the_whole_ends(self):
        """The first of the two keeps the identifier, and the record of the whole is refused."""
        self.say(4, turn(1, 50, TEN, "me"))
        whole = self.next()["meeting"]
        self.assertEqual(whole["last"], BEGAN + 4 * P + 50.0)
        self.turns_out("q", 5, 6)
        [first, second] = self.store.meetings("acme")
        self.assertEqual((first["id"], first["end"], second["start"]),
                         (whole["id"], T0 + 6 * P, T0 + 6 * P))
        self.assertEqual(self.rows("how", "began", "ended"), [("gone", None, self.now)])
        self.record(whole["wording"], 409)
        answer = self.next()
        self.assertEqual((answer["meeting"]["id"], answer["meeting"]["last"], answer["again"]),
                         (whole["id"], LAST, None))
        self.assertEqual(self.rows("how", "tries"), [("gone", 1), (None, 1)])

    def test_a_handout_goes_on_where_only_silence_is_cut_off(self):
        """The words that were handed out are the meeting's as before."""
        self.given()
        read = self.wording()
        self.turns_out("q", 6, 7)
        self.assertEqual(self.meeting()["end"], T0 + 7 * P)
        self.assertEqual(self.rows("how", "began"), [(None, self.now)])
        self.record(read)
        self.assertEqual(self.rows("how"), [("written",)])

    def test_where_two_are_joined_the_handout_of_the_second_ends(self):
        """That of the first goes on, since its words are all there."""
        self.day(self.client, T0 + 20 * P, 20 * "q")    # most of the day stays quiet
        first, second = self.meeting()["id"], self.one_more(13)
        read = self.next()["meeting"]["wording"]
        self.now += records.TRY_SECONDS
        self.assertEqual(self.given(), second)
        self.turns_out("L", *range(8, 13))
        self.assertEqual([one["id"] for one in self.store.meetings("acme")], [first])
        self.assertEqual(self.rows("meeting", "how"), [(first, None), (second, "gone")])
        self.record(read)
        self.assertEqual(self.rows("how"), [("written",), ("gone",)])

    def test_a_message_belongs_to_the_meetings_that_its_stretch_touches(self):
        meeting = self.meeting()
        for first, last, touches in (
                (meeting["start"] - 50, meeting["start"] + 0.01, True),
                (meeting["start"] - 50, meeting["start"], False),
                (meeting["end"] - 0.01, meeting["end"] + 50, True),
                (meeting["end"], meeting["end"] + 50, False),
                (meeting["start"] - 50, meeting["end"] + 50, True)):
            for client in (self.client.id, self.paired("desktop").id):
                with self.subTest(first=first, last=last, own=client == self.client.id):
                    with self.store.transaction() as db:
                        db.execute("DELETE FROM handouts")
                        db.execute("INSERT INTO handouts (job, client, meeting, first, last, "
                                   "tries, how) VALUES ('acme', ?, 'x', ?, ?, 1, 'written')",
                                   (client, first, last))
                    self.assertEqual(self.given() is None, touches and client == self.client.id)

    def test_two_computers_in_one_call_are_two_meetings(self):
        ours, theirs = self.meeting()["id"], self.one_more(4, self.paired("desktop"))
        found = set()
        for _ in range(2):
            found.add(self.given())
            self.now += 900
        self.assertEqual(found, {ours, theirs})


if __name__ == "__main__":
    unittest.main()
