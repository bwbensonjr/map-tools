## ADDED Requirements

### Requirement: Library of Congress resource source
The `list` command SHALL accept a Library of Congress resource page link (`www.loc.gov/resource/<class>.<item>/`, with or without `?sp=N`) and SHALL NOT request that page. It SHALL build the item's IIIF service id on `tile.loc.gov` from the resource id, check the page named `ca` plus the six-digit `sp` number (or 1), and print the image template it found.

#### Scenario: Service id from the resource id
- **WHEN** `list` is given `https://www.loc.gov/resource/g3764sm.gla00253/?sp=4`
- **THEN** it checks `service:gmd:gmd376m:g3764m:g3764sm:gla00253:ca000004/info.json` on `tile.loc.gov` and prints the template ending `:ca{n:06d}/info.json`

### Requirement: Library of Congress item pages listed
After finding a Library of Congress item's template, `list` SHALL list its pages from 1 until three ids in a row are missing, or only the ids given with `--range`, and SHALL apply `--plate-offset` as for a template.

#### Scenario: Land ownership atlas
- **WHEN** `list` is given the Somerville resource link above with `--plate-offset 5`
- **THEN** it lists ids 1-31 except the missing id 3, numbers id 6 as plate 1, and requests nothing from www.loc.gov

### Requirement: Library of Congress images not found
When the checked page is missing, or the resource class is not a map class (`g` and four digits), `list` SHALL fail without listing and ask for one page's image link from the viewer's download menu.

#### Scenario: Different page names
- **WHEN** `list` is given a resource link whose images are not named `ca000001`, such as a Sanborn atlas
- **THEN** after one image request it exits non-zero, names the address it tried, and asks for an image link from the viewer's download menu

### Requirement: Range probing on server errors
While `list` checks the ids of a range or a Library of Congress item, it SHALL retry an HTTP 5xx answer for an id's `info.json` at most once and then report that id as missing. HTTP 429 and network errors SHALL keep the full retry count and `Retry-After`. `fetch` SHALL keep its full retries for 5xx.

#### Scenario: Missing id answered with 503
- **WHEN** an id in a range answers HTTP 503 on every request
- **THEN** `list` asks for it twice, reports it as missing with "HTTP 503", and lists the other ids
