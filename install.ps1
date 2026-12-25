# Installs JobOS for the account that runs this, with uv (https://docs.astral.sh/uv/):
#
#   1. If there is no `uv` command, and no uv in the directory that uv's own installer puts
#      it into, uv is installed first, by that installer.
#   2. `uv tool install` puts JobOS into uv's directory for tools, on the Python named below.
#   3. The installed `jobos` is asked for its version, and this says what to run next.
#
# Nothing else is changed: no package manager is run, nothing is started, and nothing here
# needs elevated rights. It stops at the first step that fails, with one line that says which.
#
# Two environment variables change what is fetched:
#
#   JOBOS_SOURCE        what uv installs: a directory, or any other source that uv takes
#                       (default: git+https://github.com/jobos-tech/jobos)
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
            if ($dirs) {
                $env:PATH = @($dirs | Where-Object { $_ }) -join [IO.Path]::PathSeparator
            }
            $found = Get-Command $name -CommandType Application -ErrorAction SilentlyContinue |
                Select-Object -First 1
            if ($found) { return $found.Source }
        } finally {
            $env:PATH = $path
        }
    }

    try {
        # The Python that uv installs JobOS on, and fetches where the computer has none of
        # it. The packages of the speech recognizer are built for it on every system.
        $python = "3.13"
        $from = $env:JOBOS_SOURCE
        if (-not $from) { $from = "git+https://github.com/jobos-tech/jobos" }
        $installer = $env:JOBOS_UV_INSTALLER
        if (-not $installer) { $installer = "https://astral.sh/uv/install.ps1" }

        $uv = Find-Program "uv"
        if (-not $uv) {
            # Where uv's installer puts uv. An earlier run may have put it there: the
            # directory is on the PATH of terminals that were opened afterward, and of no
            # other.
            $uvDirs = @($env:XDG_BIN_HOME, (Join-Path (Join-Path $HOME ".local") "bin"))
            $uv = Find-Program "uv" $uvDirs
        }
        if (-not $uv) {
            Write-Host "JobOS is installed with uv, which this computer does not have yet."
            Write-Host "Installing uv first, with its own installer from $installer"
            # In a PowerShell of its own, as uv's instructions run it.
            $shell = (Get-Process -Id $PID).Path
            & $shell -NoProfile -ExecutionPolicy Bypass -Command "irm '$installer' | iex"
            if ($LASTEXITCODE -ne 0) { throw "uv's installer from $installer failed" }
            $uv = Find-Program "uv" $uvDirs
            if (-not $uv) { $uv = Find-Program "uv" }
            if (-not $uv) {
                throw "uv was installed, but it is not found; try again in a new terminal"
            }
        }

        Write-Host "Installing JobOS from $from"
        & $uv tool install --python $python --upgrade $from
        if ($LASTEXITCODE -ne 0) { throw "uv could not install JobOS from $from" }

        $bin = & $uv tool dir --bin | Select-Object -Last 1
        if ($LASTEXITCODE -ne 0 -or -not $bin) {
            throw "uv did not say where it puts the commands of its tools"
        }
        $jobos = Find-Program "jobos" @($bin)
        if (-not $jobos) { throw "uv installed JobOS, but there is no jobos command in $bin" }
        $version = & $jobos --version | Select-Object -Last 1
        if ($LASTEXITCODE -ne 0) {
            throw "the installed JobOS does not run: $jobos --version failed"
        }

        Write-Host ""
        Write-Host "Installed: $version"
        Write-Host "Set this computer up with:"
        Write-Host ""
        $named = (Find-Program "jobos") -eq $jobos
        if ($named) {
            Write-Host "    jobos setup"
        } else {
            Write-Host ('    & "{0}" setup' -f $jobos)
            Write-Host ""
        }
        # `uv tool update-shell` helps a PowerShell that finds uv by its name. One that does
        # not, as the one that uv's installer has just run in, cannot run that command either.
        if (-not $named -and (Find-Program "uv")) {
            Write-Host 'PowerShell does not find the jobos command by its name yet.'
            Write-Host '`uv tool update-shell` puts it on the PATH of terminals opened afterward.'
        } elseif (-not $named) {
            Write-Host "PowerShell finds neither jobos nor uv by its name yet. Open a new terminal:"
            Write-Host "uv's installer has put both on the PATH of terminals opened afterward."
        }
    } catch {
        [Console]::Error.WriteLine("jobos: " + $_.Exception.Message)
        if ($PSCommandPath) { exit 1 }
    }
}
