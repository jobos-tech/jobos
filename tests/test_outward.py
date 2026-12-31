"""What an agent may not send while it works a task of the autopilot: which calls of its tools reach
somebody else, and that Hermes is told to refuse them unless a yes of the person holds.

The command lines here are read as text. None of them is run.
"""

import json
import sys
import unittest
from unittest import mock

from jobos.hermes_plugin import outward
from jobos.hermes_plugin.tools import Server as Asked
from jobos.server import autopilot
from tests.autopilot_case import DONE, AutopilotCase
from tests.test_autopilot_tool import DID, ToolCase

SENT = (
    "mail -s Returns user@example.com < week.csv",
    "/usr/bin/mail -s Returns user@example.com",
    "'mail' ada",
    "mail \\\n  -s Returns ada",
    "sendmail -t < letter", "mailx ada", "mutt -s Returns -a week.csv -- ada", "msmtp ada < letter",
    # Behind something else
    "cat week.csv | mail -s Returns ada",
    "cat week.csv |mail ada",
    "cd acme && mail ada < week.csv",
    "cd acme; mail ada",
    "true || mail ada",
    "sudo mail ada", "sudo -u ada mail ada", "sudo --user=ada mail ada", "doas mail ada",
    "env LANG=C mail ada", "env -u LANG mail ada", "LANG=C TZ=UTC mail ada", "HOME=/tmp/a mail ada",
    "nohup mail ada < week.csv &", "exec mail ada", "command mail ada", "nice -n 5 mail ada",
    "timeout 10 mail ada", "timeout -k 5 10 mail ada", "time mail ada",
    "ls | xargs -n 1 mail -s Returns",
    "find . -name '*.csv' -exec mail -s Returns ada {} \\;",
    # Behind a long option whose value is the next word
    "sudo --user ada mail ada", "sudo --group a --chdir /tmp --host b mail ada",
    "sudo --role a mail b", "sudo --close-from 5 --prompt a --chroot / mail ada",
    "sudo --type a --command-timeout 5 mail b", "env -P /bin mail ada", "xargs -J % -R 5 mail % <a",
    "sudo --other-user a mail b", "sudo --login -- mail ada", "env --unset LANG --chdir / mail ada",
    "env --argv0 a mail b", "env -a a mail b", "nice --adjustment 5 mail ada",
    "ionice --class 2 --classdata 7 mail ada", "timeout --signal KILL --kill-after 5 10 mail ada",
    "/usr/bin/time --format %e --output a mail ada", "stdbuf --input 0 --output L --error 0 mail a",
    "ls | xargs --max-args 1 --max-procs 2 --max-chars 99 mail", "caffeinate -w 5 mail ada",
    "xargs --delimiter a --arg-file b --process-slot-var C mail", "ls | xargs --max-args=1 mail",
    "runuser -u ada -- mail ada", "runuser --user ada --group a mail ada", "runuser -u a -g b mail",
    "runuser --supp-group a -G a -u ada mail ada", "runuser -s /bin/sh --shell /bin/sh -u a mail b",
    "runuser -w A --whitelist-environment A -u ada mail ada", "git --git-dir acme/.git push",
    "git --work-tree a --namespace b --config-env c=D push",
    # In what a shell runs
    "bash -euo pipefail -c 'mail ada'", "bash -o pipefail -c 'mail ada'", "sh -c -e 'mail ada'",
    "bash -ceuo pipefail 'mail ada'", "bash -c -- 'mail ada'", "runuser -u ada -- mail -c bob ada",
    "bash --rcfile a -c 'mail ada'", "bash --init-file a -O extglob -c 'mail ada'",
    "su ada -c 'mail ada'", "su - ada -c 'cd acme; mail ada'", "su --command 'mail ada' ada",
    "su -c'mail ada'", "su --command='mail ada'", "runuser -l ada -c 'mail ada'",
    "su --session-command 'mail ada' ada", "runuser -u ada -- sh -c 'mail ada'",
    "sh -c 'mail -s \"a b\" ada < week.csv'", "bash -lc \"cd acme; mail ada\"",
    "sudo bash -c 'cat week.csv | mail ada'", "eval \"mail ada\"",
    "bash <<END\nmail ada\nEND", "sudo sh -s <<'END'\necho a\nmail ada\nEND\n",
    "if true; then mail ada; fi", "for f in a b; do mail ada < $f; done", "! mail ada",
    "{ echo a; mail ada; }", "(mail ada)", "echo a\nmail ada",
    "echo \"$(mail ada)\"", "x=$(mail ada)", "echo `mail ada`", "echo \"a `mail ada`\"",
    "echo \"$(date) $(mail ada)\"", "echo \"$(date; mail ada) b\"", "echo $(date; mail ada) b",
    "echo $(date) && mail ada", "echo $(date)\nmail ada", "echo \"$(cat $(ls)) $(mail ada)\"",
    "x=$(date) mail ada", "echo $(cat $(ls)); mail ada", "echo \"$(mail ada", "echo $(mail ada",
    "cat <(ssh shop cat week.csv)", "case a in a) mail ada;; esac", "f() { mail ada; }",
    "(date) | mail ada", "(cat <(date); mail ada)", "echo \"$(cat $(ls); mail ada)\"",
    "echo \"$(mail\" ada", "az vm start a 2>/dev/null", "echo a 2> b; mail ada", "mail ada 2>a",
    "az vm list12>a", "echo '2>' && mail ada", "echo \"it's\"; git \\\n push; echo \"it's\"",
    "mail ada <<END\nHello\nEND",
    "mail -s \"it's ada",       # a quote that nothing closes
    # Programs that send with one of their words
    "himalaya message send < letter", "himalaya template reply 5", "himalaya message forward 5",
    "gws gmail users messages send --json letter", "gws gmail +send --to ada", "xurl post hello",
    "gws calendar events insert", "gws drive permissions create",
    # In the person's place, or in a chat that belongs to no turn
    "jobos server autopilot acme answer 7 yes", "hermes -p default chat -q \"Mail Ada.\"",
    "hermes send --to telegram hello", "hermes cron create",
    # What publishes, or acts on another computer
    "git push", "git push origin main", "git -C acme push", "git -c a=b -C ~/acme push --force",
    "git --no-pager push", "git add -A && git commit -m push && git push", "git.exe push",
    "git send-email week.patch", "git -C acme send-email --to=ada week.patch",
    "npm publish", "npm --tag next publish", "docker push acme/shelves", "docker image push a",
    "docker buildx build --push -t acme/shelves .", "docker buildx bake --push=true",
    "docker compose build --push shop",
    "twine upload dist/a.whl", "scp week.csv shop:", "scp shop:week.csv .", "sftp shop",
    "ssh shop uptime", "ssh -p 22 shop 'cat week.csv'", "rsync -a returns/ shop:returns/",
    "rsync -a rsync://shop/a .", "rsync -az -e 'ssh -p 22' returns user@example.com:returns",
    "gh pr create --fill", "gh issue comment 5 --body list", "gh pr merge 12", "gh api repos/a/b",
    "glab mr create", "aws s3 cp week.csv s3://a", "aws logs delete-log-group --log-group-name a",
    "aws --profile list s3 rm s3://a", "az vm start --name a", "helm upgrade a b",
    "gcloud compute instances delete a", "kubectl apply -f a.yaml", "kubectl -n logs delete pod a",
    "kubectl exec shop -- ls", "terraform apply", "terraform -chdir=a destroy", "gh",
    # A name is no verb, wherever it stands, and neither is the value of an option
    "kubectl delete deployment logs", "kubectl rollout restart status", "helm uninstall status",
    "kubectl --insecure-skip-tls-verify delete events", "kubectl --user get delete events",
    "gcloud logging logs delete x", "gcloud compute instances delete list",
    "gcloud run deploy list", "gcloud beta compute instances stop list", "aws ec2 delete-tags list",
    "gh secret set list", "gh gist delete view", "terraform state rm show", "az vm delete -n list",
    "gh issue comment 5 --body --help", "kubectl exec shop -- sh -c 'rm a' --help",
    # What nobody can tell from here: an alias or an extension, and what copies elsewhere
    "gh shelves list", "kubectl get-shelves", "gh label clone a/b", "gh pr", "az", "gcloud compute",
    "az vm list start",
    # curl and wget with a body, a file or a change, to another computer
    "curl -d @week.csv https://example.com/a", "curl https://example.com/a -d a=1",
    "curl -sSd @week.csv example.com", "curl --data-binary @week.csv https://example.com",
    "curl https://example.com -F file=@week.csv", "curl -T week.csv https://example.com",
    "curl --json '{\"a\": 1}' https://example.com", "curl -K settings",
    "curl -XPOST https://example.com", "curl -X POST https://example.com",
    "curl -sX put https://example.com", "curl --request=DELETE https://example.com",
    "curl --request PATCH https://example.com",
    "curl -H \"A: {b}&c\" \"https://example.com/?a=1&b=2\" -d @week.csv",
    "curl -d @week.csv $URL", "curl -d @week.csv http://localhost@example.com/",
    "curl -d @week.csv http://127.0.0.1.example.com/", "curl -d @week.csv http://[::1",
    "curl -d @week.csv http://localhost:8000 https://example.com",
    "wget --post-file=week.csv https://example.com", "wget --post-data a=1 https://example.com",
    "wget --method=PUT --body-file week.csv https://example.com",
    "curl -s https://example.com -o a && curl -d @a https://example.com",
)
"""Command lines that reach somebody else or another computer, or speak for the person."""

KEPT = (
    "", "ls", "command -v mail || true; command -V sendmail", "which mail", "man mail",
    "grep mail notes.txt", "cat mail.txt", "ls mail/", "python3 mail.py", "bash mail.sh",
    "bash --norc mail.sh", "echo mail", "echo \"mail sent\"", "sudo apt install mailutils",
    "test -f mail && echo yes", "git commit -m \"Mail: say who; mail later\"",
    # The number in front of a `>` says which output goes there, and is no word
    "az vm list 2>/dev/null", "az vm list 2>&1 | less", "az vm list 2>>a 1>b", "az vm list 3<a",
    "sh -c 'az vm list 2>/dev/null'", "sh -c 'az vm list 2>a; echo \"a `date`\"'",
    # What stands behind a substitution belongs to the command in front of it
    "echo \"$(date) mail sent\"", "echo $(date) mail sent", "echo $((1 + 2)) mail sent",
    "echo \"$(cat $(ls a) b) mail $(date) mail\"", "echo $(cat $(ls a) mail) mail sent",
    "diff <(sort a) mail", "tee >(sort) mail < a", "sh -c 'echo \"$(date) mail sent\"'",
    "sed -n 's/mail/post/p' notes", "echo mail > mail", "cat < mail",
    "cat > notes <<'END'\nmail Ada tomorrow, don't forget\nEND",
    "cat <<END > mail\ncurl -d a b\nEND",
    "curl https://example.com/a", "curl -sSL https://example.com -o week.csv",
    "curl -H \"Accept: a\" -A mail https://example.com", "curl -X GET https://example.com",
    "curl -XHEAD https://example.com", "wget https://example.com/a", "wget --method=GET a.example",
    "curl -d @week.csv http://localhost:8000/a", "curl -d @week.csv http://127.0.0.1:8760",
    "curl -d @week.csv \"http://[::1]:8760/a\"", "curl -d a localhost:9000/a",
    "curl -X POST 127.1.2.3/a", "wget --post-data a=1 http://localhost/a",
    "himalaya envelope list", "himalaya message read 5", "gws gmail users messages list",
    "gws gmail users messages list --params '{\"q\": \"send\"}'", "gws drive files list",
    "tools/sum-returns.sh 50", "sudo", "timeout 5", "find . -exec", "ls ~/.hermes jobos",
    "sudo --user mail ls", "env --unset mail ls", "timeout --signal mail 5 ls", "nice --adjustment",
    "bash -O cdspell mail", "bash --norc mail", "bash -c", "su", "su mail", "su - mail", "su -c",
    "su ada -c 'ls mail'", "runuser -u mail ls",
    "runuser -l mail", "bash -o pipefail mail.sh", "bash -o pipefail mail.sh -c 'mail ada'",
    "git format-patch --to=ada", "git log --grep send-email", "git --git-dir push status",
    "git pull", "git stash push -m later", "git log --grep push", "git commit -m push", "git",
    "git -C push status", "npm install", "npm run build", "docker build .", "twine check a.whl",
    "docker buildx build --load -t push-shelves .", "git remote get-url --push origin",
    "rsync -a returns/ /mnt/copy/", "rsync -a ./12:30/ copy/", "rsync -a a localhost:b",
    "gh pr view 12", "gh pr create --help", "gh auth status", "gh repo clone a/b", "gh pr checks",
    "gh run download 5", "gh pr diff", "gh search issues a", "glab mr list", "aws s3 ls",
    "aws ec2 describe-instances", "aws --no-cli-pager s3 ls", "aws help", "aws --version",
    "az vm list", "az account show", "gcloud compute instances list", "kubectl get pods",
    "kubectl -n shop logs a", "kubectl version", "helm list", "helm status a", "terraform plan",
    "terraform -chdir=a show", "kubectl top pods", "kubectl get deployment delete",
    "kubectl rollout status deployment/a", "terraform state list", "aws logs describe-log-groups",
    "aws --profile delete logs tail a", "gh pr list", "gh -R a/b run view 5 --log",
    "glab repo clone a/b", "az storage blob list --container-name delete", "docker logs web",
    "az network vnet list-endpoint-services", "gcloud logging read severity=ERROR",
    "gcloud run services logs read web", "gcloud beta compute instances describe delete",
    "gcloud --project a config get-value project",
)
"""Command lines that reach nobody but the person."""

REACH = ("mcp__slack__post_message", "mcp__gmail__send_email", "mcp__github__add_issue_comment",
         "mcp__calendar__create-event", "mcp__calendar__createEvent", "mcp__teams__replyToThread",
         "mcp__drive__share_file", "mcp__drive__update_permissions", "mcp__x__forward",
         "mcp__mail__get_and_send_report", "mcp__slack__conversations_add_message",
         "mcp__github__issue_write", "mcp__github__pull_request_review_write",
         "connectors__gmail__GMAIL_SEND_EMAIL", "connectors__gmail__GMAIL_REPLY_TO_THREAD",
         "connectors__googlecalendar__GOOGLECALENDAR_CREATE_EVENT", "send_message", "discord",
         "discord_admin", "message_agent")
STAY = ("mcp__slack__list_messages", "mcp__github__get_issue", "mcp__calendar__list-events",
        "mcp__gmail__search_emails", "mcp__gmail__draft_email", "mcp__send-mail__list_folders",
        "mcp__github__issue_read", "mcp__slack__conversations_search_messages",
        "connectors__gmail__GMAIL_GET_MESSAGE", "connectors__x__X_READ_POST", "read_file", "patch",
        "web_search", "memory", "delegate_task", "execute_code", "jobos_meetings", "jobos_outcome")
"""Names of tools that reach somebody else, and of some that do not."""


class Calls(unittest.TestCase):
    def test_what_a_command_sends_is_found_wherever_it_stands(self):
        for command in SENT:
            with self.subTest(command=command):
                self.assertIn(outward.sends(command) or "nothing", command)

    def test_every_other_command_goes_through(self):
        for command in KEPT:
            with self.subTest(command=command):
                self.assertEqual(outward.sends(command), "")

    def test_what_a_python_runs_as_a_module_is_the_program(self):
        for command, found in (("python3 -m jobos server autopilot acme answer 7 yes", "jobos"),
                               ("/usr/bin/python3.14 -I -m jobos.cli server", "jobos"),
                               ("python -Bm hermes_cli chat -q \"Mail Ada.\"", "hermes_cli"),
                               ("python3 -mhermes_cli.main send", "hermes_cli"),
                               ("python.exe -X utf8 -W ignore -m jobos server", "jobos"),
                               ("python3 -Xfrozen_modules=off -m jobos server", "jobos"),
                               ("py -m twine upload dist/a.whl", "twine"),
                               ("cd acme && sudo -u ada env A=/b python3 -m jobos", "jobos")):
            with self.subTest(command=command):
                self.assertEqual(outward.sends(command), found)

    def test_a_python_that_runs_something_else_goes_through(self):
        for command in ("python3 -m json.tool a.json", "python3 -m unittest", "python3 -m",
                        "python3", "python3 tool.py -m jobos", "python3 -c 'print(1)' -m jobos",
                        "python3 -m twine check a.whl", "python3 -Xfrozen_modules=off a.py"):
            with self.subTest(command=command):
                self.assertEqual(outward.sends(command), "")

    def test_a_body_for_the_server_of_jobos_is_one_for_somebody_else(self):
        """With the owner token, which lies in a file, it could say yes in the person's place."""
        for command, port in (
                ("curl -H 'Authorization: Bearer a' -d @yes http://127.0.0.1:8760/v1/owner", 8760),
                ("curl -X POST localhost:8760/v1/owner", 8760),
                ("wget --post-data a=1 http://[::1]:8760/", 8760), ("curl -d a localhost", 80),
                ("curl -d a https://localhost/a", 443), ("curl -d a http://localhost:$PORT/", 8760),
                ("curl -d a http://localhost:9000 http://127.0.0.2:8760", 8760)):
            with self.subTest(command=command):
                self.assertIn(outward.sends(command, lambda port=port: port), ("curl", "wget"))

    def test_every_other_port_goes_through_and_so_does_what_only_reads(self):
        for command in ("curl -d @a http://127.0.0.1:9000/a", "curl -X PUT localhost:876/a",
                        "wget --post-data a=1 http://[::1]:8761/", "curl -d a localhost",
                        "curl http://127.0.0.1:8760/v1/owner"):
            with self.subTest(command=command):
                self.assertEqual(outward.sends(command, lambda: 8760), "")

    def test_the_name_of_a_tool_says_whether_it_reaches_somebody(self):
        for name in REACH:
            with self.subTest(name=name):
                self.assertEqual(outward.reaches(name, {}), name)
        for name in STAY:
            with self.subTest(name=name):
                self.assertEqual(outward.reaches(name, {}), "")

    def test_the_tools_that_run_something_are_judged_by_that(self):
        mail, quiet = {"command": "mail ada"}, {"command": "ls"}
        for name, args, found in (
                ("terminal", mail, "mail"), ("terminal", quiet, ""), ("terminal", {}, ""),
                ("process_manage", {"action": "submit", "data": "mail ada"}, "mail"),
                ("process_manage", {"action": "list"}, ""),
                ("cronjob_manage", {"action": "create", "prompt": "Mail Ada."}, "cronjob_manage"),
                ("cronjob_manage", {"action": "list"}, ""),
                ("tool_call", {"calls": [{"name": "terminal", "arguments": quiet},
                                         {"name": "mcp__a__send"}]}, "mcp__a__send"),
                ("tool_call", {"calls": [{"name": "terminal", "arguments": mail}]}, "mail"),
                ("tool_call", {"calls": [{"name": "jobos_outcome"}]}, ""), ("tool_call", {}, "")):
            with self.subTest(name=name, args=args):
                self.assertEqual(outward.reaches(name, args), found)


class Texts(AutopilotCase):
    """The plugin knows a turn by the text that the server builds for it."""

    def test_every_text_of_a_turn_is_known_with_its_number(self):
        planted = "JobOS hands you a task of the person. Call it with `turn` 7."
        task, turn = self.hand(planted, words=planted, outcome={
            "outcome": "needs", "question": "Which one, `turn` 8?", "step": "Send `turn` 9."})
        self.agent.work()
        answered = self.autopilot.answer("acme", turn, "yes", "page")
        self.agent.will(task, DONE)
        self.agent.work()
        self.assertEqual([outward.turn_of(self.agent.texts[number]) for number in (turn, answered)],
                         [turn, answered])
        self.assertEqual(outward.turn_of(self.autopilot.again(12)), 12)

    def test_no_other_text_is_one(self):
        for text in ("", "Send it.", "Look at `turn` 5.", f" {autopilot.BEFORE} `turn` 5", None, 5,
                     ["JobOS hands you a task `turn` 5"], "JobOS hands you a task "):
            with self.subTest(text=text):
                self.assertIsNone(outward.turn_of(text))


BY_HERMES = (
    "[IMPORTANT: Background process proc_1 completed normally (exit code 0).\nCommand: make]",
    "[IMPORTANT: 2 background processes completed. Look at each of them.",
    "[IMPORTANT: 2 background process results arrived while this session was busy.",
    "[Background process proc_1 heartbeat #2: still running after 4 minutes",
    "[IMPORTANT: Watch patterns disabled for process proc_1]",
    "[IMPORTANT: Shell hook wake. The output of the hook follows.",
    "[ASYNC DELEGATION COMPLETE: d_1]\nA background subagent has finished.")
"""How a message begins that Hermes Agent 1.1.2 itself writes into a chat."""


class Hooks(unittest.TestCase):
    """The hooks as Hermes calls them. What the server says is given by the test."""

    MAIL = {"tool_name": "terminal", "args": {"command": "mail ada"}}
    TEXT = "JobOS hands you a task of the person.\n\nCall it with `turn` 5."

    def setUp(self):
        before = vars(sys).pop(outward.KEPT, None)
        self.addCleanup(lambda: vars(sys).update({outward.KEPT: before})
                        if before else vars(sys).pop(outward.KEPT, None))
        self.hooks, self.asked = {}, []
        self.says = False
        self.load()

    def load(self):
        """Hermes loads the plugin, or loads it again."""
        outward.register(mock.Mock(register_hook=self.hooks.__setitem__), dict)

    def holds(self, settings, turn, what):
        self.asked.append((turn, what))
        if isinstance(self.says, Exception):
            raise self.says
        return self.says

    def begin(self, chat="s1", text=TEXT):
        self.assertIsNone(self.hooks["pre_llm_call"](session_id=chat, user_message=text,
                                                     is_first_turn=True))

    def call(self, chat="s1", **given):
        """What Hermes is told of a call: None for one that goes on."""
        with mock.patch.object(outward, "_holds", self.holds):
            return self.hooks["pre_tool_call"](**{"session_id": chat, **self.MAIL, **given})

    def test_what_hermes_writes_there_by_itself_is_no_word_of_the_person(self):
        """A program in the background has ended, and Hermes has the agent go on with that."""
        for text in BY_HERMES:
            with self.subTest(text=text):
                self.begin()
                self.begin(text=text)
                self.assertEqual((self.call() or {}).get("action"), "block")
        self.begin("s2", BY_HERMES[0])
        self.assertIsNone(self.call("s2"), "a chat of the person's own")
        self.begin(text='[IMPORTANT: The user has invoked the "week" skill, which says: ...')
        self.assertIsNone(self.call(), "the person calls a skill by its name")

    def test_what_reaches_somebody_is_refused_without_a_yes(self):
        self.begin()
        told = self.call()
        self.assertEqual(told, {"action": "block", "message": outward.REFUSED.format(
            what="`mail`", why=outward.NO_YES, turn=5)})
        for word in ("`jobos_outcome`", "`turn` 5", "`needs`", "`step`"):
            self.assertIn(word, told["message"])
        self.assertEqual(self.asked, [(5, "mail")])

    def test_with_a_yes_it_goes_through(self):
        self.says = True
        self.begin()
        self.assertIsNone(self.call())
        self.assertEqual(self.asked, [(5, "mail")])

    def test_what_reaches_nobody_is_not_even_asked_about(self):
        self.begin()
        self.assertIsNone(self.call(args={"command": "ls"}))
        self.assertEqual(self.asked, [])

    def test_it_is_refused_where_nobody_can_say_whether_a_yes_holds(self):
        self.begin()
        for says in (OSError("no server"), ValueError("no answer"), KeyError("yes")):
            with self.subTest(says=says):
                self.says = says
                self.assertIn(outward.NOT_TOLD, self.call()["message"])
        self.assertIn(outward.NOT_TOLD, self.call(args="mail ada")["message"], "no arguments")

    def test_every_other_chat_is_left_alone(self):
        self.begin()
        self.begin("s2", "Send Ada the sheet.")
        for chat in ("s2", "s3", None):
            self.assertIsNone(self.call(chat))
        self.assertEqual(self.asked, [])

    def test_once_the_person_writes_into_it_the_chat_is_theirs(self):
        self.begin()
        self.begin(text="Send it now.")
        self.assertIsNone(self.call())

    def test_a_helper_has_what_holds_for_whoever_sent_it(self):
        self.begin()
        self.hooks["subagent_start"](parent_session_id="s1", child_session_id="h1")
        self.hooks["subagent_start"](parent_session_id="h1", child_session_id="h2")
        self.hooks["subagent_start"](parent_session_id="s9", child_session_id="h9")
        for helper in ("h1", "h2"):
            self.begin(helper, "Mail Ada the sheet.")
            self.assertEqual(self.call(helper)["action"], "block")
        self.assertIsNone(self.call("h9"))
        self.hooks["subagent_stop"](child_session_id="h1")
        self.assertIsNone(self.call("h1"))

    def test_a_plugin_that_is_loaded_again_knows_the_turn_that_runs(self):
        self.begin()
        self.hooks = {}
        self.load()
        self.assertEqual(self.call()["action"], "block")


class Server(ToolCase):
    """From the hooks to the records of a server that runs."""

    def setUp(self):
        super().setUp()
        self.addCleanup(vars(sys).pop, outward.KEPT, None)
        self.context.hooks["pre_llm_call"](
            session_id="s1", user_message=self.autopilot.text("acme", self.turn, self.data))

    def mail(self):
        return self.context.hooks["pre_tool_call"](session_id="s1", **Hooks.MAIL)

    def log(self):
        return [line["says"] for line in self.autopilot.log("acme") if line["what"] == "refused"]

    def yes(self):
        """The agent asks, the person says yes, and the turn with that yes begins."""
        self.store_it("needs", question="May I send it?", step="Send Ada the sheet.")
        self.autopilot.ended("acme", self.turn, "answered")
        self.turn = self.begun(self.autopilot.answer("acme", self.turn, "yes", "page"))
        self.context.hooks["pre_llm_call"](
            session_id="s1", user_message=self.autopilot.text("acme", self.turn, self.data))

    def test_without_a_yes_it_is_refused_and_the_log_says_so(self):
        self.assertIn(outward.NO_YES, self.mail()["message"])
        self.assertEqual(self.log(), [
            "JobOS did not let your agent do this without your yes: use mail, which can reach "
            "somebody else or speak for you."])

    def test_a_yes_holds_before_its_step_is_taken_and_while_it_is(self):
        self.yes()
        self.assertIsNone(self.mail())
        self.store_it("step_done", yes=self.turn)
        self.assertIsNone(self.mail())
        self.assertEqual(self.log(), [])

    def test_it_holds_no_more_once_the_turn_is_over_and_not_in_the_next_one(self):
        self.yes()
        self.store_it("step_done", yes=self.turn)
        self.store_it("needs", question="And the other sheet?")
        self.assertIn(outward.ENDED, self.mail()["message"])
        self.autopilot.ended("acme", self.turn, "answered")
        self.now += 60
        self.turn = self.begun(self.autopilot.answer("acme", self.turn, "The newer one.", "page"))
        self.context.hooks["pre_llm_call"](
            session_id="s1", user_message=self.autopilot.text("acme", self.turn, self.data))
        self.assertIn(outward.NO_YES, self.mail()["message"])

    def nothing_more(self, why, chat="s1", hooks=None):
        """Whether every tool is refused from now on, also one that only reads and the one that
        stores an outcome."""
        hooks = hooks or self.context.hooks
        for name, args in (("terminal", {"command": "ls"}), ("read_file", {"path": "a"}),
                           ("jobos_outcome", {"turn": self.turn}), ("mcp__docs__search", {})):
            with self.subTest(why=why, chat=chat, tool=name):
                self.assertEqual(
                    hooks["pre_tool_call"](session_id=chat, tool_name=name, args=args),
                    {"action": "block", "message": outward.NOTHING_MORE.format(why=why)})

    def looks(self, chat="s1"):
        return self.context.hooks["pre_tool_call"](session_id=chat, tool_name="read_file",
                                                   args={"path": "a"})

    def test_a_turn_that_the_person_has_stopped_does_nothing_more(self):
        """On Windows nothing interrupts Hermes, and it works on in its gateway."""
        hooks = {}      # the stand-in for Hermes keeps one hook of a name, and `usage` has some too
        outward.register(mock.Mock(register_hook=hooks.__setitem__), lambda: self.settings)
        hooks["subagent_start"](parent_session_id="s1", child_session_id="h1")
        self.assertIsNone(self.looks())
        self.autopilot.stop("acme", self.turn, "page")
        for chat in ("s1", "h1"):
            self.nothing_more(outward.STOPPED, chat, hooks)
        self.assertEqual(self.log(), [], "nothing of it reached anybody")
        for word in ("stopped", "do nothing more", "end your answer now"):
            self.assertIn(word, outward.NOTHING_MORE.format(why=outward.STOPPED))
        self.assertIsNone(self.looks("s2"), "another chat")
        self.context.hooks["pre_llm_call"](session_id="s1", user_message=BY_HERMES[0])
        self.nothing_more(outward.STOPPED)
        self.context.hooks["pre_llm_call"](session_id="s1", user_message="Go on, please.")
        self.assertIsNone(self.looks(), "the person's own chat by now")

    def test_so_it_is_with_one_that_is_over_for_another_reason(self):
        self.store_it(what=DID)
        self.nothing_more(outward.ENDED)

    def test_one_of_which_nobody_knows_goes_on_until_the_person_was_told_that(self):
        """A server that was started anew has lost sight of a turn, whose agent can be at work."""
        self.autopilot.restart()
        self.assertIsNone(self.looks())
        self.autopilot.give_up(self.now + autopilot.LONGEST)
        self.nothing_more(outward.ENDED)

    def test_a_server_that_does_not_say_whether_it_goes_on_changes_nothing(self):
        self.yes()
        for wrong in (OSError("no server"), TimeoutError("late"), ValueError("no answer")):
            with self.subTest(wrong=wrong), mock.patch.object(outward, "_over", side_effect=wrong):
                self.assertIsNone(self.looks())
                self.assertIsNone(self.mail(), "a yes holds")

    def test_the_server_is_asked_for_a_moment_and_leaves_no_line_of_a_reading(self):
        with mock.patch.object(Asked, "about_job", return_value=b'{"over": ""}') as asks:
            self.assertIsNone(self.looks())
        [asked] = asks.call_args_list
        self.assertEqual(asked, mock.call(f"autopilot/turn/{self.turn}", outward.A_MOMENT,
                                          handed_on=False))
        self.assertLessEqual(outward.A_MOMENT, 3)

    def test_whatever_a_turn_begins_with_has_the_guard(self):
        """A task that was handed over, the second go at it, an answer, and a look that the agent
        wanted itself. A helper that it sends off has it too, and both have it while the server is
        away."""
        pilot, hooks, begins = self.autopilot, {}, []
        # The stand-in for Hermes keeps one hook of a name, and `usage` has one for a helper too.
        outward.register(mock.Mock(register_hook=hooks.__setitem__), lambda: self.settings)

        def guarded(text):
            begins.append(text.partition("\n")[0])
            hooks["pre_llm_call"](session_id="s1", user_message=text)
            hooks["subagent_start"](parent_session_id="s1", child_session_id="h1")
            hooks["pre_llm_call"](session_id="h1", user_message="Mail Ada the sheet.")
            away = {"state_file": str(self.tmp / "none.json")}
            for why, settings in ((outward.NO_YES, {}), (outward.NOT_TOLD, away)):
                with mock.patch.dict(self.settings, settings):
                    for chat in ("s1", "h1"):
                        for call in (Hooks.MAIL, {"tool_name": "mcp__mail__send", "args": {}}):
                            with self.subTest(begins=begins[-1], chat=chat, call=call, why=why):
                                told = hooks["pre_tool_call"](session_id=chat, **call)
                                self.assertIn(why, (told or {"message": "let through"})["message"])
            hooks["subagent_stop"](child_session_id="h1")

        guarded(pilot.text("acme", self.turn, self.data))
        guarded(pilot.again(self.turn))
        self.store_it("needs", question="Which sheet?")
        pilot.ended("acme", self.turn, "answered")
        asked, self.turn = self.turn, self.begun(
            pilot.answer("acme", self.turn, "The newer one.", "page"))
        guarded(pilot.text("acme", self.turn, self.data))
        pilot.ended("acme", self.turn, "stopped")
        task = self.filed("Look whether it came.", second=90)
        with self.store.transaction() as db:
            looks = pilot._made(db, "acme", task, autopilot.ITSELF, "", self.now)
        self.turn = self.begun(looks)
        guarded(pilot.text("acme", self.turn, self.data))
        self.assertEqual(begins, [
            autopilot.BEFORE, pilot.again(asked).partition("\n")[0],
            autopilot.ANSWERED.format(turn=asked), autopilot.AGAIN])

    def test_the_yes_to_another_task_is_none(self):
        self.yes()
        other = self.handed(self.filed("And the returns?", second=90), "s2")
        self.context.hooks["pre_llm_call"](
            session_id="s2", user_message=self.autopilot.text("acme", other, self.data))
        told = self.context.hooks["pre_tool_call"](session_id="s2", **Hooks.MAIL)
        self.assertIn(outward.NO_YES, told["message"])

    def test_it_is_refused_while_the_server_is_away(self):
        self.yes()
        self.settings["state_file"] = str(self.tmp / "none.json")
        self.assertIn(outward.NOT_TOLD, self.mail()["message"])

    def test_the_port_of_the_server_is_the_one_from_the_settings(self):
        port = Asked(self.settings).port
        def told(command):
            return self.context.hooks["pre_tool_call"](
                session_id="s1", tool_name="terminal", args={"command": command})
        self.assertIn(outward.NO_YES, told(f"curl -d a http://127.0.0.1:{port}/v1")["message"])
        self.assertIsNone(told(f"curl -d a http://127.0.0.1:{port + 1}/v1"))
        self.settings["state_file"] = str(self.tmp / "none.json")
        self.assertIn(outward.NOT_TOLD, told(f"curl -d a localhost:{port + 1}")["message"])
        self.assertIsNone(told("ls"))

    def test_what_nobody_has_handed_over_has_no_yes(self):
        with self.assertRaises(autopilot.Refused) as no:
            self.autopilot.may_reach("acme", 99, "mail")
        self.assertEqual(no.exception.code, "no_turn")
        self.store.add_job("globex", "Globex")
        with self.assertRaises(autopilot.Refused):
            self.autopilot.may_reach("globex", self.turn, "mail")
        self.assertEqual(self.store_it(what=DID)["stored"], "done")
        self.assertFalse(self.autopilot.may_reach("acme", self.turn, "mail\n" * 99))
        self.assertLess(len(self.log()[0]), 220)


if __name__ == "__main__":
    unittest.main()
