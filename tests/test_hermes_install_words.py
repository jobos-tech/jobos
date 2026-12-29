"""The word that `--evening` and `--deliver` of `jobos hermes install` take for none: `off`, however
it is written, and no other."""

import unittest

from tests import test_hermes_install as their

NONE = ("none", "no", "false", "null", "nil", "0")
"""What a person can write in the place of `off`."""


def cases(word):
    """A word in three cases of its letters."""
    return word, word.capitalize(), word.upper()


class Words(their.Install):
    """The computer of `tests/test_hermes_install.py`, with its stand-in for `hermes`. The tests of
    that module are run there and not here a second time."""

    def install(self, *words):
        return self.run_command("hermes", "install", "acme", *words)

    def assertRefused(self, given, says):
        """It is wrong usage, which is said in this one line, and nothing is copied or set."""
        self.assertEqual(given, (2, "", f"jobos: {says}\n"))
        self.assertFalse((self.root / "calls.json").exists(), "Hermes was asked")
        self.assertFalse((self.root / "plugins").exists(), "the plugin was copied")

    def test_off_is_taken_in_any_case_of_its_letters(self):
        for option, key, written, line in (
                ("--evening", "evening", "", "The daily pass is off "),
                ("--deliver", "deliver", "local", "No message is sent when a daily pass is done")):
            for word in (*cases("off"), "oFf"):
                with self.subTest(option=option, word=word):
                    self.install("--evening", "18:30", "--deliver", "telegram")
                    code, out, err = self.install(option, word)
                    self.assertEqual((code, err, self.set_to()[key]), (0, "", written))
                    [said] = their.without_meetings(out).splitlines()[2:]
                    self.assertTrue(said.startswith(line), said)

    def test_another_word_for_none_is_refused_for_a_delivery_and_off_is_named(self):
        """Hermes takes none of them so. The daily job would go on with its messages, or have a
        target that is not there."""
        for each in NONE:
            for word in cases(each):
                with self.subTest(word=word):
                    self.assertRefused(
                        self.install("--evening", "18:30", "--deliver", word),
                        f"--deliver takes the word off for sending no message, and not {word!r}.")

    def test_another_word_for_none_is_no_time_of_day_and_off_is_named(self):
        for each in NONE:
            for word in cases(each):
                with self.subTest(word=word):
                    self.assertRefused(
                        self.install("--evening", word),
                        "--evening takes a time of day written HH:MM, such as 18:30, or the word "
                        f"off. It was given {word!r}.")

    def test_a_target_that_holds_such_a_word_is_a_target(self):
        for target in ("telegram:0", "discord:#no", "bot-chat:nil", "none-such", "nobody", "offers",
                       "telegram:off"):
            with self.subTest(target=target):
                code, _, err = self.install("--deliver", target)
                self.assertEqual((code, err, self.set_to()["deliver"]), (0, "", target))


for _name in dir(their.Install):
    if _name.startswith("test_"):
        setattr(Words, _name, None)


if __name__ == "__main__":
    unittest.main()
