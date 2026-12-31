"""What a server that starts does with the transcripts that it finds: nothing stays of a write
that was cut off, and no transcript whose meeting is gone or is made of other sound since."""

import json
import os
import socket
import threading
import unittest
from pathlib import Path
from unittest import mock

from jobos import files, paths
from jobos.server import app, meetings, run, transcribe
from tests.care_records_case import P, T0, WAIT, Case, Doing


class Crash(BaseException):
    """Stands for the end of the server at the place where it is raised."""


class Transcripts(Case):
    """A day with two meetings, each with its transcript."""

    def setUp(self):
        super().setUp()
        self.store.add_job("globex")
        self.client = self.paired()
        # The fourth period and the sixteenth were not delivered yet: the one before the first
        # meeting, and one in the middle of the second. Nor were two of those between the meetings.
        self.day(self.client, T0, "qqq.LLLLq.q.qLL.Lqqqq")
        self.watch.once()
        self.first, self.second = self.store.meetings("acme")
        self.papers = [*self.transcribed(self.first), *self.transcribed(self.second)]
        self.assertEqual(self.meetings(), [(3, 9, "ready"), (12, 18, "ready")])

    def left(self) -> list[str]:
        """The names of the files in both jobs' directories of transcripts."""
        return sorted(path.name for path in self.data.glob("jobs/*/meetings/*"))

    def names(self, *papers: Path) -> list[str]:
        return sorted(path.name for path in papers)

    def cut_off(self, path: Path) -> Path:
        """Write a file, and have the server end before the file is given its name. What that
        leaves beside it."""
        path.parent.mkdir(parents=True, exist_ok=True)
        before = set(path.parent.iterdir())
        with mock.patch.object(os, "replace", side_effect=Crash), mock.patch.object(os, "unlink"), \
                self.assertRaises(Crash):
            files.write_atomic(path, "half of what was said")
        [left] = set(path.parent.iterdir()) - before
        return left

    def late(self, *periods: int) -> dict:
        """Have the sound of these periods arrive late, and the server end when the meetings are
        written down and the transcripts that were made from other sound are not removed yet. What
        the records have now of the meeting in which the first of these periods is."""
        for period in periods:
            self.day(self.client, T0 + period * P, "L")
        with mock.patch.object(self.maker, "forget", side_effect=Crash), \
                self.assertRaises(Crash):
            self.watch.once()
        [meeting] = [one for one in self.store.meetings("acme")
                     if one["start"] <= T0 + periods[0] * P < one["end"]]
        self.assertEqual(meeting["state"], "waiting")
        return meeting

    def refused(self, *paths: Path):
        """While this lasts, the system removes none of these files, as Windows removes none that a
        program has open."""
        real = files.remove

        def remove(path):
            if Path(path) in paths:
                raise PermissionError(13, "another program has it open", str(path))
            return real(path)

        return mock.patch.object(files, "remove", remove)


class TheSweep(Transcripts):
    def test_a_transcript_whose_meeting_is_ready_stays_with_its_bytes(self):
        before = [path.read_bytes() for path in self.papers]
        with self.assertNoLogs("jobos.server"):
            self.maker.sweep()
        self.assertEqual([path.read_bytes() for path in self.papers], before)

    def test_what_a_write_that_was_cut_off_left_goes_beside_a_transcript_that_stays(self):
        halves = [self.cut_off(path) for path in self.papers]
        halves.append(self.cut_off(transcribe.kept(self.data, "globex", self.first["id"])[0]))
        self.maker.sweep()
        self.assertEqual([path.name for path in halves if path.exists()], [])
        self.assertEqual(self.left(), self.names(*self.papers))

    def test_one_goes_whose_meeting_the_records_do_not_hold(self):
        """The late sound lies between the two meetings and makes them one, which has the
        identifier of the first. The transcript of the second is of an identifier that no deletion
        can name any more."""
        meeting = self.late(9, 11)
        self.assertEqual((meeting["id"], self.meetings()),
                         (self.first["id"], [(3, 18, "waiting")]))
        self.assertEqual(self.left(), self.names(*self.papers))
        self.maker.sweep()
        self.assertEqual(self.left(), [], "that of the first is of other sound")

    def test_one_goes_whose_meeting_begins_earlier_by_now(self):
        """It is of the sound that the meeting had before."""
        meeting = self.late(3)
        self.assertEqual((meeting["id"], meeting["start"]), (self.first["id"], T0 + 2 * P))
        self.maker.sweep()
        self.assertEqual(self.left(), self.names(*self.papers[2:]))

    def test_one_goes_whose_meeting_waits_again_with_other_sound(self):
        meeting = self.late(15)
        self.assertEqual(meeting["id"], self.second["id"])
        self.assertNotEqual(meeting["sound"], self.second["sound"])
        self.maker.sweep()
        self.assertEqual(self.left(), self.names(*self.papers[:2]))

    def test_one_stays_whose_meeting_waits_because_somebody_asked_for_it_anew(self):
        """`jobos server transcribe` does that for a transcript that is ready. The new one can take
        a day to be made, or fail, and the old one is of the same sound."""
        before = [path.read_bytes() for path in self.papers]
        for state in ("waiting", "running", "failed"):
            with self.subTest(state=state):
                self.store.mark_meeting("acme", self.first["id"], state)
                self.maker.sweep()
                self.assertEqual([path.read_bytes() for path in self.papers], before)

    def test_one_goes_that_does_not_say_of_what_sound_it_is_unless_its_meeting_is_ready(self):
        """The removal of a transcript was cut off after the first of its two files, or a disk
        lost what the file held."""
        document, words = self.papers[:2]
        for what, spoil in (("gone", document.unlink),
                            ("no JSON", lambda: document.write_text("{", encoding="utf-8")),
                            ("no object", lambda: document.write_text("[]", encoding="utf-8"))):
            with self.subTest(document=what):
                self.transcribed(self.first)
                spoil()
                self.maker.sweep()
                self.assertTrue(words.exists(), "its meeting is ready")
                self.store.mark_meeting("acme", self.first["id"], "waiting")
                self.maker.sweep()
                self.assertEqual(self.left(), self.names(*self.papers[2:]))

    def test_one_that_cannot_be_read_goes(self):
        self.store.mark_meeting("acme", self.first["id"], "waiting")
        with mock.patch.object(files, "read_json", side_effect=PermissionError(13, "refused")):
            self.maker.sweep()
        self.assertEqual(self.left(), self.names(*self.papers[2:]))

    def test_every_job_is_held_against_its_own_meetings(self):
        """Two jobs, and a file of the same name in both directories."""
        other = transcribe.kept(self.data, "globex", self.first["id"])[0]
        other.parent.mkdir(parents=True)
        other.write_bytes(self.papers[0].read_bytes())
        self.maker.sweep()
        self.assertFalse(other.exists())
        self.assertEqual(self.left(), self.names(*self.papers))

    def test_a_file_of_another_name_stays(self):
        where = self.papers[0].parent
        others = [where / name for name in (
            "notes.txt", "summary.tmp", f"{self.first['id']}.json.bak", f"{self.first['id']}.md",
            f"{self.first['id']} (copy).txt", f"old-{self.first['id']}.json")]
        for path in others:
            path.write_text("a person's own", encoding="utf-8")
        self.store.set_meetings("acme", self.client.id, 0, [])
        self.maker.sweep()
        self.assertEqual(self.left(), self.names(*others))

    def test_one_that_cannot_be_removed_is_said_and_the_others_go(self):
        half = self.cut_off(self.papers[2])
        self.late(3)
        old = [half, *self.papers[:2]]
        for stays in old:
            with self.subTest(stays=stays.name):
                for path in old:
                    path.write_text("what was said", encoding="utf-8")
                with self.refused(stays), self.assertLogs("jobos.server", "WARNING") as logged:
                    self.maker.sweep()
                self.assertEqual([path for path in old if path.exists()], [stays])
                self.assertEqual(len(logged.output), 1)
                self.assertIn(str(stays), logged.output[0])
                self.maker.sweep()
                self.assertFalse(stays.exists(), "the next start takes it")

    def test_a_directory_that_cannot_be_looked_into_is_said_and_the_other_job_is_swept(self):
        half = self.cut_off(transcribe.kept(self.data, "globex", self.first["id"])[0])
        self.cut_off(self.papers[0])
        where, real = self.papers[0].parent, os.listdir

        def listdir(path="."):
            if Path(path) == where:
                raise PermissionError(13, "the look is refused", str(path))
            return real(path)

        with mock.patch.object(os, "listdir", listdir), \
                self.assertLogs("jobos.server", "WARNING") as logged:
            self.maker.sweep()
        self.assertEqual(len(logged.output), 1)
        self.assertIn(str(where), logged.output[0])
        self.assertFalse(half.exists())
        self.assertEqual(len(self.left()), 5)


class AfterADeletion(Transcripts):
    def test_what_a_deletion_passed_over_goes_with_its_next_try(self):
        """Something had the rest of an old write open when the deletion came. By the next try the
        meeting can have a transcript of the sound that is left, and that is no sign that the old
        one is gone."""
        half = self.cut_off(self.papers[0])
        with self.refused(half):
            self.assertEqual(self.delete(T0 + 7 * P, T0 + 7 * P + 10)["unfinished"], 1)
        [now, _] = self.store.meetings("acme")
        self.transcribed(now, "what is left")
        self.assertTrue(half.exists())
        self.deletions.finish()
        self.assertEqual((self.store.deletions()[0]["state"], half.exists()), ("done", False))
        self.assertEqual(self.left(), self.names(*self.papers[2:]))


class AServerThatStarts(Transcripts):
    def test_who_asks_first_and_the_passes_find_the_transcripts_swept(self):
        """The server before it ended between the two steps with which the pass for meetings
        changes a meeting and removes its transcript."""
        self.late(15)
        old = self.papers[2:]
        self.store.close()
        with mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.tmp)}):
            dirs = paths.prepare(paths.dirs())
        token, before = run.owner_token(dirs), set(threading.enumerate())
        answering, asked, seen = threading.Event(), [], []
        sweep, shown, serve_forever, passes = (
            transcribe.Maker.sweep, transcribe.shown, app.Listener.serve_forever,
            meetings.Pass.run)

        def noted(what, real):
            """`real`, with which of the old files are there when it is called."""
            def call(*given, **named):
                seen.append((what, [path.exists() for path in old]))
                return real(*given, **named)
            return call

        def ask_first(maker):
            """Somebody asks for the transcript before the sweep looks. The listener's socket takes
            the request, and nobody is there yet to answer it. Were somebody there, the answer
            would come first."""
            port = json.loads((self.state / "server.json").read_text())["port"]
            asker = socket.create_connection(("127.0.0.1", port), timeout=WAIT)
            self.addCleanup(asker.close)
            asker.sendall(f"GET /v1/owner/jobs/acme/meetings/{self.second['id']} HTTP/1.1\r\n"
                          f"Host: 127.0.0.1:{port}\r\nConnection: close\r\n"
                          f"Authorization: {'Bearer'} {token}\r\n\r\n".encode())
            asked.append(asker)
            if set(threading.enumerate()) - before - {threading.current_thread()}:
                answering.wait(WAIT)
                asker.recv(1, socket.MSG_PEEK)
            sweep(maker)

        def serve(*given):
            answering.set()
            return serve_forever(*given)

        for holder, name, new in ((transcribe.Maker, "sweep", ask_first),
                                  (transcribe, "shown", noted("asked", shown)),
                                  (app.Listener, "serve_forever", serve),
                                  (meetings.Pass, "run", noted("the pass", passes))):
            patch = mock.patch.object(holder, name, new)
            patch.start()
            self.addCleanup(patch.stop)
        stop, ready = threading.Event(), threading.Event()
        server = Doing(run.serve, dirs, "127.0.0.1:0", stop=stop, ready=ready)
        self.addCleanup(server.ended)
        self.addCleanup(stop.set)
        self.assertTrue(ready.wait(WAIT), server.error)
        with asked[0].makefile("rb") as answer:
            head, _, body = answer.read().partition(b"\r\n\r\n")
        self.assertIn(b" 200 ", head.splitlines()[0])
        self.assertEqual(json.loads(body)["turns"], [])
        stop.set()
        self.assertTrue(server.ended())
        self.assertIsNone(server.error)
        self.assertEqual(sorted(seen), [("asked", [False, False]), ("the pass", [False, False])])
        self.assertTrue(all(path.exists() for path in self.papers[:2]))


if __name__ == "__main__":
    unittest.main()
