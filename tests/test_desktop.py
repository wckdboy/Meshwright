"""What Meshwright does its own way on a Mac and on Linux. Nothing here starts a real program:
the Applications folders and desktop entries are made up, and every command is only looked at."""
import os
import stat
import subprocess
import sys

import pytest

from engine import blend_import, browse, desktop, i18n, mcp_setup
from engine import slicers as S


def _app(root, *parts):
    path = os.path.join(str(root), *parts)
    os.makedirs(os.path.join(path, "Contents", "MacOS"))
    return path


def _program(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("#!/bin/sh\n")
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
    return str(path)


def _entry(folder, file, name, command, extra=""):
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, file), "w", encoding="utf-8") as handle:
        handle.write(f"[Desktop Entry]\nType=Application\nName={name}\nExec={command}\n{extra}\n"
                     "[Desktop Action new-window]\nName=Other\nExec=other\n")


# ---------------------------------------------------------------- slicers
def test_slicers_are_found_in_the_applications_folders(tmp_path):
    bambu = _app(tmp_path, "BambuStudio.app")
    prusa = _app(tmp_path, "Original Prusa Drivers", "PrusaSlicer.app")
    cura = _app(tmp_path, "UltiMaker-Cura.app")
    lychee = _app(tmp_path, "LycheeSlicer.app")
    _app(tmp_path, "Numbers.app")
    _app(tmp_path, "BambuStudio.app", "Contents", "Frameworks", "OrcaSlicer.app")       # inside another app
    found = S.find(programs=desktop.mac_apps([str(tmp_path)]))
    assert [(f["id"], f["exe"]) for f in found] == [
        ("bambu", bambu), ("prusa", prusa), ("cura", cura), ("lychee", lychee)]
    assert found[0]["name"] == "Bambu Studio" and found[0]["format"] == "3mf" and found[3]["format"] == "stl"


def test_a_mac_app_is_opened_the_way_finder_does(tmp_path, monkeypatch):
    app = _app(tmp_path, "OrcaSlicer.app")
    model = tmp_path / "m.3mf"
    model.write_bytes(b"x")
    monkeypatch.setenv("MESHWRIGHT_SLICER_DRY_RUN", "1")
    out = S.launch(S.find(programs=desktop.mac_apps([str(tmp_path)]))[0], str(model))
    assert out["command"] == ["/usr/bin/open", "-a", app, str(model)]


@pytest.mark.skipif(os.name == "nt", reason="Linux programs are told apart by their execute bit")
def test_slicers_are_found_by_their_desktop_entries_and_as_appimages(tmp_path, monkeypatch):
    apps, images = tmp_path / "applications", tmp_path / "images"
    flatpak = _program(tmp_path / "bin" / "flatpak")
    prusa = _program(tmp_path / "bin" / "prusa-slicer")
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    _entry(apps, "com.bambulab.BambuStudio.desktop", "Bambu Studio",
           "flatpak run --file-forwarding com.bambulab.BambuStudio @@u %U @@")
    _entry(apps, "PrusaSlicer.desktop", "PrusaSlicer", "prusa-slicer %F")
    _entry(apps, "gone.desktop", "UltiMaker Cura", "/opt/gone/cura %F")                 # uninstalled
    _entry(apps, "hidden.desktop", "CHITUBOX", "prusa-slicer", "NoDisplay=true")
    _entry(apps, "viewer.desktop", "PrusaSlicer G-code Viewer", "prusa-slicer --gcodeviewer %F")
    orca = _program(images / "OrcaSlicer_Linux_V2.3.AppImage")
    (images / "Creality_Print.AppImage").write_text("not made executable")
    found = {f["id"]: f for f in S.find(programs=desktop.linux_programs([str(apps)], [str(images)]))}
    assert sorted(found) == ["bambu", "orca", "prusa"]
    model = tmp_path / "m.3mf"
    model.write_bytes(b"x")
    monkeypatch.setenv("MESHWRIGHT_SLICER_DRY_RUN", "1")
    assert S.launch(found["bambu"], str(model))["command"] == [
        flatpak, "run", "--file-forwarding", "com.bambulab.BambuStudio", "@@u", str(model), "@@"]
    assert S.launch(found["prusa"], str(model))["command"] == [prusa, str(model)]
    assert S.launch(found["orca"], str(model))["command"] == [orca, str(model)]


def test_a_program_outside_gets_its_own_libraries_back(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("LD_LIBRARY_PATH", "/meshwright/_internal")
    monkeypatch.delenv("LD_LIBRARY_PATH_ORIG", raising=False)
    monkeypatch.setenv("QT_PLUGIN_PATH", "/meshwright/plugins")
    env = desktop.outside_environment()
    assert "LD_LIBRARY_PATH" not in env and "QT_PLUGIN_PATH" not in env
    monkeypatch.setenv("LD_LIBRARY_PATH_ORIG", "/usr/games/lib")
    assert desktop.outside_environment()["LD_LIBRARY_PATH"] == "/usr/games/lib"


# ---------------------------------------------------------------- folders, disks, Blender
@pytest.mark.parametrize(("system", "opener"), [("darwin", "/usr/bin/open"), ("linux", "/usr/bin/xdg-open")])
def test_a_folder_is_shown_in_the_systems_own_file_manager(system, opener, monkeypatch):
    started = []
    monkeypatch.setattr(sys, "platform", system)
    monkeypatch.setattr(desktop.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(subprocess, "Popen", lambda command, **_: started.append(command))
    desktop.show_folder("/somewhere")
    assert started == [[opener, "/somewhere"]]


@pytest.mark.skipif(os.name == "nt", reason="Windows has drive letters")
def test_plugged_in_disks_are_offered(tmp_path):
    (tmp_path / "USB STICK").mkdir()
    (tmp_path / ".hidden").mkdir()
    (tmp_path / "note.txt").write_text("")
    assert browse._drives([str(tmp_path), str(tmp_path / "missing")]) == [
        {"label": "/", "path": "/", "kind": "drive"},
        {"label": "USB STICK", "path": str(tmp_path / "USB STICK") + "/", "kind": "drive"}]


def test_blender_can_be_pointed_at_as_the_app_itself(tmp_path):
    app = _app(tmp_path, "Blender.app")
    assert blend_import.blender_path(app) is None                # an app with nothing in it
    inside = _program(os.path.join(app, "Contents", "MacOS", "Blender"))
    assert blend_import.blender_path(app) == inside


# ---------------------------------------------------------------- language and assistants
@pytest.mark.parametrize(("said", "speaks"), [("ru_RU.UTF-8", "ru"), ("de_DE.UTF-8", "en"), ("C", "en"), ("", "en")])
def test_linux_says_its_language_in_the_environment(said, speaks, monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(i18n.os, "name", "posix")
    for key in ("LC_ALL", "LC_MESSAGES", "LANG"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("LANG", said)
    assert i18n.system_language() == speaks


def test_a_mac_says_its_language_in_its_settings(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(i18n.os, "name", "posix")
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, '(\n    "ru-RU",\n    "en-GB"\n)\n', ""))
    assert i18n.system_language() == "ru"


@pytest.mark.parametrize(("system", "folder"), [
    ("darwin", ("Library", "Application Support", "Claude")), ("linux", (".config", "Claude"))])
def test_claude_desktops_settings_are_found(system, folder, tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", system)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    assert mcp_setup.desktop_config_paths("", "") == []
    where = tmp_path.joinpath(*folder)
    where.mkdir(parents=True)
    assert mcp_setup.desktop_config_paths("", "") == [str(where / mcp_setup.CONFIG_NAME)]


def test_an_appimage_is_started_as_itself(tmp_path, monkeypatch):
    """It unpacks itself somewhere new each time, so the path inside it is no use tomorrow."""
    from scripts.install_comfyui_nodes import meshwright_launch_command
    image = _program(tmp_path / "Meshwright.AppImage")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("APPIMAGE", image)
    assert mcp_setup.server_command()["command"] == image
    assert meshwright_launch_command() == [image]
    monkeypatch.setenv("APPIMAGE", str(tmp_path / "gone"))
    assert mcp_setup.server_command()["command"] == sys.executable


def test_the_comfyui_nodes_look_where_meshwright_writes(tmp_path, monkeypatch):
    """They run inside ComfyUI, without Meshwright's code, so they pick the folder themselves."""
    import importlib.util
    source = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                          "comfyui_nodes", "Geekatplay-3D-MeshFix", "send_node.py")
    spec = importlib.util.spec_from_file_location("send_node_places", source)
    node = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(node)
    from engine import places
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    for system in ("darwin", "linux"):
        monkeypatch.setattr(sys, "platform", system)
        for told in ({"LOCALAPPDATA": str(tmp_path / "a")}, {"XDG_DATA_HOME": str(tmp_path / "b")}, {}):
            for key in ("LOCALAPPDATA", "XDG_DATA_HOME"):
                monkeypatch.delenv(key, raising=False)
            for key, value in told.items():
                monkeypatch.setenv(key, value)
            assert node._own_folder() == os.path.join(places.base(), "Meshwright")


def test_the_pages_server_starts_without_asking_the_network(monkeypatch):
    """In the Mac app the question what 127.0.0.1 is called was never answered, and the window stayed empty."""
    import http.server
    import socket
    import wsgiref.simple_server

    monkeypatch.setattr(http.server.HTTPServer, "server_bind", http.server.HTTPServer.server_bind)     # put back afterwards
    desktop.serve_without_asking_names()

    def asked(*a):
        raise AssertionError("asked the network for a name")
    for name in ("getfqdn", "gethostbyaddr"):
        monkeypatch.setattr(socket, name, asked)
    server = wsgiref.simple_server.make_server("127.0.0.1", 0, lambda environ, start: [])
    server.server_close()
    assert server.server_name == "127.0.0.1" and server.server_port > 0
