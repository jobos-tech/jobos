"""A job whose chats are read, whose computer records and whose agent asks for work, for the tests
of the looks (`jobos.server.looks`)."""

import http.client
import json
import threading

from jobos import ring
from jobos.server import clock, drafts
from jobos.server.app import Service, make_server
from jobos.server.archive import Archive
from tests.replies_case import ASKED, REPLY, RepliesCase
from tests.test_server_tasks import CHAT, SINCE, own

OWNER = "owner-token-for-tests"
NEXT = "/v1/owner/jobs/acme/looks/next"
NOTHING = {"look": None, "tell": None}
MINUTE, HOUR, DAY = 60, 3600, 86400


class LooksCase(RepliesCase):
    """An agent of `acme` asked for work for the first time a day ago, and the person is at the
    computer. Nothing was written in a chat yet."""

    def setUp(self):
        super().setUp()
        self.looks = self.store.looks
        self.laptop = self.paired("laptop")
        self.stamps = set()
        self.clock.now -= DAY
        self.next()
        self.clock.now += DAY
        self.there()

    def paired(self, name, job="acme"):
        """A computer that is paired with the job."""
        return self.store.pair(self.store.invite(job), name, "linux")[0]

    def there(self, ago=MINUTE, client=None, track=ring.VIDEO, late=0):
        """Have a recording of a computer end so many seconds ago, and arrive `late` seconds from
        now."""
        client, ended = client or self.laptop, int(self.clock.now - ago)
        self.clock.now += late
        self.store.record_segment(client.id, client.job, ring.segment_name(track, ended - 200),
                                  track, ended - 200, 10, f"{ended:064x}", ended)
        self.clock.now -= late

    def later(self, seconds):
        """The person goes on working for so many seconds."""
        self.clock.now += seconds
        self.there()

    def stamp(self, ago):
        """The number of a message that was sent so many seconds ago. No two have the same."""
        number = int((self.clock.now - ago) * 1000) - SINCE
        while number in self.stamps:
            number += 1
        self.stamps.add(number)
        return number

    def asks(self, text=ASKED, ago=90, chat=CHAT, job="acme", **more):
        """Somebody asked something so many seconds ago, and it was read just now. -> the number of
        the task."""
        return self.filed(self.stamp(ago), text, job, chat, **more)

    def writes(self, text="Let me look.", ago=30, chat=CHAT, **more):
        """The person wrote something in a chat so many seconds ago, and it was read just now."""
        self.deliver(own(self.stamp(ago), text, **more), chat=chat)

    def next(self, job="acme", tells=False):
        """The number of the look that is handed out to an agent that asks now."""
        return self.looks.next(job, tells, self.clock.now)["look"]

    def given(self, look, job="acme"):
        """What a look is given that asks now."""
        return drafts.for_look(self.store, self.root, job, look, clock.of(self.store, job))

    def at_work(self, *asked):
        """A look at the messages of these texts, which was given its conversation. -> its number
        and those of its tasks."""
        tasks = [self.asks(text) for text in asked or (ASKED,)]
        look = self.next()
        self.assertEqual(self.about(look), tasks)
        self.given(look)
        return look, *tasks

    def stores(self, look, *tasks, outcome="reply", job="acme", **more):
        """One result of a look."""
        words = {"text": REPLY} if outcome == "reply" and "choices" not in more else {}
        return self.sent({"tasks": list(tasks), "outcome": outcome, "writer": "look",
                          "look": look, **words, **more}, job)

    def rows(self, *keys, ahead=False):
        """What the records hold of the looks, the oldest first, or with `ahead` the rows of the
        replies that were ready before the end of their look."""
        found = [row for row in map(dict, self.store._all("SELECT * FROM looks ORDER BY id"))
                 if ahead == (row["how"] == "stored" and row["why"] != "chat" and not row["tries"])]
        return [tuple(row[key] for key in keys) for row in found] if keys else found

    def about(self, look):
        """The numbers of the tasks of a look."""
        [found] = [row["tasks"] for row in self.rows() if row["id"] == look]
        return json.loads(found)

    def states(self, *tasks):
        return [self.tasks.task("acme", task)["state"] for task in tasks]


class Served(LooksCase):
    """These records behind a real listener on a free loopback port."""

    def setUp(self):
        super().setUp()
        self.service = Service(self.store, Archive(self.root / "data"), OWNER, clock=self.clock)
        server = make_server(self.service)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(server.shutdown)
        self.address = server.server_address[:2]

    def ask(self, method, path, body=None, token=OWNER, **headers):
        """One request. -> the status and the answer."""
        if token:
            headers["Authorization"] = f"Bearer {token}"
        connection = http.client.HTTPConnection(*self.address, timeout=60)
        self.addCleanup(connection.close)
        connection.request(method, path, None if body is None else json.dumps(body), headers)
        response = connection.getresponse()
        return response.status, json.loads(response.read())

    def asked(self, **body):
        """The answer to an agent that asks for work or reports something."""
        status, answer = self.ask("POST", NEXT, body)
        self.assertEqual(status, 200, answer)
        return answer
