"""What the tests of the call in the bot share: a job with a bot whose computer is that of the
server, and a stand-in for what follows its calls (`jobos.server.live.Listener`)."""

from jobos import ring
from jobos.server import live
from jobos.server.bot import live as live_bot
from tests.bot_case import NOW, BotCase

SINCE = int(NOW) - 600
"""When the call of the tests began: 14:43:20."""


class Listener:
    """Knows of the call and of the words that a test puts here."""

    def __init__(self, store):
        self.store = store
        self.not_heard = 0.0                    # seconds of talk that it did not get to
        self.is_slow = False                    # what was said a minute ago is not heard yet
        self.follower: live.Follower | None = None
        self.call: live.Call | None = None      # the last one, which goes on while it is not over
        self.client = ""                        # the pairing of the computer of the server
        self.job = ""
        self.said: list[dict] = []
        self.heard_to: float | None = None
        self.sentence = ""                      # why nothing is heard
        self.fetches = ""                       # what is said of the speech model on its way
        self.waited: list[float] = []           # how long each `catch_up` could take
        self.behind: list[dict] = []            # what is being said, and comes by `catch_up`

    def last(self, job):
        return self.call if self.call and self.call.job == job else None

    def now(self, job):
        call = self.last(job)
        return call if call and not call.is_over else None

    def turns(self, job):
        return sorted(self.said, key=lambda one: one["start"]) if self.last(job) else []

    def words(self, job):
        call = self.last(job)
        return [*live.kept(self.store, call), *self.turns(job)] if call else []

    def missed(self, job):
        return self.not_heard if self.last(job) else 0.0

    def is_behind(self, job):
        return self.is_slow and self.now(job) is not None

    def upto(self, job):
        return self.heard_to if self.last(job) else None

    def lacks(self, job):
        return self.sentence if self.now(job) else ""

    def model(self, job):
        return self.fetches if job == self.job else ""

    def own(self, job):
        return self.client if job == self.job else None

    def catch_up(self, seconds=live.CATCH_UP):
        self.waited.append(seconds)
        self.said, self.behind = self.said + self.behind, []
        return not self.sentence


class Case(BotCase):
    def features(self):
        self.listener = Listener(self.store)
        return (live_bot.Calls(self.listener), live_bot.Transcript(self.listener))

    @property
    def calls(self) -> live_bot.Calls:
        return self.bots.features["live"]

    def setUp(self):
        super().setUp()
        # The times in the messages are written by it, and this computer can have any other one.
        self.store.job_settings.change(self.job, {"zone": "UTC"}, "command")
        self.studio = self.pairs("studio")
        self.listener.client, self.listener.job = self.studio.id, self.job

    def pairs(self, name, job=None):
        client, _token = self.store.pair(self.store.invite(job or self.job), name, "linux")
        return client

    def begins(self, since=SINCE, client=None) -> live.Call:
        """A call goes on from now on, and the others were heard in it."""
        self.listener.call = live.Call(self.job, (client or self.studio).id, since)
        self.calls.began(self.listener.call)
        self.deliver()
        return self.listener.call

    def ends(self, ended=None) -> live.Call:
        self.listener.call = self.listener.call._replace(ended=ended or int(self.now))
        self.calls.ended(self.listener.call)
        self.deliver()
        return self.listener.call

    def says(self, text, at, side="them", seconds=2.0, late=5):
        """Somebody says this, so many seconds after the call began. It is heard `late` seconds
        after the end of it."""
        call = self.listener.call
        turn = {"start": float(call.since + at), "end": call.since + at + seconds, "side": side,
                "text": text}
        self.now = max(self.now, turn["end"] + late)
        self.listener.said.append(turn)
        self.calls.said(call, turn)
        if not self.held:
            self.work()

    def recorded(self, client, start, *turns, seconds=300.0, heard=True) -> None:
        """The sound file that began at this moment has arrived, and was made into these words: for
        each the second of the file, who speaks, and what they say."""
        name = ring.segment_name("a", start)
        self.store.record_segment(client.id, client.job, name, "a", start, 1000, f"{start:064x}",
                                  start + int(seconds))
        if heard:
            said = [{"start": float(at), "end": at + 2.0, "side": side, "text": text}
                    for at, side, text in turns]
            self.assertTrue(self.store.heard.write(
                {"client": client.id, "name": name, "sha256": f"{start:064x}"},
                {"turns": said, "seconds": seconds, "engine": "example", "model": None,
                 "language": None}))

    def meets(self, client, *found) -> None:
        """What the pass over the sound finds on a computer: each meeting with its start, its end
        and whether it may go on."""
        self.store.set_meetings(client.job, client.id, 0, [
            {"start": start, "end": end, "sound": f"{start:064x}", "open": going}
            for start, end, going in found])
        for start, end, _ in found:
            self.store.heard.work_out(client.id, start, end)

    def anew(self):
        """End the server and start another one over the same records."""
        self.bots.end()
        kept = self.listener
        self.bots = type(self.bots)(self.store, self.dirs, self.there.address)
        self.addCleanup(self.bots.end)
        self.bots.add(*self.features())
        self.listener.client, self.listener.job = kept.client, kept.job
