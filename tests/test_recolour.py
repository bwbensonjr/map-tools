"""Recolouring hand-coloured lines and blank regions (spec: recolour)."""

import json

import cv2
import numpy as np
import pytest

from conftest import ast, run
from synthetic_atlas import BOUNDARY_BGR, COLOURS, INSET_BGR

RULE = '[recolour]\nhue = [320, 15]\n'


def add_toml(atlas, text):
    toml = atlas.root / "atlas.toml"
    toml.write_text(toml.read_text() + "\n" + text + "\n")


def solve(atlas):
    code, out = run(atlas.root, "solve")
    assert code == 0, out


def render(atlas, name, *args):
    code, out = run(atlas.root, "render", "--scale", 0.5, "--out", name, *args)
    assert code == 0, out
    meta = json.loads((atlas.root / name).with_suffix(".json").read_text())
    return cv2.imread(str(atlas.root / name)), meta


def out_px(meta, X):
    u = (np.asarray(X, float) - meta["origin"]) * meta["scale"]
    return int(round(u[1])), int(round(u[0]))


def hsv(img):
    return cv2.cvtColor(img, cv2.COLOR_BGR2HSV).astype(int)


def pink(h):
    return (h >= 160) | (h <= 7)


def line_strip(atlas, meta, img):
    """Output pixels of a strip across the vertical boundary line, in plate 1's own area."""
    (x, y0), _ = atlas.boundaries[0]
    X = atlas.mosaic_of([[x, y0 + 330]])[0]
    r, c = out_px(meta, X)
    return img[r - 2:r + 3, c - 12:c + 13]


# ---- config


def test_recolour_config_defaults_and_wrap(small_atlas):
    add_toml(small_atlas, RULE)
    a = ast.Atlas(small_atlas.root)
    r = a.cfg["recolour"]
    assert r == {"hue": (320.0, 15.0), "min_saturation": 80.0, "min_value": 100.0, "soft": 60.0,
                 "to": "grey", "max_width": 0.0}
    hsv_px = np.uint8([[[175, 200, 200], [5, 200, 200], [90, 200, 200], [8, 200, 200]]])
    w = ast.recolour_weight(hsv_px, r, 1.0)[0]
    assert list(w > 0) == [True, True, False, False]   # 350 and 10 degrees in; 180 and 16 out


def test_recolour_off_by_default(small_atlas):
    assert ast.Atlas(small_atlas.root).cfg["recolour"] is None


def test_per_plate_recolour(small_atlas):
    add_toml(small_atlas, RULE + '[plate.3]\nrecolour = false\n[plate.4.recolour]\nhue = [100, 140]\nto = "paper"\n')
    a = ast.Atlas(small_atlas.root)
    assert a.recolour_rule(1)["hue"] == (320.0, 15.0)
    assert a.recolour_rule(3) is None
    assert a.recolour_rule(4)["hue"] == (100.0, 140.0) and a.recolour_rule(4)["to"] == "paper"
    assert a.recolour_rule(4)["min_saturation"] == 80.0  # defaults, not the atlas-wide table


def test_plate_only_rule(small_atlas):
    add_toml(small_atlas, '[plate.2]\nrecolour = { hue = [320, 15] }')
    a = ast.Atlas(small_atlas.root)
    assert a.recolour_rule(1) is None and a.recolour_rule(2)["hue"] == (320.0, 15.0)


@pytest.mark.parametrize("text, key", [
    ('[recolour]\nmin_saturation = 90', "recolour.hue"),
    ('[recolour]\nhue = [10, 400]', "recolour.hue"),
    ('[recolour]\nhue = [340, 15]\nto = "white"', "recolour.to"),
    ('[recolour]\nhue = [340, 15]\nmin_saturation = 300', "recolour.min_saturation"),
    ('[recolour]\nhue = [340, 15]\nmax_width = -1', "recolour.max_width"),
    ('[plate.2]\nrecolour = true', "plate.2.recolour"),
])
def test_bad_recolour(small_atlas, text, key):
    add_toml(small_atlas, text)
    code, out = run(small_atlas.root, "validate")
    assert code == 1 and key in out, out


def test_unknown_recolour_key_warned(small_atlas):
    add_toml(small_atlas, RULE + "colour = 3")
    code, out = run(small_atlas.root, "validate")
    assert "unknown config key recolour.colour" in out


# ---- paper tone


def test_paper_tone(small_atlas):
    a = ast.Atlas(small_atlas.root)
    assert all(abs(v - 255) <= 5 for v in a.paper(2))


def test_paper_tone_of_tinted_paper():
    rule = {"hue": (320.0, 15.0), "min_saturation": 80.0, "min_value": 100.0, "soft": 60.0,
            "to": "paper", "max_width": 0.0}
    paper = (190, 225, 240)   # cream
    img = np.full((20, 20, 3), paper, np.uint8)
    img[8:12] = BOUNDARY_BGR
    out = ast.recolour(img, rule, paper)
    assert np.abs(out.astype(int) - paper).max() <= 2


# ---- the colour change


def test_grey_and_paper_targets(boundary_atlas):
    solve(boundary_atlas)
    orig, meta = render(boundary_atlas, "orig.png")
    s0 = hsv(line_strip(boundary_atlas, meta, orig))
    assert (pink(s0[..., 0]) & (s0[..., 1] > 150)).sum() >= 10   # the line is there
    add_toml(boundary_atlas, RULE)
    grey, _ = render(boundary_atlas, "grey.png")
    g = hsv(line_strip(boundary_atlas, meta, grey))
    core = pink(s0[..., 0]) & (s0[..., 1] > 150)
    assert g[..., 1][core].max() <= 5                       # white paper: no saturation left
    assert np.abs(g[..., 2][core] - s0[..., 2][core]).max() <= 3   # lightness kept
    toml = boundary_atlas.root / "atlas.toml"
    toml.write_text(toml.read_text().replace(RULE, RULE + 'to = "paper"\n'))
    pap, _ = render(boundary_atlas, "paper.png")
    p = line_strip(boundary_atlas, meta, pap).astype(int)
    assert np.abs(p[core] - 255).max() <= 3                  # paper tone


def test_other_colours_untouched(boundary_atlas):
    solve(boundary_atlas)
    add_toml(boundary_atlas, RULE)
    orig, _ = render(boundary_atlas, "orig.png", "--no-recolour")
    rec, _ = render(boundary_atlas, "rec.png")
    h = hsv(orig)
    keep = ~pink(h[..., 0]) | (h[..., 1] < 20) | (h[..., 2] < 100)
    assert np.abs(orig.astype(int) - rec.astype(int))[keep].max() <= 1
    for bgr in COLOURS[1:]:   # yellow and green blocks still present
        assert (np.abs(rec.astype(int) - bgr).max(axis=-1) <= 12).sum() > 1000


def test_soft_edges_leave_no_halo(boundary_atlas):
    solve(boundary_atlas)
    add_toml(boundary_atlas, RULE)
    rec, meta = render(boundary_atlas, "rec.png")
    s = hsv(line_strip(boundary_atlas, meta, rec))
    fringe = pink(s[..., 0]) & (s[..., 2] >= 100)
    assert s[..., 1][fringe].max() <= 30   # paper saturation (0) plus the untouched tail of the ramp


def test_max_width_keeps_fills(boundary_atlas):
    solve(boundary_atlas)
    fill = np.array(COLOURS[0])
    add_toml(boundary_atlas, RULE)
    plain, meta = render(boundary_atlas, "plain.png")
    assert (np.abs(plain.astype(int) - fill).max(axis=-1) <= 12).sum() < 100   # pink fills greyed too
    toml = boundary_atlas.root / "atlas.toml"
    toml.write_text(toml.read_text().replace(RULE, RULE + "max_width = 12\n"))
    thin, _ = render(boundary_atlas, "thin.png")
    orig, _ = render(boundary_atlas, "orig.png", "--no-recolour")
    n_orig = (np.abs(orig.astype(int) - fill).max(axis=-1) <= 12).sum()
    n_thin = (np.abs(thin.astype(int) - fill).max(axis=-1) <= 12).sum()
    assert n_orig > 1000 and n_thin > 0.97 * n_orig                              # fills kept
    s = hsv(line_strip(boundary_atlas, meta, thin))
    s0 = hsv(line_strip(boundary_atlas, meta, orig))
    core = pink(s0[..., 0]) & (s0[..., 1] > 150)
    assert core.sum() >= 10 and s[..., 1][core].max() <= 5                       # line greyed


def test_labels_same_with_and_without_recolour(boundary_atlas):
    solve(boundary_atlas)
    add_toml(boundary_atlas, RULE + "min_saturation = 60\nsoft = 0")
    a = ast.Atlas(boundary_atlas.root)
    T, C = a.load_fit()
    S, size, _ = ast.mosaic_view(a, T, a.plates, 0.25)
    img1, lab1, _ = ast.composite(a, T, C, a.plates, S, size)
    b = ast.Atlas(boundary_atlas.root)
    b.recolour_enabled = False
    img2, lab2, _ = ast.composite(b, T, C, b.plates, S, size)
    assert np.array_equal(lab1, lab2) and not np.array_equal(img1, img2)


# ---- blank regions


def test_blank_paints_out_inset(boundary_atlas):
    solve(boundary_atlas)
    p, (x0, y0, x1, y1) = boundary_atlas.inset
    a = ast.Atlas(boundary_atlas.root)
    T, _ = a.load_fit()
    X = ast.apply(T[p], [(x0 + x1) / 2, (y0 + y1) / 2])[0]
    orig, meta = render(boundary_atlas, "orig.png")
    r, c = out_px(meta, X)
    assert np.abs(orig[r, c].astype(int) - INSET_BGR).max() <= 10
    add_toml(boundary_atlas, f"[plate.{p}]\nblank = [[{x0 - 5}, {y0 - 5}, {x1 + 5}, {y1 + 5}]]")
    blank, _ = render(boundary_atlas, "blank.png")
    patch = blank[r - 20:r + 20, c - 30:c + 30].astype(int)
    assert np.abs(patch - 255).max() <= 3
    again, _ = render(boundary_atlas, "again.png", "--no-recolour")
    assert np.abs(again[r, c].astype(int) - INSET_BGR).max() <= 10


# ---- original colours on request, no derived files


def test_no_recolour_matches_plain(boundary_atlas):
    solve(boundary_atlas)
    plain, _ = render(boundary_atlas, "plain.png")
    p, box = boundary_atlas.inset
    add_toml(boundary_atlas, RULE + f"max_width = 10\n[plate.{p}]\nblank = [{list(box)}]")
    off, _ = render(boundary_atlas, "off.png", "--no-recolour")
    assert np.array_equal(plain, off)


def test_display_commands_take_no_recolour(boundary_atlas):
    solve(boundary_atlas)
    add_toml(boundary_atlas, RULE)
    (x, y0), _ = boundary_atlas.boundaries[0]
    X = boundary_atlas.mosaic_of([[x, y0 + 330]])[0]
    xy = (round(X[0]), round(X[1]))
    shown = {}
    for flag in ((), ("--no-recolour",)):
        for cmd in (("panels", *xy, 1, "--half", 40), ("scan-panels", 1, *xy, "--half", 40),
                    ("seam-composite", *xy, "--half", 60)):
            code, out = run(boundary_atlas.root, *cmd, *flag)
            assert code == 0, out
            shown[cmd[0], bool(flag)] = cv2.imread(out.strip().splitlines()[-1])
    def line_pink(img):
        # The boundary's pink, not the red plate tag (bottom right) or seam lines.
        img = img[:img.shape[0] // 2]
        h = hsv(img)
        return (pink(h[..., 0]) & (h[..., 1] > 150) & (img[..., 0] > 60)).sum()
    for cmd in ("panels", "scan-panels", "seam-composite"):
        assert line_pink(shown[cmd, True]) > 10, cmd
        assert line_pink(shown[cmd, False]) == 0, cmd


def test_scans_unchanged(boundary_atlas):
    solve(boundary_atlas)
    scans = sorted((boundary_atlas.root / "scans").iterdir())
    before = {f.name: f.read_bytes() for f in scans}
    add_toml(boundary_atlas, RULE)
    render(boundary_atlas, "rec.png")
    assert {f.name: f.read_bytes() for f in sorted((boundary_atlas.root / "scans").iterdir())} == before
