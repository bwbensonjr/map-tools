# Spec Delta

## MODIFIED Requirements

### Requirement: Plugin directory and manifest
The `map-tools` plugin SHALL live in its own directory with a plugin manifest giving its name, version, description, author, license and homepage. Its skills SHALL be under the plugin's skills directory.

#### Scenario: Install from the marketplace
- **WHEN** a user runs `/plugin install map-tools@map-tools`
- **THEN** the plugin installs, and in a new session the `map-tools:atlas-stitch` and `map-tools:atlas-fetch` skills are available

#### Scenario: Description covers every skill
- **WHEN** the plugin carries more than one skill
- **THEN** the plugin manifest's description and the marketplace entry's description name what each skill is for
