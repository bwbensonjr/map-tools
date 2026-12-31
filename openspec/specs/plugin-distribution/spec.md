# plugin-distribution Specification

## Purpose

Makes the map-tools repository installable in Claude Code as a plugin marketplace whose `map-tools` plugin carries the repository's map skills, with versioned updates and a fast local development loop.

## Requirements

### Requirement: Repository is a plugin marketplace
The repository root SHALL hold a marketplace manifest naming the marketplace `map-tools`, giving an owner, and listing one plugin, `map-tools`, whose source is a relative path to the plugin directory.

#### Scenario: Marketplace added from GitHub
- **WHEN** a user runs `/plugin marketplace add bwbensonjr/map-tools`
- **THEN** Claude Code adds the `map-tools` marketplace and lists the `map-tools` plugin as available

### Requirement: Plugin directory and manifest
The `map-tools` plugin SHALL live in its own directory with a plugin manifest giving its name, version, description, author, license and homepage. Its skills SHALL be under the plugin's skills directory.

#### Scenario: Install from the marketplace
- **WHEN** a user runs `/plugin install map-tools@map-tools`
- **THEN** the plugin installs, and in a new session the `map-tools:atlas-stitch` and `map-tools:atlas-fetch` skills are available

#### Scenario: Description covers every skill
- **WHEN** the plugin carries more than one skill
- **THEN** the plugin manifest's description and the marketplace entry's description name what each skill is for

### Requirement: Lean installed footprint
Only the plugin directory SHALL be installed. Repository-only material (examples, tests, OpenSpec files, development config) SHALL stay outside the plugin directory.

#### Scenario: Installed copy contents
- **WHEN** the plugin is installed
- **THEN** the installed copy contains the plugin manifest and skills, and no `examples/`, `tests/` or `openspec/` directories

### Requirement: Versioned updates
The plugin manifest SHALL carry a semantic version, set in that manifest only and not in the marketplace entry. Each change to the plugin's contents that users should receive SHALL bump that version, and the change history SHALL record it.

#### Scenario: Update delivered by version bump
- **WHEN** the plugin version is raised and pushed, and an installed user runs `/plugin marketplace update map-tools`
- **THEN** the user's installed plugin moves to the new version

#### Scenario: Unbumped change not delivered
- **WHEN** plugin files change on the default branch without a version change
- **THEN** installed users keep the previous version until the version is raised

### Requirement: Manifest validation
The marketplace and plugin manifests SHALL pass `claude plugin validate` with no errors and no warnings, and the repository SHALL make this check part of its test run.

#### Scenario: Validation passes
- **WHEN** `claude plugin validate --strict` runs on the repository root and on the plugin directory
- **THEN** both report that validation passed

#### Scenario: Broken manifest caught
- **WHEN** a manifest is edited into invalid JSON or loses its name
- **THEN** the validation check in the test run fails

### Requirement: Local development loop
The README SHALL document how to try the plugin from a working copy without publishing: `claude --plugin-dir plugins/map-tools` with `/reload-plugins`, or adding the local checkout as a marketplace. Edits SHALL then take effect without a version bump.

#### Scenario: Edit seen without release
- **WHEN** a developer starts Claude Code with `--plugin-dir plugins/map-tools`, edits `SKILL.md` and runs `/reload-plugins`
- **THEN** the edited skill text is what the session loads
