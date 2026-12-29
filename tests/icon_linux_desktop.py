"""A made-up Linux desktop for the tests of `jobos.client.icon_linux`: the panel that shows icons,
and whoever shows notifications or knows how old the last key is.

`tests/icon_linux_case.py` runs this program with the Python of the distribution, which has `gi`,
on a bus of the tests' own. No real desktop hears of it, and nothing appears on a screen.

It takes one JSON object in each line of its standard input:

    {"own": NAME}                 it is the program NAME on the bus, one of INTERFACES
    {"leave": NAME}               and no longer
    {"answers": {WHAT: VALUE}}    what it answers from now on when a method or a property of that
                                  name is asked for: a list of the type and the value, or null for
                                  an error
    {"emit": [NAME, SIGNAL]}      it gives a signal
    {"ask": [NAME, PATH, INTERFACE, METHOD, TYPE, ARGUMENTS]}
                                  it asks another program. The arguments can be a text as well, in
                                  the form that GLib has for the values of a bus

and writes in the same form what it hears:

    {"owns": NAME}, {"left": NAME}
    {"called": [METHOD, ARGUMENTS]}
    {"signal": [SIGNAL, ARGUMENTS]}     from the icon or from its menu
    {"answer": [...]}, {"refused": "..."}
"""

import json
import os
import sys

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

INTERFACES = {
    "org.kde.StatusNotifierWatcher": ("/StatusNotifierWatcher", "", """
        <method name="RegisterStatusNotifierItem"><arg type="s" direction="in"/></method>
        <property name="IsStatusNotifierHostRegistered" type="b" access="read"/>"""),
    "org.freedesktop.Notifications": ("/org/freedesktop/Notifications", "", """
        <method name="Notify"><arg type="s" direction="in"/><arg type="u" direction="in"/>
        <arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="s" direction="in"/>
        <arg type="as" direction="in"/><arg type="a{sv}" direction="in"/>
        <arg type="i" direction="in"/><arg type="u" direction="out"/></method>"""),
    "org.gnome.Mutter.IdleMonitor": ("/org/gnome/Mutter/IdleMonitor/Core", "", """
        <method name="GetIdletime"><arg type="t" direction="out"/></method>"""),
    "org.freedesktop.systemd1": ("/org/freedesktop/systemd1", ".Manager", """
        <property name="Environment" type="as" access="read"/>"""),
    "org.freedesktop.login1": ("/org/freedesktop/login1/session/auto", ".Session", """
        <property name="IdleHint" type="b" access="read"/>
        <property name="IdleSinceHint" type="t" access="read"/>"""),
}
"""What this desktop can be on the bus. For each name the path of its object, what the interface has
behind the name, and what stands in the interface."""

HEARD = ("org.kde.StatusNotifierItem", "com.canonical.dbusmenu")
"""The interfaces of the face whose signals are heard."""

answers = {"RegisterStatusNotifierItem": ["()", []], "IsStatusNotifierHostRegistered": ["b", True],
           "Notify": ["(u)", [1]]}
owned = {}
loop = GLib.MainLoop()
bus = Gio.bus_get_sync(Gio.BusType.SESSION)


def say(**line):
    print(json.dumps(line, default=list), flush=True)


def called(_bus, _sender, _path, _interface, method, words, invocation):
    say(called=[method, words.unpack()])
    answer(invocation, answers.get(method))


def answer(invocation, known):
    if known is None:
        invocation.return_dbus_error("org.freedesktop.DBus.Error.Failed", "not on this desktop")
    else:
        invocation.return_value(GLib.Variant(known[0], known[1]))


def asked(_bus, _sender, _path, _interface, name):
    return GLib.Variant(*answers[name]) if answers.get(name) else None


def own(name):
    path, more, has = INTERFACES[name]
    text = f'<node><interface name="{name}{more}">{has}</interface></node>'
    known = Gio.DBusNodeInfo.new_for_xml(text).interfaces[0]
    number = bus.register_object(path, known, called, asked, None)
    owned[name] = number, Gio.bus_own_name_on_connection(
        bus, name, Gio.BusNameOwnerFlags.NONE, lambda *_: say(owns=name), None)


def leave(name):
    number, owner = owned.pop(name)
    Gio.bus_unown_name(owner)
    bus.unregister_object(number)
    bus.flush_sync(None)
    say(left=name)


def ask(service, path, interface, method, kind, arguments):
    def done(_bus, result):
        try:
            say(answer=bus.call_finish(result).unpack())
        except GLib.Error as error:
            say(refused=error.message)
    if isinstance(arguments, str):
        words = GLib.Variant.parse(GLib.VariantType.new(kind), arguments, None, None)
    else:
        words = GLib.Variant(kind, arguments) if kind else None
    bus.call(service, path, interface, method, words, None, Gio.DBusCallFlags.NO_AUTO_START,
             10000, None, done)


def emit(name, signal):
    path, more, _has = INTERFACES[name]
    bus.emit_signal(None, path, name + more, signal, None)


def told(line):
    for word, value in line.items():
        if word == "answers":
            answers.update(value)
        else:
            {"own": own, "leave": leave}.get(word, lambda _: None)(value)
            if word in ("ask", "emit"):
                {"ask": ask, "emit": emit}[word](*value)


def read(source, _condition, rest=bytearray()):
    data = os.read(source, 65536)
    if not data:
        loop.quit()
        return False
    rest += data
    while b"\n" in rest:
        line, _, left = bytes(rest).partition(b"\n")
        rest[:] = left
        told(json.loads(line))
    return True


for interface in HEARD:
    bus.signal_subscribe(None, interface, None, None, None, Gio.DBusSignalFlags.NONE,
                         lambda _bus, _sender, _path, _interface, signal, words:
                         say(signal=[signal, words.unpack()]))
GLib.io_add_watch(sys.stdin.fileno(), GLib.PRIORITY_DEFAULT, GLib.IO_IN | GLib.IO_HUP, read)
loop.run()
