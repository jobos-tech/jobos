"""The downloads of a job on the server's page, in a headless Chrome: the question that the page
puts before a file of a stretch is built.

The page is driven as in `tests/test_page_stretch_browser.py`, with the clocks of those tests: the
browser is on UTC, and midnight of the job is noon of the browser. The recordings are rows of the
records and no files, so where a picture can be cut the tests say themselves (`LEAD`), and nothing
is built here.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import json
import re
import unittest

from jobos import ring
from jobos.server import building
from jobos.server.refused import Refused
from tests.clock_case import signed
from tests.test_page2_sight import Sized
from tests.test_page_browser import chrome
from tests.test_page_clock_browser import BACK, MADE_UP
from tests.test_page_hours_browser import LIES
from tests.test_page_settings_browser import HOUR
from tests.test_page_stretch_browser import MINUTE, Stretched, Watched, at
from tests.test_page_tasks_browser import UNREACHABLE

FULL = ("The server answered: the downloads take 10.0 GB of the 10 GB that they may take, and this "
        "one needs up to 105.1 MB while it is built: delete one first.")
LONG = ("The server answered: a file holds 4 hours at the most, and this stretch is longer: choose "
        "a shorter one.")
NO_PICTURE = "The server answered: no picture was recorded for acme in that stretch."
NO_FFMPEG = ("The server answered: ffmpeg was not found on the server; a download is made with it.")
NO_CUT = ("the picture can be cut at 20:09:48 and at 20:10:15, and not nearer to 20:10:00: ask "
          "from one of the two")
ASKED = "The file is asked for."


class Downloading(Watched):
    """The last hours of three computers, as `Stretched` has them. The picture of a recording can be
    cut `LEAD` seconds before the first moment of a stretch, or where the recording begins."""

    BUDGET = 600_000
    LEAD = 2.7

    BEGIN = Stretched.BEGIN + """
    /* What the page asked of the downloads of a job, each as the end of the address and the body,
       and what becomes of the next answers: `before` the server has got the request the answer is
       lost, or `after` that. */
    const posted = [];
    let lost = null;
    const through = window.fetch;
    window.fetch = async function (address, more) {
      const which = String(address).split("/downloads")[1];
      if (which === undefined || !more || more.method !== "POST") {
        return through(address, more);
      }
      posted.push([which, JSON.parse(more.body)]);
      if (lost === "before") {
        throw new TypeError("no answer");
      }
      const answer = await through(address, more);
      if (lost === "after") {
        throw new TypeError("no answer");
      }
      return answer;
    };
    /* What was asked for since the last call, without the ends of the addresses. */
    function bodies() {
      return posted.splice(0).map(function (one) { return one[1]; });
    }
    /* Have the server know a download more, or have one that it knows go on. */
    async function builds(row) {
      const answer = await real.call(window, "/v1/owner/built", {
        method: "POST", headers: { Authorization: "Bearer owner-token-for-tests" },
        body: JSON.stringify(row)
      });
      if (!answer.ok) {
        throw new Error("the download was refused: " + await answer.text());
      }
    }
    function texts(within, selector) {
      return Array.from(within.querySelectorAll(selector)).filter(shows).map(function (one) {
        return one.textContent;
      });
    }
    /* The question in the panel: its sentences, its buttons, what went wrong, and where the
       keyboard's place is. */
    function question() {
      const place = document.activeElement;
      return { lines: texts(byId("question"), "p:not(.controls):not(.trouble)"),
               buttons: texts(byId("question"), "button"),
               trouble: texts(byId("question"), ".trouble").filter(Boolean),
               place: place === document.body ? null : place.id || place.textContent };
    }
    /* Press a button of the question. */
    async function press(label) {
      Array.from(byId("question").querySelectorAll("button")).filter(function (one) {
        return one.textContent === label;
      })[0].click();
      await sleep(700);
      return question();
    }
    /* Ask for a file of the stretch that is chosen. */
    async function download() {
      byId("download").click();
      await sleep(700);
      return question();
    }
    async function asks(number, from, to) {
      await drag(number, from, to);
      return download();
    }
    """

    @classmethod
    def records(cls):
        super().records()
        cls.instead(building, "cut", cls.cut_at)

    @classmethod
    def commanded(cls, handler, method, path, query):
        """The requests of `builds` in the steps too."""
        if path == "/v1/owner/built":
            cls.built(**handler._json())
            return 200, {}
        return super().commanded(handler, method, path, query)

    @classmethod
    def built(cls, number=None, **now):
        """Write a download into the records, or how far one has come (`number`)."""
        now = {name: json.dumps(value) if isinstance(value, list) else value
               for name, value in now.items()}
        with cls.store.transaction() as db:
            if number is not None:
                db.execute(f"UPDATE downloads SET {', '.join(f'{name} = ?' for name in now)} "
                           "WHERE number = ?", (*now.values(), number))
                return
            now = {"job": "acme", "clients": json.dumps([cls.who["laptop"]]), "first": at("8:10"),
                   "last": at("8:30"), "state": "waiting", "bytes": 0, "count": 5, "done": 0,
                   "asked_at": 0, **now}
            db.execute(f"INSERT INTO downloads ({', '.join(now)}) "
                       f"VALUES ({', '.join('?' * len(now))})", tuple(now.values()))

    @classmethod
    def cut_at(cls, archive, job, picture, first, ffmpeg):
        """In place of `building.cut`, which reads the file."""
        return max(first - cls.LEAD, picture["start"])

    def kept(self):
        """The downloads that the server was asked for, in the order of asking."""
        with self.store.transaction() as db:
            return [dict(row) for row in db.execute("SELECT * FROM downloads ORDER BY number")]


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Question(Downloading):
    """What the page says before a file is built, of stretches that hold all of what was recorded,
    and of some that do not."""

    TIMES = ("8:09:57", "8:30", "4:00", "4:05", "4:10", "4:15", "10:00", "10:10", "10:20", "10:30",
             "10:40", "10:45", "8:00", "8:10", "8:49:57", "9:00", "9:10", "8:05")
    STEPS = """
    await begun();
    await sleep(500);
    seen.before = [shows(byId("download")), question()];
    await drag(LAPTOP, "8:10", "8:30");
    seen.stands = [shows(byId("download")), question()];
    asked.length = 0;
    seen.whole = await download();
    seen.asked = asked.splice(0).map(function (one) { return one[0]; }).filter(function (kind) {
      return ["jobs", "downloads"].indexOf(kind) >= 0;
    });
    seen.sent = bodies();
    seen.sound = await asks(LAPTOP, "4:00", "4:15");
    seen.gone = await asks(STUDIO, "10:00", "10:45");
    seen.later = await asks(LAPTOP, "7:55", "8:10");
    seen.over = await asks(LAPTOP, "8:50", "9:10");
    await opened("job=acme&view=timeline&from=" + at("8:00:01") + "&to=" + at("8:05") +
      "&clients=" + WHO.laptop);
    seen.second = await download();
    seen.writes = {};
    /*TIMES*/.forEach(function (time) { seen.writes[time] = writes(at(time), ZONE).time; });
    """

    @classmethod
    def given(cls):
        return {"TIMES": cls.TIMES}

    @classmethod
    def records(cls):
        super().records()
        cls.filed("laptop", "4:00", "4:05")
        cls.filed("laptop", "4:05", "4:10", ring.AUDIO)
        cls.filed("laptop", "4:10", "4:15")
        cls.recorded("before", "10:00", "10:30")
        cls.recorded("before", "10:40", "10:45")
        for begins in (at("10:10"), at("10:15")):
            cls.store.mark_pruned(cls.store.segment(cls.who["before"],
                                                    ring.segment_name("v", begins)))
        lost = {cls.who["before"]: [at("10:30"), at("10:40")]}
        cls.instead(cls.store, "deletions",
                    lambda job=None: [{"removed": lost, "asked_at": at("12:00")}])

    def times(self, *of, behind=" -12:00"):
        return [self.seen["writes"][time] + behind for time in of]

    def begins(self, first, last, size, before=""):
        """The sentence on the beginning and the end of the file."""
        first, last = self.times(first, last)
        return (f"The file begins at {first}{before and f', {before} before the stretch, because '}"
                f"{before and 'the picture can be cut there,'} and ends at {last}. It takes up to "
                f"about {size} MB.")

    def missing(self, first, last, why):
        """The line for what is left out."""
        return f"Not in it: {' to '.join(self.times(first, last, behind=''))}, {why}."

    def test_the_question_says_where_the_file_begins_and_what_is_left_out(self):
        """Each end with its offset, and how long before the stretch the picture can be cut."""
        self.assertEqual(self.seen["whole"]["lines"],
                         [self.begins("8:09:57", "8:30", 18, "3 seconds")])
        self.assertEqual(self.seen["whole"]["buttons"], ["Build it", "Cancel"])
        self.assertEqual(self.seen["second"]["lines"], [self.begins("8:00", "8:05", 4, "1 second")])
        self.assertEqual(self.seen["sound"]["lines"], [
            self.begins("4:00", "4:15", 7),
            self.missing("4:05", "4:10", "where there is sound and no picture")])
        self.assertEqual(self.seen["gone"]["lines"], [
            self.begins("10:00", "10:45", 18),
            self.missing("10:10", "10:20", "whose picture is no longer kept"),
            self.missing("10:30", "10:40", "whose recording was deleted by a person")])

    def test_a_file_can_begin_after_the_stretch_and_end_before_it(self):
        self.assertEqual(self.seen["later"]["lines"][0], self.begins("8:00", "8:10", 7))
        self.assertEqual(self.seen["over"]["lines"], [
            self.begins("8:49:57", "9:00", 11, "3 seconds"),
            self.missing("9:00", "9:10", "where there is no recording")])

    def test_nothing_is_asked_before_somebody_presses_download(self):
        """The button stands in the panel, which is there with a stretch."""
        none = {"lines": [], "buttons": [], "trouble": []}
        for name, there in (("before", False), ("stands", True)):
            shown, question = self.seen[name]
            self.assertEqual((shown, {part: question[part] for part in none}), (there, none))

    def test_the_page_asks_whose_clock_it_is_and_then_what_the_file_would_hold(self):
        """And nothing is built by that."""
        self.assertEqual(self.seen["asked"], ["jobs", "downloads"])
        self.assertEqual(self.seen["sent"], [{"dry": True, "from": at("8:10"), "to": at("8:30"),
                                              "clients": [self.who["laptop"]]}])
        self.assertEqual(self.kept(), [])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Building(Downloading):
    """Build it, with answers that come and answers that are lost."""

    STEPS = """
    await begun();
    await sleep(500);
    await asks(LAPTOP, "8:10", "8:30");
    posted.length = 0;
    byId("question").querySelector("button").focus();
    lost = "after";
    seen.after = await press("Build it");
    lost = "before";
    seen.before = await press("Build it");
    lost = null;
    let answer = null;
    late.downloads = new Promise(function (resolve) { answer = resolve; });
    seen.awaited = await press("Build it");
    late = {};
    answer();
    await sleep(300);
    seen.built = question();
    seen.same = bodies();
    /* The same stretch once more, with small numbers for the digits and with a double click on the
       button. */
    crypto.getRandomValues = function (bytes) {
      return bytes.map(function (byte, number) { return number; });
    };
    await download();
    delete crypto.getRandomValues;
    const build = byId("question").querySelector("button");
    build.click();
    build.click();
    await sleep(700);
    seen.twice = bodies();
    /* The room goes to a file of another job while the question stands. */
    await asks(LAPTOP, "8:00", "9:00");
    await builds({ job: "globex", state: "ready", bytes: 9870000000 });
    seen.full = await press("Build it");
    await builds({ number: 3, bytes: 0 });
    seen.escaped = [(await press("Build it")).lines, stretch().panel];
    key("Escape");
    seen.escaped.push(stretch().panel);
    """

    def test_a_lost_answer_and_a_second_press_build_one_file(self):
        """The question stays with what the page says of it, and every press sends the same
        digits."""
        before = self.seen["after"]
        for name in ("after", "before"):
            seen = self.seen[name]
            with self.subTest(answer=f"lost {name} the server had the request"):
                self.assertEqual((seen["trouble"], seen["buttons"], seen["lines"]),
                                 ([UNREACHABLE], ["Build it", "Cancel"], before["lines"]))
        one, *others = self.seen["same"]
        self.assertEqual(others, [one, one])
        self.assertRegex(one["request"], re.compile(r"\A[0-9a-f]{32}\Z"))
        self.assertEqual({name: value for name, value in one.items() if name != "request"},
                         {"from": at("8:10"), "to": at("8:30"), "clients": [self.who["laptop"]]})
        self.assertEqual(self.kept()[0]["request"], one["request"])

    def test_what_went_wrong_is_not_said_while_the_page_asks_again(self):
        seen = self.seen["awaited"]
        self.assertEqual((seen["trouble"], seen["buttons"]), ([], ["Build it", "Cancel"]))

    def test_a_question_that_was_answered_gives_its_place_to_a_sentence(self):
        """The keyboard's place goes to the button that led to it, and Escape takes the stretch
        back again."""
        seen = self.seen["built"]
        self.assertEqual((seen["lines"], seen["buttons"], seen["trouble"], seen["place"]),
                         ([ASKED], [], [], "download"))
        self.assertEqual(self.seen["escaped"], [[ASKED], True, False])

    def test_another_question_about_the_same_stretch_has_digits_of_its_own(self):
        """A double click on its button sends them once."""
        dry, build = self.seen["twice"]
        self.assertTrue(dry["dry"])
        self.assertEqual(build["request"], "000102030405060708090a0b0c0d0e0f")
        self.assertEqual([row["request"] for row in self.kept()][:3],
                         [self.seen["same"][0]["request"], build["request"], None])

    def test_the_question_stays_with_the_sentence_of_a_server_that_has_no_room(self):
        seen = self.seen["full"]
        self.assertEqual((seen["trouble"], seen["buttons"]), ([FULL], ["Build it", "Cancel"]))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Refusals(Downloading):
    """Stretches of which the server builds no file, and a server that does not answer."""

    STEPS = """
    await begun();
    await sleep(500);
    seen.long = await asks(LAPTOP, "4:00", "8:30");
    key("Escape");
    seen.escaped = stretch().panel;
    seen.nothing = await asks(LAPTOP, "1:00", "1:10");
    seen.ffmpeg = await asks(STUDIO, "12:00", "12:10");
    seen.uncut = await asks(LAPTOP, "8:10", "8:30");
    byId("question").querySelector("button").focus();
    posted.length = 0;
    seen.begun = [await press(seen.uncut.buttons[0]), stretch(), bodies()];
    await asks(LAPTOP, "8:10", "8:30");
    seen.last = [await press(seen.uncut.buttons[1]), stretch().words.from];
    seen.alone = [(await asks(LAPTOP, "8:55", "9:00")).buttons];
    await opened("job=acme&view=timeline&from=" + at("8:50") + "&to=" + at("8:51") +
      "&clients=" + WHO.laptop);
    seen.alone.push((await download()).buttons);
    seen.writes = ["8:09:48", "8:10:15", "8:54:46", "8:49:45"].map(function (time) {
      return writes(at(time), ZONE).time;
    });
    lost = "before";
    seen.lost = await asks(LAPTOP, "8:00", "8:10");
    lost = null;
    hold = null;
    const real_fetch = window.fetch;
    window.fetch = function () { return Promise.reject(new TypeError("no answer")); };
    seen.jobs = await download();
    window.fetch = real_fetch;
    await drag(LAPTOP, "8:20", "8:30");
    seen.gone = question();
    seen.answered = await download();
    """

    @classmethod
    def cut_at(cls, archive, job, picture, first, ffmpeg):
        """The picture of the laptop has no key frame near 8:10, none from 8:49:45 to 8:51, and none
        after 8:54:46."""
        if picture["client"] == cls.who["studio"]:
            raise Refused(503, "no_ffmpeg", "ffmpeg was not found on the server; a download is "
                                            "made with it")
        if first == at("8:10"):
            raise Refused(409, "no_cut", NO_CUT, before=at("8:09:48"), after=at("8:10:15"))
        if first == at("8:50"):
            raise Refused(409, "no_cut", NO_CUT, before=at("8:49:45"), after=at("8:51"))
        if first == at("8:55"):
            raise Refused(409, "no_cut", NO_CUT, before=at("8:54:46"), after=None)
        return super().cut_at(archive, job, picture, first, ffmpeg)

    def test_the_servers_sentence_stands_in_place_of_the_question(self):
        for name, says in (("long", LONG), ("nothing", NO_PICTURE), ("ffmpeg", NO_FFMPEG),
                           ("lost", UNREACHABLE), ("jobs", UNREACHABLE)):
            seen = self.seen[name]
            with self.subTest(refusal=name):
                self.assertEqual((seen["lines"], seen["buttons"], seen["trouble"]),
                                 ([], [], [says]))

    def test_a_stretch_can_begin_where_the_picture_can_be_cut(self):
        """The server says where that is, to the second, and no other control of the page can choose
        a second. A moment at which the stretch has ended is not offered. The question for the
        stretch that begins there comes at once."""
        before, after, *only = self.seen["writes"]
        seen = self.seen["uncut"]
        self.assertEqual((seen["lines"], seen["trouble"], seen["buttons"]),
                         ([], [f"The server answered: {NO_CUT}."],
                          [f"Begin at {before}", f"Begin at {after}"]))
        self.assertEqual(self.seen["alone"], [[f"Begin at {one}"] for one in only])
        question, stretch, sent = self.seen["begun"]
        self.assertEqual((question["buttons"], question["place"]),
                         (["Build it", "Cancel"], "download"))
        self.assertEqual({name: stretch["words"][name] for name in ("from", "to", "clients")},
                         {"from": str(at("8:09:48")), "to": str(at("8:30")),
                          "clients": self.who["laptop"]})
        self.assertEqual([(one["from"], one["to"]) for one in sent], [(at("8:09:48"), at("8:30"))])
        question, begins = self.seen["last"]
        self.assertEqual((question["buttons"], begins),
                         (["Build it", "Cancel"], str(at("8:10:15"))))

    def test_a_refusal_goes_with_its_stretch(self):
        """And Escape takes that back, because the page asks nothing."""
        self.assertEqual((self.seen["gone"]["trouble"], self.seen["escaped"]), ([], False))

    def test_the_question_comes_with_the_next_answer(self):
        seen = self.seen["answered"]
        self.assertEqual((len(seen["lines"]), seen["buttons"], seen["trouble"]),
                         (1, ["Build it", "Cancel"], []))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Unasked(Downloading):
    """What takes a question back, and what does not."""

    STEPS = """
    await begun();
    await sleep(500);
    await asks(LAPTOP, "8:10", "8:30");
    byId("question").querySelector("button").focus();
    posted.length = 0;
    seen.canceled = [await press("Cancel"), stretch().panel, bodies()];

    /* The next minute draws the bars anew, because something was recorded. */
    await download();
    await record("09:00", "09:05");
    await minute();
    seen.stays = question();
    bar(LAPTOP).focus();
    key("Escape");
    seen.escaped = [question().lines, stretch().panel, document.activeElement === bar(LAPTOP)];
    seen.gone = {};
    for (const [name, act] of Object.entries({
      trimmed: function () { key("]"); },
      dragged: function () { return drag(LAPTOP, "8:20", "8:30"); },
      closed: function () { byId("close").click(); },
      day: function () { byId("later").click(); }
    })) {
      seen.gone[name] = [(await asks(LAPTOP, "8:10", "8:30")).buttons.length];
      await act();
      await sleep(500);
      seen.gone[name].push(question().lines.length);
    }
    await pressed("last");
    await asks(LAPTOP, "8:10", "8:30");
    await chosen("Tasks");
    await chosen("Timeline");
    seen.gone.view = [stretch().panel, byId("question").childNodes.length];
    await download();
    await job("globex");
    seen.gone.job = byId("question").childNodes.length;
    await job("acme");

    /* An answer comes when another stretch is chosen, when the question was taken back by Escape,
       when the view was left, and when a later question stands there: the one that says which clock
       the job has, or the plan. */
    seen.late = {};
    for (const kind of ["jobs", "downloads"]) {
      for (const [name, act] of Object.entries({
        dragged: function () { return drag(LAPTOP, "8:20", "8:30"); },
        escaped: function () { key("Escape"); },
        left: function () { return chosen("Tasks"); },
        again: async function () {
          await sleep(300);
          late = {};
          await download();
          seen.later = byId("question").querySelector("button");
        }
      })) {
        let answer = null;
        await drag(LAPTOP, "8:10", "8:30");
        posted.length = 0;
        late[kind] = new Promise(function (resolve) { answer = resolve; });
        byId("download").click();
        await sleep(300);
        seen.looks = question().lines;
        await act();
        late = {};
        answer();
        await sleep(500);
        if (name === "left") {
          await chosen("Timeline");
          await sleep(500);
        }
        seen.late[kind + " " + name] = name === "again"
          ? seen.later === byId("question").querySelector("button")
          : [byId("question").childNodes.length, posted.length];
      }
    }
    delete seen.later;
    """

    def test_cancel_takes_the_question_back_and_keeps_the_stretch(self):
        """The keyboard's place goes to the button that led to the question."""
        question, panel, sent = self.seen["canceled"]
        self.assertEqual(question, {"lines": [], "buttons": [], "trouble": [], "place": "download"})
        self.assertEqual((panel, sent, self.kept()), (True, [], []))

    def test_escape_takes_the_question_back_before_the_stretch(self):
        """The keyboard's place stays where it is outside of the question."""
        self.assertEqual(self.seen["escaped"], [[], True, True])

    def test_a_question_stays_when_the_bars_are_drawn_anew(self):
        self.assertEqual(self.seen["stays"]["buttons"], ["Build it", "Cancel"])

    def test_a_question_goes_with_its_stretch(self):
        gone = self.seen["gone"]
        for name in ("trimmed", "dragged", "closed", "day"):
            with self.subTest(by=name):
                self.assertEqual(gone[name], [2, 0])
        self.assertEqual(gone["view"], [True, 0], "the stretch comes back with the view")
        self.assertEqual(gone["job"], 0)

    def test_an_answer_that_comes_too_late_puts_no_question(self):
        """Where the page still asks for the clock, it does not ask what the file would hold."""
        self.assertEqual(self.seen["looks"], ["Looking."])
        self.assertEqual(self.seen["late"], {
            **{f"jobs {name}": [0, 0] for name in ("dragged", "escaped", "left")},
            **{f"downloads {name}": [0, 1] for name in ("dragged", "escaped", "left")},
            "jobs again": True, "downloads again": True})


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Key(Downloading):
    """The key `d`."""

    STEPS = """
    await begun();
    await sleep(500);
    bar(LAPTOP).focus();
    seen.none = [key("d"), posted.length];
    await drag(LAPTOP, "8:10", "8:30");
    bar(LAPTOP).focus();
    seen.others = [key("d", { ctrlKey: true }), key("d", { altKey: true }),
                   key("d", { metaKey: true }), key("D")];
    byId("from").focus();
    seen.others.push(key("d"));
    bar(LAPTOP).focus();
    await sleep(300);
    seen.unsent = posted.length;
    asked.length = 0;
    seen.taken = [key("d"), key("d", { repeat: true })];
    seen.place = question().place;
    await sleep(700);
    seen.question = question();
    seen.sent = [posted.length, asked.filter(function (one) { return one[0] === "jobs"; }).length];
    document.querySelector(".keys").open = true;
    seen.rows = texts(document.querySelector(".keys"), "tbody tr th");
    """

    def test_the_key_asks_as_the_button_does_and_only_once_while_it_is_held_down(self):
        """The keyboard's place goes to the button, behind which the question stands."""
        self.assertEqual((self.seen["taken"], self.seen["place"]), ([True, True], "download"))
        self.assertEqual((self.seen["question"]["buttons"], self.seen["sent"]),
                         (["Build it", "Cancel"], [1, 1]))
        self.assertIn("d", self.seen["rows"])

    def test_the_key_is_the_browsers_without_a_stretch_in_a_field_and_with_another_key(self):
        self.assertEqual(self.seen["none"], [False, 0])
        self.assertEqual((self.seen["others"], self.seen["unsent"]), ([False] * 5, 0))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class KeyOfWhoReadsOnly(Downloading):
    """A page that only reads has no button that would have a file built, and no key for it."""

    READ_ONLY = True
    STEPS = """
    await begun();
    await sleep(500);
    await drag(LAPTOP, "8:10", "8:30");
    bar(LAPTOP).focus();
    seen.taken = key("d");
    await sleep(700);
    seen.question = question();
    seen.shown = [shows(byId("watch")), byId("download") !== null];
    document.querySelector(".keys").open = true;
    seen.rows = texts(document.querySelector(".keys"), "tbody tr th");
    """

    def test_a_page_that_only_reads_has_neither_the_button_nor_the_key(self):
        """And its table of the keys does not name it."""
        self.assertEqual((self.seen["taken"], self.seen["shown"]), (False, [True, False]))
        self.assertEqual(self.seen["question"]["lines"], [])
        self.assertIn("w", self.seen["rows"])
        self.assertNotIn("d", self.seen["rows"])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class AnotherClock(Downloading):
    """The job gets another time zone while the page is open. The page learns of it when it asks
    before it puts the question."""

    STEPS = """
    await begun();
    await sleep(500);
    await drag(LAPTOP, "8:10", "8:30");
    seen.before = [byId("clock").textContent, stretch().line];
    await command({ zone: "UTC" });
    seen.asks = await download();
    await sleep(500);
    seen.question = question();
    seen.after = [byId("clock").textContent, stretch().line];
    seen.writes = [at("8:09:57"), at("8:30")].map(function (moment) {
      return writes(moment, "UTC").time;
    });
    posted.length = 0;
    await press("Build it");
    seen.sent = bodies();
    """

    def test_a_question_goes_by_the_clock_that_the_job_has_by_then(self):
        """The page is drawn anew by it, with the same stretch and the question in its panel."""
        self.assertNotEqual(self.seen["before"][0], self.seen["after"][0])
        self.assertNotEqual(self.seen["before"][1], self.seen["after"][1])
        first, last = self.seen["writes"]
        (line,) = self.seen["question"]["lines"]
        self.assertTrue(line.startswith(f"The file begins at {first} +00:00, 3 seconds before "),
                        line)
        self.assertIn(f"and ends at {last} +00:00.", line)
        (sent,) = self.seen["sent"]
        self.assertEqual((sent["from"], sent["to"]), (at("8:10"), at("8:30")))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class OverAChange(Downloading):
    """A stretch over the moment at which a made-up clock is put back by an hour."""

    STEPS = MADE_UP + """
    await begun();
    await sleep(500);
    made = function (moment) { return moment < /*CHANGE*/ ? /*BEFORE*/ : /*AFTER*/; };
    await opened("job=acme&view=tasks");
    await opened("job=acme&view=timeline&from=" + (/*CHANGE*/ - 600) + "&to=" + (/*CHANGE*/ + 600) +
      "&clients=" + WHO.laptop);
    seen.question = await download();
    seen.line = stretch().line;
    """

    @classmethod
    def records(cls):
        super().records()
        begins = BACK.change // 300 * 300 - 1800
        for start in range(begins, begins + 3600, 300):
            cls.store.record_segment(cls.who["laptop"], "acme", ring.segment_name("v", start), "v",
                                     start, 1000, "0" * 64, ended=start + 300)

    @classmethod
    def steps(cls):
        steps = super().steps()
        for name, value in (("AFTER", BACK.after), ("BEFORE", BACK.before),
                            ("CHANGE", BACK.change)):
            steps = steps.replace(f"/*{name}*/", str(value))
        return steps

    def test_each_end_has_the_offset_that_it_has_by_then(self):
        (line,) = self.seen["question"]["lines"]
        before, after = (signed(offset) for offset in (BACK.before, BACK.after))
        self.assertRegex(line, re.compile(
            rf"\AThe file begins at \S+( [AP]M)? {re.escape(before)}, 3 seconds before the "
            rf"stretch, because .*, and ends at \S+( [AP]M)? {re.escape(after)}\. It takes "))
        self.assertEqual(BACK.before - BACK.after, HOUR)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class QuestionInSight(Downloading, Sized):
    """Where the question stands, with three gaps, and with a refusal under it."""

    WINDOW = (1366, 768)

    STEPS = LIES + """
    function placed() {
      return { panel: lies(byId("stretch")), question: lies(byId("question")),
               parts: Array.from(byId("question").querySelectorAll("p, button")).filter(shows).map(
                 function (one) { return [one.textContent, lies(one)]; }),
               fits: document.documentElement.scrollWidth <= innerWidth,
               scroll: scrollY, high: document.documentElement.clientHeight,
               picture: [byId("picture").width, byId("picture").height] };
    }
    await begun();
    await opened("job=acme&view=timeline&day=2026-03-14");
    await drag(0, "12:00", "12:50");
    /* The six pictures of the stretch have come by then. */
    await sleep(2000);
    seen.without = placed().picture;
    await download();
    seen.asked = placed();
    window.dispatchEvent(new Event("resize"));
    seen.resized = placed().picture;
    lost = "before";
    await press("Build it");
    seen.refused = placed();
    lost = null;
    await press("Cancel");
    seen.canceled = placed().picture;
    """

    @classmethod
    def records(cls):
        super().records()
        for first, after in (("12:25", "12:30"), ("12:35", "12:40"), ("12:45", "12:50")):
            cls.recorded("studio", first, after)

    def test_the_question_stands_whole_in_the_panel_and_in_the_window(self):
        for name in ("asked", "refused"):
            seen = self.seen[name]
            left, right, top, bottom = seen["panel"]
            self.assertTrue(seen["fits"])
            self.assertEqual(len(seen["parts"]), 4 + 3 + (name == "refused"))
            for number, (words, (begins, ends, over, under)) in enumerate(seen["parts"]):
                with self.subTest(step=name, part=words):
                    self.assertTrue(left <= begins < ends <= right + 0.5)
                    self.assertTrue(top <= over < under <= bottom + 0.5)
            _, _, top, bottom = seen["question"]
            self.assertTrue(-0.5 <= top < bottom <= seen["high"] + 0.5,
                            f"{name}: the page moves to what a person has asked for")

    def test_the_picture_has_the_room_that_the_question_leaves_it(self):
        """At once, and not with the next change of the window."""
        self.assertEqual(self.seen["asked"]["picture"], self.seen["resized"])
        self.assertEqual(self.seen["canceled"], self.seen["without"])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class QuestionInSightInAWideWindow(QuestionInSight):
    WINDOW = (1920, 1080)

    def test_the_picture_has_the_room_that_the_question_leaves_it(self):
        super().test_the_picture_has_the_room_that_the_question_leaves_it()
        self.assertNotEqual(self.seen["asked"]["picture"], self.seen["without"])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class QuestionInSightOnANarrowScreen(QuestionInSight):
    WINDOW = (500, 900)

    STEPS = QuestionInSight.STEPS + """
    /* The person takes the question back and goes to the end of the page before the refusal
       comes. */
    await download();
    let answer = null;
    late.downloads = new Promise(function (resolve) { answer = resolve; });
    lost = "after";
    await press("Build it");
    key("Escape");
    scrollTo(0, document.documentElement.scrollHeight);
    await sleep(100);
    seen.left = [lies(byId("stretch"))[3], scrollY];
    late = {};
    answer();
    await sleep(500);
    seen.left.push(scrollY);
    lost = null;
    """

    def test_a_refusal_moves_the_page_for_nobody_who_took_the_question_back(self):
        panel, before, after = self.seen["left"]
        self.assertLess(panel, 0, "the panel is out of the window")
        self.assertEqual(after, before)

if __name__ == "__main__":
    unittest.main()
