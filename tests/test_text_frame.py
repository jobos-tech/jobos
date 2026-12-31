"""The picture of a moment at which a picture was read for its words is that very picture: by the
owner's request `frame`, by `jobos server frame`, and by `timeline.frame` behind both.

The recordings are made by ffmpeg, and every picture in them is another one. What was read is
entered as the reading itself does it (`Texts.write`), with the moments and the pictures that
`text_pass.get_out` gets out of a file: they are what a recognizer is given. No recognizer runs.
"""

import argparse
import contextlib
import functools
import hashlib
import http.client
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock
from urllib.parse import urlencode

from jobos import cli, ring
from jobos.client import cli as client_cli
from jobos.server import cli as server_cli
from jobos.server import clock, retention, screen_text, text_pass, timeline
from tests import care_records_case
from tests.care_records_case import NOW, P, T0, WAIT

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

OWN = clock.by_zone("acme", None)
"""The clock of a job without a time zone: this computer's own."""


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
            f"{look},settb=1/1000,setpts={times}", "-fps_mode", "passthrough", "-enc_time_base",
            "1:1000", "-c:v", "libx264", "-preset", "ultrafast", "-g", "50", "-keyint_min", "50",
            "-sc_threshold", "0", "-pix_fmt", "yuv420p", str(path)], check=True, timeout=60)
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
        # A busy machine can need all the time that the server gives one cut.
        connection = http.client.HTTPConnection("127.0.0.1", self.port,
                                                timeout=timeline.FRAME_SECONDS + WAIT)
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

    def test_where_a_picture_of_each_file_was_read_at_the_moment_it_is_the_later_files(self):
        """The picture with which the later file begins takes the place of the earlier one's."""
        one, other = self.overlap(EVEN, later=EARLIER + 10)
        self.assertNotEqual(one.pictures[2], other.pictures[0])
        for fraction in (".000", ""):
            self.assertEqual(self.frame(f"{EARLIER + 10}{fraction}"), other.pictures[0], fraction)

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
        self.assertEqual(self.frame(f"{EARLIER + 10}.026"), NOTHING, "the later one had gone on")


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

    def test_a_computer_that_was_paired_anew_is_one_and_it_is_the_later_files_as_well(self):
        """Its new pairing delivered a file that began before the last one of the old pairing
        ended, and a picture of each was read at one moment. No name is asked for, and it is not
        the picture of the whole second: the later file's end was reported before the moment."""
        self.store.leave(self.laptop.id)
        self.now += 1
        anew = self.paired("laptop")
        mine, later = movie(EVEN), movie(EVEN, "negate")
        self.recorded(self.laptop, EARLIER, mine, EARLIER + 10)
        self.recorded(anew, EARLIER + 5, later, EARLIER + 9)
        for named in ((), (self.laptop, anew), (anew,)):
            self.assertEqual(self.frame(f"{EARLIER + 10}.000", *named), later.pictures[1])
        self.assertEqual(self.frame(f"{EARLIER + 10}.000", self.laptop), mine.pictures[2])
        self.assertEqual(self.frame(f"{EARLIER + 10}"), mine.pictures[2])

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


@unittest.skipUnless(FFMPEG, "needs ffmpeg")
class ByTheCommand(Recorded):
    """`jobos server frame`, which reads the records itself."""

    def command(self, at: str, *words) -> bytes | str:
        """The picture that the command writes for a moment, or its complaint. What it prints is
        kept in `said`."""
        target, out, err = self.tmp / "picture.jpg", io.StringIO(), io.StringIO()
        target.unlink(missing_ok=True)
        with mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.tmp)}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = cli.main(["server", "frame", "acme", f"--at={at}", "-o", str(target), *words])
        self.said = out.getvalue()
        self.assertEqual((status, target.exists()), (0, True) if not err.getvalue() else (1, False))
        return target.read_bytes() if status == 0 else err.getvalue()

    def written(self, at: int, fraction: str) -> list[str]:
        """The ways in which a person can write the moment that lies so far after the second
        `at`."""
        here, utc = datetime.fromtimestamp(at), datetime.fromtimestamp(at, timezone.utc)
        return [f"{at}{fraction}", f"{here:%Y-%m-%dT%H:%M:%S}{fraction}",
                f"{here:%Y-%m-%d %H:%M:%S}{fraction}", f"{utc:%Y-%m-%dT%H:%M:%S}{fraction}+00:00",
                f"{utc:%Y%m%dT%H%M%S}{fraction.replace('.', ',')}Z"]

    def test_an_exact_moment_gives_the_picture_that_was_read_however_it_is_written(self):
        one, _ = self.overlap()
        at = EARLIER + 10
        for text in self.written(at, ".026"):
            self.assertEqual(self.command(text), one.pictures[2], text)
            self.assertIn(f"  ({datetime.fromtimestamp(at):%Y-%m-%d %H:%M:%S})\n", self.said)
        for text in self.written(at, ""):
            self.assertEqual(self.command(text), self.cut(self.laptop, LATER, 2), text)

    def test_a_fraction_of_nothing_is_one(self):
        one, _ = self.overlap(EVEN)
        for text in self.written(EARLIER + 10, ".000"):
            self.assertEqual(self.command(text), one.pictures[2], text)
        for text in self.written(EARLIER + 10, ""):
            self.assertEqual(self.command(text), self.cut(self.laptop, LATER, 2), text)

    def test_a_fraction_is_rounded_to_the_thousandth(self):
        one, _ = self.overlap()
        for fraction, there in ((".025501", True), (".026499", True), (".025499", False),
                                (".026501", False)):
            for text in self.written(EARLIER + 10, fraction):
                self.assertEqual(self.command(text) == one.pictures[2], there, text)
        # The second that is printed is that of the moment.
        for text in self.written(EARLIER + 9, ".999600"):
            self.command(text)
            self.assertIn(f"  ({datetime.fromtimestamp(EARLIER + 10):%Y-%m-%d %H:%M:%S})\n",
                          self.said, text)

    def saved(self, *words) -> str:
        """The name of the file that the command makes where it is given none, as it prints it."""
        with contextlib.chdir(self.tmp), mock.patch.dict(os.environ, {
                "JOBOS_HOME": str(self.tmp)}), contextlib.redirect_stdout(io.StringIO()) as said:
            self.assertEqual(cli.main(["server", "frame", "acme", *words]), 0)
        name, _ = said.getvalue().split("  (")
        self.assertTrue((self.tmp / name).exists(), name)
        return name

    def named(self, at: int, fraction: str = "") -> str:
        return f"acme-{datetime.fromtimestamp(at):%Y%m%dT%H%M%S}{fraction}.jpg"

    def test_two_pictures_of_one_second_are_two_files(self):
        one, _ = self.overlap()
        after = self.cut(self.laptop, EARLIER, 5.126)
        self.assertNotEqual(one.pictures[1], after)
        for fraction in (".013", ".126"):
            for text in self.written(EARLIER + 5, fraction):
                self.assertEqual(self.saved("--at", text), self.named(EARLIER + 5, fraction), text)
        for fraction, picture in ((".013", one.pictures[1]), (".126", after)):
            self.assertEqual((self.tmp / self.named(EARLIER + 5, fraction)).read_bytes(), picture,
                             fraction)

    def test_a_fraction_of_nothing_is_in_the_name_and_a_whole_second_has_none(self):
        one, _ = self.overlap(EVEN)
        for fraction in (".000", ""):
            for text in self.written(EARLIER + 10, fraction):
                self.assertEqual(self.saved("--at", text), self.named(EARLIER + 10, fraction), text)
        for fraction, picture in ((".000", one.pictures[2]), ("", self.cut(self.laptop, LATER, 2))):
            self.assertEqual((self.tmp / self.named(EARLIER + 10, fraction)).read_bytes(), picture,
                             fraction)
        self.assertEqual(self.saved(), self.named(LATER), "the start of the newest recording")

    def test_the_name_has_the_moment_to_which_a_fraction_is_rounded(self):
        self.overlap()
        for second, fraction, name in (
                (EARLIER + 5, ".012501", self.named(EARLIER + 5, ".013")),
                (EARLIER + 5, ".9994", self.named(EARLIER + 5, ".999")),
                (EARLIER + 5, ".9996", self.named(EARLIER + 6, ".000"))):
            for text in self.written(second, fraction):
                self.assertEqual(self.saved("--at", text), name, text)

    def test_what_it_says_of_two_computers_and_of_a_file_that_is_not_kept(self):
        mine, _ = self.overlap(EVEN)
        tower = self.paired("tower")
        self.recorded(tower, EARLIER, movie(EVEN, "hflip"), EARLIER + 10, read=(1,))
        self.assertEqual(self.command(f"{EARLIER + 10}.000"), mine.pictures[2])
        said = [f"jobos: more than one computer was recorded then: {names}. Name one with "
                "--client.\n" for names in ("laptop, tower", "tower, laptop")]
        for at in (f"{EARLIER + 5}.000", f"{EARLIER + 10}"):
            self.assertIn(self.command(at), said, at)
        self.assertEqual(self.command(f"{EARLIER + 5}.000", "--client", "laptop"),
                         mine.pictures[1])
        retention.prune(self.store, self.archive, 1, T0 + P + DAY + 10)
        self.assertEqual(self.command(f"{EARLIER + 10}.000"), f"jobos: {PRUNED[2]}\n")


class ByTheOtherCommands(unittest.TestCase):
    """What else reads a moment reads whole seconds, and nothing else."""

    def test_the_stretch_of_a_deletion_is_one_of_whole_seconds(self):
        here = [f"{datetime.fromtimestamp(at):%Y-%m-%dT%H:%M:%S}" for at in (T0, T0 + 60)]
        for first, last in ((T0, T0 + 60), here, [f"{at}.000" for at in here],
                            [f"{at}.9996" for at in here]):
            asked = argparse.Namespace(last=None, day=None, begin=str(first), end=str(last))
            for found in (server_cli._asked_stretch(asked, NOW, OWN),
                          client_cli._stretch(asked, NOW)):
                self.assertEqual(found, (T0, T0 + 60), first)
                self.assertEqual([type(at) for at in found], [int, int], first)

    def test_a_number_with_a_fraction_names_none(self):
        for text in (f"{T0}.5", f"{T0}.000"):
            asked = argparse.Namespace(last=None, day=None, begin=text, end=None)
            for reads, more in ((server_cli._asked_stretch, [OWN]), (client_cli._stretch, [])):
                with self.assertRaises(ValueError) as refused:
                    reads(asked, NOW, *more)
                self.assertEqual(str(refused.exception),
                                 f"not a moment: {text} (try 2026-03-14T10:17:30)")

    def test_what_is_no_moment_is_none_for_a_picture_either(self):
        for text in ("teatime", "", "nan", "inf", "-inf", "1e300", "1000000000000.5", "1.2.3",
                     "2026-03-14T10:17:61.5", "10:17:30.204"):
            for reads in (server_cli._moment, OWN.moment):
                with self.assertRaises(ValueError) as refused:
                    reads(text)
                self.assertEqual(str(refused.exception),
                                 f"not a moment: {text} (try 2026-03-14T10:17:30)")


if __name__ == "__main__":
    unittest.main()
