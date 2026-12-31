import hashlib
import http.client
import json
import shutil
import struct
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from jobos import ring
from jobos.client.recorder import front, shared
from jobos.server import retention, timeline
from jobos.server.app import Service, make_server
from jobos.server.archive import Archive, ffmpeg_input
from jobos.server.store import Store

T0 = 1773483300  # 2026-03-14 10:15:00 UTC, the start of a period
FFMPEG = shutil.which("ffmpeg")
needs_ffmpeg = unittest.skipUnless(FFMPEG, "needs ffmpeg")


def jpeg_size(data):
    """Width and height of a JPEG, read from its frame header."""
    at = 2
    while at < len(data):
        marker, length = struct.unpack(">HH", data[at:at + 4])
        if 0xFFC0 <= marker <= 0xFFC3:
            height, width = struct.unpack(">HH", data[at + 5:at + 9])
            return width, height
        at += 2 + length
    raise ValueError("no frame header")


class TimelineCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = Store(self.root / "server.db")
        self.addCleanup(self.store.close)
        self.archive = Archive(self.root)
        self.store.add_job("acme")
        self.one, _ = self.store.pair(self.store.invite("acme"), "laptop", "linux")

    def index(self, client, track, start, size=100, ended=None):
        name = ring.segment_name(track, start)
        self.store.record_segment(client.id, client.job, name, track, start, size, "0" * 64,
                                  ended=ended)
        return name


class Stretches(TimelineCase):
    def spans(self):
        """The start and the end of each stretch of the job."""
        return [(found["start"], found["end"]) for found in timeline.stretches(self.store, "acme")]

    def test_segments_without_a_gap_are_one_stretch(self):
        for step in range(3):
            self.index(self.one, "v", T0 + 300 * step, size=1000)
            self.index(self.one, "a", T0 + 300 * step, size=10)
        self.assertEqual(timeline.stretches(self.store, "acme"), [{
            "client": self.one.id, "start": T0, "end": T0 + 900,
            "video_bytes": 3000, "video_deleted": 0, "audio_bytes": 30}])

    def test_pictures_that_were_deleted_are_counted_apart_from_those_that_are_kept(self):
        """The keeping pass deletes the file of an old picture and leaves its row, so that
        the stretch is still shown. What a stretch holds is what the archive holds now."""
        for step in range(4):
            self.index(self.one, "v", T0 + 300 * step, size=1000 + step)
            self.index(self.one, "a", T0 + 300 * step, size=10)

        def sizes():
            found = timeline.stretches(self.store, "acme")
            self.assertEqual([(stretch["start"], stretch["end"]) for stretch in found],
                             [(T0, T0 + 1200)], "the stretch is shown as before")
            return tuple(found[0].get(key) for key in ("video_bytes", "video_deleted",
                                                       "audio_bytes"))

        def keep_from(start):
            """A pass that deletes the pictures of the periods before the one at `start`."""
            retention.prune(self.store, self.archive, 1, start + 86400)

        self.assertEqual(sizes(), (4006, 0, 40), "none was deleted")
        keep_from(T0 + 600)
        self.assertEqual(sizes(), (1002 + 1003, 1000 + 1001, 40), "the two oldest were")
        keep_from(T0 + 1200)
        self.assertEqual(sizes(), (0, 4006, 40), "all four were")
        # A picture that is delivered again has a file again.
        self.index(self.one, "v", T0 + 300, size=700)
        self.assertEqual(sizes(), (700, 4006 - 1001, 40))

    def test_a_missing_period_starts_a_new_stretch(self):
        self.index(self.one, "v", T0)
        self.index(self.one, "v", T0 + 600)
        got = timeline.stretches(self.store, "acme")
        self.assertEqual([(s["start"], s["end"]) for s in got],
                         [(T0, T0 + 300), (T0 + 600, T0 + 900)])

    def test_a_file_opened_a_few_seconds_into_its_period_continues_the_stretch(self):
        """A writer opens the next file at the first key frame after the clock passed the
        period, so real segments are named some seconds late: up to five and a moment with
        the recorder's default distance of key frames."""
        for start in (T0, T0 + 303, T0 + 602):
            self.index(self.one, "v", start)
            self.index(self.one, "a", start)
        [stretch] = timeline.stretches(self.store, "acme")
        self.assertEqual((stretch["start"], stretch["end"]), (T0, T0 + 900))

    def test_a_file_opened_later_than_that_begins_a_new_stretch(self):
        self.index(self.one, "v", T0)
        self.index(self.one, "v", T0 + 300 + timeline.LATE_SECONDS)
        self.assertEqual(len(timeline.stretches(self.store, "acme")), 1)
        self.index(self.one, "v", T0 + 600 + timeline.LATE_SECONDS + 1)
        got = timeline.stretches(self.store, "acme")
        self.assertEqual([(s["start"], s["end"]) for s in got],
                         [(T0, T0 + 600), (T0 + 600 + timeline.LATE_SECONDS + 1, T0 + 900)])

    def test_a_recording_that_began_within_a_period_joins_the_next_period(self):
        self.index(self.one, "v", T0 + 143)
        self.index(self.one, "v", T0 + 300)
        [stretch] = timeline.stretches(self.store, "acme")
        self.assertEqual((stretch["start"], stretch["end"]), (T0 + 143, T0 + 600))

    def test_two_recordings_within_one_period_whose_ends_are_not_known_are_one_stretch(self):
        self.index(self.one, "v", T0 + 10)
        self.index(self.one, "v", T0 + 200)
        [stretch] = timeline.stretches(self.store, "acme")
        self.assertEqual((stretch["start"], stretch["end"]), (T0 + 10, T0 + 300))

    def test_a_stretch_ends_where_its_last_file_was_last_written(self):
        for track in "va":
            self.index(self.one, track, T0, ended=T0 + 300)
        self.index(self.one, "v", T0 + 300, ended=T0 + 530)    # the recorder was stopped here
        self.index(self.one, "a", T0 + 300, ended=T0 + 531)
        self.assertEqual(self.spans(), [(T0, T0 + 531)],
                         "the later of the picture's end and the sound's")

    def test_an_unbroken_recording_whose_ends_are_known_is_one_stretch(self):
        """Each file is named two or three seconds into its period and is written until the
        next one is opened, the sound's a second apart from the picture's."""
        starts = (T0, T0 + 303, T0 + 602)
        for start, following in zip(starts, starts[1:] + (T0 + 901,)):
            self.index(self.one, "v", start, ended=following)
            self.index(self.one, "a", start - 1 if start > T0 else start, ended=following - 1)
        self.assertEqual(self.spans(), [(T0, T0 + 901)])

    def test_a_recorder_stopped_and_started_again_within_a_period_is_two_stretches(self):
        self.index(self.one, "v", T0 + 10, ended=T0 + 100)
        self.index(self.one, "v", T0 + 200, ended=T0 + 290)
        self.assertEqual(self.spans(), [(T0 + 10, T0 + 100), (T0 + 200, T0 + 290)])

    def test_a_file_continues_the_one_before_until_the_late_seconds_after_its_known_end(self):
        self.index(self.one, "v", T0, ended=T0 + 100)
        self.index(self.one, "v", T0 + 100 + timeline.LATE_SECONDS, ended=T0 + 150)
        self.assertEqual(self.spans(), [(T0, T0 + 150)])
        self.index(self.one, "v", T0 + 150 + timeline.LATE_SECONDS + 1, ended=T0 + 200)
        self.assertEqual(self.spans(),
                         [(T0, T0 + 150), (T0 + 150 + timeline.LATE_SECONDS + 1, T0 + 200)])

    def test_sound_that_ended_early_does_not_break_the_stretch_of_the_picture(self):
        self.index(self.one, "v", T0, ended=T0 + 303)
        self.index(self.one, "a", T0 + 2, ended=T0 + 40)       # its writer ended early
        self.index(self.one, "v", T0 + 303, ended=T0 + 600)
        self.assertEqual(self.spans(), [(T0, T0 + 600)])

    def test_a_stretch_ends_with_the_sound_where_the_sound_begins_first_and_ends_last(self):
        """The picture's file and the sound's are named a second or two apart, so they are
        counted one after the other. The later of them to begin may be the earlier to end,
        and the end of the stretch does not move back for it."""
        for start in (T0, T0 + 300):
            self.index(self.one, "a", start + 1, ended=start + 304)
            self.index(self.one, "v", start + 3, ended=start + 302)
        self.assertEqual(self.spans(), [(T0 + 1, T0 + 604)])

    def test_the_ends_one_computer_reported_do_not_count_for_another(self):
        two, _ = self.store.pair(self.store.invite("acme"), "desktop", "windows")
        self.index(self.one, "v", T0, ended=T0 + 100)
        self.index(self.one, "v", T0 + 3000, ended=T0 + 3100)
        self.index(two, "v", T0 + 300, ended=T0 + 400)
        got = timeline.stretches(self.store, "acme")
        self.assertEqual([(s["client"], s["start"], s["end"]) for s in got],
                         [(self.one.id, T0, T0 + 100), (two.id, T0 + 300, T0 + 400),
                          (self.one.id, T0 + 3000, T0 + 3100)])

    def test_where_one_end_is_known_and_the_other_is_not(self):
        # A file whose end is not known may have been written until its period ended, so
        # what begins within that period continues it; the known end that follows counts.
        self.index(self.one, "v", T0)
        self.index(self.one, "v", T0 + 200, ended=T0 + 250)
        self.assertEqual(self.spans(), [(T0, T0 + 250)])
        # After a known end, a file of an unknown end is a new stretch like any other.
        self.index(self.one, "v", T0 + 300)
        self.assertEqual(self.spans(), [(T0, T0 + 250), (T0 + 300, T0 + 600)])
        # A file that is known to have run past the period counts beside an unknown end.
        self.index(self.one, "v", T0 + 900, ended=T0 + 1203)
        self.index(self.one, "a", T0 + 902)
        self.assertEqual(self.spans()[2:], [(T0 + 900, T0 + 1203)])

    def test_each_computer_has_its_own_stretches_and_a_range_narrows_them(self):
        two, _ = self.store.pair(self.store.invite("acme"), "desktop", "windows")
        self.index(self.one, "v", T0)
        self.index(two, "v", T0 + 300)
        self.index(two, "a", T0 + 3000)
        got = timeline.stretches(self.store, "acme")
        self.assertEqual([(s["client"], s["start"]) for s in got],
                         [(self.one.id, T0), (two.id, T0 + 300), (two.id, T0 + 3000)])
        got = timeline.stretches(self.store, "acme", start=T0 + 300, end=T0 + 600)
        self.assertEqual([(s["client"], s["start"]) for s in got], [(two.id, T0 + 300)])
        self.assertEqual(timeline.stretches(self.store, "acme", start=T0 + 9000), [])


class ReportedEnds(unittest.TestCase):
    """What the server believes of the end that a client reports for a segment."""

    def reported(self, start, said):
        try:
            return timeline.reported_end(start, said)
        except Exception as error:
            self.fail(f"a text of {len(said)} characters that begins {said[:16]!r} raised "
                      f"{error!r}")

    def test_a_text_that_is_longer_than_a_time_is_no_end(self):
        """Python refuses to read a number from more than a few thousand digits, so a text
        of that length must not reach the conversion."""
        self.assertIsNone(self.reported(T0, "9" * 5000))
        self.assertIsNone(self.reported(T0, str(T0 + 5).zfill(4301)))

    def test_twelve_digits_are_judged_by_the_range_and_thirteen_are_not(self):
        # The period that begins here reaches from the last numbers of twelve digits to
        # the first of thirteen, so the same range would take both.
        start = 999_999_999_990
        self.assertEqual(ring.period_end(start), 1_000_000_000_200)
        self.assertEqual(self.reported(start, "999999999999"), 999_999_999_999)
        self.assertIsNone(self.reported(start, "1000000000000"))
        self.assertIsNone(self.reported(start, "999999999989"), "it lies before the start")
        self.assertIsNone(self.reported(100_000_000_200, "999999999999"),
                          "it lies long after the period")

    def test_a_digit_that_is_no_ascii_digit_is_no_end(self):
        """A superscript two is a digit as `str.isdigit` sees it, and `int` refuses it."""
        self.assertTrue("\N{SUPERSCRIPT TWO}".isdigit())
        self.assertIsNone(self.reported(T0, "\N{SUPERSCRIPT TWO}"))
        self.assertIsNone(self.reported(T0, f"{T0 + 5}\N{SUPERSCRIPT TWO}"))
        self.assertEqual(self.reported(T0, str(T0 + 5)), T0 + 5)


class EndsOfDeliveries(TimelineCase):
    """A segment that is delivered with an end that is no time, through the listener."""

    NAME = ring.segment_name("v", T0)

    def setUp(self):
        super().setUp()
        self.client, self.token = self.store.pair(self.store.invite("acme"), "tower", "linux")
        self.server = make_server(Service(self.store, self.archive, "owner"))
        self.addCleanup(self.server.server_close)
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(self.server.shutdown)

    def deliver(self, data, ended=None):
        """Deliver `data` in one piece as the picture segment that begins at `T0`, with
        `ended` as the header's value. Returns the status and the answer."""
        headers = {"Authorization": f"Bearer {self.token}",
                   "Content-Range": f"bytes 0-{len(data) - 1}/{len(data)}",
                   "X-JobOS-SHA256": hashlib.sha256(data).hexdigest()}
        if ended is not None:
            headers["X-JobOS-Ended"] = ended
        connection = http.client.HTTPConnection(*self.server.server_address[:2], timeout=30)
        self.addCleanup(connection.close)
        connection.request("PUT", f"/v1/segments/{self.NAME}", body=data, headers=headers)
        response = connection.getresponse()
        return response.status, json.loads(response.read())

    def test_an_end_that_is_no_time_costs_the_delivery_nothing(self):
        recorded = b"recorded" * 100
        without = self.deliver(recorded)
        self.assertEqual(without, (201, {"complete": True, "received": len(recorded)}))
        cases = ("9" * 5000, "1000000000000", "\N{SUPERSCRIPT TWO}",
                 f"{T0 + 5}\N{SUPERSCRIPT TWO}")
        for index, said in enumerate(cases):
            with self.subTest(said=said[:16], length=len(said)):
                # Other bytes each time, so that every case is a delivery of its own.
                data = recorded + bytes([index])
                self.assertEqual(self.deliver(data, ended=said),
                                 (201, {"complete": True, "received": len(data)}),
                                 "it is answered as a delivery without the header")
                self.assertEqual(
                    self.archive.path("acme", self.client.id, self.NAME).read_bytes(), data)
                row = self.store.segment(self.client.id, self.NAME)
                self.assertIsNotNone(row, "the file is in the archive and has no row")
                self.assertEqual((row["bytes"], row["ended"]), (len(data), None))
        # An end that can be true is kept as before.
        self.assertEqual(self.deliver(recorded + b"last", ended=str(T0 + 170))[0], 201)
        self.assertEqual(self.store.segment(self.client.id, self.NAME)["ended"], T0 + 170)


class CuttingProgram(unittest.TestCase):
    """Which program cuts a picture. Nothing is started here."""

    def test_a_picture_is_cut_by_the_ffmpeg_that_was_found(self):
        """On Windows that need not be one the system finds by its name."""
        ran = mock.Mock(return_value=subprocess.CompletedProcess([], 0, b"picture", b""))
        with mock.patch.object(timeline.programs, "find", lambda name: f"/found/{name}"), \
                mock.patch.object(timeline.subprocess, "run", ran):
            self.assertEqual(timeline.cut_frame(Path("v.mkv"), 2.0, None, "ffmpeg"), b"picture")
        self.assertEqual(ran.call_args.args[0][0], "/found/ffmpeg")

    def test_an_ffmpeg_that_is_not_found_is_started_by_its_name_and_said_to_be_missing(self):
        with mock.patch.object(timeline.programs, "find", lambda name: None), \
                mock.patch.object(timeline.subprocess, "run",
                                  side_effect=FileNotFoundError) as ran, \
                self.assertRaises(timeline.TimelineError) as caught:
            timeline.cut_frame(Path("v.mkv"), 0.0, None, "ffmpeg")
        self.assertEqual(caught.exception.code, "no_ffmpeg")
        self.assertEqual(ran.call_args.args[0][0], "ffmpeg")

    def test_ffmpeg_is_told_what_kind_of_file_a_segment_is(self):
        """It is given the file as every program that reads an archived file is given it,
        and is not left to find out what the file holds."""
        ran = mock.Mock(return_value=subprocess.CompletedProcess([], 0, b"picture", b""))
        with mock.patch.object(timeline.programs, "find", lambda name: None), \
                mock.patch.object(timeline.subprocess, "run", ran):
            timeline.cut_frame(Path("v.mkv"), 2.0, 160, "ffmpeg")
        command = ran.call_args.args[0]
        at = command.index("-i")
        self.assertEqual(command[at - 4:at + 2], ffmpeg_input(Path("v.mkv")), command)
        self.assertEqual(command[at - 4:at],
                         ["-f", "matroska", "-protocol_whitelist", "file"], command)
        self.assertEqual(command.count("-i"), 1, "a segment is the one input of its run")
        self.assertEqual(command[at - 6:at - 4], ["-ss", "2.000"],
                         "the moment is looked for in the input, before it is decoded")


class WithoutACut(TimelineCase):
    """Answers that are given before a picture is cut. They need no ffmpeg."""

    def test_a_moment_after_the_end_of_a_deleted_file_was_not_recorded(self):
        """The server deleted the file, and the file had ended before the moment, as its
        client said: there never was a picture of that moment, kept or not."""
        name = self.index(self.one, "v", T0, ended=T0 + 40)
        retention.prune(self.store, self.archive, 1, T0 + 3 * 86400)
        self.assertIsNotNone(self.store.segment(self.one.id, name)["pruned_at"])
        with mock.patch.object(timeline, "cut_frame") as cut:
            for at, code in ((T0 + 2, "not_kept"), (T0 + 40, "not_kept"),
                             (T0 + 41, "no_picture"), (T0 + 200, "no_picture")):
                with self.assertRaises(timeline.TimelineError) as caught:
                    timeline.frame(self.store, self.archive, "acme", at)
                self.assertEqual(caught.exception.code, code, at - T0)
            cut.assert_not_called()
        self.assertIn("stopped", str(caught.exception))


class NamedClients(TimelineCase):
    """What `clients` may be where a moment is asked for. Nothing is cut here."""

    def raised(self, call, *args):
        """The error that the call ends with, None when it ends with none."""
        try:
            call(*args)
        except Exception as error:
            return error
        return None

    def test_a_bare_text_is_refused_as_a_fault_of_the_caller(self):
        """A text is a collection too, of its letters, and `in` asks of it whether an
        identifier is a part of the text. So one text that holds two identifiers would
        choose both of their clients."""
        two, _ = self.store.pair(self.store.invite("acme"), "desktop", "windows")
        self.index(self.one, "v", T0)
        self.index(two, "v", T0)
        texts = (self.one.id, f"{self.one.id} {two.id}", "c_", "")
        with mock.patch.object(timeline, "cut_frame", return_value=b"picture") as cut:
            for text in texts:
                # At a moment that was recorded, and at one that was not.
                for at in (T0 + 2, T0 + 5000):
                    with self.subTest(text=text, at=at - T0):
                        error = self.raised(timeline.holding, self.store, "acme", at, text)
                        self.assertIsInstance(error, TypeError)
                        self.assertIn("a collection of client identifiers", str(error))
                        error = self.raised(timeline.frame, self.store, self.archive, "acme",
                                            at, text)
                        self.assertIsInstance(error, TypeError)
            cut.assert_not_called()

    def test_a_list_of_one_chooses_that_client(self):
        two, _ = self.store.pair(self.store.invite("acme"), "desktop", "windows")
        name = self.index(self.one, "v", T0)
        self.index(two, "v", T0)
        for client in (self.one, two):
            with self.subTest(client=client.name):
                found = timeline.holding(self.store, "acme", T0 + 2, [client.id])
                self.assertEqual([(segment["client"], segment["name"]) for segment in found],
                                 [(client.id, name)])
                with mock.patch.object(timeline, "cut_frame", return_value=b"picture") as cut:
                    self.assertEqual(timeline.frame(self.store, self.archive, "acme", T0 + 2,
                                                    [client.id]), b"picture")
                self.assertEqual(cut.call_args.args[0],
                                 self.archive.path("acme", client.id, name))
        # Any other collection of identifiers is taken as before.
        for clients in ((two.id,), {two.id}, frozenset([two.id]), [self.one.id, two.id][1:]):
            found = timeline.holding(self.store, "acme", T0 + 2, clients)
            self.assertEqual([segment["client"] for segment in found], [two.id])


@needs_ffmpeg
class Frames(TimelineCase):
    def video(self, client, start, seconds=4, source="testsrc", ended=None, hole=None):
        """An archived video segment of `seconds`, 320 by 240, made here. `ended` is the end
        that its client reported, if it reported one. Between the two seconds `hole` it has no
        picture."""
        name = self.index(client, "v", start, ended=ended)
        path = self.archive.path("acme", client.id, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i",
                        f"{source}=size=320x240:rate=5", "-t", str(seconds),
                        *(("-vf", "select='lte(t,{})+gte(t,{})'".format(*hole)) if hole else ()),
                        "-c:v", "libx264", "-preset", "ultrafast", "-g", "5", str(path)],
                       check=True)
        return path

    def frame(self, at, **more):
        return timeline.frame(self.store, self.archive, "acme", at, ffmpeg=FFMPEG, **more)

    def refused(self, code, at, **more):
        with self.assertRaises(timeline.TimelineError) as caught:
            self.frame(at, **more)
        self.assertEqual(caught.exception.code, code)
        return caught.exception

    def test_the_screen_at_a_moment_is_a_jpeg_of_the_recorded_size(self):
        self.video(self.one, T0)
        picture = self.frame(T0 + 2)
        self.assertEqual(picture[:2], b"\xff\xd8")
        self.assertEqual(jpeg_size(picture), (320, 240))

    def test_a_width_scales_the_picture(self):
        self.video(self.one, T0)
        self.assertEqual(jpeg_size(self.frame(T0 + 1, width=160)), (160, 120))

    def test_pictures_differ_from_moment_to_moment(self):
        self.video(self.one, T0)
        self.assertNotEqual(self.frame(T0), self.frame(T0 + 3))

    def test_no_picture_where_nothing_was_recorded(self):
        self.video(self.one, T0)
        error = self.refused("no_picture", T0 - 60)    # before the recording
        self.assertIn("nothing was recorded", str(error))
        error = self.refused("no_picture", T0 + 900)   # long after it
        self.assertIn("nothing was recorded", str(error))
        error = self.refused("no_picture", T0 + 100)   # the file ended after four seconds
        self.assertIn("stopped", str(error))
        error = self.refused("no_picture", T0 + 300)   # the next period, never recorded
        self.assertIn("stopped", str(error))

    def test_a_file_that_is_a_script_for_ffmpeg_gives_no_picture_of_another_recording(self):
        """A paired computer decides what bytes its segments hold. Left to find out what a
        file is, ffmpeg takes this one for a list of files and cuts its picture from the
        recording that the list names."""
        real = self.video(self.one, T0 + 3000)
        script = self.archive.path("acme", self.one.id, self.index(self.one, "v", T0))
        self.assertEqual(script.parent, real.parent, "the file that is named lies beside it")
        script.write_text(f"ffconcat version 1.0\nfile '{real.name}'\n", encoding="utf-8")
        picture = timeline.cut_frame(script, 1.0, None, FFMPEG)
        self.assertEqual(len(picture), 0, "a picture came back, cut from the file that is named")
        self.refused("no_picture", T0 + 1)
        self.assertEqual(self.frame(T0 + 3001)[:2], b"\xff\xd8", "a recording is cut as before")

    def test_a_moment_just_after_a_period_began_is_in_the_file_of_the_period_before(self):
        """The file of the old period goes on until the new one is opened, here for a whole
        period and three seconds."""
        self.video(self.one, T0, seconds=303, source="testsrc")
        self.video(self.one, T0 + 303, source="smptebars")
        just_after = self.frame(T0 + 302)
        self.assertEqual(just_after[:2], b"\xff\xd8")
        self.assertNotEqual(just_after, self.frame(T0 + 303), "not the new file's picture")
        self.assertEqual(just_after, self.frame(T0 + 302, clients=[self.one.id]))

    def test_a_moment_between_two_files_gets_the_first_picture_of_the_later_one(self):
        self.video(self.one, T0, seconds=4, source="testsrc")
        self.video(self.one, T0 + 6, source="smptebars")
        self.assertEqual(self.frame(T0 + 5), self.frame(T0 + 6))
        # And so does a moment shortly before a recording began at all.
        self.video(self.one, T0 + 3000, source="smptebars")
        self.assertEqual(self.frame(T0 + 3000 - timeline.LATE_SECONDS), self.frame(T0 + 3000))
        self.refused("no_picture", T0 + 3000 - timeline.LATE_SECONDS - 1)

    def test_in_a_hole_of_a_film_there_is_no_picture_of_the_moment(self):
        """A computer that is fully at work can leave its recorder without a turn for a minute. The
        first picture behind that shows another moment than the one that is asked for."""
        self.video(self.one, T0, seconds=70, ended=T0 + 70, hole=(10, 60))
        before, behind = self.frame(T0 + 10), self.frame(T0 + 60)
        self.assertNotEqual(before, behind)
        for at in (T0 + 11, T0 + 10.001, T0 + 30, T0 + 55, T0 + 55.0):
            self.assertEqual(str(self.refused("no_picture", at)),
                             "nothing was recorded for this job at that moment", at - T0)
        # A picture that comes a little later than the others is no sign of a hole.
        for at in (T0 + 55.001, T0 + 56, T0 + 59.999):
            self.assertEqual(self.frame(at), behind, at - T0)
        for at in (T0 + 70, T0 + 71):
            self.assertIn("stopped", str(self.refused("no_picture", at)), "that is its end")

    def test_a_recorder_that_has_its_turns_makes_no_such_hole(self):
        """While nothing changes it writes the last picture again after a second. A program that
        fails to read the screen is started again after two, and has a second to show something. The
        pictures wait for a second for each new window of a browser, and two can come in a row."""
        for longest in (3 * shared.REPEAT_SECONDS,
                        shared.REPEAT_SECONDS + 2 * front.HOLD_SECONDS):
            self.assertLess(longest, timeline.BEHIND_SECONDS - 1)

    def test_the_later_of_two_recordings_in_a_period_covers_its_own_moments(self):
        self.video(self.one, T0, source="testsrc")
        self.video(self.one, T0 + 100, source="smptebars")
        early, late = self.frame(T0 + 1), self.frame(T0 + 101)
        self.assertNotEqual(early, late)
        self.refused("no_picture", T0 + 50)   # between the two

    def test_two_computers_at_one_moment_have_to_be_told_apart(self):
        two, _ = self.store.pair(self.store.invite("acme"), "desktop", "windows")
        self.video(self.one, T0, source="testsrc")
        self.video(two, T0, source="smptebars")
        error = self.refused("several_clients", T0 + 1)
        self.assertEqual(error.more["clients"], sorted([self.one.id, two.id]))
        self.assertNotEqual(self.frame(T0 + 1, clients=[self.one.id]),
                            self.frame(T0 + 1, clients=[two.id]))

    def test_a_computer_that_had_stopped_before_the_moment_does_not_have_to_be_told_apart(self):
        """One computer stopped a minute before the moment and said so, and the other was
        recording: there is one screen to show."""
        two, _ = self.store.pair(self.store.invite("acme"), "desktop", "windows")
        self.video(self.one, T0, source="testsrc", ended=T0 + 4)
        self.video(two, T0 + 62, source="smptebars", ended=T0 + 66)
        picture = self.frame(T0 + 64)
        self.assertEqual(picture[:2], b"\xff\xd8")
        self.assertEqual(picture, self.frame(T0 + 64, clients=[two.id]))
        self.assertIn("stopped", str(self.refused("no_picture", T0 + 64, clients=[self.one.id])))

    def test_a_computer_whose_end_is_not_known_may_have_recorded_at_the_moment(self):
        """An older client reports no end, and an end that cannot be true is not kept."""
        two, _ = self.store.pair(self.store.invite("acme"), "desktop", "windows")
        self.video(self.one, T0, source="testsrc")
        self.video(two, T0 + 62, source="smptebars", ended=T0 + 66)
        error = self.refused("several_clients", T0 + 64)
        self.assertEqual(error.more["clients"], sorted([self.one.id, two.id]))

    def test_one_computer_that_had_stopped_before_the_moment_has_no_picture_of_it(self):
        self.video(self.one, T0, ended=T0 + 4)
        with mock.patch.object(timeline, "cut_frame", return_value=b"") as cut:
            self.assertIn("stopped", str(self.refused("no_picture", T0 + 5)))
            self.assertIn("stopped", str(self.refused("no_picture", T0 + 64)))
            cut.assert_not_called()
            # The second in which the file was last written may hold a picture still.
            self.refused("no_picture", T0 + 4)
            self.assertEqual(cut.call_count, 1)
        self.assertEqual(self.frame(T0 + 3)[:2], b"\xff\xd8")

    def test_a_computer_that_stopped_and_began_again_just_after_the_moment_shows_that(self):
        self.video(self.one, T0, source="testsrc", ended=T0 + 4)
        again = T0 + 6 + timeline.LATE_SECONDS
        self.video(self.one, again, source="smptebars", ended=again + 4)
        self.assertEqual(self.frame(T0 + 6), self.frame(again),
                         "the first picture of the file that began within the late seconds")
        self.assertNotEqual(self.frame(T0 + 6), self.frame(T0 + 3))
        self.refused("no_picture", T0 + 5)      # the late seconds and one more before it

    def test_the_pairings_of_one_computer_are_looked_through_together(self):
        """A computer that was paired anew has its earlier recordings under another
        identifier. Whoever asks for the computer names all of them."""
        again, _ = self.store.pair(self.store.invite("acme"), "laptop", "linux")
        other, _ = self.store.pair(self.store.invite("acme"), "desktop", "windows")
        self.video(self.one, T0, source="testsrc")
        self.video(again, T0 + 3000, source="smptebars")
        self.video(other, T0, source="smptebars")
        self.video(other, T0 + 3000, source="testsrc")
        both = [self.one.id, again.id]
        self.assertEqual(self.frame(T0 + 1, clients=both),
                         self.frame(T0 + 1, clients=[self.one.id]))
        self.assertEqual(self.frame(T0 + 3001, clients=both),
                         self.frame(T0 + 3001, clients=[again.id]))
        self.assertNotEqual(self.frame(T0 + 3001, clients=both),
                            self.frame(T0 + 3001, clients=[other.id]))
        self.refused("no_picture", T0 + 3001, clients=[self.one.id])
        # Where two of them recorded around one moment, only an identifier decides.
        self.video(again, T0 + 100)
        error = self.refused("several_clients", T0 + 101, clients=both)
        self.assertEqual(error.more["clients"], sorted(both))

    def test_the_owner_names_one_pairing_or_several(self):
        again, _ = self.store.pair(self.store.invite("acme"), "laptop", "linux")
        other, _ = self.store.pair(self.store.invite("acme"), "desktop", "windows")
        self.video(self.one, T0, source="testsrc")
        self.video(again, T0 + 3000, source="smptebars")
        self.video(other, T0 + 3000, source="testsrc")
        server = make_server(Service(self.store, self.archive, "owner", ffmpeg=FFMPEG))
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(server.shutdown)

        def get(query):
            connection = http.client.HTTPConnection(*server.server_address[:2], timeout=30)
            self.addCleanup(connection.close)
            connection.request("GET", f"/v1/owner/jobs/acme/frame?{query}",
                               headers={"Authorization": "Bearer owner"})
            response = connection.getresponse()
            return response.status, response.read()

        both = f"client={self.one.id}&client={again.id}"
        self.assertEqual(get(f"at={T0 + 1}&{both}"),
                         (200, self.frame(T0 + 1, clients=[self.one.id])))
        self.assertEqual(get(f"at={T0 + 3001}&{both}"),
                         (200, self.frame(T0 + 3001, clients=[again.id])))
        self.assertEqual(get(f"at={T0 + 3001}&client={other.id}"),
                         (200, self.frame(T0 + 3001, clients=[other.id])))
        status, body = get(f"at={T0 + 3001}")
        self.assertEqual((status, json.loads(body)["error"]), (409, "several_clients"))

    def test_a_moment_whose_picture_was_deleted_is_not_kept(self):
        self.video(self.one, T0)
        self.video(self.one, T0 + 300, source="smptebars")
        # The first of the two files is older than the server keeps video.
        now = T0 + ring.PERIOD + 86400 + 10
        self.assertEqual(retention.prune(self.store, self.archive, 1, now)[0], 1)
        error = self.refused("not_kept", T0 + 2)
        self.assertIn("no longer kept", str(error))
        self.assertIn("keep_video_days", str(error))
        # The file that was being written at the moment is the one that counts, also where
        # a later one that is kept begins within the late seconds.
        self.refused("not_kept", T0 + 299)
        self.assertEqual(self.frame(T0 + 301)[:2], b"\xff\xd8")
        self.assertIn("nothing was recorded", str(self.refused("no_picture", T0 - 60)))
        self.assertEqual([(s["start"], s["end"]) for s in timeline.stretches(self.store, "acme")],
                         [(T0, T0 + 600)], "the stretch is shown as before")

    def test_a_missing_ffmpeg_is_said_plainly(self):
        self.video(self.one, T0)
        with self.assertRaises(timeline.TimelineError) as caught:
            timeline.frame(self.store, self.archive, "acme", T0 + 1,
                           ffmpeg=str(self.root / "no-such-program"))
        self.assertEqual(caught.exception.code, "no_ffmpeg")

    def test_the_owner_gets_stretches_and_pictures_over_http(self):
        self.video(self.one, T0)
        server = make_server(Service(self.store, self.archive, "owner", ffmpeg=FFMPEG))
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(server.shutdown)

        def get(path, token="owner"):
            connection = http.client.HTTPConnection(*server.server_address[:2], timeout=30)
            self.addCleanup(connection.close)
            connection.request("GET", path, headers={"Authorization": f"Bearer {token}"})
            response = connection.getresponse()
            return response.status, response.getheader("Content-Type"), response.read()

        status, kind, body = get("/v1/owner/jobs/acme/timeline")
        self.assertEqual((status, kind), (200, "application/json"))
        self.assertEqual(json.loads(body)["stretches"][0]["start"], T0)

        status, kind, body = get(f"/v1/owner/jobs/acme/frame?at={T0 + 1}&width=160")
        self.assertEqual((status, kind), (200, "image/jpeg"))
        self.assertEqual(jpeg_size(body), (160, 120))

        for path, expected in ((f"/v1/owner/jobs/acme/frame?at={T0 + 200}", (404, "no_picture")),
                               ("/v1/owner/jobs/acme/frame", (400, "bad_query")),
                               (f"/v1/owner/jobs/acme/frame?at={T0}&width=9", (400, "bad_query")),
                               (f"/v1/owner/jobs/nowhere/frame?at={T0}", (404, "no_job"))):
            status, kind, body = get(path)
            self.assertEqual((status, json.loads(body)["error"]), expected, path)
        status, _, _ = get(f"/v1/owner/jobs/acme/frame?at={T0 + 1}", token="wrong")
        self.assertEqual(status, 401)


if __name__ == "__main__":
    unittest.main()
