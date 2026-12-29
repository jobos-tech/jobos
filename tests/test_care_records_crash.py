"""A deletion that was cut off, or that could not remove something, is carried out to its end by
the list of its work: by the server that starts next, and by the one that runs."""

import http.client
import json
import os
import shutil
import threading
import time
import unittest
from unittest import mock

from jobos import paths, ring
from jobos.hermes_plugin import tools
from jobos.server import deletion, play, run
from tests.care_records_case import P, T0, WAIT, Case, Doing


class Crash(Exception):
    """Stands for the end of the server at the place where it is raised."""


class CutOff(Case):
    def scene(self):
        """A day with two meetings, of which one is deleted: recordings, transcripts, records
        that the owner keeps, an upload that was not finished and a file that no row names."""
        self.client = self.paired()
        self.day(self.client, T0, "qqqqLLLLqqqqqLLLLqqqq")
        self.watch.once()
        self.meeting, self.other = self.store.meetings("acme")
        self.papers = [*self.transcribed(self.meeting), self.transcribed(self.other)[0]]
        self.note = self.written("meeting", "The plan", meeting=self.meeting["id"],
                                 input=self.meeting["sound"])
        self.pictures = [self.deliver(self.client, T0 + number * P, T0 + number * P + 299)
                         for number in range(12)]
        name = ring.segment_name(ring.VIDEO, T0 + 4 * P + 7)
        self.file(self.client, name).write_bytes(b"no row names it")
        name = ring.segment_name(ring.AUDIO, T0 + 4 * P)
        work = self.state / "transcribe" / f"{self.client.id}-{name}"
        work.mkdir(parents=True)
        (work / "far.wav").write_bytes(b"what was said")
        self.work = work
        self.looked = tools._keep(b"a picture", "acme", T0 + 5 * P, None)
        self.stretch = (T0 + 4 * P, T0 + 7 * P)

    def is_deleted(self):
        [made] = self.store.deletions()
        self.assertEqual((made["state"], made["unfinished"]), ("done", 0))
        kept = [T0 + number * P for number in (0, 1, 2, 3, 7, 8, 9, 10, 11)]
        self.assertEqual([row["start"] for row in self.store.segments("acme", track=ring.VIDEO)],
                         kept)
        self.assertEqual(self.held(self.client), sorted(self.names(self.client)))
        self.assertEqual([path.exists() for path in self.papers], [False, False, True])
        self.assertFalse(self.work.exists())
        self.assertFalse(self.looked.exists())
        # What is left of the meeting is one period of talk, and the other one is as it was.
        self.assertEqual(self.meetings(), [(6, 9, "waiting"), (12, 18, "ready")])
        self.assertEqual(self.store.notes.note("acme", self.note["id"])["title"], "The plan")

    def goes_on(self, holder: str, name: str, nth: int = 1):
        """Cut the deletion off at the `nth` call of a function, and have another server go on.
        It is given nothing of what the records said before."""
        self.scene()
        holder = getattr(self, holder)
        real, calls = getattr(holder, name), []

        def cut(*given, **named):
            calls.append(given)
            if len(calls) == nth:
                raise Crash(name)
            return real(*given, **named)

        setattr(holder, name, cut)
        with self.assertRaises(Crash):
            self.delete(*self.stretch, keep_notes=True)
        setattr(holder, name, real)
        [made] = self.store.deletions()
        self.assertEqual(made["state"], "started")
        rows = AssertionError("the rows are gone, and are no list of what is left")
        with mock.patch.object(self.store, "segments", side_effect=rows), \
                mock.patch.object(self.store, "meetings", side_effect=rows):
            self.another().finish()
        self.is_deleted()

    def test_after_the_rows_are_gone(self):
        self.goes_on("maker", "give_up")

    def test_before_the_meetings_are_judged(self):
        self.goes_on("watch", "judge")

    def test_between_the_judging_of_the_meetings_and_the_removal_of_a_transcript(self):
        self.goes_on("maker", "forget")

    def test_before_the_first_file_goes(self):
        self.goes_on("archive", "remove")

    def test_in_the_middle_of_the_files(self):
        self.goes_on("archive", "remove", 4)

    def test_before_the_directories_are_looked_through(self):
        self.goes_on("archive", "names")

    def test_before_the_pictures_outside_of_the_archive_go(self):
        with mock.patch.object(play, "left", side_effect=Crash):
            self.scene()
            with self.assertRaises(Crash):
                self.delete(*self.stretch, keep_notes=True)
        self.assertTrue(self.looked.exists())
        self.another().finish()
        self.is_deleted()

    def test_before_the_end_is_written_down(self):
        self.goes_on("deletions", "_end")

    def test_within_the_transaction_nothing_has_happened(self):
        self.scene()
        before = list(self.store._connection.iterdump())
        real = deletion.json.dumps
        with mock.patch.object(deletion.json, "dumps", side_effect=[real([1]), Crash()]):
            with self.assertRaises(Crash):
                self.delete(*self.stretch)
        self.assertEqual(list(self.store._connection.iterdump()), before)

    def test_a_transcript_that_was_written_anew_since_is_written_once_more(self):
        """The old one could not be removed at first, and was replaced before the next try. That
        takes the new one, and the maker writes it again: its words are in the records."""
        self.scene()
        for file in self.store.segments("acme", track=ring.AUDIO):
            self.store.heard.write(file, {
                "turns": [{"start": 1.0, "end": 2.0, "side": "me", "text": "what is left"}],
                "seconds": 299.0, "engine": "example", "model": None, "language": None})
        with mock.patch.object(self.maker, "forget", return_value=False):
            self.assertEqual(self.delete(T0 + 7 * P, T0 + 7 * P + 10)["unfinished"], 1)
        [now, _] = self.store.meetings("acme")
        self.assertEqual(now["id"], self.meeting["id"], "it begins where it began")
        document, _ = self.transcribed(now, "what is left")
        self.another().finish()
        self.assertFalse(document.exists())
        self.maker.tend()
        self.assertEqual([turn["text"] for turn in json.loads(document.read_text())["turns"]],
                         ["what is left"] * 4)
        self.assertEqual(self.store.deletions()[0]["state"], "done")

    def test_it_goes_on_under_the_lock_of_the_pass(self):
        self.scene()
        with mock.patch.object(self.maker, "forget", return_value=False):
            self.delete(*self.stretch, keep_notes=True)
        with self.watch.lock:
            going_on = Doing(self.another().finish)
            self.assertTrue(going_on.waits(), "the pass was not kept out")
            self.assertTrue(self.papers[0].exists())
        self.assertTrue(going_on.ended())
        self.is_deleted()

    def test_the_pass_is_kept_out_from_the_rows_to_the_last_transcript(self):
        self.scene()
        real, had = self.maker.forget, []

        def forget(*given):
            taking = Doing(lambda: self.watch.lock.acquire(timeout=0.05))
            self.assertTrue(taking.ended())
            had.append(taking.answer)
            return real(*given)

        with mock.patch.object(self.maker, "forget", forget):
            self.delete(*self.stretch, keep_notes=True)
        self.assertEqual(had, [False, False], "once for the judging and once for its own line")
        self.is_deleted()

    def test_one_deletion_that_fails_does_not_keep_the_next_from_its_end(self):
        client = self.paired()
        for number in (0, 2):
            self.deliver(client, T0 + number * P, T0 + number * P + 299)
        for number in (0, 2):
            with mock.patch.object(self.archive, "remove", side_effect=PermissionError):
                self.delete(T0 + number * P, T0 + number * P + 10)
        real = self.archive.remove

        def fails_for_the_first(job, client, name):
            if name.endswith("101500.mkv"):
                raise Crash
            return real(job, client, name)

        with mock.patch.object(self.archive, "remove", fails_for_the_first), \
                self.assertLogs("jobos.server", "ERROR") as logged:
            self.another().finish()
        self.assertEqual([made["state"] for made in self.store.deletions()], ["done", "started"])
        self.assertIn("deletion 1 of acme could not be finished", logged.output[0])


class NotRemoved(Case):
    """Something that cannot be removed now, as a file that is open on Windows."""

    def setUp(self):
        super().setUp()
        self.client = self.paired()
        self.first = self.deliver(self.client, T0, T0 + 299)
        self.second = self.deliver(self.client, T0 + P, T0 + P + 299)

    def in_use(self, *names):
        """While this lasts, the files of these names cannot be removed."""
        real = self.archive.remove

        def remove(job, client, name):
            if name in names:
                raise PermissionError("another program has it open")
            return real(job, client, name)

        return mock.patch.object(self.archive, "remove", remove)

    def test_a_file_that_cannot_be_removed_is_counted_and_the_others_go(self):
        with self.in_use(self.first):
            answer = self.delete(T0, T0 + 2 * P)
        self.assertEqual((answer["recordings"], answer["unfinished"]), (2, 2),
                         "its own line, and that of the directory in which it was found again")
        self.assertEqual((self.names(self.client), self.held(self.client)), ([], [self.first]))
        [made] = self.store.deletions()
        self.assertEqual((made["state"], made["done_at"]), ("started", None))
        [listed] = deletion.listed(self.store, "acme")
        self.assertEqual(listed["left"], [
            {"kind": "recording", "client": self.client.id, "what": self.first},
            {"kind": "rest", "client": self.client.id, "what": None}])

    def test_the_server_that_runs_tries_it_again_until_it_is_gone(self):
        with self.in_use(self.first):
            self.delete(T0, T0 + 2 * P)
            stop = threading.Event()
            self.addCleanup(stop.set)
            thread = deletion.start(self.deletions, stop, every=0.01)
            self.addCleanup(thread.join, WAIT)
            thread.join(0.1)
            self.assertEqual(self.store.deletions()[0]["state"], "started")
        for _ in range(1000):
            if self.store.deletions()[0]["state"] == "done":
                break
            thread.join(0.01)
        self.assertEqual(self.store.deletions()[0]["state"], "done")
        self.assertEqual(self.held(self.client), [])
        stop.set()
        thread.join(WAIT)
        self.assertFalse(thread.is_alive(), "it ends with the server")

    def test_a_thread_that_cannot_look_tries_again(self):
        looked = threading.Event()
        with mock.patch.object(self.deletions, "finish",
                               side_effect=lambda stop: looked.set() or 1 / 0), \
                self.assertLogs("jobos.server", "ERROR"):
            stop = threading.Event()
            thread = deletion.start(self.deletions, stop, every=0.01)
            self.assertTrue(looked.wait(WAIT))
            looked.clear()
            self.assertTrue(looked.wait(WAIT), "the thread ended with the first failure")
            stop.set()
            thread.join(WAIT)

    def test_a_server_that_ends_begins_nothing_more(self):
        with self.in_use(self.first, self.second):
            self.delete(T0, T0 + 2 * P)
        stop = threading.Event()
        stop.set()
        with self.assertNoLogs("jobos.server"):
            self.deletions.finish(stop)
        self.assertEqual(self.held(self.client), [self.first, self.second])

    def test_a_transcript_that_cannot_be_removed_leaves_the_deletion_unfinished(self):
        self.day(self.client, T0 + 10 * P, "qqqqLLLLqqqq")
        self.watch.once()
        document, words = self.transcribed(self.store.meetings("acme")[0])
        document.unlink()
        document.mkdir()        # a file of that name cannot be unlinked while this is there
        self.assertEqual(self.delete(T0 + 14 * P, T0 + 15 * P)["unfinished"], 1)
        self.assertFalse(words.exists(), "what can go goes")
        document.rmdir()
        self.another().finish()
        self.assertEqual(self.store.deletions()[0]["state"], "done")

    def test_a_working_directory_that_cannot_be_removed_leaves_it_unfinished(self):
        self.day(self.client, T0 + 10 * P, "qqqqLLLLqqqq")
        self.watch.once()
        name = ring.segment_name(ring.AUDIO, T0 + 14 * P)
        work = self.state / "transcribe" / f"{self.client.id}-{name}"
        work.mkdir(parents=True)
        with mock.patch.object(shutil, "rmtree"):
            self.assertEqual(self.delete(T0 + 14 * P, T0 + 15 * P)["unfinished"], 1)
        self.another().finish()
        self.assertFalse(work.exists())
        self.assertEqual(self.store.deletions()[0]["state"], "done")


class AServerThatStarts(Case):
    def setUp(self):
        super().setUp()
        patch = mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.tmp)})
        patch.start()
        self.addCleanup(patch.stop)
        self.dirs = paths.prepare(paths.dirs())
        self.assertEqual((self.dirs.data, self.dirs.state), (self.data, self.state))

    def test_it_carries_out_what_is_left_before_it_answers_anybody(self):
        client = self.paired()
        self.deliver(client, T0, T0 + 299)
        with mock.patch.object(self.archive, "remove", side_effect=Crash):
            with self.assertRaises(Crash):
                self.delete(T0, T0 + 10)
        self.store.close()
        real, asked = deletion.Deletions.finish, []

        def finish(deletions, stop=None):
            if not asked:
                state = json.loads((self.state / "server.json").read_text())
                connection = http.client.HTTPConnection("127.0.0.1", state["port"], timeout=0.3)
                try:
                    connection.request("GET", "/v1/health")
                    asked.append(connection.getresponse().status)
                except TimeoutError:
                    asked.append(None)
                finally:
                    connection.close()
            return real(deletions, stop)

        stop, ready = threading.Event(), threading.Event()
        with mock.patch.object(deletion.Deletions, "finish", finish):
            server = Doing(run.serve, self.dirs, "127.0.0.1:0", stop=stop, ready=ready)
            self.addCleanup(server.ended)
            self.addCleanup(stop.set)
            self.assertTrue(ready.wait(WAIT), server.error)
        self.assertEqual(asked, [None], "a request was answered before the deletion was done")
        self.assertEqual(self.held(client), [])
        state = json.loads((self.state / "server.json").read_text())
        self.port = state["port"]
        status, answer = self.ask("GET", "/v1/owner/jobs/acme/deletions",
                                  run.owner_token(self.dirs))
        self.assertEqual((status, [made["state"] for made in answer["deletions"]]),
                         (200, ["done"]))
        names = {thread.name for thread in threading.enumerate()}
        self.assertIn("jobos-deletions", names, "nothing would try again what could not go")
        stop.set()
        self.assertTrue(server.ended())
        self.assertIsNone(server.error)
        self.assertNotIn("jobos-deletions", {thread.name for thread in threading.enumerate()})

    def test_the_setting_decides_what_a_recorded_computer_may_have_deleted(self):
        self.paired()
        token = self.tokens["laptop"]
        self.store.close()
        for settings, hours in (({}, 24), ({"client_delete_hours": 0}, 0),
                                ({"client_delete_hours": 3}, 3)):
            with self.subTest(settings=settings):
                (self.dirs.config / "server.json").write_text(json.dumps(settings))
                stop, ready = threading.Event(), threading.Event()
                server = Doing(run.serve, self.dirs, "127.0.0.1:0", stop=stop, ready=ready)
                self.addCleanup(server.ended)
                self.addCleanup(stop.set)
                self.assertTrue(ready.wait(WAIT), server.error)
                self.port = json.loads((self.state / "server.json").read_text())["port"]
                now = int(time.time())
                had = [self.ask("POST", "/v1/delete", token, {
                    "id": f"{hours:016x}{back:016x}", "from": now - back, "to": now})
                    for back in (3600 * max(hours, 1) - 60, 3600 * hours + 600 + 60)]
                self.assertEqual([answer.get("error") for _, answer in had],
                                 [None, "too_old"] if hours else ["not_allowed"] * 2)
                stop.set()
                self.assertTrue(server.ended())


if __name__ == "__main__":
    unittest.main()
