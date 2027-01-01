"""That no key, card number or password reaches the records from a screen: what `Texts.write` makes
of the lines that it is given, what the search finds then, and what an agent reads. The forms
themselves are held by `tests/test_scrub.py`."""

import json
import random
import unittest
from unittest import mock

from jobos.server import digest, screen_text, scrub, text_search
from tests import secret_examples as made
from tests import test_text_store, text_pass_case, text_search_case
from tests.test_text_store import line
from tests.text_search_case import T0

KEY, PASSWORD = "[key left out]", "[password left out]"


def secrets(r: random.Random) -> dict[str, str]:
    """Some of each kind."""
    keys = made.keys(r)
    return {"key": keys["ghp_"], "long key": keys["sk-ant-"], "token": made.signed_token(r),
            "card": made.grouped(made.card(r, "4", 16)), "password": made.password(r),
            "account": made.grouped(made.account(r, "DE", 22))}


class WhatIsWritten(test_text_store.Case):
    def setUp(self):
        super().setUp()
        self.r = random.Random(self.id())
        self.secrets = secrets(self.r)

    def test_a_mark_stands_in_the_place_of_what_is_secret_and_the_words_around_it_stay(self):
        begun = self.recorded()
        self.read(begun, [line(f"Copy it now: {self.secrets['key']} (active)", 40, 60, 300, 18),
                          line(f"password: {self.secrets['password']}", top=300),
                          line("Next steps", top=400)])
        self.assertEqual(self.lines(begun), [[
            line(f"Copy it now: {KEY} (active)", 40, 60, 300, 18),
            line(f"password: {PASSWORD}", top=300), line("Next steps", top=400)]])

    def test_nothing_of_it_is_in_a_file_of_the_records(self):
        begun = self.recorded()
        first, rest = self.secrets["long key"][:50], self.secrets["long key"][50:]
        shown = [f"password: {secret}" if kind == "password" else f"new {secret}"
                 for kind, secret in self.secrets.items()]
        self.read(begun, [line(first), line(rest, top=220), *(
            line(text, top=300 + 40 * at) for at, text in enumerate(shown))])
        self.assertEqual(self.row(begun)["words"].split("\n"), ["new", "password:"])
        self.assertEqual({one[0] for one in self.seen(begun)["lines"]}, {
            KEY, f"password: {PASSWORD}", f"new {KEY}", "new [token left out]",
            "new [card number left out]", "new [account number left out]"})
        files = b"".join(path.read_bytes() for path in self.path.parent.iterdir())
        self.assertIn(b"password:", files)
        for kind, secret in {**self.secrets, "first": first, "rest": rest}.items():
            with self.subTest(kind=kind):
                self.assertNotIn(secret.encode(), files)
                self.assertNotIn(secret.lower().encode(), files)

    def test_a_mark_is_no_word_of_the_recording(self):
        begun = self.recorded()
        self.read(begun, [line(f"Copy it now: {self.secrets['key']} (active)"),
                          line(f"https://app:{self.secrets['password']}@example.com", top=300)])
        self.assertEqual(self.row(begun)["words"].split("\n"),
                         ["copy", "it", "now:", "(active)", "https://app:", "@example.com"])
        for word, has in (("copy", True), ("example.com", True), ("left", False), ("[key", False),
                          ("out]", False)):
            [row] = self.texts.window(self.studio.id, [word])
            with self.subTest(word=word):
                self.assertEqual(row["has"], has)

    def test_a_key_that_goes_on_in_the_next_line_is_known_by_the_lines_of_its_own_picture(self):
        key = self.secrets["long key"]
        begun = self.recorded()
        self.read(begun, [line(f"new: {key[:60]}"), line(key[60:], top=220)], [line("Notes")],
                  [line(key[60:], top=220)])
        self.assertEqual([[one["text"] for one in lines] for lines in self.lines(begun)],
                         [[f"new: {KEY}", KEY], ["Notes"], [key[60:]]])

    def test_two_keys_at_one_place_are_one_line(self):
        keys = made.keys(self.r)
        begun = self.recorded()
        self.read(begun, [line(keys["npm_"])], [line(keys["hf_"])])
        self.assertEqual(self.seen(begun)["lines"], [[KEY, 100, 200, 90, 20]])
        self.assertEqual(self.lines(begun), [[line(KEY)], [line(KEY)]])

    def test_the_same_reading_written_again_leaves_the_row_as_it_is(self):
        begun = self.recorded()
        pictures = [[line(f"new: {secret}")] for secret in self.secrets.values()]
        self.read(begun, *pictures)
        row = self.row(begun)
        self.now += 60
        self.read(begun, *pictures)
        self.assertEqual(self.row(begun), row)

    def test_what_an_engine_says_beside_the_text_stays(self):
        begun = self.recorded()
        found = [{**line(f"new: {self.secrets['key']}"), "sure": 0.9}]
        self.read(begun, found)
        self.assertEqual(found[0]["text"], f"new: {self.secrets['key']}", "it is the caller's")
        self.assertEqual(self.lines(begun), [[line(f"new: {KEY}")]])

    def test_the_lines_are_looked_at_before_the_records_are_held(self):
        """Every delivery waits for the lock of the records."""
        begun, cleaned = self.recorded(), scrub.cleaned

        def looked_at(*given):
            self.assertFalse(self.store._connection.in_transaction)
            return cleaned(*given)

        with mock.patch.object(screen_text.scrub, "cleaned", side_effect=looked_at) as asked:
            self.read(begun, [line("one")], [line("two")])
        self.assertEqual([call.args[0] for call in asked.call_args_list], [["one"], ["two"]])


class WhatIsFound(text_search_case.Case):
    def setUp(self):
        super().setUp()
        self.secrets = secrets(random.Random(self.id()))

    def test_the_search_finds_the_words_around_it_and_no_word_of_the_mark(self):
        key = self.secrets["key"]
        self.shown(T0, (0, ["Settings", f"Copy it now: {key}"]), (10, ["Notes"]), ended=T0 + 20)
        [place] = self.places("copy now")
        self.assertEqual([one["text"] for one in place["lines"]], [f"Copy it now: {KEY}"])
        self.assertEqual((place["from"], place["to"]), (T0, T0 + 10))
        for question in ("left", "left out", "key left", "[key", KEY, key, key[:12]):
            with self.subTest(question=question[:8]):
                self.assertEqual(self.found(question), [])

    def test_what_stands_around_a_line_has_the_marks_as_well(self):
        """A password can stand in one line and its name in the line above, and a key go on in the
        next one."""
        password, key, card = (self.secrets[kind] for kind in ("password", "long key", "card"))
        self.shown(T0, (0, ["Notes", "The router", "Password:", password, f"new: {key[:60]}",
                            key[60:], f"card {card}"]), ended=T0 + 10)
        answer = self.search("router")
        self.assertEqual(answer["places"][0]["around"],
                         ["Password:", PASSWORD, f"new: {KEY}", KEY, "card [card number left out]"])
        for secret in (password, key[:60], key[60:], card):
            self.assertNotIn(secret, json.dumps(answer))

    def test_a_row_of_a_table_has_the_marks_of_its_cells(self):
        """In a table the name of a password stands in the cell beside it, or heads its column. An
        agent is told the same row by a search and by the text of the stretch."""
        password = self.secrets["password"]
        for count, (row, cells) in enumerate((
                (f"router | Password | {PASSWORD}",
                 [line("router"), line("Password", 300), line(password, 500)]),
                (f"router | {PASSWORD} | old",
                 [line("device", top=170), line("Password", 300, 170), line("note", 500, 170),
                  line("router"), line(password, 300), line("old", 500)]))):
            at = T0 + 3 * 3600 * count
            self.shown(at, (0, [line("Table", top=20), *cells]), ended=at + 60)
            with self.subTest(row=row):
                answer = self.search("router", start=at)
                told = digest.tell(text_search.asked(self.store, "acme", {}, at, at + 60, at + 99))
                self.assertIn(row, answer["places"][0]["around"])
                self.assertIn(row, told)
                self.assertNotIn(password, json.dumps(answer) + told)

    def test_a_line_that_has_a_word_in_its_mark_alone_is_not_given(self):
        self.shown(T0, (0, ["Notes", "What is left of the stock", f"new: {self.secrets['key']}"]),
                   ended=T0 + 10)
        [place] = self.places("left")
        self.assertEqual([one["text"] for one in place["lines"]], ["What is left of the stock"])
        self.assertEqual(place["more_lines"], 0)
        # The words have to stand on one screen, and those of a mark do not stand there.
        self.shown(T0 + 300, (0, ["Notes", f"again: {self.secrets['key']}"]), (5, ["Left"]),
                   ended=T0 + 310)
        self.assertEqual(self.found("left again"), [])
        self.assertEqual(self.found("again"), [(300, 305)])

    def test_an_agent_reads_in_the_line_that_something_was_left_out(self):
        self.shown(T0, (0, ["Notes", f"password: {self.secrets['password']}"]), ended=T0 + 300)
        told = digest.tell(text_search.asked(self.store, "acme", {}, T0, T0 + 300, self.now))
        self.assertIn(f"password: {PASSWORD}", told)
        self.assertNotIn(self.secrets["password"], told)


class WhatTheProcessRead(text_pass_case.Reading):
    def test_its_own_file_has_the_lines_as_they_were_read_and_goes_with_its_directory(self):
        secret = made.keys(random.Random(self.id()))["glpat-"]
        name = self.recorded()
        self.looks()
        self.child.reads((0, f"new: {secret}"), (10000, "Notes"))
        self.looks()
        self.assertIn(secret, (self.work / "read.json").read_text(encoding="utf-8"))
        self.assertEqual(self.read(name), {0: f"new: {KEY}", 10000: "Notes"})
        self.child.is_done()
        self.looks()
        self.assertFalse(self.work.exists())


if __name__ == "__main__":
    unittest.main()
