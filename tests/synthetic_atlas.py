"""Synthetic atlas plates with known geometry, for testing without real scans.

A "world" street-grid map (coloured blocks, black block outlines, blue
hydrant symbols, unshaded parks) is cut into overlapping plates laid out on a
grid. Each plate draws the colour fills of its own region only, as real
atlas plates leave their neighbours' areas blank, but draws streets and
hydrants everywhere inside its frame. A plate's page holds the map seen
through its known world-to-page transform (rotation, scale, optional stretch
and smooth distortion), a printed frame, a title box above the frame, and a
brown book-edge band at the page border.

Ground truth: every world feature's page position on every plate, and the
anchor plate's page position, which is the mosaic frame.
"""

import dataclasses
import math
from pathlib import Path

import cv2
import numpy as np

PAD = 60            # world margin around the street grid
PITCH = 150         # street spacing
BLOCK_INSET = 15    # half street width
CELL = (900, 750)   # each plate's own region, world px
OVERLAP = 200       # frame reach past the own region on interior sides
MARGIN = (110, 130, 110, 110)  # page margin left, top, right, bottom
FRAME_THICK = 6
BAND = 35           # book-edge band width
BAND_BGR = (45, 75, 125)
HYDRANT_BGR = (200, 70, 20)
HYDRANT_R = 7
COLOURS = [(170, 150, 245), (120, 220, 240), (140, 225, 160)]  # pink, yellow, green (BGR)
BOUNDARY_BGR = (120, 40, 230)  # saturated pink ward line, hue about 335 degrees
BOUNDARY_W = 6                  # world px
INSET_BGR = (60, 60, 60)


@dataclasses.dataclass
class SyntheticAtlas:
    root: Path
    plates: list
    anchor: int
    grid: tuple                  # (cols, rows)
    world_size: tuple
    affine: dict                 # plate -> 2x3 world -> page (without distortion)
    distortion: dict             # plate -> (amp, wavelength, phase_x, phase_y)
    frames: dict                 # plate -> (x0, y0, x1, y1) page px
    titles: dict                 # plate -> (x0, y0, x1, y1) page px
    own: dict                    # plate -> (x0, y0, x1, y1) world px
    page_size: dict              # plate -> (w, h)
    features: dict               # name -> world (x, y)
    truth_rows: list             # (name, plate, x, y) exact page px
    rows: list                   # (name, plate, x, y) as written (with noise)
    misread: tuple | None        # (name, plate) of the misread row
    parks: dict                  # "enclosed" / "edge" -> (plate, world rect)
    boundaries: list = dataclasses.field(default_factory=list)  # world ((x0, y0), (x1, y1)) pink lines
    inset: tuple | None = None   # (plate, page rect) of a dark inset box

    def distort(self, p, uv):
        amp, L, px, py = self.distortion[p]
        uv = np.asarray(uv, float).reshape(-1, 2)
        if not amp:
            return np.zeros_like(uv)
        return amp * np.stack([np.sin(2 * math.pi * uv[:, 1] / L + px),
                               np.sin(2 * math.pi * uv[:, 0] / L + py)], -1)

    def page_of(self, p, X):
        """Page pixels on plate p of world points X: solves u + D(u) = A X."""
        X = np.asarray(X, float).reshape(-1, 2)
        A = self.affine[p]
        target = X @ A[:, :2].T + A[:, 2]
        u = target.copy()
        for _ in range(30):
            u = target - self.distort(p, u)
        return u

    def world_of(self, p, uv):
        uv = np.asarray(uv, float).reshape(-1, 2)
        A = cv2.invertAffineTransform(self.affine[p])
        q = uv + self.distort(p, uv)
        return q @ A[:, :2].T + A[:, 2]

    def mosaic_of(self, X):
        """True mosaic-frame position (anchor page px) of world points X."""
        return self.page_of(self.anchor, X)

    def owner(self, X):
        x, y = X
        for p, (x0, y0, x1, y1) in self.own.items():
            if x0 <= x < x1 and y0 <= y < y1:
                return p
        return None

    def page_rect_of(self, p, world_rect):
        x0, y0, x1, y1 = world_rect
        c = self.page_of(p, [[x0, y0], [x1, y0], [x0, y1], [x1, y1]])
        return (*c.min(axis=0), *c.max(axis=0))

    @property
    def project(self):
        return self.root


def _blocks(nx, ny):
    for bx in range(nx):
        for by in range(ny):
            x0 = PAD + bx * PITCH + BLOCK_INSET
            y0 = PAD + by * PITCH + BLOCK_INSET
            yield bx, by, (x0, y0, x0 + PITCH - 2 * BLOCK_INSET, y0 + PITCH - 2 * BLOCK_INSET)


def build_atlas(root, cols=2, rows=2, anchor=1, rotations=None, scales=None, stretch=None,
                distortion=0.0, noise=0.0, misread=False, seed=0, correction_radius=150,
                boundary=False, inset=False):
    """Write a synthetic atlas project into root and return its ground truth."""
    root = Path(root)
    (root / "scans").mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    n = cols * rows
    plates = list(range(1, n + 1))
    rotations = rotations or [0.0] * n
    scales = scales or [1.0] * n
    stretch = stretch or [0.0] * n
    cw, ch = CELL
    world_w, world_h = cols * cw + 2 * PAD, rows * ch + 2 * PAD
    nbx, nby = cols * cw // PITCH, rows * ch // PITCH

    own = {}
    for r in range(rows):
        for c in range(cols):
            p = r * cols + c + 1
            own[p] = (PAD + c * cw, PAD + r * ch, PAD + (c + 1) * cw, PAD + (r + 1) * ch)

    # Parks on plate 1: one enclosed by its own blocks, one at its top edge
    # running to the seam with plate 2 (touching the frame, so not enclosed).
    enclosed = (2, 2)
    edge_blocks = {(4, 0), (5, 0)} if cols > 1 else set()
    parks = {"enclosed": (1, (PAD + 2 * PITCH, PAD + 2 * PITCH, PAD + 3 * PITCH, PAD + 3 * PITCH))}
    if edge_blocks:
        parks["edge"] = (1, (PAD + 4 * PITCH + BLOCK_INSET, PAD, PAD + 6 * PITCH, PAD + PITCH - BLOCK_INSET))
    colour_of = {(bx, by): COLOURS[int(rng.integers(len(COLOURS)))] for bx, by, _ in _blocks(nbx, nby)}

    # Pink ward boundaries along the streets that divide the plates' own regions.
    boundaries = []
    if boundary:
        for c in range(1, cols):
            boundaries.append(((PAD + c * cw, PAD), (PAD + c * cw, world_h - PAD)))
        for r in range(1, rows):
            boundaries.append(((PAD, PAD + r * ch), (world_w - PAD, PAD + r * ch)))

    features = {}
    for i in range(nbx + 1):
        for j in range(nby + 1):
            if (i + j) % 2 == 0:
                features[f"h{i}_{j}"] = (PAD + i * PITCH, PAD + j * PITCH)

    def world_raster(p):
        img = np.full((world_h, world_w, 3), 255, np.uint8)
        x0o, y0o, x1o, y1o = own[p]
        for bx, by, (x0, y0, x1, y1) in _blocks(nbx, nby):
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            park = (bx, by) == enclosed or (bx, by) in edge_blocks
            if x0o <= cx < x1o and y0o <= cy < y1o and not park:
                cv2.rectangle(img, (x0, y0), (x1, y1), colour_of[bx, by], -1)
            cv2.rectangle(img, (x0, y0), (x1, y1), (0, 0, 0), 2)
        for a, b in boundaries:
            cv2.line(img, a, b, BOUNDARY_BGR, BOUNDARY_W, lineType=cv2.LINE_AA)
        for X, Y in features.values():
            cv2.circle(img, (X, Y), HYDRANT_R, HYDRANT_BGR, -1, lineType=cv2.LINE_AA)
        return img

    affine, dist, frames, titles, sizes = {}, {}, {}, {}, {}
    for p in plates:
        x0, y0, x1, y1 = own[p]
        r, c = divmod(p - 1, cols)
        fx0 = x0 - (OVERLAP if c > 0 else 0)
        fx1 = x1 + (OVERLAP if c < cols - 1 else 0)
        fy0 = y0 - (OVERLAP if r > 0 else 0)
        fy1 = y1 + (OVERLAP if r < rows - 1 else 0)
        s = 1.0 if p == anchor else scales[p - 1]
        th = 0.0 if p == anchor else math.radians(rotations[p - 1])
        st = 0.0 if p == anchor else stretch[p - 1]
        FW, FH = int(round((fx1 - fx0) * s)), int(round((fy1 - fy0) * s))
        ml, mt, mr, mb = MARGIN
        W, H = FW + ml + mr, FH + mt + mb
        frames[p] = (ml, mt, ml + FW, mt + FH)
        sizes[p] = (W, H)
        L = np.diag([1 + st, 1 - st]) @ (s * np.array([[math.cos(th), -math.sin(th)],
                                                        [math.sin(th), math.cos(th)]]))
        cw_ = np.array([(fx0 + fx1) / 2, (fy0 + fy1) / 2])
        cp = np.array([ml + FW / 2, mt + FH / 2])
        affine[p] = np.hstack([L, (cp - L @ cw_)[:, None]])
        amp = 0.0 if p == anchor else distortion
        dist[p] = (amp, 1400.0, float(rng.uniform(0, 2 * math.pi)), float(rng.uniform(0, 2 * math.pi)))
        tw = 300
        titles[p] = (W // 2 - tw // 2, 55, W // 2 + tw // 2, 115)

    atlas = SyntheticAtlas(root=root, plates=plates, anchor=anchor, grid=(cols, rows),
                           world_size=(world_w, world_h), affine=affine, distortion=dist, frames=frames,
                           titles=titles, own=own, page_size=sizes, features=features, truth_rows=[],
                           rows=[], misread=None, parks=parks, boundaries=boundaries)

    for p in plates:
        W, H = sizes[p]
        uu, vv = np.meshgrid(np.arange(W, dtype=np.float64), np.arange(H, dtype=np.float64))
        q = atlas.world_of(p, np.stack([uu.ravel(), vv.ravel()], -1))
        mapx = q[:, 0].reshape(H, W).astype(np.float32)
        mapy = q[:, 1].reshape(H, W).astype(np.float32)
        page = cv2.remap(world_raster(p), mapx, mapy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT,
                         borderValue=(255, 255, 255))
        fx0, fy0, fx1, fy1 = frames[p]
        keep = np.zeros((H, W), bool)
        keep[fy0 + 3:fy1 - 3, fx0 + 3:fx1 - 3] = True
        page[~keep] = 255
        cv2.rectangle(page, (fx0, fy0), (fx1, fy1), (0, 0, 0), FRAME_THICK)
        tx0, ty0, tx1, ty1 = titles[p]
        cv2.rectangle(page, (tx0, ty0), (tx1, ty1), (0, 0, 0), 2)
        cv2.putText(page, f"PLATE {p}", (tx0 + 70, ty1 - 18), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 0), 2)
        if inset and p == 1:
            # A dark sub-plan box in plate 1's own area, well inside its frame.
            ix0, iy0 = fx0 + 250, fy0 + 250
            box = (ix0, iy0, ix0 + 220, iy0 + 160)
            cv2.rectangle(page, box[:2], box[2:], INSET_BGR, -1)
            atlas.inset = (p, box)
        page[:BAND] = BAND_BGR
        page[-BAND:] = BAND_BGR
        page[:, :BAND] = BAND_BGR
        page[:, -BAND:] = BAND_BGR
        cv2.imwrite(str(root / "scans" / f"plate-{p}.png"), page)

    inset = 30
    for name, X in sorted(features.items()):
        seen = []
        for p in plates:
            u = atlas.page_of(p, X)[0]
            fx0, fy0, fx1, fy1 = frames[p]
            if fx0 + inset < u[0] < fx1 - inset and fy0 + inset < u[1] < fy1 - inset:
                seen.append((p, u))
        if len(seen) < 2:
            continue
        for p, u in seen:
            atlas.truth_rows.append((name, p, float(u[0]), float(u[1])))
    for name, p, x, y in atlas.truth_rows:
        if noise:
            a = rng.uniform(0, 2 * math.pi)
            m = rng.uniform(1.0, 2.0)
            x, y = x + m * math.cos(a), y + m * math.sin(a)
        atlas.rows.append((name, p, x, y))
    if misread:
        # Misread one copy of a feature on a non-anchor plate by 60 px.
        k = next(i for i, r in enumerate(atlas.rows) if r[1] != anchor
                 and sum(1 for q in atlas.rows if q[0] == r[0]) >= 2)
        name, p, x, y = atlas.rows[k]
        atlas.rows[k] = (name, p, x + 60 / math.sqrt(2), y + 60 / math.sqrt(2))
        atlas.misread = (name, p)

    with (root / "control_points.csv").open("w") as f:
        f.write("# Synthetic ground-truth hydrants\npoint,plate,x,y\n")
        for name, p, x, y in atlas.rows:
            f.write(f"{name},{p},{x:.2f},{y:.2f}\n")
    adjacency = []
    for p in plates:
        r, c = divmod(p - 1, cols)
        if c + 1 < cols:
            adjacency.append([p, p + 1])
        if r + 1 < rows:
            adjacency.append([p, p + cols])
    (root / "atlas.toml").write_text(
        f'plates = "1-{n}"\n'
        f"anchor = {anchor}\n"
        f"adjacency = {adjacency}\n\n"
        "[scans]\n"
        'dir = "scans"\n'
        'pattern = "plate-{n}.png"\n'
        "offset = 0\n\n"
        "[content]\n"
        'rule = "colour"\n'
        "close_px = 60\n\n"
        "[fit]\n"
        f"correction_radius = {correction_radius}\n\n"
        "[render]\n"
        "scale = 0.25\n"
    )
    return atlas


def small_atlas(root):
    """Four plates, exact similarities, no noise."""
    return build_atlas(root, cols=2, rows=2, anchor=1, rotations=[0, 2.0, -1.5, 3.0],
                       scales=[1.0, 0.97, 1.03, 1.0], seed=1)


def noisy_atlas(root):
    """Six plates with stretch, smooth distortion, 1-2 px noise and one 60 px misread."""
    return build_atlas(root, cols=3, rows=2, anchor=2, rotations=[1.0, 0, -2.0, 2.5, -1.0, 1.5],
                       scales=[1.02, 1.0, 0.98, 1.01, 0.99, 1.03],
                       stretch=[0.01, 0, -0.012, 0.015, 0.008, -0.01],
                       distortion=6.0, noise=True, misread=True, seed=2)
