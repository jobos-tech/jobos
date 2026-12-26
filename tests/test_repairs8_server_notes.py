"""The search of a job's notes and the two spellings of an accented letter.

A letter with an accent is one character as a keyboard types it, and a letter followed by an
accent in the name of a file that a Mac application saved. A person sees one word.
"""

import contextlib
import io
import os
import tempfile
import unicodedata
import unittest
from pathlib import Path
from unittest import mock

from jobos import cli, paths
from jobos.server import run
from jobos.server.store import Store

ONE = "Caf\u00e9"
TWO = "Cafe\u0301"
"""The same word: its last letter as one character, and as a letter and an accent."""


class Notes(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        patch = mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.tmp / "home")})
        patch.start()
        self.addCleanup(patch.stop)
        self.store = Store(run.store_path(paths.prepare(paths.dirs())))
        self.addCleanup(self.store.close)
        self.store.add_job("acme", "Acme Ltd")
        self.notes = self.store.notes

    def add(self, title, text="Nothing else."):
        return self.notes.write("acme", {"kind": "document", "title": title, "text": text})[0]

    def found(self, *words):
        """The titles of the notes that a search for `words` finds, in the order of their
        letters."""
        return sorted(note["title"] for note in self.notes.listed("acme", words=words)[0])

    def run_command(self, *words):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["server", *words])
        self.assertEqual((code, err.getvalue()), (0, ""))
        return out.getvalue()


class BothSpellings(Notes):
    def test_the_two_spellings_are_what_these_tests_take_them_for(self):
        self.assertNotEqual(ONE, TWO)
        self.assertEqual(unicodedata.normalize("NFC", TWO), ONE)
        self.assertEqual((len(ONE), len(TWO)), (4, 5))

    def test_each_spelling_in_a_title_and_in_a_text_is_found_by_each(self):
        self.add(f"{ONE} plan")
        self.add(f"{TWO} menu")
        self.add("Lunch", f"We meet at the {ONE}.")
        self.add("Supper", f"We meet at the {TWO}.")
        self.add("Breakfast", "We meet at the office.")
        wanted = sorted([f"{ONE} plan", f"{TWO} menu", "Lunch", "Supper"])
        for word in (ONE, TWO):
            for asked in (word, word.lower(), word.upper()):
                with self.subTest(asked=ascii(asked)):
                    self.assertEqual(self.found(asked), wanted)
                    self.assertEqual(self.found(asked, "meet"), ["Lunch", "Supper"])

    def test_the_owners_address_answers_in_the_same_way(self):
        """The job's agent asks there."""
        self.add(f"{ONE} plan")
        self.add(f"{TWO} menu")
        for word in (ONE, TWO):
            with self.subTest(word=ascii(word)):
                answer = self.notes.asked("acme", {"words": [f"nothing {word}"]})
                self.assertEqual(sorted(note["title"] for note in answer["notes"]),
                                 sorted([f"{ONE} plan", f"{TWO} menu"]))

    def test_two_documents_are_found_by_the_names_of_their_files(self):
        """As the command adds them, and as a person types what they look for."""
        for name in (f"{ONE} plan.txt", f"{TWO} menu.txt"):
            path = self.tmp / name
            path.write_text("Anvils and springs.", encoding="utf-8")
            self.run_command("note", "add", "acme", "--kind", "document", str(path))
        for word in (ONE.lower(), TWO.lower()):
            with self.subTest(word=ascii(word)):
                lines = self.run_command("note", "search", "acme", word).splitlines()
                self.assertEqual(len(lines), 2, lines)

    def test_what_is_stored_stays_as_it_came(self):
        for word in (ONE, TWO):
            with self.subTest(word=ascii(word)):
                note = self.add(f"{word} plan", f"The {word}.")
                self.found(ONE)
                kept = self.notes.note("acme", note["id"])
                self.assertEqual((kept["title"], kept["text"]), (f"{word} plan", f"The {word}."))
                [listed] = self.notes.listed("acme", words=[word, "plan"], limit=1)[0]
                self.assertEqual((listed["title"], listed["excerpt"]),
                                 (f"{word} plan", f"The {word}."))

    def test_a_letter_without_its_accent_is_another_letter(self):
        """In either spelling. Of the second, the word without the accent is the beginning."""
        self.add(f"{ONE} plan")
        self.add(f"{TWO} menu")
        self.assertEqual(self.found("cafe"), [])
        self.assertEqual(len(self.found("caf")), 2)

    def test_a_capital_that_needs_an_accent_of_its_own_is_found_by_its_small_letter(self):
        """There are letters of which the small one is one character with both its accents and
        the capital is not. The two are the same only once the case is gone."""
        capital, small = "\u03aa\u0301", "\u0390"
        self.assertEqual((len(unicodedata.normalize("NFC", capital)), len(small)), (2, 1))
        self.add(capital)
        self.add(small)
        for word in (capital, small):
            with self.subTest(word=ascii(word)):
                self.assertEqual(len(self.found(word)), 2)


if __name__ == "__main__":
    unittest.main()
