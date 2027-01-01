---
name: atlas-stitch
description: Stitch the scanned plates (sheets, pages) of a bound map atlas into one continuous mosaic image. Covers fire-insurance and real-estate atlases (Sanborn, Bromley, Hopkins, Baist, roughly 1870-1930) whose plates each show part of a city, overlap a little, and are drawn at slightly different rotation and scale. Use when someone wants to join, combine, merge, mosaic or align several atlas plates or map sheets into one map, or fix seams in such a mosaic. Not for georeferencing a map to real-world coordinates, warping a map onto a modern basemap, or working on a single scanned map.
allowed-tools: Bash(uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_stitch.py" *)
---

# Atlas stitch

Joins the scanned plates of a bound atlas into one mosaic. Plates are aligned
from **control features you read by eye**: symbols and street lines that
neighbouring plates both draw. Then the plates are fitted (one affine per plate
plus a smooth local correction) and composited. Each output pixel comes from
the plate that actually draws that part of the map.

Everything runs through one script with `uv` (no install step):

```bash
uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_stitch.py" --help
```

Commands take `--project DIR` or run inside the project directory. All
positions on the command line are in the **mosaic frame**: the anchor plate's
scan pixels. Commands that write images print the path; open the image to look
at it.

## Workflow

Follow these steps in order. Details are in
[references/workflow.md](references/workflow.md).

1. **Set up the project.** Create it, put or point at the scans, and edit
   `atlas.toml` (plates, anchor near the middle, scan file pattern). If the
   atlas is online and the scans are not on disk, download them into the
   project with the `map-tools:atlas-fetch` skill first. Then look at every
   plate, and the index, on one sheet with `overview`.
   ```bash
   uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_stitch.py" init my-atlas
   uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_stitch.py" overview --extra scans/index.jpg
   ```
2. **Record plate adjacency** from the atlas's index map: every pair of plates
   that share a seam goes in `adjacency`. This list is what you must check
   later.
3. **Seed control features**: at least three per seam, spread along it. Before
   any solve, read each one in every plate's own scan pixels with
   `scan-panels` (one position per plate) and record it with `pick --scan`.
4. **Validate** until there are no errors, then check the seeds seam by seam
   with `seams`: a flagged seam names its worst feature; re-read it.
   ```bash
   uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_stitch.py" validate
   uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_stitch.py" seams
   ```
5. **Solve.** Read the report: worst residuals first, plates with
   implausible scale flagged, and the largest local correction.
   ```bash
   uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_stitch.py" solve
   ```
6. **Render a preview** and look at it. Check the overall layout and that no
   plate shows its margins, title or book edge.
   ```bash
   uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_stitch.py" render --scale 0.1 --labels
   ```
7. **Inspect every seam in `adjacency`** with `seam-composite`; `seams` prints
   where each one is and the command to run. Where streets jog, read the
   disagreement with `panels` and `profile`, record it with `pick` or `line`,
   then solve again and re-check that seam. Repeat until every seam joins. See
   [references/seam-inspection.md](references/seam-inspection.md).
8. **Final render and report.** Render only after the seam checks, at 0.5 for
   a working copy or 1.0 for the final. Then tell the user the output path, the
   final rms and worst disagreement after corrections, and any seam still
   doubtful.
   ```bash
   uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_stitch.py" render --scale 0.5 --out mosaic.jpg
   ```

## Commands

| Command | Purpose |
|---|---|
| `init DIR` | new project from templates; never overwrites |
| `validate` | check config and control files |
| `solve [--exclude a,b] [--no-corrections]` | fit; write `transforms.json`, `corrections.json` |
| `render [--scale S] [--plates 3-7] [--labels] [--no-corrections]` | composite the mosaic |
| `overview [P...] [--extra PATH]` | all plates on one sheet, scan-pixel grids |
| `scan-panels P X Y [P X Y ...]` | each plate around its own scan-pixel position (seeding) |
| `seams [--pair A-B]` | per-seam check of the features; where each seam is |
| `seam-composite X Y [P...] [--half H] [--zoom Z]` | finished mosaic around a point, seams drawn in red |
| `panels X Y P... [--half H] [--zoom Z] [--grid G]` | same mosaic window from each plate, side by side |
| `profile X Y P... [--axis h\|v] [--half H]` | dark-line positions across a street, per plate |
| `pick NAME P X Y [P X Y ...] [--scan]` | record a feature from panel (or scan-panel) readings |
| `line NAME A B X Y DX DY ANGLE` | record a street line offset across the street |
| `where P X Y`, `where --to P X Y`, `where --render F U V` | convert a point between frames |
| `fork DIR`, `merge COPY...` | working copies for parallel seam checks, and folding them back |

On a large atlas, split the seam checks among subagents, each in a `fork`ed
copy, and `merge` the copies back: see "Large atlases" in
[references/workflow.md](references/workflow.md).

Display commands take `--no-recolour` to show the original colours. Use
these commands instead of writing your own scripts to crop scans, convert
coordinates, locate seams or check seeds.

Example commands with real arguments:

```bash
uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_stitch.py" scan-panels 13 420 925 14 3975 1085 --half 60 --zoom 3 --grid 10
uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_stitch.py" pick hydrant_inman 13 420 925 14 3975 1085 --scan
uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_stitch.py" panels 2900 3200 8 9 13 --half 80 --zoom 3 --grid 10
uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_stitch.py" pick hydrant_plymouth 13 2883 3143 9 2885 3141 8 2884 3146
uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_stitch.py" profile 2784 3450 8 9 --half 120
uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_stitch.py" line windsor_8_9 8 9 2784 3450 32 0 101.5
uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_stitch.py" seam-composite 2900 3200 --half 500
```

Every `atlas.toml` key is in [references/config.md](references/config.md).

## Pitfalls (in brief)

Full list with the reasons in [references/pitfalls.md](references/pitfalls.md).

- **Do not try automatic image registration** (feature matching such as SIFT
  or ORB, ECC, template matching). It fails on atlas plates: neighbours leave
  each other's areas blank, and lettering differs. Read features with the
  inspection commands instead.
- **Prefer symbols drawn on several plates** (fire hydrants, lamp posts) and
  **street lines measured with `profile`**. Street intersections read by eye
  are often wrong; check each one at the seam.
- **Never match lettering.** Each plate places street and owner names
  differently by design.
- **Check each fix in `seam-composite`, not only in residuals.** Local
  corrections close residuals even for a misread feature, so a low number can
  hide a bent plate.
- **Keep frames apart.** Read positions for `pick` and `line` from `panels`,
  never from a seam-composite or rendered mosaic, which include corrections.
- **Check the first preview for content masks.** If a plate's margin, title or
  a neighbour's blank area wins somewhere, fix it with `[plate.N]` overrides
  (`add_content`, `remove_content`, `frame`).
- A plate flagged for scale may be an inset at a different scale: confirm it in
  `panels`, then set its `nominal_scale`.
- **A hydrant can be stamped a little apart** on neighbouring plates; drop the
  one that disagrees with street lines at the seam.
- **Areas no plate draws** (a park): add the index map as a plate with `clip`,
  `content` and `nominal_scale`. **Barely coloured atlases**: `content`
  polygons. **Insets**: `remove_content` or `blank`.
- **Boundary colour along seams**: `[recolour]`, with `max_width` where fills
  share the hue. Never write modified copies of the scans.
