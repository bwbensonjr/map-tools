# Design

## Context

See proposal.md (Why) for motivation and the specs under `specs/atlas-fetch/` for required behaviour.

What was observed while preparing this change (2026-12-30):
- Harvard's image server answers directly. `https://mps.lib.harvard.edu/assets/images/drs:<id>/info.json` returns a IIIF Image API 2 `info.json` (for example drs:6592068 is 5472 x 7147, level 2, 512-pixel tiles, no `maxWidth`), though it quietly caps any one image at 5000 px on the long side (see the download decision). `.../full/full/0/default.jpg?download=true` returns the full JPEG (about 3.7 MB for drs:45087175, a Boston 1912 page).
- The CURIOSity catalog pages in `historical-maps/README.md` answer non-browser clients with an empty HTTP 202, a bot challenge, so they cannot be read by a script. Harvard documents that a viewer link becomes a manifest URL by dropping `/view` and anything from `$` onward (`https://iiif.lib.harvard.edu/manifests/ids:...` or `drs:...`). The manifest id is the object's id, not a page id: `manifests/drs:6592068` returns 404.
- Library of Congress (`family-tree/maps/Novillis/README.md`) serves images from `tile.loc.gov/image-services/iiif/...`. Its `www.loc.gov` item pages, including `manifest.json`, sit behind a Cloudflare challenge for scripts.
- The two existing download scripts (`examples/cambridge-1916-bromley/download.sh`, `family-tree/maps/Cambridge-1916/download.sh`) loop `curl` over consecutive drs ids. Only the first checks for existing files.
- `atlas-stitch init` writes `[scans] pattern = "plate-{n}.jpg"`, `offset = 0`.

The plugin conventions from `add-atlas-stitch-skill` apply: one PEP 723 script inside the skill run with `uv run`, `${CLAUDE_SKILL_DIR}` paths, a short SKILL.md with references, tests importing the script by path, and a version bump per user-visible change.

## Goals / Non-Goals

**Goals:**
- From a manifest, an image link or an id range to plate scans `atlas-stitch` reads, in two commands (`list`, `fetch`) with a reviewable file in between.
- Safe to interrupt and rerun at any point.
- Tests that need no network and run in a few seconds.

**Non-Goals:**
- Parallel downloads. Atlases are tens of pages, and one request at a time is kinder to library servers.
- Parsing catalog HTML or any site-specific page scraping.
- IIIF authentication (Auth API) flows.
- Preserving the server's original file format (TIFF, JPEG 2000). Scans are saved as JPEG, the format `atlas-stitch` and its examples use.

## Decisions

### Separate skill and script, not a subcommand of `atlas_stitch.py`
`plugins/map-tools/skills/atlas-fetch/scripts/atlas_fetch.py` is its own skill and script. Downloading is triggered by different requests ("get the plates from this link") than stitching. The description of each skill stays focused, and `atlas_stitch.py` keeps its OpenCV dependency set while the fetcher needs almost none.
*Alternatives:*
- `atlas_stitch.py fetch`: one script, but it makes the stitch skill's description broader and loads OpenCV just to download.
- Only a reference file that tells the agent to write `curl` loops: no resume, size checks or tile fallback, and the same hand-written script every time.

### Two steps with `pages.csv` between them
`list SOURCE` writes `pages.csv` (`order,label,plate,image,width,height,service`). `fetch [--plates R] [--all]` reads it. Plate numbering is the step most likely to be wrong, because labels vary and many manifests label pages "Page 41" or "Seq. 41". A plain CSV lets the agent or the user fix it and keeps a record of where each scan came from. `fetch` never re-reads the source, so a corrected file is the only truth.
*Alternative:* one command with a numbering flag (`--first-plate-at 3`). Too weak for atlases with unnumbered insets, missing plates or out-of-order scanning.

### Source detection by response, not by host
`list` fetches the URL and decides by content:
- JSON with `@context` naming the Presentation API, or `type: Manifest`: a manifest (v2 `sequences[0].canvases`, v3 `items`)
- JSON with `@context` naming the Image API, or a URL matching the Image API request syntax (`{base}/{region}/{size}/{rotation}/{quality}.{fmt}`): a single image, reduced to its base id and `info.json`
- `--range A-B` with an `{n}` template: each number becomes a single-image source

Anything else (HTML, empty 202, 403 challenge) fails with the "unusable source" message. No per-library code is needed. Harvard, Library of Congress (`tile.loc.gov`), David Rumsey and most digital collections share IIIF.

### Plate-number parsing
A small ordered set of label patterns: `plate|pl\.?|sheet|map|blatt` followed by an Arabic or Roman number, optionally with a letter suffix ("Plate 12A" gives plate number `12A`, which is kept but warned about because `atlas-stitch` plates are integers). Labels matching `index|key map|key` mark the index page. v3 language maps (`{"en": ["Plate 13"]}`) are flattened to their first value. Unmatched pages get an empty plate.

### Downloading full images, with a piecewise fallback
For a page with an image service:
1. Work out the target size: the full size, or with `--max-size PX` the size whose long side is PX.
2. Request it in one piece: `{base}/full/full/0/default.jpg` (Image API 2), `{base}/full/max/0/default.jpg` (3), or `{base}/full/!PX,PX/0/default.jpg` for a maximum size. Skip this when `info.json` declares `maxWidth`, `maxHeight` or `maxArea` below the target.
3. Check the decoded size. A best-fit answer within one pixel of the target is resized to it exactly. Harvard answers `!2000,2000` with 2001 px.
4. Otherwise assemble the image from regions requested at full size (`{x},{y},{w},{h}/{w},/0/default.jpg`). Use the largest square the server is known to send: its declared limit, or the long side of the smaller image it answered with. Fall back to the server's own tiles when a region fails. Downscale the result when a maximum size was asked for, and save as JPEG (quality 95).

Region size matters. Harvard's image server declares no limit, but it answers any full-size request with at most 5000 px on the long side (a 10529 x 7078 Boston plate comes back 5000 x 3361), and it does send 5000 x 5000 regions at full size. With 512-pixel tiles a Boston plate takes 294 requests and 6-8 minutes at the 1 s delay. With 5000-pixel regions it takes 6 requests and about 20 s.

`--max-size` exists because full resolution is not always what a stitch wants. The Cambridge example's scans, and the pixel-valued defaults in `atlas-stitch` (`content.close_px`, `page.frame_margin`), come from Harvard's 5000 px downloads, which is what `download.sh` gets. Full resolution is twice that scale and four times the pixels. Full resolution stays the default. `--max-size 5000` gives scans matching the example.

Pages with only a static image URL are downloaded as they are, size-checked against the canvas size when given, resized locally for a maximum size, and have no fallback.

Pillow is the only third-party dependency: it decodes to check size, assembles pieces, resizes, and re-encodes non-JPEG responses. HTTP uses `urllib.request` from the standard library, which avoids `requests` and keeps resolution fast.
*Alternatives:*
- OpenCV, as in `atlas_stitch.py`. Much heavier for a downloader, and Pillow reads more formats.
- Tiles only. Correct, but about 50 times more requests on servers like Harvard's.
- Defaulting to 5000 px to match the example. That would quietly throw away detail the library offers.

### Writes, resume, politeness
- Download to `scans/<name>.part`, check, then `os.replace` to the final name. A rerun treats a final-named file as complete only if Pillow reads it at the expected size. A `.part` file is always discarded.
- Sequential requests with `--delay` (default 1.0 s) after each one, tiles included. Retries: up to 5 for 429, 5xx, timeouts and connection resets, with back-off 2, 4, 8, 16, 32 s, or `Retry-After` when it is longer.
- User-Agent `map-tools-atlas-fetch/<version> (+https://github.com/bwbensonjr/map-tools)`: identifies the tool, carries no personal data, and does not pose as a browser.

### No edits to `atlas.toml`
File names match the `atlas-stitch init` template (`plate-{n}.jpg`, offset 0), so a fresh project needs no change. `fetch` reads `atlas.toml` with `tomllib` to check that the pattern finds each file, and otherwise prints the `[scans]` block to paste. Writing TOML would need another dependency or fragile text edits to a file the user maintains by hand.

### Test fixture: local IIIF server
`tests/iiif_server.py` starts `http.server` on a free localhost port in a thread. It serves synthetic images generated in a temporary directory with Pillow and exposes:
- v2 and v3 manifests
- `info.json` with and without `maxWidth`
- full-image and tile endpoints
- configurable faults: 404 on one id, 429 with `Retry-After`, 403, a truncated body, an HTML "challenge" with status 202

Tests run `fetch` with `--delay 0` and a back-off override so they finish fast. One optional test marked `network`, skipped by default, lists the drs:45087175 Harvard image to catch drift in the real server.

## Risks / Trade-offs

- [Manifest URL hard to find for blocked catalogs] → The sources reference gives each library's documented manifest pattern. The range source covers the README's "example download link" case without a manifest, at the cost of guessing which ids belong to the atlas: `list` shows labels and sizes, so stray pages are visible in `pages.csv`.
- [Id ranges include non-plate pages] (covers, blank versos, ids from a neighbouring item) → Pages without labels get no plate number, so `fetch` skips them by default, and the agent is told to check the range against the index map.
- [Plate labels misparsed] → `pages.csv` is reviewed before fetching, and duplicate plate numbers block the run.
- [JPEG re-encoding after piecewise assembly] → Quality 95 keeps the loss far below what control-point reading notices, and a direct full-image answer saves the server's bytes unchanged.
- [Full-resolution scans differ in scale from the Cambridge example] → `--max-size 5000` matches it. The skill says to choose one size for every plate of an atlas and keep it.
- [Large images in memory] → A 10000 x 8000 RGB canvas is about 240 MB, acceptable on a laptop. Atlases with larger scans are rare.
- [Library terms of use] → The skill tells the agent to point the user to the library's terms before sharing images. The tool only downloads what the server serves publicly.

## Migration Plan

Additive: a new skill in the same plugin. Release as plugin version 0.2.0. Installed users get it with `/plugin marketplace update map-tools`. Rollback is reverting the commit and releasing 0.2.1. The Cambridge example's `download.sh` stays as it is.

## Open Questions

- Whether to replace `examples/cambridge-1916-bromley/download.sh` with an `atlas-fetch` command once the skill has been used on a few real atlases. Doing so would change the example's file names (`drs-N.jpg` to `plate-N.jpg`) and its `atlas.toml`, so it is left for a later change.
