"""
Rays against a model on a computer with no Embree.

Measuring a wall, finding overhangs and checking a hollow all follow rays through the
model, and trimesh hands them to Intel's Embree. Embree has no ready-made Python package
for Linux on ARM. What trimesh does then asks, for every ray, for all the triangles in
the box the ray passes through, all at once: a printer check on a 10,000-face model
wanted 14 GB of memory and was killed.

This takes its place there: the triangles sorted along a space-filling curve into a tree
of boxes, and the rays followed down it together, in numpy. It finds the same triangles,
and the memory it takes does not grow with the rays. It is some twenty times slower than
Embree: 640,000 rays into as many triangles in 9 seconds rather than half a second.
"""
import os
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import trimesh

LEAF = 4                    # triangles in a box at the bottom of the tree
FAN = 8                     # boxes under each box
RAYS = 8192                 # rays followed at a time, to bound memory
PAIRS = 400_000             # ray and triangle pairs tried at a time
THREADS = max(1, min(4, (os.cpu_count() or 2) - 1))     # numpy lets go of Python while it works
FORWARD = -1e-6             # how far behind its start a ray may still touch a face, as in trimesh
EDGE = 1e-9                 # how far outside a triangle still counts as on it: no ray slips between two


def _spread(x: np.ndarray) -> np.ndarray:
    """The low 21 bits of `x`, two empty bits after each: a third of a Morton number."""
    x = x.astype(np.uint64)
    for shift, mask in ((32, 0x1F00000000FFFF), (16, 0x1F0000FF0000FF), (8, 0x100F00F00F00F00F),
                        (4, 0x10C30C30C30C30C3), (2, 0x1249249249249249)):
        x = (x | (x << np.uint64(shift))) & np.uint64(mask)
    return x


class Boxes:
    """The triangles of a model in a tree of boxes."""

    def __init__(self, triangles: np.ndarray):
        tri = np.asarray(triangles, dtype=np.float64)
        low, high = tri.min(axis=1), tri.max(axis=1)
        middle = (low + high) / 2.0
        floor = middle.min(axis=0) if len(tri) else np.zeros(3)
        size = float(np.ptp(middle, axis=0).max()) if len(tri) else 0.0
        cell = ((middle - floor) / (size or 1.0) * (2 ** 21 - 1)).astype(np.int64)
        code = _spread(cell[:, 0]) | (_spread(cell[:, 1]) << np.uint64(1)) | (_spread(cell[:, 2]) << np.uint64(2))
        self.order = np.argsort(code, kind="stable")
        self.corner = tri[self.order, 0]
        self.one = tri[self.order, 1] - self.corner
        self.two = tri[self.order, 2] - self.corner
        # A box a hair larger than what it holds, so that a flat one is still hit.
        hair = 1e-9 * max(1.0, float(np.abs(tri).max()) if len(tri) else 1.0)
        self.levels = [self._gather(low[self.order] - hair, high[self.order] + hair, LEAF)]
        while len(self.levels[-1][0]) > FAN:
            self.levels.append(self._gather(*self.levels[-1], FAN))

    @staticmethod
    def _gather(low, high, many):
        starts = np.arange(0, len(low), many)
        if not len(starts):
            return low, high
        return np.minimum.reduceat(low, starts), np.maximum.reduceat(high, starts)

    def hits(self, origins, directions, first: bool):
        """(triangle, ray, distance along the ray) of every hit, or of each ray's nearest one."""
        found = [(np.zeros(0, np.int64), np.zeros(0, np.int64), np.zeros(0))]
        if len(self.order) and len(origins):
            def follow(start):
                part = slice(start, start + RAYS)
                tri, ray, far = self._follow(origins[part], directions[part], first)
                return tri, ray + start, far
            with ThreadPoolExecutor(THREADS) as pool:
                found.extend(pool.map(follow, range(0, len(origins), RAYS)))
        return tuple(np.concatenate(column) for column in zip(*found, strict=True))

    def _follow(self, origins, directions, first):
        # Never exactly along an axis: dividing by nought would lose the rays that run
        # inside a box's own side. The lean is far below what a corner can be placed to.
        steep = np.where(np.abs(directions) < 1e-300, 1e-300, directions)
        with np.errstate(over="ignore"):
            per = 1.0 / steep
        low, _ = self.levels[-1]
        ray = np.repeat(np.arange(len(origins)), len(low))
        box = np.tile(np.arange(len(low)), len(origins))
        for level in range(len(self.levels) - 1, -1, -1):
            low, high = self.levels[level]
            kept_ray, kept_box, kept_near = [], [], []
            for lo in range(0, len(ray), PAIRS):
                r, b = ray[lo:lo + PAIRS], box[lo:lo + PAIRS]
                with np.errstate(over="ignore", invalid="ignore"):
                    a, z = (low[b] - origins[r]) * per[r], (high[b] - origins[r]) * per[r]
                near = np.fmin(a, z).max(axis=1)
                ok = (near <= np.fmax(a, z).min(axis=1)) & (np.fmax(a, z).min(axis=1) >= FORWARD)
                kept_ray.append(r[ok])
                kept_box.append(b[ok])
                kept_near.append(near[ok])
            ray, box, near = (np.concatenate(kept) if kept else np.zeros(0, np.int64)
                              for kept in (kept_ray, kept_box, kept_near))
            many, below = (FAN, len(self.levels[level - 1][0])) if level else (LEAF, len(self.order))
            if level:
                ray, box = self._under(ray, box, many, below)
        return (self._nearest if first else self._every)(origins, directions, ray, box, near)

    @staticmethod
    def _under(ray, box, many, below):
        """Each (ray, box) as (ray, what the box holds)."""
        child = (box[:, None] * many + np.arange(many)).ravel()
        there = child < below
        return np.repeat(ray, many)[there], child[there]

    def _every(self, origins, directions, ray, box, _near):
        found = [(np.zeros(0, np.int64), np.zeros(0, np.int64), np.zeros(0))]
        for lo in range(0, len(ray), PAIRS // LEAF):
            r, t = self._under(ray[lo:lo + PAIRS // LEAF], box[lo:lo + PAIRS // LEAF], LEAF, len(self.order))
            hit, far = self._touch(origins[r], directions[r], t)
            found.append((self.order[t[hit]], r[hit], far[hit]))
        return tuple(np.concatenate(column) for column in zip(*found, strict=True))

    def _nearest(self, origins, directions, ray, box, near):
        """Each ray's boxes from the nearest on, until the next one starts behind the hit it has."""
        by = np.lexsort((near, ray))
        ray, box, near = ray[by], box[by], near[by]
        best = np.full(len(origins), np.inf)
        which = np.full(len(origins), -1, np.int64)
        while len(ray):
            lead = np.r_[True, ray[1:] != ray[:-1]]
            r, t = self._under(ray[lead], box[lead], LEAF, len(self.order))
            hit, far = self._touch(origins[r], directions[r], t)
            r, t, far = r[hit], t[hit], far[hit]
            # Of the same distance (an edge between two faces), the lower face, whatever the order.
            by = np.lexsort((self.order[t], far, r))
            r, t, far = r[by], t[by], far[by]
            one = np.r_[True, r[1:] != r[:-1]] if len(r) else np.zeros(0, bool)
            r, t, far = r[one], self.order[t[one]], far[one]
            nearer = (far < best[r]) | ((far == best[r]) & (t < which[r]))
            best[r[nearer]], which[r[nearer]] = far[nearer], t[nearer]
            rest = ~lead & (near <= best[ray])
            ray, box, near = ray[rest], box[rest], near[rest]
        got = np.nonzero(which >= 0)[0]
        return which[got], got, best[got]

    def _touch(self, origins, directions, t):
        """Whether each ray meets its triangle, and how far along (Möller and Trumbore's test)."""
        one, two = self.one[t], self.two[t]
        across = np.cross(directions, two)
        lean = np.einsum("ij,ij->i", one, across)
        # A ray along the face, or a face with no area, meets it nowhere in particular.
        size = np.linalg.norm(one, axis=1) * np.linalg.norm(two, axis=1) * np.linalg.norm(directions, axis=1)
        ok = np.abs(lean) > 1e-12 * size
        per = np.divide(1.0, lean, out=np.zeros_like(lean), where=ok)
        off = origins - self.corner[t]
        u = np.einsum("ij,ij->i", off, across) * per
        turned = np.cross(off, one)
        v = np.einsum("ij,ij->i", directions, turned) * per
        far = np.einsum("ij,ij->i", two, turned) * per
        return ok & (u >= -EDGE) & (v >= -EDGE) & (u + v <= 1.0 + EDGE) & (far >= FORWARD), far


def _intersects_id(self, ray_origins, ray_directions, return_locations=False, multiple_hits=True, **_):
    """trimesh's RayMeshIntersector.intersects_id, through the tree of boxes."""
    origins = np.asarray(ray_origins, dtype=np.float64).reshape(-1, 3)
    directions = trimesh.util.unitize(np.asarray(ray_directions, dtype=np.float64).reshape(-1, 3))
    if len(origins) != len(directions):
        raise ValueError("Ray origin and direction don't match!")
    self._cache.verify()
    boxes = self._cache["boxes"]
    if boxes is None:
        boxes = self._cache["boxes"] = Boxes(self.mesh.triangles)
    tri, ray, far = boxes.hits(origins, directions, first=not multiple_hits)
    by = np.lexsort((far, ray))
    tri, ray, far = tri[by], ray[by], far[by]
    if return_locations:
        return tri, ray, origins[ray] + directions[ray] * far[:, None]
    return tri, ray


def install() -> bool:
    """Give trimesh these rays where it has no Embree. True when it did."""
    if trimesh.ray.has_embree:
        return False
    trimesh.ray.ray_triangle.RayMeshIntersector.intersects_id = _intersects_id
    return True
