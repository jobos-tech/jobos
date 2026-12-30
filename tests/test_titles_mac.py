"""What JobOS does on a Mac with the permission to control other applications.

macOS has one permission for all that a program can learn of the windows of others and do with them,
and tells the person so. JobOS says that it asks the browsers on its list for the titles of their
windows and does nothing else. These tests read the sources of the helper application and hold them
to that. What the application does with the answers is in `tests/test_leave_out_mac.py`.
"""

import re
import unittest

from tests.test_leave_out_mac import HELPER

ALLOWED = {
    "AXIsProcessTrusted",                       # whether the person has allowed it
    "AXUIElement", "AXUIElementCreateApplication", "AXUIElementSetMessagingTimeout", "AXError",
    "AXUIElementCopyAttributeValue", "kAXWindowsAttribute", "kAXTitleAttribute",
    "_AXUIElementGetWindow",                    # the number of a window in macOS's list
}
"""Every name of macOS's interface for screen readers that the sources may have."""

ELSEWHERE = (
    # The other things that the permission lets a program do: press keys and buttons, listen to the
    # keyboard and the mouse, and give orders to another application.
    "CGEventPost", "CGEventCreate", "CGEventTap", ".post(tap", "tapCreate", "postToPid",
    "addGlobalMonitor", "IOHIDManager", "IOHIDEvent", "NSAppleScript", "NSAppleEventDescriptor",
    "AESend", "ScriptingBridge", "SBApplication", "OSAScript",
)


def code(path) -> str:
    """The source without its comments, which may name what the code must not."""
    return "\n".join(re.sub(r"(^|\s)//.*", "", row)
                     for row in path.read_text(encoding="utf-8").splitlines())


class TheSources(unittest.TestCase):
    def setUp(self):
        self.sources = {path.name: code(path) for path in sorted(HELPER.glob("*.swift"))}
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

    def test_a_program_is_asked_at_one_place_and_only_one_whose_window_is_asked(self):
        """Behind that place is `Titles`, which takes the processes from the windows of the browsers
        under `asked`. The stories hold that it asks no other."""
        whole = "\n".join(self.sources.values())
        self.assertEqual(whole.count("AXUIElementCreateApplication("), 1)
        self.assertEqual(whole.count("func titles(of process: pid_t"), 1)
        self.assertEqual(re.findall(r".*\btitles\(of: .*", whole),
                         ["        DispatchQueue.global(qos: .userInitiated).async "
                          "{ then(titles(of: process, windows)) }"])
        self.assertEqual(whole.count(" = Titles("), 2)      # the one of the stories asks nobody

    def test_the_sources_do_nothing_else_that_the_permission_allows(self):
        for name, source in self.sources.items():
            for word in ELSEWHERE:
                self.assertFalse(word in source, f"{name} has {word}")


if __name__ == "__main__":
    unittest.main()
