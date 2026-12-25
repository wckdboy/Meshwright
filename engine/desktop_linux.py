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
# What Qt's web view needs from the system and a fresh Ubuntu 24.04 desktop does not have (its
# package list against what ldd names, July 2026); the last two only on ARM.
APT = "sudo apt install libxcb-cursor0 libsnappy1v5 libminizip1t64"
DNF = "sudo dnf install xcb-util-cursor snappy minizip"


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


_kept = {}                      # Qt's application must outlive the function that made it
_IN_SOFTWARE = ("llvmpipe", "softpipe", "swrast", "swiftshader")
_SOFTWARE_FLAGS = "--ignore-gpu-blocklist --disable-gpu-compositing"


def set_up() -> None:
    """Before webview.start(): the name the desktop knows the window by, so it gets the right icon, and 3D."""
    from PySide6 import QtCore, QtGui, QtWebEngineWidgets, QtWidgets  # noqa: F401 - the web view before the application
    QtCore.QCoreApplication.setApplicationName("Meshwright")
    QtGui.QGuiApplication.setDesktopFileName(APP_ID)
    _kept["app"] = QtWidgets.QApplication.instance() or QtWidgets.QApplication(["Meshwright"])
    # Without a graphics card (a virtual machine, a remote desktop) the web view refuses to
    # draw 3D at all, and the window has no model in it. Told to, it draws it in software, but
    # shows it only when the page itself is put together that way too.
    if "QTWEBENGINE_CHROMIUM_FLAGS" not in os.environ and any(n in renderer().lower() for n in _IN_SOFTWARE):
        os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = _SOFTWARE_FLAGS


def renderer() -> str:
    """What draws OpenGL here ("llvmpipe (LLVM 20...)", "Mesa Intel(R) UHD..."), or "" when that cannot be told."""
    from PySide6 import QtGui
    surface, context = QtGui.QOffscreenSurface(), QtGui.QOpenGLContext()
    surface.create()
    if not context.create() or not context.makeCurrent(surface):
        return ""
    try:
        return str(context.functions().glGetString(0x1F01) or "")              # GL_RENDERER
    finally:
        context.doneCurrent()


def forget_pages() -> bool:
    """
    Drop the copies Qt kept of the page's files. It keeps them in ~/.cache under the program's
    name, not in the folder the app chose; what the panels remember is not there.
    """
    told = os.environ.get("XDG_CACHE_HOME", "")
    cache = told if os.path.isabs(told) else os.path.expanduser("~/.cache")
    complete = True
    for kept in glob.glob(os.path.join(glob.escape(cache), "Meshwright", "QtWebEngine", "*", "Cache")):
        shutil.rmtree(kept, ignore_errors=True)
        complete = complete and not os.path.exists(kept)
    return complete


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


def entry(program: str) -> str:
    """The text of the menu entry that starts `program`."""
    return "\n".join((
        "[Desktop Entry]", "Type=Application", "Name=Meshwright", "GenericName=3D model repair",
        "Comment=Check, repair and prepare 3D models for printing",
        "Comment[ru]=Проверка, ремонт и подготовка 3D-моделей к печати",
        f"Exec={_quoted(program)} %f", f"Icon={APP_ID}", "Terminal=false", "Categories=Graphics;3DGraphics;",
        f"MimeType={';'.join(_TYPES)};", "StartupWMClass=Meshwright", ""))


def add_to_menu(program: str, icon: str) -> str:
    """Put Meshwright in the applications menu and among the programs that open a model."""
    path_of_entry, picture = _files()
    for path in (path_of_entry, picture):
        os.makedirs(os.path.dirname(path), exist_ok=True)
    shutil.copyfile(icon, picture)
    with open(path_of_entry, "w", encoding="utf-8") as out:
        out.write(entry(program))
    _refresh(path_of_entry)
    return path_of_entry


def remove_from_menu() -> bool:
    """Take it out again. False when it was not there."""
    path_of_entry, picture = _files()
    there = os.path.exists(path_of_entry)
    for path in (path_of_entry, picture):
        if os.path.exists(path):
            os.remove(path)
    _refresh(path_of_entry)
    return there


def _refresh(path_of_entry: str) -> None:
    """Desktops notice the file by themselves; which programs open a type is kept in a list of its own."""
    tool = shutil.which("update-desktop-database")
    if tool:
        subprocess.run([tool, os.path.dirname(path_of_entry)], capture_output=True, check=False,
                       env=desktop.outside_environment())


def program() -> str:
    """What the menu starts: the AppImage, the frozen program, or start.sh beside the source."""
    if os.environ.get("APPIMAGE"):
        return os.environ["APPIMAGE"]
    if getattr(sys, "frozen", False):
        return sys.executable
    return runtime.resource_path("start.sh")
