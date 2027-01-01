"""panels, seam-composite, profile, pick and line (spec: seam-inspection)."""

import json
import re
import shlex
import sys
from pathlib import Path

import cv2
import numpy as np

from conftest import SCRIPT, SKILL_DIR, ast, run


def solved(atlas):
    code, out = run(atlas.root, "solve")
    assert code == 0, out
    return ast.Atlas(atlas.root).load_fit()[0]


def printed_path(out):
    return Path(out.strip().splitlines()[-1])


# ---- 6.1 panels and seam-composite


def test_panels_size_and_path(small_atlas):
    solved(small_atlas)
    code, out = run(small_atlas.root, "panels", 1000, 700, 1, 2, 3, "--half", 120, "--zoom", 1.5, "--grid", 10)
    assert code == 0, out
    path = printed_path(out)
    assert path.parent == small_atlas.root.resolve() / "debug"
    assert path.name == "panels-1-2-3-1000-700-h120.jpg"
    img = cv2.imread(str(path))
    n = int(2 * 120 * 1.5)
    assert img.shape[:2] == (n, 3 * n)


def test_panels_place_feature_at_same_grid_position(small_atlas):
    # A feature on two plates sits at the same spot in both panels (global fit).
    solved(small_atlas)
    name = next(n for n, p, _, _ in small_atlas.truth_rows if p == 2)
    X = small_atlas.mosaic_of(small_atlas.features[name])[0]
    plates = sorted(p for n, p, _, _ in small_atlas.truth_rows if n == name)
    code, out = run(small_atlas.root, "panels", round(X[0]), round(X[1]), *plates, "--half", 60, "--grid", 0)
    img = cv2.imread(str(printed_path(out)))
    n = 120
    for k in range(len(plates)):
        panel = img[:, k * n:(k + 1) * n].astype(int)
        blue = np.all(np.abs(panel - [200, 70, 20]) <= 60, axis=-1)
        ys, xs = np.nonzero(blue[40:80, 40:80])
        assert len(xs) > 20
        assert abs(xs.mean() + 40 - (X[0] - round(X[0]) + 60)) < 2


def test_seam_composite_shows_boundaries_and_labels(small_atlas):
    solved(small_atlas)
    # The point where all four plates meet.
    X = small_atlas.mosaic_of((60 + 900, 60 + 750))[0]
    code, out = run(small_atlas.root, "seam-composite", round(X[0]), round(X[1]), "--half", 300)
    assert code == 0, out
    path = printed_path(out)
    assert path.parent == small_atlas.root.resolve() / "debug"
    assert path.name.startswith("seam-all-")
    img = cv2.imread(str(path))
    assert img.shape[:2] == (600, 600)
    red = np.all(np.abs(img.astype(int) - [0, 0, 255]) <= 40, axis=-1)
    assert red[:, 300].any() and red[300, :].any()  # boundaries cross the window
    # Each quadrant is labelled with its plate in its own colour.
    for p in small_atlas.plates:
        c = ast.PALETTE[p % len(ast.PALETTE)]
        assert np.all(np.abs(img.astype(int) - c) <= 30, axis=-1).sum() > 40, p


# ---- 6.2 profile


def profile_project(tmp_path):
    (tmp_path / "scans").mkdir()
    base = np.full((400, 600), 255, np.uint8)
    for x in (200, 230, 300):
        base[:, x - 1:x + 2] = 0
    shifted = np.roll(base, 32, axis=1)
    cv2.imwrite(str(tmp_path / "scans" / "p1.png"), base)
    cv2.imwrite(str(tmp_path / "scans" / "p2.png"), shifted)
    (tmp_path / "atlas.toml").write_text('plates = "1-2"\nanchor = 1\n[scans]\npattern = "p{n}.png"\n')
    ident = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]]
    (tmp_path / "transforms.json").write_text(json.dumps({"1": ident, "2": ident}))
    return tmp_path


def test_profile_measures_offset_across_street(tmp_path):
    code, out = run(profile_project(tmp_path), "profile", 280, 200, 1, 2, "--half", 120)
    assert code == 0, out
    rows = {int(m.group(1)): [float(v) for v in m.group(2).split()]
            for m in re.finditer(r"plate +(\d+): ([\d. ]+)$", out, re.M)}
    a, b = rows[1], rows[2]
    assert len(a) == 3 and len(b) == 3, out
    assert np.allclose(a, [200, 230, 300], atol=1)
    assert np.allclose(np.array(b) - np.array(a), 32, atol=2)
    assert "best shift +32" in out


def test_profile_vertical(tmp_path):
    (tmp_path / "scans").mkdir()
    img = np.full((400, 300), 255, np.uint8)
    img[149:152] = 0
    cv2.imwrite(str(tmp_path / "scans" / "p1.png"), img)
    cv2.imwrite(str(tmp_path / "scans" / "p2.png"), np.roll(img, -10, axis=0))
    (tmp_path / "atlas.toml").write_text('plates = "1-2"\nanchor = 1\n[scans]\npattern = "p{n}.png"\n')
    ident = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]]
    (tmp_path / "transforms.json").write_text(json.dumps({"1": ident, "2": ident}))
    code, out = run(tmp_path, "profile", 100, 150, 1, 2, "--axis", "v", "--half", 50)
    assert re.search(r"plate +1: 150\.0", out) and re.search(r"plate +2: 140\.0", out), out


# ---- 6.3 pick and line


def test_pick_round_trip(small_atlas):
    solved(small_atlas)
    path = small_atlas.root / "control_points.csv"
    before = path.read_text()
    name = small_atlas.truth_rows[-1][0]
    truth = {p: (x, y) for n, p, x, y in small_atlas.truth_rows if n == name}
    X = small_atlas.mosaic_of(small_atlas.features[name])[0]
    spec = [v for p in truth for v in (p, f"{X[0]:.2f}", f"{X[1]:.2f}")]
    code, out = run(small_atlas.root, "pick", "picked", *spec)
    assert code == 0, out
    text = path.read_text()
    assert text.startswith(before)
    new = [ln.split(",") for ln in text[len(before):].splitlines()]
    assert len(new) == len(truth)
    for nm, p, x, y in new:
        assert nm == "picked"
        tx, ty = truth[int(p)]
        assert np.hypot(float(x) - tx, float(y) - ty) <= 1
    assert f"picked: plate {new[0][1]} ({new[0][2]},{new[0][3]})" in out


def test_pick_unknown_plate_writes_nothing(small_atlas):
    solved(small_atlas)
    path = small_atlas.root / "control_points.csv"
    before = path.read_text()
    code, out = run(small_atlas.root, "pick", "x", 1, 10, 10, 9, 20, 20)
    assert code == 1 and "unknown plate 9" in out
    assert path.read_text() == before


def test_pick_existing_name_rejected(small_atlas):
    solved(small_atlas)
    name, p, _, _ = small_atlas.truth_rows[0]
    before = (small_atlas.root / "control_points.csv").read_text()
    code, out = run(small_atlas.root, "pick", name, p, 10, 10)
    assert code == 1 and "already recorded" in out
    assert (small_atlas.root / "control_points.csv").read_text() == before


def test_line_creates_file_and_reports_offset(small_atlas):
    T = solved(small_atlas)
    path = small_atlas.root / "control_lines.csv"
    assert not path.exists()
    code, out = run(small_atlas.root, "line", "windsor_1_2", 1, 2, 1000, 400, 32, 0, 101.5)
    assert code == 0, out
    text = path.read_text()
    assert text.startswith("# Street lines drawn on two plates")
    rows = [ln for ln in text.splitlines() if ln and not ln.startswith("#")]
    assert rows[0] == ",".join(ast.LINES_HEADER) and len(rows) == 2
    f = rows[1].split(",")
    assert f[:2] == ["windsor_1_2", "1"] and f[4] == "2"
    off = float(re.search(r"offset across street ([+-][\d.]+) px", out).group(1))
    assert abs(abs(off) - 31.4) < 0.5
    # The plate-2 reading maps back to (1032, 400) by the global fit.
    xb = ast.apply(T[2], [float(f[5]), float(f[6])])[0]
    assert np.allclose(xb, [1032, 400], atol=1)
    nx, ny = float(f[7]), float(f[8])
    assert abs(np.hypot(nx, ny) - 1) < 1e-3
    # A second line is appended under the same header; the result validates.
    run(small_atlas.root, "line", "other", 1, 2, 1000, 500, 0, 5, 0)
    assert path.read_text().count("name,a,xa") == 1
    code, out = run(small_atlas.root, "validate")
    assert code == 0, out


# ---- 6.4 every command in the seam-inspection reference runs


def fenced_commands(doc):
    prefix = 'uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_stitch.py"'
    cmds = []
    for block in re.findall(r"```(?:bash|sh)\n(.*?)```", doc, re.S):
        for line in block.splitlines():
            line = line.strip()
            if line.startswith(prefix):
                cmds.append(shlex.split(line[len(prefix):]))
    return cmds


def test_seam_inspection_reference_commands_run(small_atlas, monkeypatch):
    doc = (SKILL_DIR / "references" / "seam-inspection.md").read_text()
    cmds = fenced_commands(doc)
    assert len(cmds) >= 6
    assert {c[0] for c in cmds} >= {"panels", "seam-composite", "profile", "pick", "line", "solve"}
    monkeypatch.chdir(small_atlas.root)
    solved(small_atlas)
    for argv in cmds:
        code, out = run(None, *argv)
        assert code == 0, (argv, out)


def test_script_runs_standalone(tmp_path):
    import subprocess
    r = subprocess.run([sys.executable, str(SCRIPT), "--help"], capture_output=True, text=True, cwd=tmp_path)
    assert r.returncode == 0
    for cmd in ("init", "validate", "solve", "render", "panels", "seam-composite", "profile", "pick", "line",
                "scan-panels", "overview", "where", "seams"):
        assert cmd in r.stdout


def test_panels_raw_needs_no_fit(small_atlas):
    # Before any solve: read a feature in a plate's own scan pixels.
    assert not (small_atlas.root / "transforms.json").exists()
    name, p, x, y = next(r for r in small_atlas.truth_rows if r[1] == 2)
    code, out = run(small_atlas.root, "panels", round(x), round(y), 2, "--raw", "--half", 50, "--grid", 0)
    assert code == 0, out
    path = printed_path(out)
    assert path.name == f"panels-raw-2-{round(x)}-{round(y)}-h50.jpg"
    img = cv2.imread(str(path)).astype(int)
    blue = np.all(np.abs(img - [200, 70, 20]) <= 60, axis=-1)
    ys, xs = np.nonzero(blue[35:65, 35:65])
    assert len(xs) > 20 and abs(xs.mean() + 35 - (x - round(x) + 50)) < 2
