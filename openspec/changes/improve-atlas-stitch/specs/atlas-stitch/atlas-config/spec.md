# Spec Delta

## MODIFIED Requirements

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

## ADDED Requirements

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
