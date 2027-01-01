"""The words in `jobos setup`: the one question, what is fetched while the setup goes on, and what
it says of them at its end.

uv, the packages, the network and the rest of the computer are the stand-ins of `tests.test_words`
and `tests.test_setup`. What fetches and tries is the real thing, in its thread.
"""

import sys
import time
import unittest
from unittest import mock

from jobos import setup, update, words
from jobos.client.recorder import supervisor
from jobos.server import engines
from tests import test_setup, test_words
from tests.test_low_memory import GB, tells
from tests.test_setup import NOW
from tests.test_words import AT_IT, CALLS, SCREENS

ANSWERS = ["On this computer", "Acme Ltd", None, None]
"""Where the recordings go, the job, and whether the server and the recorder start at login."""

LITTLE = ("This computer has 4.1 GB of memory and no swap, so the words are read only while {} GB "
          "of it are free: beside a browser with many pages that can be hours later, and no "
          "recording is lost by it.")

FOUND = "The server finds them within half a minute, and begins with the newest recordings."


class Case(test_setup.Computer, test_words.Case):
    def setUp(self):
        test_words.Case.setUp(self)
        kept = self.tmp         # where uv and the packages are
        test_setup.Computer.setUp(self)
        self.tmp, self.before = kept, []

    deliver = test_setup.OnOneComputer.deliver

    def looks(self, answer, opens=True):
        """A first setup up to its end, whose person gives this answer to whether they want to look
        at the first picture on the page. `opens` is whether a browser can be started. Returns what
        the setup said and how often it had the page opened."""
        self.clock.after(200, lambda: self.deliver(NOW + 3, picture=False))
        with mock.patch.object(setup, "_browser_has_a_window", lambda system: True), \
                mock.patch.object(setup.timeline, "frame", return_value=b"a picture"), \
                mock.patch.object(setup.page, "show", return_value=("", opens)) as show:
            code, out, err = self.first_run([*ANSWERS, "Both", answer], system="linux")
        self.assertEqual((code, err), (0, ""), out)
        return out, show.call_count

    def asked_about(self):
        """The questions about the words."""
        return [asked for asked in self.person.questions if "words on your screens" in asked]

    def uv_is_asked(self):
        """Wait until the packages are being fetched."""
        deadline = time.monotonic() + 30
        while not self.asked() and time.monotonic() < deadline:
            time.sleep(0.02)

    def afterward(self, out):
        """The commands that the setup names for afterward, each without what it is for."""
        rows = out[out.index("What you may need afterward:"):].splitlines()[1:]
        return [row.strip().partition("  ")[0] for row in rows if row.startswith("  ")]


class Question(Case):
    def test_the_setup_asks_once_and_goes_on_waiting_for_the_recording(self):
        """The packages are fetched in the minutes in which the first recording is waited for."""
        held, say = self.tmp / "held", test_setup.Person.say
        held.touch()
        self.addCleanup(held.unlink, missing_ok=True)

        def says(person, text=""):
            say(person, text)
            if text.startswith("What reads the words is still being fetched."):
                held.unlink()       # the clock of this test runs faster than any computer fetches
        self.clock.after(100, self.uv_is_asked)
        self.clock.after(200, lambda: self.deliver(NOW + 3, picture=False))
        with mock.patch.object(test_setup.Person, "say", says):
            code, out, err = self.first_run([*ANSWERS, "Both"])
        self.assertEqual((code, err), (0, ""), out)
        [question] = self.asked_about()
        self.assertIn("That is done on this computer alone.", question)
        self.assertEqual(self.asked()[0][:2], ["pip", "install"])
        self.assertInOrder(out, [
            "The recorder is recording", question,
            "\n  1  Both: about 730 MB to fetch, 1.1 GB on the disk.\n",
            "  2  The words on the screens: about 160 MB to fetch, 400 MB on the disk.\n",
            "  3  What is said in calls: about 620 MB to fetch, 880 MB on the disk.\n",
            "  4  Not now.\n",
            "The first recording has arrived", "jobos server page",
            "What reads the words is still being fetched. Ctrl-C ends that, and everything else "
            "stays as it is.\n", f"{SCREENS}\n{CALLS}\n{FOUND}\n"])
        self.assertTrue(out.endswith(f"\n{FOUND}\n"), out)
        self.assertLess(max(len(row) for row in out.splitlines() if " to fetch, " in row), 80)
        said = self.person.progressed
        self.assertEqual(said[150], "The next recording is closed in 0 min 43 s. Words: fetched 0 "
                                    "of 730 MB.")
        self.assertRegex(said[195], "is on its way to the server.$", "both do not fit into a row")
        self.assertLess(max(map(len, said)), 80)
        self.assertNotIn("jobos words install", out)

    def test_a_computer_with_little_memory_and_no_swap_is_told_before_the_answer(self):
        """What it takes stands in the same question, so nobody says yes without it."""
        for left, need in ((("Both", "Not now"), "1.0"), (("words on the screens",), "0.8")):
            for answer in left:
                with self.subTest(answer, need=need):
                    self.setUp()
                    if need == "0.8":
                        self.puts("faster_whisper")
                        self.holds('{ name = "faster-whisper" }')
                    tells(self.tmp / "meminfo", 0)
                    code, out, err = self.first_run([*ANSWERS, answer], wait=False)
                    self.assertEqual((code, err), (0, ""), out)
                    [question] = self.asked_about()
                    self.assertTrue(question.endswith(
                        " What it needs for that is fetched while the setup goes on. "
                        f"{LITTLE.format(need)} Shall JobOS do that?"), question)
                    self.assertEqual(out.count("no swap"), 1)

    def test_no_other_computer_is_told_of_its_memory(self):
        for more in ({"total": 16 * GB}, {"swap": GB}):
            with self.subTest(more):
                self.setUp()
                tells(self.tmp / "meminfo", 0, **more)
                _, out, _ = self.first_run([*ANSWERS, "Not now"], wait=False)
                self.assertTrue(self.asked_about()[0].endswith(" goes on. Shall it?"))
                self.assertNotIn("swap", out)

    def test_the_page_that_was_opened_stays_where_the_server_runs_on(self):
        with mock.patch.object(update, "put_beside", side_effect=AssertionError("a window")):
            out, opened = self.looks("Yes.")
        self.assertEqual(opened, 1)
        self.assertTrue(out.endswith(f"\n{SCREENS}\n{CALLS}\n{FOUND}\n"), out)

    def test_enter_takes_both(self):
        code, out, err = self.first_run([*ANSWERS, None], wait=False)
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(self.asked()[0][-3:], ["rapidocr==3.10.1", "onnxruntime",
                                                "faster-whisper"])
        self.assertTrue(out.endswith(f"\n{SCREENS}\n{CALLS}\n{FOUND}\n"), out)

    def test_one_of_the_two(self):
        for answer, kind, packages in (
                ("words on the screens", SCREENS, ["rapidocr==3.10.1", "onnxruntime"]),
                ("said in calls", CALLS, ["faster-whisper"])):
            with self.subTest(answer):
                self.setUp()
                code, out, err = self.first_run([*ANSWERS, answer], wait=False)
                self.assertEqual((code, err), (0, ""), out)
                asked = self.asked()[0]
                self.assertEqual(asked[asked.index("--python") + 2:], packages)
                self.assertTrue(out.endswith(f"\n{kind}\n{FOUND}\n"), out)

    def test_only_what_is_missing_is_offered(self):
        self.puts("faster_whisper")
        self.holds('{ name = "faster-whisper" }')
        code, out, err = self.first_run([*ANSWERS, "words on the screens"], wait=False)
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("\n  2  Not now.\n", out)
        self.assertNotIn("What is said in calls:", out)

    def test_not_now_fetches_nothing_and_the_last_lines_name_the_command(self):
        code, out, err = self.first_run([*ANSWERS, "Not now"], wait=False)
        self.assertEqual((code, err, self.asked()), (0, "", []))
        self.assertEqual(self.afterward(out)[-1], "jobos words install")
        self.assertEqual(out.count("jobos words install"), 1)

    def test_nothing_is_asked_where_nothing_is_missing(self):
        self.puts("rapidocr", "onnxruntime", "faster_whisper")
        self.holds('{ name = "rapidocr" }', '{ name = "onnxruntime" }',
                   '{ name = "faster-whisper" }')
        code, out, err = self.first_run(ANSWERS, wait=False)
        self.assertEqual((code, err, self.asked()), (0, "", []))
        self.assertNotIn("jobos words", out)

    def test_where_the_command_cannot_do_it_the_one_that_prints_the_line_is_named(self):
        (self.tool / "uv-receipt.toml").unlink()
        code, out, err = self.first_run(ANSWERS, wait=False)
        self.assertEqual((code, err, self.asked()), (0, "", []))
        self.assertEqual(self.afterward(out)[-1], "jobos words")

    def test_beside_an_install_that_is_at_work_it_says_so_and_asks_nothing(self):
        for given in ({}, {"words": True}):
            with self.subTest(given):
                self.setUp()
                with supervisor.claim(self.dirs.state, words.LOCK):
                    code, out, err = self.first_run(ANSWERS, wait=False, **given)
                self.assertEqual((code, err, self.asked()), (0, "", []))
                self.assertIn(f"\nThe words on the screens and in calls are not read. {AT_IT}\n",
                              out)
                self.assertEqual(self.asked_about(), [])

    def test_with_too_little_room_it_says_so_and_fetches_nothing(self):
        self.free = 4 * 10**9
        for given in ({}, {"words": True}):
            with self.subTest(given):
                self.setUp()
                self.free = 4 * 10**9
                code, out, err = self.first_run(ANSWERS, wait=False, **given)
                self.assertEqual((code, err, self.asked()), (0, "", []))
                self.assertIn("\nThe words on the screens and in calls are not read. There is too "
                              "little room for it: 4.0 GB are free on the disk of ", out)
                self.assertEqual(self.afterward(out)[-1], "jobos words install")


class WithoutAQuestion(Case):
    def test_with_yes_nothing_is_fetched(self):
        code, out, err = self.first_run(job="Acme Ltd", yes=True, wait=False)
        self.assertEqual((code, err, self.asked(), self.person.questions), (0, "", [], []))
        self.assertEqual(self.afterward(out)[-1], "jobos words install")

    def test_the_option_answers_with_both_beforehand(self):
        for answers, given in (((), {"job": "Acme Ltd", "yes": True}), (ANSWERS, {})):
            with self.subTest(given):
                self.setUp()
                code, out, err = self.first_run(answers, words=True, wait=False, **given)
                self.assertEqual((code, err, self.asked_about()), (0, "", []), out)
                self.assertInOrder(out, [
                    "Fetching what reads the words. About 730 MB are fetched for it, and 1.1 GB of "
                    "the disk are taken.", f"\n{SCREENS}\n{CALLS}\n{FOUND}\n"])

    def test_the_option_says_what_little_memory_means(self):
        tells(self.tmp / "meminfo", 0)
        _, out, _ = self.first_run(job="Acme Ltd", yes=True, words=True, wait=False)
        self.assertIn(f" 1.1 GB of the disk are taken. {LITTLE.format('1.0')}\n", out)

    def test_the_option_holds_on_a_computer_that_was_set_up_before(self):
        self.first_run(job="Acme Ltd", yes=True, wait=False)
        code, out, err = self.first_run(words=True)
        self.assertEqual((code, err, self.person.questions), (0, "", []), out)
        self.assertInOrder(out, ["This computer is already paired",
                                 "Fetching what reads the words.",
                                 f"\n{SCREENS}\n{CALLS}\n{FOUND}\n"])
        self.assertNotIn("What you may need afterward:", out)

    def test_without_the_option_a_second_setup_names_their_command_and_fetches_nothing(self):
        self.first_run(job="Acme Ltd", yes=True, wait=False)
        code, out, err = self.first_run()
        self.assertEqual((code, err, self.asked()), (0, "", []))
        self.assertEqual(out.count("`jobos words install` brings both. "), 1)


class GoesWrong(Case):
    def test_without_a_network_the_setup_ends_well_and_says_what_is_missing(self):
        """What the setup is for is done: this computer records."""
        self.mode(fetch="the network is unreachable")
        code, out, err = self.first_run([*ANSWERS, "Both"], wait=False)
        self.assertEqual(code, 0)
        self.assertUntouched()
        self.assertIn("This computer records for Acme Ltd", out)
        self.assertTrue(err.startswith(
            "jobos: the recognizer for the screens and the recognizer for calls are not installed. "
            "uv did not fetch the packages. "), err)
        self.assertTrue(err.endswith("`jobos words install` tries it again.\n"), err)

    def test_ctrl_c_at_the_end_leaves_the_words_out_and_everything_else_as_it_is(self):
        self.mode(fetching=60)

        def progress(person, text):
            if self.asked():
                raise KeyboardInterrupt

        with mock.patch.object(test_setup.Person, "progress", progress):
            code, out, err = self.first_run([*ANSWERS, "Both"], wait=False)
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.endswith("\nThe words on the screens and in calls are not read. `jobos "
                                     "words install` begins again.\n"), out)
        self.assertUntouched()

    def test_nothing_goes_on_behind_a_setup_that_is_left_at_a_later_question(self):
        self.mode(fetching=60)

        def leaves(flow, local):
            self.uv_is_asked()
            raise KeyboardInterrupt

        ended = []
        with mock.patch.object(setup.Setup, "agent", leaves), \
                mock.patch.object(words, "_end", side_effect=words._end) as end, \
                self.assertRaises(self.failureException):
            ended.append(self.first_run([*ANSWERS, "Both"], wait=False))
        self.assertEqual((ended, end.call_count), ([], 1))
        self.assertUntouched()


class OnWindows(Case):
    """The words see Windows here. The rest of the setup does not."""

    def setUp(self):
        super().setUp()
        self.system, self.hindered, self.windows = "win32", None, []

        def put_beside(dirs, beside, say):
            self.windows.append(beside.then)
            say("It goes on in the window.")
            return 0

        for name, value in (("hindered_beside", lambda dirs: self.hindered),
                            ("put_beside", put_beside)):
            patch = mock.patch.object(update, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_the_window_opens_at_the_very_end(self):
        """It waits for the end of the setup, which runs from the directory that it changes."""
        code, out, err = self.first_run([*ANSWERS, "Both"], wait=False, system="linux")
        self.assertEqual((code, err), (0, ""), out)
        self.assertUntouched()
        self.assertEqual(self.windows, [["words", "install", "--placed"]])
        self.assertTrue(out.endswith("\nIt goes on in the window.\n"), out)
        self.assertInOrder(out, ["jobos server page", "It goes on in the window."])

    def test_the_window_opens_the_page_again_that_the_setup_has_opened(self):
        """The server that it starts again knows no browser that was signed in before."""
        for answer, opens, more in (("Yes.", True, ["--page-again"]), ("Yes.", False, []),
                                    ("No.", True, [])):
            with self.subTest(answer, opens=opens):
                self.setUp()
                _, opened = self.looks(answer, opens)
                self.assertEqual((opened, self.windows), (
                    int(answer == "Yes."), [["words", "install", "--placed", *more]]))

    def with_winget(self):
        """Let this Windows have a stand-in for winget and lack the runtime until that has run.
        Returns the file that tells whether it has."""
        there = self.tmp / "runtime"
        winget = [sys.executable, "-B", "-c", f"open({str(there)!r}, 'w').close()"]
        for owner, name, value in ((engines, "has_runtime", there.exists),
                                   (words, "_winget", lambda: winget)):
            patch = mock.patch.object(owner, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        return there

    def test_the_runtime_is_asked_about_on_its_own_and_where_the_words_are_wanted(self):
        for answers, runtime in ((["Both", "Yes, install"], True), (["Both", None], True),
                                 (["Both", "No."], False), (["Not now"], False)):
            with self.subTest(answers):
                self.setUp()
                there = self.with_winget()
                code, out, err = self.first_run([*ANSWERS, *answers], wait=False, system="linux")
                self.assertEqual((code, err, there.exists()), (0, "", runtime), out)
                self.assertEqual(out.count("Shall winget, the installer of Windows, get it"),
                                 len(answers) - 1)
                self.assertEqual((bool(self.asked()), len(self.windows)), (runtime, runtime))
                self.assertEqual("and this Windows does not have it. Nothing was fetched." in out,
                                 answers[-1] == "No.")

    def test_with_yes_the_runtime_is_named_and_not_installed(self):
        there = self.with_winget()
        code, out, err = self.first_run(job="Acme Ltd", yes=True, words=True, wait=False,
                                        system="linux")
        self.assertEqual((code, err, self.asked(), self.person.questions), (0, "", [], []))
        self.assertFalse(there.exists())
        self.assertIn(f"not read. {words.no_runtime()}\n", out)

    def test_without_the_runtime_that_the_packages_need_nothing_is_fetched(self):
        """Nor is anybody asked about it, where no winget is there to install it."""
        with mock.patch.object(engines, "has_runtime", lambda: False), \
                mock.patch.object(words, "_winget", lambda: None), \
                mock.patch.object(engines, "brings_runtime", lambda: "What brings it"):
            code, out, err = self.first_run(ANSWERS, wait=False, system="linux")
        self.assertEqual((code, err, self.asked(), self.windows), (0, "", [], []))
        self.assertIn("\nThe words on the screens and in calls are not read. What reads the words "
                      "needs Microsoft's Visual C++ runtime, and this Windows does not have it. "
                      "Nothing was fetched. What brings it installs it, and Windows asks ", out)
        self.assertEqual(self.afterward(out)[-1], "jobos words install")

    def test_beside_what_runs_by_hand_nothing_is_fetched(self):
        self.hindered = "Windows cannot replace a program that runs."
        code, out, err = self.first_run(ANSWERS, wait=False, system="linux")
        self.assertEqual((code, err, self.asked(), self.windows), (0, "", [], []))
        self.assertIn("\nThe words on the screens and in calls are not read. Windows cannot "
                      "replace a program that runs.\n", out)
        self.assertEqual(self.afterward(out)[-1], "jobos words install")


if __name__ == "__main__":
    unittest.main()
