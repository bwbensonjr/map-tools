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

sys.path.insert(0, str(Path(__file__).resolve().parent))


def load_script():
    spec = importlib.util.spec_from_file_location("atlas_stitch", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules["atlas_stitch"] = module
    spec.loader.exec_module(module)
    return module


ast = load_script()


def run(project, *args):
    """Run a script command in-process; returns (exit code, stdout + stderr)."""
    argv = [str(a) for a in args]
    if project is not None and argv[0] != "init":
        argv += ["--project", str(project)]
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        code = ast.main(argv)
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
