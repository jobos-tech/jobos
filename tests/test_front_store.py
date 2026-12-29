"""The log of the windows in the server's records (`jobos.server.front`): how a stretch is taken,
what is given of a time, and what a deletion takes out."""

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
from jobos.server import deletion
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
        self.assertEqual(tuple(row)[3:], SHEET)
        self.assertEqual((left_out["client"], *tuple(left_out)[3:]), (self.client.id, *OUT))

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

    def test_a_stretch_takes_the_place_of_all_that_was_kept_of_its_time(self):
        """Also of the time before its first window, of which nobody knows what was in front."""
        self.take(self.log((0, SHEET), (100, MAIL), (200, NOTES)))
        self.take(self.log((150, NOTES), start=100, end=200))
        self.assertEqual(self.kept(), [(0, 100, S), (150, 200, N), (200, 300, N)])
        self.take(self.log())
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

    def test_a_stretch_reaches_no_further_than_a_recording_of_its_period_can(self):
        """A computer that slept over the end of its file writes in it once more when it wakes.
        Nobody had the window in front for these hours."""
        reach = P + ring.LATE_SECONDS
        self.take(self.log((400, NOTES), start=400, end=500))
        self.take(self.log((100, SHEET), (reach + 5, MAIL), start=60, end=9 * 3600))
        self.assertEqual(self.kept(), [(100, reach, S), (400, 500, N)])
        self.take(self.log((0, SHEET), end=reach))
        self.assertEqual(self.kept()[0], (0, reach, S))
        self.take(self.log((reach - 1, MAIL), start=reach - 1, end=400))
        self.assertEqual(self.kept(), [(0, reach - 1, S), (reach - 1, 400, M), (400, 500, N)])

    def test_the_log_of_another_computer_is_not_touched(self):
        other = self.paired("desk")
        self.take(self.log((0, SHEET)), client=other)
        self.take(self.log((100, MAIL), start=100, end=200))
        self.assertEqual((self.kept(other), self.kept()), ([(0, 300, S)], [(100, 200, M)]))
        self.take(self.log())
        self.assertEqual(self.kept(other), [(0, 300, S)])

    def test_where_the_records_fail_nothing_of_the_request_is_kept(self):
        self.take(self.log((0, SHEET)))
        broken = self.log((300, (object(), "Mail", M)), start=300, end=600)
        with self.assertRaises(sqlite3.Error):
            self.take(self.log((0, NOTES)), broken)
        self.assertEqual(self.kept(), [(0, 300, S)])

    def test_whatever_is_taken_and_taken_out_each_second_has_what_was_said_of_it_last(self):
        """Held against a list with an entry for each second, over many random stretches."""
        rng = random.Random(7)
        windows = [SHEET, MAIL, NOTES, OUT]
        for _ in range(4):
            seconds: list = [None] * 1500
            self.take(*(self.log(start=start, end=start + 300) for start in range(0, 1800, 300)))
            for _ in range(40):
                first = rng.randrange(1200)
                last = min(first + rng.randrange(1, 300), (first // P + 1) * P)
                rows = [(rng.randrange(first, last), rng.choice(windows))
                        for _ in range(rng.randrange(5))]
                seconds[first:last] = [None] * (last - first)
                if rng.random() < 0.3:
                    with self.store.transaction() as db:
                        self.store.front.take_out(db, self.client.id, T0 + first, T0 + last)
                    continue
                self.take(self.log(*rows, start=first, end=last))
                for at, window in rows:
                    seconds[at:last] = [window] * (last - at)
            found: list = [None] * 1500
            kept = self.store._all("SELECT * FROM front ORDER BY start")
            for row in kept:
                begins, ends = int(row["start"] - T0), int(row["until"] - T0)
                self.assertLess(begins, ends)
                self.assertEqual(found[begins:ends], [None] * (ends - begins), "two at one time")
                found[begins:ends] = [tuple(row)[3:]] * (ends - begins)
            self.assertEqual(found, seconds)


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

    def test_a_window_that_came_as_early_as_one_can_is_found_from_its_last_moment(self):
        reach = P + ring.LATE_SECONDS
        self.take(self.log((0, SHEET), end=reach))
        self.assertEqual(self.between(reach - 0.5, reach + 60, self.client),
                         [(reach - 0.5, reach, S, False)])


class Deleting(front_case.Case):
    def test_a_deletion_takes_the_rows_of_its_stretch_and_cuts_those_that_reach_out_of_it(self):
        """Where the server has no recording of that time as well."""
        self.take(self.log((0, SHEET), (100, MAIL), (150, NOTES), (200, SHEET)))
        self.assertIsNone(self.delete(T0 + 90, T0 + 220)["removed"])
        self.assertEqual(self.kept(), [(0, 90, S), (220, 300, S)])
        self.delete(T0 + 20, T0 + 30)
        self.assertEqual(self.kept(), [(0, 20, S), (30, 90, S), (220, 300, S)])

    def test_the_windows_go_that_were_in_front_in_the_time_of_a_removed_recording(self):
        """A recording holds the second in which it ended, and one of which nobody said when it
        ended can reach ten seconds past its period."""
        for ended, reach in ((T0 + 250, 251), (None, P + ring.LATE_SECONDS + 1)):
            for track in (ring.VIDEO, ring.AUDIO):
                with self.subTest(ended=ended, track=track):
                    client = self.paired(f"computer {ended} {track}")
                    self.deliver(client, T0 + 20, ended, track)
                    self.take(self.log((0, SHEET), (15, MAIL)),
                              self.log((300, NOTES), start=300, end=600), client=client)
                    self.delete(T0 + 100, T0 + 110, clients=[client.id])
                    after = [(max(reach, 300), 600, N)]
                    self.assertEqual(self.kept(client), [
                        (0, 15, S), (15, 20, M), *([(reach, 300, M)] if reach < 300 else []),
                        *after])

    def test_only_the_computers_that_a_deletion_covers_lose_their_windows(self):
        """A computer whose recordings go does not cost another one more than the stretch itself."""
        other = self.paired("desk")
        self.store.add_job("globex", "Globex")
        elsewhere = self.paired("tablet", job="globex")
        everyone = (self.client, other, elsewhere)
        for client in everyone:
            self.take(self.log((0, SHEET)), client=client)
        self.deliver(self.client, T0, T0 + 299)
        self.delete(T0 + 100, T0 + 200, clients=[other.id])
        whole, cut = [(0, 300, S)], [(0, 100, S), (200, 300, S)]
        self.assertEqual([self.kept(client) for client in everyone], [whole, cut, whole])
        self.delete(T0 + 50, T0 + 60)
        self.assertEqual([self.kept(client) for client in everyone],
                         [[], [(0, 50, S), (60, 100, S), (200, 300, S)], whole])

    def test_a_computer_takes_out_what_its_own_pairing_noted(self):
        other = self.paired("desk")
        for client in (self.client, other):
            self.take(self.log((0, SHEET)), client=client)
        self.asks(self.client, T0 + 100, T0 + 200)
        self.assertEqual((self.kept(), self.kept(other)),
                         ([(0, 100, S), (200, 300, S)], [(0, 300, S)]))

    def test_a_deletion_that_is_only_shown_or_is_refused_takes_nothing(self):
        self.take(self.log((0, SHEET)))
        self.deliver(self.client, T0, T0 + 299)
        self.plan(T0 + 100, T0 + 200)
        with self.assertRaises(deletion.DeletionError) as refused:
            self.deletions.by_owner("acme", {"from": T0 + 100, "to": T0 + 200,
                                             "within": {"from": T0 + 100, "to": T0 + 200}})
        self.assertEqual(refused.exception.code, "changed")
        self.assertEqual(self.kept(), [(0, 300, S)])

    def test_no_title_of_a_deleted_time_can_be_read_in_the_files_of_the_records(self):
        """Also where rows beside it were cut, taken out or taken anew before: SQLite moves what is
        left of a page to another one then."""
        rng = random.Random(3)
        spoken = {}

        def noted(period: int) -> None:
            rows = []
            for at in sorted(rng.sample(range(P), 8)):
                title = f"zq{len(spoken):05d}" + " word" * rng.randrange(40)
                spoken[title[:7]] = title
                rows.append((period * P + at, ("editor", "Text Editor", title)))
            self.take(self.log(*rows, start=period * P, end=(period + 1) * P))

        for period in range(60):
            noted(period)
        for _ in range(6):
            noted(rng.randrange(60))
            first = rng.randrange(59 * P)
            self.delete(T0 + first, T0 + first + rng.choice((40, 700, 2500)))
        kept = {title[:7] for _, _, title in self.kept()}
        written = b"".join(path.read_bytes() for path in self.data.glob("server.db*"))
        self.assertGreater(len(spoken) - len(kept), 100)
        self.assertEqual([one for one in spoken if (one.encode() in written) != (one in kept)], [])


class TheRecordsForm(unittest.TestCase):
    """The table is new, and the number of the records' form with it: an older JobOS would leave the
    titles of a time that it deletes."""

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

    def layout(self, path: Path) -> list:
        """The columns of the table in a file, what they refer to, and its indexes."""
        with contextlib.closing(sqlite3.connect(path)) as raw:
            return [raw.execute("PRAGMA table_info(front)").fetchall(),
                    raw.execute("PRAGMA foreign_key_list(front)").fetchall(),
                    sorted((name, raw.execute(f"PRAGMA index_info({name})").fetchall())
                           for _, name, *_ in raw.execute("PRAGMA index_list(front)"))]

    def test_a_file_of_each_earlier_form_gets_the_table_of_a_new_one(self):
        new = self.path / "new.db"
        Store(new).close()
        columns, refers, indexes = wanted = self.layout(new)
        self.assertEqual([column[1:4] for column in columns], [
            ("client", "TEXT", 1), ("start", "REAL", 1), ("until", "REAL", 1), ("app", "TEXT", 0),
            ("name", "TEXT", 0), ("title", "TEXT", 0)])
        self.assertEqual([one[2:5] for one in refers], [("clients", "client", "id")])
        self.assertIn("front_by_start", [name for name, _ in indexes])
        for number in range(1, store_module.SCHEMA):
            with self.subTest(form=number):
                path = self.of_form(number)
                Store(path).close()
                self.assertEqual(self.layout(path), wanted)

    def test_a_jobos_that_knows_no_log_refuses_the_file(self):
        path = self.path / "new.db"
        Store(path).close()
        with mock.patch.object(store_module, "SCHEMA", 15), \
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
