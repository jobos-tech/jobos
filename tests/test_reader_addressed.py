"""What the reader says of a chat and of a message beside the words: what kind a chat is and
where it opens, and whom a message mentions.

The server goes by it to tell which message is meant for the person. The forms that the reader
expects were not seen on the page of a real account, so the tests hold two things: that a form
is read as it is expected, and that any other one costs nothing but what it would have said.
What is read from a message is tested on the page that stands in for Teams, in a headless
Chrome.
"""

import unittest

from jobos.client.reader import teams
from jobos.client.reader import teams_scripts as scripts
from tests import reader_chrome
from tests import reader_teams_page as fixture
from tests.test_reader_teams import (A, B, SINCE, TAB, Case, Clock, at, chat, message,
                                     row)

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
            row(0), {**row(1), "mentions": ["Ben Sample"]}]}]
        self.assertEqual(self.one(A, last={A: at(4)})["messages"],
                         [message(0), {**message(1), "mentions": ["Ben Sample"]}])


class OnThePage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        program = reader_chrome.find()
        if not program:
            raise unittest.SkipTest(reader_chrome.MISSING)
        cls.chrome = reader_chrome.Chrome(program)
        cls.addClassCleanup(cls.chrome.close)

    def rows(self, *messages, change=None):
        """What the reader's script gives of an open chat with these messages. `change` is a
        script that runs in the page before."""
        self.chrome.show(fixture.page([fixture.chat(fixture.RELEASE, "Release", messages)]))
        self.chrome.frame(TAB)
        self.chrome.evaluate(TAB, scripts.OPEN, fixture.RELEASE)
        self.chrome.frame(TAB)
        self.chrome.frame(TAB)
        if change:
            self.chrome.evaluate(TAB, change)
        found = self.chrome.evaluate(TAB, scripts.MESSAGES, {"id": fixture.RELEASE, "after": "",
                                                             "overlap": 0})
        self.assertEqual([row["id"] for row in found["rows"]], [row["id"] for row in messages])
        return found["rows"]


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

    def test_a_whole_read_delivers_the_names(self):
        self.chrome.show(fixture.page())
        listed = teams.look(self.chrome, TAB)["rows"]
        plan = {"known": {}, "force": [fixture.SYNC],
                "limits": {"reads": 1, "rotation": 0, "seconds": 40}}
        plan["known"] = {entry["id"]: {**entry, "age": 10, "last": ""} for entry in listed}
        [found] = teams.read(self.chrome, TAB, listed, plan, SINCE, Clock())["reads"]
        self.assertEqual((found["id"], found["kind"]), (fixture.SYNC, "meeting"))
        self.assertEqual([entry.get("mentions") for entry in found["messages"]],
                         [None, ["Ada Example", "User Name"]])


if __name__ == "__main__":
    unittest.main()
