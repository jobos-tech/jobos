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
STRIP = [15, 489, 120, 132]     # where macOS lists a window that Stage Manager has at the side


def kinds(says, told, there, found, known=(), later=()):
    """One answer of a browser. `told` has its windows as it tells them, and `there` those of its
    process in macOS's list, each with its number. `known` has the kinds of those that were known
    before, and `found` the ones that are known now of all the others. A `sheet` is none of the
    browser's windows, and one that is not in `found` is not known yet. Those of `later` have come
    after the browser was asked."""
    known = dict(known)
    return {"case": says, "told": told, "there": there,
            "known": {str(number): kind for number, kind in known.items()},
            "open": [number for number, _, _ in there if number not in (*known, *later)],
            "kinds": {str(number): kind for number, kind in found.items()}}


KINDS = [
    kinds("a window is known by its place",
          [[PRIVATE, HERE, "Mail"], [NORMAL, THERE, "News"]],
          [[2, HERE, "Mail"], [1, THERE, "News"]], {2: "private", 1: "ordinary"}),
    kinds("its title is not asked for where its place says it",
          [[PRIVATE, HERE, "Mail (3)"]], [[2, HERE, "Mail (2)"]], {2: "private"}),
    kinds("a place can be a point off, as macOS rounds it",
          [[PRIVATE, [101, 99, 900, 600], "Mail (3)"]], [[2, HERE, "Mail (2)"]], {2: "private"}),
    kinds("and no more than that", [[PRIVATE, [102, 100, 898, 600], "Mail (3)"]],
          [[2, HERE, "Mail (2)"]], {}),
    kinds("another height at the same corner is another place",
          [[PRIVATE, [100, 100, 900, 602], "Mail (3)"]], [[2, HERE, "Mail (2)"]], {}),
    kinds("and so is another width",
          [[PRIVATE, [100, 100, 902, 600], "Mail (3)"]], [[2, HERE, "Mail (2)"]], {}),
    kinds("two at one place are told apart by their titles",
          [[PRIVATE, HERE, "Mail"], [NORMAL, HERE, "News"]],
          [[2, HERE, "Mail"], [1, HERE, "News"]], {2: "private", 1: "ordinary"}),
    kinds("with one title neither of them is known",
          [[PRIVATE, HERE, "Mail"], [NORMAL, HERE, "Mail"]],
          [[2, HERE, "Mail"], [1, HERE, "Mail"]], {}),
    kinds("nor where a title is another one than either has: that can be the ordinary one's",
          [[PRIVATE, HERE, "Mail"], [NORMAL, HERE, "News"]],
          [[2, HERE, "Maps"], [1, HERE, "News"]], {}),
    kinds("a private one has taken the title of an ordinary one since the browser was asked",
          [[PRIVATE, HERE, "Mail"], [NORMAL, HERE, "News"]],
          [[2, HERE, "News"], [1, HERE, "News"]], {}),
    kinds("and so it has while the title of that one changed as well",
          [[PRIVATE, HERE, "Mail"], [NORMAL, HERE, "News"]],
          [[2, HERE, "News"], [1, HERE, "Maps"]], {}),
    kinds("an ordinary one has taken that of a private one, and is not left out for good",
          [[PRIVATE, HERE, "Mail"], [NORMAL, HERE, "News"]],
          [[2, HERE, "Maps"], [1, HERE, "Mail"]], {}),
    kinds("one of two private ones of one title has taken that of an ordinary one",
          [[PRIVATE, HERE, "Mail"], [PRIVATE, HERE, "Mail"], [NORMAL, HERE, "News"]],
          [[2, HERE, "Mail"], [5, HERE, "News"], [1, HERE, "Maps"]], {}),
    kinds("where the list has a title more often than the browser nobody knows which one it is",
          [[NORMAL, HERE, "News"]], [[2, HERE, "News"], [1, HERE, "News"]], {}),
    kinds("also where every title of the browser is there",
          [[PRIVATE, HERE, "Mail"], [NORMAL, HERE, "News"]],
          [[2, HERE, "Mail"], [5, HERE, "News"], [1, HERE, "News"]], {}),
    kinds("an ordinary one has come to the place of a private one, whose title has changed: it "
          "would stand for that one, and the private one for it",
          [[NORMAL, THERE, "Mail"], [PRIVATE, HERE, "Mail"]],
          [[1, HERE, "Mail"], [2, HERE, "News"]], {}),
    kinds("nor is a private one known where more are at its place than the browser told there",
          [[NORMAL, THERE, "News"], [PRIVATE, HERE, "Mail"]],
          [[1, HERE, "Mail"], [2, HERE, "Maps"]], {}),
    kinds("so nothing is known at the place of a sheet that is as large as its window",
          [[NORMAL, HERE, "News"]], [[3, HERE, "Open"], [1, HERE, "News"]], {}),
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
    kinds("a known one stands for the one of its kind that has its title",
          [[NORMAL, HERE, "News"], [NORMAL, HERE, "Mail"], [PRIVATE, HERE, "Mail"]],
          [[1, HERE, "Mail"], [2, HERE, "Mail"], [4, HERE, "News"]],
          {2: "private", 4: "ordinary"}, {1: "ordinary"}),
    kinds("and for the one of its kind where its title has changed meanwhile",
          [[PRIVATE, HERE, "Mail"], [NORMAL, HERE, "Maps"]],
          [[2, HERE, "Maps"], [1, HERE, "News"]], {2: "private"}, {1: "ordinary"}),
    kinds("one that the browser does not have is a sheet or the like",
          [[NORMAL, HERE, "News"]], [[3, THERE, "Open"], [1, HERE, "News"]], {3: "sheet"},
          {1: "ordinary"}),
    kinds("also one that is as large as the window that it belongs to",
          [[NORMAL, HERE, "News"]], [[3, HERE, "Open"], [1, HERE, "News"]], {3: "sheet"},
          {1: "ordinary"}),
    kinds("it is not known for one while a window of the browser is nowhere: that one can be on "
          "its way", [[NORMAL, HERE, "News"], [PRIVATE, [400, 400, 900, 600], "Mail (3)"]],
          [[2, THERE, "Mail (2)"], [1, HERE, "News"]], {}, {1: "ordinary"}),
    kinds("nor while the browser has that one where a known one is",
          [[NORMAL, HERE, "News"], [PRIVATE, HERE, "Mail (3)"]],
          [[1, HERE, "News"], [2, THERE, "Mail (2)"]], {}, {1: "ordinary"}),
    kinds("nor while a known one is on its way with another title",
          [[NORMAL, [90, 90, 900, 600], "News"]],
          [[3, THERE, "Open"], [1, HERE, "Maps"]], {}, {1: "ordinary"}),
    kinds("nor is one known for an ordinary one while a private one is nowhere: that one can have "
          "come to the place of the other",
          [[PRIVATE, THERE, "Mail"], [NORMAL, HERE, "News"]],
          [[2, HERE, "Mail (2)"], [1, HERE, "News"]], {}),
    kinds("one that is known stands for itself by its title where it is on its way",
          [[PRIVATE, [140, 150, 900, 600], "Mail"], [NORMAL, HERE, "News"]],
          [[2, THERE, "Mail"], [1, HERE, "News"]], {1: "ordinary"}, {2: "private"}),
    kinds("with another title it can be another one that is",
          [[PRIVATE, [140, 150, 900, 600], "Mail"], [NORMAL, HERE, "News"]],
          [[2, THERE, "Maps"], [1, HERE, "News"]], {}, {2: "private"}),
    kinds("and with the title of a window of the other kind too",
          [[PRIVATE, [140, 150, 900, 600], "Mail"], [NORMAL, HERE, "News"]],
          [[4, THERE, "Mail"], [1, HERE, "News"]], {}, {4: "ordinary"}),
    kinds("an ordinary one that is nowhere hinders neither",
          [[NORMAL, [400, 400, 900, 600], "Maps"], [NORMAL, HERE, "News"],
           [PRIVATE, THERE, "Mail"]],
          [[4, [500, 400, 900, 600], "Chat"], [1, HERE, "News"], [2, THERE, "Mail"]],
          {1: "ordinary", 2: "private"}),
    kinds("a window that is on its way is known by its title",
          [[NORMAL, [400, 400, 900, 600], "Maps"], [PRIVATE, [90, 90, 900, 600], "Mail"]],
          [[4, HERE, "Maps"], [2, THERE, "Mail"]], {2: "private"}),
    kinds("two that change places are not known while their titles say another thing than that",
          [[PRIVATE, HERE, "Mail"], [NORMAL, THERE, "News"]],
          [[2, THERE, "Mail"], [1, HERE, "News"]], {}),
    kinds("the same title at both places says nothing",
          [[PRIVATE, HERE, "Mail"], [NORMAL, THERE, "Mail"]],
          [[2, HERE, "Mail"], [1, THERE, "Mail"]], {2: "private", 1: "ordinary"}),
    kinds("Stage Manager has windows at the side, which are at no place of the answer: a private "
          "one is known by its title", [[PRIVATE, HERE, "Mail"], [NORMAL, THERE, "News"]],
          [[2, STRIP, "Mail"], [1, STRIP, "News"]], {2: "private"}),
    kinds("then an ordinary one is too", [[PRIVATE, HERE, "Mail"], [NORMAL, THERE, "News"]],
          [[2, STRIP, "Mail"], [1, STRIP, "News"]], {1: "ordinary"}, {2: "private"}),
    kinds("a browser tells every one of them where it is on the stage, so that several are at one "
          "place of which the list has one there",
          [[NORMAL, HERE, "News"], [NORMAL, HERE, "Maps"], [PRIVATE, HERE, "Mail"]],
          [[1, HERE, "News"], [4, STRIP, "Maps"], [2, STRIP, "Mail"]], {2: "private"}),
    kinds("the ordinary ones are known once each private one is found",
          [[NORMAL, HERE, "News"], [NORMAL, HERE, "Maps"], [PRIVATE, HERE, "Mail"]],
          [[1, HERE, "News"], [4, STRIP, "Maps"], [2, STRIP, "Mail"]],
          {1: "ordinary", 4: "ordinary"}, {2: "private"}),
    kinds("with one title none of them is known, and the one at the side is no sheet",
          [[NORMAL, HERE, "Mail"], [PRIVATE, HERE, "Mail"]],
          [[1, HERE, "Mail"], [2, STRIP, "Mail"]], {}),
    kinds("a sheet on the stage does not count for the private one at the side",
          [[NORMAL, HERE, "News"], [PRIVATE, HERE, "Mail"]],
          [[1, HERE, "News"], [3, HERE, "Open"], [2, STRIP, "Mail"]], {2: "private"}),
    kinds("nor does it once that one is known",
          [[NORMAL, HERE, "News"], [PRIVATE, HERE, "Mail"]],
          [[1, HERE, "News"], [3, HERE, "Open"], [2, STRIP, "Mail"]], {}, {2: "private"}),
    kinds("nor for an ordinary one at the side",
          [[NORMAL, HERE, "News"], [NORMAL, HERE, "Maps"]],
          [[1, HERE, "News"], [3, HERE, "Open"], [4, STRIP, "Maps"]],
          {3: "sheet", 4: "ordinary"}, {1: "ordinary"}),
    kinds("a sheet of a private window is not taken for an ordinary one that is at the side",
          [[PRIVATE, HERE, "Mail"], [NORMAL, HERE, "Maps"]],
          [[2, HERE, "Mail"], [3, HERE, "Open"], [4, STRIP, "Maps"]],
          {3: "sheet", 4: "ordinary"}, {2: "private"}),
    kinds("one on the stage is known by its title while the others are at the side",
          [[NORMAL, HERE, "News"], [NORMAL, HERE, "Maps"], [PRIVATE, HERE, "Mail"]],
          [[2, HERE, "Mail"], [1, STRIP, "News"], [4, STRIP, "Maps"]], {2: "private"}),
    kinds("one at the side with the title of an ordinary one that is at its place is not known",
          [[NORMAL, HERE, "News"]], [[1, HERE, "News"], [2, STRIP, "News"]], {1: "ordinary"}),
    kinds("not while a private one has the same title",
          [[NORMAL, HERE, "Mail"], [PRIVATE, THERE, "Mail"]],
          [[1, STRIP, "Mail"], [2, THERE, "Mail"]], {2: "private"}),
    kinds("a private one at the side does not stand for a new one with its title",
          [[PRIVATE, THERE, "Mail"], [PRIVATE, HERE, "Mail"], [NORMAL, HERE, "News"]],
          [[2, STRIP, "Mail"], [5, THERE, "Mail"], [1, HERE, "News"]],
          {5: "private", 1: "ordinary"}, {2: "private"}),
    kinds("one that came after the question is not known by the answer",
          [[NORMAL, HERE, "News"]], [[2, HERE, "Mail"], [1, HERE, "News"]], {}, later=[2]),
    kinds("nor as a sheet",
          [[NORMAL, HERE, "News"]], [[2, THERE, "Mail"], [1, HERE, "News"]], {1: "ordinary"},
          later=[2]),
    kinds("a window in the Dock is in both lists, and hinders nobody",
          [[NORMAL, HERE, "News"], [PRIVATE, [400, 400, 900, 600], "Mail"]],
          [[3, THERE, "Open"], [1, HERE, "News"], [2, [400, 400, 900, 600], "Mail"]],
          {3: "sheet", 2: "private"}, {1: "ordinary"}),
    kinds("a browser that has no window tells of none", [], [[3, HERE, "Open"]], {3: "sheet"}),
]


# -- the film meanwhile ----------------------------------------------------------------------------

def tells(app, title, number, mode=None, box=HERE, **more):
    """A window of such a browser. The browser calls its kind `mode`, and without that it is none
    that the browser counts among its windows. With `told_box` or `told_title` among the rest the
    browser tells another place or title of it than macOS's list has."""
    told = {"told_box": more.pop("told_box", box), "told_title": more.pop("told_title", title)}
    return {**mac.window(app, box, title=title, **more), "number": number, "mode": mode, **told}


PAGE = tells(GNU, "News", 1, NORMAL, front=True)
SECRET = tells(GNU, "Mail", 2, PRIVATE, THERE, front=True)
SHEET = tells(GNU, "Open", 3, None, THERE)
ELSEWHERE = {"told_box": [140, 150, 900, 600], "told_title": "Loading"}
WITHOUT_SECRET = {"cut": [GNU], "keeps": {GNU: [1]}}
SECOND = "com.example.gnu.second"       # stands for another process of the same browser
AGAIN = {**tells(GNU, "Maps", 9, NORMAL, [1000, 100, 900, 600]), "process_of": SECOND}
BOTH_WITHOUT_SECRET = {"cut": [GNU, SECOND], "keeps": {GNU: [1], SECOND: [9]}}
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
    story("one that is closed within its first second is in no picture that comes after that and "
          "was taken before, and nothing is plain",
          [browses(PAGE), *stream(0.05, 2.45), shows(1.0, SECRET, PAGE), shows(1.3, PAGE),
           (1.38, {"picture": 1.25})],
          written(0.05, 0.95) + written(1.85, 2.45), 2.49, wants=False),
    story("so it is with one that has not said yet what it is",
          [browses(PAGE), (0.5, {"answers": {GNU: None}}), *stream(0.05, 2.45),
           shows(1.0, SECRET, PAGE), shows(1.3, PAGE), (1.38, {"picture": 1.25})],
          written(0.05, 0.95) + written(1.85, 2.45), 2.49, wants=False),
    story("a screen that stands still has its next picture as soon as none can show it",
          [browses(PAGE), (0.05, {"picture": 0.04}), shows(1.0, SECRET, PAGE),
           (1.05, {"picture": 1.04}), shows(1.3, PAGE)],
          [[0.05, 0.04], [1.75, "single"]], 4.0, wants=False),
    story("one that the filter leaves out costs no picture when it is closed",
          [browses(PAGE), *stream(0.05, 1.95), shows(1.0, SECRET, PAGE), (1.22, WITHOUT_SECRET),
           shows(1.5, PAGE)], written(0.05, 0.95) + written(1.35, 1.95), 1.99),
    story("nor does an ordinary one that has said what it is",
          [browses(PAGE), *stream(0.05, 1.95),
           shows(1.0, tells(GNU, "Maps", 4, NORMAL, THERE), PAGE), shows(1.3, PAGE)],
          written(0.05, 0.95) + written(1.05, 1.95), 1.99, wants=False),
    mac.both("one that is moved to another screen is in no such picture of the first",
             [browses(PAGE), *mac.streams(0.05, 2.45), shows(1.0, SECRET, PAGE),
              shows(1.3, tells(GNU, "Mail", 2, PRIVATE, [2000, 150, 900, 600]), PAGE),
              (1.38, {"picture": 1.25, "of": 0}), (1.42, WITHOUT_SECRET)],
             written(0.05, 0.95) + written(1.55, 2.45),
             mac.later(0.05, 1.25) + mac.later(1.55, 2.45), 2.49, wants=[False, False], cut=[1, 1]),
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
    story("it is asked at once where others are to be asked than before",
          [browses(SECRET, PAGE, answers={GNU: "refused"}),
           (5.0, {"list": {**TELLS, "events": [GNU]}})],
          None, 9.0, asked=[[0.0, GNU, [1, 2]], [5.0, GNU, [1, 2]]], browsers={GNU: "refused"}),
    story("and not where the list is the same in that",
          [browses(SECRET, PAGE, answers={GNU: "refused"}),
           (5.0, {"list": {**TELLS, "apps": [EDITOR]}})], None, 9.0, asked=[[0.0, GNU, [1, 2]]]),
    story("one that has ended before it answered is refused as it was",
          [browses(PAGE, answers={GNU: "gone"})], None, 0.09, last={GNU: "refused"},
          browsers={EMU: "open", GNU: "refused"}),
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
    story("a window that is moved is known at once by its title",
          [browses(PAGE), *stream(0.05, 1.95),
           shows(1.0, tells(GNU, "Maps", 4, NORMAL, THERE, told_box=HERE), PAGE)],
          written(0.05, 0.95) + written(1.05, 1.95), 1.99, wants=False,
          asked=[[0.0, GNU, [1]], [1.0, GNU, [4]]]),
    story("where that changes as well it is asked about until both have one place for it",
          [browses(PAGE), *stream(0.05, 1.95),
           shows(1.0, tells(GNU, "Maps", 4, NORMAL, THERE, **ELSEWHERE), PAGE),
           shows(1.25, tells(GNU, "Maps", 4, NORMAL, THERE), PAGE)],
          written(0.05, 0.95) + written(1.35, 1.95), 1.99, wants=False,
          asked=[[0.0, GNU, [1]], [1.0, GNU, [4]], [1.15, GNU, [4]], [1.3, GNU, [4]]]),
    story("one that is moved for longer is left out until then, and asked about once a second in "
          "the end",
          [browses(PAGE), *stream(0.05, 3.95), (1.72, WITHOUT_SECRET),
           shows(1.0, tells(GNU, "Maps", 4, NORMAL, THERE, **ELSEWHERE), PAGE),
           shows(2.5, tells(GNU, "Maps", 4, NORMAL, THERE), PAGE)],
          written(0.05, 0.95) + written(1.85, 3.95), 3.99, wants=True, asked=[
              [0.0, GNU, [1]], *([round(1 + 0.15 * times, 2), GNU, [4]] for times in range(10)),
              [3.4, GNU, [4]]]),
    story("windows that are there when the person says yes are waited for as new ones are",
          [browses(SECRET, PAGE, listed=LISTED, answers={GNU: 0.3}), *stream(0.05, 2.95),
           (2.0, {"list": TELLS}), (2.42, WITHOUT_SECRET)],
          written(0.05, 1.95) + written(2.55, 2.95), 2.99, wants=False,
          asked=[[2.0, GNU, [1, 2]]]),
    story("a change of the list that asks no other browser has nobody wait",
          [browses(SHEET, PAGE), *stream(1.05, 2.95), (2.0, {"list": {**TELLS, "apps": [EDITOR]}}),
           (2.0, {"windows": [SHEET, PAGE]})], written(1.05, 2.95), 2.99, wants=True),
    story("while one process of a browser has a private window the others are told apart as well",
          [browses(PAGE, AGAIN, running=(GNU, SECOND, EMU, EDITOR)), *stream(0.05, 1.95),
           shows(1.0, SECRET, PAGE, AGAIN), (1.32, BOTH_WITHOUT_SECRET)],
          written(0.05, 0.95) + written(1.45, 1.95), 1.99, wants=False, cut=2),
    story("so they are for half a second after it, also where that process has no window left",
          [browses(SECRET, AGAIN, running=(GNU, SECOND, EMU, EDITOR)), (0.32, BOTH_WITHOUT_SECRET),
           shows(2.0, AGAIN)], None, 2.35, wants=False),
    story("and not for longer",
          [browses(SECRET, AGAIN, running=(GNU, SECOND, EMU, EDITOR)), (0.32, BOTH_WITHOUT_SECRET),
           shows(2.0, AGAIN)], None, 2.55, wants=True),
    story("a private window that comes to the place of an ordinary one while both are new is not "
          "taken for that one",
          [browses(tells(GNU, "Mail", 2, PRIVATE, front=True, **ELSEWHERE),
                   tells(GNU, "News", 1, NORMAL)),
           shows(0.1, tells(GNU, "Mail", 2, PRIVATE, front=True), tells(GNU, "News", 1, NORMAL)),
           *stream(0.05, 1.95), (0.42, WITHOUT_SECRET)],
          written(0.55, 1.95), 1.99, wants=False, now=now(1.99, ["Gnu (private)"], 0.2)),
    story("a private window that takes the title of an ordinary one at its place while the browser "
          "is asked is not taken for that one",
          [browses(tells(GNU, "News", 2, PRIVATE, front=True, told_title="Mail"),
                   tells(GNU, "News", 1, NORMAL)),
           shows(0.1, tells(GNU, "News", 2, PRIVATE, front=True), tells(GNU, "News", 1, NORMAL)),
           (0.72, {"cut": [GNU], "keeps": {GNU: []}}), *stream(0.05, 1.95)],
          written(0.85, 1.95), 1.99, wants=False, now=now(1.99, ["Gnu (perhaps private)"], 0.5)),
    story("a private and an ordinary one that nobody can tell apart are both left out",
          [browses(tells(GNU, "Mail", 2, PRIVATE, front=True), tells(GNU, "Mail", 4, NORMAL)),
           (0.72, {"cut": [GNU], "keeps": {GNU: []}}), *stream(0.05, 1.95)],
          written(0.85, 1.95), 1.99, wants=False, now=now(1.99, ["Gnu (perhaps private)"], 0.5)),
    story("a sheet is none of its windows and holds the film for a second",
          [browses(PAGE), *stream(0.05, 4.55), shows(1.0, SHEET, PAGE)],
          written(0.05, 0.95) + written(2.05, 4.55), 4.59, wants=False, now=now(4.59)),
    story("one that was taken for a sheet is left out where the browser has it after all and "
          "nobody can say yet which it is",
          [browses(PAGE), *stream(0.05, 2.95), shows(1.0, tells(GNU, "Mail", 2, box=THERE), PAGE),
           shows(1.15, tells(GNU, "Mail", 2, PRIVATE, THERE, **ELSEWHERE), PAGE),
           (1.72, WITHOUT_SECRET)], written(0.05, 0.95) + written(1.85, 2.95), 2.99, wants=False,
          now=now(2.99, ["Gnu (perhaps private)"], 1.5)),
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
        named = [one["case"] for one in (*KINDS, *BROWSERS, *STORIES)]
        self.assertEqual(len(set(named)), len(named))


def browser(says, orders, found):
    """The windows of a browser by its answers to four questions. `orders` has its windows as they
    are at each of these, the front one first."""
    return {"case": says, "orders": orders, "windows": found}


MAIL, NEWS = ["incognito", HERE, "Mail"], ["normal", HERE, "News"]
MAIL_AND_NEWS = [["private", HERE, "Mail"], ["ordinary", HERE, "News"]]
BROWSERS = [
    browser("each window has its own place and title", [[MAIL, NEWS]] * 4, MAIL_AND_NEWS),
    browser("also where another one comes to the front between two questions",
            [[MAIL, NEWS], [NEWS, MAIL], [MAIL, NEWS], [NEWS, MAIL]], MAIL_AND_NEWS),
    browser("and back again", [[MAIL, NEWS], [NEWS, MAIL], [NEWS, MAIL], [MAIL, NEWS]],
            MAIL_AND_NEWS),
    browser("whatever is not the word for an ordinary window is private",
            [[["guest", HERE, "Mail"], ["", THERE, "News"]]] * 4,
            [["private", HERE, "Mail"], ["private", THERE, "News"]]),
    browser("where one is closed meanwhile the answer counts for nothing",
            [[MAIL, NEWS], [NEWS], [NEWS], [NEWS]], None),
    browser("a place is told by its edges: the top, the left, the bottom and the right one",
            [[[NORMAL, [300, 120, 1100, 780], "News"]]] * 4,
            [["ordinary", [300, 120, 1100, 780], "News"]]),
    browser("a browser without a window has none", [[]] * 4, []),
]


class TheHelper(mac.Built):
    def test_the_answers_of_a_browser_never_mix_a_private_window_with_an_ordinary_one(self):
        """It tells its windows from the front one on, and while one opens that order changes
        between two questions. Chrome has told a private one with the title of another so."""
        for one, answer in zip(BROWSERS, self.judged(BROWSERS)):
            with self.subTest(one["case"]):
                self.assertEqual(answer, {"windows": one["windows"]})

    def test_which_window_is_which_follows_from_the_answer(self):
        for one, answer in zip(KINDS, self.judged(KINDS)):
            with self.subTest(one["case"]):
                self.assertEqual(answer, {"kinds": one["kinds"]})

    def test_each_story_has_its_film(self):
        for one, answer in zip(STORIES, self.judged(STORIES)):
            answer["asked"].sort()
            with self.subTest(one["case"]):
                if "screens" in one:
                    answer["film"] = [
                        [[at, what] for at, of, what in answer["film"] if of == number]
                        for number in range(len(one["screens"]))]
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
                         ["----", "=   ", "NOT ", "cmpd", "core", "cwin", "exmn", "form", "from",
                          "getd", "logc", "logi", "mode", "obj ", "obj1", "obj2", "pbnd", "pnam",
                          "prop", "relo", "seld", "term", "test", "want"])
        self.assertEqual(self.events.count("eventClass:"), 1)
        self.assertEqual(self.events.count(".sendEvent("), 1)

    def test_an_event_goes_to_a_process_and_so_starts_no_browser(self):
        """One that goes to the name of an application has macOS start it."""
        self.assertEqual(self.events.count("NSAppleEventDescriptor(processIdentifier: "), 2)
        self.assertNotRegex(self.whole,
                            r"NSAppleEventDescriptor\((bundleIdentifier|applicationURL)")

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
