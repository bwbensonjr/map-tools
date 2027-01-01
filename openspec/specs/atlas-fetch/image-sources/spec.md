# atlas-fetch/image-sources Specification

## Purpose

Turns a link to a digitized map atlas into an ordered, reviewable list of its page images, each tied to a plate number, so the right scans can be downloaded for stitching.

## Requirements

### Requirement: IIIF manifest source
The `list` command SHALL accept the URL of a IIIF Presentation manifest, version 2 or 3. It SHALL produce one page per canvas in manifest order, with the canvas label, the image service id, and the full width and height.

#### Scenario: Version 3 manifest
- **WHEN** `list` is given a v3 manifest with 40 canvases
- **THEN** it lists 40 pages in canvas order, each with its label, image service id, width and height

#### Scenario: Version 2 manifest
- **WHEN** `list` is given a v2 manifest whose single sequence has 40 canvases
- **THEN** it lists the same 40 pages as for the equivalent v3 manifest

#### Scenario: Canvas without an image service
- **WHEN** a canvas carries a static image URL and no IIIF image service
- **THEN** the page is listed with that image URL and is marked as having no tile fallback

### Requirement: Single IIIF image source
The `list` command SHALL accept the URL of a single IIIF Image API image: its `info.json`, its base id, or a full image request such as `.../full/full/0/default.jpg?download=true`. It SHALL resolve that to the image's base id and full size.

#### Scenario: Example download link
- **WHEN** `list` is given `https://mps.lib.harvard.edu/assets/images/drs:45087175/full/full/0/default.jpg?download=true`
- **THEN** it lists one page with base id `https://mps.lib.harvard.edu/assets/images/drs:45087175` and the size from that image's `info.json`

### Requirement: Id range source
The `list` command SHALL accept a URL template with an `{n}` placeholder, optionally with a format such as `{n:04d}`, and an inclusive numeric range. It SHALL list one page per number in order, skipping numbers whose image the server reports as missing and naming each one skipped.

#### Scenario: Range from an example link
- **WHEN** `list` is given the template `https://mps.lib.harvard.edu/assets/images/drs:{n}/full/full/0/default.jpg` and the range 6592068-6592105
- **THEN** it lists 38 pages, numbered by `n`

#### Scenario: Zero-padded ids
- **WHEN** `list` is given the template `https://tile.loc.gov/image-services/iiif/service:gmd:gmd376m:g3764m:g3764bm:g03693190901:03693_01_1909-{n:04d}/info.json` and the range 11-12
- **THEN** it lists the images with ids ending `-0011` and `-0012`

#### Scenario: Gap in the range
- **WHEN** one number in the range returns HTTP 404 for its `info.json`
- **THEN** that number is left out of the list and reported as missing, and the other pages are listed

#### Scenario: Plate numbers from the id
- **WHEN** `list` is given a range with `--plate-offset 6592070`
- **THEN** each page's plate number is its number minus 6592070, and numbers below 1 get no plate number

### Requirement: Unusable source reported
When a source URL returns an HTML page, a login page, or a bot challenge instead of a manifest or image, `list` SHALL fail with a message saying so and naming the source forms it accepts. It SHALL NOT retry with other headers or try to get past the challenge.

#### Scenario: Catalog page behind a challenge
- **WHEN** `list` is given a library catalog page that answers with an empty HTTP 202 or an HTML challenge page
- **THEN** it exits non-zero, says the URL is not a manifest or image, and suggests giving the item's IIIF manifest URL or an image link instead

### Requirement: Plate numbers from labels
The `list` command SHALL assign a plate number to each page whose label names one ("Plate 13", "Pl. 13", "Sheet 13", "Plate XIII"), and mark pages labelled as an index or key map. Pages with no recognizable plate number SHALL be listed with an empty plate number.

#### Scenario: Labelled plates
- **WHEN** canvases are labelled "Cover", "Index", "Plate 1" to "Plate 36"
- **THEN** the plates get numbers 1 to 36, "Index" is marked as the index map, and "Cover" has no plate number

#### Scenario: Unlabelled pages
- **WHEN** a manifest's canvases have labels like "Page 3" or none at all
- **THEN** every page is listed without a plate number and `list` warns that plate numbers must be filled in before fetching

### Requirement: Editable page list
The `list` command SHALL write the page list to `pages.csv` in the project directory, one row per page with its order, label, plate number, image URL or service id, width and height. It SHALL NOT overwrite an existing `pages.csv` unless told to.

#### Scenario: Corrected plate number kept
- **WHEN** a user edits a plate number in `pages.csv` and runs `fetch`
- **THEN** `fetch` uses the edited plate number

#### Scenario: Existing list protected
- **WHEN** `list` runs in a project that already has `pages.csv`
- **THEN** it leaves the file unchanged and says how to replace it

### Requirement: Duplicate plate numbers rejected
Before any download, `fetch` SHALL check `pages.csv` and refuse to run when two selected pages have the same plate number, naming the plate and both pages.

#### Scenario: Two pages labelled plate 12
- **WHEN** `pages.csv` gives plate 12 to two pages and plate 12 is selected
- **THEN** `fetch` exits non-zero before downloading anything and names plate 12 and both pages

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
