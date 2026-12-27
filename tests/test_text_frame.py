"""The picture of a moment at which a picture was read for its words is that very picture: by the
owner's request `frame`, and by `timeline.frame` behind it.

The recordings are made by ffmpeg, and every picture in them is another one. What was read is
entered as the reading itself does it (`Texts.write`), with the moments and the pictures that
`text_pass.get_out` gets out of a file: they are what a recognizer is given. No recognizer runs.
"""

import functools
import hashlib
import http.client
import json
import shutil
import subprocess
import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path
from unittest import mock
from urllib.parse import urlencode

from jobos import ring
from jobos.server import retention, screen_text, text_pass, timeline
from tests import care_records_case
from tests.care_records_case import P, T0, WAIT

FFMPEG = shutil.which("ffmpeg")
DAY = 86400

UNEVEN = "100*N+13*mod(N\\,7)"
"""When picture N of a recording was taken, in thousandths of a second. The key frames, which are
every fiftieth picture, lie at 0, 5.013 and 10.026 seconds."""

EVEN = "100*N"
"""The same for key frames on whole seconds, as the recorders make them: ffmpeg gives the pictures
of a live screen times that are a tenth of a second apart."""

EARLIER, LATER = T0 + P - 8, T0 + P
"""When two files of one computer began that overlap: the third key frame of the earlier one was
taken two seconds after the later one began."""

NOTHING = (404, "no_picture", "nothing was recorded for this job at that moment")
STOPPED = (404, "no_picture", "the recording had stopped by that moment")
PRUNED = (410, "not_kept", "the picture of that time is no longer kept; the server's setting "
                           "keep_video_days says for how many days video stays")
DELETED = (410, "not_kept", "what was recorded at that time was deleted at a person's word on "
                            "2026-03-14 at 16:15 UTC")
SEVERAL = (409, "several_clients", "more than one computer recorded then; name one")
NO_NUMBER = (400, "bad_query", "at is a number of seconds since 1970, such as 1773496890 or "
                               "1773496890.204")
MISSING = (400, "bad_query", "at, the moment in seconds since 1970, is required")


@dataclass(frozen=True)
class Movie:
    """A recording of ten seconds and a half: its file, and its key frames as a recognizer is given
    them, each with its moment in thousandths of a second from the beginning."""
    data: bytes
    moments: list[int]
    pictures: list[bytes]


@functools.cache
def movie(times: str = UNEVEN, look: str = "null") -> Movie:
    """A recording whose pictures were taken at `times`. `look` is a filter of ffmpeg's that tells
    its pictures from those of another recording."""
    with tempfile.TemporaryDirectory() as tmp:
        path, directory = Path(tmp) / "v.mkv", Path(tmp) / "out"
        directory.mkdir()
        subprocess.run([
            FFMPEG, "-v", "error", "-f", "lavfi", "-i",
            "testsrc2=size=160x120:rate=10:duration=10.5", "-vf",
            f"{look},settb=1/1000,setpts={times}", "-fps_mode", "passthrough", "-c:v", "libx264",
            "-preset", "ultrafast", "-g", "50", "-keyint_min", "50", "-sc_threshold", "0",
            "-pix_fmt", "yuv420p", str(path)], check=True, timeout=60)
        found = text_pass.get_out(path, directory, FFMPEG)
        return Movie(path.read_bytes(), found.moments,
                     [picture.read_bytes() for picture in found.files])


class Case(care_records_case.Case):
    """A server with a computer called `laptop`, which is asked over HTTP."""

    def setUp(self):
        super().setUp()
        self.laptop = self.paired("laptop")
        self.listening()

    def frame(self, at: str, *clients, **more):
        """What the request `frame` answers for the text `at`: the picture, or the status, the word
        and the sentence of the refusal."""
        query = urlencode([("at", at), *(("client", client.id) for client in clients),
                           *more.items()])
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=WAIT)
        try:
            connection.request("GET", f"/v1/owner/jobs/acme/frame?{query}", headers={
                "Authorization": "Bearer " + self.service.owner_token})
            response = connection.getresponse()
            body = response.read()
        finally:
            connection.close()
        if response.status == 200:
            return body
        answer = json.loads(body)
        return response.status, answer["error"], answer["message"]


@unittest.skipUnless(FFMPEG, "needs ffmpeg")
class Recorded(Case):
    """What the tests with recordings share."""

    def recorded(self, client, start: int, film: Movie, ended: int | None = None,
                 read=(0, 1, 2)) -> None:
        """Have the server take a recording that began at `start`, and note that these of its key
        frames were read, and that the others wait."""
        name = ring.segment_name(ring.VIDEO, start)
        self.assertEqual(self.request(client, name, film.data, ended)[0], 201)
        begun = {"client": client.id, "name": name,
                 "sha256": hashlib.sha256(film.data).hexdigest()}
        self.assertTrue(self.store.screen_text.write(
            begun, "example 1.0", size=[160, 120],
            chosen=[[at, at, at + 1000, 1] for at in film.moments],
            read=[[film.moments[number], []] for number in read]))

    def cut(self, client, start: int, offset: float) -> bytes:
        """The first picture at or after `offset` seconds in the recording that began at
        `start`."""
        path = self.file(client, ring.segment_name(ring.VIDEO, start))
        picture = timeline.cut_frame(path, offset, None, FFMPEG)
        self.assertEqual(picture[:2], b"\xff\xd8")
        return picture

    def overlap(self, times: str = UNEVEN, later: int = LATER) -> tuple[Movie, Movie]:
        """Two files of the laptop that overlap, and every key frame of both was read."""
        one, other = movie(times), movie(times, "negate")
        self.recorded(self.laptop, EARLIER, one, EARLIER + 10)
        self.recorded(self.laptop, later, other, later + 10)
        return one, other


class OfOneComputer(Recorded):
    def test_of_two_files_that_overlap_it_is_the_one_that_was_read(self):
        one, other = self.overlap()
        self.assertEqual(one.moments, [0, 5013, 10026])
        self.assertEqual(self.frame(f"{EARLIER + 10}.026"), one.pictures[2])
        # The whole second is answered from the file that began later, which shows another picture.
        self.assertEqual(self.frame(f"{EARLIER + 10}"), self.cut(self.laptop, LATER, 2))
        self.assertNotIn(self.cut(self.laptop, LATER, 2), one.pictures)
        for start, film in ((EARLIER, one), (LATER, other)):
            for at, picture in zip(film.moments, film.pictures, strict=True):
                self.assertEqual(self.frame(f"{start + at // 1000}.{at % 1000:03}"), picture,
                                 (start - T0, at))

    def test_a_moment_that_is_written_with_a_fraction_of_nothing_is_an_exact_one(self):
        """The pictures that are read mostly lie on a whole second of their file."""
        one, _ = self.overlap(EVEN)
        self.assertEqual(one.moments, [0, 5000, 10000])
        for fraction in (".0", ".000", ".000000"):
            self.assertEqual(self.frame(f"{EARLIER + 10}{fraction}"), one.pictures[2], fraction)
        self.assertEqual(self.frame(f"{EARLIER + 10}"), self.cut(self.laptop, LATER, 2))
        # Where one file alone was written then, the two are the same.
        for fraction in ("", ".000"):
            self.assertEqual(self.frame(f"{EARLIER + 5}{fraction}"), one.pictures[1], fraction)

    def test_where_a_picture_of_each_file_was_read_at_the_moment_it_is_the_earlier_files(self):
        one, other = self.overlap(EVEN, later=EARLIER + 10)
        self.assertEqual(self.frame(f"{EARLIER + 10}.000"), one.pictures[2])
        self.assertEqual(self.frame(f"{EARLIER + 10}"), other.pictures[0])

    def test_a_picture_of_the_last_second_of_its_recording_is_given(self):
        """The end that a computer reports is a whole second."""
        film = movie()
        self.recorded(self.laptop, T0, film, T0 + 10)
        self.assertEqual(self.frame(f"{T0 + 10}.026"), film.pictures[2])

    def test_a_picture_that_was_taken_after_the_reported_end_is_given(self):
        """The pictures of a file can run ahead of the clock by which its end was reported."""
        film = movie()
        self.recorded(self.laptop, T0, film, T0 + 9)
        self.assertEqual(self.frame(f"{T0 + 10}.026"), film.pictures[2])
        self.assertEqual(self.frame(f"{T0 + 10}.025"), STOPPED)
        self.assertEqual(self.frame(f"{T0 + 10}"), STOPPED)

    def test_where_nothing_was_read_it_is_the_first_picture_at_or_after_the_moment(self):
        film = movie()
        self.recorded(self.laptop, T0, film, T0 + 10, read=(0,))
        for offset, taken in ((0.001, 0.113), (5.012, 5.013), (5.013, 5.013), (5.014, 5.126),
                              (10.01, 10.026), (10.478, 10.478)):
            self.assertEqual(self.frame(f"{T0 + offset:.3f}"), self.cut(self.laptop, T0, taken),
                             offset)
        self.assertNotEqual(self.cut(self.laptop, T0, 5.013), self.cut(self.laptop, T0, 5.126))
        self.assertEqual(self.frame(f"{T0 + 10}.479"), STOPPED, "there is no later picture")

    def test_where_nothing_was_read_in_the_overlap_it_is_the_later_files(self):
        """Also where the earlier file has a picture of that very moment that still waits."""
        one, other = movie(), movie(look="negate")
        self.recorded(self.laptop, EARLIER, one, EARLIER + 10, read=(0, 1))
        self.recorded(self.laptop, LATER, other, LATER + 10)
        for fraction in (".026", ".027"):
            self.assertEqual(self.frame(f"{EARLIER + 10}{fraction}"),
                             self.cut(self.laptop, LATER, 2 + float(fraction)), fraction)

    def test_a_width_scales_the_picture_that_was_read(self):
        self.overlap()
        path = self.file(self.laptop, ring.segment_name(ring.VIDEO, EARLIER))
        self.assertEqual(self.frame(f"{EARLIER + 10}.026", width=80),
                         timeline.cut_frame(path, 10.026, 80, FFMPEG))

    def test_a_file_that_gives_no_picture_any_more_leaves_the_question_to_the_others(self):
        self.overlap()
        self.file(self.laptop, ring.segment_name(ring.VIDEO, EARLIER)).write_bytes(b"damaged")
        self.assertEqual(self.frame(f"{EARLIER + 10}.026"), self.cut(self.laptop, LATER, 2.026))
        self.file(self.laptop, ring.segment_name(ring.VIDEO, LATER)).write_bytes(b"damaged")
        self.assertEqual(self.frame(f"{EARLIER + 10}.026"), STOPPED)


class NoLongerKept(Recorded):
    def test_a_picture_whose_video_was_deleted_for_its_age_is_not_kept(self):
        """The words stay, so a search still finds the moment. The picture of the other file, which
        is younger and is kept, is not given for it."""
        self.overlap()
        self.assertEqual(retention.prune(self.store, self.archive, 1, T0 + P + DAY + 10)[0], 1)
        self.assertEqual(self.frame(f"{EARLIER + 10}.026"), PRUNED)
        self.assertEqual(self.frame(f"{EARLIER + 5}.013"), PRUNED)
        self.assertEqual(self.frame(f"{EARLIER + 10}"), self.cut(self.laptop, LATER, 2))

    def test_a_picture_that_a_person_deleted_is_answered_as_any_moment_of_the_stretch(self):
        film = movie()
        self.recorded(self.laptop, T0, film, T0 + 10)
        self.delete(T0 + 1, T0 + 2)
        for at in (T0, f"{T0}.000", T0 + 5, f"{T0 + 5}.013", T0 + 10, f"{T0 + 10}.026"):
            self.assertEqual(self.frame(str(at)), DELETED, at)
        self.assertEqual(self.frame(f"{T0 + 11}.000"), NOTHING)

    def test_a_file_that_was_not_deleted_answers_for_the_moment_as_today(self):
        self.overlap()
        self.delete(EARLIER + 1, EARLIER + 2)
        for fraction, offset in (("", 2), (".026", 2.026)):
            self.assertEqual(self.frame(f"{EARLIER + 10}{fraction}"),
                             self.cut(self.laptop, LATER, offset), fraction)

    def test_the_last_second_of_what_was_deleted_beside_a_file_whose_end_is_not_known(self):
        """That the kept file does not reach the moment is found out when it is cut."""
        self.recorded(self.laptop, T0 - 20, movie())
        self.recorded(self.laptop, T0 + 1, movie(look="negate"), T0 + 11)
        self.delete(T0 + 11, T0 + 12)
        for at in (f"{T0 + 11}", f"{T0 + 11}.026", f"{T0 + 11}.999"):
            self.assertEqual(self.frame(at), DELETED, at)
        self.assertEqual(self.frame(f"{T0 + 12}.000"), STOPPED)

    def test_a_recording_that_goes_while_it_is_looked_for_is_answered_as_one_that_is_gone(self):
        self.recorded(self.laptop, T0, movie(), T0 + 10)
        gone = (self.laptop.id, ring.segment_name(ring.VIDEO, T0 + 1))
        with mock.patch.object(screen_text.Texts, "source", return_value=gone):
            self.assertEqual(self.frame(f"{T0 + 5}.014"), self.cut(self.laptop, T0, 5.014))


class OfSeveral(Recorded):
    """Computers that recorded at one moment, and pairings of one computer."""

    def setUp(self):
        super().setUp()
        self.tower = self.paired("tower")

    def test_the_moment_of_one_computers_picture_needs_no_name(self):
        mine, its = movie(), movie(look="negate")
        self.recorded(self.laptop, T0, mine, T0 + 10)
        self.recorded(self.tower, T0 + 1, its, T0 + 11)
        for named in ((), (self.laptop,), (self.laptop, self.tower)):
            self.assertEqual(self.frame(f"{T0 + 5}.013", *named), mine.pictures[1], len(named))
        for named in ((), (self.tower,)):
            self.assertEqual(self.frame(f"{T0 + 6}.013", *named), its.pictures[1], len(named))
        # The other computer has no picture that was read then, and gives its next one.
        self.assertEqual(self.frame(f"{T0 + 5}.013", self.tower), self.cut(self.tower, T0 + 1,
                                                                            4.013))
        # Every other moment is one of both.
        for at in (f"{T0 + 5}", f"{T0 + 5}.000", f"{T0 + 5}.014"):
            self.assertEqual(self.frame(at), SEVERAL, at)

    def test_a_moment_at_which_a_picture_of_each_was_read_needs_a_name(self):
        """The pictures that are read mostly lie on a whole second, so this is no rare case."""
        mine, _ = self.overlap(EVEN)
        its = movie(EVEN, "hflip")
        self.recorded(self.tower, EARLIER, its, EARLIER + 10)
        at = f"{EARLIER + 10}.000"
        self.assertEqual(self.frame(at), SEVERAL)
        self.assertEqual(self.frame(at, self.laptop, self.tower), SEVERAL)
        self.assertEqual(self.frame(at, self.laptop), mine.pictures[2])
        self.assertEqual(self.frame(at, self.tower), its.pictures[2])

    def test_a_computer_that_was_paired_anew_is_one_computer(self):
        """Its new pairing delivered a file that began before the last one of the old pairing
        ended, and a picture of each was read at one moment."""
        self.store.leave(self.laptop.id)
        anew = self.paired("laptop")
        mine, later = movie(EVEN), movie(EVEN, "negate")
        self.recorded(self.laptop, EARLIER, mine, EARLIER + 10)
        self.recorded(anew, EARLIER + 10, later, EARLIER + 20)
        for named in ((), (self.laptop, anew), (self.laptop,)):
            self.assertEqual(self.frame(f"{EARLIER + 10}.000", *named), mine.pictures[2])
        self.assertEqual(self.frame(f"{EARLIER + 10}.000", anew), later.pictures[0])
        self.assertEqual(self.frame(f"{EARLIER + 10}"), later.pictures[0], "as today")

    def test_a_picture_of_another_job_is_not_given(self):
        self.store.add_job("globex")
        other = self.paired("desk", job="globex")
        self.recorded(other, T0, movie(), T0 + 10)
        for named in ((), (other,)):
            self.assertEqual(self.frame(f"{T0 + 5}.013", *named), NOTHING)


class WhatAtCanBe(Recorded):
    def test_a_whole_number_and_one_with_one_with_three_and_with_six_decimals(self):
        self.recorded(self.laptop, T0, movie(), T0 + 10, read=())
        self.assertEqual(self.frame(f"{T0 + 5}"), self.cut(self.laptop, T0, 5))
        for at in (".5", ".500", ".500000"):
            self.assertEqual(self.frame(f"{T0 + 5}{at}"), self.cut(self.laptop, T0, 5.5), at)

    def test_more_than_three_decimals_are_rounded_to_the_nearest_thousandth(self):
        one, _ = self.overlap()
        for at in (".025501", ".025999", ".026000", ".026001", ".026499"):
            self.assertEqual(self.frame(f"{EARLIER + 10}{at}"), one.pictures[2], at)
        for at in (".025499", ".026501"):
            self.assertEqual(self.frame(f"{EARLIER + 10}{at}"),
                             self.cut(self.laptop, LATER, 2 + float(at)), at)

    def test_a_moment_that_rounds_to_the_next_second_is_one_of_that_second(self):
        """Also where nothing was read at the moment to which it is rounded."""
        one, other = movie(EVEN), movie(EVEN, "negate")
        self.recorded(self.laptop, EARLIER, one, EARLIER + 10, read=(2,))
        self.recorded(self.laptop, LATER, other, LATER + 10, read=())
        self.assertEqual(self.frame(f"{EARLIER + 9}.999600"), one.pictures[2])
        self.assertEqual(self.frame(f"{LATER - 1}.999600"), other.pictures[0])
        self.assertEqual(self.frame(f"{LATER - 1}.999"), self.cut(self.laptop, EARLIER, 7.999))


class WhatAtCannotBe(Case):
    """Nothing is recorded here, and nothing is cut."""

    def test_what_is_no_number_is_refused(self):
        for at in ("soon", " ", ".", "5,5", "1.2.3", "0x10", "2026-03-14T10:17:30", "nan", "-nan",
                   "inf", "-inf", "infinity", "1e300", "-1e300", "1000000000000.5",
                   f"{'9' * 5000}", f"{'9' * 5000}.5"):
            self.assertEqual(self.frame(at), NO_NUMBER, at[:20])

    def test_without_one_it_is_refused_as_missing(self):
        self.assertEqual(self.frame(""), MISSING)

    def test_a_time_before_1970_is_a_moment_at_which_nothing_was_recorded(self):
        for at in ("-5", "-5.5", "-0.001", "0.000", "999999999999.999", "999999999999",
                   "1000000000000"):
            self.assertEqual(self.frame(at), NOTHING, at)

    def test_every_other_key_is_a_whole_number(self):
        self.assertEqual(self.frame(f"{T0}.5", width="80.5"),
                         (400, "bad_query", "width is a whole number"))

    def test_pairings_that_are_given_as_a_text_are_a_fault_of_the_calling_code(self):
        for at in (T0, T0 + 0.5):
            with self.assertRaisesRegex(TypeError, "a collection of client identifiers"):
                timeline.frame(self.store, self.archive, "acme", at, self.laptop.id)


if __name__ == "__main__":
    unittest.main()
