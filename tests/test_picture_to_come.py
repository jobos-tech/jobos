"""What is said of a moment whose sound is on the server already and whose picture is not
(`timeline.absent`). A computer sends the sound of a period first, and says in its reports which
file its recorder has open and how many wait."""

import contextlib
import io
import json
import os
import tempfile
import time
import unittest
from unittest import mock

from jobos import cli, paths, ring
from jobos.server import page, play, run, timeline
from jobos.server.store import Store
from tests.test_page2_bars import DAY, Driven, clock
from tests.test_page3_playing import PLAYER
from tests.test_page_browser import chrome
from tests.test_server_timeline import T0, TimelineCase

COMES = "the picture of that moment is on its way and has not arrived yet"
HELD = ("the picture of that moment is still on the computer that recorded it, and comes once that "
        "computer is on again and reaches the server")
STOPPED = "the recording had stopped by that moment"
NOTHING = "nothing was recorded for this job at that moment"
MOMENT = T0 + 100


def report(open_=T0, waiting=0, gate="recording", **more):
    """The report of a computer whose recorder has the picture file open that began at `open_`."""
    name = None if open_ is None else ring.segment_name("v", open_)
    return {"paused": gate == "paused", "waiting": waiting, "recorder": {
        "video": {"state": "running"}, "audio": {"state": "running"}, "capture": {"gate": gate},
        "writing": {"v": name, "a": None}, **more}}


class ToCome(TimelineCase):
    def setUp(self):
        super().setUp()
        self.now = T0 + 120
        self.store.clock = lambda: self.now

    def said(self, at=MOMENT, clients=None):
        """What each of the functions that give a picture says of the moment, which is the same:
        whether it is still to come, whether from a computer that is silent, and the sentence."""
        found = set()
        for ask in (lambda: timeline.holding(self.store, "acme", at, clients),
                    lambda: timeline.frame(self.store, self.archive, "acme", at, clients),
                    lambda: play.recording(self.store, self.archive, "acme", at, clients)):
            with self.assertRaises(timeline.TimelineError) as caught:
                ask()
            self.assertEqual(caught.exception.code, "no_picture")
            more = caught.exception.more
            found.add((more.get("coming", False), more.get("held", False), str(caught.exception)))
        [(coming, held, sentence)] = found
        self.assertEqual((coming, held), (sentence in (COMES, HELD), sentence == HELD))
        return sentence

    def reports(self, *said, at=None, client=None, **more):
        """Have the computer report at the moment `at`, or else now."""
        now, self.now = self.now, self.now if at is None else at
        self.store.report((client or self.one).id, said[0] if said else report(**more))
        self.now = now

    def test_while_the_recorder_has_the_file_open_and_until_it_is_here(self):
        self.assertEqual(self.said(), NOTHING)
        self.reports()
        self.assertEqual(self.said(), COMES)
        for self.now, found in ((T0 + 299, COMES), (T0 + 120 + timeline.SILENT_SECONDS, COMES),
                                (T0 + 121 + timeline.SILENT_SECONDS, HELD), (T0 + 86400, HELD)):
            self.assertEqual(self.said(), found, "a computer can be off before it has sent it")
        self.reports()
        self.assertEqual(self.said(), COMES, "it is on again")
        self.index(self.one, "v", T0, ended=T0 + 60)
        self.reports(open_=None)
        self.assertEqual(self.said(), STOPPED)

    def test_the_file_is_one_that_can_hold_the_moment(self):
        """A film can begin some seconds after the moment, and go on for some after its period."""
        late = timeline.LATE_SECONDS
        self.now = T0 + 3600
        self.reports(open_=T0 + 20)
        for at, found in ((T0 + 20 - late - 1, NOTHING), (T0 + 20 - late, COMES),
                          (T0 + 299 + late, COMES), (T0 + 300 + late, NOTHING)):
            self.assertEqual(self.said(at), found, at - T0)

    def test_for_two_minutes_after_the_sound_has_arrived(self):
        """As where the report was made between the end of the film and its delivery: it names the
        next file, and that nothing waits."""
        self.now = T0 + 320
        self.reports(open_=T0 + 303)
        self.index(self.one, "a", T0 + 1, ended=T0 + 303)
        for at, found in ((T0 - timeline.LATE_SECONDS, NOTHING),
                          (T0 + 1 - timeline.LATE_SECONDS, COMES), (T0 + 303, COMES)):
            self.assertEqual(self.said(at), found, at - T0)
        self.now += 119
        self.assertEqual(self.said(), COMES)
        self.now += 1
        self.assertEqual(self.said(), NOTHING)

    def test_a_sound_whose_end_is_not_known_reaches_the_end_of_its_period(self):
        self.now = T0 + 320
        self.index(self.one, "a", T0)
        late = timeline.LATE_SECONDS
        self.assertEqual([self.said(at) for at in (T0 + 299 + late, T0 + 300 + late)],
                         [COMES, NOTHING])

    def test_of_a_computer_that_has_been_silent_for_a_month_nothing_is_to_come(self):
        """Nobody knows whether it is there at all by then, or has been set up anew."""
        self.index(self.one, "a", T0, ended=T0 + 303)
        month = timeline.KEPT_DAYS * 86400
        for open_, waiting in ((T0, 0), (None, 7)):
            with self.subTest(open_=open_, waiting=waiting):
                self.now = since = T0 + 500
                self.reports(open_=open_, waiting=waiting)
                self.now = since + month
                self.assertEqual(self.said(), HELD)
                self.now += 1
                self.assertEqual(self.said(), NOTHING)
                self.reports(open_=open_, waiting=waiting)
                self.assertEqual(self.said(), COMES, "it has only been away")

    def test_a_computer_that_sends_is_not_taken_for_silent(self):
        """The sound of a night can arrive before its first report of the day."""
        self.reports(open_=None, waiting=7)
        self.now += 8 * 3600
        self.index(self.one, "a", T0, ended=T0 + 303)
        self.assertEqual(self.said(), COMES)
        self.now += timeline.COMES_SECONDS
        self.assertEqual(self.said(), HELD)

    def test_as_long_as_the_computer_says_that_something_waits(self):
        """After a day without the server a computer sends all of its sound first."""
        self.index(self.one, "a", T0, ended=T0 + 303)
        self.now += 5 * 3600
        for waiting, found in ((0, NOTHING), (7, COMES), (None, NOTHING), ("7", NOTHING)):
            self.reports(open_=None, waiting=waiting)
            self.assertEqual(self.said(), found, waiting)
        self.assertEqual(self.said(T0 + 900), NOTHING, "of this moment there is no sound either")

    def test_a_film_speaks_for_the_moments_that_it_can_hold_and_for_no_other(self):
        """A question about the last minutes closes the film in the middle of a period, and on
        Wayland the sound goes on. The next film is still to come then."""
        late, self.now = timeline.LATE_SECONDS, T0 + 500
        self.reports(open_=None, waiting=3)
        self.index(self.one, "a", T0, ended=T0 + 290)
        self.index(self.one, "v", T0, ended=T0 + 60)
        self.index(self.one, "v", T0 + 100, ended=T0 + 120)
        for at, found in ((0, None), (59, None), (60, "coming"), (99 - late, "coming"),
                          (100 - late, None), (119, None), (120, "coming"), (290, "coming"),
                          (291, None)):
            self.assertEqual(timeline.still_to_come(self.store, "acme", T0 + at), found, at)
        self.assertEqual(self.said(T0 + 200), COMES)
        self.reports(open_=None, waiting=0)
        self.now += timeline.COMES_SECONDS
        self.assertEqual(self.said(T0 + 200), STOPPED)

    def test_a_report_from_before_the_moment_says_nothing_of_it(self):
        """The recorder has begun another file since. Two minutes are more than a report and the
        next one are apart."""
        self.index(self.one, "v", T0, ended=T0 + 303)
        self.now, at, late = T0 + 345, T0 + 330, timeline.LATE_SECONDS
        for gate, open_, when, found in (
                ("recording", T0, at - 10, COMES), ("recording", at + late, at + 9, COMES),
                ("recording", at + late + 1, at + 10, NOTHING), ("recording", T0, at, NOTHING),
                ("paused", None, at - 10, NOTHING), ("locked", None, at - 10, NOTHING)):
            with self.subTest(gate=gate, when=when - at):
                self.reports(at=when, gate=gate, open_=open_)
                self.assertEqual(self.said(at), found)
        self.reports(at=at - 10, open_=T0)
        self.assertEqual(self.said(self.now), COMES)
        self.assertEqual(self.said(self.now + 1), NOTHING, "nobody knows what is to come")
        self.now = at + 119
        self.assertEqual(self.said(at), COMES)
        self.now = at + 120
        self.assertEqual(self.said(at), NOTHING)

    def test_a_computer_that_has_been_silent_is_not_taken_to_record_on(self):
        self.index(self.one, "v", T0, ended=T0 + 303)
        self.reports(at=T0 + 200, open_=T0)
        for more, found in ((0, COMES), (1, NOTHING)):
            self.now = T0 + 200 + timeline.SILENT_SECONDS + more
            self.assertEqual(self.said(self.now), found)

    def test_a_report_that_lacks_the_files_or_is_damaged_breaks_nothing(self):
        for said in ({}, {"recorder": None}, {"recorder": []}, {"recorder": {"writing": "v"}},
                     {"recorder": {"writing": {"v": 7}}}, {"recorder": {"writing": {"v": "x.mkv"}}},
                     {"waiting": True}, {"waiting": [1]}):
            with self.subTest(said):
                self.reports(said)
                self.assertEqual(self.said(), NOTHING)
        self.reports({"recorder": {"capture": {"gate": "recording"}}}, at=T0 + 60)
        self.assertEqual(self.said(), COMES, "an earlier JobOS, for two minutes")

    def test_of_the_computers_that_are_asked_about(self):
        other, _ = self.store.pair(self.store.invite("acme"), "tower", "windows")
        self.store.add_job("globex")
        away, _ = self.store.pair(self.store.invite("globex"), "desk", "windows")
        self.reports(client=away)
        self.assertEqual(self.said(), NOTHING, "that is another job's")
        self.reports(client=other)
        self.assertEqual(self.said(), COMES)
        self.assertEqual(self.said(clients=[other.id]), COMES)
        self.assertEqual(self.said(clients=[self.one.id]), NOTHING)
        self.index(self.one, "a", T0)
        self.assertEqual(self.said(clients=[self.one.id]), COMES)

    def test_of_two_computers_the_one_that_reports_is_waited_for(self):
        """In whichever order the records have them."""
        other, _ = self.store.pair(self.store.invite("acme"), "tower", "windows")
        self.now = T0 + 86400
        for silent, reports in ((self.one, other), (other, self.one)):
            with self.subTest(silent=silent.name):
                self.reports(client=silent, at=T0 + 120)
                self.reports(client=reports)
                self.assertEqual(self.said(), COMES)
                self.assertEqual(self.said(clients=[silent.id]), HELD)
                self.reports(open_=None, client=reports)
                self.assertEqual(self.said(), HELD)

    def test_the_sound_of_one_computer_does_not_speak_for_another(self):
        other, _ = self.store.pair(self.store.invite("acme"), "tower", "windows")
        self.index(self.one, "a", T0)
        self.index(other, "v", T0, ended=T0 + 60)
        self.assertEqual(self.said(clients=[other.id]), STOPPED)
        self.assertEqual(self.said(clients=[self.one.id]), COMES)

    def test_a_pairing_that_has_ended_sends_nothing_more(self):
        self.reports()
        self.store.revoke(self.one.id)
        self.assertEqual(self.said(), NOTHING)

    def test_what_a_person_had_deleted_is_not_on_its_way(self):
        self.reports()
        with mock.patch.object(timeline, "_deleted", return_value={self.one.id: T0 + 110}), \
                self.assertRaises(timeline.TimelineError) as caught:
            timeline.holding(self.store, "acme", MOMENT)
        self.assertEqual((caught.exception.code, caught.exception.more), ("not_kept", {}))


class AtTheCommand(unittest.TestCase):
    """`jobos server timeline` and `jobos server frame` in the time between the two files."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(mock.patch.dict(os.environ, {"JOBOS_HOME": tmp.name}))
        self.store = Store(run.store_path(paths.prepare(paths.dirs())))
        self.addCleanup(self.store.close)
        self.store.add_job("acme")
        self.client, _ = self.store.pair(self.store.invite("acme"), "laptop", "linux")

    def index(self, track, start, size):
        self.store.record_segment(self.client.id, "acme", ring.segment_name(track, start), track,
                                  start, size, "0" * 64, ended=start + 300)

    def run_command(self, *words):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["server", *words])
        return code, out.getvalue(), err.getvalue()

    def test_the_timeline_says_that_the_picture_is_on_its_way(self):
        """And of a stretch that has some of its picture how much that is."""
        self.index("a", T0, 600_000)
        self.index("a", T0 + 3600, 600_000)
        self.index("a", T0 + 3900, 600_000)
        self.index("v", T0 + 3900, 2_000_000)
        first, second = self.run_command("timeline", "acme")[1].splitlines()
        self.assertTrue(first.endswith("  picture on its way, 0.6 MB sound"), first)
        self.assertTrue(second.endswith("  2.0 MB picture, 1.2 MB sound"), second)
        [first, _] = json.loads(self.run_command("timeline", "acme", "--json")[1])
        self.assertEqual(sorted(first), ["audio_bytes", "client", "end", "start", "video_bytes",
                                         "video_deleted"], "a program reads what it did")

    def test_the_timeline_says_that_the_computer_still_has_the_picture(self):
        with mock.patch.object(self.store, "clock", lambda: time.time() - 3600):
            self.index("a", T0, 600_000)
            self.store.report(self.client.id, report(open_=None, waiting=1))
        self.assertTrue(self.run_command("timeline", "acme")[1].endswith(
            "  picture still on the computer, 0.6 MB sound\n"))
        self.assertEqual(self.run_command("frame", "acme", "--at", str(MOMENT)),
                         (1, "", f"jobos: {HELD}\n"))

    def test_a_picture_that_does_not_come_is_none_after_two_minutes(self):
        self.index("a", T0, 600_000)
        with mock.patch.object(timeline, "COMES_SECONDS", 0):
            self.assertTrue(self.run_command("timeline", "acme")[1].endswith(
                "  0.0 MB picture, 0.6 MB sound\n"))

    def test_the_frame_says_so_too(self):
        self.index("a", T0, 600_000)
        self.assertEqual(self.run_command("frame", "acme", "--at", str(MOMENT)),
                         (1, "", f"jobos: {COMES}\n"))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class OnThePage(Driven):
    """A day long past, of which two computers have said that something waits to be sent: `laptop`
    has just done so, and `tower` some time ago. Of the five minutes from 8:05 on the server has the
    sound alone, and of the time from 8:10 on nothing."""

    @classmethod
    def records(cls):
        begins = DAY + clock("08:05")
        name = ring.segment_name("a", begins)
        for computer, digits in (("tower", "e00001"), ("laptop", "e00000")):
            cls.paired(computer, computer, digits)
            cls.recorded(computer, "08:00", "08:05")
            client = cls.who[computer]
            cls.store.record_segment(client, "acme", name, "a", begins, 1000, "0" * 64,
                                     ended=begins + 299)
            cls.store.note_sound(client, "acme", name, begins, "0" * 64,
                                 {"far": 0, "near": 0, "seconds": 299})
            cls.store.report(client, {"waiting": 1})
        cls.store.clock = lambda: 2_000_000     # long after the sound has arrived
        cls.store.report(client, {"waiting": 1})

    @classmethod
    def load(cls):
        def played(_handler, job, query):
            """In place of `page.played`: a recording of what is here, which nobody makes."""
            [at], clients = map(int, query["at"]), query["client"]
            for segment in timeline.holding(cls.store, job, at, clients):
                if at < segment["ended"]:
                    return page.Answer("video/mp4", b"no recording", headers={
                        "X-JobOS-Start": str(segment["start"]), "X-JobOS-At": "0",
                        "X-JobOS-End": str(segment["ended"])})
            raise timeline.absent(cls.store, job, at, clients, "the recording had stopped")
        with mock.patch.object(page, "played", played):
            super().load()

    STEPS = PLAYER + """
    for (const text of ["08:07", "08:20"]) {
      const address = link("acme", 0, WHO.laptop, text);
      const looked = await after(function () { location.hash = address; });
      seen[text] = [looked.trouble, (await played(function () { one("#play").click(); })).trouble];
    }
    const held = link("acme", 0, WHO.tower, "08:07");
    seen.held = [(await after(function () { location.hash = held; })).trouble,
      (await played(function () { one("#play").click(); })).trouble];
    await from(link("acme", 0, WHO.laptop, "08:04:45"));
    seen.follows = (await played(ended)).trouble;
    location.hash = "job=acme&view=timeline&day=2026-03-14&clients=" + WHO.laptop +
      "&from=" + (DAY + clock("08:04")) + "&to=" + (DAY + clock("08:16"));
    await until("the six pictures", function () {
      const places = all("#pictures .place");
      return places.length === 6 && places.every(function (place) { return place.firstChild; });
    });
    seen.six = all("#pictures .place").map(function (place) { return place.textContent; });
    """.replace("DAY + ", f"{DAY} + ")

    COMES = ("The picture of this moment is on its way to the server. Choose the moment again in a "
             "minute or two.")

    def test_a_picture_that_a_silent_computer_has_is_not_promised_for_the_next_minutes(self):
        self.assertEqual(self.seen["held"], [
            "The picture of this moment is still on the computer that recorded it. It comes once "
            "that computer is on again and reaches the server."] * 2)

    def test_a_moment_whose_picture_is_on_its_way_is_not_called_unrecorded(self):
        """Neither where it is looked at nor where it is played."""
        self.assertEqual(self.seen["08:07"], [self.COMES] * 2)
        self.assertEqual(self.seen["08:20"], ["Nothing was recorded at this moment."] * 2)

    def test_a_recording_whose_next_one_is_on_its_way_has_not_come_to_its_end(self):
        self.assertEqual(self.seen["follows"], self.COMES)

    def test_the_pictures_of_a_stretch_say_it_in_three_words(self):
        """Also of a day long past, where the server knows it."""
        self.assertEqual(self.seen["six"], [""] + ["not here yet"] * 2 + ["no recording"] * 3)


if __name__ == "__main__":
    unittest.main()
