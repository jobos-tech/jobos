"""The view Telegram of the server's page, in a headless Chrome: a bot is connected, people get
their roles, and it is taken away again. The small server of the tests stands in the place of
Telegram.

The page can stand on a screen that is recorded, so these tests also hold that the token is nowhere
on it. The page is driven as in `tests/test_page_computers_browser.py`. The clock of the job is
twelve hours behind the one of the browser, so a time that was written by the wrong one is seen. The
sentences that the command prints too are held against those of the command.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import tempfile
import unittest
from pathlib import Path

from jobos import files, paths
from jobos.server import bot_cli
from jobos.server.bot import connecting, desk, members, people
from jobos.server.bot import live as live_bot
from jobos.server.bot.bots import Bots
from jobos.server.bot.feature import Person
from tests import telegram_stand_in as stand_in
from tests.live_case import Listener
from tests.test_page_browser import chrome
from tests.test_page_computers_browser import Paired

LINK = f"https://t.me/{stand_in.NAME}"
SECRET = stand_in.TOKEN.partition(":")[2]
GUIDE = " ".join(bot_cli.GUIDE.split())
NOBODY = ("Nobody has said that it is them, so no bot was connected. Begin again with its token.")


class OfABot(Paired):
    """A page that is opened with the view of the bot, and a job that has one if `HAS` says so."""

    START = "job=acme&view=telegram"
    HAS = False

    BEGIN = Paired.BEGIN + """
    const room = byId("view-telegram");
    function visible(holder, selector) {
      return Array.from(holder.querySelectorAll(selector)).filter(function (one) {
        return one.getClientRects().length > 0;
      });
    }
    function said(holder, selector) {
      return visible(holder, selector).map(function (one) { return one.textContent; });
    }
    /* The list under a heading, or the only one: each person with what stands in their line. */
    function persons(heading) {
      return visible(room, ".person").filter(function (item) {
        const part = item.closest(".part .part, #view-telegram > .part");
        return heading === (part ? part.querySelector("h2").textContent : null);
      }).map(function (item) {
        return { name: said(item, ".called").join(), is: said(item, ".is").join(),
                 asks: said(item, ".person > p:not([class]), .question p:not(.controls)"),
                 buttons: said(item, "button"), trouble: said(item, ".trouble") };
      });
    }
    function view() {
      const place = document.activeElement;
      return {
        title: byId("title").textContent, said: byId("said").textContent,
        says: said(room, "#view-telegram > p:not(.controls):not(.trouble):not(.command)"),
        steps: said(room, ".steps li"), heads: said(room, "h2"),
        trouble: said(room, "#view-telegram > .trouble"), command: said(room, ".command code"),
        links: visible(room, "a").map(function (one) {
          return [one.textContent, one.href, one.rel];
        }),
        buttons: said(room, "button"), waits: persons(null), people: persons("People"),
        wrote: persons("Who wrote to it"), place: place.id || place.textContent
      };
    }
    /* Press a button, once the page takes a press again, and wait for what comes of it. */
    async function press(says, holder) {
      await sleep(600);
      visible(holder || room, "button").filter(function (one) {
        return one.textContent === says;
      })[0].click();
      await sleep(600);
    }
    function lineOf(name) {
      return visible(room, ".person").filter(function (item) {
        return item.textContent.indexOf(name) >= 0;
      })[0];
    }
    function comes(what, selector) {
      return until(what, function () { return visible(room, selector).length; });
    }
    /* Whether the token is anywhere on the page, in a field or in what the tab keeps. */
    function anywhere() {
      return [document.documentElement.outerHTML, JSON.stringify(sessionStorage),
              location.href].concat(Array.from(document.querySelectorAll("input, textarea"),
        function (one) { return one.value; })).some(function (text) {
        return text.indexOf(/*SECRET*/) >= 0;
      });
    }
    await begun();
    await comes("the view", "p");
    """

    @classmethod
    def given(cls):
        return {**super().given(), "TOKEN": stand_in.TOKEN, "SECRET": SECRET}

    @classmethod
    def load(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(files.patiently, tmp.cleanup)
        cls.dirs = paths.dirs({"JOBOS_HOME": tmp.name})
        cls.there = stand_in.StandIn().start()
        cls.addClassCleanup(cls.there.stop)
        cls.now = cls.NOW
        cls.instead(cls.store, "clock", lambda: cls.now)
        cls.instead(connecting.Begun, "LOOK", 0)
        cls.instead(desk, "APART", 0.0)
        cls.bots = cls.service.bots = Bots(cls.store, cls.dirs, cls.there.address)
        cls.addClassCleanup(cls.bots.end)
        if cls.HAS:
            cls.connected()
        super().load()

    @classmethod
    def connected(cls):
        """The job has a bot, whose owner is Maria."""
        file = people.token_file(cls.dirs, "acme")
        Path(file).parent.mkdir(parents=True, exist_ok=True)
        files.write_atomic(file, stand_in.TOKEN, private=True)
        cls.store.people.connect("acme", 1234567890, stand_in.NAME,
                                 Person(11, "Maria", "owner", "maria"))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Connects(OfABot):
    """From a job without a bot to one with an owner. Two people press Start."""

    STEPS = """
    const field = byId("bot-token");
    seen.none = view();
    seen.field = [field.tagName, field.className,
                  byId(field.getAttribute("aria-describedby")).textContent];
    field.value = "1234:wrong";
    await press("Connect");
    seen.wrong = view();
    field.value = /*TOKEN*/;
    await press("Connect");
    await comes("the waiting", ".people, h2");
    await sleep(100);
    seen.begun = view();
    seen.held = [anywhere()];
    await happens("others");
    await comes("a question", ".person");
    seen.asks = view();
    seen.aloud = byId("copied").textContent;
    await press("No");
    await sleep(3000);
    seen.no = view();
    await happens("she");
    await comes("another question", ".person");
    await press("Yes, that is me");
    await comes("the bot", "h2");
    seen.has = view();
    seen.held.push(anywhere());
    seen.sent = sent;
    """

    @classmethod
    def others(cls):
        cls.there.writes(12, "/start", "<b>Ben</b>", "ben")

    @classmethod
    def she(cls):
        cls.there.writes(11, "/start")

    def test_without_a_bot_it_has_the_words_of_the_command_and_a_field_that_hides(self):
        none = self.seen["none"]
        self.assertEqual((none["title"], none["said"], none["buttons"]),
                         ("Acme Ltd, Telegram", "", ["Connect"]))
        for words in (*none["says"][1:2], *none["steps"][:2], none["says"][-1]):
            self.assertIn(words, GUIDE)
        self.assertIn(none["steps"][2].partition(", and paste")[0], GUIDE)
        self.assertEqual(self.seen["field"][:2], ["TEXTAREA", "masked"])
        self.assertIn("no page shows it", self.seen["field"][2])

    def test_what_is_no_token_is_said_and_can_be_corrected(self):
        wrong = self.seen["wrong"]
        self.assertEqual(len(wrong["steps"]), 3)
        self.assertIn("that is not the token of a bot", wrong["trouble"][0])

    def test_it_waits_with_the_address_of_the_bot_until_somebody_presses_start(self):
        begun = self.seen["begun"]
        self.assertEqual(begun["links"], [[LINK, LINK, "noopener"]])
        self.assertEqual(begun["says"][0], f"Open {LINK} and press Start there.")
        self.assertEqual(begun["says"][1], "This waits for you until 00:45.")
        self.assertEqual((begun["waits"], begun["buttons"], begun["trouble"]),
                         ([], ["Stop waiting"], []))

    def test_whoever_presses_start_is_asked_about_and_no_is_for_good(self):
        [ben] = self.seen["asks"]["waits"]
        self.assertEqual((ben["asks"], ben["buttons"]), (
            ["<b>Ben</b> (@ben) wrote to the bot. Is that you?"], ["Yes, that is me", "No"]))
        self.assertIn("wrote to the bot. Is that you?", self.seen["aloud"])
        self.assertEqual((self.seen["no"]["waits"], self.seen["no"]["place"]), ([], "title"))

    def test_the_one_who_says_yes_is_the_owner(self):
        has = self.seen["has"]
        self.assertEqual(has["heads"], ["People", "Disconnect"])
        self.assertEqual(has["people"], [{"name": "Maria (@maria)", "is": "Owner", "asks": [],
                                          "buttons": [], "trouble": []}])
        self.assertEqual(has["place"], "title")
        self.assertEqual(self.store.people.bot("acme").name, stand_in.NAME)

    def test_the_token_goes_out_once_and_stands_nowhere(self):
        self.assertEqual(self.seen["held"], [False, False])
        self.assertEqual([body for body in self.seen["sent"] if SECRET in str(body)],
                         [{"token": stand_in.TOKEN}])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Changes(OfABot):
    """The bot of a job with an owner, an admin who has blocked it, somebody who looks after the
    computer, and somebody who wrote to it."""

    HAS = True

    STEPS = """
    await comes("the bot", "h2");
    seen.first = view();
    await press("Change role", lineOf("Tom"));
    const role = lineOf("Tom").querySelector("select");
    seen.choice = { options: Array.from(role.options).map(function (one) {
                      return one.textContent;
                    }), value: role.value, sees: said(lineOf("Tom"), ".hint"),
                    place: document.activeElement === role };
    role.value = "subscriber";
    role.dispatchEvent(new Event("change", { bubbles: true }));
    seen.choice.then = said(lineOf("Tom"), ".hint");
    /* A list that comes by itself leaves what is open under a line. */
    await sleep(61000);
    seen.stays = [role.isConnected, role.value];
    await press("Save", lineOf("Tom"));
    seen.saved = view();
    await press("Let in", lineOf("Eve"));
    seen.lets = lineOf("Eve").querySelector("select").value;
    await press("Let in", lineOf("Eve").querySelector(".question"));
    seen.let = view();
    await press("Take off", lineOf("Tom"));
    seen.asks = persons("People");
    await press("Cancel", lineOf("Tom"));
    seen.kept = [persons("People"), document.activeElement.textContent];
    await press("Take off", lineOf("Tom"));
    await press("Take off", lineOf("Tom").querySelector(".question"));
    seen.off = view();
    await press("Disconnect");
    seen.leaves = said(room, ".question p:not(.controls)");
    await press("Disconnect", room.querySelector(".part > .question"));
    await comes("no bot", ".steps");
    seen.none = view();
    """

    @classmethod
    def connected(cls):
        super().connected()
        for number, name, at, role in ((12, "Ben", "", "admin"), (14, "Tom", "tom", "maintenance")):
            cls.store.people.wrote("acme", number, name, at)
            cls.store.people.give("acme", "owner", number, role)
        cls.store.people.blocked("acme", 12)
        cls.store.people.wrote("acme", 99, "Eve <i>", "eve")

    def names(self, step, part="people"):
        return [(one["name"], one["is"]) for one in self.seen[step][part]]

    def test_everybody_stands_there_with_their_role(self):
        self.assertEqual(self.names("first"), [
            ("Maria (@maria)", "Owner"), ("Ben", "Admin, has blocked the bot"),
            ("Tom (@tom)", "Maintenance only")])
        self.assertEqual(self.names("first", "wrote"), [("Eve <i> (@eve)", "last wrote at 00:30")])
        self.assertEqual([one["buttons"] for one in self.seen["first"]["people"]],
                         [[], ["Change role", "Take off"], ["Change role", "Take off"]])
        self.assertEqual(self.seen["first"]["links"],
                         [[f"@{stand_in.NAME}", LINK, "noopener"], [LINK, LINK, "noopener"]])
        self.assertEqual(self.seen["first"]["says"], [
            f"@{stand_in.NAME} is the bot of this job since 00:30.",
            "The server has not asked Telegram for its messages yet."])

    def test_a_role_is_chosen_with_what_it_means(self):
        choice = self.seen["choice"]
        self.assertEqual((choice["options"], choice["value"], choice["place"]),
                         (["Admin", "Subscriber", "Maintenance only"], "maintenance", True))
        self.assertEqual(choice["sees"],
                         [f"Maintenance only: {members.SEES['maintenance']}."])
        self.assertEqual(choice["then"], [f"Subscriber: {members.SEES['subscriber']}."])
        self.assertEqual(self.seen["stays"], [True, "subscriber"])
        self.assertIn(("Tom (@tom)", "Subscriber"), self.names("saved"))

    def test_whoever_wrote_is_let_in_and_goes_to_the_other_list(self):
        self.assertEqual(self.seen["lets"], "subscriber")
        self.assertIn(("Eve <i> (@eve)", "Subscriber"), self.names("let"))
        self.assertEqual((self.seen["let"]["wrote"], self.seen["let"]["heads"]),
                         ([], ["People", "Disconnect"]))

    def test_nobody_is_taken_off_without_a_question(self):
        tom = next(one for one in self.seen["asks"] if one["name"].startswith("Tom"))
        self.assertEqual((tom["asks"], tom["buttons"]), (
            ["Take them off this bot? It shows and tells them nothing any more."],
            ["Change role", "Take off", "Take off", "Cancel"]))
        kept, place = self.seen["kept"]
        self.assertEqual((len(kept), place), (4, "Take off"))
        self.assertEqual([name for name, _ in self.names("off")],
                         ["Maria (@maria)", "Ben", "Eve <i> (@eve)"])

    def test_the_bot_is_taken_away_after_a_question(self):
        [asks] = self.seen["leaves"]
        self.assertIn("Take this bot away from the job?", asks)
        self.assertEqual((self.seen["none"]["trouble"], len(self.seen["none"]["steps"])), ([], 3))
        self.assertIsNone(self.store.people.bot("acme"))
        self.assertFalse(people.token_file(self.dirs, "acme").exists())


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Ends(OfABot):
    """Connecting that comes to no end of its own: the network goes away and comes back, the person
    gives it up, nobody presses Start in time, and a command is faster."""

    STEPS = """
    async function connect() {
      byId("bot-token").value = /*TOKEN*/;
      await press("Connect");
      await comes("the waiting", "ul.people, h2");
    }
    await connect();
    await happens("away");
    await until("the trouble", function () {
      return said(room, ".trouble").join("").indexOf("cannot be reached") >= 0;
    });
    seen.away = view();
    await happens("back");
    await until("the end of it", function () { return !said(room, ".trouble").length; });
    seen.back = view();
    /* The view is left and comes again, and the server still waits. */
    await chosen("Settings");
    await chosen("Telegram");
    await comes("the view", "p");
    await sleep(500);
    seen.again = view();
    await comes("the question", ".person");
    /* The answer to a question that was on its way comes after the person has given it up. */
    let comesLate = null;
    late.wrote = new Promise(function (resolve) { comesLate = resolve; });
    await sleep(3000);
    await press("Stop waiting");
    await comes("the steps", ".steps");
    late = {};
    comesLate();
    await sleep(500);
    seen.canceled = view();

    await connect();
    await happens("passes");
    await comes("the steps", ".steps");
    seen.over = view();

    await connect();
    await happens("starts");
    await comes("a question", ".person");
    late.wrote = new Promise(function () { });
    await sleep(3000);
    await happens("connected");
    await press("Yes, that is me");
    await comes("the other bot", "h2");
    seen.faster = view();
    """

    @classmethod
    def away(cls):
        cls.there.stop()

    @classmethod
    def back(cls):
        cls.there.start()
        cls.starts()

    @classmethod
    def starts(cls):
        cls.there.writes(12, "/start", "Ben", "ben")

    @classmethod
    def passes(cls):
        cls.now += connecting.LASTS

    def test_a_network_that_is_away_is_said_and_the_waiting_goes_on(self):
        self.assertEqual(self.seen["away"]["buttons"], ["Stop waiting"])
        self.assertIn("Telegram cannot be reached", self.seen["away"]["trouble"][0])
        self.assertEqual(self.seen["back"]["trouble"], [])

    def test_the_server_waits_while_another_view_is_shown(self):
        self.assertEqual(self.seen["again"]["links"], [[LINK, LINK, "noopener"]])

    def test_giving_up_says_nothing_and_a_time_that_is_over_does(self):
        self.assertEqual((self.seen["canceled"]["trouble"], self.seen["over"]["trouble"]),
                         ([], [NOBODY]))
        for step in ("canceled", "over"):
            self.assertEqual(self.seen[step]["buttons"], ["Connect"])

    def test_a_command_that_was_faster_stays_and_the_page_says_so(self):
        faster = self.seen["faster"]
        self.assertEqual([one["name"] for one in faster["people"]], ["Maria (@maria)"])
        self.assertIn("no bot is being connected any more", faster["trouble"][0])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class OnlyReads(OfABot):
    """A sign-in that changes nothing, a job with a bot that fails later, and one without."""

    HAS = True
    READ_ONLY = True
    BUDGET = 400_000        # the page asks again after a minute, and that twice

    STEPS = """
    await comes("the bot", "h2");
    seen.well = view();
    seen.leads = Array.from(document.querySelectorAll("#view-telegram > p a")).filter(
      function (one) { return one.textContent === "Settings"; })[0].getAttribute("href");
    await happens("fails");
    await sleep(61000);
    seen.fails = view();
    await happens("loses");
    await sleep(61000);
    seen.lost = view();
    await job("globex");
    await comes("the command", ".command");
    seen.none = view();
    await press("Copy the command");
    seen.wrote = wrote;
    seen.sent = sent;
    """

    @classmethod
    def connected(cls):
        super().connected()
        cls.store.people.wrote("acme", 99, "", "")
        cls.store.people.well("acme")
        cls.listener = Listener(cls.store)
        cls.listener.job, cls.listener.fetches = "acme", "The server fetches <it>."
        cls.bots.add(live_bot.Calls(cls.listener))

    @classmethod
    def fails(cls):
        cls.now += 60
        cls.listener.fetches = ""
        cls.store.people.failed("acme", "Telegram cannot be reached: no network")
        cls.store.job_settings.change("acme", {"person": "Maria Santos"}, "command")

    @classmethod
    def loses(cls):
        people.token_file(cls.dirs, "acme").unlink()

    def test_it_shows_all_and_nothing_can_be_pressed(self):
        well = self.seen["well"]
        self.assertEqual((well["heads"], well["buttons"]), (["People", "Who wrote to it"], []))
        self.assertEqual(well["says"][1], "It works. Telegram last answered at 00:30.")
        self.assertEqual(well["wrote"][0]["name"], "Somebody without a name")
        self.assertEqual(self.seen["sent"], [])

    def test_the_speech_model_is_spoken_of_until_it_is_here(self):
        self.assertEqual(self.seen["well"]["says"][2], "The server fetches <it>.")
        self.assertEqual([says for says in self.seen["fails"]["says"]
                          if not says or "fetches" in says], [], "nor is there an empty line")

    def test_a_bot_without_a_name_to_listen_for_says_where_to_set_it(self):
        self.assertEqual(self.seen["well"]["says"][3:], [
            "JobOS does not know your name yet, so nobody can be told that it was said. Set it "
            "under Settings."])
        self.assertEqual(self.seen["leads"], "#job=acme&view=settings")
        self.assertNotIn("your name yet", " ".join(self.seen["fails"]["says"]), "one is set now")

    def test_a_bot_that_does_not_work_says_since_when_and_why(self):
        self.assertEqual(self.seen["fails"]["trouble"], [
            "It does not work since 00:31: Telegram cannot be reached: no network."])
        self.assertIn("its token is gone", self.seen["lost"]["trouble"][0])

    def test_a_job_without_one_has_the_command(self):
        none = self.seen["none"]
        self.assertEqual((none["command"], none["buttons"], none["steps"]),
                         (["jobos server bot connect globex"], ["Copy the command"], []))
        self.assertEqual(self.seen["wrote"], none["command"])


if __name__ == "__main__":
    unittest.main()
