"""What the deletion of a stretch does with the downloads (`jobos.server.deletion`): each that is
made from a removed recording goes whole, and no other. A stand-in makes the files.
"""

import argparse
import threading
import unittest
from pathlib import Path
from unittest import mock

from jobos import files, ring
from jobos.client import cli as client_cli
from jobos.client import describe
from jobos.server import building, cli, clock, deletion, downloads, retention
from jobos.server.building import BuildError, Made
from jobos.server.downloads import Downloads
from tests import care_records_case, test_care_records_commands
from tests.care_records_case import NOW, P, T0, WAIT, Doing
from tests.test_downloads_building import until


class Builds:
    """A server that builds downloads, for a case of `care_records_case`. A laptop has delivered
    the picture of the first three periods, and the sound of the second, whose picture began late.
    """

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(building, "cut", self.cut))
        self.enterContext(mock.patch.object(building, "build", self.build_it))
        self.meanwhile = lambda: None           # what happens while a file is made
        self.stop = threading.Event()
        self.downloads = Downloads(self.store, self.archive)
        self.laptop = self.paired("studio")
        self.first = self.deliver(self.laptop, T0, T0 + P - 1)
        self.sound = self.deliver(self.laptop, T0 + P, T0 + 2 * P - 1, ring.AUDIO)
        self.second = self.deliver(self.laptop, T0 + P + 100, T0 + 2 * P - 1)
        self.third = self.deliver(self.laptop, T0 + 2 * P, T0 + 3 * P - 1)
        self.where = self.data / "jobs" / "acme" / "downloads"

    def cut(self, archive, job, picture, first, ffmpeg):
        return max(picture["start"], first)

    def build_it(self, archive, job, made_from, first, last, where, most, ffmpeg, gone, *_):
        self.meanwhile()
        if gone():
            raise BuildError("gone", "nobody waits for the file any more")
        if not made_from:
            raise BuildError("nothing", "nothing of that time is left to build it from")
        (where / "1.mp4").write_bytes(b"a file")
        return [Made(where / "1.mp4", first, last, [(0.0, first)])]

    def asked(self, first, last, client=None):
        """Ask for a download. Its number."""
        return self.downloads.ask("acme", T0 + first, T0 + last,
                                  [client.id] if client else None, "page")[0]["number"]

    def ready(self, first, last, client=None):
        """A download that is finished. Its number."""
        number = self.asked(first, last, client)
        self.assertTrue(self.downloads.build(self.stop))
        self.assertEqual(self.states()[number], "ready")
        return number

    def states(self):
        return {row["number"]: row["state"]
                for row in self.store._all("SELECT number, state FROM downloads")}

    def there(self):
        return sorted(path.name for path in self.where.iterdir()) if self.where.is_dir() else []

    def refuses(self):
        """For the block the files of the downloads cannot be removed."""
        real = files.remove

        def remove(path):
            if self.where in Path(path).parents:
                raise PermissionError(13, "Permission denied", str(path))
            return real(path)

        return mock.patch.object(files, "remove", remove)


class Deleting(Builds, care_records_case.Case):
    def takes_what_is_made_from_it(self, delete):
        """Four downloads are made from two recordings that go, one of them by its sound alone. One
        is of another computer at the same time, and one is of another time. What `delete`
        answered, and the numbers of the four."""
        tower = self.paired("tower")
        self.deliver(tower, T0, T0 + P - 1)
        first, others = self.ready(5, 60, self.laptop), self.ready(5, 60, tower)
        later = self.ready(2 * P + 10, 3 * P - 10, self.laptop)
        built = self.asked(60, 120, self.laptop)
        waits = self.asked(120, P + 60, self.laptop)
        by_sound = self.asked(P + 120, P + 200, self.laptop)
        begun, goes_on = threading.Event(), threading.Event()
        self.addCleanup(goes_on.set)

        def meanwhile():
            begun.set()
            goes_on.wait(WAIT)

        self.meanwhile = meanwhile
        build = Doing(self.downloads.build, self.stop)
        self.assertTrue(begun.wait(WAIT))
        deletes = Doing(delete, T0 + 10, T0 + P + 20)
        until(lambda: first not in self.states(), "the first one is still there")
        self.assertTrue(deletes.waits(), "the build can still write")
        self.assertEqual(self.states(), {
            others: "ready", later: "ready", built: "removing", waits: "removing",
            by_sound: "removing"}, "the first one is gone, and the next one is being built")
        self.assertTrue(self.file(self.laptop, self.first).exists(), "a build can have it open")
        goes_on.set()
        self.assertTrue(build.ended() and deletes.ended())
        self.assertEqual((build.error, deletes.error), (None, None))
        self.assertEqual(self.states(), {others: "ready", later: "ready"})
        self.assertEqual(self.there(), [f"{others}-1.mp4", f"{later}-1.mp4"])
        self.assertEqual({row[0] for row in self.store._all(
            "SELECT download FROM download_recordings")}, {others, later})
        self.assertEqual(self.names(self.laptop), [self.second, self.third])
        self.assertEqual([line["what"] for line in self.store.changes.listed("acme")
                          if line["what"] == "download_ready"], ["download_ready"] * 3)
        self.assertEqual((deletes.answer["downloads"], deletes.answer["unfinished"]), (4, 0))
        [made] = self.store.deletions()
        self.assertEqual((made["state"], made["downloads"]), ("done", 4))
        self.assertEqual(deletion.listed(self.store, "acme")[0]["downloads"], 4)
        return deletes.answer, (first, built, waits, by_sound)

    def test_deleting_a_recording_takes_the_downloads_that_are_made_from_it_and_no_other(self):
        def by_the_owner(first, last):
            return self.delete(first, last, clients=[self.laptop.id])

        answer, numbers = self.takes_what_is_made_from_it(by_the_owner)
        stretches = ((5, 60), (60, 120), (120, P + 60), (P + 120, P + 200))
        self.assertEqual(answer["plan"]["downloads"], [
            {"number": number, "from": T0 + first, "to": T0 + last}
            for number, (first, last) in zip(numbers, stretches)])

    def test_a_paired_computer_takes_them_too_and_is_told_how_many(self):
        answer, _ = self.takes_what_is_made_from_it(
            lambda first, last: self.asks(self.laptop, first, last))
        self.assertEqual(set(answer), {"number", "removed", "recordings", "bytes", "meetings",
                                       "notes", "statements", "downloads", "work", "replies",
                                       "unfinished"})

    def test_a_recording_that_came_after_the_build_is_in_no_download(self):
        """Its time lies in the stretch of the download. The names decide and no times."""
        number = self.ready(2 * P + 10, 4 * P)
        self.deliver(self.laptop, T0 + 3 * P, T0 + 4 * P - 1)
        self.assertEqual(self.delete(T0 + 3 * P + 10, T0 + 3 * P + 20)["downloads"], 0)
        self.assertEqual((self.states(), self.there()),
                         ({number: "ready"}, [f"{number}-1.mp4"]))

    def test_a_download_that_was_asked_for_after_the_plan_goes_with_the_deletion_and_is_named(
            self):
        shown = self.plan(T0 + 10, T0 + 20)
        self.assertEqual((shown["downloads"], shown["plan"]["downloads"]), (0, []))
        number = self.ready(0, 60)
        answer = self.deletions.by_owner("acme", {"from": T0 + 10, "to": T0 + 20,
                                                  "within": shown["removed"]})
        self.assertEqual((answer["downloads"], answer["plan"]["downloads"]),
                         (1, [{"number": number, "from": T0, "to": T0 + 60}]))
        self.assertEqual((self.states(), self.there()), ({}, []))

    def test_looking_takes_none(self):
        number = self.ready(0, 60)
        self.assertEqual(self.plan(T0 + 10, T0 + 20)["downloads"], 1)
        self.assertEqual((self.states(), self.there()),
                         ({number: "ready"}, [f"{number}-1.mp4"]))

    def test_a_deletion_is_not_done_while_a_file_of_a_download_is_left(self):
        number = self.ready(0, 60)
        with self.refuses():
            self.assertEqual(self.delete(T0 + 10, T0 + 20)["unfinished"], 1)
        [made] = deletion.listed(self.store, "acme")
        self.assertEqual((made["state"], made["left"]),
                         ("started", [{"kind": "download", "client": None, "what": str(number)}]))
        self.assertNotIn(self.first, self.held(self.laptop))
        self.assertEqual((self.downloads.listed("acme"), self.downloads.taken()), ([], 6),
                         "it is offered to nobody and its bytes count")
        self.another().finish()
        self.assertEqual((self.states(), self.there()), ({}, []))
        self.assertEqual([one["state"] for one in self.store.deletions()], ["done"])

    def test_one_that_a_person_had_deleted_is_not_named_and_is_waited_for(self):
        number = self.ready(0, 60)
        with self.refuses():
            self.assertTrue(self.downloads.delete("acme", number, "page"), "a file is left")
            answer = self.delete(T0 + 10, T0 + 20)
        self.assertEqual((answer["downloads"], answer["plan"]["downloads"], answer["unfinished"]),
                         (0, [], 1))
        self.another().finish()
        self.assertEqual((self.states(), self.there()), ({}, []))
        self.assertEqual([one["state"] for one in self.store.deletions()], ["done"])

    def test_a_server_that_was_ended_before_the_files_went_goes_on_with_them(self):
        self.ready(0, 60)
        with mock.patch.object(Downloads, "removed", side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            self.delete(T0 + 10, T0 + 20)
        self.assertEqual((list(self.states().values()), self.there()), (["removing"], ["1-1.mp4"]))
        self.assertNotIn(self.first, self.names(self.laptop))
        self.another().finish()
        self.assertEqual((self.states(), self.there()), ({}, []))
        self.assertEqual([one["state"] for one in self.store.deletions()], ["done"])

    def test_the_limit_of_days_leaves_a_download_alone(self):
        number = self.ready(0, 60)
        waits = self.asked(5, 60)
        self.assertEqual(retention.prune(self.store, self.archive, 1, NOW + 10 * 86400), (3, 300))
        self.assertTrue(self.downloads.build(self.stop))
        self.assertEqual(self.states(), {number: "ready", waits: "failed"},
                         "one that was not built yet has nothing to be built from")
        self.assertEqual(self.there(), [f"{number}-1.mp4"])
        # The row of a recording that went for its age is there, and leads a deletion to the copy.
        self.assertEqual(self.delete(T0 + 10, T0 + 20)["downloads"], 1)
        self.assertEqual((self.states(), self.there()), ({waits: "failed"}, []))

    def test_the_log_says_how_many_went(self):
        self.ready(0, 60)
        with self.assertLogs("jobos.server", "INFO") as logs:
            self.delete(T0 + 10, T0 + 20)
        self.assertEqual(logs.records[0].getMessage(),
                         "deletion 1 of acme, asked for by the owner: 1 recordings, 100 bytes, "
                         "0 meetings, 0 notes, 0 statements, 1 downloads, 0 pieces of work, "
                         "0 replies")


class Told(Builds, test_care_records_commands.CommandCase):
    """What the commands of both sides say of the downloads."""

    WORDS = argparse.Namespace(client=None, job="acme", keep_notes=False, day_notes=None)

    def test_the_command_lists_them_before_the_question_and_names_them_afterward(self):
        self.ready(0, 60)
        self.asked(5, 100)
        by = clock.by_zone("acme", None)
        status, out, err = self.deletes(*self.stretch(T0 + 10, T0 + 20), "--yes")
        self.assertEqual((status, err), (0, ""))
        self.assertIn("These downloads are made from recordings of that time and are deleted:\n"
                      f"  1  {by.span(T0, T0 + 60, sure=True)}\n"
                      f"  2  {by.span(T0 + 5, T0 + 100, sure=True)}\n", out)
        self.assertTrue(test_care_records_commands.counted(out).endswith(
            "; 2 downloads are deleted: 1 and 2.\n"), out[-300:])
        status, out, _ = self.command("deletions", "acme")
        self.assertEqual(status, 0)
        self.assertTrue(out.splitlines()[1].endswith(", 2 downloads"), out)

    def test_without_any_no_line_speaks_of_them(self):
        _, out, _ = self.deletes(*self.stretch(T0 + 10, T0 + 20), "--yes")
        self.assertNotIn("download", out)
        self.assertNotIn("download", self.command("deletions", "acme")[1])

    def test_one_and_three_are_worded_as_what_they_are(self):
        numbers = [self.asked(first, 60) for first in (0, 5, 10)]
        answer = self.plan(T0 + 10, T0 + 20)
        by = clock.by_zone("acme", None)
        self.assertEqual(numbers, [1, 2, 3])
        self.assertTrue(cli._deleted(answer, by).endswith("; 3 downloads are deleted: 1, 2 and 3."))
        answer["downloads"], answer["plan"]["downloads"] = 1, answer["plan"]["downloads"][1:2]
        self.assertTrue(cli._deleted(answer, by).endswith("; 1 download is deleted: 2."))

    def test_a_server_that_still_runs_an_older_jobos_names_none(self):
        answer = self.plan(T0 + 10, T0 + 20)
        del answer["downloads"], answer["plan"]["downloads"]
        by = clock.by_zone("acme", None)
        self.assertNotIn("download", "".join(cli._planned(answer, self.WORDS, by, T0, T0 + 20)))
        self.assertNotIn("download", cli._deleted(answer, by))

    def test_a_recorded_computer_says_how_many_went_on_the_server(self):
        answer = {"removed": {"from": T0, "to": T0 + 299}, "recordings": 1, "meetings": 0,
                  "notes": 0}
        gone = f"{describe.moment(T0, NOW)} to {describe.moment(T0 + 299, NOW)}"
        for more, said in (({}, ""), ({"downloads": 0}, ""),
                           ({"downloads": 1}, "; 1 download made from them is deleted"),
                           ({"downloads": 2}, "; 2 downloads made from them are deleted")):
            with self.subTest(more=more):
                self.assertEqual(client_cli._what_went_there({**answer, **more}, NOW),
                                 f"Deleted on the server: 1 recording from {gone}{said}.")


class LettingGo(Builds, care_records_case.Case):
    def test_a_build_that_does_not_end_keeps_the_deletion_open(self):
        """Whoever asked is answered all the same."""
        begun, goes_on = threading.Event(), threading.Event()
        self.addCleanup(goes_on.set)
        self.meanwhile = lambda: (begun.set(), goes_on.wait(WAIT))
        self.asked(0, 60)
        build = Doing(self.downloads.build, self.stop)
        self.assertTrue(begun.wait(WAIT))
        with mock.patch.object(downloads, "LET_GO_SECONDS", 0.2):
            self.assertEqual(self.delete(T0 + 10, T0 + 20)["unfinished"], 1)
        goes_on.set()
        self.assertTrue(build.ended())
        self.assertEqual((list(self.states().values()), self.there()), (["removing"], []))
        self.another().finish()
        self.assertEqual(self.states(), {})


if __name__ == "__main__":
    unittest.main()
