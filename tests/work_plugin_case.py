"""What the tests of a day's work in the agent's tools share: the plugin as Hermes loads it, set to
the job `acme`, beside the server itself, which answers over HTTP from the records of the invented
Tuesday (`tests/work_case.py`)."""

import json
import tempfile
import threading
from unittest import mock
from urllib.parse import parse_qsl, urlsplit

from jobos.hermes_plugin import tools, work
from jobos.server.app import Service, make_server
from jobos.server.archive import Archive
from tests import work_records_case
from tests.test_hermes_plugin_evening import load
from tests.test_hermes_plugin_evening_screens import Execution
from tests.test_hermes_plugin_memory import Telling
from tests.work_case import at

TOKEN = "the-owner-token-of-tests"
JOB = "/v1/owner/jobs/acme/"

PASS, OTHER = Execution("jobos-evening"), Execution("jobos-other")
"""What Hermes says of the run in which a tool is called: the daily pass, and any other."""

CLOCK = "the job's clock, Region/City"
"""What an answer says in `clock`."""

PIECES = {
    14: ("Booking rules for returns", ("09:02 09:48", "09:56 10:25", "11:00 11:40", "14:10 15:05"),
         "Wrote the exception for damaged goods into the rules and sent it to be reviewed."),
    16: ("Count of the north shelves", ("12:25 13:45",),
         "Entered the count into the ledger and sorted the photographs; two shelves are still "
         "open."),
    19: ("Update of the test server", ("15:05 16:12",),
         "Moved the test server to the new release; the nightly import still fails on one table."),
    11: ("Weekly planning", ("10:25 11:00",), "Agreed on who counts which shelves this week."),
    9: ("Mail and small requests", ("16:12 16:30",),
        "Answered three requests about delivery notes."),
}
"""The pieces of work of the Tuesday by their numbers: the title, the times and the sentence."""

BEFORE = {14: ("-1 13:20 15:00",), 11: ("-7 10:00 10:30",), 9: ("-1 16:00 16:42",)}
"""The time that three of them had on earlier days."""


class Case(work_records_case.Tuesday):
    """`context` is the Hermes that has loaded the plugin. Its `run` is what it says of the run of a
    cron job that is executing, None in a chat."""

    def setUp(self):
        super().setUp()
        # A tool looks in the temporary directory for pictures of the job, and this account's may
        # hold some of a real job of that name.
        self.enterContext(mock.patch.object(tempfile, "tempdir", str(self.root)))
        self.service = Service(self.store, Archive(self.data), TOKEN, clock=self.store.clock)
        self.service.settings = self.settings
        server = make_server(self.service)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(server.shutdown)
        token = self.root / "owner-token"
        token.write_text(TOKEN + "\n", encoding="utf-8")
        self.context = Telling({"job": "acme", "token_file": str(token),
                                "server": f"http://127.0.0.1:{server.server_address[1]}"})
        load(self.context)
        self.enterContext(mock.patch.dict(work.LISTED, clear=True))
        self._asked, ask = [], tools.Server._ask

        def noting(server, method, target, body=None, **more):
            self._asked.append((method, target, body))
            return ask(server, method, target, body, **more)

        self.enterContext(mock.patch.object(tools.Server, "_ask", noting))

    def said(self, name, run=None, chat="s1", **args) -> str:
        """What a tool answers, as Hermes gets it."""
        self.context.run = run
        answer = self.context.tools[name][2](args, task_id="t1", session_id=chat)
        self.assertIsInstance(answer, str)
        return answer

    def work(self, run=None, chat="s1", **args) -> dict:
        """What `jobos_work` answers."""
        return json.loads(self.said("jobos_work", run, chat, **args))

    def name(self, *entries: dict, run=None, chat="s1", day="2026-03-10", **args) -> dict:
        """What `jobos_name_work` answers to these entries."""
        return json.loads(self.said("jobos_name_work", run, chat, day=day, work=list(entries),
                                    **args))

    def asked(self) -> list[tuple]:
        """What the job's addresses were asked since this was last looked at: the method, what
        follows the job's address, and the query or the body. The question for the clock is left
        out."""
        found = []
        for method, target, body in self._asked:
            url = urlsplit(target)
            if url.path.startswith(JOB) and url.path != JOB + "clock":
                found.append((method, url.path.removeprefix(JOB),
                              json.loads(body) if body else dict(parse_qsl(url.query))))
        del self._asked[:]
        return found

    def with_names(self) -> None:
        """Give the day the pieces of work of `PIECES`, three of which go on from earlier days."""
        for number, (title, spans, sentence) in PIECES.items():
            self.piece(title, *BEFORE.get(number, ()), *spans, id=number)
            self.sentence(number, sentence, *spans)

    def forget(self, first: str, last: str) -> None:
        """Have the server never have read the screens of these times."""
        with self.store.transaction() as db:
            db.execute("DELETE FROM screen_text WHERE (client, name) IN (SELECT client, name FROM "
                       "segments WHERE track = 'v' AND start >= ? AND start < ?)",
                       (at(first), at(last)))
