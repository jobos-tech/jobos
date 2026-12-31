"""The copy of a recording that is made for a browser to play: where it lies, which copies a server
that starts removes, and how a deletion waits for one that is being made or sent."""

import http.client
import json
import os
import shutil
import stat
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from jobos import files, paths, ring
from jobos.server import deletion, play, run
from tests.care_records_case import P, T0, WAIT, Case, Doing


class CopyCase(Case):
    """A server that was told where to make its copies, with a function in the place of ffmpeg."""

    def setUp(self):
        super().setUp()
        # What `play` was told and what it has in use is this test's alone.
        for known, value in (("_where", None), ("_files", set())):
            patch = mock.patch.object(play, known, value)
            patch.start()
            self.addCleanup(patch.stop)
        play.begin(self.state)
        self.copies = self.state / "play"
        self.client = self.paired()

    def copied(self, at: int, job: str = "acme", meanwhile=lambda: None) -> Path:
        """Have the recording of a moment made to be played, and `meanwhile` done while ffmpeg is at
        work. The copy, which is in use until `play.remove` is called for it."""
        def ffmpeg(command, gone):
            Path(command[-1]).write_bytes(b"a recording")
            meanwhile()
            return 0

        with mock.patch.object(play, "run", ffmpeg), \
                mock.patch.object(play, "length", return_value=299.0):
            return play.recording(self.store, self.archive, job, at).path

    def written(self, *paths: Path) -> list[Path]:
        """These files, with something in each."""
        for path in paths:
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(b"a recording")
        return list(paths)

    def there(self, *paths: Path) -> list[str]:
        """The names of those of these files that are there."""
        return [path.name for path in paths if path.exists()]

    def refused(self, *paths: Path):
        """While this lasts, the system removes none of these files, as Windows removes none that a
        program has open."""
        real = files.remove

        def remove(path):
            if Path(path) in paths:
                raise PermissionError(13, "another program has it open", str(path))
            return real(path)

        return mock.patch.object(files, "remove", remove)

    def unseen(self, *directories: Path):
        """While this lasts, the system does not say what lies in these directories."""
        real = os.listdir

        def listdir(path="."):
            if Path(path) in directories:
                raise PermissionError(13, "the look is refused", str(path))
            return real(path)

        return mock.patch.object(os, "listdir", listdir)

    def state_of_it(self) -> tuple[str, list[str]]:
        """Where the newest deletion stands, and the kinds of work that it has left."""
        made = deletion.listed(self.store, "acme")[0]
        return made["state"], [line["kind"] for line in made["left"]]


class WhereACopyIsMade(CopyCase):
    def test_in_a_directory_of_the_server_and_in_no_other(self):
        """The name says of which job and of which recording it is, so that a deletion finds it."""
        self.deliver(self.client, T0, T0 + 299)
        copy = self.copied(T0 + 2)
        self.assertEqual(copy.parent, self.copies)
        self.assertRegex(copy.name, rf"^jobos-play-acme-{T0}-[^-]+\.mp4$")
        self.assertEqual(list(self.temp.iterdir()), [])

    @unittest.skipUnless(os.name == "posix", "on Windows the state directory is closed to others "
                                             "by the account's own directory, and not by a mode")
    def test_nobody_but_the_account_can_look_into_that_directory(self):
        self.deliver(self.client, T0, T0 + 299)
        copy = self.copied(T0 + 2)
        self.assertEqual([stat.S_IMODE(path.stat().st_mode) for path in (copy.parent, copy)],
                         [0o700, 0o600])

    def test_also_after_somebody_removed_the_directory_while_the_server_ran(self):
        self.deliver(self.client, T0, T0 + 299)
        play.remove(self.copied(T0 + 2))
        shutil.rmtree(self.copies)
        self.assertEqual(self.copied(T0 + 2).parent, self.copies)


class WhatAServerThatStartsRemoves(CopyCase):
    def setUp(self):
        super().setUp()
        self.deliver(self.client, T0, T0 + 299)
        # A server that was killed left the one, a server of an earlier JobOS the other two, of
        # which the oldest does not say of what it was made.
        self.own = self.copied(T0 + 2)
        self.old = self.written(self.temp / f"jobos-play-{T0}-a1b2c3d4.mp4",
                                self.temp / "jobos-play-e5f6a7b8.mp4")

    def test_every_copy_goes_though_no_deletion_names_it(self):
        more = self.written(self.copies / f"jobos-play-globex-{T0 + 40 * P}-a1b2c3d4.mp4",
                            self.copies / "half of something")
        play.begin(self.state)
        self.assertEqual(self.there(self.own, *more, *self.old), [])
        self.assertEqual(self.store.deletions(), [])

    def test_nothing_else_goes_from_the_temporary_directory(self):
        others = self.written(*(self.temp / name for name in (
            "holiday.mp4", "jobos-play-notes.txt", f"my-jobos-play-{T0}-a1b2c3d4.mp4")))
        play.begin(self.state)
        self.assertEqual(self.there(*others), [path.name for path in others])

    @unittest.skipUnless(os.name == "posix", "Windows gives each account a directory of its own")
    def test_what_another_account_has_in_the_temporary_directory_stays(self):
        with mock.patch.object(os, "getuid", return_value=os.getuid() + 1):
            play.begin(self.state)
        self.assertEqual(self.there(self.own, *self.old), [path.name for path in self.old])

    def test_it_starts_where_one_of_them_cannot_be_removed_and_the_others_go(self):
        every = [self.own, *self.old]
        for stays in every:
            with self.subTest(stays=stays.name):
                self.written(*every)
                with self.refused(stays), self.assertLogs("jobos.server", "WARNING") as logged:
                    play.begin(self.state)
                self.assertEqual(self.there(*every), [stays.name])
                self.assertEqual(len(logged.output), 1)
                self.assertIn(str(stays), logged.output[0])
                play.begin(self.state)
                self.assertEqual(self.there(*every), [], "the next start takes it")

    def test_it_starts_where_its_directory_cannot_be_looked_into(self):
        with self.unseen(self.copies), self.assertLogs("jobos.server", "WARNING") as logged:
            play.begin(self.state)
        self.assertIn(str(self.copies), logged.output[0])
        self.assertEqual(self.there(self.own, *self.old), [self.own.name])

    def test_it_starts_where_the_system_has_no_temporary_directory(self):
        none = FileNotFoundError(2, "no usable temporary directory")
        with mock.patch.object(tempfile, "gettempdir", side_effect=none):
            play.begin(self.state)
        self.assertFalse(self.own.exists())

    def test_a_server_that_starts_for_the_first_time_has_nothing_to_say(self):
        with self.assertNoLogs("jobos.server"):
            play.begin(self.tmp / "another state")


class ADeletion(CopyCase):
    """What a deletion says of the copies of the recordings that it removes."""

    def test_one_that_is_being_sent_keeps_the_deletion_until_it_was_sent(self):
        self.deliver(self.client, T0, T0 + 299)
        copy = self.copied(T0 + 2)
        self.assertEqual(self.delete(T0 + 10, T0 + 20)["unfinished"], 1)
        self.assertEqual((self.state_of_it(), copy.exists()), (("started", ["pictures"]), True))
        self.deletions.finish()
        self.assertEqual((self.state_of_it(), copy.exists()), (("started", ["pictures"]), True),
                         "it is still being sent")
        play.remove(copy)       # as whoever sent it does
        self.deletions.finish()
        self.assertEqual(self.state_of_it(), ("done", []))

    def test_one_that_is_being_made_when_the_deletion_comes_keeps_it_as_well(self):
        self.deliver(self.client, T0, T0 + 299)
        answers = []
        copy = self.copied(T0 + 2, meanwhile=lambda: answers.append(
            self.delete(T0 + 10, T0 + 20)["unfinished"]))
        self.assertEqual((answers, copy.exists()), ([1], True), "nobody ends the making")
        play.remove(copy)
        self.deletions.finish()
        self.assertEqual(self.state_of_it(), ("done", []))

    def test_one_that_a_server_which_was_killed_was_sending_is_gone_with_the_next_start(self):
        self.deliver(self.client, T0, T0 + 299)
        copy = self.copied(T0 + 2)
        self.delete(T0 + 10, T0 + 20)
        with mock.patch.object(play, "_files", set()):      # another process knows of none
            play.begin(self.state)
            self.assertFalse(copy.exists())
            self.another().finish()
        self.assertEqual(self.state_of_it(), ("done", []))

    def test_one_of_another_stretch_or_of_another_job_keeps_nothing(self):
        self.store.add_job("acme-2", "Acme Two Ltd")
        other = self.paired("desktop", job="acme-2")
        self.deliver(self.client, T0, T0 + 299)
        self.deliver(self.client, T0 + 2 * P, T0 + 2 * P + 299)
        self.deliver(other, T0, T0 + 299)
        used = [self.copied(T0 + 2 * P + 2), self.copied(T0 + 2, "acme-2")]
        self.assertEqual(self.delete(T0 + 10, T0 + 20)["unfinished"], 0)
        self.assertEqual(self.state_of_it(), ("done", []))
        self.assertEqual(self.there(*used), [path.name for path in used])

    def test_the_copy_of_a_picture_that_stays_can_hold_sound_that_goes(self):
        """The two are named a second apart, and the picture can have ended before the stretch."""
        self.deliver(self.client, T0 + 1, T0 + 299, ring.AUDIO)
        self.deliver(self.client, T0, T0 + 5)
        with mock.patch.object(play, "_streams", return_value=[0, 0]):
            copy = self.copied(T0 + 2)
        self.assertEqual(self.delete(T0 + 10, T0 + 20)["unfinished"], 1)
        self.assertEqual(self.names(self.client), [ring.segment_name(ring.VIDEO, T0)])
        play.remove(copy)
        self.deletions.finish()
        self.assertEqual(self.state_of_it(), ("done", []))

    def test_one_that_could_not_be_removed_when_it_was_sent_is_taken_by_the_deletion(self):
        """It is in use no longer, whatever became of its removal."""
        self.deliver(self.client, T0, T0 + 299)
        copy = self.copied(T0 + 2)
        with self.refused(copy):
            with self.assertRaises(PermissionError):
                play.remove(copy)
            self.assertEqual(self.delete(T0 + 10, T0 + 20)["unfinished"], 1)
        self.assertTrue(copy.exists())
        self.deletions.finish()
        self.assertEqual((self.state_of_it(), copy.exists()), (("done", []), False))

    def test_one_that_a_server_could_not_remove_at_its_end_is_taken_by_the_next_start(self):
        self.deliver(self.client, T0, T0 + 299)
        copy = self.copied(T0 + 2)
        with self.refused(copy), self.assertLogs("jobos.server", "WARNING"):
            play.stop()
        self.assertEqual((copy.exists(), play._files), (True, set()))
        play.begin(self.state)
        self.assertFalse(copy.exists())

    def test_the_first_one_that_cannot_go_does_not_hide_the_second(self):
        """Each is asked for, and what can go goes."""
        self.deliver(self.client, T0, T0 + 299)
        three = [self.copied(T0 + 2) for _ in range(3)]
        for path in three:
            play._files.discard(path)
        three.sort()
        with self.refused(three[0]):
            self.assertFalse(play.left("acme", T0, T0 + 10))
        self.assertEqual(self.there(*three), [three[0].name])
        self.assertTrue(play.left("acme", T0, T0 + 10))
        self.assertEqual(self.there(*three), [])

    def test_a_directory_that_cannot_be_looked_into_keeps_the_deletion(self):
        self.deliver(self.client, T0, T0 + 299)
        with self.unseen(self.copies), self.assertLogs("jobos.server", "WARNING") as logged:
            self.assertEqual(self.delete(T0 + 10, T0 + 20)["unfinished"], 1)
        self.assertIn(str(self.copies), "\n".join(logged.output))
        self.deletions.finish()
        self.assertEqual(self.state_of_it(), ("done", []), "nothing was made there")

    def test_one_whose_making_begins_during_the_look_is_in_use(self):
        """Its request chose the recording before the deletion came."""
        self.deliver(self.client, T0, T0 + 299)
        real, made = os.listdir, []

        def listdir(path="."):
            if Path(path) == self.copies and not made:
                made.append(self.copied(T0 + 2))
            return real(path)

        with mock.patch.object(os, "listdir", listdir):
            self.assertFalse(play.left("acme", T0, T0 + 10))
        self.assertTrue(made[0].exists())

    def test_one_in_use_is_known_whatever_way_the_state_directory_is_written(self):
        """`JOBOS_HOME` can be given with `..` in it."""
        play.begin(self.state / ".." / self.state.name)
        self.deliver(self.client, T0, T0 + 299)
        copy = self.copied(T0 + 2)
        self.assertEqual((play.left("acme", T0, T0 + 10), copy.exists()), (False, True))


class AServerThatStarts(CopyCase):
    def setUp(self):
        super().setUp()
        patch = mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.tmp)})
        patch.start()
        self.addCleanup(patch.stop)
        self.dirs = paths.prepare(paths.dirs())

    def test_it_empties_its_directory_before_it_goes_on_with_a_deletion_and_answers(self):
        """The server before it was killed while it sent a copy that a deletion waited for."""
        self.deliver(self.client, T0, T0 + 299)
        self.deliver(self.client, T0 + 2 * P, T0 + 2 * P + 299)
        copy = self.copied(T0 + 2)
        [old] = self.written(self.temp / f"jobos-play-{T0}-a1b2c3d4.mp4")
        self.assertEqual(self.delete(T0 + 10, T0 + 20)["unfinished"], 1)
        self.store.close()
        found, made, others = [], [], set(threading.enumerate())
        real = deletion.Deletions.finish

        def finish(deletions, stop=None):
            """What is there when the server goes on with its deletions, and how many threads of it
            run beside the one that starts it: that which answers is not among them."""
            found.append((self.there(copy, old),
                          len(set(threading.enumerate()) - others - {threading.current_thread()})))
            return real(deletions, stop)

        def ffmpeg(command, gone):
            made.append(Path(command[-1]))
            made[0].write_bytes(b"a recording")
            return 0

        stop, ready = threading.Event(), threading.Event()
        with mock.patch.object(play, "_files", set()), mock.patch.object(play, "_where", None), \
                mock.patch.object(deletion.Deletions, "finish", finish), \
                mock.patch.object(play, "run", ffmpeg), \
                mock.patch.object(play, "length", return_value=299.0):
            server = Doing(run.serve, self.dirs, "127.0.0.1:0", stop=stop, ready=ready)
            self.addCleanup(server.ended)
            self.addCleanup(stop.set)
            self.assertTrue(ready.wait(WAIT), server.error)
            self.assertEqual(found, [([], 0)])
            self.port = json.loads((self.state / "server.json").read_text())["port"]
            token = run.owner_token(self.dirs)
            status, answer = self.ask("GET", "/v1/owner/jobs/acme/deletions", token)
            self.assertEqual((status, [one["state"] for one in answer["deletions"]]),
                             (200, ["done"]))
            # Nobody who asks for a recording says where it is to be made.
            self.played(token)
            stop.set()
            self.assertTrue(server.ended())
        self.assertIsNone(server.error)
        self.assertEqual([path.parent for path in made], [self.copies])

    def played(self, token: str) -> None:
        """Ask the listener for a recording, and take the whole of it."""
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=WAIT)
        self.addCleanup(connection.close)
        connection.request("GET", f"/v1/owner/jobs/acme/play?at={T0 + 2 * P + 2}",
                           headers={"Authorization": "Bearer " + token})
        response = connection.getresponse()
        self.assertEqual((response.status, response.read()), (200, b"a recording"))


if __name__ == "__main__":
    unittest.main()
