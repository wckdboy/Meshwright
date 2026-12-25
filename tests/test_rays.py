"""
engine/rays.py: rays on a computer with no Embree (Linux on ARM). The answers are those
Embree gives, and the memory does not grow with the rays: trimesh's own way without
Embree wanted 14 GB for one printer check.
"""
import os
import subprocess
import sys

import numpy as np
import pytest
import trimesh
from trimesh.ray.ray_triangle import RayMeshIntersector

from engine import rays

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Ours(RayMeshIntersector):
    intersects_id = rays._intersects_id


def _knot():
    """A lumpy closed shape with hollows and thin places, no two faces alike."""
    ball = trimesh.creation.icosphere(subdivisions=4, radius=10.0)
    v = ball.vertices
    r = 1.0 + 0.35 * np.sin(0.9 * v[:, 0]) * np.cos(0.7 * v[:, 1]) + 0.1 * np.sin(2.3 * v[:, 2])
    return trimesh.Trimesh(v * r[:, None], ball.faces, process=False)


def _rays(mesh, count=3000, seed=2):
    rng = np.random.default_rng(seed)
    low, high = mesh.bounds
    return rng.uniform(low - 5, high + 5, (count, 3)), trimesh.util.unitize(rng.normal(size=(count, 3)))


def test_a_ball_is_hit_where_geometry_says():
    ball = trimesh.creation.icosphere(subdivisions=5, radius=10.0)
    start = np.array([[0.1, 0.2, 30.0], [0.1, 0.2, 30.0], [0.1, 0.2, 0.3], [15.0, 0.0, 30.0]])
    way = np.array([[0.0, 0, -1], [0, 0, 1.0], [0, 0, 2.0], [0, 0, -1.0]])    # down, away, from inside, past it
    first = Ours(ball).intersects_first(start, way)
    assert (first >= 0).tolist() == [True, False, True, False]
    where, ray, _ = Ours(ball).intersects_location(start, way)
    assert np.bincount(ray, minlength=4).tolist() == [2, 0, 1, 0]
    assert np.allclose(np.abs(where[:, 2]), 10.0, atol=0.02)
    assert Ours(ball).intersects_any(start, way).tolist() == [True, False, True, False]


def test_a_ray_along_an_axis_and_along_a_side_is_not_lost():
    """Rays straight down a box's own sides divide by nought in a careless box test."""
    grid = trimesh.creation.box(extents=(10, 10, 10)).subdivide().subdivide()
    x, y = np.meshgrid(np.linspace(-5, 5, 21), np.linspace(-5, 5, 21))
    start = np.column_stack([x.ravel(), y.ravel(), np.full(x.size, 20.0)])
    first = Ours(grid).intersects_first(start, np.tile([0, 0, -1.0], (len(start), 1)))
    assert (first >= 0).all()
    top = grid.triangles_center[first][:, 2]
    inside = (np.abs(start[:, :2]) < 4.99).all(axis=1)
    assert np.allclose(top[inside], 5.0)


@pytest.mark.skipif(not trimesh.ray.has_embree, reason="Embree is not on this computer to compare with")
def test_the_answers_are_embrees():
    mesh = _knot()
    start, way = _rays(mesh)
    assert np.array_equal(Ours(mesh).intersects_first(start, way), mesh.ray.intersects_first(start, way))
    _, theirs, _ = mesh.ray.intersects_location(start, way)
    _, ours, _ = Ours(mesh).intersects_location(start, way)
    assert np.array_equal(np.bincount(ours, minlength=len(start)), np.bincount(theirs, minlength=len(start)))
    # From just under every face to the wall across: what the printer check measures.
    # Where a ray meets an edge, either face of it is right, so the distances are compared.
    inner, inwards = mesh.triangles_center - mesh.face_normals * 1e-3, -mesh.face_normals

    def across(tracer):
        face = tracer.intersects_first(inner, inwards)
        assert (face >= 0).all()
        side = mesh.face_normals[face]
        return np.einsum("ij,ij->i", mesh.triangles[face, 0] - inner, side) / np.einsum("ij,ij->i", inwards, side)

    assert np.allclose(across(Ours(mesh)), across(mesh.ray), atol=1e-3)


def test_the_model_is_measured_again_after_it_changed():
    ball = trimesh.creation.icosphere(subdivisions=2, radius=10.0)
    tracer = Ours(ball)
    start, way = [[0.1, 0.2, 30.0]], [[0, 0, -1.0]]
    assert abs(tracer.intersects_location(start, way)[0][:, 2].max() - 10.0) < 0.3
    ball.apply_scale(2.0)
    assert abs(tracer.intersects_location(start, way)[0][:, 2].max() - 20.0) < 0.6


@pytest.mark.parametrize("faces", [np.zeros((0, 3), int), np.array([[0, 1, 1]]), np.array([[0, 1, 2]])])
def test_an_empty_model_and_a_face_with_no_area_are_simply_missed(faces):
    mesh = trimesh.Trimesh([[0, 0, 0], [1.0, 0, 0], [0, 1.0, 0]], faces, process=False)
    first = Ours(mesh).intersects_first([[0.2, 0.2, 1.0]], [[0, 0, -1.0]])
    assert first.tolist() == ([0] if len(faces) and faces[0, 2] == 2 else [-1])


WITHOUT_EMBREE = """
import sys
sys.modules["embreex"] = None                       # as on Linux on ARM
import resource, numpy as np, trimesh
import engine
assert not trimesh.ray.has_embree
from engine import wall_thickness as WT
ball = trimesh.creation.icosphere(subdivisions=5, radius=10.0)          # 20,480 faces
before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
assert abs(WT.measure(ball, 0.8)["typical_mm"] - 20.0) < 0.2
first = ball.ray.intersects_first(ball.triangles_center - ball.face_normals * 1e-3, -ball.face_normals)
assert (first >= 0).all()
after = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
print("grew", (after - before) / (1 if sys.platform != "darwin" else 1024) / 1024)
"""


@pytest.mark.skipif(sys.platform == "win32", reason="Embree is always there on Windows, and resource is not")
def test_every_process_without_embree_uses_them_and_stays_small():
    done = subprocess.run([sys.executable, "-c", WITHOUT_EMBREE], cwd=ROOT, capture_output=True, text=True,
                          timeout=120, check=False)
    assert done.returncode == 0, done.stderr
    assert float(done.stdout.split()[1]) < 1000, done.stdout       # MB; trimesh's own way took over 10,000
