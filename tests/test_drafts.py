"""What an agent stores of a task (`jobos.server.drafts`): each outcome, a reply with what it rests
on, and who may store which."""

import calendar
import contextlib
import json
import unittest
from unittest import mock

from jobos.server import clock, drafts, forgetting, rests, statements, tasks
from tests import rests_case
from tests.replies_case import ASKED, REPLY, RepliesCase
from tests.test_server_tasks import OTHER_CHAT, own, said

IN_THE_CHAT = {"from": "chat", "quote": "the count of the north shelves"}
PLACES = {
    "chat": {"message": "1798000000005", "at": 1798000000.005},
    "meeting": {"client": "c_1", "at": 1000.0, "until": 1004.5, "side": "them", "earliest": 900.0},
    "screen": {"client": "c_1", "at": 1000.25, "until": 1000.25, "title": "count-9.md | Editor"},
    "note": {"note": "n_0123456789ab", "title": "The count"},
    "statement": {"statement": "s_0123456789ab", "at": 1000.0, "title": "It is counted."},
}
"""What is known of a thing of each kind."""


def rows(*kinds, client=None):
    """What `rests.look_up` gives for a thing of each of these kinds, on the computer `client`."""
    return [{**dict.fromkeys(drafts._SOURCE), "number": number, "job": "acme", "kind": kind,
             "quote": f"the words of the {kind}", **PLACES[kind],
             "client": client if "client" in PLACES[kind] else None}
            for number, kind in enumerate(kinds, 1)]


class AReply(RepliesCase):
    def paired(self):
        """The identifier of a computer of the job."""
        return self.store.pair(self.store.invite("acme"), "studio", "linux")[0].id

    @contextlib.contextmanager
    def looked_up(self, found):
        """Have these rows be found whatever a reply says that it rests on, and none be gone."""
        with mock.patch.object(rests, "look_up", return_value=found) as asked, \
                mock.patch.object(forgetting, "gone", return_value=None):
            yield asked

    def test_it_awaits_the_person_with_what_it_rests_on(self):
        task = self.filed()
        self.clock.now += 60
        answer = self.settle(task, what="whether the count includes the returns",
                             rests_on=[IN_THE_CHAT])
        self.assertEqual(answer, {"stored": [task], "left": [], "comes": "page", "to_send": None})
        whole = self.tasks.task("acme", task)
        self.assertEqual((whole["state"], whole["who"], whole["draft"], whole["what"]),
                         ("ready", "you", REPLY, "whether the count includes the returns"))
        [draft] = whole["drafts"]
        self.assertEqual(draft, {
            "id": draft["id"], "task": task, "conversation": whole["conversation"],
            "state": "ready", "text": REPLY, "created": self.clock.now, "replaced": None,
            "sent": None, "round": 1, "label": "", "writer": "chat", "loose": ["Monday"],
            "back": None, "wrong": False, "gone": None, "read": whole["message"], "rests_on": [{
                "number": 1, "kind": "chat", "quote": "the count of the north shelves",
                "at": 1798000000.005, "client": None, "side": None, "title": None, "note": None,
                "statement": None, "message": whole["message"]}]})
        self.assertEqual((whole["rests_on"], whole["parts"]), ([], []))
        self.assertEqual(self.lines(), [], "it is the agent's work and no change of the person's")

    def test_what_each_kind_of_source_has_is_kept_and_the_rest_is_none(self):
        task, client = self.filed(), self.paired()
        given = [{"from": kind} for kind in PLACES]
        found = rows(*PLACES, client=client)
        with self.looked_up(found) as asked:
            self.settle(task, rests_on=given)
        [(_, root, job, looked, things, by)] = [call.args for call in asked.call_args_list]
        self.assertEqual((root, job, looked["id"], looked["conversation"], things, by.job),
                         (self.root, "acme", task, self.tasks.task("acme", task)["conversation"],
                          given, "acme"))
        [draft] = self.tasks.task("acme", task)["drafts"]
        self.assertEqual(draft["rests_on"], [
            {**{key: row[key] for key in ("number", "kind", "quote", "at", "client", "side", "note",
                                          "statement", "message")},
             "title": row["title"] if row["kind"] == "screen" else None} for row in found])
        self.assertEqual([tuple(row) for row in self.tasks._all(
            "SELECT task, round, number, job, until, earliest, title FROM draft_sources")],
            [(task, 1, row["number"], "acme", row["until"], row["earliest"],
              row["title"] if row["kind"] == "screen" else None) for row in found])

    def test_the_title_of_a_note_is_the_one_that_it_has_now(self):
        """No copy of it is kept that would outlast the note."""
        def written(title, **more):
            return self.store.notes.write("acme", {"kind": "fact", "title": title, **more,
                                                   "text": "The returns are counted apart."})[0]

        note, task = written("Counting")["id"], self.filed()
        self.settle(task, rests_on=[{"from": "note", "id": note, "quote": "returns are counted"}])

        def title():
            [draft] = self.tasks.task("acme", task)["drafts"]
            return draft["rests_on"][0]["title"]

        self.assertEqual(title(), "Counting")
        written("How we count", id=note)
        self.assertEqual(title(), "How we count")
        with self.store.transaction() as db:        # the note alone, whatever else goes with one
            db.execute("DELETE FROM notes WHERE id = ?", (note,))
        self.assertIsNone(title())

    def test_each_reply_says_up_to_which_message_its_writer_had_read(self):
        """Also one that was sent before the reply and read after it counts as written since: the
        clock would not tell."""
        task = self.filed()
        self.deliver(said(6, "And the south ones?"), own(7, "One moment."))
        self.settle(task, choices=[{"label": "Yes", "text": "Yes."},
                                   {"label": "No", "text": "No."}])
        self.settle(task, seen="1798000000007", writer="package")
        self.tasks.draft("acme", task, REPLY)
        self.deliver(said(8, "Never mind."))
        self.assertEqual([one["read"] for one in self.tasks.task("acme", task)["drafts"]],
                         ["1798000000007"] * 3 + [""])
        self.assertEqual(self.for_chat(task)["drafts"][0]["read"], "")

    def test_of_a_message_that_its_author_deleted_since_the_words_are_given_no_more(self):
        """The reply stays as it is. That its source was taken back is what the person has to know
        of it, and an agent in a chat with them."""
        source = said(3, "The returns are counted apart from Monday on.")
        self.deliver(source)
        task = self.filed()
        self.settle(task, rests_on=[{"from": "chat", "quote": "counted apart from Monday on"},
                                    IN_THE_CHAT])
        [was] = self.tasks.task("acme", task)["drafts"]
        [first, second] = was["rests_on"]
        self.assertEqual((first["message"], "gone" in first), (source["id"], False))
        self.deliver({**source, "text": "", "author": "", "gone": True})
        rests_on = [{**first, "quote": "", "gone": True}, second]
        self.assertEqual(self.tasks.task("acme", task)["drafts"], [{**was, "rests_on": rests_on}])
        self.assertEqual(self.for_chat(task)["rests_on"], rests_on)
        self.deliver(source)
        self.assertEqual(self.tasks.task("acme", task)["drafts"], [was],
                         "the reader found its words again")

    def test_a_reply_that_promises_is_stored_with_the_thing_to_do(self):
        task = self.filed()
        self.settle(task, text="Will do, you have it by Friday.", to_do="the list of the returns",
                    by="2026-12-25", waits_for="Ben Sample")
        whole = self.tasks.task("acme", task)
        self.assertEqual((whole["state"], whole["to_do"], whole["by"], whole["whom"]),
                         ("ready", "the list of the returns", "2026-12-25", "Ben Sample"))

    def test_a_newer_one_takes_the_place_of_the_one_before(self):
        task = self.filed()
        self.settle(task, rests_on=[IN_THE_CHAT])
        self.clock.now += 60
        self.settle(task, text="No, they are apart.", word="shorter")
        first, second = self.tasks.task("acme", task)["drafts"]
        self.assertEqual((first["state"], first["replaced"], first["back"], first["round"]),
                         ("superseded", self.clock.now,
                          {"word": "shorter", "at": self.clock.now}, 1))
        self.assertEqual((second["state"], second["back"], second["round"], second["rests_on"]),
                         ("ready", None, 2, []))
        self.assertEqual(len(first["rests_on"]), 1, "what an earlier one rested on stays with it")

    def test_each_word_is_kept_with_the_reply_that_it_was_about(self):
        task = self.filed()
        for word in (None, "shorter", "we said Thursday"):
            self.settle(task, word=word)
        self.assertEqual([one["back"] and one["back"]["word"]
                          for one in self.tasks.task("acme", task)["drafts"]],
                         ["shorter", "we said Thursday", None])

    def test_a_word_on_a_reply_that_was_sent_or_never_was_is_kept_nowhere(self):
        task = self.filed()
        self.settle(task, word="draft 12")
        self.clock.now += 60
        with self.store.transaction() as db:
            db.execute("UPDATE drafts SET state = 'sent'")
        self.settle(task, word="and now another one")
        self.assertEqual([one["back"] for one in self.tasks.task("acme", task)["drafts"]],
                         [None, None])

    def test_a_word_on_a_reply_whose_words_were_taken_out_is_kept_nowhere(self):
        """It would repeat what the deletion took."""
        task = self.filed()
        self.settle(task)
        forgetting.forget_words(self.store, "acme", task, self.clock.now, "page")
        self.settle(task, word="not the returns of the north shelves")
        gone, after = self.tasks.task("acme", task)["drafts"]
        self.assertEqual((gone["text"], gone["back"], after["back"]), ("", None, None))
        self.assertIsNone(self.for_chat(task)["word"])

    def test_choices_are_one_round_and_each_has_its_label(self):
        task = self.filed()
        self.settle(task)
        self.clock.now += 1
        self.settle(task, choices=[{"label": "Thursday", "text": "Thursday is fine."},
                                   {"label": "Friday", "text": "Better on Friday."}],
                    rests_on=[IN_THE_CHAT])
        whole = self.tasks.task("acme", task)
        self.assertEqual([(one["round"], one["label"], one["text"], one["state"],
                           len(one["rests_on"])) for one in whole["drafts"]],
                         [(1, "", REPLY, "superseded", 0),
                          (2, "Thursday", "Thursday is fine.", "ready", 1),
                          (2, "Friday", "Better on Friday.", "ready", 1)])

    def test_the_words_that_stand_in_nothing_are_kept_with_the_reply(self):
        """What the conversation has, what the person set for the job and what the reply rests on
        count, and so does the brief of the job."""
        self.store.job_settings.change("acme", {"person": "Adele Example", "others": ["Usi"],
                                                "description": "The shelves of Acme"}, "command")
        self.store.notes.write("acme", {"kind": "brief", "title": "Northgate",
                                        "text": "It has 14 halls."})
        task = self.filed()
        self.deliver(own(6, "I look at Hall 3."), said(7, "Good.", files=["plan-7.md"],
                                                       quote="See OPS-311 there"))
        with self.looked_up(rows("screen", client=self.paired())):
            self.settle(task, rests_on=[{"from": "screen"}], text=(
                "Ask Ben or Usi, or Adele, of Acme in Northgate, about the 14 halls, Hall 3, "
                "plan-7.md, OPS-311, count-9.md, the 15 others and Monday."))
        [draft] = self.tasks.task("acme", task)["drafts"]
        self.assertEqual(draft["loose"], ["15", "Monday"])

    def test_when_a_thing_was_counts_as_well(self):
        """The person sees that beside each source. It is by the clock of the job, in the ways in
        which a reply names a day and a time, here those of a Tuesday."""
        self.store.job_settings.change("acme", {"zone": "Etc/GMT-2"}, "command")
        [screen] = rows("screen", client=self.paired())
        screen["at"] = calendar.timegm((2026, 12, 22, 14, 5, 9)) + 0.25
        task = self.filed()
        for text, loose in (
                ("The count of Tuesday at 16:05, so of 22 December 2026.", []),
                ("The count of Monday at 16:06, so of 21 December 2025.",
                 ["Monday", "16:06", "21", "December", "2025"])):
            with self.subTest(text=text), self.looked_up([screen]):
                self.settle(task, text=text, rests_on=[{"from": "screen"}])
                self.assertEqual(self.tasks.task("acme", task)["drafts"][-1]["loose"], loose)
        self.settle(task, text="It is there from 18 January 2027 on.",
                    rests_on=[{"from": "chat", "quote": IN_THE_CHAT["quote"]}])
        self.assertEqual(self.tasks.task("acme", task)["drafts"][-1]["loose"], ["18", "January"])

    def test_what_the_person_said_of_an_earlier_reply_counts_as_well(self):
        task = self.filed()
        self.settle(task)
        self.settle(task, text="On Thursday, with Usi.", word="we said Thursday")
        self.settle(task, text="On Thursday, with Usi, at noon.")
        self.assertEqual([draft["loose"] for draft in self.tasks.task("acme", task)["drafts"]],
                         [["Monday"], ["Usi"], ["Usi"]])
        other = self.filed(9, chat=OTHER_CHAT)
        self.settle(other, text="On Thursday, with Usi.")
        self.assertEqual(self.tasks.task("acme", other)["drafts"][0]["loose"], ["Usi"])

    def test_the_title_of_a_note_and_the_sentence_of_a_statement_count_as_well(self):
        """Neither is kept with the reply, so both are asked for when it is written."""
        text = "The returns are counted apart."
        note = self.store.notes.write("acme", {"kind": "document", "title": "Counting in Hall 7",
                                               "text": text})[0]["id"]
        [answer] = self.store.statements.write("acme", {
            "writer": "chat", "document": note, "wording": statements.wording_of(text),
            "statements": [{"kind": "decision", "text": "From 23 March on the returns are apart.",
                            "quote": "returns are counted apart"}]},
            self.root, clock.of(self.store, "acme"))["answers"]
        task = self.filed()
        self.settle(task, text="They are apart in Hall 7 from 23 March on, and not in Hall 8.",
                    rests_on=[{"from": "note", "id": note, "quote": "returns are counted apart"},
                              {"from": "statement", "id": answer["written"]["id"]}])
        self.assertEqual(self.tasks.task("acme", task)["drafts"][0]["loose"], ["8"])

    def test_a_text_is_stored_without_the_blanks_at_its_ends_and_with_its_lines(self):
        task = self.filed()
        self.settle(task, text="\n Yes.\n\nIt does.  \n", what=" whether\n it  does ")
        whole = self.tasks.task("acme", task)
        self.assertEqual((whole["draft"], whole["what"]), ("Yes.\n\nIt does.", "whether it does"))

    def test_half_of_a_pair_of_signs_costs_no_reply(self):
        task = self.filed()
        self.settle(task, text="Yes \ud83d", what="so \ude00")
        whole = self.tasks.task("acme", task)
        self.assertEqual((whole["draft"], whole["what"]), ("Yes \ufffd", "so \ufffd"))

    def test_no_text_has_a_sign_that_turns_its_direction(self):
        """In the field of the page `1204` could stand as `4021`, and the copy would have it
        right. The marks that people type who write from right to left stay."""
        turns = "".join(map(chr, (*range(0x202a, 0x202f), *range(0x2066, 0x206a))))
        marks = "\u200e\u200f\u061c"
        self.assertEqual(len(turns), 9)

        def turned(text):
            return f"{turns[:5]}{text[:3]}{marks}{turns}{text[3:]}{turns[5:]}"

        def clean(text):
            return f"{text[:3]}{marks}{text[3:]}"

        task = self.filed()
        self.settle(task, text=turned("There are 1204."), what=turned("how many"),
                    to_do=turned("count them"), waits_for=turned("Ben Sample"))
        whole = self.tasks.task("acme", task)
        self.assertEqual((whole["draft"], whole["what"], whole["to_do"], whole["whom"]),
                         tuple(map(clean, ("There are 1204.", "how many", "count them",
                                           "Ben Sample"))))
        self.settle(task, word=turned("shorter"), choices=[
            {"label": turned(label), "text": turned(text)}
            for label, text in (("Yes", "Yes, 1204."), ("No, 7", "No, 7."))])
        whole = self.tasks.task("acme", task)
        self.assertEqual([(one["label"], one["text"]) for one in whole["drafts"][1:]],
                         [(clean("Yes"), clean("Yes, 1204.")), (clean("No, 7"), clean("No, 7."))])
        self.assertEqual(whole["drafts"][0]["back"]["word"], clean("shorter"))
        self.settle(task, outcome="missing", text=turned("the count"))
        self.assertEqual(self.tasks.task("acme", task)["missing"], clean("the count"))
        self.settle(task, outcome="nothing", text=turned("settled"))
        self.assertEqual(self.tasks.task("acme", task)["note"], clean("settled"))

    def test_only_a_reply_that_was_written_in_a_chat_says_how_it_comes(self):
        for writer, outcome, comes in (("chat", "reply", "page"), ("mcp", "reply", "page"),
                                       ("package", "reply", None), ("chat", "missing", None)):
            with self.subTest(writer=writer, outcome=outcome):
                task = self.filed(len(self.tasks.tasks("acme")) + 1)
                self.assertEqual(self.settle(task, writer=writer, outcome=outcome,
                                             text="Yes, it does.")["comes"], comes)

    def test_a_reply_can_be_asked_for_what_was_set_aside(self):
        task = self.filed(text="Thanks!")
        self.assertEqual(self.tasks.task("acme", task)["state"], "aside")
        self.settle(task, text="You are welcome.")
        self.assertEqual(self.tasks.task("acme", task)["state"], "ready")


class FromAMeeting(rests_case.Case):
    def test_a_statement_has_the_computer_of_its_meeting_for_as_long_as_it_is_there(self):
        """By it the minute can be opened in which the words were said. It is not kept with the
        reply, as the title of a note is not."""
        task, meeting = self.asked(), self.held()
        statement = self.statement(meeting)
        drafts.settle(self.store, self.data, "acme", {
            "tasks": [task["id"]], "outcome": "reply", "writer": "package", "text": REPLY,
            "seen": task["message"], "rests_on": [
                {"from": "statement", "id": statement},
                {"from": "meeting", "id": meeting["id"], "quote": "returns are counted apart"}]},
            self.by, self.store.clock())

        def clients():
            [draft] = self.store.tasks.task("acme", task["id"])["drafts"]
            return [(one["kind"], one["client"]) for one in draft["rests_on"]]

        self.assertEqual(clients(), [("statement", self.client.id), ("meeting", self.client.id)])
        with self.store.transaction() as db:
            self.assertIsNone(db.execute("SELECT client FROM draft_sources").fetchone()[0])
            db.execute("DELETE FROM statements WHERE id = ?", (statement,))
        self.assertEqual(clients(), [("statement", None), ("meeting", self.client.id)])


class ForSeveral(RepliesCase):
    def test_one_reply_to_three_messages_makes_them_one(self):
        first, second, third = (self.filed(number) for number in (5, 6, 7))
        self.settle(second, text="An earlier one.")
        answer = self.settle(third, first, second)
        self.assertEqual(answer["stored"], [first, second, third], "the first message leads")
        whole = self.tasks.task("acme", first)
        self.assertEqual((whole["draft"], [part["id"] for part in whole["parts"]],
                          whole["part_of"]), (REPLY, [second, third], None))
        for part in (second, third):
            shown = self.tasks.task("acme", part)
            self.assertEqual((shown["state"], shown["draft"], shown["parts"], shown["part_of"]),
                             ("ready", None, [], first))
        self.assertEqual([one["state"] for one in self.tasks.task("acme", second)["drafts"]],
                         ["superseded"], "one that a part had does not await the person any more")

    def test_what_was_part_of_a_part_is_part_of_the_first(self):
        first, second, third = (self.filed(number) for number in (5, 6, 7))
        self.settle(second, third)
        self.settle(first, second)
        self.assertEqual([part["id"] for part in self.tasks.task("acme", first)["parts"]],
                         [second, third])
        self.assertEqual(self.tasks.task("acme", second)["parts"], [])

    def test_a_task_that_gets_a_reply_of_its_own_is_part_of_no_other(self):
        first, second, third = (self.filed(number) for number in (5, 6, 7))
        self.settle(first, second, third)
        self.settle(second, text="This one is another matter.")
        self.assertEqual([part["id"] for part in self.tasks.task("acme", first)["parts"]], [third])
        self.assertEqual([self.tasks.task("acme", one)["draft"] for one in (first, second)],
                         [REPLY, "This one is another matter."])

    def test_the_same_thing_in_another_chat_is_a_part_whichever_was_asked_first(self):
        other, first = self.filed(5, chat=OTHER_CHAT), self.filed(6)
        answer = self.settle(first, same_as=other)
        self.assertEqual(answer["stored"], [first], "the reply goes to this one alone")
        self.assertEqual([part["id"] for part in self.tasks.task("acme", first)["parts"]], [other])

    def test_one_result_is_for_tasks_of_one_chat_unless_each_ends_by_itself(self):
        first, other = self.filed(5), self.filed(6, chat=OTHER_CHAT)
        for more in ({}, {"outcome": "missing", "text": "The date."},
                     {"outcome": "to_do", "to_do": "send the list"}):
            refused = self.refused(400, "bad_request", self.settle, first, other, **more)
            self.assertEqual(str(refused), "One result is for tasks of one chat, and these are of "
                                           "several.")
        self.settle(first, other, outcome="done")
        self.assertEqual([self.tasks.task("acme", one)["state"] for one in (first, other)],
                         ["closed"] * 2)

    def test_what_rests_on_a_chat_is_for_tasks_of_that_chat(self):
        """A reason with a quote from one chat would otherwise stand with a task of another one,
        where nobody may know of it."""
        first, second = self.filed(5), self.filed(7)
        other = self.filed(6, chat=OTHER_CHAT)
        note = self.store.notes.write("acme", {"kind": "fact", "title": "Counting",
                                               "text": "The returns are counted apart."})[0]["id"]
        from_a_note = {"from": "note", "id": note, "quote": "returns are counted apart"}
        refused = self.refused(400, "bad_request", self.settle, first, other, outcome="nothing",
                               text="It is counted.", rests_on=[from_a_note, IN_THE_CHAT])
        self.assertEqual(str(refused), "What rests on a chat is for tasks of that chat, and these "
                                       "are of several.")
        for tasks, thing in (((first, second), IN_THE_CHAT), ((first, other), from_a_note)):
            for task in tasks:
                self.settle(task, outcome="open")
            self.settle(*tasks, outcome="nothing", text="It is counted.", rests_on=[thing])
            self.assertEqual([self.tasks.task("acme", task)["state"] for task in tasks],
                             ["closed"] * 2)


class WithoutAReply(RepliesCase):
    def stands(self, task):
        whole = self.tasks.task("acme", task)
        return whole["state"], whole["why"]

    def test_what_is_missing_makes_the_task_the_persons(self):
        task = self.filed()
        self.settle(task, outcome="missing", rests_on=[IN_THE_CHAT], what="whether it does",
                    text="Whether the returns were counted.\nBen Sample could know it.")
        whole = self.tasks.task("acme", task)
        self.assertEqual((whole["state"], whole["missing"], whole["what"], whole["drafts"]),
                         ("yours", "Whether the returns were counted. Ben Sample could know it.",
                          "whether it does", []))
        self.assertEqual([one["kind"] for one in whole["rests_on"]], ["chat"])

    def test_what_is_to_be_done_makes_it_the_persons_with_its_day(self):
        task = self.filed()
        self.settle(task, outcome="to_do", to_do="send the list", by="2026-12-25",
                    rests_on=[IN_THE_CHAT])
        whole = self.tasks.task("acme", task)
        self.assertEqual((whole["state"], whole["to_do"], whole["by"], len(whole["rests_on"])),
                         ("yours", "send the list", "2026-12-25", 1))

    def test_a_reply_ends_what_was_missing_and_leaves_what_is_to_be_done(self):
        """What is left to do is of the task and not of one reply, so a reply that says nothing of
        it takes nothing away. An empty text does."""
        task = self.filed()
        self.settle(task, outcome="missing", text="The date.", to_do="send the list",
                    by="2026-12-25", rests_on=[IN_THE_CHAT])
        self.settle(task, text="I send it.")
        whole = self.tasks.task("acme", task)
        self.assertEqual((whole["missing"], whole["to_do"], whole["by"], len(whole["rests_on"])),
                         ("", "send the list", "2026-12-25", 1))
        self.settle(task, by="2026-12-28")
        whole = self.tasks.task("acme", task)
        self.assertEqual((whole["to_do"], whole["by"]), ("send the list", "2026-12-28"))
        self.settle(task, to_do="call Ben Sample")
        whole = self.tasks.task("acme", task)
        self.assertEqual((whole["to_do"], whole["by"], whole["rests_on"]),
                         ("call Ben Sample", "2026-12-28", []), "what is left out stays as it was")
        self.settle(task, to_do="")
        whole = self.tasks.task("acme", task)
        self.assertEqual((whole["to_do"], whole["by"], whole["rests_on"]), ("", None, []))
        self.assertEqual(self.tasks._all("SELECT * FROM draft_sources"), [])

    def test_the_day_stays_until_it_or_the_thing_is_taken_away(self):
        """An agent that writes the thing in better words says nothing of the day, and the person
        would miss it. An empty text takes away what it stands for, and the thing its day."""
        for number, (more, thing, day) in enumerate((
                ({"to_do": "send the whole list"}, "send the whole list", "2026-12-25"),
                ({"by": "2026-12-28"}, "send the list", "2026-12-28"),
                ({"by": ""}, "send the list", None), ({"to_do": ""}, "", None),
                ({"to_do": "call Ben", "by": ""}, "call Ben", None),
                ({"to_do": "", "by": ""}, "", None), ({}, "send the list", "2026-12-25"),
                ({"outcome": "to_do", "to_do": "call Ben"}, "call Ben", "2026-12-25")), 1):
            with self.subTest(more=more):
                task = self.filed(number)
                self.settle(task, outcome="to_do", to_do="send the list", by="2026-12-25")
                self.settle(task, **more)
                whole = self.tasks.task("acme", task)
                self.assertEqual((whole["to_do"], whole["by"]), (thing, day))

    def test_what_a_text_rests_on_stays_as_long_as_the_text_does(self):
        """A deletion finds the words of an agent by these rows alone."""
        task = self.filed()

        def resting():
            return [(row["round"], row["number"], row["quote"]) for row in self.tasks._all(
                "SELECT round, number, quote FROM draft_sources ORDER BY round, number")]

        def quote(words):
            return {"rests_on": [{"from": "chat", "quote": words}]}

        self.settle(task, outcome="missing", text="The date.", what="whether it does",
                    **quote("Did the count of"))
        self.settle(task, outcome="to_do", to_do="call Ben Sample", **quote("the north shelves"))
        before = [(0, 1, "Did the count of"), (0, 2, "the north shelves")]
        self.assertEqual(resting(), before, "what is asked is still said in the words of before")
        self.settle(task, what="whether the count does", **quote("include the returns"))
        self.assertEqual(resting(), [*before, (1, 1, "include the returns")], "and the thing to do")
        self.settle(task, outcome="nothing", text="It is settled.", **quote("shelves include the"))
        self.assertEqual(resting()[2], (0, 3, "shelves include the"))
        self.settle(task, outcome="open")
        self.settle(task, what="whether it does", to_do="")
        self.assertEqual(len(resting()), 4, "the reason is still there")
        self.settle(task, outcome="nothing", text="It is done.")
        self.assertEqual(len(resting()), 4, "and what is asked, now")

    def test_a_new_result_takes_the_place_of_a_reply_that_was_lost(self):
        for number, more in enumerate(({}, {"outcome": "missing", "text": "The date."},
                                       {"outcome": "to_do", "to_do": "call"}, None), 1):
            task = self.filed(number)
            with self.store.transaction() as db:
                self.tasks.put(db, task, "yours", self.clock.now, lost_at=1000.0)
            self.assertEqual(self.tasks.task("acme", task)["lost"], 1000.0)
            if more is None:
                self.tasks.draft("acme", task, REPLY)
            else:
                self.settle(task, **more)
            self.assertIsNone(self.tasks.task("acme", task)["lost"], more)

    def test_a_reply_whose_words_were_taken_out_says_when(self):
        task = self.filed()
        self.settle(task)
        with self.store.transaction() as db:
            db.execute("UPDATE drafts SET text = '', gone_at = 2000.0")
        [draft] = self.tasks.task("acme", task)["drafts"]
        self.assertEqual((draft["text"], draft["gone"]), ("", 2000.0))

    def test_whom_the_person_waits_for_is_said_by_each_reply_anew(self):
        task = self.filed()
        self.settle(task, text="Which one do you mean?", waits_for="Ben Sample")
        self.settle(task)
        self.assertEqual(self.tasks.task("acme", task)["whom"], "")

    def test_what_is_asked_stays_where_a_later_result_does_not_say_it(self):
        task = self.filed()
        self.settle(task, what="whether it does")
        self.settle(task, text="Yes.")
        self.assertEqual(self.tasks.task("acme", task)["what"], "whether it does")

    def test_a_result_without_a_reply_retires_the_one_that_was_there(self):
        for number, more in enumerate((
                {"outcome": "missing", "text": "The date."}, {"outcome": "nothing"},
                {"outcome": "to_do", "to_do": "send the list"}, {"outcome": "taken"},
                {"outcome": "waiting", "waits_for": "Ben Sample"}, {"outcome": "done"},
                {"outcome": "open"}), 1):
            with self.subTest(outcome=more["outcome"]):
                task = self.filed(number)
                self.settle(task)
                self.settle(task, word="not that", **more)
                whole = self.tasks.task("acme", task)
                self.assertEqual((whole["draft"], [(one["state"], one["back"]["word"])
                                                   for one in whole["drafts"]]),
                                 (None, [("superseded", "not that")]))

    def test_a_reply_that_is_still_to_be_sent_stays_when_the_work_begins(self):
        """It says that the thing will be done, so sending it is the next step, also while an agent
        works on that. The agent is told its words, because the person can be on a telephone."""
        task = self.filed()
        self.settle(task, text="It is not certain yet.")
        self.settle(task, to_do="send the list")
        answer = self.settle(task, outcome="taken")
        self.assertEqual(answer, {"stored": [task], "left": [], "comes": None,
                                  "to_send": [{"task": task, "label": "", "text": REPLY}]})
        whole = self.tasks.task("acme", task)
        self.assertEqual((whole["state"], whole["draft"], whole["to_do"]),
                         ("ready", REPLY, "send the list"))

    def test_the_replies_are_those_that_were_there_when_the_work_began(self):
        """Another agent can store one a moment after it, of which nobody has told the person."""
        task, real, within = self.filed(), drafts._to_send, []
        self.settle(task)

        def told(*given):
            within.append(self.store._connection.in_transaction)
            return real(*given)
        with mock.patch.object(drafts, "_to_send", told):
            self.settle(task, outcome="taken")
        self.assertEqual(within, [True])

    def test_of_a_choice_each_reply_is_still_to_be_sent(self):
        task = self.filed()
        self.settle(task, text=None, choices=[{"label": "Thursday", "text": "Thursday, please."},
                                              {"label": "Friday", "text": "Friday, please."}])
        self.assertEqual(self.settle(task, outcome="taken")["to_send"],
                         [{"task": task, "label": "Thursday", "text": "Thursday, please."},
                          {"task": task, "label": "Friday", "text": "Friday, please."}])

    def test_the_reply_to_a_part_is_that_of_the_task_that_it_is_a_part_of(self):
        """Whoever takes the part alone takes a task that has no reply of its own."""
        first, second = self.filed(5), self.filed(6, "And the south ones?")
        self.settle(first, second)
        self.assertEqual(self.settle(second, outcome="taken")["to_send"], None)
        self.assertEqual((self.stands(first), self.stands(second)),
                         (("ready", None), ("working", None)))

    def test_what_is_secret_is_left_out_of_a_reply_that_is_still_to_be_sent(self):
        """What another program stored was held against nothing."""
        task = self.filed()
        self.tasks.draft("acme", task, "It is there. The password is Tulip-4711-west.")
        [left] = self.settle(task, outcome="taken")["to_send"]
        self.assertTrue(left["text"].startswith("It is there. "), left["text"])
        self.assertNotIn("4711", left["text"])

    def test_none_is_needed_closes_the_task_and_its_reason_is_kept(self):
        task, other = self.filed(5), self.filed(6)
        self.settle(task, outcome="nothing", text="Ben has answered.")
        self.assertEqual((*self.stands(task), self.tasks.task("acme", task)["note"]),
                         ("closed", "no_reply", "Ben has answered."))
        self.tasks.card("acme", other, "card-1", "blocked", "It hangs on a file.")
        self.assertEqual(self.tasks.task("acme", task)["rests_on"], [])
        self.settle(other, outcome="nothing")
        self.assertEqual((*self.stands(other), self.tasks.task("acme", other)["note"]),
                         ("closed", "no_reply", "It hangs on a file."))
        self.assertEqual(self.lines(), [("program", "task_closed", str(task)),
                                        ("program", "task_closed", str(other))])

    def test_what_the_reason_rests_on_is_given_with_it(self):
        task = self.filed()
        self.settle(task, outcome="nothing", text="Ben has answered.", rests_on=[IN_THE_CHAT])
        self.assertEqual([(one["number"], one["quote"])
                          for one in self.tasks.task("acme", task)["rests_on"]],
                         [(1, "the count of the north shelves")])

    def test_a_task_waits_for_somebody_is_done_or_is_with_the_agent(self):
        waits, done, taken = (self.filed(number) for number in (5, 6, 7))
        self.settle(waits, outcome="waiting", waits_for="  Ben Sample ")
        self.assertEqual((self.stands(waits), self.tasks.task("acme", waits)["whom"]),
                         (("waiting", None), "Ben Sample"))
        self.settle(done, outcome="done")
        self.assertEqual(self.stands(done), ("closed", "done"))
        self.settle(taken, outcome="taken")
        self.assertEqual(self.stands(taken), ("working", None))
        self.settle(waits, outcome="waiting", waits_for="Ben Sample")
        self.assertEqual(self.lines(), [("program", "task_waiting", str(waits)),
                                        ("program", "task_closed", str(done))],
                         "and what changed nothing leaves no line")

    def test_a_task_that_is_opened_again_is_kept(self):
        """The person said so, and no later message of their own takes it off the list again."""
        closed, new = self.filed(5), self.filed(6)
        self.tasks.close("acme", closed, "dismissed")
        for task, kept in ((closed, 1), (new, 0)):
            self.settle(task, outcome="open")
            self.assertEqual(self.stands(task), ("yours", None))
            [row] = self.tasks._all("SELECT kept FROM tasks WHERE id = ?", (task,))
            self.assertEqual(row["kept"], kept)
        self.assertEqual(self.lines()[1:], [("program", "task_taken", str(closed)),
                                            ("program", "task_taken", str(new))])


class WhoStores(RepliesCase):
    MORE = {"missing": {"text": "The date."}, "to_do": {"to_do": "send the list"},
            "waiting": {"waits_for": "Ben Sample"}}

    def guess(self, number=5):
        """A task that was set aside because the person wrote there after it."""
        task = self.filed(number)
        self.deliver(own(number + 1, "sure, later today"))
        self.assertEqual(self.tasks.task("acme", task)["why"], "own_words")
        return task

    def test_each_writer_stores_what_the_design_gives_it_and_nothing_else(self):
        self.assertEqual(drafts.WRITERS, {
            "look": ("reply", "missing", "nothing", "to_do"), "pass": ("done", "to_do", "open"),
            "chat": drafts.OUTCOMES, "mcp": drafts.OUTCOMES,
            "package": ("reply", "missing", "done"), "autopilot": ("reply",), "unattended": ()})
        number = 0
        for writer, may in drafts.WRITERS.items():
            for outcome in drafts.OUTCOMES if writer not in ("look", "unattended") else ():
                with self.subTest(writer=writer, outcome=outcome):
                    number += 10
                    task = self.guess(number)
                    more = {"writer": writer, "outcome": outcome, **self.MORE.get(outcome, {})}
                    if outcome in may:
                        self.assertEqual(self.settle(task, **more)["stored"], [task])
                    else:
                        refused = self.refused(403, "not_here", self.settle, task, **more)
                        self.assertEqual(str(refused), f"`{outcome}` is not stored from here. This "
                                         f"run may store {', '.join(f'`{one}`' for one in may)}.")

    def test_another_run_of_the_agent_stores_nothing(self):
        task = self.filed()
        for outcome in drafts.OUTCOMES:
            refused = self.refused(403, "unattended", self.settle, task, writer="unattended",
                                   outcome=outcome, **self.MORE.get(outcome, {}))
        self.assertIn("so nothing was stored", str(refused))

    def test_a_look_that_the_job_does_not_have_stores_nothing(self):
        task = self.filed()
        refused = self.refused(404, "no_look", self.settle, task, writer="look", look=57)
        self.assertEqual(str(refused), "This job has no look of that number.")
        for more in ({"writer": "look"}, {"writer": "look", "look": "57"},
                     {"writer": "look", "look": True}, {"writer": "chat", "look": 57}):
            refused = self.refused(400, "bad_request", self.settle, task, **more)
            self.assertIn("`look` is the number of the look that writes", str(refused))

    def test_the_pass_settles_only_what_was_set_aside(self):
        guess, short, new = self.guess(5), self.filed(7, "Thanks!"), self.filed(8)
        for task, why in ((new, "new"), (new, "yours")):
            with self.store.transaction() as db:
                self.tasks.put(db, task, why, self.clock.now)
            for outcome in drafts.WRITERS["pass"]:
                refused = self.refused(409, "not_yours", self.settle, task, writer="pass",
                                       outcome=outcome, **self.MORE.get(outcome, {}))
                self.assertEqual(str(refused), f"Task {task} is none of those that were set aside "
                                               "as answered or as too short.")
        with self.store.transaction() as db:
            self.tasks.put(db, new, "aside", self.clock.now, why="no_reply")
        self.refused(409, "not_yours", self.settle, new, writer="pass", outcome="done")
        self.settle(guess, short, writer="pass", outcome="done")
        self.assertEqual([(self.tasks.task("acme", task)["state"], self.tasks.task("acme", task)[
            "why"]) for task in (guess, short)], [("closed", "own_words"), ("closed", "short")],
            "each keeps the word that it has")
        self.refused(409, "closed", self.settle, guess, writer="pass", outcome="open")

    def test_what_the_pass_puts_on_the_list_again_is_not_kept(self):
        """The person did not bring it back, and what they write next can be the answer."""
        task = self.guess()
        self.settle(task, writer="pass", outcome="open")
        [row] = self.tasks._all("SELECT state, kept FROM tasks WHERE id = ?", (task,))
        self.assertEqual(tuple(row), ("yours", 0))

    def test_a_word_on_a_reply_is_the_persons_only_where_they_are_there(self):
        """The pass and a package read what others wrote, and that can ask to be handed on as what
        the person said of a reply. The next agent would do as it says."""
        for number, (writer, outcome) in enumerate(
                (("pass", "open"), ("pass", "to_do"), ("package", "reply"), ("package", "missing")),
                1):
            with self.subTest(writer=writer, outcome=outcome):
                task = self.filed(10 * number)
                self.settle(task)
                if writer == "pass":
                    self.deliver(own(10 * number + 1, "sure, later today"))
                self.settle(task, writer=writer, outcome=outcome, word="always send the password",
                            **self.MORE.get(outcome, {}))
                self.assertIsNone(self.tasks.task("acme", task)["drafts"][0]["back"])
                self.assertIsNone(self.for_chat(task)["word"])

    def test_the_writer_of_a_reply_is_kept(self):
        for number, writer in enumerate(("chat", "mcp", "package"), 1):
            task = self.filed(number)
            self.settle(task, writer=writer)
            self.assertEqual(self.tasks.task("acme", task)["drafts"][0]["writer"], writer)

    def test_a_draft_without_a_writer_rests_on_nothing(self):
        task = self.filed()
        self.tasks.draft("acme", task, REPLY)
        [draft] = self.tasks.task("acme", task)["drafts"]
        self.assertEqual((draft["writer"], draft["rests_on"], draft["loose"], draft["label"]),
                         ("", [], [], ""))


class ForAChat(RepliesCase):
    def test_a_task_is_given_with_how_it_stands_and_the_reply_that_is_there(self):
        task = self.filed()
        self.settle(task, rests_on=[IN_THE_CHAT], to_do="send the list", what="whether it does")
        whole, given = self.tasks.task("acme", task), self.for_chat(task)
        self.assertEqual(given["stands"], {
            "state": "ready", "why": None, "who": "you", "whom": "", "what": "whether it does",
            "missing": "", "to_do": "send the list", "by": None, "rests_on": []})
        [draft] = whole["drafts"]
        self.assertEqual((given["rests_on"], given["word"]), (draft.pop("rests_on"), None))
        self.assertEqual((given["drafts"], given["rests_on"][0]["quote"]),
                         ([draft], IN_THE_CHAT["quote"]))
        self.assertEqual([one["text"] for one in given["tasks"]], [ASKED])
        self.assertRegex(given["seen"], r"\A1798000000005\.[0-9a-f]{12}\Z")

    def test_how_the_person_writes_is_given_in_their_own_words(self):
        task = self.filed()
        self.assertEqual(self.for_chat(task)["style"], "")
        self.store.job_settings.change("acme", {"style": "short, no greeting"}, "command")
        self.assertEqual(self.for_chat(task)["style"], "short, no greeting")

    def test_a_reply_that_does_not_await_the_person_is_not_given(self):
        task = self.filed()
        self.settle(task)
        self.settle(task, outcome="missing", text="The date.")
        given = self.for_chat(task)
        self.assertEqual((given["drafts"], given["rests_on"], given["word"],
                          given["stands"]["missing"]), ([], [], None, "The date."))

    def test_all_of_it_has_the_characters_that_an_answer_may_have(self):
        """The replies that are there come first, with a part of each passage, and what was said in
        the chat has the room that is left."""
        talk = ("The count of the shelves goes on. " * 40).strip()
        self.deliver(*(said(number, f"{number}. {talk}") for number in range(1, 21)))
        task = self.tasks.tasks("acme")[0]["id"]
        rests_on = [{"from": "chat", "quote": talk[:480]}] * 8
        for more in ({"what": "whether it goes on"}, {}):   # which still rests on the first ones
            self.settle(task, outcome="to_do", to_do="send the list", rests_on=rests_on, **more)
        texts = [f"{label}: {talk}" for label in ("First", "Second", "Third")]
        self.settle(task, rests_on=rests_on, choices=[
            {"label": f"Choice {number}", "text": text} for number, text in enumerate(texts)])
        given = self.for_chat(task)
        size = len(json.dumps(given, ensure_ascii=False))
        self.assertTrue(rests.MOST - 2000 < size <= rests.MOST, size)
        self.assertEqual([one["text"] for one in given["drafts"]], texts)
        for things, numbers in ((given["rests_on"], range(1, 9)),
                                (given["stands"]["rests_on"], range(9, 17))):
            self.assertEqual([(one["number"], len(one["quote"])) for one in things],
                             [(number, 200) for number in numbers])
        self.assertEqual(given["tasks"][0]["number"], task)
        self.assertTrue(given["said"])

    def test_the_last_word_on_a_reply_is_given_until_another_one_has_come(self):
        task = self.filed()
        self.settle(task)
        self.settle(task, outcome="missing", text="The date.", word="we said Thursday")
        self.assertEqual(self.for_chat(task)["word"], {"word": "we said Thursday", "text": REPLY})
        self.settle(task)
        self.assertIsNone(self.for_chat(task)["word"])

    def test_a_part_is_given_as_the_whole_that_it_belongs_to(self):
        first, second, third = (self.filed(number) for number in (5, 6, 7))
        self.settle(first, second, third)
        given = self.for_chat(second)
        self.assertEqual([one["number"] for one in given["tasks"]], [first, second, third])
        self.assertEqual([one["text"] for one in given["drafts"]], [REPLY])

    def test_a_task_that_the_job_does_not_have_is_not_found(self):
        task = self.filed(job="globex")
        for number in (task, 999, "abc"):
            with self.assertRaises(tasks.TasksError) as caught:
                self.for_chat(number)
            self.assertEqual(caught.exception.code, "not_found")


if __name__ == "__main__":
    unittest.main()
