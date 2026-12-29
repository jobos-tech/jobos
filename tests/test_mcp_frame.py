"""`jobos mcp JOB`, the program through which an agent speaks the Model Context Protocol with
JobOS: the exchange of messages itself, whatever the tools are. The program is the real one,
started with pipes for its standard input and output as an agent starts it."""

import contextlib
import errno
import io
import json
import os
import queue
import sqlite3
import subprocess
import sys
import sysconfig
import tempfile
import threading
import unittest
import venv
from pathlib import Path
from unittest import mock

import jobos
from jobos import about, autostart, cli, mcp, paths
from jobos.server import run
from jobos.server.store import Store, StoreError

PACKAGE = str(Path(jobos.__file__).resolve().parent.parent)
"""The directory from which the program that a test starts imports JobOS."""

NOISY = '''
import os, subprocess, sys, warnings
from jobos import cli, mcp

def noisy(job, params):
    warnings.warn("a warning of a library")
    print("a line of a library")
    print("a line to the output that Python opened", file=sys.__stdout__, flush=True)
    os.write(1, b"bytes to the output from a library that is no Python\\n")
    subprocess.run([sys.executable, "-c", "print('a line of a program that was started')"])
    try:
        os.write(2, b"bytes to the errors from a library that is no Python\\n")
    except OSError:
        pass        # there is no standard error
    return {}

mcp.METHODS["ping"] = noisy
sys.exit(cli.main())
'''
"""The program with a library in it that writes wherever a library can, at every `ping`."""


def environment(home, where):
    """The environment of a program that keeps its files under `home`, and its temporary
    files in `where`."""
    known = os.environ.get("PYTHONPATH")
    return dict(os.environ, JOBOS_HOME=str(home), TMPDIR=str(where), TEMP=str(where),
                TMP=str(where),
                PYTHONPATH=os.pathsep.join([PACKAGE, known] if known else [PACKAGE]))


class Program:
    """`jobos mcp JOB` in a process of its own, with pipes as an agent gives it. It ends with
    the test `test`, or before that with `end`.

    It keeps its files under `home`. The directory it starts in is empty and is where its
    temporary files go. Its standard error goes into a file, and says also what the program
    left open. `start` is what Python is told to run, and `through` a command that starts it.
    """

    SECONDS = 30
    """How long the program has for a line, and for its end. It takes a part of a second on
    a computer that is not busy."""

    def __init__(self, test, home, job="acme", start=("-m", "jobos"), through=()):
        tmp = tempfile.TemporaryDirectory()
        test.addCleanup(tmp.cleanup)
        self.test, self.count = test, 0
        self.where = Path(tmp.name) / "started here"
        self.where.mkdir()
        self.errors = Path(tmp.name) / "errors.txt"
        with open(self.errors, "wb") as errors:
            self.process = subprocess.Popen(
                [*through, sys.executable, "-B", "-W", "always::ResourceWarning", *start,
                 "mcp", job],
                env=environment(home, self.where), cwd=self.where, stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=errors)
        self.lines = queue.Queue()
        self.reader = threading.Thread(target=self._read)
        self.reader.start()
        test.addCleanup(self._close)

    def _read(self):
        for line in self.process.stdout:
            self.lines.put(line)
        self.lines.put(None)

    def _close(self):
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait()
        self.reader.join()
        self.process.stdout.close()
        with contextlib.suppress(OSError):
            self.process.stdin.close()

    def say(self, *lines):
        """Send lines to the program at once: bytes as they are, anything else as JSON."""
        self.process.stdin.write(b"".join(
            line if isinstance(line, bytes) else json.dumps(line).encode("utf-8") + b"\n"
            for line in lines))
        self.process.stdin.flush()

    def heard(self):
        """The next line of the program's output, as bytes. None once the output has ended."""
        try:
            return self.lines.get(timeout=self.SECONDS)
        except queue.Empty:
            self.test.fail(f"nothing was answered for {self.SECONDS} seconds, and the standard "
                           f"error says: {self.errors.read_text(encoding='utf-8')!r}")

    def answer(self):
        """The next message of the program, which is one line and ends as a line does."""
        line = self.heard()
        self.test.assertIsNotNone(line, self.errors.read_text(encoding="utf-8"))
        self.test.assertRegex(line, rb"\A[^\r\n]+\n\Z")
        return json.loads(line.decode("utf-8"))

    def ask(self, method, params=None):
        """Send a request, and give what the program answers to it: `result` or `error`."""
        self.count += 1
        request = {"jsonrpc": "2.0", "id": self.count, "method": method}
        self.say(request if params is None else request | {"params": params})
        answer = self.answer()
        self.test.assertEqual((answer.pop("jsonrpc", None), answer.pop("id", None)),
                              ("2.0", self.count))
        return answer

    def end(self):
        """End the program's input. Its exit status, what it had still to say, and all that it
        wrote to the standard error."""
        self.process.stdin.close()
        rest = []
        while (line := self.heard()) is not None:
            rest.append(line)
        return (self.process.wait(self.SECONDS), b"".join(rest),
                self.errors.read_text(encoding="utf-8"))


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.home = self.tmp / "home"

    def program(self, **how):
        return Program(self, self.home, **how)


def opening(revision):
    """What an agent that names this revision says of itself in its first request."""
    return {"protocolVersion": revision, "capabilities": {"roots": {"listChanged": True}},
            "clientInfo": {"name": "an-agent", "version": "1.0"}}


class Opening(Case):
    KNOWN = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")

    def test_an_agent_opens_the_exchange_and_ends_it(self):
        program = self.program()
        opened = program.ask("initialize", opening("2025-06-18"))["result"]
        self.assertEqual(opened["protocolVersion"], "2025-06-18")
        self.assertEqual(opened["capabilities"], {"tools": {}, "prompts": {}}, "and nothing else")
        self.assertEqual(opened["serverInfo"], {"name": "jobos", "version": about.version()})
        program.say({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.assertIsInstance(program.ask("tools/list")["result"]["tools"], list)
        self.assertEqual(program.end(), (0, b"", ""))
        self.assertEqual(os.listdir(program.where), [], "a file was left behind")

    def test_a_revision_that_it_knows_is_the_one_that_is_spoken(self):
        self.assertEqual(sorted(mcp.LEGACY), sorted(self.KNOWN))
        program = self.program()
        for revision in self.KNOWN:
            with self.subTest(revision=revision):
                opened = program.ask("initialize", opening(revision))["result"]
                self.assertEqual(opened["protocolVersion"], revision)

    def test_any_other_revision_is_answered_with_the_newest_that_it_knows(self):
        program = self.program()
        for revision in ("2024-10-07", "2999-01-01", "", "1.0", None, 7, ["2025-06-18"]):
            with self.subTest(revision=revision):
                opened = program.ask("initialize", opening(revision))["result"]
                self.assertEqual(opened["protocolVersion"], max(self.KNOWN))
        with self.subTest("none is named"):
            opened = program.ask("initialize")["result"]
            self.assertEqual(opened["protocolVersion"], max(self.KNOWN))


class Messages(Case):
    """What is answered to a line, and what is not. Requests are answered one after the
    other, so the answer to a `ping` that was sent behind a line shows that the line got
    none."""

    PING = {"jsonrpc": "2.0", "id": "behind", "method": "ping"}
    PONG = {"jsonrpc": "2.0", "id": "behind", "result": {}}

    def error(self, answer, code):
        """Hold an answer to be an error with this code and with a sentence. Its `id`."""
        self.assertEqual(sorted(answer), ["error", "id", "jsonrpc"])
        self.assertEqual((answer["jsonrpc"], answer["error"]["code"]), ("2.0", code))
        self.assertRegex(answer["error"]["message"], r"\A[A-Z`].*\.\Z")
        return answer["id"]

    def test_a_ping_is_answered(self):
        program = self.program()
        self.assertEqual(program.ask("ping"), {"result": {}})
        self.assertEqual(program.ask("ping", {}), {"result": {}})
        program.say({"jsonrpc": "2.0", "id": 7, "method": "ping", "params": None})
        self.assertEqual(program.answer(), {"jsonrpc": "2.0", "id": 7, "result": {}})

    def test_the_id_of_a_request_comes_back_as_it_was(self):
        program = self.program()
        for given in (0, 1, -5, 2 ** 53, 1.5, "", "a", "7", "caf\u00e9 \u2028 \U0001f600"):
            with self.subTest(id=given):
                program.say({"jsonrpc": "2.0", "id": given, "method": "ping"})
                answer = program.answer()
                self.assertEqual(answer, {"jsonrpc": "2.0", "id": given, "result": {}})
                self.assertIs(type(answer["id"]), type(given))

    def test_a_method_that_it_does_not_have(self):
        program = self.program()
        for method in ("resources/list", "completion/complete", "server/discover", "tools", ""):
            with self.subTest(method=method):
                program.say({"jsonrpc": "2.0", "id": method, "method": method})
                answer = program.answer()
                self.assertEqual(self.error(answer, -32601), method)
                self.assertIn(repr(method), answer["error"]["message"])

    def test_a_line_that_is_no_json(self):
        program = self.program()
        for line in (b"hello", b"{", b'{"jsonrpc": "2.0", "id": 1, "method": "ping"',
                     b"{'jsonrpc': '2.0'}", b'{"jsonrpc": "2.0", "id": 1, "method": "\xe9"}',
                     b"[" * 200_000):
            with self.subTest(line=line[:50]):
                program.say(line + b"\n", self.PING)
                self.assertIsNone(self.error(program.answer(), -32700))
                self.assertEqual(program.answer(), self.PONG)
        self.assertEqual(program.end(), (0, b"", ""))

    def test_a_message_that_is_no_request(self):
        program = self.program()
        for message in (7, "ping", None, True, [], {}, {"id": 1, "method": "ping"},
                        {"jsonrpc": "1.0", "id": 1, "method": "ping"},
                        {"jsonrpc": "2.0", "id": 1}, {"jsonrpc": "2.0", "id": 1, "method": 7},
                        {"jsonrpc": "2.0", "id": None, "method": "ping"},
                        {"jsonrpc": "2.0", "id": True, "method": "ping"},
                        {"jsonrpc": "2.0", "id": [1], "method": "ping"},
                        # The answer to a request, and this program has sent none.
                        {"jsonrpc": "2.0", "id": 1, "result": {}}):
            with self.subTest(message=message):
                program.say(message, self.PING)
                self.assertIsNone(self.error(program.answer(), -32600))
                self.assertEqual(program.answer(), self.PONG)

    def test_parameters_that_are_no_object(self):
        program = self.program()
        for params in ([], ["2025-06-18"], "all", 0, False):
            with self.subTest(params=params):
                program.say({"jsonrpc": "2.0", "id": 9, "method": "tools/list",
                             "params": params})
                self.assertEqual(self.error(program.answer(), -32602), 9)

    def test_a_notification_gets_no_answer(self):
        program = self.program()
        for method in ("notifications/initialized", "notifications/roots/list_changed", "ping",
                       "tools/call", "nothing/like/it"):
            with self.subTest(method=method):
                program.say({"jsonrpc": "2.0", "method": method}, self.PING)
                self.assertEqual(program.answer(), self.PONG)

    def test_an_empty_line_gets_no_answer(self):
        program = self.program()
        for line in (b"\n", b"\r\n", b" \t \n", b"\n\n\n"):
            with self.subTest(line=line):
                program.say(line, self.PING)
                self.assertEqual(program.answer(), self.PONG)

    def test_a_line_may_end_as_on_windows_and_begin_with_a_byte_order_mark(self):
        program = self.program()
        program.say(b"\xef\xbb\xbf" + json.dumps(self.PING).encode() + b"\r\n")
        self.assertEqual(program.answer(), self.PONG)

    def test_requests_are_answered_in_the_order_in_which_they_came(self):
        program = self.program()
        program.say(*({"jsonrpc": "2.0", "id": number, "method": method}
                      for number, method in enumerate(("tools/list", "ping", "none", "ping"))))
        self.assertEqual([program.answer()["id"] for _ in range(4)], [0, 1, 2, 3])

    def test_several_messages_in_an_array_are_answered_in_one(self):
        """The revision of 2025-03-26 has a server take that, and 2025-06-18 took it out."""
        program = self.program()
        program.say([self.PING, {"jsonrpc": "2.0", "method": "notifications/initialized"}, 7,
                     {"jsonrpc": "2.0", "id": 2, "method": "none"}], self.PING)
        first, second, third = program.answer()
        self.assertEqual(first, self.PONG)
        self.assertIsNone(self.error(second, -32600))
        self.assertEqual(self.error(third, -32601), 2)
        self.assertEqual(program.answer(), self.PONG)
        # An array of notifications alone gets no answer, and not an empty array.
        program.say([{"jsonrpc": "2.0", "method": "notifications/initialized"}], self.PING)
        self.assertEqual(program.answer(), self.PONG)


class Streams(Case):
    """The standard output carries messages and nothing else, and the program ends with its
    input."""

    NOISE = ("a warning of a library", "a line of a library",
             "a line to the output that Python opened",
             "bytes to the output from a library that is no Python",
             "a line of a program that was started",
             "bytes to the errors from a library that is no Python")

    def test_what_a_library_prints_goes_to_the_standard_error(self):
        program = self.program(start=("-c", NOISY))
        for _ in range(2):
            self.assertEqual(program.ask("ping"), {"result": {}})
        status, rest, errors = program.end()
        self.assertEqual((status, rest), (0, b""))
        for line in self.NOISE:
            self.assertIn(line, errors)

    @unittest.skipUnless(os.name == "posix", "a shell of POSIX starts it without an error stream")
    def test_without_a_standard_error_it_goes_nowhere(self):
        """An agent with a window of its own can start the program without one."""
        program = self.program(start=("-c", NOISY),
                               through=("/bin/sh", "-c", 'exec "$@" 2>&-', "sh"))
        for _ in range(2):
            self.assertEqual(program.ask("ping"), {"result": {}})
        self.assertEqual(program.end(), (0, b"", ""))

    def test_it_ends_with_its_input(self):
        self.assertEqual(self.program().end(), (0, b"", ""))

    def test_a_last_line_without_an_end_is_a_line(self):
        program = self.program()
        program.say(json.dumps(Messages.PING).encode())
        status, rest, errors = program.end()
        self.assertEqual((status, errors), (0, ""))
        self.assertEqual(json.loads(rest), Messages.PONG)

    def test_it_ends_where_the_agent_no_longer_reads(self):
        """An agent that was ended has closed both ends, and what was being answered then
        cannot be written."""
        errors = self.tmp / "errors.txt"
        with open(errors, "wb") as file, subprocess.Popen(
                [sys.executable, "-B", "-W", "always::ResourceWarning", "-m", "jobos", "mcp",
                 "acme"], env=environment(self.home, self.tmp), cwd=self.tmp,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=file) as process:
            process.stdout.close()
            process.stdin.write(json.dumps(Messages.PING).encode() + b"\n")
            process.stdin.close()
            status = process.wait(Program.SECONDS)
        self.assertEqual((status, errors.read_text(encoding="utf-8")), (0, ""))


class AtATerminal(Case):
    """A person who starts the program has nothing to say to it, and is told what it is for.
    The server's records are asked for the job first, so that a name that was mistyped is
    refused here and does not get into the settings of an agent."""

    def setUp(self):
        super().setUp()
        # An account of its own on each system, so that no test looks into the records of the
        # account that runs it.
        account = str(self.tmp / "account")
        self.enterContext(mock.patch.dict(os.environ, {"HOME": account, "USERPROFILE": account}))
        for name in ("JOBOS_HOME", "LOCALAPPDATA", "XDG_CONFIG_HOME", "XDG_DATA_HOME",
                     "XDG_STATE_HOME"):
            os.environ.pop(name, None)

    def records(self, job, home=None):
        """Make the records of a server that has the job, for this account or for a second
        copy of JobOS under `home`. Their file."""
        store = Store(self.place(home))
        try:
            store.add_job(job, "Acme Corp")
        finally:
            store.close()
        return store.path

    def place(self, home=None):
        """Where the server of this account keeps its records, or that of a second copy."""
        return run.store_path(paths.dirs({"JOBOS_HOME": str(home)} if home else None))

    def said(self, *words):
        """What `jobos WORDS` does at a terminal, from which nothing can be read here: its
        status, what it prints and what it says of an error. It makes no file whatever it
        says."""
        out, err = io.StringIO(), io.StringIO()
        before = sorted(self.tmp.rglob("*"))
        with mock.patch.dict(os.environ), contextlib.redirect_stdout(out), \
                mock.patch.object(sys, "stdin", mock.Mock(spec=["isatty"])), \
                contextlib.redirect_stderr(err):
            status = cli.main(list(words))
        self.assertEqual(sorted(self.tmp.rglob("*")), before, "a file was made or removed")
        return status, out.getvalue(), err.getvalue()

    def told(self, *words):
        """What it prints there for a job that the server has."""
        status, out, err = self.said(*words)
        self.assertEqual((status, err), (0, ""))
        return out

    def stanza(self, *words):
        """The entry for an agent's settings that is printed there."""
        said = self.told(*words)
        return json.loads(said[said.index("{"):])

    def test_it_says_what_it_is_and_prints_what_to_paste(self):
        self.records("acme")
        said, what_to_do, stanza = self.told("mcp", "acme").split("\n\n")
        self.assertEqual(said, (
            "This program is for an AI agent, which starts it and speaks with it over its "
            "standard input and output, by the Model Context Protocol. It gives the agent the "
            "tools that look into what JobOS recorded for the job acme and that keep the job's "
            "notes."))
        self.assertEqual(what_to_do, (
            "`jobos connect acme` puts it into the settings of Claude Code, the Claude "
            "application, Codex, Cursor (Grok Build), VS Code or Gemini CLI. For another agent on "
            "this computer, add this to its settings. An agent whose settings have another form "
            "takes the same command and arguments."))
        self.assertEqual(json.loads(stanza), {"mcpServers": {"jobos-acme": {
            "command": sys.executable, "args": ["-E", "-P", "-m", "jobos", "mcp", "acme"]}}})

    def test_the_entry_carries_the_home_of_a_second_copy(self):
        self.records("globex", self.home)
        [entry] = self.stanza("--home", str(self.home), "mcp", "globex")["mcpServers"].items()
        self.assertEqual(entry, ("jobos-globex", {"command": sys.executable, "args": [
            "-E", "-P", "-m", "jobos", "--home", str(self.home), "mcp", "globex"]}))

    def installed(self):
        """A Python of its own that has this JobOS, as uv makes one for a tool."""
        where = self.tmp / "tool"
        venv.create(where, symlinks=os.name == "posix")
        base = {"base": str(where), "platbase": str(where)}
        modules = Path(sysconfig.get_path("purelib", "venv", base))
        (modules / "jobos.pth").write_text(PACKAGE + "\n", encoding="utf-8")
        name = "python.exe" if os.name == "nt" else "python"
        return str(Path(sysconfig.get_path("scripts", "venv", base)) / name)

    def test_what_the_entry_names_runs_in_the_directory_of_any_project(self):
        """An agent can start the program where the person works. Python looks for modules in
        that directory first when it is told to run one, and before its own in those of
        `PYTHONPATH`, which many a terminal has for a project. A project can have a file of any
        name."""
        project = self.tmp / "project"
        project.mkdir()
        for name in ("jobos.py", "json.py", "argparse.py"):
            (project / name).write_text("raise SystemExit('a file of the project was run')\n")
        self.records("acme", self.home)
        with mock.patch.object(autostart, "_python", return_value=self.installed()):
            [entry] = self.stanza("--home", str(self.home), "mcp", "acme")["mcpServers"].values()
        for path in ("", ".", str(project)):
            with self.subTest(PYTHONPATH=path):
                done = subprocess.run(
                    [entry["command"], *entry["args"]], cwd=project,
                    env=environment("", self.tmp) | {"PYTHONPATH": path},
                    input=json.dumps(Messages.PING).encode() + b"\n", capture_output=True,
                    timeout=120)
                self.assertEqual((done.returncode, done.stderr), (0, b""))
                self.assertEqual(json.loads(done.stdout), Messages.PONG)

    def test_the_job_is_named_by_the_short_name_that_the_records_have(self):
        """That is the name by which the tools ask for the job. The records take no other form
        of it today, so one that they would take is stood in for."""
        self.records("acme")
        with mock.patch.object(Store, "job", return_value={"slug": "acme", "name": "Acme Corp"}):
            said, _, stanza = self.told("mcp", "Acme Corp").split("\n\n")
        self.assertIn(" for the job acme and ", said)
        [(name, entry)] = json.loads(stanza)["mcpServers"].items()
        self.assertEqual((name, entry["args"][-2:]), ("jobos-acme", ["mcp", "acme"]))

    def test_a_job_that_the_server_does_not_have_is_refused(self):
        self.records("acme")
        for job in ("globex", "acm", "acme-2", "ACME", " acme", "Acme Corp", ""):
            with self.subTest(job=job):
                self.assertEqual(self.said("mcp", job),
                                 (1, "", f"jobos: there is no job called {job}\n"))

    def test_where_there_are_no_records_it_names_the_computer_that_has_them(self):
        for home in (None, self.home):
            with self.subTest(home=home):
                self.assertEqual(
                    self.said(*(["--home", str(home)] if home else []), "mcp", "acme"),
                    (1, "", "jobos: this account has no JobOS server on this computer, since "
                            f"{self.place(home)} does not exist; run this on the computer that "
                            "runs the server, as the account that owns it.\n"))

    def test_records_that_cannot_be_opened_are_refused_in_their_words(self):
        file = self.records("acme")
        connection = sqlite3.connect(file)
        connection.execute("UPDATE meta SET value = '99' WHERE key = 'schema'")
        connection.commit()
        connection.close()
        for kind in ("the records of a later JobOS", "no records at all"):
            with self.subTest(kind):
                with self.assertRaises(StoreError) as refused:
                    Store(file)
                self.assertIn(str(file), str(refused.exception))
                self.assertEqual(self.said("mcp", "acme"),
                                 (1, "", f"jobos: {refused.exception}\n"))
            file.write_bytes(b"These are the words of a person. " * 200)

    @unittest.skipUnless(os.name == "posix" and os.geteuid() != 0,
                         "no directory is closed to this account, or not in this way")
    def test_records_in_a_directory_that_is_closed_are_not_taken_for_none(self):
        file = self.records("acme")
        file.parent.chmod(0)
        self.addCleanup(file.parent.chmod, 0o700)
        self.assertEqual(self.said("mcp", "acme"), (
            1, "", f"jobos: {file} cannot be used: {os.strerror(errno.EACCES)}\n"))

    def test_the_program_that_an_agent_starts_does_not_look_into_the_records(self):
        """It starts whatever the job is, also where the records cannot be opened. The tools
        say what is missing when they are called."""
        file = self.records("acme", self.home)
        for text in (file.read_bytes(), b"These are the words of a person. " * 200):
            with self.subTest(text=text[:16]):
                file.write_bytes(text)
                program = self.program(job="globex")
                self.assertEqual(program.ask("ping"), {"result": {}})
                self.assertEqual(program.end(), (0, b"", ""))


if __name__ == "__main__":
    unittest.main()
