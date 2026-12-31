"""How a day is cut into stretches (`jobos.server.work_cut`), rule by rule: on small invented days
that are made of minutes, and on the Tuesday of `tests/work_case.py`."""

import copy
import dataclasses
import random
import unittest
from datetime import date, timedelta
from unittest import mock

from jobos.server import clock, work_cut
from jobos.server.work_cut import NUMBERS, Numbers
from tests import work_case
from tests.clock_case import CASES

T0 = 1773446400
"""2026-03-14 00:00:00 UTC. The times of a test are told in minutes after it."""

NOTHING, STANDS = "-", "="
"""In the place of what a screen is about: that nothing was recorded, and that it stands as it
did."""


def line(text: str, top: int = 100, left: int = 100, width: int | None = None) -> dict:
    return {"text": text, "left": left, "top": top, "height": 18,
            "width": 9 * len(text) if width is None else width}


def words(subject: str) -> list[str]:
    """The forty words of a subject, which no other subject has."""
    return [f"{subject}{chr(97 + number // 26)}{chr(97 + number % 26)}" for number in range(40)]


def screen(subject: str, turn: int) -> list[dict]:
    """A screen that is about a subject: ten of its words, and others at the next turn. In five
    turns it has shown all of them."""
    own = words(subject)
    return [line(" ".join(own[(8 * turn + place) % 40] for place in range(10)))]


def shot(begins: float, ends: float, lines: list[dict], client: str = "c_1") -> dict:
    """A picture that stands from one minute to another."""
    period = int(T0 + 60 * begins) // 300 * 300
    return {"recording": [client, f"v-{period}"], "at": T0 + 60 * begins, "from": T0 + 60 * begins,
            "to": T0 + 60 * ends, "lines": lines}


def spans(*pairs) -> list[list[float]]:
    return [[T0 + 60 * begins, T0 + 60 * ends] for begins, ends in pairs]


def computer(*parts, client: str = "c_1", begins: int = 0, **more) -> dict:
    """What `text_search.asked` has of a computer whose day has these parts from the minute `begins`
    on, each what its screen is about and for how many minutes. A screen that is about something has
    another picture in every minute, and one that stands as it did has one in each recording."""
    pictures, recorded, at, shown, turn = [], [], begins, [], 0
    for subject, minutes in parts:
        if subject != NOTHING:
            recorded.append((at, at + minutes))
        for minute in range(at, at + minutes):
            if subject == STANDS and minute % 5 == 0:
                pictures.append(shot(minute, minute + 1, shown, client))
            elif subject == STANDS and pictures:
                pictures[-1]["to"] += 60
            elif subject not in (NOTHING, STANDS):
                shown, turn = screen(subject, turn), turn + 1
                pictures.append(shot(minute, minute + 1, shown, client))
        at += minutes
    joined: list[tuple[int, int]] = []
    for first, last in recorded:
        if joined and joined[-1][1] == first:
            joined[-1] = joined[-1][0], last
        else:
            joined.append((first, last))
    made = {"client": client, "name": client, "recorded": spans(*joined), "deleted": [],
            "unread": [], "in_part": [], "failed": [], "pictures": pictures, "around": [],
            "meetings": [], **more}
    return {"pairings": [[client, *span] for span in made["recorded"]], **made}


def meeting(begins: float, ends: float, said: tuple | None = (), client: str = "c_1",
            sound: tuple | None = None, transcript: str = "ready", name: str = "m1",
            call: tuple | None = None) -> dict:
    """A meeting that the records list from one minute to another. Without `said` its words go from
    the end of its first five minutes to the beginning of its last five, and with None it has none.
    `sound` is where its sound was recorded, everywhere if that is not said. It lasted as long as
    its words, or as long as the `call` where the computer told of one."""
    listed = {"start": T0 + 60 * begins, "end": T0 + 60 * ends}
    words = None if said is None else spans(said or (begins + 5, ends - 5))[0]
    lasted = spans(call)[0] if call else words or [None, None]
    return {"id": name, "client": client, **listed, "known": list(listed.values()),
            "transcript": transcript, "sound": spans(*(sound or ((begins, ends),))),
            "said": words, "lasted": lasted}


def asked(*computers, end: int = 1440) -> dict:
    return {"start": T0, "end": T0 + 60 * end, "now": T0 + 60 * end, "offset": 0,
            "computers": list(computers)}


def by_chance(rng: random.Random, computers: int = 2) -> dict:
    """A day that nobody has chosen, of so many computers at most."""
    made = []
    for client in ("c_1", "c_2")[:rng.randint(1, computers)]:
        parts = [(rng.choice([*"abcde", NOTHING, STANDS, STANDS]), rng.randint(1, 40))
                 for _ in range(rng.randint(1, 20))]
        one = computer(*parts, client=client, begins=rng.randrange(0, 90))
        for begins, ends in one["recorded"]:
            if rng.random() < 0.3:
                middle = begins + 60 * rng.randint(0, int(ends - begins) // 60)
                one[rng.choice(["unread", "in_part", "failed"])].append([begins, middle])
                one["pictures"] = [picture for picture in one["pictures"]
                                   if not begins <= picture["from"] < middle]
        if rng.random() < 0.5:
            begins = rng.randrange(0, 400)
            one["meetings"] = [meeting(begins, begins + rng.randint(15, 80), client=client,
                                       said=rng.choice([(), None]), name=client)]
        made.append(one)
    return asked(*made)


def rows(*others: dict, first: int = 0) -> list[dict]:
    """A desktop on which these lines stand beside twenty that never change, or beside those of
    them from the number `first` on."""
    return [*(line(f"{word} of the desktop", top=200 + 40 * number)
              for number, word in enumerate(words("still")[:20]) if number >= first), *others]


def desk_by_chance(rng: random.Random) -> dict:
    """A desktop that nobody has chosen, for two and a half hours: beside the lines that never
    change, some places at which another line comes now and then or all the time, lines that are
    read in two ways, and moments at which much or everything is another."""
    places = [(rng.choice([100, 112, 113, 600]), 1100 + 30 * number + rng.choice([0, 12, 13]))
              for number in range(4)]
    often = [rng.choice([0.05, 0.2, 0.3, 0.9]) for _ in places]
    known = [[f"{word} {name}" for name in words(f"by{chr(97 + number)}")]
             for number, word in enumerate(("north", "south", "east", "west"))]
    said = [rng.choice(its) for its in known]
    pictures, at, turn = [], 0.0, 0
    while at < 150:
        ends = at + rng.choice([0.25, 0.5, 1, 2, 5])
        for number, share in enumerate(often):
            if rng.random() < share:
                said[number] = rng.choice(known[number][:rng.choice([2, 5, 40])])
        turn += rng.random() < 0.05
        lines = [line(text, top + rng.choice([0, 0, 3]), left + rng.choice([0, 0, 5]))
                 for text, (left, top) in zip(said, places)]
        lines += [line(f"{word[:-1]}{'xyz'[turn % 3]} of the window", top=200 + 40 * number)
                  for number, word in enumerate(words("much")[:rng.choice([12, 12, 12, 13])])]
        lines += [line(f"{number}:{turn}", top=900 + 20 * number) for number in range(8)]
        pictures.append(shot(at, ends - (0.2 if rng.random() < 0.03 else 0), lines))
        at = ends
    return asked({**computer((STANDS, 150)), "pictures": pictures}, end=150)


class Case(unittest.TestCase):
    maxDiff = None

    def cut(self, *computers, named=(), numbers: Numbers = NUMBERS, end: int = 1440) -> dict:
        """The cut of a day, with every moment in minutes after its beginning. What holds of every
        cut is held of this one."""
        what = asked(*computers, end=end)
        kept = copy.deepcopy(what)
        pairs = [(T0 + 60 * begins, T0 + 60 * ends) for begins, ends in named]
        found = work_cut.cut(what, pairs, numbers)
        self.assertEqual(what, kept, "what it is given stays as it was")
        self.adds_up(what, found, pairs)

        def after(moment):
            minute = (moment - T0) / 60
            self.assertEqual(minute, int(minute), "every moment is a whole minute")
            return int(minute)

        return {"stretches": [{**one, "from": after(one["from"]), "to": after(one["to"]),
                               "times": [[client, after(begins), after(ends)]
                                         for client, begins, ends in one["times"]],
                               "gaps": [[after(begins), after(ends), why]
                                        for begins, ends, why in one["gaps"]]}
                              for one in found["stretches"]],
                "small": [[after(begins), after(ends)] for begins, ends, _ in found["small"]],
                "aside": [[after(begins), after(ends), why]
                          for begins, ends, why, _ in found["aside"]]}

    def adds_up(self, what: dict, found: dict, named=()) -> None:
        """Every minute that was recorded is in one stretch, in one small part, in what does not
        count or has a name, and none of these hold a minute that another one has."""
        def minutes(begins, ends):
            return list(range(int(begins) // 60, int(ends) // 60))

        counted: list[int] = []
        for one in found["stretches"]:
            own = [minute for _, begins, ends in one["times"] for minute in minutes(begins, ends)]
            self.assertEqual(one["minutes"], len(own))
            self.assertEqual((one["from"], one["to"]), (own[0] * 60, own[-1] * 60 + 60))
            self.assertEqual(own, sorted(set(own)))
            between = [minute for begins, ends, _ in one["gaps"]
                       for minute in minutes(begins, ends)]
            self.assertEqual(sorted([*own, *between]), minutes(one["from"], one["to"]))
            self.assertEqual(one["clients"],
                             list(dict.fromkeys(client for client, _, _ in one["times"])))
            counted += own
        self.assertEqual(counted, sorted(counted), "they are in the order of time")
        counted += [minute for begins, ends, _ in found["small"]
                    for minute in minutes(begins, ends)]
        self.assertEqual(len(counted), len(set(counted)))
        taken = {minute for begins, ends in named for minute in minutes(begins, ends)}
        spoken = {minute: client for client, begins, ends in work_cut.spoken(what)
                  for minute in minutes(begins, ends)}
        aside = {why: {minute for begins, ends, its, _ in found["aside"] if its == why
                       for minute in minutes(begins, ends)}
                 for why in ("still", "untouched", "not_recorded", "deleted")}
        for begins, _, client in found["small"]:
            self.assertEqual(client, spoken[begins // 60])
        for begins, _, why, client in found["aside"]:
            if why != "deleted":
                self.assertEqual(client, spoken[max(minute for minute in spoken
                                                    if minute <= begins // 60)])
        self.assertEqual(set(spoken) - taken, set(counted) | aside["still"] | aside["untouched"])
        self.assertFalse(set(counted) & (taken | set().union(*aside.values())))
        if spoken:
            self.assertEqual(set(range(min(spoken), max(spoken) + 1)) - set(spoken) - taken,
                             aside["not_recorded"] | aside["deleted"])

    def times(self, *computers, **more) -> list[tuple[int, int, int]]:
        """From when to when the stretches go, and how many minutes of each count."""
        return [(one["from"], one["to"], one["minutes"])
                for one in self.cut(*computers, **more)["stretches"]]


class WholeMinutes(Case):
    """Which minutes were recorded, and from when to when a stretch goes."""

    def test_half_of_a_minute_is_enough_and_less_is_not(self):
        for second, first in ((30, 10), (31, 11)):
            with self.subTest(second=second):
                one = computer(("a", 40))
                one["recorded"] = one["pairings"] = []
                begins, ends = T0 + 600 + second, T0 + 1800
                one.update(recorded=[[begins, ends]], pairings=[["c_1", begins, ends]],
                           pictures=[picture for picture in one["pictures"]
                                     if T0 + 600 <= picture["from"] < ends])
                self.assertEqual(self.times(one), [(first, 30, 30 - first)])

    def test_what_several_recordings_hold_of_a_minute_counts_together(self):
        one = computer(("a", 20))
        # The minute 20 was recorded in its first and in its last twenty seconds.
        one["recorded"] = [[T0, T0 + 1220], [T0 + 1240, T0 + 1260]]
        one["pairings"] = [["c_1", *span] for span in one["recorded"]]
        self.assertEqual(self.times(one), [(0, 21, 21)])

    def test_nothing_was_recorded(self):
        self.assertEqual(self.cut(computer()), {"stretches": [], "small": [], "aside": []})
        self.assertEqual(self.cut(), {"stretches": [], "small": [], "aside": []})
        self.assertEqual(work_cut.spoken(asked()), [])

    def test_a_day_with_a_change_of_the_clock_has_its_real_length(self):
        for case in CASES:
            by = clock.Clock("acme", "Region/City", True, case.offset)
            day = date.fromisoformat(case.day)
            begins, ends = by.day(day)
            self.assertEqual((begins, ends), (case.begins, case.ends))
            one = computer()
            one.update(recorded=[[begins, ends]], pairings=[["c_1", begins, ends]],
                       unread=[[begins, ends]])
            found = work_cut.cut({**asked(one), "start": begins, "end": ends, "now": ends})
            with self.subTest(case=case.name):
                self.assertEqual(sum(stretch["minutes"] for stretch in found["stretches"]),
                                 (ends - begins) // 60)
                if begins < ends:
                    self.assertEqual((found["stretches"][0]["from"], found["stretches"][-1]["to"]),
                                     (begins, ends))


class NothingHappened(Case):
    """Which minutes count, of those that were recorded."""

    def test_ten_minutes_in_which_nothing_changed_do_not_count(self):
        found = self.cut(computer(("a", 20), (STANDS, 10), ("a", 20)))
        self.assertEqual([one["minutes"] for one in found["stretches"]], [40])
        self.assertEqual(found["stretches"][0]["gaps"], [[20, 30, "still"]])
        self.assertEqual(found["aside"], [[20, 30, "still"]])

    def test_nine_do(self):
        found = self.cut(computer(("a", 20), (STANDS, 9), ("a", 20)))
        self.assertEqual([one["minutes"] for one in found["stretches"]], [49])
        self.assertEqual(found["aside"], [])

    def test_a_clock_on_a_still_screen_is_nothing_that_happens(self):
        one = computer(("a", 20), (STANDS, 40), ("a", 20))
        for picture in one["pictures"]:
            minute = int(picture["from"] - T0) // 60
            picture["lines"] = [*picture["lines"], line(f"Sat 14 Mar 00:{minute:02}", top=4),
                                line(f"{minute}", top=4, left=700)]
        self.assertEqual(self.times(one), [(0, 20, 20), (60, 80, 20)])

    def still(self, first: list[dict], then: list[dict]) -> bool:
        """Whether nothing has happened where a screen that stands still is read one way in all of
        its recordings but one, and otherwise in that one."""
        pictures = [shot(5 * number, 5 * number + 5, then if number == 3 else first)
                    for number in range(6)]
        found = self.cut(computer((STANDS, 30), pictures=pictures))
        # The minute of the first picture counts, and it is a part that is too short to be listed.
        return found["aside"] == [[1, 30, "still"]]

    def test_a_line_that_is_read_otherwise_in_a_letter_of_ten_is_the_same_line(self):
        self.assertTrue(self.still([line("neighborly")], [line("neighhorly")]))
        self.assertFalse(self.still([line("neighborly")], [line("neighhorIy")]), "two of ten")
        self.assertFalse(self.still([line("neighbor")], [line("neighhor")]), "one of eight")

    def test_the_case_and_the_marks_and_the_digits_of_a_line_do_not_count(self):
        self.assertTrue(self.still([line("Row 7 of 90: open")], [line("ROW 8 of 91; open")]))
        self.assertTrue(self.still([line("one"), line("14:05", top=300)],
                                   [line("one"), line("23,117", top=300)]))

    def test_a_number_that_comes_to_another_place_is_nothing_new(self):
        self.assertTrue(self.still([line("one")], [line("one"), line("17 / 40", top=300)]))

    def test_a_clock_that_gets_longer_is_the_same_line(self):
        """It stands at the left or at the right of its panel, or in the middle."""
        for left, then in ((100, 100), (100, 80), (100, 90)):
            with self.subTest(left=left, then=then):
                self.assertTrue(self.still([line("Tue 9:59", left=left, width=100)],
                                           [line("Tue 10:00", left=then, width=120)]))
        self.assertFalse(self.still([line("Tue 9:59", width=100)],
                                    [line("Tue 10:00", left=80, width=140)]), "at neither end")
        self.assertFalse(self.still([line("Tue 9:59", width=100)],
                                    [line("Tue 10:00", top=120, width=120)]), "in another row")
        self.assertFalse(self.still([line("a sentence that is written", width=100)],
                                    [line("a sentence that is written on", width=120)]),
                         "with other letters both ends count")

    def test_a_line_that_lost_something_secret_is_the_line_that_had_it(self):
        """The records are gone over one recording after the other when more is left out than before
        (`screen_text.Texts.renew`). Until then the older ones still have what a newer one lacks."""
        had = line("password: north-Shelves for the shop", width=300)
        lacks = line("password: [password left out] for the shop", width=300)
        alone = line("[key left out]", width=300)
        more = line("password: [password left out] for the [variable left out]", width=300)
        for first, then in ((had, lacks), (lacks, had), (had, alone), (alone, had), (lacks, more)):
            with self.subTest(first=first["text"], then=then["text"]):
                self.assertTrue(self.still([first], [then]))

    def test_beside_what_was_left_out_a_line_is_known_by_its_other_letters_and_its_place(self):
        lacks = line("password: [password left out] for the shop", width=300)
        for first, then in ((lacks, line("the parcels of the north are here", width=300)),
                            (line("password", width=300), lacks), (lacks, {**lacks, "top": 200})):
            with self.subTest(first=first["text"], then=then["text"], top=then["top"]):
                self.assertFalse(self.still([first], [then]))

    def test_a_line_that_moved_by_a_dot_is_the_same_line_and_one_elsewhere_is_new(self):
        self.assertTrue(self.still([line("a word", top=100)], [line("a word", top=112)]))
        self.assertFalse(self.still([line("a word", top=100)], [line("a word", top=113)]))
        self.assertTrue(self.still([line("a word", left=100)], [line("a word", left=112)]))
        self.assertFalse(self.still([line("a word", left=100)], [line("a word", left=113)]))

    def test_a_screen_that_stood_there_before_the_day_began_is_not_new(self):
        """A computer that is left on over midnight would have a minute of work there."""
        shown = screen("a", 0)
        one = computer((STANDS, 30), ("b", 20), pictures=[
            *(shot(5 * number, 5 * number + 5, shown) for number in range(6)),
            *(shot(minute, minute + 1, screen("b", minute)) for minute in range(30, 50))])
        found = self.cut({**one, "around": [shot(-20, 0, shown)]})
        self.assertEqual((found["aside"], found["small"]), ([[0, 30, "still"]], []))
        self.assertEqual(self.cut(one)["small"], [[0, 1]], "nobody knows what stood there before")

    def test_a_line_that_goes_is_nothing_new(self):
        pictures = [shot(0, 5, [line("one"), line("two", top=300)]),
                    *(shot(5 * number, 5 * number + 5, [line("one")]) for number in range(1, 6))]
        self.assertEqual(self.cut(computer((STANDS, 30), pictures=pictures))["aside"],
                         [[1, 30, "still"]])

    def test_a_gray_picture_is_one_in_which_nothing_happens(self):
        """That is what a recorder shows while something can be seen that is left out."""
        one = computer(("a", 60))
        for picture in one["pictures"]:
            if 20 <= (picture["from"] - T0) / 60 < 40:
                picture["lines"] = []
        self.assertEqual(self.cut(one)["aside"], [[20, 40, "still"]])

    def test_what_stands_there_after_a_time_without_a_recording_is_new(self):
        """The computer was woken, or the recorder was started, and somebody did that."""
        found = self.cut(computer(("a", 20), (STANDS, 6), (NOTHING, 3), (STANDS, 6), ("a", 10)))
        self.assertEqual(found["aside"], [[26, 29, "not_recorded"]])
        self.assertEqual([one["minutes"] for one in found["stretches"]], [42])

    def test_two_recordings_that_follow_each_other_after_some_seconds_are_no_such_time(self):
        pictures = [{**shot(5 * number, 5 * number + 5, [line("one")]),
                     "to": T0 + 300 * number + 291} for number in range(6)]
        self.assertEqual(self.cut(computer((STANDS, 30), pictures=pictures))["aside"],
                         [[1, 30, "still"]])
        pictures = [{**picture, "to": picture["to"] - 2} for picture in pictures]
        self.assertEqual(self.cut(computer((STANDS, 30), pictures=pictures))["aside"], [])

    def test_unread_time_counts_and_is_named(self):
        for kind, said in (("unread", "unread"), ("failed", "failed"), ("in_part", "unread")):
            one = computer(("a", 20), (NOTHING, 20), (STANDS, 30))
            one["pictures"] = one["pictures"][:20]
            one[kind] = spans((40, 70))
            found = self.cut(one)
            with self.subTest(kind=kind):
                self.assertEqual([(part["from"], part["to"], part["minutes"], part["words"])
                                  for part in found["stretches"]],
                                 [(0, 20, 20, "read"), (40, 70, 30, said)])
                self.assertEqual(found["aside"], [[20, 40, "not_recorded"]])

    def test_a_minute_that_is_not_read_ends_a_time_in_which_nothing_happened(self):
        one = computer(("a", 20), (STANDS, 40), ("a", 20))
        for ends, still in ((30, [[30, 60, "still"]]), (29.5, [[30, 60, "still"]]),
                            (29.45, [[20, 60, "still"]])):
            with self.subTest(ends=ends):
                self.assertEqual(self.cut({**one, "in_part": spans((29, ends))})["aside"], still)

    def test_a_meeting_counts_also_while_nobody_speaks(self):
        one = computer(("a", 20), (STANDS, 40), ("a", 20), meetings=[meeting(15, 65)])
        self.assertEqual(self.cut(one)["aside"], [])

    def test_something_that_happens_on_another_computer_counts(self):
        """Somebody sits at one of the two."""
        for minute, still in ((39, [[20, 39, "still"], [40, 60, "still"]]),
                              (None, [[20, 60, "still"]])):
            other = computer((STANDS, 80), client="c_2")
            other["pictures"] = [shot(5 * number, 5 * number + 5, [line("one")], "c_2")
                                 for number in range(16)]
            if minute:
                other["pictures"][7]["to"] = T0 + 60 * minute
                other["pictures"].insert(8, shot(minute, 40, [line("another line")], "c_2"))
                for picture in other["pictures"][9:]:
                    picture["lines"] = [line("another line")]
            with self.subTest(minute=minute):
                self.assertEqual(self.cut(computer(("a", 20), (STANDS, 40), ("a", 20)), other)[
                    "aside"], still)


class NewLines(Case):
    """Which new lines tell that something happened, on a desktop that has twenty others."""

    def happened(self, *pictures: dict, numbers: Numbers = NUMBERS) -> list[int]:
        """The minutes in which one of these pictures tells so, without that of the first."""
        found = work_cut._happened(list(pictures), numbers.alike, range(T0 // 60, T0 // 60 + 1440),
                                   numbers)
        first = int(pictures[0]["from"] // 60)
        self.assertIn(first, found, "nobody knows what stood there before the first picture")
        return sorted(minute - T0 // 60 for minute in found - {first})

    def by_minutes(self, *lines: list[dict], minutes: float = 1) -> list[dict]:
        """A picture for each of these, one after the other, each for so many minutes."""
        return [shot(minutes * number, minutes * (number + 1), its)
                for number, its in enumerate(lines)]

    def test_one_line_that_was_never_there_tells(self):
        self.assertEqual(self.happened(*self.by_minutes(
            rows(), rows(), rows(line("a letter to the harbor")), rows())), [2])

    def test_more_than_a_fifth_of_the_lines_tell_also_where_all_of_them_stood_there_before(self):
        """Somebody goes to and fro between two windows that have most of the screen in common."""
        numbers = [line(f"{number}", top=1100 + 20 * number, left=900) for number in range(9)]
        for others, tells in ((4, []), (5, [1, 2, 3, 4, 5, 6, 7])):
            windows = [rows(*(line(f"{word} in window {name}", top=200 + 40 * number)
                              for number, word in enumerate(words(name)[:others])),
                            *numbers, first=others) for name in ("north", "south")]
            with self.subTest(others=others):
                self.assertEqual(self.happened(*self.by_minutes(*windows * 4)), tells,
                                 "a line without a letter is none of those that are counted")

    def test_what_stood_at_its_place_within_the_hour_before_does_not_tell_when_it_comes_back(self):
        one, other = line("three parcels wait"), line("nobody is waiting", width=162)
        for name, back, minute, tells in (
                ("in the hour", one, 60.9, False), ("after an hour", one, 61, True),
                ("read otherwise", line("three parcels walt"), 30, False),
                ("other letters", line("three persons walk"), 30, True),
                ("in another row", {**one, "top": 113}, 30, True),
                ("moved by a dot", {**one, "top": 112}, 30, False),
                ("at its left end", {**one, "width": 400}, 30, False),
                ("at its right end", {**one, "left": 60, "width": one["width"] + 40}, 30, False),
                ("at neither end", {**one, "left": 60, "width": one["width"] + 80}, 30, True)):
            pictures = [shot(0, 1, rows(one)),
                        *(shot(begins, min(begins + 5, minute), rows(other))
                          for begins in range(1, 100, 5) if begins < minute),
                        shot(minute, minute + 1, rows(back))]
            with self.subTest(name=name):
                self.assertEqual(self.happened(*pictures), [1, int(minute)] if tells else [1])

    def test_a_line_of_an_hour_before_a_time_without_a_picture_is_known_too(self):
        one, other = line("three parcels wait"), line("nobody is waiting", width=162)
        pictures = [shot(0, 1, rows(one)), shot(4, 5, rows(other)), shot(5, 6, rows(one))]
        self.assertEqual(self.happened(*pictures), [4])

    def moves(self, *others: int, pictures: int = 10, at: int = 5, shift: tuple = (0, 0),
              minutes: float = 5) -> bool:
        """Whether a line that nobody has seen does not tell in the picture `at`, where others that
        nobody has seen came to its place, moved by `shift`, in these pictures too."""
        said, its = iter(words("ticker")), []
        for number in range(pictures):
            if number in (0, at, *others):
                text, (left, top) = next(said), (0, 0) if number == at else shift
            its.append(rows(line(f"{text} {text}", left=100 + left, top=100 + top)))
        return int(minutes * at) not in self.happened(*self.by_minutes(*its, minutes=minutes))

    def test_a_place_at_which_a_line_is_new_in_a_quarter_of_the_pictures_moves_by_itself(self):
        """Of ten pictures nine have one before them, and eight of these are others."""
        self.assertFalse(self.moves())
        self.assertFalse(self.moves(2))
        for others in ((2, 3), (7, 9), (4, 6), (1, 2, 3, 4, 6, 7, 8, 9)):
            with self.subTest(others=others):
                self.assertTrue(self.moves(*others))
        self.assertFalse(self.moves(2, 7, pictures=11), "two of nine are less than a quarter")
        self.assertTrue(self.moves(1, at=2, pictures=3), "one of one")
        self.assertFalse(self.moves(at=1, pictures=2), "there is no other picture")

    def test_the_pictures_of_an_hour_on_both_sides_count(self):
        """One comes every ten minutes. Five of the hour before and five of the hour after are
        around one, and those that came exactly an hour from it are not."""
        for others, moves in (((2, 3), False), ((5, 6), False), ((5, 6, 7), True),
                              ((3, 6, 7), True), ((2, 6, 7), False), ((7, 9, 13), True),
                              ((7, 9, 14), False)):
            with self.subTest(others=others):
                self.assertEqual(self.moves(*others, pictures=17, at=8, minutes=10), moves)

    def test_its_place_is_where_it_begins_and_may_differ_by_some_dots(self):
        for shift, same in (((12, 12), True), ((-12, -12), True), ((13, 0), False),
                            ((0, 13), False), ((-13, 0), False), ((0, -13), False)):
            with self.subTest(shift=shift):
                self.assertEqual(self.moves(2, 3, shift=shift), same)

    def test_a_line_at_another_place_tells_beside_one_that_moves_by_itself(self):
        said = words("ticker")
        its = [rows(line(f"{said[number]} {said[number]}")) for number in range(20)]
        self.assertEqual(self.happened(*self.by_minutes(*its)), [])
        its[12].append(line("a letter to the harbor", top=1200))
        self.assertEqual(self.happened(*self.by_minutes(*its)), [12])

    def test_a_picture_after_a_time_without_one_says_nothing_of_a_place(self):
        """Everything is new in it. It counts neither for the place nor among the pictures. Here
        the third, the fourth and the fifth of nine come after such a time."""
        for news, tells in (((6,), [15]), ((5, 6), [])):
            said, pictures = iter(words("ticker")), []
            text = next(said)
            for number, at in enumerate((0, 1, 5, 9, 13, 14, 15, 16, 17)):
                text = next(said) if number in news else text
                pictures.append(shot(at, at + 1, rows(line(f"{text} {text}"))))
            with self.subTest(news=news):
                self.assertEqual(self.happened(*pictures), [5, 9, 13, *tells])

    def test_a_desktop_at_which_nobody_sits_has_no_minute_of_work(self):
        """One line on it changes all the time, and three are read now in one way, now in the
        other. Then somebody writes ten lines."""
        rng = random.Random(5)
        misread = [(f"seven parcels of the {part}", f"sevcn parccIs of the {part}")
                   for part in ("harbor", "north", "shelves")]
        for written, counted in ((0, 0), (10, 10)):
            pictures = []
            for number in range(4 * 240):
                its = [line(" ".join(rng.choice(words("news")) for _ in range(3)), top=1500)]
                its += [line(rng.choice(ways), top=1300 + 40 * row)
                        for row, ways in enumerate(misread)]
                its += [line(f"{word} is what somebody wrote", top=1100 + 13 * row, left=700)
                        for row, word in enumerate(words("letter")[:written])
                        if number >= 4 * (120 + row)]
                pictures.append(shot(number / 4, number / 4 + 0.25, rows(*its)))
            found = self.cut(computer((STANDS, 240), pictures=pictures))
            with self.subTest(written=written):
                self.assertEqual(sum(one["minutes"] for one in found["stretches"]), counted)

    def test_each_picture_is_held_to_the_one_before_once(self):
        rng = random.Random(11)
        for number in range(5):
            what = desk_by_chance(rng)
            with self.subTest(number=number), mock.patch.object(
                    work_cut, "_differ", wraps=work_cut._differ) as differ:
                work_cut.cut(what)
                self.assertLess(differ.call_count, len(what["computers"][0]["pictures"]))

    def plainly(self, pictures: list[dict], numbers: Numbers) -> set[int]:
        """The rule as it is written, which takes long."""
        def lines(picture):
            found: dict = {}
            for one in picture["lines"]:
                letters = work_cut._letters(one["text"])
                if any(letters):
                    left, top = one["left"], one["top"]
                    found.setdefault(letters, []).append(
                        (left, top, left + one["width"], top + one["height"]))
            return found

        hour, held = 60 * numbers.around, [lines(picture) for picture in pictures]
        late = work_cut.ring.LATE_SECONDS
        new = [None if not number or picture["from"] - pictures[number - 1]["to"] > late else
               [(text, place) for text, places in held[number].items() for place in places
                if work_cut._is_new(text, place, held[number - 1], numbers.alike)]
               for number, picture in enumerate(pictures)]
        found = set()
        for number, picture in enumerate(pictures):
            at, lines_ = picture["from"], sum(map(len, held[number].values()))
            others = [new[other] for other, there in enumerate(pictures) if other != number
                      and new[other] is not None and abs(there["from"] - at) < hour]

            def is_moving(place):
                came = sum(any(abs(one[0] - place[0]) <= 12 and abs(one[1] - place[1]) <= 12
                               for _, one in its) for its in others)
                return came and came / len(others) >= numbers.moving

            if new[number] is None or new[number] and (
                    len(new[number]) / lines_ > numbers.many or any(
                        not is_moving(place) and all(
                            work_cut._is_new(text, place, held[other], numbers.alike)
                            for other in range(number) if pictures[other]["to"] > at - hour)
                        for text, place in new[number])):
                found.add(int(at // 60))
        return found

    def test_it_is_the_rule_as_it_is_written(self):
        rng = random.Random(3)
        told = came = 0
        for number in range(40):
            [one] = desk_by_chance(rng)["computers"]
            numbers = dataclasses.replace(NUMBERS, around=rng.choice([10, 30, 60]),
                                          moving=rng.choice([1 / 4, 1 / 8]))
            with self.subTest(number=number):
                expected = self.plainly(one["pictures"], numbers)
                self.assertEqual(work_cut._happened(one["pictures"], numbers.alike,
                                                    range(T0 // 60, T0 // 60 + 1440), numbers),
                                 expected)
            told += len(expected)
            came += len({one["from"] // 60 for one in one["pictures"]})
        self.assertTrue(0.2 < told / came < 0.8, "these days have too little to tell apart")


class OneComputerSpeaks(Case):
    def spoken(self, *computers) -> list[list]:
        return [[client, (begins - T0) // 60, (ends - T0) // 60]
                for client, begins, ends in work_cut.spoken(asked(*computers))]

    def test_two_computers_at_once_count_each_minute_once(self):
        both = computer(("a", 40)), computer(("a", 60), client="c_2")
        self.assertEqual(self.spoken(*both), [["c_1", 0, 40], ["c_2", 40, 60]])
        [found] = self.cut(*both)["stretches"]
        self.assertEqual((found["minutes"], found["clients"]), (60, ["c_1", "c_2"]))

    def test_the_one_of_which_more_pictures_were_read_in_the_five_minutes_speaks(self):
        busy = computer((NOTHING, 10), ("b", 5), client="c_2")
        busy["pictures"] = [
            {**picture, "from": picture["from"] + 30 * half, "to": picture["from"] + 30 + 30 * half,
             "lines": screen("b", number + half)}
            for number, picture in enumerate(busy["pictures"]) for half in (0, 1)]
        self.assertEqual(self.spoken(computer(("a", 20)), busy),
                         [["c_1", 0, 10], ["c_2", 10, 15], ["c_1", 15, 20]])

    def test_of_two_that_are_equal_the_one_of_the_minute_before_goes_on(self):
        first, second = computer((NOTHING, 5), ("a", 20)), computer(("a", 25), client="c_2")
        self.assertEqual(self.spoken(first, second), [["c_2", 0, 25]])
        self.assertEqual(self.spoken(second, first), [["c_2", 0, 25]])

    def test_the_one_in_whose_meeting_somebody_speaks_goes_before_every_other(self):
        call = computer((STANDS, 60), client="c_2", pictures=[],
                        meetings=[meeting(15, 45, client="c_2")])
        self.assertEqual(self.spoken(computer(("a", 60)), call),
                         [["c_1", 0, 20], ["c_2", 20, 40], ["c_1", 40, 60]])

    def test_a_call_that_two_computers_hear_stays_with_the_first(self):
        one = computer(("a", 60), meetings=[meeting(10, 50)])
        two = computer(("b", 1), (STANDS, 59), client="c_2",
                       meetings=[meeting(9, 51, client="c_2", name="m2")])
        self.assertEqual(self.spoken(one, two), [["c_1", 0, 14], ["c_2", 14, 46], ["c_1", 46, 60]])
        self.assertEqual([part["meeting"] for part in self.cut(one, two)["stretches"]],
                         [None, "m2", None])

    def test_a_minute_belongs_to_the_pairing_that_recorded_the_most_of_it(self):
        one = computer(("a", 40))
        one["pairings"] = [["c_0", T0, T0 + 1210], ["c_1", T0 + 1210, T0 + 2400]]
        self.assertEqual(self.spoken(one), [["c_0", 0, 20], ["c_1", 20, 40]])
        [stretch] = self.cut(one)["stretches"]
        self.assertEqual((stretch["clients"], stretch["times"]),
                         (["c_0", "c_1"], [["c_0", 0, 20], ["c_1", 20, 40]]))

    def test_time_in_which_nothing_happened_is_among_what_was_recorded(self):
        self.assertEqual(self.spoken(computer(("a", 20), (STANDS, 40), (NOTHING, 5), ("a", 5))),
                         [["c_1", 0, 60], ["c_1", 65, 70]])

    def test_the_words_of_the_others_do_not_count_for_the_stretch(self):
        """On the second computer the subject changes, and hardly anything else happens there."""
        beside = computer((STANDS, 60), client="c_2", pictures=[
            shot(0, 30, screen("b", 0), "c_2"), shot(30, 60, screen("c", 0), "c_2")])
        self.assertEqual(self.times(computer(("a", 60)), beside), [(0, 60, 60)])


class Gaps(Case):
    def test_fifteen_minutes_that_do_not_count_end_a_stretch_and_fourteen_do_not(self):
        for kind, why in ((NOTHING, "not_recorded"), (STANDS, "still")):
            with self.subTest(kind=kind):
                self.assertEqual(self.times(computer(("a", 20), (kind, 15), ("a", 20))),
                                 [(0, 20, 20), (35, 55, 20)])
                [one] = self.cut(computer(("a", 20), (kind, 14), ("a", 20)))["stretches"]
                self.assertEqual((one["minutes"], one["gaps"]), (40, [[20, 34, why]]))

    def test_time_of_both_kinds_is_one_gap_with_a_reason_for_each_part(self):
        parts = ("a", 20), (STANDS, 10), (NOTHING, 4), ("a", 20)
        [one] = self.cut(computer(*parts))["stretches"]
        self.assertEqual(one["gaps"], [[20, 30, "still"], [30, 34, "not_recorded"]])
        parts = ("a", 20), (STANDS, 10), (NOTHING, 5), ("a", 20)
        self.assertEqual(self.times(computer(*parts)), [(0, 20, 20), (35, 55, 20)])

    def test_what_was_deleted_is_told_apart_from_what_was_not_recorded(self):
        one = computer(("a", 20), (NOTHING, 30), ("a", 20), deleted=spans((25, 45)))
        self.assertEqual(self.cut(one)["aside"], [
            [20, 25, "not_recorded"], [25, 45, "deleted"], [45, 50, "not_recorded"]])

    def test_what_lies_before_the_first_recording_and_after_the_last_is_not_told(self):
        one = computer((NOTHING, 60), ("a", 20), (NOTHING, 60), deleted=spans((0, 30), (100, 120)))
        self.assertEqual(self.cut(one)["aside"], [])


class Meetings(Case):
    def test_a_meeting_goes_from_its_first_word_to_its_last(self):
        one = computer(("a", 90), meetings=[meeting(20, 65, said=(25 + 7 / 60, 59 + 54 / 60))])
        found = self.cut(one)["stretches"]
        self.assertEqual([(part["from"], part["to"], part["meeting"], part["words"])
                          for part in found],
                         [(0, 25, None, "read"), (25, 60, "m1", "read"), (60, 90, None, "read")])

    def test_without_words_it_is_the_listed_time_without_the_five_minutes_on_each_side(self):
        for transcript, says in (("waiting", "unread"), ("running", "unread"),
                                 ("unavailable", "unread"), ("failed", "failed"),
                                 ("ready", "none")):
            one = computer(("a", 90), meetings=[meeting(20, 65, said=None, transcript=transcript)])
            [call] = [part for part in self.cut(one)["stretches"] if part["meeting"]]
            with self.subTest(transcript=transcript):
                self.assertEqual((call["from"], call["to"], call["words"]), (25, 60, says))

    def test_one_that_was_heard_where_no_screen_was_recorded_counts(self):
        one = computer(("a", 20), (NOTHING, 60), ("a", 20), meetings=[meeting(25, 75)])
        found = self.cut(one)
        self.assertEqual([(part["from"], part["to"], part["meeting"])
                          for part in found["stretches"]],
                         [(0, 20, None), (30, 70, "m1"), (80, 100, None)])
        self.assertEqual(found["stretches"][1]["clients"], ["c_1"])
        self.assertEqual(found["aside"], [[20, 30, "not_recorded"], [70, 80, "not_recorded"]])

    def test_a_pause_within_one_is_not_filled_in_and_does_not_end_it(self):
        """Neither the screen nor the sound was recorded for twenty minutes."""
        one = computer(("a", 30), (NOTHING, 20), ("a", 30),
                       meetings=[meeting(5, 75, sound=((5, 30), (50, 75)))])
        [_, call, _] = self.cut(one)["stretches"]
        self.assertEqual((call["from"], call["to"], call["minutes"], call["gaps"]),
                         (10, 70, 40, [[30, 50, "not_recorded"]]))

    def test_two_without_a_minute_between_them_are_two_stretches(self):
        one = computer(("a", 80), meetings=[meeting(5, 45, said=(10, 40)),
                                            meeting(35, 75, said=(40, 70), name="m2")])
        self.assertEqual([(part["from"], part["to"], part["meeting"])
                          for part in self.cut(one)["stretches"]],
                         [(0, 10, None), (10, 40, "m1"), (40, 70, "m2"), (70, 80, None)])

    def test_a_short_one_is_listed_too(self):
        one = computer(("a", 40), meetings=[meeting(10, 25, said=(16.2, 18.5))])
        found = self.cut(one)
        self.assertEqual([(part["from"], part["to"]) for part in found["stretches"]],
                         [(0, 16), (16, 19), (19, 40)])
        self.assertEqual(found["small"], [])

    def test_no_word_cuts_it_and_it_can_last_for_hours(self):
        one = computer(("a", 60), ("b", 60), ("c", 60), meetings=[meeting(0, 180)])
        self.assertEqual([part["minutes"] for part in self.cut(one)["stretches"]
                          if part["meeting"]], [170])

    def test_one_that_goes_on_over_midnight_is_cut_to_the_day(self):
        late = meeting(1400, 1475, said=(1410, 1470))
        one = computer((NOTHING, 1380), ("a", 60), meetings=[late])
        self.assertEqual(self.times(one), [(1380, 1410, 30), (1410, 1440, 30)])
        early = meeting(-60, 45, said=(-50, 40))
        self.assertEqual(self.times(computer(("a", 60), meetings=[early])),
                         [(0, 40, 40), (40, 60, 20)])


class TheWords(Case):
    def test_it_is_cut_where_the_words_become_others(self):
        self.assertEqual(self.times(computer(("a", 25), ("b", 30), ("c", 20))),
                         [(0, 25, 25), (25, 55, 30), (55, 75, 20)])

    def test_what_comes_to_the_front_some_seconds_beside_a_minute_is_cut_there_too(self):
        for seconds, at in ((5, 25), (29, 25), (31, 26), (55, 26)):
            one = computer(("a", 25), ("b", 25))
            one["pictures"][24]["to"] += seconds
            one["pictures"][25]["from"] += seconds
            with self.subTest(seconds=seconds):
                self.assertEqual(self.times(one), [(0, at, at), (at, 50, 50 - at)])

    def test_going_to_and_fro_between_windows_for_one_thing_cuts_nothing(self):
        one = computer(*[(subject, 1) for _ in range(16) for subject in "abc"])
        self.assertEqual(self.times(one), [(0, 48, 48)])

    def test_two_hundred_changes_of_a_window_make_no_more_than_forty_stretches(self):
        rng = random.Random(5)
        for minutes in (1, 2, 3, 5):
            subjects = "abcdefghijklmnopqrst"
            parts = [(rng.choice(subjects), minutes) for _ in range(min(200, 1400 // minutes))]
            with self.subTest(minutes=minutes):
                self.assertLessEqual(len(self.times(computer(*parts))), 40)

    def alike(self, common: int, own: int) -> list[tuple[int, int, int]]:
        """The cut of a day whose two halves of thirty minutes have so many words in common, and so
        many each of its own. All of a half stands on the screen all the time, but for a line that
        changes and has no word."""
        both, one, other = (" ".join(words(subject)[:number])
                            for subject, number in (("x", common), ("a", own), ("b", own)))
        return self.times(computer(("a", 60), pictures=[
            shot(minute, minute + 1, [line(both), line(one if minute < 30 else other, top=300),
                                      line("ab" if minute % 2 else "cd", top=500)])
            for minute in range(60)]))

    def test_less_than_a_third_in_common_is_another_thing(self):
        self.assertEqual(self.alike(common=10, own=20), [(0, 60, 60)])
        self.assertEqual(self.alike(common=9, own=20), [(0, 30, 30), (30, 60, 30)])

    def test_it_is_a_share_of_the_side_that_has_fewer_words(self):
        """A page with a hundred words is about the same thing as a note of ten that stand on it."""
        few, many = words("a")[:10], [*words("a"), *words("b"), *words("c")]
        one = computer(("a", 60), pictures=[
            shot(minute, minute + 1, [line(" ".join(few if minute < 30 else many)),
                                      line("ab" if minute % 2 else "cd", top=500)])
            for minute in range(60)])
        self.assertEqual(self.times(one), [(0, 60, 60)])

    def test_digits_and_words_of_two_letters_tell_nothing(self):
        """The two halves have nothing in common but these."""
        same = "12 345 6789 ab cd ef gh ij kl mn op qr"
        one = computer(("a", 30), ("b", 30))
        for picture in one["pictures"]:
            picture["lines"] = [*picture["lines"], line(same, top=700)]
        self.assertEqual(self.times(one), [(0, 30, 30), (30, 60, 30)])

    def test_the_marks_of_what_was_left_out_are_no_words(self):
        """Half of the words of each side would be those of the marks."""
        marks = "[password left out] [card number left out] [account number left out]"
        one = computer(("a", 60), pictures=[
            shot(minute, minute + 1, [line(" ".join(words("ab"[minute >= 30])[:6])),
                                      line(marks, top=300),
                                      line("ab" if minute % 2 else "cd", top=500)])
            for minute in range(60)])
        self.assertEqual(self.times(one), [(0, 30, 30), (30, 60, 30)])

    def test_words_are_compared_as_the_search_compares_them(self):
        spelled = ["Cafe\u0301 Mu\u0308nze Stra\u00dfe", "CAF\u00c9 M\u00dcNZE STRASSE"]
        one = computer(("a", 60), pictures=[
            shot(minute, minute + 1, [line(spelled[minute >= 30]),
                                      line("ab" if minute % 2 else "cd", top=500)])
            for minute in range(60)])
        self.assertEqual(self.times(one), [(0, 60, 60)])

    def panel(self, *subjects: str) -> dict:
        """A computer that shows each of these subjects for half an hour, below a panel in which
        half as many words stand as in a window."""
        above, below = line(" ".join(words("p")[:21]), top=4), " ".join
        return computer(("a", 30 * len(subjects)), pictures=[
            shot(minute, minute + 1, [
                above, line(below(words(subjects[minute // 30]))),
                line("ab" if minute % 2 else "cd", top=500)])
            for minute in range(30 * len(subjects))])

    def test_the_lines_of_the_desktop_tell_nothing(self):
        self.assertEqual(self.times(self.panel(*"abcd")),
                         [(0, 30, 30), (30, 60, 30), (60, 90, 30), (90, 120, 30)])

    def test_they_are_learned_from_the_time_around_the_day_as_well(self):
        one = self.panel(*"ab")
        self.assertEqual(self.times(one), [(0, 60, 60)], "two scenes tell nothing of a desktop")
        around = [{**picture, "from": picture["from"] - 7200, "to": picture["to"] - 7200}
                  for picture in self.panel(*"cde")["pictures"]]
        self.assertEqual(self.times({**one, "around": around}), [(0, 30, 30), (30, 60, 30)])

    def test_a_computer_that_shows_one_window_all_day_has_its_words(self):
        """Every line of it stands in every scene, as those of the desktop do elsewhere."""
        shown = [line(" ".join(words("a")[:10])), line("ab", top=500)]
        one = computer(*[part for _ in range(5) for part in (("a", 10), (NOTHING, 5))], pictures=[
            shot(15 * number + minute, 15 * number + minute + 1, shown[:1 + minute % 2])
            for number in range(5) for minute in range(10)])
        self.assertEqual({part["words"] for part in self.cut(one)["stretches"]}, {"read"})

    def test_nothing_is_cut_nearer_than_five_minutes_to_an_end(self):
        self.assertEqual(self.times(computer(("a", 30), ("b", 5))), [(0, 30, 30), (30, 35, 5)])
        self.assertEqual(self.times(computer(("a", 30), ("b", 4))), [(0, 34, 34)])
        self.assertEqual(self.times(computer(("a", 5), ("b", 30))), [(0, 5, 5), (5, 35, 30)])
        self.assertEqual(self.times(computer(("a", 4), ("b", 30))), [(0, 34, 34)])

    def test_the_least_alike_of_several_places_is_the_one(self):
        """Between two things there are three minutes in which a word of each stands on the
        screen."""
        one = computer(("a", 30), ("m", 3), ("b", 30))
        for minute, picture in enumerate(one["pictures"]):
            if 30 <= minute < 33:
                picture["lines"] = [line(" ".join([*words("b"), *words("a")[:4]]))]
        self.assertEqual(self.times(one), [(0, 30, 30), (30, 63, 33)])

    def test_two_places_lie_five_minutes_apart(self):
        found = self.times(computer(("a", 20), ("b", 5), ("c", 5), ("d", 5), ("e", 20)))
        self.assertEqual(found, [(0, 20, 20), (20, 25, 5), (25, 30, 5), (30, 35, 5), (35, 55, 20)])
        found = self.times(computer(("a", 20), ("b", 3), ("c", 3), ("d", 3), ("e", 20)))
        self.assertTrue(all(minutes >= 5 for _, _, minutes in found), found)

    def test_time_that_is_not_read_stands_by_itself(self):
        """Such as the last hour of the day in the evening. Whoever gives a name to what stood on
        the screen before would give it to that hour too."""
        for kind in ("unread", "failed"):
            for begins, ends in ((0, 10), (0, 25), (30, 50), (60, 80), (75, 80)):
                one = computer(("a", 80))
                one[kind] = spans((begins, ends))
                one["pictures"] = [picture for picture in one["pictures"]
                                   if not T0 + 60 * begins <= picture["from"] < T0 + 60 * ends]
                with self.subTest(kind=kind, begins=begins):
                    found = self.cut(one, numbers=dataclasses.replace(NUMBERS, long=100))
                    self.assertEqual(
                        [(part["from"], part["to"], part["words"]) for part in found["stretches"]],
                        [part for part in ((0, begins, "read"), (begins, ends, kind),
                                           (ends, 80, "read")) if part[0] < part[1]])

    def test_a_single_recording_without_words_cuts_nothing(self):
        one = computer(("a", 50))
        one["failed"] = spans((20, 25))
        one["pictures"] = [picture for picture in one["pictures"]
                           if not T0 + 1200 <= picture["from"] < T0 + 1500]
        [found] = self.cut(one)["stretches"]
        self.assertEqual((found["from"], found["to"], found["words"]), (0, 50, "in_part"))

    def test_so_does_time_in_which_no_word_stood_on_the_screen(self):
        """A film that fills the screen between two texts."""
        film = [shot(minute, minute + 1, [line("ab" if minute % 2 else "cd")])
                for minute in range(20, 55)]
        one = computer(("a", 80))
        one["pictures"][20:55] = film
        self.assertEqual([(part["from"], part["to"], part["words"])
                          for part in self.cut(one)["stretches"]],
                         [(0, 20, "read"), (20, 55, "none"), (55, 80, "read")])

    def test_a_gap_within_a_stretch_does_not_hide_a_border(self):
        one = computer(("a", 25), (NOTHING, 8), ("b", 25))
        self.assertEqual(self.times(one), [(0, 25, 25), (33, 58, 25)])


class Lengths(Case):
    def test_eight_hours_of_one_thing_come_as_eight_stretches_or_more(self):
        found = self.times(computer(("a", 480)))
        self.assertGreaterEqual(len(found), 8)
        self.assertLessEqual(max(minutes for _, _, minutes in found), 60)

    def test_an_hour_stays_whole_and_a_minute_more_is_cut(self):
        self.assertEqual(len(self.times(computer(("a", 60)))), 1)
        self.assertEqual(len(self.times(computer(("a", 61)))), 2)

    def test_a_long_one_is_cut_where_it_is_least_alike(self):
        for border in (15, 40, 65):
            with self.subTest(border=border):
                self.assertIn(border, [ends for _, ends, _ in self.times(self.halves(border))])

    def halves(self, border: int) -> dict:
        """A computer that shows two things in eighty minutes. Half of the words of the one are
        those of the other, so no border is seen by them."""
        same = line(" ".join(words("a")[:20]))
        return computer(("a", 80), pictures=[
            shot(minute, minute + 1, [
                same, line(" ".join(words("b" if minute < border else "c")[:20]), top=300),
                line("ab" if minute % 2 else "cd", top=500)]) for minute in range(80)])

    def test_no_nearer_than_a_quarter_of_an_hour_to_its_ends(self):
        for border in (10, 70):
            with self.subTest(border=border):
                found = self.times(self.halves(border))
                self.assertEqual(len(found), 2)
                self.assertTrue(all(minutes >= 15 for _, _, minutes in found), found)

    def test_of_places_that_are_all_alike_it_is_the_middle(self):
        one = computer(("a", 90), pictures=[
            shot(minute, minute + 1, [line("one two three"),
                                      line("ab" if minute % 2 else "cd", top=500)])
            for minute in range(90)])
        self.assertEqual(self.times(one), [(0, 45, 45), (45, 90, 45)])

    def test_time_without_words_is_not_cut(self):
        """A server without a recognizer knows the recordings and the meetings, and nothing by which
        to put a border anywhere else."""
        one = computer((STANDS, 200), pictures=[], unread=spans((0, 200)),
                       meetings=[meeting(95, 135)])
        found = self.cut(one)["stretches"]
        self.assertEqual([(part["from"], part["to"], part["words"]) for part in found],
                         [(0, 100, "unread"), (100, 130, "read"), (130, 200, "unread")])


class HowMany(Case):
    def test_no_day_has_more_than_forty(self):
        parts = [(f"{first}{second}", 6) for first in "abcdefgh" for second in "abcdefg"]
        found = self.cut(computer(*parts), numbers=NUMBERS)
        self.assertEqual(len(found["stretches"]), 40)
        more = self.cut(computer(*parts), numbers=dataclasses.replace(NUMBERS, most=1000))
        self.assertEqual(len(more["stretches"]), 56)

    def test_the_two_that_are_most_alike_become_one(self):
        both = " ".join(words("x")[:9])
        one = computer(("a", 20), ("b", 20), ("c", 20), ("d", 20))
        for minute, picture in enumerate(one["pictures"]):
            if 20 <= minute < 60:       # b and c have something in common, but less than a third
                picture["lines"] = [*picture["lines"], line(both, top=400)]
        numbers = dataclasses.replace(NUMBERS, most=3)
        self.assertEqual(self.times(one, numbers=numbers),
                         [(0, 20, 20), (20, 60, 40), (60, 80, 20)])

    def test_only_neighbors_do(self):
        one = computer(("a", 20), (NOTHING, 15), ("a", 20), (NOTHING, 15), ("a", 20),
                       meetings=[meeting(50, 65, said=(50, 55))])
        numbers = dataclasses.replace(NUMBERS, most=1)
        self.assertEqual([(part["from"], part["to"]) for part in
                          self.cut(one, numbers=numbers)["stretches"]],
                         [(0, 20), (35, 50), (50, 55), (70, 90)])

    def test_less_than_five_minutes_alone_are_counted_and_not_listed(self):
        found = self.cut(computer(("a", 20), (NOTHING, 15), ("a", 4), (NOTHING, 15), ("a", 5)))
        self.assertEqual([(one["from"], one["to"]) for one in found["stretches"]],
                         [(0, 20), (54, 59)])
        self.assertEqual(found["small"], [[35, 39]])

    def test_each_part_that_counts_of_a_small_one_is_told(self):
        found = self.cut(computer(("a", 1), (NOTHING, 3), ("a", 2), (NOTHING, 20), ("a", 1)))
        self.assertEqual((found["stretches"], found["small"]), ([], [[0, 1], [4, 6], [26, 27]]))


class Named(Case):
    """What has a name already."""

    def test_it_is_not_among_the_stretches_and_ends_them(self):
        found = self.cut(computer(("a", 60)), named=[(20, 30)])
        self.assertEqual([(one["from"], one["to"], one["gaps"]) for one in found["stretches"]],
                         [(0, 20, []), (30, 60, [])])
        self.assertEqual(found["aside"], [])

    def test_a_minute_of_it_ends_a_stretch(self):
        self.assertEqual(self.times(computer(("a", 60)), named=[(30, 31)]),
                         [(0, 30, 30), (31, 60, 29)])

    def test_one_that_lies_in_a_gap_ends_it_too(self):
        """Somebody has counted a part of the time in which nothing happened."""
        found = self.cut(computer(("a", 20), (STANDS, 12), ("a", 20)), named=[(24, 28)])
        self.assertEqual([(one["from"], one["to"]) for one in found["stretches"]],
                         [(0, 20), (32, 52)])
        self.assertEqual(found["aside"], [[20, 24, "still"], [28, 32, "still"]])

    def test_a_part_of_a_meeting(self):
        one = computer(("a", 60), meetings=[meeting(5, 55)])
        found = self.cut(one, named=[(10, 20), (30, 35)])
        self.assertEqual([(part["from"], part["to"], part["meeting"])
                          for part in found["stretches"]],
                         [(0, 10, None), (20, 30, "m1"), (35, 50, "m1"), (50, 60, None)])

    def test_a_day_that_has_names_only(self):
        found = self.cut(computer(("a", 60), (NOTHING, 10), ("a", 10)), named=[(0, 60), (70, 80)])
        self.assertEqual(found, {"stretches": [], "small": [], "aside": [[60, 70, "not_recorded"]]})

    def test_what_is_left_between_two_names_is_small_where_it_is_short(self):
        found = self.cut(computer(("a", 60)), named=[(0, 30), (33, 60)])
        self.assertEqual((found["stretches"], found["small"]), ([], [[30, 33]]))


class WhereToLook(Case):
    """The computer that stands at the end of what is not listed, for a link into its film."""

    def ends(self, *computers, named=()) -> tuple[list, list]:
        found = work_cut.cut(asked(*computers),
                             [(T0 + 60 * begins, T0 + 60 * ends) for begins, ends in named])
        return ([[(one[0] - T0) // 60, one[2]] for one in found["small"]],
                [[(one[0] - T0) // 60, *one[2:]] for one in found["aside"]])

    def test_it_is_the_one_that_speaks_for_the_first_minute(self):
        first = computer(("a", 20), (STANDS, 20), ("a", 3))
        second = computer((NOTHING, 63), ("b", 3), (NOTHING, 20), ("b", 20), client="c_2")
        self.assertEqual(self.ends(first, second), (
            [[40, "c_1"], [63, "c_2"]],
            [[20, "still", "c_1"], [43, "not_recorded", "c_1"], [66, "not_recorded", "c_2"]]))

    def test_a_place_for_which_two_speak_is_one(self):
        shown = screen("a", 0)
        first = computer(("a", 20), (STANDS, 10), pictures=[
            *computer(("a", 20))["pictures"], shot(20, 25, shown), shot(25, 30, shown)])
        second = computer((STANDS, 50), ("b", 20), client="c_2", pictures=[
            *(shot(5 * number, 5 * number + 5, shown, "c_2") for number in range(10)),
            *computer((NOTHING, 50), ("b", 20), client="c_2")["pictures"]])
        found = work_cut.cut(asked(first, second))
        self.assertEqual([[(begins - T0) // 60, (ends - T0) // 60, why, client]
                          for begins, ends, why, client in found["aside"]],
                         [[21, 50, "still", "c_1"]])

    def test_of_deleted_time_it_is_the_computer_that_lost_it(self):
        first = computer(("a", 20), (NOTHING, 40), ("a", 20))
        second = computer(client="c_2", deleted=spans((30, 50)))
        self.assertEqual(self.ends(first, second)[1], [
            [20, "not_recorded", "c_1"], [30, "deleted", "c_2"], [50, "not_recorded", "c_1"]])


class About(Case):
    """What is said of time that has a name."""

    def about(self, what: dict, *times: tuple[int, int], client: str = "c_1") -> tuple:
        said = work_cut.about(what, [[client, T0 + 60 * begins, T0 + 60 * ends]
                                     for begins, ends in times])
        self.assertEqual([key for key in said if key != "about"], ["meeting", "words"])
        return said["meeting"], said["words"]

    def test_it_says_of_each_stretch_what_the_cut_says_of_it(self):
        rng = random.Random(8)
        for number in range(40):
            what = by_chance(rng)
            found = work_cut.cut(what)
            with self.subTest(number=number):
                for one in found["stretches"]:
                    self.assertEqual(
                        work_cut.about(what, one["times"]),
                        {key: one[key] for key in ("meeting", "words", "about") if key in one})

    def test_time_that_holds_a_meeting_and_other_work_is_what_most_of_it_is(self):
        one = computer(("a", 60), meetings=[meeting(15, 45, said=(20, 40), transcript="ready")])
        for times, says in ((((20, 40),), ("m1", "read")), (((10, 40),), ("m1", "read")),
                            (((0, 40),), (None, "read")), (((0, 10), (20, 40)), ("m1", "read")),
                            (((0, 20), (38, 40)), (None, "read"))):
            with self.subTest(times=times):
                self.assertEqual(self.about(asked(one), *times), says)

    def test_the_words_of_a_meeting_are_what_was_said_there(self):
        for transcript, says in (("waiting", "unread"), ("failed", "failed"), ("ready", "none")):
            one = computer(("a", 60), meetings=[meeting(15, 45, said=None, transcript=transcript)])
            with self.subTest(transcript=transcript):
                self.assertEqual(self.about(asked(one), (20, 40)), ("m1", says))
                self.assertEqual(self.about(asked(one), (0, 20)), (None, "read"))
                self.assertEqual(self.about(asked(one), (35, 60)), (None, "read"),
                                 "the smaller part of it is a meeting")

    def test_each_minute_is_judged_by_the_computer_that_is_named(self):
        """The one that would speak for it now can be another one, since more was read."""
        first = computer(("a", 40))
        second = computer((STANDS, 40), client="c_2", unread=spans((0, 40)), pictures=[])
        what = asked(first, second)
        self.assertEqual(self.about(what, (0, 40)), (None, "read"))
        self.assertEqual(self.about(what, (0, 40), client="c_2"), (None, "unread"))

    def test_time_of_which_no_recording_is_left_has_no_words(self):
        what = asked(computer(("a", 40)))
        self.assertEqual(self.about(what, (50, 60)), (None, "none"))
        self.assertEqual(self.about(what, (0, 40), client="c_9"), (None, "none"))
        self.assertEqual(self.about(what), (None, "none"))
        self.assertEqual(self.about(what, (30, 60)), (None, "read"), "a part of it is left")


class APartOfADay(Case):
    def part(self, what: dict, begins: int, ends: int) -> dict:
        """What `text_search.asked` would give for so many minutes of this day."""
        first, last = T0 + 60 * begins, T0 + 60 * ends

        def within(stretches):
            return [[max(first, since), min(last, until)] for since, until in stretches
                    if max(first, since) < min(last, until)]

        computers = []
        for one in what["computers"]:
            pictures = sorted([*one["around"], *one["pictures"]], key=lambda one: one["from"])
            inside = [one["to"] > first and one["from"] < last for one in pictures]
            computers.append({
                **one, **{name: within(one[name]) for name in (
                    "recorded", "deleted", "unread", "in_part", "failed")},
                "pairings": [[client, *span] for client, *own in one["pairings"]
                             for span in within([own])],
                "pictures": [one for one, within in zip(pictures, inside) if within],
                "around": [one for one, within in zip(pictures, inside) if not within
                           and one["to"] > first - 3600 and one["from"] < last + 3600]})
        return {**what, "start": first, "end": last, "computers": computers}

    def test_ten_minutes_beyond_a_gap_are_enough_to_say_why_it_does_not_count(self):
        rng = random.Random(17)
        seen = 0
        for number in range(60):
            what = by_chance(rng, computers=1) if number % 3 else desk_by_chance(rng)
            gaps: list[list[tuple[int, int, str]]] = []
            for begins, ends, why, _ in work_cut.cut(what)["aside"]:
                if not (gaps and gaps[-1][-1][1] == begins):
                    gaps.append([])
                gaps[-1].append((begins, ends, why))
            for gap in gaps:
                begins, ends, why = gap[0]
                if why == "still":      # a person can have counted the first part of it
                    begins += 60 * rng.randrange((ends - begins) // 60)
                    seen += 1
                part = self.part(what, (begins - T0) // 60 - 10, (gap[-1][1] - T0) // 60 + 10)
                with self.subTest(number=number, gap=gap, begins=begins):
                    self.assertEqual([(max(first, begins), min(last, gap[-1][1]), its)
                                      for first, last, its, _ in work_cut.cut(part)["aside"]
                                      if first < gap[-1][1] and last > begins],
                                     [(begins, ends, why), *gap[1:]])
        self.assertGreater(seen, 20, "a day of these has hardly any time that stands still")


class NamedDays(Case):
    """A day that has names is asked for again and again, and most of it need not be looked at."""

    def compared(self, what: dict, *named: tuple[int, int]) -> int:
        """How many pictures are held to the one before for a cut."""
        with mock.patch.object(work_cut, "_differ", wraps=work_cut._differ) as differ:
            work_cut.cut(what, [(T0 + 60 * begins, T0 + 60 * ends) for begins, ends in named])
        return differ.call_count

    def test_pictures_are_compared_around_the_minutes_that_have_no_name(self):
        what = asked(computer(("a", 480)))
        self.assertEqual(self.compared(what), 479, "each but the first")
        self.assertEqual(self.compared(what, (0, 480)), 0)
        self.assertEqual(self.compared(what, (0, 200), (205, 480)), 10 + 5 + 10)

    def test_a_minute_in_which_something_happened_is_done(self):
        busy = computer(("a", 60))
        busy["pictures"] = [
            {**picture, "from": picture["from"] + 15 * part, "to": picture["from"] + 15 * part + 15,
             "lines": screen("a", 4 * minute + part)}
            for minute, picture in enumerate(busy["pictures"]) for part in range(4)]
        self.assertEqual(self.compared(asked(busy)), 59)

    def test_the_words_of_the_day_are_not_learned_for_a_rest_of_some_minutes(self):
        what = asked(computer(("a", 480)))
        with mock.patch.object(work_cut.digest, "desktop", side_effect=AssertionError):
            found = work_cut.cut(what, [(T0, T0 + 60 * 200), (T0 + 60 * 209, T0 + 60 * 480)])
            self.assertEqual([one["minutes"] for one in found["stretches"]], [9])
            with self.assertRaises(AssertionError):
                work_cut.cut(what, [(T0, T0 + 60 * 200), (T0 + 60 * 210, T0 + 60 * 480)])

    def test_what_stands_still_is_what_it_is_on_a_day_without_a_name(self):
        """Also where a name covers a part of such a time, however short what is left of it."""
        def still(found):
            return {minute for begins, ends, why, _ in found["aside"] if why == "still"
                    for minute in range(begins // 60, ends // 60)}

        rng = random.Random(21)
        seen = 0
        for number in range(80):
            what = by_chance(rng) if number % 3 else desk_by_chance(rng)
            everything, named, at = still(work_cut.cut(what)), [], T0
            while at < T0 + 60 * 600:
                at += 60 * rng.randint(0, 30)
                named.append((at, at := at + 60 * rng.randint(1, 40)))
            taken = {minute for begins, ends in named
                     for minute in range(begins // 60, ends // 60)}
            with self.subTest(number=number):
                self.assertEqual(still(work_cut.cut(what, named)), everything - taken)
            seen += bool(everything & taken and everything - taken)
        self.assertGreater(seen, 40, "hardly a day of these has such a time with a name")


class HowItIsRead(Case):
    def test_each_word_for_it(self):
        read = computer(("a", 20))["pictures"]
        bare = [shot(minute, minute + 1, [line("ab" if minute % 2 else "cd")])
                for minute in range(20)]
        for pictures, lists, says in (
                (read, {}, "read"), (read[:13], {"unread": spans((13, 20))}, "in_part"),
                (read, {"in_part": spans((10, 20))}, "in_part"),
                (read[:13], {"failed": spans((13, 20))}, "in_part"),
                (bare, {}, "none"), ([], {"unread": spans((0, 20))}, "unread"),
                (bare, {"in_part": spans((0, 20))}, "unread"),
                ([], {"failed": spans((0, 20))}, "failed"),
                ([], {"failed": spans((0, 10)), "unread": spans((10, 20))}, "unread")):
            with self.subTest(says=says, lists=lists):
                found = self.cut(computer((STANDS, 20), pictures=pictures, **lists),
                                 numbers=dataclasses.replace(NUMBERS, short=10))
                self.assertEqual([(one["minutes"], one["words"]) for one in found["stretches"]],
                                 [(20, says)])


class TheNumbers(Case):
    """Each number of the rules is used where the rule says so."""

    def test_they_are_those_of_the_rules(self):
        self.assertEqual(dataclasses.asdict(NUMBERS), {
            "still": 10, "alike": 0.9, "many": 1 / 5, "around": 60, "moving": 1 / 4,
            "hole": 15, "side": 10, "low": 1 / 3, "short": 5, "long": 60, "most": 40})

    def test_another_number_gives_another_cut(self):
        def lengths(one, **changed):
            return [part[2] for part in self.times(one, numbers=dataclasses.replace(
                NUMBERS, **changed))]

        rest = computer(("a", 20), (STANDS, 12), ("a", 20))
        self.assertEqual((lengths(rest), lengths(rest, still=13)), ([40], [52]))
        self.assertEqual((lengths(rest), lengths(rest, hole=12)), ([40], [20, 20]))
        two = computer(("a", 20), ("b", 20))
        self.assertEqual((lengths(two), lengths(two, low=0.0)), ([20, 20], [40]))
        self.assertEqual((lengths(two), lengths(two, short=21)), ([20, 20], [40]))
        self.assertEqual(lengths(computer(("a", 60)), long=45), [30, 30])
        self.assertEqual(lengths(computer(("a", 20), ("b", 20)), most=1), [40])
        shaky = computer((STANDS, 30), pictures=[
            shot(5 * number, 5 * number + 5, [line("neighborly" if number % 2 else "neighhorIy")])
            for number in range(6)])
        self.assertEqual((lengths(shaky), lengths(shaky, alike=0.8)), ([30], []))
        said = words("news")

        def desktop(news):
            """A picture in each minute of a desktop, with one line that `news` gives."""
            return computer((STANDS, 40), pictures=[shot(
                minute, minute + 1, rows(line(news(minute), top=1500))) for minute in range(40)])

        turns = desktop(lambda minute: f"{said[minute % 2]} {said[minute % 2]}")
        self.assertEqual((lengths(turns), lengths(turns, many=1 / 22)), ([], [40]))
        self.assertEqual((lengths(turns, moving=1), lengths(turns, moving=1, around=1)), ([], [40]))
        news = desktop(lambda minute: f"{said[minute]} {said[minute]}")
        self.assertEqual((lengths(news), lengths(news, moving=1.1)), ([], [40]))

    def test_how_many_minutes_are_held_to_each_other(self):
        """For twelve minutes each window comes to the front for three. With three minutes on each
        side every window is a thing of its own."""
        one = computer(*[(subject, 6) for _ in range(4) for subject in "ab"])
        self.assertEqual(self.times(one), [(0, 48, 48)])
        self.assertEqual(len(self.times(one, numbers=dataclasses.replace(NUMBERS, side=3))), 8)


class ByChance(Case):
    def test_lengths_and_what_was_left_out_add_up_to_the_recorded_time(self):
        """`Case.cut` holds every cut to that. Here it is held for days that nobody has chosen."""
        rng = random.Random(20260314)
        for number in range(60):
            what = by_chance(rng)
            named, at = [], 0
            while rng.random() < 0.6 and at < 600:
                at += rng.randint(0, 90)
                named.append((at, at := at + rng.randint(1, 60)))
            with self.subTest(number=number):
                for one in self.cut(*what["computers"], named=named)["stretches"]:
                    if one["meeting"] is None:
                        self.assertGreaterEqual(one["minutes"], NUMBERS.short)


def of_tuesday(**more) -> dict:
    """The cut that `work_case` has, with the computer on which to look at what does not count."""
    found = work_case.cut(**more)
    return {**found, "aside": [[*one, work_case.DESK] for one in found["aside"]]}


class Tuesday(work_case.Case):
    def test_the_invented_tuesday_is_cut_into_its_eleven_stretches(self):
        self.assertEqual(work_cut.cut(self.asked()), of_tuesday())

    def test_what_has_a_name_is_left_out_of_it(self):
        named = [(at, until) for title, _, times in work_case.PIECES for span in times
                 for _, at, until in work_case.times(*span.split())]
        found = work_cut.cut(self.asked(), named)
        self.assertEqual([[work_case.shown(one["from"]), work_case.shown(one["to"])]
                          for one in found["stretches"]], [["13:45", "13:54"]])
        self.assertEqual(found["aside"], of_tuesday()["aside"])

    def test_the_time_that_stood_still_was_recorded(self):
        self.assertEqual(
            [[client, work_case.shown(begins), work_case.shown(ends)]
             for client, begins, ends in work_cut.spoken(self.asked())],
            [[work_case.DESK, "09:02", "09:48"], [work_case.DESK, "09:56", "11:40"],
             [work_case.DESK, "12:25", "16:30"]])

    def test_the_cut_of_another_day_is_empty(self):
        first, last = self.by.day(work_case.DAY + timedelta(days=1))
        self.assertEqual(work_cut.cut({"start": first, "end": last, "computers": []}),
                         {"stretches": [], "small": [], "aside": []})


class TuesdayWithTwoComputers(work_case.Case):
    SECOND = True

    def test_a_second_computer_changes_whose_minutes_they_are_and_no_length(self):
        self.assertEqual(work_cut.cut(self.asked()), of_tuesday(second=True))


if __name__ == "__main__":
    unittest.main()
