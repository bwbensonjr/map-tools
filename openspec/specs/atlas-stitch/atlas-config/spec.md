# atlas-stitch/atlas-config Specification

## Purpose

Defines how one atlas stitching project is laid out on disk and configured, so the same script can stitch any bound atlas without code changes.

## Requirements

### Requirement: Project directory layout
An atlas project SHALL be one directory with a config file, a control-points file, an optional control-lines file, and the generated fit files, written next to the config. Scans MAY live elsewhere and are found through the config.

#### Scenario: Commands resolve files from the project directory
- **WHEN** a command is run with `--project <dir>` (or from inside that directory)
- **THEN** it reads the config, control points and control lines from that directory, and it writes the fit and correction files there

#### Scenario: Scans outside the project
- **WHEN** the config gives a scans directory outside the project directory
- **THEN** commands load plate images from that directory and do not copy them into the project

### Requirement: Plate-to-scan mapping
The config SHALL map each plate identifier to one scan file, either explicitly per plate or by a filename pattern with a numeric offset (for example plate N to `drs-<6592070+N>.jpg`).

#### Scenario: Pattern mapping
- **WHEN** the config sets the pattern `drs-{n}.jpg` with offset 6592070 and plates 1 to 16
- **THEN** plate 13 resolves to `drs-6592083.jpg`

#### Scenario: Explicit mapping overrides the pattern
- **WHEN** the config sets both a pattern and an explicit file for plate 7
- **THEN** plate 7 uses the explicit file and the other plates use the pattern

#### Scenario: Missing scan
- **WHEN** a listed plate's scan file does not exist
- **THEN** commands that read images stop with an error naming the plate and the expected path

### Requirement: Anchor plate
The config SHALL name one anchor plate whose transform is the identity. Mosaic-frame coordinates used by every command are that plate's pixel coordinates.

#### Scenario: Anchor fixes the frame
- **WHEN** the solve runs with plate 13 as anchor
- **THEN** plate 13's stored transform is the identity, and a point given in mosaic-frame coordinates equals the same pixel on plate 13

### Requirement: Content colour thresholds
The config SHALL set the colour rule that marks a plate's own map content (default: saturation and value thresholds suited to hand-coloured atlases). For uncoloured atlases it SHALL offer a rule based on the frame interior alone.

#### Scenario: Default thresholds
- **WHEN** the config sets no content rule
- **THEN** colored fills above the default saturation and value thresholds count as content

#### Scenario: Uncoloured atlas
- **WHEN** the config selects the frame-interior rule
- **THEN** the whole printed frame interior of each plate counts as content, whatever its colours

### Requirement: Per-plate overrides
The config SHALL accept per-plate overrides in plate pixel coordinates. These are regions added to a plate's content, regions removed from it, and a manual frame box that replaces the detected one. Each region SHALL be given either as a rectangle `[x0, y0, x1, y1]` or as a polygon, a list of at least three `[x, y]` points.

#### Scenario: Unshaded area claimed by its plate
- **WHEN** plate 13 has an added-content rectangle over an unshaded park that touches its frame
- **THEN** that park area is supplied by plate 13 rather than by a neighbour's blank margin

#### Scenario: Manual frame
- **WHEN** a plate has a manual frame box
- **THEN** frame detection is skipped for that plate and the given box is used

#### Scenario: Diagonal area as a polygon
- **WHEN** plate 13 adds a four-point polygon along a diagonal street as content
- **THEN** the area inside the polygon is plate 13's content, and the area outside it is unaffected by the override

#### Scenario: Malformed region
- **WHEN** a region is neither four numbers nor a list of at least three points
- **THEN** validation fails with an error naming the plate and key

### Requirement: Plate adjacency
The config SHALL record which plate pairs share a seam, read from the atlas's index map. This list drives which seams the workflow checks.

#### Scenario: Seam without control features
- **WHEN** the adjacency lists plates 9 and 10 and no control point or line joins them
- **THEN** the validation report lists the seam 9-10 as unconstrained

### Requirement: Config and control-file validation
A validate command SHALL check the config and control files before any solve. It SHALL report:
- unknown plates
- points seen on only one plate
- duplicate rows
- malformed rows
- plates not connected to the anchor through control features

#### Scenario: Disconnected plate
- **WHEN** plate 11 has no control point or line linking it, directly or through other plates, to the anchor
- **THEN** validation fails and names plate 11

#### Scenario: Single-plate point
- **WHEN** a control point name appears on only one plate
- **THEN** validation reports it as a warning and the solve ignores it

#### Scenario: Commented-out rows
- **WHEN** a control-file row starts with `#`
- **THEN** it is ignored by validation and by the solve

### Requirement: Content polygon
A plate's overrides SHALL accept a content polygon that replaces the content rule for that plate: its content is exactly the polygon's interior, before added and removed regions apply.

#### Scenario: Ward-shaped plate
- **WHEN** plate 3 of a barely coloured atlas sets a content polygon tracing the ward it maps
- **THEN** plate 3's content is that polygon, whatever the colours inside and outside it

### Requirement: Clip region
A plate's overrides SHALL accept a clip region, a rectangle or polygon in its scan pixels. The plate SHALL contribute no pixels outside that region, even where no other plate covers the spot.

#### Scenario: Index map used for one park
- **WHEN** the index map is added as a plate with a clip polygon around a park that no other plate draws
- **THEN** the mosaic shows the index map inside the park only, and outside the park shows other plates or the background

### Requirement: Per-plate content rule
A plate's overrides SHALL accept a content rule, a minimum saturation and a minimum value. Each one replaces the atlas-wide content setting for that plate only.

#### Scenario: Faded overview plate
- **WHEN** the atlas uses the colour rule and plate 35 sets the frame rule
- **THEN** plate 35's whole frame interior is its content, and the other plates still use the colour rule

#### Scenario: Pale park colour
- **WHEN** plate 26 sets a lower minimum saturation than the atlas-wide setting
- **THEN** pale fills on plate 26 above the lower threshold count as content, and no other plate's content changes

### Requirement: Nominal plate scale
A plate's overrides SHALL accept a nominal scale: the plate's drawing scale relative to the anchor plate (for example 1.5 for a 150 ft to the inch plate in a 100 ft to the inch atlas, since one of its pixels covers 1.5 mosaic-frame pixels). Scale checks SHALL compare a plate's fitted scale against its nominal scale, which defaults to 1.

#### Scenario: Inset plate not flagged
- **WHEN** plate 34 (150 ft to the inch) sets a nominal scale of 1.5 and its fitted scale is 1.48
- **THEN** the solve report does not flag plate 34's scale

#### Scenario: Unexpected scale still flagged
- **WHEN** plate 34 sets no nominal scale and its fitted scale is 1.48
- **THEN** the solve report flags plate 34's scale

### Requirement: Default correction radius
When the config does not set the local correction radius, it SHALL default to 300 mosaic-frame pixels.

#### Scenario: Radius not set
- **WHEN** the config has no correction radius and solve runs
- **THEN** local corrections use a radius of 300 px
