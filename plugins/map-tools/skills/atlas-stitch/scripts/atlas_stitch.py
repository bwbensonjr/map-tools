# /// script
# requires-python = ">=3.11"
# dependencies = ["opencv-python-headless", "numpy"]
# ///
"""Stitch the scanned plates of a bound map atlas into one mosaic.

An atlas project is one directory holding atlas.toml, control_points.csv and
(optionally) control_lines.csv. Every position given on the command line is in
the mosaic frame: the anchor plate's pixel coordinates.

Setup and fit:
  init DIR         create a project from the templates (never overwrites)
  validate         check atlas.toml and the control files
  solve            global fit per plate plus local corrections;
                   writes transforms.json and corrections.json
  render           composite the mosaic (each pixel from the plate whose own
                   map content is nearest)

Seam inspection (positions in the mosaic frame):
  panels X Y P...          the same window cut from each plate, global fit only
                           (--raw: each plate's own scan pixels, before any solve)
  seam-composite X Y [P...] the finished mosaic around a point, with plate
                           boundaries and region labels
  profile X Y P...         dark-line positions along a transect, per plate
  pick NAME P X Y ...      record a feature seen on several plates
  line NAME A B X Y DX DY ANGLE
                           record a street line two plates draw offset across it

Run any command with --project DIR, or from inside the project directory.
"""

import argparse
import csv
import itertools
import json
import shutil
import sys
import tomllib
from pathlib import Path

import cv2
import numpy as np

SKILL_DIR = Path(__file__).resolve().parent.parent
TEMPLATES = SKILL_DIR / "templates"

CONFIG_NAME = "atlas.toml"
POINTS_NAME = "control_points.csv"
LINES_NAME = "control_lines.csv"
TRANSFORMS_NAME = "transforms.json"
CORRECTIONS_NAME = "corrections.json"
DEBUG_NAME = "debug"

POINTS_HEADER = ["point", "plate", "x", "y"]
LINES_HEADER = ["name", "a", "xa", "ya", "b", "xb", "yb", "nx", "ny"]
LINES_PREAMBLE = ("# Street lines drawn on two plates: only the offset across the street\n"
                  "# (along the mosaic-frame unit normal nx, ny) is constrained.\n"
                  + ",".join(LINES_HEADER) + "\n")
POINTS_PREAMBLE = ("# Shared features read from the scans: one row per plate that draws the feature.\n"
                   "# x, y are that plate's full-resolution scan pixels.\n"
                   + ",".join(POINTS_HEADER) + "\n")

SMALL = 0.25          # scale of the cached low-resolution copy of each scan
CONTENT_SCALE = 0.125  # scale at which content masks are built
RESIDUAL_FLAG = 25.0   # px: residuals above this are marked in the report
BIG_CORRECTION = 40.0  # px: a larger local correction is warned about
SCALE_TOL = 0.05       # plate scale this far from 1 is flagged
ANISO_TOL = 1.05       # plate anisotropy above this is flagged

# Every key atlas.toml may hold, with its default (None = required).
# references/config.md documents each one; a test keeps the two in step.
DEFAULTS = {
    "anchor": None,
    "plates": None,
    "adjacency": [],
    "scans": {"dir": "scans", "pattern": None, "offset": 0},
    "content": {"rule": "colour", "min_saturation": 70, "min_value": 120, "close_px": 150},
    "frame": {"max_value": 110, "max_saturation": 90},
    "page": {"frame_margin": 150, "border": 0, "book_edge_inset": 30},
    "fit": {"affine_weight": 1000.0, "correction_radius": 600.0, "correction_ridge": 0.02},
    "render": {"scale": 0.1, "quality": 90, "out": "mosaic.jpg", "outside_penalty": 250.0,
               "label_resolution": 0.05},
}
PLATE_KEYS = ("scan", "frame", "add_content", "remove_content")


def known_keys():
    """Dotted names of every config key the loader reads."""
    keys = []
    for k, v in DEFAULTS.items():
        if isinstance(v, dict):
            keys += [f"{k}.{sub}" for sub in v]
        else:
            keys.append(k)
    keys += [f"plate.N.{k}" for k in PLATE_KEYS]
    return keys


class AtlasError(Exception):
    """A problem the user must fix; reported without a traceback."""


# ---------------------------------------------------------------- config


def parse_plates(spec):
    """Plate list from "1-16", "1-5,7,9-10", an int, or a list of ints."""
    if isinstance(spec, int):
        return [spec]
    if isinstance(spec, list):
        if not all(isinstance(p, int) for p in spec):
            raise AtlasError(f"plates: list must hold integers, got {spec!r}")
        return sorted(set(spec))
    if not isinstance(spec, str):
        raise AtlasError(f"plates: expected a range string like \"1-16\", got {spec!r}")
    out = set()
    for part in spec.replace(" ", "").split(","):
        if not part:
            continue
        try:
            if "-" in part:
                lo, hi = (int(v) for v in part.split("-", 1))
                out.update(range(lo, hi + 1))
            else:
                out.add(int(part))
        except ValueError:
            raise AtlasError(f"plates: cannot read {part!r} in {spec!r}") from None
    return sorted(out)


def format_plates(plates):
    runs, start, prev = [], None, None
    for p in plates:
        if start is None:
            start = prev = p
        elif p == prev + 1:
            prev = p
        else:
            runs.append((start, prev))
            start = prev = p
    if start is not None:
        runs.append((start, prev))
    return ",".join(str(a) if a == b else f"{a}-{b}" for a, b in runs)


def four(value, key):
    """A margin given as one number or [left, top, right, bottom]."""
    if isinstance(value, (int, float)):
        return (float(value),) * 4
    if isinstance(value, list) and len(value) == 4 and all(isinstance(v, (int, float)) for v in value):
        return tuple(float(v) for v in value)
    raise AtlasError(f"{key}: expected a number or [left, top, right, bottom], got {value!r}")


def rect(value, key):
    if isinstance(value, list) and len(value) == 4 and all(isinstance(v, (int, float)) for v in value):
        x0, y0, x1, y1 = (float(v) for v in value)
        if x1 <= x0 or y1 <= y0:
            raise AtlasError(f"{key}: rectangle {value} must be [x0, y0, x1, y1] with x1 > x0 and y1 > y0")
        return (x0, y0, x1, y1)
    raise AtlasError(f"{key}: expected [x0, y0, x1, y1], got {value!r}")


def load_config(path):
    """Read atlas.toml, fill defaults, and collect warnings about unknown keys."""
    try:
        raw = tomllib.loads(path.read_text())
    except tomllib.TOMLDecodeError as e:
        raise AtlasError(f"{path}: {e}") from None
    warnings = []
    cfg = {}
    for key, default in DEFAULTS.items():
        if isinstance(default, dict):
            section = raw.get(key, {})
            if not isinstance(section, dict):
                raise AtlasError(f"{key}: expected a [{key}] table")
            cfg[key] = {**default, **section}
            warnings += [f"unknown config key {key}.{k}" for k in section if k not in default]
        else:
            if default is None and key not in raw:
                raise AtlasError(f"{path.name}: missing required key {key!r}")
            cfg[key] = raw.get(key, default)
    plate_tables = raw.get("plate", {})
    warnings += [f"unknown config key {k}" for k in raw if k not in DEFAULTS and k != "plate"]
    cfg["plates"] = parse_plates(cfg["plates"])
    if not cfg["plates"]:
        raise AtlasError("plates: no plates listed")
    if not isinstance(cfg["anchor"], int):
        raise AtlasError(f"anchor: expected a plate number, got {cfg['anchor']!r}")
    if cfg["anchor"] not in cfg["plates"]:
        raise AtlasError(f"anchor plate {cfg['anchor']} is not in plates ({format_plates(cfg['plates'])})")
    rule = str(cfg["content"]["rule"]).lower()
    if rule == "color":
        rule = "colour"
    if rule not in ("colour", "frame"):
        raise AtlasError(f"content.rule: expected \"colour\" or \"frame\", got {cfg['content']['rule']!r}")
    cfg["content"]["rule"] = rule
    for key in ("frame_margin", "border"):
        cfg["page"][key] = four(cfg["page"][key], f"page.{key}")
    adjacency = []
    for pair in cfg["adjacency"]:
        if not (isinstance(pair, list) and len(pair) == 2 and all(isinstance(p, int) for p in pair)):
            raise AtlasError(f"adjacency: expected pairs like [13, 14], got {pair!r}")
        adjacency.append(tuple(pair))
    cfg["adjacency"] = adjacency
    overrides = {}
    if not isinstance(plate_tables, dict):
        raise AtlasError("plate: expected [plate.N] tables")
    for name, table in plate_tables.items():
        try:
            p = int(name)
        except ValueError:
            raise AtlasError(f"[plate.{name}]: plate tables are named by plate number") from None
        if p not in cfg["plates"]:
            warnings.append(f"[plate.{p}] is for a plate not in plates")
        o = {"scan": None, "frame": None, "add_content": [], "remove_content": []}
        for k, v in table.items():
            key = f"plate.{p}.{k}"
            if k == "scan":
                o["scan"] = str(v)
            elif k == "frame":
                o["frame"] = rect(v, key)
            elif k in ("add_content", "remove_content"):
                if not isinstance(v, list):
                    raise AtlasError(f"{key}: expected a list of [x0, y0, x1, y1]")
                o[k] = [rect(r, key) for r in v]
            else:
                warnings.append(f"unknown config key {key}")
        overrides[p] = o
    cfg["plate"] = overrides
    return cfg, warnings


# ---------------------------------------------------------------- control files


def read_csv_rows(path, header):
    """Rows of a control CSV as (line number, fields), with comments removed.

    Returns (rows, problems). Text after '#' is a comment. The first
    non-comment line must be the header.
    """
    rows, problems = [], []
    if not path.exists():
        return rows, problems
    seen_header = False
    with path.open(newline="") as f:
        for lineno, line in enumerate(f, 1):
            text = line.split("#", 1)[0].strip()
            if not text:
                continue
            fields = [v.strip() for v in next(csv.reader([text]))]
            if not seen_header:
                if fields != header:
                    problems.append(f"{path.name}:{lineno}: expected header {','.join(header)}")
                seen_header = True
                continue
            rows.append((lineno, fields))
    return rows, problems


def load_controls(project):
    """Control points and lines plus the problems found reading them.

    points: {name: [(plate, x, y, lineno), ...]} in file order.
    lines: [(name, a, xa, ya, b, xb, yb, (nx, ny), lineno), ...].
    """
    errors, warnings = [], []
    points = {}
    path = project / POINTS_NAME
    rows, problems = read_csv_rows(path, POINTS_HEADER)
    errors += problems
    seen = {}
    for lineno, f in rows:
        where = f"{POINTS_NAME}:{lineno}"
        if len(f) != 4:
            errors.append(f"{where}: malformed row, expected point,plate,x,y")
            continue
        try:
            name, plate, x, y = f[0], int(f[1]), float(f[2]), float(f[3])
        except ValueError:
            errors.append(f"{where}: malformed row, plate must be an integer and x, y numbers")
            continue
        if not name:
            errors.append(f"{where}: malformed row, empty point name")
            continue
        if (name, plate) in seen:
            errors.append(f"{where}: duplicate row, point {name} on plate {plate} already at line {seen[name, plate]}")
            continue
        seen[name, plate] = lineno
        points.setdefault(name, []).append((plate, x, y, lineno))
    lines = []
    path = project / LINES_NAME
    rows, problems = read_csv_rows(path, LINES_HEADER)
    errors += problems
    names = {}
    for lineno, f in rows:
        where = f"{LINES_NAME}:{lineno}"
        if len(f) != 9:
            errors.append(f"{where}: malformed row, expected {','.join(LINES_HEADER)}")
            continue
        try:
            name, a, xa, ya, b, xb, yb, nx, ny = (f[0], int(f[1]), float(f[2]), float(f[3]), int(f[4]),
                                                 float(f[5]), float(f[6]), float(f[7]), float(f[8]))
        except ValueError:
            errors.append(f"{where}: malformed row, plates must be integers and the rest numbers")
            continue
        if name in names:
            errors.append(f"{where}: duplicate row, line {name} already at line {names[name]}")
            continue
        if a == b:
            errors.append(f"{where}: line {name} joins plate {a} to itself")
            continue
        norm = float(np.hypot(nx, ny))
        if abs(norm - 1) > 0.01:
            warnings.append(f"{where}: line {name} normal ({nx}, {ny}) is not a unit vector")
        names[name] = lineno
        lines.append((name, a, xa, ya, b, xb, yb, (nx, ny), lineno))
    return points, lines, errors, warnings


def check_controls(cfg, points, lines, exclude=()):
    """Errors and warnings about the control features against the config."""
    errors, warnings = [], []
    plates = set(cfg["plates"])
    for name, recs in points.items():
        for plate, _, _, lineno in recs:
            if plate not in plates:
                errors.append(f"{POINTS_NAME}:{lineno}: point {name} is on unknown plate {plate}")
        if len(recs) == 1:
            warnings.append(f"point {name} is seen only on plate {recs[0][0]}; the solve ignores it")
    for name, a, _, _, b, _, _, _, lineno in lines:
        for p in (a, b):
            if p not in plates:
                errors.append(f"{LINES_NAME}:{lineno}: line {name} is on unknown plate {p}")
    for a, b in cfg["adjacency"]:
        for p in (a, b):
            if p not in plates:
                errors.append(f"adjacency: seam {a}-{b} names unknown plate {p}")
    usable_points = {n: r for n, r in points.items() if n not in exclude and len(r) > 1}
    usable_lines = [ln for ln in lines if ln[0] not in exclude]
    if not usable_points and not usable_lines:
        return ["no control features: add shared points to control_points.csv "
                "(see panels and pick) before solving"], warnings
    edges = {}
    rows_per_plate = {p: 0 for p in plates}
    for recs in usable_points.values():
        ps = sorted({r[0] for r in recs})
        for pa, pb in itertools.combinations(ps, 2):
            edges.setdefault(pa, set()).add(pb)
            edges.setdefault(pb, set()).add(pa)
        for p in ps:
            if p in rows_per_plate:
                rows_per_plate[p] += 2
    for ln in usable_lines:
        edges.setdefault(ln[1], set()).add(ln[4])
        edges.setdefault(ln[4], set()).add(ln[1])
        for p in (ln[1], ln[4]):
            if p in rows_per_plate:
                rows_per_plate[p] += 1
    reached, todo = {cfg["anchor"]}, [cfg["anchor"]]
    while todo:
        for q in edges.get(todo.pop(), ()):
            if q not in reached:
                reached.add(q)
                todo.append(q)
    missing = sorted(plates - reached)
    if missing:
        errors.append(f"plates not connected to anchor {cfg['anchor']} by control features: "
                      f"{', '.join(map(str, missing))}")
    for p in sorted(plates):
        if p != cfg["anchor"] and p in reached and rows_per_plate[p] < 4:
            warnings.append(f"plate {p} has only {rows_per_plate[p]} constraint rows; "
                            "add features so it has at least two shared points")
    linked = set()
    for recs in usable_points.values():
        ps = sorted({r[0] for r in recs})
        linked.update(itertools.combinations(ps, 2))
    linked.update(tuple(sorted((ln[1], ln[4]))) for ln in usable_lines)
    for a, b in cfg["adjacency"]:
        if tuple(sorted((a, b))) not in linked:
            warnings.append(f"seam {a}-{b} is unconstrained: no control point or line joins those plates")
    return errors, warnings


# ---------------------------------------------------------------- project


class Atlas:
    """One atlas project: config, scans and the fit files beside them."""

    def __init__(self, project):
        self.project = Path(project).resolve()
        path = self.project / CONFIG_NAME
        if not path.exists():
            raise AtlasError(f"no {CONFIG_NAME} in {self.project} (use --project DIR, or run init)")
        self.cfg, self.config_warnings = load_config(path)
        self.plates = self.cfg["plates"]
        self.anchor = self.cfg["anchor"]
        scans = Path(self.cfg["scans"]["dir"]).expanduser()
        self.scans = scans if scans.is_absolute() else self.project / scans
        self._small = {}
        self._shape = {}
        self._frame = {}
        self._edges = {}

    # ---- files

    def path(self, name):
        return self.project / name

    def debug_path(self, name):
        d = self.project / DEBUG_NAME
        d.mkdir(exist_ok=True)
        return d / name

    def override(self, plate):
        return self.cfg["plate"].get(plate, {"scan": None, "frame": None, "add_content": [], "remove_content": []})

    def scan_path(self, plate):
        if plate not in self.plates:
            raise AtlasError(f"plate {plate} is not in the config's plates ({format_plates(self.plates)})")
        explicit = self.override(plate)["scan"]
        if explicit:
            return self.scans / explicit
        pattern = self.cfg["scans"]["pattern"]
        if not pattern:
            raise AtlasError(f"plate {plate}: no scans.pattern and no [plate.{plate}] scan entry")
        try:
            name = pattern.format(n=plate + int(self.cfg["scans"]["offset"]))
        except (KeyError, IndexError, ValueError) as e:
            raise AtlasError(f"scans.pattern {pattern!r}: use {{n}} for the scan number ({e})") from None
        return self.scans / name

    def image(self, plate, flags=cv2.IMREAD_COLOR):
        path = self.scan_path(plate)
        if not path.exists():
            raise AtlasError(f"plate {plate}: scan not found: {path}")
        img = cv2.imread(str(path), flags)
        if img is None:
            raise AtlasError(f"plate {plate}: cannot read scan {path}")
        self._shape[plate] = img.shape[:2]
        return img

    def small(self, plate):
        """Colour copy at SMALL scale, cached."""
        if plate not in self._small:
            img = self.image(plate)
            self._small[plate] = cv2.resize(img, None, fx=SMALL, fy=SMALL, interpolation=cv2.INTER_AREA)
        return self._small[plate]

    def shape(self, plate):
        if plate not in self._shape:
            self.small(plate)
        return self._shape[plate]

    # ---- fit files

    def load_fit(self, corrections=True):
        path = self.path(TRANSFORMS_NAME)
        if not path.exists():
            raise AtlasError(f"no {TRANSFORMS_NAME} in {self.project}: run solve first")
        T = {int(k): np.array(v, float) for k, v in json.loads(path.read_text()).items()}
        C = {}
        cpath = self.path(CORRECTIONS_NAME)
        if corrections and cpath.exists():
            C = {int(k): v for k, v in json.loads(cpath.read_text()).items()}
        return T, C

    # ---- page geometry

    def book_edges(self, plate, frac=0.25, min_run=3):
        """Inner limits of brown book-edge bands, (x0, y0, x1, y1) in full-res pixels.

        A band is a run of at least min_run low-resolution rows (or columns)
        that are more than frac brown, within 15 percent of the page edge. The
        run length keeps out single rows where coloured fills meet the black
        frame line and blend to a dark red. A side with no band gets the
        image border.
        """
        if plate in self._edges:
            return self._edges[plate]
        hsv = cv2.cvtColor(self.small(plate), cv2.COLOR_BGR2HSV)
        hue, sat, val = hsv[..., 0], hsv[..., 1], hsv[..., 2]
        brown = ((val < 150) & (sat > 60) & ((hue < 25) | (hue > 160))).astype(np.float32)
        h, w = brown.shape
        rows, cols = brown.mean(axis=1), brown.mean(axis=0)

        def inner(profile, lo, hi, from_end):
            on = np.concatenate([[False], profile[int(lo):int(hi)] > frac, [False]])
            starts = np.nonzero(on[1:] & ~on[:-1])[0]
            ends = np.nonzero(~on[1:] & on[:-1])[0]  # exclusive
            runs = [(a + int(lo), b - 1 + int(lo)) for a, b in zip(starts, ends) if b - a >= min_run]
            if not runs:
                return None
            return min(a for a, _ in runs) if from_end else max(b for _, b in runs)

        y1 = inner(rows, 0.85 * h, h, True)
        y0 = inner(rows, 0, 0.15 * h, False)
        x1 = inner(cols, 0.85 * w, w, True)
        x0 = inner(cols, 0, 0.15 * w, False)
        H, W = self.shape(plate)
        out = (0 if x0 is None else int((x0 + 1) / SMALL), 0 if y0 is None else int((y0 + 1) / SMALL),
               W if x1 is None else int(x1 / SMALL), H if y1 is None else int(y1 / SMALL))
        self._edges[plate] = out
        return out

    def frame_box(self, plate):
        """The printed frame, (x0, y0, x1, y1) in full-res pixels.

        Found as the strongest row or column of dark, unsaturated ink in a band
        near each page edge, searched only inside the book edges. A manual
        frame in [plate.N] replaces the detection.
        """
        if plate in self._frame:
            return self._frame[plate]
        manual = self.override(plate)["frame"]
        if manual:
            self._frame[plate] = tuple(int(v) for v in manual)
            return self._frame[plate]
        small = self.small(plate)
        hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        fc = self.cfg["frame"]
        dark = ((gray < fc["max_value"]) & (hsv[..., 1] < fc["max_saturation"])).astype(np.float32)
        h, w = dark.shape
        cols, rows = dark.sum(axis=0), dark.sum(axis=1)
        ex0, ey0, ex1, ey1 = (v * SMALL for v in self.book_edges(plate))

        def peak(profile, lo, hi, lim_lo, lim_hi):
            a, b = int(max(lo, lim_lo)), int(min(hi, lim_hi))
            if b - a < 2:
                a, b = int(lo), int(hi)
            return a + int(np.argmax(profile[a:b]))

        x0 = peak(cols, 0.02 * w, 0.12 * w, ex0 + 1, ex1)
        x1 = peak(cols, 0.88 * w, 0.98 * w, ex0 + 1, ex1)
        y0 = peak(rows, 0.03 * h, 0.15 * h, ey0 + 1, ey1)
        y1 = peak(rows, 0.85 * h, 0.98 * h, ey0 + 1, ey1)
        self._frame[plate] = tuple(int(v / SMALL) for v in (x0, y0, x1, y1))
        return self._frame[plate]

    def page_rect(self, plate):
        """Usable page area: around the frame, inside the book edges and border."""
        h, w = self.shape(plate)
        x0, y0, x1, y1 = self.frame_box(plate)
        ml, mt, mr, mb = self.cfg["page"]["frame_margin"]
        bl, bt, br, bb = self.cfg["page"]["border"]
        inset = self.cfg["page"]["book_edge_inset"]
        ex0, ey0, ex1, ey1 = self.book_edges(plate)
        xa = max(x0 - ml, bl, ex0 + inset)
        ya = max(y0 - mt, bt, ey0 + inset)
        xb = min(x1 + mr, w - br, ex1 - inset)
        yb = min(y1 + mb, h - bb, ey1 - inset)
        return tuple(int(v) for v in (xa, ya, xb, yb))

    def rect_mask(self, plate, r, s):
        h, w = self.shape(plate)
        m = np.zeros((int(round(h * s)), int(round(w * s))), np.uint8)
        x0, y0, x1, y1 = (int(v * s) for v in r)
        m[max(y0, 0):max(y1, 0), max(x0, 0):max(x1, 0)] = 255
        return m

    def frame_interior(self, plate, s, inset):
        x0, y0, x1, y1 = self.frame_box(plate)
        return self.rect_mask(plate, (x0 + inset, y0 + inset, x1 - inset, y1 - inset), s)

    def content_mask(self, plate, s=CONTENT_SCALE):
        """Region a plate maps itself, at scale s, uint8 0/255.

        colour rule: coloured fills inside the frame, streets between blocks
        bridged by a closing, enclosed holes (unshaded parks) filled.
        frame rule: the whole frame interior. Overrides apply last.
        """
        cc = self.cfg["content"]
        inner = self.frame_interior(plate, s, 15)
        if cc["rule"] == "frame":
            m = inner.copy()
        else:
            img = cv2.resize(self.small(plate), (inner.shape[1], inner.shape[0]), interpolation=cv2.INTER_AREA)
            hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
            m = ((hsv[..., 1] > cc["min_saturation"]) & (hsv[..., 2] > cc["min_value"])).astype(np.uint8) * 255
            m = cv2.morphologyEx(m, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
            m &= inner
            k = max(3, int(2 * cc["close_px"] * s)) | 1
            m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
            m &= inner
            m = fill_holes(m)
        o = self.override(plate)
        for value, rects in ((255, o["add_content"]), (0, o["remove_content"])):
            for x0, y0, x1, y1 in rects:
                cv2.rectangle(m, (int(x0 * s), int(y0 * s)), (int(x1 * s), int(y1 * s)), value, -1)
        return m


def fill_holes(m):
    """Fill regions of 0 in a 0/255 mask that are not connected to the border."""
    h, w = m.shape
    ff = np.zeros((h + 2, w + 2), np.uint8)
    inv = m.copy()
    cv2.floodFill(inv, ff, (0, 0), 255)
    return m | cv2.bitwise_not(inv)


# ---------------------------------------------------------------- geometry


def to3(m):
    return np.vstack([m, [0, 0, 1]])


def apply(T, X):
    """Apply a 2x3 affine to points X (N x 2)."""
    X = np.asarray(X, float).reshape(-1, 2)
    return X @ T[:, :2].T + T[:, 2]


def inverse(T):
    return cv2.invertAffineTransform(np.asarray(T, float))


def describe(m):
    sv = np.linalg.svd(m[:, :2], compute_uv=False)
    scale = float(np.sqrt(sv[0] * sv[1]))
    aniso = float(sv[0] / sv[1])
    ang = float(np.degrees(np.arctan2(m[1, 0], m[0, 0])))
    return scale, ang, aniso


# ---------------------------------------------------------------- alignment


def point_pairs(points, exclude=()):
    """All pairwise correspondences implied by the control points."""
    out = []
    for name in sorted(points):
        if name in exclude:
            continue
        recs = [(p, x, y) for p, x, y, _ in points[name]]
        for (pa, xa, ya), (pb, xb, yb) in itertools.combinations(recs, 2):
            out.append((name, pa, xa, ya, pb, xb, yb))
    return out


def line_pairs(lines, exclude=()):
    return [ln[:8] for ln in lines if ln[0] not in exclude]


def solve_pairs(pairs, anchor, affine_weight):
    """Least-squares transform per plate so paired points and street lines coincide.

    pairs: (name, pa, xa, ya, pb, xb, yb) for points, with a trailing unit
    normal (nx, ny) for street lines, which constrain only the offset along it.
    affine_weight 0: pure similarity, unknowns (a, b, tx, ty) with
    T = [[a, -b, tx], [b, a, ty]]. Otherwise an affine [[a, b, tx], [c, d, ty]]
    with soft rows w*(a - d) = 0 and w*(b + c) = 0 pulling it toward a
    similarity. The anchor is fixed to the identity.
    Returns (transforms, [((label, pa, pb), residual), ...]).
    """
    plates = sorted({p[1] for p in pairs} | {p[4] for p in pairs})
    idx = {p: k for k, p in enumerate(p for p in plates if p != anchor)}
    nu = 4 if not affine_weight else 6
    N = nu * len(idx)

    def component_rows(pa, xa, ya, pb, xb, yb):
        out = []
        for comp in (0, 1):
            row = np.zeros(N)
            c = 0.0
            for plate, x, y, sign in ((pa, xa, ya, 1), (pb, xb, yb, -1)):
                if nu == 4:
                    coef = np.array([x, -y, 1, 0] if comp == 0 else [y, x, 0, 1], float)
                else:
                    coef = np.array([x, y, 0, 0, 1, 0] if comp == 0 else [0, 0, x, y, 0, 1], float)
                if plate == anchor:
                    c -= sign * (x, y)[comp]
                else:
                    k = idx[plate]
                    row[nu * k:nu * k + nu] += sign * coef
            out.append((row, c))
        return out

    rows, rhs, groups = [], [], []
    for pr in pairs:
        (rx, cx), (ry, cy) = component_rows(*pr[1:7])
        if len(pr) == 8:
            nx, ny = pr[7]
            groups.append([len(rows)])
            rows.append(nx * rx + ny * ry)
            rhs.append(nx * cx + ny * cy)
        else:
            groups.append([len(rows), len(rows) + 1])
            rows += [rx, ry]
            rhs += [cx, cy]
    if nu == 6:
        for k in idx.values():
            for coefs in (((0, 1), (3, -1)), ((1, 1), (2, 1))):
                row = np.zeros(N)
                for j, v in coefs:
                    row[nu * k + j] = affine_weight * v
                rows.append(row)
                rhs.append(0.0)
    transforms = {anchor: np.array([[1.0, 0, 0], [0, 1.0, 0]])}
    if N == 0:
        return transforms, []
    A, r = np.array(rows), np.array(rhs)
    sol, *_ = np.linalg.lstsq(A, r, rcond=None)
    e = A @ sol - r
    resid = [float(np.linalg.norm(e[g])) for g in groups]
    for plate, k in idx.items():
        v = sol[nu * k:nu * k + nu]
        if nu == 4:
            a_, b_, tx, ty = v
            transforms[plate] = np.array([[a_, -b_, tx], [b_, a_, ty]])
        else:
            transforms[plate] = np.array([[v[0], v[1], v[4]], [v[2], v[3], v[5]]])
    return transforms, [((pr[0] + ("/line" if len(pr) == 8 else ""), pr[1], pr[4]), err)
                        for pr, err in zip(pairs, resid)]


def correction_anchors(points, lines, transforms, exclude=()):
    """Local corrections left after the global fit, as anchors per plate.

    A point seen on several plates pulls each copy to the mean of the copies'
    mosaic positions; a street line moves both copies halfway toward each
    other along its normal. Returns {plate: [(X, Y, dx, dy, name), ...]} in the
    mosaic frame: content a plate places at (X, Y) should move by (dx, dy).
    """
    anchors = {}
    for name in sorted(points):
        if name in exclude:
            continue
        pos = {p: apply(transforms[p], [x, y])[0] for p, x, y, _ in points[name] if p in transforms}
        if len(pos) < 2:
            continue
        mean = np.mean(list(pos.values()), axis=0)
        for p, X in pos.items():
            anchors.setdefault(p, []).append((*X, *(mean - X), name))
    for name, a, xa, ya, b, xb, yb, (nx, ny) in line_pairs(lines, exclude):
        if a not in transforms or b not in transforms:
            continue
        Xa = apply(transforms[a], [xa, ya])[0]
        Xb = apply(transforms[b], [xb, yb])[0]
        n = np.array([nx, ny])
        e = float(n @ (Xa - Xb)) * n
        anchors.setdefault(a, []).append((*Xa, *(-e / 2), name))
        anchors.setdefault(b, []).append((*Xb, *(e / 2), name))
    return anchors


def fit_corrections(anchors, sigma, ridge):
    """Gaussian RBF weights per plate so the displacement passes near each anchor."""
    out = {}
    for p in sorted(anchors):
        A = np.array([r[:4] for r in anchors[p]], float)
        P, D = A[:, :2], A[:, 2:]
        d2 = ((P[:, None, :] - P[None, :, :]) ** 2).sum(-1)
        K = np.exp(-d2 / (2 * sigma ** 2))
        w = np.linalg.solve(K + ridge * np.eye(len(P)), D)
        out[p] = {"pts": P.tolist(), "w": w.tolist(), "sigma": float(sigma)}
    return out


def displacement(corr, X):
    """Displacement (N x 2) of a plate's content at mosaic-frame points X (N x 2)."""
    X = np.asarray(X, np.float64).reshape(-1, 2)
    if not corr:
        return np.zeros_like(X)
    P, w, sg = np.array(corr["pts"]), np.array(corr["w"]), corr["sigma"]
    out = np.zeros_like(X)
    for i in range(0, len(X), 200000):
        x = X[i:i + 200000]
        k = np.exp(-((x[:, None, :] - P[None, :, :]) ** 2).sum(-1) / (2 * sg ** 2))
        out[i:i + 200000] = k @ w
    return out


def corrected(T, C, plate, xy):
    """Mosaic position of plate pixels xy after the global fit and local correction."""
    X = apply(T[plate], xy)
    return X + displacement(C.get(plate), X)


# ---------------------------------------------------------------- compositing


def label_map(atlas, T, plates, S_lab, size):
    """For each label pixel, 1 + index into plates of the plate whose content is nearest.

    S_lab maps mosaic-frame points to label pixels (a uniform scale and shift).
    Distance is to the plate's own content; pixels outside its frame are
    penalised so titles and frame lines give way; pixels outside its page mask
    are never taken. 0 means no plate.
    """
    W, H = size
    best = np.full((H, W), np.inf, np.float32)
    lab = np.zeros((H, W), np.uint8)
    pen = atlas.cfg["render"]["outside_penalty"] * float(np.hypot(S_lab[0, 0], S_lab[1, 0]))
    s = CONTENT_SCALE
    for i, p in enumerate(plates, 1):
        cm = atlas.content_mask(p, s)
        pm = atlas.rect_mask(p, atlas.page_rect(p), s)
        fi = atlas.frame_interior(p, s, 25)
        A = (to3(S_lab) @ to3(T[p]) @ np.diag([1 / s, 1 / s, 1]))[:2]
        wc = cv2.warpAffine(cm, A, (W, H), flags=cv2.INTER_NEAREST)
        wp = cv2.warpAffine(pm, A, (W, H), flags=cv2.INTER_NEAREST)
        wi = cv2.warpAffine(fi, A, (W, H), flags=cv2.INTER_NEAREST)
        dist = cv2.distanceTransform(255 - wc, cv2.DIST_L2, 5)
        dist[wi == 0] += pen
        dist[wp == 0] = np.inf
        upd = dist < best
        best[upd] = dist[upd]
        lab[upd] = i
    return lab


def output_labels(atlas, T, plates, S_out, size, pad=2000.0):
    """Label (1 + plate index, 0 = none) for every pixel of an output view.

    S_out maps mosaic-frame points to output pixels. The label map is built at
    the configured label resolution over the view plus `pad` mosaic pixels, so
    content just outside the view still counts.
    """
    W, H = size
    z = float(np.hypot(S_out[0, 0], S_out[1, 0]))
    ls = min(z, atlas.cfg["render"]["label_resolution"])
    corners = apply(inverse(S_out), [[0, 0], [W, 0], [0, H], [W, H]])
    mn, mx = corners.min(axis=0) - pad, corners.max(axis=0) + pad
    S_lab = np.array([[ls, 0, -mn[0] * ls], [0, ls, -mn[1] * ls]])
    Wl, Hl = int(np.ceil((mx[0] - mn[0]) * ls)), int(np.ceil((mx[1] - mn[1]) * ls))
    lab = label_map(atlas, T, plates, S_lab, (Wl, Hl))
    A = (to3(S_lab) @ np.linalg.inv(to3(S_out)))[:2]  # output px -> label px
    return cv2.warpAffine(lab, A, (W, H), flags=cv2.INTER_NEAREST | cv2.WARP_INVERSE_MAP)


def warp_plate(atlas, T, C, p, S, img, img_scale, size, step=8):
    """Place one plate into an output view with its global fit plus its local correction.

    S maps the mosaic frame to output pixels; img is the plate's scan shrunk
    by img_scale. Returns (image, page mask, (x0, y0)) for the plate's
    bounding box in the output.
    """
    W, H = size
    h0, w0 = atlas.shape(p)
    Mp = (to3(S) @ to3(T[p]))[:2]
    c = apply(Mp, [[0, 0], [w0, 0], [0, h0], [w0, h0]])
    x0, y0 = max(0, int(c[:, 0].min()) - 20), max(0, int(c[:, 1].min()) - 20)
    x1, y1 = min(W, int(c[:, 0].max()) + 20), min(H, int(c[:, 1].max()) + 20)
    bw, bh = x1 - x0, y1 - y0
    if bw <= 0 or bh <= 0:
        return None, None, (0, 0)
    # The smooth correction is evaluated on a coarse grid and upsampled; the
    # affine part is exact per pixel.
    gx, gy = np.arange(x0, x1 + step, step), np.arange(y0, y1 + step, step)
    U = np.stack(np.meshgrid(gx, gy), -1).reshape(-1, 2).astype(np.float64)
    d = displacement(C.get(p), apply(inverse(S), U)).reshape(len(gy), len(gx), 2).astype(np.float32)
    d = cv2.resize(d, (len(gx) * step, len(gy) * step), interpolation=cv2.INTER_LINEAR)[:bh, :bw]
    Ainv = inverse(Mp) * img_scale  # output px -> shrunk plate px
    J = inverse(T[p])[:, :2] * img_scale  # mosaic-frame displacement -> shrunk plate px
    ux = np.arange(x0, x1, dtype=np.float32)[None, :]
    uy = np.arange(y0, y1, dtype=np.float32)[:, None]
    mapx = (Ainv[0, 0] * ux + Ainv[0, 1] * uy + Ainv[0, 2]) - (J[0, 0] * d[..., 0] + J[0, 1] * d[..., 1])
    mapy = (Ainv[1, 0] * ux + Ainv[1, 1] * uy + Ainv[1, 2]) - (J[1, 0] * d[..., 0] + J[1, 1] * d[..., 1])
    mapx, mapy = mapx.astype(np.float32), mapy.astype(np.float32)
    mask = atlas.rect_mask(p, atlas.page_rect(p), img_scale)
    mask = mask[:img.shape[0], :img.shape[1]]
    w = cv2.remap(img, mapx, mapy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=(255, 255, 255))
    wm = cv2.remap(mask, mapx, mapy, cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT, borderValue=0) > 0
    return w, wm, (x0, y0)


def plate_bounds(atlas, T, p):
    """Mosaic-frame bounding box (global fit) of a plate's page area."""
    x0, y0, x1, y1 = atlas.page_rect(p)
    c = apply(T[p], [[x0, y0], [x1, y0], [x0, y1], [x1, y1]])
    return c.min(axis=0), c.max(axis=0)


def composite(atlas, T, C, plates, S, size, log=None):
    """Composite the plates into an output view; returns (image, labels)."""
    W, H = size
    z = float(np.hypot(S[0, 0], S[1, 0]))
    corners = apply(inverse(S), [[0, 0], [W, 0], [0, H], [W, H]])
    vmn, vmx = corners.min(axis=0), corners.max(axis=0)
    margin = 100 + max((np.abs(np.array(c["w"])).sum() for c in C.values()), default=0)
    plates = [p for p in plates
              if np.all(plate_bounds(atlas, T, p)[0] < vmx + margin) and np.all(plate_bounds(atlas, T, p)[1] > vmn - margin)]
    lab = output_labels(atlas, T, plates, S, size)
    if log:
        log("  label map done")
    out = np.full((H, W, 3), 255, np.uint8)
    img_scale = min(1.0, z)
    for i, p in enumerate(plates, 1):
        img = atlas.image(p)
        if img_scale < 1:
            img = cv2.resize(img, None, fx=img_scale, fy=img_scale, interpolation=cv2.INTER_AREA)
        w, wm, (x0, y0) = warp_plate(atlas, T, C, p, S, img, img_scale, size)
        del img
        if w is None:
            continue
        bh, bw = wm.shape
        o = out[y0:y0 + bh, x0:x0 + bw]
        sel = wm & (lab[y0:y0 + bh, x0:x0 + bw] == i)
        o[sel] = w[sel]
        del w, wm
        if log:
            log(f"  placed plate {p}")
    return out, lab, plates


def mosaic_view(atlas, T, plates, scale):
    """Output transform and size covering the plates' frames, with a 50 px pad."""
    corners = []
    for p in plates:
        x0, y0, x1, y1 = atlas.frame_box(p)
        corners.append(apply(T[p], [[x0, y0], [x1, y0], [x0, y1], [x1, y1]]))
    allc = np.vstack(corners)
    pad = 50
    mn, mx = allc.min(axis=0) - pad, allc.max(axis=0) + pad
    S = np.array([[scale, 0, -mn[0] * scale], [0, scale, -mn[1] * scale]])
    W = int(np.ceil((mx[0] - mn[0]) * scale))
    H = int(np.ceil((mx[1] - mn[1]) * scale))
    return S, (W, H), mn


# ---------------------------------------------------------------- drawing helpers


def window(x, y, half, zoom):
    n = int(2 * half * zoom)
    S = np.array([[zoom, 0, -(x - half) * zoom], [0, zoom, -(y - half) * zoom]])
    return S, n


def draw_grid(img, x, y, half, zoom, step):
    n = img.shape[0]
    if step <= 0:
        return
    lo_x, lo_y = x - half, y - half
    for g in range(int(lo_x // step * step + step), int(x + half), step):
        u = int(round((g - lo_x) * zoom))
        cv2.line(img, (u, 0), (u, n), (0, 170, 0), 1)
        if g % (2 * step) == 0:
            cv2.putText(img, str(g), (u + 2, 14), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 90, 0), 1)
    for g in range(int(lo_y // step * step + step), int(y + half), step):
        v = int(round((g - lo_y) * zoom))
        cv2.line(img, (0, v), (img.shape[1], v), (0, 170, 0), 1)
        if g % (2 * step) == 0:
            cv2.putText(img, str(g), (2, v - 2), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 90, 0), 1)


def fmt(v):
    return f"{v:g}"


# ---------------------------------------------------------------- commands


def project_of(args):
    return Path(args.project).expanduser() if args.project else Path.cwd()


def cmd_init(args):
    dest = Path(args.dir).expanduser().resolve()
    dest.mkdir(parents=True, exist_ok=True)
    for name in (CONFIG_NAME, POINTS_NAME, LINES_NAME):
        target = dest / name
        if target.exists():
            print(f"kept     {target} (already exists)")
        else:
            shutil.copyfile(TEMPLATES / name, target)
            print(f"created  {target}")
    print(f"next: edit {dest / CONFIG_NAME} (plates, anchor, scans, adjacency), then run validate")
    return 0


def gather_checks(atlas, exclude=()):
    points, lines, errors, warnings = load_controls(atlas.project)
    e2, w2 = check_controls(atlas.cfg, points, lines, exclude)
    return points, lines, errors + e2, atlas.config_warnings + warnings + w2


def report_checks(errors, warnings):
    for w in warnings:
        print(f"warning: {w}")
    for e in errors:
        print(f"error: {e}")


def cmd_validate(args):
    atlas = Atlas(project_of(args))
    points, lines, errors, warnings = gather_checks(atlas)
    nrows = sum(len(r) for r in points.values())
    print(f"atlas {atlas.project}: plates {format_plates(atlas.plates)} ({len(atlas.plates)}), "
          f"anchor {atlas.anchor}")
    print(f"control points: {len(points)} features in {nrows} rows; control lines: {len(lines)}; "
          f"seams listed: {len(atlas.cfg['adjacency'])}")
    report_checks(errors, warnings)
    print(f"{len(errors)} errors, {len(warnings)} warnings" if errors or warnings else "ok")
    return 1 if errors else 0


def cmd_solve(args):
    atlas = Atlas(project_of(args))
    exclude = {v.strip() for v in args.exclude.split(",")} if args.exclude else set()
    points, lines, errors, warnings = gather_checks(atlas, exclude)
    report_checks(errors, warnings)
    if errors:
        print("solve stopped: fix the errors above (see validate)")
        return 1
    unknown = exclude - set(points) - {ln[0] for ln in lines}
    for name in sorted(unknown):
        print(f"warning: --exclude {name}: no such feature")
    fit = atlas.cfg["fit"]
    weight = fit["affine_weight"] if args.affine_weight is None else args.affine_weight
    pairs = point_pairs(points, exclude) + line_pairs(lines, exclude)
    T, resids = solve_pairs(pairs, atlas.anchor, weight)
    print("global fit residuals (px, mosaic frame, before local corrections), worst first:")
    for (name, pa, pb), e in sorted(resids, key=lambda t: -t[1])[:args.show]:
        flag = "  <--" if e > RESIDUAL_FLAG else ""
        print(f"  {e:6.1f}  {name:28s} {pa:>3}-{pb:<3}{flag}")
    e = np.array([r for _, r in resids])
    print(f"rms {np.sqrt((e ** 2).mean()):.1f}  max {e.max():.1f}  n {len(e)}")
    print("plates (global fit):")
    for p in sorted(T):
        scale, ang, aniso = describe(T[p])
        flags = []
        if abs(scale - 1) > SCALE_TOL:
            flags.append("scale")
        if aniso > ANISO_TOL:
            flags.append("anisotropy")
        note = f"  <-- check {' and '.join(flags)}" if flags else ""
        print(f"  plate {p:>3}: scale {scale:.3f} rot {ang:7.2f} aniso {aniso:.3f} "
              f"t ({T[p][0, 2]:.0f},{T[p][1, 2]:.0f}){note}")
    atlas.path(TRANSFORMS_NAME).write_text(
        json.dumps({str(k): T[k].tolist() for k in sorted(T)}, indent=1) + "\n")
    if args.no_corrections:
        C = {}
        print("local corrections: off")
    else:
        anchors = correction_anchors(points, lines, T, exclude)
        C = fit_corrections(anchors, fit["correction_radius"], fit["correction_ridge"])
        big, big_name, big_plate = 0.0, "", None
        for p, rows in anchors.items():
            for r in rows:
                m = float(np.hypot(r[2], r[3]))
                if m > big:
                    big, big_name, big_plate = m, r[4], p
        n = sum(len(c["pts"]) for c in C.values())
        print(f"local corrections: {n} anchors, largest {big:.1f} px"
              + (f" ({big_name} on plate {big_plate})" if big_name else ""))
        if big > BIG_CORRECTION:
            print(f"warning: correction above {BIG_CORRECTION:.0f} px at {big_name}: check that feature in panels "
                  "before trusting it")
        after = []
        for name in sorted(points):
            if name in exclude:
                continue
            pos = [corrected(T, C, p, [x, y])[0] for p, x, y, _ in points[name] if p in T]
            if len(pos) > 1:
                after.append(max(np.linalg.norm(a - b) for a, b in itertools.combinations(pos, 2)))
        for name, a, xa, ya, b, xb, yb, n_ in line_pairs(lines, exclude):
            d = corrected(T, C, a, [xa, ya])[0] - corrected(T, C, b, [xb, yb])[0]
            after.append(abs(float(np.dot(n_, d))))
        if after:
            print(f"after corrections: worst disagreement {max(after):.1f} px")
    atlas.path(CORRECTIONS_NAME).write_text(json.dumps({str(k): C[k] for k in sorted(C)}) + "\n")
    print(f"wrote {atlas.path(TRANSFORMS_NAME)} and {atlas.path(CORRECTIONS_NAME)}")
    return 0


def resolve_plates(atlas, T, spec):
    plates = atlas.plates if not spec else parse_plates(spec)
    unknown = [p for p in plates if p not in atlas.plates]
    if unknown:
        raise AtlasError(f"plates {format_plates(unknown)} are not in the config")
    unsolved = [p for p in plates if p not in T]
    if spec and unsolved:
        raise AtlasError(f"plates {format_plates(unsolved)} have no transform: run solve")
    return [p for p in plates if p in T]


def cmd_render(args):
    atlas = Atlas(project_of(args))
    rc = atlas.cfg["render"]
    T, C = atlas.load_fit(corrections=not args.no_corrections)
    plates = resolve_plates(atlas, T, args.plates)
    scale = rc["scale"] if args.scale is None else args.scale
    quality = rc["quality"] if args.quality is None else args.quality
    out_path = Path(args.out or rc["out"]).expanduser()
    if not out_path.is_absolute():
        out_path = atlas.project / out_path
    S, size, origin = mosaic_view(atlas, T, plates, scale)
    print(f"mosaic {size[0]}x{size[1]} at scale {fmt(scale)}, plates {format_plates(plates)}"
          + (", without local corrections" if args.no_corrections else ""))
    out, _, _ = composite(atlas, T, C, plates, S, size, log=print)
    if args.labels:
        for p in plates:
            x0, y0, x1, y1 = atlas.frame_box(p)
            c = apply(S @ to3(T[p]), [(x0 + x1) / 2, (y0 + y1) / 2])[0]
            font = (x1 - x0) * scale / 150  # text about a tenth of the frame width
            cv2.putText(out, str(p), (int(c[0]), int(c[1])), cv2.FONT_HERSHEY_SIMPLEX,
                        font, (0, 0, 255), max(2, int(2 * font)))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    params = [cv2.IMWRITE_JPEG_QUALITY, int(quality)] if out_path.suffix.lower() in (".jpg", ".jpeg") else []
    if not cv2.imwrite(str(out_path), out, params):
        raise AtlasError(f"cannot write {out_path}")
    meta = {"scale": scale, "origin": [float(origin[0]), float(origin[1])], "size": list(size),
            "plates": plates, "corrections": not args.no_corrections,
            "note": "output pixel = scale * (mosaic-frame point - origin)"}
    out_path.with_suffix(".json").write_text(json.dumps(meta, indent=1) + "\n")
    print(f"wrote {out_path}")
    return 0


def cmd_panels(args):
    atlas = Atlas(project_of(args))
    if args.raw:
        # Each plate's own scan pixels: for reading seed features before any solve.
        plates = [p for p in args.plates if atlas.scan_path(p)]
        T = {p: np.array([[1.0, 0, 0], [0, 1.0, 0]]) for p in plates}
    else:
        T, _ = atlas.load_fit(corrections=False)
        plates = resolve_plates(atlas, T, ",".join(map(str, args.plates)))
    S, n = window(args.x, args.y, args.half, args.zoom)
    panels = []
    for p in plates:
        w = cv2.warpAffine(atlas.image(p), (to3(S) @ to3(T[p]))[:2], (n, n), flags=cv2.INTER_AREA,
                           borderValue=(255, 255, 255))
        draw_grid(w, args.x, args.y, args.half, args.zoom, args.grid)
        tag = f"plate {p} scan px" if args.raw else f"plate {p}"
        cv2.putText(w, tag, (max(2, n - 10 - 11 * len(tag)), n - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 255), 2)
        cv2.rectangle(w, (0, 0), (n - 1, n - 1), (0, 0, 0), 1)
        panels.append(w)
    kind = "panels-raw" if args.raw else "panels"
    fn = atlas.debug_path(f"{kind}-{'-'.join(map(str, plates))}-{fmt(args.x)}-{fmt(args.y)}-h{fmt(args.half)}.jpg")
    cv2.imwrite(str(fn), np.hstack(panels))
    print(fn)
    return 0


PALETTE = [(0, 0, 230), (230, 0, 0), (0, 160, 0), (200, 0, 200), (0, 140, 230), (160, 120, 0)]


def cmd_seam_composite(args):
    atlas = Atlas(project_of(args))
    T, C = atlas.load_fit(corrections=not args.no_corrections)
    plates = resolve_plates(atlas, T, ",".join(map(str, args.plates)) if args.plates else None)
    S, n = window(args.x, args.y, args.half, args.zoom)
    out, lab, used = composite(atlas, T, C, plates, S, (n, n))
    draw_grid(out, args.x, args.y, args.half, args.zoom, args.grid)
    edge = np.zeros(lab.shape, bool)
    edge[:, :-1] |= lab[:, :-1] != lab[:, 1:]
    edge[:-1, :] |= lab[:-1, :] != lab[1:, :]
    edge = cv2.dilate(edge.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    out[edge] = (0, 0, 255)
    for i, p in enumerate(used, 1):
        region = (lab == i).astype(np.uint8)
        if not region.any():
            continue
        region[0, :] = region[-1, :] = region[:, 0] = region[:, -1] = 0  # keep labels off the window edge
        dist = cv2.distanceTransform(region, cv2.DIST_L2, 5)
        v, u = np.unravel_index(int(np.argmax(dist)), dist.shape)
        color = PALETTE[i % len(PALETTE)]
        cv2.putText(out, str(p), (int(u) - 15, int(v) + 15), cv2.FONT_HERSHEY_SIMPLEX, 1.6, (255, 255, 255), 9)
        cv2.putText(out, str(p), (int(u) - 15, int(v) + 15), cv2.FONT_HERSHEY_SIMPLEX, 1.6, color, 4)
    tag = "-".join(map(str, plates)) if args.plates else "all"
    fn = atlas.debug_path(f"seam-{tag}-{fmt(args.x)}-{fmt(args.y)}-h{fmt(args.half)}.jpg")
    cv2.imwrite(str(fn), out)
    print(fn)
    return 0


def dark_peaks(darkness, min_dark, radius=3):
    """Sub-pixel positions of dark lines in a 1-D darkness profile.

    A line is a local maximum at least min_dark deep; its position is the
    darkness-weighted centroid of the pixels around it above half its depth,
    so a flat-topped (thick) line is placed at its middle.
    """
    out = []
    n = len(darkness)
    for i in range(1, n - 1):
        v = darkness[i]
        if v < min_dark:
            continue
        lo, hi = max(0, i - radius), min(n, i + radius + 1)
        if v < darkness[lo:hi].max() or v <= darkness[i - 1] or v < darkness[i + 1]:
            continue
        a, b = i, i
        while a > 0 and i - a < 4 * radius and darkness[a - 1] >= v / 2:
            a -= 1
        while b < n - 1 and b - i < 4 * radius and darkness[b + 1] >= v / 2:
            b += 1
        w = darkness[a:b + 1]
        out.append(float(np.dot(np.arange(a, b + 1), w) / w.sum()))
    return out


def cmd_profile(args):
    atlas = Atlas(project_of(args))
    T, _ = atlas.load_fit(corrections=False)
    plates = resolve_plates(atlas, T, ",".join(map(str, args.plates)))
    t = np.arange(-args.half, args.half + 1, dtype=np.float64)
    off = np.arange(-args.width, args.width + 1, dtype=np.float64)
    if args.axis == "h":
        X, Y = np.meshgrid(args.x + t, args.y + off)
        along, desc = args.x + t, f"x along y={fmt(args.y)}"
    else:
        X, Y = np.meshgrid(args.x + off, args.y + t)
        X, Y = X.T, Y.T
        along, desc = args.y + t, f"y along x={fmt(args.x)}"
    print(f"dark lines ({desc}, mosaic frame, global fit):")
    profiles = []
    for p in plates:
        q = apply(inverse(T[p]), np.stack([X.ravel(), Y.ravel()], -1)).astype(np.float32)
        g = atlas.image(p, cv2.IMREAD_GRAYSCALE)
        vals = cv2.remap(g, q[:, 0].reshape(X.shape), q[:, 1].reshape(X.shape), cv2.INTER_LINEAR,
                         borderMode=cv2.BORDER_CONSTANT, borderValue=255)
        darkness = 255.0 - vals.astype(np.float64).mean(axis=0)
        profiles.append(darkness)
        pk = [along[0] + v for v in dark_peaks(darkness, args.min_dark)]
        print(f"  plate {p:>3}: " + (" ".join(f"{v:.1f}" for v in pk) if pk else "(none)"))
    if len(plates) > 1:
        a = profiles[0] - profiles[0].mean()
        lim = max(1, len(t) // 3)
        for p, prof in zip(plates[1:], profiles[1:]):
            b = prof - prof.mean()
            best, shift = -np.inf, 0
            for s in range(-lim, lim + 1):
                if s >= 0:
                    v = float(np.dot(a[:len(a) - s], b[s:]))
                else:
                    v = float(np.dot(a[-s:], b[:len(b) + s]))
                if v > best:
                    best, shift = v, s
            print(f"  plate {p} vs {plates[0]}: best shift {shift:+d} px along the transect")
    return 0


def check_pick_plates(atlas, T, plates):
    for p in plates:
        if p not in atlas.plates:
            raise AtlasError(f"unknown plate {p}: not in the config's plates ({format_plates(atlas.plates)}); "
                             "nothing written")
        if p not in T:
            raise AtlasError(f"plate {p} has no transform yet: run solve; nothing written")


def append_rows(path, preamble, rows):
    new = not path.exists() or not path.read_text().strip()
    text = path.read_text() if path.exists() else ""
    with path.open("a") as f:
        if new:
            if text:
                f.write("\n" if not text.endswith("\n") else "")
            f.write(preamble)
        elif not text.endswith("\n"):
            f.write("\n")
        f.write("".join(r + "\n" for r in rows))


def cmd_pick(args):
    atlas = Atlas(project_of(args))
    T, _ = atlas.load_fit(corrections=False)
    v = args.spec
    if len(v) % 3 or not v:
        raise AtlasError("pick NAME P X Y [P X Y ...]: give plate, x, y for each plate; nothing written")
    try:
        trip = [(int(v[i]), float(v[i + 1]), float(v[i + 2])) for i in range(0, len(v), 3)]
    except ValueError:
        raise AtlasError("pick: plates must be integers and x, y numbers; nothing written") from None
    check_pick_plates(atlas, T, [p for p, _, _ in trip])
    if len({p for p, _, _ in trip}) != len(trip):
        raise AtlasError("pick: a plate is listed twice; nothing written")
    points, _, _, _ = load_controls(atlas.project)
    have = {r[0] for r in points.get(args.name, [])}
    clash = [p for p, _, _ in trip if p in have]
    if clash:
        raise AtlasError(f"point {args.name} is already recorded on plate(s) {format_plates(clash)}; "
                         f"edit {POINTS_NAME} or use another name; nothing written")
    rows = []
    for p, X, Y in trip:
        q = apply(inverse(T[p]), [X, Y])[0]
        rows.append(f"{args.name},{p},{q[0]:.0f},{q[1]:.0f}")
        print(f"{args.name}: plate {p} ({q[0]:.0f},{q[1]:.0f})")
    append_rows(atlas.path(POINTS_NAME), POINTS_PREAMBLE, rows)
    return 0


def cmd_line(args):
    atlas = Atlas(project_of(args))
    T, _ = atlas.load_fit(corrections=False)
    check_pick_plates(atlas, T, [args.a, args.b])
    if args.a == args.b:
        raise AtlasError("line: the two plates must differ; nothing written")
    _, lines, _, _ = load_controls(atlas.project)
    if any(ln[0] == args.name for ln in lines):
        raise AtlasError(f"line {args.name} already exists in {LINES_NAME}; nothing written")
    th = np.radians(args.angle)
    nx, ny = -np.sin(th), np.cos(th)
    qa = apply(inverse(T[args.a]), [args.x, args.y])[0]
    qb = apply(inverse(T[args.b]), [args.x + args.dx, args.y + args.dy])[0]
    row = f"{args.name},{args.a},{qa[0]:.0f},{qa[1]:.0f},{args.b},{qb[0]:.0f},{qb[1]:.0f},{nx:.4f},{ny:.4f}"
    append_rows(atlas.path(LINES_NAME), LINES_PREAMBLE, [row])
    off = args.dx * nx + args.dy * ny
    print(f"{args.name}: plate {args.a} ({qa[0]:.0f},{qa[1]:.0f}) ~ plate {args.b} ({qb[0]:.0f},{qb[1]:.0f}), "
          f"offset across street {off:+.1f} px")
    return 0


# ---------------------------------------------------------------- CLI


def build_parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--project", help="atlas project directory (default: current directory)")
    ap = argparse.ArgumentParser(
        prog="atlas_stitch.py", description=__doc__.split("\n\n")[0],
        epilog="Positions are in the mosaic frame (the anchor plate's pixels). "
               "See the skill's references/ for the workflow and config keys.")
    sub = ap.add_subparsers(dest="cmd", required=True, metavar="command")

    s = sub.add_parser("init", help="create a project directory from the templates")
    s.add_argument("dir", help="project directory to create or fill")

    sub.add_parser("validate", parents=[common], help="check atlas.toml and the control files")

    s = sub.add_parser("solve", parents=[common], help="fit the plates; write transforms.json and corrections.json")
    s.add_argument("--exclude", help="comma-separated feature names to leave out of this run")
    s.add_argument("--show", type=int, default=15, help="how many worst residuals to print (default 15)")
    s.add_argument("--no-corrections", action="store_true", help="global fit only, no local corrections")
    s.add_argument("--affine-weight", type=float, help="override fit.affine_weight (0 = pure similarity)")

    s = sub.add_parser("render", parents=[common], help="composite the mosaic")
    s.add_argument("--scale", type=float, help="fraction of scan resolution (default render.scale)")
    s.add_argument("--quality", type=int, help="JPEG quality (default render.quality)")
    s.add_argument("--out", help="output image, relative to the project (default render.out)")
    s.add_argument("--plates", help="subset of plates, e.g. 13-15 or 3,7,9")
    s.add_argument("--no-corrections", action="store_true", help="ignore local corrections")
    s.add_argument("--labels", action="store_true", help="write plate numbers on the mosaic")

    s = sub.add_parser("panels", parents=[common], help="the same window cut from each plate, side by side")
    s.add_argument("x", type=float)
    s.add_argument("y", type=float)
    s.add_argument("plates", type=int, nargs="+")
    s.add_argument("--half", type=float, default=200, help="half-size of the window, mosaic px (default 200)")
    s.add_argument("--zoom", type=float, default=1.0, help="output pixels per mosaic pixel (default 1)")
    s.add_argument("--grid", type=int, default=25, help="grid step, mosaic px (default 25)")
    s.add_argument("--raw", action="store_true",
                   help="cut from each plate's own scan pixels, no fit needed (for seeding before the first solve)")

    s = sub.add_parser("seam-composite", parents=[common],
                       help="the finished mosaic around a point with plate boundaries")
    s.add_argument("x", type=float)
    s.add_argument("y", type=float)
    s.add_argument("plates", type=int, nargs="*", help="plates to composite (default all)")
    s.add_argument("--half", type=float, default=400, help="half-size of the window, mosaic px (default 400)")
    s.add_argument("--zoom", type=float, default=1.0, help="output pixels per mosaic pixel (default 1)")
    s.add_argument("--grid", type=int, default=100, help="grid step, mosaic px; 0 for none (default 100)")
    s.add_argument("--no-corrections", action="store_true", help="ignore local corrections")

    s = sub.add_parser("profile", parents=[common], help="dark-line positions along a transect, per plate")
    s.add_argument("x", type=float)
    s.add_argument("y", type=float)
    s.add_argument("plates", type=int, nargs="+")
    s.add_argument("--axis", choices=["h", "v"], default="h",
                   help="h: horizontal transect (x varies), v: vertical (default h)")
    s.add_argument("--half", type=int, default=100, help="half-length of the transect, mosaic px (default 100)")
    s.add_argument("--width", type=int, default=3, help="average over +-width px across the transect (default 3)")
    s.add_argument("--min-dark", type=float, default=60, help="minimum darkness 0-255 of a line (default 60)")

    s = sub.add_parser("pick", parents=[common], help="record a feature seen on several plates")
    s.add_argument("name")
    s.add_argument("spec", nargs="+", metavar="P X Y", help="plate and mosaic-frame x y, repeated")

    s = sub.add_parser("line", parents=[common], help="record a street line drawn on two plates")
    s.add_argument("name")
    s.add_argument("a", type=int, help="first plate")
    s.add_argument("b", type=int, help="second plate")
    s.add_argument("x", type=float, help="mosaic-frame x of the line as plate A draws it")
    s.add_argument("y", type=float, help="mosaic-frame y of the line as plate A draws it")
    s.add_argument("dx", type=float, help="offset to plate B's drawing of the same line")
    s.add_argument("dy", type=float)
    s.add_argument("angle", type=float, help="street direction in degrees, mosaic frame (y down)")
    return ap


COMMANDS = {"init": cmd_init, "validate": cmd_validate, "solve": cmd_solve, "render": cmd_render,
            "panels": cmd_panels, "seam-composite": cmd_seam_composite, "profile": cmd_profile,
            "pick": cmd_pick, "line": cmd_line}


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return COMMANDS[args.cmd](args)
    except AtlasError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
