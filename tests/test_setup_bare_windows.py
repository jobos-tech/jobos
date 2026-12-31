"""`jobos setup` and `jobos client check` on a Windows that has no `winget`, as one in a virtual
machine and that of a company without the Microsoft Store. A new one gets it some time after the
first login.

The computer is made of answers, as in `tests/test_recorder_needs.py`, and what would fetch ffmpeg
is a stand-in (`tests/test_own_ffmpeg.py` has the fetch itself).
"""

import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos import autostart, cli, hermes, own_ffmpeg, programs, setup
from jobos.client import cli as client_cli
from jobos.client.recorder import needs, supervisor
from tests import test_recorder_needs as computers
from tests import test_setup as first_runs

WINGET = "winget install Gyan.FFmpeg --source winget"
FACTS = ("version 9.1 from https://github.com/GyanD/codexffmpeg, one of the builds for Windows "
         "that https://ffmpeg.org points to. These are 119 MB, which take a minute or two, and "
         "221 MB on the disk. It is for JobOS in your account alone: nothing else is installed, "
         "and no administrator is needed.")
ABOVE = ("This Windows has no `winget`, which would install ffmpeg, so JobOS fetches it itself: "
         + FACTS)
CHECKED = ("This Windows has no `winget`, which would install ffmpeg. `jobos setup` fetches it: "
           + FACTS)
NOW, AGAIN = "Fetch it now?", "Try it again?"
CHOICES = ("  1  Yes.", "  2  I have installed it: check again.", "  3  Go on without it.")
MISSING = ("missing  ffmpeg: it makes the recordings. Where it lies elsewhere, name its place as "
           "\"ffmpeg\" in the recorder's settings")
VERDICT = "1 of 1 missing. The recorder does not start without ffmpeg."
ALL_THERE = "This computer has what the recorder needs."
CUT = "ffmpeg could not be fetched from github.com: no answer in 15 seconds"


class Windows(computers.Computer):
    """A Windows without `winget` and without ffmpeg. `fails` has the sentence with which each fetch
    ends that brings nothing, and each after these brings it. `ran` are the commands that the setup
    has run in the terminal."""

    def setUp(self):
        super().setUp()
        self.programs, self.fails, self.fetched, self.ran = {"powershell"}, [], 0, []
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        # The settings are read here, and written. They are not those of this account.
        self.enterContext(mock.patch.dict(os.environ, {"JOBOS_HOME": home.name}))
        self.enterContext(mock.patch.object(own_ffmpeg, "bring", self.bring))
        self.enterContext(mock.patch.object(hermes, "in_terminal", self.run_line))
        self.enterContext(mock.patch.object(client_cli, "_system", lambda: "win32"))

    def bring(self, tell, system):
        self.assertEqual(system, "win32")
        self.fetched += 1
        tell("ffmpeg: fetched 1 of 119 MB.")
        if self.fails:
            raise own_ffmpeg.Failed(self.fails.pop(0))
        place = programs.fetched(system)
        place.mkdir(parents=True, exist_ok=True)
        (place / "ffmpeg.exe").write_bytes(b"")
        return place

    def run_line(self, command):
        self.ran.append([Path(command[0]).name, *command[1:]])
        self.programs.add("ffmpeg")
        return 0

    def step(self, *answers, of="check", **more):
        """What a step of the setup prints for a person who gives these answers."""
        self.person, out = first_runs.Person(answers), io.StringIO()
        with contextlib.redirect_stdout(out):
            self.result = getattr(setup.Setup(self.person, None, system="win32", **more), of)()
        self.assertEqual(self.person.answers, [])
        return out.getvalue()

    @property
    def place(self):
        return programs.fetched("win32")

    @property
    def by_hand(self):
        return ("The other way is by hand: `ffmpeg-release-essentials.zip` from "
                "https://www.gyan.dev/ffmpeg/builds/ has it too. Unpack that and name the place of "
                f"its `ffmpeg.exe` in {supervisor.settings_path()}, a file that you may have to "
                "make: {\"ffmpeg\": \"C:/ffmpeg/bin/ffmpeg.exe\"}")


class TheWayThere(Windows):
    def test_one_enter_brings_ffmpeg(self):
        said = self.step(None)
        self.assertEqual((self.result, self.fetched, self.ran), (True, 1, []))
        self.assertEqual(self.person.questions, [NOW])
        self.assertEqual(said, "\n".join((
            MISSING, VERDICT, ABOVE, NOW, *CHOICES, f"ffmpeg 9.1 is in {self.place}.", ALL_THERE,
            "")))
        self.assertEqual(self.check("win32")["ffmpeg"].detail, str(self.place / "ffmpeg.exe"))

    def test_how_far_it_is_stands_in_one_row_that_goes_again(self):
        self.step(None)
        self.assertEqual(self.person.progressed, ["ffmpeg: fetched 1 of 119 MB.", ""])

    def test_a_setup_that_asks_nobody_fetches_it_too(self):
        """It is JobOS's own and asks for no password."""
        said = self.step(yes=True)
        self.assertEqual(said, "\n".join((
            MISSING, VERDICT, ABOVE, f"ffmpeg 9.1 is in {self.place}.", ALL_THERE, "")))

    def test_the_check_names_the_setup(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["client", "check"]), 1)
        self.assertEqual(out.getvalue(), f"{MISSING}\n{VERDICT}\n{CHECKED}\n")
        self.assertEqual(self.fetched, 0)

    def test_no_line_is_named_and_none_is_run(self):
        found = needs.check(self.cfg, "win32")
        self.assertTrue(needs.fetches(found))
        self.assertEqual((needs.one_line(found, "win32"), needs.first("win32")), ("", None))

    def test_with_winget_all_is_as_before(self):
        self.programs.add("winget")
        self.assertFalse(needs.fetches(needs.check(self.cfg, "win32")))
        self.assertIn(f"\nThis line installs what is missing:\n\n    {WINGET}\n", self.step(None))
        self.assertEqual((self.ran, self.fetched), ([WINGET.split()], 0))

    def test_what_jobos_does_not_fetch_is_asked_about_as_ever(self):
        """An ffmpeg that is there and lacks something. Another one would be the person's to get."""
        self.programs.add("ffmpeg")
        self.lists["filters"] = "Filters:\n"
        said = self.step("Go on")
        self.assertIn("missing  ffmpeg's ddagrab", said)
        self.assertEqual(self.person.questions, ["JobOS installs nothing itself. What now?"])


class WhereItGoesWrong(Windows):
    def test_enter_tries_it_again(self):
        """Above the question stand the reason and the other way, and not all of it once more."""
        self.fails = [CUT] * 2
        said = self.step(None, None, None)
        self.assertEqual(self.person.questions, [NOW, AGAIN, AGAIN])
        once = "\n".join((f"{CUT}. {self.by_hand}", AGAIN, *CHOICES, ""))
        self.assertEqual(said.partition(f"{CHOICES[2]}\n")[2],
                         f"{once}{once}ffmpeg 9.1 is in {self.place}.\n{ALL_THERE}\n")

    def test_a_setup_that_asks_nobody_tries_it_once(self):
        self.fails = [CUT] * 9
        said = self.step(yes=True)
        self.assertTrue(said.endswith(f"{ABOVE}\n{CUT}. {self.by_hand}\n"), said)
        self.assertEqual((self.result, self.fetched), (True, 1))

    def test_nor_does_it_go_on_for_ever_where_the_program_is_taken_away_again(self):
        """As by what looks for viruses."""
        def taken(tell, system):
            self.fetched += 1
            self.assertLess(self.fetched, 5, "it is fetched without an end")
            return self.place

        with mock.patch.object(own_ffmpeg, "bring", taken):
            said = self.step(yes=True)
        self.assertEqual(self.fetched, 1)
        self.assertTrue(said.endswith(f"{MISSING}\n{VERDICT}\n"), said)

    def test_one_that_the_person_has_got_by_hand(self):
        def by_hand():
            settings = supervisor.settings_path()
            settings.parent.mkdir(parents=True, exist_ok=True)
            settings.write_text(self.by_hand.partition("make: ")[2], encoding="utf-8")
            self.programs.add("C:/ffmpeg/bin/ffmpeg.exe")
            return "check again"

        self.fails = [CUT]
        said = self.step(None, by_hand)
        self.assertTrue(said.endswith(f"{ALL_THERE}\n"), said)
        self.assertEqual(self.fetched, 1)

    def test_whoever_goes_on_without_it_is_not_asked_again(self):
        self.step("Go on")
        self.assertEqual((self.result, self.fetched), (True, 0))

    def test_a_winget_that_comes_in_the_meantime_is_offered(self):
        """A new Windows has it some time after the first login."""
        def later():
            self.programs.add("winget")
            return "check again"

        self.fails = [CUT]
        said = self.step(None, later, None)
        self.assertEqual(self.person.questions, [NOW, AGAIN, "Run it now, in this terminal?"])
        self.assertEqual((self.ran, self.fetched), ([WINGET.split()], 1))
        self.assertTrue(said.endswith(f"{ALL_THERE}\n"), said)

    def test_a_winget_that_comes_after_it_changes_nothing(self):
        self.step(None)
        self.programs.add("winget")
        self.assertEqual(self.step(), f"{ALL_THERE}\n")


class OnAComputerThatIsSetUp(Windows):
    """Its recorder runs, as one does that is paused, and the program is gone. The setup is what the
    check names, so the setup fetches it there too."""

    def test_it_is_fetched_there_too(self):
        said = self.step(None, of="missing_needs")
        self.assertEqual(self.person.questions, [NOW])
        self.assertTrue(said.endswith(f"{ALL_THERE}\n"), said)
        self.assertIs(self.result, False, "nothing is missing any more")

    def test_what_is_still_missing_is_said(self):
        self.step("Go on", of="missing_needs")
        self.assertIs(self.result, True)

    def test_settings_that_are_broken_while_it_is_asked(self):
        def broken():
            settings = supervisor.settings_path()
            settings.parent.mkdir(parents=True, exist_ok=True)
            settings.write_text("{", encoding="utf-8")
            return "check again"

        with contextlib.redirect_stderr(io.StringIO()) as said:
            self.step(broken, of="missing_needs")
        self.assertIsNone(self.result)
        self.assertIn("cannot read", said.getvalue())


class WhereNoLineOfWingetHelps(Windows):
    """A command of `winget` is named to nobody who has none."""

    def test_an_ffmpeg_that_the_settings_name_and_that_is_not_there(self):
        """To fetch one would not help: the recorder takes the one that is named."""
        self.cfg["ffmpeg"] = r"D:\tools\ffmpeg.exe"
        [need] = needs.check(self.cfg, "win32")
        self.assertEqual(need.detail,
                         "install it or name its place as \"ffmpeg\" in the recorder's settings")
        self.assertFalse(needs.fetches([need]))
        self.programs.add("winget")
        self.assertIn(f"install it ({WINGET}, then open", self.check("win32")["ffmpeg"].detail)

    def test_an_ffmpeg_that_only_a_hermes_agent_has(self):
        """`jobos client autostart on` changes nothing then. The check says what brings one."""
        with mock.patch.object(programs, "of_hermes", lambda name: "/hers/ffmpeg"), \
                mock.patch.object(autostart, "_system", lambda: "win32"):
            said = autostart._lacks_ffmpeg("client", mock.Mock(spec=autostart._RunKey), True)
            self.assertIn("Install the computer's own (`jobos client check` says how), then run "
                          "`jobos client autostart on` again.", said)
            self.assertNotIn("winget", said)
            self.assertTrue(needs.fetches(needs.check(self.cfg, "win32")))
            self.programs.add("winget")
            self.assertIn(WINGET, autostart._lacks_ffmpeg(
                "client", mock.Mock(spec=autostart._RunKey), True))


if __name__ == "__main__":
    unittest.main()
