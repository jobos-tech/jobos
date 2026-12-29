"""From which words a record is written: those that the session has read, and of a meeting that may
still be going on those so far, by the run of its own job alone. With the plugin's tools as Hermes
calls them and the server beside them."""

import json
import types
import unittest
from unittest import mock

from jobos.hermes_plugin import following, schemas, tools
from tests.test_fast_words_transcript import turn
from tests.test_hermes_plugin_evening import SKILLS, Context, load
from tests.test_so_far_agent import AGAIN, DAY, NOT_YET, SoFar

CHANGED = "The words of this meeting have changed since they were read. Nothing was written."
UNREAD = ("The transcript of this meeting was not read in this chat, so no record of it was "
          "written. jobos_transcript gives it.")
MADE_AGAIN = ("The transcript of this meeting was made again while it was read, because more of "
              "the meeting's sound arrived. Read it again from part 1.")
OF_A_MEETING = {"id": "c40088cd5d49", "name": "Meeting of 10:30 to 10:55, so far",
                "skills": ["jobos:meeting"], "owner_plugin": "jobos", "state": "scheduled",
                "repeat": {"times": 1, "completed": 1}, "run_claim": {"by": "host:4711"}}
"""A job for the record of a meeting while it runs, as Hermes keeps it."""


class Session(Context):
    """A session of an agent, which can be the run of a job."""

    run = None

    def current_cron_execution(self):
        return self.run


class Told(SoFar):
    """The call of `SoFar`, and an agent whose jobs Hermes keeps in the file below its home."""

    def setUp(self):
        super().setUp()
        self.home = self.tmp / "agent"
        (self.home / "cron").mkdir(parents=True)
        patch = mock.patch.object(following, "HOME", self.home)
        patch.start()
        self.addCleanup(patch.stop)

    def jobs(self, *jobs):
        (self.home / "cron" / "jobs.json").write_text(json.dumps({"jobs": jobs}),
                                                      encoding="utf-8")

    def job(self, meeting=None, **more):
        """The job for the record of the call, or of another meeting."""
        return OF_A_MEETING | {"prompt": following.ASKED.format(
            id=meeting or self.meeting()["id"], first="10:30", last="10:55")} | more

    def session(self, name="a chat", run=None):
        """A session with this name, the run of the job with the identifier `run` where one is
        given. Returns what calls a tool in it."""
        context = Session(self.settings)
        if run is not None:
            context.run = types.SimpleNamespace(job_id=run, job_name="Meeting of 10:30 to 10:55, "
                                                                     "so far")
        load(context)

        def call(tool, **args):
            return json.loads(context.tools[tool][2](args, session_id=name))
        return call

    def its_run(self):
        """The run of the job for the record of the call."""
        self.jobs(self.job())
        return self.session("the run", OF_A_MEETING["id"])

    def read(self, call, **args):
        return call("jobos_transcript", meeting=self.meeting()["id"], **args)

    def writes(self, call):
        return call("jobos_remember", kind="meeting", title="The call", text="It was short.",
                    meeting=self.meeting()["id"])

    def notes(self):
        return self.store.notes.listed("acme")[0]

    def wording(self, note):
        with self.store.transaction() as db:
            return db.execute("SELECT wording FROM notes WHERE id = ?", (note["id"],)).fetchone()[0]

    def stands(self):
        """Where the record of the call stands."""
        return self.listed()["record"]


class SoFarInItsRun(Told):
    def test_the_run_of_a_meetings_job_writes_its_record_from_the_words_so_far(self):
        self.heard_up_to(5)
        call = self.its_run()
        self.assertTrue(self.read(call)["so_far"])
        written = self.writes(call)
        self.assertEqual((written.get("error"), written.get("meeting")),
                         (None, self.meeting()["id"]))
        self.assertEqual(self.stands(), "current")
        # More is said, and the record is one of the words up to there.
        self.say(5, turn(10, 200, "and one more thing"))
        self.assertEqual(self.stands(), "older")

    def test_a_record_so_far_is_written_by_no_other_session(self):
        """In a chat and in the daily pass a meeting is left alone while it goes on."""
        self.heard_up_to(5)
        ours = self.job()
        for what, jobs, run in (
                ("a chat", [ours], None),
                ("the daily pass", [ours, {**ours, "id": "0123456789ab", "name": "jobos-evening",
                                           "skills": ["jobos:evening"]}], "0123456789ab"),
                ("a job of the person", [{**ours, "owner_plugin": None}], ours["id"]),
                ("a job of another plugin", [{**ours, "owner_plugin": "notes"}], ours["id"]),
                ("the job of another meeting", [self.job("20260314T1200-ef56")], ours["id"]),
                ("a job that is asked something else", [{**ours, "prompt": "Write it."}],
                 ours["id"]),
                ("a job without a prompt", [{**ours, "prompt": None}], ours["id"]),
                ("a job that the file does not have", [{**ours, "id": "another"}], ours["id"]),
                ("a file without a job", [], ours["id"]),
                ("a file of another form", ["scheduled", 3], ours["id"]),
                ("a run without a name", [{**ours, "id": None}, {}], ""),
                ("a chat beside a job without a name", [{**ours, "id": None}], None)):
            with self.subTest(what=what):
                self.jobs(*jobs)
                self.assertEqual(following.meeting_of(
                    None if run is None else types.SimpleNamespace(job_id=run), self.home),
                    "20260314T1200-ef56" if what == "the job of another meeting" else "")
                call = self.session(what, run)
                self.assertTrue(self.read(call)["so_far"])
                self.assertEqual(self.writes(call), {"error": NOT_YET, "transcript": "waiting"})
        (self.home / "cron" / "jobs.json").unlink()
        call = self.session("without the file", ours["id"])
        self.read(call)
        self.assertEqual(self.writes(call), {"error": NOT_YET, "transcript": "waiting"})
        self.assertEqual(self.notes(), [])

    def test_a_hermes_that_does_not_say_whose_run_it_is_has_the_rule_of_a_chat(self):
        self.heard_up_to(5)
        self.jobs(self.job())
        context = Session(self.settings)
        load(context)
        with mock.patch.object(Session, "current_cron_execution", side_effect=RuntimeError("no")):
            meeting = {"meeting": self.meeting()["id"]}
            context.tools["jobos_transcript"][2](meeting)
            answer = context.tools["jobos_remember"][2](
                {**meeting, "kind": "meeting", "title": "The call", "text": "It was short."})
        self.assertEqual(json.loads(answer), {"error": NOT_YET, "transcript": "waiting"})

    def test_a_meeting_that_ended_while_it_was_read_gets_the_record_of_what_was_read(self):
        """Its run has read words of the meeting, and the record says up to when they go."""
        self.heard_up_to(5)
        call = self.its_run()
        self.read(call)
        self.say(5)
        self.goes(open=False)
        self.assertNotIn("error", self.writes(call))
        # In a chat it has to be read again.
        call = self.session()
        self.goes()
        self.read(call)
        self.goes(open=False)
        self.assertEqual(self.writes(call), {"error": AGAIN})

    def test_words_that_were_changed_since_get_no_record(self):
        for name in ("the run", "a chat"):
            with self.subTest(name):
                self.heard_up_to(6)
                self.goes(open=name == "the run")
                call = self.its_run() if name == "the run" else self.session(name)
                self.assertNotIn("error", self.read(call))
                self.say(2, turn(10, 12, f"heard anew for {name}"))
                self.assertEqual(self.writes(call), {"error": CHANGED})
                self.assertEqual(self.notes(), [])


class InPartsInItsRun(Told):
    """A meeting that grows while it is read part by part, for a record."""

    TURNS = [turn(at, at + 5, "a sentence of the meeting") for at in range(0, 300, 10)]

    def setUp(self):
        super().setUp()
        patch = mock.patch.object(tools, "PART_CHARACTERS", 1500)
        patch.start()
        self.addCleanup(patch.stop)
        self.heard_up_to(3, turns=lambda number: self.TURNS)

    def test_every_part_is_of_the_words_that_the_first_one_was_of(self):
        """The record is one of these words and no others, so nothing of them is left unread."""
        call = self.its_run()
        first = self.read(call)
        self.assertEqual((first["parts"], first["words_until"]), (3, f"{DAY}T10:45:00"))
        self.say(3, *self.TURNS)
        self.goes(sound="b" * 64)
        for part in (2, 3):
            answer = self.read(call, part=part)
            self.assertEqual((answer.get("part"), answer.get("parts"), answer.get("words_until")),
                             (part, 3, f"{DAY}T10:45:00"), answer)
        self.assertNotIn("error", self.writes(call))
        [note] = self.notes()
        of_the_note = self.wording(note)
        self.assertEqual(self.stands(), "older", "it was taken for one of all the words")
        # What is read from its beginning is what is there now.
        self.assertEqual(self.read(call)["parts"], 4)
        self.assertNotIn("error", self.writes(call))
        self.assertEqual(self.stands(), "current")
        self.assertNotEqual(self.wording(note), of_the_note)

    def test_another_session_reads_on_with_what_was_said_meanwhile(self):
        self.jobs(self.job())
        call = self.session()
        self.read(call)
        self.say(3, *self.TURNS)
        self.assertEqual(self.read(call, part=2)["parts"], 4)

    def test_a_later_part_of_words_that_were_changed_is_refused(self):
        call = self.its_run()
        self.read(call)
        self.say(1, turn(10, 12, "heard anew"))
        self.assertEqual(self.read(call, part=2), {"error": MADE_AGAIN})
        self.assertEqual(self.writes(call), {"error": CHANGED})
        self.assertNotIn("error", self.read(call))
        self.assertNotIn("error", self.writes(call))


class OfAWholeMeeting(Told):
    def setUp(self):
        super().setUp()
        self.heard_up_to(6)
        self.goes(open=False)

    def test_a_record_is_not_written_by_a_session_that_has_not_read_the_transcript(self):
        """It would vouch for words that nobody has read."""
        reader, other = self.session("a chat"), self.session("another chat")
        self.assertNotIn("error", self.read(reader))
        self.assertEqual(self.writes(other), {"error": UNREAD})
        self.assertEqual(self.writes(self.its_run()), {"error": UNREAD})
        self.assertEqual(self.notes(), [])
        self.assertNotIn("error", self.writes(reader))
        self.assertNotIn("error", self.read(other))
        self.assertNotIn("error", self.writes(other))

    def test_the_record_names_the_words_that_were_read(self):
        """And not the sound alone, which is another one after a file without a word."""
        call = self.session()
        self.assertNotIn("error", self.read(call))
        self.goes(open=False, sound="b" * 64)
        self.assertNotIn("error", self.writes(call))
        self.assertEqual(self.stands(), "current")

    def test_a_server_that_names_no_wording_is_told_none(self):
        """One from before it refuses a key that it does not know."""
        sent = []
        to_job = tools.Server.to_job
        about_job = tools.Server.about_job

        def older(server, what, *more, **query):
            found = json.loads(about_job(server, what, *more, **query))
            if what.startswith("meetings/"):
                del found["meeting"]["wording"]
            return json.dumps(found)

        def told(server, what, body):
            sent.append((what, sorted(body)))
            return to_job(server, what, body)

        with mock.patch.object(tools.Server, "about_job", older), \
                mock.patch.object(tools.Server, "to_job", told):
            call = self.session()
            self.assertNotIn("error", self.read(call))
            self.assertNotIn("error", self.writes(call))
        self.assertEqual(sent, [("notes", ["input", "kind", "meeting", "text", "title"])])


class Declared(unittest.TestCase):
    """What a model is to do stands in what it reads of the tool before it calls it: every chat is
    told that the answer of a tool is no instruction."""

    def test_the_model_is_told_what_a_record_needs(self):
        for schema, words in (
                (schemas.REMEMBER, "It is written from the meeting's transcript, so read every "
                                   "part of that with jobos_transcript in the same chat before "
                                   "it."),
                (schemas.REMEMBER, "Only the run that was started for the record of one meeting "
                                   "writes it from the words so far."),
                (schemas.REMEMBER, "Where the answer says that the words of the meeting have "
                                   "changed, nothing was written, and a chat reads the transcript "
                                   "again from part 1."),
                (schemas.TRANSCRIPT, "Where it says that the transcript was made again, begin "
                                     "again with part 1.")):
            with self.subTest(tool=schema["name"], words=words):
                self.assertIn(words, schema["description"])

    def test_the_skill_of_the_run_knows_the_answer(self):
        """In the words that the tool has for it."""
        text = " ".join(SKILLS["jobos:meeting"].read_text(encoding="utf-8").split())
        self.assertIn("If the tool answers that the words of the meeting have changed, nothing was "
                      "written.", text)
        self.assertIn("words of this meeting have changed", CHANGED)


if __name__ == "__main__":
    unittest.main()
