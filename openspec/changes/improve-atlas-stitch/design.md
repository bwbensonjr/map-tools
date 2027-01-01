# Design

## Context

Everything lives in one script, `atlas_stitch.py`, run with `uv` (OpenCV and NumPy only). Observations that shape the approach:

- `Atlas.image()` decodes a full-resolution scan on every call, and nothing is cached across processes. `composite()` filters plates by `plate_bounds()` → `page_rect()` → `frame_box()` → `small()`, so every `seam-composite` and `render` decodes **every** scan just to learn frame boxes. Then `label_map()` builds a content mask for every plate near the window. On the 35 to 37 plate atlases this was the main cost of each of the roughly 80 seam-composite calls.
- Overrides (`add_content`, `remove_content`) are rectangles drawn with `cv2.rectangle`. The page mask (`rect_mask(page_rect)`) is a rectangle too.
- Content and frame detection read `small()`. Panels, seam-composite and render read `image()`. So a colour change can be put on one path only.
- In Bromley atlases, brick buildings are filled pink to red: the same hue as the ward lines in issue #4. The issue's default (`hue = [340, 15]`, `min_saturation = 80`) applied inside `image()` would strip brick fills and remove them from content, which would move seams.
- The downstream workarounds are exact specifications of what worked: the HSV ramps in `make_derived_scans.py` and `make_index_park.py`, the polygons in `content_polygons.json`, and the per-seam similarity check in the session's `seamcheck.py`.

## Goals / Non-Goals

**Goals:**
- Every behaviour in the delta specs, inside the one script, with no new dependencies.
- No change to the output of existing projects, apart from the documented correction-radius default.

**Non-Goals:**
- Automatic detection of boundary lines by shape, beyond the width limit.
- Automatic seam finding by image analysis. `seams` uses control features and plate geometry only.
- Locking or concurrency control between working copies. Copies are independent, and conflicts show up at merge.
- Migrating the `historical-maps` projects. That is a follow-up in that repository.

## Decisions

### Recolour on the display path, not in `image()`
A new `Atlas.display(plate, pixels, to_scan)` applies recolour and blanking to pixels that are about to be shown. `image()`, `small()`, content and frame detection keep the original colours. This follows the issue's alternative ("apply it only at render time, if content detection should still use the colour"). The spec requires it (recolour does not move seams), because of the brick-fill problem above.
*Alternative:* recolour in `image()` as the issue first proposed. Rejected: content masks would change with the colour settings.

### Recolour after warping
Recolour is a per-pixel HSV operation, so it is applied to each plate's warped output inside `composite()` and `cmd_panels()`, not to the full-resolution scan. The cost then scales with the output size: a 0.1 preview recolours about 1 percent of the pixels. The width limit is a morphological step, so its `max_width` (scan px) is multiplied by the plate's effective output scale (`|S·T_p|`, or the zoom for panels). Interpolation at line edges gives a slightly softer mask, and the saturation ramp already absorbs that.
*Alternative:* recolour the full scan once and cache it. Rejected: it means a second full set of scans on disk, which is what the issue wants to avoid.

### Colour model
Config hues are in degrees 0 to 360. They are halved to OpenCV's 0 to 179 scale, and wrap through 0 when `hue[0] > hue[1]`. The weight is `w = clip((s - min_saturation) / soft, 0, 1)` for pixels in the hue range with `v >= min_value` (default 100, which leaves dark ink alone, as `make_derived_scans.py` does with `MIN_VALUE`). The targets:
- `grey`: saturation becomes `s·(1-w) + paper_s·w`, and hue is set to the paper hue where `w > 0`. Value is kept. This matches the working Somerville result.
- `paper`: BGR blends toward the plate's paper tone by `w`. This matches `make_index_park.py`.

Keys: `hue`, `min_saturation` (default 80), `min_value` (100), `soft` (60), `to` (`"grey"`), `max_width` (0 = off). `[plate.N] recolour` is `false`, or a table with the same keys. A plate table replaces the atlas-wide one whole, with no merging of keys, so what a plate gets is clear.

### Thin-line limit
`m` = in-range mask. `fills = dilate(open(m, ellipse(max_width + 1)), 3x3)`. The weight is zeroed where `fills` is set. The opening keeps only areas wider than the limit. The small dilation keeps their anti-aliased rims from being greyed.

### Paper tone per plate
The paper tone is the median BGR of the pixels inside the frame of the reduced copy with `S < 60` and `V > 150`. It is cached with the plate's geometry. `blank` regions and `to = "paper"` use it. `make_derived_scans.py` took the median of a ring around each box; a per-plate tone is simpler and was close enough in the Somerville tests.

### Regions: rectangles or polygons
The parser `region(value, key)` accepts 4 numbers (a rectangle) or a list of 3 or more `[x, y]` pairs (a polygon), and stores them as polygons. One rasteriser, `fill_region(mask, region, scale, value)`, uses `cv2.fillPoly`. `add_content`, `remove_content`, `content`, `clip` and `blank` all use it. Existing rectangle configs rasterise identically: a rectangle is filled as its 4-corner polygon with the same integer rounding.

### Page mask becomes a raster
`page_mask(plate, s)` = `rect_mask(page_rect)` ∩ `clip` (when set). `label_map()` and `warp_plate()` use it in place of `rect_mask(page_rect)`. `plate_bounds()` uses the clip's bounding box when it is set, so a clipped index plate is not pulled into every window.

### Per-plate content settings
`content_settings(plate)` merges `[plate.N] rule / min_saturation / min_value` over `[content]`. The `content` polygon, when set, replaces the rule's mask before add and remove apply.

### Nominal scale
`[plate.N] nominal_scale` (default 1.0). Solve flags `|scale / nominal - 1| > SCALE_TOL`. `seams` expects the ratio `nominal_b / nominal_a`. This replaces the hard-coded `nominal = {33: 1.25, ...}` in the Boston session's helper.

### Disk cache
`<project>/.cache/plates/<plate>/` holds `geom-<key>.json` (shape, book edges, frame box, paper tone), `small-<key>.png` (lossless, so detection sees the same pixels as before) and `content-<key>.png`. The key is a hash of: the script's `CACHE_VERSION`, the resolved scan path, its size and `mtime_ns`, and the config values each item depends on. Geometry depends on `[frame]`, `[page]` and the plate's `frame`. Content depends on the content settings and on `add_content`, `remove_content` and `content`. Content gets its own sub-key, so changing an override rebuilds only that mask. The reduced copy is built once from a full decode plus `INTER_AREA`, exactly as before. `IMREAD_REDUCED_COLOR_4` was tried in planning but rejected during implementation: it does not give the exact full-resolution size, and its pixels differ slightly from the area-averaged copy, which would shift frame detection. `frame_box` and `shape` come from `geom.json`, so filtering plates for a window decodes nothing. Full-resolution decodes happen only in `composite()` and `panels` for plates that pass the filter. `init` writes a `.gitignore` with `debug/` and `.cache/`, and the docs say the cache can be deleted at any time. A stale entry can only occur if a scan is rewritten with the same size and mtime, which is not a realistic case.
*Alternative:* an in-process cache only. Rejected: each command is a separate process.

### New commands
- `scan-panels P X Y [P X Y ...]`: uses the same window and grid code as panels, with an identity transform per plate and that plate's own centre. `panels --raw X Y P...` becomes a thin call into it.
- `pick --scan NAME P X Y ...`: appends rows unchanged. It needs no fit files.
- `overview [P...] [--extra PATH ...] [--width W]`: reduced copies from the cache, a grid every 500 scan px labelled in scan px, the plate number tag, tiled in a near-square sheet. Extra paths are decoded reduced.
- `where P X Y` (plate → mosaic, global and corrected), `where --to P X Y` (mosaic → plate, inverse global, inside-page flag), `where --render FILE U V` (render pixel → mosaic via the side JSON).
- `seams [--pair A-B]`: for each adjacency pair, the shared points (and lines, counted only). A similarity fit of B's scan points to A's by complex least squares (as in `seamcheck.py`) gives scale ratio, rotation, rms and the worst point. A pair is flagged when `|ratio / expected - 1| > SCALE_TOL` (5 %, the same tolerance `solve` uses; 3 % flagged plates of the same nominal scale whose drawings differ by 3 %, as real plates do), when the rms is above `RESIDUAL_FLAG`, or when the worst residual is above twice that. After a solve, the seam position is the mean mosaic position of the shared features. With none, it is the centre of the overlap of the two plates' page bounds. The line ends with `seam-composite X Y A B --half H`, with H sized to the feature spread, clamped to 300 to 800.

### Working copies
`fork DIR`: copies `atlas.toml`, the control files and the fit files. It rewrites `scans.dir` (and any relative `plate.N.scan`) to absolute paths. It writes `fork.json` with the origin path, and `.fork/base/` with the control files as they were. `merge COPY...`:
1. For each copy, parse the base and the copy's current files into data rows (exact text) and comment lines.
2. Removed = base data rows missing from the copy's data rows. The reason is the copy's comment line that contains that row text (the brief asks subagents to comment out as `# reason: row`), or `removed in <copy>`.
3. Added = copy data rows not in the base.
4. Check for conflicts across all copies and the current project before writing anything. A conflict is the same `(name, plate)` (points) or `(name, a, b)` (lines) added with different coordinates.
5. Write the project files: removed rows are commented out in place with the reason, and added rows are appended under `# --- merged from <copy> ---`.

This is the logic of the Cambridge session's `merge.py`, plus the conflict check and the stored base. The session needed the stored base because it kept its base copies by hand.

### Correction radius default 300
All three projects used 300. `DEFAULTS["fit"]["correction_radius"]` and the template change to 300, and `config.md` and the pitfalls give the reason (feature spacing on these plates). The Cambridge example sets 600 explicitly and stays as it is.

## Risks / Trade-offs

- [Recolour after warping slightly changes the width limit's behaviour at very low preview scales (lines under 1 output px)] → The width limit is scaled, and the default `max_width = 0` is unaffected. The docs tell users to judge recolour at 0.5 or in seam-composite.
- [A wide hue range can still catch map colours, such as orange-pink fills] → The docs say to check with `--no-recolour` and to start narrow. A per-plate opt-out exists.
- [Cache grows with every config change] → Entries are small (a reduced JPEG and a mask per plate). A new key supersedes the old entry for that plate, and stale entries for the same plate are deleted when a new one is written.
- [Merge by exact row text misses a row a copy edited in place (changed coordinates, same name)] → That shows up as removed plus added, the right result. It is reported in the summary.
- [The correction-radius default change alters projects that relied on 600] → Flagged as BREAKING in the proposal and CHANGELOG. `validate` prints a note while the key is absent.

## Migration Plan

1. Ship in one plugin release (minor version bump, CHANGELOG lists the default change).
2. Existing configs keep working unchanged, apart from the radius default.
3. Follow-up in `historical-maps` (separate change): Boston drops `make_index_park.py`, points plate 37 at `scans-full/index.jpg` with `clip`, `recolour` and `nominal_scale`, and converts the control rows back to full-index pixels. Somerville drops `make_derived_scans.py`, `make_content.py`, `scans-derived/` and the generated bands, in favour of `[recolour]`, `[plate.12] blank` and `content` polygons. Both re-render and compare with the current mosaics.

Rollback: reinstall the previous plugin version. Project files stay valid for it, except for the new keys, which it reports as unknown.
