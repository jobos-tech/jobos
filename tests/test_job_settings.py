"""What a person sets for a job (`jobos.server.job_settings`): how it is kept, what is refused, and
the line that each change leaves in the record of changes."""

import contextlib
import sqlite3
import tempfile
import threading
import unittest
import zoneinfo
from pathlib import Path
from unittest import mock

from jobos.server import calendar_read, changes, job_settings
from jobos.server.job_settings import KINDS, Kind
from jobos.server.refused import Refused
from jobos.server.store import SCHEMA, Store
from tests.test_server_tasks import Clock

NONE = {"zone": None, "description": "", "person": "", "others": [], "style": "", "looks": 20}
SET = {"zone": "Nowhere/Town", "description": "A made-up job", "person": "Sam Example",
       "others": ["Sam", "S. Example"]}

READING = "the reading of meetings for statements"
NAMING = "the naming of each day's work"
CALENDAR = "the reading of your calendar"
PICTURES = "the picture tool for agents"


def switches(on: bool = False, pictures: bool = True) -> list[dict]:
    """What is said of the settings of a job that are on or off. `on` is that of the first, and
    `pictures` that of the last."""
    return [{"name": name, "words": words, "about": KINDS[name].about, "on": state,
             "daily": name in ("read_meetings", "name_work")}
            for name, words, state in (("read_meetings", READING, on), ("name_work", NAMING, False),
                                       ("read_calendar", CALENDAR, False),
                                       ("agent_pictures", PICTURES, pictures))]


UNSET = {**NONE, "read_meetings": False, "name_work": False, "read_calendar": False,
         "agent_pictures": True}
"""Every setting of a job for which nobody has set any."""


class SettingsCase(unittest.TestCase):
    """The jobs `acme` and `globex` in new records, on a computer whose database of time zones has
    two zones that are nowhere."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "records.sqlite3"
        self.clock = Clock()
        self.store = Store(self.path, clock=self.clock)
        self.addCleanup(lambda: self.store.close())
        for job in ("acme", "globex"):
            self.store.add_job(job)
        self.settings = self.store.job_settings
        zones = mock.patch.object(zoneinfo, "available_timezones",
                                  return_value={"Nowhere/Town", "Nowhere/Village", "UTC"})
        zones.start()
        self.addCleanup(zones.stop)

    def change(self, asked, job="acme", way="command", revision=None):
        return self.settings.change(job, asked, way, revision)

    def lines(self):
        """What the record of changes says of `acme`, the oldest first."""
        return [(line["way"], line["what"], line["name"])
                for line in reversed(self.store.changes.listed("acme"))]

    def rows(self, table="job_settings"):
        """The rows of a table as another program finds them in the file."""
        with contextlib.closing(sqlite3.connect(self.path)) as raw:
            return raw.execute(f"SELECT * FROM {table} ORDER BY 1, 2").fetchall()

    def refused(self, asked, sentence, code="bad_setting", status=400, **more):
        """That a change is refused so and leaves everything as it was."""
        before = self.rows(), self.rows("changes")
        with self.assertRaises(Refused) as caught:
            self.change(asked, **more)
        refusal = caught.exception
        self.assertEqual((refusal.status, refusal.code, str(refusal)), (status, code, sentence))
        self.assertEqual((self.rows(), self.rows("changes")), before)
        return refusal.more


class WhatIsKept(SettingsCase):
    def test_a_job_has_none_of_them_at_first(self):
        self.assertEqual(self.settings.all("acme"), UNSET)
        self.settings.all("acme")["others"].append("Sam")
        self.assertEqual(self.settings.all("acme"), UNSET, "one answer is not the next one's")
        self.assertEqual(self.settings.revision("acme"), 0)
        self.assertEqual([self.settings.changed("acme", name) for name in KINDS],
                         [None] * len(KINDS))

    def test_a_setting_is_set_changed_cleared_and_each_leaves_one_line_without_its_value(self):
        other = {"zone": "UTC", "description": "Another", "person": "Kim", "others": ["K."]}
        self.clock.step = 0.25          # so that no two questions for the time have one answer
        for name, kind in ((name, KINDS[name]) for name in SET):
            for value, what in ((SET[name], "setting_set"), (other[name], "setting_set"),
                                (None, "setting_cleared")):
                with self.subTest(name=name, value=value):
                    self.assertEqual(self.change({name: value}, way="page"), [name])
                    kept = kind.empty if value is None else value
                    self.assertEqual(self.settings.all("acme"), {**UNSET, name: kept})
                    line = self.store.changes.listed("acme", 1)[0]
                    self.assertEqual((line["way"], line["what"], line["name"]),
                                     ("page", what, kind.words))
                    self.assertEqual(self.settings.revision("acme"), line["number"])
                    self.assertEqual(self.settings.changed("acme", name), line["at"])
        self.assertEqual(len(self.store.changes.listed()), 12)
        said = repr(self.rows("changes"))
        for value in (*SET.values(), *other.values(), "Sam", "K."):
            self.assertNotIn(str(value), said)
        self.assertEqual((self.settings.all("globex"), self.settings.revision("globex")),
                         (UNSET, 0))

    def test_each_job_has_settings_of_its_own(self):
        self.change(SET)
        self.clock.now += 60
        self.change({"person": "Kim"}, job="globex")
        self.assertEqual(self.settings.all("acme"), {**UNSET, **SET})
        self.assertEqual(self.settings.all("globex"), {**UNSET, "person": "Kim"})
        self.assertEqual([self.settings.revision(job) for job in ("acme", "globex")], [4, 5])
        self.assertEqual(self.settings.changed("globex", "person"), self.clock.now)
        self.assertEqual(self.settings.changed("acme", "person"), self.clock.now - 60)
        self.assertIsNone(self.settings.changed("globex", "zone"))

    def test_several_are_set_in_one_go_and_named_in_the_order_in_which_they_are_shown(self):
        asked = dict(reversed(SET.items()))
        self.assertEqual(self.change(asked), ["zone", "description", "person", "others"])
        self.assertEqual(self.settings.all("acme"), {**UNSET, **SET})
        self.assertEqual(self.lines(), [("command", "setting_set", KINDS[name].words)
                                        for name in SET])
        moments = {self.settings.changed("acme", name) for name in SET}
        self.assertEqual(moments, {line["at"] for line in self.store.changes.listed("acme")})
        self.assertEqual(len(moments), 1)
        self.assertEqual(self.settings.revision("acme"), 4, "the number of the last line")

    def test_an_empty_text_and_an_empty_list_clear_a_setting(self):
        for empty in ({"zone": "", "description": "", "person": "  ", "others": []},
                      dict.fromkeys(SET)):
            self.change(SET)
            self.assertEqual(self.change(empty), list(SET))
            self.assertEqual(self.settings.all("acme"), UNSET)
            self.assertEqual(self.lines()[-4:], [("command", "setting_cleared", KINDS[name].words)
                                                 for name in SET])
            self.assertEqual([row[2] for row in self.rows()], [""] * 4)

    def test_spaces_at_the_ends_of_a_text_are_no_part_of_it(self):
        self.change({"zone": " UTC ", "description": "  A made-up job ", "person": "\u00a0Sam",
                     "others": ["Sam ", " S.  Example"]})
        self.assertEqual(self.settings.all("acme"), {
            **UNSET, "zone": "UTC", "description": "A made-up job", "person": "Sam",
            "others": ["Sam", "S.  Example"]})

    def test_a_setting_that_is_set_to_what_it_holds_leaves_no_line(self):
        self.assertEqual(self.change({"zone": None, "description": "", "others": []}), [])
        self.change(SET)
        before = self.rows(), self.rows("changes")
        same = {**SET, "zone": "nowhere/town", "person": " Sam Example"}
        self.assertEqual(self.change(same), [])
        self.assertEqual((self.rows(), self.rows("changes")), before)
        # Of several, those alone that differ are written.
        self.assertEqual(self.change({**SET, "person": "Kim"}), ["person"])
        self.assertEqual(self.lines()[4:], [("command", "setting_set", "your name")])

    def test_a_row_with_a_name_that_this_jobos_does_not_know_is_left_alone(self):
        row = ("acme", "of_a_later_jobos", "some value", 5.0, 70)
        with self.store.transaction() as db:
            db.execute("INSERT INTO job_settings VALUES (?, ?, ?, ?, ?)", row)
        self.assertEqual(self.settings.all("acme"), UNSET)
        self.change(SET)
        self.change(dict.fromkeys(SET))
        self.assertIn(row, self.rows())
        self.assertEqual(self.settings.revision("acme"), 70, "it is a setting of the job")


class WhatIsRefused(SettingsCase):
    def test_one_bad_setting_among_four_leaves_all_four_as_they_were(self):
        self.change({"person": "Kim"})
        for name, bad, sentence in (
                ("zone", "Nowhere", "no time zone is called Nowhere; names look like UTC or "
                                    "Region/City"),
                ("description", "a\nb", "the description is one line without control characters"),
                ("person", "x" * 61, "your name has 61 characters, and 60 are the most"),
                ("others", ["Sam", "Sam"], "Sam is among the other names twice")):
            with self.subTest(name=name):
                self.refused({**SET, name: bad}, sentence)
                self.assertEqual(self.settings.all("acme"), {**UNSET, "person": "Kim"})

    def test_a_text_with_a_line_break_and_one_over_its_bound_are_refused_with_a_sentence(self):
        for sign in "\n\r\t\0\x1b\x7f\x85\u2028\u2029\ud800":
            for name, whose in (("zone", "the time zone"), ("description", "the description"),
                                ("person", "your name"), ("others", "each of the other names")):
                for text in (f"UTC{sign}", f"a{sign}b"):
                    with self.subTest(name=name, text=text):
                        self.refused({name: [text] if name == "others" else text},
                                     f"{whose} is one line without control characters")
        for name, most, whose in (("description", 200, "the description"),
                                  ("person", 60, "your name"),
                                  ("others", 60, "one of the other names"),
                                  ("style", 500, "how you write")):
            with self.subTest(name=name):
                for count in (most + 1, most + 40):
                    text = "x" * count
                    self.refused({name: ["Sam", text] if name == "others" else text},
                                 f"{whose} has {count} characters, and {most} are the most")
                longest = "x" * most
                self.change({name: [longest] if name == "others" else f" {longest} "})
        self.assertEqual(len(self.settings.all("acme")["description"]), 200)

    def test_a_sixth_other_name_and_an_empty_one_are_refused(self):
        names = ["a", "b", "c", "d", "e"]
        self.refused({"others": [*names, "f"]}, "at most 5 other names are kept")
        self.refused({"others": ["Sam", " Sam "]}, "Sam is among the other names twice")
        self.refused({"others": ["Sam", " "]}, "one of the other names is empty")
        self.change({"others": names})
        self.assertEqual(self.settings.all("acme")["others"], names)

    def test_a_value_of_another_kind_is_refused(self):
        for name, sentence in (("zone", "the time zone is a text"),
                               ("description", "the description is a text"),
                               ("person", "your name is a text"),
                               ("others", "the other names are a list of texts")):
            for value in (5, True, {"a": "b"}, "Sam" if name == "others" else ["Sam"]):
                with self.subTest(name=name, value=value):
                    self.refused({name: value}, sentence)
        self.refused({"others": ["Sam", 5]}, "each of the other names is a text")

    def test_a_name_that_is_no_setting_is_refused_with_those_that_are(self):
        for name in ("name", "Zone", ""):
            self.refused({"person": "Sam", name: None}, f"there is no setting {name}; there are "
                                                        "zone, description, person, others, "
                                                        "style, looks, read_meetings, name_work, "
                                                        "read_calendar, agent_pictures")


class FromAnOlderRevision(SettingsCase):
    SENTENCE = "the settings of acme were changed since they were read"

    def test_a_save_from_an_older_revision_changes_nothing_and_gives_what_is_there(self):
        """As with two tabs that show the same settings: the second one to save has not seen what
        the first one saved."""
        self.change({"zone": "UTC", "person": "Sam"})
        both = self.settings.revision("acme")
        self.assertEqual(self.change({"person": "Kim"}, way="page", revision=both), ["person"])
        for asked in ({"person": "Pat"}, {"description": "A made-up job"}, {"zone": None}):
            for revision in (both, 0, both + 7):
                with self.subTest(asked=asked, revision=revision):
                    self.assertEqual(
                        self.refused(asked, self.SENTENCE, "changed_since", 409, way="page",
                                     revision=revision),
                        {"settings": {**NONE, "zone": "UTC", "person": "Kim"},
                         "switches": switches(), "revision": both + 1})
        self.assertEqual(self.change({"person": "Pat"}, revision=both + 1), ["person"])

    def test_the_first_setting_of_a_job_begins_from_0(self):
        self.change({"person": "Sam"}, job="globex")
        self.refused({"person": "Kim"}, self.SENTENCE, "changed_since", 409, revision=1)
        self.assertEqual(self.change({"person": "Kim"}, revision=0), ["person"])

    def test_what_would_change_nothing_is_let_through_from_every_revision(self):
        """An answer that was lost is asked for again, and the first request did it all."""
        self.assertEqual(self.change({"person": "Sam"}, revision=0), ["person"])
        for revision in (0, 1, 99):
            self.assertEqual(self.change({"person": "Sam"}, revision=revision), [])
        self.assertEqual(len(self.lines()), 1)

    def test_a_command_names_no_revision_and_holds_over_what_is_there(self):
        for person in ("Sam", "Kim", "Pat"):
            self.assertEqual(self.change({"person": person}), ["person"])


class ASwitch(SettingsCase):
    """A setting that is on or off, as the reading of meetings for statements is."""

    def test_a_switch_is_as_it_was_shipped_until_somebody_sets_it(self):
        self.assertIs(self.settings.all("acme")["read_meetings"], False)
        with mock.patch.dict(KINDS, read_meetings=Kind(READING, "", True, bool, "", switch=True)):
            self.assertIs(self.settings.all("acme")["read_meetings"], True)

    def test_its_line_says_which_way_it_went(self):
        for value, held, line in ((True, True, ("setting_set", f"{READING}: on")),
                                  (False, False, ("setting_set", f"{READING}: off")),
                                  (True, True, ("setting_set", f"{READING}: on")),
                                  (None, False, ("setting_cleared", f"{READING}: off"))):
            with self.subTest(value=value):
                self.assertEqual(self.change({"read_meetings": value}), ["read_meetings"])
                self.assertIs(self.settings.all("acme")["read_meetings"], held)
                self.assertEqual(self.lines()[-1], ("command", *line))
        self.assertEqual([changes.WHAT[what].format(name) for _, what, name in self.lines()], [
            f"set {READING}: on", f"set {READING}: off", f"set {READING}: on",
            f"cleared {READING}: off"])

    def test_it_is_kept_as_on_or_off_and_to_set_it_to_what_it_is_changes_nothing(self):
        self.assertEqual(self.change({"read_meetings": False}), [])
        self.change({"read_meetings": True})
        self.assertEqual([row[1:3] for row in self.rows()], [("read_meetings", "on")])
        self.assertEqual(self.change({"read_meetings": True}), [])
        self.change({"read_meetings": False})
        self.assertEqual([row[1:3] for row in self.rows()], [("read_meetings", "off")])
        self.assertEqual(self.change({"read_meetings": None}), [])

    def test_what_is_neither_true_nor_false_is_refused(self):
        for value in ("on", "", 1, 0, [], "true"):
            with self.subTest(value=value):
                self.refused({"read_meetings": value}, f"{READING} is on or off")


class InTheRecords(SettingsCase):
    def test_what_is_asked_within_a_transaction_is_part_of_it(self):
        """So a part that may write only while a switch is on asks for it where it writes, and
        nobody turns it off in between."""
        self.change({"person": "Sam"})
        with self.assertRaises(KeyError), self.store.transaction() as db:
            db.execute("UPDATE job_settings SET value = 'Kim', revision = 9, changed_at = 7.0")
            self.assertEqual(self.settings.all("acme")["person"], "Kim")
            self.assertEqual(self.settings.revision("acme"), 9)
            self.assertEqual(self.settings.changed("acme", "person"), 7.0)
            with contextlib.closing(sqlite3.connect(self.path, timeout=0)) as other, \
                    self.assertRaises(sqlite3.OperationalError):
                other.execute("DELETE FROM job_settings")
            raise KeyError
        self.assertEqual(self.settings.all("acme")["person"], "Sam")

    def test_what_is_there_is_read_once_nobody_else_can_change_it(self):
        """A command that comes between the request and its transaction is seen by it. By what was
        there before, the request would have changed nothing and would have passed."""
        begin, other = self.settings._transaction, Store(self.path)
        self.addCleanup(other.close)

        def once_the_other_is_done():
            other.job_settings.change("acme", {"person": "Kim"}, "command")
            return begin()

        with mock.patch.object(self.settings, "_transaction", once_the_other_is_done), \
                self.assertRaises(Refused) as caught:
            self.change({"person": None}, revision=0)
        self.assertEqual(caught.exception.more, {"settings": {**NONE, "person": "Kim"},
                                                 "switches": switches(), "revision": 1})

    def test_a_change_that_comes_while_the_settings_are_read_leaves_the_older_revision(self):
        """Whoever saves from it is refused, and does not write over what was not seen."""
        read = self.settings.all

        def once_somebody_changed_them(job):
            self.settings.all = read
            self.change({"person": "Kim"})
            return read(job)

        self.settings.all = once_somebody_changed_them
        seen = self.settings.shown("acme")
        self.assertEqual((seen["settings"]["person"], seen["revision"]), ("Kim", 0))
        self.refused({"person": "Pat"}, FromAnOlderRevision.SENTENCE, "changed_since", 409,
                     revision=seen["revision"])

    def test_a_question_waits_while_the_connection_of_the_records_is_in_use(self):
        done = threading.Event()

        def ask():
            self.settings.all("acme")
            done.set()

        thread = threading.Thread(target=ask)
        with self.store._lock:
            thread.start()
            self.assertFalse(done.wait(0.3), "a question went past the lock of the records")
        thread.join(30)
        self.assertTrue(done.is_set())

    def test_a_line_that_cannot_be_written_undoes_the_whole_change(self):
        self.change({"person": "Sam"})
        before = self.rows(), self.rows("changes")
        made, asked = changes.made, []

        def failing(*args):
            asked.append(args)
            if len(asked) == 3:
                raise sqlite3.OperationalError("the disk is full")
            return made(*args)

        with mock.patch.object(changes, "made", failing), \
                self.assertRaises(sqlite3.OperationalError):
            self.change({**SET, "person": "Kim"})
        self.assertEqual((self.rows(), self.rows("changes")), before)
        self.assertEqual(self.change({"person": "Kim"}), ["person"], "the records go on")

    def test_the_records_of_an_older_jobos_get_the_table_and_keep_their_form(self):
        with self.store.transaction() as db:
            db.execute("DROP TABLE job_settings")
        self.store.close()
        self.store = Store(self.path)
        self.store.job_settings.change("acme", {"zone": "UTC"}, "command")
        self.store.close()
        self.store = Store(self.path)
        self.assertEqual(self.store.job_settings.all("acme"), {**UNSET, "zone": "UTC"})
        self.assertIn(("schema", str(SCHEMA)), self.rows("meta"))

    def test_without_a_database_a_zone_is_kept_as_it_was_typed(self):
        with mock.patch.object(zoneinfo, "available_timezones", return_value=set()):
            self.change({"zone": "Elsewhere/Town"})
        self.assertEqual(self.settings.all("acme")["zone"], "Elsewhere/Town")


class TheWordsOfASetting(unittest.TestCase):
    def test_no_two_settings_share_their_words_or_their_option(self):
        for what in ("words", "option", "about"):
            said = [getattr(kind, what) for kind in KINDS.values()]
            self.assertEqual(len(set(said)), len(KINDS), said)
        self.assertEqual({name: kind.option for name, kind in KINDS.items()}, {
            "zone": "--zone", "description": "--description", "person": "--person",
            "others": "--also", "style": "--style", "looks": "--looks",
            "read_meetings": "--read-meetings", "name_work": "--name-work",
            "read_calendar": "--read-calendar", "agent_pictures": "--agent-pictures"})
        self.assertEqual({name: kind.empty for name, kind in KINDS.items()}, UNSET)
        self.assertEqual([name for name, kind in KINDS.items() if kind.switch],
                         ["read_meetings", "name_work", "read_calendar", "agent_pictures"])
        self.assertEqual(job_settings.KINDS["zone"].words, "the time zone")

    def test_the_sentence_about_the_reading_of_meetings_says_what_it_costs(self):
        self.assertEqual((KINDS["read_meetings"].words, KINDS["read_meetings"].about), (
            READING,
            "The daily pass then reads each new meeting of this job that lasts two hours at most "
            "for what was decided, promised and left open, and writes statements that wait for you "
            "to accept them. What you promised is on the list of your tasks from then on. It takes "
            "more of your agent's model each day, which the view AI usage counts."))

    def test_the_sentence_about_the_naming_of_work_says_what_it_reads_and_costs(self):
        self.assertEqual((KINDS["name_work"].words, KINDS["name_work"].about), (
            NAMING,
            "The daily pass then says which pieces of work the day went to, and the view Work and "
            "your agent have their hours. It reads the words of your screens for that, as it does "
            "for the record of the day, and takes a little more of your agent's model."))

    def test_the_sentence_about_the_calendar_says_how_often_and_what_it_costs(self):
        self.assertEqual((KINDS["read_calendar"].words, KINDS["read_calendar"].about), (
            CALENDAR,
            "Your agent then reads the week of your calendar off a picture of the screen by "
            "itself, twice a day at the most, when the calendar was in front for ten seconds. That "
            "takes a little of its model. It gets such a picture only while the picture tool for "
            "agents is on."))
        self.assertEqual((calendar_read.A_DAY, calendar_read.STOOD), (2, 10))

    def test_the_sentence_about_how_the_person_writes_gives_an_example(self):
        self.assertEqual((KINDS["style"].words, KINDS["style"].about), (
            "how you write",
            "In your words, on one line of 500 characters, such as: short, no greeting, English "
            "also to Germans. Your agent goes by it before anything else."))

    def test_the_sentence_about_the_pictures_says_what_an_agent_still_gets(self):
        self.assertEqual((KINDS["agent_pictures"].words, KINDS["agent_pictures"].about), (
            PICTURES,
            "An agent of this job can then ask for a picture of a screen at any moment. While it "
            "is off, an agent is told that you give it none, and can still read the words on the "
            "screens."))


if __name__ == "__main__":
    unittest.main()
