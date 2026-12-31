# Design

## Context

See proposal.md (Why) for motivation, and the specs under `specs/atlas-stitch/` for required behaviour.

The starting point is `family-tree/maps/Cambridge-1916/stitch/stitch.py`, about 600 lines, plus three scratch tools that never left the session scratchpad:
- a seam composite with plate boundaries drawn
- vertical and horizontal line profiles
- a mosaic-to-plate locator

The Cambridge script hard-codes:
- the plate numbering (plate N is `drs-<6592070+N>.jpg`)
- the anchor (13)
- the Bromley colour thresholds
- one content override (Cambridge Field)

It also still carries flags and code paths shaped by the abandoned automatic registration. Its control files (`control_points.csv`, `control_lines.csv`) store scan-pixel coordinates, so they carry over to the new tool unchanged.

The `map-tools` repository is empty apart from a README, a LICENSE and OpenSpec setup. The user's conventions are:
- `uv` for Python, never pip
- double-quoted strings
- no emojis
- text-only conventional commits

## Goals / Non-Goals

**Goals:**
- One self-contained script that an agent can run with `uv run` from the installed skill directory, with no other setup.
- Installable and updatable through Claude Code's plugin commands, while edits in a working copy can be tried without a release.
- Behaviour on the Cambridge example identical to the Cambridge script on the same control files: same transforms, same corrections.
- Tests that run without real scans and finish in under a minute.

**Non-Goals:**
- A Python package on PyPI, or a library API for other programs. The script's subcommands are the interface.
- Performance work beyond what a 16-to-40-plate atlas needs at half scale on a laptop.
- Supporting non-raster inputs such as PDF atlases. Scans are expected as JPEG, PNG or TIFF that OpenCV reads.

## Decisions

### Single-file script inside the skill
`plugins/map-tools/skills/atlas-stitch/scripts/atlas_stitch.py` declares its dependencies with PEP 723 inline metadata and is the whole implementation. Installed plugins are copied into Claude Code's plugin cache, so everything the skill runs must live inside the plugin, and `uv run` resolves inline dependencies with no project. A root `pyproject.toml` exists only for development: a `dev` group with pytest. Tests import the script by path.
*Alternatives:*
- A package with a console entry point. It needs an install step, which breaks the "no setup" goal for agents.
- Several modules beside the script. This works, because Python puts the script's directory on `sys.path`, but it adds files with no benefit at this size.

The single file will be split only if it passes about 1500 lines.

### TOML config, CSV control files
- **Config:** `atlas.toml`, read with the standard-library `tomllib`. It supports comments, nesting for per-plate overrides, and reads well by hand.
- **Control files:** stay CSV with `#` comments: `control_points.csv` with `point,plate,x,y`, and `control_lines.csv` with `name,a,xa,ya,b,xb,yb,nx,ny`. Agents append rows, people review diffs, and the Cambridge files carry over unchanged.

*Alternatives:*
- YAML, which needs an extra dependency.
- JSON, which allows no comments.
- One combined file for config and control features, which is harder to append to and to diff.

Config sketch:

```toml
anchor = 13
plates = "1-16"
[scans]
dir = "scans"
pattern = "drs-{n}.jpg"
offset = 6592070
[content]
rule = "colour"            # or "frame"
min_saturation = 70
min_value = 120
[fit]
affine_weight = 1000       # 0 = pure similarity
correction_radius = 600    # px, mosaic frame
adjacency = [[13, 14], [13, 12], [14, 15]]
[plates.13]
add_content = [[3440, 1180, 4600, 2700]]
```

### Coordinate frames
- **Mosaic frame:** the anchor plate's pixel coordinates. Every command that takes a position uses this frame.
- **`panels`:** places plates by the global fit only. `pick` and `line` convert readings back to plate pixels with the inverse global fit, so readings stay consistent even as corrections change.
- **`seam-composite` and `render`:** apply corrections, because they show the result.
- **`panels --raw`:** cuts each plate's own scan pixels, with no fit. It is for reading the first seed features before any solve exists; those are written to `control_points.csv` by hand in scan pixels.

The Cambridge session showed that mixing frames is the easiest way to record a wrong point. The rule is stated in the seam-inspection reference.

### Global fit: linear least squares with a soft similarity prior
- **Unknowns:** six per non-anchor plate (an affine).
- **Point pairs:** two rows each.
- **Lines:** one row each, the pair's separation projected on the fixed mosaic-frame normal.
- **Prior:** two soft rows per plate, `w*(a-d)=0` and `w*(b+c)=0`, pull the affine toward a similarity.

The problem stays linear, so it is one `lstsq` call with no starting guess. It also absorbs the mild page-curl stretch measured on the Cambridge scans (anisotropy up to 1.04).
*Alternatives:*
- Pure similarity. On the Cambridge data its rms was 25 px, against 17 for the affine.
- Bundle adjustment with robust loss. That means more machinery, and outliers are better caught by the residual report and human review.

### Local corrections: per-plate Gaussian RBF displacement
- **Anchors per plate:**
  - For a multi-plate point, each copy moves to the mean of the copies.
  - For a line, each copy moves half the normal residual along the normal.
- **Fit:** Gaussian RBF weights with radius `correction_radius` (default 600 px) and a small ridge term, so the field passes near every anchor and fades to zero away from features.

*Alternatives:*
- Thin-plate splines. Their affine part and unbounded far field move whole plates.
- A piecewise-affine mesh. It has kinks and needs triangulation.
- Blending seams without geometric correction. That only hides doubled streets.

On Cambridge, corrections cut the worst disagreement from 35 px to 3.6 px.

### Rendering by per-plate remap over the plate's bounding box
For each plate, the output-to-plate map is computed as an exact affine per pixel minus the correction:
- The correction is evaluated on a coarse grid (8 px), upsampled, then pushed through the inverse linear part.
- Only the smooth correction is upsampled. Upsampling the whole coordinate map misplaced pixels by up to half a grid step, because of resize's pixel-centre convention.
- Working inside each plate's bounding box keeps memory near one plate's footprint, not the whole mosaic's.

### Seam selection by a low-resolution nearest-content label map
- **Content masks:** colour (or frame) rule, kept inside the frame, closed, with enclosed holes filled, plus overrides.
- **Distances:** distance transforms at 1/20 scale, with a 250 px penalty outside the frame. Each output cell takes the nearest plate, upsampled by nearest neighbour.

This kept titles, frame lines and neighbours' blank margins out of the Cambridge mosaic.
*Alternative:* a per-pixel minimum ("darkest wins"). It doubles every misaligned line, and shows both plates' labels.

### Frame and book-edge detection
- **Frame:** row and column profile peaks of pixels that are dark and unsaturated (value under 110, saturation under 90).
- **Book edges:** the inner limit of bands where more than 25 percent of a row or column is brown-saturated. The page mask stops 30 px inside it.

Both were needed on Cambridge. The plain dark-pixel rule put four plates' frames on the book edge. Per-plate manual frames in the config cover failures.

### Inspection tools become subcommands; dead ends are removed
- **Subcommands:**
  - `panels`, `seam-composite`, `profile`, `pick`, `line`
  - `validate`, `solve`, `render`, `init`
- **Removed:** `overlay` and `nudge`. They worked in a single plate's frame, which caused confusion, and `panels`, `pick` and `line` supersede them.
- **Profile peaks:** a small numpy local-maximum search, so scipy is not added.
- **Not carried over:** ECC, SIFT and template-matching code.

### Plugin packaging: a marketplace repository with the plugin in a subdirectory
The repository root holds `.claude-plugin/marketplace.json`, which names the marketplace `map-tools` and lists one plugin, also `map-tools`, with `"source": "./plugins/map-tools"`. The plugin directory holds `.claude-plugin/plugin.json` and the skills. Users install with `/plugin marketplace add bwbensonjr/map-tools` then `/plugin install map-tools@map-tools`, and the skill is invoked as `map-tools:atlas-stitch`.
- **Why a subdirectory:** this is the layout the Claude Code docs document for relative-path plugins. It also keeps `examples/`, `tests/`, `openspec/` and development files out of what gets installed. A plugin at the repository root (`"source": "./"`) is not shown in the docs, and the docs don't say whether one `.claude-plugin/` directory may hold both manifests.
- **Why one `map-tools` plugin rather than one plugin per skill:** future map skills (georeferencing, downloads) install and update together, and users add one thing.
- **Versioning:** `version` is set in `plugin.json` only, never also in the marketplace entry. With a version set, installed users receive changes only when it is raised, which suits a tool whose outputs people rely on. The alternative, omitting the version so every commit ships, was rejected because a half-finished change on the default branch would reach users at once.
- **Finding the script:** SKILL.md calls the script as `uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_stitch.py" ...`. Claude Code substitutes `${CLAUDE_SKILL_DIR}` in the skill body. The variable is not set in the Bash tool's environment, so commands must be written out in SKILL.md, not built by the agent from an environment variable. `allowed-tools` in the frontmatter pre-approves `Bash(uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_stitch.py" *)`, so routine commands don't prompt.
- **Development loop:** `claude --plugin-dir plugins/map-tools`, then `/reload-plugins` after edits; or add the local checkout as a marketplace, whose relative-path plugins load in place. No version bump is needed for either.
- **Validation:** `claude plugin validate --strict` on the repository root and on `plugins/map-tools` runs in the test suite (skipped when the `claude` CLI is absent).

*Alternatives:*
- A user-level skill installed by symlink. It is simplest for one machine, but has no install or update command and no versioning, and it can't carry future skills as a set.
- Listing in a third-party marketplace. Out of scope; the repository is its own marketplace.

### Skill layout and disclosure
```
.claude-plugin/marketplace.json
plugins/map-tools/
  .claude-plugin/plugin.json
  skills/atlas-stitch/
    SKILL.md                       # when to use, workflow, commands, pitfalls in brief
    references/workflow.md         # step-by-step, including how to read an index map
    references/config.md           # every atlas.toml key
    references/seam-inspection.md  # reading panels, picking symbols, measuring lines
    references/pitfalls.md         # Cambridge lessons in full
    scripts/atlas_stitch.py
    templates/atlas.toml           # copied by `init`
examples/cambridge-1916-bromley/   # atlas.toml, control CSVs, download.sh, README
tests/                             # synthetic atlas fixtures and tests
pyproject.toml                     # development only
```
SKILL.md stays under about 150 lines.

### Synthetic test atlas
A fixture draws a street-grid "map":
- coloured blocks, black street lines and hydrant symbols
- some unshaded parks

It cuts overlapping plates with known transforms, a mild stretch and a small smooth distortion. Each plate gets a printed frame, a title box outside the frame and a brown book-edge band. Ground-truth control points come from the known geometry, optionally with noise.

Tests check:
- transform recovery
- corrections closing residuals
- frame and book-edge detection
- the page mask
- seam selection
- render size
- the `pick` and `line` round trips
- config validation

A Cambridge regression test runs only when the example scans are present.

## Risks / Trade-offs

- [Other atlases are coloured differently or not at all] → Content rule and thresholds are in the config, with a frame-interior rule for uncoloured atlases and per-plate overrides. The skill tells the agent to check the content masks on the first preview.
- [Local corrections faithfully enforce a misread feature] → The residual report lists global residuals before corrections, and the solve warns when any correction exceeds 40 px. The skill requires checking high-residual features in `panels` before trusting them. A misread point bends a plate only within about one correction radius.
- [Plates drawn at a different nominal scale (insets at 200 ft per inch)] → The global fit absorbs scale freely. The report flags a plate whose scale is far from 1 so it gets checked, not rejected.
- [Full-scale renders need several GB of memory] → Plates are rendered one bounding box at a time. The docs recommend scale 0.5 for working copies and full scale only for the final.
- [Agent reading errors (the main failure in the Cambridge session)] → The workflow prefers symbols seen on all plates and street-line profiles over intersections, and verifies each fix in `seam-composite`.
- [Installed users stay on an old version because the version wasn't raised] → The README's release checklist raises the version and tags the release; the version is set in one place only, so it cannot drift between manifests.
- [The plugin cache path differs by machine or Claude Code version] → SKILL.md only ever names the script through `${CLAUDE_SKILL_DIR}`, and a test checks that no repository or home-directory paths appear in it.
- [A single-file script gets long] → Accepted until about 1500 lines; splitting into sibling modules needs no change for users.

## Migration Plan

1. **Port the controls:** copy the Cambridge control files and the download script into `examples/cambridge-1916-bromley/` and write its `atlas.toml`.
2. **Check against the original:** solve with the new script and compare transforms and corrections with the family-tree `transforms.json` and `warps.json`. They must match to rounding.
3. **Leave family-tree alone:** it is untouched. Pointing it at the skill, or deleting its copy, is a separate later decision.

4. **Release:** set `plugin.json` version to `0.1.0`, push, and install from GitHub in a fresh session to confirm the skill loads and the script runs from the cache.

Rollback is deleting the new directories; nothing else depends on them. Users who installed the plugin remove it with `/plugin uninstall map-tools@map-tools`.

## Open Questions

- Whether `seam-composite` should cache the label map between calls, keyed on the fit files. That is about 5 s a call on Cambridge, acceptable for now.
- Whether `correction_radius` should default to a fraction of the plate size rather than 600 px, for atlases scanned at very different resolutions. A config value covers both, so the default can be tuned on the second atlas.
