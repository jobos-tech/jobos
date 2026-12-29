"""Eight patches of color, for the tests that look what becomes of a color on its way from a screen
through a film to a person's eyes."""

import json
import subprocess

from jobos import programs

PATCHES = ((200, 40, 40), (40, 160, 60), (40, 80, 200), (230, 150, 30),
           (140, 60, 170), (30, 160, 170), (128, 128, 128), (255, 255, 255))
"""The colors in red, green and blue. Four stand above and four below."""

MARKS = {"color_range": "tv", "color_space": "bt709", "color_transfer": "bt709",
         "color_primaries": "bt709"}
"""What a film that is coded by BT.709 says of itself, in the words of ffprobe. Whoever reads one
that lacks a mark has to guess it, and ffmpeg guesses otherwise than a browser."""

BT709, BT601 = (0.2126, 0.0722), (0.299, 0.114)
"""How much red and how much blue there is in what each of the two standards calls light."""


def coded(patch, standard=BT709) -> tuple[float, float, float]:
    """The color as a film has it in limited range: how light it is, and by how much its blue and
    its red differ from that."""
    red, green, blue = patch
    of_red, of_blue = standard
    light = of_red * red + (1 - of_red - of_blue) * green + of_blue * blue
    return (16 + 219 * light / 255,
            128 + 112 * (blue - light) / (1 - of_blue) / 255,
            128 + 112 * (red - light) / (1 - of_red) / 255)


def tiled(pixels, width, height) -> bytes:
    """The patches side by side. Each is given by the bytes of one of its pixels."""
    return b"".join(b"".join(pixel * (width // 4) for pixel in four) * (height // 2)
                    for four in (pixels[:4], pixels[4:]))


def nv12(width, height, standard=BT709) -> bytes:
    """A picture of the patches as a film codes them, in ffmpeg's form of that name."""
    values = [bytes(round(value) for value in coded(patch, standard)) for patch in PATCHES]
    return (tiled([value[:1] for value in values], width, height)
            + tiled([value[1:] for value in values], width // 2, height // 2))


def marks(film) -> dict[str, str]:
    """What a film says of its colors, as far as it says anything."""
    told = subprocess.run(
        [programs.ffprobe_for("ffmpeg"), "-v", "error", "-select_streams", "v:0", "-show_entries",
         f"stream={','.join(MARKS)}", "-of", "json", str(film)],
        stdout=subprocess.PIPE, check=True, timeout=60).stdout
    said = json.loads(told)["streams"][0]
    return {mark: said[mark] for mark in MARKS if said.get(mark, "unknown") != "unknown"}


def middles(width, height) -> list[tuple[int, int]]:
    """Where the middle of each patch lies: so far from the left, and so far from the top."""
    return [((number % 4 * 2 + 1) * width // 8, (number // 4 * 2 + 1) * height // 4)
            for number in range(len(PATCHES))]
