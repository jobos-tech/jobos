"""The view Computers of the server's page, in a headless Chrome, and what stands behind the name of
a computer on its bar: what each computer does now, by every word that the server has for it.

Which word a report gives is the server's to say (`jobos.server.timeline.state`), and is held by
`tests/test_timeline_state.py`. Here the records have a computer for each word, and the page has to
put it into a sentence. A report is the computer's own, so some of them hold markup and words that
nobody foresaw. The page is driven as in `tests/test_page_hours_browser.py`.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import unittest
from unittest import mock

from jobos.server.store import UNREADABLE
from tests.clock_case import NOBODYS_ZONE
from tests.test_page2_bars import DAY
from tests.test_page_browser import chrome
from tests.test_page_hours_browser import Lately
from tests.test_page_settings_browser import HOUR
from tests.test_page_tasks_browser import UNREACHABLE
from tests.test_page_views_browser import SIGNED_OUT
from tests.test_timeline_state import GATES, report

NONE = "No computer records for this job yet."
REVOKES = "ends its pairing; what it sent stays"

# By the word of the server: the sentence of the view, and what stands behind the name on the bar.
WORDS = {
    "recording": ("It records.", ""),
    "paused": ("Recording is paused there.", "paused now"),
    "locked": ("Its screen is locked, so nothing is recorded.", "locked now"),
    "dark": ("Its screen is off, so nothing is recorded.", "screen off now"),
    "no_session": ("Nobody is logged in at its screen, so nothing is recorded.",
                   "nobody logged in now"),
    "consent_needed": ("Its desktop has not allowed the recording yet. The command "
                       "jobos client allow there asks for it.", "not allowed yet"),
    "opening": ("Its recorder is opening the share of the screen.", "opening now"),
    "share_ended": ("Its desktop has ended the sharing of the screen.", "sharing ended"),
    "unbound": ("Its recorder waits for the pairing.", "not paired yet"),
    "ring_away": ("Its recorder does not find the directory of its ring, so nothing is recorded. "
                  "The command jobos client status there says where it looks.", "ring not found"),
    "disk_full": ("Its disk has too little room, so nothing is recorded until there is more. The "
                  "command jobos client status there says how much it needs.", "disk full"),
    "stopped": ("Its recorder was stopped.", "stopped"),
    "unreadable": ("Its last report cannot be read.", "report not readable")}


class Paired(Lately):
    """Computers that report. A step can have something happen to one of them."""

    BEGIN = Lately.BEGIN + """
    async function happens(what) {
      const answer = await real.call(window, "/v1/owner/happens", {
        method: "POST", headers: { Authorization: "Bearer owner-token-for-tests" },
        body: JSON.stringify({ what: what })
      });
      if (!answer.ok) {
        throw new Error(what + " did not happen: " + await answer.text());
      }
    }
    function heads() {
      return Array.from(byId("view-computers").querySelectorAll("h2"));
    }
    function texts(holder, selector) {
      return Array.from(holder.querySelectorAll(selector)).map(function (one) {
        return one.textContent;
      });
    }
    /* What the view says of each computer. */
    function computers() {
      return heads().map(function (head) {
        const block = head.parentNode;
        return { name: head.textContent, says: texts(block, "p"), commands: texts(block, "code"),
                 markup: block.querySelectorAll("b, i").length };
      });
    }
    /* A stand-in for the clipboard, which no real one is written to. */
    const wrote = [];
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: {
      writeText: function (text) {
        wrote.push(text);
        return Promise.resolve();
      }
    } });
    """

    @classmethod
    def reports(cls, key, status, at):
        """Have a computer report at a moment."""
        with mock.patch.object(cls.store, "clock", lambda: at):
            cls.store.report(cls.who[key], status)

    @classmethod
    def commanded(cls, handler, method, path, query):
        """The requests of `happens` in the steps, each of which calls a function of the class."""
        if path == "/v1/owner/happens":
            getattr(cls, handler._json()["what"])()
            return 200, {}
        return super().commanded(handler, method, path, query)

    def writes(self, name, form):
        return self.seen["writes"][name][form]


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class States(Paired):
    """A computer for every word, each called by it. All of them recorded in the evening."""

    ALLOWS = "The system <b>holds</b> the screen back."
    ODD = "held <i>back</i>"
    RING = "/media/disk/ring"

    # The report of a recorder that waits for its ring names the directory.
    WAITS = report(recorder={
        "capture": {"gate": "ring_away"},
        "ring_away": f"The directory that `root` in recorder.json names is not there: {RING}."})

    # The reports whose computer has another name than its word.
    MORE = {
        "none": report(recorder=None),
        "another": report(recorder={"capture": {"gate": "held_back"},
                                    "sentences": {"held_back": ALLOWS}}),
        "odd": report(ODD, client={"version": "<b>0.9</b>", "system": "linux"}),
        "constructor": report(recorder={"capture": {"gate": "constructor"}, "sentences": {}},
                              client={"version": ["0.9"]}, waiting="many"),
        "waits": report(waiting=3), "waits for one": report(waiting=1)}

    # Computers that record nothing: the system of each, the word, and what its report has beside.
    HELD_BACK = {"asks": ("macos", "locked", {"consent": "needed"}),
                 "may": ("macos", "locked", {"consent": "granted"}),
                 "older": ("macos", "locked", {}),
                 "shares": ("linux", "locked", {"consent": "needed"}),
                 "nobody": ("macos", "no_session", {"consent": "needed"})}

    # What a recorder on GNOME has said of the list of what is left out.
    COUNTED = {"ends": {"counts": False, "since": 1773483361, "why": "off"},
               "counts": {"counts": True}, "strange": "off"}

    EVENING, NIGHT = DAY + 9 * HOUR + 12 * 60, DAY + 12 * HOUR + 10 * 60     # 21:12 and 0:10

    STEPS = """
    function names(directory) {
      return document.documentElement.outerHTML.includes(directory);
    }
    await begun();
    await sleep(500);
    seen.names = texts(byId("bars"), ".computer");
    seen.ring = [names(/*RING*/)];
    seen.bold = byId("bars").querySelectorAll(".computer b, .computer i").length;
    await pressed("earlier");
    seen.day = texts(byId("bars"), ".computer");
    await chosen("Computers");
    seen.sight = sight();
    seen.computers = computers();
    seen.ring.push(names(/*RING*/));
    seen.all = byId("view-computers").textContent;
    const buttons = Array.from(byId("view-computers").querySelectorAll("button"));
    buttons.forEach(function (button) { button.click(); });
    seen.wrote = wrote.slice();
    seen.commands = texts(byId("view-computers"), "code");
    await sleep(300);
    seen.buttons = Array.from(new Set(buttons.map(function (one) { return one.textContent; })));
    await job("globex");
    seen.none = [computers(), texts(byId("view-computers"), "p").filter(Boolean)];
    seen.writes = {};
    Object.entries(/*MOMENTS*/).forEach(function (one) {
      seen.writes[one[0]] = writes(one[1], ZONE);
    });
    """

    @classmethod
    def given(cls):
        return {"MOMENTS": {"now": cls.NOW - 5, "evening": cls.EVENING, "night": cls.NIGHT},
                "RING": cls.RING}

    @classmethod
    def records(cls):
        super().records()
        # The two jobs have one clock, so that only their names tell what belongs to which.
        cls.store.job_settings.change("globex", {"zone": NOBODYS_ZONE}, "command")
        statuses = {**{word: report(word) for word in WORDS}, **cls.MORE,
                    "paused": report("paused", paused=True),
                    "stopped": report(video="stopped", audio="stopped"), "ring_away": cls.WAITS,
                    "unreadable": {UNREADABLE: True}}
        for number, name in enumerate((*statuses, "evening", "night", "new", "<b>bold</b>")):
            cls.paired(name, name, f"{number + 16:02x}8080")
            cls.recorded(name, "10:00", "11:00")
        for name, status in statuses.items():
            cls.reports(name, status, cls.NOW - 5)
        cls.reports("<b>bold</b>", report(), cls.NOW - 5)
        cls.reports("evening", report(), cls.EVENING)
        cls.reports("night", report(), cls.NIGHT)
        for name, system in (("a Mac", "macos"), ("a PC", "windows"),
                             *((name, system) for name, (system, *_) in cls.HELD_BACK.items()),
                             *((name, "linux") for name in cls.COUNTED)):
            client, _ = cls.store.pair(cls.store.invite("acme"), name, system)
            cls.who[name] = client.id
        for name, (_, gate, more) in cls.HELD_BACK.items():
            cls.reports(name, report(recorder={"capture": {"gate": gate, **more}}), cls.NOW - 5)
        for name, said in cls.COUNTED.items():
            cls.reports(name, report(recorder={"capture": {"gate": "recording", "list": said}}),
                        cls.NOW - 5)
        # The laptop's pairing ended by its own word, and the owner ended another one.
        cls.store.leave(cls.who["laptop"])
        cls.paired("revoked", "revoked", "f08080", end="revoke")
        cls.recorded("revoked", "10:00", "11:00")

    def told(self, name):
        (found,) = [one for one in self.seen["computers"] if one["name"] == name]
        return found

    def test_each_state_is_a_sentence_and_an_unknown_one_is_shown_by_its_own(self):
        """Every word that a recorder writes has a sentence here. For another one the report can
        bring a sentence, and else the page shows the word."""
        self.assertLessEqual(set(GATES), set(WORDS))
        words = {
            **{word: sentence for word, (sentence, _) in WORDS.items()},
            "none": "No recorder runs there.", "new": "It is paired and has not reported yet.",
            "another": self.ALLOWS, "odd": f"It records nothing ({self.ODD}).",
            "constructor": "It records nothing (constructor).",
            "evening": f"It has not reported since {self.writes('evening', 'when')}: it is off, "
                       "asleep or offline, or JobOS does not run there.",
            "night": f"It has not reported since {self.writes('night', 'minute')}: it is off, "
                     "asleep or offline, or JobOS does not run there."}
        for name, sentence in words.items():
            with self.subTest(computer=name):
                self.assertEqual(self.told(name)["says"][1], f"Now: {sentence}")

    def test_behind_the_lock_of_a_mac_it_says_that_unlocking_is_not_enough(self):
        """Where the report says that macOS does not let the recorder see the screen. The word is
        the same where a desktop on Linux has not shared its screen."""
        locked = "Now: Its screen is locked, so nothing is recorded."
        self.assertEqual({name: self.told(name)["says"][1] for name in self.HELD_BACK}, {
            "asks": f"{locked} macOS does not let JobOS record the screen either, so unlocking it "
                    "is not enough: after that, somebody at the Mac has to answer macOS's "
                    "questions. Where none is on the screen, the command jobos client allow there "
                    "has macOS ask.",
            "may": locked, "older": locked, "shares": locked,
            "nobody": f"Now: {WORDS['no_session'][0]}"})

    def test_that_a_computer_leaves_nothing_out_anymore_is_said_beside_what_it_does(self):
        self.assertEqual({name: self.told(name)["says"][1] for name in self.COUNTED}, {
            "ends": "Now: It records. But it leaves nothing out anymore, and password managers are "
                    "recorded: GNOME there does not run JobOS's extension. The command jobos "
                    "client status there says how to change that.",
            "counts": "Now: It records.", "strange": "Now: It records."})

    def test_the_view_has_the_system_the_version_and_the_last_report_of_each_computer(self):
        """A moment of another day has its date. What a report does not say in a form that the page
        knows is not said."""
        now = self.writes("now", "time")
        for name, about, last in (
                ("recording", "Linux, JobOS 0.0.1", f"Last report: {now}."),
                ("waits", "Linux, JobOS 0.0.1",
                 f"Last report: {now}. 3 recordings wait there to be sent."),
                ("waits for one", "Linux, JobOS 0.0.1",
                 f"Last report: {now}. 1 recording waits there to be sent."),
                ("constructor", "Linux", f"Last report: {now}."),
                ("evening", "Linux, JobOS 0.0.1",
                 f"Last report: {self.writes('evening', 'when')}."),
                ("night", "Linux, JobOS 0.0.1", f"Last report: {self.writes('night', 'time')}.")):
            with self.subTest(computer=name):
                says = self.told(name)["says"]
                self.assertEqual((says[0], says[2]), (about, last))
        self.assertEqual([self.told(name)["says"][0] for name in ("new", "a Mac", "a PC")],
                         ["Linux", "macOS", "Windows"])
        self.assertNotIn("Last report", "".join(self.told("new")["says"]))

    def test_each_computer_has_the_commands_that_can_be_typed_for_it(self):
        """A computer that is paused has the one that ends the pause."""
        for one in self.seen["computers"]:
            pause = "resume" if one["name"] == "paused" else "pause"
            with self.subTest(computer=one["name"]):
                self.assertEqual(one["commands"], [
                    f"jobos client {pause}", f"jobos server revoke {self.who[one['name']]}"])
                self.assertEqual([line for line in one["says"] if line.startswith("jobos ")], [
                    f"jobos client {pause} on that computer Copy the command",
                    f"jobos server revoke {self.who[one['name']]} {REVOKES} Copy the command"])

    def test_every_command_has_a_button_that_copies_it(self):
        self.assertEqual(self.seen["wrote"], self.seen["commands"])
        self.assertEqual(self.seen["commands"][-1], "jobos server invite acme")
        self.assertEqual(self.seen["buttons"], ["Copied"])

    def test_a_report_with_markup_in_it_is_shown_as_text(self):
        """And so is the name of a computer, here and on its bar."""
        self.assertEqual([one["markup"] for one in self.seen["computers"]],
                         [0] * len(self.seen["computers"]))
        self.assertEqual(self.told("odd")["says"][0], "Linux, JobOS <b>0.9</b>")
        self.assertIn("<b>bold</b>", self.seen["names"])
        self.assertIn(f"odd · {self.ODD}", self.seen["names"])
        self.assertEqual(self.seen["bold"], 0)

    def test_the_name_on_the_bar_has_the_state_in_the_last_hours_and_not_on_a_day(self):
        """One that records has its name alone, and so has one whose pairing has ended."""
        beside = {
            **{word: words for word, (_, words) in WORDS.items()},
            "none": "no recorder", "new": "not here yet", "another": "held_back",
            "odd": self.ODD, "constructor": "constructor", "waits": "", "waits for one": "",
            "evening": f"silent since {self.writes('evening', 'minute')}",
            "night": f"silent since {self.writes('night', 'minute')}", "<b>bold</b>": "",
            "laptop": "", "revoked": ""}
        self.assertEqual(sorted(self.seen["names"]), sorted(
            f"{name} · {words}" if words else name for name, words in beside.items()))
        self.assertEqual(sorted(self.seen["day"]), sorted(beside))

    def test_the_directory_of_a_ring_that_is_not_found_is_nowhere_on_the_page(self):
        """The report names it. The page names the command that says it on that computer."""
        self.assertEqual(self.seen["ring"], [False, False])

    def test_a_pairing_that_has_ended_is_not_listed(self):
        """Whichever side ended it. The others are listed by name."""
        names = [one["name"] for one in self.seen["computers"]]
        self.assertEqual(sorted(names), sorted(set(self.who) - {"laptop", "revoked", "task"}))
        self.assertLess(names.index("another"), names.index("dark"))
        self.assertLess(names.index("dark"), names.index("waits"))

    def test_a_job_without_a_computer_has_the_line_on_pairing_alone(self):
        pairing = "To pair another computer: jobos server invite {} Copy the command"
        self.assertEqual(self.seen["none"], [[], [NONE, pairing.format("globex")]])
        self.assertTrue(self.seen["all"].endswith(pairing.format("acme")))
        self.assertNotIn(NONE, self.seen["all"])

    def test_the_view_is_one_of_the_row_and_has_no_word_in_the_address(self):
        sight = self.seen["sight"]
        self.assertEqual((sight["title"], sight["views"], sight["words"]["view"]),
                         ("Acme Ltd, Computers", ["view-computers"], "computers"))
        self.assertEqual(sight["current"], ["Computers"])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Ended(Paired):
    """The end of a job and the end of the sign-in on a page that shows the computers."""

    START = "job=acme&view=computers"

    STEPS = """
    function held() {
      return byId("view-computers").textContent;
    }
    await until("the computers", function () { return heads().length; });
    seen.first = held();
    /* Another job, of which no answer comes. */
    hold = true;
    await job("globex");
    seen.job = held();
    hold = null;
    await job("acme");
    await until("the computers again", function () { return heads().length; });
    seen.again = held();
    window.fetch = async function () {
      return new Response(JSON.stringify({ error: "unauthorized" }), { status: 401 });
    };
    await chosen("Tasks");
    seen.out = [held(), byId("said").textContent];
    """

    def test_nothing_of_the_computers_stays(self):
        """Before the first answer for the other job has come, and once the page is signed out."""
        self.assertTrue(self.seen["first"].startswith("laptop"))
        self.assertEqual(self.seen["job"], "")
        self.assertEqual(self.seen["again"], self.seen["first"])
        self.assertEqual(self.seen["out"], ["", SIGNED_OUT])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Outdated(Paired):
    """The line on a newer JobOS, which comes with one minute's answer and goes with another's."""

    START = "job=acme&view=computers"
    BUDGET = 400_000

    STEPS = """
    const section = byId("view-computers");
    await until("the computers", function () { return heads().length; });
    seen.first = section.textContent;
    await happens("newer");
    await sleep(60000);
    seen.told = section.textContent;
    seen.last = section.lastElementChild.textContent;
    const button = section.lastElementChild.querySelector("button");
    button.click();
    await sleep(300);
    seen.wrote = [wrote.slice(), button.textContent];
    button.focus();
    await sleep(60000);
    seen.kept = document.activeElement === button;
    await happens("newest");
    await sleep(60000);
    seen.after = section.textContent;
    """

    LINE = "There is a newer JobOS, from 30 December. jobos update brings it. Copy the command"

    @classmethod
    def newer(cls):
        cls.service.newer = lambda: "30 December"

    @classmethod
    def newest(cls):
        cls.service.newer = lambda: None

    def test_the_line_is_the_last_of_the_view_while_a_newer_one_is_known(self):
        self.assertEqual(self.seen["last"], self.LINE)
        self.assertEqual(self.seen["told"], self.seen["first"] + self.LINE)

    def test_nothing_of_it_is_there_before_and_after(self):
        self.assertNotIn("newer JobOS", self.seen["first"])
        self.assertNotIn("jobos update", self.seen["first"])
        self.assertEqual(self.seen["after"], self.seen["first"])

    def test_the_command_is_copied_like_every_other(self):
        self.assertEqual(self.seen["wrote"], [["jobos update"], "Copied"])

    def test_the_next_answer_leaves_the_line_as_it_stands(self):
        self.assertTrue(self.seen["kept"])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class ByTheMinute(Paired):
    """What changes while the view is open, and what its elements keep."""

    START = "job=acme&view=computers"
    BUDGET = 900_000

    STEPS = """
    let gone = false;
    const through = window.fetch;
    window.fetch = function (address, more) {
      return gone ? Promise.reject(new TypeError("no answer")) : through(address, more);
    };
    function names() {
      return computers().map(function (one) { return [one.name, one.says[1]]; });
    }
    await until("the computers", function () { return heads().length; });
    const block = heads()[0].parentNode;
    const code = block.querySelector("code");
    const button = block.querySelector("button");
    button.focus();
    getSelection().selectAllChildren(code);
    function kept() {
      return [heads().some(function (head) { return head.parentNode === block; }),
              document.activeElement === button, getSelection().toString()];
    }
    seen.first = names();
    seen.steps = {};
    for (const what of ["comes", "locks", "pauses", "leaves"]) {
      await happens(what);
      await sleep(60000);
      seen.steps[what] = [names(), kept(), block.querySelector("code").textContent];
    }

    gone = true;
    await sleep(60000);
    seen.without = [names(), byId("said").textContent];
    gone = false;
    await sleep(60000);
    seen.after = [names(), byId("said").textContent];

    /* The view is left, the job gets another clock, and no answer comes any more. */
    seen.last = texts(byId("view-computers"), ".hint").filter(function (text) {
      return text.indexOf("Last report") === 0;
    });
    await chosen("Settings");
    seen.left = names().length;
    await command({ zone: "UTC" });
    await handed.settings().renew();
    hold = true;
    await chosen("Computers");
    seen.waits = names();
    hold = null;
    await sleep(60000);
    seen.again = names().length;
    seen.clock = texts(byId("view-computers"), ".hint").filter(function (text) {
      return text.indexOf("Last report") === 0;
    });
    seen.writes = [writes(/*AT*/, ZONE).time, writes(/*AT*/, "UTC").time];

    /* The state changes while the last hours are shown, and nothing else. */
    await chosen("Timeline");
    await after(function () { document.querySelector("#meetings button").click(); });
    seen.bar = [texts(byId("bars"), ".computer"), byId("moment").textContent];
    await happens("locks");
    await sleep(60000);
    seen.bar.push(texts(byId("bars"), ".computer"), byId("moment").textContent);
    """

    AT = Lately.NOW - 5

    @classmethod
    def given(cls):
        return {"AT": cls.AT}

    @classmethod
    def records(cls):
        super().records()
        cls.reports("laptop", report(), cls.AT)
        cls.paired("other", "alone", "0e0000", "globex")

    @classmethod
    def comes(cls):
        cls.paired("desk", "desk", "00a000")

    @classmethod
    def locks(cls):
        cls.reports("laptop", report("locked"), cls.AT)

    @classmethod
    def pauses(cls):
        cls.reports("laptop", report("paused", paused=True), cls.AT)

    @classmethod
    def leaves(cls):
        cls.store.leave(cls.who["desk"])

    LAPTOP, DESK = "Now: {}".format, ["desk", "Now: It is paired and has not reported yet."]

    def test_what_a_computer_does_is_said_anew_every_minute(self):
        """A computer that is paired meanwhile comes to its place, and one whose pairing has ended
        goes. One of another job is never there."""
        records, locked, paused = (["laptop", self.LAPTOP(WORDS[word][0])]
                                   for word in ("recording", "locked", "paused"))
        self.assertEqual(self.seen["first"], [records])
        self.assertEqual({what: names for what, (names, _, _) in self.seen["steps"].items()}, {
            "comes": [self.DESK, records], "locks": [self.DESK, locked],
            "pauses": [self.DESK, paused], "leaves": [paused]})

    def test_neither_the_keyboards_place_nor_what_is_selected_is_lost(self):
        """While another computer comes and goes and the state changes. The command changes where it
        has to."""
        for what in ("comes", "locks"):
            with self.subTest(step=what):
                self.assertEqual(self.seen["steps"][what][1:],
                                 [[True, True, "jobos client pause"], "jobos client pause"])
        for what in ("pauses", "leaves"):
            with self.subTest(step=what):
                (there, place, _), command = self.seen["steps"][what][1:]
                self.assertEqual((there, place, command), (True, True, "jobos client resume"))

    def test_where_no_answer_comes_the_page_says_so_and_keeps_what_it_shows(self):
        names = self.seen["steps"]["leaves"][0]
        self.assertEqual((self.seen["without"], self.seen["after"]),
                         ([names, UNREACHABLE], [names, ""]))

    def test_the_state_behind_the_name_on_a_bar_changes_while_the_last_hours_are_shown(self):
        """The chosen moment stays."""
        names, moment, after, still = self.seen["bar"]
        self.assertEqual((names, after), (["laptop · paused now"], ["laptop · locked now"]))
        self.assertTrue(moment.startswith("laptop, "))
        self.assertEqual(moment, still)

    def test_no_time_of_another_clock_stays(self):
        """The view keeps what it said while another one is shown. Not so where the job has another
        clock by then."""
        by_job, by_utc = self.seen["writes"]
        self.assertEqual((self.seen["left"], self.seen["waits"], self.seen["again"]), (1, [], 1))
        self.assertEqual((self.seen["last"], self.seen["clock"]),
                         ([f"Last report: {by_job}."], [f"Last report: {by_utc}."]))


if __name__ == "__main__":
    unittest.main()
