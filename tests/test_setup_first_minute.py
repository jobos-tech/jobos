"""The first recording that the setup shows: it asks the recorder to close its first film after
twenty seconds, waits for that one, and goes on with the wait for the end of a period where none
comes.

The computer is that of `tests/test_setup.py`. Its recorder follows the request as the real one does
(`tests/test_recorder_first_film.py`), or does not know it.
"""

import json
import subprocess
import unittest
from unittest import mock

from jobos import files, ring, setup
from jobos.client import pairing
from jobos.client.recorder import supervisor
from jobos.server.archive import Archive
from tests import test_setup
from tests.test_setup import FFMPEG, LEAVE, NOW, T0, clock_time

MADE = "JobOS makes a short first recording now, to show you your screen as it is recorded."
ON_ITS_WAY = "The first recording is on its way to the server."
TODAY = "A recording is closed and delivered every 5 minutes on the clock."
PICTURE = b"\xff\xd8 a picture"
FRAME = setup.timeline.frame     # what cuts a picture, unreplaced


def closes_in(seconds):
    return f"The first recording is closed in {seconds} s."


class Case(test_setup.Computer):
    """A computer whose recorder closes a film on request."""

    deliver = test_setup.OnOneComputer.deliver
    knows = True        # whether the recorder does

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(setup.timeline, "frame", return_value=PICTURE))
        self.requests, self.first, self.reaches = [], NOW, 4
        with mock.patch.dict("os.environ", {"JOBOS_HOME": str(self.home)}):
            self.request = supervisor.film_request(supervisor.defaults()["state_dir"])
        self.clock.passes.append(self.recorder_looks)

    def recorder_looks(self):
        """The recorder takes the request once its film, which began at `first`, has twenty seconds.
        The server has the film `reaches` seconds later."""
        if self.recorder_says is None or not self.knows or not self.request.is_file():
            return
        if self.clock.now >= self.first + supervisor.SHORTEST_SECONDS:
            self.requests.append(json.loads(self.request.read_text(encoding="utf-8")))
            self.request.unlink()
            start, ended = int(self.first), int(self.clock.now)
            self.clock.after(self.reaches, lambda: self.film(start, ended))

    def film(self, start, ended):
        client = pairing.load(self.dirs).client
        self.records().record_segment(client, self.records().client(client).job,
                                      ring.segment_name("v", start), "v", start, 90_000, "0" * 64,
                                      ended=ended)

    def setup(self, answers=(), **options):
        options = {"job": "Acme Ltd", "yes": not answers, **options}
        code, out, err = self.first_run(answers, **options)
        self.assertEqual((code, err), (0, ""))
        return out


class TheShortFilm(Case):
    def test_it_is_shown_as_soon_as_it_is_there(self):
        out = self.setup()
        self.assertEqual(self.clock.now, NOW + 24)
        picture = self.dirs.state / f"acme-ltd-{clock_time(NOW + 5, '%Y%m%dT%H%M%S')}.jpg"
        self.assertInOrder(out, [
            "The recorder is recording the screen and the sound.\n", f"{MADE}\n{LEAVE}\n",
            f"This is your screen as it was recorded at {clock_time(NOW + 5, '%H:%M:%S')}: "
            f"{picture}\n", "What you may need afterward:"])
        self.assertEqual(picture.read_bytes(), PICTURE)
        self.assertEqual(self.person.progressed,
                         [closes_in(left) for left in range(20, 0, -1)] + [ON_ITS_WAY] * 4)
        self.assertNotIn(TODAY, out)
        self.assertEqual(out.count(LEAVE), 1)

    def test_the_person_looks_at_a_moment_that_has_its_sound(self):
        """It begins a second or two after the picture, and of a moment before that the page says
        that it was recorded without one. A film can be too short for it."""
        for seconds, into in ((5, 0), (6, 5), (20, 5)):
            with self.subTest(seconds=seconds):
                self.assertEqual(setup._into(NOW, NOW + seconds), NOW + into)
        self.assertEqual(setup._into(NOW, None), NOW, "nobody knows how long it is")
        with mock.patch.object(setup.timeline, "frame", return_value=PICTURE) as cut:
            self.setup()
        self.assertEqual(cut.call_args.args[3], NOW + 5)

    @unittest.skipUnless(FFMPEG, "needs ffmpeg")
    def test_a_film_that_has_a_hole_at_that_moment_is_shown_from_its_start(self):
        """A computer that is busy with what was just installed can leave the recorder without a
        turn there. It is the first picture that a person sees of JobOS, and a film begins with
        one."""
        noted, made = self.film, []

        def film(start, ended):
            client = self.records().client(pairing.load(self.dirs).client)
            made.append(Archive(self.dirs.data).path(client.job, client.id,
                                                     ring.segment_name("v", start)))
            made[0].parent.mkdir(parents=True)
            subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i",
                            "testsrc=size=320x240:rate=5:duration=20", "-vf",
                            "select='lt(t,3)+gt(t,12)'", "-c:v", "libx264", "-preset",
                            "ultrafast", str(made[0])], check=True)
            noted(start, ended)

        with mock.patch.object(self, "film", film), \
                mock.patch.object(setup.timeline, "frame", FRAME):
            out = self.setup()
        picture = self.dirs.state / f"acme-ltd-{clock_time(NOW, '%Y%m%dT%H%M%S')}.jpg"
        self.assertIn(f"This is your screen as it was recorded at {clock_time(NOW, '%H:%M:%S')}: "
                      f"{picture}\n", out)
        self.assertEqual(picture.read_bytes(),
                         setup.timeline.cut_frame(made[0], 0, None, FFMPEG))

    def asked_for(self, code, sentence):
        """The moments of which a picture is asked for, where each is refused with this word."""
        with mock.patch.object(setup.timeline, "frame",
                               side_effect=setup.timeline.TimelineError(code, sentence)) as cut:
            out = self.setup()
        self.assertEqual(out.count("The first recording has arrived, but no picture could be cut "
                                   f"from it: {sentence}.\n"), 1, out)
        self.assertEqual(list(self.dirs.state.glob("*.jpg")), [])
        return [asked.args[3] for asked in cut.call_args_list]

    def test_where_the_start_has_no_picture_either_that_is_said(self):
        self.assertEqual(self.asked_for("no_picture", "the recording had stopped by that moment"),
                         [NOW + 5, NOW])

    def test_an_ffmpeg_that_takes_too_long_is_not_waited_for_twice(self):
        self.assertEqual(self.asked_for("timeout", "cutting the picture took too long"), [NOW + 5])

    def test_one_request_is_written_once_the_recorder_runs(self):
        self.clock.after(10, self.serve)
        self.clock.after(90, self.recorder)
        self.first = NOW + 95
        self.setup(autostart=False)
        self.assertEqual(self.requests, [{"id": mock.ANY, "at": NOW + 90, "for": "setup"}])
        self.assertFalse(self.request.exists(), "and no second one")

    def test_the_seconds_are_counted_from_the_first_picture(self):
        """Until that has come, the setup waits for the recorder to record, as it did before."""
        self.gate, self.picture = "consent_needed", 0
        self.allows = True

        def allow(_args):
            self.clock.sleep(40)                    # the person at the system's question
            self.recorder("recording")
            self.clock.after(6, lambda: setattr(self, "picture", 9000))
            return 0

        self.first = NOW + 46
        with mock.patch.object(test_setup.client_cli, "_allow", allow):
            out = self.setup()
        said = self.person.progressed
        self.assertEqual(said[:6], [f"Waiting for the recorder to record, {left} s left."
                                    for left in range(60, 54, -1)])
        self.assertEqual(said[6:27], [closes_in(left) for left in range(20, 0, -1)] + [ON_ITS_WAY])
        self.assertInOrder(out, ["The desktop has to be asked", MADE, "This is your screen"])
        self.assertEqual(self.clock.now, NOW + 70)

    def test_nothing_is_said_of_a_wait_where_it_has_arrived_already(self):
        """The person has read the question about the words meanwhile."""
        def asks(_flow, _local):
            for _ in range(35):
                self.clock.sleep(1)

        with mock.patch.object(setup.Setup, "ask_for_words", asks):
            out = self.setup()
        self.assertEqual(self.clock.now, NOW + 35)
        self.assertEqual(self.person.progressed, [])
        self.assertNotIn(MADE, out)
        self.assertNotIn(LEAVE, out)
        self.assertIn("This is your screen as it was recorded at ", out)

    def test_close_to_the_end_of_its_period_it_is_counted_down_to_that(self):
        """The recorder leaves the film to it, because two files could get one name there."""
        for left, first in ((33, closes_in(20)), (32, closes_in(32)), (15, closes_in(15)),
                            (1, closes_in(1))):
            with self.subTest(left=left):
                flow = setup.Setup(test_setup.Person(), self.starts, clock=self.clock)
                flow.first_picture = T0 + 300 - left
                self.clock.now = flow.first_picture
                self.assertEqual(setup._first_film(flow.first_ends() - self.clock.now), first)

    def test_a_ctrl_c_ends_the_wait_and_the_film_comes_all_the_same(self):
        def ctrl_c():
            raise KeyboardInterrupt

        self.clock.after(7, ctrl_c)
        out = self.setup()
        self.assertEqual(self.clock.now, NOW + 7)
        self.assertInOrder(out, [LEAVE, "The waiting has ended. The recorder goes on recording.\n",
                                 "`jobos server frame acme-ltd`", "What you may need afterward:"])
        self.assertTrue(self.request.is_file(), "the recorder has not been told otherwise")

    def test_a_server_that_ends_meanwhile_ends_the_wait(self):
        self.clock.after(5, lambda: setattr(self, "served", False))
        out = self.setup()
        self.assertEqual(self.clock.now, NOW + setup.ASKED_EVERY_SECONDS)
        self.assertInOrder(out, [MADE, "The JobOS server does not answer at ",
                                 "What you may need afterward:"])
        self.assertNotIn(TODAY, out)

    def test_the_time_in_the_last_question_is_one_that_it_has(self):
        """It has twenty seconds and mostly no whole minute."""
        for start, ended, at in ((T0 + 121, T0 + 141, clock_time(T0 + 121, "%H:%M:%S")),
                                 (T0 + 110, T0 + 131, clock_time(T0 + 120, "%H:%M")),
                                 (T0 + 110, T0 + 120, clock_time(T0 + 110, "%H:%M:%S")),
                                 (T0 + 120, T0 + 140, clock_time(T0 + 120, "%H:%M"))):
            with self.subTest(start=start - T0, ended=ended - T0):
                self.assertEqual(setup._recorded_time(start, ended), at)
        said = []

        def what_to_ask(flow):
            flow.readers = ["cursor"]
            WHAT_TO_ASK(flow)
            said.extend(text for kind, text in self.person.heard if "What stood on" in text)

        self.clock.now = self.first = T0 + 125
        with mock.patch.object(setup.Setup, "what_to_ask", what_to_ask):
            self.setup()
        self.assertEqual(
            said, [f"  What stood on my screen at {clock_time(T0 + 130, '%H:%M:%S')}?"])


WHAT_TO_ASK = setup.Setup.what_to_ask


class WithoutIt(Case):
    """The setup goes on with the wait for the end of a period and what that says."""

    def after_the_short_wait(self, out):
        said = self.person.progressed
        self.assertEqual(said[:50],
                         [closes_in(left) for left in range(20, 0, -1)] + [ON_ITS_WAY] * 30)
        self.assertEqual(said[50], "The next recording is closed in 2 min 23 s.")
        self.assertInOrder(out, [f"{MADE}\n{LEAVE}\n", (
            f"{TODAY} The first one arrives shortly after {clock_time(T0 + 300, '%H:%M')} or after "
            f"{clock_time(T0 + 600, '%H:%M')}.\n")])
        self.assertEqual((out.count(LEAVE), out.count(MADE)), (1, 1))

    def test_a_recorder_that_does_not_know_the_request(self):
        self.knows = False
        self.clock.after(200, lambda: self.deliver(NOW + 3, picture=False))
        out = self.setup()
        self.after_the_short_wait(out)
        self.assertEqual(self.clock.now, NOW + 200)
        self.assertIn("This is your screen as it was recorded at ", out)

    def test_a_computer_that_needs_longer(self):
        self.reaches = 60
        out = self.setup()
        self.after_the_short_wait(out)
        self.assertEqual(self.clock.now, NOW + 80)
        self.assertIn("This is your screen as it was recorded at ", out)

    def test_a_request_that_cannot_be_written(self):
        write = files.write_json

        def full(path, *rest, **more):
            if path == self.request:
                raise OSError(28, "No space left on device")
            return write(path, *rest, **more)

        self.clock.after(200, lambda: self.deliver(NOW + 3, picture=False))
        with mock.patch.object(files, "write_json", full):
            self.after_the_short_wait(self.setup())

    def test_a_person_who_has_read_a_question_for_longer(self):
        """Then the short wait is over before it begins, and nothing is said of it."""
        self.knows = False
        self.clock.after(200, lambda: self.deliver(NOW + 3, picture=False))
        with mock.patch.object(setup.Setup, "ask_for_words",
                               lambda _flow, _local: self.clock.sleep(60)):
            out = self.setup()
        self.assertEqual(self.person.progressed[0], "The next recording is closed in 2 min 13 s.")
        self.assertNotIn(MADE, out)
        self.assertInOrder(out, [f"{TODAY} The first one arrives", f"\n{LEAVE}\n",
                                 "This is your screen"])


class WhereNothingWaits(Case):
    def test_with_no_wait_the_film_is_asked_for_and_its_picture_is_named(self):
        out = self.setup(wait=False)
        self.assertEqual((self.clock.now, self.person.progressed), (NOW, []))
        self.assertTrue(self.request.is_file())
        self.assertInOrder(out, [
            "JobOS makes a short first recording now, and closes one every 5 minutes on the clock "
            "after that.\n", "Once a recording has arrived, `jobos server frame acme-ltd`"])
        self.assertNotIn("Ctrl-C", out)

    def test_a_recorder_that_does_not_start_is_asked_for_nothing(self):
        self.starts.refuses["client"] = setup.Failed("The system refused it.")
        self.first_run(job="Acme Ltd", yes=True)
        self.assertFalse(self.request.exists())

    def test_settings_that_cannot_be_read_end_nothing(self):
        def spoils():
            supervisor.settings_path().write_text("{", encoding="utf-8")
            return True

        with mock.patch.object(setup.Setup, "recorder_runs", lambda flow: spoils()):
            self.first_run(job="Acme Ltd", yes=True, wait=False)
        self.assertFalse(self.request.exists())


class OnAnotherServer(test_setup.WithAServerOnAnotherComputer):
    """Its page has the first picture within a minute, and nobody waits for it here."""

    def test_the_film_is_asked_for_there_as_well(self):
        code, _, err = self.first_run([None],
                                      join=f"jobos client join {self.url} {self.code}")
        self.assertEqual((code, err, self.clock.now), (0, "", NOW))
        self.assertTrue(supervisor.film_request(supervisor.defaults()["state_dir"]).is_file())


for _name in dir(test_setup.WithAServerOnAnotherComputer):      # which are run in their own class
    if _name.startswith("test_"):
        setattr(OnAnotherServer, _name, None)


if __name__ == "__main__":
    unittest.main()
