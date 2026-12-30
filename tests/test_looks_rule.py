"""When a conversation is looked at (`jobos.server.looks.standing`): each row of the rule on both
sides of its border, and which row goes before which."""

import dataclasses
import unittest

from jobos.server import looks
from jobos.server.looks import NUMBERS, SENTENCES, Numbers, standing

NOW = 1_800_000_000.0
MINUTE, HOUR = 60, 3600

ORDER = ("asked", "old", "tried", "writing", "live", "away", "enough", "limit", "nobody", "busy",
         "due")
"""The words in the order of the rule."""


def given(**more) -> dict:
    """A task that is due, with what is known of its chat and its job. A key of `more` is one of
    the three and its key, such as `task_filed`, with a value of another kind."""
    found = {
        "task": {"asked": False, "filed": NOW - 5 * MINUTE, "tries": 0},
        "chat": {"theirs": NOW - 5 * MINUTE, "waits": NOW - 5 * MINUTE, "own": None, "looks": 0,
                 "busy": False},
        "job": {"there": NOW - MINUTE, "asked": NOW - 20, "since": NOW - 24 * HOUR, "looks": 0,
                "most": 20, "busy": 0}}
    for name, value in more.items():
        part, _, key = name.partition("_")
        if key not in found[part]:
            raise KeyError(name)
        found[part][key] = value
    return found


HOLDS = {
    "old": {"task_filed": NOW - 100 * HOUR, "job_since": NOW - 200 * HOUR},
    "tried": {"task_tries": 2},
    "writing": {"chat_theirs": NOW - 1, "chat_waits": NOW - 1},
    "live": {"chat_own": NOW - 1},
    "away": {"job_there": None},
    "enough": {"chat_looks": 6},
    "limit": {"job_looks": 20},
    "nobody": {"job_asked": None},
    "busy": {"job_busy": 2},
}
"""What makes each row fit that holds a look back."""


class Rule(unittest.TestCase):
    def word(self, numbers=NUMBERS, **more) -> str:
        return standing(**given(**more), now=NOW, numbers=numbers)

    def border(self, word, before, behind, numbers=NUMBERS):
        """The row of `word` fits what `behind` says and not what `before` says."""
        self.assertEqual([self.word(numbers, **before), self.word(numbers, **behind)],
                         ["due", word])

    # One row after the other

    def test_what_nothing_holds_back_is_due(self):
        self.assertEqual(self.word(), "due")

    def test_what_he_asked_for_goes_first(self):
        self.border("asked", {"task_asked": False}, {"task_asked": True})

    def test_a_task_is_old_after_three_days(self):
        since = {"job_since": NOW - 100 * HOUR}
        self.border("old", {"task_filed": NOW - 72 * HOUR, **since},
                    {"task_filed": NOW - 72 * HOUR - 1, **since})

    def test_a_task_that_was_there_when_an_agent_asked_for_the_first_time_is_old(self):
        filed = NOW - 5 * MINUTE
        self.border("old", {"job_since": filed - 1}, {"job_since": filed})

    def test_every_task_is_old_where_no_agent_ever_asked(self):
        """The first question comes after all that is there."""
        self.assertEqual(self.word(job_since=None, job_asked=None), "old")

    def test_a_task_is_tried_twice(self):
        self.border("tried", {"task_tries": 1}, {"task_tries": 2})

    def test_somebody_may_still_be_writing_for_a_minute(self):
        waits = {"chat_waits": NOW - 299}
        self.border("writing", {"chat_theirs": NOW - 60, **waits},
                    {"chat_theirs": NOW - 59, **waits})

    def test_who_never_stops_writing_is_waited_for_five_minutes(self):
        theirs = {"chat_theirs": NOW - 1}
        self.border("writing", {"chat_waits": NOW - 300, **theirs},
                    {"chat_waits": NOW - 299, **theirs})

    def test_he_is_in_a_chat_for_ten_minutes_after_he_wrote_there(self):
        self.border("live", {"chat_own": NOW - 600}, {"chat_own": NOW - 599})

    def test_what_he_wrote_by_a_clock_that_is_far_ahead_says_nothing(self):
        """The same holds for the messages of the others, which would never be settled."""
        self.border("live", {"chat_own": NOW + 600}, {"chat_own": NOW + 599})
        self.border("writing", {"chat_theirs": NOW + 60, "chat_waits": NOW},
                    {"chat_theirs": NOW + 59, "chat_waits": NOW})

    def test_he_is_away_when_nothing_was_recorded_for_half_an_hour(self):
        self.border("away", {"job_there": NOW - 1800}, {"job_there": NOW - 1801})

    def test_he_is_away_where_nothing_was_ever_recorded(self):
        self.assertEqual(self.word(job_there=None), "away")

    def test_a_recording_that_ends_far_ahead_does_not_say_that_he_is_there(self):
        """The server's clock was put back. It is known only once the next recording comes."""
        self.border("away", {"job_there": NOW + 1800}, {"job_there": NOW + 1801})

    def test_a_chat_has_six_looks_a_day(self):
        self.border("enough", {"chat_looks": 5}, {"chat_looks": 6})

    def test_a_job_has_as_many_looks_a_day_as_is_set(self):
        for most in (1, 20, 100):
            with self.subTest(most=most):
                self.border("limit", {"job_looks": most - 1, "job_most": most},
                            {"job_looks": most, "job_most": most})

    def test_nothing_is_looked_at_by_itself_where_the_number_is_none(self):
        self.assertEqual(self.word(job_most=0), "limit")

    def test_nobody_asks_two_minutes_after_the_last_question(self):
        self.border("nobody", {"job_asked": NOW - 120}, {"job_asked": NOW - 121})

    def test_nobody_asks_where_the_last_question_lies_far_ahead(self):
        self.border("nobody", {"job_asked": NOW + 120}, {"job_asked": NOW + 121})

    def test_two_looks_of_a_job_are_at_work_at_once(self):
        self.border("busy", {"job_busy": 1}, {"job_busy": 2})

    def test_one_look_of_a_chat_is_at_work_at_once(self):
        self.border("busy", {"chat_busy": False}, {"chat_busy": True, "job_busy": 1})

    # Which goes before which

    def test_the_first_row_that_fits_is_the_answer(self):
        rows = [word for word in ORDER if word in HOLDS]
        self.assertEqual(len(rows), len(ORDER) - 2, "but for `asked` and `due`")
        for number, word in enumerate(rows):
            behind = {key: value for later in reversed(rows[number:])
                      for key, value in HOLDS[later].items()}
            with self.subTest(word=word):
                self.assertEqual(self.word(**HOLDS[word]), word, "by itself")
                self.assertEqual(self.word(**behind), word, "with every row behind it")

    def test_only_two_rows_hold_up_what_he_asked_for(self):
        """Neither his absence nor the number of the day does: he said himself that he wants it."""
        for word, more in HOLDS.items():
            with self.subTest(word=word):
                self.assertEqual(self.word(task_asked=True, **more),
                                 word if word in ("nobody", "busy") else "asked")
        self.assertEqual(self.word(task_asked=True, **HOLDS["busy"], **HOLDS["nobody"]), "nobody")

    # The numbers and the words

    def test_the_numbers_are_those_that_the_rule_was_made_with(self):
        self.assertEqual(dataclasses.asdict(NUMBERS), {
            "settled": 60, "longest": 300, "live": 600, "there": 1800, "recent": 259_200,
            "asked": 120, "each": 6, "at_once": 2, "tries": 2, "try_seconds": 600})
        self.assertEqual(Numbers(), NUMBERS)

    def test_a_script_can_put_another_number_in_the_place_of_each(self):
        """Every number but the length of a try, which no row asks for, moves its own border."""
        moved = {
            "settled": {"chat_theirs": NOW - 200, "chat_waits": NOW - 250},
            "longest": {"chat_theirs": NOW - 1, "chat_waits": NOW - 400},
            "live": {"chat_own": NOW - 700}, "there": {"job_there": NOW - 1000},
            "recent": {"task_filed": NOW - 2 * HOUR}, "asked": {"job_asked": NOW - 100},
            "each": {"chat_looks": 4}, "at_once": {"job_busy": 1}, "tries": {"task_tries": 1}}
        other = {"settled": 240, "longest": 600, "live": 900, "there": 900, "recent": HOUR,
                 "asked": 60, "each": 4, "at_once": 1, "tries": 1}
        words = {"settled": "writing", "longest": "writing", "live": "live", "there": "away",
                 "recent": "old", "asked": "nobody", "each": "enough", "at_once": "busy",
                 "tries": "tried"}
        self.assertEqual(set(moved) | {"try_seconds"}, set(dataclasses.asdict(NUMBERS)))
        for name, more in moved.items():
            with self.subTest(number=name):
                self.assertEqual(self.word(**more), "due")
                self.assertEqual(self.word(Numbers(**{name: other[name]}), **more), words[name])

    def test_each_word_has_its_sentence(self):
        self.assertEqual(tuple(SENTENCES), ORDER)
        self.assertEqual(SENTENCES["old"],
                         "Older than three days, or from before your agent drafted replies.")
        self.assertEqual((NUMBERS.recent, NUMBERS.tries, NUMBERS.each), (3 * 24 * HOUR, 2, 6),
                         "which the sentences say in words")
        for word, says in {"tried": "twice", "enough": "six looks"}.items():
            self.assertIn(says, SENTENCES[word])

    def test_a_sentence_is_filled_in(self):
        said = looks.sentence
        self.assertEqual(said("due"), "It is looked at next.")
        self.assertEqual(said("limit", most=20), "The 20 looks of today are used.")
        self.assertEqual(said("limit", most=1), "The one look of today is used.")
        self.assertEqual(said("limit", most=0),
                         "Your agent looks at nothing by itself, as you have set it.")
        self.assertEqual(said("nobody", since="09:12"),
                         "No agent asks for work since 09:12. Replies are drafted while they are "
                         "on and Hermes's gateway runs.")
        self.assertEqual(said("nobody"), "No agent asks for work. Replies are drafted while they "
                                         "are on and Hermes's gateway runs.")
        for word in ORDER:
            with self.subTest(word=word):
                self.assertNotRegex(said(word, most=20, since="09:12"), "[{}]")


if __name__ == "__main__":
    unittest.main()
