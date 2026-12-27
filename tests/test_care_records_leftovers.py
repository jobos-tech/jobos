"""What was made of the recordings outside of the archive: the pictures that an agent looked at, the
picture that the setup showed, and what was made to be played."""

import os
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from jobos import files, setup
from jobos.hermes_plugin import tools
from jobos.server import play
from tests.care_records_case import P, T0, Case


class LeftoverCase(Case):
    def setUp(self):
        super().setUp()
        self.client = self.paired()
        # Where a server makes what is to be played, as `play.begin` tells it.
        self.play = self.state / "play"
        self.play.mkdir()
        patch = mock.patch.object(play, "_where", self.play)
        patch.start()
        self.addCleanup(patch.stop)

    def there(self, *paths) -> list[str]:
        """The names of those of these files that are there."""
        return [path.name for path in paths if path.exists()]


class PicturesOfTheAgent(LeftoverCase):
    """The plugin of the agent writes them, and the server removes them where the agent runs
    under its account."""

    def looked(self, at: int, client: str | None = None, job: str = "acme") -> Path:
        return tools._keep(b"a picture", job, at, client)

    def test_those_of_a_moment_that_was_deleted_go_whatever_computer_they_are_named_after(self):
        self.deliver(self.client, T0, T0 + 299)
        gone = [self.looked(T0 + 100), self.looked(T0 + 299, self.client.id),
                self.looked(T0, "c_0123456789ab")]
        kept = [self.looked(T0 + 300), self.looked(T0 + 100, job="globex")]
        self.assertEqual(self.delete(T0 + 10, T0 + 20)["unfinished"], 0)
        self.assertEqual(self.there(*gone, *kept), [path.name for path in kept])

    def test_one_that_was_asked_for_ten_seconds_before_the_recording_began_goes(self):
        """The picture of such a moment is the first one of the recording that follows."""
        self.deliver(self.client, T0, T0 + 299)
        before, longer = self.looked(T0 - 10), self.looked(T0 - 11)
        self.delete(T0 + 10, T0 + 20)
        self.assertEqual(self.there(before, longer), [longer.name])

    def test_a_recording_without_a_known_end_may_have_gone_on_for_ten_seconds(self):
        self.deliver(self.client, T0)
        last, later = self.looked(T0 + P + 10), self.looked(T0 + P + 11)
        self.delete(T0 + 10, T0 + 20)
        self.assertEqual(self.there(last, later), [later.name])

    def test_what_a_write_that_was_cut_off_left_goes_whatever_its_moment(self):
        self.deliver(self.client, T0, T0 + 299)
        half = self.looked(T0).with_name(f"screen-{T0 + 40 * P}.123.tmp")
        half.write_bytes(b"half a picture")
        os.utime(half, (self.now - 3600,) * 2)      # no tool is writing it any more
        self.delete(T0 + 10, T0 + 20)
        self.assertEqual(self.there(half), [])

    def test_a_file_of_another_name_stays(self):
        self.deliver(self.client, T0, T0 + 299)
        where = self.looked(T0).parent
        others = [where / name for name in (f"{T0}.jpg", f"screen-{T0}.png", "screen-now.jpg",
                                            f"a person's-{T0}.jpg", f"screen-{T0}.jpg.txt")]
        for path in others:
            path.write_text("a person's own")
        self.delete(T0 + 10, T0 + 20)
        self.assertEqual(self.there(*others), [path.name for path in others])

    def test_nothing_goes_where_no_recording_did(self):
        picture = self.looked(T0 + 15)
        self.delete(T0 + 10, T0 + 20)
        self.assertEqual(self.there(picture), [picture.name])

    @unittest.skipUnless(os.name == "posix", "Windows gives each account a directory of its own")
    def test_nothing_is_removed_from_a_directory_that_is_not_this_accounts(self):
        self.deliver(self.client, T0, T0 + 299)
        picture = self.looked(T0 + 15)
        with mock.patch.object(os, "getuid", return_value=os.getuid() + 1):
            self.assertEqual(self.delete(T0 + 10, T0 + 20)["unfinished"], 0)
        self.assertEqual(self.there(picture), [picture.name])

    @unittest.skipUnless(os.name == "posix", "a link of this kind needs rights on Windows")
    def test_nothing_is_removed_through_a_link(self):
        """Another account can make one first, in a directory that everybody writes to."""
        elsewhere, top = self.tmp / "elsewhere", tools.pictures_dir()
        (elsewhere / "acme").mkdir(parents=True)
        for link, target, start in ((top, elsewhere, T0),
                                    (top / "acme", elsewhere / "acme", T0 + P)):
            with self.subTest(link=link.name):
                victim = elsewhere / "acme" / f"holiday-{start + 15}.jpg"
                victim.write_text("a person's own")
                link.parent.mkdir(exist_ok=True)
                link.symlink_to(target, target_is_directory=True)
                self.deliver(self.client, start, start + 299)
                self.assertEqual(self.delete(start + 10, start + 20)["unfinished"], 0)
                self.assertTrue(victim.exists())
                link.unlink()


class ThePictureOfTheSetup(LeftoverCase):
    def picture(self, moment: int, job: str = "acme") -> Path:
        """The picture as `Setup.first` names it, after the start of the first recording."""
        path = self.state / f"{job}-{setup._shown(moment, '%Y%m%dT%H%M%S')}.jpg"
        path.write_bytes(b"a picture")
        return path

    def test_the_one_of_a_removed_recording_goes_and_every_other_stays(self):
        self.deliver(self.client, T0 + 7, T0 + 299)
        gone = self.picture(T0 + 7)
        kept = [self.picture(T0 + 6), self.picture(T0 + 300), self.picture(T0 + 7, "acme-ltd"),
                self.state / "acme-20261399T000000.jpg", self.state / "acme-screen.jpg"]
        for path in kept[-2:]:
            path.write_bytes(b"no such picture")
        self.delete(T0 + 10, T0 + 20)
        self.assertEqual(self.there(gone, *kept), [path.name for path in kept])

    def test_an_hour_that_the_clock_showed_twice(self):
        """The name does not say which of the two was meant, so the picture goes for either."""
        picture = self.picture(T0)
        self.deliver(self.client, T0 + 3600, T0 + 3600 + 299)
        with mock.patch("jobos.server.deletion.datetime", Twice):
            self.delete(T0 + 3610, T0 + 3620)
        self.assertEqual(self.there(picture), [])


class Twice(datetime):
    """What a clock shows that was set back by an hour: every moment a second time."""

    def timestamp(self) -> float:
        return super().timestamp() + 3600 * self.fold


class MadeToBePlayed(LeftoverCase):
    def left(self, start: int | str) -> Path:
        """A file that nobody uses, as one that could not be removed when it was sent."""
        path = self.play / f"jobos-play-acme-{start}-a1b2c3d4.mp4"
        path.write_bytes(b"a recording")
        return path

    def test_what_nobody_uses_any_more_goes_with_its_recording(self):
        self.deliver(self.client, T0, T0 + 299)
        gone, kept = self.left(T0), [self.left(T0 + 2 * P), self.left(T0 - 2 * P)]
        other = self.play / "jobos-play-a1b2c3d4.mp4"       # it does not say of what it was made
        other.write_bytes(b"a recording")
        self.assertEqual(self.delete(T0 + 10, T0 + 20)["unfinished"], 0)
        self.assertEqual(self.there(gone, *kept, other), [path.name for path in (*kept, other)])

    def test_a_picture_recording_that_stays_can_have_been_played_with_sound_that_goes(self):
        """The two are named a second apart, and either can have ended before the stretch."""
        self.deliver(self.client, T0 + 1, T0 + 299, "a")
        self.deliver(self.client, T0, T0 + 5)
        made = self.left(T0)
        self.delete(T0 + 10, T0 + 20)
        self.assertEqual(self.there(made), [])

    def test_one_that_is_being_sent_stays_and_the_deletion_with_it(self):
        self.deliver(self.client, T0, T0 + 299)
        sent = self.left(T0)
        with mock.patch.object(play, "_files", {sent}):
            self.assertEqual(self.delete(T0 + 10, T0 + 20)["unfinished"], 1)
        self.assertEqual(self.there(sent), [sent.name])

    def test_a_file_is_named_after_the_start_of_its_recording_and_known_from_the_first(self):
        name = self.deliver(self.client, T0, T0 + 299)
        made = []

        def ffmpeg(command, gone):
            made.append(Path(command[-1]))
            self.assertIn(made[0], play._files)
            made[0].write_bytes(b"a recording")
            return 0

        with mock.patch.object(play, "run", ffmpeg), \
                mock.patch.object(play, "length", return_value=299.0):
            answer = play.recording(self.store, self.archive, "acme", T0 + 2)
        self.addCleanup(play.remove, answer.path)
        self.assertEqual(answer.path, made[0], name)
        self.assertRegex(made[0].name, rf"^jobos-play-acme-{T0}-.+\.mp4$")
        self.assertEqual(made[0].parent, self.play)
        self.delete(T0 + 10, T0 + 20)
        self.assertTrue(made[0].exists(), "it is still being sent")


class NotRemoved(LeftoverCase):
    """One that cannot be removed now is tried again as everything else is."""

    def test_the_deletion_is_not_done_before_the_last_of_them_is_gone(self):
        real = files.remove
        for number in range(3):
            with self.subTest(number=number):
                start = T0 + 2 * P * number
                self.deliver(self.client, start, start + 299)
                three = [self.state / f"acme-{setup._shown(start, '%Y%m%dT%H%M%S')}.jpg",
                         self.play / f"jobos-play-acme-{start}-a1b2.mp4",
                         tools._keep(b"a picture", "acme", start + 5, None)]
                for path in three[:2]:
                    path.write_bytes(b"left there")
                stays = three[number]

                def remove(path):
                    if Path(path) == stays:
                        raise PermissionError("another program has it open")
                    real(path)

                with mock.patch.object(files, "remove", remove):
                    self.assertEqual(self.delete(start + 10, start + 20)["unfinished"], 1)
                self.assertEqual(self.there(*three), [stays.name])
                self.assertEqual(self.store.deletions()[0]["state"], "started")
                self.another().finish()
                self.assertEqual(self.there(*three), [])
                self.assertEqual(self.store.deletions()[0]["state"], "done")


if __name__ == "__main__":
    unittest.main()
