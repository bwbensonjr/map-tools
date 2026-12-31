"""Atlas config loading, control-file validation and init (spec: atlas-config)."""

import re
import textwrap

import pytest

from conftest import SKILL_DIR, ast, run

BASE = """\
plates = "1-16"
anchor = 13
[scans]
dir = "scans"
pattern = "drs-{n}.jpg"
offset = 6592070
"""


def project(tmp_path, toml=BASE, points=None, lines=None):
    (tmp_path / "atlas.toml").write_text(textwrap.dedent(toml))
    if points is not None:
        (tmp_path / "control_points.csv").write_text("point,plate,x,y\n" + textwrap.dedent(points))
    if lines is not None:
        (tmp_path / "control_lines.csv").write_text("name,a,xa,ya,b,xb,yb,nx,ny\n" + textwrap.dedent(lines))
    return tmp_path


# ---- 3.1 config loading


def test_pattern_mapping(tmp_path):
    a = ast.Atlas(project(tmp_path))
    assert a.plates == list(range(1, 17))
    assert a.anchor == 13
    assert a.scan_path(13).name == "drs-6592083.jpg"
    assert a.scan_path(13).parent == tmp_path.resolve() / "scans"


def test_explicit_scan_overrides_pattern(tmp_path):
    a = ast.Atlas(project(tmp_path, BASE + '[plate.7]\nscan = "special-7.tif"\n'))
    assert a.scan_path(7).name == "special-7.tif"
    assert a.scan_path(8).name == "drs-6592078.jpg"


def test_scans_outside_project(tmp_path):
    scans = tmp_path / "elsewhere"
    proj = tmp_path / "proj"
    proj.mkdir()
    a = ast.Atlas(project(proj, BASE.replace('dir = "scans"', f'dir = "{scans}"')))
    assert a.scan_path(1).parent == scans


def test_missing_scan_names_plate_and_path(tmp_path):
    a = ast.Atlas(project(tmp_path))
    with pytest.raises(ast.AtlasError) as e:
        a.image(7)
    msg = str(e.value)
    assert "plate 7" in msg and str(tmp_path.resolve() / "scans" / "drs-6592077.jpg") in msg


def test_plate_ranges_and_settings(tmp_path):
    toml = """\
    plates = "1-3,5,9-10"
    anchor = 5
    adjacency = [[1, 2], [5, 9]]
    [scans]
    pattern = "p{n:03d}.png"
    [content]
    rule = "frame"
    [fit]
    affine_weight = 0
    correction_radius = 300
    [page]
    frame_margin = [250, 250, 150, 150]
    [plate.5]
    frame = [10, 20, 900, 800]
    add_content = [[1, 2, 3, 4]]
    remove_content = [[5, 6, 7, 8]]
    """
    a = ast.Atlas(project(tmp_path, toml))
    assert a.plates == [1, 2, 3, 5, 9, 10]
    assert a.cfg["adjacency"] == [(1, 2), (5, 9)]
    assert a.scan_path(9).name == "p009.png"
    assert a.cfg["content"]["rule"] == "frame"
    assert a.cfg["fit"]["affine_weight"] == 0
    assert a.cfg["fit"]["correction_radius"] == 300
    assert a.cfg["fit"]["correction_ridge"] == 0.02  # default kept
    assert a.cfg["page"]["frame_margin"] == (250, 250, 150, 150)
    assert a.cfg["page"]["border"] == (0, 0, 0, 0)
    assert a.frame_box(5) == (10, 20, 900, 800)  # manual frame, no image read
    o = a.override(5)
    assert o["add_content"] == [(1, 2, 3, 4)] and o["remove_content"] == [(5, 6, 7, 8)]
    assert a.config_warnings == []


def test_default_content_rule(tmp_path):
    a = ast.Atlas(project(tmp_path))
    c = a.cfg["content"]
    assert (c["rule"], c["min_saturation"], c["min_value"]) == ("colour", 70, 120)


def test_unknown_keys_warned(tmp_path):
    a = ast.Atlas(project(tmp_path, BASE + "colour = 3\n[fit]\nsigma = 2\n[plate.2]\nframes = [1,2,3,4]\n"))
    assert sorted(a.config_warnings) == sorted(
        ["unknown config key scans.colour", "unknown config key fit.sigma", "unknown config key plate.2.frames"])


@pytest.mark.parametrize("toml, msg", [
    ('plates = "1-4"\n', "anchor"),
    ('plates = "1-4"\nanchor = 9\n', "not in plates"),
    ('plates = "1-4"\nanchor = 1\n[content]\nrule = "fancy"\n', "content.rule"),
    ('plates = "1-4"\nanchor = 1\nadjacency = [[1, 2, 3]]\n', "adjacency"),
    ('plates = "1-4"\nanchor = 1\n[plate.2]\nframe = [5, 5, 1, 1]\n', "plate.2.frame"),
])
def test_bad_config(tmp_path, toml, msg):
    with pytest.raises(ast.AtlasError, match=msg):
        ast.Atlas(project(tmp_path, toml))


def test_project_resolved_from_cwd(tmp_path, monkeypatch):
    project(tmp_path, BASE.replace("1-16", "1-2").replace("13", "1"), points="a,1,0,0\na,2,5,5\n")
    monkeypatch.chdir(tmp_path)
    code, out = run(None, "validate")
    assert code == 0, out


# ---- 3.2 control files and validate

SMALL = 'plates = "1-3"\nanchor = 1\nadjacency = [[1, 2], [2, 3]]\n[scans]\npattern = "p{n}.png"\n'


def validate(tmp_path, points, lines=None, toml=SMALL):
    project(tmp_path, toml, points, lines)
    return run(tmp_path, "validate")


GOOD = """\
a,1,10,10
a,2,20,20
b,1,30,10
b,2,40,20
c,2,50,50
c,3,60,60
d,2,70,50
d,3,80,60
"""


def test_valid_project(tmp_path):
    code, out = validate(tmp_path, GOOD)
    assert code == 0, out
    assert out.strip().endswith("ok")


def test_unknown_plate(tmp_path):
    code, out = validate(tmp_path, GOOD + "e,1,1,1\ne,7,2,2\n")
    assert code == 1
    assert "point e is on unknown plate 7" in out


def test_single_plate_point_warns(tmp_path):
    code, out = validate(tmp_path, GOOD + "lonely,2,5,5\n")
    assert code == 0
    assert "warning: point lonely is seen only on plate 2" in out


def test_duplicate_and_malformed_rows(tmp_path):
    code, out = validate(tmp_path, GOOD + "a,1,11,11\nbad,1,x,3\nshort,1,2\n")
    assert code == 1
    assert "duplicate row, point a on plate 1" in out
    assert "control_points.csv:11: malformed row" in out
    assert "control_points.csv:12: malformed row" in out


def test_disconnected_plate_named(tmp_path):
    code, out = validate(tmp_path, "a,1,10,10\na,2,20,20\nb,1,30,10\nb,2,40,20\n")
    assert code == 1
    assert re.search(r"plates not connected to anchor 1 by control features: 3\b", out)


def test_unconstrained_seam(tmp_path):
    toml = SMALL.replace("[[1, 2], [2, 3]]", "[[1, 2], [2, 3], [1, 3]]")
    code, out = validate(tmp_path, GOOD, toml=toml)
    assert code == 0
    assert "seam 1-3 is unconstrained" in out
    assert "seam 1-2" not in out


def test_commented_rows_ignored(tmp_path):
    code, out = validate(tmp_path, GOOD + "# x,9,1,1\nf,2,1,1 # trailing note\nf,3,2,2\n")
    assert code == 0, out
    points, _, errors, _ = ast.load_controls(tmp_path)
    assert errors == [] and "x" not in points and len(points["f"]) == 2


def test_lines_connect_and_are_checked(tmp_path):
    lines = "l1,2,5,5,3,6,6,1,0\nl2,2,9,9,3,9,9,0,1\nl1,2,1,1,3,1,1,1,0\nl3,2,1,1,9,1,1,0.6,0.8\n"
    code, out = validate(tmp_path, GOOD.split("c,2")[0], lines)
    assert code == 1
    assert "duplicate row, line l1" in out
    assert "line l3 is on unknown plate 9" in out
    assert "not connected" not in out  # plate 3 reached through lines


# ---- 3.3 init


def test_init_creates_and_keeps(tmp_path):
    dest = tmp_path / "new-atlas"
    code, out = run(None, "init", dest)
    assert code == 0
    for name in ("atlas.toml", "control_points.csv", "control_lines.csv"):
        assert (dest / name).read_text() == (SKILL_DIR / "templates" / name).read_text()
    (dest / "control_points.csv").write_text("point,plate,x,y\nmine,1,2,3\n")
    code, out = run(None, "init", dest)
    assert "kept" in out
    assert (dest / "control_points.csv").read_text() == "point,plate,x,y\nmine,1,2,3\n"


def test_init_then_validate_reports_only_no_features(tmp_path):
    run(None, "init", tmp_path / "p")
    code, out = run(tmp_path / "p", "validate")
    issues = [ln for ln in out.splitlines() if ln.startswith(("error", "warning"))]
    assert len(issues) == 1 and issues[0].startswith("error: no control features"), out


# ---- 3.4 config reference covers every key


def test_config_reference_documents_every_key():
    doc = (SKILL_DIR / "references" / "config.md").read_text()
    headings = set(re.findall(r"^### `([^`]+)`", doc, re.M))
    assert set(ast.known_keys()) == headings
