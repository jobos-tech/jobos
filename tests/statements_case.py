"""What the tests of the statements share: a job with a computer, meetings that are found in its
sound, and the words that were heard in their recordings, as the server keeps them, and
requests to write statements."""

from unittest import mock

from jobos import files, ring
from jobos.server import clock, transcribe
from tests import care_records_case
from tests.care_records_case import P, T0

SAID = (
    (70, 4, "them", "Good morning. Shall we begin?"),
    (701, 4.5, "me", "So we start the pilot on the twenty-third with the two northern yards."),
    (708, 1, "them", "Yes."),
    (740.25, 3, "them", "Who signs for parts that arrive early?"),
    (968.4, 3.5, "me", "I'll send you the crew list by Friday noon."),
)
"""What is said in a meeting: the second after its beginning, how many seconds it takes, the side
and the words."""

PILOT = {"kind": "decision", "text": "The pilot starts on 23 March in two yards.",
         "quote": "so we start the pilot on the twenty third"}
SIGNS = {"kind": "question", "text": "Who signs for parts that arrive early?",
         "quote": "who signs for parts that arrive early"}
CREW = {"kind": "action", "text": "Send Ada the crew list by Friday noon.", "whose": "me",
        "quote": "I\u2019ll send you the crew list"}
NEVER = {"kind": "fact", "text": "Nobody said this.", "quote": "nobody ever said these words"}
"""Four statements of that meeting, of which the last one has a quote that nobody said."""


def turns(said, start: float = 0) -> list[dict]:
    """The turns of what was `said`, with times from the moment `start` on."""
    return [{"start": round(start + second, 2), "end": round(start + second + long, 2),
             "side": side, "text": text} for second, long, side, text in said]


class Case(care_records_case.Case):
    def setUp(self):
        super().setUp()
        self.when = clock.by_zone("acme", "UTC")
        self.client = self.paired()

    # Meetings and documents

    def met(self, start: int = T0, periods: str = "qqqLLLqqq", client=None, said=SAID) -> dict:
        """A meeting that the pass finds in the sound of a computer from `start` on, one period for
        each letter (`Case.day`), with its words. The pass has found no other then."""
        self.day(client or self.client, start, periods)
        [identifier] = self.watch.once()["added"]
        self.transcript(identifier, said)
        return self.store.meeting("acme", identifier)

    def recordings(self, meeting: dict) -> list[dict]:
        """The recordings of a meeting's sound, in the order of time."""
        return [file for file in self.store.segments("acme", meeting["start"], meeting["end"],
                                                     ring.AUDIO)
                if file["client"] == meeting["client"]]

    def hear(self, file: dict, said, seconds: float = P) -> None:
        """Keep what was heard in a recording with this many `seconds` of sound, as the maker of
        transcripts does it. The words are told by the seconds from its beginning."""
        self.assertTrue(self.store.heard.write(file, {
            "turns": turns(said), "seconds": float(seconds), "engine": "command", "model": None,
            "language": "en"}))

    def transcript(self, identifier: str, said=SAID) -> list[dict]:
        """Have these words be heard in the recordings of a meeting, each in the one in which it
        begins. The turns of its transcript then."""
        meeting = self.store.meeting("acme", identifier)
        for file in self.recordings(meeting):
            begins = file["start"] - meeting["start"]
            self.hear(file, [(second - begins, *more) for second, *more in said
                             if begins <= second < begins + P])
        return self.store.heard.transcript(self.store.meeting("acme", identifier))["turns"]

    def made_whole(self, meeting: dict, said=SAID, made_at: float | None = None) -> list[dict]:
        """Put a transcript with these words there as an earlier JobOS made it, of the meeting as a
        whole: one file, and nothing that is kept of a single recording. Its turns."""
        with self.store.transaction() as db:
            db.execute("DELETE FROM heard WHERE client = ? AND start >= ? AND start < ?",
                       (meeting["client"], meeting["start"], meeting["end"]))
        document = {
            "meeting": {key: meeting[key] for key in ("id", "job", "client", "start", "end")},
            "engine": "command", "model": None, "language": "en",
            "made_at": self.now if made_at is None else made_at, "input": meeting["sound"],
            "turns": turns(said, meeting["start"])}
        files.write_json(self.file_of(meeting), document)
        self.assertTrue(self.store.mark_meeting("acme", meeting["id"], "ready"))
        return document["turns"]

    def file_of(self, meeting: dict):
        """The file of a meeting's transcript."""
        return transcribe.kept(self.data, meeting["job"], meeting["id"])[0]

    def its_wording(self, meeting: dict) -> str | None:
        """The wording that a meeting's transcript has now."""
        return transcribe.wording(self.store, self.data,
                                  self.store.meeting("acme", meeting["id"]))

    # Statements

    def write(self, person: bool = False, **body) -> list[dict]:
        """One request to write statements. Its answers."""
        return self.store.statements.write("acme", body, self.data, self.when, person)["answers"]

    def quoted(self, meeting: dict, *given: dict, writer: str = "chat", **more) -> list[dict]:
        """An agent writes statements of a meeting, whose words it has just read. The answers."""
        return self.write(writer=writer, statements=list(given), **{
            "meeting": meeting["id"], "wording": self.its_wording(meeting), **more})

    def stated(self, meeting: dict, *given: dict, **more) -> list[dict]:
        """The statements that such a request wrote, all of which were new."""
        return [answer["written"] for answer in self.quoted(meeting, *given, **more)]

    def rows(self, table: str = "statements") -> list[dict]:
        return [dict(row) for row in self.store._all(f"SELECT * FROM {table} ORDER BY rowid")]

    def before_the_write(self, change):
        """While the block runs, `change` is done once a request has found its quotes and before the
        transaction begins in which it writes them."""
        begin = self.store.transaction

        def transaction():
            self.store.transaction = begin
            change()
            return begin()

        return mock.patch.object(self.store, "transaction", transaction)


__all__ = ["CREW", "Case", "NEVER", "P", "PILOT", "SAID", "SIGNS", "T0", "turns"]
