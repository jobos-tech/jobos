// Tells JobOS which windows are open, from the one in front to the one farthest back.
//
// JobOS asks on the session bus after each picture that it takes of the screen, and
// jobos/client/recorder/front_gnome.py reads the answer. Nothing here keeps a list: each answer is
// what the compositor knows at that moment. One thing alone is known for longer, whether a window
// in front is opaque (`Look`).

import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Meta from 'gi://Meta';
import Mtk from 'gi://Mtk';
import Shell from 'gi://Shell';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

const INTERFACE = `<node><interface name="tech.jobos.Windows1">
  <method name="List"><arg type="s" direction="out"/></method>
</interface></node>`;

// A look at a window in front (`Look`) goes along so many lines each way, in so many goes.
const LINES = 17, GOES = 6;
// In milliseconds: from one go to the next in a first look, so that no two of them come in the same
// picture of the screen, from one to the next after that, and until one without an answer failed.
const FRAME = 16, HOLDS = 1000, LATE = 500;
// So many pixels at each edge of a frame are left out. A scale such as 125 percent mixes them with
// what lies beside the window.
const EDGE = 2;

const now = () => GLib.get_monotonic_time() / 1000;
const after = (time, answer) => new Promise(done => GLib.timeout_add(GLib.PRIORITY_DEFAULT, time,
    () => {
        done(answer);
        return GLib.SOURCE_REMOVE;
    }));

// Whether some of a window is drawn where no other window covers it. The compositor knows that of
// each surface, also behind a window that is see-through. One that says nothing counts as seen.
function shows(actor) {
    const parts = actor.get_children();
    return actor.is_mapped() && (parts.some(shows) || actor.is_obscured === false ||
        actor.is_obscured === undefined && !parts.length);
}

// A place on the screen, as a rectangle of the compositor has it and as an actor is drawn there.
const box = ({x, y, width, height}) => [x, y, width, height];
const drawn = actor => [...actor.get_transformed_position(), ...actor.get_transformed_size()];
const alike = (one, other) => one.every((side, at) => Math.abs(side - other[at]) < 1);
const holds = ([x, y, width, height], [left, top, wide, high]) =>
    x <= left && y <= top && x + width >= left + wide && y + height >= top + high;

// The places of all surfaces of a window that show.
function showing(actor) {
    const parts = actor.get_children();
    return parts.length ? parts.flatMap(showing) : shows(actor) ? [drawn(actor)] : [];
}

// Whether a window is drawn whole and where it belongs. GNOME fades, scales and moves the picture
// of one that opens, goes or changes its size, and the frame of the window says nothing of that. An
// effect can do the same, so one that has an effect hides nothing for the compositor either.
function rests(actor) {
    const window = actor.meta_window;
    return actor.is_mapped() && !window.minimized && actor.get_paint_opacity() === 255 &&
        !actor.get_effects().length && alike(drawn(actor), box(window.get_buffer_rect()));
}

// Whether every pixel of a window is opaque along a line, which is a rectangle on the screen.
function isOpaqueAlong(actor, [x, y, width, height]) {
    const line = actor.paint_to_content(new Mtk.Rectangle({x, y, width, height})).get_texture();
    return new Promise((done, failed) => Shell.Screenshot.composite_to_stream(line, 0, 0,
        line.get_width(), line.get_height(), 1, null, 0, 0, 1,
        Gio.MemoryOutputStream.new_resizable(), (_none, result) => {
            try {
                // Four bytes for each pixel, the last of which says how opaque it is.
                const bytes = Shell.Screenshot.composite_to_stream_finish(result).get_pixels();
                let at = 3;
                while (bytes[at] === 255)
                    at += 4;
                done(bytes.length > 0 && at > bytes.length);
            } catch (error) {
                failed(error);
            }
        }));
}

// The lines over a frame along which one go looks: three each way, and other ones in the next go.
function linesOf([x, y, width, height], go) {
    const [wide, high] = [width - 2 * EDGE, height - 2 * EDGE];
    if (wide < 1 || high < 1)
        return [];
    const lines = [];
    for (let at = go % GOES; at < LINES; at += GOES) {
        const place = length => EDGE + Math.floor((length - 1) * at / (LINES - 1));
        lines.push([x + place(wide), y + EDGE, 1, high], [x + EDGE, y + place(high), wide, 1]);
    }
    return lines;
}

// Whether a window is opaque over a frame that lies wholly in its own. The compositor tells nobody
// where a window is see-through, so its picture is looked at. That holds the shell up. So one go
// takes a few lines, and no two goes come in the same picture of the screen, whichever windows they
// are for. Each line is painted by itself: a picture of the whole frame takes megabytes, which the
// shell keeps until it collects its garbage.
class Look {
    static turn = Promise.resolve();

    constructor(actor, frame) {
        this._actor = actor;
        this._frame = frame;
        this._goes = 0;
        this.isOpaque = null;       // until it has gone along every line once
        this.first = this._begin();
    }

    async _begin() {
        while (this._goes < GOES && this.isOpaque === null)
            await this.go();
        this.isOpaque ??= true;
    }

    // One line that is not opaque is enough. So is a go that fails or that gives no answer in time.
    async go() {
        this.at = now();
        const lines = linesOf(this._frame, this._goes++);
        const seen = Look.turn.then(() => Promise.race([after(LATE, []),
            Promise.all(lines.map(line => isOpaqueAlong(this._actor, line)))])).catch(() => []);
        Look.turn = seen.then(() => after(FRAME));
        const all = await seen;
        if (!all.length || !all.every(Boolean))
            this.isOpaque = false;
    }
}

function tell(actor) {
    const window = actor.meta_window;
    const app = Shell.WindowTracker.get_default().get_window_app(window);
    const surface = [Meta.WindowType.DESKTOP, Meta.WindowType.DOCK].includes(window.window_type);
    return {
        id: window.get_id(),
        // What the system calls the application. A menu or a dialog goes by its window's names too.
        apps: [window, window.find_root_ancestor()].flatMap(one => [
            one.get_wm_class(), one.get_wm_class_instance(), one.get_gtk_application_id(),
            one.get_sandboxed_app_id()]).concat(app?.get_id()),
        name: app?.get_name() ?? '',        // not every window has an application
        title: window.get_title(),
        box: box(window.get_frame_rect()),
        shows: shows(actor),
        // In the overview, with Alt+Tab and between two workspaces the desktop draws copies.
        copied: actor.has_mapped_clones(),
        front: window === global.display.focus_window && !surface,
    };
}

// For how many seconds nobody has touched a key or the mouse. Where the compositor does not say it,
// the answer has nothing of it, and has the windows all the same.
function idle() {
    try {
        return global.backend.get_core_idle_monitor().get_idletime() / 1000;
    } catch {
        return undefined;
    }
}

export default class JobOS extends Extension {
    enable() {
        this._programs = new Map();     // by its name on the bus, whether a program is JobOS
        this._looks = new Map();        // the look at a window in front, by how the two lie
        this._object = Gio.DBusExportedObject.wrapJSObject(INTERFACE, this);
        this._object.export(Gio.DBus.session, '/tech/jobos/Windows');
    }

    disable() {
        this._object.unexport();
        this._object = this._programs = this._looks = null;
    }

    ListAsync(_none, call) {
        const known = this._programs.get(call.get_sender());
        if (known !== undefined) {
            this._answer(call, known);
            return;
        }
        Gio.DBus.session.call('org.freedesktop.DBus', '/org/freedesktop/DBus',
            'org.freedesktop.DBus', 'GetConnectionUnixProcessID',
            new GLib.Variant('(s)', [call.get_sender()]), null, Gio.DBusCallFlags.NONE, -1, null,
            (bus, result) => {
                let isJobOS = false;
                try {
                    const [process] = bus.call_finish(result).deepUnpack();
                    isJobOS = this._isJobOS(process);
                    this._programs?.set(call.get_sender(), isJobOS);
                } catch {
                    // It has gone by now.
                }
                this._answer(call, isJobOS);
            });
    }

    // Whether a process is a program of JobOS, by the words with which it was started: a Python
    // with its module or its command. Another program of the same person can say so of itself. For
    // one in a sandbox of Flatpak a proxy speaks on the bus, whose words are its own, unless the
    // sandbox was given the whole bus.
    _isJobOS(process) {
        const [, line] = GLib.file_get_contents(`/proc/${process}/cmdline`);
        const [program, ...words] = new TextDecoder().decode(line).split('\0');
        const at = words.findIndex(word => !word.startsWith('-'));
        const named = words[at - 1] === '-m' ? /^jobos(\.|$)/ : /\/jobos$/;
        return /python[\d.]*$/.test(program) && named.test(words[at]);
    }

    // The windows that hide one of which something shows, if they are opaque, from the front, and
    // how each lies over it. The shadow that a window draws belongs to its surface and reaches
    // under the top bar and the dock. The compositor knows no window that covers it there, and
    // takes the whole window for one that shows. Its frame is without the shadow. So a single
    // window in front has to hold the frame, and each other surface of the window that shows.
    _hiding(actor, inFront) {
        try {
            const window = actor.meta_window, frame = box(window.get_frame_rect());
            const whole = box(window.get_buffer_rect());
            const parts = [frame, ...showing(actor).filter(part => !alike(part, whole))];
            const space = global.workspace_manager.get_active_workspace_index();
            return (rests(actor) ? inFront.filter(rests) : []).flatMap(one => {
                const place = box(one.meta_window.get_frame_rect());
                const how = [frame, one.meta_window.get_id(), place, space].join();
                return parts.every(part => holds(place, part)) ? [{how, actor: one, frame}] : [];
            });
        } catch {
            return [];      // what cannot be told hides nothing
        }
    }

    // Whether one of them is opaque. The next one is looked at where the one in front of it is not.
    // `answer` waits for a first look, for half a second at the most.
    async _isHidden(hiding, answer) {
        for (const {how, actor, frame} of hiding) {
            let look = this._looks.get(how);
            const age = now() - look?.at;
            if (!look || age >= (look.isOpaque ? HOLDS + LATE : HOLDS))
                this._looks.set(how, look = new Look(actor, frame));
            else if (look.isOpaque && age >= HOLDS)
                look.go();          // until it has its answer the last one holds
            if (look.isOpaque === null)
                await answer(look.first);
            if (look.isOpaque !== false)
                return look.isOpaque === true;
        }
        return false;
    }

    async _answer(call, isJobOS) {
        try {
            if (!isJobOS)
                throw new Error('this list is for JobOS alone');
            const actors = global.get_window_actors().reverse();
            const windows = actors.map(tell);
            // Where a copy of a window is on the screen, nobody asks whether it shows.
            const hiding = windows.map((one, at) => one.shows && !one.copied
                ? this._hiding(actors[at], actors.slice(0, at)) : []);
            // A look at two windows that no longer lie as they did is over.
            const lie = new Set(hiding.flat().map(one => one.how));
            for (const [how, look] of [...this._looks].filter(([one]) => !lie.has(one))) {
                look.isOpaque = false;
                this._looks.delete(how);
            }
            let late;       // JobOS waits for a second, for all windows together
            const answer = first => Promise.race([first, late ??= after(LATE)]);
            const hidden = await Promise.all(hiding.map(one => this._isHidden(one, answer)));
            windows.forEach((one, at) => { one.shows &&= !hidden[at]; });
            const told = JSON.stringify({windows, idle: idle()});
            call.return_value(new GLib.Variant('(s)', [told]));
        } catch (error) {
            call.return_dbus_error('tech.jobos.Error', error.message);
        }
    }
}
