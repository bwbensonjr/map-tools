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
The config SHALL accept per-plate overrides in plate pixel coordinates. These are rectangles added to a plate's content, rectangles removed from it, and a manual frame box that replaces the detected one.

#### Scenario: Unshaded area claimed by its plate
- **WHEN** plate 13 has an added-content rectangle over an unshaded park that touches its frame
- **THEN** that park area is supplied by plate 13 rather than by a neighbour's blank margin

#### Scenario: Manual frame
- **WHEN** a plate has a manual frame box
- **THEN** frame detection is skipped for that plate and the given box is used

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
