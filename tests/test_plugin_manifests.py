"""The marketplace and plugin manifests pass `claude plugin validate --strict`."""

import json
import shutil
import subprocess

import pytest

from conftest import PLUGIN_DIR, ROOT

claude = shutil.which("claude")
needs_claude = pytest.mark.skipif(claude is None, reason="claude CLI not installed")


@needs_claude
@pytest.mark.parametrize("path", [ROOT, PLUGIN_DIR], ids=["marketplace", "plugin"])
def test_manifest_validates(path):
    r = subprocess.run([claude, "plugin", "validate", "--strict", str(path)],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "Validation passed" in r.stdout


@needs_claude
def test_broken_manifest_fails(tmp_path):
    plugin = tmp_path / "map-tools"
    shutil.copytree(PLUGIN_DIR, plugin)
    manifest = plugin / ".claude-plugin" / "plugin.json"
    data = json.loads(manifest.read_text())
    del data["name"]
    manifest.write_text(json.dumps(data))
    r = subprocess.run([claude, "plugin", "validate", "--strict", str(plugin)],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode != 0


def test_version_only_in_plugin_manifest():
    market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text())
    plugin = json.loads((PLUGIN_DIR / ".claude-plugin" / "plugin.json").read_text())
    assert market["name"] == "map-tools"
    [entry] = market["plugins"]
    assert entry["name"] == "map-tools" and entry["source"] == "./plugins/map-tools"
    assert "version" not in entry
    assert plugin["name"] == "map-tools"
    assert plugin["version"].count(".") == 2
