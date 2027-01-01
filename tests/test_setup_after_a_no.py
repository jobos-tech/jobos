"""The setup after one in which nothing could be recorded, because the person had said no to the
system's question or the recorder had not started. Once JobOS records, it asks what a first setup
asks then, and shows the first recording. Whoever has answered is not asked again.

The computer is that of `tests/test_setup.py` with the browser of `tests/test_setup_first_look.py`,
and the Mac that of `tests/test_private_mac.py`.
"""

import json
import unittest
from unittest import mock

from jobos import hermes, setup, words
from jobos.client import banners_mac, leave_out, pairing, private_mac, told
from jobos.server import run as server_run
from tests import test_banners_mac as banners
from tests import test_private_mac as private
from tests import test_setup, test_setup_first_look
from tests.test_private_mac import one_row

STARTS = "Start the recorder now and at every login?"
DIALOG = "Press Enter to see the dialog:"
WINDOWS = f"Leave the private windows of {private.THREE} out of the recording?"
LOOK = "Do you want to look at it in your browser?"
RECORDS = "The recorder is recording the screen and the sound."
FIRST = "JobOS makes a short first recording now, to show you your screen as it is recorded."
LATER = "`jobos server page --open` shows the recordings of a day in your browser."
STATUS = "`jobos client status` says what the recorder is doing."
NOTHING = f"There is nothing to set up. {STATUS}"


class AfterIt(test_setup_first_look.Case):
    """This computer, whose server is on it too. Its words are read, and an agent has the
    recordings, so nothing else is missing."""

    def setUp(self):
        super().setUp()
        hermes.agents_file(self.dirs).write_text(json.dumps(
            [{"home": str(self.tmp), "profile": None, "job": "acme-ltd"}]), "utf-8")
        for target, name, put in (
                (words, "stands", lambda *_: []),
                (setup.Setup, "icon", lambda flow: flow.terminal.say("The icon."))):
            self.enterContext(mock.patch.object(target, name, put))

    def first(self, *answers, **options):
        """The first setup. A person says first whether the server and the recorder start at every
        login."""
        asked = [] if options.get("yes") else [None, None]
        code, out, _ = self.first_run([*asked, *answers], job="Acme Ltd", **options)
        self.assertEqual(code, 0)
        return one_row(out)

    def again(self, *answers, arrives=True, **options):
        """`jobos setup` five minutes later. Where a recording `arrives`, it is one that begins
        after that. Returns what it says, in one row. `asked` has the questions then, without
        what stands before the last one of each."""
        self.clock.sleep(300)
        if arrives:
            start = int(self.clock.now) + 3
            self.clock.after(30, lambda: self.deliver(start, picture=False))
        code, out, self.err = self.first_run(answers, **options)
        self.assertEqual(code, 0, self.err)
        self.asked = [question.partition(". ")[2] or question for question in self.person.questions]
        return one_row(out)

    def recorder_ends(self):
        self.recorder(state="stopped")

    def does_not_start(self):
        """A first setup whose recorder is kept from being started, as by an ffmpeg that is gone."""
        self.starts.refuses["client"] = setup.NotRunning("The entry is there.", "No ffmpeg.", False)
        self.assertIn("The entry is there.", self.first())
        self.starts.refuses.clear()


class OnAMac(private.OnAMac, AfterIt):
    system = "darwin"
    allow = test_setup.Computer.allow       # `jobos client allow`, not what macOS allows already

    def setUp(self):
        super().setUp()
        self.a_mac()
        (self.dirs.config / "recorder.json").write_text(json.dumps({"app": str(self.app)}))
        for target, name, put in ((private_mac, "at_the_setup", private.THE_REAL_ONE),
                                  (banners_mac, "at_the_setup", banners.THE_REAL_ONE),
                                  (leave_out, "how", lambda _dirs: "cut")):
            self.enterContext(mock.patch.object(target, name, put))

    def denied(self):
        """A first setup in which the person chooses Deny for the screen."""
        self.gate, self.allows = "consent_needed", False
        said = self.first()
        self.assertIn("is not recording now", said)
        self.allows = True
        return said

    def an_update_says(self, records=True):
        """What of the private windows an update tells the person."""
        said, here = [], told.Now([], [], [told.Thing("As it is.", "As it is.")])
        with mock.patch.object(told, "now", lambda _dirs: here):
            told.tell(self.dirs, False, said.append, records)
        return [line for line in said if "rivate windows" in line]

    def test_after_a_deny_the_next_setup_asks_what_a_first_one_asks_in_its_order(self):
        self.assertIn(private.RECORDED.format(private.FOUR), self.denied())
        said = self.again(None, None, None)
        self.assertEqual(self.asked, [WINDOWS, banners.QUESTION, LOOK])
        self.assertInOrder(said, [
            "The stand-in for the system allows the recording.", RECORDS, WINDOWS,
            private.LEFT_OUT.format(private.THREE), private.RECORDED.format("Safari"),
            banners.HELD_BACK, banners.QUESTION, banners.WHERE, FIRST, LOOK,
            "The page opens in your browser.", LATER, STATUS])
        self.assertNotIn(NOTHING, said)
        page, address = self.opened
        self.assertEqual((page, address.partition("#")[0]), (banners_mac.PAGE, f"{self.url}/"))
        self.assertCountEqual(self.asks, [private.CHROME, private.EDGE, private.BRAVE])

    def whoever_answers(self, *answers):
        """After a Deny and the next setup, nobody asks this person again: not a setup of a recorder
        that runs, nor one that starts it anew, nor an update."""
        self.denied()
        self.again(*answers)
        self.assertEqual(self.an_update_says(), [])
        said = self.again(arrives=False)
        self.assertEqual((self.asked, said.endswith(NOTHING)), ([], True), said)
        self.recorder_ends()
        self.gate = "recording"
        said += self.again(None, arrives=False)
        self.assertEqual(self.asked, [STARTS])
        for of_it in ("rivate windows", "banners", "first recording"):
            self.assertNotIn(of_it, said)

    def test_whoever_has_said_yes_is_not_asked_again(self):
        self.whoever_answers(None, None, None)

    def test_nor_whoever_has_said_no(self):
        self.whoever_answers("No, record them", "Not now.", "No.")

    def test_nor_whoever_was_told_by_a_setup_that_recorded_and_could_ask_nobody(self):
        self.assertIn(private.RECORDED.format(private.FOUR), self.first(yes=True, wait=False))
        self.deliver(int(self.clock.now), picture=False)
        self.assertEqual(self.an_update_says(), [])
        self.assertTrue(self.again(arrives=False).endswith(NOTHING))
        self.recorder_ends()
        self.again(None, arrives=False)
        self.assertEqual(self.asked, [STARTS])

    def test_an_update_before_macos_lets_it_record_leaves_the_question_open(self):
        self.denied()
        self.assertEqual(self.an_update_says(records=False), [])
        self.again(None, None, None)
        self.assertEqual(self.asked, [WINDOWS, banners.QUESTION, LOOK])

    def test_whoever_allowed_it_by_another_command_is_asked_by_the_next_setup(self):
        """It had a recording by then, so there is no first one to wait for."""
        self.denied()
        self.recorder("recording")
        self.deliver(int(self.clock.now), picture=False)
        said = self.again(None, None, arrives=False)
        self.assertEqual(self.asked, [WINDOWS, banners.QUESTION])
        self.assertTrue(said.endswith(f"{banners.WHERE} {STATUS}"), said)
        self.assertTrue(self.again(arrives=False).endswith(NOTHING))

    def test_where_the_microphone_alone_is_still_missing_the_same_is_asked(self):
        self.denied()
        self.recorder("recording")
        self.recorder_says["capture"]["allowed"] = {"microphone": "denied"}
        self.recorder_writes()
        self.deliver(int(self.clock.now), picture=False)
        self.again(None, None, arrives=False)
        self.assertEqual(self.asked, [WINDOWS, banners.QUESTION])

    def test_who_denies_it_again_is_asked_nothing_and_it_stays_open(self):
        self.denied()
        self.allows = False
        said = self.again(arrives=False)
        self.assertEqual(self.asked, [])
        for of_it in ("rivate windows", "banners", FIRST):
            self.assertNotIn(of_it, said)
        self.allows = True
        self.again(None, None, None)
        self.assertEqual(self.asked, [WINDOWS, banners.QUESTION, LOOK])

    def test_whoever_wants_another_job_recorded_is_asked_nothing_for_this_one(self):
        self.denied()
        self.recorder("recording")
        self.again(arrives=False, job="Globex")
        self.assertEqual(self.asked, [])

    def test_a_recorder_in_a_terminal_is_not_asked_about_for_its_windows(self):
        """It has the terminal's permissions. The banners it holds back like any other."""
        self.denied()
        self.starts.entries.discard("client")
        self.recorder("recording")
        self.deliver(int(self.clock.now), picture=False)
        said = self.again(None, arrives=False)
        self.assertEqual(self.asked, [banners.QUESTION])
        self.assertNotIn(NOTHING, said, "there was something")

    def test_a_first_recording_that_arrives_while_the_person_still_answers_is_shown(self):
        self.denied()
        self.again(lambda: self.clock.sleep(40), None, None)
        self.assertEqual(self.asked, [WINDOWS, banners.QUESTION, LOOK])

    def test_where_the_recorder_had_not_started_the_setup_that_starts_it_asks_the_same(self):
        self.does_not_start()
        said = self.again(None, None, None, None)
        self.assertEqual(self.asked, [STARTS, WINDOWS, banners.QUESTION, LOOK])
        self.assertInOrder(said, [RECORDS, WINDOWS, banners.QUESTION, "The icon.", FIRST, LATER])


class OnAnotherSystem(AfterIt):
    """macOS alone has questions about browsers and banners. The first recording is everybody's."""

    def test_a_desktop_that_was_refused_is_asked_again_and_the_first_recording_is_shown(self):
        self.gate, self.allows = "consent_needed", False
        self.assertIn("is not recording now", self.first(""))
        self.allows = True
        said = self.again("", None)
        self.assertEqual(self.asked, [DIALOG, LOOK])
        self.assertInOrder(said, [
            "The recorder runs, but the desktop has not been allowed to share the screen. The "
            "desktop has to be asked before", DIALOG,
            "The stand-in for the system allows the recording.", RECORDS, FIRST, LOOK, LATER,
            STATUS])
        self.assertNotIn(NOTHING, said)
        self.assertTrue(self.again(arrives=False).endswith(NOTHING))

    def test_where_nobody_can_be_asked_the_desktop_is_not_asked_again(self):
        self.gate, self.allows = "consent_needed", False
        self.first("")
        said = self.again(arrives=False, yes=True)
        self.assertIn("Allow it with: jobos client allow", said)
        self.assertEqual((self.allowed, self.person.questions), (["consent_needed"], []))

    def test_a_desktop_that_does_not_answer_has_no_question(self):
        self.first(wait=False)
        self.recorder("consent_needed")
        self.recorder_says["capture"] |= {"portal": "error", "consent": "granted",
                                          "error": "Did not receive a reply."}
        self.recorder_writes()
        said = self.again(arrives=False)
        self.assertIn("does not answer. It goes on asking by itself.", said)
        self.assertEqual((self.allowed, self.asked), ([], []))

    def starts_late(self, system):
        self.system = system
        self.does_not_start()
        said = self.again(None, None)
        self.assertEqual(self.asked, [STARTS, LOOK])
        self.assertInOrder(said, [RECORDS, "The icon.", FIRST, LATER])
        self.recorder_ends()
        self.again(None, arrives=False)
        self.assertEqual(self.asked, [STARTS], "they have seen it")

    def test_where_the_recorder_had_not_started_the_setup_that_starts_it_shows_the_first(self):
        self.starts_late("linux")

    def test_the_same_on_windows(self):
        self.starts_late("win32")

    def test_whoever_has_seen_one_is_not_asked_again_once_their_recordings_are_gone(self):
        """As those are that are kept for a week, after an absence of two."""
        self.clock.after(30, lambda: self.deliver(test_setup_first_look.START, picture=False))
        self.assertIn(LOOK, self.first(None))
        self.recorder_ends()
        with mock.patch.object(setup.Store, "segments", lambda *_, **__: []):
            self.assertNotIn(FIRST, self.again(None, arrives=False))

    def test_recordings_of_another_computer_are_not_the_first_of_this_one(self):
        self.does_not_start()
        store = self.records()
        other, _ = store.pair(store.invite("acme-ltd"), "tower", "linux")
        self.deliver(int(self.clock.now), client=other.id, picture=False)
        self.again(None, None)
        self.assertEqual(self.asked, [STARTS, LOOK])

    def test_a_recorder_that_records_already_is_not_waited_for(self):
        self.first(wait=False)
        said = self.again(arrives=False)
        self.assertTrue(said.endswith(NOTHING), said)
        self.assertNotIn(LATER, said)

    def test_a_computer_that_has_recordings_has_no_first_one_to_wait_for(self):
        """Nobody has noted that one was shown, as where the person ended the wait for it."""
        self.first(wait=False)
        self.deliver(int(self.clock.now), picture=False)
        self.recorder_ends()
        said = self.again(None, arrives=False)
        self.assertIn(RECORDS, said)
        self.assertNotIn(LATER, said)

    def test_a_server_that_has_ended_is_named_and_ends_the_wait(self):
        self.does_not_start()

        def ends():
            self.served = False

        self.clock.after(310, ends)     # the second setup begins after 300 and finds it there
        said = self.again(None, arrives=False)
        self.assertInOrder(said, [FIRST, f"The JobOS server does not answer at {self.url} any more",
                                  "`jobos server autostart on` starts it again"])

    def paired_with(self, server):
        """The next setup of a computer whose server is another one. It starts the recorder."""
        pairing.save(self.dirs, pairing.Pairing(
            server=server, client="c_0123456789ab", token="a token",
            job={"slug": "acme-ltd", "name": "Acme Ltd"}))
        self.recorder_ends()
        self.assertIn(RECORDS, said := self.again(None, arrives=False))
        self.assertNotIn(FIRST, said)

    def test_with_the_server_of_another_account_no_records_are_made_here(self):
        self.paired_with("http://127.0.0.1:1")
        self.assertFalse(server_run.store_path(self.dirs).exists())

    def test_what_another_computer_keeps_is_not_looked_for_in_the_records_of_this_one(self):
        self.add_jobs(("acme-ltd", "Acme Ltd"))
        self.paired_with("http://192.0.2.10:8760")


if __name__ == "__main__":
    unittest.main()
