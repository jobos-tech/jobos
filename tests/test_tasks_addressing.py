"""The filing of a message by whom it is meant for: what is not for the person, or is too short to
ask anything, is set aside with its reason, and nothing of it is lost."""

import tempfile
import threading
import unittest
from pathlib import Path

from jobos.server.store import Store
from jobos.server.tasks import Tasks
from tests import test_server_tasks as records
from tests.test_server_tasks import CHAT, OTHER_CHAT, delivery, listed, own, read, said

ASK = "Please look at the build."
LONG = "The count of the north shelves is done, returns are counted apart."


class Filing(records.TasksCase):
    def settle(self, *messages, job="acme", **more):
        """Deliver a read of a group and answer what its tasks are: state and reason by the
        number of the message."""
        self.deliver(read(*messages, **{"title": "Release", "kind": "group", **more}), job=job)
        return self.states(job)

    def states(self, job="acme"):
        return {int(task["message"]) - records.SINCE: (task["state"], task["why"])
                for task in self.tasks.tasks(job)}

    def chat(self, chat=CHAT):
        return self.connection.execute("SELECT * FROM conversations WHERE id = ?",
                                       (chat,)).fetchone()

    def test_what_is_not_for_him_is_set_aside_and_counted_as_filed(self):
        answer = self.deliver(read(said(5, ASK), title="Release", kind="group"))
        self.assertEqual(answer, {"ok": True, "filed": 1, "closed": 0})
        [task] = self.tasks.tasks("acme", "aside")
        self.assertEqual((task["why"], task["who"], task["text"], task["kind"]),
                         ("not_named", "nobody", ASK, "group"))
        self.assertEqual(self.tasks.tasks("acme", "open"), [])
        self.assertEqual(self.tasks.task("acme", task["id"])["asked"]["text"], ASK)

    def test_what_is_for_him_waits_and_what_is_too_short_is_set_aside(self):
        self.assertEqual(self.settle(said(5, ASK), said(6, "Thanks!"), said(7, "", images=1),
                                     said(8, "Any news?"), kind="two"),
                         {5: ("new", None), 6: ("aside", "short"), 7: ("aside", "short"),
                          8: ("new", None)})

    def test_in_the_chat_of_a_meeting_all_is_for_him_until_a_second_one_writes(self):
        """The first read has messages of him and of one other person, as a weekly talk of two has.
        The second one tells of a third person before any message of it is judged."""
        weekly, him = {"title": "Weekly", "kind": "meeting"}, ("new", None)
        other = ("aside", "not_named")
        deleted = said(2, "", author="", gone=True)
        self.assertEqual(self.settle(deleted, own(3, LONG), said(4, ASK), said(5, ASK), **weekly),
                         {4: him, 5: him})
        self.assertEqual(self.settle(said(6, ASK), said(7, ASK, author="Ada Example"), **weekly),
                         {4: him, 5: him, 6: other, 7: other})
        self.deliver(read(said(1, ASK), chat=OTHER_CHAT, **weekly))
        self.assertEqual(self.tasks.tasks("acme")[-1]["state"], "new", "each chat for itself")

    def test_a_mention_is_held_against_each_of_his_names(self):
        mentions = {"mentions": ["Ada Example"]}
        self.assertEqual(self.settle(said(5, ASK, **mentions),
                                     said(6, ASK, mentions=["Name, User"]), said(7, ASK)),
                         {5: ("aside", "not_named"), 6: ("new", None), 7: ("aside", "not_named")})
        rows = self.connection.execute("SELECT named FROM messages ORDER BY id").fetchall()
        self.assertEqual([row["named"] for row in rows], [0, 1, None])

    def test_the_names_of_the_settings_count_beside_those_of_the_reader(self):
        asked = []
        self.tasks = Tasks(self.connection, threading.RLock(), clock=self.clock,
                           names=lambda job: asked.append(job) or ["Robin", ""])
        self.assertEqual(self.settle(said(5, "robin, please look."), said(6, "User Name, look."),
                                     said(7, "Please look, Name.")),
                         {5: ("new", None), 6: ("new", None), 7: ("aside", "not_named")})
        self.assertEqual(set(asked), {"acme"})

    def test_a_quote_of_a_message_of_his_in_this_chat(self):
        """It is read with the message that it quotes, or was before."""
        quote = "The count of the north shelves is done, returns are"
        self.deliver(read(own(1, LONG), title="Elsewhere", kind="group", chat=OTHER_CHAT))
        self.assertEqual(self.settle(said(5, "Which returns do you mean?", quote=quote)),
                         {5: ("aside", "not_named")})
        self.assertEqual(self.settle(own(6, LONG), said(7, "Which returns do you mean?",
                                                       quote=quote))[7], ("new", None))

    def test_a_message_of_somebody_else_in_that_wording_is_not_his(self):
        quote = "The count of the north shelves is done, returns are"
        self.assertEqual(self.settle(said(5, LONG), said(6, "Which do you mean?", quote=quote))[6],
                         ("aside", "not_named"))

    def test_where_he_wants_nothing_of_a_chat_no_task_is_filed_and_its_messages_are_kept(self):
        self.settle(said(5, ASK), kind="two")
        self.connection.execute("UPDATE conversations SET follow = 'none'")
        answer = self.deliver(read(said(6, "User Name, look at this."), kind="two"))
        self.assertEqual(answer["filed"], 0)
        self.assertEqual(self.states(), {5: ("new", None)})
        self.assertEqual(self.count("messages"), 2)

    def test_his_word_on_a_chat_holds_for_what_comes_there(self):
        for number, follow, state in ((5, "all", ("new", None)),
                                      (6, "named", ("aside", "not_named"))):
            self.settle(said(1, "Thanks!"), kind="two" if follow == "named" else "group")
            self.connection.execute("UPDATE conversations SET follow = ?", (follow,))
            self.assertEqual(self.settle(said(number, ASK), kind="")[number], state)


class AnEdit(Filing):
    """One of a message whose task nobody has looked at."""

    def test_an_edit_that_adds_his_name_makes_the_task_new(self):
        self.settle(said(5, ASK))
        [before] = self.tasks.tasks("acme")
        answer = self.deliver(read(said(5, "User Name, " + ASK), kind="group"))
        self.assertEqual(answer["filed"], 0)
        [task] = self.tasks.tasks("acme", "open")
        self.assertEqual((task["id"], task["version"], task["state"], task["why"], task["text"]),
                         (before["id"], 1, "new", None, "User Name, " + ASK))

    def test_an_edit_that_mentions_somebody_else_instead_sets_it_aside(self):
        self.settle(said(5, ASK, mentions=["User Name"]))
        self.assertEqual(self.settle(said(5, ASK + " Thanks.", mentions=["Ada Example"])),
                         {5: ("aside", "not_named")})
        [row] = self.connection.execute("SELECT named, edited FROM messages").fetchall()
        self.assertEqual(tuple(row), (0, 1))

    def test_words_that_come_after_a_picture_are_asked_too(self):
        self.assertEqual(self.settle(said(5, "", images=1), kind="two"), {5: ("aside", "short")})
        self.assertEqual(self.settle(said(5, "Is this right?", images=1), kind="two"),
                         {5: ("new", None)})

    def test_in_a_chat_of_which_he_wants_nothing_by_now_it_stays_where_it_is(self):
        self.settle(said(5, "Thanks!"), said(6, ASK), kind="two")
        self.connection.execute("UPDATE conversations SET follow = 'none'")
        self.assertEqual(self.settle(said(5, "Thanks, and please send it."), said(6, "No."),
                                     kind="two"), {5: ("aside", "short"), 6: ("new", None)})
        self.assertEqual({task["text"] for task in self.tasks.tasks("acme")},
                         {"Thanks, and please send it.", "No."})


class WhatTheReaderSays(Filing):
    def test_the_kind_and_the_link_come_with_the_list_and_with_a_read(self):
        link = "https://chat.example.com/l/1"
        self.deliver(list=[listed(kind="meeting", link=link), listed(OTHER_CHAT, 1)])
        self.assertEqual((self.chat()["kind"], self.chat()["link"]), ("meeting", link))
        self.assertEqual((self.chat(OTHER_CHAT)["kind"], self.chat(OTHER_CHAT)["link"]), ("", ""))
        self.deliver(read(said(5), kind="group", link=link + "2"))
        self.assertEqual((self.chat()["kind"], self.chat()["link"]), ("group", link + "2"))
        self.deliver(read(said(5), kind=""), list=[listed()])
        self.assertEqual((self.chat()["kind"], self.chat()["link"]), ("group", link + "2"),
                         "a reader that says nothing takes nothing back")

    def test_a_reader_that_says_nothing_more_files_as_before(self):
        for number, title in ((5, "Ben Sample"), (6, "Release")):
            found = read(said(number, ASK), title=title)
            del found["kind"]
            self.assertEqual(self.deliver(found)["filed"], 1)
        self.assertEqual(self.states(), {5: ("new", None), 6: ("new", None)})
        self.assertEqual(self.tasks.tasks("acme")[0]["kind"], "")

    def test_an_address_that_a_browser_would_run_is_not_kept(self):
        for link in ("javascript:alert(1)", "http://chat.example.com/1", "https:", "\nhttps://x"):
            with self.subTest(link=link):
                self.deliver(read(said(5), link=link))
                self.assertEqual(self.chat()["link"], "")

    def test_a_delivery_that_breaks_the_agreement_is_refused_whole(self):
        for field, value, words in (
                ("kind", "channel", 'kind must be "", "two", "group" or "meeting"'),
                ("kind", None, 'kind must be "", "two", "group" or "meeting"'),
                ("link", 5, "link must be text")):
            for what, body in (("reads[0]", delivery(read(said(5), **{field: value}))),
                               ("list[0]", delivery(list=[listed(**{field: value})]))):
                with self.subTest(field=field, value=value, what=what):
                    why = self.refused("bad_request", self.tasks.file, "acme", "c_1", body)
                    self.assertEqual(why, f"{what}.{words}")
        for value, words in (("Ben Sample", " must be a list of names"),
                             (["Ben Sample", 5], "[1] must be text"),
                             (["Ben Sample"] * 21, " holds more than 20 entries")):
            with self.subTest(mentions=value):
                why = self.refused("bad_request", self.tasks.file, "acme", "c_1",
                                   delivery(read(said(5, mentions=value))))
                self.assertEqual(why, f"reads[0].messages[0].mentions{words}")
        self.assertEqual(self.count("messages"), 0)
        self.deliver(read(said(5, mentions=["Ben Sample"] * 20)))
        self.assertEqual(self.count("messages"), 1)


class InTheRecordsOfAServer(unittest.TestCase):
    def test_the_names_are_those_of_the_settings_of_the_job(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = Store(Path(tmp.name) / "server.db", clock=records.Clock())
        self.addCleanup(store.close)
        for job in ("acme", "globex"):
            store.add_job(job)
        store.job_settings.change("acme", {"person": "Robin User", "others": ["Rob"]}, "command")
        for job in ("acme", "globex"):
            store.tasks.file(job, "c_1", delivery(read(
                said(5, "Robin User, look at this."), said(6, "rob: look at this."),
                said(7, "Look at this."), title="Release", kind="group")))
        self.assertEqual([task["state"] for task in store.tasks.tasks("acme")],
                         ["aside", "new", "new"])
        self.assertEqual({task["state"] for task in store.tasks.tasks("globex")}, {"aside"})


if __name__ == "__main__":
    unittest.main()
