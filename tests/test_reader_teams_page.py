"""The reader's page scripts in a real Chrome, against the page that stands in for Teams.

One Chrome is started for the whole module, and every test loads a copy of the page of its
own. Unless a test says otherwise the page behaves as a tab the person does not see: it
draws a frame only when the test asks for one (`tests/reader_chrome.py` says how). On a
computer without a Chrome these tests are skipped, and the reason says what to install.
"""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos.client.reader import teams_scripts as scripts
from tests import reader_chrome
from tests import reader_teams_page as fixture
from tests.reader_chrome import TAB
from tests.reader_teams_page import ADA, BEN, BUDGET, RELEASE, SYNC, at

CHROME = None

PRESSED = "() => window.fixture.pressed"
OPENED = "() => window.fixture.opened"
CONTROLS = "() => window.fixture.controls"
NOBODY = "19:nobody@thread.v2"
TAGGED = ("() => [...document.querySelectorAll('[data-jobos-mark]')]"
          ".map((item) => item.innerText)")


def setUpModule():
    global CHROME
    program = reader_chrome.find()
    if program:
        CHROME = reader_chrome.Chrome(program)


def tearDownModule():
    if CHROME:
        CHROME.close()


def state(open, busy, newest="", panes=1):
    """What the script answers that says whether a chat is open."""
    return {"open": open, "panes": panes, "pane": panes == 1, "busy": busy, "newest": newest}


def halves(text):
    """The halves of character pairs in `text` that stand alone."""
    return [character for character in text if 0xD800 <= ord(character) <= 0xDFFF]


class NeedsChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if CHROME is None:
            raise unittest.SkipTest(reader_chrome.MISSING)


class InThePage(NeedsChrome):
    def show(self, hidden=True, **options):
        CHROME.show(fixture.page(**options), hidden=hidden)
        CHROME.frame(TAB)       # the page draws its list

    def run_in_page(self, script, argument=None):
        return CHROME.evaluate(TAB, script, argument)

    def frames(self, count=1):
        for _ in range(count):
            CHROME.frame(TAB)

    def open(self, cid):
        """Open a chat as a read does, up to its messages."""
        self.assertEqual(self.run_in_page(scripts.OPEN, cid)["answer"], "clicked")
        self.frames(2)
        state = self.run_in_page(scripts.STATE, cid)
        self.assertEqual((state["open"], state["pane"], state["busy"]), (True, True, 0))
        self.assertEqual(self.run_in_page(scripts.BOTTOM), "ok")
        self.frames()

    def messages(self, cid, after="", **more):
        return self.run_in_page(scripts.MESSAGES, {"id": cid, "after": after, **more})

    def right_click(self, cid):
        CHROME.click(TAB, scripts.ROW_SELECTOR % cid, right=True)


class TheList(InThePage):
    def test_nothing_is_drawn_before_a_frame(self):
        CHROME.show(fixture.page())
        self.assertEqual(self.run_in_page(scripts.LIST)["rows"], [])
        CHROME.frame(TAB)
        self.assertEqual(len(self.run_in_page(scripts.LIST)["rows"]), 5)

    def test_a_row_gives_its_id_title_section_place_and_whether_it_is_drawn_unread(self):
        self.show()
        seen = self.run_in_page(scripts.LIST)
        self.assertEqual(seen["rows"], [
            {"id": RELEASE, "title": "Release planning", "section": "chats", "index": 0,
             "unread": True},
            {"id": ADA, "title": "Ada Example", "section": "chats", "index": 1,
             "unread": True},
            {"id": BEN, "title": "Ben Sample", "section": "chats", "index": 2,
             "unread": False},
            {"id": SYNC, "title": "Weekly sync", "section": "meetings", "index": 3,
             "unread": False},
            # In a folder of the person's own, and its value has two bars.
            {"id": BUDGET, "title": "Budget review", "section": "custom-folder", "index": 4,
             "unread": False}])

    def test_the_page_says_whether_it_is_shown_and_what_and_where_it_is(self):
        self.show()
        seen = self.run_in_page(scripts.LIST)
        self.assertEqual((seen["visibility"], seen["title"], seen["host"]),
                         ("hidden", "Chat | Teams stand-in",
                          CHROME.address.removeprefix("http://")))
        self.show(hidden=False)
        self.assertEqual(self.run_in_page(scripts.LIST)["visibility"], "visible")

    def test_a_title_is_cut_without_leaving_half_a_character(self):
        long = "t" * 119 + "\U0001F600" + "and more"
        listed = fixture.chats()
        listed[0]["title"] = long
        CHROME.show(fixture.page(listed))
        CHROME.frame(TAB)
        self.run_in_page("(title) => { document.title = title; }", long)
        seen = self.run_in_page(scripts.LIST)
        self.assertEqual(seen["rows"][0]["title"], "t" * 119)
        self.assertEqual(seen["title"], "t" * 119)
        self.open(RELEASE)
        self.assertEqual(self.messages(RELEASE)["title"], "t" * 119)
        for title, cut in (("t" * 120 + "and more", "t" * 120),
                           # A pair that ends where the cut is stays whole.
                           ("t" * 118 + "\U0001F600" + "and more", "t" * 118 + "\U0001F600")):
            listed[0]["title"] = title
            CHROME.show(fixture.page(listed))
            CHROME.frame(TAB)
            self.assertEqual(self.run_in_page(scripts.LIST)["rows"][0]["title"], cut)

    def test_the_title_is_the_first_line_of_the_first_text_that_is_no_picture(self):
        self.show()
        self.run_in_page("""() => {
            const row = document.querySelector('[role=treeitem][data-item-type=chat]');
            row.prepend(document.createTextNode('\\n   '));
            row.querySelector('span:not([role])')
                .append(document.createElement('br'), 'a second line');
        }""")
        first = self.run_in_page(scripts.LIST)["rows"][0]
        self.assertEqual((first["title"], first["unread"]), ("Release planning", True))
        self.assertEqual(self.run_in_page(scripts.ROW, RELEASE)["unread"], True)

    def test_unread_is_a_title_drawn_with_a_weight_of_six_hundred_or_more(self):
        self.show()
        weigh = """(weight) => {
            document.querySelector('[role=treeitem][data-item-type=chat] span:not([role])')
                .style.fontWeight = weight;
        }"""
        for weight, unread in (("600", True), ("500", False)):
            self.run_in_page(weigh, weight)
            self.assertEqual(self.run_in_page(scripts.LIST)["rows"][0]["unread"], unread)
            self.assertEqual(self.run_in_page(scripts.ROW, RELEASE)["unread"], unread)

    def test_a_row_outside_every_section_has_none(self):
        self.show()
        self.run_in_page("""() => {
            const row = document.querySelector('[role=treeitem][data-item-type=chat]');
            document.getElementById('list').append(row);
        }""")
        rows = self.run_in_page(scripts.LIST)["rows"]
        self.assertEqual((rows[-1]["id"], rows[-1]["section"], rows[-1]["index"]),
                         (RELEASE, "", 4))


class OpeningAChat(InThePage):
    def test_a_click_inside_the_row_opens_the_chat_some_frames_later(self):
        self.show()
        closed = state(False, -1, panes=0)
        self.assertEqual(self.run_in_page(scripts.STATE, BEN), closed)
        self.assertEqual(self.run_in_page(scripts.OPEN, BEN)["answer"], "clicked")
        self.assertEqual(self.run_in_page(scripts.STATE, BEN), closed,
                         "nothing is drawn before a frame")
        self.frames()
        self.assertEqual(self.run_in_page(scripts.STATE, BEN), state(True, 1))
        self.assertEqual(self.messages(BEN)["rows"], [], "the messages are not there yet")
        self.frames()
        self.assertEqual(self.run_in_page(scripts.STATE, BEN), state(True, 0, at(59)))
        self.assertEqual(self.run_in_page(scripts.STATE, ADA), state(False, 0, at(59)),
                         "the pane and its newest message are said whatever chat is asked for")
        self.assertEqual(self.run_in_page(OPENED), [BEN])

    def test_the_header_can_carry_a_chats_id_while_the_pane_still_holds_the_last_chat(self):
        self.show(lag_frames=2)
        self.open(ADA)
        self.assertEqual(self.run_in_page(scripts.OPEN, BEN),
                         {"answer": "clicked", "unread": False, "newest": at(2)})
        self.frames()
        self.assertEqual(self.run_in_page(scripts.STATE, BEN), state(True, 0, at(2)),
                         "open by its header, and the newest message is still the last chat's")
        self.assertEqual([row["id"] for row in self.messages(BEN)["rows"]],
                         [at(0), at(1), at(2)],
                         "read now, the last chat's messages would be taken for this chat's")
        self.frames(2)
        self.assertEqual(self.run_in_page(scripts.STATE, BEN), state(True, 1))
        self.frames()
        self.assertEqual(self.run_in_page(scripts.STATE, BEN), state(True, 0, at(59)))

    def test_a_chat_that_is_open_is_not_clicked_again_and_one_not_listed_is_absent(self):
        self.show()
        self.open(BEN)
        self.assertEqual(self.run_in_page(scripts.OPEN, BEN)["answer"], "open")
        self.assertEqual(self.run_in_page(scripts.OPEN, NOBODY)["answer"], "absent")
        self.assertEqual(self.run_in_page(OPENED), [BEN])

    def test_the_answer_says_what_the_row_and_the_pane_showed_before_the_click(self):
        self.show()
        self.assertEqual(self.run_in_page(scripts.OPEN, ADA),
                         {"answer": "clicked", "unread": True, "newest": ""},
                         "a mark the person set, and no chat open yet")
        self.frames(2)
        self.assertEqual(self.run_in_page(scripts.OPEN, RELEASE),
                         {"answer": "clicked", "unread": True, "newest": at(2)})
        self.frames(2)
        self.assertEqual(self.run_in_page(scripts.OPEN, RELEASE),
                         {"answer": "open", "unread": True, "newest": at(12)},
                         "the newest message, and not the one that is being sent")
        self.assertEqual(self.run_in_page(scripts.OPEN, NOBODY),
                         {"answer": "absent", "unread": False, "newest": at(12)})
        self.assertEqual(self.run_in_page(scripts.OPEN, ADA),
                         {"answer": "clicked", "unread": False, "newest": at(12)},
                         "the first click took the mark")

    def test_what_the_click_itself_changes_is_not_in_the_answer(self):
        self.show()
        self.open(BEN)
        # An application that answers a click at once, before any frame is drawn.
        self.run_in_page("""(id) => {
            const row = [...document.querySelectorAll('[role=treeitem][data-item-type=chat]')]
                .find((item) => item.getAttribute('data-fui-tree-item-value').endsWith(id));
            row.addEventListener('click', () => {
                row.querySelector('span:not([role])').style.fontWeight = '400';
                document.querySelector('[data-tid=message-pane-list-viewport]')
                    .replaceChildren();
            }, true);
        }""", ADA)
        self.assertEqual(self.run_in_page(scripts.OPEN, ADA),
                         {"answer": "clicked", "unread": True, "newest": at(59)})
        self.assertEqual(self.run_in_page(scripts.ROW, ADA)["unread"], False)

    def test_a_title_that_stands_in_a_button_of_the_row_is_not_clicked(self):
        listed = fixture.chats()
        listed[1]["control"] = "button"
        CHROME.show(fixture.page(listed))
        CHROME.frame(TAB)
        self.assertEqual(self.run_in_page(scripts.LIST)["rows"][1]["title"], "Ada Example")
        self.assertEqual(self.run_in_page(scripts.OPEN, ADA),
                         {"answer": "unsure", "unread": True, "newest": ""})
        self.frames(3)
        self.assertEqual(self.run_in_page(OPENED), [])
        self.assertEqual(self.run_in_page(CONTROLS), [], "and the button was not clicked")
        self.assertEqual(self.run_in_page(scripts.ROW, ADA)["unread"], True)
        # The pointer shows what a click there would have done.
        CHROME.click(TAB, "[role=treeitem][data-item-type=chat] button")
        self.assertEqual((self.run_in_page(CONTROLS), self.run_in_page(OPENED)), ([ADA], []))

        # A chat that is open already needs no click, whatever its title stands in.
        listed[1]["control"] = ""
        CHROME.show(fixture.page(listed))
        CHROME.frame(TAB)
        self.open(ADA)
        self.run_in_page("""() => {
            const title = document.querySelectorAll('[role=treeitem][data-item-type=chat]')[1]
                .querySelector('span:not([role])');
            const around = document.createElement('button');
            title.replaceWith(around);
            around.append(title);
        }""")
        self.assertEqual(self.run_in_page(scripts.OPEN, ADA)["answer"], "open")
        self.assertEqual(self.run_in_page(scripts.OPEN, RELEASE)["answer"], "clicked")

    def test_every_kind_of_control_is_known_and_what_is_no_control_is_clicked(self):
        wrap = """(how) => {
            const row = document.querySelector('[role=treeitem][data-item-type=chat]');
            const title = row.querySelector('span:not([role])');
            const around = document.createElement(how.tag);
            for (const [name, value] of Object.entries(how.set)) around.setAttribute(name, value);
            if (how.where === 'around the row') {
                row.replaceWith(around);
                around.append(row);
            } else if (how.where === 'as the title') {
                around.textContent = title.textContent;
                title.replaceWith(around);
            } else {
                title.replaceWith(around);
                around.append(title);
            }
        }"""
        controls = [("button", {}), ("a", {"href": "#"}), ("input", {}), ("textarea", {}),
                    ("select", {}), ("div", {"role": "button"}), ("div", {"role": "link"}),
                    ("div", {"role": "menuitem"}), ("div", {"role": "checkbox"}),
                    ("div", {"role": "switch"}), ("div", {"contenteditable": "true"}),
                    ("button", {}, "as the title")]
        others = [("a", {}), ("div", {}), ("div", {"role": "presentation"}),
                  ("div", {"contenteditable": "false"}),
                  ("div", {"role": "button"}, "around the row")]
        for tag, attributes, *where in controls + others:
            how = {"tag": tag, "set": attributes, "where": (where or ["around the title"])[0]}
            with self.subTest(how):
                self.show()
                self.run_in_page(wrap, how)
                expected = "unsure" if (tag, attributes, *where) in controls else "clicked"
                self.assertEqual(self.run_in_page(scripts.OPEN, RELEASE)["answer"], expected)
                self.assertEqual(self.run_in_page(OPENED),
                                 [] if expected == "unsure" else [RELEASE])

    def test_a_row_without_any_title_text_is_clicked_as_a_row(self):
        self.show()
        self.run_in_page("""() => {
            const row = document.querySelector('[role=treeitem][data-item-type=chat]');
            row.addEventListener('click', () => window.fixture.opened.push('the row itself'));
            row.firstChild.replaceChildren(row.querySelector('[role=img]'));
        }""")
        self.assertEqual(self.run_in_page(scripts.OPEN, RELEASE),
                         {"answer": "clicked", "unread": False, "newest": ""})
        self.assertEqual(self.run_in_page(OPENED), ["the row itself"])

    def test_a_chat_whose_id_ends_as_another_ones_does_is_not_taken_for_it(self):
        listed = fixture.chats()
        longer = "19:x" + BEN
        listed.insert(0, fixture.chat(longer, "Another chat", [fixture.message(0)], marked=True))
        CHROME.show(fixture.page(listed))
        CHROME.frame(TAB)
        self.assertEqual(self.run_in_page(scripts.ROW, BEN), {"unread": False, "menu": False})
        self.open(BEN)
        self.assertEqual(self.run_in_page(OPENED), [BEN])
        self.assertEqual(self.run_in_page(scripts.ROW, longer)["unread"], True)
        self.right_click(BEN)
        self.frames()
        self.assertEqual(self.run_in_page(scripts.MARK_ITEM, scripts.MARK_UNREAD), "tagged",
                         "the menu is that of the chat that was read")

    def test_in_a_page_that_is_shown_nothing_is_clicked(self):
        self.show(hidden=False)
        self.assertEqual(self.run_in_page(scripts.OPEN, ADA),
                         {"answer": "shown", "unread": True, "newest": ""})
        self.assertEqual(self.run_in_page(scripts.OPEN, NOBODY),
                         {"answer": "shown", "unread": False, "newest": ""})
        self.frames(3)
        self.assertEqual(self.run_in_page(OPENED), [])
        self.assertEqual(self.run_in_page(scripts.STATE, BEN)["open"], False)


class Messages(InThePage):
    def test_only_rows_with_an_id_of_thirteen_digits_are_messages(self):
        self.show()
        self.open(RELEASE)
        seen = self.messages(RELEASE)
        self.assertEqual([row["id"] for row in seen["rows"]],
                         [at(n) for n in (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 12)],
                         "not the message that is being sent, and not the line without an id")
        self.assertEqual((seen["title"], seen["oldest"]), ("Release planning", at(0)))
        self.assertEqual(seen["rows"][1], {"id": at(1), "author": "Ben Sample", "quote": "",
                                           "text": "Which tests are still open?",
                                           "files": [], "images": 0})

    def test_a_row_whose_id_only_resembles_a_message_id_is_no_message(self):
        self.show()
        self.open(RELEASE)
        # Thirteen digits that begin with a zero, and a longer number that ends as an id does.
        self.run_in_page("""(ids) => {
            const row = document.querySelector('[data-tid=chat-pane-message][data-mid]');
            for (const mid of ids) {
                const copy = row.cloneNode(true);
                copy.setAttribute('data-mid', mid);
                row.parentElement.append(copy);
            }
        }""", ["0798000000000", "55" + at(1)])
        seen = self.messages(RELEASE)
        self.assertEqual([row["id"] for row in seen["rows"]],
                         [at(n) for n in (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 12)])
        self.assertEqual(seen["oldest"], at(0), "and it is not the oldest message either")

    def test_a_quote_is_given_apart_and_a_link_preview_is_left_out(self):
        self.show()
        self.open(RELEASE)
        rows = {row["id"]: row for row in self.messages(RELEASE)["rows"]}
        self.assertEqual((rows[at(5)]["text"], rows[at(5)]["quote"]),
                         ("Yes, if the tests pass.", "Ada Example\nCan we ship on the ninth?"))
        self.assertEqual(rows[at(6)]["text"],
                         "The notes are at https://example.com/notes?week=3")
        self.assertEqual(rows[at(6)]["quote"], "")

    def test_files_are_named_by_their_lines_and_by_the_cards_that_show_no_name(self):
        self.show()
        self.open(RELEASE)
        rows = {row["id"]: row for row in self.messages(RELEASE)["rows"]}
        self.assertEqual(rows[at(7)]["files"], ["plan.pdf", "2 files", "diagram.png"])
        self.assertEqual((rows[at(7)]["text"], rows[at(7)]["images"]),
                         ("Here is the plan.", 0))
        self.assertEqual((rows[at(8)]["images"], rows[at(8)]["files"]), (2, []))
        self.run_in_page("""(id) => {
            document.getElementById('content-' + id).append(document.createElement('img'));
        }""", at(8))
        rows = {row["id"]: row for row in self.messages(RELEASE)["rows"]}
        self.assertEqual(rows[at(8)]["images"], 2, "a picture of another kind is not counted")

    def test_a_long_text_is_cut_without_leaving_half_a_character(self):
        self.show()
        self.open(RELEASE)
        text = {row["id"]: row for row in self.messages(RELEASE)["rows"]}[at(9)]["text"]
        self.assertEqual(halves(text), [])
        self.assertEqual(text, "x" * 5999)

        # A text whose cut falls between two whole characters keeps all 6,000.
        self.run_in_page("""(id) => {
            document.getElementById('content-' + id).textContent = 'y'.repeat(6005);
        }""", at(3))
        text = {row["id"]: row for row in self.messages(RELEASE)["rows"]}[at(3)]["text"]
        self.assertEqual(text, "y" * 6000)

    def test_a_long_quote_and_a_long_list_of_files_are_cut(self):
        self.show()
        self.open(BUDGET)
        first, second = self.messages(BUDGET)["rows"]
        self.assertEqual(first["files"], [f"receipt-{n}.pdf" for n in range(10)])
        self.assertEqual(second["quote"], "Ben Sample\n" + "q" * 589)
        self.assertEqual(second["text"], "Thank you.")

    def test_only_messages_after_the_one_named_are_given_and_the_oldest_is_still_said(self):
        self.show()
        self.open(RELEASE)
        seen = self.messages(RELEASE, after=at(8))
        self.assertEqual([row["id"] for row in seen["rows"]], [at(9), at(12)])
        self.assertEqual(seen["oldest"], at(0))
        self.assertEqual(self.messages(RELEASE, after=at(12))["rows"], [])
        self.assertEqual(len(self.messages(RELEASE, after=fixture.SENDING)["rows"]), 11,
                         "an id of another form names no message to read after")

    def test_the_newest_messages_that_are_held_already_are_given_again(self):
        self.show()
        self.open(RELEASE)

        def ids(after, overlap):
            return [row["id"] for row in self.messages(RELEASE, after, overlap=overlap)["rows"]]

        on_the_page = [at(n) for n in (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 12)]
        self.assertEqual(ids(at(8), 3), [at(6), at(7), at(8), at(9), at(12)])
        self.assertEqual(ids(at(8), 0), [at(9), at(12)])
        self.assertEqual(ids(at(8), 20), on_the_page, "no more than the page holds")
        self.assertEqual(ids(at(8), 12), on_the_page, "nine are held, and twelve asked for")
        self.assertEqual(ids(at(12), 1), [at(12)], "the message named is the newest one held")
        self.assertEqual(ids(at(10), 2), [at(8), at(9), at(12)],
                         "counted from the message named, whether it is on the page or not")
        self.assertEqual(ids("", 5), on_the_page, "with no message named, none is held")
        self.assertEqual(self.messages(RELEASE, at(8), overlap=3)["oldest"], at(0))
        for no_count in (-1, 2.5, "3", None):
            self.assertEqual(ids(at(8), no_count), [at(9), at(12)], no_count)

        # The newest are the ones with the greatest ids, wherever the page has put them.
        self.run_in_page("""() => {
            const first = document.querySelector('[data-tid=chat-pane-message][data-mid]');
            first.parentElement.append(first);
        }""")
        self.assertEqual(ids(at(8), 2), [at(7), at(8), at(9), at(12)])

        # And they are counted inside the pane, like everything of a message.
        self.show(pinned=True)
        self.open(ADA)
        self.assertEqual([row["id"] for row in self.messages(ADA, at(2), overlap=2)["rows"]],
                         [at(1), at(2)])

    def test_a_message_that_was_edited_comes_back_under_its_id_with_its_new_words(self):
        self.show()
        self.open(RELEASE)
        self.run_in_page("""(id) => {
            document.getElementById('content-' + id).lastChild.textContent = 'I take both.';
        }""", at(3))
        rows = {row["id"]: row for row in self.messages(RELEASE)["rows"]}
        self.assertEqual(rows[at(3)]["text"], "I take both.")

    def test_another_chat_or_a_page_without_messages_is_said_and_not_read(self):
        self.show()
        self.assertEqual(self.messages(RELEASE), {"error": "wrong_chat"})
        self.open(RELEASE)
        self.assertEqual(self.messages(BEN), {"error": "wrong_chat"})
        self.run_in_page(
            "() => document.querySelector('[data-tid=message-pane-list-viewport]').remove()")
        self.assertEqual(self.messages(RELEASE), {"error": "no_pane"})

    def test_two_message_panes_are_none_and_nothing_is_read_or_scrolled(self):
        self.show(side_pane=True)
        self.assertEqual(self.run_in_page(scripts.STATE, BEN), state(False, 0, at(90)),
                         "the one pane the page holds, whatever chat it belongs to")
        self.assertEqual(self.messages(BEN), {"error": "wrong_chat"})
        self.assertEqual(self.run_in_page(scripts.OPEN, BEN)["newest"], at(90))
        self.frames(2)
        self.assertEqual(self.run_in_page(scripts.STATE, BEN), state(True, -1, panes=2))
        self.assertEqual(self.messages(BEN), {"error": "panes"})
        self.assertEqual(self.messages(ADA), {"error": "wrong_chat"})
        tops = ("() => [...document.querySelectorAll('[data-tid=message-pane-list-viewport]')]"
                ".map((view) => view.scrollTop)")
        before = self.run_in_page(tops)
        self.assertEqual(self.run_in_page(scripts.UP), "none")
        self.assertEqual(self.run_in_page(scripts.BOTTOM), "none")
        self.assertEqual((before, self.run_in_page(tops)), ([340, 0], [340, 0]))
        self.assertEqual(self.run_in_page(scripts.OPEN, ADA)["newest"], "",
                         "and the click sees no newest message in either")

    def test_a_message_is_read_inside_the_pane_and_nowhere_else_on_the_page(self):
        self.show(pinned=True)
        self.open(ADA)
        outside = self.run_in_page("""(mid) => [
            document.querySelectorAll('[data-tid=chat-pane-message]').length,
            document.getElementById('content-' + mid).innerText,
        ]""", at(2))
        self.assertEqual(outside, [4, "Pinned: Message 2"],
                         "the page shows the newest message twice, above the pane first")
        seen = self.messages(ADA)
        self.assertEqual([row["id"] for row in seen["rows"]], [at(0), at(1), at(2)])
        self.assertEqual(seen["rows"][2], {"id": at(2), "author": "Ada Example", "quote": "",
                                           "text": "Message 2", "files": [], "images": 0})
        self.assertEqual(self.run_in_page(scripts.STATE, ADA), state(True, 0, at(2)))


class Scrolling(InThePage):
    def ids(self):
        return [row["id"] for row in self.messages(BEN)["rows"]]

    def test_older_messages_come_as_the_pane_is_scrolled_up_with_a_busy_mark_meanwhile(self):
        self.show()
        self.open(BEN)
        self.assertEqual(self.ids(), [at(n) for n in range(44, 60)])
        top = "() => document.querySelector('[data-tid=message-pane-list-viewport]').scrollTop"
        self.assertEqual(self.run_in_page(top), 340)
        self.assertEqual(self.run_in_page(scripts.UP), "ok")
        self.assertEqual(self.run_in_page(top), 85, "up by 85 hundredths of the pane's 300")
        self.assertEqual(self.ids(), [at(n) for n in range(44, 60)],
                         "nothing is drawn before a frame")
        self.frames()
        self.assertEqual(self.run_in_page(scripts.STATE, BEN)["busy"], 1)
        self.frames()
        self.assertEqual(self.run_in_page(scripts.STATE, BEN)["busy"], 0)
        self.assertEqual(self.ids(), [at(n) for n in range(38, 54)],
                         "six older ones, and the newest are no longer on the page")
        self.assertEqual(self.messages(BEN)["oldest"], at(38))

        self.assertEqual(self.run_in_page(scripts.BOTTOM), "ok")
        self.frames()
        self.assertEqual(self.ids(), [at(n) for n in range(44, 60)])

    def test_the_top_of_a_chat_is_said(self):
        self.show()
        self.open(ADA)
        self.assertEqual(self.run_in_page(scripts.UP), "top")

    def test_without_an_open_chat_there_is_nothing_to_scroll(self):
        self.show()
        self.assertEqual(self.run_in_page(scripts.BOTTOM), "none")
        self.assertEqual(self.run_in_page(scripts.UP), "none")

    def test_in_a_page_that_is_shown_nothing_is_scrolled(self):
        self.show(hidden=False)
        self.assertEqual(self.run_in_page(scripts.BOTTOM), "shown",
                         "that the page is shown is said before anything else")
        self.assertEqual(self.run_in_page(scripts.UP), "shown")
        CHROME.click(TAB, scripts.ROW_SELECTOR % BEN)       # the person opens a chat
        for _ in range(20):
            self.frames()
            if self.run_in_page(scripts.STATE, BEN) == state(True, 0, at(59)):
                break
        place = """(top) => {
            const view = document.querySelector('[data-tid=message-pane-list-viewport]');
            if (top !== null) view.scrollTop = top;
            return view.scrollTop;
        }"""
        self.assertEqual(self.run_in_page(place, 120), 120)
        self.assertEqual(self.run_in_page(scripts.BOTTOM), "shown")
        self.assertEqual(self.run_in_page(place), 120)
        self.assertEqual(self.run_in_page(scripts.UP), "shown")
        self.assertEqual(self.run_in_page(place), 120)

    def test_the_page_is_asked_whether_it_is_hidden(self):
        self.show()
        self.assertIs(self.run_in_page(scripts.HIDDEN), True)
        self.show(hidden=False)
        self.assertIs(self.run_in_page(scripts.HIDDEN), False)

    def test_a_tab_the_person_brings_to_the_front_says_that_it_is_shown_from_then_on(self):
        self.show(shown_when="older")
        self.open(BEN)
        self.assertEqual(self.run_in_page(scripts.UP), "ok")
        self.frames()
        self.assertIs(self.run_in_page(scripts.HIDDEN), True, "the older messages still load")
        self.frames()
        self.assertIs(self.run_in_page(scripts.HIDDEN), False)
        self.assertEqual(self.run_in_page(scripts.LIST)["visibility"], "visible")
        top = "() => document.querySelector('[data-tid=message-pane-list-viewport]').scrollTop"
        before = self.run_in_page(top)
        self.assertEqual(self.run_in_page(scripts.UP), "shown")
        self.assertEqual(self.run_in_page(scripts.BOTTOM), "shown")
        self.assertEqual(self.run_in_page(top), before)
        self.assertEqual(self.run_in_page(scripts.OPEN, ADA)["answer"], "shown")


class TheUnreadMark(InThePage):
    def test_a_row_says_whether_it_is_drawn_unread_and_whether_a_menu_is_open(self):
        self.show()
        self.assertEqual(self.run_in_page(scripts.ROW, ADA), {"unread": True, "menu": False})
        self.assertEqual(self.run_in_page(scripts.ROW, BEN), {"unread": False, "menu": False})
        self.assertIsNone(self.run_in_page(scripts.ROW, "19:nobody@thread.v2"))

    def test_a_rows_place_is_its_box_in_whole_pixels_and_changes_when_the_list_moves(self):
        self.show(moves=True)
        self.run_in_page("""() => {
            const list = document.getElementById('list');
            list.style.padding = '0.6px 0 0 0.3px';
            list.style.width = '240.4px';
            for (const row of list.querySelectorAll('[data-item-type=chat]')) {
                row.style.height = '30.7px';
            }
        }""")
        box = """(value) => {
            const row = document.querySelector('[data-fui-tree-item-value="' + value + '"]');
            const box = row.getBoundingClientRect();
            return [box.left, box.top, box.width, box.height];
        }"""
        exact = self.run_in_page(box, "chat|" + ADA)
        self.assertTrue(all(number != round(number) for number in exact), exact)
        before = self.run_in_page(scripts.PLACE, ADA)
        self.assertEqual(before, dict(zip(("left", "top", "width", "height"),
                                          (int(number + 0.5) for number in exact))))
        self.assertIsNone(self.run_in_page(scripts.PLACE, NOBODY))
        self.right_click(ADA)
        self.assertEqual(self.run_in_page(scripts.PLACE, ADA), before,
                         "nothing has moved before a frame is drawn")
        self.frames()
        after = self.run_in_page(scripts.PLACE, ADA)
        self.assertEqual(after, {**before, "top": before["top"] + 31},
                         "the chat that went to the top has moved this one down by a row")

    def test_opening_takes_a_mark_set_by_hand_and_leaves_new_messages_unread(self):
        self.show()
        self.open(ADA)
        self.assertEqual(self.run_in_page(scripts.ROW, ADA)["unread"], False)
        self.open(RELEASE)
        self.assertEqual(self.run_in_page(scripts.ROW, RELEASE)["unread"], True)

    def test_the_one_item_that_marks_a_chat_unread_is_tagged_and_gives_the_mark_back(self):
        self.show()
        self.open(ADA)
        self.right_click(ADA)
        self.assertEqual(self.run_in_page(scripts.MARK_ITEM, scripts.MARK_UNREAD), "none",
                         "the menu is not drawn before a frame")
        self.frames()
        self.assertEqual(self.run_in_page(scripts.ROW, ADA), {"unread": False, "menu": True})
        self.assertEqual(self.run_in_page(scripts.MARK_ITEM, scripts.MARK_UNREAD), "tagged")
        self.assertEqual(self.run_in_page(TAGGED), ["Mark as unread"])
        CHROME.click(TAB, scripts.MARKED_ITEM)
        self.frames()
        self.assertEqual(self.run_in_page(scripts.ROW, ADA), {"unread": True, "menu": False})
        self.assertEqual(self.run_in_page(PRESSED), ["Mark as unread"])

    def test_the_label_is_compared_whole_and_without_regard_to_case(self):
        self.show()
        self.right_click(BEN)
        self.frames()
        self.assertEqual(self.run_in_page(scripts.MARK_ITEM, "  MARK AS UNREAD "), "tagged")
        self.assertEqual(self.run_in_page(scripts.MARK_ITEM, "Mark as"), "absent")
        self.assertEqual(self.run_in_page(TAGGED), [], "the tag of before is taken away")
        self.assertEqual(self.run_in_page(scripts.MARK_ITEM, "mute"), "tagged")
        self.assertEqual(self.run_in_page(TAGGED), ["Mute"])
        CHROME.click(TAB, scripts.MARKED_ITEM)
        self.assertEqual(self.run_in_page(PRESSED), ["Mute"],
                         "the selector goes to the item that is tagged and to no other")

    def test_a_menu_without_the_item_or_with_two_of_them_tags_nothing(self):
        self.show(menu="bare")
        self.right_click(BEN)
        self.frames()
        self.assertEqual(self.run_in_page(scripts.MARK_ITEM, scripts.MARK_UNREAD), "absent")
        self.assertEqual(self.run_in_page(TAGGED), [])
        CHROME.key(TAB, "Escape")
        self.frames()
        self.assertEqual(self.run_in_page(scripts.ROW, BEN), {"unread": False, "menu": False})

        # The menu of a chat that is drawn unread offers to mark it read.
        self.show()
        self.right_click(RELEASE)
        self.frames()
        self.assertEqual(self.run_in_page(scripts.MARK_ITEM, scripts.MARK_UNREAD), "absent")

        self.right_click(BEN)
        self.frames()
        self.run_in_page("""() => {
            const item = document.querySelector('[role=menuitem]');
            item.parentElement.append(item.cloneNode(true));
        }""")
        self.assertEqual(self.run_in_page(scripts.MARK_ITEM, scripts.MARK_UNREAD), "absent")
        self.assertEqual(self.run_in_page(TAGGED), [])
        self.assertEqual(self.run_in_page(PRESSED), [])

    def test_with_two_menus_on_the_page_no_item_is_tagged(self):
        self.show(other_menu=True)
        self.assertEqual(self.run_in_page(scripts.ROW, BEN), {"unread": False, "menu": True})
        self.assertEqual(self.run_in_page(scripts.MARK_ITEM, scripts.MARK_UNREAD), "tagged",
                         "the one menu there is, whatever it belongs to")
        self.right_click(BEN)
        self.frames()
        self.assertEqual(self.run_in_page(scripts.MARK_ITEM, scripts.MARK_UNREAD), "absent")
        self.assertEqual(self.run_in_page(TAGGED), [])
        CHROME.key(TAB, "Escape")
        self.frames()
        self.assertEqual(self.run_in_page(scripts.MARK_ITEM, "mute"), "tagged")

        # The menu of a chat that is drawn unread lacks the item, and the other menu has it.
        self.right_click(RELEASE)
        self.frames()
        self.assertEqual(self.run_in_page(scripts.MARK_ITEM, scripts.MARK_UNREAD), "absent")
        self.assertEqual(self.run_in_page(TAGGED), [])

    def test_an_item_outside_the_menu_is_not_the_menus(self):
        self.show()
        self.run_in_page("""() => {
            const stray = document.createElement('div');
            stray.setAttribute('role', 'menuitem');
            stray.textContent = 'Mark as unread';
            stray.addEventListener('click', () => window.fixture.pressed.push('a stray item'));
            document.body.prepend(stray);
        }""")
        self.assertEqual(self.run_in_page(scripts.MARK_ITEM, scripts.MARK_UNREAD), "none",
                         "no menu is open")
        self.assertEqual(self.run_in_page(TAGGED), [])
        self.right_click(BEN)
        self.frames()
        self.assertEqual(self.run_in_page(scripts.MARK_ITEM, scripts.MARK_UNREAD), "tagged")
        CHROME.click(TAB, scripts.MARKED_ITEM)
        self.assertEqual(self.run_in_page(PRESSED), ["Mark as unread"])

    def test_a_menu_that_opens_only_at_the_second_right_click(self):
        self.show(menu="second")
        self.right_click(BEN)
        self.frames()
        self.assertEqual(self.run_in_page(scripts.MARK_ITEM, scripts.MARK_UNREAD), "none")
        self.right_click(BEN)
        self.frames()
        self.assertEqual(self.run_in_page(scripts.MARK_ITEM, scripts.MARK_UNREAD), "tagged")


class FindingAChrome(unittest.TestCase):
    """Which program the tests run in. These tests need no Chrome."""

    def programs(self, folder, *names):
        for name in names:
            # A file that the system takes for a program: by its ending on Windows, by its
            # mode elsewhere.
            path = Path(folder, name + (".bat" if os.name == "nt" else ""))
            path.write_text("")
            path.chmod(0o755)

    def find(self, folder, named=None):
        environment = {"PATH": str(folder)}
        if named is not None:
            environment[reader_chrome.VARIABLE] = named
        exists = os.path.exists
        # On a Mac the Chrome among this computer's own applications is no part of the test.
        with mock.patch.dict(os.environ, environment), mock.patch.object(
                os.path, "exists",
                lambda path: not str(path).startswith("/Applications/") and exists(path)):
            if named is None:
                os.environ.pop(reader_chrome.VARIABLE, None)
            return reader_chrome.find()

    def test_the_first_of_the_known_names_on_the_path_is_taken(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertIsNone(self.find(folder))
            self.programs(folder, "chromium")
            self.assertEqual(Path(self.find(folder)).stem, "chromium")
            self.programs(folder, "google-chrome", "another-browser")
            self.assertEqual(Path(self.find(folder)).stem, "google-chrome")

    def test_the_program_the_variable_names_is_taken_and_no_other(self):
        with tempfile.TemporaryDirectory() as folder:
            self.programs(folder, "google-chrome", "my-browser")
            self.assertEqual(Path(self.find(folder, "my-browser")).stem, "my-browser")
            self.assertIsNone(self.find(folder, str(Path(folder, "missing"))),
                              "a variable that names no program is not passed over")

    def test_without_a_chrome_the_tests_are_skipped_and_the_reason_says_what_to_do(self):
        with mock.patch.object(reader_chrome, "Chrome") as started, \
                mock.patch.object(reader_chrome, "find", return_value=None), \
                mock.patch(__name__ + ".CHROME", None):
            setUpModule()
            with self.assertRaises(unittest.SkipTest) as skipped:
                NeedsChrome.setUpClass()
        started.assert_not_called()
        self.assertIn(reader_chrome.VARIABLE, str(skipped.exception))
        self.assertIn("google-chrome", str(skipped.exception))


class TheChrome(NeedsChrome):
    """What the other tests rely on in `tests/reader_chrome.py`."""

    def test_a_script_that_throws_and_a_click_on_nothing_are_errors_with_a_code(self):
        CHROME.show(fixture.page())
        with self.assertRaises(reader_chrome.PageError) as caught:
            CHROME.evaluate(TAB, "() => { throw new TypeError('no such thing'); }")
        self.assertEqual(caught.exception.code, "script")
        self.assertIn("TypeError", str(caught.exception))
        with self.assertRaises(reader_chrome.PageError) as caught:
            CHROME.click(TAB, "#nothing")
        self.assertEqual(caught.exception.code, "failed")

    def test_a_script_gets_its_argument_as_a_value_and_may_be_asynchronous(self):
        CHROME.show(fixture.page())
        self.assertEqual(CHROME.evaluate(TAB, "async (given) => [given.n + 1, given.text]",
                                         {"n": 1, "text": "\"'</script>"}),
                         [2, "\"'</script>"])
        self.assertIsNone(CHROME.evaluate(TAB, "(given) => given"))
        self.assertEqual(halves(CHROME.evaluate(TAB, "() => '\\ud83d'")), ["\ud83d"],
                         "half a character pair reaches the test as it left the page")

    def test_the_steps_since_the_page_was_loaded_are_recorded_in_order(self):
        CHROME.show(fixture.page())
        CHROME.frame(TAB)
        CHROME.evaluate(TAB, "() => 1", 2)
        CHROME.click(TAB, scripts.ROW_SELECTOR % BEN, right=True)
        CHROME.key(TAB, "Escape")
        self.assertEqual(CHROME.log, [
            ("frame",), ("evaluate", "() => 1", 2),
            ("click", scripts.ROW_SELECTOR % BEN, True), ("key", "Escape")])

    @unittest.skipUnless(hasattr(os, "killpg"), "process groups are how this is checked")
    def test_closing_leaves_no_process_and_no_profile_and_fails_without_a_result(self):
        other = reader_chrome.Chrome(reader_chrome.find())
        other.show(fixture.page())
        self.assertTrue(os.path.isdir(other.profile))
        self.assertTrue(reader_chrome._group_lives(other.pid))
        other.close()
        self.assertFalse(reader_chrome._group_lives(other.pid))
        self.assertFalse(os.path.exists(other.profile))

        # A page that never ran its steps is a failed run, and is cleaned up all the same.
        broken = reader_chrome.Chrome(reader_chrome.find())
        broken._asked += 1
        with self.assertRaises(reader_chrome.PageError):
            broken.close()
        self.assertFalse(reader_chrome._group_lives(broken.pid))
        self.assertFalse(os.path.exists(broken.profile))


if __name__ == "__main__":
    unittest.main()
