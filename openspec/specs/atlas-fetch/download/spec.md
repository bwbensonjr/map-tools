# atlas-fetch/download Specification

## Purpose

Downloads the selected page images of an atlas at full resolution into an `atlas-stitch` project, reliably and politely, with names and settings that `atlas-stitch` reads without further editing.

## Requirements

### Requirement: Plate selection
The `fetch` command SHALL download the pages of `pages.csv` that have a plate number. It SHALL also download the index map when one is marked. A `--plates` range such as `1-16` or `3,5,7-9` SHALL limit the plates. `--all` SHALL also include pages without a plate number.

#### Scenario: Range of plates
- **WHEN** `fetch --plates 1-16` runs on a list of 36 plates and an index map
- **THEN** it downloads plates 1 to 16 and the index map, and nothing else

#### Scenario: Selected plate not in the list
- **WHEN** `--plates 1-40` names plates that `pages.csv` does not have
- **THEN** `fetch` downloads the plates it has and names the missing plate numbers in its summary

### Requirement: Full-resolution download
By default each image SHALL be downloaded at the full size the server reports for it, and its saved width and height SHALL be checked against that size. A mismatch SHALL be reported as a failure for that page.

#### Scenario: Full size saved
- **WHEN** a page's `info.json` reports 5472 x 7147
- **THEN** the saved scan is 5472 x 7147 pixels

#### Scenario: Server returns a reduced image
- **WHEN** the server answers a full-size request with a smaller image
- **THEN** that image is not saved as the scan, and `fetch` builds the full size in pieces or reports the page as failed

### Requirement: Maximum size
With `--max-size PX`, `fetch` SHALL save each image scaled so its long side is at most PX, keeping the aspect ratio, and check it against that size. Images already within PX SHALL be saved at full size. A server's best-fit answer one pixel off the target SHALL be resized to the exact target.

#### Scenario: Harvard's standard size
- **WHEN** a 10529 x 7078 plate is fetched with `--max-size 5000`
- **THEN** the saved scan is 5000 x 3361 pixels, from one image request

#### Scenario: Server rounds up
- **WHEN** the server answers a best-fit request for 2000 px with a 2001 px image
- **THEN** the saved scan is resized to exactly the target size

#### Scenario: Different size on rerun
- **WHEN** plates were fetched with `--max-size 5000` and `fetch` runs again without it
- **THEN** each 5000 px scan is reported as incomplete and downloaded again at full size

### Requirement: Piecewise fallback
When a server will not send a page at the wanted size in one request, because its `info.json` declares limits below that size, the request fails, or it answers with a smaller image, `fetch` SHALL build the image from regions as large as the server is known to send: its declared limit, or the size it answered with. When those regions fail, it SHALL use the tiles the server offers.

#### Scenario: Declared cap
- **WHEN** a page is 8000 x 6000 and its `info.json` sets `maxWidth` 2000 and offers 512-pixel tiles
- **THEN** `fetch` saves an 8000 x 6000 scan assembled from 2000-pixel regions (12 requests), identical to the source image apart from JPEG re-encoding

#### Scenario: Undeclared cap
- **WHEN** Harvard's image server answers a full-size request for a 10529 x 7078 plate with a 5000 x 3361 image, and declares no limit
- **THEN** `fetch` saves a 10529 x 7078 scan assembled from 5000-pixel regions (6 requests)

#### Scenario: Regions refused
- **WHEN** a region request fails
- **THEN** `fetch` builds the image from the server's tiles instead

### Requirement: Predictable file names
Scans SHALL be saved in the project's scans directory (default `scans/`) as `plate-N.jpg` with the plate number unpadded, the name the `atlas-stitch init` template expects. The index map SHALL be saved as `index.jpg`, and pages without a plate number as `page-N.jpg` by list order. Scans SHALL be saved as JPEG.

#### Scenario: Names for plates and index
- **WHEN** plates 1, 2 and 13 and the index map are fetched
- **THEN** `scans/` holds `plate-1.jpg`, `plate-2.jpg`, `plate-13.jpg` and `index.jpg`

### Requirement: Resumable and safe writes
`fetch` SHALL write each image to a temporary file and rename it only once complete and checked. On a rerun it SHALL skip scans already present at the expected size and download only the rest.

#### Scenario: Interrupted run resumed
- **WHEN** a fetch of 16 plates is interrupted after 9, and `fetch` is run again
- **THEN** the 9 complete scans are kept untouched, the other 7 are downloaded, and no partial file is left under a final name

#### Scenario: Truncated file replaced
- **WHEN** a scan under its final name is smaller than the expected size
- **THEN** `fetch` reports it and downloads it again

### Requirement: Polite and robust requests
`fetch` SHALL make one request at a time with a delay between requests (default 1 s, configurable), send a generic tool User-Agent with no personal details, and retry HTTP 429, 5xx and network errors with increasing back-off, honouring `Retry-After`. Other HTTP errors SHALL fail that page without retrying.

#### Scenario: Rate limited
- **WHEN** the server answers HTTP 429 with `Retry-After: 30`
- **THEN** `fetch` waits at least 30 s before retrying that page

#### Scenario: Forbidden page
- **WHEN** a page returns HTTP 403
- **THEN** `fetch` does not retry it, marks it failed, and goes on to the next page

### Requirement: Fetch summary and exit status
After a run, `fetch` SHALL print how many scans were downloaded, skipped as complete and failed, with each failed page's plate, label and reason. It SHALL exit non-zero when any selected page failed.

#### Scenario: One failure
- **WHEN** 15 of 16 plates download and one fails with HTTP 403
- **THEN** the summary lists 15 downloaded, 0 skipped and 1 failed with its plate, label and "HTTP 403", and the exit status is non-zero

### Requirement: Scans settings for atlas-stitch
After a run, `fetch` SHALL check whether the project's `atlas.toml` `[scans]` settings find the downloaded files. When they do not, or there is no `atlas.toml`, it SHALL print the settings that do (`dir`, `pattern = "plate-{n}.jpg"`, `offset = 0`). It SHALL NOT edit `atlas.toml`.

#### Scenario: New atlas-stitch project
- **WHEN** `fetch` runs in a project created by `atlas-stitch init` and downloads plates 1-4
- **THEN** it reports that `atlas.toml` already finds every fetched plate, and `atlas-stitch validate` reports no missing scans

#### Scenario: Existing scans table differs
- **WHEN** `atlas.toml` has `[scans]` with `pattern = "drs-{n}.jpg"`
- **THEN** `fetch` leaves `atlas.toml` unchanged and prints the `[scans]` settings that match the downloaded files
