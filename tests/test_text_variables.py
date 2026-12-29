"""That the passwords, keys and tokens which a person keeps in JobOS for a job are left out of the
words on the screens of that job: which variables these are (`variables.Variables.secret`), and that
their values go nowhere else."""

import contextlib
import itertools
import random
import unittest
from unittest import mock

from jobos.server import screen_text, scrub, text_pass
from jobos.server.store import Store
from tests import secret_examples as made
from tests import test_text_store, text_pass_case
from tests.test_text_renewed import by_an_older_jobos
from tests.test_text_store import P, T0, line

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
        # Both ways, because the identifier of either pairing can be the greater one.
        theirs = self.paired("laptop", "other")
        self.assertEqual(self.secret(), {"default-of-acme", "dev-of-acme", "prod-of-acme"})
        self.assertEqual(self.secret(theirs), {"default-of-other"})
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
        self.assertEqual(self.texts.renew(), 1)
        self.assertEqual(self.texts_of(ours), [f"it is {LEFT_OUT}"])
        self.assertEqual(self.texts_of(others), [f"it is {self.value}"])


class WhenTheyChange(test_text_store.Case):
    """The words that are there are gone over again when a value comes that was not left out."""

    def setUp(self):
        super().setUp()
        self.first, self.second = (made.run(random.Random(self.id() + at), 14) for at in "ab")
        self.texts.kept["screen_text"] = self.texts.kept["screen_text"]._replace(at_once=2)
        self.recordings = []
        for place in range(3):
            begun = self.recorded(T0 + place * P)
            self.read(begun, [line(f"it is {self.first}"), line(f"or {self.second}", top=300)])
            self.recordings.append(begun)

    def renew(self, steps: int = 3) -> int:
        return sum(self.texts.renew() for _ in range(steps))

    def shown(self) -> list[list[str]]:
        return [[one["text"] for one in self.lines(begun)[0]] for begun in self.recordings]

    def revision(self, name: str) -> int:
        return self.store.variables.value("acme", "default", name)[1]

    def nothing_is_opened(self) -> None:
        with mock.patch.object(screen_text, "_opened", side_effect=AssertionError("opened")):
            self.renew()

    def test_one_that_is_added_or_gets_another_value(self):
        self.assertEqual(self.renew(), 0)
        added(self.store, "SHOP_PASSWORD", self.first)
        self.assertEqual(self.renew(), 3)
        self.assertEqual(self.shown(), [[f"it is {LEFT_OUT}", f"or {self.second}"]] * 3)
        self.nothing_is_opened()
        self.store.variables.set("acme", "default", "SHOP_PASSWORD", "page",
                                 self.revision("SHOP_PASSWORD"), self.second)
        self.assertEqual(self.renew(), 3)
        self.assertEqual(self.shown(), [[f"it is {LEFT_OUT}", f"or {LEFT_OUT}"]] * 3)

    def test_one_that_comes_while_the_rows_are_gone_over(self):
        added(self.store, "SHOP_PASSWORD", self.first)
        self.assertEqual(self.renew(1), 2)
        added(self.store, "MAIL_TOKEN", self.second)
        self.assertEqual(self.renew(1), 2, "the newest again")
        self.renew(1)
        self.assertEqual(self.shown(), [[f"it is {LEFT_OUT}", f"or {LEFT_OUT}"]] * 3)

    def test_one_that_comes_in_the_middle_of_a_step(self):
        added(self.store, "SHOP_PASSWORD", self.first)
        cleaned = scrub.cleaned

        def meanwhile(*given):
            if len(self.store.variables.listed("acme")[0]["variables"]) == 1:
                added(self.store, "MAIL_TOKEN", self.second)
            return cleaned(*given)

        with mock.patch.object(scrub, "cleaned", side_effect=meanwhile):
            self.renew(1)
        self.renew(3)
        self.assertEqual(self.shown(), [[f"it is {LEFT_OUT}", f"or {LEFT_OUT}"]] * 3)

    def test_one_that_is_not_secret_makes_no_difference(self):
        self.renew()
        added(self.store, "SHOP_HOST", self.first)
        added(self.store, "SHOP_PASSWORD", self.first[:7])
        self.nothing_is_opened()

    def test_one_that_goes_or_is_secret_no_longer_brings_no_word_back(self):
        added(self.store, "SHOP_PASSWORD", self.first)
        added(self.store, "MAIL_TOKEN", self.second)
        self.renew()
        self.store.variables.remove("acme", "default", "MAIL_TOKEN", "page",
                                    self.revision("MAIL_TOKEN"))
        self.store.variables.set("acme", "default", "SHOP_PASSWORD", "page",
                                 self.revision("SHOP_PASSWORD"), "short")
        self.nothing_is_opened()
        self.assertEqual(self.shown(), [[f"it is {LEFT_OUT}", f"or {LEFT_OUT}"]] * 3)

    def test_one_that_comes_after_another_went(self):
        added(self.store, "MAIL_TOKEN", self.second)
        self.renew()
        self.store.variables.remove("acme", "default", "MAIL_TOKEN", "page",
                                    self.revision("MAIL_TOKEN"))
        self.renew()
        added(self.store, "SHOP_PASSWORD", self.first)
        self.assertEqual(self.renew(), 3)
        self.assertEqual(self.shown(), [[f"it is {LEFT_OUT}", f"or {LEFT_OUT}"]] * 3)


class WhereItGoes(text_pass_case.Reading):
    def test_the_server_leaves_out_what_a_command_adds_beside_it(self):
        value = made.run(random.Random(self.id()), 14)
        name = self.recorded()
        self.looks()
        self.child.reads((0, value), (10000, "Notes"))
        self.child.is_done()
        self.looks(2)
        self.assertEqual(self.read(name), {0: value, 10000: "Notes"})
        with contextlib.closing(Store(self.store.path)) as command:
            added(command, "SHOP_ADMIN_PASSWORD", value)
        self.looks()
        self.assertEqual(self.read(name), {0: LEFT_OUT, 10000: "Notes"})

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
