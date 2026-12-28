"""What somebody is told who asks for the screen at a moment that was deleted: through the picture,
the recording that is played, the owner's two requests for them and `jobos server frame`."""

import contextlib
import http.client
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos import cli, ring
from jobos.server import play, timeline
from tests.care_records_case import P, T0, WAIT, Case

FFMPEG = shutil.which("ffmpeg")
STATUS = {"not_kept": 410, "no_picture": 404, "several_clients": 409}

DELETED = ("not_kept", "what was recorded at that time was deleted at a person's word on "
                       "2026-03-14 at 16:15 UTC")
NOTHING = ("no_picture", "nothing was recorded for this job at that moment")
STOPPED = ("no_picture", "the recording had stopped by that moment")


@unittest.skipUnless(FFMPEG and shutil.which("ffprobe"), "needs ffmpeg and ffprobe")
class Readers(Case):
    """The recordings here show one color for four seconds: red the one that is deleted, and blue
    the one that must not be taken for it."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.movies, cls.pictures = {}, {}
        with tempfile.TemporaryDirectory() as tmp:
            for color in ("red", "blue"):
                path = Path(tmp) / f"{color}.mkv"
                subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i",
                                f"color=c={color}:size=64x48:rate=4", "-t", "4", "-g", "4",
                                "-c:v", "libx264", str(path)], check=True, timeout=60)
                cls.movies[color] = path.read_bytes()
                cls.pictures[color] = timeline.cut_frame(path, 0, None, FFMPEG)

    def setUp(self):
        super().setUp()
        patch = mock.patch.object(play, "_where", self.state / "play")
        patch.start()
        self.addCleanup(patch.stop)
        self.client = self.paired()
        self.listening()

    def screen(self, client, start: int, ended: int | None, color: str = "red") -> None:
        """Have the server take a picture recording of this color that began at `start`."""
        name = ring.segment_name(ring.VIDEO, start)
        self.assertEqual(self.request(client, name, self.movies[color], ended)[0], 201)

    def ways(self, at: int, clients: list[str] | None):
        """What each way to ask answers: the picture, when the recording begins that is played,
        or the word and the sentence of the refusal."""
        def refusal(call):
            try:
                return call()
            except timeline.TimelineError as error:
                return error.code, str(error)

        def played():
            made = play.recording(self.store, self.archive, "acme", at, clients)
            play.remove(made.path)
            return made.start

        yield "picture", refusal(lambda: timeline.frame(self.store, self.archive, "acme", at,
                                                        clients))
        yield "played", refusal(played)
        for what in ("frame", "play"):
            connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=WAIT)
            try:
                named = "".join(f"&client={client}" for client in clients or ())
                connection.request("GET", f"/v1/owner/jobs/acme/{what}?at={at}{named}", headers={
                    "Authorization": "Bearer " + self.service.owner_token})
                response = connection.getresponse()
                body = response.read()
            finally:
                connection.close()
            if response.status == 200:
                yield f"the owner's {what}", (body if what == "frame" else
                                              int(response.getheader("X-JobOS-Start")))
            else:
                answer = json.loads(body)
                self.assertEqual(response.status, STATUS[answer["error"]])
                yield f"the owner's {what}", (answer["error"], answer["message"])

    def command(self, at: int, clients: list[str] | None):
        """What `jobos server frame` does for the moment: the picture that it saves, or its
        status and what it prints as an error."""
        said, target = io.StringIO(), self.tmp / "picture.jpg"
        named = ["--client", clients[0]] if clients else []
        with mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.tmp)}), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(said):
            status = cli.main(["server", "frame", "acme", "--at", str(at), *named,
                               "-o", str(target)])
        return target.read_bytes() if status == 0 else (status, said.getvalue())

    def refused(self, at: int, answer: tuple[str, str], clients: list[str] | None = None):
        """Every way to ask answers with this word and this sentence."""
        for way, had in self.ways(at, clients):
            self.assertEqual(had, answer, f"{way} at {at - T0}")
        self.assertEqual(self.command(at, clients), (1, f"jobos: {answer[1]}\n"))

    def given(self, at: int, start: int, color: str, clients: list[str] | None = None):
        """Every way to ask gives the recording of this color that began at `start`."""
        for way, had in self.ways(at, clients):
            self.assertEqual(had, start if way.endswith(("play", "played"))
                             else self.pictures[color], f"{way} at {at - T0}")
        self.assertEqual(self.command(at, clients), self.pictures[color])

    def test_a_moment_with_nothing_after_it_is_answered_with_when_it_was_deleted(self):
        self.screen(self.client, T0, T0 + 4)
        self.given(T0 + 2, T0, "red")
        self.delete(T0 + 1, T0 + 2)
        for at in (T0, T0 + 2, T0 + 4):     # of the recording, and not of the stretch asked for
            self.refused(at, DELETED)
        for at in (T0 - 1, T0 + 5):
            self.refused(at, NOTHING)

    def test_where_the_job_has_a_time_zone_every_way_names_the_clock_of_that_time(self):
        self.screen(self.client, T0, T0 + 4)
        self.delete(T0 + 1, T0 + 2)
        self.store.job_settings.change("acme", {"zone": "UTC"}, "command")
        self.refused(T0 + 2, (DELETED[0], DELETED[1].replace(" UTC", " (acme's clock, UTC)")))

    def test_a_recording_of_the_computer_that_begins_five_seconds_later_is_not_given(self):
        self.screen(self.client, T0, T0 + 4)
        self.screen(self.client, T0 + 9, T0 + 13, "blue")
        self.delete(T0 + 1, T0 + 2)
        self.refused(T0 + 4, DELETED)
        # Of a moment that was not deleted it is the next picture, as before.
        self.given(T0 + 5, T0 + 9, "blue")

    def test_the_recording_of_another_computer_is_given(self):
        other = self.paired("tower")
        self.screen(self.client, T0, T0 + 4)
        self.screen(other, T0 + 1, T0 + 5, "blue")
        self.delete(T0 + 1, T0 + 2, clients=[self.client.id])
        self.given(T0 + 2, T0 + 1, "blue")
        self.given(T0, T0 + 1, "blue")      # also one that begins a second after the moment
        self.refused(T0 + 2, DELETED, [self.client.id])

    def test_a_computer_that_lost_nothing_did_not_record(self):
        other = self.paired("tower")
        self.screen(self.client, T0, T0 + 4)
        self.delete(T0 + 1, T0 + 2)
        self.refused(T0 + 2, NOTHING, [other.id])

    def test_the_answers_are_the_same_while_the_deletion_is_not_done(self):
        self.screen(self.client, T0, T0 + 4)
        self.screen(self.client, T0 + 9, T0 + 13, "blue")
        with mock.patch.object(self.archive, "remove", side_effect=PermissionError):
            self.delete(T0 + 1, T0 + 2)
        self.assertEqual(self.store.deletions()[0]["state"], "started")
        self.assertEqual(len(self.held(self.client)), 2, "the file is still there")
        self.refused(T0 + 2, DELETED)
        self.refused(T0 + 4, DELETED)
        self.given(T0 + 5, T0 + 9, "blue")

    def test_the_first_recording_of_a_computer_that_was_paired_anew_is_not_given(self):
        self.screen(self.client, T0, T0 + 4)
        self.store.leave(self.client.id)
        self.now += 1
        anew = self.paired()
        self.screen(anew, T0 + 9, T0 + 13, "blue")
        self.delete(T0 + 1, T0 + 2)
        self.refused(T0 + 4, DELETED)
        for pairing in (self.client, anew):
            self.refused(T0 + 4, DELETED, [pairing.id])

    def test_a_recording_that_had_ended_before_what_was_deleted_changes_nothing(self):
        """The one of the period before is kept. Where its end is known it did not reach the
        moment, and where it is not, that is found out when the picture is cut."""
        for ended in (T0 - 2, None):
            with self.subTest(ended=ended):
                client = self.paired(f"computer {ended}")
                self.screen(client, T0 - 6, ended, "blue")
                self.screen(client, T0 + 1, T0 + 15)
                self.given(T0 + 2, T0 + 1, "red", [client.id])
                self.delete(T0 + 11, T0 + 12, clients=[client.id])
                self.given(T0 - 5, T0 - 6, "blue", [client.id])
                self.refused(T0 + 2, DELETED, [client.id])
                self.refused(T0 + 16, STOPPED, [client.id])

    def test_of_two_deletions_of_a_moment_the_later_one_is_named(self):
        self.screen(self.client, T0, T0 + 4)
        self.delete(T0 + 1, T0 + 2)
        self.now += 90 * 60
        self.screen(self.client, T0 - 1, T0)            # of the time before the stretch
        self.delete(T0 - 1, T0)
        later = (DELETED[0], DELETED[1].replace("16:15", "17:45"))
        self.refused(T0, later)
        self.refused(T0 + 1, DELETED)
        # Each was one of this computer. Where another one lost the same moment, it counts too.
        other = self.paired("tower")
        self.now += 60
        self.screen(other, T0 + P, T0 + P + 4)
        self.screen(self.client, T0 + P, T0 + P + 4)
        self.delete(T0 + P, T0 + P + 1, clients=[other.id])
        self.now -= 60
        self.delete(T0 + P, T0 + P + 1, clients=[self.client.id])
        self.refused(T0 + P, later, [self.client.id])
        self.refused(T0 + P, (DELETED[0], DELETED[1].replace("16:15", "17:46")))

    def test_a_deletion_of_another_job_says_nothing_of_this_one(self):
        self.store.add_job("globex")
        elsewhere = self.paired("laptop", job="globex")
        self.screen(elsewhere, T0, T0 + 4)
        self.delete(T0 + 1, T0 + 2, "globex")
        self.refused(T0 + 2, NOTHING)


if __name__ == "__main__":
    unittest.main()
