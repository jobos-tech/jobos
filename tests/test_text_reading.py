"""What a stretch of time holds, and what is missing in it (`jobos.server.text_search`): how far the
recordings of each computer are read, what was deleted, and what the text of a stretch is made
of."""

import copy
import math
import random
import unittest
from unittest import mock

from jobos import ring
from jobos.server import digest, engines, text_engines, text_search
from tests import screen_text_rows
from tests import text_digest_hour as hour
from tests.text_search_case import FAILED, P, T0, WAITS, Case

DAY = 24 * 3600
KINDS = ("read", "in_part", "unread", "failed")
LISTS = ("recorded", "deleted", *KINDS)


class Reading(Case):
    """With the packages of `rapidocr` on the computer, as far as anybody looks for them."""

    def setUp(self):
        super().setUp()
        self.there = True
        for thing, name, value in (
                (engines, "_importable", lambda name: self.there),
                (text_engines, "_version", lambda package: "3.10.1")):
            patch = mock.patch.object(thing, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.settings = {}

    def reading(self, start=None, end=None, **more) -> dict:
        """What `reading` says, with its moments in seconds after 14:00. A list that is empty is
        left out."""
        answer = text_search.reading(self.store, "acme", self.settings, start, end, **more)
        for one in answer["computers"]:
            for name in LISTS:
                stretches = one.pop(name)
                if stretches:
                    one[name] = [(begins - T0, ends - T0) for begins, ends in stretches]
            for name in ("read_from", "read_to"):
                one[name] = None if one[name] is None else one[name] - T0
        return answer

    def computer(self, *asked, **more) -> dict:
        """What it says of the one computer that is asked for."""
        [one] = self.reading(*asked, **more)["computers"]
        return one


class TheForm(Reading):
    def test_it_has_the_form_that_the_page_and_the_agents_tools_rest_on(self):
        self.shown(T0 + 5, (0, "one"), ended=T0 + 304)
        self.shown(T0 + 300, (0, "one"), ended=T0 + 604)
        self.shown(T0 + 900, (0, "one"), (60, WAITS), ended=T0 + 1200)
        self.texts.note_state("rapidocr 3.10.1")
        self.assertEqual(text_search.reading(self.store, "acme", {}, T0, T0 + 3600), {
            "engine": "rapidocr 3.10.1", "sentence": None, "computers": [{
                "client": self.studio.id, "skipped": False,
                "recorded": [[T0 + 5, T0 + 604], [T0 + 900, T0 + 1200]], "deleted": [],
                "read": [[T0 + 5, T0 + 604]], "in_part": [[T0 + 900, T0 + 1200]], "unread": [],
                "failed": [], "read_from": T0 + 5, "read_to": T0 + 1200}]})

    def test_every_moment_of_it_is_a_whole_second(self):
        self.shown(T0, (0, "one"), (60.25, "two"), ended=T0 + 300)
        [one] = text_search.reading(self.store, "acme", {}, T0 + 10, T0 + 20)["computers"]
        self.assertEqual(one["recorded"], [[T0 + 10, T0 + 20]])
        self.assertEqual({type(moment) for moment in (*one["read"][0], one["read_from"],
                                                      one["read_to"])}, {int})


class HowARecordingStands(Reading):
    def test_each_recording_is_in_one_of_four_lists(self):
        """Half an hour lies between any two of them."""
        self.shown(T0, (0, "one"), (60, []), ended=T0 + 300)
        self.shown(T0 + 1800, (0, "one"), (60, WAITS), ended=T0 + 2100)
        self.recorded(T0 + 3600, T0 + 3900)
        self.shown(T0 + 5400, (0, WAITS), ended=T0 + 5700)
        self.give_up(self.recorded(T0 + 7200, T0 + 7500))
        self.shown(T0 + 9000, (0, "one"), (60, FAILED), ended=T0 + 9300)
        self.assertEqual(self.computer(), {
            "client": self.studio.id, "skipped": False,
            "recorded": [(first, first + 300) for first in range(0, 10800, 1800)],
            "read": [(0, 300)], "in_part": [(1800, 2100)],
            "unread": [(3600, 3900), (5400, 5700)], "failed": [(7200, 7500), (9000, 9300)],
            "read_from": 0, "read_to": 2100})

    def test_one_with_sound_alone_is_no_recording_of_the_screen(self):
        self.recorded(T0, T0 + 300, track=ring.AUDIO)
        self.assertEqual(self.computer(), {"client": self.studio.id, "skipped": False,
                                           "read_from": None, "read_to": None})

    def test_one_whose_end_is_not_known_goes_to_the_end_of_its_period(self):
        self.shown(T0 + 40, (0, "one"))
        self.assertEqual(self.computer()["read"], [(40, 300)])

    def test_old_video_that_was_deleted_leaves_what_was_read(self):
        begun = self.shown(T0, (0, "one"), ended=T0 + 300)
        self.store.mark_pruned(self.store.segment(begun["client"], begun["name"]))
        self.assertEqual(self.computer()["read"], [(0, 300)])


class TheStretches(Reading):
    def test_those_that_lie_no_more_than_ten_seconds_apart_are_one(self):
        self.shown(T0, (0, "one"), ended=T0 + 100)
        self.shown(T0 + 110, (0, "one"), ended=T0 + 200)
        self.shown(T0 + 211, (0, "one"), ended=T0 + 300)
        one = self.computer()
        self.assertEqual(one["recorded"], [(0, 200), (211, 300)])
        self.assertEqual(one["read"], [(0, 200), (211, 300)])

    def test_what_is_read_and_what_is_not_never_overlap(self):
        """The file of a period goes on for some seconds after the next one was begun. Those
        seconds are the next one's."""
        self.shown(T0 + 2, (0, "one"), ended=T0 + 306)
        self.recorded(T0 + 302, T0 + 606)
        self.give_up(self.recorded(T0 + 602, T0 + 906))
        self.shown(T0 + 902, (0, "one"), (60, WAITS), ended=T0 + 1206)
        one = self.computer()
        self.assertEqual({name: one[name] for name in KINDS}, {
            "read": [(2, 302)], "unread": [(302, 602)], "failed": [(602, 902)],
            "in_part": [(902, 1206)]})
        self.assertEqual(one["recorded"], [(2, 1206)])

    def test_a_short_recording_of_another_kind_parts_what_lies_beside_it(self):
        """Also where it is shorter than ten seconds: a stretch that is not read is no stretch that
        failed."""
        self.recorded(T0, T0 + 300)
        self.give_up(self.recorded(T0 + 301, T0 + 305))
        self.recorded(T0 + 306, T0 + 600)
        one = self.computer()
        self.assertEqual((one["unread"], one["failed"], one["recorded"]),
                         ([(0, 300), (306, 600)], [(301, 305)], [(0, 600)]))

    def test_they_are_cut_to_what_was_asked(self):
        self.shown(T0, (0, "one"), ended=T0 + 300)
        self.recorded(T0 + 400, T0 + 700)
        for start, end, read, unread in ((100, 500, [(100, 300)], [(400, 500)]),
                                         (300, 400, None, None), (299, 401, [(299, 300)],
                                                                  [(400, 401)])):
            with self.subTest(start=start, end=end):
                one = self.computer(T0 + start, T0 + end)
                self.assertEqual((one.get("read"), one.get("unread")), (read, unread))
                self.assertEqual(one.get("recorded"),
                                 [*(read or []), *(unread or [])] or None)
                self.assertEqual((one["read_from"], one["read_to"]), read[0] if read else
                                 (None, None))

    def test_the_first_and_the_last_second_that_is_read_are_those_of_both_lists(self):
        """Of what was read whole or in part."""
        for number, (first, last) in enumerate((("one", WAITS), (WAITS, "one"))):
            with self.subTest(first=first):
                self.studio = self.paired(f"studio {number}")
                self.recorded(T0 - 600, T0 - 300)
                self.shown(T0, (0, "one"), *([(60, WAITS)] if first == WAITS else []),
                           ended=T0 + 300)
                self.shown(T0 + 900, (0, "one"), *([(60, WAITS)] if last == WAITS else []),
                           ended=T0 + 1200)
                self.recorded(T0 + 1800, T0 + 2100)
                one = self.computer(clients=[self.studio.id])
                self.assertEqual((one["read_from"], one["read_to"]), (0, 1200))


class WhatWasDeleted(Reading):
    def test_a_deleted_hour_is_told_less_what_is_still_recorded(self):
        for number in range(24):
            self.shown(T0 + P * number + 2, (0, "one"), ended=T0 + P * (number + 1) + 4)
        self.now = T0 + 9000.0
        self.delete(T0 + 1810, T0 + 5390)
        one = self.computer()
        self.assertEqual(one["recorded"], [(2, 1804), (5402, 7204)])
        self.assertEqual(one["deleted"], [(1804, 5402)])
        self.assertEqual(one["read"], one["recorded"])
        self.assertEqual(self.computer(T0 + 2000, T0 + 3000),
                         {"client": self.studio.id, "skipped": False, "deleted": [(2000, 3000)],
                          "read_from": None, "read_to": None})

    def test_what_was_recorded_there_since_is_not_deleted(self):
        """A deletion takes whole recordings, so more went than was asked for, and a recording that
        arrives later and lies beside the stretch that was asked for is taken."""
        for start in (T0, T0 + 600):
            self.shown(start, (0, "one"), ended=start + 300)
        self.delete(T0 + 290, T0 + 610)
        self.assertEqual(self.computer()["deleted"], [(0, 900)])
        self.shown(T0 + 20, (0, "one"), ended=T0 + 40)
        self.shown(T0 + 700, (0, "one"), ended=T0 + 720)
        one = self.computer()
        self.assertEqual(one["deleted"], [(0, 20), (40, 700), (720, 900)])
        self.assertEqual(one["recorded"], [(20, 40), (700, 720)])

    def test_two_deletions_that_overlap_or_lie_ten_seconds_apart_are_one_stretch(self):
        for second, deleted in ((302, [(0, 600)]), (316, [(0, 600)]),
                                (317, [(0, 306), (317, 600)])):
            with self.subTest(second=second):
                self.studio = self.paired(f"studio {second}")
                self.recorded(T0, T0 + 306)
                self.recorded(T0 + second, T0 + 600)
                # The one that was made last has what lies first.
                self.delete(T0 + 400, T0 + 410)
                self.delete(T0 + 10, T0 + 20)
                self.assertEqual(self.computer(clients=[self.studio.id])["deleted"], deleted)

    def test_another_computers_deletion_is_not_told_of_this_one(self):
        laptop = self.paired("laptop")
        for client in (self.studio, laptop):
            self.shown(T0, (0, "one"), ended=T0 + 300, client=client)
        self.delete(T0 + 100, T0 + 200)
        told = {one["client"]: one.get("deleted") for one in self.reading()["computers"]}
        self.assertEqual(told, {self.studio.id: [(0, 300)], laptop.id: None})


class TheComputers(Reading):
    def test_a_computer_that_was_paired_anew_is_one(self):
        """Under the pairing that stands for it. What the earlier one recorded and lost is its."""
        self.shown(T0, (0, "one"), ended=T0 + 300)
        self.shown(T0 + 600, (0, "one"), ended=T0 + 900)
        self.delete(T0 + 610, T0 + 620)
        self.store.leave(self.studio.id)
        self.now += 1
        anew = self.paired("studio")
        self.recorded(T0 + 1200, T0 + 1500, client=anew)
        one = self.computer()
        self.assertEqual(one["client"], anew.id)
        self.assertEqual((one["recorded"], one["deleted"], one["read"], one["unread"]),
                         ([(0, 300), (1200, 1500)], [(600, 900)], [(0, 300)], [(1200, 1500)]))
        one = self.computer(clients=[self.studio.id])
        self.assertEqual((one["client"], one["recorded"]), (anew.id, [(0, 300)]),
                         "one pairing alone, under the same identifier")

    def test_every_computer_that_is_asked_for_is_there_and_no_other(self):
        self.store.add_job("globex")
        self.paired("elsewhere", "globex")
        laptop, *others = [self.paired(name) for name in ("laptop", "desk", "hall", "store", "van")]
        self.recorded(T0, T0 + 300, client=laptop)
        self.assertEqual([one["client"] for one in self.reading()["computers"]],
                         sorted(one.id for one in (self.studio, laptop, *others)))
        self.assertEqual(self.computer(clients=[laptop.id])["unread"], [(0, 300)])
        self.assertEqual(self.reading(clients=[])["computers"], [])

    def test_one_that_is_not_read_says_so(self):
        """By the name of the computer, by the identifier of a pairing, or by the job."""
        laptop = self.paired("laptop")
        for given, skipped in (({"skip_computers": ["laptop"]}, {laptop.id}),
                               ({"skip_computers": [self.studio.id]}, {self.studio.id}),
                               ({"skip_jobs": ["acme"]}, {laptop.id, self.studio.id}),
                               ({"skip_jobs": ["globex"]}, set())):
            with self.subTest(given=given):
                self.settings = {"screen_text": given}
                self.assertEqual({one["client"] for one in self.reading()["computers"]
                                  if one["skipped"]}, skipped)


class WhatKeepsItFromBeingRead(Reading):
    def said(self) -> tuple[str | None, str | None]:
        answer = self.reading()
        return answer["engine"], answer["sentence"]

    def test_where_the_reading_works_there_is_no_sentence(self):
        self.assertEqual(self.said(), (None, None), "it never began")
        self.texts.note_state("rapidocr 3.10.1")
        self.assertEqual(self.said(), ("rapidocr 3.10.1", None))

    def test_an_engine_that_was_removed_after_a_month_of_reading(self):
        """What it read is read, and nothing is read any more."""
        self.shown(T0, (0, "one"), ended=T0 + 300)
        self.texts.note_state("rapidocr 3.10.1")
        self.there = False
        engine, sentence = self.said()
        self.assertEqual(engine, "rapidocr 3.10.1")
        self.assertEqual(sentence, text_engines.choose({})[1])
        self.assertIn("No text recognition is installed", sentence)
        self.assertEqual(self.computer()["read"], [(0, 300)])

    def test_one_that_does_not_work(self):
        self.texts.note_state("rapidocr 3.10.1", "It reads none of the words.")
        self.assertEqual(self.said(), ("rapidocr 3.10.1", "It reads none of the words."))

    def test_what_the_settings_ask_for_goes_before_what_the_records_hold(self):
        self.texts.note_state("rapidocr 3.10.1", "It reads none of the words.")
        self.settings = {"screen_text": {"engine": "off"}}
        self.assertIn("turned off", self.said()[1])


class HowManyThereAre(Reading):
    """The numbers of the request `text`."""

    def progress(self, *asked, now=None, **more) -> dict:
        return text_search.progress(self.store, "acme", self.settings,
                                    self.now if now is None else now, *asked, **more)

    def numbers(self, *asked, **more) -> dict:
        [one] = self.progress(*asked, **more)["computers"]
        self.assertEqual(one.pop("client"), more.get("clients", [self.studio.id])[-1])
        self.assertEqual(one["recordings"], sum(one[name] for name in (
            "read", "in_part", "waiting", "passed_over", "failed")))
        return {name: number for name, number in one.items() if number}

    def test_there_is_a_number_for_each_kind(self):
        self.shown(T0, (0, "one"), ended=T0 + 300)
        self.shown(T0 + 300, (0, []), ended=T0 + 600)
        self.shown(T0 + 600, (0, []), (60, WAITS), ended=T0 + 900)
        self.recorded(T0 + 900, T0 + 1200)
        self.give_up(self.recorded(T0 + 1200, T0 + 1500))
        gone = self.recorded(T0 + 1500, T0 + 1800)
        self.store.mark_pruned(self.store.segment(gone["client"], gone["name"]))
        answer = self.progress()
        self.assertEqual(answer["computers"], [{
            "client": self.studio.id, "recordings": 6, "read": 2, "in_part": 1, "waiting": 1,
            "passed_over": 1, "failed": 1, "wordless": 2}])
        self.assertEqual(answer["reading"], text_search.reading(
            self.store, "acme", {}, self.now - 7 * DAY, None))

    def test_a_computer_without_a_recording_has_nothing_but_zeros(self):
        self.assertEqual(self.numbers(), {})

    def test_what_is_older_than_the_days_that_are_read_is_passed_over(self):
        """Unless something of it was read, whenever that was."""
        self.recorded(T0, T0 + 300)
        self.shown(T0 + 300, (0, "one"), (60, WAITS), ended=T0 + 600)
        asked = (T0 - DAY, T0 + DAY)
        for given, days in (({}, 7), ({"back_days": 2}, 2), ({"back_days": "2"}, 7),
                            ({"back_days": True}, 7), ({"back_days": 0}, 7),
                            ({"back_days": 30, "keep_days": 3}, 3), ({"keep_days": 30}, 7)):
            self.settings = {"screen_text": given}
            for now, kind in ((T0 + days * DAY, "waiting"), (T0 + days * DAY + 1, "passed_over")):
                with self.subTest(given=given, kind=kind):
                    self.assertEqual(self.numbers(*asked, now=now),
                                     {"recordings": 2, "in_part": 1, kind: 1})

    def test_what_a_computer_recorded_that_is_not_read_is_passed_over(self):
        self.recorded(T0, T0 + 300)
        self.shown(T0 + 300, (0, "one"), ended=T0 + 600)
        self.settings = {"screen_text": {"skip_computers": ["studio"]}}
        self.assertEqual(self.numbers(), {"recordings": 2, "read": 1, "passed_over": 1})

    def test_without_a_stretch_it_covers_the_days_that_are_read(self):
        for days in (1, 3, 8):
            self.recorded(int(self.now) - days * DAY + 600)
        self.assertEqual(self.numbers()["recordings"], 2)
        self.assertEqual(self.numbers(T0 - 30 * DAY)["recordings"], 3)
        self.assertEqual(self.numbers(None, T0 - 5 * DAY)["recordings"], 1)
        self.settings = {"screen_text": {"back_days": 2}}
        self.assertEqual(self.numbers()["recordings"], 1)
        self.assertEqual(self.progress()["reading"], text_search.reading(
            self.store, "acme", self.settings, self.now - 2 * DAY, None))

    def test_the_recordings_of_every_pairing_of_a_computer_are_counted(self):
        self.recorded(T0, T0 + 300)
        self.store.leave(self.studio.id)
        self.now += 1
        anew = self.paired("studio")
        self.recorded(T0 + 300, T0 + 600, client=anew)
        self.assertEqual(self.numbers(clients=[self.studio.id, anew.id]),
                         {"recordings": 2, "waiting": 2})


class NothingIsTakenForNever(Reading):
    def test_a_search_that_finds_nothing_in_a_month_of_which_a_week_is_read_says_so(self):
        for day in range(30):
            shown = self.shown if day >= 23 else self.recorded
            shown(T0 + DAY * day, *([(0, "one")] if day >= 23 else []), ended=T0 + DAY * day + 300)
        month = {"start": T0, "end": T0 + 30 * DAY}
        self.assertEqual(self.places("two", **month), [])
        one = self.computer(*month.values())
        self.assertEqual(len(one["unread"]), 23)
        self.assertEqual(one["unread"][-1], (22 * DAY, 22 * DAY + 300))
        self.assertEqual(len(one["read"]), 7)
        self.assertEqual((one["read_from"], one["read_to"]), (23 * DAY, 29 * DAY + 300))


class ByChance(Reading):
    def test_the_lists_are_what_the_seconds_say(self):
        """Every second of an hour is worked out by itself: it is of the kind of the recording that
        began last, as long as that one goes on."""
        rng = random.Random(20260314)
        for number in range(60):
            studio = self.studio = self.paired(f"studio {number}")
            start, made = T0 + rng.randrange(60), []
            for _ in range(rng.randint(1, 9)):
                ends = start + rng.choice((1, 4, 30, 200, 306))
                kind = rng.choice(KINDS)
                made.append((start, ends, kind))
                begun = (self.recorded(start, ends) if kind in ("unread", "failed") else self.shown(
                    start, (0, "one"), *([(0.5, WAITS)] if kind == "in_part" else []), ended=ends))
                if kind == "failed":
                    self.give_up(begun)
                start = max(start + 1, ends + rng.choice((-20, -5, -4, 0, 1, 9, 10, 11, 60)))
            removed = [[first, first + rng.choice((3, 50, 900))]
                       for first in (T0 + rng.randrange(2000) for _ in range(rng.randint(0, 3)))]
            kinds = {second: "recorded" for begins, ends, _ in made
                     for second in range(begins, ends)}
            for (begins, ends, kind), after in zip(made, [*made[1:], (T0 + DAY, None, None)]):
                kinds.update(dict.fromkeys(range(begins, min(ends, after[0])), kind))
            with self.subTest(number=number), mock.patch.object(
                    self.store, "deletions", return_value=[
                        {"removed": {studio.id: one}} for one in removed]):
                [one] = text_search.reading(self.store, "acme", {},
                                            clients=[studio.id])["computers"]
                seconds = {name: [second for begins, ends in one[name]
                                  for second in range(begins, ends)] for name in LISTS}
                for name in LISTS:
                    self.assertEqual(seconds[name], sorted(set(seconds[name])), name)
                    self.assertTrue(all(begins < ends for begins, ends in one[name]))
                for name in KINDS:
                    self.assertLessEqual({second for second, kind in kinds.items()
                                          if kind == name}, set(seconds[name]))
                    self.assertLessEqual(set(seconds[name]), set(seconds["recorded"]))
                    for (_, ended), (begins, _) in zip(one[name], one[name][1:]):
                        between = {kinds.get(second) for second in range(ended, begins)}
                        self.assertTrue(begins - ended > 10 or between & set(KINDS),
                                        "two that lie so near are one")
                for name in ("recorded", "deleted"):
                    self.assertFalse(any(begins - ended <= 10 and name == "recorded" for
                                         (_, ended), (begins, _) in zip(one[name], one[name][1:])))
                self.assertLessEqual(set(kinds), set(seconds["recorded"]))
                self.assertEqual(sum(len(seconds[name]) for name in KINDS),
                                 len(set().union(*(seconds[name] for name in KINDS))),
                                 "no second is of two kinds")
                lost = {second for first, last in removed for second in range(first, last)}
                self.assertFalse(set(seconds["deleted"]) & set(seconds["recorded"]))
                self.assertLessEqual(lost - set(seconds["recorded"]), set(seconds["deleted"]))


class WhatTheTextIsMadeOf(Reading):
    """`asked`, against the made day of `tests/screen_text_rows.py`."""

    def setUp(self):
        super().setUp()
        self.store.close()
        self.made = screen_text_rows.make(self.root / "day.db")
        self.store = text_search.Store(self.root / "day.db", clock=lambda: self.made.now)
        self.addCleanup(self.store.close)
        self.texts = self.store.screen_text

    @staticmethod
    def at(*moment) -> int:
        return screen_text_rows.at(*moment)

    def asked(self, start: int, end: int, now=None, offset=0, **more) -> dict:
        return text_search.asked(self.store, "acme", self.settings, start, end,
                                 self.made.now if now is None else now, offset, **more)

    def pictures(self, *pairings, more: dict | None = None) -> list[dict]:
        """The pictures of these pairings that were read, in the order of time and each no longer
        than up to the next one, from what was put into the records. Those of a recording go up to
        where the next one of its pairing begins. `more` has what a test put there beside the
        day."""
        every, told = [], []
        for pairing in pairings:
            those = sorted((one for (client, _), one in {**self.made.put, **(more or {})}.items()
                            if client == pairing), key=lambda one: one["start"])
            for one, begins in zip(those, [*(one["start"] for one in those[1:]), math.inf]):
                every += [((picture["from"], picture["at"], one["name"], pairing),
                           min(picture["to"], begins), picture)
                          for picture in one["pictures"] if picture["from"] < begins]
        every.sort(key=lambda one: one[0])
        for (key, to, picture), after in zip(every, [*(one[0][0] for one in every[1:]), None]):
            to = to if after is None else min(to, after)
            if key[0] < to and picture["state"] == "read":
                told.append({"recording": [key[3], key[2]], "at": key[1], "from": key[0], "to": to,
                             "lines": len(picture["lines"])})
        return told

    def counted(self, pictures: list[dict]) -> list[dict]:
        return [{**picture, "lines": len(picture["lines"])} for picture in pictures]

    def test_it_has_what_was_asked_and_the_computers_in_the_order_of_their_identifiers(self):
        asked = self.asked(self.at(9), self.at(10), 1.5, -90)
        self.assertEqual({name: value for name, value in asked.items() if name != "computers"},
                         {"start": self.at(9), "end": self.at(10), "now": 1.5, "offset": -90})
        self.assertEqual([(one["client"], one["name"]) for one in asked["computers"]],
                         sorted([(self.made.studio, "studio"), (self.made.laptop, "laptop")]))
        self.assertEqual({tuple(sorted(one)) for one in asked["computers"]}, {tuple(sorted((
            "client", "name", "recorded", "deleted", "unread", "in_part", "failed", "pairings",
            "pictures", "around", "meetings")))})

    def test_the_pictures_are_in_their_order_and_their_stretches_do_not_overlap(self):
        start, end = self.at(9, 40) + 7, self.at(10, 20) + 3
        [studio] = self.asked(start, end, clients=[self.made.studio])["computers"]
        every = self.pictures(self.made.studio)
        self.assertEqual(self.counted(studio["pictures"]),
                         [one for one in every if one["to"] > start and one["from"] < end])
        self.assertLess(studio["pictures"][0]["from"], start, "it is not cut to what was asked")
        self.assertGreater(studio["pictures"][-1]["to"], end)
        for one, after in zip(studio["pictures"], studio["pictures"][1:]):
            self.assertLessEqual(one["to"], after["from"])
        self.assertEqual({one["recording"][0] for one in studio["pictures"]}, {self.made.studio})

    def test_around_has_those_of_the_hour_before_and_the_hour_after(self):
        for start, end in ((self.at(9, 40) + 7, self.at(10, 20) + 3), (self.at(11, 22),
                                                                       self.at(11, 25))):
            with self.subTest(start=start):
                [studio] = self.asked(start, end, clients=[self.made.studio])["computers"]
                self.assertEqual(self.counted(studio["around"]), [
                    one for one in self.pictures(self.made.studio)
                    if (one["to"] <= start and one["to"] > start - 3600)
                    or (one["from"] >= end and one["from"] < end + 3600)])
                self.assertTrue(studio["around"])

    def test_the_pairings_of_a_computer_are_together(self):
        """What the laptop recorded before it was paired anew stands under its pairing now."""
        start, end = self.at(11, 20), self.at(13, 10)
        [laptop] = self.asked(start, end, clients=[self.made.laptop,
                                                   self.made.earlier])["computers"]
        self.assertEqual((laptop["client"], laptop["name"]), (self.made.laptop, "laptop"))
        self.assertEqual({one["recording"][0] for one in laptop["pictures"]},
                         {self.made.laptop, self.made.earlier})
        self.assertEqual(self.counted(laptop["pictures"]), [
            one for one in self.pictures(self.made.laptop, self.made.earlier)
            if one["to"] > start and one["from"] < end])
        self.assertEqual(laptop["recorded"], [[start, self.at(11, 30) + 4],
                                              [self.at(13) + 2, end]])

    def test_pictures_of_two_pairings_that_were_taken_together_have_one_order(self):
        """A pairing also delivers what the one before it had left on the computer, and the clock of
        a computer can be set back in between."""
        shared, both = self.at(13) + 2, (self.made.earlier, self.made.laptop)
        self.studio = self.store.client(self.made.earlier)
        shown = [(0, "one", 5.009), (20, "two"), (50, "three"), (90, "four"), (200, "five")]
        begun = self.shown(shared, *shown, ended=shared + 250)
        more = {(begun["client"], begun["name"]): self.texts.recording(begun["client"],
                                                                       begun["name"])}
        [laptop] = self.asked(self.at(13), self.at(13, 5), clients=both)["computers"]
        told = self.counted(laptop["pictures"])
        self.assertEqual(told, [one for one in self.pictures(*both, more=more)
                                if one["to"] > self.at(13) and one["from"] < self.at(13, 5)])
        self.assertEqual({one["recording"][0] for one in told}, set(both))
        self.assertEqual([one["at"] for one in told if one["recording"][0] == self.made.earlier],
                         [shared + 5.009, *(shared + begins for begins, _ in shown[1:])])

    def test_of_the_pictures_of_two_pairings_whose_stretches_begin_together_one_is_told(self):
        """Their stretches begin together, and the one that was taken last is told. Of two that
        were taken at one moment it is that of the file that began later, whichever pairing has it,
        and of two such files that of the greater identifier."""
        both = sorted((self.made.earlier, self.made.laptop))
        hours = (self.at(hour) for hour in (15, 16, 17, 18, 19))
        for start, first, second, later, taken in (
                (next(hours), *both, 0, 303), (next(hours), *both[::-1], 0, 303),
                (next(hours), *both, 302, 302), (next(hours), *both[::-1], 302, 302),
                (next(hours), *both, 0, 302)):
            with self.subTest(first=both.index(first), later=later, taken=taken):
                self.shown(start, (0, "one"), (302, "two"), ended=start + 306,
                           client=self.store.client(first))
                self.shown(start + later, (302 - later, "three", taken - later),
                           ended=start + 600, client=self.store.client(second))
                [laptop] = self.asked(start, start + 600, clients=both)["computers"]
                self.assertEqual([(one["recording"][0], one["from"] - start, one["to"] - start,
                                   one["lines"][0]["text"]) for one in laptop["pictures"]],
                                 [(first, 0, 302, "one"), (second, 302, 600, "three")])

    def test_the_five_lists_are_those_of_the_reading(self):
        start, end = self.at(9), self.at(17, 5)
        told = {one["client"]: one for one in text_search.reading(
            self.store, "acme", {}, start, end)["computers"]}
        for one in self.asked(start, end)["computers"]:
            for name in ("recorded", "deleted", "unread", "in_part", "failed"):
                self.assertEqual(one[name], told[one["client"]][name], name)
        studio = told[self.made.studio]
        self.assertEqual(studio["deleted"], [[self.at(11, 20) + 4, self.at(11, 40) + 2]])
        self.assertEqual(studio["failed"], [[self.at(9, 30) + 2, self.at(9, 35) + 2],
                                            [self.at(14, 5) + 2, self.at(14, 10) + 2]])
        self.assertEqual(studio["unread"], [[self.at(16, 45) + 2, self.at(17) + 4]])
        self.assertEqual(studio["in_part"], [[self.at(10) + 2, self.at(11) + 2]])

    def test_the_meetings_are_those_that_overlap_the_stretch(self):
        start, end = self.at(10), self.at(11)
        made = [(self.at(8), start), (self.at(9), start + 1), (self.at(10, 10), self.at(10, 30)),
                (self.at(10, 50), self.at(12)), (end, self.at(12))]
        for client, spans in ((self.made.studio, made), (self.made.earlier, made[2:3]),
                              (self.made.laptop, made[1:2])):
            self.store.set_meetings("acme", client, 0, [
                {"start": begins, "end": ends, "sound": "0" * 64} for begins, ends in spans])
        told = {one["name"]: [(meeting["start"], meeting["end"]) for meeting in one["meetings"]]
                for one in self.asked(start, end)["computers"]}
        self.assertEqual(told, {"studio": made[1:4], "laptop": [made[1], made[2]]})
        [studio] = self.asked(start, end, clients=[self.made.studio])["computers"]
        self.assertEqual({meeting["transcript"] for meeting in studio["meetings"]},
                         {"unavailable" if engines.choose({})[1] else "waiting"})

    def test_a_meeting_of_which_the_day_before_has_the_beginning_is_told(self):
        begins, start = self.at(10) - DAY + 1, self.at(10)
        self.store.set_meetings("acme", self.made.studio, 0, [
            {"start": begins, "end": start + 60, "sound": "0" * 64}])
        [studio] = self.asked(start, start + 60, clients=[self.made.studio])["computers"]
        self.assertEqual([meeting["start"] for meeting in studio["meetings"]], [begins])

    def test_a_stretch_that_holds_nothing_has_its_computers(self):
        for one in self.asked(self.at(3), self.at(4))["computers"]:
            self.assertEqual({name: one[name] for name in one if name not in ("client", "name")},
                             {name: [] for name in (
                                 "recorded", "deleted", "unread", "in_part", "failed", "pairings",
                                 "pictures", "around", "meetings")})

    def test_the_text_of_the_stretch_begins_with_what_stood_there(self):
        """The mail until some seconds after 14:45, and then the call."""
        asked = self.asked(self.at(14, 40) + 30, self.at(15), clients=[self.made.studio])
        kept = copy.deepcopy(asked)
        rows = digest.tell(asked).split("\n")
        self.assertEqual(rows[:3], [
            "14:40:30 to 14:45:02  Mail - user@example.com",
            "  = Inbox 12 | Re: Count of the north shelves",
            "  = Two pallets of QF-20817 went out on the wrong day."])
        self.assertIn("  + Found stock", rows)
        self.assertEqual(asked, kept)

    def test_ten_minutes_have_the_title_of_their_window(self):
        """They show one window, and the hour around them has the panel and its clock."""
        asked = self.asked(self.at(15, 47), self.at(15, 57), clients=[self.made.studio])
        text = digest.tell(asked)
        self.assertEqual(text.split("\n")[0],
                         "15:47:00 to 15:57:00  Weekly planning - Call")
        self.assertNotIn("Browser", text)
        self.assertNotIn("15:5", text.split("\n", 1)[1])


class TheInventedHour(Reading):
    """The hour of `tests/text_digest_hour.py`, written into the records and asked for there."""

    def setUp(self):
        super().setUp()
        self.invented_hour()

    def told(self, begins: int, ends: int) -> str:
        return digest.tell(text_search.asked(
            self.store, "acme", {}, T0 + 60 * begins, T0 + 60 * ends, T0 + 3600.0, 0,
            [self.studio.id]))

    def test_the_hour_has_its_text_to_the_character(self):
        self.assertEqual(self.told(0, 60), hour.text("whole"))

    def test_ten_minutes_of_it_are_told_without_the_panel_and_its_clock(self):
        for begins, ends, rows, title in ((0, 10, 43, "north-shelves-count.md - Notes"),
                                          (14, 24, 117, "Mail - user@example.com"),
                                          (40, 50, 10, "Weekly planning - Call")):
            with self.subTest(begins=begins):
                text = self.told(begins, ends)
                self.assertEqual(len(text.split("\n")), rows)
                self.assertIn(f"  {title}\n", text)
                self.assertNotIn("Sat 14 Mar", text)


if __name__ == "__main__":
    unittest.main()
