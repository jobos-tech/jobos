"""The records of meetings that come by themselves, at `jobos hermes install`: the options
`--records` and `--deliver`, the one question at a terminal, the place that is held against what
Hermes lists, and the jobs that `jobos hermes remove` takes out. With the stand-in for the `hermes`
command that `tests/test_hermes_install.py` has."""

import contextlib
import io
import json
import os
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos import cli, hermes, hermes_plugin, hermes_records, setup
from jobos.hermes_plugin import following
from tests import test_care_agents_remove as removing
from tests import test_hermes_install as their
from tests import test_hermes_plugin_saved as saved

CHATS = {"telegram": [{"id": "-100777", "name": "Checkout", "type": "group"},
                      {"id": "123456", "name": "Ana", "type": "dm"}],
         "discord": [{"id": "9001", "name": "team", "type": "channel", "guild": "Globex"}],
         "ntfy": []}
"""What `hermes send --list --json` prints below `platforms`: the platforms that are set up, each
with the chats that the gateway has seen."""

SINCE = "from now on where a gateway runs, and otherwise from the gateway's next start on"
SENT = ("The record of each meeting is sent to {where} a few minutes after its end, and to no "
        f"other place, {SINCE}. `jobos hermes install acme --records off` ends it.")
COSTS = " Each record is one run of this agent's model, which reads the whole transcript."
KEPT = (f"The record of each meeting is written a few minutes after its end, {SINCE}, and sent to "
        "nobody. `jobos hermes install acme --deliver TARGET` names a place, and `jobos hermes "
        "install acme --records off` ends it.")
NOWHERE = (f"No record of a meeting is written soon after its end, {SINCE}. `jobos hermes install "
           "acme --records on --deliver TARGET` has each sent to you.")
UNSAID = ("Nobody has said yet whether this agent writes records by itself, so it writes none. "
          "`jobos hermes install acme --records on{evening}` has it write that of each meeting a "
          "few minutes after its end{day}. Each counts toward the plan or key with which it is "
          "signed in, and you read them on JobOS's page.")
UNNAMED = UNSAID.format(evening=" --evening 18:30", day=" and that of each day")
STAYS_OFF = ("No record of a meeting is written soon after its end: that is turned off, and `jobos "
             "hermes install acme --records on` turns it on.")
NOBODY = ("Meetings are not told: no gateway of this agent runs its scheduled jobs. `hermes -p "
          "default gateway install` has one start by itself.")
WHILE = ("Records are written only while Hermes's gateway runs: `hermes cron status` says whether "
         "it does.")


class Person(setup.Terminal):
    """The person at the keyboard, who gives these answers one after the other. What they were asked
    is in `asked`. No line is broken, however wide the terminal is."""

    def __init__(self, *answers):
        super().__init__()
        self.answers, self.asked = list(answers), []

    def interactive(self):
        return True

    def _rows(self, text):
        return [text]

    def answer(self, question):
        self.asked.append(question)
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer


class Screen(io.StringIO):
    """A terminal to print on."""

    def isatty(self):
        return True


class Asked:
    """Hermes as `jobos.hermes_records` asks it: with these `settings`, by their keys, and these
    chats, or with None as one that cannot list them. The plugin's own settings are `had`, and
    `stored` is what it lists of its keys and sign-ins."""

    def __init__(self, chats=None, had=None, stored=None, **settings):
        self.chats, self.settings = chats, settings | {f"{hermes.ENTRY}.settings": had}
        self.stored = stored

    def setting(self, key):
        return self.settings.get(key)

    def ask(self, *words, seconds=180):
        if words == ("auth", "list") and self.stored is not None:
            return self.stored
        if words != ("send", "--list", "--json") or self.chats is None:
            raise hermes.HermesFailed(words, "that did not work")
        return "a notice that Hermes prints first\n" + json.dumps({"platforms": self.chats},
                                                                  indent=2)


class Direct(unittest.TestCase):
    """`Meetings` without the command around it, for the agent in a home that is empty at first."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        # Else a Hermes of the person who runs the tests is looked at.
        self.enterContext(mock.patch.object(hermes, "LAUNCHED", self.home / "launched.plist"))

    def looks(self, seconds=0):
        """Have a scheduler of Hermes have looked at the jobs of the agent so long ago."""
        (self.home / "cron").mkdir(exist_ok=True)
        (self.home / "cron" / "ticker_heartbeat").write_text(
            f"{time.time() - seconds} {os.getpid()}")

    def meetings(self, records=None, deliver=None, had=None, chats=CHATS, **settings):
        """An install with these two options in an agent with these settings, once it is settled."""
        made = hermes_records.Meetings(Asked(chats, had, **settings), "jobos hermes install acme",
                                       None, records, deliver)
        self.assertEqual(made.settle(None), "")
        return made

    def said(self, *options, **settings):
        """What it says once everything is written."""
        return self.meetings(*options, **settings).said(SINCE, self.home)

    def refused(self, target, chats=CHATS):
        """The lines with which a place is refused."""
        made = hermes_records.Meetings(Asked(chats), "jobos hermes install acme", None, None,
                                       target)
        said = made.settle(None)
        self.assertTrue(said, "it was taken")
        return said.splitlines()

    def question(self, *answers, had=None, chats=CHATS, evening=None, **settings):
        """The question as a person reads it who gives these answers: the lines from its first to
        the last choice."""
        self.person = Person(*answers)
        self.made = hermes_records.Meetings(Asked(chats, had, **settings),
                                            "jobos hermes install acme", None, None, None,
                                            evening=evening)
        with mock.patch("builtins.input", self.person.answer), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(self.made.settle(self.person), "")
        self.assertEqual(self.person.answers, [], "a question was not asked")
        return out.getvalue().strip("\n").splitlines()


class Records(their.Install):
    """The computer of `tests/test_hermes_install.py`. The tests of that module are run there and
    not here a second time."""

    def setUp(self):
        super().setUp()
        self.lists(CHATS)

    def lists(self, chats):
        """Have Hermes list these chats, or with None be one that cannot."""
        path = self.root / "chats.json"
        path.unlink(missing_ok=True)
        if chats is not None:
            path.write_text(json.dumps({"platforms": chats}), encoding="utf-8")

    def install(self, *words, status=0):
        """What an install with these words prints beside the two lines about the tools."""
        code, out, err = self.run_command("hermes", "install", "acme", *words)
        self.assertEqual((code, err), (status, ""))
        return out.splitlines()[2:]

    def about_meetings(self, *words):
        return their.about_meetings(self.install(*words))

    def refused(self, *words):
        """What an install says that is refused. Nothing is copied and nothing is set."""
        before = self.sets() if (self.root / "calls.json").exists() else []
        code, out, err = self.run_command("hermes", "install", "acme", *words)
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(self.sets() if (self.root / "calls.json").exists() else [], before)
        self.assertFalse((self.root / "plugins").exists(), "the plugin was copied")
        return err

    def kept(self):
        """The two settings as Hermes keeps them."""
        kept = self.set_to()
        return kept.get("records", "never"), kept.get("deliver", "never")

    def reads(self):
        """What the plugin makes of the two settings, as Hermes gives them to it."""
        kept = hermes_plugin.SETTINGS | self.set_to()
        return following.is_on(kept["records"]), following.place(kept["deliver"])

    @contextlib.contextmanager
    def person(self, *answers):
        """A person at a terminal, on which everything is printed."""
        person, self.screen = Person(*answers), Screen()
        with mock.patch.object(setup, "Terminal", lambda: person), \
                mock.patch("builtins.input", person.answer):
            yield person

    def at_a_terminal(self, *words, answers=()):
        """An install at a terminal, with these answers. The lines that it prints."""
        with self.person(*answers) as person, contextlib.chdir(self.tmp), \
                contextlib.redirect_stdout(self.screen), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            code = cli.main(["hermes", "install", "acme", *words])
        self.assertEqual((code, err.getvalue()), (0, ""))
        self.assertEqual(person.answers, [], "a question was not asked")
        self.asked = person.asked
        return self.screen.getvalue().splitlines()


for _name in dir(their.Install):
    if _name.startswith("test_"):
        setattr(Records, _name, None)


class Table(Direct):
    """What the options make of the two settings, and what is said of it."""

    def test_what_each_option_makes_of_the_two_settings(self):
        """Each row of the table, from every state that there can be before."""
        never, on, off = {}, {"records": True}, {"records": False}
        for records, deliver, before, turned, sent in (
                (None, None, never, "never", "as before"), (None, None, on, True, "as before"),
                (None, None, off, False, "as before"),
                (None, "telegram", never, "on", "telegram"),
                (None, "telegram", on, True, "telegram"),
                (None, "telegram", off, False, "telegram"),
                (None, "local", never, "never", "local"), (None, "local", on, True, "local"),
                (None, "local", off, False, "local"),
                ("on", None, never, "on", "as before, or local"),
                ("on", None, off, "on", "as before, or local"),
                ("off", None, never, "off", "as before"), ("off", None, on, "off", "as before"),
                ("on", "inbox", off, "on", "inbox"), ("off", "inbox", on, "off", "inbox"),
                ("off", "inbox", never, "off", "inbox"),
                ("on", "local", never, "on", "local")):
            for place in ("never", "", "discord", "local"):
                with self.subTest(records=records, deliver=deliver, before=before, place=place):
                    had = before | ({} if place == "never" else {"deliver": place})
                    kept = had | self.meetings(records, deliver, had=had or None).values()
                    stands = {"as before": place,
                              "as before, or local": "local" if place in ("never", "") else place
                              }.get(sent, sent)
                    self.assertEqual((kept.get("records", "never"), kept.get("deliver", "never")),
                                     (turned, stands))

    def test_the_place_is_written_before_the_records_are_turned_on(self):
        """The plugin reads the settings while the command writes them, one after the other."""
        self.assertEqual(list(self.meetings(None, "telegram").values()), ["deliver", "records"])

    def test_what_is_sent_where_is_said_with_what_ends_it(self):
        for target, where in (("telegram", "`telegram`"),
                              ("telegram:123456", "Ana (dm) on telegram"),
                              ("telegram:123456:17", "`telegram:123456:17`"),
                              ("Telegram:-100777", "Checkout (group) on telegram"),
                              ("discord:#team", "team (channel) on discord"),
                              ("inbox", "the Inbox of Hermes's desktop and web application"),
                              ("telegram,discord", "`telegram,discord`"), ("all", "`all`")):
            with self.subTest(target=target):
                self.assertEqual(self.said("on", target),
                                 [SENT.format(where=where) + COSTS, NOBODY])
        self.assertEqual(self.said("on"), [KEPT + COSTS, NOBODY])

    def test_the_line_about_the_gateway_is_true_of_the_moment(self):
        on = {"records": True, "deliver": "telegram"}
        for seconds, says in ((0, WHILE), (190, WHILE), (3600, NOBODY)):
            with self.subTest(seconds=seconds):
                self.looks(seconds)
                self.assertEqual(self.said(None, "telegram")[1:], [says])
                # Nothing is said of what an install leaves alone, but for a gateway that does not
                # run.
                self.assertEqual(self.said(had=on), [NOBODY] if says is NOBODY else [])
        self.assertEqual(self.said("off", had=on), [NOWHERE])
        self.assertEqual(self.said(had={"records": False}), [])

    def test_a_delivery_for_records_that_are_off_leaves_them_off_and_says_so(self):
        off = {"records": False}
        self.assertEqual(self.said(None, "telegram", had=off), [STAYS_OFF])
        self.assertEqual(self.said(None, "local", had=off), [])

    def test_records_that_nobody_has_turned_on_are_told_with_what_does(self):
        self.assertEqual(self.said(), [UNNAMED])
        self.assertEqual(self.said(None, "local"), [])

    def test_a_setting_by_hand_that_names_no_place_is_told(self):
        for deliver, holds in (("origin", "`origin`, which names no place"), ("", "empty"),
                               (None, "empty"), (["telegram"], "`['telegram']`, which names no "
                                                               "place")):
            with self.subTest(deliver=deliver):
                self.assertEqual(self.said(had={"records": True, "deliver": deliver}), [
                    f"No record of a meeting is written soon after its end: the setting `deliver` "
                    f"is {holds}. `jobos hermes install acme --deliver TARGET` names one."])


class Place(Direct):
    """A target with a slip of the pen is refused by nobody else: Hermes makes the job, and the run
    ends without its message and without a word to anybody."""

    def test_a_place_that_hermes_does_not_list_is_refused_with_the_places_that_it_lists(self):
        for target, named in (("telegram:12345", "telegram:12345"), ("telegramm", "telegramm"),
                              ("slack:C0B0", "slack:C0B0"), ("discord:#teams", "discord:#teams"),
                              ("telegram:1234567", "telegram:1234567"),
                              ("telegram,slack", "slack"), ("telegram:Anna", "telegram:Anna"),
                              ("Local", "Local")):
            with self.subTest(target=target):
                self.assertEqual(self.refused(target), [
                    f"Hermes lists no `{named}` for this agent, and nobody would be told of a "
                    "record that did not arrive there. So nothing was changed. It lists:",
                    "  telegram:123456   Ana (dm)", "  telegram:-100777  Checkout (group)",
                    "  discord:9001      team (channel)", "  ntfy              its home channel",
                    "A chat is listed once the gateway has seen it. `inbox` and `off` are taken as "
                    "well."])

    def test_a_place_that_it_lists_is_taken_in_each_way_to_write_it(self):
        for target in ("telegram", "Telegram", "telegram:123456", "telegram:123456:17",
                       "telegram:ana", "discord:#team", "discord:Team", "discord:9001",
                       "discord:Globex/team", "inbox", "Inbox", "all", "bot-chat",
                       "bot-chat:acme-agent", "room:lab@acme-agent", "local", "telegram,inbox"):
            with self.subTest(target=target):
                made = self.meetings("on", target)
                self.assertEqual(made.values()["deliver"], target)
                self.assertNotIn("could check", " ".join(made.said(SINCE, self.home)))

    def test_a_platform_without_a_known_chat_is_taken_by_its_name_and_that_is_said(self):
        for target in ("ntfy", "ntfy:records", "telegram,ntfy:records"):
            with self.subTest(target=target):
                self.assertIn(
                    f"Hermes lists no chat of `{target.split(',')[-1]}`, so nobody could check "
                    "whether a message arrives there.", self.said(None, target))

    def test_a_hermes_that_does_not_list_its_chats_lets_every_target_through_and_that_is_said(self):
        for chats in (None, 3, [], {"telegram": 3}, {"telegram": [3]}):
            with self.subTest(chats=chats):
                self.assertIn("Hermes did not say which chats it knows, so nobody could check "
                              "whether a message arrives at `slack:C0B0`.",
                              self.said(None, "slack:C0B0", chats=chats))
                self.assertNotIn("could check", " ".join(self.said(None, "inbox", chats=chats)))

    def test_a_place_from_before_is_looked_for_when_the_records_are_turned_on(self):
        """It can be there for the day's record alone, from a time when nobody looked."""
        made = hermes_records.Meetings(Asked(CHATS, {"deliver": "telegram:12345"}),
                                       "jobos hermes install acme", None, "on", None)
        self.assertEqual(made.settle(None).splitlines()[0], (
            "Hermes lists no `telegram:12345` for this agent, and nobody would be told of a record "
            "that did not arrive there. So nothing was changed. The setting `deliver` names that "
            "place from before, and `jobos hermes install acme --records on --deliver TARGET` "
            "names another. It lists:"))
        for deliver, chats, says in (
                ("telegram:123456", CHATS, "is sent to Ana (dm) on telegram a few minutes after"),
                ("ntfy:records", CHATS, "Hermes lists no chat of `ntfy:records`, so nobody"),
                ("slack:C0B0", None, "Hermes did not say which chats it knows, so nobody")):
            with self.subTest(deliver=deliver):
                said = " ".join(self.said("on", had={"deliver": deliver}, chats=chats))
                self.assertIn(says, said)
                self.assertEqual("could check" in said, deliver != "telegram:123456")

    def test_a_place_that_is_gone_keeps_nobody_from_turning_the_records_off(self):
        gone = {"records": True, "deliver": "telegram:12345"}
        self.assertEqual(self.said("off", had=gone), [NOWHERE])
        self.assertEqual(self.meetings(had=gone).listed, None, "an install without a word asks")

    def test_nothing_is_promised_of_a_place_that_nobody_could_check(self):
        """Hermes can send elsewhere than the target says: its gateway sends what is for ntfy to the
        one topic that it is set up with."""
        for target, chats, sure in (("telegram", CHATS, True), ("inbox", None, True),
                                    ("ntfy:records", CHATS, False), ("telegram", None, False)):
            with self.subTest(target=target, sure=sure):
                said = " ".join(self.said(None, target, chats=chats))
                self.assertEqual("and to no other place" in said, sure)

    def test_a_hermes_without_a_platform_says_how_one_is_set_up(self):
        self.assertEqual(self.refused("telegram", chats={})[1:], [
            "It lists none: `hermes gateway setup` sets one up. `inbox` and `off` are taken as "
            "well."])

    def test_the_name_of_a_chat_moves_no_cursor_and_fills_no_screen(self):
        """Whoever opens a chat gives it its name."""
        lines = self.refused("slack", chats={"telegram": [
            {"id": "5", "name": "A\x1b[2J\n b\r" + "c" * 200, "type": "dm"},
            {"id": "6", "name": None}, {"id": 7, "name": "Seven"}, {"name": "no id"},
            {"id": "8 9", "name": "two words"}, {"id": "a,b", "name": "a list"}]})
        self.assertEqual(lines[1:-1], [
            "  telegram:5  A[2J b " + "c" * 50 + "... (dm)", "  telegram:6  6",
            "  telegram:7  Seven"])

    def test_a_long_list_is_cut_and_the_command_for_all_of_it_named(self):
        for known, shown, more in ((12, 12, None), (13, 11, "  and 2 more"),
                                   (30, 11, "  and 19 more")):
            with self.subTest(known=known):
                lines = self.refused("slack", chats={"telegram": [
                    {"id": str(number), "name": f"Chat {number}", "type": "group"}
                    for number in range(known)]})[1:-1]
                self.assertEqual(sum(line.startswith("  telegram:") for line in lines), shown)
                self.assertEqual(lines[shown:], [] if more is None else [
                    f"{more}, which `hermes send --list` shows"])

    def test_hermes_is_not_waited_for_long(self):
        """An install goes on without the list."""
        waited = []

        def ask(self, *words, seconds=180):
            waited.append((words, seconds))
            raise hermes.HermesFailed(words, "timed out")

        with mock.patch.object(hermes.Hermes, "ask", ask):
            self.assertIsNone(hermes_records.chats(hermes.Hermes(["hermes"])))
        self.assertEqual(waited, [(("send", "--list", "--json"), 20)])


class Question(Direct):
    """The one question, with what each answer sets and what is said after it."""

    OWN = {"provider": "openai", "default": "gpt-6.2-sol"}
    WHAT = ("This agent can write records by itself: of each meeting a few minutes after its end, "
            "with what was decided and who does what, and of each day at 18:30. You read them on "
            "JobOS's page. For each its model{model} reads the whole transcript, and for a day "
            "what stood on the screens. Each counts toward the plan or key with which the agent is "
            "signed in.{first} After a yes Hermes runs in the background, now and after each "
            "login.")
    MEETINGS = ("This agent can write records by itself: of each meeting a few minutes after its "
                "end, with what was decided and who does what. You read them on JobOS's page. For "
                "each its model reads the whole transcript. Each counts toward the plan or key "
                "with which the agent is signed in. After a yes Hermes runs in the background, now "
                "and after each login.")
    ASKS = ["Shall it write them?", "  1  Yes.", "  2  Yes, and send each to me.", "  3  No."]
    WHERE = ["Where shall each record be sent?", "  1  telegram: Ana (dm)",
             "  2  telegram: Checkout (group)", "  3  discord: team (channel)",
             "  4  ntfy: its home channel",
             "  5  inbox: the Inbox of Hermes's desktop and web application",
             "  6  nobody: they are written, and you read them on the page"]
    WRITES = ("This agent writes the record of each meeting a few minutes after its end, and that "
              "of each day at 18:30. You read them on JobOS's page (`jobos server page --open`).")
    CHANGES = ("This changes it: jobos hermes install acme --records on|off --evening HH:MM|off "
               "--deliver TARGET|off")

    def test_it_says_what_is_written_when_where_it_is_read_and_what_it_costs(self):
        lines = self.question("1", model=self.OWN)
        self.assertEqual(lines, [self.WHAT.format(model=" (openai, gpt-6.2-sol)", first=""),
                                 *self.ASKS])
        self.assertEqual(self.person.asked, ["Your choice [3]: "], "Enter takes the no")

    def test_a_yes_has_both_written_for_the_page_and_sent_to_nobody(self):
        self.question("1")
        self.assertEqual(self.made.values(),
                         {"evening": "18:30", "deliver": "local", "records": "on"})
        self.assertEqual(self.made.said(SINCE, self.home), [self.WRITES, self.CHANGES])

    def test_a_yes_that_has_each_sent_shows_the_places_that_hermes_lists(self):
        for answer, kept, sent in (
                ("1", "telegram:123456", " Each is sent to Ana (dm) on telegram as well."),
                ("4", "ntfy", " Each is sent to `ntfy` as well."),
                ("5", "inbox", " Each is sent to the Inbox of Hermes's desktop and web "
                               "application as well."),
                ("6", "local", ""), ("", "local", "")):
            with self.subTest(answer=answer):
                lines = self.question("2", answer)
                self.assertEqual([line for line in lines if line][-7:], self.WHERE)
                self.assertEqual(self.person.asked, ["Your choice [3]: ", "Your choice [6]: "])
                self.assertEqual(self.made.values(),
                                 {"evening": "18:30", "deliver": kept, "records": "on"})
                said = self.made.said(SINCE, self.home)
                self.assertEqual((said[0], said[-1]), (self.WRITES + sent, self.CHANGES))
        self.question("2", "4")
        self.assertIn("Hermes lists no chat of `ntfy`, so nobody could check whether a message "
                      "arrives there.", self.made.said(SINCE, self.home))

    def test_a_no_turns_nothing_on_and_names_the_command_that_does(self):
        for answer in ("3", ""):
            with self.subTest(answer=answer):
                self.question(answer)
                self.assertEqual(self.made.values(), {"records": "off"})
                self.assertEqual(self.made.said(SINCE, self.home), [
                    "This agent writes no record by itself.",
                    "This changes it: jobos hermes install acme --records on --evening 18:30"])

    def test_nothing_is_asked_where_the_records_were_set_or_an_option_says_it(self):
        """Also after a no, which is kept as an answer."""
        for records in (True, False, "on", "off", 1, ""):
            with self.subTest(records=records):
                self.assertEqual(self.question(had={"records": records}), [])
        for records, deliver in (("off", None), ("on", None), (None, "telegram"), (None, "local")):
            with self.subTest(records=records, deliver=deliver):
                made = hermes_records.Meetings(Asked(CHATS), "again", None, records, deliver)
                person = Person("1")
                with mock.patch("builtins.input", person.answer):
                    self.assertEqual(made.settle(person), "")
                self.assertEqual(person.asked, [])

    def test_of_a_day_that_was_said_already_nothing_is_asked_and_nothing_is_set(self):
        """By the option beside the question, or by an install before this one."""
        for option, had in (("19:00", None), ("off", None), (None, {"evening": "19:00"}),
                            (None, {"evening": ""})):
            with self.subTest(option=option, had=had):
                lines = self.question("1", had=had, evening=option)
                self.assertEqual(lines[0], self.MEETINGS)
                self.assertEqual(self.made.values(), {"deliver": "local", "records": "on"})
                self.assertEqual(self.made.said(SINCE, self.home)[0], self.WRITES.replace(
                    ", and that of each day at 18:30", ""))
                self.question("3", had=had, evening=option)
                self.assertEqual(self.made.said(SINCE, self.home), [
                    "No record of a meeting is written soon after its end: the daily pass writes "
                    "it." if "19:00" in (option, (had or {}).get("evening")) else
                    "This agent writes no record by itself.",
                    "This changes it: jobos hermes install acme --records on"])
                self.question(EOFError(), had=had, evening=option)
                self.assertEqual(self.made.said(SINCE, self.home),
                                 [UNSAID.format(evening="", day="")])

    def test_a_place_that_was_set_before_stays_and_stands_first(self):
        for deliver, called, first in (
                ("discord:9001", "team (channel) on discord", "discord: team (channel)"),
                ("discord:#Team", "team (channel) on discord", "discord: team (channel)"),
                ("slack:C0B0", "`slack:C0B0`", "slack:C0B0"),
                ("inbox", "the Inbox of Hermes's desktop and web application",
                 "inbox: the Inbox of Hermes's desktop and web application"),
                ("telegram", "`telegram`", "telegram")):
            with self.subTest(deliver=deliver):
                lines = self.question("1", had={"deliver": deliver})
                self.assertEqual(lines[2],
                                 f"  1  Yes. Each is sent to {called}, as was set before.")
                self.assertEqual(self.made.values(), {"evening": "18:30", "records": "on"})
                self.assertIn(f" Each is sent to {called} as well.",
                              self.made.said(SINCE, self.home)[0])
                places = [line for line in self.question("2", "1", had={"deliver": deliver})
                          if line][5:]
                self.assertEqual(places[1], f"  1  {first}, where the day's record goes")
                for named in ("team (channel)", "the Inbox of"):
                    self.assertEqual(sum(named in line for line in places), 1)
                self.assertEqual(self.made.values(), {"evening": "18:30", "deliver": deliver,
                                                      "records": "on"})
        for deliver in ("local", "origin", ""):
            with self.subTest(deliver=deliver):
                self.assertEqual(self.question("1", had={"deliver": deliver})[1:], self.ASKS)
                self.assertEqual(self.made.values()["deliver"], "local")

    def test_a_hermes_that_lists_no_place_or_does_not_say_is_offered_none(self):
        for chats in ({}, None):
            with self.subTest(chats=chats):
                self.assertEqual(self.question("1", chats=chats)[1:],
                                 ["Shall it write them?", "  1  Yes.", "  2  No."])
                self.assertEqual(self.made.values(),
                                 {"evening": "18:30", "deliver": "local", "records": "on"})
                self.question("", chats=chats)
                self.assertEqual(self.made.values(), {"records": "off"})

    def test_the_places_are_twelve_choices_at_the_most(self):
        for known, more in ((10, None), (11, 1), (30, 20)):
            with self.subTest(known=known):
                lines = self.question("2", "12", chats={"telegram": [
                    {"id": str(number), "name": f"Chat {number}",
                     "type": "dm" if number == 7 else "group"} for number in range(known)]})
                self.assertEqual(lines[-12], "  1  telegram: Chat 7 (dm)")
                self.assertEqual(lines[-13], "Where shall each record be sent?")
                self.assertEqual(lines[-14], "" if more is None else (
                    f"Hermes lists {more} more chats: `hermes send --list` shows them, and `jobos "
                    "hermes install acme --deliver TARGET` names one."))
                self.assertEqual(self.made.values()["deliver"], "local")

    def test_whose_model_reads_the_transcript(self):
        """That of scheduled runs, and the agent's own where none is set for them."""
        for cron, model, said in (
                (None, self.OWN, "openai, gpt-6.2-sol"),
                ({"model": "", "model_provider": ""}, self.OWN, "openai, gpt-6.2-sol"),
                ({"model": "small", "model_provider": "local"}, self.OWN, "local, small"),
                ({"model": "small"}, self.OWN, "openai, small"),
                (None, {"provider": "openai"}, "openai"),
                (None, {"provider": "openai", "default": "m\x1b[2J\n"}, "openai, m[2J")):
            with self.subTest(cron=cron, model=model):
                self.assertEqual(self.question("", cron=cron, model=model)[0],
                                 self.WHAT.format(model=f" ({said})", first=""))

    def test_none_is_named_where_no_provider_is(self):
        """Hermes takes what it finds then. The model in its settings is the one with which its
        makers ship it, and nobody may ever have paid for that one."""
        for cron, model in ((None, None), (3, 3), (None, {"provider": 3}), ({}, {}),
                            (None, {"provider": "auto", "default": "a-maker/a-model"}),
                            (None, {"provider": " AUTO", "default": "a-model"}),
                            (None, "a-model"), ({"model": "small"}, {"provider": "auto"})):
            with self.subTest(cron=cron, model=model):
                self.assertEqual(self.question("", cron=cron, model=model, stored="a (1 "
                                               "credentials):\n  #1  A_KEY api_key id=1\n")[0],
                                 self.WHAT.format(model="", first=""))
                self.assertFalse(self.made.unsigned)

    def test_an_agent_without_an_account_is_said_to_need_one_first(self):
        self.assertEqual(self.question("1", model={"provider": "auto", "default": "a-model"},
                                       stored="\n")[0],
                         self.WHAT.format(model="", first=" None is set yet, and no record comes "
                                                          "before `jobos hermes sign-in`."))
        self.assertTrue(self.made.unsigned)

    def test_the_question_is_as_short_as_six_lines_of_a_narrow_terminal(self):
        for model, stored in ((self.OWN, None), ({"provider": "auto"}, "")):
            with self.subTest(model=model):
                said = self.question("", model=model, stored=stored)[0]
                self.assertLessEqual(len(textwrap.wrap(said, 80)), 6)

    def test_a_question_without_an_answer_turns_nothing_on_and_is_asked_again(self):
        for answers in ((EOFError(),), ("2", EOFError())):
            with self.subTest(answers=answers):
                self.question(*answers)
                self.assertEqual(self.made.values(), {})
                self.assertEqual(self.made.said(SINCE, self.home), [UNNAMED])


class Options(Records):
    def test_records_off_written_by_the_install_reads_as_off_in_the_plugin(self):
        """Hermes makes the false value of the word, and a plugin that asked whether the setting is
        the text `off` would turn the records on."""
        for word, on in (("On", True), ("off", False)):
            with self.subTest(word=word):
                said = self.about_meetings("--records", word, "--deliver", "telegram")
                self.assertEqual(said[0], SENT.format(where="`telegram`") + COSTS if on
                                 else NOWHERE)
                self.assertIs(self.set_to()["records"], on, "the stand-in keeps the word itself")
                self.assertEqual(self.reads(), (on, "telegram"))

    def test_another_word_than_on_and_off_is_wrong_usage(self):
        for word in ("yes", "no", "true", "1", "", "on ", "none"):
            with self.subTest(word=word):
                self.assertEqual(self.refused("--records", word), "jobos: --records takes the word "
                                 f"on or off, and not {word!r}.\n")
        self.assertFalse((self.root / "calls.json").exists(), "Hermes was asked")

    def test_the_place_is_written_before_the_records_are_turned_on(self):
        """The plugin reads the settings while the command writes them, one after the other."""
        self.install("--deliver", "telegram")
        self.assertEqual([key.rsplit(".", 1)[1] for key, _ in self.sets()][-2:],
                         ["deliver", "records"])

    def test_a_place_that_hermes_does_not_list_is_refused_before_anything_is_changed(self):
        self.assertIn("Hermes lists no `telegram:12345` for this agent",
                      self.refused("--deliver", "telegram:12345"))

    def test_origin_is_refused_at_the_install(self):
        for target in ("origin", "Origin", "telegram,origin", "origin,inbox"):
            with self.subTest(target=target):
                self.assertEqual(
                    self.refused("--deliver", target),
                    "jobos: --deliver does not take `origin`. A job of JobOS is made in no chat, "
                    "and for `origin` Hermes then chooses a place by itself. Name the place, such "
                    "as telegram, telegram:123456 or inbox.\n")
        self.assertFalse((self.root / "calls.json").exists(), "Hermes was asked")

    def test_an_empty_setting_sends_nothing(self):
        """Nobody has named a place there, whatever the setting `records` holds."""
        self.assertEqual(self.about_meetings(), [UNNAMED])
        self.assertEqual(self.reads(), (False, ""))
        self.assertEqual(self.about_meetings("--records", "on"), [KEPT + COSTS, NOBODY])
        self.assertEqual(self.reads(), (True, "local"))

    def test_the_commands_name_the_agent_that_was_named(self):
        self.lists(None)
        said = " ".join(self.install("--profile", "acme-agent", "--deliver", "inbox"))
        self.assertIn("`jobos hermes install acme --profile acme-agent --records off` ends it",
                      said)

    def test_hermes_that_does_not_say_what_is_set_ends_the_install_before_it_begins(self):
        with mock.patch.dict("os.environ",
                             {"FAKE_HERMES_FAILS": "config get plugins.entries.jobos.settings"}):
            code, out, err = self.run_command("hermes", "install", "acme", "--deliver", "inbox")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("that did not work", err)
        self.assertFalse((self.root / "plugins").exists())

    def test_an_update_turns_nothing_on(self):
        self.install()
        before = (self.root / "set.json").read_bytes()
        [agent] = hermes.known_agents(self.dirs)
        hermes.refresh(self.dirs, agent)
        self.assertEqual((self.root / "set.json").read_bytes(), before)
        self.assertEqual(self.reads(), (False, ""))


class Terminal(Records):
    """The question in the whole command."""

    def test_the_answer_is_written_and_said_and_nobody_is_asked_again(self):
        printed = self.at_a_terminal("--evening", "19:00", answers=["2", "1"])
        self.assertEqual(self.asked, ["Your choice [3]: ", "Your choice [6]: "])
        self.assertEqual((self.kept(), self.set_to()["evening"]),
                         ((True, "telegram:123456"), "19:00"))
        self.assertEqual(printed[-3:], [
            f"{Question.WRITES.replace(', and that of each day at 18:30', '')} Each is sent to Ana "
            "(dm) on telegram as well.", Question.CHANGES,
            "Hermes runs in the background now, and starts by itself after each login."])
        self.assertTrue(any(line.startswith("The day's record is sent to `telegram:123456` when a "
                                            "daily pass is done") for line in printed), printed)
        self.assertEqual(self.at_a_terminal()[2:], [])

    def test_a_yes_turns_both_on_and_is_all_that_is_said(self):
        printed = self.at_a_terminal(answers=["1"])
        self.assertEqual((self.kept(), self.set_to()["evening"], self.reads()),
                         ((True, "local"), "18:30", (True, "local")))
        self.assertEqual(printed[-3:-1], [Question.WRITES, Question.CHANGES])
        self.assertNotIn("daily pass is done", " ".join(printed))

    def test_a_no_is_kept_as_an_answer(self):
        self.assertEqual(self.at_a_terminal(answers=[""])[-2], "This agent writes no record by "
                                                               "itself.")
        self.assertEqual((self.kept(), self.reads()), ((False, "never"), (False, "")))
        self.assertNotIn("evening", self.set_to())
        self.assertEqual(len(self.at_a_terminal()), 2)

    def test_behind_the_answer_it_says_how_long_hermes_takes(self):
        """Each setting is a start of Hermes. On Windows nothing moved on the screen for a minute
        and a half after the yes, which looks like a command that hangs."""
        said = self.at_a_terminal(answers=[""])
        self.assertTrue(said[said.index(hermes.TAKES_LONG) + 1].startswith("The Hermes agent at "))
        self.assertNotIn(hermes.TAKES_LONG, self.at_a_terminal(), "nothing was asked")

    def test_without_a_terminal_nothing_is_asked_and_nothing_is_turned_on(self):
        """Without a terminal at either end. The question would go into a file, and the command
        would wait for its answer."""
        with self.person() as person:
            self.assertEqual(self.about_meetings(), [UNNAMED])
        self.assertEqual(person.asked, [])
        self.assertEqual(self.kept(), ("never", "never"))
        with mock.patch.object(Screen, "isatty", lambda self: True), self.person() as person, \
                mock.patch.object(Person, "interactive", lambda self: False):
            self.at_a_terminal()
        self.assertEqual(self.kept(), ("never", "never"))

    def test_whoever_ends_the_command_at_the_question_has_changed_nothing(self):
        with self.person(KeyboardInterrupt()), contextlib.chdir(self.tmp), \
                contextlib.redirect_stdout(self.screen), \
                contextlib.redirect_stderr(io.StringIO()):
            try:
                self.assertNotEqual(cli.main(["hermes", "install", "acme"]), 0)
            except KeyboardInterrupt:
                pass
        self.assertFalse([call for call in self.calls() if "set" in call or "enable" in call])
        self.assertFalse((self.root / "plugins").exists(), "the plugin was copied")


class Removed(removing.Stock):
    """`jobos hermes remove`, with the jobs that wait for their minute. Hermes ends the run of a job
    that is removed, so one in work stays, and it ends as a run without its tools."""

    CLAIM = {"at": "2026-03-14T11:00:53+00:00", "by": "host:105144"}

    def jobs(self, home, *waiting, **more):
        """Have the agent have these jobs that wait, one in work and one that is over. Of that one
        Hermes has saved the answer, and those of two that it has taken off its list since."""
        job = {"skills": ["jobos:meeting"], "repeat": {"times": 1, "completed": 0},
               "state": "scheduled", "owner_plugin": "jobos", "name": "Meeting of 11:30 to 11:59"}
        jobs = [{**job, "id": name} for name in waiting] + [
            {**job, "id": "in-work", "run_claim": self.CLAIM},
            {**job, "id": "over", "state": "completed"}]
        (home / "cron").mkdir(exist_ok=True)
        (home / "cron" / "jobs.json").write_text(json.dumps({"jobs": jobs}), encoding="utf-8")
        # The stand-in keeps its jobs in a file of its own.
        self.write(home, "cron.json", [removing.EVENING, removing.MINE, *jobs])
        asked = following.ASKED.format(id="20260314T1030-b6fa", first="11:30", last="11:59")
        for name, text in (("over", saved.run_of(job["name"], asked)),
                           ("older", saved.run_of(job["name"], asked)),
                           ("oldest", saved.run_of(f"{job['name']}, so far", asked)),
                           (removing.MINE["id"], saved.run_of("backup", "Make a copy."))):
            (home / "cron" / "output" / name).mkdir(parents=True, exist_ok=True)
            (home / "cron" / "output" / name / "2026-03-14_12-02-11.md").write_text(text)

    def left(self, home):
        return [job["id"] for job in self.read(home, "cron.json")]

    def saved(self, home):
        return sorted(os.listdir(home / "cron" / "output"))

    def test_remove_takes_the_jobs_of_meetings_that_have_not_begun(self):
        home = self.install("--deliver", "inbox")
        self.jobs(home, "waits", "waits-too")
        code, out, err = self.remove()
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.left(home), [removing.MINE["id"], "in-work"])
        self.assertIn(f"2 jobs of the Hermes agent at {home} that were to write the record of a "
                      "meeting are removed. They had not begun.\n", out)
        self.assertEqual([call[2:] for call in self.calls()][-4:],
                         [["cron", "remove", "jobos-evening"], ["cron", "remove", "waits"],
                          ["cron", "remove", "waits-too"], ["cron", "remove", "over"]])

    def test_remove_takes_what_hermes_had_saved_of_the_runs_that_are_over(self):
        home = self.install()
        self.jobs(home)
        code, out, err = self.remove()
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.saved(home), [removing.MINE["id"]])
        self.assertIn(
            f"1 job of the Hermes agent at {home} that had run to write the record of a meeting is "
            "removed, and with it what Hermes had saved of its answer.\n", out)
        self.assertIn(f"What Hermes had saved of 2 earlier runs for JobOS is removed from "
                      f"{home / 'cron' / 'output'}.\n", out)
        self.assertNotIn("had not begun", out)

    def test_a_run_at_work_stays_and_the_command_for_later_is_named(self):
        home = self.install()
        self.jobs(home)
        self.assertIn(
            f"A run to write the record of a meeting is at work in the Hermes agent at {home}, so "
            "its job stays. Once it has ended, `hermes -p default cron remove in-work` removes it "
            "with what Hermes saves of its answer.\n", self.remove()[1])

    def test_a_job_that_hermes_or_the_person_has_paused_goes_too(self):
        home = self.install()
        self.jobs(home, "one", "two")
        kept = json.loads((home / "cron" / "jobs.json").read_text())["jobs"]
        kept[0] |= {"state": "paused"}
        kept[1] |= {"state": "paused", "last_run_at": "2026-03-14T11:00:53+00:00",
                    "repeat": {"times": 1, "completed": 1}}
        kept[2] |= {"run_claim": None, "repeat": {"times": 1, "completed": 1}}
        (home / "cron" / "jobs.json").write_text(json.dumps({"jobs": kept}), encoding="utf-8")
        out = self.remove()[1]
        self.assertEqual(self.left(home), [removing.MINE["id"], "in-work"])
        self.assertIn("1 job of the Hermes agent at", out)
        self.assertIn("is removed. It had not begun.", out)
        self.assertIn("2 jobs of the Hermes agent at", out)
        self.assertIn("are removed, and with them what Hermes had saved of their answers.", out)

    def test_one_job_is_named_as_one_and_none_not_at_all(self):
        home = self.install()
        self.jobs(home, "waits")
        self.assertIn(f"1 job of the Hermes agent at {home} that was to write the record of a "
                      "meeting is removed. It had not begun.\n", self.remove()[1])
        self.jobs(self.install())
        self.assertNotIn("had not begun", self.remove()[1])

    def test_a_job_that_began_meanwhile_is_nothing_to_say(self):
        home = self.install()
        self.jobs(home, "waits", "gone")
        self.write(home, "cron.json", [job for job in self.read(home, "cron.json")
                                       if job["id"] != "gone"])
        code, out, err = self.remove()
        self.assertEqual((code, err), (0, ""))
        self.assertIn("1 job of the Hermes agent", out)

    def test_what_cannot_be_removed_is_named(self):
        home = self.install()
        self.jobs(home, "waits")
        with mock.patch.dict("os.environ", {"FAKE_HERMES_FAILS": "cron remove"}):
            code, out, err = self.remove()
        self.assertEqual(code, 1)
        for name in ("waits", "over"):
            self.assertIn(f"The job `{name}` of the Hermes agent at {home}, made to write the "
                          "record of a meeting, is still there: ", err)
        self.assertEqual(self.saved(home), [removing.MINE["id"]], "the answers went all the same")

    def test_an_answer_that_cannot_be_removed_is_named(self):
        home = self.install()
        self.jobs(home)
        with mock.patch.object(hermes.hermes_plugin.saved, "drop",
                               side_effect=PermissionError(13, "in use")):
            code, out, err = self.remove()
        self.assertEqual(code, 1)
        self.assertIn("jobos: What Hermes had saved of runs for JobOS is still in "
                      f"{home / 'cron' / 'output'}: [Errno 13] in use\n", err)
        self.assertNotIn("earlier run", out)

    def test_without_the_command_the_jobs_that_wait_are_named(self):
        """Where Hermes is gone, its file is all that tells of them."""
        home = self.install()
        self.jobs(home, "waits", "waits-too")
        [agent] = hermes.known_agents(self.dirs)
        with mock.patch.object(hermes, "program", lambda: None):
            done, left = hermes.remove(self.dirs, agent)
        self.assertEqual(self.saved(home), [removing.MINE["id"]])
        self.assertIn(f"What Hermes had saved of 3 earlier runs for JobOS is removed from "
                      f"{home / 'cron' / 'output'}.", done)
        self.assertEqual(left[1:], [
            f"The job `{name}` of the Hermes agent at {home}, made to write the record of a "
            "meeting, is still there." for name in ("waits", "waits-too")])


if __name__ == "__main__":
    unittest.main()
