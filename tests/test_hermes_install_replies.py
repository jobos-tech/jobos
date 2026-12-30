"""The replies that an agent drafts, at `jobos hermes install`: the option `--replies` beside
`--deliver` and `--records`, what is said of them, the question once it is offered, and the jobs
that `jobos hermes remove` takes out. With the stand-in for the `hermes` command that
`tests/test_hermes_install.py` has."""

import contextlib
import io
import json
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
SENT = f"You get it at {{}}, with what it rests on, {YOURSELF}"
HERE = ("The computer that reads your chats says that it is ready, without its words. You read it "
        f"on the page of JobOS under Tasks, {YOURSELF}")
NO_MESSENGER = ("No message about it is sent, because the setting `deliver` is {}: "
                f"`{AGAIN} --deliver TARGET` names one. {HERE}")
ENDS = f" `{AGAIN} --replies off` ends it."
COSTS = (" Each look at a chat is one run of this agent's model, 20 a day at the most. With a key, "
         "a full day costs 70 cents to 1.10 dollars with a usual model.")
OFF = (f"No reply to a colleague is drafted, {SINCE}. `{AGAIN} --replies on --deliver TARGET` has "
       "each sent to you.")
NOBODY = ("No reply is drafted: no gateway of this agent runs its scheduled jobs. `hermes -p "
          "default gateway install` has one start by itself.")
WHILE = ("Replies are drafted only while Hermes's gateway runs: `hermes cron status` says whether "
         "it does.")
NOT_READ = ("JobOS has read none of your work chats yet, and only what it reads there gets a "
            "reply. `jobos client reader on` begins that, on the computer where you use them.")
ANA = "telegram:123456"


class Direct(records.Direct):
    """`Replies` without the command around it."""

    def drafts(self, replies=None, deliver=None, had=None, looks=20, is_read=True):
        """An install with these options in an agent with these settings, once it is settled."""
        self.asked = Asked(CHATS, had)
        self.asked.ask = mock.Mock(side_effect=self.asked.ask)
        meetings = hermes_records.Meetings(self.asked, AGAIN, None, None, deliver,
                                           is_for_them=replies is None)
        made = hermes_replies.Replies(meetings, "acme", replies, looks, is_read)
        self.assertEqual(meetings.settle(None), "")
        self.why = made.settle(None)
        return made

    def said(self, *options, **settings):
        made = self.drafts(*options, **settings)
        self.assertEqual(self.why, "")
        return made.said(SINCE, self.home)

    def kept(self, *options, had=None, **more):
        """The three settings afterward."""
        made = self.drafts(*options, had=had, **more)
        self.assertEqual(self.why, "")
        kept = (had or {}) | made.meetings.values() | made.values()
        return tuple(kept.get(key, "never") for key in ("replies", "deliver", "records"))


class Table(Direct):
    def test_what_each_option_makes_of_the_settings(self):
        """From what was set before. A place that comes with the replies turns no records of
        meetings on, of which each costs a run of the model."""
        for replies, deliver, had, expected in (
                (None, None, {}, ("never", "never", "never")),
                ("on", None, {}, ("on", "never", "never")),
                ("on", ANA, {}, ("on", ANA, "never")),
                ("on", ANA, {"records": True}, ("on", ANA, True)),
                ("on", None, {"deliver": ANA, "records": False}, ("on", ANA, False)),
                ("here", None, {}, ("here", "never", "never")),
                ("on", ANA, {"records": False}, ("on", ANA, False)),
                ("here", ANA, {}, ("here", ANA, "never")),
                ("off", ANA, {}, ("off", ANA, "never")),
                ("off", None, {"replies": True}, ("off", "never", "never")),
                (None, ANA, {"replies": True}, (True, ANA, "on")),
                (None, None, {"replies": "here"}, ("here", "never", "never"))):
            with self.subTest(replies=replies, deliver=deliver, had=had):
                self.assertEqual(self.kept(replies, deliver, had=had), expected)

    def test_where_the_person_reads_it_is_said_with_what_it_costs_and_what_ends_it(self):
        self.looks()
        for replies, deliver, where in (
                ("on", ANA, SENT.format("Ana (dm) on telegram")),
                ("on", f"{ANA},inbox,ntfy", SENT.format("Ana (dm) on telegram and `ntfy`")),
                ("here", None, HERE), ("here", ANA, HERE),
                ("on", None, NO_MESSENGER.format("empty")),
                ("on", "inbox", NO_MESSENGER.format("`inbox`, which is no messenger")),
                ("on", "local", NO_MESSENGER.format("`local`, which is no messenger"))):
            with self.subTest(replies=replies, deliver=deliver):
                first, *rest = self.said(replies, deliver)
                self.assertEqual(first, DRAFTS + where + ENDS + COSTS)
                self.assertEqual(rest[-1:], [WHILE])

    def test_the_price_is_that_of_a_day_with_the_looks_of_a_new_job(self):
        self.assertIn(" one run of this agent's model, 5 a day at the most.",
                      self.said("here", looks=5)[0])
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
        self.assertTrue(self.said(None, "telegram:-100777", had=on)[0].startswith(
            DRAFTS + SENT.format("Checkout (group) on telegram")))
        self.assertTrue(self.said(None, "local", had=on)[0].startswith(
            DRAFTS + NO_MESSENGER.format("`local`, which is no messenger")))
        self.assertEqual(self.said(None, "telegram:-100777", had=here), [])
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

    def test_a_place_that_nobody_can_check_is_named_once(self):
        unsure = ("Hermes lists no chat of `ntfy`, so nobody could check whether a message arrives "
                  "there.")
        self.looks()
        self.assertEqual(self.said("on", "ntfy")[1:], [unsure, WHILE])
        on = self.drafts("on", "ntfy", had={"records": True})
        self.assertEqual(on.meetings.said(SINCE, self.home, True)[1], unsure)
        self.assertEqual(len(on.said(SINCE, self.home)), 1)

    def test_the_place_from_before_is_looked_for_when_the_replies_are_turned_on(self):
        for replies, asked in (("on", 1), ("here", 0), ("off", 0), (None, 0)):
            with self.subTest(replies=replies):
                self.drafts(replies, had={"deliver": "telegram:9"})
                self.assertEqual((self.asked.ask.call_count, bool(self.why)), (asked, asked == 1))
        self.drafts("on", had={"deliver": "telegram:9"})
        self.assertEqual(self.why.splitlines()[0], (
            "Hermes lists no `telegram:9` for this agent, and a reply would not arrive there. So "
            "nothing was changed. The setting `deliver` names that place from before, and "
            f"`{AGAIN} --replies on --deliver TARGET` names another. It lists:"))
        self.drafts("on", had={"deliver": "inbox"})
        self.assertEqual((self.asked.ask.call_count, self.why), (0, ""))


class Options(records.Records):
    """The command itself."""

    def replies(self):
        """What the plugin makes of the setting, and where a message goes."""
        kept = hermes_plugin.SETTINGS | self.set_to()
        return plugin.is_on(kept["replies"]), plugin.places(kept)

    def test_the_plugin_reads_what_the_command_wrote(self):
        for words, read in ((("on", "--deliver", ANA), (True, [ANA])), (("here",), (True, [])),
                            (("off",), (False, [])), (("ON",), (True, [ANA])),
                            (("Here",), (True, [])), (("OFF",), (False, []))):
            with self.subTest(words=words):
                self.install("--replies", *words)
                self.assertEqual(self.replies(), read)
        self.assertNotIn("records", self.set_to())

    def test_the_place_is_written_before_the_replies_are_turned_on(self):
        lines = self.install("--replies", "on", "--deliver", ANA)
        self.assertEqual([key.rpartition(".")[2] for key, _ in self.sets()][-2:],
                         ["deliver", "replies"])
        self.assertEqual(lines[1:], [
            records.STAYS_OFF,
            DRAFTS + SENT.format("Ana (dm) on telegram") + ENDS + COSTS, NOT_READ, NOBODY])

    def test_another_word_is_wrong_usage(self):
        for word in ("yes", "true", "1", "", "onn", "here,on"):
            with self.subTest(word=word):
                self.assertEqual(self.refused("--replies", word), "jobos: --replies takes the "
                                 f"word on, here or off, and not {word!r}.\n")

    def test_a_place_that_hermes_does_not_list_is_refused_before_anything_is_changed(self):
        no = "jobos: Hermes lists no `telegram:9` for this agent, and "
        for words, lost in (((), "a reply would not arrive there"), (
                ("--records", "on"), "nobody would be told of a record that did not arrive there")):
            with self.subTest(words=words):
                self.assertTrue(self.refused("--replies", "on", "--deliver", "telegram:9", *words)
                                .startswith(f"{no}{lost}. So nothing was changed."))

    def test_a_place_that_comes_with_the_replies_turns_no_records_of_meetings_on(self):
        for word in hermes_replies.WORDS:
            with self.subTest(word=word):
                (self.root / "set.json").unlink(missing_ok=True)
                self.install("--replies", word, "--deliver", ANA)
                self.assertNotIn("records", self.set_to())
                self.assertEqual(self.set_to()["deliver"], ANA)

    def test_the_looks_and_the_reader_are_those_of_the_job(self):
        with contextlib.closing(self.server_records()) as store:
            store.job_settings.change("acme", {"looks": 3}, "command")
            client = store.pair(store.invite("acme"), "laptop", "linux")[0]
            store.tasks.file("acme", client.id, delivery())
        first, second = self.install("--replies", "here")[-2:]
        self.assertTrue(first.endswith(" 3 a day at the most."), first)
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
        for answer, replies, deliver in (("1", "here", "never"), ("2", True, ANA),
                                         ("", False, "never")):
            with self.subTest(answer=answer):
                (self.root / "set.json").unlink(missing_ok=True)
                with mock.patch("sys.stdin", Keyboard(answer)):
                    lines = self.at_a_terminal(answers=[""])
                self.assertIn(self.QUESTION, lines)
                kept = self.set_to()
                self.assertEqual((kept["replies"], kept.get("deliver", "never"), kept["records"]),
                                 (replies, deliver, False))
                self.assertNotIn(COSTS.strip(), "\n".join(lines), "the question said it")
                self.assertNotIn(self.QUESTION, self.at_a_terminal())

    def test_an_option_is_an_answer(self):
        for words in (("on",), ("here",), ("off",), ("on", "--deliver", ANA)):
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
        self.assertEqual(self.left(home), ["look-in-work", "look-over"])
        self.assertIn(f"1 job of the Hermes agent at {home} that was to write the record of a "
                      "meeting is removed. It had not begun.\n"
                      f"2 jobs of the Hermes agent at {home} that were to draft a reply are "
                      "removed. They had not begun.\n", out)

    def test_what_is_left_of_them_is_named_as_what_it_is(self):
        home = self.install()
        self.looks(home, "one")
        said = (f"The job `one` of the Hermes agent at {home}, which is to draft a reply, is still "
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
