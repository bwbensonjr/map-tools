# Proposal

## Why

Stitching three real atlases with atlas-stitch (Cambridge 1916 and Boston 1912 Bromley, Somerville 1874 Hopkins, in `bwbensonjr/historical-maps`) needed one-off scripts around the skill each time. Issue #4 covers one of them: hand-coloured red and pink ward boundaries stand out at seams. Fixing it took two scripts and about 100 MB of derived scans. The session logs show more workarounds: generated staircases of hundreds of rectangles standing in for polygons, and throwaway helpers for plate-to-mosaic conversion, per-seam checks, locating seams, crops in each plate's own scan pixels, and merging subagents' work. Every `seam-composite` call (about 80 in those sessions) also decodes every full-resolution scan. The skill should do these things itself.

## What Changes

- **Recolour hand-coloured lines (issue #4).** A `[recolour]` table, overridable per plate, turns a hue range to grey or to the plate's paper tone as plates are read for display (panels, seam-composite, render). Content detection still sees the original colours, so pink or red building fills keep deciding seams. An optional maximum line width leaves wider fills (Bromley's pink brick buildings) untouched. `--no-recolour` on display commands shows the original.
- **Blank regions.** `[plate.N] blank` paints polygons or rectangles with the plate's paper tone, for insets and stamps that no neighbour covers (Somerville plate M).
- **Polygons in per-plate overrides.** `add_content` and `remove_content` accept polygons as well as rectangles. A new `content` key makes a polygon the plate's whole content. A new `clip` key keeps the plate from contributing anything outside a polygon, such as an index map used only to fill a park. This replaces `make_content.py` and Boston's 170-rectangle staircases.
- **Per-plate content rule and thresholds.** `[plate.N] rule`, `min_saturation` and `min_value` override `[content]` for one plate: faded overview plates, pale green parks.
- **Plate geometry cache.** Reduced copies, frame boxes, book edges and content masks are cached on disk and keyed by scan file and config. Inspection commands decode full-resolution scans only for plates in the window.
- **New inspection commands:**
  - `scan-panels P X Y [P X Y ...]`: each plate cut around its own scan-pixel position. It replaces the single shared centre of `panels --raw`, which does not suit seeding, since a feature sits at different scan pixels on each plate.
  - `overview`: a labelled contact sheet of all plates (and any extra scan such as the index) with scan-pixel grids.
  - `where`: converts between plate scan pixels, the mosaic frame, and pixels of a rendered image.
  - `seams`: one line per adjacency pair with a mosaic position on the seam, the feature count, and a pairwise similarity fit (scale ratio, rotation, rms, worst feature). It works before the first solve and prints the `seam-composite` command for each seam.
- **Working copies for parallel seam checks.** `fork DIR` makes a copy that reads the same scans. `merge COPY...` folds the copies' added and commented-out control rows back into the project. The skill documents how to split the seams of a large atlas among subagents.
- **Default correction radius 300 px** (was 600). All three projects lowered it to 300. **BREAKING** for projects that relied on the default: set `fit.correction_radius = 600` to keep the old behaviour. The bundled example sets it explicitly already.
- **atlas-fetch: Library of Congress links.** Found while checking that atlas-fetch can get the LoC copy of a Somerville atlas (`g3764sm.gla00253`). `list` accepts a `www.loc.gov/resource/...` link without requesting it: it builds the item's `tile.loc.gov` image template from the resource id, checks one page and lists the item. While `list` checks the ids of a range, it retries a 5xx only once, since tile.loc.gov answers 500 or 503 for some missing ids and five retries cost about a minute each. `sources.md` documents the id scheme, the `ca000001` page names and the plate offset.
- **Skill docs.** Pitfalls and workflow gain the Boston and Somerville lessons: using the index map as a plate for areas no plate draws, sub-plan insets, barely coloured atlases that need content polygons, hydrant stamps placed differently on neighbouring plates, adjoining-plate numbers printed at plate edges as a seam guide, and seams that meet only across water.

## Capabilities

### New Capabilities
- `atlas-stitch/recolour`: changing displayed plate colours: recolouring a hue range to grey or paper tone, per plate or atlas-wide, limited to thin lines if asked, and blanking regions with paper tone.
- `atlas-stitch/working-copies`: forking a project into working copies and merging their control-file changes back, for parallel seam checks.

### Modified Capabilities
- `atlas-stitch/atlas-config`: per-plate overrides accept polygons and gain `content`, `clip`, `blank`, `rule`, `min_saturation` and `min_value`. The default correction radius changes.
- `atlas-stitch/compositing`: `clip` limits where a plate contributes. Plate geometry is cached. Recolour applies to rendered pixels.
- `atlas-stitch/seam-inspection`: `scan-panels` replaces raw panels with a shared centre. New `overview`, `where` and `seams` commands. `--no-recolour` on display commands.
- `atlas-fetch/image-sources`: Library of Congress resource links as a source; one retry for 5xx while probing ids.
- `atlas-fetch/agent-skill`: guidance for Library of Congress resource links.
- `atlas-stitch/agent-skill`: the workflow uses `overview`, `scan-panels` and `seams` and describes parallel seam checks. Pitfalls record the Boston and Somerville lessons.

## Impact

- `plugins/map-tools/skills/atlas-stitch/scripts/atlas_stitch.py`: config loader, `Atlas.image`, content and page masks, composite, new commands, cache.
- `SKILL.md`, `references/{config,workflow,seam-inspection,pitfalls}.md`, `templates/atlas.toml`.
- `tests/`: synthetic atlas gains thin pink boundary lines and an inset. New tests for recolour, polygons, clip, cache, the new commands, fork and merge. Existing tests that rely on the 600 px default are updated.
- `examples/cambridge-1916-bromley`: unchanged config (it already sets `correction_radius = 600`).
- `plugins/map-tools/skills/atlas-fetch/scripts/atlas_fetch.py`, its `SKILL.md`, `references/sources.md` and `troubleshooting.md`; `tests/test_atlas_fetch_loc.py`.
- Plugin version bump and CHANGELOG entry.
- Downstream (`historical-maps`, not part of this change): Boston and Somerville can drop `make_index_park.py`, `make_derived_scans.py`, `make_content.py`, `scans-derived/` and the generated bands.
- No new dependencies (OpenCV and NumPy already used).
