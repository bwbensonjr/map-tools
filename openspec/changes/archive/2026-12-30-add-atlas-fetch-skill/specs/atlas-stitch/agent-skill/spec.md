# Spec Delta

## MODIFIED Requirements

### Requirement: Prescribed workflow
The skill SHALL prescribe these steps in order:
- set up the project and config; when the scans are not yet on disk but the atlas is online, get them with `atlas-fetch` first
- record plate adjacency from the index map
- seed at least three control features per seam
- validate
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
