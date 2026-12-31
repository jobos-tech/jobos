"""What the log of the windows says in the texts about a day's work (`jobos.server.digest`): the
title of a window without the name of its application, and what stands for a stretch of work by the
windows that were in front."""

import unittest

from jobos.server import digest, front
from tests import test_text_digest_stretches as screens
from tests.test_text_digest_stretches import shows
from tests.test_work_cut import T0, meeting, spans
from tests.test_work_front import NOTHING, RULES, SHEET, WIKI, fronts, titled, unread, window


class BareTitle(unittest.TestCase):
    def bare(self, name: str | None, title: str | None) -> str:
        return digest.bare_title({"name": name, "title": title})

    def test_the_name_of_the_application_goes_from_the_end_of_a_title(self):
        for name, title, bare in (
                ("Google Chrome", "Travel request - Google Chrome", "Travel request"),
                ("Firefox", "Booking rules - Wiki \u2014 Mozilla Firefox", "Booking rules - Wiki"),
                ("Microsoft Word", "offer.docx - Word", "offer.docx"),
                ("Microsoft Teams", "The team | Microsoft Teams", "The team"),
                ("LibreOffice", "offer.odt \u2013 LibreOffice Writer", "offer.odt"),
                ("Slack", "Slack", ""), ("Text Editor", "text editor", "")):
            with self.subTest(title=title):
                self.assertEqual(self.bare(name, title), bare)

    def test_everything_else_stays_as_it_is(self):
        for name, title in (
                ("Files", "Photographs of the shelves"), ("Notes", "Meeting notes"),
                ("Notes", "Shopping - my notes for Friday"), ("Terminal", "user@laptop: ~"),
                ("Code", "stock.py-code"), ("", "Which gate - Friday"), (None, "Which - gate"),
                ("Writer", ""), ("Word", "Word - offer.docx")):
            with self.subTest(title=title):
                self.assertEqual(self.bare(name, title), title)
        self.assertEqual(self.bare("Writer", None), "")


def seen(*parts, **more) -> dict:
    """A computer whose screen was read, with the log of its windows. Each part has the title of a
    window, its application, the minutes, and the rows below the title on the screen."""
    return shows(*((minutes, screens.window(title, *rows)) for title, _, minutes, *rows in parts),
                 windows=fronts(*(part[:3] for part in parts)), **more)


PAGE = "JobOS: Acme Ltd, Last 12 hours \u2014 Mozilla Firefox", "Firefox"


class HeadsByTheLog(screens.Stretches):
    def heads(self, *computers, **more) -> list[str | None]:
        return [one["head"] for one in self.told(*computers, **more)]

    def test_it_is_the_window_that_was_in_front_the_longest(self):
        """With its application, and the minutes that it has by the log in all of its parts."""
        one = titled((*RULES, 3), (*WIKI, 5), (*RULES, 4), (*SHEET, 2))
        self.assertEqual(self.heads(one), ["booking-rules.odt, LibreOffice Writer, 7 min"])
        self.assertEqual(self.heads(one, parts=((0, 3), (3, 14))),
                         ["booking-rules.odt, LibreOffice Writer, 3 min",
                          "Booking of returns - Wiki, Firefox, 5 min"])

    def test_only_the_time_that_counts_does_on_the_computer_that_speaks(self):
        one = titled((*RULES, 30), (*WIKI, 25), (*RULES, 5))
        self.assertEqual(self.heads(one, parts=([("c_1", 20, 55)],)),
                         ["Booking of returns - Wiki, Firefox, 25 min"])
        other = titled((*SHEET, 60), client="c_2")
        self.assertEqual(self.heads(one, other, parts=(
            [("c_1", 0, 10), ("c_2", 10, 30)], [("c_1", 0, 20), ("c_2", 20, 30)])),
            ["north-shelves.ods, LibreOffice Calc, 20 min",
             "booking-rules.odt, LibreOffice Writer, 20 min"])

    def test_a_long_time_is_written_as_in_the_list(self):
        self.assertEqual(self.heads(titled(("offer.docx", "Word", 65))),
                         ["offer.docx, Word, 1 h 05 min"])
        for minutes in (0.4, 0.5, 1.4):
            with self.subTest(minutes=minutes):
                self.assertEqual(self.heads(titled(("offer.docx", "Word", minutes)),
                                            parts=((0, 2),)), ["offer.docx, Word, 1 min"])

    def test_it_has_eighty_characters_and_the_application_stays_whole(self):
        for length, title in ((66, "x" * 66), (67, "x" * 63 + "...")):
            with self.subTest(length=length):
                [head] = self.heads(titled(("x" * length, "Word", 48)))
                self.assertEqual(head, f"{title}, Word, 48 min")
                self.assertEqual(len(head), 80)
        self.assertEqual(self.heads(titled(("offer.docx", "W" * 72, 48))), ["W" * 72 + ", 48 min"],
                         "no room for a title")
        self.assertEqual(self.heads(titled(("offer.docx", "W" * 90, 48))),
                         ["W" * 69 + "..., 48 min"])

    def test_what_a_window_has_not_got_is_not_told(self):
        for title, name, head in (
                (None, "Word", "Word, 40 min"), ("", "Word", "Word, 40 min"),
                ("Word", "Word", "Word, 40 min"), ("offer.docx", "", "offer.docx, 40 min"),
                ("offer\n  of  May", "Word", "offer of May, Word, 40 min"),
                ("", "", None), (None, "", None)):
            with self.subTest(title=title, name=name):
                one = unread(40, windows=[window(0, 40, title, name)])
                self.assertEqual(self.heads(one), [head])

    def test_a_window_whose_title_counts_is_one(self):
        """It has the title that stood there the longest, and all of its minutes."""
        one = titled(("offer.docx", "Word", 9), ("(3) Inbox", "Mail", 4), ("(4) Inbox", "Mail", 6),
                     ("Inbox", "Mail", 1))
        self.assertEqual(self.heads(one), ["(4) Inbox, Mail, 11 min"])
        self.assertEqual(self.heads(titled(("offer.docx", "Word", 9), ("Inbox", "Mail", 6),
                                           ("Inbox", "Chat", 6))), ["offer.docx, Word, 9 min"],
                         "another application has another window")

    def test_a_meeting_has_none_because_its_record_has_the_title(self):
        one = titled((*RULES, 40), meetings=[meeting(-5, 45)])
        [found] = digest.stretches({"computers": [one]}, [
            {"meeting": "m", "times": [["c_1", T0, T0 + 2400]]}], 0)
        self.assertEqual(found, {"head": None, "rows": []})

    def test_time_that_the_log_does_not_have_goes_by_the_screen_as_before(self):
        read = shows((10, screens.window("Notes", "one")), (14, screens.window("Mail", "two")),
                     windows=[window(0, 10, "offer.docx", "Word")])
        self.assertEqual(self.heads(read), ["Mail"])
        self.assertEqual(self.heads(read, parts=((0, 18), (10, 24))),
                         ["offer.docx, Word, 10 min", "Mail"])
        bare = {**read, "windows": []}
        self.assertEqual(self.told(bare), self.told({key: value for key, value in read.items()
                                                     if key != "windows"}))

    def test_jobos_own_page_is_the_head_only_where_nothing_else_was_in_front(self):
        """Who looks at a recording does it beside their work, and would find the time of that under
        the name of the page. Something else counts from half a minute on, as in the rows."""
        work = "JobOS: Acme Ltd, Work", "Firefox"
        of_the_page = front.of_the_page(["Acme Ltd"])
        for parts, head in (
                (((*PAGE, 6), (*WIKI, 4), (*work, 5), (*SHEET, 2)),
                 "Booking of returns - Wiki, Firefox, 4 min"),
                (((*PAGE, 14), (*SHEET, 0.5)), "north-shelves.ods, LibreOffice Calc, 1 min"),
                (((*PAGE, 14), (*SHEET, 0.4), (*WIKI, 0.4)),
                 "JobOS: Acme Ltd, Last 12 hours, Firefox, 14 min"),
                (((*PAGE, 4), (*work, 5)), "JobOS: Acme Ltd, Work, Firefox, 5 min"),
                (((*PAGE, 9), (None, None, 4)), "JobOS: Acme Ltd, Last 12 hours, Firefox, 9 min"),
                ((("JobOS: Globex, Work", "Firefox", 6), (*WIKI, 4)),
                 "JobOS: Globex, Work, Firefox, 6 min")):
            with self.subTest(head):
                self.assertEqual(self.heads(titled(*parts), of_the_page=of_the_page), [head])

    def test_beside_the_page_a_title_from_the_screen_counts_by_the_same_rule(self):
        for minutes, head in ((5, "JobOS: Acme Ltd, Last 12 hours, Firefox, 6 min"), (7, "Mail")):
            with self.subTest(minutes):
                read = shows((6, screens.window("Tabs", "one")),
                             (minutes, screens.window("Mail", "two")), windows=fronts((*PAGE, 6)))
                self.assertEqual(self.heads(read, of_the_page=front.of_the_page(["Acme Ltd"])),
                                 [head])

    def test_a_title_from_the_screen_counts_where_the_log_has_less_of_the_time(self):
        """The topmost row of a browser is the bar with its tabs, which stays the same while the log
        has another title for each page. So it would stand there longer than any of them."""
        tabs = "Timetable \u00d7 | Which gate \u00d7 + | V"
        told = tabs.removesuffix(" | V")        # which is a button of the window
        for name, last, head in (("Firefox", 4, "Sextant, Firefox, 6 min"),
                                 ("", 4, "Sextant, 6 min"), ("Firefox", 3.9, told)):
            with self.subTest(name=name, last=last):
                read = shows((10, screens.window(tabs, "one")),
                             (6 + last, screens.window(tabs, "two")), windows=fronts(
                                 ("Sextant", name, 6), ("Compass", name, last), begins=10))
                self.assertEqual(self.heads(read), [head])
        read = shows((3, screens.window(tabs, "one")), (12, screens.window(tabs, "two")),
                     windows=fronts(("", "", 12), begins=3))
        self.assertEqual(self.heads(read), [told], "the log has no name for its part")

    def test_the_bar_of_a_window_is_no_row_also_where_a_part_of_it_has_no_word(self):
        """A title from the screen goes without such parts, and one by the log keeps them."""
        found = self.told(seen(("Q3 | Orders of the year", "Table", 9, "a first row")))[0]
        self.assertEqual((found["head"], found["rows"]), (
            "Q3 | Orders of the year, Table, 9 min",
            ["  9 min  Q3 | Orders of the year, Table", "  = a first row"]))

    def test_the_moments_between_two_files_of_the_log_have_no_title_of_their_own(self):
        files = [window(5 * number + 0.15, 5 * number + 5, "offer.docx", "Word")
                 for number in range(8)]        # nine seconds are missing before each of them
        found = self.told(shows((40, screens.window("Notes", "one")), windows=files))[0]
        self.assertEqual(found["head"], "offer.docx, Word, 39 min")
        self.assertEqual(found["rows"], ["  39 min  offer.docx, Word", "  = Notes", "  = one"])

    def test_pictures_of_some_seconds_count_where_there_is_no_log(self):
        quick = [view for number in range(20)
                 for view in ((0.1, screens.window("Notes", f"{number}")),
                              (0.05, screens.window("Mail", f"{number}")))]
        self.assertEqual(self.heads(shows(*quick)), ["Notes"])


class LeftOut(screens.Stretches):
    """What the person has the recorder leave out. Nobody is told what was open."""

    def test_it_is_said_in_the_place_of_a_head_where_it_is_half_of_the_time(self):
        """The seconds of the window before it would stand for the whole of it otherwise."""
        one = titled(("Inbox", "Mail", 21), (None, "", 20), (NOTHING, "", 21))
        for parts, head, said in (((20, 41), None, True), ((1, 41), None, True),
                                  ((0, 41), "Inbox, Mail, 21 min", False),
                                  ((21, 61), None, True), ((21, 62), None, False),
                                  ((41, 62), None, False)):
            with self.subTest(parts=parts):
                [found] = self.told(one, parts=(parts,))
                self.assertEqual(found["head"], head)
                self.assertEqual("left_out" in found, said)

    def test_it_is_never_a_head(self):
        one = titled((None, "", 12), ("Inbox", "Mail", 10), ("offer.docx", "Word", 8))
        self.assertEqual(self.told(one, parts=((0, 30),))[0]["head"], "Inbox, Mail, 10 min")

    def test_of_a_meeting_nothing_is_said(self):
        one = titled((None, "", 40), meetings=[meeting(-5, 45)])
        [found] = digest.stretches({"computers": [one]}, [
            {"meeting": "m", "times": [["c_1", T0, T0 + 2400]]}], 0)
        self.assertNotIn("left_out", found)


class RowsByTheLog(screens.Stretches):
    """What the agent is given of a stretch."""

    def test_the_windows_come_first_with_their_minutes_and_then_the_screens(self):
        one = seen((*RULES, 7, "Returns are booked"), (*WIKI, 12, "Blocked stock"),
                   (*RULES, 1, "Damaged goods"))
        self.assertEqual(self.told(one)[0]["rows"], [
            "  12 min  Booking of returns - Wiki, Firefox",
            "  8 min  booking-rules.odt, LibreOffice Writer",
            "  = Returns are booked", "  + Blocked stock", "  + Damaged goods"])

    def test_without_words_the_windows_are_all_there_is(self):
        one = titled((*RULES, 7), (*WIKI, 12.4), (*SHEET, 0.4))
        self.assertEqual(self.told(one)[0]["rows"], [
            "  12 min  Booking of returns - Wiki, Firefox",
            "  7 min  booking-rules.odt, LibreOffice Writer"])

    def test_what_was_left_out_is_told_with_its_minutes_alone(self):
        one = titled((*RULES, 7), (None, "", 12), (*WIKI, 2))
        self.assertEqual(self.told(one)[0]["rows"], [
            "  12 min  something that is not recorded could be seen",
            "  7 min  booking-rules.odt, LibreOffice Writer",
            "  2 min  Booking of returns - Wiki, Firefox"])

    def test_the_title_of_a_window_is_no_row_of_the_screen(self):
        """It stands in its bar, with the name of the application or without it."""
        for bar in ("offer.docx - Word", "Offer.docx"):
            one = shows((10, screens.window(bar, "Dear reader")),
                        windows=[window(0, 10, "offer.docx - Word", "Microsoft Word")])
            with self.subTest(bar=bar):
                self.assertEqual(self.told(one)[0]["rows"],
                                 ["  10 min  offer.docx, Microsoft Word", "  = Dear reader"])

    def test_a_title_has_eighty_characters_and_the_application_stays_whole(self):
        [row, *_] = self.told(titled(("x" * 90, "Word", 9)))[0]["rows"]
        self.assertEqual(row, "  9 min  " + "x" * 71 + "..., Word")

    def test_two_titles_that_differ_in_a_number_are_two(self):
        one = titled(("Order 4711", "Shop", 7), ("Order 4712", "Shop", 6),
                     ("Song 3:21", "Player", 2), ("Song 4:21", "Player", 3))
        self.assertEqual(self.told(one)[0]["rows"], [
            "  7 min  Order 4711, Shop", "  6 min  Order 4712, Shop", "  5 min  Song 3:21, Player"])

    def test_the_time_that_the_log_does_not_have_keeps_the_titles_of_its_screens(self):
        read = shows((10, screens.window("Notes", "one")), (14, screens.window("Mail", "two")),
                     windows=[window(0, 10, "offer.docx", "Word")])
        self.assertEqual(self.told(read)[0]["rows"], [
            "  14 min  Mail", "  10 min  offer.docx, Word", "  = Notes", "  = one", "  + two"])


if __name__ == "__main__":
    unittest.main()
