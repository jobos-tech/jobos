"""What Hermes keeps of the runs of the plugin's jobs, and how it goes after a deletion."""

import contextlib
import json
import os
import threading
import time
from datetime import datetime, timezone
from unittest import mock

from jobos.hermes_plugin import evening, following, replies, saved, tasks, tools
from tests import test_hermes_plugin_following as theirs

ASKED = following.ASKED.format(id=theirs.ID, first="11:30", last="11:59")
LOOK = replies.ASKED.format(look=57, job="acme")
MEETING, REPLY = "Meeting of 11:30 to 11:59", "jobos-reply-57"
HOUR = 3600


def run_of(name, asked=None, answer="The harbor desk gets a second line."):
    """The file that Hermes writes of a run, in the form that its source has. Where Hermes did not
    begin the run, nothing was `asked`."""
    top = f"# Cron Job: {name}\n\n**Job ID:** 0123456789ab\n**Run Time:** 2026-03-14 12:02:11\n"
    if asked is None:
        return top + "**Status:** BLOCKED (configuration)\n\nThe agent did not run.\n"
    return (f"{top}**Schedule:** once at 2026-03-14 12:00\n\n**Prompt Characters:** 71\n"
            f"## Prompt\n\nThe skill, with # Cron Job: another at its top.\n\nThe user has asked: "
            f"{asked} It may still be going on.\n\n**Response Characters:** 24\n## Response\n\n"
            f"{answer}\n")


def trace_of(name):
    """The file that Hermes writes where it takes a job away that never came to its end."""
    return ("# Cron job removed without producing output\n\n- job id: 0123456789ab\n"
            f"- name: {name}\n- dispatch claimed: 1/1\n")


def deletion(done_at=None, removed=True, **more):
    """One as the server lists it, by default one that is not done yet."""
    return {"number": 1, "state": "deleting" if done_at is None else "done", "done_at": done_at,
            "removed": {"from": 1773484200, "to": 1773485900} if removed else None} | more


class Case(theirs.Agent):
    """An agent with some files that Hermes has saved of runs."""

    def setUp(self):
        super().setUp()
        self.now = float(int(time.time()))
        self.looks = saved.Saved(self.hermes, self.hermes.read)

    def file(self, job, text, ago=0.0):
        """The file of a run that ended so many seconds ago."""
        path = self.home / "cron" / "output" / job / "2026-03-14_12-02-11.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        os.utime(path, (self.now - ago, self.now - ago))
        return path

    def there(self):
        """The jobs of which a file is there. Under Python 3.11 a pattern of two levels ends with an
        error where a directory goes while its files are listed, as a thread of JobOS lets it go."""
        found = []
        for place in sorted((self.home / "cron" / "output").glob("*")):
            with contextlib.suppress(OSError):
                found += [place.name for _ in os.listdir(place)]
        return found


class Told(Case):
    """Whose run a file is of. Nothing but the file says it once the job is off Hermes's list."""

    def test_a_file_is_told_by_the_name_of_its_job_and_by_what_was_asked(self):
        for name, asked in ((MEETING, ASKED), (f"{MEETING}, so far", ASKED),
                            (f"{MEETING} (FAILED)", ASKED), (REPLY, LOOK),
                            (evening.NAME, evening.ASKED), (MEETING, None), (REPLY, None)):
            with self.subTest(name=name, asked=asked):
                path = self.file("one", run_of(name, asked))
                self.assertEqual(saved.answers(self.home), [path])
        path = self.file("one", trace_of(f"{MEETING}, so far"))
        self.assertEqual(saved.answers(self.home), [path])

    def test_what_a_person_made_is_none_of_them(self):
        """A person can give a job of his own any name, and quote the plugin in it."""
        for text in (run_of(MEETING, "Read the minutes out."), run_of("Minutes", ASKED),
                     run_of(f"{MEETING} with Dana", ASKED), run_of(f"The {MEETING}", ASKED),
                     run_of(REPLY, ASKED), run_of(MEETING, LOOK), run_of("backup"),
                     trace_of("backup"), trace_of(f"{MEETING} with Dana"), "", "\0\1\2",
                     f"The minutes.\n\n{run_of(MEETING, ASKED)}"):
            with self.subTest(text=text[:60]):
                self.file("one", text)
                self.assertEqual(saved.answers(self.home), [])

    def test_a_long_file_is_read_to_its_end_and_one_that_cannot_be_read_is_none(self):
        path = self.file("one", run_of(MEETING, "a skill. " * 9000 + ASKED))
        (path.parent / "directory.md").mkdir()
        self.assertEqual(saved.answers(self.home), [path])

    def test_a_home_without_any(self):
        self.assertEqual(saved.answers(self.home), [])
        self.assertEqual(saved.answers(self.home / "none"), [])

    def test_what_is_dropped_takes_its_directory_along_unless_something_else_is_in_it(self):
        one, other = self.file("one", "x"), self.file("other", "x")
        (other.parent / "mine.txt").write_text("mine")
        saved.drop([one, other, other.parent / "gone.md"])
        self.assertEqual(self.there(), ["other"])
        self.assertFalse(one.parent.exists())
        self.assertEqual(os.listdir(other.parent), ["mine.txt"])


class Deleted(Case):
    """After a stretch of the job was deleted nothing stays that a run can have said of it."""

    def setUp(self):
        super().setUp()
        self.runs()

    def runs(self):
        """Three runs from some hours ago, one that ended a minute ago, and one of the person's."""
        self.file("before", run_of(MEETING, ASKED), 5 * HOUR)
        self.file("reply", run_of(REPLY, LOOK), 4 * HOUR)
        self.file("daily", run_of(evening.NAME, evening.ASKED), 3 * HOUR)
        self.file("after", run_of(MEETING, ASKED), 60)
        self.file("mine", run_of("backup", "Make a copy."), 5 * HOUR)
        self.hermes.cron.store(
            self.over("before", 5 * HOUR), self.over("reply", 4 * HOUR, skills=list(tasks.SKILLS)),
            self.over("after", 60),
            theirs.job_of("daily", name=evening.NAME, skills=list(evening.SKILLS)),
            self.over("mine", 5 * HOUR, owner_plugin=None))

    def over(self, job, ago, **more):
        at = datetime.fromtimestamp(self.now - ago, timezone.utc).isoformat()
        return theirs.job_of(job, state="completed", last_run_at=at, last_status="ok") | more

    def test_what_ended_before_it_goes_with_its_job(self):
        self.server.deleted = [deletion(self.now - 2 * HOUR), deletion(self.now - 9 * HOUR)]
        self.assertEqual(self.once(), tools.ASK_AGAIN_SECONDS)
        self.assertEqual(self.there(), ["after", "mine"])
        self.assertEqual(self.waiting(), ["after", "daily", "mine"], "the daily pass stays")

    def test_a_run_that_was_at_work_at_that_moment_can_end_up_to_an_hour_later(self):
        for ago, there in ((HOUR + 60, ["mine"]), (HOUR + 59, ["mine"]),
                           (HOUR + 61, ["after", "mine"])):
            with self.subTest(ago=ago):
                self.runs()
                self.looks = saved.Saved(self.hermes, self.hermes.read)
                self.server.deleted = [deletion(self.now - ago)]
                self.once()
                self.assertEqual(self.there(), there)
                self.assertEqual("after" in self.waiting(), "after" in there)

    def test_one_that_is_not_done_counts_as_of_now(self):
        self.server.deleted = [deletion()]
        self.once()
        self.assertEqual(self.there(), ["mine"])

    def test_nothing_goes_where_nothing_was_deleted(self):
        there = self.there()
        for deleted in ([], [deletion(self.now, removed=False)]):
            with self.subTest(deleted=deleted):
                self.server.deleted = deleted
                self.assertEqual(self.once(), tools.ASK_AGAIN_SECONDS)
                self.assertEqual((self.there(), len(self.waiting())), (there, 5))

    def test_a_run_that_hermes_did_not_begin_stays_on_the_list(self):
        """It has read nothing, and its meeting is still to be given back (`Looks._held`)."""
        self.hermes.cron.store(self.over("before", 5 * HOUR, last_status=following.BLOCKED))
        self.server.deleted = [deletion(self.now)]
        self.once()
        self.assertEqual((self.waiting(), self.there()), (["before"], ["mine"]))

    def test_the_files_are_gone_through_for_an_hour_after_it_and_then_for_the_next_one(self):
        looked = []
        with mock.patch.object(saved, "answers", lambda home: looked.append(home) or []), \
                mock.patch.object(saved, "time") as clock:
            for passed, deleted, times in (
                    (0, [], 0), (0, [deletion(self.now)], 1), (60, [deletion(self.now)], 2),
                    (HOUR, [deletion(self.now)], 3), (HOUR + 1, [deletion(self.now)], 4),
                    (HOUR + 61, [deletion(self.now)], 4),
                    (HOUR + 121, [deletion(self.now + HOUR + 100), deletion(self.now)], 5)):
                clock.time.return_value = self.now + passed
                self.server.deleted = deleted
                self.once()
                self.assertEqual(len(looked), times, passed)

    def test_the_server_is_asked_only_where_hermes_has_saved_something(self):
        self.server.settings.clear()
        self.once()
        self.assertEqual(len(self.server.settings), 1)
        with mock.patch.object(following, "HOME", self.home / "none"):
            self.assertEqual(self.once(), tools.ASK_AGAIN_SECONDS)
        self.assertEqual(len(self.server.settings), 1)

    def test_what_cannot_be_removed_is_tried_again(self):
        self.server.deleted = [deletion(self.now - 2 * HOUR)]
        with mock.patch.object(saved, "drop", side_effect=PermissionError(13, "in use")):
            self.once("could not remove what Hermes had saved of its runs .PermissionError: .*in ")
            self.once()     # the same once more, of which nothing new is said
        self.once()
        self.assertEqual(self.there(), ["after", "mine"])
        self.server.deleted = [deletion(self.now)]
        with mock.patch.object(saved, "drop", side_effect=PermissionError(13, "in use")):
            self.once("PermissionError")

    def test_one_that_somebody_removes_meanwhile_keeps_none_of_the_others(self):
        self.server.deleted = [deletion(self.now)]
        self.hermes.cron.raises = {"remove": LookupError("This plugin has no such job")}
        self.once()
        self.assertEqual(self.there(), ["mine"])

    def test_a_server_that_does_not_run_or_is_older(self):
        for error, seconds in ((tools.Failed(tools.STOPPED), following.EVERY_SECONDS),
                               (tools.Failed("no", code="not_found"), following.OLDER_SECONDS)):
            with self.subTest(error=str(error)):
                self.server.absent = error
                self.assertEqual(self.once(), seconds)
        self.assertEqual(len(self.there()), 5)


class Thread(Case):
    def setUp(self):
        super().setUp()
        self.file("before", run_of(MEETING, ASKED))
        self.server.deleted = [deletion(self.now)]
        self.enterContext(mock.patch.object(following, "FIRST_SECONDS", 0.0))

    def test_it_runs_where_hermes_runs_scheduled_jobs_and_registers_no_skill(self):
        self.addCleanup(self.hermes.unload)
        following.arrange(self.hermes, self.hermes.read, saved.Saved)
        [thread] = [one for one in threading.enumerate() if one.name == "jobos-saved"]
        deadline = time.monotonic() + theirs.WAIT
        while self.there():
            self.assertLess(time.monotonic(), deadline, "waited in vain")
            time.sleep(0.005)
        self.hermes.unload()
        thread.join(theirs.WAIT)
        self.assertFalse(thread.is_alive())
        self.assertEqual(self.hermes.skills, {})

    def test_a_chat_looks_for_nothing(self):
        self.hermes.role = "cli"
        following.follow(self.hermes, self.hermes.read, threading.Event(), saved.Saved)
        self.assertEqual((self.there(), self.server.settings), (["before"], []))
