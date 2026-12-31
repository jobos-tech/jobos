"""The tasks of a job in its bot, for the owner and the admins: whose each message of the work chats
is, and of each the reply that the agent wrote, with what it rests on.

The list has the headings of the page's view Tasks in their order, as `jobos server tasks` has them
too (`jobos.server.tasks_cli`). A card is the message by which the person is told of a reply
(`jobos.server.telling`), with buttons in the place of an answer. What is secret in the words of a
chat is left out of both, because Telegram keeps what goes through it.

Nothing here decides anything about a task. A press calls what the page calls for the same button,
and what that refuses is said in its words. JobOS sends nothing to a colleague: the person copies a
reply and sends it themselves.

A person who wants another reply writes it as their next message. It is shown to them as it would be
kept, and kept once they say so. Until then the memory of the server alone has it, so a server that
was started anew says that it is over.

The bot tells the same people when a reply is ready (`telling.for_the_bot`): of one with its card,
and of several that came together with a list. Where the person has chosen another place for that in
the settings of their agent it tells nothing, and Settings says so.
"""

from __future__ import annotations

import secrets
import threading
from typing import NamedTuple

from jobos import paths
from jobos.server import clock, looks, promises, rests, telling
from jobos.server.bot import autopilot, times
from jobos.server.bot.feature import (COPIED, MENU, Bold, Button, Exact, Feature, Press, Screen,
                                      in_rows)
from jobos.server.tasks import PREVIEW, TasksError

PAGE = 8
"""How many tasks one message lists."""

WAITS = 1800.0
"""For how many seconds the bot waits for the words of a reply."""

ON_A_BUTTON = 24
"""How many characters of a name stand on a button."""

NOT_READ = ("Nothing is read for this job yet: no reader has delivered its chats. To switch one "
            "on, run jobos client reader on --name NAME on the computer that is recorded, with the "
            "name that your chats show for you, and --name again with the one that colleagues call "
            "you by.")
"""The page has the same sentence (`pagefiles/common.js`)."""

NO_WORDS = "A reply has words. Write them here."

LATE = "There is another reply by now, or none. The task is shown as it is."

OVER = "That is over. Press Edit to write the reply again."

CLOSINGS = {"done": ("done", "Is task {} done?", "Yes, it is done"),
            "drop": ("dismissed", "Dismiss task {}?", "Yes, dismiss it")}
"""The two ways to take a task off the list, by the data of their buttons: the word of the records,
and the question that is asked where a reply is ready."""


class _Typed(NamedTuple):
    """A reply that somebody has written, and has not said yet that it is to be kept."""

    name: str
    task: int
    draft: int
    """The reply that was before them when they pressed Edit."""

    text: str


TOLD_WITHIN = 86400.0
"""For how many seconds a message about a reply waits for the network. Nobody else tells of that
reply any more, and a colleague still waits for it after an hour."""

_TOLD_BY = {
    "agent": "Your agent sends the replies to the place that you have named for them, and this bot "
             "does not tell of them. With {gives} --replies bot it does.",
    "here": "The computer that reads your chats says when a reply is ready, and this bot does not. "
            "With {gives} --replies bot it does.",
}


def told_elsewhere(store, dirs: paths.Dirs, job: str) -> str:
    """That the person is told of a ready reply by something else than the bot of the job, and
    which command has the bot do it, for the agent that has the job. Empty where the bot does it
    (`Looks.told_by`), and where no agent has asked for work, so that there are no such replies."""
    from jobos import hermes        # which imports the server's modules

    if store.looks.today(job, store.clock())["asked_at"] is None:
        return ""
    return _TOLD_BY.get(store.looks.told_by(job), "").format(gives=hermes.gives(dirs, job)[-1])


class Tasks(Feature):
    """The list, and a card for each task."""

    name = "tasks"
    label = "Tasks"
    least = "admin"
    tells = ("replies",)

    def __init__(self):
        self._guard = threading.Lock()
        self._typed: dict[tuple[str, int], _Typed] = {}     # the last of each person, by the job

    def pressed(self, press: Press) -> Screen | str | None:
        what, *rest = press.data.split(":")
        number, draft, *_ = *(int(one) for one in rest if one.isdecimal()), 0, 0
        try:
            if what == "show":
                return self._card(press.job, number)
            if what in CLOSINGS:
                return self._close(press.job, what, number, draft)
            if what == "again":
                self.bots.store.tasks.mine(press.job, number, "bot")
                return self._card(press.job, number)
            if what == "edit":
                return self._edit(press, number, draft)
            if what == "keep":
                return self._keep(press, "".join(rest))
        except TasksError as error:
            return _sentence(str(error))
        return self._list(press.job, "aside" if what == "aside" else "open", number)

    def beside(self, job: str) -> tuple[str, tuple[Button, ...]]:
        return told_elsewhere(self.bots.store, self.bots.dirs, job), ()

    # The message about what is ready

    def look(self, desk) -> None:
        store = self.bots.store
        told = telling.for_the_bot(store, desk.job, store.clock(), desk.since)
        if told is not None:        # it is noted as told, so nothing of it comes twice
            desk.tell("replies", secrets.token_hex(8), self._told(desk.job, **told),
                      least=self.least, until=store.clock() + TOLD_WITHIN)

    def _told(self, job: str, tasks: tuple | list = (), last: str = "", text: str = "") -> Screen:
        """The message about these tasks, or about what is wrong (`text`)."""
        if text:
            return Screen((text,), (BACK,))
        if len(tasks) == 1:
            screen = self._card(job, tasks[0])
        else:
            store = self.bots.store
            lines, buttons = self._lines(job, [store.tasks.task(job, number)
                                               for number in tasks[:PAGE]])
            if len(tasks) > PAGE:
                lines.append(f"and {len(tasks) - PAGE} more")
            screen = Screen((Bold(f"{len(tasks)} tasks are yours."),
                             *(f"\n{line}" for line in lines)), (*in_rows(buttons), BACK))
        return screen._replace(parts=(*screen.parts, f"\n\n{last}")) if last else screen

    # The list

    def _lines(self, job: str, tasks: list[dict]) -> tuple[list[str], list[Button]]:
        """A line for each of these tasks, and the button that opens it."""
        store = self.bots.store
        by, now = clock.of(store, job), store.clock()
        stands = {} if store.looks.today(job, now)["asked_at"] is None else \
            store.looks.standings(job, now)
        lines, buttons = [], []
        for task in rests.listed(store, job, tasks, PREVIEW):
            lines.append(_line({**task, "standing": stands.get(task["id"])}, by, now))
            buttons.append(Button(f"{task['id']} {telling._line(_whom(task), ON_A_BUTTON)}",
                                  f"show:{task['id']}"))
        return lines, buttons

    def _list(self, job: str, state: str, first: int) -> Screen:
        """The tasks that are open, or those that are set aside: a page of them, from the `first`
        on."""
        from jobos.server import tasks_cli      # which imports the module that takes this part in
        store = self.bots.store
        store.looks.over(job)       # no task is said to be with an agent whose time is up
        by, now = clock.of(store, job), store.clock()
        today, unread = store.looks.today(job, now), telling.unread(store, job, now)
        asks = None if today["asked_at"] is None else store.looks.asks(job, now)
        listed = [(f"{says} \u00b7 {len(under)}", task) for says, under in tasks_cli._grouped(
            store.tasks.tasks(job, state), state, str(by.date(now)), asks) for task in under]
        first = first if first < len(listed) else 0
        here = listed[first:first + PAGE]
        lines, buttons = self._lines(job, [task for _, task in here])
        parts, heading = [Bold("Set aside" if state == "aside" else "Tasks")], ""
        if unread:                  # what follows is as old as that
            parts.append(f"\n{unread[1][:1].upper()}{unread[1][1:]}")
        for (says, _), line in zip(here, lines):
            if says != heading:
                heading = says
                parts += ["\n\n", Bold(says)]
            parts.append(f"\n{line}")
        aside = store.tasks.aside(job) if state == "open" else {}
        said = [] if listed else [self._nothing(job, state, by, now)]
        if aside:
            said.append(f"Set aside: {tasks_cli._reasons_of(aside)}.")
        if state == "open" and asks is not None:
            said.append(tasks_cli._used(today) if asks else _stopped(today, by, now))
        turns = [Button("Back", f"{state}:{max(0, first - PAGE)}")] if first else []
        if first + PAGE < len(listed):
            turns.append(Button("More", f"{state}:{first + PAGE}"))
        ways = [Button("Set aside", "aside")] if aside else []
        if state == "aside":
            ways = [Button("Tasks")]
        return Screen((*parts, *(f"\n\n{one}" for one in said)),
                      (*in_rows(buttons), tuple(turns), (*ways, MENU)))

    def _nothing(self, job: str, state: str, by: clock.Clock, now: float) -> str:
        """Why the list is empty."""
        if state == "aside":
            return "Nothing is set aside."
        kept = self.bots.store.tasks
        if not kept.reader(job):
            return NOT_READ
        last = kept.last(job)
        read = "" if last is None else \
            f" The last message was read at {times.written(by, last, now)}."
        return f"Nothing waits for you.{read}"

    # A card

    def _card(self, job: str, number: int, sure: str = "") -> Screen:
        """A task with what can be done with it. `sure` is the way of `CLOSINGS` that the person has
        chosen, and is asked whether they mean it."""
        store = self.bots.store
        store.looks.over(job)
        kept = store.tasks.task(job, number)
        if kept["part_of"] is not None:         # it goes where that one goes
            return self._card(job, kept["part_of"], sure)
        by, now = clock.of(store, job), store.clock()
        task = telling.for_a_messenger(store, job, kept)
        ready = telling._ready(task)
        # A messenger is not given a password, and a reply without it is not the one to send.
        is_whole = [one["text"] for one in ready] == [one["text"] for one in telling._ready(kept)]
        parts = [Exact(part) if isinstance(part, telling.Reply) else part
                 for part in telling.card(store.job(job), task, by, now)]
        said = self._stands(job, task, by, now)
        if not is_whole:
            said.append("Something secret is left out of the reply here. The page has all of it.")
        elif any(len(one["text"]) > COPIED for one in ready):
            said.append("A tap on the reply copies it.")
        if said:
            parts.append("\n\n" + " ".join(said))
        if sure and ready:
            _, asks, yes = CLOSINGS[sure]
            return Screen((*parts, "\n\n", Bold(asks.format(task["id"])),
                           " The reply is not offered any more then."),
                          ((Button(yes, f"{sure}:{task['id']}:{ready[0]['id']}"),
                            Button("No", f"show:{task['id']}")),))
        return Screen(tuple(parts), (*self._does(task, ready, is_whole),
                                     tuple(autopilot.offers(store, job, kept)), BACK))

    @staticmethod
    def _does(task: dict, ready: list[dict], is_whole: bool) -> tuple[tuple[Button, ...], ...]:
        """The buttons of a card in their rows: for its reply, and below for the task."""
        number, promise = task["id"], promises.is_one(task)
        if task["state"] in ("aside", "closed"):
            return ((Button("Open again", f"again:{number}"),),) \
                if task["why"] != promises.NO_PROMISE else ()
        copies = [Button("Copy" if len(ready) == 1 else
                         f"Copy: {telling._line(one['label'], ON_A_BUTTON)}", copy=one["text"])
                  for one in ready if is_whole and len(one["text"]) <= COPIED]
        edit = [Button("Edit", f"edit:{number}:{ready[0]['id']}")] if ready else []
        off = [Button("It is done", f"done:{number}")]
        if not promise:
            off.append(Button("Dismiss", f"drop:{number}"))
        return *in_rows([*copies, *edit]), tuple(off)

    def _stands(self, job: str, task: dict, by: clock.Clock, now: float) -> list[str]:
        """What is said of a task under its message: why it is off the list, for whom the person
        waits, or why it has no reply yet."""
        from jobos.server import tasks_cli
        store, state = self.bots.store, task["state"]
        whom = telling._line(task["whom"], telling.LINE)
        if state in ("aside", "closed"):
            return [f"It is {'set aside' if state == 'aside' else 'closed'}: "
                    f"{tasks_cli.WHY.get(task['why'], task['why'])}."]
        if telling._ready(task):
            return [f"Once you have sent your reply, you wait for {whom}."] if whom else []
        if state == "waiting":
            return [f"You wait for {whom}."] if whom else []
        today = store.looks.today(job, now)
        stands = None if today["asked_at"] is None else store.looks.standing(job, task["id"], now)
        if not stands:
            return ["It is with your agent."] if state == "working" else []
        why = _stopped(today, by, now) if stands["word"] == "nobody" else stands["sentence"]
        return [tasks_cli.WANTED, why] if stands["asked"] and stands["word"] != "asked" else [why]

    # What a person does with it

    def _close(self, job: str, what: str, number: int, draft: int) -> Screen:
        """Take a task off the list. Where a reply is ready that goes with it, that is asked first,
        and the yes is for the reply that they had before them."""
        store, sure = self.bots.store, ""
        with store._lock:       # no agent stores another reply between the look and the closing
            ready = telling._ready(store.tasks.task(job, number))
            if ready and ready[0]["id"] != draft:
                sure = what
            else:
                store.tasks.close(job, number, CLOSINGS[what][0], "", "bot")
        return self._card(job, number, sure)

    def _edit(self, press: Press, number: int, draft: int) -> str | None:
        """Ask for the words of a reply in the place of the one that they have before them."""
        ready = telling._ready(self.bots.store.tasks.task(press.job, number))
        if not ready or ready[0]["id"] != draft:
            press.desk.show(press.who, self._card(press.job, number), on=press.on,
                            least=self.least)
            return LATE
        press.desk.ask(press.who, f"{number}:{draft}", (
            f"Write your reply to task {number} here, as it should be. You see it again before it "
            "is kept. A tap on the one above copies it, for what you want to keep of it."),
            seconds=WAITS, least=self.least)
        return None

    def said(self, press: Press, text: str, picture: bytes | None) -> Screen | None:
        number, _, draft = press.what.partition(":")
        if not text:
            press.desk.ask(press.who, press.what, NO_WORDS, seconds=WAITS, least=self.least)
            return None
        return Screen((f"Your reply to task {number}:\n\n", Exact(text),
                       "\n\nIs it to be kept in the place of the other one? JobOS sends nothing."),
                      ((Button("Keep it", self._keeps(press, int(number), int(draft), text)),
                        Button("Write it again", f"edit:{number}:{draft}")),
                       (Button("Leave the other one", f"show:{number}"),)))

    def _keeps(self, press: Press, number: int, draft: int, text: str) -> str:
        """What the button has that keeps these words, and those of no earlier message."""
        typed = _Typed(secrets.token_hex(4), number, draft, text)
        with self._guard:
            self._typed[press.job, press.who.number] = typed
        return f"keep:{typed.name}"

    def _keep(self, press: Press, name: str) -> Screen | str:
        """Keep the words that somebody wrote. Where an agent stored another reply since they
        pressed Edit, they are shown that one first and asked once more."""
        store, whose = self.bots.store, (press.job, press.who.number)
        with self._guard:
            typed = self._typed.get(whose)
            if typed is None or typed.name != name:
                return OVER
            del self._typed[whose]
        with store._lock:       # and no agent stores one between the look and the keeping
            ready = telling._ready(store.tasks.task(press.job, typed.task))
            is_another = bool(ready) and ready[0]["id"] != typed.draft
            if not is_another:
                store.tasks.draft(press.job, typed.task, typed.text)
        card = self._card(press.job, typed.task)
        if not is_another:
            return card
        keeps = self._keeps(press, typed.task, ready[0]["id"], typed.text)
        return Screen((*card.parts, "\n\n", Bold("This reply was stored while you wrote yours."),
                       " Is yours to be kept in its place?\n\n", Exact(typed.text)),
                      ((Button("Keep mine", keeps),
                        Button("Leave this one", f"show:{typed.task}")),))


BACK = (Button("Tasks"), MENU)


def _whom(task: dict) -> str:
    """Who asks, or for whom the person waits."""
    if task["who"] == "other" and task["whom"]:
        return task["whom"]
    return "You promised it" if promises.is_one(task) else task["author"]


def _line(task: dict, by: clock.Clock, now: float) -> str:
    """A task in the list: its number, who asked, in which chat and when, what is asked, and what
    there is to do with it."""
    from jobos.server import tasks_cli
    who, title, said = telling._line(_whom(task), telling.LINE), telling._line(task["title"]), ""
    if promises.is_one(task):
        words = telling._line(task["text"], telling.FIRST)
        if task["promised"]:
            said = promises.where(task["promised"],
                                  lambda moment: telling._when(moment, by, now))
    else:
        words = telling._line(task["what"]) or telling._quoted(task["text"], telling.FIRST)
        if title not in ("", telling._line(task["author"])):
            said = f"in {telling._quoted(title, telling.LINE)}"
    if task["state"] == "aside" and task["own"]:
        stands = (f"You wrote here at {times.written(by, task['own']['sent'] / 1000, now)}, after "
                  f"the question: {telling._quoted(task['own']['text'], telling.FIRST)}")
    else:
        stands = tasks_cli._stands({**task, "by": telling._by(task, by, now).removeprefix(" by ")})
    about = ", ".join(filter(None, (who, said, telling._when(task["filed"], by, now))))
    return (f"{task['id']}  {about}: {telling._sentence(words)}"
            f"{f' {_sentence(stands)}' if stands else ''}")


def _stopped(today: dict, by: clock.Clock, now: float) -> str:
    """That no agent asks for work any more, and since when."""
    at = today["asked_at"]
    return looks.sentence("nobody", since="" if at is None else times.written(by, at, now))


def _sentence(text: str) -> str:
    """Words of another module as a sentence that stands alone."""
    return telling._sentence(f"{text[:1].upper()}{text[1:]}")
