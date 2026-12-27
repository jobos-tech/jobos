"""The pictures outside of the archive, as a deletion looks for them: what a write of setup's
picture that was cut off left, a look that fails, and a picture that a tool of the agent is
writing."""

import errno
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos import files, setup
from jobos.hermes_plugin import tools
from jobos.server import deletion
from tests.care_records_case import P, T0, Case

DONE, WAITS = ("done", []), ("started", ["pictures"])
"""Where a deletion stands, and the kinds of work that are left of it."""


class Crash(BaseException):
    """Stands for the end of a program at the place where it is raised."""


class PictureCase(Case):
    """A computer whose recordings lie so far apart that a deletion of one reaches no other."""

    def setUp(self):
        super().setUp()
        self.client = self.paired()
        self.starts = iter(range(T0 + 7, self.now, 2 * P))

    def recorded(self) -> int:
        """Have one more recording delivered. The moment at which it began."""
        start = next(self.starts)
        self.deliver(self.client, start, start + 292)
        return start

    def deleted(self, start: int) -> tuple[str, list[str]]:
        """Have the recording deleted that began then. Where the deletion stands, and what is left
        of it."""
        self.delete(start + 3, start + 13)
        return self.stands()

    def goes_on(self) -> tuple[str, list[str]]:
        """What the server does every hour with a deletion that is not done."""
        self.deletions.finish()
        return self.stands()

    def stands(self) -> tuple[str, list[str]]:
        made = deletion.listed(self.store, "acme")[0]
        return made["state"], [line["kind"] for line in made["left"]]

    def there(self, *paths: Path) -> list[str]:
        """The names of those of these files that are there."""
        return [path.name for path in paths if path.exists()]

    def of_the_agent(self, moment: int) -> Path:
        """A picture of a moment that the agent looked at, as its tool writes it."""
        return tools._keep(b"a picture", "acme", moment, None)

    def of_the_setup(self, moment: int, job: str = "acme") -> Path:
        """The picture of a first recording that began then, as `Setup.first` writes it."""
        path = self.state / f"{job}-{setup._shown(moment, '%Y%m%dT%H%M%S')}.jpg"
        files.write_atomic(path, b"a picture", private=True)
        return path

    def cut_off(self, directory: Path, write, *given) -> Path:
        """What stays in `directory` where a program ends before the file that it writes has its
        name."""
        before = set(directory.glob("*"))
        with mock.patch.object(os, "replace", side_effect=Crash), mock.patch.object(os, "unlink"), \
                self.assertRaises(Crash):
            write(*given)
        [left] = set(directory.glob("*")) - before
        return left

    def answers(self, error: OSError, path: Path, *functions: str):
        """While this lasts, each of these functions of the system answers with this error where
        it is asked about this path."""
        def instead(real):
            def call(asked=".", *given, **named):
                if not isinstance(asked, int) and Path(asked) == path:
                    raise error
                return real(asked, *given, **named)
            return call

        return mock.patch.multiple(os, **{name: instead(getattr(os, name)) for name in functions})


class ThePictureOfTheSetup(PictureCase):
    def half(self, moment: int, job: str = "acme") -> Path:
        """What is left where `jobos setup` ends while it writes the picture."""
        return self.cut_off(self.state, self.of_the_setup, moment, job)

    def test_what_a_write_that_was_cut_off_left_goes_by_the_moment_in_its_name(self):
        start = self.recorded()
        gone = [self.half(start), self.half(start), self.of_the_setup(start),
                self.half(start + 292)]
        kept = [self.half(start - 1), self.half(start + 293), self.half(start, "acme-ltd")]
        self.assertEqual(self.deleted(start), DONE)
        self.assertEqual(self.there(*gone, *kept), [path.name for path in kept])

    def test_a_file_that_is_named_in_another_way_stays(self):
        start = self.recorded()
        whole = self.of_the_setup(start).name
        others = [self.state / name for name in (
            f"{whole}.bak", f"{whole}.tmp", f"{whole}.a1b2c3d4.tmp.txt", f"old {whole}",
            f"{whole.removesuffix('.jpg')}.small.jpg", "acme-20261399T000000.jpg.a1b2c3d4.tmp",
            "acme-screen.jpg.a1b2c3d4.tmp")]
        for path in others:
            path.write_bytes(b"a person's own")
        self.assertEqual(self.deleted(start), DONE)
        self.assertEqual(self.there(*others), [path.name for path in others])

    def test_one_that_cannot_be_removed_keeps_the_deletion(self):
        start = self.recorded()
        half, real = self.half(start), files.remove

        def remove(path):
            if Path(path) == half:
                raise PermissionError(errno.EACCES, "another program has it open", str(path))
            return real(path)

        with mock.patch.object(files, "remove", remove):
            self.assertEqual(self.deleted(start), WAITS)
        self.assertEqual((self.goes_on(), self.there(half)), (DONE, []))


class TheLook(PictureCase):
    """The directories in which pictures lie, and what the system says of them."""

    LIST = ("listdir", "scandir")
    """What lists a directory."""

    def looks(self) -> list[tuple[str, Path, tuple[str, ...]]]:
        """What the system is asked: a name for it, the directory, and with which functions. Whose
        a directory is, is asked where the temporary directory is everybody's."""
        top = tools.pictures_dir()
        whose = [("whose the agent's is", top, ("lstat",)),
                 ("whose the job's is", top / "acme", ("lstat",))]
        return [*(whose if os.name == "posix" else []),
                ("what is in the job's", top / "acme", self.LIST),
                ("what is in the state directory", self.state, self.LIST)]

    def test_a_directory_that_is_not_there_or_is_none_holds_nothing(self):
        for what, directory, functions in self.looks():
            for number in (errno.ENOENT, errno.ENOTDIR):
                with self.subTest(look=what, error=errno.errorcode[number]):
                    start = self.recorded()
                    error = OSError(number, os.strerror(number), str(directory))
                    with self.answers(error, directory, *functions), \
                            self.assertNoLogs("jobos.server", "WARNING"):
                        self.assertEqual(self.deleted(start), DONE)

    def test_a_look_that_is_refused_or_that_the_disk_fails_keeps_the_deletion(self):
        """What can go goes all the same, and the rest with a look that succeeds."""
        for what, directory, functions in self.looks():
            for number in (errno.EACCES, errno.EPERM, errno.EIO):
                with self.subTest(look=what, error=errno.errorcode[number]):
                    start = self.recorded()
                    agents, setups = self.of_the_agent(start + 8), self.of_the_setup(start)
                    unseen, seen = ((setups, agents) if directory == self.state
                                    else (agents, setups))
                    error = OSError(number, os.strerror(number), str(directory))
                    with self.answers(error, directory, *functions), \
                            self.assertLogs("jobos.server", "WARNING") as logged:
                        self.assertEqual(self.deleted(start), WAITS)
                    self.assertIn(str(error), logged.output[0])
                    self.assertEqual(self.there(unseen, seen), [unseen.name])
                    self.assertEqual((self.goes_on(), self.there(unseen)), (DONE, []))

    def test_a_system_that_names_no_temporary_directory_keeps_the_deletion(self):
        """It names none either where every disk is full, and the pictures can be there."""
        start = self.recorded()
        agents, setups = self.of_the_agent(start + 8), self.of_the_setup(start)
        none = FileNotFoundError(errno.ENOENT, "no usable temporary directory")
        with mock.patch.object(tempfile, "gettempdir", side_effect=none), \
                self.assertLogs("jobos.server", "WARNING") as logged:
            self.assertEqual(self.deleted(start), WAITS)
        self.assertIn(str(none), logged.output[0])
        self.assertEqual(self.there(agents, setups), [agents.name])
        self.assertEqual((self.goes_on(), self.there(agents)), (DONE, []))

    def test_a_file_in_the_place_of_a_directory_holds_nothing(self):
        top = tools.pictures_dir()
        for place in (top, top / "acme"):
            with self.subTest(place=place.name):
                start = self.recorded()
                place.parent.mkdir(exist_ok=True)
                place.write_bytes(b"a file of this name")
                self.assertEqual(self.deleted(start), DONE)
                self.assertEqual(self.there(place), [place.name])
                place.unlink()

    @unittest.skipUnless(os.name == "posix", "Windows gives each account a directory of its own")
    def test_what_another_account_has_closed_to_this_one_keeps_nothing(self):
        """The temporary directory is everybody's, and that account has an agent as well."""
        start = self.recorded()
        where = self.of_the_agent(start + 8).parent
        closed = PermissionError(errno.EACCES, os.strerror(errno.EACCES), str(where))
        with mock.patch.object(os, "getuid", return_value=os.getuid() + 1), \
                self.answers(closed, where, "lstat", *self.LIST), \
                self.assertNoLogs("jobos.server", "WARNING"):
            self.assertEqual(self.deleted(start), DONE)


class APictureThatIsBeingWritten(PictureCase):
    """The tool of an agent writes into `NAME.PID.tmp` and then gives the file its name."""

    def writing(self, ago: float, moment: int) -> Path:
        """What a tool has of a picture to which it last wrote so many seconds ago."""
        half = self.cut_off(tools.pictures_dir() / "acme", self.of_the_agent, moment)
        os.utime(half, (self.now - ago,) * 2)
        return half

    def test_it_is_left_to_its_tool_and_the_next_look_takes_the_picture(self):
        start = self.recorded()
        half = self.writing(10, start + 8)
        others = [self.of_the_agent(start + 9), self.of_the_setup(start)]
        self.assertEqual((self.deleted(start), self.there(half, *others)), (WAITS, [half.name]))
        whole = half.with_name(f"screen-{start + 8}.jpg")
        half.rename(whole)      # as the tool does
        self.assertEqual((self.goes_on(), self.there(half, whole)), (DONE, []))

    def test_one_whose_tool_has_ended_goes_once_it_is_older_than_a_minute(self):
        start = self.recorded()
        half = self.writing(10, start + 8)
        self.assertEqual(self.deleted(start), WAITS)
        self.now += 50
        self.assertEqual((self.goes_on(), self.there(half)), (WAITS, [half.name]), "60 seconds")
        self.now += 1
        self.assertEqual((self.goes_on(), self.there(half)), (DONE, []), "61 seconds")

    def test_one_of_61_seconds_goes_at_once_whatever_its_moment(self):
        start = self.recorded()
        halves = [self.writing(61, start + 8), self.writing(61, start + 40 * P)]
        self.assertEqual((self.deleted(start), self.there(*halves)), (DONE, []))

    def test_one_that_gets_its_name_during_the_look_keeps_the_deletion(self):
        """The list of the directory has the file under the name that it had before."""
        start = self.recorded()
        half, real = self.writing(61, start + 8), os.lstat
        whole = half.with_name(f"screen-{start + 8}.jpg")

        def lstat(path, *given, **named):
            if Path(path) == half and half.exists():
                half.rename(whole)
            return real(path, *given, **named)

        with mock.patch.object(os, "lstat", lstat):
            self.assertEqual((self.deleted(start), self.there(whole)), (WAITS, [whole.name]))
        self.assertEqual((self.goes_on(), self.there(whole)), (DONE, []))

    def test_one_whose_age_the_system_does_not_say_keeps_the_deletion_and_no_other_picture(self):
        start = self.recorded()
        half, other = self.writing(61, start + 8), self.of_the_agent(start + 9)
        with self.answers(OSError(errno.EIO, os.strerror(errno.EIO), str(half)), half, "lstat"):
            self.assertEqual((self.deleted(start), self.there(half, other)), (WAITS, [half.name]))
        self.assertEqual((self.goes_on(), self.there(half)), (DONE, []))


if __name__ == "__main__":
    unittest.main()
