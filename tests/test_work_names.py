"""Who may give the time of a day its names, who may put it elsewhere, and what is refused
(`jobos.server.work_names.name` and `put`)."""

import json
import random
import unittest
from unittest import mock

from jobos import ring
from jobos.server import clock, text_search, work_names
from jobos.server.refused import Refused
from tests import work_case
from tests.work_case import DESK, RACK
from tests.work_records_case import Tuesday

RULES, PLANNING, COUNT, PHOTOGRAPHS, UPDATE, MAIL = (title for title, *_ in work_case.PIECES)
WROTE, *_ = (sentence for _, sentence, _ in work_case.PIECES)


class NameCase(Tuesday):
    """The invented Tuesday, whose names nobody has given yet. The daily pass may name them."""

    def setUp(self):
        super().setUp()
        self.switch(True)

    def switch(self, on: bool) -> None:
        self.store.job_settings.change("acme", {"name_work": on}, "command")

    def entry(self, *spans: str, **more) -> dict:
        return {"times": self.times(*spans), **more}

    def name(self, *entries, writer: str = "pass", left: tuple = (), day=work_case.DAY) -> list:
        """Give names, as the tool of an agent does. What became of each entry."""
        return work_names.name(self.store, "acme", writer, day, list(entries), self.times(*left),
                               self.by, self.settings, self.now, "program")

    def put(self, *spans: str, writer: str = "person", **where) -> int | None:
        """Put time elsewhere, as the page and the command do. The piece that has it then."""
        return self.moved(*spans, writer=writer, **where)[0]

    def moved(self, *spans: str, writer: str = "person", **where) -> tuple[int | None, list[dict]]:
        """The same, with what other pieces lost by it."""
        times = [tuple(work_case.at(one) for one in span.split()) for span in spans]
        return work_names.put(self.store, "acme", writer, times, self.by, self.settings, self.now,
                              "command", **where)

    def rows(self) -> list[tuple]:
        """The time that has a row: from when to when, the title of its piece, and who wrote it."""
        titles = self.titles()
        return [(work_case.shown(row["start"]), work_case.shown(row["until"]),
                 titles.get(row["work"]), row["writer"])
                for row in sorted(self.held("work_times"), key=lambda row: row["start"])]

    def names(self) -> list[list[dict]]:
        """All that the records hold of the names."""
        return [self.held(table) for table in ("work", "work_times", "work_sentences")]

    def known(self, ask) -> tuple[str, int]:
        """What a person is told of a title that another piece has, and which piece that is."""
        with self.assertRaises(Refused) as refused:
            ask()
        self.assertEqual((refused.exception.status, refused.exception.code), (409, "title_known"))
        return str(refused.exception), refused.exception.more["piece"]

    def refusal(self, answer) -> tuple[str, str]:
        """The word and the sentence with which one entry was refused, which left all as it was."""
        [one] = answer
        self.assertEqual(sorted(one), ["message", "refused"])
        return one["refused"], one["message"]

    def refused(self, ask) -> tuple[int, str, str]:
        """The status, the word and the sentence with which a request is refused as a whole. It
        leaves all as it was."""
        before = self.names()
        with self.assertRaises(Refused) as refused:
            ask()
        self.assertEqual(self.names(), before)
        return refused.exception.status, refused.exception.code, str(refused.exception)


class WhoMay(NameCase):
    def test_a_run_that_nobody_knows_writes_nothing(self):
        said = (403, "unattended",
                "JobOS takes names from the person, from a chat and from its own daily pass. This "
                "run is none of these, or Hermes did not say what it is, so nothing was written")
        self.assertEqual(self.refused(lambda: self.name(self.entry("09:02 09:48", title=RULES),
                                                        writer="unattended")), said)
        self.assertEqual(self.refused(lambda: self.put("09:02 09:48", title=RULES,
                                                       writer="unattended")), said)

    def test_the_daily_pass_names_only_while_that_is_set(self):
        self.switch(False)
        self.assertEqual(
            self.refused(lambda: self.name(self.entry("09:02 09:48", title=RULES),
                                           left=("13:45 13:54",))),
            (403, "naming_off", "The daily pass does not name the work of this job. "
                                "`jobos server job set acme --name-work on` has it do so."))

    def test_the_switch_is_asked_for_in_the_transaction_that_writes(self):
        """The person can turn it off while the pass works."""
        asked, settings = [], self.store.job_settings

        def every(job):
            asked.append(self.store._connection.in_transaction)
            return type(settings).all(settings, job)
        with mock.patch.object(settings, "all", every):
            self.name(self.entry("09:02 09:48", title=RULES))
        self.assertEqual(asked, [True])

    def test_an_agent_that_the_person_asks_needs_no_switch(self):
        self.switch(False)
        self.name(self.entry("09:02 09:48", title=RULES), writer="chat")
        self.name(self.entry("10:25 11:00", title=PLANNING), writer="mcp")
        self.assertEqual(self.rows(), [("09:02", "09:48", RULES, "chat"),
                                       ("10:25", "11:00", PLANNING, "mcp")])
        self.assertEqual([row["writer"] for row in self.held("work")], ["chat", "mcp"])

    def test_the_daily_pass_puts_nothing_elsewhere(self):
        self.piece(RULES, "09:02 09:48")
        self.assertEqual(self.refused(lambda: self.put("09:02 09:48", out=True, writer="pass")),
                         (400, "bad_work", "The daily pass gives names to time that has none, and "
                                           "changes nothing."))

    def test_nobody_else_is_a_writer(self):
        for ask in (lambda: self.name(writer="agent"),
                    lambda: self.put("09:02 09:48", title=RULES, writer="agent")):
            self.assertEqual(self.refused(ask), (400, "bad_work", "writer is one of person, pass, "
                                                                  "chat, mcp, unattended"))

    def test_the_recordings_are_looked_at_in_the_transaction_that_writes(self):
        """A deletion that came between the two would leave a name for what it took."""
        looked, asked = [], text_search.asked

        def asking(*values):
            looked.append(self.store._connection.in_transaction)
            return asked(*values)
        with mock.patch.object(text_search, "asked", asking):
            self.name(self.entry("09:02 09:48", title=RULES), self.entry("10:25 11:00",
                                                                         title=PLANNING))
            self.put("09:02 09:10", "09:20 09:30", out=True)
        self.assertEqual(looked, [True, True])


class NamesOfAnAgent(NameCase):
    def test_the_evening_names_the_day(self):
        """The rows, the titles and the sentences are those of the invented Tuesday."""
        entries = [self.entry(*spans, title=title, sentence=sentence)
                   for title, sentence, spans in work_case.PIECES]
        self.assertEqual(self.name(*entries, left=("13:45 13:54",)),
                         [{"named": number, "new": True} for number in range(1, 7)])
        self.assertCountEqual(self.rows(), [
            *((*span.split(), title, "pass") for title, _, spans in work_case.PIECES
              for span in spans), ("13:45", "13:54", None, "pass")])
        day = self.day()
        self.assertEqual(day["sums"], {"work": 370, "no_work": 0, "unnamed": 9, "out": 0})
        self.assertEqual([(one["title"], one["writer"], one["sentences"][0]["text"])
                          for one in day["pieces"]],
                         [(title, "pass", sentence) for title, sentence, _ in work_case.PIECES])
        [left] = day["unnamed"]
        self.assertEqual((left["left"], left["minutes"]), (True, 9))

    def test_who_wrote_a_row_and_when(self):
        """And of the piece when it was begun."""
        self.name(self.entry("09:02 09:48", title=RULES))
        [row], [piece] = self.held("work_times"), self.held("work")
        self.assertEqual(row, {"job": "acme", "start": work_case.at("09:02"),
                               "until": work_case.at("09:48"), "client": DESK, "work": 1,
                               "writer": "pass", "was": None, "at": self.now})
        self.assertEqual([piece[key] for key in ("made", "changed", "counts", "part_of", "was")],
                         [self.now, self.now, 1, None, None])

    def test_it_goes_on_with_a_piece_of_another_day(self):
        rules = self.piece(RULES, "-1 13:20 15:00")
        before = self.held("work")
        self.assertEqual(self.name(self.entry("09:02 09:48", piece=rules, sentence=WROTE)),
                         [{"named": rules}])
        self.assertEqual(self.held("work"), before)
        self.assertEqual(self.day()["pieces"][0]["before"], "2026-03-09")

    def test_a_title_rests_on_its_entry_and_a_sentence_on_the_day_of_the_piece(self):
        """The evening's sentence follows the noon's, and tells of the morning too. The time of
        another piece is nothing to it."""
        self.piece(PLANNING, "10:25 11:00")
        [noon] = self.name(self.entry("09:56 10:25", title=RULES, sentence="Had it reviewed."),
                           writer="chat")
        self.now += 60
        self.assertEqual(self.name(self.entry("09:02 09:48", "11:00 11:40", piece=noon["named"],
                                              sentence=WROTE)), [{"named": noon["named"]}])
        [_, piece], [sentence] = self.held("work"), self.held("work_sentences")
        self.assertEqual((piece["writer"], json.loads(piece["rests"])),
                         ("chat", self.times("09:56 10:25")))
        self.assertEqual(json.loads(sentence.pop("rests")),
                         self.times("09:02 09:48", "09:56 10:25", "11:00 11:40"))
        self.assertEqual(sentence, {"work": piece["id"], "at": work_case.at("09:02"),
                                    "text": WROTE, "writer": "pass", "written": self.now})

    def test_a_sentence_tells_of_its_day_alone(self):
        """Of a row that goes over midnight, as after a change of the job's time zone, it tells of
        the part that lies on this day."""
        rules = self.piece(RULES, "-1 23:40 24:10")
        self.name(self.entry("09:02 09:48", piece=rules, sentence=WROTE))
        [sentence] = self.held("work_sentences")
        self.assertEqual((sentence["at"], json.loads(sentence["rests"])),
                         (work_case.at("00:00"), self.times("00:00 00:10", "09:02 09:48")))

    def test_the_sentences_of_other_days_stay(self):
        rules = self.piece(RULES, "-1 13:20 15:00")
        self.sentence(rules, "Collected the rules.", "-1 13:20 15:00")
        self.name(self.entry("09:02 09:48", piece=rules, sentence=WROTE))
        self.assertEqual(self.said(), ["Collected the rules.", WROTE])

    def test_no_sentence_leaves_the_one_that_is_there(self):
        rules = self.piece(RULES, "09:02 09:48")
        self.sentence(rules, WROTE, "09:02 09:48")
        for number, more in enumerate(({}, {"sentence": None}, {"sentence": "  "})):
            span = ("09:56 10:09", "10:09 10:25", "11:00 11:40")[number]
            self.assertEqual(self.name(self.entry(span, piece=rules, **more)), [{"named": rules}])
        self.assertEqual(self.said(), [WROTE])

    def test_a_title_and_a_sentence_are_kept_without_the_blanks_around_them(self):
        self.name(self.entry("09:02 09:48", title=f"  Booking  rules for\treturns\n",
                             sentence=f" {WROTE}\n"))
        self.assertEqual((list(self.titles().values()), self.said()), ([RULES], [WROTE]))

    def test_the_number_of_a_joined_piece_is_taken(self):
        """The time is that piece's own, and counts to the one it was joined to."""
        count = self.piece(COUNT, "12:25 13:20")
        photographs = self.piece(PHOTOGRAPHS, "-1 9:00 9:30")
        self.join(photographs, count)
        self.assertEqual(self.name(self.entry("13:20 13:45", piece=photographs)),
                         [{"named": photographs}])
        self.assertEqual([(one["id"], one["minutes"]) for one in self.day()["pieces"]],
                         [(count, 80)])
        self.assertEqual(self.rows()[-1], ("13:20", "13:45", PHOTOGRAPHS, "pass"))

    def test_a_chat_gives_time_of_an_agent_another_name(self):
        """What is left of the row is what it was, and the first piece keeps its sentence."""
        rules, planning = self.piece(RULES, "09:02 09:48"), self.piece(PLANNING, "10:25 11:00")
        self.sentence(rules, WROTE, "09:02 09:48")
        self.now += 60
        self.assertEqual(self.name(self.entry("09:10 09:20", piece=planning), writer="chat"),
                         [{"named": planning}])
        self.assertEqual(self.rows(), [
            ("09:02", "09:10", RULES, "pass"), ("09:10", "09:20", PLANNING, "chat"),
            ("09:20", "09:48", RULES, "pass"), ("10:25", "11:00", PLANNING, "pass")])
        self.assertEqual({row["at"] for row in self.held("work_times") if row["work"] == rules},
                         {self.now - 60})
        self.assertEqual({row["was"] for row in self.held("work_times")}, {None})
        self.assertEqual(self.said(), [WROTE])

    def test_a_chat_names_what_the_pass_left_out(self):
        self.name(left=("13:45 13:54",))
        self.assertEqual(self.name(self.entry("13:45 13:54", title=MAIL), writer="chat"),
                         [{"named": 1, "new": True}])
        self.assertEqual(self.rows(), [("13:45", "13:54", MAIL, "chat")])

    def test_a_chat_gives_another_sentence_with_the_same_time(self):
        """Also where the person put that time there: nothing of it changes."""
        mail = self.piece(MAIL, "16:12 16:30")
        self.timed(mail, "13:45 13:54", writer="person")
        before = self.held("work_times")
        self.assertEqual(self.name(self.entry("13:45 13:54", "16:12 16:30", piece=mail,
                                              sentence="Answered three requests."), writer="chat"),
                         [{"named": mail}])
        self.assertEqual((self.held("work_times"), self.said()),
                         (before, ["Answered three requests."]))

    def test_another_job_has_its_own(self):
        """Its pieces have other numbers, and one of them can have the same title."""
        self.store.add_job("globex")
        theirs = self.piece(RULES, "-1 9:00 9:30", job="globex")
        self.assertEqual(self.name(self.entry("09:02 09:48", title=RULES)),
                         [{"named": theirs + 1, "new": True}])
        self.assertEqual(self.refusal(self.name(self.entry("09:56 10:25", piece=theirs))),
                         ("no_piece", f"This job has no piece of work {theirs}. Its pieces are "
                                      "listed under `pieces`."))


class TwoComputers(NameCase):
    SECOND = True

    def test_a_row_has_the_computer_that_speaks_for_it(self):
        self.name(self.entry("15:05 16:12", title=UPDATE))
        self.assertEqual([[row["client"], row["start"], row["until"]]
                          for row in self.held("work_times")], self.times("15:05 16:12"))
        self.assertEqual([client for client, *_ in self.times("15:05 16:12")], [DESK, RACK, DESK])

    def test_a_name_that_another_computer_was_shown_for_rests_on_both(self):
        """More pictures were read between the question and the names, and now the other one speaks
        for these minutes. The words that the agent saw were those of the first."""
        shown, now = [[DESK, *span] for _, *span in self.times("15:20 15:35")], [
            [RACK, work_case.at("15:20"), work_case.at("15:35")]]
        self.name({"times": shown, "title": UPDATE, "sentence": "Moved the test server."})
        [row], [piece], [sentence] = self.names()[1], self.names()[0], self.names()[2]
        self.assertEqual([row["client"], row["start"], row["until"]], now[0])
        for one in (piece, sentence):
            self.assertCountEqual(json.loads(one["rests"]), now + shown)

    def test_put_takes_the_computer_that_speaks(self):
        self.put("15:05 16:12", title=UPDATE)
        self.assertEqual([[row["client"], row["start"], row["until"]]
                          for row in self.held("work_times")], self.times("15:05 16:12"))


class WhatIsDeleted(NameCase):
    """A title and a sentence rest on all the time of which they can tell, so that a deletion finds
    them, and nothing is named by words that are deleted by now."""

    SECOND = True

    def set(self, piece: int, writer: str = "person", **change) -> None:
        work_names.set_piece(self.store, "acme", writer, piece, self.by, self.now, "page", **change)

    def two_in_one(self) -> int:
        """Two pieces of the day, of which the second was joined to the first."""
        rules, count = self.put("09:02 09:48", title=RULES), self.put("14:10 15:05", title=COUNT)
        self.join(count, rules)
        return rules

    def gone(self, span: str = "14:10 15:05", *clients) -> dict:
        """The owner has a stretch deleted: what the plan says of the work."""
        return self.delete(*map(work_case.at, span.split()), *clients)["plan"]["work"]

    def test_a_sentence_goes_with_the_time_of_a_piece_that_was_joined(self):
        rules = self.two_in_one()
        self.set(rules, day=work_case.DAY, sentence="Wrote the rules, then counted the shelves.")
        self.assertEqual(len(self.gone()["sentences"]), 1)
        self.assertEqual((self.said(), self.titles()), ([], {rules: RULES}))

    def test_so_does_one_that_an_agent_gives_with_a_name(self):
        """It was shown what the piece has already, and that is of all its time."""
        rules = self.two_in_one()
        self.name(self.entry("15:48 16:12", piece=rules,
                             sentence="Wrote the rules, counted the shelves and updated."))
        self.gone()
        self.assertEqual(self.said(), [])

    def test_a_title_that_was_given_for_joined_time_is_named_by_the_plan(self):
        rules = self.two_in_one()
        self.set(rules, title="Rules and shelves")
        self.assertIn((rules, True), [(one["id"], one["rested"]) for one in self.gone()["pieces"]])

    def test_an_agents_title_is_forgotten_where_some_of_its_time_is_deleted_by_now(self):
        """That is the time of the computer whose words it came from. Another one can lose the same
        minutes."""
        self.name(self.entry("09:02 09:48", title=RULES), self.entry("14:10 15:05", title=COUNT),
                  self.entry("15:55 16:00", title=MAIL))
        rules, count, mail = sorted(self.titles())
        self.name(self.entry("16:00 16:12", piece=count))
        self.gone()
        self.gone("15:55 16:00", self.rack)
        for piece, title in ((rules, "On the rules"), (count, "On the shelves"),
                             (mail, "On the mail")):
            self.set(piece, title=title)
        self.assertEqual(
            [(row["title"], row["was"]) for row in self.held("work")],
            [("On the rules", RULES), ("On the shelves", None), ("On the mail", MAIL)])

    def test_the_minute_in_which_a_deletion_ended_can_be_named(self):
        """A deletion at the computer closes the file that is being written, and some seconds later
        the recorder goes on. The day has that minute, so an agent is shown it."""
        for begins, ends in (("17:05:00", "17:07:23"), ("17:07:28", "17:10:00"),
                             ("17:10:00", "17:20:00")):
            work_case._recorded(self.store, DESK, ring.VIDEO, *map(work_case.at, (begins, ends)))
        self.gone("17:05:00 17:07:23", self.desk)
        [shown] = [one for one in self.day()["unnamed"] if one["from"] >= work_case.at("17:00")]
        self.assertEqual(shown["times"], [[DESK, work_case.at("17:07"), work_case.at("17:20")]])
        self.assertEqual(self.name({"times": shown["times"], "title": MAIL}),
                         [{"named": 1, "new": True}])

    def test_what_an_agent_is_refused_is_what_was_deleted_of_its_time(self):
        self.gone("15:05 15:48", self.desk)
        shown = [[DESK, work_case.at("14:55"), work_case.at("15:30")]]
        self.assertEqual(self.refusal(self.name({"times": shown, "title": COUNT}))[1][:47],
                         "Nothing is recorded from 15:05 to 15:30, or it ")

    def test_a_computer_that_has_the_same_minutes_does_not_stand_for_deleted_ones(self):
        """An agent was shown the words of the one computer, and names them after they were
        deleted there."""
        shown = [[DESK, work_case.at("15:20"), work_case.at("15:35")]]
        again = [[RACK, *span] for _, *span in shown]
        self.gone("15:05 15:48", self.desk)
        self.assertEqual(self.refusal(self.name({"times": shown, "title": UPDATE})), (
            "not_recorded", "Nothing is recorded from 15:20 to 15:35, or it was deleted since. "
            "JobOS counts only what was recorded."))
        self.assertEqual(self.names(), [[], [], []])
        self.assertEqual(self.name({"times": again, "title": UPDATE}), [{"named": 1, "new": True}])
        # What the first computer has of before and of after that is there still. A recording is
        # deleted whole, and the last one reached to ten to four.
        self.assertEqual(self.name(self.entry("14:10 15:05", title=COUNT),
                                   self.entry("15:50 16:12", title=MAIL)),
                         [{"named": 2, "new": True}, {"named": 3, "new": True}])


class WhatIsRefused(NameCase):
    def said(self, *spans: str, writer: str = "pass", **entry) -> tuple[str, str]:
        """How one entry is refused, which changes nothing."""
        before = self.names()
        refused = self.refusal(self.name(self.entry(*spans, **entry), writer=writer))
        self.assertEqual(self.names(), before)
        return refused

    def test_what_is_no_title(self):
        nine, long = "one two three four five six seven eight nine", "x" * 61
        for title, shown in (("Wrote the rules.", None), ("Really!", None), ("Rules?", None),
                             ("Rules…", None), (nine, None), ("", None), (" \n", ""),
                             ("Rules\nfor returns", "Rules for returns"),
                             (long, "x" * 60 + "…"), ("Rules \ud800", "Rules ?"),
                             ("Rules\0", "Rules?")):
            with self.subTest(title=title[:20]):
                shown = title if shown is None else shown
                self.assertEqual(self.said("09:02 09:48", title=title), (
                    "bad_title", f"`{shown}` is not a title. A title is two to eight words for "
                                 "what was worked on, such as `Booking rules for returns`, without "
                                 "a period at its end. What was done belongs into `sentence`."))
        self.assertEqual(
            self.name(self.entry("09:02 09:48", title="Rules"),
                      self.entry("10:25 11:00", title="one two three four five six 7 8"),
                      self.entry("11:00 11:40", title="y" * 60)),
            [{"named": number, "new": True} for number in (1, 2, 3)])

    def test_a_title_that_another_piece_has(self):
        """Compared as the search compares words, and however long ago that piece was."""
        rules = self.piece(RULES, "-1 13:20 15:00", was="Cafe\u0301 rules")
        for title in (RULES, "booking RULES  for returns"):
            self.assertEqual(self.said("09:02 09:48", title=title), (
                "title_known", f"Piece {rules} has this title already: `{RULES}`. Give its number "
                               "if this goes on with it, or another title."))
        self.assertEqual(self.said("09:02 09:48", title="CAFÉ rules"), (
            "title_known", f"Piece {rules} had this title before, and is called `{RULES}` now. "
                           "Give its number if this goes on with it, or another title."))
        self.assertEqual(self.name(self.entry("09:02 09:48", title="Booking rules")),
                         [{"named": rules + 1, "new": True}])

    def test_two_entries_with_one_title(self):
        first, second = self.name(self.entry("09:02 09:48", title=RULES),
                                  self.entry("11:00 11:40", title=RULES))
        self.assertEqual((first, second["refused"]), ({"named": 1, "new": True}, "title_known"))

    def test_what_is_no_sentence(self):
        for sentence, what in (("x" * 301, "301 characters, and 300 are the most"),
                               ("One.\nTwo.\r\nThree.", "3 lines, and one is the most")):
            self.assertEqual(self.said("09:02 09:48", title=RULES, sentence=sentence), (
                "bad_sentence", f"The sentence has {what}. Say in one what was done and where it "
                                "stood."))
        self.assertEqual(self.said("09:02 09:48", title=RULES, sentence="Half \udc00 of one."),
                         ("bad_sentence", "The sentence holds a NUL or half of a surrogate pair, "
                                          "which is no text."))
        self.assertEqual(self.name(self.entry("09:02 09:48", title=RULES, sentence="x" * 300)),
                         [{"named": 1, "new": True}])

    def test_an_entry_that_is_none(self):
        said = ("bad_work", "Give either `piece` or `title` with the stretches that belong to it.")
        rules = self.piece(RULES, "-1 13:20 15:00")
        for entry in ({}, {"piece": rules, "title": COUNT}, {"title": COUNT, "out": True},
                      {"piece": str(rules)}, {"piece": True}, {"title": 14}, {"title": None},
                      {"title": COUNT, "sentence": 5}):
            with self.subTest(entry=entry):
                self.assertEqual(self.said("09:02 09:48", **entry), said)
        for entry in ({"title": COUNT}, {"title": COUNT, "times": []}, 5, None, [COUNT]):
            with self.subTest(entry=entry):
                self.assertEqual(self.refusal(self.name(entry)), said)

    def test_times_that_are_none(self):
        first, until = work_case.at("09:02"), work_case.at("09:48")
        for times in ([[DESK, first]], [[DESK, until, first]], [[DESK, first, first]], ["09:02"],
                      [[DESK, first + 1, until]], [[DESK, first, until + 0.5]], [[5, first, until]],
                      [[DESK, float(first), until]], [5], [[DESK, 0, 10 ** 15]],
                      [[DESK, first - 86400, until]], 5,
                      [[DESK, first, until + 86400]], [[DESK, True, until]], {"09:02": 1}):
            with self.subTest(times=times):
                self.assertEqual(self.refusal(self.name({"times": times, "title": RULES})), (
                    "bad_work", "A time is `[client, from, to]`: whole minutes of 2026-03-10, in "
                                "seconds since 1970."))
        self.assertEqual(self.names(), [[], [], []])

    def test_a_piece_that_is_not_there(self):
        for number in (1, 0, -1, 10 ** 30):
            self.assertEqual(self.said("09:02 09:48", piece=number), (
                "no_piece", f"This job has no piece of work {number}. Its pieces are listed under "
                            "`pieces`."))

    def test_time_that_is_not_recorded(self):
        """The first of it is named, by the clock of the job."""
        for spans, gone in ((("09:40 10:00",), "09:48 to 09:56"),
                            (("09:40 10:00", "11:30 12:30"), "09:48 to 09:56"),
                            (("08:00 08:10",), "08:00 to 08:10"),
                            (("09:02 09:48", "11:30 12:30"), "11:40 to 12:25")):
            times = [[DESK, *(work_case.at(one) for one in span.split())] for span in spans]
            self.assertEqual(self.refusal(self.name({"times": times, "title": RULES})), (
                "not_recorded", f"Nothing is recorded from {gone}, or it was deleted since. JobOS "
                                "counts only what was recorded."))
        self.delete(work_case.at("14:10"), work_case.at("14:14"))
        self.assertEqual(self.said("14:10 15:05", title=RULES)[0], "not_recorded")

    def test_time_that_has_a_name_by_now(self):
        """The pass changes nothing, whoever wrote what is there."""
        rules, mail = self.piece(RULES, "09:02 09:48"), self.piece(MAIL, "-1 9:00 9:30")
        self.join(mail, rules)
        self.timed(mail, "10:09 10:25", writer="person")
        self.timed(None, "16:12 16:30", writer="chat")
        named = f"has a name by now: {rules}, `{RULES}`"
        for span, said in (("09:02 09:48", f"The time from 09:02 {named}"),
                           ("09:56 10:25", f"The time from 10:09 {named}"),
                           ("16:10 16:30", "The time from 16:12 was taken out of every piece")):
            for more in ({"title": COUNT}, {"piece": rules}):
                self.assertEqual(self.said(span, **more), ("named", said + ". Leave it out."))

    def test_time_that_an_entry_before_has_named(self):
        """In a chat too, whose later entry could end the piece that the first has just begun."""
        for writer in ("pass", "chat"):
            with self.subTest(writer=writer):
                first, second = self.name(self.entry("09:02 09:48", title=RULES),
                                          self.entry("09:40 09:48", title=COUNT), writer=writer)
                self.assertEqual(second, {
                    "refused": "named", "message": f"The time from 09:40 has a name by now: "
                                                   f"{first['named']}, `{RULES}`. Leave it out."})
                self.put("09:02 09:48", again=True)

    def test_what_the_person_did_is_changed_by_no_agent(self):
        rules, mail = self.piece(RULES, "09:02 09:48"), self.piece(MAIL, "16:12 16:30")
        self.timed(mail, "13:45 13:54", writer="person")
        self.timed(None, "13:20 13:45", writer="person")
        his = ("himself, and no agent changes it. He can do so in the view Work of JobOS's page, "
               "or with `jobos server piece`.")
        for writer in ("chat", "mcp"):
            for span, since in (("13:45 13:54", "13:45"), ("12:25 13:45", "13:20")):
                said = f"The person has set the time from {since} {his}"
                for more in ({"piece": rules}, {"title": COUNT}):
                    self.assertEqual(self.said(span, writer=writer, **more), ("persons", said))
                    self.assertEqual(self.refused(lambda: self.put(span, writer=writer, **more)),
                                     (403, "persons", said))
                self.assertEqual(self.refused(lambda: self.put(span, writer=writer, again=True)),
                                 (403, "persons", said))
            # What he took out can be taken out by nobody again, and nothing is wrong with that.
            before = self.names()
            self.put("13:20 13:45", writer=writer, out=True)
            self.assertEqual(self.names(), before)
        self.sentence(rules, "Mine.", "09:02 09:48", writer="person")
        for writer in ("pass", "chat"):
            self.assertEqual(self.said("09:56 10:25", piece=rules, sentence=WROTE, writer=writer), (
                "persons", f"The person has set the sentence of piece {rules} for this day {his} "
                           "Without `sentence` the time is taken."))
            self.assertEqual(self.name(self.entry("09:56 10:25", piece=rules), writer=writer),
                             [{"named": rules}])
            self.put("09:56 10:25", again=True)

    def test_twelve_new_pieces_a_day(self):
        """Those of agents: the person begins as many as he likes, and a piece that he has renamed
        was still begun by one."""
        for number in range(10):
            self.piece(f"Piece {number}", f"-{number + 2} 9:00 9:30",
                       rests=[f"0 09:{10 + number} 09:{11 + number}"],
                       writer="chat" if number % 2 else "pass")
        self.piece("Renamed", "-1 9:00 9:30", rests=["0 09:30 09:31"], writer="person", was="X")
        self.piece("The person's own", "-1 10:00 10:30", rests=["0 09:31 09:32"], writer="person")
        self.piece("Of another day", "-1 11:00 11:30")
        self.assertEqual(work_names.NEW, 12)
        first, second, third = self.name(self.entry("10:25 11:00", title=PLANNING),
                                         self.entry("11:00 11:40", title=RULES),
                                         self.entry("12:25 13:20", piece=1))
        said = ("Twelve new pieces of work were begun for this day already. Put what is left into "
                "one of these or of the earlier ones, or leave it without a name.")
        self.assertEqual((first["new"], second, third),
                         (True, {"refused": "too_many", "message": said}, {"named": 1}))
        self.assertEqual(self.refused(lambda: self.put("11:00 11:40", title=RULES, writer="chat")),
                         (409, "too_many", said))
        self.put("11:00 11:40", title=RULES)

    def test_a_refused_entry_costs_the_others_nothing(self):
        answers = self.name(self.entry("09:02 09:48", title=RULES),
                            self.entry("08:00 08:10", title=COUNT),
                            self.entry("10:25 11:00", title=PLANNING))
        self.assertEqual([one.get("named") or one["refused"] for one in answers],
                         [1, "not_recorded", 2])

    def test_a_body_that_is_none(self):
        said = "`left` is a list of times, each `[client, from, to]`: whole minutes of 2026-03-10"
        for left in ([[DESK, 5]], ["09:02"], [[DESK, 0, 10 ** 15]], None):
            ask = lambda: work_names.name(self.store, "acme", "pass", work_case.DAY, [], left,
                                          self.by, self.settings, self.now, "program")
            self.assertEqual(self.refused(ask), (400, "bad_work", said))
        self.assertEqual(self.refused(lambda: self.name(left=("13:45 13:54",), writer="chat")),
                         (400, "bad_work", "Only the daily pass says what it left without a name."))


class WhatThePassLeavesOut(NameCase):
    def test_it_is_not_given_to_it_again(self):
        self.name(self.entry("09:02 09:48", title=RULES), left=("13:45 13:54", "16:12 16:30"))
        self.assertEqual(self.rows()[1:], [("13:45", "13:54", None, "pass"),
                                           ("16:12", "16:30", None, "pass")])
        self.assertEqual([one["left"] for one in self.day()["unnamed"]
                          if one["from"] in (work_case.at("13:45"), work_case.at("16:12"))],
                         [True, True])

    def test_a_later_call_of_it_can_still_name_that(self):
        """A model can give its names one by one, and then the first call has left all the rest."""
        self.name(self.entry("09:02 09:48", title=RULES), left=("13:45 13:54", "16:12 16:30"))
        self.assertEqual(self.name(self.entry("13:45 13:54", title=COUNT)),
                         [{"named": 2, "new": True}])
        self.assertEqual(self.rows()[1:], [("13:45", "13:54", COUNT, "pass"),
                                           ("16:12", "16:30", None, "pass")])

    def test_only_what_has_neither_a_name_nor_gone_is_left(self):
        """The person can have named a part of it since, and another can have been deleted. From
        09:48 to 09:56 nothing is recorded."""
        mail = self.piece(MAIL, "-1 9:00 9:30")
        self.timed(mail, "13:48 13:50", writer="person")
        left = [[DESK, work_case.at(first), work_case.at(until)] for first, until in (
            ("09:05", "09:20"), ("09:40", "10:00"), ("13:45", "13:54"))]
        work_names.name(self.store, "acme", "pass", work_case.DAY,
                        [self.entry("09:02 09:10", title=RULES)], left, self.by, self.settings,
                        self.now, "program")
        self.assertEqual([row[:3] for row in self.rows()][1:], [
            ("09:02", "09:10", RULES), ("09:10", "09:20", None), ("09:40", "09:48", None),
            ("09:56", "10:00", None), ("13:45", "13:48", None), ("13:48", "13:50", MAIL),
            ("13:50", "13:54", None)])

    def test_what_is_not_read_yet_is_given_again(self):
        for words, rows in (("unread", 0), ("in_part", 1), ("failed", 1), ("none", 1)):
            with self.subTest(words=words), mock.patch.object(
                    work_names.work_cut, "about", return_value={"meeting": None, "words": words}):
                self.name(left=("13:45 13:54",))
                self.assertEqual(len(self.rows()), rows)
                self.put("13:45 13:54", again=True)

    def test_what_its_windows_tell_is_noted_where_nothing_reads_the_words(self):
        with self.store.transaction() as db:
            db.execute("DELETE FROM screen_text")
        self.log_windows()
        for there, rows in ((True, 0), (False, 1)):
            self.there = there
            with self.subTest(there=there):
                self.name(left=("16:12 16:30",))
                self.assertEqual(len(self.rows()), rows)

    def test_the_day_says_whether_the_pass_may_give_names(self):
        self.assertIs(self.day()["naming"], True)
        self.switch(False)
        self.assertIs(self.day()["naming"], False)

    def test_each_stretch_that_it_was_shown_stays_one(self):
        self.name(left=("13:20 13:45", "13:45 13:54"))
        self.assertEqual([one["minutes"] for one in self.day()["unnamed"] if one["left"]], [25, 9])


class PutElsewhere(NameCase):
    """What the person does with a stretch, and an agent at his word."""

    def setUp(self):
        super().setUp()
        self.numbers = self.named()
        self.now += 60

    def of(self, title: str) -> list[tuple]:
        """The time of a piece as `(from, to, who wrote it)`."""
        return sorted((first, until, writer) for first, until, of, writer in self.rows()
                      if of == title)

    def test_into_a_piece(self):
        """What is left of the row is what it was, and the rest is his from now on."""
        rules = self.numbers[RULES]
        self.assertEqual(self.put("13:45 13:54", piece=rules), rules)
        self.assertEqual(self.put("16:20 16:25", piece=rules), rules)
        self.assertEqual(self.of(RULES)[-2:], [("14:10", "15:05", "pass"),
                                               ("16:20", "16:25", "person")])
        self.assertIn(("13:45", "13:54", "person"), self.of(RULES))
        self.assertEqual(self.of(MAIL), [("16:12", "16:20", "pass"), ("16:25", "16:30", "pass")])
        self.assertEqual(self.day()["sums"]["work"], 379)

    def test_into_a_new_one(self):
        number = self.put("13:45 13:54", title="Chairs for the garden")
        self.assertEqual(number, max(self.numbers.values()) + 1)
        [piece] = [row for row in self.held("work") if row["id"] == number]
        self.assertEqual((piece["title"], piece["writer"], piece["was"], piece["made"],
                          json.loads(piece["rests"])),
                         ("Chairs for the garden", "person", None, self.now,
                          self.times("13:45 13:54")))

    def test_out_of_every_piece(self):
        """The agent is told out of which one he took it, and the pass is not given it again."""
        self.assertIsNone(self.put("13:45 13:54", "16:12 16:20", out=True))
        self.assertEqual(self.day()["sums"], {"work": 362, "no_work": 0, "unnamed": 0, "out": 17})
        self.assertEqual([(row["work"], row["was"]) for row in self.held("work_times")
                          if row["writer"] == "person"], [(None, None), (None, self.numbers[MAIL])])
        self.assertEqual(self.refusal(self.name(self.entry("16:12 16:20", title="Requests")))[0],
                         "named")

    def test_back_to_what_has_no_name(self):
        self.assertIsNone(self.put("16:12 16:20", again=True))
        self.assertEqual(self.of(MAIL), [("16:20", "16:30", "pass")])
        self.assertEqual(self.day()["sums"]["unnamed"], 17)
        self.assertEqual(self.name(self.entry("16:12 16:20", piece=self.numbers[RULES])),
                         [{"named": self.numbers[RULES]}])

    def test_several_parts_at_once(self):
        """In one transaction, whole or not at all."""
        planning = self.numbers[PLANNING]
        self.put("09:02 09:48", "09:56 10:09", piece=planning)
        self.assertEqual(self.of(PLANNING), [("09:02", "09:48", "person"),
                                             ("09:56", "10:09", "person"),
                                             ("10:25", "11:00", "pass")])
        self.assertEqual(self.refused(lambda: self.put("14:10 15:05", "16:20 16:40",
                                                       piece=planning)),
                         (409, "not_recorded",
                          "Nothing is recorded from 16:30 to 16:40, or it was deleted since. JobOS "
                          "counts only what was recorded."))

    def test_time_in_which_nothing_happened_counts_because_he_says_so(self):
        rules = self.numbers[RULES]
        self.put("13:54 14:10", piece=rules)
        self.assertEqual(self.day()["sums"]["work"], 386)
        self.assertIn(("13:54", "14:10", "person"), self.of(RULES))

    def test_the_piece_out_of_which_he_took_it_is_the_one_that_an_agent_gave_it(self):
        """However often he puts it elsewhere. Put back, it was taken out of none."""
        rules, mail, count = (self.numbers[title] for title in (RULES, MAIL, COUNT))
        for where, was in (({"piece": rules}, mail), ({"piece": count}, mail),
                           ({"out": True}, mail), ({"piece": mail}, None),
                           ({"piece": rules}, None)):
            self.put("16:12 16:20", **where)
            [row] = [row for row in self.held("work_times")
                     if row["start"] == work_case.at("16:12")]
            self.assertEqual((row["was"], row["writer"]), (was, "person"))

    def test_what_an_agent_puts_elsewhere_is_nothing_that_the_person_took_out(self):
        self.put("16:12 16:20", piece=self.numbers[RULES], writer="chat")
        self.put("16:20 16:25", out=True, writer="mcp")
        self.assertEqual([row[0::3] for row in self.rows()[-3:]],
                         [("16:12", "chat"), ("16:20", "mcp"), ("16:25", "pass")])
        self.assertEqual({row["was"] for row in self.held("work_times")}, {None})
        self.assertEqual(self.day()["sums"]["out"], 5)

    def test_a_chat_takes_out_what_the_pass_left_without_a_name(self):
        """It stands under what is in no piece then, and no longer under what has no name."""
        self.timed(None, "13:45 13:54")
        self.put("13:45 13:54", out=True, writer="chat")
        self.assertEqual(self.day()["sums"], {"work": 370, "no_work": 0, "unnamed": 0, "out": 9})

    def test_he_can_make_time_his_that_an_agent_put_there(self):
        rules = self.numbers[RULES]
        self.put("09:02 09:48", piece=rules)
        self.assertEqual(self.of(RULES)[0], ("09:02", "09:48", "person"))
        self.assertEqual(self.refused(lambda: self.put("09:02 09:10", out=True, writer="chat"))[1],
                         "persons")

    def test_what_is_there_already_is_not_written_again(self):
        rules = self.numbers[RULES]
        self.put("09:02 09:10", piece=rules)
        before = self.held("work_times")
        self.now += 60
        self.put("09:02 09:10", piece=rules)
        self.put("09:02 09:48", piece=rules, writer="chat")
        self.assertEqual(self.held("work_times"), before)

    def test_a_piece_goes_with_its_last_minute(self):
        """And its sentence. Put back with the title that it had, it gets a new number."""
        planning = self.numbers[PLANNING]
        self.put("10:25 11:00", piece=self.numbers[RULES])
        self.assertNotIn(planning, self.titles())
        self.assertNotIn("Agreed on who counts which shelves this week.", self.said())
        self.assertEqual(self.put("10:25 11:00", title=PLANNING), max(self.numbers.values()) + 1)

    def test_what_was_joined_to_a_piece_that_goes_is_one_of_its_own(self):
        count, photographs = self.numbers[COUNT], self.numbers[PHOTOGRAPHS]
        self.join(photographs, count)
        self.put("12:25 13:20", out=True)
        [row] = [row for row in self.held("work") if row["id"] == photographs]
        self.assertEqual((row["part_of"], row["joined"]), (None, None))
        self.assertIn(PHOTOGRAPHS, [one["title"] for one in self.day()["pieces"]])

    def test_a_sentence_goes_with_the_last_minute_of_its_day(self):
        """The piece has other days, and their sentences stay."""
        count = self.numbers[COUNT]
        self.timed(count, "-1 9:00 9:30")
        self.sentence(count, "Counted the first aisle.", "-1 9:00 9:30")
        self.put("12:25 13:00", out=True)
        entered = "Entered the count into the ledger; two shelves are still open."
        self.assertIn(entered, self.said())
        self.put("13:00 13:20", out=True)
        self.assertIn(count, self.titles())
        self.assertNotIn(entered, self.said())
        self.assertIn("Counted the first aisle.", self.said())

    def test_a_title_that_is_there_already(self):
        """The person has a button and a command for what he can do then. So the piece is named
        beside the sentence, and an agent is told its number and its title within it."""
        rules = self.numbers[RULES]
        self.assertEqual(
            self.known(lambda: self.put("13:45 13:54", title="booking rules FOR returns")),
            ("A piece with this title is there already. The time can be put into it.", rules))
        mail = self.piece(MAIL + " of today", "-1 9:00 9:30", was="Mail")
        self.assertEqual(self.known(lambda: self.put("13:45 13:54", title="mail")),
                         ("A piece had this title before. The time can be put into it.", mail))
        self.assertEqual(self.refused(lambda: self.put("13:45 13:54", title=RULES, writer="chat")),
                         (409, "title_known", f"Piece {rules} has this title already: `{RULES}`. "
                                              "Give its number if this goes on with it, or another "
                                              "title."))

    def test_what_else_is_refused(self):
        said = ("`Chairs.` is not a title. A title is two to eight words for what was worked on, "
                "such as `Booking rules for returns`, without a period at its end.")
        self.assertEqual(self.refused(lambda: self.put("13:45 13:54", title="Chairs.")),
                         (400, "bad_title", said))
        self.assertEqual(self.refused(lambda: self.put("13:45 13:54", title="Chairs.",
                                                       writer="chat")),
                         (400, "bad_title", said + " What was done belongs into `sentence`."))
        self.assertEqual(self.refused(lambda: self.put("13:45 13:54", piece=99)),
                         (404, "no_piece", "This job has no piece of work 99. Its pieces are "
                                           "listed under `pieces`."))
        said = ("Time is put into one piece, into a new one with a title, out of every piece, or "
                "again to what has no name.")
        for where in ({}, {"piece": 1, "out": True}, {"title": "Chairs", "again": True},
                      {"out": True, "again": True}):
            self.assertEqual(self.refused(lambda: self.put("13:45 13:54", **where)),
                             (400, "bad_work", said))
        said = ("Time is put as the parts of one day, in their order, each from one whole minute "
                "to a later one.")
        at = work_case.at
        for times in ([], [(at("13:54"), at("13:45"))], [(at("13:45") + 1, at("13:54"))],
                      [(at("16:12"), at("16:20")), (at("13:45"), at("13:54"))],
                      [(at("13:45"), at("13:54")), (at("13:50"), at("13:55"))],
                      [(at("13:45"), at("13:45"))], [(at("13:45"), at("13:54") + 86400)]):
            with self.subTest(times=times):
                self.assertEqual(self.refused(lambda: work_names.put(
                    self.store, "acme", "person", times, self.by, self.settings, self.now,
                    "command", out=True)), (400, "bad_work", said))


class WhatOthersLose(NameCase):
    """What is said of the pieces out of which time is taken. The list that a person had before him
    can be older than what somebody else has named since."""

    def setUp(self):
        super().setUp()
        self.numbers = self.named()
        self.now += 60

    def took(self, *spans: str, **where) -> list[dict]:
        return self.moved(*spans, **where)[1]

    def lost(self, title: str, minutes: int, ended: bool = False, to: str | None = None) -> dict:
        """What is said of a piece that lost time."""
        return {"id": self.numbers[title], "title": title, "counts_to": self.numbers[to or title],
                "minutes": minutes, "ended": ended}

    def test_a_piece_is_named_with_the_time_that_it_lost_and_whether_any_is_left(self):
        rules = self.numbers[RULES]
        self.assertEqual(self.moved("16:12 16:20", piece=rules), (rules, [self.lost(MAIL, 8)]))
        self.assertIn(self.numbers[MAIL], self.titles())
        self.assertEqual(self.took("16:20 16:30", piece=rules), [self.lost(MAIL, 10, ended=True)])
        self.assertNotIn(self.numbers[MAIL], self.titles())

    def test_so_it_is_wherever_the_time_is_put(self):
        for where in ({"piece": self.numbers[RULES]}, {"title": "Chairs for the garden"},
                      {"out": True}, {"again": True}, {"out": True, "writer": "chat"}):
            with self.subTest(where=where):
                self.assertEqual(self.took("16:12 16:20", **where), [self.lost(MAIL, 8)])
                self.put("16:12 16:20", again=True)
                self.put("16:12 16:20", piece=self.numbers[MAIL], writer="chat")

    def test_time_that_was_in_no_other_piece_was_taken_out_of_none(self):
        """Also where it becomes his own in the piece that has it, and where nothing changes."""
        rules = self.numbers[RULES]
        for spans in (["13:45 13:54"], ["13:45 13:54"], ["09:02 09:10", "13:54 14:10"]):
            self.assertEqual(self.moved(*spans, piece=rules), (rules, []))
        self.put("13:45 13:54", out=True)
        for where in ({"out": True}, {"again": True}, {"again": True}):
            self.assertEqual(self.moved("13:45 13:54", **where), (None, []))

    def test_a_piece_with_time_on_another_day_is_still_there(self):
        self.timed(self.numbers[MAIL], "-1 9:00 9:30")
        self.assertEqual(self.took("16:12 16:30", out=True), [self.lost(MAIL, 18)])

    def test_of_several_those_that_are_gone_come_first_and_then_the_one_that_lost_the_most(self):
        self.assertEqual(self.took("10:25 11:40", title="Talk about the shelves"),
                         [self.lost(PLANNING, 35, ended=True), self.lost(RULES, 40)])
        self.assertEqual(self.took("12:30 12:40", "13:20 13:25", "15:05 15:20", "16:20 16:25",
                                   out=True),
                         [self.lost(UPDATE, 15), self.lost(COUNT, 10),
                          self.lost(PHOTOGRAPHS, 5), self.lost(MAIL, 5)])

    def test_a_joined_piece_is_named_by_itself_and_with_the_one_to_which_it_counted(self):
        """Also where that one goes in the same moment."""
        self.join(self.numbers[PHOTOGRAPHS], self.numbers[COUNT])
        self.assertEqual(self.took("13:20 13:25", out=True), [self.lost(PHOTOGRAPHS, 5, to=COUNT)])
        self.assertEqual(self.took("12:25 13:45", out=True), [
            self.lost(COUNT, 55, ended=True),
            self.lost(PHOTOGRAPHS, 20, ended=True, to=COUNT)])


class HisWords(NameCase):
    """What the person has written goes by no call of an agent, also not with the time of which it
    tells: the sentence of a day, and the title of a piece."""

    HIS = "Agreed on two shelves for each."
    NEW = {"title": "Chairs for the garden"}
    OTHER = clock.Clock("acme", "XXX", True, lambda seconds: -34200)
    """The clock of the job while it had another time zone. By it a day begins at 10:30."""

    def setUp(self):
        super().setUp()
        self.numbers = self.named()
        self.now += 60

    def says(self, title: str, by: clock.Clock | None = None, sentence: str = HIS,
             writer: str = "person") -> int:
        """Give a piece another sentence for the day, and get its number."""
        work_names.set_piece(self.store, "acme", writer, self.numbers[title], by or self.by,
                             self.now, "page", day=work_case.DAY, sentence=sentence)
        return self.numbers[title]

    @staticmethod
    def reason(what: str, way_on: str) -> tuple[str, str]:
        return "persons", (
            f"The person has set {what} himself, and no agent changes it. He can do so in the view "
            f"Work of JobOS's page, or with `jobos server piece`. {way_on}")

    def persons(self, piece: int, way_on: str = "The sentence goes with the last time that the "
                "piece has on this day, so leave that time where it is.") -> tuple[str, str]:
        return self.reason(f"the sentence of piece {piece} for this day", way_on)

    def stays(self, said: tuple[str, str], *spans: str) -> None:
        """That no agent can take this time, wherever it would put it, and is told why."""
        rules = {"piece": self.numbers[RULES]}
        for writer in ("chat", "mcp"):
            for where in (rules, self.NEW, {"out": True}, {"again": True}):
                with self.subTest(spans=spans, writer=writer, where=where):
                    self.assertEqual(self.refused(
                        lambda: self.put(*spans, writer=writer, **where)), (403, *said))
            for where in (rules, self.NEW):
                with self.subTest(spans=spans, writer=writer, named=where):
                    before = self.names()
                    self.assertEqual(self.refusal(self.name(self.entry(*spans, **where),
                                                            writer=writer)), said)
                    self.assertEqual(self.names(), before)

    def test_no_agent_takes_the_last_time_of_the_day_of_his_sentence(self):
        """The person does it himself, and his sentence goes then."""
        planning = self.says(PLANNING)
        for spans in (["10:25 11:00"], ["10:09 11:20"], ["10:25 10:40", "10:40 11:00"]):
            self.stays(self.persons(planning), *spans)
        self.put("10:25 11:00", out=True)
        self.assertNotIn(self.HIS, self.said())

    def titled(self) -> tuple[int, tuple[str, str]]:
        """The person gives a piece another title. Its number, and what an agent is told then."""
        planning = self.numbers[PLANNING]
        work_names.set_piece(self.store, "acme", "person", planning, self.by, self.now, "page",
                             title="Talk about the shelves")
        return planning, self.reason(
            f"the title of piece {planning}",
            "The piece goes with the last of its time, so leave that time where it is.")

    def test_no_agent_takes_the_last_time_of_a_piece_that_has_his_title(self):
        """While the piece has another day it can: the title stays, and the sentence is one of an
        agent."""
        planning, said = self.titled()
        self.stays(said, "10:09 11:20")
        for other in ("-1 9:00 9:30", "1 9:00 9:30"):
            with self.subTest(other=other):
                self.timed(planning, other)
                self.put("10:25 11:00", out=True, writer="chat")
                self.assertIn("Talk about the shelves", self.titles().values())
                self.name(self.entry("10:25 11:00", piece=planning), writer="chat")
                with self.store.transaction() as db:
                    db.execute("DELETE FROM work_times WHERE work = ? AND start != ?",
                               (planning, work_case.at("10:25")))
        self.stays(said, "10:25 11:00")
        self.put("10:25 11:00", out=True)
        self.assertNotIn(planning, self.titles())

    def test_a_piece_that_has_time_up_to_midnight_alone_or_from_it_on_has_one_day(self):
        planning, said = self.titled()
        self.by = self.OTHER
        for left, other in (("10:30 11:00", "10:25 10:30"), ("10:25 10:30", "10:30 11:00")):
            with self.subTest(left=left):
                self.put(other, again=True)
                self.assertEqual(self.refused(lambda: self.put(left, out=True, writer="chat")),
                                 (403, *said))
                self.put(other, piece=planning, writer="chat")

    def test_so_it_is_where_the_piece_has_other_days(self):
        planning = self.says(PLANNING)
        self.timed(planning, "-1 9:00 9:30")
        self.assertEqual(self.refused(lambda: self.put("10:25 11:00", out=True, writer="chat")),
                         (403, *self.persons(planning)))

    def test_so_it_is_where_the_time_counts_to_the_same_piece_afterward(self):
        """The sentence is that of the one that was joined."""
        planning, rules = self.says(PLANNING), self.numbers[RULES]
        self.join(planning, rules)
        self.assertEqual(self.refused(lambda: self.put("10:25 11:00", piece=rules, writer="chat")),
                         (403, *self.persons(planning)))

    def test_an_agent_takes_what_leaves_the_piece_other_time_on_that_day(self):
        planning = self.says(PLANNING)
        self.put("10:25 10:45", out=True, writer="chat")
        self.assertEqual(self.refused(lambda: self.put("10:45 11:00", out=True, writer="chat")),
                         (403, *self.persons(planning)))
        self.assertEqual(self.name(self.entry("13:45 13:54", piece=planning), writer="chat"),
                         [{"named": planning}])
        self.put("10:45 11:00", out=True, writer="chat")
        self.assertIn(self.HIS, self.said())

    def test_time_that_is_put_where_it_is_leaves_all_as_it_was(self):
        planning = self.says(PLANNING)
        before = self.names()
        self.assertEqual(self.name(self.entry("10:25 11:00", piece=planning), writer="chat"),
                         [{"named": planning}])
        self.assertEqual(self.put("10:25 11:00", piece=planning, writer="chat"), planning)
        self.assertEqual(self.names(), before)

    def test_the_person_himself_gives_another_sentence_with_a_name(self):
        planning = self.says(PLANNING)
        self.assertEqual(self.name(self.entry("13:45 13:54", piece=planning, sentence="Another."),
                                   writer="person"), [{"named": planning}])
        self.assertIn("Another.", self.said())
        self.assertNotIn(self.HIS, self.said())

    def test_time_of_the_next_day_is_none_of_its_day(self):
        """A row goes over midnight where the job got another time zone since."""
        planning = self.says(PLANNING)
        self.by = self.OTHER
        self.assertEqual(self.refused(lambda: self.put("10:25 10:30", out=True, writer="chat")),
                         (403, *self.persons(planning)))
        self.put("10:30 11:00", out=True, writer="chat")
        self.assertIn(self.HIS, self.said())

    def test_one_of_his_protects_the_day_beside_one_of_an_agent(self):
        """A piece has two sentences for one day where these were two days until the job got another
        time zone."""
        rules = self.says(RULES, self.OTHER)
        self.assertLess(self.said().index(WROTE), self.said().index(self.HIS))
        for writer in ("pass", "chat", "mcp"):
            with self.subTest(writer=writer):
                before = self.names()
                self.assertEqual(
                    self.refusal(self.name(self.entry("13:45 13:54", piece=rules,
                                                      sentence="Another."), writer=writer)),
                    self.persons(rules, "Without `sentence` the time is taken."))
                self.assertEqual(self.names(), before)
        for ask in (lambda: self.says(RULES, sentence="Another.", writer="chat"),
                    lambda: self.says(RULES, sentence="", writer="chat"),
                    lambda: self.put("13:45 13:54", piece=rules, sentence="Another.",
                                     writer="chat")):
            self.assertEqual(self.refused(ask)[:2], (403, "persons"))
        self.assertEqual(self.refused(lambda: self.put(
            "09:02 09:48", "09:56 10:25", "11:00 11:40", "14:10 15:05", out=True, writer="chat")),
            (403, *self.persons(rules)))
        self.says(RULES, sentence="One for both.")
        self.assertEqual([one["text"] for one in self.held("work_sentences")
                          if one["work"] == rules], ["One for both."])


class WhateverIsDone(NameCase):
    """The records after many changes, each held against a plain list of the minutes."""

    def test_no_minute_is_counted_twice_and_nothing_is_left_without_time(self):
        """No two rows share a minute, no piece and no sentence is without time, and each minute
        belongs to the piece that was said last."""
        dice = random.Random(20260310)
        starts = [minute for _, first, until in self.times(
                      "09:02 09:48", "09:56 11:40", "12:25 16:30")
                  for minute in range(first, until, 60)]
        belongs: dict[int, object] = {}         # for each minute that has a row its title or None
        titles = [title for title, *_ in work_case.PIECES]
        with mock.patch.object(text_search, "asked", return_value=self.asked()):
            for _ in range(150):
                first = dice.randrange(len(starts))
                minutes = [starts[first]]
                for minute in starts[first + 1:first + dice.randrange(1, 60)]:
                    if minute != minutes[-1] + 60:
                        break
                    minutes.append(minute)
                numbers = {title: number for number, title in self.titles().items()}
                title = dice.choice([*titles, None, "again"])
                where = ({"again": True} if title == "again" else {"out": True} if title is None
                         else {"piece": numbers[title]} if title in numbers else {"title": title})
                work_names.put(self.store, "acme", "person", [(minutes[0], minutes[-1] + 60)],
                               self.by, self.settings, self.now, "command", **where)
                for minute in minutes:
                    belongs[minute] = title
                    if title == "again":
                        del belongs[minute]
                rows, named = self.held("work_times"), self.titles()
                found = [(minute, named.get(row["work"])) for row in rows
                         for minute in range(row["start"], row["until"], 60)]
                self.assertEqual(len(found), len(dict(found)))
                self.assertEqual(dict(found), belongs)
                self.assertEqual(set(named), {row["work"] for row in rows} - {None})


if __name__ == "__main__":
    unittest.main()
