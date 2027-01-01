"""Plate geometry cache and limited full-resolution reads (spec: compositing)."""

import os
import time

import numpy as np

from conftest import ast, run


def decodes(monkeypatch):
    """Count full-resolution scan decodes per plate."""
    calls = []
    real = ast.cv2.imread

    def imread(path, *args):
        if "/scans/" in str(path):
            calls.append(path)
        return real(path, *args)
    monkeypatch.setattr(ast.cv2, "imread", imread)
    return calls


def test_second_atlas_reads_geometry_without_decoding(small_atlas, monkeypatch):
    a = ast.Atlas(small_atlas.root)
    boxes = {p: a.frame_box(p) for p in a.plates}
    masks = {p: a.content_mask(p) for p in a.plates}
    calls = decodes(monkeypatch)
    b = ast.Atlas(small_atlas.root)
    assert {p: b.frame_box(p) for p in b.plates} == boxes
    assert all(np.array_equal(b.content_mask(p), masks[p]) for p in b.plates)
    assert b.page_rect(2) == a.page_rect(2) and b.paper(2) == a.paper(2)
    assert calls == []


def test_cached_geometry_matches_fresh(small_atlas):
    a = ast.Atlas(small_atlas.root)
    first = [a.frame_box(p) for p in a.plates]
    b = ast.Atlas(small_atlas.root)
    assert [b.frame_box(p) for p in b.plates] == first
    for p, (x0, y0, x1, y1) in zip(a.plates, first):
        fx0, fy0, fx1, fy1 = small_atlas.frames[p]
        assert max(abs(x0 - fx0), abs(y0 - fy0), abs(x1 - fx1), abs(y1 - fy1)) <= 8


def test_override_change_rebuilds_only_that_mask(small_atlas, monkeypatch):
    a = ast.Atlas(small_atlas.root)
    before = {p: a.content_mask(p) for p in a.plates}
    toml = small_atlas.root / "atlas.toml"
    toml.write_text(toml.read_text() + "\n[plate.2]\nremove_content = [[100, 100, 900, 900]]\n")
    built = []
    real = ast.fill_holes
    monkeypatch.setattr(ast, "fill_holes", lambda m: built.append(1) or real(m))
    b = ast.Atlas(small_atlas.root)
    after = {p: b.content_mask(p) for p in b.plates}
    assert len(built) == 1
    assert not np.array_equal(after[2], before[2])
    assert all(np.array_equal(after[p], before[p]) for p in (1, 3, 4))
    files = list((small_atlas.root / ".cache" / "plates" / "2").glob("content-*"))
    assert len(files) == 1  # the old mask was replaced


def test_touched_scan_rebuilds(small_atlas, monkeypatch):
    a = ast.Atlas(small_atlas.root)
    a.frame_box(3)
    a.frame_box(2)
    scan = a.scan_path(3)
    st = scan.stat()
    os.utime(scan, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
    calls = decodes(monkeypatch)
    b = ast.Atlas(small_atlas.root)
    b.frame_box(3)
    b.frame_box(2)
    assert [os.path.basename(c) for c in calls] == ["plate-3.png"]


def test_seam_composite_decodes_only_plates_in_view(small_atlas):
    code, out = run(small_atlas.root, "solve")
    assert code == 0, out
    a = ast.Atlas(small_atlas.root)
    T, C = a.load_fit()
    for p in a.plates:
        a.content_mask(p)  # warm the cache
    # A window deep inside plate 1's own area, away from the other plates.
    X = small_atlas.mosaic_of([200, 200])[0]
    b = ast.Atlas(small_atlas.root)
    S, n = ast.window(X[0], X[1], 60, 1.0)
    ast.composite(b, T, C, b.plates, S, (n, n))
    assert b.decoded == [1]


def test_seam_composite_faster_with_cache(noisy_atlas):
    code, out = run(noisy_atlas.root, "solve")
    assert code == 0, out
    X = noisy_atlas.mosaic_of([900, 500])[0]
    args = ("seam-composite", round(X[0]), round(X[1]), "--half", 150)
    t0 = time.perf_counter()
    run(noisy_atlas.root, *args)
    cold = time.perf_counter() - t0
    t0 = time.perf_counter()
    run(noisy_atlas.root, *args)
    warm = time.perf_counter() - t0
    assert warm < cold


def test_init_writes_gitignore_once(tmp_path):
    dest = tmp_path / "p"
    code, out = run(None, "init", dest)
    assert code == 0
    assert (dest / ".gitignore").read_text() == "debug/\n.cache/\n"
    (dest / ".gitignore").write_text("mine\n")
    run(None, "init", dest)
    assert (dest / ".gitignore").read_text() == "mine\n"
