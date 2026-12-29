"""What becomes of the words that were kept before JobOS left anything out of them, or by earlier
forms (`screen_text.Texts.renew`), and when the server goes over them (`text_pass.Pass`)."""

import json
import math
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

    def few_at_once(self) -> None:
        """Have two rows gone over in a step, also by a server that is started later."""
        some = mock.patch.object(screen_text, "RENEWED", 2)
        some.start()
        self.addCleanup(some.stop)
        self.texts.kept["screen_text"] = self.texts.kept["screen_text"]._replace(at_once=2)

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

    def noted(self) -> dict:
        """What the records say of how far it is."""
        [value] = self.store._connection.execute(
            "SELECT value FROM meta WHERE key = 'screen_text_forms'").fetchone()
        return json.loads(value)

    def renewed(self) -> int:
        """Have all rows gone over. In how many steps that was."""
        for steps in range(1, 20):
            self.texts.renew()
            if self.noted()["places"] == dict.fromkeys(self.texts.kept):
                return steps
        self.fail("it comes to no end")


class OneRow(Case):
    def test_what_is_secret_in_it_goes_and_all_else_stays(self):
        begun = self.old(0, [line("Notes", top=20), line(f"new: {self.key}")], [line("Other")],
                         [line(f"new: {self.key}", left=105), line("password: north-Shelves-26")])
        was = self.row(begun)
        self.assertIn(self.key.lower(), was["words"])
        self.now += 60
        self.assertEqual(self.texts.renew(), 1)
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
        self.assertEqual(self.texts.renew(), 1)
        self.assertEqual(self.seen(begun)["pictures"],
                         [[0, 0, 5000, [0]], [5000, 5000, 10000, 2], [10000, 10000, 15000, None]])

    def test_a_key_is_known_by_the_lines_of_its_own_picture(self):
        key = made.keys(self.r)["sk-proj-"]
        begun = self.old(0, [line(key[:60]), line(key[60:], top=220)], [line(key[60:], top=220)])
        self.texts.renew()
        self.assertEqual(self.lines(begun), [[line(KEY), line(KEY, top=220)],
                                             [line(key[60:], top=220)]])

    def test_a_password_is_known_by_the_line_above_it_in_its_own_picture(self):
        password = made.password(self.r)
        begun = self.old(0, [line("Password"), line(password, top=240)], [line(password, top=240)])
        self.texts.renew()
        self.assertEqual(self.lines(begun), [[line("Password"), line(PASSWORD, top=240)],
                                             [line(password, top=240)]])

    def test_one_without_anything_secret_is_not_written(self):
        begun = self.old(0, [line("Notes"), line("password: required", top=300)], [line("Other")])
        was = self.row(begun)
        with mock.patch.object(screen_text, "_packed", side_effect=AssertionError("written")):
            self.assertEqual(self.texts.renew(), 0)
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
            self.assertEqual(self.texts.renew(), 0)
        self.assertIsNone(self.row(begun))

    def test_one_that_cannot_be_opened_keeps_nothing_from_going_on(self):
        recordings = self.with_a_key(4)
        damaged = b"no such thing", zlib.compress(b"{")
        for begun, broken in zip(recordings[1:3], damaged):
            self.store._connection.execute("UPDATE screen_text SET seen = ? WHERE name = ?",
                                           (broken, begun["name"]))
        self.assertEqual(self.texts.renew(), 2)
        self.assertEqual(self.clean([recordings[0], recordings[3]]), [True, True])


class HowFarItIs(Case):
    def setUp(self):
        super().setUp()
        self.few_at_once()

    def test_the_newest_come_first_and_some_at_a_time(self):
        recordings = self.with_a_key(5)
        for changed, clean in ((2, 2), (2, 4), (1, 5)):
            self.assertEqual(self.texts.renew(), changed)
            self.assertEqual(self.clean(recordings), [False] * (5 - clean) + [True] * clean)
            self.assertEqual(self.noted()["places"]["screen_text"] is None, clean == 5)
        self.assertEqual(self.texts.renew(), 0)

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
            self.assertEqual(self.renewed(), 3, "the last of them is for the titles")
        self.assertEqual(asked.call_count, 3)
        self.assertEqual(self.clean(recordings), [True] * 5)

    def test_once_it_is_done_no_row_is_opened_again(self):
        self.with_a_key(3)
        self.renewed()
        after = self.old(9, [line(f"new: {self.key}")])
        with mock.patch.object(screen_text, "_opened", side_effect=AssertionError("opened")):
            self.assertEqual(self.texts.renew(), 0)
        self.assertEqual(self.clean([after]), [False])

    def test_other_forms_begin_with_the_newest_again(self):
        recordings = self.with_a_key(5)
        self.texts.renew()
        later = self.old(9, [line(f"new: {self.key}")])
        with mock.patch.object(scrub, "FORMS", scrub.FORMS + 1):
            self.assertEqual(self.renewed(), 5, "the last two of them find none")
            self.assertEqual(self.clean([*recordings, later]), [True] * 6)

    def test_a_number_of_rows_that_has_no_rest_ends_too(self):
        recordings = self.with_a_key(4)
        self.assertEqual(self.renewed(), 4, "the last two of them find none")
        self.assertEqual(self.clean(recordings), [True] * 4)

    def test_a_new_server_has_nothing_to_go_over_and_does_not_ask_again(self):
        self.assertEqual(self.texts.renew(), 0)
        self.assertEqual(self.noted(), {"forms": scrub.FORMS, "variables": 0,
                                        "places": {"screen_text": None}})


class AnotherTable(Case):
    """A further table with words of the screens is one more entry (`Texts.kept`)."""

    def setUp(self):
        super().setUp()
        self.few_at_once()
        self.recordings = self.with_a_key(3)
        self.store._connection.execute(
            "CREATE TABLE titles (client TEXT, at REAL, title TEXT, PRIMARY KEY (client, at))")
        for place in range(7):
            self.put(place, f"{place}: {self.key}")
        self.given = []

    def put(self, at: float, title: str, client=None) -> None:
        self.store._connection.execute("INSERT INTO titles VALUES (?, ?, ?)",
                                       ((client or self.studio).id, at, title))

    def add(self, at_once: int = 4) -> None:
        self.texts.kept["titles"] = screen_text.Kept(
            "SELECT at, client, title FROM titles WHERE (at, client) < (?, ?) "
            "ORDER BY at DESC, client DESC LIMIT ?", [math.inf, ""], at_once, self.one)

    def one(self, row, secret) -> bool:
        self.given.append((row["client"], sorted(secret)))
        [title] = scrub.cleaned([row["title"]], secret)
        self.store._connection.execute("UPDATE titles SET title = ? WHERE client = ? AND at = ?",
                                       (title, row["client"], row["at"]))
        return title != row["title"]

    def titles(self) -> list[bool]:
        """Of each title, in the order of time, whether the key has gone out of it."""
        return [KEY in title and self.key not in title for title, in self.store._connection.execute(
            "SELECT title FROM titles ORDER BY at, client")]

    def test_it_is_gone_over_behind_the_words_in_steps_of_its_own(self):
        self.add()
        steps = []
        for _ in range(6):
            changed = self.texts.renew()
            steps.append((changed, sum(self.clean(self.recordings)), sum(self.titles())))
        self.assertEqual(steps, [(2, 2, 0), (1, 3, 0), (0, 3, 0), (4, 3, 4), (3, 3, 7), (0, 3, 7)])
        self.assertEqual(self.noted()["places"],
                         {"screen_text": None, "front": None, "titles": None})
        self.assertEqual(len(self.given), 7)

    def test_the_newest_come_first_and_its_place_is_noted(self):
        self.add()
        for _ in range(4):
            self.texts.renew()
        self.assertEqual(self.titles(), [False] * 3 + [True] * 4)
        self.assertEqual(self.noted()["places"],
                         {"screen_text": None, "front": None, "titles": [3.0, self.studio.id]})

    def test_a_server_that_ended_goes_on_in_it(self):
        self.add()
        for _ in range(4):
            self.texts.renew()
        self.store.close()
        self.store = Store(self.path, clock=lambda: self.now)
        self.addCleanup(self.store.close)
        self.texts = self.store.screen_text
        self.add()
        with mock.patch.object(screen_text, "_opened", side_effect=AssertionError("opened")):
            self.assertEqual(self.texts.renew(), 3)
        self.assertEqual(self.titles(), [True] * 7)
        self.assertEqual(len(self.given), 7)

    def test_one_that_an_update_brings_is_gone_over_although_the_words_are_done(self):
        self.renewed()
        self.add()
        with mock.patch.object(screen_text, "_opened", side_effect=AssertionError("opened")):
            self.renewed()
        self.assertEqual(self.titles(), [True] * 7)

    def test_other_forms_and_another_value_count_for_each_table(self):
        self.add(at_once=20)
        self.renewed()
        with mock.patch.object(scrub, "FORMS", scrub.FORMS + 1):
            self.renewed()
            self.assertEqual(len(self.given), 14)
            self.store.variables.set("acme", "default", "SHOP_PASSWORD", "page", 0, "north-26")
            self.renewed()
        self.assertEqual(len(self.given), 21)

    def test_each_row_is_given_the_values_of_its_own_pairing(self):
        self.store.add_job("beacon")
        other = self.paired("tower", job="beacon")
        self.put(3, "north-26 or south-26", other)
        for job, value in (("acme", "north-26"), ("beacon", "south-26")):
            self.store.variables.set(job, "default", "SHOP_PASSWORD", "page", 0, value)
        self.add()
        self.renewed()
        self.assertEqual({tuple(map(str, one)) for one in self.given},
                         {(self.studio.id, "['north-26']"), (other.id, "['south-26']")})
        self.assertEqual([title for title, in self.store._connection.execute(
            "SELECT title FROM titles WHERE client = ?", (other.id,))],
            ["north-26 or [variable left out]"])

    def test_a_note_in_another_form_is_none(self):
        self.store._connection.execute(
            "INSERT INTO meta (key, value) VALUES ('screen_text_forms', ?)",
            (json.dumps({"forms": scrub.FORMS, "before": None}),))
        self.renewed()
        self.assertEqual(self.clean(self.recordings), [True] * 3)


class BetweenTwoRecordings(text_pass_case.Reading):
    """A look of the server's pass goes over some of the rows wherever no process reads."""

    def setUp(self):
        super().setUp()
        self.key = made.keys(random.Random(self.id()))["ghp_"]
        kept = self.store.screen_text.kept
        kept["screen_text"] = kept["screen_text"]._replace(at_once=2)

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

    def test_no_row_is_opened_again_once_all_are_gone_over(self):
        self.old(0)
        self.looks()
        opened = mock.patch.object(screen_text, "_opened", side_effect=AssertionError("opened"))
        with opened, mock.patch.object(self.store, "settle", side_effect=AssertionError("emptied")):
            self.looks(5)
            self.reading = self.server()        # nor by the next server
            self.looks(5)


if __name__ == "__main__":
    unittest.main()
