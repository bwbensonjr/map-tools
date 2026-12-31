"""Resolving sources into pages.csv (spec: atlas-fetch/image-sources)."""

import csv

import pytest

from conftest import af, run_fetch


def pages(project):
    with (project / "pages.csv").open(newline="") as f:
        return list(csv.DictReader(f))


def comparable(rows):
    return [(r["order"], r["label"], r["plate"], r["service"], r["width"], r["height"]) for r in rows]


# ---- 2.1 source forms


def test_v3_and_v2_manifests_give_the_same_pages(iiif_server, tmp_path):
    code, out = run_fetch(tmp_path / "a", "list", iiif_server.url("/manifest-v3.json"))
    assert code == 0, out
    code, out = run_fetch(tmp_path / "b", "list", iiif_server.url("/manifest-v2.json"))
    assert code == 0, out
    a, b = pages(tmp_path / "a"), pages(tmp_path / "b")
    assert comparable(a) == comparable(b)
    assert [r["label"] for r in a] == ["Cover", "Index", "Plate 1", "Plate 2", "Plate 3", "Plate 4"]
    assert a[2]["service"] == iiif_server.image_url("p1")
    assert (a[2]["width"], a[2]["height"]) == ("300", "200")


def test_readme_style_download_link_resolves_to_base_id(iiif_server, tmp_path):
    link = iiif_server.image_url("p3") + "/full/full/0/default.jpg?download=true"
    code, out = run_fetch(tmp_path, "list", link)
    assert code == 0, out
    [row] = pages(tmp_path)
    assert row["service"] == iiif_server.image_url("p3")
    assert (row["width"], row["height"]) == ("300", "200")
    # Only the info.json is read, never the full image.
    assert iiif_server.paths() == ["/iiif/p3/info.json"]


def test_base_id_and_info_json_sources(iiif_server, tmp_path):
    code, out = run_fetch(tmp_path / "a", "list", iiif_server.image_url("p1"))
    assert code == 0, out
    code, out = run_fetch(tmp_path / "b", "list", iiif_server.image_url("p1") + "/info.json")
    assert code == 0, out
    assert pages(tmp_path / "a")[0]["service"] == pages(tmp_path / "b")[0]["service"] == iiif_server.image_url("p1")


def test_range_with_a_gap(iiif_server, tmp_path):
    iiif_server.missing.add("p2")
    template = iiif_server.url("/iiif/p{n}/full/full/0/default.jpg")
    code, out = run_fetch(tmp_path, "list", template, "--range", "1-4")
    assert code == 0, out
    rows = pages(tmp_path)
    assert [r["label"] for r in rows] == ["1", "3", "4"]
    assert "missing: 2 (HTTP 404)" in out


def test_range_with_plate_offset(iiif_server, tmp_path):
    template = iiif_server.url("/iiif/p{n}/full/full/0/default.jpg")
    code, out = run_fetch(tmp_path, "list", template, "--range", "1-4", "--plate-offset", "0")
    assert code == 0, out
    assert [r["plate"] for r in pages(tmp_path)] == ["1", "2", "3", "4"]


def test_zero_padded_template(iiif_server, tmp_path):
    iiif_server.add("s-0011", "Sheet 11")
    iiif_server.add("s-0012", "Sheet 12")
    code, out = run_fetch(tmp_path, "list", iiif_server.url("/iiif/s-{n:04d}/info.json"), "--range", "11-12")
    assert code == 0, out
    assert [r["service"] for r in pages(tmp_path)] == [iiif_server.image_url("s-0011"), iiif_server.image_url("s-0012")]


def test_template_needs_range(iiif_server, tmp_path):
    code, out = run_fetch(tmp_path, "list", iiif_server.url("/iiif/p{n}/info.json"))
    assert code == 1 and "--range" in out


# ---- 2.2 unusable sources


@pytest.mark.parametrize("path, what", [("/challenge", "bot challenge"), ("/challenge-html", "HTTP 403")])
def test_unusable_source_reported_after_one_request(iiif_server, tmp_path, path, what):
    code, out = run_fetch(tmp_path, "list", iiif_server.url(path))
    assert code == 1
    assert what in out
    assert "IIIF manifest URL" in out and "{n}" in out and "--range" in out
    assert len(iiif_server.log) == 1
    assert not (tmp_path / "pages.csv").exists()


# ---- 2.3 plate numbers from labels


@pytest.mark.parametrize("label, plate", [
    ("Plate 13", "13"),
    ("PLATE 1", "1"),
    ("Pl. XIII", "13"),
    ("Pl. 7", "7"),
    ("Sheet 4A", "4A"),
    ("Plate No. 22", "22"),
    ("Map 3", "3"),
    ("Index", "index"),
    ("Index Map", "index"),
    ("Key Map", "index"),
    ("Cover", ""),
    ("Seq. 41", ""),
    ("Page 3", ""),
    ("", ""),
])
def test_plate_from_label(label, plate):
    assert af.plate_from_label(label) == plate


def test_label_language_map_flattened():
    assert af.flatten_label({"en": ["Plate 13"]}) == "Plate 13"
    assert af.flatten_label({"none": ["Pl. 2"]}) == "Pl. 2"
    assert af.flatten_label([{"@value": "Plate 5", "@language": "en"}]) == "Plate 5"


def test_list_assigns_plates_and_index(iiif_server, tmp_path):
    code, out = run_fetch(tmp_path, "list", iiif_server.url("/manifest-v3.json"))
    assert code == 0, out
    assert [r["plate"] for r in pages(tmp_path)] == ["", "index", "1", "2", "3", "4"]
    assert "plates: 1-4 plus index map" in out


def test_letter_suffix_warned(iiif_server, tmp_path):
    iiif_server.images["p4"].label = "Sheet 3A"
    code, out = run_fetch(tmp_path, "list", iiif_server.url("/manifest-v3.json"))
    assert code == 0
    assert pages(tmp_path)[5]["plate"] == "3A"
    assert "letter suffixes (3A)" in out


# ---- 2.4 pages.csv


def test_no_plate_numbers_warned(iiif_server, tmp_path):
    for i, id in enumerate(iiif_server.order, 1):
        iiif_server.images[id].label = f"Seq. {i}"
    code, out = run_fetch(tmp_path, "list", iiif_server.url("/manifest-v3.json"))
    assert code == 0
    assert "no page label gives a plate number" in out
    assert all(r["plate"] == "" for r in pages(tmp_path))


def test_existing_pages_csv_left_unchanged(iiif_server, tmp_path):
    (tmp_path / "pages.csv").write_text("edited by hand\n")
    code, out = run_fetch(tmp_path, "list", iiif_server.url("/manifest-v3.json"))
    assert code == 1 and "--force" in out
    assert (tmp_path / "pages.csv").read_text() == "edited by hand\n"
    assert iiif_server.log == []
    code, out = run_fetch(tmp_path, "list", iiif_server.url("/manifest-v3.json"), "--force")
    assert code == 0 and len(pages(tmp_path)) == 6


def edit_plates(project, changes):
    rows = pages(project)
    for r in rows:
        if r["order"] in changes:
            r["plate"] = changes[r["order"]]
    with (project / "pages.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=af.COLUMNS)
        w.writeheader()
        w.writerows(rows)


def test_edited_plate_number_used_by_fetch(iiif_server, tmp_path):
    run_fetch(tmp_path, "list", iiif_server.url("/manifest-v3.json"))
    edit_plates(tmp_path, {"1": "9"})      # the "Cover" page is really plate 9
    code, out = run_fetch(tmp_path, "fetch", "--plates", "9")
    assert code == 0, out
    assert (tmp_path / "scans" / "plate-9.jpg").read_bytes() == iiif_server.images["cover"].full_bytes


def test_duplicate_plate_stops_fetch(iiif_server, tmp_path):
    run_fetch(tmp_path, "list", iiif_server.url("/manifest-v3.json"))
    edit_plates(tmp_path, {"3": "12", "4": "12"})
    before = len(iiif_server.log)
    code, out = run_fetch(tmp_path, "fetch")
    assert code == 1
    assert "plate 12: page 3 (Plate 1), page 4 (Plate 2)" in out
    assert len(iiif_server.log) == before
    assert not (tmp_path / "scans").exists() or not any((tmp_path / "scans").iterdir())
