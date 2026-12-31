"""The tasks of a job in its bot: the list, the card of a task with its reply, and what a press
does.

The chats, the looks and the replies are those of the records. The agent that answers questions
(`Memory`) is a stand-in, so that a test sees whether it was given anything."""

import contextlib
import unittest
from types import SimpleNamespace
from unittest import mock

from jobos import ring
from jobos.server import clock, forgetting, telling
from jobos.server.bot import bots, records, tasks
from tests import bot_case, test_page_tasks_browser
from tests.bot_case import ADMIN, KEEPER, OWNER, READER, BotCase
from tests.promises_case import noted
from tests.telling_case import COUNT, MEETING, REPLY, SCREEN, LooksCase, TellingCase, at
from tests.test_bot_records import Agent
from tests.test_server_tasks import CHAT, OTHER_CHAT, SINCE, delivery, own

DAY = 4
"""From the Tuesday of `telling_case` to the day of a test, a Saturday."""


class Case(BotCase, LooksCase):
    """A job with chats, on a day on which the people of the bot are on it already."""

    def features(self):
        self.agent = Agent()
        return (records.Memory(self.agent, SimpleNamespace(ask=lambda job: None)), tasks.Tasks())

    def setUp(self):
        case = self
        with mock.patch.object(bot_case, "NOW", at("08:00", DAY)):
            BotCase.setUp(self)

        class Clock:
            """The clock of the bot's test, by the name that the tests of the chats have for it."""
            now = property(lambda _: case.now, lambda _, moment: setattr(case, "now", moment))
        self.clock, self.root, self.tasks = Clock(), self.home, self.store.tasks
        self.store.add_job("globex")
        for job in ("acme", "globex"):
            self.store.job_settings.change(job, {"zone": "UTC"}, "command")
        self.computer = self.store.pair(self.store.invite("acme"), "studio", "linux")[0]
        self.client = self.computer.id
        self.by = clock.of(self.store, "acme")
        self.now = at("09:15", DAY)

    def deliver(self, *messages, **more):
        """With messages, what a reader has read, and else what the bot is to tell."""
        return TellingCase.deliver(self, *messages, **more) if messages else BotCase.deliver(self)

    def asked(self, number, time="09:12", text=COUNT, **more):
        return super().asked(number, time, text, days=DAY, **more)

    def ready(self, number, text=REPLY, **more):
        """A task to which a reply is ready."""
        self.asked(number, **{key: more.pop(key) for key in ("time", "author", "chat")
                              if key in more})
        self.settled(number, text=text, **more)
        return number

    def opens(self, who=OWNER, *buttons):
        self.write(who, "/menu")
        for words in ("Tasks", *buttons):
            self.press(who, words)
        return self.last(who)

    def card(self, number, who=OWNER):
        """The card of a task, as somebody has it who opened it."""
        self.write(who, "/menu")
        self.press_data(who, f"tasks:show:{number}", self.last(who).number)
        return self.last(who)

    def task(self, number):
        return self.tasks.task("acme", number)

    def replies(self, number):
        """The words of the replies to a task that await the person."""
        return [one["text"] for one in self.task(number)["drafts"] if one["state"] == "ready"]


class Who(Case):
    def test_nobody_else_is_shown_a_task_or_a_reply(self):
        self.ready(12)
        draft = self.task(12)["drafts"][0]["id"]
        for who in (READER, KEEPER):
            self.write(who, "/menu")
            self.assertNotIn("Tasks", self.last(who).buttons)
            for data in ("", "open:0", "aside", "show:12", "done:12", f"done:12:{draft}", "drop:12",
                         "again:12", f"edit:12:{draft}", "keep:0"):
                self.assertEqual(self.press_data(who, f"tasks:{data}"), bots.NOT_YOURS)
            self.assertNotIn("returns", "".join(self.texts(who)))
        self.assertEqual((self.task(12)["state"], self.replies(12)), ("ready", [REPLY]))
        for who in (OWNER, ADMIN):
            self.assertIn(REPLY, self.card(12, who).text)

    def test_nor_what_somebody_was_shown_who_was_an_admin(self):
        """The button of an old message is looked at when it is pressed, and so is an answer."""
        self.ready(12)
        self.card(12, ADMIN)
        self.press(ADMIN, "Edit")
        self.store.people.give("acme", "owner", ADMIN, "subscriber")
        self.write(ADMIN, "Yes, they are in it.")
        self.assertEqual(self.last(ADMIN).text, bots.TOO_LATE.parts[0])
        self.assertEqual(self.press(ADMIN, "Edit"), bots.NOT_YOURS)
        self.assertEqual(self.replies(12), [REPLY])


class Listed(Case):
    def test_the_headings_and_the_order_of_the_page(self):
        """What is due first comes first. What has no day counts as due today."""
        self.asked(11, "09:01", "Can you take the key?", author="Ben Sample", chat=OTHER_CHAT)
        self.tasks.mine("acme", 11)
        self.ready(12, resting=(MEETING, SCREEN))
        self.asked(13, "09:13", "Please send me the plan.", author="Dee Fourth", chat="19:dee")
        self.settled(13, outcome="to_do", what="the plan", to_do="send the plan", by="2026-03-13")
        self.asked(14, "09:14", "Who has the van?", author="Tom Fifth", chat="19:tom")
        self.now = at("09:20", DAY)
        shown = self.opens()
        self.assertEqual(shown.text, (
            "Tasks\n\nYours \u00b7 3\n"
            "13  Dee Fourth, 09:15: the plan. To do by Friday, 13 March.\n"
            "11  Ben Sample, 09:15: \"Can you take the key?\".\n"
            f"12  Ada Example, 09:15: \"{COUNT[:77]}...\". A reply is ready.\n\n"
            "New \u00b7 1\n"
            "14  Tom Fifth, 09:15: \"Who has the van?\"."))
        self.assertEqual([words for _, words in shown.marks],
                         ["Tasks", "Yours \u00b7 3", "New \u00b7 1"])
        self.assertEqual(shown.rows, [["13 Dee Fourth", "11 Ben Sample"],
                                      ["12 Ada Example", "14 Tom Fifth"], ["Menu"]])
        self.press(OWNER, "12 Ada Example")
        self.assertIn(REPLY, self.last(OWNER).text)
        self.press(OWNER, "Tasks")
        self.assertEqual(self.last(OWNER).text, shown.text)

    def test_a_look_whose_time_is_up_is_with_nobody(self):
        """The agent has stopped, and nobody else has asked since."""
        self.asked(12)
        self.look(12)
        self.assertIn("With your agent \u00b7 1\n12  ", self.opens().text)
        self.assertTrue(self.card(12).text.endswith("It is with your agent."))
        for number, shows in ((13, lambda: self.opens().text), (14, lambda: self.card(14).text)):
            self.asked(number, chat=f"19:{number}")
            self.look(number)
            self.now += self.store.looks.numbers.try_seconds + 1
            self.assertNotIn("ith your agent", shows())

    def test_a_chat_with_a_title_and_whom_the_person_waits_for(self):
        self.asked(12, title="North shelves", kind="group")
        self.tasks.mine("acme", 12)
        self.assertIn("12  Ada Example, in \"North shelves\", 09:15:", self.opens().text)
        self.press_data(OWNER, "tasks:show:12", self.last(OWNER).number)
        with self.store.transaction() as db:
            db.execute("UPDATE tasks SET state = 'waiting', whom = 'Ben Sample' WHERE id = 12")
        self.assertRegex(self.opens().text, "You wait for \u00b7 1\n12  Ben Sample, in ")
        self.assertTrue(self.card(12).text.endswith("You wait for Ben Sample."))

    def test_a_long_list_comes_in_pages(self):
        for number in range(1, 20):
            self.asked(number, f"08:{number:02}", f"Question {number}?", chat=f"19:{number}")
            if number == 8:
                self.assertEqual(self.opens().rows[4:], [["Menu"]])
        first = self.opens()
        self.assertEqual(first.text.count("Question"), 8)
        self.assertEqual(first.rows[4:], [["More"], ["Menu"]])
        self.press(OWNER, "More")
        self.assertEqual(self.last(OWNER).rows[4:], [["Back", "More"], ["Menu"]])
        self.press(OWNER, "More")
        last = self.last(OWNER)
        self.assertEqual((last.text.count("Question"), last.rows[2:]), (3, [["Back"], ["Menu"]]))
        self.assertIn("New \u00b7 19\n", last.text)
        for number in range(1, 8):
            self.tasks.close("acme", number, "done")
        self.press(OWNER, "Back")
        self.assertEqual(self.last(OWNER).text.count("Question"), 4)
        self.assertEqual(self.press_data(OWNER, "tasks:open:16", last.number), "")
        self.assertEqual(self.last(OWNER).text.count("Question"), 8, "it has got shorter")

    def test_nothing(self):
        shown = self.opens()
        self.assertEqual((shown.text, shown.rows), (f"Tasks\n\n{tasks.NOT_READ}", [["Menu"]]))
        self.assertEqual(tasks.NOT_READ, test_page_tasks_browser.UNREAD)
        self.asked(12)
        self.tasks.close("acme", 12, "done")
        self.now = at("10:00", DAY + 1)
        self.assertEqual(self.opens().text, (
            f"Tasks\n\n{test_page_tasks_browser.NOTHING} The last message was read at 09:14 "
            "yesterday."))

    def test_a_list_that_is_old_says_so(self):
        """Nothing new is on it while the reader cannot read."""
        self.ready(12)
        self.now += 60
        for _ in range(40):
            self.now += 60
            self.tasks.file("acme", self.client, delivery(ok=False, error="signed_out",
                                                          detail="The words of Ada Example."))
        self.assertTrue(self.opens().text.startswith(
            "Tasks\nTeams asks you to sign in, so no message has been read since 09:15.\nThe tab "
            'of the reader stands in the group "JobOS" of your Chrome.\n\nYours'))

    def test_the_looks_of_the_day_and_that_no_agent_asks_for_work(self):
        self.asked(12)
        self.assertNotIn("look", self.opens().text)
        self.store.looks.next("acme", False, self.now)
        self.assertTrue(self.opens().text.endswith("0 of the 20 looks of today are used."))
        self.now += 3600
        shown = self.opens().text
        self.assertTrue(shown.endswith(
            "No agent asks for work since 09:15. Replies are drafted while they are on and "
            "Hermes's gateway runs."), shown)
        self.assertNotIn("asks for work", shown.partition("\n12  ")[2].partition("\n")[0])

    def test_what_is_set_aside_and_how_it_comes_back(self):
        self.asked(12)
        self.now += 60
        self.deliver(own(int(self.now * 1000) - SINCE, "On it."), chat=CHAT, title="Ada Example")
        self.now += 60
        shown = self.opens()
        self.assertTrue(shown.text.endswith("Set aside: 1 you answered in your own words."), shown)
        self.assertEqual(shown.rows, [["Set aside", "Menu"]])
        self.press(OWNER, "Set aside")
        shown = self.last(OWNER)
        self.assertIn("Set aside\n\nYou answered in your own words \u00b7 1\n"
                      "12  Ada Example, 09:15: ", shown.text)
        self.assertTrue(shown.text.endswith(
            'You wrote here at 09:16, after the question: "On it.".'), shown.text)
        self.assertEqual(shown.rows, [["12 Ada Example"], ["Tasks", "Menu"]])
        self.press(OWNER, "12 Ada Example")
        shown = self.last(OWNER)
        self.assertTrue(shown.text.endswith("It is set aside: you answered in your own words."))
        self.assertEqual(shown.rows, [["Open again"], ["Tasks", "Menu"]])
        self.press(OWNER, "Open again")
        self.assertEqual(self.task(12)["state"], "yours")
        self.assertEqual(self.last(OWNER).rows, [["It is done", "Dismiss"], ["Tasks", "Menu"]])
        self.assertEqual(self.press_data(OWNER, "tasks:aside", shown.number), "")
        self.assertEqual(self.last(OWNER).text, "Set aside\n\nNothing is set aside.")

    def test_no_password_leaves_with_a_list_or_a_card(self):
        self.asked(12, text="The password is Rutabaga-77. Is that right?")
        for shown in (self.opens(), self.card(12)):
            self.assertIn("The password is", shown.text)
            self.assertNotIn("Rutabaga", shown.text)


class Cards(Case):
    def test_what_was_asked_what_the_reply_rests_on_and_the_reply(self):
        """The words are those of the message (`tests/test_telling_text.py`), without what asks for
        an answer in words."""
        self.ready(12, resting=(MEETING, SCREEN))
        shown = self.card(12)
        task = telling.for_a_messenger(self.store, "acme", self.task(12))
        [told] = [telling.message(self.store.job("acme"), [task], self.by, self.now)["text"]]
        self.assertEqual(shown.text, told.partition(" Or answer here")[0])
        self.assertTrue(shown.text.startswith("acme, task 12. Ada Example asks, 09:12:\n"))
        self.assertTrue(shown.text.endswith(
            f"Your reply:\n\n{REPLY}\n\nCopy it into the chat yourself."))
        self.assertEqual(shown.marks, [("code", REPLY)])
        self.assertEqual(shown.rows,
                         [["Copy", "Edit"], ["It is done", "Dismiss"], ["Tasks", "Menu"]])

    def test_the_reply_is_the_one_that_is_stored(self):
        """Also with signs that Telegram could take for marks."""
        text = "*No*, the _returns_  are [apart](x).\n\n1,204 <b>without</b> them \U0001f642"
        self.ready(12, text)
        shown = self.card(12)
        self.assertEqual(self.replies(12), [text])
        self.assertEqual(shown.marks, [("pre", text)])
        self.assertEqual(shown.buttons["Copy"], {"text": "Copy", "copy_text": {"text": text}})

    def test_a_longer_one_is_copied_from_its_block(self):
        for length, copies in ((256, True), (257, False)):
            with self.subTest(length=length):
                number = self.ready(length, "a" * length, chat=f"19:{length}")
                shown = self.card(number)
                self.assertEqual("Copy" in shown.buttons, copies)
                self.assertEqual("A tap on the reply copies it." in shown.text, not copies)
                self.assertEqual(shown.marks, [("code", "a" * length)])

    def test_one_without_its_password_cannot_be_copied(self):
        self.asked(12)
        with self.finding():
            self.tasks.draft("acme", 12, "The password is Rutabaga-77.")
        shown = self.card(12)
        self.assertNotIn("Rutabaga", repr(self.there.shown))
        self.assertNotIn("Copy", shown.buttons)
        self.assertTrue(shown.text.endswith("Something secret is left out of the reply here. The "
                                            "page has all of it."), shown.text)

    def test_one_whose_words_were_taken_out_is_none(self):
        self.ready(12)
        forgetting.forget_words(self.store, "acme", 12, self.now, "command")
        shown = self.card(12)
        self.assertNotIn("Your reply", shown.text)
        self.assertEqual(shown.rows, [["It is done", "Dismiss"], ["Tasks", "Menu"]])

    def test_several_to_choose_from(self):
        self.ready(12, choices=[{"label": "this week", "text": "Thursday at 14:00."},
                                {"label": "next week", "text": "Tuesday morning?"}])
        shown = self.card(12)
        self.assertIn("If this week:\nThursday at 14:00.\n\nIf next week:\nTuesday morning?",
                      shown.text)
        self.assertTrue(shown.text.endswith("Copy one of them into the chat yourself."))
        self.assertEqual(shown.rows, [["Copy: this week", "Copy: next week"], ["Edit"],
                                      ["It is done", "Dismiss"], ["Tasks", "Menu"]])
        self.assertEqual(shown.buttons["Copy: next week"]["copy_text"],
                         {"text": "Tuesday morning?"})

    def test_what_is_missing_or_to_be_done(self):
        self.asked(12)
        self.settled(12, outcome="missing", text="the release that is there now")
        self.assertIn(". Something is missing.", self.opens().text)
        shown = self.card(12)
        self.assertTrue(shown.text.endswith(
            "There is no reply for this yet. Not known: the release that is there now."))
        self.assertEqual(shown.rows, [["It is done", "Dismiss"], ["Tasks", "Menu"]])
        self.asked(16, chat=OTHER_CHAT)
        self.settled(16, outcome="to_do", to_do="the report on the returns", by="2026-03-13")
        self.assertTrue(self.card(16).text.endswith(
            "To do by Friday, 13 March: the report on the returns."))

    def test_whom_the_person_waits_for_once_it_is_sent(self):
        self.ready(12, waits_for="Ben Sample")
        self.assertTrue(self.card(12).text.endswith(
            "Once you have sent your reply, you wait for Ben Sample."))

    def test_why_there_is_no_reply_yet(self):
        self.store.looks.next("acme", False, self.now - 60)
        self.asked(12)
        shown = self.card(12).text
        self.assertRegex(shown, r"\n\nYou are away\. It is looked at when you are back\.$")
        self.assertIn("...\". You are away. It is looked at", self.opens().text)
        self.now += 600
        ended = int(self.now) - 60
        self.store.record_segment(self.client, "acme", ring.segment_name(ring.VIDEO, ended - 200),
                                  ring.VIDEO, ended - 200, 10, f"{ended:064x}", ended)
        self.assertRegex(self.card(12).text, r"\n\nNo agent asks for work since 09:14\. [^\n]*$")

    def test_a_promise(self):
        """It has no message and takes no reply, so there is nothing to dismiss."""
        number = noted(self.store, self.computer, at("10:24", DAY - 1), "Send the plan by Friday",
                       "I'll send you the plan, password Rutabaga-77", at("10:02", DAY - 1))
        self.assertIn(f"\n{number}  You promised it, meeting of Friday 10:02, 09:15: Send the plan "
                      "by Friday. Not checked by you.", self.opens().text)
        shown = self.card(number)
        self.assertTrue(shown.text.startswith(
            f"acme, task {number}. You promised it, meeting of Friday 10:02:\n"
            "Send the plan by Friday\nin the words: \"I'll send you the plan, "), shown.text)
        self.assertNotIn("Rutabaga", shown.text)
        self.assertTrue(shown.text.endswith("\nNoted by your agent, not checked by you."))
        self.assertEqual(shown.rows, [["It is done"], ["Tasks", "Menu"]])
        self.press(OWNER, "It is done")
        self.assertEqual(self.task(number)["why"], "done")

    def test_a_task_that_goes_with_another_one(self):
        self.asked(12)
        self.asked(13, "09:13", "And the south shelves?")
        self.tasks.same("acme", 13, 12)
        shown = self.card(13)
        self.assertTrue(shown.text.startswith("acme, tasks 12 and 13. "), shown.text)
        self.assertIn("done:12", shown.buttons["It is done"]["callback_data"])

    def test_one_that_is_none_of_this_job(self):
        self.asked(12, job="globex")
        self.asked(14)
        for data in ("show:12", "done:12", "drop:12", "again:12", "edit:12:1"):
            self.write(OWNER, "/menu")
            self.assertEqual(self.press_data(OWNER, f"tasks:{data}", self.last(OWNER).number),
                             "This job has no task of that number.")
        self.assertEqual(self.tasks.task("globex", 12)["state"], "new")


class Closing(Case):
    def lines(self):
        """The ways and the words of what the record of changes has of the tasks."""
        return [(line["way"], line["what"], line["name"]) for line in
                reversed(self.store.changes.listed("acme")) if line["what"].startswith("task_")]

    def test_it_is_done_and_it_is_opened_again(self):
        self.asked(12)
        self.card(12)
        self.press(OWNER, "It is done")
        shown = self.last(OWNER)
        self.assertEqual((self.task(12)["state"], self.task(12)["why"]), ("closed", "done"))
        self.assertTrue(shown.text.startswith("acme, task 12. Ada Example asks, 09:12:"))
        self.assertTrue(shown.text.endswith("It is closed: it is done."))
        self.assertEqual(shown.rows, [["Open again"], ["Tasks", "Menu"]])
        self.press(OWNER, "Open again")
        self.assertEqual(self.task(12)["state"], "yours")
        self.press(OWNER, "Dismiss")
        self.assertEqual((self.task(12)["state"], self.task(12)["why"]), ("closed", "dismissed"))
        self.assertEqual([way for way, *_ in self.lines()], ["bot"] * 3)

    def test_a_reply_that_goes_with_it_is_asked_about(self):
        for number, words, asks, yes, why in (
                (12, "It is done", "Is task 12 done?", "Yes, it is done", "done"),
                (13, "Dismiss", "Dismiss task 13?", "Yes, dismiss it", "dismissed")):
            with self.subTest(words=words):
                self.ready(number, chat=f"19:{number}")
                self.card(number)
                self.press(OWNER, words)
                shown = self.last(OWNER)
                self.assertIn(REPLY, shown.text)
                self.assertTrue(shown.text.endswith(
                    f"{asks} The reply is not offered any more then."))
                self.assertEqual(shown.rows, [[yes, "No"]])
                self.assertEqual(self.replies(number), [REPLY])
                self.press(OWNER, "No")
                self.assertIn("Copy", self.last(OWNER).buttons)
                self.assertEqual(self.replies(number), [REPLY])
                self.press(OWNER, words)
                self.press(OWNER, yes)
                self.assertEqual((self.task(number)["why"], self.replies(number)), (why, []))

    def test_a_yes_is_for_the_reply_that_they_had_before_them(self):
        self.ready(12)
        self.card(12)
        self.press(OWNER, "It is done")
        self.settled(12, text="Yes, since Monday.")
        self.press(OWNER, "Yes, it is done")
        shown = self.last(OWNER)
        self.assertIn("Yes, since Monday.", shown.text)
        self.assertEqual((shown.rows, self.replies(12)),
                         ([["Yes, it is done", "No"]], ["Yes, since Monday."]))
        self.press(OWNER, "Yes, it is done")
        self.assertEqual(self.task(12)["state"], "closed")

    def test_one_that_is_closed_already_says_why(self):
        self.ready(12)
        self.card(12)
        self.now += 60
        self.sends(REPLY)
        self.assertEqual(self.task(12)["why"], "sent")
        self.press(OWNER, "Dismiss")
        self.assertTrue(self.last(OWNER).text.endswith("It is closed: its draft was sent."))
        self.assertEqual((self.task(12)["why"], self.lines()), ("sent", []))


class Edit(Case):
    OWN = "No. They are counted apart since Monday, *all* of them."

    def edits(self, number=12, who=OWNER):
        self.card(number, who)
        self.press(who, "Edit")
        return self.last(who)

    def test_it_is_kept_once_they_say_so_and_not_before(self):
        self.ready(12, resting=(MEETING,))
        asks = self.edits()
        self.assertTrue(asks.text.startswith("Write your reply to task 12 here, as it should be."))
        self.assertEqual(asks.rows, [["Cancel"]])
        self.write(OWNER, self.OWN)
        shown = self.last(OWNER)
        self.assertEqual(shown.marks, [("code", self.OWN)])
        self.assertEqual(shown.rows, [["Keep it", "Write it again"], ["Leave the other one"]])
        self.assertEqual(self.replies(12), [REPLY])
        self.press(OWNER, "Keep it")
        self.assertEqual(self.replies(12), [self.OWN])
        shown = self.last(OWNER)
        self.assertEqual((shown.marks, shown.buttons["Copy"]["copy_text"]),
                         ([("code", self.OWN)], {"text": self.OWN}))
        self.assertEqual(self.agent.asked, [])

    def test_what_they_send_then_is_that_reply(self):
        """The reader finds it in the chat, and the task goes."""
        self.ready(12)
        self.edits()
        self.write(OWNER, self.OWN)
        self.press(OWNER, "Keep it")
        self.now += 60
        self.sends(self.OWN)
        self.assertEqual((self.task(12)["state"], self.task(12)["why"]), ("closed", "sent"))

    def test_the_other_one_stays_where_they_leave_it_or_cancel(self):
        self.ready(12)
        self.edits()
        self.press(OWNER, "Cancel")
        self.write(OWNER, self.OWN)
        self.assertNotIn("Keep it", self.last(OWNER).buttons)
        self.edits()
        self.write(OWNER, self.OWN)
        self.press(OWNER, "Leave the other one")
        self.assertIn(REPLY, self.last(OWNER).text)
        self.assertEqual(self.replies(12), [REPLY])

    def test_a_yes_keeps_the_words_that_stand_above_it_and_once(self):
        self.ready(12)
        self.edits()
        self.write(OWNER, "One.")
        first = self.last(OWNER)
        self.press(OWNER, "Write it again")
        self.write(OWNER, "Two.")
        yes = self.last(OWNER)
        self.assertEqual(self.press(OWNER, "Keep it", first.number), tasks.OVER)
        self.assertEqual(self.replies(12), [REPLY])
        data = yes.buttons["Keep it"]["callback_data"]
        self.assertEqual(self.press_data(ADMIN, data), tasks.OVER, "the words of somebody else")
        self.press(OWNER, "Keep it", yes.number)
        self.assertEqual(self.replies(12), ["Two."])
        self.settled(12, text="Three.")
        self.assertEqual(self.press_data(OWNER, data, yes.number), tasks.OVER)
        self.assertEqual(self.replies(12), ["Three."])

    def test_another_one_that_came_meanwhile_is_shown_before_theirs_takes_its_place(self):
        self.ready(12)
        for theirs in (False, True):
            self.edits()
            self.write(OWNER, self.OWN)
            self.settled(12, text="Yes, since Monday.")
            self.press(OWNER, "Keep it")
            self.assertEqual(self.replies(12), ["Yes, since Monday."])
            shown = self.last(OWNER)
            self.assertEqual([words for mark, words in shown.marks if mark == "code"],
                             ["Yes, since Monday.", self.OWN])
            self.assertEqual(shown.rows, [["Keep mine", "Leave this one"]])
            self.press(OWNER, "Keep mine" if theirs else "Leave this one")
            left = self.OWN if theirs else "Yes, since Monday."
            self.assertEqual(self.replies(12), [left])
            self.assertEqual(self.last(OWNER).buttons["Copy"]["copy_text"], {"text": left})

    def test_and_so_is_one_after_that(self):
        self.ready(12)
        self.edits()
        self.write(OWNER, self.OWN)
        self.settled(12, text="Two.")
        self.press(OWNER, "Keep it")
        self.settled(12, text="Three.")
        self.press(OWNER, "Keep mine")
        self.assertIn(("code", "Three."), self.last(OWNER).marks)
        self.assertEqual(self.replies(12), ["Three."])

    def test_a_reply_that_is_there_no_more_is_not_edited(self):
        self.ready(12)
        self.card(12)
        self.settled(12, text="Yes, since Monday.")
        self.assertEqual(self.press(OWNER, "Edit"), tasks.LATE)
        self.assertIn("Yes, since Monday.", self.last(OWNER).text)
        self.press(OWNER, "Edit")
        self.now += 60
        self.sends("Yes, since Monday.")
        self.write(OWNER, self.OWN)
        self.assertEqual(self.press(OWNER, "Keep it"), "This task is closed and takes no draft.")
        self.assertEqual((self.task(12)["why"], self.replies(12)), ("sent", []))
        self.assertEqual(self.press_data(OWNER, "tasks:edit:12:0", self.last(OWNER).number),
                         tasks.LATE)
        self.assertTrue(self.last(OWNER).text.endswith("It is closed: its draft was sent."))

    def test_a_picture_is_no_reply(self):
        self.ready(12)
        self.edits()
        self.write(OWNER, None, picture=b"\xff\xd8\xff")
        self.assertEqual((self.last(OWNER).text, self.last(OWNER).rows),
                         (tasks.NO_WORDS, [["Cancel"]]))
        self.write(OWNER, self.OWN)
        self.assertEqual(self.last(OWNER).marks, [("code", self.OWN)])


class NeverToTheAgent(Case):
    """Whoever writes a reply to a colleague is not to find it asked of an agent."""

    WORDS = "No, Ben. We leave them out."

    def setUp(self):
        super().setUp()
        self.ready(12)

    def ask(self):
        self.write(OWNER, "/menu")
        self.press(OWNER, "Memory")
        self.press(OWNER, "Ask")
        self.write(OWNER, "What did I do?")

    def writes(self):
        """The words come as those of a reply, or as nothing, and in no case to the agent."""
        self.write(OWNER, self.WORDS)
        self.assertEqual([text for _, text, *_ in self.agent.asked], ["What did I do?"])

    def test_the_answer_came_first(self):
        self.ask()
        self.card(12)
        self.press(OWNER, "Edit")
        self.writes()
        self.assertIn("Keep it", self.last(OWNER).buttons)

    def test_the_edit_was_opened_first(self):
        """The answer of the agent is the last message in the chat then."""
        self.held = True
        self.ask()
        self.card(12)
        self.press(OWNER, "Edit")
        self.held = False
        self.work()
        self.writes()
        self.assertIn("Keep it", self.last(OWNER).buttons)

    def test_the_agent_is_still_at_the_question(self):
        self.held = True
        self.ask()
        self.card(12)
        self.press(OWNER, "Edit")
        self.write(OWNER, self.WORDS)
        self.assertIn("Keep it", self.last(OWNER).buttons)
        self.held = False
        self.work()
        self.assertEqual([text for _, text, *_ in self.agent.asked], ["What did I do?"])

    def test_the_time_for_the_edit_is_over(self):
        for later in (tasks.WAITS + 1, tasks.WAITS + 3599):
            with self.subTest(later=later):
                self.held = True
                self.agent.asked.clear()
                self.ask()
                self.card(12)
                self.press(OWNER, "Edit")
                self.held = False
                self.work()
                self.now += later
                self.writes()
                self.assertEqual(self.last(OWNER).text, bots.TOO_LATE.parts[0])

    def test_and_the_agent_is_still_at_the_question(self):
        self.held = True
        self.ask()
        self.card(12)
        self.press(OWNER, "Edit")
        self.now += tasks.WAITS + 1
        self.write(OWNER, self.WORDS)
        self.assertEqual(self.last(OWNER).text, bots.TOO_LATE.parts[0])
        self.held = False
        self.work()
        self.assertEqual([text for _, text, *_ in self.agent.asked], ["What did I do?"])

    def test_the_agent_is_done_at_the_moment_at_which_something_comes(self):
        """The question to the agent ends between the look at who takes the words and the look at
        them."""
        self.held = True
        self.ask()
        said = records.Memory.said

        def ends(memory, *given):
            self.held = False
            self.work()
            return said(memory, *given)
        with mock.patch.object(records.Memory, "said", ends):
            self.writes()
        self.assertEqual(self.last(OWNER).text, records.WRITE_AGAIN)
        self.write(OWNER, "And today?")
        self.assertEqual([text for _, text, *_ in self.agent.asked],
                         ["What did I do?", "And today?"])


if __name__ == "__main__":
    unittest.main()
