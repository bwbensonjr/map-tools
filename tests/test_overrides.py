"""Polygon regions, content polygons, clip, per-plate content settings, nominal scale (spec: atlas-config)."""

import cv2
import numpy as np
import pytest

import synthetic_atlas
from conftest import ast, run


def add_toml(atlas, text):
    toml = atlas.root / "atlas.toml"
    toml.write_text(toml.read_text() + "\n" + text + "\n")


def solved(atlas):
    code, out = run(atlas.root, "solve")
    assert code == 0, out
    a = ast.Atlas(atlas.root)
    T, _ = a.load_fit()
    return a, T


def label_at(a, T, X):
    plates = [p for p in a.plates if p in T]
    S = np.array([[1.0, 0, -X[0]], [0, 1.0, -X[1]]])
    lab = ast.output_labels(a, T, plates, S, (1, 1))
    return plates[lab[0, 0] - 1] if lab[0, 0] else None


# ---- regions


def test_rectangle_regions_unchanged(small_atlas):
    rects = [[200, 200, 400, 400], [613, 177, 845, 390]]
    add_toml(small_atlas, f"[plate.1]\nadd_content = {rects[:1]}\nremove_content = {rects[1:]}")
    m = ast.Atlas(small_atlas.root).content_mask(1)
    # The same mask drawn the way rectangles were drawn before polygons existed.
    base = ast.Atlas(small_atlas.root)
    base.cfg["plate"] = {}
    ref = base.content_mask(1)
    s = ast.CONTENT_SCALE
    for value, (x0, y0, x1, y1) in ((255, rects[0]), (0, rects[1])):
        cv2.rectangle(ref, (int(x0 * s), int(y0 * s)), (int(x1 * s), int(y1 * s)), value, -1)
    assert np.array_equal(m, ref)


def test_polygon_region(small_atlas):
    poly = [[300, 300], [700, 300], [900, 700], [500, 700]]
    add_toml(small_atlas, f'[plate.1]\nremove_content = [{poly}]')
    m = ast.Atlas(small_atlas.root).content_mask(1)
    s = ast.CONTENT_SCALE
    assert m[int(500 * s), int(600 * s)] == 0          # inside the parallelogram
    assert m[int(650 * s), int(700 * s)] == 0
    inside_frame_outside_poly = (int(400 * s), int(1000 * s))
    full = ast.Atlas(small_atlas.root)
    full.cfg["plate"] = {}
    assert m[inside_frame_outside_poly] == full.content_mask(1)[inside_frame_outside_poly]


@pytest.mark.parametrize("value", ["[[1, 2, 3]]", "[[[1, 2], [3, 4]]]", "[[[1, 2], [3, 4], 5]]", "[1, 2, 3, 4]"])
def test_malformed_region(small_atlas, value):
    add_toml(small_atlas, f"[plate.3]\nadd_content = {value}")
    code, out = run(small_atlas.root, "validate")
    assert code == 1 and "plate.3.add_content" in out, out


def test_content_polygon_replaces_rule(small_atlas):
    poly = [[200, 250], [900, 250], [700, 800], [250, 700]]
    add_toml(small_atlas, f"[plate.2]\ncontent = {poly}")
    a = ast.Atlas(small_atlas.root)
    s = ast.CONTENT_SCALE
    m = a.content_mask(2)
    ref = a.region_mask(2, [ast.region(poly, "x")], s)
    assert np.array_equal(m, ref)


def test_per_plate_rule(small_atlas):
    add_toml(small_atlas, '[plate.2]\nrule = "frame"')
    a = ast.Atlas(small_atlas.root)
    s = ast.CONTENT_SCALE
    m2 = a.content_mask(2)
    inner = a.frame_interior(2, s, 15)
    assert np.array_equal(m2, inner)
    b = ast.Atlas(small_atlas.root)
    b.cfg["plate"] = {}
    assert np.array_equal(a.content_mask(3), b.content_mask(3))
    assert not np.array_equal(m2, b.content_mask(2))


def test_per_plate_threshold(small_atlas):
    add_toml(small_atlas, "[plate.2]\nmin_saturation = 250\n[plate.3]\nmin_value = 120")
    a = ast.Atlas(small_atlas.root)
    b = ast.Atlas(small_atlas.root)
    b.cfg["plate"] = {}
    assert a.content_mask(2).sum() < b.content_mask(2).sum()  # almost nothing is that saturated
    assert np.array_equal(a.content_mask(1), b.content_mask(1))
    assert a.content_settings(3)["min_value"] == 120 and a.content_settings(1)["min_value"] == 120
    assert a.content_settings(2)["min_saturation"] == 250 and a.content_settings(1)["min_saturation"] == 70


# ---- clip


def test_clip_limits_plate(small_atlas):
    a, T = solved(small_atlas)
    # A point in plate 1's own area, far from any other plate's frame.
    X = small_atlas.mosaic_of([synthetic_atlas.PAD + 150, synthetic_atlas.PAD + 150])[0]
    assert label_at(a, T, X) == 1
    fx0, fy0, fx1, fy1 = small_atlas.frames[1]
    clip = [[fx0 + 400, fy0 + 400], [fx1, fy0 + 400], [fx1, fy1], [fx0 + 400, fy1]]
    add_toml(small_atlas, f"[plate.1]\nclip = {clip}")
    a = ast.Atlas(small_atlas.root)
    assert label_at(a, T, X) is None        # no other plate covers it: nothing shown
    code, out = run(small_atlas.root, "render", "--scale", 0.25, "--out", "clip.png")
    assert code == 0, out
    img = cv2.imread(str(small_atlas.root / "clip.png"))
    import json
    meta = json.loads((small_atlas.root / "clip.json").read_text())
    u = (np.array(X) - meta["origin"]) * meta["scale"]
    patch = img[int(u[1]) - 3:int(u[1]) + 3, int(u[0]) - 3:int(u[0]) + 3]
    assert (patch == 255).all()                # background, not plate 1


# ---- nominal scale


def test_nominal_scale_flag(tmp_path):
    atlas = synthetic_atlas.build_atlas(tmp_path, cols=2, rows=1, anchor=1, scales=[1.0, 1 / 1.5], seed=3)
    code, out = run(atlas.root, "solve")
    assert code == 0, out
    line = next(ln for ln in out.splitlines() if ln.strip().startswith("plate   2"))
    assert "check scale" in line and "scale 1.5" in line
    add_toml(atlas, "[plate.2]\nnominal_scale = 1.5")
    code, out = run(atlas.root, "solve")
    line = next(ln for ln in out.splitlines() if ln.strip().startswith("plate   2"))
    assert "check" not in line and "nominal 1.5" in line


def test_nominal_scale_must_be_positive(small_atlas):
    add_toml(small_atlas, "[plate.2]\nnominal_scale = 0")
    code, out = run(small_atlas.root, "validate")
    assert code == 1 and "plate.2.nominal_scale" in out


# ---- correction radius default


def test_default_radius_and_note(small_atlas):
    toml = small_atlas.root / "atlas.toml"
    toml.write_text(toml.read_text().replace("correction_radius = 150\n", ""))
    a = ast.Atlas(small_atlas.root)
    assert a.cfg["fit"]["correction_radius"] == 300
    code, out = run(small_atlas.root, "validate")
    assert code == 0 and "note: fit.correction_radius is not set" in out


def test_no_note_when_radius_set(small_atlas):
    code, out = run(small_atlas.root, "validate")
    assert "note:" not in out
