"""`jobos setup` on a computer that is set up already: it names what is missing there, each with the
command that brings it, and asks nothing. That there is nothing to set up it says only where nothing
is missing.

The computer and the person are the stand-ins of `tests/test_setup.py`."""

import json
import unittest
from unittest import mock

from jobos import connect, hermes, setup, words
from jobos.client import leave_out, leave_out_cli, pairing, told
from jobos.client.recorder import front, gnome_extension, needs
from jobos.server import engines
from tests import test_setup as stand_ins

NOTHING = "There is nothing to set up. `jobos client status` says what the recorder is doing."
STATUS = "`jobos client status` says what the recorder is doing."
FFMPEG = needs.Need("ffmpeg", False, "it makes the recordings", packages=("ffmpeg",))
SCREENS = words.Stand("screens", "The words on the screen are not read.", False, True, False)
CALLS = words.Stand("calls", "What is said in calls is not written down.", False, True, False)
NO_AGENT = "No AI agent looks into the recordings of Acme Ltd yet."
NOTES = leave_out_cli.NOTED[True]

# The stand-ins say that there is no question of the extension.
LACKS, IS_OFF = leave_out.lacks_extension, leave_out.extension_is_off


class Again(stand_ins.Computer):
    """A computer that records, whose server is on it too, and which has everything."""

    server = "http://127.0.0.1:8760"

    def setUp(self):
        super().setUp()
        pairing.save(self.dirs, pairing.Pairing(
            server=self.server, client="c_0123456789ab", token="a token",
            job={"slug": "acme", "name": "Acme Ltd"}))
        self.recorder()
        self.words = [one._replace(there=True) for one in (SCREENS, CALLS)]
        hermes.agents_file(self.dirs).write_text(json.dumps(
            [{"home": str(self.tmp), "profile": None, "job": "acme"}]), "utf-8")
        for patch in (mock.patch.object(words, "stands", lambda *_: self.words),
                      mock.patch.object(engines, "hindrance", lambda: None),
                      mock.patch.object(needs, "one_line", lambda found, *_, **__: " ".join(
                          ["sudo apt install", *(one.what for one in found if not one.found)])
                          if any(not one.found for one in found) else "")):
            self.enterContext(patch)

    def no_agent(self):
        hermes.agents_file(self.dirs).unlink()

    def says(self, *answers, status=0, **options):
        """What the setup says below who this computer records for, a line each."""
        code, out, self.err = self.first_run(answers, **options)
        self.assertEqual(code, status, self.err)
        lines = out.splitlines()
        [at] = [number for number, line in enumerate(lines)
                if line.startswith("This computer is already paired: ")]
        self.above = " ".join(lines[:at])
        return lines[at + 1:]


class WhereTheRecorderRuns(Again):
    def test_there_is_nothing_to_set_up_where_nothing_is_missing(self):
        for options in ({}, {"yes": True}):
            with self.subTest(options):
                self.assertEqual(self.says(**options), [NOTHING])
        self.assertEqual(self.checked, ["linux"] * 2)

    def test_a_program_that_is_gone_is_named_although_it_still_records(self):
        """What runs of it keeps its file open, so nothing else shows it before the next start."""
        self.needs = [FFMPEG]
        for options in ({}, {"yes": True}):
            with self.subTest(options):
                self.assertEqual(self.says(**options), [
                    "missing  ffmpeg: it makes the recordings",
                    "1 of 1 missing. The recorder does not start without ffmpeg.",
                    "This line installs what is missing, and asks for your password:", "",
                    "    sudo apt install ffmpeg", STATUS])
        self.assertEqual((self.starts.roles, self.person.questions), ([], []))

    def test_one_that_it_records_without_is_named_with_what_it_is_for(self):
        self.needs = [needs.Need("ffmpeg", True), needs.Need(
            "GStreamer's x264enc", False, "it is for later", packages=("ugly",), spare=True)]
        self.assertEqual(self.says(), [
            "missing  GStreamer's x264enc: it is for later",
            "1 of 2 missing. The recorder records without it now.",
            "This line installs what is missing, and asks for your password:", "",
            "    sudo apt install GStreamer's x264enc", STATUS])

    def test_what_the_settings_name_is_said_where_they_cannot_be_read(self):
        settings = self.dirs.config / "recorder.json"
        settings.write_text("{", "utf-8")
        self.assertEqual(self.says(status=1), [])
        self.assertTrue(self.err.startswith(f"jobos: cannot read {settings}: "), self.err)

    def test_the_words_that_are_not_read_are_named_with_their_command(self):
        # Also where a recognizer is installed for the Python that runs the tests.
        self.enterContext(mock.patch.object(engines, "_importable", lambda name: False))
        for lacks, command in (((SCREENS, CALLS), "`jobos words install` brings both. "),
                               ((CALLS,), "`jobos words install calls` brings it. ")):
            with self.subTest(command):
                there = {one.kind: one for one in lacks}
                self.words = [there.get(one.kind, one) for one in self.words]
                *said, way, last = self.says()
                self.assertEqual(said, [one.says for one in lacks])
                self.assertTrue(way.startswith(command), way)
                self.assertEqual(last, STATUS)
                self.words = [one._replace(there=True) for one in self.words]

    def test_words_that_the_settings_read_otherwise_or_not_at_all_are_not_missing(self):
        self.words = [SCREENS._replace(ours=False), CALLS._replace(there=True)]
        self.assertEqual(self.says(), [NOTHING])

    def test_words_that_the_same_setup_installs_are_not_said_to_be_missing(self):
        self.words = [SCREENS, CALLS]
        with mock.patch.object(setup.Setup, "with_words") as installs:
            self.assertEqual(self.says(words=True), [NOTHING])
        self.assertEqual(installs.call_count, 1)

    def test_where_no_agent_has_the_recordings_its_commands_are_named(self):
        self.no_agent()
        said = self.says()
        self.assertEqual((len(said), said[0], said[-1]), (5, NO_AGENT, STATUS))
        self.assertTrue(said[1].startswith("Once Hermes Agent is installed on this computer (http"))
        self.assertTrue(said[2].startswith("This does it for "), said[2])
        self.assertTrue(said[1].endswith("jobos hermes install acme"), said[1])
        self.assertTrue(said[2].endswith("jobos connect acme"), said[2])
        self.assertEqual(said[3], "To have a Hermes agent also write the record of each meeting "
                                  "and of each day: jobos hermes install acme --records on "
                                  "--evening 18:30")
        with mock.patch.object(hermes, "program", lambda: ["hermes"]), \
                mock.patch.object(connect, "able", lambda: [connect.AGENTS["claude-code"]]):
            self.assertEqual(self.says(), [
                NO_AGENT, "To give a Hermes agent the recordings later: jobos hermes install acme",
                "To let Claude Code look into the recordings later: jobos connect acme claude-code",
                STATUS])
        self.assertEqual(self.person.questions, [])

    def test_an_agent_of_any_kind_that_has_them_is_enough_and_one_of_another_job_is_none(self):
        self.no_agent()
        for job, last in (("acme", NOTHING), ("globex", STATUS)):
            entry = connect.Entry("claude-code", job, "/a/file", {})
            with self.subTest(job), mock.patch.object(connect, "entries", lambda dirs: [entry]):
                self.assertEqual(self.says()[-1], last)

    def test_whoever_wants_another_job_is_told_the_same_and_how_the_pairing_ends(self):
        self.needs = [FFMPEG]
        *said, last = self.says(job="Globex")
        self.assertIn("missing  ffmpeg: it makes the recordings", said)
        self.assertEqual(last, f"{STATUS[:-1]}, and `jobos client leave` ends this pairing first "
                               "where this computer is to record for another job.")


class WithTheServerElsewhere(Again):
    server = "http://192.0.2.10:8760"

    def test_the_words_and_the_agents_are_that_computers(self):
        self.no_agent()
        self.words = [SCREENS, CALLS]
        self.assertEqual(self.says(), [NOTHING])
        self.needs = [FFMPEG]
        self.assertEqual(self.says()[-1], STATUS)


class WhereTheRecorderDoesNotRun(Again):
    def test_the_words_and_the_agents_are_named_once_it_runs(self):
        """What the recorder needs was looked at before its start, and is not named twice."""
        self.no_agent()
        self.words = [SCREENS, CALLS]
        self.recorder(state="stopped")
        said = self.says(yes=True)
        self.assertEqual(self.checked, ["linux"])
        self.assertLess(said.index("The recorder is recording the screen and the sound."),
                        said.index(SCREENS.says))
        self.assertIn(NO_AGENT, said)
        self.assertNotIn(NOTHING, said)


class WithoutTheExtensionOfGnome(Again):
    """The person has said no to it, or has taken it away again."""

    def setUp(self):
        super().setUp()
        self.extension = "missing"
        self.now = told.Now([], [], [told.Thing("It is as it is.", front.NO_WINDOWS)])
        for patch in (mock.patch.object(told, "now", lambda _dirs: self.now),
                      mock.patch.object(gnome_extension, "state", lambda: self.extension),
                      mock.patch.object(leave_out, "SYSTEM", "linux"),
                      mock.patch.object(leave_out, "lacks_extension", LACKS),
                      mock.patch.object(leave_out, "extension_is_off", IS_OFF)):
            self.enterContext(patch)

    def test_the_setup_promises_nothing_and_names_the_command_as_the_status_does(self):
        for options in ({}, {"yes": True}):
            with self.subTest(options):
                self.assertEqual(self.says(**options), [STATUS])
                self.assertIn(gnome_extension.SENTENCES["missing"], self.above)
                self.assertIn("`jobos client leave-out extension on` installs it", self.above)
                self.assertNotIn("before the first recording", self.above)

    def test_that_the_windows_are_noted_is_not_said_where_the_recorder_still_does_it(self):
        """Its film has begun with the extension, and is told by it for some seconds more."""
        self.now = told.Now([told.Thing(NOTES, NOTES)], [],
                            [told.Thing(told.MANAGERS, told.MANAGERS)])
        self.says()
        self.assertNotIn(NOTES, self.above)
        self.assertNotIn(told.MANAGERS, self.above)
        self.assertIn(gnome_extension.SENTENCES["missing"], self.above)
        remembered = told._remembered(self.dirs)
        self.assertNotIn(told._digest(NOTES), remembered, "what was not said")
        self.assertNotIn(told._digest(told.MANAGERS), remembered)
        self.assertIn(told._digest(front.NO_WINDOWS), remembered)

    def test_one_that_is_switched_off_is_something_to_set_up_too(self):
        for self.extension, last in (("off", STATUS), ("all off", STATUS), ("waits", NOTHING),
                                     ("fails", NOTHING), ("runs", NOTHING), ("", NOTHING)):
            with self.subTest(self.extension):
                self.assertEqual(self.says(), [last])
                self.checked.clear()


if __name__ == "__main__":
    unittest.main()
