# atlas-stitch/seam-inspection Specification

## Purpose

Lets an agent or a person see where neighbouring plates disagree at a seam, measure the disagreement in mosaic-frame pixels, and record it as control features.

## Requirements

### Requirement: Side-by-side panels
A panels command SHALL cut the same mosaic-frame window from each listed plate, placed by the global fit only. It SHALL lay the cuts side by side on a shared labelled grid, each tagged with its plate, so a feature's position on each plate can be read.

#### Scenario: Reading a shared symbol
- **WHEN** panels runs for plates 8, 9 and 13 centred on a mosaic-frame point, with a grid step of 10 px
- **THEN** the image shows three panels with identical grid lines and coordinate labels, and each panel names its plate

#### Scenario: Window position and size
- **WHEN** panels runs with centre (x, y), half-size h and zoom z
- **THEN** each panel covers mosaic-frame x-h..x+h and y-h..y+h and is 2*h*z pixels wide

### Requirement: Raw panels for seeding
The panels command SHALL offer a raw mode that cuts the window from each listed plate's own scan pixels, with no fit. Seed features can then be read before the first solve, when no transforms exist.

#### Scenario: Seeding before any solve
- **WHEN** panels runs in raw mode on plate 9 centred on scan pixel (1270, 1288) and no fit files exist
- **THEN** it writes a panel of plate 9's scan around that pixel, with a grid labelled in plate 9's scan pixels, and the panel names its plate and says the grid is in scan pixels

### Requirement: Seam composite
A seam-composite command SHALL render a window of the finished mosaic, with local corrections. It SHALL draw the boundaries between plates and label each region with its plate, so misalignment at seams can be judged in the final result.

#### Scenario: Seam boundaries visible
- **WHEN** seam-composite runs on a window where plates 6, 7 and 8 meet
- **THEN** the image shows the composited map, the plate boundaries as coloured lines, and the numbers 6, 7 and 8 in their regions

### Requirement: Line profiles
A profile command SHALL sample a vertical or horizontal transect in the mosaic frame on each listed plate. It SHALL report dark-line positions, so offsets across a street can be measured to a few pixels.

#### Scenario: Offset across a street measured
- **WHEN** profile runs across a street on two plates whose drawings of it are 32 px apart
- **THEN** the reported line positions on the second plate repeat the first plate's pattern shifted by 32 px, within 2 px

### Requirement: Recording a shared feature
A pick command SHALL take a feature name and a mosaic-frame position for each plate where it was read. It SHALL convert each position to that plate's pixel coordinates using the current global fit, append the rows to the control-points file, and print the plate coordinates.

#### Scenario: Pick on three plates
- **WHEN** pick records `hydrant_plymouth` at given mosaic-frame positions on plates 13, 9 and 8
- **THEN** three rows are appended to the control-points file with each plate's pixel coordinates, and the existing rows are unchanged

#### Scenario: Unknown plate
- **WHEN** pick names a plate that is not in the config
- **THEN** nothing is written and the command reports the unknown plate

### Requirement: Recording a street line
A line command SHALL take a name, two plates, a mosaic-frame point on the first plate's drawing, the offset to the second plate's drawing, and the street direction. It SHALL append one control line in each plate's pixel coordinates with the matching normal, and print the offset across the street.

#### Scenario: Line recorded
- **WHEN** line records plates 8 and 9 at (2784, 3450), offset (32, 0), direction 101.5 degrees
- **THEN** one row is appended to the control-lines file, and the printed offset across the street is about 31 px

#### Scenario: Control-lines file created on first use
- **WHEN** the control-lines file does not exist and line is run
- **THEN** the file is created with its header comment and column row before the new line

### Requirement: Inspection images in a debug directory
Inspection commands SHALL write their images under a debug directory in the project, with names that encode the command, plates and window, and SHALL print the written path.

#### Scenario: Path printed
- **WHEN** panels runs
- **THEN** it prints the path of the image it wrote under the project's debug directory
