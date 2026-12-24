#!/bin/bash
# Meshwright (TM) Studio installer for macOS and Linux - Geekatplay Studio
#
#     ./install.sh               install, or put right an install that broke
#     ./install.sh --recreate    build the environment again from scratch
#     ./install.sh --check       report what this copy can do, change nothing
#     ./install.sh --no-menu     (Linux) leave the applications menu alone
#     ./install.sh --python P    use this Python (3.10 to 3.14) instead of Meshwright's own
#
# Everything goes into this folder: Meshwright's own Python, its packages and the tool that
# fetches them (uv). No administrator rights are needed. The one thing outside the folder is an
# entry in the applications menu on Linux.
set -u
cd "$(dirname "$0")" || exit 1
ROOT=$PWD

UV_VERSION=0.14.0
PYTHON_VERSION=3.12
MENU=yes RECREATE=no CHECK=no PYTHON=
while [ $# -gt 0 ]; do
    case $1 in
        --recreate) RECREATE=yes ;;
        --check) CHECK=yes ;;
        --no-menu) MENU=no ;;
        --python) PYTHON=${2:-}; shift ;;
        *) sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'; [ "$1" = --help ] || [ "$1" = -h ]; exit ;;
    esac
    [ $# -eq 0 ] || shift
done

say() { printf '%s\n' "$*"; }
stop() { printf '%s\n' "" "$@" >&2; exit 1; }

SYSTEM=$(uname -s)-$(uname -m)
case $SYSTEM in
    Darwin-arm64)   UV_BUILD=aarch64-apple-darwin
                    UV_SHA=9f29a3f22aff771cb5695eb5e3f77e359177e6d09ea0278b0aa3928ec6b63fb1 ;;
    Darwin-x86_64)  UV_BUILD=x86_64-apple-darwin
                    UV_SHA=07fdb9ee2c47f75a690aa112499a47795d16f4d4c6003e1fb039d129a7f75f45 ;;
    Linux-x86_64)   UV_BUILD=x86_64-unknown-linux-gnu
                    UV_SHA=5ef099434875a9c9178db4c6d058b829f9b0619aaf9258ee38dec848acc216b9 ;;
    Linux-aarch64)  UV_BUILD=aarch64-unknown-linux-gnu
                    UV_SHA=8c02faed8eca1fba99194a9ee56c4795ff78d894bb28559cc2898257d7a88fef ;;
    *) stop "Meshwright runs on macOS and on Linux, on ARM and on Intel or AMD. This is $SYSTEM." \
            "On Windows, run install.bat." ;;
esac
PY=$ROOT/.venv/bin/python

if [ $CHECK = yes ]; then
    [ -x "$PY" ] || stop "Meshwright is not installed in this folder yet. Run ./install.sh"
    exec "$PY" scripts/check_install.py
fi
if [ "$SYSTEM" = Linux-aarch64 ] && ! command -v c++ >/dev/null; then
    stop "On Linux on ARM two of Meshwright's packages are compiled here, which needs a C++ compiler." \
        "Get one with this command, then run ./install.sh again:" "" \
        "    sudo apt install g++        (Fedora: sudo dnf install gcc-c++)"
fi
[ -w "$ROOT" ] || stop "This folder cannot be written to: $ROOT" "Move it into your home folder and run ./install.sh there."

# -------------------------------------------------------------- uv, which fetches the rest
say "[1/5] Getting the installer's tools"
UV=$ROOT/.tools/uv
if [ "$("$UV" --version 2>/dev/null | cut -d' ' -f2)" != $UV_VERSION ]; then
    PACKED=$(mktemp -d) || exit 1
    trap 'rm -rf "$PACKED"' EXIT
    curl -fsSL --retry 3 -o "$PACKED/uv.tar.gz" \
        "https://github.com/astral-sh/uv/releases/download/$UV_VERSION/uv-$UV_BUILD.tar.gz" \
        || stop "uv could not be downloaded from GitHub. Check the internet connection and run ./install.sh again."
    if command -v shasum >/dev/null; then GOT=$(shasum -a 256 "$PACKED/uv.tar.gz"); else GOT=$(sha256sum "$PACKED/uv.tar.gz"); fi
    [ "${GOT%% *}" = $UV_SHA ] || stop "The downloaded uv is not the file it should be, so it was not used. Run ./install.sh again."
    tar -xzf "$PACKED/uv.tar.gz" -C "$PACKED" || stop "uv could not be unpacked."
    mkdir -p .tools && mv -f "$PACKED/uv-$UV_BUILD/uv" "$UV"
fi
# Its Python goes into this folder too, and no settings of another project's are followed.
export UV_PYTHON_INSTALL_DIR=$ROOT/.python UV_NO_CONFIG=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=$ROOT/.venv
unset VIRTUAL_ENV PYTHONHOME PYTHONPATH

# -------------------------------------------------------------- Python and the packages
say "[2/5] Getting Python ${PYTHON:-$PYTHON_VERSION}"
if [ $RECREATE = yes ] || ! "$PY" -c "pass" 2>/dev/null; then
    if [ -n "$PYTHON" ]; then set -- --python "$PYTHON"; else set -- --python $PYTHON_VERSION --managed-python; fi
    "$UV" venv --quiet --clear "$@" .venv || stop "Python could not be set up. The lines above say why."
fi

say "[3/5] Installing Meshwright's packages (up to 1.5 GB on Linux, half that on a Mac)"
"$UV" pip install --python "$PY" --quiet -r requirements.txt || stop \
    "The required packages could not be installed. The lines above say why." \
    "A download that broke off is the usual reason: run ./install.sh again and it goes on from there."

say "[4/5] Installing the mesh engines, one at a time"
LEFT_OUT=
while read -r SPEC; do
    SPEC=${SPEC%%#*}
    SPEC=$(printf '%s' "$SPEC" | sed 's/[[:space:]]*$//')
    [ -n "$SPEC" ] || continue
    NAME=${SPEC%%[<>=;]*}
    [ "$NAME" != pyQuadriFlow ] || [ "$SYSTEM" = Linux-x86_64 ] || continue        # compiled below
    if "$UV" pip install --python "$PY" --quiet "$SPEC" 2>>install-log.txt; then
        say "      $NAME"
    else
        say "      $NAME: left out (install-log.txt says why)"
        LEFT_OUT="$LEFT_OUT $NAME"
    fi
done < requirements-optional.txt
# PyPI has QuadriFlow compiled for Windows and for Linux on Intel and AMD only.
if [ "$SYSTEM" != Linux-x86_64 ] && ! "$PY" -c "from pyQuadriFlow.clib.load_library import load_library as l; l()" 2>/dev/null; then
    say "      pyQuadriFlow: compiling it for this computer"
    if WHEEL=$("$PY" scripts/build_quadriflow.py build/wheels) \
            && "$UV" pip install --python "$PY" --quiet "$WHEEL"; then
        say "      pyQuadriFlow"
    else
        say "      pyQuadriFlow: left out. Everything else works; run ./install.sh again once that is put right."
        LEFT_OUT="$LEFT_OUT pyQuadriFlow"
    fi
fi

# -------------------------------------------------------------- does it work?
say "[5/5] Checking that Meshwright really works. This takes a minute or two"
"$PY" scripts/check_install.py >install-check.txt 2>&1 || { cat install-check.txt; stop "Meshwright cannot start yet: see the report above."; }
"$PY" packaging/launcher.py --selftest-out install-selftest.json >install-check.txt 2>&1
RESULT=$?
grep -E '^FAILED' install-check.txt
say "      $(grep -c '^passed' install-check.txt) checks passed, $(grep -c '^skipped' install-check.txt) skipped"

if [ "${SYSTEM%%-*}" = Linux ] && [ $MENU = yes ]; then
    "$PY" packaging/launcher.py --add-to-menu || say "      The entry in the applications menu could not be made."
fi
rm -f install-check.txt
say ""
if [ $RESULT -ne 0 ]; then
    stop "Meshwright is installed, but the check above found a problem." "The whole report: $ROOT/install-selftest.json"
fi
[ -z "$LEFT_OUT" ] || say "Left out:$LEFT_OUT. Meshwright runs without them and says so where it matters."
say "Meshwright is installed. Start it with:  $ROOT/start.sh"
