"""While a sign-in of the page waits for its browser, the address with it can stand on the screen.
Until it is used or too old, whoever asks with the owner token is given no picture and no words of
that time. The listener is a real one, and so are the tools of the agent."""

import json
import tempfile
import threading
import time
import unittest
from datetime import datetime, timezone
from unittest import mock

from jobos import hermes
from jobos.hermes_plugin import tools
from jobos.server import app, page, present
from jobos.server.downloads import Downloads
from tests import test_hermes_plugin as plugin
from tests.test_mcp_tools import Served, registered
from tests.test_server_page import OWNER, T0, Clock, PageCase

JOB = "/v1/owner/jobs/acme/"

SAID = ("JobOS's page is being opened in the browser, with a sign-in in its address that is for "
        "the person alone. Until the browser is signed in, nothing is given of what is on the "
        "screen from that moment on. Tell the person so now, and do not wait for it: once the page "
        "is open, or in {}, this can be asked again.")

UP_TO = ("frame?at={}", "play?at={}", "activity?start=0&end={}", "search?words=x&end={}",
         "front?start=0&end={}")
"""What can show a screen of up to a moment that the question names."""

UP_TO_NOW = (("GET", "search?at=5&day=2026-03-01&words=x"), ("GET", "front?at=5&day=2026-03-01"),
             ("GET", "work?at=5&end=5"),
             *(("GET" if what == "work/piece" else "POST", what + "?at=5&end=5&day=2026-03-01")
               for what in ("now", "work/piece", "work/names", "work/set", "work/join",
                            "work/put")))
"""What can hold the words of a screen up to now, or have the recording of it brought. The query of
each has a moment under every key that the request does not go by."""

WITHOUT = ("segments", "timeline?start=0&end=9000000000", "text", "meetings", "notes", "brief",
           "tasks", "work/hours?from=2026-03-13&to=2026-03-14")
"""What has neither a picture nor a word of a screen."""


class Tickets(unittest.TestCase):
    """What the server knows of the tickets that are not used. Nothing listens here."""

    def setUp(self):
        self.clock = Clock()
        self.access = page.Access(self.clock)

    def test_one_that_may_change_something_counts_until_it_is_used_or_too_old(self):
        self.assertIsNone(self.access.unused(self.clock.now + 1))
        ticket = self.access.ticket()
        self.assertEqual(self.access.unused(self.clock.now + 1), self.clock.now + 120)
        self.access.exchange(ticket)
        self.assertIsNone(self.access.unused(self.clock.now + 1))
        self.access.ticket()
        self.clock.now += 120
        self.assertEqual(self.access.unused(self.clock.now), self.clock.now)
        self.clock.now += 1
        self.assertIsNone(self.access.unused(self.clock.now))

    def test_it_counts_for_what_goes_on_after_it_was_made(self):
        self.access.ticket()
        self.assertIsNone(self.access.unused(self.clock.now))
        self.assertTrue(self.access.unused(self.clock.now + 0.125))

    def test_of_several_the_last_one_says_how_long(self):
        made = self.clock.now
        self.access.ticket()
        self.clock.now += 30
        last = self.access.ticket()
        self.assertEqual(self.access.unused(made + 60), made + 150)
        self.assertEqual(self.access.unused(made + 20), made + 120, "the other was not made yet")
        self.access.exchange(last)
        self.assertEqual(self.access.unused(made + 60), made + 120)

    def test_a_tool_waits_longer_for_its_answer_than_the_server_does_with_it(self):
        self.assertLess(page.HOLDS + tools.WAIT, tools.TIMEOUT)

    def test_one_that_only_reads_does_not_count(self):
        self.access.ticket(read_only=True)
        self.assertIsNone(self.access.unused(self.clock.now + 1))


class Asked(PageCase):
    """The owner's questions at the listener."""

    def setUp(self):
        super().setUp()
        self.clock.now = float(T0)
        self.waits(0.125)

    def waits(self, seconds):
        """Have an answer wait so long for a sign-in to be used."""
        patch = mock.patch.object(page, "HOLDS", seconds)
        patch.start()
        self.addCleanup(patch.stop)

    def owner(self, path, method="GET"):
        return self.ask(method, JOB + path, {} if method == "POST" else None, token=OWNER)

    def is_held(self, path, method="GET"):
        answer = self.owner(path, method)
        return answer.status == 409 and answer.error[1] == "page_opens"

    def later(self, does, *args):
        """Do something while the test waits for an answer."""
        timer = threading.Timer(0.25, does, args)
        timer.start()
        self.addCleanup(timer.join)

    def test_the_answer_comes_once_the_sign_in_is_used_and_others_are_answered_meanwhile(self):
        self.waits(60)
        ticket, others = self.ticket(), []

        def signs_in():
            others.append(self.ask("GET", "/v1/owner/jobs", token=OWNER).status)
            others.append(self.ask("POST", "/v1/page/session", {"ticket": ticket}).status)

        began = time.monotonic()
        self.later(signs_in)
        # Nothing was recorded then. That the records were asked says that it was let through.
        self.assertEqual(self.owner(f"frame?at={self.clock.now:.0f}").error, (404, "no_picture"))
        self.assertGreaterEqual(time.monotonic() - began, 0.25)
        self.assertEqual(others, [200, 201])

    def test_one_that_nobody_uses_is_told_and_what_was_asked_for_is_given_once_it_is_too_old(self):
        self.ticket()
        for passes, left in ((0, "120 seconds"), (20.5, "100 seconds"), (98.5, "1 second"),
                             (1, "1 second")):
            self.clock.now += passes
            answer = self.owner(f"frame?at={self.clock.now:.0f}")
            self.assertEqual((answer.status, answer.json()),
                             (409, {"error": "page_opens", "message": SAID.format(left)}))
        self.clock.now += 1
        self.assertEqual(self.owner(f"frame?at={self.clock.now:.0f}").error, (404, "no_picture"))

    def test_every_answer_that_can_show_a_screen_of_that_time_waits(self):
        self.ticket()
        for path in UP_TO:
            self.assertTrue(self.is_held(path.format(int(self.clock.now))), path)
            self.assertTrue(self.is_held(path.replace("{}", "soon")), "no moment can be read")
        for method, path in UP_TO_NOW:
            self.assertTrue(self.is_held(path, method), path)

    def test_what_ends_before_the_sign_in_was_made_is_given_at_once(self):
        """A file is named by the second in which it begins, so its pictures can be up to a second
        younger than is said of them. A moment is shown by the first picture behind it, and a film
        goes on to its end."""
        self.ticket()
        made = int(self.clock.now)
        for path, behind in zip(UP_TO, (6, 321, 1, 1, 1), strict=True):
            self.assertFalse(self.is_held(path.format(made - behind)), path)
            self.assertTrue(self.is_held(path.format(made - behind + 1)), path)
        self.assertFalse(self.is_held(f"frame?at={made - 6.5}"))
        self.assertTrue(self.is_held(f"frame?at={made - 5.5}"))

    def test_a_day_is_over_at_its_end_by_the_clock_of_the_job(self):
        self.store.job_settings.change("acme", {"zone": "Pacific/Kiritimati"}, "command")  # UTC+14
        midnight = datetime(2026, 3, 14, 10, tzinfo=timezone.utc).timestamp()
        for made, held in ((midnight - 1, True), (midnight, True), (midnight + 1, False)):
            self.clock.now = made
            ticket = self.ticket()
            self.assertEqual(self.is_held("work?day=2026-03-14"), held, made - midnight)
            self.assertTrue(self.is_held("work?day=2026-03-15"))
            self.service.page.exchange(ticket)
        self.ticket()
        self.assertTrue(self.is_held("work?day=yesterday"))

    def test_a_finished_file_is_given_by_the_end_of_its_stretch(self):
        self.service.downloads = Downloads(self.store, self.archive)
        with self.store.transaction() as db:
            db.executemany(
                "INSERT INTO downloads (job, clients, first, last, state, bytes, count, done, "
                "asked_at) VALUES ('acme', '[]', 0, ?, 'waiting', 0, 0, 0, 0)",
                [(T0 - 1,), (T0,)])
        self.ticket()
        self.assertEqual([self.owner(f"downloads/{number}/pass", "POST").error
                          for number in (1, 2, 3)],
                         [(400, "bad_request"), (409, "page_opens"), (404, "no_download")])
        self.assertFalse(self.is_held("downloads"))
        self.assertFalse(self.is_held("downloads/2/delete", "POST"))

    def test_what_has_nothing_of_a_screen_waits_for_nothing(self):
        self.waits(60)
        self.ticket()
        for path in WITHOUT:
            self.assertEqual(self.owner(path).status, 200, path)
        self.assertEqual(self.owner("notes", "POST").status, 400)

    def test_one_that_only_reads_holds_nothing_up(self):
        self.waits(60)
        self.assertEqual(self.ask("POST", "/v1/owner/page-ticket", {"read_only": True},
                                  token=OWNER).status, 201)
        self.assertEqual(self.owner(f"frame?at={self.clock.now:.0f}").error, (404, "no_picture"))

    def test_of_two_both_have_to_be_used(self):
        first, second = self.ticket(), self.ticket()
        for ticket, held in ((first, True), (second, False)):
            self.ask("POST", "/v1/page/session", {"ticket": ticket})
            self.assertIs(self.is_held(f"frame?at={self.clock.now:.0f}"), held)

    def test_the_page_itself_waits_for_nothing(self):
        key = self.key()
        self.waits(60)
        self.ticket()
        for path, status in ((f"frame?at={self.clock.now:.0f}", 404),
                             (f"play?at={self.clock.now:.0f}", 404), ("work", 200)):
            self.assertEqual(self.ask("GET", JOB + path, token=key).status, status, path)

    def test_while_no_sign_in_waits_no_question_is_looked_at(self):
        self.service.page.exchange(self.ticket())
        with mock.patch.object(page, "_shows", side_effect=AssertionError("looked at")):
            self.assertEqual(self.owner("frame?at=1").error, (404, "no_picture"))

    def test_nobody_is_told_of_it_without_the_owner_token(self):
        self.waits(60)
        self.ticket()
        self.assertEqual(self.ask("GET", JOB + f"frame?at={T0}", token="another").status, 401)

    def test_the_end_of_the_server_ends_the_wait_and_gives_nothing(self):
        self.waits(60)
        self.ticket()
        began = time.monotonic()
        self.later(self.service.stopping.set)
        self.assertTrue(self.is_held("now", "POST"))
        self.assertLess(time.monotonic() - began, 30)


@unittest.skipUnless(plugin.FFMPEG, "the pictures of this test are made with ffmpeg")
class ByTheTools(Served):
    """What an agent reads, from the plugin in Hermes and from `jobos mcp`."""

    def setUp(self):
        super().setUp()
        self.video(self.laptop, self.t0)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for patch in (mock.patch.object(page, "HOLDS", 0.125),
                      mock.patch.object(tempfile, "tempdir", tmp.name)):
            patch.start()
            self.addCleanup(patch.stop)
        self.settings = hermes.settings(self.dirs, "acme")
        self.before = plugin.local(int(time.time()) - 20)
        self.ticket = json.loads(tools.Server(self.settings).post("/v1/owner/page-ticket", {}))[
            "ticket"]

    def asks(self, name, **args):
        """What the tool answers, and which of the job's addresses it asked for that."""
        asked, real = [], tools.Server._ask

        def ask(server, method, target, *rest, **more):
            asked.append(target.partition("/jobs/acme/")[2].partition("?")[0])
            return real(server, method, target, *rest, **more)

        with mock.patch.object(tools.Server, "_ask", ask):
            return json.loads(registered(self.settings)[name][2](
                args, task_id="t1", session_id="s1")), asked

    def is_told(self, answer):
        self.assertRegex(answer.get("error", ""),
                         SAID.replace(".", r"\.").format("[0-9]+ seconds?"))
        self.assertEqual(answer["code"], "page_opens")
        self.assertNotIn("failed", answer, "an agent leaves tools out that fail a few times")

    def test_an_agent_that_asks_for_the_screen_as_it_is_now_is_told_so_after_one_wait(self):
        for name, args in (("jobos_screen", {}), ("jobos_activity", {"minutes": 5})):
            answer, asked = self.asks(name, **args)
            self.is_told(answer)
            self.assertEqual([one for one in asked if one in ("now", "frame", "activity")], ["now"])

    def test_it_is_told_the_same_where_it_searches_or_asks_for_today(self):
        for name, args in (("jobos_search", {"words": "ticket"}), ("jobos_work", {})):
            self.is_told(self.asks(name, **args)[0])

    def test_an_earlier_picture_is_given(self):
        self.assertIn("path", self.asks("jobos_screen", at=plugin.local(self.t0 + 2))[0])

    def test_of_an_earlier_moment_that_is_not_here_yet_it_is_told_what_is_known(self):
        answer, asked = self.asks("jobos_screen", at=self.before)
        self.assertEqual([one for one in asked if one in ("now", "frame")], ["now", "frame"])
        self.assertNotIn("error", answer)

    def test_by_the_command_it_is_told_the_same(self):
        text, _ = self.call(self.program(), "jobos_screen", {})
        self.is_told(json.loads(text))

    def test_the_picture_is_given_once_the_browser_is_signed_in(self):
        tools.Server(self.settings).post("/v1/page/session", {"ticket": self.ticket})
        self.assertIn("path", self.asks("jobos_screen")[0])

    def test_from_a_server_that_brings_no_recording_of_now_the_last_picture_is_given(self):
        """As from one that does not know that request."""
        tools.Server(self.settings).post("/v1/page/session", {"ticket": self.ticket})
        with mock.patch.object(app, "OWNERS", [one for one in app.OWNERS
                                               if one is not present.owner]):
            self.assertIn("path", self.asks("jobos_screen")[0])

    def test_a_server_that_is_told_to_end_ends_the_wait(self):
        with mock.patch.object(page, "HOLDS", 60):
            began = time.monotonic()
            timer = threading.Timer(0.25, self.stop.set)
            timer.start()
            self.addCleanup(timer.join)
            self.assertIn("error", self.asks("jobos_search", words="ticket")[0])
            self.assertLess(time.monotonic() - began, 20)


if __name__ == "__main__":
    unittest.main()
