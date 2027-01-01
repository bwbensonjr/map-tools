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
import hashlib
import itertools
import json
import re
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
CACHE_NAME = ".cache"
CACHE_VERSION = 1      # raise when the way cached items are built changes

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
    "fit": {"affine_weight": 1000.0, "correction_radius": 300.0, "correction_ridge": 0.02},
    "render": {"scale": 0.1, "quality": 90, "out": "mosaic.jpg", "outside_penalty": 250.0,
               "label_resolution": 0.05},
    "recolour": {"hue": None, "min_saturation": 80, "min_value": 100, "soft": 60, "to": "grey", "max_width": 0},
}
PLATE_KEYS = ("scan", "frame", "add_content", "remove_content", "content", "clip", "blank",
              "rule", "min_saturation", "min_value", "nominal_scale", "recolour")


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


def region(value, key):
    """A rectangle [x0, y0, x1, y1] or a polygon [[x, y], ...] of at least 3 points.

    Rectangles are kept as 4-tuples of floats, polygons as tuples of (x, y)
    tuples, so fill_region() draws a rectangle exactly as before polygons existed.
    """
    if isinstance(value, list) and len(value) == 4 and all(isinstance(v, (int, float)) for v in value):
        return rect(value, key)
    if (isinstance(value, list) and len(value) >= 3
            and all(isinstance(q, list) and len(q) == 2 and all(isinstance(v, (int, float)) for v in q)
                    for q in value)):
        return tuple((float(x), float(y)) for x, y in value)
    raise AtlasError(f"{key}: expected a rectangle [x0, y0, x1, y1] or a polygon [[x, y], ...] "
                     f"of at least 3 points, got {value!r}")


def regions(value, key):
    if not isinstance(value, list) or (value and not isinstance(value[0], list)):
        raise AtlasError(f"{key}: expected a list of regions (rectangles [x0, y0, x1, y1] "
                         "or polygons [[x, y], ...])")
    return [region(r, key) for r in value]


def is_rect(r):
    return len(r) == 4 and isinstance(r[0], float)


def region_box(r):
    """Bounding box (x0, y0, x1, y1) of a region."""
    if is_rect(r):
        return r
    a = np.array(r)
    return (*a.min(axis=0), *a.max(axis=0))


def fill_region(m, r, s, value):
    """Draw region r (scan px) into mask m at scale s."""
    if is_rect(r):
        x0, y0, x1, y1 = r
        cv2.rectangle(m, (int(x0 * s), int(y0 * s)), (int(x1 * s), int(y1 * s)), value, -1)
    else:
        pts = np.round(np.array(r) * s).astype(np.int32)
        cv2.fillPoly(m, [pts], value)


def inside_region(r, x, y):
    if is_rect(r):
        return r[0] <= x <= r[2] and r[1] <= y <= r[3]
    return cv2.pointPolygonTest(np.array(r, np.float32), (float(x), float(y)), False) >= 0


def number(v, key, lo=None, hi=None):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise AtlasError(f"{key}: expected a number, got {v!r}")
    if (lo is not None and v < lo) or (hi is not None and v > hi):
        raise AtlasError(f"{key}: {v} is outside {lo}..{hi}")
    return float(v)


def parse_rule(value, key):
    rule = str(value).lower()
    if rule == "color":
        rule = "colour"
    if rule not in ("colour", "frame"):
        raise AtlasError(f"{key}: expected \"colour\" or \"frame\", got {value!r}")
    return rule


def parse_recolour(table, key, warnings):
    """A recolour rule from a [recolour] table (defaults filled), or None when it is off."""
    rc = {**DEFAULTS["recolour"], **table}
    warnings += [f"unknown config key {key}.{k}" for k in table if k not in DEFAULTS["recolour"]]
    hue = rc["hue"]
    if not (isinstance(hue, list) and len(hue) == 2 and all(isinstance(v, (int, float)) for v in hue)
            and all(0 <= v <= 360 for v in hue)):
        raise AtlasError(f"{key}.hue: expected [from, to] in degrees 0-360 (it may wrap through 0), got {hue!r}")
    to = str(rc["to"]).lower()
    if to not in ("grey", "gray", "paper"):
        raise AtlasError(f"{key}.to: expected \"grey\" or \"paper\", got {rc['to']!r}")
    return {"hue": (float(hue[0]), float(hue[1])),
            "min_saturation": number(rc["min_saturation"], f"{key}.min_saturation", 0, 255),
            "min_value": number(rc["min_value"], f"{key}.min_value", 0, 255),
            "soft": number(rc["soft"], f"{key}.soft", 0, 255),
            "to": "grey" if to == "gray" else to,
            "max_width": number(rc["max_width"], f"{key}.max_width", 0)}


def empty_override():
    return {"scan": None, "frame": None, "add_content": [], "remove_content": [], "content": None,
            "clip": None, "blank": [], "rule": None, "min_saturation": None, "min_value": None,
            "nominal_scale": 1.0, "recolour": None}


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
    cfg["content"]["rule"] = parse_rule(cfg["content"]["rule"], "content.rule")
    cfg["recolour"] = parse_recolour(raw["recolour"], "recolour", []) if "recolour" in raw else None
    notes = []
    if "correction_radius" not in raw.get("fit", {}):
        notes.append("fit.correction_radius is not set: using the default 300 px "
                     "(600 before map-tools 0.3.0; set it to keep the old behaviour)")
    cfg["notes"] = notes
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
        o = empty_override()
        for k, v in table.items():
            key = f"plate.{p}.{k}"
            if k == "scan":
                o["scan"] = str(v)
            elif k == "frame":
                o["frame"] = rect(v, key)
            elif k in ("add_content", "remove_content", "blank"):
                o[k] = regions(v, key)
            elif k in ("content", "clip"):
                o[k] = region(v, key)
            elif k == "rule":
                o["rule"] = parse_rule(v, key)
            elif k in ("min_saturation", "min_value"):
                o[k] = number(v, key, 0, 255)
            elif k == "nominal_scale":
                o[k] = number(v, key)
                if o[k] <= 0:
                    raise AtlasError(f"{key}: must be above 0, got {v!r}")
            elif k == "recolour":
                if v is False:
                    o["recolour"] = False
                elif isinstance(v, dict):
                    o["recolour"] = parse_recolour(v, key, warnings)
                else:
                    raise AtlasError(f"{key}: expected false or a table of recolour settings, got {v!r}")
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
        self.recolour_enabled = True
        self.decoded = []   # plates whose full-resolution scan was decoded, in order (for tests)
        self._small = {}
        self._geom = {}
        self._content = {}

    # ---- files

    def path(self, name):
        return self.project / name

    def debug_path(self, name):
        d = self.project / DEBUG_NAME
        d.mkdir(exist_ok=True)
        return d / name

    def override(self, plate):
        return self.cfg["plate"].get(plate) or empty_override()

    def content_settings(self, plate):
        """[content] with the plate's rule and thresholds laid over it."""
        cc = dict(self.cfg["content"])
        o = self.override(plate)
        for k in ("rule", "min_saturation", "min_value"):
            if o[k] is not None:
                cc[k] = o[k]
        return cc

    def nominal_scale(self, plate):
        return self.override(plate)["nominal_scale"]

    def recolour_rule(self, plate):
        """The recolour rule for a plate: its own table, none if it opts out, else the atlas-wide one."""
        o = self.override(plate)["recolour"]
        if o is False:
            return None
        return o if o else self.cfg["recolour"]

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
        self.decoded.append(plate)
        return img

    # ---- disk cache of per-plate geometry (see references/config.md, "Cache")

    def _scan_sig(self, plate):
        path = self.scan_path(plate)
        if not path.exists():
            raise AtlasError(f"plate {plate}: scan not found: {path}")
        st = path.stat()
        return [str(path.resolve()), st.st_size, st.st_mtime_ns]

    def _cache_file(self, plate, kind, parts, ext):
        """Path of a cache item and whether it exists; older items of the same kind are removed on write."""
        key = hashlib.sha1(json.dumps([CACHE_VERSION, kind, parts], sort_keys=True, default=str)
                           .encode()).hexdigest()[:16]
        return self.project / CACHE_NAME / "plates" / str(plate) / f"{kind}-{key}{ext}"

    @staticmethod
    def _cache_write(path, write):
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            for old in path.parent.glob(path.name.split("-")[0] + "-*"):
                old.unlink(missing_ok=True)
            tmp = path.with_name("tmp-" + path.name)
            write(tmp)
            tmp.replace(path)
        except OSError:
            pass  # a read-only project still works, only slower

    def small(self, plate):
        """Colour copy at SMALL scale, cached in memory and on disk."""
        if plate in self._small:
            return self._small[plate]
        path = self._cache_file(plate, "small", self._scan_sig(plate), ".png")
        img = cv2.imread(str(path)) if path.exists() else None
        if img is None:
            full = self.image(plate)
            img = cv2.resize(full, None, fx=SMALL, fy=SMALL, interpolation=cv2.INTER_AREA)
            shape = full.shape[:2]
            del full
            self._cache_write(path, lambda f: cv2.imwrite(str(f), img))
            self._cache_write(path.with_name(path.name.replace("small-", "shape-").replace(".png", ".json")),
                              lambda f: f.write_text(json.dumps(list(shape))))
        self._small[plate] = img
        return img

    def shape(self, plate):
        """Full-resolution (height, width) of the scan."""
        return tuple(self.geom(plate)["shape"])

    def _raw_shape(self, plate):
        path = self._cache_file(plate, "small", self._scan_sig(plate), ".png")
        sp = path.with_name(path.name.replace("small-", "shape-").replace(".png", ".json"))
        if not sp.exists() or plate not in self._small:
            self._small.pop(plate, None)
            if not sp.exists():
                path.unlink(missing_ok=True)
            self.small(plate)
        try:
            return tuple(json.loads(sp.read_text()))
        except (OSError, ValueError):
            return self.image(plate).shape[:2]

    def geom(self, plate):
        """Shape, book edges, frame box and paper tone of a plate, cached on disk."""
        if plate in self._geom:
            return self._geom[plate]
        parts = [self._scan_sig(plate), self.cfg["frame"], self.override(plate)["frame"]]
        path = self._cache_file(plate, "geom", parts, ".json")
        g = None
        if path.exists():
            try:
                g = json.loads(path.read_text())
            except (OSError, ValueError):
                g = None
        if g is None:
            shape = self._raw_shape(plate)
            edges = self._book_edges(plate, shape)
            frame = self._frame_box(plate, edges)
            g = {"shape": list(shape), "book_edges": list(edges), "frame": list(frame),
                 "paper": self._paper(plate, frame)}
            self._cache_write(path, lambda f: f.write_text(json.dumps(g)))
        self._geom[plate] = g
        return g

    def paper(self, plate):
        """The plate's paper tone, BGR."""
        return tuple(self.geom(plate)["paper"])

    def _paper(self, plate, frame):
        small = self.small(plate)
        x0, y0, x1, y1 = (int(v * SMALL) for v in frame)
        inner = small[max(y0 + 2, 0):max(y1 - 2, 0), max(x0 + 2, 0):max(x1 - 2, 0)].reshape(-1, 3)
        if not len(inner):
            inner = small.reshape(-1, 3)
        hsv = cv2.cvtColor(inner.reshape(-1, 1, 3), cv2.COLOR_BGR2HSV).reshape(-1, 3)
        sel = inner[(hsv[:, 1] < 60) & (hsv[:, 2] > 150)]
        if not len(sel):
            return [255, 255, 255]
        return [int(v) for v in np.median(sel, axis=0)]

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

    def book_edges(self, plate):
        return tuple(self.geom(plate)["book_edges"])

    def frame_box(self, plate):
        """The printed frame, (x0, y0, x1, y1) in full-res pixels (see _frame_box)."""
        manual = self.override(plate)["frame"]
        if manual:
            return tuple(int(v) for v in manual)
        return tuple(self.geom(plate)["frame"])

    def _book_edges(self, plate, shape, frac=0.25, min_run=3):
        """Inner limits of brown book-edge bands, (x0, y0, x1, y1) in full-res pixels.

        A band is a run of at least min_run low-resolution rows (or columns)
        that are more than frac brown, within 15 percent of the page edge. The
        run length keeps out single rows where coloured fills meet the black
        frame line and blend to a dark red. A side with no band gets the
        image border.
        """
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
        H, W = shape
        return (0 if x0 is None else int((x0 + 1) / SMALL), 0 if y0 is None else int((y0 + 1) / SMALL),
                W if x1 is None else int(x1 / SMALL), H if y1 is None else int(y1 / SMALL))

    def _frame_box(self, plate, edges):
        """The printed frame, (x0, y0, x1, y1) in full-res pixels.

        Found as the strongest row or column of dark, unsaturated ink in a band
        near each page edge, searched only inside the book edges. A manual
        frame in [plate.N] replaces the detection.
        """
        manual = self.override(plate)["frame"]
        if manual:
            return tuple(int(v) for v in manual)
        small = self.small(plate)
        hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        fc = self.cfg["frame"]
        dark = ((gray < fc["max_value"]) & (hsv[..., 1] < fc["max_saturation"])).astype(np.float32)
        h, w = dark.shape
        cols, rows = dark.sum(axis=0), dark.sum(axis=1)
        ex0, ey0, ex1, ey1 = (v * SMALL for v in edges)

        def peak(profile, lo, hi, lim_lo, lim_hi):
            a, b = int(max(lo, lim_lo)), int(min(hi, lim_hi))
            if b - a < 2:
                a, b = int(lo), int(hi)
            return a + int(np.argmax(profile[a:b]))

        x0 = peak(cols, 0.02 * w, 0.12 * w, ex0 + 1, ex1)
        x1 = peak(cols, 0.88 * w, 0.98 * w, ex0 + 1, ex1)
        y0 = peak(rows, 0.03 * h, 0.15 * h, ey0 + 1, ey1)
        y1 = peak(rows, 0.85 * h, 0.98 * h, ey0 + 1, ey1)
        return tuple(int(v / SMALL) for v in (x0, y0, x1, y1))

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

    def display(self, plate, img, px_scale, blank=None):
        """Plate pixels as shown: recoloured, and blank regions painted with paper tone.

        img is already placed in the output (px_scale output px per scan px);
        blank is the plate's blank regions warped the same way (bool), or None.
        Content and seams never see these changes.
        """
        if not self.recolour_enabled:
            return img
        rule = self.recolour_rule(plate)
        if rule:
            img = recolour(img, rule, self.paper(plate), px_scale)
        if blank is not None and blank.any():
            img = img.copy()
            img[blank] = self.paper(plate)
        return img

    def blank_mask(self, plate, s):
        """The plate's blank regions at scale s, or None when it has none."""
        rs = self.override(plate)["blank"]
        if not rs or not self.recolour_enabled:
            return None
        return self.region_mask(plate, rs, s)

    def clip_box(self, plate, box):
        """box (x0, y0, x1, y1) limited to the plate's clip region's bounding box, if it has one."""
        clip = self.override(plate)["clip"]
        if not clip:
            return box
        c = region_box(clip)
        return (max(box[0], c[0]), max(box[1], c[1]), min(box[2], c[2]), min(box[3], c[3]))

    def page_mask(self, plate, s):
        """The page rectangle, limited to the clip region when the plate has one."""
        m = self.rect_mask(plate, self.page_rect(plate), s)
        clip = self.override(plate)["clip"]
        if clip:
            c = np.zeros_like(m)
            fill_region(c, clip, s, 255)
            m &= c
        return m

    def region_mask(self, plate, rs, s):
        """Regions (scan px) rasterised at scale s over the plate's scan, uint8 0/255."""
        h, w = self.shape(plate)
        m = np.zeros((int(round(h * s)), int(round(w * s))), np.uint8)
        for r in rs:
            fill_region(m, r, s, 255)
        return m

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
        frame rule: the whole frame interior. A content polygon replaces the
        rule. Added and removed regions apply last. Masks at CONTENT_SCALE are
        cached on disk.
        """
        cc = self.content_settings(plate)
        o = self.override(plate)
        cache = None
        if s == CONTENT_SCALE:
            if plate in self._content:
                return self._content[plate].copy()
            parts = [self._scan_sig(plate), self.cfg["frame"], o["frame"], cc,
                     [o["add_content"], o["remove_content"], o["content"]], s]
            cache = self._cache_file(plate, "content", parts, ".png")
            if cache.exists():
                m = cv2.imread(str(cache), cv2.IMREAD_GRAYSCALE)
                if m is not None:
                    self._content[plate] = m
                    return m.copy()
        inner = self.frame_interior(plate, s, 15)
        if o["content"]:
            m = np.zeros_like(inner)
            fill_region(m, o["content"], s, 255)
        elif cc["rule"] == "frame":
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
        for value, rs in ((255, o["add_content"]), (0, o["remove_content"])):
            for r in rs:
                fill_region(m, r, s, value)
        if cache is not None:
            self._content[plate] = m
            self._cache_write(cache, lambda f: cv2.imwrite(str(f), m))
            return m.copy()
        return m


def fill_holes(m):
    """Fill regions of 0 in a 0/255 mask that are not connected to the border."""
    h, w = m.shape
    ff = np.zeros((h + 2, w + 2), np.uint8)
    inv = m.copy()
    cv2.floodFill(inv, ff, (0, 0), 255)
    return m | cv2.bitwise_not(inv)


# ---------------------------------------------------------------- recolour


def recolour_weight(hsv, rule, px_scale):
    """Per-pixel weight 0-1 of how fully each pixel is recoloured by rule.

    Pixels in the hue range and at least min_value bright are recoloured fully
    from min_saturation up, and in proportion over the soft ramp below it. With
    max_width, areas in range wider than that (scan px, times px_scale output
    px per scan px) are left alone, so fills in the boundary's hue are kept.
    """
    h, s, v = (hsv[..., i].astype(np.float32) for i in range(3))
    lo, hi = rule["hue"][0] / 2, rule["hue"][1] / 2   # OpenCV hue is 0-179
    inr = ((h >= lo) & (h <= hi)) if lo <= hi else ((h >= lo) | (h <= hi))
    inr &= v >= rule["min_value"]
    if rule["soft"] > 0:
        w = np.clip((s - (rule["min_saturation"] - rule["soft"])) / rule["soft"], 0, 1)
    else:
        w = (s >= rule["min_saturation"]).astype(np.float32)
    w[~inr] = 0
    if rule["max_width"] > 0:
        k = max(2, int(round(rule["max_width"] * px_scale)) + 1)
        cand = (w > 0).astype(np.uint8)
        kern = cv2.getStructuringElement(cv2.MORPH_ELLIPSE if k > 2 else cv2.MORPH_RECT, (k, k))
        fills = cv2.dilate(cv2.morphologyEx(cand, cv2.MORPH_OPEN, kern), np.ones((3, 3), np.uint8))
        w[fills > 0] = 0
    return w


def recolour(img, rule, paper, px_scale=1.0):
    """img (BGR uint8) with rule's hue range turned grey or to the paper tone."""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    w = recolour_weight(hsv, rule, px_scale)
    if not w.any():
        return img
    if rule["to"] == "paper":
        sel = w > 0
        px = img[sel].astype(np.float32) * (1 - w[sel, None]) + np.array(paper, np.float32) * w[sel, None]
        out = img.copy()
        out[sel] = np.clip(np.round(px), 0, 255).astype(np.uint8)
        return out
    ph, ps, _ = cv2.cvtColor(np.uint8([[paper]]), cv2.COLOR_BGR2HSV)[0, 0].astype(np.float32)
    sel = w > 0
    px = hsv[sel].astype(np.float32)  # only recoloured pixels go through HSV and back (it is lossy)
    px[:, 0] = ph
    px[:, 1] = px[:, 1] * (1 - w[sel]) + (ps / 2) * w[sel]
    out = img.copy()
    out[sel] = cv2.cvtColor(np.clip(np.round(px), 0, 255).astype(np.uint8)[None], cv2.COLOR_HSV2BGR)[0]
    return out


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
        pm = atlas.page_mask(p, s)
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


def warp_plate(atlas, T, C, p, S, img, img_scale, size, step=8, extra=None):
    """Place one plate into an output view with its global fit plus its local correction.

    S maps the mosaic frame to output pixels; img is the plate's scan shrunk
    by img_scale. Returns (image, page mask, (x0, y0), extra) for the plate's
    bounding box in the output; extra is the optional single-channel mask (at
    img_scale) placed the same way, as bool.
    """
    W, H = size
    h0, w0 = atlas.shape(p)
    Mp = (to3(S) @ to3(T[p]))[:2]
    c = apply(Mp, [[0, 0], [w0, 0], [0, h0], [w0, h0]])
    x0, y0 = max(0, int(c[:, 0].min()) - 20), max(0, int(c[:, 1].min()) - 20)
    x1, y1 = min(W, int(c[:, 0].max()) + 20), min(H, int(c[:, 1].max()) + 20)
    bw, bh = x1 - x0, y1 - y0
    if bw <= 0 or bh <= 0:
        return None, None, (0, 0), None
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
    mask = atlas.page_mask(p, img_scale)
    mask = mask[:img.shape[0], :img.shape[1]]
    w = cv2.remap(img, mapx, mapy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=(255, 255, 255))
    wm = cv2.remap(mask, mapx, mapy, cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT, borderValue=0) > 0
    we = None
    if extra is not None:
        extra = extra[:img.shape[0], :img.shape[1]]
        we = cv2.remap(extra, mapx, mapy, cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT, borderValue=0) > 0
    return w, wm, (x0, y0), we


def plate_bounds(atlas, T, p):
    """Mosaic-frame bounding box (global fit) of a plate's page area (within its clip region)."""
    x0, y0, x1, y1 = atlas.clip_box(p, atlas.page_rect(p))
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
        if not (lab == i).any():
            continue  # supplies no pixel of this view: do not decode its scan
        img = atlas.image(p)
        if img_scale < 1:
            img = cv2.resize(img, None, fx=img_scale, fy=img_scale, interpolation=cv2.INTER_AREA)
        w, wm, (x0, y0), wb = warp_plate(atlas, T, C, p, S, img, img_scale, size,
                                         extra=atlas.blank_mask(p, img_scale))
        del img
        if w is None:
            continue
        w = atlas.display(p, w, z * describe(T[p])[0], wb)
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
        x0, y0, x1, y1 = atlas.clip_box(p, atlas.frame_box(p))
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
    ignore = dest / ".gitignore"
    if ignore.exists():
        print(f"kept     {ignore} (already exists)")
    else:
        ignore.write_text(f"{DEBUG_NAME}/\n{CACHE_NAME}/\n")
        print(f"created  {ignore}")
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
    for n in atlas.cfg["notes"]:
        print(f"note: {n}")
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
        nominal = atlas.nominal_scale(p)
        flags = []
        if abs(scale / nominal - 1) > SCALE_TOL:
            flags.append("scale")
        if aniso > ANISO_TOL:
            flags.append("anisotropy")
        note = f"  <-- check {' and '.join(flags)}" if flags else ""
        if nominal != 1:
            note = f" (nominal {nominal:g})" + note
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
    atlas = display_atlas(args)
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


IDENTITY = np.array([[1.0, 0, 0], [0, 1.0, 0]])


def panel(atlas, p, T, x, y, half, zoom, grid, tag):
    """One panel: window (x, y, half) of the frame T maps plate p into, with grid and tag."""
    S, n = window(x, y, half, zoom)
    M = (to3(S) @ to3(T))[:2]
    w = cv2.warpAffine(atlas.image(p), M, (n, n), flags=cv2.INTER_AREA, borderValue=(255, 255, 255))
    blank = atlas.blank_mask(p, 1.0)
    wb = None if blank is None else cv2.warpAffine(blank, M, (n, n), flags=cv2.INTER_NEAREST) > 0
    w = atlas.display(p, w, zoom * describe(T)[0], wb)
    draw_grid(w, x, y, half, zoom, grid)
    cv2.putText(w, tag, (max(2, n - 10 - 11 * len(tag)), n - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 255), 2)
    cv2.rectangle(w, (0, 0), (n - 1, n - 1), (0, 0, 0), 1)
    return w


def display_atlas(args):
    atlas = Atlas(project_of(args))
    atlas.recolour_enabled = not getattr(args, "no_recolour", False)
    return atlas


def cmd_panels(args):
    atlas = display_atlas(args)
    if args.raw:
        # Each plate's own scan pixels, one shared centre: scan-panels with the same position everywhere.
        plates = [p for p in args.plates if atlas.scan_path(p)]
        panels = [panel(atlas, p, IDENTITY, args.x, args.y, args.half, args.zoom, args.grid, f"plate {p} scan px")
                  for p in plates]
    else:
        T, _ = atlas.load_fit(corrections=False)
        plates = resolve_plates(atlas, T, ",".join(map(str, args.plates)))
        panels = [panel(atlas, p, T[p], args.x, args.y, args.half, args.zoom, args.grid, f"plate {p}")
                  for p in plates]
    kind = "panels-raw" if args.raw else "panels"
    fn = atlas.debug_path(f"{kind}-{'-'.join(map(str, plates))}-{fmt(args.x)}-{fmt(args.y)}-h{fmt(args.half)}.jpg")
    cv2.imwrite(str(fn), np.hstack(panels))
    print(fn)
    return 0


def plate_triples(atlas, values, usage):
    """[(plate, x, y), ...] from P X Y [P X Y ...] arguments, plates checked against the config."""
    if not values or len(values) % 3:
        raise AtlasError(f"{usage}: give plate, x, y for each plate")
    try:
        trip = [(int(values[i]), float(values[i + 1]), float(values[i + 2])) for i in range(0, len(values), 3)]
    except ValueError:
        raise AtlasError(f"{usage}: plates must be integers and x, y numbers") from None
    for p, _, _ in trip:
        if p not in atlas.plates:
            raise AtlasError(f"unknown plate {p}: not in the config's plates ({format_plates(atlas.plates)})")
    return trip


def cmd_scan_panels(args):
    atlas = display_atlas(args)
    trip = plate_triples(atlas, args.spec, "scan-panels P X Y [P X Y ...]")
    panels = [panel(atlas, p, IDENTITY, x, y, args.half, args.zoom, args.grid, f"plate {p} scan px")
              for p, x, y in trip]
    tag = "_".join(f"{p}-{fmt(x)}-{fmt(y)}" for p, x, y in trip)
    fn = atlas.debug_path(f"scan-panels-{tag}-h{fmt(args.half)}.jpg")
    cv2.imwrite(str(fn), np.hstack(panels))
    print(fn)
    return 0


PALETTE = [(0, 0, 230), (230, 0, 0), (0, 160, 0), (200, 0, 200), (0, 140, 230), (160, 120, 0)]


def cmd_seam_composite(args):
    atlas = display_atlas(args)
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
    v = args.spec
    if len(v) % 3 or not v:
        raise AtlasError("pick NAME P X Y [P X Y ...]: give plate, x, y for each plate; nothing written")
    try:
        trip = [(int(v[i]), float(v[i + 1]), float(v[i + 2])) for i in range(0, len(v), 3)]
    except ValueError:
        raise AtlasError("pick: plates must be integers and x, y numbers; nothing written") from None
    if args.scan:
        T = {p: IDENTITY for p in atlas.plates}  # positions are already scan pixels: no fit needed
    else:
        T, _ = atlas.load_fit(corrections=False)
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
        if args.scan:
            rows.append(f"{args.name},{p},{fmt(X)},{fmt(Y)}")
            print(f"{args.name}: plate {p} ({fmt(X)},{fmt(Y)}) scan px")
            continue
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


def label(img, text, org, scale=0.5, color=(0, 0, 200), thick=1):
    cv2.putText(img, text, org, cv2.FONT_HERSHEY_SIMPLEX, scale, (255, 255, 255), thick + 3)
    cv2.putText(img, text, org, cv2.FONT_HERSHEY_SIMPLEX, scale, color, thick)


def overview_tile(img, px, width, grid, tag):
    """img shrunk to width px, with a grid every `grid` scan px (px: scan px per img pixel)."""
    f = width / img.shape[1]
    tile = cv2.resize(img, (width, max(1, int(round(img.shape[0] * f)))), interpolation=cv2.INTER_AREA)
    step = grid / px * f  # tile px per grid step
    if grid > 0 and step >= 8:
        for k in range(1, int(tile.shape[1] / step) + 1):
            u = int(round(k * step))
            cv2.line(tile, (u, 0), (u, tile.shape[0]), (0, 170, 0), 1)
            label(tile, str(k * grid), (u + 2, 12), 0.35, (0, 90, 0))
        for k in range(1, int(tile.shape[0] / step) + 1):
            v = int(round(k * step))
            cv2.line(tile, (0, v), (tile.shape[1], v), (0, 170, 0), 1)
            label(tile, str(k * grid), (2, v - 2), 0.35, (0, 90, 0))
    label(tile, tag, (8, tile.shape[0] - 10), 0.8, (0, 0, 230), 2)
    cv2.rectangle(tile, (0, 0), (tile.shape[1] - 1, tile.shape[0] - 1), (0, 0, 0), 1)
    return tile


def cmd_overview(args):
    atlas = Atlas(project_of(args))
    plates = parse_plates(args.plates) if args.plates else atlas.plates
    unknown = [p for p in plates if p not in atlas.plates]
    if unknown:
        raise AtlasError(f"plates {format_plates(unknown)} are not in the config")
    tiles = [overview_tile(atlas.small(p), 1 / SMALL, args.width, args.grid, f"plate {p}") for p in plates]
    for extra in args.extra or []:
        path = Path(extra).expanduser()
        if not path.is_absolute() and (atlas.project / path).exists():
            path = atlas.project / path
        img = cv2.imread(str(path), cv2.IMREAD_REDUCED_COLOR_4)
        if img is None:
            raise AtlasError(f"--extra: cannot read {path}")
        tiles.append(overview_tile(img, 4, args.width, args.grid, path.name))
    cols = int(np.ceil(np.sqrt(len(tiles))))
    rows = [tiles[i:i + cols] for i in range(0, len(tiles), cols)]
    gap = 10
    H = sum(max(t.shape[0] for t in r) for r in rows) + gap * (len(rows) - 1)
    W = cols * args.width + gap * (cols - 1)
    sheet = np.full((H, W, 3), 255, np.uint8)
    y = 0
    for r in rows:
        for i, tile in enumerate(r):
            x = i * (args.width + gap)
            sheet[y:y + tile.shape[0], x:x + tile.shape[1]] = tile
        y += max(t.shape[0] for t in r) + gap
    tag = "" if not args.plates else "-" + format_plates(plates).replace(",", "_")
    fn = atlas.debug_path(f"overview{tag}.jpg")
    cv2.imwrite(str(fn), sheet, [cv2.IMWRITE_JPEG_QUALITY, 88])
    print(fn)
    return 0


def inside_page(atlas, p, q):
    x0, y0, x1, y1 = atlas.page_rect(p)
    clip = atlas.override(p)["clip"]
    return x0 <= q[0] <= x1 and y0 <= q[1] <= y1 and (not clip or inside_region(clip, q[0], q[1]))


def cmd_where(args):
    atlas = Atlas(project_of(args))
    v = args.values
    if args.render:
        if len(v) != 2:
            raise AtlasError("where --render FILE U V: give the pixel of the rendered image")
        path = Path(args.render).expanduser()
        if not path.is_absolute():
            path = atlas.project / path
        side = path.with_suffix(".json")
        if not side.exists():
            raise AtlasError(f"no {side.name} next to {path.name}: render writes it; re-render to get one")
        meta = json.loads(side.read_text())
        u, w = float(v[0]), float(v[1])
        X = np.array([u, w]) / meta["scale"] + np.array(meta["origin"])
        print(f"{path.name} pixel ({fmt(u)}, {fmt(w)}) -> mosaic ({X[0]:.0f}, {X[1]:.0f})"
              f" (render scale {fmt(meta['scale'])}, "
              f"{'with' if meta.get('corrections', True) else 'without'} local corrections)")
        return 0
    if len(v) != 3:
        raise AtlasError("where P X Y: give a plate and a position (add --to for a mosaic position)")
    try:
        p, x, y = int(v[0]), float(v[1]), float(v[2])
    except ValueError:
        raise AtlasError("where: the plate must be an integer and x, y numbers") from None
    T, C = atlas.load_fit()
    if p not in T:
        raise AtlasError(f"plate {p} has no transform: check plates and run solve")
    if args.to:
        q = apply(inverse(T[p]), [x, y])[0]
        side = "inside" if inside_page(atlas, p, q) else "outside"
        print(f"mosaic ({fmt(x)}, {fmt(y)}) -> plate {p} scan px ({q[0]:.0f}, {q[1]:.0f}) "
              f"(global fit; local corrections not inverted); {side} plate {p}'s page")
        return 0
    X = apply(T[p], [x, y])[0]
    line = f"plate {p} scan px ({fmt(x)}, {fmt(y)}) -> mosaic ({X[0]:.0f}, {X[1]:.0f}) global fit"
    if C.get(p):
        Xc = corrected(T, C, p, [x, y])[0]
        line += f"; ({Xc[0]:.0f}, {Xc[1]:.0f}) with local corrections"
    else:
        line += "; no local correction for this plate"
    print(line)
    return 0


def similarity(A, B):
    """Least-squares similarity taking points B onto A: (scale, rotation degrees, residuals)."""
    za, zb = A[:, 0] + 1j * A[:, 1], B[:, 0] + 1j * B[:, 1]
    ma, mb = za.mean(), zb.mean()
    k = np.vdot(zb - mb, za - ma) / np.vdot(zb - mb, zb - mb)
    res = np.abs((zb - mb) * k - (za - ma))
    return float(abs(k)), float(np.degrees(np.angle(k))), res


def cmd_seams(args):
    atlas = Atlas(project_of(args))
    points, lines, errors, _ = load_controls(atlas.project)
    if errors:
        report_checks(errors, [])
        return 1
    pairs = atlas.cfg["adjacency"]
    if args.pair:
        try:
            a, b = (int(v) for v in args.pair.split("-"))
        except ValueError:
            raise AtlasError(f"--pair: expected A-B, got {args.pair!r}") from None
        pairs = [pr for pr in pairs if set(pr) == {a, b}] or [(a, b)]
    if not pairs:
        print("no seams: list plate pairs in adjacency in atlas.toml")
        return 0
    T = None
    if atlas.path(TRANSFORMS_NAME).exists():
        T, _ = atlas.load_fit(corrections=False)
    flagged = unchecked = 0
    for a, b in pairs:
        shared = [(name, {r[0]: (r[1], r[2]) for r in recs}) for name, recs in sorted(points.items())]
        shared = [(name, d[a], d[b]) for name, d in shared if a in d and b in d]
        nlines = sum(1 for ln in lines if {ln[1], ln[4]} == {a, b})
        head = f"seam {a}-{b}: {len(shared)} points, {nlines} lines"
        if len(shared) >= 2:
            A = np.array([s[1] for s in shared])
            B = np.array([s[2] for s in shared])
            scale, rot, res = similarity(A, B)
            expect = atlas.nominal_scale(b) / atlas.nominal_scale(a)
            rms = float(np.sqrt((res ** 2).mean()))
            worst = int(np.argmax(res))
            flags = []
            if abs(scale / expect - 1) > SCALE_TOL:
                flags.append("scale")
            if rms > RESIDUAL_FLAG or res[worst] > 2 * RESIDUAL_FLAG:
                flags.append("residual")
            head += (f"; scale {scale:.3f} (expected {expect:.3f}) rot {rot:+.1f} rms {rms:.1f} "
                     f"worst {shared[worst][0]} {res[worst]:.1f}")
            if len(shared) == 2:
                head += " (2 points fit exactly: add a third)"
            if flags:
                flagged += 1
                head += f"  <-- check {' and '.join(flags)}"
        else:
            unchecked += 1
            head += "; unchecked (fewer than 2 shared points)"
        print(head)
        if T is None or a not in T or b not in T:
            print("  (solve to locate this seam in the mosaic frame)")
            continue
        if shared:
            P = np.vstack([apply(T[a], [s[1] for s in shared]), apply(T[b], [s[2] for s in shared])])
            c = P.mean(axis=0)
            spread = float(np.max(P.max(axis=0) - P.min(axis=0)))
        else:
            (amn, amx), (bmn, bmx) = plate_bounds(atlas, T, a), plate_bounds(atlas, T, b)
            lo, hi = np.maximum(amn, bmn), np.minimum(amx, bmx)
            if np.all(hi > lo):
                c, spread = (lo + hi) / 2, float(np.max(hi - lo))
            else:
                c, spread = (amn + amx + bmn + bmx) / 4, 1600.0
        half = int(min(800, max(300, round((spread / 2 + 150) / 50) * 50)))
        print(f"  at ({c[0]:.0f}, {c[1]:.0f}): seam-composite {c[0]:.0f} {c[1]:.0f} {a} {b} --half {half}")
    print(f"{len(pairs)} seams, {flagged} flagged, {unchecked} unchecked")
    return 0


# ---------------------------------------------------------------- working copies

FORK_NAME = "fork.json"
FORK_BASE = Path(".fork") / "base"
CONTROL_FILES = ((POINTS_NAME, POINTS_HEADER, POINTS_PREAMBLE), (LINES_NAME, LINES_HEADER, LINES_PREAMBLE))


def set_scans_dir(text, scans):
    """atlas.toml text with scans.dir set to scans, everything else unchanged."""
    lines = text.splitlines(keepends=True)
    section, header_at, done = None, None, False
    for i, ln in enumerate(lines):
        s = ln.strip()
        m = re.match(r"^\[\s*([A-Za-z0-9_.\-]+)\s*\]", s)
        if m and not s.startswith("[["):
            section = m.group(1)
            if section == "scans":
                header_at = i
            continue
        if section == "scans" and re.match(r"^dir\s*=", s):
            lines[i] = f"dir = {json.dumps(scans)}  # set by fork: the original project's scans\n"
            done = True
    if not done:
        entry = f"dir = {json.dumps(scans)}  # set by fork: the original project's scans\n"
        if header_at is not None:
            lines.insert(header_at + 1, entry)
        else:
            lines.append(("\n" if lines and not lines[-1].endswith("\n") else "") + "\n[scans]\n" + entry)
    out = "".join(lines)
    try:
        ok = tomllib.loads(out).get("scans", {}).get("dir") == scans
    except tomllib.TOMLDecodeError:
        ok = False
    if not ok:
        raise AtlasError("fork: could not set scans.dir in the copied atlas.toml; nothing written")
    return out


def cmd_fork(args):
    atlas = Atlas(project_of(args))
    dest = Path(args.dir).expanduser().resolve()
    if dest == atlas.project:
        raise AtlasError("fork: the copy must be a different directory; nothing written")
    if (dest / CONFIG_NAME).exists():
        raise AtlasError(f"{dest / CONFIG_NAME} already exists; nothing written")
    text = set_scans_dir(atlas.path(CONFIG_NAME).read_text(), str(atlas.scans.resolve()))
    dest.mkdir(parents=True, exist_ok=True)
    (dest / CONFIG_NAME).write_text(text)
    base = dest / FORK_BASE
    base.mkdir(parents=True, exist_ok=True)
    copied = []
    for name in (POINTS_NAME, LINES_NAME, TRANSFORMS_NAME, CORRECTIONS_NAME):
        src = atlas.path(name)
        if src.exists():
            shutil.copyfile(src, dest / name)
            copied.append(name)
    for name, _, _ in CONTROL_FILES:
        src = atlas.path(name)
        (base / name).write_text(src.read_text() if src.exists() else "")
    cache = atlas.path(CACHE_NAME)
    if cache.is_dir():
        shutil.copytree(cache, dest / CACHE_NAME, dirs_exist_ok=True)  # same scans: still valid
    (dest / FORK_NAME).write_text(json.dumps({"origin": str(atlas.project)}, indent=1) + "\n")
    print(f"forked {atlas.project} -> {dest}")
    print(f"  copied {CONFIG_NAME} (scans read from {atlas.scans.resolve()}), {', '.join(copied) or 'no other files'}")
    print(f"  work there with --project {dest}; bring the control-file changes back with merge")
    return 0


def control_rows(path, header):
    """(data rows without inline comments, comment lines) of a control file, in order."""
    data, comments = [], []
    if not path.exists():
        return data, comments
    for ln in path.read_text().splitlines():
        s = ln.strip()
        if not s:
            continue
        if s.startswith("#"):
            comments.append(s)
            continue
        core = s.split("#", 1)[0].strip()
        if [v.strip() for v in core.split(",")] == header:
            continue
        data.append(core)
    return data, comments


def row_key(name, row):
    f = [v.strip() for v in row.split(",")]
    return (f[0], f[1] if len(f) > 1 else "") if name == POINTS_NAME else (f[0],)


def cmd_merge(args):
    atlas = Atlas(project_of(args))
    copies = []
    for c in args.copies:
        path = Path(c).expanduser().resolve()
        info = path / FORK_NAME
        if not info.exists():
            raise AtlasError(f"{path} is not a working copy made by fork (no {FORK_NAME}); nothing written")
        origin = json.loads(info.read_text()).get("origin")
        if origin and Path(origin) != atlas.project:
            print(f"warning: {path.name} was forked from {origin}, not {atlas.project}")
        copies.append(path)
    plans, conflicts = {}, []
    for name, header, _ in CONTROL_FILES:
        proj_data, _ = control_rows(atlas.path(name), header)
        removed, added = {}, []   # removed: row -> reason comment; added: (copy, row)
        per_copy = {}
        for c in copies:
            base, _ = control_rows(c / FORK_BASE / name, header)
            cur, comments = control_rows(c / name, header)
            cur_set, base_set = set(cur), set(base)
            gone = [r for r in base if r not in cur_set]
            new = [r for r in cur if r not in base_set]
            for r in gone:
                reason = next((x for x in comments if r in x), f"# removed in {c.name}: {r}")
                removed.setdefault(r, reason)
            added += [(c, r) for r in new]
            per_copy[c] = (len(new), len(gone))
        keep = [r for r in proj_data if r not in removed]
        owner = {row_key(name, r): (r, "the project") for r in keep}
        todo = []
        for c, r in added:
            k = row_key(name, r)
            if k in owner and owner[k][0] != r:
                conflicts.append(f"{name}: {r} ({c.name}) vs {owner[k][0]} ({owner[k][1]})")
                continue
            if k not in owner:
                owner[k] = (r, c.name)
                todo.append((c, r))
        plans[name] = (removed, todo, per_copy)
    if conflicts:
        raise AtlasError("merge: conflicting rows (same feature on the same plate, different positions); "
                         "nothing written:\n  " + "\n  ".join(conflicts))
    for name, header, preamble in CONTROL_FILES:
        removed, todo, _ = plans[name]
        path = atlas.path(name)
        if not removed and not todo:
            continue
        text = path.read_text() if path.exists() else ""
        out = []
        for ln in text.splitlines():
            core = ln.strip().split("#", 1)[0].strip()
            if core and not ln.strip().startswith("#") and core in removed:
                out.append(removed[core])
            else:
                out.append(ln)
        if not text.strip():
            out = preamble.rstrip("\n").splitlines()
        for c in copies:
            rows = [r for cc, r in todo if cc == c]
            if rows:
                out.append(f"# --- merged from {c.name} ---")
                out += rows
        path.write_text("\n".join(out) + "\n")
    for c in copies:
        parts = []
        for name, _, _ in CONTROL_FILES:
            n_add, n_gone = plans[name][2][c]
            parts.append(f"{name} +{n_add} -{n_gone}")
        print(f"{c.name}: " + ", ".join(parts))
    print("merged; run solve, then re-check the seams where the copies' groups meet")
    return 0


# ---------------------------------------------------------------- CLI


NO_RECOLOUR = "show original colours: ignore [recolour] and blank regions"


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
    s.add_argument("--no-recolour", action="store_true", help=NO_RECOLOUR)

    s = sub.add_parser("panels", parents=[common], help="the same window cut from each plate, side by side")
    s.add_argument("x", type=float)
    s.add_argument("y", type=float)
    s.add_argument("plates", type=int, nargs="+")
    s.add_argument("--half", type=float, default=200, help="half-size of the window, mosaic px (default 200)")
    s.add_argument("--zoom", type=float, default=1.0, help="output pixels per mosaic pixel (default 1)")
    s.add_argument("--grid", type=int, default=25, help="grid step, mosaic px (default 25)")
    s.add_argument("--raw", action="store_true",
                   help="cut from each plate's own scan pixels, no fit needed (same centre on every plate; "
                        "see scan-panels for one centre per plate)")
    s.add_argument("--no-recolour", action="store_true", help=NO_RECOLOUR)

    s = sub.add_parser("scan-panels", parents=[common],
                       help="each plate cut around its own scan-pixel position, no fit needed (for seeding)")
    s.add_argument("spec", nargs="+", metavar="P X Y", help="plate and its own scan-pixel x y, repeated")
    s.add_argument("--half", type=float, default=200, help="half-size of the window, scan px (default 200)")
    s.add_argument("--zoom", type=float, default=1.0, help="output pixels per scan pixel (default 1)")
    s.add_argument("--grid", type=int, default=25, help="grid step, scan px; 0 for none (default 25)")
    s.add_argument("--no-recolour", action="store_true", help=NO_RECOLOUR)

    s = sub.add_parser("seam-composite", parents=[common],
                       help="the finished mosaic around a point with plate boundaries")
    s.add_argument("x", type=float)
    s.add_argument("y", type=float)
    s.add_argument("plates", type=int, nargs="*", help="plates to composite (default all)")
    s.add_argument("--half", type=float, default=400, help="half-size of the window, mosaic px (default 400)")
    s.add_argument("--zoom", type=float, default=1.0, help="output pixels per mosaic pixel (default 1)")
    s.add_argument("--grid", type=int, default=100, help="grid step, mosaic px; 0 for none (default 100)")
    s.add_argument("--no-corrections", action="store_true", help="ignore local corrections")
    s.add_argument("--no-recolour", action="store_true", help=NO_RECOLOUR)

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
    s.add_argument("--scan", action="store_true",
                   help="positions are each plate's own scan pixels (from scan-panels); no fit needed")

    s = sub.add_parser("overview", parents=[common], help="one sheet of all plates with scan-pixel grids")
    s.add_argument("plates", nargs="?", help="subset of plates, e.g. 13-15 or 3,7,9 (default all)")
    s.add_argument("--extra", action="append", help="another scan to add, such as the index map (repeatable)")
    s.add_argument("--width", type=int, default=600, help="width of each plate's tile, px (default 600)")
    s.add_argument("--grid", type=int, default=500, help="grid step, scan px; 0 for none (default 500)")

    s = sub.add_parser("where", parents=[common],
                       help="convert a point between plate scan pixels, the mosaic frame and a render")
    s.add_argument("values", nargs="+", metavar="V",
                   help="P X Y (plate scan px to mosaic), with --to: P X Y (mosaic to plate P), "
                        "with --render FILE: U V (render pixel to mosaic)")
    s.add_argument("--to", action="store_true", help="X Y is a mosaic-frame position; give plate P's scan pixel")
    s.add_argument("--render", metavar="FILE", help="U V is a pixel of this rendered image")

    s = sub.add_parser("fork", parents=[common],
                       help="make a working copy that reads the same scans (for parallel seam checks)")
    s.add_argument("dir", help="new directory for the copy")

    s = sub.add_parser("merge", parents=[common],
                       help="bring working copies' control-file changes back into the project")
    s.add_argument("copies", nargs="+", help="working copies made by fork")

    s = sub.add_parser("seams", parents=[common],
                       help="per-seam check of the control features, and where each seam is")
    s.add_argument("--pair", help="only this seam, e.g. 8-9")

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
            "panels": cmd_panels, "scan-panels": cmd_scan_panels, "seam-composite": cmd_seam_composite, "profile": cmd_profile,
            "pick": cmd_pick, "line": cmd_line, "overview": cmd_overview, "where": cmd_where,
            "seams": cmd_seams, "fork": cmd_fork, "merge": cmd_merge}


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return COMMANDS[args.cmd](args)
    except AtlasError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
