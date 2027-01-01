"""Shared test setup: load the skill script by path and build synthetic atlases."""

import contextlib
import dataclasses
import importlib.util
import io
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PLUGIN_DIR = ROOT / "plugins" / "map-tools"
SKILL_DIR = PLUGIN_DIR / "skills" / "atlas-stitch"
SCRIPT = SKILL_DIR / "scripts" / "atlas_stitch.py"
FETCH_SKILL_DIR = PLUGIN_DIR / "skills" / "atlas-fetch"
FETCH_SCRIPT = FETCH_SKILL_DIR / "scripts" / "atlas_fetch.py"

sys.path.insert(0, str(Path(__file__).resolve().parent))


def load_script(name="atlas_stitch", path=SCRIPT):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


ast = load_script()
af = load_script("atlas_fetch", FETCH_SCRIPT)


def run(project, *args):
    """Run a script command in-process; returns (exit code, stdout + stderr)."""
    argv = [str(a) for a in args]
    if project is not None and argv[0] != "init":
        argv += ["--project", str(project)]
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        code = ast.main(argv)
    return code, buf.getvalue()


def run_fetch(project, *args):
    """Run an atlas_fetch command in-process with no delays; returns (exit code, output)."""
    argv = [str(a) for a in args]
    if project is not None:
        argv += ["--project", str(project)]
    if not any(a == "--delay" for a in argv):
        argv += ["--delay", "0"]
    if not any(a == "--backoff" for a in argv):
        argv += ["--backoff", "0"]
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        code = af.main(argv)
    return code, buf.getvalue()


@pytest.fixture
def script():
    return ast


def _cached(factory, tmp_path_factory, name, builder):
    """Build a synthetic atlas once per session; give each test its own copy."""
    key = f"_base_{name}"
    base = getattr(factory, key, None)
    if base is None:
        base = builder(tmp_path_factory.mktemp(f"{name}-base"))
        setattr(factory, key, base)
    return base


@pytest.fixture(scope="session")
def _atlas_cache():
    class Cache:
        pass
    return Cache()


def _copy(base, tmp_path):
    dest = tmp_path / base.root.name.split("-base")[0]
    shutil.copytree(base.root, dest)
    return dataclasses.replace(base, root=dest)


@pytest.fixture
def small_atlas(_atlas_cache, tmp_path_factory, tmp_path):
    import synthetic_atlas
    return _copy(_cached(_atlas_cache, tmp_path_factory, "small", synthetic_atlas.small_atlas), tmp_path)


@pytest.fixture
def noisy_atlas(_atlas_cache, tmp_path_factory, tmp_path):
    import synthetic_atlas
    return _copy(_cached(_atlas_cache, tmp_path_factory, "noisy", synthetic_atlas.noisy_atlas), tmp_path)


def _boundary_atlas(root):
    import synthetic_atlas
    return synthetic_atlas.build_atlas(root, cols=2, rows=2, anchor=1, rotations=[0, 1.0, -1.0, 0.5],
                                       scales=[1.0, 0.98, 1.02, 1.0], seed=4, boundary=True, inset=True)


@pytest.fixture
def boundary_atlas(_atlas_cache, tmp_path_factory, tmp_path):
    """Four plates with pink ward lines along the seams and a dark inset on plate 1."""
    return _copy(_cached(_atlas_cache, tmp_path_factory, "boundary", _boundary_atlas), tmp_path)


@pytest.fixture
def iiif_server():
    """A local IIIF server holding a small atlas: Cover, Index, Plate 1-4 (300x200)."""
    import iiif_server as mod
    srv = mod.IIIFServer()
    srv.add("cover", "Cover")
    srv.add("idx", "Index")
    for n in range(1, 5):
        srv.add(f"p{n}", f"Plate {n}")
    httpd = mod.start(srv)
    yield srv
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture
def sleeps(monkeypatch):
    """Record the script's sleeps instead of waiting."""
    calls = []
    monkeypatch.setattr(af.time, "sleep", lambda s: calls.append(s))
    return calls
