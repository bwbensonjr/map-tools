# Pitfalls

Lessons from stitching plates 1-16 of the 1916 Bromley atlas of Cambridge,
Massachusetts. Each one cost real time to find.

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

The correction radius (`fit.correction_radius`, default 600 px) should be no
larger than the usual spacing between features on a plate. If features are
much denser than the radius, the corrections cannot pull neighbours apart,
and a misread feature drags its neighbours with it. The solve then reports a
worst disagreement after corrections well above 5 px. Lower the radius, or
thin out redundant features.

## Rendering

- Full-scale mosaics of a 16-plate atlas need several GB of memory. Work at
  0.5; render 1.0 once at the end.
- Previews at 0.1 take seconds. Use them freely after each change to the
  config.
