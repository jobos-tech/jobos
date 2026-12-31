#!/bin/sh
# Installs JobOS for the account that runs this, with uv (https://docs.astral.sh/uv/), and
# brings a JobOS that uv has installed before up to date:
#
#   1. If there is no `uv` command, and no uv in the directory that uv's own installer puts
#      it into, uv is installed first, by that installer.
#   2. `uv tool install` puts JobOS into uv's directory for tools, on the Python named below.
#      Where JobOS is there already and no source is named, `uv tool upgrade` brings it up
#      to date instead, with what was installed beside it. Only if that fails is JobOS
#      installed anew.
#   3. The installed `jobos` is asked for its version, and this says what to run next.
#
# Nothing else is changed: no package manager is run, nothing is started or ended, and
# nothing here needs elevated rights. It stops at the first step that fails, with one line
# that says which.
#
# On a Mac without Xcode's command line tools, the `python3` of macOS and its
# `install_name_tool` are programs of Apple's that open a dialog, which offers to install the
# tools. uv starts both, the second for a Python that it has fetched. So uv is started with
# DEVELOPER_DIR=/var/empty there: the two then look for the tools in that empty directory of
# macOS and end with an error instead. What remains is a warning of uv's that it could not
# patch the install name of its Python's library. That matters for building extensions of
# Python, and JobOS builds none.
#
# Two environment variables change what is fetched:
#
#   JOBOS_SOURCE        what uv installs: a directory, a Git repository as `git+ADDRESS`, or
#                       any other source that uv takes. The default is the packed archive of
#                       the repository's main branch, which uv fetches without Git:
#                       https://github.com/jobos-tech/jobos/archive/refs/heads/main.tar.gz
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

# Starts uv, which itself starts programs of macOS that open a dialog on a Mac without the
# command line tools. Where DEVELOPER_DIR names a directory without tools, they end with an
# error instead. Nothing but uv is given the variable: under it `xcode-select -p` says that
# the tools are there, and JobOS goes by that. So it stands in front of uv itself. In front of
# a function, such as this one, it stays set after the call in some shells, the `sh` of macOS
# among them.
run_uv() {
    if [ -n "$no_tools" ]; then
        DEVELOPER_DIR=/var/empty "$uv" "$@"
    else
        "$uv" "$@"
    fi
}

# All of it is one function that the last line calls. A shell that is handed this text
# through a pipe then runs nothing of a download that broke off, and no program started here
# can take the rest of the text for its own input.
main() {
    from=${JOBOS_SOURCE:-https://github.com/jobos-tech/jobos/archive/refs/heads/main.tar.gz}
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

    # uv goes by authorities that it brings along. A company's proxy that opens encrypted
    # connections closes them again with a certificate of another one, which this system trusts.
    # uv has had three words for trusting that one as well, and passes over any that it does not
    # know. On macOS it goes by the system alone by now. What the person has told it stays.
    system=$(uname -s 2>/dev/null) || system=
    if [ -z "${UV_TLS_CA_STORE:-}${UV_SYSTEM_CERTS:-}${UV_NATIVE_TLS:-}" ]; then
        export UV_SYSTEM_CERTS=true UV_NATIVE_TLS=true
        [ "$system" = Darwin ] || export UV_TLS_CA_STORE=system,bundled
    fi

    # Whether this is a Mac without the command line tools. `xcode-select -p` fails on one, and
    # opens no dialog. A DEVELOPER_DIR that the person has set is passed on as it is. An empty
    # one names no directory and counts as none.
    no_tools=
    if [ -z "${DEVELOPER_DIR:-}" ] && [ "$system" = Darwin ] &&
        ! xcode-select -p >/dev/null 2>&1; then
        no_tools=yes
    fi

    # uv keeps a tool in a directory of the tool's name. Whether JobOS is installed is read
    # there, and not from a `jobos` on the PATH, which can be another program's.
    tools=$(run_uv tool dir) || fail "uv did not say where it keeps its tools"
    bin=$(run_uv tool dir --bin) || fail "uv did not say where it puts the commands of its tools"
    jobos=$bin/jobos
    had= before= beside= receipt=
    if [ -d "$tools/jobos" ]; then
        had=yes
        # What the version at the end is held against. A JobOS that does not run has none.
        before=$("$jobos" --version 2>/dev/null) || before=
        # Whether anything is beside it. uv's receipt has each package in a line of its own then.
        [ ! -r "$tools/jobos/uv-receipt.toml" ] || while read -r line; do
            receipt="$receipt$line
"
            case $line in '{ name = "jobos"'*) ;; '{ name = '*) beside=yes ;; esac
        done <"$tools/jobos/uv-receipt.toml"
    fi

    # Every commit of JobOS carries one version of the package, and uv takes the installed
    # JobOS for a newer archive of that version. So uv is told to install the package of JobOS
    # itself anew, and no other package, wherever it upgrades or installs JobOS.
    upgraded=
    if [ -n "$had" ] && [ -z "${JOBOS_SOURCE:-}" ]; then
        echo "Bringing the installed JobOS up to date, with what was installed beside it."
        if run_uv tool upgrade jobos --reinstall-package jobos; then
            upgraded=yes
        else
            echo "uv could not bring JobOS up to date. Installing it anew from $from"
        fi
    else
        echo "Installing JobOS from $from"
    fi
    if [ -z "$upgraded" ]; then
        # uv does not install over a damaged environment. A command for which it has no receipt
        # it takes for another program's, and removes what it has just made. So a JobOS that does
        # not run or has no receipt is replaced whole. Any other is not: were the source not to
        # build, nothing would be left.
        broken=
        [ -z "$had" ] || { [ -f "$tools/jobos/uv-receipt.toml" ] && "$jobos" --version; } \
            >/dev/null 2>&1 || broken=yes
        run_uv tool install --python "$python" --upgrade --reinstall-package jobos \
            ${broken:+--force} "$from" || fail "uv could not install JobOS from $from"
    fi

    [ -x "$jobos" ] || fail "uv installed JobOS, but there is no jobos command in $bin"
    version=$("$jobos" --version) ||
        fail "the installed JobOS does not run: $jobos --version failed"
    # The version after an install from a directory or from a clone names no commit, and two
    # states of such a source have the same one: whether they differ is not known then.
    same=
    case $version in
        *" ("*")") [ "$version" != "$before" ] || same=yes ;;
    esac

    echo
    if [ -n "$same" ]; then
        echo "JobOS was up to date already: $version"
    elif [ -n "$before" ] && [ "$version" != "$before" ]; then
        echo "Installed: JobOS ${version#jobos }, in the place of ${before#jobos }."
    else
        echo "Installed: $version"
    fi
    call="\"$jobos\""
    [ "$(command -v jobos)" != "$jobos" ] || call=jobos
    if [ -n "$had" ]; then
        if [ -n "$beside" ] && [ -z "$upgraded" ]; then
            # What somebody has added JobOS names itself, with the line that brings it back. An
            # older one does not know how, and of the recognizers alone it says nothing.
            ! JOBOS_RECEIPT=$receipt "$jobos" update --removed 2>/dev/null || beside=
        fi
        echo "Now run this. It starts again what still runs from an older JobOS, and"
        echo "names what does not run, with the line that starts it:"
        echo
        echo "    $call update --finish"
        [ -n "$beside" ] && [ -z "$upgraded" ] || return 0
        echo
        echo "What was installed beside JobOS has to be installed again. Until the"
        echo "recognizers are, no word of a screen or of a call is read. What is recorded"
        echo "by then is read afterward. After the line above, this brings them:"
        echo
        echo "    $call words install"
        return 0
    fi
    echo "Set this computer up with:"
    echo
    if [ "$call" = jobos ]; then echo "    jobos setup"; return 0; fi
    echo "    $call setup"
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
