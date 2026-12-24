"""
Smart retopology has to be survivable.

QuadriFlow can abort inside Eigen rather than raise, which in-process ends Meshwright
mid-operation, and its field optimiser can run for ten minutes on a mesh it cannot
solve. Neither is predictable from the input. So it runs in a child process on a
budget, and everything below is about what happens when that budget runs out.
"""
import numpy as np
import pytest
import trimesh

import engine.mesh_retopo as R


@pytest.fixture
def sphere():
    return trimesh.creation.icosphere(subdivisions=4, radius=40.0)


def test_it_runs_out_of_process():
    """In-process, an abort in QuadriFlow closes the application."""
    import os
    assert os.path.exists(R._QUADRIFLOW_WORKER)
    source = (R._QUADRIFLOW_WORKER and open(R._QUADRIFLOW_WORKER, encoding="utf-8").read())
    assert "import engine" not in source, "the worker must not depend on Meshwright's package path"


def test_the_budget_is_bounded():
    """Ten minutes of maybe is worse than two minutes and a fallback."""
    assert 30 <= R.QUADRIFLOW_TIMEOUT_S <= 300


class _Helper:
    """Stands in for the helper process: exits with `code`, or never exits."""
    def __init__(self, code=None):
        self.code, self.killed = code, False

    def wait(self, timeout=None):
        if self.code is None and not self.killed:
            raise R.subprocess.TimeoutExpired(cmd="quadriflow", timeout=timeout)
        return self.code if self.code is not None else 1

    def kill(self):
        self.killed = True


def test_a_crashing_worker_is_reported_not_raised(sphere, monkeypatch):
    crashed = _Helper(-1073741819)        # 0xC0000005, an access violation
    monkeypatch.setattr(R.subprocess, "Popen", lambda *a, **k: crashed)
    messages = []
    result = R._run_quadriflow(sphere, 200, 0, True, True,
                               lambda m, level="info": messages.append(m))

    assert result is None, "a crash must be reported as 'no result', not raised"
    assert any("uniform remeshing" in m for m in messages), messages


def test_a_stalled_worker_gives_up_and_says_so(sphere, monkeypatch):
    stalled = _Helper(None)
    monkeypatch.setattr(R.subprocess, "Popen", lambda *a, **k: stalled)
    monkeypatch.setattr(R, "QUADRIFLOW_TIMEOUT_S", 0.5)
    messages = []
    result = R._run_quadriflow(sphere, 200, 0, True, True,
                               lambda m, level="info": messages.append(m))

    assert result is None
    assert stalled.killed, "a helper past its budget must be ended, not left running"
    assert any("did not converge" in m for m in messages), messages


def test_a_stopped_worker_ends_quietly(sphere, monkeypatch):
    """Another seed won: this one is ended, and that is not news for the log."""
    import threading
    stalled = _Helper(None)
    monkeypatch.setattr(R.subprocess, "Popen", lambda *a, **k: stalled)
    stop = threading.Event()
    stop.set()
    messages = []
    result = R._run_quadriflow(sphere, 200, 0, True, True,
                               lambda m, level="info": messages.append(m), stop)

    assert result is None and stalled.killed
    assert messages == []


def test_retopology_still_produces_a_mesh_when_quadriflow_never_works(sphere, monkeypatch):
    """The whole point of the fallback chain: the user gets a result either way."""
    monkeypatch.setattr(R, "_run_quadriflow", lambda *a, **k: None)

    out, info = R.retopologize(sphere, 500, method="quadriflow")

    assert len(out.faces) > 0
    assert info["method_used"] != "none"
    assert "quadriflow" not in info["method_used"]
    assert info["final_faces"] < len(sphere.faces)


# ------------------------------------------------------------------ pre-decimation
def test_pre_decimation_returns_something_quadriflow_can_use(sphere):
    """QuadriFlow refuses anything that is not a closed manifold."""
    dense = trimesh.creation.icosphere(subdivisions=5, radius=40.0)
    reduced = R._pre_decimate(dense, 2_000, lambda *a, **k: None)

    assert len(reduced.faces) < len(dense.faces)
    assert R._is_manifold(reduced), "the quad field cannot be built on this"


def test_pre_decimation_leaves_a_small_mesh_alone(sphere):
    assert R._pre_decimate(sphere, len(sphere.faces) * 2, lambda *a, **k: None) is sphere


def test_pre_decimation_falls_back_when_the_quick_engine_tears_the_surface(monkeypatch):
    """
    fast-simplification is quick but can leave a non-manifold; MeshLab is slow and
    always manifold. The quick one is only accepted when the result is usable.
    """
    dense = trimesh.creation.icosphere(subdivisions=5, radius=40.0)

    torn = trimesh.Trimesh(vertices=dense.vertices, faces=dense.faces[:len(dense.faces) // 2],
                           process=False)
    monkeypatch.setattr(R.fastsim, "simplify",
                        lambda v, f, **kw: (np.asarray(torn.vertices), np.asarray(torn.faces)))
    monkeypatch.setattr(R, "_closed_copy", lambda m: m)      # deny the repair too

    messages = []
    out = R._pre_decimate(dense, 2_000, lambda m, level="info": messages.append(m))

    assert R._is_manifold(out), "an unusable pre-decimation was accepted"
    assert any("slower one" in m for m in messages), messages


def test_is_manifold_recognises_what_quadriflow_needs():
    closed = trimesh.creation.icosphere(subdivisions=2, radius=10.0)
    assert R._is_manifold(closed)

    plane = trimesh.Trimesh(vertices=[[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]],
                            faces=[[0, 1, 2], [0, 2, 3]], process=False)
    assert not R._is_manifold(plane), "an open surface is not a manifold solid"

    two = trimesh.util.concatenate([closed, closed.copy().apply_translation([50, 0, 0])])
    assert not R._is_manifold(two), "two bodies are not one manifold"


@pytest.mark.skipif(R.os.name == "nt", reason="on Windows a job object does this")
def test_a_helper_that_never_finishes_goes_with_its_window(tmp_path):
    """Ended from outside, Meshwright can stop nothing itself, and a field that never settles kept a core busy."""
    import os
    import signal
    import subprocess
    import sys
    import time

    import psutil

    stand_in = tmp_path / "lib" / "pyQuadriFlow"
    stand_in.mkdir(parents=True)
    (stand_in / "__init__.py").write_text("")
    (stand_in / "pyQuadriFlow.py").write_text(
        "import os, sys, time\n"
        "def pyquadriflow(*a):\n"
        f"    open({str(tmp_path / 'running')!r}, 'w').write(str(os.getpid()))\n"
        "    time.sleep(120)\n")
    np.savez(tmp_path / "in.npz", vertices=np.zeros((3, 3)), faces=np.zeros((1, 3), int), params=np.zeros(4, int))
    window = ("import subprocess, sys, time; "
              "subprocess.Popen([sys.executable, *sys.argv[1:]]); time.sleep(120)")
    parent = subprocess.Popen([sys.executable, "-c", window, R._QUADRIFLOW_WORKER, str(tmp_path / "in.npz"),
                               str(tmp_path / "out.npz")], env=dict(os.environ, PYTHONPATH=str(tmp_path / "lib")))
    helper = None
    try:
        for _ in range(100):
            if (tmp_path / "running").exists() and (tmp_path / "running").read_text():
                helper = psutil.Process(int((tmp_path / "running").read_text()))
                break
            time.sleep(0.1)
        assert helper is not None, "the helper never started"
        parent.send_signal(signal.SIGKILL)
        parent.wait(10)
        gone, _ = psutil.wait_procs([helper], timeout=6)
        assert gone, "still running after its window was ended"
    finally:
        parent.kill()
        if helper is not None and helper.is_running():
            helper.kill()
