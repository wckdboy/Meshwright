"""
3D Mesh Processing Engine
"""
import contextlib
import importlib.util

# Linux on ARM has no Embree package: there, rays go through engine/rays.py. Done here
# because every process of the program (the window, a batch, a cut) comes through here.
if importlib.util.find_spec("embreex") is None:
    with contextlib.suppress(ImportError):       # no trimesh either: the self-test says so
        from engine import rays

        rays.install()
