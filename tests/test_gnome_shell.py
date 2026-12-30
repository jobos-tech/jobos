"""The extension of GNOME's shell (`jobos/client/recorder/gnome_shell`): what goes with it, and what
its code answers. No GNOME runs here: a Chrome runs the code, with stand-ins for the parts of the
shell that it uses."""

import fnmatch
import json
import re
import tempfile
import tomllib
import unittest
from pathlib import Path

from jobos.client.recorder import front_gnome, helper
from tests import test_page_browser as page

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "jobos" / "client" / "recorder" / "gnome_shell"

SHELL = """
const processes = {}, said = {}, calls = [];
let windows = [], exported = null, asks = [];
const Gio = {
    DBusCallFlags: {NONE: 0},
    DBus: {session: {
        call(owner, path, interface_, method, words, _type, _flags, _time, _stop, done) {
            asks.push([owner, path, interface_, method, words.value[0]]);
            const process = processes[words.value[0]];
            done(this, process);
        },
        call_finish(process) {
            if (process === undefined) throw new Error('no such name');
            return {deepUnpack: () => [process.number]};
        },
    }},
    DBusExportedObject: {wrapJSObject: (description, object) => ({
        export: (bus, path) => { exported = {description, object, path, bus}; },
        unexport: () => { exported = null; },
    })},
};
const GLib = {
    Variant: class { constructor(type, value) { this.type = type; this.value = value; } },
    file_get_contents(path) {
        const found = Object.values(processes).find(one => path === `/proc/${one.number}/cmdline`);
        if (!found) throw new Error('no such file');
        return [true, new TextEncoder().encode(found.words.map(word => word + '\\0').join(''))];
    },
};
const Meta = {WindowType: {NORMAL: 0, DESKTOP: 1, DOCK: 2, DIALOG: 3}};
const Shell = {WindowTracker: {get_default: () => ({get_window_app: window => window.app})}};
class Extension {}
const display = {focus_window: null};
const backend = {get_core_idle_monitor: () => ({get_idletime: () => 12500})};
const global = {display, backend, get_window_actors: () => [...windows].reverse()};

function surface(known = {}) {
    return {is_mapped: () => known.mapped ?? true, get_children: () => known.parts ?? [],
        has_mapped_clones: () => known.copied ?? false,
        ...('obscured' in known ? {is_obscured: known.obscured} : {})};
}
function opened(known = {}) {
    const window = {
        app: known.app, window_type: known.type ?? 0,
        get_id: () => known.id ?? 1, get_title: () => 'title' in known ? known.title : 'a title',
        get_wm_class: () => known.names?.[0] ?? null,
        get_wm_class_instance: () => known.names?.[1] ?? null,
        get_gtk_application_id: () => known.names?.[2] ?? null,
        get_sandboxed_app_id: () => known.names?.[3] ?? null,
        get_frame_rect: () => ({x: 1, y: 2, width: 3, height: 4}),
    };
    window.find_root_ancestor = () => known.of ?? window;
    const inside = surface({parts: [surface({obscured: false, ...known.surface})]});
    return {meta_window: window, ...surface({parts: [inside], ...known})};
}
function ask(sender) {
    const got = {};
    exported.object.ListAsync([], {
        get_sender: () => sender,
        return_value: ({type, value}) => Object.assign(got, {type}, JSON.parse(value[0])),
        return_dbus_error: (name, text) => { got.name = name; got.error = text; },
    });
    return got;
}
"""

STEPS = r"""
const it = new JobOS();
it.enable();
said.object = [exported.path, exported.bus === Gio.DBus.session, exported.description];
let number = 100;
const runs = (...words) => { const name = `:1.${number}`;
    processes[name] = {number: number++, words}; return name; };
const jobos = runs('/usr/bin/python3', '-B', '-m', 'jobos.client.recorder.linux', 'desktop');

said.asked = {};
for (const [what, words] of Object.entries(PROGRAMS))
    said.asked[what] = ask(runs(...words)).error ?? 'told';
said.gone = ask(':1.7').error;
asks = [];
ask(jobos); ask(jobos);
said.once = [...asks];

const shown = known => { windows = [opened({id: 5, ...known})]; const [one] = ask(jobos).windows;
    return [one.shows, one.copied]; };
said.shows = {
    open: shown({}),
    covered: shown({surface: {obscured: true}}),
    minimized: shown({mapped: false}),
    'not drawn yet': shown({surface: {mapped: false}}),
    'a part that is open': shown({parts: [surface({obscured: true}), surface({obscured: false})]}),
    'one that says nothing': shown({parts: [surface()]}),
    'a copy of a minimized one': shown({mapped: false, copied: true}),
};

const app = {get_id: () => 'org.example.Vault.desktop', get_name: () => 'Vault'};
const names = ['Vault', 'vault', 'org.example.Vault', 'org.example.Box'];
const main = opened({id: 5, names, app});
const menu = opened({id: 6, title: null, of: main.meta_window, app});
const desk = opened({id: 7, names: ['ding'], type: Meta.WindowType.DESKTOP});
windows = [menu, main, desk];
display.focus_window = main.meta_window;
said.windows = ask(jobos);
display.focus_window = desk.meta_window;
said.desktop = ask(jobos).windows.map(one => one.front);
display.focus_window = null;
said.nothing = ask(jobos).windows.map(one => one.front);

windows = [main];
said.idle = [];
for (const say of [() => ({get_idletime: () => 12500}), () => ({get_idletime: () => 0}), () => ({}),
    () => null, undefined, () => { throw new Error('no monitor'); }]) {
    backend.get_core_idle_monitor = say;
    const {windows: found, idle} = ask(jobos);
    said.idle.push([found.length, idle ?? null]);
}

windows = [main, {}];
said.broken = ask(jobos);
it.disable();
said.after = exported;
it.enable();
windows = [];
said.again = ask(jobos).windows;
"""

PROGRAMS = {
    "the feeder": helper("linux", "desktop", 1),
    "the command": ["/home/you/tools/jobos/bin/python", "/home/you/.local/bin/jobos", "client",
                    "leave-out", "windows"],
    "the command as a module": ["/usr/bin/python3", "-m", "jobos", "setup"],
    "a script that is given the word": ["/usr/bin/python3", "/home/you/spy.py", "jobos"],
    "another module": ["/usr/bin/python3", "-m", "jobosity"],
    "another file": ["/usr/bin/python3", "/home/you/jobos/spy.py"],
    "a program of that name": ["jobos"],
    "a viewer": ["less", "jobos.txt"],
    "a viewer of the command": ["less", "/home/you/.local/bin/jobos"],
    "a file that is called so": ["/usr/bin/python3", "jobos"],
    "a sandbox's way to the bus": ["xdg-dbus-proxy", "--args=44"],
    "nothing": [],
}


class Files(unittest.TestCase):
    def test_the_directory_holds_what_the_shell_reads_and_the_project_ships_it(self):
        self.assertEqual(sorted(path.name for path in SOURCE.iterdir()),
                         ["extension.js", "metadata.json"])
        project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        shipped = project["tool"]["setuptools"]["package-data"]["jobos.client.recorder"]
        for path in SOURCE.iterdir():
            self.assertTrue(any(fnmatch.fnmatchcase(f"gnome_shell/{path.name}", pattern)
                                for pattern in shipped), path.name)

    def test_the_look_asks_for_what_the_extension_has(self):
        code = (SOURCE / "extension.js").read_text(encoding="utf-8")
        _owner, path, interface, method = front_gnome.LIST
        self.assertIn(f"'{path}'", code)
        self.assertIn(f'<interface name="{interface}">', code)
        self.assertIn(f'<method name="{method}">', code)
        self.assertIn(f"    {method}Async(", code)

    def test_it_is_for_gnome_45_and_later_whose_extensions_are_modules(self):
        about = json.loads((SOURCE / "metadata.json").read_text(encoding="utf-8"))
        self.assertEqual(about["shell-version"][0], "45")
        self.assertEqual(about["shell-version"],
                         [str(number) for number in range(45, 45 + len(about["shell-version"]))])
        # GNOME switches every other extension off when the screen is locked, and on again some time
        # after it is unlocked.
        self.assertEqual(about["session-modes"], ["user", "unlock-dialog"])


@unittest.skipUnless(page.chrome(), "needs a Chrome that runs the extension's code")
class Answers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        code = (SOURCE / "extension.js").read_text(encoding="utf-8")
        code, imports = re.subn(r"^import .*;\n", "", code, flags=re.M)
        assert imports == 5, "a new import needs a stand-in here"
        code = code.replace("export default class", "class")
        steps = STEPS.replace("PROGRAMS", json.dumps(PROGRAMS))
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            (home / "page.html").write_text(
                f"<!DOCTYPE html><pre id=left></pre><script>{SHELL}{code}\ntry {{ {steps} }}"
                "catch (error) { said.fault = String(error.stack); }\n"
                "document.getElementById('left').textContent = JSON.stringify(said);</script>",
                encoding="utf-8")
            nodes = page.loaded(page.chrome(), home, (home / "page.html").as_uri())
        cls.said = json.loads(next(node.text() for node in nodes
                                   if node.attrs.get("id") == "left"))
        assert "fault" not in cls.said, cls.said["fault"]

    def test_it_is_on_the_session_bus_from_the_login_on_and_goes_with_the_extension(self):
        path, on_the_bus, _description = self.said["object"]
        self.assertEqual((path, on_the_bus), (front_gnome.LIST[1], True))
        self.assertIsNone(self.said["after"])
        self.assertEqual(self.said["again"], [])

    def test_a_program_of_jobos_is_told_and_no_other(self):
        told = {what for what, answer in self.said["asked"].items() if answer == "told"}
        self.assertEqual(told, {"the feeder", "the command", "the command as a module"})
        self.assertEqual({answer for answer in self.said["asked"].values()} - {"told"},
                         {"this list is for JobOS alone"})
        self.assertEqual(self.said["gone"], "this list is for JobOS alone")

    def test_the_bus_is_asked_once_who_a_program_is(self):
        self.assertEqual(self.said["once"], [["org.freedesktop.DBus", "/org/freedesktop/DBus",
                                              "org.freedesktop.DBus", "GetConnectionUnixProcessID",
                                              ":1.100"]])

    def test_whether_a_window_can_be_seen(self):
        self.assertEqual(self.said["shows"], {
            "open": [True, False], "covered": [False, False], "minimized": [False, False],
            "not drawn yet": [False, False], "a part that is open": [True, False],
            "one that says nothing": [True, False], "a copy of a minimized one": [False, True]})

    def test_what_is_told_of_each(self):
        told = self.said["windows"]
        self.assertEqual(told["type"], "(s)")
        menu, main, desk = told["windows"]
        own = ["Vault", "vault", "org.example.Vault", "org.example.Box"]
        self.assertEqual(main, {
            "id": 5, "apps": [*own, *own, "org.example.Vault.desktop"], "name": "Vault",
            "title": "a title", "box": [1, 2, 3, 4], "shows": True, "copied": False, "front": True})
        # A menu says nothing of itself, and belongs to the window over which it opened.
        self.assertEqual(menu, {**main, "id": 6, "title": None, "front": False,
                                "apps": [None] * 4 + own + ["org.example.Vault.desktop"]})
        self.assertEqual((desk["apps"][0], desk["front"], "name" in desk), ("ding", False, False))

    def test_the_desktop_itself_is_not_in_front(self):
        self.assertEqual(self.said["desktop"], [False] * 3)
        self.assertEqual(self.said["nothing"], [False] * 3)

    def test_it_says_for_how_many_seconds_nobody_has_touched_a_key_or_the_mouse(self):
        """Where the compositor does not tell that, the windows are told all the same."""
        self.assertEqual(self.said["windows"]["idle"], 12.5)
        self.assertEqual(self.said["idle"], [[1, 12.5], [1, 0], *[[1, None]] * 4])

    def test_a_window_of_which_it_cannot_tell_makes_the_whole_answer_an_error(self):
        """Without it a password manager could be missing from the list and nobody would know."""
        self.assertEqual(set(self.said["broken"]), {"name", "error"})
        self.assertEqual(self.said["broken"]["name"], "tech.jobos.Error")


if __name__ == "__main__":
    unittest.main()
