"""What the documents say of the secrets that are left out of the words on the screens, held against
the code: the marks, the makers of the keys, the names behind which a value counts, the examples,
the ways in which people write a password, and how long it takes until the words that are there
already are gone over again."""

import random
import re
import unittest

from jobos import ring
from jobos.server import screen_text, scrub, text_pass, variables
from tests import secret_examples as made
from tests.documents import fenced, flat, read

NUMBERS = {3: "three", 5: "five", 8: "eight"}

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
        self.assertEqual(given, 7)
        self.says(f"counts where it has {NUMBERS[scrub.SHORT]} characters or more")

    def test_the_word_for_password_counts_in_the_languages_that_are_named(self):
        value = made.run(random.Random(self.id()), 20)
        [named] = re.findall("the word for it in ([^;]+);", self.rows["[password left out]"])
        self.assertEqual(re.split(", | or ", named), list(WORDS))
        for language, word in WORDS.items():
            with self.subTest(language=language):
                self.assertEqual(scrub.cleaned([f"{word}: {value}"]),
                                 [f"{word}: [password left out]"])

    def test_a_private_key_is_known_in_the_two_ways_that_are_named(self):
        first, *lines, last = made.private_key(random.Random(self.id()))
        self.assertIn("where the first or the last line of that key is on the screen too, or "
                      f"{NUMBERS[scrub.BLOCK]} whole lines of it are", self.rows["[key left out]"])
        for shown in ([first, lines[0]], [lines[0], last], lines[:scrub.BLOCK]):
            with self.subTest(shown=len(shown)):
                self.assertIn("[key left out]", scrub.cleaned(shown))
        self.assertEqual(scrub.cleaned(lines[:2]), lines[:2])
        self.says("lose their lines, because those of a private key look the same")

    def test_a_key_goes_from_each_place_that_is_named(self):
        value = made.run(random.Random(self.id()), scrub.LONG)
        [found] = re.findall("(?s)A key and a token also go (.+?)\n\n", self.section)
        names = dict(zip(re.findall("`([^`]+)`", found), ("[key left out]", "[token left out]")))
        self.assertEqual(len(names), 2)
        self.says(f"{NUMBERS[scrub.APART]} other lines between the two. What stands there has to "
                  f"look as if a program had made it: {scrub.LONG} characters or more")
        for name, mark in names.items():
            with self.subTest(name=name):
                self.assertEqual(scrub.cleaned([f"{name} {value}"]), [f"{name} {mark}"])
                for between in range(scrub.APART + 2):
                    self.assertEqual(scrub.cleaned([name, *["Notes"] * between, value])[-1],
                                     mark if between <= scrub.APART else value)

    def test_a_password_goes_from_each_place_that_is_named(self):
        mark = "[password left out]"
        value = made.password(random.Random(self.id()))
        [found] = re.findall("(?s)People write a password (.+?)\n\n", self.section)
        ways = re.findall(r"`([^`]*\.\.\.)`", found)
        self.assertEqual(len(ways), 8)
        for way in ways:
            with self.subTest(way=way):
                self.assertEqual(scrub.cleaned([way.replace("...", value)]),
                                 [way.replace("...", mark)])
        self.says(f"with up to {NUMBERS[scrub.BELOW]} other lines between the two")
        for between in range(scrub.BELOW + 2):
            shown = ["Password", *["Notes"] * between, value]
            with self.subTest(between=between):
                self.assertEqual(scrub.cleaned(shown)[-1],
                                 mark if between <= scrub.BELOW else value)
        self.says("behind the name and a colon, as in `password: sunshine`")
        self.assertEqual(scrub.cleaned(["password: sunshine"]), [f"password: {mark}"])
        self.assertEqual(scrub.cleaned(["password:", "sunshine"]), ["password:", mark])

    def test_the_words_of_every_day_are_those_that_are_named(self):
        self.says("Behind one of them in a sentence a password needs a digit or a sign.")
        [(words, line)] = re.findall("(`clave`[^.]+?) mean other things as well, as in `([^`]+)`",
                                     " ".join(self.section.split()))
        self.assertEqual(scrub.cleaned([line]), [line])
        named = re.findall("`([^`]+)`", words)
        for word in named:
            for value, left in (("LinkedIn", "LinkedIn"), ("LinkedIn2", "[password left out]")):
                with self.subTest(word=word, value=value):
                    self.assertEqual(scrub.cleaned([f"nuestra {word}: {value}"]),
                                     [f"nuestra {word}: {left}"])
        self.assertEqual(
            [word for word in map(str.lower, (*WORDS.values(), "clave"))
             if scrub._EVERY_DAY.match(word)],
            ["parola d'ordine", "has\u0142o", "\u015fifre", "clave"])

    def test_what_is_said_to_stay_does(self):
        self.says("`the password is sunshine` looks like `the password is required`")
        value = made.password(random.Random(self.id()))
        for line in ("password notes-2026.md", "password v2.14.0-rc.1", "password db01.example.com",
                     "the password is sunshine", "the password is required", "mysql -psunshine",
                     "Passwort: sonnenschein", "the password is blue-horse-lamp",
                     f"admin  {value}", f"{value} is the password", f"parole: {value}",
                     f"shoptool -p {value}", "API key " + "0123456789abcdef" * 2):
            with self.subTest(line=line):
                self.assertEqual(scrub.cleaned([line]), [line])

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

    def test_how_long_it_takes_to_go_over_the_words_of_a_year(self):
        self.says("in a year of working days take a little more than half an hour")
        recordings = 250 * 8 * 3600 / ring.PERIOD
        minutes = recordings / screen_text.RENEWED * text_pass.LOOK / 60
        self.assertTrue(30 < minutes < 40, minutes)
        self.assertIn(f"the newest first and {screen_text.RENEWED} recordings at each look",
                      flat("ARCHITECTURE.md"))


if __name__ == "__main__":
    unittest.main()
