# atlas-stitch/agent-skill Specification

## Purpose

Packages the atlas-stitching method as an agent skill. An agent asked to join scanned atlas plates loads it, follows a proven workflow, and avoids known dead ends.

## Requirements

### Requirement: Skill triggering description
The skill's frontmatter description SHALL say when to use it. That means combining scanned plates or sheets of a bound map atlas (fire-insurance, real-estate, Sanborn, Bromley and similar) into one map. It SHALL also say when not to: georeferencing or single-image map work.

#### Scenario: Atlas request
- **WHEN** a user asks an agent to stitch plates 13 to 16 of a 1916 atlas into one map
- **THEN** the description matches the request and the agent loads the skill

#### Scenario: Unrelated map request
- **WHEN** a user asks to georeference one scanned map to modern coordinates
- **THEN** the description indicates the skill does not cover it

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

### Requirement: Progressive disclosure
SKILL.md SHALL stay short: purpose, workflow, commands and pitfalls in brief. The full config reference, seam-inspection guide and detailed pitfalls SHALL live in reference files it links to.

#### Scenario: Reference loaded on demand
- **WHEN** an agent needs the meaning of a config key
- **THEN** SKILL.md points it to the config reference file, which documents every key

### Requirement: Self-contained script invocation
The skill's script SHALL run with `uv run` from any directory, with its Python dependencies declared inline, and with no project install.

#### Scenario: Fresh machine
- **WHEN** an agent on a machine with uv but no project environment runs the script's help command
- **THEN** uv resolves the dependencies and the help text lists every subcommand

### Requirement: Script located from the installed skill
SKILL.md SHALL refer to its script through the skill-directory substitution `${CLAUDE_SKILL_DIR}`, never through a repository or home-directory path. The commands it gives SHALL then work from the plugin's installed copy wherever Claude Code placed it.

#### Scenario: Run from the plugin cache
- **WHEN** the plugin is installed from the marketplace and an agent runs the help command exactly as SKILL.md gives it
- **THEN** the script found in the installed copy runs and lists every subcommand

### Requirement: Distributed in the map-tools plugin
The skill SHALL ship in the `map-tools` plugin (see `plugin-distribution`) and be invoked as `map-tools:atlas-stitch`.

#### Scenario: Skill available after plugin install
- **WHEN** a user installs the `map-tools` plugin and starts a new session
- **THEN** `map-tools:atlas-stitch` appears in the agent's list of available skills

### Requirement: Worked example
The repository SHALL include the Cambridge 1916 Bromley project as a worked example:
- its config, control points and control lines
- a script that downloads the public scans; scans are not committed
- instructions to reproduce the mosaic

#### Scenario: Reproduce the example
- **WHEN** a user downloads the scans with the example script and runs solve and render on the example project
- **THEN** the mosaic covers plates 1 to 16, and every control feature agrees within 5 px after local corrections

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
