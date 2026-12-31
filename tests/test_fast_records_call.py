"""What a computer says of a call decides when the record of a meeting is due
(`jobos.server.records`): how it says it, what the server makes of it, and what holds with a client
or a server that does not know the word."""

import hashlib
import json
import os
import tempfile
import time
import unittest
from unittest import mock

from jobos import files, paths, ring
from jobos.client import api, pairing
from jobos.client import run as client_run
from jobos.client.recorder import supervisor
from jobos.server import meetings, records, timeline
from tests import test_fast_records_due as rule
from tests.test_fast_records_due import TALK, TEN, file, message, said, waits
from tests.test_fast_records_next import Handed
from tests.test_fast_words_transcript import BEGAN, turn
from tests.test_server_meetings import LOUD, QUIET, row

T0, P = rule.T0, rule.P
END = T0 + 2 * P + 280
"""When the call of these tests ended: twenty seconds before the end of the third file."""

TO_THE_END = [*TALK, file(2, turn(0, 279, "That is all."))]
"""Somebody speaks until the call is over."""


def call(since=T0, ended=END):
    return {"since": since, "ended": ended}


class TheRule(rule.TheRule):
    """All that holds without a word of the computer holds beside a call of another time as well."""

    given = call(since=T0 - 2 * P, ended=T0 - P)

    def due(self, files, open=True, current=False, told=(), after=60, call="other"):
        return records.due(files, open, current, list(told), files[-1]["start"] + P + after,
                           self.given if call == "other" else call)


class WhileACallGoesOn(unittest.TestCase):
    holds, due = rule.TheRule.holds, TheRule.due
    given = None

    def test_no_record_of_that_time_is_due(self):
        silent = [*TALK, file(2), file(3)]
        on = {"call": call(ended=None)}
        self.holds(
            ("ten minutes of silence, and nothing is said of a call", True, silent),
            ("they are a pause in the call", False, silent, on),
            ("nor is the second message", False, [*TALK, file(2, said(500))],
             {**on, "told": [message(T0 + P + 299)]}),
            ("it began in the last second of the sound", False, silent,
             {"call": call(since=T0 + 4 * P - 1, ended=None)}))

    def test_the_record_of_a_time_before_it_is(self):
        self.holds(("it began when the sound had ended", True, [*TALK, file(2), file(3)],
                    {"call": call(since=T0 + 4 * P, ended=None)}))

    def test_nor_does_it_hold_back_the_record_of_a_meeting_in_it_that_is_over(self):
        """Somebody stays in a voice channel all day, and its program keeps the microphone."""
        on = {"call": call(since=T0 - 9 * P, ended=None), "open": False}
        told = [message(T0 + P + 299)]
        self.holds(
            ("the first message", True, [*TALK, file(2), file(3)], on),
            ("the second", True, [*TALK, file(2, said(100)), file(3)], {**on, "told": told}),
            ("too little was said since the first", False, [*TALK, file(2, said(99)), file(3)],
             {**on, "told": told}),
            ("a third, which silence would decide", False, [*TALK, file(2, said(500)), file(3)],
             {**on, "told": [message(T0), *told]}))

    def test_a_break_of_nine_minutes_is_none_of_its_ends(self):
        """A meeting is over after two periods in which little or nothing was heard. The one before
        this break has at least half of it in talk."""
        for last in (150, 200, 299):    # the second of that period at which the break begins
            words = [*TALK, file(2, turn(0, last, "Let us get a coffee.")), file(3), file(4)]
            sound = [row(period, far=LOUD * share) for period, share in
                     [(-n, QUIET / LOUD) for n in range(8, 0, -1)]
                     + [(0, 1), (1, 1), (2, last / P), (3, QUIET / LOUD), (4, QUIET / LOUD)]]
            began = T0 + 2 * P + last
            for minutes, wanted in ((0, False), (4, False), (9, False), (15, True)):
                now = began + minutes * 60
                [meeting], _ = meetings.found(
                    [one for one in sound if one["start"] + P <= now], now)
                there = [one for one in words if one["start"] + P <= now]
                with self.subTest(last=last, minutes=minutes):
                    self.assertIs(meeting["open"], not wanted)
                    self.assertIs(records.due(there, meeting["open"], False, [], now,
                                              call(ended=None)), wanted)


class OnceTheCallHasEnded(unittest.TestCase):
    holds, due = rule.TheRule.holds, TheRule.due
    given = None

    def test_the_record_is_due_without_any_silence(self):
        ended = {"call": call()}
        self.holds(
            ("nothing is said of a call", False, TO_THE_END),
            ("the call has ended", True, TO_THE_END, ended),
            ("the record is there", False, TO_THE_END, {**ended, "current": True}),
            ("somebody speaks on in another tab", True, [*TALK, file(2, turn(0, 299, "La la."))],
             ended))

    def test_when_every_word_up_to_the_end_was_heard(self):
        for why, wanted, files in (
                ("the last file waits", False, [*TALK, waits(2)]),
                ("it is not there yet", False, TALK),
                ("the sound that was heard ends a second before", False,
                 [*TALK, file(2, turn(0, 270, "That is all."), seconds=279.0)]),
                ("it ends with the call", True,
                 [*TALK, file(2, turn(0, 270, "That is all."), seconds=280.0)])):
            with self.subTest(why):
                self.assertIs(self.due(files, call=call()), wanted)

    def test_what_the_person_says_after_it_is_not_said_in_it(self):
        def ten_at(second):
            return [file(0, turn(0, 200, "Good morning.")),
                    file(1, turn(second, second + 9, TEN, "me"), turn(295, 299, "La la."))]

        self.holds(("within it", True, ten_at(100), {"call": call(ended=T0 + P + 110)}),
                   ("behind it", False, ten_at(110), {"call": call(ended=T0 + P + 110)}))

    def test_the_second_message_is_due_where_much_was_said_since_the_first(self):
        def told(*turns, ended=END, open=True):
            return [*TALK, file(2, *turns), file(3, turn(0, 299, "word " * 500))], {
                "open": open, "told": [message(T0 + P + 299)], "call": call(ended=ended)}

        self.holds(
            ("a hundred words up to the end", True, *told(said(100))),
            ("one less", False, *told(said(99))),
            ("the call that has ended is the one of the first message", False,
             *told(said(100), ended=T0 + P + 298)),
            ("and once the mark is gone all of them count", True,
             *told(said(99), open=False)))

    def test_each_call_that_has_ended_has_its_message_however_many_there_were(self):
        for count in range(1, 5):
            told = [message(T0 + P + at) for at in range(count - 1)] + [message(T0 + P + 299)]
            for words, wanted in ((100, True), (99, False)):
                self.holds((f"after {count}, with {words} words since the last", wanted,
                            [*TALK, file(2, said(words))], {"call": call(), "told": told}))

    def test_and_there_is_no_third_for_what_was_said_behind_the_last_end(self):
        self.holds(("two were told, and a talk went on without a microphone", False,
                    [*TALK, file(2, said(1000)), file(3)],
                    {"open": False, "call": call(ended=T0 + P + 299),
                     "told": [message(T0), message(T0 + P + 299)]}))


class WhatAComputerSays(unittest.TestCase):
    """`timeline.last_call`."""

    def test_that_a_call_goes_on_is_known_for_three_minutes_and_that_it_ended_for_good(self):
        on, over = call(ended=None), call()
        for word, age, known in ((on, 0, on), (on, 180, on), (on, 180.1, None), (on, None, None),
                                 (over, 10 ** 6, over), (over, None, over)):
            with self.subTest(word=word, age=age):
                self.assertEqual(known, timeline.last_call({"call": word}, age))

    def test_nothing_where_it_is_silent_or_says_what_cannot_be_true(self):
        for status in (None, [], {}, {"call": None}, {"call": []}, {"call": {}},
                       *({"call": {"since": since, "ended": ended}} for since, ended in (
                           (None, 5), ("5", None), (5.5, None), (True, None), (-1, None),
                           (10 ** 12, None), (5, 4), (5, "6"), (5, False), (5, 10 ** 12)))):
            with self.subTest(status=status):
                self.assertIsNone(timeline.last_call(status, 0))
        self.assertEqual(call(5, 5), timeline.last_call({"call": call(5, 5)}, 0))


class TheServer(Handed):
    """Somebody speaks to the end of the sixth file, and the meeting may be going on."""

    SOUND_ENDS = BEGAN + 6 * P

    def setUp(self):
        super().setUp()
        self.say(5, turn(1, 299, "So we go on."))
        self.goes_on()

    def reports(self, **report):
        status, answer = self.ask("POST", "/v1/status", self.tokens["laptop"], report)
        self.assertEqual((status, answer["ok"]), (200, True))

    def delivers(self, **headers):
        """The computer has a picture taken, which no meeting is made of."""
        self.delivered = getattr(self, "delivered", 0) + 1
        data = b"a picture"
        status, answer = self.ask(
            "PUT", f"/v1/segments/{ring.segment_name('v', BEGAN + self.delivered)}",
            self.tokens["laptop"], data, {
                "Content-Range": f"bytes 0-{len(data) - 1}/{len(data)}",
                "X-JobOS-SHA256": hashlib.sha256(data).hexdigest(), **headers})
        self.assertEqual((status, answer), (201, {"complete": True, "received": len(data)}))

    def known(self):
        return (self.store.client(self.client.id).status or {}).get("call")

    def test_a_report_holds_the_record_back_and_the_last_delivery_makes_it_due(self):
        on, over = call(BEGAN, None), call(BEGAN, self.SOUND_ENDS - 6)
        self.reports(call=on)
        self.assertIsNone(self.given())
        self.delivers(**{"X-JobOS-Call": json.dumps(on)})
        self.assertIsNone(self.given())
        self.delivers(**{"X-JobOS-Call": json.dumps(over)})
        self.assertEqual(self.given(), self.meeting()["id"])

    def test_a_report_can_make_it_due_as_well(self):
        self.reports(call=call(BEGAN, None))
        self.reports(call=call(BEGAN, self.SOUND_ENDS - 6))
        self.assertEqual(self.given(), self.meeting()["id"])

    def test_a_day_in_a_voice_channel_has_a_record_of_each_meeting_when_it_is_over(self):
        """The program keeps the microphone from the morning on, so one call goes on all day."""
        first = self.meeting()["id"]
        for later in (None, 14):
            meeting = self.one_more(later) if later else first
            self.goes_on()
            self.reports(call=call(BEGAN - 9 * P, None))
            self.assertIsNone(self.given(), "the meeting may be going on")
            self.goes_on(open=0)
            answer = self.next()["meeting"]
            self.assertEqual(answer["id"], meeting)
            self.record(answer["wording"], meeting=meeting, input=answer["input"])
            self.assertIsNone(self.given())

    def ends(self, first, last):
        """Another call ends, from file `first` to file `last`, in which much was said."""
        self.say(last, said(100), turn(80, 90, TEN, "me"))
        self.reports(call=call(BEGAN + first * P, BEGAN + last * P + 110))

    def test_three_calls_in_a_row_have_a_message_each(self):
        """They follow each other closely, so the bytes tell one meeting."""
        self.quiet(5)
        again = None
        for first in (0, 2, 4):
            self.ends(first, first + 1)
            answer = self.next()
            self.assertEqual((answer["meeting"]["id"], answer["again"]),
                             (self.meeting()["id"], again))
            # The first record is a new one, and the others take its place.
            self.record(answer["meeting"]["wording"], status=200 if again else 201)
            again = answer["meeting"]["last"]
            self.assertIsNone(self.given())

    def test_a_message_that_was_given_up_is_not_what_the_person_was_told_before(self):
        self.quiet(5)
        self.ends(0, 1)
        told = self.next()["meeting"]
        self.record(told["wording"])
        self.ends(2, 3)
        for _ in range(records.TRIES):
            self.assertEqual(self.next()["again"], told["last"])
            self.now += records.TRY_SECONDS
        self.assertIsNone(self.given())
        self.ends(4, 5)
        self.assertEqual(self.next()["again"], told["last"])

    def test_a_computer_that_has_not_reported_for_three_minutes_says_nothing_of_a_call(self):
        self.quiet(5)
        self.reports(call=call(BEGAN, None))
        self.now += 180
        self.assertIsNone(self.given())
        self.now += 1
        self.assertEqual(self.given(), self.meeting()["id"])

    def test_the_word_of_one_computer_is_not_that_of_another(self):
        other = self.paired("studio")
        self.quiet(5)
        self.store.report(other.id, {"call": call(BEGAN, None)})
        self.assertEqual(self.given(), self.meeting()["id"])

    def test_with_an_older_client_five_minutes_of_silence_decide(self):
        self.reports(client={"version": "0.0.1"}, recorder={"audio": {"quiet_since": BEGAN}})
        self.delivers()
        self.say(5, turn(1, 2, "So we go on."), seconds=301.9)
        self.assertIsNone(self.given())
        self.say(5, turn(1, 2, "So we go on."), seconds=302.0)
        self.assertEqual(self.given(), self.meeting()["id"])

    def test_the_word_of_a_delivery_stands_in_the_last_report(self):
        self.delivers(**{"X-JobOS-Call": json.dumps(call())})
        self.assertIsNone(self.store.client(self.client.id).status, "it has not reported yet")
        self.reports(waiting=3, call=None)
        seen = self.store.client(self.client.id).seen_at
        self.now += 20
        self.delivers(**{"X-JobOS-Call": json.dumps({**call(), "program": "a browser"})})
        self.assertEqual({"waiting": 3, "call": call()}, self.store.client(self.client.id).status)
        self.assertEqual(seen, self.store.client(self.client.id).seen_at)
        self.reports(waiting=0)
        self.assertIsNone(self.known())

    def test_a_delivery_is_taken_whatever_it_says_of_a_call(self):
        self.reports(call=call())
        for said in ("", "null", "soon", "[]", "{}", '{"since": "5"}', "[" * 60_000):
            with self.subTest(said=said[:20]):
                self.delivers(**{"X-JobOS-Call": said})
                self.assertEqual(call(), self.known())

    def test_a_word_that_a_server_does_not_know_is_passed_over(self):
        """As one before this passes over what is said of calls."""
        self.delivers(**{"X-JobOS-Later": json.dumps(call())})
        self.reports(later=call())
        self.assertIsNone(self.given())


class TheComputer(unittest.TestCase):
    """What `jobos client run` tells the server."""

    def setUp(self):
        home = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(mock.patch.dict(os.environ, {"JOBOS_HOME": home}))
        self.dirs = paths.dirs()
        self.recorder_runs(True)

    def recorder_runs(self, runs):
        self.enterContext(mock.patch.object(supervisor, "claimed", return_value=runs))

    def recorder_says(self, call, **status):
        """The recorder writes its status."""
        running = {"state": "running"}
        status = {"written_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                  "video": running, "audio": running, "pid": 4711, **status}
        files.write_json(pairing.recorder_dir(self.dirs) / "status.json",
                         status if call is None else {**status, "call": call})

    def delivers(self):
        """What two requests of a delivery say of the call."""
        delivery, said = api.Api("http://127.0.0.1:9", "a token"), []

        def send(method, path, body, headers):
            said.append(json.loads(headers.get("X-JobOS-Call", "null")))
            return 200, b'{"complete": false, "received": 0}'

        client_run.uploader_for(self.dirs, delivery)
        with mock.patch.object(delivery, "_send", send):
            delivery.upload_stands("a-20260314T101500.mkv", "0" * 64, 8)
            delivery.upload_piece("a-20260314T101500.mkv", "0" * 64, 8, 0, b"recorded", 1773483420)
        self.assertEqual(2, len(said))
        self.assertEqual(said[0], said[1])
        return said[0]

    def says(self, call):
        report = client_run.report(self.dirs)
        self.assertEqual(call, report["call"])
        self.assertNotIn("call", report["recorder"] or {})
        self.assertEqual(call, self.delivers())

    def test_each_report_and_each_delivery_has_what_the_recorder_knows(self):
        self.says(None)
        for known in (None, call(ended=None), call()):
            with self.subTest(known=known):
                self.recorder_says(known)
                self.says(known)
        self.assertEqual(4711, client_run.report(self.dirs)["recorder"]["pid"])

    def test_a_call_does_not_go_on_for_a_recorder_that_no_longer_runs(self):
        self.recorder_runs(False)
        self.recorder_says(call(ended=None))
        self.says(None)
        self.recorder_says(call())
        self.says(call())

    def test_a_call_under_an_earlier_pairing_is_none_of_this_servers_business(self):
        self.recorder_says(call())
        for since, known in ((T0, call()), (T0 + 1, None)):
            with self.subTest(since=since), \
                    mock.patch.object(client_run, "_ours", return_value=since):
                self.says(known)

    def test_a_damaged_status_says_nothing(self):
        for damaged in ([], {}, {"since": None}):
            with self.subTest(damaged=damaged):
                self.recorder_says(damaged)
                self.says(None)

    def test_a_status_that_cannot_be_read_does_not_stop_a_delivery(self):
        def read(path, *given, **named):
            if os.path.basename(path) == "status.json":
                raise PermissionError
            return known(path, *given, **named)

        self.recorder_says(call())
        known = files.read_json
        with mock.patch.object(files, "read_json", read):
            self.assertIsNone(self.delivers())

    def test_a_request_without_a_word_of_a_call_has_no_header(self):
        self.assertNotIn("X-JobOS-Call", api._delivery("bytes */8", "0" * 64, None, None))


if __name__ == "__main__":
    unittest.main()
