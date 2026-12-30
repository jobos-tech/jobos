"""Every way by which the log of the windows goes away (`jobos.server.front`): with a stretch that a
person has deleted, with a recording that is turned away after that, and with the days for which the
words on the screens are kept. And what of it stays."""

import math
import random
import sqlite3
import unittest
from itertools import pairwise
from unittest import mock

from jobos import ring
from jobos.server import deletion, retention, text_pass
from jobos.server.front import Stretch
from tests import front_case
from tests import test_protocol as protocol
from tests.care_records_case import P, T0, content
from tests.front_case import MAIL, NOTES, OUT, SHEET

S, M, N = (window[2] for window in (SHEET, MAIL, NOTES))
LATE = ring.LATE_SECONDS
DAY = 24 * 3600


def as_sent(stretch: Stretch) -> dict:
    """A stretch as a request has it."""
    return {"from": stretch.first, "to": stretch.last, "rows": [list(row) for row in stretch.rows],
            **({} if stretch.untouched is None else
               {"untouched": [list(time) for time in stretch.untouched]})}


class Case(front_case.Case):
    def recorded(self, *spans, client=None, track: str = ring.VIDEO) -> list[str]:
        """Have the server take a recording for each `(start, end)`, in seconds after `T0`. The end
        is None where the computer does not say it."""
        return [self.deliver(client or self.client, T0 + start,
                             None if ended is None else T0 + ended, track)
                for start, ended in spans]

    def comes(self, client, start: int, ended: int | None, track: str = ring.VIDEO) -> bool:
        """A recording comes late, in one request. Whether the server takes it."""
        name = ring.segment_name(track, T0 + start)
        status, answer = self.request(client, name, content(name),
                                      None if ended is None else T0 + ended)
        self.assertIs(answer["complete"], True)
        self.assertEqual("deleted" in answer, status == 200)
        return status == 201

    def readable(self, *titles: str) -> list[str]:
        """Those of the titles that can be read in one of the files of the records."""
        written = b"".join(path.read_bytes() for path in self.data.glob("server.db*"))
        return [title for title in titles if title.encode() in written]


class AStretch(Case):
    """A person has a stretch deleted, on the server or at the recorded computer."""

    def test_a_deletion_takes_the_rows_of_its_stretch_and_cuts_those_that_reach_out_of_it(self):
        """What lies outside is of recordings that stay. The one until 95 holds that second too."""
        self.take(self.log((0, SHEET)))
        self.recorded((0, 95), (96, 210), (211, 299))
        self.delete(T0 + 100, T0 + 200)
        self.assertEqual(self.kept(), [(0, 96, S), (211, 300, S)])

    def test_the_rows_go_also_where_the_server_has_no_recording_of_the_stretch(self):
        self.take(self.log((0, SHEET), (100, MAIL), (150, NOTES), (200, SHEET)))
        self.recorded((0, 89), (220, 299))
        self.assertIsNone(self.delete(T0 + 90, T0 + 220)["removed"])
        self.assertEqual(self.kept(), [(0, 90, S), (220, 300, S)])

    def test_the_windows_go_that_were_in_front_in_the_time_of_a_removed_recording(self):
        """One of which nobody said when it ended can reach ten seconds past its period. There
        another recording begins that stays."""
        for ended, after in ((250, [(251, 300, M), (300, 600, N)]),
                             (None, [(P + LATE + 1, 600, N)])):
            for track in (ring.VIDEO, ring.AUDIO):
                with self.subTest(ended=ended, track=track):
                    client = self.paired(f"computer {ended} {track}")
                    self.recorded((0, 19), (251, 299), (300, 599), client=client)
                    self.recorded((20, ended), client=client, track=track)
                    self.take(self.log((0, SHEET), (15, MAIL)),
                              self.log((300, NOTES), start=300, end=600), client=client)
                    self.delete(T0 + 100, T0 + 110, clients=[client.id])
                    self.assertEqual(self.kept(client), [(0, 15, S), (15, 20, M), *after])

    def test_a_recording_that_stays_does_not_keep_the_windows_of_one_that_goes(self):
        """The picture was paused, and the sound of the same time went on."""
        self.take(self.log((0, SHEET), (50, MAIL)))
        self.recorded((0, 99))
        self.recorded((20, 299), track=ring.AUDIO)
        self.delete(T0 + 200, T0 + 210)
        self.assertEqual(self.kept(), [(0, 20, S)])

    def test_around_a_stretch_a_window_stays_with_the_picture_and_not_with_the_sound(self):
        self.take(self.log((0, SHEET)))
        self.recorded((0, 49))
        self.recorded((0, 99), track=ring.AUDIO)
        self.delete(T0 + 200, T0 + 210)
        self.assertEqual(self.kept(), [(0, 50, S)])

    def test_the_time_around_a_stretch_is_that_of_every_recording_that_can_go_with_it(self):
        for first in range(T0, T0 + P + 1):
            for last in (first + 1, first + 200, first + P, first + 3 * P - 7):
                begins, ends = deletion.around(first, last)
                periods = [start for start in range(T0 - 2 * P, T0 + 6 * P, P)
                           if any(ring.may_hold(start + late, None, first, last)
                                  for late in (0, P - 1))]
                self.assertEqual((begins, ends), (periods[0], periods[-1] + P + LATE + 1),
                                 (first - T0, last - T0))

    def test_around_it_nothing_stays_of_which_the_server_has_no_recording(self):
        """The log can be there before its recordings. A computer that deletes a stretch removes
        them itself, whole, and names the stretch alone, so they never come. One of the period
        before can hold the first ten seconds of a period."""
        periods = [self.log((at, SHEET), start=at, end=at + P) for at in range(0, 3 * P, P)]
        for number, first in enumerate((350, 311, 310)):
            for asks in (True, False):
                with self.subTest(first=first, asks=asks):
                    client = self.paired(f"computer {number} {asks}")
                    self.take(*periods, client=client)
                    if asks:
                        self.asks(client, T0 + first, T0 + first + 5)
                    else:
                        self.delete(T0 + first, T0 + first + 5, clients=[client.id])
                    self.assertEqual(self.kept(client), [
                        *([(0, 300, S)] if first > 310 else []), (2 * P + LATE + 1, 900, S)])

    def test_only_the_computers_that_a_deletion_covers_lose_their_windows(self):
        """A computer whose recordings go does not cost another one more than the stretch itself."""
        other = self.paired("desk")
        self.store.add_job("globex", "Globex")
        elsewhere = self.paired("tablet", job="globex")
        everyone = (self.client, other, elsewhere)
        for client in everyone:
            self.take(self.log((0, SHEET)), client=client)
        self.recorded((0, 299))
        self.recorded((0, 49), (60, 99), (200, 299), client=other)
        self.delete(T0 + 100, T0 + 200, clients=[other.id])
        whole, cut = [(0, 300, S)], [(0, 50, S), (60, 100, S), (200, 300, S)]
        self.assertEqual([self.kept(client) for client in everyone], [whole, cut, whole])
        self.delete(T0 + 50, T0 + 60)
        self.assertEqual([self.kept(client) for client in everyone], [[], cut, whole])

    def test_a_computer_takes_out_what_its_own_pairing_noted(self):
        other = self.paired("desk")
        for client in (self.client, other):
            self.take(self.log((0, SHEET)), client=client)
            self.recorded((0, 99), (200, 299), client=client)
        self.asks(self.client, T0 + 100, T0 + 200)
        self.assertEqual((self.kept(), self.kept(other)),
                         ([(0, 100, S), (200, 300, S)], [(0, 300, S)]))

    def test_the_rows_go_where_the_owner_keeps_the_records_of_the_meetings(self):
        self.take(self.log((0, SHEET)))
        self.recorded((0, 299))
        self.delete(T0 + 100, T0 + 200, keep_notes=True)
        self.assertEqual(self.kept(), [])

    def test_a_deletion_that_is_only_shown_or_is_refused_takes_nothing(self):
        self.take(self.log((0, SHEET)))
        self.recorded((0, 299))
        self.plan(T0 + 100, T0 + 200)
        with self.assertRaises(deletion.DeletionError) as refused:
            self.deletions.by_owner("acme", {"from": T0 + 100, "to": T0 + 200,
                                             "within": {"from": T0 + 100, "to": T0 + 200}})
        self.assertEqual(refused.exception.code, "changed")
        self.assertEqual(self.kept(), [(0, 300, S)])

    def test_no_title_of_a_deleted_time_can_be_read_in_the_files_of_the_records(self):
        """Also where rows beside it were cut, taken out or taken anew before: SQLite moves what is
        left of a page to another one then."""
        rng = random.Random(3)
        spoken = {}

        def noted(period: int) -> None:
            rows = []
            for at in sorted(rng.sample(range(P), 8)):
                title = f"zq{len(spoken):05d}" + " word" * rng.randrange(40)
                spoken[title[:7]] = title
                rows.append((period * P + at, ("editor", "Text Editor", title)))
            self.take(self.log(*rows, start=period * P, end=(period + 1) * P))

        for period in range(60):
            self.recorded((period * P, period * P + 140), (period * P + 150, period * P + 299))
            noted(period)
        for _ in range(6):
            first = rng.randrange(59 * P)
            self.delete(T0 + first, T0 + first + rng.choice((40, 700, 2500)))
            noted(rng.randrange(60))
        self.store.settle()
        kept = {title[:7] for _, _, title in self.kept()}
        self.assertGreater(min(len(kept), len(spoken) - len(kept)), 100)
        self.assertEqual(set(self.readable(*spoken)), kept)


class Later(Case):
    """What a deletion cannot do at once is done later (`Deletions.finish`)."""

    def setUp(self):
        super().setUp()
        self.take(self.log((0, SHEET)), self.log((300, MAIL), start=300, end=600))
        self.recorded((0, 299), (300, 599))

    def test_the_rows_are_gone_from_the_first_and_stay_gone(self):
        with mock.patch.object(self.archive, "remove", side_effect=PermissionError(13, "in use")):
            made = self.delete(T0 + 100, T0 + 200)
        self.assertGreater(made["unfinished"], 0)
        self.assertEqual(self.kept(), [(300, 600, M)])
        self.take(self.log((0, SHEET)))
        self.deletions.finish()
        [made] = self.store.deletions()
        self.assertEqual((made["state"], self.kept()), ("done", [(300, 600, M)]))

    def test_where_it_is_cut_off_before_it_is_written_down_nothing_has_happened(self):
        failing = mock.patch.object(self.store.front, "take_out",
                                    side_effect=sqlite3.OperationalError)
        with failing, self.assertRaises(sqlite3.OperationalError):
            self.delete(T0 + 100, T0 + 200)
        self.assertEqual((self.store.deletions(), len(self.names(self.client)), self.kept()),
                         ([], 2, [(0, 300, S), (300, 600, M)]))


class TheLogComesLate(Case):
    """The log of a stretch that was deleted before it came."""

    def post(self, *stretches, client=None):
        """One request with these stretches, each of which counts as taken."""
        name = (client or self.client).name
        self.assertEqual(self.ask("POST", "/v1/front", self.tokens[name],
                                  {"stretches": list(map(as_sent, stretches))}),
                         (200, {"taken": len(stretches)}))

    def setUp(self):
        super().setUp()
        self.listening()
        self.day = [self.log((at, SHEET), (at + 200, MAIL), start=at, end=at + P + 2)
                    for at in range(0, 4 * P, P)]

    def test_a_log_that_comes_after_a_deletion_brings_nothing_back(self):
        """It is passed over from the beginning of the first period of which the stretch holds a
        moment to the last second of a recording that began in the last one."""
        self.delete(T0 + 450, T0 + 700)
        self.post(*self.day)
        self.assertEqual(self.kept(), [(0, 200, S), (200, 300, M), (911, 1100, S), (1100, 1202, M)])

    def test_also_from_a_computer_that_was_paired_anew(self):
        """The deletion named its earlier pairing. Another computer of the job is not covered."""
        self.asks(self.client, T0 + 450, T0 + 460)
        self.store.leave(self.client.id)
        self.now += 1
        anew, other = self.paired(), self.paired("desk")
        self.post(self.day[1], client=anew)
        self.post(self.day[1], client=other)
        self.assertEqual((self.kept(anew), self.kept(other)),
                         ([], [(300, 500, S), (500, 602, M)]))

    def test_what_a_computer_begins_once_it_has_asked_for_a_deletion_is_taken(self):
        """It has closed its files by then, and its recorder goes on with new ones. Its clock and
        the server's can differ by some seconds. Of what the owner has deleted it knows nothing."""
        now = self.now
        for began, asked, is_kept in ((343, 340, True), (338, 340, True), (337, 340, False),
                                      (343, 353, True), (343, 354, False), (343, None, False)):
            with self.subTest(began=began, asked=asked):
                client = self.paired(f"computer {began} {asked}")
                self.now = T0 + (asked or 340)
                if asked is None:
                    self.delete(T0 + 218, T0 + 338, clients=[client.id])
                else:
                    self.asks(client, T0 + 218, T0 + 338)
                self.now = now
                self.post(self.log((began, SHEET), (400, MAIL), start=began, end=602),
                          client=client)
                self.assertEqual(self.kept(client),
                                 [(began, 400, S), (400, 602, M)] if is_kept else [])

    def test_and_nothing_that_it_had_begun_before(self):
        """Such a file can have the windows of a recording that went with the stretch. The computer
        removes it, but it can be on its way by then. That is so for each of its pairings."""
        now, self.now = self.now, T0 + 620
        self.asks(self.client, T0 + 310, T0 + 320)
        self.now, file = now, self.log((400, SHEET), start=400, end=600)
        self.post(file)
        self.assertEqual(self.kept(), [])
        self.store.leave(self.client.id)
        self.now += 1
        anew = self.paired()
        self.post(file, client=anew)
        self.assertEqual(self.kept(anew), [])

    def test_a_deletion_of_the_whole_job_covers_a_computer_that_is_paired_later(self):
        self.store.add_job("globex", "Globex")
        self.delete(T0 + 450, T0 + 460)
        later, elsewhere = self.paired("desk"), self.paired("tablet", job="globex")
        for client in (later, elsewhere):
            self.post(self.day[1], client=client)
        self.assertEqual((self.kept(later), self.kept(elsewhere)),
                         ([], [(300, 500, S), (500, 602, M)]))

    def test_what_a_deletion_left_stays_when_the_same_log_comes_again(self):
        self.recorded((300, 429), (430, 520), (530, 599))
        self.post(self.day[1])
        self.delete(T0 + 450, T0 + 460)
        left = [(300, 430, S), (530, 600, M)]
        self.assertEqual(self.kept(), left)
        self.post(self.day[1])
        self.assertEqual(self.kept(), left)

    def test_in_whatever_order_all_of_it_comes_no_window_of_a_time_that_went_is_left(self):
        """Neither one of the stretch nor one that was in front in the time of a recording that the
        deletion took or that was turned away. A computer removes a recording by itself that the
        server has not got: of its time a window is left where another picture stays. It closes its
        files before it asks, and of those that it begins afterward every window is taken."""
        rng, now = random.Random(11), self.now
        turned_away = came_after = 0
        for number in range(80):
            client, asks = self.paired(f"computer {number}"), number % 2 == 1
            first = rng.randrange(900)
            last = first + rng.choice((1, 10, 100, 400))
            asked = last + rng.choice((0, 3, 100, 250)) if asks else math.inf
            goes_on = asked + rng.randrange(1, 5)

            def files(period, begins, ends):
                """What a file is that is closed when the computer asks: that one and the next."""
                return [(begin, end) for begin, end in ((begins, min(ends, asked)),
                                                        (max(begins, goes_on), ends))
                        if begin < min(end, period + P)]

            events: list = []
            for period in range(0, 900, P):
                for track in (ring.VIDEO, ring.AUDIO):
                    start = period + rng.randrange(60)
                    ended = rng.choice((None, rng.randrange(start, period + P),
                                        period + P + rng.randrange(LATE)))
                    events += ([(start, None, track)] if ended is None and not asks else
                               [(*file, track) for file in files(period, start,
                                                                 ended or period + P)])
                # The recorder can begin another file of the log within a recording.
                for one in pairwise((period, *sorted(rng.sample(
                        range(period + 5, period + P), rng.randrange(4))),
                        period + P + rng.randrange(5))):
                    events += [self.log(
                        (begins, SHEET), *((at + rng.random(), rng.choice((MAIL, NOTES, OUT)))
                                           for at in range(begins + 20, ends - 1, 25)),
                        start=begins, end=ends) for begins, ends in files(period, *one)]
            rng.shuffle(events)
            early = [one for one in events if self.begun(one) < goes_on]
            before = len(early) if number % 3 == 0 else rng.randrange(len(early))
            late = [one for one in events if one not in early[:before]]
            # The seconds that went, those of recordings that never came, those of the pictures
            # that the server has in the end, and those that were noted once it was asked.
            went, lost, stays, noted = set(range(first, last)), set(), set(), set()
            deleted = False
            for event in (*early[:before], None, *late):
                if event is None:
                    deleted = True
                    if asks:
                        self.now = T0 + asked
                        self.asks(client, T0 + first, T0 + last)
                        self.now = now
                    else:
                        self.delete(T0 + first, T0 + last, clients=[client.id])
                elif isinstance(event, Stretch):
                    self.take(event, client=client)
                    if self.begun(event) >= goes_on:
                        noted |= set(range(int(event.first - T0), int(event.last - T0)))
                        came_after += 1
                else:
                    start, ended, track = event
                    goes, seconds = self.goes(event, first, last), self.seconds(event)
                    if deleted and goes and asks:
                        lost |= seconds if track == ring.VIDEO else set()
                        continue
                    self.assertIs(self.comes(client, start, ended, track), not (deleted and goes))
                    turned_away += deleted and goes
                    if goes:
                        went |= seconds
                    elif track == ring.VIDEO:
                        stays |= seconds
            left = {second for begins, ends, _ in self.kept(client)
                    for second in range(int(begins), math.ceil(ends))}
            with self.subTest(number=number, first=first, last=last, asked=asked):
                self.assertEqual(left & (went | lost - stays), set())
                self.assertEqual(noted - left, set())
                if not late:
                    self.assertEqual((stays - went) & set(range(900)) - left, set())
        self.assertGreater(turned_away, 10)
        self.assertGreater(came_after, 10)

    def begun(self, event) -> float:
        """The second after `T0` in which this recording or this file of the log began."""
        return event.first - T0 if isinstance(event, Stretch) else event[0]

    def goes(self, event, first: int, last: int) -> bool:
        """Whether this recording may hold a moment of the stretch."""
        return ring.may_hold(T0 + event[0], None if event[1] is None else T0 + event[1],
                             T0 + first, T0 + last)

    def seconds(self, recording) -> set[int]:
        """Those that it may hold, counted from `T0`."""
        start, ended, _ = recording
        return set(range(start, 1 + ((start // P + 1) * P + LATE if ended is None else ended)))

    def test_the_document_says_of_which_time_no_log_is_taken(self):
        section = " ".join(protocol.requests()["POST /v1/front"].split())
        self.assertIn("from the beginning of the first to 10 seconds past the end of the last one "
                      "of which a recording can hold a moment of the deleted stretch", section)
        self.assertIn(f"up to {ring.LATE_SECONDS} seconds before that count as after it", section)
        begins, ends = deletion.around(T0 + 450, T0 + 700)
        self.assertEqual((begins, ends), (T0 + 300, T0 + 900 + 10 + 1))
        self.assertTrue(ring.may_hold(begins, None, T0 + 450, T0 + 700))
        self.assertFalse(ring.may_hold(begins - 1, None, T0 + 450, T0 + 700))


class ARecordingIsTurnedAway(Case):
    """A recording that comes after a deletion which covers it goes whole, and so do the windows
    that were in front in its time."""

    def test_the_rows_of_its_time_go(self):
        """The deletion named the earlier pairing of the computer, and so it left them."""
        for ended, after in ((250, [(251, 300, M), (300, 600, N)]),
                             (None, [(P + LATE + 1, 600, N)])):
            with self.subTest(ended=ended):
                name = f"computer {ended}"
                earlier = self.paired(name)
                self.store.leave(earlier.id)
                self.now += 1
                client = self.paired(name)
                self.take(self.log((0, SHEET), (15, MAIL)),
                          self.log((300, NOTES), start=300, end=600), client=client)
                self.asks(earlier, T0 + 100, T0 + 110)
                self.assertEqual(len(self.kept(client)), 3)
                self.assertFalse(self.comes(client, 20, ended))
                self.assertEqual(self.kept(client), [(0, 15, S), (15, 20, M), *after])

    def test_a_question_about_it_is_enough(self):
        """The computer lets go of its copy with the answer and sends no byte of it."""
        self.recorded((0, 120))
        self.take(self.log((0, SHEET)))
        self.delete(T0 + 200, T0 + 210)
        self.assertEqual(self.kept(), [(0, 121, S)])
        name = ring.segment_name(ring.AUDIO, T0 + 30)
        self.assertEqual(self.question(self.client, name, content(name), T0 + 299)[1]["deleted"],
                         True)
        self.assertEqual(self.kept(), [(0, 30, S)])

    def test_also_where_the_deletion_is_made_while_its_last_piece_arrives(self):
        self.recorded((0, 120))
        self.take(self.log((0, SHEET)))
        append = self.archive.append

        def deleted_meanwhile(*given):
            held = append(*given)
            self.archive.append = append
            with mock.patch.object(self.deletions, "_do"):
                self.delete(T0 + 200, T0 + 210)
            return held

        self.archive.append = deleted_meanwhile
        self.assertFalse(self.comes(self.client, 30, 299, ring.AUDIO))
        self.assertEqual(self.kept(), [(0, 30, S)])

    def test_its_titles_can_not_be_read_in_the_files_of_the_records_any_more(self):
        self.recorded((0, 120))
        self.take(self.log((0, SHEET), (60, MAIL)))
        self.delete(T0 + 200, T0 + 210)
        self.assertEqual(self.readable(S, M), [S, M])
        self.assertFalse(self.comes(self.client, 60, 299, ring.AUDIO))
        self.assertEqual((self.kept(), self.readable(S, M)), ([(0, 60, S)], [S]))
        with mock.patch.object(self.store, "settle") as settle:
            self.assertFalse(self.comes(self.client, 60, 299, ring.AUDIO))
        settle.assert_not_called()

    def test_its_files_go_first_because_they_can_make_the_room_for_the_rest(self):
        self.recorded((0, 120))
        self.take(self.log((0, SHEET)))
        self.delete(T0 + 200, T0 + 210)
        name = ring.segment_name(ring.AUDIO, T0 + 30)
        path = self.file(self.client, name)
        path.write_bytes(b"no row names it")
        failing = mock.patch.object(self.store.front, "take_out",
                                    side_effect=sqlite3.OperationalError)
        with failing, self.assertRaises(sqlite3.OperationalError):
            self.comes(self.client, 30, 299, ring.AUDIO)
        self.assertFalse(path.exists())


class TheDays(Case):
    """`screen_text.keep_days`: a title is a word that stood on the screen."""

    def passes(self, **settings) -> None:
        """The first look of the pass that reads the words, in a server with these settings."""
        reader = text_pass.Pass(self.store, self.archive, self.state, {"screen_text": settings})
        self.addCleanup(reader.end)
        reader.look()

    def test_the_days_of_the_words_count_for_the_windows(self):
        """Also in a server that reads no words."""
        for engine in ("off", "not_there"):
            with self.subTest(engine=engine):
                self.take(self.log((0, SHEET), (100, MAIL), (200, OUT)))
                self.now = T0 + 30 * DAY + 100
                self.passes(engine=engine, keep_days=30)
                self.assertEqual(self.kept(), [(100, 200, M), (200, 300, None)])
                self.now += 0.5
                self.passes(engine=engine, keep_days=30)
                self.assertEqual(self.kept(), [(200, 300, None)])
                self.now = T0

    def test_without_them_nothing_goes(self):
        self.take(self.log((0, SHEET)))
        self.now = T0 + 9999 * DAY
        for settings in ({}, {"keep_days": 0}):
            self.passes(engine="off", **settings)
            self.assertEqual(self.store.front.expire(0), 0)
            self.assertEqual(self.kept(), [(0, 300, S)])
        self.assertEqual(self.store.front.expire(9998), 1)

    def test_what_is_past_them_when_it_comes_is_not_kept_until_the_next_pass(self):
        self.listening()
        body = {"stretches": [as_sent(self.log((at, SHEET), (at + 100, MAIL), start=at,
                                               end=at + 300, untouched=[(at, at + 300)]))
                              for at in (0, 300, 600)]}
        self.now = T0 + 30 * DAY + 450
        for keep_days, kept in ((30, [(450, 600, M), (600, 700, S), (700, 900, M)]),
                                (0, [(0, 100, S), (100, 300, M), (300, 400, S), (400, 600, M),
                                     (600, 700, S), (700, 900, M)])):
            with self.subTest(keep_days=keep_days):
                self.service.settings = {"screen_text": {"keep_days": keep_days}}
                self.assertEqual(self.ask("POST", "/v1/front", self.tokens["laptop"], body),
                                 (200, {"taken": 3}))
                self.assertEqual(self.kept(), kept)
                self.assertEqual(self.untouched(), [(kept[0][0], 900)])

    def test_they_count_for_the_times_in_which_nobody_touched_the_computer_too(self):
        self.take(self.log((0, SHEET), untouched=[(10, 80), (150, 300)]))
        for now, left in ((10, [(10, 80), (150, 300)]), (10.5, [(150, 300)]), (150.5, [])):
            self.now = T0 + 30 * DAY + now
            for keep_days in (0, 30):
                self.passes(engine="off", keep_days=keep_days)
            with self.subTest(now=now):
                self.assertEqual(self.untouched(), left)


class NobodyTouchedIt:
    """Every way once more with a log by which nobody touched the computer for as long as a window
    was in front of it. Those times go with the windows and stay with them, to the second, and so
    does what the records have of files that say it at all."""

    def log(self, *rows, **more) -> Stretch:
        made = super().log(*rows, **more)
        return made._replace(untouched=[(made.rows[0][0], made.last)] if made.rows else [])

    def kept(self, client=None) -> list[tuple]:
        found, times = super().kept(client), []
        for start, end, _ in found:
            if times and times[-1][1] >= start:
                times[-1] = times[-1][0], end
            else:
                times.append((start, end))
        for nobody in (0, 1):
            said = []
            for start, end in self.store._all(
                    "SELECT start - ?, until - ? FROM touches WHERE client = ? AND nobody = ? "
                    "ORDER BY start", (T0, T0, (client or self.client).id, nobody)):
                said = [*said[:-1], (said[-1][0], end)] if said and said[-1][1] >= start else [
                    *said, (start, end)]
            self.assertEqual(said, times)
        return found


class AStretchThatNobodyTouched(NobodyTouchedIt, AStretch):
    # These times have no title that could be read.
    test_no_title_of_a_deleted_time_can_be_read_in_the_files_of_the_records = None


class LaterThatNobodyTouchedIt(NobodyTouchedIt, Later):
    pass


class TheLogThatNobodyTouchedComesLate(NobodyTouchedIt, TheLogComesLate):
    def test_a_time_that_began_before_its_file_keeps_what_the_deletion_left_of_it(self):
        self.recorded((300, 429), (430, 520), (530, 599))
        file = front_case.Case.log(self, (300, SHEET), start=300, end=600, untouched=[(240, 600)])
        self.post(file)
        self.delete(T0 + 450, T0 + 460)
        for _ in range(2):
            self.assertEqual(self.untouched(), [(240, 430), (530, 600)])
            self.post(file)

    def test_what_reaches_back_from_a_new_file_into_a_deleted_time_is_not_taken(self):
        """A file that was begun after the deletion can say that nobody touched the computer since
        before its beginning. The computer itself asked for the deletion at 900, or its owner."""
        now = self.now
        for owner, since, begins in ((False, 870, 911), (False, 895, 895), (True, 895, 911)):
            client = self.paired(f"computer {owner} {since}")
            self.now = T0 + 900
            if owner:
                self.delete(T0 + 610, T0 + 620, clients=[client.id])
            else:
                self.asks(client, T0 + 610, T0 + 620)
            self.now = now
            self.post(front_case.Case.log(self, (920, SHEET), start=920, end=1000,
                                          untouched=[(since, 1000)]), client=client)
            with self.subTest(owner=owner, since=since):
                self.assertEqual(self.untouched(0, 2000, client), [(begins, 1000)])

    def test_a_time_that_begins_after_the_deletion_goes_by_its_file(self):
        """The clock of a computer can be ahead of the server's by more than some seconds. Its file
        was begun before the deletion, and has what went."""
        now, self.now = self.now, T0 + 340
        self.asks(self.client, T0 + 310, T0 + 320)
        self.now = now
        self.post(front_case.Case.log(self, (320, SHEET), start=320, end=600,
                                      untouched=[(400, 600)]))
        self.assertEqual((self.kept(), self.untouched(0, 2000)), ([], []))


class ARecordingThatNobodyTouchedIsTurnedAway(NobodyTouchedIt, ARecordingIsTurnedAway):
    pass


class WhatStays(Case):
    def test_the_log_stays_when_the_pictures_go_because_of_their_age(self):
        self.take(self.log((0, SHEET)))
        self.recorded((0, 299))
        self.assertEqual(retention.prune(self.store, self.archive, 1, T0 + 2 * DAY)[0], 1)
        self.assertEqual(self.kept(), [(0, 300, S)])
        # Such a recording is still one that stays when a time beside it is deleted.
        self.delete(T0 + 305, T0 + 310)
        self.assertEqual(self.kept(), [(0, 300, S)])

    def test_the_log_of_a_pairing_that_ended_stays_and_can_be_deleted(self):
        ended = {how: self.paired(how) for how in ("leave", "revoke")}
        for how, client in ended.items():
            self.take(self.log((0, SHEET)), self.log((300, MAIL), start=300, end=600),
                      client=client)
            self.recorded((0, 299), (300, 599), client=client)
            getattr(self.store, how)(client.id)
            self.assertEqual(self.kept(client), [(0, 300, S), (300, 600, M)])
        self.delete(T0 + 100, T0 + 200)
        for client in ended.values():
            self.assertEqual(self.kept(client), [(300, 600, M)])


if __name__ == "__main__":
    unittest.main()
