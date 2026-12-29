"""An account with AI agents for the tests of `jobos connect`: a home in a temporary directory, the
records of a server with two jobs, the settings of the agents as those programs write them, and one
stand-in for the commands of Claude Code, Codex and Gemini CLI.

No real agent is started and no real settings are read: the variables that name an agent's
directory are taken out of the environment, and `connect.program` finds the stand-in alone.
"""

import contextlib
import io
import json
import os
import re
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from jobos import cli, connect, mcp, paths, setup, update
from jobos.server import run
from jobos.server.store import Store

FAKE = r'''"""A stand-in for `claude`, `codex` and `gemini`, whose name is the first word. It takes
the words that the makers' pages give for the two commands that JobOS uses, and refuses every other,
so that a line which the real program would not take fails here as well. It writes the settings as
that program does. Each call is noted in calls.json beside this file, with the variables that name
the directory of the settings.

FAKE_AGENT says what else happens: `fails` ends every call with an error, `lies` ends well and
writes nothing, `complains` writes and ends with an error all the same, `no add` refuses to add,
`adds more` writes a key of its own into each entry, and `garbles` writes other arguments than it
was given.
"""
import json
import os
import re
import sys
import tomllib
from pathlib import Path

agent, *words = sys.argv[1:]
log = Path(__file__).with_name("calls.json")
calls = json.loads(log.read_text()) if log.exists() else []
NAMES = ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "GEMINI_CLI_HOME")
calls.append({"words": [agent, *words], "in": os.getcwd(), "reads": sys.stdin.read(),
              "set": {name: os.environ[name] for name in NAMES if name in os.environ}})
log.write_text(json.dumps(calls))
how, home = os.environ.get("FAKE_AGENT", ""), Path.home()


def fail(said):
    print("a line of noise")
    print(said, file=sys.stderr)
    sys.exit(1)


if how == "fails" or how == "no add" and words[1:2] == ["add"]:
    fail("the disk is on fire")
if how == "lies":
    sys.exit()

verb, rest = words[1], words[2:]
if words[0] != "mcp" or verb not in ("add", "remove"):
    fail(f"unknown command {words}")
if agent == "claude":
    own = os.environ.get("CLAUDE_CONFIG_DIR")
    file = Path(own or home) / ".claude.json"
    if rest[:2] != ["--scope", "user"]:
        fail("the entry would go into the settings of one project")
    rest = rest[2:]
    if verb == "add":
        if rest[:2] != ["--transport", "stdio"] or rest[3:4] != ["--"]:
            fail(f"error: unknown option in {rest}")
        name, command, args = rest[2], rest[4], rest[5:]
elif agent == "codex":
    own = os.environ.get("CODEX_HOME")
    if own and not Path(own).is_dir():
        fail(f"CODEX_HOME points to {own!r}, but that path does not exist")
    file = Path(own or home / ".codex") / "config.toml"
    if verb == "add":
        if rest[1:2] != ["--"]:
            fail(f"error: unexpected argument in {rest}")
        name, command, args = rest[0], rest[2], rest[3:]
elif agent == "gemini":
    file = Path(os.environ.get("GEMINI_CLI_HOME") or home) / ".gemini" / "settings.json"
    if rest[:2] != ["--scope", "user"]:
        fail("the entry would go into the settings of one project")
    rest = rest[2:]
    if verb == "add":
        if rest[:2] != ["--transport", "stdio"] or rest[4:5] != ["--"]:
            fail(f"Unknown arguments in {rest}")
        name, command, args = rest[2], rest[3], rest[5:]
else:
    fail(f"no agent {agent}")
if verb == "remove":
    [name] = rest
elif how == "garbles":
    args = [" ".join(args)]
more = {"startup": 10} if how == "adds more" else {}

text = file.read_text(encoding="utf-8") if file.exists() else ""
if agent == "codex":
    there = name in tomllib.loads(text).get("mcp_servers", {})
    section = re.compile(rf"(?ms)^\[mcp_servers\.{name}(?:\.[^\]]*)?\]\n.*?(?=^\[|\Z)")
    text = section.sub("", text)
    if verb == "add":
        text = text.rstrip("\n") + ("\n\n" if text.strip() else "")
        text += (f"[mcp_servers.{name}]\ncommand = {json.dumps(command)}\n"
                 f"args = [{', '.join(map(json.dumps, args))}]\n"
                 + "".join(f"{key} = {json.dumps(value)}\n" for key, value in more.items()))
    elif not there:
        print(f"No MCP server named '{name}' found.")
        sys.exit()
else:
    # A comment of Gemini CLI's file stands in the first line here, and stays.
    head = re.match(r"(?:\s*//[^\n]*\n)*", text)[0]
    found = json.loads(text[len(head):] or "{}")
    servers = found.setdefault("mcpServers", {})
    if verb == "add":
        if agent == "claude" and name in servers:
            fail(f"MCP server {name} already exists in user config")
        entry = {"command": command, "args": args, **more}
        servers[name] = ({"type": "stdio", **entry, "env": {}} if agent == "claude" else entry)
    elif name in servers:
        del servers[name]
    elif agent == "claude":
        fail(f"No user-scoped MCP server found with name: {name}")
    text = head + json.dumps(found, indent=2)
file.parent.mkdir(parents=True, exist_ok=True)
file.write_text(text, encoding="utf-8")
if how == "complains":
    fail("the change could not be confirmed")
print(f"done: {verb} {name}")
'''

SETTINGS = {
    "claude-code": """{
  "numStartups": 42,
  "projects": {
    "/home/you/a project": {
      "allowedTools": [],
      "mcpServers": {}
    }
  },
  "mcpServers": {
    "files": {
      "type": "stdio",
      "command": "npx",
      "args": [
        "-y",
        "a-server"
      ],
      "env": {}
    }
  },
  "userID": "0"
}""",
    "claude-app": """{
  "globalShortcut": "",
  "mcpServers": {
    "files": {
      "command": "npx",
      "args": ["-y", "a-server", "/home/you/Desktop"]
    }
  },
  "preferences": {"menuBarEnabled": false, "scale": 1.50}
}
""",
    "codex": """# what the person wrote
model = "a-model"          # and why

[mcp_servers.files]
command = "npx"
args = ["-y", "a-server"]

[tui]
notifications = true
""",
    "cursor": """{
\t"mcpServers": {
\t\t"files": {"command": "npx", "args": ["-y", "a-server"]}
\t}
}
""",
    "vscode": """{
    "mcpServers": {
        "playwright": {
            "type": "stdio",
            "command": "npx",
            "args": ["-y", "@playwright/mcp@latest"],
            "tools": ["*"]
        }
    }
}
""",
    "gemini": """// what the person wrote
{
  "ui": {
    "theme": "Default"
  }
}""",
}
"""The settings of each agent before JobOS was there, as its program or its maker's page has
them."""

FILES = {"claude-code": ".claude.json", "codex": ".codex/config.toml",
         "claude-app": ".config/Claude/claude_desktop_config.json", "cursor": ".cursor/mcp.json",
         "vscode": ".copilot/mcp-config.json", "gemini": ".gemini/settings.json"}
"""Where they lie on Linux, below the home."""

COMMANDS = {"claude-code": "claude", "codex": "codex", "gemini": "gemini"}
"""The agents with a command for their settings."""


class Account(unittest.TestCase):
    """The account, on Linux unless a test says otherwise. None of the agents is there."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "account"
        self.home.mkdir()
        self.fake = self.tmp / "agents" / "fake.py"
        self.fake.parent.mkdir()
        self.fake.write_text(FAKE, encoding="utf-8")
        self.system, self.commands = "linux", set()
        self.have_jobos = set()     # the other Pythons of the computer with a JobOS of their own
        self.answers = None         # what the person types; None where nobody is there
        for patch in (mock.patch.dict(os.environ, {
                          "HOME": str(self.home), "USERPROFILE": str(self.home),
                          "APPDATA": str(self.home / "AppData" / "Roaming"),
                          "LOCALAPPDATA": str(self.home / "AppData" / "Local"),
                          "JOBOS_HOME": str(self.tmp / "jobos")}),
                      mock.patch.object(connect, "program", self.program),
                      mock.patch.object(connect, "_system", lambda: self.system),
                      mock.patch.object(update, "_has_jobos", self.have_jobos.__contains__)):
            patch.start()
            self.addCleanup(patch.stop)
        for name in ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "GEMINI_CLI_HOME", "COPILOT_HOME",
                     "XDG_CONFIG_HOME", "FAKE_AGENT"):
            os.environ.pop(name, None)
        self.dirs = paths.prepare(paths.dirs())
        self.add_job("acme", "Acme Ltd")
        self.add_job("globex", "Globex")

    def add_job(self, job, name):
        store = Store(run.store_path(self.dirs))
        try:
            store.add_job(job, name)
        finally:
            store.close()

    def program(self, name):
        return [sys.executable, str(self.fake), name] if name in self.commands else None

    # What a test sets up.

    def has(self, *agents):
        """These agents are on the computer, with settings from before JobOS."""
        for agent in agents:
            self.file(agent).parent.mkdir(parents=True, exist_ok=True)
            self.file(agent).write_bytes(SETTINGS[agent].encode("utf-8"))
            # The settings of VS Code are those of Copilot, which can be there without it.
            command = COMMANDS.get(agent) or {"vscode": "code"}.get(agent)
            if command:
                self.commands.add(command)

    def moves(self, python="/opt/another/bin/python"):
        """JobOS runs from another Python from now on."""
        patch = mock.patch("jobos.autostart._python", lambda: python)
        patch.start()
        self.addCleanup(patch.stop)

    def edit(self, agent, old, new):
        """The person changes the agent's settings."""
        text = self.text(agent)
        self.assertEqual(text.count(old), 1, text)
        self.file(agent).write_bytes(text.replace(old, new).encode("utf-8"))

    # What a test does.

    def jobos(self, *words):
        """What `jobos WORDS` does: its status, what it prints and what it says of an error. The
        person types `self.answers`, a line at each question, and is not there where it is
        None."""
        out, err = io.StringIO(), io.StringIO()
        answers = iter(self.answers or ())
        self.asked = []

        def ask(question=""):
            """An answer, or what the person pressed in the place of one."""
            self.asked.append(question)
            answer = next(answers)
            if isinstance(answer, str):
                return answer
            raise answer

        # In the temporary directory, so that nothing a fault writes lands in the work tree.
        with contextlib.chdir(self.tmp), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err), mock.patch("builtins.input", ask), \
                mock.patch.object(setup.Terminal, "interactive",
                                  lambda terminal: self.answers is not None):
            status = cli.main(list(words))
        return status, out.getvalue(), err.getvalue()

    def connected(self, agent, job="acme"):
        """Enter a job into an agent, which has to go well."""
        status, out, err = self.jobos("connect", job, agent, "--yes")
        self.assertEqual((status, err), (0, ""))
        return out

    # What a test looks at.

    def file(self, agent):
        return self.home / FILES[agent]

    def text(self, agent):
        return self.file(agent).read_bytes().decode("utf-8")

    def servers(self, agent):
        """The entries in an agent's settings, read with other means than those of JobOS."""
        text = self.text(agent)
        if agent == "codex":
            return tomllib.loads(text).get("mcp_servers", {})
        return json.loads(re.sub(r"(?m)^//.*$", "", text) or "{}").get("mcpServers", {})

    def calls(self):
        """The words of each call of an agent's command so far."""
        return [call["words"] for call in self.every_call()]

    def every_call(self):
        log = self.fake.with_name("calls.json")
        return json.loads(log.read_text()) if log.exists() else []

    def noted(self):
        """What JobOS has noted as entered: the agent and the job of each entry."""
        return [(entry.agent, entry.job) for entry in connect.entries(self.dirs)]

    def words(self, job="acme"):
        return mcp.command(job)

    def entry(self, agent, job="acme"):
        return connect.of(connect.AGENTS[agent], job)
