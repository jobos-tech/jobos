"""`jobos update` and JobOS's icon, a third role beside the server and the recorder: it is ended
with them and started after them, and an icon that does not start is no failure of the update.

The account is that of `tests.care_update_support`. The icon that runs there is a stand-in like its
two other roles, on each of the three systems.
"""

import unittest
from unittest import mock

from jobos import autostart, files, update
from jobos.client import icon
from jobos.client.recorder import macos, macos_build
from tests.care_update_support import NEW, OLD, PIDS, SYSTEMS
from tests.test_care_update_another import OTHERS, Another
from tests.test_care_update_finish import BOTH, NEXT_LOGIN, Finishing
from tests.test_care_update_last_words import RECORDER_AT_LOGIN

ALL = ["end server", "end icon", "end client", "start client", "start server", "start icon"]
"""The recorder is ended last and started first, because nothing is recorded in between."""

STOPPED = "the recorder had stopped for 5 s, and the recording begins some seconds after its start"

LEFT_ALONE = ("The icon was left alone and goes on with the JobOS from before the update: macOS "
              "still asks whether JobOS may give notifications, at the top right of the screen, "
              "and that question goes for good with the icon. Once you have answered it, `jobos "
              "update --finish` starts the icon again from the installed JobOS.\n")


THERE_IS_ONE = ("JobOS has an icon now. It does not run, so nobody tells you when the recording "
                "stops. `jobos client icon on` starts it.\n")


class WithAnIcon(Finishing):
    """An account that has the icon too, whose notifications macOS allows."""

    def setUp(self):
        super().setUp()
        self.notifications = "allowed"
        for change in (mock.patch.dict(icon._FACES, dict.fromkeys(SYSTEMS)),
                       mock.patch.dict(PIDS, {"icon": 5_004_713}),
                       mock.patch.object(icon, "stop", self.stop_icon)):
            change.start()
            self.addCleanup(change.stop)

    def set_up(self, by="entry", jobos=OLD, entry=True):
        super().set_up(by, jobos, entry)
        if entry:
            self.entry("icon")
        self.starts("icon", by, jobos)

    def starts(self, role, by="entry", jobos=None):
        super().starts(role, by, jobos)
        if role == "icon":
            self.notes()

    def forget_icon(self):
        """Neither its entry nor its process is there any more."""
        self.ends("icon")
        if self.system == "win32":
            del self.registry.keys[autostart.RUN_KEY][autostart._way("icon").name]
        else:
            files.remove(autostart._way("icon").path)

    def notes(self):
        """The icon says how macOS stands on its notifications."""
        note = self.told_by("icon")
        files.write_json(note, {**files.read_json(note), "notifications": self.notifications})

    def forget(self):
        self.ends("icon")
        if self.system != "win32":
            files.remove(autostart._way("icon").path)
        super().forget()

    def stop_icon(self, dirs):
        """As the icon on Windows is asked to end."""
        if "icon" in self.roles:
            self.end("icon")
        return "icon" not in self.roles

    def of_the_icon(self):
        """The command, which has to come to its end although it had to say something of the icon.
        Returns its output and its errors."""
        code, out, err = self.run_command("--finish")
        self.assertEqual(code, 0)
        self.assertIsNone(self.journal(), "the journal is still there")
        return out, err


class EndsAndStarts(WithAnIcon):
    def test_an_update_ends_the_icon_and_starts_it_again(self):
        for system in SYSTEMS:
            with self.on(system):
                self.updated()
                out = self.finish()
                self.assertEqual(self.events, ALL)
                self.assertEqual(self.roles, dict.fromkeys(("server", "client", "icon"), "entry"))
                self.assertEqual(files.read_json(self.told_by("icon"))["jobos"], NEW)
                self.assertEqual(out, (
                    f"Installed: JobOS {NEW}, in the place of {OLD}.\n"
                    "The server, the recorder and the icon were started again from the installed "
                    f"JobOS ({STOPPED}).\n"
                    f"Up to date already: {self.how('server')}, {self.how('client')} and "
                    f"{self.how('icon')}.\n"))
                self.forget()

    def test_the_person_is_told_before_which_roles_that_are(self):
        for roles, said in (
                (("server", "client", "icon"),
                 "The server, the recorder and the icon run and were started by their entries; all "
                 "are started again after the update, and the recorder stops for a moment."),
                (("client", "icon"),
                 "The recorder and the icon run and were started by their entries; both are "
                 "started again after the update, and the recorder stops for a moment."),
                (("server", "icon"),
                 "The server and the icon run and were started by their entries; both are started "
                 "again after the update."),
                (("icon",),
                 "The icon runs and was started by its entry; it is started again after the "
                 "update.")):
            with self.subTest(roles):
                for role in roles:
                    self.entry(role)
                    self.starts(role)
                self.assertEqual(update._plan(update.look(self.dirs)),
                                 f"JobOS {OLD} is installed. {said}")
                self.forget()

    def test_it_alone_is_started_again(self):
        self.entry("icon")
        self.starts("icon", jobos=OLD)
        self.first_half()
        self.assertIn("\nThe icon was started again from the installed JobOS.\n", self.finish())
        self.assertEqual(self.events, ["end icon", "start icon"])

    def test_the_window_of_windows_waits_for_its_end_too(self):
        """uv can replace no program that runs, and the recorder is ended last there as well."""
        self.system = "win32"
        self.set_up()
        found = update.look(self.dirs)
        self.assertIsNone(update._hindrance(found, False), "what it has started belongs to it")
        journal = update._begin(self.dirs, found, found.by_entry)
        with mock.patch.object(update, "program", lambda name, path=None: [name]), \
                mock.patch.object(update, "_open_window"), \
                mock.patch.object(update, "_has_begun", return_value=True):
            self.assertEqual(update._in_a_window(self.dirs, found, journal), 0)
        self.assertEqual((self.events, self.roles), (ALL[:3], {}))
        self.assertEqual(set(self.journal()["ends"]), {"server", "client", "icon"})

    def test_one_that_the_next_login_does_not_start_is_named_with_its_own_command(self):
        self.updated()
        self.enabled.discard("icon")
        self.assertIn("\nThe icon does not start when you log in: its entry is switched off. "
                      "`jobos client icon on` switches it on again.\n", self.finish())

    def test_one_of_the_installed_jobos_is_left(self):
        for system in SYSTEMS:
            with self.on(system):
                self.set_up(jobos=NEW)
                self.first_half()
                self.assertIn("Up to date already: ", out := self.finish())
                self.assertIn("the server, the recorder and the icon.\n", out)
                self.assertEqual(self.events, [])
                self.forget()

    def test_one_that_a_person_started_is_left_and_named(self):
        """Its terminal is theirs. No icon of a Mac is one of these."""
        self.starts("icon", by="hand", jobos=OLD)
        self.first_half()
        self.assertIn(f"The icon was started by hand and goes on with JobOS {OLD}. To start it "
                      "again from the installed one, end it with Ctrl-C in its terminal, then "
                      "`jobos client icon run`.\n", self.finish())
        self.assertEqual(self.events, [])

    def test_one_that_does_not_run_is_not_started(self):
        self.entry("icon")
        self.assertIn("The icon does not run, and the update does not start it.",
                      update._plan(update.look(self.dirs)))
        self.first_half()
        self.assertNotIn("started", self.finish())
        self.assertEqual(self.events, [])

    def test_its_entry_is_written_anew(self):
        self.entry("icon", text="the entry of an older JobOS\n")
        self.first_half()
        self.assertIn("The systemd user unit jobos-icon.service was not as this JobOS writes it, "
                      "and was written anew.\n", self.finish())
        self.assertEqual(self.written("icon"), autostart._way("icon").text().encode())


class WithoutOne(WithAnIcon):
    """A person who has JobOS from before there was an icon, or has switched it off. An update
    installs no entry, which would have macOS ask in the middle of it."""

    def test_the_last_line_says_that_there_is_one_and_nothing_starts_it(self):
        for system in SYSTEMS:
            with self.on(system):
                Finishing.set_up(self)
                self.first_half()
                out = self.finish()
                self.assertTrue(out.endswith(f".\n{THERE_IS_ONE}"), out)
                self.assertNotIn("icon", out.removesuffix(THERE_IS_ONE))
                self.assertEqual((self.events, self.written("icon")), (BOTH, None))
                self.events.clear()
                self.assertTrue(self.finish().endswith(f".\n{THERE_IS_ONE}"), "nothing is newer")
                self.assertEqual(self.events, [])
                self.forget()

    def test_a_recorder_that_does_not_run_has_the_last_word_all_the_same(self):
        """Without an icon everything is recorded, and without a recorder nothing."""
        self.entry("server")
        self.entry("client")
        self.starts("server")
        out = self.finish()
        self.assertTrue(out.endswith(f".\n{THERE_IS_ONE}{RECORDER_AT_LOGIN}"), out)

    def test_nothing_is_said_where_the_recorder_does_not_start_at_login(self):
        """On a computer that is a server and nothing else, and beside a recorder that a person
        starts when they want one."""
        self.entry("server")
        self.starts("server")
        self.first_half()
        self.assertNotIn("icon", self.finish())
        self.starts("client", by="hand")
        self.assertNotIn("icon", self.finish())

    def test_nothing_is_said_where_there_is_one_already(self):
        """Its entry is there and it does not run, or it runs and a person has started it."""
        Finishing.set_up(self)
        self.entry("icon")
        self.first_half()
        self.assertNotIn(THERE_IS_ONE, self.finish())
        self.forget_icon()
        self.starts("icon", by="hand")
        self.assertNotIn(THERE_IS_ONE, self.finish())

    def test_an_update_that_is_not_finished_does_not_end_with_it(self):
        """What has failed is to be read last."""
        Finishing.set_up(self)
        self.first_half()
        self.falls.add("server")
        out, err = self.fails()
        self.assertNotIn("icon", out + err)

    def test_a_system_without_a_face_has_no_word_of_it(self):
        Finishing.set_up(self)
        self.first_half()
        with mock.patch.dict(icon._FACES, clear=True):
            self.assertNotIn("icon", self.finish())


class Fails(WithAnIcon):
    def test_an_icon_that_does_not_start_is_said_and_fails_nothing(self):
        for system in SYSTEMS:
            with self.on(system):
                self.updated()
                self.falls.add("icon")
                out, err = self.of_the_icon()
                self.assertEqual(err, (
                    "jobos: the icon was not started again: it ended right after its start. "
                    f"{autostart._way('icon').printed()}{NEXT_LOGIN}\n"))
                self.assertIn("The server and the recorder were started again from the installed "
                              f"JobOS ({STOPPED}).\n", out)
                self.forget()

    def test_an_entry_that_cannot_be_written_anew_fails_nothing_either(self):
        self.entry("icon", text="the entry of an older JobOS\n")
        self.starts("icon", jobos=OLD)
        self.first_half()
        self.refuses["daemon-reload"] = "Access denied"
        _, err = self.of_the_icon()
        self.assertEqual(err, (
            "jobos: the systemd user unit jobos-icon.service could not be brought up to date: "
            "`systemctl --user daemon-reload` failed: Access denied.\n"))
        self.assertEqual(self.events, ["end icon", "start icon"])

    def test_one_that_is_slow_is_said_to_be(self):
        self.updated()
        self.slow.add("icon")
        self.assertIn(f"The icon was started again and had not come up within "
                      f"{autostart.STARTED_SECONDS} seconds. `jobos client icon status` says later "
                      "whether it runs.\n", self.finish())

    def test_one_that_was_switched_off_while_it_was_ended_is_not_started(self):
        self.updated()
        journal = self.journal()
        files.write_json(update.journal_file(self.dirs),
                         {**journal, "ends": {**journal["ends"], "icon": self.now}})
        self.forget_icon()
        out = self.finish()
        self.assertIn("The icon was ended by the update, and nothing starts it at login any more. "
                      "So it was not started: `jobos client icon on` starts it.\n", out)
        self.assertNotIn(THERE_IS_ONE, out)
        self.assertNotIn("start icon", self.events)

    def test_one_that_does_not_end_is_a_failure_as_of_any_role(self):
        """It goes on with the older JobOS, and on Windows it keeps that from being replaced."""
        self.updated()
        self.deaf.add("icon")
        _, err = self.fails()
        self.assertEqual(err, "jobos: the icon could not be ended: it was told to end, and still "
                              "runs.\n")
        self.assertEqual(self.events, [step for step in ALL if step != "start icon"])

    def test_a_journal_that_stays_for_another_reason_has_it_started_later(self):
        self.updated()
        self.falls |= {"icon", "server"}
        _, err = self.fails()
        self.assertIn("jobos: the icon was not started again: ", err)
        self.assertEqual(set(self.journal()["ends"]), {"server", "icon"})
        self.falls.clear()
        self.events.clear()
        self.assertIn("The server and the icon were started again from the installed JobOS.\n",
                      self.finish())
        self.assertEqual(self.events, ["start server", "start icon"])

    def test_an_update_that_is_broken_off_names_it(self):
        self.updated()
        with mock.patch.object(update, "_start", side_effect=KeyboardInterrupt):
            code, _, err = self.run_command("--finish")
        self.assertEqual((code, err), (1, (
            "\njobos: the update was broken off, and the server, the recorder and the icon did not "
            "start again. `jobos update --finish` goes on from there.\n")))


class TheQuestion(WithAnIcon):
    """macOS asks about the notifications once. Where the application ends before the answer, that
    counts as a no, and nothing is asked again."""

    def setUp(self):
        super().setUp()
        self.system, self.notifications = "darwin", "asked"

    def test_an_icon_whose_question_is_open_goes_on_until_it_is_answered(self):
        self.updated()
        out = self.finish()
        self.assertEqual((self.events, self.roles["icon"]), (BOTH, "entry"))
        self.assertEqual(out, (
            f"Installed: JobOS {NEW}, in the place of {OLD}.\n"
            "The server and the recorder were started again from the installed JobOS "
            f"({STOPPED}).\n{LEFT_ALONE}"
            f"Up to date already: {self.how('server')}, {self.how('client')} and "
            f"{self.how('icon')}.\n"))
        self.events.clear()
        for answer in ("allowed", "refused"):
            with self.subTest(answer):
                self.notifications = answer
                self.starts("icon", jobos=OLD)
                self.assertNotIn("left alone", self.finish())
                self.assertEqual(self.events, ["end icon", "start icon"])
                self.events.clear()

    def test_nobody_is_told_before_that_it_is_started_again(self):
        self.set_up()
        said = update._plan(update.look(self.dirs))
        self.assertIn("The server and the recorder run and were started by their entries; both "
                      "are", said)
        self.assertNotIn("icon", said)

    def test_one_of_the_installed_jobos_is_up_to_date(self):
        self.set_up(jobos=NEW)
        self.first_half()
        out = self.finish()
        self.assertNotIn("left alone", out)
        self.assertIn("the recorder and the icon.\n", out)

    def test_one_that_was_killed_asks_nothing_any_more(self):
        self.updated()
        self.ends("icon")
        self.assertNotIn("left alone", self.finish())


class TheBuild(WithAnIcon):
    """The icon runs as the helper application, which is not replaced under it."""

    def setUp(self):
        super().setUp()
        self.system = "darwin"
        self.program = self.home / "Applications" / "JobOS.app" / macos.PROGRAM
        self.program.parent.mkdir(parents=True)
        self.program.write_text("an older build", encoding="utf-8")
        for change in (mock.patch.object(update, "_can_build", lambda: True),
                       mock.patch.object(macos_build, "_command", self.build),
                       mock.patch.object(macos, "allowed", lambda app: {"screen": True})):
            change.start()
            self.addCleanup(change.stop)

    def build(self, args, ask):
        self.events.append("build")
        self.program.write_text("a build", encoding="utf-8")
        return 0

    def test_it_is_ended_before_the_application_is_built_again_and_started_last(self):
        self.updated()
        self.finish()
        self.assertEqual(self.events, ["end server", "end icon", "end client", "start server",
                                       "build", "start client", "start icon"])

    def test_one_of_the_installed_jobos_is_ended_for_the_build_as_well(self):
        self.set_up(jobos=NEW)
        self.first_half()
        self.finish()
        self.assertEqual(self.events, ["end icon", "end client", "build", "start client",
                                       "start icon"])

    def test_without_a_build_it_is_not_ended_for_one(self):
        """The application is not replaced beside a recorder that a person started."""
        self.entry("icon")
        self.installed = NEW
        self.starts("icon")
        self.starts("client", by="hand")
        self.assertIn("it is not replaced while a recorder runs", self.finish())
        self.assertEqual(self.events, [])

    def test_one_whose_question_is_open_is_left_alone_and_said_to_be(self):
        self.notifications = "asked"
        self.set_up(jobos=NEW)
        self.first_half()
        self.assertIn(LEFT_ALONE, self.finish())
        self.assertEqual(self.events, ["end client", "build", "start client"])


class ByHandOnWindows(WithAnIcon):
    def test_the_person_is_told_how_it_ends(self):
        self.system = "win32"
        self.starts("icon", by="hand", jobos=OLD)
        said = update._hindrance(update.look(self.dirs), False)
        self.assertIn("from the directory of JobOS runs: the icon, which was started by hand. "
                      "Nothing was changed. Ctrl-C in its terminal ends the icon. Then run `jobos "
                      "update` again. Once its window asks for Enter, `jobos client icon run` "
                      "starts the icon again.", said)


class NoIconHere(WithAnIcon):
    def test_a_system_without_a_face_knows_no_icon(self):
        self.set_up()
        found = update.look(self.dirs)
        update._begin(self.dirs, found, found.by_entry)
        self.assertIn("icon", update.read_journal(self.dirs)["ends"])
        with mock.patch.dict(icon._FACES, clear=True):
            self.assertEqual(list(update.look(self.dirs).roles), ["server", "client"])
            self.assertEqual(set(update.read_journal(self.dirs)["ends"]), {"server", "client"})
            self.installed = NEW
            self.assertNotIn("icon", self.finish())
        self.assertEqual(self.events, BOTH)


class OfAnotherJobOS(WithAnIcon, Another):
    """The account has another JobOS, which has the entry for the icon or for the recorder."""

    def test_its_icon_is_left_and_the_line_that_takes_it_over_is_named(self):
        for system in SYSTEMS:
            with self.on(system):
                for role in autostart.ROLES:
                    self.entry(role)
                    self.starts(role, jobos=OLD)
                self.has("icon")
                self.first_half()
                self.assertIn(
                    "The entry for the icon starts another JobOS, that of "
                    f"{self.python_of_the_entry()}, so the update leaves the icon as it is. `jobos "
                    "client icon on` of this JobOS takes it over.\n", self.finish())
                self.assertEqual(self.events, BOTH)
                self.assertEqual(files.read_json(self.told_by("icon"))["jobos"], OTHERS)
                self.forget()

    def test_nobody_is_told_of_the_icon_where_the_recorder_is_the_other_ones(self):
        """This JobOS's icon would show a recorder that is not its own."""
        self.has("client")
        self.assertNotIn(THERE_IS_ONE, self.finish())


if __name__ == "__main__":
    unittest.main()
