"""What the server's page shows of a meeting that may still be going on, in a headless Chrome: the
list with the end so far, the words that are there, and how both grow while a person reads them.

The page and its clock are driven as in `tests/test_page_hours_browser.py`: the browser is on UTC,
and the job's clock is twelve hours behind it. The call of these tests begins at noon of the
browser, which is midnight of the job, so its day is the one that runs for the job.

Its recordings and their words come in while the page is open, through a request of the test's own.
It writes them as the server does when a file has arrived and was heard (`hearing.Heard`), so what
the page is given of them is the server's own answer.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import unittest

from jobos import ring
from jobos.server import engines
from tests.test_page2_bars import DAY
from tests.test_page_browser import chrome
from tests.test_page_hours_browser import Lately
from tests.test_page_settings_browser import HOUR
from tests.test_page_stretch_browser import PLAYER, Watched
from tests.test_page_tasks_browser import UNREACHABLE

P = ring.PERIOD
BEGAN = DAY + 12 * HOUR
SOUND = 299.2       # how many seconds of sound a recording has

GOES_ON = "The meeting may still be going on. These are its words up to {}."
MORE = "These are its words up to {}, and more of its sound waits to be made into words."
NO_WORDS = "No words of this meeting are there yet."
YET = ("The meeting may still be going on. Its sound was listened to up to {}, and later words "
       "come some minutes after they were said.")
LISTENED = "Its sound was listened to up to {}, and more of it waits to be made into words."
MADE = "{} to {}: this stretch is being made into words"
LOST = "{} to {}: this stretch could not be made into words: The recognizer ended."


def turn(start, text, side="them", end=None):
    return {"start": float(start), "end": float(start + 2 if end is None else end), "side": side,
            "text": text}


CALL = """
    /* Have the server's records say something else of the call, by a method of the test's class. */
    async function call(name, ...given) {
      const answer = await real.call(window, "/v1/owner/call", {
        method: "POST", headers: { Authorization: "Bearer owner-token-for-tests" },
        body: JSON.stringify({ name: name, given: given })
      });
      if (!answer.ok) {
        throw new Error("the call was refused: " + await answer.text());
      }
    }
    function buttons(selector) {
      return Array.from(document.querySelectorAll(selector)).map(function (button) {
        return [button.querySelector(".span").textContent,
                button.querySelector(".more").textContent];
      });
    }
    /* What the page says of the meetings, and of the words of the one that is open. */
    function told() {
      return {
        list: buttons("#meetings button"), panel: buttons("#within button"),
        stretch: byId("stretched").textContent, under: byId("under").textContent,
        heard: byId("heard").textContent, said: byId("said").textContent,
        lines: Array.from(byId("turns").children).map(function (one) { return one.textContent; })
      };
    }
    /* The page asks once a minute, and for the words once it has the list. */
    let waits = 0;
    const answers = window.fetch;
    window.fetch = async function (address, more) {
      waits += 1;
      try {
        return await answers(address, more);
      } finally {
        setTimeout(function () { waits -= 1; }, 100);
      }
    };
    async function later() {
      await sleep(60000);
      await until("the answers of the server", function () { return !waits; });
      return told();
    }
    /* Open the call, which is the last meeting of the list. */
    async function enter() {
      const listed = document.querySelectorAll.bind(document, "#meetings button");
      await until("the call", function () { return listed().length; });
      await after(function () { Array.from(listed()).pop().click(); });
      await until("the answers of the server", function () { return !waits; });
    }
    seen.writes = {};
    Object.entries(/*MOMENTS*/).forEach(function (one) {
      seen.writes[one[0]] = writes(one[1], ZONE);
    });
"""


class Call(Lately):
    """A computer that has recorded since 12:00, and a call on it since then. Its recordings have a
    little less sound than their five minutes, as those of a recorder can."""

    NOW = BEGAN + 21 * 60 + 30
    BUDGET = 900_000
    BEGIN = Lately.BEGIN + CALL

    lacks = None        # what recognition lacks on the server

    @classmethod
    def records(cls):
        super().records()
        cls.instead(engines, "choose", lambda settings: (None, cls.lacks))
        cls.files = []
        cls.began()

    @classmethod
    def began(cls):
        """What is there of the call when the page is opened."""

    @classmethod
    def commanded(cls, handler, method, path, query):
        if path == "/v1/owner/call":
            asked = handler._json()
            getattr(cls, asked["name"])(*asked["given"])
            return 200, {}
        return super().commanded(handler, method, path, query)

    @classmethod
    def given(cls):
        """The moments whose times the tests name."""
        return {"MOMENTS": {f"{BEGAN + second}": BEGAN + second
                            for second in [*range(-P, 6 * P, 5), 601]}}

    @classmethod
    def file(cls, number, seconds=SOUND):
        """The recording of the period `number` of the call arrives, the picture and the sound."""
        start, client = BEGAN + number * P, cls.who["laptop"]
        for track in "va":
            cls.store.record_segment(client, "acme", ring.segment_name(track, start), track, start,
                                     1000, "0" * 64, ended=start + P - 1)
        name = ring.segment_name("a", start)
        cls.store.note_sound(client, "acme", name, start, "0" * 64,
                             {"far": 900_000, "near": 60_000, "seconds": seconds})
        cls.files.append(cls.store.segment(client, name))

    @classmethod
    def found(cls, periods, open):
        """The server finds the call, which has so many periods by the records."""
        [cls.meeting] = [*cls.store.set_meetings("acme", cls.who["laptop"], BEGAN, [
            {"start": BEGAN, "end": BEGAN + periods * P, "sound": f"{periods:064}",
             "open": open}])["added"], getattr(cls, "meeting", None)][:1]

    @classmethod
    def say(cls, number, turns, seconds=SOUND):
        """A recording was heard, by a child that knew when somebody last asked for that."""
        asked = cls.store.meeting("acme", cls.meeting)["anew_at"]
        cls.store.heard.write({**cls.files[number], "anew_at": asked}, {
            "turns": turns, "seconds": seconds, "engine": "example", "model": "small",
            "language": "en"})

    @classmethod
    def fails(cls, number, times=2):
        for _ in range(times):
            cls.store.heard.failed(cls.files[number], "The recognizer ended.")

    @classmethod
    def begin(cls):
        cls.store.heard.begin(cls.store.heard.due())

    def minute(self, text):
        """A time of the browser's clock as the page writes it by the job's."""
        hours, minutes = map(int, text.split(":"))
        return self.seen["writes"][str(DAY + hours * HOUR + minutes * 60)]["minute"]

    def time(self, second):
        """The same for a second of the call, with its seconds."""
        return self.seen["writes"][str(BEGAN + second)]["time"]

    def spans(self, first, after, more=""):
        return f"{self.minute(first)} to {self.minute(after)}{more}"

    def line(self, second, text, side="them"):
        return f"{self.time(second)} {side} {text}"

    def call(self, name):
        """What the list says of the call."""
        return self.seen[name]["list"][-1]


LONG = [turn(10 * number, f"The words of turn {number}.", "me" if number % 3 == 0 else "them")
        for number in range(30)]
"""What was said in the first recording: more than the list of the transcript shows at once."""

BORDER = [turn(1, "They come later."),
          *(turn(10 * number, f"The words of turn {number}.") for number in range(1, 29)),
          turn(290, "And this goes on", end=300)]
"""What was said in the third one. The last turn is one with the first of the next recording."""

GROWN = [turn(0.4, "in the next one."), turn(20, "It does.", "me")]


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Grows(Call):
    """The second recording waits, because it failed once, and so does the fourth."""

    STEPS = """
    await begun();
    await enter();
    await sleep(5000);
    seen.first = told();
    seen.asked = asked.filter(function (one) { return one[0].indexOf("20260314") === 0; });

    /* A person reads the end, has marked some of it, and has the keyboard's place on a turn. */
    const list = byId("turns");
    /* Some browsers keep the place in a list by themselves, and not all of them. */
    list.style.overflowAnchor = "none";
    const old = Array.from(list.querySelectorAll(".turn"));
    const words = old.map(function (one) { return one.querySelector(".words").firstChild; });
    const reads = old[old.length - 2];
    list.scrollTop = 500;
    list.scrollTop = list.scrollHeight;
    reads.focus({ preventScroll: true });
    getSelection().setBaseAndExtent(words[words.length - 3], 4, words[words.length - 1], 8);
    scrollTo(0, 100);
    /* What must not change of all that, and where he reads. */
    function place() {
      const now = Array.from(list.querySelectorAll(".turn"));
      return {
        same: old.every(function (one) { return now.indexOf(one) >= 0; }),
        marked: getSelection().getRangeAt(0).toString(),
        focus: document.activeElement === reads,
        top: Math.round(reads.getBoundingClientRect().top - list.getBoundingClientRect().top),
        page: scrollY
      };
    }
    seen.places = [place(), list.scrollTop > 500, list.scrollTop];
    asked.length = 0;
    seen.same = await later();
    seen["asked at the same"] = asked.map(function (one) { return one[0]; });
    seen.places.push(place());

    await call("say", 3, /*GROWN*/);
    seen.grown = await later();
    seen.places.push(place());
    seen.behind = list.scrollTop;

    await call("say", 1, /*LATE*/);
    seen.filled = await later();
    seen.places.push(place());

    await call("file", 4);
    await call("found", 6, true);
    seen.goes = await later();
    /* The mark goes before the last recording was heard. */
    await call("found", 5, false);
    seen.waits = await later();
    await call("begin");
    seen.hears = await later();
    await call("say", 4, []);
    seen.over = await later();
    seen.places.push(place());

    /* What has grown on the page is what a page shows that is opened now. */
    function whole() {
      return [list.innerHTML.replace(/ aria-current="true"/, ""), byId("meetings").innerHTML,
              byId("heard").textContent];
    }
    seen.whole = [whole()];
    await chosen("Tasks");
    await chosen("Timeline");
    await enter();
    seen.whole.push(whole());
    seen.fresh = list.firstChild.firstChild !== old[0];
    """

    LATE = [turn(5, "What was missing."), turn(100, "It is there.", "me"), turn(200, "Good.")]

    @classmethod
    def began(cls):
        for number in range(4):
            cls.file(number)
        cls.found(5, True)
        cls.say(0, LONG)
        cls.fails(1, times=1)
        cls.say(2, BORDER)

    @classmethod
    def given(cls):
        return {**super().given(), "GROWN": GROWN, "LATE": cls.LATE}

    def test_an_open_meeting_is_said_to_be_so_far(self):
        """In the list, in the panel of its stretch and under the bars, with the end of the sound
        that is there. The end in the records lies ahead, and no place names it."""
        first = self.seen["first"]
        says = [self.spans("12:00", "12:20", " so far"),
                f"20 min, laptop, words up to {self.minute('12:15')}"]
        self.assertEqual((first["list"][-1], first["panel"]), (says, [says]))
        self.assertTrue(first["under"].endswith(f", meeting {says[0]}"), first["under"])
        self.assertTrue(first["stretch"].startswith(f"laptop, {self.spans('12:00', '12:20')}"),
                        first["stretch"])
        self.assertNotIn(self.minute("12:25"), str(first))

    def test_the_words_that_are_there_end_with_how_far_they_go(self):
        """A stretch that waits has its line in its place."""
        lines = self.seen["first"]["lines"]
        self.assertEqual(lines[:2], [self.line(0, "The words of turn 0.", "me"),
                                     self.line(10, "The words of turn 1.")])
        self.assertEqual(lines[30:], [
            MADE.format(self.minute("12:05"), self.minute("12:10")),
            self.line(601, "They come later."),
            *(self.line(600 + 10 * number, f"The words of turn {number}.")
              for number in range(1, 29)),
            self.line(890, "And this goes on"), GOES_ON.format(self.minute("12:15"))])
        self.assertEqual(self.seen["first"]["heard"], "")
        self.assertEqual([query for _, query in self.seen["asked"]], [{"open": "1"}])

    def test_the_minute_asks_for_the_words_too_and_leaves_alone_what_is_the_same(self):
        self.assertEqual(self.seen["same"], self.seen["first"])
        self.assertEqual(
            sorted(self.seen["asked at the same"]),
            sorted(["tasks", "clients", "timeline", "meetings", "downloads", self.meeting]))

    def test_new_turns_come_behind_the_old_ones(self):
        """And the words with which a turn goes on in the next recording behind those it had."""
        first, grown = self.seen["first"]["lines"], self.seen["grown"]["lines"]
        self.assertEqual(grown, [
            *first[:-2], self.line(890, "And this goes on in the next one."),
            self.line(920, "It does.", "me"), GOES_ON.format(self.minute("12:20"))])
        self.assertEqual(self.call("grown")[1],
                         f"20 min, laptop, words up to {self.minute('12:20')}")

    def test_the_readers_place_his_marked_text_and_his_focus_stay(self):
        """Also where words come in above what he reads."""
        before, scrolled, top, *after = self.seen["places"]
        self.assertTrue(scrolled, "the list is longer than its window")
        self.assertEqual(before["marked"][:17] + before["marked"][-8:],
                         "words of turn 27." + "And this")
        self.assertTrue(before["same"] and before["focus"] and before["page"])
        for place in after:
            self.assertEqual(place, before)
        self.assertEqual((len(after), self.seen["behind"]), (4, top))

    def test_a_stretch_that_waited_gives_way_to_its_words(self):
        grown, filled = self.seen["grown"]["lines"], self.seen["filled"]["lines"]
        self.assertEqual(filled, [
            *grown[:30], self.line(305, "What was missing."), self.line(400, "It is there.", "me"),
            self.line(500, "Good."), *grown[31:]])
        self.assertEqual(self.call("filled")[1],
                         f"20 min, laptop, words up to {self.minute('12:20')}")

    def test_the_end_goes_on_with_the_sound(self):
        self.assertEqual(self.call("goes"), [
            self.spans("12:00", "12:25", " so far"),
            f"25 min, laptop, words up to {self.minute('12:20')}"])
        self.assertEqual(self.seen["goes"]["lines"], self.seen["filled"]["lines"])

    def test_the_words_stay_when_the_mark_goes_and_say_that_more_of_them_come(self):
        """And nothing says any more that the meeting may be going on, or that it is over."""
        for name in ("waits", "hears"):
            with self.subTest(name):
                self.assertEqual(self.call(name), [
                    self.spans("12:00", "12:25"),
                    f"25 min, laptop, words up to {self.minute('12:20')} for now"])
                self.assertEqual(self.seen[name]["lines"], [
                    *self.seen["filled"]["lines"][:-1], MORE.format(self.minute("12:20"))])

    def test_a_meeting_whose_words_are_all_there_looks_as_one_that_never_was_open(self):
        over = self.seen["over"]
        self.assertEqual(self.call("over"), [self.spans("12:00", "12:15"),
                                             "15 min, laptop, transcript ready"])
        self.assertEqual(over["lines"], self.seen["filled"]["lines"][:-1])
        self.assertEqual(*self.seen["whole"])
        self.assertTrue(self.seen["fresh"], "the list was made anew")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Begins(Call):
    """The page shows the day that runs, which a person has chosen, when a call begins."""

    START = "job=acme&day=2026-03-14"

    STEPS = """
    let gone = null;
    const through = window.fetch;
    window.fetch = function (address, more) {
      return gone && String(address).indexOf(gone) >= 0
        ? Promise.reject(new TypeError("no answer")) : through(address, more);
    };
    await begun();
    await sleep(500);
    await minute();
    seen.none = told();
    seen.day = byId("day").value;
    asked.length = 0;
    await call("file", 0);
    await call("found", 2, true);
    seen.comes = await later();
    seen.asked = questions();
    seen.bars = view().stretches;

    await enter();
    seen.waiting = told();
    await call("begin");
    seen.running = await later();
    await call("say", 0, []);
    seen.nothing = await later();
    await call("file", 1);
    await call("found", 3, true);
    await call("say", 1, /*TURNS*/);
    seen.words = await later();

    /* No answer to the question for the words, and then none to that of the minute. */
    gone = "/meetings/";
    seen.without = [await later()];
    gone = null;
    seen.without.push(await later());
    gone = "/clients";
    seen.without.push(await later());
    gone = null;
    seen.without.push(await later());

    /* No answer when the day is opened. It comes by itself, as the day that was chosen. */
    await pressed("earlier");
    gone = "/timeline";
    await pressed("later");
    seen.unopened = [byId("shown").hidden, byId("day").value];
    gone = null;
    await later();
    seen.opens = [byId("shown").hidden, byId("day").value];

    /* Midnight of the job is past: the day does not reach to now any more. */
    asked.length = 0;
    now(/*AFTER*/);
    await later();
    seen.past = questions();
    """

    @classmethod
    def given(cls):
        return {**super().given(), "TURNS": [turn(20, "Good morning.")],
                "AFTER": DAY + 36 * HOUR + 60}

    def test_the_page_shows_a_new_meeting_of_today_by_itself(self):
        self.assertEqual((self.seen["none"]["list"], self.seen["day"]), ([], "2026-03-14"))
        self.assertEqual(self.call("comes"), [
            self.spans("12:00", "12:05", " so far"), "5 min, laptop, waiting for its transcript"])
        self.assertEqual(self.seen["bars"], [[0, P - 1]])
        begins, ends = DAY + 12 * HOUR, DAY + 36 * HOUR
        self.assertEqual(self.seen["asked"][:2], [
            ["timeline", {"start": str(begins), "end": str(ends), "sound": "1"}],
            ["meetings", {"start": str(begins - 12 * HOUR), "end": str(ends), "open": "1"}]])

    def test_the_day_that_runs_comes_by_itself_once_the_server_answers(self):
        self.assertEqual((self.seen["unopened"], self.seen["opens"]),
                         ([True, "2026-03-14"], [False, "2026-03-14"]))

    def test_a_day_that_is_over_is_not_asked_for_again(self):
        self.assertEqual(self.seen["past"], [])

    def test_before_its_first_words_a_meeting_says_what_it_waits_for(self):
        for name, stands in (("waiting", "waiting for its transcript"),
                             ("running", "its transcript is being made")):
            with self.subTest(name):
                self.assertEqual(self.call(name)[1], f"5 min, laptop, {stands}")
                self.assertEqual((self.seen[name]["heard"], self.seen[name]["lines"]),
                                 (f"This meeting has no words yet: {stands}.", []))

    def test_where_nothing_was_made_out_so_far_the_words_are_said_to_be_still_to_come(self):
        """Somebody can have talked since the first minute."""
        nothing = self.seen["nothing"]
        self.assertEqual(self.call("nothing")[1],
                         f"5 min, laptop, words up to {self.minute('12:05')}")
        self.assertEqual((nothing["heard"], nothing["lines"]),
                         (NO_WORDS, [YET.format(self.minute("12:05"))]))
        words = self.seen["words"]
        self.assertEqual((words["heard"], words["lines"]), ("", [
            self.line(320, "Good morning."), GOES_ON.format(self.minute("12:10"))]))

    def test_the_words_stay_where_no_answer_comes_and_the_page_says_so(self):
        """Until the next one."""
        words = self.seen["words"]
        self.assertEqual(self.seen["without"], [
            {**words, "heard": UNREACHABLE}, words, {**words, "said": UNREACHABLE}, words])


def period(number):
    """What was said in a recording: a turn every ten seconds."""
    return [turn(10 * place, f"Turn {place} of {number}.") for place in range(30)]


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Behind(Call, Watched):
    """The page has chosen the newest moment by itself, and there are no words of it yet. The list
    has gone to the last ones that are there."""

    BEGIN = Watched.BEGIN + CALL
    NOW = BEGAN + 26 * 60 + 30

    STEPS = PLAYER + """
    const list = byId("turns");
    function spoken() {
      const turn = list.querySelector("[aria-current]");
      const [box, own] = [list, turn].map(function (one) { return one.getBoundingClientRect(); });
      return { turn: turn.querySelector(".words").textContent, top: Math.round(list.scrollTop),
               whole: own.top >= box.top - 1 && own.bottom <= box.bottom + 1 };
    }
    await begun();
    await until("the words", function () { return list.children.length > 110; });
    await sleep(100);
    seen.opens = spoken();
    await call("say", 4, /*LAST*/);
    await later();
    seen.grows = spoken();

    /* The words are made anew, and those of the last recording come later than the others. */
    await call("anew");
    await later();
    await call("again");
    await later();
    seen.anew = spoken();

    /* Somebody watches what was recorded there, up to a moment of which there are no words yet. */
    await opened("job=acme&view=timeline&client=" + WHO.laptop + "&at=" + at("12:19:40"));
    byId("play").click();
    await plays(function () { }, 40);
    seen.plays = [spoken()];
    await call("say", 4, /*LAST*/);
    await plays(function () { }, 70);
    seen.plays.push(spoken());
    """

    @classmethod
    def began(cls):
        for number in range(5):
            cls.file(number)
        cls.found(6, True)
        cls.again()

    @classmethod
    def again(cls):
        """There are the words of all recordings but the last."""
        for number in range(4):
            cls.say(number, period(number))

    @classmethod
    def anew(cls):
        cls.store.heard.anew("acme", cls.meeting)

    @classmethod
    def given(cls):
        return {**super().given(), "LAST": period(4)}

    def test_words_that_come_behind_leave_the_list_where_somebody_reads(self):
        """Although one of them is spoken at the moment that is chosen."""
        opens, grows = self.seen["opens"], self.seen["grows"]
        self.assertEqual((opens["turn"], opens["whole"]), ("Turn 29 of 3.", True))
        self.assertGreater(opens["top"], 0)
        self.assertEqual(grows, {"turn": "Turn 29 of 4.", "whole": False, "top": opens["top"]})

    def test_words_that_were_made_anew_are_shown_at_the_moment(self):
        self.assertEqual((self.seen["anew"]["turn"], self.seen["anew"]["whole"]),
                         ("Turn 29 of 3.", True))

    def test_the_list_goes_on_with_a_recording_whose_words_come_while_it_plays(self):
        before, after = self.seen["plays"]
        self.assertEqual((before["turn"], before["whole"]), ("Turn 29 of 3.", True))
        self.assertRegex(after["turn"], r"^Turn \d+ of 4\.$")
        self.assertTrue(after["whole"])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Newest(Call):
    """The page is opened after a call and nobody touches it. It shows the newest moment, and the
    pictures go on after the sound of the call, whose file the recorder closes when the others have
    fallen silent."""

    STEPS = """
    await begun();
    await until("the answers of the server", function () { return !waits; });
    await sleep(500);
    seen.opened = told();
    seen.current = document.querySelector("#meetings button[aria-current]") !== null;
    /* Another pairing of the same computer has a meeting at that moment. */
    await call("beside");
    seen.beside = await later();
    await call("short");
    seen.short = await later();
    await call("alone");
    seen.alone = await later();
    /* The mark goes, and the end of the call with it to where it was heard last. */
    await call("found", 1, false);
    seen.over = await later();
    """

    @classmethod
    def began(cls):
        cls.file(0)
        cls.file(1, seconds=100.0)
        cls.found(3, True)
        cls.say(0, [turn(20, "Good morning.")])
        cls.say(1, [turn(90, "See you.")], seconds=100.0)

    @classmethod
    def beside(cls):
        cls.store.leave(cls.who["laptop"])
        cls.again = cls.store.pair(cls.store.invite("acme"), "laptop", "linux")[0].id
        cls.store.set_meetings("acme", cls.again, BEGAN + P, [
            {"start": BEGAN + P, "end": BEGAN + 2 * P, "sound": "2" * 64, "open": False}])

    @classmethod
    def short(cls):
        """The computer of the server has too little free memory for the recognizer."""
        cls.store.heard.hold("The server goes on when there is more memory.")

    @classmethod
    def alone(cls):
        cls.store.heard.hold(None)
        cls.store.set_meetings("acme", cls.again, BEGAN + P, [])

    def test_the_words_of_the_call_are_there_without_a_click(self):
        opened = self.seen["opened"]
        self.assertEqual(self.call("opened")[0], self.spans("12:00", "12:07", " so far"))
        self.assertEqual((opened["heard"], opened["lines"]), ("", [
            self.line(20, "Good morning."), self.line(390, "See you."),
            GOES_ON.format(self.minute("12:07"))]))
        self.assertTrue(self.seen["current"], "the call is marked in the list")

    def test_a_meeting_that_holds_the_moment_by_its_times_goes_first(self):
        beside, alone = self.seen["beside"], self.seen["alone"]
        self.assertEqual((beside["heard"], beside["lines"]),
                         ("This meeting has no words yet: waiting for its transcript.", []))
        self.assertEqual(alone["lines"], self.seen["opened"]["lines"])

    def test_a_meeting_that_waits_for_more_than_its_turn_says_for_what(self):
        self.assertEqual(self.seen["short"]["heard"], "This meeting has no words yet: waiting for "
                         "its transcript: The server goes on when there is more memory.")

    def test_a_meeting_that_is_over_holds_no_moment_after_its_end(self):
        self.assertEqual(self.call("over")[0], self.spans("12:00", "12:01"))
        self.assertEqual((self.seen["over"]["heard"], self.seen["over"]["lines"]),
                         ("A moment within a meeting shows here what was said in it.", []))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Lacks(Call):
    """Recordings of a call that could not be heard, and a server whose recognizer is gone."""

    STEPS = """
    await begun();
    await sleep(500);
    await enter();
    seen.failed = told();
    await call("say", 1, []);
    seen.unheard = await later();
    await call("say", 1, /*TURNS*/);
    seen.between = await later();
    await call("lost", "No recognizer is installed.");
    seen.unavailable = await later();
    await call("joined");
    seen.joined = await later();
    await call("anew");
    seen.anew = await later();
    await call("put", "put_aside", null);
    seen.later = await later();
    """

    @classmethod
    def began(cls):
        for number in range(2):
            cls.file(number, seconds=SOUND - 40 * number)
            cls.fails(number)
        cls.found(3, True)

    @classmethod
    def given(cls):
        return {**super().given(), "TURNS": [turn(20, "Good morning.")]}

    @classmethod
    def lost(cls, reason):
        """The recognizer is taken away, and another recording comes."""
        cls.lacks = reason
        cls.file(2)
        cls.found(4, True)

    @classmethod
    def joined(cls):
        """The call begins with a recording from before it, and is another meeting for the records.
        They are asked as by a deletion, for which one with another beginning is another one."""
        cls.file(-1)
        cls.say(-1, [])         # the last one that arrived
        [cls.meeting] = cls.store.set_meetings("acme", cls.who["laptop"], BEGAN - P, [
            {"start": BEGAN - P, "end": BEGAN + 4 * P, "sound": "1" * 64, "open": True}],
            until=BEGAN + P)["added"]

    @classmethod
    def anew(cls):
        cls.store.heard.anew("acme", cls.meeting)

    @classmethod
    def put(cls, state, reason):
        cls.store.mark_meeting("acme", cls.meeting, state, reason)

    def test_a_meeting_of_which_nothing_could_be_heard_has_no_transcript(self):
        """Its end is given to the nearest minute, as that of every recording."""
        failed = self.seen["failed"]
        self.assertEqual(self.call("failed"), [
            self.spans("12:00", "12:09", " so far"),
            "9 min, laptop, no transcript: The recognizer ended."])
        self.assertEqual((failed["heard"], failed["lines"]),
                         ("This meeting has no transcript: The recognizer ended.", []))

    def test_a_hole_is_said_in_every_place_that_gives_words(self):
        self.assertEqual(self.seen["between"]["lines"], [
            LOST.format(self.minute("12:00"), self.minute("12:05")),
            self.line(320, "Good morning."), GOES_ON.format(self.minute("12:10"))])

    def test_a_hole_is_no_word_of_the_meeting(self):
        unheard = self.seen["unheard"]
        self.assertEqual((unheard["heard"], unheard["lines"]), (NO_WORDS, [
            LOST.format(self.minute("12:00"), self.minute("12:05")),
            YET.format(self.minute("12:10"))]))

    def test_what_is_there_stays_where_the_server_cannot_make_more_of_it(self):
        self.assertEqual(self.call("unavailable")[1], "10 min, laptop, words up to "
                         f"{self.minute('12:10')}: No recognizer is installed.")
        self.assertEqual(self.seen["unavailable"]["lines"], self.seen["between"]["lines"])

    def test_the_words_of_another_meeting_come_where_that_one_holds_the_moment_now(self):
        between, joined = self.seen["between"], self.seen["joined"]
        self.assertEqual(self.call("joined")[0], self.spans("12:05", "12:15", " so far"))
        self.assertEqual((joined["heard"], joined["lines"]), ("", between["lines"]))

    def test_words_that_are_gone_go_from_the_page(self):
        """As where a person has asked for the transcript to be made anew."""
        anew = self.seen["anew"]
        self.assertEqual((anew["heard"], anew["lines"]),
                         ("This meeting has no transcript: No recognizer is installed.", []))

    def test_a_state_that_only_a_later_jobos_writes_is_no_transcript(self):
        later = self.seen["later"]
        self.assertEqual((later["heard"], later["lines"]), ("This meeting has no transcript.", []))


if __name__ == "__main__":
    unittest.main()
