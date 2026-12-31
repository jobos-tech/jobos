"""The permissions that a desktop on Wayland gives for the next time, where several screens can be
chosen: one for each set of screens, as for a laptop by itself and for the same one at its dock."""

import io
import json
import os
import signal
import stat
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from jobos import files
from jobos.client.recorder import linux, permissions
from jobos.client.recorder.permissions import Permissions
from tests import test_recorder_wayland as wayland

LAPTOP, DESK, HALL = (("maker", model, "0x01") for model in ("laptop", "desk", "hall"))


def name(screen):
    """A screen as its permission has it."""
    return "\n".join(screen)


class TheFile(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "portal-token"
        self.list = self.path.with_name(permissions.LIST)

    def alone(self, file):
        """That the file is for its owner alone. Windows has no mode bits."""
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(file.stat().st_mode), 0o600)

    def permissions(self, *kept, several=True):
        if kept:
            self.list.write_text(json.dumps(kept))
            self.path.write_text(kept[0][1])
        return Permissions(self.path, several)

    def test_where_one_screen_can_be_chosen_it_has_the_token_and_nothing_else(self):
        kept = self.permissions(several=False)
        self.assertEqual((kept.several, kept.token([])), (False, ""))
        kept.save("first", None, "")
        self.assertEqual((self.path.read_text(), kept.token([])), ("first", "first"))
        kept.save("second", None, "first")
        self.assertEqual(self.path.read_text(), "second")
        self.alone(self.path)
        self.assertFalse(self.list.exists())
        kept.forget()
        self.assertEqual((self.path.exists(), kept.token([])), (False, ""))
        kept.forget()

    def test_the_one_with_the_most_screens_is_taken_of_those_that_are_there_in_full(self):
        kept = self.permissions((["a"], "1"), (["a", "b"], "2"), (["a", "b", "c"], "3"),
                                (["d"], "4"), (None, "0"))
        for there, token in ((["a"], "1"), (["b", "a"], "2"), (["a", "c"], "1"),
                             (["c", "b", "a", "x"], "3"), (["d", "a"], "1"), (["x"], "0"),
                             ([], "0")):
            with self.subTest(there):
                self.assertEqual(kept.token(there), token)

    def test_two_screens_of_one_name_are_two(self):
        kept = self.permissions((["a", "a"], "2"), (["a"], "1"))
        self.assertEqual((kept.token(["a"]), kept.token(["a", "a"])), ("1", "2"))

    def test_the_latest_comes_first_and_takes_the_place_of_the_one_for_the_same_screens(self):
        kept = self.permissions((["a", "b"], "2"), (["a"], "1"), (None, "0"))
        kept.save("5", ["b", "a"], "")
        self.assertEqual(kept.kept(), [(["b", "a"], "5"), (["a"], "1"), (None, "0")])
        kept.save("6", ["a"], "0")          # one whose screens are known only now
        self.assertEqual(kept.kept(), [(["a"], "6"), (["b", "a"], "5")])
        kept.save("6", ["a"], "6")          # GNOME gives the same token back
        self.assertEqual(kept.kept(), [(["a"], "6"), (["b", "a"], "5")])
        for file in (self.path, self.list):
            self.alone(file)

    def test_a_jobos_from_before_the_list_finds_the_latest_one_as_it_expects_it(self):
        kept = self.permissions()
        kept.save("1", ["a"], "")
        kept.save("2", ["a", "b"], "")
        self.assertEqual(self.path.read_text(), "2")
        # It has the desktop open the same screens with it, and then this one is installed again.
        self.path.write_text("3")
        self.assertEqual(kept.kept(), [(["a", "b"], "3"), (["a"], "1")])
        self.assertEqual([kept.token(there) for there in (["a"], ["a", "b"])], ["1", "3"])
        # Its person has chosen the one screen anew. The opening tells it.
        kept.save("4", ["a"], "3")
        self.assertEqual(kept.kept(), [(["a"], "4")])

    def test_a_computer_that_stops_between_the_two_files_keeps_the_permission(self):
        kept = self.permissions((["a", "b"], "2"), (["a"], "1"))
        with mock.patch.object(files, "write_atomic", side_effect=[None, OSError]) as write:
            with self.assertRaises(OSError):
                kept.save("3", ["b", "a"], "2")
        self.path.write_text(write.call_args_list[0].args[1])
        self.assertEqual(kept.kept(), [(["a", "b"], "3"), (["a"], "1")])

    def test_one_that_opens_nothing_gives_way_where_another_one_fits(self):
        kept = self.permissions((["a", "b"], "2"), (["a"], "1"))
        self.assertTrue(kept.give_way("2", ["a", "b"]))
        self.assertEqual((kept.kept(), self.path.read_text()), ([(["a"], "1")], "1"))
        # With the last one the desktop is asked, and it asks the person.
        self.assertFalse(kept.give_way("1", ["a", "b"]))
        self.assertEqual(kept.kept(), [(["a"], "1")])

    def test_a_list_stays_one_where_one_screen_can_be_chosen_from_now_on(self):
        self.permissions((["a", "b"], "2"), (["a"], "1"))
        kept = self.permissions(several=False)
        self.assertEqual((kept.several, kept.token(["a"])), (True, "1"))

    def test_the_token_of_an_earlier_jobos_is_one_whose_screens_nobody_knows(self):
        self.path.write_text("old\n")
        kept = self.permissions()
        self.assertEqual((kept.kept(), kept.token(["a"])), ([(None, "old")], "old"))

    def test_a_damaged_list_allows_nothing_and_is_replaced(self):
        for text in ("[", "[3]", '[["a"]]'):
            self.path.unlink(missing_ok=True)
            self.list.write_text(text)
            kept = self.permissions()
            self.assertEqual(kept.token(["a"]), "", text)
            kept.save("1", ["a"], "")
            self.assertEqual(kept.kept(), [(["a"], "1")])


class Dock(wayland.World):
    """A GNOME desktop whose screens come and go. Its portal goes by them as that of GNOME 48."""

    def __init__(self):
        super().__init__()
        self.here = [LAPTOP]    # the screens that are on, from left to right
        self.allowed = {}       # the permissions that still hold: token -> screens
        self.chooses = None     # the screens that a person chooses in the dialog, None for Cancel
        self.given = []         # the token of each request, "" for one that shows the dialog
        self.shared = ()
        self.slow = 0           # how many seconds it takes to tell its screens

    def call_blocking(self, service, path, interface, method, signature, arguments, timeout):
        assert (service, path, interface, method) == (
            *wayland.DISPLAY_CONFIG, wayland.DISPLAY_CONFIG[0], "GetCurrentState")
        self.now += self.slow
        if self.here is None:
            raise self.DBusException("The name was not provided by any service.")
        return 7, [], [(1000 * at, 0, 1.0, 0, not at, [("DP-1", *screen)], {})
                       for at, screen in enumerate(self.here)], {}

    def Interface(self, path, _name):
        return Shares(self, path)

    def change(self, *here):
        """These screens are there from now on. A share of which one has gone ends."""
        self.here = list(here)
        self.change_displays()
        if set(self.shared) - set(here):
            self.shared = ()
            self.close_share()


class Shares(wayland.Portal):
    """GNOME shows its dialog also for a permission of which a screen is missing or that does not
    hold any more, and the permission is used up by that."""

    def SelectSources(self, session, options, reply_handler, error_handler, timeout):
        self.world.given.append(options.get("restore_token", ""))
        super().SelectSources(session, options, reply_handler, error_handler, timeout)

    def Start(self, _session, _parent, options, reply_handler, error_handler, timeout):
        world, token = self.world, self.world.given[-1]
        screens = world.allowed.pop(token, None) if token else world.chooses
        if screens is None or set(screens) - set(world.here):
            if not token:
                self._respond("Start", options, code=1)
            return
        token = token or f"token {len(world.given)}"
        world.allowed[token], world.shared = screens, screens
        self._respond("Start", options, restore_token=token, streams=[
            (46 + number, {"position": (1000 * world.here.index(screen), 0), "size": (1000, 500)})
            for number, screen in enumerate(screens)])


class AtADock(wayland.Holding):
    """The holder of a computer on which several screens can be chosen."""

    NEEDED = {"consent": "needed", "waiting": "screens"}

    def setUp(self):
        super().setUp()
        self.token.unlink()
        self.world = Dock()

    def hold(self, interactive=False, until=30):
        """The holder until the second `until` at the latest, on its own clock: what it wrote, to
        the hundredth of a second."""
        self.world.now = wayland.T0
        self.world.at(until, self.stop)
        said = wayland.Said(self.world)
        with mock.patch.object(time, "monotonic", lambda: self.world.now), redirect_stdout(said):
            try:
                linux.hold(linux.Portal(self.world, self.world, several=True), self.server,
                           self.token, interactive)
            except wayland.Killed:
                pass
        self.world.coming, self.world.listening, self.world.receivers = [], {}, {}
        return [(round(seconds, 2), answer) for seconds, answer in said.lines]

    def stop(self):
        self.world.signal(signal.SIGTERM)

    @staticmethod
    def granted(streams, there):
        return {"consent": "granted", "streams": streams, "screens": there}

    def allow(self, *screens, here=None):
        """A person chooses these screens in the dialog."""
        self.world.here = list(here or screens)
        self.world.chooses = screens
        self.assertEqual(self.hold(interactive=True),
                         [(0.03, self.granted(len(screens), len(self.world.here)))])
        return self.world.given[-1] or f"token {len(self.world.given)}"

    def test_each_set_of_screens_is_asked_for_once(self):
        alone, docked = self.allow(LAPTOP), self.allow(LAPTOP, DESK)
        self.assertEqual(self.world.given, ["", ""])
        for here, token in (([LAPTOP], alone), ([DESK, LAPTOP], docked), ([LAPTOP], alone),
                            ([LAPTOP, DESK, HALL], docked)):
            self.world.here = here
            [(_, said)] = self.hold()
            self.assertEqual((self.world.given[-1], said["screens"]), (token, len(here)))
        self.assertEqual(sorted(Permissions(self.token, True).kept()),
                         [([name(LAPTOP)], alone), ([name(LAPTOP), name(DESK)], docked)])

    def test_a_permission_is_not_used_up_without_its_screens(self):
        docked = self.allow(LAPTOP, DESK)
        self.world.here = [LAPTOP]
        self.world.requested.clear()
        self.world.at(20, self.world.change, LAPTOP, DESK)
        self.assertEqual(self.hold(), [(0, self.NEEDED), (20.03, self.granted(2, 2))])
        self.assertEqual(self.world.requested[0], 20)
        self.assertEqual(self.world.given[-1], docked)

    def test_a_screen_that_goes_before_the_desktop_has_the_permission_leaves_it_unspent(self):
        """On a busy computer the session for it can take seconds."""
        alone, docked = self.allow(LAPTOP), self.allow(LAPTOP, DESK)
        self.world.at(0.005, setattr, self.world, "here", [LAPTOP])
        self.assertEqual(self.hold(), [(0.04, self.granted(1, 1))])
        self.assertEqual(self.world.given, ["", "", alone])
        self.assertEqual(len(self.world.closed), 4)     # the session of the other set as well
        self.assertIn(([name(LAPTOP), name(DESK)], docked), Permissions(self.token, True).kept())

    def test_where_none_is_allowed_for_the_others_the_holder_waits_again(self):
        docked = self.allow(LAPTOP, DESK)
        self.world.at(0.005, setattr, self.world, "here", [LAPTOP])
        self.world.at(20, self.world.change, LAPTOP, DESK)
        self.assertEqual(self.hold(), [(0.01, self.NEEDED), (20.04, self.granted(2, 2))])
        self.assertEqual(self.world.given, ["", docked])

    def test_no_dialog_comes_for_a_screen_that_goes_right_after_the_first_look(self):
        docked, look = self.allow(LAPTOP, DESK), self.world.call_blocking

        def goes(*question, timeout):
            answer = look(*question, timeout=timeout)
            self.world.here = [LAPTOP]
            return answer
        with mock.patch.object(self.world, "call_blocking", goes):
            self.assertEqual(self.hold(), [(0.01, self.NEEDED)])
        self.assertEqual(self.world.given, [""])
        self.assertEqual(Permissions(self.token, True).kept(),
                         [([name(LAPTOP), name(DESK)], docked)])

    def test_a_desktop_that_does_not_tell_its_screens_is_given_no_permission_for_several(self):
        docked = self.allow(LAPTOP, DESK)
        self.world.at(0.005, setattr, self.world, "here", None)
        self.world.at(5, setattr, self.world, "here", [LAPTOP, DESK])
        self.assertEqual(self.hold(), [(0.01, self.NEEDED), (6.04, self.granted(2, 2))])
        self.assertEqual(self.world.given, ["", docked])

    def test_while_no_screen_is_on_none_lacks_a_permission(self):
        """A monitor on DisplayPort is gone for GNOME when somebody switches it off."""
        desk = self.allow(DESK)
        self.world.here = []
        self.world.at(9, self.world.change, LAPTOP)
        self.world.at(15, self.world.change)
        self.world.at(21, self.world.change, DESK)
        self.assertEqual(self.hold(), [
            (0, {"waiting": "dark"}), (10, self.NEEDED), (16, {"waiting": "dark"}),
            (22.03, self.granted(1, 1))])
        self.assertEqual(self.world.given, ["", desk])

    def test_a_screen_that_comes_is_recorded_where_that_was_allowed(self):
        """GNOME goes on with the share of the other one. So the holder ends it, as GNOME does
        where a screen goes, and the recorder opens the larger one."""
        self.allow(LAPTOP)
        self.allow(LAPTOP, DESK)
        self.world.here = [LAPTOP]
        self.world.at(10, self.world.change, LAPTOP, DESK)
        self.assertEqual(self.hold(), [(0.03, self.granted(1, 1)),
                                       (12, {"closed": True, "why": "displays"})])
        self.assertEqual(self.hold(), [(0.03, self.granted(2, 2))])

    def test_a_screen_that_was_not_allowed_is_told_when_it_comes_and_when_it_goes(self):
        """The share goes on with the other one, and the recorder can say that one is missing."""
        self.allow(LAPTOP)
        self.world.at(10, self.world.change, LAPTOP, DESK)
        self.world.at(15, self.world.change_displays)       # as when one gets another size
        self.world.at(20, self.world.change, LAPTOP)
        self.assertEqual(self.hold(), [(0.03, self.granted(1, 1)), (11, {"screens": 2}),
                                       (21, {"screens": 1})])

    def test_a_desktop_that_takes_long_to_tell_its_screens_was_not_stopped_by_the_person(self):
        """As on a busy computer. An end without a reason counts as the person's stop."""
        self.allow(LAPTOP)
        self.allow(LAPTOP, DESK)
        self.world.here = [LAPTOP]
        self.world.at(9, setattr, self.world, "slow", 1.9)
        self.world.at(10, self.world.change, LAPTOP, DESK)
        self.assertEqual(self.hold()[1], (13.9, {"closed": True, "why": "displays"}))

    def rearranged(self, here, ends):
        """GNOME has these screens from the second 10 on, and its word that the share has ended
        comes at the second `ends`. Returns why it ended."""
        self.world.at(10, setattr, self.world, "here", here)
        self.world.at(10, self.world.change_displays)
        self.world.at(ends, self.world.close_share)
        *_, (seconds, said) = self.hold(until=100)
        self.assertEqual((seconds, said["closed"]), (ends + 1, True))
        return said["why"]

    def test_the_word_of_an_end_can_come_late_where_a_recorded_screen_has_gone_or_moved(self):
        for here, shared in ([LAPTOP], (LAPTOP, DESK)), ([DESK, LAPTOP], (LAPTOP,)):
            for ends, why in (10.5, "displays"), (25, "displays"), (69.9, "displays"), (70.1, ""):
                with self.subTest(here=here, ends=ends):
                    self.setUp()
                    self.allow(*shared)
                    self.assertEqual(self.rearranged(here, ends), why)

    def test_a_change_that_leaves_the_recorded_screen_in_its_place_explains_two_seconds(self):
        for ends, why in (10.5, "displays"), (12, "displays"), (12.1, ""), (25, ""):
            with self.subTest(ends):
                self.setUp()
                self.allow(LAPTOP)
                self.assertEqual(self.rearranged([LAPTOP, DESK], ends), why)

    def test_a_desktop_with_another_answer_opens_its_share_all_the_same(self):
        self.allow(LAPTOP)
        for answer in (7,), (7, [], [("left", "top")], {}), (7, [], [(0, 0, 1.0, 0, True, [])], {}):
            with self.subTest(answer), mock.patch.object(
                    self.world, "call_blocking", lambda *_, timeout, answer=answer: answer):
                linux.Portal(self.world, self.world, several=True)
                self.assertEqual(linux.Portal(self.world, self.world, several=True).screens(), [])

    def test_a_desktop_that_does_not_tell_its_screens_after_a_change_is_asked_again(self):
        for tells, why in (12.5, ""), (24, "displays"):
            with self.subTest(tells):
                self.setUp()
                self.allow(LAPTOP)
                self.world.at(tells, setattr, self.world, "here", [LAPTOP, DESK])
                self.assertEqual(self.rearranged(None, 25), why)
        # What it said after an earlier change does not count for this one.
        self.setUp()
        self.allow(LAPTOP)
        self.world.at(5, self.world.change, LAPTOP, DESK)
        self.assertEqual(self.rearranged(None, 25), "displays")

    def test_one_that_was_never_allowed_changes_nothing(self):
        self.allow(LAPTOP)
        self.world.here = [LAPTOP]
        self.world.at(10, self.world.change, LAPTOP, DESK)
        self.assertEqual(self.hold(), [(0.03, self.granted(1, 1)), (11, {"screens": 2})])
        self.assertEqual(self.hold(), [(0.03, self.granted(1, 2))])
        # Nor while the share is open that the person has just allowed.
        self.world.here, self.world.chooses = [LAPTOP], (LAPTOP,)
        self.world.at(10, self.world.change, LAPTOP, DESK)
        self.assertEqual(self.hold(interactive=True),
                         [(0.03, self.granted(1, 1)), (11, {"screens": 2})])

    def test_a_share_that_gnome_ends_soon_after_a_change_has_that_for_its_reason(self):
        """The look for a larger set comes in between, and the reason is not known by then. An end
        without one would count as the person's stop."""
        self.allow(LAPTOP)
        self.allow(LAPTOP, DESK)
        self.world.at(9.5, setattr, self.world, "here", [LAPTOP])
        self.world.at(9.5, self.world.change_displays)
        self.world.at(10, self.world.close_share)
        self.assertEqual(self.hold()[1], (11, {"closed": True, "why": "displays"}))

    def test_a_share_ends_once_where_the_look_at_the_screens_and_gnome_both_end_it(self):
        """The look finds a permission for the screens that are there now and ends the share, and
        GNOME's word that it has ended comes right behind it. So it is where GNOME's shell has stood
        still for a moment: it answers the look when it ends the share. The reason is still looked
        for a second after the end. Without one the person would have stopped the recording."""
        for before, here in ([LAPTOP, DESK], [LAPTOP]), ([LAPTOP], [DESK, LAPTOP]):
            for later in 0.001, 0.5, 0.999:
                with self.subTest(here=here, later=later):
                    self.setUp()
                    self.allow(LAPTOP)
                    self.allow(LAPTOP, DESK)
                    self.world.here = before
                    self.world.at(9, setattr, self.world, "here", here)
                    self.world.at(9, self.world.change_displays)
                    self.world.at(10 + later, self.world.close_share)
                    self.assertEqual(self.hold()[1:], [(11, {"closed": True, "why": "displays"})])

    def test_a_screen_that_goes_leaves_the_permission_for_the_other_one(self):
        alone = self.allow(LAPTOP)
        self.allow(LAPTOP, DESK)
        self.world.at(10, self.world.change, LAPTOP)
        self.assertEqual(self.hold()[1], (11, {"closed": True, "why": "displays"}))
        self.assertEqual(self.hold(), [(0.03, self.granted(1, 1))])
        self.assertEqual(self.world.given[-1], alone)

    def test_a_dialog_that_nobody_answers_gives_way_to_a_permission_that_fits_as_well(self):
        alone, docked = self.allow(LAPTOP), self.allow(LAPTOP, DESK)
        del self.world.allowed[docked]
        self.assertEqual(self.hold(until=300), [(120.05, self.granted(1, 2))])
        self.assertEqual(self.world.given[-2:], [docked, alone])
        del self.world.allowed[alone]
        for _ in range(2):      # the last one brings the dialog each time
            self.assertEqual(self.hold(until=300), [(120.02, {"consent": "needed"})])
            self.assertEqual(self.world.given[-1], alone)

    def test_one_that_the_portal_refuses_gives_way_at_once(self):
        alone, docked = self.allow(LAPTOP), self.allow(LAPTOP, DESK)
        self.world.refused = [docked]
        with redirect_stderr(io.StringIO()):
            self.assertEqual(self.hold(), [(0.05, self.granted(1, 2))])
        self.assertEqual(self.world.given[-2:], [docked, alone])

    def test_a_desktop_that_opens_not_even_a_session_costs_no_permission(self):
        self.allow(LAPTOP)
        self.allow(LAPTOP, DESK)
        before = Permissions(self.token, True).kept()
        self.world.takes = {"CreateSession": 1000}
        self.assertEqual(self.hold(until=300), [(120, {"consent": "needed"})])
        self.assertEqual(Permissions(self.token, True).kept(), before)

    def test_the_permission_of_an_earlier_jobos_gets_its_screens(self):
        self.token.write_text("old")
        self.world.allowed["old"] = [LAPTOP]
        self.world.here = [DESK, LAPTOP]
        self.assertEqual(self.hold(), [(0.03, self.granted(1, 2))])
        self.assertEqual(Permissions(self.token, True).kept(), [([name(LAPTOP)], "old")])

    def test_after_a_no_no_permission_is_left(self):
        self.allow(LAPTOP)
        self.allow(LAPTOP, DESK)
        self.world.chooses = None
        self.assertEqual(self.hold(interactive=True), [(0.03, {"consent": "denied"})])
        self.assertEqual(list(self.token.parent.iterdir()), [])

    def test_a_desktop_that_does_not_tell_its_screens_is_asked_for_none_of_a_known_set(self):
        docked = self.allow(LAPTOP, DESK)
        self.world.here = None
        self.world.at(4, setattr, self.world, "here", [LAPTOP, DESK])
        self.assertEqual(self.hold(), [(0, self.NEEDED), (4.03, self.granted(2, 2))])
        self.assertEqual(self.world.given[-1], docked)


if __name__ == "__main__":
    unittest.main()
