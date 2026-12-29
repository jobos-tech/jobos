"""What the agent's tools know of a call beside its arguments: who writes with them and in which
chat, and what of a meeting or a document that chat was given to read."""

import json
import unittest
from unittest import mock

from jobos import hermes_plugin
from jobos.hermes_plugin import memory, schemas, tools
from jobos.server import statements as kept
from tests.statements_case import P
from tests.statements_plugin_case import UTC, Case
from tests.test_hermes_plugin_evening import Context, load
from tests.test_hermes_plugin_evening_screens import Execution
from tests.test_hermes_plugin_memory import Memory, Read, Telling


class WhoWrites(unittest.TestCase):
    def told(self, context, run=None, **known):
        """What a tool is given beside its arguments for a call of which Hermes says `known`,
        while this `run` of a cron job is executing."""
        handler = mock.Mock(return_value="{}")
        with mock.patch.object(hermes_plugin, "TOOLS", ((schemas.MEETINGS, handler),)):
            load(context)
        context.run = run
        context.tools["jobos_meetings"][2]({}, **known)
        return handler.call_args.args[0]

    def test_a_chat_and_the_daily_pass_are_told_from_what_nobody_watches(self):
        for run, writer, scheduled in (
                (None, "chat", False),
                (Execution("jobos-evening"), "pass", True),
                (Execution("another job"), "unattended", True),
                (Execution("jobos-evening-2"), "unattended", True),
                (Execution(None), "unattended", True),
                ({"job_id": "0123456789ab"}, "unattended", True),       # which says no name
                (RuntimeError("a fault"), "unattended", False)):
            with self.subTest(run=run):
                told = self.told(Telling({"job": "acme"}), run)
                self.assertEqual((told["writer"], told["scheduled"]), (writer, scheduled))
        # And a Hermes that has no way to say it.
        told = self.told(Context({"job": "acme"}))
        self.assertEqual((told["writer"], told["scheduled"]), ("unattended", False))

    def test_the_chat_is_the_session_that_hermes_names(self):
        for known, chat in (({"session_id": "s1", "task_id": "t1"}, "s1"), ({"task_id": "t1"}, ""),
                            ({"session_id": None}, "")):
            with self.subTest(known=known):
                self.assertEqual(self.told(Telling({"job": "acme"}), **known)["chat"], chat)


class Given(Case):
    """What was given out is kept for the chat that has it, beside the server itself."""

    TEXT = "No delivery is taken after four on Fridays."

    def test_a_transcript_and_a_document_are_kept_with_the_wording_that_the_server_says(self):
        meeting, document = self.met(), self.document(self.TEXT)
        fact = self.written("fact", "Who signs")
        self.call("jobos_transcript", meeting=meeting["id"])
        self.call("jobos_recall", chat="s2", id=document)
        self.call("jobos_recall", chat="s3", id=fact["id"])
        self.assertEqual(list(tools.READ), [("s1", "acme", "meeting", meeting["id"]),
                                            ("s2", "acme", "document", document)])
        read, written = tools.READ.values()
        self.assertEqual((read.wording, read.first, read.last, read.clock.said),
                         (self.its_wording(meeting), meeting["start"], meeting["end"], UTC))
        self.assertEqual(written.wording, kept.wording_of(self.TEXT))

    def test_a_line_that_was_said_behind_the_end_of_the_meeting_was_read_as_well(self):
        """The last recording can have some seconds more of sound than its period."""
        meeting = self.met()
        self.hear(self.recordings(meeting)[-1], [(P + 1, 1, "me", "And one more thing.")], P + 3)
        self.assertIn(" me: And one more thing.",
                      self.call("jobos_transcript", meeting=meeting["id"])["text"])
        [read] = tools.READ.values()
        self.assertEqual(read.last, meeting["end"] + 1)

    def test_a_document_in_the_list_was_read_where_it_stands_there_whole(self):
        self.document("word " * 2600, "A long one")
        self.now += 1
        short = self.document(self.TEXT)
        self.assertEqual(["text" in note for note in self.call("jobos_recall")["notes"]],
                         [True, False])
        self.assertEqual([key[-1] for key in tools.READ], [short])

    def test_the_newest_are_kept(self):
        self.assertEqual(tools.MOST_READ, 500)
        one, two, three = (self.document(f"The text of {number}.", number) for number in
                           ("one", "two", "three"))
        with mock.patch.object(tools, "MOST_READ", 2), \
                mock.patch.object(tools, "READING", mock.MagicMock()) as lock:
            for identifier in (one, two, one, three):
                self.call("jobos_recall", id=identifier)
        # The first one was read again behind the second.
        self.assertEqual([key[-1] for key in tools.READ], [one, three])
        # Calls can run beside each other, and one waits for the other here.
        self.assertEqual(lock.__enter__.call_count, 4)


class Words(Memory):
    """The parts of a transcript are held to its words, where the server says which these are, and
    the record of a meeting to what its own chat was given."""

    def setUp(self):
        super().setUp()
        self.identifier = self.kept.meeting(input="5" * 64, turns=Read.turns(600))
        self.meeting = self.kept.meetings["acme"][self.identifier]
        self.meeting["wording"] = "a" * 64

    def part(self, number, chat="s1"):
        return self.inside(chat, "jobos_transcript", part=number)

    def record(self, chat="s1"):
        """The sound that the record of the meeting names which a chat writes now."""
        self.assertNotIn("error", self.inside(chat, "jobos_remember", kind="meeting", **Read.SAID))
        return self.kept.notes["acme"][-1]["input"][0]

    def inside(self, chat, name, **args):
        context = Context(self.settings)
        load(context)
        return json.loads(context.tools[name][2]({"meeting": self.identifier} | args,
                                                 session_id=chat))

    def test_other_sound_with_the_same_words_is_the_same_reading(self):
        """Each recording that arrives makes the sound of a meeting another, also a silent one."""
        self.assertEqual(self.part(1)["parts"], 3)
        self.meeting["input"] = "6" * 64
        self.assertEqual(self.part(2).get("part"), 2)
        self.assertEqual(self.record(), "6")

    def test_other_words_are_another_reading(self):
        self.part(1)
        self.meeting["wording"] = "b" * 64
        self.assertEqual(self.part(2), Read.AGAIN)
        self.assertEqual(self.part(2), Read.AGAIN)
        # Another chat began with this part, and the first one begins again.
        self.assertEqual(self.part(2, "s2").get("part"), 2)
        self.assertEqual((self.part(1).get("part"), self.part(2).get("part")), (1, 2))

    def test_a_server_that_does_not_say_the_words_is_held_to_the_sound(self):
        for before, now in ((None, None), ("a" * 64, None), (None, "a" * 64)):
            for sound, part in (("5", 2), ("6", None)):
                with self.subTest(before=before, now=now, sound=sound):
                    self.meeting |= {"input": "5" * 64, "wording": before}
                    self.part(1)
                    self.meeting |= {"input": sound * 64, "wording": now}
                    self.assertEqual(self.part(2).get("part"), part)

    def test_a_record_names_the_sound_that_its_own_chat_was_given(self):
        self.part(1)
        self.meeting |= {"input": "6" * 64, "wording": "b" * 64}
        self.part(1, "s2")
        self.assertEqual((self.record("s2"), self.record("s1")), ("6", "5"))
        # A chat that has read nothing writes none.
        self.assertEqual(self.inside("s3", "jobos_remember", kind="meeting", **Read.SAID),
                         {"error": memory.UNREAD})


if __name__ == "__main__":
    unittest.main()
