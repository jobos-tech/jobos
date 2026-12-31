"""A call on the page has the time that its computer told: in the list, on the bar, under the
pointer and in the panel of its stretch. A click on it chooses its beginning, and Watch plays from
there. In a headless Chrome.

The page, its clock and its player are those of `tests/test_page_stretch_browser.py`: the browser is
on UTC, and the player goes by the clock of the page and shows nothing.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import json
import unittest

from jobos.server import transcribe
from tests.test_page_browser import chrome
from tests.test_page_stretch_browser import PLAYER, Stretched, Watched, at

LAPTOP = 0      # the place of its bar

LIST = """
    /* What each meeting of the list says. */
    function times() {
      return listed().map(function (one) { return one.textContent; });
    }
"""


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class OfACall(Watched):
    """The laptop recorded from 8:00 to 9:00. It told of a call from 8:26:33 to 8:28:04, whose
    meeting has the recordings from 8:20 to 8:35, and of one from 8:46:20 to 8:52:40, whose meeting
    has those from 8:40 to 9:00. Somebody said something in the room before the first one."""

    STEPS = PLAYER + LIST + """
    function sees() {
      return Object.assign(watching(), {
        chosen: listed().map(function (one) { return one.getAttribute("aria-current"); }),
        turns: all("#turns .words")
      });
    }
    function points(moment) {
      const one = bar(LAPTOP);
      pointer(one, "pointermove", place(one, moment));
      return byId("under").textContent;
    }
    await begun();
    await until("the words of the first moment", function () { return byId("turns").firstChild; });
    seen.list = times();
    seen.bars = Array.from(bar(LAPTOP).querySelectorAll(".meeting")).map(function (one) {
      return [Number(one.getAttribute("x")), Number(one.getAttribute("width"))];
    });
    /* How wide a mark is in the window at the least: its edge does not shrink with the bar. */
    seen.edges = Array.from(bar(LAPTOP).querySelectorAll(".meeting")).map(function (one) {
      const style = getComputedStyle(one);
      return [style.stroke === style.fill, style.strokeWidth, style.vectorEffect];
    });
    seen.points = ["8:22", "8:26:33", "8:27:30", "8:33", "8:50"].map(function (time) {
      return points(at(time));
    });

    await after(function () { listed()[0].click(); });
    seen.clicked = sees();
    seen.watched = Object.assign(await plays(watch, 5), { played: reels.slice() });
    await over();
    seen.over = watching();

    /* A moment of the recordings before the call, and the line that was said there. */
    await opened("job=acme&view=timeline&client=" + WHO.laptop + "&at=" + at("8:22"));
    await sleep(500);
    seen.before = sees();
    await after(function () { document.querySelector("#turns .turn").click(); });
    seen.line = sees();

    /* Stretches beside the call, and one that reaches into it. */
    seen.beside = await drag(LAPTOP, "8:20", "8:26");
    seen.behind = await drag(LAPTOP, "8:29:30", "8:35");
    seen.into = await drag(LAPTOP, "8:20", "8:27:30");
    await after(function () { document.querySelector("#within button").click(); });
    seen.listens = sees();

    await after(function () { listed()[1].click(); });
    seen.second = sees();
    """

    @classmethod
    def records(cls):
        super().records()
        laptop = cls.who["laptop"]
        with cls.store.transaction() as db:
            for table in ("meetings", "calls"):
                db.execute(f"DELETE FROM {table} WHERE client = ?", (laptop,))
        cls.store.set_meetings("acme", laptop, at("8:00"), [
            {"start": at("8:20"), "end": at("8:35"), "sound": "0" * 64},
            {"start": at("8:40"), "end": at("9:00"), "sound": "1" * 64}])
        for since, ended in (("8:26:33", "8:28:04"), ("8:46:20", "8:52:40")):
            cls.store.calls.note(laptop, {"since": at(since), "ended": at(ended)})
        first, second = [meeting for meeting in cls.store.meetings("acme")
                         if meeting["client"] == laptop]
        cls.talked(first, ("8:22:10", "In the room."), ("8:26:51", "Good morning."),
                   ("8:27:58", "Goodbye."))
        cls.talked(second, ("8:46:30", "It is me again."))

    @classmethod
    def talked(cls, meeting, *turns):
        """The transcript of a meeting, with turns of two seconds."""
        cls.store.mark_meeting("acme", meeting["id"], "ready")
        kept = transcribe.kept(cls.root, "acme", meeting["id"])[0]
        kept.parent.mkdir(parents=True, exist_ok=True)
        kept.write_text(json.dumps({"input": meeting["sound"], "turns": [
            {"start": at(time) + 0.5, "end": at(time) + 2.5, "side": "them", "text": text}
            for time, text in turns]}), encoding="utf-8")

    def test_the_list_and_the_bar_have_the_time_of_the_call(self):
        first, second = [text for text in self.seen["list"] if "laptop" in text]
        self.assertTrue(first.startswith("20:26 to 20:28 2 min, laptop, "), first)
        self.assertTrue(second.startswith("20:46 to 20:53 6 min, laptop, "), second)
        self.assertEqual(self.seen["bars"], [[at("8:26:33") - self.FIRST, 91],
                                             [at("8:46:20") - self.FIRST, 380]])

    def test_a_call_of_a_minute_can_be_seen_on_the_bar_of_a_day(self):
        """There it is less than a pixel wide."""
        self.assertEqual(self.seen["edges"], [[True, "2px", "non-scaling-stroke"]] * 2)

    def test_a_click_on_it_chooses_its_beginning(self):
        seen = self.seen["clicked"]
        self.shows(seen, LAPTOP, "laptop", at("8:26:33"), at("8:28:04"), "2 minutes", "laptop")
        self.assertEqual(int(seen["words"]["at"]), at("8:26:33"))
        self.assertEqual(seen["chosen"][:2], ["true", None])
        self.assertEqual(seen["turns"], ["In the room.", "Good morning.", "Goodbye."])

    def test_the_line_over_its_stretch_says_what_the_list_says(self):
        """Its end is told by the nearest minute, and its length is the same number of minutes."""
        self.assertEqual(self.seen["clicked"]["line"], "laptop, 20:26 to 20:28, 2 minutes")
        self.assertEqual(self.seen["second"]["line"], "laptop, 20:46 to 20:53, 6 minutes")
        self.assertEqual(int(self.seen["second"]["words"]["at"]), at("8:46:20"))

    def test_watch_plays_from_there_to_the_end_of_the_call(self):
        seen = self.seen["watched"]
        self.assertEqual(seen["asked"][0], [self.who["laptop"], at("8:26:33")])
        start, first, *_ = seen["played"][0]
        self.assertEqual(start + first, at("8:26:33"))
        self.came(seen, at("8:26:38"))
        over = self.seen["over"]
        self.assertEqual(over["says"], "The stretch ends here.")
        self.came(over, at("8:28:04"))

    def test_a_moment_of_its_recordings_alone_is_in_no_meeting_and_has_its_words(self):
        """A line of the transcript can be of that time, and an address can lead to it."""
        before, at_call, during, behind, second = self.seen["points"]
        for said in (before, behind):
            self.assertNotIn("meeting", said)
        for said in (at_call, during):
            self.assertTrue(said.endswith(", meeting 20:26 to 20:28"), said)
        self.assertTrue(second.endswith(", meeting 20:46 to 20:53"), second)
        for name, moment in (("before", "8:22"), ("line", "8:22:10")):
            seen = self.seen[name]
            self.assertEqual(int(seen["words"]["at"]), at(moment))
            self.assertEqual((seen["turns"][0], seen["chosen"][0]), ("In the room.", "true"))

    def test_a_stretch_has_the_meetings_that_were_in_it(self):
        self.assertEqual(self.seen["beside"]["meetings"], [])
        self.assertEqual(self.seen["behind"]["meetings"], [])
        [one] = self.seen["into"]["meetings"]
        self.assertTrue(one.startswith("20:26 to 20:28 "), one)
        self.assertEqual(self.seen["listens"]["chosen"][0], "true")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class AroundMidnight(Stretched):
    """By the clock of the page it is midnight at 12:00. One meeting has recordings from 11:40 to
    12:05 and was over before midnight. One has recordings from 11:55 to 12:15 and began after it. A
    third was at 5:54, and the pictures of its computer begin at 6:00."""

    STEPS = LIST + """
    await begun();
    await sleep(500);
    await pressed("earlier");
    seen.evening = times();
    await after(function () { listed()[0].click(); });
    seen.chosen = stretch();
    await pressed("later");
    seen.morning = times();
    """

    @classmethod
    def records(cls):
        super().records()
        with cls.store.transaction() as db:
            for table in ("meetings", "calls"):
                db.execute(f"DELETE FROM {table}")
        for key, start, end, since, ended in (
                ("twin", "5:50", "6:10", "5:54", "5:56:30"),
                ("before", "11:40", "12:05", "11:46", "11:51:30"),
                ("studio", "11:55", "12:15", "12:02:10", "12:06:40")):
            cls.store.set_meetings("acme", cls.who[key], at(start), [
                {"start": at(start), "end": at(end), "sound": "0" * 64}])
            cls.store.calls.note(cls.who[key], {"since": at(since), "ended": at(ended)})

    def test_a_day_has_the_meetings_that_went_on_in_it(self):
        self.assertEqual([[text[:14] for text in self.seen[day]] for day in ("evening", "morning")],
                         [["17:54 to 17:57", "23:46 to 23:52"], ["00:02 to 00:07"]])

    def test_a_click_on_one_without_a_picture_chooses_no_moment_behind_it(self):
        self.assertEqual({word: int(self.seen["chosen"]["words"][word]) for word in
                          ("at", "from", "to")},
                         {"at": at("5:54"), "from": at("5:54"), "to": at("5:56:30")})


if __name__ == "__main__":
    unittest.main()
