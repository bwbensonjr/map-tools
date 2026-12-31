# Changelog

Versions of the `map-tools` plugin. The version is set in
`plugins/map-tools/.claude-plugin/plugin.json`; installed users receive a
change only when it is raised.

## 0.1.0

- New skill `atlas-stitch`: stitch the scanned plates of a bound map atlas
  into one mosaic from hand-read control points and street lines, with a
  global affine fit per plate, local corrections, nearest-content
  compositing, and seam-inspection commands (`panels`, `seam-composite`,
  `profile`, `pick`, `line`).
