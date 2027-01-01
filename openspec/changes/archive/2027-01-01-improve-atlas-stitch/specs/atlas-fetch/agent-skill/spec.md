## ADDED Requirements

### Requirement: Library of Congress guidance
The skill SHALL tell the agent to give a Library of Congress resource link to `list` as is, and SHALL document how the image id is built from the resource id, the `ca000001` and Sanborn page names, and that front matter means a plate offset is needed.

#### Scenario: Library of Congress viewer link
- **WHEN** the user gives a `www.loc.gov/resource/...?sp=N` link for an atlas
- **THEN** the agent runs `list` on that link, checks small copies of the first pages to set `--plate-offset`, and does not request the www.loc.gov page itself
