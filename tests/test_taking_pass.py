"""What the daily pass says of a promise for the autopilot (`jobos.server.taking`): what it is asked
and when, whose word counts, and that the pass of a job without the autopilot is what it was. A
small program does what the steps of the skill say, without a model
(`tests.test_statements_pass`)."""

import re
import unittest

from jobos.hermes_plugin import evening, replies, schemas
from jobos.server import taking
from jobos.server.refused import Refused
from tests.autopilot_case import INSTRUCTIONS
from tests.statements_case import CREW, PILOT, T0
from tests.test_statements_pass import DAY, Pass, Skill

RATED = {"agent": "yes", "agent_why": "The crew list is among the files of the job.",
         "urgency": "high", "size": "small"}


class Rating(Pass):
    """The autopilot takes tasks by itself since the day before the meetings."""

    ON = True

    def setUp(self):
        super().setUp()
        self.taking, self.told, now = self.store.taking, {}, self.now
        self.now = T0 - DAY
        self.taking.set("acme", "by-itself")
        self.store.autopilot.set("acme", on=self.ON, instructions=INSTRUCTIONS,
                                 folder=str(self.tmp))
        self.now = now

    def use(self, name, **args):
        """What the last lines of step 6 say, and the step itself."""
        if name == "jobos_add_statements" and self.told.get("rates") is True:
            args["statements"] = [one | RATED if one.get("whose") == "me" else one
                                  for one in args["statements"]]
        answer = super().use(name, **args)
        if name == "jobos_meetings":
            self.told = answer
        return answer

    def rated(self):
        """What is kept of what somebody said of a task, without its number."""
        return [{name: row[name] for name in ("agent", "reason", "urgency", "size")}
                for row in self.store._all("SELECT * FROM autopilot_tasks ORDER BY task")]

    def promises(self):
        return [task["id"] for task in self.store.tasks.tasks("acme", "open")]


class ByThePass(Rating):
    def test_a_promise_is_taken_as_the_pass_says_it(self):
        self.runs()
        [task] = self.promises()
        self.assertEqual(self.rated(), [{"agent": 1, "reason": RATED["agent_why"],
                                         "urgency": "high", "size": "small"}])
        self.assertEqual(len(self.taking.take()), 1)
        self.assertEqual(self.store.tasks.task("acme", task)["state"], "working")
        self.assertIn("Handed over: an agent can do it without you (priority high, size small).",
                      [line["says"] for line in self.store.autopilot.log("acme")])

    def test_each_promise_has_what_was_said_of_it_alone(self):
        self.FINDS = {"pilot": [{**CREW, **RATED}]}
        self.runs()
        [answer] = self.quoted(self.first, {
            **CREW, "text": "Send it by noon.", "quote": "by Friday noon", "agent": "no",
            "agent_why": "It takes a talk.", "urgency": "low"}, writer="pass")
        self.assertIn("written", answer)
        self.assertEqual([(one["agent"], one["urgency"], one["size"]) for one in self.rated()],
                         [(1, "high", "small"), (0, "low", None)])

    def test_a_chat_with_the_person_is_not_asked_for_it(self):
        self.context.run = None
        self.assertNotIn("rates", self.call("jobos_meetings", days=2))
        self.assertIs(self.call("jobos_meetings", days=2)["reading"], True)

    def test_what_is_no_promise_of_the_person_has_no_row(self):
        self.FINDS = {"pilot": [{**PILOT, **RATED}, {**CREW, "whose": "Ada", **RATED}]}
        self.runs()
        self.assertEqual((len(self.texts()), self.rated(), self.promises()), (2, [], []))

    def test_the_wrong_word_for_it_costs_no_statement(self):
        for number, (given, kept) in enumerate((
                ({"agent": True, "agent_why": 7, "urgency": "asap", "size": ["small"]},
                 {"agent": 1, "reason": "", "urgency": None, "size": None}),
                ({"agent": "perhaps", "agent_why": None, "urgency": {"is": "low"},
                  "size": " LARGE"},
                 {"agent": None, "reason": "", "urgency": None, "size": "large"}))):
            with self.subTest(given=given), self.fresh() as other:
                other.runs()
                [answer] = other.quoted(other.first, {
                    **CREW, "text": f"Send the list {number}.", "quote": "by Friday noon",
                    **given}, writer="pass")
                self.assertIn("written", answer)
                self.assertEqual(other.rated()[1:], [kept])

    def test_the_word_of_nobody_else_counts(self):
        """Whoever may add statements over MCP could otherwise have an agent work what it wrote."""
        for writer in ("chat", "mcp"):
            for key in taking.SAID:
                with self.subTest(writer=writer, key=key):
                    [answer] = self.quoted(self.first, {**CREW, key: "yes"}, writer=writer)
                    self.assertEqual(answer["refused"]["error"], "bad_statement")
                    self.assertIn(f"a statement has no key {key}: it takes kind, text,",
                                  answer["refused"]["message"])
        self.assertEqual(self.rated(), [])


class WhileItIsOff(Rating):
    ON = False

    def test_the_pass_asks_and_writes_what_it_did(self):
        """Nothing in the answers of the server and of the tools says that there is more to say."""
        class Before(Pass):
            """The same day without a word of the autopilot."""

        def told(case):
            return [[method, path.replace(case.first["id"], "1").replace(case.second["id"], "2"),
                     str(body).replace(case.first["id"], "1").replace(case.second["id"], "2")]
                    for method, path, body in case.runs()]

        before = Before()
        try:
            before.setUp()
            self.assertEqual(told(self), told(before))
            self.assertEqual(self.told, before.call("jobos_meetings", before.chat, days=14)
                             | {"meetings": self.told["meetings"]})
        finally:
            before.doCleanups()
        self.assertEqual((self.rated(), len(self.promises())), ([], 1))

    def test_what_the_pass_says_all_the_same_is_kept_nowhere(self):
        self.FINDS = {"pilot": [{**CREW, **RATED}]}
        self.runs()
        self.assertEqual((self.rated(), len(self.promises())), ([], 1))


class Asked(unittest.TestCase):
    """The words of the skill, and of the prompt of a look."""

    SAYS = "Where `jobos_meetings` said that `rates` is true as well, "
    STEP = Skill.SAID.partition(" 6. **")[2].partition(" 7. **")[0]
    WORDS = [f"`{word}`" for word in (*taking.SAID, *taking.URGENCIES, *taking.SIZES)]

    def test_the_skill_asks_for_it_only_where_the_answer_says_so(self):
        """Every word of it stands behind the condition, at the end of the step."""
        before, says, asks = self.STEP.partition(self.SAYS)
        self.assertTrue(says)
        rest = Skill.SAID.replace(says + asks, " ")
        for word in ("`rates`", *self.WORDS):
            self.assertNotIn(word, rest)
        self.assertTrue(before.endswith("and then leave it. "))
        self.assertIn("each statement that has `me` as its `whose`", asks)

    def test_the_skill_and_the_prompt_of_a_look_name_and_explain_the_same_words(self):
        asks = self.STEP.partition(self.SAYS)[2]
        for text in (asks, replies.RATES):
            for word in self.WORDS:
                self.assertIn(word, text)
        means = re.compile("`urgency`: .*")
        self.assertEqual(means.search(asks)[0].strip(), means.search(replies.RATES)[0].strip())

    def test_the_tools_say_nothing_of_it_to_anybody(self):
        """What a tool says of itself goes to the model with every request of every chat."""
        said = str([value for name, value in vars(schemas).items() if name.isupper()])
        for word in ("`rates`", "agent_why", "urgency"):
            self.assertNotIn(word, said)
        self.assertIsNotNone(evening.SKILL)


if __name__ == "__main__":
    unittest.main()
