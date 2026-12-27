"""An example of an engine for JobOS that reads the words on a screen and comes as a package of its
own.

It recognizes nothing: it gives the same four lines for every picture. What it shows is
everything that a real engine has. `pyproject.toml` beside this file names the class below in the
entry-point group `jobos.text_engines` under the word `fixed-lines`, and JobOS uses it where the
server's settings say

    {"screen_text": {"engine": "fixed-lines"}}

JobOS imports this module only then. It calls the class with the `screen_text` part of its
settings in two places: once in the server, which asks the engine what it is missing, and once in
each child process that the server starts to read the pictures of a recording. Such a child runs
at the lowest priority, and the place to load a model is the first call of `read`.
"""

LINES = [
    {"text": "market window", "left": 24, "top": 24, "width": 127, "height": 14},
    {"text": "yellow paper", "left": 24, "top": 58, "width": 107, "height": 18},
    {"text": "seven letters", "left": 24, "top": 92, "width": 108, "height": 14},
    {"text": "second answer", "left": 24, "top": 126, "width": 128, "height": 14},
]
"""What the engine gives for every picture: the lines of the picture with known words that JobOS
has an engine read before the first real one. An engine that gives none of its words back is not
used."""


class FixedLines:
    """The engine. JobOS reads `model` and calls `missing` and `read`, and looks at nothing else
    of it."""

    model = None
    """The version or the model in use, which JobOS notes beside the words that it keeps. This
    engine has none."""

    def __init__(self, settings: dict):
        # An engine reads the keys that it knows and leaves the others alone. This one knows
        # none.
        pass

    def missing(self) -> str | None:
        """None when the engine can work on this computer, else one sentence that says what is
        missing and what to do about it.

        JobOS shows the sentence where the words would be. It asks often, also while it answers a
        request, so the answer has to come at once and without loading a model."""
        return None

    def read(self, path) -> list[dict]:
        """The lines of text in the JPEG file at `path`, a `pathlib.Path`.

        Each line has its `text` and its box in whole pixels of the picture: `left` and `top` of
        its corner, `width` and `height`. JobOS cuts a box to the picture and drops a line that
        lies outside of it. A picture without words is an empty list. An engine that cannot read
        the picture raises an error, of which JobOS tells the kind and never the text, because
        the text could repeat what stood on the screen.

        An engine that has to write a file writes it beside the picture, under a name that begins
        with that of the picture's file."""
        return LINES
