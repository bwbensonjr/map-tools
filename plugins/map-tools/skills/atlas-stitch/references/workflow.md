# Workflow

The full procedure for stitching an atlas, step by step. Commands are run in
the project directory, or with `--project DIR`.

## 1. Set up the project

```bash
uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_stitch.py" init my-atlas
```

This writes `atlas.toml`, `control_points.csv` and `control_lines.csv` from
templates; it never overwrites existing files. Then:

- **Scans.** Put the plate scans in `my-atlas/scans/`, or set `scans.dir` to
  where they already are (they are read in place). When the atlas is online
  (a library catalog, viewer, IIIF manifest or image link) and the scans are
  not on disk yet, use the `map-tools:atlas-fetch` skill first. It downloads
  the plates into `my-atlas/scans/` as `plate-N.jpg`, the names this
  template's `[scans]` settings expect, and keeps `pages.csv` as a record of
  where each scan came from. Do not commit the scans.
- **Plate numbers.** Use the atlas's own plate numbers. Map them to files with
  `scans.pattern` and `scans.offset` (for example plate N is
  `drs-<6592070+N>.jpg`), or per plate with `[plate.N] scan = "..."`.
- **Plates.** List only the plates to stitch in `plates`. Leave out the title
  page, index map and plates that do not join the rest.
- **Anchor.** Choose a plate near the middle of the area as `anchor`: its
  pixels become the mosaic frame, and errors spread outward from it.
- **Content rule.** Keep `rule = "colour"` for hand-coloured atlases. Use
  `"frame"` for uncoloured ones.

Look at two or three scans first (downscaled) to see the plate layout, the
frame, the margins, and where the book edges show.

## 2. Record plate adjacency from the index map

Most atlases open with an index map: the city outline divided into numbered
plate rectangles. Read it and list every pair of plates whose rectangles share
an edge or overlap, in `adjacency`:

```toml
adjacency = [[13, 14], [13, 12], [13, 9], [13, 8], [14, 15], [8, 9]]
```

Include pairs that only touch at a corner if their plates overlap on the
page. This list is the checklist for the seam checks: every pair in it must be
inspected before the final render. Plates often run at different angles from
their neighbours (one plate can be rotated 60 degrees or more relative to the
next), and the index map shows which way each is turned. Note that down; it
tells you where to look for a shared area on each scan.

## 3. Seed control features

Before the first solve there is no fit, so seed features are read in each
plate's **own scan pixels** with `panels --raw`:

```bash
uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_stitch.py" panels 1270 1288 9 --raw --half 150 --grid 25
```

For each seam in `adjacency`:

1. On a downscaled view of each scan, find the strip both plates draw: near
   the frame edge that faces the neighbour. Plates overlap by a block or two.
2. Pick at least **three features per seam**, spread along it: near both ends
   and the middle. Prefer, in order:
   - symbols drawn on both plates, such as fire hydrants, lamp posts and
     survey marks;
   - corners of buildings drawn identically on both;
   - street intersections only as a last resort, and only for the first seeds
     (see [pitfalls.md](pitfalls.md)).
3. Read each feature's position on each plate with `panels --raw`, zoomed in
   (`--half 60 --zoom 3`), centred on your rough estimate.
4. Append one row per plate to `control_points.csv`:
   ```
   hydrant_inman_hampshire,13,420,925
   hydrant_inman_hampshire,14,3975,1085
   ```
   The same name on several plates links all of them. A feature on three
   plates gives three pairs.

Seeds only need to be good enough for the first solve (within 20-30 px);
the seam checks refine them.

## 4. Validate

```bash
uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_stitch.py" validate
```

Fix every error: unknown plates, malformed or duplicate rows, and plates not
connected to the anchor. Warnings to act on:
- **unconstrained seams**: an `adjacency` pair with no shared feature.
  Add features or the seam will not be checked by the fit.
- **points seen on one plate only**: the solve ignores them, so a name was
  probably mistyped.
- **plates with few constraint rows**: add features so each plate has at
  least two shared points, ideally far apart.

## 5. Solve

```bash
uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_stitch.py" solve
```

Read the report:
- **Global fit residuals**, worst first, each with its feature name and plate
  pair, then the rms, max and count. These are before local corrections, so
  they show how well the features agree with one affine per plate. A single
  residual far above the rest (marked `<--`) is usually a misread feature:
  check it in `panels` before trusting it. Try `solve --exclude NAME` to see
  the fit without it.
- **Plates**: fitted scale, rotation and anisotropy. Scale far from 1 or
  anisotropy above 1.05 is flagged. It is either a misread feature or a plate
  drawn at a different nominal scale (an inset); confirm which.
- **Local corrections**: the largest correction and where it is, a warning
  above 40 px, and the worst disagreement after corrections. That should be
  under about 5 px.

## 6. Preview

```bash
uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_stitch.py" render --scale 0.1 --labels
```

Open the preview and check:
- every plate is roughly where the index map puts it, at the right angle;
- no title cartouche, margin, frame line or brown book edge shows inside the
  map;
- no neighbour's blank paper covers a plate's drawn area.

If a plate's content is wrong, fix its config (see
[config.md](config.md)): a manual `frame`, `add_content` for an unshaded area
touching the frame, `remove_content` for a coloured legend. Then render again.

## 7. Check every seam

For each pair in `adjacency`, in turn:

1. Find a mosaic position on the seam (from the labelled preview: output
   pixel / scale + origin, where origin is in the `.json` file next to the
   render), and look at the finished seam:
   ```bash
   uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_stitch.py" seam-composite 2900 3200 --half 500
   ```
2. Follow the red seam line. Wherever a street jogs, a block edge doubles, or
   a building is cut short, measure the disagreement with `panels` (symbols) or
   `profile` (street lines), record it with `pick` or `line`, and solve again.
3. Re-run the same seam-composite and confirm the seam improved. If it got
   worse, the new feature is wrong: exclude it, re-read it, and fix the row.

Work outward from the anchor. A fix on an inner seam moves the outer plates.
When a plate is fixed, re-check its other seams too.

[seam-inspection.md](seam-inspection.md) covers reading panels and profiles in
detail.

## 8. Final render and report

When every seam in `adjacency` has been checked and joins:

```bash
uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_stitch.py" render --scale 0.5 --out mosaic-half.jpg
uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_stitch.py" render --scale 1.0 --quality 92 --out mosaic.jpg
```

Full scale needs several GB of memory for a large atlas. Use 0.5 for working
copies. `--plates 3-7` renders a subset.

Report to the user:
- the output path and size;
- the number of control features, the final rms and max global residual, and
  the worst disagreement after corrections;
- any seam that is still doubtful, and why (for example, no shared symbols
  along it).
