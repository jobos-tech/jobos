#!/bin/sh
# Build JobOS.app, the helper application of the recorder on macOS, and sign it.
#
#     sh helpers/macos/build.sh [DIRECTORY]
#
# Run it on the Mac that is to be recorded, with Xcode's command line tools installed. The
# application is written to DIRECTORY/JobOS.app, and to build/JobOS.app beside this script where
# no directory is named. It is signed ad hoc, or with the code-signing identity that
# JOBOS_SIGN_IDENTITY names; README.md says what difference that makes.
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
mkdir -p "$app/Contents/MacOS"
swiftc -O -swift-version 5 -target "$(uname -m)-apple-macos$TARGET" \
    "$here/JobOS.swift" -o "$app/Contents/MacOS/JobOS"
cp "$here/Info.plist" "$app/Contents/Info.plist"

# The hardened runtime lets the application use the microphone only with the entitlement for it.
codesign --force --timestamp=none --options runtime --entitlements "$here/JobOS.entitlements" \
    -s "${JOBOS_SIGN_IDENTITY:--}" "$app"
codesign --verify --strict "$app"
echo "$app"
