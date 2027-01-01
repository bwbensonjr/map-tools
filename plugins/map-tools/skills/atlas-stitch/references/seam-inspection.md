# Seam inspection

How to see where neighbouring plates disagree at a seam, measure the
disagreement, and record it as control features. Every command here runs in
the project directory (or takes `--project DIR`) and prints the path of any
image it writes under `debug/`. Open that image to read it.

The numbers in the examples are illustrative: positions near the seam between
plates 1 and 2 of a small atlas. Use your own atlas's positions.

## Which frame each command uses

All positions on the command line are in the **mosaic frame**: the anchor
plate's pixel coordinates. What differs is how each plate is placed in it.

| Command | Plates placed by | Use it to |
|---|---|---|
| `panels` | global fit only | read where each plate draws a feature |
| `profile` | global fit only | measure line offsets across a street |
| `pick`, `line` | inverse global fit | record readings as scan pixels |
| `scan-panels`, `pick --scan` | each plate's own scan pixels | seed before any solve |
| `seam-composite` | global fit + local corrections | judge the finished seam |
| `render` | global fit + local corrections | the mosaic |
| `where` | converts between all of these | check a position |

`panels`, `profile`, `pick` and `line` share one frame, so a position read
off a panel can be given to `pick` unchanged. Do not read positions off a
`seam-composite` or a rendered mosaic and give them to `pick`: those images
include the local corrections, and the readings would be off by up to the
correction at that spot. Mixing the frames is the easiest way to record a
wrong point.

After every `solve`, the global fit changes, so re-run `panels` before
reading new positions.

`where` converts a point when you need to move between frames: a plate's scan
pixel to the mosaic frame (with and without local corrections), a mosaic
position to a plate's scan pixel (and whether it is on that plate's page),
or a pixel of a rendered image to the mosaic frame:

```bash
uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_stitch.py" where 2 700 600
uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_stitch.py" where --to 2 1010 430
```

## Before the first solve: scan-panels

Without a fit there is no mosaic frame for the other plates yet.
`scan-panels` cuts a window from each listed plate's own scan pixels, around
a position given for that plate, with a grid labelled in that plate's scan
pixels. Read the feature on every panel and record it with `pick --scan`,
which appends the scan positions unchanged:

```bash
uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_stitch.py" scan-panels 1 960 360 2 110 360 --half 80 --zoom 2 --grid 10
uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_stitch.py" pick seed_example 1 960 360 2 110 360 --scan
```

Then check the seeds per seam with `seams` (see below) before solving.
(`panels X Y P... --raw` still works: it is `scan-panels` with the same
position on every plate.)

## Where each seam is, and whether its features agree: seams

```bash
uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_stitch.py" seams
```

One line per pair in `adjacency`: the number of shared points and lines, and
a similarity fit of one plate's points to the other's from scan pixels alone:
scale ratio (against the ratio of the two plates' `nominal_scale`),
rotation, rms and the worst feature. Flagged seams and a worst feature far
above the rest point to a misread feature. After a solve, each line also
gives a mosaic position on the seam and the `seam-composite` command to run
there. `--pair 8-9` shows one seam.

## 1. Find the problem: seam-composite

Start from the finished result around a seam:

```bash
uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_stitch.py" seam-composite 1010 880 --half 400
```

The image is the mosaic window, centred on (1010, 880), 800 mosaic px wide,
with:
- red lines where the plate supplying the pixels changes (the seams);
- each region labelled with its plate number;
- a green grid every 100 mosaic px, labelled every 200.

Look along each red line. A good seam is invisible apart from the red line:
streets, block outlines and lettering continue straight across. A bad seam
shows a street that jogs sideways, a doubled or missing block edge, or a
building cut short. Note the mosaic position of each break from the grid.

Restrict to two plates and zoom in for a closer look:

```bash
uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_stitch.py" seam-composite 1010 430 1 2 --half 200 --zoom 2
```

## 2. Read the disagreement: panels

`panels` cuts the same mosaic window from each plate and lays the cuts side
by side, each tagged with its plate, on an identical grid:

```bash
uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_stitch.py" panels 1010 430 1 2 --half 60 --zoom 3 --grid 5
```

- `--half` is the half-size of the window in mosaic px; each panel is
  `2 * half * zoom` pixels wide.
- `--grid` is the grid step in mosaic px; labels are every second line.
- Use a small window (`--half` 40 to 80) and a large zoom (3 to 5) when
  reading positions. A wide window at zoom 1 is for finding the feature.

Find the same feature in each panel and read its position against the grid,
to a pixel or two. If the plates agreed, the feature would sit at the same
grid position in every panel; the difference between panels is the
disagreement.

## 3. Choose good features

In order of preference:

1. **Symbols drawn on every plate that shows the spot**, such as fire
   hydrants (small circles at the kerb), lamp posts, or numbered block
   markers. They are drawn by the same engraver's stamp, are small and
   unambiguous, and their centre reads to a pixel or two. In the Cambridge
   atlas, hydrant symbols were trusted over intersections whenever they
   disagreed.
2. **Street lines** measured with `profile` (next section). The offset
   across a street is exact even where nothing fixes the position along it.
3. **Building corners** drawn identically on both plates.

Avoid **street intersections read by eye**: the centre of a crossing is
ill-defined, kerb lines are drawn differently on neighbouring plates, and in
the Cambridge stitch five hand-read intersections disagreed with the hydrant
symbols or a direct comparison of the plates and had to be dropped. Avoid **lettering**: street
names and owners' names are placed differently on each plate by design.

Prefer features spread along the whole seam: at least three per seam, ideally
near both ends and the middle.

## 4. Measure a street line: profile

`profile` samples a transect across a street on each plate and lists where
the dark lines (kerbs, block outlines) cross it:

```bash
uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_stitch.py" profile 1010 600 1 2 --half 80
```

- `--axis h` (default) samples a horizontal transect, so x varies; use it
  across a street running roughly north-south. `--axis v` samples a vertical
  transect for streets running east-west.
- `--width` averages over a few pixels across the transect to steady the
  reading; `--min-dark` sets how dark a line must be (0-255).

The output lists line positions per plate, then the best overall shift of
each plate's profile against the first. When the second plate's list repeats
the first's pattern shifted by a constant, that constant is the offset across
the street. Check the pattern, not just the shift: the same number of lines
with the same spacing.

## 5. Record what you read

A feature seen on several plates, with the position read on each plate's
panel:

```bash
uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_stitch.py" pick hydrant_example 1 1010 430 2 1011 431
```

`pick NAME P1 X1 Y1 P2 X2 Y2 ...` converts each mosaic position to that
plate's scan pixels with the current global fit, appends one row per plate to
`control_points.csv`, and prints the scan coordinates. Use descriptive names
(`hydrant_plymouth_windsor`), unique per feature.

A street line two plates draw offset across the street, from a profile:

```bash
uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_stitch.py" line example_street 1 2 1010 600 2 0 90
```

`line NAME A B X Y DX DY ANGLE`: plate A draws the street line through
mosaic (X, Y); plate B draws it through (X + DX, Y + DY); ANGLE is the
street's direction in degrees in the mosaic frame (0 = east, 90 = south,
since y points down). Only the offset across the street is used. The command
prints that offset; check it matches what `profile` showed.

## 6. Check every fix

Re-solve, then look at the seam again:

```bash
uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_stitch.py" solve
uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_stitch.py" seam-composite 1010 880 --half 400
```

A low residual is not proof that a seam is right: the local corrections will
faithfully enforce a misread feature. Only the seam-composite shows whether
streets now run straight across. If a new feature made the seam worse, or its
residual in the solve report is far above the others, try the solve without
it before deleting anything:

```bash
uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_stitch.py" solve --exclude hydrant_example
```

If the seam improves without it, re-read the feature in `panels` and fix or
remove its rows in `control_points.csv` (comment a row out with `#` to keep a
note of why).
