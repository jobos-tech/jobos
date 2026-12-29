"""`jobos uninstall`: what lies outside JobOS's three directories and is shared by every JobOS of
the account: the reader's side in Chrome, a Mac's application, and beside them the agents."""

import itertools
import json
import os
import shutil
import unittest
from unittest import mock

from jobos import files, hermes, paths, uninstall
from tests.care_uninstall_support import Computer, listing


class Shared(Computer):
    """One home, beside which another one can appear."""

    def another_home(self):
        """A JobOS in another directory, of which the server runs."""
        elsewhere = paths.dirs({"JOBOS_HOME": str(self.tmp / "another")})
        return [uninstall.Process(11, 1, "server", elsewhere)]

    FOR_IT = "the JobOS in {} (its server runs)"

    def for_it(self):
        return self.FOR_IT.format(self.tmp / "another")

    def removal(self, step, *more, appears=False):
        """What one step notes. With `appears` the other home is there once the look is over."""
        plan, report = uninstall.look(self.dirs), uninstall.Report()
        if appears:
            self.assertEqual(plan.sharing, "")
            self.listed = self.another_home()
        step(plan, report, *more)
        return report


class Agents(Shared):
    def step(self):
        plan, report = uninstall.look(self.dirs), uninstall.Report()
        self.terminal = mock.Mock()
        uninstall._leave_agents(plan, report, self.terminal)
        return report

    def state(self, home):
        """What of JobOS and of the person's an agent has."""
        plugins = json.loads((home / "settings.json").read_text(encoding="utf-8"))["plugins"]
        jobs = json.loads((home / "cron.json").read_text(encoding="utf-8"))
        return (plugins["enabled"], sorted(plugins["entries"]), [job["name"] for job in jobs],
                (home / "plugins" / "jobos").exists())

    GONE = (["another"], [], ["backup"], False)

    def test_without_the_command_the_plugin_stays_where_the_account_has_another_jobos(self):
        """Its settings tell whose it is, and `hermes` reads them."""
        home, listed = self.agent(), hermes.agents_file(self.dirs)
        self.listed = self.another_home()
        said = (f"The plugin stays in the Hermes agent at {home}: the `hermes` command was not "
                "found, and without it nothing tells whether the plugin is for this JobOS or for "
                f"{self.for_it()}. Once the command is there, `jobos uninstall` takes out what is "
                "for this one.")
        command, self.hermes, before = self.hermes, None, listing(home)
        plan = uninstall.look(self.dirs)
        self.assertIn(said, plan.notes)
        self.assertNotIn("the plugin of", str(plan.removed))
        report = self.step()
        self.assertEqual((report.removed, report.left, report.needed), ([], [said], [listed]))
        self.assertEqual(listing(home), before)
        self.uninstall("--yes", "--delete-data")
        self.assertEqual(listing(home), before)
        self.assertEqual(len(hermes.known_agents(self.dirs)), 1, "the next run finds it")
        self.hermes = command
        self.step()
        self.assertEqual(self.state(home), self.GONE)

    def test_without_the_command_the_files_go_where_there_is_no_other_jobos(self):
        home, self.hermes = self.agent(), None
        report = self.step()
        self.assertFalse((home / "plugins" / "jobos").exists())
        self.assertEqual(len(report.removed), 1)
        self.assertTrue(report.left[0].startswith("The `hermes` command was not found. "))

    def test_a_jobos_that_was_set_up_meanwhile_keeps_the_plugin_too(self):
        home, self.hermes = self.agent(), None
        report = self.removal(uninstall._leave_agents, mock.Mock(), appears=True)
        self.assertTrue((home / "plugins" / "jobos" / "plugin.yaml").exists())
        self.assertEqual((report.removed, len(report.left)), ([], 1))

    @unittest.skipUnless(os.name == "posix", "makes a link")
    def test_the_plugin_of_another_jobos_stays_in_each_spelling_of_its_home(self):
        """One that is on the list all the same is told of and taken off it. One that is not is
        nowhere named."""
        (self.tmp / "disk").mkdir()
        os.symlink(self.tmp / "disk", self.tmp / "way")
        for name, listed in itertools.product(("way", "disk"), (True, False)):
            with self.subTest(name, listed=listed):
                with self.copy(self.tmp / name / "home"):
                    home = self.agent()
                    names = hermes.own_files(self.dirs)["token_file"]
                own = hermes.agents_file(self.dirs)
                on_it = {"home": str(home), "profile": None, "job": "acme"}
                files.write_json(own, [on_it] if listed else [])
                before = self.state(home)
                _, out, _ = self.uninstall("--yes")
                self.assertEqual((self.state(home), hermes.known_agents(self.dirs)), (before, []))
                said = (f"The Hermes agent at {home} works for another JobOS: its settings name "
                        f"{names}. Nothing was removed from it.")
                self.assertEqual((said in out, str(home) in out), (listed, listed))

    def test_the_plugin_leaves_each_agent_and_nothing_else_does(self):
        homes = [self.agent(), self.agent(self.agents / "profiles" / "acme-agent", "acme-agent")]
        beside = [self.neighbor(home / "plugins" / "jobos") for home in homes]
        report = self.step()
        self.assertEqual(report.needed, [])
        self.assertEqual([self.state(home) for home in homes], [self.GONE, self.GONE])
        self.whole(*beside)
        self.assertEqual(hermes.known_agents(self.dirs), [])
        self.assertTrue(hermes.agents_file(self.dirs).exists(), "it is asked about")
        self.assertEqual((len(report.removed), report.left), (8, []))
        self.assertEqual([call.args[0] for call in self.terminal.say.mock_calls], [
            f"Taking the plugin out of the Hermes agent at {home}." for home in homes])

    def test_an_agent_for_which_a_step_failed_is_named_and_stays_on_the_list(self):
        first, second = self.agent(), self.agent(self.agents / "profiles" / "acme-agent",
                                                 "acme-agent")
        with mock.patch.dict(os.environ, {"FAKE_HERMES_FAILS": "cron remove"}):
            report = self.step()
        self.assertEqual(report.needed, [hermes.agents_file(self.dirs)] * 2)
        self.assertEqual([agent["home"] for agent in hermes.known_agents(self.dirs)],
                         [str(first), str(second)])
        self.assertEqual([said.rpartition("Once that")[2] for said in report.left], [
            " is put right, `jobos uninstall` or `jobos hermes remove` goes on with it.",
            " is put right, `jobos uninstall` or `jobos hermes remove --profile acme-agent` goes "
            "on with it."])
        self.assertTrue(report.left[0].startswith(
            f"The daily job `jobos-evening` of the Hermes agent at {first} is still there: "))
        report = self.step()
        self.assertEqual((report.left, self.state(first)), ([], self.GONE))

    def test_the_list_that_is_made_for_a_moment_leaves_no_directory_behind(self):
        """Its directory was not there. Where a role keeps its files, no later step looks for a
        directory that is empty."""
        home = self.agent()
        shutil.rmtree(self.dirs.config)
        report = self.step()
        self.assertEqual((report.needed, report.left, self.state(home)), ([], [], self.GONE))
        self.assertFalse(self.dirs.config.exists())

    def test_an_agent_that_is_not_on_the_list_is_reached_too(self):
        home = self.agent()
        hermes.agents_file(self.dirs).unlink()
        self.assertEqual(self.step().left, [])
        self.assertEqual(self.state(home), self.GONE)
        self.assertFalse(hermes.agents_file(self.dirs).exists(), "the command made it for a moment")

    def test_an_agent_that_is_not_on_the_list_is_written_onto_it_before_anything_is_done(self):
        """Its settings can be gone when a later step fails, and nothing else tells that the agent
        had the plugin."""
        home = self.agent()
        hermes.agents_file(self.dirs).unlink()
        asked, remove = [], hermes.remove

        def removes(dirs, agent):
            asked.append(hermes.known_agents(dirs))
            return remove(dirs, agent)

        with mock.patch.dict(os.environ, {"FAKE_HERMES_FAILS": "cron remove"}), \
                mock.patch.object(hermes, "remove", removes):
            self.assertEqual(len(self.step().left), 1)
        self.assertEqual([[agent["home"] for agent in listed] for listed in asked], [[str(home)]])
        report = self.step()
        self.assertEqual((report.left, self.state(home)), ([], self.GONE))

    def test_a_list_that_is_damaged_is_not_written_and_stays(self):
        home, path = self.agent(), hermes.agents_file(self.dirs)
        for held in ("{", "{}", "7", '["x"]', '[{"home": "somewhere"}]'):
            with self.subTest(held):
                self.agent()
                path.write_text(held, encoding="utf-8")
                self.assertEqual([agent["home"] for agent in uninstall.look(self.dirs).agents],
                                 [str(home)], "the one that `hermes` uses is found without it")
                self.assertEqual(self.step().needed, [path])
                self.assertEqual(path.read_text(encoding="utf-8"), held)

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_a_link_to_the_list_keeps_the_plugin_and_is_said_before(self):
        home, path = self.agent(), hermes.agents_file(self.dirs)
        before, there = self.state(home), self.tmp / "agents of mine.json"
        path.rename(there)
        os.symlink(there, path)
        held, plan = there.read_bytes(), uninstall.look(self.dirs)
        said = (f"The plugin stays in the Hermes agent at {home}: taking it out changes JobOS's "
                f"list of agents, and {path} is a link. `jobos hermes remove` takes it out.")
        self.assertIn(said, plan.notes)
        self.assertNotIn("the plugin of the Hermes agent", str(plan.removed))
        self.assertEqual(self.step().left, [said])
        self.assertEqual((self.state(home), there.read_bytes(), path.is_symlink()),
                         (before, held, True))
        there.write_text("[]", encoding="utf-8")
        self.hermes = None
        self.assertNotIn("The plugin stays", str(uninstall.look(self.dirs).notes))


if __name__ == "__main__":
    unittest.main()
