"""What the tests of the bot's parts share: a job with a bot, one person of each role, and the small
server in the place of Telegram.

A test puts its parts into `features` and does what a person does: `press` a button by its words,
`write` something, and look at `last` and `chat`. It goes the whole way, through a request for
updates and the list of people to the part, and back through requests to the stand-in. No thread of
the bot runs beside the test. `deliver` sends what was told, and what a part left to `desk.later` is
done after the press was answered, or by `work` where the test sets `held`.
"""

import tempfile
import unittest
from pathlib import Path
from typing import NamedTuple
from unittest import mock

from jobos import files, hermes, paths
from jobos.server import run
from jobos.server.bot import desk, people
from jobos.server.bot.bots import Bots, Reception
from jobos.server.bot.feature import Feature, Person
from jobos.server.store import Store
from tests import telegram_stand_in

OWNER, ADMIN, READER, KEEPER, STRANGER = 11, 12, 13, 14, 99
"""Telegram's numbers of the people: one of each role, and somebody who was not let in."""

NAMES = {OWNER: ("Maria", "maria"), ADMIN: ("Ben", "ben"), READER: ("Ada", ""),
         KEEPER: ("Tom", "tom"), STRANGER: ("Eve", "eve")}

ROLES = {OWNER: "owner", ADMIN: "admin", READER: "subscriber", KEEPER: "maintenance"}

NOW = 1773500000.0
"""When the tests begin, on the clock of the records: 2026-03-14 14:53:20 UTC."""


class Shown(NamedTuple):
    """A message as it stands in somebody's chat."""

    number: int
    text: str
    marks: list[tuple[str, str]]        # each mark with the words that have it
    rows: list[list[str]]               # the words on the buttons
    buttons: dict[str, dict]            # by their words, what Telegram was given of them
    keys: list[list[str]] | None        # the keys beside the message field, [] where they go
    quiet: bool


class BotCase(unittest.TestCase):
    job = "acme"
    has_bot = True                              # whether the job has one when a test begins

    def features(self) -> tuple[Feature, ...]:
        """The parts of the bot beside the menu."""
        return ()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(files.patiently, tmp.cleanup)
        self.home = Path(tmp.name)
        self.dirs = paths.dirs({"JOBOS_HOME": tmp.name})
        self.now = NOW
        self.store = Store(run.store_path(self.dirs), clock=lambda: self.now)
        self.addCleanup(self.store.close)
        # The tests write often, and none of them is about a computer that loses its power.
        self.store._connection.execute("PRAGMA synchronous = OFF")
        self.store.add_job(self.job, "Acme Ltd")
        self.there = telegram_stand_in.StandIn().start()
        self.addCleanup(self.there.stop)
        self.held = False                       # whether `work` is called by the test itself
        self._work = []
        for name, value in (("APART", 0.0), ("PAUSES", (0.01, 0.02))):
            self.patched(desk, name, value)
        self.patched(desk.Line, "later", lambda line, work, who=None: self._work.append(work))
        self.bots = Bots(self.store, self.dirs, self.there.address)
        self.addCleanup(self.bots.end)
        self.bots.add(*self.features())
        if self.has_bot:
            self.connect(self.job)

    def patched(self, where, name: str, value) -> None:
        patch = mock.patch.object(where, name, value)
        patch.start()
        self.addCleanup(patch.stop)

    def connect(self, job: str) -> None:
        """Give the job a bot with one person of each role."""
        files.write_atomic(people.token_file(self.dirs, job), telegram_stand_in.TOKEN,
                           private=True)
        self.store.people.connect(job, 1234567890, telegram_stand_in.NAME,
                                  Person(OWNER, *NAMES[OWNER][:1], "owner", NAMES[OWNER][1]))
        for number, role in ROLES.items():
            if role != "owner":
                self.store.people.wrote(job, number, *NAMES[number])
                self.store.people.give(job, "owner", number, role)

    def agent_has_it(self, name: str | None) -> None:
        """Have JobOS's list name a Hermes agent of this name as the one that has the job."""
        files.write_json(hermes.agents_file(self.dirs), [
            {"home": str(self.home / "agent"), "profile": name, "job": self.job}])

    @property
    def line(self) -> desk.Line:
        return self.bots.line(self.job)

    # What people do

    def press(self, who: int, words: str, on: int | None = None) -> str:
        """Press the button with these words, on the newest message that has it or on the message
        `on`. Returns the short notice that they get, empty where there is none."""
        there = [shown for shown in self.chat(who)
                 if words in shown.buttons and on in (None, shown.number)]
        if not there:
            raise AssertionError(f"no message has the button {words!r}; the last one has "
                                 f"{self.last(who).rows if self.chat(who) else 'no buttons'}")
        return self.press_data(who, there[-1].buttons[words]["callback_data"], there[-1].number)

    def press_data(self, who: int, data: str, on: int = 1) -> str:
        """The same for a button that the chat does not have, as an old message can have it."""
        self.there.presses(who, data, on, *NAMES[who])
        before = len(self.there.of("answerCallbackQuery"))
        self.once()
        [answer] = self.there.of("answerCallbackQuery")[before:]
        return answer.get("text", "")

    def write(self, who: int, text: str | None, picture: bytes | None = None, **more) -> None:
        """Write a message, or send a picture with `text` as its caption."""
        if picture is not None:
            self.there.files["picture.jpg"] = picture
            more = {"photo": [{"file_id": "small.jpg"}, {"file_id": "picture.jpg"}],
                    **({"caption": text} if text else {}), **more}
            text = None
        self.there.writes(who, text, *NAMES[who], **more)
        self.once()

    def once(self) -> None:
        """Have the bot take what has come."""
        Reception(self.line).once(0)
        if not self.held:
            self.work()

    def work(self) -> None:
        """Do what the parts left to `desk.later`."""
        while self._work:
            self._work.pop(0)()

    def deliver(self) -> bool:
        """Send what was told."""
        return self.line.deliver()

    # What they see

    def chat(self, who: int) -> list[Shown]:
        """The messages of the bot in somebody's chat, as they stand there now."""
        return [_shown(number, fields) for number, fields in sorted(self.there.shown.items())
                if fields["chat_id"] == who]

    def last(self, who: int) -> Shown:
        return self.chat(who)[-1]

    def texts(self, who: int) -> list[str]:
        return [shown.text for shown in self.chat(who)]


def _shown(number: int, fields: dict) -> Shown:
    units = fields["text"].encode("utf-16-le")
    marks = [(mark["type"], units[2 * mark["offset"]:2 * (mark["offset"] + mark["length"])]
              .decode("utf-16-le")) for mark in fields["entities"]]
    markup = fields.get("reply_markup", {})
    rows = markup.get("inline_keyboard", [])
    keys = [] if markup.get("remove_keyboard") else markup.get("keyboard")
    return Shown(number, fields["text"], marks, [[button["text"] for button in row]
                                                 for row in rows],
                 {button["text"]: button for row in rows for button in row},
                 keys and [[key["text"] for key in row] for row in keys],
                 fields.get("disable_notification", False))
