"""The server's records where they take care of what can go wrong: the rule for a job's short
name, asked without any records, and a change whose statement fails."""

import sqlite3
import tempfile
import unittest
from pathlib import Path

from jobos.server import store as store_module
from jobos.server.store import Store, StoreError

NO_SHORT_NAME = ("a job's short name is lower-case letters, digits and hyphens, at most 63, and "
                 "does not start with a hyphen")
DEVICE = ("a job cannot have the short name {name}: Windows keeps that name for a device, and a "
          "job's recordings are kept in a directory of that name")


class ShortNames(unittest.TestCase):
    """The rule for a job's short name, as it is asked before a job is added."""

    def test_a_short_name_that_no_job_can_have_gets_the_sentence_of_its_refusal(self):
        for slug in ("", "Acme", "-acme", "ac me", "a/b", "..", "a" * 64, "acme\n", "\nacme"):
            with self.subTest(slug=slug):
                self.assertEqual(store_module.bad_slug(slug), NO_SHORT_NAME)
        for slug in ("con", "prn", "aux", "nul", "com1", "com9", "lpt1", "lpt9"):
            with self.subTest(slug=slug):
                self.assertEqual(store_module.bad_slug(slug), DEVICE.format(name=slug))

    def test_nothing_is_said_of_a_short_name_that_a_job_can_have(self):
        for slug in ("console", "acme", "acme-ltd", "3d-shop", "com10", "lpt0", "a" * 63):
            with self.subTest(slug=slug):
                self.assertIsNone(store_module.bad_slug(slug))

    def test_a_job_is_refused_with_that_sentence_and_added_where_there_is_none(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = Store(Path(tmp.name) / "server.db")
        self.addCleanup(store.close)
        for slug, sentence in (("con", DEVICE.format(name="con")), ("acme\n", NO_SHORT_NAME)):
            with self.subTest(slug=slug):
                with self.assertRaises(StoreError) as caught:
                    store.add_job(slug, "Acme Ltd")
                self.assertEqual((caught.exception.code, str(caught.exception)),
                                 ("bad_slug", sentence))
        self.assertEqual(store.jobs(), [])
        self.assertEqual(store.add_job("console")["slug"], "console")


if __name__ == "__main__":
    unittest.main()
