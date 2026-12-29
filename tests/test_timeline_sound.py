"""What the sound files of a stretch of time hold: where somebody spoke or a video played, what is
quiet, and what nobody has measured (`meetings.heard`), and the timeline's answer that has it.

The measurements are made up. A silent period takes `QUIET` bytes on the side that a computer plays,
and one with speech `LOUD`. How a file is measured, and what counts as sound, is held by
`tests/test_server_meetings.py`.
"""

import http.client
import json
import unittest
from unittest import mock

from jobos import ring
from jobos.server import meetings, timeline
from tests.test_server_app import OWNER, T0, ListenerCase
from tests.test_server_meetings import LOUD, QUIET, P
from tests.test_server_timeline import TimelineCase

HOUR = 3600
WEEK = 7 * 24 * HOUR
LATE = ring.LATE_SECONDS

SHORT = {"far": LOUD // 3, "seconds": 100.0}
"""What is measured of a file with speech that is too short to say anything about silence."""


class HeardCase(TimelineCase):
    """A job with a computer, and files of its sound with their measurements."""

    def file(self, start, far=QUIET, seconds=300.0, ended=None, client=None):
        """A sound file that begins at `start`. `far` is what was measured of the side that the
        computer plays, and None for a file that nobody has measured."""
        client = client or self.one
        name = self.index(client, "a", start, ended=ended)
        if far is not None:
            self.store.note_sound(client.id, client.job, name, start, "0" * 64,
                                  {"far": far, "near": LOUD, "seconds": seconds})
        return name

    def silence(self, far=QUIET, client=None, files=meetings.COMMON):
        """Two hours of silence on the day before, by which the files of the range are judged."""
        for number in range(files):
            self.file(T0 - 24 * HOUR + number * P, far, client=client)

    def another(self, job="acme"):
        if job not in [found["slug"] for found in self.store.jobs()]:
            self.store.add_job(job)
        return self.store.pair(self.store.invite(job), "studio", "linux")[0]

    def heard(self, start=T0, end=T0 + HOUR):
        return meetings.heard(self.store, "acme", start, end)

    def spans(self, *range, client=None):
        """The spans of one computer, counted from T0."""
        found = self.heard(*range).get((client or self.one).id, [])
        return [(first - T0, last - T0, word) for first, last, word in found]


class Words(HeardCase):
    """Which word a file gets."""

    def test_a_file_with_sound_a_quiet_one_and_one_that_is_not_measured_have_three_words(self):
        self.silence()
        self.file(T0, LOUD)
        self.file(T0 + P)
        self.file(T0 + 2 * P, None)
        self.assertEqual(self.heard(), {self.one.id: [
            [T0, T0 + P, "speech"], [T0 + P, T0 + 2 * P, "quiet"],
            [T0 + 2 * P, T0 + 3 * P, "unheard"]]})

    def test_a_file_that_is_not_measured_is_unheard_beside_one_with_sound_in_the_same_period(self):
        """The two are judged together where both are measured. One that could not be measured is
        noted without a size."""
        self.silence()
        for number, measured in enumerate((None, {}, {"far": 10, "near": 10, "seconds": 0})):
            begins = T0 + number * P
            self.file(begins, **SHORT, ended=begins + 100)
            name = self.file(begins + 150, None)
            if measured is not None:
                self.store.note_sound(self.one.id, "acme", name, begins + 150, "0" * 64, measured)
        self.assertEqual(self.spans(), [
            (begins, begins + length, word) for begins in (0, P, 2 * P)
            for begins, length, word in ((begins, 100, "speech"), (begins + 150, 150, "unheard"))])

    def test_a_measurement_of_other_bytes_is_none_of_the_file(self):
        """A file that a computer sent again is not measured until the next pass has looked."""
        self.silence()
        name = self.file(T0)
        self.store.record_segment(self.one.id, "acme", name, "a", T0, 200, "1" * 64)
        self.assertEqual(self.spans(), [(0, P, "unheard")])
        self.store.note_sound(self.one.id, "acme", name, T0, "1" * 64,
                              {"far": LOUD, "near": 0, "seconds": 300.0})
        self.assertEqual(self.spans(), [(0, P, "speech")])

    def test_a_computer_that_has_recorded_no_silence_yet_has_quiet_and_speech_too(self):
        """No whole file was measured that would say what silence takes."""
        self.file(T0, **SHORT, ended=T0 + 100)
        self.file(T0 + P, QUIET // 3, 100.0, ended=T0 + P + 100)
        for _measured in range(2):
            self.assertEqual(self.spans(), [(0, 100, "speech"), (P, P + 100, "quiet")])
            self.file(T0 - HOUR)

    def test_two_pairings_are_judged_each_by_its_own_silence(self):
        """The same file is nearly seven times the silence of the one and three times that of the
        other. A pairing of another job is no part of the answer."""
        studio, elsewhere = self.another(), self.another("globex")
        for client, far in ((self.one, QUIET), (studio, 100_000), (elsewhere, QUIET)):
            self.silence(far, client)
            self.file(T0, 300_000, client=client)
        self.assertEqual(self.heard(), {self.one.id: [[T0, T0 + P, "speech"]],
                                        studio.id: [[T0, T0 + P, "quiet"]]})

    def test_the_measurements_of_a_week_to_both_sides_count_and_none_beyond(self):
        """A computer's silence takes more or less once its recorder has changed. That of this one
        takes so much that it is known by the last of its files alone."""
        last = T0 + HOUR
        for begins, word in ((T0 - WEEK, "quiet"), (T0 - WEEK - P, "speech"),
                             (last + WEEK - P, "quiet"), (last + WEEK, "speech")):
            with self.subTest(silence=begins - T0):
                client = self.another()
                self.silence(120_000, client, meetings.COMMON - 1)
                self.file(begins, 120_000, client=client)
                self.file(T0, **SHORT, ended=T0 + 100, client=client)
                self.assertEqual(self.spans(client=client), [(0, 100, word)])


class Spans(HeardCase):
    """From when to when a word holds."""

    def setUp(self):
        super().setUp()
        self.silence()

    def test_a_file_that_began_before_the_range_is_in_it_from_the_edge_on(self):
        """Also one that goes on beyond its period, until the next file is open. A file goes to the
        right edge too and no further."""
        self.file(T0, LOUD, ended=T0 + P + LATE)
        for start, end, expected in (
                (T0 + 120, T0 + 200, [(120, 200, "speech")]),
                (T0 + P + LATE - 1, T0 + HOUR, [(P + LATE - 1, P + LATE, "speech")])):
            with self.subTest(start=start - T0):
                self.assertEqual(self.spans(start, end), expected)

    def test_a_file_without_a_moment_of_the_range_has_no_span(self):
        """One that ended before it, one that begins where it ends, and one without a length. A
        computer that has no other file is not named, nor is one that sent pictures alone."""
        self.file(T0, LOUD, ended=T0 + P + LATE)
        self.file(T0 + HOUR, LOUD)
        self.file(T0 + 2 * HOUR, LOUD, ended=T0 + 2 * HOUR)
        self.index(self.another(), "v", T0 + 2 * P)
        for start, end in ((T0 + P + LATE, T0 + HOUR), (T0 + 2 * HOUR, T0 + 3 * HOUR)):
            with self.subTest(start=start - T0):
                self.assertEqual(self.heard(start, end), {})

    def test_a_span_ends_where_the_next_file_begins_and_where_the_recording_ended(self):
        """And at the end of its period where nobody said when it ended."""
        self.file(T0, LOUD, ended=T0 + P + 5)
        self.file(T0 + P + 3, ended=T0 + P + 200)
        self.file(T0 + 2 * P + 60, LOUD)
        self.assertEqual(self.spans(), [(0, P + 3, "speech"), (P + 3, P + 200, "quiet"),
                                        (2 * P + 60, 3 * P, "speech")])

    def test_a_span_does_not_leave_the_stretch_that_was_recorded(self):
        """The picture says when the recorder was stopped, and the sound does not. The next file of
        sound begins within the same period, a second after the picture beside it. Another computer
        went on."""
        self.index(self.another(), "v", T0)
        self.index(self.one, "v", T0, ended=T0 + 100)
        self.file(T0, LOUD)
        self.index(self.one, "v", T0 + 150)
        self.file(T0 + 151)
        self.assertEqual(self.spans(), [(0, 100, "speech"), (151, P, "speech")])

    def test_a_file_that_is_deleted_between_two_questions_to_the_records_has_no_span(self):
        """The files are asked for first, and then the stretches."""
        self.file(T0, LOUD)
        with mock.patch.object(timeline, "stretches", return_value=[]):
            self.assertEqual(self.heard(), {})

    def test_neighbors_with_one_word_are_one_span(self):
        """Where no more than ten seconds lie between them, the time that a recorder takes to open
        the next file."""
        self.index(self.one, "v", T0)
        self.file(T0, ended=T0 + 100, seconds=100.0, far=QUIET // 3)
        self.file(T0 + 100 + LATE, ended=T0 + 200, seconds=90.0, far=QUIET // 3)
        self.file(T0 + 200 + LATE + 1, seconds=89.0, far=QUIET // 3)
        self.file(T0 + P)
        self.file(T0 + 2 * P, LOUD)
        self.assertEqual(self.spans(), [(0, 200, "quiet"), (200 + LATE + 1, 2 * P, "quiet"),
                                        (2 * P, 3 * P, "speech")])


class OwnersAnswer(ListenerCase):
    """`GET /v1/owner/jobs/<job>/timeline`, from a real listener."""

    ADDRESS = "/v1/owner/jobs/acme/timeline"
    HOUR = f"start={T0}&end={T0 + HOUR}"

    def setUp(self):
        super().setUp()
        self.client, _ = self.paired()

    def file(self, track, start, client=None, job="acme", **more):
        self.store.record_segment(client or self.client, job, ring.segment_name(track, start),
                                  track, start, 1200, "0" * 64, **more)

    def body(self, query):
        """The bytes of the answer."""
        connection = http.client.HTTPConnection(self.host, self.port, timeout=10)
        self.addCleanup(connection.close)
        connection.request("GET", self.ADDRESS + query,
                           headers={"Authorization": f"Bearer {OWNER}"})
        response = connection.getresponse()
        self.assertEqual(response.status, 200)
        return response.read()

    def test_the_timeline_without_sound_answers_byte_for_byte_as_before(self):
        """The agent's tool reads it."""
        self.file("a", T0)
        self.file("v", T0, ended=T0 + 290)
        expected = ('{"stretches": [{"client": "' + self.client + '", "start": 1773483300, '
                    '"end": 1773483590, "video_bytes": 1200, "video_deleted": 0, '
                    '"audio_bytes": 1200}]}').encode()
        for query in ("", "?" + self.HOUR, f"?start={T0}", "?sound=0&" + self.HOUR,
                      "?sound=&" + self.HOUR, "?sound=yes"):
            with self.subTest(query=query):
                self.assertEqual(self.body(query), expected)

    def test_with_sound_it_has_what_was_heard_and_the_newest_recording_beside_it(self):
        self.file("a", T0)
        self.file("v", T0 + 2 * HOUR)
        answer = json.loads(self.body("?sound=1&" + self.HOUR))
        self.assertEqual(list(answer), ["stretches", "sound", "newest"])
        self.assertEqual(answer["stretches"], json.loads(self.body("?" + self.HOUR))["stretches"])
        self.assertEqual((answer["sound"], answer["newest"]),
                         ({self.client: [[T0, T0 + P, "unheard"]]}, T0 + 2 * HOUR))

    def test_the_newest_recording_is_the_jobs_own_and_null_where_there_is_none(self):
        self.store.add_job("globex")
        other, _ = self.paired("globex", "studio")
        self.file("a", T0 + 9 * HOUR, client=other, job="globex")
        self.assertEqual(json.loads(self.body("?sound=1&" + self.HOUR)),
                         {"stretches": [], "sound": {}, "newest": None})
        for start in (T0 - WEEK, T0 - 2 * WEEK):
            self.file("v", start)
        self.assertEqual(json.loads(self.body("?sound=1&" + self.HOUR)),
                         {"stretches": [], "sound": {}, "newest": T0 - WEEK})

    def test_the_sound_is_that_of_a_range_with_both_ends(self):
        for query in ("", f"&start={T0}", f"&end={T0}"):
            status, answer = self.ask("GET", self.ADDRESS + "?sound=1" + query, token=OWNER)
            with self.subTest(query=query):
                self.assertEqual((status, answer["error"]), (400, "bad_query"))
                self.assertIn("start and end", answer["message"])


if __name__ == "__main__":
    unittest.main()
