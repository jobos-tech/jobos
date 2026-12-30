"""Which windows can be seen, which of them are left out, and what a person is told about it.

`front_cases.json` holds the answers that every program gives which judges a picture, in Python or
in the Mac's helper application. No window of this computer is looked at here."""

import dataclasses
import json
import random
import re
import shlex
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from jobos import cli
from jobos.client.recorder import front, linux, shared
from jobos.client.recorder.front import Window

TABLE = json.loads(Path(__file__).with_name("front_cases.json").read_text("utf-8"))
"""For each case the windows of a look from front to back, the recorded screen and the list. `seen`
and `left_out` are the windows that can be seen and those that are left out, by their places from 0
on."""

SEVERAL = json.loads(Path(__file__).with_name("front_screens_cases.json").read_text("utf-8"))
"""The same with several recorded screens: `screens` has the place of each on the desktop."""

FFMPEG = shutil.which("ffmpeg")


def window(app="app", box=(0, 0, 100, 100), solid=True, title=""):
    return Window(app, app, title, box, solid, False)


class TheTable(unittest.TestCase):
    def test_every_case_has_its_answers(self):
        self.assertGreater(len(TABLE), 20)
        self.assertGreater(len(SEVERAL), 10)
        for case in TABLE + SEVERAL:
            with self.subTest(case["case"]):
                there = [Window(**{**one, "box": tuple(one["box"])}) for one in case["windows"]]
                screens = case["screens"] if "screens" in case else [(0, 0, *case["screen"])]
                for name, found in (
                        ("seen", front.seen(there, screens)),
                        ("left_out", front.left_out(there, screens, case["list"]))):
                    # By the object and not by its fields: two windows can be alike.
                    self.assertEqual([next(place for place, one in enumerate(there) if one is each)
                                      for each in found], case[name], name)

    def test_a_program_in_another_language_can_read_it(self):
        """Each case has the same fields, and each window those of `Window` that every system tells.
        What is known of the browsers stands in the lists that are about them alone."""
        fields = [field.name for field in dataclasses.fields(Window)
                  if field.default is dataclasses.MISSING]
        for case in TABLE:
            with self.subTest(case["case"]):
                self.assertEqual(list(case), ["case", "screen", "list", "windows", "seen",
                                              "left_out"])
                self.assertEqual([*case["list"], "private"][:3], ["apps", "titles", "private"])
                for known in case["list"].get("private", {}).values():
                    self.assertEqual(list(known), ["ends", "first"])
                for one in case["windows"]:
                    self.assertEqual(list(one), fields)
                self.assertLessEqual(set(case["left_out"]), set(case["seen"]))
        names = [case["case"] for case in TABLE]
        self.assertEqual(len(set(names)), len(names))

    def test_the_list_is_in_small_letters(self):
        """As `front/list.json` has it, so that no judge has to change it with each picture."""
        for case in TABLE:
            for word in (*case["list"]["apps"], *case["list"]["titles"],
                         *case["list"].get("private", ())):
                self.assertEqual(word, word.lower())
                self.assertNotEqual(word, "")


class Seen(unittest.TestCase):
    WIDE, HIGH = 12, 9

    def painted(self, there, screens):
        """Which of the windows show a pixel, by painting them from the back to the front. A window
        that shows what is behind it takes no pixel from that one."""
        found = []
        for place, one in enumerate(there):
            left, top, width, height = one.box
            pixels = {(x, y) for x0, y0, wide, high in screens
                      for x in range(max(left, x0), min(left + width, x0 + wide))
                      for y in range(max(top, y0), min(top + height, y0 + high))}
            for before in there[:place]:
                if before.solid:
                    x0, y0, wide, high = before.box
                    pixels -= {(x, y) for x, y in pixels
                               if x0 <= x < x0 + wide and y0 <= y < y0 + high}
            if pixels:
                found.append(one)
        return found

    def test_it_agrees_with_windows_that_are_painted_pixel_by_pixel(self):
        chance = random.Random(20261229)
        whole = 0, 0, self.WIDE, self.HIGH
        for number in range(3000):
            # Of several screens some lie over each other here, which no desktop has.
            screens = [whole] if number % 2 else [
                (chance.randint(-6, 6), chance.randint(-6, 6), chance.randint(1, 8),
                 chance.randint(1, 8)) for _ in range(chance.randint(0, 3))]
            there = [window(str(place), (chance.randint(-4, 11), chance.randint(-4, 8),
                                         chance.randint(0, 9), chance.randint(0, 7)),
                            solid=chance.random() < 0.8)
                     for place in range(chance.randint(1, 9))]
            self.assertEqual(front.seen(there, screens), self.painted(there, screens),
                             (number, screens, there))

    def test_a_desktop_with_many_windows_is_judged_at_once(self):
        """Two hundred windows in steps, each of which leaves an edge of the next one open."""
        there = [window(str(place), (place, place, 900, 600)) for place in range(200)]
        self.assertEqual(front.seen(there, [(0, 0, 1920, 1080)]), there)


class MoreThanTheWindows(unittest.TestCase):
    def test_what_nobody_can_list_is_left_out_as_soon_as_anything_is(self):
        """The list is that of a judge or that of a command, which has more in it."""
        more = dataclasses.replace(window(), shows_more=True)
        edge = {"msedge.exe": {"ends": [" - Edge"], "first": []}}
        for nothing in (front.NOTHING, {"apps": [], "titles": [], "private": {},
                                        "keep_titles": True}):
            for one, out in (({}, False), ({"apps": ["vault.exe"]}, True),
                             ({"titles": ["bank"]}, True), ({"private": edge}, True)):
                self.assertEqual(front.left_out([more], [(0, 0, 10, 10)], {**nothing, **one}),
                                 [more] if out else [], one)


class ByTheTitle(unittest.TestCase):
    """The words of the list in the title of a window. `front.comparable` puts both into one form,
    the words where the list is written and the title in the judge."""

    def test_words_are_found_in_every_form_in_which_a_title_can_have_them(self):
        for words, title, found in (
                ("Example Bank", "Accounts - EXAMPLE bank - Browser", True),
                ("example bank", "Example Banking", True),
                ("Example Bank", "Example - Bank", False),
                # A letter and its accent can be two characters, and a blank one at which no line
                # ends.
                ("R\u00e9sum\u00e9", "Re\u0301sume\u0301 2026 - Calc", True),
                ("Re\u0301sume\u0301", "R\u00c9SUM\u00c9 2026 - Calc", True),
                ("Example Bank", "Example\u00a0Bank", True),
                # A capital sigma has two small forms, and Python takes the one for the end of a
                # word where a whole text is put into small letters.
                ("\u039f\u0394\u039f\u03a3", "\u039f\u0394\u039f\u03a3\u0397\u039c\u0391", True),
                ("Resume", "R\u00e9sum\u00e9 2026 - Calc", False)):
            with self.subTest(words=words, title=title):
                listed = {"apps": [], "titles": [front.comparable(words)], "private": {}}
                one = window("browser", title=title)
                self.assertEqual(front.left_out([one], [(0, 0, 10, 10)], listed),
                                 [one] if found else [])

    def test_without_such_words_no_title_is_gone_through(self):
        """A judge asks this of every window with each picture, and as a rule there are none."""
        with mock.patch.object(front, "comparable", side_effect=AssertionError):
            self.assertEqual(front.left_out([window(title="News")], [(0, 0, 10, 10)], {
                "apps": [], "titles": [], "private": {}}), [])

    def test_a_person_reads_that_it_was_the_title_and_not_which_words(self):
        """What they read stands on the screen, in the icon's menu and in a notification, and so in
        the recording."""
        fox = {"fox": {"ends": [" (Private)"], "first": []}}
        for app, title, says in (("browser", "Example Bank", "browser (by its title)"),
                                 ("vault", "Example Bank", "vault"),
                                 ("fox", "Example Bank (Private)", "fox (private)"),
                                 ("fox", "Example Bank", "fox (by its title)"),
                                 ("browser", "News", "browser")):
            with self.subTest(app=app, title=title):
                self.assertEqual(front.called(window(app, title=title), {
                    "apps": ["vault"], "titles": ["example bank"], "private": fox}), says)


class YetToSay(unittest.TestCase):
    def test_one_that_has_not_said_in_time_what_it_is_is_left_out_where_private_ones_are(self):
        late = dataclasses.replace(window("msedge.exe"), late=True)
        edge = {"msedge.exe": {"ends": [" - Edge"], "first": []}}
        for one, private, out in ((late, edge, True), (late, {}, False),
                                  (window("msedge.exe"), edge, False),
                                  (dataclasses.replace(window("other"), late=True), edge, False)):
            listed = {"apps": [], "titles": [], "private": private}
            self.assertEqual(front.left_out([one], [(0, 0, 10, 10)], listed), [one] if out else [],
                             (one, private))
        self.assertEqual(front.called(late, {"apps": [], "titles": [], "private": edge}),
                         "msedge.exe", "nobody knows yet that it is a private one")


class Plain(unittest.TestCase):
    def test_it_is_one_picture_of_one_gray(self):
        for wide, high in ((1920, 1080), (1366, 768), (2, 2)):
            picture = front.plain(wide, high)
            self.assertEqual(len(picture), wide * high * 3 // 2)
            self.assertEqual(set(picture[:wide * high]), {48})
            self.assertEqual(set(picture[wide * high:]), {128})
            self.assertEqual(front.plain(wide, high, bgr0=True),
                             bytes((37, 37, 37, 0)) * (wide * high))

    @unittest.skipUnless(FFMPEG, "needs ffmpeg")
    def test_the_film_of_an_x_display_has_the_same_gray(self):
        """The feeder writes it in the colors of a screen there, and x264's ffmpeg converts it."""
        _before, words = linux.ENCODERS["libx264"]
        coded = subprocess.run(
            [FFMPEG, "-v", "error", "-f", "rawvideo", "-pix_fmt", "bgr0", "-video_size", "64x36",
             "-i", "-", *words[:words.index("-c:v")], "-f", "rawvideo", "-"],
            input=front.plain(64, 36, bgr0=True), stdout=subprocess.PIPE, timeout=60,
            check=True).stdout
        self.assertEqual(coded, front.plain(64, 36))

    @unittest.skipUnless(FFMPEG, "needs ffmpeg")
    def test_ffmpeg_reads_it_as_that_gray(self):
        shown = subprocess.run(
            [FFMPEG, "-v", "error", "-f", "rawvideo", "-pix_fmt", "nv12", "-video_size", "64x36",
             "-i", "-", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
            input=front.plain(64, 36), capture_output=True, timeout=60, check=True).stdout
        self.assertEqual(len(shown), 64 * 36 * 3)
        self.assertLessEqual(max(shown) - min(shown), 1, "it has no color and no edge")
        # 48 in the film's range of 16 to 235 is 37 in the full one, but for what ffmpeg rounds.
        self.assertAlmostEqual(shown[0], 37, delta=3)


class Sentences(unittest.TestCase):
    def test_the_promise_is_made_where_something_is_left_out_and_nowhere_else(self):
        """What the capture module answers decides alone, also on a desktop that tells no other
        program its windows."""
        for how, sound, more in (("plain", "sound", []), ("cut", "sound_mac", []),
                                 ("apps", "sound_mac", [front.OLDER_PRIVATE])):
            for tells in (True, False):
                self.assertEqual(front.sentences(how, tells), [
                    front.PROMISE["picture"], front.PROMISE[sound], front.PROMISE["window"],
                    *more])
        self.assertEqual(front.sentences("", True), [front.NOT_YET])
        self.assertEqual(front.sentences("", False), [front.NO_WINDOWS])

    def test_where_nothing_is_left_out_no_sentence_promises_anything(self):
        for said in (front.NOT_YET, front.NO_WINDOWS):
            self.assertIn("leaves nothing out", said)
            self.assertIn("your password manager is recorded like everything else", said)
            self.assertNotIn("list", said)

    def test_what_they_tell_a_person_to_type_can_be_typed(self):
        for said in (front.NOT_YET, front.NO_WINDOWS):
            [command] = re.findall("`(jobos [^`]+)`", said)
            self.assertEqual(cli.build_parser().parse_args(shlex.split(command)[1:]).duration,
                             "5m")


class WhatAModuleLeavesOut(unittest.TestCase):
    def test_a_module_that_does_not_speak_of_it_leaves_nothing_out(self):
        self.assertEqual(shared.Capture.leaves_out({}), "")


if __name__ == "__main__":
    unittest.main()
