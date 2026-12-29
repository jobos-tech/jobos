"""What the reader says of a chat and of a message beside the words: what kind a chat is and
where it opens, whom a message mentions, and that one was deleted.

The server goes by it to tell which message is meant for the person. The forms that the reader
expects were not seen on the page of a real account, so the tests hold two things: that a form
is read as it is expected, and that any other one costs nothing but what it would have said.
What is read from a message is tested on the page that stands in for Teams, in a headless
Chrome.
"""

import json
import re
import unittest

from jobos.client.reader import teams
from jobos.client.reader import teams_scripts as scripts
from jobos.server import tasks
from tests import reader_chrome
from tests import reader_teams_page as fixture
from tests import test_protocol as protocol
from tests import test_reader_run_cli as commands
from tests import test_reader_run_pass as passes
from tests.reader_run_support import Site
from tests.test_reader_teams import (A, B, SINCE, TAB, Case, Clock, at, chat, message,
                                     row)
from tests.test_server_tasks import TasksCase, delivery, listed, read, said

HEX = "0a1b2c3d" * 4
"""The part of a group's id before its ending: 32 hexadecimal digits."""

MEETING = "meeting_TWVldGluZ_9mVGhl-V2Vlaw"
ONE, OTHER = fixture.PERSON, fixture.COLLEAGUE
LINK = "https://teams.microsoft.com/l/chat/"


class TheFormOfAnId(unittest.TestCase):
    def test_the_form_of_an_id_gives_the_kind_and_another_form_gives_none(self):
        for cid, kind in (
                (f"19:{ONE}_{OTHER}@unq.gbl.spaces", "two"),
                (f"19:{ONE.upper()}_{OTHER}@unq.gbl.spaces", "two"),
                (f"19:{HEX}@thread.v2", "group"),
                (f"19:{HEX.upper()}@thread.v2", "group"),
                (f"19:{MEETING}@thread.v2", "meeting"),
                # An ending alone says nothing: this one is that of groups and of meetings.
                (fixture.BUDGET, ""),
                (f"19:uni01_{HEX}@thread.v2", ""),
                (f"19:{HEX[1:]}@thread.v2", ""),
                (f"19:{HEX}0@thread.v2", ""),
                ("19:meeting_@thread.v2", ""),
                # A channel, and what the application keeps for the person alone.
                (f"19:{HEX}@thread.tacv2", ""),
                (f"19:{MEETING}@thread.tacv2", ""),
                ("48:notes", ""),
                # A chat of two people names both of them.
                (f"19:{ONE}@unq.gbl.spaces", ""),
                (f"19:_{OTHER}@unq.gbl.spaces", ""),
                (fixture.ADA.replace(OTHER, ""), ""),
                (f"19:{ONE}_{OTHER}@unq.gbl.spaces.example.com", ""),
                (f"19:{ONE}_{OTHER}@unq-gbl.spaces", ""),
                (f"28:{ONE}_{OTHER}@unq.gbl.spaces", ""),
                # Something before or behind the form.
                (f" 19:{HEX}@thread.v2", ""),
                (f"19:{HEX}@thread.v2\n", ""),
                (f"19:{HEX}@thread-v2", ""),
                (f"19:{MEETING}@thread-v2", ""),
                ("", "")):
            with self.subTest(cid):
                self.assertEqual(teams.about(cid)["kind"], kind)

    def test_an_id_of_a_known_form_gives_the_address_of_its_chat_and_another_one_none(self):
        for cid, link in (
                (f"19:{HEX}@thread.v2", f"{LINK}19%3A{HEX}%40thread.v2/0"),
                (fixture.ADA, f"{LINK}19%3A{ONE}_{OTHER}%40unq.gbl.spaces/0"),
                (f"19:{MEETING}@thread.v2", f"{LINK}19%3A{MEETING}%40thread.v2/0"),
                (fixture.BUDGET, ""), ("48:notes", ""), ("", "")):
            with self.subTest(cid):
                self.assertEqual(teams.about(cid)["link"], link)

    def test_the_chats_of_the_trial_page_have_the_four_forms(self):
        self.assertEqual([teams.about(entry["id"])["kind"] for entry in fixture.chats()],
                         ["group", "two", "two", "meeting", ""])


class InADelivery(Case):
    def test_the_list_and_each_read_say_the_kind_and_the_link_of_their_chat(self):
        group = f"19:{HEX}@thread.v2"
        self.page(chat(group), chat(fixture.ADA), chat(B))
        result = self.read(group, B, last={group: at(4), B: at(4), fixture.ADA: at(4)})
        link = f"{LINK}19%3A{HEX}%40thread.v2/0"
        self.assertEqual([(row["id"], row["kind"], row["link"]) for row in result["list"]], [
            (group, "group", link),
            (fixture.ADA, "two", f"{LINK}19%3A{ONE}_{OTHER}%40unq.gbl.spaces/0"),
            (B, "", "")])
        self.assertEqual([(read["id"], read["kind"], read["link"]) for read in result["reads"]],
                         [(group, "group", link), (B, "", "")])

    def test_a_read_that_gave_no_messages_says_no_more_than_that(self):
        """Its chat is in the list with both."""
        page = self.page(chat(A), chat(B, control=True))
        plan = self.plan(B, A, last={A: at(4), B: at(4)}, seconds=-1)
        self.assertEqual(teams.read(page, TAB, page.rows(), plan, SINCE, self.clock)["reads"],
                         [{"id": B, "skipped": True}, {"id": A, "skipped": True}])
        self.assertEqual(self.one(B, last={A: at(4), B: at(4)}),
                         {"id": B, "ok": False, "error": "unsure"})

    def test_what_the_page_says_of_a_message_beside_its_words_is_delivered(self):
        page = self.page(chat(A))
        page.answers["messages"] = [{"title": "Chat a", "oldest": at(0), "rows": [
            row(0), {**row(1), "mentions": ["Ben Sample"]}, {**row(2), "gone": True}]}]
        self.assertEqual(self.one(A, last={A: at(4)})["messages"], [
            message(0), {**message(1), "mentions": ["Ben Sample"]},
            {**message(2), "gone": True}])


class OnThePage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        program = reader_chrome.find()
        if not program:
            raise unittest.SkipTest(reader_chrome.MISSING)
        cls.chrome = reader_chrome.Chrome(program)
        cls.addClassCleanup(cls.chrome.close)

    def rows(self, *messages, change=None, after=""):
        """What the reader's script gives of an open chat with these messages, or of those
        that came `after` one. `change` is a script that runs in the page before."""
        self.chrome.show(fixture.page([fixture.chat(fixture.RELEASE, "Release", messages)]))
        self.chrome.frame(TAB)
        self.chrome.evaluate(TAB, scripts.OPEN, fixture.RELEASE)
        self.chrome.frame(TAB)
        self.chrome.frame(TAB)
        if change:
            self.chrome.evaluate(TAB, change)
        return self.chrome.evaluate(TAB, scripts.MESSAGES, {
            "id": fixture.RELEASE, "after": after, "overlap": 0})["rows"]


class WhomAMessageMentions(OnThePage):
    TEXT = "Ben Sample and User Name, who of you has the notes?"

    def test_the_names_that_a_message_mentions_are_given_as_they_are_shown(self):
        first, second = self.rows(
            fixture.message(0, text=self.TEXT, mentions=["Ben Sample", "User Name"]),
            fixture.message(1, text="\u00a0Everyone\u00a0, the notes are there.",
                            mentions=["\u00a0Everyone\u00a0"]))
        self.assertEqual((first["mentions"], first["text"]),
                         (["Ben Sample", "User Name"], self.TEXT), "the words keep the names")
        self.assertEqual(second["mentions"], ["Everyone"])

    def test_a_page_without_the_mark_says_nothing_of_mentions(self):
        [found] = self.rows(fixture.message(0, text=self.TEXT))
        self.assertEqual(found, {"id": fixture.at(0), "author": "Ada Example",
                                 "text": self.TEXT, "quote": "", "files": [], "images": 0})

    def test_a_mark_of_another_kind_is_no_mention_and_one_without_a_name_is_none(self):
        first, second = self.rows(
            fixture.message(0, text="Look at the notes", mentions=["the notes"]),
            fixture.message(1, text="Look, Ben Sample", images=1, mentions=["Ben Sample"]),
            change="""() => {
                const [link, name] = document.querySelectorAll('[itemtype$=Mention]');
                link.setAttribute('itemtype', 'https://example.com/schema/HyperLink');
                name.textContent = ' ';
            }""")
        self.assertEqual((first["text"], "mentions" in first), ("Look at the notes", False))
        self.assertEqual((second["images"], "mentions" in second), (1, False))

    def test_a_name_is_given_once_and_twenty_names_at_most(self):
        names = [f"Person {number:02}" for number in range(22)]
        twice = [names[0], *names]
        [found] = self.rows(fixture.message(0, text=", ".join(twice), mentions=twice))
        self.assertEqual(found["mentions"], names[:20])

    def test_a_long_name_is_cut_without_leaving_half_a_character(self):
        name = "x" * 119 + "\U0001F600" + "y"
        [found] = self.rows(fixture.message(0, text=name + " has it", mentions=[name]))
        self.assertEqual(found["mentions"], ["x" * 119])

    def test_a_name_in_a_quoted_message_or_in_the_preview_of_a_link_is_not_mentioned(self):
        """Whoever quotes a message that mentions somebody does not mention that person."""
        [found] = self.rows(
            fixture.message(0, text="Ben Sample, see there", mentions=["Ben Sample"],
                            quote={"author": "Ada Example", "text": "User Name has it."},
                            preview={"title": "The notes", "text": "example.com"}),
            change="""() => {
                for (const card of ['quoted-reply-card', 'url-preview']) {
                    const mark = document.createElement('span');
                    mark.setAttribute('itemtype', 'https://example.com/schema/Mention');
                    mark.append('Name in ' + card);
                    document.querySelector('[data-tid=' + card + ']').append(mark);
                }
            }""")
        self.assertEqual(found["mentions"], ["Ben Sample"])
        self.assertIn("Name in quoted-reply-card", found["quote"])

    def test_a_mark_that_cannot_be_read_costs_the_names_and_not_the_message(self):
        [found] = self.rows(
            fixture.message(0, text=self.TEXT, mentions=["Ben Sample"]),
            change="""() => {
                Object.defineProperty(document.querySelector('[itemtype$=Mention]'), 'innerText',
                                      {get: () => { throw new Error('gone'); }});
            }""")
        self.assertEqual(found, {"id": fixture.at(0), "author": "Ada Example",
                                 "text": self.TEXT, "quote": "", "files": [], "images": 0})


class AMessageThatWasDeleted(OnThePage):
    DELETED = fixture.message(1, deleted=True)
    GONE = {"id": fixture.at(1), "author": "", "text": "", "quote": "", "files": [], "images": 0,
            "gone": True}

    def test_a_row_without_words_is_gone_only_where_the_others_have_theirs(self):
        first, second, third = self.rows(fixture.message(0), self.DELETED, fixture.message(2))
        self.assertEqual(second, self.GONE)
        self.assertEqual(["gone" in first, "gone" in third], [False, False])
        # On a page that is still drawing, rows have no words that will have some.
        for name, messages in (
                ("the one before it", [fixture.message(0, text=""), self.DELETED,
                                       fixture.message(2)]),
                ("the one after it", [fixture.message(0), self.DELETED,
                                      fixture.message(2, deleted=True)]),
                ("no other message", [self.DELETED])):
            with self.subTest(name):
                self.assertEqual(["gone" in row for row in self.rows(*messages)],
                                 [False] * len(messages))

    def test_only_messages_are_among_the_others(self):
        line = {"id": "", "author": "", "text": ""}
        sending = {"id": fixture.SENDING, "author": "User Name", "text": ""}
        self.assertEqual(self.rows(fixture.message(0), self.DELETED, line, sending)[1], self.GONE)
        self.assertEqual(["gone" in row for row in self.rows(self.DELETED, line, sending)],
                         [False], "a line of the application says nothing of the messages")

    def test_a_message_that_is_held_and_not_given_is_among_them(self):
        for text, gone in (("The notes.", True), ("", False)):
            with self.subTest(text):
                [found] = self.rows(fixture.message(0, text=text), self.DELETED,
                                    after=fixture.at(0))
                self.assertEqual("gone" in found, gone)

    def test_a_quote_a_file_or_a_picture_is_something_that_a_message_shows(self):
        for more in ({"quote": {"author": "Ada Example", "text": "Who has the notes?"}},
                     {"files": [{"name": "plan.pdf", "shown": True}]},
                     {"files": [{"name": "diagram.png", "shown": False}]},
                     {"images": 1}):
            with self.subTest(more):
                bare = fixture.message(0, text="", **more)
                [first, second] = self.rows(bare, self.DELETED)
                self.assertEqual(("gone" in first, second), (False, self.GONE))
                self.assertNotIn("gone", self.rows(bare, fixture.message(1))[0])

    def test_so_is_a_picture_that_is_none_of_those_the_reader_counts(self):
        """An emoji can be a picture, and a message can be an emoji and nothing else."""
        first, second = self.rows(
            fixture.message(0, text=""), self.DELETED, change="""() => {
                document.querySelector('[id^=content-]').append(document.createElement('img'));
            }""")
        self.assertEqual((first["images"], "gone" in first, second), (0, False, self.GONE))

    def test_an_author_that_the_row_still_shows_is_not_given(self):
        _, second = self.rows(fixture.message(0), fixture.message(1, text="\u00a0"))
        self.assertEqual(second, self.GONE)

    def test_while_the_pane_loads_no_message_is_said_to_be_deleted(self):
        for place, gone in (("[data-tid=message-pane-list-viewport]", False), ("#list", True)):
            with self.subTest(place):
                found = self.rows(fixture.message(0), self.DELETED, change="""() => {
                    const mark = document.createElement('div');
                    mark.setAttribute('role', 'progressbar');
                    document.querySelector('%s').append(mark);
                }""" % place)
                self.assertEqual("gone" in found[1], gone)

    def test_a_look_that_fails_costs_the_mark_and_not_the_messages(self):
        first, second = self.rows(fixture.message(0), self.DELETED, change="""() => {
            const pane = document.querySelector('[data-tid=message-pane-list-viewport]');
            const find = pane.querySelector.bind(pane);
            pane.querySelector = (selector) => {
                if (selector.includes('progressbar')) throw new Error('another build');
                return find(selector);
            };
        }""")
        self.assertEqual((first["text"], second["id"]), ("Message 0", fixture.at(1)))
        self.assertNotIn("gone", second)


class AWholeRead(OnThePage, TasksCase):
    def found(self):
        """What the reader delivers of the chat of a meeting on the page of the trial."""
        self.chrome.show(fixture.page())
        there = teams.look(self.chrome, TAB)["rows"]
        plan = {"known": {entry["id"]: {**entry, "age": 10, "last": ""} for entry in there},
                "force": [fixture.SYNC], "limits": {"reads": 1, "rotation": 0, "seconds": 40}}
        [found] = teams.read(self.chrome, TAB, there, plan, SINCE, Clock())["reads"]
        return found

    def test_it_delivers_the_names_and_the_message_that_was_deleted(self):
        found = self.found()
        self.assertEqual((found["id"], found["kind"]), (fixture.SYNC, "meeting"))
        self.assertEqual([(entry["text"], entry.get("mentions"), entry.get("gone"))
                          for entry in found["messages"]], [
            ("Message 0", None, None),
            ("Ada Example and User Name, who of you has the notes?",
             ["Ada Example", "User Name"], None),
            ("", None, True), ("I have them.", None, None)])

    def test_by_it_the_server_knows_which_message_is_for_the_person(self):
        """From the page to the list of the tasks."""
        found = self.found()
        self.deliver({**found, "messages": [{**entry, "context": False}
                                            for entry in found["messages"]]}, since=1)
        self.assertEqual({task["text"]: (task["state"], task["why"], task["kind"])
                          for task in self.tasks.tasks("acme")}, {
            "Message 0": ("aside", "not_named", "meeting"),
            "Ada Example and User Name, who of you has the notes?": ("new", None, "meeting"),
            "I have them.": ("aside", "not_named", "meeting")})


class TheCheck(commands.Case):
    def setUp(self):
        super().setUp()
        self.shows(Site(Clock(), *(chat(entry["id"]) for entry in fixture.chats()),
                        chat("48:notes"), chat(f"19:{HEX}@thread.tacv2")))

    def test_the_check_prints_counts_and_no_word_of_a_chat(self):
        out = self.reader("check", "--page")
        self.assertIn("\nKinds of chats: two people 2, group 1, meeting 1, not known 3\n", out)
        for entry in self.chrome.pages["t1"].rows():
            for word in (entry["id"], entry["title"], entry["id"][3:20]):
                self.assertNotIn(word, out)

    def test_as_json_it_gives_the_four_counts_also_where_there_is_no_chat(self):
        found = json.loads(self.reader("check", "--page", "--json"))
        self.assertEqual(found["kinds"], {"two": 2, "group": 1, "meeting": 1, "": 3})
        self.assertEqual(sum(found["kinds"].values()), found["rows"])
        self.shows(commands.Page("login.example.com"))
        found = json.loads(self.reader("check", "--page", "--json", code=1))
        self.assertEqual(found["kinds"], {"two": 0, "group": 0, "meeting": 0, "": 0})


class TheDocument(passes.Case):
    def described(self, table):
        """The keys that one table of the request's section describes."""
        section = protocol.requests()["POST /v1/reader/pass"]
        return {key for cells in protocol.rows(section, table)
                for key in re.findall("`([a-z]+)`", cells[0])}

    def test_it_describes_every_key_that_the_reader_delivers_and_no_other(self):
        self.shows(chat(A), chat(B, control=True))
        self.site.words = {at(1): {"mentions": ["User Name"]}, at(2): {"gone": True}}
        delivery, _ = self.make()
        self.assertEqual(self.described("Of the pass"), set(delivery))
        self.assertEqual(self.described("Of a chat in `list`"), set(delivery["list"][0]))
        good, failed = delivery["reads"]
        with self.planned(limits={**tasks.LIMITS, "seconds": -1}):
            [skipped, *_] = self.make()[0]["reads"]
        self.assertEqual(self.described("Of a read"), {*good, *failed, *skipped})
        self.assertEqual(self.described("Of a message"), set().union(*good["messages"]))

    def test_it_names_the_kinds_that_the_reader_tells_apart(self):
        section = protocol.requests()["POST /v1/reader/pass"]
        [said] = [cells[1] for cells in protocol.rows(section, "Of a chat in `list`")
                  if cells[0] == "`kind`"]
        self.assertEqual(re.findall("`([a-z]+)`", said), list(teams.KINDS))
        [row] = json.loads(protocol.blocks(section, "json")[0])["list"]
        self.assertEqual({key: row[key] for key in ("kind", "link")}, teams.about(row["id"]))


class OnTheServer(TasksCase):
    """What the server makes of the keys."""

    def test_they_decide_which_message_waits_for_the_person(self):
        told = {"kind": "group", "link": "https://teams.microsoft.com/l/chat/1/0"}
        asks, thanks = said(5, "When does it move?"), said(6, "Thank you both.")
        self.deliver(read({**asks, "mentions": ["User Name"]}, thanks, **told),
                     list=[listed(**told)])
        self.assertEqual([(task["text"], task["state"], task["why"], task["link"])
                          for task in self.tasks.tasks("acme")],
                         [("Thank you both.", "aside", "not_named", told["link"]),
                          ("When does it move?", "new", None, told["link"])])
        self.assertEqual(self.deliver(read({**asks, "author": "", "text": "", "gone": True},
                                           **told))["closed"], 1)
        [task] = self.tasks.tasks("acme", "closed")
        self.assertEqual((task["text"], task["why"]), ("When does it move?", "gone"))


if __name__ == "__main__":
    unittest.main()
