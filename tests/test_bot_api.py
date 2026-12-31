"""The page's requests about the bot of a job, asked of a real listener as a browser and a program
of the owner ask, with the small server of the tests in the place of Telegram.

What a role allows is held by `tests/test_bot_people.py`, and the way from a token to an owner by
`tests/test_bot_connect.py`. Here it is taken in several requests, between which the server has the
bot in its memory."""

import json
import logging
import tempfile
import threading
import unittest
from unittest import mock

from jobos import files, paths
from jobos.server.bot import connecting, desk, people
from jobos.server.bot import live as live_bot
from jobos.server.bot.bots import Bots
from jobos.server.bot.feature import Person
from tests import telegram_stand_in as stand_in
from tests import test_server_tasks_api as served
from tests.live_case import Listener
from tests.test_page_changes import PageCase

BOT = "/v1/owner/jobs/acme/bot"
MARIA = {"number": 11, "name": "Maria", "at": "maria"}
SECRET = stand_in.TOKEN.partition(":")[2]


class Case(PageCase):
    def setUp(self):
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(files.patiently, tmp.cleanup)
        self.dirs = paths.dirs({"JOBOS_HOME": tmp.name})
        self.there = stand_in.StandIn().start()
        self.addCleanup(self.there.stop)
        for where, name, value in ((connecting.Begun, "LOOK", 0), (desk, "APART", 0.0)):
            patch = mock.patch.object(where, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.bots = self.service.bots = Bots(self.store, self.dirs, self.there.address)
        self.addCleanup(self.bots.end)
        self.file = people.token_file(self.dirs, "acme")

    def send(self, what, body, **by):
        """One request that does something, as the page sends it."""
        return self.ask("POST", f"{BOT}/{what}", body,
                        **{"token": self.key, "headers": self.own, **by})

    def done(self, what, **body):
        """The same where all is well. Returns how the bot stands after it."""
        status, answer = self.send(what, body)
        self.assertEqual(status, 200, answer)
        return answer

    def stands(self, **by):
        status, answer = self.ask("GET", BOT, **(by or {"token": self.key}))
        self.assertEqual(status, 200, answer)
        return answer

    def refuses(self, status, code, what, **body):
        """That it is refused, and that the job has the bot that it had. Returns the sentence."""
        before = self.store.people.bot("acme")
        found, answer = self.send(what, body)
        self.assertEqual((found, answer.get("error")), (status, code), answer)
        self.assertEqual(self.store.people.bot("acme"), before)
        return answer["message"]

    def connected(self, job="acme", number=1234567890):
        """Have the job a bot whose owner is Maria."""
        files.write_atomic(people.token_file(self.dirs, job), stand_in.TOKEN, private=True)
        self.store.people.connect(job, number, stand_in.NAME, Person(11, "Maria", "owner", "maria"))

    def changes(self):
        return [(line["way"], line["what"], line["name"])
                for line in self.store.changes.listed("acme")]


class ConnectingIt(Case):
    def test_from_the_token_to_the_owner(self):
        before = self.stands()
        self.assertEqual((before["bot"], before["connecting"], before["people"], before["wrote"]),
                         (None, None, [], []))
        begun = self.done("connect", token=f"  {stand_in.TOKEN}\n")
        self.assertEqual(begun["connecting"], {
            "name": stand_in.NAME, "link": f"https://t.me/{stand_in.NAME}",
            "until": self.clock.now + 900, "wrote": []})
        self.assertEqual((begun["bot"], self.file.exists()), (None, False))
        self.assertEqual(self.done("wrote"), begun)
        self.there.writes(11, "/start")
        self.there.writes(12, "/start", "Ben", "ben")
        for _ in range(2):
            self.assertEqual(self.done("wrote")["connecting"]["wrote"],
                             [MARIA, {"number": 12, "name": "Ben", "at": "ben"}])
        self.assertEqual(self.stands()["connecting"]["wrote"][0], MARIA)

        now = self.done("owner", number=11)
        self.assertEqual((now["connecting"], now["bot"]["name"], now["bot"]["link"]),
                         (None, stand_in.NAME, f"https://t.me/{stand_in.NAME}"))
        self.assertEqual(now["people"], [{**MARIA, "role": "owner", "blocked": False}])
        self.assertEqual(self.file.read_text().strip(), stand_in.TOKEN)
        self.assertEqual(self.changes(), [("page", "bot_connected", stand_in.NAME)])
        [welcome] = self.there.of("sendMessage")
        self.assertEqual(welcome["chat_id"], 11)
        self.assertEqual(len(self.there.of("setMyCommands")), 1)

    def test_the_token_is_in_no_answer_and_in_no_line_of_the_log(self):
        answers = []
        with self.assertLogs(level=logging.DEBUG) as logged:
            for token in (f"{stand_in.TOKEN} {SECRET}", f"x{stand_in.TOKEN}", SECRET):
                answers.append(self.send("connect", {"token": token}))
            self.there.answers["getMe"] = [stand_in.refusal(401, f"Unauthorized {SECRET}")]
            answers.append(self.send("connect", {"token": stand_in.TOKEN}))
            self.assertEqual({status for status, _ in answers}, {400})
            self.there.stop()
            answers.append(self.send("connect", {"token": stand_in.TOKEN}))
            self.assertEqual(answers[-1][0], 502)
            self.there.start()
            self.there.writes(11, "/start")
            for what, body in (("connect", {"token": stand_in.TOKEN}), ("wrote", {}),
                               ("owner", {"number": 11}), ("disconnect", {})):
                answers += [self.send(what, body), self.ask("GET", BOT, token=self.key)]
                self.assertEqual(answers[-2][0], 200, answers[-2])
        self.assertTrue(any("/bot/connect" in line for line in logged.output), "the log is watched")
        for text in (json.dumps(answers), "\n".join(logged.output)):
            self.assertNotIn(SECRET, text)

    def test_what_is_no_token_is_refused_with_a_sentence(self):
        for token in ("", "12:short", "the token", 5, None, [stand_in.TOKEN]):
            with self.subTest(token=token):
                self.assertIn("that is not the token of a bot",
                              self.refuses(400, "bad_token", "connect", token=token))
        self.assertEqual(self.there.asked, [])

    def test_a_bot_that_is_not_for_this_job_alone_is_refused(self):
        self.there.answers["getWebhookInfo"] = [
            {"ok": True, "result": {"url": "https://a.example"}}]
        self.assertIn("needs a bot of its own",
                      self.refuses(409, "read_by_another", "connect", token=stand_in.TOKEN))
        self.connected("globex")
        self.assertIn("is the bot of globex already",
                      self.refuses(409, "bot_of_another_job", "connect", token=stand_in.TOKEN))
        self.connected(number=5)
        self.refuses(409, "has_bot", "connect", token=stand_in.TOKEN)

    def test_another_reader_and_a_network_that_is_away_are_said_and_the_waiting_goes_on(self):
        self.done("connect", token=stand_in.TOKEN)
        self.there.answers["getUpdates"] = [stand_in.READ_BY_ANOTHER]
        self.refuses(409, "read_by_another", "wrote")
        self.there.stop()
        self.assertIn("cannot be reached", self.refuses(502, "no_telegram", "wrote"))
        self.there.start()
        self.there.writes(11, "/start")
        self.assertEqual(self.done("wrote")["connecting"]["wrote"], [MARIA])

    def test_nobody_but_one_who_wrote_becomes_the_owner(self):
        self.refuses(409, "not_begun", "owner", number=11)
        self.done("connect", token=stand_in.TOKEN)
        self.there.writes(12, "/start", "Ben", "ben")
        self.done("wrote")
        self.refuses(404, "no_person", "owner", number=11)
        for number in ("12", True, None, 12.0):
            self.refuses(400, "bad_request", "owner", number=number)
        self.assertFalse(self.file.exists())
        self.assertEqual(self.done("owner", number=12)["people"][0]["name"], "Ben")


class TheEndOfIt(Case):
    """A bot that is being connected does not stay in the memory of the server."""

    def setUp(self):
        super().setUp()
        self.done("connect", token=stand_in.TOKEN)

    def held(self):
        """The bots that the server has in its memory, whether anybody asks for them or not."""
        return [*self.bots.begun._begun]

    def test_after_a_quarter_of_an_hour_nobody_is_waited_for(self):
        self.there.writes(11, "/start")
        self.done("wrote")
        self.clock.now += 899
        self.assertEqual(self.stands()["connecting"]["wrote"], [MARIA])
        self.clock.now += 1
        asked = len(self.there.given)
        self.assertIsNone(self.done("wrote")["connecting"])
        self.assertEqual((len(self.there.given), self.held()), (asked, []))
        self.assertIn("begin again", self.refuses(409, "not_begun", "owner", number=11))

    def test_that_is_so_when_no_page_asks_any_more(self):
        self.bots.look()
        self.assertEqual(self.held(), ["acme"])
        self.clock.now += 900
        self.bots.look()
        self.assertEqual(self.held(), [])

    def test_the_person_gives_it_up(self):
        self.assertIsNone(self.done("cancel")["connecting"])
        self.assertEqual((self.held(), self.done("cancel")["bot"]), ([], None))

    def test_another_token_takes_the_place_of_the_first_and_a_wrong_one_does_not(self):
        self.there.writes(11, "/start")
        self.done("wrote")
        self.refuses(400, "bad_token", "connect", token="12")
        self.assertEqual(self.stands()["connecting"]["wrote"], [MARIA])
        self.clock.now += 60
        begun = self.done("connect", token=stand_in.TOKEN)["connecting"]
        self.assertEqual((begun["until"], begun["wrote"]), (self.clock.now + 900, []))

    def test_a_bot_that_the_command_has_connected_meanwhile_stays(self):
        self.there.writes(12, "/start", "Ben", "ben")
        self.done("wrote")
        self.connected()
        self.refuses(409, "not_begun", "owner", number=12)
        now = self.stands()
        self.assertEqual((now["connecting"], now["people"][0]["name"], self.held()),
                         (None, "Maria", []))

    def test_the_end_of_the_server_ends_it(self):
        self.bots.end()
        self.assertEqual(self.held(), [])

    def test_the_server_reads_the_bot_once_nobody_else_does(self):
        """Of two that ask Telegram at once one is refused, so whoever says that it is them waits
        for the end of the question that is on its way."""
        self.there.writes(11, "/start")
        self.done("wrote")
        waiting = self.bots.begun.at("acme")
        order = []
        confirm = waiting.there.confirm
        with mock.patch.object(waiting.there, "confirm",
                               lambda *given: (order.append("confirmed"), confirm(*given))):
            waiting.lock.acquire()
            thread = threading.Thread(target=lambda: self.done("owner", number=11))
            thread.start()
            thread.join(0.3)
            order.append("read")
            waiting.lock.release()
            thread.join(10)
        self.assertEqual(order, ["read", "confirmed"])
        self.assertEqual(self.stands()["bot"]["name"], stand_in.NAME)


class ItsPeople(Case):
    def setUp(self):
        super().setUp()
        self.connected()
        self.store.people.wrote("acme", 99, "Eve", "eve")

    def told(self):
        """What the bot has to say to Eve, once it is sent."""
        self.bots.line("acme").deliver()
        return [fields["text"] for fields in self.there.of("sendMessage")
                if fields["chat_id"] == 99]

    def test_whoever_wrote_gets_a_role_and_another_one_and_is_taken_off(self):
        before = self.stands()
        self.assertEqual(before["wrote"], [
            {"number": 99, "name": "Eve", "at": "eve", "last_at": self.clock.now}])
        now = self.done("role", number=99, role="subscriber")
        self.assertEqual((now["wrote"], now["people"][1]), ([], {
            "number": 99, "name": "Eve", "at": "eve", "role": "subscriber", "blocked": False}))
        self.clock.now += 60
        self.done("role", number=99, role="subscriber")
        [said] = self.told()
        self.assertIn("is Subscriber now", said)
        self.done("role", number=99, role="maintenance")
        self.assertEqual(len(self.told()), 2)
        self.assertEqual(len(self.done("role", number=99, role=None)["people"]), 1)
        self.assertEqual(len(self.told()), 2)
        self.assertEqual(self.changes()[:3], [
            ("page", "bot_person_removed", "99"), ("page", "bot_role", "99: maintenance"),
            ("page", "bot_role", "99: subscriber")])

    def test_the_owner_stays_and_nobody_else_becomes_one(self):
        self.refuses(403, "not_yours", "role", number=11, role="admin")
        self.refuses(403, "not_yours", "role", number=11, role=None)
        self.refuses(403, "not_yours", "role", number=99, role="owner")
        self.refuses(400, "no_role", "role", number=99, role="guest")
        self.refuses(404, "no_person", "role", number=5, role="admin")
        self.refuses(400, "bad_request", "role", number="99", role="admin")
        self.assertEqual([one["role"] for one in self.stands()["people"]], ["owner"])

    def test_the_roles_have_their_words_from_the_server(self):
        roles = self.stands()["roles"]
        self.assertEqual([role["title"] for role in roles],
                         ["Owner", "Admin", "Subscriber", "Maintenance only"])
        self.assertTrue(all(role["sees"] and not role["sees"].endswith(".") for role in roles))


class HowItStands(Case):
    def test_whether_it_works(self):
        self.connected()
        first = self.stands()["bot"]
        self.assertEqual((first["connected_at"], first["token"], first["well_at"],
                          first["failed_at"], first["failure"]),
                         (self.clock.now, True, None, None, ""))
        self.clock.now += 60
        self.store.people.failed("acme", "Telegram cannot be reached: no network")
        failing = self.stands()["bot"]
        self.assertEqual((failing["failed_at"], failing["failure"]),
                         (self.clock.now, "Telegram cannot be reached: no network"))
        self.clock.now += 60
        self.store.people.well("acme")
        self.assertEqual((self.stands()["bot"]["well_at"], self.stands()["bot"]["failed_at"]),
                         (self.clock.now, None))
        self.file.unlink()
        self.assertFalse(self.stands()["bot"]["token"])

    def test_what_is_said_of_the_speech_model_on_its_way(self):
        """The part of the bot that follows the calls knows it."""
        self.connected()
        self.assertEqual(self.stands()["model"], "", "a bot without that part")
        listener = Listener(self.store)
        listener.job, listener.fetches = "acme", "The server fetches it."
        self.bots.add(live_bot.Calls(listener))
        self.assertEqual(self.stands()["model"], "The server fetches it.")
        self.assertEqual(self.done("disconnect")["model"], "")

    def test_whether_there_is_a_name_to_listen_for(self):
        self.connected()
        self.assertIs(self.stands()["nameless"], False, "a bot without that part")
        self.bots.add(live_bot.Calls(Listener(self.store)))
        self.assertIs(self.stands()["nameless"], True)
        self.store.job_settings.change("acme", {"person": "Maria Santos"}, "command")
        self.assertIs(self.stands()["nameless"], False)

    def test_it_is_taken_away_with_its_people_and_its_token(self):
        self.connected()
        now = self.done("disconnect")
        self.assertEqual((now["bot"], now["people"], self.file.exists()), (None, [], False))
        self.assertEqual(self.changes()[0], ("page", "bot_disconnected", stand_in.NAME))
        self.assertIsNone(self.done("disconnect")["bot"])


class WhoMay(Case):
    DOES = (("connect", {"token": stand_in.TOKEN}), ("wrote", {}), ("owner", {"number": 11}),
            ("cancel", {}), ("role", {"number": 99, "role": "admin"}), ("disconnect", {}))

    def test_a_key_that_only_reads_sees_it_and_does_nothing(self):
        self.connected()
        key = self.looking()
        self.assertEqual(self.stands(token=key), self.stands())
        for what, body in self.DOES:
            with self.subTest(what=what):
                status, answer = self.send(what, body, token=key)
                self.assertEqual((status, answer["error"]), (403, "read_only"))
        self.assertEqual((len(self.changes()), self.there.asked), (1, []))

    def test_the_page_of_another_origin_does_nothing(self):
        for what, body in self.DOES:
            with self.subTest(what=what):
                status, answer = self.send(what, body, headers={"Origin": "http://example.com"})
                self.assertEqual((status, answer["error"]), (403, "other_origin"))
        self.assertEqual(self.there.asked, [])

    def test_a_program_of_the_owner_is_held_to_the_same_keys(self):
        program = {"token": served.OWNER, "headers": {}}
        for what, body in self.DOES:
            for wrong in ({**body, "note": 1}, {} if body else {"token": "x"}):
                with self.subTest(what=what, body=wrong):
                    status, answer = self.send(what, wrong, **program)
                    self.assertEqual((status, answer["error"]), (400, "bad_request"))
                    self.assertNotIn(SECRET, answer["message"])
        self.connected()
        self.assertEqual(self.send("disconnect", {}, **program)[0], 200)
        self.assertEqual(self.changes()[0][0], "program")

    def test_an_address_that_is_none(self):
        owner = {"token": served.OWNER}
        for method, path in (("GET", f"{BOT}/connect"), ("POST", BOT), ("GET", f"{BOT}/"),
                             ("POST", f"{BOT}/hand"), ("GET", f"{BOT}/token")):
            with self.subTest(method=method, path=path):
                self.assertEqual(self.ask(method, path, {} if method == "POST" else None,
                                          **owner)[0], 404)
        status, answer = self.ask("GET", "/v1/owner/jobs/nowhere/bot", **owner)
        self.assertEqual((status, answer["error"]), (404, "no_job"))


if __name__ == "__main__":
    unittest.main()
