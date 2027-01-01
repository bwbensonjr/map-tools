"""Library of Congress resource pages and range probing (spec: atlas-fetch/image-sources)."""

import csv

import pytest

from conftest import af, run_fetch

ITEM = "service:gmd:gmd376m:g3764m:g3764sm:gla00253"
PAGE = "https://www.loc.gov/resource/g3764sm.gla00253/?sp=4"


def pages(project):
    with (project / "pages.csv").open(newline="") as f:
        return list(csv.DictReader(f))


@pytest.fixture
def loc(iiif_server, monkeypatch):
    """The local server stands in for tile.loc.gov, holding pages ca000001-ca000008 (id 3 missing)."""
    monkeypatch.setattr(af, "LOC_IIIF", iiif_server.url("/iiif/"))
    for n in (1, 2, 4, 5, 6, 7, 8):
        iiif_server.add(f"{ITEM}:ca{n:06d}", "")
    return iiif_server


def test_loc_service_id():
    assert af.loc_service("g3764sm", "gla00253") == af.LOC_IIIF + ITEM
    assert af.loc_service("g3764bm", "g03693190901") == (
        af.LOC_IIIF + "service:gmd:gmd376m:g3764m:g3764bm:g03693190901")
    with pytest.raises(af.FetchError, match="download menu"):
        af.loc_service("rbc0001", "2003rosen1")


def test_resource_page_listed_from_tile_server(loc, tmp_path):
    code, out = run_fetch(tmp_path, "list", PAGE, "--plate-offset", "5")
    assert code == 0, out
    rows = pages(tmp_path)
    assert [r["label"] for r in rows] == ["1", "2", "4", "5", "6", "7", "8"]
    assert [r["plate"] for r in rows][-3:] == ["1", "2", "3"]
    assert rows[0]["service"] == loc.image_url(f"{ITEM}:ca000001")
    assert "missing: 3 (HTTP 404)" in out
    assert f"images at {loc.image_url(ITEM)}:ca{{n:06d}}/info.json" in out
    # Only the image server is asked; the www.loc.gov page itself never is.
    assert all(p.startswith("/iiif/") for p in loc.paths())
    # Stops after three missing ids in a row (9, 10, 11); the trailing run is not reported.
    assert loc.paths()[-1] == f"/iiif/{ITEM}:ca000011/info.json"
    assert "missing: 9" not in out


def test_resource_page_with_range(loc, tmp_path):
    code, out = run_fetch(tmp_path, "list", PAGE, "--range", "5-8", "--plate-offset", "5")
    assert code == 0, out
    assert [r["plate"] for r in pages(tmp_path)] == ["", "1", "2", "3"]


def test_resource_page_with_other_naming(iiif_server, monkeypatch, tmp_path):
    monkeypatch.setattr(af, "LOC_IIIF", iiif_server.url("/iiif/"))
    code, out = run_fetch(tmp_path, "list", "https://www.loc.gov/resource/g3764bm.g03693190901/?sp=11")
    assert code == 1
    assert "ca000011" in out and "download menu" in out and "tile.loc.gov" in out
    assert len(iiif_server.log) == 1
    assert not (tmp_path / "pages.csv").exists()


def test_range_probe_retries_server_error_once(loc, tmp_path, sleeps):
    path = f"/iiif/{ITEM}:ca000003/info.json"
    loc.queue[path] = [(503, {}, b""), (503, {}, b""), (503, {}, b"")]
    template = loc.url(f"/iiif/{ITEM}:ca{{n:06d}}/info.json")
    code, out = run_fetch(tmp_path, "list", template, "--range", "2-4", "--backoff", "2")
    assert code == 0, out
    assert loc.paths().count(path) == 2
    assert "missing: 3 (HTTP 503)" in out
    assert sleeps == [2]


def test_range_probe_still_honours_rate_limit(loc, tmp_path, sleeps):
    path = f"/iiif/{ITEM}:ca000002/info.json"
    loc.queue[path] = [(429, {}, b""), (429, {}, b"")]
    template = loc.url(f"/iiif/{ITEM}:ca{{n:06d}}/info.json")
    code, out = run_fetch(tmp_path, "list", template, "--range", "2-2")
    assert code == 0, out
    assert loc.paths().count(path) == 3
