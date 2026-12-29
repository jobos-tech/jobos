"""The downloads of a job on the server's page, in a headless Chrome: the question that the page
puts before a file of a stretch is built, and the list of the downloads, where each says how it
stands and what is in it, and where it is saved, canceled or deleted.

The page is driven as in `tests/test_page_stretch_browser.py`, with the clocks of those tests: the
browser is on UTC, and midnight of the job is noon of the browser. The recordings are rows of the
records and no files, so where a picture can be cut the tests say themselves (`LEAD`), and nothing
is built here. Nor does the browser save anything: it would put a file into the folder of whoever
runs the tests. The steps take the click on a link to a file and fetch its address (`CLICKED`).

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import json
import re
import unittest

from jobos import ring
from jobos.server import building, page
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
ASKED = ("The file is asked for. How it stands is said under Downloads, at the end of this "
         "view.")
LASTS = ("A download is a copy: it is kept until you delete it here, also when the recording is "
         "deleted for its age. It goes when you delete a recording that it is made from.")
NONE = "No file was asked for yet. Choose a stretch above."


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
      return { lines: texts(byId("question"), "p:not(.controls):not(.trouble)"),
               buttons: texts(byId("question"), "button"),
               trouble: texts(byId("question"), ".trouble").filter(Boolean), place: here() };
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
    /* The list: of each line the stretch with its computer, how it stands, its buttons, what is in
       it, if that is open, and what went wrong. */
    function list() {
      return Array.from(byId("downloads").children).map(function (line) {
        return { which: texts(line, ".which").join(), stands: texts(line, ".stands").join(),
                 buttons: texts(line, "button"), more: texts(line, "summary"),
                 pieces: Array.from(line.querySelectorAll("li")).filter(function (one) {
                   return one.checkVisibility();
                 }).map(function (one) { return one.textContent; }),
                 saving: texts(line, ".saving").join(),
                 trouble: texts(line, ".trouble").filter(Boolean) };
      });
    }
    /* What stands under it. */
    function under() {
      return [byId("takes").textContent, byId("unlisted").textContent];
    }
    /* The button of a line, by its place in the list and by its words. */
    function control(line, label) {
      return Array.from(byId("downloads").children[line].querySelectorAll("button")).filter(
        function (one) { return one.textContent === label; })[0];
    }
    /* Where the keyboard's place is: the element's own name, or its words. */
    function here() {
      const place = document.activeElement;
      return place === document.body ? null : place.id || place.textContent;
    }
    /* How often the list was asked for since the last call. */
    function looks() {
      return asked.splice(0).filter(function (one) { return one[0] === "downloads"; }).length;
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
        """Write a download into the records, or how far one has come (`number`). Its files have
        their names in them. Where nothing else is said each is one piece, and nothing of the
        stretch is missing behind it."""
        for file in now.get("files", ()):
            kept = cls.root / "jobs" / now.get("job", "acme") / "downloads" / file["name"]
            kept.parent.mkdir(parents=True, exist_ok=True)
            kept.write_text(file["name"], encoding="utf-8")
        if "files" in now:
            now = {"pieces": [{"file": which, "second": 0, "moment": file["begins"], "gap": []}
                              for which, file in enumerate(now["files"], 1)],
                   **now, "files": [{"gap": [], **file} for file in now["files"]]}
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
    await press("Build it");
    await builds({ number: 1, state: "ready", bytes: 1000000, files: [
      { name: "1-1.mp4", bytes: 1000000, begins: /*CHANGE*/ - 603, ends: /*CHANGE*/ + 600 }],
      pieces: [{ file: 1, second: 0, moment: /*CHANGE*/ - 603, gap: [] },
               { file: 1, second: 603, moment: /*CHANGE*/, gap: [] }] });
    await sleep(2100);
    document.querySelector("#downloads summary").click();
    await sleep(100);
    seen.line = stretch().line;
    seen.list = list();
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

    def test_the_list_tells_the_two_hours_apart(self):
        """As the panel does."""
        before, after = (signed(offset) for offset in (BACK.before, BACK.after))
        (line,) = self.seen["list"]
        times = self.seen["line"].split(", ")[1]
        self.assertIn(before, times)
        self.assertIn(after, times)
        self.assertIn(f", {times}, laptop", line["which"])
        first, second, end = line["pieces"]
        self.assertTrue(first.startswith("0:00:00  ") and first.endswith(before), first)
        self.assertTrue(second.startswith("0:10:03  ") and second.endswith(after), second)
        self.assertTrue(end.startswith("0:20:03  ") and end.endswith(f"{after}, the end"), end)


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


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class List(Downloading):
    """The lines of downloads that stand in every way that there is, and of three jobs that have
    another one each: globex has none, and initech one that takes more than a gigabyte."""

    TIMES = ("8:10", "8:30", "11:50", "12:10", "8:09:57", "8:15", "8:20", "8:22:10", "8:26:40",
             "8:18", "8:19", "11:49:56", "12:00", "9:00", "10:15", "8:25", "8:28", "8:29")
    STEPS = """
    await begun();
    await sleep(1000);
    seen.list = list();
    seen.under = under();
    seen.last = byId("shown").lastElementChild.contains(byId("downloads"));
    document.querySelectorAll("#downloads summary").forEach(function (one) { one.click(); });
    await sleep(100);
    seen.open = list();
    await opened("job=acme&view=timeline&day=2026-03-12");
    seen.day = list();
    await job("globex");
    await sleep(500);
    seen.none = [list(), under()];
    await job("initech");
    await sleep(500);
    document.querySelector("#downloads summary").click();
    await sleep(100);
    seen.large = [list(), under()];
    seen.writes = {};
    /*TIMES*/.forEach(function (time) { seen.writes[time] = writes(at(time), ZONE); });
    """

    @classmethod
    def given(cls):
        return {"TIMES": cls.TIMES}

    @classmethod
    def records(cls):
        super().records()
        cls.store.add_job("initech")
        cls.settings.change("initech", cls.SET, "command")
        both = [cls.who["before"], cls.who["studio"]]
        cls.built(state="canceled")
        cls.built(state="failed", reason="ffmpeg took too long over a part of it")
        cls.built(state="ready", bytes=48_100_000, first=at("11:50"), last=at("12:10"),
                  clients=both, count=2, done=2,
                  files=[{"name": "3-1.mp4", "bytes": 48_100_000, "begins": at("11:49:56") + 0.3,
                          "ends": at("12:10")}],
                  pieces=[{"file": 1, "second": 0.0, "moment": at("11:49:56") + 0.3, "gap": []},
                          {"file": 1, "second": 303.9, "moment": at("12:00"), "gap": []}])
        cls.built(state="ready", bytes=214_000_000, files=[
            {"name": "4-1.mp4", "bytes": 100_000_000, "begins": at("8:09:57"), "ends": at("8:20")},
            {"name": "4-2.mp4", "bytes": 90_000_000, "begins": at("8:22:10"), "ends": at("8:25")},
            {"name": "4-3.mp4", "bytes": 24_000_000, "begins": at("8:26:40"), "ends": at("8:28"),
             "gap": [{"from": at("8:28"), "to": at("8:29"), "why": "sound"},
                     {"from": at("8:29"), "to": at("8:30"), "why": "not_kept"}]}],
            pieces=[{"file": 1, "second": 0, "moment": at("8:09:57"), "gap": []},
                    {"file": 1, "second": 303.04, "moment": at("8:15"), "gap": []},
                    {"file": 2, "second": 0, "moment": at("8:22:10"), "gap": [
                        {"from": at("8:18"), "to": at("8:19"), "why": "sound"},
                        {"from": at("8:19"), "to": at("8:22:10"), "why": "nothing"}]},
                    {"file": 3, "second": 0, "moment": at("8:26:40"), "gap": [
                        {"from": at("8:25"), "to": at("8:26:40"), "why": "deleted"}]}])
        cls.built(state="running", done=2, count=12, bytes=900_000_000)
        cls.built(bytes=300_000_000)
        cls.built(job="initech", state="ready", bytes=1_460_000_000, first=at("9:00"),
                  last=at("12:10"), clients=["c_7"], files=[
                      {"name": "7-1.mp4", "bytes": 1_460_000_000, "begins": at("9:00"),
                       "ends": at("12:10")}],
                  pieces=[{"file": 1, "second": 0, "moment": at("9:00"), "gap": []},
                          {"file": 1, "second": 4500.2, "moment": at("10:15"), "gap": []}])

    def time(self, of, form="time"):
        return self.seen["writes"][of][form]

    def stretch(self, first="8:10", last="8:30"):
        return " to ".join(self.time(one, "minute") for one in (first, last))

    def test_each_download_says_its_stretch_its_computer_and_how_it_stands(self):
        """The newest first. A stretch over midnight has the day of its beginning."""
        self.assertEqual([one["which"] for one in self.seen["list"]], [
            *[f"Friday, March 13, {self.stretch()}, laptop"] * 3,
            f"Friday, March 13, {self.stretch('11:50', '12:10')}, studio",
            *[f"Friday, March 13, {self.stretch()}, laptop"] * 2])
        forms = f"{self.time('8:22:10')} and at {self.time('8:26:40')}"
        self.assertEqual([one["stands"] for one in self.seen["list"]], [
            "waits", "is being built, 2 of 12",
            f"214.0 MB in 3 files, because the picture changed its form at {forms}", "48.1 MB",
            "failed: ffmpeg took too long over a part of it", "canceled"])

    def test_the_list_stands_at_the_end_whatever_range_is_shown(self):
        self.assertTrue(self.seen["last"])
        self.assertEqual([one["stands"] for one in self.seen["day"]],
                         [one["stands"] for one in self.seen["list"]])

    def test_a_download_has_the_buttons_for_how_it_stands(self):
        self.assertEqual([one["buttons"] for one in self.seen["list"]],
                         [["Cancel"]] * 2 + [
                             ["Save file 1", "Save file 2", "Save file 3", "Delete"],
                             ["Save", "Delete"]] + [["Delete"]] * 2)

    def test_what_is_in_it_names_the_moment_of_each_piece_and_what_is_missing(self):
        """For a download that is ready, and only once somebody opens it. The last line of a file is
        its end, with what of the stretch is missing behind it."""
        self.assertEqual([one["more"] for one in self.seen["list"]],
                         [[], [], ["What is in it"], ["What is in it"], [], []])
        self.assertEqual({tuple(one["pieces"]) for one in self.seen["list"]}, {()})
        time = self.time
        self.assertEqual(self.seen["open"][3]["pieces"],
                         [f"0:00:00  {time('11:49:56')}", f"0:05:03  {time('12:00')}",
                          f"0:15:03  {time('12:10')}, the end"])
        self.assertEqual(self.seen["open"][2]["pieces"], [
            "File 1", f"0:00:00  {time('8:09:57')}", f"0:05:03  {time('8:15')}",
            f"0:10:03  {time('8:20')}, the end",
            "File 2", f"0:00:00  {time('8:22:10')}, not in it: {time('8:18')} to {time('8:19')}, "
                      f"where there is sound and no picture, not in it: {time('8:19')} to "
                      f"{time('8:22:10')}, where there is no recording",
            f"0:02:50  {time('8:25')}, the end",
            "File 3", f"0:00:00  {time('8:26:40')}, not in it: {time('8:25')} to "
                      f"{time('8:26:40')}, whose recording was deleted by a person",
            f"0:01:20  {time('8:28')}, the end, not in it: {time('8:28')} to {time('8:29')}, where "
            f"there is sound and no picture, not in it: {time('8:29')} to {time('8:30')}, whose "
            "picture is no longer kept"])

    def test_the_downloads_of_all_jobs_take_the_room_together(self):
        self.assertEqual(self.seen["under"], [f"2.9 GB of 10 GB. {LASTS}", ""])
        (line,), under = self.seen["large"]
        self.assertEqual((line["stands"], line["which"]),
                         ("1.5 GB", f"Friday, March 13, {self.stretch('9:00', '12:10')}, c_7"))
        self.assertEqual(line["pieces"],
                         [f"0:00:00  {self.time('9:00')}", f"1:15:00  {self.time('10:15')}",
                          f"3:10:00  {self.time('12:10')}, the end"])
        self.assertEqual(under, self.seen["under"])

    def test_a_job_without_a_download_says_one_sentence(self):
        self.assertEqual(self.seen["none"], [[], [NONE, ""]])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class ListOfWhoReadsOnly(Downloading):
    """A page that only reads shows the list without a button."""

    READ_ONLY = True
    STEPS = """
    await begun();
    await sleep(500);
    seen.list = list();
    seen.under = under();
    await job("globex");
    await sleep(500);
    seen.none = under();
    """

    @classmethod
    def records(cls):
        super().records()
        cls.built(state="canceled")
        cls.built(state="ready", bytes=48_100_000, files=[
            {"name": "2-1.mp4", "bytes": 48_100_000, "begins": at("8:10"), "ends": at("8:30")}],
            pieces=[{"file": 1, "second": 0, "moment": at("8:10"), "gap": []}])
        cls.built(state="running", done=1, count=2)

    def test_the_list_has_no_button_and_says_nothing_of_what_cannot_be_done_here(self):
        self.assertEqual([one["buttons"] for one in self.seen["list"]], [[]] * 3)
        self.assertEqual([one["stands"] for one in self.seen["list"]],
                         ["is being built, 1 of 2", "48.1 MB", "canceled"])
        self.assertEqual(self.seen["list"][1]["more"], ["What is in it"])
        self.assertEqual((self.seen["under"], self.seen["none"]),
                         (["48.1 MB of 10 GB.", ""], ["No file was asked for yet.", ""]))


CLICKED = """
    /* The links to a file that were clicked, by the script or by the person: the address of each,
       and what its attribute `download` says. */
    const clicked = [];
    function clicks(link) {
      clicked.push([link.getAttribute("href"), link.getAttribute("download")]);
    }
    const follow = HTMLAnchorElement.prototype.click;
    HTMLAnchorElement.prototype.click = function () {
      (this.hasAttribute("download") ? clicks : follow.call.bind(follow))(this);
    };
    document.addEventListener("click", function (event) {
      if (event.target.tagName === "A" && event.target.hasAttribute("download")) {
        event.preventDefault();
        clicks(event.target);
      }
    });
"""


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Built(Downloading):
    """A download from the question to its end."""

    STEPS = CLICKED + """
    /* Whether a tab is in front, which a browser without a window always says. */
    let front = "visible";
    Object.defineProperty(document, "visibilityState", { get: function () { return front; } });
    await begun();
    await sleep(500);
    seen.before = [list(), under()];
    looks();
    await sleep(60000);
    seen.rests = looks();
    await asks(LAPTOP, "8:10", "8:30");
    await press("Build it");
    seen.asked = list();
    looks();
    await sleep(20000);
    seen.waits = looks();
    await builds({ number: 1, state: "running", done: 3 });
    await sleep(2100);
    seen.runs = list();
    front = "hidden";
    looks();
    await sleep(60000);
    seen.hidden = looks();
    front = "visible";
    await sleep(2100);
    seen.shown = looks();
    await builds({ number: 1, state: "ready", done: 5, bytes: 48100000, files: [
      { name: "1-1.mp4", bytes: 48100000, begins: at("8:09:57"), ends: at("8:30") }],
      pieces: [{ file: 1, second: 0, moment: at("8:09:57"), gap: [] }] });
    await sleep(2100);
    seen.ready = [list(), under()];
    looks();
    await sleep(60000);
    seen.done = looks();
    control(0, "Save").click();
    await sleep(600);
    seen.saved = clicked.length;
    /* The person looks at another view. */
    await chosen("Tasks");
    seen.kept = byId("downloads").childNodes.length;
    looks();
    await sleep(60000);
    seen.elsewhere = looks();
    await chosen("Timeline");
    await sleep(500);
    seen.back = [list().length, looks()];
    """

    def test_a_download_is_asked_for_built_and_saved(self):
        self.assertEqual(self.seen["before"], [[], [NONE, ""]])
        for name, says, buttons in (("asked", "waits", ["Cancel"]),
                                    ("runs", "is being built, 3 of 5", ["Cancel"])):
            (line,) = self.seen[name]
            with self.subTest(step=name):
                self.assertEqual((line["stands"], line["buttons"], line["more"]),
                                 (says, buttons, []))
        (line,), under = self.seen["ready"]
        self.assertEqual((line["stands"], line["buttons"], line["more"]),
                         ("48.1 MB", ["Save", "Delete"], ["What is in it"]))
        self.assertEqual(under, [f"48.1 MB of 10 GB. {LASTS}", ""])
        self.assertEqual(self.seen["saved"], 1)

    def test_the_list_is_asked_for_every_two_seconds_while_something_is_built(self):
        """And with the question of the minute otherwise."""
        self.assertEqual((self.seen["rests"], self.seen["done"]), (1, 1))
        self.assertAlmostEqual(self.seen["waits"], 10, delta=1)

    def test_the_list_is_asked_for_while_it_can_be_seen(self):
        """Not behind another tab, and not beside another view."""
        self.assertEqual((self.seen["hidden"], self.seen["shown"]), (0, 1))
        self.assertEqual((self.seen["kept"], self.seen["elsewhere"], self.seen["back"]),
                         (0, 0, [1, 1]))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class IntoSight(Downloading):
    """The timeline is chosen. What it shows is asked for beside the question of the minute, and
    either answer can come first, or none."""

    STEPS = """
    const answering = window.fetch;
    let slow = null;
    let refused = false;
    window.fetch = async function (address, more) {
      const name = String(address).split("?")[0].split("/").pop();
      if (name === "tasks") {
        await slow;
      }
      if (name === "timeline" && refused) {
        throw new TypeError("no answer");
      }
      return answering(address, more);
    };
    await begun();
    await sleep(500);
    await chosen("Tasks");
    let answered;
    slow = new Promise(function (done) { answered = done; });
    looks();
    await chosen("Timeline");
    await sleep(700);
    seen.drawn = [shows(byId("shown")), looks()];
    answered();
    await sleep(700);
    seen.answered = looks();

    await chosen("Tasks");
    refused = true;
    looks();
    await chosen("Timeline");
    await sleep(700);
    seen.refused = [shows(byId("shown")), looks()];
    refused = false;
    await sleep(60000);
    seen.after = [shows(byId("shown")), looks()];
    """

    def test_the_list_is_asked_for_once_when_the_minute_is_answered_last(self):
        self.assertEqual((self.seen["drawn"], self.seen["answered"]), ([True, 1], 0))

    def test_the_list_is_asked_for_once_there_is_something_to_show_above_it(self):
        self.assertEqual((self.seen["refused"], self.seen["after"]), ([False, 0], [True, 1]))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Joined(Downloading):
    """A download that is asked for elsewhere comes into the list, and goes from it again."""

    STEPS = """
    await begun();
    await sleep(500);
    const line = byId("downloads").firstChild;
    const says = line.querySelector("summary");
    says.click();
    says.focus();
    await builds({ first: at("8:20") });
    await sleep(60000);
    seen.list = list();
    seen.stays = [byId("downloads").lastChild === line, document.activeElement === says];
    byId("last").focus();
    await builds({ number: 2, state: "removing" });
    await sleep(2100);
    seen.gone = [list().length, document.activeElement.id];
    """

    @classmethod
    def records(cls):
        super().records()
        cls.built(state="ready", bytes=48_100_000, files=[
            {"name": "1-1.mp4", "bytes": 48_100_000, "begins": at("8:10"), "ends": at("8:30")}],
            pieces=[{"file": 1, "second": 0, "moment": at("8:10"), "gap": []}])

    def test_the_other_lines_stay_with_what_is_open_and_with_the_keyboards_place(self):
        self.assertEqual([(one["stands"], len(one["pieces"])) for one in self.seen["list"]],
                         [("waits", 0), ("48.1 MB", 2)])
        self.assertEqual(self.seen["stays"], [True, True])
        self.assertEqual(self.seen["gone"], [1, "last"])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Restarted(Downloading):
    """The server ends while the page shows the list, and another one on the same records takes its
    place. That one knows no key of the one before, and builds anew what was being built."""

    STEPS = """
    await begun();
    await sleep(500);
    if (seen.before) {
      seen.after = [list(), under()];
      return;
    }
    seen.before = [list(), under()];
    const answering = window.fetch;
    let tries = 0;
    window.fetch = function (address) {
      tries += String(address).endsWith("/downloads");
      return Promise.reject(new TypeError("no answer"));
    };
    await sleep(2100);
    seen.gone = [list(), under()];
    await sleep(50000);
    seen.tries = tries;
    window.fetch = answering;
    const answer = await real.call(window, "/v1/owner/restarted", {
      method: "POST", headers: { Authorization: "Bearer owner-token-for-tests" }, body: "{}" });
    const found = await answer.json();
    await sleep(60000);
    seen.out = [byId("said").textContent, list(), under()];
    await ticket("ticket=" + found.ticket + "&job=acme&view=timeline");
    """

    @classmethod
    def records(cls):
        super().records()
        cls.built(state="ready", bytes=48_100_000, files=[
            {"name": "1-1.mp4", "bytes": 48_100_000, "begins": at("8:10"), "ends": at("8:30")}],
            pieces=[{"file": 1, "second": 0, "moment": at("8:10"), "gap": []}])
        cls.built(state="running", done=3)

    @classmethod
    def commanded(cls, handler, method, path, query):
        if path == "/v1/owner/restarted":
            cls.built(2, state="waiting", done=0)
            cls.service.page = page.Access()
            return 200, {"ticket": cls.service.page.ticket()}
        return super().commanded(handler, method, path, query)

    def test_the_list_survives_a_restart_of_the_server(self):
        """While no server answers it stays as it was, and says why nothing new comes. It is not
        asked for every two seconds then, although something was being built."""
        self.assertEqual(self.seen["tries"], 1)
        before, under = self.seen["before"]
        self.assertEqual(([one["stands"] for one in before], under[1]),
                         (["is being built, 3 of 5", "48.1 MB"], ""))
        self.assertEqual(self.seen["gone"], [before, [under[0], UNREACHABLE]])
        said, *held = self.seen["out"]
        self.assertTrue(said.startswith("This browser is no longer signed in."), said)
        self.assertEqual(held, [[], ["", ""]])
        after, again = self.seen["after"]
        self.assertEqual(([one["stands"] for one in after], again),
                         (["waits", "48.1 MB"], under))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class TakenBack(Downloading):
    """Cancel and Delete."""

    STEPS = """
    function standing() {
      return list().map(function (one) { return [one.stands].concat(one.buttons, one.trouble); });
    }
    await begun();
    await sleep(500);
    seen.described = byId(control(0, "Cancel").getAttribute("aria-describedby")).textContent;
    lost = "before";
    control(0, "Cancel").focus();
    control(0, "Cancel").click();
    await sleep(600);
    seen.uncanceled = standing()[0];
    lost = null;
    posted.length = 0;
    control(0, "Cancel").click();
    await sleep(600);
    seen.canceled = [standing(), here(), posted.splice(0)];

    /* A press asks, and that goes by itself. The second half of a double click does nothing. */
    seen.asks = [];
    async function delete_(...pauses) {
      const button = control(0, "Delete");
      button.focus();
      for (const pause of pauses) {
        button.click();
        await sleep(pause);
        seen.asks.push([button.textContent, posted.length]);
      }
      return button;
    }
    const button = await delete_(100, 2800);
    await sleep(200);
    seen.asks.push([button.textContent, posted.length]);
    await delete_(100, 450);
    seen.held = ["keydown"].map(function (kind) {
      const event = new KeyboardEvent(kind, { key: "Enter", repeat: true, bubbles: true,
                                              cancelable: true });
      button.dispatchEvent(event);
      return event.defaultPrevented;
    });
    button.click();
    await sleep(600);
    seen.deleted = [standing(), here(), posted.splice(0)];

    /* What the server does not do, and what it did before its answer was lost. */
    lost = "before";
    control(0, "Delete").click();
    await sleep(600);
    control(0, "Delete?").click();
    await sleep(600);
    seen.lost = standing();
    lost = "after";
    control(0, "Delete").click();
    await sleep(600);
    control(0, "Delete?").click();
    await sleep(600);
    seen.done = [standing(), here()];
    lost = null;
    await builds({ number: 1, state: "ready", bytes: 48100000, files: [
      { name: "1-1.mp4", bytes: 48100000, begins: at("8:10"), ends: at("8:30") }] });
    control(1, "Cancel").focus();
    control(1, "Cancel").click();
    await sleep(600);
    seen.refused = [standing()[1], here()];
    """

    @classmethod
    def records(cls):
        super().records()
        cls.built()
        cls.built(state="failed", reason="the server's disk has no room left")
        cls.built(state="failed", reason="ffmpeg took too long over a part of it")
        cls.built(state="running", done=1)

    def test_a_download_that_waits_or_is_built_is_canceled_at_one_press(self):
        """The keyboard's place goes to the button that comes for it. What went wrong with an
        earlier press is not said any more."""
        self.assertEqual(self.seen["uncanceled"],
                         ["is being built, 1 of 5", "Cancel", UNREACHABLE])
        lines, place, sent = self.seen["canceled"]
        self.assertEqual((lines[0], place, sent),
                         (["canceled", "Delete"], "Delete", [["/4/cancel", {}]]))
        self.assertIn(", laptop", self.seen["described"])

    def test_delete_asks_on_the_button_itself(self):
        """For three seconds. A double click asks, and so does Enter that is held down."""
        self.assertEqual(self.seen["asks"], [["Delete?", 0], ["Delete?", 0], ["Delete", 0],
                                             ["Delete?", 0], ["Delete?", 0]])
        self.assertEqual(self.seen["held"], [True])

    def test_a_second_press_deletes_and_the_keyboards_place_goes_to_the_heading(self):
        lines, place, sent = self.seen["deleted"]
        self.assertEqual((len(lines), place, sent), (3, "downloads-head", [["/4/delete", {}]]))

    def test_the_list_tells_what_became_of_a_download_whose_answer_was_lost(self):
        self.assertEqual(self.seen["lost"][0],
                         ["failed: ffmpeg took too long over a part of it", "Delete", UNREACHABLE])
        lines, place = self.seen["done"]
        self.assertEqual(lines, [["failed: the server's disk has no room left", "Delete"],
                                 ["waits", "Cancel"]])

    def test_a_refusal_stands_with_its_download(self):
        """The list has the button by then that the server asks for."""
        self.assertEqual(self.seen["refused"], [
            ["48.1 MB", "Save", "Delete",
             "The server answered: download 1 is finished: delete it."], "Save"])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Saved(Downloading):
    """The files of a download that is ready. The first of the two downloads has two."""

    SAVES = "Your browser saves it. If it does not, get it by a link."
    LINK = "Save the file by this link. It is good once, and for a minute."

    STEPS = CLICKED + """
    /* What came of a press on a line whose buttons stand at the end of the window: what the line
       says and whether that is in sight, the links that were clicked, what the page asked for, and
       the keyboard's place. */
    async function pressing(line, label) {
      const item = byId("downloads").children[line];
      const button = label ? control(line, label)
        : item.querySelector(".saving a, .saving button");
      item.querySelector(".controls").scrollIntoView({ block: "end" });
      button.focus({ preventScroll: true });
      button.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true }));
      await sleep(600);
      const one = list()[line];
      return { says: one.saving, trouble: one.trouble, clicked: clicked.splice(0),
               posted: posted.splice(0), place: here(),
               sight: Array.from(item.querySelectorAll(".saving, .trouble")).filter(shows).map(
                 function (part) {
                   return part.getBoundingClientRect().bottom <= innerHeight + 0.5;
                 }) };
    }
    await begun();
    await sleep(500);
    seen.saves = await pressing(1, "Save");
    await sleep(59000);
    seen.says = [list()[1].saving];
    await sleep(500);
    seen.says.push(list()[1].saving);
    seen.second = await pressing(0, "Save file 2");
    await sleep(30000);
    seen.asks = await pressing(0);
    seen.tag = document.activeElement.tagName;
    seen.colors = [document.activeElement, document.activeElement.parentElement].map(
      function (one) { return getComputedStyle(one).color; });
    await sleep(58000);
    seen.link = await pressing(0);
    seen.stays = list()[0].saving;
    await sleep(1000);
    seen.gone = [list()[0].saving, here()];

    /* Each address has its file, once. */
    seen.got = [];
    for (const step of ["saves", "second", "link", "link"]) {
      const answer = await real.call(window, seen[step].clicked[0][0]);
      seen.got.push([answer.status, answer.ok ? await answer.text() : null]);
    }
    seen.kept = JSON.stringify([location.href, Object.assign({}, sessionStorage, localStorage)]);

    /* The person goes on while the pass for a link is on its way. */
    await pressing(0, "Save file 1");
    let answer = null;
    late.pass = new Promise(function (resolve) { answer = resolve; });
    byId("downloads").firstChild.querySelector(".saving button").click();
    await sleep(300);
    byId("last").focus();
    late = {};
    answer();
    await sleep(300);
    seen.elsewhere = [list()[0].saving, here()];
    await sleep(60000);
    seen.elsewhere.push(list()[0].saving, here());

    lost = "before";
    seen.lost = await pressing(1, "Save");
    lost = null;
    seen.answered = await pressing(1, "Save");
    await sleep(60000);
    await builds({ number: 1, state: "removing" });
    seen.refused = await pressing(1, "Save");
    """

    @classmethod
    def records(cls):
        super().records()
        files = [{"name": f"{name}.mp4", "bytes": 1_000_000, "begins": at("8:10"),
                  "ends": at("8:20")} for name in ("1-1", "2-1", "2-2")]
        cls.built(state="ready", files=files[:1])
        cls.built(state="ready", files=files[1:])

    def test_save_gets_a_pass_and_clicks_a_link_to_the_file(self):
        """One for each file. The link says that it leads to a file, so that a refusal does not
        take the page away."""
        for step, asked in (("saves", ["/1/pass", {"file": 1}]),
                            ("second", ["/2/pass", {"file": 2}])):
            with self.subTest(step=step):
                seen = self.seen[step]
                ((address, download),) = seen["clicked"]
                self.assertRegex(address, r"\A/v1/page/download/[\w-]{43}\Z")
                self.assertEqual((download, seen["posted"], seen["says"], seen["trouble"]),
                                 ("", [asked], self.SAVES, []))
        self.assertEqual(self.seen["saves"]["place"], "Save")

    def test_the_line_says_for_a_minute_that_the_browser_saves_the_file(self):
        self.assertEqual(self.seen["says"], [self.SAVES, ""])

    def test_a_link_takes_the_place_of_the_words_that_ask_for_it(self):
        """It has a pass of its own and the color of its sentence, stands there for as long as the
        pass is good, and nothing but a click of the person follows it."""
        seen = self.seen["asks"]
        self.assertEqual((seen["posted"], seen["clicked"], seen["says"]),
                         ([["/2/pass", {"file": 2}]], [], self.LINK))
        ((address, download),) = self.seen["link"]["clicked"]
        self.assertNotEqual(address, self.seen["second"]["clicked"][0][0])
        self.assertEqual((download, self.seen["link"]["posted"]), ("", []))
        self.assertEqual(self.seen["stays"], self.LINK)
        self.assertEqual(*self.seen["colors"])

    def test_the_keyboards_place_goes_with_the_words_and_the_link(self):
        """To the link from the words that ask for it, and from the link to the button for the same
        file. It stays where it is when it is elsewhere."""
        self.assertEqual((self.seen["tag"], self.seen["asks"]["place"]), ("A", "Save the file"))
        self.assertEqual(self.seen["gone"], ["", "Save file 2"])
        self.assertEqual(self.seen["elsewhere"], [self.LINK, "last", "", "last"])

    def test_the_address_has_the_file_once(self):
        self.assertEqual(self.seen["got"], [[200, "1-1.mp4"], [200, "2-2.mp4"], [200, "2-2.mp4"],
                                            [403, None]])

    def test_a_pass_stays_in_no_address_and_in_no_storage(self):
        for step in ("saves", "second", "link"):
            address = self.seen[step]["clicked"][0][0]
            self.assertNotIn(address.rpartition("/")[2], self.seen["kept"])

    def test_what_the_server_does_not_give_is_said_and_no_link_is_clicked(self):
        for step, says in (("lost", UNREACHABLE),
                           ("refused", "The server answered: acme has no download 1.")):
            with self.subTest(step=step):
                self.assertEqual((self.seen[step]["trouble"], self.seen[step]["clicked"],
                                  self.seen[step]["says"]), ([says], [], ""))
        seen = self.seen["answered"]
        self.assertEqual((seen["trouble"], len(seen["clicked"])), ([], 1), "the next press")

    def test_what_a_line_says_after_a_press_comes_into_sight(self):
        for step in ("saves", "asks", "lost"):
            self.assertEqual(self.seen[step]["sight"], [True], step)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class ListInSight(Downloading, Sized):
    """Where the parts of the list stand, with a name, a reason and a gap that no line holds."""

    WINDOW = (1366, 768)

    STEPS = LIES + CLICKED + """
    await begun();
    await sleep(500);
    document.querySelectorAll("#downloads summary").forEach(function (one) {
      if (shows(one)) {
        one.click();
      }
    });
    control(1, "Delete").click();
    await sleep(600);
    control(2, "Save file 1").dispatchEvent(new MouseEvent("click", { bubbles: true }));
    await sleep(600);
    lost = "before";
    control(1, "Delete?").click();
    await sleep(600);
    byId("downloads").scrollIntoView();
    const holder = byId("downloads").parentElement;
    seen.section = lies(holder);
    seen.fits = document.documentElement.scrollWidth <= innerWidth;
    seen.lines = Array.from(byId("downloads").children).map(function (line) {
      return { line: lies(line), parts: Array.from(
        line.querySelectorAll(".which, .stands, .controls button, .saving, summary, " +
          ".pieces li, .trouble")).filter(shows).map(
        function (one) { return [one.textContent.slice(0, 30), lies(one)]; }) };
    });
    seen.under = lies(byId("takes"));
    """

    @classmethod
    def records(cls):
        super().records()
        cls.paired("named", "The computer of the third room on the left " * 3, "00c000")
        cls.built(state="ready", bytes=214_000_000, clients=[cls.who["named"]], files=[
            {"name": "1-1.mp4", "bytes": 100_000_000, "begins": at("8:10"), "ends": at("8:20")},
            {"name": "1-2.mp4", "bytes": 114_000_000, "begins": at("8:22"), "ends": at("8:30")}],
            pieces=[{"file": 1, "second": 0, "moment": at("8:10"), "gap": []},
                    {"file": 2, "second": 0, "moment": at("8:22"), "gap": [
                        {"from": at("8:20"), "to": at("8:21"), "why": "sound"},
                        {"from": at("8:21"), "to": at("8:22"), "why": "deleted"}] * 3}])
        cls.built(state="failed", reason="this could not be built for a reason that is long " * 5)
        cls.built(state="running", done=1)

    def test_every_part_lies_in_its_line_whole_and_over_no_other_one(self):
        left, right, _, bottom = self.seen["section"]
        self.assertTrue(self.seen["fits"])
        reached = 0
        for line in self.seen["lines"]:
            begins, ends, top, end = line["line"]
            self.assertTrue(left - 0.5 <= begins < ends <= right + 0.5)
            self.assertGreaterEqual(top + 0.5, reached)
            reached = end
            self.assertGreaterEqual(len(line["parts"]), 3)
            for number, (name, (one, last, over, under)) in enumerate(line["parts"]):
                with self.subTest(part=name):
                    self.assertTrue(begins - 0.5 <= one < last <= ends + 0.5)
                    self.assertTrue(top - 0.5 <= over < under <= end + 0.5)
                    for other, (first, end_, above, below) in line["parts"][:number]:
                        self.assertTrue(end_ <= one + 0.5 or last <= first + 0.5
                                        or below <= over + 0.5 or under <= above + 0.5, other)
        self.assertGreaterEqual(self.seen["under"][2] + 0.5, reached)
        self.assertLessEqual(self.seen["under"][3], bottom + 0.5)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class ListInSightInAWideWindow(ListInSight):
    WINDOW = (1920, 1080)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class ListInSightOnANarrowScreen(ListInSight):
    WINDOW = (500, 900)


if __name__ == "__main__":
    unittest.main()
