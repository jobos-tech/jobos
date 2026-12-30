"""What `docs/leave-out.md` says of the applications that are left out, held against the program:
what the command prints, the commands that it gives, and the names of the files."""

import plistlib
import re
import unittest
from unittest import mock

from jobos.client import leave_out, private_mac
from jobos.client.recorder import front
from tests import test_leave_out_commands as commands
from tests.documents import fenced, flat, read
from tests.test_agent_install import refused
from tests.test_leave_out_mac import HELPER

DOCUMENT = read("docs/leave-out.md")


class TheDocument(commands.Computer):
    def test_the_list_that_it_shows_is_what_the_command_prints_on_a_mac(self):
        self.on_a_mac()
        self.how = "cut"
        with mock.patch.object(commands.Today, "today", lambda: commands.date(2026, 3, 14)):
            leave_out.add(self.dirs, commands.SIGNAL, "Signal")
        self.seen("KeePassXC", how="cut")
        shown = re.search(r"can print this:\n\n```\n(.*?)```\n", DOCUMENT, re.DOTALL)[1]
        self.assertEqual(shown, self.says())

    def test_the_command_takes_every_line_that_it_gives(self):
        inside, around = fenced(DOCUMENT)
        lines = [line for line in inside if line.startswith("jobos ")]
        self.assertGreater(len(lines), 4)
        for line in lines + re.findall(r"`(jobos [^`]+)`", around):
            with self.subTest(line):
                self.assertEqual(refused(line), "")

    def test_the_files_have_the_names_that_it_and_the_architecture_give(self):
        architecture = flat("ARCHITECTURE.md")
        for text in (flat("docs/leave-out.md"), architecture):
            self.assertIn(f"`{self.file.name}` in the configuration directory", text)
        self.assertEqual(self.file.parent, self.dirs.config)
        in_force = leave_out.list_file(self.dirs.state).relative_to(self.dirs.state)
        self.assertIn(f"`{in_force.as_posix()}` in the client's state directory", architecture)

    def test_what_it_says_of_an_older_helper_application_names_the_command(self):
        [command] = re.findall("`(.*?)`", front.OLDER)
        self.assertIn(f"`{command}` builds it anew", DOCUMENT)


class ThePrivateWindows(unittest.TestCase):
    """What the page says of the browsers, held against JobOS's own list of them."""

    def test_they_are_promised_where_the_program_knows_them_and_nowhere_else(self):
        table = re.search(r"\n\| Browser (\|.*?)\n\n", DOCUMENT, re.DOTALL)[1]
        heads, _, *rows = [[cell.strip() for cell in line.split("|")[1:-1]]
                           for line in table.splitlines()]
        self.assertEqual(heads, ["macOS", "Windows", "Linux with X11"])
        said, asked = {system: [] for system in ("mac", "windows", "linux")}, []
        for name, *cells in rows:
            for system, cell in zip(said, cells, strict=True):
                self.assertRegex(cell, r"^(left out( if you allow it)? \(\d.*\)"
                                       r"|recorded( \(\d.*\)|, not tried)|)$")
                if "if you allow it" in cell:
                    asked.append((system, name))
                else:
                    said[system] += [name] * cell.startswith("left out")
        self.assertEqual(said["mac"], ["Firefox"])
        self.assertEqual(sorted(asked), sorted(
            ("mac", name) for name in (leave_out.SAFARI, *leave_out.BY_EVENT)))
        for system, names in said.items():
            with self.subTest(system), mock.patch.object(leave_out, "SYSTEM", system):
                self.assertEqual(sorted(names), leave_out.browsers("plain"))
        # Whoever has a Mac is to read what holds there before the table.
        self.assertLess(DOCUMENT.index("**On a Mac JobOS leaves out the private windows of"),
                        DOCUMENT.index("| Browser |"))

    def test_what_macos_says_of_the_permission_stands_there_as_the_question_has_it(self):
        text = flat("docs/leave-out.md")
        for this in (private_mac.DEVICE_CONTROL, private_mac.OVERRIDE):
            self.assertIn(f"calls it \"{this.name}\" and says of it in System Settings: "
                          f"\"{this.says}\"", text)
            for answer in (private_mac.NOT_NOW, this.yes):
                self.assertIn(f"`{answer}`", text)
        window = "JobOS would like to control this Mac and access your data. Choose Open System "
        for says in (text, private_mac.DEVICE_CONTROL.then):
            self.assertIn(window, says)

    def test_the_steps_of_macos_27_3_are_those_that_the_question_gives(self):
        """Each thing that the person presses there has the same words in the same order."""
        steps = re.search(r"(?s)\n1\. Press the plus sign.*?\n\n", DOCUMENT)[0]
        presses = ["plus sign", "JobOS under Recently Requested", '"Choose Apps"', "plus sign",
                   "choose Safari", "press Add", "password", "Always in the menu beside Safari",
                   "password once more", "ress Done"]
        for says in (" ".join(steps.split()), private_mac.OVERRIDE.then):
            at = 0
            for one in presses:
                self.assertIn(one, says[at:])
                at = says.index(one, at) + len(one)

    def test_what_it_says_of_the_questions_of_macos_is_what_the_application_has(self):
        said = plistlib.loads((HELPER / "Info.plist").read_bytes())["NSAppleEventsUsageDescription"]
        self.assertIn("which windows are private, and their place and title", said)
        text = flat("docs/leave-out.md")
        self.assertIn("JobOS asks for three things: which windows are private, where each one is, "
                      "and its title.", text)
        self.assertIn(f"The switch is in {private_mac.SWITCHES}.", text)

    def test_a_page_with_the_title_that_it_warns_of_counts_as_a_private_window_on_a_mac(self):
        [end] = re.findall(r"has a title that ends in `( [^`]+)`", " ".join(DOCUMENT.split("\n")))
        with mock.patch.object(leave_out, "SYSTEM", "mac"):
            listed = leave_out.in_force(leave_out.List((), (), ()))
        for title, private in (("News" + end, True), (end + " explained", False)):
            one = commands.window("org.mozilla.firefox", "Firefox", title=title)
            self.assertIs(front.is_private(one, listed), private)
        [end] = re.findall(r"So does Safari, where the title ends in `(, [^`]+)`", DOCUMENT)
        listed = leave_out.with_asked({**listed, "asked": leave_out.asked_windows()})
        for title, private in (("News" + end, True), ("News", False)):
            one = front.Window("com.apple.Safari", "Safari", "News", (0, 0, 9, 9), False, True,
                               mark=title)
            self.assertIs(front.is_private(one, listed), private)


if __name__ == "__main__":
    unittest.main()
