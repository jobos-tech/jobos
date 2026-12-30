"""What the text of a stretch says by the log of the windows (`jobos.server.digest`): which
applications were in front and for how long, the application and the title over an entry, and a time
that was left out. Where there is no log, it is the text from before."""

import copy
import json
import random
import unittest
from unittest import mock

from jobos.server import digest, text_search
from tests import test_text_api, test_text_cli, test_text_digest_room
from tests import text_digest_hour as hour
from tests.front_case import MAIL, NOTES, OUT, SHEET, Log
from tests.test_text_digest import T0, Case, asked, computer, line, shot
from tests.text_search_case import P

WEB = ("firefox", "Firefox", "Mail - user@example.com")
PAGE = ("firefox", "Firefox", "Another page")
LEFT_OUT = "14:10:00 to 14:10:21  (left out)"


def windows(*rows, end: float = 3600) -> list[dict]:
    """The windows of a log as `Front.between` gives them: each row is the second after 14:00 at
    which one came, and the window. One that is None ends the one before it, and no other begins."""
    found = []
    for (at, window), (until, _) in zip(rows, [*rows[1:], (end, None)]):
        if window is not None:
            app, name, title = window
            found.append({"client": "c_1", "start": T0 + at, "until": T0 + until, "app": app,
                          "name": name, "title": title, "left_out": app is None})
    return found


def logged(*pictures, log: list[dict], **more) -> dict:
    """What `tell` is asked of one computer with these pictures and this log."""
    return asked(computers=[computer(*pictures, windows=log, **more)])


class WhatWasInFront(Case):
    """The first row of a computer."""

    def row(self, *rows, end: float = 3600) -> str:
        return digest.tell(logged(log=windows(*rows, end=end))).split("\n")[0]

    def test_it_names_the_applications_the_longest_first_and_what_was_left_out_last(self):
        self.assertEqual(self.row((0, SHEET), (600, OUT), (780, WEB), (2000, OUT), (2100, SHEET),
                                  (2700, PAGE)),
                         "In front: Firefox 35 min, LibreOffice Calc 20 min, left out 5 min")
        self.assertEqual(self.row((0, OUT)), "In front: left out 1 h 0 min")
        self.assertEqual(self.row((0, SHEET), (3590.2, WEB)),
                         "In front: LibreOffice Calc 1 h 0 min, Firefox 10 s")

    def test_an_application_without_a_name_is_called_so(self):
        self.assertEqual(self.row((0, ("", " ", ""))), "In front: not named 1 h 0 min")

    def test_a_row_has_200_characters_at_most_and_counts_the_others(self):
        many = [(100 * number, (f"a{number}", f"Application {number:02}", None))
                for number in range(35)]
        row = self.row(*many, (3500, OUT))
        self.assertRegex(row, r"^In front: Application 00 2 min, .*, \d\d others, left out 2 min$")
        told = row.count("Application")
        self.assertIn(f", {35 - told} others,", row)
        self.assertLessEqual(len(row), 200)
        self.assertGreater(len(row) + len("Application 00 2 min, "), 200, "one more had room")
        self.assertEqual(self.row(*many[:2], end=200),
                         "In front: Application 00 2 min, Application 01 2 min")

    def test_one_other_is_counted_as_one(self):
        rows = [(100 * place, (name, name * 70, None)) for place, name in enumerate("abc")]
        self.assertEqual(self.row(*rows, end=300),
                         f"In front: {'a' * 70} 2 min, {'b' * 70} 2 min, 1 other")

    def test_the_longest_name_is_cut_and_told(self):
        self.assertEqual(self.row((0, ("a", "n" * 300, None)), (3000, OUT)),
                         f"In front: {'n' * 77}... 50 min, left out 10 min")

    def test_it_stands_under_the_name_of_each_of_several_computers(self):
        what = asked(computers=[computer(windows=windows((0, SHEET))),
                                computer(name="laptop"),
                                computer(name="desk", windows=windows((0, WEB)))])
        self.told(what, "studio:", "In front: LibreOffice Calc 1 h 0 min", "laptop:", "desk:",
                  "In front: Firefox 1 h 0 min")


class TheHeadOfAnEntry(Case):
    def test_it_has_the_application_and_the_title_of_the_window_that_was_in_front_longest(self):
        log = windows((0, WEB), (10, PAGE), (200, NOTES), (500, SHEET))
        self.told(logged(shot(0, 200, "A menu", "Inbox 12"), shot(200, 600, "Booked on Friday"),
                         log=log),
                  "In front: LibreOffice Calc 52 min, Text Editor 5 min, Firefox 3 min",
                  "14:00:00 to 14:03:20  Firefox: Another page", "  = A menu", "  = Inbox 12",
                  "14:03:20 to 14:08:20  Text Editor: found stock.txt", "  = Booked on Friday")

    def test_a_window_counts_with_all_of_its_times_in_the_entry(self):
        log = windows((0, WEB), (100, PAGE), (220, WEB))
        self.told(logged(shot(0, 300, "one"), log=log), "In front: Firefox 1 h 0 min",
                  "14:00:00 to 14:05:00  Firefox: Mail - user@example.com", "  = one")

    def test_the_words_of_one_application_never_stand_under_another_one(self):
        """A picture goes on until the next one is taken, and by then another application can have
        been in front for longer than its own."""
        log = windows((0, WEB), (5, SHEET))
        self.told(logged(shot(0, 15, "A letter"), shot(15, 60, "A table"), log=log),
                  "In front: LibreOffice Calc 1 h 0 min, Firefox 5 s",
                  "14:00:00 to 14:00:05  Firefox: Mail - user@example.com", "  = A letter",
                  "14:00:15 to 14:01:00  LibreOffice Calc: north-shelves-count.ods", "  = A table")

    def test_two_applications_on_one_screen_are_two_entries(self):
        """Two windows side by side look alike, whichever of them is in front."""
        log = windows((0, WEB), (60, SHEET), (120, WEB))
        self.told(logged(shot(0, 60, "one", "two"), shot(60, 120, "one", "two"),
                         shot(120, 180, "one", "two", "three"), log=log),
                  "In front: Firefox 59 min, LibreOffice Calc 1 min",
                  "14:00:00 to 14:01:00  Firefox: Mail - user@example.com", "  = one", "  = two",
                  "14:01:00 to 14:02:00  LibreOffice Calc: north-shelves-count.ods",
                  "14:02:00 to 14:03:00  Firefox: Mail - user@example.com", "  = three")

    def test_a_look_into_another_application_does_not_end_an_entry_and_a_minute_does(self):
        """The screen looks as before when somebody is back, so no other picture is taken."""
        for back, ends in ((160, ["14:00:00 to 14:05:00"]),
                           (161, ["14:00:00 to 14:01:40", "14:02:41 to 14:05:00"])):
            with self.subTest(back=back):
                text = digest.tell(logged(shot(0, 300, "one"), log=windows(
                    (0, WEB), (100, SHEET), (back, WEB))))
                self.assertEqual([row for row in text.split("\n")[1:] if row[0] != " "],
                                 [f"{when}  Firefox: Mail - user@example.com" for when in ends])
                self.assertEqual(text.count("  = one"), 1)

    def test_what_nobody_noted_of_the_time_of_a_picture_is_told_without_a_name(self):
        """The log can end while the picture stands. Up to ten seconds are the moments between two
        files of the log."""
        head = "14:00:00 to 14:00:15  LibreOffice Calc: north-shelves-count.ods"
        for noted_again, rows in ((26, ["14:00:15 to 14:00:26  north.ods"]), (25, [])):
            with self.subTest(noted_again=noted_again):
                self.told(logged(shot(0, 60, "north.ods", "Suppliers"), log=windows(
                              (0, SHEET), (15, None), (noted_again, WEB), end=60)),
                          f"In front: Firefox {60 - noted_again} s, LibreOffice Calc 15 s", head,
                          "  = north.ods", "  = Suppliers", *rows)

    def test_no_entry_goes_over_a_time_without_a_log(self):
        """Nobody knows what was in front there. Two files of the log have some moments between
        them."""
        head = "LibreOffice Calc: north-shelves-count.ods"
        for noted_again, heads in ((25, [f"14:00:00 to 14:01:00  {head}"]),
                                   (26, [f"14:00:00 to 14:00:15  {head}",
                                         f"14:00:30 to 14:01:00  {head}"])):
            with self.subTest(noted_again=noted_again):
                text = digest.tell(logged(
                    shot(0, 15, "one"), shot(30, 60, "one"),
                    log=windows((0, SHEET), (15, None), (noted_again, SHEET), end=60)))
                self.assertEqual(text.split("\n")[1:], [heads[0], "  = one", *heads[1:]])

    def test_a_topmost_row_that_is_called_as_the_application_does_not_go_on_from_it(self):
        """The first of the two is told by the log, and the second by the picture alone."""
        self.told(logged(shot(0, 60, "Calc", "one"), log=windows((0, ("c", "Calc", None)),
                                                                 (15, None))),
                  "In front: Calc 15 s", "14:00:00 to 14:00:15  Calc", "  = Calc", "  = one",
                  "14:00:15 to 14:01:00  Calc")

    def test_a_picture_that_was_taken_where_nothing_is_noted_has_no_name(self):
        """Also where the log begins while it stands, unless that is within a second."""
        for begins, head in ((2, "14:00:00 to 14:05:00  Notes"),
                             (0.7, "14:00:00 to 14:05:00  Firefox: Mail - user@example.com")):
            with self.subTest(begins=begins):
                self.assertIn(head, digest.tell(logged(
                    shot(0, 300, "Notes"), log=windows((begins, WEB)))).split("\n"))

    def test_between_two_files_of_the_log_no_title_is_known(self):
        """Of an application that was in front on both sides."""
        log = windows((0, WEB), (299.4, None), (300.7, PAGE))
        self.told(logged(shot(299.5, 300.5, "one"), log=log), "In front: Firefox 1 h 0 min",
                  "14:04:59 to 14:05:00  Firefox", "  = one")

    def test_without_a_log_for_that_time_it_is_as_before(self):
        self.told(logged(shot(0, 300, "Mail", "one"), shot(300, 600, "Notes", "two"),
                         shot(600, 900, "Table", "three"), log=windows((0, WEB), (300, None),
                                                                       (600, SHEET), end=900)),
                  "In front: Firefox 5 min, LibreOffice Calc 5 min",
                  "14:00:00 to 14:05:00  Firefox: Mail - user@example.com", "  = one",
                  "14:05:00 to 14:10:00  Notes", "  = two",
                  "14:10:00 to 14:15:00  LibreOffice Calc: north-shelves-count.ods", "  = Table",
                  "  = three")

    def test_where_no_title_is_kept_it_has_the_application(self):
        self.told(logged(shot(0, 60, "Mail", "one"), log=windows((0, ("f", "Firefox", None)))),
                  "In front: Firefox 1 h 0 min", "14:00:00 to 14:01:00  Firefox", "  = Mail",
                  "  = one")

    def test_a_window_without_any_name_is_called_so(self):
        self.told(logged(shot(0, 60, "one"), log=windows((0, ("x", "", "")))),
                  "In front: not named 1 h 0 min", "14:00:00 to 14:01:00  not named", "  = one")

    def test_a_name_and_a_title_are_told_on_one_row_and_with_eighty_characters(self):
        window = ("a", "An\napplication", "A title\r\nwith\tlines " + "x" * 80)
        head = digest.tell(logged(shot(0, 60, "one"), log=windows((0, window)))).split("\n")[1]
        self.assertEqual(head, "14:00:00 to 14:01:00  An application: A title with lines "
                               + "x" * 42 + "...")

    def test_two_screens_of_one_window_are_one_entry(self):
        log = windows((0, WEB))
        self.told(logged(shot(0, 60, "Mail", "one"), shot(60, 120, "A reply", "another"), log=log),
                  "In front: Firefox 1 h 0 min",
                  "14:00:00 to 14:02:00  Firefox: Mail - user@example.com", "  = one",
                  "  + A reply", "  + another")

    def test_two_applications_with_one_title_are_two_entries(self):
        log = windows((0, ("a", "One", "Untitled")), (60, ("b", "Two", "Untitled")))
        self.told(logged(shot(0, 60, "one"), shot(60, 120, "two"), log=log),
                  "In front: Two 59 min, One 1 min", "14:00:00 to 14:01:00  One: Untitled",
                  "  = one", "14:01:00 to 14:02:00  Two: Untitled", "  = two")

    def test_the_topmost_row_is_not_told_where_the_head_has_all_of_it(self):
        """A title bar shows the title of its window, and a browser a part of it."""
        title = "Count of the north shelves - Mozilla Firefox"
        log = windows((0, ("f", "Firefox", title)))
        for topmost, told in (("Count of the north shelves", False), (title.upper(), False),
                              (f"{title} | x", True), ("Count of the south shelves", True)):
            with self.subTest(topmost=topmost):
                self.told(logged(shot(0, 60, topmost, "one"), log=log),
                          "In front: Firefox 1 h 0 min",
                          f"14:00:00 to 14:01:00  Firefox: {title}",
                          *([f"  = {topmost}"] if told else []), "  = one")

    def test_another_row_is_told_also_where_its_words_stand_in_the_title(self):
        log = windows((0, ("c", "Calc", "Count 12 - Table")))
        self.told(logged(shot(0, 60, "Count", "12", "count 12 - table", "Table"), log=log),
                  "In front: Calc 1 h 0 min", "14:00:00 to 14:01:00  Calc: Count 12 - Table",
                  "  = 12", "  = Table")

    def test_the_seconds_outside_of_what_was_asked_do_not_count(self):
        log = windows((-300, PAGE), (40, WEB))
        self.told(logged(shot(-200, 100, "one"), log=log), "In front: Firefox 1 h 0 min",
                  "14:00:00 to 14:01:40  Firefox: Mail - user@example.com", "  = one")

    def test_what_stood_there_before_is_of_the_application_that_was_in_front_then(self):
        log = windows((-300, SHEET), (40, WEB))
        self.told(logged(shot(-200, 100, "one"), log=log),
                  "In front: Firefox 59 min, LibreOffice Calc 40 s",
                  "14:00:00 to 14:00:40  LibreOffice Calc: north-shelves-count.ods", "  = one")


class WhatWasLeftOut(Case):
    """A time of which the log says that something was left out, whose pictures are plain where the
    whole film is."""

    log = windows((0, WEB), (600, OUT), (621, WEB))

    def test_it_stands_beside_the_words_and_its_plain_pictures_are_no_entry(self):
        self.told(logged(shot(0, 600, "Mail", "one"), shot(600, 621),
                         shot(621, 1200, "Mail", "two"), log=self.log),
                  "In front: Firefox 1 h 0 min, left out 21 s",
                  "14:00:00 to 14:10:00  Firefox: Mail - user@example.com", "  = one", LEFT_OUT,
                  "14:10:21 to 14:20:00  Firefox: Mail - user@example.com", "  = two")

    def test_no_entry_goes_over_it_however_short_it_was(self):
        """Also where the two pictures beside it are of one screen, and where nobody noted what was
        in front beside it."""
        self.told(logged(shot(0, 15, "a", "b", of="v"), shot(15, 45, of="v"),
                         shot(45, 60, "a", "b", "c", of="v"),
                         log=windows((0, SHEET), (15, OUT), (45, SHEET), end=60)),
                  "In front: LibreOffice Calc 30 s, left out 30 s",
                  "14:00:00 to 14:00:15  LibreOffice Calc: north-shelves-count.ods", "  = a",
                  "  = b", "14:00:15 to 14:00:45  (left out)",
                  "14:00:45 to 14:01:00  LibreOffice Calc: north-shelves-count.ods", "  = c")
        self.told(logged(shot(0, 60, "Notes", "one"), log=windows((30, OUT), (31, None))),
                  "In front: left out 1 s", "14:00:00 to 14:00:30  Notes", "  = one",
                  "14:00:30 to 14:00:31  (left out)", "14:00:31 to 14:01:00  Notes")

    def test_what_was_in_front_a_minute_later_is_another_entry(self):
        log = windows((0, WEB), (600, OUT), (661, WEB))
        self.told(logged(shot(0, 600, "Mail", "one", of="v"), shot(600, 661, of="v"),
                         shot(661, 1200, "Mail", "one", "two", of="v"), log=log),
                  "In front: Firefox 59 min, left out 1 min",
                  "14:00:00 to 14:10:00  Firefox: Mail - user@example.com", "  = one",
                  "14:10:00 to 14:11:01  (left out)",
                  "14:11:01 to 14:20:00  Firefox: Mail - user@example.com", "  = two")

    def test_the_film_can_be_plain_a_moment_before_and_after_the_log_says_so(self):
        log = windows((0, WEB), (600, OUT), (621, SHEET))
        for begins, ends, until, since in ((599.7, 621, "14:09:59", "14:10:21"),
                                           (600, 640, "14:10:00", "14:10:40"),
                                           (599.9, 621.4, "14:09:59", "14:10:21")):
            with self.subTest(begins=begins):
                self.told(logged(shot(0, begins, "Mail", "one"), shot(begins, ends),
                                 shot(ends, 1200, "two"), log=log),
                          "In front: LibreOffice Calc 50 min, Firefox 10 min, left out 21 s",
                          f"14:00:00 to {until}  Firefox: Mail - user@example.com", "  = one",
                          LEFT_OUT,
                          f"{since} to 14:20:00  LibreOffice Calc: north-shelves-count.ods",
                          "  = two")

    def test_a_screen_without_words_at_another_time_is_told_as_before(self):
        """Such as that of a film. It is one screen with the plain ones as far as its words go."""
        log = windows((0, WEB), (300, OUT), (400, WEB), end=1000)
        self.told(logged(shot(0, 300), shot(300, 400), shot(400, 900), log=log),
                  "In front: Firefox 15 min, left out 2 min",
                  "14:00:00 to 14:05:00  Firefox: Mail - user@example.com",
                  "14:05:00 to 14:06:40  (left out)",
                  "14:06:40 to 14:15:00  Firefox: Mail - user@example.com")
        self.told(logged(shot(0, 300), log=windows((300, OUT))), "In front: left out 55 min",
                  "14:00:00 to 14:05:00  (no words)", "14:05:00 to 15:00:00  (left out)")

    def test_a_picture_with_words_is_told_under_its_topmost_row(self):
        """On a Mac what is left out is cut out of the picture, and what stands beside it is
        recorded."""
        self.told(logged(shot(0, 600, "Mail"), shot(600, 621, "Files", "a folder"), log=self.log),
                  "In front: Firefox 1 h 0 min, left out 21 s",
                  "14:00:00 to 14:10:00  Firefox: Mail - user@example.com", LEFT_OUT,
                  "14:10:00 to 14:10:21  Files", "  = a folder")

    def test_nothing_is_learned_of_the_desktop_from_plain_pictures(self):
        """Its own lines stand on three of four screens. A plain one shows none of them."""
        panel, pictures, rows = line("Files", 4, 0), [], []
        for number in range(6):
            begins = 200 * number
            pictures += [shot(begins, begins + 100, panel, f"{'abcdef'[number]} window"),
                         shot(begins + 100, begins + 200)]
            rows += [(begins, WEB), (begins + 100, OUT)]
        text = digest.tell(logged(*pictures, log=windows(*rows, end=1200)))
        self.assertNotIn("Files", text)
        self.assertIn("f window", text)


class Always(Case):
    def test_what_it_is_given_stays_as_it_was(self):
        what = logged(shot(0, 600, "Mail"), shot(600, 621), log=WhatWasLeftOut.log)
        kept = copy.deepcopy(what)
        digest.tell(what)
        self.assertEqual(what, kept)

    def test_the_text_never_has_more_than_its_room_and_counts_what_is_left_out(self):
        """The values of `tests/test_text_digest_room.py`, with a log that is made by chance."""
        made, rng, names = test_text_digest_room.AnyValues(), random.Random(11), 0
        for turn in range(40):
            what = made.made(rng)
            for one in what["computers"]:
                at, log = what["start"], []
                while at < what["end"] and rng.random() > 0.02:
                    until = min(what["end"], at + rng.choice([3, 60, 900, 9000]) + rng.random())
                    names += 1
                    window = rng.choice([OUT, WEB, (f"a{names}", f"n{names} " * rng.choice([1, 60]),
                                                    "title " * rng.choice([1, 50]))])
                    log.append({"client": "c", "start": at, "until": until, "app": window[0],
                                "name": window[1], "title": window[2],
                                "left_out": window[0] is None})
                    at = until + rng.choice([0, 0, 0, 400])
                if log:
                    one["windows"] = log
            if turn % 2:
                what["application"] = "n" * rng.choice([1, 900])
            whole = digest.tell(what, 10 ** 7)
            enough = 1000 * min(digest.COMPUTERS, len(what["computers"]))
            for room in (digest.ROOM, rng.randint(enough, digest.ROOM), rng.randint(0, enough)):
                with self.subTest(turn=turn, room=room):
                    text = digest.tell(what, room)
                    self.assertLessEqual(len(text), room)
                    if room >= enough:
                        self.assertEqual(made.counted(text), made.counted(whole))
                        self.assertEqual(text.count("In front: "), whole.count("In front: "))


class Listener(Log, test_text_api.Asked):
    began = T0

    def setUp(self):
        super().setUp()
        self.client = self.studio
        self.shown(T0, (0, ["north.ods", "Suppliers"]), (60, []), (81, ["Inbox", "A reply"]),
                   ended=T0 + P)

    def text(self, first: float = 0, last: float = P, **more) -> str:
        return self.get("activity", start=T0 + first, end=T0 + last, **more)["text"]


class Asked(Listener):
    def test_the_text_of_a_stretch_says_left_out_and_nothing_of_the_application(self):
        self.noted((0, SHEET), (60, OUT), (81, MAIL), end=P)
        self.assertEqual(self.text().split("\n"), [
            "In front: Mail 4 min, LibreOffice Calc 1 min, left out 21 s",
            "14:00:00 to 14:01:00  LibreOffice Calc: north-shelves-count.ods",
            "  = north.ods", "  = Suppliers", "14:01:00 to 14:01:21  (left out)",
            "14:01:21 to 14:05:00  Mail: Inbox - user@example.com", "  = A reply"])

    def test_the_log_is_cut_to_what_was_asked(self):
        self.noted((0, SHEET), (60, OUT), (81, MAIL), end=P)
        self.assertEqual(self.text(30, 70).split("\n"), [
            "In front: LibreOffice Calc 30 s, left out 10 s",
            "14:00:30 to 14:01:00  LibreOffice Calc: north-shelves-count.ods",
            "  = north.ods", "  = Suppliers", "14:01:00 to 14:01:10  (left out)"])

    def test_a_computer_has_the_log_of_its_own_pairings_alone(self):
        laptop = self.paired("laptop")
        self.noted((0, NOTES), end=P, client=laptop)
        computers = text_search.asked(self.store, "acme", {}, T0, T0 + P, T0 + P)["computers"]
        self.assertEqual({one["name"]: [window["name"] for window in one.get("windows", ())]
                          for one in computers}, {"studio": [], "laptop": ["Text Editor"]})

    def test_a_computer_has_its_own_times_in_which_nobody_touched_it(self):
        """Also those of the hour before what was asked and of the hour after it."""
        laptop = self.paired("laptop")
        self.take(self.log((-4000, NOTES), start=-4000, end=-3700, untouched=[(-4000, -3700)]),
                  self.log((0, NOTES), untouched=[(100, 300)]), client=laptop)
        for first, last, times in ((0, P, [(100, 300)]), (9000, 9300, None),
                                   (-3600, 0, [(-4000, -3700), (100, 300)])):
            computers = text_search.asked(self.store, "acme", {}, T0 + first, T0 + last,
                                          T0 + P)["computers"]
            with self.subTest(first=first):
                self.assertEqual({one["name"]: one.get("untouched") for one in computers}, {
                    "studio": None,
                    "laptop": times and [(T0 + since, T0 + until) for since, until in times]})

    def test_a_computer_has_the_times_in_which_somebody_touched_it(self):
        laptop = self.paired("laptop")
        self.take(self.log((-4000, NOTES), start=-4000, end=-3700, untouched=[]),
                  self.log((0, NOTES), untouched=[(100, 300)]), client=laptop)
        for first, last, times in ((0, P, [(0, 100)]), (9000, 9300, None),
                                   (-3600, 0, [(-4000, -3700), (0, 100)])):
            computers = text_search.asked(self.store, "acme", {}, T0 + first, T0 + last,
                                          T0 + P)["computers"]
            with self.subTest(first=first):
                self.assertEqual({one["name"]: one.get("touched") for one in computers}, {
                    "studio": None,
                    "laptop": times and [(T0 + since, T0 + until) for since, until in times]})

    def test_plain_pictures_around_a_moment_teach_nothing_of_the_desktop(self):
        """Its own lines stand on three of four screens, and a plain one shows none of them. The
        title of a place that is found comes from the time around it as well, where no window is
        noted for it."""
        self.client = self.paired("laptop")
        names = ["Invoices", "Suppliers", "Travel", "Photographs", "Booking", "Contracts"]
        self.shown(T0, *(picture for number, name in enumerate(names) for picture in (
            (40 * number, ["Files", name]), (40 * number + 20, []))), ended=T0 + P,
            client=self.client)
        self.assertIn("Files", self.text(200, 220, client=self.client.id))
        windows = [window for number in range(6) for window in (
            (40 * number, SHEET), (40 * number + 20, OUT))]
        self.take(self.log(*windows[:4], end=80), self.log(*windows[5:], start=100, end=P))
        self.assertEqual(self.text(200, 220, client=self.client.id).split("\n"), [
            "In front: LibreOffice Calc 20 s",
            "14:03:20 to 14:03:40  LibreOffice Calc: north-shelves-count.ods", "  = Contracts"])
        [place] = self.get("search", words="travel")["places"]
        self.assertEqual(place["title"], "Travel")

    def test_without_a_log_the_answer_is_the_one_from_before(self):
        before = self.get("activity", start=T0, end=T0 + P)
        self.assertEqual(before["text"].split("\n"), [
            "14:00:00 to 14:01:00  north.ods", "  = Suppliers", "14:01:00 to 14:01:21  (no words)",
            "14:01:21 to 14:05:00  Inbox", "  = A reply"])
        self.noted((P, SHEET), end=2 * P)
        self.assertEqual(self.get("activity", start=T0, end=T0 + P), before)


class OfOneApplication(Listener):
    """`app` in the request `activity`."""

    def rows(self, app: str, *stretch, **more) -> list[str]:
        return self.text(*stretch, app=app, **more).split("\n")

    def test_the_text_has_the_times_of_the_application_and_what_is_not_known(self):
        self.noted((0, SHEET), (60, OUT), (81, MAIL), end=P)
        left_out = "14:01:00 to 14:01:21  (left out)"
        for app in ("calc", "CALC", " LibreOffice "):
            self.assertEqual(self.rows(app), [
                "In front: LibreOffice Calc 1 min, left out 21 s",
                "14:00:00 to 14:01:00  LibreOffice Calc: north-shelves-count.ods",
                "  = north.ods", "  = Suppliers", left_out], app)
        self.assertEqual(self.rows("mail"), [
            "In front: Mail 4 min, left out 21 s", left_out,
            "14:01:21 to 14:05:00  Mail: Inbox - user@example.com", "  = A reply"])

    def test_the_answer_says_which_application_it_is_about(self):
        self.noted((0, SHEET), end=200)
        answer = self.get("activity", start=T0, end=T0 + P, app="Calc")
        self.assertEqual(answer["application"], "Calc")
        self.assertEqual(answer["reading"]["computers"][0]["unnoted"], [[T0 + 200, T0 + P]])
        without = self.get("activity", start=T0, end=T0 + P)
        self.assertEqual((sorted(without), "unnoted" in without["reading"]["computers"][0]),
                         (["end", "meetings", "now", "reading", "start", "text"], False))

    def test_where_it_was_never_in_front_the_text_says_so(self):
        self.noted((0, SHEET), (60, MAIL), end=P)
        self.assertEqual(self.rows("writer"), ['In front: nothing with "writer" in its name'])
        self.noted((0, SHEET), (60, OUT), (81, MAIL), end=P)
        self.assertEqual(self.rows("writer"), [
            'In front: nothing with "writer" in its name, left out 21 s',
            "14:01:00 to 14:01:21  (left out)"])
        long = self.rows("w" * 5000)[0]
        self.assertEqual(long, f'In front: nothing with "{"w" * 77}..." in its name, left out 21 s')

    def test_where_the_log_has_not_all_of_the_time_the_text_does_not_say_that_it_never_was(self):
        self.noted((0, SHEET), end=200)
        self.assertEqual(self.rows("writer"), [
            'In front: nothing with "writer" in its name, as far as that is noted'])
        self.assertEqual(self.rows("writer", 0, 200),
                         ['In front: nothing with "writer" in its name'])
        self.assertEqual(self.rows("writer", 195, 203), [
            'In front: nothing with "writer" in its name, as far as that is noted'])
        self.assertEqual(self.rows("calc")[0], "In front: LibreOffice Calc 3 min")

    def test_a_time_without_a_log_is_not_said_to_have_no_application(self):
        self.assertEqual(self.rows("calc"), [""])
        answer = self.get("activity", start=T0, end=T0 + P, app="calc")
        self.assertEqual(answer["reading"]["computers"][0]["unnoted"], [[T0, T0 + P]])

    def test_the_time_between_two_visits_is_none_of_its(self):
        """The three pictures are of one recording, and the first shows what the last one does."""
        self.client = self.paired("laptop")
        self.shown(T0, (0, ["Suppliers", "one"]), (60, ["Inbox", "two"]),
                   (240, ["Suppliers", "one", "three"]), ended=T0 + P, client=self.client)
        self.noted((0, SHEET), (60, MAIL), (240, SHEET), end=P)
        self.assertEqual(self.rows("calc", client=self.client.id), [
            "In front: LibreOffice Calc 2 min",
            "14:00:00 to 14:01:00  LibreOffice Calc: north-shelves-count.ods", "  = Suppliers",
            "  = one", "14:04:00 to 14:05:00  LibreOffice Calc: north-shelves-count.ods",
            "  = three"])

    def test_two_visits_with_another_application_between_them_are_two(self):
        """However short that one was in front. What follows each other is found among all windows,
        and the application is taken out of that afterward."""
        self.noted((0, SHEET), (20, MAIL), (28, SHEET), (48, MAIL), end=P)
        title = "LibreOffice Calc: north-shelves-count.ods"
        words = ["  = north.ods", "  = Suppliers"]
        self.assertEqual(self.rows("calc"), [
            "In front: LibreOffice Calc 40 s", f"14:00:00 to 14:00:20  {title}", *words,
            f"14:00:28 to 14:00:48  {title}"])
        self.assertEqual(self.text().split("\n")[:4], [
            "In front: Mail 4 min, LibreOffice Calc 40 s", f"14:00:00 to 14:00:48  {title}",
            *words])

    def test_the_lines_of_the_desktop_are_learned_from_every_application(self):
        """What stands on each screen of one application is its own and not the desktop's."""
        self.client = self.paired("laptop")
        words = ["Invoices", "Suppliers", "Travel", "Photographs", "Booking"]
        self.shown(T0, *(picture for number, word in enumerate(words) for picture in (
            (40 * number, ["Files", "Insert", word]), (40 * number + 20, ["Files", f"{word} 2"]))),
            ended=T0 + 200, client=self.client)
        self.noted(*(window for number in range(5) for window in (
            (40 * number, ("calc", "Calc", f"Table {number}")), (40 * number + 20, WEB))), end=200)
        rows = self.rows("calc", 0, 200, client=self.client.id)
        self.assertEqual([row for row in rows if row[0] == " "],
                         ["  = Insert", *(f"  = {word}" for word in words)])

    def test_a_picture_from_before_the_stretch_is_of_what_was_in_front_when_it_was_taken(self):
        self.noted((0, SHEET), (20, MAIL), (60, SHEET), end=P)
        self.assertEqual(self.rows("calc", 30, 60), ['In front: nothing with "calc" in its name'])
        self.assertEqual(self.rows("mail", 30, 60), ["In front: Mail 30 s"])
        self.assertEqual(self.text(30, 60), "In front: Mail 30 s")
        head = "14:00:10 to 14:00:20  LibreOffice Calc: north-shelves-count.ods"
        self.assertEqual(self.text(10, 60).split("\n"), [
            "In front: Mail 40 s, LibreOffice Calc 10 s", head, "  = north.ods", "  = Suppliers"])
        self.assertEqual(self.rows("calc", 10, 60), [
            "In front: LibreOffice Calc 10 s", head, "  = north.ods", "  = Suppliers"])

    def test_a_stretch_after_the_end_of_the_log_has_its_words(self):
        """Which application they are of, is not noted, and so none is told of one."""
        self.noted((0, SHEET), end=20)
        self.assertEqual(self.text(30, 60).split("\n"),
                         ["14:00:30 to 14:01:00  north.ods", "  = Suppliers"])
        self.assertEqual(self.rows("calc", 30, 60), [""])

    def test_an_application_has_to_be_named(self):
        for app in ("", "%20", "%20&client=c_of_none"):
            status, answer, _ = self.ask(
                f"{test_text_api.JOB}/activity?start={T0}&end={T0 + P}&app={app}")
            self.assertEqual((status, answer["error"]), (400, "bad_query"), app)


class TheLog(Listener):
    """The name of an application is what somebody asks about. The server's log has nothing of it,
    also of a request that is refused or that fails."""

    WORDS, QUERY = test_text_api.TheLog.WORDS, test_text_api.TheLog.QUERY
    logged, assertKept = test_text_api.TheLog.logged, test_text_api.TheLog.assertKept
    ADDRESS = f"{test_text_api.JOB}/activity"

    def test_a_question_about_an_application_is_not_in_it(self):
        asked = f"start={T0}&end={T0 + P}&app={self.QUERY}"
        for query, status in ((asked, 200), (f"app={self.QUERY}", 400), (f"{asked}&client=", 400),
                              (asked.replace("app=", "%61pp="), 200)):
            with self.subTest(status=status):
                self.assertKept(self.logged(self.ask, f"{self.ADDRESS}?{query}"),
                                f'"GET {self.ADDRESS}?" {status} -')
        with mock.patch.object(digest, "tell", side_effect=RuntimeError("no such thing")):
            self.assertKept(self.logged(self.ask, f"{self.ADDRESS}?{asked}"),
                            f"GET {self.ADDRESS}? failed", "RuntimeError")


class Command(Log, test_text_cli.CommandCase):
    began = T0

    def setUp(self):
        super().setUp()
        self.client = self.studio

    def test_a_name_and_a_title_do_not_drive_the_terminal(self):
        self.shown(T0, (0, "one"), ended=T0 + P)
        self.noted((0, ("a", "A\x1b[2J", "t\x07")), end=P)
        status, out, _ = self.command("activity", "acme", "--from", str(T0), "--to", str(T0 + P))
        self.assertEqual(status, 0)
        self.assertIn("In front: A\\x1b[2J 5 min\n", out)
        self.assertIn("A\\x1b[2J: t\\x07\n", out)

    def told(self, *words) -> str:
        status, out, _ = self.command("activity", "acme", "--from", str(T0), "--to", str(T0 + P),
                                      *words)
        self.assertEqual(status, 0)
        return out

    def test_with_json_it_prints_the_answer_of_the_request(self):
        self.shown(T0, (0, "one"), ended=T0 + P)
        self.noted((0, SHEET), end=P)
        self.assertEqual(json.loads(self.told("--json"))["text"].split("\n")[0],
                         "In front: LibreOffice Calc 5 min")
        answer = json.loads(self.told("--json", "--app", "mail"))
        self.assertEqual((answer["application"], answer["text"]),
                         ("mail", 'In front: nothing with "mail" in its name'))

    def test_a_person_asks_for_one_application_as_the_agent_does(self):
        self.shown(T0, (0, "one"), (60, "two"), ended=T0 + P)
        self.noted((0, SHEET), (60, MAIL), end=200)
        times = [test_text_cli.at(T0 + second, "%H:%M:%S") for second in (0, 60)]
        out = self.told("--app", "calc")
        self.assertTrue(out.startswith(
            f"In front: LibreOffice Calc 1 min\n{times[0]} to {times[1]}  LibreOffice Calc: "
            "north-shelves-count.ods\n  = one\nNothing is noted of the windows of studio from "
            f"{test_text_cli.span(T0 + 200, T0 + P)}, so `--app` finds nothing there.\n"), out)
        self.assertNotIn("noted", self.told())

    def test_without_a_log_nothing_is_said_not_to_be_read(self):
        self.shown(T0, (0, "one"), ended=T0 + P)
        out = self.told("--app", "calc")
        self.assertTrue(out.startswith(
            "Nothing is noted of the windows of studio from "
            f"{test_text_cli.span(T0, T0 + P)}, so `--app` finds nothing there.\n"), out)

    def test_an_application_has_to_be_named(self):
        status, out, err = self.command("activity", "acme", "--app", " ")
        self.assertEqual((status, out, err), (
            1, "", "jobos: an application is asked for by a part of its name\n"))


if __name__ == "__main__":
    unittest.main()
