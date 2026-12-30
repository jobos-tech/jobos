"""What JobOS does on a Mac with the permission to control other applications.

macOS has one permission for all that a program can learn of the windows of others and do with them,
and tells the person so. JobOS says that it asks Safari for the titles of its windows and does
nothing else. These tests read the sources of the helper application and hold them to that: they
fail for any other function or attribute of that kind, and for a place that asks a program that is
not on the list. What the application does with the answers is in `tests/test_leave_out_mac.py`.
"""

import re
import unittest

from tests.test_leave_out_mac import HELPER

ALLOWED = {
    "AXIsProcessTrusted",                       # whether the person has allowed it
    "AXIsProcessTrustedWithOptions", "kAXTrustedCheckOptionPrompt",     # macOS's question for it
    "kAXTrustedCheckOptionTargetBundleIdentifier",      # by which it is asked about Safari alone
    "AXUIElement", "AXUIElementCreateApplication", "AXUIElementSetMessagingTimeout", "AXError",
    "AXUIElementCopyAttributeValue", "kAXWindowsAttribute", "kAXTitleAttribute",
    "_AXUIElementGetWindow",                    # the number of a window in macOS's list
}
"""Every name of macOS's interface for screen readers that the sources may have."""

ELSEWHERE = (
    # The other things that the permission lets a program do: press keys and buttons, and listen to
    # the keyboard and the mouse. For orders to another application see `tests/test_events_mac.py`.
    "CGEventPost", "CGEventCreate", "CGEventTap", ".post(tap", "tapCreate", "postToPid",
    "addGlobalMonitor", "IOHIDManager", "IOHIDEvent",
)


def code(path) -> str:
    """The source without its comments, which may name what the code must not."""
    return "\n".join(re.sub(r"(^|\s)//.*", "", row)
                     for row in path.read_text(encoding="utf-8").splitlines())


class TheSources(unittest.TestCase):
    def setUp(self):
        # By the name as a text: Windows orders paths without regard to capitals.
        self.sources = {path.name: code(path) for path in
                        sorted(HELPER.glob("*.swift"), key=lambda path: path.name)}
        self.assertIn("Titles.swift", self.sources)

    def test_nothing_else_of_what_a_screen_reader_uses_is_called_or_asked_for(self):
        """Neither another function nor another attribute, whether macOS names it or a text does."""
        for name, source in self.sources.items():
            found = set(re.findall(r"\b_?k?AX\w*", source))
            with self.subTest(name):
                self.assertEqual(found, ALLOWED if name == "Titles.swift" else set())

    def test_no_attribute_is_put_together_from_a_text(self):
        """An attribute is a text. So nothing is handed to the question but the two names."""
        source = self.sources["Titles.swift"]
        self.assertEqual(re.findall(r"\bvalue\([^)]*\)?, (\w+)\)", source),
                         ["kAXWindowsAttribute", "kAXTitleAttribute"])
        self.assertEqual(source.count("AXUIElementCopyAttributeValue("), 1)

    def test_a_program_is_asked_at_two_places_and_only_where_its_window_is_asked(self):
        """The recording asks what `Browsers` hands it, which takes the processes from the windows
        of the browsers under `asked`: the stories hold that it asks no other. The command that
        shows the windows asks what `said` finds, by the same list."""
        whole = "\n".join(self.sources.values())
        self.assertEqual(whole.count("AXUIElementCreateApplication("), 1)
        self.assertEqual(whole.count("func titles(of process: pid_t"), 1)
        self.assertEqual(re.findall(r".*\btitles\(of: .*", whole), [
            "            then(byEvent ? tells(process, asks: true) : titles(of: process, windows))",
            "        if case .titles(let titles) = titles(of: process, "
            "Set(windows.map(\\.number))) {"])
        self.assertIn("    let theirs = windows.filter { asked[$0.app.lowercased()] != nil }\n    "
                      "for (process, windows) in Dictionary(grouping: theirs, by: \\.process) {\n"
                      "        if case .titles(let titles) = titles(of: process,", whole)
        self.assertEqual(whole.count(" = Browsers("), 2)    # the one of the stories asks nobody

    def test_nobody_looks_whether_it_is_allowed_before_the_person_has_said_yes(self):
        """macOS puts a program on the page of this permission in System Settings as soon as the
        program looks, switched off. So the recorder looks only where the list in force names a
        browser under `asked`, which it does once the person has said yes, and so do the commands.
        `JobOS state` does not look at all: a terminal runs it too, and would stand on that page as
        well."""
        whole = "\n".join(self.sources.values())
        self.assertEqual(whole.count("AXIsProcessTrusted()"), 1)
        self.assertEqual([row.strip() for row in whole.splitlines() if "hearsTitles()" in row], [
            "guard let list = files.list()?.hearing(hearsTitles()) else { return [:] }",
            "hears = hears || pictures && hearsTitles()",
            "func hearsTitles() -> Bool {",
            "let list = words.count == 3 ? "
            "FrontFiles(words[2]).list()?.hearing(hearsTitles()) : nil"])
        self.assertIn("    func hearing(_ allowed: @autoclosure () -> Bool) -> List {\n"
                      "        var list = self\n"
                      "        if !asked.isEmpty && !allowed() "
                      "{ (list.asked, list.unheard) = ([:], Set(asked.keys)) }\n"
                      "        return list\n    }\n", whole)

    def test_macos_asks_the_person_by_one_word_alone(self):
        """No start, no recording and no other question of JobOS brings macOS's window up."""
        whole = "\n".join(self.sources.values())
        self.assertEqual(re.findall(r"AXIsProcessTrustedWithOptions\(\[(\w+):", whole),
                         ["forApplications", "word"])
        self.assertEqual(whole.count("kAXTrustedCheckOptionPrompt"), 1)
        self.assertIn("let word = kAXTrustedCheckOptionPrompt.takeUnretainedValue()\n", whole)
        self.assertEqual(whole.count("askForTitles("), 2)       # the function and the word
        self.assertIn('case "titles" where words.count == 1:\n    askForTitles()\n', whole)

    def test_the_sources_do_nothing_else_that_the_permission_allows(self):
        for name, source in self.sources.items():
            for word in ELSEWHERE:
                self.assertFalse(word in source, f"{name} has {word}")


if __name__ == "__main__":
    unittest.main()
