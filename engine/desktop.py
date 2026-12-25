"""
What each desktop does its own way: which programs are installed, showing a folder, the
language the person's computer speaks.

    Windows   the registry, Explorer, the display language
    macOS     the Applications folders, Finder, the preferred languages
    Linux     the desktop entries (.desktop files) and AppImages, the file manager, LANG

Windows' own ways stay in the modules that use them. This module imports nothing but the
standard library.
"""
import configparser
import contextlib
import glob
import os
import shlex
import shutil
import subprocess
import sys

# What a desktop entry's Exec line can hold for the files to open; the others (%i, %c, %k and
# the ones no longer used) are left out (freedesktop.org, Desktop Entry Specification).
_FILE_CODES = ("%f", "%F", "%u", "%U")


def outside_environment() -> dict:
    """
    Our environment as another program should get it: without what belongs to Meshwright's
    own Python and Qt, and with the library path as it was before Meshwright started.
    """
    env = dict(os.environ)
    for key in list(env):
        upper = key.upper()
        if (upper.startswith(("PYTHON", "_MEI", "_PYI", "TCL_", "TK_", "QT_", "QTWEBENGINE"))
                or upper in ("VIRTUAL_ENV", "APPDIR", "APPIMAGE", "ARGV0")):
            env.pop(key, None)
    # A frozen program is started with its own libraries first, and keeps what was there under _ORIG.
    for key in ("LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH"):
        before = env.pop(f"{key}_ORIG", None)
        if before:
            env[key] = before
        elif getattr(sys, "frozen", False):
            env.pop(key, None)
    return env


def mac_apps(folders=None) -> list[dict]:
    """[{name, exe}] of every app in the Applications folders, and one folder down."""
    if folders is None:
        folders = ("/Applications", os.path.expanduser("~/Applications"))
    found = []
    for folder in folders:
        for pattern in ("*.app", os.path.join("*", "*.app")):
            for path in sorted(glob.glob(os.path.join(glob.escape(folder), pattern))):
                if ".app" + os.sep not in path:                 # not a helper inside another app
                    found.append({"name": os.path.basename(path)[:-len(".app")], "exe": path})
    return found


def _entry_folders() -> list[str]:
    home = os.path.expanduser("~")
    data = [os.environ.get("XDG_DATA_HOME") or os.path.join(home, ".local", "share"),
            *(os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":"),
            # Flatpak and Snap add theirs to XDG_DATA_DIRS only in some sessions.
            os.path.join(home, ".local", "share", "flatpak", "exports", "share"),
            "/var/lib/flatpak/exports/share", "/var/lib/snapd/desktop"]
    return list(dict.fromkeys(os.path.join(d, "applications") for d in data if d))


def linux_programs(entries=None, images=None) -> list[dict]:
    """
    [{name, exe, command}] of every program with a desktop entry, and every AppImage in the
    usual folders. `command` holds "%f" where the file to open goes.
    """
    found = []
    for folder in _entry_folders() if entries is None else entries:
        for path in sorted(glob.glob(os.path.join(glob.escape(folder), "**", "*.desktop"), recursive=True)):
            reader = configparser.RawConfigParser(strict=False, interpolation=None)
            try:
                reader.read(path, encoding="utf-8")
                entry = reader["Desktop Entry"]
                words = shlex.split(entry.get("exec", ""))
            except (configparser.Error, KeyError, ValueError, OSError):
                continue
            if not words or entry.get("nodisplay", "").strip().lower() == "true":
                continue
            exe = shutil.which(words[0])
            if not exe:
                continue
            command = [exe] + ["%f" if w in _FILE_CODES else w for w in words[1:]
                               if w in _FILE_CODES or not (len(w) == 2 and w[0] == "%")]
            if "%f" not in command:
                command.append("%f")
            found.append({"name": entry.get("name", "").strip(), "exe": exe, "command": command})
    if images is None:
        images = [os.path.expanduser(f) for f in ("~/Applications", "~/AppImages", "~/.local/bin", "~/Downloads")] + ["/opt"]
    for folder in images:
        for path in sorted(glob.glob(os.path.join(glob.escape(folder), "*.[Aa]pp[Ii]mage"))):
            if os.access(path, os.X_OK):
                found.append({"name": os.path.basename(path)[:-len(".AppImage")], "exe": path, "command": [path, "%f"]})
    return found


def programs() -> list[dict]:
    """The programs installed here, for a Mac and for Linux; Windows has its registry (engine/slicers.py)."""
    if sys.platform == "darwin":
        return mac_apps()
    return linux_programs() if sys.platform != "win32" else []


def open_command(program: dict, path: str) -> list[str]:
    """What starts `program` with the file at `path`."""
    if program.get("command"):
        return [path if part == "%f" else part for part in program["command"]]
    if program["exe"].endswith(".app"):
        return ["/usr/bin/open", "-a", program["exe"], path]
    return [program["exe"], path]


def show_folder(path: str) -> None:
    """Show a folder in Explorer, Finder or the file manager. OSError when that cannot be done."""
    if sys.platform == "win32":
        os.startfile(path)
        return
    opener = "/usr/bin/open" if sys.platform == "darwin" else shutil.which("xdg-open")
    if not opener:
        raise FileNotFoundError("xdg-open")
    subprocess.Popen([opener, path], env=outside_environment(), stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def language() -> str:
    """The computer's language as it names it ("ru-RU", "de_DE.UTF-8"), or "" when it does not say."""
    if sys.platform == "darwin":
        # A program opened from Finder has no LANG, so the setting itself is read.
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            said = subprocess.run(["/usr/bin/defaults", "read", "-g", "AppleLanguages"], capture_output=True,
                                  text=True, timeout=5, check=True).stdout
            first = next((part.strip(' ",') for part in said.splitlines() if part.strip(' ",()')), "")
            if first:
                return first
    for key in ("LC_ALL", "LC_MESSAGES", "LANG"):
        if os.environ.get(key):
            return os.environ[key]
    return ""


def serve_without_asking_names() -> None:
    """
    On a Mac and on Linux: let the page's own server start without looking up its name.

    Python's web server asks the network what 127.0.0.1 is called before it answers anyone. In
    a Mac app that question got no answer, and the window stayed empty for good. Nothing uses
    the name.
    """
    import http.server
    import socketserver

    def server_bind(self):
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]
    http.server.HTTPServer.server_bind = server_bind


def serve_pages_afresh() -> None:
    """
    On a Mac and on Linux: have the web view ask whether a file of the page changed.

    pywebview means to send this with every file, but its headers are lost on the way. Told
    nothing, a web view goes on using a copy it kept, and after an update the window is a mix of
    the old page and the new. (On Windows the copies are cleared instead: app.py.)
    """
    from webview import http as pages

    plain = pages.bottle.static_file
    if getattr(plain, "afresh", False):
        return

    def static_file(*args, **kwargs):
        answer = plain(*args, **kwargs)
        answer.set_header("Cache-Control", "no-cache")
        return answer
    static_file.afresh = True
    pages.bottle.static_file = static_file


def message(title: str, text: str) -> bool:
    """
    A message box when there is no window of our own to say something in, on a Mac and on Linux.
    False when there was no way to show one; the text is printed either way.
    """
    print(f"{title}\n{text}", flush=True)
    if sys.platform == "darwin":
        ask = 'display dialog (item 2 of argv) with title (item 1 of argv) buttons {"OK"} default button 1 with icon caution'
        script = ("on run argv", ask, "end run")
        tries = [["/usr/bin/osascript", *(part for line in script for part in ("-e", line)), title, text]]
    elif sys.platform == "win32" or not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return False
    else:
        tries = [["zenity", "--error", "--no-markup", f"--title={title}", f"--text={text}"],
                 ["kdialog", "--title", title, "--error", text],
                 ["xmessage", "-center", "-title", title, text]]
    return any(_show_box(command) for command in tries if os.path.isabs(command[0]) or shutil.which(command[0]))


def _show_box(command: list[str]) -> bool:
    """Show it and wait until it is closed. (The tests put something else here: no box on a real screen.)"""
    with contextlib.suppress(OSError):
        subprocess.run(command, env=outside_environment(), stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        return True
    return False
