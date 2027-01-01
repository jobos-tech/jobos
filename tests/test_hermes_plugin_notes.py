"""The Hermes plugin's memory against the JobOS server itself.

`tests/test_hermes_plugin_memory.py` holds the plugin to a stand-in for the server, and
`tests/test_server_notes_api.py` holds the server to requests that the tests write. Here the
plugin's tools, called the way Hermes calls them, ask a listener of the server on records of
its own: what the one side sends is what the other takes, and what the one answers is what
the other reads.
"""

import hashlib
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path

from jobos import files, ring
from jobos.hermes_plugin import memory, section, tools
from jobos.server import notes, transcribe
from jobos.server.app import Service, make_server
from jobos.server.archive import Archive
from jobos.server.store import Store
from tests.test_hermes_plugin import NO_ZONE
from tests.test_hermes_plugin_evening import load
from tests.test_hermes_plugin_memory import Context

P = ring.PERIOD
SOUND, LATER_SOUND = (hashlib.sha256(sound).hexdigest() for sound in (b"sound", b"more sound"))
"""Two digests as the server makes them of the sound that a meeting is made of."""

BEYOND = "\U00010000"
"""A character outside the basic plane. A client that escapes what is not ASCII, as Python's
`json.dumps` does unasked and as the plugin does, sends twelve bytes for it."""


def local(seconds):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(seconds))


class Memory(unittest.TestCase):
    """The plugin, set to the job `acme`, beside a listener of the server on its own records.
    The records' clock is the test's, so that a note can have been changed days ago."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.now = time.time()
        self.store = Store(self.tmp / "data" / "server.db", clock=lambda: self.now)
        self.addCleanup(self.store.close)
        self.service = Service(self.store, Archive(self.tmp / "data"), "the-owner-token-of-tests")
        # A recognizer is set, so that a waiting meeting reads the same wherever the tests
        # run. Nothing here starts it.
        self.service.settings = {"transcribe": {"engine": "command", "command": ["python3"]}}
        self.server = make_server(self.service)
        self.addCleanup(self.server.server_close)
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(self.server.shutdown)
        token = self.tmp / "owner-token"
        token.write_text("the-owner-token-of-tests\n", encoding="utf-8")
        self.settings = {"job": "acme", "token_file": str(token),
                         "server": "http://127.0.0.1:%d" % self.server.server_address[1]}
        self.store.add_job("acme", "Acme Ltd")
        self.store.add_job("globex", "Globex")
        self.laptop, _ = self.store.pair(self.store.invite("acme"), "laptop", "linux")
        # A recent moment on a period's boundary, and never one that is still to come.
        self.t0 = int(time.time()) // P * P - 12 * P
        # The plugin keeps what it read of a meeting for as long as its process lives, and
        # a test is a process of its own to the plugin.
        tools.READ.clear()
        self.addCleanup(tools.READ.clear)

    def call(self, name, settings=None, **args):
        context = Context(self.settings if settings is None else settings)
        load(context)
        # Hermes passes what it knows of the call as keywords.
        answer = context.tools[name][2](args, task_id="t1", session_id="s1")
        self.assertIsInstance(answer, str)
        return json.loads(answer)

    def kept(self, identifier, job="acme"):
        """A note as the server's records hold it."""
        return self.store.notes.note(job, identifier)

    def meeting(self, sound=SOUND, ready=True):
        """A meeting of three periods in the records, made of `sound`, and where it is
        `ready` the transcript that was made from that sound."""
        found = [{"start": self.t0, "end": self.t0 + 3 * P, "sound": sound}]
        self.store.set_meetings("acme", self.laptop.id, self.t0, found)
        [recorded] = self.store.meetings("acme")
        identifier = recorded["id"]
        if ready:
            files.write_json(transcribe.kept(self.tmp / "data", "acme", identifier)[0], {
                "meeting": {"id": identifier, "job": "acme", "client": self.laptop.id,
                            "start": self.t0, "end": self.t0 + 3 * P},
                "engine": "command", "model": None, "language": None, "made_at": self.t0,
                "input": sound, "turns": [{"start": self.t0 + 60, "end": self.t0 + 62,
                                           "side": "them", "text": "Good morning."}]})
            self.store.mark_meeting("acme", identifier, "ready")
        return identifier

    def listed(self):
        """The one meeting of the job as `jobos_meetings` tells of it."""
        [meeting] = self.call("jobos_meetings", days=2)["meetings"]
        return meeting


class Facts(Memory):
    def test_a_fact_that_the_agent_writes_is_kept_and_found_and_read_again(self):
        text = "The build runs every night.\nIts report is in the morning's mail."
        written = self.call("jobos_remember", kind="fact", title=" The build ", text=text)
        self.assertEqual(written, {"id": written["id"], "kind": "fact", "title": "The build",
                                   "changed": local(self.now), "clock": NO_ZONE,
                                   "characters": len(text), "replaced": False})
        kept = self.kept(written["id"])
        self.assertEqual((kept["kind"], kept["title"], kept["text"]), ("fact", "The build", text))

        found = self.call("jobos_recall", words="night BUILD")
        self.assertEqual(found["job"], "acme")
        self.assertEqual(found["notes"], [
            {"id": written["id"], "kind": "fact", "title": "The build", "text": text,
             "changed": local(self.now), "characters": len(text)}])
        self.assertEqual(self.call("jobos_recall", words="night lunch")["notes"], [])
        whole = self.call("jobos_recall", id=written["id"])
        self.assertEqual((whole["text"], whole["part"], whole["parts"]), (text, 1, 1))
        # An agent of another job finds nothing of it and cannot read it by its identifier.
        other = self.settings | {"job": "globex"}
        self.assertEqual(self.call("jobos_recall", settings=other)["notes"], [])
        self.assertIn("has no note", self.call("jobos_recall", settings=other,
                                               id=written["id"])["error"])

    def test_a_fact_is_replaced_by_its_id_and_an_unknown_id_is_said(self):
        first = self.call("jobos_remember", kind="fact", title="The build", text="At night.")
        self.now += 60
        again = self.call("jobos_remember", kind="fact", id=first["id"], title="The build",
                          text="At noon.")
        self.assertEqual((again["id"], again["replaced"]), (first["id"], True))
        self.assertEqual(self.kept(first["id"])["text"], "At noon.")
        [listed] = self.call("jobos_recall")["notes"]
        self.assertEqual((listed["text"], listed["changed"]), ("At noon.", local(self.now)))

        for name, args in (("jobos_remember", {"kind": "fact", "title": "T", "text": "t"}),
                           ("jobos_recall", {})):
            with self.subTest(tool=name):
                refused = self.call(name, id="n_0123456789ab", **args)
                self.assertIn("This job has no note 'n_0123456789ab'", refused["error"])
        self.assertEqual(len(self.call("jobos_recall")["notes"]), 1)

    def test_what_the_person_wrote_is_not_replaced_through_its_id(self):
        """The tool writes no brief and no document. Their identifiers are told to the agent,
        and a fact that names one is refused by the server, which holds the kind of a note."""
        brief, _ = self.store.notes.write("acme", {"kind": "brief", "title": notes.BRIEF_TITLE,
                                                   "text": "Acme builds bridges."})
        added, _ = self.store.notes.write("acme", {"kind": "document", "title": "The contract",
                                                   "text": "Signed in spring."})
        for note in (brief, added):
            with self.subTest(kind=note["kind"]):
                refused = self.call("jobos_remember", kind="fact", id=note["id"],
                                    title="Other words", text="Other words.")
                self.assertIn(f"is of the kind {note['kind']}", refused["error"])
                self.assertEqual(self.kept(note["id"]), note)
                # And neither kind is written by naming it.
                refused = self.call("jobos_remember", kind=note["kind"], title="T", text="t")
                self.assertIn(f"This tool writes no {note['kind']}", refused["error"])
        self.assertEqual({note["kind"] for note in self.call("jobos_recall")["notes"]},
                         {"brief", "document"})

    def test_a_text_of_the_greatest_length_is_taken_whatever_its_characters(self):
        """The tool tells the agent that a text has 30,000 characters at most, and the
        plugin sends every character that is not ASCII as an escape. The server takes a
        request of that size."""
        self.assertEqual(notes.TEXT_LIMIT, 30_000)
        text, title = BEYOND * notes.TEXT_LIMIT, BEYOND * notes.TITLE_LIMIT
        sent = json.dumps({"kind": "fact", "title": title, "text": text}).encode("utf-8")
        self.assertGreater(len(sent), 256 * 1024)
        self.assertLess(len(sent), notes.BODY_BYTES)
        written = self.call("jobos_remember", kind="fact", title=title, text=text)
        self.assertEqual((written.get("error"), written.get("characters")),
                         (None, notes.TEXT_LIMIT))
        self.assertEqual(self.kept(written["id"])["text"], text)
        self.assertEqual(self.call("jobos_recall", id=written["id"])["text"], text)
        # One character more is refused by the server's rule, in its sentence.
        longer = self.call("jobos_remember", kind="fact", title="Long", text=text + "a")
        self.assertIn("the text has 30001 characters and may have 30000", longer["error"])

    def test_what_the_server_refuses_of_a_note_reaches_the_agent_as_its_sentence(self):
        refused = self.call("jobos_remember", kind="fact", title="T" * 201, text="t")
        self.assertIn("the title has 201 characters and may have 200", refused["error"])
        refused = self.call("jobos_remember", kind="fact", title="One\nTwo", text="t")
        self.assertIn("the title is on one line", refused["error"])
        self.assertEqual(self.call("jobos_recall")["notes"], [])


class Lists(Memory):
    def test_twenty_notes_are_listed_and_the_answer_says_that_more_matched(self):
        for number in range(memory.LISTED + 1):
            self.now += 1
            self.call("jobos_remember", kind="fact", title=f"Fact {number}", text="It holds.")
        found = self.call("jobos_recall")
        self.assertEqual([note["title"] for note in found["notes"]],
                         [f"Fact {number}" for number in range(memory.LISTED, 0, -1)])
        self.assertIn("More notes matched than these", found["note"])
        self.assertNotIn("More notes matched", self.call("jobos_recall", words="Fact 7")["note"])

    def test_a_kind_and_a_number_of_days_narrow_the_list(self):
        self.now -= 3 * 24 * 3600
        self.call("jobos_remember", kind="fact", title="An old fact", text="It held.")
        self.now += 60
        self.call("jobos_remember", kind="day", day="2026-03-13", title="A day", text="Quiet.")
        self.now += 3 * 24 * 3600
        self.call("jobos_remember", kind="fact", title="A new fact", text="It holds.")

        def titles(**asked):
            return [note["title"] for note in self.call("jobos_recall", **asked)["notes"]]

        self.assertEqual(titles(), ["A new fact", "A day", "An old fact"])
        self.assertEqual(titles(days=2), ["A new fact"])
        self.assertEqual(titles(days=4), ["A new fact", "A day", "An old fact"])
        self.assertEqual(titles(kind="fact"), ["A new fact", "An old fact"])
        self.assertEqual(titles(kind="day", days=4), ["A day"])
        [day] = self.call("jobos_recall", kind="day")["notes"]
        self.assertEqual(day["day"], "2026-03-13")

    def test_a_long_document_is_listed_by_its_first_lines_and_read_in_parts(self):
        lines = [f"Clause {number}: " + " ".join(["the parties agree."] * 20)
                 for number in range(70)]
        text = "\n".join(lines)
        self.assertLess(len(text), notes.TEXT_LIMIT)
        self.assertGreater(len(text), 2 * tools.PART_CHARACTERS)
        added, _ = self.store.notes.write("acme", {"kind": "document", "title": "The contract",
                                                   "text": text})
        found = self.call("jobos_recall", words="clause parties")
        [listed] = found["notes"]
        self.assertEqual((listed["id"], listed["characters"]), (added["id"], len(text)))
        self.assertNotIn("text", listed)
        self.assertEqual(listed["excerpt"], text[:notes.EXCERPT])
        self.assertIn("ask with `id`", found["note"])
        read, part = [], 1
        while True:
            answer = self.call("jobos_recall", id=added["id"], part=part)
            self.assertEqual((answer["part"], answer["characters"]), (part, len(text)))
            self.assertLessEqual(len(answer["text"]), tools.PART_CHARACTERS)
            read.append(answer["text"])
            if part == answer["parts"]:
                break
            part += 1
        self.assertGreater(part, 2)
        self.assertEqual("\n".join(read), text)


class Records(Memory):
    def test_the_record_of_a_meeting_names_the_sound_it_was_written_from(self):
        meeting = self.meeting()
        self.assertEqual((self.listed()["transcript"], self.listed()["record"]),
                         ("ready", "none"))
        self.assertNotIn("record_id", self.listed())

        self.call("jobos_transcript", meeting=meeting)
        written = self.call("jobos_remember", kind="meeting", meeting=meeting,
                            title="The weekly review", text="The sensors come on the fourth.")
        self.assertEqual((written.get("error"), written["kind"], written["meeting"],
                          written["replaced"]), (None, "meeting", meeting, False))
        kept = self.kept(written["id"])
        self.assertEqual((kept["meeting"], kept["input"]), (meeting, SOUND))
        told = self.listed()
        self.assertEqual((told["record"], told["record_id"]), ("current", written["id"]))
        [found] = self.call("jobos_recall", kind="meeting")["notes"]
        self.assertEqual((found["id"], found["meeting"]), (written["id"], meeting))

        # More of the meeting's sound arrives: its transcript is due again, and the record
        # is of the meeting as it was.
        self.assertEqual(self.meeting(LATER_SOUND, ready=False), meeting)
        told = self.listed()
        self.assertEqual((told["transcript"], told["record"], told["record_id"]),
                         ("waiting", "older", written["id"]))
        refused = self.call("jobos_remember", kind="meeting", meeting=meeting,
                            title="The weekly review", text="Written too early.")
        self.assertEqual(refused, {"error": memory.CHANGED})
        self.assertEqual(self.kept(written["id"]), kept)

        # With the new transcript the record is written again, in place of the older one.
        self.meeting(LATER_SOUND)
        self.call("jobos_transcript", meeting=meeting)
        self.now += 60
        again = self.call("jobos_remember", kind="meeting", meeting=meeting,
                          title="The weekly review", text="The sensors come on the fifth.")
        self.assertEqual((again["id"], again["replaced"]), (written["id"], True))
        self.assertEqual(self.kept(written["id"])["input"], LATER_SOUND)
        self.assertEqual(self.listed()["record"], "current")
        self.assertEqual(len(self.call("jobos_recall", kind="meeting")["notes"]), 1)

    def test_a_record_names_the_sound_of_the_transcript_that_the_agent_read(self):
        """More of a meeting's sound can arrive, or a part of it be deleted, and its transcript
        be made again, between the reading of the transcript and the writing of the record. The
        record is then one of the meeting as it was, and the server refuses it."""
        meeting = self.meeting()
        read = self.call("jobos_transcript", meeting=meeting)
        self.assertIn("them: Good morning.", read.get("text", read))
        self.assertEqual(self.meeting(LATER_SOUND), meeting)
        self.assertEqual(self.listed()["transcript"], "ready")

        refused = self.call("jobos_remember", kind="meeting", meeting=meeting,
                            title="The weekly review", text="The sensors come on the fourth.")
        self.assertEqual(refused, {"error": memory.CHANGED})
        self.assertEqual(self.listed()["record"], "none")

        # The transcript is read again, and the record that is written then is current.
        self.assertNotIn("error", self.call("jobos_transcript", meeting=meeting))
        written = self.call("jobos_remember", kind="meeting", meeting=meeting,
                            title="The weekly review", text="The sensors come on the fifth.")
        self.assertEqual((written.get("error"), written.get("replaced")), (None, False))
        self.assertEqual(self.kept(written["id"])["input"], LATER_SOUND)
        self.assertEqual(self.listed()["record"], "current")

    def test_a_meeting_the_job_does_not_have_gets_no_record(self):
        refused = self.call("jobos_remember", kind="meeting", meeting="20260314T1015-ab12",
                            title="T", text="t")
        self.assertIn("This job has no meeting '20260314T1015-ab12'", refused["error"])
        self.assertEqual(self.call("jobos_recall")["notes"], [])

    def test_the_record_of_a_day_is_one_note_that_is_written_again(self):
        first = self.call("jobos_remember", kind="day", day="2026-03-14", title="14 March",
                          text="Two meetings.")
        self.assertEqual((first["day"], first["replaced"]), ("2026-03-14", False))
        again = self.call("jobos_remember", kind="day", day="2026-03-14", title="14 March",
                          text="Two meetings and a release.")
        self.assertEqual((again["id"], again["replaced"]), (first["id"], True))
        other = self.call("jobos_remember", kind="day", day="2026-03-15", title="15 March",
                          text="Nothing.")
        self.assertNotEqual(other["id"], first["id"])
        self.assertEqual(self.kept(first["id"])["text"], "Two meetings and a release.")
        self.assertEqual(len(self.call("jobos_recall", kind="day")["notes"]), 2)

    def test_the_record_of_today_is_found_as_the_daily_pass_looks_for_it(self):
        """Of the records of days that were changed in the last day, the one whose `day` is what
        `jobos_meetings` gave as `today`."""
        self.service.clock = lambda: self.now       # no midnight passes between two calls
        earlier = self.call("jobos_remember", kind="day", day="2026-03-13", title="13 March",
                            text="Corrected today.")
        written = self.call("jobos_remember", kind="day", title="Today",
                            text="Two meetings. The release is open.")
        today = self.call("jobos_meetings", days=14)["today"]
        listed = self.call("jobos_recall", kind="day", days=1)["notes"]
        self.assertEqual({note["id"] for note in listed}, {earlier["id"], written["id"]})
        [record] = [note for note in listed if note["day"] == today]
        self.assertEqual((record["id"], record["text"]),
                         (written["id"], "Two meetings. The release is open."))


class Section(Memory):
    def section(self):
        """The plugin's section, as Hermes asks for it when a session begins."""
        context = Context(self.settings)
        load(context)
        return context.section()[0]

    def test_the_section_names_the_job_and_gives_the_brief_the_person_set(self):
        said = self.section()
        self.assertIn("works for the job Acme Ltd", said)
        self.assertIn("`acme`", said)
        self.assertIn("has written nothing about this job yet", said)
        self.assertIn("jobos server brief acme FILE", said)

        self.store.notes.write("acme", {"kind": "brief", "title": notes.BRIEF_TITLE,
                                        "text": "Acme builds bridges.\nThe client is Globex."})
        said = self.section()
        self.assertIn("works for the job Acme Ltd", said)
        self.assertTrue(said.endswith("\n\nAcme builds bridges.\nThe client is Globex."), said)
        self.assertNotIn("has written nothing", said)
        [brief] = self.call("jobos_recall", kind="brief")["notes"]
        self.assertEqual((brief["title"], brief["text"]),
                         (notes.BRIEF_TITLE, "Acme builds bridges.\nThe client is Globex."))

    def test_what_the_person_set_for_the_job_stands_before_the_brief(self):
        self.store.job_settings.change("acme", {
            "zone": "UTC", "description": "Acme Ltd sells anvils.", "person": "Sam Example",
            "others": ["Sam"]}, "command")
        self.store.notes.write("acme", {"kind": "brief", "title": notes.BRIEF_TITLE,
                                        "text": "The client is Globex."})
        self.assertTrue(self.section().endswith("\n\n".join((
            section.OPENS, "In one line, the job is: Acme Ltd sells anvils. The person is Sam "
            "Example, whom colleagues also call Sam. Another name in a meeting or a chat is "
            "another person.", "What the person wrote about the job follows.",
            "The client is Globex."))))

    def test_a_brief_longer_than_the_section_holds_is_cut_there_and_read_whole_by_the_tool(self):
        text = "Acme builds bridges. " * 200
        self.assertGreater(len(text.rstrip()), section.BRIEF_CHARACTERS)
        self.store.notes.write("acme", {"kind": "brief", "title": notes.BRIEF_TITLE,
                                        "text": text})
        said = self.section()
        self.assertIn("cut after its first 2,000 characters", said)
        self.assertTrue(said.endswith("\n\n" + text[:section.BRIEF_CHARACTERS]), said[-80:])
        [brief] = self.call("jobos_recall", kind="brief")["notes"]
        self.assertEqual(brief["text"], text.rstrip())


if __name__ == "__main__":
    unittest.main()
