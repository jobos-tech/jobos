"""What a deletion takes of the replies to colleagues (`jobos.server.forgetting`): which of them
rest on what goes, what is left of such a reply and of its task, and what can still be read of it in
the files of the records."""

import json
import unittest

from jobos import ring
from jobos.server import deletion, forgetting
from tests.forgetting_case import (ASKED, CHAT, OTHER_CHAT, P, SINCE, T0, Case, heard, own, said,
                                   shown)
from tests.statements_case import CREW, PILOT

HIS = ("what", "missing", "to_do", "deadline", "note", "whom")
"""What somebody wrote of a task that goes with the words of a reply to it."""


class WhichGo(Case):
    """The meeting has nine recordings of five minutes. Second 701 lies in the third."""

    def setUp(self):
        super().setUp()
        self.meeting = self.met()
        self.asked = self.task()

    def test_the_words_of_a_reply_go_with_the_recording_that_it_quotes(self):
        self.reply(self.asked, heard(self.meeting, 701), text="On the 23rd.", label="Short",
                   loose='["23rd"]', back="Shorter, please.", back_at=5.0, wrong_at=6.0)
        [before], self.now = self.drafts(self.asked), self.now + 60
        self.assertEqual(self.gone(self.meeting, 701)["replies"], 1)
        self.assertEqual(self.drafts(self.asked), [
            {**before, "text": "", "label": "", "loose": "[]", "back": "", "state": "superseded",
             "replaced_at": self.now, "gone_at": self.now}])
        self.assertEqual(self.rows("draft_sources"), [])

    def test_the_task_stays_with_the_message_and_is_the_persons(self):
        self.reply(self.asked, heard(self.meeting, 701))
        self.says(self.asked, what="Whether the returns count", missing="The day",
                  to_do="Ask Ada", deadline="2026-03-20", whom="Ada Example", note="Two sources")
        before, messages = self.of(self.asked), self.rows("messages")
        self.now += 60
        self.gone(self.meeting, 701)
        self.assertEqual(self.of(self.asked), {
            **before, "state": "yours", "lost_at": self.now, "what": "", "missing": "",
            "to_do": "", "deadline": None, "note": "", "whom": ""})
        self.assertEqual((before["text"], self.rows("messages")), (ASKED, messages))

    def test_a_reply_that_rests_on_other_time_stays_as_it_is(self):
        """Nor does a look at the plan take anything."""
        self.reply(self.asked, heard(self.meeting, 970))
        self.says(self.asked, what="Whether the returns count")
        before = [self.rows(table) for table in ("tasks", "drafts", "draft_sources")]
        moment = int(self.meeting["start"])
        self.assertEqual(self.plan(moment + 970, moment + 971)["replies"], 1)
        self.assertEqual(self.gone(self.meeting, 701)["replies"], 0)
        self.assertEqual([self.rows(table) for table in ("tasks", "drafts", "draft_sources")],
                         before)

    def test_one_that_quotes_a_screen_goes_with_the_picture_and_not_with_the_sound(self):
        first = T0 + 20 * P
        for start, track in ((first, ring.VIDEO), (first + P, ring.AUDIO)):
            self.deliver(self.client, start, start + P - 1, track)
        self.reply(self.asked, shown(self.client, first + P + 100.0))
        self.assertEqual(self.delete(first + P + 90, first + P + 110)["replies"], 0)
        other = self.task(2)
        self.reply(other, shown(self.client, first + 100.0))
        self.assertEqual(self.delete(first + 90, first + 91)["replies"], 1)
        self.assertEqual((self.texts(self.asked), self.texts(other)),
                         (["It did, all of them."], [""]))

    def test_words_of_a_transcript_made_as_a_whole_can_have_been_said_earlier(self):
        self.reply(self.asked, heard(self.meeting, 970, earliest=self.meeting["start"]))
        self.assertEqual(self.gone(self.meeting, 701)["replies"], 1)

    def test_one_that_rests_on_a_record_of_the_meeting_goes_with_the_record(self):
        note = self.written("meeting", "The pilot", meeting=self.meeting["id"],
                            input=self.meeting["sound"])
        self.reply(self.asked, {"kind": "note", "note": note["id"], "quote": "What was said."})
        self.assertEqual(self.gone(self.meeting, 10, keep_notes=True)["replies"], 0)
        self.assertEqual(self.gone(self.meeting, 701)["replies"], 1)

    def test_one_that_rests_on_the_recordings_goes_also_where_the_records_are_kept(self):
        self.reply(self.asked, heard(self.meeting, 701))
        self.assertEqual(self.gone(self.meeting, 701, keep_notes=True)["replies"], 1)
        self.assertEqual(self.texts(self.asked), [""])

    def test_one_that_rests_on_the_record_of_a_day_goes_where_the_owner_names_that_day(self):
        day = self.written("day", "Saturday", day="2026-03-14")["id"]
        self.reply(self.asked, {"kind": "note", "note": day, "quote": "What was said."})
        self.assertEqual(self.gone(self.meeting, 701)["replies"], 0)
        self.assertEqual(self.gone(self.meeting, 970, day_notes=[day])["replies"], 1)

    def test_one_that_rests_on_a_statement_goes_with_the_statement(self):
        pilot, crew = self.stated(self.meeting, PILOT, CREW)
        other = self.task(2)
        for task, one in ((self.asked, pilot), (other, crew)):
            self.reply(task, {"kind": "statement", "statement": one["id"], "quote": one["text"]})
        self.assertEqual(self.gone(self.meeting, 970, keep_notes=True)["replies"], 0)
        self.assertEqual(self.gone(self.meeting, 701)["replies"], 1)
        self.assertEqual((self.texts(self.asked), self.texts(other)),
                         ([""], ["It did, all of them."]))

    def test_one_that_quotes_the_chat_alone_stays(self):
        self.reply(self.asked, {"kind": "chat", "message": str(SINCE + 1), "quote": ASKED,
                                "at": self.meeting["start"] + 701.0})
        self.assertEqual(self.delete(T0, T0 + 9 * P)["replies"], 0)
        self.assertEqual(self.texts(self.asked), ["It did, all of them."])

    def test_a_recorded_computer_takes_them_as_well(self):
        self.reply(self.asked, heard(self.meeting, 701))
        moment = int(self.meeting["start"]) + 701
        self.assertEqual(self.asks(self.client, moment, moment + 1)["replies"], 1)
        self.assertEqual(self.texts(self.asked), [""])

    def test_a_deletion_of_one_job_leaves_the_replies_of_another(self):
        self.store.add_job("globex")
        note = self.written("meeting", "The pilot", meeting=self.meeting["id"],
                            input=self.meeting["sound"])["id"]
        other = self.task(job="globex")
        self.reply(other, {"kind": "note", "note": note, "quote": "What was said."}, job="globex")
        self.reply(self.asked, {"kind": "note", "note": note, "quote": "What was said."})
        self.assertEqual(self.gone(self.meeting, 701)["replies"], 1)
        self.assertEqual((self.texts(self.asked), self.texts(other)),
                         ([""], ["It did, all of them."]))


class WhatGoesWithIt(Case):
    def setUp(self):
        super().setUp()
        self.meeting = self.met()
        self.asked = self.task()
        self.lost, self.kept = heard(self.meeting, 701), heard(self.meeting, 970)

    def test_a_later_round_goes_too_and_an_earlier_one_stays(self):
        """A later one was written from the one before, and can hold its words without naming what
        these rest on."""
        self.reply(self.asked, self.kept, text="First.")
        self.reply(self.asked, self.kept, self.lost, text="Second.")
        self.reply(self.asked, self.kept, text="Third.")
        self.assertEqual(self.gone(self.meeting, 701)["replies"], 2)
        self.assertEqual((self.texts(self.asked), self.sources(self.asked)),
                         (["First.", "", ""], [1]))

    def test_of_two_rounds_that_rest_on_it_the_earlier_one_counts(self):
        for text in ("First.", "Second."):
            self.reply(self.asked, self.lost, text=text)
        self.assertEqual(self.gone(self.meeting, 701)["replies"], 2)
        self.assertEqual((self.texts(self.asked), self.sources(self.asked)), (["", ""], []))

    def test_what_is_missing_or_to_be_done_goes_with_what_it_rests_on(self):
        """Whether it was written before a reply or after it is noted nowhere, so all go."""
        self.rests(self.asked, 0, self.lost)
        self.says(self.asked, "yours", missing="The day of the pilot")
        self.reply(self.asked, self.kept, text="First.")
        self.assertEqual(self.gone(self.meeting, 701)["replies"], 1)
        self.assertEqual((self.texts(self.asked), self.sources(self.asked)), ([""], []))

    def test_what_rests_on_a_reply_that_goes_is_gone_with_what_was_said_of_the_task(self):
        self.reply(self.asked, self.lost)
        self.rests(self.asked, 0, self.kept)
        self.gone(self.meeting, 701)
        self.assertEqual(self.sources(self.asked), [])

    def test_the_parts_lose_what_was_said_of_them_and_go_where_the_task_goes(self):
        """One reply can answer several messages. It is that of the task that leads them."""
        part, other = self.task(2), self.task(3)
        self.reply(part, self.kept, text="An earlier one.")
        for one in (part, other):
            self.says(one, "ready", what="Whether the returns count", missing="The day")
            self.rests(one, 0, self.kept)
        self.says(part, "ready", part_of=self.asked)
        self.reply(self.asked, self.lost)
        self.assertEqual(self.gone(self.meeting, 701)["replies"], 1)
        taken, stays = self.of(part), self.of(other)
        self.assertEqual([taken[name] for name in ("state", "what", "missing", "lost_at")],
                         ["yours", "", "", self.now])
        self.assertEqual([stays[name] for name in ("state", "what", "missing", "lost_at")],
                         ["ready", "Whether the returns count", "The day", None])
        self.assertEqual((self.texts(part), self.sources(part), self.sources(other)),
                         (["An earlier one."], [1], [0]))

    def test_a_reply_to_several_goes_with_an_earlier_one_to_a_part_of_them(self):
        """Whoever wrote it had the earlier one before them."""
        part, sibling = self.task(2), self.task(3)
        self.reply(part, self.lost, text="An earlier one.")
        self.reply(self.asked, self.kept, text="For all three.")
        for one in (part, sibling):
            self.says(one, "ready", part_of=self.asked, what="Whether the returns count")
        self.assertEqual(self.gone(self.meeting, 701)["replies"], 2)
        self.assertEqual((self.texts(part), self.texts(self.asked), self.sources(self.asked)),
                         ([""], [""], []))
        self.assertEqual([(self.of(one)["state"], self.of(one)["what"])
                          for one in (self.asked, part, sibling)], [("yours", "")] * 3)

    def test_a_reply_to_several_stays_where_none_of_them_rests_on_what_goes(self):
        part, another = self.task(2), self.task(3)
        self.reply(part, self.kept, text="An earlier one.")
        self.reply(self.asked, self.kept, text="For both.")
        self.says(part, "ready", part_of=self.asked, what="Whether the returns count")
        self.reply(another, self.lost)
        gone = self.gone(self.meeting, 701)
        self.assertEqual((gone["replies"], gone["plan"]["replies"]["of"]), (1, [another]))
        self.assertEqual((self.texts(part), self.texts(self.asked), self.of(part)["what"]),
                         (["An earlier one."], ["For both."], "Whether the returns count"))

    def test_a_reply_that_was_sent_stays_sent(self):
        self.now = (SINCE + 60_000) / 1000
        self.reply(self.asked, self.lost, text="It did, all of the returns of March.")
        self.comes(own(120_000, "It did, all of the returns of March."))
        [sent], task = self.drafts(self.asked), self.of(self.asked)
        self.assertEqual((sent["state"], task["state"], task["why"]), ("sent", "closed", "sent"))
        self.gone(self.meeting, 701)
        [now] = self.drafts(self.asked)
        self.assertEqual(now, {**sent, "text": "", "gone_at": self.now})
        self.assertEqual(self.of(self.asked), {**task, "lost_at": self.now})
        self.assertIn("It did, all of the returns of March.",
                      [message["text"] for message in self.rows("messages")])

    def test_one_who_is_waited_for_stays_named(self):
        self.reply(self.asked, self.lost, state="sent")
        self.says(self.asked, "waiting", whom="Ada Example", what="Whether the returns count")
        self.gone(self.meeting, 701)
        task = self.of(self.asked)
        self.assertEqual((task["state"], task["whom"], task["what"]),
                         ("waiting", "Ada Example", ""))

    def test_a_task_that_was_set_aside_does_not_come_back_with_an_empty_reply(self):
        """He wrote in the chat himself, which can be the answer, and deletes that message later:
        the reply that waited until then would await him again, without a word."""
        self.now = (SINCE + 60_000) / 1000
        self.reply(self.asked, self.lost)
        mine = own(120_000, "Something else altogether.")
        self.comes(mine)
        self.assertEqual((self.of(self.asked)["state"], self.of(self.asked)["was"]),
                         ("aside", "ready"))
        self.gone(self.meeting, 701)
        self.assertEqual(self.of(self.asked)["state"], "aside")
        self.comes({**mine, "author": "", "text": "", "gone": True})
        self.assertEqual((self.of(self.asked)["state"], [draft["state"]
                                                         for draft in self.drafts(self.asked)]),
                         ("yours", ["superseded"]))

    def test_other_places_where_a_task_stood_are_kept(self):
        self.reply(self.asked, self.lost)
        self.says(self.asked, "aside", why="own_words", was="waiting")
        self.gone(self.meeting, 701)
        self.assertEqual((self.of(self.asked)["was"], self.of(self.asked)["why"]),
                         ("waiting", "own_words"))


class WhatIsCounted(Case):
    def setUp(self):
        super().setUp()
        self.meeting = self.met()
        self.asked = self.task()
        self.lost, self.kept = heard(self.meeting, 701), heard(self.meeting, 970)

    def would(self) -> dict:
        """What a deletion of the third recording would take, and what it could not tell."""
        rows = [self.store.segment(self.client.id, row["name"]) for row in self.recordings(
                self.meeting) if row["start"] == self.meeting["start"] + 2 * P]
        with self.store.transaction() as db:
            return forgetting.gone_with(db, "acme", rows, [], [])

    def replied(self) -> dict:
        """How much that is."""
        gone = self.would()
        return {"replies": gone["replies"], "tasks": len(gone["tasks"]),
                "unnamed": gone["unnamed"]}

    def test_the_choices_of_one_round_are_one_reply(self):
        self.choice(self.asked, self.reply(self.asked, self.lost), "On Friday.")
        self.reply(self.task(2), self.lost, self.lost)
        self.assertEqual(self.replied(), {"replies": 2, "tasks": 0, "unnamed": 0})
        self.assertEqual(self.gone(self.meeting, 701)["replies"], 2)
        self.assertEqual(self.texts(self.asked), ["", ""])

    def test_what_was_said_of_a_task_without_a_reply_is_counted_by_itself(self):
        self.rests(self.asked, 0, self.lost)
        self.says(self.asked, "yours", to_do="Ask Ada for the day")
        self.reply(self.task(2), self.lost)
        self.assertEqual(self.replied(), {"replies": 1, "tasks": 1, "unnamed": 0})
        self.gone(self.meeting, 701)
        self.assertEqual((self.of(self.asked)["to_do"], self.of(self.asked)["lost_at"]),
                         ("", self.now))

    def test_a_reply_that_names_nothing_is_counted_and_stays(self):
        """Also where the one before it, which stays, names something."""
        self.reply(self.asked, self.kept, text="No.")
        self.reply(self.asked, text="Yes.")
        for number, source in ((2, self.kept), (3, {"kind": "chat", "message": "1", "quote": "x"}),
                               (4, self.lost)):
            self.reply(self.task(number), source)
        self.assertEqual(self.replied(), {"replies": 1, "tasks": 0, "unnamed": 1})
        self.gone(self.meeting, 701)
        self.assertEqual(self.texts(self.asked), ["No.", "Yes."])

    def test_one_that_goes_with_an_earlier_one_is_not_among_those_that_stay(self):
        self.reply(self.asked, self.lost)
        self.reply(self.asked)
        self.assertEqual(self.replied(), {"replies": 2, "tasks": 0, "unnamed": 0})

    def test_one_whose_words_are_gone_is_counted_no_more(self):
        """And it keeps the moment at which they went, also where an earlier one goes later."""
        self.reply(self.asked, self.kept)
        self.reply(self.asked, self.lost, self.kept)
        self.gone(self.meeting, 701)
        first, self.now = self.now, self.now + 60
        self.assertEqual(self.replied(), {"replies": 0, "tasks": 0, "unnamed": 0})
        self.assertEqual(self.gone(self.meeting, 970)["replies"], 1)
        self.assertEqual([draft["gone_at"] for draft in self.drafts(self.asked)],
                         [self.now, first])

    def test_another_job_is_not_counted(self):
        self.store.add_job("globex")
        self.reply(self.task(job="globex"), job="globex")
        self.assertEqual(self.replied(), {"replies": 0, "tasks": 0, "unnamed": 0})

    def test_what_was_said_of_a_task_and_names_nothing_is_counted_and_stays(self):
        """An agent alone says what is asked, what is missing and what is to be done. The note can
        be the person's as well, and nothing in the records tells whose it is."""
        said = {"what": "Whether May counts", "missing": "The day", "to_do": "Ask Ada",
                "note": "Nobody asks anything"}
        tasks = {name: self.task(number) for number, name in enumerate(said, 2)}
        for counted, (name, task) in enumerate(tasks.items(), 1):
            open = name in ("missing", "to_do")
            self.says(task, *(["yours"] if open else ["closed"]), **{name: said[name]},
                      **({} if open else {"why": "no_reply"}))
            self.assertEqual(self.would()["unnamed_tasks"], counted, name)
        self.reply(self.asked, self.lost)
        self.assertEqual(self.replied(), {"replies": 1, "tasks": 0, "unnamed": 0})
        self.gone(self.meeting, 701)
        self.assertEqual({name: self.of(task)[name] for name, task in tasks.items()}, said)

    def test_what_is_not_counted_with_it(self):
        named, replied, waits, silent = (self.task(number) for number in (2, 3, 4, 5))
        self.says(named, "yours", missing="The day")
        self.rests(named, 0, self.kept)
        self.says(replied, what="Whether May counts")
        self.reply(replied)
        self.says(waits, "waiting", whom="Ada Example")
        self.store.add_job("globex")
        self.says(self.task(job="globex"), to_do="Ask Ada")
        self.assertEqual(self.would()["unnamed_tasks"], 0)
        self.assertEqual(self.replied(), {"replies": 0, "tasks": 0, "unnamed": 1})
        self.says(silent, note="Nobody asks anything")
        self.assertEqual(self.would()["unnamed_tasks"], 1)

    def test_what_is_said_of_a_task_after_its_reply_went_is_counted(self):
        self.reply(self.asked, self.lost)
        self.gone(self.meeting, 701)
        self.assertEqual(self.would()["unnamed_tasks"], 0)
        self.says(self.asked, to_do="Ask Ada")
        self.assertEqual(self.would()["unnamed_tasks"], 1)

    def test_the_parts_that_lose_what_was_said_of_them_are_among_the_tasks_that_do(self):
        """They lose it with the task that leads them, so they are none of those that stay."""
        part, silent, alone = self.task(2), self.task(3), self.task(4)
        self.reply(self.asked, self.lost)
        for one, said in ((part, {"what": "Whether May counts"}), (silent, {})):
            self.says(one, "ready", part_of=self.asked, **said)
        self.says(alone, what="Whether June counts")
        gone = self.would()
        self.assertEqual((gone["of"], gone["tasks"], gone["unnamed_tasks"]),
                         ([self.asked], [part], 1))
        self.gone(self.meeting, 701)
        self.assertEqual([self.of(one)["what"] for one in (part, alone)],
                         ["", "Whether June counts"])

    def test_the_log_of_the_server_counts_them_and_has_no_word_of_them(self):
        self.reply(self.asked, heard(self.meeting, 701, "so we start the pilot"),
                   text="On the 23rd.")
        with self.assertLogs("jobos.server", "INFO") as logged:
            self.gone(self.meeting, 701)
        self.assertIn("0 pieces of work, 1 replies", logged.output[0])
        for words in ("23rd", "pilot", "returns"):
            self.assertNotIn(words, "".join(logged.output))


class WhatIsLeftInTheFiles(Case):
    WHATS = (385, 61, 440, 305, 100, 300, 141, 240, 216, 309, 187, 338, 114, 343, 172, 94, 172,
             249, 206, 176, 466, 94, 434, 205, 198, 50, 330, 355, 142, 489)
    TEXTS = (471, 236, 427, 254, 59, 171, 300, 287, 246, 440, 463, 194, 283, 222, 337, 150, 297,
             110, 183, 110, 425, 87, 355, 448, 167, 311, 400, 453, 347, 114)
    QUOTES = (357, 169, 418, 222, 446, 392, 469, 417, 372, 310, 53, 469, 277, 436, 166, 371, 65,
              119, 96, 229, 279, 483, 165, 233, 317, 91, 332, 166, 45, 413)
    """The lengths of what was said of thirty tasks, of the replies, and of what these rest on."""

    ORDER = (4, 17, 9, 25, 12, 1, 21, 14, 28, 6, 19, 10)
    """The tasks whose words go one after the other."""

    def test_no_word_of_a_reply_that_went_is_in_a_file_of_the_records(self):
        """Nor is a word of what it rested on, of the person's when they sent it back, or of what
        was said of its task. The message of the colleague is there, and so is the other reply."""
        meeting, asked, other = self.met(), self.task(), self.task(2, OTHER_CHAT, text="And May?")
        goes = ("the pilot began on the 23rd", "Thursday noon", "the twenty-third with the",
                "Say it shorter then", "whether March counts", "the day of the pilot",
                "ask Ada for the list", "two sources for this", "Ada Example", "2026-03-21",
                "loosely said")
        stays = (ASKED, "And May?", "May is in it as well", "the crew list by Friday")
        self.reply(asked, heard(meeting, 701, goes[2]), text=goes[0], label=goes[1], back=goes[3],
                   loose=json.dumps([goes[10]]))
        self.says(asked, what=goes[4], missing=goes[5], to_do=goes[6], note=goes[7], whom=goes[8],
                  deadline=goes[9])
        self.reply(other, heard(meeting, 970, stays[3]), text=stays[2])
        self.assertEqual(self.holding(*goes, *stays), [*goes, *stays])
        self.assertEqual(self.gone(meeting, 701)["replies"], 1)
        self.assertEqual(self.holding(*goes, *stays), list(stays))

    def left_over(self) -> list[str]:
        """Write the thirty and take the words of some out. What of these can still be read, each
        time that the words of one are gone."""
        self.now += 0.123
        tasks = [self.task(number, text="Is it done?") for number in range(30)]
        for number, task in enumerate(tasks):
            self.reply(task, {"kind": "chat", "message": "1", "quote": f"({number:02})".ljust(
                self.QUOTES[number], "x")}, text=f"<{number:02}>".ljust(self.TEXTS[number], "x"))
        # What is written later has the rows grow, and SQLite moves those beside them.
        for number, task in reversed(list(enumerate(tasks))):
            self.says(task, what=f"[{number:02}]".ljust(self.WHATS[number], "x"))
            with self.store.transaction() as db:
                db.execute("UPDATE drafts SET back = ? WHERE task = ?",
                           ("y" * self.TEXTS[-number], task))
        found = []
        for number in self.ORDER:
            with self.store.transaction() as db:
                forgetting.take_out(self.store, db, {"rounds": {tasks[number]: 1}}, self.now)
            self.store.settle()
            found += self.holding(*(f"{left}{number:02}{right}" for left, right in
                                    ("[]", "<>", "()")))
        return found

    def test_no_copy_stays_that_sqlite_left_in_the_unused_part_of_a_page(self):
        """SQLite overwrites the words that are taken out. It also moves rows from page to page when
        others grow, and what it leaves of a moved one there is overwritten by nothing. With these
        lengths it leaves something in each of the three tables, unless they are written anew."""
        self.assertEqual(self.left_over(), [])

    def test_the_rows_keep_their_numbers_and_what_refers_to_them(self):
        """They are written anew, and a task that is part of another one names it."""
        meeting, asked, part = self.met(), self.task(), self.task(2)
        self.reply(asked, heard(meeting, 701))
        self.says(part, "ready", part_of=asked)
        self.reply(self.task(3), heard(meeting, 970))
        before = [[row["id"] for row in self.rows(table)] for table in ("tasks", "drafts")]
        self.gone(meeting, 701)
        self.assertEqual([[row["id"] for row in self.rows(table)]
                          for table in ("tasks", "drafts")], before)
        self.assertEqual(self.of(part)["part_of"], asked)
        self.assertEqual(self.store._all("PRAGMA foreign_key_check"), [])
        self.assertEqual(self.task(4), max(before[0]) + 1)


class RemovedByItself(Case):
    """A note or a statement that a person removes without a deletion of the time."""

    def setUp(self):
        super().setUp()
        self.meeting, self.asked = self.met(), self.task()

    def test_a_note_takes_the_replies_that_rest_on_it(self):
        note, other = (self.written("fact", title)["id"] for title in ("The yards", "The crew"))
        self.reply(self.asked, {"kind": "note", "note": note, "quote": "counted twice over"},
                   text="In both of them.")
        stays = self.task(2)
        self.reply(stays, {"kind": "note", "note": other, "quote": "What was said."})
        self.now += 60
        gone = self.store.notes.remove("acme", note)
        self.assertEqual((gone["id"], gone["replies"]), (note, 1))
        self.assertEqual((self.texts(self.asked), self.texts(stays)),
                         ([""], ["It did, all of them."]))
        self.assertEqual((self.of(self.asked)["state"], self.of(self.asked)["lost_at"]),
                         ("yours", self.now))
        self.assertEqual(self.holding("In both of them.", "counted twice over"), [])

    def test_a_statement_takes_the_replies_that_rest_on_it(self):
        pilot, crew = self.stated(self.meeting, PILOT, CREW)
        self.reply(self.asked, {"kind": "statement", "statement": pilot["id"],
                                "quote": "counted twice over"}, text="In both of them.")
        self.assertNotIn("replies", self.store.statements.remove("acme", crew["id"]))
        self.assertEqual(self.store.statements.remove("acme", pilot["id"])["replies"], 1)
        self.assertEqual((self.texts(self.asked), self.of(self.asked)["state"]), ([""], "yours"))
        self.assertEqual(self.holding("In both of them.", "counted twice over"), [])

    def test_what_was_said_of_a_task_goes_with_a_note_as_well(self):
        note = self.written("fact", "The yards")["id"]
        self.rests(self.asked, 0, {"kind": "note", "note": note, "quote": "counted twice over"})
        self.says(self.asked, "yours", missing="Which of the two yards")
        gone = self.store.notes.remove("acme", note)
        self.assertEqual((gone["tasks"], "replies" in gone, "of" in gone),
                         ([self.asked], False, False))
        self.assertEqual(self.holding("Which of the two yards", "counted twice over"), [])

    def test_one_on_which_nothing_rests_is_answered_as_before(self):
        note = self.written("fact", "The yards")
        self.assertEqual(self.store.notes.remove("acme", note["id"]), note)


class TheTables(unittest.TestCase):
    def test_the_three_are_among_those_that_lose_something(self):
        self.assertLessEqual({"tasks", "drafts", "draft_sources"}, set(deletion.REMOVED))


if __name__ == "__main__":
    unittest.main()
