"""The log of the windows in the server's records (`jobos.server.front`): how a stretch is taken and
what is given of a time. How it goes away again is in `tests/test_front_deletion.py`."""

import ast
import contextlib
import inspect
import random
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos import ring
from jobos.server import front
from jobos.server import store as store_module
from jobos.server.store import Store, StoreError
from tests import front_case
from tests.care_records_case import P, T0
from tests.front_case import MAIL, NOTES, OUT, SHEET
from tests.test_server_arrivals import SCHEMA_2
from tests.test_server_store import SCHEMA_1

S, M, N = (window[2] for window in (SHEET, MAIL, NOTES))


class Taking(front_case.Case):
    def test_each_window_is_in_front_until_the_next_one_and_the_last_one_to_the_end(self):
        self.take(self.log((0, SHEET), (130.4, OUT), (191, MAIL), end=300.2))
        self.assertEqual([(round(start, 3), round(end, 3), title)
                          for start, end, title in self.kept()],
                         [(0, 130.4, S), (130.4, 191, None), (191, 300.2, M)])
        [row, left_out, _] = self.store._all("SELECT * FROM front ORDER BY start")
        self.assertEqual(tuple(row)[3:], (*SHEET, T0))
        self.assertEqual((left_out["client"], *tuple(left_out)[3:]), (self.client.id, *OUT, T0))

    def test_the_same_stretches_twice_change_nothing(self):
        first = self.log((0, SHEET), (130, MAIL), end=302)
        second = self.log((300, MAIL), (420, NOTES), start=300, end=601)
        self.take(first, second)
        once = self.kept()
        self.assertEqual(once, [(0, 130, S), (130, 300, M), (300, 420, M), (420, 601, N)])
        self.take(first, second)
        self.assertEqual(self.kept(), once)
        self.take(second)
        self.assertEqual(self.kept(), once)

    def test_a_file_that_was_sent_while_it_was_written_has_what_it_says_at_last(self):
        """A computer sends those as well that somebody can still be writing, where it is asked for
        the last minutes (`jobos.client.run.send_windows`)."""
        self.take(self.log((0, SHEET), end=100), self.log((98, MAIL), start=98, end=101))
        self.assertEqual(self.kept(), [(0, 98, S), (98, 101, M)])
        self.take(self.log((0, SHEET), end=99.6))
        self.take(self.log((98, MAIL), (150, NOTES), start=98))
        self.assertEqual(self.kept(), [(0, 98, S), (98, 150, M), (150, 300, N)])

    def test_a_stretch_takes_the_place_of_all_that_was_kept_of_its_time(self):
        """Also of the time before its first window, of which nobody knows what was in front."""
        self.take(self.log((0, SHEET), (100, MAIL), (200, NOTES)))
        self.take(self.log((150, NOTES), start=100, end=200))
        self.assertEqual(self.kept(), [(0, 100, S), (150, 200, N), (200, 300, N)])
        self.take(self.log(start=100, end=200), self.log())
        self.assertEqual(self.kept(), [])

    def test_a_window_that_reaches_out_of_a_stretch_is_cut_at_its_edges(self):
        self.take(self.log((0, SHEET)))
        self.take(self.log((250, MAIL), start=250, end=305))
        self.assertEqual(self.kept(), [(0, 250, S), (250, 305, M)])
        self.take(self.log((100, NOTES), start=100, end=150.5))
        self.assertEqual(self.kept(), [(0, 100, S), (100, 150.5, N), (150.5, 250, S),
                                       (250, 305, M)])

    def test_of_the_seconds_that_two_stretches_share_the_one_that_was_begun_later_tells(self):
        """Whichever of them comes first in the request."""
        first = self.log((0, SHEET), end=303)
        second = self.log((300, MAIL), start=300, end=600)
        for order in ((first, second), (second, first)):
            with self.subTest(first=order[0] is first):
                self.take(self.log(end=300), self.log(start=300, end=600))
                self.take(*order)
                self.assertEqual(self.kept(), [(0, 300, S), (300, 600, M)])

    def test_also_where_the_earlier_one_comes_later_or_a_second_time(self):
        """The later one counts from its beginning on, before its first window as well, of which
        nobody knows what was in front. And it does so where a part of it was deleted since."""
        first = self.log((0, SHEET), end=309)
        for came, window, title in ((300, MAIL, M), (304, OUT, None)):
            second = self.log((came, window), start=300, end=600)
            for number, order in enumerate(((first, second), (second, first),
                                            (first, second, first))):
                with self.subTest(came=came, order=number):
                    client = self.paired(f"computer {came} {number}")
                    for stretch in order:
                        self.take(stretch, client=client)
                    self.assertEqual(self.kept(client), [(0, 300, S), (came, 600, title)])
            with self.store.transaction() as db:
                self.store.front.take_out(db, client.id, T0 + 305, T0 + 306)
            self.take(first, client=client)
            self.assertEqual(self.kept(client),
                             [(0, 300, S), (came, 305, title), (306, 600, title)])

    def test_what_is_kept_is_the_same_in_whatever_order_files_come(self):
        """Each second has what the last begun file says of it that goes over it."""
        rng = random.Random(4)
        for number in range(60):
            begun = rng.sample(range(0, 600, 5), 7)
            made = [self.log(*((start + at, rng.choice((SHEET, MAIL, NOTES, OUT)))
                               for at in [rng.choice((0, 3)), *sorted(rng.sample(range(4, 90), 3))]
                               ), start=start, end=start + rng.choice((20, 100, 307)))
                    for start in begun]
            wanted = {}
            for stretch in sorted(made, key=lambda one: one.first):
                for second in range(int(stretch.first - T0), int(stretch.last - T0)):
                    there = [window for at, *window in stretch.rows if at <= T0 + second]
                    wanted[second] = there[-1][2] if there else "nothing"
            for order in range(3):
                rng.shuffle(made)
                client = self.paired(f"computer {number} {order}")
                for stretch in made:
                    self.take(stretch, client=client)
                found = {second: title for begins, ends, title in self.kept(client)
                         for second in range(int(begins), int(ends))}
                with self.subTest(files=made):
                    self.assertEqual(found, {second: title for second, title in wanted.items()
                                             if title != "nothing"})

    def test_a_window_for_which_no_time_is_left_is_not_kept(self):
        """One that another took the place of in the same moment, one that came as the log ended,
        and what lies before the beginning of the stretch."""
        self.take(self.log((-20, NOTES), (-5, SHEET), (40, NOTES), (40, MAIL), (300, NOTES),
                           (300.004, SHEET)))
        self.assertEqual(self.kept(), [(0, 40, S), (40, 300, M)])

    def test_where_the_clock_was_set_back_the_window_that_was_noted_later_tells(self):
        self.take(self.log((0, SHEET), (60, MAIL), (58, NOTES), (120, OUT)))
        self.assertEqual(self.kept(), [(0, 58, S), (58, 120, N), (120, 300, None)])
        self.take(self.log((10, SHEET), (60, MAIL), (10, NOTES)))
        self.assertEqual(self.kept(), [(10, 300, N)])

    def test_a_file_that_was_begun_right_before_its_period_is_kept_whole(self):
        """The clock by which a program names its file can be a moment behind the one by which it
        sees that a period is over. And a program can begin its files by a clock of its own."""
        self.take(self.log((0, SHEET), end=299),
                  self.log((299, SHEET), (450, MAIL), start=299, end=600.5),
                  self.log((750, NOTES), start=750, end=1050))
        self.assertEqual(self.kept(), [(0, 299, S), (299, 450, S), (450, 600.5, M),
                                       (750, 1050, N)])

    def test_a_stretch_is_no_longer_than_a_recording_can_be(self):
        """A computer that slept over the end of its file writes in it once more when it wakes.
        Nobody had the window in front for these hours."""
        reach = P + ring.LATE_SECONDS
        self.take(self.log((400, NOTES), start=400, end=500))
        self.take(self.log((0, SHEET), (reach + 5, MAIL), end=9 * 3600))
        self.assertEqual(self.kept(), [(0, reach, S), (400, 500, N)])
        self.take(self.log((0, SHEET), end=reach))
        self.assertEqual(self.kept()[0], (0, reach, S))
        self.take(self.log((reach - 1, MAIL), start=reach - 1, end=400))
        self.assertEqual(self.kept(), [(0, reach - 1, S), (reach - 1, 400, M), (400, 500, N)])

    def test_300_characters_are_kept_of_each_text(self):
        for length in (299, 300, 301, 400):
            window = tuple(letter * length for letter in "abc")
            self.take(self.log((0, window)))
            self.assertEqual([(row["app"], row["name"], row["title"]) for row in
                              self.store._all("SELECT * FROM front")],
                             [tuple(text[:300] for text in window)])
        self.take(self.log((0, ("a", "", None))))
        [row] = self.store._all("SELECT * FROM front")
        self.assertEqual((row["app"], row["name"], row["title"]), ("a", "", None))

    def test_the_log_of_another_computer_is_not_touched(self):
        other = self.paired("desk")
        self.take(self.log((0, SHEET)), client=other)
        self.take(self.log((100, MAIL), start=100, end=200))
        self.assertEqual((self.kept(other), self.kept()), ([(0, 300, S)], [(100, 200, M)]))
        self.take(self.log())
        self.assertEqual(self.kept(other), [(0, 300, S)])

    def test_where_the_records_fail_nothing_of_the_request_is_kept(self):
        self.take(self.log((0, SHEET)))
        self.store._connection.execute(
            "CREATE TEMP TRIGGER fails BEFORE INSERT ON main.front WHEN NEW.start >= "
            f"{T0 + 300} BEGIN SELECT RAISE(ABORT, 'the disk is full'); END")
        with self.assertRaises(sqlite3.Error):
            self.take(self.log((0, NOTES)), self.log((300, MAIL), start=300, end=600))
        self.assertEqual(self.kept(), [(0, 300, S)])

    def test_whatever_is_taken_and_taken_out_each_second_has_what_was_said_of_it_last(self):
        """Held against a list with an entry for each second, over many random stretches. Of a
        second that a later begun one goes over nothing is said by an earlier one."""
        rng = random.Random(7)
        windows = [SHEET, MAIL, NOTES, OUT]
        for number in range(4):
            client, seconds = self.paired(f"computer {number}"), [None] * 1500
            for _ in range(40):
                first = rng.randrange(1200)
                last = min(first + rng.randrange(1, 300), (first // P + 1) * P)
                rows = [(rng.randrange(first, last), rng.choice(windows))
                        for _ in range(rng.randrange(5))]
                if rng.random() < 0.3:
                    seconds[first:last] = [None] * (last - first)
                    with self.store.transaction() as db:
                        self.store.front.take_out(db, client.id, T0 + first, T0 + last)
                    continue
                self.take(self.log(*rows, start=first, end=last), client=client)
                until = {begun: second + 1 for second, one in enumerate(seconds) if one
                         for *_, begun in [one] if first < begun < last}
                for second in range(first, last):
                    if not any(begun <= second < ends for begun, ends in until.items()):
                        said = [window for at, window in rows if at <= second]
                        seconds[second] = (*said[-1], first) if said else None
            found: list = [None] * 1500
            for row in self.store._all("SELECT * FROM front WHERE client = ?", (client.id,)):
                begins, ends = int(row["start"] - T0), int(row["until"] - T0)
                self.assertLess(begins, ends)
                self.assertEqual(found[begins:ends], [None] * (ends - begins), "two at one time")
                found[begins:ends] = [(*tuple(row)[3:6], row["begun"] - T0)] * (ends - begins)
            self.assertEqual(found, seconds)


class Untouched(front_case.Case):
    """The times in which nobody touched a key or the mouse, which a stretch has beside its
    windows."""

    def test_they_are_kept_beside_the_windows(self):
        self.take(self.log((0, SHEET), (100, MAIL), untouched=[(20.5, 130), (150, 300)]))
        self.assertEqual(self.untouched(), [(20.5, 130), (150, 300)])
        self.assertEqual(self.kept(), [(0, 100, S), (100, 300, M)])

    def test_the_same_stretches_twice_change_nothing(self):
        first = self.log((0, SHEET), end=309, untouched=[(200, 309)])
        second = self.log((300, SHEET), start=300, end=600, untouched=[(240, 420)])
        for order in ((first, second), (second, first), (first, second, first, second)):
            client = self.paired(f"computer {len(order)} {order[0] is first}")
            for stretch in order:
                self.take(stretch, client=client)
            self.assertEqual(self.untouched(-9999, 9999, client), [(200, 420)])

    def test_one_that_goes_on_in_the_next_file_is_one_and_two_of_two_files_are_two(self):
        self.take(self.log((0, SHEET), untouched=[(100, 300)]),
                  self.log((301, SHEET), start=301, end=600, untouched=[(241, 420)]),
                  self.log((600, SHEET), start=600, end=900, untouched=[(540, 700)]))
        self.assertEqual(self.untouched(), [(100, 420), (540, 700)])

    def test_in_the_rest_of_its_file_somebody_touched_the_computer(self):
        """Of a computer that does not say it nobody knows, and there is neither."""
        for untouched, touched in (([(20.5, 130), (150, 300)], [(0, 20.5), (130, 150)]),
                                   ([], [(0, 300)]), ([(-60, 300)], []), (None, [])):
            client = self.paired(f"computer {untouched}")
            with self.subTest(untouched=untouched):
                self.take(self.log((0, SHEET), untouched=untouched), client=client)
                self.assertEqual(self.untouched(0, 900, client, touched=True), touched)
                self.assertEqual(self.untouched(10, 140, client, touched=True),
                                 [(max(10, since), min(140, until)) for since, until in touched
                                  if since < 140])

    def test_what_is_known_later_counts_for_the_last_minute_of_a_file(self):
        """A file ends, or is sent, before the minute is over after which a computer says it."""
        self.take(self.log((0, SHEET), end=309, untouched=[]),
                  self.log((301, SHEET), start=301, end=600, untouched=[(270, 400)]))
        self.assertEqual(self.untouched(touched=True), [(0, 270), (400, 600)])
        client = self.paired("laptop")
        for end, untouched in ((100, []), (200, [(60, 200)])):
            self.take(self.log((0, SHEET), end=end, untouched=untouched), client=client)
        self.assertEqual(self.untouched(0, 300, client, touched=True), [(0, 60)])

    def test_a_time_begins_no_earlier_than_a_minute_before_its_file_and_ends_with_it(self):
        """What a computer says of more than that is of no file, or it slept."""
        self.take(self.log((600, SHEET), start=600, end=700, untouched=[(0, 800)]))
        self.assertEqual(self.untouched(), [(540, 700)])
        self.take(self.log((900, SHEET), start=900, end=9000, untouched=[(900, 9000)]))
        self.assertEqual(self.untouched(800), [(900, 900 + front.REACH)])

    def test_it_is_given_for_a_time_and_cut_at_its_ends(self):
        self.take(self.log((0, SHEET), end=309, untouched=[(-60, 309)]))
        self.assertEqual(self.untouched(10, 20), [(10, 20)])
        self.assertEqual(self.untouched(308, 400), [(308, 309)])
        self.assertEqual((self.untouched(309, 400), self.untouched(-90, -60)), ([], []))

    def test_each_pairing_has_its_own_and_those_of_one_computer_are_put_together(self):
        other, third = self.paired("desk"), self.paired("tablet")
        self.take(self.log((0, SHEET), untouched=[(0, 100), (200, 250)]))
        self.take(self.log((0, SHEET), untouched=[(50, 220)]), client=other)
        self.assertEqual(self.untouched(0, 300, third), [])
        self.take(self.log((0, SHEET), untouched=[(210, 215)]), client=third)
        self.assertEqual(self.untouched(), [(0, 100), (200, 250)])
        self.assertEqual(self.untouched(0, 300, self.client, other, third), [(0, 250)])


class Without(unittest.TestCase):
    def test_it_is_what_is_left_of_a_time_in_its_order(self):
        """Held against the single seconds, whatever the spans are and however they lie."""
        rng = random.Random(5)
        for _ in range(2000):
            first, last = sorted(rng.sample(range(5, 15), 2))
            spans = [(begins, begins + rng.randrange(6))
                     for begins in (rng.randrange(20) for _ in range(rng.randrange(5)))]
            left = front.without(first, last, iter(spans))
            seconds = [second for begins, ends in left for second in range(begins, ends)]
            with self.subTest(first=first, last=last, spans=spans, left=left):
                self.assertEqual(seconds, [second for second in range(first, last) if not any(
                    begins <= second < ends for begins, ends in spans)])
                self.assertTrue(all(begins < ends for begins, ends in left))


class During(unittest.TestCase):
    def test_it_finds_what_going_through_all_of_them_finds(self):
        """Windows that follow each other, with and without a time between them."""
        rng = random.Random(3)
        for _ in range(1500):
            ends = sorted(rng.choices(range(20), k=2 * rng.randrange(6)))
            windows = [{"start": start, "until": until}
                       for start, until in zip(ends[::2], ends[1::2]) if start < until]
            first, last = sorted(rng.sample(range(-1, 21), 2))
            with self.subTest(windows=windows, first=first, last=last):
                wanted = [one for one in windows if one["start"] < last and first < one["until"]]
                self.assertEqual(front.during(windows, first, last), wanted)
                self.assertEqual(front.cut(windows, first, last), [
                    {"start": max(first, one["start"]), "until": min(last, one["until"])}
                    for one in wanted])


class Joined(unittest.TestCase):
    def window(self, start: float, until: float, name: str | None, title: str = "") -> dict:
        return {"client": "c_1", "start": start, "until": until, "name": name, "title": title}

    def test_it_goes_by_the_keys_that_are_named_and_changes_nothing_that_it_is_given(self):
        given = [self.window(0, 10, "Mail", "one"), self.window(10, 20, "Mail", "two"),
                 self.window(20, 30, None), self.window(35, 40, None), self.window(40, 50, "Mail")]
        before = [dict(window) for window in given]
        self.assertEqual(front.joined(iter(given), "name"), [
            self.window(0, 20, "Mail", "one"), self.window(20, 40, None),
            self.window(40, 50, "Mail")])
        self.assertEqual(front.joined(given, "name", "title"),
                         [*given[:2], self.window(20, 40, None), given[4]])
        self.assertEqual(given, before)


class Between(front_case.Case):
    def between(self, start: float, end: float, *clients) -> list[tuple]:
        return [(one["start"] - T0, one["until"] - T0, one["title"], one["left_out"])
                for one in self.store.front.between([client.id for client in clients],
                                                    T0 + start, T0 + end)]

    def test_it_gives_the_windows_of_a_time_cut_at_its_ends(self):
        self.take(self.log((0, SHEET), (100, MAIL), (200, OUT)))
        self.assertEqual(self.between(50, 250.5, self.client), [
            (50, 100, S, False), (100, 200, M, False), (200, 250.5, None, True)])
        self.assertEqual(self.between(120, 130, self.client), [(120, 130, M, False)])

    def test_a_window_that_only_touches_the_time_is_not_in_it(self):
        self.take(self.log((0, SHEET), (100, MAIL), (200, NOTES)))
        self.assertEqual(self.between(100, 200, self.client), [(100, 200, M, False)])
        self.assertEqual(self.between(300, 400, self.client), [])

    def test_each_one_says_whose_it_is_and_one_that_was_left_out_has_no_name(self):
        self.take(self.log((0, SHEET), (100, OUT)))
        shown, left_out = self.store.front.between([self.client.id], T0, T0 + 300)
        self.assertEqual(shown, {
            "client": self.client.id, "start": T0, "until": T0 + 100, "app": "calc",
            "name": "LibreOffice Calc", "title": S, "left_out": False})
        self.assertEqual(left_out, {
            "client": self.client.id, "start": T0 + 100, "until": T0 + 300, "app": None,
            "name": None, "title": None, "left_out": True})

    def test_it_gives_those_of_the_pairings_that_are_asked_for_in_the_order_of_time(self):
        other, third = self.paired("desk"), self.paired("tablet")
        self.take(self.log((0, SHEET), (200, NOTES)))
        self.take(self.log((100, MAIL)), client=other)
        self.take(self.log((0, OUT)), client=third)
        self.assertEqual([title for _, _, title, _ in self.between(0, 300, self.client, other)],
                         [S, M, N])
        self.assertEqual(self.between(0, 300, other), [(100, 300, M, False)])
        self.assertEqual(self.between(0, 300), [])

    def test_a_window_that_goes_on_in_the_next_file_is_one(self):
        """The log goes into a new file with every period, and each begins with the window that is
        in front."""
        self.take(self.log((0, SHEET), (100, MAIL)), self.log((300, MAIL), start=300, end=600),
                  self.log((600, MAIL), (700, OUT), start=600, end=900),
                  self.log((900, OUT), (950, SHEET), start=900, end=1200))
        self.assertEqual(self.between(0, 1200, self.client), [
            (0, 100, S, False), (100, 700, M, False), (700, 950, None, True),
            (950, 1200, S, False)])
        self.assertEqual(self.between(200, 800, self.client),
                         [(200, 700, M, False), (700, 800, None, True)])

    def test_it_is_one_over_the_moments_between_two_files_and_no_longer_time(self):
        """A file ends with its last write, so a second or two can be in none. Two recordings with
        no more than ten seconds between them are one as well."""
        for ends, windows in ((299.2, [(0, 599, S, False)]),
                              (291, [(0, 599, S, False)]),
                              (290.9, [(0, 290.9, S, False), (301, 599, S, False)])):
            with self.subTest(ends=ends):
                self.take(self.log(end=300), self.log(start=300, end=600))     # which had none
                self.take(self.log((0, SHEET), end=ends),
                          self.log((301, SHEET), start=301, end=599))
                self.assertEqual([(round(start, 3), round(until, 3), *more) for start, until, *more
                                  in self.between(0, 600, self.client)], windows)

    def test_windows_that_differ_in_anything_are_two(self):
        app, name, title = SHEET
        for other in (("calc2", name, title), (app, "Calc", title), (app, name, "south.ods"),
                      (app, name, ""), (app, name, None), OUT):
            with self.subTest(other=other):
                self.take(self.log((0, SHEET), (100, other), (200, SHEET)))
                self.assertEqual([(start, until) for start, until, *_ in
                                  self.between(0, 300, self.client)],
                                 [(0, 100), (100, 200), (200, 300)])

    def test_the_windows_of_two_computers_are_joined_each_for_itself(self):
        other = self.paired("desk")
        self.take(self.log((0, SHEET)), self.log((300, SHEET), start=300, end=600))
        self.take(self.log((10, SHEET), start=10), self.log((300, MAIL), start=300, end=600),
                  client=other)
        self.assertEqual(self.between(0, 600, self.client, other),
                         [(0, 600, S, False), (10, 300, S, False), (300, 600, M, False)])

    def test_a_window_that_came_as_early_as_one_can_is_found_from_its_last_moment(self):
        reach = P + ring.LATE_SECONDS
        self.take(self.log((0, SHEET), end=reach))
        self.assertEqual(self.between(reach - 0.5, reach + 60, self.client),
                         [(reach - 0.5, reach, S, False)])


class TheRecordsForm(unittest.TestCase):
    """The two tables came one after the other, and a number of the records' form with each: an
    older JobOS would leave what they have of a time that it deletes."""

    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def of_form(self, number: int) -> Path:
        """A file as a JobOS whose records had this number left it."""
        path = self.path / f"form-{number}.db"
        with contextlib.closing(sqlite3.connect(path)) as raw, raw:
            raw.executescript(SCHEMA_1 if number == 1 else SCHEMA_2)
            for step in range(3, number + 1):
                for statement in store_module._STEPS[step]:
                    raw.execute(statement)
            raw.execute("UPDATE meta SET value = ? WHERE key = 'schema'", (str(number),))
        return path

    def layout(self, path: Path, table: str = "front") -> list:
        """The columns of a table in a file, what they refer to, and its indexes."""
        with contextlib.closing(sqlite3.connect(path)) as raw:
            return [raw.execute(f"PRAGMA table_info({table})").fetchall(),
                    raw.execute(f"PRAGMA foreign_key_list({table})").fetchall(),
                    sorted((name, raw.execute(f"PRAGMA index_info({name})").fetchall())
                           for _, name, *_ in raw.execute(f"PRAGMA index_list({table})"))]

    def test_a_file_of_each_earlier_form_gets_the_table_of_a_new_one(self):
        new = self.path / "new.db"
        Store(new).close()
        columns, refers, indexes = wanted = self.layout(new)
        self.assertEqual([column[1:4] for column in columns], [
            ("client", "TEXT", 1), ("start", "REAL", 1), ("until", "REAL", 1), ("app", "TEXT", 0),
            ("name", "TEXT", 0), ("title", "TEXT", 0), ("begun", "REAL", 1)])
        self.assertEqual([one[2:5] for one in refers], [("clients", "client", "id")])
        self.assertIn("front_by_start", [name for name, _ in indexes])
        columns, refers, indexes = beside = self.layout(new, "touches")
        self.assertEqual([column[1:4] for column in columns], [
            ("client", "TEXT", 1), ("nobody", "INTEGER", 1), ("start", "REAL", 1),
            ("until", "REAL", 1)])
        self.assertEqual([one[2:5] for one in refers], [("clients", "client", "id")])
        self.assertIn("touches_by_start", [name for name, _ in indexes])
        for number in range(1, store_module.SCHEMA):
            with self.subTest(form=number):
                path = self.of_form(number)
                Store(path).close()
                self.assertEqual(self.layout(path), wanted)
                self.assertEqual(self.layout(path, "touches"), beside)

    def test_a_jobos_that_knows_no_log_refuses_the_file(self):
        path = self.path / "new.db"
        Store(path).close()
        for number, knows in ((15, "no log"), (17, "none of the times without a key")):
            with self.subTest(knows), mock.patch.object(store_module, "SCHEMA", number), \
                    self.assertRaises(StoreError) as refused:
                Store(path)
            self.assertEqual(refused.exception.code, "schema")

    def test_each_step_has_a_number_of_its_own_and_the_form_is_that_of_the_last(self):
        """The source is read, because of two steps that are written under one number the table has
        the second alone."""
        [steps] = [node.value for node in ast.parse(inspect.getsource(store_module)).body
                   if isinstance(node, ast.Assign) and ast.unparse(node.targets[0]) == "_STEPS"]
        self.assertEqual([key.value for key in steps.keys],
                         list(range(2, store_module.SCHEMA + 1)))


if __name__ == "__main__":
    unittest.main()
