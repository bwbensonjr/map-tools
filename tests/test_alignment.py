"""Global fit, local corrections and the solve report (spec: alignment)."""

import itertools
import json
import re

import numpy as np

import synthetic_atlas
from conftest import ast, run


def fit(project):
    T, C = ast.Atlas(project).load_fit()
    return T, C


def solve(project, *extra):
    code, out = run(project, "solve", *extra)
    assert code == 0, out
    return out


# ---- 4.1 global fit


def test_known_transforms_recovered(small_atlas):
    solve(small_atlas.root)
    T, _ = fit(small_atlas.root)
    assert np.allclose(T[1], [[1, 0, 0], [0, 1, 0]])
    worst = 0.0
    for name, p, x, y in small_atlas.truth_rows:
        got = ast.apply(T[p], [x, y])[0]
        want = small_atlas.mosaic_of(small_atlas.features[name])[0]
        worst = max(worst, float(np.hypot(*(got - want))))
    assert worst < 0.5, worst


def test_pure_similarity(small_atlas):
    solve(small_atlas.root, "--affine-weight", "0")
    T, _ = fit(small_atlas.root)
    for p, m in T.items():
        assert abs(m[0, 0] - m[1, 1]) < 1e-9 and abs(m[0, 1] + m[1, 0]) < 1e-9, p


def test_affine_weight_from_config(small_atlas):
    toml = small_atlas.root / "atlas.toml"
    toml.write_text(toml.read_text().replace("[fit]\n", "[fit]\naffine_weight = 0\n"))
    solve(small_atlas.root)
    T, _ = fit(small_atlas.root)
    assert all(abs(m[0, 0] - m[1, 1]) < 1e-9 for m in T.values())


def test_point_on_three_plates_gives_three_pairs():
    points = {"hydrant_lafayette": [(6, 1, 1, 1), (7, 2, 2, 2), (8, 3, 3, 3)]}
    pairs = ast.point_pairs(points)
    assert sorted((p[1], p[4]) for p in pairs) == [(6, 7), (6, 8), (7, 8)]


def test_line_constrains_only_offset_across_street():
    # Plate 2 is plate 1 shifted by (10, 0). Points fix that; a vertical
    # street line (normal (1, 0)) read at different heights on the two plates
    # adds no residual, while one read 5 px apart across the street does.
    pts = [("p", 1, 100.0, 100.0, 2, 90.0, 100.0), ("q", 1, 400.0, 300.0, 2, 390.0, 300.0),
           ("r", 1, 100.0, 500.0, 2, 90.0, 500.0)]
    along = ("street", 1, 250.0, 100.0, 2, 240.0, 700.0, (1.0, 0.0))
    across = ("street", 1, 250.0, 100.0, 2, 245.0, 100.0, (1.0, 0.0))
    T, res = ast.solve_pairs(pts + [along], 1, 1000.0)
    assert dict((k[0], v) for k, v in res)["street/line"] < 1e-6
    assert np.allclose(T[2], [[1, 0, 10], [0, 1, 0]], atol=1e-6)
    T, res = ast.solve_pairs(pts + [across], 1, 1000.0)
    assert dict((k[0], v) for k, v in res)["street/line"] > 1.0
    assert not np.allclose(T[2], [[1, 0, 10], [0, 1, 0]], atol=0.1)


def test_exclude_leaves_files_unchanged(small_atlas):
    path = small_atlas.root / "control_points.csv"
    before = path.read_text()
    name = small_atlas.truth_rows[0][0]
    out = solve(small_atlas.root, "--exclude", name, "--show", "1000")
    assert path.read_text() == before
    assert not re.search(rf"\b{name}\b", out)
    corr = json.loads((small_atlas.root / "corrections.json").read_text())
    assert corr  # still fitted from the others


# ---- 4.2 local corrections


def disagreements(atlas_project):
    a = ast.Atlas(atlas_project)
    T, C = a.load_fit()
    points, lines, _, _ = ast.load_controls(a.project)
    out = {}
    for name, recs in points.items():
        pos = [ast.corrected(T, C, p, [x, y])[0] for p, x, y, _ in recs]
        out[name] = max(np.linalg.norm(u - v) for u, v in itertools.combinations(pos, 2))
    return out


def test_corrections_close_residuals(noisy_atlas):
    out = solve(noisy_atlas.root)
    rmax = float(re.search(r"max ([\d.]+)", out).group(1))
    assert rmax > 10  # the global fit alone leaves real residuals
    d = disagreements(noisy_atlas.root)
    assert max(d.values()) < 5, sorted(d.items(), key=lambda t: -t[1])[:3]


def test_corrections_fade_far_from_features(noisy_atlas):
    solve(noisy_atlas.root)
    T, C = fit(noisy_atlas.root)
    sigma = ast.Atlas(noisy_atlas.root).cfg["fit"]["correction_radius"]
    xs, ys = np.meshgrid(np.arange(-3000, 6000, 50.0), np.arange(-3000, 5000, 50.0))
    X = np.stack([xs.ravel(), ys.ravel()], -1)
    checked = 0
    for p, c in C.items():
        P = np.array(c["pts"])
        far = np.min(np.linalg.norm(X[:, None, :] - P[None], axis=-1), axis=1) > 3 * sigma
        d = np.linalg.norm(ast.displacement(c, X[far]), axis=1)
        assert d.max() < 1.0, (p, d.max())
        checked += far.sum()
    assert checked > 1000


def test_corrections_stay_local_for_one_edge():
    # Features only along the left edge of a plate, with 30 px corrections.
    anchors = {5: [(0.0, y, 30.0, -20.0 + y / 100, "f") for y in np.arange(0, 2000, 150.0)]}
    c = ast.fit_corrections(anchors, 600.0, 0.02)[5]
    near = ast.displacement(c, [[0.0, 900.0]])[0]
    assert np.linalg.norm(near - [30, -11]) < 2
    far = ast.displacement(c, [[x, y] for x in (1801, 2500, 4000) for y in (0, 1000, 2000)])
    assert np.linalg.norm(far, axis=1).max() < 1.0


def test_no_corrections(small_atlas):
    out = solve(small_atlas.root, "--no-corrections")
    assert "local corrections: off" in out
    assert json.loads((small_atlas.root / "corrections.json").read_text()) == {}


# ---- 4.3 report and outputs


def test_misread_point_listed_first(noisy_atlas):
    out = solve(noisy_atlas.root)
    first = out.split("worst first:\n")[1].splitlines()[0]
    assert noisy_atlas.misread[0] in first, first
    assert "<--" in first
    assert re.search(r"rms [\d.]+  max [\d.]+  n \d+", out)
    assert re.search(r"local corrections: \d+ anchors, largest [\d.]+ px", out)
    assert re.search(r"plate +3: scale [\d.]+ rot +-?[\d.]+ aniso [\d.]+", out)


def test_solve_is_reproducible(noisy_atlas):
    solve(noisy_atlas.root)
    t1 = (noisy_atlas.root / "transforms.json").read_bytes()
    c1 = (noisy_atlas.root / "corrections.json").read_bytes()
    solve(noisy_atlas.root)
    assert (noisy_atlas.root / "transforms.json").read_bytes() == t1
    assert (noisy_atlas.root / "corrections.json").read_bytes() == c1


def test_implausible_scale_and_big_correction_flagged(tmp_path):
    a = synthetic_atlas.build_atlas(tmp_path, scales=[1.0, 1.08, 1.0, 1.0], seed=3)
    rows = (tmp_path / "control_points.csv").read_text().splitlines()
    # Push one copy of a feature 120 px: its correction exceeds 40 px.
    name, p, x, y = rows[2].split(",")
    rows[2] = f"{name},{p},{float(x) + 120:.2f},{y}"
    (tmp_path / "control_points.csv").write_text("\n".join(rows) + "\n")
    out = solve(tmp_path)
    assert re.search(r"plate +2: scale 0\.9[0-3]\d .*<-- check scale", out), out
    assert not re.search(r"plate +3: .*<-- check", out)
    assert "warning: correction above 40 px" in out
