"""What the server's page still shows of a time whose recordings are deleted while it is open, in a
headless Chrome: the picture of the chosen moment, the pictures of a stretch and what is played.

Whoever has just had something private deleted, with a command for example, looks at a page that
nobody has touched since. The pictures on it are in the browser's memory, and no other request of
the page needs them. The steps delete as the owner does, with `jobos.server.deletion`, and wait for
the question that the page asks every minute. What is still there must not be asked for again, so
each step counts the requests for pictures.

The page is driven as in `tests/test_page_stretch_browser.py`, with the same clocks and the same
player. Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import tempfile
import unittest
from unittest import mock

from jobos.server import deletion, meetings
from tests import front_day, test_text_api
from tests.test_page2_bars import DAY
from tests.test_page_browser import chrome
from tests.test_page_settings_browser import HOUR
from tests.test_page_stretch_browser import PLAYER, SIX, Watched, at

DELETED = ("The server answered: what was recorded at that time was deleted at a person's word on "
           "2026-03-14 at 00:30 ")
"""What stands under the bars at a moment that was deleted. The clock of the job follows."""


def delete(service, root, now, job="acme", **words):
    """Delete what was recorded for a job from one moment to another, as its owner does."""
    archive = service.archive
    deletions = deletion.Deletions(service.store, archive, meetings.Pass(service.store, archive),
                                   root, clock=lambda: now)
    # A deletion looks for pictures in the temporary directory, which here is the test's.
    with mock.patch.object(tempfile, "tempdir", str(root)):
        deletions.by_owner(job, {**words, "within": {"from": DAY, "to": DAY + 24 * HOUR}})


class TheQuestionOfEveryMinute(test_text_api.Asked):
    """Its answer names the newest deletion of the job, so that the page knows when something of
    what it shows can be gone."""

    def newest(self, job="acme", **asked):
        status, answer, *_ = self.ask(f"/v1/owner/jobs/{job}/tasks?state=open", **asked)
        self.assertEqual(status, 200)
        return answer.get("deleted", "not said")

    def test_the_page_is_told_and_a_program_is_not(self):
        self.store.add_job("globex")
        key = self.service.page.exchange(self.service.page.ticket())
        self.assertEqual(self.newest(token=key), "not said")
        found = []
        for job in ("acme", "acme", "globex"):
            delete(self.service, self.root, DAY + 9 * HOUR, job, **{"from": DAY, "to": DAY + 60})
            found.append(self.newest(token=key))
        first, second, same = found
        self.assertEqual((second > first, same, self.newest("globex", token=key) > second),
                         (True, second, True))
        self.assertEqual(self.newest(), "not said")


class Deletes(Watched):
    """It is half past twelve. The laptop recorded from 8:00 to 9:00 and the studio, with an earlier
    pairing, from 11:00 to 11:55."""

    BUDGET = 3_000_000

    BEGIN = Watched.BEGIN + """
    /* Have the owner delete what was recorded from one time of the 14th to another. */
    async function deletes(first, after) {
      const answer = await real.call(window, "/v1/owner/taken", {
        method: "POST", headers: { Authorization: "Bearer owner-token-for-tests" },
        body: JSON.stringify({ from: at(first), to: at(after) })
      });
      if (!answer.ok) {
        throw new Error("the deletion was refused: " + await answer.text());
      }
    }
    /* What the page asked for since the last call: how often what was recorded, and pictures by
       their moments. */
    function wanted() {
      const all = asked.splice(0);
      function of(name) {
        return all.filter(function (one) { return one[0] === name; });
      }
      return { ranges: of("timeline").length,
               frames: of("frame").map(function (one) { return Number(one[1].at); }) };
    }
    /* What the page shows of the chosen moment and of the stretch, and what it asked for. */
    function shown() {
      const picture = byId("picture");
      return Object.assign(stretch(), {
        picture: !picture.hidden && picture.src, player: !byId("player").hidden,
        plays: !byId("play").disabled,
        says: byId("trouble").textContent, watch: byId("watch").textContent,
        stands: Math.round(byId("turns").getBoundingClientRect().top),
        letter: document.body.textContent.includes("To the doctor")
      }, wanted());
    }
    /* Another time of the job is deleted, in which nothing was recorded. */
    function elsewhere() {
      return deletes("3:00", "3:01");
    }
    async function looks(address) {
      await opened("job=acme&view=timeline&" + address);
      await sleep(500);
      asked.length = 0;
    }
    """

    @classmethod
    def commanded(cls, handler, method, path, query):
        if path != "/v1/owner/taken":
            return super().commanded(handler, method, path, query)
        delete(cls.service, cls.root, cls.NOW, **handler._json())
        return 200, {}

    def gone(self, seen):
        """That no picture and no recording is on the screen, and why. Nothing is left to play."""
        self.assertEqual((seen["picture"], seen["player"], seen["plays"]), (False, False, False))
        self.assertTrue(seen["says"].startswith(DELETED), seen["says"])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Pictures(Deletes):
    """A stretch from 8:20 to 8:50, so each of its pictures is of the middle of a file, and the
    third of them is the chosen moment. A letter was in front then, whose title stands beside the
    picture and in the list of the applications."""

    @classmethod
    def records(cls):
        super().records()
        cls.store.front.take(cls.who["laptop"], front_day.files([
            (at(first), at(after), name.lower(), name, title) for first, after, name, title in (
                ("8:10", "8:24:30", "Notes", "The plan"),
                ("8:26", "8:34", "Letters", "To the doctor"),
                ("8:36", "8:50", "Notes", "The plan"))]))

    STEPS = SIX + """
    function images() {
      return Array.from(document.querySelectorAll("#pictures .place")).map(function (one) {
        return one.querySelector("img");
      });
    }
    /* Wait for the question of the minute. Says as well which of the small pictures are the same
       elements as before. */
    let had = [];
    async function passes() {
      await minute();
      await sleep(1000);
      const same = images().map(function (one, number) { return one && one === had[number]; });
      return Object.assign(shown(), { small: pictures().map(function (one) { return one[1]; }),
                                      same: same });
    }
    await begun();
    await sleep(500);
    await drag(LAPTOP, "8:20", "8:50");
    await filled();
    byId("applications").children[1].querySelector("summary").click();
    const third = document.querySelectorAll("#pictures button")[2];
    await after(function () { third.click(); });
    third.focus();
    had = images();
    seen.before = shown();
    seen.still = [await passes()];
    await elsewhere();
    seen.still.push(await passes());
    await deletes("8:26", "8:34");
    byId("turns").scrollIntoView();
    seen.reads = shown();
    seen.part = await passes();
    seen.rest = await passes();
    await deletes("8:21", "8:49");
    seen.all = await passes();
    seen.after = await passes();

    /* A stretch that somebody chooses where nothing is any more. */
    await drag(LAPTOP, "8:20", "8:50");
    await filled();
    had = images();
    asked.length = 0;
    seen.chosen = [await passes()];
    await elsewhere();
    seen.chosen.push(await passes());
    """

    def test_what_is_still_there_is_neither_touched_nor_asked_for(self):
        """Also where something else was deleted."""
        before = {key: value for key, value in self.seen["before"].items()
                  if key not in ("frames", "ranges")}
        self.assertTrue(before["picture"] and before["letter"])
        for still in self.seen["still"]:
            self.assertEqual({key: still[key] for key in before}, before)
            self.assertEqual((still["frames"], still["small"], still["same"]),
                             ([], [16] * 6, [True] * 6))

    def test_the_pictures_of_a_part_that_was_deleted_go_and_the_others_stay(self):
        """Each that goes is asked for once, and the server says why there is none. The title of the
        window goes too. The keyboard's place and the page stay where they are."""
        seen = self.seen["part"]
        self.gone(seen)
        self.assertFalse(seen["letter"])
        self.assertEqual(seen["small"], [16, "no longer kept", "no longer kept", 16, 16, 16])
        self.assertEqual(seen["same"], [True, None, None, True, True, True])
        second, third = at("8:27:30"), at("8:32:30")
        self.assertEqual(sorted(seen["frames"]), [second, third, third])
        self.shows(seen, 0, "laptop", at("8:20"), at("8:50"), "30 minutes", "laptop")
        self.assertEqual((seen["words"]["at"], seen["place"], seen["stands"]),
                         (str(third), self.seen["before"]["place"], self.seen["reads"]["stands"]))

    def test_nothing_is_asked_for_a_second_time(self):
        for name in ("rest", "after"):
            with self.subTest(name):
                self.assertEqual(self.seen[name]["frames"], [])
                self.gone(self.seen[name])
        self.assertEqual(self.seen["rest"]["small"], self.seen["part"]["small"])

    def test_a_stretch_of_which_nothing_is_left_is_taken_back(self):
        """The keyboard's place was in its panel, and goes to its bar."""
        seen = self.seen["all"]
        self.none(seen)
        self.gone(seen)
        self.assertEqual((seen["place"], seen["frames"]), ("bar", []))

    def test_one_that_is_chosen_where_nothing_is_stays(self):
        """A person can choose any time, and reads in the panel that nothing is there."""
        for seen in self.seen["chosen"]:
            self.assertEqual((seen["small"], seen["frames"]), (["no longer kept"] * 6, []))
            self.assertTrue(seen["panel"])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class OtherTimes(Deletes):
    """A day that is over, by the clock of the job, and a moment and a stretch that the last hours
    have left behind since they were chosen. Each stays when something else is deleted."""

    STEPS = SIX + """
    await begun();
    async function passes() {
      await minute();
      await sleep(1000);
      return Object.assign(shown(), { small: pictures().map(function (one) { return one[1]; }) });
    }
    await looks("day=2026-03-13&client=" + WHO.laptop + "&at=" + at("8:52"));
    seen.day = [await passes()];
    await elsewhere();
    seen.day.push(await passes());
    await deletes("8:51", "8:53");
    seen.day.push(await passes(), await passes());

    await looks("client=" + WHO.laptop + "&at=" + at("8:57"));
    now(/*NOW*/ + 9 * 3600);
    seen.left = [await passes()];
    await elsewhere();
    seen.left.push(await passes());
    await deletes("8:56", "8:58");
    seen.left.push(await passes(), await passes());

    /* The first picture of this stretch is of a file that began before it. */
    now(/*NOW*/);
    await looks("from=" + at("8:12") + "&to=" + at("8:42") + "&clients=" + WHO.laptop +
      "&client=" + WHO.laptop + "&at=" + at("8:14"));
    await filled();
    asked.length = 0;
    now(/*NOW*/ + 9 * 3600);
    seen.stretch = [await passes()];
    await elsewhere();
    seen.stretch.push(await passes());
    await deletes("8:11", "8:14");
    seen.stretch.push(await passes(), await passes());

    /* A recording that comes in between two questions of the page, is looked at and is deleted. */
    now(/*NOW*/);
    await looks("client=" + WHO.laptop + "&at=" + at("8:31"));
    await minute();
    await record("12:20", "12:25");
    const one = bar(LAPTOP);
    await after(function () { click(one, place(one, at("12:22"))); });
    asked.length = 0;
    seen.came = [shown()];
    await deletes("12:21", "12:24");
    seen.came.push(await passes(), await passes());

    /* A file can begin a few seconds after the moment whose picture it gives. */
    now(/*NOW*/);
    await looks("client=" + WHO.before + "&at=" + at("10:59:55"));
    seen.beside = [await passes(), await passes()];
    await deletes("11:01", "11:04");
    seen.beside.push(await passes(), await passes());
    """

    def test_the_picture_stays_until_its_time_is_deleted(self):
        for name, seen in self.seen.items():
            if name not in ("day", "left", "beside", "came"):
                continue
            *still, gone, rest = seen
            with self.subTest(name):
                for one in still:
                    self.assertTrue(one["picture"])
                    self.assertEqual((one["says"], one["frames"]), ("", []))
                self.assertEqual((gone["picture"], len(gone["frames"]), rest["frames"]),
                                 (False, 1, []))
                self.assertTrue(gone["says"])
        self.gone(self.seen["day"][2])
        self.gone(self.seen["left"][2])

    def test_a_day_that_is_over_is_asked_for_once_after_a_deletion(self):
        """And by no other minute."""
        self.assertEqual([one["ranges"] for one in self.seen["day"]], [0, 1, 1, 0])

    def test_a_stretch_that_was_left_behind_loses_what_was_deleted_and_no_more(self):
        *still, gone, rest = self.seen["stretch"]
        for one in still:
            self.assertTrue(one["picture"])
            self.assertEqual((one["small"], one["frames"]), ([16] * 6, []))
        self.gone(gone)
        self.assertEqual(gone["small"], ["no longer kept"] + [16] * 5)
        self.assertEqual((sorted(gone["frames"]), rest["frames"]),
                         ([at("8:14"), at("8:14:30")], []))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class WhereThereIsNothingToPlay(Deletes):
    """The button "Play from here" takes the recording from the same file as the picture."""

    STEPS = SIX + """
    await begun();
    async function chosen(time) {
      const one = bar(LAPTOP);
      click(one, place(one, at(time)));
      await sleep(1500);
      return shown();
    }
    /* What is chosen while the server has this for an answer. */
    async function answered(error, more) {
      const fetched = window.fetch;
      window.fetch = function (address, others) {
        return new URL(address, location.href).pathname.endsWith("/frame") ? Promise.resolve(
          new Response(JSON.stringify(Object.assign({ error: error, message: "it was so" }, more)),
            { status: 404 })) : fetched.call(window, address, others);
      };
      const found = await chosen("8:45");
      window.fetch = fetched;
      return found;
    }
    await looks("client=" + WHO.laptop + "&at=" + at("8:31"));
    seen.first = shown();
    await deletes("8:30", "8:32");
    await minute();
    await sleep(1000);
    seen.deleted = shown();
    seen.next = await chosen("8:40");
    seen.nothing = await chosen("9:40");
    seen.back = await chosen("8:40");
    seen.coming = await answered("no_picture", { coming: true });
    seen.slow = await answered("timeout");
    """

    def test_it_goes_gray_with_the_picture_and_comes_back_with_the_next_one(self):
        self.gone(self.seen["deleted"])
        for name in ("first", "next", "back"):
            with self.subTest(name):
                self.assertTrue(self.seen[name]["picture"])
                self.assertTrue(self.seen[name]["plays"])
        nothing = self.seen["nothing"]
        self.assertEqual((nothing["picture"], nothing["plays"]), (False, False), nothing["says"])

    def test_it_can_be_pressed_where_the_recording_can_still_come(self):
        for name in ("coming", "slow"):
            with self.subTest(name):
                seen = self.seen[name]
                self.assertEqual((seen["picture"], seen["plays"]), (False, True), seen["says"])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Films(Deletes):
    """A film of a time that is still there plays on. One whose file was deleted goes."""

    STEPS = PLAYER + """
    await begun();
    async function passes() {
      await minute();
      return Object.assign(shown(), { films: reels.length, runs: film.plays });
    }
    /* The time of the page runs on while the browser waits for the server, and by how much is
       chance. So what the steps need is waited for. */
    async function stretched(from, to, key) {
      await open(null, key, from, to);
      await until("the chosen stretch", function () { return !byId("stretch").hidden; });
    }
    /* The browser can still be reading the film when ten seconds of the page are over, which is as
       long as `until` waits. So this waits until the player has shown a second of it. */
    function played() {
      return plays(function () { byId("play").click(); }, 1);
    }
    /* A stretch is watched, and then another computer's recordings are deleted, and then the file
       that plays. */
    await stretched("11:00", "11:20", "before");
    await plays(watch, 2);
    asked.length = 0;
    seen.watched = [await passes()];
    await deletes("8:01", "8:04");
    seen.watched.push(await passes());
    await deletes("11:01", "11:04");
    seen.watched.push(await passes(), await passes());

    /* What plays from a moment, and what stands at its end. */
    await looks("client=" + WHO.before + "&at=" + at("11:11"));
    reels.length = 0;
    await played();
    await sleep(2000);
    asked.length = 0;
    seen.played = [await passes()];
    await deletes("11:11", "11:14");
    seen.played.push(await passes());
    await looks("client=" + WHO.laptop + "&at=" + at("8:59:50"));
    await played();
    await sleep(10000);
    await until("the end of the film", function () {
      return !film.plays && byId("trouble").textContent;
    });
    asked.length = 0;
    seen.ended = [shown(), await passes()];
    now(/*NOW*/ + 8.75 * 3600);     /* The last hours begin where that film ends. */
    seen.ended.push(await passes());
    await elsewhere();
    seen.ended.push(await passes());
    seen.begins = (await import("/page/timeline.js")).range().first;

    /* All of a stretch is deleted while it is watched, and the person reads further down. */
    now(/*NOW*/);
    await stretched("8:20", "8:40", "laptop");
    await plays(watch, 2);
    byId("turns").scrollIntoView();
    seen.reads = shown();
    await deletes("8:20", "8:40");
    seen.whole = [await passes(), await passes()];
    """

    def test_a_film_that_is_still_there_plays_on(self):
        first, second = self.seen["watched"][:2]
        for seen in (first, second):
            self.assertEqual((seen["player"], seen["runs"], seen["films"], seen["watch"],
                              seen["frames"]), (True, True, 1, "Stop", []))
        self.assertEqual(int(second["words"]["at"]) - int(first["words"]["at"]) > 50, True)
        seen = self.seen["played"][0]
        self.assertEqual((seen["player"], seen["runs"], seen["films"], seen["frames"]),
                         (True, True, 1, []))

    def test_one_whose_file_was_deleted_is_taken_away(self):
        """The stretch stays, because something of it is left."""
        gone, rest = self.seen["watched"][2:]
        for seen in (gone, rest, self.seen["played"][1]):
            self.gone(seen)
            self.assertEqual(seen["watch"], "Watch")
        self.assertEqual((gone["panel"], rest["frames"]), (True, []))

    def test_one_of_a_stretch_that_is_all_gone_goes_with_it_and_the_page_stays_where_it_is(self):
        gone, rest = self.seen["whole"]
        for seen in (gone, rest):
            self.gone(seen)
            self.none(seen)
        self.assertEqual((gone["stands"], len(gone["frames"]), rest["frames"]),
                         (self.seen["reads"]["stands"], 1, []))

    def test_one_that_stands_at_its_end_stays_there(self):
        self.assertEqual(self.seen["begins"], at("9:00"))
        for number, seen in enumerate(self.seen["ended"]):
            with self.subTest(number=number):
                self.assertEqual((seen["player"], seen["says"], seen["frames"]),
                                 (True, "The recording ends here.", []))


if __name__ == "__main__":
    unittest.main()
