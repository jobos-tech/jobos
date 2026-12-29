"""What is changed of a piece of work itself (`jobos.server.work_names.set_piece` and `join`), the
line that each change of the names leaves in the record of changes, and the setting by which the
daily pass gives names."""

import json
import re
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

from jobos.server import changes, job_settings, work_names
from tests import work_case
from tests.test_work_names import COUNT, MAIL, PHOTOGRAPHS, PLANNING, RULES, WROTE, NameCase

HIS = (403, "persons",
       "The person has set this himself, and no agent changes it. He can do so in the view Work of "
       "JobOS's page, or with `jobos server piece`.")
MONDAY = work_case.DAY - timedelta(days=1)


class ChangeCase(NameCase):
    def set(self, piece: int, writer: str = "person", **what) -> None:
        work_names.set_piece(self.store, "acme", writer, piece, self.by, self.now, "page", **what)

    def tell(self, piece: int, sentence: str, writer: str = "person", day=work_case.DAY) -> None:
        self.set(piece, writer, day=day, sentence=sentence)

    def joins(self, piece: int, into: int | None, writer: str = "person") -> None:
        work_names.join(self.store, "acme", writer, piece, into, self.now, "page")

    def row(self, piece: int) -> dict:
        [row] = [row for row in self.held("work") if row["id"] == piece]
        return row

    def lines(self) -> list[tuple[str, str, str]]:
        """The record of changes without that of the setting, the oldest first."""
        return [(line["way"], line["what"], line["name"])
                for line in reversed(self.store.changes.listed("acme"))
                if line["what"] != "setting_set"]

    def unchanged(self, ask) -> None:
        """That a request is no error, changes nothing and leaves no line."""
        before = self.names(), self.lines()
        self.now += 60
        ask()
        self.assertEqual((self.names(), self.lines()), before)


class ATitle(ChangeCase):
    def test_the_person_puts_his_in_the_place_of_the_agents(self):
        rules = self.piece("Rules", "09:02 09:48", "14:10 15:05", rests=["14:10 15:05"])
        before = self.row(rules)
        self.now += 60
        self.set(rules, title=f" {RULES} ")
        self.assertEqual(self.row(rules), {
            **before, "title": RULES, "was": "Rules", "writer": "person", "changed": self.now,
            "rests": json.dumps(self.times("09:02 09:48", "14:10 15:05"))})
        self.set(rules, title="Returns")
        self.assertEqual((self.row(rules)["title"], self.row(rules)["was"]), ("Returns", "Rules"))
        self.assertEqual(self.lines(), [("page", "work_renamed", str(rules))] * 2)

    def test_the_title_that_was_there_takes_it_back(self):
        """It is his now, and no agent is told that it was called otherwise."""
        rules = self.piece("Rules", "09:02 09:48")
        self.set(rules, title=RULES)
        self.set(rules, title="Rules")
        self.assertEqual([self.row(rules)[key] for key in ("title", "was", "writer")],
                         ["Rules", None, "person"])

    def test_it_rests_on_the_time_of_the_title_before_too(self):
        """That title is still kept, and came from a stretch that is in another piece by now. The
        deletion of that stretch takes it."""
        rules = self.piece("Rules", "13:45 13:54", "09:02 09:48")
        mail = self.piece(MAIL, "16:12 16:30")
        self.put("13:45 13:54", piece=mail)
        self.set(rules, title=RULES)
        self.assertEqual(json.loads(self.row(rules)["rests"]),
                         self.times("09:02 09:48", "13:45 13:54"))
        self.delete(work_case.at("13:46"), work_case.at("13:47"))
        self.assertEqual((self.row(rules)["title"], self.row(rules)["was"]), (RULES, None))

    def test_an_agent_changes_that_of_an_agent_and_none_of_the_person(self):
        rules = self.piece("Rules", "09:02 09:48")
        self.set(rules, "chat", title="Returns")
        self.assertEqual([self.row(rules)[key] for key in ("title", "was", "writer")],
                         ["Returns", None, "chat"])
        self.set(rules, title=RULES)
        for writer in ("chat", "mcp"):
            self.assertEqual(self.refused(lambda: self.set(rules, writer, title="Rules")), HIS)
        for writer, code in (("pass", "bad_work"), ("unattended", "unattended")):
            self.assertEqual(self.refused(lambda: self.set(rules, writer, title="Rules"))[1], code)

    def test_the_title_that_it_has(self):
        """It changes nothing, but that one of an agent becomes the person's own."""
        rules = self.piece(RULES, "09:02 09:48")
        self.unchanged(lambda: self.set(rules, "chat", title=RULES))
        self.set(rules, title=RULES)
        self.assertEqual((self.row(rules)["writer"], self.row(rules)["was"]), ("person", None))
        self.unchanged(lambda: self.set(rules, title=RULES))
        self.unchanged(lambda: self.set(rules, "chat", title=RULES))

    def test_a_title_of_another_piece(self):
        """Its own earlier one is none."""
        rules = self.piece(RULES, "09:02 09:48", was="Rules", writer="person")
        count = self.piece(COUNT, "12:25 13:20")
        self.assertEqual(self.known(lambda: self.set(count, title="booking rules for RETURNS")), (
            "A piece with this title is there already. The two can be made one.", rules))
        self.assertEqual(self.known(lambda: self.set(count, title="Rules")), (
            "A piece had this title before. The two can be made one.", rules))
        self.assertEqual(self.refused(lambda: self.set(count, "chat", title=RULES)), (
            409, "title_known", f"Piece {rules} has this title already: `{RULES}`. Give its number "
                                "if this goes on with it, or another title."))
        self.set(rules, title="Rules")

    def test_a_title_of_a_piece_that_is_one_with_it(self):
        """Of two that were joined, or of two that were joined to a third one, he can like the
        other title better. An agent that gives it is told the number of either."""
        count = self.piece(COUNT, "12:25 13:20")
        photographs = self.piece(PHOTOGRAPHS, "13:20 13:45")
        mail = self.piece(MAIL, "16:12 16:30")
        self.joins(photographs, count)
        self.set(count, title=PHOTOGRAPHS)
        self.joins(mail, count)
        self.set(photographs, "chat", title=MAIL)
        self.assertEqual(self.titles(), {count: PHOTOGRAPHS, photographs: MAIL, mail: MAIL})
        self.assertEqual(self.refused(lambda: self.put("13:45 13:54", title=MAIL,
                                                       writer="chat"))[1], "title_known")
        self.joins(mail, None)
        self.assertEqual(self.known(lambda: self.set(count, title=MAIL))[1], mail)

    def test_what_is_refused(self):
        rules = self.piece(RULES, "09:02 09:48")
        self.assertEqual(self.refused(lambda: self.set(rules, title="Wrote the rules.")), (
            400, "bad_title", "`Wrote the rules.` is not a title. A title is two to eight words "
                              "for what was worked on, such as `Booking rules for returns`, "
                              "without a period at its end."))
        self.assertEqual(self.refused(lambda: self.set(rules + 1, title="Rules"))[:2],
                         (404, "no_piece"))
        for what in ({}, {"day": work_case.DAY}, {"sentence": WROTE}):
            self.assertEqual(self.refused(lambda: self.set(rules, **what)), (
                400, "bad_work", "A piece of work is given another title, another sentence for a "
                                 "day, or is said to be work or none."))


class NoWork(ChangeCase):
    def test_a_piece_is_in_no_sum_of_work_until_he_takes_it_back(self):
        mail = self.piece(MAIL, "16:12 16:30")
        self.set(mail, counts=False)
        self.assertEqual(self.day()["sums"]["no_work"], 18)
        self.assertEqual([self.row(mail)[key] for key in ("counts", "counted", "changed")],
                         [0, "person", self.now])
        self.set(mail, counts=True)
        self.assertEqual(self.day()["sums"]["work"], 18)
        self.assertEqual(self.lines(), [("page", "work_uncounted", str(mail)),
                                        ("page", "work_counted", str(mail))])

    def test_an_agent_says_so_as_long_as_the_person_has_not(self):
        mail = self.piece(MAIL, "16:12 16:30")
        self.set(mail, "chat", counts=False)
        self.set(mail, "mcp", counts=True)
        self.set(mail, "chat", counts=False)
        self.unchanged(lambda: self.set(mail, "chat", counts=False))
        self.set(mail, counts=False)            # which makes it his
        self.assertEqual(self.row(mail)["counted"], "person")
        self.unchanged(lambda: self.set(mail, counts=False))
        self.unchanged(lambda: self.set(mail, "chat", counts=False))
        self.assertEqual(self.refused(lambda: self.set(mail, "chat", counts=True)), HIS)

    def test_what_counts_already(self):
        mail = self.piece(MAIL, "16:12 16:30")
        self.unchanged(lambda: self.set(mail, counts=True))


class ASentence(ChangeCase):
    def test_the_person_puts_his_in_the_place_of_the_agents(self):
        """For this day alone. It tells of all that the piece has on it."""
        rules = self.piece(RULES, "-1 13:20 15:00", "09:02 09:48", "14:10 15:05")
        self.sentence(rules, "Collected the rules.", "-1 13:20 15:00")
        self.sentence(rules, WROTE, "14:10 15:05")
        self.now += 60
        self.tell(rules, " Wrote it.\n")
        before, sentence = self.held("work_sentences")
        self.assertEqual(before["text"], "Collected the rules.")
        self.assertEqual({**sentence, "rests": json.loads(sentence["rests"])}, {
            "work": rules, "at": work_case.at("09:02"), "text": "Wrote it.", "writer": "person",
            "rests": self.times("09:02 09:48", "14:10 15:05"), "written": self.now})
        self.assertEqual(self.lines(), [("page", "work_told", str(rules))])

    def test_an_empty_one_takes_it_out(self):
        rules = self.piece(RULES, "09:02 09:48")
        self.sentence(rules, WROTE, "09:02 09:48")
        self.tell(rules, " ")
        self.assertEqual(self.said(), [])
        self.assertEqual(self.lines(), [("page", "work_told", str(rules))])
        self.unchanged(lambda: self.tell(rules, ""))

    def test_an_agent_changes_that_of_an_agent_and_none_of_the_person(self):
        rules = self.piece(RULES, "09:02 09:48")
        self.sentence(rules, WROTE, "09:02 09:48")
        self.tell(rules, "Wrote it.", "chat")
        self.assertEqual(self.said(), ["Wrote it."])
        self.unchanged(lambda: self.tell(rules, "Wrote it.", "mcp"))
        self.tell(rules, "Wrote it.")           # which makes it his
        self.unchanged(lambda: self.tell(rules, "Wrote it."))
        self.unchanged(lambda: self.tell(rules, "Wrote it.", "chat"))
        for sentence in ("Another.", ""):
            self.assertEqual(self.refused(lambda: self.tell(rules, sentence, "chat")), HIS)

    def test_of_joined_pieces_it_is_the_one_that_has_time_on_that_day(self):
        """So it goes with that time when the two are taken apart. Its own time comes first, also
        where the other was worked on before it."""
        count = self.piece(COUNT, "12:25 13:20", "-1 9:00 9:30")
        photographs = self.piece(PHOTOGRAPHS, "11:00 11:40", "-2 9:00 9:30")
        self.join(photographs, count)
        self.tell(count, "Counted.")
        self.tell(count, "Sorted.", day=work_case.DAY - timedelta(days=2))
        self.tell(photographs, "Photographed.")
        self.assertEqual([(row["work"], row["text"]) for row in self.held("work_sentences")],
                         [(count, "Counted."), (photographs, "Sorted."),
                          (photographs, "Photographed.")])
        self.assertEqual(self.lines()[1], ("page", "work_told", str(photographs)))
        self.assertEqual(self.refused(lambda: self.tell(photographs, "None.", day=MONDAY)), (
            400, "bad_work", f"Piece {photographs} has no time on 2026-03-09, so there is nothing "
                             "of which a sentence could tell."))

    def test_time_that_is_given_back_brings_the_sentence_of_its_day(self):
        """It went with the last minute of the day, and with it the whole piece where it had no
        other day."""
        rules, mail = self.piece(RULES, "-1 13:20 15:00", "09:02 09:48"), self.piece(
            MAIL, "16:12 16:30")
        for piece, title, span, where in ((rules, RULES, "09:02 09:48", {"piece": rules}),
                                          (mail, MAIL, "16:12 16:30", {"title": MAIL})):
            self.sentence(piece, f"Of {title}.", span)
            self.put(span, out=True)
            self.assertEqual(self.said(), [])
            back = self.put(span, sentence=f" Of {title}. ", **where)
            [sentence] = self.held("work_sentences")
            self.assertEqual((sentence["work"], sentence["text"], sentence["writer"],
                              json.loads(sentence["rests"])),
                             (back, f"Of {title}.", "person", self.times(span)))
            self.assertEqual(self.titles()[back], title)
            self.assertEqual(self.lines()[-2:], [("command", "work_put", str(back)),
                                                 ("command", "work_told", str(back))])
            self.tell(back, "")

    def test_a_sentence_that_comes_with_time(self):
        """It is held against the same rules, and nothing is written where it is refused."""
        rules = self.piece(RULES, "09:02 09:48")
        self.sentence(rules, "Mine.", "09:02 09:48", writer="person")
        self.put("09:56 10:25", piece=rules, sentence="")
        self.assertEqual(self.said(), ["Mine."])
        self.assertEqual(self.refused(lambda: self.put("10:25 11:00", piece=rules, writer="chat",
                                                       sentence=WROTE)), HIS)
        self.assertEqual(self.refused(lambda: self.put("10:25 11:00", piece=rules,
                                                       sentence="x" * 301))[:2],
                         (400, "bad_sentence"))
        for where in ({"out": True}, {"again": True}):
            self.assertEqual(self.refused(lambda: self.put("09:02 09:48", sentence=WROTE,
                                                           **where)), (
                400, "bad_work", "Time that is put into no piece has no sentence."))

    def test_what_is_refused(self):
        rules = self.piece(RULES, "09:02 09:48")
        self.assertEqual(self.refused(lambda: self.tell(rules, "x" * 301))[:2],
                         (400, "bad_sentence"))
        self.assertEqual(self.refused(lambda: self.tell(rules, WROTE, day=MONDAY))[:2],
                         (400, "bad_work"))


class Joined(ChangeCase):
    def setUp(self):
        super().setUp()
        self.count, self.photographs = self.piece(COUNT, "12:25 13:20"), self.piece(
            PHOTOGRAPHS, "13:20 13:45")
        self.mail = self.piece(MAIL, "16:12 16:30")

    def shown(self) -> dict[str, int]:
        return {one["title"]: one["minutes"] for one in self.day()["pieces"]}

    def test_a_piece_counts_to_another_until_it_is_taken_apart(self):
        """What was joined to the first goes with it."""
        self.joins(self.photographs, self.count)
        self.assertEqual(self.shown(), {COUNT: 80, MAIL: 18})
        self.joins(self.count, self.mail)
        self.assertEqual(self.shown(), {MAIL: 98})
        self.assertEqual([self.row(self.count)[key] for key in ("part_of", "joined", "changed")],
                         [self.mail, "person", self.now])
        self.joins(self.count, None)
        self.joins(self.photographs, None)
        self.assertEqual(self.shown(), {COUNT: 55, PHOTOGRAPHS: 25, MAIL: 18})
        self.assertEqual(self.lines(), [("page", what, str(piece)) for what, piece in (
            ("work_joined", self.photographs), ("work_joined", self.count),
            ("work_parted", self.count), ("work_parted", self.photographs))])

    def test_it_can_be_joined_to_another_one_instead(self):
        self.joins(self.photographs, self.count)
        self.joins(self.photographs, self.mail)
        self.assertEqual(self.shown(), {COUNT: 55, MAIL: 43})

    def test_a_circle_is_refused(self):
        self.joins(self.photographs, self.count)
        for piece, into, said in (
                (self.count, self.photographs,
                 f"Piece {self.photographs} is joined to {self.count} already, so {self.count} "
                 "cannot be joined to it."),
                (self.count, self.count, "A piece of work cannot be joined to itself.")):
            self.assertEqual(self.refused(lambda: self.joins(piece, into)),
                             (400, "bad_work", said))
        self.joins(self.count, self.mail)
        self.assertEqual(self.refused(lambda: self.joins(self.mail, self.photographs))[1:], (
            "bad_work", f"Piece {self.photographs} is joined to {self.mail} already, so "
                        f"{self.mail} cannot be joined to it."))

    def test_pieces_that_are_not_there(self):
        for piece, into in ((99, self.count), (self.count, 99), (99, None)):
            self.assertEqual(self.refused(lambda: self.joins(piece, into)), (
                404, "no_piece", "This job has no piece of work 99. Its pieces are listed under "
                                 "`pieces`."))

    def test_an_agent_joins_and_parts_what_the_person_has_not(self):
        self.joins(self.photographs, self.count, "chat")
        self.unchanged(lambda: self.joins(self.photographs, self.count, "chat"))
        self.joins(self.photographs, None, "mcp")
        self.joins(self.photographs, self.count, "chat")
        self.joins(self.photographs, self.count)            # which makes it his
        self.assertEqual(self.row(self.photographs)["joined"], "person")
        self.unchanged(lambda: self.joins(self.photographs, self.count))
        self.unchanged(lambda: self.joins(self.photographs, self.count, "chat"))
        for into in (None, self.mail):
            self.assertEqual(self.refused(lambda: self.joins(self.photographs, into, "chat")), HIS)
        self.joins(self.photographs, None)
        self.assertEqual(self.refused(lambda: self.joins(self.photographs, self.count, "chat")),
                         HIS)
        self.assertEqual(self.refused(lambda: self.joins(self.mail, self.count, "pass"))[1],
                         "bad_work")

    def test_a_piece_that_is_joined_to_none_stays_so(self):
        self.unchanged(lambda: self.joins(self.mail, None))


class TheRecordOfChanges(ChangeCase):
    def test_the_names_of_an_agent_leave_one_line_with_the_day(self):
        self.name(self.entry("09:02 09:48", title=RULES), self.entry("10:25 11:00", title=PLANNING),
                  self.entry("08:00 08:10", title=COUNT), left=("13:45 13:54",))
        self.assertEqual(self.lines(), [("program", "work_named", "2026-03-10")])

    def test_names_that_are_all_refused_leave_none(self):
        self.name(self.entry("08:00 08:10", title=COUNT), left=("13:45 13:54",))
        self.assertEqual(self.lines(), [])

    def test_time_that_is_put_elsewhere(self):
        """With the piece that has it now, or with each out of which it was taken, or with the day
        where it was in none."""
        rules, mail = self.piece(RULES, "09:02 09:48"), self.piece(MAIL, "16:12 16:30")
        self.put("13:45 13:54", piece=mail)
        chairs = self.put("11:00 11:10", title="Chairs for the garden")
        self.put("09:02 09:10", "16:12 16:20", out=True)
        self.put("12:25 12:30", out=True)
        self.put("12:25 12:30", again=True)
        self.put("09:20 09:30", again=True)
        self.assertEqual(self.lines(), [("command", what, str(name)) for what, name in (
            ("work_put", mail), ("work_put", chairs), ("work_taken", rules), ("work_taken", mail),
            ("work_left", work_case.DAY), ("work_left", work_case.DAY), ("work_taken", rules))])
        for more in ({"piece": mail}, {"again": True}):
            span = "13:45 13:54" if "piece" in more else "12:25 12:30"
            self.unchanged(lambda: self.put(span, **more))

    def test_no_line_has_a_title_or_a_sentence(self):
        rules = self.piece("Rules", "09:02 09:48")
        self.set(rules, title=RULES)
        self.tell(rules, WROTE)
        self.put("13:45 13:54", title="Chairs for the garden")
        said = repr(self.held("changes"))
        for word in (RULES, "Rules", WROTE, "Chairs"):
            self.assertNotIn(word, said)

    def test_the_sentences_in_which_they_are_printed(self):
        said = {"work_named": "named the work of 2026-03-10",
                "work_renamed": "renamed the piece of work 14",
                "work_told": "changed the sentence of the piece of work 14",
                "work_joined": "joined the piece of work 14",
                "work_parted": "parted the piece of work 14",
                "work_put": "put time into the piece of work 14",
                "work_taken": "took time out of the piece of work 14",
                "work_left": "left time of 2026-03-10 in no piece of work",
                "work_uncounted": "said that the piece of work 14 is no work",
                "work_counted": "said that the piece of work 14 is work"}
        self.assertEqual({what: changes.WHAT[what].format("2026-03-10" if "2026" in words else 14)
                          for what, words in said.items()}, said)
        self.assertEqual({what for what in changes.WHAT if what.startswith("work_")}, set(said))

    def test_the_page_says_every_change_in_the_words_of_the_command(self):
        script = (Path(changes.__file__).parent / "pagefiles" / "settings.js").read_text(
            encoding="utf-8")
        listed = script.partition("const CHANGED = {")[2].partition("};")[0]
        self.assertEqual(dict(re.findall(r'^  (\w+): "([^"]*)",?$', listed, re.M)), changes.WHAT)

    def test_a_change_whose_line_cannot_be_written_is_not_made(self):
        rules = self.piece("Rules", "09:02 09:48")
        before = self.names()
        for ask in (lambda: self.set(rules, title=RULES), lambda: self.joins(rules, None) or 1 / 0,
                    lambda: self.put("09:02 09:10", out=True)):
            with mock.patch.object(changes, "made", side_effect=ZeroDivisionError), \
                    self.assertRaises(ZeroDivisionError):
                ask()
            self.assertEqual(self.names(), before)


class TheSetting(ChangeCase):
    def test_it_is_off_until_somebody_turns_it_on(self):
        kind = job_settings.KINDS["name_work"]
        self.assertEqual((kind.empty, kind.switch, kind.option), (False, True, "--name-work"))
        self.store.add_job("globex")
        self.assertIs(self.store.job_settings.all("globex")["name_work"], False)


if __name__ == "__main__":
    unittest.main()
