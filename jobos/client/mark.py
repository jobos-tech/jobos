"""JobOS's mark as a picture: the ring with a red dot in it that stands at the head of the server's
page, on a light rounded square. It can be drawn in any size, with Python's standard library alone.

macOS shows it wherever it names the helper application, as in the questions that it asks for
JobOS and in the lists of System Settings. The application is signed with the file that holds it
for macOS, so that file lies beside the application's sources.

    python3 -m jobos.client.mark

writes that file anew, and has to be run after each change of the drawing.
"""

from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path

RING, WIDTH, DOT = 12.5, 3, 5.5
"""The radius of the ring, the width of its line and the radius of the dot, in a square of 32."""

INK, ACCENT, PAPER = (0x1b, 0x1a, 0x17), (0xc2, 0x37, 0x1c), (0xf8, 0xf6, 0xf1)
"""The colors of the ring, of the dot and of the square behind them: those of the light page."""

GRID, SQUARE, CORNER, MARK = 1024, 824, 185.4, 640
"""Apple's grid for the picture of an application: 1024 wide, with a square of 824 in the middle
whose corners have a radius of 185.4. The mark's square of 32 is 640 wide in it."""

ICNS = {"ic11": 32, "ic12": 64, "ic07": 128, "ic08": 256, "ic09": 512, "ic10": 1024}
"""The pictures in the file for macOS: the name that its format has for each, and its size."""

FILE = Path(__file__).parent / "recorder" / "macos_app" / "JobOS.icns"


def rgba(side: int) -> bytes:
    """The picture as `side` rows of `side` pixels, from the top left. A pixel is four bytes: red,
    green, blue and how opaque it is. The colors are not multiplied by the last one."""
    pixel, unit = side / GRID, MARK / 32 * side / GRID
    straight = (SQUARE / 2 - CORNER) * pixel        # from the middle of a side to where it bends
    # The right half mirrors the left one, and the lower half the upper one. So the places of half
    # the pixels are enough, by their distance from the middle.
    places = [side / 2 - place - 0.5 for place in range((side + 1) // 2)]
    rows = []
    for y in places:
        row = []
        for x in places:
            opaque = _inside(math.hypot(max(x - straight, 0), max(y - straight, 0))
                             - CORNER * pixel)
            away = math.hypot(x, y)
            ring = _inside(abs(away - RING * unit) - WIDTH / 2 * unit)
            dot = _inside(away - DOT * unit)
            row.append(bytes((*(round(paper + (ink - paper) * ring + (accent - paper) * dot)
                                for paper, ink, accent in zip(PAPER, INK, ACCENT)),
                              round(255 * opaque))))
        rows.append(b"".join(row + row[:side // 2][::-1]))
    return b"".join(rows + rows[:side // 2][::-1])


def _inside(away: float) -> float:
    """How much of a pixel lies inside an edge, whose distance from the middle of the pixel is
    `away` pixels, negative where the middle is inside."""
    return min(max(0.5 - away, 0.0), 1.0)


def png(side: int) -> bytes:
    """The picture as a PNG file."""
    pixels, row = rgba(side), 4 * side
    lines = b"".join(b"\0" + pixels[at:at + row] for at in range(0, len(pixels), row))
    return (b"\x89PNG\r\n\x1a\n"
            + _chunk(b"IHDR", struct.pack(">IIBBBBB", side, side, 8, 6, 0, 0, 0))
            + _chunk(b"IDAT", zlib.compress(lines, 9)) + _chunk(b"IEND", b""))


def _chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def icns() -> bytes:
    """The file for macOS, which holds a PNG file for each of its sizes."""
    pictures = [(name.encode("ascii"), png(side)) for name, side in ICNS.items()]
    held = b"".join(name + struct.pack(">I", 8 + len(data)) + data for name, data in pictures)
    return b"icns" + struct.pack(">I", 8 + len(held)) + held


if __name__ == "__main__":
    FILE.write_bytes(icns())
