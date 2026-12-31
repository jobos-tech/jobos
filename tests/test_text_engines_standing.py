"""How the reading of the words on the screen stands, as `jobos.server.text_engines.standing` says
it to a person: each of its sentences, and which of them goes before which."""

import unittest
from datetime import datetime
from unittest import mock

from jobos import programs
from jobos.server import clock, engines, text_engines
from tests import test_text_engines_seam as seam

OWN = clock.by_zone("acme", None)
"""The clock of a job without a time zone: this computer's own."""

SOURCE = "https://example.com/user/jobos/archive/refs/heads/main.tar.gz"
NOT_READ = "The words on the screen are not read: "
LACKS = (f"{NOT_READ}no text recognition is installed. Install it with: uv tool install --python "
         f"{engines.PYTHON} --with rapidocr==3.10.1 --with onnxruntime {SOURCE}")
SAID = "rapidocr is installed, and reads none of the words in the picture that JobOS tries it with."

BROKEN = {"engine": "rapidocr 3.10.1", "sentence": SAID,
          "since": datetime(2026, 3, 14, 9, 12, 59, 900_000).timestamp()}
"""What the server's records hold where the reading has failed: the moment is the one at which this
computer's own clock shows 09:12."""

WORKS = {"engine": "rapidocr 3.10.1", "sentence": None, "since": 1_773_500_400.0}


class Case(seam.Case):
    def setUp(self):
        super().setUp()
        self.there = {"rapidocr", "onnxruntime"}
        for thing, name, value in (
                (engines, "_importable", lambda name: name in self.there),
                (engines, "_source", lambda: SOURCE), (engines, "_beside", lambda: {}),
                (engines, "before_install", lambda: None),
                (text_engines, "_version", lambda package: "3.10.1"),
                (programs, "find", lambda name, platform=None: None)):
            patch = mock.patch.object(thing, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def standing(self, state=None, engine=None, **more):
        return text_engines.standing(seam.settings(engine, **more), state, OWN)


class NotRead(Case):
    def test_turned_off(self):
        """Whatever is installed and whatever the reading was before."""
        for there in (set(), self.there):
            for state in (None, WORKS, BROKEN):
                with self.subTest(there=there, state=state):
                    self.there = there
                    self.assertEqual(self.standing(state, "off"), (
                        "Reading the words on the screen is turned off: `screen_text.engine` is "
                        "`off` in the server's settings."))

    def test_nothing_is_installed(self):
        for lacks in ({"rapidocr"}, {"onnxruntime"}, {"rapidocr", "onnxruntime"}):
            self.there = {"rapidocr", "onnxruntime"} - lacks
            for state in (None, WORKS, BROKEN):
                with self.subTest(lacks=lacks, state=state):
                    self.assertEqual(self.standing(state), LACKS)
                    self.assertEqual(self.standing(state, "rapidocr"), LACKS)

    def test_what_has_to_be_known_before_the_line_is_run_stands_below_it(self):
        self.there = set()
        lead, _, line = LACKS.partition(" uv ")
        alone = f"{lead}\n\n    uv {line}\n\n"
        with mock.patch.object(engines, "_left_out", lambda: "It may lack a package."):
            self.assertEqual(self.standing(), f"{alone}It may lack a package.")
            with mock.patch.object(engines, "before_install", lambda: "End the server first."):
                self.assertEqual(self.standing(),
                                 f"{alone}It may lack a package. End the server first.")
        with mock.patch.object(engines, "before_install", lambda: "End the server first."):
            self.assertEqual(self.standing(), f"{alone}End the server first.")

    def test_the_engine_that_the_settings_name_cannot_be_used(self):
        """The sentence is that of `choose`, and goes before what the records hold."""
        self.packages.add()
        self.packages.mode("lacks")
        for engine, said in (
                ("stand-in", "The stand-in engine lacks its model."),
                ("tesseract", "`screen_text.engine` is `tesseract`, and no program of that name"),
                ("another", "The setting `screen_text.engine` is 'another', and no engine is")):
            for state in (None, WORKS, BROKEN):
                with self.subTest(engine=engine, state=state):
                    told = self.standing(state, engine)
                    self.assertEqual(told, NOT_READ + self.choose(engine)[1])
                    self.assertTrue(told.startswith(NOT_READ + said), told)

    def test_the_reading_has_failed(self):
        self.assertEqual(self.standing(BROKEN), "The words on the screen are not read since "
                         f"2026-03-14 09:12: {SAID}")
        self.assertEqual(self.standing(BROKEN, share=5), self.standing(BROKEN))

    def test_the_reading_has_failed_with_another_engine_than_the_one_chosen_now(self):
        """The server takes a change of its settings when it is started again. Until then what
        failed is what the records say."""
        self.packages.add()
        self.assertEqual(self.standing(BROKEN, "stand-in"), self.standing(BROKEN))


class Read(Case):
    def test_with_what_and_at_which_share(self):
        for state in (None, WORKS):
            for more, much in (({}, "a quarter"), ({"share": 25}, "a quarter"),
                               ({"share": 5}, "5 percent"), ({"share": 100}, "100 percent")):
                with self.subTest(state=state, more=more):
                    self.assertEqual(self.standing(state, **more), "The words on the screen are "
                                     f"read with rapidocr 3.10.1, at {much} of one processor.")

    def test_while_nobody_is_at_the_computer(self):
        said = ("The words on the screen are read with rapidocr 3.10.1. Nobody is at this computer "
                "now, so the reading has one whole processor, and {} of one while somebody is.")
        for more, much in (({}, "a quarter"), ({"share": 50}, "50 percent")):
            with self.subTest(more=more):
                self.assertEqual(text_engines.standing(seam.settings(**more), WORKS, OWN,
                                                       alone=True), said.format(much))
        whole = seam.settings(share=100)
        self.assertEqual(text_engines.standing(whole, WORKS, OWN, alone=True),
                         text_engines.standing(whole, WORKS, OWN), "somebody has set it so")

    def test_what_keeps_them_from_being_read_goes_before_that(self):
        for state, engine in ((BROKEN, None), (WORKS, "off"), (None, "another")):
            with self.subTest(state=state, engine=engine):
                self.assertEqual(text_engines.standing(seam.settings(engine), state, OWN,
                                                       alone=True), self.standing(state, engine))

    def test_a_share_that_is_no_whole_number_is_taken_as_not_set(self):
        for share in (True, "5", 5.5, None, [5]):
            with self.subTest(share=share):
                self.assertEqual(self.standing(share=share), self.standing())

    def test_with_the_engine_of_a_package(self):
        self.packages.add(entries={"stand-in": f"{seam.MODULE}:Engine",
                                   "bare": f"{seam.MODULE}:Bare"})
        self.assertEqual(self.standing(WORKS, "stand-in"), "The words on the screen are read with "
                         "stand-in tiny-stand-in, at a quarter of one processor.")
        self.assertEqual(self.standing(None, "bare"), "The words on the screen are read with "
                         "bare, at a quarter of one processor.")


if __name__ == "__main__":
    unittest.main()
