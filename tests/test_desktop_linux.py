"""Meshwright's window on Linux and its entry in the applications menu. Runs on every system: Qt is asked for only there."""
import configparser
import os
import pathlib
import re
import sys

import pytest

from engine import desktop, desktop_linux, i18n

ROOT = pathlib.Path(__file__).resolve().parent.parent
ICON = str(ROOT / "ui" / "assets" / "icon.png")


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setattr(desktop_linux, "_refresh", lambda entry: None)
    return tmp_path


def _entry(path):
    read = configparser.ConfigParser(interpolation=None, strict=True)
    read.optionxform = str
    read.read(path, encoding="utf-8")
    return dict(read["Desktop Entry"])


@pytest.mark.parametrize("folder", ["plain", "with a space", 'odd "$HOME" `x` 100%\\'])
def test_the_menu_entry_starts_this_copy_wherever_it_is(folder, data):
    program = str(data / folder / "start.sh")
    entry = _entry(desktop_linux.add_to_menu(program, ICON))
    # Read as the desktop reads it: first the file's own escapes, then the words of the line.
    line = entry["Exec"].replace("\\\\", "\\")
    quoted, files = re.fullmatch(r'"((?:[^"\\`$]|\\["\\`$])*)" (%f)', line).groups()
    assert re.sub(r'\\(["\\`$])', r"\1", quoted).replace("%%", "%") == program
    assert files == "%f"
    assert entry["StartupWMClass"] == "Meshwright", "the window must get the menu entry's icon"
    assert "model/stl" in entry["MimeType"].split(";")
    assert (data / "icons" / "hicolor" / "512x512" / "apps" / f"{entry['Icon']}.png").is_file()


def test_the_entry_goes_again(data):
    assert desktop_linux.remove_from_menu() is False
    path = desktop_linux.add_to_menu("/opt/meshwright/start.sh", ICON)
    assert desktop_linux.remove_from_menu() is True
    assert not os.path.exists(path)
    assert not list(data.rglob("*.png"))


def test_an_appimage_is_what_the_menu_starts(monkeypatch):
    monkeypatch.setenv("APPIMAGE", "/home/ann/Apps/Meshwright.AppImage")
    assert desktop_linux.program() == "/home/ann/Apps/Meshwright.AppImage"
    monkeypatch.delenv("APPIMAGE")
    assert desktop_linux.program() == str(ROOT / "start.sh")
    assert os.access(desktop_linux.program(), os.X_OK)


def test_no_desktop_is_said_before_qt_ends_the_program(monkeypatch):
    for key in ("DISPLAY", "WAYLAND_DISPLAY", "QT_QPA_PLATFORM"):
        monkeypatch.delenv(key, raising=False)
    assert desktop_linux.trouble() == i18n.t("engine.app.window.no_desktop")


def test_a_message_box_gets_the_text_as_it_is(monkeypatch, capsys, message_boxes):
    """The text can hold a path or an error of any kind: it is never part of a script."""
    asked = message_boxes
    text = 'It broke: "x" & display dialog\nline two'
    monkeypatch.setattr(sys, "platform", "darwin")
    assert desktop.message("Meshwright", text) is True
    assert asked[-1][-2:] == ["Meshwright", text]
    assert not any(text in part for part in asked[-1][:-1])

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setattr(desktop.shutil, "which", lambda name: f"/usr/bin/{name}" if name == "zenity" else None)
    assert desktop.message("Meshwright", text) is True
    assert asked[-1][0] == "zenity" and f"--text={text}" in asked[-1] and "--no-markup" in asked[-1]

    monkeypatch.delenv("DISPLAY")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    before = len(asked)
    assert desktop.message("Meshwright", text) is False
    assert len(asked) == before
    assert capsys.readouterr().out.count(text) == 3, "a terminal always gets it too"


def test_the_old_page_is_dropped_from_qts_cache_and_nothing_else(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    ours = tmp_path / "Meshwright" / "QtWebEngine" / "pywebview" / "Cache" / "Cache_Data"
    other = tmp_path / "another-program" / "QtWebEngine" / "Default" / "Cache"
    for folder in (ours, other, tmp_path / "Meshwright" / "qtshadercache"):
        folder.mkdir(parents=True)
        (folder / "smooth.js").write_text("old")
    assert desktop_linux.forget_pages() is True
    assert not ours.exists()
    assert (other / "smooth.js").exists() and (tmp_path / "Meshwright" / "qtshadercache" / "smooth.js").exists()
    assert desktop_linux.forget_pages() is True                     # nothing there is not a failure
