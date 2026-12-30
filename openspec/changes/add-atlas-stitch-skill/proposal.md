# Proposal

## Why

Turning a bound fire-insurance or real-estate atlas (Bromley, Sanborn, Hopkins and similar, roughly 1870-1930) into one continuous map means aligning a dozen or more scanned plates. Each plate is drawn at a slightly different rotation and scale, the scans have page curl, and neighbouring plates mostly leave each other's areas blank. Stitching the 1916 Bromley Cambridge plates 1-16 in the family-tree repository showed what works there. Automatic image matching failed, and a human or agent reading shared features worked. Doing that well took purpose-built tools and a list of non-obvious lessons. That work is still one-off code in `family-tree/maps/Cambridge-1916/stitch/`, and scratch scripts hold some of its key tools. Packaging it as a reusable agent skill with a configurable script, distributed as a Claude Code plugin, means the next atlas starts from a working method, not from scratch, on any machine.

## What Changes

- Package the repository as a Claude Code plugin marketplace with one plugin, `map-tools`. The plugin is the home for this and future map skills, and installs with `/plugin marketplace add bwbensonjr/map-tools` and `/plugin install map-tools@map-tools`.
- Add an agent skill `atlas-stitch` to the `map-tools` plugin: a `SKILL.md` that tells an agent when and how to stitch atlas plates, with reference files for the step-by-step workflow, the configuration format and the known pitfalls.
- Add a script `atlas_stitch.py` that generalizes the Cambridge `stitch.py`:
  - **Configuration:** one config file per atlas replaces the hard-coded plate numbering, anchor plate, colour thresholds and per-plate overrides.
  - **Alignment:**
    - Shared features (points) seen on two or more plates, and street lines (offset across the street only).
    - A global fit: one affine per plate, softly held near a similarity.
    - A smooth local correction per plate that closes the remaining residuals.
  - **Compositing:**
    - Frame detection that ignores book edges.
    - Page masks.
    - Choosing for each output pixel the plate whose own map content is nearest.
    - Rendering at any scale.
  - **Seam inspection commands:** side-by-side `panels`, a seam composite with plate boundaries drawn, line profiles, `pick`, `line`, and a residual report. The seam composite and line profiles are promoted from the Cambridge scratch scripts.
  - Removal of the dead ends from the Cambridge script: ECC, SIFT and template-matching refinement.
- Add a worked example: the Cambridge 1916 config and control files, with a download script for the public scans. The scans themselves are not committed.
- Add automated tests built on synthetic plates cut from a generated map with known transforms, so the alignment and compositing can be verified without real scans.
- Document installing and updating the plugin, the local development loop, and use of the script with `uv`.

## Capabilities

### New Capabilities
- `atlas-stitch/atlas-config`: per-atlas project layout and configuration. Covers plate-to-scan mapping, anchor plate, plate adjacency, content colour thresholds, per-plate overrides, and validation of the config and control files.
- `atlas-stitch/alignment`: control features (points and street lines), the global per-plate fit, the local corrections, and the residual reporting used to judge the fit.
- `atlas-stitch/compositing`: frame and book-edge detection, page masks, choosing which plate supplies each output pixel, and rendering the mosaic and previews.
- `atlas-stitch/seam-inspection`: commands that let an agent or person see and measure how plates disagree at a seam and record corrections. Covers panels, the seam composite, line profiles, `pick` and `line`.
- `atlas-stitch/agent-skill`: the `SKILL.md` and its references. Covers the description that makes an agent load the skill, the workflow it prescribes, the pitfalls it records, and how it runs its script from the installed plugin.
- `plugin-distribution`: the repository as a plugin marketplace with the `map-tools` plugin. Covers the plugin and marketplace manifests, installation, versioned updates, manifest validation, and the local development loop. It is shared by every skill the plugin will carry.

### Modified Capabilities
None. The repository has no existing specs.

## Impact

- **New files in `map-tools`:**
  - `.claude-plugin/marketplace.json` (repository root).
  - `plugins/map-tools/.claude-plugin/plugin.json`.
  - `plugins/map-tools/skills/atlas-stitch/`: `SKILL.md`, `references/`, `scripts/atlas_stitch.py`, `templates/`.
  - `examples/cambridge-1916-bromley/`.
  - `tests/`.
  - README updates.
- **Dependencies:** Python 3.11+, `opencv-python-headless`, `numpy`, `pandas`. They are declared inline (PEP 723) so `uv run` works with no project install. `pytest` is used for the tests. ImageMagick is optional and not required by the script.
- **Installed footprint:** only `plugins/map-tools/` is copied on install; `examples/` and `tests/` stay in the repository.
- **`family-tree` repository:** this change does not modify it. Once the skill exists, the Cambridge stitch can be re-run from the example as a regression check. Retiring the family-tree copy of `stitch.py` is a later, separate decision.
- **Out of scope:**
  - Fully automatic control-point detection.
  - Georeferencing to real-world coordinates.
  - Downloading from arbitrary archive APIs.
  - Listing in Anthropic's or any other third-party marketplace.
  - A graphical point-picking interface.
