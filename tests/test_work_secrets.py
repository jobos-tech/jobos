"""A day's work and what is left out of the words on the screens. No answer about a day has what was
left out, and a day stays as it is while the records are gone over because more is left out than
before (`screen_text.Texts.renew`)."""

import json
from datetime import date

from jobos.server import work_names
from tests.test_text_renewed import by_an_older_jobos
from tests.work_laid import laid
from tests.work_records_case import Case

DAY = date(2026, 3, 14)
SETTINGS = {"screen_text": {"engine": "tesseract"}}
SECRET = "north-Shelves-26"
HAD, LACKS = (f"Notes - password: {one}" for one in (SECRET, "[password left out]"))


class LeftOut(Case):
    """Ten minutes of work, and fifty in which a note with a password stands on the screen."""

    def lay(self) -> None:
        laid(self.store, "acme", self.times("0 10"), "booking-rules.md - Editor")
        laid(self.store, "acme", self.times("10 60"), HAD, still=True)

    def day(self, words: int = 0) -> dict:
        return self.store.work.day("acme", DAY, self.by, SETTINGS, self.now, words)

    def test_the_day_stays_as_it_is_while_the_records_are_gone_over(self):
        """The newest recording comes first. So in between one half of a screen that stood still has
        the password, and the other half lacks it."""
        with by_an_older_jobos():
            self.lay()
        texts = self.store.screen_text
        texts.kept["screen_text"] = texts.kept["screen_text"]._replace(at_once=1)

        def shape() -> dict:
            return {**self.day(), "unnamed": [{**one, "head": None}
                                              for one in self.day()["unnamed"]]}

        was, steps = shape(), 0
        self.assertEqual([one[2] for one in was["aside"]], ["still"])
        while texts.renew():
            steps += 1
            self.assertEqual(shape(), was, f"behind {steps} recordings")
        self.assertEqual(steps, 10)

    def test_no_answer_has_what_was_left_out(self):
        self.lay()
        given = self.day(12000)
        self.assertIn(LACKS, "\n".join(row for one in given["unnamed"] for row in one["rows"]))
        piece, _ = work_names.put(
            self.store, "acme", "person", [(first, last) for _, first, last in self.times("0 60")],
            self.by, SETTINGS, self.now, "command", title="Notes for the shelves")
        found = self.store.work.piece("acme", str(piece), self.by, SETTINGS, self.now)
        self.assertEqual(found["stopped"]["head"], LACKS)
        hours = self.store.work.hours("acme", DAY, DAY, self.by, SETTINGS, self.now)
        for answer in (given, found, hours, self.day()):
            self.assertNotIn(SECRET, json.dumps(answer))
