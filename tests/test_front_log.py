"""The log of the windows on the recorded computer: when a window gets a line, the files, and what
the judge of the pictures hands to the log.

`front_log_cases.json` has looks and the files that come of them, for every program that writes such
a log, in Python or not. A look is made ten times a second in it. Its times are seconds from
10:15:00 on 14 March 2026 in UTC. `touched` has the moments of the last key or mouse event, and
where it is missing the system says nothing of them. A line of such a case with a third entry has
since when nobody touched the computer. One without that says that somebody does.
"""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos import files
from jobos.client import front_log
from jobos.client.recorder import front

TABLE = json.loads(Path(__file__).with_name("front_log_cases.json").read_text("utf-8"))
TABLE["shown"] |= {
    "sent too long": ["a" * 299 + "bc", "d" * 301, "\u200b" + "\u00e9" * 4001],
    "kept of too long": ["a" * 299 + "b", "d" * 300, "\u00e9" * 4000]}
"""What is too long to be written into the table, where a case names it."""
START = 1773483300
MAIL, COUNT = (tuple(TABLE["shown"][one]) for one in ("mail", "count"))
VAULT = "vault.exe", "Secret Vault", "Bank and pension - Secret Vault"


def moment(seconds):
    """A time of the table. In tenths, so that the same times lie the same length apart."""
    return (START * 10 + round(seconds * 10)) / 10


def idle(seconds, touched):
    """For how many seconds nobody has touched the computer, by the moments at which somebody did.
    None where none of them has come yet: nobody knows it then."""
    last = max((one for one in touched if one <= seconds), default=None)
    return None if last is None else round(seconds - last, 1)


def lines(path):
    return [json.loads(line) for line in path.read_text("ascii").splitlines()]


def line(seconds, shown, *since):
    """What a file has for a window, or for none. `since` is since when nobody has touched the
    computer, None while somebody does, and is missing where the system does not say it."""
    since = {"untouched": None if one is None else moment(one) for one in since}
    if shown is None:
        return {"at": moment(seconds), **since}
    if shown == front_log.LEFT_OUT:
        return {"at": moment(seconds), "left_out": True, **since}
    app, name, title = shown
    return {"at": moment(seconds), "app": app, "name": name,
            **({} if title is None else {"title": title}), **since}


def wanted(case):
    """The files that come of a case: the name of each, when it was last written, and its lines."""
    shown = {**TABLE["shown"], "left out": front_log.LEFT_OUT, "nothing": None}
    tells = [None] * ("touched" in case)
    return [(f"w-20260314T{name}.jsonl", moment(last),
             [line(at, shown[what] and tuple(shown[what]), *since or tells)
              for at, what, *since in there])
            for name, last, there in case["files"]]


class Case(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name) / "state" / "front"
        self.log = front_log.Log(self.directory)

    def looks(self, first, until, shown, log=None, touched=()):
        """Ten looks a second from `first` up to `until`, each of which is written at once.
        `touched` are the moments at which somebody touches a key or the mouse."""
        for tenth in range(round(first * 10), round(until * 10)):
            (log or self.log).look(moment(tenth / 10), shown, idle(tenth / 10, touched))
            (log or self.log).write()

    def files(self):
        """What is in each file of the log, with the moment at which it was last written."""
        return [(path.name, round(path.stat().st_mtime, 3), lines(path))
                for path in sorted(self.directory.glob("w-*"))]


class TheCases(Case):
    def test_every_case_of_the_table_has_its_files(self):
        shown = {**TABLE["shown"], "left out": front_log.LEFT_OUT, "nothing": None}
        for case in TABLE["cases"]:
            with self.subTest(case["says"]), tempfile.TemporaryDirectory() as directory:
                self.directory = Path(directory)
                self.log = front_log.Log(directory)
                for first, until, what in case["looks"]:
                    if what == "unknown":
                        self.log.lost()
                    else:
                        one = shown[what]
                        self.looks(first, until, one and tuple(one),
                                   touched=case.get("touched", ()))
                self.assertEqual(self.files(), wanted(case))

    def test_no_two_cases_have_one_name(self):
        said = [case["says"] for case in TABLE["cases"]]
        self.assertEqual(len(set(said)), len(said))


class TheFiles(Case):
    def test_a_line_is_in_the_file_as_soon_as_its_window_has_stood_for_a_second(self):
        said = [(tenth, self.log.look(moment(tenth / 10), MAIL)) for tenth in range(12)]
        self.assertEqual([tenth for tenth, something in said if something], [10])
        self.assertFalse(self.directory.exists())       # no look waits for the disk
        self.log.write()
        self.assertEqual(self.files(), [("w-20260314T101500.jsonl", moment(1.1), [line(0, MAIL)])])

    def test_the_time_of_the_file_is_the_last_look_and_not_the_moment_of_the_writing(self):
        self.looks(0, 2, MAIL)
        self.log.write()        # a look hangs, and the thread that writes does not
        self.assertEqual(self.files()[0][1], moment(1.9))

    @unittest.skipUnless(os.name == "posix", "Windows closes the directory of the state instead")
    def test_no_other_account_can_read_it(self):
        self.enterContext(mock.patch.object(os, "umask"))
        before = os.umask(0)
        self.addCleanup(os.umask, before)
        self.looks(0, 2, MAIL)
        file, = self.directory.iterdir()
        self.assertEqual([path.stat().st_mode & 0o777 for path in (file, self.directory)],
                         [0o600, 0o700])

    def test_two_programs_that_begin_in_one_second_have_a_file_each(self):
        other = front_log.Log(self.directory)
        self.looks(0.2, 2, MAIL)
        self.looks(0.5, 3, COUNT, other)
        self.looks(2, 2.5, MAIL)
        self.assertEqual(self.files(), [
            ("w-20260314T101500.jsonl", moment(2.4), [line(0.2, MAIL)]),
            ("w-20260314T101501.jsonl", moment(2.9), [line(1, COUNT)])])

    def test_a_file_that_was_taken_away_does_not_come_back(self):
        """As by the deletion of what was recorded. What stays in front is noted from then on."""
        self.looks(0, 5, MAIL)
        self.looks(5, 7, COUNT)
        file, = self.directory.iterdir()
        file.unlink()
        self.looks(7, 9, COUNT)
        self.assertEqual(self.files(), [("w-20260314T101507.jsonl", moment(8.9),
                                         [line(7.1, COUNT)])])

    def test_a_full_disk_costs_no_line_and_leaves_none_half_written(self):
        self.looks(0, 3, MAIL)
        file, = self.directory.iterdir()
        for tenth in range(30, 45):
            self.log.look(moment(tenth / 10), COUNT)

        def takes_a_part(*given):
            with open(file, "ab") as out:
                out.write(b'{"at": 17734')
            raise OSError(28, "No space left on device")
        with mock.patch.object(self.log, "_put", takes_a_part), self.assertRaises(OSError):
            self.log.write()
        self.log.write()
        self.assertEqual(self.files(), [("w-20260314T101500.jsonl", moment(4.4),
                                         [line(0, MAIL), line(3, COUNT)])])

    def test_a_file_that_is_full_is_followed_by_another_one(self):
        self.enterContext(mock.patch.object(front_log, "FILE_BYTES", 150))
        self.looks(0, 2, MAIL)
        self.looks(2, 4, COUNT)
        self.looks(4, 6, MAIL)
        self.assertEqual([(name, there) for name, _, there in self.files()], [
            ("w-20260314T101500.jsonl", [line(0, MAIL), line(2, COUNT)]),
            ("w-20260314T101503.jsonl", [line(3.1, COUNT), line(4, MAIL)]),
            ("w-20260314T101505.jsonl", [line(5.1, MAIL)])])


class Untouched(Case):
    """The times in which nobody touches a key or the mouse, beside what the table has of them."""

    def test_the_line_is_there_to_be_written_as_soon_as_the_minute_is_over(self):
        said = [tenth for tenth in range(1000)
                if self.log.look(moment(tenth / 10), MAIL, (tenth - 850 * (tenth > 849)) / 10)]
        self.assertEqual(said, [10, 600, 850])

    def test_where_the_system_does_not_say_it_any_more_the_time_ends_with_that_look(self):
        for at in range(130):
            self.log.look(moment(at), MAIL, at if at < 90 else None)
        self.log.write()
        self.assertEqual(self.files()[0][2],
                         [line(0, MAIL, None), line(60, MAIL, 0), line(90, MAIL)])

    def test_each_line_says_whether_the_system_says_it(self):
        """The first look can have no answer yet. No line comes for that alone."""
        for at in range(20):
            self.log.look(moment(at), MAIL if at < 10 else COUNT, 0 if at > 5 else None)
        self.log.write()
        self.assertEqual(self.files()[0][2], [line(0, MAIL), line(10, COUNT, None)])

    def test_nothing_else_of_it_is_written(self):
        """It is a time and no more: not how often somebody touched the computer, nor when they
        did as long as they do."""
        self.looks(0, 300, MAIL, touched=[at / 4 for at in range(1200)])
        self.assertEqual(self.files(), [("w-20260314T101500.jsonl", moment(299.9),
                                         [line(0, MAIL, None)])])


class TheJudge(Case):
    """What the judge of the pictures hands to its log. The threads do nothing here."""

    def setUp(self):
        super().setUp()
        self.windows, self.passed, self.touched = [], 0.0, None
        self.list("vault.exe")
        self.enterContext(mock.patch.object(front.threading, "Thread"))
        self.enterContext(mock.patch.object(front.time, "time", lambda: moment(self.passed)))
        self.judge = front.Judge(self.look, [(0, 0, 640, 480)], self.directory,
                                 lambda: 1000 + self.passed, gone_seconds=0.5, idle=self.idle)

    def idle(self):
        """For how many seconds nobody has touched the computer."""
        if isinstance(self.touched, Exception):
            raise self.touched
        return None if self.touched is None else round(self.passed - self.touched, 1)

    def list(self, *apps, titles=(), **more):
        files.write_json(self.directory / "list.json",
                         {"apps": apps, "titles": titles, "keep_titles": True, **more})

    def look(self):
        if isinstance(self.windows, Exception):
            raise self.windows
        return self.windows

    @staticmethod
    def window(shown, ahead=True, box=(0, 0, 640, 480), solid=True):
        return front.Window(*shown, box, solid, ahead)

    def goes_on(self, seconds, *windows, fails=None, picture=True):
        """Ten looks a second at these windows. `picture` is whether one comes with each look."""
        self.windows = fails or list(windows)
        for _ in range(round(seconds * 10)):
            self.judge.see()
            if picture:
                self.judge.allows(1000 + self.passed)
            self.passed = round(self.passed + 0.1, 1)
            self.judge.log.write()

    def noted(self):
        return [one for _, _, there in self.files() for one in there]

    def test_a_change_of_the_window_makes_one_line_with_its_moment(self):
        self.goes_on(3, self.window(MAIL), self.window(COUNT, ahead=False))
        self.goes_on(3, self.window(COUNT), self.window(MAIL, ahead=False))
        self.assertEqual(self.noted(), [line(0, MAIL), line(3, COUNT)])

    def test_with_each_look_it_says_for_how_long_nobody_has_touched_the_computer(self):
        """Also while something is left out, and of that nothing else."""
        self.touched = 0
        self.goes_on(70, self.window(MAIL))
        self.goes_on(5, self.window(VAULT))
        self.touched = 74
        self.goes_on(5, self.window(VAULT))
        self.assertEqual(self.noted(), [line(0, MAIL, None), line(60, MAIL, 0),
                                        line(70, front_log.LEFT_OUT, 0),
                                        line(74, front_log.LEFT_OUT, None)])

    def test_a_system_that_does_not_say_it_costs_no_window(self):
        for touched in (None, OSError("nobody answers"), ValueError("no number")):
            with self.subTest(touched=touched):
                self.touched = touched
                self.goes_on(5, self.window(MAIL))
                self.goes_on(5, self.window(COUNT))
        self.assertEqual([one["title"] for one in self.noted()],
                         [shown[2] for _ in range(3) for shown in (MAIL, COUNT)])

    def test_a_window_that_was_in_front_for_less_than_a_second_makes_none(self):
        self.goes_on(3, self.window(MAIL))
        self.goes_on(0.9, self.window(COUNT))
        self.goes_on(3, self.window(MAIL))
        self.assertEqual(self.noted(), [line(0, MAIL)])

    def test_a_title_that_changes_every_second_makes_one_line(self):
        for second in range(9):
            self.goes_on(1, self.window((*MAIL[:2], f"0:0{second} - Player")))
        self.assertEqual(self.noted(), [line(0, (*MAIL[:2], "0:01 - Player"))])

    def test_nothing_of_a_window_of_the_list_is_in_the_file_but_that_something_was_left_out(self):
        self.goes_on(3, self.window(MAIL))
        self.goes_on(3, self.window(VAULT), self.window(MAIL, ahead=False))
        self.goes_on(3, self.window(MAIL), self.window(VAULT, ahead=False))
        written = b"".join(path.read_bytes() for path in self.directory.glob("w-*")).lower()
        for word in (*VAULT, "vault", "bank"):
            self.assertNotIn(word.lower().encode(), written)
        self.assertEqual(self.noted(), [line(0, MAIL), line(3, front_log.LEFT_OUT),
                                        line(6.5, MAIL)])

    def test_while_something_is_left_out_no_other_window_has_a_line_either(self):
        """The one of the list is beside the one in front."""
        beside = self.window(VAULT, ahead=False, box=(600, 0, 40, 40))
        self.goes_on(3, self.window(MAIL, box=(0, 0, 600, 480)), beside)
        self.goes_on(3, self.window(COUNT, box=(0, 0, 600, 480)), beside)
        self.assertEqual(self.noted(), [line(0, front_log.LEFT_OUT)])

    def test_the_window_in_front_is_of_the_list_and_in_no_picture(self):
        """As one that its program keeps out of every picture, or that lies beside the recorded
        screen. The recording goes on, and the log has nothing of the window all the same."""
        for case, listed in (("by its application", {}), ("by a word", {"titles": ["pension"]})):
            with self.subTest(case):
                self.list(*([] if listed else ["vault.exe"]), **listed)
                self.judge.read_list()
                self.goes_on(3, self.window(MAIL))
                self.goes_on(3, self.window(VAULT, box=(0, 0, 0, 0)), self.window(MAIL, False))
                self.assertTrue(self.judge.allows(1000 + self.passed))
                self.goes_on(3, self.window(MAIL))
                self.assertEqual([one.get("name") for one in self.noted()][-3:],
                                 ["Firefox", None, "Firefox"])
                self.assertNotIn("Vault", str(self.noted()))

    def test_a_window_with_two_names_is_of_the_list_by_either(self):
        """On X11 it has a row for each, of which one alone says that it is in front."""
        nowhere = (0, 0, 0, 0)
        self.goes_on(3, self.window(("vault.exe", *VAULT[1:]), False, nowhere),
                     self.window(("Vault-window", *VAULT[1:]), True, nowhere))
        self.assertEqual(self.noted(), [line(0, front_log.LEFT_OUT)])

    def test_the_line_says_left_out_until_a_picture_is_written_again(self):
        self.goes_on(2, self.window(VAULT))
        # The program that grabs the screen begins anew, and no picture has come from it so far.
        self.goes_on(3, self.window(MAIL), picture=False)
        self.assertEqual(self.noted(), [line(0, front_log.LEFT_OUT)])
        self.goes_on(3, self.window(MAIL))
        self.assertEqual(self.noted(), [line(0, front_log.LEFT_OUT), line(5.1, MAIL)])

    def test_where_the_look_fails_nothing_is_written_for_that_time(self):
        for apps in ((), ("vault.exe",)):
            with self.subTest(apps):
                for path in self.directory.glob("w-*"):
                    path.unlink()
                self.list(*apps)
                self.judge.read_list()
                self.judge.log.lost()
                begun = self.passed
                self.goes_on(3, self.window(MAIL))
                self.goes_on(3, fails=OSError(5, "the X server is gone"))
                self.goes_on(3, self.window(MAIL))
                (_, ended, first), (_, _, second) = self.files()
                self.assertEqual((ended, first), (moment(begun + 2.9), [line(begun, MAIL)]))
                self.assertEqual([one["app"] for one in second], ["firefox"])
                self.assertGreaterEqual(second[0]["at"], moment(begun + 6))

    def test_while_the_list_cannot_be_read_nothing_is_written(self):
        (self.directory / "list.json").write_text("{", "utf-8")
        with mock.patch.object(front.threading, "Thread"):
            self.judge = front.Judge(self.look, [(0, 0, 640, 480)], self.directory,
                                     lambda: 1000 + self.passed, gone_seconds=0.5)
        self.goes_on(3, self.window(VAULT))
        self.goes_on(3, self.window(MAIL))
        self.assertEqual(self.noted(), [])

    def test_the_titles_are_kept_only_where_the_list_says_so(self):
        self.goes_on(3, self.window(MAIL))
        for said in (False, None, "yes"):
            self.list("vault.exe", keep_titles=said)
            self.judge.read_list()
            self.goes_on(4, self.window(COUNT))
            self.assertEqual(self.noted()[-1], line(self.passed - 4, (*COUNT[:2], None)), said)
            self.goes_on(2, self.window((*MAIL[:2], "")))



class TheThreads(Case):
    """The judge with its two threads: the one that looks and the one that waits for the disk."""

    def setUp(self):
        super().setUp()
        files.write_json(self.directory / "list.json",
                         {"apps": [], "titles": [], "keep_titles": True})

    def judge(self, list_seconds):
        self.enterContext(mock.patch.object(front, "LIST_SECONDS", list_seconds))
        mail = front.Window(*MAIL, (0, 0, 64, 48), True, True)
        judge = front.Judge(lambda: [mail], [(0, 0, 64, 48)], self.directory, gone_seconds=0.5)
        self.addCleanup(judge.close)
        return judge

    def until(self, holds):
        end = time.monotonic() + 15
        while not holds():
            self.assertLess(time.monotonic(), end)
            time.sleep(0.02)

    def test_a_new_line_is_written_at_once_and_the_last_look_at_the_end(self):
        judge = self.judge(3600.0)
        self.until(lambda: self.files() and self.files()[0][2])
        (_, written, (said,)), = self.files()
        self.assertEqual(said["title"], MAIL[2])
        time.sleep(0.5)
        judge.close()
        self.assertGreater(self.files()[0][1], written + 0.3)

    def test_a_disk_that_takes_nothing_does_not_keep_the_judge_from_reading_the_list(self):
        self.enterContext(mock.patch.object(front_log.Log, "write",
                                            side_effect=OSError(28, "No space left on device")))
        judge = self.judge(0.02)
        self.until(lambda: judge.log.unfinished)
        files.write_json(self.directory / "list.json", {"apps": ["vault.exe"], "titles": []})
        self.until(lambda: judge.listed["apps"] == {"vault.exe"})

    def test_a_feeder_that_is_killed_leaves_the_end_of_its_last_line_to_a_second(self):
        program = (
            "import sys, time\n"
            "from pathlib import Path\n"
            "from jobos.client.recorder import front\n"
            "mail = front.Window('firefox', 'Firefox', 'Mail', (0, 0, 64, 48), True, True)\n"
            "judge = front.Judge(lambda: [mail], [(0, 0, 64, 48)], Path(sys.argv[1]),\n"
            "                    gone_seconds=0.5)\n"
            "time.sleep(60)\n")
        root = Path(__file__).resolve().parent.parent
        began = time.time_ns() / 1e9
        feeder = subprocess.Popen([sys.executable, "-B", "-c", program, str(self.directory)],
                                  cwd=root)
        self.addCleanup(feeder.wait)
        self.addCleanup(feeder.kill)
        until = time.monotonic() + 30
        while not any(there for _, _, there in self.files()) and time.monotonic() < until:
            time.sleep(0.05)
        time.sleep(2.5)
        feeder.kill()
        feeder.wait()
        killed = time.time_ns() / 1e9
        (_, ended, (said,)), = self.files()
        self.assertEqual((said["app"], said["title"]), ("firefox", "Mail"))
        self.assertGreater(said["at"], began - 0.1)
        # A second, and a second more on a computer that is busy. The line itself is as old as the
        # window has to stand, and the file was written again since.
        self.assertLess(killed - ended, 2.0)
        self.assertGreater(ended - said["at"], 2.0)


if __name__ == "__main__":
    unittest.main()
