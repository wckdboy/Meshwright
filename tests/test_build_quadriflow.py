"""
scripts/build_quadriflow.py: the wheel it packs is one pip accepts, and nothing is used that is
not the file it was written for. Compiling is left out (install.sh does it, and the self-test
then proves that retopology uses the result); here the library is a stand-in.
"""
import base64
import csv
import hashlib
import importlib.util
import io
import os
import subprocess
import sys
import urllib.error
import zipfile

import pytest

_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "build_quadriflow.py")
_spec = importlib.util.spec_from_file_location("build_quadriflow", _PATH)
build = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(build)


def _zip(files) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as packed:
        for name, data in files.items():
            packed.writestr(name, data)
    return out.getvalue()


@pytest.fixture
def published():
    """PyPI's wheel as it is laid out: two libraries for other systems, and a loader that knows only those."""
    info = "pyQuadriFlow-0.0.4.dist-info"
    return _zip({
        "pyQuadriFlow/__init__.py": "from .main import pyquadriflow\n",
        "pyQuadriFlow/clib/load_library.py": "raise SystemExit('the old loader')\n",
        "pyQuadriFlow/clib/ctypes_QuadriFlow.dll": b"MZ", "pyQuadriFlow/clib/ctypes_QuadriFlow.so": b"\x7fELF",
        f"{info}/METADATA": "Metadata-Version: 2.1\nName: pyQuadriFlow\nVersion: 0.0.4\n",
        f"{info}/WHEEL": "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
        f"{info}/RECORD": "out of date\n"})


@pytest.fixture
def wheel(published, tmp_path):
    library, licences = tmp_path / "library", tmp_path / "LICENSES.txt"
    library.write_bytes(b"compiled here")
    licences.write_text("QuadriFlow\n")
    return build.pack(published, str(library), str(licences), str(tmp_path / "wheels"))


class _Answer(io.BytesIO):
    def __enter__(self):
        return self


def _site(monkeypatch, *answers):
    """A download site that gives these answers in turn. Returns the waits between the tries."""
    waits, left = [], list(answers)

    def urlopen(request, timeout):
        answer = left.pop(0)
        if isinstance(answer, int):
            raise urllib.error.HTTPError(request.full_url, answer, "Backend.max_conn reached", {}, None)
        return _Answer(answer)

    monkeypatch.setattr(build.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(build.time, "sleep", waits.append)
    monkeypatch.setitem(build.SOURCES, "bridge", ("https://example.org/bridge.cpp", hashlib.sha256(b"code").hexdigest()))
    return waits


def test_a_site_that_is_busy_for_a_moment_is_asked_again(monkeypatch):
    waits = _site(monkeypatch, 503, 503, b"code")
    assert build.fetch("bridge") == b"code" and len(waits) == 2


def test_a_site_that_stays_busy_is_named_after_a_few_tries(monkeypatch):
    waits = _site(monkeypatch, *[503] * 9)
    with pytest.raises(build.Trouble, match="example.org/bridge.cpp could not be downloaded.*503"):
        build.fetch("bridge")
    assert len(waits) == 2


def test_a_file_that_is_gone_is_not_asked_for_again(monkeypatch):
    waits = _site(monkeypatch, 404, b"code")
    with pytest.raises(build.Trouble, match="404"):
        build.fetch("bridge")
    assert not waits


def test_the_wheel_holds_this_systems_library_and_no_other(wheel):
    with zipfile.ZipFile(wheel) as packed:
        names = packed.namelist()
        assert [n for n in names if n.endswith((".dll", ".so", ".dylib"))] == [f"pyQuadriFlow/clib/{build.library_name()}"]
        assert packed.read(f"pyQuadriFlow/clib/{build.library_name()}") == b"compiled here"
        loader = packed.read("pyQuadriFlow/clib/load_library.py").decode()
        assert build.library_name() in loader and "the old loader" not in loader
        compile(loader, "load_library.py", "exec")
        assert any(n.endswith("licenses/LICENSES.txt") for n in names)


def test_the_wheels_own_list_of_files_is_right(wheel):
    """pip checks every file against RECORD when it installs."""
    with zipfile.ZipFile(wheel) as packed:
        record = next(n for n in packed.namelist() if n.endswith("/RECORD"))
        rows = {name: (digest, size) for name, digest, size in csv.reader(io.StringIO(packed.read(record).decode()))}
        assert sorted(rows) == sorted(packed.namelist())
        for name, (digest, size) in rows.items():
            if name != record:
                data = packed.read(name)
                wanted = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
                assert (digest, size) == (f"sha256={wanted}", str(len(data))), name


def test_it_installs_and_says_it_is_meshwrights_build(wheel, tmp_path):
    """The version tells it from PyPI's own, and the tag keeps it off another system."""
    assert os.path.basename(wheel) == f"pyquadriflow-0.0.4+meshwright-{build.wheel_tag()}.whl"
    with zipfile.ZipFile(wheel) as packed:
        info = next(n for n in packed.namelist() if n.endswith("/METADATA")).split("/")[0]
        assert info == "pyquadriflow-0.0.4+meshwright.dist-info"
        assert "\nVersion: 0.0.4+meshwright\n" in packed.read(f"{info}/METADATA").decode()
        about = packed.read(f"{info}/WHEEL").decode()
        assert f"Tag: {build.wheel_tag()}\n" in about and "Root-Is-Purelib: false\n" in about


def test_each_system_gets_its_own_tag():
    assert build.wheel_tag("linux", "aarch64") == "py3-none-linux_aarch64"
    assert build.wheel_tag("darwin", "arm64").startswith("py3-none-macosx_")
    assert build.wheel_tag("darwin", "arm64").endswith("_arm64")


def test_a_download_that_is_another_file_is_not_used(monkeypatch):
    monkeypatch.setattr(build.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(b"something else"))
    for name in build.SOURCES:
        with pytest.raises(build.Trouble, match="not the file this script was written for"):
            build.fetch(name)


def test_only_the_headers_leave_the_boost_package_and_none_climbs_out(tmp_path):
    folder = tmp_path / "boost"
    data = _zip({"lib/native/include/boost/config.hpp": "ok", "lib/native/include/../../../../out.hpp": "no",
                 "tools/run.exe": "no"})
    headers = build._unpack_headers(data, str(folder))
    with open(os.path.join(headers, "boost", "config.hpp")) as header:
        assert header.read() == "ok"
    assert sorted(p.name for p in tmp_path.rglob("*") if p.is_file()) == ["config.hpp"]


def test_without_a_folder_it_explains_itself_and_does_nothing():
    done = subprocess.run([sys.executable, _PATH], capture_output=True, text=True, timeout=60, check=False)
    assert done.returncode == 2
    assert "build_quadriflow.py build/wheels" in done.stderr and not done.stdout


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has the package ready made")
def test_without_a_compiler_it_says_how_to_get_one(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(build.shutil, "which", lambda name: None)
    assert build.main([str(tmp_path)]) == 1
    said = capsys.readouterr()
    assert ("xcode-select --install" if sys.platform == "darwin" else "apt install g++") in said.err
    assert not said.out and not os.listdir(tmp_path)
