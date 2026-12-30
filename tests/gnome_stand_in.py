"""A GNOME desktop for the tests of the extension that JobOS brings: its two commands, as one small
program under both names, and its session bus.

`Gnome` goes before another test case in the bases of a class. What GNOME keeps is in the directory
`gnome`: `settings.json` with the shell's settings, a file for each extension that the running shell
has seen, in `known`, and in `asked` a line for each command that ran.
"""

import json
import os
import sys
import tempfile
from pathlib import Path
from unittest import mock

from jobos.client.recorder import gnome_extension, linux
from tests import x_stand_in
from tests.test_front_gnome import told

PROGRAM = '''#!{python}
import json, os, shutil, sys, zipfile
from pathlib import Path

gnome, name, words = Path({gnome!r}), os.path.basename(sys.argv[0]), sys.argv[1:]
with open(gnome / "asked", "a") as out:
    out.write(" ".join([name, *(os.path.basename(word) for word in words)]) + "\\n")
fails = gnome / "fails"
if fails.exists() and " ".join([name, *words]).startswith(fails.read_text()):
    sys.exit("the stand-in\\n  does not do that")
known, places = gnome / "known", Path(os.environ["XDG_DATA_HOME"], "gnome-shell", "extensions")
if name == "gsettings":
    verb, schema, key, *value = words
    assert schema == "org.gnome.shell"
    settings = json.loads((gnome / "settings.json").read_text())
    if verb == "get":
        has = settings[key]
        print("@as []" if has == [] else str(has).lower() if isinstance(has, bool) else has)
    else:
        assert verb == "set" and isinstance(settings[key], list)
        settings[key] = json.loads(value[0])
        # In one step: a command that takes too long on a busy computer is killed.
        (gnome / "settings.new").write_text(json.dumps(settings))
        os.replace(gnome / "settings.new", gnome / "settings.json")
elif words[0] == "install":
    assert words[1] == "--force" and words[2].endswith(".shell-extension.zip")
    with zipfile.ZipFile(words[2]) as packed:
        packed.extractall(places / json.loads(packed.read("metadata.json"))["uuid"])
elif not (known / words[1]).exists():
    sys.exit(2)
elif words[0] == "uninstall":
    shutil.rmtree(places / words[1])
    (known / words[1]).unlink()
else:
    assert words[0] == "info"
'''


class Gnome:
    """A login on GNOME 48 on Wayland, whose person has other extensions."""

    OTHERS = {"enabled-extensions": ["dock@example.com", "it's@example.com"],
              "disabled-extensions": ["old@example.com"], "disable-user-extensions": False}

    def setUp(self):
        super().setUp()
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.gnome, self.data = root / "gnome", root / "data"
        (self.gnome / "known").mkdir(parents=True)
        (root / "bin").mkdir()
        for name in ("gsettings", "gnome-extensions"):
            program = root / "bin" / name
            program.write_text(PROGRAM.format(python=sys.executable, gnome=str(self.gnome)))
            program.chmod(0o755)
        self.bus = x_stand_in.Bus()
        self.addCleanup(self.bus.close)
        self.bus.says["ShellVersion"] = "48.7"
        self.session = "wayland"
        self.enterContext(mock.patch.dict(os.environ, {
            "PATH": str(root / "bin"), "XDG_DATA_HOME": str(self.data),
            "DBUS_SESSION_BUS_ADDRESS": self.bus.address}))
        self.enterContext(mock.patch.object(linux, "local_session",
                                            lambda: ("2", self.session, False)))
        self.enterContext(mock.patch.object(gnome_extension, "UP_SECONDS", 0.5))
        self.settings(**self.OTHERS)
        self.place = self.data / "gnome-shell" / "extensions" / gnome_extension.UUID

    def settings(self, **changed):
        """The shell's settings, with these ones `changed`. A name has `_` in the place of `-`."""
        path = self.gnome / "settings.json"
        has = json.loads(path.read_text()) if path.exists() else {}
        if changed:     # a look writes nothing, because a command can be writing at the same time
            has |= {name.replace("_", "-"): value for name, value in changed.items()}
            path.write_text(json.dumps(has))
        return has

    def ran(self):
        """The commands that ran since this was called last, but for those that only look."""
        path = self.gnome / "asked"
        lines = path.read_text().splitlines() if path.exists() else []
        path.unlink(missing_ok=True)
        return [line for line in lines if line.split()[1] not in ("get", "info")]

    def fails(self, command):
        """Every command that begins so fails from now on."""
        (self.gnome / "fails").write_text(command)

    def logs_in(self, runs=True):
        """The next login: the shell sees what is installed, and runs what is switched on."""
        has = self.settings()
        seen = self.place.is_dir()
        if seen:
            (self.gnome / "known" / gnome_extension.UUID).touch()
        self.bus.windows = told() if (
            seen and runs and not has["disable-user-extensions"]
            and gnome_extension.UUID in has["enabled-extensions"]
            and gnome_extension.UUID not in has["disabled-extensions"]) else OSError("nobody")
