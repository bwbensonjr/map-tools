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
A scan-panels command SHALL take a plate and a scan-pixel centre for each plate listed, and cut a window around that centre from each plate's own scan, with no fit. It SHALL lay the cuts side by side, each with a grid labelled in that plate's scan pixels. The panels command's raw mode SHALL remain, and it SHALL behave as scan-panels with the same centre for every plate.

#### Scenario: Seeding before any solve
- **WHEN** panels runs in raw mode on plate 9 centred on scan pixel (1270, 1288) and no fit files exist
- **THEN** it writes a panel of plate 9's scan around that pixel, with a grid labelled in plate 9's scan pixels, and the panel names its plate and says the grid is in scan pixels

#### Scenario: One feature on two plates
- **WHEN** scan-panels runs with plate 13 at (420, 925) and plate 14 at (3975, 1085), before any solve
- **THEN** the image shows two panels, each centred on its own position, each with a grid in its own plate's scan pixels and naming its plate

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
A pick command SHALL take a feature name and a mosaic-frame position for each plate where it was read. It SHALL convert each position to that plate's pixel coordinates using the current global fit, append the rows to the control-points file, and print the plate coordinates. With a scan option, pick SHALL instead take positions in each plate's own scan pixels and append them unchanged, with no fit needed.

#### Scenario: Pick on three plates
- **WHEN** pick records `hydrant_plymouth` at given mosaic-frame positions on plates 13, 9 and 8
- **THEN** three rows are appended to the control-points file with each plate's pixel coordinates, and the existing rows are unchanged

#### Scenario: Unknown plate
- **WHEN** pick names a plate that is not in the config
- **THEN** nothing is written and the command reports the unknown plate

#### Scenario: Seed recorded in scan pixels
- **WHEN** pick runs with the scan option for `hydrant_inman` on plate 13 at (420, 925) and plate 14 at (3975, 1085), and no fit files exist
- **THEN** two rows with exactly those coordinates are appended to the control-points file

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

### Requirement: Plate overview sheet
An overview command SHALL write one image with a reduced copy of every plate, or of the plates listed. Each copy SHALL be tagged with its plate number and overlaid with a coarse grid labelled in that plate's scan pixels. Extra scan files, such as the index map, MAY be added by path.

#### Scenario: Whole atlas at a glance
- **WHEN** overview runs on a 36-plate project
- **THEN** it writes one image under the debug directory showing all 36 plates, each tagged with its number and a scan-pixel grid, and prints the path

### Requirement: Coordinate conversion
A where command SHALL convert a point between a plate's scan pixels, the mosaic frame, and the pixels of a rendered image, using the current fit. It SHALL say whether local corrections were applied.

#### Scenario: Plate to mosaic
- **WHEN** where converts plate 17 scan pixel (1765, 765) to the mosaic frame
- **THEN** it prints the mosaic-frame position under the global fit, and the position with plate 17's local correction

#### Scenario: Mosaic to plate
- **WHEN** where converts mosaic-frame (2900, 3200) to plate 9
- **THEN** it prints plate 9's scan pixel under the inverse global fit, and says whether the point lies inside plate 9's page

#### Scenario: Rendered image to mosaic
- **WHEN** where converts pixel (812, 440) of a rendered mosaic that has its side file
- **THEN** it prints the mosaic-frame position, using the scale and origin recorded for that render

### Requirement: Seam report
A seams command SHALL list every adjacency pair. For each pair it SHALL print the number of shared features, a mosaic-frame position on the seam, and the ready-to-run seam-composite command. When at least two features are shared, it SHALL also print a similarity fit of one plate to the other from scan pixels alone: scale ratio, rotation, rms residual and the worst feature. Pairs whose scale ratio is far from the ratio of the two plates' nominal scales SHALL be flagged.

#### Scenario: Before the first solve
- **WHEN** seams runs on a seeded project with no fit files
- **THEN** it prints, for each adjacency pair with two or more shared features, the pairwise scale ratio, rotation, rms and worst feature, and marks pairs with fewer than two features as unchecked

#### Scenario: Misread seed flagged
- **WHEN** one seed on seam 8-9 is misread by 60 px while the others agree
- **THEN** the seam 8-9 line shows an rms well above the others and names that seed as the worst feature

#### Scenario: Seam location after a solve
- **WHEN** seams runs after a solve
- **THEN** each pair's line gives a mosaic-frame point on that seam and a seam-composite command centred on it

#### Scenario: Insets at another scale
- **WHEN** a plate drawn at 150 ft to the inch, with its nominal scale set in the config, adjoins plates at 100 ft to the inch
- **THEN** the pair is compared against the expected ratio of 1.5 (or 1/1.5), is not flagged when it is close to it, and the report shows both ratios
