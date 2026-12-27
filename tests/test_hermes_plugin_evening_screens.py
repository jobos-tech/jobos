"""The daily pass without the screens. With the setting `evening_screens` off, the tools that give
something of a recorded screen refuse in a run of the job `jobos-evening` and nowhere else, before
the server is asked for anything. Which tools these are is held to the source of the plugin."""

import ast
import contextvars
import json
import re
import shutil
import tempfile
import threading
import unittest
from dataclasses import dataclass
from pathlib import Path
from unittest import mock

from jobos import hermes_plugin
from jobos.hermes_plugin import evening
from tests.test_hermes_plugin import EVERY_TOOL, Context
from tests.test_hermes_plugin_answers import CLIENTS, JOB, LAPTOP, MEETING, Beside
from tests.test_hermes_plugin_evening import load
from tests.test_hermes_plugin_words import T, clock_at
from tests.test_hermes_plugin_words_activity import TEXT, told
from tests.test_hermes_plugin_words_search import found, place

SOURCE = Path(hermes_plugin.__file__).parent

SCREENS = {"jobos_activity": {}, "jobos_search": {"words": "QF-20817"},
           "jobos_screen": {"at": "2026-03-14T14:58:15"}}
"""The three tools, each with arguments that it takes."""

OFF = "without"
"""What the setting holds where the pass is to work without the screens."""

REFUSED = {"error": (
    "The daily pass of this agent is set to work without the screens, so this tool does not answer "
    "in it. Write the record of the day from the times of the recordings, which jobos_timeline "
    "gives, and from the meetings. Leave this out of your message for the person: it is their own "
    "setting and no fault. `jobos hermes install JOB --evening-screens on` gives the pass the "
    "screens back.")}

NOT_TOLD = (
    "Hermes did not say whether this is a run of the daily pass ({why}), and that pass is set to "
    "work without the screens, so this tool does not answer. In the daily pass, write the record "
    "of the day from the times of the recordings, which jobos_timeline gives, and from the "
    "meetings. In a chat, tell the person this. `jobos hermes install JOB --evening-screens on` "
    "gives the pass the screens back, and this tool then answers everywhere.")


@dataclass(frozen=True)
class Execution:
    """What `current_cron_execution` of Hermes Agent 1.1.1 gives inside a run of a cron job."""

    job_name: object
    job_id: str = "0123456789ab"
    execution_id: str = "e_1"
    source: str = "builtin"
    scheduled_instant: str | None = "2026-03-14T18:30:00+00:00"
    started_at: str | None = "2026-03-14T18:30:02+00:00"
    profile: str = "default"


THE_PASS = Execution("jobos-evening")


class InHermes(Beside):
    """The plugin in a Hermes that runs what a test says, beside a stand-in for the server that has
    something to give for each tool."""

    def setUp(self):
        super().setUp()
        self.answers |= {
            CLIENTS: (200, {"clients": [LAPTOP]}), "/v1/owner/jobs": (200, {"jobs": [
                {"slug": "acme"}]}),
            JOB + "/activity": told(), JOB + "/search": found(place()),
            JOB + "/frame": (200, b"a picture"), JOB + "/timeline": (200, {"stretches": [
                {"client": "c_1", "start": T - 60, "end": T}]}),
            JOB + "/meetings": (200, {"meetings": [MEETING]}),
            JOB + "/meetings/m": (200, {"meeting": MEETING, "turns": []}),
            JOB + "/notes": (200, {"notes": [], "more": False})}
        for patch in (mock.patch.object(tempfile, "tempdir", str(self.where)),
                      clock_at(lambda: T + 0.75)):
            patch.start()
            self.addCleanup(patch.stop)

    def loaded(self, says=None, **settings):
        """The context of a Hermes that has loaded the plugin with these settings. `says` is what
        it answers from then on when it is asked which run is executing: a value, or an exception
        that it raises."""
        context = Context(self.settings | settings)
        load(context)
        context.current_cron_execution = mock.Mock(
            **{"side_effect" if isinstance(says, Exception) else "return_value": says})
        return context

    def call(self, context, name, args):
        """What a tool answers, and what the server was asked for meanwhile. No picture is there
        from an earlier call, about which the server would be asked as well."""
        shutil.rmtree(self.where / "jobos-screens", ignore_errors=True)
        del self.listener.asked[:]
        answer = json.loads(context.tools[name][2](args, task_id="t1", session_id="s1"))
        return answer, [path for _, path, _ in self.listener.asked]

    def as_today(self, name, args):
        """What a tool answers in a chat of an agent whose settings do not name the screens."""
        return self.call(self.loaded(), name, args)


class TheBarrier(InHermes):
    def test_in_the_chat_each_of_the_three_gives_something_of_a_screen(self):
        """What the other tests hold their answers to."""
        for name, args in SCREENS.items():
            with self.subTest(tool=name):
                answer, asked = self.as_today(name, args)
                self.assertNotIn("error", answer)
                self.assertIn(JOB + {"jobos_activity": "/activity", "jobos_search": "/search",
                                     "jobos_screen": "/frame"}[name], asked)
        self.assertEqual(self.as_today("jobos_activity", {})[0]["text"], TEXT)

    def test_in_a_run_of_the_pass_each_refuses_and_the_server_is_asked_for_nothing(self):
        """Whatever the model asks: also what the tool would refuse for its arguments."""
        context = self.loaded(THE_PASS, evening_screens=OFF)
        for name, args in SCREENS.items():
            for given in (args, {}, None, {"at": "teatime", "minutes": 0, "words": ""},
                          {"computer": "laptop", "minutes": 5, "words": "ledger"}):
                with self.subTest(tool=name, args=given):
                    self.assertEqual(self.call(context, name, given), (REFUSED, []))
        self.assertFalse((self.where / "jobos-screens").exists(), "a picture was written")

    def test_a_chat_and_a_run_of_another_job_have_the_screens(self):
        for says in (None, Execution("jobos-other"), Execution("jobos-evening-2"),
                     Execution("evening"), Execution("0123456789ab")):
            context = self.loaded(says, evening_screens=OFF)
            for name, args in SCREENS.items():
                with self.subTest(says=says, tool=name):
                    self.assertEqual(self.call(context, name, args), self.as_today(name, args))

    def test_with_the_setting_on_a_run_of_the_pass_has_the_screens(self):
        """An agent that was set up by an earlier version has no line for the setting."""
        for settings in ({"evening_screens": ""}, {}):
            context = self.loaded(THE_PASS, **settings)
            for name, args in SCREENS.items():
                with self.subTest(settings=settings, tool=name):
                    self.assertEqual(self.call(context, name, args), self.as_today(name, args))

    def test_a_value_that_is_not_the_empty_text_keeps_the_screens_out(self):
        """Hermes's own command keeps `off` and `no` as false and `none` as nothing, and a person
        can write anything into the file."""
        for value in (OFF, "off", "on", "yes", "Without", " ", "\n", False, True, None, 0, 1, [],
                      {}, 0.0):
            context = self.loaded(THE_PASS, evening_screens=value)
            for name, args in SCREENS.items():
                with self.subTest(value=value, tool=name):
                    self.assertEqual(self.call(context, name, args), (REFUSED, []))

    def test_the_setting_and_the_run_are_asked_for_at_every_call(self):
        """One Hermes runs the pass and the chats beside each other, with the plugin that it loaded
        once. A setting that is changed holds from the next call on."""
        context = self.loaded(evening_screens=OFF)
        today = self.as_today("jobos_activity", {})
        for says, setting, expected in (
                (None, OFF, today), (THE_PASS, OFF, (REFUSED, [])), (None, OFF, today),
                (THE_PASS, "", today), (THE_PASS, OFF, (REFUSED, [])),
                (Execution("jobos-other"), OFF, today), (THE_PASS, OFF, (REFUSED, []))):
            with self.subTest(says=says, setting=setting):
                context.current_cron_execution.return_value = says
                context.settings["evening_screens"] = setting
                self.assertEqual(self.call(context, "jobos_activity", {}), expected)

    def test_a_tool_is_told_of_its_run_as_hermes_tells_it(self):
        """Hermes keeps the run in a context variable, and calls each tool on a thread of its own
        in a copy of the context of the run. So the question has to be asked on that thread."""
        running = contextvars.ContextVar("running", default=None)
        context = self.loaded(evening_screens=OFF)
        context.current_cron_execution = running.get
        answers = {}

        def fire(run):
            running.set(run)
            thread = threading.Thread(target=contextvars.copy_context().run, args=(
                lambda: answers.update({run: self.call(context, "jobos_search",
                                                       SCREENS["jobos_search"])}),))
            thread.start()
            thread.join(30)

        today = self.as_today("jobos_search", SCREENS["jobos_search"])
        for run in (THE_PASS, None, Execution("jobos-other")):
            contextvars.copy_context().run(fire, run)
        self.assertEqual(answers, {THE_PASS: (REFUSED, []), None: today,
                                   Execution("jobos-other"): today})

    def test_every_other_tool_answers_in_the_pass_as_it_does_with_the_setting_on(self):
        others = {name: args for name, args in EVERY_TOOL if name not in SCREENS}
        self.assertEqual({*others, *SCREENS}, {schema["name"] for schema, _ in
                                               hermes_plugin.TOOLS})
        for name, args in others.items():
            with self.subTest(tool=name):
                self.assertEqual(
                    self.call(self.loaded(THE_PASS, evening_screens=OFF), name, args),
                    self.call(self.loaded(THE_PASS, evening_screens=""), name, args))


class NotTold(InHermes):
    """A Hermes that does not say which run is executing, or not in a way that is known here."""

    CASES = (
        (RuntimeError("a fault"), "RuntimeError: a fault"),
        ({"job_id": "0123456789ab"}, "AttributeError: 'dict' object has no attribute 'job_name'"),
        (Execution(None), "it named the job None"), (Execution(7), "it named the job 7"),
        (Execution(""), "it named the job ''"),
        (Execution(["jobos-evening"]), "it named the job ['jobos-evening']"))

    def test_the_three_refuse_and_say_so_and_the_server_is_asked_for_nothing(self):
        for says, why in self.CASES:
            context = self.loaded(says, evening_screens=OFF)
            for name, args in SCREENS.items():
                with self.subTest(says=says, tool=name):
                    self.assertEqual(self.call(context, name, args),
                                     ({"error": NOT_TOLD.format(why=why)}, []))

    def test_a_hermes_that_cannot_say_it_is_one_of_them(self):
        """A version that has no such call."""
        context = self.loaded(evening_screens=OFF)
        del context.current_cron_execution
        for name, args in SCREENS.items():
            with self.subTest(tool=name):
                answer, asked = self.call(context, name, args)
                self.assertEqual(asked, [])
                self.assertRegex(answer["error"], re.escape(NOT_TOLD).replace(
                    r"\{why\}", "AttributeError: .*current_cron_execution.*"))

    def test_with_the_setting_on_it_makes_no_difference(self):
        for says, _ in self.CASES:
            context = self.loaded(says, evening_screens="")
            for name, args in SCREENS.items():
                with self.subTest(says=says, tool=name):
                    self.assertEqual(self.call(context, name, args), self.as_today(name, args))


class Written:
    """The plugin's modules as they are written: what a tool asks the server for, by itself and
    through every function of the plugin that it uses."""

    ASKING = ("about_job", "to_job", "get", "post")
    """The methods of `tools.Server` that make a request. The address comes first in each."""

    def __init__(self):
        self.functions, self.imported = {}, set()
        for path in SOURCE.glob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in tree.body:
                if isinstance(node, ast.ImportFrom) and node.module == "tools":
                    self.imported |= {(path.stem, each.name) for each in node.names}
                elif isinstance(node, ast.FunctionDef):
                    self.functions[path.stem, node.name] = node
                elif isinstance(node, ast.ClassDef):
                    for each in node.body:
                        if isinstance(each, ast.FunctionDef):
                            # A class stands for its beginning, a method for itself.
                            name = node.name if each.name == "__init__" else f".{each.name}"
                            self.functions[path.stem, name] = each
                elif path.stem == "__init__" and ast.unparse(node).startswith("TOOLS = "):
                    # Each row of the table of tools ends with the handler, as `module.function`.
                    self.handlers = [tuple(ast.unparse(row.elts[-1]).split("."))
                                     for row in node.value.elts]

    def used(self, module, node):
        """The functions of the plugin that this one names."""
        for each in ast.walk(node):
            places = []
            if isinstance(each, ast.Name):
                places = [("tools" if (module, each.id) in self.imported else module, each.id)]
            elif isinstance(each, ast.Attribute):
                places = [(ast.unparse(each.value), each.attr), ("tools", f".{each.attr}")]
            yield from [place for place in places if place in self.functions][:1]

    def asks(self, module, name):
        """What a function asks the server for: of an address below the job its first word, and of
        any other its last. One that is put together where it is used is given as it is written."""
        seen, left, words = set(), [(module, name)], set()
        while left:
            place = left.pop()
            if place in seen:
                continue
            seen.add(place)
            node = self.functions[place]
            left += self.used(place[0], node)
            if place in {("tools", f".{each}") for each in self.ASKING}:
                continue        # these put the address together from what they are given
            for call in ast.walk(node):
                if (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                        and call.func.attr in self.ASKING
                        # A mapping has a `get` as well.
                        and (call.func.attr.endswith("_job")
                             or ast.unparse(call.func.value) in ("self", "server"))):
                    words.add(self.word(call))
        return words

    @staticmethod
    def word(call):
        address = call.args[0] if call.args else call
        while isinstance(address, ast.BinOp):       # "notes/" + quote(identifier)
            address = address.left
        if isinstance(address, ast.Constant):
            return address.value.strip("/").split("/")[0 if call.func.attr.endswith("_job") else -1]
        return ast.unparse(address)


NO_SCREEN = {"jobs", "clients", "deletions", "timeline", "meetings", "notes"}
"""What the server is asked for that gives nothing of a screen: names, times, what was said and what
was written down."""


class TheList(unittest.TestCase):
    """`evening.SCREENS` has every tool that gives something of a screen."""

    def setUp(self):
        self.written = Written()
        self.tools = [schema for schema, _ in hermes_plugin.TOOLS]
        self.assertEqual(len(self.written.handlers), len(self.tools),
                         "a tool is added somewhere else than in the table")

    def test_a_tool_that_reads_a_screen_by_the_source_of_the_plugin_is_on_the_list(self):
        """A new tool fails here where its first sentence speaks of a screen or a picture, or where
        it asks the server for anything beyond `NO_SCREEN`, until it is on the list too. A daily
        pass that works without the screens would otherwise read them by the new tool."""
        for schema, handler in zip(self.tools, self.written.handlers):
            with self.subTest(tool=schema["name"]):
                first = schema["description"].partition(". ")[0]
                asks = self.written.asks(*handler)
                self.assertEqual(
                    schema["name"] in evening.SCREENS,
                    bool(re.search("screen|picture", first.lower()) or asks - NO_SCREEN),
                    f"it says {first!r} and asks the server for {sorted(asks)}")

    def test_the_list_has_the_three_and_names_no_tool_that_is_not_there(self):
        self.assertEqual(sorted(evening.SCREENS), sorted(SCREENS))
        self.assertLessEqual(set(SCREENS), {schema["name"] for schema in self.tools})

    def test_what_a_tool_asks_the_server_for_is_read_as_it_is_written(self):
        """Without this a reading that finds nothing would pass every tool as harmless."""
        asks = {schema["name"]: self.written.asks(*handler) - {"deletions"}
                for schema, handler in zip(self.tools, self.written.handlers)}
        for name, expected in {
                "jobos_computers": {"jobs", "clients"}, "jobos_timeline": {"timeline", "clients"},
                "jobos_activity": {"activity", "clients"}, "jobos_search": {"search", "clients"},
                "jobos_screen": {"segments", "frame", "clients"},
                "jobos_meetings": {"meetings", "clients"},
                "jobos_transcript": {"meetings", "clients"}, "jobos_recall": {"notes"},
                "jobos_remember": {"meetings", "notes"}}.items():
            with self.subTest(tool=name):
                self.assertEqual(asks[name], expected)


if __name__ == "__main__":
    unittest.main()
