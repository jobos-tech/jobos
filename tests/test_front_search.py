"""The search for words on the screens in one application: `app` of `text_search.search` and of the
request, `--app` of `jobos server search`, and what each says of a time without a log of the
windows."""

import random
import unittest

from jobos.server import text_search
from jobos.server.refused import Refused
from tests import test_text_api, test_text_cli, text_search_case
from tests.front_case import MAIL, NOTES, OUT, SHEET, Log
from tests.test_text_cli import span
from tests.text_search_case import P, T0, WAITS


class Case(Log, text_search_case.Case):
    began = T0

    def setUp(self):
        super().setUp()
        self.client = self.studio


class InAnApplication(Case):
    def test_a_search_in_an_application_finds_no_word_from_another(self):
        self.shown(T0, *((at, "The north shelves") for at in range(0, 300, 60)), ended=T0 + 300)
        self.noted((0, SHEET), (50, MAIL), (170, SHEET), (290, NOTES), end=300)
        self.assertEqual(self.found("shelves"), [(0, 300)])
        self.assertEqual(self.found("shelves", app="calc"), [(180, 290), (0, 50)],
                         "a place ends where the application was left")
        self.assertEqual(self.found("shelves", app="mail"), [(60, 170)])
        self.assertEqual(self.found("south", app="calc"), [])
        self.assertEqual(self.found("shelves", app="text editor"), [],
                         "no picture was taken while it was in front")

    def test_an_application_is_named_by_a_part_of_its_name_whatever_its_case(self):
        self.shown(T0, (0, "one"), (60, "one"), ended=T0 + 120)
        self.noted((0, ("org.example.a", "Caf\u00e9 Notes", "Mail")), (60, SHEET), end=120)
        for app in ("caf\u00e9", "CAFE\u0301", " Notes ", "\u00e9 n"):
            self.assertEqual(self.found("one", app=app), [(0, 60)], ascii(app))
        for app in ("cafe", "example", "mail", "north-shelves"):
            self.assertEqual(self.found("one", app=app), [], app)
        self.assertEqual(self.found("one", app="o"), [(0, 120)], "both have it in their names")

    def test_an_application_has_to_be_named(self):
        for app in ("", " ", "\t\u00a0"):
            with self.subTest(app=ascii(app)), self.assertRaises(Refused) as refused:
                self.search("one", app=app)
            self.assertEqual((refused.exception.status, refused.exception.code),
                             (400, "bad_query"))

    def test_the_moment_at_which_a_picture_was_taken_decides(self):
        self.shown(T0, (0, "one", 9.204), (60, "one", 70), (120, "one", 125), ended=T0 + 180)
        self.noted((0, MAIL), (9.204, SHEET), (70, NOTES), (124.9, SHEET), (125, MAIL), end=180)
        self.assertEqual(self.found("one", app="calc"), [(9.204, 60)])
        self.assertEqual(self.found("one", app="editor"), [(70, 120)])
        self.assertEqual(self.found("one", app="mail"), [(125, 180)])

    def test_a_picture_stands_for_no_time_of_another_application(self):
        """It goes on until the next one is taken, and another application can have come before."""
        self.shown(T0, (0, "one of the letters"), (15, "one of the shelves"), ended=T0 + 60)
        self.noted((0, MAIL), (5, SHEET), end=60)
        self.assertEqual(self.found("one", app="mail"), [(0, 5)])
        self.assertEqual(self.found("one", app="calc"), [(15, 60)])
        for app in ("mail", "calc"):
            self.assertEqual(self.found("letters", app=app, start=T0 + 5, end=T0 + 15), [], app)

    def test_a_picture_has_all_the_times_of_its_application_and_each_is_a_place(self):
        """A look into another application is over before the next picture is taken, and the screen
        looks as it did before."""
        self.shown(T0, (0, "one"), (200, "-"), ended=T0 + 300)
        self.noted((0, SHEET), (100, MAIL), (103, SHEET), (150, OUT), (152, SHEET), end=300)
        found = [(152, 200), (103, 150), (0, 100)]
        self.assertEqual(self.found("one", app="calc"), found)
        self.assertEqual({place["at"] for place in self.places("one", app="calc")}, {T0})
        self.assertEqual(self.found("one", app="mail"), [])
        self.assertEqual(self.found("one", app="calc", start=T0 + 120, end=T0 + 160),
                         [(152, 160), (120, 150)])
        pages, after = [], {}
        while after is not None:
            answer = self.search("one", app="calc", limit=1, **after)
            pages += [(place["from"] - T0, place["to"] - T0) for place in answer["places"]]
            after = answer["next"] and {"after": answer["next"]}
        self.assertEqual(pages, found)

    def test_a_moment_of_the_log_is_no_finer_than_one_of_a_picture(self):
        """The word that asks for the older places has thousandths of a second."""
        self.shown(T0, (0, "one"), ended=T0 + 300)
        self.noted((0, SHEET), (100, MAIL), (100.00077, SHEET), end=300)
        answer = self.search("one", app="calc", limit=1)
        self.assertEqual(answer["places"][0]["from"], T0 + 100.001)
        [older] = self.search("one", app="calc", after=answer["next"])["places"]
        self.assertEqual((older["from"], older["to"]), (T0, T0 + 100))

    def test_a_moment_is_known_to_a_second(self):
        """A recording is named by the second in which it began, and its pictures are counted from
        there: one that shows a window can seem to have been taken before that came."""
        for came, mail, calc in ((60.6, [(0, 60)], [(60.6, 180)]), (61, [(0, 61)], [(120, 180)]),
                                 (64.9, [(0, 64.9)], [(120, 180)])):
            with self.subTest(came=came):
                self.studio = self.client = self.paired(f"studio {came}")
                self.shown(T0, (0, "one"), (60, "one"), (120, "one"), ended=T0 + 180)
                self.noted((0, MAIL), (came, SHEET), end=180)
                only = {"clients": [self.client.id]}
                self.assertEqual(self.found("one", app="mail", **only), mail)
                self.assertEqual(self.found("one", app="calc", **only), calc)

    def test_of_the_two_in_that_second_it_is_the_one_that_was_there_for_longer(self):
        """And where one of them is what was left out, the other one."""
        self.shown(T0, (0, "one"), (5, "-"), (60, "one"), (65, "-"), ended=T0 + 300)
        self.noted((0, MAIL), (0.4, SHEET), (0.8, MAIL), (5, NOTES), (59, SHEET), (60.9, OUT),
                   end=300)
        self.assertEqual(self.found("one", app="mail"), [(0.8, 5), (0, 0.4)])
        self.assertEqual(self.found("one", app="calc"), [(60, 60.9)])
        self.shown(T0 + 300, (0, "one"), (1.2, "-"), ended=T0 + 600)
        self.noted((300, SHEET), (300.8, MAIL), end=600)
        self.assertEqual(self.found("one", app="calc")[0], (300, 300.8))
        self.assertEqual(self.found("one", app="mail")[0], (0.8, 5))

    def test_an_application_that_was_left_before_the_picture_was_taken_has_none_of_it(self):
        """Although the picture stands for that time too."""
        self.shown(T0, (0, "one", 9), ended=T0 + 300)
        self.noted((0, SHEET), end=5)
        self.assertEqual(self.found("one", app="calc"), [])

    def test_the_first_picture_of_a_recording_is_of_the_first_window_of_its_log(self):
        for begins, found in ((0.7, [(0.7, 300)]), (1.2, [])):
            self.studio = self.client = self.paired(f"studio {begins}")
            self.shown(T0, (0, "one"), ended=T0 + 300)
            self.take(self.log((begins, SHEET), start=begins, end=300))
            self.assertEqual(self.found("one", app="calc", clients=[self.client.id]), found)

    def test_a_time_without_a_log_has_no_application(self):
        self.shown(T0, (0, "one"), (60, "one"), (120, "one"), ended=T0 + 180)
        self.assertEqual(self.found("one", app="calc"), [])
        self.take(self.log((0, SHEET), end=50), self.log((61, SHEET), start=61, end=180))
        self.assertEqual(self.found("one", app="calc"), [(120, 180), (0, 50)])

    def test_the_moments_between_two_files_of_the_log_are_no_such_time(self):
        """A recording and the log go into a new file at the same time, and the first picture of a
        file is always read."""
        self.shown(T0, (0, "one"), ended=T0 + 300)
        self.shown(T0 + 300, (0, "one", 0.1), (60, "one"), ended=T0 + 600)
        self.take(self.log((0, SHEET), end=299.4), self.log((300.7, SHEET), start=300.7, end=600))
        self.assertEqual(self.found("one", app="calc"), [(0, 600)])
        self.take(self.log((300.7, MAIL), start=300.7, end=600))
        self.assertEqual(self.found("one", app="calc"), [(0, 299.4)])
        self.assertEqual(self.found("one", app="mail"), [(300.7, 600)],
                         "the first picture is of the window with which the log goes on")

    def test_what_was_left_out_is_no_application(self):
        self.shown(T0, (0, "one"), (60, "one"), ended=T0 + 120)
        self.noted((0, OUT), (60, SHEET), end=120)
        self.assertEqual(self.found("one", app="e"), [(60, 120)])

    def test_a_picture_that_waits_ends_nothing(self):
        self.shown(T0, (0, "one"), (60, WAITS), (120, "one"), ended=T0 + 180)
        self.noted((0, SHEET), end=180)
        self.assertEqual(self.found("one", app="calc"), [(0, 180)])
        self.noted((0, SHEET), (50, MAIL), (70, SHEET), end=180)
        self.assertEqual(self.found("one", app="calc"), [(120, 180), (0, 50)],
                         "that the application was left is known without the picture")

    def test_a_place_shows_its_last_picture_with_the_application(self):
        self.shown(T0, (0, "one a"), (60, "one b", 61.5), (120, "one c"), ended=T0 + 180)
        self.noted((0, SHEET), (100, MAIL), end=180)
        [place] = self.places("one", app="calc")
        self.assertEqual((place["at"], place["title"]), (T0 + 61.5, "one b"))

    def test_a_place_has_no_title_of_another_application(self):
        """Two windows that show much the same are one scene in the text of a stretch, and that has
        the title of its first picture."""
        said = "The count of the north shelves began on Monday"
        self.shown(T0, (0, ["Inbox", "", said]), (60, ["north-shelves.ods", "", said]),
                   ended=T0 + 120)
        self.noted((0, MAIL), (60, SHEET), end=120)
        for app, title in (("calc", "north-shelves.ods"), ("mail", "Inbox")):
            self.assertEqual([place["title"] for place in self.places("count", app=app)], [title])

    def test_each_computer_has_a_log_of_its_own(self):
        laptop = self.paired("laptop")
        for client in (self.studio, laptop):
            self.shown(T0, (0, "one"), ended=T0 + 60, client=client)
        self.noted((0, MAIL), end=60)
        self.noted((0, SHEET), end=60, client=laptop)
        for app, client in (("calc", laptop), ("mail", self.studio)):
            self.assertEqual([place["client"] for place in self.places("one", app=app)],
                             [client.id])

    def test_the_older_places_come_with_the_same_application(self):
        self.shown(T0, *((20 * number, "one") for number in range(12)), ended=T0 + 240)
        self.noted(*((20 * number, MAIL if number % 2 else SHEET) for number in range(12)), end=240)
        found, after = [], {}
        while after is not None:
            answer = self.search("one", app="calc", limit=2, **after)
            found += [place["from"] - T0 for place in answer["places"]]
            after = answer["next"] and {"after": answer["next"]}
        self.assertEqual(found, [200, 160, 120, 80, 40, 0])


class WhatIsLeftOfAStretch(unittest.TestCase):
    """What was recorded, without that of which the log has something."""

    def between(self, rng: random.Random, most: int) -> list[list[int]]:
        """Up to so many stretches in the order of time, of which no two overlap."""
        ends = sorted(rng.sample(range(40), 2 * rng.randint(0, most)))
        return [list(one) for one in zip(ends[::2], ends[1::2])]

    def test_it_is_what_counting_each_second_leaves(self):
        rng = random.Random(7)
        for _ in range(2000):
            stretches, others = self.between(rng, 6), self.between(rng, 6)
            left = text_search._without(stretches, others)
            with self.subTest(stretches=stretches, others=others):
                self.assertEqual([second for one in left for second in range(*one)], sorted(
                    {second for one in stretches for second in range(*one)}
                    - {second for one in others for second in range(*one)}))
                self.assertTrue(all(begins < ends for begins, ends in left))

    def test_a_long_list_is_gone_through_once(self):
        looks = []

        class Others(list):
            def __getitem__(self, at):
                looks.append(at)
                return super().__getitem__(at)

            def __iter__(self):
                return (self[at] for at in range(len(self)))

        stretches = [[10 * number, 10 * number + 8] for number in range(500)]
        others = Others([10 * number + 2, 10 * number + 5] for number in range(500))
        self.assertEqual(len(text_search._without(stretches, others)), 1000)
        self.assertLess(len(looks), 6 * 500)


class Requests(Log, test_text_api.Asked):
    began = T0

    def setUp(self):
        super().setUp()
        self.client = self.studio

    def unnoted(self, **query) -> list[list]:
        """What the answer says for each computer of its times without a log, in seconds after
        14:00."""
        return [[[round(begins - T0, 3), round(ends - T0, 3)] for begins, ends in one["unnoted"]]
                for one in self.get("search", words="one", **query)["reading"]["computers"]]

    def test_the_answer_says_which_application_it_is_about(self):
        self.shown(T0, (0, "one"), (60, "one"), ended=T0 + 120)
        self.noted((0, SHEET), (60, MAIL), end=120)
        answer = self.get("search", words="one", app="Calc")
        self.assertEqual([[place["from"], place["to"]] for place in answer["places"]],
                         [[T0, T0 + 60]])
        self.assertEqual(sorted(answer), ["application", "next", "places", "reading"])
        self.assertEqual(answer["application"], "Calc")

    def test_without_an_application_the_answer_is_the_one_from_before(self):
        """Also in what it says of the reading, and whether there is a log or not."""
        self.shown(T0, (0, "one"), ended=T0 + 300)
        before = self.get("search", words="one")
        self.assertEqual(sorted(before), ["next", "places", "reading"])
        self.assertNotIn("unnoted", before["reading"]["computers"][0])
        self.noted((0, SHEET), end=300)
        self.assertEqual(self.get("search", words="one"), before)

    def test_it_says_of_which_recordings_no_window_is_noted(self):
        for start in (0, 300, 600, 1500):
            self.shown(T0 + start, (0, "one"), ended=T0 + start + 300)
        self.assertEqual(self.unnoted(app="calc"), [[[0, 900], [1500, 1800]]])
        self.take(self.log((0.4, SHEET), start=0.4, end=299.1), self.log((301, OUT), start=301,
                                                                         end=500))
        self.assertEqual(self.unnoted(app="calc"), [[[500, 900], [1500, 1800]]],
                         "what was left out is noted, and ten seconds are no time without a log")
        self.assertEqual(self.unnoted(app="calc", start=T0 + 400, end=T0 + 700), [[[500, 700]]])
        self.assertEqual(self.unnoted(app="calc", start=T0 + 1000, end=T0 + 1400), [[]],
                         "nothing was recorded, so nothing lacks a log")
        self.take(self.log((500, MAIL), start=500, end=590), self.log((600, MAIL), start=600,
                                                                      end=889))
        self.assertEqual(self.unnoted(app="calc"), [[[889, 900], [1500, 1800]]])

    def test_a_time_without_a_log_can_be_short(self):
        """Ten seconds without a log are the moments between two files of it, or between it and its
        recording. That is told by the whole recordings, and not by the time that was asked for."""
        self.shown(T0, (0, "one"), ended=T0 + 300)
        self.shown(T0 + 300, (0, "one"), ended=T0 + 600)
        for start, end in ((100, 110), (100, 101), (295, 305)):
            self.assertEqual(self.unnoted(app="calc", start=T0 + start, end=T0 + end),
                             [[[start, end]]])
        self.take(self.log((0, SHEET), end=291), self.log((302, SHEET), start=302, end=600))
        self.assertEqual(self.unnoted(app="calc", start=T0 + 290, end=T0 + 310), [[[291, 302]]])
        self.assertEqual(self.unnoted(app="calc", start=T0 + 293, end=T0 + 299), [[[293, 299]]],
                         "the recording that holds it ends before the log goes on")
        self.take(self.log((0, SHEET), end=292))
        for start, end in ((290, 310), (293, 299), (0, 600)):
            self.assertEqual(self.unnoted(app="calc", start=T0 + start, end=T0 + end), [[]])

    def test_a_short_recording_without_any_log_is_one(self):
        self.shown(T0, (0, "one"), ended=T0 + 300)
        self.shown(T0 + 600, (0, "one"), ended=T0 + 607)
        self.take(self.log((0, SHEET), end=290))
        self.assertEqual(self.unnoted(app="calc"), [[[600, 607]]])
        self.take(self.log((606, SHEET), start=606, end=607))
        self.assertEqual(self.unnoted(app="calc"), [[]])

    def test_it_says_so_of_each_computer_and_not_of_a_time_without_a_recording(self):
        self.shown(T0, (0, "one"), ended=T0 + 300)
        laptop = self.paired("laptop")
        self.shown(T0, (0, "one"), ended=T0 + 300, client=laptop)
        self.take(self.log((0, SHEET)), self.log((600, SHEET), start=600, end=900), client=laptop)
        unnoted = dict(zip((one["client"] for one in self.get("search", words="one", app="a")
                            ["reading"]["computers"]), self.unnoted(app="a")))
        self.assertEqual(unnoted, {self.studio.id: [[0, 300]], laptop.id: []})

    def test_an_application_without_a_name_is_refused(self):
        for app in ("", "%20"):
            status, answer, _ = self.ask(f"{test_text_api.JOB}/search?words=one&app={app}")
            self.assertEqual((status, answer["error"]), (400, "bad_query"))


class Command(Log, test_text_cli.CommandCase):
    began = T0

    def setUp(self):
        super().setUp()
        self.client = self.studio
        self.shown(T0, (0, "north shelves"), (60, "north shelves"), (120, "north shelves"),
                   ended=T0 + P)

    def test_it_says_in_which_application_it_looked_and_prints_nothing_that_was_said(self):
        self.noted((0, SHEET), (60, MAIL), (120, SHEET), end=P)
        self.assertEqual(self.printed("search", "acme", "shelves", "--app", "calc"), [
            '"shelves" stood on the screen 2 times with "calc" in front, the newest first:',
            "",
            f"{span(T0 + 120, T0 + P)}  studio  north shelves",
            f"{span(T0, T0 + 60)}  studio  north shelves",
            "",
            *self.printed("search", "acme", "shelves", "--screens")[4:]])
        self.assertEqual(self.printed("search", "acme", "shelves", "--app", "writer")[0],
                         'No screen of acme showed "shelves" with "writer" in front.')
        self.assertEqual(self.printed("search", "acme", "shelves", "--app", "calc", "--limit", "1")
                         [0], '"shelves" stood on the screen more than once with "calc" in front. '
                              "The newest:")
        begins = test_text_cli.at(T0 + 30)
        self.assertEqual(self.printed("search", "acme", "shelves", "--app", "calc", "--from",
                                      begins, "--to", test_text_cli.at(T0 + 90))[0],
                         '"shelves" stood on the screen once with "calc" in front from '
                         f"{span(T0 + 30, T0 + 90)}:")

    def test_a_name_that_drives_a_terminal_is_written_out(self):
        self.assertEqual(self.printed("search", "acme", "shelves", "--app", "a\x1b[2J")[0],
                         'No screen of acme showed "shelves" with "a\\x1b[2J" in front.')

    def test_one_line_says_where_the_log_does_not_reach(self):
        lines = self.printed("search", "acme", "shelves", "--app", "calc")
        without = "Nothing is noted of the windows of studio from "
        self.assertEqual([line for line in lines if "noted" in line], [
            f"{without}{span(T0, T0 + P)}, so `--app` finds nothing there."])
        self.shown(T0 + 3 * P, (0, "north"), ended=T0 + 4 * P)
        self.noted((0, SHEET), end=100)
        self.assertEqual([line for line in self.printed("search", "acme", "north", "--app", "calc")
                          if "noted" in line], [
            f"{without}{span(T0 + 3 * P, T0 + 4 * P)} and for 1 other time, so `--app` finds "
            "nothing there."])
        self.noted((0, SHEET), end=P)
        self.noted((3 * P, SHEET), end=4 * P)
        self.assertNotIn("noted", "\n".join(self.printed("search", "acme", "north", "--app", "a")))

    def test_without_an_application_nothing_is_said_of_the_log(self):
        for words in ((), ("--screens",)):
            before = self.printed("search", "acme", "shelves", *words)
            self.assertNotIn("noted", "\n".join(before))
            self.noted((0, SHEET), (60, MAIL), end=P)
            self.assertEqual(self.printed("search", "acme", "shelves", *words), before)

    def test_with_json_it_prints_the_answer_of_the_request(self):
        self.noted((0, SHEET), (60, MAIL), end=200)
        status, out, _ = self.command("search", "acme", "shelves", "--app", "calc", "--json")
        self.assertEqual((status, test_text_cli.json.loads(out)),
                         (0, self.answered("search", words="shelves", app="calc")))

    def test_what_was_said_has_no_application(self):
        status, out, err = self.command("search", "acme", "shelves", "--said", "--app", "calc")
        self.assertEqual((status, out), (2, ""))
        self.assertIn("--app is about the screens, and does not go with --said", err)

    def test_an_application_has_to_be_named(self):
        for words in ((), ("--json",)):
            self.assertEqual(self.refused("search", "acme", "shelves", "--app", " ", *words),
                             "an application is asked for by a part of its name")


if __name__ == "__main__":
    unittest.main()
