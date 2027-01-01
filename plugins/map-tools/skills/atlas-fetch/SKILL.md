---
name: atlas-fetch
description: Download the plate (page, sheet) images of a digitized map atlas or map book from a library or archive digital collection, at full resolution, into a project ready for atlas-stitch. Covers fire-insurance, real-estate and county atlases (Sanborn, Bromley, Hopkins, Baist and similar) served over IIIF, as at Harvard Library, the Library of Congress and David Rumsey. Takes a IIIF manifest URL, an image or download link, or a numbered range of image links; reads plate numbers from page labels; saves plate-N.jpg files. Use whenever someone gives a library catalog, viewer, manifest or image link for an atlas and wants its plates downloaded, fetched, grabbed or saved, usually to stitch them, even if they never say IIIF or manifest, and when a hand-written download loop for atlas pages keeps failing. Not for stitching scans already on disk (use atlas-stitch), downloading map tiles from XYZ or WMTS tile servers, or saving one standalone map image.
allowed-tools: Bash(uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_fetch.py" *)
---

# Atlas fetch

Downloads the plates of a digitized atlas into a project directory, named the
way `atlas-stitch` expects (`scans/plate-N.jpg`, `scans/index.jpg`). It works
with any IIIF image server, the standard most library collections use. Two
commands with a file to check in between:

```bash
uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_fetch.py" --help
```

`list` writes `pages.csv` (one row per page: label, plate number, image, size).
`fetch` downloads the plates it names. Both take `--project DIR` or run inside
the project directory. Use the same directory as the `atlas-stitch` project.

## Workflow

1. **Find a source.** One of: a IIIF manifest URL (the whole atlas), a IIIF
   image or download link (one page), a URL template with `{n}` and a range
   of ids, or a Library of Congress `www.loc.gov/resource/...` link (read
   from its image server). Catalog pages are often blocked for scripts. Never try to get past
   a challenge or login: derive the manifest from the library's documented
   pattern, or ask the user for the manifest URL or one example image link.
   Library-by-library steps are in [references/sources.md](references/sources.md).
2. **List the pages** into the project.
   ```bash
   uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_fetch.py" list "https://iiif.example.org/manifests/atlas-1912.json" --project boston-1912
   ```
3. **Check the plate numbers** in `pages.csv` before fetching. Labels like
   "Plate 13" or "Pl. XIII" are read for you, and "Index" is marked `index`.
   Pages with no plate number are skipped. If labels give none (a range of
   ids, "Seq. 41"), fill in the `plate` column: from the index map, a
   downscaled look at the pages, or the user. Two pages with one plate number
   stop `fetch`.
4. **Fetch** the plates the user wants (the index map comes too).
   ```bash
   uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_fetch.py" fetch --plates 1-16 --project boston-1912
   ```
   Full resolution is the default. `--max-size 5000` saves at most 5000 px on
   the long side: Harvard's standard download size, the scale of the Cambridge
   example and of `atlas-stitch`'s pixel defaults, and a quarter of the
   pixels. Use one size for every plate of an atlas. A rerun skips complete
   scans, so an interrupted fetch is resumed by running it again.
5. **Report** the summary: downloaded, skipped and failed pages with reasons.
   `fetch` exits non-zero when any page failed. See
   [references/troubleshooting.md](references/troubleshooting.md).
6. **Hand off to `atlas-stitch`.** `fetch` says whether the project's
   `atlas.toml` finds the scans. A project from `atlas-stitch init` does with
   no change. Otherwise it prints the `[scans]` settings to use. Remind the
   user to check the library's terms of use before sharing or publishing the
   images or a mosaic made from them.

## Commands

| Command | Purpose |
|---|---|
| `list SOURCE [--range A-B] [--plate-offset K] [--force]` | resolve a source into `pages.csv`; never overwrites without `--force` |
| `fetch [--plates 1-16] [--all] [--scans DIR] [--max-size PX]` | download the plates in `pages.csv`; `--all` adds unnumbered pages as `page-N.jpg`; `--max-size` caps the long side |

Both take `--delay S` (default 1 s after each request), `--retries` and
`--backoff`. Keep the default delay unless the user asks otherwise.

Example commands with real arguments:

```bash
uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_fetch.py" list "https://mps.lib.harvard.edu/assets/images/drs:45087175/full/full/0/default.jpg?download=true"
uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_fetch.py" list "https://mps.lib.harvard.edu/assets/images/drs:{n}/info.json" --range 6592070-6592086 --plate-offset 6592070
uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_fetch.py" fetch --plates 1-16
uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_fetch.py" fetch --plates 1-16 --max-size 5000
```

The second line is the 1916 Bromley Cambridge atlas: plate N is image
drs:<6592070 + N>, and 6592070 itself (n minus offset is 0, so no plate
number) is the index map. Mark it `index` in `pages.csv` to fetch it.

## Pitfalls (in brief)

- **Never get past access controls.** No retrying a challenge page with
  browser headers, no CAPTCHA or login workarounds. Ask the user for a
  manifest or image link instead.
- **Keep the polite delay.** Library servers are shared. One request at a
  time with the default delay is the tool's design. Small previews you fetch
  to read plate numbers (`<base>/full/600,/0/default.jpg`) go one at a time
  too: parallel requests get HTTP 500 and 503 from Harvard.
- **Check plate numbers against the index map.** Scans are often out of
  order, and atlases have unnumbered insets, missing plates and covers.
- **Id ranges catch stray pages:** covers, blank versos, pages of the next
  item. Look at labels and sizes in `pages.csv`, and at the pages themselves
  when in doubt.
- **Letter-suffixed plates** ("12A") are kept, but `atlas-stitch` numbers
  plates with integers: give them their own number, or a `[plate.N] scan` entry.
- **Terms of use.** Public scans are not always free to republish. Point the
  user to the holding library's terms.
