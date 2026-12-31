# Changelog

Versions of the `map-tools` plugin. The version is set in
`plugins/map-tools/.claude-plugin/plugin.json`; installed users receive a
change only when it is raised.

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
