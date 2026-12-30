"""What a computer does now, as one word: the server's rule for it, and the answer that has it.

The rule is `timeline.state`. The agent's plugin has it as well, for a server that is older than the
plugin and does not say the word (`jobos.hermes_plugin.tools.state`). So both are given every report
that stands here, and they have to say the same of each.
"""

import ast
import json
import re
import unittest
from pathlib import Path

import jobos
from jobos.hermes_plugin import tools
from jobos.server import timeline
from tests.test_server_app import OWNER, ListenerCase

PACKAGE = Path(jobos.__file__).parent


def gates():
    """The words that the recorders of JobOS write for what stands against recording, or for that
    nothing does, out of their source. A capture module keeps its word as `gate`, and the recorder
    one as `overruled` where it answers in the module's place. What is assigned to them is followed
    through a condition, a name and a method. An assignment that cannot be followed raises."""
    functions = [one for path in sorted(PACKAGE.glob("client/recorder/*.py"))
                 for one in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
                 if isinstance(one, ast.FunctionDef)]

    def assigned(function, *names):
        for one in ast.walk(function):
            for target in one.targets if isinstance(one, ast.Assign) else ():
                each = isinstance(target, ast.Tuple) and isinstance(one.value, ast.Tuple)
                for to, value in (zip(target.elts, one.value.elts, strict=True) if each
                                  else [(target, one.value)]):
                    if any(getattr(part, "attr", getattr(part, "id", None)) in names
                           for part in ast.walk(to)):
                        yield function, value

    def words(function, value):
        if isinstance(value, ast.Constant):
            return {value.value}
        found = set()
        if isinstance(value, ast.IfExp):
            found = {(function, value.body), (function, value.orelse)}
        elif isinstance(value, ast.Name):
            found = set(assigned(function, value.id))
        elif isinstance(value, ast.Call):
            found = {(other, one.value) for other in functions
                     if other.name == getattr(value.func, "attr", None)
                     for one in ast.walk(other) if isinstance(one, ast.Return)}
        if not found:
            raise AssertionError(f"{function.name} makes a word of the gate from "
                                 f"`{ast.unparse(value)}`, which is not followed here")
        return {word for one in found for word in words(*one)}

    return sorted({word for function in functions
                   for one in assigned(function, "gate", "overruled")
                   for word in words(*one)} - {""})


GATES = gates()
HOUR = 3600


def report(gate="recording", paused=False, video="running", audio="running", **more):
    """A report as a client sends it, whose recorder says `gate`. `more` replaces parts of it."""
    return {"client": {"version": "0.0.1", "system": "linux"}, "paused": paused, "waiting": 0,
            "recorder": {"video": {"state": video}, "audio": {"state": audio},
                         "capture": {"gate": gate}}, **more}


# What each report says of its computer when it is so many seconds old.
TODAY = (
    *((f"the gate {gate}", report(gate), 5, gate) for gate in GATES),
    ("a computer that never reported", None, None, None),
    ("one on which no recorder runs", report(recorder=None), 5, None),
    ("an empty report", {}, 5, None),
    ("three minutes ago", report(), 180, "recording"),
    ("and a second more", report(), 181, "silent"),
    ("no recorder, and three minutes ago", report(recorder=None), 180, None),
    ("no recorder, and a second more", report(recorder=None), 181, "silent"),
    ("a pause that the recorder has not taken up", report(paused=True), 5, "paused"),
    ("a pause under a locked screen", report("locked", paused=True), 5, "paused"),
    ("a pause and no recorder", report(paused=True, recorder=None), 5, "paused"),
    ("a pause of long ago", report(paused=True), 181, "silent"),
    ("a clock that was put back", report(), -HOUR, "recording"))

DAMAGED = (
    ("a list", [report()], 5, None),
    ("a text", "recording", 5, None),
    ("a number", 1, 5, None),
    ("a recorder that is a text", report(recorder="recording"), 5, None),
    ("a recorder that is a list", report(recorder=[{"capture": {"gate": "locked"}}]), 5, None),
    ("what is captured as a text", report(recorder={"capture": "recording"}), 5, None),
    ("a gate that is a number", report(7), 5, None),
    ("a gate that is a list", report(["locked"]), 5, None),
    ("a gate that is null", report(None), 5, None),
    ("tracks that are texts",
     report(recorder={"video": "stopped", "audio": "stopped", "capture": {"gate": "dark"}}), 5,
     "dark"),
    ("a list of long ago", [report()], 181, "silent"))

STOPPED = (
    ("an hour ago", report(video="stopped", audio="stopped"), HOUR, "stopped"),
    ("just now", report(video="stopped", audio="stopped"), 5, "stopped"),
    ("under a pause", report("paused", paused=True, video="stopped", audio="stopped"), 5,
     "stopped"),
    ("one track alone", report(video="stopped"), 5, "recording"),
    ("the other alone, an hour ago", report(audio="stopped"), HOUR, "silent"),
    ("one track, and the other says nothing",
     report(recorder={"video": {"state": "stopped"}, "capture": {"gate": "locked"}}), 5, "locked"))


class Rule(unittest.TestCase):
    """`timeline.state`."""

    def says(self, cases):
        for name, status, age, word in cases:
            with self.subTest(report=name):
                self.assertEqual(timeline.state(status, age), word)

    def test_the_servers_rule_gives_the_words_of_today(self):
        """Those of every gate that a recorder writes, null without a report and without a
        recorder, and `silent` once the report is more than three minutes old."""
        self.assertGreater(len(GATES), 8)
        self.says(TODAY)

    def test_a_report_that_is_damaged_has_a_word_or_none_and_raises_nothing(self):
        """The server keeps a report as it came, and requires nothing of it."""
        self.says(DAMAGED)

    def test_a_report_that_could_not_be_read_has_its_own_word(self):
        """The records give such a report as one that says so alone."""
        unreadable = {timeline.UNREADABLE: True}
        self.says((("a new one", unreadable, 5, "unreadable"),
                   ("one of long ago", unreadable, 181, "silent"),
                   ("one that never came", None, None, None)))

    def test_a_track_that_is_stopped_counts_before_the_age_and_the_pause(self):
        """Where both have stopped. A recorder that said so has stopped, however long ago."""
        self.says(STOPPED)

    def test_a_gate_that_the_rule_does_not_know_is_handed_on(self):
        """The module of an installed package can have a word of its own for what it lacks."""
        self.assertNotIn("held_by_the_system", GATES)
        self.assertEqual(timeline.state(report("held_by_the_system"), 5), "held_by_the_system")

    def test_the_plugin_says_the_same_of_every_report(self):
        self.assertEqual(timeline.SILENT_SECONDS, tools.SILENT_SECONDS)
        for name, status, age, _ in (*TODAY, *DAMAGED, *STOPPED):
            with self.subTest(report=name):
                self.assertEqual(timeline.state(status, age), tools.state(status, age))


class OnThePage(unittest.TestCase):
    """The two tables of the page that go by the word: the sentences of the view of the computers,
    and what stands behind the name of a computer on its bar."""

    def table(self, name, file):
        script = (PACKAGE / "server" / "pagefiles" / file).read_text(encoding="utf-8")
        (block,) = re.findall(rf"^const {name} = \{{\n(.*?)^\}};", script, re.DOTALL | re.MULTILINE)
        return re.findall(r"^  (\w+): ", block, re.MULTILINE)

    def test_each_word_that_a_recorder_writes_is_in_both(self):
        """The page takes any other for the word of a capture module and shows it as it is. A
        computer that records has its name alone on its bar."""
        for word in GATES:
            with self.subTest(word=word):
                self.assertIn(word, self.table("DOES", "computers.js"))
                self.assertIn(word, ["recording", *self.table("NOW", "timeline.js")])


class OwnersAnswer(ListenerCase):
    """The key `state` in `GET /v1/owner/clients`, from a real listener."""

    NOW = 1_773_484_200

    def setUp(self):
        super().setUp()
        self.store.clock = self.service.clock = lambda: self.now
        self.now = self.NOW

    def said(self):
        """What the answer has of each pairing, by its name."""
        status, answer = self.ask("GET", "/v1/owner/clients", token=OWNER)
        self.assertEqual(status, 200)
        return {found["name"]: found for found in answer["clients"]}

    def test_each_pairing_has_its_state_beside_its_report(self):
        tokens = {name: self.paired(name=name)[1] for name in ("away", "desk", "idle", "new")}
        self.ask("POST", "/v1/status", report(), token=tokens["away"])
        self.now += 181
        self.ask("POST", "/v1/status", report("locked"), token=tokens["desk"])
        self.ask("POST", "/v1/status", report(recorder=None), token=tokens["idle"])
        found = self.said()
        self.assertEqual({name: one["state"] for name, one in found.items()},
                         {"away": "silent", "desk": "locked", "idle": None, "new": None})
        # The two without a word are told apart by whether there is a report.
        self.assertEqual([found[name]["status"] is None for name in ("idle", "new")],
                         [False, True])

    def test_the_age_of_a_report_is_taken_when_the_answer_is_given(self):
        _, token = self.paired()
        self.ask("POST", "/v1/status", report(), token=token)
        for later, state in ((180, "recording"), (181, "silent")):
            self.now = self.NOW + later
            with self.subTest(seconds=later):
                self.assertEqual(self.said()["laptop"]["state"], state)

    def test_nothing_else_of_the_answer_is_new(self):
        """The commands and an agent's older plugin read it as they did."""
        client, token = self.paired()
        self.ask("POST", "/v1/status", report("dark"), token=token)
        kept = self.store.client(client)
        self.assertEqual(self.said(), {"laptop": {
            "id": client, "name": "laptop", "system": "linux", "job": "acme",
            "created_at": self.NOW, "seen_at": self.NOW, "status": kept.status,
            "revoked_at": None, "left_at": None, "computer": client, "state": "dark"}})
        _, answer = self.ask("POST", f"/v1/owner/clients/{client}/revoke", token=OWNER)
        self.assertNotIn("state", json.dumps(sorted(answer["client"])))


if __name__ == "__main__":
    unittest.main()
