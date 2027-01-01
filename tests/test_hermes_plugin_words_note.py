"""What the tools for the words of the screens say of what they cannot know: the `note` of an
answer, and the sentence in the place of an answer where nothing is read. Both are made from what
the server says of its reading (`text_search.reading`)."""

import random
import re
import unittest

from jobos.hermes_plugin import tools, words
from jobos.server import text_search
from tests.test_hermes_plugin import local
from tests.test_hermes_plugin_words import OWN
from tests.text_search_case import T0, Case

HOUR = 3600
END = T0 + HOUR
NOW = END + HOUR
"""The hour from 14:00 was asked about, an hour after it ended."""

OFF = "Text recognition is turned off: `screen_text.engine` is `off` in the server's settings."
WHY = "The words of new recordings are not read. Tell the person why: "
LAST = "The words of the last minutes come once their recording has arrived and is read."
ASK = ("Before you say that there is nothing, ask jobos_activity with `minutes` 15: it waits for "
       "them.")
NAMES = {"c_1": "laptop", "c_2": "tower"}

KINDS = {"unread": "The words of these times{} are not read: ",
         "in_part": "The words of these times{} are read in part: ",
         "failed": "The words of these times{} could not be read: ",
         "deleted": "These times{} were deleted at a person's word: "}
"""How the sentence about each kind of time begins, with a place for the computer."""


def computer(client="c_1", **more):
    """What the server says of a computer whose hour is recorded and read, but for `more`."""
    return {"client": client, "skipped": False, "recorded": [[T0, END]], "deleted": [],
            "read": [[T0, END]], "in_part": [], "unread": [], "failed": [], "read_from": T0,
            "read_to": END} | more


def nothing(client="c_1", **more):
    """A computer of which the hour has no recording."""
    return computer(client, recorded=[], read=[], read_from=None, read_to=None) | more


def reading(*computers, sentence=None):
    return {"engine": "rapidocr 3.10.1", "sentence": sentence, "computers": list(computers)}


def note(value, names=None, end=END, now=NOW, **more):
    return words._note(value, names or {}, end, now, OWN, **more)


def span(*moments):
    """A stretch as a note has it, from two moments in seconds after 14:00."""
    return " to ".join(local(T0 + moment) for moment in moments)


class TheForm(Case):
    def test_the_values_of_these_tests_have_the_form_that_the_server_gives(self):
        self.shown(T0, (0, "one"), ended=T0 + 300)
        [given] = text_search.reading(self.store, "acme", {}, T0, END)["computers"]
        self.assertEqual({key: type(value) for key, value in given.items()},
                         {key: type(value) for key, value in computer().items()})
        self.assertEqual(sorted(text_search.reading(self.store, "acme", {})), sorted(reading()))
        self.assertEqual(given["read"], [[T0, T0 + 300]])


class Remarks(unittest.TestCase):
    def test_where_nothing_is_missing_there_is_no_note(self):
        for value, names in ((reading(computer()), {}),
                             (reading(computer(), computer("c_2")), NAMES)):
            for deleted in (False, True):
                with self.subTest(names=names, deleted=deleted):
                    self.assertIsNone(note(value, names, deleted=deleted))

    def test_each_kind_of_time_has_a_sentence_of_its_own(self):
        for kind, begins in KINDS.items():
            with self.subTest(kind=kind):
                value = reading(computer(**{kind: [[T0 + 60, T0 + 120]]}))
                self.assertEqual(note(value, deleted=True),
                                 begins.format("") + span(60, 120) + ".")

    def test_what_a_person_deleted_is_told_where_it_is_asked_for_alone(self):
        """The text of a stretch has these times in its own rows, and a search of all that is kept
        would tell every deletion that the job ever had."""
        value = reading(computer(deleted=[[T0 + 60, T0 + 120]]))
        self.assertIsNone(note(value))
        self.assertIsNotNone(note(value, deleted=True))

    def test_the_three_longest_are_told_in_the_order_of_time_and_the_others_counted(self):
        for lengths, told, more in (
                ((60, 300, 120), (0, 1, 2), ""), ((60, 300, 120, 600), (1, 2, 3), " and 1 more"),
                ((600, 300, 120, 60), (0, 1, 2), " and 1 more"),
                ((60, 60, 60, 60), (0, 1, 2), " and 1 more"),
                ((30, 700, 60, 90, 600, 20, 500), (1, 4, 6), " and 4 more")):
            for kind, begins in KINDS.items():
                with self.subTest(lengths=lengths, kind=kind):
                    stretches = [[T0 + 1000 * place, T0 + 1000 * place + length]
                                 for place, length in enumerate(lengths)]
                    self.assertEqual(
                        note(reading(computer(**{kind: stretches})), deleted=True),
                        begins.format("") + ", ".join(
                            span(1000 * place, 1000 * place + lengths[place]) for place in told)
                        + more + ".")

    def test_a_computer_that_the_settings_leave_out(self):
        for names, of in (({}, ""), (NAMES, " of 'laptop'")):
            with self.subTest(names=names):
                self.assertEqual(note(reading(computer(skipped=True)), names),
                                 f"By the server's settings the screen{of} is not read.")

    def test_that_nothing_is_recorded_in_what_was_asked(self):
        for value, names, said in (
                (reading(nothing()), {}, "No screen is recorded in what was asked for."),
                (reading(nothing()), NAMES,
                 "No screen of 'laptop' is recorded in what was asked for."),
                (reading(nothing(), nothing("c_2")), NAMES,
                 "No screen is recorded in what was asked for."),
                (reading(), {}, "No screen is recorded in what was asked for."),
                (reading(nothing(), computer("c_2")), NAMES, None)):
            with self.subTest(said=said, computers=len(value["computers"])):
                self.assertEqual(note(value, names), said)

    def test_from_when_to_when_the_screens_are_read_where_a_search_found_nothing(self):
        value = reading(computer(read_from=T0 + 5, read_to=T0 + 600))
        self.assertIsNone(note(value))
        self.assertEqual(note(value, found=False),
                         f"{words.SAID_ELSEWHERE}\nThe screen is read from {span(5, 600)}.")
        value["computers"].append(computer("c_2", read_from=T0 + 7))
        value["computers"].append(nothing("c_3"))
        self.assertEqual(note(value, NAMES | {"c_3": "hall"}, found=False),
                         f"{words.SAID_ELSEWHERE}\n"
                         f"The screen of 'laptop' is read from {span(5, 600)}.\n"
                         f"The screen of 'tower' is read from {span(7, HOUR)}.")

    def test_the_words_of_the_last_minutes_come_later(self):
        value = reading(computer())
        for minutes, said in ((0, LAST), (14, LAST), (15, None), (16, None), (-5, LAST)):
            with self.subTest(minutes=minutes):
                self.assertEqual(note(value, end=NOW - 60 * minutes), said)
        self.assertEqual(note(value, end=NOW - 899), LAST)
        self.assertEqual(note(value, end=None), LAST, "what has no end goes on up to now")

    def test_a_search_that_found_nothing_has_the_agent_ask_the_tool_that_waits_for_them(self):
        """A question can be about what the person wrote a minute ago and not say so."""
        self.assertIn(f"`minutes` {tools.LATELY // 60}:", ASK, "for more that tool does not wait")
        value = reading(computer())
        self.assertTrue(note(value, end=None, found=False).endswith(f"\n{LAST} {ASK}"))
        for more in ({"found": True}, {"found": None}, {"found": False, "end": NOW - 900},
                     {"found": False, "lately": ["The screen is read up to now."]}):
            with self.subTest(more=more):
                self.assertNotIn(ASK, note(value, **{"end": None} | more))

    def test_they_do_not_come_where_new_recordings_are_not_read(self):
        """The sentence would have a person wait for what does not come."""
        for value in (reading(computer(), sentence=OFF), reading(computer(skipped=True)),
                      reading()):
            with self.subTest(value=value):
                self.assertNotIn(LAST, note(value, end=None))
        self.assertIn(LAST, note(reading(computer(skipped=True), computer("c_2")), NAMES, None))

    def test_each_sentence_names_the_computer_that_it_is_about(self):
        for names, one, other in (({}, "", ""), (NAMES, " of 'laptop'", " of 'tower'")):
            with self.subTest(names=names):
                value = reading(computer(unread=[[T0, T0 + 60]], failed=[[T0 + 60, T0 + 90]]),
                                computer("c_2", unread=[[T0 + 5, T0 + 65]]))
                self.assertEqual(note(value, names).split("\n"), [
                    KINDS["unread"].format(one) + span(0, 60) + ".",
                    KINDS["unread"].format(other) + span(5, 65) + ".",
                    KINDS["failed"].format(one) + span(60, 90) + "."])

    def test_a_name_is_told_so_that_nothing_in_it_reads_as_a_sentence_of_the_note(self):
        """A computer gives itself its name."""
        for name, told in (("it's here", '"it\'s here"'), ("a\x1bb", "'a\\x1bb'"),
                           ("caf\u00e9", "'caf\u00e9'")):
            with self.subTest(name=name):
                self.assertEqual(note(reading(nothing()), {"c_1": name}),
                                 f"No screen of {told} is recorded in what was asked for.")

    def test_all_of_them_come_in_one_order(self):
        def times(**more):
            return computer(**dict.fromkeys(("unread", "in_part", "failed", "deleted"),
                                            [[T0, T0 + 60]]), **more)

        self.assertEqual(note(reading(times()), end=None, deleted=True, found=False).split("\n"), [
            words.SAID_ELSEWHERE,
            *(begins.format("") + span(0, 60) + "." for begins in KINDS.values()),
            f"The screen is read from {span(0, HOUR)}.", f"{LAST} {ASK}"])
        self.assertEqual(note(reading(times(skipped=True, recorded=[]), sentence=OFF), end=None,
                              deleted=True, found=False).split("\n"), [
            words.SAID_ELSEWHERE,
            WHY + OFF,
            "By the server's settings the screen is not read.",
            "No screen is recorded in what was asked for.",
            *(begins.format("") + span(0, 60) + "." for begins in KINDS.values()),
            f"The screen is read from {span(0, HOUR)}."])


class NothingRead(unittest.TestCase):
    """The server gives a sentence where new recordings are not read. What was read before that is
    still there."""

    SAID = ("The words on this job's recorded screens are not read. Tell the person why:\n"
            f"{OFF}\njobos_timeline and jobos_screen work without the words.")

    def test_beside_times_that_are_read_the_note_has_the_sentence(self):
        for value in (reading(computer(), sentence=OFF),
                      reading(computer(read=[], in_part=[[T0, T0 + 60]]), sentence=OFF),
                      reading(nothing(), computer("c_2"), sentence=OFF)):
            with self.subTest(value=value):
                self.assertFalse(words._nothing_read(value))
                words._refuse_unread(value)
                self.assertEqual(note(value).split("\n")[0], WHY + OFF)

    def test_without_one_time_that_is_read_the_answer_is_no(self):
        for value in (reading(computer(read=[], unread=[[T0, END]]), sentence=OFF),
                      reading(computer(read=[], failed=[[T0, END]]), nothing("c_2"),
                              sentence=OFF),
                      reading(nothing(), sentence=OFF), reading(sentence=OFF)):
            with self.subTest(value=value):
                self.assertTrue(words._nothing_read(value))
                with self.assertRaises(tools.No) as refused:
                    words._refuse_unread(value)
                self.assertEqual((str(refused.exception), refused.exception.more),
                                 (self.SAID, {}))

    def test_a_command_at_the_end_of_the_sentence_stands_apart_from_what_follows(self):
        """The sentence can end with a command and no period, and a person copies that command."""
        install = "No text recognition is installed. Install it with: pip install example"
        with self.assertRaises(tools.No) as refused:
            words._refuse_unread(reading(nothing(), sentence=install))
        self.assertIn("\n" + install + "\n", str(refused.exception))
        self.assertEqual(note(reading(computer(failed=[[T0, T0 + 60]]), sentence=install)),
                         f"{WHY}{install}\n" + KINDS["failed"].format("") + span(0, 60) + ".")

    def test_where_the_server_has_no_sentence_the_note_says_what_waits(self):
        value = reading(computer(read=[], unread=[[T0, END]], read_from=None, read_to=None))
        self.assertTrue(words._nothing_read(value))
        words._refuse_unread(value)
        self.assertEqual(note(value, found=False), "\n".join((
            words.SAID_ELSEWHERE, KINDS["unread"].format("") + span(0, HOUR) + ".")))


class Room(unittest.TestCase):
    """A note has 1,000 characters at the most, and says what it had no room for."""

    COUNTED = re.compile(r"There is no room here for (\d+) more remarks?: ask about one computer "
                         r"or a shorter time\.")

    @staticmethod
    def counted(number):
        return (f"There is no room here for {number} more remark{'' if number == 1 else 's'}: ask "
                "about one computer or a shorter time.")

    def test_it_is_full_before_anything_is_left_out(self):
        """The sentence of the server is made longer by one character at a time."""
        last = [KINDS[kind].format("") + span(0, 60) + "." for kind in ("unread", "failed")]
        full = 0
        for length in range(500, 801):
            sentence = "x" * length
            told = note(reading(computer(unread=[[T0, T0 + 60]], failed=[[T0, T0 + 60]]),
                                sentence=sentence))
            whole = [WHY + sentence, *last]
            fitting = next(text for text in (
                "\n".join(whole), "\n".join([*whole[:2], self.counted(1)]),
                "\n".join([whole[0], self.counted(2)])) if len(text) <= 1000)
            self.assertEqual(told, fitting, length)
            full += len(told) == 1000
        self.assertEqual(full, 2, "one with nothing left out, and one with a sentence left out")

    def test_a_sentence_of_the_servers_that_is_longer_than_800_characters_is_cut(self):
        for length, told in ((800, "y" * 800), (801, "y" * 799 + "\u2026"),
                             (5000, "y" * 799 + "\u2026")):
            with self.subTest(length=length):
                self.assertEqual(note(reading(computer(), sentence="y" * length)), WHY + told)

    def test_forty_computers(self):
        """Each has a sentence, and the first of them are told."""
        many = [computer(f"c_{number:02}", unread=[[T0, T0 + 60]]) for number in range(40)]
        names = {one["client"]: f"desk {number}" for number, one in enumerate(many)}
        told = note(reading(*many), names)
        self.assertLessEqual(len(told), 1000)
        *lines, last = told.split("\n")
        self.assertEqual(lines, [
            KINDS["unread"].format(f" of 'desk {number}'") + span(0, 60) + "."
            for number in range(len(lines))])
        self.assertEqual(last, self.counted(40 - len(lines)))
        self.assertGreater(len(told) + len(lines[-1]), 1000 - 5, "there was room for one more")

    def test_whatever_the_server_says(self):
        """Of 500 values, with up to 40 computers and 400 stretches: a note is never longer, and
        what it has no room for is counted."""
        chance = random.Random(20260314)
        left_out = 0
        for number in range(500):
            value, names, asked = self.value(chance)
            told = note(value, names, **asked)
            with self.subTest(number=number):
                said = told.split("\n") if told else []
                self.assertLessEqual(len(told or ""), 1000)
                counted = self.COUNTED.fullmatch(said[-1]) if said else None
                more = int(counted[1]) if counted else 0
                self.assertEqual(len(said) - bool(counted) + more,
                                 self.remarks(value, names, asked))
                left_out += more > 0
                for line in said[:-1] if counted else said:
                    self.stretches_are_counted(line, value, names)
        self.assertGreater(left_out, 100)
        self.assertGreater(500 - left_out, 100)

    def value(self, chance):
        """What a server could say, with the names of the computers and what was asked."""
        count = chance.choice((0, 1, 1, 2, 3, chance.randint(4, 40)))
        left = chance.choice((0, 1, 5, 40, 400))
        computers, names = [], {}
        for place in range(count):
            lists = {}
            for kind in KINDS:
                those, at = [], T0
                for _ in range(chance.randint(0, min(left, chance.choice((0, 2, 4, 100))))):
                    at += chance.randint(11, 5000)
                    those.append([at, at := at + chance.randint(1, 5000)])
                left -= len(those)
                lists[kind] = those
            made = chance.choice((computer, nothing))
            computers.append(made(f"c_{place}", skipped=chance.random() < 0.2, **lists))
            names[f"c_{place}"] = "".join(chance.choice("ab '\"\u00e9\U0001f600.")
                                          for _ in range(chance.randint(1, 80)))
        sentence = chance.choice((None, None, OFF, "z" * chance.randint(1, 3000)))
        return (reading(*computers, sentence=sentence), names if count > 1 else {},
                {"end": chance.choice((None, NOW, NOW - 899, NOW - 900, END)),
                 "deleted": chance.random() < 0.5, "found": chance.random() < 0.5})

    @staticmethod
    def remarks(value, names, asked):
        """How many sentences there are to say, counted on the value itself."""
        computers = value["computers"]
        kinds = [kind for kind in KINDS if kind != "deleted" or asked["deleted"]]
        lately = asked["end"] is None or NOW - asked["end"] < 900
        return (1 + bool(value["sentence"])     # where else to look, or what the places lack
                + sum(one["skipped"] for one in computers)
                + (not any(one["recorded"] for one in computers))
                + sum(bool(one[kind]) for one in computers for kind in kinds)
                + (not asked["found"]) * sum(one["read_from"] is not None for one in computers)
                + (lately and not value["sentence"]
                   and any(not one["skipped"] for one in computers)))

    def stretches_are_counted(self, line, value, names):
        """Hold a sentence about times to the list that it is made of: three of them or fewer, and
        the number of the others."""
        for kind, begins in KINDS.items():
            for one in value["computers"]:
                name = names.get(one["client"])
                begin = begins.format("" if name is None else f" of {name!r}")
                if one[kind] and line.startswith(begin):
                    told, _, more = line[len(begin):-1].partition(" and ")
                    others = int(more.removesuffix(" more")) if more else 0
                    if len(told.split(", ")) + others == len(one[kind]):
                        return
        self.assertNotRegex(line, r"\A(The words of these times|These times)")


if __name__ == "__main__":
    unittest.main()
