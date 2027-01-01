# Spec Delta

## MODIFIED Requirements

### Requirement: Page mask
Each plate SHALL contribute only pixels inside a page mask. The mask extends somewhat past the frame, because map content can run past it, but stops short of the book edges and the scan background. When a plate has a clip region, the page mask SHALL also stop at that region.

#### Scenario: Book edge never shown
- **WHEN** the mosaic is rendered
- **THEN** no pixel of any plate's brown book edge or scan background appears in the output

#### Scenario: Clipped plate
- **WHEN** a plate has a clip polygon smaller than its frame
- **THEN** no pixel of that plate outside the polygon appears in the output

## ADDED Requirements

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
