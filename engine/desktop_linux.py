"""
Meshwright's window on Linux, and its place in the applications menu.

pywebview can draw a window with GTK or with Qt. Meshwright always takes Qt, which comes as a
Python package and brings its own web view, so nothing has to be installed as administrator
beyond a few small libraries most desktops already have.

Only imported on Linux. Qt itself is imported when a window is wanted, not before.
"""
import ctypes
import glob
import os
import shutil
import subprocess
import sys

from engine import desktop, i18n, runtime

APP_ID = "meshwright"
# Formats with a type of their own; the rest are opened from Meshwright itself.
_TYPES = ("model/stl", "model/obj", "model/gltf-binary", "model/gltf+json", "model/3mf",
          "application/vnd.ms-package.3dmanufacturing-3dmodel+xml", "model/vnd.collada+xml")
# What Qt's web view needs from the system. A desktop has nearly all of it; a small one may not.
APT = "sudo apt install libxcb-cursor0 libxkbcommon-x11-0 libxcb-icccm4 libxcb-keysyms1 libegl1 libgl1 libnss3 libasound2t64"
DNF = "sudo dnf install xcb-util-cursor xcb-util-wm xcb-util-keysyms libxkbcommon-x11 mesa-libEGL nss alsa-lib"


def trouble() -> str | None:
    """
    Why no window can be opened here, or None. Asked before Qt starts: Qt ends the whole
    program when it cannot, with words only a terminal shows.
    """
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY") or os.environ.get("QT_QPA_PLATFORM")):
        return i18n.t("engine.app.window.no_desktop")
    try:
        from PySide6 import QtCore, QtWebEngineWidgets  # noqa: F401 - whether it loads is the question
    except ImportError as exc:
        return str(exc)
    platforms = os.path.join(QtCore.QLibraryInfo.path(QtCore.QLibraryInfo.LibraryPath.PluginsPath), "platforms")
    wanted = os.environ.get("QT_QPA_PLATFORM", "").split(":")[0]
    names = ["libqxcb.so"]
    if wanted and wanted != "xcb":
        names = [f"libq{wanted}*.so"]
    elif os.environ.get("WAYLAND_DISPLAY"):
        names.insert(0, "libqwayland*.so")
    why = None
    for name in names:
        for plugin in glob.glob(os.path.join(glob.escape(platforms), name)):
            try:
                ctypes.CDLL(plugin)
                return None
            except OSError as exc:
                why = str(exc)
    return why


def set_up() -> None:
    """Before webview.start(): the name the desktop knows the window by, so it gets the right icon."""
    from PySide6 import QtCore, QtGui
    QtCore.QCoreApplication.setApplicationName("Meshwright")
    QtGui.QGuiApplication.setDesktopFileName(APP_ID)


# ------------------------------------------------------------------ the applications menu
def _quoted(part: str) -> str:
    """One word of an Exec line (freedesktop.org, Desktop Entry Specification)."""
    for sign in ("\\", '"', "`", "$"):
        part = part.replace(sign, "\\" + sign)
    return '"' + part.replace("%", "%%").replace("\\", "\\\\") + '"'


def _data_folder() -> str:
    told = os.environ.get("XDG_DATA_HOME", "")
    return told if os.path.isabs(told) else os.path.expanduser("~/.local/share")


def _files() -> tuple[str, str]:
    data = _data_folder()
    return (os.path.join(data, "applications", f"{APP_ID}.desktop"),
            os.path.join(data, "icons", "hicolor", "512x512", "apps", f"{APP_ID}.png"))


def add_to_menu(program: str, icon: str) -> str:
    """Put Meshwright in the applications menu and among the programs that open a model."""
    entry, picture = _files()
    text = "\n".join((
        "[Desktop Entry]", "Type=Application", "Name=Meshwright", "GenericName=3D model repair",
        "Comment=Check, repair and prepare 3D models for printing",
        "Comment[ru]=Проверка, ремонт и подготовка 3D-моделей к печати",
        f"Exec={_quoted(program)} %f", f"Icon={APP_ID}", "Terminal=false", "Categories=Graphics;3DGraphics;",
        f"MimeType={';'.join(_TYPES)};", "StartupWMClass=Meshwright", ""))
    for path in (entry, picture):
        os.makedirs(os.path.dirname(path), exist_ok=True)
    shutil.copyfile(icon, picture)
    with open(entry, "w", encoding="utf-8") as out:
        out.write(text)
    _refresh(entry)
    return entry


def remove_from_menu() -> bool:
    """Take it out again. False when it was not there."""
    entry, picture = _files()
    there = os.path.exists(entry)
    for path in (entry, picture):
        if os.path.exists(path):
            os.remove(path)
    _refresh(entry)
    return there


def _refresh(entry: str) -> None:
    """Desktops notice the file by themselves; which programs open a type is kept in a list of its own."""
    tool = shutil.which("update-desktop-database")
    if tool:
        subprocess.run([tool, os.path.dirname(entry)], capture_output=True, check=False,
                       env=desktop.outside_environment())


def program() -> str:
    """What the menu starts: the AppImage, the frozen program, or start.sh beside the source."""
    if os.environ.get("APPIMAGE"):
        return os.environ["APPIMAGE"]
    if getattr(sys, "frozen", False):
        return sys.executable
    return runtime.resource_path("start.sh")
