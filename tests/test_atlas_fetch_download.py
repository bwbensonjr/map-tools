"""Downloading plates into the project (spec: atlas-fetch/download)."""

import os

import pytest
from PIL import Image, ImageChops, ImageStat

from conftest import af, ast, run, run_fetch


@pytest.fixture
def listed(iiif_server, tmp_path):
    """A project whose pages.csv lists the fixture atlas (Cover, Index, Plate 1-4)."""
    project = tmp_path / "atlas"
    code, out = run_fetch(project, "list", iiif_server.url("/manifest-v3.json"))
    assert code == 0, out
    return project


def names(project):
    return sorted(p.name for p in (project / "scans").iterdir())


def image_size(path):
    with Image.open(path) as img:
        return img.size


# ---- 3.1 selection and names


def test_plate_range_and_index(listed):
    code, out = run_fetch(listed, "fetch", "--plates", "1-2")
    assert code == 0, out
    assert names(listed) == ["index.jpg", "plate-1.jpg", "plate-2.jpg"]


def test_selected_plates_not_in_list(listed):
    code, out = run_fetch(listed, "fetch", "--plates", "3-6")
    assert code == 0, out
    assert names(listed) == ["index.jpg", "plate-3.jpg", "plate-4.jpg"]
    assert "not in pages.csv: plate(s) 5-6" in out


def test_all_includes_unnumbered_pages(listed):
    code, out = run_fetch(listed, "fetch", "--all")
    assert code == 0, out
    assert names(listed) == ["index.jpg", "page-1.jpg", "plate-1.jpg", "plate-2.jpg", "plate-3.jpg", "plate-4.jpg"]


def test_scans_dir_option(listed):
    code, out = run_fetch(listed, "fetch", "--plates", "1", "--scans", "images")
    assert code == 0, out
    assert sorted(p.name for p in (listed / "images").iterdir()) == ["index.jpg", "plate-1.jpg"]


# ---- 3.2 full size, resume, safe writes


def test_full_size_saved_unchanged(listed, iiif_server):
    code, out = run_fetch(listed, "fetch", "--plates", "1")
    assert code == 0, out
    saved = listed / "scans" / "plate-1.jpg"
    assert image_size(saved) == (300, 200)
    assert saved.read_bytes() == iiif_server.images["p1"].full_bytes
    assert "(full image)" in out


def test_rerun_downloads_only_missing(listed, iiif_server):
    run_fetch(listed, "fetch", "--plates", "1-2")
    scans = listed / "scans"
    before = {n: os.stat(scans / n).st_mtime_ns for n in names(listed)}
    (scans / "plate-3.jpg.part").write_bytes(b"partial")      # left by an interrupted run
    iiif_server.log.clear()
    code, out = run_fetch(listed, "fetch")
    assert code == 0, out
    assert "2 downloaded, 3 skipped" in out
    for n, mtime in before.items():
        assert os.stat(scans / n).st_mtime_ns == mtime
    assert names(listed) == ["index.jpg", "plate-1.jpg", "plate-2.jpg", "plate-3.jpg", "plate-4.jpg"]
    assert not any("/iiif/p1/" in p for p in iiif_server.paths())


def test_truncated_final_file_fetched_again(listed, iiif_server):
    run_fetch(listed, "fetch", "--plates", "3")
    saved = listed / "scans" / "plate-3.jpg"
    saved.write_bytes(saved.read_bytes()[:1500])
    code, out = run_fetch(listed, "fetch", "--plates", "3")
    assert code == 0, out
    assert "plate-3.jpg is incomplete" in out
    assert saved.read_bytes() == iiif_server.images["p3"].full_bytes


def test_wrong_size_final_file_fetched_again(listed, iiif_server):
    (listed / "scans").mkdir()
    Image.new("RGB", (30, 20)).save(listed / "scans" / "plate-2.jpg")
    code, out = run_fetch(listed, "fetch", "--plates", "2")
    assert code == 0, out
    assert "incomplete (30x20, expected 300x200)" in out
    assert image_size(listed / "scans" / "plate-2.jpg") == (300, 200)


# ---- 3.3 region and tile fallback


def mean_abs_error(path, original):
    with Image.open(path) as img:
        diff = ImageChops.difference(img.convert("RGB"), original.convert("RGB"))
    return sum(ImageStat.Stat(diff).mean) / 3


def region_requests(srv, id):
    return [p for p in srv.paths() if p.startswith(f"/iiif/{id}/") and not p.startswith(f"/iiif/{id}/full/")
            and not p.endswith("info.json")]


@pytest.mark.parametrize("version", [2, 3])
def test_declared_cap_uses_regions_of_that_size(iiif_server, tmp_path, version):
    big = iiif_server.add("big", "Plate 5", width=1000, height=700, version=version, max_width=300, tile=256)
    project = tmp_path / "capped"
    run_fetch(project, "list", iiif_server.url("/manifest-v3.json"))
    code, out = run_fetch(project, "fetch", "--plates", "5")
    assert code == 0, out
    saved = project / "scans" / "plate-5.jpg"
    assert image_size(saved) == (1000, 700)
    assert mean_abs_error(saved, big.image) < 6   # two JPEG encodes; a misplaced piece gives tens
    assert "caps image size" in out and "(regions)" in out
    assert len(region_requests(iiif_server, "big")) == 4 * 3    # 300 px squares, not 256 px tiles
    assert not any(p.startswith("/iiif/big/full/") for p in iiif_server.paths())


def test_undeclared_cap_uses_regions_of_returned_size(listed, iiif_server):
    iiif_server.quiet_cap = 150            # like Harvard's 5000 px: full request answered at 150x100
    code, out = run_fetch(listed, "fetch", "--plates", "2")
    assert code == 0, out
    saved = listed / "scans" / "plate-2.jpg"
    assert image_size(saved) == (300, 200)
    assert "came back 150x100" in out and "using 4 regions of up to 150x150" in out
    assert len(region_requests(iiif_server, "p2")) == 4
    assert mean_abs_error(saved, iiif_server.images["p2"].image) < 6


def test_failed_regions_fall_back_to_tiles(iiif_server, tmp_path):
    t = iiif_server.add("odd", "Plate 5", width=300, height=200, tile=100)
    iiif_server.quiet_cap = 150
    iiif_server.queue["/iiif/odd/0,0,150,150/150,/0/default.jpg"] = [(403, {}, b"")]
    project = tmp_path / "p"
    run_fetch(project, "list", iiif_server.url("/manifest-v3.json"))
    code, out = run_fetch(project, "fetch", "--plates", "5")
    assert code == 0, out
    assert "regions failed" in out and "using 6 tiles of 100x100" in out and "(tiles)" in out
    assert mean_abs_error(project / "scans" / "plate-5.jpg", t.image) < 6


@pytest.mark.parametrize("fault, how", [("reduced", "regions"), ("truncated", "tiles")])
def test_bad_full_image_falls_back(listed, iiif_server, fault, how):
    getattr(iiif_server, fault).add("p4")
    code, out = run_fetch(listed, "fetch", "--plates", "4")
    assert code == 0, out
    saved = listed / "scans" / "plate-4.jpg"
    assert image_size(saved) == (300, 200)
    assert f"({how})" in out
    assert mean_abs_error(saved, iiif_server.images["p4"].image) < 6


# ---- max size


def test_max_size_downloads_smaller_image(listed, iiif_server):
    code, out = run_fetch(listed, "fetch", "--plates", "1", "--max-size", "150")
    assert code == 0, out
    assert image_size(listed / "scans" / "plate-1.jpg") == (150, 100)
    assert image_size(listed / "scans" / "index.jpg") == (150, 100)
    assert "/iiif/p1/full/!150,150/0/default.jpg" in iiif_server.paths()
    code, out = run_fetch(listed, "fetch", "--plates", "1", "--max-size", "150")
    assert "0 downloaded, 2 skipped" in out
    code, out = run_fetch(listed, "fetch", "--plates", "1")        # full size wanted now
    assert "plate-1.jpg is incomplete (150x100, expected 300x200)" in out
    assert image_size(listed / "scans" / "plate-1.jpg") == (300, 200)


def test_max_size_fixes_server_rounding(listed, iiif_server):
    iiif_server.offby = 1                  # Harvard answers !2000,2000 with 2001 px
    code, out = run_fetch(listed, "fetch", "--plates", "1", "--max-size", "150")
    assert code == 0, out
    assert image_size(listed / "scans" / "plate-1.jpg") == (150, 100)
    assert "(full image, resized)" in out


def test_max_size_above_server_cap(listed, iiif_server):
    iiif_server.quiet_cap = 100
    code, out = run_fetch(listed, "fetch", "--plates", "3", "--max-size", "250")
    assert code == 0, out
    saved = listed / "scans" / "plate-3.jpg"
    assert image_size(saved) == (250, 167)
    assert "(regions, resized)" in out


def test_max_size_larger_than_image_keeps_full_size(listed, iiif_server):
    code, out = run_fetch(listed, "fetch", "--plates", "1", "--max-size", "5000")
    assert code == 0, out
    assert (listed / "scans" / "plate-1.jpg").read_bytes() == iiif_server.images["p1"].full_bytes


# ---- 3.4 polite and robust requests


def test_default_delay_after_every_request(listed, iiif_server, sleeps):
    iiif_server.log.clear()
    code, out = run_fetch(listed, "fetch", "--plates", "1", "--delay", "1")
    assert code == 0, out
    assert sleeps == [1.0] * len(iiif_server.log) and len(sleeps) == 4   # 2 info.json + 2 images
    assert af.build_parser().parse_args(["fetch"]).delay == 1.0


def test_429_retried_after_retry_after(listed, iiif_server, sleeps):
    iiif_server.queue["/iiif/p1/info.json"] = [(429, {"Retry-After": "30"}, b"")]
    code, out = run_fetch(listed, "fetch", "--plates", "1")
    assert code == 0, out
    assert 30 in sleeps
    assert iiif_server.paths().count("/iiif/p1/info.json") == 2


def test_5xx_retried_with_backoff(listed, iiif_server, sleeps):
    iiif_server.queue["/iiif/p1/info.json"] = [(503, {}, b""), (502, {}, b"")]
    code, out = run_fetch(listed, "fetch", "--plates", "1", "--backoff", "2")
    assert code == 0, out
    assert sleeps == [2, 4]


def test_403_not_retried_and_others_continue(listed, iiif_server, sleeps):
    iiif_server.forbidden.add("p2")
    code, out = run_fetch(listed, "fetch")
    assert code == 1
    assert iiif_server.paths().count("/iiif/p2/info.json") == 1
    assert "4 downloaded, 0 skipped (already complete), 1 failed" in out
    assert "failed: plate 2 (page 4, Plate 2): HTTP 403" in out
    assert "plate-3.jpg" in names(listed) and "plate-2.jpg" not in names(listed)
    assert not any(n.endswith(".part") for n in names(listed))


def test_user_agent_is_generic(listed, iiif_server):
    run_fetch(listed, "fetch", "--plates", "1")
    agents = {ua for _, ua in iiif_server.log}
    assert agents == {af.USER_AGENT}
    assert af.USER_AGENT.startswith("map-tools-atlas-fetch/")
    assert "@" not in af.USER_AGENT and "Mozilla" not in af.USER_AGENT


# ---- 3.5 summary and scans settings


def test_atlas_stitch_project_finds_fetched_plates(iiif_server, tmp_path):
    project = tmp_path / "stitch"
    code, out = run(None, "init", project)
    assert code == 0, out
    run_fetch(project, "list", iiif_server.url("/manifest-v3.json"))
    code, out = run_fetch(project, "fetch", "--plates", "1-4")
    assert code == 0, out
    assert "atlas.toml [scans] finds every fetched plate (1-4)" in out
    atlas = ast.Atlas(project)
    for plate in atlas.plates:
        assert atlas.scan_path(plate).exists()
        assert image_size(atlas.scan_path(plate)) == (300, 200)


def test_other_scans_pattern_left_unchanged(listed):
    toml = listed / "atlas.toml"
    toml.write_text('plates = "1-4"\nanchor = 1\n\n[scans]\ndir = "scans"\npattern = "drs-{n}.jpg"\noffset = 6592070\n')
    before = toml.read_bytes()
    code, out = run_fetch(listed, "fetch")
    assert code == 0, out
    assert toml.read_bytes() == before
    assert "does not find plate(s) 1-4" in out
    assert 'pattern = "plate-{n}.jpg"' in out and "offset = 0" in out


def test_no_atlas_toml_prints_settings(listed):
    code, out = run_fetch(listed, "fetch", "--plates", "1")
    assert code == 0
    assert "No atlas.toml here" in out and 'dir = "scans"' in out


# ---- 3.6 the real Harvard image server


@pytest.mark.network
def test_harvard_image_link(tmp_path):
    link = "https://mps.lib.harvard.edu/assets/images/drs:45087175/full/full/0/default.jpg?download=true"
    code, out = run_fetch(tmp_path, "list", link, "--backoff", "2")
    assert code == 0, out
    rows = (tmp_path / "pages.csv").read_text().splitlines()
    assert len(rows) == 2
    assert "https://mps.lib.harvard.edu/assets/images/drs:45087175" in rows[1]
