"""The client of Hermes's gateway (`jobos.server.gateway`), against a stand-in for it that listens
and answers as Hermes Agent 1.1.2 does."""

import base64
import hashlib
import json
import os
import socket
import tempfile
import threading
import time
import types
import unittest
from functools import partial
from pathlib import Path
from unittest import mock

from jobos import files, windows_rights
from jobos.server import gateway
from jobos.server.gateway import Told
from tests import gateway_case

PICTURES = {".jpg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}


class Case(unittest.TestCase):
    """An agent whose gateway runs."""

    def setUp(self):
        # A socket has a short name alone: 107 signs on Linux and 103 on macOS.
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(files.patiently, tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home = self.root / "h"
        self.where = self.root / "ask"
        self.its = gateway_case.begin(self, self.home)
        self.how = ""       # what `over` says
        patch = mock.patch.object(gateway, "PATIENCE", 5)
        patch.start()
        self.addCleanup(patch.stop)

    def ask(self, text, chat="", home=None, picture=None, settles=5.0, over=None):
        begins = partial(gateway.begin, where=self.where, source="tool",
                         toolsets=("jobos", "no_mcp"))
        ends = time.monotonic() + 20        # longer than any of these takes

        def until():
            if time.monotonic() > ends:
                raise AssertionError("the question does not end")
            return over() if over else self.how
        return gateway.ask(home or self.home, f"Asked: {text}", chat, begins, picture, until,
                           settles)

    def asked(self, *methods):
        """What the gateway was asked of these methods, in its order."""
        return [params for method, params in self.its.asked if method in methods]

    def methods(self):
        self.until(lambda: "session.detach" in [method for method, _ in self.its.asked])
        return [method for method, _ in self.its.asked]

    def until(self, held, seconds=10):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if held():
                return
            time.sleep(0.01)
        self.fail("it did not come")

    def later(self, how, after=None):
        """Have the question end once the gateway is at it."""
        def then():
            (after or self.its.waits).wait(10)
            self.how = how
        thread = threading.Thread(target=then, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 10)


class Questions(Case):
    def test_an_answer(self):
        told = self.ask("tell It was Tuesday.")
        self.assertEqual(told, Told(True, "It was Tuesday.", next(iter(self.its.chats))))
        self.assertEqual(self.methods(), ["session.create", "prompt.submit", "session.detach"])
        made, = self.asked("session.create")
        self.assertRegex(made.pop("request_id"), "^[0-9a-f]{32}$")
        self.assertRegex(made.pop("title"), "^JobOS [0-9a-f]{16}$")
        self.assertEqual(made, {"source": "tool", "cwd": str(self.where), "row_cwd": "",
                                "toolsets": ["jobos", "no_mcp"]})
        sent, = self.asked("prompt.submit")
        self.assertRegex(sent.pop("input_id"), "^[0-9a-f]{32}$")
        self.assertEqual(sent, {"session_id": told.chat, "text": "Asked: tell It was Tuesday.",
                                "finite": True})
        self.assertEqual(self.asked("session.detach"), [
            {"session_id": told.chat, "subscription_id": "s-1", "end_reason": "cli_close"}])

    def test_two_chats_have_two_titles(self):
        for _ in range(2):
            self.ask("tell a")
        first, second = self.asked("session.create")
        self.assertNotEqual(first["title"], second["title"])
        self.assertNotEqual(first["request_id"], second["request_id"])

    def test_a_chat_is_made_with_a_title_of_its_own(self):
        line = gateway.Line(self.home, lambda: "", 1.0)
        self.addCleanup(line.close)
        made = gateway.begin(line, self.where, "cli", ["jobos"], "Acme: the report")
        self.assertEqual(self.asked("session.create")[0]["title"], "Acme: the report")
        self.assertEqual(self.its.chats[made["stored_session_id"]]["texts"], [])
        self.assertEqual(self.asked("prompt.submit"), [])

    def test_the_next_question_goes_on_in_the_chat(self):
        first = self.ask("tell a")
        second = self.ask("recall", first.chat)
        self.assertEqual(second, Told(True, "tell a | recall", first.chat))
        self.assertEqual(self.asked("session.resume"),
                         [{"session_id": first.chat, "omit_messages": True}])
        self.assertEqual(len(self.its.chats), 1)

    def test_a_chat_that_the_person_has_deleted_is_begun_anew(self):
        first = self.ask("tell a")
        del self.its.chats[first.chat]
        second = self.ask("recall", first.chat)
        self.assertEqual((second.answered, second.text), (True, "recall"))
        self.assertNotEqual(second.chat, first.chat)

    def test_a_picture(self):
        for ending, kind in PICTURES.items():
            with self.subTest(ending=ending):
                self.its.asked.clear()
                picture = os.urandom(70_000)
                told = self.ask("tell a", picture=(ending, picture))
                self.assertTrue(told.answered)
                given, = self.asked("image.attach_bytes")
                self.assertEqual(given["session_id"], told.chat)
                self.assertTrue(given["content_base64"].startswith(f"data:{kind};base64,"))
                sent, = self.asked("prompt.submit")[0]["attachments"]
                self.assertEqual((Path(sent["path"]).parent, sent["mime"]), (self.its.images, kind))
                self.assertEqual(self.its.chats[told.chat]["pictures"], [picture])

    def test_why_there_is_no_answer(self):
        self.assertEqual(self.ask("fails Your key was refused."),
                         Told(False, "Your key was refused.", next(iter(self.its.chats))))
        self.assertEqual(self.ask("empty")[:2], (False, ""))

    def test_what_is_told_of_others_is_no_answer(self):
        self.assertEqual(self.ask("others yes")[:2], (True, "yes"))

    def test_an_end_without_a_number_is_that_of_the_question(self):
        self.assertEqual(self.ask("unnumbered yes")[:2], (True, "yes"))


class Warmed(Case):
    """What is done before anybody asks."""

    def warm(self, home=None):
        gateway.warm(home or self.home, lambda: self.how)

    def test_it_makes_nothing_and_asks_no_model(self):
        self.warm()
        self.assertEqual((self.its.asked, self.its.chats), ([("ping", {})], {}))

    def test_where_the_gateway_cannot_be_asked_nothing_is_done(self):
        self.warm(self.root / "another")
        self.its.verdict = {"state": "starting"}
        self.warm()
        self.its.verdict = {}
        self.how = "ends"
        self.warm()
        self.assertEqual(self.its.asked, [])

    def test_one_that_does_not_know_it(self):
        self.its.refuses = {"ping": "unknown method: ping"}
        self.warm()
        self.assertEqual(self.its.asked, [("ping", {})])

    def test_one_that_hangs_is_left_at_the_end(self):
        self.its.silent = {"ping"}
        began = time.monotonic()
        threading.Timer(0.5, setattr, (self, "how", "ends")).start()
        with mock.patch.object(gateway, "PATIENCE", 20):
            self.warm()
        self.assertTrue(0.4 < time.monotonic() - began < 5)
        self.assertEqual(self.its.asked, [("ping", {})])


class Pictures(Case):
    """The file that the gateway makes of a picture. The chat has a copy, which goes with it. This
    one would stay for a day, and it can be the person's screen."""

    PICTURE = (".png", b"a picture")

    def setUp(self):
        super().setUp()
        self.its.images.mkdir(parents=True)
        (self.its.images / "upload_theirs.png").write_bytes(b"of another chat")

    def left(self):
        return sorted(path.name for path in self.its.images.iterdir())

    def nothing_left(self):
        self.assertEqual(self.left(), ["upload_theirs.png"])
        self.assertEqual(len(self.asked("image.attach_bytes")), 1)

    def test_it_is_gone_once_the_gateway_has_the_question(self):
        told = []
        thread = threading.Thread(
            target=lambda: told.append(self.ask("hold yes", picture=self.PICTURE)))
        thread.start()
        self.addCleanup(thread.join, 10)
        self.assertTrue(self.its.waits.wait(10))
        self.until(lambda: len(self.left()) == 1)
        self.its.go.set()
        thread.join(10)
        self.assertEqual(told[0][:2], (True, "yes"))
        self.nothing_left()
        self.assertEqual(self.its.chats[told[0].chat]["pictures"], [b"a picture"])

    def test_it_is_gone_where_the_question_is_not_taken(self):
        for refusal in ("runtime_draining", "storage_unavailable"):
            with self.subTest(refusal=refusal):
                self.its.asked.clear()
                self.its.refuses = {"prompt.submit": refusal}
                self.ask("tell a", picture=self.PICTURE)
                self.nothing_left()

    def test_it_is_gone_where_the_gateway_ends_in_between(self):
        self.its.breaks = {"prompt.submit"}
        self.assertFalse(self.ask("tell a", picture=self.PICTURE).answered)
        self.nothing_left()

    def test_it_is_gone_where_the_question_is_over_by_then(self):
        def over():
            self.how = self.how or ("stopped" if len(self.left()) > 1 else "")
            return self.how
        self.assertEqual(self.ask("tell a", picture=self.PICTURE, over=over).how, "stopped")
        self.assertEqual(self.asked("prompt.submit"), [])
        self.nothing_left()

    def test_the_folder_of_an_older_hermes(self):
        self.its.images = self.home / "image_cache"
        self.assertTrue(self.ask("tell a", picture=self.PICTURE).answered)
        self.assertEqual(self.left(), [])

    def test_a_folder_that_is_a_link_to_another_disk(self):
        for path in self.its.images.iterdir():
            path.unlink()
        self.its.images.rmdir()
        (self.root / "disk").mkdir()
        try:
            self.its.images.symlink_to(self.root / "disk", target_is_directory=True)
        except OSError:
            self.skipTest("this account of Windows may make no link")
        self.assertTrue(self.ask("tell a", picture=self.PICTURE).answered)
        self.assertEqual(self.left(), [])

    def test_no_other_file_is_touched(self):
        other = self.home / "cache" / "upload_1.png"
        other.write_bytes(b"of the person")
        for path in (other, self.its.images / ".." / "upload_1.png"):
            with self.subTest(path=path):
                self.its.staged = path
                self.assertTrue(self.ask("tell a", picture=self.PICTURE).answered)
                self.assertEqual(other.read_bytes(), b"of the person")

    def test_one_that_is_gone_or_stays_is_no_error(self):
        for error in (FileNotFoundError, PermissionError):
            with self.subTest(error=error), \
                    mock.patch.object(files.os, "unlink", side_effect=error), \
                    mock.patch.object(files, "PATIENCE", 1):
                self.assertTrue(self.ask("tell a", picture=self.PICTURE).answered)


class Ends(Case):
    """A question that is ended before its answer."""

    def test_one_is_ended_in_the_gateway(self):
        self.later("stopped")
        told = self.ask("wait")
        self.assertEqual(told, Told(False, "", next(iter(self.its.chats)), "stopped"))
        self.assertEqual(self.asked("session.interrupt"),
                         [{"session_id": told.chat, "execution_generation": 1}])

    def test_the_turn_that_is_ended_is_that_of_the_question(self):
        chat = self.ask("tell a").chat
        self.later("late")
        self.assertEqual(self.ask("wait", chat).how, "late")
        self.assertEqual(self.asked("session.interrupt")[0]["execution_generation"], 2)

    def test_one_that_has_not_begun_is_ended_once_it_has(self):
        self.later("stopped")
        threading.Timer(0.5, self.its.go.set).start()
        self.assertEqual(self.ask("late")[1:], ("", next(iter(self.its.chats)), "stopped", False))
        self.assertEqual(len(self.asked("session.interrupt")), 1)

    def test_an_answer_that_came_at_the_last_moment_counts(self):
        self.later("stopped")
        self.assertEqual(self.ask("last yes")[:2], (True, "yes"))

    def test_the_gateway_may_be_at_work_still(self):
        self.later("stopped")
        began = time.monotonic()
        told = self.ask("deaf", settles=0.5)
        self.assertEqual(told, Told(False, "", next(iter(self.its.chats)), "stopped", True))
        self.assertLess(time.monotonic() - began, 5)

    def test_the_time_to_end_begins_with_the_end(self):
        """What takes longer than `settles` is waited for as long as it may go on."""
        threading.Timer(0.6, self.its.go.set).start()
        self.assertEqual(self.ask("hold yes", settles=0.1)[:2], (True, "yes"))

    def test_nothing_is_asked_of_one_that_is_over(self):
        self.how = "stopped"
        self.assertEqual(self.ask("tell a", "local-1"), Told(False, "", "local-1", "stopped"))
        self.how = ""
        self.ask("tell b")      # so that what came before has been read by now
        self.assertEqual([asked["verb"] for asked in self.its.controls],
                         ["resolve-profile", "session-ticket"])
        self.assertEqual(self.methods().count("session.resume"), 0)

    def soon(self, told, *args, **more):
        """A gateway hangs, and the question ends all the same soon after its stop."""
        began = time.monotonic()
        with mock.patch.object(gateway, "PATIENCE", 20):
            self.assertEqual(self.ask(*args, **more), told)
        self.assertLess(time.monotonic() - began, 5)

    def test_one_that_ends_on_the_way_in_waits_for_nothing(self):
        for step in ("resolve-profile", "session-ticket", "GET"):
            with self.subTest(step=step):
                self.its.silent = {step}
                self.its.controls.clear()

                def over(step=step):
                    at = {asked["verb"] for asked in self.its.controls}
                    return "stopped" if step in at or step == "GET" and self.its.heads else ""
                self.soon(Told(False, "", "", "stopped"), "tell a", settles=20, over=over)
        self.assertEqual(self.its.asked, [])

    def test_a_step_that_makes_something_has_the_time_to_end(self):
        """What it has made is known by its answer alone."""
        for step, picture in (("session.create", None), ("image.attach_bytes", (".png", b"a"))):
            with self.subTest(step=step):
                self.its.silent = {step}
                self.its.asked.clear()
                self.its.chats.clear()
                began = time.monotonic()
                with mock.patch.object(gateway, "PATIENCE", 20):
                    told = self.ask("tell a", picture=picture, settles=0.5,
                                    over=lambda step=step: "stopped" if self.asked(step) else "")
                self.assertEqual(told, Told(False, "", "".join(self.its.chats), "stopped"))
                self.assertTrue(0.5 <= time.monotonic() - began < 5)
        self.its.silent, self.its.slow = set(), {"session.create": 0.5}
        self.its.asked.clear()
        self.its.chats.clear()
        told = self.ask("tell a", over=lambda: "stopped" if self.asked("session.create") else "")
        self.assertEqual(told, Told(False, "", "".join(self.its.chats), "stopped"))
        self.assertNotEqual(told.chat, "")
        self.assertEqual(self.asked("prompt.submit"), [])

    def test_one_that_reads_nothing_more_is_given_up(self):
        self.its.full = {"session.create"}
        picture = ".png", b"a" * (24 << 20)     # more than waits on the way to it
        ends = time.monotonic() + 1
        self.soon(Told(False, "", mock.ANY, "stopped"), "tell a", picture=picture, settles=0.5,
                  over=lambda: "stopped" if time.monotonic() > ends else "")
        self.assertEqual(self.asked("image.attach_bytes"), [])

    def test_one_that_says_nothing_of_the_question_may_be_at_work(self):
        self.its.silent = {"prompt.submit"}
        self.soon(Told(False, "", mock.ANY, "stopped", True), "tell a", settles=0.5,
                  over=lambda: "stopped" if self.asked("prompt.submit") else "")

    def test_one_that_ends_while_its_chat_is_made_is_not_handed_over(self):
        for picture in (None, (".png", b"a")):
            with self.subTest(picture=picture):
                self.its.chats.clear()
                told = self.ask("tell a", picture=picture,
                                over=lambda: "stopped" if self.its.chats else "")
                self.assertEqual(told, Told(False, "", next(iter(self.its.chats)), "stopped"))
        self.assertEqual(self.asked("prompt.submit", "image.attach_bytes"), [])


class NoWay(Case):
    """Where the gateway cannot be asked, None says that it knows nothing of the question."""

    def nothing(self, chat="", home=None, **more):
        self.assertIsNone(self.ask("tell a", chat, home, **more))
        self.assertEqual(self.asked("prompt.submit"), [])

    def test_no_gateway_runs(self):
        self.nothing(home=self.root / "other")

    def test_the_gateway_has_crashed(self):
        self.its.end()
        self.nothing()

    def test_it_refuses_a_step(self):
        for method in ("session.create", "image.attach_bytes"):
            with self.subTest(method=method):
                self.its.refuses = {method: "runtime_draining"}
                self.nothing(picture=(".png", b"a"))
        self.its.chats.clear()
        self.its.refuses = {"session.resume": "runtime_draining"}
        self.nothing("local-1")
        self.assertEqual(self.its.chats, {})

    def test_it_does_not_take_the_question(self):
        for refusal in ("invalid_params", "runtime_draining", "runtime_retired"):
            with self.subTest(refusal=refusal):
                self.its.refuses = {"prompt.submit": refusal}
                self.assertIsNone(self.ask("tell a"))
        self.assertEqual([chat["texts"] for chat in self.its.chats.values()], [[]] * 3)

    def test_it_does_not_answer(self):
        self.its.silent = {"session.create"}
        with mock.patch.object(gateway, "PATIENCE", 0.3):
            began = time.monotonic()
            self.nothing()
        self.assertLess(time.monotonic() - began, 5)

    def test_it_gives_no_ticket(self):
        self.its.gives_tickets = False
        self.nothing()
        self.assertEqual(self.its.heads, [])

    def test_it_is_about_to_be_started_anew(self):
        """It waits for another turn until then, and would leave the question to the next one."""
        self.its.verdict = {"state": "draining", "reason_code": "restart_wait"}
        self.nothing()
        self.assertEqual([one["verb"] for one in self.its.controls], ["resolve-profile"])

    def test_it_is_of_before_an_update(self):
        self.its.verdict = {"install_code_sha": "newer"}
        self.nothing()

    def test_it_does_not_know_what_is_installed(self):
        self.its.verdict = {"install_code_sha": None}
        self.assertTrue(self.ask("tell a").answered)

    def test_its_address_is_another_kind(self):
        port = self.its.door.getsockname()[1]
        for address in (f"wss://127.0.0.1:{port}/api/ws", "ws://192.0.2.1:80/api/ws",
                        "ws://example.com:80/api/ws"):
            with self.subTest(address=address), \
                    mock.patch.object(socket, "create_connection") as connects:
                self.its.endpoint = {"ws_url": address}
                self.nothing()
                connects.assert_not_called()
        self.its.endpoint = {"ws_url": f"ws://localhost:{port}/api/ws"}
        self.assertTrue(self.ask("tell a").answered)

    def test_it_speaks_another_protocol(self):
        self.its.endpoint = {"ws_protocol": "hermes-gateway-v2"}
        self.nothing()
        self.assertEqual(self.its.heads, [])

    def test_it_opens_no_websocket(self):
        for head in ({"status": "403 Forbidden"}, {"Sec-WebSocket-Accept": "x"},
                     {"Sec-WebSocket-Protocol": "x"}):
            with self.subTest(head=head):
                self.its.head = head
                self.nothing()


class HandedOver(Case):
    """Once the gateway has the question, no other way may ask it again."""

    def test_the_connection_breaks(self):
        for does in ("dies", "closes", "says no JSON", "says 7"):
            with self.subTest(does=does):
                told = self.ask(does)
                self.assertEqual(told, Told(False, "", list(self.its.chats)[-1]))

    def test_the_connection_breaks_while_the_question_ends(self):
        self.later("stopped")
        told = self.ask("breaks")
        self.assertEqual(told, Told(False, "", next(iter(self.its.chats)), "stopped", True))

    def test_it_fails_at_the_question(self):
        """It can have taken it before that."""
        for refusal in ("storage_unavailable", "session_busy", "request_failed"):
            with self.subTest(refusal=refusal):
                self.its.refuses = {"prompt.submit": refusal}
                self.assertEqual(self.ask("tell a"), Told(False, "", list(self.its.chats)[-1]))

    def test_it_does_not_say_that_it_has_the_question(self):
        self.its.silent = {"prompt.submit"}
        began = time.monotonic()
        with mock.patch.object(gateway, "TAKES", 0.3):
            self.assertEqual(self.ask("tell a"), Told(False, "", next(iter(self.its.chats))))
        self.assertLess(time.monotonic() - began, gateway.PATIENCE - 1)

    def test_more_comes_than_is_read(self):
        with mock.patch.object(gateway, "MOST", 4000):
            self.assertEqual(self.ask("much 2000")[:2], (False, ""))


class WayIn(Case):
    def test_the_ticket_is_asked_for_and_shown_once(self):
        self.ask("tell a")
        found, ticket = self.its.controls
        self.assertEqual(found, {"protocol": 1, "id": 1, "verb": "resolve-profile",
                                 "params": {"home": str(self.home)}})
        self.assertEqual(ticket["params"], {"profile_id": str(self.home), "instance_id": "i-1",
                                            "purpose": "interactive"})
        (line, heads), = self.its.heads
        self.assertEqual(line, "GET /api/ws HTTP/1.1")
        self.assertEqual(heads["sec-websocket-protocol"],
                         "hermes-gateway-v1, hermes-gateway-ticket.t2")
        self.assertEqual((heads["sec-websocket-version"], heads["upgrade"], heads["connection"]),
                         ("13", "websocket", "Upgrade"))
        self.assertEqual(len(base64.b64decode(heads["sec-websocket-key"])), 16)
        # Hermes refuses a page of a browser by this.
        self.assertNotIn("origin", heads)

    def test_an_agent_is_served_by_the_gateway_of_the_home_above(self):
        agent = self.home / "profiles" / "work"
        agent.mkdir(parents=True)
        self.its.serves = [self.home, agent]
        self.assertTrue(self.ask("tell a", home=agent).answered)
        self.assertEqual(self.its.controls[0]["params"], {"home": str(agent)})
        self.assertEqual(self.its.controls[1]["params"]["profile_id"], str(agent))
        self.its.serves = [self.home]
        self.assertIsNone(self.ask("tell a", home=agent))

    def test_the_agents_own_gateway_is_asked_first(self):
        agent = self.home / "profiles" / "work"
        own = gateway_case.begin(self, agent)
        if files.WINDOWS:       # one pipe for each of the two
            rooms = {self.home: self.its, agent: own}
            patch = mock.patch.object(gateway, "_at_the_pipe",
                                      lambda room, said, left: rooms[room].control(said))
            patch.start()
            self.addCleanup(patch.stop)
        self.its.serves = [self.home, agent]
        self.assertTrue(self.ask("tell a", home=agent).answered)
        self.assertEqual((len(own.chats), self.its.controls), (1, []))
        own.verdict = {"reason_code": "profile_mismatch", "state": "inaccessible"}
        self.assertTrue(self.ask("tell a", home=agent).answered)
        self.assertEqual((len(own.chats), len(self.its.chats)), (1, 1))

    def test_a_home_that_is_named_by_another_way_to_it(self):
        other = self.root / "link"
        try:
            other.symlink_to(self.home, target_is_directory=True)
        except OSError:
            self.skipTest("this account of Windows may make no link")
        self.assertTrue(self.ask("tell a", home=other).answered)
        self.assertEqual(self.its.controls[0]["params"], {"home": str(self.home)})

    @unittest.skipIf(files.WINDOWS, "Windows has a pipe in its place")
    def test_a_socket_that_another_account_can_have_put_there(self):
        at = self.home / "gateway.sock"
        for what, mode, good in ((at, 0o660, 0o600), (at, 0o606, 0o600), (self.home, 0o720, 0o700),
                                 (self.home, 0o702, 0o700)):
            with self.subTest(what=what.name, mode=oct(mode)):
                what.chmod(mode)
                self.assertIsNone(self.ask("tell a"))
                what.chmod(good)
        self.assertEqual(self.its.controls, [])
        with mock.patch.object(os, "getuid", return_value=os.getuid() + 1):
            self.assertIsNone(self.ask("tell a"))
        self.assertEqual(self.its.controls, [])
        self.assertTrue(self.ask("tell a").answered)

    @unittest.skipIf(files.WINDOWS, "Windows has a pipe in its place")
    def test_a_link_to_a_socket_is_none(self):
        at = self.home / "gateway.sock"
        at.rename(self.home / "other.sock")
        at.symlink_to(self.home / "other.sock")
        self.assertIsNone(self.ask("tell a"))
        self.assertEqual(self.its.controls, [])


class Frames(Case):
    """What a WebSocket carries, in the sizes and the pieces in which it can come."""

    def test_answers_of_each_size(self):
        for count in (1, 30, 20_000):
            with self.subTest(count=count):
                self.assertEqual(self.ask(f"much {count}")[:2], (True, "much " * count))

    def test_a_long_question(self):
        text = "tell " + "\u00e4" * 100_000
        self.assertEqual(self.ask(text).text, "\u00e4" * 100_000)

    def test_a_large_picture(self):
        picture = bytes(range(256)) * 40_000        # more than is taken at once on the way
        told = self.ask("tell a", picture=(".png", picture))
        self.assertEqual(self.its.chats[told.chat]["pictures"], [picture])

    def test_an_answer_that_comes_bit_by_bit(self):
        self.its.pieces = 5
        self.assertEqual(self.ask("much 40")[:2], (True, "much " * 40))

    def test_an_answer_in_several_frames(self):
        self.assertEqual(self.ask("pieces yes")[:2], (True, "yes"))
        self.assertEqual(self.its.pongs.get(timeout=10), b"there?")


class Winapi(types.ModuleType):
    """The part of Windows that the pipe of the gateway needs, played."""

    OPEN_EXISTING, FILE_FLAG_OVERLAPPED, WAIT_OBJECT_0 = 3, 0x40000000, 0

    def __init__(self, its, busy=0, silent=False, missing=False):
        super().__init__("_winapi")
        self.its, self.busy, self.silent, self.missing = its, busy, silent, missing
        self.opened, self.waited, self.closed, self.canceled = [], [], [], []
        self.looks = []     # how long is waited for a step at a time
        self.said, self.answer = b"", b""

    @staticmethod
    def failed(number):
        error = FileNotFoundError("gone") if number == 2 else OSError("busy")
        error.winerror = number
        return error

    def CreateFile(self, *words):       # noqa: N802
        self.opened.append(words)
        if self.missing:
            raise self.failed(2)
        if self.busy:
            self.busy -= 1
            raise self.failed(231)
        return 77

    def WaitNamedPipe(self, name, patience):        # noqa: N802
        self.waited.append((name, patience))
        time.sleep(0.001)
        if self.busy:
            raise self.failed(121)      # it is still busy after that time

    def step(self, data=b""):
        outer = self

        class Step:
            event = 5

            def cancel(self):
                outer.canceled.append(self)

            def GetOverlappedResult(self, wait):        # noqa: N802
                return len(data), 0

            def getbuffer(self):
                return data
        return Step(), 0

    def WriteFile(self, held, data, overlapped):        # noqa: N802
        self.said += data
        self.answer = self.its.control(data)
        return self.step()

    def ReadFile(self, held, size, overlapped):     # noqa: N802
        part, self.answer = self.answer[:40], self.answer[40:]
        return self.step(part)

    def WaitForSingleObject(self, event, patience):     # noqa: N802
        self.looks.append(patience)
        time.sleep(0.001)
        return 258 if self.silent and len(self.looks) < 5000 else 0

    def CloseHandle(self, held):        # noqa: N802
        self.closed.append(held)


class Pipe(Case):
    def with_pipe(self, ours=True, **more):
        windows = Winapi(self.its, **more)
        for patch in (mock.patch.dict("sys.modules", {"_winapi": windows}),
                      mock.patch.object(gateway, "WINDOWS", True),
                      mock.patch.object(gateway, "_at_the_pipe", PIPE),
                      mock.patch.object(windows_rights, "listens", lambda held: held + 1),
                      mock.patch.object(windows_rights, "is_ours",
                                        lambda process: ours and process == 78)):
            patch.start()
            self.addCleanup(patch.stop)
        return windows

    def test_it_has_its_name_from_the_home(self):
        windows = self.with_pipe()
        self.assertTrue(self.ask("tell a").answered)
        name = hashlib.sha256(os.path.normcase(str(self.home)).encode()).hexdigest()[:16]
        # To read and to write, of a file that is there, and the other side sees who asks and
        # cannot act as them.
        self.assertEqual(windows.opened, 2 * [(
            rf"\\.\pipe\hermes-gateway-{name}", 0xC0000000, 0, 0, 3, 0x40110000, 0)])
        self.assertEqual(windows.closed, [77, 77])
        self.assertEqual([json.loads(line)["verb"] for line in windows.said.splitlines()],
                         ["resolve-profile", "session-ticket"])

    def test_it_is_busy_for_a_moment(self):
        windows = self.with_pipe(busy=2)
        self.assertTrue(self.ask("tell a").answered)
        self.assertEqual([patience for _, patience in windows.waited], 2 * [1000 * gateway.LOOK])

    def test_it_stays_busy(self):
        windows = self.with_pipe(busy=5000)
        with mock.patch.object(gateway, "PATIENCE", 0.3):
            self.assertIsNone(self.ask("tell a"))
        self.assertGreater(windows.busy, 0)

    def test_there_is_none(self):
        windows = self.with_pipe(missing=True)
        self.assertIsNone(self.ask("tell a"))
        self.assertEqual(len(windows.opened), 1)

    def test_another_account_listens_there(self):
        windows = self.with_pipe(ours=False)
        self.assertIsNone(self.ask("tell a"))
        self.assertEqual((windows.said, windows.closed), (b"", [77]))

    def test_it_does_not_answer(self):
        windows = self.with_pipe(silent=True)
        with mock.patch.object(gateway, "PATIENCE", 0.3):
            self.assertIsNone(self.ask("tell a"))
        self.assertEqual((len(windows.canceled), windows.closed), (1, [77]))

    def test_a_question_ends_while_it_does_not_answer(self):
        windows = self.with_pipe(silent=True)
        with mock.patch.object(gateway, "PATIENCE", 10 ** 6):
            self.assertEqual(self.ask("tell a", over=lambda: "stopped" if windows.said else "").how,
                             "stopped")
        self.assertEqual((len(windows.canceled), windows.closed), (1, [77]))
        self.assertEqual(set(windows.looks), {1000 * gateway.LOOK})

    @unittest.skipUnless(files.WINDOWS, "only Windows has such pipes")
    def test_a_pipe_of_this_account(self):
        import _winapi
        name = rf"\\.\pipe\jobos-test-{os.getpid()}"
        held = _winapi.CreateNamedPipe(name, _winapi.PIPE_ACCESS_DUPLEX, 0, 1, 64, 64, 0, 0)
        self.addCleanup(_winapi.CloseHandle, held)
        other = _winapi.CreateFile(name, 0xC0000000, 0, 0, _winapi.OPEN_EXISTING, 0, 0)
        self.addCleanup(_winapi.CloseHandle, other)
        self.assertEqual(windows_rights.listens(other), os.getpid())
        self.assertTrue(windows_rights.is_ours(os.getpid()))
        # The system's own process.
        try:
            self.assertFalse(windows_rights.is_ours(4))
        except OSError:
            pass


PIPE = gateway._at_the_pipe


if __name__ == "__main__":
    unittest.main()
