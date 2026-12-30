"""What Chrome, Edge and Brave tell the helper application for macOS of their windows.

They answer an Apple Event with the kind, the place and the title of each window. `KINDS` has what
follows from an answer for the windows of macOS's own list, and the stories have what gets into the
film meanwhile. Both are answered by the application itself, on a Mac with Apple's compiler
(`tests/test_leave_out_mac.py`). The tests at the end read its sources on every system and hold them
to what the person is told: JobOS asks for these three things and has the browser do nothing.
"""

import plistlib
import re
import unittest

from tests import test_leave_out_mac as mac
from tests.test_leave_out_mac import EDITOR, LISTED, WHOLE, WORK, begin, story, stream, written
from tests.test_titles_mac import code

GNU, EMU = "com.example.gnu", "com.example.emu"
TELLS = {**LISTED, "events": [EMU, GNU]}
NORMAL, PRIVATE = "normal", "incognito"


# -- which window it is ----------------------------------------------------------------------------

HERE, THERE = [100, 100, 900, 600], [150, 150, 900, 600]


def kinds(says, told, there, found, known=()):
    """One answer of a browser. `told` has its windows as it tells them, and `there` those of its
    process in macOS's list, each with its number. `known` has the kinds of those that were known
    before, and `found` the ones that are known now of all the others. A `sheet` is none of the
    browser's windows, and one that is not in `found` is not known yet."""
    known = dict(known)
    return {"case": says, "told": told, "there": there,
            "known": {str(number): kind for number, kind in known.items()},
            "open": [number for number, _, _ in there if number not in known],
            "kinds": {str(number): kind for number, kind in found.items()}}


KINDS = [
    kinds("a window is known by its place",
          [[PRIVATE, HERE, "Mail"], [NORMAL, THERE, "News"]],
          [[2, HERE, "Mail"], [1, THERE, "News"]], {2: "private", 1: "ordinary"}),
    kinds("its title is not asked for where its place says it",
          [[PRIVATE, HERE, "Mail (3)"]], [[2, HERE, "Mail (2)"]], {2: "private"}),
    kinds("whatever is not the word for an ordinary window is private",
          [["guest", HERE, "Mail"], ["", THERE, "News"]],
          [[2, HERE, "Mail"], [1, THERE, "News"]], {2: "private", 1: "private"}),
    kinds("a place can be a point off, as macOS rounds it",
          [[PRIVATE, [101, 99, 900, 600], "Mail"]], [[2, HERE, "Mail"]], {2: "private"}),
    kinds("and no more than that", [[PRIVATE, [102, 100, 900, 600], "Mail"]],
          [[2, HERE, "Mail"]], {}),
    kinds("another size at the same corner is another place",
          [[PRIVATE, [100, 100, 900, 602], "Mail"]], [[2, HERE, "Mail"]], {}),
    kinds("two at one place are told apart by their titles",
          [[PRIVATE, HERE, "Mail"], [NORMAL, HERE, "News"]],
          [[2, HERE, "Mail"], [1, HERE, "News"]], {2: "private", 1: "ordinary"}),
    kinds("with one title neither of them is known",
          [[PRIVATE, HERE, "Mail"], [NORMAL, HERE, "Mail"]],
          [[2, HERE, "Mail"], [1, HERE, "Mail"]], {}),
    kinds("nor where the title is another one than either has",
          [[PRIVATE, HERE, "Mail"], [NORMAL, HERE, "News"]],
          [[2, HERE, "Maps"], [1, HERE, "News"]], {1: "ordinary"}),
    kinds("two of one kind need no title",
          [[PRIVATE, HERE, "Mail"], [PRIVATE, HERE, "News"]],
          [[2, HERE, "Maps"], [1, HERE, "Maps"]], {2: "private", 1: "private"}),
    kinds("one that was known stands for itself, also at the same place with the same title",
          [[PRIVATE, HERE, "Mail"], [NORMAL, HERE, "Mail"]],
          [[2, HERE, "Mail"], [1, HERE, "Mail"]], {2: "private"}, {1: "ordinary"}),
    kinds("and so does a private one, for an ordinary window that lies on it",
          [[NORMAL, HERE, "Mail"], [PRIVATE, HERE, "Mail"]],
          [[1, HERE, "Mail"], [2, HERE, "Mail"]], {1: "ordinary"}, {2: "private"}),
    kinds("of two known ones at one place each stands for one",
          [[PRIVATE, HERE, "Mail"], [NORMAL, HERE, "News"], [NORMAL, HERE, "Mail"]],
          [[3, HERE, "Mail"], [1, HERE, "News"], [2, HERE, "Mail"]], {3: "private"},
          {1: "ordinary", 2: "ordinary"}),
    kinds("one that the browser does not have is a sheet or the like",
          [[NORMAL, HERE, "News"]], [[3, THERE, "Open"], [1, HERE, "News"]], {3: "sheet"},
          {1: "ordinary"}),
    kinds("also one that is as large as the window that it belongs to",
          [[NORMAL, HERE, "News"]], [[3, HERE, "Open"], [1, HERE, "News"]], {3: "sheet"},
          {1: "ordinary"}),
    kinds("it is not known for one while a window of the browser is nowhere: that one can be on "
          "its way", [[NORMAL, HERE, "News"], [PRIVATE, [400, 400, 900, 600], "Mail"]],
          [[2, THERE, "Mail"], [1, HERE, "News"]], {}, {1: "ordinary"}),
    kinds("nor while a known one is on its way", [[NORMAL, [90, 90, 900, 600], "News"]],
          [[3, THERE, "Open"], [1, HERE, "News"]], {}, {1: "ordinary"}),
    kinds("a window in the Dock is in both lists, and hinders nobody",
          [[NORMAL, HERE, "News"], [PRIVATE, [400, 400, 900, 600], "Mail"]],
          [[3, THERE, "Open"], [1, HERE, "News"], [2, [400, 400, 900, 600], "Mail"]],
          {3: "sheet", 2: "private"}, {1: "ordinary"}),
    kinds("a browser that has no window tells of none", [], [[3, HERE, "Open"]], {3: "sheet"}),
]


# -- the film meanwhile ----------------------------------------------------------------------------

def tells(app, title, number, mode=None, box=HERE, **more):
    """A window of such a browser. The browser calls its kind `mode`, and without that it is none
    that the browser counts among its windows. With `told_box` among the rest the browser tells
    another place of it than macOS's list has."""
    told_box = more.pop("told_box", box)
    return {**mac.window(app, box, title=title, **more), "number": number, "mode": mode,
            "told_box": told_box}


PAGE = tells(GNU, "News", 1, NORMAL, front=True)
SECRET = tells(GNU, "Mail", 2, PRIVATE, THERE, front=True)
SHEET = tells(GNU, "Open", 3, None, THERE)
WITHOUT_SECRET = {"cut": [GNU], "keeps": {GNU: [1]}}
FILLS = mac.window(EDITOR, WHOLE, title="Letter")


def browses(*windows, listed=TELLS, running=(GNU, EMU, EDITOR), **more):
    at, what = begin(listed, running, [*windows, FILLS])
    return at, {**what, **more}


def shows(at, *windows):
    return at, {"windows": [*windows, FILLS]}


def now(at, left_out=(), since=None, how="cut"):
    return {"at": at, "front": {"app": GNU, "name": "Gnu"}, "left_out": [*left_out], "how": how,
            "since": since, "seen": None, "error": ""}


STORIES = [
    story("a browser is asked once about an ordinary window, and no picture waits for it",
          [browses(PAGE), *stream(0.05, 1.95)], written(0.05, 1.95), 1.99, wants=False, looks=40,
          asked=[[0.0, GNU, [1]]], browsers={EMU: "open", GNU: "allowed"}),
    story("its new private window is in no picture, and nothing is plain",
          [browses(PAGE), *stream(0.05, 3.05), shows(1.0, SECRET, PAGE), (1.32, WITHOUT_SECRET)],
          written(0.05, 0.95) + written(1.45, 3.05), 3.09, wants=False, cut=1,
          asked=[[0.0, GNU, [1]], [1.0, GNU, [2]]], now=now(3.09, ["Gnu (private)"], 1.05)),
    story("one of which the browser says nothing is in none either: it is left out after half a "
          "second, until which the film waits",
          [browses(PAGE), (0.5, {"answers": {GNU: None}}), *stream(0.05, 3.05),
           shows(1.0, SECRET, PAGE), (1.72, WITHOUT_SECRET)],
          written(0.05, 0.95) + written(1.85, 3.05), 3.09, wants=False, cut=1,
          now=now(3.09, ["Gnu (perhaps private)"], 1.5)),
    story("the filter is wanted after that half second and not before",
          [browses(PAGE), (0.5, {"answers": {GNU: None}}), shows(1.0, SECRET, PAGE)], None, 1.45,
          wants=False),
    story("it is wanted from then on",
          [browses(PAGE), (0.5, {"answers": {GNU: None}}), shows(1.0, SECRET, PAGE)], None, 1.55,
          wants=True),
    story("where the filter is late the film is plain after a second",
          [browses(PAGE), (0.5, {"answers": {GNU: None}}), *stream(0.05, 2.55),
           shows(1.0, SECRET, PAGE)], written(0.05, 0.95) + [[2.0, "plain"]], 2.59, wants=True),
    story("it is let in once the browser has said that it is an ordinary one",
          [browses(PAGE), (0.5, {"answers": {GNU: None}}), *stream(0.05, 3.95),
           shows(1.0, tells(GNU, "Maps", 4, NORMAL, THERE), PAGE), (1.72, WITHOUT_SECRET),
           (2.5, {"answers": {GNU: 0.02}}), (3.12, {"cut": [GNU], "keeps": {GNU: [1, 4]}})],
          written(0.05, 0.95) + written(1.85, 3.95), 3.99, now=now(3.99), wants=True),
    story("while macOS asks the person about a browser, none of its windows is in a picture, and "
          "everything else is",
          [browses(PAGE, answers={GNU: 60}), (0.72, {"cut": [GNU], "keeps": {GNU: []}}),
           *stream(0.05, 2.95)], written(0.85, 2.95), 2.99, wants=False,
          asked=[[0.0, GNU, [1]]], browsers={EMU: "open", GNU: "open"},
          now=now(2.99, ["Gnu (perhaps private)"], 0.5)),
    story("one that hangs does not keep another from being asked",
          [browses(PAGE), (0.5, {"answers": {GNU: None}}), *stream(0.05, 1.45),
           shows(1.0, tells(EMU, "Mail", 7, PRIVATE), SECRET, PAGE)],
          written(0.05, 0.95), 1.49, asked=[[0.0, GNU, [1]], [1.0, EMU, [7]], [1.0, GNU, [2]]],
          browsers={EMU: "allowed", GNU: "allowed"}, now=now(1.49, ["Emu (private)"], 1.05)),
    story("where macOS does not allow it the windows are like all others",
          [browses(SECRET, PAGE, answers={GNU: "refused"}), *stream(0.05, 1.95),
           shows(1.0, tells(GNU, "Mail", 5, PRIVATE), SECRET, PAGE)],
          written(0.05, 1.95), 1.99, wants=False, asked=[[0.0, GNU, [1, 2]]],
          browsers={EMU: "open", GNU: "refused"}, now=now(1.99)),
    story("and half a minute later the browser is asked again",
          [browses(SECRET, PAGE, answers={GNU: "refused"}), (20.0, {"answers": {GNU: 0.02}})],
          None, 31.0, wants=True, asked=[[0.0, GNU, [1, 2]], [30.1, GNU, [1, 2]]],
          browsers={EMU: "open", GNU: "allowed"}),
    story("what macOS answered last holds for a browser that does not run",
          [browses(listed=TELLS, running=[EDITOR])], None, 2.0, asked=[],
          last={GNU: "refused", EMU: "allowed"}, browsers={EMU: "allowed", GNU: "refused"}),
    story("and nobody waits for one that was refused last, before it has answered",
          [browses(SECRET, PAGE, answers={GNU: None}), *stream(0.05, 0.45)], written(0.05, 0.45),
          0.49, wants=False, last={GNU: "refused"}, browsers={EMU: "open", GNU: "refused"}),
    story("what was so of a browser that is not on the list any more is forgotten",
          [browses(PAGE, listed=LISTED)], None, 1.0, asked=[], last={GNU: "allowed"}, browsers={}),
    story("before the person has said yes nobody is asked, and the windows are like all others",
          [browses(PAGE, listed=LISTED), *stream(0.05, 1.95), shows(1.0, SECRET, PAGE)],
          written(0.05, 1.95), 1.99, wants=False, looks=2, asked=[], browsers={}),
    story("a window that is moved is asked about until both have one place for it",
          [browses(PAGE), *stream(0.05, 1.95),
           shows(1.0, tells(GNU, "Maps", 4, NORMAL, THERE, told_box=[140, 150, 900, 600]), PAGE),
           shows(1.25, tells(GNU, "Maps", 4, NORMAL, THERE), PAGE)],
          written(0.05, 0.95) + written(1.35, 1.95), 1.99, wants=False,
          asked=[[0.0, GNU, [1]], [1.0, GNU, [4]], [1.15, GNU, [4]], [1.3, GNU, [4]]]),
    story("one that is moved for longer is left out until then, and asked about once a second in "
          "the end",
          [browses(PAGE), *stream(0.05, 3.95), (1.72, WITHOUT_SECRET),
           shows(1.0, tells(GNU, "Maps", 4, NORMAL, THERE, told_box=[140, 150, 900, 600]), PAGE),
           shows(2.5, tells(GNU, "Maps", 4, NORMAL, THERE), PAGE)],
          written(0.05, 0.95) + written(1.85, 3.95), 3.99, wants=True, asked=[
              [0.0, GNU, [1]], *([round(1 + 0.15 * times, 2), GNU, [4]] for times in range(10)),
              [3.4, GNU, [4]]]),
    story("a private and an ordinary one that nobody can tell apart are both left out",
          [browses(tells(GNU, "Mail", 2, PRIVATE, front=True), tells(GNU, "Mail", 4, NORMAL)),
           (0.72, {"cut": [GNU], "keeps": {GNU: []}}), *stream(0.05, 1.95)],
          written(0.85, 1.95), 1.99, wants=False, now=now(1.99, ["Gnu (perhaps private)"], 0.5)),
    story("a sheet is none of its windows and holds the film for a second",
          [browses(PAGE), *stream(0.05, 4.55), shows(1.0, SHEET, PAGE)],
          written(0.05, 0.95) + written(2.05, 4.55), 4.59, wants=False, now=now(4.59)),
    story("beside a private window it is not let through, because it can be that one's",
          [browses(SECRET, PAGE), (0.0, WITHOUT_SECRET), shows(1.0, SHEET, SECRET, PAGE)],
          [[0.25, "single"]], 4.0, wants=False),
    story("the list of suggestions has no title: nobody is asked about it and it holds nothing",
          [browses(PAGE), *stream(0.05, 1.95), shows(1.0, tells(GNU, "", 6, box=THERE), PAGE)],
          written(0.05, 1.95), 1.99, wants=False, asked=[[0.0, GNU, [1]]]),
    story("one that comes back from the Dock is known at once and not asked about again",
          [browses(SECRET, PAGE), (0.0, WITHOUT_SECRET), shows(1.0, PAGE), (1.72, {"cut": []}),
           *stream(2.05, 4.05), shows(3.0, SECRET, PAGE), (3.22, WITHOUT_SECRET)],
          [[0.25, "single"], [1.95, "single"]] + written(2.05, 2.95) + written(3.35, 4.05), 4.09,
          wants=False, asked=[[0.0, GNU, [1, 2]]]),
    story("the windows of a browser that has ended are forgotten, and its new ones waited for",
          [browses(PAGE), (0.5, {"answers": {GNU: None}}),
           (1.0, {"running": [EMU, EDITOR], "windows": WORK}),
           (1.5, {"running": [GNU, EMU, EDITOR]}), shows(2.0, PAGE), *stream(0.05, 2.45)],
          written(0.05, 1.95), 2.49, asked=[[0.0, GNU, [1]], [2.0, GNU, [1]]]),
]


class TheTable(unittest.TestCase):
    def test_no_two_cases_have_one_name(self):
        named = [one["case"] for one in (*KINDS, *STORIES)]
        self.assertEqual(len(set(named)), len(named))


class TheHelper(mac.Built):
    def test_which_window_is_which_follows_from_the_answer(self):
        for one, answer in zip(KINDS, self.judged(KINDS)):
            with self.subTest(one["case"]):
                self.assertEqual(answer, {"kinds": one["kinds"]})

    def test_each_story_has_its_film(self):
        for one, answer in zip(STORIES, self.judged(STORIES)):
            answer["asked"].sort()
            with self.subTest(one["case"]):
                for name in ("film", "looks", "wants", "cut", "now", "asked", "browsers"):
                    if one.get(name) is not None:
                        self.assertEqual(answer[name], one[name], name)


# -- what the sources ask for ----------------------------------------------------------------------

EVENTS = ("NSAppleEventDescriptor", "AEDeterminePermissionToAutomateTarget", "sendEvent")
SCRIPTS = ("NSAppleScript", "OSAScript", "OSACompile", "ScriptingBridge", "SBApplication", "AESend",
           "osascript", "NSUserScriptTask")


class TheSources(unittest.TestCase):
    """The permission would let JobOS have the browser do whatever a script can: open and close
    windows, read and change pages. So the sources are held to what the person is told."""

    def setUp(self):
        self.sources = {path.name: code(path) for path in sorted(mac.HELPER.glob("*.swift"))}
        self.events = self.sources["Events.swift"]
        self.whole = "\n".join(self.sources.values())

    def test_nothing_else_sends_an_event_and_nobody_runs_a_script(self):
        for name, source in self.sources.items():
            for word in (*EVENTS, *SCRIPTS):
                if name != "Events.swift" or word in SCRIPTS:
                    self.assertFalse(word in source, f"{name} has {word}")

    def test_three_things_are_asked_for_and_none_is_set(self):
        """The codes are those of the dictionaries of the browsers: the mode of a window, its
        bounds and its name. `core getd` is the event that asks for something. A window is closed,
        a page is opened and a script is run by other events."""
        self.assertEqual(re.findall(r'case (\w+) = "(....)"', self.events),
                         [("mode", "mode"), ("place", "pbnd"), ("title", "pnam")])
        self.assertEqual(sorted(set(re.findall(r'"([^"]{4})"', self.events))),
                         ["----", "abso", "all ", "core", "cwin", "form", "from", "getd", "indx",
                          "mode", "obj ", "pbnd", "pnam", "prop", "seld", "want"])
        self.assertEqual(self.events.count("eventClass:"), 1)
        self.assertEqual(self.events.count(".sendEvent("), 1)

    def test_an_event_goes_to_a_process_and_so_starts_no_browser(self):
        """One that goes to the name of an application has macOS start it."""
        self.assertEqual(self.events.count("NSAppleEventDescriptor(processIdentifier: "), 2)
        self.assertNotRegex(self.whole, r"NSAppleEventDescriptor\((bundleIdentifier|applicationURL)")

    def test_macos_asks_the_person_only_for_the_recording_and_for_the_command(self):
        """Both ask for the browsers that the list has under `events` alone, which it has once the
        person has said yes. The list of windows, and what a command says of the browsers, have
        macOS ask nobody."""
        self.assertEqual([row.strip() for row in self.whole.splitlines()
                          if re.search(r"asks: \w", row) and "func " not in row], [
            "switch permission(process, asks: asks) {",
            "let said = asks ? permission(process, asks: true)",
            ": soon { permission(process, asks: false) } ?? .open",
            "switch soon({ tells(process, asks: false) }) {",
            "then(byEvent ? tells(process, asks: true) : titles(of: process, windows))",
            "printJSON(browsers(words[2], asks: words.count == 4))"])

    def test_the_person_reads_in_the_window_of_macos_what_is_asked(self):
        said = plistlib.loads((mac.HELPER / "Info.plist").read_bytes())
        self.assertEqual(
            said["NSAppleEventsUsageDescription"],
            "JobOS asks only which windows are private, and their place and title, to keep the "
            "private ones out of the recording. It reads no page and changes nothing.")


if __name__ == "__main__":
    unittest.main()
