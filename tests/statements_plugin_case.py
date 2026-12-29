"""What the tests of the statements in the agent's tools share: the plugin as Hermes loads it, set
to the job `acme`, beside the server itself, which answers over HTTP from the records of the test.
"""

import json
from unittest import mock
from urllib.parse import parse_qsl, urlsplit

from jobos.hermes_plugin import tools
from tests import statements_case
from tests.test_hermes_plugin_evening import load
from tests.test_hermes_plugin_memory import Telling

TOKEN = "the-owner-token-of-tests"
JOB = "/v1/owner/jobs/acme/"

UTC = "the job's clock, UTC"
"""What an answer says in `clock`: the job's time zone is UTC here, whatever this computer's is."""


class Case(statements_case.Case):
    """`context` is the Hermes that has loaded the plugin. Its `run` is what it says of the run of a
    cron job that is executing, None in a chat."""

    def setUp(self):
        super().setUp()
        self.service.owner_token = TOKEN
        self.listening()
        self.store.job_settings.change("acme", {"zone": "UTC"}, "command")
        token = self.tmp / "owner-token"
        token.write_text(TOKEN + "\n", encoding="utf-8")
        self.settings = {"job": "acme", "token_file": str(token),
                         "server": f"http://127.0.0.1:{self.port}"}
        self.context = Telling(self.settings)
        load(self.context)
        # The plugin keeps what it gave out for as long as its process lives, and a test is a
        # process of its own to the plugin.
        tools.READ.clear()
        self.addCleanup(tools.READ.clear)
        self._asked, ask = [], tools.Server._ask

        def noting(server, method, target, body=None, **more):
            self._asked.append((method, target, body))
            return ask(server, method, target, body, **more)

        patch = mock.patch.object(tools.Server, "_ask", noting)
        patch.start()
        self.addCleanup(patch.stop)

    def call(self, name, chat="s1", **args):
        """What a tool answers in a chat, called as Hermes calls it."""
        answer = self.context.tools[name][2](args, task_id="t1", session_id=chat)
        self.assertIsInstance(answer, str)
        return json.loads(answer)

    def asked(self):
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

    def document(self, text: str, title: str = "Terms of delivery") -> str:
        """A document of the job. Its identifier."""
        return self.store.notes.write("acme", {"kind": "document", "title": title,
                                               "text": text})[0]["id"]

    def known(self, text: str, day: str = "2026-03-12", kind: str = "constraint", **more) -> str:
        """A statement that the person writes for a day. Its identifier."""
        [answer] = self.write(person=True, day=day, statements=[{"kind": kind, "text": text,
                                                                 **more}])
        return answer["written"]["id"]
