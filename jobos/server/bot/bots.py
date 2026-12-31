"""The bots of this server at work: which job has one, what comes for it from Telegram, and to which
part that goes.

`Bots` has the parts and a `Line` for each job that has a bot. It looks into the records which jobs
those are, so a command that connects or disconnects one needs no word with the server. Each bot has
two threads. One waits at Telegram for what people write and press (`Reception`), and the other
sends what is told (`Line.deliver`). A job whose bot does not work goes on as one without a bot.

Who presses or writes is looked up in the list of people each time. Whoever has no role gets no
answer, and in a group nobody does: the bot leaves it.

The number of the next update is kept once one was handled, and before that it is written down that
its handling began. So what was written while the server was away is done when it is back, and
nothing is done twice. Telegram keeps a message for a day and a press for about two and a half
minutes. Of what the server was at when it ended nobody can say how far it came, and the person is
told that.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Callable, NamedTuple

from jobos import paths
from jobos.server.bot import computers, connecting, members, menu, people, settings
from jobos.server.bot.desk import KINDS, PAUSES, PEOPLE, Desk, Line, attempted, raised
from jobos.server.bot.feature import MENU, ROLES, Feature, Person, Press, Screen, named
from jobos.server.bot.telegram import WAIT, Telegram, TelegramError

EVERY = 2.0
"""Seconds from one look at which jobs have a bot to the next."""

LOOKS = 15.0
"""Seconds from one time at which the parts look by themselves to the next (`Feature.look`)."""

QUICK = 2.0
"""For how many seconds a press waits for its part. Then it is answered without a word, so that the
wheel on the button stops, and what comes of it is a message."""

IDLE = 10.0
"""Seconds from one look for what another program told to the next. What the server itself tells
goes out at once."""

ENDING = 5.0
"""Seconds that the end of the bots waits for their threads."""

AGAIN = 60.0
"""The longest pause in seconds before Telegram is asked again after it did not answer."""

NOT_YOURS = "This is no longer for you."

ANOTHER = "This button is from another version of JobOS. Send /menu for the ones of today."

FAILED = "That did not work. The server's log says where it failed."

CUT_OFF = Screen(("JobOS was started anew while it was at something for you. See whether it has "
                  "happened, and ask for it again if it has not.",), ((MENU,),))

TOO_LATE = Screen(("That came too late, so nothing was done with it. Begin again from the menu.",),
                  ((MENU,),))

EARLIER = Screen(("That message is from before this bot was connected anew, so nothing was done "
                  "with it. Begin again from the menu.",), ((MENU,),))

NO_WORDS = Screen(("JobOS takes words and pictures here, and nothing else. Begin again from the "
                   "menu.",), ((MENU,),))

log = logging.getLogger("jobos.server.bot")


class Came(NamedTuple):
    """What comes of a press or of a message: the name of the part whose buttons it has, the least
    role that it is for, and a screen, a short notice or nothing."""

    part: str
    least: str
    what: Screen | str | None


class _Running(NamedTuple):
    number: int
    connected_at: float
    line: Line
    threads: list[threading.Thread]


class Bots:
    """The bots of all jobs."""

    def __init__(self, store, dirs: paths.Dirs, address: str | None = None):
        """`address` is where the tests have their stand-in for Telegram."""
        self.store = store
        self.dirs = dirs
        self.features: dict[str, Feature] = {}
        self.begun = connecting.Begun(store, dirs, address)
        self._address = address
        self._lock = threading.RLock()
        self._running: dict[str, _Running] = {}
        self.add(menu.Home(), computers.Ping(), members.People(), settings.Settings())

    def add(self, *features: Feature) -> None:
        """Take in parts of the bot, in the order of their buttons in the home menu."""
        for feature in features:
            if named(feature.name) in self.features:
                raise ValueError(f"there are two parts called {feature.name}")
            if feature.least not in ROLES or set(feature.tells) - {*KINDS, PEOPLE}:
                raise ValueError(f"the part {feature.name} names a role or a kind of message that "
                                 "there is not")
            feature.bots = self
            self.features[feature.name] = feature

    def desk(self, job: str, part: str) -> Desk | None:
        """What the bot of a job gives the part `part`, None where the job has no bot."""
        line = self.line(job)
        return Desk(line, part) if line else None

    def line(self, job: str) -> Line | None:
        """The way out of the bot that the job has now, None where it has none, or none whose token
        can be read."""
        with self._lock:
            there, running = self.store.people.bot(job), self._running.get(job)
            if running and there and running[:2] == (there.number, there.connected_at):
                return running.line
            if running:
                self._end(self._running.pop(job))
            token = people.token(self.dirs, job) if there else ""
            if not token:
                return None
            line = Line(job, self.store, Telegram(token, self._address), self.features)
            self._running[job] = _Running(there.number, there.connected_at, line, [])
            return line

    # The threads

    def look(self) -> None:
        """Have each job that has a bot be served, and no other."""
        self.begun.forget()
        with self._lock:
            for job in {*(bot.job for bot in self.store.people.bots()), *self._running}:
                line = self.line(job)
                if line is None or self._running[job].threads:
                    continue
                for work, what in ((Reception(line).run, "in"), (self._sending(line), "out")):
                    thread = threading.Thread(target=work, name=f"jobos-bot-{job}-{what}",
                                              daemon=True)
                    self._running[job].threads.append(thread)
                    thread.start()

    def have_looked(self) -> None:
        """Have each part look by itself, for each job that has a bot (`Feature.look`)."""
        for bot in self.store.people.bots():
            for name, feature in self.features.items():
                desk = self.desk(bot.job, name)
                if desk:
                    attempted(lambda: feature.look(desk),
                              f"the look of {name} for the bot of {bot.job}")

    def run(self, stop: threading.Event, every: float = EVERY) -> None:
        """Serve the bots until `stop` is set."""
        looked = float("-inf")
        while not stop.is_set():
            attempted(self.look, "the look for bots")
            if time.monotonic() - looked >= LOOKS:
                looked = time.monotonic()
                attempted(self.have_looked, "the look of the parts")
            stop.wait(every)
        self.end()

    def end(self) -> None:
        """End every bot, and wait a moment for their threads."""
        self.begun.end()
        with self._lock:
            running, self._running = list(self._running.values()), {}
        for one in running:
            self._end(one)
        until = time.monotonic() + ENDING
        for one in running:
            for thread in one.threads:
                thread.join(max(0.0, until - time.monotonic()))
            one.line.join(until - time.monotonic())

    @staticmethod
    def _end(running: _Running) -> None:
        running.line.stop.set()
        running.line.woken.set()
        running.line.through.set()
        running.line.telegram.close()

    @staticmethod
    def _sending(line: Line) -> Callable[[], None]:
        def run() -> None:
            pause = PAUSES[0]
            while not line.stop.is_set():
                line.woken.clear()
                whole = attempted(line.deliver, f"the messages of the bot of {line.job}")
                if line.stop.wait(0) or whole:
                    pause = PAUSES[0]
                    line.woken.wait(IDLE)
                else:
                    line.stop.wait(pause)
                    pause = min(2 * pause, PAUSES[1])
        return run


class Reception:
    """What comes for one bot, one update after the other."""

    def __init__(self, line: Line):
        self.line = line
        self.job = line.job
        self.people = line.store.people
        self._told = 0.0        # when it was last written down that Telegram answers
        self._failed = False

    def run(self) -> None:
        """Take what comes until the bot is ended."""
        attempted(lambda: self.line.store.outbox.cut_off(self.job, CUT_OFF),
                  f"the bot of {self.job}")
        self.line.woken.set()
        pause = PAUSES[0]
        while not self.line.stop.is_set():
            try:
                # The first request waits for nothing, so that it is known at once whether Telegram
                # answers.
                self.once(0 if self._failed or not self._told else WAIT)
                pause = PAUSES[0]
            except TelegramError as error:
                if self.line.stop.is_set():
                    return
                self.failed(error)
                self.line.stop.wait(error.retry_after)
                # A message that gets through ends the wait: whoever has it presses its buttons.
                self.line.through.clear()
                if not self.line.stop.is_set():     # which `Bots._end` sets before `through`
                    self.line.through.wait(pause)
                pause = min(2 * pause, AGAIN)
            except Exception as error:
                # The records can be out of reach for a while, as on a full disk.
                raised(error, f"the bot of {self.job}")
                self.line.stop.wait(AGAIN)

    def once(self, wait: int = WAIT) -> int:
        """Ask Telegram once for what has come, and handle it. Returns how much that was. Raises
        `TelegramError` where Telegram did not answer."""
        updates = self.line.telegram.updates(self.people.first(self.job), wait)
        self.well()
        for update in updates:
            if self.line.stop.is_set():
                break
            self.take(update)
        return len(updates)

    def well(self) -> None:
        """Telegram answered. That is written down when it is news, and else once a minute."""
        if self._failed:
            log.info("the bot of %s reaches Telegram again", self.job)
        if self._failed or time.monotonic() - self._told > 60 or not self._told:
            self.people.well(self.job)
            self._failed, self._told = False, time.monotonic()

    def failed(self, error: TelegramError) -> None:
        """Telegram did not answer. The log says so once until it does again."""
        why = _why(error)
        if not self._failed:
            log.warning("the bot of %s does not work: %s", self.job, why)
        self._failed = True
        attempted(lambda: self.people.failed(self.job, why), f"the bot of {self.job}")

    def take(self, update: dict) -> None:
        """Handle one update, and keep the number of the next one. Where the bot was ended meanwhile
        nobody can say what the person saw, so the update counts as one that was cut off."""
        number = update["update_id"]
        handle = self._handle if self.people.begin(self.job, number) else self._cut_off
        attempted(lambda: handle(update), f"an update for the bot of {self.job}")
        if not self.line.stop.is_set():
            self.people.handled(self.job, number)

    def _handle(self, update: dict) -> None:
        if "callback_query" in update:
            self._pressed(update["callback_query"])
        elif "message" in update:
            self._said(update["message"])
        elif "my_chat_member" in update:
            self._moved(update["my_chat_member"])

    def _cut_off(self, update: dict) -> None:
        """The server ended while it was at this update. Whoever sent it is told, and nothing is
        done again."""
        from_whom = (update.get("callback_query") or update.get("message") or {}).get("from")
        who = self._who(from_whom) if from_whom else None
        if who:
            self.line.show(MENU.of, who.number, CUT_OFF, None, ROLES[0])

    # Who

    def _who(self, sender: dict) -> Person | None:
        """The person of the bot who sent something, None for somebody without a role."""
        number, name, at = people.sender(sender)
        self.people.seen(self.job, number, name, at)
        return self.people.person(self.job, number)

    def _leave(self, chat: dict) -> None:
        """Go out of a group. Nobody there is answered."""
        try:
            self.line.telegram.call("leaveChat", chat_id=chat["id"])
        except TelegramError as error:
            log.info("the bot of %s could not leave a group: %s", self.job, error)

    def _moved(self, moved: dict) -> None:
        """Somebody blocked the bot or started it anew, or put it into a group."""
        chat, status = moved["chat"], moved["new_chat_member"]["status"]
        if chat.get("type") != "private":
            if status in ("member", "administrator", "restricted"):
                self._leave(chat)
        elif status == "kicked":
            self.people.blocked(self.job, chat["id"])
        else:
            self._who(moved["from"])

    # What

    def _pressed(self, press: dict) -> None:
        message = press.get("message") or {}
        if (message.get("chat") or {}).get("type") != "private":
            return self._leave(message["chat"]) if message.get("chat") else None
        who = self._who(press["from"])
        if who is None:
            return self.line.answer(press["id"], NOT_YOURS)
        on = message["message_id"]
        if self.people.is_earlier(self.job, on):
            # The numbers in its buttons can be those of another job.
            return self._do(who, lambda: Came(MENU.of, ROLES[0], EARLIER), None, press["id"])
        return self._do(who, lambda: self._button(who, press.get("data") or "", on), on,
                        press["id"])

    def _button(self, who: Person, data: str, on: int | None) -> Came:
        """What comes of a button, for whoever still has the role that it needs."""
        name, _, rest = data.partition(":")
        feature = self.line.features.get(name)
        if feature is None:
            return Came(MENU.of, ROLES[0], ANOTHER)
        needs = feature.needs(rest)
        if not who.may(needs):
            return Came(MENU.of, ROLES[0], NOT_YOURS)
        why = feature.there(self.job)
        if why:
            return Came(name, needs, Screen((why,), ((MENU,),)))
        return Came(name, needs, feature.pressed(Press(Desk(self.line, name), who, rest, on)))

    def _said(self, message: dict) -> None:
        if message["chat"].get("type") != "private":
            return self._leave(message["chat"])
        who = self._who(message["from"])
        if who is None:
            number, name, at = people.sender(message["from"])
            if self.people.wrote(self.job, number, name, at):
                members.ask(Desk(self.line, members.NAME), number, name, at)
            return None
        picture = _picture(message)
        # What stands under another file is about that file, which no part gets.
        text = message.get("text") or picture is not None and message.get("caption") or ""
        asked = self.line.store.outbox.asked(self.job, who.number)
        if text.startswith("/") and picture is None:
            word = text[1:].split(maxsplit=1)[0] if text[1:].strip() else ""
            data = menu.COMMANDS.get(word.partition("@")[0].lower(), f"{MENU.of}:")
            return self._do(who, lambda: self._button(who, data, None))
        holder = self._holder(who)
        if asked and (asked.part not in self.line.features
                      or holder and self.line.features[holder].is_key(text)):
            asked = None
        if asked and (asked.late or not who.may(asked.least)):
            # Never for the holder: these words can be a reply to one person, and the chat of a
            # meeting is shared with others.
            return self._do(who, lambda: Came(MENU.of, ROLES[0], TOO_LATE))
        name = asked.part if asked else holder
        if name is None:
            return self._do(who, lambda: self._button(who, f"{MENU.of}:", None))
        if not text and picture is None:
            return self._do(who, lambda: Came(MENU.of, ROLES[0], NO_WORDS))
        press, least = Press(Desk(self.line, name), who), self.line.features[name].least
        if asked:
            press, least = press._replace(on=asked.message, what=asked.what), asked.least
        return self._do(who, lambda: Came(name, least, self.line.features[name].said(
            press, text, self.line.telegram.file(picture) if picture is not None else None)))

    def _holder(self, who: Person) -> str | None:
        """The part that takes whatever this person writes now."""
        return next((name for name, feature in self.line.features.items()
                     if who.may(feature.least)
                     and feature.holds(Press(Desk(self.line, name), who))), None)

    def _do(self, who: Person, work: Callable[[], Came], on: int | None = None,
            press: str | None = None) -> None:
        """Do what a press or a message is for, in a thread of its own, and show what comes of it to
        them, if they still have the role for it: the work can take a while, and so can Telegram.

        It is waited for `QUICK` seconds. A press that is not answered by then is answered without a
        word, and a short notice that comes later is a message."""
        once, answered = threading.Lock(), False

        def answer(text: str = "") -> bool:
            nonlocal answered
            with once:
                if press is None or answered:
                    return False
                answered = True
            self.line.answer(press, text)
            return True

        def run() -> None:
            name, least, came = attempted(work, f"a part of the bot of {self.job}") or \
                Came(MENU.of, ROLES[0], FAILED)
            if isinstance(came, str) and came:
                if not answer(came):
                    self.line.show(name, who.number, Screen((came,)), None, least)
                return
            answer()
            if isinstance(came, Screen):
                self.line.show(name, who.number, came, on, least)

        thread = self.line.begin(run, "press")
        thread.join(QUICK)
        if thread.is_alive():
            answer()
            self.line.waits(who.number, thread)


def start(bots: Bots, stop: threading.Event) -> threading.Thread:
    """Serve the bots in a thread of its own. Returns it, which ends once `stop` is set and which
    the caller joins before it closes the records."""
    thread = threading.Thread(target=bots.run, args=(stop,), name="jobos-bots", daemon=True)
    thread.start()
    return thread


def _picture(message: dict) -> str | None:
    """Telegram's name for the picture in a message, the largest form of it."""
    if message.get("photo"):
        return message["photo"][-1]["file_id"]
    file = message.get("document") or {}
    return file["file_id"] if str(file.get("mime_type")).startswith("image/") else None


def _why(error: TelegramError) -> str:
    """Why a bot does not work, and what a person can do about it."""
    if error.status in (401, 404):
        return ("Telegram does not know its token any more. Disconnect the bot, and connect it "
                "with the token that @BotFather gives now")
    if error.status == 409:
        return ("another program reads the messages of this bot too, and Telegram gives each to "
                "one reader. JobOS needs a bot of its own")
    return error.said
