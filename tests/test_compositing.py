"""Frame and book-edge detection, seam selection and rendering (spec: compositing)."""

import json

import cv2
import numpy as np

import synthetic_atlas
from conftest import ast, run
from synthetic_atlas import BAND, BAND_BGR, HYDRANT_BGR, PAD


def solved(atlas):
    code, out = run(atlas.root, "solve")
    assert code == 0, out
    a = ast.Atlas(atlas.root)
    T, C = a.load_fit()
    return a, T, C


def label_at(a, T, X):
    """Plate that supplies mosaic-frame point X."""
    plates = [p for p in a.plates if p in T]
    S = np.array([[1.0, 0, -X[0]], [0, 1.0, -X[1]]])
    lab = ast.output_labels(a, T, plates, S, (1, 1))
    return plates[lab[0, 0] - 1] if lab[0, 0] else None


# ---- 5.1 frame and book edges


def test_frame_detected_on_synthetic_plates(small_atlas, noisy_atlas):
    for atlas in (small_atlas, noisy_atlas):
        a = ast.Atlas(atlas.root)
        for p in atlas.plates:
            got = np.array(a.frame_box(p))
            assert np.abs(got - np.array(atlas.frames[p])).max() <= 10, (p, got, atlas.frames[p])
            W, H = atlas.page_size[p]
            x0, y0, x1, y1 = got
            assert BAND < x0 and BAND < y0 and x1 < W - BAND and y1 < H - BAND
            ex0, ey0, ex1, ey1 = a.book_edges(p)
            assert abs(ex0 - BAND) <= 4 and abs(ey0 - BAND) <= 4
            assert abs(ex1 - (W - BAND)) <= 4 and abs(ey1 - (H - BAND)) <= 4


def test_book_edge_far_outside_frame_not_taken(tmp_path):
    # A brown book edge 180 px below the printed frame, darker than the ink.
    W, H = 2000, 2000
    img = np.full((H, W, 3), 250, np.uint8)
    cv2.rectangle(img, (150, 120), (1850, 1750), (0, 0, 0), 8)
    img[1930:] = (30, 60, 110)
    img[:, 1940:] = (30, 60, 110)
    (tmp_path / "scans").mkdir()
    cv2.imwrite(str(tmp_path / "scans" / "p1.png"), img)
    (tmp_path / "atlas.toml").write_text('plates = "1"\nanchor = 1\n[scans]\npattern = "p{n}.png"\n')
    a = ast.Atlas(tmp_path)
    x0, y0, x1, y1 = a.frame_box(1)
    assert abs(y1 - 1750) <= 8 and abs(x1 - 1850) <= 8
    assert abs(a.book_edges(1)[3] - 1930) <= 4
    assert a.page_rect(1)[3] <= 1930 - 30


def test_manual_frame_skips_detection(small_atlas):
    toml = small_atlas.root / "atlas.toml"
    toml.write_text(toml.read_text() + "\n[plate.2]\nframe = [200, 210, 900, 800]\n")
    assert ast.Atlas(small_atlas.root).frame_box(2) == (200, 210, 900, 800)


# ---- 5.2 content masks and seam selection


def test_title_gives_way_to_neighbour(small_atlas):
    a, T, _ = solved(small_atlas)
    tx0, ty0, tx1, ty1 = small_atlas.titles[3]
    world = small_atlas.world_of(3, [(tx0 + tx1) / 2, (ty0 + ty1) / 2])[0]
    owner = small_atlas.owner(world)
    assert owner in (1, 2)
    X = small_atlas.mosaic_of(world)[0]
    # The title lies inside plate 3's page mask, so only seam selection keeps it out.
    px0, py0, px1, py1 = a.page_rect(3)
    assert px0 < (tx0 + tx1) / 2 < px1 and py0 < (ty0 + ty1) / 2 < py1
    assert label_at(a, T, X) == owner


def test_enclosed_park_supplied_by_own_plate(small_atlas):
    a, T, _ = solved(small_atlas)
    plate, (x0, y0, x1, y1) = small_atlas.parks["enclosed"]
    world = ((x0 + x1) / 2, (y0 + y1) / 2)
    u = small_atlas.page_of(plate, world)[0] * ast.CONTENT_SCALE
    assert a.content_mask(plate)[int(u[1]), int(u[0])] == 255  # hole filled
    assert label_at(a, T, small_atlas.mosaic_of(world)[0]) == plate


def test_edge_park_needs_add_content(small_atlas):
    plate, rect = small_atlas.parks["edge"]
    world = (PAD + 880, PAD + 45)  # near the seam with plate 2
    a, T, _ = solved(small_atlas)
    X = small_atlas.mosaic_of(world)[0]
    assert label_at(a, T, X) == 2  # without the override the neighbour's blank wins
    r = [round(v) for v in small_atlas.page_rect_of(plate, rect)]
    toml = small_atlas.root / "atlas.toml"
    toml.write_text(toml.read_text() + f"\n[plate.{plate}]\nadd_content = [{r}]\n")
    a = ast.Atlas(small_atlas.root)
    assert label_at(a, T, X) == plate


def test_frame_rule_and_remove_content(small_atlas):
    toml = small_atlas.root / "atlas.toml"
    toml.write_text(toml.read_text().replace('rule = "colour"', 'rule = "frame"')
                    + "\n[plate.1]\nremove_content = [[200, 200, 400, 400]]\n")
    a = ast.Atlas(small_atlas.root)
    m = a.content_mask(1)
    s = ast.CONTENT_SCALE
    x0, y0, x1, y1 = small_atlas.frames[1]
    assert m[int((y0 + 600) * s), int((x0 + 600) * s)] == 255  # blank paper inside the frame counts
    assert m[int(300 * s), int(300 * s)] == 0  # removed
    assert m[int((y0 - 40) * s), int((x0 + 300) * s)] == 0  # outside the frame


# ---- 5.3 render


def render(atlas, *args):
    code, out = run(atlas.root, "render", *args)
    assert code == 0, out
    return out


def meta(path):
    return json.loads(path.with_suffix(".json").read_text())


def test_half_scale_dimensions(small_atlas):
    solved(small_atlas)
    render(small_atlas, "--scale", "1", "--out", "full.png")
    render(small_atlas, "--scale", "0.5", "--out", "half.jpg")
    full = cv2.imread(str(small_atlas.root / "full.png"))
    half = cv2.imread(str(small_atlas.root / "half.jpg"))
    assert abs(half.shape[0] - full.shape[0] / 2) <= 1 and abs(half.shape[1] - full.shape[1] / 2) <= 1


def test_render_places_features_and_hides_book_edges(small_atlas):
    solved(small_atlas)
    out = render(small_atlas, "--scale", "1", "--out", "full.png")
    path = small_atlas.root / "full.png"
    assert str(path) in out
    img = cv2.imread(str(path))
    m = meta(path)
    assert m["size"] == [img.shape[1], img.shape[0]]
    # No book-edge colour anywhere.
    near = np.all(np.abs(img.astype(int) - np.array(BAND_BGR)) <= 12, axis=-1).astype(np.uint8)
    near = cv2.morphologyEx(near, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    assert near.sum() == 0
    # Hydrant symbols land where the ground truth puts them.
    blue = np.all(np.abs(img.astype(int) - np.array(HYDRANT_BGR)) <= 60, axis=-1).astype(np.uint8)
    n, _, stats, cents = cv2.connectedComponentsWithStats(blue)
    cents = cents[1:][stats[1:, cv2.CC_STAT_AREA] > 30]
    names = {name for name, _, _, _ in small_atlas.truth_rows}
    for name in names:
        want = m["scale"] * (small_atlas.mosaic_of(small_atlas.features[name])[0] - np.array(m["origin"]))
        dist = np.linalg.norm(cents - want, axis=1).min()
        assert dist <= 2, (name, dist)


def test_subset_extent(small_atlas):
    a, T, _ = solved(small_atlas)
    render(small_atlas, "--scale", "0.5", "--plates", "1,2", "--out", "top.jpg")
    m = meta(small_atlas.root / "top.jpg")
    assert m["plates"] == [1, 2]
    corners = np.vstack([ast.apply(T[p], [[x0, y0], [x1, y0], [x0, y1], [x1, y1]])
                         for p in (1, 2) for x0, y0, x1, y1 in [a.frame_box(p)]])
    mn, mx = corners.min(axis=0) - 50, corners.max(axis=0) + 50
    assert np.allclose(m["origin"], mn)
    assert abs(m["size"][0] - (mx[0] - mn[0]) * 0.5) <= 1 and abs(m["size"][1] - (mx[1] - mn[1]) * 0.5) <= 1
    full = render(small_atlas, "--scale", "0.5", "--out", "all.jpg")
    assert meta(small_atlas.root / "all.jpg")["size"][1] > m["size"][1] * 1.4, full


def test_render_without_corrections_differs_near_features(noisy_atlas):
    solved(noisy_atlas)
    render(noisy_atlas, "--scale", "0.5", "--out", "with.png")
    render(noisy_atlas, "--scale", "0.5", "--out", "without.png", "--no-corrections")
    w = cv2.imread(str(noisy_atlas.root / "with.png")).astype(int)
    wo = cv2.imread(str(noisy_atlas.root / "without.png")).astype(int)
    assert w.shape == wo.shape
    diff = np.abs(w - wo).max(axis=-1) > 60
    assert diff.any()
    m = meta(noisy_atlas.root / "with.png")
    assert m["corrections"] is True and meta(noisy_atlas.root / "without.png")["corrections"] is False
    # Changes sit within a few correction radii of some feature.
    a = ast.Atlas(noisy_atlas.root)
    T, C = a.load_fit()
    P = np.vstack([np.array(c["pts"]) for c in C.values()])
    sigma = a.cfg["fit"]["correction_radius"]
    vy, vx = np.nonzero(diff)
    X = np.stack([vx, vy], -1) / m["scale"] + np.array(m["origin"])
    d = np.min(np.linalg.norm(X[::7, None, :] - P[None], axis=-1), axis=1)
    assert np.quantile(d, 0.99) < 3 * sigma


def test_render_labels(small_atlas):
    solved(small_atlas)
    render(small_atlas, "--scale", "0.25", "--labels", "--out", "labelled.png")
    img = cv2.imread(str(small_atlas.root / "labelled.png")).astype(int)
    assert (np.all(np.abs(img - [0, 0, 255]) <= 30, axis=-1)).sum() > 200


def test_missing_scan_stops_render(small_atlas):
    solved(small_atlas)
    (small_atlas.root / "scans" / "plate-3.png").unlink()
    code, out = run(small_atlas.root, "render")
    assert code == 1 and "plate 3: scan not found" in out and "plate-3.png" in out


def test_render_preview_is_quick(noisy_atlas):
    import time
    solved(noisy_atlas)
    t = time.perf_counter()
    render(noisy_atlas, "--scale", "0.1")
    assert time.perf_counter() - t < 5
    assert (noisy_atlas.root / "mosaic.jpg").exists()


def test_synthetic_atlas_module_constants():
    assert synthetic_atlas.BAND_BGR == BAND_BGR
