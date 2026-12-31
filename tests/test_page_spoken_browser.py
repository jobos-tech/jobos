"""The words beside the player follow the moment, in a headless Chrome.

The list of a transcript is longer than its place on the page. So it has to move to the turn that
is spoken at the chosen moment, whichever way leads to that moment: a click on a bar, a key, a
meeting of the list, a picture of the stretch, a place that the search found, an address, and the
recording that plays on. It moves by itself alone and leaves the page where it is, and it stays
where a person has scrolled it away from the spoken turn.

The page, its clock and its player are those of `tests/test_page_stretch_browser.py`: the browser
is on UTC, and the player goes by the clock of the page and shows nothing.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import json
import unittest

from jobos.server import transcribe
from tests.test_page_browser import chrome
from tests.test_page_stretch_browser import MINUTE, PIXEL, PLAYER, Watched, at

STEP = 10       # from one turn of the first meeting to the next, in seconds


def said(moment):
    """The text of the turn that is spoken at a moment of the first meeting."""
    return f"Turn {(moment - at('8:10')) // STEP}."


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Follows(Watched):
    """The laptop recorded from 8:00 to 9:00 and had two meetings. In the first one, from 8:10 to
    8:30, a turn begins every ten seconds. In the second one, from 8:40 to 8:55, one turn is higher
    than the list."""

    LONG = " ".join(["And so it went on."] * 200)

    STEPS = PLAYER + """
    const list = byId("turns");
    /* Whatever asks the browser to bring an element of the list into sight would move the page. */
    const brought = [];
    ["scrollIntoView", "scrollIntoViewIfNeeded"].forEach(function (name) {
      const real = Element.prototype[name];
      Element.prototype[name] = function (...given) {
        if (list.contains(this)) {
          brought.push(name);
        }
        return real.apply(this, given);
      };
    });
    /* The turn that is marked, where it lies in the list, and where the list and the page are. */
    function sight() {
      const box = list.getBoundingClientRect();
      const turn = list.querySelector("[aria-current]");
      const own = turn && turn.getBoundingClientRect();
      return {
        at: Number(words().at), turn: turn && turn.querySelector(".words").textContent.slice(0, 20),
        whole: turn && own.top >= box.top - 1 && own.bottom <= box.bottom + 1,
        above: turn && Math.round(own.top - box.top),
        below: turn && Math.round(box.bottom - own.bottom),
        top: Math.round(list.scrollTop), page: Math.round(scrollY), brought: brought.length
      };
    }
    function scroll(top) {
      list.scrollTop = top;
      return Math.round(list.scrollTop);
    }
    let waits = 0;
    const through = window.fetch;
    window.fetch = async function (address, more) {
      waits += 1;
      try {
        return await through(address, more);
      } finally {
        setTimeout(function () { waits -= 1; }, 100);
      }
    };
    /* Do something that leads to a moment, and say what is in sight once the page has every answer
       that it asked for. */
    async function led(act) {
      await after(act);
      await until("the answers of the server", function () { return !waits; });
      return sight();
    }
    /* The same, where somebody has scrolled the list to its other end before. */
    function leads(act) {
      scroll(list.scrollTop > list.scrollHeight / 2 ? 0 : list.scrollHeight);
      return led(act);
    }
    function goto(address) {
      return led(function () { location.hash = address; });
    }
    function press(time) {
      return function () {
        const one = bar(LAPTOP);
        click(one, place(one, at(time)));
      };
    }
    function on(time) {
      return "job=acme&view=timeline&client=" + WHO.laptop + "&at=" + at(time);
    }
    const by = seen.by = {};
    await begun();
    /* The page chooses a moment by itself first. An address that comes before that goes under. */
    await until("the words of the first moment", function () { return list.firstChild; });
    by.address = await goto(on("8:20"));
    seen.high = [list.clientHeight, list.scrollHeight];
    by["another address"] = await leads(function () { location.hash = on("8:11"); });
    by["a click on the bar"] = await leads(press("8:25"));
    bar(LAPTOP).focus({ preventScroll: true });
    by["a key of the bar"] = await leads(function () { key("ArrowLeft", { shiftKey: true }); });
    by["the same moment"] = await leads(function () { key("Enter"); });
    await led(press("8:20:30"));
    by["a picture"] = await leads(function () {
      listed()[0].click();
      document.querySelectorAll("#pictures button")[4].click();
    });
    by["the meeting"] = await leads(function () { listed()[0].click(); });
    by["the next meeting"] = await leads(function () { key("j"); });
    by["the one before"] = await leads(function () { key("k"); });

    /* From the search. Its answer comes from the transcripts that the server keeps. */
    await chosen("Search");
    const search = byId("view-search");
    search.querySelector("input[type=text]").value = "77";
    search.querySelector("button").click();
    await until("a place", function () { return search.querySelector(".place"); });
    by["the search"] = await led(function () { search.querySelector(".place").click(); });

    /* The recording plays on, and the list is out of the window. */
    await goto("job=acme&view=tasks");
    await goto(on("8:12"));
    scrollTo(0, 0);
    seen.below = list.getBoundingClientRect().top > innerHeight;
    byId("play").click();
    await plays(function () { }, 5);
    scrollTo(0, 0);
    seen.plays = [sight()];
    for (let count = 0; count < 24; count += 1) {
      await plays(function () { }, 5);
      seen.plays.push(sight());
    }

    /* Somebody scrolls away, reads on there, and comes back. */
    seen.away = [scroll(3000)];
    for (let count = 0; count < 4; count += 1) {
      await plays(function () { }, 10);
      seen.away.push(sight());
    }
    const spoken = list.querySelector("[aria-current]");
    /* Scroll so that the edge of the list cuts so many pixels off the end of a turn. */
    function cut(turn, pixels) {
      list.scrollTop += turn.getBoundingClientRect().bottom -
        list.getBoundingClientRect().bottom - pixels;
    }
    cut(spoken, 10);
    seen.back = [sight()];
    await plays(function () { }, 10);
    seen.back.push(sight());

    /* A turn that the edge of the list cuts is clicked: in the file that plays, and in another. */
    seen.clicked = [];
    for (const [time, pixels] of [["8:14:30", 12], ["8:22:30", 15]]) {
      const turn = Array.from(list.querySelectorAll(".turn"))[(at(time) - at("8:10")) / /*STEP*/];
      cut(turn, pixels);
      const before = Math.round(list.scrollTop);
      turn.focus({ preventScroll: true });
      await plays(function () { turn.click(); }, 3);
      seen.clicked.push([before, sight()]);
    }
    /* With the keyboard's place on a turn that is out of sight. */
    scroll(0);
    await plays(function () { document.activeElement.click(); }, 3);
    seen.clicked.push([null, sight()]);

    /* A turn that is higher than the list, in which somebody scrolls on. */
    seen.high.push(await goto(on("8:42:30")));
    byId("play").click();
    await plays(function () { }, 2);
    seen.within = [scroll(list.scrollTop + 300)];
    await plays(function () { }, 20);
    seen.within.push(sight());
    await plays(function () { }, 80);
    seen.within.push(sight());

    /* Before the first turn, and from there into it. */
    await goto(on("8:20"));
    seen.first = [await leads(function () { location.hash = on("8:10"); })];
    await goto("job=acme&view=tasks");
    seen.first.push(await goto(on("8:40")));
    byId("play").click();
    await plays(function () { }, 80);
    seen.first.push(sight());
    /* And where somebody scrolls on before the first turn is spoken. */
    await goto(on("8:40:30"));
    byId("play").click();
    await plays(function () { }, 2);
    seen.early = [scroll(1000)];
    await plays(function () { }, 40);
    seen.early.push(sight());

    /* A stretch is watched. Somebody scrolls away and stops it. */
    await open(null, "laptop", "8:12", "8:20");
    await plays(watch, 100);
    seen.watched = [sight()];
    await plays(press("8:18"), 5);
    seen.watched.push(sight());
    seen.watched.push(scroll(0));
    await pictured(watch);
    seen.watched.push(sight());
    """

    @classmethod
    def records(cls):
        super().records()
        cls.store.set_meetings("acme", cls.who["laptop"], at("8:40"), [
            {"start": at("8:40"), "end": at("8:55"), "sound": "1" * 64}])
        first, second = [meeting for meeting in cls.store.meetings("acme")
                         if meeting["client"] == cls.who["laptop"]]
        cls.store.mark_meeting("acme", second["id"], "ready")
        cls.talked(first, [(moment, f"Turn {number}.") for number, moment in enumerate(
            range(at("8:10"), at("8:30"), STEP))])
        cls.talked(second, [
            (at("8:41"), "Good morning."), (at("8:42"), cls.LONG),
            *((moment, "It is over.") for moment in range(at("8:44"), at("8:50"), 5))])

    @classmethod
    def talked(cls, meeting, turns):
        """Write the transcript of a meeting, whose first turn begins a second after its moment."""
        transcribe.kept(cls.root, "acme", meeting["id"])[0].write_text(json.dumps({
            "input": meeting["sound"], "turns": [
                {"start": moment + (0.5 if number else 1.5), "end": moment + 3, "side": "them",
                 "text": text} for number, (moment, text) in enumerate(turns)]}), encoding="utf-8")

    @classmethod
    def given(cls):
        return {**super().given(), "STEP": STEP}

    def test_every_way_to_a_moment_brings_its_turn_into_sight(self):
        """Whatever a person had in sight before. A click on the bar chooses a moment within the
        minute that its pixel shows, and the key goes on from there."""
        window, words = self.seen["high"][:2]
        self.assertGreater(words, 5 * window, "the list is longer than its place")
        for way, moment, within in (
                ("address", "8:20", 0), ("another address", "8:11", 0),
                ("a click on the bar", "8:25", PIXEL), ("a key of the bar", "8:15", PIXEL),
                ("the same moment", "8:15", PIXEL), ("a picture", "8:25", 0),
                ("the search", "8:22:50", 0)):
            with self.subTest(way=way):
                seen = self.seen["by"][way]
                self.assertAlmostEqual(seen["at"], at(moment), delta=within)
                self.assertEqual((seen["turn"], seen["whole"]), (said(seen["at"]), True))
                self.assertAlmostEqual(seen["above"], seen["below"], delta=2,
                                       msg="with what was said before it and after it")

    def test_a_meeting_is_shown_from_its_beginning(self):
        """The call of the first one began before anybody had spoken. The computer told of none in
        the second one, so that begins with its first word."""
        for way, turn in (("the meeting", None), ("the next meeting", "Good morning."),
                          ("the one before", None)):
            with self.subTest(way=way):
                seen = self.seen["by"][way]
                self.assertEqual((seen["turn"], seen["top"]), (turn, 0))

    def test_the_list_goes_on_with_the_recording_and_the_page_stays(self):
        """Also where the list is out of the window."""
        self.assertTrue(self.seen["below"], "the list is below the window")
        turns = [seen["turn"] for seen in self.seen["plays"]]
        self.assertGreater(len(set(turns)), 10)
        self.assertEqual({seen["whole"] for seen in self.seen["plays"]}, {True})
        self.assertEqual({seen["page"] for seen in self.seen["plays"]}, {0})
        tops = [seen["top"] for seen in self.seen["plays"]]
        self.assertGreater(tops[-1], tops[0])
        self.assertLess(len(set(tops)), 5, "it does not move with every turn")
        self.assertEqual(self.seen["watched"][-1]["brought"], 0)

    def test_the_list_stays_where_a_person_has_scrolled_away(self):
        """And goes on again once he has the spoken turn in sight."""
        away, *then = self.seen["away"]
        self.assertGreater(len({seen["turn"] for seen in then}), 3)
        for seen in then:
            self.assertEqual((seen["top"], seen["whole"]), (away, False))
        before, after = self.seen["back"]
        self.assertEqual((before["whole"], after["whole"]), (False, True))
        self.assertNotEqual(before["turn"], after["turn"])

    def test_the_list_does_not_move_under_a_click(self):
        for (before, seen), moment in zip(self.seen["clicked"], ("8:14:30", "8:22:30")):
            with self.subTest(moment=moment):
                self.assertEqual((seen["turn"], seen["top"]), (said(at(moment)), before))

    def test_a_turn_that_is_chosen_with_a_key_comes_back_into_sight(self):
        _, seen = self.seen["clicked"][2]
        self.assertEqual((seen["turn"], seen["whole"]), (said(at("8:22:30")), True))

    def test_a_turn_that_is_higher_than_the_list_begins_at_its_top(self):
        """It stays where a person scrolls on in it, while it is spoken."""
        high = self.seen["high"][2]
        self.assertEqual((high["turn"], high["above"]), (self.LONG[:20], 0))
        self.assertLess(high["below"], 0)
        scrolled, during, after = self.seen["within"]
        self.assertEqual((during["turn"], during["top"]), (self.LONG[:20], scrolled))
        self.assertEqual((after["turn"], after["whole"]), ("It is over.", True))

    def test_a_moment_before_the_first_turn_leads_to_the_beginning(self):
        chosen, opened, spoken = self.seen["first"]
        for seen in (chosen, opened):
            self.assertEqual((seen["turn"], seen["top"]), (None, 0))
        self.assertEqual((spoken["turn"], spoken["whole"]), ("Good morning.", True))
        scrolled, seen = self.seen["early"]
        self.assertEqual((seen["turn"], seen["top"]), ("Good morning.", scrolled))

    def test_the_list_goes_with_a_stretch_that_is_watched_and_stays_when_that_is_stopped(self):
        """Who stops it to read on has the list where he has scrolled it."""
        watched, chosen, away, stopped = self.seen["watched"]
        self.assertEqual((watched["whole"], chosen["whole"]), (True, True))
        self.assertEqual(chosen["turn"], said(chosen["at"]))
        self.assertGreater(chosen["at"], watched["at"] + 3 * MINUTE)
        self.assertEqual((stopped["turn"], stopped["top"]), (chosen["turn"], away))


if __name__ == "__main__":
    unittest.main()
