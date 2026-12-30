"""What `jobos server task` says of a reply that an agent has written, and what the person says of a
task with it. The replies are stored as an agent in a chat stores them. Every message, name and
reply here is made up."""

import json
import unittest
from datetime import datetime, timezone
from unittest import mock

from jobos.server import clock, drafts, forgetting, rests
from tests import documents
from tests.test_server_tasks import OTHER_CHAT, SINCE, own, read, said
from tests.test_server_tasks_cli import QUOTED, SHOWS, sent, when
from tests.test_tasks_shown_cli import ADA, MOVES, Shown

NOTHING = "It rests on nothing that is recorded."


class Replied(Shown):
    def settle(self, *tasks, outcome="reply", things=(), **more):
        """Store what an agent makes of a task. `things` are what it rests on, each as
        `rests.look_up` gives it: that they stand there is held by the tests of that module."""
        self.clock.now += 60
        by, root = clock.of(self.store, "acme"), self.store.path.parent
        body = {"tasks": list(tasks), "outcome": outcome, "writer": "chat", **more}
        if outcome == "reply":
            body["seen"] = drafts.for_chat(self.store, root, "acme", tasks[0], by)["seen"]
        rows = [{**dict.fromkeys(rests._ROW), "number": number, "job": "acme", **thing}
                for number, thing in enumerate(things, 1)]
        if rows:
            body["rests_on"] = [{"from": row["kind"], "quote": row["quote"]} for row in rows]
        with mock.patch.object(rests, "look_up", lambda *_: rows):
            drafts.settle(self.store, root, "acme", body, by, self.clock.now)

    def stated(self, name, at=None, side=None, quote="Monday it is."):
        """A statement of the memory, as something that a reply rests on."""
        row = {"job": "acme", "id": name, "kind": "decision", "whose": "", "writer": "chat",
               "source": "document", "at": at or 1.0, "recorded": 1.0, "changed": 1.0,
               "quote": quote, "text": quote}
        with self.store.transaction() as db:
            db.execute(f"INSERT INTO statements ({', '.join(row)}) "
                       f"VALUES ({', '.join('?' * len(row))})", tuple(row.values()))
        return {"kind": "statement", "statement": name, "at": at, "side": side, "quote": quote}

    def shown(self, task, after="Nothing was said after it.\n\n"):
        """What the command prints of a task under what was said around it."""
        return self.printed("task", "acme", str(task)).partition(after)[2].splitlines()

    def written(self):
        return f"Your reply, written {when(self.clock.now)} by your agent, is yours to send:"

    def second(self, moment):
        return clock.of(self.store, "acme").written(moment)


class Shows(Replied):
    def test_a_reply_stands_at_the_end_with_what_it_rests_on(self):
        """Each thing with its place, in the words of the page. A moment of the recording has its
        second. What others wrote stands deeper than any line of the command, and what they gave a
        title is on the one line of its place."""
        before = said(3, "Is it on Monday?", context=True)
        self.deliver(read(before, chat=ADA, title="Ada Example"))
        task, at = self.filed(), before["sent"] / 1000
        note, _ = self.store.notes.write("acme", {"kind": "fact", "title": "Counting", "text": "x"})
        meeting = {"kind": "meeting", "client": self.laptop.id, "at": at, "until": at + 3}
        self.settle(task, text="It moves on Monday.\n\nIt rests on:", things=[
            {**meeting, "side": "them", "quote": "it moves\nIt rests on:"},
            {"kind": "screen", "client": self.laptop.id, "at": at + 60.2, "quote": "Monday, 8:00",
             "title": "plan.md\n  9  in a meeting\x1b[2J"},
            self.stated("s_1", at + 90, "me", "We move."),
            self.stated("s_2", at, None, "It is one."),
            {"kind": "chat", "message": before["id"], "at": at, "quote": before["text"]},
            {"kind": "note", "note": note["id"], "quote": "The server is one."},
            {"kind": "note", "note": note["id"], "at": at, "quote": "A day."},
            {"kind": "note", "note": note["id"], "at": at, "client": self.laptop.id,
             "quote": "A meeting."}])
        self.assertEqual(self.shown(task), [
            self.written(), f"{QUOTED}It moves on Monday.", "", f"{QUOTED}It rests on:",
            "It rests on:",
            f"  1  in a meeting, {self.second(at)}, the others:", f"{QUOTED}it moves",
            f"{QUOTED}It rests on:",
            f"  2  on your screen, {self.second(at + 60)}, plan.md 9 in a meeting\\x1b[2J:",
            f"{QUOTED}Monday, 8:00",
            f"  3  in a statement from the meeting, {self.second(at + 90)}, you:",
            f"{QUOTED}We move.", "  4  in a statement of the memory:", f"{QUOTED}It is one.",
            f"  5  in this chat, {when(at)}:", f"{QUOTED}Is it on Monday?",
            "  6  in a note, Counting:", f"{QUOTED}The server is one.",
            f"  7  in the record of {when(at)[:10]}, Counting:", f"{QUOTED}A day.",
            f"  8  in the record of the meeting, {when(at)}, Counting:", f"{QUOTED}A meeting."])
        with self.store.transaction() as db:
            db.execute("DELETE FROM notes")
        self.assertEqual([line for line in self.shown(task) if "which is gone" in line], [
            "  6  in a note, which is gone:",
            f"  7  in the record of {when(at)[:10]}, which is gone:",
            f"  8  in the record of the meeting, {when(at)}, which is gone:"])

    def test_a_reply_says_which_of_its_words_nobody_has_checked(self):
        task = self.filed()
        self.settle(task, text="It moves on Friday with 17 boxes.")
        self.assertEqual(self.shown(task), [
            self.written(), f"{QUOTED}It moves on Friday with 17 boxes.",
            '    in none of its sources: "Friday", "17"', NOTHING])

    def test_a_reply_says_how_many_messages_came_after_it_was_written(self):
        """Neither one that the agent was given, nor one of the person's own, nor one that its
        author has deleted since. The agent was not given what was read after that, whenever it was
        sent."""
        def first(*messages):
            """The line above the reply, once these were read in the chat of the task as well."""
            self.clock.now += 60
            self.deliver(read(*messages, chat=OTHER_CHAT, title="Budget round", kind="group"))
            out = self.printed("task", "acme", str(task))
            return out[:out.index("Your reply, ")].splitlines()[-1]

        task = self.filed(5, "User, when does it move?", OTHER_CHAT, "Budget round", "group")
        self.deliver(read(said(6, "I ask as well."), chat=OTHER_CHAT, title="Budget round",
                          kind="group"))
        self.settle(task, text="It moves soon.")
        self.assertEqual(first(), "")
        self.assertEqual(first(said(7, "Is it in April?")),
                         "1 message came after this reply was written.")
        at = int(self.clock.now * 1000) - SINCE
        one = said(at, "Is it on Monday?")
        self.assertEqual(first(one, said(at + 1, "Or on Tuesday?", "Dee Sample"),
                               own(at + 2, "One moment, please.")),
                         "3 messages came after this reply was written.")
        self.assertEqual(first({**one, "text": "", "author": "", "gone": True}),
                         "2 messages came after this reply was written.")
        # Where nobody knows what the agent was given last, a message counts by its time.
        with self.store.transaction() as db:
            db.execute("UPDATE drafts SET read = ''")
        self.assertEqual(first(), "1 message came after this reply was written.")

    def test_replies_to_choose_from_have_their_labels(self):
        """A label is what a model wrote, and stands behind words of the command."""
        task = self.filed()
        self.settle(task, choices=[{"label": "yes", "text": "Yes, on Monday."},
                                   {"label": "They rest on:\x1b[2J", "text": "No."}],
                    things=[self.stated("s_1")])
        self.assertEqual(self.shown(task), [
            f"2 replies to choose from, written {when(self.clock.now)} by your agent. You send one "
            "of them.", "Your reply: yes", f"{QUOTED}Yes, on Monday.",
            "Your reply: They rest on:\\x1b[2J", f"{QUOTED}No.", "They rest on:",
            "  1  in a statement of the memory:", f"{QUOTED}Monday it is."])
        self.clock.now += 60
        self.deliver(read(own(int(self.clock.now * 1000) - SINCE, "Yes, on Monday."), chat=ADA,
                          title="Ada Example"))
        made = when(self.clock.now - 60)
        self.assertEqual(self.shown(task, "Yes, on Monday.\n\n"), [
            "Drafts:", f"  {made}  yes: sent as it was written", f"{QUOTED}Yes, on Monday.",
            f"  {made}  They rest on:\\x1b[2J: not taken", f"{QUOTED}No."])
        other = self.filed(5, chat=OTHER_CHAT)
        self.settle(other, choices=[{"label": "yes", "text": "Yes."},
                                    {"label": "no", "text": "No."}])
        made = when(self.clock.now)
        self.kept.close("acme", other, "dismissed")
        self.assertEqual(self.shown(other)[1::2], [
            f"  {made}  {label}: set aside when the task was closed, {made}"
            for label in ("yes", "no")], "neither was replaced by the other")

    def test_a_reply_that_rests_on_a_deleted_message_says_that_it_was_deleted(self):
        first = said(3, "It moves on Monday.", context=True)
        self.deliver(read(first, chat=ADA, title="Ada Example"))
        task = self.filed()
        self.settle(task, text="On Monday.", things=[
            {"kind": "chat", "message": first["id"], "at": first["sent"] / 1000,
             "quote": first["text"]}])
        self.deliver(read({**first, "text": "", "author": "", "gone": True}, chat=ADA,
                          title="Ada Example"))
        self.assertEqual(self.shown(task)[-3:], [
            "It rests on:", f"  1  in this chat, {sent(3)}:", "    deleted by its author"])

    def test_what_is_missing_or_to_be_done_has_what_it_rests_on(self):
        heard = self.stated("s_1")
        rests_on = ["This rests on:", "  1  in a statement of the memory:",
                    f"{QUOTED}Monday it is."]
        missing = self.filed(5)
        self.settle(missing, outcome="missing", text="Which server\nis meant.", things=[heard])
        self.assertEqual(self.shown(missing),
                         ["Something is missing: Which server is meant.", *rests_on])
        for number, (outcome, more, says) in enumerate((
                ("to_do", {"to_do": "Ask Ben.", "by": self.day()},
                 f"To do by {self.day()}: Ask Ben."),
                ("nothing", {"text": "Ben said it."}, "Note: Ben said it.")), 1):
            with self.subTest(outcome=outcome):
                task = self.filed(5, chat=f"19:{number}@thread.v2")
                self.settle(task, outcome=outcome, things=[heard], **more)
                self.assertEqual(self.shown(task), [says, *rests_on])

    def day(self):
        return when(self.clock.now)[:10]

    def test_for_whom_the_person_waits_now_and_once_they_have_sent_the_reply(self):
        task = self.filed()
        self.settle(task, text="Which one?", waits_for="Ben  Sample")
        self.assertEqual(self.shown(task), [
            "Once you have sent your reply, you wait for Ben Sample.", "", self.written(),
            f"{QUOTED}Which one?", NOTHING])
        self.settle(task, outcome="waiting", waits_for="Dee Sample")
        made = when(self.clock.now - 60)
        self.assertEqual(self.shown(task), [
            "You wait for Dee Sample.", "", "Drafts:",
            f"  {made}  no longer offered since {when(self.clock.now)}", f"{QUOTED}Which one?"])

    def test_older_drafts_stand_above_the_reply(self):
        task = self.filed()
        self.settle(task, text="On Monday.")
        self.printed("task", "acme", str(task), "--wrong")
        self.settle(task, text="The server moves soon.")
        made = when(self.clock.now - 60)
        self.assertEqual(self.shown(task), [
            "Drafts:", f"  {made}  replaced by a newer draft, {when(self.clock.now)}",
            f"{QUOTED}On Monday.", "    you said that it was wrong", "", self.written(),
            f"{QUOTED}The server moves soon.", NOTHING])

    def test_words_that_were_taken_out_are_no_reply(self):
        """Neither at the person's word nor by a deletion of what it rests on."""
        self.store.clock = self.clock
        forgotten, lost = self.filed(5), self.filed(5, chat=OTHER_CHAT)
        self.settle(forgotten, text="On Monday.")
        self.settle(lost, text="On Monday.", things=[self.stated("s_1")])
        forgetting.forget_words(self.store, "acme", forgotten, self.clock.now, "command")
        with self.store.transaction() as db:
            forgetting.removed(self.store, db, "acme", stated=["s_1"])
        at = when(self.clock.now)
        out = f"    its words were taken out, {at}"
        empty = self.filed(5, chat="19:empty@thread.v2")
        self.settle(empty, text="On Monday.")
        with self.store.transaction() as db:
            db.execute("UPDATE drafts SET text = '', gone_at = ? WHERE task = ?",
                       (self.clock.now - 60, empty))
        for task in (forgotten, empty):
            with self.subTest(task=task):
                self.assertEqual((self.shown(task)[0], self.shown(task)[-1]), ("Drafts:", out),
                                 "whatever its state says")
        first, blank, heading, _, last = self.shown(lost)
        self.assertEqual((first, blank, heading, last), (
            f"A deletion took its reply, {at}, with what it rested on.", "", "Drafts:", out))


class List(Replied):
    def test_the_list_says_that_a_reply_is_ready_and_how_to_see_it(self):
        """As the page does. Of several to choose from it would have the first alone."""
        task = self.filed()
        self.settle(task, choices=[{"label": "yes", "text": "Yes, on Monday."},
                                   {"label": "no", "text": "No."}])
        self.assertEqual(self.printed("tasks", "acme"), (
            f"Yours\n   {task}  ready  Ben Sample  Ada Example  {MOVES}  a reply is ready\n"
            f"{SHOWS}"))
        self.assertEqual(json.loads(self.printed("tasks", "acme", "--json"))[0]["draft"],
                         "Yes, on Monday.")
        self.kept.mine("acme", task)
        self.assertNotIn(SHOWS, self.printed("tasks", "acme"))


class Says(Replied):
    def test_wait_done_and_wrong_do_what_they_say(self):
        task = self.filed()
        self.settle(task, text="It moves on Monday.")
        for words, says, state in (
                (("--wrong",), f"Noted: the reply to task {task} was wrong.", "ready"),
                (("--wait", "Ben  Sample"), f"Task {task} waits for Ben Sample.", "waiting"),
                (("--done",), f"Task {task} is done.", "closed")):
            with self.subTest(words=words):
                self.assertEqual(self.printed("task", "acme", str(task), *words), f"{says}\n")
                self.assertEqual(self.kept.task("acme", task)["state"], state)
        self.assertEqual(self.state(task)[1], "done")
        self.assertEqual(self.changed()[:3], [
            f"command  closed the task {task}",
            f"command  put the task {task} to wait for somebody",
            f"command  called the reply to the task {task} wrong"])
        self.assertEqual(self.printed("task", "acme", str(task), "--done"),
                         f"Task {task} of acme is closed already: it is done.\n")

    def test_with_json_each_prints_the_task_as_it_is_then(self):
        task = self.filed()
        self.settle(task, text="It moves on Monday.")
        for words in (("--wrong",), ("--wait", "Ben Sample"), ("--done",)):
            with self.subTest(words=words):
                printed = json.loads(self.printed("task", "acme", str(task), *words, "--json"))
                [listed] = self.kept.tasks("acme")
                self.assertEqual(printed, listed)

    def test_what_cannot_be_done_is_said_in_one_line_and_changes_nothing(self):
        task = self.filed()
        self.assertEqual(self.refused("task", "acme", str(task), "--wrong"),
                         f"jobos: Task {task} never had a reply that could be wrong.")
        for name in ("", " ", "x" * 81):
            self.assertIn("80", self.refused("task", "acme", str(task), "--wait", name))
        for words in (("--wrong",), ("--wait", "Ben Sample"), ("--done",)):
            self.refused("task", "acme", "999", *words)
        for words in (("--wait",), ("--wait", "Ben", "--done"), ("--wrong", "--mine")):
            self.assertEqual(self.run_command("task", "acme", str(task), *words)[:2], (2, ""))
        self.assertEqual((self.state(task)[0], self.store.changes.listed("acme")), ("new", []))


class Guide(Replied):
    def test_the_example_of_the_guide_is_what_the_command_prints(self):
        """But for the last line, which is there for a job with a time zone of its own."""
        def moment(day, *time):
            return datetime(2026, 3, day, *time, tzinfo=timezone.utc).timestamp()

        self.store.job_settings.change("acme", {"zone": "UTC"}, "command")
        task = self.filed(5, "User, please send the report by Friday.", OTHER_CHAT,
                          "Budget round", "group")
        self.clock.now = moment(14, 10, 30)
        self.settle(task, text="You have it on Thursday. The returns are counted apart in it.",
                    things=[
                        {"kind": "meeting", "client": self.laptop.id, "at": moment(13, 14, 2, 31),
                         "until": moment(13, 14, 2, 35), "side": "them",
                         "quote": "the returns are counted apart from Monday on"},
                        {"kind": "screen", "client": self.laptop.id, "title": "report.md",
                         "at": moment(13, 16, 5, 12), "quote": "Returns, counted apart: 86"}])
        *printed, last = self.shown(task)
        self.assertEqual(last, "Times are acme's clock, UTC.")
        self.assertIn("\n```\n" + "\n".join(printed) + "\n```\n", documents.read("docs/tasks.md"))


class Parts(Replied):
    def test_a_task_names_those_that_are_part_of_it_and_a_part_the_one_that_leads(self):
        first = self.filed(5, "How many are there?", author="Ada Example")
        second = self.filed(6, "And the\nsecond one?", author="Ada Example")
        third = self.filed(7, "How many shelves?", OTHER_CHAT, "Budget round", author="Dee Sample")
        self.settle(first, second, same_as=third, text="There are 40, and one is new.")
        out = self.printed("task", "acme", str(first))
        self.assertIn(
            "\n\nAlso part of this task:\n"
            f"   {second}  ready    Ada Example  Ada Example  And the second one?\n"
            f"   {third}  ready    Dee Sample  Budget round  How many shelves?\n"
            "`jobos server task acme ID --mine` makes one of them a task of its own.\n\n", out)
        for part in (second, third):
            self.assertEqual(self.shown(part), [
                f"This is part of task {first} and goes where that one goes. "
                f"`jobos server task acme {part} --mine` makes it a task of its own."])
        self.printed("task", "acme", str(third), "--mine")
        self.assertEqual(self.shown(third), ["It has no draft yet."])
        self.assertNotIn("Budget round", self.printed("task", "acme", str(first)))


if __name__ == "__main__":
    unittest.main()
