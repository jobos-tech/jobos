"""The monitors of a computer with KDE Plasma, which tells no program of them: what the kernel and
PipeWire say, for which of them a permission is, and what the holder of a share makes of a monitor
that goes and comes.

The kernel is a directory of files here, and the desktop is the made-up one of
`tests/test_recorder_wayland.py`, with the ways of Plasma 6.3: it shows its dialog for a permission
whose screen is away, and the permission is used up by that.
"""

import json
import os
import signal
import subprocess
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from jobos.client.recorder import linux, monitors
from jobos.client.recorder.permissions import Permissions
from tests import test_recorder_linux as stand_ins
from tests import test_recorder_wayland as wayland

LAPTOP, DESK, HALL = "eDP-1", "DP-3", "HDMI-A-1"
MAKERS = {LAPTOP: b"laptop\0\0\1\2", DESK: b"desk\0\0\0\0\3\4", HALL: b"hall\0\0\0\0\5\6"}


class Kernel(unittest.TestCase):
    """The directory in which the kernel tells of the connectors."""

    def setUp(self):
        super().setUp()
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.kernel = Path(directory.name)
        self.enterContext(mock.patch.object(monitors, "CONNECTORS", self.kernel))
        (self.kernel / "card1").mkdir()
        (self.kernel / "renderD128").mkdir()
        (self.kernel / "version").write_text("drm 1.1.0 20060810\n")

    def connector(self, name, status="connected", enabled="enabled", dpms="On", made=None):
        place = self.kernel / f"card1-{name}"
        place.mkdir(exist_ok=True)
        for file, says in (("status", status), ("enabled", enabled), ("dpms", dpms)):
            (place / file).write_text(f"{says}\n")
        made = MAKERS[name] if made is None else made
        # What the maker has given it stands behind eight bytes that are the same in all.
        (place / "edid").write_bytes(b"\0" + b"\xff" * 6 + b"\0" + made + b"\1\4" + bytes(108)
                                     if made else b"")

    def here(self, *names, dark=False):
        """These monitors are connected from now on, and on unless it is `dark`."""
        for name in MAKERS:
            if name in names:
                self.connector(name, "connected", *(("disabled", "Off") if dark else ()))
            else:
                self.connector(name, "disconnected", "disabled", "Off", made=b"")


def called(name):
    """A monitor as its permission has it."""
    return f"{name} {MAKERS[name].hex()}"


class TheKernel(Kernel):
    def test_it_tells_each_monitor_that_is_on_by_its_connector_and_its_maker(self):
        self.here(LAPTOP, DESK)
        self.assertEqual(monitors.on(), {LAPTOP: called(LAPTOP), DESK: called(DESK)})
        self.assertFalse(monitors.dark())

    def test_another_monitor_at_the_same_connector_is_another_one(self):
        self.connector(DESK)
        before = monitors.on()
        self.connector(DESK, made=MAKERS[HALL])
        self.assertNotEqual(monitors.on(), before)
        self.connector(DESK, made=b"")          # one that tells nothing of itself
        self.assertEqual(monitors.on(), {DESK: DESK})

    def test_the_screen_of_a_laptop_whose_lid_is_closed_is_not_on(self):
        self.connector(LAPTOP, enabled="disabled", dpms="Off")
        self.connector(DESK)
        self.assertEqual((list(monitors.on()), monitors.dark()), ([DESK], False))
        # Nor is one that was never on since the start of the computer.
        self.connector(LAPTOP, enabled="disabled", dpms="On")
        self.assertEqual(list(monitors.on()), [DESK])

    def test_all_of_them_can_be_dark(self):
        for enabled in "disabled", "enabled":
            with self.subTest(enabled):
                self.connector(LAPTOP, enabled=enabled, dpms="Off")
                self.connector(DESK, enabled=enabled, dpms="Off")
                self.assertEqual((monitors.on(), monitors.dark()), ({}, True))

    def test_a_driver_that_does_not_tell_which_are_on_has_all_that_are_connected(self):
        self.connector(LAPTOP, enabled="disabled")
        self.connector(DESK, enabled="disabled")
        self.connector(HALL, "disconnected", "disabled")
        self.assertEqual((list(monitors.on()), monitors.dark()), ([DESK, LAPTOP], False))

    def test_where_there_is_nothing_to_read_nothing_is_dark(self):
        """As on a desktop that is drawn for another computer alone."""
        self.assertEqual((monitors.on(), monitors.dark()), ({}, False))
        (self.kernel / "card1-DP-9").mkdir()    # it goes while it is read
        self.assertEqual((monitors.on(), monitors.dark()), ({}, False))
        with mock.patch.object(monitors, "CONNECTORS", self.kernel / "none"):
            self.assertEqual((monitors.on(), monitors.dark()), ({}, False))


class PipeWire(unittest.TestCase):
    def says(self, printed, asked=monitors.shown, **how):
        """What a stream shows, or its serial number, where `pw-dump` prints that."""
        done = subprocess.CompletedProcess([], 0, printed, "")
        with mock.patch.object(subprocess, "run", return_value=done, **how) as ran:
            shown = asked(46)
        self.assertEqual(ran.call_args.args[0], ["pw-dump", "46"])
        return shown

    @staticmethod
    def node(name):
        return json.dumps([{"id": 46, "info": {"props": {"media.name": name}}}])

    def test_the_stream_of_a_screen_tells_its_serial_number_and_nothing_else_does(self):
        def told(number=1234, kind=monitors.OF_A_SCREEN, node=46):
            return {"id": node, "info": {"props": {"object.serial": number, "media.class": kind}}}
        # The second is printed because that is its serial number.
        for printed in [told()], [told(), told(46, node=99)], [told(46, node=99), told()]:
            with self.subTest(printed):
                self.assertEqual(self.says(json.dumps(printed), monitors.serial), 1234)
        for printed in ([told(kind="Video/Source")], [told(kind=None)], [told(None)],
                        [told("1234")], [told(46, node=99)], []):
            with self.subTest(printed):
                self.assertIsNone(self.says(json.dumps(printed), monitors.serial))
        for error in FileNotFoundError(2, "it is not there"), subprocess.TimeoutExpired("it", 2):
            with self.subTest(error):
                self.assertIsNone(self.says("", monitors.serial, side_effect=error))

    def test_a_stream_of_kwin_names_the_monitor_or_the_part_of_the_desktop(self):
        self.assertEqual(self.says(self.node("kwin-screencast-DP-3")), "DP-3")
        self.assertEqual(self.says(self.node("kwin-screencast-0,0 3048x1029")), "0,0 3048x1029")

    def test_another_object_that_has_the_number_as_its_serial_one_is_not_the_stream(self):
        """`pw-dump` prints that as well. After a login the two kinds of numbers lie close
        together."""
        client = {"id": 41, "type": "PipeWire:Interface:Client",
                  "info": {"props": {"object.serial": 46, "application.name": "a player"}}}
        other = {"id": 44, "info": {"props": {"object.serial": 46,
                                              "media.name": "kwin-screencast-HDMI-A-1"}}}
        [stream] = json.loads(self.node("kwin-screencast-DP-3"))
        for one in client, other:
            for printed in [one, stream], [stream, one]:
                with self.subTest(printed):
                    self.assertEqual(self.says(json.dumps(printed)), "DP-3")
            self.assertIsNone(self.says(json.dumps([one])))

    def test_any_other_answer_tells_nothing(self):
        for printed in ("", "[]", "{}", "[{}]", '[{"info": null}]', '[{"info": {"props": {}}}]',
                        "no JSON", self.node("a camera"), self.node(None),
                        self.node("kwin-screencast-")):
            with self.subTest(printed):
                self.assertIsNone(self.says(printed))
        for error in FileNotFoundError(2, "it is not there"), subprocess.TimeoutExpired("it", 2):
            with self.subTest(error):
                self.assertIsNone(self.says("", side_effect=error))


class Plasma(wayland.World):
    """The desktop: its shares and its permissions. `case` has the kernel's files."""

    ALL = "all of them"

    def __init__(self, case):
        super().__init__()
        self.case = case
        self.allowed = {}       # the token of each permission, with what the person chose
        self.chooses = None     # what they choose in the dialog, None for Cancel
        self.ticked = True      # whether they let the desktop remember it
        self.given = []         # the token of each request, "" for one that shows the dialog
        self.names = {}         # what PipeWire says of each stream
        self.shares = None      # what is shared now
        self.tells = True       # whether PipeWire says anything

    def Interface(self, path, _name):
        return Shares(self, path)

    def call_blocking(self, *_question, timeout):
        raise self.DBusException("The name was not provided by any service.")

    def offers(self):
        """What Plasma's dialog has at this moment, and what a permission can be for."""
        on = list(monitors.on())
        return [*on, *([self.ALL] if len(on) > 1 else [])]

    def change(self, *names, dark=False):
        """These monitors are there from now on. The share of one that goes ends, and that of the
        whole desktop with any of them. In the dark every share goes on."""
        before = set(monitors.on())
        self.case.here(*names, dark=dark)
        if before - set(names) & (before if self.shares == self.ALL else {self.shares}):
            self.shares = None
            self.close_share()

    def shown(self, node):
        return self.names[node] if self.tells else None


class Shares(wayland.Portal):
    def SelectSources(self, session, options, reply_handler, error_handler, timeout):
        assert options["multiple"] is False, "the recorder can take one stream of KWin alone"
        self.world.given.append(options.get("restore_token", ""))
        super().SelectSources(session, options, reply_handler, error_handler, timeout)

    def Start(self, _session, _parent, options, reply_handler, error_handler, timeout):
        world, token = self.world, self.world.given[-1]
        chosen = world.allowed.pop(token, None) if token else world.chooses
        if chosen not in world.offers():
            if not token:
                self._respond("Start", options, code=1)
            return      # the dialog stands there, and nobody has asked for it
        token = f"token {len(world.given)}" if world.ticked else ""
        node = 45 + len(world.given)
        world.allowed[token], world.shares = chosen, chosen
        world.names[node] = "0,0 3048x1029" if chosen == world.ALL else chosen
        self._respond("Start", options, streams=[(node, {"size": (1829, 1029), "source_type": 1})],
                      restore_token=token)


@stand_ins.linux_only
class OnPlasma(Kernel, wayland.Holding):
    """The holder of a laptop that is at its dock and on its own by turns."""

    NEEDED = {"consent": "needed", "waiting": "screens"}
    GRANTED = {"consent": "granted"}

    def setUp(self):
        super().setUp()
        self.token.unlink()
        self.world = Plasma(self)
        self.enterContext(mock.patch.object(
            monitors, "shown", lambda node: self.world.shown(node)))

    def hold(self, interactive=False, until=30):
        """The holder until the second `until` at the latest, on its own clock: what it wrote, to
        the hundredth of a second."""
        self.world.now = wayland.T0
        self.world.at(until, self.stop)
        said = wayland.Said(self.world)
        with mock.patch.object(time, "monotonic", lambda: self.world.now), redirect_stdout(said):
            try:
                linux.hold(linux.OnKde(self.world, self.world), self.server, self.token,
                           interactive)
            except wayland.Killed:
                pass
        self.world.coming, self.world.listening, self.world.receivers = [], {}, {}
        self.world.shares = None
        return [(round(seconds, 2), answer) for seconds, answer in said.lines]

    def stop(self):
        self.world.signal(signal.SIGTERM)

    def allow(self, chosen, *here):
        """A person at these monitors clicks on that entry of the dialog."""
        self.here(*here or (chosen,))
        self.world.chooses = chosen
        self.assertEqual(self.hold(interactive=True), [(0.03, self.GRANTED)])

    def recorded(self, *here):
        """What a holder shares by itself at these monitors, None where it waits. It gives Plasma
        no permission that shows the dialog."""
        self.here(*here)
        before, said = len(self.world.given), []

        def note():
            said.append(self.world.shares)
        self.world.at(20, note)
        answers = [answer for _, answer in self.hold()]
        self.assertEqual(len(self.world.given) - before, said != [None])
        self.assertEqual(answers, [self.NEEDED if said == [None] else self.GRANTED])
        return said[0]

    def test_a_monitor_that_goes_explains_the_end_of_its_share(self):
        self.allow(DESK, LAPTOP, DESK)
        self.world.at(10, self.world.change, LAPTOP)
        self.assertEqual(self.hold(), [(0.03, self.GRANTED),
                                       (11, {"closed": True, "why": "displays"})])

    def test_the_word_of_the_end_can_come_late(self):
        """On a computer that has just been woken, or that has much to do."""
        for ends, why in (10.5, "displays"), (25.5, "displays"), (69.5, "displays"), (72.5, ""):
            with self.subTest(ends):
                self.setUp()
                self.allow(DESK, LAPTOP, DESK)
                self.world.at(10, self.here, LAPTOP)
                self.world.at(ends, self.world.close_share)
                self.assertEqual(self.hold(until=100)[1:],
                                 [(ends + 1, {"closed": True, "why": why})])

    def test_an_end_while_the_shared_monitor_is_there_is_the_persons(self):
        """Unless another one goes in the same moment. The kernel is looked at once a second."""
        for ends, why in ((9, ""), (9.5, "displays"), (10.5, "displays"), (12.5, "displays"),
                          (14.5, ""), (25.5, "")):
            with self.subTest(ends):
                self.setUp()
                self.allow(LAPTOP, LAPTOP, DESK)
                self.world.at(10.25, self.here, LAPTOP)
                self.world.at(ends, self.world.close_share)
                self.assertEqual(self.hold()[1:], [(ends + 1, {"closed": True, "why": why})])

    def test_a_monitor_that_comes_or_goes_does_not_excuse_a_later_end_of_the_whole_desktops(self):
        self.allow(Plasma.ALL, LAPTOP, DESK)
        self.world.at(10.25, self.world.change, LAPTOP, DESK, HALL)
        self.world.at(25.5, self.world.close_share)
        self.assertEqual(self.hold()[1:], [(26.5, {"closed": True, "why": ""})])

    def test_a_share_goes_on_in_the_dark_and_is_the_persons_after_it(self):
        self.allow(LAPTOP)
        self.world.at(10.5, lambda: self.world.change(LAPTOP, dark=True))
        self.world.at(15.5, self.world.change, LAPTOP)
        self.world.at(25.5, self.world.close_share)
        self.assertEqual(self.hold(), [(0.03, self.GRANTED),
                                       (26.5, {"closed": True, "why": ""})])

    def test_a_share_that_is_to_be_opened_in_the_dark_waits_for_the_light(self):
        """As after an update in the night. No screen saver of Plasma says that it is dark."""
        self.allow(LAPTOP)
        self.here(LAPTOP, dark=True)
        self.world.at(10, self.here, LAPTOP)
        self.assertEqual(self.hold(), [(0, {"waiting": "dark"}), (12.03, self.GRANTED)])
        self.assertEqual(self.world.given, ["", "token 1"])

    def test_the_lock_of_plasma_explains_an_end_as_before(self):
        self.allow(LAPTOP)
        self.world.says = {wayland.KDE: lambda now: now > 5}
        self.world.at(10, self.world.close_share)
        self.assertEqual(self.hold()[1:], [(11, {"closed": True, "why": "dark"})])

    def test_the_kernel_is_looked_at_once_a_second_also_after_a_new_share(self):
        self.allow(LAPTOP)
        looks, on = [], monitors.on
        self.world.at(5.5, self.world.signal, signal.SIGHUP)
        with mock.patch.object(monitors, "on",
                               lambda: looks.append(self.world.seconds) or on()):
            self.hold()
        self.assertEqual(len([one for one in looks if 10 < one <= 20]), 10)

    def test_a_permission_is_not_given_away_while_its_monitor_is_not_there(self):
        self.allow(DESK, LAPTOP, DESK)
        self.here(LAPTOP)
        self.world.at(20, self.world.change, LAPTOP, DESK)
        self.assertEqual(self.hold(), [(0, self.NEEDED), (20.03, self.GRANTED)])
        self.assertEqual(self.world.given, ["", "token 1"])
        self.assertEqual(self.world.requested[-2:], [20, 20.01])

    def test_each_place_is_asked_for_once(self):
        self.allow(DESK, LAPTOP, DESK)
        self.assertIsNone(self.recorded(LAPTOP))
        self.allow(LAPTOP)
        for here, shared in (((LAPTOP, DESK), DESK), ((LAPTOP,), LAPTOP), ((DESK,), DESK),
                             ((LAPTOP, DESK), DESK), ((LAPTOP, HALL), LAPTOP)):
            with self.subTest(here):
                self.assertEqual(self.recorded(*here), shared)

    def test_a_choice_without_the_tick_leaves_none_of_the_earlier_ones(self):
        """Neither for the monitors that are there nor for those of another place."""
        self.allow(Plasma.ALL, LAPTOP, DESK)
        self.allow(DESK)
        self.world.ticked = False
        self.allow(LAPTOP, LAPTOP, DESK)
        self.assertEqual(Permissions(self.token, True).kept(), [])
        for here in (LAPTOP, DESK), (DESK,), (LAPTOP,):
            with self.subTest(here):
                self.assertIsNone(self.recorded(*here))

    def test_another_monitor_at_the_same_connector_is_asked_for(self):
        self.allow(DESK)
        self.connector(DESK, made=MAKERS[HALL])
        self.assertEqual(self.hold(), [(0, self.NEEDED)])

    def test_one_that_was_chosen_by_itself_is_kept_once(self):
        self.allow(LAPTOP)
        self.assertEqual(Permissions(self.token, True).kept(), [([called(LAPTOP)], "token 1")])

    def test_the_permission_for_a_monitor_is_good_without_the_others(self):
        """As where a television is on at times."""
        self.allow(DESK, DESK, HALL)
        self.assertEqual([self.recorded(*here) for here in ((DESK,), (DESK, HALL), (DESK,))],
                         [DESK] * 3)

    def test_the_one_for_the_whole_desktop_waits_for_all_of_them(self):
        """With one monitor Plasma does not offer it, and would show its dialog."""
        everything = Plasma.ALL
        self.allow(everything, LAPTOP, DESK)
        self.assertEqual([self.recorded(LAPTOP), self.recorded(LAPTOP, DESK)], [None, everything])
        self.allow(LAPTOP)
        self.assertEqual([self.recorded(LAPTOP), self.recorded(LAPTOP, DESK)],
                         [LAPTOP, everything])

    def test_a_monitor_that_comes_is_recorded_where_that_was_allowed(self):
        self.allow(DESK, LAPTOP, DESK)
        self.allow(LAPTOP)
        self.world.at(10.5, self.world.change, LAPTOP, DESK)
        self.assertEqual(self.hold()[1:], [(13.03, {"closed": True, "why": "displays"})])
        self.assertEqual(self.recorded(LAPTOP, DESK), DESK)

    def test_a_monitor_that_comes_ends_no_share_that_has_the_only_permission(self):
        self.allow(LAPTOP)
        self.world.at(10.5, self.world.change, LAPTOP, DESK)
        self.assertEqual(self.hold(), [(0.03, self.GRANTED)])

    def test_without_an_answer_of_pipewire_the_permission_counts_for_every_monitor(self):
        self.world.tells = False
        self.allow(DESK, LAPTOP, DESK)
        self.assertEqual(Permissions(self.token, True).kept(), [(None, "token 1")])
        self.assertEqual(self.recorded(DESK), DESK)

    def test_one_that_an_earlier_jobos_has_saved_is_taken_and_gets_its_monitor(self):
        self.token.write_text("saved")
        self.world.allowed["saved"] = LAPTOP
        self.assertEqual(self.recorded(LAPTOP, DESK), LAPTOP)
        self.assertEqual(Permissions(self.token, True).kept(), [
            ([called(DESK), called(LAPTOP)], "token 1"), ([called(LAPTOP)], "token 1")])


@stand_ins.linux_only
class TheProgram(unittest.TestCase):
    def test_the_holder_goes_by_the_kernel_on_kde_alone(self):
        portals = []
        for name, kind in (("kde", linux.OnKde), ("gnome", linux.Portal), ("sway", linux.Portal)):
            with self.subTest(name), tempfile.TemporaryDirectory() as place, \
                    mock.patch.object(linux, "desktops", return_value=[name]), \
                    mock.patch.object(linux, "hold", lambda portal, *_: portals.append(portal)), \
                    mock.patch.dict("sys.modules", {
                        "dbus": mock.MagicMock(), "dbus.lowlevel": mock.MagicMock(),
                        "dbus.mainloop": mock.MagicMock(), "dbus.mainloop.glib": mock.MagicMock(),
                        "gi": mock.MagicMock(), "gi.repository": mock.MagicMock()}):
                self.assertEqual(linux.run_holder(os.path.join(place, "holder.sock"),
                                                  os.path.join(place, "token"), "", "ask"), 0)
                self.assertIs(type(portals[-1]), kind)


if __name__ == "__main__":
    unittest.main()
