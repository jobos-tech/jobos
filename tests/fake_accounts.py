"""Stand-ins for the programs that know of an account: `hermes`, Claude's own program and `npm`.

    python -I fake_accounts.py PROGRAM DIR WORDS...

plays one of them, as the source of Hermes Agent 1.1.1 and of its plugin for Claude have it, and
prints without a flush where they do. No account is real, and nothing here uses the network.
`World` is what a test holds of the three: it says how they behave and reads what they were asked.

In DIR stand

- `play.json`, how the programs behave (`PLAY` has every word of it);
- `hermes/`, the home of the default agent, and in its `profiles/` those of the others. Each has
  an `agent.json` with the agent's settings, its sign-ins and its plugins;
- `claude.json`, what `claude auth status` answers, for a sign-in without a directory of its own;
- `go`, which the test makes when the person has approved a sign-in, refused or canceled it;
- `calls/`, a file for each call. Two programs that run at once can then not spoil one list;
- `started/`, a file for each call that has started another program, for the test to end both.
"""

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

CHATGPT, GROK = "openai-codex", "xai-oauth"
CLAUDE = "claude-subscription-directsdk-experimental"
CATALOG = "claude-subscription-directsdk"
OTHER_NAMES = {"chatgpt": CHATGPT, "chatgpt-codex": CHATGPT, "codex": CHATGPT,
               "openai_codex": CHATGPT, "grok-oauth": GROK, "x-ai-oauth": GROK,
               "xai-grok-oauth": GROK}
"""The other names that Hermes 1.1.1 takes for the providers of the plans. It has none for
Claude's."""

PLAY = {
    "who": "you@example.com",   # the account that Claude's program signs in with
    "plan": "plus",             # OpenAI's word for the plan, to which Hermes gives capitals
    "windows": [["Session", 3.0], ["Weekly", 12.0]],
    "details": [],              # its lines on credits and on extra usage
    "untold": "",               # why it gives neither, although it ends well
    "fails": {},                # the first words of a call of `hermes`, and its last line
    "says": {},                 # the same, and what it prints in the place of its own answer
    "hangs": [],                # the first words of calls that never end
    "shows": "",                # what `hermes auth add` shows in place of its own lines
    "starts": False,            # whether a call that waits has started another program
    "lingers": False,           # whether a sign-in goes on after its last word at Ctrl-C
    "tier": "max_20x",          # which Max plan Claude's program says it is, after a sign-in
    "claude_code": "a-code#of-the-page",    # the code that Claude's page shows
    "checks": True,             # whether Claude's program checks a code that is typed
    "trial": {},                # what the answer to a question has in place of its own
    "npm": "",                  # what `npm prefix -g` names
}

DEVICE = {
    CHATGPT: ("To continue, follow these steps:\n\n"
              "  1. Open this URL in your browser:\n"
              "     \033[94mhttps://auth.openai.com/codex/device\033[0m\n\n"
              "  2. Enter this code:\n"
              "     \033[94mABCD-12345\033[0m\n\n"
              "Waiting for sign-in... (press Ctrl+C to cancel)"),
    GROK: ("\nTo continue:\n"
           "  1. Open: https://accounts.x.ai/oauth2/device?user_code=ABCD-1234\n"
           "  2. If prompted, enter code: ABCD-1234\n"
           "Waiting for approval (polling every 5s)..."),
}
FIRST_MODEL = {CHATGPT: "gpt-6-sol", GROK: "grok-4.6"}
METERED = {"api_key": "an Anthropic API key", "api_key_helper": "an API key helper",
           "third_party": "a third-party cloud login"}
CLAUDE_PAGE = "https://claude.com/oauth/authorize?code=true&state=made-up"
SEEN = ("USER", "LOGNAME", "BROWSER", "COLUMNS", "CLAUDE_CONFIG_DIR", "ANTHROPIC_API_KEY",
        "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_FOUNDRY_API_KEY")


def read(path, otherwise):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return otherwise


def write(path, what):
    """Another program can read the file at the same moment, so it is put in place whole."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    beside = path.with_name(f"{path.name}.{os.getpid()}")
    beside.write_text(json.dumps(what), encoding="utf-8")
    os.replace(beside, path)


def capitals(word):
    """A provider's word for a plan as Hermes and its plugin for Claude hand it on."""
    return word.replace("_", " ").title()


def fail(text, status=1):
    print(text, file=sys.stderr)
    sys.exit(status)


class Player:
    """One call of one of the programs."""

    def __init__(self, program, top, words):
        self.top, self.words = Path(top), words
        self.play = {**PLAY, **read(self.top / "play.json", {})}
        self.home = self.top / "hermes"
        self.program = program
        self.note()

    def perform(self):
        if self.words[:1] == ["-p"]:
            _, name, *self.words = self.words
            if name != "default":
                self.home = self.home / "profiles" / name
            if not self.home.is_dir():
                fail(f"Error: Profile '{name}' does not exist.")
        said = " ".join(self.words if self.program == "hermes" else [self.program, *self.words])
        for first, line in self.play["fails"].items():
            if said.startswith(first):
                print("a line of noise", flush=True)
                fail(line)
        for first, text in self.play["says"].items():
            if said.startswith(first):
                print(text)
                sys.exit()
        if any(said.startswith(first) for first in self.play["hangs"]):
            self.wait_for_ever()
        getattr(self, f"play_{self.program}")(*self.words)

    def note(self):
        number = f"{time.time_ns()}-{os.getpid()}"
        self.called = self.top / "calls" / f"{number}.json"
        self.call = {"program": self.program, "words": self.words, "began": time.monotonic(),
                     "seen": {name: os.environ[name] for name in SEEN if name in os.environ}}
        write(self.called, self.call)

    def ended(self):
        write(self.called, {**self.call, "ended": time.monotonic()})

    def start_another(self):
        if self.play["starts"]:
            other = subprocess.Popen([sys.executable, "-I", "-c", "import time; time.sleep(120)"])
            write(self.top / "started" / self.called.name, [os.getpid(), other.pid])

    def wait_for_ever(self):
        self.start_another()
        write(self.top / "waits.json", " ".join(self.words))
        time.sleep(120)

    def linger(self):
        if self.play["lingers"]:
            time.sleep(60)

    def decided(self):
        """What the person did with the sign-in, once something was done."""
        write(self.top / "waits.json", " ".join(self.words))
        until = time.monotonic() + 60
        while time.monotonic() < until:
            if (self.top / "go").exists():
                return (self.top / "go").read_text(encoding="utf-8")
            time.sleep(0.02)
        return "refused"

    # An agent's file

    def agent(self, home=None):
        return {"settings": {}, "logins": {}, "plugins": {},
                **read((home or self.home) / "agent.json", {})}

    def change(self, agent):
        write(self.home / "agent.json", agent)

    def logins(self, provider):
        """The sign-ins of the agent, or those of the default one where it has none."""
        own = self.agent()["logins"].get(provider)
        return own or self.agent(self.top / "hermes")["logins"].get(provider, [])

    # hermes

    def play_hermes(self, *words):
        known = {"config": self.config, "auth": self.auth, "usage": self.usage,
                 "plugins": self.plugins, "-z": self.answer}
        if words[0] not in known:
            fail(f"hermes: error: argument command: invalid choice: '{words[0]}'", 2)
        known[words[0]](*words[1:])

    def config(self, action, *words):
        agent = self.agent()
        if action == "path":
            print("a notice that Hermes prints first")
            print(self.home / "config.yaml")
        elif action == "get":
            if words[0] not in agent["settings"]:
                fail(f"Config key not set: {words[0]}")
            print("a notice that Hermes prints first")
            print(json.dumps(agent["settings"][words[0]]))
        elif action == "set":
            key, value = words
            if key == "model.provider" and agent["settings"].get(key) != value:
                for route in ("model.base_url", "model.api_mode"):
                    agent["settings"].pop(route, None)
            agent["settings"][key] = value
            self.change(agent)
            print(f"\u2713 Set {key} = {value} in {self.home / 'config.yaml'}")
        elif action == "unset":
            if agent["settings"].pop(words[0], None) is None:
                fail(f"Config key not set: {words[0]}")
            self.change(agent)
            print(f"\u2713 Unset {words[0]}")

    def auth(self, action, provider, *words):
        getattr(self, f"auth_{action}")(provider, *words)

    def auth_status(self, provider):
        if provider == CLAUDE:
            if CLAUDE not in self.agent()["plugins"]:
                print(f"{provider}: logged out")
                return
            auth = self.claude_status()
            kind = METERED.get(auth.get("authMethod"))
            if auth.get("apiProvider", "firstParty") != "firstParty":
                kind = kind or f"the {auth['apiProvider']} backend"
            if not auth.get("loggedIn"):
                print(f"{provider}: Claude Code isn't signed in. Sign in with `claude auth login`, "
                      "then try again.")
            elif kind:
                print(f"{provider}: Claude Code would sign in with {kind}, which bills API usage "
                      "instead of your Claude subscription. Run `claude auth login` with your "
                      "Claude account, then select this provider again.")
            else:
                plan = capitals(auth.get("subscriptionType", ""))
                print(f"{provider}: signed in" + (f" (Claude {plan})" if plan else ""))
                print("  To add another Claude account, run `hermes auth add ...`.")
        elif rows := self.logins(provider):
            if rows[0].get("ended"):        # Hermes goes no further than the agent's own
                print(f"{provider}: logged out ({rows[0]['ended']})")
                return
            print(f"{provider}: logged in")
            print("  auth_type: oauth")
        else:
            print(f"{provider}: logged out (No credentials stored. Run `hermes auth` to "
                  "authenticate.)")

    def auth_list(self, provider):
        rows = self.logins(provider)
        if rows:
            print(f"{provider} ({len(rows)} credentials):")
        for number, row in enumerate(rows, 1):
            marker = "\u2190" if row.get("used", number == 1) else ""
            print(f"  #{number}  {row['who']:<20} {row.get('kind', 'oauth'):<7} id=1a2b3c "
                  f"priority={number - 1} manual:device_code {marker}".rstrip())

    def auth_add(self, provider, *words):
        """At Ctrl-C it takes its leave from ChatGPT with a word, and from Grok with the errors of
        Python. It makes up a name for the sign-in, as Hermes 1.1.2 did for both plans."""
        print(self.play["shows"] or DEVICE[provider])
        self.start_another()
        try:
            decided = self.decided()
        except KeyboardInterrupt:
            if provider == GROK:
                raise
            decided = "canceled"
        if decided == "canceled":
            print("Login canceled.", file=sys.stderr, flush=True)
            self.linger()
            sys.exit(130)
        if decided == "refused":
            fail("Login failed: The sign-in was refused on the provider's page.")
        agent = self.agent()
        rows = agent["logins"].setdefault(provider, [])
        number = len(rows) + 1
        rows.append({"who": f"{provider}-oauth-{number}"})
        self.change(agent)
        print(f'Added {provider} OAuth credential #{number}: "{rows[-1]["who"]}"')

    def auth_logout(self, provider):
        """The setting goes back where it has this very name, in whatever letters, and stays where
        it has another name of the provider."""
        agent = self.agent()
        if provider == CLAUDE and CLAUDE not in agent["plugins"]:
            print(f"Unknown provider: {provider}")
            sys.exit(1)
        known = agent["logins"].pop(provider, None)
        if agent["settings"].get("model.provider", "").strip().lower() == provider:
            agent["settings"]["model.provider"] = "auto"
        elif not known:
            print(f"No auth state found for {provider}.")
            return
        self.change(agent)
        print(f"Logged out of {provider}.")

    def usage(self, *words):
        provider = words[words.index("--provider") + 1]
        if provider == GROK:
            fail(f"No account usage available for provider '{provider}': the provider has no usage "
                 "endpoint.")
        untold = self.play["untold"]
        print(json.dumps({
            "provider": provider, "source": "usage_api", "title": "Account limits",
            "plan": capitals(self.play["plan"]) if provider == CHATGPT and not untold else None,
            "fetched_at": "2026-01-01T00:00:00+00:00",
            "windows": [{"label": label, "used_percent": used, "resets_at": None, "detail": None}
                        for label, used in ([] if untold else self.play["windows"])],
            "details": [] if untold else self.play["details"],
            "unavailable_reason": untold or None}, indent=2))

    def plugins(self, action, *words):
        agent = self.agent()
        if action == "list":
            print(json.dumps([{"name": name, "status": status, "version": "0.5.10",
                               "description": "", "source": "git", "removed": None}
                              for name, status in agent["plugins"].items()], indent=2))
        elif action == "install" and words == (CATALOG,):
            print(f"{CATALOG} [official] pinned @ 0a1b2c3d")
            agent["plugins"][CLAUDE] = "enabled"
            self.change(agent)
            print("Plugin installed. Provider plugins are active without an entry in "
                  "plugins.enabled.")
        else:
            fail(f"Error: no plugin {words}")

    def answer(self, question, *words):
        """`hermes -z`: one question, one answer, and a file that says who gave it."""
        def option(name):
            return words[words.index(name) + 1] if name in words else None

        settings = self.agent()["settings"]
        provider = option("--provider") or settings.get("model.provider")
        provider = OTHER_NAMES.get(str(provider).strip().lower(), provider)
        if provider in (None, "auto"):
            fail("Error: Hermes is not connected to any AI provider yet. Run `hermes model` to "
                 "pick one.")
        model = option("-m") or settings.get("model.default") or FIRST_MODEL.get(provider)
        signed_in = (self.claude_status().get("loggedIn") and CLAUDE in self.agent()["plugins"]
                     if provider == CLAUDE else self.logins(provider))
        trial = {"provider": provider, "model": model, "completed": True, "failed": False,
                 "failure": None, "says": "ready", "status": 0}
        if not model or not signed_in:
            trial.update(completed=False, failed=True, status=2,
                         says="Error: no model" if signed_in else "Error: not signed in")
        trial.update(self.play["trial"])
        write(option("--usage-file"), {key: trial[key] for key in (
            "provider", "model", "completed", "failed", "failure")})
        print(trial["says"])
        sys.exit(trial["status"])

    # Claude's own program

    def claude_file(self):
        """Where the sign-in is: Claude's program is told by the environment, and the plugin
        goes by the setting of the agent."""
        own = os.environ.get("CLAUDE_CONFIG_DIR") if self.program == "claude" else (
            self.agent()["settings"].get(f"plugins.entries.{CLAUDE}.settings.claude_config_dir"))
        return Path(self.top if own in (None, "~/.claude") else own) / "claude.json"

    def claude_status(self):
        return read(self.claude_file(), {"loggedIn": False, "authMethod": "none",
                                         "apiProvider": "firstParty"})

    def play_claude(self, *words):
        if words == ("auth", "status"):
            auth = self.claude_status()
            print(json.dumps(auth, indent=2))
            sys.exit(0 if auth["loggedIn"] else 1)
        if words != ("auth", "login", "--claudeai"):
            fail(f"error: unknown command {words}")
        print("Opening browser to sign in\u2026", flush=True)
        print(f"If the browser didn't open, visit: {CLAUDE_PAGE}", flush=True)
        print("Paste code here if prompted > ", end="", flush=True)
        self.start_another()
        typed = []

        def read_codes():
            for line in sys.stdin:
                typed.append(line)
            typed.append("")

        threading.Thread(target=read_codes, daemon=True).start()
        write(self.top / "waits.json", " ".join(words))
        until = time.monotonic() + 60
        try:
            while not (self.top / "go").exists() and not typed and time.monotonic() < until:
                time.sleep(0.02)
        except KeyboardInterrupt:
            time.sleep(0.3)
            print("\nLogin canceled.", flush=True)
            self.linger()
            os._exit(130)
        if not self.play["checks"]:
            time.sleep(60)
        if typed and typed[0].strip() != self.play["claude_code"]:
            code = typed[0].strip()
            print(f"\nLogin failed: The code {code} wasn't accepted." if code
                  else "\nLogin failed: The input ended.", flush=True)
            os._exit(1)
        write(self.claude_file(), {"loggedIn": True, "authMethod": "claude.ai",
                                   "apiProvider": "firstParty", "email": self.play["who"],
                                   "subscriptionType": "max", "planTier": self.play["tier"]})
        print("\nLogin successful.", flush=True)
        os._exit(0)     # the thread that reads would wait for the end of the input

    # npm

    def play_npm(self, *words):
        if words != ("prefix", "-g"):
            fail(f"npm error: unknown command {words}")
        print(self.play["npm"])


class World:
    """The computer of a test: its programs, its agents and who is signed in."""

    def __init__(self, top: Path):
        self.top, self.bin, self.home = top, top / "bin", top / "hermes"
        self.user = top / "user"
        for each in (self.bin, self.home, self.user, top / "calls", top / "tmp"):
            each.mkdir(parents=True, exist_ok=True)
        self._play = {}

    def hermes(self) -> list[str]:
        """The command that plays `hermes`."""
        return [sys.executable, "-I", str(Path(__file__).resolve()), "hermes", str(self.top)]

    def install(self, program: str, directory: Path | None = None) -> Path:
        """Put a program that plays `claude`, `npm` or `hermes` into a directory."""
        directory = directory or self.bin
        directory.mkdir(parents=True, exist_ok=True)
        words = [sys.executable, "-I", str(Path(__file__).resolve()), program, str(self.top)]
        if os.name == "nt":
            path = directory / f"{program}.cmd"
            path.write_text("@" + " ".join(f'"{word}"' for word in words) + " %*\n",
                            encoding="utf-8")
        else:
            path = directory / program
            path.write_text("#!/bin/sh\nexec " + " ".join(f"'{word}'" for word in words)
                            + ' "$@"\n', encoding="utf-8")
            path.chmod(0o755)
        return path

    def play(self, **how) -> None:
        """Say how the programs behave from now on. The words are those of `PLAY`."""
        assert how.keys() <= PLAY.keys(), how
        self._play.update(how)
        write(self.top / "play.json", self._play)

    def agent(self, name: str | None = None) -> Path:
        """The home of an agent, which is made where there is none."""
        home = self.home / "profiles" / name if name else self.home
        home.mkdir(parents=True, exist_ok=True)
        return home

    def set(self, name: str | None = None, *, settings=None, logins=None, plugins=None) -> None:
        """Change what an agent has: single settings, the sign-ins of a provider, plugins."""
        path = self.agent(name) / "agent.json"
        has = {"settings": {}, "logins": {}, "plugins": {}, **read(path, {})}
        for key, more in (("settings", settings), ("logins", logins), ("plugins", plugins)):
            has[key].update(more or {})
        write(path, has)

    def settings(self, name: str | None = None) -> dict:
        return read(self.agent(name) / "agent.json", {}).get("settings", {})

    def claude(self, directory: Path | None = None, **auth) -> None:
        """Have Claude's program be signed in, with its own words for how."""
        write((directory or self.top) / "claude.json", {
            "loggedIn": True, "authMethod": "claude.ai", "apiProvider": "firstParty",
            "email": "you@example.com", "subscriptionType": "max", **auth})

    def approve(self, what: str = "approved") -> None:
        """Have the person approve the sign-in, or have it be `refused` or `canceled`."""
        (self.top / "go").write_text(what, encoding="utf-8")

    def noted(self) -> list[dict]:
        """Every call with its words and what it saw, in the order of their beginnings."""
        return [read(path, {}) for path in sorted((self.top / "calls").glob("*.json"))]

    def calls(self, program: str = "hermes") -> list[str]:
        """The words of every call of a program, each call as one text."""
        return [" ".join(call["words"]) for call in self.noted() if call["program"] == program]


if __name__ == "__main__":
    # Hermes writes UTF-8 on every system. Release 1.1.1 writes each line to a pipe at once. This
    # one holds them back, as Python does by itself, and JobOS has to have them in time even so.
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    player = Player(sys.argv[1], sys.argv[2], sys.argv[3:])
    try:
        player.perform()
    finally:
        player.ended()
