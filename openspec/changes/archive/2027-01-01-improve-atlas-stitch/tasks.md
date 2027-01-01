# Tasks

## 1. Regions and per-plate content settings

- [x] 1.1 Add a `region()` parser (rectangle or polygon of at least 3 points) and a `fill_region()` rasteriser. Use them for `add_content` and `remove_content`. Verify with a test that rectangle configs give byte-identical content masks before and after, and that a malformed region fails validation naming the plate and key.
- [x] 1.2 Add the `[plate.N] content` polygon (replaces the rule's mask before add and remove). Verify with a synthetic-atlas test that a plate's content equals the polygon whatever its colours.
- [x] 1.3 Add `[plate.N] rule`, `min_saturation` and `min_value` overrides merged over `[content]`. Verify with tests that a frame-rule plate claims its whole frame interior while the others keep the colour rule, and that a lower threshold on one plate changes only that plate's mask.
- [x] 1.4 Add `[plate.N] clip` as a raster page mask (`page_mask()` = page rectangle ∩ clip), used by `label_map()` and `warp_plate()`, with `plate_bounds()` limited to the clip's box. Verify with a test that no pixel of a clipped plate appears outside its polygon in a render, including where no other plate covers the spot.
- [x] 1.5 Add `[plate.N] nominal_scale`, used by the solve's scale flag. Verify with a test that a plate at scale 1.48 with nominal 1.5 is not flagged, and is flagged without it.
- [x] 1.6 Change the default `fit.correction_radius` to 300 in `DEFAULTS` and `templates/atlas.toml`, and have `validate` print a note while the key is absent. Verify that the existing tests pass (update any that relied on 600) and that the Cambridge example still sets 600.
- [x] 1.7 Document `content`, `clip`, polygon regions, the per-plate content keys, `nominal_scale` and the new radius default in `references/config.md` and the template comments. Verify that the config-docs test (every known key documented) passes.

## 2. Plate geometry cache

- [x] 2.1 Add the `.cache/plates/<plate>-<key>/` store (`geom`, `small`, `content` items), keyed by `CACHE_VERSION`, scan path, size, `mtime_ns` and the config values each item depends on. Build reduced copies exactly as before (full decode plus `INTER_AREA`, stored losslessly), so outputs are unchanged. Verify with tests that a second `Atlas` reads frame boxes without decoding any scan (patch the decoder to count calls), that changing one plate's content override rebuilds only that plate's mask, and that touching a scan rebuilds its entry.
- [x] 2.2 Make `composite()` and panels decode full-resolution scans only for plates whose page reaches the window. Verify with a test on the synthetic atlas that a seam-composite on a two-plate window decodes only those plates at full resolution, and time a before/after seam-composite on the synthetic atlas.
- [x] 2.3 Have `init` write a `.gitignore` with `debug/` and `.cache/`, and document the cache (safe to delete) in `references/config.md` and `workflow.md`. Verify with a test that `init` creates the file and never overwrites an existing one.

## 3. Recolour and blank regions (issue #4)

- [x] 3.1 Extend `tests/synthetic_atlas.py` with optional thin pink boundary lines along some seams, a wide pink fill, and an inset box on one plate, all off by default. Verify that the existing synthetic-atlas tests are unchanged.
- [x] 3.2 Parse `[recolour]` (`hue` in degrees with wrap, `min_saturation`, `min_value`, `soft`, `to`, `max_width`) and `[plate.N] recolour` (`false` or a whole replacement table). Validate the values. Verify with config tests for the defaults, the wrap-through-0 hue range, the per-plate opt-out and replacement, and errors on bad values.
- [x] 3.3 Add a per-plate paper tone (median of low-saturation, bright pixels inside the frame of the reduced copy), stored in `geom.json`. Verify with a test that the synthetic plate's paper tone is within 5 levels of its known paper colour.
- [x] 3.4 Implement the recolour weight, the `grey` and `paper` targets and the `max_width` fill exclusion, applied to warped pixels in `composite()` and panels, with the width scaled to output pixels. Verify with tests that synthetic pink lines become low-saturation grey with about the same value (`grey`) or paper tone (`paper`), that green and yellow fills are unchanged, that the wide pink fill survives with `max_width = 12`, and that no halo remains (fringe saturation below the paper's plus a small margin).
- [x] 3.5 Implement `[plate.N] blank` regions painted with the paper tone on the display path. Verify with a test that the synthetic inset disappears from a render.
- [x] 3.6 Add `--no-recolour` to panels, scan-panels, seam-composite and render. Verify with tests that output with it matches the pre-recolour output, and that the label map (which plate supplies each pixel) is identical with and without recolour.
- [x] 3.7 Document `[recolour]`, `[plate.N] recolour` and `blank` in `references/config.md`, with a worked example for Bromley (thin lines only, brick fills kept) and Hopkins (pink to grey). Add the "distracting boundary colour" and "insets" pitfalls. Verify with the config-docs test and a manual read-through.

## 4. Inspection commands

- [x] 4.1 Add `scan-panels P X Y [P X Y ...]` (own centre and scan-pixel grid per plate), and make `panels --raw` call it with a shared centre. Verify with tests on panel size, per-plate tags, grid labels in scan pixels, and that `panels --raw` output is unchanged.
- [x] 4.2 Add `pick --scan NAME P X Y ...`, which appends scan-pixel rows with no fit. Verify with tests that the rows are exact, that the command works with no `transforms.json`, and that unknown plates write nothing.
- [x] 4.3 Add `overview [P...] [--extra PATH ...]` built from cached reduced copies. Verify with a test that the sheet holds every plate tag and is written under `debug/` with its path printed.
- [x] 4.4 Add `where` (plate → mosaic, global and corrected; `--to P` mosaic → plate, with an inside-page flag; `--render FILE U V` via the side JSON). Verify with tests that synthetic ground-truth points round-trip within 0.5 px and that a render pixel maps back within one output pixel.
- [x] 4.5 Add `seams [--pair A-B]`: feature counts, a pairwise similarity fit from scan pixels (scale ratio against the nominal-scale ratio, rotation, rms, worst feature), flags, a seam position after a solve, and a ready `seam-composite` command. Verify with synthetic tests that it works before any solve, that a 60 px misread seed is named as worst on its seam, that a nominal-scale plate is not flagged, and that the printed seam-composite command runs.
- [x] 4.6 Update `SKILL.md` (command table, workflow steps 1, 3, 4 and 7) and `references/workflow.md` and `seam-inspection.md` to use `overview`, `scan-panels`, `pick --scan`, `seams` and `where`, and to tell agents not to write helper scripts for these jobs. Verify with the skill-docs tests (the commands named in the docs exist in `--help`).

## 5. Working copies

- [x] 5.1 Add `fork DIR`: copies the config, control and fit files, makes scan paths absolute, writes `fork.json` and `.fork/base/`, and refuses a directory with a config. Verify with tests that commands in the copy read the original scans and never write to the original project.
- [x] 5.2 Add `merge COPY...`: 3-way merge against each copy's base, removed rows commented out with the copy's reason, added rows appended under a per-copy marker, rows added to the project after the fork kept, and conflicts checked across all copies before anything is written. Verify with tests for the two-copy scenario, a project row added after the fork, and a conflicting `(name, plate)` pair that writes nothing.
- [x] 5.3 Document parallel seam checks in `references/workflow.md` (grouping seams, a subagent brief template covering the copy, the seam list, reading only from panels, commenting out with reasons, and the report format; then merge, solve and re-check the seams between groups). Point to it from `SKILL.md`. Verify with a skill-docs test that the section exists and names `fork` and `merge`.

## 6. Pitfalls, release and integration

- [x] 6.1 Update `references/pitfalls.md` and the `SKILL.md` summary with the Boston and Somerville lessons listed in the agent-skill delta (hydrant stamps placed apart, index map as a clipped plate, insets, content polygons for barely coloured atlases, adjoining-plate numbers at plate edges, seams meeting only across water, the 300 px radius). Verify with a manual read-through against the delta spec.
- [x] 6.2 Bump the plugin version to 0.3.0 in `plugin.json` (and the marketplace entry if it carries a version), and add a CHANGELOG entry that lists the new keys and commands and marks the correction-radius default change as breaking. Verify with `test_plugin_manifests.py`.
- [x] 6.3 Integration check: run the full test suite, then run `validate`, `seams`, `solve`, `render --scale 0.1` and a `seam-composite` on the Cambridge example project with scans. Confirm its output matches the pre-change render apart from recolour (not set) and the timings improve. Record the timings in the PR description.
- [x] 6.4 Run `openspec validate improve-atlas-stitch --strict` and fix any findings.

## 7. atlas-fetch: Library of Congress

- [x] 7.1 Accept `www.loc.gov/resource/<class>.<item>/` links in `list`: build the `tile.loc.gov` service id, check the `sp` page (or 1) under `ca{n:06d}`, print the template, and list until three ids in a row are missing or over `--range`; fail with a request for a download-menu image link when the page is not found. Verify with tests against the local IIIF server standing in for tile.loc.gov, and with a live `list` of `g3764sm.gla00253`.
- [x] 7.2 Retry 5xx at most once while `list` probes ids, keeping full retries for 429, network errors and `fetch`. Verify with tests for a persistent 503 and for 429.
- [x] 7.3 Document LoC resource links, the id scheme, page names, the Somerville plate offset and the 5xx behaviour in `sources.md`, `troubleshooting.md` and `SKILL.md`; add the 0.3.0 CHANGELOG lines.

## Workflow follow-up

- Follow-up change in `bwbensonjr/historical-maps`: migrate Boston plate 37 and Somerville to `clip`, `recolour`, `blank`, `content` and `nominal_scale`, delete the workaround scripts and `scans-derived/`, re-render, and close issue #4 once the plugin release is installed there.
- Archive this change after review and merge.
