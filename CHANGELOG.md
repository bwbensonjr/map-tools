# Changelog

Versions of the `map-tools` plugin. The version is set in
`plugins/map-tools/.claude-plugin/plugin.json`; installed users receive a
change only when it is raised.

## 0.3.0

Lessons from stitching the Cambridge 1916, Boston 1912 and Somerville 1874
atlases, folded into `atlas-stitch`:

- **Breaking:** `fit.correction_radius` now defaults to 300 px (was 600).
  Projects that relied on the default should set `correction_radius = 600`
  to keep their fit; `validate` notes when the key is not set.
- `[recolour]` mutes hand-coloured boundary lines (a hue range to grey or to
  the paper tone) in everything shown, without writing modified scans and
  without moving seams. `max_width` keeps wider fills of the same hue
  (Bromley brick buildings). Per plate: `recolour = false` or its own table.
  `--no-recolour` on `panels`, `scan-panels`, `seam-composite` and `render`
  shows the original (issue #4).
- Per-plate overrides take polygons as well as rectangles, and gain
  `content` (a polygon that is the plate's content), `clip` (the plate shows
  nothing outside it), `blank` (painted with paper tone), `rule`,
  `min_saturation`, `min_value` and `nominal_scale` (checked by `solve` and
  `seams`).
- A per-plate cache in `.cache/` (frame boxes, reduced copies, content
  masks, paper tone) means later commands no longer decode every scan;
  `seam-composite` and `render` decode only the plates that supply pixels.
  About 5 times faster per `seam-composite` on the 16-plate example, with
  identical output. `init` writes a `.gitignore` for `debug/` and `.cache/`.
- New commands: `scan-panels` (each plate around its own scan position, for
  seeding), `pick --scan` (record seeds in scan pixels), `overview` (all
  plates on one sheet with scan-pixel grids), `where` (convert between plate
  scan pixels, the mosaic frame and a render's pixels), `seams` (per-seam
  check of the features before or after a solve, with the `seam-composite`
  command for each seam), and `fork` / `merge` (working copies for parallel
  seam checks by subagents).
- Workflow and pitfalls updated: overview and seam notes, seeds checked with
  `seams` before the first solve, parallel seam checks, index map as a
  clipped plate, content polygons for barely coloured atlases, insets,
  hydrant stamps placed apart, seams that meet only across water.

`atlas-fetch`:

- `list` accepts a Library of Congress `www.loc.gov/resource/...` link. It
  never requests that page (it blocks scripts): it builds the item's
  `tile.loc.gov` image template from the resource id, checks one page, and
  lists pages until three ids in a row are missing (or over `--range`).
- While `list` checks ids, a 5xx answer is retried once and the id is then
  reported missing, instead of five retries of up to a minute in all
  (tile.loc.gov answers 500 or 503 for some missing ids).
- `sources.md` documents LoC image ids, page names and plate offsets.

## 0.2.0

- New skill `atlas-fetch`: download the plates of a digitized map atlas from
  a library or archive over IIIF (manifest, image link, or URL template with
  an id range) into an `atlas-stitch` project. `list` writes an editable
  `pages.csv` with plate numbers read from page labels; `fetch` saves
  `plate-N.jpg` and `index.jpg` at full resolution (or at most `--max-size`
  px) with resume, size checks, polite rate limiting, retries, and a
  piecewise fallback for servers that cap image size (Harvard sends at most
  5000 px in one piece).
- `atlas-stitch` now points to `atlas-fetch` when the atlas is online and the
  scans are not on disk.

## 0.1.0

- New skill `atlas-stitch`: stitch the scanned plates of a bound map atlas
  into one mosaic from hand-read control points and street lines, with a
  global affine fit per plate, local corrections, nearest-content
  compositing, and seam-inspection commands (`panels`, `seam-composite`,
  `profile`, `pick`, `line`).
