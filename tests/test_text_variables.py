"""That the passwords, keys and tokens which a person keeps in JobOS for a job are left out of the
words on the screens of that job: which variables these are (`variables.Variables.secret`), and that
their values go nowhere else."""

import itertools
import random
import unittest
from unittest import mock

from jobos.server import scrub, text_pass
from tests import secret_examples as made
from tests import test_text_store, text_pass_case
from tests.test_text_renewed import by_an_older_jobos
from tests.test_text_store import line

LEFT_OUT = "[variable left out]"


def added(store, name: str, value: str, environment: str = "default", job: str = "acme") -> None:
    store.variables.set(job, environment, name, "page", 0, value)


class WhichTheyAre(test_text_store.Case):
    def secret(self, client=None) -> set[str]:
        return set(self.store.variables.secret((client or self.studio).id))

    def test_the_end_of_the_name_says_it(self):
        names = ("DB_PASSWORD", "GITHUB_TOKEN", "CLIENT_SECRET", "MAIL_API_KEY", "shop_password",
                 "Deploy_Key", "PASSWORD", "TOKEN", "_KEY")
        for number, name in enumerate(names):
            added(self.store, name, f"secret-{number}")
        for name in ("DB_HOST", "KEYBOARD", "MONKEY", "PASSWORD_FILE", "TOKENS", "KEY_ID", "PASS",
                     "BYPASSWORD"):
            added(self.store, name, f"other {name}")
        self.assertEqual(self.secret(), {f"secret-{number}" for number in range(9)})

    def test_it_has_eight_characters_at_the_least(self):
        for name, value in (("A_KEY", ""), ("B_KEY", "1234567"), ("C_KEY", "12345678"),
                            ("D_KEY", "\u00e4\u00f6\u00fc\u00df" * 2), ("E_KEY", "\u00e4" * 7)):
            added(self.store, name, value)
        self.assertEqual(self.secret(), {"12345678", "\u00e4\u00f6\u00fc\u00df" * 2})
        self.assertEqual(scrub.SHORT, 8, "the value behind a name has as many")

    def test_those_of_every_environment_and_of_no_other_job(self):
        self.store.add_job("other")
        for environment, job in (("default", "acme"), ("dev", "acme"), ("prod", "acme"),
                                 ("default", "other")):
            added(self.store, "DB_PASSWORD", f"{environment}-of-{job}", environment, job)
        self.assertEqual(self.secret(), {"default-of-acme", "dev-of-acme", "prod-of-acme"})
        self.assertEqual(self.secret(self.paired("laptop", "other")), {"default-of-other"})
        self.assertEqual(self.store.variables.secret("c_nobody"), [])


class WhatIsLeftOut(test_text_store.Case):
    def setUp(self):
        super().setUp()
        self.value = made.run(random.Random(self.id()), 14)
        added(self.store, "SHOP_ADMIN_PASSWORD", self.value, "prod")

    def texts_of(self, begun: dict) -> list[str]:
        return [one["text"] for one in self.lines(begun)[0]]

    def test_it_goes_wherever_it_is_read_exactly(self):
        begun = self.recorded()
        self.read(begun, [line(self.value), line(f"it is{self.value}, I think", top=300),
                          line(f"{self.value[:-1]} {self.value.swapcase()}", top=400)])
        self.assertEqual(self.texts_of(begun), [
            LEFT_OUT, f"it is{LEFT_OUT}, I think", f"{self.value[:-1]} {self.value.swapcase()}"])
        self.assertEqual(self.row(begun)["words"].split("\n")[:4], ["it", "is", ",", "i"])

    def test_it_stays_on_the_screens_of_another_job(self):
        self.store.add_job("other")
        begun = self.recorded(client=self.paired("laptop", "other"))
        self.read(begun, [line(self.value)])
        self.assertEqual(self.texts_of(begun), [self.value])

    def test_the_form_of_a_key_says_more(self):
        key = made.keys(random.Random(self.id()))["ghp_"]
        added(self.store, "GITHUB_TOKEN", key)
        begun = self.recorded()
        self.read(begun, [line(f"new: {key}")])
        self.assertEqual(self.texts_of(begun), ["new: [key left out]"])

    def test_the_words_that_are_there_already_lose_it_too(self):
        self.store.add_job("other")
        theirs = self.paired("laptop", "other")
        with by_an_older_jobos():
            ours, others = self.recorded(), self.recorded(client=theirs)
            for begun in (ours, others):
                self.read(begun, [line(f"it is {self.value}")])
        self.assertEqual(self.texts.renew(), (1, False))
        self.assertEqual(self.texts_of(ours), [f"it is {LEFT_OUT}"])
        self.assertEqual(self.texts_of(others), [f"it is {self.value}"])


class WhereItGoes(text_pass_case.Reading):
    def test_no_value_is_in_the_log_where_a_look_fails(self):
        value = made.run(random.Random(self.id()), 14)
        added(self.store, "SHOP_ADMIN_PASSWORD", value)
        self.recorded()
        self.looks()
        self.child.reads((0, value))
        said = text_pass_case.Said(self)
        one_look = mock.Mock(**{"is_set.side_effect": [False, True]})
        # What was read is taken over once more when the thread ends, and that goes well.
        comes = itertools.chain([ValueError(f"{value} is wrong")], itertools.repeat(()))
        with mock.patch.object(scrub, "_known", side_effect=comes) as asked:
            self.reading.run(one_look, 0)
        self.assertEqual(asked.call_args_list[0], mock.call(value, [value]))
        self.assertEqual(len(said.of("failed (ValueError)")), 1)
        self.assertNotIn(value, "\n".join(said.lines))

    def test_the_process_that_reads_is_given_none(self):
        value = made.run(random.Random(self.id()), 14)
        added(self.store, "SHOP_ADMIN_PASSWORD", value)
        self.recorded()
        self.looks()
        self.assertNotIn(value, (self.work / text_pass.TASK).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
