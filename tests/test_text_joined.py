"""The search for words and the picture of a moment together: whoever goes from a place that was
found to its picture, by the command that the search prints or by the request `frame`, is shown the
very picture in which the words were read.

The recordings are made by ffmpeg, and each of their key frames has a word of its own on it
(`tests/test_text_frame.py` says how what was read is entered)."""

import contextlib
import hashlib
import io
import json
import os
import shlex
import unittest
from unittest import mock

from jobos import cli, files, ring
from tests.test_text_frame import EARLIER, EVEN, FFMPEG, LATER, UNEVEN, Movie, Recorded, movie


@unittest.skipUnless(FFMPEG, "needs ffmpeg")
class FromAPlaceToItsPicture(Recorded):
    def recorded(self, client, start: int, film: Movie, ended: int | None = None,
                 read=(0, 1, 2)) -> None:
        """Have the server take a recording that began at `start`, and note that these of its key
        frames were read, each with its word on it."""
        name = ring.segment_name(ring.VIDEO, start)
        self.assertEqual(self.request(client, name, film.data, ended)[0], 201)
        begun = {"client": client.id, "name": name, "sha256": hashlib.sha256(film.data).hexdigest()}
        self.assertTrue(self.store.screen_text.write(
            begun, "example 1.0", size=[160, 120],
            chosen=[[at, at, at + 1000, 1] for at in film.moments],
            read=[[film.moments[number], [{"text": self.word(start, number), "left": 5, "top": 5,
                                           "width": 50, "height": 10}]] for number in read]))

    @staticmethod
    def word(start: int, number: int) -> str:
        return f"word{start}x{number}"

    def command(self, *words: str) -> str:
        """What `jobos server` prints on the records of this server."""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.tmp)}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(cli.main(["server", *words]), 0, err.getvalue())
        return out.getvalue()

    def shown(self, times: str) -> None:
        """Two files overlap, and the third key frame of the earlier one was taken after the later
        one had begun. Those seconds are the later one's, so that picture has no place. Each other
        one is found by its word and shown as it was read."""
        films = {EARLIER: movie(times), LATER: movie(times, "negate")}
        for start, film in films.items():
            self.recorded(self.laptop, start, film, start + 11)
        found = []
        for start, film in films.items():
            for number, picture in enumerate(film.pictures):
                asked = ["search", "acme", self.word(start, number)]
                places = json.loads(self.command(*asked, "--json"))["places"]
                if not places:
                    continue
                [place] = places
                found.append((start, number))
                self.assertEqual(self.frame(place["moment"], self.laptop), picture,
                                 place["moment"])
                last = shlex.split(self.command(*asked, "--screens").splitlines()[-1])
                self.assertEqual(last[:4], ["jobos", "server", "frame", "acme"])
                target = self.tmp / f"{start}-{number}.jpg"
                self.command(*last[2:], "-o", str(target))
                self.assertEqual(files.patiently(target.read_bytes), picture, last)
        self.assertEqual(found, [(EARLIER, 0), (EARLIER, 1), (LATER, 0), (LATER, 1), (LATER, 2)])

    def test_the_moments_of_pictures_that_have_thousandths(self):
        self.shown(UNEVEN)

    def test_the_moments_of_pictures_that_lie_on_whole_seconds(self):
        self.shown(EVEN)


if __name__ == "__main__":
    unittest.main()
