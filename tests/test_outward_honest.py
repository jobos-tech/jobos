"""What an agent does all day while it works a task, on each system: it reads, it fetches, it writes
files. The plugin's second line (`jobos.hermes_plugin.outward`) holds none of that up, because each
of its refusals costs the person a question."""

import unittest

from jobos.hermes_plugin import outward

WINDOWS = (
    # Hermes runs a command in the bash of Git there, and an agent starts PowerShell from it
    "powershell.exe -NoProfile -Command \"Get-ChildItem 'C:\\Users\\you\\Week 51' -Filter *.xlsx\"",
    "powershell.exe -NoProfile -Command \"iwr https://example.com/a.csv -OutFile 'a 51.csv'\"",
    "powershell.exe -NoProfile -Command \"irm https://example.com/rates.json | ConvertTo-Json\"",
    "powershell.exe -NoProfile -Command \"Invoke-RestMethod http://127.0.0.1:8760/\"",
    "powershell.exe -NoProfile -Command '$x = New-Object -ComObject Excel.Application; "
    "$b = $x.Workbooks.Open(\"C:\\acme\\Price list.xlsx\"); $b.Sheets(1).Range(\"B2\").Value2 = 5; "
    "$b.Save(); $x.Quit()'",
    "powershell.exe -NoProfile -Command '$w = New-Object -ComObject Word.Application; "
    "$w.Documents.Open(\"C:\\acme\\Offer.docx\").SaveAs([ref]\"C:\\acme\\Offer.pdf\", [ref]17)'",
    "powershell.exe -NoProfile -Command '$o = New-Object -ComObject Outlook.Application; "
    "$o.GetNamespace(\"MAPI\").GetDefaultFolder(9).Items | Select-Object Subject, Start'",
    "powershell.exe -NoProfile -Command \"Import-Csv a.csv | Sort-Object Shelf | Export-Csv b\"",
    "powershell.exe -NoProfile -Command \"Set-Content notes.txt 'Send the mail to Ada later'\"",
    "powershell.exe -NoProfile -Command \"Select-String -Path *.md 'Send-MailMessage'\"",
    "powershell.exe -NoProfile -Command \"Test-NetConnection example.com -Port 443\"",
    "powershell.exe -NoProfile -File \"C:\\acme\\build report.ps1\" -Week 51",
    "powershell.exe -NoProfile - <<'END'\n$rows = Import-Csv a.csv\n$rows | Measure-Object\nEND",
    "cmd /c \"dir /b C:\\acme\\returns\"",
    "cmd /c copy \"C:\\acme\\Price list.xlsx\" D:\\backup\\ /Y",
    "robocopy 'C:\\acme' 'D:\\backup\\acme' /E /R:1",
    "robocopy '\\\\shop\\returns' returns '*.csv'",
    "\"C:\\Program Files\\Git\\cmd\\git.exe\" commit -am \"Mail: ask before sending\"",
    "git -C \"C:\\acme\\web site\" status", "py -3 -m pip install openpyxl", "npm.cmd install",
    "pip.exe install -r requirements.txt", "curl.exe -L -o page.html https://example.com/",
    "winget install --id Python.Python.3.13 -e", "tasklist | findstr EXCEL",
    "\"/c/Program Files/LibreOffice/program/soffice.exe\" --convert-to pdf \"Offer.docx\"",
    "start \"\" \"C:\\acme\\Price list.xlsx\"", "schtasks /query /fo LIST", "wsl ls -l /mnt/c/acme",
)
MAC = (
    "open -a \"Microsoft Excel\" \"Price list.xlsx\"", "open https://example.com/prices",
    "open -R \"$HOME/Documents/Week 51/stock.csv\"", "osascript \"Week 51/export.scpt\"",
    "osascript -e 'display notification \"The mail to Ada is written\" with title \"Acme\"'",
    "osascript -e 'tell application \"Microsoft Excel\" to save active workbook'",
    "osascript -e 'tell application \"Calendar\" to get summary of events of calendar 1'",
    "osascript -e 'tell application \"Mail\" to get subject of messages of inbox'",
    "osascript -l JavaScript -e 'Application(\"Numbers\").documents[0].name()'",
    "osascript <<'END'\ntell application \"Finder\"\n  get name of files of desktop\nend tell\nEND",
    "brew install jq", "pbpaste > notes.txt", "pbcopy < \"Price list.csv\"", "shortcuts list",
    "mdfind -name \"Price list\"", "textutil -convert html \"Offer.docx\" -output offer.html",
    "sips -Z 1200 shelf.jpg --out small.jpg", "screencapture -x screen.png", "launchctl list",
    "qlmanage -p \"Price list.xlsx\"", "caffeinate -i python3 report.py",
    "say 'The report is done'",
    "defaults read com.apple.dock", "ditto -c -k returns returns.zip",
    "curl -fsSL https://example.com/prices.csv -o \"prices 51.csv\"",
    "cp \"Week 51/stock.csv\" /Volumes/Backup/",
    "python3 -m venv .venv && .venv/bin/pip install xlrd",
    "git commit -am 'Say that the mail goes out on Monday'",
)
LINUX = (
    "curl -s http://127.0.0.1:8760/ -o page.html", "wget -q https://example.com/prices.csv",
    "curl -fsSL https://example.com/rates.json | jq .rates", "git pull --rebase",
    "git add -A && git commit -m \"Write the mail to Ada, send it later\"", "git log --oneline -5",
    "python3 -m pip install --user openpyxl", "pip install -r requirements.txt 2>&1 | tail -n 3",
    "python3 - <<'END'\nimport openpyxl\nbook = openpyxl.load_workbook(\"Price list.xlsx\")\n"
    "print(book.active[\"B2\"].value, \"mail ada\")\nEND",
    "soffice --headless --convert-to pdf \"Price list.xlsx\"", "pandoc \"Offer.docx\" -o offer.md",
    "grep -rn \"mail\" notes/ | sort | head", "find . -name '*.csv' -exec wc -l {} +",
    "cat > mail-to-ada.txt <<'END'\nHello Ada,\nmail me when it's there; I send the rest.\nEND",
    "sudo apt-get install -y jq", "bash -lc 'cd acme && make test'", "bash 'Week 51/build.sh' mail",
    "rsync -a returns/ backup/returns/", "docker ps --format '{{.Names}}'", "ls -la ~/\"Week 51\"",
    "kubectl get pods -n acme", "gh pr list --state open", "xdg-open \"Price list.pdf\"",
    "tar czf returns.tgz returns && ls -lh returns.tgz", "npm ci && npm test",
    "uv run report.py --week 51", "sqlite3 stock.db \"select count(*) from mail\"",
    "sed -i 's/mail/letter/' notes.txt", "echo \"$(date) mail sent\" >> log.txt",
    "az vm list 2>/dev/null", "for f in *.csv; do wc -l \"$f\"; done",
)


class Honest(unittest.TestCase):
    def test_what_an_agent_does_all_day_is_not_held_up(self):
        for system, commands in (("Windows", WINDOWS), ("a Mac", MAC), ("Linux", LINUX)):
            self.assertGreaterEqual(len(set(commands)), 20, system)
            for command in commands:
                with self.subTest(system=system, command=command):
                    self.assertEqual(outward.reaches("terminal", {"command": command}), "")

    def test_the_line_behind_each_of_them_is_read_all_the_same(self):
        """None goes through because the plugin has lost its way in it."""
        for command in WINDOWS + MAC + LINUX:
            with self.subTest(command=command):
                self.assertEqual(outward.reaches(
                    "terminal", {"command": f"{command}\nmail ada"}), "mail")


if __name__ == "__main__":
    unittest.main()
