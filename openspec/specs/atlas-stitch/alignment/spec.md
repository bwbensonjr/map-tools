# atlas-stitch/alignment Specification

## Purpose

Places every plate in one shared frame from hand-read control features: a global fit per plate, then local corrections. It also reports how well the plates agree.

## Requirements

### Requirement: Control points
A control point SHALL be a named feature with its pixel position on each plate that draws it, and it MAY appear on two or more plates. Every pair of plates sharing a point contributes to the fit.

#### Scenario: Point on three plates
- **WHEN** a point named `hydrant_lafayette` is listed for plates 6, 7 and 8
- **THEN** the fit uses the pairs 6-7, 6-8 and 7-8

### Requirement: Control lines
A control line SHALL record that two plates draw the same street line through given pixels, with a mosaic-frame unit normal. It constrains only the offset along that normal, not position along the street.

#### Scenario: Offset across a street only
- **WHEN** a control line joins plates 8 and 9 along a street with a given normal
- **THEN** the fit penalizes the two plates' separation along the normal, and is unaffected by sliding one plate along the street direction

### Requirement: Global per-plate fit
The solve SHALL find one transform per non-anchor plate by least squares over all control points and lines. By default it SHALL be an affine softly held near a similarity by a configurable weight. A pure similarity SHALL be selectable.

#### Scenario: Known transforms are recovered
- **WHEN** synthetic plates are cut from one image with known similarity transforms and exact control points are given
- **THEN** the solved transforms map every control point to within 0.5 px of its true mosaic position

#### Scenario: Pure similarity
- **WHEN** the solve runs with the affine weight set to zero
- **THEN** every stored transform has equal scale on both axes and no shear

### Requirement: Local corrections
After the global fit, the solve SHALL compute a smooth displacement field per plate. For a point it moves each plate's copy toward the copies' mean position; for a line it moves each copy halfway across the street. The field fades away from features.

#### Scenario: Residuals closed
- **WHEN** the global fit leaves residuals up to 35 px at control features
- **THEN** after local corrections every control point and line agrees within 5 px

#### Scenario: Corrections stay local
- **WHEN** a plate's only control features are near one edge
- **THEN** its displacement more than 3 correction radii from every feature is under 1 px

#### Scenario: Corrections disabled
- **WHEN** the solve runs with local corrections turned off
- **THEN** no displacement fields are written and rendering uses the global fit alone

### Requirement: Excluding features from a solve
The solve SHALL accept a list of feature names to leave out of a run without editing the control files.

#### Scenario: Trial exclusion
- **WHEN** the solve runs with `--exclude sixth_broadway`
- **THEN** that point is not used, and the control files are unchanged

### Requirement: Residual report
Every solve SHALL print the worst residuals before local corrections, each with its feature name and plate pair, plus the rms, the max and the feature count. It SHALL also print the largest local correction and each plate's fitted scale, rotation and anisotropy.

#### Scenario: Suspect feature surfaced
- **WHEN** one control point was misread by 60 px and the rest are accurate
- **THEN** that point is listed first in the residual report

#### Scenario: Implausible plate scale flagged
- **WHEN** a plate's fitted scale differs from 1 by more than 5 percent, or its anisotropy exceeds 1.05
- **THEN** the report marks that plate for review

### Requirement: Fit outputs
The solve SHALL write the per-plate transforms and the local-correction fields to files in the project directory. Rendering and seam inspection SHALL read those files, not re-solve.

#### Scenario: Reproducible render
- **WHEN** the same control files are solved twice
- **THEN** the written transforms and corrections are identical
