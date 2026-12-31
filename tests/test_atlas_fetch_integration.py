"""atlas-fetch into an atlas-stitch project, end to end (against the local IIIF server)."""

import csv

from conftest import af, ast, run, run_fetch


def test_fetch_into_stitch_project(iiif_server, tmp_path):
    project = tmp_path / "atlas"
    code, out = run(None, "init", project)
    assert code == 0, out
    code, out = run_fetch(project, "list", iiif_server.url("/manifest-v3.json"))
    assert code == 0, out

    # The scan labelled "Cover" is really plate 4; the page labelled "Plate 4" is a duplicate scan.
    with (project / "pages.csv").open(newline="") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        if r["label"] == "Cover":
            r["plate"] = "4"
        elif r["label"] == "Plate 4":
            r["plate"] = ""
    with (project / "pages.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=af.COLUMNS)
        w.writeheader()
        w.writerows(rows)

    code, out = run_fetch(project, "fetch", "--plates", "1-4")
    assert code == 0, out
    assert "atlas.toml [scans] finds every fetched plate (1-4)" in out

    atlas = ast.Atlas(project)
    assert atlas.plates == [1, 2, 3, 4]
    for plate in atlas.plates:
        img = atlas.image(plate)                       # atlas-stitch reads each scan
        assert img.shape[:2] == (200, 300)
    assert atlas.scan_path(4).read_bytes() == iiif_server.images["cover"].full_bytes
    assert atlas.scan_path(1).read_bytes() == iiif_server.images["p1"].full_bytes
    assert (project / "scans" / "index.jpg").exists()

    code, out = run(project, "validate")
    assert "scan" not in out.lower()                   # only the missing control features remain
