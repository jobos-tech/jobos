"""What a day, several days and a piece of work went to (`jobos.server.work`), on the invented
Tuesday."""

import dataclasses
import unittest
from datetime import date, timedelta
from unittest import mock

from jobos.server import clock, text_search, work, work_cut
from jobos.server.refused import Refused
from jobos.server.store import StoreError
from tests import work_case
from tests.clock_case import CASES
from tests.test_clock import zone_file, zones
from tests.work_case import DAY, at
from tests.work_records_case import Tuesday

RULES, PLANNING, COUNT, PHOTOGRAPHS, UPDATE, MAIL = (title for title, _, _ in work_case.PIECES)
SENTENCES = {title: sentence for title, sentence, _ in work_case.PIECES}
MONDAY, SUNDAY = DAY - timedelta(days=1), DAY - timedelta(days=2)


class ADay(Tuesday):
    def test_a_day_without_a_name_is_what_the_cut_gives(self):
        shown = self.day()
        heads = [head or "Weekly planning" for head in work_case.heads()]
        self.assertEqual(shown["unnamed"], [
            {**one, "left": False, "head": head, "rows": []}
            for one, head in zip(work_case.cut()["stretches"], heads)])
        for key, value in {
                "day": "2026-03-10", "from": at("00:00"), "to": at("24:00"), "until": at("18:30"),
                "sums": {"work": 0, "no_work": 0, "unnamed": 379, "out": 0}, "pieces": [],
                "out": [], "small": [], "known": [], "open": [], "naming": False}.items():
            self.assertEqual(shown[key], value, key)
        # What lies inside of a stretch is among the gaps of that one.
        self.assertEqual(shown["aside"], [[at("11:40"), at("12:25"), "not_recorded", self.desk.id],
                                          [at("13:54"), at("14:10"), "still", self.desk.id]])
        self.assertEqual(shown["reading"], text_search.reading(
            self.store, "acme", self.settings, at("00:00"), at("24:00")))

    def test_the_names_of_a_day_with_their_hours(self):
        numbers = self.named()
        shown = self.day()
        self.assertEqual(shown["sums"], {"work": 370, "no_work": 0, "unnamed": 9, "out": 0})
        self.assertEqual([(one["id"], one["title"], one["minutes"]) for one in shown["pieces"]],
                         [(numbers[title], title, minutes) for title, minutes in (
                             (RULES, 170), (PLANNING, 35), (COUNT, 55), (PHOTOGRAPHS, 25),
                             (UPDATE, 67), (MAIL, 18))])
        rules = shown["pieces"][0]
        self.assertEqual({**rules, "stretches": self.spans(rules["stretches"])}, {
            "id": numbers[RULES], "title": RULES, "counts": True, "writer": "pass", "minutes": 170,
            "before": None,
            "sentences": [{"piece": numbers[RULES], "text": SENTENCES[RULES], "writer": "pass",
                           "at": at("09:02")}],
            "stretches": ["09:02 10:25 75 09:48 09:56 not_recorded", "11:00 11:40 40",
                          "14:10 15:05 55"]})
        self.assertEqual(rules["stretches"][0], {
            "from": at("09:02"), "to": at("10:25"), "minutes": 75, "clients": [self.desk.id],
            "times": work_case.times("09:02", "10:25"),
            "gaps": [[at("09:48"), at("09:56"), "not_recorded"]]})
        self.assertEqual([one["head"] for one in shown["unnamed"]], ["Mail - user@example.com"])
        self.assertEqual(self.spans(shown["aside"]),
                         ["11:40 12:25 not_recorded", "13:54 14:10 still"])

    def test_the_sum_of_the_rows_is_the_sum_of_the_day(self):
        """With a piece, one that is no work, time that was taken out, time that the pass left out,
        and time without a row."""
        self.piece(RULES, "09:02 10:25", "14:10 15:05")
        self.piece("News and private mail", "11:00 11:20", counts=0)
        self.timed(None, "12:25 13:20", writer="person")
        self.timed(None, "13:45 13:54")
        shown = self.day()
        self.assertEqual(shown["sums"], {"work": 130, "no_work": 20, "unnamed": 174, "out": 55})
        self.assertEqual(sum(shown["sums"].values()), 379)
        for name, lists in (("work", [piece["stretches"] for piece in shown["pieces"]
                                      if piece["counts"]]),
                            ("no_work", [piece["stretches"] for piece in shown["pieces"]
                                         if not piece["counts"]]),
                            ("unnamed", [shown["unnamed"]]), ("out", [shown["out"]])):
            self.assertEqual(sum(one["minutes"] for those in lists for one in those),
                             shown["sums"][name], name)
        rows = [(one["until"] - one["start"]) // 60 for one in self.held("work_times")]
        self.assertEqual(sum(rows), 379 - sum(one["minutes"] for one in shown["unnamed"]
                                              if not one["left"]))

    def test_joined_pieces_are_one_with_the_sentences_of_both(self):
        numbers = self.named()
        self.join(numbers[PHOTOGRAPHS], numbers[COUNT])
        shown = {one["title"]: one for one in self.day()["pieces"]}
        self.assertNotIn(PHOTOGRAPHS, shown)
        self.assertEqual(self.spans(shown[COUNT]["stretches"]), ["12:25 13:45 80"])
        self.assertEqual([(one["piece"], one["text"]) for one in shown[COUNT]["sentences"]],
                         [(numbers[COUNT], SENTENCES[COUNT]),
                          (numbers[PHOTOGRAPHS], SENTENCES[PHOTOGRAPHS])])

    def test_whether_joined_time_is_work_is_said_by_the_piece_to_which_it_counts(self):
        numbers = self.named()
        with self.store.transaction() as db:
            db.execute("UPDATE work SET counts = 0 WHERE title = ?", (PHOTOGRAPHS,))
        self.assertEqual(self.day()["sums"]["no_work"], 25)
        self.join(numbers[PHOTOGRAPHS], numbers[COUNT])
        self.assertEqual(self.day()["sums"], {"work": 370, "no_work": 0, "unnamed": 9, "out": 0})

    def test_a_piece_goes_on_from_the_last_earlier_day_with_time_of_it(self):
        count = self.piece(COUNT, "-3 09:00 10:00", "-2 09:00 10:00", "12:25 13:20")
        photographs = self.piece(PHOTOGRAPHS, "-1 23:50 24:00", "13:20 13:45")
        self.piece(MAIL, "16:12 16:30")
        self.assertEqual([one["before"] for one in self.day()["pieces"]],
                         [str(SUNDAY), str(MONDAY), None])
        self.join(photographs, count)
        self.assertEqual([one["before"] for one in self.day()["pieces"]], [str(MONDAY), None])

    def test_time_of_another_piece_and_time_without_a_name_part_two_stretches(self):
        self.piece(RULES, "09:02 09:10", "09:12 09:20", "09:25 09:30", "09:56 10:00")
        self.piece(MAIL, "09:10 09:12")
        self.assertEqual(self.spans(self.day()["pieces"][0]["stretches"]),
                         ["09:02 09:10 8", "09:12 09:20 8", "09:25 09:30 5", "09:56 10:00 4"])

    def test_a_gap_of_a_quarter_of_an_hour_parts_two_stretches_and_a_shorter_one_does_not(self):
        """Nothing changed on the screen from 13:54 to 14:10. Whoever counts a part of that leaves a
        gap of the rest."""
        self.piece(RULES, "13:45 13:54", "14:10 15:05")
        self.assertEqual(self.spans(self.day()["pieces"][0]["stretches"]),
                         ["13:45 13:54 9", "14:10 15:05 55"])
        with self.store.transaction() as db:
            db.execute("INSERT INTO work_times VALUES ('acme', ?, ?, ?, 1, 'person', NULL, 0)",
                       (at("13:54"), at("13:55"), self.desk.id))
        self.assertEqual(self.spans(self.day()["pieces"][0]["stretches"]),
                         ["13:45 13:55 10", "14:10 15:05 55"])
        with self.store.transaction() as db:
            db.execute("UPDATE work_times SET until = ? WHERE start = ?",
                       (at("13:56"), at("13:54")))
        shown = self.day()
        self.assertEqual(self.spans(shown["pieces"][0]["stretches"]),
                         ["13:45 15:05 66 13:56 14:10 still"])
        self.assertEqual(self.spans(shown["aside"]), ["11:40 12:25 not_recorded"])

    def test_what_the_pass_left_out_stands_under_what_has_no_name(self):
        """As the two stretches of which it was told, and not as one because they touch."""
        self.piece(COUNT, "12:25 13:20")
        self.timed(None, "10:09 10:25", "10:25 11:00", "13:20 13:45")
        shown = self.day()
        self.assertEqual([(self.spans([one]), one["head"], one["meeting"], one["words"])
                          for one in shown["unnamed"] if one["left"]], [
            (["10:09 10:25 16"], work_case.heads()[1], None, "read"),
            (["10:25 11:00 35"], "Weekly planning", work_case.MEETING, "read"),
            (["13:20 13:45 25"], work_case.heads()[5], None, "read")])
        begins = [one["from"] for one in shown["unnamed"]]
        self.assertEqual(begins, sorted(begins))
        self.assertEqual(shown["sums"]["unnamed"], 379 - 55)

    def test_what_somebody_took_out_is_listed_with_what_it_was(self):
        rules = self.piece(RULES, "09:02 09:48")
        self.timed(None, "09:56 10:09", "10:25 11:00", writer="person", was=rules)
        self.timed(None, "16:12 16:30", writer="chat")
        shown = self.day()
        self.assertEqual([(self.spans([one]), one["head"]) for one in shown["out"]], [
            (["09:56 10:09 13"], work_case.heads()[0]), (["10:25 11:00 35"], "Weekly planning"),
            (["16:12 16:30 18"], work_case.heads()[10])])
        self.assertEqual(shown["sums"]["out"], 66)
        self.assertNotIn(at("16:12"), [one["from"] for one in shown["unnamed"]])

    def test_a_meeting_without_a_record_has_no_head(self):
        with self.store.transaction() as db:
            db.execute("DELETE FROM notes")
        [meeting] = [one for one in self.day()["unnamed"] if one["meeting"]]
        self.assertIsNone(meeting["head"])

    def test_the_rows_of_the_screens_come_when_they_are_asked_for(self):
        with mock.patch.object(work.digest, "stretches", wraps=work.digest.stretches) as told:
            shown = self.day(words=12000)
        self.assertEqual([call.args[2] for call in told.call_args_list], [12000, 0])
        self.assertTrue(all(one["rows"] for one in shown["unnamed"] if not one["meeting"]))

    def test_by_the_log_a_stretch_is_told_by_the_windows_that_were_in_front(self):
        self.log_windows("09:00", "10:20")
        first, second, *_ = self.day(words=12000)["unnamed"]
        self.assertEqual(first["head"], "booking-rules.md, Editor, 29 min")
        self.assertEqual(first["rows"][:3], [
            "  29 min  booking-rules.md, Editor", "  18 min  Stock booking rules, Wiki",
            "  12 min  Re: Returns from last week, Mail"])
        self.assertTrue(first["rows"][3].startswith("  + "), "what came on the screens")
        self.assertEqual(second["head"], "Pull request 118: Exception for damaged goods, Browser, "
                                         "6 min", "of sixteen minutes the log has eleven")
        self.assertEqual([one["head"] for one in self.day()["unnamed"][3:]],
                         work_case.heads()[3:], "the log has nothing of the rest")

    def test_a_look_at_jobos_own_page_names_no_time_in_which_something_else_was_done(self):
        name, page = self.store.job("acme")["name"], work_case.WINDOWS["rules"]
        for title, head in (
                (f"JobOS: {name}, Work - Firefox", "Stock booking rules, Wiki, 18 min"),
                ("JobOS: nobody, Work - Firefox", "JobOS: nobody, Work, Firefox, 29 min")):
            with self.subTest(title), \
                    mock.patch.dict(work_case.WINDOWS, {"rules": (title, *page[1:])}):
                self.log_windows("09:00", "10:20")
                self.assertEqual(self.day()["unnamed"][0]["head"], head)

    def test_the_last_moment_of_which_the_day_can_know(self):
        for now, until in ((at("11:00") + 0.7, at("11:00")), (at("24:00") + 5, at("24:00")),
                           (at("00:00") - 5, at("00:00"))):
            self.now = now
            self.assertEqual(self.day()["until"], until)

    def test_a_row_that_goes_over_midnight_counts_on_both_days(self):
        """So it does after the job got another time zone."""
        self.piece(RULES, "-1 23:40 24:10")
        shown, before = self.day(), self.day(MONDAY)
        self.assertEqual([(one["minutes"], self.spans(one["stretches"]), one["before"])
                          for one in (*before["pieces"], *shown["pieces"])],
                         [(20, ["-1:40 00:00 20"], None), (10, ["00:00 00:10 10"], str(MONDAY))])
        self.assertEqual(shown["sums"]["work"], 10)

    def test_no_day_is_asked_for_that_no_recording_can_be_of(self):
        self.assertEqual(self.day(date(1971, 1, 1))["pieces"], [])
        for day in (date(1970, 12, 31), date.min, date.max):
            with self.subTest(day=day), self.assertRaises(Refused) as refused:
                self.day(day)
            self.assertEqual((refused.exception.status, refused.exception.code),
                             (400, "bad_query"))

    def test_a_job_that_is_not_there(self):
        for ask in (lambda: self.store.work.day("globex", DAY, self.by, {}, self.now),
                    lambda: self.store.work.hours("globex", DAY, DAY, self.by, {}, self.now),
                    lambda: self.store.work.piece("globex", "1", self.by, {}, self.now)):
            with self.assertRaises(StoreError) as refused:
                ask()
            self.assertEqual(refused.exception.code, "no_job")

    def test_the_names_of_another_job_are_not_told(self):
        self.store.add_job("globex")
        self.piece(RULES, "09:02 10:25", job="globex")
        shown = self.day()
        self.assertEqual((shown["pieces"], shown["known"]), ([], []))
        self.assertEqual(shown["sums"]["unnamed"], 379)


class TwoComputers(Tuesday):
    SECOND = True

    def test_a_stretch_names_the_computers_that_spoke_for_it(self):
        self.piece(UPDATE, "15:05 15:10", "15:10 15:35", "15:35 15:50", "15:50 16:12")
        [stretch] = self.day()["pieces"][0]["stretches"]
        self.assertEqual(stretch["clients"], [self.desk.id, self.rack.id])
        self.assertEqual(stretch["times"], work_case.times("15:05", "16:12", True))
        self.assertEqual(len(stretch["times"]), 3)

    def test_what_was_left_out_of_two_computers_is_one_stretch(self):
        self.timed(None, "15:05 15:48")
        [left] = [one for one in self.day()["unnamed"] if one["left"]]
        self.assertEqual((self.spans([left]), left["clients"]),
                         (["15:05 15:48 43"], [self.desk.id, self.rack.id]))


class KnownPieces(Tuesday):
    """The pieces that the day can go on with, and what the person corrected about them."""

    def known(self) -> dict:
        """As somebody is given them who is about to give names."""
        return {one["title"]: one for one in self.day(words=12000)["known"]}

    def test_what_is_told_of_a_piece(self):
        rules = self.piece(RULES, "-1 13:20 15:00", "09:02 10:25", writer="person", was="Rules")
        self.assertEqual(self.day()["known"], [
            {"id": rules, "title": RULES, "was": "Rules", "last": str(DAY), "minutes": 175,
             "counts": True, "writer": "person", "joined": [], "out": []}])

    def test_the_last_one_comes_first(self):
        self.piece(RULES, "-1 13:20 15:00", "09:02 10:25")
        self.piece(COUNT, "-5 09:00 10:00")
        self.piece(MAIL, "-1 16:00 16:10")
        self.assertEqual(list(self.known()), [RULES, MAIL, COUNT])

    def test_a_day_that_has_a_name_everywhere_has_them_too(self):
        """They are the pieces that somebody can join one to."""
        self.piece(RULES, "09:02 16:30")
        shown = self.day()
        self.assertEqual(shown["sums"]["unnamed"], 0)
        self.assertEqual([one["title"] for one in shown["known"]], [RULES])

    def test_those_of_the_last_thirty_days_and_thirty_at_the_most(self):
        self.piece("Stock report for February", "-30 09:00 10:00")
        self.piece("Stock report for January", "-31 09:00 10:00")
        self.assertEqual(list(self.known()), ["Stock report for February"])
        for number in range(30):
            self.piece(f"Request {number}", f"-1 {8 + number // 6:02}:{number % 6}0 "
                                            f"{8 + number // 6:02}:{number % 6}5")
        self.assertEqual(list(self.known()), [f"Request {number}" for number in range(29, -1, -1)])

    def test_a_past_day_goes_on_with_what_was_worked_on_since(self):
        self.piece(RULES, "09:02 10:25")
        self.assertEqual([one["last"] for one in self.day(DAY - timedelta(days=40))["known"]],
                         [str(DAY)])

    def test_what_was_joined_to_a_piece_and_what_is_no_work(self):
        count = self.piece(COUNT, "12:25 13:20")
        photographs = self.piece(PHOTOGRAPHS, "13:20 13:45", was="Pictures")
        labels = self.piece("Labels of the shelves", "-1 09:00 09:30")
        self.join(labels, photographs)
        self.join(photographs, count)
        self.piece("News and private mail", "11:00 11:20", counts=0)
        known = self.known()
        self.assertEqual(list(known), [COUNT, "News and private mail"])
        self.assertEqual((known[COUNT]["joined"], known[COUNT]["minutes"], known[COUNT]["last"]),
                         ([PHOTOGRAPHS, "Labels of the shelves"], 110, str(DAY)))
        self.assertEqual([one["counts"] for one in known.values()], [True, False])

    def test_what_was_taken_out_of_a_piece_is_told_by_what_stood_on_the_screen(self):
        rules = self.piece(RULES, "09:02 09:48")
        count = self.piece(COUNT, "12:25 13:20")
        self.timed(None, "10:25 11:00", writer="person", was=count)
        self.now += 60
        self.timed(None, "10:09 10:25", "14:10 15:05", writer="person", was=rules)
        self.now += 60
        self.timed(count, "13:20 13:45", writer="person", was=rules)
        known = self.known()
        heads = work_case.heads()
        self.assertEqual(known[RULES]["out"], [heads[5], heads[1], heads[7]])
        self.assertEqual(known[COUNT]["out"], ["Weekly planning"])

    def test_what_was_taken_out_at_once_is_told_as_one(self):
        """Of a stretch with a gap both parts are gone at once, and the longer one names it."""
        rules = self.piece(RULES, "14:10 15:05")
        self.timed(None, "09:30 09:48", "09:56 10:25", writer="person", was=rules)
        with mock.patch.object(work.Work, "_head", autospec=True, return_value="") as head:
            self.known()
        self.assertEqual([call.args[2] for call in head.call_args_list],
                         [work_case.times("09:30", "10:25")])

    def test_three_at_the_most_and_the_newest(self):
        rules = self.piece(RULES, "09:02 09:48")
        for number, span in enumerate(("10:09 10:25", "12:25 13:20", "13:20 13:45", "13:45 13:54")):
            self.now += 60
            self.timed(None, span, writer="person", was=rules)
        heads = work_case.heads()
        self.assertEqual(self.known()[RULES]["out"], [heads[6], heads[5], heads[4]])

    def test_nothing_is_said_of_what_came_back_and_of_what_has_no_words(self):
        rules = self.piece(RULES, "09:02 09:48")
        mail = self.piece(MAIL, "16:12 16:30")
        self.join(mail, rules)
        self.timed(mail, "13:45 13:54", writer="person", was=rules)     # which is one of the two
        self.timed(None, "-1 09:00 09:20", writer="person", was=rules)  # of which nothing is there
        self.timed(None, "13:20 13:45", writer="person", was=rules + 40)
        self.assertEqual(self.known()[RULES]["out"], [])

    def test_whoever_asks_for_no_words_is_not_told_what_was_taken_out(self):
        """It takes as long as a day for each piece."""
        rules = self.piece(RULES, "09:02 09:48")
        self.timed(None, "13:45 13:54", writer="person", was=rules)
        [known] = self.day()["known"]
        self.assertEqual((known["title"], known["out"]), (RULES, []))

    def test_a_head_is_told_once(self):
        rules = self.piece(RULES, "09:02 09:48")
        for span in ("12:25 12:50", "12:50 13:20"):
            self.now += 60
            self.timed(None, span, writer="person", was=rules)
        self.assertEqual(self.known()[RULES]["out"], [work_case.heads()[4]])


class OpenDays(Tuesday):
    """Earlier days that still have something to name. The Tuesday is the earlier day here, and the
    later one has the time without a name that such a question comes from."""

    def setUp(self):
        super().setUp()
        self.today = DAY + timedelta(days=1)
        self.now += 86400
        cut = work_cut.cut

        def also(asked, *more):
            if asked["start"] < at("24:00"):
                return cut(asked, *more)
            return {"stretches": [], "small": [[at("33:00"), at("33:04"), self.desk.id]],
                    "aside": []}
        self.enterContext(mock.patch.object(work_cut, "cut", also))

    def open(self, day=None) -> list[dict]:
        return self.day(day or self.today, words=12000)["open"]

    def test_a_day_before_this_one_is_named_with_its_minutes(self):
        self.assertEqual(self.open(), [{"day": str(DAY), "minutes": 379}])
        self.piece(RULES, "09:02 11:40", "12:25 13:45")
        self.timed(None, "14:10 15:05")
        self.assertEqual(self.open(), [{"day": str(DAY), "minutes": 379 - 230 - 55}])

    def test_a_day_with_less_than_a_quarter_of_an_hour_is_not_named(self):
        self.piece(RULES, "09:02 16:15")
        self.assertEqual(self.open(), [{"day": str(DAY), "minutes": 15}])
        with self.store.transaction() as db:
            db.execute("UPDATE work_times SET until = until + 60 WHERE until = ?", (at("16:15"),))
        self.assertEqual(self.open(), [])

    def test_time_without_words_cannot_be_named(self):
        cut = work_cut.cut
        for words, minutes in (("in_part", 379), ("unread", 0), ("failed", 0), ("none", 0)):
            def told(asked, *more):
                made = cut(asked, *more)
                return {**made, "stretches": [{**one, "words": words}
                                              for one in made["stretches"]]}
            with self.subTest(words=words), mock.patch.object(work_cut, "cut", told):
                self.assertEqual([one["minutes"] for one in self.open()], [minutes] * bool(minutes))

    def test_where_nothing_reads_the_words_time_is_named_by_its_windows(self):
        """The daily pass has named the day until a quarter past four, and work went on. The break
        from 13:54 to 14:10 has no name either."""
        self.piece(RULES, "09:02 16:12")
        with self.store.transaction() as db:
            db.execute("DELETE FROM screen_text")
        self.assertNotIn("waits", self.asked()["computers"][0], "it is said beside the windows")
        self.there = False
        self.assertEqual(self.open(), [], "nobody knows anything of that time")
        self.log_windows()
        offered = [{"day": str(DAY), "minutes": 16 + 18}]
        self.assertEqual(self.open(), offered)

        self.there = True
        self.assertEqual(self.open(), [], "its words are still to come")
        self.settings["screen_text"] = {"back_days": 1}
        self.assertEqual(self.open(), offered, "a recording that old is not read any more")
        self.settings["screen_text"] = {"skip_computers": ["desk"]}
        self.assertEqual(self.open(), offered, "that computer is not read")

    def test_seven_days_are_looked_through(self):
        self.assertEqual(len(self.open(DAY + timedelta(days=7))), 1)
        self.assertEqual(self.open(DAY + timedelta(days=8)), [])

    def test_a_day_that_has_nothing_to_name_tells_of_the_earlier_ones_too(self):
        """Neither one without any time nor one that has a name everywhere hides them."""
        cut = work_cut.cut

        def bare(asked, *more):
            return cut(asked, *more) if asked["start"] < at("24:00") else {
                "stretches": [], "small": [], "aside": []}

        with mock.patch.object(work_cut, "cut", bare):
            for minutes in (0, 10):
                if minutes:
                    self.piece(RULES, "33:00 33:10")
                with self.subTest(minutes=minutes):
                    self.assertEqual(self.day(self.today)["sums"], {
                        "work": minutes, "no_work": 0, "unnamed": 0, "out": 0})
                    self.assertEqual(self.open(), [{"day": str(DAY), "minutes": 379}])

    def test_only_who_asks_for_words_is_told_of_them(self):
        """They are for whoever gives names, and each takes as long as the day itself."""
        with mock.patch.object(work_cut, "cut", wraps=work_cut.cut) as cut:
            self.assertEqual(self.day(self.today)["open"], [])
            self.assertEqual(cut.call_count, 1)

    def test_a_day_on_which_everything_has_a_name_is_not_cut(self):
        self.piece(RULES, "09:02 11:40", "12:25 13:40")
        self.timed(None, "13:45 13:54", "14:10 16:30")
        with self.store.transaction() as db:        # the quarter of an hour on a still screen too
            db.execute("INSERT INTO work_times VALUES ('acme', ?, ?, ?, 1, 'person', NULL, 0)",
                       (at("13:54"), at("14:10"), self.desk.id))
        with mock.patch.object(work_cut, "cut", wraps=work_cut.cut) as cut:
            self.assertEqual(self.open(), [])
        self.assertEqual(cut.call_count, 1)


class Hours(Tuesday):
    def hours(self, first=SUNDAY, last=DAY) -> dict:
        return self.store.work.hours("acme", first, last, self.by, self.settings, self.now)

    def test_the_hours_of_several_days(self):
        rules = self.piece(RULES, "-1 13:20 15:00", "09:02 10:25")
        self.sentence(rules, "Collected how returns are booked.", "-1 13:20 15:00")
        self.sentence(rules, SENTENCES[RULES], "09:02 10:25")
        self.assertEqual(self.hours(), {
            "days": [str(SUNDAY), str(MONDAY), str(DAY)],
            "pieces": [{"id": rules, "title": RULES, "counts": True, "minutes": [0, 100, 75],
                        "sum": 175, "sentences": [
                            [], [{"piece": rules, "text": "Collected how returns are booked.",
                                  "writer": "pass", "at": at("13:20") - 86400}],
                            [{"piece": rules, "text": SENTENCES[RULES], "writer": "pass",
                              "at": at("09:02")}]]}],
            "work": [0, 100, 75], "no_work": [0, 0, 0], "unnamed": [0, 0, 304],
            "out": [0, 0, 0]})

    def test_they_are_the_sums_of_the_days(self):
        self.named()
        self.piece("News and private mail", "-1 09:00 09:30", counts=0)
        self.timed(None, "-1 10:00 10:07", writer="person")
        self.timed(None, "13:45 13:50")
        hours = self.hours()
        for name in ("work", "no_work", "unnamed", "out"):
            self.assertEqual(hours[name], [self.day(day)["sums"][name]
                                           for day in (SUNDAY, MONDAY, DAY)], name)
        self.assertEqual(hours["unnamed"], [0, 0, 9])

    def test_the_one_with_the_most_time_comes_first_and_what_is_no_work_last(self):
        count = self.piece(COUNT, "12:25 13:20")
        self.piece("News and private mail", "-1 09:00 12:30", counts=0)
        self.piece(RULES, "-1 13:20 15:00", "09:02 09:12")
        self.join(self.piece(PHOTOGRAPHS, "-1 16:00 17:00"), count)
        self.assertEqual([(one["title"], one["sum"]) for one in self.hours()["pieces"]],
                         [(COUNT, 115), (RULES, 110), ("News and private mail", 210)])

    def test_a_piece_without_time_on_these_days_is_not_among_them(self):
        self.piece(RULES, "-3 09:00 10:00")
        self.assertEqual(self.hours()["pieces"], [])
        self.assertEqual(self.hours(DAY - timedelta(days=3))["pieces"][0]["sum"], 60)

    def test_thirty_one_days_at_the_most_and_the_first_before_the_last(self):
        self.assertEqual(len(self.hours(DAY - timedelta(days=30))["days"]), 31)
        for first, last, sentence in (
                (DAY - timedelta(days=31), DAY,
                 "the hours of 31 days at the most are given at once"),
                (DAY, MONDAY, "the last day is before the first")):
            with self.assertRaises(Refused) as refused:
                self.hours(first, last)
            self.assertEqual((refused.exception.status, refused.exception.code,
                              str(refused.exception)), (400, "bad_query", sentence))


class APiece(Tuesday):
    def test_a_piece_with_its_days_and_where_it_was_left(self):
        rules = self.piece(RULES, "-1 13:20 15:00", "09:02 10:25", "14:10 15:05", was="Rules")
        self.sentence(rules, "Collected how returns are booked.", "-1 13:20 15:00")
        self.sentence(rules, SENTENCES[RULES], "09:02 10:25", "14:10 15:05")
        shown = self.one(rules)
        first, second = [{**day, "stretches": self.spans(day["stretches"])}
                         for day in shown["piece"].pop("days")]
        self.assertEqual(shown["piece"], {
            "id": rules, "title": RULES, "was": "Rules", "counts": True, "writer": "pass",
            "minutes": 230, "joined": []})
        self.assertEqual(first, {
            "day": str(DAY), "minutes": 130,
            "sentences": [{"piece": rules, "text": SENTENCES[RULES], "writer": "pass",
                           "at": at("09:02")}],
            "stretches": ["09:02 10:25 75 09:48 09:56 not_recorded", "14:10 15:05 55"]})
        self.assertEqual((second["day"], second["minutes"], len(second["stretches"])),
                         (str(MONDAY), 100, 1))
        self.assertEqual(shown["stopped"], {
            "from": at("14:10"), "to": at("15:05"), "minutes": 55, "clients": [self.desk.id],
            "times": work_case.times("14:10", "15:05"), "gaps": [], "at": at("15:04"),
            "client": self.desk.id, "head": work_case.heads()[7], "sentence": SENTENCES[RULES],
            "film": "kept"})
        self.assertEqual(shown["others"], [])

    def test_a_joined_piece_is_found_as_the_one_to_which_it_counts(self):
        count = self.piece(COUNT, "12:25 13:20")
        photographs = self.piece(PHOTOGRAPHS, "13:20 13:45", was="Pictures of aisles")
        self.join(photographs, count)
        self.sentence(count, SENTENCES[COUNT], "12:25 13:20")
        self.sentence(photographs, SENTENCES[PHOTOGRAPHS], "13:20 13:45")
        for of in (photographs, count, "photographs SHELVES", "pictures", "by aisle"):
            shown = self.one(of)
            self.assertEqual((shown["piece"]["id"], shown["piece"]["joined"]),
                             (count, [{"id": photographs, "title": PHOTOGRAPHS}]), of)
        self.assertEqual([one["piece"] for one in shown["piece"]["days"][0]["sentences"]],
                         [count, photographs])
        self.assertEqual((shown["stopped"]["sentence"], self.spans([shown["stopped"]])),
                         (SENTENCES[PHOTOGRAPHS], ["12:25 13:45 80"]))

    def test_words_are_looked_for_in_the_titles_first_and_then_in_the_sentences(self):
        numbers = self.named()
        for of, title in (("booking rules", RULES), ("RETURNS booking", RULES),
                          ("shelves", None), ("ledger", COUNT), ("nightly import", UPDATE),
                          ("the of", None), ("rules shelves", None), ("harbour", None),
                          ("booking harbour", None)):
            shown = self.one(of)
            self.assertEqual(shown["piece"] and shown["piece"]["id"], title and numbers[title], of)

    def test_words_that_fit_several_name_ten_the_last_first(self):
        numbers = self.named()
        self.assertEqual(self.one("shelves"), {"piece": None, "stopped": None, "others": [
            {"id": numbers[title], "title": title, "last": str(DAY)}
            for title in (PHOTOGRAPHS, COUNT)]})
        for number in range(11):
            self.piece(f"Order {number}", f"-{number + 1} 09:00 09:10")
        others = self.one("order")["others"]
        self.assertEqual([(one["title"], one["last"]) for one in others],
                         [(f"Order {number}", str(DAY - timedelta(days=number + 1)))
                          for number in range(10)])

    def test_words_that_fit_none_are_no_error(self):
        self.named()
        self.assertEqual(self.one("harbour"), {"piece": None, "stopped": None, "others": []})
        # Of so many digits no number is, and Python makes none of some thousand.
        self.assertEqual(self.one("9" * 5000)["others"], [])

    def test_a_number_of_none_and_a_question_without_a_word(self):
        numbers = self.named()
        for of, status, code in ((str(max(numbers.values()) + 1), 404, "no_piece"),
                                 ("9" * 18, 404, "no_piece"), (" ", 400, "bad_query")):
            with self.subTest(of=of), self.assertRaises(Refused) as refused:
                self.one(of)
            self.assertEqual((refused.exception.status, refused.exception.code), (status, code))
        self.assertEqual(self.one(f" {numbers[MAIL]} ")["piece"]["title"], MAIL)

    def test_the_newest_thirty_one_days_and_all_minutes(self):
        self.piece(MAIL, *(f"-{number} 09:00 09:10" for number in range(1, 34)))
        shown = self.one("mail")["piece"]
        self.assertEqual([day["day"] for day in shown["days"]],
                         [str(DAY - timedelta(days=number)) for number in range(1, 32)])
        self.assertEqual(shown["minutes"], 330)

    def test_the_last_stretch_of_a_meeting_has_the_title_of_its_record(self):
        planning = self.piece("Weekly round", "10:25 11:00")
        self.assertEqual(self.one(planning)["stopped"]["head"], "Weekly planning")

    def test_by_the_log_it_is_the_window_that_was_there(self):
        rules = self.piece(RULES, "14:10 15:05")
        self.log_windows()
        self.assertEqual(self.one(rules)["stopped"]["head"], "booking-rules.md, Editor, 20 min")

    def test_the_film_that_is_no_longer_kept(self):
        rules = self.piece(RULES, "14:10 15:05")
        with self.store.transaction() as db:
            db.execute("UPDATE segments SET pruned_at = 1 WHERE start <= ? AND track = 'v'",
                       (at("15:03"),))
        self.assertEqual(self.one(rules)["stopped"]["film"], "not_kept")
        # Of time without a recording there is no picture either.
        self.piece(MAIL, "-1 09:00 09:10")
        stopped = self.one("mail")["stopped"]
        self.assertEqual((stopped["film"], stopped["head"], stopped["sentence"]),
                         ("not_kept", None, None))

    def test_only_the_time_around_a_gap_is_asked_for(self):
        """And ten minutes more on each side, by which a still time is known for one."""
        rules = self.piece(RULES, "09:02 09:47", "09:57 10:25", "14:10 15:05",
                           "-1 13:20 14:00", "-1 14:20 15:00")
        with mock.patch.object(work_cut, "cut", wraps=work_cut.cut) as cut:
            self.one(rules)
        self.assertEqual([(work_case.shown(call.args[0]["start"]),
                           work_case.shown(call.args[0]["end"])) for call in cut.call_args_list],
                         [("09:37", "10:07")])

    def test_a_gap_beside_a_short_row_is_judged_as_in_the_whole_day(self):
        """A person counted two minutes of the still time from 13:54 to 14:10."""
        rules = self.piece(RULES, "09:02 09:10")
        with self.store.transaction() as db:
            for first, last in (("13:56", "13:57"), ("14:07", "14:08")):
                db.execute("INSERT INTO work_times VALUES ('acme', ?, ?, ?, ?, 'person', NULL, 0)",
                           (at(first), at(last), self.desk.id, rules))
        [day] = self.one(rules)["piece"]["days"]
        self.assertEqual(day["stretches"], self.day()["pieces"][0]["stretches"])
        self.assertEqual(self.spans(day["stretches"]),
                         ["09:02 09:10 8", "13:56 14:08 2 13:57 14:07 still"])


class TheDaysOfRows(unittest.TestCase):
    """On the made-up clocks that are put forward and back, also over midnight."""

    def test_each_part_of_a_row_is_on_the_day_that_has_its_minutes(self):
        for case in CASES:
            if case.change is None:
                continue
            with self.subTest(case=case.name), zones({"Region/City": zone_file(case)}):
                by = clock.by_zone("acme", "Region/City")
                first, last = (case.change // 60 * 60 + days * 86400 for days in (-2, 2))
                # A short row can begin where the clock shows the evening for the second time.
                for start, until in ((first, last), *((one, one + 600)
                                                      for one in range(first, last, 600))):
                    found = work._by_day([{"start": start, "until": until}], by)
                    self.assertEqual(sum(work._minutes(its) for its in found.values()),
                                     (until - start) // 60)
                    self.assertEqual(list(found), sorted(found))
                    for day, its in found.items():
                        begins, ends = by.day(day)
                        self.assertTrue(all(begins <= row["start"] < row["until"] <= ends
                                            for row in its), day)


if __name__ == "__main__":
    unittest.main()
