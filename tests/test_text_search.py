"""When words stood on the recorded screens (`jobos.server.text_search.search`): which words are
found, what one place is and what ends it, and what an answer says of a place."""

import math
import unittest
from unittest import mock

from jobos import ring
from jobos.server import screen_text, text_search
from jobos.server.text_search import TextError
from tests import screen_text_rows
from tests.text_search_case import FAILED, P, T0, WAITS, Case, line


WINDOWS = ("north.md - Notes", "Mail - user@example.com", "intake_ledger_07.csv - Table",
           "Weekly planning - Call")


def desk(window: int) -> list[dict]:
    """The screen with one of the windows under a panel."""
    return [line("Files", 4, 0), line(WINDOWS[window], 34, 700)]


class TheWords(Case):
    def test_every_word_has_to_stand_on_one_picture(self):
        self.shown(T0, (0, "The north shelves"), (60, ["The north", "shelves"]),
                   (120, "The north"), (180, "The shelves"), ended=T0 + 240)
        self.assertEqual(self.found("north shelves"), [(0, 120)])
        self.assertEqual(self.found("shelves north"), [(0, 120)], "in any order")
        self.assertEqual(self.found("north"), [(0, 180)])
        self.assertEqual(self.found("shelves"), [(180, 240), (0, 120)])
        self.assertEqual(self.found("north shelves south"), [])

    def test_a_word_is_found_inside_of_a_longer_one(self):
        self.shown(T0, (0, "intake_ledger_07.csv"), ended=T0 + 60)
        for part in ("ledger_07", "intake", "07.csv", "r_0"):
            self.assertEqual(self.found(part), [(0, 60)], part)
        self.assertEqual(self.found("ledger 07"), [(0, 60)])
        self.assertEqual(self.found("ledger07"), [])

    def test_case_and_the_form_of_a_letter_do_not_count_and_an_accent_does(self):
        self.shown(T0, (0, "Caf\u00e9 menu"), (60, "nothing"), (120, "CAFE\u0301"), ended=T0 + 180)
        for asked in ("caf\u00e9", "CAF\u00c9", "cafe\u0301", "Cafe\u0301"):
            self.assertEqual(self.found(asked), [(120, 180), (0, 60)], ascii(asked))
        self.assertEqual(self.found("cafe"), [])

    def test_what_a_pattern_or_a_statement_is_made_of_is_looked_for_as_it_is(self):
        self.shown(T0, (0, "100% of_it's \"done\""), (60, "1000 often its done"), ended=T0 + 120)
        for asked in ("100%", "%", "of_it", "it's", "\"done\"", "' OR 1=1 --"):
            self.assertEqual(self.found(asked), [(0, 60)] if asked[0] != "'" else [], asked)
        self.assertEqual(self.found("done"), [(0, 120)])

    def test_the_question_is_cut_at_its_blanks(self):
        self.shown(T0, (0, "one two"), ended=T0 + 60)
        self.assertEqual(self.found("  two\t\n\u00a0 one "), [(0, 60)])

    def test_a_search_without_a_word_is_refused(self):
        for asked in ("", " ", " \t\n\u00a0\u2003"):
            with self.subTest(asked=ascii(asked)), self.assertRaises(TextError) as refused:
                self.search(asked)
            self.assertEqual(refused.exception.code, "bad_query")

    def test_a_search_has_997_words_at_the_most(self):
        """`Texts.window` asks for each word in one expression, whose depth SQLite bounds."""
        words = [f"w{number}" for number in range(998)]
        self.shown(T0, (0, " ".join(words)), ended=T0 + 60)
        self.assertEqual(self.found(" ".join(words[:997])), [(0, 60)])
        with self.assertRaises(TextError) as refused:
            self.search(" ".join(words))
        self.assertEqual(refused.exception.code, "bad_query")
        self.assertIn("997", str(refused.exception))

    def test_a_word_that_is_no_text_is_found_as_the_records_keep_it(self):
        """A command line that is no UTF-8 reaches a program with halves of characters in it, and
        SQLite takes no text that holds one."""
        self.shown(T0, (0, "caf\udce9"), (60, "cafe"), ended=T0 + 120)
        self.assertEqual(self.found("caf\udce9"), [(0, 60)])

    def test_another_jobs_words_are_never_found(self):
        self.store.add_job("globex")
        self.shown(T0, (0, "secret"), ended=T0 + 60, client=self.paired("studio", "globex"))
        self.assertEqual(self.search("secret"), {"places": [], "next": None})

    def test_the_computers_that_are_asked_for_are_searched_and_no_other(self):
        laptop = self.paired("laptop")
        self.shown(T0, (0, "north"), ended=T0 + 60)
        self.shown(T0, (0, "north"), ended=T0 + 90, client=laptop)
        for clients, there in ((None, {laptop.id, self.studio.id}), ([laptop.id], {laptop.id}),
                               ({self.studio.id, "c_000000000000"}, {self.studio.id}), ([], set())):
            self.assertEqual({place["client"] for place in self.places("north", clients=clients)},
                             there, clients)


class APlace(Case):
    def test_a_line_that_grows_while_it_is_typed_is_one(self):
        said = "The count of the north shelves began on Monday".split()
        self.shown(T0, *((10 * number, " ".join(said[:number + 1])) for number in range(9)),
                   ended=T0 + 100)
        self.assertEqual(self.found("the"), [(0, 100)])
        self.assertEqual(self.found("count"), [(10, 100)])

    def test_it_ends_at_a_picture_that_lacks_a_word(self):
        self.shown(T0, (0, "one two"), (60, "one"), (120, "one two"), ended=T0 + 180)
        self.assertEqual(self.found("one two"), [(120, 180), (0, 60)])

    def test_it_ends_at_a_screen_without_words(self):
        self.shown(T0, (0, "one"), (60, []), (120, "one"), ended=T0 + 180)
        self.assertEqual(self.found("one"), [(120, 180), (0, 60)])

    def test_it_ends_at_a_picture_whose_reading_failed(self):
        self.shown(T0, (0, "one"), (60, FAILED), (120, "one"), ended=T0 + 180)
        self.assertEqual(self.found("one"), [(120, 180), (0, 60)])

    def test_a_picture_that_waits_ends_nothing(self):
        self.shown(T0, (0, "one"), (60, WAITS), (120, "one"), (180, WAITS), ended=T0 + 240)
        self.assertEqual(self.found("one"), [(0, 180)],
                         "and one after the last picture with the word adds nothing")

    def test_it_goes_on_over_the_seam_of_two_recordings(self):
        self.shown(T0, (0, "one"), ended=T0 + 300)
        self.shown(T0 + 300, (0, "one"), ended=T0 + 600)
        self.assertEqual(self.found("one"), [(0, 600)])

    def test_it_goes_on_over_two_recordings_that_overlap(self):
        """The file of a period goes on for some seconds after that of the next one was begun. A
        stretch ends where the next one begins."""
        self.shown(T0 + 2, (0, "one"), (280, "one"), ended=T0 + 306)
        self.shown(T0 + 302, (0, "one"), (60, "two"), ended=T0 + 606)
        self.assertEqual(self.found("one"), [(2, 362)])
        self.assertEqual(self.found("two"), [(362, 606)])

    def test_of_the_seconds_that_two_recordings_hold_the_later_one_counts_alone(self):
        """The screen changed while both files were written, and the earlier one has a picture of
        it. That picture has no place, and it takes nothing of the later file's first one."""
        self.shown(T0, (0, "one"), (304, "two"), ended=T0 + 306)
        self.shown(T0 + 302, (0, "one"), (60, "three"), ended=T0 + 600)
        self.assertEqual(self.found("one"), [(0, 362)])
        self.assertEqual(self.found("two"), [])

    def test_it_ends_where_the_next_recording_begins_whatever_became_of_that_one(self):
        """The next one lacks the word, was not read or was given up. The one before, which lacks
        the word as well, takes nothing of the place."""
        for number, follow in enumerate((
                lambda: self.shown(T0 + 602, (0, "two"), ended=T0 + 900),
                lambda: self.recorded(T0 + 602, T0 + 900),
                lambda: self.give_up(self.recorded(T0 + 602, T0 + 900)))):
            with self.subTest(number=number):
                self.studio = self.paired(f"studio {number}")
                self.shown(T0, (0, "two"), (304, "two"), ended=T0 + 306)
                self.shown(T0 + 302, (0, "one"), (6, "one"), ended=T0 + 606)
                follow()
                self.assertEqual(self.found("one", clients=[self.studio.id]), [(302, 602)])

    def test_a_picture_that_is_left_without_a_stretch_is_passed_over(self):
        """The next recording begins where its stretch does, and keeps its own first picture. One
        whose stretch begins a thousandth of a second before that keeps the thousandth. When it was
        taken is no matter here."""
        for begins, one, two, three in (
                (302, [(0, 600)], [], [(0, 306)]),
                (301.999, [(302, 600), (0, 301.999)], [(301.999, 302)],
                 [(302, 306), (0, 301.999)])):
            for taken in (302, 304):
                with self.subTest(begins=begins, taken=taken):
                    self.studio = self.paired(f"studio {begins} {taken}")
                    self.shown(T0, (0, "one three"), (begins, "two", taken), ended=T0 + 306)
                    self.shown(T0 + 302, (0, "one three"), (4, "one"), ended=T0 + 600)
                    asked = {"clients": [self.studio.id]}
                    self.assertEqual(self.found("one", **asked), one)
                    self.assertEqual(self.found("two", **asked), two)
                    self.assertEqual(self.found("three", **asked), three)

    def test_it_goes_on_over_ten_seconds_without_a_recording_and_not_over_eleven(self):
        for seconds, places in ((10, [(0, 400)]), (11, [(311, 400), (0, 300)])):
            with self.subTest(seconds=seconds):
                studio = self.studio = self.paired(f"studio {seconds}")
                self.shown(T0, (0, "one"), ended=T0 + 300)
                self.shown(T0 + 300 + seconds, (0, "one"), ended=T0 + 400)
                self.assertEqual(self.found("one", clients=[studio.id]), places)

    def test_a_recording_whose_end_is_not_known_ends_with_its_period(self):
        """And not with its last picture, after which the file can have gone on."""
        for begins, places in ((310, [(0, 315)]), (311, [(311, 316), (0, 5)])):
            with self.subTest(begins=begins):
                studio = self.studio = self.paired(f"studio {begins}")
                self.shown(T0, (0, "one"))
                self.shown(T0 + begins, (0, "one"))
                self.assertEqual(self.found("one", clients=[studio.id]), places)

    def test_it_ends_at_a_recording_that_is_not_read(self):
        self.shown(T0, (0, "one"), ended=T0 + 300)
        self.recorded(T0 + 300, T0 + 305)
        self.shown(T0 + 305, (0, "one"), ended=T0 + 600)
        self.assertEqual(self.found("one"), [(305, 600), (0, 300)])

    def test_it_ends_at_a_recording_of_which_no_picture_was_read_yet(self):
        """Its pictures are chosen, and all of them wait."""
        self.shown(T0, (0, "one"), ended=T0 + 300)
        self.shown(T0 + 300, (0, WAITS), ended=T0 + 305)
        self.shown(T0 + 305, (0, "one"), ended=T0 + 600)
        self.assertEqual(self.found("one"), [(305, 600), (0, 300)])

    def test_it_ends_at_a_recording_that_was_given_up(self):
        self.shown(T0, (0, "one"), ended=T0 + 300)
        self.give_up(self.recorded(T0 + 300, T0 + 305))
        self.shown(T0 + 305, (0, "one"), ended=T0 + 600)
        self.assertEqual(self.found("one"), [(305, 600), (0, 300)])

    def test_what_was_read_of_a_recording_that_was_given_up_later_is_a_place_of_its_own(self):
        self.shown(T0, (0, "one"), ended=T0 + 300)
        self.give_up(self.shown(T0 + 300, (0, "one"), (60, "one"), (120, WAITS), (180, "one"),
                                ended=T0 + 600))
        self.shown(T0 + 600, (0, "one"), ended=T0 + 900)
        self.assertEqual(self.found("one"), [(600, 900), (480, 600), (300, 420), (0, 300)])

    def test_it_ends_at_a_recording_that_lacks_a_word_however_many_there_are(self):
        self.shown(T0, (0, "one"), ended=T0 + 300)
        for number in range(1, 5):
            self.shown(T0 + P * number, (0, "two"), ended=T0 + P * (number + 1))
        self.shown(T0 + 5 * P, (0, "one"), ended=T0 + 6 * P)
        self.assertEqual(self.found("one"), [(5 * P, 6 * P), (0, 300)])
        self.assertEqual(self.found("two"), [(300, 5 * P)])

    def test_it_ends_at_a_stretch_that_was_deleted(self):
        for number in range(4):
            self.shown(T0 + P * number + 2, (0, "one"), ended=T0 + P * (number + 1) + 4)
        self.assertEqual(self.found("one"), [(2, 1204)])
        self.delete(T0 + 400, T0 + 500)
        self.assertEqual(self.found("one"), [(602, 1204), (2, 304)])

    def test_it_ends_at_a_deleted_stretch_that_is_shorter_than_ten_seconds(self):
        self.shown(T0, (0, "one"), ended=T0 + 300)
        self.shown(T0 + 302, (0, "one"), ended=T0 + 305)
        self.shown(T0 + 309, (0, "one"), ended=T0 + 600)
        self.assertEqual(self.found("one"), [(0, 600)])
        self.delete(T0 + 303, T0 + 304)
        self.assertEqual(self.found("one"), [(309, 600), (0, 300)])

    def test_it_ends_at_each_of_several_deleted_stretches(self):
        for number in range(3):
            self.shown(T0 + 300 * number, (0, "one"), ended=T0 + 300 * number + 291)
            self.shown(T0 + 300 * number + 293, (0, "one"), ended=T0 + 300 * number + 296)
        self.assertEqual(self.found("one"), [(0, 896)])
        for first in (T0 + 294, T0 + 594):
            self.delete(first, first + 1)
        self.assertEqual(self.found("one"), [(600, 896), (300, 591), (0, 291)])

    def test_what_was_recorded_since_in_a_deleted_stretch_is_no_deleted_time(self):
        """A deletion takes whole recordings, so what went reaches beyond what was asked for, and
        what arrives later beside the stretch that was asked for is taken."""
        for ended in (301, 302):
            with self.subTest(ended=ended):
                self.studio = self.paired(f"studio {ended}")
                self.shown(T0 + 200, (0, "one"), ended=T0 + 400)
                self.delete(T0 + 390, T0 + 395)
                asked = {"clients": [self.studio.id]}
                self.assertEqual(self.found("one", **asked), [])
                self.shown(T0, (0, "one"), ended=T0 + ended)
                self.shown(T0 + 301, (0, "one"), ended=T0 + 389)
                self.assertEqual(self.found("one", **asked), [(0, 389)])

    def test_the_deletion_of_one_computer_ends_no_place_of_another(self):
        laptop = self.paired("laptop")
        for client in (laptop, self.studio):
            self.shown(T0, (0, "one"), ended=T0 + 300, client=client)
            self.shown(T0 + 302, (0, "one"), ended=T0 + 305, client=client)
            self.shown(T0 + 309, (0, "one"), ended=T0 + 600, client=client)
        self.delete(T0 + 303, T0 + 304)
        self.assertEqual(self.found("one", clients=[laptop.id]), [(0, 600)])
        self.assertEqual(self.found("one", clients=[self.studio.id]), [(309, 600), (0, 300)])

    def test_a_computer_that_was_paired_anew_begins_a_new_one(self):
        self.shown(T0, (0, "one"), ended=T0 + 300)
        self.store.leave(self.studio.id)
        anew = self.paired("studio")
        self.shown(T0 + 300, (0, "one"), ended=T0 + 600, client=anew)
        self.assertEqual([(place["client"], place["from"] - T0) for place in self.places("one")],
                         [(anew.id, 300), (self.studio.id, 0)])

    def test_old_video_that_was_deleted_leaves_its_places(self):
        begun = self.shown(T0, (0, "one"), ended=T0 + 300)
        self.store.mark_pruned(self.store.segment(begun["client"], begun["name"]))
        self.assertEqual(self.found("one"), [(0, 300)])

    def test_the_sound_is_no_recording_of_the_screen(self):
        self.shown(T0, (0, "one"), ended=T0 + 300)
        self.recorded(T0 + 300, T0 + 305, track=ring.AUDIO)
        self.shown(T0 + 305, (0, "one"), ended=T0 + 600)
        self.assertEqual(self.found("one"), [(0, 600)])


class TheStretch(Case):
    def setUp(self):
        super().setUp()
        self.shown(T0, (0, "one"), (60, "one two"), (120, "two"), (180, "one"), ended=T0 + 240)

    def test_a_picture_belongs_to_it_where_its_own_stretch_holds_a_moment_of_it(self):
        for start, end, there in ((0, 240, [(180, 240), (0, 120)]), (119, 181, [(180, 181),
                                                                                (119, 120)]),
                                  (120, 180, []), (30, 90, [(30, 90)]), (70, 80, [(70, 80)]),
                                  (240, 300, []), (-60, 0, [])):
            with self.subTest(start=start, end=end):
                self.assertEqual(self.found("one", start=T0 + start, end=T0 + end), there)

    def test_a_part_of_the_time_has_what_the_whole_has_of_it(self):
        """Also at the seam of two recordings, whose earlier one has another picture for seconds
        that are the later one's."""
        studio = self.paired("another")
        self.shown(T0, (0, "other"), (304, "other", 304.5), ended=T0 + 306, client=studio)
        self.shown(T0 + 302, (0, "one"), (60, "other"), ended=T0 + 606, client=studio)
        asked = {"clients": [studio.id]}
        self.assertEqual(self.found("one", **asked), [(302, 362)])
        for start, end, there in ((300, 303, [(302, 303)]), (303, 305, [(303, 305)]),
                                  (305, 340, [(305, 340)]), (311, 312, [(311, 312)]),
                                  (300, 302, []), (362, 400, [])):
            with self.subTest(start=start, end=end):
                self.assertEqual(self.found("one", start=T0 + start, end=T0 + end, **asked), there)

    def test_it_can_have_one_end_alone(self):
        self.assertEqual(self.found("one", start=T0 + 100), [(180, 240), (100, 120)])
        self.assertEqual(self.found("one", end=T0 + 190), [(180, 190), (0, 120)])

    def test_the_moment_of_a_place_is_that_of_its_last_picture_in_it(self):
        [last, first] = self.places("one", end=T0 + 200)
        self.assertEqual((first["at"], last["at"]), (T0 + 60, T0 + 180))
        [place] = self.places("one", end=T0 + 60)
        self.assertEqual(place["at"], T0)

    def test_a_stretch_that_no_calendar_has_is_no_error(self):
        for start, end, there in ((None, 10 ** 15, 2), (-10 ** 15, None, 2), (None, -5, 0),
                                  (10 ** 15, None, 0), (None, 0, 0), (None, -10 ** 15, 0)):
            with self.subTest(start=start, end=end):
                self.assertEqual(len(self.places("one", start=start, end=end)), there)

    def test_what_a_recording_has_after_its_reported_end_counts(self):
        """The end that a computer reports is a whole second, and the last picture stands for a
        second at the least."""
        begun = self.recorded(T0 + 300, T0 + 400)
        self.texts.write(begun, "example 1.0", size=[1920, 1080], chosen=[[0, 0, 100900, 1]],
                         read=[[0, [line("three")]]])
        self.assertEqual(self.found("three", start=T0 + 400.5), [(400.5, 400.9)])
        self.assertEqual(self.found("three", start=T0 + 401), [])

    def test_it_can_begin_and_end_within_a_second(self):
        self.shown(T0 + 2100, (0, "late"), (304, "last"), ended=T0 + 2406)
        self.assertEqual(self.found("late", end=T0 + 2100.25), [(2100, 2100.25)])
        self.assertEqual(self.found("last", start=T0 + 2405.75), [(2405.75, 2406)],
                         "some seconds after the period of its recording ended")


class WhatIsSaidOfAPlace(Case):
    def test_it_has_its_computer_its_moments_its_title_and_the_lines_with_a_word(self):
        notes = [line("north.md - Notes", 34, 700, 18, 144), line("Suppliers", 90, 20),
                 line("The count of the north shelves", 120, 320, 20, 270)]
        self.shown(T0, (0, notes), (5.2, notes, 9.204), (60, "nothing"), ended=T0 + 120)
        self.assertEqual(self.search("north"), {"next": None, "places": [
            {"client": self.studio.id, "at": T0 + 9.204, "moment": "1773496809.204",
             "size": [1920, 1080],
             "from": float(T0), "to": T0 + 60.0, "title": "north.md - Notes", "more_lines": 0,
             "own": False, "around": ["Suppliers"],
             "lines": [{"text": "The count of the north shelves", "box": [320, 120, 270, 20]}]}]})

    def test_it_has_the_size_of_the_picture_in_which_its_lines_stand(self):
        """A box says where a line stands only together with it. A computer whose screen was
        changed records in another size from then on, and a place that goes over both recordings
        has the size of its last picture, whose lines it has."""
        for start, size, left in ((T0, [1280, 720], 200), (T0 + 60, [2560, 1440], 400)):
            begun = self.recorded(start, start + 60)
            self.texts.write(begun, "example 1.0", size=size, chosen=[[0, 0, 60_000, 1]],
                             read=[[0, [line("Notes"), line("one", 300, left)]]])
        [place] = self.places("one")
        self.assertEqual((place["from"], place["to"], place["size"]), (T0, T0 + 120, [2560, 1440]))
        self.assertEqual([one["box"][0] for one in place["lines"]], [400])
        [place] = self.places("one", end=T0 + 60)
        self.assertEqual((place["size"], place["lines"][0]["box"][0]), ([1280, 720], 200))

    def test_its_moment_is_also_a_text_that_has_three_decimals(self):
        """`frame` takes a moment without a fraction for a whole second, which another file can hold
        as well, and most programs drop a fraction of nothing when they write a number."""
        for number, (taken, moment) in enumerate(((0, "1773496800.000"), (7, "1773496807.000"),
                                                  (7.5, "1773496807.500"),
                                                  (59.999, "1773496859.999"))):
            with self.subTest(taken=taken):
                self.studio = self.paired(f"studio {number}")
                self.shown(T0, (0, "one", taken), ended=T0 + 60)
                [place] = self.places("one", clients=[self.studio.id])
                self.assertEqual((place["at"], place["moment"]), (T0 + taken, moment))

    def test_the_lines_are_those_of_its_last_picture(self):
        self.shown(T0, (0, ["Notes", "one here"]), (60, ["Notes", "one there"]), ended=T0 + 120)
        [place] = self.places("one")
        self.assertEqual([one["text"] for one in place["lines"]], ["one there"])

    def test_three_lines_are_given_from_the_top_and_the_others_are_counted(self):
        shown = [line("fourth one", 400), line("Notes", 10), line("one, the second", 200, 300),
                 line("no word of it", 250), line("third one", 300), line("ONE", 200, 100)]
        for number, more in ((6, 1), (5, 0)):
            with self.subTest(lines=number):
                self.studio = self.paired(f"studio {number}")
                self.shown(T0, (0, shown[-number:]), ended=T0 + 60)
                [place] = self.places("one", clients=[self.studio.id])
                self.assertEqual([one["text"] for one in place["lines"]],
                                 ["ONE", "one, the second", "third one"])
                self.assertEqual(place["more_lines"], more)

    def test_a_line_is_given_that_holds_one_of_the_words(self):
        self.shown(T0, (0, ["Notes", "north", "south", "north and south", "west"]), ended=T0 + 60)
        [place] = self.places("south north")
        self.assertEqual([one["text"] for one in place["lines"]],
                         ["north and south", "north", "south"])

    def test_the_lines_with_the_most_of_the_words_come_first(self):
        """A letter that is looked for stands in most lines of a screen, and the menu of the panel
        is the topmost of them. Lines with as many words come from the top."""
        said = [line("Notes", 4), line("the count of row C", 300), line("Applications", 20),
                line("row C: 305 boxes", 200), line("row A: 312 boxes", 160), line("Search", 60)]
        self.shown(T0, (0, said), ended=T0 + 60)
        for question, lines in (
                ("row c", ["row C: 305 boxes", "the count of row C", "Applications"]),
                ("boxes row c", ["row C: 305 boxes", "row A: 312 boxes", "the count of row C"]),
                ("row", ["row A: 312 boxes", "row C: 305 boxes", "the count of row C"])):
            with self.subTest(question=question):
                [place] = self.places(question)
                self.assertEqual([one["text"] for one in place["lines"]], lines)
        self.assertEqual([self.places(question)[0]["more_lines"] for question in ("row c", "row")],
                         [2, 0])

    def test_a_word_counts_once_however_often_it_stands_in_a_line_or_in_the_question(self):
        self.shown(T0, (0, ["Notes", "c", "row, row and row", "row c"]), ended=T0 + 60)
        for question in ("row c", "row row c", "Row c ROW"):
            with self.subTest(question=question):
                [place] = self.places(question)
                self.assertEqual([one["text"] for one in place["lines"]],
                                 ["row c", "c", "row, row and row"])

    def test_the_lines_of_the_titles_row_are_not_given_again(self):
        self.shown(T0, (0, [line("north.md", 34, 700), line("Notes north", 36, 900),
                            line("north", 200)]), ended=T0 + 60)
        [place] = self.places("north")
        self.assertEqual(place["title"], "north.md | Notes north")
        self.assertEqual([one["text"] for one in place["lines"]], ["north"])
        self.shown(T0 + 100, (0, "south.md"), ended=T0 + 160)
        self.assertEqual([(place["title"], place["lines"], place["more_lines"])
                          for place in self.places("south")], [("south.md", [], 0)])

    def test_its_title_is_that_of_its_last_picture(self):
        """And not of one that shows much the same, which can be of another application."""
        said = "The count of the north shelves began on Monday"
        self.shown(T0, (0, ["Inbox", said]), (60, ["north.md - Notes", "", said]), ended=T0 + 120)
        [place] = self.places("monday")
        self.assertEqual((place["from"], place["to"]), (T0, T0 + 120))
        self.assertEqual(place["title"], "north.md - Notes")
        self.assertEqual([one["text"] for one in place["lines"]], [said])

    def test_the_title_is_learned_from_an_hour_before_the_moment_to_an_hour_after_it(self):
        """Four scenes tell a panel from the title of a window. Two of them lie an hour away."""
        at = T0 + 3000
        for before, after, title in ((3604, 3599, WINDOWS[0]), (3605, 3599, "Files"),
                                     (3604, 3600, "Files")):
            with self.subTest(before=before, after=after):
                self.studio = self.paired(f"studio {before} {after}")
                self.shown(at - before, (0, desk(1)), ended=at - before + 5)
                self.shown(at, (0, desk(0)), (5, desk(2)), ended=at + 9)
                self.shown(at + after, (0, desk(3)), ended=at + after + 5)
                [place] = self.places("north", clients=[self.studio.id])
                self.assertEqual(place["title"], title)

    def test_the_title_is_learned_from_every_pairing_of_the_computer(self):
        self.shown(T0, (0, desk(1)), (60, desk(2)), ended=T0 + 120)
        self.store.leave(self.studio.id)
        anew, other = self.paired("studio"), self.paired("laptop")
        for client in (anew, other):
            self.shown(T0 + 200, (0, desk(0)), (60, desk(3)), ended=T0 + 320, client=client)
        self.assertEqual({place["client"]: place["title"] for place in self.places("north")},
                         {anew.id: WINDOWS[0], other.id: "Files"})

    def test_a_place_whose_words_went_while_it_was_looked_for_has_the_title_of_its_picture(self):
        """The records can change between two statements: a stretch is deleted, or the recording is
        delivered again."""
        self.shown(T0, (0, ["north.md", "north and south"]), ended=T0 + 60)
        other = self.shown(T0 + 100, (0, "Mail"), ended=T0 + 160)
        left = self.texts.recording(other["client"], other["name"])
        for read in ([], [left]):
            with self.subTest(read=len(read)), \
                    mock.patch.object(self.texts, "read", return_value=iter(read)):
                [place] = self.places("south")
                self.assertEqual((place["title"], place["lines"][0]["text"]),
                                 ("north.md", "north and south"))

    def test_a_recording_that_goes_while_it_is_looked_for_is_passed_over(self):
        self.shown(T0, (0, "one"), ended=T0 + 300)
        gone = self.shown(T0 + 300, (0, "one"), ended=T0 + 600)
        self.shown(T0 + 600, (0, "one"), ended=T0 + 900)
        kept = self.texts.recording
        with mock.patch.object(self.texts, "recording", side_effect=lambda client, name:
                               None if name == gone["name"] else kept(client, name)):
            self.assertEqual(self.found("one"), [(600, 900), (0, 300)])


class AWorkingDay(Case):
    """The made day of `tests/screen_text_rows.py`, in which every state of a recording is."""

    def setUp(self):
        super().setUp()
        self.store.close()
        self.made = screen_text_rows.make(self.root / "day.db")
        self.store = text_search.Store(self.root / "day.db", clock=lambda: self.made.now)
        self.addCleanup(self.store.close)
        self.texts = self.store.screen_text

    def test_the_places_of_a_word_that_stands_on_every_screen_are_the_stretches_that_are_read(self):
        """The panel of the studio. What parts them is said in the module that makes the day."""
        def at(*moment):
            return screen_text_rows.at(*moment)

        places = [(place["from"], place["to"]) for place in
                  self.places("browser", clients=[self.made.studio], limit=100)][::-1]
        self.assertEqual([place[0] for place in places],
                         [at(8) + 2, at(9, 35) + 2, at(11, 40) + 2, at(13) + 2, places[4][0],
                          at(15, 35) + 2])
        # The picture of 14:05 that failed is its second one. Where a recording follows, given up,
        # without words or not read yet, the place ends as that one begins, and after what was
        # deleted none follows.
        self.assertEqual(places[0][1], at(9, 30) + 2)
        self.assertEqual(places[1][1], at(11, 20) + 4)
        self.assertEqual(places[3][1], self.made.put[
            self.made.studio, ring.segment_name(ring.VIDEO, at(14, 5) + 2)]["pictures"][1]["from"])
        self.assertEqual(places[4][1], at(15, 30) + 2)
        self.assertEqual(places[5][1], at(16, 45) + 2)

    def test_what_is_found_in_the_day_stood_there(self):
        for asked in ("QF-20817", "planning", "found stock", "not checked", "14:2"):
            with self.subTest(asked=asked):
                places = self.places(asked, limit=100)
                self.assertTrue(places)
                for place in places:
                    [picture] = [picture for (client, _), one in self.made.put.items()
                                 for picture in one["pictures"]
                                 if client == place["client"] and picture["at"] == place["at"]]
                    said = " ".join(one["text"] for one in picture["lines"]).casefold()
                    for word in asked.casefold().split():
                        self.assertIn(word, said)
                    self.assertNotIn("Browser", place["title"], "the panel is no title")
        self.assertEqual({place["title"] for place in self.places("found stock")},
                         {"Weekly planning - Call"})


class Lock:
    """Stands in for the lock of the records. `ran` has how many statements were run each time that
    it was held, and a delivery is taken each time that it is given back."""

    def __init__(self, lock, deliver):
        self.lock, self.deliver = lock, deliver
        self.depth, self.delivering, self.ran = 0, False, []

    def __enter__(self):
        self.lock.acquire()
        self.depth += 1
        if self.depth == 1 and not self.delivering:
            self.ran.append(0)

    def __exit__(self, *_):
        self.depth -= 1
        self.lock.release()
        if not self.depth and not self.delivering:
            self.delivering = True
            self.deliver(len(self.ran))
            self.delivering = False

    def statement(self, _):
        if not self.delivering:
            self.ran[-1] += 1


class WhatItCosts(Case):
    """Counted in statements and in recordings that are opened. None of it is a matter of time."""

    def setUp(self):
        super().setUp()
        self.windows = 0
        window = self.texts.window

        def counted(*asked):
            self.windows += 1
            return window(*asked)

        patch = mock.patch.object(self.texts, "window", counted)
        patch.start()
        self.addCleanup(patch.stop)

    def day(self, number: int, word: str = "one") -> None:
        """So many recordings, whose words are `word` in every one and its number."""
        with self.store._lock:
            self.store._connection.execute("PRAGMA synchronous = OFF")
        for place in range(number):
            self.shown(T0 + P * place, (0, f"{word} n{place:04}"), ended=T0 + P * place + 280)

    def test_a_delivery_waits_for_one_statement_at_the_most(self):
        """Also in a search that goes through all recordings. One that is opened is opened after the
        lock is given back, and what is delivered in between changes no answer."""
        self.day(401)
        expected, late = self.search("one", limit=3), self.paired("laptop")
        # Each of them is newer than what is searched by then, so the search comes to its end.
        lock = Lock(self.store._lock,
                    lambda number: self.recorded(T0 + P * (500 + number), client=late))
        opened = screen_text._opened

        def outside(blob):
            self.assertEqual(lock.depth, 0)
            return opened(blob)

        self.store._connection.set_trace_callback(lock.statement)
        self.addCleanup(self.store._connection.set_trace_callback, None)
        with mock.patch.object(self.store, "_lock", lock), \
                mock.patch.object(self.texts, "_lock", lock), \
                mock.patch.object(screen_text, "_opened", outside):
            self.assertEqual(self.found("n0000"), [(0, 280)])
            self.assertEqual(self.search("one", limit=3), expected)
        self.assertEqual(set(lock.ran), {1})
        self.assertEqual(len(self.store.segments("acme", start=T0 + P * 500)), len(lock.ran))

    def test_it_ends_with_the_last_place_that_it_gives_and_the_one_after_it(self):
        self.day(401)
        opened = []
        kept = self.texts.recording
        with mock.patch.object(self.texts, "recording", side_effect=lambda client, name:
                               opened.append(name) or kept(client, name)), \
                mock.patch.object(text_search, "AROUND", 0):
            self.windows = 0
            self.assertEqual(len(self.places("one", limit=2)), 2)
            self.assertEqual(self.windows, 1)
            self.assertLessEqual(len(set(opened)), 6, "three places and what is near to the last")
            opened.clear()
            self.assertEqual(len(self.places("n0100", limit=2)), 1)
            self.assertEqual(self.windows, 1 + 3, "whether there is another one, the rest tells")
            self.assertEqual(len(set(opened)), 1, "the one that has the word")

    def test_a_stretch_is_looked_for_where_it_lies(self):
        """Neither from the newest recording on nor on to the oldest one."""
        self.day(401)
        for number in (150, 300):
            for word, places in (("one", [(P * number, P * number + 280)]), ("n0000", [])):
                with self.subTest(number=number, word=word):
                    self.windows = 0
                    self.assertEqual(self.found(word, start=T0 + P * number,
                                                end=T0 + P * (number + 1)), places)
                    self.assertEqual(self.windows, 1)

    def test_the_last_window_can_be_a_full_one(self):
        self.day(screen_text.WINDOW)
        self.windows = 0
        self.assertEqual(self.found("n0000"), [(0, 280)])
        self.assertEqual(self.windows, 2)


class Bounds(unittest.TestCase):
    def test_what_is_searched_backward_is_the_same_moment_in_seconds_and_in_thousandths(self):
        """`next` has a moment in thousandths, and the records give it as a sum. Both are the same
        number."""
        for thousandths in range(0, 400000, 7):
            self.assertEqual((1000 * T0 + thousandths) / 1000, T0 + thousandths / 1000)
        self.assertTrue(math.isfinite(text_search.LATEST))


if __name__ == "__main__":
    unittest.main()
