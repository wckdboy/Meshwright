#!/bin/bash
# Builds Meshwright.app and its disk image on a Mac, or Meshwright's AppImage on Linux.
#
#     ./install.sh               once, for the environment
#     packaging/build.sh         the whole build, about five minutes
#     packaging/build.sh --edition lite     without PyMeshLab and pymeshfix (both GPL-3)
#     packaging/build.sh --program-only     stop after the program and its self-test
#
# It freezes the program with PyInstaller and has the frozen copy run its own self-test with
# nothing of this environment in reach, before it packs anything. The result is for the kind of
# computer it was built on: ARM on ARM, Intel on Intel. On Linux, build on the oldest system it
# should run on, because it brings that system's libraries along.
set -eu
cd "$(dirname "$0")/.."
ROOT=$PWD PY=$PWD/.venv/bin/python EDITION=full PACK=yes
fail() { printf '\nBUILD FAILED: %s\n' "$*" >&2; exit 1; }
step() { printf '\n[%s] %s\n' "$1" "$2"; }
while [ $# -gt 0 ]; do
    case $1 in
        --edition) EDITION=${2:-}; shift ;;
        --program-only) PACK=no ;;
        *) sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
    esac
    shift
done
case $EDITION in full) SUFFIX= ;; lite) SUFFIX=-lite ;; *) fail "The edition is full or lite, not '$EDITION'." ;; esac
[ -x "$PY" ] || fail "There is no environment here. Run ./install.sh first."
VERSION=$("$PY" -c "from engine.version import __version__; print(__version__)")
MACHINE=$(uname -m)
echo "Meshwright $VERSION, $EDITION edition, $(uname -s) $MACHINE"

step 1 "Checking the build tools"
if [ "$(uname -s)" = Linux ] && ! command -v objdump >/dev/null; then
    fail "PyInstaller needs objdump. Get it with: sudo apt install binutils    (Fedora: sudo dnf install binutils)"
fi
if ! "$PY" -c "import PyInstaller" 2>/dev/null; then
    [ -x .tools/uv ] || fail "PyInstaller is missing: install requirements-build.txt into .venv."
    .tools/uv pip install --quiet --python "$PY" -r requirements-build.txt
fi

step 2 "Freezing the program"
rm -rf dist/Meshwright dist/Meshwright.app
MESHWRIGHT_EDITION=$EDITION "$PY" -m PyInstaller --noconfirm --clean --log-level WARN \
    --distpath dist --workpath build/work packaging/meshwright.spec
if [ "$(uname -s)" = Darwin ]; then PROGRAM=dist/Meshwright.app/Contents/MacOS/Meshwright; else PROGRAM=dist/Meshwright/Meshwright; fi
[ -x "$PROGRAM" ] || fail "PyInstaller finished but there is no $PROGRAM."

step 3 "Writing the third-party notices"
"$PY" packaging/prepare.py notices "$EDITION"

if [ "$(uname -s)" = Darwin ]; then
    # The oldest macOS every library in it runs on: what the app says it needs, so an older Mac
    # tells the person that, instead of an app that closes at once.
    OLDEST=$(find dist/Meshwright.app -type f \( -name '*.so' -o -name '*.dylib' -o -perm +111 \) -print0 \
        | xargs -0 otool -l 2>/dev/null | awk '$1 == "minos" || ($1 == "version" && seen) {print $2}
            {seen = ($1 == "cmdsize" && last == "LC_VERSION_MIN_MACOSX")} $1 == "cmd" {last = $2}' \
        | sort -t. -k1,1n -k2,2n | tail -1)
    [ -n "$OLDEST" ] || fail "The oldest macOS it runs on could not be read from its libraries."
    plutil -replace LSMinimumSystemVersion -string "$OLDEST" dist/Meshwright.app/Contents/Info.plist
    echo "It needs macOS $OLDEST or later."
    # Files were added, so it is signed again: for this Mac only, without a developer account.
    codesign --force --sign - dist/Meshwright.app
    codesign --verify --deep --strict dist/Meshwright.app
fi

step 4 "Testing the frozen program with nothing of this environment in reach"
rm -f build/frozen-selftest.json
mkdir -p build/selftest-home
env -i HOME="$ROOT/build/selftest-home" PATH=/usr/bin:/bin LANG=en_US.UTF-8 TMPDIR="${TMPDIR:-/tmp}" DISPLAY="${DISPLAY:-}" \
    "$PROGRAM" --selftest-out build/frozen-selftest.json || true
[ -f build/frozen-selftest.json ] || fail "The program ended before it could write a report."
"$PY" packaging/prepare.py check build/frozen-selftest.json "$EDITION" || fail "The frozen program did not pass its own self-test."
if [ $PACK = no ]; then printf '\nDone. Run it: %s\n' "$PROGRAM"; exit; fi

if [ "$(uname -s)" = Darwin ]; then
    step 5 "Making the disk image"
    OUT=dist/Meshwright-$VERSION$SUFFIX-macos-$MACHINE.dmg
    FOLDER=$(mktemp -d)
    trap 'rm -rf "$FOLDER"' EXIT
    cp -R dist/Meshwright.app "$FOLDER/"
    ln -s /Applications "$FOLDER/Applications"
    hdiutil create -quiet -ov -volname Meshwright -srcfolder "$FOLDER" -format ULFO "$OUT"
else
    step 5 "Making the AppImage"
    OUT=dist/Meshwright-$VERSION$SUFFIX-linux-$MACHINE.AppImage
    case $MACHINE in
        x86_64)  TOOL=ed4ce84f0d9caff66f50bcca6ff6f35aae54ce8135408b3fa33abfc3cb384eb0
                 RUNTIME=2fca8b443c92510f1483a883f60061ad09b46b978b2631c807cd873a47ec260d ;;
        aarch64) TOOL=f0837e7448a0c1e4e650a93bb3e85802546e60654ef287576f46c71c126a9158
                 RUNTIME=00cbdfcf917cc6c0ff6d3347d59e0ca1f7f45a6df1a428a0d6d8a78664d87444 ;;
        *) fail "AppImages are made for x86_64 and aarch64 only. The program itself is ready: $PROGRAM" ;;
    esac
    mkdir -p build/tools
    get() {                                                                       # address, file, SHA-256
        [ "$(sha256sum "$2" 2>/dev/null | cut -d' ' -f1)" = "$3" ] || curl -fsSL --retry 3 -o "$2" "$1"
        [ "$(sha256sum "$2" | cut -d' ' -f1)" = "$3" ] || { rm -f "$2"; fail "$1 is not the file it should be."; }
    }
    get "https://github.com/AppImage/appimagetool/releases/download/1.9.1/appimagetool-$MACHINE.AppImage" build/tools/appimagetool "$TOOL"
    get "https://github.com/AppImage/type2-runtime/releases/download/20251108/runtime-$MACHINE" build/tools/runtime "$RUNTIME"
    chmod +x build/tools/appimagetool
    FOLDER=build/AppDir
    rm -rf "$FOLDER"
    mkdir -p "$FOLDER/usr/share/applications" "$FOLDER/usr/share/icons/hicolor/512x512/apps"
    cp -R dist/Meshwright "$FOLDER/usr/bin"
    cp ui/assets/icon.png "$FOLDER/usr/share/icons/hicolor/512x512/apps/meshwright.png"
    cp ui/assets/icon.png "$FOLDER/meshwright.png"
    "$PY" -c "from engine import desktop_linux as d; print(d.entry('Meshwright'), end='')" \
        > "$FOLDER/usr/share/applications/meshwright.desktop"
    cp "$FOLDER/usr/share/applications/meshwright.desktop" "$FOLDER/meshwright.desktop"
    ln -s usr/bin/Meshwright "$FOLDER/AppRun"
    # Unpacked rather than mounted: a build machine often has no FUSE.
    ARCH=$MACHINE VERSION=$VERSION APPIMAGE_EXTRACT_AND_RUN=1 build/tools/appimagetool --no-appstream \
        --runtime-file build/tools/runtime "$FOLDER" "$OUT" >build/appimage.log 2>&1 || { tail -20 build/appimage.log; fail "The AppImage could not be made."; }
fi
if command -v shasum >/dev/null; then SUM=$(shasum -a 256 "$OUT"); else SUM=$(sha256sum "$OUT"); fi
printf '\nBUILD OK\n  %s (%s MB)\n  SHA-256 %s\n' "$OUT" "$(($(wc -c <"$OUT") / 1000000))" "${SUM%% *}"
