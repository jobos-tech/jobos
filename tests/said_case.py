"""Meetings whose transcripts a test chooses, for the tests of `jobos.server.said_search` and of
what asks it.

A meeting is written by the `Store`, and its transcript is a file where the server keeps it and in
the form that the server gives it, so the tests ask of records and files as a server has them. The
words of a meeting can also be in the records, recording by recording (`Meetings.heard`)."""

from pathlib import Path

from jobos import files, ring
from jobos.server import said_search, transcribe
from tests.text_search_case import Case

HOUR = 3600


def turn(at: float, side: str, text: str, lasts: float = 4) -> dict:
    """A turn as a transcript has it. `at` is a moment in seconds since 1970."""
    return {"start": round(at, 2), "end": round(at + lasts, 2), "side": side, "text": text}


SETTLED = (
    (0, "them", "The boiler in the cellar rattles again."),
    (10, "me", "Then we need the plumber before the frost."),
    (20, "them", "He can come on Tuesday at eight or on Friday at four."),
    (30, "me", "Tuesday at eight, then."),
    (40, "them", "Good, I tell him today."),
    (50, "me", "I leave the gate open for him."),
    (60, "them", "He says that the boiler has to be cold."),
    (70, "me", "I see to that. What does he charge?"),
    (80, "them", "Sixty, as last year."),
    (90, "me", "Fine."))
"""A talk as `Meetings.meeting` takes it. A search for the boiler and the plumber finds its turns 0,
1 and 6. The day was offered and taken between two of these, in turns that have neither word."""


class Meetings:
    """What a test does with the meetings of a `Case`. A class of tests names it before that one."""

    def setUp(self):
        super().setUp()
        self.began: dict[str, list[dict]] = {}      # for each computer the meetings it has

    @property
    def data(self) -> Path:
        """The data directory of the server, in which `Case.delete` deletes as well."""
        return self.root / "data"

    def meeting(self, start: int, *turns: tuple, lasts: int = HOUR, client=None,
                state: str = "ready", reason: str | None = None) -> str:
        """A meeting of the job `acme` with a transcript, and its identifier. Each turn is a tuple:
        the second of the meeting at which it begins, who speaks, what is said and, where that is
        not four seconds, how long it lasts. A meeting in another state than `ready` has no
        transcript."""
        client = client or self.studio
        self.began.setdefault(client.id, []).append(
            {"start": start, "end": start + lasts, "sound": f"{start:064x}"})
        [identifier] = self.store.set_meetings("acme", client.id, 0,
                                               self.began[client.id])["added"]
        if state == "ready":
            self.write(identifier, *turns)
        self.store.mark_meeting("acme", identifier, state, reason)
        return identifier

    def heard(self, start: int, *recordings: list[tuple] | None,
              client=None) -> tuple[str, list[dict]]:
        """A meeting that is over, whose words the records have recording by recording: its
        identifier, and its recordings. For each of these there are the turns that were heard in it
        (`hear`), or None where it waits to be heard."""
        ends = start + len(recordings) * ring.PERIOD
        made = [self.recorded(at, at + ring.PERIOD, client, ring.AUDIO)
                for at in range(start, ends, ring.PERIOD)]
        identifier = self.meeting(start, lasts=ends - start, client=client, state="waiting")
        for recording, turns in zip(made, recordings):
            if turns is not None:
                self.hear(recording, *turns)
        return identifier, made

    def hear(self, recording: dict, *turns: tuple, seconds: float = ring.PERIOD) -> None:
        """Have these turns be heard in a recording, each a tuple as `meeting` takes it, but with
        the second of the recording. `seconds` is how long that one is."""
        self.assertTrue(self.store.heard.write(recording, {
            "turns": [turn(at, *said) for at, *said in turns], "seconds": float(seconds),
            "engine": "example", "model": None, "language": None}))

    def goes_on(self, identifier: str, going: bool = True, **found) -> None:
        """Have the server find that a meeting may still be going on, or that it is over. `found`
        is what else it finds: another `end` or another `sound`."""
        meeting = self.store.meeting("acme", identifier)
        [known] = [one for one in self.began[meeting["client"]]
                   if one["start"] == meeting["start"]]
        known |= {"open": going, **found}
        self.store.set_meetings("acme", meeting["client"], 0, self.began[meeting["client"]])
        self.store.heard.work_out(meeting["client"], meeting["start"], meeting["start"] + 1)

    def path(self, identifier: str) -> Path:
        return transcribe.kept(self.data, "acme", identifier)[0]

    def write(self, identifier: str, *turns: tuple, **other) -> dict:
        """Write the transcript of a meeting. `other` stands in the place of what the server says
        there. Returns the document."""
        meeting = self.store.meeting("acme", identifier)
        document = {
            "meeting": {key: meeting[key] for key in ("id", "job", "client", "start", "end")},
            "engine": "example", "model": None, "language": None, "made_at": meeting["end"] + 60.5,
            "input": meeting["sound"],
            "turns": [turn(meeting["start"] + at, *said) for at, *said in turns], **other}
        files.write_json(self.path(identifier), document)
        return document


class SaidCase(Meetings, Case):
    """The records of a server with the job `acme` and the computer `studio`, and its meetings."""

    settings: dict = {}

    def search(self, question: str, **more) -> dict:
        return said_search.search(self.store, self.data, "acme", self.settings, question, **more)

    def said(self, question: str, **more) -> list[list[str]]:
        """What was said at each place, as far as it is given, the newest place first."""
        return [[turn["text"] for turn in place["turns"]]
                for place in self.places(question, **more)]

    def missing(self, question: str = "nothing", **more) -> tuple[int, int]:
        """How many meetings there are, and how many of them have no transcript to give."""
        missing = self.search(question, **more)["missing"]
        return missing["meetings"], missing["without"]
