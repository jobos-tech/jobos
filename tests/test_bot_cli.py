"""`jobos server bot`, run as a person runs it, on records of its own and the small server in the
place of Telegram."""

import contextlib
import io
import json
import os
import time
import unittest
from unittest import mock

from jobos import autostart, cli, files
from jobos.client import pairing
from jobos.server import bot_cli, live_model
from jobos.server.bot import connecting, people, telegram
from tests import telegram_stand_in
from tests.bot_case import ADMIN, KEEPER, NAMES, OWNER, READER, STRANGER, BotCase
from tests.telegram_stand_in import TOKEN, refusal

SECRET = TOKEN.partition(":")[2]


class Terminal(io.StringIO):
    def isatty(self):
        return True


class Case(BotCase):
    def setUp(self):
        super().setUp()
        self.patched(telegram, "ADDRESS", self.there.address)
        self.patched(connecting, "LOOK", 1)
        self.patched(connecting, "LASTS", 5.0)
        self.patched(bot_cli, "PAUSE", 0.01)
        environment = mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.home)})
        environment.start()
        self.addCleanup(environment.stop)

    def run_command(self, *words, typed=""):
        """The status of `jobos server bot`, and what it printed on each of the two."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch("sys.stdin", io.StringIO(typed)):
            try:
                status = cli.main(["server", "bot", *words])
            except SystemExit as ended:
                status = ended.code
        self.assertNotIn(SECRET, out.getvalue() + err.getvalue())
        return status, out.getvalue(), err.getvalue()

    def printed(self, *words, typed=""):
        status, out, err = self.run_command(*words, typed=typed)
        self.assertEqual((status, err), (0, ""))
        return out


class Connect(Case):
    has_bot = False

    def test_from_the_token_to_the_first_message(self):
        self.there.writes(STRANGER, "/start", *NAMES[STRANGER])
        self.there.writes(OWNER, "/start", *NAMES[OWNER])
        said = self.printed("connect", "acme", typed=f"{TOKEN}\nn\n\n")
        self.assertIn("A bot in Telegram for Acme Ltd\n", said)
        self.assertLess(said.index("Telegram can read it"), said.index("https://t.me/"))
        self.assertIn("Eve (@eve) wrote to the bot. Is that you? [Y/n]\nThen somebody else is "
                      "waited for.\nMaria (@maria) wrote to the bot. Is that you? [Y/n]\n"
                      "@acme_example_bot is the bot of acme now, and Maria (@maria) is its owner. ",
                      said)
        self.assertTrue(said.endswith("The bot answers once the server runs: jobos server run\n"))
        with mock.patch.object(autostart, "has_entry", {"server": True}.get), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            bot_cli._say_whether_it_runs(self.dirs)
        self.assertEqual(out.getvalue(),
                         "The bot answers once the server runs: jobos server autostart on\n")
        self.assertNotIn("--replies", said, "no agent of this job drafts any")
        self.assertEqual([one.number for one in self.store.people.all("acme")], [OWNER])
        self.assertEqual((self.texts(OWNER), self.texts(STRANGER)),
                         (["This is the bot of Acme Ltd in JobOS, and you are its owner."], []))

    def test_where_the_replies_are_told_elsewhere_and_what_has_the_bot_tell_them(self):
        """One line, for whoever has them sent by their agent today and connects this bot."""
        for tells, says in (
                (True, "\nYour agent sends the replies to the place that you have named for them, "
                       "and this bot does not tell of them. With jobos hermes install acme "
                       "--replies bot it does.\n"),
                (None, "\nThe computer that reads your chats says when a reply is ready, and this "
                       "bot does not. With jobos hermes install acme --replies bot it does.\n"),
                (False, None)):
            with self.subTest(tells=tells):
                self.now += 600
                self.store.looks.next("acme", tells, self.now)
                self.there.writes(OWNER, "/start", *NAMES[OWNER])
                said = self.printed("connect", "acme", typed=f"{TOKEN}\n\n")
                if says:
                    self.assertIn(says, said)
                self.assertEqual("--replies" in said, says is not None)
                self.printed("disconnect", "acme", "--yes")

    def test_the_command_for_that_names_the_agent_that_has_the_job(self):
        """Without a name it would be for the agent that `hermes` uses then, with another job."""
        self.agent_has_it("acme-agent")
        self.store.looks.next("acme", True, self.now)
        self.there.writes(OWNER, "/start", *NAMES[OWNER])
        self.assertIn("With jobos hermes install acme --profile acme-agent --replies bot it does.",
                      self.printed("connect", "acme", typed=f"{TOKEN}\n\n"))

    def test_what_the_server_fetches_for_the_calls_is_said_with_its_size(self):
        """Where this computer is recorded for the job, and the model is not here."""
        self.patched(live_model, "missing", lambda settings: self.missing)
        fetches = ("\nThe server fetches the speech model for calls, about 150 MB from Hugging "
                   "Face. Names and words come from the moment it is here.\n")
        for paired, self.missing in ((False, "base"), (True, "base"), (True, None)):
            with self.subTest(paired=paired, missing=self.missing):
                if paired and not pairing.load(self.dirs):
                    client, token = self.store.pair(self.store.invite("acme"), "studio", "linux")
                    pairing.save(self.dirs, pairing.Pairing("http://127.0.0.1:8760", client.id,
                                                            token, {"slug": "acme"}))
                self.there.writes(OWNER, "/start", *NAMES[OWNER])
                said = self.printed("connect", "acme", typed=f"{TOKEN}\n\n")
                self.assertEqual(said.count(fetches), int(paired and self.missing is not None))
                self.assertEqual("speech model" in said, fetches in said)
                self.printed("disconnect", "acme", "--yes")

    def test_nobody_says_that_it_is_them(self):
        self.there.writes(STRANGER, "/start", *NAMES[STRANGER])
        for lasts, typed in ((0.0, ""), (60.0, "n\n"), (60.0, "")):
            with mock.patch.object(connecting, "LASTS", lasts):
                with mock.patch.object(connecting.Connecting, "look", side_effect=[
                        [people.Person(STRANGER, "Eve", "owner")], KeyboardInterrupt]):
                    status, out, err = self.run_command("connect", "acme",
                                                        typed=f"{TOKEN}\n{typed}")
            self.assertEqual((status, err), (1, ""))
            self.assertIn("Nobody said that it is them", out)
        self.assertEqual((self.store.people.bots(), people.token(self.dirs, "acme")), ([], ""))

    def test_a_network_that_goes_away_meanwhile_is_waited_for_and_said_once(self):
        self.there.writes(OWNER, "/start", *NAMES[OWNER])
        self.there.answers["getUpdates"] = [b"<html>", b"<html>"]
        said = self.printed("connect", "acme", typed=f"{TOKEN}\ny\n")
        self.assertEqual(said.count("It is tried again."), 1)

    def test_what_is_refused_is_one_line(self):
        self.there.answers["getMe"] = [refusal(401, "Unauthorized")]
        for typed, words in ((f"{TOKEN}\n", "Telegram does not know this token"),
                             ("hello\n", "that is not the token of a bot"), ("", "not the token")):
            status, _, err = self.run_command("connect", "acme", typed=typed)
            self.assertEqual((status, err.count("\n")), (1, 1))
            self.assertIn(words, err)
        status, out, err = self.run_command("connect", "globex")
        self.assertEqual((status, out, err), (1, "", "jobos: there is no job called globex. Your "
                                                     'job is acme ("Acme Ltd").\n'))

    def test_a_terminal_does_not_show_the_token_or_is_refused(self):
        import getpass
        with mock.patch("sys.stdin", Terminal()):
            with mock.patch.object(getpass, "getpass", return_value=TOKEN) as asked:
                self.assertEqual(bot_cli._token(), TOKEN)
            asked.assert_called_once()
            for error, words in ((getpass.GetPassWarning("shown"), "would show the token"),
                                 (KeyboardInterrupt(), "no token was given")):
                with mock.patch.object(getpass, "getpass", side_effect=error):
                    with self.assertRaisesRegex(ValueError, words):
                        bot_cli._token()

    def test_it_is_no_word_of_the_command(self):
        status, _, err = self.run_command("connect", "acme", "token-of-a-bot")
        self.assertEqual(status, 2)
        self.assertNotIn("--token", self.run_command("connect", "--help")[1])


class Status(Case):
    def test_whether_it_works(self):
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(self.now))    # by this computer
        said = self.printed("status", "acme")
        self.assertIn(f"@acme_example_bot is the bot of acme since {when}.\n", said)
        self.assertIn("It answers nobody, because the server does not run. Start it with: jobos "
                      "server run\n", said)
        with mock.patch.object(autostart, "has_entry", {"server": True}.get):
            self.assertIn(" does not run. Start it with: jobos server autostart on\n",
                          self.printed("status", "acme"))
        self.assertIn("On it: 1 owner, 1 admin, 1 subscriber, 1 maintenance only.", said)
        with mock.patch.object(bot_cli.running, "runs", return_value=True):
            self.assertIn("has not asked Telegram", self.printed("status", "acme"))
            self.store.people.well("acme")
            self.assertIn(f"It works. Telegram last answered at {when}.\n",
                          self.printed("status", "acme"))
            self.store.people.failed("acme", "Telegram cannot be reached: no route")
            self.assertIn(f"It does not work since {when}: Telegram cannot be reached: no route.\n",
                          self.printed("status", "acme"))
        files.remove(people.token_file(self.dirs, "acme"))
        self.assertIn("its token is gone", self.printed("status", "acme"))

    def test_that_there_is_no_name_to_listen_for(self):
        says = ("JobOS does not know your name yet, so nobody can be told that it was said. Set it "
                "with: jobos server job set acme --person \"YOUR NAME\"\n")
        self.assertIn(f" jobos server run\n{says}On it:", self.printed("status", "acme"))
        self.store.outbox.turn("acme", "name", False)
        self.assertNotIn("your name", self.printed("status", "acme"))
        self.store.outbox.turn("acme", "name", True)
        self.store.job_settings.change("acme", {"others": ["Mia"]}, "command")
        self.assertNotIn("your name", self.printed("status", "acme"))

    def test_for_a_program(self):
        found = json.loads(self.printed("status", "acme", "--json"))
        self.assertEqual((found["bot"], found["token"], found["server_runs"], found["people"]),
                         ("acme_example_bot", True, False, 4))
        self.store.people.disconnect("acme")
        self.assertIsNone(json.loads(self.printed("status", "acme", "--json")))
        self.assertIn("Connect one with: jobos server bot connect acme",
                      self.printed("status", "acme"))


    def test_what_is_set_for_a_job_names_its_bot(self):
        def shown():
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(cli.main(["server", "job", "show", "acme"]), 0)
            return out.getvalue()

        self.assertIn("the bot in Telegram: @acme_example_bot (jobos server bot status acme)\n",
                      shown())
        self.store.people.disconnect("acme")
        self.assertNotIn("Telegram", shown())


class People(Case):
    def test_the_list(self):
        self.store.people.blocked("acme", READER)
        with mock.patch.object(self.store, "clock", return_value=bot_cli.time.time()):
            self.store.people.wrote("acme", STRANGER, "Eve", "eve")
        said = self.printed("people", "acme").splitlines()
        self.assertEqual(said[:6], [
            "On @acme_example_bot:", "  Maria (@maria)  Owner", "  Ben (@ben)      Admin",
            "  Ada             Subscriber, has blocked the bot",
            "  Tom (@tom)      Maintenance only",
            "Wrote to it in the last seven days, and has no role:"])
        self.assertTrue(said[6].startswith("  Eve (@eve)      20"), said[6])
        found = json.loads(self.printed("people", "acme", "--json"))
        self.assertEqual([one["role"] for one in found["people"]],
                         ["owner", "admin", "subscriber", "maintenance"])
        self.assertEqual([one["name"] for one in found["wrote"]], ["Eve"])

    def role(self, number):
        there = self.store.people.person("acme", number)
        return there and there.role

    def test_a_role_is_given_and_told(self):
        with mock.patch.object(self.store, "clock", return_value=bot_cli.time.time()):
            self.store.people.wrote("acme", STRANGER, "Eve", "eve")
        self.assertEqual(self.printed("people", "acme", "@EVE", "--role", "subscriber"),
                         "Eve (@eve) is a subscriber on the bot now, and is told so there.\n")
        self.assertEqual(self.role(STRANGER), "subscriber")
        self.assertEqual(self.printed("people", "acme", "eve", "--role", "subscriber"),
                         "Eve (@eve) is a subscriber already.\n")
        self.printed("people", "acme", "ada", "--role", "maintenance")
        self.now = bot_cli.time.time()
        self.deliver()
        self.assertEqual({who: self.texts(who) for who in (OWNER, ADMIN, READER, STRANGER)}, {
            OWNER: [], ADMIN: [],
            READER: ["Your role on this bot of JobOS is Maintenance only now. You hear when "
                     "nothing is recorded, and see whether the computers answer. Nothing of what "
                     "was recorded is shown to you."],
            STRANGER: ["Your role on this bot of JobOS is Subscriber now. You see everything that "
                       "this bot shows of the record, and change nothing."]})

    def test_somebody_is_taken_off(self):
        self.assertEqual(self.printed("people", "acme", "Tom", "--remove"),
                         "Tom (@tom) is not on the bot any more.\n")
        self.assertIsNone(self.role(KEEPER))
        status, _, err = self.run_command("people", "acme", "Maria", "--remove")
        self.assertEqual((status, err), (1, "jobos: the owner stays the owner until they hand the "
                                            "bot over\n"))

    def test_the_bot_is_handed_over_after_a_question(self):
        for typed in ("", "\n", "n\n"):
            status, *_ = self.run_command("people", "acme", "Ben", "--role", "owner", typed=typed)
            self.assertEqual((status, self.role(OWNER)), (1, "owner"))
        said = self.printed("people", "acme", "Ben", "--role", "owner", typed="y\n")
        self.assertIn("Hand the bot over to Ben (@ben)? Maria (@maria) is an admin then", said)
        self.assertEqual((self.role(OWNER), self.role(ADMIN)), ("admin", "owner"))
        self.assertIn("is the owner already",
                      self.printed("people", "acme", "Ben", "--role", "owner"))
        self.printed("people", "acme", "Ada", "--role", "owner", "--yes")
        self.assertEqual(self.role(READER), "owner")

    def test_who_is_meant(self):
        for words, said in ((["Zoe", "--remove"], "nobody on the list is called Zoe"),
                            (["Eve", "--role", "owner"], "nobody on the list is called Eve")):
            self.assertEqual(self.run_command("people", "acme", *words),
                             (1, "", f"jobos: {said}\n"))
        self.store.people.seen("acme", KEEPER, "Ada", "")
        status, _, err = self.run_command("people", "acme", "Ada", "--remove")
        self.assertIn(f"2 on the list are called Ada; name one of them by the number: {READER}, "
                      f"{KEEPER}", err)
        self.printed("people", "acme", str(KEEPER), "--remove")
        self.assertEqual((self.role(KEEPER), self.role(READER)), (None, "subscriber"))

    def test_a_person_and_what_becomes_of_them_go_together(self):
        for words in (["Ada"], ["--role", "admin"], ["--remove"],
                      ["Ada", "--role", "admin", "--remove"], ["Ada", "--role", "guest"]):
            self.assertEqual(self.run_command("people", "acme", *words)[0], 2, words)

    def test_a_job_without_a_bot(self):
        self.store.people.disconnect("acme")
        status, _, err = self.run_command("people", "acme")
        self.assertEqual((status, err), (1, "jobos: acme has no bot in Telegram; connect one with "
                                            "`jobos server bot connect acme`\n"))


class Disconnect(Case):
    def test_it_asks_first(self):
        for typed in ("", "\n", "n\n"):
            status, out, _ = self.run_command("disconnect", "acme", typed=typed)
            self.assertEqual(status, 1)
            self.assertIn("Its 3 other people cannot use it any more then.", out)
        self.assertIsNotNone(self.store.people.bot("acme"))
        said = self.printed("disconnect", "acme", typed="y\n")
        self.assertIn("send /deletebot to @BotFather", said)
        self.assertEqual((self.store.people.bot("acme"), people.token(self.dirs, "acme")),
                         (None, ""))
        self.assertEqual(self.printed("disconnect", "acme"), "acme has no bot in Telegram.\n")

    def test_without_a_question_where_that_is_said(self):
        self.printed("disconnect", "acme", "--yes")
        self.assertIsNone(self.store.people.bot("acme"))


if __name__ == "__main__":
    unittest.main()
