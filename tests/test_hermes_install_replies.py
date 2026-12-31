"""The replies that an agent drafts, at `jobos hermes install`: the option `--replies` beside
`--deliver` and `--records`, what is said of them, the question once it is offered, and the jobs
that `jobos hermes remove` takes out. With the stand-in for the `hermes` command that
`tests/test_hermes_install.py` has."""

import contextlib
import io
import json
import os
import time
import unittest
from unittest import mock

from jobos import cli, hermes, hermes_plugin, hermes_records, hermes_replies, replies_place
from jobos.hermes_plugin import replies as plugin
from tests import test_hermes_install_records as records
from tests.test_hermes_install_records import CHATS, SINCE, Asked
from tests.test_replies_place_question import Keyboard
from tests.test_server_tasks import delivery

AGAIN = "jobos hermes install acme"
DRAFTS = ("Your agent drafts a reply a few minutes after somebody asks you something in a work "
          f"chat, {SINCE}. ")
YOURSELF = "and send it yourself: JobOS sends nothing to a colleague."
HERE = ("The computer that reads your chats says that it is ready, without its words. You read it "
        f"on the page of JobOS under Tasks, {YOURSELF}")
ENDS = f" `{AGAIN} --replies off` ends it."
COSTS = (" A look at a chat is one run of this agent's model, and one that fails is tried a second "
         "time. There are 20 looks a day at the most. With a key, a full day costs 50 cents to "
         "1.10 dollars with a usual model.")
OFF = (f"No reply to a colleague is drafted, {SINCE}. `{AGAIN} --replies TARGET` has each sent to "
       "you.")
NOBODY = ("No reply is drafted: no gateway of this agent runs its scheduled jobs. `hermes -p "
          "default gateway install` has one start by itself.")
WHILE = ("Replies are drafted only while Hermes's gateway runs: `hermes cron status` says whether "
         "it does.")
NOT_READ = ("JobOS has read none of your work chats yet, and only what it reads there gets a "
            "reply. `jobos client reader on` begins that, on the computer where you use them.")
TAKES = "--replies takes the word on, here, bot or off, or the chat of a messenger"
BOT = f"You get it from the bot of this job in Telegram, with what it rests on, {YOURSELF}"
ANA, GROUP = "telegram:123456", "telegram:-100777"


def sent(to, setting="replies_to"):
    return f"You get it at {to}, by the setting `{setting}`, with what it rests on, {YOURSELF}"


def no_messenger(holds, setting="deliver"):
    return (f"No message about it is sent, because the setting `{setting}` is {holds}: `{AGAIN} "
            f"--replies TARGET` names one. {HERE}")


class Direct(records.Direct):
    """`Replies` without the command around it."""

    def drafts(self, replies=None, deliver=None, had=None, looks=20, is_read=True, bot=False):
        """An install with these options in an agent with these settings, once it is settled."""
        self.asked = Asked(CHATS, had)
        self.asked.ask = mock.Mock(side_effect=self.asked.ask)
        meetings = hermes_records.Meetings(self.asked, AGAIN, None, None, deliver,
                                           is_for_them=replies is None)
        word, to, why = (None, None, "") if replies is None else hermes_replies.given(replies)
        self.assertEqual(why, "")
        made = hermes_replies.Replies(meetings, "acme", word, to, looks, is_read, bot)
        self.assertEqual(meetings.settle(None), "")
        self.why = made.settle(None)
        return made

    def said(self, *options, **settings):
        made = self.drafts(*options, **settings)
        self.assertEqual(self.why, "")
        return made.said(SINCE, self.home)

    def kept(self, *options, had=None, **more):
        """The four settings afterward."""
        made = self.drafts(*options, had=had, **more)
        self.assertEqual(self.why, "")
        kept = (had or {}) | made.meetings.values() | made.values()
        return tuple(kept.get(key, "never")
                     for key in ("replies", "replies_to", "deliver", "records"))


class Table(Direct):
    def test_what_each_option_makes_of_the_settings(self):
        """From what was set before. A place of the replies leaves `deliver` as it is, and one that
        comes beside them turns no records of meetings on, of which each costs a run."""
        no = "never"
        for replies, deliver, had, expected in (
                (None, None, {}, (no, no, no, no)),
                ("on", None, {}, ("on", no, no, no)),
                (ANA, None, {}, ("on", ANA, no, no)),
                (ANA, None, {"deliver": GROUP, "records": True}, ("on", ANA, GROUP, True)),
                (ANA, None, {"replies_to": GROUP, "replies": "here"}, ("on", ANA, no, no)),
                (ANA, GROUP, {}, ("on", ANA, GROUP, no)),
                ("on", ANA, {}, ("on", no, ANA, no)),
                ("on", ANA, {"records": True}, ("on", no, ANA, True)),
                ("on", ANA, {"records": False}, ("on", no, ANA, False)),
                ("on", None, {"replies_to": ANA, "deliver": GROUP}, ("on", ANA, GROUP, no)),
                ("on", GROUP, {"replies_to": ANA}, ("on", ANA, GROUP, no)),
                ("here", None, {}, ("here", no, no, no)),
                ("here", ANA, {}, ("here", no, ANA, no)),
                ("bot", None, {}, ("bot", no, no, no)),
                ("bot", ANA, {"replies_to": GROUP}, ("bot", GROUP, ANA, no)),
                ("off", ANA, {}, ("off", no, ANA, no)),
                ("off", None, {"replies": True, "replies_to": ANA}, ("off", ANA, no, no)),
                (None, ANA, {"replies": True}, (True, no, ANA, "on")),
                (None, None, {"replies": "here"}, ("here", no, no, no))):
            with self.subTest(replies=replies, deliver=deliver, had=had):
                self.assertEqual(self.kept(replies, deliver, had=had), expected)

    def test_where_the_person_reads_it_is_said_with_what_it_costs_and_what_ends_it(self):
        self.looks()
        ana = "Ana (dm) on telegram"
        for replies, deliver, had, where in (
                (ANA, None, {}, sent(ana)), (ANA, GROUP, {}, sent(ana)),
                (f"{ANA},ntfy", None, {}, sent(f"{ana} and `ntfy`")),
                ("on", None, {"replies_to": ANA, "deliver": GROUP}, sent(ana)),
                ("on", ANA, {}, sent(ana, "deliver")),
                ("on", None, {"deliver": f"{ANA},inbox"}, sent(ana, "deliver")),
                ("here", None, {}, HERE), ("here", ANA, {}, HERE),
                ("here", None, {"replies_to": ANA}, HERE),
                ("on", None, {}, no_messenger("empty")),
                ("on", "inbox", {}, no_messenger("`inbox`, which is no messenger")),
                ("on", "local", {}, no_messenger("`local`, which is no messenger")),
                ("on", ANA, {"replies_to": "all"},
                 no_messenger("`all`, which is no messenger", "replies_to"))):
            with self.subTest(replies=replies, deliver=deliver, had=had):
                first, *rest = self.said(replies, deliver, had=had)
                self.assertEqual(first, DRAFTS + where + ENDS + COSTS)
                self.assertEqual(rest[-1:], [WHILE])

    def test_the_bot_of_the_job_has_them_whatever_place_is_named(self):
        """With `on` it has them only where no messenger is named, and with `here` never."""
        no_bot = f"{hermes_replies.NO_BOT}{HERE}"
        for replies, had, with_bot, without in (
                ("bot", {}, BOT, no_bot),
                ("bot", {"replies_to": ANA, "deliver": GROUP}, BOT, no_bot),
                ("on", {}, BOT, no_messenger("empty")), ("on", {"deliver": GROUP}, None, None),
                ("here", {"deliver": GROUP}, HERE, HERE)):
            for bot, where in ((True, with_bot), (False, without)):
                with self.subTest(replies=replies, had=had, bot=bot):
                    first = self.said(replies, had=had, bot=bot)[0]
                    if where is None:
                        self.assertIn(", by the setting `deliver`, ", first)
                    else:
                        self.assertEqual(first, DRAFTS + where + ENDS + COSTS)

    def test_the_price_is_that_of_a_day_with_the_looks_of_a_new_job(self):
        self.assertIn(" There are 5 looks a day at the most.", self.said("here", looks=5)[0])
        self.assertNotIn("cents", self.said("here", looks=5)[0])

    def test_who_has_not_switched_them_on_is_told_nothing(self):
        for had in ({}, {"replies": ""}, {"replies": False}, {"records": True, "deliver": ANA}):
            for deliver in (None, ANA, "local"):
                with self.subTest(had=had, deliver=deliver):
                    self.assertEqual(self.said(None, deliver, had=had), [])

    def test_off_is_said_with_what_has_them_come(self):
        self.assertEqual(self.said("off"), [OFF])
        self.assertEqual(self.said("off", had={"replies": True, "deliver": ANA}), [OFF])

    def test_another_place_changes_where_the_replies_go_that_are_on(self):
        self.looks()
        on, here = {"replies": True, "deliver": ANA}, {"replies": "here", "deliver": ANA}
        self.assertTrue(self.said(None, GROUP, had=on)[0].startswith(
            DRAFTS + sent("Checkout (group) on telegram", "deliver")))
        self.assertTrue(self.said(None, "local", had=on)[0].startswith(
            DRAFTS + no_messenger("`local`, which is no messenger")))
        self.assertEqual(self.said(None, GROUP, had=on | {"replies_to": ANA}), [])
        self.assertEqual(self.said(None, GROUP, had=here), [])
        self.assertEqual(self.said(None, GROUP, had={"replies": "bot", "deliver": ANA}), [])
        self.assertEqual(self.said(had=on), [], "and nothing where nothing was changed")

    def test_what_keeps_them_from_coming_is_said(self):
        """That no gateway runs also where nothing was changed, and once where the records are on
        too, whose sentence names both."""
        self.assertEqual(self.said(had={"replies": "here"}), [NOBODY])
        self.assertEqual(self.said("here", is_read=False)[1:], [NOT_READ, NOBODY])
        had = {"replies": "here", "records": True, "deliver": "inbox"}
        self.assertEqual(self.said(had=had), [])
        self.assertEqual(self.drafts(had=had).meetings.said(SINCE, self.home, True), [
            NOBODY.replace("No reply is drafted", "Meetings are not told and no reply is drafted")])

    def test_the_place_is_looked_for_when_the_replies_are_turned_on(self):
        """That from before too, in the setting that has it."""
        for replies, asked in (("telegram:9", 1), ("on", 1), ("here", 0), ("off", 0), (None, 0)):
            with self.subTest(replies=replies):
                self.drafts(replies, had={"deliver": "telegram:9"})
                self.assertEqual((self.asked.ask.call_count, bool(self.why)), (asked, asked == 1))
        no = ("Hermes lists no `telegram:9` for this agent, and a reply would not arrive there. So "
              "nothing was changed.")
        for replies, had, before in (
                ("telegram:9", {"deliver": ANA, "replies_to": ANA}, ""),
                ("on", {"deliver": "telegram:9"}, "deliver"),
                ("on", {"deliver": ANA, "replies_to": "telegram:9"}, "replies_to")):
            with self.subTest(replies=replies, had=had):
                self.drafts(replies, had=had)
                first, *_, last = self.why.splitlines()
                self.assertEqual(first, no + (
                    f" The setting `{before}` names that place from before, and `{AGAIN} --replies "
                    "TARGET` names another." if before else "") + " It lists:")
                self.assertTrue(last.endswith(" `here` and `off` are taken as well."), last)
        for had in ({"deliver": "inbox"}, {"deliver": "telegram:9", "replies_to": "inbox"}):
            self.drafts("on", had=had)
            self.assertEqual((self.asked.ask.call_count, self.why), (0, ""))


class Options(records.Records):
    """The command itself."""

    def replies(self):
        """What the plugin makes of the setting, and where a message goes."""
        kept = hermes_plugin.SETTINGS | self.set_to()
        return plugin.is_on(kept["replies"]), plugin.places(kept)

    def test_the_plugin_reads_what_the_command_wrote(self):
        for words, read in (((ANA,), (True, [ANA])), (("here",), (True, [])),
                            (("off",), (False, [])), (("ON",), (True, [ANA])),
                            (("Here",), (True, [])), (("OFF",), (False, []))):
            with self.subTest(words=words):
                self.install("--replies", *words)
                self.assertEqual(self.replies(), read)
        self.assertFalse({"deliver", "records"} & set(self.set_to()))
        self.install("--replies", "on", "--deliver", GROUP)
        self.assertEqual(self.replies(), (True, [ANA]), "it keeps the place of its own")
        self.assertNotIn("records", self.set_to())

    def test_the_records_stay_where_they_go(self):
        self.install("--deliver", GROUP)
        self.install("--replies", ANA)
        kept = self.set_to()
        self.assertEqual((kept["deliver"], kept["records"], kept["replies_to"]), (GROUP, True, ANA))
        self.assertEqual(self.replies(), (True, [ANA]))

    def test_hermes_lists_its_chats_once_for_both_places(self):
        self.install("--replies", ANA, "--deliver", GROUP)
        self.assertEqual(len([call for call in self.calls() if "--list" in call]), 1)

    def test_the_place_is_written_before_the_replies_are_turned_on(self):
        lines = self.install("--replies", ANA, "--deliver", GROUP)
        self.assertEqual([key.rpartition(".")[2] for key, _ in self.sets()][-3:],
                         ["deliver", "replies_to", "replies"])
        self.assertEqual(lines[1:], [records.STAYS_OFF,
                                     DRAFTS + sent("Ana (dm) on telegram") + ENDS + COSTS,
                                     NOT_READ, NOBODY])

    def test_what_is_no_messenger_is_wrong_usage(self):
        for word in ("yes", "True", "1", "0", "no", "none", "here,on", "on,telegram"):
            with self.subTest(word=word):
                self.assertEqual(self.refused("--replies", word), f"jobos: {TAKES}, such as "
                                 f"telegram:123456, and not {word!r}.\n")
        for word in ("", " ", "telegram discord", " here"):
            with self.subTest(word=word):
                self.assertEqual(self.refused("--replies", word), (
                    f"jobos: {TAKES} in one word without spaces, such as telegram or "
                    f"telegram:123456. It was given {word!r}.\n"))
        for word in ("inbox", "local", "all", "bot-chat:7", "Room:12@acme"):
            with self.subTest(word=word):
                self.assertEqual(self.refused("--replies", f"telegram,{word}"), (
                    f"jobos: {TAKES}, and `{word.lower()}` is none. With `here` the computer that "
                    "reads your chats says that a reply is ready.\n"))
        for word in ("origin", "telegram,Origin"):
            with self.subTest(word=word):
                self.assertEqual(self.refused("--replies", word), (
                    "jobos: --replies does not take `origin`. A job of JobOS is made in no chat, "
                    "and for `origin` Hermes then chooses a place by itself. Name the place, such "
                    "as telegram or telegram:123456.\n"))

    def test_a_place_that_hermes_does_not_list_is_refused_before_anything_is_changed(self):
        no = "jobos: Hermes lists no `{}` for this agent, and {}. So nothing was changed."
        for words, name, lost in (
                (("--replies", "onn"), "onn", "a reply would not arrive there"),
                (("--replies", "telegram:9", "--deliver", ANA), "telegram:9",
                 "a reply would not arrive there"),
                (("--replies", "on", "--deliver", "telegram:9"), "telegram:9",
                 "a message would not arrive there"),
                (("--replies", ANA, "--deliver", "telegram:9", "--records", "on"), "telegram:9",
                 "nobody would be told of a record that did not arrive there")):
            with self.subTest(words=words):
                self.assertTrue(self.refused(*words).startswith(no.format(name, lost)))

    def test_that_nobody_can_check_a_place_is_said_once_for_each(self):
        unsure = ("Hermes lists no chat of `{}`, so nobody could check whether a message arrives "
                  "there.")
        self.lists(CHATS | {"signal": []})
        for words, names in (
                (("--replies", "ntfy"), ["ntfy"]),
                (("--replies", "ntfy", "--deliver", "ntfy", "--records", "on"), ["ntfy"]),
                (("--replies", "ntfy", "--deliver", "signal"), ["signal", "ntfy"]),
                (("--replies", "on"), ["ntfy"])):
            with self.subTest(words=words):
                lines = self.install(*words)
                self.assertEqual([line for line in lines if "could check" in line],
                                 [unsure.format(name) for name in names])

    def test_what_a_gateway_is_for_is_said_once(self):
        (self.root / "cron").mkdir()
        (self.root / "cron" / "ticker_heartbeat").write_text(f"{time.time()} {os.getpid()}")
        for words, says in ((("--replies", ANA), ["Replies are drafted"]),
                            (("--replies", ANA, "--records", "on", "--deliver", GROUP),
                             ["Records are written"])):
            with self.subTest(words=words):
                lines = self.install(*words)
                self.assertEqual([line.partition(" only while ")[0] for line in lines
                                  if " only while Hermes's gateway runs" in line], says)

    def test_a_place_that_comes_with_the_replies_turns_no_records_of_meetings_on(self):
        for word in (*hermes_replies.WORDS, ANA):
            with self.subTest(word=word):
                (self.root / "set.json").unlink(missing_ok=True)
                self.install("--replies", word, "--deliver", GROUP)
                self.assertNotIn("records", self.set_to())
                self.assertEqual(self.set_to()["deliver"], GROUP)

    def test_the_looks_and_the_reader_are_those_of_the_job(self):
        with contextlib.closing(self.server_records()) as store:
            store.job_settings.change("acme", {"looks": 3}, "command")
            client = store.pair(store.invite("acme"), "laptop", "linux")[0]
            store.tasks.file("acme", client.id, delivery())
        first, second = self.install("--replies", "here")[-2:]
        self.assertTrue(first.endswith(" There are 3 looks a day at the most."), first)
        self.assertEqual(second, NOBODY)

    def test_a_missing_gateway_is_named_once_for_the_records_and_the_replies(self):
        lines = self.install("--replies", "here", "--records", "on", "--deliver", ANA)
        self.assertEqual([line for line in lines if "no gateway" in line], [
            NOBODY.replace("No reply is drafted", "Meetings are not told and no reply is drafted")])

    def test_an_install_that_names_nothing_leaves_them_as_they_are(self):
        """Also the one that an update of JobOS makes."""
        self.assertNotIn("draft", "\n".join(self.install()))
        self.assertNotIn("replies", self.set_to())
        self.install("--replies", "here")
        self.assertEqual(self.install()[-1], NOBODY)
        self.assertEqual(self.set_to()["replies"], "here")

    def server_records(self):
        return hermes.Store(hermes.run.store_path(self.dirs))


class AtTheQuestion(records.Records):
    """Once it is offered (`replies_place.OFFERED`): an install at a terminal asks, after the
    question about the records."""

    QUESTION = "Where do you want to read it? Take a place that nobody else reads."

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(replies_place, "OFFERED", True))

    def test_the_answer_is_kept_and_nobody_is_asked_again(self):
        for answer, replies, to in (("1", "here", "never"), ("2", True, ANA), ("", False, "never")):
            with self.subTest(answer=answer):
                (self.root / "set.json").unlink(missing_ok=True)
                with mock.patch("sys.stdin", Keyboard(answer)):
                    lines = self.at_a_terminal(answers=[""])
                self.assertIn(self.QUESTION, lines)
                kept = self.set_to()
                self.assertEqual((kept["replies"], kept.get("replies_to", "never"),
                                  kept["records"], "deliver" in kept), (replies, to, False, False))
                self.assertNotIn(COSTS.strip(), "\n".join(lines), "the question said it")
                self.assertNotIn(self.QUESTION, self.at_a_terminal())

    def test_the_place_that_was_chosen_for_the_records_stands_first_and_keeps_them(self):
        """A group for the records, and a minute later their own chat for the replies."""
        with mock.patch("sys.stdin", Keyboard("3")):
            lines = self.at_a_terminal(answers=["2", "2"])
        self.assertIn(f"  2  {GROUP}, where the records of meetings go. The question and the "
                      "reply go through Telegram", lines)
        kept = self.set_to()
        self.assertEqual((kept["deliver"], kept["records"], kept["replies_to"], kept["replies"]),
                         (GROUP, True, ANA, True))

    def test_the_place_that_was_chosen_is_named_as_hermes_lists_it(self):
        """Also where the question about the records, for which Hermes lists its chats, was answered
        before."""
        self.install("--records", "off")
        with mock.patch("sys.stdin", Keyboard("2")):
            lines = self.at_a_terminal()
        self.assertIn(sent("Ana (dm) on telegram"), "\n".join(lines))
        self.assertNotIn("could check", "\n".join(lines))

    def test_an_option_is_an_answer(self):
        for words in (("on",), ("here",), ("off",), (ANA,), ("on", "--deliver", ANA)):
            with self.subTest(words=words):
                (self.root / "set.json").unlink(missing_ok=True)
                lines = self.at_a_terminal("--replies", *words, answers=[""] * (len(words) == 1))
                self.assertNotIn(self.QUESTION, lines)

    def test_where_nobody_was_asked_nothing_is_kept(self):
        """No terminal, or no question that is offered."""
        self.install()
        self.assertNotIn("replies", self.set_to())
        with mock.patch.object(replies_place, "OFFERED", False):
            self.assertNotIn(self.QUESTION, self.at_a_terminal(answers=[""]))
        self.assertNotIn("replies", self.set_to())

    def test_whoever_ends_the_command_at_the_question_has_changed_nothing(self):
        with self.person(""), mock.patch("sys.stdin", Keyboard(KeyboardInterrupt())), \
                contextlib.chdir(self.tmp), contextlib.redirect_stdout(self.screen), \
                contextlib.redirect_stderr(io.StringIO()), \
                contextlib.suppress(KeyboardInterrupt):
            self.assertNotEqual(cli.main(["hermes", "install", "acme"]), 0)
        self.assertFalse([call for call in self.calls() if "set" in call or "enable" in call])


class Removed(records.Removed):
    """The jobs of the looks that wait for their minute go with those of the meetings."""

    LOOK = {"name": "jobos-reply-57", "skills": ["jobos:reply"]}

    def looks(self, home, *waiting):
        """Have these jobs of looks wait beside one of a meeting, one in work and one that is
        over."""
        self.jobs(home, "meeting")
        kept = json.loads((home / "cron" / "jobs.json").read_text())["jobs"]
        kept = [kept[0]] + [{**kept[0], **self.LOOK, "id": name} for name in waiting] + [
            {**job, **self.LOOK, "id": f"look-{job['id']}"} for job in kept[1:]]
        (home / "cron" / "jobs.json").write_text(json.dumps({"jobs": kept}), encoding="utf-8")
        self.write(home, "cron.json", kept)

    def test_remove_takes_the_looks_that_have_not_begun(self):
        home = self.install("--replies", "here")
        self.looks(home, "one", "two")
        code, out, err = self.remove()
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.left(home), ["look-in-work"])
        for said in (f"1 job of the Hermes agent at {home} that was to write the record of a "
                     "meeting is removed. It had not begun.\n",
                     f"2 jobs of the Hermes agent at {home} that were to draft a reply are "
                     "removed. They had not begun.\n",
                     f"1 job of the Hermes agent at {home} that had run to draft a reply is "
                     "removed, and with it what Hermes had saved of its answer.\n",
                     f"A run to draft a reply is at work in the Hermes agent at {home}, so its job "
                     "stays. Once it has ended, `hermes -p default cron remove look-in-work` "):
            self.assertIn(said, out)

    def test_what_is_left_of_them_is_named_as_what_it_is(self):
        home = self.install()
        self.looks(home, "one")
        said = (f"The job `one` of the Hermes agent at {home}, made to draft a reply, is still "
                "there")
        [agent] = hermes.known_agents(self.dirs)
        with mock.patch.object(hermes, "program", lambda: None):
            self.assertEqual(hermes.remove(self.dirs, agent).left[2:], [f"{said}."])
        self.install()
        self.looks(home, "one")
        with mock.patch.dict("os.environ", {"FAKE_HERMES_FAILS": "cron remove"}):
            code, _, err = self.remove()
        self.assertEqual(code, 1)
        self.assertIn(f"{said}: ", err)


for _name in dir(records.Removed):      # which are run in their own module
    if _name.startswith("test_"):
        setattr(Removed, _name, None)


if __name__ == "__main__":
    unittest.main()
