"""What `jobos server tasks`, `task`, `dismiss` and `reader` say of whose each task is: the headings
with their tasks, what was set aside and why, the ways out and back, and how the chats were read."""

import functools
import json
import re
import unittest
from datetime import datetime, timezone
from unittest import mock

from jobos.server import addressing, clock, tasks_cli
from jobos.server.store import Store
from jobos.server.tasks import DRAWN
from tests.test_server_tasks import OTHER_CHAT, SINCE, own, read, said
from tests.test_server_tasks_cli import QUOTED, SHOWS, CommandCase, sent, when

ADA = "19:ada@thread.v2"
LONG_AGO, FAR = "2020-01-02", "2999-01-02"
MOVES = "When does the server move?"


class Shown(CommandCase):
    def run_command(self, *words, **more):
        """The command runs at the moment that the test's clock shows, and so do its records."""
        with (mock.patch.object(tasks_cli.time, "time", self.clock),
              mock.patch.object(tasks_cli, "Store", functools.partial(Store, clock=self.clock))):
            return super().run_command(*words, **more)

    def put(self, task, state, **columns):
        """Bring a task into a state, with what the records keep of it there."""
        with self.store.transaction() as db:
            self.kept.put(db, task, state, self.clock.now, **columns)

    def group(self, number, text):
        """The number of a task of a group in which the person is not named."""
        return self.filed(number, text, OTHER_CHAT, "Budget round", kind="group")

    def filed(self, number=5, text=MOVES, chat=ADA, title="Ada Example", kind="two", **more):
        self.deliver(read(said(number, text, **more), chat=chat, title=title, kind=kind))
        return self.kept.tasks("acme")[0]["id"]

    def heads(self, *words):
        """The headings that the command prints, each with the numbers of the tasks under it."""
        found = []
        for line in self.own_lines(self.printed("tasks", "acme", *words).partition("\n\n")[0]):
            if number := re.match(r" +(\d+)  ", line):
                found[-1].append(int(number[1]))
            elif not line.startswith(" "):
                found.append([line])
        return found

    def changed(self):
        """What the record of changes says, the newest first, without the times."""
        return [line.split("  ", 1)[1] for line in self.printed("changes", "acme").splitlines()]


class Headed(Shown):
    def test_a_look_whose_time_is_up_is_said_to_be_with_nobody(self):
        """The agent has stopped, and so has the reader, whose next delivery would say so."""
        release = self.filed(6, "Which release is it?")
        self.put(release, "working")
        with self.store.transaction() as db:
            db.execute("INSERT INTO looks (job, source, conversation, tasks, why, asked_at, tries, "
                       "began) VALUES ('acme', 'teams', ?, ?, 'rule', 1, 1, 1)",
                       (ADA, json.dumps([release])))
        self.assertEqual(self.heads(), [["New", release]])
        self.assertEqual(self.kept.task("acme", release)["state"], "new")

    def test_the_list_has_headings_and_a_column_for_each_thing(self):
        count = self.filed(5, "Does the count include the returns?", author="Ada Example")
        self.kept.draft("acme", count, "No, they are counted apart.")
        self.put(count, "ready", what="whether the count includes the returns")
        release = self.filed(6, "Which release is it?", "19:ben@thread.v2", "Ben Sample")
        self.put(release, "yours", what="which release is on the test server", missing="Which one?")
        report = self.filed(7, "Please send the report.", OTHER_CHAT, "Budget round")
        self.put(report, "yours", what="the report on the returns", to_do="Send it.", deadline=FAR)
        second = self.filed(8, "and the second one?", author="Ada Example")
        self.assertEqual(self.printed("tasks", "acme"), (
            "Yours\n"
            f"   {count}  ready  Ada Example  Ada Example   whether the count includes the returns"
            "  a reply is ready\n"
            f"   {release}  yours  Ben Sample   Ben Sample    which release is on the test server  "
            "   something is missing\n"
            f"   {report}  yours  Ben Sample   Budget round  the report on the returns            "
            f"   to do by {FAR}\n"
            "New\n"
            f"   {second}  new    Ada Example  Ada Example   and the second one?\n{SHOWS}"))

    def test_each_heading_has_its_tasks_in_their_order(self):
        """What is the person's stands first: what is overdue, then what waits for an answer and
        what is due today, the one that has waited longest before the others, and last what is due
        later. Under the other headings the newest stands first."""
        self.clock.step = 1
        waits, later, today, overdue, ready, working, access, first, second = (
            self.filed(5 + number, chat=f"19:{number}@thread.v2") for number in range(9))
        self.put(waits, "yours")
        for task, day in ((later, FAR), (today, when(self.clock.now)[:10]), (overdue, LONG_AGO)):
            self.put(task, "yours", to_do="Send it.", deadline=day)
        self.kept.draft("acme", ready, "It is attached.")
        self.kept.card("acme", working, "card-1", "working")
        self.put(access, "waiting", whom="Dee Sample")
        expected = [["Yours", overdue, waits, today, ready, later], ["With your agent", working],
                    ["You wait for", access], ["New", second, first]]
        self.assertEqual(self.heads(), expected)
        listed = json.loads(self.printed("tasks", "acme", "--json"))
        self.assertEqual([task["id"] for task in listed],
                         [task for _, *under in expected for task in under], "in the same order")
        self.assertIn(f"   {access}  waiting  Dee Sample  Ada Example  {MOVES}\n",
                      self.printed("tasks", "acme"), "with the name of whom the person waits for")

    def test_without_an_agent_the_new_ones_stand_first(self):
        """No task is with an agent and none has a reply, so the new ones are the person's too."""
        taken, new = self.filed(5), self.filed(6)
        self.put(taken, "yours", to_do="Send it.")
        self.assertEqual(self.heads(), [["New", new], ["Yours", taken]])
        self.assertIn(f"  {MOVES}  to do\n", self.printed("tasks", "acme"))
        self.assertEqual(self.heads("--state", "yours"), [["Yours", taken]])
        self.kept.card("acme", new, "card-1", "working")
        newer = self.filed(7)
        self.assertEqual(self.heads(), [["Yours", taken], ["With your agent", new], ["New", newer]],
                         "an agent is at work, also while it has no reply yet")
        self.kept.close("acme", taken, "done")
        self.assertEqual(self.printed("tasks", "acme", "--state", "closed"), (
            f"Closed\n   {taken}  closed  Ben Sample  Ada Example  {MOVES}  it is done\n"))

    def test_where_an_agent_looks_by_itself_the_new_ones_stand_first_once_it_asks_no_more(self):
        """A reply that is ready says nothing of it: the person can have asked for it in a chat."""
        taken, new = self.filed(5), self.filed(6)
        self.put(taken, "yours", to_do="Send it.")
        yours, news = ["Yours", taken], ["New", new]
        self.store.looks.next("acme", False, self.clock.now)
        for seconds, expected in ((120, [yours, news]), (1, [news, yours])):
            self.clock.now += seconds
            with self.subTest(seconds=seconds):
                self.assertEqual(self.heads(), expected)
        self.kept.draft("acme", taken, "It is attached.")
        self.assertEqual(self.heads(), [news, yours])

    def test_what_is_long_moves_the_rest_of_its_line_alone(self):
        long = self.filed(5, chat=OTHER_CHAT, title="A" * 41)
        short = self.filed(6, "And the other one?")
        for task in (long, short):
            self.put(task, "yours", to_do="Send it.")
        _, first, second = self.printed("tasks", "acme").splitlines()
        self.assertEqual(first, f"   {long}  yours  Ben Sample  {'A' * 41}  {MOVES}  to do")
        self.assertEqual(second, f"   {short}  yours  Ben Sample  {'Ada Example':40}  "
                                 f"{'And the other one?':26}  to do")

    def test_what_an_agent_wrote_of_a_task_is_printed_as_text(self):
        task = self.filed()
        self.put(task, "yours", what="the\x1b[2J report\n   9  new  x", to_do="Send\x07 it.\nNow.")
        self.assertEqual(self.printed("tasks", "acme"),
                         f"Yours\n   {task}  yours  Ben Sample  Ada Example  "
                         "the\\x1b[2J report 9 new x  to do\n")
        self.assertIn("\nTo do: Send\\x07 it. Now.\n", self.printed("task", "acme", str(task)))


class ADay(Shown):
    """The prints of one day whole, as a person sees them."""

    ASIDE = [("own_words", 3), ("no_reply", 4), ("short", 5), ("not_named", 64)]

    def lay(self):
        """Eighty messages, of which the 12th, 14th, 16th and 18th are for the person."""
        whys = [why for why, many in self.ASIDE for _ in range(many)]
        for number in range(1, 81):
            if number == 16:
                self.filed(number, "Please send the report.", "19:ben@thread.v2", "Budget round")
            elif number == 14:
                self.filed(number, "Which release is it?", OTHER_CHAT, "Ben Sample")
            else:
                self.filed(number, "and the second one?", author="Ada Example")
            if number not in (12, 14, 16, 18):
                self.put(number, "aside", why=whys.pop())
        self.kept.draft("acme", 12, "No, the returns are counted apart since Monday.")
        self.put(12, "ready", what="whether the count includes the returns")
        self.put(14, "yours", what="which release is on the test server", missing="Which one?")
        self.put(16, "yours", what="the report on the returns", to_do="Send it.",
                 deadline="2026-03-13")
        self.clock.now = datetime(2026, 3, 10, 12, tzinfo=timezone.utc).timestamp()

    def test_each_print_is_that_of_the_design(self):
        self.lay()
        self.assertEqual(self.printed("tasks", "acme"), """\
Yours
  12  ready  Ada Example  Ada Example   whether the count includes the returns  a reply is ready
  14  yours  Ben Sample   Ben Sample    which release is on the test server     something is missing
  16  yours  Ben Sample   Budget round  the report on the returns               to do by 2026-03-13
New
  18  new    Ada Example  Ada Example   and the second one?

`jobos server task acme ID` shows a reply with what it rests on.

Set aside in the last two days: 3 you answered in your own words, 4 need no reply, 5 are only a \
word or two, 64 do not name you. `jobos server tasks acme --state aside` lists them.
""")
        for words, says in (
                (("--mine",), "Task 12 is yours."),
                (("--chat", "named"),
                 "In the chat Ada Example only messages that name you are yours.")):
            self.assertEqual(self.printed("task", "acme", "12", *words), f"{says}\n")
        self.assertEqual(self.printed("task", "acme", "16").splitlines()[-1],
                         "To do by 2026-03-13: Send it.")


class SetAside(Shown):
    LISTS = "`jobos server tasks acme --state aside` lists them."

    def lay(self):
        """One task that waits, and what is set aside for each reason that there is."""
        self.deliver(read(said(5, MOVES), own(6, "sure,\n   9  new\x07  later"), chat=ADA,
                          title="Ada Example"))
        self.own = self.kept.tasks("acme")[0]["id"]
        self.settled = self.filed(7, "That works for me.")
        self.put(self.settled, "aside", why="no_reply")
        self.thanks = self.filed(8, "Thanks!")
        self.group9, self.group10 = (self.group(number, f"Shelf {number} is counted.")
                                     for number in (9, 10))

    def test_the_list_counts_what_was_set_aside_for_each_reason_and_names_the_command(self):
        self.assertEqual(addressing.ASIDE_DAYS, 2, "the sentence says two days")
        self.lay()
        says = ("\nSet aside in the last two days: 1 you answered in your own words, 1 needs no "
                f"reply, 1 is only a word or two, 2 do not name you. {self.LISTS}\n")
        self.assertEqual(self.printed("tasks", "acme"), f"No task of acme is open.\n{says}")
        waits = self.filed(11)
        self.assertEqual(self.printed("tasks", "acme"),
                         f"New\n   {waits}  new  Ben Sample  Ada Example  {MOVES}\n{says}")
        self.assertNotIn("Set aside", self.printed("tasks", "acme", "--state", "new"))
        self.put(self.group10, "closed")
        self.assertIn(", 1 does not name you. ", self.printed("tasks", "acme"))

    def test_they_are_listed_under_their_reasons_with_what_the_person_wrote(self):
        self.lay()
        out = self.printed("tasks", "acme", "--state", "aside")
        self.assertEqual(out, (
            "You answered in your own words\n"
            f"   {self.own}  aside  Ben Sample  Ada Example   {MOVES}\n"
            f"    You wrote here on {sent(6)}, after the question:\n"
            f"{QUOTED}sure,\n"
            f"{QUOTED}   9  new\\x07  later\n"
            "No reply needed\n"
            f"   {self.settled}  aside  Ben Sample  Ada Example   That works for me.\n"
            "Only a word or two\n"
            f"   {self.thanks}  aside  Ben Sample  Ada Example   Thanks!\n"
            "You are not named\n"
            f"   {self.group10}  aside  Ben Sample  Budget round  Shelf 10 is counted.\n"
            f"   {self.group9}  aside  Ben Sample  Budget round  Shelf 9 is counted.\n"
            "\n"
            "`jobos server task acme ID --mine` opens one of them again.\n"))
        listed = json.loads(self.printed("tasks", "acme", "--state", "aside", "--json"))
        self.assertEqual([task["id"] for task in listed], [
            self.own, self.settled, self.thanks, self.group10, self.group9])

    def test_where_none_is_one_sentence_says_so(self):
        self.assertEqual(self.printed("tasks", "acme", "--state", "aside"),
                         "No task of acme is set aside.\n")

    def test_a_reason_that_this_command_does_not_know_goes_by_its_word(self):
        self.put(self.filed(), "aside", why="muted")
        self.assertIn("two days: 1 muted. ", self.printed("tasks", "acme"))
        self.assertEqual(self.heads("--state", "aside")[0][0], "muted")

    def test_of_a_job_with_a_time_zone_the_last_line_says_whose_clock_it_is(self):
        self.lay()
        with self.store.transaction() as db:
            db.execute("INSERT INTO job_settings VALUES ('acme', 'zone', ?, 5.0, 1)",
                       ("Pacific/Auckland",))
        says = clock.of(self.store, "acme").said()
        self.assertTrue(says)
        self.assertEqual(self.printed("tasks", "acme", "--state", "aside").splitlines()[-1], says)
        self.put(self.own, "closed")
        self.assertNotIn(says, self.printed("tasks", "acme", "--state", "aside"),
                         "no time is printed any more")

    def test_a_task_that_is_off_the_list_says_why_and_how_it_comes_back(self):
        self.lay()
        self.kept.close("acme", self.thanks, "done")
        for task, says in ((self.own, "It is set aside: you answered in your own words."),
                           (self.group9, "It is set aside: it does not name you."),
                           (self.thanks, "It is closed: it is done.")):
            with self.subTest(task=task):
                self.assertEqual(self.printed("task", "acme", str(task)).splitlines()[1:4], [
                    f"{says} `jobos server task acme {task} --mine` opens it again.", "",
                    "The message:"])
        self.assertNotIn("--mine", self.printed("task", "acme", str(self.filed(11))))


class Settled(Shown):
    def test_mine_makes_a_task_the_persons_from_wherever_it_is(self):
        new, ready, aside, closed = (self.filed(5 + number) for number in range(4))
        self.kept.draft("acme", ready, "It is attached.")
        self.put(aside, "aside", why="own_words")
        self.kept.close("acme", closed, "dismissed")
        for task in (new, ready, aside, closed):
            self.assertEqual(self.printed("task", "acme", str(task), "--mine"),
                             f"Task {task} is yours.\n")
            self.assertEqual(self.state(task), ("yours", None, ""))
        self.assertEqual(self.printed("task", "acme", str(new), "--mine"),
                         f"Task {new} is yours.\n")
        self.assertEqual(self.changed(), [
            *(f"command  took the task {task}" for task in (closed, aside, ready, new)),
            f"program  closed the task {closed}"], "one line for each change, the last was none")

    def test_chat_keeps_the_persons_word_on_the_chat_of_a_task(self):
        titled = self.group(5, "Shelf 9 is counted.")
        bare = self.filed(6, chat="19:bare@thread.v2", title="")
        for task, how, says in (
                (titled, "all", "In the chat Budget round every message is yours."),
                (titled, "named",
                 "In the chat Budget round only messages that name you are yours."),
                (titled, "none", "In the chat Budget round no message becomes a task."),
                (bare, "none", f"In the chat of task {bare} no message becomes a task.")):
            with self.subTest(how=how, says=says):
                self.assertEqual(self.printed("task", "acme", str(task), "--chat", how),
                                 f"{says}\n")
                self.assertEqual(self.kept.task("acme", task)["follow"], how)
        self.assertEqual(self.changed()[-1],
                         f"command  set what counts in the chat of the task {titled}")
        self.assertEqual(self.state(titled)[0], "aside", "what is there stays as it is")

    def test_with_json_each_prints_the_task_as_it_is_then(self):
        task = self.filed()
        for words in (("task", "acme", str(task), "--mine"),
                      ("task", "acme", str(task), "--chat", "all"), ("dismiss", "acme", str(task)),
                      ("dismiss", "acme", str(task))):
            with self.subTest(words=words):
                printed = json.loads(self.printed(*words, "--json"))
                [listed] = self.kept.tasks("acme")
                self.assertEqual(printed, listed)
        self.assertEqual((listed["state"], listed["why"], listed["follow"]),
                         ("closed", "dismissed", "all"))

    def test_what_cannot_be_done_is_said_and_changes_nothing(self):
        task = self.filed()
        for words in (("--mine",), ("--chat", "none")):
            self.assertEqual(self.refused("task", "acme", "999", *words),
                             "jobos: this job has no task of that number")
        for words in (("--chat",), ("--chat", "some"), ("--mine", "--chat", "all")):
            self.assertEqual(self.run_command("task", "acme", str(task), *words)[:2], (2, ""))
        self.assertEqual((self.state(task)[0], self.kept.task("acme", task)["follow"]),
                         ("new", None))

    def test_a_task_says_what_is_missing_or_to_do_where_it_said_that_it_has_no_draft(self):
        task = self.filed()
        for columns, says in (
                ({"missing": "Which of the two servers he means."},
                 "Something is missing: Which of the two servers he means."),
                ({"missing": "", "to_do": "Send the report."}, "To do: Send the report."),
                ({"deadline": FAR}, f"To do by {FAR}: Send the report.")):
            with self.subTest(says=says):
                self.put(task, "yours", **columns)
                self.assertEqual(self.printed("task", "acme", str(task)).splitlines()[-2:],
                                 ["", says])
        self.put(task, "new")
        self.kept.draft("acme", task, "It is attached.")
        self.assertEqual(self.printed("task", "acme", str(task)).splitlines()[-6:-2], [
            "", f"To do by {FAR}: Send the report.", "",
            f"Your reply, written {when(self.clock.now)} by your agent, is yours to send:"])
        self.put(task, "closed", why="done", missing="Which one he means.")
        closed = self.printed("task", "acme", str(task))
        self.assertNotIn("To do", closed, "nothing is to do any more")
        self.assertNotIn("Something is missing", closed)


class ReadInADay(Shown):
    def setUp(self):
        super().setUp()
        self.clock.now = SINCE / 1000 + 1

    def numbers(self):
        """The part of `jobos server reader` that says in numbers how the chats were read."""
        return self.printed("reader", "acme").split("\n\n")[1].splitlines()

    def test_three_lines_say_how_the_chats_were_read_without_a_word_of_anybody(self):
        self.clock.now += 47
        self.deliver(read(said(5, "User, is it you?", mentions=["User Name"]),
                          said(6, "Shelf 9 is counted.", mentions=["Ada Example"]),
                          said(7, "Shelf 10 is counted."), own(8, "Yes, it is me."),
                          kind="group", title="Budget round"),
                     read(said(5, "Do you read this?"), chat=ADA, kind="meeting"),
                     read(said(5, "Do you read that?"), chat="19:bare@thread.v2", kind=""))
        self.clock.now += 82
        self.deliver(read(said(9, "And do you read this?"), chat=OTHER_CHAT))
        self.deliver(read({**said(7, "", author=""), "gone": True}, kind="group"))
        self.assertEqual(self.numbers(), [
            "Read in 24 hours: 7 messages, 1 of them yours. 2 mention somebody, 1 of them you. "
            "1 deleted.",
            "Chats: 1 of two people, 1 group, 1 of meetings, 1 not known.",
            "From the sending to the reading: half within 48 seconds, nine of ten within 130."])
        answer = json.loads(self.printed("reader", "acme", "--json"))
        self.assertEqual(answer["counted"], self.kept.counted("acme", self.clock.now - 24 * 3600))

    def test_one_of_a_thing_is_said_as_one(self):
        self.deliver(read(said(5, "User, is it you?", mentions=["User Name"])))
        self.assertEqual(self.numbers(), [
            "Read in 24 hours: 1 message, 0 of them yours. 1 mentions somebody, 1 of them you. "
            "0 deleted.",
            "Chats: 1 of two people, 0 groups, 0 of meetings, 0 not known.",
            "From the sending to the reading: half within 1 second, nine of ten within 1."])

    def test_messages_that_show_no_words_are_said_where_there_are_some(self):
        """The page may not have drawn one that has just come."""
        self.deliver(read(said(5, ""), said(6, MOVES), said(7, "")))
        self.assertNotIn("no words", self.numbers()[0])
        self.clock.now += DRAWN
        read_, *_ = self.numbers()
        self.assertEqual(
            read_, "Read in 24 hours: 1 message, 0 of them yours. 0 mention somebody, 0 of them "
                   "you. 0 deleted. 2 showed no words, such as a GIF or the card of an app: look "
                   "into the chat.")

    def test_what_was_read_longer_ago_is_not_counted(self):
        self.deliver(read(said(5)))
        self.clock.now += 24 * 3600
        self.assertEqual(self.numbers(), [
            "Read in 24 hours: 0 messages, 0 of them yours. 0 mention somebody, 0 of them you. "
            "0 deleted.",
            "Chats: 0 of two people, 0 groups, 0 of meetings, 0 not known."])


if __name__ == "__main__":
    unittest.main()
