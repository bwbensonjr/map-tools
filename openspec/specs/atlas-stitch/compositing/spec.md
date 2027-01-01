# atlas-stitch/compositing Specification

## Purpose

Builds the stitched mosaic image from the fitted plates. Each part of the map is taken from the plate that actually draws it, and page margins, titles and book edges are kept out.

## Requirements

### Requirement: Frame detection ignores book edges
Each plate's printed frame SHALL be found from long lines of dark, unsaturated ink near the page edges. Brown or saturated book edges SHALL never be taken as the frame.

#### Scenario: Book edge below the frame
- **WHEN** a scan shows a brown book edge 180 px outside the printed frame line
- **THEN** the detected frame edge is the printed line, not the book edge

### Requirement: Page mask
Each plate SHALL contribute only pixels inside a page mask. The mask extends somewhat past the frame, because map content can run past it, but stops short of the book edges and the scan background. When a plate has a clip region, the page mask SHALL also stop at that region.

#### Scenario: Book edge never shown
- **WHEN** the mosaic is rendered
- **THEN** no pixel of any plate's brown book edge or scan background appears in the output

#### Scenario: Clipped plate
- **WHEN** a plate has a clip polygon smaller than its frame
- **THEN** no pixel of that plate outside the polygon appears in the output

### Requirement: Nearest-content seam selection
Each output pixel SHALL be taken from the plate whose own map content is nearest to it, with pixels outside a plate's frame penalised. Areas a plate fully encloses with its content count as its content even if unshaded.

#### Scenario: Neighbour's blank area not shown
- **WHEN** plate A draws a block and its neighbour B shows the same spot as blank paper
- **THEN** the output shows plate A's drawing there

#### Scenario: Titles give way
- **WHEN** a plate's title cartouche lies outside its frame and a neighbour draws map content at that spot
- **THEN** the neighbour's content is shown

### Requirement: Rendering at a chosen scale
Render SHALL write a JPEG of the whole mosaic at a requested fraction of scan resolution, with a configurable JPEG quality, applying each plate's global fit and local correction.

#### Scenario: Half-scale render
- **WHEN** render runs with scale 0.5
- **THEN** the image's width and height are half those of the full-scale mosaic, within 1 px

#### Scenario: Preview
- **WHEN** render runs with scale 0.1
- **THEN** it writes a preview image in a few seconds for a 16-plate atlas

### Requirement: Rendering without local corrections
Render SHALL offer an option to ignore local corrections, so their effect can be compared.

#### Scenario: Compare with and without
- **WHEN** render runs with and without the option on the same fit
- **THEN** the two images differ only near control features, by at most the largest local correction

### Requirement: Plate subset
Render SHALL accept a subset of plates, so part of an atlas can be stitched or previewed.

#### Scenario: Subset render
- **WHEN** render runs with plates 13, 14 and 15
- **THEN** the output contains only those plates, and its extent fits them

### Requirement: Cached plate geometry
Each plate's reduced copy, frame box, book edges and content mask SHALL be cached on disk in the project. A cached item SHALL be reused only while the scan file and the config settings it depends on are unchanged.

#### Scenario: Second inspection is faster
- **WHEN** seam-composite runs twice on the same window of a 35-plate atlas with no changes in between
- **THEN** the second run decodes no full-resolution scan of a plate outside the window, and finishes in well under half the time of the first

#### Scenario: Config change invalidates
- **WHEN** a plate's content override changes between two runs
- **THEN** the second run rebuilds that plate's content mask and uses the new override, and it reuses the other plates' cached items

#### Scenario: Scan replaced
- **WHEN** a plate's scan file is replaced with a different image
- **THEN** the next command rebuilds everything cached for that plate

### Requirement: Full-resolution reads limited to the view
Inspection commands SHALL decode a plate's full-resolution scan only when that plate contributes pixels to the requested window.

#### Scenario: Window on one seam
- **WHEN** seam-composite runs on a window where only plates 14 and 15 appear
- **THEN** only the scans of plates 14 and 15, and of any plate whose page reaches into the window, are decoded at full resolution
