# atlas-stitch/recolour Specification

## Purpose

Changes how plate pixels look in the stitched output without changing which plate supplies them. It mutes hand-coloured boundary lines and blanks insets, so the mosaic reads as one continuous map.

## Requirements

### Requirement: Recolour a hue range
The config SHALL accept an atlas-wide recolour rule: a hue range in degrees (which may wrap through 0), a minimum saturation, a target of `grey` or `paper`, and a soft saturation ramp. Pixels in the range SHALL be recoloured. `grey` keeps their lightness and drops the colour. `paper` replaces them with the plate's paper tone.

#### Scenario: Pink boundary to grey
- **WHEN** the recolour rule covers hue 340 to 15 degrees above saturation 80 with target `grey`, and a plate draws a saturated pink line
- **THEN** the rendered line has saturation below the plate's paper saturation and about the same lightness as before

#### Scenario: Pink boundary to paper
- **WHEN** the same rule has target `paper`
- **THEN** the rendered line's colour is within a small tolerance of the plate's paper tone measured next to it

#### Scenario: Other colours untouched
- **WHEN** the rule covers hue 340 to 15 degrees and a plate also has green parks and yellow fills
- **THEN** those pixels are unchanged in the output

#### Scenario: Soft edges
- **WHEN** a line's anti-aliased fringe is less saturated than its core
- **THEN** the fringe is recoloured in proportion to its saturation over the ramp, and no coloured halo is left around the recoloured core

### Requirement: Recolour only thin lines
The recolour rule SHALL accept an optional maximum line width in scan pixels. When it is set, pixels in the hue range that belong to areas wider than that width SHALL be left unchanged, so coloured fills in the same hue as the boundary lines are kept.

#### Scenario: Brick fills kept
- **WHEN** the rule sets a maximum width of 12 px and a plate has a pink building fill 80 px wide next to a pink boundary line 6 px wide
- **THEN** the boundary line is recoloured and the building fill is unchanged

### Requirement: Per-plate recolour
A plate SHALL be able to opt out of the atlas-wide recolour rule, or replace it with its own rule, in its per-plate overrides.

#### Scenario: Plate opts out
- **WHEN** the atlas-wide rule is set and plate 3 sets recolour off
- **THEN** plate 3's pixels are rendered with their original colours and the other plates are recoloured

#### Scenario: Plate-only rule
- **WHEN** no atlas-wide rule is set and plate 37 has its own recolour rule
- **THEN** only plate 37 is recoloured

### Requirement: Recolour does not move seams
Recolouring SHALL change only displayed pixels. Content detection, frame detection and the choice of which plate supplies each pixel SHALL use the original scan colours.

#### Scenario: Same labels with and without recolour
- **WHEN** a mosaic is rendered with and without a recolour rule that covers the colour of some building fills
- **THEN** every output pixel comes from the same plate in both renders

### Requirement: Blank regions
A plate's overrides SHALL accept regions, as rectangles or polygons in its scan pixels, that are painted with the plate's paper tone wherever that plate's pixels are shown.

#### Scenario: Inset painted out
- **WHEN** plate 12 has a blank region over a sub-plan inset in an area no other plate covers
- **THEN** the mosaic shows plain paper tone there instead of the inset

### Requirement: Original colours on request
The display commands (panels, scan-panels, seam-composite, render) SHALL accept an option that ignores recolour rules and blank regions, so the original scan can be compared.

#### Scenario: Compare original
- **WHEN** seam-composite runs with the option on a window with a recoloured boundary
- **THEN** the image shows the boundary in its original colour, and everything else is the same as without the option

### Requirement: No derived scan files
Recolouring and blanking SHALL be applied as plates are read. They SHALL NOT require writing modified copies of the scans.

#### Scenario: Scans unchanged
- **WHEN** a project with recolour rules and blank regions is rendered
- **THEN** the scan files are unchanged and no other full-size image is written besides the requested output
