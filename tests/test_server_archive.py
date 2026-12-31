import hashlib
import io
import tempfile
import unittest
from pathlib import Path

from jobos import ring
from jobos.server.archive import Archive, ArchiveError, begins, ffmpeg_input

NAME = "v-20260314T101500.mkv"
CLIENT = "c_0123456789ab"


def sha(data):
    return hashlib.sha256(data).hexdigest()


class ArchiveCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.archive = Archive(self.root)
        self.data = bytes(range(256)) * 40

    def send(self, data, offset, digest=None, total=None, length=None):
        digest = digest or sha(self.data)
        total = len(self.data) if total is None else total
        length = len(data) if length is None else length
        return self.archive.append(CLIENT, NAME, digest, offset, total, io.BytesIO(data), length)

    def finish(self, data):
        """Have the whole upload of `data` checked and moved into the archive. Its path."""
        self.archive.verify(CLIENT, NAME, sha(data), len(data))
        return self.archive.place("acme", CLIENT, NAME, sha(data))

    def refused(self, code, call, *args, **kwargs):
        with self.assertRaises(ArchiveError) as caught:
            call(*args, **kwargs)
        self.assertEqual(caught.exception.code, code)
        return caught.exception


class Uploads(ArchiveCase):
    def test_a_segment_sent_in_pieces_lands_under_its_job_and_day(self):
        self.assertEqual(self.send(self.data[:1000], 0), 1000)
        self.assertEqual(self.send(self.data[1000:], 1000), len(self.data))
        path = self.finish(self.data)
        self.assertEqual(
            path, self.root / "jobs" / "acme" / "recordings" / CLIENT / "20260314" / NAME)
        self.assertEqual(path.read_bytes(), self.data)
        self.assertEqual(list((self.root / "incoming" / CLIENT).iterdir()), [])

    def test_a_piece_out_of_step_is_refused_and_says_where_the_upload_stands(self):
        self.send(self.data[:1000], 0)
        error = self.refused("out_of_step", self.send, self.data[2000:3000], 2000)
        self.assertEqual(error.received, 1000)
        self.assertEqual(self.archive.received(CLIENT, NAME, sha(self.data)), 1000)

    def test_a_piece_cut_short_by_the_connection_can_be_continued(self):
        got = self.send(self.data[:700], 0, length=1000)   # 300 bytes never arrived
        self.assertEqual(got, 700)
        self.assertEqual(self.send(self.data[700:], 700), len(self.data))
        self.finish(self.data)

    def test_an_incomplete_upload_cannot_be_finished(self):
        self.send(self.data[:1000], 0)
        self.refused("incomplete", self.archive.verify, CLIENT, NAME, sha(self.data),
                     len(self.data))

    def test_damaged_bytes_are_thrown_away_and_the_upload_starts_again(self):
        damaged = b"X" + self.data[1:]
        self.send(damaged, 0)
        error = self.refused("checksum", self.archive.verify, CLIENT, NAME, sha(self.data),
                             len(self.data))
        self.assertEqual(error.received, 0)
        self.assertEqual(self.archive.received(CLIENT, NAME, sha(self.data)), 0)
        self.assertFalse(self.archive.path("acme", CLIENT, NAME).exists())

    def test_a_changed_file_of_the_same_name_replaces_the_first(self):
        self.send(self.data, 0)
        self.finish(self.data)
        longer = self.data + b"more"
        self.archive.append(CLIENT, NAME, sha(longer), 0, len(longer), io.BytesIO(longer),
                            len(longer))
        path = self.finish(longer)
        self.assertEqual(path.read_bytes(), longer)

    def test_the_size_of_a_segment_is_that_of_its_archived_file(self):
        self.assertIsNone(self.archive.size("acme", CLIENT, NAME), "nothing is archived yet")
        self.send(self.data, 0)
        self.assertIsNone(self.archive.size("acme", CLIENT, NAME), "what arrives is not archived")
        path = self.finish(self.data)
        self.assertEqual(self.archive.size("acme", CLIENT, NAME), len(self.data))
        self.assertIsNone(self.archive.size("globex", CLIENT, NAME), "another job's archive")
        path.write_bytes(self.data[:100])
        self.assertEqual(self.archive.size("acme", CLIENT, NAME), 100)
        path.unlink()
        self.assertIsNone(self.archive.size("acme", CLIENT, NAME))
        self.refused("bad_job", self.archive.size, "..", CLIENT, NAME)

    def test_two_uploads_of_one_name_with_different_content_do_not_mix(self):
        other = bytes(reversed(self.data))
        self.send(self.data[:500], 0)
        self.archive.append(CLIENT, NAME, sha(other), 0, len(other), io.BytesIO(other[:300]), 300)
        self.assertEqual(self.archive.received(CLIENT, NAME, sha(self.data)), 500)
        self.assertEqual(self.archive.received(CLIENT, NAME, sha(other)), 300)


class Refusals(ArchiveCase):
    def test_sizes_and_ranges_are_checked(self):
        self.refused("bad_size", self.send, b"", 0, total=0)
        self.refused("bad_size", self.send, b"x", 0, total=5 * 1024 ** 3)
        self.refused("bad_range", self.send, self.data, 1)             # runs past the end
        self.refused("bad_range", self.send, b"x", -1)

    def test_nothing_can_name_a_place_outside_the_archive(self):
        digest = sha(self.data)
        for name in ("../v-20260314T101500.mkv", "status.json", "v-20260314T101500.mkv/..", ""):
            self.refused("bad_name", self.archive.received, CLIENT, name, digest)
        for client in ("..", "c_../../x", "C_0123456789AB", "", "c_"):
            self.refused("bad_client", self.archive.received, client, NAME, digest)
        for job in ("..", "a/b", "", "Acme"):
            self.refused("bad_job", self.archive.path, job, CLIENT, NAME)
        for bad in ("", "abc", "G" * 64, "../" + "a" * 61):
            self.refused("bad_checksum", self.archive.received, CLIENT, NAME, bad)
            self.refused("bad_checksum", self.archive.place, "acme", CLIENT, NAME, bad)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), [])

    def test_a_name_and_an_identifier_are_checked_whole(self):
        """The `$` of a pattern also stands before a line feed that ends the text, so a
        value that is checked up to it is taken with a line feed after it: `acme` and a
        line feed would be a job, with a directory of its own."""
        digest = sha(self.data)
        self.assertEqual(self.archive.received(CLIENT, NAME, digest), 0)
        self.assertIsNone(self.archive.size("acme", CLIENT, NAME))
        for code, call, arguments in (
                ("bad_client", self.archive.received, (CLIENT + "\n", NAME, digest)),
                ("bad_checksum", self.archive.received, (CLIENT, NAME, digest + "\n")),
                ("bad_job", self.archive.size, ("acme\n", CLIENT, NAME)),
                ("bad_name", self.archive.received, (CLIENT, NAME + "\n", digest))):
            with self.subTest(code=code):
                self.refused(code, call, *arguments)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), [])


class InputOfFfmpeg(unittest.TestCase):
    def test_an_archived_file_is_read_as_matroska_from_a_file_and_as_nothing_else(self):
        path = Path("jobs") / "acme" / "recordings" / CLIENT / "20260314" / NAME
        self.assertEqual(ffmpeg_input(path),
                         ["-f", "matroska", "-protocol_whitelist", "file", "-i", str(path)])
        self.assertEqual(ffmpeg_input(str(path)), ffmpeg_input(path))


class WhereTheSidesBegin(unittest.TestCase):
    """What ffprobe says of the streams of a sound segment, as the readers of its samples need it."""

    def begins(self, *starts, first="audio"):
        return begins([{"index": index, "codec_type": "audio" if index else first,
                        **({} if start is None else {"start_time": start})}
                       for index, start in enumerate(starts)])

    def test_each_stream_is_told_how_long_after_the_first_one_it_begins(self):
        self.assertEqual(self.begins("0.000000", "1.800000"), {0: 0, 1: 1.8})
        self.assertEqual(self.begins("2.500000", "1.000000"), {0: 1.5, 1: 0})
        self.assertEqual(self.begins("-0.007000", "-0.007000"), {0: 0, 1: 0})
        self.assertEqual(self.begins("0.000000"), {0: 0})
        self.assertEqual(begins([]), {})

    def test_a_stream_that_is_no_sound_counts_for_nothing(self):
        self.assertEqual(self.begins("0.000000", "3.000000", "4.000000", first="video"),
                         {1: 0, 2: 1})

    def test_a_beginning_that_no_segment_has_is_not_believed(self):
        """A paired computer decides what its files say, and whoever reads the samples puts silence
        in front of them for as long as this is."""
        self.assertEqual(self.begins("0", str(ring.PERIOD)), {0: 0, 1: ring.PERIOD})
        for odd in (None, "N/A", "nan", "inf", "-inf", str(ring.PERIOD + 1), "1e300"):
            with self.subTest(odd):
                self.assertEqual(self.begins("0.000000", odd), {0: 0, 1: 0})
                self.assertEqual(self.begins(odd, "0.000000"), {0: 0, 1: 0})
        self.assertEqual(self.begins(None, "1.800000"), {0: 0, 1: 0}, "the only one that is there")


if __name__ == "__main__":
    unittest.main()
