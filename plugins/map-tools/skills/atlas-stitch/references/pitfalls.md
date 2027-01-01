# Pitfalls

Lessons from stitching three atlases: the 1916 Bromley atlas of Cambridge
(35 plates), the 1912 Bromley atlas of Boston (36 plates plus the index map)
and the 1874 Hopkins atlas of Somerville (12 plates), all Massachusetts. Each
one cost real time to find.

## Automatic image registration fails on atlas plates

Feature matching (SIFT), intensity-based registration (ECC) and template
matching were all tried on the Cambridge plates, as the main method and as a
refinement of hand-read points. None of them worked, and all three were
dropped. The reasons are built into how atlases are drawn:

- **Neighbours leave each other's areas blank.** Where plate A draws a block
  in colour, plate B shows the same block as white paper or a bare outline.
  There is little shared texture to match.
- **What is shared is repetitive.** Street grids, block outlines and hatching
  repeat every few hundred pixels, so matches snap to the wrong block.
- **Lettering differs.** Each plate places street names, owners' names and
  numbers differently (see below), so the most distinctive marks on a plate
  are the ones that do not correspond.
- **Refinement can pull a good point onto the wrong line.** With repeated
  parallel lines nearby, a matcher's best score is often one street over.

Do not spend time on automatic registration. Read features by eye with
`panels`, `profile`, `pick` and `line`. That worked, and the script carries no
registration code.

## Reliable and unreliable features

**Reliable:**
- **Symbols drawn on several plates**, above all fire hydrants: small circles
  stamped at the kerb, drawn on every plate that shows the spot, with a
  centre that reads to a pixel or two. In the Cambridge stitch, hydrant
  symbols were trusted over intersections when the two disagreed. Lamp posts,
  survey marks and numbered block markers work the same way.
- **Parallel street lines**, measured with `profile` across the street. Both
  plates draw the kerb lines, and the offset across the street is exact even
  where nothing fixes the position along it. Record them with `line`, which
  constrains only that offset.

**Unreliable:**
- **Street intersections read by eye.** The centre of a crossing is
  ill-defined, kerbs are drawn with different radii, and it is easy to take
  the wrong kerb. In Cambridge, five intersections (`berkshire_plymouth`,
  `webster_plymouth`, `windsor_hampshire`, `sixth_broadway`, `sixth_canal`)
  disagreed with hydrant symbols or with direct comparison of the plates and
  were dropped. They remain in the example's `control_points.csv`, commented
  out with the reason. Use intersections for first seeds, spread widely, and
  check each one during the seam checks.
- **A hydrant stamp can sit a little apart on neighbouring plates.** In
  Boston, one hydrant was drawn about 25 px apart on the two plates that show
  it, another stamp was placed differently, and at one corner the two plates
  drew different hydrants. Symbols are still the best features, but
  a single one that disagrees with a profile-measured street line or a block
  corner at the seam is the one to drop. Check each in `seam-composite`.

## Each plate's street labels differ by design

The engravers placed lettering to fit each plate's own frame: a street name
sits in a different spot, at a different spacing, or is split differently on
each plate. Owners' names and lot numbers move too. Never use lettering as a
control feature, and do not treat mismatched lettering at a seam as a sign of
misalignment. Judge seams by street lines, block outlines and symbols.

## Check each fix in the composite, not only by residuals

The local corrections close the residual at every control feature, including
a misread one. A wrong point therefore shows up as a low residual after
corrections and a plate bent around it, not as a high final number. The
global residuals in the solve report (before corrections) are the warning
sign, but the only real check is to look:

- after recording a feature, solve and re-run `seam-composite` on that seam;
- if the seam got worse, `solve --exclude NAME` and compare;
- a correction above 40 px is warned about. It is almost always a misread
  feature, not a real page distortion.

## Keep coordinate frames apart

Positions for `pick` and `line` must come from `panels` or `profile`, which
place plates by the global fit only. A seam-composite or a rendered mosaic
includes the local corrections, so a position read there is off by the
correction at that spot. The Cambridge script also had commands working in a
single plate's own frame (`overlay`, `nudge`); readings got mixed up between
frames, and those commands are gone. Before the first solve, use
`panels --raw`, which is in each plate's scan pixels, and write those rows by
hand.

## Frames and book edges

The printed frame is found from rows and columns of dark ink near each page
edge. On Cambridge, a plain dark-pixel rule put four plates' frames on the
brown book edge below the page. The frame search now ignores saturated
(brown) ink and stays inside the detected book edges. If a frame is still
wrong (the preview shows a plate's margin, or a plate cut short), set
`[plate.N] frame = [x0, y0, x1, y1]`.

## Which plate shows each pixel

- **"Darkest pixel wins" compositing fails.** It doubles every slightly
  misaligned line and shows both plates' lettering. The mosaic instead takes
  each pixel from the plate whose own coloured content is nearest.
- **Unshaded areas touching the frame.** Parks, fields and playgrounds are
  often left uncoloured. Inside a plate they are enclosed by its coloured
  blocks and are claimed automatically. Where one touches the frame, it is
  not enclosed, and a neighbour's blank margin can win. On Cambridge, plate
  13's Cambridge Field needed `add_content`. Look for these on the first
  preview.
- **Uncoloured atlases** need `content.rule = "frame"`, so the whole frame
  interior counts.

## Finding the seams on each scan

Bromley plates print the number of the adjoining plate in a small circle or
box at each edge of the map. Before seeding, note for every plate where each
of these sits (scan position, edge, boundary street). The notes tell you
where to look for shared features on both scans, and they are the brief to
give subagents on a large atlas. `overview` shows every plate with a
scan-pixel grid to read them from.

Some plates meet only across water (Fresh Pond on Cambridge plates 32, 33
and 35): nothing is drawn on both, so leave that pair out of `adjacency`
with a comment, rather than forcing features onto it.

## Areas no plate draws

Fire-insurance and real-estate atlases map buildings; a large park with no
buildings can fall between plates (Boston Common and the Public Garden are on
no plate of the 1912 Bromley). Fill it from the index map: download the index
at full resolution (`atlas-fetch`), add it as one more plate with
`nominal_scale` set to its scale ratio (5 for a 500 ft/in index in a
100 ft/in atlas), a `clip` and a `content` polygon around the park, a manual
`frame`, and a few control points at the park's corners on the neighbouring
plates. `recolour` on that plate only mutes its red ward lines. Do not crop
the index into a new scan file: `clip` does the same without a second copy
whose pixel coordinates no longer match the original.

## Barely coloured atlases

The colour rule needs coloured fills to find a plate's own area. Early
atlases (Hopkins 1874) are barely coloured, and their plates cover
irregular ward areas rather than rectangles, so the rule cannot tell a
plate's own blocks from the blank blocks it draws around them. Trace each
plate's own area as a `content` polygon instead (from the index map and the
plate's frame), or use `rule = "frame"` with `remove_content` polygons.

## Hand-coloured boundary lines

Atlases of this period often colour ward and city boundaries as bright red
or pink lines, and those boundaries often run along plate seams. Two
neighbouring plates draw the same boundary a little apart, and the seam cuts
between the two copies, so the line looks doubled or broken. Mute them with
`[recolour]` in `atlas.toml`, not by writing recoloured copies of the scans
(Somerville 1874 needed about 100 MB of derived scans before the option
existed). `to = "grey"` keeps the boundary as a light grey line; `"paper"`
removes it.

On Bromley atlases, brick buildings are filled in the same red-pink as the
ward lines. Set `max_width` just above the line width, so only thin lines
change and the fills stay. Recolour never moves seams: which plate supplies a
pixel is decided from the original colours. Check the result with and
without `--no-recolour`.

## Insets and stamps

A plate can carry a sub-plan inset at another scale (Boston plate 35,
Somerville plate M), a legend or a stamp inside its frame. Where a neighbour
draws that area, `remove_content` lets the neighbour win. Where no plate
covers it, the inset would still show, so paint it out with `blank`, which
fills the region with the plate's paper tone.

## Plate geometry

- **Page curl stretches plates slightly**, with anisotropy up to 1.04 on
  Cambridge. On the final control set, a pure similarity per plate leaves
  21 px rms; the affine held near a similarity (`fit.affine_weight`) brings it
  to 17 px, and local corrections cut the worst disagreement from 35 px to
  3.6 px.
- **Plates can be rotated far from each other**, 60 degrees or more where the
  atlas follows the street grid. The fit handles any rotation; you have to
  find the shared area on each scan, so use the index map.
- **Insets at a different scale** (for example 200 ft to the inch instead of
  100) show up as a plate with scale far from 1. That is real, not an error,
  but confirm it in `panels`.

## Local corrections need room

The correction radius (`fit.correction_radius`, default 300 px) should be no
larger than the usual spacing between features on a plate. All three atlases
set it to 300 (the default was 600 then). If features are
much denser than the radius, the corrections cannot pull neighbours apart,
and a misread feature drags its neighbours with it. The solve then reports a
worst disagreement after corrections well above 5 px. Lower the radius, or
thin out redundant features.

## Rendering

- Full-scale mosaics of a 16-plate atlas need several GB of memory. Work at
  0.5; render 1.0 once at the end.
- Previews at 0.1 take seconds. Use them freely after each change to the
  config.
