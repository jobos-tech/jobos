"""The sound on the bars of the server's page, in a headless Chrome: which blocks are high, and what
the line under the bars and a screen reader say of a moment.

What a sound file holds is the server's to say (`meetings.heard`), which
`tests/test_timeline_sound.py` holds. Here measurements stand in the records, some with sound, some
without and some of a file that nobody could measure, and the page has to draw them and to put them
into words. A pointer is moved over a bar as a mouse moves it, to a time that is given by UTC, which
is the clock of the browser here and that of the job.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import unittest

from jobos import ring
from tests.test_page2_bars import DAY, clock
from tests.test_page2_sight import Sized
from tests.test_page_browser import chrome
from tests.test_page_views_browser import Viewed

HOUR = 3600
LOUD, QUIET = 650_000, 45_000       # bytes of a period with speech in it, and of a silent one

HOW = "To see the screen, click a bar or use the arrow keys on it. Drag over it for a stretch."
SPEECH = "somebody spoke or a video played"
WORDS = {"8:02": "quiet", "8:12": SPEECH, "8:22": "recorded, its sound is not measured",
         "8:47": "recorded without sound", "9:30": "no recording"}
"""What the page says of a moment of the laptop, by the time of the day."""


class Heard(Viewed):
    """The laptop recorded from 8:00 to 9:00 with a meeting from 8:10 to 8:30, and its sound until
    8:40: quiet, then with speech from 8:10 to 8:20, and with a file at 8:20 that could not be
    measured. The studio has sound with speech, and no silent file yet by which that is known. The
    desk was paired anew at 8:30."""

    STEPS = """
    function bar(name) {
      return Array.from(document.querySelectorAll("#bars .row")).filter(function (row) {
        return row.querySelector(".computer").textContent.indexOf(name) === 0;
      })[0].querySelector(".bar");
    }
    /* Move the pointer over a bar, to where a time of the day stands, or take it away. */
    function point(name, time) {
      const box = bar(name).querySelector("svg").getBoundingClientRect();
      const [hours, minutes] = time.split(":").map(Number);
      bar(name).dispatchEvent(new PointerEvent("pointermove", { bubbles: true, clientY: box.top,
        clientX: box.left + (hours * 60 + minutes + 0.2) * box.width / 1440 }));
      return byId("under").textContent;
    }
    function away(name) {
      bar(name).dispatchEvent(new PointerEvent("pointerleave"));
      return byId("under").textContent;
    }
    function blocks(name, kind) {
      return Array.from(bar(name).querySelectorAll(kind)).map(function (one) {
        return ["x", "width", "y", "height"].map(function (side) {
          return Number(one.getAttribute(side));
        });
      });
    }
    function places() {
      return ["bars", "under", "screen-head"].map(function (name) {
        return Math.round(byId(name).getBoundingClientRect().top + scrollY);
      });
    }
    function minute(at) {
      return new Intl.DateTimeFormat(undefined,
        { hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(at * 1000);
    }
    /* What the line under the bars says, and what it has as its title. */
    function titled() {
      return [byId("under").textContent, byId("under").getAttribute("title")];
    }
    await begun();
    await until("the bars", function () { return document.querySelector(".bar"); });
    await sleep(300);
    seen.drawn = {};
    for (const name of ["laptop", "studio", "desk"]) {
      seen.drawn[name] = [blocks(name, ".stretch"), blocks(name, ".speech"),
                          blocks(name, ".meeting")];
    }
    seen.inks = [".stretch", ".speech"].map(function (kind) {
      return getComputedStyle(document.querySelector(kind)).fill;
    });
    seen.nothing = byId("under").textContent;
    seen.titled = [titled()];
    seen.places = [places()];
    seen.under = {};
    for (const time of /*TIMES*/) {
      seen.under[time] = point("laptop", time);
    }
    seen.titled.push(titled());
    seen.places.push(places());
    seen.studio = point("studio", "8:12");
    seen.desk = ["8:12", "8:32"].map(function (time) { return point("desk", time); });
    seen.away = [away("desk")];

    /* A moment is chosen, and the pointer goes over another bar and away. */
    await after(function () { document.querySelector("#meetings button").click(); });
    seen.chosen = [byId("under").textContent, bar("laptop").getAttribute("aria-valuetext")];
    seen.titled.push(titled());
    seen.other = [point("studio", "9:30"), bar("laptop").getAttribute("aria-valuetext")];
    seen.away.push(away("studio"));
    /* Without the panel of the stretch, which the meeting chose as well. */
    byId("close").click();
    seen.places.push(places());
    seen.values = {};
    for (const time of /*TIMES*/) {
      const box = bar("laptop").querySelector("svg").getBoundingClientRect();
      const [hours, minutes] = time.split(":").map(Number);
      bar("laptop").dispatchEvent(new MouseEvent("click", { bubbles: true, clientY: box.top + 5,
        clientX: box.left + (hours * 60 + minutes + 0.2) * box.width / 1440 }));
      await sleep(100);
      seen.values[time] = [bar("laptop").getAttribute("aria-valuetext"),
                           byId("moment").textContent];
    }
    seen.rest = bar("studio").getAttribute("aria-valuetext");
    seen.minutes = Object.fromEntries(/*MOMENTS*/.map(function (at) { return [at, minute(at)]; }));
    seen.hint = document.querySelector("#recorded-head + .hint").textContent;
    byId("later").click();
    await until("a day without a bar", function () {
      return byId("said").textContent && !document.querySelector(".bar");
    });
    seen.empty = byId("under").textContent;
    seen.titled.push(titled());
    """

    @classmethod
    def records(cls):
        super().records()
        cls.sounds("laptop", "0:00", "2:00", QUIET, day=-1)
        for first, after, far in (("8:00", "8:10", QUIET), ("8:10", "8:20", LOUD),
                                  ("8:20", "8:25", None), ("8:25", "8:40", QUIET)):
            cls.sounds("laptop", first, after, far)
        cls.paired("studio", "studio", "0e0000")
        cls.recorded("studio", "8:00", "9:00")
        cls.sounds("studio", "8:10", "8:20", None)
        cls.paired("desk before", "desk", "00e000", end="leave")
        cls.recorded("desk before", "8:00", "8:30")
        cls.sounds("desk before", "8:00", "8:10", QUIET)
        cls.sounds("desk before", "8:10", "8:15", LOUD)
        cls.sounds("desk before", "8:15", "8:30", QUIET)
        cls.paired("desk", "desk", "0000e0")
        cls.recorded("desk", "8:30", "9:00")
        cls.sounds("desk", "8:30", "8:45", QUIET)

    @classmethod
    def sounds(cls, key, first, after, far, day=0):
        """Sound files of a pairing, one for each period of the stretch. `far` is what was measured
        of each, and None for a file that could not be measured."""
        client = cls.who[key]
        for begin in range(DAY + day * 24 * HOUR + clock(first),
                           DAY + day * 24 * HOUR + clock(after), ring.PERIOD):
            name = ring.segment_name("a", begin)
            cls.store.record_segment(client, "acme", name, "a", begin, 1000, "0" * 64,
                                     ended=begin + ring.PERIOD)
            cls.store.note_sound(client, "acme", name, begin, "0" * 64, {} if far is None else {
                "far": far, "near": 1, "seconds": float(ring.PERIOD)})

    @classmethod
    def steps(cls):
        times = [DAY + clock(time) for time in (*WORDS, "8:10", "8:30", "8:32")]
        return (cls.STEPS.replace("/*TIMES*/", str(list(WORDS)))
                .replace("/*MOMENTS*/", str(times)))

    def said(self, time, words, meeting=False):
        """The line under the bars for a time of the day."""
        minutes = self.seen["minutes"]
        begins, ends = (minutes[str(DAY + clock(one))] for one in ("8:10", "8:30"))
        return (f"{minutes[str(DAY + clock(time))]}, {words}"
                + (f", meeting {begins} to {ends}" if meeting else ""))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class OnTheBars(Heard):
    def test_what_was_recorded_is_low_and_where_somebody_spoke_it_is_high(self):
        """The two are told apart by their height, for whoever tells no colors apart, and stand on
        one line. A meeting is a mark above both."""
        hour, minute = HOUR, 60
        self.assertEqual(self.seen["drawn"], {
            "laptop": [[[8 * hour, hour, 10, 2]],
                       [[8 * hour + 10 * minute, 10 * minute, 5, 7]],
                       [[8 * hour + 10 * minute, 20 * minute, 0, 3]]],
            "studio": [[[8 * hour, hour, 10, 2]], [], []],
            "desk": [[[8 * hour, 30 * minute, 10, 2], [8 * hour + 30 * minute, 30 * minute, 10, 2]],
                     [[8 * hour + 10 * minute, 5 * minute, 5, 7]], []]})
        self.assertEqual(*self.seen["inks"])

    def test_the_line_says_where_somebody_spoke_and_in_which_meeting(self):
        self.assertEqual(self.seen["under"]["8:12"], self.said("8:12", SPEECH, meeting=True))

    def test_the_line_calls_quiet_what_was_measured_so(self):
        self.assertEqual(self.seen["under"]["8:02"], self.said("8:02", "quiet"))

    def test_the_line_says_where_the_sound_is_not_measured(self):
        self.assertEqual(self.seen["under"]["8:22"], self.said(
            "8:22", "recorded, its sound is not measured", meeting=True))

    def test_the_line_says_where_a_picture_lies_and_no_sound(self):
        self.assertEqual(self.seen["under"]["8:47"], self.said("8:47", "recorded without sound"))

    def test_the_line_says_where_nothing_was_recorded(self):
        self.assertEqual(self.seen["under"]["9:30"], self.said("9:30", "no recording"))

    def test_only_what_was_measured_is_called_quiet(self):
        """A file that nobody measured is low like a quiet one and has another word. A bar with two
        pairings has what each of them recorded."""
        self.assertEqual({time: words.partition(", ")[2].partition(", meeting")[0]
                          for time, words in self.seen["under"].items()}, WORDS)
        self.assertEqual(self.seen["studio"],
                         self.said("8:12", "recorded, its sound is not measured"))
        self.assertEqual(self.seen["desk"], [self.said("8:12", SPEECH), self.said("8:32", "quiet")])

    def test_without_a_pointer_the_line_says_what_the_chosen_moment_is(self):
        """And how one is chosen where none is, as long as there is a bar."""
        chosen = self.said("8:10", SPEECH, meeting=True)
        self.assertEqual((self.seen["nothing"], self.seen["away"]), (HOW, [HOW, chosen]))
        self.assertEqual(self.seen["empty"], "")
        self.assertEqual(self.seen["chosen"][0], chosen)
        self.assertEqual(self.seen["other"][0], self.said("9:30", "no recording"))

    def test_the_line_has_its_sentence_as_its_title_too(self):
        """Whatever it says: how a moment is chosen, what is under the pointer, what the chosen
        moment is, or nothing. A window that is wide and not high cuts a sentence that is wider
        than its room, and a pointer that rests on the line shows it whole."""
        self.assertEqual([text for text, _ in self.seen["titled"]], [
            HOW, self.said("9:30", "no recording"), self.said("8:10", SPEECH, meeting=True), ""])
        for text, title in self.seen["titled"]:
            self.assertEqual(title, text)

    def test_the_words_follow_the_time_for_a_screen_reader(self):
        """They are those of the chosen moment, wherever the pointer is."""
        for time, words in WORDS.items():
            with self.subTest(time=time):
                value, moment = self.seen["values"][time]
                self.assertEqual(value, moment.partition(", ")[2] + ", "
                                 + self.seen["under"][time].partition(", ")[2])
        self.assertEqual(self.seen["chosen"][1], self.seen["other"][1])
        self.assertEqual(self.seen["rest"], "No moment is chosen.")

    def test_the_hint_says_what_the_heights_mean(self):
        self.assertEqual(self.seen["hint"], "A high block is where somebody spoke or a video "
                         "played, a low one is the rest of what was recorded. A mark above is a "
                         "meeting.")

    def test_nothing_on_the_page_moves_while_the_pointer_does(self):
        """The line has one height, whatever it says."""
        self.assertEqual(self.seen["places"][0], self.seen["places"][1])
        self.assertEqual(self.seen["places"][0], self.seen["places"][2])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class InAWideWindow(OnTheBars, Sized):
    """Where the names stand beside the bars."""

    WINDOW = (1366, 768)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class OnANarrowScreen(OnTheBars, Sized):
    WINDOW = (500, 900)


if __name__ == "__main__":
    unittest.main()
