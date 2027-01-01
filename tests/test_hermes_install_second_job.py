"""`jobos hermes install` for an agent that works for another job already: what the person is asked
before the agent changes, what is said where nobody can be asked, and how a second job gets an
agent of its own. With the stand-in for the `hermes` command that `tests/test_hermes_install.py`
has."""

import contextlib
import io
import json
import unittest
from unittest import mock

from jobos import cli, connect, files, hermes
from jobos.server import run
from jobos.server.store import Store
from tests.test_hermes_install_records import Records

ITS_OWN = ["  hermes profile create globex", "  jobos hermes install globex --profile globex"]
"""The two commands that give the second job an agent of its own."""


class Second(Records):
    """An agent that works for Acme Ltd, on a server that has the job Globex too. That it writes no
    records is settled, so nothing is asked about these."""

    def setUp(self):
        super().setUp()
        self.add("globex", "Globex")
        self.assertEqual(self.run_command("hermes", "install", "acme", "--records", "off")[0], 0)
        self.before = self.stands()

    def add(self, *job):
        store = Store(run.store_path(self.dirs))
        store.add_job(*job)
        store.close()

    def stands(self):
        """What an install changes: the settings, the plugins that are on and JobOS's list."""
        return self.set_to(), (self.root / "enabled.json").read_text(), self.works_for()

    def works_for(self):
        return {agent["profile"]: agent["job"] for agent in hermes.known_agents(self.dirs)}

    def lists_agents(self, *agents):
        """Have JobOS's list name these agents, each by its home, its name and its job."""
        files.write_json(hermes.agents_file(self.dirs), [
            {"home": str(home), "profile": name, "job": job} for home, name, job in agents])

    def is_set_to(self, job, **more):
        """Have the agent's settings name this job, as Hermes's own command leaves them."""
        kept = {"job": job} | more
        (self.root / "set.json").write_text(json.dumps(
            {f"{hermes.ENTRY}.settings.{key}": value for key, value in kept.items()}))

    def types(self, job, *words, answers=()):
        """An install at a terminal, with these answers: its status and the lines it prints."""
        with self.person(*answers) as person, contextlib.chdir(self.tmp), \
                contextlib.redirect_stdout(self.screen), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            code = cli.main(["hermes", "install", job, *words])
        self.assertEqual((err.getvalue(), person.answers), ("", []), "a question was not asked")
        self.asked = person.asked
        return code, self.screen.getvalue().splitlines()

    def runs(self, job, *words):
        """The lines of an install where nobody can be asked."""
        code, out, err = self.run_command("hermes", "install", job, *words)
        self.assertEqual((code, err), (0, ""))
        return out.splitlines()

    def says_nothing(self, job="globex"):
        """No word of another job, at a terminal and without one, from the same beginning."""
        kept = {path: path.read_bytes() for path in (
            self.root / "set.json", hermes.agents_file(self.dirs))}
        for runs in (self.types, self.runs):
            for path, content in kept.items():
                path.write_bytes(content)
            printed = " ".join(map(str, runs(job)))
            self.assertNotIn("profile create", printed)
            self.assertNotIn("no agent has", printed)
        self.assertEqual(self.asked, [])


class AtATerminal(Second):
    def test_it_says_for_whom_the_agent_works_and_enter_leaves_it_there(self):
        code, printed = self.types("globex", answers=[""])
        self.assertEqual((code, self.asked), (1, ["Your choice [2]: "]))
        self.assertEqual("\n".join(printed), "\n".join([
            "", f"The Hermes agent at {self.root} works for Acme Ltd, and an agent works for one "
            "job. If it changes to Globex, no agent has Acme Ltd any more: nobody answers "
            "questions about it then, and nobody writes its records. After a No two lines say how "
            "Globex gets an agent of its own.",
            "Shall this agent change to Globex?", "  1  Yes.", "  2  No.",
            "Nothing was changed. This gives Globex an agent of its own:", *ITS_OWN]))
        self.assertEqual(self.stands(), self.before)

    def test_the_two_commands_work_and_each_job_has_its_agent(self):
        self.types("globex", answers=[""])
        (self.root / "profiles" / "globex").mkdir()         # as the first one makes it
        self.assertNotIn("Acme Ltd", " ".join(self.runs("globex", "--profile", "globex")))
        self.assertEqual(self.works_for(), {None: "acme", "globex": "globex"})

    def test_a_yes_changes_it_and_no_more_is_said_of_it(self):
        code, printed = self.types("globex", answers=["1"])
        self.assertEqual((code, self.works_for()), (0, {None: "globex"}))
        self.assertNotIn("Acme Ltd", " ".join(printed[printed.index("  2  No."):]))

    def test_it_is_asked_before_anything_else(self):
        """Before the question about the records, and before a place is refused."""
        self.is_set_to("acme")
        self.assertEqual(self.types("globex", answers=["2"])[0], 1)
        self.types("globex", "--deliver", "telegram:777", answers=["2"])
        _, printed = self.types("globex", answers=["1", ""])
        self.assertLess(printed.index("Shall this agent change to Globex?"),
                        printed.index("Shall it write them?"))

    def test_whoever_does_not_answer_has_changed_nothing(self):
        code, printed = self.types("globex", answers=[EOFError()])
        self.assertEqual((code, printed[-2:]), (1, ITS_OWN))
        with self.person(KeyboardInterrupt()), contextlib.chdir(self.tmp), \
                contextlib.redirect_stdout(self.screen), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(cli.main(["hermes", "install", "globex"]), 130)
        self.assertEqual(err.getvalue(), "\njobos: ended by Ctrl-C, before it was done.\n")
        self.assertEqual(self.stands(), self.before)


class WithoutATerminal(Second):
    def test_it_goes_on_and_its_last_lines_say_which_job_has_no_agent_any_more(self):
        printed = self.runs("globex")
        self.assertEqual(self.works_for(), {None: "globex"})
        self.assertEqual(printed[-3:], [
            "This agent worked for Acme Ltd until now, and no agent has that job any more. This "
            "gives Acme Ltd an agent of its own:", "  hermes profile create acme",
            "  jobos hermes install acme --profile acme"])

    def test_they_stand_behind_what_the_agent_lacks(self):
        self.answers_with(None)
        printed = self.runs("globex")
        self.assertIn("jobos hermes sign-in", printed[-4])
        self.assertEqual(printed[-1], "  jobos hermes install acme --profile acme")

    def test_an_install_that_fails_says_nothing_of_it(self):
        with mock.patch.dict("os.environ", {"FAKE_HERMES_FAILS": "plugins enable"}):
            code, out, err = self.run_command("hermes", "install", "globex")
        self.assertEqual((code, out), (1, ""))
        self.assertNotIn("Acme Ltd", err)
        with self.subTest("and the next one, which goes on from there, does"):
            self.assertEqual(self.set_to()["job"], "globex")
            self.assertIn("worked for Acme Ltd until now", self.runs("globex")[-3])


class WhichJob(Second):
    def test_the_same_job_again_is_nothing_to_ask(self):
        self.says_nothing("acme")

    def test_an_agent_that_had_no_job_is_not_asked_about(self):
        self.assertNotIn("until now", " ".join(self.runs("globex", "--profile", "acme-agent")))

    def test_another_agent_that_has_the_old_job_as_well_is_enough(self):
        other = self.root / "profiles" / "acme-agent"
        self.lists_agents((other, "acme-agent", "acme"), (self.root, None, "acme"))
        self.says_nothing()

    def test_one_whose_home_is_gone_has_no_job(self):
        self.lists_agents((self.root / "profiles" / "gone", "gone", "acme"),
                          (self.root, None, "acme"))
        self.assertEqual(self.types("globex", answers=[""])[0], 1)

    def test_an_agent_that_is_no_hermes_is_enough_too(self):
        entries = [connect.Entry("codex", "globex", "/x", {})]
        with mock.patch.object(connect, "entries", lambda dirs: entries):
            self.assertEqual(self.types("globex", answers=[""])[0], 1, "it has the new job alone")
            entries[0] = connect.Entry("codex", "acme", "/x", {})
            self.says_nothing()

    def test_a_job_that_the_server_no_longer_has_is_not_named(self):
        self.lists_agents((self.root, None, "initech"))
        self.is_set_to("initech", records=False)
        self.says_nothing()

    def test_the_agent_is_known_by_its_home_however_that_is_spelled(self):
        self.lists_agents((self.root / "profiles" / "..", None, "acme"))
        self.says_nothing("acme")
        self.lists_agents((self.root / "profiles" / "..", None, "acme"))
        (self.root / "set.json").unlink()
        self.assertEqual(self.types("globex", answers=[""])[0], 1)

    def test_its_settings_count_for_more_than_the_list(self):
        """`hermes plugins config jobos` changes the job too, and JobOS's list has the one from
        before. A name in quotes is one that Hermes would keep as a number."""
        self.add("007", "Initech")
        self.is_set_to('"007"')
        _, printed = self.types("globex", answers=[""])
        self.assertIn(f"The Hermes agent at {self.root} works for Initech, and ", printed[1])


class AnAgentThatIsNotThere(Second):
    def test_the_command_that_makes_it_is_named(self):
        """Whoever copies the second line alone has no agent of that name yet."""
        said = (f"jobos: Hermes names {self.root / 'profiles' / 'globex'} as the home of the "
                "agent globex, and there is no such directory. `hermes profile list` shows the "
                "agents there are")
        code, out, err = self.run_command("hermes", "install", "globex", "--profile", "globex")
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(err, f"{said}, and `hermes profile create globex` makes this one.\n")
        code, out, err = self.run_command("hermes", "remove", "--profile", "globex")
        self.assertEqual((code, out, err), (1, "", f"{said}.\n"), "nobody makes one to remove it")


class TheCommandsForAJob(Second):
    """`hermes.gives`, which the page, the bot and the setup name as well."""

    def gives(self, *agents, job="globex"):
        self.lists_agents(*agents)
        return hermes.gives(self.dirs, job)

    def test_the_agent_without_a_name_gets_a_job_only_where_it_has_none(self):
        plain = ["jobos hermes install globex"]
        its_own = [line.strip() for line in ITS_OWN]
        gone, named = self.root / "gone", self.root / "profiles" / "acme-agent"
        for agents, commands in (
                ((), plain), (((self.root, None, "acme"),), its_own),
                (((self.root, "default", "acme"),), its_own),
                (((gone, None, "acme"),), plain), (((named, "acme-agent", "acme"),), plain),
                (((self.root, None, "globex"),), plain)):
            with self.subTest(agents=agents):
                self.assertEqual(self.gives(*agents), commands)

    def test_an_agent_that_has_the_job_is_the_one_that_is_named(self):
        named = self.root / "profiles" / "acme-agent"
        self.assertEqual(self.gives((named, "acme-agent", "globex"), (self.root, None, "acme")),
                         ["jobos hermes install globex --profile acme-agent"])
        self.assertEqual(self.gives((named, "acme-agent", "globex"), (self.root, None, "globex")),
                         ["jobos hermes install globex"], "the one that got it last")


if __name__ == "__main__":
    unittest.main()
