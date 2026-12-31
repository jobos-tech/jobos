"""What another part of the server than the page asks a job's agent, and waits for (`Asking.ask`):
in several chats beside each other, with a picture, with a longest time of its own, and for somebody
who may not see the tasks of the job. What becomes of a question of the page is in
`tests/test_asking.py`."""

import inspect
import os
import stat
import time
import unittest
from unittest import mock

from jobos import own_files
from jobos.hermes_plugin import readers, section
from jobos.server import asking
from tests.asking_case import Case
from tests.test_talk import alive

JPEG = b"\xff\xd8\xff\xe0 a picture"
PNG = b"\x89PNG\r\n\x1a\n a picture"
WEBP = b"RIFF\x10\x00\x00\x00WEBPVP8 a picture"

ONE, OTHER = "bot:7", "bot:8"


class Held(Case):
    """Questions that the agent is at until the test lets it go on."""

    def is_at(self, name):
        return (self.place / f"at-{name}").exists()

    def at(self, name):
        self.until(lambda: self.is_at(name), f"the agent at the question {name}")

    def go(self, name):
        (self.place / f"go-{name}").touch()

    def says(self, chat, text, **way):
        """What the agent answers in this chat."""
        came = self.asking.ask("acme", chat, text, **way)
        self.assertEqual((came.state, came.sentence), ("answered", ""), came)
        return came.answer


class Chats(Held):
    """Each key has a chat with the agent of its own."""

    def test_the_form_of_the_call(self):
        """The parts for meetings and for the calendar are written to it."""
        self.assertEqual(
            str(inspect.signature(asking.Asking.ask)).partition(" ->")[0],
            "(self, job: 'str', chat: 'str', text: 'str', picture: 'bytes | None' = None, "
            f"seconds: 'float' = {asking.SECONDS}, reads: 'bool' = False, first: 'bool' = False)")
        state, answer, sentence = self.asking.ask("acme", ONE, "tell a")
        self.assertEqual((state, answer, sentence), (asking.ANSWERED, "a", ""))

    def test_two_chats_know_nothing_of_each_other(self):
        self.answered("tell a")
        self.assertEqual(self.says(ONE, "recall it"), "recall it")
        self.assertEqual(self.answered("recall both"), "tell a | recall both")
        self.assertEqual(self.says(ONE, "recall more"), "recall it | recall more")
        self.assertEqual(self.says(OTHER, "recall that"), "recall that")

    def test_the_page_is_told_of_its_own_questions_alone(self):
        self.answered("tell a")
        self.says(ONE, "tell b")
        waits = self.aside(OTHER, "hold c")
        self.at("c")
        self.assertEqual([one["question"] for one in self.asking.told("acme")["questions"]],
                         ["tell a"])
        self.go("c")
        self.assertEqual(waits().answer, "c")

    def test_a_chat_goes_on_for_as_long_as_the_server_runs(self):
        self.says(ONE, "tell a")
        self.clock.now += 3 * 24 * 3600
        self.asking.forget()
        self.assertEqual(self.says(ONE, "recall it"), "tell a | recall it")

    def test_neither_a_question_nor_its_answer_is_held_once_it_was_given(self):
        self.says(ONE, "tell Rutabaga")
        self.assertNotIn("Rutabaga", repr(vars(self.asking)))
        self.assertEqual(self.asking._under_way, {"acme": []})

    def test_what_stands_before_a_question_says_where_it_was_asked(self):
        """Nothing that was typed is ever the first of what Hermes reads."""
        self.answered("tell a")
        self.says(ONE, "tell a")
        self.assertEqual([call["said"] for call in self.calls()],
                         [asking.BEFORE + "tell a", asking.IN_BOT + "tell a"])
        for before in (asking.BEFORE, asking.IN_BOT):
            self.assertRegex(before, r"^[A-Z][A-Za-z' ]+: $")
        self.asking.ask("acme", ONE, "/ping")
        self.assertFalse((self.place / "ran").exists())

    def test_the_agent_is_looked_at_once_for_all_chats(self):
        """Hermes takes a second or so to say how it is set up."""
        self.answered("tell a")
        for chat in (ONE, OTHER):
            self.says(chat, "tell a")
        self.assertEqual(len(self.calls("config")), 1)

    def test_a_part_can_ask_about_a_longer_text_than_a_person_types(self):
        long = "tell " + "a" * (asking.WRITTEN - 5)
        self.assertEqual(self.says(ONE, long)[:9], "a" * 9)
        came = self.asking.ask("acme", ONE, long + "a")
        self.assertEqual((came.state, came.answer, came.sentence),
                         ("hindered", "", "A question has 100,000 characters at the most."))

    def test_the_agent_of_another_job_is_not_asked(self):
        came = self.asking.ask("globex", ONE, "tell a")
        self.assertEqual((came.state, came.answer), ("hindered", ""))
        self.assertTrue(came.sentence.endswith(
            "this gives it the job: jobos hermes install globex --profile globex"), came)
        self.assertEqual(self.calls(), [])

    def test_a_failure_has_its_sentence_and_its_command(self):
        (self.place / "fails.txt").write_text("a reason that nobody knows")
        came = self.asking.ask("acme", ONE, "fails late")
        self.assertEqual((came.state, came.answer), ("failed", ""))
        self.assertTrue(came.sentence.endswith("of the reason: hermes -p default chat"), came)

    def test_one_question_of_a_chat_is_answered_at_a_time(self):
        first = self.aside(ONE, "hold a")
        self.at("a")
        came = self.asking.ask("acme", ONE, "tell b")
        self.assertEqual((came.state, came.answer), ("busy", ""))
        self.assertRegex(came.sentence, r"^Your agent is at the question before .*stop it\.$")
        self.go("a")
        self.assertEqual(first().answer, "a")
        self.assertEqual(self.says(ONE, "tell b"), "b")

    def test_it_can_be_ended_by_its_chat(self):
        waits, other = self.aside(ONE, "hold a"), self.aside(OTHER, "hold b")
        self.at("a")
        self.at("b")
        self.assertTrue(self.asking.interrupt("acme", ONE))
        came = waits()
        self.assertEqual((came.state, came.answer), ("stopped", ""))
        self.assertIn(asking.SAYS["stopped"][0], came.sentence)
        self.assertFalse(self.asking.interrupt("acme", ONE), "it is over")
        self.assertFalse(self.asking.interrupt("globex", OTHER))
        self.go("b")
        self.assertEqual(other().answer, "b")

    def test_a_chat_that_was_left_is_begun_anew(self):
        for text in ("tell a", "tell b"):
            self.says(ONE, text)
        self.says(OTHER, "tell c")
        self.asking.leave("acme", ONE)
        self.asking.leave("acme", "nobody's")
        self.assertEqual(self.says(ONE, "recall it"), "recall it")
        self.assertEqual(self.says(OTHER, "recall it"), "tell c | recall it")

    def test_the_end_of_the_server_ends_it_and_takes_no_other(self):
        waits = self.aside(ONE, "hold a")
        self.at("a")
        self.asking.end()
        came = waits()
        self.assertEqual((came.state, came.answer), ("stopped", ""))
        self.assertIn(asking.SAYS["ended"][0], came.sentence)
        came = self.asking.ask("acme", ONE, "tell b")
        self.assertEqual(came, ("hindered", "", "The server is ending."))

    def test_an_error_of_our_own_is_a_failure_without_a_word_of_the_question(self):
        with self.assertLogs("jobos.server") as logged, \
                mock.patch.object(asking, "_run", side_effect=ValueError("Rutabaga")):
            came = self.asking.ask("acme", ONE, "tell Rutabaga")
        self.assertEqual((came.state, came.answer), ("failed", ""))
        self.assertNotIn("Rutabaga", came.sentence + "\n".join(logged.output))
        self.assertEqual(self.says(ONE, "tell a"), "a", "the next one is asked")


class Turns(Held):
    """Two questions of a job are answered at the same time at the most."""

    WAITS = asking.SAYS["waits"][0]

    def two(self):
        """Both places are taken, one of them by the page."""
        self.ask("hold a")
        self.at("a")
        other = self.aside(ONE, "hold b")
        self.at("b")
        return other

    def none_begins(self):
        """Whoever waits looks ten times a second whether it is their turn."""
        before = len(self.calls())
        time.sleep(5 * asking.LOOK)
        self.assertEqual(len(self.calls()), before)

    def in_line(self, count):
        self.until(lambda: len(self.asking._under_way["acme"]) == count, "the question in line")

    def test_two_chats_are_answered_beside_each_other(self):
        other = self.two()
        self.go("b")
        self.assertEqual(other().answer, "b")
        self.assertEqual(self.last()["state"], "looking")

    def test_a_third_one_waits_for_the_first_place(self):
        self.assertEqual(asking.AT_ONCE, 2)
        self.two()
        third = self.aside(OTHER, "hold c")
        self.in_line(3)
        self.none_begins()
        self.go("a")
        self.at("c")
        self.go("c")
        self.assertEqual(third().answer, "c")

    def test_the_page_says_that_a_question_of_it_waits(self):
        waits = [self.aside(chat, f"hold {name}") for chat, name in ((ONE, "a"), (OTHER, "b"))]
        self.at("a")
        self.at("b")
        found = self.ask("hold c")
        self.assertEqual((found["state"], found["says"]), ("looking", self.WAITS))
        self.clock.now += asking.SILENT
        self.assertEqual(self.last()["says"], self.WAITS, "it is not at its model yet")
        self.go("a")
        self.at("c")
        self.assertEqual(self.last()["says"], "")
        self.clock.now += asking.SILENT
        self.assertEqual(self.last()["says"], asking.SAYS["silent"][0])
        self.go("b")
        self.assertEqual([one().answer for one in waits], ["a", "b"])

    def test_those_that_wait_come_in_their_order(self):
        self.two()
        for number, name in enumerate("cdef", 3):
            self.aside(f"chat:{name}", f"hold {name}")
            self.in_line(number)
        for name, following in zip("abcd", "cdef", strict=True):
            self.go(name)
            self.at(following)
            self.none_begins()

    def test_one_that_is_first_goes_before_whatever_waits(self):
        """A question of a meeting that goes on is never behind a report."""
        self.two()
        for number, (name, first) in enumerate(
                (("report", False), ("meeting", True), ("later", True)), 3):
            self.aside(name, f"hold {name}", first=first)
            self.in_line(number)
        self.none_begins()
        for name, following in (("a", "meeting"), ("b", "later"), ("meeting", "report")):
            self.go(name)
            self.at(following)
            self.none_begins()

    def test_the_time_counts_from_the_turn_on(self):
        self.two()
        third = self.aside(OTHER, "tell c", seconds=3.0)
        time.sleep(3.2)
        self.go("a")
        self.assertEqual(third().answer, "c")

    def test_one_that_waits_can_be_stopped(self):
        self.two()
        third = self.aside(OTHER, "tell c")
        self.in_line(3)
        self.assertTrue(self.asking.interrupt("acme", OTHER))
        self.assertEqual(third(), ("stopped", "", asking.SAYS["stopped"][0]))
        self.assertEqual(len(self.calls()), 2)

    def test_the_end_of_the_server_ends_those_that_wait(self):
        other = self.two()
        third = self.aside(OTHER, "tell c")
        self.in_line(3)
        self.asking.end()
        self.assertEqual([self.last()["state"], other().state, third().state], ["stopped"] * 3)
        self.assertEqual(len(self.calls()), 2)

    def test_another_job_has_places_of_its_own(self):
        self.two()
        with mock.patch.object(self.asking, "_agent", return_value={
                "home": str(self.home), "profile": None, "job": "globex"}):
            self.on("globex")
            self.assertEqual(self.asking.ask("globex", ONE, "tell c").answer, "c")


class Readers(Held):
    """Somebody who may not see the tasks of the job asks in a chat in which the tools for them
    refuse. Where the gateway that runs may not refuse them, nothing is asked."""

    def setUp(self):
        super().setUp()
        self.marked(os.getpid())

    def marked(self, *processes, agent="default"):
        """The plugin of the agent has left its marks for these processes, and no others are
        there."""
        place = self.dirs.state / readers.PLACE
        place.mkdir(exist_ok=True)
        for path in place.iterdir():
            path.unlink()
        for process in processes:
            (place / readers.mark(agent, process)).touch()

    def is_not_asked(self):
        came = self.asking.ask("acme", ONE, "tell a", reads=True)
        self.assertEqual((came.state, came.answer), ("failed", ""))
        self.assertTrue(came.sentence.startswith("This was not asked."), came)
        self.assertTrue(came.sentence.endswith(" hermes -p default gateway restart"), came)
        self.assertEqual(self.calls(), [])

    def test_each_kind_of_chat_works_in_a_directory_of_its_own(self):
        """By it the plugin knows how an answer is shown, and which tools refuse."""
        self.answered("tell a")
        self.says(ONE, "tell a")
        self.says(OTHER, "tell a", reads=True)
        for call, name in zip(self.calls(), section.PLACES, strict=True):
            self.assertTrue(os.path.samefile(call["cwd"], self.dirs.state / name), call["cwd"])
            self.assertEqual(call["holds"], [])
            if os.name == "posix":
                self.assertEqual(stat.S_IMODE(os.stat(call["cwd"]).st_mode), 0o700)
            [row] = [row for row in own_files.TABLE["state"] if row.fits(name)]
            self.assertEqual((row.directory, row.what), (True, own_files.Class.WORKING))

    def test_whoever_may_see_less_from_now_on_goes_on_in_no_chat_that_saw_more(self):
        self.says(ONE, "tell a")
        self.assertEqual(self.says(ONE, "recall it", reads=True), "recall it")
        self.assertEqual(self.says(ONE, "recall more", reads=True), "recall it | recall more")
        self.assertEqual(self.says(ONE, "recall it"), "recall it")

    def test_no_question_has_hermes_fetch_something_whoever_asks_and_wherever(self):
        """Hermes puts a file or a page into a prompt that names it like this, before any model
        reads that. What the owner asks about can be a message that somebody else wrote."""
        names = ("file:notes.txt", "folder:plans", "url:https://example.com/a", "git:3",
                 "issue:12", "diff", "staged")
        typed, given = ("tell @Ben and ben@example.com of " + ", ".join(sign + one for one in names)
                        for sign in ("@", "\uff20"))
        self.answered(typed)
        self.says(ONE, typed)
        self.says(OTHER, typed, reads=True)
        self.assertEqual([call["said"] for call in self.calls()],
                         [before + given for before in (asking.BEFORE, asking.IN_BOT,
                                                        asking.IN_BOT)])
        self.assertEqual(self.last()["question"], typed, "the page shows it as it was typed")

    def test_a_gateway_with_an_older_plugin_is_not_asked(self):
        self.marked()
        self.is_not_asked()
        self.marked(1)
        self.is_not_asked()
        self.assertEqual(self.says(ONE, "tell a"), "a", "the owner sees the tasks anyway")

    def test_nor_is_anybody_where_no_gateway_runs(self):
        """The one that Hermes would start then is not known."""
        (self.home / "gateway.pid").unlink()
        self.is_not_asked()

    def test_a_part_that_asks_such_questions_can_say_so_before_anybody_types(self):
        self.assertIsNone(self.asking.hindered("acme", reads=True))
        for gone in (self.marked, (self.home / "gateway.pid").unlink):
            gone()
            told = self.asking.hindered("acme", reads=True)
            self.assertIn("Hermes's gateway does not run, or was started before", told["says"])
            self.assertEqual(told["does"], "hermes -p default gateway restart")
            self.assertIsNone(self.asking.hindered("acme"), "the others can be asked")
        self.assertEqual(self.asking.hindered("globex", reads=True)["does"],
                         "jobos hermes install globex --profile globex")
        self.assertEqual(self.calls(), [])

    def test_the_mark_of_another_agent_says_nothing(self):
        self.marked(os.getpid(), agent="work")
        self.is_not_asked()

    def test_an_agent_with_a_gateway_of_its_own_is_known_by_that_one(self):
        work = self.home / "profiles" / "work"
        work.mkdir(parents=True)
        (work / "config.yaml").write_text("")
        self.has("acme", profile="work", home=work)
        self.marked(os.getpid(), agent="work")
        self.assertEqual(self.says(ONE, "tell a", reads=True), "a", "that for all agents answers")
        (work / "gateway.pid").write_text(str(os.getppid()))
        came = self.asking.ask("acme", ONE, "tell b", reads=True)
        self.assertEqual(came.state, "failed", "its own answers from now on")
        self.marked(os.getppid(), agent="work")
        self.assertEqual(self.says(ONE, "tell b", reads=True), "b")

    def test_the_marks_of_processes_that_are_gone_go(self):
        place = self.dirs.state / readers.PLACE
        self.marked(os.getpid(), nobody())
        (place / "what-is-this").touch()
        self.asking.forget()
        self.assertEqual(sorted(path.name for path in place.iterdir()),
                         sorted([readers.mark("default", os.getpid()), "what-is-this"]))

    def test_the_uninstaller_knows_the_marks(self):
        [row] = [row for row in own_files.TABLE["state"] if row.fits(readers.PLACE)]
        self.assertEqual((row.directory, row.what), (True, own_files.Class.WORKING))
        for agent in ("default", "my-work_2"):
            self.assertTrue(row.inside[0].fits(readers.mark(agent, 4711)))


class Pictures(Held):
    """A picture goes to the agent with the question, as a file for as long as that is asked."""

    def kept(self):
        """The pictures that lie there."""
        return sorted(path.name for path in (self.dirs.state / asking.PICTURES).glob("*"))

    def path(self):
        words = self.calls()[-1]["words"]
        return words[words.index("--image") + 1]

    def test_the_agent_is_given_it_and_it_is_gone_after_the_answer(self):
        for picture, ending in ((JPEG, ".jpg"), (PNG, ".png"), (WEBP, ".webp")):
            with self.subTest(ending=ending):
                self.says(ONE, "tell a", picture=picture)
                self.assertEqual(bytes.fromhex(self.calls()[-1]["picture"]), picture)
                self.assertTrue(self.path().endswith(ending), self.path())
                self.assertEqual(self.kept(), [])
        self.says(ONE, "tell a")
        self.assertNotIn("--image", self.calls()[-1]["words"], "the next question has none")

    @unittest.skipUnless(os.name == "posix", "a mode says nothing on Windows")
    def test_nobody_else_on_the_computer_can_look_at_it(self):
        self.aside(ONE, "hold a", picture=JPEG)
        self.at("a")
        self.assertEqual(stat.S_IMODE(os.stat(self.path()).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(self.path())).st_mode), 0o700)

    def test_it_lies_in_no_directory_of_a_chat(self):
        """Hermes takes a file that a question names out of the directory of its chat."""
        self.aside(ONE, "hold a", picture=JPEG)
        self.at("a")
        self.assertNotIn(os.path.basename(os.path.dirname(self.path())), section.PLACES)
        self.assertEqual(self.calls()[0]["holds"], [])

    def test_it_is_gone_after_a_question_that_was_stopped(self):
        waits = self.aside(ONE, "hold a", picture=JPEG)
        self.at("a")
        self.assertEqual(len(self.kept()), 1)
        self.asking.interrupt("acme", ONE)
        self.assertEqual((waits().state, self.kept()), ("stopped", []))

    def test_it_is_gone_after_a_failure(self):
        (self.place / "fails.txt").write_text("a reason")
        came = self.asking.ask("acme", ONE, "fails late", picture=JPEG)
        self.assertEqual((came.state, self.kept()), ("failed", []))
        run, calls = asking._run, []

        def breaks(command, *more):
            if "chat" not in command:
                return run(command, *more)
            calls.append(command)
            raise ValueError("a fault of our own")
        with mock.patch.object(asking, "_run", breaks), self.assertLogs("jobos.server"):
            came = self.asking.ask("acme", OTHER, "tell a", picture=JPEG)
        self.assertEqual((came.state, self.kept()), ("failed", []))
        self.assertIn("--image", calls[0])

    def test_one_that_cannot_be_deleted_costs_no_answer_and_goes_later(self):
        """Windows deletes no file that a program has open."""
        with mock.patch.object(asking.files, "remove", side_effect=PermissionError(13, "in use")):
            self.assertEqual(self.says(ONE, "tell a", picture=JPEG), "a")
        self.assertEqual(len(self.kept()), 1)
        self.asking.forget()
        self.assertEqual(self.kept(), [])

    def test_the_look_for_what_is_left_spares_one_that_is_asked_about(self):
        self.aside(ONE, "hold a", picture=JPEG)
        self.at("a")
        self.asking.forget()
        self.assertEqual(len(self.kept()), 1)

    def test_a_look_at_the_moment_at_which_it_is_made_spares_it_too(self):
        def made(path, *more, **how):
            with open(path, *more, **how):
                self.asking.forget()
                self.assertEqual(self.kept(), [os.path.basename(path)])
            os.unlink(path)
            return open(path, *more, **how)
        with mock.patch.object(asking, "open", made, create=True):
            self.assertEqual(self.says(ONE, "tell a", picture=JPEG), "a")

    def test_what_a_server_left_that_was_ended_goes_at_the_next_start(self):
        left = self.dirs.state / asking.PICTURES / "ab_9xy01.jpg"
        left.parent.mkdir()
        left.write_bytes(JPEG)
        self.addCleanup(asking.Asking(self.store, self.dirs).end)
        self.assertEqual(self.kept(), [])

    def test_what_is_no_picture_is_refused(self):
        for picture in (b"", b"GIF89a", b"RIFF\x10\x00\x00\x00WAVEfmt ", b"<svg/>", "text", 7):
            with self.subTest(picture=picture):
                self.assertEqual(self.asking.ask("acme", ONE, "tell a", picture=picture),
                                 ("hindered", "", "A picture is a JPEG, a PNG or a WebP."))
        self.assertEqual(self.calls(), [])

    def test_the_uninstaller_knows_them(self):
        [row] = [row for row in own_files.TABLE["state"] if row.fits(asking.PICTURES)]
        self.assertEqual((row.directory, row.what), (True, own_files.Class.WORKING))
        self.says(ONE, "tell a", picture=JPEG)
        self.assertTrue(row.inside[0].fits(os.path.basename(self.path())), self.path())


class Time(Held):
    """A question can have a longest time of its own, and the sentence for it says which."""

    SETTLES = 1.0

    def test_it_is_ended_after_its_own_time(self):
        began = time.monotonic()
        came = self.asking.ask("acme", ONE, "deaf", seconds=1.5)
        self.assertLess(time.monotonic() - began, self.LONGEST / 2)
        self.assertEqual(came, (
            "failed", "", "Your agent read nothing in a minute and was ended. It may not have "
            "reached its model: see whether this computer is online, and ask again."
            + asking.GOES_ON))

    def test_one_that_somebody_stopped_is_not_said_to_have_been_ended_by_the_server(self):
        stopped = self.aside(ONE, "deaf")
        self.waits()
        self.asking.interrupt("acme", ONE)
        self.asking.end()
        self.assertEqual(stopped().sentence, asking.SAYS["stopped"][0] + asking.GOES_ON)

    def test_the_sentence_has_its_minutes(self):
        for seconds, words in ((30, "a minute"), (60, "a minute"), (90, "two minutes"),
                               (120, "two minutes"), (600, "ten minutes"), (900, "15 minutes")):
            with self.subTest(seconds=seconds):
                self.assertEqual(asking._in_minutes(seconds), words)
        for why in ("late", "no_network"):
            self.assertIn(asking._in_minutes(asking.SECONDS), asking.SAYS[why][0])


class Gateway(Held):
    """A gateway of Hermes that was ended before the question was is at work on nothing, and
    nothing is said to go on."""

    SETTLES = 1.0

    def says_of_a_stop(self):
        self.ask("deaf")
        self.waits()
        self.asking.stop("acme", 1)
        return self.over()["says"]

    def test_with_no_gateway_left_nothing_goes_on(self):
        self.gateway(nobody())
        self.assertEqual(self.says_of_a_stop(), asking.SAYS["stopped"][0])
        self.assertEqual(self.answered("recall it"), "recall it", "in a new chat all the same")

    def test_with_one_that_runs_it_may(self):
        self.assertEqual(self.says_of_a_stop(), asking.SAYS["stopped"][0] + asking.GOES_ON)

    def test_a_note_of_hermes_that_cannot_be_read_ends_no_question_badly(self):
        (self.home / "gateway.pid").write_text("{")
        self.assertEqual(self.says_of_a_stop(), asking.SAYS["stopped"][0])


def nobody():
    """A number that no process has."""
    return next(pid for pid in range(4_000_000, 4_100_000) if not alive(pid))


if __name__ == "__main__":
    unittest.main()
