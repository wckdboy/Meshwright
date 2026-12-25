"""
Builds QuadriFlow, the smart quad retopology, for a Mac or for Linux on ARM.

The package on PyPI (pyQuadriFlow 0.0.4) holds the compiled library for Windows and for
Linux on Intel and AMD. On anything else this compiles the same source and packs it as a
wheel of the same package. install.sh runs it. By hand, with the environment's Python:

    .venv/bin/python scripts/build_quadriflow.py build/wheels

It prints the wheel's path. It needs a C++ compiler (macOS: xcode-select --install; Debian
and Ubuntu: apt install g++) and downloads about 35 MB, each file checked against the
SHA-256 written here. Nothing outside the folder it is given is changed.
"""
import base64
import concurrent.futures
import hashlib
import io
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
import zipfile

VERSION = "0.0.4"
# What is compiled: QuadriFlow as pyQuadriFlow's author keeps it, their bridge to Python, and the
# two libraries it is written with. QuadriFlow brings LEMON along itself.
SOURCES = {
    "quadriflow": ("https://codeload.github.com/satabol/quadriflow/tar.gz/9c92d603b37312817bbfb27a640f52335113da9a",
                   "77d5ca69632feb7188c4fea8246ac2756078d88049c511f482ed6ba30a306f9d"),
    "bridge": ("https://raw.githubusercontent.com/satabol/pyQuadriFlow/775d087a77c345c8b2f2d5f1bc067ead194b401b/ctypes_QuadriFlow.cpp",
               "adc4a841350d877ff49d9051e9135ba3e7e5a39086d37f00aee73e69f55a41d4"),
    "eigen": ("https://gitlab.com/libeigen/eigen/-/archive/3.4.0/eigen-3.4.0.tar.gz",
              "8586084f71f9bde545ee7fa6d00288b264a2b7ac3607b974e54d13e7162c1c72"),
    # Only headers are used, and this is the smallest place that has them all.
    "boost": ("https://www.nuget.org/api/v2/package/boost/1.87.0",
              "b1ac363eab8223e8331e6bacb0d6bfaa40fa81a3d4a77878fd69db9608112d78"),
    "package": ("https://files.pythonhosted.org/packages/85/d7/ae34c4aedfa53456bbb5f202a70fd98ef314c06d2e02eacf4fa3c621555a/pyquadriflow-0.0.4-py3-none-any.whl",
                "b3b856b9b5e17758823d093abe8ea13a44a1954861deb8092157c62306ae8e1c"),
}
MACOS = "11.0" if platform.machine() == "arm64" else "10.15"         # the oldest macOS the library runs on
LEMON_CONFIG = '#define LEMON_VERSION "1.3.1"\n#define LEMON_HAVE_LONG_LONG 1\n#define LEMON_USE_PTHREAD 1\n'
# PyPI's own has no line for a Mac, and picks the file by the system's name alone.
LOADER = '''import ctypes
import os


def load_library():
    return ctypes.CDLL(os.path.join(os.path.dirname(__file__), "{library}"))
'''


class Trouble(Exception):
    """Something the person can act on; its text is all they need."""


def library_name(system=sys.platform) -> str:
    return "ctypes_QuadriFlow." + ("dylib" if system == "darwin" else "so")


def wheel_tag(system=sys.platform, machine=None) -> str:
    machine = machine or platform.machine()
    if system == "darwin":
        return f"py3-none-macosx_{MACOS.replace('.', '_')}_{machine}"
    return f"py3-none-linux_{machine}"


def fetch(name: str) -> bytes:
    url, wanted = SOURCES[name]
    request = urllib.request.Request(url, headers={"User-Agent": "Meshwright-build"})
    for wait in (2, 10, None):
        try:
            with urllib.request.urlopen(request, timeout=120) as answer:
                data = answer.read()
            break
        except OSError as exc:
            # A site that is busy for a moment (503) is asked again; a file that is gone is not.
            if wait is None or getattr(exc, "code", 500) < 500:
                raise Trouble(f"{url} could not be downloaded: {exc}") from exc
            time.sleep(wait)
    got = hashlib.sha256(data).hexdigest()
    if got != wanted:
        raise Trouble(f"{url} is not the file this script was written for (SHA-256 {got}), so it was not used.")
    return data


def _unpack(data: bytes, folder: str) -> str:
    """Unpack a .tar.gz into `folder`; returns the one folder inside it."""
    with tarfile.open(fileobj=io.BytesIO(data)) as packed:
        packed.extractall(folder, filter="data")
    return os.path.join(folder, os.listdir(folder)[0])


def _unpack_headers(data: bytes, folder: str) -> str:
    """Boost's headers out of its NuGet package."""
    start = "lib/native/include/"
    with zipfile.ZipFile(io.BytesIO(data)) as packed:
        packed.extractall(folder, [n for n in packed.namelist() if n.startswith(start) and ".." not in n])
    return os.path.join(folder, *start.strip("/").split("/"))


def compile_library(work: str, compiler: str) -> str:
    """The compiled library's path."""
    print("Downloading QuadriFlow, Eigen and Boost (about 35 MB)", file=sys.stderr, flush=True)
    names = ("quadriflow", "bridge", "eigen", "boost")
    with concurrent.futures.ThreadPoolExecutor() as pool:
        data = dict(zip(names, pool.map(fetch, names)))
    root = _unpack(data["quadriflow"], os.path.join(work, "quadriflow"))
    eigen = _unpack(data["eigen"], os.path.join(work, "eigen"))
    boost = _unpack_headers(data["boost"], os.path.join(work, "boost"))
    lemon = os.path.join(root, "3rd", "lemon-1.3.1")
    with open(os.path.join(lemon, "lemon", "config.h"), "w", encoding="utf-8") as config:
        config.write(LEMON_CONFIG)
    bridge = os.path.join(work, "ctypes_QuadriFlow.cpp")
    # The bridge marks what it offers with DLLEXPORT, and gives that word no meaning on a Mac.
    offered = b'#define DLLEXPORT __attribute__((visibility("default")))\n'
    bridge_text = data["bridge"].replace(b"\r\n", b"\n")
    for line in (b"#elif __linux__\n#define DLLEXPORT \n", b"#elif __APPLE__\n"):
        if line not in bridge_text:
            raise Trouble("ctypes_QuadriFlow.cpp is not laid out as expected")
        bridge_text = bridge_text.replace(line, line.split(b"\n")[0] + b"\n" + offered)
    with open(bridge, "wb") as handle:
        handle.write(bridge_text)

    source = os.path.join(root, "src")
    files = [bridge] + [os.path.join(source, n) for n in sorted(os.listdir(source))
                        if n.endswith(".cpp") and n not in ("main.cpp", "post-solver.cpp")]       # its own programs
    files += [os.path.join(lemon, "lemon", n) for n in ("base.cc", "color.cc", "random.cc")]
    flags = ["-std=c++14", "-O3", "-fPIC", "-fvisibility=hidden", "-w"]
    for folder in (source, os.path.join(root, "3rd", "pcg32"), os.path.join(root, "3rd", "pss"), lemon, eigen, boost):
        flags += ["-I", folder]
    if sys.platform == "darwin":
        flags += ["-arch", platform.machine(), f"-mmacosx-version-min={MACOS}"]

    print(f"Compiling {len(files)} files. This takes a minute or two.", file=sys.stderr, flush=True)
    objects = [os.path.join(work, f"{i}.o") for i in range(len(files))]

    def one(pair):
        done = subprocess.run([compiler, *flags, "-c", pair[0], "-o", pair[1]], capture_output=True, text=True, check=False)
        if done.returncode:
            raise Trouble(f"{os.path.basename(pair[0])} did not compile:\n{done.stderr.strip()[-2000:]}")
    with concurrent.futures.ThreadPoolExecutor(os.cpu_count() or 2) as pool:
        list(pool.map(one, zip(files, objects)))
    library = os.path.join(work, library_name())
    if sys.platform == "darwin":
        link = ["-dynamiclib", "-arch", platform.machine(), f"-mmacosx-version-min={MACOS}",
                "-install_name", f"@rpath/{library_name()}"]
    else:
        # GCC's own libraries go inside, so it also runs where another compiler was used.
        link = ["-shared", "-static-libstdc++", "-static-libgcc"]
    done = subprocess.run([compiler, *link, *objects, "-lpthread", "-o", library], capture_output=True, text=True, check=False)
    if done.returncode:
        raise Trouble(f"The library could not be put together:\n{done.stderr.strip()[-2000:]}")
    licences = os.path.join(work, "LICENSES.txt")
    with open(licences, "w", encoding="utf-8") as out:
        for title, path in (("QuadriFlow", os.path.join(root, "LICENSE.txt")), ("LEMON", os.path.join(lemon, "LICENSE")),
                            ("Eigen", os.path.join(eigen, "COPYING.MPL2"))):
            with open(path, encoding="utf-8", errors="replace") as handle:
                out.write(f"{title}\n{'=' * len(title)}\n\n{handle.read().strip()}\n\n\n")
        out.write("Boost\n=====\n\nBoost's headers are used under the Boost Software License 1.0: "
                  "https://www.boost.org/LICENSE_1_0.txt\n")
    return library


def pack(package: bytes, library: str, licences: str, out: str) -> str:
    """PyPI's wheel with this system's library in it, under a version and a tag that say so."""
    version, tag, name = f"{VERSION}+meshwright", wheel_tag(), library_name()
    old, new = f"pyquadriflow-{VERSION}.dist-info/", f"pyquadriflow-{version}.dist-info/"
    files = {}
    with zipfile.ZipFile(io.BytesIO(package)) as source:
        for item in source.namelist():
            if item.endswith((".dll", ".so", "/RECORD", "/")):
                continue
            data = source.read(item)
            if item.endswith("/METADATA"):
                data = data.replace(f"\nVersion: {VERSION}\n".encode(), f"\nVersion: {version}\n".encode(), 1)
            elif item.endswith("/WHEEL"):
                data = (f"Wheel-Version: 1.0\nGenerator: Meshwright (scripts/build_quadriflow.py)\n"
                        f"Root-Is-Purelib: false\nTag: {tag}\n").encode()
            elif item.endswith("clib/load_library.py"):
                data = LOADER.format(library=name).encode()
            files[new + item[len(old):] if item.lower().startswith(old) else item] = data
    info = next(i for i in files if i.endswith("/METADATA")).rsplit("/", 1)[0]
    with open(library, "rb") as handle:
        files[f"pyQuadriFlow/clib/{name}"] = handle.read()
    with open(licences, "rb") as handle:
        files[f"{info}/licenses/LICENSES.txt"] = handle.read()

    record = []
    for item, data in files.items():
        digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
        record.append(f"{item},sha256={digest},{len(data)}")
    files[f"{info}/RECORD"] = ("\n".join([*record, f"{info}/RECORD,,"]) + "\n").encode()
    os.makedirs(out, exist_ok=True)
    path = os.path.join(out, f"pyquadriflow-{version}-{tag}.whl")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as wheel:
        for item, data in files.items():
            entry = zipfile.ZipInfo(item, (1980, 1, 1, 0, 0, 0))
            entry.compress_type, entry.external_attr = zipfile.ZIP_DEFLATED, 0o644 << 16
            wheel.writestr(entry, data)
    return path


def main(argv) -> int:
    if len(argv) != 1 or argv[0].startswith("-"):
        print(__doc__.strip(), file=sys.stderr)
        return 2
    try:
        if sys.platform == "win32":
            raise Trouble("Windows needs none of this: pip install pyQuadriFlow")
        compiler = shutil.which(os.environ.get("CXX") or "c++") or shutil.which("g++") or shutil.which("clang++")
        # On a Mac without the command line tools, c++ is there but only opens a window about them.
        if sys.platform == "darwin" and subprocess.run(["xcode-select", "-p"], capture_output=True, check=False).returncode:
            compiler = None
        if not compiler:
            how = "xcode-select --install" if sys.platform == "darwin" else "sudo apt install g++"
            raise Trouble(f"There is no C++ compiler here. To get one: {how}")
        with tempfile.TemporaryDirectory(prefix="meshwright-quadriflow-") as work:
            library = compile_library(work, compiler)
            print(pack(fetch("package"), library, os.path.join(work, "LICENSES.txt"), argv[0]))
    except Trouble as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
