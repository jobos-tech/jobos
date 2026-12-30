// Tells JobOS which windows are open, from the one in front to the one farthest back.
//
// JobOS asks on the session bus after each picture that it takes of the screen, and
// jobos/client/recorder/front_gnome.py reads the answer. Nothing here keeps a list: each answer is
// what the compositor knows at that moment.

import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Meta from 'gi://Meta';
import Shell from 'gi://Shell';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

const INTERFACE = `<node><interface name="tech.jobos.Windows1">
  <method name="List"><arg type="s" direction="out"/></method>
</interface></node>`;

// Whether some of a window is drawn where no other window covers it. The compositor knows that of
// each surface, also behind a window that is see-through. One that says nothing counts as seen.
function shows(actor) {
    const parts = actor.get_children();
    return actor.is_mapped() && (parts.some(shows) || actor.is_obscured === false ||
        actor.is_obscured === undefined && !parts.length);
}

function tell(actor) {
    const window = actor.meta_window;
    const app = Shell.WindowTracker.get_default().get_window_app(window);
    const {x, y, width, height} = window.get_frame_rect();
    const surface = [Meta.WindowType.DESKTOP, Meta.WindowType.DOCK].includes(window.window_type);
    return {
        id: window.get_id(),
        // What the system calls the application. A menu or a dialog goes by its window's names too.
        apps: [window, window.find_root_ancestor()].flatMap(one => [
            one.get_wm_class(), one.get_wm_class_instance(), one.get_gtk_application_id(),
            one.get_sandboxed_app_id()]).concat(app?.get_id()),
        name: app?.get_name() ?? '',        // not every window has an application
        title: window.get_title(),
        box: [x, y, width, height],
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
        this._object = Gio.DBusExportedObject.wrapJSObject(INTERFACE, this);
        this._object.export(Gio.DBus.session, '/tech/jobos/Windows');
    }

    disable() {
        this._object.unexport();
        this._object = this._programs = null;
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

    _answer(call, isJobOS) {
        try {
            if (!isJobOS)
                throw new Error('this list is for JobOS alone');
            const windows = global.get_window_actors().reverse().map(tell);
            const told = JSON.stringify({windows, idle: idle()});
            call.return_value(new GLib.Variant('(s)', [told]));
        } catch (error) {
            call.return_dbus_error('tech.jobos.Error', error.message);
        }
    }
}
