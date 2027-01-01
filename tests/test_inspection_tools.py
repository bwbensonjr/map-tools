"""scan-panels, pick --scan, overview, where and seams (spec: seam-inspection)."""

import math
import re
import shlex

import cv2
import numpy as np

import synthetic_atlas
from conftest import ast, run
from synthetic_atlas import HYDRANT_BGR


def last_path(out):
    from pathlib import Path
    return Path(out.strip().splitlines()[-1])


def solve(atlas):
    code, out = run(atlas.root, "solve")
    assert code == 0, out
    return out


# ---- scan-panels


def test_scan_panels_own_centre_per_plate(small_atlas):
    assert not (small_atlas.root / "transforms.json").exists()
    name = next(r[0] for r in small_atlas.truth_rows if r[1] == 2
                and any(q[0] == r[0] and q[1] == 1 for q in small_atlas.truth_rows))
    pos = {p: (x, y) for n, p, x, y in small_atlas.truth_rows if n == name}
    args = [v for p in (1, 2) for v in (p, round(pos[p][0]), round(pos[p][1]))]
    code, out = run(small_atlas.root, "scan-panels", *args, "--half", 50, "--grid", 0)
    assert code == 0, out
    path = last_path(out)
    assert path.name == (f"scan-panels-1-{round(pos[1][0])}-{round(pos[1][1])}_"
                         f"2-{round(pos[2][0])}-{round(pos[2][1])}-h50.jpg")
    img = cv2.imread(str(path)).astype(int)
    assert img.shape[:2] == (100, 200)
    for k, p in enumerate((1, 2)):
        pane = img[:, 100 * k:100 * (k + 1)]
        blue = np.all(np.abs(pane - HYDRANT_BGR) <= 60, axis=-1)
        ys, xs = np.nonzero(blue[35:65, 35:65])
        assert len(xs) > 20
        assert abs(xs.mean() + 35 - (pos[p][0] - round(pos[p][0]) + 50)) < 2   # centred on its own position
        assert abs(ys.mean() + 35 - (pos[p][1] - round(pos[p][1]) + 50)) < 2


def test_scan_panels_grid_labels_in_scan_px(small_atlas):
    code, out = run(small_atlas.root, "scan-panels", 2, 600, 400, "--half", 60, "--grid", 20)
    assert code == 0, out
    img = cv2.imread(str(last_path(out)))
    # Green grid lines at scan px 560, 580, ... : columns (x - 540) in the panel.
    col = img[:, 20].astype(int)
    green = col[:, 1] - np.maximum(col[:, 0], col[:, 2])
    assert (green > 40).sum() > 60


def test_scan_panels_unknown_plate(small_atlas):
    code, out = run(small_atlas.root, "scan-panels", 9, 100, 100)
    assert code == 1 and "unknown plate 9" in out


def test_panels_raw_unchanged_name(small_atlas):
    code, out = run(small_atlas.root, "panels", 500, 500, 1, 2, "--raw", "--half", 40)
    assert code == 0 and last_path(out).name == "panels-raw-1-2-500-500-h40.jpg"


# ---- pick --scan


def test_pick_scan_appends_exact_rows(small_atlas):
    assert not (small_atlas.root / "transforms.json").exists()
    before = (small_atlas.root / "control_points.csv").read_text()
    code, out = run(small_atlas.root, "pick", "hydrant_inman", "1", "420", "925.5", "2", "3975", "1085", "--scan")
    assert code == 0, out
    text = (small_atlas.root / "control_points.csv").read_text()
    assert text == before + "hydrant_inman,1,420,925.5\nhydrant_inman,2,3975,1085\n"


def test_pick_scan_unknown_plate_writes_nothing(small_atlas):
    before = (small_atlas.root / "control_points.csv").read_text()
    code, out = run(small_atlas.root, "pick", "x", 1, 10, 10, 7, 10, 10, "--scan")
    assert code == 1 and "unknown plate 7" in out and "nothing written" in out
    assert (small_atlas.root / "control_points.csv").read_text() == before


# ---- overview


def test_overview_sheet(small_atlas):
    code, out = run(small_atlas.root, "overview", "--width", 300)
    assert code == 0, out
    path = last_path(out)
    assert path.parent.name == "debug" and path.name == "overview.jpg"
    img = cv2.imread(str(path))
    assert img.shape[1] == 2 * 300 + 10           # 4 plates: 2 x 2
    red = np.all(np.abs(img.astype(int) - [0, 0, 230]) <= 40, axis=-1)
    for r0, c0 in ((0, 0), (0, 310), (img.shape[0] // 2 + 5, 0), (img.shape[0] // 2 + 5, 310)):
        assert red[r0:r0 + img.shape[0] // 2, c0:c0 + 300].sum() > 30   # each tile has its tag


def test_overview_subset_and_extra(small_atlas):
    extra = small_atlas.root / "scans" / "plate-1.png"
    code, out = run(small_atlas.root, "overview", "2-3", "--extra", extra, "--width", 200)
    assert code == 0, out
    assert last_path(out).name == "overview-2-3.jpg"
    img = cv2.imread(str(last_path(out)))
    assert img.shape[1] == 2 * 200 + 10           # 3 tiles: 2 columns


# ---- where


def test_where_round_trip(small_atlas):
    solve(small_atlas)
    a = ast.Atlas(small_atlas.root)
    T, _ = a.load_fit()
    name, p, x, y = next(r for r in small_atlas.truth_rows if r[1] == 3)
    code, out = run(small_atlas.root, "where", 3, x, y)
    assert code == 0, out
    m = re.search(r"mosaic \((-?\d+), (-?\d+)\) global fit", out)
    X = np.array([float(m.group(1)), float(m.group(2))])
    truth = small_atlas.mosaic_of(small_atlas.features[name])[0]
    assert np.abs(X - truth).max() <= 1.0
    assert "with local corrections" in out or "no local correction" in out
    code, out = run(small_atlas.root, "where", "--to", 3, *ast.apply(T[3], [x, y])[0])
    assert code == 0, out
    m = re.search(r"plate 3 scan px \((-?\d+), (-?\d+)\)", out)
    assert abs(float(m.group(1)) - x) <= 0.5 + 0.5 and abs(float(m.group(2)) - y) <= 1.0
    assert "inside plate 3's page" in out
    code, out = run(small_atlas.root, "where", "--to", 3, -5000, -5000)
    assert "outside plate 3's page" in out


def test_where_round_trip_subpixel(small_atlas):
    solve(small_atlas)
    a = ast.Atlas(small_atlas.root)
    T, _ = a.load_fit()
    q = ast.apply(ast.inverse(T[2]), ast.apply(T[2], [[1234.0, 567.0]]))[0]
    assert np.abs(q - [1234, 567]).max() < 0.5


def test_where_render_pixel(small_atlas):
    solve(small_atlas)
    code, out = run(small_atlas.root, "render", "--scale", 0.25, "--out", "m.jpg")
    assert code == 0, out
    import json
    meta = json.loads((small_atlas.root / "m.json").read_text())
    X = np.array([400.0, 300.0])
    u = (X - meta["origin"]) * meta["scale"]
    code, out = run(small_atlas.root, "where", "--render", "m.jpg", *u)
    assert code == 0, out
    m = re.search(r"mosaic \((-?\d+), (-?\d+)\)", out)
    assert abs(float(m.group(1)) - 400) <= 1 / 0.25 and abs(float(m.group(2)) - 300) <= 1 / 0.25
    assert "with local corrections" in out


def test_where_needs_fit(small_atlas):
    code, out = run(small_atlas.root, "where", 2, 10, 10)
    assert code == 1 and "run solve" in out


# ---- seams


def seam_line(out, a, b):
    return next(ln for ln in out.splitlines() if ln.startswith(f"seam {a}-{b}:"))


def test_seams_before_any_solve(small_atlas):
    code, out = run(small_atlas.root, "seams")
    assert code == 0, out
    for a, b in ((1, 2), (1, 3), (2, 4), (3, 4)):
        line = seam_line(out, a, b)
        assert "scale" in line and "rms" in line and "worst" in line, line
        assert "check" not in line, line
    assert "solve to locate" in out


def test_seams_unchecked_pair(small_atlas):
    toml = small_atlas.root / "atlas.toml"
    toml.write_text(toml.read_text().replace("adjacency = [", "adjacency = [[1, 4], "))
    code, out = run(small_atlas.root, "seams")
    line = seam_line(out, 1, 4)
    assert "points" in line
    only = run(small_atlas.root, "seams", "--pair", "1-4")[1]
    assert sum(ln.startswith("seam ") for ln in only.splitlines()) == 1


def test_seams_names_misread_seed(noisy_atlas):
    code, out = run(noisy_atlas.root, "seams")
    assert code == 0, out
    name, p = noisy_atlas.misread
    lines = [ln for ln in out.splitlines() if ln.startswith("seam ")]
    rms = {ln.split(":")[0]: float(re.search(r"rms ([\d.]+)", ln).group(1)) for ln in lines if "rms" in ln}
    bad = [ln for ln in lines if f"worst {name} " in ln]
    assert bad, out
    bad_key = bad[0].split(":")[0]
    assert str(p) in bad_key.split()[1].split("-")
    others = [v for k, v in rms.items() if k != bad_key]
    assert rms[bad_key] > 2 * max(others)


def test_seams_nominal_scale(tmp_path):
    atlas = synthetic_atlas.build_atlas(tmp_path, cols=2, rows=1, anchor=1, scales=[1.0, 1 / 1.5], seed=3)
    code, out = run(atlas.root, "seams")
    assert "check scale" in seam_line(out, 1, 2)
    toml = atlas.root / "atlas.toml"
    toml.write_text(toml.read_text() + "\n[plate.2]\nnominal_scale = 1.5\n")
    code, out = run(atlas.root, "seams")
    line = seam_line(out, 1, 2)
    assert "check" not in line and "expected 1.500" in line and "scale 1.5" in line


def test_seams_location_and_command_runs(small_atlas):
    solve(small_atlas)
    code, out = run(small_atlas.root, "seams")
    assert code == 0, out
    cmds = [ln.split(": ", 1)[1] for ln in out.splitlines() if ln.strip().startswith("at (")]
    assert len(cmds) == 4
    a = ast.Atlas(small_atlas.root)
    T, _ = a.load_fit()
    for cmd in cmds:
        argv = shlex.split(cmd)
        assert argv[0] == "seam-composite"
        x, y, pa, pb = float(argv[1]), float(argv[2]), int(argv[3]), int(argv[4])
        for p in (pa, pb):   # the point lies on both plates' pages
            (mn, mx) = ast.plate_bounds(a, T, p)
            assert np.all(mn <= [x, y]) and np.all([x, y] <= mx)
        code, res = run(small_atlas.root, *argv, "--zoom", 0.25)
        assert code == 0, res


def test_similarity_helper():
    A = np.array([[0, 0], [100, 0], [0, 50.0]])
    th = math.radians(10)
    R = 1.5 * np.array([[math.cos(th), -math.sin(th)], [math.sin(th), math.cos(th)]])
    B = (A - [3, 4]) @ np.linalg.inv(R).T
    s, rot, res = ast.similarity(A, B)
    assert abs(s - 1.5) < 1e-9 and abs(rot - 10) < 1e-6 and res.max() < 1e-6
