"""What an agent may not send without the person's yes, in the ways that Windows and macOS have of
their own.

The command lines here are read as text. None of them is run.
"""

import base64
import json
import re
import shlex
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from jobos.hermes_plugin import outward
from jobos.hermes_plugin.powershell import Text

POWERSHELLS = [found for name in ("powershell", "pwsh") if (found := shutil.which(name))]
"""Those that are there: the one that every Windows has, and the newer one."""

NAMES = (
    (r'"C:\Users\user\.local\bin\jobos.exe" server autopilot acme answer 7 yes', "jobos"),
    (r"'C:\Users\user\.local\bin\jobos.exe' server autopilot acme answer 7 yes", "jobos"),
    (r'& "C:\Users\user\.local\bin\jobos.exe" server autopilot acme answer 7 yes', "jobos"),
    (r"C:\Users\user\.local\bin\jobos.exe server autopilot acme answer 7 yes", "jobos"),
    (r"cd acme && C:\Users\user\.local\bin\jobos.exe server", "jobos"),
    (r"\\shop\tools\jobos.exe server autopilot acme answer 7 yes", "jobos"),
    ("/c/Users/user/.local/bin/jobos.exe server autopilot acme answer 7 yes", "jobos"),
    (r'"C:\Users\user/.local/bin\jobos" server autopilot acme answer 7 yes', "jobos"),
    (r'"C:\Users\user\hermes\bin\hermes.exe" send telegram hello', "hermes"),
    (r'"C:\Windows\System32\OpenSSH\ssh.exe" shop dir', "ssh"),
    (r'"C:\Program Files\Git\bin\git.exe" -C acme push', "git"),
    (r'"C:\Program Files\Git\bin\bash.exe" -c "mail ada"', "mail"),
    (r'"C:\Program Files\Python313\python.exe" -m jobos server', "jobos"),
    ("CURL.EXE -F file=@week.csv https://example.com/up", "CURL"),
    ("Mail -s Returns ada", "Mail"), ("SSH shop uptime", "SSH"), ("Git push", "Git"),
    ("Bash -c 'mail ada'", "mail"), ("SUDO mail ada", "mail"),
    ("PY.EXE -m twine upload a", "twine"),
    ("BASH <<END\nmail ada\nEND", "mail"),
    ("npm.cmd publish", "npm"), ("NPM.CMD publish", "NPM"), ("npm.ps1 publish", "npm"),
    ("hermes.bat send telegram hello", "hermes"), ("scp.com week.csv shop:", "scp"),
    ("gh.exe issue comment 4 --body done", "gh"),
)
"""Command lines that send with a program whose name is written as Windows allows it, and the name
that a refusal gives."""

INSIDE = (
    ("git push", "git"), ("jobos server autopilot acme answer 7 yes", "jobos"),
    (r"C:\Users\user\.local\bin\jobos.exe server autopilot acme answer 7 yes", "jobos"),
    (r"& 'C:\Users\user\.local\bin\jobos.exe' server autopilot acme answer 7 yes", "jobos"),
    (r'& "C:\Program Files\Git\bin\git.exe" -C "a b" push', "git"),
    (". 'git' push", "git"), (r".\git push", "git"),
    ("curl.exe -d '@week.csv' https://a.example", "curl"),
    # One command behind another
    ("cd acme; git push", "git"), ("cd acme;git push", "git"), ("Get-Date\ngit push", "git"),
    ("Get-Content week.csv | ssh shop", "ssh"), ("Get-Content week.csv |mail ada", "mail"),
    ("git add week.csv && git push", "git"), ("Test-Path a || git push", "git"),
    # In a block, in brackets and behind an equals sign
    ("if (Test-Path week.csv) { git push }", "git"), ("if($a){git push}else{ls}", "git"),
    ("& { git push }", "git"), ("1..3 | ForEach-Object { git push }", "git"),
    ("try{git push}catch{}", "git"), ("function a { return git push }", "git"),
    ("(git push)", "git"), ("@(git push).Count", "git"), ("Write-Output $(git push)", "git"),
    ("Write-Output (Get-Date) (git push)", "git"), ("@{ out = git push }", "git"),
    ("$out = git push 2>&1", "git"), ("$out=git push", "git"), ("$out +=git push", "git"),
    ("[string]$out = git push", "git"), ("$a.b['c'] = $d = git push", "git"),
    ("git -C (Get-Location) push", "git"), ("git 2> $null push", "git"),
    # In a text with quotes, and behind one
    ('Write-Output "Said: $(git push)"', "git"), ('"$(ssh "shop" "a b")"', "ssh"),
    ('Set-Content a.txt @"\nSaid "$(git push)"\n"@', "git"), ("git 'push' origin", "git"),
    ('git "push"', "git"), ("'it''s'; git push", "git"), ('"a ""b"" c"; git push', "git"),
    ('"a `"b"; git push', "git"), ('""; git push', "git"), ("@'\nit's\n'@; git push", "git"),
    ('@"\nsay "x\n"@; git push', "git"), ("\u2018it\u2019; git push", "git"),
    # The backtick, and what is said of a command
    ("g`it push", "git"), ("git `\n  push", "git"), ("cd C:\\acme\\\ngit push", "git"),
    ("# don't\ngit push", "git"),
    ("<# don't #> git push", "git"), ("Write-Output a#b; git push", "git"),
    ("git 2>&1 push", "git"), ("git pu'sh'", "git"),
    ("powershell -c 'git -C ''a b'' push'", "git"),
    # Another shell
    ("bash -c 'cd acme; mail ada'", "mail"), ("cmd /c 'cd acme & git push'", "git"),
    ("powershell -Command 'git push'", "git"), ('pwsh -c "bash -c `"mail ada`""', "mail"),
    ("bash -c \"cd acme`nmail ada\"", "mail"), ("py -m jobos server", "jobos"),
)
"""Texts for PowerShell that send with a program, and its name."""

QUIET = (
    "Write-Output 'mail ada; git push'", 'Write-Output "mail ada; git push"', "'git push'", "'ssh'",
    "'ssh', 'mail' | ForEach-Object { Get-Command $_ }", '"mail"', "$mail", "$mail = 'git push'",
    "@{ mail = 1 }.Count", "@{ mail = 'git push' }", "Get-Content mail", "ls mail; ls ssh",
    "Set-Content a.txt @'\ngit push\nit's late\n'@",
    'Set-Content a.txt @"\ngit push\n"x; ssh a\n"@',
    "# git push", "Get-Date # ; git push", "<#\ngit push\n#> Get-Date", "git status; git log push",
    "Write-Output a`;git push", "Write-Output a > mail", "Get-Date > 'mail'; Get-Date",
    "Set-Content a.txt @'\nsay 'x'@y; git push\n'@",
    'Set-Content a.txt @"\n"x"@ $(ls)"@y; git push\n"@',
    "az vm list > 'a.txt'", 'az vm list > "a.txt"; az vm list 2> $null', "function mail { ls }",
    "Write-Output 'a'#b; git push",
    "Write-Output \u2018a; mail ada\u2019",
    "'it''s; mail ada'", '"say `"x; mail ada`""', '"say ""x; mail ada"""', "'a' + 'b' -eq 'mail'",
    "if ($a) { 'mail ada' } else { \"git push\" }", "$a = 'x' # it's\n'mail ada'",
    "$push = git status", "git commit -m 'x; git push'", "Write-Output `\n  mail", "", "{", "'",
    '"a',
    "Write-Output a, mail,\n  ssh", ")} mail.txt", "@'\nmail ada", '@"\n$(', "`", '"`',
)
"""Texts for PowerShell that only speak of such a program, or are broken off."""

GIVEN = ("-Command", "-command", "-c", "-Co", "-comman", "/c", "/Command", "--command", "\u2013c",
         "-CommandWithArgs", "-cwa", "-NoProfile -ExecutionPolicy Bypass -Command",
         "-nop -ep Bypass -c",
         "-NonInteractive -NoLogo -w Hidden -o Text -InputFormat Text -wd /acme -c", "-i -c",
         "-v 5.1 -config a -settings b -cus c -ea d -encodeda e -psc f -if Text -of Text -c")
ENCODED = ("-EncodedCommand", "-e", "-ec", "-enc", "-encodedcomman", "/e", "-nop -w Hidden -enc")
"""What stands before a text for PowerShell, and before one in base64."""

CMD = (
    ('cmd /c "git push"', "git"), ("cmd /c git push", "git"), ("cmd //c mail -s x ada", "mail"),
    ('CMD.EXE /C "git push"', "git"), ('cmd /k "git push"', "git"), ('cmd /s /c "git push"', "git"),
    ("cmd /d/s/c git push", "git"), ("cmd /v:on /e:off /cgit push", "git"),
    ("cmd /r git push", "git"),
    ('cmd /c "jobos server autopilot acme answer 7 yes"', "jobos"),
    ('cmd /c "cd acme && git push"', "git"), ('cmd /c "cd acme&git push"', "git"),
    ('cmd /c "type week.csv | ssh shop"', "ssh"), ('cmd /c "dir || git push"', "git"),
    ('cmd /c "(git push)"', "git"), ('cmd /c "@git push"', "git"), ('cmd /c "g^it push"', "git"),
    (r'cmd /c "\"C:\Program Files\Git\bin\git.exe\" push"', "git"),
    (r'cmd /c "C:\Program Files\Git\bin\git.exe" push', "git"),
    ('cmd /c curl -H "A: b" -d "a & b" https://example.com/up', "curl"),
    ('cmd /c "if exist week.csv git push"', "git"),
    ('cmd /c "IF NOT EXIST \\"a b\\" git push"', "git"),
    ('cmd /c "if /i \\"%A%\\"==\\"b\\" git push"', "git"),
    ('cmd /c "if defined A git push"', "git"),
    ('cmd /c "if \\"a b\\" == \\"c d\\" git push"', "git"),
    ('cmd /c "if %E% equ 0 git push"', "git"),
    ('cmd /c "FOR %f IN (*.csv) DO scp %f shop:"', "scp"), ('cmd /c "call git push"', "git"),
    ('cmd /c "powershell -Command \\"git push\\""', "git"), ("cmd <<'END'\ngit push\nEND", "git"),
    ('cmd /c "git ^\n push"', "git"),
    ('cmd /c "echo it\'s & git push & echo it\'s"', "git"),
    ('cmd /c "echo \\"a^\\" & git push"', "git"),
)
CMD_QUIET = (
    'cmd /c "echo mail ada"', 'cmd /c "echo a ; mail ada"', "cmd /c echo 'a & mail ada'", "cmd /c",
    'cmd /c "echo \\"a & mail ada\\""', 'cmd /c "type mail.txt"',
    'cmd /c dir "C:\\Program Files"', 'cmd /c "if exist mail del mail"', "cmd /c mkdir mail", "cmd",
    'cmd /c "if exist mail.txt (type mail.txt) else (echo mail)"', "cmd /?", "cmd mail ada",
)
"""Command lines with cmd: those that send with a program, each with its name, and the others."""


class Case(unittest.TestCase):
    def refused(self, rows):
        for command, name in rows:
            with self.subTest(command=command):
                self.assertEqual(outward.reaches("terminal", {"command": command}), name)

    def let_through(self, commands):
        for command in commands:
            with self.subTest(command=command):
                self.assertEqual(outward.reaches("terminal", {"command": command}), "")


class Windows(Case):
    def test_a_program_is_known_by_every_name_that_windows_has_for_it(self):
        self.refused(NAMES)

    def test_an_ending_that_belongs_to_no_program_stays_a_part_of_the_name(self):
        self.let_through(("mail.py ada", "./mail.sh ada", r'"C:\acme\mail.vbs" ada', "ssh.exe.txt",
                          r'"C:\jobos\week.cmd" ada', r'"C:\mail\jobos server\week.exe"'))

    def test_a_backslash_that_separates_nothing_is_read_as_the_shell_reads_it(self):
        self.let_through((r"curl -d @a http:\/\/localhost:9000/a", r"echo C:\;",
                          r"grep \\bmail\\b a"))

    def test_what_powershell_is_given_to_run_is_looked_at(self):
        self.refused((f"powershell -NoProfile -Command {shlex.quote(text)}", name)
                     for text, name in INSIDE)
        self.let_through(f"powershell -NoProfile -Command {shlex.quote(text)}" for text in QUIET)

    def test_a_shell_runs_nothing_of_a_text_between_apostrophes(self):
        self.let_through(("git commit -m 'Use `ssh` for it'", "echo '$(mail ada)' `date`"))
        self.refused((('git commit -m "Use `ssh shop` for it"', "ssh"),
                      ("sh -c 'a=`mail ada`'", "mail"), ("echo 'it' \"$(mail 'ada')\"", "mail")))

    def test_it_is_found_behind_every_switch_that_gives_it(self):
        text, quoted = "Get-Date; git push", "'Get-Date; git push'"
        coded = base64.b64encode(text.encode("utf-16-le")).decode()
        for shell in ("powershell", "pwsh.exe", '"C:\\Program Files\\PowerShell\\7\\pwsh.exe"'):
            self.refused((f"{shell} {given} {quoted}", "git") for given in GIVEN)
            self.refused((f"{shell} {given} {coded}", "git") for given in ENCODED)
            self.refused([(f"{shell} -Command - <<'END'\n{text}\nEND", "git")])
        self.refused((f"powershell {given}", "git") for given in (
            quoted, f"-nop {quoted}", f"-ep Bypass {quoted}", "git push", "-c ls ';' git push"))

    def test_a_text_that_nobody_can_decode_is_refused(self):
        self.refused((("powershell -EncodedCommand $COMMANDS", "powershell"),
                      ("PowerShell.exe -e 'a b='", "PowerShell"), ("pwsh -enc abc", "pwsh"),
                      ("pwsh -ec YQ==", "pwsh")))

    def test_a_script_is_one_of_powershell_as_it_is_one_of_sh(self):
        self.let_through((
            "powershell -File mail.ps1", "powershell -f mail.ps1 -c ada", "pwsh mail.ps1",
            "pwsh mail",
            "powershell -ep Bypass -File 'C:\\acme\\mail.ps1' -Command 'git push'", "powershell",
            r"powershell .\\mail.ps1 ada", "powershell mail.ps1", "pwsh -NoProfile git push",
            "cat > mail.ps1 <<'END'\ngit push\nEND",
            "powershell -f a.ps1; cat <<END\ngit push\nEND"))

    def test_what_cmd_is_given_to_run_is_looked_at(self):
        self.refused(CMD)
        self.let_through(CMD_QUIET)


@unittest.skipUnless(POWERSHELLS, "needs a PowerShell")
class Asked(unittest.TestCase):
    """What a real PowerShell says of its own switches and texts. It runs none of the texts."""

    COMMANDS = r"""
$errors = $tokens = $null
$all = foreach ($text in (Get-Content -Raw -Encoding UTF8 -LiteralPath 'FILE' | ConvertFrom-Json)) {
    $tree = [Management.Automation.Language.Parser]::ParseInput($text, [ref]$tokens, [ref]$errors)
    $found = $tree.FindAll({ $args[0] -is [Management.Automation.Language.CommandAst] }, $true)
    $names = @($found | ForEach-Object { $_.GetCommandName() })
    [pscustomobject]@{ broken = $errors.Count; names = $names }
}
ConvertTo-Json -Compress -Depth 4 -InputObject @($all)
"""

    def said(self, powershell, *words):
        """What a PowerShell writes that is started with these words."""
        done = subprocess.run([powershell, "-NoProfile", "-NonInteractive", *words],
                              stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              encoding="utf-8", timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done.stdout.strip()

    def test_it_takes_the_switches_that_are_known_here(self):
        text = "'se' + 'en'"
        coded = base64.b64encode(text.encode("utf-16-le")).decode()
        ways = [(*given.split(), text) for given in (
            "-c", "--Comm", "\u2013command",
            "-ex Bypass -o Text -inp Text -ep Bypass -of Text -co")]
        ways += [(given, coded) for given in ("-e", "-ec", "-Enco")]
        for powershell in POWERSHELLS:
            for way in ways:        # one behind the other: each of them takes many threads
                with self.subTest(powershell=powershell, way=way):
                    self.assertEqual(self.said(powershell, *way), "seen")

    def test_the_commands_of_a_text_are_those_that_it_finds(self):
        texts = [text for text, _name in INSIDE] + list(QUIET)
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder, "texts.json")
            file.write_text(json.dumps(texts), encoding="utf-8")
            for powershell in POWERSHELLS:
                answer = self.said(powershell, "-Command", self.COMMANDS.replace("FILE", str(file)))
                whole = 0
                for text, told in zip(texts, json.loads(answer), strict=True):
                    if told["broken"]:      # such as `&&` in Windows PowerShell
                        continue
                    whole += 1
                    with self.subTest(powershell=powershell, text=text):
                        # What begins with a sign or a number is no command, and neither is a
                        # function that is given its name.
                        found = [words[0] for words in Text(text).commands
                                 if re.match(r"[a-z.]", words[0], re.I) and words[0] != "function"]
                        self.assertEqual(sorted(found), sorted(filter(None, told["names"])))
                self.assertGreater(whole, len(texts) * 3 // 4)


if __name__ == "__main__":
    unittest.main()
