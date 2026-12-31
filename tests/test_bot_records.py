"""Memory in the bot: the record of the last day, and questions to the agent of the job.

The agent is a stand-in here, with the form of `asking.Asking`. What becomes of a question that is
given to Hermes is in `tests/test_asking_chats.py`."""

import unittest
from types import SimpleNamespace
from unittest import mock

from jobos.server import asking
from jobos.server.bot import bots, desk, records
from jobos.server.bot.feature import Bold, Feature, Screen
from tests import test_bot_computers
from tests.bot_case import ADMIN, KEEPER, NOW, OWNER, READER, BotCase

JPEG = b"\xff\xd8\xff\xe0 a picture"


class Agent:
    """The questions to the agent of a job, each answered by what the test wrote down for it."""

    def __init__(self):
        self.asked = []         # (chat, text, picture, reads) of each question
        self.seconds = []       # how long each may take
        self.left = []          # the chats that were over
        self.ended = []         # the chats in which a question was stopped
        self.answers = []       # an answer, or a function that gives one, for each of the next
        self.nobody = None
        self.no_gateway = None  # why one is refused of somebody who may not see the tasks
        self.at = None

    def ask(self, job, chat, text, picture=None, seconds=asking.SECONDS, reads=False, first=False):
        self.asked.append((chat, text, picture, reads))
        self.seconds.append(seconds)
        self.at = chat
        answer = self.answers.pop(0) if self.answers else "An answer."
        answer = answer() if callable(answer) else answer
        self.at = None
        return asking.Answer("answered", answer, "") if isinstance(answer, str) else answer

    def interrupt(self, job, chat):
        self.ended.append(chat)
        return chat == self.at

    def leave(self, job, chat):
        self.left.append(chat)

    def hindered(self, job, reads=False):
        return self.nobody or (self.no_gateway if reads else None)

    def install(self, job):
        return f"jobos hermes install {job}"


class Case(BotCase):
    def features(self):
        self.agent, self.sent = Agent(), []
        return (records.Memory(self.agent, SimpleNamespace(ask=self.sent.append)),)

    def setUp(self):
        super().setUp()
        self.store.job_settings.change("acme", {"zone": "UTC"}, "command")

    def opens(self, who, *buttons):
        """Go from the menu to a button. Returns the message that is there then."""
        self.write(who, "/menu")
        for words in ("Memory", *buttons):
            self.press(who, words)
        return self.last(who)

    def note(self, day, title="A day", text="What was done.", at=NOW):
        self.now, now = at, self.now
        self.store.notes.write("acme", {"kind": "day", "day": day, "title": title, "text": text})
        self.now = now


class Buttons(Case):
    def test_whoever_reads_along_has_them(self):
        for who in (OWNER, ADMIN, READER):
            shown = self.opens(who)
            self.assertEqual(shown.rows,
                             [["Past 24h", "Next 24h"], ["Digest", "Ask"], ["Menu"]])
            self.assertEqual(shown.marks, [("bold", "Memory")])
        self.write(KEEPER, "/menu")
        self.assertNotIn("Memory", self.last(KEEPER).buttons)
        for data in ("mem:", "mem:past", "mem:next", "mem:digest", "mem:ask", "mem:stop:1"):
            self.assertEqual(self.press_data(KEEPER, data), bots.NOT_YOURS)


class Digest(Case):
    def test_the_record_of_the_last_day(self):
        """Another record can have been changed since."""
        self.note("2026-03-12", "Thursday", at=NOW - 60)
        self.note("2026-03-13", "Friday: the pilot", "Ben approved it.\n\nOpen: the date.",
                  at=NOW - 20 * 3600)
        shown = self.opens(READER, "Digest")
        self.assertEqual(shown.text, (
            "Friday: the pilot\nThe record of 13 March, written at 18:53 yesterday. Today's is not "
            "written yet. No agent has this job.\n\nBen approved it.\n\nOpen: the date."))
        self.assertEqual(shown.marks, [("bold", "Friday: the pilot")])
        self.assertEqual(shown.rows, [["Memory", "Menu"]])
        self.assertEqual(self.agent.asked, [])

    def setUp(self):
        super().setUp()
        self.agent.nobody = {"says": "No agent has this job.", "does": ""}

    def test_that_of_today_is_the_last(self):
        self.note("2026-03-13")
        self.note("2026-03-14", "Saturday")
        self.assertEqual(self.opens(READER, "Digest").text,
                         "Saturday\nThe record of 14 March, written at 14:53.\n\nWhat was done.")

    def test_the_day_is_that_of_the_job(self):
        """An evening in the west, and the next morning by UTC."""
        self.store.job_settings.change("acme", {"zone": "Etc/GMT+8"}, "command")
        self.note("2026-03-14")
        self.now = NOW + 12 * 3600
        self.assertNotIn("Today's", self.opens(READER, "Digest").text)
        self.now = NOW + 18 * 3600
        self.assertIn("Today's is not written yet.", self.opens(READER, "Digest").text)

    def test_a_job_without_any(self):
        self.agent.nobody = {"says": "No agent has this job. This gives it:", "does": "jobos x"}
        shown = self.opens(READER, "Digest")
        self.assertEqual(shown.text, ("No day has a record yet. No agent has this job. This gives "
                                      "it: jobos x"))
        self.assertEqual(shown.marks, [])

    def test_a_long_one_comes_whole(self):
        lines = [f"- line {number} of what was done" for number in range(400)]
        self.note("2026-03-14", "Much", "\n".join(lines))
        self.opens(READER, "Digest")
        *others, last = self.chat(READER)
        self.assertEqual([shown.rows for shown in others], [[], []])
        self.assertEqual(last.rows, [["Memory", "Menu"]])
        said = "\n".join(self.texts(READER)).split("\n")
        self.assertEqual([line for line in said if line.startswith("- line")], lines)


class DailyPass(test_bot_computers.DailyPass):
    """The same sentences as under Status, on an agent of the test."""

    def features(self):
        self.agent_ = Agent()
        return (*super().features(), records.Memory(self.agent_, None))

    def says(self, *_):
        return self.write(READER, "/menu") or self.press(READER, "Memory") \
            or self.press(READER, "Digest") or self.last(READER).text

    def test_when_it_comes(self):
        one = {"name": test_bot_computers.evening.NAME, "enabled": True,
               "next_run_at": "2026-03-14T18:30:00+00:00"}
        self.assertEqual(self.agent(one),
                         "No day has a record yet. The agent's daily pass comes at 18:30.")
        self.assertEqual(self.agent(), (
            "No day has a record yet. The agent has no daily pass. On the computer with the "
            "server, jobos hermes install acme --evening 18:30 has it write one each day."))


class Marks(unittest.TestCase):
    def marks(self, text):
        parts = records.marked(text)
        return ("".join(parts), [str(part) for part in parts if isinstance(part, Bold)])

    def test_headings_and_bold_words(self):
        self.assertEqual(
            self.marks("# The day\n\n## Meetings ##\n- **10:00**: the **pilot**, twice"),
            ("The day\n\nMeetings\n- 10:00: the pilot, twice",
             ["The day", "Meetings", "10:00", "pilot"]))
        self.assertEqual(self.marks("### **All** of it"), ("All of it", ["All of it"]))

    def test_every_other_sign_stays(self):
        for text in ("2**3 and 4**5", "2**8 bits** of it", "all of **the 2**8 bits",
                     "* one\n* two", "#pilot", "a ** b ** c", "****", "**",
                     "[x](y)", "5 * 3 * 2", "_so_ `it` <b>is</b>", "f(**all, **more)", "C#",
                     "\n\nend\n", "```\n# not a heading\n**nor bold**\n```", "**two\nlines**"):
            with self.subTest(text=text):
                self.assertEqual(self.marks(text), (text, []))
        self.assertEqual(self.marks("# C#"), ("C#", ["C#"]))
        self.assertEqual(self.marks("```\n# a\n```\n# b"), ("```\n# a\n```\nb", ["b"]))
        self.assertEqual(records.marked(""), ())


class Ask(Case):
    def asks(self, who=READER, text="Who approved the pilot?", **more):
        self.opens(who, "Ask")
        self.write(who, text, **more)
        return self.last(who)

    def test_the_next_message_is_the_question(self):
        shown = self.opens(READER, "Ask")
        self.assertEqual((shown.text, shown.rows), (records.ASK, [["Cancel"]]))
        self.agent.answers = [lambda: seen.append(self.last(READER)) or "**Ben**, at 10:42."]
        seen = []
        self.write(READER, "Who approved the pilot?")
        self.assertEqual((seen[0].text, seen[0].rows), (records.AT_WORK, [["Stop"]]))
        shown = self.last(READER)
        self.assertEqual((shown.text, shown.marks, shown.rows),
                         ("Ben, at 10:42.", [("bold", "Ben")], [["Menu"]]))
        self.assertEqual(shown.number, seen[0].number, "it takes the place of that message")
        self.assertEqual(self.agent.asked, [("bot:13", "Who approved the pilot?", None, True)])
        self.assertEqual(self.sent, ["acme"], "the last minutes are sent for")

    def test_an_answer_that_no_network_took_is_asked_for_again(self):
        """Which question it was is said, for a day. The answer itself is kept by nobody."""
        self.agent.answers = [lambda: self.there.stop() or "Ben did."]
        with mock.patch.object(desk, "PATIENCE", 0.05):
            shown = self.asks()
        self.assertEqual(shown.text, records.AT_WORK)
        self.there.start()
        self.deliver()
        shown = self.last(READER)
        self.assertEqual((shown.text, shown.rows), (
            "Telegram could not be reached for a quarter of an hour, so you did not get the answer "
            "to \"Who approved the pilot?\". Ask it again.", [["Memory", "Menu"]]))
        self.assertEqual(self.texts(OWNER), [])

    def test_what_follows_goes_on_until_the_menu_is_opened(self):
        self.asks()
        self.write(READER, "And when?")
        self.write(READER, "Where?")
        self.assertEqual([one[:2] for one in self.agent.asked], [
            ("bot:13", "Who approved the pilot?"), ("bot:13", "And when?"), ("bot:13", "Where?")])
        self.assertEqual(self.agent.left, ["bot:13"], "one chat for all of them")
        self.write(READER, "/menu")
        self.write(READER, "And now?")
        self.assertIn("JobOS, Acme Ltd", self.last(READER).text)
        self.assertEqual(len(self.agent.asked), 3)
        self.opens(READER, "Ask")
        self.assertEqual(self.agent.left, ["bot:13"] * 2, "the next one begins anew")

    def test_everybody_has_a_chat_of_their_own_and_whoever_reads_along_a_shorter_one(self):
        """The guard of this part: nobody but the owner and the admins may see a task."""
        for who in (OWNER, ADMIN, READER):
            self.asks(who)
        self.assertEqual([(chat, reads) for chat, _, _, reads in self.agent.asked],
                         [("bot:11", False), ("bot:12", False), ("bot:13", True)])

    def test_a_picture_goes_with_it(self):
        self.asks(text="What is this?", picture=JPEG)
        self.assertEqual(self.agent.asked, [("bot:13", "What is this?", JPEG, True)])

    def test_a_picture_without_words_is_asked_for_them(self):
        shown = self.asks(text=None, picture=JPEG)
        self.assertEqual((shown.text, shown.rows), (records.NO_WORDS, [["Cancel"]]))
        self.assertEqual(self.agent.asked, [])
        self.write(READER, "What is this?", picture=JPEG)
        self.assertEqual(len(self.agent.asked), 1)

    def test_nobody_can_be_asked(self):
        self.agent.nobody = {"says": "Nobody has it. This gives it:", "does": "jobos x"}
        shown = self.opens(READER, "Ask")
        self.assertEqual((shown.text, shown.rows),
                         ("Nobody has it. This gives it: jobos x", [["Memory", "Menu"]]))
        self.write(READER, "Who approved the pilot?")
        self.assertEqual(self.agent.asked, [])

    def test_whoever_may_not_see_the_tasks_is_told_at_once_that_a_gateway_has_to_run(self):
        """Their question would be refused for that once they had written it."""
        self.agent.no_gateway = {"says": "Hermes's gateway does not run:", "does": "hermes x"}
        for button in ("Ask", "Past 24h"):
            with self.subTest(button=button):
                self.assertEqual(self.opens(READER, button).text,
                                 "Hermes's gateway does not run: hermes x")
        self.assertEqual(self.agent.asked, [])
        self.assertIn(records.ASK, self.opens(ADMIN, "Ask").text)
        self.opens(ADMIN, "Past 24h")
        self.assertEqual(len(self.agent.asked), 1)

    def test_a_failure_says_why_and_the_next_message_is_a_question_again(self):
        self.agent.answers = [asking.Answer("failed", "", "Your agent was too slow.")]
        shown = self.asks()
        self.assertEqual((shown.text, shown.rows), ("Your agent was too slow.", [["Menu"]]))
        self.write(READER, "Once more")
        self.assertEqual(len(self.agent.asked), 2)

    def test_stop_ends_it(self):
        said = []
        self.agent.answers = [lambda: said.append(self.press(READER, "Stop")) or
                              asking.Answer("stopped", "", "You stopped this question.")]
        shown = self.asks()
        self.assertEqual(said, ["The agent is told to stop."])
        self.assertEqual(self.agent.ended, ["bot:13"])
        self.assertEqual(shown.text, "You stopped this question.")

    def test_the_button_of_an_older_question_ends_no_other(self):
        old = []
        self.agent.answers = [
            lambda: old.append(self.last(READER).buttons["Stop"]["callback_data"]) or "One.",
            lambda: old.append(self.press_data(READER, old[0])) or "Two."]
        self.asks()
        self.assertEqual(self.press_data(READER, old[0]), "That is over.")
        self.write(READER, "And then?")
        self.assertEqual((old[1], self.agent.ended), ("That is over.", []))
        self.assertEqual(self.last(READER).text, "Two.")

    def test_nobody_ends_that_of_another(self):
        said = []
        self.agent.answers = [lambda: said.append(self.press_data(
            OWNER, self.last(READER).buttons["Stop"]["callback_data"])) or "One."]
        self.asks()
        self.assertEqual((said, self.agent.ended), (["That is over."], []))

    def test_while_the_agent_is_at_one_no_other_is_asked(self):
        seen = []

        def meanwhile():
            for do in (lambda: self.write(READER, "Hello?"), lambda: self.opens(READER, "Ask"),
                       lambda: self.write(READER, None, picture=JPEG)):
                do()
                seen.append((self.last(READER).text, self.last(READER).rows))
            return "One."
        self.agent.answers = [meanwhile]
        self.asks()
        self.assertEqual(seen, [(records.STILL, [["Stop", "Menu"]])] * 3)
        self.assertEqual((len(self.agent.asked), len(self.agent.left)), (1, 1))
        self.write(READER, "And then?")
        self.assertEqual(len(self.agent.asked), 2)

    def test_an_answer_for_an_admin_goes_to_nobody_who_is_none_any_more(self):
        self.agent.answers = [lambda: self.store.people.give(
            "acme", "owner", ADMIN, "subscriber") and "Task 12 waits."]
        self.asks(ADMIN)
        self.assertNotIn("Task 12", "".join(self.texts(ADMIN)))

    def test_nothing_is_asked_for_somebody_who_was_taken_out(self):
        self.held = True
        self.asks()
        self.store.people.give("acme", "owner", READER, None)
        self.work()
        self.assertEqual(self.agent.asked, [])

    def test_a_question_waits_ten_minutes_and_a_chat_a_day(self):
        self.opens(READER, "Ask")
        self.now += 601
        self.write(READER, "Who?")
        self.assertIn("came too late", self.last(READER).text)
        self.asks()
        self.now += 86390
        self.write(READER, "Who?")
        self.assertEqual(len(self.agent.asked), 2)
        self.now += 86401
        self.write(READER, "Who?")
        self.assertEqual(len(self.agent.asked), 2)

    def test_the_records_have_no_word_of_it(self):
        self.agent.answers = ["Kohlrabi at 10:42"]
        with self.assertNoLogs("jobos.server"):
            self.asks(text="Who said Rutabaga?")
        for table, in self.store._all("SELECT name FROM sqlite_master WHERE type = 'table'"):
            kept = repr([tuple(row) for row in self.store._all(f"SELECT * FROM \"{table}\"")])
            self.assertNotRegex(kept, "Rutabaga|Kohlrabi")


class Beside(Case):
    """Another part of the bot asks something while the agent is at a question."""

    def features(self):
        self.other = Other()
        return (*super().features(), self.other)

    def test_what_somebody_writes_for_another_part_never_goes_to_the_agent(self):
        """Such as the new words of a reply. The answer comes while they type, or came before."""
        def asks():
            self.other.desk("acme").ask(READER, "1", "Which?")
            return "Ben."
        for before in (False, True):
            with self.subTest(before=before):
                self.agent.answers, self.agent.asked = ["Ben." if before else asks], []
                self.other.got.clear()
                self.opens(READER, "Ask")
                self.write(READER, "Who?")
                if before:
                    asks()
                self.write(READER, "This one")
                self.assertEqual((self.other.got, len(self.agent.asked)), (["This one"], 1))


class Other(Feature):
    name = "other"

    def __init__(self):
        self.got = []

    def said(self, press, text, picture):
        self.got.append(text)
        return Screen(("Thank you.",))


if __name__ == "__main__":
    unittest.main()
