"""JobOS's mark as a picture, and the file with its pictures beside the sources of the helper
application for macOS."""

import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

from jobos.client import mark

PAGE = Path(mark.__file__).resolve().parents[1] / "server" / "pagefiles"


def opened(png):
    """The size of a picture and its pixels, out of a PNG file as `mark.png` writes them."""
    if png[:8] != b"\x89PNG\r\n\x1a\n":
        raise AssertionError("no PNG file")
    at, chunks = 8, []
    while at < len(png):
        size, kind = struct.unpack(">I4s", png[at:at + 8])
        data, check = png[at + 8:at + 8 + size], png[at + 8 + size:at + 12 + size]
        if check != struct.pack(">I", zlib.crc32(kind + data)):
            raise AssertionError(f"the checksum of {kind} is wrong")
        chunks.append((kind, data))
        at += 12 + size
    [(_, head), (_, packed), (_, end)] = chunks
    if [kind for kind, _ in chunks] != [b"IHDR", b"IDAT", b"IEND"] or end:
        raise AssertionError("the chunks are others")
    side, high, *form = struct.unpack(">IIBBBBB", head)
    lines, row = zlib.decompress(packed), 1 + 4 * side
    if (high, form, len(lines)) != (side, [8, 6, 0, 0, 0], row * side) or any(lines[::row]):
        raise AssertionError("the picture has another form")
    return side, b"".join(lines[at + 1:at + row] for at in range(0, len(lines), row))


def held(icns):
    """The files in a file for macOS, by their names in it."""
    kind, size = struct.unpack(">4sI", icns[:8])
    if (kind, size) != (b"icns", len(icns)):
        raise AssertionError("the head does not fit the file")
    at, found = 8, {}
    while at < len(icns):
        name, size = struct.unpack(">4sI", icns[at:at + 8])
        found[name.decode("ascii")] = icns[at + 8:at + size]
        at += size
    return found


class TheDrawing(unittest.TestCase):
    def pixel(self, side, x, y):
        """The pixel in this column and row of the picture of this size."""
        return tuple(mark.rgba(side)[4 * (y * side + x):][:4])

    def test_it_is_the_mark_at_the_head_of_the_page(self):
        page = (PAGE / "index.html").read_text(encoding="utf-8")
        style = (PAGE / "page.css").read_text(encoding="utf-8")
        [(box, drawn)] = re.findall(r'<svg id="mark"[^>]* viewBox="([^"]+)"[^>]*>(.*?)</svg>',
                                    page, re.DOTALL)
        circles = re.findall(r'<circle class="(\w+)" cx="16" cy="16" r="([\d.]+)"/>', drawn)
        self.assertEqual((box, [(name, float(radius)) for name, radius in circles]),
                         ("0 0 32 32", [("ring", mark.RING), ("dot", mark.DOT)]))
        [width] = re.findall(r"\.mark \.ring \{[^}]*stroke-width: ([\d.]+);", style)
        self.assertEqual(float(width), mark.WIDTH)
        # The colors of the light page stand before those of the dark one.
        self.assertEqual([re.search(rf"--{name}: #(\w+);", style)[1]
                          for name in ("ink", "accent", "paper")],
                         [bytes(color).hex() for color in (mark.INK, mark.ACCENT, mark.PAPER)])

    def test_the_square_lies_in_the_grid_of_apple(self):
        pixels, row = mark.rgba(1024), 4 * 1024
        opaque = pixels[512 * row:513 * row][3::4]
        self.assertEqual(opaque, bytes(100) + b"\xff" * 824 + bytes(100))
        # A corner with a radius of 185.4 begins 54.3 pixels further inside on the diagonal.
        diagonal = [pixels[place * (row + 4) + 3] for place in range(512)]
        self.assertEqual((diagonal[153], diagonal[156]), (0, 255))

    def test_every_size_has_the_whole_mark(self):
        for side in (16, 22, 25, 48, 256):
            with self.subTest(side):
                pixels, row = mark.rgba(side), 4 * side
                rows = [pixels[at:at + row] for at in range(0, len(pixels), row)]
                self.assertEqual(len(pixels), row * side)
                self.assertEqual(rows, rows[::-1], "above and below")
                columns = [b"".join(line[at:at + 4] for line in rows) for at in range(0, row, 4)]
                self.assertEqual(columns, columns[::-1], "left and right")
                self.assertEqual(self.pixel(side, side // 2, side // 2), (*mark.ACCENT, 255))
                self.assertEqual(self.pixel(side, 0, 0)[3], 0)
                way = rows[side // 2][:row // 2]
                self.assertLess(min(max(way[at:at + 3]) for at in range(0, len(way), 4)), 0x80,
                                "the line of the ring, which is a pixel wide in the smallest")

    def test_what_lies_between_the_ring_and_the_dot_is_the_square(self):
        self.assertEqual(self.pixel(256, 128 - 45, 128), (*mark.PAPER, 255))


class TheFile(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.there, cls.written = held(mark.FILE.read_bytes()), held(mark.icns())

    def test_it_has_what_the_code_draws(self):
        """So nobody changes the file by hand. The pixels are compared and not the bytes: another
        system can pack the same pixels in another way, and its arithmetic can make a pixel at an
        edge one step lighter or darker."""
        self.assertEqual({name: opened(png)[0] for name, png in self.written.items()}, mark.ICNS)
        self.assertEqual(list(self.there), list(self.written))
        for name, png in self.written.items():
            with self.subTest(name):
                (side, pixels), (wanted, drawn) = opened(self.there[name]), opened(png)
                self.assertEqual(side, wanted)
                if pixels != drawn:
                    self.assertLessEqual(max(abs(one - other) for one, other
                                             in zip(pixels, drawn, strict=True)), 1)

    def test_it_is_small(self):
        self.assertLess(mark.FILE.stat().st_size, 60_000)

    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("iconutil"),
                         "only macOS has a program that reads it")
    def test_macos_reads_every_picture(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory, "JobOS.iconset")
            subprocess.run(["iconutil", "-c", "iconset", str(mark.FILE), "-o", str(out)],
                           check=True, timeout=60)
            self.assertEqual({path.stem for path in out.iterdir()}, {
                "icon_16x16@2x", "icon_32x32@2x", "icon_128x128", "icon_256x256", "icon_512x512",
                "icon_512x512@2x"})


if __name__ == "__main__":
    unittest.main()
