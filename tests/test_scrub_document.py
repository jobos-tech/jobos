"""What the documents say of the secrets that are left out of the words on the screens, held against
the code: the marks, the makers of the keys, the names behind which a value counts, the examples,
and how long it takes until the words that are there already are gone over again."""

import random
import re
import unittest

from jobos import ring
from jobos.server import screen_text, scrub, text_pass, variables
from tests import secret_examples as made
from tests.documents import fenced, flat, read

NUMBERS = {8: "eight"}

WORDS = {"German": "Passwort", "French": "Mot de passe", "Spanish": "Contrase\u00f1a",
         "Portuguese": "Senha", "Italian": "Parola d'ordine", "Dutch": "Wachtwoord",
         "Polish": "Has\u0142o", "Turkish": "\u015eifre"}


class WhatTheGuideSays(unittest.TestCase):
    def setUp(self):
        [self.section] = re.findall(r"(?ms)^## What is left out of the words\n(.*?)^## ",
                                    read("docs/screen-words.md"))
        self.rows = dict(re.findall(r"(?m)^\| `(\[[a-z ]+ left out\])` \| (.+) \|$", self.section))

    def says(self, sentence: str) -> None:
        self.assertIn(sentence, " ".join(self.section.split()))

    def test_the_table_has_every_mark(self):
        self.assertEqual(list(self.rows), [f"[{kind} left out]" for kind in scrub.KINDS])

    def test_it_names_the_makers_whose_keys_are_known(self):
        [keys] = re.findall("^a key of (.+?), which ", self.rows["[key left out]"])
        self.assertEqual({name.lower() for name in re.split(", | or ", keys)},
                         {key.form.name for key in scrub._KEYS if key.form.kind == scrub.KEY})

    def test_a_value_counts_behind_each_name_that_is_given(self):
        value = made.run(random.Random(self.id()), 20)
        given = 0
        for mark, what in self.rows.items():
            for name in re.findall("`([^`]+)`", what.partition("stood behind")[2]):
                sign = " " if " " in name else ": "
                with self.subTest(name=name):
                    self.assertEqual(scrub.cleaned([name + sign + value]), [name + sign + mark])
                    given += 1
        self.assertEqual(given, 5)
        self.says(f"counts where it has {NUMBERS[scrub.SHORT]} characters or more")

    def test_the_word_for_password_counts_in_the_languages_that_are_named(self):
        value = made.run(random.Random(self.id()), 20)
        [named] = re.findall("the word for it in ([^;]+);", self.rows["[password left out]"])
        self.assertEqual(re.split(", | or ", named), list(WORDS))
        for language, word in WORDS.items():
            with self.subTest(language=language):
                self.assertEqual(scrub.cleaned([f"{word}: {value}"]),
                                 [f"{word}: [password left out]"])

    def test_the_names_of_the_variables_end_in_what_is_given(self):
        ends = re.findall("[a-z]{3,}", variables._SECRET.pattern)
        self.assertEqual(re.findall("`([A-Z]+)`", self.rows["[variable left out]"]),
                         [end.upper() for end in ends])
        for end in ends:
            self.assertIn(f"`{end.upper()}`", read("docs/job.md"))

    def test_the_examples_are_lines_as_they_are_kept(self):
        lines, _ = fenced(self.section)
        self.assertEqual(scrub.cleaned(lines), lines)
        self.assertEqual([line for line in lines if scrub.unmarked(line) == line], [])
        self.says("`password: sunshine` can be a sentence too")
        self.assertEqual(scrub.cleaned(["password: sunshine"]), ["password: sunshine"])

    def test_how_long_it_takes_to_go_over_the_words_of_a_year(self):
        self.says("in a year of working days take a little more than half an hour")
        recordings = 250 * 8 * 3600 / ring.PERIOD
        minutes = recordings / screen_text.RENEWED * text_pass.LOOK / 60
        self.assertTrue(30 < minutes < 40, minutes)
        self.assertIn(f"the newest first and {screen_text.RENEWED} recordings at each look",
                      flat("ARCHITECTURE.md"))


if __name__ == "__main__":
    unittest.main()
