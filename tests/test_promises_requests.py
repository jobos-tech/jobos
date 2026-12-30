"""What the server answers of a promise among the tasks of a job (`jobos.server.promises`) at the
addresses of the tasks, and what it refuses there."""

import unittest

from tests.promises_case import CREW, GONE, SIGNS, Case

OWNER = "the owner's token"


class Requested(Case):
    def setUp(self):
        super().setUp()
        self.listening()

    def get(self, path: str = "") -> dict:
        status, answer = self.ask("GET", f"/v1/owner/jobs/acme/tasks{path}", OWNER)
        self.assertEqual(status, 200, answer)
        return answer

    def post(self, path: str, body: dict | None = None, token: str = OWNER) -> tuple[int, dict]:
        return self.ask("POST", f"/v1/owner/jobs/acme/{path}", token, body or {})


class Answers(Requested):
    def test_the_list_and_the_task_have_the_promise(self):
        number = self.promise()
        [line] = self.get()["tasks"]
        self.assertEqual({key: line[key] for key in ("id", "source", "text", "state", "standing")}, {
            "id": number, "source": "memory", "text": CREW["text"], "state": "yours",
            "standing": None})
        self.assertEqual(line["promised"], self.tasks.tasks("acme")[0]["promised"])
        self.assertNotIn("text", line["promised"])
        whole = self.get(f"/{number}")["task"]
        self.assertEqual({key: whole["promised"][key] for key in ("text", "quote")},
                         {"text": CREW["text"], "quote": "I'll send you the crew list"})
        self.assertEqual((whole["asked"], whole["earlier"], whole["later"], whole["parts"]),
                         (None, [], [], []))

    def test_an_agent_is_given_both_with_as_chat(self):
        number = self.promise()
        answer = self.get("?as=chat&state=open")
        self.assertEqual([(one["id"], one["text"]) for one in answer["tasks"]],
                         [(number, CREW["text"])])
        given = self.get(f"/{number}?as=chat")
        self.assertEqual(([one["text"] for one in given["tasks"]], given["seen"]),
                         ([CREW["text"]], None))

    def test_a_statement_that_is_no_promise_is_in_neither(self):
        self.said(SIGNS)
        self.assertEqual(self.get()["tasks"], [])

    def test_a_correction_that_says_whose_it_is_takes_it_off(self):
        """That is what "Not mine" on the page asks for."""
        number = self.promise()
        status, answer = self.post(f"statements/{self.noted['id']}/correct", {"whose": ""})
        self.assertEqual((status, answer["statement"]["whose"]), (200, ""))
        self.assertEqual((self.get("?state=open")["tasks"], self.of(number)), ([], GONE))


class Refuses(Requested):
    def test_what_is_done_with_a_message_alone(self):
        number = self.promise()
        before = self.table("tasks"), self.table("changes")
        for change, body in (("draft", {"text": "Here it is."}), ("ask", {}),
                             ("chat", {"follow": "all"}), ("wrong", {})):
            with self.subTest(change=change):
                status, answer = self.post(f"tasks/{number}/{change}", body)
                self.assertEqual((status, answer["error"]), (409, "not_allowed"))
        self.assertEqual((self.table("tasks"), self.table("changes")), before)

    def test_to_open_one_whose_statement_is_withdrawn(self):
        number = self.promise()
        self.statements.withdraw("acme", self.noted["id"], "page")
        for change, body in (("mine", {}), ("wait", {"whom": "Ada"})):
            with self.subTest(change=change):
                status, answer = self.post(f"tasks/{number}/{change}", body)
                self.assertEqual((status, answer["error"]), (409, "not_allowed"))
                self.assertIn("no promise of the person any more", answer["message"])
        self.assertEqual(self.of(number), GONE)


if __name__ == "__main__":
    unittest.main()
