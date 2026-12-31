"""Preparing a meeting in the bot: which meetings can be chosen, what it asks before the agent
begins, what is shown of it, what fits a call that begins now, and the offer half an hour before.
The agent's part is in `tests/test_preparing.py`."""

import json
import threading
import unittest
from unittest import mock

from jobos import files
from jobos.server import live, preparing, run
from jobos.server.bot import bots, desk, preparation, telegram
from jobos.server.bot.preparation import Preparation
from tests import test_bot_calendar
from tests.bot_case import ADMIN, KEEPER, NAMES, OWNER, READER
from tests.calendar_case import COUNT, REVIEW, STAND_UP, WEEK, at, said, shifted

PREPARE = "Prepare a meeting"
SIZES = ["Join now", "Essentials: up to 3 points, 2 minutes", "Catch-up: up to 4 points, 4 minutes",
         "Standard: up to 5 points, 9 minutes", "Full: up to 7 points, 15 minutes"]
TEXT = "## Say\n- The count is over.\n  (note \"The count\": \"the count is over\")"


class Prepares:
    """Stands in for `preparing.Preparing`: each preparation has the same text, or fails with a
    sentence."""

    def __init__(self, store):
        self.store, self.why, self.fails, self.asked, self.stopped = store, "", "", [], 0
        self.begins = {}

    def hindered(self, job):
        return self.why

    def at(self, job):
        return self.begins.get(job)

    def prepare(self, job, title, start, about, size):
        self.asked.append((job, title, start, about, size))
        if self.fails:
            return preparing.Came(None, self.fails)
        return preparing.Came(self.store.preparations.keep(job, title, start, title, TEXT, [], 0))

    def stop(self, job):
        self.stopped += 1
        return self.stopped == 1


class Case(test_bot_calendar.Case):
    """The Monday of `calendar_case.WEEK`, at 08:50: the stand-up is at nine."""

    def features(self):
        self.agent = Prepares(self.store)
        self.part = Preparation(self.agent)
        return (self.part,)

    def opens(self, who=READER, *buttons):
        self.write(who, "/menu")
        for words in (PREPARE, *buttons):
            self.press(who, words)
        return self.last(who)

    def note(self, text, title="The count"):
        return self.store.notes.write("acme", {"kind": "fact", "title": title, "text": text})[0]


class WhichMeeting(Case):
    def test_those_to_come_with_their_times(self):
        self.keeps()
        shown = self.opens()
        self.assertEqual(shown.text, "Prepare a meeting\nYour agent looks into the record and "
                                     "writes what you can say, what you may be asked, and what is "
                                     "open.")
        self.assertEqual(shown.rows, [
            ["09:00 Stand-up"], ["Tue 10:30 Stock count, north"], ["Wed 14:00 Review of the count"],
            ["Thu 19:00 New Year at the lake"], ["Another meeting", "Join now"], ["Menu"]])

    def test_one_that_is_prepared_says_so_and_a_long_title_is_cut(self):
        self.keeps(said({**STAND_UP, "title": "a" * 41}, COUNT))
        [first, *_] = self.store.calendar.coming("acme", self.now)
        self.agent.prepare("acme", first["title"], first["start"], "", "full")
        self.assertEqual(self.opens().rows[:2], [[f"09:00 {'a' * 40} ..., prepared"],
                                                 ["Tue 10:30 Stock count, north"]])

    def test_one_that_is_not_in_the_calendar_is_found_again(self):
        """The text of a preparation goes from the chat with the next press under it."""
        self.keeps()
        for title in ("Call with Lee", *(f"{number} {'b' * 40}" for number in range(8))):
            self.now += 1
            self.agent.prepare("acme", title, None, "", "full")
        [first, *_] = self.store.calendar.coming("acme", self.now)
        self.agent.prepare("acme", first["title"], first["start"], "", "full")
        shown = self.opens()
        self.assertEqual(shown.rows[3:-2], [["Thu 19:00 New Year at the lake"]] + [
            [f"{number} {'b' * 38} ..., prepared"] for number in range(7, -1, -1)])
        self.press(READER, f"7 {'b' * 38} ..., prepared")
        self.assertEqual(self.last(READER).text.split("\n")[0], f"7 {'b' * 40}")
        self.assertEqual(self.last(READER).rows, [["Make it again"], ["Menu"]])

    def test_there_are_eight_at_the_most(self):
        self.keeps(said(*({**STAND_UP, "begin": f"{hour}:00", "end": f"{hour}:30"}
                          for hour in range(9, 19))))
        self.assertEqual([row[0] for row in self.opens().rows[:-2]],
                         [f"{hour:02}:00 Stand-up" for hour in range(9, 17)])

    def test_where_no_meeting_is_known(self):
        shown = self.opens()
        self.assertIn("JobOS knows of no meeting to come. It has them from your calendar, once "
                      "your agent has read a week of it: that is under Calendar.", shown.text)
        self.assertEqual(shown.rows, [["Another meeting", "Join now"], ["Menu"]])

    def test_who_has_it(self):
        self.keeps()
        for who in (OWNER, ADMIN, READER):
            self.assertIn("09:00 Stand-up", self.opens(who).buttons)
        self.write(KEEPER, "/menu")
        self.assertNotIn(PREPARE, self.last(KEEPER).buttons)
        self.assertEqual(self.press_data(KEEPER, "prep:"), bots.NOT_YOURS)

    def test_one_that_is_not_in_the_calendar_any_more(self):
        self.keeps()
        self.opens()
        self.keeps(said(COUNT), "2026-12-28T08:49")
        self.press(READER, "09:00 Stand-up")
        shown = self.last(READER)
        self.assertEqual(shown.text, preparation.NOT_THERE)
        self.assertEqual(shown.rows[0], ["Tue 10:30 Stock count, north"])


class WhatItAsks(Case):
    def setUp(self):
        super().setUp()
        self.keeps()

    def test_what_it_is_about_and_then_how_much(self):
        shown = self.opens(READER, "09:00 Stand-up")
        self.assertEqual(shown.text, "Stand-up\nWhat is it about? Write it here, or skip it.")
        self.assertEqual(shown.rows, [["Skip"], ["Cancel"]])
        self.write(READER, "  The north\nshelves ")
        shown = self.last(READER)
        self.assertEqual(shown.text, "Stand-up\nHow much? Your agent looks longer for more.")
        self.assertEqual([row[0] for row in shown.rows],
                         [*SIZES[:3], f"{SIZES[3]} (fits)", SIZES[4], "Menu"])
        self.press(READER, SIZES[1])
        self.assertEqual(self.agent.asked, [("acme", "Stand-up", at("2026-12-28T09:00"),
                                             "The north shelves", "essentials")])

    def test_skipping_that(self):
        self.opens(READER, "09:00 Stand-up", "Skip")
        self.write(READER, "What I write later is no answer to it.")
        self.assertNotIn("How much?", self.last(READER).text)
        self.opens(READER, "09:00 Stand-up", "Skip", f"{SIZES[3]} (fits)")
        self.assertEqual(self.agent.asked[0][3:], ("", "standard"))
        self.assertEqual(len(self.agent.asked), 1)

    def test_the_size_that_fits_the_time_that_is_left(self):
        for moment, fits in (("08:29", SIZES[4]), ("08:31", SIZES[3]), ("08:51", SIZES[2]),
                             ("08:57", SIZES[1]), ("08:59", SIZES[0]), ("09:05", SIZES[0])):
            self.now = at(f"2026-12-28T{moment}")
            with self.subTest(moment=moment):
                shown = self.opens(READER, "09:00 Stand-up", "Skip")
                self.assertEqual([words for words in shown.buttons if words.endswith("(fits)")],
                                 [f"{fits} (fits)"])

    def test_another_meeting(self):
        shown = self.opens(READER, "Another meeting")
        self.assertEqual(shown.text, "What is the title of the meeting?")
        self.write(READER, "Call  with\nLee")
        self.assertEqual(self.last(READER).text,
                         "Call with Lee\nWhat is it about? Write it here, or skip it.")
        self.write(READER, "The price")
        self.assertEqual([row[0] for row in self.last(READER).rows], [*SIZES, "Menu"])
        self.press(READER, SIZES[4])
        self.assertEqual(self.agent.asked, [("acme", "Call with Lee", None, "The price", "full")])

    def test_a_picture_is_no_answer(self):
        self.opens(READER, "Another meeting")
        self.write(READER, None, b"\xff\xd8\xff\xe0 a picture")
        self.assertEqual(self.last(READER).text, preparation.NO_WORDS)
        self.write(READER, "Call with Lee")
        self.write(READER, "a" * 600)
        self.press(READER, SIZES[4])
        self.assertEqual(self.agent.asked[0][1:4], ("Call with Lee", None, "a" * 500))

    def test_where_no_agent_can_be_asked(self):
        """That is said before anybody writes a title for nothing. The list stays, because what was
        prepared and Join now need no agent."""
        why = self.agent.why = "No agent has this job yet."
        shown = self.opens()
        self.assertTrue(shown.text.endswith(f"what is open.\n\n{why}"), shown.text)
        self.assertEqual(shown.rows[0], ["09:00 Stand-up"])
        for words in ("09:00 Stand-up", "Another meeting"):
            with self.subTest(words=words):
                asked = self.opens(READER, words)
                self.assertEqual((asked.text, asked.rows), (why, [["Menu"]]))
        self.opens()
        self.agent.why = ""
        self.press(READER, "Another meeting")
        self.assertEqual(self.last(READER).text, "What is the title of the meeting?")
        self.agent.why = why
        self.write(READER, "Call with Lee")
        self.assertEqual(self.last(READER).text, why)

    def test_a_choice_from_before_the_server_was_started_anew(self):
        shown = self.opens(READER, "09:00 Stand-up", "Skip")
        self.part._wanted.clear()
        self.press(READER, SIZES[1])
        self.assertEqual(self.last(READER).text, preparation.GONE)
        self.assertEqual(self.last(READER).rows[0], ["09:00 Stand-up"])
        self.press_data(READER, shown.buttons[SIZES[0]]["callback_data"], shown.number)
        self.assertEqual(self.last(READER).text.split("\n")[0], "Stand-up")    # by the calendar
        self.opens(READER, "09:00 Stand-up")
        self.part._wanted.clear()
        self.write(READER, "The shelves")
        self.assertEqual(self.last(READER).text, preparation.GONE)
        self.assertEqual(self.agent.asked, [])

    def test_a_choice_of_another_job_and_what_no_button_has(self):
        self.opens(READER, "09:00 Stand-up", "Skip")
        [name] = self.part._wanted
        self.part._wanted[name].job = "globex"
        for data in (f"prep:size:{name}:full", f"prep:skip:{name}"):
            self.press_data(READER, data, self.last(READER).number)
            self.assertEqual(self.last(READER).text, preparation.GONE)
        self.part._wanted[name].job = "acme"
        for data in (f"prep:size:{name}:huge", "prep:held:nowhere", "prep:again:nowhere",
                     "prep:what"):
            self.press_data(READER, data, self.last(READER).number)
            self.assertEqual(self.last(READER).text.split("\n")[0], PREPARE)
        self.assertEqual(self.agent.asked, [])

    def test_so_many_choices_are_held(self):
        with mock.patch.object(preparation, "HELD", 2):
            for _ in range(3):
                self.opens(READER, "09:00 Stand-up")
        self.assertEqual(len(self.part._wanted), 2)
        self.press(READER, "Skip")
        self.assertIn(SIZES[1], self.last(READER).buttons)


class WhatIsShown(Case):
    def setUp(self):
        super().setUp()
        self.keeps()

    def prepared(self, who=READER):
        return self.opens(who, "09:00 Stand-up", "Skip", SIZES[1])

    def test_it_comes_as_a_message_of_its_own(self):
        """An edited message makes no sound, and others can have come in these minutes."""
        self.held = True
        self.opens(READER, "09:00 Stand-up", "Skip")
        self.press(READER, SIZES[1])
        number = self.last(READER).number
        self.agent.prepare = mock.Mock(side_effect=lambda *given: self.seen.append(
            self.last(READER)) or preparing.Came(None, "It did not."))
        self.seen = []
        self.work()
        [waits] = self.seen
        self.assertEqual(waits.text, 'Your agent prepares "Stand-up". That takes up to 2 minutes, '
                                     "and what it wrote comes as a new message.")
        self.assertEqual((waits.number, waits.rows), (number, [["Stop"]]))
        before, came = self.chat(READER)[-2:]
        self.assertEqual((before.number, before.text, before.rows),
                         (number, 'Your agent is done with "Stand-up".', []))
        self.assertEqual((came.text, came.rows), ("It did not.", [[PREPARE, "Menu"]]))

    def test_one_that_was_stopped_is_not_said_to_be_done(self):
        self.agent.fails = f"{preparing.STOPPED}{preparing.STAYS}"
        self.opens(READER, "09:00 Stand-up", "Skip", SIZES[1])
        above, below = self.chat(READER)[-2:]
        self.assertEqual((above.text, above.rows), ('Stopped: "Stand-up".', []))
        self.assertEqual(below.text, "You stopped it. What was prepared before is still there.")

    def test_what_was_prepared(self):
        shown = self.prepared()
        self.assertEqual(shown.text, "Stand-up\nYour agent wrote this at 08:50. The quotes stand "
                                     "in the record, and what it made of them nobody has checked."
                                     "\n\nSay\n- The count is over.\n"
                                     "  (note \"The count\": \"the count is over\")")
        self.assertEqual(shown.marks, [("bold", "Stand-up"), ("bold", "Say")])
        self.assertEqual(shown.rows, [["Make it again"], ["Menu"]])
        self.now += 16 * 3600
        self.assertIn("08:50 yesterday", self.opened_again().text)

    def opened_again(self):
        """Another reader opens it from the list, as long as its meeting is to come."""
        with mock.patch.object(self.store.calendar, "coming", lambda *given, **more: [
                {"title": "Stand-up", "start": at("2026-12-28T09:00"), "end": None}]):
            return self.opens(ADMIN, "Mon 09:00 Stand-up, prepared"
                              if self.now > at("2026-12-29T00:00") else "09:00 Stand-up, prepared")

    def test_everybody_finds_it_and_asks_the_agent_nothing_for_that(self):
        self.prepared()
        self.assertEqual(self.opened_again().text.split("\n")[0], "Stand-up")
        self.assertEqual(len(self.agent.asked), 1)

    def test_making_it_again(self):
        self.prepared()
        self.press(READER, "Make it again")
        self.assertEqual(self.last(READER).text.split("\n")[1], preparation.WHAT)
        self.write(READER, "The count")
        self.press(READER, SIZES[2])
        self.assertEqual(self.agent.asked[1], ("acme", "Stand-up", at("2026-12-28T09:00"),
                                               "The count", "catch-up"))
        self.assertEqual(len(self.store.preparations.every("acme")), 1)

    def test_making_it_again_for_a_meeting_that_was_moved(self):
        """Also once its older time is over."""
        self.opens(READER, "09:00 Stand-up", "Skip", SIZES[1])
        self.keeps(said({**STAND_UP, "begin": "10:00", "end": "10:15"}), "2026-12-28T08:49")
        self.now = at("2026-12-28T09:30")
        self.opens(READER, "10:00 Stand-up, prepared")
        self.assertEqual(self.last(READER).text.split("\n")[0], "Stand-up, 2026-12-28 10:00")
        self.press(READER, "Make it again")
        self.press(READER, "Skip")
        self.press(READER, SIZES[1])
        self.assertEqual([asked[2] for asked in self.agent.asked],
                         [at("2026-12-28T09:00"), at("2026-12-28T10:00")])
        self.assertEqual(len(self.store.preparations.every("acme")), 1)

    def test_stopping_it(self):
        self.prepared()
        for says in ("Your agent is told to stop.", "That is over."):
            self.assertEqual(self.press_data(READER, "prep:stop"), says)

    def test_correcting_it(self):
        shown = self.prepared(ADMIN)
        self.assertEqual(shown.rows, [["Make it again", "Correct it"], ["Menu"]])
        self.press(ADMIN, "Correct it")
        self.assertEqual(self.last(ADMIN).text, preparation.FIX)
        self.write(ADMIN, "It is over since\nFriday.")
        self.assertTrue(self.last(ADMIN).text.endswith(
            "\n\nWhat you corrected\n- It is over since Friday."), self.last(ADMIN).text)
        [held] = self.store.preparations.every("acme")
        self.assertEqual(held["corrections"], ["It is over since Friday."])
        self.press(ADMIN, "Correct it")
        self.store.notes.remove("acme", held["note"])
        self.write(ADMIN, "Another.")
        self.assertEqual(self.last(ADMIN).text, "That preparation is not there any more.")

    def test_a_reader_corrects_nothing(self):
        self.prepared()
        [held] = self.store.preparations.every("acme")
        for data in (f"fix:{held['note']}", "fix:", "fix"):
            self.assertEqual(self.press_data(READER, f"prep:{data}"), bots.NOT_YOURS)
        self.opens(ADMIN, "09:00 Stand-up, prepared", "Correct it")
        self.store.people.give("acme", "owner", ADMIN, "subscriber")
        self.write(ADMIN, "I am no admin any more.")
        self.assertEqual(self.store.preparations.every("acme"), [held])


class JoinNow(Case):
    def test_what_fits_the_meeting_that_begins(self):
        """That of the calendar whose begin is the nearest, ten minutes before it at the most."""
        self.keeps(said({**COUNT, "day": "2026-12-28", "begin": "08:30", "end": "09:30"}, STAND_UP))
        self.note("The stock in the north is counted.")
        self.note("Every day at nine.", "Stand-up")
        for moment, title, shows in (("08:44", "Stock count, north", "The stock in the north"),
                                     ("08:49", "Stock count, north", "The stock in the north"),
                                     ("08:50", "Stand-up", "Every day at nine.")):
            self.now = at(f"2026-12-28T{moment}")
            with self.subTest(moment=moment):
                shown = self.opens(READER, "Join now")
                self.assertEqual(shown.text.split("\n")[0], title)
                self.assertIn(shows, shown.text)
        self.assertEqual(shown.rows, [["Menu"]])
        self.assertEqual(self.agent.asked, [])

    def test_what_it_says_of_each_record(self):
        self.note("The stock in the north is counted.")
        self.opens(READER, "Another meeting")
        self.write(READER, "Stock")
        self.press(READER, "Skip")
        self.press(READER, "Join now")
        self.assertEqual(self.last(READER).text,
                         "Stock\n\nThe count: The stock in the north is counted.\n"
                         "(fact, Monday 2026-12-28)")

    def test_where_nothing_fits(self):
        self.assertEqual(self.opens(READER, "Join now").text,
                         "Join now\nNothing is written down for this job yet.")
        self.note("The stock in the north is counted.")
        self.assertEqual(self.opens(READER, "Join now").text.split("\n")[:3],
                         ["Join now", "", "The count: The stock in the north is counted."])
        self.keeps()
        self.assertEqual(self.opens(READER, "Join now").text.split("\n")[:2],
                         ["Stand-up", "No record has a word of this title. These are the newest."])

    def test_what_was_prepared_for_it_is_a_button_away(self):
        self.keeps()
        self.agent.prepare("acme", "Stand-up", at("2026-12-28T09:00"), "", "full")
        shown = self.opens(READER, "Join now")
        self.assertEqual(shown.rows, [["What was prepared"], ["Menu"]])
        self.press(READER, "What was prepared")
        self.assertIn("- The count is over.", self.last(READER).text)


class TheOffer(Case):
    def looks(self, moment: str) -> None:
        self.now = at(moment)
        self.part.look(self.bots.desk("acme", "prep"))
        self.deliver()

    def offers(self, who=READER) -> list[str]:
        return [text for text in self.texts(who) if text.startswith("Shall")]

    def test_half_an_hour_before_and_once(self):
        self.keeps()
        for moment in ("08:29", "08:29:59"):
            self.looks(f"2026-12-28T{moment}")
            self.assertEqual(self.offers(), [])
        for moment in ("08:30", "08:31", "08:34:59", "08:35"):
            self.keeps(picture=f"2026-12-28T{moment}")
            self.looks(f"2026-12-28T{moment}")
            self.assertEqual(self.offers(), [
                "Shall your agent prepare you for this?\n09:00  Stand-up"])
        for who, count in ((OWNER, 1), (ADMIN, 1), (KEEPER, 0)):
            self.assertEqual(len(self.offers(who)), count)
        self.assertEqual(self.last(READER).rows, [["Prepare"], ["Menu"]])
        self.press(READER, "Prepare")
        self.assertIn(preparation.WHAT, self.last(READER).text)

    def test_none_comes_late(self):
        self.keeps()
        self.looks("2026-12-28T08:35")
        self.assertEqual(self.offers(), [])
        self.assertGreaterEqual(preparation.WINDOW, 2 * bots.LOOKS)

    def test_another_one_than_the_agent_is_at(self):
        self.keeps()
        self.agent.begins = {"acme": at("2026-12-28T08:45"), "globex": at("2026-12-28T09:00")}
        self.looks("2026-12-28T08:30")
        self.assertEqual(len(self.offers()), 1)

    def test_two_that_begin_at_the_same_moment(self):
        self.keeps(said(STAND_UP, {**REVIEW, "day": "2026-12-28", "begin": "09:00"}))
        self.looks("2026-12-28T08:30")
        self.assertEqual(self.offers(), ["Shall your agent prepare you for this?\n09:00  Review of "
                                         "the count\n09:00  Stand-up"])
        self.assertEqual(self.last(READER).rows, [["Prepare Review of the count"],
                                                  ["Prepare Stand-up"], ["Menu"]])

    def test_none_where_it_would_be_of_no_use(self):
        """It is prepared already or just now, no agent can do it, or its time is not sure."""
        self.keeps()
        self.agent.why = "No agent has this job yet."
        self.looks("2026-12-28T08:30")
        self.agent.why, self.agent.begins = "", {"acme": at("2026-12-28T09:00")}
        self.looks("2026-12-28T08:30")
        self.assertEqual(self.offers(), [])
        self.agent.begins.clear()
        self.agent.prepare("acme", "Stand-up", at("2026-12-28T09:00"), "", "full")
        self.looks("2026-12-28T08:30")
        self.store.job_settings.change("acme", {"zone": None}, "command")
        self.store.notes.remove("acme", self.store.preparations.every("acme")[0]["note"])
        self.looks("2026-12-28T08:30")
        self.assertEqual(self.offers(), [])
        self.store.job_settings.change("acme", {"zone": "UTC"}, "command")
        self.keeps(shifted(WEEK, 7), "2026-12-28T08:29")
        self.looks("2027-01-04T08:30")
        self.assertEqual(self.offers(), [])

    def test_the_switch(self):
        self.write(OWNER, "/menu")
        self.press(OWNER, "Settings")
        self.assertIn(desk.KINDS["prepare"].words, " ".join(self.last(OWNER).buttons))
        self.store.outbox.turn("acme", "prepare", False)
        self.keeps()
        self.looks("2026-12-28T08:30")
        self.assertEqual(self.offers(), [])


class TheServer(Case):
    def test_its_bots_prepare_meetings_and_a_call_has_the_text(self):
        """The key Brief of the chat of a call shows what was prepared for it."""
        files.write_json(self.dirs.config / "server.json",
                         {"listen": "127.0.0.1:0", "min_free_gb": 0})
        self.keeps()
        self.agent.prepare("acme", "Stand-up", at("2026-12-28T09:00"), "", "full")
        stop, ready, given = threading.Event(), threading.Event(), []
        meeting = run.meeting.Meeting
        with mock.patch.object(telegram, "ADDRESS", self.there.address), \
                mock.patch.object(run.meeting, "Meeting",
                                  lambda *a, **more: given.append(more) or meeting(*a, **more)):
            server = threading.Thread(target=run.serve, args=(self.dirs, None, stop, ready))
            server.start()
            self.addCleanup(server.join, 60)
            self.addCleanup(stop.set)
            self.assertTrue(ready.wait(60))
            self.there.writes(READER, "/menu", *NAMES[READER])
            self.there.waits_for(1, "sendMessage")
            text, none = (given[0]["brief"]("acme", float(at(f"2026-12-28T{begun}")))
                          for begun in ("08:58", "12:00"))
            stop.set()
            server.join(60)
        self.assertIn(PREPARE, self.last(READER).buttons)
        # This server has the clock of today, so it says the day as well.
        self.assertRegex(text, r"\A# Stand-up\nYour agent wrote this at 08:50 on 28 December.*\. "
                               r"The quotes stand in the record, and what it made of them nobody "
                               r"has checked\.\n\n## Say\n")
        self.assertTrue(text.endswith(TEXT))
        self.assertIsNone(none)


if __name__ == "__main__":
    unittest.main()
