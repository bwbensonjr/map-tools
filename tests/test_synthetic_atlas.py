"""The synthetic atlas fixture writes a usable project with sound ground truth."""

import time

import cv2
import numpy as np

import synthetic_atlas


def test_four_plate_atlas_files_and_truth(tmp_path):
    a = synthetic_atlas.small_atlas(tmp_path)
    assert (tmp_path / "atlas.toml").exists()
    assert (tmp_path / "control_points.csv").exists()
    for p in a.plates:
        img = cv2.imread(str(tmp_path / "scans" / f"plate-{p}.png"))
        assert img is not None
        assert img.shape[1::-1] == a.page_size[p]
    assert len(a.truth_rows) >= 20
    for name, p, x, y in a.truth_rows:
        x0, y0, x1, y1 = a.frames[p]
        assert x0 < x < x1 and y0 < y < y1, (name, p, x, y)
        # The hydrant symbol is really drawn there: blue pixels at the point.
        img = cv2.imread(str(tmp_path / "scans" / f"plate-{p}.png"))
        b, g, r = img[int(round(y)), int(round(x))]
        assert b > 150 and r < 80, (name, p)
    # Every feature appears on at least two plates.
    names = {}
    for name, p, _, _ in a.truth_rows:
        names.setdefault(name, set()).add(p)
    assert all(len(v) >= 2 for v in names.values())
    # Round trip world -> page -> world.
    X = np.array([[500.0, 400.0]])
    for p in a.plates:
        assert np.allclose(a.world_of(p, a.page_of(p, X)), X, atol=1e-6)


def test_fixtures_build_quickly(tmp_path):
    for builder in (synthetic_atlas.small_atlas, synthetic_atlas.noisy_atlas):
        t = time.perf_counter()
        a = builder(tmp_path / builder.__name__)
        assert time.perf_counter() - t < 10
        assert len(a.plates) == (4 if builder is synthetic_atlas.small_atlas else 6)


def test_noisy_atlas_noise_and_misread(noisy_atlas):
    a = noisy_atlas
    truth = {(n, p): (x, y) for n, p, x, y in a.truth_rows}
    errs = {(n, p): np.hypot(x - truth[n, p][0], y - truth[n, p][1]) for n, p, x, y in a.rows}
    bad = errs.pop(a.misread)
    assert abs(bad - 60) < 2.5
    assert all(0.99 <= e <= 2.01 for e in errs.values())
