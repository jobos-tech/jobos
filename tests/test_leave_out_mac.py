"""What the helper application for macOS leaves out of the pictures.

The rules are written in Swift, so a Mac with Apple's compiler is needed to run them. There the
application is built from its sources and answers the cases and the stories of this module with
`JobOS judge`, which looks at no screen. On every other system the cases are held against a second
way to find their answers, and a stand-in takes the place of the application.
"""

from __future__ import annotations

import functools
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from jobos import paths
from jobos.client import front_log, leave_out
from jobos.client.recorder import front, macos, supervisor
from tests import test_front_log as noted

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / "jobos" / "client" / "recorder" / "macos_app"
SHARED_CASES = [ROOT / "tests" / name for name in ("front_cases.json", "front_screens_cases.json")]
"""The cases that every system's judge answers, of one screen and of several."""

SCREEN = [1920, 1080]
VAULT, EDITOR, BROWSER = "com.example.vault", "com.example.editor", "com.example.browser"


def window(app, box, solid=True, front=False, title=""):
    """A window as a look gives it."""
    return {"app": app, "name": app.rpartition(".")[2].capitalize(), "title": title, "box": box,
            "solid": solid, "front": front}


def case(says, windows, seen, left_out, apps=(VAULT,), titles=(), screen=SCREEN):
    """One case: windows from front to back, and the places of those that can be seen and of those
    that are left out."""
    return {"case": says, "screen": screen, "list": {"apps": [*apps], "titles": [*titles]},
            "windows": windows, "seen": seen, "left_out": left_out}


WHOLE = [0, 0, 1920, 1080]

CASES = [
    case("a window of the list that nothing covers is left out",
         [window(VAULT, [100, 100, 400, 300], front=True), window(EDITOR, WHOLE)], [0, 1], [0]),
    case("a window that one other covers wholly cannot be seen",
         [window(EDITOR, WHOLE, front=True), window(VAULT, [100, 100, 400, 300])], [0], []),
    case("a window that is as large as the one before it cannot be seen",
         [window(EDITOR, [100, 100, 400, 300]), window(VAULT, [100, 100, 400, 300])], [0], []),
    case("a window that three others cover together cannot be seen",
         [window(EDITOR, [0, 0, 300, 1080]), window(BROWSER, [300, 0, 1620, 250]),
          window(EDITOR, [250, 200, 1670, 880]), window(VAULT, [100, 100, 400, 300])],
         [0, 1, 2], []),
    case("one row of pixels that is left open makes a window seen",
         [window(EDITOR, [0, 0, 1920, 399], front=True), window(VAULT, [100, 100, 400, 300])],
         [0, 1], [1]),
    case("one column of pixels on the left does so too",
         [window(EDITOR, [101, 0, 1819, 1080]), window(VAULT, [100, 100, 400, 300])],
         [0, 1], [1]),
    case("one column on the right and one row above",
         [window(EDITOR, [100, 101, 399, 299]), window(VAULT, [100, 100, 400, 300])],
         [0, 1], [1]),
    case("a hole between four windows is enough",
         [window(EDITOR, [0, 0, 200, 1080]), window(EDITOR, [201, 0, 1719, 1080]),
          window(EDITOR, [0, 0, 1920, 200]), window(EDITOR, [0, 201, 1920, 879]),
          window(VAULT, [100, 100, 400, 300])], [0, 1, 2, 3, 4], [4]),
    case("a window that shows what is behind it covers nothing",
         [window(EDITOR, WHOLE, solid=False, front=True), window(VAULT, [100, 100, 400, 300])],
         [0, 1], [1]),
    case("a window covers only what is behind it",
         [window(VAULT, [100, 100, 400, 300], front=True), window(EDITOR, WHOLE),
          window(BROWSER, WHOLE)], [0, 1], [0]),
    case("a window that lies beside the recorded screen cannot be seen",
         [window(VAULT, [1920, 0, 400, 300]), window(VAULT, [-400, 0, 400, 300]),
          window(VAULT, [0, 1080, 400, 300]), window(VAULT, [0, -300, 400, 300])], [], []),
    case("of a window that reaches onto the screen the part there counts",
         [window(VAULT, [1919, 1079, 400, 300]), window(VAULT, [-399, -299, 400, 300])],
         [0, 1], [0, 1]),
    case("what covers that part covers the window",
         [window(EDITOR, [1900, 1000, 20, 80]), window(VAULT, [1900, 1000, 400, 300])], [0], []),
    case("a window without a surface cannot be seen",
         [window(VAULT, [100, 100, 0, 300]), window(VAULT, [100, 100, 400, 0])], [], []),
    case("each window of an application is looked at by itself",
         [window(EDITOR, [0, 0, 1000, 1080]), window(VAULT, [100, 100, 400, 300]),
          window(VAULT, [900, 100, 400, 300])], [0, 2], [2]),
    case("an application is compared without regard to case",
         [window("com.Example.VAULT", [0, 0, 9, 9])], [0], [0]),
    case("a part of an application's name is not its name",
         [window("com.example.vault.helper", [0, 0, 9, 9]), window("vault", [10, 0, 9, 9])],
         [0, 1], []),
    case("nothing is left out with an empty list",
         [window(VAULT, [0, 0, 9, 9])], [0], [], apps=()),
    case("a word of a title leaves out a window of any application",
         [window(BROWSER, [0, 0, 900, 900], title="Accounts - Example BANK - Browser"),
          window(BROWSER, [900, 0, 900, 900], title="Example news - Browser"),
          window(EDITOR, [0, 900, 900, 100])], [0, 1, 2], [0], titles=["example bank"]),
    case("a covered window is not left out for its title either",
         [window(EDITOR, WHOLE), window(BROWSER, [0, 0, 900, 900], title="Example Bank")],
         [0], [], titles=["example bank"]),
    case("the application and the title are two questions",
         [window(BROWSER, [0, 0, 9, 9], title=VAULT), window(VAULT, [9, 0, 9, 9], title="Notes")],
         [0, 1], [1], titles=["example bank"]),
    case("a screen without windows", [], [], []),
]


# -- stories: what gets into the film -------------------------------------------------------------

LISTED = {"apps": [VAULT], "titles": []}
WORK = [window(EDITOR, WHOLE, front=True)]
OPEN = [window(VAULT, [100, 100, 400, 300], front=True), window(EDITOR, WHOLE)]
IN_FRONT = {"app": EDITOR, "name": "Editor"}
MOVED = {**window(BROWSER, [600, 0, 900, 900], title="Example Bank"), "number": 1}


def story(says, steps, film, until, **told):
    """One story. `steps` are the moment and what happens then, `film` is the moment of each picture
    in the film and which one it is, and `until` is the end. `told` is what else the application
    has to answer: the number of its looks (`looks`), and of the end whether the stream needs
    another filter (`wants`), how many processes that run the one in force leaves out (`cut`), and
    what `now.json` says (`now`)."""
    return {"case": says, "screen": SCREEN, "until": until, "film": film,
            "story": [{"at": at, **what} for at, what in sorted(steps, key=lambda one: one[0])],
            **told}


def begin(listed=LISTED, running=(VAULT, EDITOR), windows=WORK):
    return (0.0, {"list": listed, "running": [*running], "windows": windows})


def stream(first, last, late=0.01):
    """A picture of the stream every tenth of a second, each `late` when it arrives."""
    return [(at / 100, {"picture": round(at / 100 - late, 3)})
            for at in range(round(first * 100), round(last * 100) + 1, 10)]


def written(first, last, late=0.01):
    """The same pictures as the film has them, where all of them are written."""
    return [[at, what["picture"]] for at, what in stream(first, last, late)]


STORIES = [
    story("a picture is written at once and without a look while nothing of the list runs",
          [begin(running=[EDITOR]), *stream(0.05, 2.95)], written(0.05, 2.95), 2.99, looks=3),
    story("so it is with an empty list, whatever has a window",
          [begin({"apps": [], "titles": []}, windows=OPEN), *stream(0.05, 2.95)],
          written(0.05, 2.95), 2.99, looks=3),
    story("a look is made with each picture and ten times a second while something of it runs",
          [begin(), *stream(0.05, 2.95)], written(0.05, 2.95), 2.99, looks=60),
    story("a window comes up and goes while the screen moves",
          [begin(), *stream(0.05, 4.05), (1.0, {"windows": OPEN}), (2.0, {"windows": WORK})],
          written(0.05, 0.95) + [[1.0, "plain"]] + written(2.55, 4.05), 4.09),
    story("the next window gets a plain picture as the first one did",
          [begin(), *stream(0.05, 3.55), (1.0, {"windows": OPEN}), (1.3, {"windows": WORK}),
           (3.0, {"windows": OPEN})],
          written(0.05, 0.95) + [[1.0, "plain"]] + written(1.85, 2.95) + [[3.0, "plain"]], 3.59),
    story("the look is made after the picture has arrived",
          [begin(), (1.02, {"windows": OPEN}), (1.05, {"picture": 1.04})], [[1.05, "plain"]], 1.09),
    story("on a screen that stands still a single picture brings the film back",
          [begin(), (0.05, {"picture": 0.04}), (1.0, {"windows": OPEN}), (1.05, {"picture": 1.04}),
           (2.0, {"windows": WORK}), (2.05, {"picture": 2.04})],
          [[0.05, 0.04], [1.0, "plain"], [2.75, "single"]], 9.0),
    story("the film begins plain where the window is there already, and ends plain with it",
          [begin(windows=OPEN), *stream(0.15, 2.95)], [[0.0, "plain"]], 2.99),
    story("a window that came and went between two pictures is known",
          [begin(), (0.05, {"picture": 0.04}), (1.0, {"windows": OPEN}), (1.25, {"windows": WORK}),
           (1.6, {"picture": 1.15})],
          [[0.05, 0.04], [1.0, "plain"], [2.05, "single"]], 9.0),
    story("a picture that shows the window is never written, however late it comes",
          [begin(), (0.05, {"picture": 0.04}), (1.0, {"windows": OPEN}), (2.0, {"windows": WORK}),
           (7.0, {"picture": 1.5}), (8.0, {"picture": 7.95})],
          [[0.05, 0.04], [1.0, "plain"], [2.75, "single"], [8.0, 7.95]], 9.0),
    story("a window that comes back meanwhile is left out again",
          [begin(), *stream(0.05, 4.05), (1.0, {"windows": OPEN}), (2.0, {"windows": WORK}),
           (2.3, {"windows": OPEN}), (3.0, {"windows": WORK})],
          written(0.05, 0.95) + [[1.0, "plain"]] + written(3.55, 4.05), 4.09),
    story("one that comes back while the single picture is taken is not on it",
          [begin(), (1.0, {"windows": OPEN}), (2.0, {"windows": WORK}), (2.72, {"windows": OPEN}),
           (4.0, {"windows": WORK})], [[1.0, "plain"], [4.75, "single"]], 9.0),
    story("a single picture that macOS does not give is asked for again a second later",
          [begin(), (1.0, {"windows": OPEN, "single": None}), (2.0, {"windows": WORK}),
           (3.0, {"single": 0.05})], [[1.0, "plain"], [3.75, "single"]], 9.0),
    story("while one is on its way no other is asked for",
          [begin(), (1.0, {"windows": OPEN, "single": 2.0}), (2.0, {"windows": WORK})],
          [[1.0, "plain"], [4.7, "single"]], 9.0),
    story("a window beside the recorded screen changes nothing",
          [begin(windows=[window(VAULT, [1920, 0, 400, 300], front=True), *WORK]),
           *stream(0.05, 0.95)], written(0.05, 0.95), 0.99),
    story("a word of a title is looked for with each picture, whatever runs",
          [begin({"apps": [], "titles": ["example bank"]}, running=[]), *stream(0.05, 2.35),
           (1.32, {"windows": [window(BROWSER, WHOLE, title="Example Bank - Browser")]}),
           (1.62, {"windows": []})],
          written(0.05, 1.25) + [[1.35, "plain"]] + written(2.25, 2.35), 2.39),
    story("a window whose application macOS did not tell of is found within a second",
          [begin(running=[]), *stream(0.05, 2.35), (0.42, {"windows": OPEN}),
           (1.42, {"windows": WORK})],
          written(0.05, 0.95) + [[1.0, "plain"]] + written(2.05, 2.35), 2.39),
    story("after an application has ended its last pictures still wait",
          [begin(), *stream(0.05, 2.05), (1.0, {"windows": OPEN}),
           (1.41, {"windows": WORK, "running": [EDITOR]})],
          written(0.05, 0.95) + [[1.0, "plain"]] + written(2.05, 2.05), 2.09),
    story("an application that comes on the list is left out from then on, and back when it goes",
          [begin({"apps": [], "titles": []}, windows=OPEN), *stream(0.05, 3.05),
           (1.0, {"list": LISTED}), (2.0, {"list": {"apps": [], "titles": []}})],
          written(0.05, 0.95) + [[1.0, "plain"]] + written(2.55, 3.05), 3.09),
    story("a look that fails while something of the list runs leaves the film plain, and says so",
          [begin(), *stream(0.05, 12.05), (1.0, {"windows": None})],
          written(0.05, 0.95) + [[1.0, "plain"]], 12.09,
          now={"at": 12.09, "front": IN_FRONT, "left_out": [], "how": "plain", "since": 1.0,
               "seen": 12.05, "error": "macOS gives no list of the windows"}),
    story("before ten seconds have passed nothing is said of it",
          [begin(), (1.0, {"windows": None})], [[1.0, "plain"]], 10.89,
          now={"at": 10.89, "front": IN_FRONT, "left_out": [], "how": "plain", "since": None,
               "seen": 10.8, "error": ""}),
    story("a look that fails while nothing of the list runs changes nothing",
          [begin(running=[EDITOR], windows=None), *stream(0.05, 12.05)],
          written(0.05, 12.05), 12.09,
          now={"at": 12.09, "front": None, "left_out": [], "how": "cut", "since": None,
               "seen": None, "error": ""}),
    story("without a list that can be read the film is plain",
          [(0.0, {"windows": WORK}), *stream(0.05, 12.05)], [[0.0, "plain"]], 12.09,
          now={"at": 12.09, "front": IN_FRONT, "left_out": [], "how": "plain", "since": 0.0,
               "seen": 12.05, "error": "the list of what is left out cannot be read"}),
    story("a list that cannot be read any more counts on",
          [begin(windows=OPEN), (1.0, {"list": None})], [[0.0, "plain"]], 2.05,
          now={"at": 2.05, "front": {"app": VAULT, "name": "Vault"}, "left_out": ["Vault"],
               "how": "plain", "since": 0.0, "seen": 2.0, "error": ""}),
    story("what is left out is told by its name, with the moments",
          [begin(), (1.0, {"windows": [window(VAULT, [0, 0, 50, 50]), *OPEN]})], [[1.0, "plain"]],
          3.09, now={"at": 3.09, "front": {"app": VAULT, "name": "Vault"}, "left_out": ["Vault"],
                     "how": "plain", "since": 1.0, "seen": 3.0, "error": ""}),
    story("the last application in front stays for a minute while there is none",
          [begin(running=[]), (1.0, {"windows": []})], [], 60.5,
          now={"at": 60.5, "front": IN_FRONT, "left_out": [], "how": "cut", "since": None,
               "seen": None, "error": ""}),
    story("and no longer",
          [begin(running=[]), (1.0, {"windows": []})], [], 61.5,
          now={"at": 61.5, "front": None, "left_out": [], "how": "cut", "since": None,
               "seen": None, "error": ""}),
    story("a single picture that the stream has overtaken is not written after its picture",
          [begin(), (1.0, {"windows": OPEN}), (2.0, {"windows": WORK}), (2.63, {"picture": 2.62})],
          [[1.0, "plain"], [2.63, 2.62]], 9.0),

    # What the filter of the stream leaves out is in no picture that was taken since.
    story("a window that the filter leaves out costs no picture and no look",
          [begin(), (0.0, {"cut": [VAULT]}), *stream(0.05, 2.95), (1.0, {"windows": OPEN})],
          written(0.05, 2.95), 2.99, looks=4, wants=False, cut=1,
          now={"at": 2.99, "front": {"app": VAULT, "name": "Vault"}, "left_out": ["Vault"],
               "how": "cut", "since": 1.0, "seen": None, "error": ""}),
    story("an application that is cut out before its first window is there costs nothing",
          [begin(running=[EDITOR]), *stream(0.05, 3.05), (1.0, {"running": [EDITOR, VAULT]}),
           (1.15, {"cut": [VAULT]}), (1.35, {"windows": OPEN})], written(0.05, 3.05), 3.09),
    story("one that is cut out after its window has come is covered until then",
          [begin(running=[EDITOR]), *stream(0.05, 3.05), (1.0, {"running": [EDITOR, VAULT]}),
           (1.3, {"windows": OPEN}), (1.4, {"cut": [VAULT]})],
          written(0.05, 1.25) + [[1.3, "plain"]] + written(1.55, 3.05), 3.09),
    story("a picture that was taken before the filter came into force can still show the window",
          [begin(), (1.02, {"windows": OPEN}), (1.04, {"cut": [VAULT]}), (1.05, {"picture": 1.03})],
          [[1.05, "plain"], [1.25, "single"]], 9.0),
    story("it can as well within a tenth of a second after that",
          [begin(), (1.02, {"windows": OPEN}), (1.04, {"cut": [VAULT]}), (1.2, {"picture": 1.13})],
          [[1.1, "plain"], [1.25, "single"]], 9.0),
    story("one that is as old is judged by its own moment, although the filter is in force by now",
          [begin(), (1.04, {"cut": [VAULT]}), (1.11, {"windows": OPEN}), (1.17, {"picture": 1.12})],
          [[1.25, "single"]], 9.0),
    story("what the filter has cut out does not uncover what it lets through",
          [begin({"apps": [VAULT, BROWSER], "titles": []}, running=[VAULT, BROWSER]),
           *stream(0.05, 3.05), (1.0, {"windows": [window(BROWSER, [600, 0, 900, 900]), *OPEN]}),
           (1.2, {"cut": [VAULT]}), (2.0, {"windows": OPEN})],
          written(0.05, 0.95) + [[1.0, "plain"]] + written(2.55, 3.05), 3.09, wants=True,
          now={"at": 3.09, "front": {"app": VAULT, "name": "Vault"}, "left_out": ["Vault"],
               "how": "cut", "since": 1.0, "seen": 2.0, "error": ""}),
    story("after a change of the filter a picture is taken of a screen that stands still",
          [begin(), (0.0, {"cut": [VAULT]}), (0.05, {"picture": 0.04}), (0.3, {"windows": OPEN}),
           (2.0, {"list": {"apps": [], "titles": []}}), (2.12, {"cut": []})],
          [[0.05, 0.04], [2.35, "single"]], 9.0, wants=False),
    story("what is left out already stays so when the filter leaves out one more",
          [begin(), (0.0, {"cut": [VAULT]}), *stream(0.05, 1.95), (1.0, {"windows": OPEN}),
           (1.52, {"cut": [VAULT, BROWSER]})], written(0.05, 1.95), 1.99),
    story("the picture that the stream brings by itself is enough",
          [begin(), (1.0, {"cut": [VAULT]}), (1.08, {"picture": 1.07})], [[1.08, 1.07]], 9.0),
    story("a window that is left out for a word of its title is covered until the filter has it",
          [begin({"apps": [VAULT], "titles": ["example bank"]}, running=[VAULT, BROWSER]),
           (0.0, {"cut": [VAULT]}), *stream(0.05, 1.55),
           (0.0, {"windows": [{**MOVED, "title": "News"}, *WORK]}),
           (1.0, {"windows": [MOVED, *OPEN]})],
          written(0.05, 0.95) + [[1.0, "plain"]], 1.59, wants=True,
          now={"at": 1.59, "front": {"app": VAULT, "name": "Vault"}, "how": "plain", "since": 1.0,
               "left_out": ["Browser (by its title)", "Vault"], "seen": 1.55, "error": ""}),
    story("a look that fails changes nothing while the filter leaves out all that runs",
          [begin(), (0.0, {"cut": [VAULT]}), *stream(0.05, 2.05), (0.3, {"windows": None})],
          written(0.05, 2.05), 2.09),
    story("another filter is wanted when an application of the list starts", [begin()], [], 1.0,
          wants=True),
    story("and when one is taken off the list",
          [begin(), (0.0, {"cut": [VAULT]}), (1.0, {"list": {"apps": [], "titles": []}})],
          [[0.25, "single"]], 2.0, wants=True),
    story("and when a window shows whose application macOS did not tell of",
          [begin(running=[], windows=OPEN)], [[0.0, "plain"]], 0.95, wants=True),
    story("and none any more once that one is cut out, also before the next look",
          [begin(running=[], windows=OPEN), (0.95, {"cut": [VAULT]})], [[0.0, "plain"]], 0.99,
          wants=False),
    story("nor after a look for a picture that is older than the filter",
          [begin(running=[], windows=OPEN), (0.95, {"cut": [VAULT]})], [[0.0, "plain"]], 1.02,
          wants=False),
    story("the last window of an application that has ended is still left out by the filter",
          [begin(), (0.0, {"cut": [VAULT]}), *stream(0.05, 2.55), (1.0, {"windows": OPEN}),
           (1.95, {"running": [EDITOR]}), (2.05, {"windows": WORK})], written(0.05, 2.55), 2.59,
          wants=False, cut=0),
    story("another process with the number of one that has ended is not",
          [begin(), (0.0, {"cut": [VAULT]}), (1.0, {"running": [EDITOR]}),
           (2.0, {"running": [EDITOR, VAULT]}), (2.5, {"windows": OPEN})],
          [[0.25, "single"], [2.5, "plain"]], 2.95, wants=True),
]


# -- stories: a browser whose private windows are left out -----------------------------------------

FOX = "com.example.fox"
WATCHED = {**LISTED, "private": {FOX: {"ends": ["Private Browsing"], "first": ["", "Fox"]}}}


def fox(title, number, **more):
    """A window of the browser, with the number by which the filter knows it."""
    return {**window(FOX, [100, 100, 900, 600], title=title, **more), "number": number}


PAGE, HIDDEN = fox("News", 1), fox("Mail \u2014 Private Browsing", 2, front=True)
LETS_THROUGH = {"cut": [FOX], "keeps": {FOX: [1]}}


def browses(*windows, listed=WATCHED):
    return begin(listed, [FOX, EDITOR], [*windows])


STORIES += [
    story("the ordinary windows of a browser cost looks and no picture",
          [browses(PAGE), *stream(0.05, 1.95), (1.0, {"windows": [fox("", 3), PAGE]})],
          written(0.05, 1.95), 1.99, wants=False, looks=40),
    story("a new window that never says what it is holds the film for a second and no longer",
          [browses(PAGE), *stream(0.05, 3.05), (1.0, {"windows": [fox("Fox", 2), PAGE]})],
          written(0.05, 0.95) + written(2.05, 3.05), 3.09, wants=False),
    story("one that says soon that it is an ordinary one holds it until then",
          [browses(PAGE), *stream(0.05, 2.05), (1.0, {"windows": [fox("Fox", 2), PAGE]}),
           (1.22, {"windows": [fox("Letter", 2), PAGE]})],
          written(0.05, 0.95) + written(1.25, 2.05), 2.09, wants=False),
    story("on a screen that stands still a single picture brings the film back after that",
          [browses(PAGE), (0.05, {"picture": 0.04}), (1.0, {"windows": [fox("Fox", 2), PAGE]}),
           (1.05, {"picture": 1.04}), (1.22, {"windows": [fox("Letter", 2), PAGE]})],
          [[0.05, 0.04], [1.35, "single"]], 9.0),
    story("a private window holds the film until the filter leaves it out, and nothing is plain",
          [browses(PAGE), *stream(0.05, 3.05), (1.0, {"windows": [fox("Fox", 2), PAGE]}),
           (1.1, {"windows": [HIDDEN, PAGE]}), (1.32, LETS_THROUGH)],
          written(0.05, 0.95) + written(1.45, 3.05), 3.09, wants=False, cut=1,
          now={"at": 3.09, "front": {"app": FOX, "name": "Fox"}, "left_out": ["Fox (private)"],
               "how": "cut", "since": 1.1, "seen": None, "error": ""}),
    story("where the filter does not leave it out within a second it is covered",
          [browses(PAGE), *stream(0.05, 2.55), (1.0, {"windows": [HIDDEN, PAGE]})],
          written(0.05, 0.95) + [[2.0, "plain"]], 2.59, wants=True,
          now={"at": 2.59, "front": {"app": FOX, "name": "Fox"}, "left_out": ["Fox (private)"],
               "how": "plain", "since": 1.0, "seen": 2.55, "error": ""}),
    story("one that the filter lets through by mistake is covered as well, and wants another one",
          [browses(HIDDEN, PAGE), (0.0, {"cut": [FOX], "keeps": {FOX: [1, 2]}}),
           *stream(0.05, 1.55)], [[1.0, "plain"]], 1.59, wants=True),
    story("and one that is left out later is not in a picture that is older than that",
          [browses(HIDDEN, PAGE), (0.0, {"cut": [FOX], "keeps": {FOX: [1, 2]}}),
           *stream(0.05, 2.05), (1.32, LETS_THROUGH)],
          [[1.0, "plain"]] + written(1.45, 2.05), 2.09, wants=False),
    story("a browser that has ended and is there again wants the filter once more",
          [browses(HIDDEN, PAGE), (0.0, LETS_THROUGH),
           (1.0, {"running": [EDITOR], "windows": WORK}),
           (2.0, {"running": [FOX, EDITOR]}), (2.5, {"windows": [HIDDEN, PAGE]})],
          [[0.25, "single"]], 2.95, wants=True),
    story("the next private window of the browser costs nothing",
          [browses(HIDDEN, PAGE), (0.0, LETS_THROUGH), *stream(0.05, 2.05),
           (1.0, {"windows": [fox("Fox", 3), HIDDEN, PAGE]}),
           (1.1, {"windows": [fox("Bank \u2014 Private Browsing", 3), HIDDEN, PAGE]})],
          written(0.15, 2.05), 2.09, wants=False),
    story("the next ordinary one wants another filter",
          [browses(HIDDEN, PAGE), (0.0, LETS_THROUGH), *stream(0.05, 2.05),
           (1.0, {"windows": [fox("Letter", 3), HIDDEN, PAGE]})],
          written(0.15, 2.05), 2.09, wants=True),
    story("and none any more once the filter lets it through",
          [browses(HIDDEN, PAGE), (0.0, LETS_THROUGH), *stream(0.05, 2.05),
           (1.0, {"windows": [fox("Letter", 3), HIDDEN, PAGE]}),
           (1.2, {"cut": [FOX], "keeps": {FOX: [1, 3]}})], written(0.15, 2.05), 2.09, wants=False),
    story("a menu of the browser wants none",
          [browses(HIDDEN, PAGE), (0.0, LETS_THROUGH), (1.0, {"windows": [
              fox("", 3), HIDDEN, PAGE]})], [[0.25, "single"]], 2.0, wants=False),
    story("after the last private window has gone the browser is left out half a second longer",
          [browses(HIDDEN, PAGE), (0.0, LETS_THROUGH), (1.0, {"windows": [PAGE]})],
          [[0.25, "single"]], 1.35, wants=False),
    story("and then the filter is to let it through",
          [browses(HIDDEN, PAGE), (0.0, LETS_THROUGH), (1.0, {"windows": [PAGE]})],
          [[0.25, "single"]], 1.65, wants=True),
    story("one that has ended is left out until its last picture is there",
          [browses(HIDDEN, PAGE), (0.0, LETS_THROUGH),
           (1.0, {"running": [EDITOR], "windows": WORK})], [[0.25, "single"]], 1.35, wants=False),
    story("and then the filter is to go: macOS leaves the next process of the browser out by it",
          [browses(HIDDEN, PAGE), (0.0, LETS_THROUGH),
           (1.0, {"running": [EDITOR], "windows": WORK})], [[0.25, "single"]], 1.65, wants=True),
    story("and no other one is wanted once it has gone",
          [browses(HIDDEN, PAGE), (0.0, LETS_THROUGH),
           (1.0, {"running": [EDITOR], "windows": WORK}), (1.65, {"cut": []}),
           (2.0, {"running": [FOX, EDITOR]}), (2.5, {"windows": [PAGE]})],
          [[0.25, "single"], [1.85, "single"]], 2.95, wants=False),
    story("a browser of the list itself is left out as a whole, also from such a filter",
          [browses(PAGE), (0.0, LETS_THROUGH), (1.0, {"list": {**WATCHED, "apps": [FOX]}})],
          [[0.25, "single"], [1.0, "plain"]], 2.0, wants=True),
    story("where private windows are recorded nothing waits for one",
          [browses(PAGE, listed=LISTED), *stream(0.05, 1.95),
           (1.0, {"windows": [fox("Fox", 2), PAGE]}), (1.2, {"windows": [HIDDEN, PAGE]})],
          written(0.05, 1.95), 1.99, wants=False),
    {**story("the sound of a browser is left out for no window of it",
             [browses(HIDDEN, PAGE)], [], 0.95, wants=False, looks=1), "sound": True},
]


# -- stories: a window that is left out for words in its title -------------------------------------

WORDED = {**WATCHED, "titles": ["example bank"]}


def tab(title, number, app=BROWSER, **more):
    """A window of a program of which nobody knows private windows."""
    return {**window(app, [100, 100, 900, 600], title=title, **more), "number": number}


BANK = tab("Example Bank - Accounts", 1, front=True)
OTHER = {**tab("Letter", 2), "box": [1000, 100, 900, 600]}
NEXT = tab("example.com/payments", 1, front=True)
WITHOUT_BANK = {"cut": [BROWSER], "keeps": {BROWSER: [2]}}


def reads(*windows, running=(BROWSER, FOX, EDITOR)):
    return begin(WORDED, running, [*windows])


STORIES += [
    story("the filter leaves out the one window, and the rest of the application is recorded",
          [reads(tab("News", 1), OTHER), *stream(0.05, 3.05), (1.0, {"windows": [BANK, OTHER]}),
           (1.32, WITHOUT_BANK)],
          written(0.05, 0.95) + [[1.0, "plain"]] + written(1.45, 3.05), 3.09, wants=False, cut=1,
          now={"at": 3.09, "front": {"app": BROWSER, "name": "Browser"}, "how": "cut",
               "left_out": ["Browser (by its title)"], "since": 1.0, "seen": 1.45, "error": ""}),
    story("a new window with the words holds the film until then, as a private one does",
          [reads(OTHER), *stream(0.05, 3.05), (1.0, {"windows": [BANK, OTHER]}),
           (1.32, WITHOUT_BANK)],
          written(0.05, 0.95) + written(1.45, 3.05), 3.09, wants=False),
    story("so it does where the words have gone from there before the filter has it",
          [reads(OTHER), *stream(0.05, 2.55), (1.0, {"windows": [BANK, OTHER]}),
           (1.3, {"windows": [NEXT, OTHER]}), (1.62, WITHOUT_BANK)],
          written(0.05, 0.95) + written(1.75, 2.55), 2.59, wants=False),
    story("the words come into a window that such a filter lets through",
          [reads(BANK, OTHER), (0.0, WITHOUT_BANK), *stream(0.05, 2.05),
           (1.0, {"windows": [BANK, {**OTHER, "title": "Example Bank - Payments"}]}),
           (1.32, {"cut": [BROWSER], "keeps": {BROWSER: []}})],
          written(0.15, 0.95) + [[1.0, "plain"]] + written(1.45, 2.05), 2.09, wants=False),
    story("it stays left out for two seconds after the words have gone",
          [reads(BANK, OTHER), (0.0, WITHOUT_BANK), *stream(0.05, 2.85),
           (1.0, {"windows": [NEXT, OTHER]})], written(0.15, 2.85), 2.89, wants=False,
          now={"at": 2.89, "front": {"app": BROWSER, "name": "Browser"}, "how": "cut",
               "left_out": ["Browser (by its title)"], "since": 0.0, "seen": None, "error": ""}),
    story("and then the filter is to let that window through",
          [reads(BANK, OTHER), (0.0, WITHOUT_BANK), *stream(0.05, 3.05),
           (1.0, {"windows": [NEXT, OTHER]})], written(0.15, 3.05), 3.09, wants=True),
    story("and the application as a whole half a second later",
          [reads(BANK, OTHER), (0.0, WITHOUT_BANK), *stream(0.05, 3.65),
           (1.0, {"windows": [NEXT, OTHER]}),
           (3.1, {"cut": [BROWSER], "keeps": {BROWSER: [1, 2]}}), (3.55, {"cut": []})],
          written(0.15, 3.65), 3.69, wants=False, cut=0),
    story("a window that is covered comes back after the same two seconds",
          [reads(tab("News", 1), OTHER), *stream(0.05, 4.25), (1.0, {"windows": [BANK, OTHER]}),
           (2.0, {"windows": [NEXT, OTHER]})],
          written(0.05, 0.95) + [[1.0, "plain"]] + written(4.05, 4.25), 4.29),
    story("the words of the next page come before that is over",
          [reads(BANK, OTHER), (0.0, WITHOUT_BANK), *stream(0.05, 4.05),
           (1.0, {"windows": [NEXT, OTHER]}),
           (2.8, {"windows": [tab("Example Bank - Payments", 1), OTHER]}),
           (3.0, {"windows": [NEXT, OTHER]})], written(0.15, 4.05), 4.09, wants=False),
    story("words that are taken off the list hold no window back",
          [reads(BANK, OTHER), (0.0, WITHOUT_BANK), (1.0, {"list": WATCHED})],
          [[0.25, "single"]], 1.65, wants=True),
    story("a window without a title is not let through beside it",
          [reads(BANK, OTHER), (0.0, WITHOUT_BANK), (1.0, {"windows": [tab("", 3), BANK, OTHER]})],
          [[0.25, "single"]], 2.0, wants=False),
    story("of a browser a private window beside it is not either",
          [reads(tab("Example Bank", 2, FOX), PAGE), (0.0, LETS_THROUGH),
           (1.0, {"windows": [{**OTHER, **HIDDEN, "number": 3, "box": OTHER["box"]},
                              tab("Example Bank", 2, FOX), PAGE]})],
          [[0.25, "single"]], 2.0, wants=False,
          now={"at": 2.0, "front": {"app": FOX, "name": "Fox"}, "how": "cut", "since": 0.0,
               "left_out": ["Fox (private)", "Fox (by its title)"], "seen": None, "error": ""}),
    story("nor one of its process for which macOS has not told its identifier yet",
          [reads(tab("Example Bank", 2, FOX), PAGE), (0.0, LETS_THROUGH),
           (1.0, {"windows": [{**tab("Mail", 3, "Fox"), "process_of": FOX},
                              tab("Example Bank", 2, FOX), PAGE]})],
          [[0.25, "single"]], 2.0, wants=False),
    story("a private window with the words is called a private one",
          [reads(fox("Example Bank \u2014 Private Browsing", 2), PAGE), (0.0, LETS_THROUGH)],
          [[0.25, "single"]], 0.95, wants=False,
          now={"at": 0.95, "front": None, "how": "cut", "since": 0.0, "seen": None, "error": "",
               "left_out": ["Fox (private)"]}),
    story("an application of the list is left out as a whole, whatever its titles say",
          [reads(tab("Example Bank", 1, VAULT), tab("Notes", 2, VAULT), running=[VAULT]),
           (0.0, {"cut": [VAULT]})], [[0.0, "plain"], [0.25, "single"]], 0.95, wants=False,
          now={"at": 0.95, "front": None, "how": "cut", "since": 0.0, "seen": 0.1, "error": "",
               "left_out": ["Vault"]}),
    story("also while macOS has told its process and not its identifier",
          [reads(*({**tab(title, number, "Vault"), "process_of": VAULT}
                   for number, title in enumerate(("Example Bank", "Notes"), 1)), running=[VAULT]),
           (0.0, {"cut": [VAULT]})], [[0.25, "single"]], 0.95, wants=False),
    {**story("the sound of its application goes on", [reads(BANK, OTHER)], [], 0.95, wants=False),
     "sound": True},
]


# -- stories: a time in which the program gets no turn ---------------------------------------------

STORIES += [
    story("a window that closes while nobody looks is in no picture of that time",
          [begin(), *stream(0.05, 0.95), (1.0, {"windows": OPEN}), (1.02, {"rests": 0.9}),
           (1.9, {"windows": WORK}), (1.94, {"picture": 1.85}), *stream(1.95, 2.75)],
          written(0.05, 0.95) + [[1.0, "plain"]] + written(2.45, 2.75), 2.79),
    story("nor is one after a look that failed",
          [begin(), *stream(0.05, 0.95), (1.0, {"windows": None}), (1.02, {"rests": 0.9}),
           (1.5, {"windows": OPEN}), (1.9, {"windows": WORK}), (1.94, {"picture": 1.85}),
           *stream(1.95, 2.75)],
          written(0.05, 0.95) + [[1.0, "plain"]] + written(2.45, 2.75), 2.79),
    story("nor is a browser's new window that has not said yet what it is",
          [browses(PAGE), *stream(0.05, 0.95), (1.0, {"windows": [fox("Fox", 2), PAGE]}),
           (1.02, {"rests": 0.9}), (1.9, {"windows": [PAGE]}), (1.94, {"picture": 1.85}),
           *stream(1.95, 2.75)], written(0.05, 0.95) + written(2.45, 2.75), 2.79),
    story("also where the browser has ended with it",
          [browses(PAGE), *stream(0.05, 0.95), (1.0, {"windows": [fox("Fox", 2), PAGE]}),
           (1.02, {"rests": 0.9}), (1.9, {"running": [EDITOR], "windows": WORK}),
           (1.94, {"picture": 1.85}), *stream(1.95, 2.75)],
          written(0.05, 0.95) + written(2.45, 2.75), 2.79),
    story("the old page is left out for two seconds after the first look without its words",
          [reads(tab("News", 1), OTHER), *stream(0.05, 0.95), (1.0, {"windows": [BANK, OTHER]}),
           (1.02, {"rests": 1.9}), (2.85, {"windows": [NEXT, OTHER]}), *stream(2.95, 5.25)],
          written(0.05, 0.95) + [[1.0, "plain"]] + written(5.05, 5.25), 5.29),
    story("the filter leaves out a browser for half a second after the first look without its "
          "private window",
          [browses(HIDDEN, PAGE), (0.0, LETS_THROUGH), (1.02, {"rests": 0.9}),
           (1.9, {"windows": [PAGE]})], [[0.25, "single"]], 2.35, wants=False),
]


# -- stories: browsers that say to a screen reader alone which window is private -------------------

OWL, YAK = "com.example.owl", "com.example.yak"
HEARD = {**LISTED, "asked": {OWL: {"ends": [" - Owl (Private)"]},
                             YAK: {"starts": ["Privately: "], "ends": [", hidden"]}}}


def says(app, title, number, words=None, **more):
    """A window of such a browser, with its title in the list and what it says when it is asked."""
    return {**window(app, [100, 100, 900, 600], title=title, **more), "number": number,
            "says": words}


NOTES = says(OWL, "Notes", 1, "Notes - Owl", front=True)
SECRET = says(OWL, "Mail", 2, "Mail - Owl (Private)", front=True)
SHEET = says(OWL, "Open", 3)
WITHOUT_SECRET = {"cut": [OWL], "keeps": {OWL: [1]}}


def hears(*windows, allowed=True, running=(OWL, YAK, EDITOR)):
    at, what = begin(HEARD, running, [*windows])
    return at, {**what, "hears": allowed}


STORIES += [
    story("an ordinary window is asked once, whatever its title is later",
          [hears(NOTES, window(EDITOR, WHOLE, title="Letter")), *stream(0.05, 1.95),
           (1.0, {"windows": [says(OWL, "Mail", 1, "Mail - Owl (Private)")]})],
          written(0.05, 1.95), 1.99, wants=False, looks=40, asked=[[0.0, OWL, [1]]]),
    story("a private one holds the film until the filter leaves it out, and nothing is plain",
          [hears(NOTES), *stream(0.05, 3.05), (1.0, {"windows": [SECRET, NOTES]}),
           (1.32, WITHOUT_SECRET)],
          written(0.05, 0.95) + written(1.45, 3.05), 3.09, wants=False, cut=1,
          asked=[[0.0, OWL, [1]], [1.0, OWL, [2]]],
          now={"at": 3.09, "front": {"app": OWL, "name": "Owl"}, "left_out": ["Owl (private)"],
               "how": "cut", "since": 1.05, "seen": None, "error": ""}),
    story("without the permission nobody is asked and it is a window like all others",
          [hears(NOTES, allowed=False), *stream(0.05, 1.95), (1.0, {"windows": [SECRET, NOTES]})],
          written(0.05, 1.95), 1.99, wants=False, looks=2, asked=[], looked=1,
          browsers={OWL: "refused", YAK: "refused"}),
    story("until the person has said yes nobody looks whether the permission is there",
          [begin({**HEARD, "asked": {}}, [OWL], [NOTES]), (0.0, {"hears": True}),
           *stream(0.05, 1.95), (1.0, {"windows": [SECRET, NOTES]})],
          written(0.05, 1.95), 1.99, wants=False, looks=2, asked=[], looked=0, browsers={}),
    story("the permission counts from the moment at which it is there",
          [hears(SECRET, NOTES, allowed=False), *stream(0.05, 2.55), (1.02, {"hears": True})],
          written(0.05, 0.95) + [[2.1, "plain"]], 2.59, wants=True, asked=[[1.05, OWL, [1, 2]]]),
    story("and until it is taken away",
          [hears(SECRET, NOTES), (0.0, WITHOUT_SECRET), *stream(0.05, 2.55),
           (1.02, {"hears": False})],
          written(0.15, 2.55), 2.59, wants=True, asked=[[0.0, OWL, [1, 2]]],
          now={"at": 2.59, "front": {"app": OWL, "name": "Owl"}, "left_out": [], "how": "cut",
               "since": None, "seen": None, "error": ""}),
    story("a new window of a browser that hangs holds the film for half a second and is left out "
          "until it has answered",
          [hears(NOTES), (0.5, {"answers": {OWL: None}}), *stream(0.05, 4.05),
           (1.0, {"windows": [says(OWL, "Mail", 2, "Mail - Owl"), NOTES]}), (1.72, WITHOUT_SECRET),
           (3.0, {"answers": {OWL: 0.02}}), (3.5, {"cut": [OWL], "keeps": {OWL: [1, 2]}})],
          written(0.05, 0.95) + written(1.85, 4.05), 4.09,
          asked=[[0.0, OWL, [1]], [1.0, OWL, [2]], [2.1, OWL, [2]], [3.2, OWL, [2]]]),
    story("so is one of which it has said nothing but that it is there",
          [hears(NOTES), *stream(0.05, 2.95), (1.72, WITHOUT_SECRET),
           (1.0, {"windows": [says(OWL, "Mail", 2, ""), NOTES]})],
          written(0.05, 0.95) + written(1.85, 2.95), 2.99, wants=False,
          now={"at": 2.99, "front": {"app": OWL, "name": "Owl"},
               "left_out": ["Owl (perhaps private)"], "how": "cut", "since": 1.5, "seen": None,
               "error": ""}),
    story("an answer that comes when the browser is not asked any more counts for nothing",
          [hears(NOTES), (0.5, {"answers": {OWL: 0.3}}), (1.0, {"windows": [SECRET, NOTES]}),
           (1.15, {"hears": False}), (2.0, {"hears": True})], None, 2.9, wants=True,
          asked=[[0.0, OWL, [1]], [1.0, OWL, [2]], [2.0, OWL, [2]]],
          browsers={OWL: "allowed", YAK: "allowed"}),
    story("what macOS says when the program begins counts, and not what it said last",
          [hears(SECRET, NOTES), (0.0, {"answers": {OWL: None}}), *stream(0.05, 0.45)], [], 0.49,
          last={OWL: "refused"}, browsers={OWL: "allowed", YAK: "allowed"}),
    story("one that hangs does not keep another from being asked",
          [hears(NOTES), (0.5, {"answers": {OWL: None}}), *stream(0.05, 1.45),
           (1.0, {"windows": [says(YAK, "Mail", 7, "Privately: Mail"), SECRET, NOTES]})],
          written(0.05, 0.95), 1.49, asked=[[0.0, OWL, [1]], [1.0, OWL, [2]], [1.0, YAK, [7]]],
          now={"at": 1.49, "front": {"app": OWL, "name": "Owl"}, "left_out": ["Yak (private)"],
               "how": "cut", "since": 1.05, "seen": None, "error": ""}),
    story("a browser that refuses is waited for no more, and asked again after half a minute",
          [hears(SECRET, NOTES), (0.0, {"answers": {OWL: "refused"}}), *stream(0.05, 1.55),
           (1.0, {"windows": [says(OWL, "Mail", 5, "Mail - Owl (Private)"), SECRET, NOTES]}),
           (10.0, {"list": HEARD}), (20.0, {"answers": {OWL: 0.02}})],
          None, 31.0, wants=True, asked=[[0.0, OWL, [1, 2]], [30.1, OWL, [1, 2, 5]]],
          browsers={OWL: "allowed", YAK: "allowed"},
          now={"at": 31.0, "front": {"app": OWL, "name": "Owl"}, "left_out": ["Owl (private)"],
               "how": "plain", "since": 30.2, "seen": 31.0, "error": ""}),
    story("while it refuses, its windows are like all others and nothing says that it is asked",
          [hears(SECRET, NOTES), (0.0, {"answers": {OWL: "refused"}}), *stream(0.05, 1.95),
           (1.0, {"windows": [says(OWL, "Mail", 5, "Mail - Owl (Private)"), SECRET, NOTES]})],
          written(0.05, 1.95), 1.99, wants=False, asked=[[0.0, OWL, [1, 2]]],
          browsers={OWL: "refused", YAK: "allowed"},
          now={"at": 1.99, "front": {"app": OWL, "name": "Owl"}, "left_out": [], "how": "cut",
               "since": None, "seen": None, "error": ""}),
    story("the others are asked as before, and a list that has changed is a new beginning",
          [hears(says(YAK, "Mail", 7, "Privately: Mail"), NOTES),
           (0.0, {"answers": {OWL: "refused"}}), (1.0, {"hears": False}),
           (2.0, {"hears": True, "answers": {OWL: 0.02}})],
          None, 3.0, browsers={OWL: "allowed", YAK: "allowed"},
          asked=[[0.0, OWL, [1]], [0.0, YAK, [7]], [2.0, OWL, [1]]]),
    story("a sheet never answers: it holds the film for a second and is then asked once a second",
          [hears(NOTES), *stream(0.05, 4.55), (1.0, {"windows": [SHEET, NOTES]})],
          written(0.05, 0.95) + written(2.05, 4.55), 4.59, wants=False, asked=[
              [0.0, OWL, [1]], *([round(1 + 0.15 * times, 2), OWL, [3]] for times in range(10)),
              [3.4, OWL, [3]], [4.45, OWL, [3]]]),
    story("a new window is asked at once and quickly also while such a sheet is there",
          [hears(SHEET, NOTES), (3.5, {"windows": [says(OWL, "Mail", 2, ""), SHEET, NOTES]}),
           (3.8, {"windows": [SECRET, SHEET, NOTES]})],
          None, 5.0, wants=True, asked=[
              [0.0, OWL, [1, 3]], *([round(times / 5, 1), OWL, [3]] for times in range(1, 10)),
              [2.9, OWL, [3]], [3.5, OWL, [2, 3]], [3.7, OWL, [2, 3]], [3.9, OWL, [2, 3]],
              [4.1, OWL, [3]], [4.3, OWL, [3]], [4.5, OWL, [3]], [4.7, OWL, [3]],
              [4.9, OWL, [3]]]),
    story("beside a private window it is not let through, because it can be that one's",
          [hears(SECRET, NOTES), (0.0, WITHOUT_SECRET), (1.0, {"windows": [SHEET, SECRET, NOTES]})],
          [[0.25, "single"]], 4.0, wants=False),
    story("a menu is not asked and holds nothing",
          [hears(NOTES), *stream(0.05, 1.95), (1.0, {"windows": [says(OWL, "", 4), NOTES]})],
          written(0.05, 1.95), 1.99, wants=False, asked=[[0.0, OWL, [1]]]),
    story("what a window has said counts also while it has no title",
          [hears(SECRET, NOTES), (0.0, WITHOUT_SECRET), *stream(0.05, 1.95),
           (1.0, {"windows": [{**SECRET, "title": ""}, NOTES]})],
          written(0.15, 1.95), 1.99, wants=False, asked=[[0.0, OWL, [1, 2]]],
          now={"at": 1.99, "front": {"app": OWL, "name": "Owl"}, "left_out": ["Owl (private)"],
               "how": "cut", "since": 0.05, "seen": None, "error": ""}),
    story("one that comes back from another space is known at once and not asked again",
          [hears(SECRET, NOTES), (0.0, WITHOUT_SECRET), (1.0, {"windows": [NOTES]}),
           (1.72, {"cut": []}), *stream(2.05, 4.05), (3.0, {"windows": [SECRET, NOTES]}),
           (3.22, WITHOUT_SECRET)],
          [[0.25, "single"], [1.95, "single"]] + written(2.05, 2.95) + written(3.35, 4.05), 4.09,
          wants=False, asked=[[0.0, OWL, [1, 2]]]),
    story("the name of a page makes no window a private one, and the direction of writing none an "
          "ordinary one",
          [hears(*({**one, "box": [300 * at, 0, 300, 300]} for at, one in enumerate((
              says(OWL, "Mail - Owl (Private)", 1, "Mail - Owl (Private) - Owl"),
              says(YAK, "Mail", 7, "Mail, hidden, Privately: , Hidden"),
              says(YAK, "Mail", 8, "Mail\u200f,\u202a hidden\u202c\u200f", front=True))))),
           (0.5, {"cut": [YAK], "keeps": {YAK: [7]}})],
          None, 1.05, wants=False, asked=[[0.0, OWL, [1]], [0.0, YAK, [7, 8]]],
          now={"at": 1.05, "front": {"app": YAK, "name": "Yak"}, "left_out": ["Yak (private)"],
               "how": "cut", "since": 0.1, "seen": None, "error": ""}),
    story("the windows of a browser that has ended are forgotten",
          [hears(SHEET, NOTES), (2.0, {"running": [YAK, EDITOR], "windows": WORK}),
           (2.1, {"running": [OWL, YAK, EDITOR]}), (2.3, {"windows": [SHEET]}),
           (2.4, {"windows": [SHEET, NOTES]})],
          None, 2.5, asked=[
              [0.0, OWL, [1, 3]], *([round(times / 5, 1), OWL, [3]] for times in range(1, 10)),
              [2.3, OWL, [3]], [2.4, OWL, [1, 3]]]),
    {**story("a private window of a browser that is asked is left out of no sound",
             [hears(SECRET, NOTES)], [], 0.95, wants=False, looks=1), "sound": True},
]


# -- stories: two screens, each with a stream, a filter and a judge of its own --------------------

SCREENS = [[0, 0, 1920, 1080], [1920, 0, 1920, 1080]]
EDITS = window(EDITOR, WHOLE, front=True)
FIRST, SECOND, OVER_BOTH = ([window(VAULT, box), EDITS] for box in (
    [100, 100, 400, 300], [2500, 200, 400, 300], [1800, 100, 400, 300]))


def both(says, steps, first, second, until, **told):
    """A story of two screens, with the film of each. A step with `of` is for one of them alone."""
    return {**story(says, steps, [first, second], until, **told), "screens": SCREENS}


def streams(first, last):
    """A picture of each screen every tenth of a second. The second one brings its own later."""
    return [*((at, {**what, "of": 0}) for at, what in stream(first, last)),
            *((round(at + 0.02, 3), {"picture": round(what["picture"] + 0.02, 3), "of": 1})
              for at, what in stream(first, last))]


def later(first, last):
    """The same pictures as the film of the second screen has them, where all are written."""
    return [[round(at + 0.02, 3), round(taken + 0.02, 3)] for at, taken in written(first, last)]


SEVERAL = [
    both("each screen has its own pictures, and one look a second is made for both",
         [begin(running=[EDITOR]), *streams(0.05, 2.95)], written(0.05, 2.95), later(0.05, 2.95),
         2.99, looks=3, wants=[False, False], cut=[0, 0]),
    both("a look is made with each picture, and ten times a second for both together",
         [begin(), *streams(0.05, 2.95)], written(0.05, 2.95), later(0.05, 2.95), 2.99, looks=90),
    both("a window on the second screen covers that one alone, and the first goes on",
         [begin(), *streams(0.05, 4.05), (1.0, {"windows": SECOND}), (2.0, {"windows": WORK})],
         written(0.05, 4.05), later(0.05, 0.95) + [[1.0, "plain"]] + later(2.55, 4.05), 4.09,
         now={"at": 4.09, "front": IN_FRONT, "left_out": [], "how": "cut", "since": None,
              "seen": 2.0, "error": ""}),
    both("so does one on the first",
         [begin(), *streams(0.05, 4.05), (1.0, {"windows": FIRST}), (2.0, {"windows": WORK})],
         written(0.05, 0.95) + [[1.0, "plain"]] + written(2.55, 4.05), later(0.05, 4.05), 4.09),
    both("one that lies over both covers both",
         [begin(), *streams(0.05, 4.05), (1.0, {"windows": OVER_BOTH}), (2.0, {"windows": WORK})],
         written(0.05, 0.95) + [[1.0, "plain"]] + written(2.55, 4.05),
         later(0.05, 0.95) + [[1.0, "plain"]] + later(2.55, 4.05), 4.09),
    both("one that is moved from one screen to the other is in no picture of either",
         [begin(), *streams(0.05, 5.05), (1.0, {"windows": SECOND}), (2.0, {"windows": OVER_BOTH}),
          (3.0, {"windows": FIRST}), (4.0, {"windows": WORK})],
         written(0.05, 1.95) + [[2.0, "plain"]] + written(4.55, 5.05),
         later(0.05, 0.95) + [[1.0, "plain"]] + later(3.55, 5.05), 5.09),
    both("a screen that stands still gets a single picture, and the other needs none",
         [begin(), *((at, what) for at, what in streams(0.05, 5.05) if not what["of"]),
          (0.05, {"picture": 0.04, "of": 1}), (1.0, {"windows": SECOND}), (2.0, {"windows": WORK})],
         written(0.05, 5.05), [[0.05, 0.04], [1.0, "plain"], [2.75, "single"]], 5.09),
    both("where both filters leave it out already it costs neither screen a picture",
         [begin(), (0.0, {"cut": [VAULT]}), *streams(0.05, 2.95), (1.0, {"windows": SECOND}),
          (1.5, {"windows": OVER_BOTH}), (2.0, {"windows": FIRST})],
         written(0.05, 2.95), later(0.05, 2.95), 2.99, looks=5, wants=[False, False], cut=[1, 1],
         now={"at": 2.99, "front": IN_FRONT, "left_out": ["Vault"], "how": "cut", "since": 1.0,
              "seen": None, "error": ""}),
    both("a screen is covered until its own filter is right, and no longer",
         [begin(), *streams(0.05, 2.95), (1.0, {"windows": OVER_BOTH}),
          (1.2, {"cut": [VAULT], "of": 1}), (2.0, {"cut": [VAULT], "of": 0})],
         written(0.05, 0.95) + [[1.0, "plain"]] + written(2.15, 2.95),
         later(0.05, 0.95) + [[1.0, "plain"]] + later(1.35, 2.95), 2.99, wants=[False, False],
         cut=[1, 1]),
    both("it is looked for as long as the filter of one of them lets it through",
         [begin(), (0.0, {"cut": [VAULT], "of": 0}), (1.32, {"windows": SECOND})],
         [[0.25, "single"]], [[1.4, "plain"]], 1.99, wants=[False, True]),
    both("a late picture of the one screen says nothing of the filter of the other",
         [begin(), (1.0, {"windows": OVER_BOTH}), (1.2, {"cut": [VAULT], "of": 1}),
          (1.35, {"picture": 1.34, "of": 1}), (1.55, {"picture": 1.0, "of": 0})],
         [[1.0, "plain"]], [[1.0, "plain"], [1.35, 1.34]], 1.59, cut=[0, 1],
         now={"at": 1.59, "front": IN_FRONT, "left_out": ["Vault"], "how": "part", "since": 1.0,
              "seen": 1.55, "error": ""}),
    both("while one filter is not right yet it is said that a part is covered",
         [begin(), *streams(0.05, 1.95), (1.0, {"windows": OVER_BOTH}),
          (1.2, {"cut": [VAULT], "of": 1})],
         written(0.05, 0.95) + [[1.0, "plain"]],
         later(0.05, 0.95) + [[1.0, "plain"]] + later(1.35, 1.95), 1.99, wants=[True, False],
         cut=[0, 1], now={"at": 1.99, "front": IN_FRONT, "left_out": ["Vault"], "how": "part",
                          "since": 1.0, "seen": 1.95, "error": ""}),
    both("while both are covered no part is",
         [begin(), (1.0, {"windows": OVER_BOTH})], [[1.0, "plain"]], [[1.0, "plain"]], 1.99,
         now={"at": 1.99, "front": IN_FRONT, "left_out": ["Vault"], "how": "plain", "since": 1.0,
              "seen": 1.9, "error": ""}),
    both("what is left out on each of them is named",
         [begin({"apps": [VAULT, BROWSER], "titles": []}, running=[VAULT, BROWSER], windows=[
             window(BROWSER, [2000, 0, 90, 90]), window(VAULT, [0, 0, 90, 90]), EDITS])],
         [[0.0, "plain"]], [[0.0, "plain"]], 0.5,
         now={"at": 0.5, "front": IN_FRONT, "left_out": ["Vault", "Browser"], "how": "plain",
              "since": 0.0, "seen": 0.5, "error": ""}),
    both("a look that fails covers both, and it is said after ten seconds",
         [begin(), *streams(0.05, 12.05), (1.0, {"windows": None})],
         written(0.05, 0.95) + [[1.0, "plain"]], later(0.05, 0.95) + [[1.0, "plain"]], 12.09,
         now={"at": 12.09, "front": IN_FRONT, "left_out": [], "how": "plain", "since": 1.0,
              "seen": 12.07, "error": "macOS gives no list of the windows"}),
    both("one whose filter leaves out all that runs goes on then, and nobody is told of no picture",
         [begin(), (0.0, {"cut": [VAULT], "of": 1}), *streams(0.05, 12.05),
          (1.0, {"windows": None})],
         written(0.05, 0.95) + [[1.0, "plain"]], later(0.05, 12.05), 12.09,
         now={"at": 12.09, "front": IN_FRONT, "left_out": [], "how": "part", "since": None,
              "seen": 12.05, "error": ""}),
    both("a new private window holds the film of its own screen, and both filters are to change",
         [begin(WATCHED, [FOX, EDITOR], [PAGE]), *streams(0.05, 1.95),
          (1.0, {"windows": [{**fox("Fox", 2), "box": [2000, 0, 900, 600]}, PAGE]}),
          (1.1, {"windows": [{**HIDDEN, "box": [2000, 0, 900, 600]}, PAGE]})],
         written(0.05, 1.95), later(0.05, 0.95), 1.99, wants=[True, True]),
    both("each goes on once its own filter leaves the private window out",
         [begin(WATCHED, [FOX, EDITOR], [PAGE]), *streams(0.05, 1.95),
          (1.1, {"windows": [{**HIDDEN, "box": [1800, 0, 900, 600]}, PAGE]}),
          (1.22, {**LETS_THROUGH, "of": 1}), (1.52, {**LETS_THROUGH, "of": 0})],
         written(0.05, 1.05) + written(1.65, 1.95), later(0.05, 1.05) + later(1.35, 1.95), 1.99,
         wants=[False, False], cut=[1, 1]),
    both("a window that is asked is asked once for both, and holds the film of its own screen",
         [hears({**NOTES, "box": [0, 0, 900, 600]}), *streams(0.05, 1.95),
          (1.0, {"windows": [{**SECRET, "box": [2000, 0, 900, 600]},
                             {**NOTES, "box": [0, 0, 900, 600]}]}),
          (1.22, {**WITHOUT_SECRET, "of": 1}), (1.52, {**WITHOUT_SECRET, "of": 0})],
         written(0.05, 1.95), later(0.05, 0.95) + later(1.35, 1.95), 1.99, wants=[False, False],
         cut=[1, 1], asked=[[0.0, OWL, [1]], [1.0, OWL, [2]]]),
]
"""The film of each is a list of its own here."""


# -- the one picture of several screens -----------------------------------------------------------

def whole(says, parts, steps, pictures, until=9.0, size=(8, 4)):
    """A picture of the size `size` with the places `parts`. In a step the screen with that number
    has a picture of this light, None where it is covered. `pictures` has the moment of each that
    goes out, and the light of every screen in it: None for a gray one."""
    return {"case": says, "whole": [*size], "pause": 0.1, "until": until, "parts": [*parts],
            "steps": [{"at": at, "of": of, **({} if light is None else {"light": light})}
                      for at, of, light in steps], "pictures": pictures}


BESIDE = ["1,0,0,4,4", "4,4,0,4,2"]
WHOLES = [
    whole("the first goes out once each screen has one", BESIDE,
          [(0.0, 0, 20), (0.3, 1, 60)], [(0.3, (20, 60))]),
    whole("so it does where the second screen is the first to have one", BESIDE,
          [(0.0, 1, 60), (0.3, 0, 20)], [(0.3, (20, 60))]),
    whole("it waits for two seconds, and the place of a screen without one is gray", BESIDE,
          [(0.5, 0, 20), (1.0, 0, 30)], [(2.5, (30, None))]),
    whole("after that every change of the others goes out", BESIDE,
          [(0.0, 0, 20), (3.0, 0, 30), (4.0, 1, 60)],
          [(2.0, (20, None)), (3.0, (30, None)), (4.0, (30, 60))]),
    whole("also then no two go out within the pause", BESIDE,
          [(0.0, 0, 20), (3.0, 0, 30), (3.05, 0, 40)],
          [(2.0, (20, None)), (3.0, (30, None)), (3.1, (40, None))]),
    whole("a screen that is covered has something to show", BESIDE,
          [(0.0, 0, 20), (0.2, 1, None)], [(0.2, (20, None))]),
    whole("a change goes out at once, with what the other screen had", BESIDE,
          [(0.0, 0, 20), (0.0, 1, 60), (1.0, 1, 70), (3.0, 0, 30)],
          [(0.0, (20, 60)), (1.0, (20, 70)), (3.0, (30, 70))]),
    whole("what changes within the pause is in one picture, the newest of each", BESIDE,
          [(0.0, 0, 20), (0.0, 1, 60), (0.02, 0, 21), (0.04, 1, 61), (0.06, 0, 22), (0.5, 1, 62),
           (0.55, 0, 23)],
          [(0.0, (20, 60)), (0.1, (22, 61)), (0.5, (22, 62)), (0.6, (23, 62))]),
    whole("what is covered within the pause never goes out", BESIDE,
          [(0.0, 0, 20), (0.0, 1, 60), (0.03, 1, 61), (0.05, 1, None)],
          [(0.0, (20, 60)), (0.1, (20, None))]),
    whole("a covered screen leaves the place of the other as it is, and comes back", BESIDE,
          [(0.0, 0, 20), (0.0, 1, 60), (1.0, 0, None), (2.0, 0, 40)],
          [(0.0, (20, 60)), (1.0, (None, 60)), (2.0, (40, 60))]),
    whole("screens that lie one below the other", ["1,0,2,8,2", "4,0,0,6,2"],
          [(0.0, 0, 20), (0.0, 1, 60)], [(0.0, (20, 60))]),
    whole("three in a row", ["1,4,0,2,2", "4,0,0,4,4", "5,6,0,2,4"],
          [(0.0, 0, 20), (0.0, 1, 60), (0.0, 2, 90)], [(0.0, (20, 60, 90))]),
]


def painted(one, lights):
    """The bytes of a picture of such a case, pixel by pixel."""
    (width, height), light, color = one["whole"], {}, {}
    for part, first in zip(one["parts"], lights):
        _, left, top, wide, high = map(int, part.split(","))
        for y in range(high):
            for x in range(wide):
                light[left + x, top + y] = 48 if first is None else first + y
                color[left + x, top // 2 + y // 2] = 128 if first is None else (7, 9)[x % 2]
    return [light.get((x, y), 16) for y in range(height) for x in range(width)] \
        + [color.get((x, y), 128) for y in range(height // 2) for x in range(width)]


# -- stories: what gets into the log of the windows ----------------------------------------------

TITLED = {**LISTED, "keep_titles": True}
NEWS = [window(BROWSER, WHOLE, front=True, title="News")]
WRITING = [window(EDITOR, WHOLE, front=True, title="Letter")]
AHEAD = [window(VAULT, [0, 0, 9, 9], front=True, title="Bank and pension"),
         window(EDITOR, WHOLE, title="Letter")]
LETTER, READING = (EDITOR, "Editor", "Letter"), (BROWSER, "Browser", "News")
LEFT_OUT = front_log.LEFT_OUT

LOGGED = [
    (story("the window in front is noted while nothing of the list runs, to a second",
           [begin(TITLED, [EDITOR], WRITING), (4.5, {"windows": NEWS})], None, 8.0),
     [(0, LETTER), (5, READING)]),
    (story("it is noted to a tenth of a second while something of it runs",
           [begin(TITLED, windows=WRITING), (4.5, {"windows": NEWS})], None, 8.0),
     [(0, LETTER), (4.5, READING)]),
    (story("while the film is plain the log says no more than that",
           [begin(TITLED, windows=WRITING), *stream(0.05, 9.05), (3.0, {"windows": AHEAD}),
            (5.0, {"windows": NEWS})], None, 9.09),
     [(0, LETTER), (3, LEFT_OUT), (5.6, READING)]),
    (story("so it is until a picture may be written, on a screen that stands still",
           [begin(TITLED, windows=AHEAD), (1.0, {"single": None}), (2.0, {"windows": WRITING}),
            (6.0, {"single": 0.05})], None, 9.0),
     [(0, LEFT_OUT), (6.8, LETTER)]),
    (story("a window that the filter leaves out is not named where it is in front",
           [begin(TITLED, windows=WRITING), (0.0, {"cut": [VAULT]}), *stream(0.05, 8.05),
            (3.0, {"windows": AHEAD}), (5.0, {"windows": WRITING})], None, 8.09),
     [(0, LETTER), (3, LEFT_OUT), (5, LETTER)]),
    (story("nor is one of which macOS has told the process and not yet the identifier",
           [begin(TITLED, windows=WRITING), (0.0, {"cut": [VAULT]}), (3.0, {"windows": [
               {**AHEAD[0], "app": "Vault", "process_of": VAULT}]})], None, 6.0),
     [(0, LETTER), (3, LEFT_OUT)]),
    (story("and nothing is said to be left out where another one is",
           [begin(TITLED, windows=WRITING), (0.0, {"cut": [VAULT]}), *stream(0.05, 5.05),
            (3.0, {"windows": [*WRITING, window(VAULT, [0, 0, 9, 9])]})], None, 5.09),
     [(0, LETTER)]),
    (story("a window that the list names by a word of its title is not named",
           [begin({**TITLED, "titles": ["pension"]}, [EDITOR, BROWSER], WRITING),
            (3.0, {"windows": [window(BROWSER, WHOLE, front=True, title="My Pension")]})],
           None, 6.0),
     [(0, LETTER), (3, LEFT_OUT)]),
    (story("nor while the words have just gone from there",
           [begin({**TITLED, "titles": ["example bank"]}, [EDITOR, BROWSER], [BANK, OTHER]),
            (0.0, WITHOUT_BANK), (3.0, {"windows": [NEXT, OTHER]})], None, 6.0),
     [(0, LEFT_OUT), (5.0, (BROWSER, "Browser", "example.com/payments"))]),
    (story("a private window is not named, and a new one is noted once it has said what it is",
           [begin({**WATCHED, "keep_titles": True}, [FOX], [{**PAGE, "front": True}]),
            (3.0, {"windows": [fox("Fox", 2, front=True), PAGE]}),
            (3.3, {"windows": [HIDDEN, PAGE]}), (3.5, LETS_THROUGH),
            (6.0, {"windows": [fox("Fox", 3, front=True), PAGE]}),
            (6.3, {"windows": [fox("Letter", 3, front=True), PAGE]})], None, 9.0),
     [(0, (FOX, "Fox", "News")), (3.3, LEFT_OUT), (6.3, (FOX, "Fox", "Letter"))]),
    (story("so it is with one that says it to a screen reader alone",
           [begin({**HEARD, "keep_titles": True}, [OWL], [NOTES]), (0.0, {"hears": True}),
            (3.0, {"windows": [SECRET, NOTES]}), (3.5, WITHOUT_SECRET)], None, 6.0),
     [(0.1, (OWL, "Owl", "Notes")), (3.1, LEFT_OUT)]),
    (story("where the look fails nothing is noted",
           [begin(TITLED, windows=WRITING), *stream(0.05, 9.05), (3.0, {"windows": None}),
            (5.0, {"windows": NEWS})], None, 9.09),
     [(0, LETTER), (5.6, READING)]),
    (story("so it is while the list cannot be read",
           [begin(None, windows=AHEAD), *stream(0.05, 5.05)], None, 5.09),
     []),
    (story("without the titles the application is noted alone, and from the next line on",
           [begin(TITLED, windows=WRITING), (3.0, {"list": {**TITLED, "keep_titles": False}})],
           None, 8.0),
     [(0, LETTER), (3, (*LETTER[:2], None))]),
    (story("a list that says nothing of the titles keeps none",
           [begin(windows=WRITING)], None, 3.0),
     [(0, (*LETTER[:2], None))]),
]
"""Stories with the lines of the log that come of them. When a line comes is told in the table that
the other systems have too."""

BESIDE_IT = [window(BROWSER, [2000, 0, 900, 900], title="News"), *WRITING]
LOGGED += [
    ({**one, "screens": SCREENS}, says) for one, says in (
        (story("a window on the one screen is noted while the other one is covered",
               [begin(TITLED, windows=WRITING), *streams(0.05, 8.05),
                (3.0, {"windows": [window(VAULT, [2000, 0, 90, 90]), *WRITING]}),
                (5.0, {"windows": WRITING})], None, 8.09), [(0, LETTER)]),
        (story("and not where it is on the covered one itself",
               [begin(TITLED, windows=WRITING), *streams(0.05, 8.05),
                (3.0, {"windows": [window(VAULT, [0, 0, 90, 90]), *WRITING]}),
                (5.0, {"windows": WRITING})], None, 8.09),
         [(0, LETTER), (3, LEFT_OUT), (5.6, LETTER)]),
        (story("nor where it reaches onto that one",
               [begin(TITLED, windows=[window(EDITOR, [1000, 0, 1900, 900], front=True,
                                              title="Letter")]), *streams(0.05, 6.05),
                (3.0, {"windows": [window(VAULT, [3500, 0, 90, 90]),
                                   window(EDITOR, [1000, 0, 1900, 900], front=True,
                                          title="Letter")]})], None, 6.09),
         [(0, LETTER), (3, LEFT_OUT)]),
        (story("one that is on no recorded screen counts as covered with any of them",
               [begin(TITLED, windows=[window(EDITOR, [0, 1080, 900, 900], front=True,
                                              title="Letter")]), *streams(0.05, 6.05),
                (3.0, {"windows": [window(VAULT, [3500, 0, 90, 90]),
                                   window(EDITOR, [0, 1080, 900, 900], front=True,
                                          title="Letter")]})], None, 6.09),
         [(0, LETTER), (3, LEFT_OUT)]),
        (story("a window that both filters leave out is not named on either screen",
               [begin(TITLED, windows=WRITING), (0.0, {"cut": [VAULT]}), *streams(0.05, 8.05),
                (3.0, {"windows": [window(VAULT, [2000, 0, 90, 90], front=True)]}),
                (5.0, {"windows": WRITING})], None, 8.09),
         [(0, LETTER), (3, LEFT_OUT), (5, LETTER)]),
        (story("where the look fails nothing is noted of either screen",
               [begin(TITLED, windows=BESIDE_IT), *streams(0.05, 9.05), (3.0, {"windows": None}),
                (5.0, {"windows": NEWS})], None, 9.09), [(0, LETTER), (5.6, READING)]),
    )]
"""The same of two screens."""


def by_the_pixels(one):
    """The places of the windows that can be seen, found by laying them on the screen piece by
    piece. The edges of all windows divide the screen into pieces that are each of one kind."""
    boxes = [(x, y, x + w, y + h) for x, y, w, h in (each["box"] for each in one["windows"])]
    across, down = ({0, size, *(edge for box in boxes for edge in (box[at], box[at + 2])
                                if 0 < edge < size)}
                    for at, size in enumerate(one["screen"]))
    shown = set()
    for x in sorted(across)[:-1]:
        for y in sorted(down)[:-1]:
            for place, (left, top, right, bottom) in enumerate(boxes):
                if left <= x < right and top <= y < bottom:
                    shown.add(place)
                    if one["windows"][place]["solid"]:
                        break
    return sorted(shown)


class TheCases(unittest.TestCase):
    """The cases by themselves, which every system can look at."""

    def test_the_answers_are_what_the_pixels_say(self):
        for one in CASES:
            with self.subTest(one["case"]):
                self.assertEqual(one["seen"], by_the_pixels(one))
                self.assertLessEqual(set(one["left_out"]), set(one["seen"]))

    def test_no_two_cases_have_one_name(self):
        named = [one["case"] for one in (*CASES, *STORIES, *SEVERAL, *WHOLES,
                                         *(one for one, _ in LOGGED))]
        self.assertEqual(len(set(named)), len(named))


@functools.cache
def built() -> tempfile.TemporaryDirectory:
    """The application, built from its sources as they are, in a directory that is there until the
    tests have ended."""
    directory = tempfile.TemporaryDirectory()
    subprocess.run(["swiftc", "-swift-version", "5",
                    "-target", f"{os.uname().machine}-apple-macos15.0",
                    *map(str, sorted(HELPER.glob("*.swift"))),
                    "-o", str(Path(directory.name, "JobOS"))],
                   check=True, stdin=subprocess.DEVNULL)
    return directory


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("swiftc"),
                     "only a Mac with Apple's compiler can build the helper application")
class Built(unittest.TestCase):
    """What the application answers to cases."""

    @classmethod
    def setUpClass(cls):
        cls.program = str(Path(built().name, "JobOS"))

    def judged(self, cases):
        """What `JobOS judge` answers for the cases, one answer for each."""
        with tempfile.TemporaryDirectory() as directory:
            file = Path(directory, "cases.json")
            file.write_text(json.dumps(cases), encoding="utf-8")
            done = subprocess.run([self.program, "judge", str(file)], capture_output=True,
                                  stdin=subprocess.DEVNULL, timeout=60)
        self.assertEqual((done.returncode, done.stderr), (0, b""))
        answers = json.loads(done.stdout)
        self.assertEqual(len(answers), len(cases))
        return answers


class TheHelperItself(Built):
    def test_the_table_of_cases_gives_the_same_answers_in_the_helper(self):
        shared = [one for path in SHARED_CASES for one in json.loads(path.read_bytes())]
        for one, answer in zip(CASES + shared, self.judged(CASES + shared)):
            with self.subTest(one["case"]):
                self.assertEqual(answer, {name: one[name] for name in ("seen", "left_out")})

    def test_each_story_has_its_film(self):
        """The pictures, the looks, what is told and who is asked, on a clock that nobody waits
        for. Of several applications that are asked at one moment none is the first."""
        for one, answer in zip(STORIES, self.judged(STORIES)):
            answer["asked"].sort()
            with self.subTest(one["case"]):
                for name in ("film", "looks", "wants", "cut", "now", "asked", "browsers", "looked"):
                    if one.get(name) is not None:
                        self.assertEqual(answer[name], one[name], name)

    def test_each_story_of_two_screens_has_the_film_of_each(self):
        for one, answer in zip(SEVERAL, self.judged(SEVERAL)):
            films = [[[at, what] for at, of, what in answer["film"] if of == number]
                     for number in range(len(one["screens"]))]
            with self.subTest(one["case"]):
                for name in ("film", "looks", "wants", "cut", "now", "asked"):
                    if name in one:
                        self.assertEqual({**answer, "film": films}[name], one[name], name)

    def test_the_screens_are_put_into_one_picture(self):
        for one, answer in zip(WHOLES, self.judged(WHOLES)):
            with self.subTest(one["case"]):
                self.assertEqual([at for at, _ in answer["pictures"]],
                                 [at for at, _ in one["pictures"]])
                for (at, bytes_), (_, lights) in zip(answer["pictures"], one["pictures"]):
                    self.assertEqual(bytes_, painted(one, lights), at)

    def test_a_place_that_is_not_all_in_the_picture_is_refused(self):
        """The bytes of a screen would be written beside those of the picture."""
        words = ["1,0,0,4,4", "1,0,0,4", "1,0,0,4,4,4", "1,0,0,4,", "1,0,0,4,4,", "1,0,0,4,x", "",
                 "front", "-1,0,0,4,4", "1,-2,0,4,4", "1,0,-2,4,4", "1,0,0,0,4", "1,0,0,4,0",
                 "1,6,0,4,4", "1,0,2,4,4", "1,1,0,4,4", "1,0,1,4,2", "1,0,0,3,4", "1,0,0,4,3",
                 "4294967296,0,0,4,4", "1,9223372036854775806,0,4,4"]
        for word, answer in zip(words, self.judged([whole("", [word], [], []) for word in words])):
            with self.subTest(word):
                self.assertEqual(answer, {"pictures": []} if word == words[0]
                                 else {"refused": True})
        for more in (["1,0,0,4"], ["front"], ["1,0,0,4,4", "front"], ["front", "/a", "1,0,0,4,4"]):
            with self.subTest(more):
                done = subprocess.run([self.program, "screen", "8", "4", "10", *more],
                                      capture_output=True, stdin=subprocess.DEVNULL, timeout=60)
                self.assertEqual((done.returncode, done.stdout), (macos.UNKNOWN_WORD, b""))
                self.assertIn(b"DISPLAY,LEFT,TOP,WIDTH,HEIGHT", done.stderr)

    def logged(self, cases):
        """The log that the application writes in each of these cases: what is in its files, with
        the moment at which each was last written."""
        with tempfile.TemporaryDirectory() as directory:
            places = [Path(directory, str(number)) for number in range(len(cases))]
            for place in places:
                place.mkdir()
            self.judged([{**one, "log": str(place)} for one, place in zip(cases, places)])
            files = [sorted(place.iterdir()) for place in places]
            self.assertEqual({path.stat().st_mode & 0o777 for those in files for path in those},
                             {0o600})
            return [[(path.name, round(path.stat().st_mtime, 3), noted.lines(path))
                     for path in those] for those in files]

    def test_the_log_of_the_windows_is_the_one_of_the_other_systems(self):
        shown = {**noted.TABLE["shown"], "left out": [None] * 3, "nothing": []}
        cases, played = noted.TABLE["cases"], []
        for one in cases:
            looks = [look for first, until, what in one["looks"] for look in (
                [([], None)] if what == "unknown" else
                [([noted.moment(tenth / 10), *shown[what]],
                  noted.idle(tenth / 10, one.get("touched", ())))
                 for tenth in range(round(first * 10), round(until * 10))])]
            played.append({"looks": [found for found, _ in looks],
                           "idle": [idle for _, idle in looks]})
        for one, files in zip(cases, self.logged(played)):
            with self.subTest(one["says"]):
                self.assertEqual(files, noted.wanted(one))

    def test_each_story_has_its_log(self):
        """What the judge hands to it."""
        for (one, says), files in zip(LOGGED, self.logged([one for one, _ in LOGGED])):
            with self.subTest(one["case"]):
                self.assertEqual([line for _, _, there in files for line in there],
                                 [noted.line(at, what) for at, what in says])

    def test_a_file_that_holds_no_cases_is_refused_with_a_sentence(self):
        with tempfile.TemporaryDirectory() as directory:
            missing, broken = Path(directory, "missing.json"), Path(directory, "broken.json")
            broken.write_text('{"case": ', encoding="utf-8")
            for file in (missing, broken):
                done = subprocess.run([self.program, "judge", str(file)], capture_output=True,
                                      stdin=subprocess.DEVNULL, text=True, timeout=60)
                self.assertEqual((done.returncode, done.stdout), (1, ""))
                self.assertEqual(done.stderr, f"{file} holds no cases\n")

    def test_its_state_says_that_it_knows_the_list_several_screens_and_titles(self):
        """Whether macOS lets it hear the titles it does not say, and no test asks it that: macOS
        would put the terminal of whoever runs the tests on the page of that permission
        (`tests/test_titles_mac.py`)."""
        done = subprocess.run([self.program, "state"], capture_output=True, check=True,
                              stdin=subprocess.DEVNULL, timeout=60)
        self.assertEqual(json.loads(done.stdout)["leaves_out"], 2)
        self.assertIs(json.loads(done.stdout)["every_screen"], True)
        self.assertIs(json.loads(done.stdout)["hears_titles"], True)

    def test_the_windows_of_this_mac_are_told_with_the_fields_of_a_window(self):
        done = subprocess.run([self.program, "windows"], capture_output=True,
                              stdin=subprocess.DEVNULL, text=True, timeout=60)
        if done.returncode:                 # a Mac at whose screen nobody is logged in
            self.assertEqual((done.returncode, done.stdout, done.stderr),
                             (1, "", "macOS gives no list of the windows\n"))
            return
        found = json.loads(done.stdout)
        for one in found:
            self.assertEqual(sorted(one), sorted(window(VAULT, WHOLE)))
            self.assertEqual([type(one[name]) for name in ("app", "name", "title")], [str] * 3)
            self.assertEqual([type(one[name]) for name in ("solid", "front")], [bool] * 2)
            self.assertEqual([type(each) for each in one["box"]], [int] * 4)
        self.assertLessEqual(sum(one["front"] for one in found), 1)
        # macOS says of no window whether one can see through it.
        self.assertFalse(any(one["solid"] for one in found))


class TheHelpersWindows(unittest.TestCase):
    """The module's question for the windows, with a stand-in for what the application prints."""

    def asked(self, stdout=b"", stderr=b"", code=0, fails=None):
        """What `macos.windows` makes of such an answer, or the words of its error."""
        def run(command, **how):
            self.assertEqual(command, ["the application", "windows"])
            self.assertEqual(how["stdin"], subprocess.DEVNULL)
            self.assertLessEqual(how["timeout"], 20)
            if fails:
                raise fails
            return types.SimpleNamespace(stdout=stdout, stderr=stderr, returncode=code)

        with mock.patch.object(macos.subprocess, "run", run):
            try:
                return macos.windows("the application")
            except OSError as error:
                return str(error)

    def test_they_come_from_front_to_back_as_the_application_has_them(self):
        found = [window(VAULT, [1, 2, 3, 4], front=True), window(EDITOR, WHOLE, title="Ünïcode")]
        self.assertEqual(self.asked(json.dumps(found).encode()), found)
        self.assertEqual(self.asked(b"[]"), [])

    def test_an_application_that_does_not_know_the_word_is_named_as_an_older_one(self):
        self.assertEqual(self.asked(stderr=b"usage: JobOS [--for PID | state]\n", code=2),
                         "the helper application is older than this JobOS and cannot tell the "
                         "windows")

    def test_what_the_application_says_of_a_failure_is_passed_on(self):
        self.assertEqual(self.asked(stderr=b"macOS gives no list of the windows\n", code=1),
                         "macOS gives no list of the windows")
        self.assertEqual(self.asked(b"[]", stderr=b"\n", code=1),
                         "the helper application gave no list of the windows")

    def test_an_answer_that_is_no_list_of_windows_is_an_error(self):
        for answer in (b"", b"{}", b"[1]", b"[", b"\xff"):
            with self.subTest(answer):
                self.assertEqual(self.asked(answer),
                                 "the helper application gave no list of the windows")
        for fails in (subprocess.TimeoutExpired("the application", 20),
                      PermissionError(13, "Permission denied")):
            with self.subTest(fails):
                self.assertEqual(self.asked(fails=fails),
                                 "the helper application gave no list of the windows")

    def test_the_screen_has_the_pixels_in_which_the_boxes_are_told(self):
        for screen, pixels in (((1, 1512, 982, 2.0), (3024, 1964)),
                               ((1, 1920, 1080, 1.0), (1920, 1080)), ((0, 0, 0, 1.0), (0, 0))):
            with mock.patch.object(macos, "main_screen", lambda: screen):
                self.assertEqual(macos.screen_pixels(), pixels)


class WithTheList(unittest.TestCase):
    """What the list learns of a Mac, from its question to what the application prints."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dirs = paths.prepare(paths._under(Path(tmp.name, "home")))
        program = Path(tmp.name, macos.BUNDLE, macos.PROGRAM)
        program.parent.mkdir(parents=True)
        program.touch()
        self.answers = {"state": {"screen": True, "microphone": "granted", "leaves_out": 2},
                        "windows": [window(VAULT, [1, 2, 3, 4], front=True),
                                    window(EDITOR, WHOLE, solid=False, title="notes")]}

        def run(command, **_how):
            self.assertEqual(command[0], str(program))
            return types.SimpleNamespace(stdout=json.dumps(self.answers[command[1]]).encode(),
                                         stderr=b"", returncode=0)

        for change in (mock.patch.object(leave_out, "SYSTEM", "mac"),
                       mock.patch.object(supervisor, "capture_module", lambda: macos),
                       mock.patch.object(macos, "app_dirs", lambda: (Path(tmp.name),)),
                       mock.patch.object(macos, "main_screen", lambda: (1, 1512, 982, 2.0)),
                       mock.patch.object(macos.subprocess, "run", run)):
            change.start()
            self.addCleanup(change.stop)

    def test_how_an_application_is_left_out_and_what_a_person_is_told_of_it(self):
        self.assertEqual(leave_out.asked(self.dirs), ("cut", front.sentences("cut", True)))
        del self.answers["state"]["leaves_out"]
        self.assertEqual(leave_out.asked(self.dirs), ("", [front.OLDER]))

    def test_the_windows_with_their_fields_and_the_pixels_of_the_screen(self):
        self.assertEqual(leave_out.look(self.dirs), (
            [front.Window(VAULT, "Vault", "", (1, 2, 3, 4), True, True),
             front.Window(EDITOR, "Editor", "notes", (0, 0, 1920, 1080), False, False)],
            [(0, 0, 3024, 1964)]))


class Process:
    """A process that the recorder has started. It runs until the test gives it an exit code."""

    def __init__(self, command):
        self.args, self.code = command, None

    def poll(self):
        return self.code


class Writer:
    """What the capture module uses of a writer: its name, its processes and `stop`."""

    def __init__(self, name):
        self.name, self.proc, self.feeder, self.started_at = name, None, None, 0.0

    def stop(self):
        self.proc = self.feeder = None


class TheRecorder(unittest.TestCase):
    """What the capture module makes of an application that knows the list, and of one that was
    built before. The test plays the supervisor, and `answer` is what the application says to
    `state`."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.app = str(self.root / "JobOS")
        Path(self.app).touch()
        self.cfg = {"state_dir": str(self.root / "state"), "pause_path": str(self.root / "paused"),
                    "python": "python3", "app": self.app, "fps": 10, "gop_seconds": 2}
        self.front = str(self.root / "state" / "front")
        self.older = {"screen": True, "microphone": "granted"}
        self.answer, self.now, self.asked = {**self.older, "leaves_out": 1}, 1000.0, 0
        self.writers = Writer("video"), Writer("audio")
        self.capture = macos.Capture(self.cfg, self.writers, None)
        self.started = []
        self.enterContext(mock.patch.object(macos, "session_state", lambda: (True, False)))
        self.enterContext(mock.patch.object(macos, "main_screen", lambda: (1, 1920, 1080, 1.0)))
        self.enterContext(mock.patch.object(macos, "clock", lambda: self.now))
        self.enterContext(mock.patch.object(macos.subprocess, "run", self.state))

    def state(self, command, **_):
        self.assertEqual(command, [self.app, "state"])
        self.asked += 1
        if isinstance(self.answer, Exception):
            raise self.answer
        return types.SimpleNamespace(stdout=json.dumps(self.answer).encode(), returncode=0)

    def passes(self, seconds=0.0):
        """One pass of the supervisor, so many seconds after the last. The answer has what was
        started in it, by the words behind the module's name."""
        self.now += seconds
        self.started = []
        allowed = self.capture.signal(None)
        for writer in self.writers:
            if allowed and writer.proc is None:
                writer.feeder = Process(self.capture.feeder_command(writer.name))
                writer.proc = Process([])
                self.started.append(writer.feeder.args[4:])
        return self.started

    SCREEN = "1920", "1080", "10"

    def test_an_application_that_knows_the_list_is_told_where_it_is(self):
        self.assertEqual(self.passes(), [["screen", self.app, *self.SCREEN, "front", self.front],
                                         ["sound", self.app, "front", self.front]])

    def test_one_that_was_built_before_gets_the_words_that_it_knows(self):
        """It ends at once where it is given one more."""
        self.answer = self.older
        self.assertEqual(self.passes(), [["screen", self.app, *self.SCREEN], ["sound", self.app]])

    def test_the_streams_of_one_that_was_built_anew_get_the_list(self):
        self.answer = self.older
        self.passes()
        self.answer = {**self.older, "leaves_out": 1}
        for writer in self.writers:
            writer.stop()
        self.assertEqual(self.passes(60), [["screen", self.app, *self.SCREEN, "front", self.front],
                                           ["sound", self.app, "front", self.front]])

    def test_no_stream_starts_before_the_application_has_answered(self):
        """One that is started without the list would go on without it."""
        for answer in (OSError("busy"), subprocess.TimeoutExpired("JobOS", 20), {}):
            self.answer = answer
            self.assertEqual(self.passes(60), [], answer)
        self.answer = {**self.older, "leaves_out": 1}
        self.assertEqual([words[-2:] for words in self.passes(60)], [["front", self.front]] * 2)

    def test_a_question_without_an_answer_changes_nothing(self):
        self.passes()
        for answer in (OSError("gone"), subprocess.TimeoutExpired("JobOS", 20), {}, [], 7,
                       "the screen"):
            self.answer = answer
            self.assertEqual(self.passes(60), [], answer)
            self.assertIn("front", self.capture.feeder_command("video"))

    def test_what_is_left_out_is_promised_by_the_application_that_is_there(self):
        for answer, how in (({**self.older, "leaves_out": 2}, "cut"),
                            ({**self.older, "leaves_out": 1}, "apps"), (self.older, "older"),
                            ({}, "older"), (["leaves_out"], "older"), (7, "older"),
                            (OSError("broken"), "older")):
            with self.subTest(answer):
                self.answer = answer
                self.assertEqual(macos.Capture.leaves_out(self.cfg), how)

    def test_where_there_is_none_yet_the_one_that_will_be_built_counts(self):
        """`jobos setup` says what is recorded before it builds the application, and without one
        nothing is recorded."""
        Path(self.app).unlink()
        with mock.patch.object(macos, "app_dirs", lambda: (self.root / "a", self.root / "b")):
            self.assertEqual(macos.Capture.leaves_out(self.cfg), "cut")
        self.assertEqual(self.asked, 0)


@unittest.skipUnless(os.name == "posix", "a shell script stands in for the application")
class TheFeeder(unittest.TestCase):
    """The module as the program that feeds a writer: it hands the words on to the application."""

    def test_the_application_gets_the_words_that_follow_its_own(self):
        """Run as the recorder runs it. The application ends as one whose stream the person has
        stopped, and the feeder with it."""
        with tempfile.TemporaryDirectory() as directory:
            program, noted = Path(directory, "JobOS"), Path(directory, "noted")
            program.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" >"{noted}"\nexit 5\n')
            program.chmod(0o755)
            # The one of the sound asks first whether the screen is locked. Here it is open.
            open_screen = ("import sys\nfrom jobos.client.recorder import macos\n"
                           "macos.session_state = lambda: (True, False)\n"
                           "macos.end(macos.main(sys.argv[1:]))")
            for own, run in ((["screen", "64", "48", "10"], ["-m", "jobos.client.recorder.macos"]),
                             (["sound"], ["-c", open_screen])):
                for words in ([], ["front", f"{directory}/a directory"]):
                    with self.subTest(own=own, words=words):
                        done = subprocess.run(
                            [sys.executable, "-B", *run, own[0], str(program), *own[1:], *words],
                            cwd=ROOT, stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
                        self.assertEqual(done.returncode, macos.STOPPED, done.stderr)
                        self.assertEqual(noted.read_text().splitlines(), [*own, *words])


if __name__ == "__main__":
    unittest.main()
