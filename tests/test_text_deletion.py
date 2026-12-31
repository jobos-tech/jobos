"""A deletion on the server while the words of what it deletes are being read: the work on them ends
(`jobos.server.deletion`, `jobos.server.text_pass`), and a person is told that the words go."""

import argparse
import http.client
import os
import shutil
import threading
import unittest
from unittest import mock

from jobos import files, paths
from jobos.client import cli as client_cli
from jobos.client import pairing
from jobos.server import cli, clock, deletion, run, text_pass
from tests.care_records_case import P, T0, Doing
from tests.text_pass_case import SCREEN, WAIT, Reading
from tests.test_text_pass import WithProcesses


class Crash(BaseException):
    """The server's process ends here."""


class Deleting(Reading):
    """Three recordings that follow each other, of which the newest is being read."""

    def setUp(self):
        super().setUp()
        self.delivered = [self.recorded(period) for period in range(3)]
        self.deletions = self.service.deletions = self.another(reader=self.reading)
        self.looks()
        self.assertEqual(self.begun(), [(self.delivered[2], 1)])

    def left(self) -> list[dict]:
        """What the newest deletion has still to do, as the owner is given it."""
        return deletion.listed(self.store, "acme")[0]["left"]

    def delete_period(self, period: int) -> dict:
        """Have the recording of this period deleted, and no other."""
        return self.delete(T0 + period * P + 60, T0 + period * P + 120)


class WhileItIsRead(Deleting):
    def test_the_process_ends_its_directory_goes_and_what_it_read_is_not_written(self):
        child = self.child
        child.reads((0, "read"))
        self.looks()
        self.assertEqual(self.read(self.delivered[2])[0], "read")
        child.reads((0, "read"), (10000, "read"))
        answer = self.delete_period(2)
        self.assertTrue(child.was_ended)
        self.assertFalse(self.work.exists())
        self.assertEqual((answer["recordings"], answer["unfinished"], self.left()), (1, 0, []))
        self.assertEqual(self.store.deletions()[0]["state"], "done")
        self.looks()
        self.assertEqual(self.rows(), [])
        self.assertEqual(self.begun()[1:], [(self.delivered[1], 1)], "the next one is read")

    def test_also_where_a_recorded_computer_asks_for_it(self):
        child = self.child
        answer = self.asks(self.studio, T0 + 2 * P + 60, T0 + 2 * P + 120)
        self.assertEqual((answer["recordings"], answer["unfinished"]), (1, 0))
        self.assertTrue(child.was_ended)
        self.assertFalse(self.work.exists())

    def test_the_reading_of_another_recording_goes_on(self):
        for period in (0, 1):
            self.assertEqual(self.delete_period(period)["unfinished"], 0)
        self.assertIsNone(self.child.returncode)
        self.child.reads((0, "read"), (10000, "read"))
        self.child.is_done()
        self.looks()
        self.assertEqual(self.read(self.delivered[2]), {0: "read", 10000: "read"})
        self.assertEqual(len(self.started), 1)

    def test_it_has_ended_before_the_files_of_the_recordings_go(self):
        """Windows deletes no file that a program has open, as its ffmpeg has this one."""
        child, real, seen = self.child, self.archive.remove, []

        def remove(*given):
            seen.append(child.was_ended)
            return real(*given)

        with mock.patch.object(self.archive, "remove", remove):
            self.delete_period(2)
        self.assertEqual(seen, [True])


class BeforeItBegins(Deleting):
    """A deletion between the choice of a recording and the start of its process."""

    def setUp(self):
        super().setUp()
        self.reading.end()
        self.started.clear()

    def test_one_whose_rows_are_gone_by_then_is_not_begun(self):
        real, change = self.texts.due, [lambda: self.delete_period(2)]

        def due(*given):
            found = real(*given)
            if change:
                self.assertEqual(found["name"], self.delivered[2])
                self.assertEqual(change.pop()()["unfinished"], 0)
            return found

        with mock.patch.object(self.texts, "due", due):
            self.looks()
        self.assertEqual(self.begun(), [(self.delivered[1], 1)])

    def test_one_that_is_being_begun_when_its_rows_go_is_ended_by_the_deletion(self):
        begun, goes_on = threading.Event(), threading.Event()

        def start(work, task):
            begun.set()
            self.assertTrue(goes_on.wait(WAIT))
            return self.start_child(work, task)

        with mock.patch.object(text_pass, "start_child", start):
            look = Doing(self.reading.look)
            self.addCleanup(goes_on.set)
            self.assertTrue(begun.wait(WAIT))
            deletes = Doing(self.delete_period, 2)
            self.assertTrue(deletes.waits(), "it waits for the process that is being started")
            self.assertEqual(self.names(self.studio), self.delivered[:2], "the rows are gone")
            goes_on.set()
            self.assertTrue(look.ended() and deletes.ended())
        self.assertIsNone(deletes.error)
        self.assertEqual(deletes.answer["unfinished"], 0)
        self.assertEqual(self.begun(), [(self.delivered[2], 1)])
        self.assertTrue(self.started[0].was_ended)
        self.assertFalse(self.work.exists())


class WhatCannotBeRemoved(Deleting):
    def test_the_deletion_is_unfinished_says_so_and_is_finished_when_it_can_be(self):
        with mock.patch.object(shutil, "rmtree"):
            self.assertEqual(self.delete_period(2)["unfinished"], 1)
            self.assertEqual(self.left(), [{"kind": "reading", "client": None, "what": None}])
            self.deletions.finish()
            self.assertEqual(self.store.deletions()[0]["state"], "started")
        self.deletions.finish()
        self.assertEqual((self.store.deletions()[0]["state"], self.left()), ("done", []))
        self.assertFalse(self.work.exists())

    def test_a_later_deletion_of_another_recording_is_not_held_up_by_it(self):
        with mock.patch.object(shutil, "rmtree"):
            self.delete_period(2)
            self.assertEqual(self.delete_period(1)["unfinished"], 0)


class TheWork(Deleting):
    def kinds(self, first: int, last: int) -> list[str]:
        """The kinds of work that a deletion of the stretch writes down, in their order."""
        with mock.patch.object(deletion.Deletions, "_do"):
            self.delete(first, last)
        return [line["kind"] for line in self.left()]

    def test_it_is_one_line_however_many_recordings_go_and_none_where_none_does(self):
        self.assertEqual(self.kinds(T0, T0 + 3 * P),
                         ["reading", *["recording"] * 3, "rest", "pictures"])
        self.assertEqual(self.kinds(T0 + 50 * P, T0 + 51 * P), ["rest"])

    def test_without_a_pass_there_is_nothing_to_end(self):
        self.deletions = self.another()
        self.assertEqual(self.delete_period(2)["unfinished"], 0)
        self.assertEqual(self.store.deletions()[0]["state"], "done")
        self.assertIsNone(self.child.returncode)

    def test_the_pass_is_asked_when_the_transaction_is_over_and_the_meetings_are_let_go(self):
        """Its thread asks the records while it has its lock, and so would wait for the deletion
        while that waits for it."""
        asked = []

        def lets_go() -> bool:
            if not self.watch.lock.acquire(blocking=False):
                return False
            self.watch.lock.release()
            return True

        def forget(recordings):
            # Other threads ask, because the one that has these locks would get them again.
            records, passes = Doing(self.store.jobs), Doing(lets_go)
            self.assertTrue(passes.ended())
            asked.append((sorted(recordings), records.ended(), passes.answer))
            return True

        with mock.patch.object(self.reading, "forget", forget):
            self.delete(T0, T0 + 2 * P)
        self.assertEqual(asked, [
            (sorted((self.studio.id, name) for name in self.delivered[:2]), True, True)])


class AServerThatEnds(Deleting):
    """One that ends between the rows and the directory."""

    def setUp(self):
        super().setUp()
        patch = mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.tmp)})
        patch.start()
        self.addCleanup(patch.stop)
        self.dirs = paths.prepare(paths.dirs())
        self.child.reads((0, "read"))
        with mock.patch.object(self.reading, "forget", side_effect=Crash):
            with self.assertRaises(Crash):
                self.delete_period(2)
        self.assertEqual([line["kind"] for line in self.left()],
                         ["reading", "recording", "rest", "pictures"])
        self.assertTrue((self.work / "read.json").exists())

    def test_the_next_one_finishes_the_deletion_before_it_answers_anybody(self):
        self.store.close()
        real, seen = deletion.Deletions.finish, []

        def finish(deletions, stop=None):
            real(deletions, stop)
            if not seen:
                seen.append((deletions.store.deletions()[0]["state"], self.work.exists(),
                             self.answers()))

        stop, ready = threading.Event(), threading.Event()
        with mock.patch.object(deletion.Deletions, "finish", finish):
            server = Doing(run.serve, self.dirs, "127.0.0.1:0", stop=stop, ready=ready)
            self.addCleanup(server.ended)
            self.addCleanup(stop.set)
            self.assertTrue(ready.wait(WAIT), server.error)
        self.assertEqual(seen, [("done", False, False)])
        self.assertTrue(self.answers(WAIT))
        stop.set()
        self.assertTrue(server.ended())

    def answers(self, within: float = 0.3) -> bool:
        """Whether the server that starts answers a request within so many seconds."""
        port = files.read_json(self.state / "server.json")["port"]
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=within)
        try:
            connection.request("GET", "/v1/health")
            return connection.getresponse().status == 200
        except TimeoutError:
            return False
        finally:
            connection.close()

    def test_one_that_cannot_remove_what_it_finds_does_not_say_that_the_deletion_is_done(self):
        with mock.patch.object(shutil, "rmtree"):
            self.reading = self.server()        # which does not know whose pictures these are
            self.another(reader=self.reading).finish()
            self.assertEqual([line["kind"] for line in self.left()], ["reading"])
        self.another(reader=self.reading).finish()
        self.assertEqual(self.store.deletions()[0]["state"], "done")
        self.assertFalse(self.work.exists())


class WithAProcess(WithProcesses):
    """The same with a process that hangs in the middle of a picture, and with the server's own
    way of giving the pass to the deletions."""

    def test_the_process_and_what_it_started_are_gone_when_the_deletion_answers(self):
        self.script(_002="hangs")
        reading = text_pass.Pass(self.store, self.archive, self.state, self.settings)
        thread = text_pass.start(reading, self.stop)
        self.addCleanup(self.ended, thread)
        note = self.noted("002.jpg")
        self.comes_to({5000: "waiting", 15000: f"{SCREEN} 004"})
        answer = self.another(reader=reading).by_owner("acme", {
            "from": T0, "to": T0 + 10, "within": {"from": T0, "to": T0 + P}})
        self.assertEqual((answer["recordings"], answer["unfinished"]), (1, 0))
        self.assertFalse(self.work.exists())
        self.assertTrue(self.gone(note["pid"]))
        self.assertTrue(self.gone(note["child"]))
        self.ended(thread)
        self.assertEqual(self.rows(), [])
        self.nowhere(SCREEN)

    def test_the_server_gives_its_pass_to_its_deletions(self):
        (self.tmp / "config").mkdir(exist_ok=True)
        given = []

        class Deletions(deletion.Deletions):
            def __init__(self, *arguments, **more):
                super().__init__(*arguments, **more)
                given.append(self.reader)

        stop = threading.Event()
        stop.set()      # it ends as soon as it has started
        with mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.tmp)}), \
                mock.patch.object(deletion, "Deletions", Deletions):
            run.serve(paths.prepare(paths.dirs()), "127.0.0.1:0", stop=stop)
        [reader] = given
        self.assertIsInstance(reader, text_pass.Pass)
        self.assertEqual(reader.work, self.work)


class WhatAPersonIsTold(Reading):
    """The words are named where some were read, and here that was the last recording."""

    def answer(self, count: int, size: int) -> dict:
        names = [self.recorded(period, size=size) for period in range(count)]
        self.assertTrue(self.texts.write(
            self.store.segment(self.studio.id, names[-1]), "example 1.0", size=[1920, 1080],
            chosen=[[0, 0, 300_000, 1]],
            read=[[0, [{"text": SCREEN, "left": 1, "top": 1, "width": 90, "height": 20}]]]))
        return self.plan(T0, T0 + count * P)

    ARGUMENTS = argparse.Namespace(client=None, job="acme", keep_notes=False, day_notes=None)

    def said(self, answer: dict) -> tuple[str, str]:
        """What `jobos server delete` says of such a deletion before it and afterward, without
        the times."""
        by, gone = clock.by_zone("acme", None), (answer["removed"]["from"], answer["removed"]["to"])
        before = cli._planned(answer, self.ARGUMENTS, by, *gone)[0]
        return (before.replace(by.span(*gone, sure=True), "THEN"),
                cli._deleted(answer, by).replace(by.span(*gone), "THEN"))

    def test_the_server_names_the_words_before_a_deletion_and_afterward(self):
        self.assertEqual(self.said(self.answer(3, 400_000)), (
            "This deletes what was recorded for acme from THEN: 3 recordings (1.2 MB) and the "
            "words read from them.",
            "Deleted: 3 recordings (1.2 MB) and the words read from them, from THEN."))

    def test_of_one_recording_as_well(self):
        self.assertEqual(self.said(self.answer(1, 400_000)), (
            "This deletes what was recorded for acme from THEN: 1 recording (0.4 MB) and the "
            "words read from it.",
            "Deleted: 1 recording (0.4 MB) and the words read from it, from THEN."))

    def test_a_recorded_computer_names_them_among_what_goes_on_its_server(self):
        known = pairing.Pairing("http://127.0.0.1:1", self.studio.id, "", {"slug": "acme"})
        said = client_cli._what_goes([], T0, None, known, T0 + 2 * P)
        self.assertIn("no recordings here, and on its server (acme) the recordings of that time, "
                      "the words read from them, the words heard in them of a meeting that may "
                      "still be going on, the downloads made from them, the transcripts of the "
                      "meetings in it, the records and the statements about those meetings, and "
                      "the hours of that time in the pieces of work.", said)

    def test_the_answers_have_no_field_more(self):
        self.assertEqual(sorted(self.answer(1, 100)), [
            "bytes", "downloads", "meetings", "notes", "number", "plan", "recordings", "removed",
            "replies", "statements", "unfinished", "work"])


if __name__ == "__main__":
    unittest.main()
