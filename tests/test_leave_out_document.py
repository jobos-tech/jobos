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
from tests.test_agent_install import refused, section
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

    def test_what_it_says_of_the_words_of_a_title_is_what_the_program_does(self):
        text = flat("docs/leave-out.md")
        self.assertIn("## A website or a document JobOS leaves a website out by words in its "
                      "title, so a site whose title does not have the words is recorded, and a "
                      "page is recorded until its title is there. ", text, "the limits stand first")
        self.assertIn("a window stays left out for two seconds after the words have gone", text)
        self.assertEqual(front.TITLE_SECONDS, 2)
        self.assertIn("refuses words with fewer than three characters", text)
        self.assertEqual(leave_out.SHORTEST, 3)
        for words in re.findall(r"such as `(\S+)`, because they write the address", text):
            leave_out.add_words(self.dirs, words)
        page = commands.window("chrome.exe", "Chrome",
                               title="www.examplebank.com/next - Google Chrome")
        listed = leave_out.in_force(leave_out.current(self.dirs))
        self.assertEqual(front.caught_by(page, listed), ["examplebank.com"])

    def test_it_says_how_often_the_windows_are_looked_at_where_a_look_can_miss_one(self):
        """A person reads the part on their own system alone, so each of the three has it."""
        self.assertEqual(front.LOOK_SECONDS, 0.1)
        for system in ("What the recording of a Windows computer shows",
                       "What the recording of Linux with X11 shows", "GNOME with Wayland"):
            [part] = re.findall(rf"\n## {system}\n(.*?)\n## ", DOCUMENT, re.DOTALL)
            with self.subTest(system):
                self.assertIn("JobOS looks at the windows ten times a second. So ",
                              " ".join(part.split()))

    def test_what_it_says_of_an_older_helper_application_names_the_command(self):
        [command] = re.findall("`(.*?)`", front.OLDER)
        self.assertIn(f"`{command}` builds it anew", DOCUMENT)


class PasswordManagers(unittest.TestCase):
    def test_the_password_managers_of_each_system_are_those_that_jobos_brings(self):
        """Whoever has another one is recorded with it, and has to learn that here."""
        systems = {"macOS": "mac", "Windows": "windows", "Linux": "linux"}
        rows = dict(re.findall(rf"^\| ({'|'.join(systems)}) \| (.+) \|$",
                               section(DOCUMENT, "## The list"), re.MULTILINE))
        self.assertEqual({name: row.split(", ") for name, row in rows.items()},
                         {name: [one["name"] for one in leave_out._own()
                                 if system in one and not one.get("off")]
                          for name, system in systems.items()})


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
        for this, releases in ((private_mac.OVERRIDE, "macOS 27.3 calls"),
                               (private_mac.DEVICE_CONTROL, "The releases from 27.0 to 27.2 call"),
                               (private_mac.ACCESSIBILITY, "macOS 26 and those before it call")):
            says = "says" if releases.endswith("calls") else "say"
            self.assertIn(f"{releases} it \"{this.name}\" and {says} of it in System Settings: "
                          f"\"{this.says}\"", text)
            for answer in (private_mac.NOT_NOW, this.yes):
                self.assertIn(f"`{answer}`", text)
        for this, would in ((private_mac.DEVICE_CONTROL, "control this Mac and access your data"),
                            (private_mac.ACCESSIBILITY,
                             "control this computer using accessibility features")):
            for says in (text, this.then):
                self.assertIn(f"JobOS would like to {would}. ", says)
        self.assertIn("System Settings, Privacy & Security, Device Control and Data Access, which "
                      "is Accessibility on macOS 26 and older.", text)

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
        # A window of Safari is asked for its title once, one of Firefox is judged at each look.
        self.assertRegex(flat("docs/leave-out.md"),
                         "in `, [^`]+`, and there it does so until the window is closed")


if __name__ == "__main__":
    unittest.main()
