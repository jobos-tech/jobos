"""What the server's page plays after a recording that has come to its end, where the computer
was paired anew at that moment, in a headless Chrome.

A computer that is paired anew goes on recording under its new pairing, and its bar on the page
shows what all of its pairings recorded. So the recording that follows can be another pairing's,
and the page asks for it by that pairing.

The server, the Chrome and the lines that drive the page are those of
`tests/test_page2_bars.py`. Nothing is played here. The server finds the file for a moment by its
own rule (`timeline.holding`) and answers with the times of that file and a few bytes that are
no recording, which the player is kept from reading. The lines of the test say where the player
stands and when it has come to its end.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import itertools
import unittest
from unittest import mock

from jobos import ring
from jobos.server import page, timeline
from tests.test_page2_bars import DAY, Driven, clock
from tests.test_page_browser import chrome

ENDS = "The recording ends here."
TOO_LONG = "The server took too long over this. Try it once more."

PLAYER = """
    /* A player that reads nothing and plays nothing. `given` counts the recordings that the page
       has put into it, and `place` is the second of the recording at which it stands. */
    const player = one("#player");
    let given = 0;
    let place = 0;
    Object.defineProperty(player, "src", {
      get: function () { return ""; },
      set: function () { given += 1; }
    });
    Object.defineProperty(player, "currentTime", {
      get: function () { return place; },
      set: function (seconds) { place = seconds; }
    });
    player.play = function () { return Promise.resolve(); };
    function shows() {
      return { address: location.hash.slice(1), asked: asked.slice(), place: place,
               trouble: one("#trouble").textContent, moment: one("#moment").textContent,
               marks: bars().filter(function (bar) { return bar.now !== null; }).map(
                 function (bar) { return [bar.name, bar.now]; }) };
    }
    /* What the page shows, and what it asked for, once `act` has brought another recording into
       the player, or a sentence that says why there is none. The player knows by then what its
       recording is. */
    async function played(act) {
      const before = given;
      asked.length = 0;
      act();
      await until("a recording to play, or why there is none", function () {
        return given > before || one("#trouble").textContent;
      });
      if (given > before) {
        player.dispatchEvent(new Event("loadedmetadata"));
      }
      return shows();
    }
    function ended() {
      player.dispatchEvent(new Event("ended"));
    }
    /* The player has come to that second of its recording. */
    function reached(seconds) {
      place = seconds;
      asked.length = 0;
      player.dispatchEvent(new Event("timeupdate"));
      return shows();
    }
    /* Open an address that names a moment, and play from there. */
    async function from(address) {
      await after(function () { location.hash = address; });
      return played(function () { one("#play").click(); });
    }
"""


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class PairedAnew(Driven):
    """Ten computers, each of which was paired anew: at the moment at which a file of the earlier
    pairing ended, or some seconds after it. The page opens with the moment that it chooses."""

    START = "job=acme&day=2026-03-14"

    # When the later pairing of a computer began to record, where the earlier one's file ended at
    # 08:05:04 and the page asks for what follows at that second or, for the first, at the next.
    LATER = {"laptop": "08:05:04", "desk": "08:05:07", "kiosk": "08:05:14", "tower": "08:05:15",
             "atlas": "08:06:04"}

    # What was said in the meetings of the laptop, by its pairing.
    HEARD = {"laptop": "The first call.", "laptop later": "The second call."}

    @classmethod
    def records(cls):
        cls.lengths, cls.slow = {}, set()
        for number, name in enumerate(cls.LATER):
            cls.paired(name, name, f"{number:02x}8080", end="leave")
            cls.paired(name + " later", name, f"{number:02x}4040")
            cls.filed(name, "08:00:01", "08:05:04", 0.4 if name == "laptop" else 0)
            cls.filed(name + " later", cls.LATER[name], "08:10:04")
        cls.filed("laptop later", "08:10:04", "08:15:03")
        cls.met("laptop", "07:54", "08:05:30", cls.HEARD["laptop"])
        cls.met("laptop later", "08:00", "08:20", cls.HEARD["laptop later"])

        # The earlier pairing's stretch goes on for some seconds after its last picture, as it does
        # where the sound of a period was written for longer.
        cls.paired("bench", "bench", "208080", end="leave")
        cls.paired("bench later", "bench", "204040")
        cls.filed("bench", "08:00:01", "08:05:04", -2.6)
        cls.filed("bench later", "08:05:06", "08:10:04")

        # The same, and of the later pairing the server has the sound alone until a minute later.
        cls.paired("lobby", "lobby", "508080", end="leave")
        cls.paired("lobby later", "lobby", "504040")
        cls.filed("lobby", "08:00:01", "08:05:04", -2.6)
        cls.filed("lobby later", "08:05:03", "08:06:04", track="a")
        cls.filed("lobby later", "08:06:04", "08:10:04")

        # Three pairings with short files, each within ten seconds after the one before.
        cls.paired("counter", "counter", "308080", end="leave")
        cls.paired("counter next", "counter", "30c0c0", end="leave")
        cls.paired("counter later", "counter", "304040")
        cls.filed("counter", "08:00:01", "08:05:01")
        cls.filed("counter", "08:05:01", "08:05:08")
        cls.filed("counter next", "08:05:09", "08:05:12")
        cls.filed("counter later", "08:05:14", "08:10:04")

        # The earlier pairing has one more file, and the server takes too long to give it.
        cls.paired("pantry", "pantry", "608080", end="leave")
        cls.paired("pantry later", "pantry", "604040")
        cls.filed("pantry", "08:00:01", "08:05:01")
        cls.filed("pantry", "08:05:01", "08:05:08")
        cls.filed("pantry later", "08:05:09", "08:10:04")
        cls.slow.add((cls.who["pantry"], DAY + clock("08:05:01")))

        # Two pairings that recorded at the same time, and a third that recorded a day later.
        cls.paired("studio", "studio", "408080", end="leave")
        cls.paired("studio next", "studio", "40c0c0", end="leave")
        cls.paired("studio later", "studio", "404040")
        cls.filed("studio", "08:00:01", "08:05:04")
        cls.filed("studio next", "08:02:00", "08:05:01")
        cls.filed("studio next", "08:05:01", "08:10:04")
        cls.filed("studio later", "08:00:01", "08:05:04", day=1)
        cls.filed("studio later", "08:05:04", "08:10:04", day=1)

        # A picture that has not come long after its sound does not come any more.
        cls.store.clock = itertools.count(2_000_000).__next__

    @classmethod
    def filed(cls, key, first, after, pictures=0, day=0, track="v"):
        """One file of a pairing, from the second `first` to the second `after`, which is the end
        that its client reports. The last picture in it ends `pictures` seconds after that, or
        before it where the number is negative. A file of sound is noted as measured, and
        silent."""
        begin, ended = (DAY + day * 86400 + clock(text) for text in (first, after))
        name = ring.segment_name(track, begin)
        cls.store.record_segment(cls.who[key], "acme", name, track, begin, 1000, "0" * 64,
                                 ended=ended)
        if track == ring.AUDIO:
            cls.store.note_sound(cls.who[key], "acme", name, begin, "0" * 64,
                                 {"far": 0, "near": 0, "seconds": ended - begin})
        cls.lengths[cls.who[key], begin] = ended - begin + pictures

    @classmethod
    def load(cls):
        def played(handler, job, query):
            """In place of `page.played`: the file that the server finds for the moment, by the
            length of its pictures. The first of the files that holds the moment is the one, as in
            `play.recording`."""
            at = int(query["at"][0])
            for segment in timeline.holding(cls.store, job, at, query["client"]):
                start = segment["start"]
                if (segment["client"], start) in cls.slow:
                    raise timeline.TimelineError("timeout", "that took too long")
                seconds = cls.lengths[segment["client"], start]
                if at - start < seconds:
                    return page.Answer("video/mp4", b"no recording", headers={
                        "X-JobOS-Start": str(start), "X-JobOS-End": f"{start + seconds:.3f}",
                        "X-JobOS-At": f"{max(0, at - start):.3f}"})
            raise timeline.TimelineError("no_picture", "the recording had stopped by that moment")
        with mock.patch.object(page, "played", played):
            super().load()

    STEPS = PLAYER + """
    function words() {
      return all("#turns .words").map(function (said) { return said.textContent; });
    }
    async function heard(said) {
      await until("the transcript that says: " + said, function () { return words()[0] === said; });
    }
    await until("the picture of the moment", function () { return !one("#picture").hidden; });
    seen.offered = [shows(), await played(function () { one("#play").click(); }), reached(place)];
    /* The transcript of the first meeting stays where both hold the moment. */
    await after(function () { location.hash = link("acme", 0, WHO.laptop, "07:55"); });
    seen["first of laptop"] = await from(link("acme", 0, WHO.laptop, "08:04:45"));
    seen.laptop = await played(ended);
    seen.moved = reached(2);
    await heard("The first call.");
    seen["turn of the first"] = await played(function () { one("#turns .turn").click(); });
    await played(ended);
    reached(40);
    await heard("The second call.");
    asked.length = 0;
    one("#turns .turn").click();
    seen["turn of the second"] = shows();
    seen["moved on"] = reached(place);
    seen.next = await played(ended);
    seen["next moved"] = reached(5);
    seen["next again"] = await played(function () { one("#play").click(); });

    for (const name of ["desk", "kiosk", "tower", "atlas", "bench", "lobby", "counter", "pantry",
                        "studio"]) {
      seen["first of " + name] = await from(link("acme", 0, WHO[name], "08:04:45"));
      seen[name] = await played(ended);
      if (name === "counter") {
        seen["counter next"] = await played(ended);
        seen["counter later"] = await played(ended);
      }
    }
    seen.names = bars().map(function (bar) { return [bar.name, bar.which]; });
    seen["first of another day"] = await from("job=acme&day=2026-03-14&client=" +
      WHO["studio later"] + "&at=" + (DAYS + 86400 + clock("08:04:45")));
    seen["another day"] = await played(ended);
    """.replace("DAYS", str(DAY))

    def asks(self, name, *keys, at):
        """Whether the page asked these pairings for the recording at that moment, one after the
        other, and for nothing else of the screen."""
        self.assertEqual(self.step(name)["asked"],
                         [("play", [self.who[key]], [at]) for key in keys])

    def goes_on(self, name, *keys, at, place=0):
        """Whether it asked these pairings, played what the last of them has from its second
        `place` on, which is the first where it follows another recording, and said nothing of an
        end."""
        self.asks(name, *keys, at=at)
        self.assertEqual((self.step(name)["trouble"], self.step(name)["place"]), ("", place))

    def test_each_computer_has_the_bars_that_the_tests_are_made_for(self):
        """And is played from a moment of its earlier pairing first."""
        self.assertEqual([name for name, _ in self.seen["names"]], [
            "atlas", "bench", "counter", "desk", "kiosk", "laptop", "lobby", "pantry", "studio",
            "studio", "tower"])
        self.assertEqual([which for name, which in self.seen["names"] if which],
                         [self.who["studio"], self.who["studio next"]])
        for name in sorted({name for name, _ in self.seen["names"]}):
            self.goes_on("first of " + name, name, at=clock("08:04:45"),
                         place=clock("08:04:45") - clock("08:00:01"))

    def test_a_moment_that_the_page_chose_is_in_the_address_once_it_is_played(self):
        """It is the last one with a picture of the computer that recorded last."""
        opened, plays, goes = self.seen["offered"]
        moment = DAY + clock("08:15:02")
        self.assertEqual(opened["address"], "job=acme&view=timeline&day=2026-03-14")
        self.assertEqual(opened["marks"], [["laptop", clock("08:15:02")]])
        self.assertEqual(len(plays["asked"]), 1)
        self.assertRegex(plays["asked"][0], rf"/play\?.*\bat={moment}\b")
        self.assertIn(f"&client={self.who['laptop later']}&at={moment}", goes["address"])

    def test_playing_goes_on_with_the_pairing_that_recorded_next(self):
        """In the second in which the file of the pairing before ended, three seconds after it, and
        ten, which is as far apart as the server lets two files of one recorder be."""
        self.goes_on("laptop", "laptop later", at=clock("08:05:05"))
        self.goes_on("desk", "desk later", at=clock("08:05:04"))
        self.goes_on("kiosk", "kiosk later", at=clock("08:05:04"))

    def test_where_the_next_one_begins_later_the_recording_ends(self):
        """Eleven seconds later, and a minute."""
        for name in ("tower", "atlas"):
            with self.subTest(computer=name):
                self.asks(name, name, at=clock("08:05:04"))
                self.assertEqual(self.step(name)["trouble"], ENDS)

    def test_a_stretch_that_is_longer_than_its_last_picture_does_not_end_the_playing(self):
        """The bar says that the pairing before still recorded, and only the server knows that it
        has no picture of that time. The pairing after it is asked then."""
        self.goes_on("bench", "bench", "bench later", at=clock("08:05:02"))

    def test_where_none_of_them_has_a_picture_the_recording_ends(self):
        self.asks("lobby", "lobby", "lobby later", at=clock("08:05:02"))
        self.assertEqual(self.step("lobby")["trouble"], ENDS)

    def test_what_keeps_the_next_recording_from_being_played_is_said(self):
        """No other pairing is asked then: the one that was asked has a recording that follows."""
        self.asks("pantry", "pantry", at=clock("08:05:01"))
        self.assertEqual(self.step("pantry")["trouble"], TOO_LONG)

    def test_the_earliest_of_several_that_follow_is_played_first(self):
        """First what is left of the pairing that was played, then the next pairing, which is not
        the one in force, and then that one."""
        self.goes_on("counter", "counter", at=clock("08:05:01"))
        self.goes_on("counter next", "counter next", at=clock("08:05:08"))
        self.goes_on("counter later", "counter later", at=clock("08:05:12"))

    def test_a_pairing_with_a_bar_of_its_own_is_played_within_that_bar(self):
        """The computer's other pairing recorded at that moment, and its bar is another one."""
        self.asks("studio", "studio", at=clock("08:05:04"))
        self.assertEqual(self.step("studio")["trouble"], ENDS)

    def test_a_recording_of_another_day_is_followed_by_its_own_pairings_next(self):
        """The page knows the stretches of the day that it shows, and this pairing has no bar on
        it."""
        self.goes_on("first of another day", "studio later", at=86400 + clock("08:04:45"),
                     place=clock("08:04:45") - clock("08:00:01"))
        self.goes_on("another day", "studio later", at=86400 + clock("08:05:04"))

    def test_the_moment_and_the_mark_on_the_bar_go_on_with_the_other_pairing(self):
        step = self.step("moved")
        self.assertEqual((step["client"], step["at"]),
                         (self.who["laptop later"], clock("08:05:06")))
        self.assertTrue(step["moment"].startswith("laptop, "))
        self.assertIn(":05:06", step["moment"])
        self.assertEqual(step["marks"], [["laptop", clock("08:05:06")]])
        self.assertEqual((step["asked"], step["trouble"]), ([], ""))

    def test_a_click_on_a_turn_goes_by_the_pairing_that_is_played_now(self):
        """A turn of the meeting before the new pairing is not in the recording that is in the
        player, and is asked for. One that the recording in the player holds needs no request."""
        self.goes_on("turn of the first", "laptop", at=clock("08:01"),
                     place=clock("08:01") - clock("08:00:01"))
        self.goes_on("turn of the second", at=None, place=clock("08:07") - clock("08:05:04"))
        self.assertEqual((self.step("moved on")["client"], self.step("moved on")["at"]),
                         (self.who["laptop later"], clock("08:07")))

    def test_the_pairing_that_is_played_now_is_the_one_that_goes_on(self):
        self.goes_on("next", "laptop later", at=clock("08:10:04"))
        self.assertEqual(self.step("next moved")["at"], clock("08:10:09"))
        self.goes_on("next again", "laptop later", at=clock("08:10:09"), place=5)


if __name__ == "__main__":
    unittest.main()
