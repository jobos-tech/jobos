"""What the reader says of a chat and of a message beside the words: what kind a chat is and
where it opens.

The server goes by it to tell which message is meant for the person. The forms that the reader
expects were not seen on the page of a real account, so the tests hold two things: that a form
is read as it is expected, and that any other one costs nothing but what it would have said.
"""

import unittest

from jobos.client.reader import teams
from tests import reader_teams_page as fixture
from tests.test_reader_teams import A, B, SINCE, TAB, Case, at, chat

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


if __name__ == "__main__":
    unittest.main()
