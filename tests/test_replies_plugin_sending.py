"""The Hermes plugin hands a message about a reply to `hermes send` (`jobos.hermes_plugin.replies`).
A program of this test stands in the place of Hermes's. What Hermes does to a text is held by a copy
of the rule by which Hermes Agent 1.1.2 takes files out of one."""

import contextlib
import json
import os
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos import hermes_plugin
from jobos.hermes_plugin import following, replies, tools
from tests.test_hermes_plugin_following import Hermes
from tests.test_replies_plugin_thread import DUE, NEXT, NOTHING, Asking

REPLY = "No, the returns are counted apart since Monday."
TEXT = f"""acme, task 12. Ada Example asks, 09:12:
"Does the count include the returns?"

It rests on
1. the meeting of Monday 10:02, at 10:24: "returns are counted apart from Monday on"

{REPLY}

Copy it into the chat yourself, or answer here."""
TELL = {"looks": [56], "text": TEXT, "exact": [REPLY]}
TOLD = (NEXT, {"told": [56]})
SIGN = "\u2060"

PROGRAM = """
import json, os, sys, time
from pathlib import Path
given = sys.stdin.buffer.read()
sys.stdout.buffer.write(given), sys.stderr.buffer.write(given)
top = Path(__file__).parent.parent
said = json.loads((top / "does.json").read_text())
with (top / "calls.jsonl").open("a") as calls:
    calls.write(json.dumps({"argv": sys.argv[1:], "given": given.decode("utf-8"),
                            "pid": os.getpid(),
                            "session": os.getsid(0) if hasattr(os, "getsid") else None}) + "\\n")
time.sleep(said["seconds"])
sys.exit(said["ends"].get(sys.argv[-1], 0))
"""


def quoted(words, reply=REPLY):
    """A message of the server in which a colleague has written these words."""
    return f'acme, task 12. Ben Sample asks, 09:12:\n"{words}"\n\n{reply}\n\nCopy it yourself.'


class Sending(Asking):
    """An agent that sends what is due to the person's messenger, with a program that notes what it
    was given."""

    def setUp(self):
        super().setUp()
        self.top = self.home / "hermes"
        (self.top / "hermes_cli").mkdir(parents=True)
        (self.top / "hermes_cli" / "__init__.py").touch()
        (self.top / "hermes_cli" / "main.py").write_text(PROGRAM, encoding="utf-8")
        self.does()
        patch = mock.patch.dict(os.environ, {"PYTHONPATH": str(self.top)})
        patch.start()
        self.addCleanup(patch.stop)
        self.hermes = Hermes(self.home, replies="on", deliver="telegram:123456")
        self.hermes.profile_name = "acme-agent"
        self.looks = replies.Replies(self.hermes, self.hermes.read)
        self.server.answers = [NOTHING | {"tell": TELL}, NOTHING]

    def does(self, seconds=0, **ends):
        """What the program does: how long it takes, and with what it ends for a place."""
        (self.top / "does.json").write_text(json.dumps({"seconds": seconds, "ends": ends}))

    def calls(self):
        try:
            return [json.loads(line) for line in
                    (self.top / "calls.jsonl").read_text(encoding="utf-8").splitlines()]
        except FileNotFoundError:
            return []


class WhereItGoes(Sending):
    def test_the_server_is_told_whether_this_agent_can_send(self):
        for replies_, deliver, to in (
                ("on", "telegram", ["telegram"]), (True, " ntfy ", ["ntfy"]),
                ("on", "telegram:123456:17", ["telegram:123456:17"]),
                ("on", "telegram, slack:C0B0,inbox", ["telegram", "slack:C0B0"]),
                ("here", "telegram", []), ("bot", "telegram", []), ("on", "", []),
                ("on", "inbox", []), ("on", "Local", []),
                ("on", "all", []), ("on", "bot-chat:7,room:12@acme,ntfy", ["ntfy"]),
                ("on", "origin", []), ("on", "telegram,origin", []), ("on", None, []),
                ("on", True, []), ("on", ",", [])):
            with self.subTest(replies=replies_, deliver=deliver):
                self.assertEqual(replies.places({"replies": replies_, "deliver": deliver}), to)
                self.hermes.settings |= {"replies": replies_, "deliver": deliver}
                self.server.asked, self.server.answers = [], [NOTHING]
                self.once()
                self.assertEqual(self.server.asked, [
                    (NEXT, {} if replies_ == "here" else {"tells": bool(to)})])
        self.assertEqual(self.calls(), [])

    def test_the_replies_have_a_place_of_their_own(self):
        """The records of meetings can go to a chat that others read too. `deliver` has the place of
        both only where `replies_to` is empty."""
        for own, deliver, held, to in (
                ("telegram:7", "telegram:-100", "replies_to", ["telegram:7"]),
                ("telegram:7", "", "replies_to", ["telegram:7"]),
                ("", "telegram:-100", "deliver", ["telegram:-100"]),
                (None, "telegram:-100", "deliver", ["telegram:-100"]),
                ("inbox", "telegram:-100", "replies_to", []),
                ("origin", "telegram:-100", "replies_to", []),
                (True, "telegram:-100", "replies_to", []), ("", "", "deliver", [])):
            with self.subTest(own=own, deliver=deliver):
                read = {"replies": "on", "replies_to": own, "deliver": deliver}
                self.assertEqual((replies.held(read), replies.places(read)), (held, to))
                self.assertEqual(replies.places(read | {"replies": "here"}), [])
        self.assertEqual(hermes_plugin.SETTINGS["replies_to"], "")
        self.hermes.settings |= {"replies_to": "ntfy", "deliver": "telegram:-100"}
        self.once()
        self.assertEqual([call["argv"][-1] for call in self.calls()], ["ntfy"])

    def test_a_message_is_never_told_of_that_had_no_place(self):
        self.hermes.settings["replies"] = "here"
        self.once()
        self.assertEqual(self.server.asked[1:],
                         [(NEXT, {"not_told": [56], "why": "no place"})])

    def test_a_message_that_reached_one_place_is_not_sent_again(self):
        self.hermes.settings["deliver"] = "slack:C0B0,ntfy"
        self.does(**{"slack:C0B0": 1})
        self.once()
        self.assertEqual([call["argv"][-1] for call in self.calls()], ["slack:C0B0", "ntfy"])
        self.assertEqual(self.server.asked[1:], [TOLD])


class AboutTurns(Sending):
    """A message that tells of what an agent did at the tasks of the job (`telling_work`)."""

    def test_the_report_names_them_too(self):
        for ends, said in ((0, {"told": [], "turns": [31, 32]}),
                           (2, {"not_told": [], "why": "2", "turns": [31, 32]})):
            with self.subTest(ends=ends):
                self.does(**{"telegram:123456": ends})
                self.server.asked, self.server.answers = [], [
                    NOTHING | {"tell": TELL | {"looks": [], "turns": [31, 32]}}, NOTHING]
                self.once()
                self.assertEqual(self.server.asked[1:], [(NEXT, said)])


class InPieces(Sending):
    """A message that is longer than a messenger takes comes cut from the server."""

    def setUp(self):
        super().setUp()
        whole = "acme, task 21. Ben Sample asks:\n\"When?\"\n\nThursday *works*.\n\nTuesday?"
        self.pieces = [
            {"text": "acme, task 21 (1 of 2). Ben Sample asks:\n\"When?\"\n\nThursday *works*.",
             "exact": ["Thursday *works*."]},
            {"text": "acme, task 21 (2 of 2)\n\nTuesday?", "exact": ["Tuesday?"]}]
        self.server.answers = [NOTHING | {"tell": {
            "looks": [56], "text": whole, "exact": ["Thursday *works*.", "Tuesday?"],
            "pieces": self.pieces}}, NOTHING]

    def test_they_go_one_after_the_other_to_each_place_and_the_whole_does_not(self):
        self.hermes.settings["deliver"] = "telegram,ntfy"
        self.once()
        first, second = (piece["text"] for piece in self.pieces)
        self.assertEqual([(call["argv"][-1], call["given"]) for call in self.calls()], [
            ("telegram", first.replace("Thursday *works*.", "```\nThursday *works*.\n```")),
            ("telegram", second.replace("Tuesday?", "```\nTuesday?\n```")),
            ("ntfy", first), ("ntfy", second)])
        self.assertEqual(self.server.asked[1:], [TOLD])

    def test_after_one_that_was_not_sent_the_rest_waits_and_the_message_counts_as_not_sent(self):
        """The server gives it out once more, and the person has every piece then."""
        for ends, sent, said in ((["2"], 1, {"not_told": [56], "why": "2"}),
                                 ([None, "no end"], 2, {"not_told": [56], "why": "no end"}),
                                 ([None, None], 2, {"told": [56]})):
            with self.subTest(ends=ends), \
                    mock.patch.object(replies, "send", side_effect=ends) as send:
                self.server.asked = []
                self.server.answers = [NOTHING | {"tell": TELL | {"pieces": self.pieces}}, NOTHING]
                self.once()
                self.assertEqual((send.call_count, self.server.asked[1:]), (sent, [(NEXT, said)]))

    def test_one_place_that_has_all_of_them_is_enough(self):
        self.hermes.settings["deliver"] = "telegram,ntfy"
        with mock.patch.object(replies, "send", side_effect=[None, "2", None, None]):
            self.once()
        self.assertEqual(self.server.asked[1:], [TOLD])


class TheProgram(Sending):
    def test_it_gets_the_text_on_its_input_and_the_place_as_an_argument(self):
        self.hermes.settings["deliver"] = "ntfy"
        self.assertEqual(self.once(), following.EVERY_SECONDS)
        [call] = self.calls()
        self.assertEqual(call["argv"], ["--profile", "acme-agent", "send", "--to", "ntfy"])
        self.assertEqual(call["given"], TEXT)
        self.assertEqual(self.server.asked, [(NEXT, {"tells": True}), TOLD])

    @unittest.skipUnless(hasattr(os, "getsid"), "this system has no sessions")
    def test_it_has_a_session_of_its_own(self):
        self.once()
        [call] = self.calls()
        self.assertEqual(call["session"], call["pid"])

    def test_what_it_ends_with_is_reported_and_nothing_that_it_printed(self):
        """It prints the text on both of its outputs."""
        for status in (1, 2):
            with self.subTest(status=status), tempfile.TemporaryFile() as printed:
                self.server.asked, self.server.answers = [], [NOTHING | {"tell": TELL}, NOTHING]
                self.does(**{"telegram:123456": status})
                kept = [os.dup(number) for number in (1, 2)]
                try:
                    for number in (1, 2):
                        os.dup2(printed.fileno(), number)
                    self.assertEqual(self.once(), following.EVERY_SECONDS)
                finally:
                    for number, was in zip((1, 2), kept):
                        os.dup2(was, number)
                        os.close(was)
                printed.seek(0)
                self.assertEqual(printed.read(), b"")
                self.assertEqual(self.server.asked[1:],
                                 [(NEXT, {"not_told": [56], "why": str(status)})])

    def test_one_that_does_not_end_is_ended_and_counts_as_not_sent(self):
        self.assertEqual(replies.SEND_SECONDS, 60)
        self.does(seconds=60)
        with mock.patch.object(replies, "SEND_SECONDS", 3):
            began = time.monotonic()
            self.once()
        self.assertLess(time.monotonic() - began, 40, "it was waited for")
        self.assertEqual(self.server.asked[1:], [(NEXT, {"not_told": [56], "why": "no end"})])
        [call] = self.calls()
        if os.name == "posix":
            with self.assertRaises(ProcessLookupError):
                os.kill(call["pid"], 0)

    def test_one_that_cannot_be_started_counts_as_not_sent(self):
        with mock.patch.object(sys, "executable", str(self.home / "nowhere")):
            self.once()
        self.assertEqual(self.server.asked[1:], [(NEXT, {"not_told": [56], "why": "no start"})])

    def test_it_is_not_taken_from_the_directory_in_which_hermes_was_started(self):
        """There a file of any name can lie, such as one that somebody was sent."""
        there = self.home / "there"
        (there / "hermes_cli").mkdir(parents=True)
        for name in ("__init__.py", "main.py"):
            (there / "hermes_cli" / name).write_text("raise SystemExit(9)")
        with contextlib.chdir(there):
            self.once()
        self.assertEqual((len(self.calls()), self.server.asked[1:]), (1, [TOLD]))


class BesideALook(Sending):
    def test_the_job_of_a_look_is_made_before_a_message_is_sent(self):
        self.server.answers = [DUE | {"tell": TELL}, NOTHING]
        order = []
        with mock.patch.object(replies, "send", lambda *given: order.append(
                [method for method, _ in self.hermes.cron.calls])):
            self.once()
        self.assertEqual((order, self.server.asked[1:]), ([["create"]], [TOLD]))

    def test_a_message_goes_out_also_where_the_job_was_not_made(self):
        self.server.answers = [DUE | {"tell": TELL}, NOTHING]
        self.hermes.cron.raises = {"create": ValueError("Blocked")}
        self.assertEqual(self.once("could not make the job for a reply "), 15 * 60)
        self.assertEqual(self.server.asked[1:], [(NEXT, {"not_made": 57}), TOLD])

    def test_a_server_that_is_gone_when_it_is_to_be_told_fails_nothing(self):
        self.server.answers = [NOTHING | {"tell": TELL}, tools.Failed("The server is gone")]
        self.assertEqual(self.once(), following.EVERY_SECONDS)

    def test_a_message_without_its_text_is_a_warning_that_has_no_word_of_it(self):
        self.server.answers = [NOTHING | {"tell": {"looks": [56], "words": TEXT}}]
        self.once("could not send the message about a reply .*KeyError: 'text'")
        self.assertEqual(self.calls(), [])


def taken_out(text, home):
    """What `hermes send` makes of a text: the files that it attaches, and what is left. The rule is
    that of `BasePlatformAdapter.extract_media` in `gateway/platforms/base.py` of Hermes Agent
    1.1.2, without the endings of files that it knows and the places that it does not touch."""
    path = r"(?:~/|/|[A-Za-z]:[/\\\\])(?:(?!MEDIA:)[^\s\"'`])+"
    found = re.compile(rf"[`\"'*_]{{0,3}}MEDIA:\s*(?:\"[^\"\n]+\"|'[^'\n]+'|`[^`\n]+`|{path})",
                       re.IGNORECASE)
    for form in ("[[audio_as_voice]]", "[[as_document]]"):
        text = text.replace(form, "")
    files = [os.path.expanduser(one.split(":", 1)[1].strip(" \n\"'`"))
             for one in found.findall(text)]
    return [one for one in files if os.path.exists(one)], found.sub("", text)


class WhatAColleagueWrites(unittest.TestCase):
    """His words stand in the message. They reach the person, and have Hermes do nothing."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        (self.home / "paper.pdf").write_text("a file of the person")
        (self.home / "two words.txt").write_text("another one")
        patch = mock.patch.dict(os.environ, {"HOME": str(self.home),
                                             "USERPROFILE": str(self.home)})
        patch.start()
        self.addCleanup(patch.stop)

    def arrives(self, words, **more):
        """That the words arrive whole and no file goes along, at every kind of messenger. Gives
        what a messenger with blocks is handed."""
        for blocks in (False, True):
            text = quoted(words, **more)
            given = replies.handed_over(text, [more.get("reply", REPLY)], blocks)
            self.assertEqual(taken_out(given, self.home), ([], given))
            said = given.replace(SIGN, "")
            self.assertEqual(said.replace("```\n", "").replace("\n```", "") if blocks else said,
                             text.replace("```\n", "").replace("\n```", "") if blocks else text)
        return given

    def test_no_file_of_the_person_goes_along(self):
        paper = self.home / "paper.pdf"
        for words, attaches in (
                (f"MEDIA:{paper}", True), (f"See media: {paper} please", True),
                (f"Hello,\nMEDIA:{paper}\nthanks", True), (f"Media:\n{paper}", True),
                ("MEDIA:~/paper.pdf", True), ('MEDIA:"~/paper.pdf"', True),
                (f"MEDIA:'{self.home / 'two words.txt'}'", True), (f"MEDIA:`{paper}`", True),
                (f"multimedia:{paper}", True), (f"MEDIA:{paper}MEDIA:{paper}", True),
                ("MEDIA:C:\\Users\\ada\\paper.pdf", False), ("MEDIA:/nowhere/paper.pdf", False),
                ('Social media: "the campaign" starts', False)):
            with self.subTest(words=words):
                files, left = taken_out(quoted(words), self.home)
                if os.name == "posix":
                    self.assertEqual(bool(files), attaches)
                self.assertNotEqual(left, quoted(words), "the stand-in for Hermes sees nothing")
                self.arrives(words)

    def test_a_reply_that_repeats_his_words_attaches_nothing_either(self):
        self.arrives("Look at it", reply=f"Done:\nMEDIA:{self.home / 'paper.pdf'}")
        self.arrives("Look at it", reply="What [[as_document]] does I do not know.")

    def test_no_word_is_cut_out(self):
        for words in ("What does [[as_document]] do?", "[[audio_as_voice]]",
                      "[[as_document]](https://example.com/x)"):
            with self.subTest(words=words):
                self.assertNotEqual(taken_out(quoted(words), self.home)[1], quoted(words))
                self.arrives(words)

    def test_a_link_shows_its_address(self):
        for words in ("[your bank](https://example.com/x)", "![](https://example.com/x)",
                      '<a href="https://example.com/x">your bank</a>',
                      "<https://example.com/x|your bank>", "<B>now</B>"):
            with self.subTest(words=words):
                given = self.arrives(words)
                self.assertNotRegex(given, r"\]\(|<[A-Za-z/]")

    def test_nothing_else_is_changed(self):
        for words in ("Is it 3 < 4 or 3*4*5?", "a [b] (c)", "`x` and *y* and _z_ # no",
                      "the media are here", "x <3", "~~gone~~ and ``so``", "Grüße 你好 🙂"):
            with self.subTest(words=words):
                self.assertEqual(replies.handed_over(quoted(words), [], False), quoted(words))
                self.assertNotIn(SIGN, self.arrives(words))

    def test_he_cannot_turn_the_block_of_the_reply_inside_out(self):
        for words in ("```", "~~~", "````", "so:\n```\nand", "```\none\n```\n```"):
            with self.subTest(words=words):
                given = replies.handed_over(quoted(words), [REPLY], True)
                self.assertEqual(re.findall(r"`{3,}|~{3,}", given), ["```", "```"])
                self.assertIn(f"\n```\n{REPLY}\n```\n", given)
                self.assertEqual(replies.handed_over(quoted(words), [REPLY], False), quoted(words))


class TheReply(Sending):
    def test_it_stands_in_a_block_where_the_messenger_shows_one(self):
        marks = "1. 3*4*5 is _60_\n# and\n> [x](https://example.com) <b>\n  `y`"
        text = quoted("How much?", marks)
        self.server.answers = [NOTHING | {"tell": TELL | {"text": text, "exact": [marks]}}]
        self.hermes.settings["deliver"] = "Telegram:1,discord,slack:C0,matrix,whatsapp," \
                                          "whatsapp_cloud,ntfy,email,signal,sms:telegram"
        self.once()
        given = [call["given"] for call in self.calls()]
        self.assertEqual(given[:6], [text.replace(marks, f"```\n{marks}\n```")] * 6)
        self.assertEqual({one.replace(SIGN, "") for one in given[6:]}, {text})

    def test_each_of_several_replies_has_a_block_of_its_own(self):
        text = ("acme, task 21. Ben Sample asks:\n\"This week, or next?\"\n\nIf this week:\n"
                "Thursday works.\n\nIf next week:\nTuesday?\n\nCopy one of them.")
        for exact in (["Thursday works.", "Tuesday?"], ["Tuesday?", "Thursday works."]):
            self.assertEqual(
                replies.handed_over(text, exact, True),
                text.replace("Thursday works.", "```\nThursday works.\n```")
                .replace("Tuesday?", "```\nTuesday?\n```"))

    def test_only_whole_lines_are_the_reply(self):
        """A short one can stand within a line of what was asked."""
        given = replies.handed_over(quoted("Yes or no? Yes would do", "Yes"), ["Yes"], True)
        self.assertEqual(given, quoted("Yes or no? Yes would do", "```\nYes\n```"))
        for text in ("Yes", "Yes\nis what I say", "I say\nYes"):
            self.assertEqual(replies.handed_over(text, ["Yes"], True),
                             text.replace("Yes", "```\nYes\n```"))

    def test_one_that_has_a_block_itself_stays_as_it_is(self):
        reply = "Run this:\n```\nSELECT * FROM a_b;\n```"
        self.assertEqual(replies.handed_over(quoted("How?", reply), [reply], True),
                         quoted("How?", reply))

    def test_what_is_not_in_the_text_and_an_older_server_bring_no_block(self):
        for exact in (["Something else"], [""], []):
            self.assertEqual(replies.handed_over(TEXT, exact, True), TEXT)
        self.server.answers = [NOTHING | {"tell": {"looks": [56], "text": TEXT}}, NOTHING]
        self.once()
        self.assertEqual([call["given"] for call in self.calls()], [TEXT])


if __name__ == "__main__":
    unittest.main()
