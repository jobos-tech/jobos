"""What becomes of the words that were kept before JobOS left anything out of them, or by earlier
forms (`screen_text.Texts.renew`), and when the server goes over them (`text_pass.Pass`)."""

import json
import random
import unittest
import zlib
from unittest import mock

from jobos.server import screen_text, scrub, text_pass
from jobos.server.store import Store
from tests import secret_examples as made
from tests import test_text_store, text_pass_case
from tests.test_text_store import P, T0, line

KEY, PASSWORD = "[key left out]", "[password left out]"


def by_an_older_jobos():
    """Have rows written as they were before anything was left out."""
    return mock.patch.object(screen_text.scrub, "cleaned", side_effect=lambda lines, *_: [*lines])


class Case(test_text_store.Case):
    def setUp(self):
        super().setUp()
        self.r = random.Random(self.id())
        self.key = made.keys(self.r)["ghp_"]

    def old(self, place: int, *pictures, **more) -> dict:
        """A recording whose words an older JobOS kept, by its place in the order of time."""
        begun = self.recorded(T0 + place * P, **more)
        with by_an_older_jobos():
            self.read(begun, *pictures)
        return begun

    def with_a_key(self, count: int) -> list[dict]:
        """So many recordings with a key on the screen, the oldest first."""
        return [self.old(place, [line(f"new: {self.key}")]) for place in range(count)]

    def clean(self, recordings: list[dict]) -> list[bool]:
        """Of each whether the key has gone out of its words."""
        return [self.lines(begun) == [[line(f"new: {KEY}")]] for begun in recordings]

    def renewed(self) -> int:
        """Have all rows gone over. In how many steps that was."""
        for steps in range(1, 20):
            if not self.texts.renew()[1]:
                return steps
        self.fail("it comes to no end")


class OneRow(Case):
    def test_what_is_secret_in_it_goes_and_all_else_stays(self):
        begun = self.old(0, [line("Notes", top=20), line(f"new: {self.key}")], [line("Other")],
                         [line(f"new: {self.key}", left=105), line("password: north-Shelves-26")])
        was = self.row(begun)
        self.assertIn(self.key.lower(), was["words"])
        self.now += 60
        self.assertEqual(self.texts.renew(), (1, False))
        row = self.row(begun)
        self.assertEqual(self.lines(begun), [
            [line("Notes", top=20), line(f"new: {KEY}")], [line("Other")],
            [line(f"new: {KEY}"), line(f"password: {PASSWORD}")]])
        self.assertEqual(set(row["words"].split("\n")), {"notes", "new:", "other", "password:"})
        changed = {name for name in row if row[name] != was[name]}
        self.assertEqual(changed, {"words", "seen"})
        self.assertEqual([picture[:3] for picture in self.seen(begun)["pictures"]],
                         [[0, 0, 5000], [5000, 5000, 10000], [10000, 10000, 15000]])

    def test_a_picture_that_waits_and_one_that_failed_stay_as_they_are(self):
        begun = self.recorded()
        with by_an_older_jobos():
            self.texts.write(begun, "example 1.0", size=[1920, 1080], chosen=[
                [0, 0, 5000, 1], [5000, 5000, 10000, 2], [10000, 10000, 15000, 1]],
                read=[[0, [line(f"new: {self.key}")]], [10000, None]])
        self.assertEqual(self.texts.renew(), (1, False))
        self.assertEqual(self.seen(begun)["pictures"],
                         [[0, 0, 5000, [0]], [5000, 5000, 10000, 2], [10000, 10000, 15000, None]])

    def test_a_key_is_known_by_the_lines_of_its_own_picture(self):
        key = made.keys(self.r)["sk-proj-"]
        begun = self.old(0, [line(key[:60]), line(key[60:], top=220)], [line(key[60:], top=220)])
        self.texts.renew()
        self.assertEqual(self.lines(begun), [[line(KEY), line(KEY, top=220)],
                                             [line(key[60:], top=220)]])

    def test_one_without_anything_secret_is_not_written(self):
        begun = self.old(0, [line("Notes"), line("password: required", top=300)], [line("Other")])
        was = self.row(begun)
        with mock.patch.object(screen_text, "_packed", side_effect=AssertionError("written")):
            self.assertEqual(self.texts.renew(), (0, False))
        self.assertEqual(self.row(begun), was)

    def test_it_has_then_what_a_reading_would_have_given_now(self):
        words = ["Notes", "north-shelves-count.md", "password:", "a1b2c3", "Next", "17:04"]
        secrets = [*made.keys(self.r).values(), made.grouped(made.card(self.r, "4", 16)),
                   f"password: {made.password(self.r)}"]
        for place in range(12):
            pictures = [[line(" ".join(self.r.choices([*words, *self.r.sample(secrets, 2)], k=2)),
                              top=40 * at) for at in range(self.r.randint(0, 6))]
                        for _ in range(self.r.randint(1, 5))]
            old = self.old(place, *pictures)
            now = self.recorded(T0 + (100 + place) * P)
            self.read(now, *pictures)
            self.renewed()
            with self.subTest(place=place):
                self.assertEqual(self.lines(old), self.lines(now))
                self.assertEqual(set(self.row(old)["words"].split("\n")),
                                 set(self.row(now)["words"].split("\n")))
                self.store._connection.execute("DELETE FROM meta WHERE key = 'screen_text_forms'")

    def test_nothing_of_it_is_in_a_file_of_the_records_once_their_log_is_emptied(self):
        self.with_a_key(5)
        read = lambda: b"".join(path.read_bytes() for path in self.path.parent.iterdir())
        self.assertIn(self.key.lower().encode(), read())
        self.renewed()
        self.assertTrue(self.store.settle())
        self.assertNotIn(self.key.lower().encode(), read())
        self.assertNotIn(self.key.encode(), read())

    def test_a_recording_that_goes_meanwhile_does_not_come_back(self):
        [begun] = self.with_a_key(1)
        cleaned = scrub.cleaned

        def gone(*given):
            self.assertFalse(self.store._connection.in_transaction)
            self.store._connection.execute("DELETE FROM segments")
            return cleaned(*given)

        with mock.patch.object(screen_text.scrub, "cleaned", side_effect=gone):
            self.assertEqual(self.texts.renew(), (0, False))
        self.assertIsNone(self.row(begun))

    def test_one_that_cannot_be_opened_keeps_nothing_from_going_on(self):
        recordings = self.with_a_key(4)
        damaged = b"no such thing", zlib.compress(b"{")
        for begun, broken in zip(recordings[1:3], damaged):
            self.store._connection.execute("UPDATE screen_text SET seen = ? WHERE name = ?",
                                           (broken, begun["name"]))
        self.assertEqual(self.texts.renew(), (2, False))
        self.assertEqual(self.clean([recordings[0], recordings[3]]), [True, True])


class HowFarItIs(Case):
    def setUp(self):
        super().setUp()
        some = mock.patch.object(screen_text, "RENEWED", 2)
        some.start()
        self.addCleanup(some.stop)

    def test_the_newest_come_first_and_some_at_a_time(self):
        recordings = self.with_a_key(5)
        for changed, clean in ((2, 2), (2, 4), (1, 5)):
            self.assertEqual(self.texts.renew(), (changed, clean < 5))
            self.assertEqual(self.clean(recordings), [False] * (5 - clean) + [True] * clean)
        self.assertEqual(self.texts.renew(), (0, False))

    def test_recordings_that_began_at_the_same_moment_are_all_gone_over(self):
        others = [self.paired(name) for name in ("laptop", "tower", "mini", "spare")]
        recordings = [self.old(0, [line(f"new: {self.key}")], client=client)
                      for client in (self.studio, *others)]
        self.renewed()
        self.assertEqual(self.clean(recordings), [True] * 5)

    def test_a_server_that_ended_goes_on_from_there(self):
        recordings = self.with_a_key(5)
        self.texts.renew()
        self.store.close()
        self.store = Store(self.path, clock=lambda: self.now)
        self.addCleanup(self.store.close)
        self.texts = self.store.screen_text
        with mock.patch.object(screen_text.scrub, "cleaned", side_effect=scrub.cleaned) as asked:
            self.assertEqual(self.renewed(), 2)
        self.assertEqual(asked.call_count, 3)
        self.assertEqual(self.clean(recordings), [True] * 5)

    def test_once_it_is_done_no_row_is_opened_again(self):
        self.with_a_key(3)
        self.renewed()
        after = self.old(9, [line(f"new: {self.key}")])
        with mock.patch.object(screen_text, "_opened", side_effect=AssertionError("opened")):
            self.assertEqual(self.texts.renew(), (0, False))
        self.assertEqual(self.clean([after]), [False])

    def test_other_forms_begin_with_the_newest_again(self):
        recordings = self.with_a_key(5)
        self.texts.renew()
        later = self.old(9, [line(f"new: {self.key}")])
        with mock.patch.object(scrub, "FORMS", scrub.FORMS + 1):
            self.assertEqual(self.renewed(), 4, "the last of them finds none")
            self.assertEqual(self.clean([*recordings, later]), [True] * 6)
            self.assertEqual(self.texts.renew(), (0, False))

    def test_a_number_of_rows_that_has_no_rest_ends_too(self):
        recordings = self.with_a_key(4)
        self.assertEqual(self.renewed(), 3)
        self.assertEqual(self.clean(recordings), [True] * 4)

    def test_a_new_server_has_nothing_to_go_over_and_does_not_ask_again(self):
        self.assertEqual(self.texts.renew(), (0, False))
        [noted] = self.store._connection.execute(
            "SELECT value FROM meta WHERE key = 'screen_text_forms'").fetchone()
        self.assertEqual(json.loads(noted), {"forms": scrub.FORMS, "before": None})


class BetweenTwoRecordings(text_pass_case.Reading):
    """A look of the server's pass goes over some of the rows wherever no process reads."""

    def setUp(self):
        super().setUp()
        self.key = made.keys(random.Random(self.id()))["ghp_"]
        some = mock.patch.object(screen_text, "RENEWED", 2)
        some.start()
        self.addCleanup(some.stop)

    def old(self, period: int, text: str | None = None) -> str:
        """A recording that an older JobOS has read whole."""
        name = self.recorded(period)
        [segment] = [one for one in self.store.segments("acme") if one["name"] == name]
        with by_an_older_jobos():
            self.texts.write({"client": self.studio.id, "name": name,
                              "sha256": segment["sha256"]}, "hooked 1.0", size=[1920, 1080],
                             chosen=[[0, 0, 10000, 1]],
                             read=[[0, [text_pass_case.line(text or f"new: {self.key}")]]])
        return name

    def clean(self, names: list[str]) -> int:
        return sum(self.read(name) == {0: f"new: {KEY}"} for name in names)

    def test_it_waits_while_a_process_reads(self):
        old = [self.old(period) for period in range(5)]
        new = self.recorded(9)
        self.looks()
        self.assertEqual(self.clean(old), 2, "some come before the first recording that is due")
        self.child.reads((0, "Notes"))
        self.looks(5)
        self.assertEqual(self.clean(old), 2)
        self.child.reads((0, "Notes"), (10000, "Other"))
        self.child.is_done(owes=600)
        self.looks()
        self.assertEqual(self.clean(old), 4, "the rest that a process owes is no rest from this")
        self.looks()
        self.assertEqual(self.clean(old), 5)
        self.assertEqual(self.read(new), {0: "Notes", 10000: "Other"})

    def test_a_recording_that_is_due_comes_in_turn_with_them(self):
        old = [self.old(period) for period in range(5)]
        for period in (8, 9):
            self.recorded(period)
        clean = []
        for _ in range(2):
            self.looks()
            clean.append(self.clean(old))
            self.child.reads((0, "Notes"), (10000, "Other"))
            self.child.is_done()
        self.assertEqual(clean, [2, 4])

    def test_it_goes_on_whatever_the_engine_is(self):
        old = [self.old(period) for period in range(3)]
        for engine in ("off", "no-such-engine"):
            self.reading = self.server(engine)
            self.looks()
        self.assertEqual(self.clean(old), 3)

    def test_the_log_of_the_records_is_emptied_where_something_went(self):
        for period in range(7):
            self.old(period, "Notes" if period < 4 else None)
        with mock.patch.object(self.store, "settle") as settle:
            self.looks(5)
        self.assertEqual(settle.call_args_list, [mock.call(text_pass.SETTLE_SECONDS)] * 2)
        self.assertLessEqual(text_pass.SETTLE_SECONDS, 5)

    def test_it_is_not_asked_for_again_once_all_are_gone_over(self):
        self.old(0)
        self.looks()
        with mock.patch.object(self.texts, "renew", side_effect=AssertionError("asked")), \
                mock.patch.object(self.store, "settle", side_effect=AssertionError("emptied")):
            self.looks(5)
        # Another server looks once.
        self.reading = self.server()
        with mock.patch.object(self.texts, "renew", return_value=(0, False)) as asked:
            self.looks(5)
        self.assertEqual(asked.call_count, 1)


if __name__ == "__main__":
    unittest.main()
