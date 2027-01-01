# Installs JobOS for the account that runs this, with uv (https://docs.astral.sh/uv/), and
# brings a JobOS that uv has installed before up to date:
#
#   1. If there is no `uv` command, and no uv in the directory that uv's own installer puts
#      it into, uv is installed first, by that installer.
#   2. `uv tool install` puts JobOS into uv's directory for tools, on the Python named below.
#      Where JobOS is there already and no source is named, `uv tool upgrade` brings it up
#      to date instead, with what was installed beside it. Only if that fails is JobOS
#      installed anew. While a program of an installed JobOS runs, nothing of it is changed.
#   3. The installed `jobos` is asked for its version, and this says what to run next.
#
# With Smart App Control Windows runs only programs that it trusts. Nobody has signed the
# Python that uv fetches. So where that is on, or Windows may switch it on by itself, JobOS
# is installed on the Python of python.org. If the computer has none, `winget` installs it,
# for this account alone. Where it is on, `jobos.cmd` takes the place of uv's `jobos.exe`.
#
# Nothing else is changed: no package manager is run but for that, nothing is started or
# ended, and nothing here needs elevated rights. It stops at the first step that fails, with
# one line that says which.
#
# Two environment variables change what is fetched:
#
#   JOBOS_SOURCE        what uv installs: a directory, a Git repository as `git+ADDRESS`, or
#                       any other source that uv takes. The default is the packed archive of
#                       the repository's main branch, which uv fetches without Git:
#                       https://github.com/jobos-tech/jobos/archive/refs/heads/main.tar.gz
#   JOBOS_UV_INSTALLER  the address of uv's installer
#                       (default: https://astral.sh/uv/install.ps1)

# All of it runs in a scope of its own, so that nothing of it stays behind in the PowerShell
# that its text was pasted into. It ends with a status only where it runs as a file: to end
# the PowerShell of a person who pasted it would close their window.
& {
    # The full path of the command $name: on the PATH, or in $dirs where they are given.
    function Find-Program($name, $dirs) {
        $path = $env:PATH
        try {
            if ($dirs) { $env:PATH = @($dirs | Where-Object { $_ }) -join [IO.Path]::PathSeparator }
            $found = Get-Command $name -CommandType Application -ErrorAction SilentlyContinue |
                Select-Object -First 1
            if ($found) { return $found.Source }
        } finally { $env:PATH = $path }
    }

    # The paths of the programs that run from the directory $root. Windows does not tell
    # the path of every process, as of one of another account, and such a one is left out.
    function Find-Running($root) {
        $under = $root + [IO.Path]::DirectorySeparatorChar
        foreach ($process in Get-Process) {
            $path = $null
            try { $path = $process.Path } catch { }
            if ($path -and $path.StartsWith($under, "OrdinalIgnoreCase")) { $path }
        }
    }

    # The last line that $program answers to the words after it; nothing where it fails. uv and
    # jobos write UTF-8. PowerShell takes that for the encoding of its console, on most computers
    # an older one, and a home with an accent in its name comes out as a path that is not there.
    # The ISE has no console, and so no encoding to change, before a program has run in it.
    function Read-Answer($program) {
        $was = [Console]::OutputEncoding
        $set = { [Console]::OutputEncoding = New-Object Text.UTF8Encoding $false }
        try {
            try { & $set } catch { try { $null = cmd /c rem; & $set } catch { } }
            $said = & $program @args | Select-Object -Last 1
            if ($LASTEXITCODE -eq 0) { $said }
        } finally {
            try { [Console]::OutputEncoding = $was } catch { }
        }
    }

    # The version that the `jobos` in the directory $bin gives; nothing where it does not run.
    function Read-Version($bin) {
        $jobos = Find-Program "jobos" @($bin)
        try { if ($jobos) { Read-Answer $jobos --version 2>$null } } catch { }
    }

    # The state of Smart App Control: 1 is on, and 2 the evaluation, after which Windows may
    # switch it on. Nothing where it is off or not there.
    function Read-State {
        $key = "HKLM\SYSTEM\CurrentControlSet\Control\CI\Policy"
        $reg = Find-Program "reg"
        try {
            $said = if ($reg) { & $reg query $key /v VerifiedAndReputablePolicyState 2>$null }
            if ("$said" -match "REG_DWORD\s+0x([12])\b") { $Matches[1] }
        } catch { }
    }

    # The Python of python.org in this version, where its installer puts it for this account or
    # for all of them.
    function Find-Signed($version) {
        $name = "Python" + $version.Replace(".", "")
        foreach ($root in "$env:LOCALAPPDATA/Programs/Python", $env:ProgramFiles) {
            foreach ($end in "", "-arm64") {
                $path = "$root/$name$end/python.exe"
                if (Test-Path -LiteralPath $path) { return (Get-Item -LiteralPath $path).FullName }
            }
        }
    }

    # When the file at this path was written; nothing where there is none.
    function Read-Time($path) {
        if (Test-Path -LiteralPath $path) { (Get-Item -LiteralPath $path).LastWriteTimeUtc }
    }

    try {
        # uv goes by the authorities that Windows trusts, and before 0.14 by a list of its own. That
        # lacks the one of a company whose proxy opens encrypted connections, so it is told.
        $told = -not ($env:UV_TLS_CA_STORE -or $env:UV_SYSTEM_CERTS -or $env:UV_NATIVE_TLS)
        if ($told) { $env:UV_SYSTEM_CERTS = "true" }

        # The Python that uv installs JobOS on, and fetches where the computer has none of
        # it. The packages of the speech recognizer are built for it on every system.
        $python = "3.13"
        $from = $env:JOBOS_SOURCE
        if (-not $from) {
            $from = "https://github.com/jobos-tech/jobos/archive/refs/heads/main.tar.gz"
        }
        $installer = $env:JOBOS_UV_INSTALLER
        if (-not $installer) { $installer = "https://astral.sh/uv/install.ps1" }

        $uv = Find-Program "uv"
        if (-not $uv) {
            # Where uv's installer puts uv. An earlier run may have put it there: the directory
            # is on the PATH of terminals that were opened afterward, and of no other.
            $uvDirs = @($env:XDG_BIN_HOME, (Join-Path (Join-Path $HOME ".local") "bin"))
            $uv = Find-Program "uv" $uvDirs
        }
        if (-not $uv) {
            Write-Host "JobOS is installed with uv, which this computer does not have yet."
            Write-Host "Installing uv first, with its own installer from $installer"
            # In a PowerShell of its own, as uv's instructions run it. The ISE takes no such words.
            $shell = (Get-Process -Id $PID).Path
            if ($shell -like "*\powershell_ise.exe") { $shell = Join-Path $PSHOME "powershell.exe" }
            & $shell -NoProfile -ExecutionPolicy Bypass -Command "irm '$installer' | iex"
            if ($LASTEXITCODE -ne 0) { throw "uv's installer from $installer failed" }
            $uv = Find-Program "uv" $uvDirs
            if (-not $uv) { $uv = Find-Program "uv" }
            if (-not $uv) {
                throw "uv was installed, but it is not found; try again in a new terminal"
            }
        }

        # uv keeps a tool in a directory of the tool's name. Whether JobOS is installed is
        # read there, and not from a `jobos` on the PATH, which can be another program's.
        $tools = Read-Answer $uv tool dir
        if (-not $tools) { throw "uv did not say where it keeps its tools" }
        $bin = Read-Answer $uv tool dir --bin
        if (-not $bin) { throw "uv did not say where it puts the commands of its tools" }
        $tool = Join-Path $tools "jobos"
        $had = Test-Path -LiteralPath $tool -PathType Container

        # Windows cannot replace a program that runs: uv would remove the installed JobOS in part
        # and leave no `jobos` command. The server, the recorder and the icon run from $tool.
        if ($had -and (Find-Running $tool)) {
            $jobos = Find-Program "jobos" @($bin)
            $call = if ((Find-Program "jobos") -eq $jobos) { "jobos" } else { "& `"$jobos`"" }
            Write-Host "JobOS runs on this computer, and Windows cannot replace a program that"
            if (Test-Path -LiteralPath "$tool/uv-receipt.toml") {
                Write-Host "runs. Nothing was changed. This brings JobOS up to date all the same:`n"
                Write-Host "    $call update`n`nTo use the install line instead:`n"
            } else {        # without which uv upgrades nothing, so `jobos update` cannot either
                Write-Host "runs. Nothing was changed. To bring JobOS up to date:`n"
            }
            Write-Host "  1. End the recorder, server and icon:`n`n         $call client stop"
            Write-Host "         $call server stop`n         $call client icon off`n"
            Write-Host '     Close every AI agent that was given `jobos mcp`. If `jobos` no longer'
            Write-Host "     answers, end JobOS's pythonw.exe and python.exe tasks in Task Manager."
            Write-Host "  2. Run the install line again.`n  3. Start again only what ran before," `
                "now and at each login. The icon comes`n     with the recorder:`n"
            Write-Host "         $call server autostart on`n         $call client autostart on`n"
            throw "a program of JobOS runs from $tool, so nothing was changed"
        }
        $before = Read-Version $bin
        $left = -not $before -and (Find-Program "jobos" @($bin))
        $state = Read-State
        $exe = Join-Path $bin "jobos.exe"
        $written = Read-Time $exe
        # Whether anything is beside it. uv's receipt has each package in a line of its own then.
        $receipt = if ($had) { Get-Content -LiteralPath (Join-Path $tool "uv-receipt.toml") `
            -Encoding UTF8 -ErrorAction SilentlyContinue }
        $beside = $receipt -match '^\s*\{ name = "(?!jobos")'

        # Windows refuses a new library until Microsoft's service knows it, so uv takes none there
        # that is younger than a week (`jobos/app_control.py`). uv leaves what is installed, so it
        # chooses all anew where its receipt does not have that limit, which JobOS knows by the
        # seconds. An upgrade holds to the limit of the receipt until it is given another one.
        $limited = $receipt -match '^exclude-newer = .*T00:00:07Z'
        $age = @(if ($state) {
            "--exclude-newer", [DateTime]::UtcNow.AddDays(-7).ToString("yyyy-MM-dd'T00:00:07Z'",
                [Globalization.CultureInfo]::InvariantCulture)
            if ($had -and -not $limited) { "--reinstall" }
        } elseif ($limited) { "--exclude-newer", "2999-12-31T00:00:00Z" })

        # Every commit of JobOS carries one version of the package, and uv takes the installed
        # JobOS for a newer archive of that version. So uv is told to install the package of
        # JobOS itself anew, and no other package, wherever it upgrades or installs JobOS.
        # A JobOS that Windows refuses would stay on its Python, so that one is installed anew.
        $upgraded = $false
        if ($had -and -not $env:JOBOS_SOURCE -and -not ($left -and $state -eq 1)) {
            Write-Host "Bringing the installed JobOS up to date, with what was installed beside it."
            & $uv tool upgrade jobos --reinstall-package jobos @age
            $upgraded = $LASTEXITCODE -eq 0
            if (-not $upgraded) {
                Write-Host "uv could not bring JobOS up to date. Installing it anew from $from"
            }
        } else {
            Write-Host "Installing JobOS from $from"
        }
        if (-not $upgraded -and $state) {
            Write-Host "Windows runs only programs that it trusts here, or may begin to (Smart App"
            Write-Host "Control). So JobOS is installed on python.org's Python, which is signed."
            $signed = Find-Signed $python
            $winget = Find-Program "winget"
            if (-not ($signed -or $winget)) {   # a new account has it after some minutes, or now
                $ProgressPreference = "SilentlyContinue"    # its bar would stay until the end
                try { Add-AppxPackage -RegisterByFamilyName -ErrorAction Stop `
                    -MainPackage "Microsoft.DesktopAppInstaller_8wekyb3d8bbwe" } catch { }
                $winget = Find-Program "winget"
            }
            if (-not $signed -and $winget) {
                Write-Host "Installing Python $python first, for this account alone, with winget."
                & $winget install --id "Python.Python.$python" --exact --source winget `
                    --scope user --silent --accept-package-agreements --accept-source-agreements
                $signed = Find-Signed $python
            }
            if (-not $signed) {     # the page is that of the last one with an installer
                throw "JobOS needs the Python $python of python.org here, and winget could not " +
                    "bring it. Run the install line again in a few minutes, or install it from " +
                    "https://www.python.org/downloads/release/python-31317/ first"
            }
            $python = $signed
        }
        if (-not $upgraded) {
            # uv does not install over a damaged environment. A command for which it has no
            # receipt it takes for another program's, and removes what it has just made. So a
            # JobOS that does not run, has no receipt or has left its command alone is replaced
            # whole. Any other is not: were the source not to build, nothing would be left. One that
            # Windows can have refused is not started again: each refusal shows the person a window.
            $whole = -not ($left -and $state) -and
                (Test-Path -LiteralPath "$tool/uv-receipt.toml") -and (Read-Version $bin)
            $force = @(if ($left -or ($had -and -not $whole)) { "--force" })
            & $uv tool install --python $python --upgrade --reinstall-package jobos `
                @age @force $from
            if ($LASTEXITCODE -ne 0) { throw "uv could not install JobOS from $from" }
        }

        # Windows refuses a jobos.exe that uv has just written, so JobOS puts plain files there.
        if ($state -eq 1 -and (Read-Time $exe) -ne $written) {
            & (Find-Program "python" @("$tool/Scripts")) -P -m jobos.app_control
        }

        $jobos = Find-Program "jobos" @($bin)
        if (-not $jobos) { throw "uv installed JobOS, but there is no jobos command in $bin" }
        $version = Read-Answer $jobos --version
        if (-not $version) { throw "the installed JobOS does not run: $jobos --version failed" }

        Write-Host ""
        # A version that names no commit is that of every state of a directory or a clone.
        $same = $version -ceq $before -and $version -clike "* (*)"
        if ($same) { Write-Host "JobOS was up to date already: $version" }
        elseif (-not $before -or $version -ceq $before) { Write-Host "Installed: $version" }
        else { Write-Host ("Installed: JobOS {0}, in the place of {1}." -f
            ($version, $before -creplace "^jobos ")) }
        $call = if ((Find-Program "jobos") -eq $jobos) { "jobos" } else { "& `"$jobos`"" }
        if ($had -or $left) {
            if ($beside -and -not $upgraded) {
                # What somebody has added JobOS names itself, with the line that brings it back.
                # An older one does not know how, and of the recognizers alone it says nothing.
                $env:JOBOS_RECEIPT = $receipt -join "`n"
                try { & $jobos update --removed 2>$null; $beside = $LASTEXITCODE -ne 0 } catch { }
                $env:JOBOS_RECEIPT = $null
            }
            Write-Host "Now run this. It starts again what still runs from an older JobOS, and"
            Write-Host "names what does not run, with the line that starts it:`n"
            Write-Host "    $call update --finish"
            if (-not $beside -or $upgraded) { return }
            Write-Host "`nWhat was installed beside JobOS has to be installed again. Until the"
            Write-Host "recognizers are, no word of a screen or of a call is read. What is recorded"
            Write-Host "by then is read afterward. After the line above, this brings them:`n"
            Write-Host "    $call words install"
            return
        }
        Write-Host "Set this computer up with:`n"
        if ($call -eq "jobos") { Write-Host "    jobos setup"; return }
        Write-Host "    $call setup`n"
        # A PowerShell that uv's installer has just run in does not find uv by its name either.
        if (Find-Program "uv") {
            Write-Host 'PowerShell does not find the jobos command by its name yet.'
            Write-Host '`uv tool update-shell` puts it on the PATH of terminals opened afterward.'
        } else {
            Write-Host "PowerShell finds neither jobos nor uv by its name yet. Open a new terminal:"
            Write-Host "uv's installer has put both on the PATH of terminals opened afterward."
        }
    } catch {
        $Host.UI.WriteErrorLine("jobos: " + $_.Exception.Message)   # the ISE has no console
        if ($PSCommandPath) { exit 1 }
    } finally { if ($told) { $env:UV_SYSTEM_CERTS = $null } }
}
