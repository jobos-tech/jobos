"""The extension of GNOME's shell (`jobos/client/recorder/gnome_shell`): what goes with it, and what
its code answers. No GNOME runs here: a Chrome runs the code, with stand-ins for the parts of the
shell that it uses, and on a clock that the steps move."""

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
const processes = {}, said = {}, calls = [], timers = [];
let windows = [], exported = null, asks = [], clock = 0, space = 0, painted = [];

// Time passes, and what was to happen meanwhile happens, one thing after the other.
async function pass(time) {
    const until = clock + time;
    for (;;) {
        for (let turn = 0; turn < 100; turn++)
            await null;
        const [next] = timers.filter(one => one.at <= until).sort((one, two) => one.at - two.at);
        if (!next)
            break;
        timers.splice(timers.indexOf(next), 1);
        clock = next.at;
        next.run();
    }
    clock = until;
}
const Gio = {
    MemoryOutputStream: {new_resizable: () => ({})},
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
    PRIORITY_DEFAULT: 0, SOURCE_REMOVE: false,
    get_monotonic_time: () => clock * 1000,
    timeout_add(_priority, time, run) { timers.push({at: clock + time, run}); },
    Variant: class { constructor(type, value) { this.type = type; this.value = value; } },
    file_get_contents(path) {
        const found = Object.values(processes).find(one => path === `/proc/${one.number}/cmdline`);
        if (!found) throw new Error('no such file');
        return [true, new TextEncoder().encode(found.words.map(word => word + '\\0').join(''))];
    },
};
const Meta = {WindowType: {NORMAL: 0, DESKTOP: 1, DOCK: 2, DIALOG: 3}};
const Mtk = {Rectangle: class { constructor(sides) { Object.assign(this, sides); } }};
const Shell = {
    WindowTracker: {get_default: () => ({get_window_app: window => window.app})},
    Screenshot: {
        composite_to_stream(picture, _x, _y, _wide, _high, _scale, _cursor, _left, _top, _size,
            _stream, done) { GLib.timeout_add(0, picture.takes, () => done(null, picture)); },
        composite_to_stream_finish: picture => ({get_pixels: () => picture.pixels}),
    },
};
class Extension {}
const display = {focus_window: null};
const backend = {get_core_idle_monitor: () => ({get_idletime: () => 12500})};
const global = {display, backend, get_window_actors: () => [...windows].reverse(),
    workspace_manager: {get_active_workspace_index: () => space}};

const rectangle = ([x, y, width, height]) => ({x, y, width, height});
function surface(known = {}) {
    const place = () => known.drawn ?? known.whole ?? known.frame ?? [1, 2, 3, 4];
    return {is_mapped: () => known.mapped ?? true, get_children: () => known.parts ?? [],
        has_mapped_clones: () => known.copied ?? false,
        get_transformed_position: () => place().slice(0, 2),
        get_transformed_size: () => place().slice(2),
        get_paint_opacity: () => known.opacity ?? 255, get_effects: () => known.effects ?? [],
        ...('obscured' in known ? {is_obscured: known.obscured} : {})};
}
// A window. `frame` is its place without its shadow and `whole` the one with it. It is drawn there
// unless `drawn` says where, and `alpha` says for each point how opaque it is.
function opened(known = {}) {
    const window = {
        app: known.app, window_type: known.type ?? 0,
        get_id: () => known.id ?? 1, get_title: () => 'title' in known ? known.title : 'a title',
        get_wm_class: () => known.names?.[0] ?? null,
        get_wm_class_instance: () => known.names?.[1] ?? null,
        get_gtk_application_id: () => known.names?.[2] ?? null,
        get_sandboxed_app_id: () => known.names?.[3] ?? null,
        get_frame_rect: () => rectangle(known.frame ?? [1, 2, 3, 4]),
        get_buffer_rect: () => rectangle(known.whole ?? known.frame ?? [1, 2, 3, 4]),
        get minimized() { return known.minimized ?? false; },
    };
    window.find_root_ancestor = () => known.of ?? window;
    const {frame, whole} = known;
    known.parts ??= [surface({parts: [
        surface({obscured: false, frame, whole, ...known.surface})]})];
    return {meta_window: window, ...surface(known),
        paint_to_content({x, y, width, height}) {
            painted.push({id: window.get_id(), at: clock, line: [x, y, width, height]});
            if (known.fails)
                throw new Error('it has no picture');
            const count = known.pixels ?? width * height, pixels = new Uint8Array(4 * count);
            for (let n = 0; n < count; n++)
                pixels[4 * n + 3] = known.alpha?.(x + n % width, y + Math.floor(n / width)) ?? 255;
            const texture = {get_width: () => width, get_height: () => height, pixels,
                takes: known.takes ?? 0};
            return {get_texture: () => texture};
        }};
}
// The answer to JobOS, and time passes until it is there. With numbers of windows the question is
// the one that names them.
async function ask(sender, ...numbers) {
    let got = null;
    const call = {
        get_sender: () => sender,
        return_value: ({type, value}) => { got = {type, ...JSON.parse(value[0])}; },
        return_dbus_error: (name, error) => { got = {name, error}; },
    };
    if (numbers.length)
        exported.object.LookAsync([JSON.stringify(numbers)], call);
    else
        exported.object.ListAsync([], call);
    for (let waited = 0; !got && waited < 3000; waited++)
        await pass(waited ? 1 : 0);
    return got ?? {error: 'no answer'};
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
    for (const [which, ...numbers] of [[''], [', of a window', 5]])
        said.asked[what + which] = (await ask(runs(...words), ...numbers)).error ?? 'told';
said.gone = (await ask(':1.7')).error;
asks = [];
await ask(jobos); await ask(jobos);
said.once = [...asks];

const shown = async known => { windows = [opened({id: 5, ...known})];
    const [one] = (await ask(jobos)).windows; return [one.shows, one.copied]; };
said.shows = {
    open: await shown({}),
    covered: await shown({surface: {obscured: true}}),
    minimized: await shown({mapped: false}),
    'not drawn yet': await shown({surface: {mapped: false}}),
    'a part that is open': await shown({parts: [surface({obscured: true}),
        surface({obscured: false})]}),
    'one that says nothing': await shown({parts: [surface()]}),
    'a copy of a minimized one': await shown({mapped: false, copied: true}),
};

const app = {get_id: () => 'org.example.Vault.desktop', get_name: () => 'Vault'};
const names = ['Vault', 'vault', 'org.example.Vault', 'org.example.Box'];
const main = opened({id: 5, names, app});
const menu = opened({id: 6, title: null, of: main.meta_window, app});
const desk = opened({id: 7, names: ['ding'], type: Meta.WindowType.DESKTOP});
windows = [menu, main, desk];
display.focus_window = main.meta_window;
said.windows = await ask(jobos);
display.focus_window = desk.meta_window;
said.desktop = (await ask(jobos)).windows.map(one => one.front);
display.focus_window = null;
said.nothing = (await ask(jobos)).windows.map(one => one.front);

windows = [main];
said.idle = [];
for (const say of [() => ({get_idletime: () => 12500}), () => ({get_idletime: () => 0}), () => ({}),
    () => null, undefined, () => { throw new Error('no monitor'); }]) {
    backend.get_core_idle_monitor = say;
    const {windows: found, idle} = await ask(jobos);
    said.idle.push([found.length, idle ?? null]);
}

windows = [main, {}];
said.broken = await ask(jobos);
it.disable();
said.after = exported;
it.enable();
windows = [];
said.again = (await ask(jobos)).windows;

// A window in the corner of the top bar and the dock, with its shadow under both, and others in
// front of it. Each case begins with nothing known.
const corner = {id: 5, frame: [66, 32, 950, 790], whole: [50, 22, 982, 832]};
const full = [66, 32, 1854, 1048];
const vault = known => opened({...corner, ...known});
const browser = known => opened({id: 8, frame: full, ...known});
const terminal = known => browser({id: 9, alpha: () => 254, ...known});
const forget = async () => { windows = []; await ask(jobos); await pass(600); painted = []; };
const isSeen = async (...asked) => (await ask(jobos, ...asked)).windows
    .find(one => one.id === 5).shows;
const isThere = () => isSeen(5);
const lying = async (...all) => {
    await forget();
    windows = all;
    const seen = await isThere();
    return [seen, [...new Set(painted.map(one => one.id))]];
};
const hole = (left, top, wide, high) => (x, y) =>
    x >= left && x < left + wide && y >= top && y < top + high ? 200 : 255;
const inside = surface({obscured: false, whole: corner.whole});
said.lying = {
    'behind a browser': await lying(browser(), vault()),
    'behind a window as large': await lying(browser({frame: corner.frame}), vault()),
    'behind a see-through terminal': await lying(terminal(), vault()),
    'behind a terminal over a browser': await lying(terminal(), browser(), vault()),
    'behind a browser over a terminal': await lying(browser(), terminal(), vault()),
    'behind a small window over a browser': await lying(
        opened({id: 7, frame: [300, 300, 400, 300]}), browser(), vault()),
    'behind a small window': await lying(opened({id: 7, frame: [300, 300, 400, 300]}), vault()),
    'behind two that hold it together': await lying(browser({frame: [66, 32, 500, 1048]}),
        browser({id: 9, frame: [566, 32, 1354, 1048]}), vault()),
    'in front of a browser': await lying(vault(), browser()),
    'out to the left': await lying(browser({frame: [67, 32, 1853, 1048]}), vault()),
    'out above': await lying(browser({frame: [66, 33, 1854, 1047]}), vault()),
    'out to the right': await lying(browser({frame: [66, 32, 949, 1048]}), vault()),
    'out below': await lying(browser({frame: [66, 32, 1854, 789]}), vault()),
    'behind one that is minimized': await lying(browser({minimized: true}), vault()),
    'behind one that has gone': await lying(browser({mapped: false}), vault()),
    'behind one that fades': await lying(browser({opacity: 254}), vault()),
    'behind one that grows': await lying(browser({drawn: [64, 32, 1850, 1046]}), vault()),
    'behind one that stands to half a pixel': await lying(
        browser({drawn: [66, 32, 1854.5, 1048]}), vault()),
    'behind one with an effect': await lying(browser({effects: [{}]}), vault()),
    'while it moves itself': await lying(browser(), vault({drawn: [20, 500, 98, 83]})),
    'with a menu that is held too': await lying(browser(), vault({
        parts: [inside, surface({obscured: false, frame: [500, 700, 300, 380]})]})),
    'with a menu that reaches out': await lying(browser(), vault({
        parts: [inside, surface({obscured: false, frame: [500, 700, 300, 381]})]})),
    'with a covered part that reaches out': await lying(browser(), vault({
        parts: [inside, surface({obscured: true, frame: [500, 700, 300, 381]})]})),
    'with a copy on the screen': await lying(browser(), vault({copied: true})),
    'covered for the compositor': await lying(browser(), vault({surface: {obscured: true}})),
    'behind one with a hole over it': await lying(
        browser({alpha: hole(300, 400, 60, 50)}), vault()),
    'behind one with a hole beside it': await lying(
        browser({alpha: hole(1016, 32, 900, 1048)}), vault()),
    'behind one with mixed edges': await lying(
        browser({alpha: (x, y) => x < 68 || y < 34 ? 200 : 255}), vault()),
    'too small to look at': await lying(browser(), vault({frame: [66, 32, 4, 4]})),
    'behind one without a picture': await lying(browser({fails: true}), vault()),
    'behind one whose picture is empty': await lying(browser({pixels: 0}), vault()),
    'behind a slow window over a browser': await lying(
        browser({id: 9, takes: 90}), browser(), vault()),
    'of which the shell tells less': await lying(browser(),
        Object.assign(vault(), {get_transformed_position: undefined})),
};

const lines = begun => painted.map(({at, line}) => [at - begun, ...line]);
await forget();
windows = [browser(), vault()];
let begun = clock;
said.first = {seen: await isThere(), after: clock - begun, lines: lines(begun)};
// JobOS asks every 50 milliseconds from here on.
const asking = async (time, what = isThere) => {
    painted = [];
    const from = clock, seen = [];
    while (clock < from + time) {
        await pass(50);
        seen.push(await what());
    }
    return {seen: seen.filter(Boolean).length, lines: lines(from)};
};
said.later = await asking(6000);

// Who asks for no window, or for others, has the word of the compositor, and nothing is looked at.
await forget();
windows = [browser(), vault(), vault({id: 6})];
said.unasked = {
    'for none': await asking(1000, () => isSeen()),
    'for the one in front': await asking(1000, () => isSeen(8)),
    'for one that has gone': await asking(1000, () => isSeen(77)),
};
said.other = (await ask(jobos, 6)).windows.map(one => one.shows);
said.stopped = await asking(1000, () => isSeen());
const newcomer = runs('/usr/bin/python3', '-m', 'jobos', 'client', 'leave-out', 'windows');
said.newcomer = (await ask(newcomer, 5)).windows.map(one => one.shows);

// From a change on until it is told: how long that takes, and how many lines are looked at.
const front = {id: 8, frame: [...full]}, behind = {...corner};
const until = async answer => {
    painted = [];
    const from = clock;
    while (await isThere() !== answer && clock < from + 9000)
        await pass(50);
    const took = [clock - from, painted.length];
    await pass(20);
    return took;
};
const both = [opened(front), opened(behind)];
await forget();
windows = both;
Object.assign(said, {leaves: {}, returns: {}});
said.turns = {'at first': await until(false), 'nothing': await until(false)};
front.alpha = () => 254;
said.turns['see-through'] = await until(true);
said.stays = await asking(3000);
front.alpha = () => 255;
said.turns['opaque again'] = await until(false);
said.parts = {};
for (const [what, alpha] of Object.entries({
    'a stripe across it': hole(66, 500, 1854, 20), 'a stripe down it': hole(400, 32, 20, 1048),
    'a place of its own': hole(300, 400, 60, 50)})) {
    front.alpha = alpha;
    said.parts[what] = (await until(true))[0];
    front.alpha = () => 255;
    await until(false);
}
// It becomes see-through at some moment, while a line of these windows takes so long: when the last
// question comes whose answer hides the one behind it. The judge goes by that: it lets pictures
// through that were there before the question. Two more pairs of windows lie in front of all this.
const pairs = [32, 432].map((y, at) => ({id: 10 + at, frame: [1040, y, 410, 310]}));
windows = [...pairs.map(opened), ...pairs.map(({frame: [x, y]}, at) =>
    vault({id: 6 + at, frame: [x, y, 400, 300], whole: [x - 16, y - 10, 432, 342]})), ...both];
const all = () => isSeen(5, 6, 7);
const last = async (slow, takes) => {
    const found = [];
    for (let wait = 0; wait < 500; wait += 70) {
        await asking(1000, all);
        slow.forEach(one => { one.takes = takes; });
        await asking(1000 + wait, all);
        front.alpha = () => 254;
        const from = clock;
        let hides = null;
        while (clock < from + 2500) {
            const asked = clock - from;
            if (!await all())
                hides = asked;
            await pass(50);
        }
        found.push(hides);
        front.alpha = () => 255;
        slow.forEach(one => { one.takes = 0; });
    }
    return found;
};
said.last = {'its own, 490': await last([front], 490), 'the others, 490': await last(pairs, 490)};
for (const takes of [0, 100, 300])
    said.last[`its own, ${takes}`] = await last([front], takes);
windows = both;
await until(false);
for (const [what, [change, back]] of Object.entries({
    'is minimized': [{minimized: true}, {minimized: false}],
    'fades': [{opacity: 254}, {opacity: 255}],
    'is drawn small and elsewhere': [{drawn: [21, 36, 636, 375]}, {drawn: undefined}],
    'gets an effect': [{effects: [{}]}, {effects: []}],
    'is made small': [{frame: [1100, 300, 700, 600]}, {frame: full}],
    'stays on another workspace': [{mapped: false}, {mapped: true}],
})) {
    Object.assign(front, change);
    said.leaves[what] = await until(true);
    Object.assign(front, back);
    said.returns[what] = await until(false);
}
for (const [what, all] of Object.entries({
    'is closed': [both[1]], 'goes behind': [both[1], both[0]]})) {
    windows = all;
    said.leaves[what] = await until(true);
    windows = both;
    said.returns[what] = await until(false);
}
for (const [what, frame] of Object.entries({
    'the other is moved out': [40, 60, 950, 790], 'the other grows out': [66, 32, 1860, 790]})) {
    behind.frame = frame;
    said.leaves[what] = await until(true);
    behind.frame = corner.frame;
    said.returns[what] = await until(false);
}
await pass(400);
said.turns['a pause'] = await until(false);
await pass(700);
said.turns['a longer one'] = await until(false);
await pass(700);
front.alpha = () => 254;
said.turns['one in which it becomes see-through'] = await until(true);
front.alpha = () => 255;
await until(false);
await pass(1000);
said.turns['a second'] = await until(false);
for (const [what, change] of Object.entries({
    'its place': () => { behind.frame = [67, 32, 949, 790]; },
    'the place of the one in front': () => { front.frame = [66, 32, 1853, 1048]; },
    'the one in front': () => { front.id = 9; },
    'the workspace': () => { space = 1; },
})) {
    change();
    said.turns[what] = await until(false);
}

await forget();
windows = [browser(), vault(),
    vault({id: 6, frame: [66, 32, 600, 500], whole: [50, 22, 632, 542]})];
begun = clock;
said.two = [(await ask(jobos, 5, 6)).windows.map(one => one.shows), lines(begun)];
said.two.push((await asking(3000, () => ask(jobos, 5, 6))).lines);
// Seven windows lie there, for which a first look takes longer than a question waits.
const seven = [21, 22, 23, 24, 25, 26, 27];
await forget();
windows = [browser(), ...seven.map(id => vault({id, frame: [66, 32, 900 + id, 790]}))];
said.seven = [];
for (const _question of [1, 2])
    said.seven.push((await ask(jobos, ...seven)).windows.filter(one => one.shows).length);
await forget();
windows = [browser({takes: 10000}), vault()];
begun = clock;
said.late = [await isThere(), clock - begun];
await forget();
windows = [browser({takes: 90}), vault()];
begun = clock;
said.slow = [await isThere(), clock - begun, await isThere(), clock - begun];
// Lines that take longer than their turn, and then quick ones again.
const slow = {id: 8, frame: full};
await forget();
windows = [opened(slow), vault()];
await isThere();
slow.takes = 400;
said.behind = [await asking(4000)];
slow.takes = 0;
await pass(300);
await until(false);
said.behind.push(await asking(2000));
await forget();
windows = [browser({takes: 90}), vault()];
await isThere();
windows = [];
await ask(jobos);
painted = [];
await pass(1000);
said.over = painted.length;
await forget();
windows = [terminal({takes: 400}), browser({takes: 400, surface: {obscured: true}}), vault()];
begun = clock;
said.slow.push(await isThere(), clock - begun);
await forget();
windows = [browser({id: 9, takes: 90}), browser({surface: {obscured: true}}), vault()];
await isThere();
await pass(1000);
said.next = [...new Set(painted.map(one => one.id))];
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
        for (_owner, path, interface, method), takes in (
                (front_gnome.LIST, ""), (front_gnome.LOOK, '<arg type="s" direction="in"/>')):
            self.assertIn(f"'{path}'", code)
            self.assertIn(f'<interface name="{interface}">', code)
            self.assertIn(f'<method name="{method}">{takes}<arg type="s" direction="out"/>', code)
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
        assert imports == 6, "a new import needs a stand-in here"
        code = code.replace("export default class", "class")
        steps = STEPS.replace("PROGRAMS", json.dumps(PROGRAMS))
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            (home / "page.html").write_text(
                f"<!DOCTYPE html><pre id=left></pre><script>{SHELL}{code}\n"
                f"(async () => {{ try {{ {steps} }}"
                "catch (error) { said.fault = String(error.stack); }\n"
                "document.getElementById('left').textContent = JSON.stringify(said); })();"
                "</script>",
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
        self.assertEqual(told, {one + which for which in ("", ", of a window") for one in (
            "the feeder", "the command", "the command as a module")})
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

    def told(self, shows):
        """The cases in which the window shows or does not, and which windows were looked at."""
        return {what: looked_at for what, (seen, looked_at) in self.said["lying"].items()
                if seen == shows}

    def test_a_window_does_not_show_whose_whole_frame_one_in_front_hides(self):
        """The compositor takes one for seen of which the shadow alone shows."""
        self.assertEqual(self.told(False), {
            "behind a browser": [8], "behind a window as large": [8],
            "behind a browser over a terminal": [8], "behind a terminal over a browser": [9, 8],
            "behind a small window over a browser": [8],
            "behind one that stands to half a pixel": [8], "with a menu that is held too": [8],
            "with a covered part that reaches out": [8], "behind one with a hole beside it": [8],
            "behind one with mixed edges": [8], "covered for the compositor": []})

    def test_in_doubt_it_shows(self):
        """A password manager that shines through a terminal must stay left out."""
        self.assertEqual(self.told(True), {
            "behind a see-through terminal": [9], "behind one with a hole over it": [8],
            "behind one without a picture": [8], "behind one whose picture is empty": [8],
            "behind a slow window over a browser": [9], **dict.fromkeys((
                "behind a small window", "behind two that hold it together",
                "in front of a browser", "out to the left", "out above", "out to the right",
                "out below",
                "behind one that is minimized", "behind one that has gone", "behind one that fades",
                "behind one that grows", "behind one with an effect", "while it moves itself",
                "with a menu that reaches out", "with a copy on the screen", "too small to look at",
                "of which the shell tells less"), [])})

    def test_a_first_look_goes_along_every_line_and_takes_six_in_a_picture_of_the_screen(self):
        """No answer hides the window before that, and the one to this question waits for it."""
        first = self.said["first"]
        self.assertEqual((first["seen"], first["after"]), (False, 80))
        goes = [at for at, *_line in first["lines"]]
        self.assertEqual({at: goes.count(at) for at in goes},
                         {0: 6, 16: 6, 32: 6, 48: 6, 64: 6, 80: 4})
        lines = [line for _at, *line in first["lines"]]
        down = sorted(x for x, y, *size in lines if (y, size) == (34, [1, 786]))
        across = sorted(y for x, y, *size in lines if (x, size) == (68, [946, 1]))
        self.assertEqual((len(down), len(across)), (17, 17))
        # From edge to edge, without the two pixels there, and evenly.
        self.assertEqual((down[0], down[-1], across[0], across[-1]), (68, 1013, 34, 819))
        self.assertLessEqual({b - a for a, b in zip(down, down[1:])}, {59, 60})
        self.assertLessEqual({b - a for a, b in zip(across, across[1:])}, {49, 50})
        # Three each way in one go, far from each other.
        self.assertEqual(sorted(x for at, x, _y, wide, _high in first["lines"]
                                if at == 0 and wide == 1), [68, 422, 776])

    def test_later_it_takes_one_line_six_times_a_second_and_all_of_them_in_six(self):
        later = self.said["later"]
        self.assertEqual(later["seen"], 0)
        times = [at for at, *_line in later["lines"]]
        self.assertEqual(len(set(times)), len(times))       # no two at once
        self.assertEqual([sum(second <= at / 1000 < second + 1 for at in times)
                          for second in range(6)], [5, 6, 6, 6, 6, 6])
        self.assertEqual({tuple(line) for _at, *line in later["lines"]},
                         {tuple(line) for _at, *line in self.said["first"]["lines"]})
        # Down and across in turn, so two of them meet whatever goes from edge to edge.
        self.assertEqual({wide == 1 for _at, _x, _y, wide, _high in later["lines"][::2]}, {True})
        self.assertEqual({high == 1 for _at, _x, _y, _wide, high in later["lines"][1::2]}, {True})

    def test_nothing_is_looked_at_for_a_window_that_nobody_has_named(self):
        """As a rule nothing is on the list, and nobody pays for a look then."""
        self.assertEqual(self.said["unasked"], dict.fromkeys(
            ("for none", "for the one in front", "for one that has gone"),
            {"seen": 20, "lines": []}))
        # Two windows lie alike behind the browser, and the second one alone was named.
        self.assertEqual(self.said["other"], [True, True, False])
        # A program that asks for the first time has the same answer as one that is known.
        self.assertEqual(self.said["newcomer"], [True, False, True])
        self.assertEqual(self.said["stopped"], {"seen": 20, "lines": []})

    # For each change of the two windows: how many milliseconds pass until it is told, and how many
    # lines are looked at in that time. The question comes every 50 milliseconds.
    ANEW = [80, 34]

    def test_a_window_shows_at_once_when_the_one_in_front_begins_to_go(self):
        """What was seen of that one counts no longer, although it is still opaque. While GNOME
        minimizes it, its frame stays as it was."""
        leaves = self.said["leaves"]
        self.assertEqual(leaves, dict.fromkeys((
            "is minimized", "fades", "is drawn small and elsewhere", "gets an effect",
            "is made small", "stays on another workspace", "is closed", "goes behind",
            "the other is moved out", "the other grows out"), [0, 0]))
        self.assertEqual(self.said["returns"], dict.fromkeys(leaves, self.ANEW))

    def test_what_was_seen_holds_as_long_as_the_two_windows_lie_as_they_do(self):
        turns = self.said["turns"]
        self.assertEqual({what: took for what, took in turns.items() if "through" not in what}, {
            "at first": self.ANEW, "nothing": [0, 0], "a pause": [0, 1], "a longer one": [0, 1],
            "a second": self.ANEW, "its place": self.ANEW, "the one in front": self.ANEW,
            "the place of the one in front": self.ANEW, "the workspace": self.ANEW,
            "opaque again": [230, 35]})     # the line that was not, and then every one

    def test_a_window_that_becomes_see_through_where_it_stands_is_noticed_in_half_a_second(self):
        """Nothing else about it changes. So nobody is told that it hides the other one by a line
        that is older than that, however long a line takes."""
        self.assertEqual(self.said["turns"]["see-through"], [200, 1])
        # Nobody had looked for longer than half a second: the question waits for a line.
        self.assertEqual(self.said["turns"]["one in which it becomes see-through"], [0, 1])
        for slow, last in self.said["last"].items():
            with self.subTest(slow):
                hidden = [asked for asked in last if asked is not None]
                self.assertEqual(len(last), 8)
                self.assertGreaterEqual(len(hidden), 5)     # else there was nothing to notice
                self.assertLess(max(hidden), 500)
        # What goes from edge to edge takes two lines at the most, and any other place six seconds.
        parts = self.said["parts"]
        self.assertLess(max(parts["a stripe across it"], parts["a stripe down it"]), 500)
        self.assertLessEqual(parts["a place of its own"], 6000)

    def test_while_a_window_is_see_through_the_line_that_shows_it_is_looked_at_again(self):
        stays = self.said["stays"]
        self.assertEqual((stays["seen"], len(stays["lines"])), (60, 18))
        self.assertEqual(len({tuple(line) for _at, *line in stays["lines"]}), 1)

    def test_a_line_that_takes_longer_than_its_turn_leaves_the_next_ones_out(self):
        """Each took 400 milliseconds here. None waits for another, and none is made up for."""
        slow, quick = self.said["behind"]
        times = [at for at, *_line in slow["lines"]]
        self.assertEqual({b - a for a, b in zip(times, times[1:])}, {500})
        times = [at for at, *_line in quick["lines"]]
        self.assertEqual(len(set(times)), 12)
        self.assertGreaterEqual(min(b - a for a, b in zip(times, times[1:])), 150)

    def test_what_one_question_leaves_open_the_next_one_is_told(self):
        """A command asks for every window, and asks twice. The browser in front shows."""
        first, second = self.said["seven"]
        self.assertGreater(first, 1)
        self.assertEqual(second, 1)

    def test_the_looks_for_two_windows_never_come_in_the_same_picture_of_the_screen(self):
        shows, *looks = self.said["two"]
        self.assertEqual(shows, [True, False, False])
        for lines, goes in zip(looks, (12, 35)):
            times = sorted({at for at, *_line in lines})
            self.assertEqual(len(times), goes)
            self.assertGreaterEqual(min(b - a for a, b in zip(times, times[1:])), 16)

    def test_a_question_waits_for_half_a_second_at_the_most(self):
        """A look that takes longer goes on, and the next question has its answer."""
        self.assertEqual(self.said["late"], [True, 500])
        seen, after, seen_then, after_then, *two = self.said["slow"]
        self.assertEqual((seen, after, seen_then), (True, 500, False))
        self.assertLess(after_then, 700)
        self.assertEqual(two, [True, 500])      # also where two have to be looked at
        self.assertEqual(self.said["over"], 0)  # and it ends with the windows
        self.assertEqual(self.said["next"], [9])    # the next one waits until this one is known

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
        self.assertEqual((desk["apps"][0], desk["front"], desk["name"]), ("ding", False, ""))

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
