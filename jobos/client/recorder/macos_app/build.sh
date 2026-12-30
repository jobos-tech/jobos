#!/bin/sh
# Build JobOS.app, the helper application of the recorder on macOS, and sign it.
#
#     sh build.sh [DIRECTORY]
#
# `jobos client helper build` runs this script, on the Mac that is to be recorded and with
# Xcode's command line tools installed. The application is written to DIRECTORY/JobOS.app, and
# to build/JobOS.app beside this script where no directory is named.
#
# It is signed with the code-signing identity that JOBOS_SIGN_IDENTITY names, by its name or its
# SHA-1, and ad hoc without one. JOBOS_SIGN_KEYCHAIN names the file of the keychain that has the
# identity. The codesign of macOS 15 and 26 finds it only where that file is also in the list of
# keychains of the home directory that it runs in: in yours, or in that of JOBOS_SIGN_HOME, which is
# given to the signing alone. `jobos client helper build` sets all three for the certificate that
# JobOS has made on the Mac, which is not in your list.
#
# macOS ties what a person has allowed to the signature. An ad hoc signature stands for one exact
# build, so the permissions have to be given again after a build that differs; they stay for as long
# as every build is signed with one identity.
set -eu

# The oldest macOS whose ScreenCaptureKit delivers the microphone together with the screen.
TARGET=15.0

here=$(cd "$(dirname "$0")" && pwd)
app=${1:-$here/build}/JobOS.app

if [ "$(uname -s)" != Darwin ]; then
    echo "build.sh: JobOS.app can only be built on macOS." >&2
    exit 2
fi

rm -rf "$app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
swiftc -O -swift-version 5 -target "$(uname -m)-apple-macos$TARGET" \
    "$here"/*.swift -o "$app/Contents/MacOS/JobOS"
cp "$here/Info.plist" "$app/Contents/Info.plist"
cp "$here/JobOS.icns" "$app/Contents/Resources/JobOS.icns"

# The hardened runtime lets the application use the microphone and ask a browser by an Apple Event
# only with the entitlements for that.
env ${JOBOS_SIGN_HOME:+"HOME=$JOBOS_SIGN_HOME"} \
    codesign --force --timestamp=none --options runtime --entitlements "$here/JobOS.entitlements" \
    ${JOBOS_SIGN_KEYCHAIN:+--keychain "$JOBOS_SIGN_KEYCHAIN"} -s "${JOBOS_SIGN_IDENTITY:--}" "$app"
codesign --verify --strict "$app"
echo "$app"
