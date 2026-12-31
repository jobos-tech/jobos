"""Why a Wayland desktop ended the share of the screen, and what the recorder makes of it.

A desktop ends a share when its person says so at the sharing sign, and also by itself: when
the screen goes dark, and when the arrangement of the screens changes. The holder of the share
gathers what the desktop says about that moment, and the supervisor decides from it whether the
person has stopped the recording. While the screen is dark the holder asks for no new share.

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
import select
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
from jobos.client import describe, recorder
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

MUTE, LOST = object(), object()
"""What a service says that is on the bus and does not answer, and what is heard of one whose
question the bus never gives up either."""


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
        self.requested = []     # the seconds of every call to the portal
        self.closed = []        # what the holder has closed: a session, or a request
        self.nights = []        # when the screen is dark: pairs of seconds, (from, until)
        # How the portal refuses a share in the dark, by the exception that the holder makes of
        # it. GNOME's never answers.
        self.refusal = TimeoutError
        self.takes = {}         # how many seconds the portal takes for an answer: call -> seconds
        self.refused = ()       # the tokens that it refuses as invalid
        self.dialog = {}        # the options of the last request to `Start`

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
        # No test lasts longer. A holder that goes on for ever would fill the memory first.
        if self.seconds > 1000:
            raise AssertionError("the holder does not come to an end")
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

    def name_has_owner(self, _service):
        return True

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

    def call_blocking(self, *_question, timeout):
        """GNOME's display configuration: one screen, which stays in its place."""
        return 1, [], [(0, 0, 1.0, 0, True, [("eDP-1", "maker", "laptop", "0x01")], {})], {}

    def send_message_with_reply(self, message, whom, timeout_s=-1, require_main_loop=False):
        self.asked.append((self.seconds, message, timeout_s))
        said = self.says.get(message.to)
        said = said(self.seconds) if callable(said) else said
        if said is LOST:
            pass
        elif said is MUTE:
            self.later(timeout_s, whom, Reply("Did not receive a reply."))
        elif said is None or (message.interface, message.method,
                              message.arguments) != QUESTIONS[message.to]:
            self.later(0, whom, Reply("The name was not provided by any service."))
        else:
            self.later(0, whom, Reply(*said if isinstance(said, tuple) else (said,)))

    # -- what happens on the desktop

    @property
    def dark(self):
        return any(begin <= self.seconds < end for begin, end in self.nights)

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
    """The portal. It opens a share within three hundredths of a second, and refuses one while
    the screen is dark. As GNOME's does, it refuses at the last of the three calls."""

    def __init__(self, world, path):
        self.world, self.path = world, path

    def _respond(self, call, options, code=0, **results):
        path = f"{linux.DESKTOP}/request/1_23/{options['handle_token']}"
        self.world.later(self.world.takes.get(call, 0.01), self.world.emit, linux.BUS, path,
                         linux.REQUEST, "Response", code, results)

    def CreateSession(self, options, reply_handler, error_handler, timeout):
        self.world.requested.append(self.world.seconds)
        self._respond("CreateSession", options, session_handle="/session")

    def SelectSources(self, _session, options, reply_handler, error_handler, timeout):
        self.world.requested.append(self.world.seconds)
        if options.get("restore_token") in self.world.refused:
            self.world.later(0.01, error_handler, World.DBusException(
                "org.freedesktop.portal.Error.InvalidArgument: Restore token is not a valid UUID"))
        else:
            self._respond("SelectSources", options)

    def Start(self, _session, _parent, options, reply_handler, error_handler, timeout):
        self.world.requested.append(self.world.seconds)
        self.world.dialog = options
        if not self.world.dark:
            self.world.opened.append(round(self.world.seconds + 0.01, 6))
            self._respond("Start", options, streams=[(46, {})], restore_token="next")
        elif self.world.refusal is linux.Declined:
            self._respond("Start", options, code=1)
        elif self.world.refusal is World.DBusException:
            self.world.later(0.01, error_handler,
                             World.DBusException("Session creation inhibited"))

    def Close(self, timeout=None):
        self.world.closed.append(self.path)


class Said(io.TextIOBase):
    """What a holder writes to its standard output, with the second of each line. At which seconds
    it said that the desktop is given the saved token is in `given` alone, and in `ended` alone at
    which second the share ended of which it tells."""

    def __init__(self, world):
        self.world, self.text, self.lines, self.given = world, "", [], []
        self.ended = []

    def write(self, text):
        self.text += text
        while "\n" in self.text:
            line, self.text = self.text.split("\n", 1)
            answer = json.loads(line)
            if answer == stand_ins.GIVEN:
                self.given.append(self.world.seconds)
                continue
            if "closed" in answer:
                self.ended.append(answer.pop("at"))
            self.lines.append((self.world.seconds, answer))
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
        then it listens to nothing any more but an interrupt."""
        said = Said(self.world)
        self.said, self.given, self.ended = said.lines, said.given, said.ended
        with mock.patch.object(time, "monotonic", lambda: self.world.now), \
                mock.patch.object(time, "time", lambda: self.world.seconds), \
                redirect_stdout(said):
            linux.hold(linux.Portal(self.world, self.world), self.server, self.token,
                       interactive)
        self.assertEqual(self.world.receivers, {})
        self.assertEqual([what for what, _ in self.world.listening.values()], [signal.SIGINT])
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

    def test_it_says_when_the_share_ended_and_not_when_it_knew_why(self):
        """The person can have resumed the recording meanwhile."""
        for says, seconds in (({}, 11.0), ({GNOME: MUTE}, 12.0)):
            with self.subTest(seconds):
                self.setUp()
                self.world.says = says
                self.why(seconds)
                self.assertEqual(self.ended, [10.0])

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

    def test_a_request_to_stop_does_not_keep_the_holder_from_saying_why(self):
        """The supervisor ends its holder for a pause. The person, or the desktop, can have ended
        the share a moment before that, and nobody else would tell the supervisor."""
        for says, why in ((False, ""), (True, "dark")):
            with self.subTest(why):
                self.setUp()
                self.world.says = {GNOME: says}
                self.world.at(10.2, self.world.signal, signal.SIGTERM)
                self.assertEqual(self.why(), why)
                self.assertEqual(self.world.opened, [0.03])

    def assertStopsWithoutAWord(self, seconds):
        """The holder ends at that second and has said no more than that its share was open."""
        self.assertEqual([answer for _, answer in self.hold()], [{"consent": "granted"}])
        self.assertEqual(self.world.seconds, seconds)

    def test_a_holder_whose_share_is_open_stops_at_once_and_without_a_word(self):
        self.world.at(10.2, self.world.signal, signal.SIGTERM)
        self.assertStopsWithoutAWord(10.2)
        self.assertEqual(self.world.asked, [])

    def test_of_an_end_and_a_stop_in_one_pass_of_the_loop_the_first_one_counts(self):
        """GLib serves every source that has something to say in a pass, also after the loop was
        told to quit. A share that ends once the holder was told to stop was ended by whoever told
        it to, and the supervisor is not to take that for the person."""
        def both(first, second):
            first()
            second()

        def stop():
            self.world.signal(signal.SIGTERM)

        self.world.at(10, both, stop, self.world.close_share)
        self.assertStopsWithoutAWord(10)
        self.assertEqual(self.world.asked, [])
        self.setUp()
        self.world.at(10, both, self.world.close_share, stop)
        self.assertEqual(self.hold()[1:], [(11.0, {"closed": True, "why": ""})])

    def test_an_end_that_comes_with_a_request_for_a_new_share_is_told(self):
        """The request ends no share before the pass is over, so this end is the desktop's. The loop
        is at its end by then, and nobody can be asked for a reason."""
        def both():
            self.world.signal(signal.SIGHUP)
            self.world.close_share()

        self.world.at(10, both)
        self.assertEqual(self.hold()[1:], [(10.0, {"closed": True, "why": ""})])
        self.assertEqual(self.world.opened, [0.03])

    def test_a_holder_that_is_told_to_stop_looks_for_a_reason_for_two_seconds_at_most(self):
        """A witness that does not answer costs a second. What it takes beyond that is not waited
        for: the supervisor would kill the holder a second later."""
        self.world.says = {GNOME: MUTE}
        self.world.at(10.2, self.world.signal, signal.SIGTERM)
        self.assertEqual(self.why(seconds=12.0), "")
        for stopped in (10.0, 10.2, 11.7):
            with self.subTest(stopped):
                self.setUp()
                self.world.says = {GNOME: LOST}
                self.world.at(10, self.world.close_share)
                self.world.at(stopped, self.world.signal, signal.SIGTERM)
                self.assertStopsWithoutAWord(stopped + 2)


class BehindALock(Holding):
    """A desktop that lets a share go on behind its lock and tells of that on the session bus, as
    KDE Plasma does: right before it, and once the lock is there."""

    GRANTED, LOCKED = {"consent": "granted"}, {"closed": True, "why": "dark"}
    BEFORE = *KDE, "org.kde.screensaver", "AboutToLock"
    CHANGED = *KDE, "org.freedesktop.ScreenSaver", "ActiveChanged"

    def test_the_holder_ends_the_share_at_the_first_word_of_the_lock(self):
        for word in self.BEFORE, (*self.CHANGED, True):
            with self.subTest(word):
                self.setUp()
                self.world.at(10, self.world.emit, *word)
                self.assertEqual(self.hold(), [(0.03, self.GRANTED), (10, self.LOCKED)])
                self.assertEqual(self.ended, [10])
                self.assertEqual((self.world.seconds, self.world.closed), (10, ["/session"]))
                self.assertEqual(self.world.asked, [], "the reason is known")

    def test_the_word_that_the_lock_is_over_ends_nothing(self):
        self.world.at(10, self.world.emit, *self.CHANGED, False)
        self.world.at(20, self.world.signal, signal.SIGTERM)
        self.assertEqual(self.hold(), [(0.03, self.GRANTED)])
        self.assertEqual(self.world.seconds, 20)

    def test_a_lock_counts_more_than_a_request_for_a_new_share_and_less_than_a_stop(self):
        """Where both come in one pass of the loop. The new share would go on behind the lock."""
        for asked, said in ((signal.SIGHUP, [(10, self.LOCKED)]), (signal.SIGTERM, [])):
            with self.subTest(asked):
                self.setUp()

                def both(asked=asked):
                    self.world.signal(asked)
                    self.world.emit(*self.BEFORE)
                self.world.at(10, both)
                self.assertEqual(self.hold()[1:], said)
                self.assertEqual((self.world.seconds, self.world.opened), (10, [0.03]))

    def test_a_lock_after_the_end_of_the_share_leaves_the_question_why_as_it_is(self):
        self.world.says = {KDE: True}
        self.world.at(10, self.world.close_share)
        self.world.at(10.5, self.world.emit, *self.CHANGED, True)
        self.assertEqual(self.hold()[1:], [(11, self.LOCKED)])


class WithoutAPermission(Holding):
    def test_no_dialog_comes_that_nobody_has_asked_for(self):
        """A full disk or a power cut can leave the file empty."""
        for text in ("", "\n"):
            with self.subTest(text):
                self.setUp()
                self.token.write_text(text)
                self.assertEqual([said for _, said in self.hold(interactive=False)],
                                 [{"consent": "needed"}])
                self.assertEqual(self.world.requested, [])

    def test_the_dialog_that_somebody_asks_for_comes(self):
        self.token.write_text("")
        self.world.at(10, self.world.close_share)
        self.assertEqual([said for _, said in self.hold(interactive=True)][0],
                         {"consent": "granted"})
        self.assertEqual(len(self.world.requested), 3)


class DarkScreens(Holding):
    """A holder that is to open a share while the screen is dark."""

    WAITING, GRANTED = {"waiting": "dark"}, {"consent": "granted"}

    def dark(self, *nights):
        """The screen is dark in each of `nights`. One witness says so."""
        self.world.nights = nights
        self.world.says = {GNOME: lambda _: self.world.dark}

    def restore(self, until=30):
        """A holder that opens the share from the saved permission and is told to stop at the
        second `until`: what it wrote, to the hundredth of a second."""
        self.world.at(until, self.world.signal, signal.SIGTERM)
        self.hold(interactive=False)
        return [(round(seconds, 2), answer) for seconds, answer in self.said]

    def questions(self):
        """The seconds at which the witnesses were asked."""
        return sorted({round(seconds, 2) for seconds, _, _ in self.world.asked})

    def test_a_share_is_asked_for_at_once_where_the_screen_is_on(self):
        self.assertEqual(self.restore(), [(0.03, self.GRANTED)])
        self.assertEqual(self.questions(), [0, 0.01])       # and before the token is given

    def test_a_dark_screen_is_waited_for_and_the_share_opened_two_seconds_after_it(self):
        """The portal is asked for nothing before that. With a request that GNOME refuses the
        saved permission is gone as well."""
        self.dark((0, 5.5))
        self.assertEqual(self.restore(), [(0, self.WAITING), (8.03, self.GRANTED)])
        self.assertEqual(self.world.requested, [8, 8.01, 8.02])
        # Every second, from the start until the moment before the request, and once in it.
        self.assertEqual(self.questions(), [0, 1, 2, 3, 4, 5, 6, 7, 8, 8.01])

    def test_a_screen_that_goes_dark_again_in_those_two_seconds_is_waited_for_anew(self):
        self.dark((0, 3.5), (5.5, 7.5))
        self.assertEqual(self.restore(), [(0, self.WAITING), (10.03, self.GRANTED)])
        self.assertEqual(self.world.requested[0], 10)

    def test_a_witness_that_does_not_answer_makes_the_wait_no_longer(self):
        self.dark((0, 5.5))
        self.world.says[KDE] = MUTE
        said = self.restore()
        # Each round of questions takes the second in which this one does not answer. The rounds
        # begin at 0, 2, 4 and 6, and the one of 6 hears at 7 that nobody says dark any more.
        self.assertEqual(self.questions(), [0, 2, 4, 6, 8, 9.01])
        self.assertEqual(said, [(1, self.WAITING), (10.03, self.GRANTED)])

    def test_a_holder_that_is_told_to_stop_while_it_waits_has_asked_for_nothing(self):
        self.dark((0, 100))
        with self.assertRaises(Killed):
            self.restore(until=4.5)
        self.assertEqual(self.said, [(0, self.WAITING)])
        self.assertEqual(self.world.requested, [])

    def test_a_dialog_for_a_person_does_not_wait(self):
        """Somebody who asked for the dialog is at the screen."""
        self.dark((0, 100))
        self.world.at(5, self.world.signal, signal.SIGTERM)
        self.hold(interactive=True)
        self.assertEqual(self.world.requested, [0, 0.01, 0.02])
        self.assertEqual((self.world.asked, self.said), ([], []))

    def test_a_share_that_is_opened_again_waits_as_well(self):
        """Also in a holder that was started for the dialog: what follows it is opened from the
        saved permission."""
        for interactive in (False, True):
            with self.subTest(interactive=interactive):
                self.setUp()
                self.dark((4, 8.5))
                self.world.at(5, self.world.signal, signal.SIGHUP)
                self.world.at(30, self.world.signal, signal.SIGTERM)
                self.assertEqual(self.hold(interactive), [
                    (0.03, self.GRANTED), (5, self.WAITING), (11.03, self.GRANTED)])

    def test_a_share_refused_as_the_screen_went_dark_is_asked_for_again(self):
        """The screen is on when the holder looks and dark before it has asked for all."""
        for refusal, at in (TimeoutError, 120.02), (World.DBusException, 0.03):
            with self.subTest(refusal):
                self.setUp()
                self.world.refusal = refusal
                self.dark((0.015, at + 3.5))
                self.assertEqual(self.restore(until=150), [(at, self.WAITING),
                                                  (round(at + 6.03, 2), self.GRANTED)])
                self.assertEqual(len(self.world.requested), 6)

    def test_the_third_refusal_is_answered_as_one_with_the_screen_on(self):
        self.assertEqual(linux.DARK_TRIES, 3)
        for refusal, answer in ((TimeoutError, [{"consent": "needed"}]),
                                (World.DBusException, None)):
            with self.subTest(refusal):
                self.setUp()
                self.world.refusal = refusal
                # It is dark again in the middle of each of the three requests.
                opens, nights = 0.0, []
                for _ in range(3):
                    refused = opens + (120.02 if refusal is TimeoutError else 0.03)
                    nights.append((opens + 0.015, refused + 1.5))
                    opens = refused + 4
                self.dark(*nights)
                if answer is None:
                    # It ends the program, which says it to the supervisor.
                    with self.assertRaisesRegex(World.DBusException, "inhibited"):
                        self.restore(until=600)
                else:
                    self.restore(until=600)
                said = [line for _, line in self.said]
                self.assertEqual(said, [self.WAITING] * 2 + (answer or []))
                self.assertEqual(len(self.world.requested), 9)
                self.assertEqual(self.world.opened, [])

    def test_a_refusal_with_the_screen_on_again_is_answered_at_once(self):
        """The holder of a portal that wants its dialog, which nobody asked for."""
        self.dark((0.015, 1))
        self.assertEqual(self.restore(until=150), [(120.02, {"consent": "needed"})])
        self.assertEqual(self.questions(), [0, 0.01, 120.02])

    def test_a_person_who_cancels_the_dialog_is_not_asked_again_for_a_dark_screen(self):
        """Also where nobody had asked for it, and the screen is locked in the same moment."""
        for interactive in (True, False):
            with self.subTest(interactive=interactive):
                self.setUp()
                self.world.refusal = linux.Declined
                self.dark((0.015, 100))
                self.assertEqual(self.hold(interactive), [(0.03, {"consent": "denied"})])
                self.assertEqual(len(self.world.requested), 3)


class Interrupts(Holding):
    """Ctrl-C in the terminal that started the recorder reaches the holder as well, wherever it
    waits at that moment."""

    def interrupted(self, seconds, interactive=True):
        """The holder, interrupted at that second, lets go of its session at once and says
        nothing more. Returns what it had said before."""
        self.world.at(seconds, self.world.signal, signal.SIGINT)
        with self.assertRaises(KeyboardInterrupt):
            self.hold(interactive)
        self.assertEqual(self.world.seconds, seconds)
        self.assertEqual(self.world.closed, ["/session"] if self.world.requested else [])
        return [answer for _, answer in self.said]

    def test_while_the_dialog_is_open(self):
        self.world.nights = [(0, 100)]      # a share that is not opened, whoever asks for it
        self.assertEqual(self.interrupted(5), [])

    def test_while_it_waits_for_the_screen_and_for_an_answer_about_it(self):
        for seconds in (4.5, 5.5):
            with self.subTest(seconds):
                self.setUp()
                self.world.nights = [(0, 100)]
                self.world.says = {GNOME: lambda _: self.world.dark, KDE: MUTE}
                # Asked at 0, 2 and 4 and so on, and answered a second later each time.
                self.assertEqual(self.interrupted(seconds, interactive=False),
                                 [{"waiting": "dark"}])

    def test_while_it_serves_the_share_and_while_it_looks_for_the_reason_of_its_end(self):
        for seconds in (5, 10.5):
            with self.subTest(seconds):
                self.setUp()
                self.world.at(10, self.world.close_share)
                self.assertEqual(self.interrupted(seconds), [{"consent": "granted"}])


GAP = {
    "dbus/mainloop/glib.py": '''"""Sends this program one interrupt, in the last moment before
its main loop runs for the first time, when the binding has already made itself ready for one."""
import os
import signal

from gi.repository import GLib

bare = GLib.MainLoop.__mro__[1]     # the loop as GLib has it, under what the binding adds
begin = bare.run


def run(loop):
    bare.run = begin
    os.kill(os.getpid(), signal.SIGINT)
    return begin(loop)


bare.run = run


def DBusGMainLoop(set_as_default=False):
    pass
''',
}
"""What the stand-in for the D-Bus binding has instead where an interrupt is to come at the worst
moment."""


@stand_ins.linux_only
class InterruptedProgram(unittest.TestCase):
    """The program `hold` and the interrupt from a terminal, on a real GLib main loop."""

    with_glib = stand_ins.HolderProgram.with_glib
    holder = stand_ins.HolderProgram.holder
    setUp = stand_ins.HolderProgram.setUp

    def assertEnds(self, holder):
        """It ends by itself, without a traceback and with nothing left behind. Returns what it
        said."""
        said, complaints = holder.communicate(timeout=60)
        self.assertEqual((holder.returncode, complaints), (0, b""))
        self.assertFalse(self.address.exists())
        return said

    def test_an_interrupt_just_before_the_wait_for_the_portal_ends_the_holder(self):
        """The holder asks for the dialog, and nobody answers it. The interrupt is taken before
        the loop runs that is to be ended by it."""
        asked = self.root / "asked"
        said = self.assertEnds(self.holder({**stand_ins.PORTAL, **GAP}, mode="ask",
                                           python=self.with_glib(), PORTAL_ASKS=str(asked)))
        self.assertEqual(said, b"")
        self.assertTrue(asked.exists())

    def test_an_interrupt_just_before_the_look_at_the_screen_ends_the_holder(self):
        """GLib hands an interrupt to the loop from a thread of its own. The look can be over by
        then, and the holder ends in a later loop, with its share open or not."""
        self.assertEnds(self.holder({**stand_ins.PORTAL, **GAP}, mode="restore",
                                    python=self.with_glib()))


SCREEN = {
    "dbus/lowlevel.py": '''"""Whoever is asked says that the screen is dark while the
file named in SCREEN_DARK is there."""
import os


class MethodCallMessage:
    def __init__(self, *to):
        pass

    def set_auto_start(self, start):
        pass

    def append(self, *arguments):
        pass

    def get_args_list(self):
        return [os.path.exists(os.environ["SCREEN_DARK"])]
''',
}
"""What the stand-in for the D-Bus binding has in addition where the screen can be dark."""


@stand_ins.linux_only
class DarkScreenProgram(unittest.TestCase):
    """The program `hold` with a dark screen: a process of its own on a real GLib main loop."""

    with_glib = stand_ins.HolderProgram.with_glib
    holder = stand_ins.HolderProgram.holder

    def setUp(self):
        stand_ins.HolderProgram.setUp(self)
        self.dark = self.root / "dark"
        self.dark.touch()

    def says(self, holder):
        """The next line of the holder."""
        if not select.select([holder.stdout], [], [], 60)[0]:
            holder.kill()
            self.fail(f"the holder says nothing: {holder.stderr.read()!r}")
        return json.loads(holder.stdout.readline() or "null")

    def waiting(self):
        """A holder that has said that it waits for the screen."""
        holder = self.holder({**stand_ins.PORTAL, **SCREEN}, python=self.with_glib(),
                             SCREEN_DARK=str(self.dark))
        self.assertEqual(self.says(holder), {"waiting": "dark"})
        return holder

    def test_the_holder_opens_its_share_once_the_screen_is_back(self):
        holder = self.waiting()
        self.dark.unlink()
        back = time.monotonic()
        self.assertEqual(self.says(holder), {"consent": "granted"})
        self.assertGreaterEqual(time.monotonic() - back, linux.LIGHT_SECONDS)
        holder.send_signal(signal.SIGTERM)
        said, complaints = holder.communicate(timeout=60)
        self.assertEqual((said, complaints), (b"", b""))

    def test_the_supervisor_ends_a_holder_that_waits(self):
        holder = self.waiting()
        holder.send_signal(signal.SIGTERM)
        said, complaints = holder.communicate(timeout=60)
        self.assertEqual((said, complaints), (b"", b""))
        self.assertFalse((self.root / "portal-token").exists())

    def test_an_interrupt_from_the_terminal_ends_it_without_a_word(self):
        holder = self.waiting()
        holder.send_signal(signal.SIGINT)
        said, complaints = holder.communicate(timeout=60)
        self.assertEqual((holder.returncode, said, complaints), (0, b"", b""))
        self.assertFalse(self.address.exists())


class Holder(stand_ins.HolderProcess):
    """A holder whose words reach the capture module as a real one's do: through a pipe that is
    read into a buffer, unless the capture module asked for one without."""

    def __init__(self, command, **options):
        super().__init__(command, **options)
        with self.stdout as read:
            self.stdout = os.fdopen(os.dup(read.fileno()), "rb", options.get("bufsize", -1))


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
            holder = Holder(command, **options)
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
        the pass that decides whose doing it was: three seconds later, or the same one where a
        change of the screens explains the end."""
        self.recording()
        self.capture.holder.say(**line)
        status = self.tick()
        self.assertFalse(self.capture.pause.exists())
        if line.get("why") == "displays":
            return status
        self.assertEqual(status["gate"], "share_ended")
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

    def test_a_logout_that_ends_the_holder_before_logind_knows_calls_no_portal(self):
        """GNOME starts its session bus anew at a logout, and the holder ends with it. A holder that
        was started then would have the portal started between two logins, where it finds no
        desktop, and a login that comes soon would inherit it."""
        self.recording()
        self.capture.holder.returncode = 1
        for _ in range(2):
            self.assertEqual(self.tick()["gate"], "share_ended")
            self.assertEqual(len(self.holders), 1, "logind still names the login")
        self.fact("sessions", "")
        self.capture.closed_at = time.monotonic() - 1
        self.assertEqual(self.tick()["gate"], "no_session")
        self.assertEqual(len(self.holders), 1)
        self.login("wayland", "6", "DISPLAY=:1\nWAYLAND_DISPLAY=wayland-3")
        self.tick()
        self.assertOpensAgain()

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


class WhatTheHolderSays(Passes):
    """The holder's words between two passes of the supervisor, which are five seconds apart."""

    def waiting(self):
        """A recorder whose holder waits for the screen to come back."""
        self.tick()
        self.capture.holder.say(waiting="dark")
        self.assertEqual(self.tick()["gate"], "dark")

    def test_the_gate_is_dark_for_as_long_as_the_holder_waits(self):
        self.waiting()
        for _ in range(2):
            status = self.tick()
            self.assertEqual((status["gate"], status["portal"], status["error"]),
                             ("dark", "closed", ""))
        self.assertEqual(len(self.holders), 1)
        self.capture.holder.say(consent="granted")
        self.assertEqual(self.tick()["gate"], "recording")
        self.assertTrue(all(writer.alive() for writer in self.writers))

    def test_a_share_that_the_desktop_gives_no_more_needs_the_person_and_is_not_dark(self):
        self.waiting()
        self.capture.holder.say(consent="needed")
        self.assertEqual(self.tick()["gate"], "consent_needed")

    def test_a_wait_is_over_with_the_share_that_followed_it(self):
        """The same holder opens its share again for a new feeder, and does not wait for that."""
        self.waiting()
        self.capture.holder.say(consent="granted")
        self.tick()
        self.writers[0].feeder.returncode = linux.NEW_FILE
        self.tick()
        self.assertEqual(self.capture.holder.signals, [signal.SIGHUP])
        self.assertNotEqual(self.tick()["gate"], "dark")

    def test_a_lock_ends_the_wait_and_the_next_holder_waits_only_if_it_says_so(self):
        self.waiting()
        waited = self.capture.holder
        self.wayland(LockedHint="yes")
        self.assertEqual(self.tick()["gate"], "locked")
        self.assertEqual(waited.signals, [signal.SIGTERM])
        self.wayland()
        self.assertNotEqual(self.tick()["gate"], "dark")
        self.assertEqual(len(self.holders), 2)
        self.assertEqual(self.capture.holder.args[-1], "restore")

    def test_a_request_for_the_dialog_does_not_wait_for_the_screen(self):
        self.waiting()
        waited = self.capture.holder
        files.write_json(self.capture.request, {"id": "one"})
        self.assertNotEqual(self.tick()["gate"], "dark")
        self.assertEqual(waited.signals, [signal.SIGTERM])
        self.assertEqual(self.capture.holder.args[-1], "ask")
        # A holder that opens a share is left to do it, as before: it answers within seconds.
        self.capture.holder.say(consent="granted")
        self.assertEqual(self.tick()["consent_request"], "one")

    def test_a_short_wait_and_the_share_after_it_are_taken_in_by_one_pass(self):
        """A screen can be dark for less time than there is between two passes."""
        self.tick()
        self.capture.holder.say(waiting="dark")
        self.capture.holder.say(consent="granted")
        self.assertEqual(self.tick()["gate"], "recording")

    def test_a_stop_before_the_next_pass_is_the_persons_all_the_same(self):
        """The share opens, and the person ends it at the sharing sign, both before the
        supervisor has looked again. The holder has gone by then."""
        self.tick()
        holder = self.capture.holder
        holder.say(consent="granted")
        holder.say(closed=True, why="")
        holder.returncode = 0
        self.assertEqual(self.tick()["gate"], "recording")
        self.assertEqual(self.tick()["gate"], "share_ended")
        self.capture.closed_at = time.monotonic() - 1
        self.assertEqual(self.tick()["gate"], "paused")
        self.assertEqual(len(self.holders), 1)


class Openings(Passes):
    """The gate while recording is allowed and no share is open: whether a person is needed."""

    def test_a_portal_that_does_not_answer_takes_no_permission_away(self):
        """It can stand still for a minute after a login. The next opening is tried by itself."""
        self.recording()
        self.capture.holder.say(closed=True, why="displays")
        self.tick()
        self.capture.holder.say(error="Did not receive a reply. Possible causes include: ...")
        status = self.tick()
        self.assertEqual((status["gate"], status["consent"]), ("consent_needed", "granted"))
        self.assertTrue(describe.portal_is_silent(status))
        self.capture.again_at = 0.0
        self.tick()
        self.capture.holder.say(consent="granted")
        status = self.tick()
        self.assertEqual(status["gate"], "recording")
        self.assertFalse(describe.portal_is_silent(status))

    def opens(self):
        """The share is being opened from the saved permission. Returns the holder that does it,
        which then opens it."""
        status = self.tick()
        self.assertEqual((status["gate"], status["portal"]), ("opening", "closed"))
        holder = self.capture.holder
        self.assertEqual(holder.args[-1], "restore")
        holder.say(consent="granted")
        self.assertEqual(self.tick()["gate"], "recording")
        return holder

    def test_a_start_from_the_saved_permission_needs_nobody(self):
        self.opens()
        self.assertEqual(len(self.holders), 1)

    def test_an_unlock_and_the_end_of_a_pause_need_nobody_either(self):
        self.recording()
        self.wayland(LockedHint="yes")
        self.assertEqual(self.tick()["gate"], "locked")
        self.wayland()
        self.opens()
        self.capture.pause.touch()
        self.assertEqual(self.tick()["gate"], "paused")
        self.capture.pause.unlink()
        self.opens()

    def test_an_end_that_the_desktop_explains_needs_nobody(self):
        self.assertEqual(self.ended(closed=True, why="displays")["gate"], "opening")
        self.opens()

    def test_a_share_that_is_opened_again_for_a_new_feeder_needs_nobody(self):
        self.recording()
        self.writers[0].feeder.returncode = linux.NEW_FILE
        self.tick()
        self.assertEqual(self.capture.holder.signals, [signal.SIGHUP])
        self.assertEqual(self.tick()["gate"], "opening")
        self.assertEqual(len(self.holders), 1)

    def test_a_first_share_needs_a_person(self):
        self.capture.token.unlink()
        for _ in range(2):
            self.assertEqual(self.tick()["gate"], "consent_needed")
        self.assertEqual(self.holders, [])

    def test_the_dialog_needs_the_person_it_is_open_for(self):
        """Also where a permission is saved: somebody has asked for the dialog all the same."""
        files.write_json(self.capture.request, {"id": "one"})
        for _ in range(2):
            self.assertEqual(self.tick()["gate"], "consent_needed")
        [holder] = self.holders
        self.assertEqual(holder.args[-1], "ask")

    def test_an_opening_that_does_not_end_is_one_until_its_time_has_run_out(self):
        for answer in ("needed", "denied"):
            with self.subTest(answer):
                for _ in range(4):
                    self.assertEqual(self.tick()["gate"], "opening")
                self.capture.holder.say(consent=answer)
                for _ in range(2):
                    self.assertEqual(self.tick()["gate"], "consent_needed")
                self.assertEqual(len(self.holders), 1)
                self.holders.clear()
                self.capture, self.writers = stand_ins.recorder_of(self.cfg)
                self.addCleanup(self.capture.close)

    def test_an_opening_that_fails_needs_a_person_and_is_tried_again(self):
        """Each time after a longer while, as one that came to nothing."""
        for distance, before, fail, error in (
                (5, "opening", lambda holder: holder.say(error="no portal"), "no portal"),
                (10, "consent_needed", lambda holder: holder.says.close(),
                 "the portal holder gave no answer")):
            with self.subTest(error):
                self.assertEqual(self.tick()["gate"], before)
                fail(self.capture.holder)
                status = self.tick()
                self.assertEqual((status["gate"], status["error"]), ("consent_needed", error))
                self.tick()
                self.assertIsNone(self.capture.holder)
                self.assertAlmostEqual(self.capture.again_at - time.monotonic(), distance, delta=3)
                self.capture.again_at = 0
                status = self.tick()
                self.assertEqual((status["gate"], status["error"]), ("consent_needed", error))
                self.assertIsNotNone(self.capture.holder)
        self.capture.holder.say(consent="granted")
        status = self.tick()
        self.assertEqual((status["gate"], status["error"]), ("recording", ""))

    def test_a_holder_that_cannot_be_started_needs_a_person(self):
        with mock.patch.dict(os.environ):
            del os.environ["XDG_RUNTIME_DIR"]
            for _ in range(2):
                status = self.tick()
                self.assertEqual((status["gate"], status["error"]),
                                 ("consent_needed", "no XDG_RUNTIME_DIR"))
        self.assertEqual(self.holders, [])

    def test_a_holder_that_dies_is_replaced_and_needs_nobody(self):
        """The permission still holds."""
        self.recording()
        self.capture.holder.returncode = 1
        status = self.tick()
        self.assertEqual((status["gate"], status["error"]),
                         ("share_ended", "the portal holder exited"))
        self.assertFalse(any(writer.alive() for writer in self.writers))
        self.capture.closed_at = time.monotonic() - 1
        self.opens()
        self.assertEqual(len(self.holders), 2)
        self.assertFalse(self.capture.pause.exists())
        self.assertEqual(self.tick()["error"], "")


class Sentences(unittest.TestCase):
    """What `jobos client status` says of a gate."""

    def said(self, gate):
        now = 1_000_000.0
        status = {"written_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)),
                  "capture": {"gate": gate}}
        return describe.lines(status, now, system="linux")

    def test_a_dark_screen_is_told_as_a_locked_one_is(self):
        self.assertEqual(self.said("dark"),
                         ["The recorder runs. The screen is off, so nothing is recorded."])

    def test_an_opening_from_the_saved_permission_names_no_command(self):
        self.assertEqual(self.said("opening"),
                         ["The recorder runs and is opening the share of the screen that the "
                          "desktop remembers."])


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
