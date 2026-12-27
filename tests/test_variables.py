"""The environment variables of a job (`jobos.server.variables`): the rules for a name and for a
value."""

import unittest

from jobos.server import variables

NAME = ("{} is no name for a variable: it takes letters, digits and underscores, 128 at the most, "
        "and no digit in front")
ENVIRONMENT = ("{} is no name for an environment: it takes lower-case letters, digits and "
               "hyphens, 32 at the most, and no hyphen in front")
DESCRIPTION = "a description is one line of 500 characters at the most"

SCRIPTS = "\u0416\u05d0\u0e01\u4e2d\U0001f511"
"""Single characters of several scripts and a sign beyond the basic plane."""

BREAKS = "\n\r\v\f\x1c\x1d\x1e\x85\u2028\u2029"
"""Every character at which a line of text can end."""

NO_TEXT = ((None, "null"), (5, "5"), (True, "true"), (["A"], '["A"]'))
"""What a request can hold where a text is due, and how JSON writes it."""


class TheRules(unittest.TestCase):
    def test_a_name_has_letters_digits_and_underscores_and_128_characters_at_the_most(self):
        for name in ("A", "z", "_", "a1", "DB_HOST", "_0", "A" * 128):
            self.assertIsNone(variables.bad_name(name), name)
        for name in ("3DB", "A" * 129, "DB-HOST", "DB.HOST", "DB=HOST", "$A", "\u00e9", "\uff21",
                     "A\u0663"):
            with self.subTest(name=name[:9]):
                self.assertEqual(variables.bad_name(name), NAME.format(name))

    def test_an_environment_has_lower_case_letters_digits_and_hyphens_and_32_at_the_most(self):
        for name in ("default", "dev", "0", "a-", "stage-1", "a" * 32):
            self.assertIsNone(variables.bad_environment(name), name)
        for name in ("Dev", "deV", "-dev", "a" * 33, "de_v", "de.v", "\u00e9", "a\u0663"):
            with self.subTest(name=name):
                self.assertEqual(variables.bad_environment(name), ENVIRONMENT.format(name))

    def test_a_name_that_could_not_be_seen_in_the_sentence_is_written_as_json_writes_it(self):
        for given, shown in (("", '""'), ("a b", '"a b"'), ("a ", '"a "'), ("a\n", '"a\\n"'),
                             ("\na", '"\\na"'), ("a\x1b[2J", '"a\\u001b[2J"'),
                             ("a\0", '"a\\u0000"'), ("a\u2028", '"a\\u2028"'),
                             ("a\ud83d", '"a\\ud83d"'), *NO_TEXT):
            with self.subTest(given=given):
                self.assertEqual(variables.bad_name(given), NAME.format(shown))
                self.assertEqual(variables.bad_environment(given), ENVIRONMENT.format(shown))

    def test_a_value_is_any_text_of_12_KiB_in_utf_8_and_may_be_empty(self):
        for value in ("", " ", "a b\"c'd", BREAKS, SCRIPTS, "\x01\x1b\x7f", "x" * 12_288,
                      "\u00e9" * 6_144, "\u4e2d" * 4_096, "\U0001f511" * 3_072):
            self.assertIsNone(variables.bad_value("QUERY", value), ascii(value[:9]))
        for value, size in (("x" * 12_289, "12,289"), ("\u00e9" * 6_144 + "x", "12,289"),
                            ("\u4e2d" * 4_097, "12,291"), ("x" * 13_204, "13,204")):
            self.assertEqual(variables.bad_value("QUERY", value),
                             f"the value of QUERY has {size} bytes, and 12,288 are the most")

    def test_a_value_that_no_environment_can_hold_is_refused_and_not_shown(self):
        for value in ("\0", "one\0two", "\0" * 20_000):
            self.assertEqual(variables.bad_value("QUERY", value), "the value of QUERY holds a NUL "
                             "character, which no environment can hold")
        for value in ("one\ud83d", "\udd11", "\ud83d" * 20_000):
            self.assertEqual(variables.bad_value("QUERY", value), "the value of QUERY holds half "
                             "of a surrogate pair, which is no text")
        for value, _ in NO_TEXT:
            self.assertEqual(variables.bad_value("QUERY", value), "the value of QUERY is no text")

    def test_a_description_is_one_line_of_500_characters(self):
        for text in ("", "the test database", " ", "x" * 500, "\U0001f511" * 500, SCRIPTS):
            self.assertIsNone(variables.bad_description(text), text[:9])
        for text in ("x" * 501, "one\ud83d", *(value for value, _ in NO_TEXT),
                     *(form.format(end) for end in BREAKS for form in ("one{}two", "one{}", "{}"))):
            with self.subTest(text=text):
                self.assertEqual(variables.bad_description(text), DESCRIPTION)


if __name__ == "__main__":
    unittest.main()
