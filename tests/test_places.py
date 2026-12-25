"""Where Meshwright keeps its own files: the folder each system has for it, and one place that decides."""
import os
import pathlib
import re
import sys

import pytest

from engine import places

ROOT = pathlib.Path(__file__).resolve().parent.parent


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    return tmp_path


def test_windows_keeps_them_in_localappdata(home, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(home / "Local"))
    for system in ("win32", "darwin", "linux"):             # a test or a script can point any system somewhere else
        monkeypatch.setattr(sys, "platform", system)
        assert places.base() == str(home / "Local")


def test_a_mac_keeps_them_in_application_support(home, monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    assert places.own_folder("sessions") == str(home / "Library" / "Application Support" / "Meshwright" / "sessions")
    assert os.path.isdir(places.own_folder("sessions"))


def test_linux_keeps_them_where_the_desktop_says(home, monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    assert places.base() == str(home / ".local" / "share")
    monkeypatch.setenv("XDG_DATA_HOME", str(home / "data"))
    assert places.base() == str(home / "data")
    monkeypatch.setenv("XDG_DATA_HOME", "not/absolute")     # the standard says to ignore such a value
    assert places.base() == str(home / ".local" / "share")


def test_work_kept_in_the_old_place_is_still_found(home, monkeypatch):
    """Run from source on a Mac or on Linux, Meshwright used to write to ~/Meshwright."""
    monkeypatch.setattr(sys, "platform", "linux")
    (home / "Meshwright").mkdir()                           # a copy of the program put there is not its data
    (home / "Meshwright" / "app.py").write_text("")
    assert places.base() == str(home / ".local" / "share")
    (home / "Meshwright" / "sessions").mkdir()
    assert places.base() == str(home)


@pytest.mark.skipif(os.name == "nt", reason="there %LOCALAPPDATA% is private already")
@pytest.mark.parametrize("system", ["darwin", "linux"])
def test_no_other_account_can_look_in(home, monkeypatch, system):
    """It holds the password of the inbox and copies of the person's models; many homes are open to read."""
    monkeypatch.setattr(sys, "platform", system)
    before = os.umask(0o002)
    try:
        sessions = places.own_folder("sessions")
        own = os.path.dirname(sessions)
        assert os.stat(own).st_mode & 0o777 == 0o700
        os.chmod(own, 0o775)                                # made by an older version
        places.own_folder()
        assert os.stat(own).st_mode & 0o777 == 0o700
        assert os.stat(places.base()).st_mode & 0o777 != 0o700, "the folder other programs share is left alone"
    finally:
        os.umask(before)


def test_nothing_else_picks_the_folder_itself():
    own = re.compile(r"""environ(\.get\(|\[)["']LOCALAPPDATA["'](\)|\]) or""")
    found = [str(p.relative_to(ROOT)) for folder in ("engine", "packaging", "scripts") for p in (ROOT / folder).rglob("*.py")
             if own.search(p.read_text(encoding="utf-8"))]
    if own.search((ROOT / "app.py").read_text(encoding="utf-8")):
        found.append("app.py")
    assert found == []


@pytest.mark.skipif(os.name == "nt", reason="Windows has mutexes for this")
def test_a_hold_is_one_at_a_time_and_ends_when_let_go(home):
    first = places.hold("a window")
    assert first is not None
    assert places.hold("a window") is None
    other = places.hold("another")
    assert other is not None, "each name is its own"
    first.close()
    again = places.hold("a window")
    assert again is not None
    again.close()
    other.close()
