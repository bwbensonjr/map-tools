"""Working copies: fork and merge (spec: working-copies)."""

import tomllib

from conftest import ast, run


def data_rows(path):
    return [ln for ln in path.read_text().splitlines() if ln and not ln.startswith(("#", "point,", "name,"))]


def test_fork_reads_original_scans(small_atlas, tmp_path):
    copy = tmp_path / "copy"
    code, out = run(small_atlas.root, "fork", copy)
    assert code == 0, out
    cfg = tomllib.loads((copy / "atlas.toml").read_text())
    assert cfg["scans"]["dir"] == str((small_atlas.root / "scans").resolve())
    assert not (copy / "scans").exists()
    a = ast.Atlas(copy)
    assert a.scan_path(2) == (small_atlas.root / "scans" / "plate-2.png").resolve()
    assert (copy / ".fork" / "base" / "control_points.csv").read_text() == \
        (small_atlas.root / "control_points.csv").read_text()
    code, out = run(copy, "validate")
    assert code == 0, out


def test_fork_refuses_existing_config(small_atlas, tmp_path):
    copy = tmp_path / "copy"
    copy.mkdir()
    (copy / "atlas.toml").write_text("keep me\n")
    code, out = run(small_atlas.root, "fork", copy)
    assert code == 1 and "already exists" in out
    assert (copy / "atlas.toml").read_text() == "keep me\n"
    assert not (copy / "control_points.csv").exists()


def test_fork_adds_scans_table_when_missing(tmp_path):
    src = tmp_path / "p"
    src.mkdir()
    (src / "atlas.toml").write_text('plates = "1-2"\nanchor = 1\n[plate.2]\nscan = "b.jpg"\n')
    text = ast.set_scans_dir((src / "atlas.toml").read_text(), "/abs/scans")
    cfg = tomllib.loads(text)
    assert cfg["scans"]["dir"] == "/abs/scans" and cfg["plate"]["2"]["scan"] == "b.jpg"


def test_work_in_copy_is_isolated(small_atlas, tmp_path):
    run(small_atlas.root, "solve")
    orig = {n: (small_atlas.root / n).read_bytes()
            for n in ("control_points.csv", "transforms.json", "corrections.json")}
    copy = tmp_path / "copy"
    run(small_atlas.root, "fork", copy)
    code, out = run(copy, "pick", "new_feature", 1, 500, 500, 2, 502, 501)
    assert code == 0, out
    code, out = run(copy, "solve")
    assert code == 0, out
    for n, b in orig.items():
        assert (small_atlas.root / n).read_bytes() == b, n
    assert "new_feature" in (copy / "control_points.csv").read_text()


def test_merge_two_copies(small_atlas, tmp_path):
    root = small_atlas.root
    a, b = tmp_path / "ga", tmp_path / "gb"
    run(root, "fork", a)
    run(root, "fork", b)
    # Copy A adds three points and comments one row out with a reason.
    victim = data_rows(root / "control_points.csv")[3]
    text = (a / "control_points.csv").read_text().replace(victim + "\n", f"# bad: off hydrants {victim}\n")
    text += "pa,1,10,10\npa,2,20,20\npb,1,30,30\n"
    (a / "control_points.csv").write_text(text)
    # Copy B adds two lines.
    (b / "control_lines.csv").write_text("name,a,xa,ya,b,xb,yb,nx,ny\n"
                                         "l1,1,1,2,2,3,4,0,1\nl2,1,5,6,3,7,8,1,0\n")
    before = data_rows(root / "control_points.csv")
    code, out = run(root, "merge", a, b)
    assert code == 0, out
    after = (root / "control_points.csv").read_text().splitlines()
    assert f"# bad: off hydrants {victim}" in after
    assert data_rows(root / "control_points.csv") == [r for r in before if r != victim] + \
        ["pa,1,10,10", "pa,2,20,20", "pb,1,30,30"]
    assert "# --- merged from ga ---" in after
    assert data_rows(root / "control_lines.csv") == ["l1,1,1,2,2,3,4,0,1", "l2,1,5,6,3,7,8,1,0"]
    assert "ga: control_points.csv +3 -1, control_lines.csv +0 -0" in out
    assert "gb: control_points.csv +0 -0, control_lines.csv +2 -0" in out
    code, out = run(root, "validate")
    assert code == 0, out


def test_merge_keeps_rows_added_after_fork(small_atlas, tmp_path):
    root = small_atlas.root
    copy = tmp_path / "g1"
    run(root, "fork", copy)
    with (root / "control_points.csv").open("a") as f:
        f.write("late,1,1,1\nlate,2,2,2\n")
    with (copy / "control_points.csv").open("a") as f:
        f.write("mine,1,5,5\nmine,3,6,6\n")
    code, out = run(root, "merge", copy)
    assert code == 0, out
    rows = data_rows(root / "control_points.csv")
    assert "late,1,1,1" in rows and "late,2,2,2" in rows and "mine,3,6,6" in rows


def test_merge_conflict_writes_nothing(small_atlas, tmp_path):
    root = small_atlas.root
    a, b = tmp_path / "ga", tmp_path / "gb"
    run(root, "fork", a)
    run(root, "fork", b)
    with (a / "control_points.csv").open("a") as f:
        f.write("dup,1,10,10\ndup,2,20,20\n")
    with (b / "control_points.csv").open("a") as f:
        f.write("dup,1,15,10\ndup,3,20,20\n")
    before = {n: (root / n).read_bytes() if (root / n).exists() else None
              for n in ("control_points.csv", "control_lines.csv")}
    code, out = run(root, "merge", a, b)
    assert code == 1 and "conflicting" in out and "dup,1,15,10" in out
    for n, v in before.items():
        assert ((root / n).read_bytes() if (root / n).exists() else None) == v


def test_merge_same_row_twice_added_once(small_atlas, tmp_path):
    root = small_atlas.root
    a, b = tmp_path / "ga", tmp_path / "gb"
    run(root, "fork", a)
    run(root, "fork", b)
    for c in (a, b):
        with (c / "control_points.csv").open("a") as f:
            f.write("same,1,10,10\nsame,2,20,20\n")
    code, out = run(root, "merge", a, b)
    assert code == 0, out
    assert data_rows(root / "control_points.csv").count("same,1,10,10") == 1


def test_merge_needs_fork(small_atlas, tmp_path):
    code, out = run(small_atlas.root, "merge", tmp_path)
    assert code == 1 and "not a working copy" in out
