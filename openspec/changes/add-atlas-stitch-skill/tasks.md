# Tasks

## 1. Repository scaffolding

- [x] 1.1 Create `plugins/map-tools/skills/atlas-stitch/{references,scripts,templates}`, `examples/cambridge-1916-bromley/` and `tests/`, and verify the tree with `find plugins examples tests -type d`
- [x] 1.2 Add a development-only root `pyproject.toml` (Python 3.11+, `dev` group with pytest, opencv-python-headless, numpy, pandas) and extend `.gitignore` with `examples/*/scans/`, `**/debug/`, `.venv/` and `__pycache__/`. Verify `uv sync --group dev` succeeds and `uv run pytest` reports no tests collected without error
- [x] 1.3 Create `scripts/atlas_stitch.py` with PEP 723 inline dependencies and an argparse skeleton listing every subcommand (`init`, `validate`, `solve`, `render`, `panels`, `seam-composite`, `profile`, `pick`, `line`). Verify `uv run plugins/map-tools/skills/atlas-stitch/scripts/atlas_stitch.py --help` from another directory lists them all
- [x] 1.4 Add `.claude-plugin/marketplace.json` at the repository root (marketplace `map-tools`, owner, one plugin `map-tools` with source `./plugins/map-tools`) and `plugins/map-tools/.claude-plugin/plugin.json` (name, version `0.1.0`, description, author, license, homepage; version only here). Add a pytest test that runs `claude plugin validate --strict` on both paths, skipped when the `claude` CLI is absent. Verify the test passes and that `claude --plugin-dir plugins/map-tools` lists `map-tools:atlas-stitch` once a placeholder SKILL.md exists

## 2. Synthetic atlas test fixture

- [x] 2.1 Write `tests/synthetic_atlas.py`, which:
  - draws a street-grid map with coloured blocks, black street lines, hydrant symbols and unshaded parks
  - cuts overlapping plates with known transforms, mild stretch and a small smooth distortion
  - adds a frame, a title box outside the frame and a brown book-edge band to each plate
  - writes scans, an `atlas.toml` and ground-truth control points into a temp directory

  Verify with a test that writes a 4-plate atlas and checks every file exists and the ground-truth points fall inside their plates
- [x] 2.2 Add pytest fixtures `small_atlas` (4 plates) and `noisy_atlas` (6 plates, control points with 1-2 px noise, and one deliberately misread point 60 px off). Verify both build in under 10 s

## 3. Atlas config (spec: atlas-config)

- [x] 3.1 Implement loading `atlas.toml` with `tomllib`. It covers:
  - the `--project` resolution (default: current directory)
  - plate ranges
  - pattern-plus-offset and explicit scan mapping
  - anchor
  - content rule and thresholds
  - fit settings
  - adjacency
  - per-plate overrides

  Verify with tests for pattern mapping (plate 13 resolves to `drs-6592083.jpg`), explicit override, and the missing-scan error naming the plate and path
- [x] 3.2 Implement loading the control CSVs (`#` comments, optional lines file) and `validate`. It reports:
  - unknown plates
  - single-plate points (warning)
  - duplicate and malformed rows
  - plates disconnected from the anchor
  - adjacency seams with no features

  Verify with tests for each case, including a disconnected plate failing validation by name
- [x] 3.3 Implement `init`, which copies `templates/atlas.toml` and empty control files into a new project directory without overwriting existing files. Verify with a test, and by `validate` on the result reporting only "no control features"
- [x] 3.4 Write `references/config.md` documenting every `atlas.toml` key with defaults and an example. Verify that every key the loader reads appears in it, with a test that compares the loader's known keys to the headings in the doc

## 4. Alignment (spec: alignment)

- [x] 4.1 Implement the linear least-squares global fit:
  - point pairs give two rows each, lines one row on the normal
  - a soft similarity prior uses `affine_weight`, where 0 means pure similarity
  - the anchor is fixed to the identity
  - `--exclude` is supported

  Verify that on `small_atlas` the fit recovers ground truth within 0.5 px at every control point, and that with weight 0 every transform has equal axis scales and no shear
- [x] 4.2 Implement the local corrections: per-plate anchors (mean of copies for points, half the normal residual for lines) and Gaussian RBF weights with `correction_radius` and a ridge term, plus `--no-corrections`. Verify that on `noisy_atlas` with distortion every feature agrees within 5 px after corrections, and that displacement is under 1 px beyond 3 radii from all features
- [x] 4.3 Implement the solve report and outputs. The report covers:
  - the worst global residuals with names and plate pairs, rms, max and count
  - the largest correction, with a warning above 40 px
  - per-plate scale, rotation and anisotropy, flagged beyond 5 percent or 1.05

  The outputs are `transforms.json` and `corrections.json`. Verify that the misread point in `noisy_atlas` is listed first, and that two solves of the same inputs write byte-identical files

## 5. Compositing (spec: compositing)

- [x] 5.1 Implement frame detection (dark, unsaturated ink profiles; manual frame override) and book-edge limits. Verify on the synthetic plates that the detected frame is within 10 px of truth and never on the book-edge band
- [x] 5.2 Implement page masks, content masks (colour and frame rules, hole filling, add/remove overrides) and the low-resolution nearest-content label map with the outside-frame penalty. Verify that in `small_atlas`:
  - title-box pixels lose to a neighbour's content
  - an unshaded enclosed park is supplied by its own plate
  - a park touching the frame is supplied by its own plate when `add_content` covers it
- [x] 5.3 Implement `render`:
  - per-plate remap over the bounding box, with the exact affine plus an upsampled coarse correction grid
  - `--scale`, `--quality`, `--plates` and `--no-corrections`

  Verify on `small_atlas` that:
  - half-scale dimensions are half of full scale within 1 px
  - no book-edge pixels appear, checked by searching for the fixture's book-edge colour
  - ground-truth points land within 2 px of their true positions in the rendered frame
  - a subset render's extent covers only the requested plates

## 6. Seam inspection (spec: seam-inspection)

- [x] 6.1 Implement `panels` (global fit only, shared labelled grid, plate tags, `--half`, `--zoom`, `--grid`) and `seam-composite` (corrected composite with plate boundaries and region labels). Both write under `<project>/debug/` and print the path. Verify with tests on panel image size (2*half*zoom per panel) and the printed path, and by viewing one of each on `small_atlas`
- [x] 6.2 Implement `profile` (vertical or horizontal transect, numpy local-maximum dark-line detection, per-plate output). Verify that on a synthetic pair with a 32 px offset across a street, the second plate's pattern repeats the first shifted by 32 px within 2 px
- [x] 6.3 Implement `pick` and `line`:
  - mosaic-frame to plate pixels via the inverse global fit, appended rows
  - unknown plates rejected with nothing written
  - the lines file created with its header on first use
  - the printed offset across the street

  Verify with round-trip tests: a feature picked at its true mosaic position on each plate yields the ground-truth plate coordinates within 1 px
- [x] 6.4 Write `references/seam-inspection.md`. It covers:
  - which frame each command uses
  - reading panels
  - preferring symbols drawn on every plate, such as hydrants
  - measuring line offsets with `profile`
  - checking each fix with `seam-composite`

  Verify that every command example in it runs on `small_atlas`, with a test that extracts and executes the fenced commands
- [x] 6.5 Add `panels --raw`, which cuts each plate's own scan pixels with no fit, so seed features can be read before the first solve. Verify with a test that runs it with no `transforms.json` and finds a ground-truth feature at the panel centre

## 7. Agent skill and documentation (spec: agent-skill)

- [x] 7.1 Write `SKILL.md` (under about 150 lines). It covers:
  - a frontmatter description stating when to use the skill (stitching scanned atlas plates) and when not (georeferencing, single maps)
  - the prescribed workflow in order
  - a command summary
  - brief pitfalls, linking to the references
  - every script command written as `uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_stitch.py" ...`, with `allowed-tools` pre-approving that command

  Verify that the frontmatter parses, that the line count is within the limit, that every linked reference file exists, and, with a test, that SKILL.md and the references contain no repository or home-directory paths to the script
- [x] 7.2 Write `references/workflow.md` (project setup, reading the index map for adjacency, seeding at least 3 features per seam, the solve, preview, seam-check and final render loop) and `references/pitfalls.md` (the Cambridge lessons in full). Verify a review against the agent-skill spec scenarios, checking each listed pitfall is present
- [x] 7.3 Use the skill-creator skill to review SKILL.md's description and structure, and run its trigger evaluation on a few atlas and non-atlas prompts. Verify that atlas prompts trigger the skill and georeferencing prompts do not, adjusting the description until they do
- [x] 7.4 Update the root `README.md`. It covers:
  - the plugin's purpose and the `atlas-stitch` skill
  - installing with `/plugin marketplace add bwbensonjr/map-tools` and `/plugin install map-tools@map-tools`, and updating with `/plugin marketplace update map-tools`
  - the development loop (`claude --plugin-dir plugins/map-tools` with `/reload-plugins`, or the local checkout as a marketplace)
  - running the script directly with `uv` and running the tests
  - a release checklist: raise the version in `plugin.json`, validate, tag, push

  Verify that the development-loop steps load the skill in a new session, and that an edit to SKILL.md shows after `/reload-plugins`

## 8. Cambridge worked example and integration

- [x] 8.1 Add `examples/cambridge-1916-bromley/`. It contains:
  - `atlas.toml` (anchor 13, plates 1-16, the pattern and offset, Bromley thresholds, adjacency from the index map, the Cambridge Field override)
  - the current `control_points.csv` and `control_lines.csv` from family-tree
  - `download.sh` writing into `scans/`
  - a README

  Verify that `validate` passes
- [x] 8.2 With the scans downloaded, run `solve` and compare the result with family-tree's `transforms.json` and `warps.json` for the same inputs. Verify that the transforms match to rounding and that every feature agrees within 5 px after corrections. Add the check as a pytest test skipped when the scans are absent
- [x] 8.3 Render the example at scale 0.5 and inspect the seams at Hampshire/Plymouth/Windsor, Lafayette Square and Central Square with `seam-composite`. Verify that they match the family-tree mosaic, and record the commands in the example README
- [x] 8.4 Run the full test suite and `openspec validate add-atlas-stitch-skill --strict`, and verify both pass
- [ ] 8.5 With the user's go-ahead to push, release `0.1.0`: push to GitHub, then in a fresh session add the marketplace and install the plugin. Verify that `map-tools:atlas-stitch` is listed, that the help command from SKILL.md runs from the installed copy, and that the installed copy has no `examples/`, `tests/` or `openspec/`

## Workflow follow-up

- Archive the change once implementation is reviewed, then confirm that `openspec/specs/` holds the five `atlas-stitch/*` capability specs and `plugin-distribution`.
- Decide separately whether family-tree should use the skill's script instead of its own copy.
