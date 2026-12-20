#!/bin/sh
# Build `dist/Quadrafiles.app` (and, with --dmg, a disk image) from the
# in-tree virtualenv with PyInstaller.
#
#     sh scripts/build-macos-app.sh            # .app only
#     sh scripts/build-macos-app.sh --dmg      # .app + dist/Quadrafiles-<ver>.dmg
#     open "dist/Quadrafiles.app"
#
# Signing: unset CODESIGN_IDENTITY gives the ad-hoc signature PyInstaller
# applies by default, which runs on this Mac but which Gatekeeper rejects on
# any other. To distribute, set CODESIGN_IDENTITY="Developer ID Application:
# ..."; with --dmg and APPLE_ID/APPLE_TEAM_ID/APPLE_APP_SPECIFIC_PASSWORD
# also set, this script notarizes and staples the .dmg itself. `build/
# SIGNING.txt` records which of the three happened (ad-hoc, Developer ID, or
# Developer ID + notarized), for CI to read into the release notes.
set -eu

repo_root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$repo_root"

PYTHON=${PYTHON:-.venv/bin/python}

if [ "$(uname -s)" != Darwin ]; then
    echo "build-macos-app.sh: macOS only" >&2
    exit 1
fi

backend=$("$PYTHON" -c 'from quadraui._quadraui import _NATIVE_BACKEND; print(_NATIVE_BACKEND)' 2>/dev/null || echo None)
if [ "$backend" != macos ]; then
    echo "build-macos-app.sh: the installed quadraui has no macOS backend (got: $backend)." >&2
    echo "Install the PyPI wheel, or rebuild with MATURIN_PEP517_ARGS=\"--features macos\"." >&2
    exit 1
fi

if ! "$PYTHON" -c 'import PyInstaller' >/dev/null 2>&1; then
    echo "Installing PyInstaller into $PYTHON's environment..." >&2
    "$PYTHON" -m pip install -q 'pyinstaller>=6'
fi

QUADRAFILES_VERSION=$("$PYTHON" -c 'import tomllib; print(tomllib.load(open("pyproject.toml","rb"))["project"]["version"])')
export QUADRAFILES_VERSION

"$PYTHON" -m PyInstaller --noconfirm --clean \
    --distpath dist --workpath build/pyinstaller \
    packaging/macos/quadrafiles.spec

app="dist/Quadrafiles.app"
echo "Built $app (version $QUADRAFILES_VERSION)" >&2

if [ -n "${CODESIGN_IDENTITY:-}" ]; then
    signing="Developer ID"
else
    signing="ad-hoc"
fi
mkdir -p build
echo "$signing" >build/SIGNING.txt
echo "Signing: $signing" >&2

if [ "${1:-}" = --dmg ]; then
    dmg="dist/Quadrafiles-$QUADRAFILES_VERSION.dmg"
    staging=build/dmg
    rm -rf "$staging" "$dmg"
    mkdir -p "$staging"
    cp -R "$app" "$staging/"
    ln -s /Applications "$staging/Applications"
    hdiutil create -quiet -volname "Quadrafiles" -srcfolder "$staging" -ov -format UDZO "$dmg"
    echo "Built $dmg" >&2

    if [ "$signing" = "Developer ID" ] && [ -n "${APPLE_ID:-}" ] \
        && [ -n "${APPLE_TEAM_ID:-}" ] && [ -n "${APPLE_APP_SPECIFIC_PASSWORD:-}" ]; then
        echo "Notarizing $dmg..." >&2
        xcrun notarytool submit "$dmg" \
            --apple-id "$APPLE_ID" --team-id "$APPLE_TEAM_ID" \
            --password "$APPLE_APP_SPECIFIC_PASSWORD" --wait
        xcrun stapler staple "$dmg"
        echo "Notarized and stapled $dmg" >&2
        signing="Developer ID + notarized"
        echo "$signing" >build/SIGNING.txt
    fi
fi
