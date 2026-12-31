"""What `jobos hermes status` says of the replies that an agent drafts: where they go, whether an
agent asks for a chat to look at, and what keeps one from coming. With the computer of
`tests/test_hermes_status.py`, and the records of its server."""

import contextlib
import os
import time
import unittest

from jobos import hermes
from jobos.hermes_replies import NO_BOT
from jobos.server import looks
from jobos.server.bot.feature import Person
from tests import test_hermes_status as their
from tests.test_hermes_install_replies import (AGAIN, ANA, HERE, NOT_READ, YOURSELF, no_messenger,
                                               sent)
from tests.test_server_tasks import CHAT, delivery, read, said

ON = ("The replies are on. Your agent drafts a reply a few minutes after somebody asks you "
      "something in a work chat. ")
OFF = f"No reply to a colleague is drafted. `{AGAIN} --replies TARGET` has each sent to you."
RESTART = (", although a gateway runs. One that was started before the replies were there asks "
           "after `hermes -p default gateway restart`.")
LOOK = {**their.MEETING, "id": "5b0c4d2e9f17", "name": "jobos-reply-57", "skills": ["jobos:reply"],
        "deliver": "local"}


class Replies(their.Status):
    def setUp(self):
        super().setUp()
        self.looks()
        with self.records() as store:
            client = store.pair(store.invite("acme"), "laptop", "linux")[0]
            store.tasks.file("acme", client.id, delivery(read(said(5))))

    @contextlib.contextmanager
    def records(self):
        with contextlib.closing(hermes.Store(hermes.run.store_path(self.dirs))) as store:
            store.job_settings.change("acme", {"zone": "UTC"}, "command")
            yield store

    def asks(self, ago=0):
        """An agent asked for work so many seconds ago. -> how the status says when."""
        at = time.time() - ago
        with self.records() as store, store.transaction() as db:
            db.execute("DELETE FROM meta WHERE key LIKE 'looks_%'")
            store.looks._note(db, "acme", True, at)
        return time.strftime("%Y-%m-%d %H:%M", time.gmtime(at))

    def drafts(self, *words, code=0):
        """The lines about the replies."""
        if words:
            self.install(*words)
        return self.status(code=code)[3:]


class WhereTheyGo(Replies):
    def test_who_has_not_set_them_is_told_nothing(self):
        self.install()
        self.assertEqual(self.drafts(), [])
        self.assertEqual(self.drafts("--replies", "off"), [OFF])

    def test_where_the_person_reads_them_and_when_an_agent_asked_last(self):
        last = f"An agent last asked for a chat to look at on {self.asks(30)}."
        for words, where in ((("on", "--deliver", "inbox"),
                              no_messenger("`inbox`, which is no messenger")),
                             (("on", "--deliver", "telegram"), sent("`telegram`", "deliver")),
                             ((ANA,), sent(f"`{ANA}`")), (("here",), HERE)):
            with self.subTest(words=words):
                self.assertEqual(self.drafts("--replies", *words), [ON + where, last])

    def test_the_bot_of_jobos_is_where_they_are_read_unless_a_place_is_named(self):
        last = f"An agent last asked for a chat to look at on {self.asks(30)}."
        bot = f"You get it from the bot of this job in Telegram, with what it rests on, {YOURSELF}"
        with self.records() as store:
            store.people.connect("acme", 1234567890, "acme_example_bot", Person(11, "Ana", "owner"))
        for on, words, where in ((False, ("on",), no_messenger("empty")), (True, ("on",), bot),
                                 (True, (ANA,), sent(f"`{ANA}`")), (True, ("here",), HERE),
                                 (True, ("bot",), bot), (False, ("bot",), NO_BOT + HERE)):
            with self.subTest(on=on, words=words):
                with self.records() as store:
                    store.outbox.turn("acme", "replies", on)
                _, said, _ = self.run_command("hermes", "install", "acme", "--replies", *words)
                self.assertEqual(f". {bot} `" in said, where == bot)
                self.assertEqual(self.drafts(), [ON + where, last])

    def test_a_place_that_hermes_does_not_list(self):
        self.asks()
        for words, setting in ((("on", "--deliver", "telegram"), "deliver"),
                               (("telegram",), "replies_to")):
            with self.subTest(setting=setting):
                their.records.Records.lists(self, {"telegram": []})
                self.install("--replies", *words)
                their.records.Records.lists(self, {"discord": []})
                self.assertEqual(self.drafts(code=1)[0], (
                    f"By the setting `{setting}` the message about a reply is to go to `telegram`, "
                    f"and Hermes lists no such place for this agent. `{AGAIN} --replies TARGET` "
                    "names another, and `hermes send --list` shows them."))


class WhatKeepsThemAway(Replies):
    def setUp(self):
        super().setUp()
        self.install("--replies", "here")

    def test_that_no_agent_asks(self):
        """The gateway went on without the thread of the plugin."""
        no = "No agent has asked for a chat to look at "
        self.assertEqual(self.drafts(code=1), [ON + HERE, f"{no}yet{RESTART}"])
        at = self.asks(looks.NUMBERS.asked + 5)
        self.assertEqual(self.drafts(code=1), [ON + HERE, f"{no}since {at}{RESTART}"])
        self.asks(looks.NUMBERS.asked - 30)
        self.drafts(code=0)

    def test_right_after_the_install_nothing_is_wrong_yet(self):
        """A gateway that runs reads the settings again by itself, and then its plugin asks."""
        settings = self.root / "config.yaml"
        settings.touch()
        for ago in (None, 3600):
            with self.subTest(ago=ago):
                since = "yet" if ago is None else f"since {self.asks(ago)}"
                self.assertEqual(self.drafts(), [
                    ON + HERE, f"No agent has asked for a chat to look at {since}. The settings of "
                    "this one were changed a moment ago, and it can take a minute until it does. "
                    "Run this again then."])
                os.utime(settings, (time.time() - looks.NUMBERS.asked - 5,) * 2)
                self.assertTrue(self.drafts(code=1)[1].endswith(RESTART))
                settings.touch()

    def test_without_a_gateway_that_is_what_is_wrong(self):
        (self.root / "cron" / "ticker_heartbeat").unlink()
        self.assertEqual(self.status(code=1)[1], "No reply is drafted: no gateway of this agent "
                         "runs its scheduled jobs." + their.INSTALL)
        self.assertEqual(self.status(code=1)[4:], [ON + HERE])
        self.install("--evening", "18:30", "--records", "on")
        self.jobs(their.EVENING)
        self.assertTrue(self.status(code=1)[1].startswith(
            "Meetings are not told, the daily pass does not run and no reply is drafted: "))

    def test_that_no_chat_was_read(self):
        with self.records() as store, store.transaction() as db:
            db.execute("DELETE FROM readers")
        self.asks()
        self.assertEqual(self.drafts(code=1)[1], NOT_READ)

    def test_that_the_looks_of_the_day_are_used(self):
        self.asks()
        for most, says in ((0, looks.NEVER), (1, looks.ONE), (2, None)):
            with self.subTest(most=most):
                with self.records() as store:
                    store.job_settings.change("acme", {"looks": most}, "command")
                    if most == 1:
                        self.looked(store)
                self.assertEqual(self.drafts()[2:], [says] if says else [])

    def looked(self, store, told=None, tells=0):
        """A look at the one task that is over."""
        with store.transaction() as db:
            db.execute("INSERT INTO looks (job, source, conversation, tasks, why, asked_at, tries, "
                       "began, ended, how, told, tells) VALUES ('acme', 'teams', ?, '[1]', 'rule', "
                       "?1 + ?2, 1, ?2, ?2, 'stored', ?3, ?4)".replace("?,", "?5,", 1),
                       (0, time.time(), told, tells, CHAT))

    def test_a_message_that_could_not_be_sent(self):
        self.asks()
        with self.records() as store:
            self.looked(store, "failed", looks.GIVEN_OUT)
        self.assertEqual(self.drafts(code=1)[2:], [
            "The message about task 1 could not be sent. What it said is on the page of JobOS "
            "under Tasks, and `hermes send --list` shows the places that Hermes knows."])

    def test_how_the_last_look_ended(self):
        """One that waits for its minute has not ended, and that of a meeting is no look."""
        self.asks()
        self.jobs({**LOOK, "last_status": "ok"})
        self.assertEqual(len(self.drafts()), 2)
        self.jobs({**LOOK, "last_run_at": "2026-03-14T10:01:00+00:00"},
                  {**LOOK, "id": "0b1c", "name": "jobos-reply-58", "last_status": "error",
                   "last_error": "RuntimeError: HTTP 401:\n  no key"},
                  {**LOOK, "id": "0c1d", "name": "jobos-reply-59", "last_run_at": None},
                  {**their.MEETING, "last_run_at": "2026-03-14T12:00:00+00:00"})
        self.assertEqual(self.drafts(code=1)[2:], [
            "The last look at a chat (\"jobos-reply-58\") failed: RuntimeError: HTTP 401: no key "
            "`hermes cron runs 0b1c` says more."])


if __name__ == "__main__":
    unittest.main()
