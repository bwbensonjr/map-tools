# atlas-fetch/agent-skill Specification

## Purpose

Packages atlas downloading as an agent skill. An agent given a link to a digitized map atlas loads it, gets the right plates onto disk under the right names, and hands off to `atlas-stitch`.

## Requirements

### Requirement: Skill triggering description
The skill's frontmatter description SHALL say when to use it: downloading the page or plate images of a digitized map atlas or map book from a library or archive (IIIF manifests, image links) for stitching. It SHALL also say when not to: stitching scans already on disk, map tile servers, and single-image downloads with no atlas.

#### Scenario: Catalog link given
- **WHEN** a user gives a library catalog link for a 1912 atlas and asks to get plates 1-20 so they can be stitched
- **THEN** the description matches the request and the agent loads the skill

#### Scenario: Scans already on disk
- **WHEN** a user asks to stitch plate scans that are already in a local folder
- **THEN** the description indicates `atlas-stitch` covers it, not this skill

#### Scenario: Tile server request
- **WHEN** a user asks to download XYZ map tiles for a bounding box
- **THEN** the description indicates the skill does not cover it

### Requirement: Prescribed workflow
The skill SHALL prescribe these steps in order:
- find a usable source: a IIIF manifest, an image link, or an id range
- run `list` into the project and review `pages.csv`, fixing plate numbers against the index map or page labels
- fetch the plates the user wants
- report the summary and any failed pages
- hand off to `atlas-stitch` with the scans settings `fetch` reported

#### Scenario: Agent reviews plate numbers before fetching
- **WHEN** an agent uses the skill on a manifest whose labels give no plate numbers
- **THEN** it fills in `pages.csv`, from a downscaled look at the pages or the user's answer, before running `fetch`

### Requirement: Finding a source
The skill SHALL tell the agent how to turn a catalog or viewer link into a source: look for a IIIF manifest link, or derive one by the library's documented URL pattern. When that fails, it SHALL ask the user for the manifest URL or an example image link, which the README-style "example download link" supplies.

#### Scenario: Catalog page blocked
- **WHEN** the catalog page answers with a bot challenge
- **THEN** the agent does not try to get past it, and asks the user for the item's manifest URL or an example image link

### Requirement: Respect for access controls and terms
The skill SHALL tell the agent not to get past logins, paywalls, CAPTCHAs or bot challenges, not to raise the request rate above the script's default without the user's say-so, and to tell the user to check the holding library's terms of use before the images are shared or published.

#### Scenario: Agent asked to go faster
- **WHEN** a download of 40 plates is slow and the agent considers removing the delay
- **THEN** the skill's guidance leads it to keep the default delay unless the user asks otherwise

### Requirement: Progressive disclosure
SKILL.md SHALL stay short: purpose, workflow, commands and pitfalls in brief. Source forms with worked examples (Harvard, Library of Congress, generic IIIF) and troubleshooting SHALL live in reference files it links to.

#### Scenario: Reference loaded on demand
- **WHEN** an agent needs to find the manifest for a Harvard Library item
- **THEN** SKILL.md points it to the sources reference, which gives the steps

### Requirement: Self-contained script invocation
The skill's script SHALL run with `uv run` from any directory, with its Python dependencies declared inline and no project install. SKILL.md SHALL refer to it through `${CLAUDE_SKILL_DIR}`, never through a repository or home-directory path.

#### Scenario: Run from the plugin cache
- **WHEN** the plugin is installed from the marketplace and an agent runs the help command exactly as SKILL.md gives it
- **THEN** the script found in the installed copy runs and lists every subcommand

### Requirement: Distributed in the map-tools plugin
The skill SHALL ship in the `map-tools` plugin (see `plugin-distribution`) and be invoked as `map-tools:atlas-fetch`.

#### Scenario: Skill available after plugin install
- **WHEN** a user installs the `map-tools` plugin and starts a new session
- **THEN** `map-tools:atlas-fetch` appears in the agent's list of available skills

### Requirement: Library of Congress guidance
The skill SHALL tell the agent to give a Library of Congress resource link to `list` as is, and SHALL document how the image id is built from the resource id, the `ca000001` and Sanborn page names, and that front matter means a plate offset is needed.

#### Scenario: Library of Congress viewer link
- **WHEN** the user gives a `www.loc.gov/resource/...?sp=N` link for an atlas
- **THEN** the agent runs `list` on that link, checks small copies of the first pages to set `--plate-offset`, and does not request the www.loc.gov page itself
