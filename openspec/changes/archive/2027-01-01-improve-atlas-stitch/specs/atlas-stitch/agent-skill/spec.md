# Spec Delta

## MODIFIED Requirements

### Requirement: Prescribed workflow
The skill SHALL prescribe these steps in order:
- set up the project and config; when the scans are not yet on disk but the atlas is online, get them with `atlas-fetch` first
- record plate adjacency from the index map
- seed at least three control features per seam
- validate, and check the seeds per seam with `seams`
- solve
- render a preview
- inspect every seam, add or correct features until seams join
- final render and report

#### Scenario: Agent follows the steps
- **WHEN** an agent uses the skill on a new atlas
- **THEN** it creates a config and control files, checks every seam listed in the adjacency, and renders the final mosaic only after the seam checks

#### Scenario: Atlas only online
- **WHEN** a user asks to stitch plates of an atlas and gives a library link instead of scan files
- **THEN** the skill directs the agent to `atlas-fetch` to download the plates into the project before setting up the config

#### Scenario: Bad seed caught before solving
- **WHEN** the agent has seeded every seam and one seed is misread
- **THEN** the agent runs `seams` before the first solve, sees the flagged seam and its worst feature, and re-reads that seed with `scan-panels`

### Requirement: Recorded pitfalls
The skill SHALL record the lessons from the Cambridge 1916 stitch:
- automatic image registration fails on atlas plates
- symbols drawn on several plates (hydrants) and parallel street lines are reliable features; hand-read intersections often are not
- each plate's street labels differ by design
- each fix must be checked in the composite, not only by residuals

#### Scenario: Agent avoids automatic registration
- **WHEN** an agent using the skill needs control features
- **THEN** it reads them with the inspection commands rather than trying feature matching or ECC

## ADDED Requirements

### Requirement: Built-in helpers for seeding and seam finding
The skill SHALL direct agents to `overview` to see the whole atlas, `scan-panels` and `pick --scan` to read and record seeds in scan pixels, `where` to convert points between frames, and `seams` to check seeds and locate each seam, instead of writing their own scripts for these jobs.

#### Scenario: No helper scripts needed
- **WHEN** an agent needs to see plates in their own scan pixels, convert a point between frames, locate a seam, or check seeds per seam
- **THEN** the skill directs it to `scan-panels`, `where` or `seams` rather than writing its own script

### Requirement: Lessons from the Boston and Somerville stitches
The skill SHALL also record: hydrant stamps can sit a little apart on neighbouring plates; areas no plate draws can be filled from the index map as a clipped plate; sub-plan insets must be removed or blanked; barely coloured atlases need content polygons; boundary colour is muted with recolour; adjoining-plate numbers at plate edges locate seams; plates meeting only across water are left out of the adjacency.

#### Scenario: Park missing from every plate
- **WHEN** the preview shows a park that no plate draws
- **THEN** the agent adds the index map as a plate with a clip polygon around the park and a nominal scale, rather than cropping the index into a new scan file

#### Scenario: Distracting boundary colour
- **WHEN** the user finds red or pink boundary lines distracting in the mosaic
- **THEN** the agent sets a recolour rule in the config rather than writing modified copies of the scans

### Requirement: Parallel seam checks
The skill SHALL describe how to split the seam checks of a large atlas among subagents. Each subagent works in a working copy made with `fork` and checks a given list of seams. The results are combined with `merge`, followed by one solve and a check of the seams between groups.

#### Scenario: Large atlas
- **WHEN** an agent stitches an atlas of more than about 20 plates and can start subagents
- **THEN** it forks one working copy per group of seams, gives each subagent its copy and seam list, merges the copies when they finish, solves, and re-checks the seams where groups meet
