# Proposal

## Why

`atlas-stitch` starts from scans already on disk, but the atlases worth stitching mostly live in library digital collections. The two in `historical-maps/README.md`, the 1916 Cambridge and 1912 Boston Bromley atlases at Harvard, are listed only as a catalog page and one example image link. Getting their plates today means hand-writing a loop of `curl` calls over guessed image ids, as `family-tree/maps/Cambridge-1916/download.sh` and `examples/cambridge-1916-bromley/download.sh` both do. Nothing checks that the files are complete or full-size. Nothing links a scan to its plate number either, and the agent has to work out the `[scans]` block of `atlas.toml` by hand. A second skill in the `map-tools` plugin that turns a catalog link into a full set of named plate scans closes that gap, so "stitch plates 1-16 of this atlas" can start from a URL.

## What Changes

- Add an agent skill `atlas-fetch` to the `map-tools` plugin: a `SKILL.md` that tells an agent when and how to download the page images of a digitized map atlas into an `atlas-stitch` project, with reference files for sources and troubleshooting.
- Add a script `atlas_fetch.py`, self-contained under `uv run`, that:
  - **Resolves a source** into an ordered list of page images. Accepted sources:
    - a IIIF Presentation manifest (v2 or v3)
    - a single IIIF Image API image or `info.json` URL
    - a URL template with a numeric id range, the form the README's example links give
  - **Assigns plate numbers** from page labels ("Plate 13", "Pl. 13", "Index") and writes them to an editable `pages.csv` in the project. The user or agent corrects that file before downloading.
  - **Downloads** the selected plates at full resolution into the project's `scans/` directory with predictable names. It resumes and skips files already complete, writes through temporary files, retries with backoff, waits a polite delay between requests, and checks each image's size against the size the server reports.
  - **Falls back to tiles** when a server caps the size of a single image request, and assembles the full image from IIIF tiles.
  - **Names scans the way `atlas-stitch` expects** (`plate-N.jpg`, the `atlas-stitch init` default), checks that the project's `atlas.toml` finds them, and prints the `[scans]` settings to use when it does not.
- Make `atlas-stitch` hand off to `atlas-fetch` when the user has an online atlas rather than scans on disk.
- Add tests that run against a local HTTP server serving synthetic manifests, `info.json` files, images and tiles, so no network is needed. Add trigger-eval queries for the new skill, including near misses that belong to `atlas-stitch` or to neither skill.
- Raise the plugin version to 0.2.0, update its description and keywords, and document the skill in the README and CHANGELOG.

## Capabilities

### New Capabilities
- `atlas-fetch/image-sources`: turning a source (IIIF manifest, IIIF image, URL template with id range) into an ordered page list with labels, image service ids and sizes. Also covers plate-number assignment from labels and the editable `pages.csv`.
- `atlas-fetch/download`: fetching the selected pages at full resolution into the project: file naming, resume and integrity checks, retries and rate limiting, tile fallback, and writing the `[scans]` settings for `atlas-stitch`.
- `atlas-fetch/agent-skill`: the `SKILL.md` and its references. Covers the triggering description, the workflow it prescribes (resolve, review plate numbers, fetch, hand off to `atlas-stitch`), what it must not do (bypass access controls or bot challenges), and running its script from the installed plugin.

### Modified Capabilities
- `plugin-distribution`: the plugin now carries two skills; installing it makes both `map-tools:atlas-stitch` and `map-tools:atlas-fetch` available.
- `atlas-stitch/agent-skill`: the prescribed workflow's setup step points to `atlas-fetch` when the scans are not yet on disk.

## Impact

- **New files:** `plugins/map-tools/skills/atlas-fetch/` (`SKILL.md`, `references/`, `scripts/atlas_fetch.py`), `tests/test_atlas_fetch_*.py`, a local IIIF server fixture, and `tests/trigger/atlas-fetch.json`.
- **Changed files:** `plugins/map-tools/.claude-plugin/plugin.json` (version, description, keywords), `.claude-plugin/marketplace.json` (description), `plugins/map-tools/skills/atlas-stitch/SKILL.md` and `references/workflow.md` (hand-off), `tests/conftest.py`, `tests/trigger/run_trigger_eval.py` (skill name no longer hard-coded), `pyproject.toml`, `README.md`, `CHANGELOG.md`.
- **Worked example:** `examples/cambridge-1916-bromley/download.sh` is kept, so the example and its regression test do not depend on the new skill. The example README gains the equivalent `atlas-fetch` command.
- **Dependencies:** Python standard library for HTTP and JSON. Pillow is declared inline (PEP 723) and used only to check image sizes, assemble tiles and re-encode non-JPEG responses. Pillow is also added to the development dependency group for the tests.
- **Other repositories:** `historical-maps` and `family-tree` are not modified. The Boston 1912 atlas in `historical-maps` is the first intended real use.
- **Out of scope:**
  - Getting past logins, paywalls, CAPTCHAs or bot challenges. The skill stops and asks the user for a manifest or image link instead.
  - Site-specific scrapers for catalog HTML pages.
  - XYZ or WMTS map tile servers, and PDF atlases.
  - Georeferencing, image cleanup, or any change to how `atlas-stitch` aligns plates.
