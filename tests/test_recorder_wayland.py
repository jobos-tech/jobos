"""Why a Wayland desktop ended the share of the screen, and what the recorder makes of it.

A desktop ends a share when its person says so at the sharing sign, and also by itself: when
the screen goes dark, and when the arrangement of the screens changes. The holder of the share
gathers what the desktop says about that moment, and the supervisor decides from it whether the
person has stopped the recording.

The holder runs here against a made-up desktop (`World`) with a clock of its own. For the
supervisor's side logind is a script that answers from files, and the holder a process that is
only pretended, as in `tests/test_recorder_linux.py`. Nothing here looks at this computer's
screen or reaches a bus.
"""

import heapq
import io
import itertools
import json
import os
import signal
import subprocess
import tempfile
import time
import types
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from jobos import files
from jobos.client import recorder
from jobos.client.recorder import linux
from tests import test_recorder_linux as stand_ins

T0 = 5000.0
"""What the clock of a made-up desktop shows when its holder starts."""

DISPLAY_CONFIG = "org.gnome.Mutter.DisplayConfig", "/org/gnome/Mutter/DisplayConfig"
GNOME = "org.gnome.ScreenSaver", "/org/gnome/ScreenSaver"
FREEDESKTOP = "org.freedesktop.ScreenSaver", "/org/freedesktop/ScreenSaver"
KDE = "org.freedesktop.ScreenSaver", "/ScreenSaver"

SAVERS = {service: (service[0], "GetActive", ()) for service in (GNOME, FREEDESKTOP, KDE)}
QUESTIONS = {DISPLAY_CONFIG: ("org.freedesktop.DBus.Properties", "Get",
                              (DISPLAY_CONFIG[0], "PowerSaveMode")), **SAVERS}
"""How each service that knows of a dark screen is asked: the interface, the method and its
arguments. A question in any other form gets an error."""

MUTE = object()
"""What a service says that is on the bus and does not answer."""


class Killed(BaseException):
    """A signal reached a holder that did not listen for it: the system ends the process at
    once, and the holder gets no chance to say or to clear up anything."""


class Message:
    """A call to a service, as the binding's `lowlevel` has it."""

    def __init__(self, service, path, interface, method):
        self.to = service, path
        self.interface, self.method = interface, method
        self.arguments = ()
        self.starts_the_service = True      # what the bus does unless it is told not to

    def set_auto_start(self, start):
        self.starts_the_service = start

    def append(self, *arguments):
        self.arguments += arguments


class Loop:
    """A main loop of the made-up desktop. As with GLib's, quitting it has an effect only while
    it runs: the next run begins as if nothing had happened."""

    def __init__(self, world):
        self.world, self.running = world, False

    def run(self):
        self.running = True
        while self.running:
            self.world.happen()

    def quit(self):
        self.running = False


class World:
    """The desktop of a holder: the session bus with the portal on it, and GLib's main context.

    One object stands for the bindings `dbus` and `GLib`. Its clock moves only while the loop
    runs, from one thing that happens to the next, so that a test waits for nothing and every
    moment is exact.
    """

    DBusException = type("DBusException", (Exception,), {})
    ObjectPath, UInt32 = str, int
    PRIORITY_DEFAULT, IO_IN = 0, 1
    lowlevel = types.SimpleNamespace(MethodCallMessage=Message)

    def __init__(self):
        self.now = T0
        self.numbers = itertools.count(1)
        self.coming = []        # what is still to happen: (moment, number, what, arguments)
        # The holder's sources for a signal of the system and for its socket: number -> (what
        # for, whom).
        self.listening = {}
        self.receivers = {}     # who listens on the bus: number -> (what for, whom)
        self.says = {}          # what a service answers: a value, or a function of the seconds
        self.asked = []         # every question to one of them: (seconds, message, patience)
        self.opened = []        # the seconds at which a share was opened

    # -- GLib

    def later(self, seconds, what, *arguments):
        number = next(self.numbers)
        heapq.heappush(self.coming, (self.now + seconds, number, what, arguments))
        return number

    def at(self, seconds, what, *arguments):
        """Something that happens that many seconds after the holder's start."""
        self.later(T0 + seconds - self.now, what, *arguments)

    @property
    def seconds(self):
        return round(self.now - T0, 6)

    def MainLoop(self):
        return Loop(self)

    def happen(self):
        """The next thing that is to happen does, at its moment."""
        if not self.coming:
            raise AssertionError("the holder waits, and nothing will ever happen")
        moment, _, what, arguments = heapq.heappop(self.coming)
        self.now = max(self.now, moment)
        if what(*arguments) is True:
            raise AssertionError("no timer of the holder is meant to go off again")

    def timeout_add(self, milliseconds, what, *arguments):
        return self.later(milliseconds / 1000, what, *arguments)

    def io_add_watch(self, _socket, _priority, _condition, whom):
        number = next(self.numbers)
        self.listening[number] = "feeder", whom
        return number

    def unix_signal_add(self, _priority, which, whom):
        number = next(self.numbers)
        self.listening[number] = which, whom
        return number

    def source_remove(self, number):
        waiting = [entry for entry in self.coming if entry[1] != number]
        if len(waiting) == len(self.coming) and number not in self.listening:
            raise AssertionError("GLib warns about a source that is not there")
        self.listening.pop(number, None)
        self.coming = waiting
        heapq.heapify(self.coming)

    def signal(self, which):
        """The holder is sent a signal, in the middle of its loop."""
        whom = [handler for number, handler in self.listening.values() if number == which]
        if not whom:
            raise Killed(which)
        whom[-1]()

    # -- the bus

    def SessionBus(self):
        return self

    def get_unique_name(self):
        return ":1.23"

    def get_object(self, _service, path, introspect=True):
        return path

    def Interface(self, path, name):
        return Portal(self, path)

    @staticmethod
    def Dictionary(values, signature=None):
        return dict(values)

    def add_signal_receiver(self, whom, signal_name, dbus_interface, bus_name, path):
        number = next(self.numbers)
        self.receivers[number] = (bus_name, path, dbus_interface, signal_name), whom
        return types.SimpleNamespace(remove=lambda: self.receivers.pop(number, None))

    def emit(self, service, path, interface, name, *arguments):
        """A signal on the bus. Whoever listens for exactly this one hears it."""
        for what, whom in list(self.receivers.values()):
            if what == (service, path, interface, name):
                whom(*arguments)

    def send_message_with_reply(self, message, whom, timeout_s=-1, require_main_loop=False):
        self.asked.append((self.seconds, message, timeout_s))
        said = self.says.get(message.to)
        said = said(self.seconds) if callable(said) else said
        if said is MUTE:
            self.later(timeout_s, whom, Reply("Did not receive a reply."))
        elif said is None or (message.interface, message.method,
                              message.arguments) != QUESTIONS[message.to]:
            self.later(0, whom, Reply("The name was not provided by any service."))
        else:
            self.later(0, whom, Reply(*said if isinstance(said, tuple) else (said,)))

    # -- what happens on the desktop

    def feeder_comes(self):
        """A feeder connects to the holder's socket. While nobody looks at it, the connection
        waits there."""
        for what, whom in list(self.listening.values()):
            if what == "feeder":
                whom()

    def close_share(self):
        """The desktop ends the share that is open."""
        self.emit(linux.BUS, "/session", linux.SESSION, "Closed", {})

    def change_displays(self):
        self.emit(*DISPLAY_CONFIG, DISPLAY_CONFIG[0], "MonitorsChanged")


class Reply:
    """An answer on the bus. That of an error carries a text."""

    def __init__(self, *arguments):
        self.arguments = arguments

    def get_args_list(self):
        return list(self.arguments)


class Portal:
    """The portal, which opens every share that it is asked for within three hundredths of a
    second."""

    def __init__(self, world, path):
        self.world, self.path = world, path

    def _respond(self, options, **results):
        path = f"{linux.DESKTOP}/request/1_23/{options['handle_token']}"
        self.world.later(0.01, self.world.emit, linux.BUS, path, linux.REQUEST, "Response",
                         0, results)

    def CreateSession(self, options, reply_handler, error_handler):
        self._respond(options, session_handle="/session")

    def SelectSources(self, _session, options, reply_handler, error_handler):
        self._respond(options)

    def Start(self, _session, _parent, options, reply_handler, error_handler):
        self.world.opened.append(round(self.world.seconds + 0.01, 6))
        self._respond(options, streams=[(46, {})], restore_token="next")

    def Close(self, timeout=None):
        pass


class Said(io.TextIOBase):
    """What a holder writes to its standard output, with the second of each line."""

    def __init__(self, world):
        self.world, self.text, self.lines = world, "", []

    def write(self, text):
        self.text += text
        while "\n" in self.text:
            line, self.text = self.text.split("\n", 1)
            self.lines.append((self.world.seconds, json.loads(line)))
        return len(text)


@stand_ins.linux_only
class Holding(unittest.TestCase):
    """A holder and the made-up desktop that it runs on."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.token = Path(directory.name) / "portal-token"
        self.token.write_text("saved")
        self.world = World()
        self.server = mock.Mock()       # the holder's listening socket

    def hold(self, interactive=True):
        """The holder until it ends by itself: what it wrote, as `[(seconds, answer), ...]`. By
        then it listens to nothing any more, on the bus or from the system."""
        said = Said(self.world)
        with mock.patch.object(time, "monotonic", lambda: self.world.now), redirect_stdout(said):
            linux.hold(linux.Portal(self.world, self.world), self.server, self.token,
                       interactive)
        self.assertEqual((self.world.receivers, self.world.listening), ({}, {}))
        return said.lines


class WhyAShareEnded(Holding):
    """What the holder says of a share that the desktop has ended, ten seconds after its start
    in every test."""

    def why(self, seconds=11.0):
        """The reason in the one line about the end, which has to be written at `seconds`: a
        second after the share ended, unless a witness kept the holder waiting."""
        self.world.at(10, self.world.close_share)
        opened, ended = self.hold()
        self.assertEqual(opened[1], {"consent": "granted"})
        self.assertEqual(ended[0], seconds)
        self.assertEqual(list(ended[1]), ["closed", "why"])
        self.assertIs(ended[1]["closed"], True)
        return ended[1]["why"]

    def test_a_share_that_nothing_on_the_desktop_explains_ended_without_a_reason(self):
        """As when the person ends it at the sharing sign: the screens are on, no screen saver
        is up, and their arrangement is what it was."""
        self.world.says = {DISPLAY_CONFIG: 0, GNOME: False, FREEDESKTOP: False, KDE: False}
        self.assertEqual(self.why(), "")

    def test_each_witness_of_a_dark_screen_is_enough_at_the_end_or_a_second_later(self):
        for service in QUESTIONS:
            dark = 3 if service is DISPLAY_CONFIG else True
            for when, says in (("at the end", lambda now, dark=dark: dark if now < 10.5 else 0),
                               ("a second later",
                                lambda now, dark=dark: dark if now > 10.5 else 0)):
                with self.subTest(service=service, when=when):
                    self.setUp()
                    self.world.says = {service: says}
                    self.assertEqual(self.why(), "dark")

    def test_the_witnesses_are_asked_twice_and_nothing_is_started_for_the_question(self):
        """The bus starts a service that is asked and does not run, unless the question says
        not to. A screen saver that begins to run because of it would be one that the person
        never wanted."""
        self.why()
        self.assertEqual([seconds for seconds, _, _ in self.world.asked], [10.0] * 4 + [11.0] * 4)
        for _, message, patience in self.world.asked:
            self.assertIs(message.starts_the_service, False)
            self.assertEqual(patience, 1)
        for round_ in (self.world.asked[:4], self.world.asked[4:]):
            self.assertEqual({message.to for _, message, _ in round_}, set(QUESTIONS))

    def test_screens_that_are_on_or_cannot_save_power_are_not_dark(self):
        for mode, why in ((-1, ""), (0, ""), (1, "dark"), (2, "dark"), (3, "dark")):
            with self.subTest(mode):
                self.setUp()
                self.world.says = {DISPLAY_CONFIG: mode}
                self.assertEqual(self.why(), why)

    def test_an_answer_that_is_no_number_and_no_truth_is_none(self):
        """The text of an error for one, or a method that gives nothing back."""
        for said in ("yes", (), ([1],)):
            with self.subTest(said):
                self.setUp()
                self.world.says = {GNOME: said}
                self.assertEqual(self.why(), "")

    def test_a_witness_that_does_not_answer_costs_its_second_and_is_not_dark(self):
        self.world.says = {GNOME: MUTE}
        self.assertEqual(self.why(seconds=12.0), "")

    def test_a_witness_that_does_not_answer_keeps_no_other_from_being_heard(self):
        self.world.says = {DISPLAY_CONFIG: MUTE, KDE: True}
        self.assertEqual(self.why(seconds=12.0), "dark")

    def test_a_change_of_the_displays_explains_an_end_soon_after_it(self):
        self.assertEqual(linux.DISPLAYS_SECONDS, 2)
        for changed, why in ((7.999, ""), (8.0, "displays"), (10.0, "displays")):
            with self.subTest(changed):
                self.setUp()
                self.world.at(changed, self.world.change_displays)
                self.assertEqual(self.why(), why)

    def test_a_change_of_the_displays_explains_an_end_up_to_a_second_before_it(self):
        """The desktop tells of the two in either order."""
        for changed, why in ((10.003, "displays"), (11.0, "displays")):
            with self.subTest(changed):
                self.setUp()
                self.world.at(10, self.world.close_share)
                self.world.at(changed, self.world.change_displays)
                self.assertEqual(self.hold()[-1], (11.0, {"closed": True, "why": why}))

    def test_a_later_change_of_the_displays_does_not_explain_the_end(self):
        """The holder still waits then, for a witness that does not answer."""
        self.world.says = {GNOME: MUTE}
        self.world.at(11.001, self.world.change_displays)
        self.assertEqual(self.why(seconds=12.0), "")

    def test_a_change_in_time_counts_although_another_one_follows(self):
        self.world.says = {GNOME: MUTE}
        self.world.at(9.9, self.world.change_displays)
        self.world.at(11.5, self.world.change_displays)
        self.assertEqual(self.why(seconds=12.0), "displays")

    def test_a_change_from_before_the_share_was_opened_says_nothing_about_its_end(self):
        """The share is opened again half a second before its end, and the displays changed
        while the one before it was still open."""
        self.world.at(9.4, self.world.change_displays)
        self.world.at(9.5, self.world.signal, signal.SIGHUP)
        self.world.at(10, self.world.close_share)
        said = self.hold()
        self.assertEqual(self.world.opened, [0.03, 9.53])
        self.assertEqual(said[-1], (11.0, {"closed": True, "why": ""}))

    def test_a_dark_screen_is_the_reason_that_is_told_where_the_displays_changed_too(self):
        self.world.says = {DISPLAY_CONFIG: 3}
        self.world.at(9.9, self.world.change_displays)
        self.assertEqual(self.why(), "dark")

    def test_a_request_for_a_new_share_does_not_keep_the_holder_from_saying_why(self):
        """The feeder of a share that ended can ask for a new one before the holder has said
        that it ended. There is no share to replace any more, and the supervisor waits for the
        reason."""
        self.world.says = {GNOME: True}
        self.world.at(10.2, self.world.signal, signal.SIGHUP)
        self.assertEqual(self.why(), "dark")
        self.assertEqual(self.world.opened, [0.03])

    def test_a_feeder_that_comes_after_the_end_is_not_connected_to_nothing(self):
        """The supervisor can start one in this second, because the old one has ended with the
        stream. A refusal would send the supervisor back for a new share and leave a fault in
        its status; left alone, the feeder is ended with the share."""
        self.world.at(10.5, self.world.feeder_comes)
        self.assertEqual(self.why(), "")
        self.server.accept.assert_not_called()

    def test_a_holder_that_is_told_to_stop_does_so_without_looking_for_a_reason(self):
        self.world.at(10, self.world.close_share)
        self.world.at(10.2, self.world.signal, signal.SIGTERM)
        self.assertEqual([answer for _, answer in self.hold()], [{"consent": "granted"}])
        self.assertEqual(self.world.seconds, 10.2)


@stand_ins.linux_only
class Passes(stand_ins.Desktop):
    """A Wayland login, and the capture module through the passes of a supervisor."""

    def setUp(self):
        super().setUp()
        # As logind does: only what was asked for is told, and every question is noted. A file
        # `sessions-then` holds the logins that it lists from the question after the next on.
        self.program("loginctl", """
            echo "$*" >> asked
            case "$1" in
                list-sessions) cat sessions; [ ! -e sessions-then ] || mv sessions-then sessions ;;
                show-session)
                    file="session-$2"; shift 2
                    while [ "$1" = -p ]; do grep "^$2=" "$file"; shift 2; done; true ;;
                *) exit 1 ;;
            esac""")
        self.cfg = stand_ins.settings(self.root)
        Path(self.cfg["root"]).mkdir()
        self.holders = []
        popen, hold = subprocess.Popen, recorder.helper("linux", "hold", python=self.cfg["python"])

        def launch(command, **options):
            if list(command[:len(hold)]) != hold:
                return popen(command, **options)
            holder = stand_ins.HolderProcess(command, **options)
            self.addCleanup(holder.says.close)
            self.holders.append(holder)
            return holder

        self.enterContext(mock.patch.object(subprocess, "Popen", launch))
        self.capture, self.writers = stand_ins.recorder_of(self.cfg)
        self.addCleanup(self.capture.close)
        Path(self.cfg["bound_path"]).touch()
        self.wayland()
        self.capture.token.write_text("saved")

    def tick(self):
        """One pass of a supervisor. Returns the state of capture that it wrote."""
        display = self.capture.signal(None)
        for writer in self.writers:
            writer.tick(bool(display))
        self.capture.write_status(self.capture.report([]))
        return files.read_json(self.capture.status)

    def recording(self):
        """A recorder whose share was opened from the saved permission."""
        self.tick()
        self.capture.holder.say(consent="granted")
        self.assertEqual(self.tick()["gate"], "recording")

    def ended(self, **line):
        """The share ends, and the holder says so with `line`. Returns the state of capture in
        the pass that decides whose doing it was, three seconds later."""
        self.recording()
        self.capture.holder.say(**line)
        self.assertEqual(self.tick()["gate"], "share_ended")
        self.assertFalse(self.capture.pause.exists())
        self.capture.closed_at = time.monotonic() - 1
        return self.tick()


class WhoseDoingItWas(Passes):
    """The supervisor's judgment of a share that ended: only the person's own stop pauses the
    recording."""

    def assertPaused(self, status):
        self.assertEqual(status["gate"], "paused")
        self.assertTrue(self.capture.pause.exists())
        self.assertEqual(len(self.holders), 1)

    def assertOpensAgain(self):
        """No pause was written, and a new holder opens the share from the saved permission."""
        self.assertFalse(self.capture.pause.exists())
        self.assertEqual(len(self.holders), 2)
        self.assertEqual(self.capture.holder.args[-1], "restore")
        self.capture.holder.say(consent="granted")
        self.assertEqual(self.tick()["gate"], "recording")

    def test_an_end_that_nothing_explains_is_the_persons_stop(self):
        self.assertPaused(self.ended(closed=True, why=""))

    def test_the_line_of_an_older_holder_names_no_reason_and_is_read_as_one_without(self):
        self.assertPaused(self.ended(closed=True))

    def test_an_end_that_the_desktop_explains_pauses_nothing(self):
        for why in ("dark", "displays"):
            with self.subTest(why):
                self.capture.close()
                self.holders.clear()
                self.ended(closed=True, why=why)
                self.assertOpensAgain()

    def test_a_session_that_logind_calls_idle_was_not_stopped_by_its_person(self):
        """Somebody who stops a share has just used the pointer."""
        self.recording()
        self.wayland(IdleHint="yes")
        self.ended(closed=True, why="")
        self.assertOpensAgain()
        self.capture.close()
        self.holders.clear()
        self.wayland(IdleHint="no")
        self.assertPaused(self.ended(closed=True, why=""))

    def test_a_lock_pauses_nothing_whatever_the_holder_said(self):
        self.recording()
        self.wayland(LockedHint="yes")
        self.capture.holder.say(closed=True, why="")
        self.assertEqual(self.tick()["gate"], "locked")
        self.capture.closed_at = time.monotonic() - 1
        self.assertEqual(self.tick()["gate"], "locked")
        self.assertFalse(self.capture.pause.exists())

    def test_a_login_that_ends_in_that_very_pass_is_not_paused(self):
        """Every desktop ends its shares at a logout. logind is asked twice in the pass that
        judges, and here the login is gone at the second time."""
        self.recording()
        self.capture.holder.say(closed=True, why="")
        self.tick()
        self.fact("sessions-then", "")
        self.capture.closed_at = time.monotonic() - 1
        self.tick()
        self.assertFalse((self.facts / "sessions-then").exists())
        self.assertFalse(self.capture.pause.exists())

    def test_a_reason_does_not_outlast_the_end_that_it_explains(self):
        self.ended(closed=True, why="displays")
        self.assertOpensAgain()
        self.holders.clear()
        self.capture.close()
        self.assertPaused(self.ended(closed=True, why=""))

    def test_an_end_while_the_share_is_opened_again_is_judged_by_its_reason_as_well(self):
        for why, paused in (("dark", False), ("", True)):
            with self.subTest(why):
                self.capture.close()
                self.writers[0].next_start_at = 0
                self.recording()
                self.writers[0].feeder.returncode = linux.NEW_FILE
                self.tick()
                self.assertEqual(self.capture.holder.signals, [signal.SIGHUP])
                self.capture.holder.say(closed=True, why=why)
                self.assertEqual(self.tick()["gate"], "share_ended")
                self.capture.closed_at = time.monotonic() - 1
                self.tick()
                self.assertIs(self.capture.pause.exists(), paused)

    def test_logind_is_asked_about_the_idleness_in_the_question_about_the_lock(self):
        self.recording()
        asked = self.facts / "asked"
        asked.unlink()
        self.tick()
        # The question about the login's state, once in a pass without a judgment.
        usual = asked.read_text().splitlines()
        self.assertEqual(len(usual), 2)
        self.assertIn("-p LockedHint", usual[1])
        self.assertIn("-p IdleHint", usual[1])
        self.capture.close()
        self.ended(closed=True, why="")
        asked.unlink()
        self.capture.closed_at = time.monotonic() - 1
        self.tick()
        self.assertEqual(asked.read_text().splitlines(), usual * 2)


class Logins(Passes):
    def test_the_session_is_told_as_before_and_its_idleness_by_a_function_of_its_own(self):
        for idle in ("yes", "no"):
            self.wayland(IdleHint=idle)
            self.assertEqual(linux.local_session(), ("5", "wayland", False))
            self.assertEqual(linux.session_and_idleness(), ("5", "wayland", False, idle == "yes"))
        # A login that is not in front counts as locked, and may be idle as well.
        self.wayland(Active="no", IdleHint="yes")
        self.assertEqual(linux.session_and_idleness(), ("5", "wayland", True, True))
        self.fact("sessions", "")
        self.fact("environment", "")
        self.assertEqual(linux.session_and_idleness(), ("", "none", False, False))


if __name__ == "__main__":
    unittest.main()
