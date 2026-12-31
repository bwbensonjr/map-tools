"""Regression check on the Cambridge 1916 example (runs only with its scans).

The example's transforms.json and corrections.json are the fit produced by
the original family-tree stitch.py from the same control files.
"""

import itertools
import json
import shutil

import numpy as np
import pytest

from conftest import ROOT, ast, run

EXAMPLE = ROOT / "examples" / "cambridge-1916-bromley"
SCANS = [EXAMPLE / "scans" / f"drs-{6592070 + n}.jpg" for n in range(1, 17)]


def test_example_validates():
    code, out = run(EXAMPLE, "validate")
    assert code == 0, out
    assert "0 errors" in out


@pytest.mark.skipif(not all(p.exists() for p in SCANS), reason="example scans not downloaded (run download.sh)")
def test_solve_matches_reference(tmp_path):
    for name in ("atlas.toml", "control_points.csv", "control_lines.csv"):
        shutil.copy(EXAMPLE / name, tmp_path / name)
    (tmp_path / "scans").symlink_to(EXAMPLE / "scans")
    code, out = run(tmp_path, "solve")
    assert code == 0, out
    ref_t = json.loads((EXAMPLE / "transforms.json").read_text())
    got_t = json.loads((tmp_path / "transforms.json").read_text())
    assert sorted(ref_t) == sorted(got_t)
    for k in ref_t:
        assert np.allclose(ref_t[k], got_t[k], atol=1e-6), k
    ref_c = json.loads((EXAMPLE / "corrections.json").read_text())
    got_c = json.loads((tmp_path / "corrections.json").read_text())
    assert sorted(ref_c) == sorted(got_c)
    for k in ref_c:
        assert np.allclose(ref_c[k]["pts"], got_c[k]["pts"], atol=1e-6)
        assert np.allclose(ref_c[k]["w"], got_c[k]["w"], atol=1e-6)
    # Every control feature agrees within 5 px after corrections.
    T, C = ast.Atlas(tmp_path).load_fit()
    points, lines, _, _ = ast.load_controls(tmp_path)
    for name, recs in points.items():
        pos = [ast.corrected(T, C, p, [x, y])[0] for p, x, y, _ in recs]
        for u, v in itertools.combinations(pos, 2):
            assert np.linalg.norm(u - v) < 5, name
    for name, a, xa, ya, b, xb, yb, n, _ in lines:
        d = ast.corrected(T, C, a, [xa, ya])[0] - ast.corrected(T, C, b, [xb, yb])[0]
        assert abs(np.dot(n, d)) < 5, name
