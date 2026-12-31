"""The two passes of the server on a computer whose battery is low (`jobos.server.battery`): neither
begins anything that can wait, a question about the last minutes is answered all the same, and what
waits says why. The hearing of a call goes by the same battery (`tests.test_live`)."""

from __future__ import annotations

import threading
import time
import unittest
from unittest import mock

from jobos.server import battery, engines, live, meetings, run, said_search, text_engines
from jobos.server import text_pass, text_search, transcribe
from jobos.server.present import WORDS
from tests import present_case
from tests.test_fast_words_held import OwnHome
from tests.test_server_transcribe import MakerCase, needs_tools
from tests.text_pass_case import Reading, Said, settings

IN_FIVE = ((0, 0, 10000, 1), (10000, 10000, 20000, 1), (20000, 20000, 30000, 2))


class Screens(Reading):
    """The words on the screens."""

    def setUp(self):
        self.is_low = True
        self.asked = 0
        super().setUp()
        self.said = Said(self)
        self.name = self.recorded()

    def server(self, engine="hooked", **options):
        made = text_pass.Pass(self.store, self.archive, self.state, settings(engine, **options),
                              self.ticks, low=self.low)
        made.begin()
        return made

    def low(self):
        self.asked += 1
        return self.is_low

    def sentence(self):
        state = self.texts.state()
        return state and state["sentence"]

    def enough(self) -> bool:
        return (self.work / text_pass.ENOUGH).exists()

    def waits_for(self, *names):
        self.reading.wait_for(self, {(self.studio.id, name) for name in names})

    def test_nothing_is_begun_before_the_battery_has_enough(self):
        self.looks(30)
        self.assertEqual((self.started, self.sentence()), ([], battery.WAITS))
        self.is_low = False
        self.looks(10)
        self.assertEqual(self.begun(), [(self.name, 1)])

    def test_it_waits_too_while_nobody_is_there(self):
        self.reading.nobody = lambda: True
        self.looks(30)
        self.assertEqual((self.started, self.sentence()), ([], battery.WAITS))

    def test_the_records_and_the_log_say_it_until_the_first_words(self):
        self.looks(30)
        self.is_low = False
        self.looks(10)
        self.assertEqual(self.sentence(), battery.WAITS)
        self.child.reads((0, "read"))
        self.looks()
        self.assertIsNone(self.sentence())
        self.assertEqual(self.said.of("the words on the screens"), [
            f"WARNING the words on the screens are not read: {battery.WAITS}",
            "INFO the words on the screens are read again, with hooked 1.0"])

    def test_a_person_an_agent_and_a_search_are_told_it(self):
        self.looks()
        given, own = settings(), text_engines.clock.by_zone("", None)
        said = text_engines.standing(given, self.texts.state(), own)
        self.assertRegex(said, r"\AThe words on the screen are not read since [-0-9]+ [:0-9]+: ")
        self.assertTrue(said.endswith(battery.WAITS), said)
        self.assertEqual(text_search.reading(self.store, "acme", given)["sentence"], battery.WAITS)

    def test_the_process_that_runs_ends_after_its_picture(self):
        self.is_low = False
        self.looks()
        self.child.stage("picture", 0)
        self.looks()
        self.assertFalse(self.enough())
        self.is_low = True
        self.looks()
        self.assertTrue(self.enough())
        self.assertIsNone(self.child.returncode, "the picture is finished")
        self.child.reads((0, "read"), chosen=IN_FIVE)
        self.child.is_done()
        self.looks(30)
        self.assertEqual((len(self.started), self.sentence()), (1, battery.WAITS))
        self.is_low = False
        self.looks(10)
        self.assertEqual(self.child.task["chosen"], [[10000, 10000, 20000]], "it goes on there")

    def test_what_somebody_waits_for_is_read_at_once(self):
        self.recorded(1)
        self.looks(3)
        self.waits_for(self.name)
        self.looks()
        self.assertEqual(self.begun(), [(self.name, 1)])
        self.looks(3)
        self.assertFalse(self.enough())
        self.waits_for()
        self.looks()
        self.assertTrue(self.enough(), "nobody waits for the rest of it")
        self.child.reads((0, "read"), chosen=IN_FIVE)
        self.child.is_done()
        self.looks(30)
        self.assertEqual((len(self.started), self.sentence()), (1, battery.WAITS))

    def test_whoever_waits_for_one_that_is_read_already_changes_nothing(self):
        """They have what the first go has read, and the second one can wait."""
        self.waits_for(self.name)
        self.looks()
        self.child.reads((0, "read"), chosen=((0, 0, 10000, 1), (10000, 10000, 20000, 2)))
        self.child.is_done()
        self.looks(30)
        self.assertEqual(self.begun(), [(self.name, 1)])

    def test_a_question_does_not_have_a_broken_reading_tried_before_its_time(self):
        """It goes before the battery and before nothing else."""
        self.is_low = False
        self.looks()
        self.child.is_done(broken="It is broken.")
        self.waits_for(self.name)
        self.looks(100)
        self.assertEqual(len(self.started), 1)

    def test_the_battery_is_asked_only_where_a_recording_waits(self):
        self.reading = self.server("off")
        self.looks(20)
        with self.store.transaction() as db:
            db.execute("DELETE FROM segments")
        self.reading = self.server()
        self.looks(20)
        self.assertEqual(self.asked, 0)

    def test_once_nothing_waits_any_more_nothing_is_said_to_wait(self):
        """As where the recording was deleted meanwhile. The server can be another one by then."""
        self.looks()
        self.assertEqual(self.sentence(), battery.WAITS)
        with self.store.transaction() as db:
            db.execute("DELETE FROM segments")
        self.reading = self.server()
        self.looks()
        self.assertEqual(self.texts.state()["engine"], "hooked 1.0")
        self.assertIsNone(self.sentence())

    def test_a_reason_of_another_kind_stays_where_nothing_waits(self):
        self.texts.note_state("hooked 1.0", "It is broken.")
        with self.store.transaction() as db:
            db.execute("DELETE FROM segments")
        self.looks()
        self.assertEqual(self.sentence(), "It is broken.")

    def test_a_server_that_nobody_tells_of_a_battery_reads_on(self):
        self.reading = super().server()
        self.looks()
        self.assertEqual(self.begun(), [(self.name, 1)])


class AQuestion(present_case.Case):
    """About the last minutes, while the words of everything else wait for the power."""

    def setUp(self):
        super().setUp()
        self.reading.low = lambda: True

    def test_it_is_answered_with_the_words(self):
        self.recorded(-1)
        self.reading.look()
        self.assertEqual(self.texts.state()["sentence"], battery.WAITS)
        self.reader_works(1)
        self.assertEqual(self.own(WORDS), (100, None))
        self.assertIsNotNone(self.read("v-20260314T101500.mkv"))

    def test_another_reason_is_said_as_ever(self):
        self.texts.note_state("hooked 1.0", "It is broken.")
        self.assertEqual(self.own(WORDS), (None, "unread"))


@needs_tools
class Calls(MakerCase):
    """What is said in calls."""

    def setUp(self):
        super().setUp()
        self.said = Said(self)
        self.low = True
        self.maker.low = lambda: self.low

    def given(self, identifier: str) -> dict:
        return meetings.given(self.store, self.store.meeting("acme", identifier))

    def test_a_recording_waits_until_the_battery_has_enough(self):
        identifier = self.meeting()
        for _ in range(3):
            self.maker.tend()
        self.assertIsNone(self.maker.child)
        given = self.given(identifier)
        self.assertEqual((given["transcript"], given["reason"]), ("waiting", battery.WAITS))
        self.low = False
        self.maker.tend()
        self.assertIsNotNone(self.maker.child, "at once")
        self.assertIsNone(self.store.heard.held())
        self.until(lambda: self.state_of(identifier) == "ready")

    def test_the_log_says_it_once_and_the_commands_and_the_search_say_it(self):
        self.meeting()
        for _ in range(3):
            self.maker.tend()
        said = f"hat is said in calls is not written down now: {battery.WAITS}"
        self.assertEqual(self.said.of("not written down"), [f"WARNING w{said}"])
        self.assertEqual(engines.standing(self.settings, held=self.store.heard.held()),
                         f"W{said}")
        found = said_search.search(self.store, self.archive.root, "acme", self.settings, "morning")
        self.assertEqual(found["missing"]["sentence"], battery.WAITS)

    def test_it_is_not_said_where_no_recording_waits(self):
        asked = []
        self.maker.low = lambda: asked.append(1) or True
        self.maker.tend()
        self.assertEqual((asked, self.store.heard.held()), ([], None))
        self.meeting()
        self.maker.tend()
        self.assertEqual(self.store.heard.held(), battery.WAITS)
        self.store.set_meetings("acme", self.laptop.id, 0, [])
        self.maker.tend()
        self.assertIsNone(self.store.heard.held())

    def test_the_child_that_runs_is_left_to_its_end(self):
        """What it has done would be done once more later, and take more of the battery in all."""
        identifier = self.meeting(periods=1)
        self.low = False
        self.maker.tend()
        child = self.maker.child
        self.low = True
        self.maker.tend()
        self.assertIs(self.maker.child or child, child)
        self.until(lambda: self.state_of(identifier) == "ready")

    def test_it_takes_nothing_of_the_memory_while_it_waits(self):
        self.meeting()
        with mock.patch.object(self.maker.room, "takes", side_effect=AssertionError("asked")):
            self.maker.tend()


class TheServer(OwnHome):
    def test_the_passes_and_the_hearing_of_a_call_go_by_one_battery(self):
        """So the system is asked once a minute, and not once by each."""
        handed, stop = [], threading.Event()
        pass_, maker, listener = text_pass.Pass, transcribe.Maker, live.Listener

        def reading(*given, **named):
            handed.append(named["low"])
            return pass_(*given, **named)

        def making(*given):
            handed.append(given[6])
            return maker(*given)

        def hearing(*given):
            handed.append(given[4])
            return listener(*given)

        stop.set()
        self.now = time.time()
        with mock.patch.object(text_pass, "Pass", reading), \
                mock.patch.object(transcribe, "Maker", making), \
                mock.patch.object(live, "Listener", hearing), \
                mock.patch.object(battery, "left", return_value=12) as left:
            thread = threading.Thread(target=run.serve, args=(self.dirs, "127.0.0.1:0", stop))
            thread.start()
            thread.join(60)
            self.assertFalse(thread.is_alive())
            self.assertEqual([low() for low in handed], [True, True, True])
        self.assertLessEqual(left.call_count, 1)
        self.assertEqual(len({low.__self__ for low in handed}), 1)


if __name__ == "__main__":
    unittest.main()
