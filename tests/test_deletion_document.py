"""What the documents say of the deletion of a stretch, held against the code: the names of the
places where a person looks when something stays, the times that a sentence gives, and the words
with which a record that comes too late is refused."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos import logfile, paths
from jobos.client import deletions
from jobos.server import app, deletion, forgetting, play
from tests.documents import flat
from tests.test_agent_install import refused


class Deletion(unittest.TestCase):
    def setUp(self):
        self.guide, self.architecture = flat("docs/privacy.md"), flat("ARCHITECTURE.md")
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_the_list_of_the_deletions_has_the_name_that_is_given_for_it(self):
        dirs = paths.dirs({"JOBOS_HOME": str(self.root)})
        path = deletions.deletions_file(dirs)
        self.assertEqual(path.parent, dirs.state)
        self.assertIn(f"are listed in `{path.name}` in the `state` directory", self.guide)
        self.assertIn(f"is written to `{path.name}` in the client's state directory",
                      self.architecture)

    def test_a_recording_is_made_to_be_played_in_the_directory_that_is_named(self):
        # A server that starts also looks into the system's temporary directory.
        with mock.patch.object(tempfile, "tempdir", str(self.root)), \
                mock.patch.object(play, "_where", None):
            play.begin(self.root / "state")
            where = play._where
        self.assertEqual(where.parent, self.root / "state")
        self.assertIn(f"in the directory `{where.name}` under `state`", self.guide)
        self.assertIn(f"in the directory `{where.name}` below the state directory",
                      self.architecture)

    def test_the_question_of_the_server_names_the_asked_time_and_then_the_reach(self):
        self.assertIn(
            "So a deletion usually begins earlier and ends later than what was asked for. The "
            "question names the time that you asked for, and then how far the recordings reach "
            "that go. A recording that holds nothing of the time you asked for stays, even where "
            "it lies within that reach, such as one of another computer.", self.guide)

    def test_a_log_that_was_put_aside_has_the_name_that_is_given_for_it(self):
        log = logfile.Log(self.root / "server.log")
        self.addCleanup(log.close)
        self.assertIn(f"delete `{log.path.name}`, and `{log.older.name}` where there is one",
                      self.guide)

    def test_the_times_that_are_given_are_those_of_the_code(self):
        self.assertEqual((deletions.CLOSE_SECONDS, deletions.AT_WORK_SECONDS,
                          deletion.WRITING_SECONDS), (20, 60, 60))
        self.assertIn("has not closed its file within twenty seconds", self.guide)
        self.assertIn("goes on with the deletion after about a minute", self.guide)
        self.assertIn("is left alone until a minute after its last change", self.architecture)

    def test_the_words_of_a_reply_go_after_the_days_that_are_named(self):
        days = forgetting.KEEP_DAYS
        self.assertIn(f"{days} days after a task was closed, the words of its replies go by "
                      "themselves", self.guide)
        self.assertIn(f"also go by themselves, {days} days after the task was closed", self.guide)
        self.assertIn(f"{days} days after a task was closed (`forgetting.KEEP_DAYS`)",
                      self.architecture)

    def test_the_command_that_takes_the_words_of_the_replies_is_the_one_that_is_named(self):
        command = "jobos server drafts acme --forget all"
        self.assertIn(f"`{command}` takes the words of all replies of the job and what was said of "
                      "all its tasks", self.guide)
        for line in (command, command.replace("all", "12")):
            with self.subTest(line=line):
                self.assertEqual(refused(line), "")

    def test_a_record_that_comes_too_late_is_refused_with_the_words_that_are_named(self):
        self.assertIn(f"the error `stale` and the status {app._STATUS['stale']}",
                      self.architecture)
        self.assertIn("no_meeting", app._STATUS)
        self.assertIn("has no such meeting any more, the error is `no_meeting`",
                      self.architecture)


if __name__ == "__main__":
    unittest.main()
