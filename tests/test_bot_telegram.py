"""The requests to Telegram: what they bring, what becomes of one that fails, and the token in none
of it."""

import logging
import socket
import ssl
import threading
import time
import traceback
import unittest
from unittest import mock

from jobos import network
from jobos.server.bot import telegram
from jobos.server.bot.telegram import Telegram, TelegramError
from tests import telegram_stand_in
from tests.telegram_stand_in import SILENT, TOKEN, StandIn, refusal

SECRET = TOKEN.partition(":")[2]
ASKS = network.have_windows_ask     # unreplaced


class Case(unittest.TestCase):
    def setUp(self):
        self.there = StandIn().start()
        self.addCleanup(self.there.stop)
        self.telegram = Telegram(TOKEN, self.there.address)
        self.addCleanup(self.telegram.close)

    def refused(self, *arguments, **fields) -> TelegramError:
        with self.assertRaises(TelegramError) as caught:
            self.telegram.call(*arguments, **fields)
        return caught.exception


class Calls(Case):
    def test_a_request_brings_its_result(self):
        self.assertEqual(self.telegram.call("getMe")["username"], telegram_stand_in.NAME)
        sent = self.telegram.call("sendMessage", chat_id=7, text="Grüße \U0001f600")
        self.assertEqual(sent["message_id"], 101)
        self.assertEqual(self.there.asked, [
            ("getMe", {}), ("sendMessage", {"chat_id": 7, "text": "Grüße \U0001f600"})])
        self.assertEqual(self.there.tokens, {TOKEN})

    def test_a_refusal_has_telegrams_number_and_words(self):
        self.there.answers["sendMessage"] = [
            telegram_stand_in.BLOCKED, telegram_stand_in.slow_down(7)]
        blocked, slower = self.refused("sendMessage"), self.refused("sendMessage")
        self.assertEqual((blocked.status, blocked.retry_after, blocked.maybe), (403, 0, False))
        self.assertEqual(blocked.said, "Forbidden: bot was blocked by the user")
        self.assertEqual((slower.status, slower.retry_after, slower.maybe), (429, 7, False))

    def test_a_fault_of_telegram_may_have_done_the_work(self):
        self.there.answers["sendMessage"] = [refusal(502, "Bad Gateway"), refusal(499, "No")]
        self.assertTrue(self.refused("sendMessage").maybe)
        self.assertFalse(self.refused("sendMessage").maybe)

    def test_an_answer_that_is_not_telegrams_says_so(self):
        for said in (b"<html>Blocked by Acme</html>", b"[]", b'{"ok": false}', b"null",
                     b'{"ok": null, "result": {}}',
                     b'{"ok": false, "error_code": "x", "description": ""}'):
            self.there.answers["getMe"] = [said]
            error = self.refused("getMe")
            self.assertEqual((error.status, error.maybe), (0, True))
            self.assertIn("is not Telegram (status 200)", error.said)

    def test_a_connection_is_used_again_for_a_moment(self):
        for _ in range(3):
            self.telegram.call("getMe")
        self.assertEqual(len(self.there._open), 1)
        first, = self.telegram._idle
        with mock.patch.object(telegram, "FRESH", 0.0):
            self.telegram.call("getMe")
        second, = self.telegram._idle
        self.assertIsNot(first[1], second[1])
        self.assertIsNone(first[1].sock)

    def test_a_connection_that_the_other_end_has_closed_is_not_used_again(self):
        """A request on it would fail as one that may have done its work."""
        self.telegram.call("getMe")
        self.there.stop()
        self.there.start()
        self.assertEqual(self.telegram.call("sendMessage", chat_id=7, text="x")["message_id"], 101)

    def test_a_late_answer_is_not_taken_for_that_of_the_next_request(self):
        answer = StandIn._answer

        def slow(there, token, method, fields):
            if method == "getMe":
                time.sleep(0.5)
            return answer(there, token, method, fields)

        with mock.patch.object(StandIn, "_answer", slow):
            self.refused("getMe", seconds=0.1)
            sent = self.telegram.call("sendMessage", chat_id=7, text="x")
            self.assertEqual(sent["message_id"], 101)

    def test_a_file_is_fetched(self):
        self.there.files["photos/one two.jpg"] = b"\xff\xd8picture"
        with self.assertRaises(TelegramError):
            self.telegram.file("photos/none.jpg")
        self.there.files = {"photos/one%20two.jpg": b"\xff\xd8picture"}
        self.assertEqual(self.telegram.file("photos/one two.jpg"), b"\xff\xd8picture")
        with mock.patch.object(telegram, "PICTURE_BYTES", 8), self.assertRaises(TelegramError):
            self.telegram.file("photos/one two.jpg")


class Updates(Case):
    def test_they_come_again_until_a_later_one_is_asked_for(self):
        first = self.there.writes(7, "one")
        second = self.there.writes(7, "two")
        for _ in range(2):
            self.assertEqual([update["update_id"] for update in self.telegram.updates(0, 0)],
                             [first, second])
        self.assertEqual([update["message"]["text"]
                          for update in self.telegram.updates(second, 0)], ["two"])
        self.assertEqual(self.telegram.updates(second + 1, 0), [])

    def test_one_that_comes_while_telegram_holds_the_request_is_given_at_once(self):
        got = []
        waits = threading.Thread(target=lambda: got.extend(self.telegram.updates(0, 30)))
        began = time.monotonic()
        waits.start()
        self.there.writes(7, "hello")
        waits.join(20)
        self.assertEqual([update["message"]["text"] for update in got], ["hello"])
        self.assertLess(time.monotonic() - began, 15)

    def test_what_is_asked_for_is_named(self):
        self.there.answers["getUpdates"] = [{"ok": True, "result": []}]
        with mock.patch.object(self.telegram, "call", wraps=self.telegram.call) as call:
            self.telegram.updates(5, 0)
        self.assertEqual(call.call_args.kwargs["allowed_updates"],
                         ["message", "callback_query", "my_chat_member"])
        self.assertGreater(call.call_args.kwargs["seconds"], 0)

    def test_the_wait_is_ended_from_outside(self):
        failed = []

        def wait():
            try:
                self.telegram.updates(0, 60)
            except TelegramError as error:
                failed.append(error)

        waits = threading.Thread(target=wait)
        waits.start()
        until = time.monotonic() + 20
        while not self.there.given and time.monotonic() < until:
            time.sleep(0.01)
        self.telegram.close()
        waits.join(20)
        self.assertFalse(waits.is_alive())
        self.assertEqual([error.status for error in failed], [0])
        with self.assertRaisesRegex(TelegramError, "the bot was ended"):
            self.telegram.call("getMe")
        self.assertEqual((self.telegram._idle, self.telegram._waiting), ([], set()))

    def test_a_message_that_is_on_its_way_is_not_cut_off(self):
        sent, go_on = [], threading.Event()

        def answers(*_):
            go_on.wait(20)
            return {"ok": True, "result": {"message_id": 5}}

        with mock.patch.object(StandIn, "_answer", side_effect=answers) as asked:
            sends = threading.Thread(target=lambda: sent.append(
                self.telegram.call("sendMessage", chat_id=7, text="x")))
            sends.start()
            until = time.monotonic() + 20
            while not asked.called and time.monotonic() < until:
                time.sleep(0.01)
            self.telegram.close()
            go_on.set()
            sends.join(20)
        self.assertEqual(sent, [{"message_id": 5}])
        self.assertEqual(self.telegram._idle, [])


class Away(Case):
    def test_a_request_that_never_left_did_nothing(self):
        self.there.stop()
        error = self.refused("sendMessage", chat_id=7, text="x")
        self.assertEqual((error.status, error.maybe), (0, False))
        self.assertIn("Telegram cannot be reached: ", error.said)

    def test_one_that_arrived_and_got_no_answer_may_have_done_its_work(self):
        self.there.answers["sendMessage"] = [SILENT]
        error = self.refused("sendMessage", chat_id=7, text="x")
        self.assertEqual((error.status, error.maybe), (0, True))
        self.assertEqual(len(self.there.of("sendMessage")), 1)

    def test_no_answer_in_time_is_said_with_the_time(self):
        with socket.create_server(("127.0.0.1", 0)) as silent:
            slow = Telegram(TOKEN, f"http://127.0.0.1:{silent.getsockname()[1]}")
            self.addCleanup(slow.close)
            with self.assertRaises(TelegramError) as caught:
                slow.call("getMe", seconds=0.25)
        self.assertTrue(caught.exception.maybe)
        self.assertIn("no answer in 0 seconds", caught.exception.said)

    def test_it_is_there_again_when_the_network_is(self):
        self.telegram.call("getMe")
        self.there.stop()
        self.refused("getMe")
        self.there.start()
        self.assertEqual(self.telegram.call("getMe")["username"], telegram_stand_in.NAME)


class OnANewWindows(Case):
    """The store there can lack the authority of Telegram. `refusals` says how many connections
    refuse its certificate, each of them for good, and `made` has all of them."""

    def setUp(self):
        super().setUp()
        self.refusals, self.made, self.asked = 1, [], []
        real = self.telegram._connection

        def made():
            self.made.append(real())
            if self.refusals:
                self.refusals -= 1
                refused = ssl.SSLCertVerificationError(1, "and more")
                refused.verify_message = "unable to get local issuer certificate"
                self.made[-1].connect = mock.Mock(side_effect=refused)
            return self.made[-1]

        self.enterContext(mock.patch.object(self.telegram, "_connection", made))
        self.enterContext(mock.patch.object(network, "have_windows_ask", self.windows))

    def windows(self, address, seconds, over, straight):
        self.asked.append((address, seconds))
        return True

    def test_windows_is_had_to_ask_and_a_new_connection_goes_through(self):
        self.assertEqual(self.telegram.call("getMe")["username"], telegram_stand_in.NAME)
        self.assertEqual((len(self.made), self.asked),
                         (2, [(self.there.address.removeprefix("http://"), telegram.SECONDS)]))
        self.telegram.call("getMe")
        self.assertEqual(len(self.made), 2, "that one is used again")
        self.assertEqual(self.telegram._waiting, set())

    def test_one_that_is_refused_after_that_too_is_refused_in_the_same_words(self):
        self.refusals = 2
        error = self.refused("sendMessage")
        self.assertEqual((error.said, error.maybe), (
            "Telegram cannot be reached: its certificate was refused: unable to get local issuer "
            "certificate", False))
        self.assertEqual((len(self.made), len(self.asked)), (2, 1))

    def test_it_is_not_asked_at_every_try(self):
        """The bot tries again every few seconds, also behind a proxy whose certificate is refused
        for good."""
        self.refusals = 9
        curl = mock.MagicMock()
        curl.return_value.__enter__.return_value.poll.return_value = 0
        with mock.patch.object(network, "have_windows_ask", ASKS), \
                mock.patch.dict(network._asked, clear=True), \
                mock.patch.object(network.sys, "platform", "win32"), \
                mock.patch.object(network.subprocess, "Popen", curl):
            for _ in range(3):
                self.refused("getMe")
        self.assertEqual((curl.call_count, len(self.made)), (1, 4))

    def test_the_wait_for_messages_can_be_ended_after_it_as_ever(self):
        waits = threading.Thread(target=lambda: self.refused("getUpdates", 60, timeout=60))
        waits.start()
        until = time.monotonic() + 20
        while not self.there.given and time.monotonic() < until:
            time.sleep(0.01)
        self.telegram.close()
        waits.join(20)
        self.assertFalse(waits.is_alive())

    def test_an_end_does_not_wait_for_windows(self):
        began, ended = threading.Event(), []

        def asks(address, seconds, over, straight):
            began.set()
            until = time.monotonic() + 20
            while not over() and time.monotonic() < until:
                time.sleep(0.01)
            return True

        with mock.patch.object(network, "have_windows_ask", asks):
            waits = threading.Thread(target=lambda: ended.append(self.refused("getUpdates").said))
            waits.start()
            self.assertTrue(began.wait(20))
            self.telegram.close()
            waits.join(10)
        self.assertEqual(ended, ["Telegram cannot be reached: the bot was ended"])
        self.assertEqual(len(self.made), 1, "and nothing is begun after it")


class Token(Case):
    def test_only_a_token_is_one(self):
        self.assertEqual(telegram.checked(f" {TOKEN}\n"), TOKEN)
        for text in ("", "hello", "12345", ":" + SECRET, "12345:short", f"{TOKEN} {TOKEN}",
                     f"{TOKEN}/getMe", f"{TOKEN}\n{TOKEN}"):
            with self.assertRaisesRegex(ValueError, "not the token of a bot") as caught:
                telegram.checked(text)
            if text:
                self.assertNotIn(SECRET, str(caught.exception))

    def holds_no_token(self, error: BaseException):
        told = "".join(traceback.format_exception(error))
        while error is not None:
            told += f"{error} {error!r} {vars(error)}"
            error = error.__cause__ or error.__context__
        self.assertNotIn(SECRET, told)

    def test_no_error_has_it(self):
        address = f"cannot open https://api.telegram.org/bot{TOKEN.replace(':', '%3A')}/getMe"
        raised = [OSError(5, address), ValueError(address), RuntimeError(address),
                  TimeoutError(address), OSError(address)]
        for failure in raised:
            with mock.patch("http.client.HTTPConnection.request", side_effect=failure):
                self.holds_no_token(self.refused("getMe"))
        for said in (refusal(404, f"Not Found: /bot{TOKEN}/getMe"), SECRET.encode()):
            self.there.answers["getMe"] = [said]
            self.holds_no_token(self.refused("getMe"))

    def test_an_error_says_what_is_the_matter_all_the_same(self):
        with mock.patch("http.client.HTTPConnection.request", side_effect=OSError(5, TOKEN)):
            self.assertEqual(self.refused("getMe").said, "Telegram cannot be reached: (token)")

    def test_what_is_shown_of_the_object_has_it_not(self):
        with self.assertLogs("jobos", logging.INFO) as logged:
            logging.getLogger("jobos").info("%r %s", self.telegram, self.telegram)
        self.assertNotIn(SECRET, logged.output[0])


class Proxy(unittest.TestCase):
    """The way to Telegram, which none of these tests goes."""

    def way(self, bypass=False, **named):
        with (mock.patch("urllib.request.getproxies", return_value=named),
              mock.patch("urllib.request.proxy_bypass", return_value=bypass) as asked):
            made = Telegram(TOKEN)._connection()
        if named:
            asked.assert_called_once_with("api.telegram.org")
        return made.host, made.port, made._tunnel_host, made._tunnel_headers

    def test_straight_where_there_is_none(self):
        self.assertEqual(self.way()[:3], ("api.telegram.org", 443, None))
        self.assertEqual(self.way(bypass=True, https="http://proxy.example:3128")[:3],
                         ("api.telegram.org", 443, None))

    def test_through_the_one_that_is_named(self):
        for named in ({"https": "http://proxy.example:3128"}, {"https": "proxy.example:3128"},
                      {"all": "http://proxy.example:3128"}):
            host, port, behind, headers = self.way(**named)
            self.assertEqual((host, port, behind), ("proxy.example", 3128, "api.telegram.org"))
            self.assertNotIn("Proxy-Authorization", headers)
        word = "user:p%40ss"
        *_, headers = self.way(https=f"http://{word}@proxy.example")
        self.assertEqual(headers["Proxy-Authorization"], "Basic dXNlcjpwQHNz")

    def test_there_is_no_way_around_one_that_python_cannot_speak_to(self):
        for named in ({"https": "socks5://proxy.example"}, {"socks": "http://proxy.example"},
                      {"https": "https://proxy.example"}):
            with self.assertRaisesRegex(OSError, "cannot speak to the proxy"):
                self.way(**named)

    def test_the_certificate_is_checked_as_everywhere_in_jobos(self):
        checks = ssl.create_default_context()
        for named in ({}, {"https": "http://proxy.example:3128"}):
            with (mock.patch("urllib.request.getproxies", return_value=named),
                  mock.patch("urllib.request.proxy_bypass", return_value=False),
                  mock.patch("jobos.network.context", return_value=checks)):
                self.assertIs(Telegram(TOKEN)._connection()._context, checks)


if __name__ == "__main__":
    unittest.main()
