"""The icon in the menu bar of a Mac: the lines between it and the Python program, which are in
`face_lines.json` for both.

The Python program is held against them on every system. On a Mac with Apple's compiler the Swift of
the icon is compiled with a program of the tests, `SHOWN`, which shows each line, opens the menu and
clicks through it.
"""

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from jobos import files
from jobos.client import icon_menu, leave_out, pairing
from tests import icon_case as case
from tests.icon_case import FIREFOX, NOW, SIGNAL

LINES = Path(__file__).with_name("face_lines.json")
HELPER = Path(icon_menu.__file__).parent / "recorder" / "macos_app"
FACE, MENU = HELPER / "Face.swift", HELPER / "Menu.swift"


def lines(kind):
    """What the lines of one kind have, in their order."""
    return [line[kind] for line in json.loads(LINES.read_text(encoding="utf-8")) if kind in line]


def keys(items):
    """The key of every item of a menu and of the menus below it, from top to bottom."""
    for _, key, below in items:
        yield from [key] * bool(key)
        yield from keys(below)


class ThePythonProgram(case.Computer):
    def setUp(self):
        super().setUp()
        leave_out.add(self.dirs, SIGNAL, "Signal")
        self.says = ["What is on this list is in no picture.", "The sound goes on."]
        self.menu = icon_menu.Menu(self.dirs, self.fail, clock=lambda: self.now,
                                   system=self.system)

    def as_line(self):
        """How things stand, as it arrives at the other end of the pipe."""
        state, menu = self.menu.shown()
        return json.loads(json.dumps({"state": state, "menu": menu}))

    def test_the_menu_of_every_state_is_a_line_of_the_file(self):
        found = [self.as_line()]
        self.front_is(FIREFOX, "Firefox", left_out=["KeePassXC"], how="cut")
        found.append(self.as_line())
        pairing.pause(self.flag, NOW + 1800)
        found.append(self.as_line())
        files.remove(self.flag)
        self.recorder_says("consent_needed")
        found.append(self.as_line())
        self.held = False
        found.append(self.as_line())
        self.assertEqual(found, lines("show"))

    def test_every_key_is_a_line_of_the_file_and_nothing_else_is(self):
        sent = dict.fromkeys(key for shown in lines("show") for key in keys(shown["menu"]))
        self.assertEqual(lines("chosen"), ["open", *sent])


class TheSwift(unittest.TestCase):
    """What can be told of it without a Mac."""

    def setUp(self):
        self.source = MENU.read_text(encoding="utf-8")

    def test_it_has_a_symbol_for_every_state(self):
        [table] = re.findall(r"static let symbols = \[(.*?)\]", self.source, re.S)
        symbols = dict(re.findall(r'"(\w+)": "([\w.]+)"', table))
        self.assertEqual(set(symbols), {shown["state"] for shown in lines("show")})
        self.assertEqual(len(set(symbols.values())), len(symbols), "each has a shape of its own")

    def test_it_knows_no_word_of_the_menu(self):
        def texts(items):
            for text, _, below in items:
                yield from [text] * bool(text)
                yield from texts(below)

        for text in {text for shown in lines("show") for text in texts(shown["menu"])}:
            with self.subTest(text):
                self.assertNotIn(text, self.source)

    def test_it_reads_every_field_of_a_word(self):
        face = FACE.read_text(encoding="utf-8")
        for field in {field for said in lines("say") for field in said}:
            with self.subTest(field):
                self.assertIn(f'said["{field}"]', face)
        self.assertIn("icon.say(title, text, keep: keep, ", face)

    def test_it_has_macos_ask_when_the_program_says_so_and_never_by_itself(self):
        face = FACE.read_text(encoding="utf-8")
        self.assertEqual([line.strip() for line in face.splitlines() if "ask()" in line], [
            "private func ask() {", 'if line["ask"] as? Bool == true { ask() }'])
        [asks] = re.findall(r"    private func ask\(\) \{\n(.*?)\n    \}\n", face, re.S)
        self.assertIn("center.requestAuthorization(", asks)
        self.assertEqual(face.count("requestAuthorization"), 1)


SHOWN = """
import AppKit

guard CGSessionCopyCurrentDictionary() != nil else {
    print("nobody is logged in at the screen")
    exit(3)
}
let data = try! Data(contentsOf: URL(fileURLWithPath: CommandLine.arguments[1]))
let lines = try! JSONSerialization.jsonObject(with: data) as! [[String: Any]]
let shows = lines.compactMap { $0["show"] as? [String: Any] }
let words = lines.compactMap { $0["say"] as? [String: Any] }
let app = NSApplication.shared
app.setActivationPolicy(.accessory)

/// The menu of `status` from its items: the text of each, whether it can be chosen, and the items
/// below it. Only the line between two groups has no text.
func told(_ menu: NSMenu) -> [Any] {
    menu.items.map { one -> [Any] in
        if one.isSeparatorItem { return ["", false, [Any]()] }
        let text = one.view.flatMap { texts($0).first }?.stringValue ?? one.title
        return [text.isEmpty ? "an item without a text" : text, one.isEnabled,
                one.submenu.map(told) ?? [Any]()]
    }
}

/// The texts in a view and in the views below it.
func texts(_ view: NSView) -> [NSTextField] {
    (view as? NSTextField).map { [$0] } ?? view.subviews.flatMap(texts)
}

/// Whether each text of the view can be read as a whole: it has the room that it needs, and lies
/// within the view.
func isWhole(_ view: NSView) -> Bool {
    texts(view).allSatisfy { text in
        let free = NSRect(x: 0, y: 0, width: text.frame.width, height: 10000)
        return text.cell!.cellSize(forBounds: free).height <= text.frame.height + 1
            && view.bounds.insetBy(dx: -1, dy: -1).contains(text.convert(text.bounds, to: view))
    }
}

func click(_ menu: NSMenu) {
    for (at, one) in menu.items.enumerated() {
        if let below = one.submenu {
            click(below)
        } else if one.isEnabled, !one.isSeparatorItem {
            menu.performActionForItem(at: at)
        }
    }
}

/// Let the main queue work for so long and take what comes for the program, as `NSApplication.run`
/// does. macOS 15 tells a program by an event alone that its icon has another place.
func wait(_ seconds: Double) {
    let end = Date(timeIntervalSinceNow: seconds)
    while let event = app.nextEvent(matching: .any, until: end, inMode: .default, dequeue: true) {
        app.sendEvent(event)
    }
}

var sent: [[String: Any]] = []
var answer: [String: Any]?
var status: StatusItem!
status = StatusItem { line in
    sent.append(line)
    // As the Python program does: a new line follows the word that the menu is about to be seen.
    if line["chosen"] as? String == "open", let answer {
        DispatchQueue.main.async { status.show(answer) }
    }
}

func opened() -> [Any] {
    status.menuNeedsUpdate(status.menu)
    return told(status.menu)
}

/// The menu that a click on the icon opens, empty where it opens none. The click returns when the
/// menu is closed.
func clicked() -> [Any] {
    sent = []
    let end = Timer(timeInterval: 0.5, repeats: false) { _ in status.menu.cancelTracking() }
    RunLoop.main.add(end, forMode: .common)
    status.item.button!.performClick(nil)
    end.invalidate()
    return sent.isEmpty ? [] : told(status.menu)
}

func bar() -> String { status.item.button!.title }

/// Whether the bubble stands, with nothing of it over the icon, and takes the clicks on itself.
func stands() -> Bool {
    let icon = status.item.button!.window!.frame
    return status.bubble!.isShown && status.hook!.isVisible
        && !status.hook!.frame.intersects(icon) && !status.hook!.ignoresMouseEvents
}

func isGone() -> Bool { !status.bubble!.isShown && !status.hook!.isVisible }

var shown: [Any] = []
for (at, show) in shows.enumerated() {
    // What it showed before is another one, so the menu can only be right by the answer.
    status.show(shows[(at + 1) % shows.count])
    answer = show
    sent = []
    let menu = opened()
    click(status.menu)
    shown.append(["menu": menu, "sent": sent, "image": status.item.button!.image != nil,
                  "label": status.item.button!.accessibilityLabel() ?? "",
                  "tip": status.item.button!.toolTip ?? "", "bar": bar(),
                  "records": status.records])
}

let (recording, paused, stopped) = (shows[0], shows[2], shows[4])

/// A word of the file, with several lines, as many a word of the system has.
typealias Word = (title: String, text: String, keep: Bool)
let said: [Word] = words.map { one in
    (one["title"] as! String,
     Array(repeating: one["text"] as! String, count: 5).joined(separator: " "),
     one["keep"] as? Bool ?? false)
}
let (ofTheWatch, ofAClick) = (said[0], said[1])

func say(_ word: Word, isRefused: Bool = false) {
    status.say(word.title, word.text, keep: word.keep, isRefused: isRefused)
}

answer = nil
status.show(recording)
let began = Date()
let known = opened().count
let waited = Date().timeIntervalSince(began)

/// Say a word in the state `before`, with the line of the state `after` behind it. What stands in
/// the bar then, whether there is a bubble, and how many items the menu has beside those of the
/// state when it is opened by a click, and when it is opened again.
func tried(_ word: Word, before: [String: Any], after: [String: Any],
           isRefused: Bool = false) -> [String: Any] {
    answer = before
    status.show(before)
    say(word, isRefused: isRefused)
    // The two lines come one after the other, and the main queue works in between.
    wait(0.1)
    answer = after
    status.show(after)
    wait(1.5)
    let (stood, bubble) = (bar(), stands())
    let button = status.item.button!
    let spoken = [button.accessibilityLabel(), button.image?.accessibilityDescription]
    let held = status.bubble!.contentViewController!.view
    let read = texts(held).map { $0.stringValue }, whole = isWhole(held)
    let first = clicked(), gone = isGone(), second = opened()
    let more = (after["menu"] as! [Any]).count
    return ["bar": stood, "bubble": bubble, "read": read, "whole": whole, "gone": gone,
            "first": first.count - more, "second": second.count - more,
            "text": Array(first.prefix(3)), "spoken": spoken.map { $0 ?? "" }]
}

let whileRecording = tried(ofTheWatch, before: recording, after: recording)
let whileStopped = tried(ofTheWatch, before: stopped, after: stopped, isRefused: true)
let besideAWord = tried(ofAClick, before: stopped, after: stopped)
answer = recording
status.show(recording)
let more = opened().count - (recording["menu"] as! [Any]).count
let again: [String: Any] = ["bar": bar(), "more": more]
let beforeItsState = tried(ofTheWatch, before: stopped, after: recording, isRefused: true)
let shownByMacOS = tried(ofTheWatch, before: stopped, after: stopped)
let ofADeletion = tried(ofAClick, before: paused, after: recording)
/// Where the icon begins on the screen, and the window under it, and the bubble.
func places() -> [CGFloat] {
    [status.item.button!.window!, status.hook!, status.bubble!.contentViewController!.view.window!]
        .map { $0.frame.minX }
}

let lastSaid = Date()
say(ofTheWatch)
wait(1.5)
let before = places()
// The icon takes more room to its left, as it does beside a sign of macOS that comes. On a busy Mac
// the bar needs a while for it.
status.item.button!.title = "a text of some length"
while places()[0] == before[0], Date().timeIntervalSince(lastSaid) < StatusItem.bubbleSeconds - 2 {
    wait(0.1)
}
wait(0.5)
let moved = [before, places()]
status.item.button!.title = ""
// The time of the bubbles before this one ends meanwhile, and leaves it standing.
wait(StatusItem.bubbleSeconds - 1 - Date().timeIntervalSince(lastSaid))
let last = stands()
wait(4)

let found: [String: Any] = [
    "shown": shown, "unanswered": ["count": known, "waited": waited],
    "recording": whileRecording, "stopped": whileStopped, "again": again,
    "beforeItsState": beforeItsState, "shownByMacOS": shownByMacOS, "ofADeletion": ofADeletion,
    "besideAWord": besideAWord, "moved": moved, "byItself": [last, isGone()]]
print(String(data: try! JSONSerialization.data(withJSONObject: found), encoding: .utf8)!)
"""
"""The program of the tests on a Mac. It takes the path of the file with the lines and prints what
came of them as one JSON object. It ends with 3 where nobody is logged in at the Mac's screen,
because a program has no menu bar there."""


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("swiftc"),
                     "only a Mac with Apple's compiler shows the icon")
class OnAMac(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as directory:
            main, program = Path(directory, "main.swift"), Path(directory, "shown")
            main.write_text(SHOWN, encoding="utf-8")
            subprocess.run(["swiftc", "-swift-version", "5", str(main), str(MENU), "-o",
                            str(program)], check=True, timeout=600)
            done = subprocess.run([str(program), str(LINES)], capture_output=True, text=True,
                                  timeout=120)
        if done.returncode == 3:
            raise unittest.SkipTest(done.stdout.strip())
        if done.returncode:
            raise AssertionError(f"{done.returncode}: {done.stderr}")
        cls.found = json.loads(done.stdout)

    def test_it_shows_every_line_and_sends_the_key_of_every_click(self):
        def as_shown(items):
            return [[text, bool(key or below), as_shown(below)] for text, key, below in items]

        def in_one_line(items):
            for text, can_be_chosen, below in items:
                self.assertLessEqual(max(map(len, text.split("\n"))), 64)
                yield [text.replace("\n", " "), can_be_chosen, list(in_one_line(below))]

        for line, found in zip(lines("show"), self.found["shown"], strict=True):
            with self.subTest(line["state"]):
                self.assertEqual(list(in_one_line(found["menu"])), as_shown(line["menu"]))
                self.assertEqual(found["sent"], [{"chosen": "open"}] + [
                    {"chosen": key} for key in keys(line["menu"])])
                self.assertEqual((found["label"], found["tip"]), (line["menu"][0][0],) * 2)
                self.assertEqual((found["image"], found["bar"]), (True, ""))
                self.assertEqual(found["records"], line["state"] in ("recording", "left_out"))

    def test_a_menu_that_gets_no_answer_opens_with_what_it_knows(self):
        found = self.found["unanswered"]
        self.assertEqual(found["count"], len(lines("show")[0]["menu"]))
        self.assertGreater(found["waited"], 0.4)
        self.assertLess(found["waited"], 5)

    def is_said(self, word, case_, bar, first, second):
        """The bubble has this word of the file and goes when the menu opens, which begins with it.
        So many more items stand there at the first opening, and at the second."""
        title, text = word["title"], " ".join([word["text"]] * 5)
        with self.subTest(case_):
            found = self.found[case_]
            self.assertEqual((found["bubble"], found["gone"]), (True, True))
            self.assertEqual(found["read"], [title, text])
            self.assertTrue(found["whole"], "the bubble cuts its text off")
            self.assertEqual(found["bar"], bar)
            self.assertEqual((found["first"], found["second"]), (first, second))
            self.assertEqual([[said.replace("\n", " "), *more] for said, *more in found["text"]],
                             [[title, False, []], [text, False, []], ["", False, []]])

    def test_a_word_that_macos_does_not_show_is_said_by_the_icon(self):
        """Once while JobOS records, and until it records again where it does not."""
        word = lines("say")[0]
        self.is_said(word, "recording", bar="", first=3, second=0)
        self.is_said(word, "stopped", bar="not recording", first=3, second=3)
        self.is_said(word, "beforeItsState", bar="", first=3, second=0)
        self.assertEqual(self.found["again"], {"bar": "", "more": 0})
        self.assertEqual(self.found["byItself"], [True, True], "a bubble goes after some seconds")

    def test_what_came_of_a_click_is_said_by_the_icon_always(self):
        """When a deletion ends, macOS records again and holds the notification back, and the icon
        still shows the pause. What stands because nothing is recorded stays beside it."""
        word = lines("say")[1]
        self.is_said(word, "ofADeletion", bar="", first=3, second=0)
        self.is_said(word, "besideAWord", bar="not recording", first=6, second=3)

    def test_voiceover_reads_the_whole_sentence_where_the_bar_says_less(self):
        """From the label of the button. Its picture has the same sentence."""
        sentence = lines("show")[4]["menu"][0][0]
        for case_ in ("stopped", "besideAWord"):
            with self.subTest(case_):
                found = self.found[case_]
                self.assertEqual((found["bar"], found["spoken"]),
                                 ("not recording", [sentence, sentence]))

    def test_the_bubble_goes_with_the_icon(self):
        """When a deletion has ended, macOS puts its sign for a recording beside the icon, which
        moves. The bubble would then point at that sign."""
        (icon, hook, bubble), (icon_then, hook_then, bubble_then) = self.found["moved"]
        self.assertLess(icon_then, icon)
        self.assertEqual((hook, hook_then), (icon, icon_then))
        self.assertLess(bubble_then, bubble)

    def test_a_word_that_macos_shows_is_not_said_by_the_icon(self):
        found = self.found["shownByMacOS"]
        self.assertEqual((found["bubble"], found["bar"], found["first"], found["second"]),
                         (False, "", 0, 0))


if __name__ == "__main__":
    unittest.main()
