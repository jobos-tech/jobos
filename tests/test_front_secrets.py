"""What is secret in the title of a window: it goes before the title is kept, as it goes from the
words on the screens (`jobos.server.scrub`), and from the titles that were kept before
(`screen_text.Texts.renew`)."""

import random
import unittest

from jobos.server import front, screen_text
from tests import front_case
from tests import secret_examples as made
from tests.care_records_case import P, T0
from tests.front_case import MAIL, OUT, SHEET
from tests.test_text_renewed import KEY, by_an_older_jobos
from tests.test_text_variables import LEFT_OUT, added


class Case(front_case.Case):
    def setUp(self):
        super().setUp()
        self.r = random.Random(self.id())
        self.key = made.keys(self.r)["ghp_"]
        self.window = ("editor", "Text Editor", f"new: {self.key}")

    def old(self, *stretches, client=None) -> None:
        """Have the log kept as it was before anything was left out."""
        with by_an_older_jobos():
            self.take(*stretches, client=client)

    def titles(self, client=None) -> list:
        return [title for *_, title in self.kept(client)]

    def renewed(self) -> None:
        """Have all rows gone over that were kept before."""
        for _ in range(20):
            self.store.screen_text.renew()
        self.assertEqual(self.store.screen_text.renew(), 0)


class Coming(Case):
    def test_a_key_goes_before_the_title_is_kept(self):
        self.take(self.log((0, SHEET), (100, self.window), (150, OUT), (200, ("a", "A", None))))
        self.assertEqual(self.titles(), [SHEET[2], f"new: {KEY}", None, None])
        self.store.settle()
        held = b"".join(path.read_bytes() for path in self.data.glob("server.db*"))
        self.assertIn(b"new: [key", held)
        self.assertNotIn(self.key.encode(), held)

    def test_it_goes_before_the_title_is_cut(self):
        """Of a key that stands across the cut nobody could tell from its half what it is."""
        before = "word " * 58
        self.take(self.log((0, ("editor", "Text Editor", before + self.key))))
        self.assertEqual(self.titles(), [(before + KEY)[:front.LONGEST]])

    def test_the_value_of_a_variable_of_the_job_goes(self):
        value = made.run(self.r, 14)
        added(self.store, "SHOP_ADMIN_PASSWORD", value, "prod")
        self.store.add_job("other")
        elsewhere = self.paired("tower", job="other")
        for client in (self.client, elsewhere):
            self.take(self.log((0, ("editor", "Text Editor", f"shop {value} admin"))),
                      client=client)
        self.assertEqual((self.titles(), self.titles(elsewhere)),
                         ([f"shop {LEFT_OUT} admin"], [f"shop {value} admin"]))

    def test_each_title_is_looked_at_by_itself(self):
        """Two in one call would count as two lines of one picture, and a key can go on in the next
        line."""
        key = made.keys(self.r)["sk-proj-"]
        rows = [(0, ("a", "A", key[:60])), (100, ("a", "A", key[60:]))]
        self.take(self.log(*rows))
        self.assertEqual(self.titles(), [KEY, key[60:]])


class KeptBefore(Case):
    def test_it_goes_from_a_title_and_all_else_stays(self):
        self.old(self.log((0, SHEET), (100, self.window), (150, OUT), (200, ("a", "A", None))),
                 self.log((300, self.window), (400, MAIL), start=300, end=600))
        was = self.store._all("SELECT * FROM front ORDER BY start")
        self.renewed()
        now = self.store._all("SELECT * FROM front ORDER BY start")
        self.assertEqual([{**row, "title": row["title"] and row["title"].replace(self.key, KEY)}
                          for row in map(dict, was)], [dict(row) for row in now])
        self.assertEqual(self.titles(),
                         [SHEET[2], f"new: {KEY}", None, None, f"new: {KEY}", MAIL[2]])

    def test_a_variable_that_is_added_later_goes_from_the_titles_that_are_there(self):
        value = made.run(self.r, 14)
        self.take(self.log((0, ("editor", "Text Editor", f"shop {value} admin"))))
        self.renewed()
        self.assertEqual(self.titles(), [f"shop {value} admin"])
        added(self.store, "SHOP_ADMIN_PASSWORD", value, "prod")
        self.renewed()
        self.assertEqual(self.titles(), [f"shop {LEFT_OUT} admin"])

    def test_it_is_gone_over_in_steps_and_those_of_every_pairing(self):
        kept = self.store.screen_text.kept
        kept["front"] = kept["front"]._replace(at_once=2)
        tower = self.paired("tower")
        for client in (self.client, tower):
            for start in range(0, 5 * P, P):
                self.old(self.log((start, self.window), start=start, end=start + P), client=client)
        steps = [self.store.screen_text.renew() for _ in range(8)]
        self.assertEqual(steps, [0, 2, 2, 2, 2, 2, 0, 0], "the words on the screens come first")
        self.assertEqual({*self.titles(), *self.titles(tower)}, {f"new: {KEY}"})

    def test_the_rest_of_a_row_that_a_deletion_cuts_is_clean(self):
        """It is written anew with a later beginning, and there the titles were gone over already:
        the last one was of another computer."""
        kept = self.store.screen_text.kept
        kept["front"] = kept["front"]._replace(at_once=1)
        self.old(self.log((0, self.window)))
        tower = self.paired("tower")
        self.old(self.log((100, self.window), start=100, end=200), client=tower)
        self.assertEqual([self.store.screen_text.renew() for _ in range(2)], [0, 1])
        self.assertEqual((self.titles(), self.titles(tower)), ([self.window[2]], [f"new: {KEY}"]))
        with self.store.transaction() as db:
            self.store.front.take_out(db, self.client.id, T0 + 120, T0 + 150)
        self.renewed()
        self.assertEqual(self.kept(), [(0, 120, f"new: {KEY}"), (150, 300, f"new: {KEY}")])

    def test_a_title_that_came_anew_meanwhile_stays_as_it_came(self):
        """The computer sent the same time again after the pass had read the row."""
        self.old(self.log((0, self.window)))
        [row] = self.store._all(front.TITLES, (float("inf"), "", 5))
        self.take(self.log((0, SHEET)))
        self.assertFalse(self.store.front.renewed(row, []))
        self.assertEqual(self.titles(), [SHEET[2]])


if __name__ == "__main__":
    unittest.main()
