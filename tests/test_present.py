"""A question about the last minutes, as the server answers it (`jobos.server.present`): what it has
the recorder of its own computer do, what it waits for and for how long, and what it says of the
others.
"""

import threading
import unittest
from unittest import mock

from jobos import files, ring
from jobos.client import leave_out, pairing
from jobos.client.recorder import supervisor
from jobos.server import present, text_engines, text_pass
from jobos.server.present import PICTURE, WORDS
from tests.care_records_case import P, T0, WAIT, Doing, content
from tests.present_case import SAYS, Case
from tests.text_pass_case import settings


class ThePicture(Case):
    def test_the_film_is_closed_and_it_is_waited_for_until_it_is_there(self):
        self.deliver(self.studio, T0 - P, T0)
        told = self.asks()
        self.assertEqual(told["computers"], [
            {"client": self.studio.id, "up_to": T0 + 100, "why": None}])
        self.assertAlmostEqual(self.waited, 2.25, msg="two seconds after the look that closed it")
        self.assertAlmostEqual(told["now"], T0 + 102.25, msg="the moment of the answer")
        self.assertEqual(self.requests, [{"id": mock.ANY, "at": T0 + 100, "for": "question"}])
        self.assertEqual(set(self.ending.waits), {present.LOOK})

    def test_nothing_is_read_for_it(self):
        self.asks()
        self.assertEqual((self.started, self.reading._waited), ([], {}))

    def test_a_film_that_does_not_come_is_waited_for_no_longer_than_was_asked(self):
        """As with a recorder that does not know the request, or on a still screen in Wayland."""
        self.deliver(self.studio, T0 - P, T0)
        self.obeys = False
        for wait in (30, 7.1, 0):
            with self.subTest(wait=wait):
                self.assertEqual(self.own(wait=wait), (0, "late"))
                self.assertAlmostEqual(self.waited, wait)

    def test_where_nothing_has_ever_come_there_is_no_moment(self):
        self.obeys = False
        self.assertEqual(self.own(wait=1), (None, "late"))

    def test_without_a_wait_it_is_asked_for_all_the_same(self):
        self.assertEqual(self.own(wait=0), (None, "late"))
        self.moves(3)
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(self.own(wait=0), (100, None))

    def test_what_has_arrived_before_the_question_does_not_answer_it(self):
        self.deliver(self.studio, T0 + 50, T0 + 99)
        self.obeys = False
        self.assertEqual(self.own(wait=1), (99, "late"))

    def test_the_film_of_a_period_that_has_just_begun_has_its_twenty_seconds(self):
        self.now, self.film = T0 + P + 3.0, T0 + P + 0.5
        self.assertEqual(self.own(), (P + 20, None))
        self.assertAlmostEqual(self.waited, 19.75, delta=0.3)

    def test_the_end_of_the_period_answers_where_it_is_near(self):
        self.now = T0 + P - 11.0
        self.assertEqual(self.own(), (P, None))
        self.assertAlmostEqual(self.waited, 13, delta=0.3)
        self.assertEqual(self.requests, [])

    def test_a_clock_that_is_set_back_meanwhile_makes_no_longer_wait(self):
        """The recorder drops the request then, and nobody says a moment that is still to come."""
        self.deliver(self.studio, T0 - P, T0)
        self.steps.append(lambda: (self.steps.clear(), setattr(self, "now", self.now - 90)))
        self.assertEqual(self.own(), (0, "late"))
        self.assertAlmostEqual(self.waited, 30)
        self.now = T0 - 50.0
        self.assertEqual(self.own(wait=0), (-50, "late"))

    def test_the_server_that_ends_meanwhile_answers_at_once_and_asks_the_records_nothing(self):
        def end():
            self.ending.over = True
            self.store.close()

        self.deliver(self.studio, T0 - P, T0)
        self.steps.append(end)
        self.assertEqual(self.own(), (0, "late"))
        self.assertEqual(self.waited, present.LOOK)


class OneRequestAMinute(Case):
    def test_a_second_question_waits_for_what_the_first_has_asked_for(self):
        self.assertEqual(self.own(), (100, None))
        self.moves(20)
        self.assertEqual(self.own(), (100, None))
        self.assertEqual((self.waited, len(self.requests)), (0, 1))
        self.moves(60 - 22.25 - 0.5)
        self.assertEqual(self.own(), (100, None), "just within the minute")
        self.moves(0.5)
        self.assertEqual(self.own(), (160, None))
        self.assertEqual(len(self.requests), 2)

    def test_also_while_the_first_still_waits(self):
        self.takes = 10
        self.assertEqual(self.own(wait=4), (None, "late"))
        self.assertEqual(self.own(), (100, None))
        self.assertAlmostEqual(self.waited, 6.25)
        self.assertEqual(len(self.requests), 1)

    def test_two_at_the_same_moment_make_one(self):
        """The one begins to write the request, and the other comes meanwhile."""
        asked, there, go = [], threading.Event(), threading.Event()

        def ask(*given):
            asked.append(given)
            there.set()
            self.assertTrue(go.wait(WAIT))

        with mock.patch.object(supervisor, "ask_for_the_film", ask):
            first = Doing(self.present.told, "acme", PICTURE, 0)
            self.assertTrue(there.wait(WAIT))
            second = Doing(self.present.told, "acme", WORDS, 0)
            self.assertTrue(second.waits())
            go.set()
            self.assertTrue(first.ended() and second.ended())
        self.assertEqual(asked, [(self.state, T0 + 100, supervisor.QUESTION)])
        self.assertEqual((first.error, second.error), (None, None))

    def test_another_pairing_of_this_computer_is_asked_for_by_itself(self):
        self.own()
        self.store.revoke(self.studio.id)
        self.studio = self.paired("studio")
        self.pairs("studio", self.studio)
        self.moves(20)
        self.assertEqual(self.own()[1], None)
        self.assertEqual(len(self.requests), 2)

    def test_the_request_is_where_the_settings_of_the_recorder_have_it(self):
        other = self.tmp / "elsewhere"
        other.mkdir()
        files.write_json(self.dirs.config / "recorder.json", {"state_dir": str(other)})
        self.own(wait=0)
        self.assertFalse(self.asked_for.exists())
        self.assertTrue(supervisor.film_request(other).is_file())

    def test_settings_that_cannot_be_read_fail_no_answer(self):
        with mock.patch.object(leave_out, "kept_in", side_effect=PermissionError):
            self.assertEqual(self.own(wait=1), (None, "late"))

    def test_a_clock_of_the_waits_that_began_anew_keeps_no_question_waiting(self):
        """Some systems count from their start."""
        self.own()
        self.ticks.now = 5.0
        self.moves(20)
        self.own()
        self.assertEqual(len(self.requests), 2)


class NothingIsRecorded(Case):
    def test_it_says_so_at_once_and_asks_nobody(self):
        """What was recorded before that was closed with it."""
        self.deliver(self.studio, T0 - P, T0)
        self.film = None
        for word in ("locked", "dark", "opening", "consent_needed", "share_ended", "no_session",
                     "ring_away", "disk_full", "unbound"):
            with self.subTest(word):
                self.gate(word)
                self.assertEqual(self.own(), (0, word))
                self.assertEqual((self.waited, self.asked_for.exists()), (0, False))

    def test_a_pause_whosever_it_is(self):
        """The recorder makes one for a deletion as well."""
        for pause in (pairing.pause, lambda flag: pairing.pause_for(self.dirs, "a deletion")):
            pause(pairing.paused_flag(self.dirs))
            self.assertEqual(self.own(), (None, "paused"))
            files.remove(pairing.paused_flag(self.dirs))
        self.assertEqual(self.own(), (100, None))

    def test_a_recorder_that_does_not_run(self):
        stopped = {"video": {"state": "stopped"}, "audio": {"state": "stopped"}}
        for status, runs in ((SAYS, False), (stopped, None), ({}, None), (None, True)):
            with self.subTest(status=status, runs=runs):
                self.runs = runs
                files.write_json(self.data / "ring" / "status.json", status)
                self.assertEqual(self.own(), (None, "stopped"))
                self.assertFalse(self.asked_for.exists())

    def test_one_that_is_paused_or_ended_meanwhile_is_waited_for_no_longer(self):
        for change, why in ((lambda: self.gate("locked"), "locked"),
                            (lambda: setattr(self, "runs", False), "stopped"),
                            (lambda: pairing.pause(pairing.paused_flag(self.dirs)), "paused")):
            with self.subTest(why):
                self.film = self.now
                self.moves(60)
                self.takes, self.steps = 20, [change]
                self.assertEqual(self.own()[1], why)
                self.assertEqual(self.waited, present.LOOK)
                self.steps, self.runs = [], True
                self.records(**SAYS)
                files.remove(pairing.paused_flag(self.dirs))
                self.moves(60)

    def test_a_status_that_cannot_be_read_at_the_moment_ends_no_wait(self):
        """As on Windows, while the recorder writes it."""
        real = files.read_json

        def read(path, *more, **named):
            if getattr(path, "name", "") == "status.json" and self.waits_now:
                raise PermissionError(13, "in use")
            return real(path, *more, **named)

        self.waits_now = False
        self.steps.append(lambda: setattr(self, "waits_now", True))
        with mock.patch.object(files, "read_json", read):
            self.assertEqual(self.own(), (100, None))


class TheWords(Case):
    def test_it_waits_for_the_first_go_and_has_it_made_without_a_rest(self):
        self.reader_works(3)
        self.assertEqual(self.own(WORDS), (100, None))
        self.assertAlmostEqual(self.waited, 2.25 + 3.25, delta=0.5)
        self.assertEqual(self.reading._waited, {}, "nobody waits any more")

    def test_one_that_takes_too_long_is_on_its_way(self):
        name = self.recorded(-1)
        self.reader_works(1)
        self.moves(30)
        self.assertTrue(self.read(name))
        self.steps.clear()
        self.reader_works(100)
        self.assertEqual(self.own(WORDS), (-1, "late"))
        self.assertAlmostEqual(self.waited, 30)
        self.assertEqual(self.reading._waited, {})

    def test_the_period_before_is_waited_for_as_well(self):
        """Somebody asks in the first seconds of a period, when the one before is not read yet."""
        self.now, self.film = T0 + P + 3.0, T0 + P + 0.5
        self.sending.append((self.now + 1, T0, T0 + P))
        self.reader_works(2)
        self.assertEqual(self.own(WORDS), (P + 20, None))
        self.assertEqual([name for name, _go in self.begun()],
                         ["v-20260314T101500.mkv", "v-20260314T102000.mkv"])
        self.assertLess(self.waited, 26)

    def test_where_that_one_is_missing_the_words_are_there_up_to_its_beginning(self):
        self.recorded(-1)
        self.reader_works(1)
        self.moves(30)
        self.steps.clear()
        self.now, self.film = T0 + P + 3.0, T0 + P + 0.5
        self.deliver(self.studio, T0, T0 + P)
        self.deliver(self.studio, T0 + P, T0 + P + 3)
        newest = self.texts.due(1, 7)
        self.texts.write(newest, "hooked 1.0", size=[1, 1], chosen=[[0, 0, 1000, 1]],
                         read=[[0, []]])
        self.obeys = False
        self.assertEqual(self.own(WORDS, wait=1), (-1, P + 3, "late"))
        self.assertEqual(self.own(PICTURE, wait=0), (P + 3, None))

    def test_what_is_waited_for_has_something_of_the_time_that_was_asked_for(self):
        """Nor is what began after the question. A film that was read is none to wait for."""
        films = [{"name": str(start), "start": T0 + start, "end": T0 + start + 100, "waits": waits}
                 for start, waits in ((1, True), (0, True), (-1, False), (-400, True),
                                      (-501, False), (-599, True), (-600, True), (-5000, True))]
        self.assertEqual([one["name"] for one in self.present._unread(films, T0, T0 - 500)],
                         ["0", "-400", "-599"])

    def test_a_question_about_the_last_minute_waits_for_no_film_from_before_it(self):
        """Nor is the time up to which the words are there put back by such a film."""
        older = [self.recorded(period) for period in (-3, -2, -1)]
        self.reader_works(3)
        self.assertEqual(self.own(WORDS, since=T0 + 40.0), (100, None))
        self.assertIsNotNone(self.read("v-20260314T101500.mkv"))
        self.assertEqual([self.read(name) for name in older[:2]], [None, None])
        self.assertLess(self.waited, 17, "the one that was begun before it came, and its own")

    def test_a_film_that_reaches_into_the_time_that_was_asked_for_is_waited_for(self):
        before, reaches, _ = [self.recorded(period) for period in (-3, -2, -1)]
        self.reader_works(1)
        self.assertEqual(self.own(WORDS, since=T0 - P - 10.0), (100, None))
        self.assertIsNotNone(self.read(reaches))
        self.assertIsNone(self.read(before))

    def test_no_question_puts_what_is_older_than_a_quarter_of_an_hour_before_the_rest(self):
        """A film that began before that and reaches into it is waited for. A tool from before does
        not say from when on it asks, and has the quarter of an hour."""
        before, reaches, *_ = [self.recorded(period) for period in (-4, -3, -2, -1)]
        self.reader_works(1)
        for since in (None, 0, T0 + 100 - 5000.0):
            with self.subTest(since=since):
                self.assertEqual(self.present._from(since), T0 + 100 - 900)
        self.assertEqual(self.present._from(T0 + 40.0), T0 + 40)
        self.assertEqual(self.own(WORDS), (100, None))
        self.assertIsNotNone(self.read(reaches))
        self.assertIsNone(self.read(before))

    def test_a_film_that_was_closed_after_the_question_is_not_waited_for(self):
        def another():
            if self.now >= T0 + 105 and not self.sending:
                self.steps.remove(another)
                self.deliver(self.studio, T0 + 101, T0 + 105)

        self.steps.append(another)
        self.reader_works(6)
        self.assertEqual(self.own(WORDS)[1], None)
        self.assertEqual([name for name, _go in self.begun()][0], "v-20260314T101500.mkv")

    def test_words_that_nobody_reads_are_not_waited_for(self):
        """The answer about them says why. The picture is to be had all the same."""
        nothing = (None, "Nothing is installed.")
        for options, chosen in (({"engine": "off"}, None), ({}, nothing),
                                ({"skip_jobs": ["acme"]}, None),
                                ({"skip_computers": ["studio"]}, None)):
            with self.subTest(options=options, chosen=chosen):
                self.present._settings = settings() | {"screen_text": {"engine": "hooked",
                                                                       **options}}
                real = text_engines.choose
                with mock.patch.object(text_engines, "choose",
                                       lambda given: chosen or real(given)):
                    self.assertEqual(self.own(WORDS), (None, "unread"))
                    self.assertEqual((self.waited, self.asked_for.exists()), (0, False))
                    self.assertIsNone(self.own(PICTURE)[1])
                self.moves(60)

    def test_nor_are_they_once_the_reading_has_failed(self):
        def fails():
            if self.now >= T0 + 105:
                self.texts.note_state("hooked 1.0", "It is broken.")

        self.steps.append(fails)
        self.assertEqual(self.own(WORDS), (None, "unread"))
        self.assertLess(self.waited, 6)
        self.assertEqual(self.reading._waited, {})


FIVE = [[at, at, at + 20000, 1] for at in range(0, 100000, 20000)]
"""The pictures of a film of 100 seconds that wait for the first go, as the records have them."""


class WordsInPart(Case):
    """The first go at a film reads its newest picture before the others, and an answer has the
    words of every picture that is read. So where the wait ends within that go, the answer goes
    further than the moment up to which nothing is missing."""

    def reads(self, name, pictures, client=None):
        """What became of pictures of this film, which has five: by their seconds in it, `[]` for one
        that is read."""
        begun = self.texts.due(1, 7, before=[((client or self.studio).id, name)])
        self.assertEqual(begun["name"], name)
        self.texts.write(begun, "hooked 1.0", size=[1, 1], chosen=FIVE,
                         read=[[1000 * at, what] for at, what in pictures.items()])

    def is_read(self, name):
        self.reads(name, {at: [] for at in range(0, 100, 20)})

    def test_it_says_how_far_what_is_read_goes_beside_what_has_no_gap(self):
        self.is_read(self.deliver(self.studio, T0 - P, T0 - 1))
        film = self.deliver(self.studio, T0, T0 + 100)
        for read, said in (((), (-1, "late")), ((80,), (-1, 100, "late")),
                           ((0, 20), (-1, 100, "late")), ((40, 60), (100, None))):
            with self.subTest(read=read):
                self.reads(film, dict.fromkeys(read, []))
                self.assertEqual(self.own(WORDS, wait=0), said)
                self.assertEqual(self.own(PICTURE, wait=0), (100, None))

    def test_the_wait_is_as_long_as_ever(self):
        """A picture takes eight seconds here, so three of the five are read after half a minute."""
        begun = {}

        def step():
            self.reading.look()
            child = self.reading.child
            if child is not None:
                since = begun.setdefault(id(child), self.now)
                read = text_pass.first_go(FIVE)[:int((self.now - since) // 8)]
                child.reads(*((at, "meadow") for at, *_ in read), chosen=FIVE)

        self.steps.append(step)
        self.assertEqual(self.own(WORDS), (None, 100, "late"))
        self.assertAlmostEqual(self.waited, 30)
        self.assertEqual(self.read("v-20260314T101500.mkv"), {
            0: "meadow", 20000: "meadow", 40000: "waiting", 60000: "waiting", 80000: "meadow"})

    def test_of_two_films_the_newer_one_counts_of_which_the_newest_picture_is_read(self):
        older, newer = (self.deliver(self.studio, *ends)
                        for ends in ((T0 - P, T0 - 1), (T0, T0 + 100)))
        for name, read, said in ((older, (), (None, "late")), (older, (80,), (None, -1, "late")),
                                 (newer, (0, 20), (None, -1, "late")),
                                 (newer, (80,), (None, 100, "late")),
                                 (older, (0, 20, 40, 60), (-1, 100, "late")),
                                 (newer, (40, 60), (100, None))):
            with self.subTest(name=name, read=read):
                self.reads(name, dict.fromkeys(read, []))
                self.assertEqual(self.own(WORDS, wait=0), said)

    def test_where_the_newest_picture_is_not_read_the_others_do_not_count(self):
        """One that takes too long is left to the second go, and one can fail."""
        self.is_read(self.deliver(self.studio, T0 - P, T0 - 1))
        film = self.deliver(self.studio, T0, T0 + 100)
        for newest in (1, 2, None):
            with self.subTest(newest=newest):
                self.reads(film, {0: [], 20: [], 80: newest})
                self.assertEqual(self.own(WORDS, wait=0), (-1, "late"))

    def test_a_film_from_before_the_time_that_was_asked_for_leaves_no_gap(self):
        self.reads(self.deliver(self.studio, T0 - P, T0 - 1), {80: []})
        self.is_read(self.deliver(self.studio, T0, T0 + 100))
        self.assertEqual(self.own(WORDS, wait=0, since=T0 + 40.0), (100, None))
        self.assertEqual(self.own(WORDS, wait=0), (None, 100, "late"))

    def test_of_another_computer_it_says_so_too(self):
        """The clock of this one is ahead, and nothing is read of a time that is still to come."""
        laptop = self.paired("laptop")
        self.reads(self.deliver(laptop, T0, T0 + 105), {80: []}, laptop)
        [said] = [one for one in self.asks(WORDS, wait=0)["computers"] if one["client"] == laptop.id]
        self.assertEqual(said, {"client": laptop.id, "up_to": None, "in_part_to": T0 + 100,
                                "why": "elsewhere"})

    def test_a_server_that_ends_meanwhile_asks_the_records_nothing_for_it(self):
        def end():
            self.ending.over = True
            self.store.close()

        self.reads(self.deliver(self.studio, T0 - P, T0 - 1), {80: []})
        self.steps.append(end)
        self.assertEqual(self.own(WORDS), (None, "late"))


class ADeletion(Case):
    def arrives(self, start, ended):
        """What a person had deleted is not taken any more."""
        name = ring.segment_name("v", start)
        status, answer = self.request(self.studio, name, content(name), ended)
        self.assertEqual((status, answer["deleted"]), (200, True))
        self.turned_away = True

    def test_of_the_last_minutes_leaves_the_question_without_them(self):
        def delete():
            self.steps.clear()
            self.delete(T0, T0 + 200)

        self.deliver(self.studio, T0 - P, T0 - 1)
        self.deliver(self.studio, T0 + 10, T0 + 20)
        self.takes, self.steps = 5, [delete]
        self.assertEqual(self.own(), (-1, "late"))
        self.assertTrue(self.turned_away)
        self.assertAlmostEqual(self.waited, 30)


class TheOthers(Case):
    def test_another_computer_is_asked_for_nothing_and_has_what_has_arrived(self):
        laptop, tablet = self.paired("laptop"), self.paired("tablet")
        self.deliver(laptop, T0 - P, T0 - 10)
        said = {one.pop("client"): one for one in self.asks()["computers"]}
        self.assertEqual(said, {self.studio.id: {"up_to": T0 + 100, "why": None},
                                laptop.id: {"up_to": T0 - 10, "why": "elsewhere"},
                                tablet.id: {"up_to": None, "why": "elsewhere"}})

    def test_those_of_other_jobs_and_those_whose_pairing_has_ended_are_not_named(self):
        self.store.add_job("globex", "Globex")
        other = self.paired("other", job="globex")
        for end, name in ((self.store.revoke, "first"), (self.store.leave, "second")):
            end(self.paired(name).id)
        self.assertEqual([one["client"] for one in self.asks()["computers"]], [self.studio.id])
        self.assertEqual([one["client"] for one in self.asks(job="globex")["computers"]],
                         [other.id])

    def test_a_question_about_some_of_them_is_about_no_other(self):
        """Where the server's own is none of these, its recorder is left alone."""
        laptop = self.paired("laptop")
        for clients, named in (([laptop.id], [laptop.id]), ([], []), (["c_gone"], [])):
            told = self.present.told("acme", PICTURE, 30, clients)
            self.assertEqual([one["client"] for one in told["computers"]], named)
        self.assertEqual((self.ending.waits, self.asked_for.exists()), ([], False))
        told = self.present.told("acme", PICTURE, 30, [self.studio.id, "c_gone"])
        self.assertEqual(told["computers"], [
            {"client": self.studio.id, "up_to": T0 + 100, "why": None}])

    def test_a_job_that_is_recorded_elsewhere_alone_has_no_wait(self):
        self.store.add_job("globex", "Globex")
        other = self.paired("other", job="globex")
        self.assertEqual(self.asks(job="globex")["computers"], [
            {"client": other.id, "up_to": None, "why": "elsewhere"}])
        self.assertEqual((self.waited, self.asked_for.exists()), (0, False))

    def test_a_home_that_records_for_another_server_or_for_nobody(self):
        """The computer can have had a pairing here, which still counts until it is ended."""
        files.write_json(pairing.settings_file(self.dirs), {
            "server": "http://192.0.2.7:8760", "client": self.studio.id, "token": "x" * 40,
            "job": {"slug": "acme"}})
        self.assertEqual(self.own(), (None, "elsewhere"))
        files.remove(pairing.settings_file(self.dirs))
        self.assertEqual(self.own(), (None, "elsewhere"))
        with mock.patch.object(pairing, "load", side_effect=PermissionError):
            self.assertEqual(self.own(), (None, "elsewhere"))
        self.assertFalse(self.asked_for.exists())


class ThePage(Case):
    """A person has sent a question to the agent there."""

    def test_the_film_is_closed_and_nobody_waits(self):
        self.present.ask("acme")
        self.assertEqual(self.ending.waits, [])
        self.assertTrue(self.asked_for.is_file())
        self.moves(8)
        self.assertEqual(self.own(), (100, None), "the question's own film, when the agent looks")
        self.assertEqual((self.waited, len(self.requests)), (0, 1))

    def test_nothing_is_asked_for_where_nothing_is_recorded_or_somewhere_else(self):
        self.store.add_job("globex", "Globex")
        self.present.ask("globex")
        self.gate("locked")
        self.present.ask("acme")
        self.assertFalse(self.asked_for.exists())

    def test_words_that_nobody_reads_keep_nobody_from_the_picture(self):
        self.present._settings = settings("off")
        self.present.ask("acme")
        self.assertTrue(self.asked_for.is_file())


if __name__ == "__main__":
    unittest.main()
