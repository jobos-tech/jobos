"""An example of a speech-recognition engine for JobOS that comes as a package of its own.

It recognizes nothing: of any sound it says that the same few words were said where the sound
begins. What it shows is everything that a real engine has. `pyproject.toml` beside this
file names the class below in the entry-point group `jobos.engines` under the word
`fixed-words`, and JobOS uses it where the server's settings say

    {"transcribe": {"engine": "fixed-words"}}

JobOS imports this module only then. It calls the class with the `transcribe` part of its
settings in two places: once in the server, which asks the engine what it is missing, and
once in each child process that the server starts to make the transcript of one meeting.
Such a child runs at the lowest priority and is ended when it takes far too long, so an
engine may take its time there, and the place to load a model is the first call of
`transcribe`.
"""

import wave

WORDS = "These words are fixed."

SILENT_PEAK = 1
"""The largest sample, in steps of 16-bit sound, that is silence. JobOS drops a piece whose
stretch of the file has no larger one, and this is the number that it goes by: `SILENT_PEAK`
in `jobos/server/transcribe.py`. It is written here again because an engine imports nothing
of JobOS."""


class FixedWords:
    """The engine. JobOS reads `model` and calls `missing` and `transcribe`, and looks at
    nothing else of it."""

    model = None
    """The name of the model in use, which a transcript notes. This engine has none."""

    def __init__(self, settings: dict):
        # An engine reads the keys it knows and leaves the others alone. `fixed_words` is
        # this engine's own key, beside `language` and `words`, which JobOS hands over
        # with every sound file.
        self.words = str(settings.get("fixed_words") or WORDS)

    def missing(self) -> str | None:
        """None when the engine can work on this computer, else one sentence that says
        what is missing and what to do about it.

        JobOS shows the sentence where the transcripts would be. It asks often, also
        while it answers a request, so the answer has to come at once and without
        loading a model."""
        return None

    def transcribe(self, path, language=None, words=None) -> list[dict]:
        """What is heard in the sound file at `path`: one side of one meeting as a WAV
        file, mono, 16 kHz, 16 bits. `language` is a language code such as `en`, or None
        where the engine is to decide, and `words` are names and terms that the person
        wants recognized.

        The answer is a list of pieces, each with `start` and `end` in seconds from the
        start of the file and its `text`. JobOS drops a piece that lies where the file is
        silent, and a meeting that it finds most often begins with silence. So these words
        stand in the second that begins with the first sound. Of a file without sound the
        answer is an empty list, as that of a recognizer that hears nothing in it."""
        with wave.open(str(path), "rb") as sound:
            rate, passed = sound.getframerate(), 0
            # One second of the file at a time, as numbers.
            while second := memoryview(sound.readframes(rate)).cast("h"):
                for number, sample in enumerate(second, passed):
                    if abs(sample) > SILENT_PEAK:
                        start = number / rate
                        return [{"start": start, "end": start + 1.0, "text": self.words}]
                passed += len(second)
        return []
