#!/bin/sh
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
#                       (default: https://astral.sh/uv/install.sh)

set -u

# The Python that uv installs JobOS on, and fetches where the computer has none of it. The
# packages of the speech recognizer, which can be installed beside JobOS later, are built
# for it on every system.
python=3.13

fail() {
    echo "jobos: $1" >&2
    exit 1
}

# Prints the uv in the directory that uv's installer puts it into, where there is one. An
# earlier run may have put it there: the directory is on the PATH of shells that were opened
# afterward, and of no other.
installed_uv() {
    for dir in "${XDG_BIN_HOME:-$HOME/.local/bin}" "$HOME/.local/bin"; do
        if [ -x "$dir/uv" ]; then
            printf '%s\n' "$dir/uv"
            return 0
        fi
    done
    return 1
}

# All of it is one function that the last line calls. A shell that is handed this text
# through a pipe then runs nothing of a download that broke off, and no program started here
# can take the rest of the text for its own input.
main() {
    from=${JOBOS_SOURCE:-git+https://github.com/jobos-tech/jobos}
    installer=${JOBOS_UV_INSTALLER:-https://astral.sh/uv/install.sh}

    uv=$(command -v uv) || uv=$(installed_uv) || uv=
    if [ -z "$uv" ]; then
        echo "JobOS is installed with uv, which this computer does not have yet."
        echo "Installing uv first, with its own installer from $installer"
        if command -v curl >/dev/null 2>&1; then
            fetched=$(curl -LsSf "$installer") ||
                fail "uv's installer could not be fetched from $installer"
        elif command -v wget >/dev/null 2>&1; then
            fetched=$(wget -qO- "$installer") ||
                fail "uv's installer could not be fetched from $installer"
        else
            fail "neither curl nor wget is here to fetch uv's installer from $installer"
        fi
        printf '%s\n' "$fetched" | sh || fail "uv's installer from $installer failed"
        uv=$(installed_uv) || uv=$(command -v uv) ||
            fail "uv was installed, but it is not found; try again in a new terminal"
    fi

    echo "Installing JobOS from $from"
    "$uv" tool install --python "$python" --upgrade "$from" ||
        fail "uv could not install JobOS from $from"

    bin=$("$uv" tool dir --bin) || fail "uv did not say where it puts the commands of its tools"
    jobos=$bin/jobos
    [ -x "$jobos" ] || fail "uv installed JobOS, but there is no jobos command in $bin"
    version=$("$jobos" --version) ||
        fail "the installed JobOS does not run: $jobos --version failed"

    echo
    echo "Installed: $version"
    echo "Set this computer up with:"
    echo
    if [ "$(command -v jobos)" = "$jobos" ]; then
        echo "    jobos setup"
        return 0
    fi
    echo "    \"$jobos\" setup"
    echo
    # `uv tool update-shell` helps a shell that finds uv by its name. One that does not, as
    # the one that uv's installer has just run in, cannot run that command either.
    if command -v uv >/dev/null 2>&1; then
        echo "This shell does not find the jobos command by its name yet. \`uv tool update-shell\`"
        echo "puts it on the PATH of terminals that are opened afterward."
    else
        echo "This shell finds neither jobos nor uv by its name yet. Open a new terminal:"
        echo "uv's installer has put both on the PATH of terminals opened afterward."
    fi
}

main
