"""Two weeks of a job in which each number that `jobos.server.drafts_numbers` counts is another one,
so that none can stand for another.

They are written by the functions of the product alone: what a reader delivers, the looks that an
agent asks for, the results that it stores, and what the person does with them. Every text is made
of words that stand nowhere else (`Fortnight.words`), so whatever a program prints of these records
can be searched for them.
"""

import calendar
import itertools
import string

from jobos import ring
from jobos.server import clock, drafts, forgetting, telling
from jobos.server.store import Store
from tests.test_server_tasks import Clock, delivery, read
from tests.test_usage_server import leave

MINUTE, HOUR, DAY = 60, 3600, 86400
FIRST = calendar.timegm((2026, 3, 2, 0, 0, 0))
LAST = FIRST + 14 * DAY
QUIET = 6
"""The day of the fortnight on which nobody writes."""

SCENES = 10
"""How many things happen on one day at the most. Each has twenty minutes and more."""

NUMBERS = {
    "days": 13,
    "messages": {"all": 187, "meant": 157},
    "short": {"all": 25, "answered": 10},
    "not_named": {"all": 30, "answered": 12},
    "looks": {"all": 114, "asked": 23, "reply": 79, "open": 16, "no_reply": 9, "given_up": 3,
              "overtaken": 6, "at_work": 1},
    "replies": {"all": 106, "in_a_chat": 26, "as_written": 22, "changed": 14, "sent_back": 20,
                "not_used": 18, "overtaken": 15, "waiting": 17},
    "changed_by": 0.18,
    "sent_later": 2,
    "no_reply": {"all": 19, "answered": 8, "brought_back": 4},
    "loose": {"all": 27, "changed": 11, "of": 103},
    "wrong": {"all": 21, "sent": 5},
    "unread": {"all": 7, "of": 34},
    "seconds": {"half": 214, "most": 226, "of": 28},
    "tokens": {"a_look": 14_200, "new": 1_511_003, "output": 107_815, "at_least": False},
}
"""What is to be counted from `FIRST` to `LAST`. `Fortnight.live` says what each scene adds."""


class Fortnight:
    """The records of the jobs `acme` and `globex` in the file `path`, beside the server's state
    directory `state`. `live` has the two weeks of `acme` happen, and some of the same before them
    and to `globex`."""

    def __init__(self, path, state):
        self.clock, self.root, self.state = Clock(FIRST - 2 * DAY), path.parent, state
        self.state.mkdir(exist_ok=True)
        self.store = Store(path, clock=self.clock)
        # Nothing here has to outlast a power cut, and waiting for the disk is most of the time.
        self.store._connection.execute("PRAGMA synchronous = OFF")
        self._drawn = map("".join, itertools.product(string.ascii_lowercase, repeat=4))
        self.texts: list[str] = []
        self.person = self.words(2).title()
        self.computers = {}
        for job in ("acme", "globex"):
            self.job = job
            self.store.add_job(job, self.words(2).title())
            self.store.job_settings.change(job, {
                "zone": "UTC", "looks": 100, "person": self.person,
                "description": self.words(6), "style": self.words(4)}, "command")
            self.computers[job], _ = self.store.pair(self.store.invite(job), self.words(), "linux")
            self.there()
            self.next()     # what is asked before an agent asks for work is never looked at
        self.job = "acme"

    def words(self, count=1):
        """So many words that stand nowhere else."""
        new = [f"zq{next(self._drawn)}" for _ in range(count)]
        self.texts += new
        return " ".join(new)

    # The person, their colleagues and the agent

    def passes(self, seconds):
        self.clock.now += seconds

    def there(self, ago=MINUTE):
        """The computer of the job made a recording that ended so many seconds ago."""
        client, ended = self.computers[self.job], int(self.clock.now - ago)
        self.store.record_segment(client.id, self.job, ring.segment_name(ring.VIDEO, ended - 200),
                                  ring.VIDEO, ended - 200, 10, f"{ended:064x}", ended)

    def chat(self, kind="two"):
        """A chat in which nobody has written yet."""
        author = self.words(2).title()
        return {"id": f"19:{self.words()}@thread.v2", "author": author, "kind": kind,
                "title": author if kind == "two" else self.words(3)}

    def comes(self, chat, text=None, ago=90, **more):
        """Somebody wrote in a chat so many seconds ago, and it is read now. -> the number of the
        task, the message and its text."""
        text = text or f"{self.words(6)}?"
        message = self.message(chat["author"], text, ago, **{"quote": self.words(2), **more})
        self.reads(chat, message)
        return self.newest("tasks"), message, text

    def writes(self, chat, text, ago=0.0, **more):
        """The person wrote in a chat so many seconds ago, and it is read now."""
        self.reads(chat, self.message(self.person, text, ago, **more))

    def deletes(self, chat, message):
        """The author of a message has deleted it, or a page that is slow shows nothing of it."""
        self.reads(chat, {**message, "text": "", "quote": "", "files": [], "gone": True})

    def message(self, author, text, ago=0.0, **more):
        sent = round(1000 * (self.clock.now - ago))
        return {"id": str(sent), "author": author, "sent": sent, "text": text, "quote": "",
                "files": [f"{self.words()}.txt"], "images": 0, "context": False, **more}

    def reads(self, chat, *messages):
        self.store.tasks.file(self.job, "c_reader", delivery(
            read(*messages, chat=chat["id"], title=chat["title"], kind=chat["kind"]),
            names=(self.person,), since=1000 * (FIRST - 30 * DAY)))

    def newest(self, table):
        return self.store._one(f"SELECT MAX(id) FROM {table}")[0]

    def next(self):
        """The look that an agent is given which asks for work now, and which gets its chat."""
        look = self.store.looks.next(self.job, False, self.clock.now)["look"]
        if look is not None:
            drafts.for_look(self.store, self.root, self.job, look, self.by())
        return look

    def by(self):
        return clock.of(self.store, self.job)

    def stores(self, *tasks, writer="look", outcome="reply", **more):
        """An agent stores what came of these tasks. -> the text of a reply."""
        body = {"tasks": list(tasks), "writer": writer, "outcome": outcome, **more}
        if outcome != "nothing":
            body["what"] = self.words(3)
        if writer == "look":
            body["look"] = self.look
        if outcome == "reply":
            if writer != "look":
                body["seen"] = drafts.for_chat(self.store, self.root, self.job, tasks[0],
                                               self.by())["seen"]
            if not {"text", "choices"} & set(body):
                body["text"] = f"{self.words(10)}."
        drafts.settle(self.store, self.root, self.job, body, self.by(), self.clock.now)
        return body.get("text")

    def asks(self, task, word=None):
        """The person asks for a reply, or for another one, and says why."""
        drafts.ask(self.store, self.job, task, word, self.clock.now, "page")

    def tells(self, why=None):
        """An agent sends what there is to tell, message by message, or cannot."""
        tell = self.store.looks.next(self.job, True, self.clock.now)["tell"]
        assert tell, "there is nothing to tell of"
        while tell:
            self.store.looks.told(self.job, tell["looks"], self.clock.now, why)
            tell = self.store.looks.next(self.job, True, self.clock.now)["tell"]

    # Scenes, each in a chat of its own

    def scene(self, does, *args, **more):
        """Have something happen twenty minutes after the last thing, or on the next morning."""
        if self.happened % SCENES == 0:
            day = self.happened // SCENES
            self.clock.now = max(FIRST + (day + (day >= QUIET)) * DAY + 8 * HOUR, self.clock.now)
        self.happened += 1
        self.passes(20 * MINUTE)
        self.there()
        does(*args, **more)

    def reply(self, writer, became, *how, told=None, loose=False, wrong=False, after=60.0,
              forgotten=False):
        """Somebody asks something, an agent writes a reply, and this becomes of it. The writer is a
        look by the `rule`, one that the person `asked` for, or an agent in a `chat` with them."""
        chat = self.chat()
        if told == "away":      # the person's computer rests for two hours, and another one records
            self.passes(2 * HOUR)
            self.job = "globex"
            self.there(HOUR)
            self.job = "acme"
        task, message, asked = self.comes(chat, ago=HOUR if told == "away" else 90)
        self.there()
        more = {"text": f"{self.words(10)} {self.words()}7."} if loose else {}
        if writer == "asked":
            self.asks(task)
        if writer in ("rule", "asked"):
            self.look = self.next()
            text = self.stores(task, **more)
        else:
            text = self.stores(task, writer=writer, **more)
        self.message_about(told)
        becomes = getattr(self, became)
        becomes(chat, task, text, *how, **({"after": after} if became == "sent" else
                                           {"message": message, "asked": asked}))
        if wrong:
            drafts.wrong(self.store, self.job, task, self.clock.now, "page")
        if forgotten:
            forgetting.forget_words(self.store, self.job, task, self.clock.now, "command")

    def message_about(self, told):
        """The person is told of the reply that was just written: `sent`, or at once by the icon
        (`here`), `failed`, or `away`, which is sent to somebody who was away when it was asked."""
        if told in ("sent", "here"):
            self.passes(self.waits.pop() - 90)
        elif told:
            self.passes(MINUTE)
        if told == "here":
            assert telling.for_the_icon(self.store, self.job, self.clock.now)["say"]
        elif told:
            self.tells("2" if told == "failed" else None)

    def sent(self, chat, task, text, changed=0, after=60.0):
        """The person sends the reply so many seconds later, with so many of its words changed."""
        words = text.split()
        self.passes(after)
        self.writes(chat, " ".join([self.words() for _ in range(changed)] + words[changed:]))

    def respaced(self, chat, task, text, **_):
        self.passes(MINUTE)
        self.writes(chat, text.upper().replace(" ", "\n"))

    def not_used(self, chat, task, text, how, message, asked):
        """The person does something else than to send it."""
        self.passes(MINUTE)
        if how == "own_words":
            self.writes(chat, self.words(5))
        elif how == "quotes":
            self.writes(chat, self.words(5), quote=asked)
        elif how == "closes":
            self.store.tasks.close(self.job, task, "dismissed", self.words(3), "page")
        elif how == "takes":
            self.store.tasks.mine(self.job, task, "page")
        else:
            drafts.wait(self.store, self.job, task, self.words(2), self.clock.now, "page")

    def overtaken(self, chat, task, text, how, message, asked):
        """The author changes the message, or takes it back, or the words of the reply go."""
        self.passes(MINUTE)
        if how == "edited":
            self.reads(chat, {**message, "text": f"{self.words(6)}?"})
            self.store.tasks.close(self.job, self.newest("tasks"), "dismissed", way="page")
        elif how == "deleted":
            self.deletes(chat, message)
        else:
            forgetting.forget_words(self.store, self.job, task, self.clock.now, "command")

    def waiting(self, chat, task, text, **_):
        """The person has not looked at it yet."""

    def back(self, chat, task, text, again, became, *how, word=True, wrong=False, **more):
        """The person wants another reply, which a look writes or an agent in a chat, and this
        becomes of that one. What they say goes along, or somebody forgets to hand it on."""
        self.passes(MINUTE)
        word = self.words(2) if word else None
        loose = {"text": f"{self.words(10)} {self.words()}7."} if how else {}
        if again == "asked":
            self.next()
            self.asks(task, word)
            self.look = self.next()
            if became == "given_up":
                return self.gives_up()
            text = self.stores(task, **loose)
            self.passes(MINUTE)
            self.tells()
        else:
            text = self.stores(task, writer=again, **({"word": word} if word else {}), **loose)
        getattr(self, became)(chat, task, text, *how, **({} if became == "sent" else more))
        if wrong:
            drafts.wrong(self.store, self.job, task, self.clock.now, "page")

    def gives_up(self):
        """Two tries of a look are over, and nothing was stored."""
        for _ in range(2):
            self.passes(10 * MINUTE)
            self.there()
            self.next()

    def choices(self):
        """One reply of which there are two to choose from, and the person sends the second."""
        chat = self.chat()
        task, *_ = self.comes(chat)
        two = [f"{self.words(10)}." for _ in range(2)]
        self.stores(task, writer="chat",
                    choices=[{"label": self.words(), "text": text} for text in two])
        self.passes(MINUTE)
        self.writes(chat, two[1])

    def read_late(self):
        """The person has sent the reply before the message about it came, and that is read last."""
        chat = self.chat()
        task, *_ = self.comes(chat)
        self.look = self.next()
        text = self.stores(task)
        self.passes(self.waits.pop() - 90)
        self.tells()
        self.passes(30)
        self.writes(chat, text, ago=100)

    def of_a_package(self):
        """A pass of another maker writes a reply. It is none of the agent's."""
        chat = self.chat()
        task, *_ = self.comes(chat)
        text = self.stores(task, writer="package")
        self.passes(MINUTE)
        self.writes(chat, text)

    def two_replies(self):
        """Two messages of one chat have a reply each."""
        chat, late = self.chat(), self.waits.pop()
        earlier, later = sorted((late, self.waits.pop()))
        tasks = [self.comes(chat, ago=90 + later - earlier)[0], self.comes(chat)[0]]
        self.look = self.next()
        for task in tasks:
            self.stores(task)
        self.passes(earlier - 90)
        self.tells()

    def one_for_three(self):
        """One reply answers three messages, and the first of them has waited longest."""
        chat = self.chat()
        tasks = [self.comes(chat, ago=ago)[0] for ago in (92, 91, 90)]
        self.look = self.next()
        self.stores(*reversed(tasks))
        self.passes(self.waits.pop() - 92)
        self.tells()

    def open(self, outcome, asked=False, then=""):
        """A look finds no reply: something is missing for one, or something is to be done."""
        chat = self.chat()
        task, *_ = self.comes(chat)
        if asked:
            self.asks(task)
        other = self.comes(chat, ago=80)[0] if then == "with one that needs none" else None
        self.look = self.next()
        self.passes(30)
        if other:
            self.stores(other, outcome="nothing", text=self.words(4))
        self.stores(task, outcome=outcome,
                    **{"text" if outcome == "missing" else "to_do": self.words(4)})
        self.passes(MINUTE)
        if then == "a reply":           # the person says what was missing, and it is empty again
            text = self.stores(task, writer="chat")
            self.passes(MINUTE)
            self.writes(chat, text)
            self.store.tasks.mine(self.job, task, "page")
        elif then == "opened again":
            self.store.tasks.close(self.job, task, "done", way="page")
            self.store.tasks.mine(self.job, task, "page")

    def nothing(self, answers, back="", vanishes=False):
        """A look says of two messages that they need no reply. The person writes in the chat all
        the same, or much `later` of something else, or quotes the second of them after somebody
        else wrote again, or brings the first one back and has a reply to it written."""
        chat = self.chat()
        first, message, _ = self.comes(chat, ago=95)
        second, _, asked = self.comes(chat)
        self.look = self.next()
        self.passes(30)
        for task in (first, second):
            self.stores(task, outcome="nothing", text=self.words(4))
        self.passes(5 * MINUTE)
        if vanishes:                    # a page that was slow showed nothing of it for a moment
            self.deletes(chat, message)
            self.passes(MINUTE)
            self.reads(chat, message)
        if back:
            self.store.tasks.mine(self.job, first, "page")
        if back == "for a reply":
            self.passes(MINUTE)
            self.stores(first, writer="chat")
            self.tells()
        if answers == "later":
            self.passes(HOUR)
        if answers in ("next", "later"):
            self.writes(chat, self.words(3))
        elif answers == "quotes":
            self.comes(chat, self.words(2), ago=30)
            self.writes(chat, self.words(3), quote=asked)

    def talk(self, kind, answered, quoted, others):
        """A chat with messages that a rule leaves out when they are filed: each is so many words
        long. The next message is the person's behind so many of them, and so many are quoted once
        somebody else has written again."""
        chat = self.chat(kind)

        def said():
            text = self.words(2) if kind == "two" else self.words(5)
            # The beginning by which a quote is known has twenty letters.
            text = text.replace("zq", "zqzqzqzqzq") if kind == "two" else text
            self.comes(chat, text, ago=0)
            self.passes(1)
            return text

        for _ in range(answered):
            said()
            self.writes(chat, self.words(3))
            self.passes(1)
        for _ in range(quoted):
            text = said()
            said()
            self.writes(chat, self.words(3), quote=text)
            self.passes(1)
        for _ in range(others):
            said()

    def faster(self, how):
        """The person is faster than a look that is at work, or the author deletes the message."""
        chat = self.chat()
        task, message, asked = self.comes(chat)
        self.look = self.next()
        self.passes(30)
        if how == "deleted":
            self.overtaken(chat, task, "", how, message, asked)
        else:
            self.not_used(chat, task, "", how, message, asked)

    def lost(self):
        """A look at a message that comes back with nothing."""
        self.comes(self.chat())
        self.look = self.next()
        self.gives_up()

    def none_of_it(self):
        """Some of everything, which is not to be counted: it is of another time or another job."""
        self.waits = [130, 120, 110]
        self.reply("rule", "sent", told="sent", after=4.0, loose=True, wrong=True)
        self.reply("asked", "back", "asked", "sent", 2, told="sent")
        self.reply("chat", "waiting", told="sent")
        self.open("missing")
        self.nothing("next", "for a reply")
        self.talk("two", 1, 1, 1)
        self.talk("group", 1, 1, 1)
        self.lost()

    def live(self):
        """The two weeks. Before each group of scenes stands what it adds."""
        self.clock.now = FIRST - DAY + 8 * HOUR
        self.none_of_it()
        self.takes(FIRST - 1, new=77, output=7)
        # The seconds from 28 messages to what the person was told of the reply, in no order.
        self.waits = [201 + 11 * number % 28 for number in range(28)]
        self.happened = 0
        # A message from before midnight, whose look and reply are of the first day.
        self.clock.now = FIRST
        self.there()
        self.reply("rule", "sent", after=4.7)
        # Of the second in which the fortnight begins.
        self.short_at(FIRST)

        # As written: 15 by the rule, 2 asked for, 4 in a chat, and 1 of the second versions.
        # 7 of all were sent before they could be read, 5 of these by somebody who was not told. 3
        # have a loose word.
        for told, after in (("here", 4.7), ("here", 4.7), (None, 4.7), (None, 4.7), (None, 4.7),
                            (None, 4.7), (None, 4.9), ("failed", 4.0), ("failed", 4.0),
                            ("away", 60.0), ("away", 60.0), ("away", 60.0)):
            self.scene(self.reply, "rule", "sent", told=told, after=after, loose=told == "away")
        self.scene(self.read_late)
        self.scene(self.reply, "rule", "respaced", told="away", wrong=True)
        self.scene(self.reply, "asked", "sent", told="failed", wrong=True)
        self.scene(self.reply, "asked", "respaced")
        self.scene(self.reply, "chat", "sent", forgotten=True, wrong=True)
        self.scene(self.reply, "mcp", "sent", forgotten=True)
        self.scene(self.choices)

        # Changed: 9 by the rule, 1 asked for, 3 in a chat, and 1 of the second versions.
        # Between a tenth and three tenths of the words are others, and 11 have a loose word.
        for number, writer in enumerate(["rule"] * 9 + ["asked"] + ["chat"] * 3):
            loose = number < 10
            self.scene(self.reply, writer, "sent", 1 if number < 3 else 2 if number < 8 else 3,
                       loose=loose, wrong=number in (4, 5))

        # Not used: 5 by the rule, 3 asked for, 3 in a chat, and 7 of the second versions.
        ways = ("own_words", "quotes", "closes", "takes", "waits")
        for number, writer in enumerate(["rule"] * 5 + ["asked"] * 3 + ["chat"] * 3):
            self.scene(self.reply, writer, "not_used", ways[number % 5], loose=number < 6)

        # Overtaken: 8 by the rule, 1 asked for, 6 in a chat.
        for number, writer in enumerate(["rule"] * 8 + ["asked"] + ["chat"] * 6):
            self.scene(self.reply, writer, "overtaken",
                       "forgotten" if number == 8 else ("edited", "deleted")[number % 2])

        # Still waiting: 5 by the rule, 1 asked for, 1 in a chat, one more there to a message that
        # the person had brought back, and 9 of the second versions. 16 of these are wrong.
        self.scene(self.two_replies)
        self.scene(self.one_for_three)
        for writer in ("rule", "rule", "asked", "chat"):
            self.scene(self.reply, writer, "waiting", told="sent" if writer == "rule" else None)
        for task in self.store.tasks.tasks("acme", "ready"):
            drafts.wrong(self.store, "acme", task["id"], self.clock.now, "page")

        # Sent back: 20 by the rule. 10 have a second version by a look, 8 one in a chat, 5 of these
        # without a word of the person's, and of 2 the second look comes back with nothing.
        self.scene(self.reply, "rule", "back", "asked", "sent", told="sent")
        self.scene(self.sent_back, "chat", "sent", 2)
        for _ in range(9):
            self.scene(self.sent_back, "asked", "waiting", wrong=True)
        for number in range(7):
            self.scene(self.sent_back, ("chat", "mcp")[number % 2], "not_used", ways[number % 5],
                       word=number > 4)
        for _ in range(2):
            self.scene(self.sent_back, "asked", "given_up")

        # Something missing or to do: 13 by the rule and 3 asked for. One has a message beside it
        # that needs no reply, and one gets a reply in a chat once the person has said what it is.
        for number in range(11):
            self.scene(self.open, ("missing", "to_do")[number % 2],
                       then="opened again" if number < 2 else "")
        self.scene(self.open, "missing", then="with one that needs none")
        self.scene(self.open, "missing", then="a reply")
        for outcome in ("missing", "to_do", "missing"):
            self.scene(self.open, outcome, asked=True)

        # No reply needed: 9 looks at two messages each. The person answers 8 of these and brings
        # back 4.
        self.scene(self.nothing, "next", "for a reply")
        for _ in range(3):
            self.scene(self.nothing, "next", "alone")
        self.scene(self.nothing, "next", vanishes=True)
        self.scene(self.nothing, "next")
        for _ in range(2):
            self.scene(self.nothing, "quotes")
        self.scene(self.nothing, "later")

        # What the rules leave out: 22 and 30. Three short messages more are the first one, and two
        # that stand between a message which needs no reply and the person's, who quotes it.
        self.scene(self.talk, "two", 9, 1, 11)
        self.scene(self.talk, "group", 8, 4, 14)

        # The other ends of a look: 6 were overtaken, and 1 by the rule comes back with nothing.
        for how in ("own_words", "quotes", "closes", "takes", "deleted", "deleted"):
            self.scene(self.faster, how)
        self.scene(self.lost)
        self.scene(self.of_a_package)

        # Of another job, in chats of its own.
        self.job = "globex"
        self.there()
        self.none_of_it()
        self.takes(FIRST + DAY, new=1_000_000, output=500)
        self.job = "acme"

        # What the models took: 114 looks, 14,200 tokens each. One of the lines still waits, below.
        self.takes(FIRST, new=1_000_000, written=11_003, output=100_000)
        self.takes(FIRST + DAY, what="chats", new=9_999_999, output=99_999)

        # A look that is at work at the end, and behind midnight one to a message from before it.
        self.clock.now = LAST - 200
        self.there()
        self.comes(self.chat())
        assert self.next() is not None
        self.clock.now = LAST
        self.there()
        self.reply("rule", "sent", loose=True, after=3.0, wrong=True)
        self.short_at(LAST)
        # What the server has not taken in yet.
        self.takes(LAST - 1, waits=True, new=500_000, written=0, output=7_815)
        self.takes(LAST, waits=True, new=88, output=8)
        return self

    def sent_back(self, again, became, *how, **more):
        """A reply by the rule that the person was told of and sends back."""
        chat = self.chat()
        task, message, asked = self.comes(chat)
        self.look = self.next()
        text = self.stores(task)
        self.message_about("sent")
        if became != "sent":
            more |= {"message": message, "asked": asked}
        self.back(chat, task, text, again, became, *how, **more)

    def short_at(self, moment):
        """A short message of exactly this moment."""
        self.comes(self.chat(), self.words(2), ago=self.clock.now - moment)

    def takes(self, at, what="replies", waits=False, **counts):
        """The agent asks its model and leaves a line that says how much it took. The server takes
        the line in, unless it `waits` there."""
        leave(self.state, job=self.job, at=float(at), what=what, cached=5_000,
              **{"written": 0, **counts})
        if not waits:
            now, self.clock.now = self.clock.now, max(self.clock.now, at)
            self.store.usage.take(self.state)
            self.clock.now = now

    def lines(self):
        """What lies in the directory in which the agent leaves its lines."""
        return {path.name: path.read_bytes() for path in (self.state / "usage").iterdir()}
